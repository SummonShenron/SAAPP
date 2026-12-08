"""Branching a conversation (capability plan, 2026-12-08): everything up to and including one of Sonic's replies is copied into a NEW conversation, and the original is left exactly as it is.

HOW THE REPLY IS NAMED. Not by position: the page does not know saved positions (it hides system markers, and notices it drew itself sit among its messages). It says "Sonic's Nth-from-last reply, which
began like this". `from_end` 0 is the last reply. If the saved reply at that place does not begin the same way, nothing is copied (the page was out of step with what is saved).

WHAT IS COPIED. The messages, in the same storage shape new threads use (backend/utils/message_store.py). Each stored photo a copied message points at is copied too and the copy is pointed at, and the
text read out of each copied file (session_documents) is copied: deleting the original conversation removes ITS photos and file text, so a branch that still pointed at them would lose them. A photo that
cannot be copied is dropped from the copied message (its name stays), never left pointing at the original. The summary of older messages is copied by the caller when it covers no more than the branch.
Working notes, the coding plan, the graph's checkpoint and token counts start fresh. Nothing here logs a message, a name or an id.
"""
import copy
import datetime
import uuid
from typing import Any, Callable, Dict, List, Optional

from backend.utils import message_store
from backend.utils.conversation_search import plain_text

MAX_FROM_END = 999          # how far back the page may name a reply; this just bounds the lookup
MAX_COPY = 5000             # a branch longer than this is refused rather than copied (one press must not duplicate a huge thread)
MAX_TITLE = 60
SUFFIX = " (branch)"
START_CHARS = 200           # how much of a reply's beginning must match


class ForkError(Exception):
    """`code` is "not_found" (no such conversation, or fewer replies than asked for), "changed" (the saved reply there does not begin the way the page said) or "too_long"."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def same_start(saved: Any, shown: Any) -> bool:
    """Whether the saved reply and the one the page shows begin the same way, ignoring spacing. Only the beginning is compared (the page draws a reply from what streamed in, and its end can differ
    from what was saved); two empty replies match. Pure."""
    a, b = " ".join(plain_text(saved).split()), " ".join(plain_text(shown).split())
    if not a and not b:
        return True
    if not a or not b:
        return False
    n = min(len(a), len(b), START_CHARS)
    return a[:n] == b[:n]


def ai_position(messages: List[Dict[str, Any]], from_end: int) -> Optional[int]:
    """The position in `messages` of Sonic's `from_end`th reply counting back from its last (0 = last), or None when there are not that many. Pure."""
    seen = 0
    for position in range(len(messages) - 1, -1, -1):
        message = messages[position]
        if isinstance(message, dict) and message.get("type") == "ai":
            if seen == from_end:
                return position
            seen += 1
    return None


def cut_list(messages: List[Dict[str, Any]], from_end: int, expected_text: str) -> int:
    """For a thread held as a list: the position of the reply the branch ends with. Raises ForkError. Does not change `messages`. Pure."""
    position = ai_position(messages, from_end)
    if position is None:
        raise ForkError("not_found")
    if not same_start(messages[position].get("content"), expected_text):
        raise ForkError("changed")
    if position + 1 > MAX_COPY:
        raise ForkError("too_long")
    return position


def branch_title(title: Any) -> str:
    """The new conversation's title: the old one, then " (branch)", cut so the whole stays short. Pure."""
    base = " ".join(str(title or "").split()) or "New conversation"
    if base.endswith(SUFFIX):
        return base[:MAX_TITLE]
    return base[:max(MAX_TITLE - len(SUFFIX), 1)] + SUFFIX


def file_names(messages: List[Dict[str, Any]]) -> List[str]:
    """The names of every file the messages carried, in order, once each. Pure."""
    names: List[str] = []
    for message in messages:
        found = list(message.get("attachment_names") or [])
        found += [a.get("filename") for a in message.get("attachments") or [] if isinstance(a, dict)]
        for name in found:
            if name and name not in names:
                names.append(str(name))
    return names


def repoint_photos(messages: List[Dict[str, Any]], copy_photo: Optional[Callable[[str], Optional[str]]]) -> Dict[str, int]:
    """Changes the copied messages (in place) so each stored photo they point at is a copy of their own: `copy_photo(old id)` returns the new id or None. A photo with no copy is dropped from the message.
    Returns {"photos": how many were pointed at a copy, "dropped": how many had to be dropped}."""
    done = {"photos": 0, "dropped": 0}
    for message in messages:
        kept = []
        for attachment in message.get("attachments") or []:
            if not isinstance(attachment, dict) or not attachment.get("gridfs_id"):
                kept.append(attachment)
                continue
            new_id = copy_photo(str(attachment["gridfs_id"])) if copy_photo else None
            if new_id:
                kept.append({**attachment, "gridfs_id": new_id})
                done["photos"] += 1
            else:
                done["dropped"] += 1
        if "attachments" in message:
            if kept:
                message["attachments"] = kept
            else:
                del message["attachments"]
    return done


def copy_documents(db: Any, username: str, session_id: str, new_session_id: str, names: List[str]) -> int:
    """Copies the text read out of the named files into the new conversation. How many were copied. Blocking."""
    if not names:
        return 0
    wanted, copied = set(names), 0
    for row in list(db["session_documents"].find({"username": username, "session_id": session_id}, {"_id": 0})):
        if row.get("filename") in wanted:
            db["session_documents"].update_one(
                {"username": username, "session_id": new_session_id, "filename": row["filename"]},
                {"$set": {**row, "session_id": new_session_id}},
                upsert=True,
            )
            copied += 1
    return copied


def fork(db: Any, username: str, session_id: str, from_end: int, expected_text: str, copy_photo: Optional[Callable[[str], Optional[str]]] = None,
         now: Optional[datetime.datetime] = None, new_session_id: Optional[str] = None) -> Dict[str, Any]:
    """Copies this person's conversation, up to and including Sonic's `from_end`th-from-last reply (if it begins with `expected_text`), into a new conversation of theirs. Returns
    {"session_id", "title", "copied": messages copied, "photos", "dropped", "documents"}. Raises ForkError. Every query starts from `username`, which the caller takes from the sign-in. Blocking."""
    if not isinstance(from_end, int) or isinstance(from_end, bool) or not 0 <= from_end <= MAX_FROM_END:
        raise ForkError("not_found")
    stamp = (now or datetime.datetime.now(datetime.timezone.utc)).isoformat()
    match = {"username": username, "session_id": session_id}
    header = db["conversations"].find_one(match, {"_id": 0, "title": 1, message_store.SPLIT: 1, "messages": 1})
    if header is None:
        raise ForkError("not_found")
    if header.get(message_store.SPLIT):
        rows = list(db[message_store.COLLECTION].find({**match, "message.type": "ai"}, {"_id": 0, "seq": 1, "message.content": 1}).sort("seq", -1).skip(from_end).limit(1))
        if not rows:
            raise ForkError("not_found")
        position = int(rows[0]["seq"])
        if not same_start((rows[0].get("message") or {}).get("content"), expected_text):
            raise ForkError("changed")
        if position + 1 > MAX_COPY:
            raise ForkError("too_long")
        kept = copy.deepcopy(message_store.read(db, username, session_id, 0, position + 1))
    else:
        messages = header.get("messages") or []
        kept = copy.deepcopy(messages[:cut_list(messages, from_end, expected_text) + 1])
    names = file_names(kept)
    photos = repoint_photos(kept, copy_photo)
    new_id = new_session_id or str(uuid.uuid4())
    title = branch_title(header.get("title"))
    new_match = {"username": username, "session_id": new_id}
    document = {"username": username, "session_id": new_id, "title": title, "created_at": stamp, "updated_at": stamp}
    # The messages go in before the conversation appears in the list, so a failure part-way leaves nothing the person can open half-made.
    if message_store.new_thread_is_split(db):
        message_store.append(db, username, new_id, kept)
        db["conversations"].update_one(new_match, {"$set": {**document, "messages": [], message_store.SPLIT: True, "moved_count": 0}}, upsert=True)
    else:
        db["conversations"].update_one(new_match, {"$set": {**document, "messages": kept}}, upsert=True)
    documents = copy_documents(db, username, session_id, new_id, names)
    return {"session_id": new_id, "title": title, "copied": len(kept), "photos": photos["photos"], "dropped": photos["dropped"], "documents": documents}
