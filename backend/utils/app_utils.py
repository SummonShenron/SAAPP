import asyncio
import os
import re
import uuid
import datetime
import traceback
from typing import Dict, Any, Optional
from langchain_core.messages import HumanMessage, AIMessage, SystemMessage, BaseMessage
import logging
import json
from backend.state.graph_state import GraphState
from backend.models.models import llm, lite_llm
from backend.components.constraints import MEMORY_TURN_SUMMARY_PROMPT
from backend.utils import volunteer
from backend.services.memory_search import embed_and_store_memory_chunk
from backend.services.memory_compaction import maybe_trigger_compaction
from backend.utils.db_utils import get_db, resolve_service_registry_repo
from backend.utils.embedding_utils import embed_text, cosine_similarity
from backend.utils import correction_kinds, date_resolve, memory_grounding, message_store, page_requests, reply_stamp, turn_tokens
from backend.utils.emotion_utils import MOOD_KEY, VALID_VALENCES
from backend.utils.time_utils import SENT_AT_KEY, history_gap_marker
from fastapi import HTTPException
import subprocess
import sys
from backend.utils.guest_names import is_guest

logger = logging.getLogger("SASS Logger")
DEFAULT_TARGET_REPO = os.getenv("DEFAULT_TARGET_REPO", "SummonShenron/SAAPP")
LEGACY_INGEST_SECRET = os.getenv("ERRAGENT_INGEST_SECRET", "")
# Same "is this actually relevant, semantically" role as memory_search.py's
# DEFAULT_RECALL_SIMILARITY_THRESHOLD, independently tunable since this matches a whole past
# question against a new one rather than a fact/chunk against a question.
CORRECTION_SIMILARITY_THRESHOLD = float(os.getenv("CORRECTION_SIMILARITY_THRESHOLD", "0.75"))
# A bare reply ("yes", "ok", "go on") says nothing by itself: what it means is in the message before it. Matching one against a past correction by meaning only finds other bare replies (2026-11-09: "yes" matched 7 stored
# rows, every one from a prompt of one or two words), so it injected a quote of some unrelated earlier reply as something NOT to say. A question shorter than this is not looked up, and a correction whose own prompt was shorter is
# not offered.
MIN_WORDS_FOR_CORRECTIONS = 3


def _too_bare(text) -> bool:
    return len(str(text or "").split()) < MIN_WORDS_FOR_CORRECTIONS

# def sync_run_script(script_path):
#     """Synchronous function to run the script via subprocess."""
#     # We use subprocess.run, which handles the execution and waits for completion
#     subprocess.run([sys.executable, script_path], check=True)

chat_sessions = {}

CONVERSATIONS_DIR = os.path.join("saapp_data", "conversations")


def _get_conversations_file_path(username: str) -> str:
    os.makedirs(CONVERSATIONS_DIR, exist_ok=True)
    return os.path.join(CONVERSATIONS_DIR, f"{username}.json")


# THE MARKS A REPLY CARRIES FOR LATER TURNS. Each says "this reply did X" (told a joke, offered a line of its own, asked the step-back question, was a coding reply), and a later turn reads it to
# space things out or to know what the next message answers. They lived only in this process's copy of the conversation: nothing saved them, so after a restart "one joke a conversation", the gap
# between relatable lines, low moves and shared moments, and "the next message is their answer" all started again from nothing (found 2026-11-27: none of the last 400 saved replies carried one).
# Literal names, so this module imports none of theirs; backend/tests/test_saved_marks.py holds each to its module's constant.
SAVED_MARKS = (
    "relatable_offered", "encouragement_offered", "callback_offered", "step_back_asked", "low_move", "shared_moment", "emotion_checkin", "curiosity_offered", "shelf_offered",
    "code_turn", "leanings_used", "untrusted_content", "experience_cited", "joke_told", "clarify_offered", "self_history_offered",
    "view_stated", "volunteered", "move_kinds", "facts_shown", "ladder_move", "picture_question", "curiosity_line", "write_up_id", "reminder_id", "task_job_id",
)
_MARK_TEXT_MAX = 120
_MARK_LIST_MAX = 12


def clean_mark(value: Any) -> Any:
    """A mark's value as it may be saved and read back: True, a short string, or a short list of short strings; None for anything else (so nothing unexpected is ever written). Pure."""
    if value is True:
        return True
    if isinstance(value, str) and value.strip():
        return value.strip()[:_MARK_TEXT_MAX]
    if isinstance(value, (list, tuple)):
        items = [str(item).strip()[:_MARK_TEXT_MAX] for item in value if isinstance(item, str) and item.strip()][:_MARK_LIST_MAX]
        return items or None
    return None


def _serialize_messages(messages: list) -> list:
    """Converts LangChain message objects (or already-plain dicts) into plain {type, content} dicts."""
    serialized = []
    for msg in messages:
        if isinstance(msg, dict):
            serialized.append(msg)
        elif hasattr(msg, "content"):
            msg_type = "human"
            if isinstance(msg, AIMessage) or getattr(msg, "type", "") == "ai":
                msg_type = "ai"
            elif isinstance(msg, SystemMessage) or getattr(msg, "type", "") == "system":
                msg_type = "system"
            entry = {"type": msg_type, "content": msg.content}
            additional_kwargs = getattr(msg, "additional_kwargs", {})
            attachments = additional_kwargs.get("attachments")
            if attachments:
                entry["attachments"] = attachments
            if additional_kwargs.get("attachment_names"):
                entry["attachment_names"] = additional_kwargs["attachment_names"]      # which files this message carried, so a later turn knows to look them up (backend/utils/attachment_utils.py)
            kb_images = additional_kwargs.get("kb_images")
            if kb_images:
                entry["kb_images"] = kb_images
            if additional_kwargs.get("memory_sources"):
                entry["memory_sources"] = additional_kwargs["memory_sources"]      # what the "Source: Memory" citation opens (backend/utils/memory_sources.py)
            if additional_kwargs.get(SENT_AT_KEY):
                entry[SENT_AT_KEY] = additional_kwargs[SENT_AT_KEY]
            if additional_kwargs.get(MOOD_KEY) in VALID_VALENCES:
                entry[MOOD_KEY] = additional_kwargs[MOOD_KEY]      # what their message read as, one word (backend/utils/emotion_utils.py MOOD_KEY)
            stamp = reply_stamp.clean(additional_kwargs.get(reply_stamp.KEY))
            if stamp:
                entry[reply_stamp.KEY] = stamp      # which voice wrote this reply and which examples and notes it was shown (ids and labels only: backend/utils/reply_stamp.py)
            counts = turn_tokens.clean(additional_kwargs.get(turn_tokens.MARK))
            if counts:
                entry[turn_tokens.MARK] = counts      # what the reply used, counts only (backend/utils/turn_tokens.py)
            for mark in ("support_mode", "support_card"):
                if additional_kwargs.get(mark):
                    entry[mark] = additional_kwargs[mark]      # the support card and the option picked on it (backend/utils/support_choice.py MODE_MARK / CARD_MARK)
            for mark in SAVED_MARKS:
                kept = clean_mark(additional_kwargs.get(mark))
                if kept is not None:
                    entry[mark] = kept
            if additional_kwargs.get("initiated"):
                # Sonic wrote this on its own when the conversation was opened (backend/utils/initiation.py).
                entry["initiated"] = True
                if additional_kwargs.get("initiated_kind"):
                    entry["initiated_kind"] = additional_kwargs["initiated_kind"]
                if additional_kwargs.get("letter_id"):
                    entry["letter_id"] = str(additional_kwargs["letter_id"])[:64]        # a letter to later this opener delivered (backend/utils/letters.py)
                    entry["letter_kind"] = str(additional_kwargs.get("letter_kind") or "")[:20]
            serialized.append(entry)
    return serialized


def collect_kb_images(docs) -> list:
    """Extracts renderable image references from retrieved KB documents (either a whole
    document that IS an image, or images embedded within a PDF page), deduped by gridfs id —
    used to surface a 'kb_images' SSE event so the frontend can render them alongside the
    answer, reusing the same GridFS-backed rendering path built for chat attachments."""
    seen_ids = set()
    images = []
    for d in docs:
        meta = d.metadata or {}
        gridfs_id = meta.get("gridfs_id")
        if meta.get("doc_type") == "standalone_image" and gridfs_id and gridfs_id not in seen_ids:
            seen_ids.add(gridfs_id)
            images.append({"filename": meta.get("source", "image"), "fileId": gridfs_id})
        for embedded in meta.get("embedded_images") or []:
            embedded_id = embedded.get("gridfs_id")
            if embedded_id and embedded_id not in seen_ids:
                seen_ids.add(embedded_id)
                images.append({"filename": embedded.get("filename", "image"), "fileId": embedded_id})
    return images


DEFAULT_CONVERSATION_PAGE_SIZE = 100
MAX_CONVERSATION_PAGE_SIZE = 500


def _whole_thread(db, doc: dict | None) -> dict | None:
    """A `conversations` document as callers expect it, with its messages, wherever they are kept (backend/utils/message_store.py)."""
    if not doc or not doc.get(message_store.SPLIT):
        return doc
    shown = {key: value for key, value in doc.items() if key not in (message_store.SPLIT, "moved_count")}
    shown["messages"] = message_store.messages_of(db, doc)
    return shown


def load_user_conversations(username: str) -> list:
    """Loads all of a user's conversation threads from MongoDB, falling back to JSON."""
    db = get_db()
    if db is not None:
        return [_whole_thread(db, doc) for doc in db["conversations"].find({"username": username}, {"_id": 0})]

    path = _get_conversations_file_path(username)
    if not os.path.exists(path):
        return []
    with open(path, "r") as f:
        try:
            return json.load(f)
        except Exception:
            return []


def load_user_conversation(username: str, session_id: str) -> dict | None:
    """One thread (with its messages). Unlike load_user_conversations, Mongo only ships this one
    document instead of every thread the user has ever had."""
    db = get_db()
    if db is not None:
        return _whole_thread(db, db["conversations"].find_one({"username": username, "session_id": session_id}, {"_id": 0}))
    return next((c for c in load_user_conversations(username) if c.get("session_id") == session_id), None)


def list_user_conversation_summaries(username: str) -> list:
    """Title/timestamp rows for the conversations panel, newest first. Mongo's projection keeps the
    message arrays — by far the bulk of each document — out of the response entirely."""
    db = get_db()
    if db is not None:
        rows = list(db["conversations"].find(
            {"username": username}, {"_id": 0, "session_id": 1, "title": 1, "updated_at": 1}
        ))
    else:
        rows = load_user_conversations(username)
    summaries = [
        {"session_id": c["session_id"], "title": c.get("title", ""), "updated_at": c.get("updated_at", "")}
        for c in rows
    ]
    summaries.sort(key=lambda c: c["updated_at"], reverse=True)
    return summaries


def rename_user_conversation(username: str, session_id: str, title: str) -> bool:
    """Sets the title of one thread. True if it exists and was updated. Mongo only; the file fallback is not handled here."""
    db = get_db()
    if db is None:
        return False
    result = db["conversations"].update_one(
        {"username": username, "session_id": session_id},
        {"$set": {"title": title}},
    )
    return result.matched_count > 0


def _page_bounds(total: int, limit: int | None, before: int | None) -> tuple:
    limit = min(max(limit or DEFAULT_CONVERSATION_PAGE_SIZE, 1), MAX_CONVERSATION_PAGE_SIZE)
    end = total if before is None else min(max(before, 0), total)
    return max(end - limit, 0), end


def paginate_messages(messages: list, limit: int | None = None, before: int | None = None) -> dict:
    """Newest-first paging over a transcript: the `limit` messages ending just before index `before`
    (default: the end), returned in chronological order with `start`/`total` so a client can ask for
    the previous page by passing `before=start`."""
    total = len(messages)
    start, end = _page_bounds(total, limit, before)
    return {"messages": messages[start:end], "start": start, "total": total}


def load_user_conversation_page(username: str, session_id: str, limit: int | None = None, before: int | None = None) -> dict | None:
    """One page of one thread, shaped like paginate_messages plus session_id/title (None if there is no such thread).
    With Mongo the page is cut out on the server: a long thread is megabytes, and shipping all of it to return
    100 messages took tens of seconds on a slow link and held up everything else on the way."""
    db = get_db()
    if db is None:
        convo = load_user_conversation(username, session_id)
        if convo is None:
            return None
        return {"session_id": convo["session_id"], "title": convo.get("title", ""),
                **paginate_messages(convo.get("messages", []), limit=limit, before=before)}
    match = {"username": username, "session_id": session_id}
    head = next(iter(db["conversations"].aggregate([
        {"$match": match},
        {"$project": {"_id": 0, "session_id": 1, "title": 1, "split": 1, "total": {"$size": {"$ifNull": ["$messages", []]}}}},
    ])), None)
    if head is None:
        return None
    split = bool(head.get(message_store.SPLIT))
    total = message_store.count(db, username, session_id) if split else head["total"]
    start, end = _page_bounds(total, limit, before)
    messages = []
    if end > start:
        if split:
            messages = message_store.read(db, username, session_id, start, end)
        else:
            doc = db["conversations"].find_one(match, {"_id": 0, "messages": {"$slice": [start, end - start]}}) or {}
            messages = doc.get("messages", [])
    return {"session_id": head["session_id"], "title": head.get("title", ""), "messages": messages, "start": start, "total": total}


def _deserialize_messages(raw_messages: list) -> list:
    messages = []
    for msg in raw_messages or []:
        m_type = msg.get("type")
        content = msg.get("content", "")
        extra = {SENT_AT_KEY: msg[SENT_AT_KEY]} if msg.get(SENT_AT_KEY) else {}
        if msg.get(MOOD_KEY) in VALID_VALENCES:
            extra[MOOD_KEY] = msg[MOOD_KEY]
        for mark in ("support_mode", "support_card"):
            if msg.get(mark):
                extra[mark] = msg[mark]
        for mark in SAVED_MARKS:
            kept = clean_mark(msg.get(mark))
            if kept is not None:
                extra[mark] = kept
        if msg.get("initiated"):
            extra["initiated"] = True
            if msg.get("initiated_kind"):
                extra["initiated_kind"] = msg["initiated_kind"]
            if msg.get("letter_id"):
                extra["letter_id"] = str(msg["letter_id"])[:64]
                extra["letter_kind"] = str(msg.get("letter_kind") or "")[:20]
        if msg.get("kb_images"):
            extra["kb_images"] = msg["kb_images"]       # so a card made earlier is still known as one after a restart (backend/services/photo_cards.py)
        if msg.get("memory_sources"):
            extra["memory_sources"] = msg["memory_sources"]
        stamp = reply_stamp.clean(msg.get(reply_stamp.KEY))
        if stamp:
            extra[reply_stamp.KEY] = stamp
        counts = turn_tokens.clean(msg.get(turn_tokens.MARK))
        if counts:
            extra[turn_tokens.MARK] = counts
        # The files this message carried. Messages saved before names were kept have only their photos' references, which carry the file name too.
        names = msg.get("attachment_names") or [a.get("filename") for a in (msg.get("attachments") or []) if isinstance(a, dict) and a.get("filename")]
        if names:
            extra["attachment_names"] = [str(name) for name in names][:10]
        if m_type == "human": messages.append(HumanMessage(content=content, additional_kwargs=extra))
        elif m_type == "ai": messages.append(AIMessage(content=content, additional_kwargs=extra))
        elif m_type == "system": messages.append(SystemMessage(content=content, additional_kwargs=extra))
    return messages


class TranscriptMessages(list):
    """A process's in-memory copy of one saved conversation, remembering how many of its leading
    messages are already stored. save_conversation_turn appends only what comes after that point,
    so a copy that has fallen behind the database (another backend instance sharing the same Mongo
    saved in the meantime) can never overwrite what the other instance wrote — the old
    replace-the-whole-transcript save did exactly that and silently deleted a morning's messages.

    A long thread is megabytes (3,400 messages took ~25 s to load on the slow database link), and a turn only ever uses the end of it, so only the last
    TAIL_MESSAGES are loaded into memory. `base` is how many of the thread's leading messages are not in this list, and `persisted` stays the number
    of messages stored in total, so the list's own stored part is its first `persisted - base` messages."""
    persisted: int = 0
    base: int = 0


TAIL_MESSAGES = int(os.getenv("CONVERSATION_TAIL_MESSAGES", "200"))


def load_session_messages(username: str, session_id: str, tail: int | None = None) -> "TranscriptMessages":
    """The saved transcript of one conversation as LangChain messages (empty if it's brand new): with Mongo, the last `tail` messages (default
    TAIL_MESSAGES), cut out on the server so the rest of a long thread is never sent. Loaded on first use per conversation instead of warm-starting
    every user's every thread at boot."""
    db = get_db()
    if db is None:
        convo = load_user_conversation(username, session_id)
        transcript = TranscriptMessages(_deserialize_messages(convo.get("messages", [])) if convo else [])
        transcript.persisted = len(transcript)
        return transcript
    keep = max(tail if tail is not None else TAIL_MESSAGES, 1)
    row = next(iter(db["conversations"].aggregate([
        {"$match": {"username": username, "session_id": session_id}},
        {"$project": {
            "_id": 0,
            "split": 1,
            "total": {"$size": {"$ifNull": ["$messages", []]}},
            # A split thread may still hold its old array (until the move is finished): none of it is sent.
            "tail": {"$cond": [{"$eq": ["$split", True]}, [], {"$slice": [{"$ifNull": ["$messages", []]}, -keep]}]},
        }},
    ])), None)
    if row and row.get(message_store.SPLIT):
        tail_docs, total = message_store.last(db, username, session_id, keep)
    else:
        tail_docs, total = (row or {}).get("tail", []), int((row or {}).get("total", 0))
    transcript = TranscriptMessages(_deserialize_messages(tail_docs))
    transcript.persisted = total
    transcript.base = max(total - len(tail_docs), 0)
    return transcript


def sync_session_messages(username: str, session_id: str, transcript: "TranscriptMessages") -> None:
    """Brings an already-loaded in-memory transcript up to date with the database before a turn, so
    messages saved by another backend instance are neither missing from the model's context nor at
    risk of being overwritten. One tiny aggregate per turn (a message count, no message data); the
    missing tail is fetched only when the counts differ. Local, unsaved messages stay at the end."""
    db = get_db()
    if db is None or not isinstance(transcript, TranscriptMessages):
        return
    match = {"username": username, "session_id": session_id}
    remote, split = message_store.stored_count(db, username, session_id)
    if remote == transcript.persisted:
        return
    stored_here = transcript.persisted - transcript.base  # how many of this list's own messages are the stored ones
    unsaved = list(transcript[stored_here:])
    if remote > transcript.persisted:
        if split:
            added = message_store.read(db, username, session_id, transcript.persisted, remote)
        else:
            added = (db["conversations"].find_one(
                match, {"_id": 0, "messages": {"$slice": [transcript.persisted, remote - transcript.persisted]}}
            ) or {}).get("messages", [])
        transcript[:] = list(transcript[:stored_here]) + _deserialize_messages(added) + unsaved
        transcript.persisted = remote
        logger.info("Synced %s::%s: picked up messages saved elsewhere (now %d stored).", username, session_id, remote)
        return
    # Fewer stored than we believed: the conversation was cleared or deleted elsewhere. The database wins.
    fresh = load_session_messages(username, session_id)
    transcript[:] = list(fresh) + unsaved
    transcript.persisted = fresh.persisted
    transcript.base = fresh.base


def save_user_conversations(username: str, conversations: list) -> None:
    """Mirrors a user's full conversation list to the local JSON fallback."""
    with open(_get_conversations_file_path(username), "w") as f:
        json.dump(conversations, f, indent=2)


def save_conversation_turn(username: str, session_id: str, messages: list) -> dict:
    """
    Upserts ONE conversation thread, auto-titling it from the first human message.

    With Mongo as the store and a TranscriptMessages list, only the messages not yet stored are
    appended ($push), never the whole list rewritten: a stale in-memory copy then can't delete what
    another process saved. A plain list (or one shorter than what is stored, i.e. an intentional
    clear) still replaces the whole transcript, as before. A split thread keeps its messages one
    document each instead (backend/utils/message_store.py), with the same two rules."""
    serialized_messages = _serialize_messages(messages)
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()

    db = get_db()
    # With Mongo as the store, only this thread's title/created_at are needed — not every thread's
    # full message list — and the local JSON mirror (rewritten in full on every turn) is skipped.
    # The JSON file is only the store when there is no database.
    if db is not None:
        all_conversations = None
        existing = db["conversations"].find_one(
            {"username": username, "session_id": session_id}, {"_id": 0, "title": 1, "created_at": 1, "split": 1}
        )
    else:
        all_conversations = load_user_conversations(username)
        existing = next((c for c in all_conversations if c.get("session_id") == session_id), None)

    title = existing.get("title") if existing else None
    if not title:
        first_human = next((m for m in serialized_messages if m.get("type") == "human"), None)
        title = (first_human["content"].strip()[:40] if first_human else "") or "New conversation"

    doc = {
        "username": username,
        "session_id": session_id,
        "title": title,
        "created_at": existing.get("created_at") if existing else now,
        "updated_at": now,
        "messages": serialized_messages,
    }

    if db is not None:
        match = {"username": username, "session_id": session_id}
        base = messages.base if isinstance(messages, TranscriptMessages) else 0
        append_only = isinstance(messages, TranscriptMessages) and messages.persisted - base <= len(serialized_messages)
        if base and not append_only:
            # Only the end of the thread is in memory, so a list shorter than what it stored cannot be written back as "the whole transcript": that would
            # delete everything before it. Nothing in the app removes messages from a live thread, so this is a bug if it ever happens; do no harm.
            logger.warning("Not saving %s::%s: the in-memory thread is shorter than what it loaded, and only its tail is held.", username, session_id)
            return doc
        split = bool(existing.get(message_store.SPLIT)) if existing is not None else message_store.new_thread_is_split(db)      # an existing thread keeps its shape
        if split:
            _save_split(db, match, doc, serialized_messages[messages.persisted - base:] if append_only else None)
        elif append_only:
            delta = serialized_messages[messages.persisted - base:]
            update = {
                "$set": {"updated_at": now},
                "$setOnInsert": {"title": title, "created_at": doc["created_at"]},
            }
            if delta:
                update["$push"] = {"messages": {"$each": delta}}
            else:
                update["$setOnInsert"]["messages"] = []
            db["conversations"].update_one(match, update, upsert=True)
        else:
            message_store.delete(db, username, session_id)      # any copy a half-finished move left behind must not outlive a clear
            db["conversations"].update_one(match, {"$set": doc}, upsert=True)
        if isinstance(messages, TranscriptMessages):
            messages.persisted = base + len(serialized_messages)
        return doc

    remaining = [c for c in all_conversations if c.get("session_id") != session_id]
    remaining.append(doc)
    save_user_conversations(username, remaining)
    if isinstance(messages, TranscriptMessages):
        messages.persisted = len(serialized_messages)
    return doc


def _save_split(db, match: dict, doc: dict, delta: list | None) -> None:
    """Saves a thread whose messages are one document each: `delta` is what to add, or None to replace them all with doc["messages"] (a clear)."""
    username, session_id = match["username"], match["session_id"]
    if delta is None:
        message_store.replace(db, username, session_id, doc["messages"])
        # The old array, kept as the way back until the move is finished, is emptied too: what was cleared is gone from both places.
        db["conversations"].update_one(match, {"$set": {**doc, "messages": [], message_store.SPLIT: True, "moved_count": 0}}, upsert=True)
        return
    db["conversations"].update_one(
        match,
        {"$set": {"updated_at": doc["updated_at"]}, "$setOnInsert": {"title": doc["title"], "created_at": doc["created_at"], message_store.SPLIT: True}},
        upsert=True,
    )
    message_store.append(db, username, session_id, delta)


def delete_user_conversation(username: str, session_id: str) -> bool:
    db = get_db()
    if db is not None:
        message_store.delete(db, username, session_id)      # first, so a failure never leaves messages with no thread to delete them by
        # The delete itself says whether anything was there; reading every thread the user has ever had to find out took minutes.
        return db["conversations"].delete_one({"username": username, "session_id": session_id}).deleted_count > 0

    # Determine whether the conversation exists BEFORE deleting it — if we delete from Mongo
    # first, the very next load_user_conversations() call re-reads Mongo and would never see
    # the (now-gone) row, making this always report "not found" even on a successful delete.
    all_conversations = load_user_conversations(username)
    remaining = [c for c in all_conversations if c.get("session_id") != session_id]
    existed = len(remaining) != len(all_conversations)

    if not existed:
        return False

    save_user_conversations(username, remaining)
    return True


def format_history_as_text(messages) -> str:
    """Formats the LangChain history array into a clean text transcript block for the prompt."""
    formatted = []
    previous = None
    kept_page = page_requests.page_to_keep(messages)      # a page's code is long: only the newest stays, so it can be changed (backend/utils/page_requests.py)
    for msg in messages:
        if isinstance(msg, (HumanMessage, AIMessage)):
            # A long pause between two messages is part of what happened, and the text alone hides it.
            marker = history_gap_marker(previous, msg) if previous is not None else ""
            if marker:
                formatted.append(marker)
            previous = msg
        if isinstance(msg, HumanMessage):
            formatted.append(f"User: {msg.content}")
        elif isinstance(msg, AIMessage):
            formatted.append(f"Assistant: {msg.content if msg is kept_page or not page_requests.has_page(msg) else page_requests.without_pages(msg)}")
    return "\n".join(formatted)

def save_correction(username: str, user_prompt: str, bad_response: str, reason: str, tag: str, rating: str = "negative", source: str = "user", voice: Optional[Dict[str, Any]] = None) -> None:
    """Writes a correction/feedback record, shared by the manual feedback endpoint and the
    reward evaluator's self-correction path. The rating is stored as "positive" or "negative"
    (the page sends "like"/"dislike"; see backend/utils/correction_kinds.py) and `source` says who
    gave it ("user", or "evaluator" for the answer checker) so the Sonic Health page can tell them apart. `voice` is the stamp of the reply being rated (which voice wrote it and which examples and notes
    it was shown: backend/utils/reply_stamp.py), kept so feedback can be counted by voice; ids and labels only."""
    db = get_db()
    if db is None or is_guest(username):          # the shared guest's feedback would be shown to the next visitor (backend/utils/guest_names.py)
        return
    stamp = reply_stamp.clean(voice)
    db["corrections"].insert_one({
        "id": str(uuid.uuid4()),
        "username": username,
        "user_prompt": user_prompt,
        "bad_response": bad_response[:400],
        "reason": reason,
        "tag": tag,
        "rating": correction_kinds.normalize_rating(rating),
        "source": source if source in (correction_kinds.USER, correction_kinds.EVALUATOR) else correction_kinds.USER,
        "embedding": embed_text(user_prompt),
        "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        **({reply_stamp.KEY: stamp} if stamp else {}),
    })


def _from_people(corrections) -> list:
    """Only what a person said. The answer checker's redos are stored too, but nobody has confirmed them, so they are never shown back to the model: a wrong one taught Sonic to avoid a reply that was right."""
    return [c for c in corrections if correction_kinds.source(c) == correction_kinds.USER]


def _fetch_relevant_corrections_by_substring(db, username: str, question: str) -> tuple:
    """The original matching mechanism — a literal substring match on the first 30 characters of
    the question. Kept only as a fallback for when embedding generation is unavailable (mirrors
    save_user_fact's own embeddings-unavailable fallback in memory_utils.py), since it only ever
    surfaces a past correction when a future question is worded almost identically."""
    clean_prompt = question.strip()[:30]
    if not clean_prompt:
        return [], []

    pattern = re.compile(re.escape(clean_prompt), re.IGNORECASE)

    matches = _from_people(db["corrections"].find({"username": username, "user_prompt": pattern}))
    past_negatives = [c for c in matches if correction_kinds.polarity(c) == correction_kinds.NEGATIVE][:2]
    past_positives = [c for c in matches if correction_kinds.polarity(c) == correction_kinds.POSITIVE][:1]

    return past_negatives, past_positives


def _fetch_relevant_corrections_by_embedding(db, username: str, question_embedding) -> tuple:
    """Semantic matching — the same embed_text + cosine_similarity pattern
    fetch_relevant_user_facts (memory_utils.py) already uses, so a differently-phrased but
    semantically identical question actually surfaces a past mistake instead of needing
    near-identical wording. Negatives and positives are ranked independently (not a single
    overall ranking then split), matching the original substring version's own independence
    between the two categories. Corrections saved before this change have no stored embedding
    and are simply skipped, the same way memory_utils._find_best_embedding_match skips facts
    with no embedding — nothing to migrate, they just age out as newer corrections accumulate."""
    all_corrections = _from_people(db["corrections"].find({"username": username}))
    if not all_corrections:
        return [], []

    def _ranked(rating_filter) -> list:
        scored = []
        for corr in all_corrections:
            if not rating_filter(corr):
                continue
            embedding = corr.get("embedding")
            if not embedding or _too_bare(corr.get("user_prompt")):
                continue
            sim = cosine_similarity(question_embedding, embedding)
            if sim >= CORRECTION_SIMILARITY_THRESHOLD:
                scored.append((sim, corr))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [corr for _, corr in scored]

    past_negatives = _ranked(lambda c: correction_kinds.polarity(c) == correction_kinds.NEGATIVE)[:2]
    past_positives = _ranked(lambda c: correction_kinds.polarity(c) == correction_kinds.POSITIVE)[:1]
    return past_negatives, past_positives


def fetch_relevant_corrections(username: str, question: str) -> str:
    db = get_db()
    if db is None or not question or _too_bare(question) or is_guest(username):
        return ""

    try:
        question_embedding = embed_text(question.strip())
        if question_embedding is not None:
            past_negatives, past_positives = _fetch_relevant_corrections_by_embedding(db, username, question_embedding)
        else:
            # Embeddings unavailable for some reason — fall back to the old substring check
            # rather than surfacing nothing at all.
            past_negatives, past_positives = _fetch_relevant_corrections_by_substring(db, username, question)

        # If nothing is found, return empty string
        if not past_negatives and not past_positives:
            return ""

        context_string = ""

        # 4. Inject Negative Guardrails
        if past_negatives:
            context_string += "\n\nCRITICAL GUARDRAILS (Avoid past errors for this prompt):\n"
            for idx, corr in enumerate(past_negatives, 1):
                tag = corr.get("tag", "general")
                reason = corr.get("reason", "Inaccurate output")
                bad_response = corr.get("bad_response", "")[:150]
                context_string += f"- Rule {idx} [{tag}]: Do NOT generate responses like: '{bad_response}'. Reason: {reason}\n"

        # 5. Inject Positive Examples (Golden Q&A)
        if past_positives:
            context_string += "\n\nPREFERRED EXAMPLES (Replicate this style/content):\n"
            for idx, corr in enumerate(past_positives, 1):
                # Note: The good text is stored under the 'bad_response' key based on the frontend payload
                good_response = corr.get("bad_response", "")[:250] 
                context_string += f"- Example {idx}: Aim for a response like: '{good_response}'\n"

        return context_string

    except Exception as e:
        # Gracefully log and fallback so a DB lookup error NEVER breaks chat streaming
        logger.warning(f"[GUARDRAIL WARNING] Could not fetch corrections: {e}")
        return ""

# A label the model puts in front of the note ("SUMMARY: ...", "**Note:** ..."): it copies the last word of the prompt. Stored, it
# was embedded into every note and made unrelated notes look alike. Only a leading label followed by a colon is removed.
_NOTE_LABEL = re.compile(r"""^[\s*_#>\-"']*(?:summary|note)[\s*_]*:[\s*_]*""", re.IGNORECASE)


def strip_note_label(text: str) -> str:
    return _NOTE_LABEL.sub("", text or "", count=1).strip()


async def summarize_turn(question: str, answer: str, llm=None, *, previous_reply: str = "", known_text: str = "", report: Optional[dict] = None) -> Optional[str]:
    """The one-sentence long-term memory note for a finished turn, or None when it is not worth remembering. Shared by
    index_conversation_turn and backend/evals/memory_eval.py, so the eval measures exactly what the app writes.

    Every note passes the grounding check (backend/utils/memory_grounding.py): a sentence carrying a time, number, weekday, month or assistant-introduced name that the
    person did not give is taken out, and a note with nothing left is not saved. `previous_reply` is the assistant's message before this turn (a bare "yes" confirms
    only an explicit question in it), `known_text` what is already known about the person (so a name Sonic holds is not "new"). `report`, when given, is filled with
    {"dropped": sentences removed, "kinds": the kinds of detail}: counts only, never text."""
    call = llm or lite_llm.ainvoke
    before = volunteer.without_take(previous_reply)[-400:]          # without it a reply to a question reads as anything: "its about a girl who..." was saved as a story they are writing (2026-12-12)
    summary_resp = await call(MEMORY_TURN_SUMMARY_PROMPT.format(before=before or "(nothing)", question=question[:500], answer=answer[:1000]))
    raw_content = summary_resp.content if hasattr(summary_resp, "content") else str(summary_resp)
    if isinstance(raw_content, list):
        summary_text = "".join([b.get("text", "") if isinstance(b, dict) else str(b) for b in raw_content])
    else:
        summary_text = str(raw_content)
    summary_text = strip_note_label(summary_text)
    if not summary_text or summary_text.upper().rstrip(".") == "NONE":
        return None
    checked = memory_grounding.ground_note(summary_text, user_text=question, assistant_text=answer, previous_reply=previous_reply, known_text=known_text, names_anywhere=True, check_days=True)
    if report is not None:
        report["dropped"], report["kinds"] = checked.dropped, list(checked.kinds)
    return checked.text


def _known_vocabulary(username: str) -> str:
    """What is already known about the person, as one string of their saved facts (the facts are cached in memory, so this is cheap after the first read): a name
    Sonic already holds is not a new detail. Empty on any failure: the check then treats such a name as new, which only costs a note."""
    try:
        from backend.utils.memory_utils import load_user_facts

        return " ".join(f.fact for f in load_user_facts(username))
    except Exception:
        return ""


def _user_timezone(username: str) -> Optional[str]:
    """The person's stored timezone, or None (the default is then used) when it cannot be read: dating a note must never stop it being saved."""
    try:
        from backend.utils.user_settings_utils import get_user_timezone

        return get_user_timezone(username)
    except Exception:
        return None


async def index_conversation_turn(vector_store, username: str, question: str, answer: str, session_id: Optional[str] = None, previous_reply: str = ""):
    """Fire-and-forget: summarizes a completed turn and embeds it into the user's semantic memory.
    Meant to be called via asyncio.create_task off the response-streaming critical path;
    failures are logged, never raised, so they can never break chat streaming."""
    if is_guest(username):
        return          # no note, and no model call to write one: the shared guest keeps nothing between visits (backend/utils/guest_names.py)
    if vector_store is None or not answer:
        logger.debug("[MemoryIndex] Skipping turn index for %s: no vector store or empty answer.", username)
        return
    try:
        answer = page_requests.without_pages(answer)      # a note is about what was said, never a page's code
        previous_reply = page_requests.without_pages(previous_reply)
        known_text = await asyncio.to_thread(_known_vocabulary, username)
        report: dict = {}
        summary_text = await summarize_turn(question, answer, previous_reply=previous_reply, known_text=known_text, report=report)
        if report.get("dropped"):
            # Counts only: how many sentences were kept out because they carried a detail the person never gave, and of what kinds. Never the text.
            logger.info("[MemoryIndex] Grounding check removed %d sentence(s) from a note (%s).", report["dropped"], ", ".join(report.get("kinds") or []))
            counts = {"memory_note_dropped" if summary_text is None else "memory_note_trimmed": 1}
            try:
                from backend.utils.self_counters import record_turn_counts

                await asyncio.to_thread(record_turn_counts, counts)
            except Exception:
                logger.warning("[MemoryIndex] could not count the grounding check.", exc_info=True)
        if summary_text is None:
            logger.info("[MemoryIndex] Turn for %s judged not worth remembering; no chunk stored.", username)
            return
        # "tonight" and "Friday" get the date they meant, in the person's own timezone, so the note is still right on the day after (backend/utils/date_resolve.py).
        summary_text = date_resolve.annotate_dates(summary_text, await asyncio.to_thread(_user_timezone, username))
        await asyncio.to_thread(embed_and_store_memory_chunk, vector_store, username, summary_text, source_type="conversation_turn", source_ref=session_id)
        logger.info("[MemoryIndex] Embedded memory chunk for %s (%d chars).", username, len(summary_text))
        await maybe_trigger_compaction(get_db(), vector_store, username)
    except Exception:
        logger.exception("[MemoryIndex] Failed to index conversation turn for %s", username)

def extract_target_repo(payload: dict) -> str | None:
    repo_value = payload.get("repository") or payload.get("repo") or payload.get("target_repo") or payload.get("tag")
    if isinstance(repo_value, dict):
        return repo_value.get("full_name") or repo_value.get("name") or repo_value.get("repo")
    if repo_value:
        return str(repo_value).strip() or None
    return None


async def resolve_app_ingest_repo(db, payload: dict, app_id: str | None, app_default_repo: str | None) -> str:
    explicit_repo = extract_target_repo(payload)
    if explicit_repo:
        return explicit_repo

    service_name = (payload.get("service_name") or payload.get("service") or payload.get("source_service") or "").strip()
    if service_name:
        if app_id:
            scoped = await db["service_registry"].find_one({"service_name": service_name, "app_id": app_id})
            if scoped and scoped.get("repo"):
                return scoped["repo"]

        global_entry = await db["service_registry"].find_one({"service_name": service_name})
        if global_entry and global_entry.get("repo"):
            return global_entry["repo"]

    if app_default_repo:
        return app_default_repo

    return DEFAULT_TARGET_REPO


async def validate_app_ingest_identity(db, app_id: str | None, ingest_secret: str) -> dict:
    if app_id:
        client = await db["ingest_clients"].find_one({"app_id": app_id, "enabled": True})
        if not client:
            raise HTTPException(status_code=401, detail="Unknown or disabled app client.")
        if client.get("secret") != ingest_secret:
            raise HTTPException(status_code=401, detail="Invalid app secret.")
        return client

    if not LEGACY_INGEST_SECRET:
        raise HTTPException(status_code=401, detail="Legacy ingest secret is not configured.")

    if ingest_secret != LEGACY_INGEST_SECRET:
        raise HTTPException(status_code=401, detail="Invalid ingest secret.")

    return {}

DEFAULT_TARGET_REPO_FALLBACK = "summonshenron/SAAPP"


def pick_repo_from_metadata(metadata: Optional[Dict[str, Any]]) -> Optional[str]:
    if not isinstance(metadata, dict):
        return None

    for key in ("repository", "repo", "target_repo"):
        value = metadata.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()

    tags = metadata.get("tags")
    if isinstance(tags, dict):
        for key in ("repository", "repo", "target_repo"):
            value = tags.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()

    if isinstance(tags, list):
        for item in tags:
            if isinstance(item, str) and "/" in item:
                return item.strip()

    extra = metadata.get("extra")
    if isinstance(extra, dict):
        for key in ("repository", "repo", "target_repo"):
            value = extra.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()

    return None


def resolve_target_repo(service_name: str, payload_repo: Optional[str], metadata: Optional[Dict[str, Any]]) -> tuple[str, str]:
    if isinstance(payload_repo, str) and payload_repo.strip():
        return payload_repo.strip(), "payload"

    metadata_repo = pick_repo_from_metadata(metadata)
    if metadata_repo:
        return metadata_repo, "metadata"

    default_repo = os.getenv("DEFAULT_TARGET_REPO", DEFAULT_TARGET_REPO_FALLBACK).strip() or DEFAULT_TARGET_REPO_FALLBACK
    return default_repo, "default"


def build_error_payload(
    exc: Exception,
    service_default: str = "saapp",
    source: str = "unknown",
    method: str = "N/A",
) -> Dict[str, Any]:
    """Helper to consistently format exception payloads for errAgent."""
    stack_trace = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    return {
        "service_name": os.getenv("ERRAGENT_SERVICE_NAME", service_default),
        "error_message": str(exc),
        "stack_trace": stack_trace,
        "environment": os.getenv("APP_ENV", os.getenv("ENVIRONMENT", "production")),
        "metadata": {
            "source": source,
            "method": method,
            "exception_type": exc.__class__.__name__,
        },
    }
