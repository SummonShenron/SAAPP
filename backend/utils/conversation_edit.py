"""Editing a message the person already sent (capability plan A1, 2026-12-07): the conversation is cut back to just before that message, and the new text is then sent as an ordinary turn.

WHAT THIS DOES. `rewind` finds one of the person's own messages, checks it is the message the page means, and deletes it and everything after it (the replies, any card waiting for an answer). It writes
nothing else: the new message goes through the normal chat path, so it is saved, answered and counted like any other. Later messages are dropped, not kept as a branch.

HOW THE MESSAGE IS NAMED. Not by position. The page does not know saved positions (it hides system markers, and unsaved notices sit among its messages), so it says "the person's Nth-from-last message,
whose words were these". `from_end` 0 is their last message. If the saved message at that place does not carry those words, nothing is deleted: the page was out of step with what is saved, and cutting the
wrong place would lose real messages.

TWO SHAPES. A thread whose messages are one document each (backend/utils/message_store.py) is cut with one delete by position; a thread still kept as an array is cut with `$push` and `$slice`; with no
database the thread list in the local file is cut. Memory saved from the dropped turns is left alone (the Memory page can remove it). Nothing here logs a message, a name or an id.
"""
import datetime
from typing import Any, Dict, List, Optional

from backend.utils import message_store
from backend.utils.conversation_search import plain_text

MAX_FROM_END = 49          # the page offers editing the last few messages only; this just bounds the lookup


class RewindError(Exception):
    """`code` is "not_found" (no such conversation, or fewer messages than asked for) or "changed" (the saved message at that place does not carry the words the page sent)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def same_words(a: Any, b: Any) -> bool:
    """Whether two messages carry the same words, ignoring spacing. Pure."""
    return " ".join(plain_text(a).split()) == " ".join(plain_text(b).split())


def human_position(messages: List[Dict[str, Any]], from_end: int) -> Optional[int]:
    """The position in `messages` of the person's `from_end`th message counting back from their last (0 = last), or None when there are not that many. Pure."""
    seen = 0
    for position in range(len(messages) - 1, -1, -1):
        message = messages[position]
        if isinstance(message, dict) and message.get("type") == "human":
            if seen == from_end:
                return position
            seen += 1
    return None


def rewind_list(messages: List[Dict[str, Any]], from_end: int, expected_text: str) -> int:
    """For a thread held as a list (the local file): the position it was cut to. Raises RewindError. Does not change `messages`; the caller keeps messages[:position]. Pure."""
    position = human_position(messages, from_end)
    if position is None:
        raise RewindError("not_found")
    if not same_words(messages[position].get("content"), expected_text):
        raise RewindError("changed")
    return position


def rewind(db: Any, username: str, session_id: str, from_end: int, expected_text: str, now: Optional[datetime.datetime] = None) -> Dict[str, int]:
    """Cuts one of this person's conversations back to just before their `from_end`th-from-last message, if it carries `expected_text`. Returns {"position": where it was cut, "removed": how many
    messages went}. Raises RewindError. Every query starts from `username`, which the caller takes from the sign-in. Blocking."""
    if not isinstance(from_end, int) or isinstance(from_end, bool) or not 0 <= from_end <= MAX_FROM_END:
        raise RewindError("not_found")
    stamp = (now or datetime.datetime.now(datetime.timezone.utc)).isoformat()
    match = {"username": username, "session_id": session_id}
    header = db["conversations"].find_one(match, {"_id": 0, message_store.SPLIT: 1})
    if header is None:
        raise RewindError("not_found")
    if header.get(message_store.SPLIT):
        rows = list(db[message_store.COLLECTION].find({**match, "message.type": "human"}, {"_id": 0, "seq": 1, "message.content": 1}).sort("seq", -1).skip(from_end).limit(1))
        if not rows:
            raise RewindError("not_found")
        position = int(rows[0]["seq"])
        if not same_words((rows[0].get("message") or {}).get("content"), expected_text):
            raise RewindError("changed")
        total = message_store.count(db, username, session_id)
        db[message_store.COLLECTION].delete_many({**match, "seq": {"$gte": position}})
        db["conversations"].update_one(match, {"$set": {"updated_at": stamp}})
        return {"position": position, "removed": max(total - position, 0)}
    doc = db["conversations"].find_one(match, {"_id": 0, "messages.type": 1, "messages.content": 1}) or {}
    messages = doc.get("messages") or []
    position = rewind_list(messages, from_end, expected_text)
    db["conversations"].update_one(match, {"$push": {"messages": {"$each": [], "$slice": position}}, "$set": {"updated_at": stamp}})
    return {"position": position, "removed": max(len(messages) - position, 0)}
