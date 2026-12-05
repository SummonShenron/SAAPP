"""A conversation's messages kept one document each (docs/message-storage-plan.md).

WHY. Every conversation was one document with all its messages in an array, and MongoDB refuses a document over 16 MB: on 2026-12-04 the largest was 7.2 MB, about 100 days from full.

SHAPE. `conversations` stays as the header, one per thread; `split: true` marks a thread whose messages are in `conversation_messages`: {username, session_id, seq, message}. `seq` is the message's absolute position, 0, 1, 2
with no gaps (the page, the in-memory tail and the conversation summary all count by position), and (username, session_id, seq) is unique. `message` holds the same fields an array entry had.

A thread without `split` is read and written as before; the move (backend/utils/message_move.py) switches threads one at a time. Everything here is blocking. Nothing here logs a message or a name.
"""
import random
import time
from typing import Any, Dict, List, Optional, Tuple

from pymongo.errors import BulkWriteError

COLLECTION = "conversation_messages"
SPLIT = "split"
# A save that loses a position waits a short random time before trying again, so writers do not keep meeting. Five tries with no wait lost a message in the 2026-12-04 rehearsal (three writers at once).
APPEND_ATTEMPTS = 12
RETRY_FIRST_SECONDS = 0.05
RETRY_MAX_SECONDS = 1.0
_DUPLICATE_KEY = 11000

_index_ready = False


def _key(username: str, session_id: str) -> Dict[str, str]:
    return {"username": username, "session_id": session_id}


def ensure_index(db: Any) -> None:
    """The unique position index: what stops two servers writing the same place. Made once per process; a failure is raised, since a save without it could not notice a collision."""
    global _index_ready
    if not _index_ready:
        db[COLLECTION].create_index([("username", 1), ("session_id", 1), ("seq", 1)], unique=True)
        _index_ready = True


def new_thread_is_split(db: Any) -> bool:
    """A new conversation starts split once the move has begun (any thread is split), so there is no setting to remember and nothing changes before it."""
    return db["conversations"].find_one({SPLIT: True}, {"_id": 1}) is not None


def count(db: Any, username: str, session_id: str) -> int:
    """One past the newest position, which is how many there are since positions have no gaps: one step along the index however long the thread. (Counting the documents would, after any gap, aim at a taken position forever.)"""
    newest = db[COLLECTION].find_one(_key(username, session_id), {"_id": 0, "seq": 1}, sort=[("seq", -1)])
    return int(newest["seq"]) + 1 if newest else 0


def stored_count(db: Any, username: str, session_id: str) -> Tuple[int, bool]:
    """(how many messages the conversation has stored, whether it is split), without reading a message. (0, False) when there is no such thread."""
    rows = list(db["conversations"].aggregate([
        {"$match": _key(username, session_id)},
        {"$project": {"_id": 0, SPLIT: 1, "n": {"$size": {"$ifNull": ["$messages", []]}}}},
    ]))
    if not rows:
        return 0, False
    if rows[0].get(SPLIT):
        return count(db, username, session_id), True
    return int(rows[0]["n"]), False


def read(db: Any, username: str, session_id: str, start: int = 0, end: Optional[int] = None) -> List[Dict[str, Any]]:
    """The messages at positions start <= seq < end, in order."""
    positions: Dict[str, int] = {"$gte": start}
    if end is not None:
        positions["$lt"] = end
    rows = db[COLLECTION].find({**_key(username, session_id), "seq": positions}, {"_id": 0, "message": 1}).sort("seq", 1)
    return [row["message"] for row in rows]


def last(db: Any, username: str, session_id: str, keep: int) -> Tuple[List[Dict[str, Any]], int]:
    """(the last `keep` messages in order, how many are stored in all), in one read: positions have no gaps, so the newest one says the total."""
    rows = list(db[COLLECTION].find(_key(username, session_id), {"_id": 0, "seq": 1, "message": 1}).sort("seq", -1).limit(max(keep, 1)))
    if not rows:
        return [], 0
    return [row["message"] for row in reversed(rows)], int(rows[0]["seq"]) + 1


def with_field(db: Any, username: str, session_id: str, name: str) -> List[Dict[str, Any]]:
    """{name: value} for each message that has that field, in order; the rest of the message is not read."""
    rows = db[COLLECTION].find({**_key(username, session_id), f"message.{name}": {"$exists": True}}, {"_id": 0, f"message.{name}": 1}).sort("seq", 1)
    return [row["message"] for row in rows]


def messages_of(db: Any, header: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Every message of the thread a `conversations` document describes, split or not."""
    if header.get(SPLIT):
        return read(db, header["username"], header["session_id"])
    return list(header.get("messages") or [])


def append(db: Any, username: str, session_id: str, messages: List[Dict[str, Any]]) -> None:
    """Adds `messages` after whatever is stored now (what `$push` did for an array). If another server takes a position first, the unique index refuses it and the rest is written after theirs."""
    pending = list(messages)
    if not pending:
        return
    ensure_index(db)
    for attempt in range(APPEND_ATTEMPTS):
        if attempt:
            time.sleep(random.uniform(0, min(RETRY_FIRST_SECONDS * 2 ** attempt, RETRY_MAX_SECONDS)))
        at = count(db, username, session_id)
        try:
            # In order, so a refusal leaves no gap: what went in is a prefix, and the rest is placed again.
            db[COLLECTION].insert_many([{**_key(username, session_id), "seq": at + i, "message": message} for i, message in enumerate(pending)], ordered=True)
            return
        except BulkWriteError as error:
            refused = error.details.get("writeErrors") or []
            if not refused or any(item.get("code") != _DUPLICATE_KEY for item in refused):
                raise
            pending = pending[int(error.details.get("nInserted", 0)):]
    raise RuntimeError("could not append messages: other writers kept taking the position")


def delete(db: Any, username: str, session_id: str) -> None:
    db[COLLECTION].delete_many(_key(username, session_id))


def replace(db: Any, username: str, session_id: str, messages: List[Dict[str, Any]]) -> None:
    """The thread's messages become exactly `messages` (a clear passes none)."""
    delete(db, username, session_id)
    append(db, username, session_id, messages)
