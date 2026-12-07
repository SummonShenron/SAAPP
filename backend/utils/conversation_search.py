"""Search across one person's saved conversations (capability plan A2, 2026-12-05): a word, and the conversations whose messages contain it, each with the line that matched.

HOW. A plain case-insensitive word search, no text index (the plan measured a scan of the largest conversation at under 0.1 s). Two storage shapes exist (backend/utils/message_store.py): a thread whose
messages are one document each in `conversation_messages` is grouped by thread on the server; a thread still kept as an array in `conversations` is searched on the server too, so no message text travels
here except the one matching line of each thread shown. One row per thread, newest threads first, at most MAX_RESULTS.

RULES. One person's, always: every query starts from `username`, which the caller takes from the sign-in and never from the request. Bounded: a short query is refused, a long one cut, and each query has a
time limit (a slow one comes back as timed_out, never a hang). Only the person's and Sonic's own messages are searched, not system markers. Only messages saved as plain text are matched (one saved as a list of parts is not). Nothing here logs a query, a name or a message.
"""
import logging
import re
from typing import Any, Dict, List, Optional

from pymongo.errors import PyMongoError

from backend.utils import message_store

logger = logging.getLogger("SASS Logger")

MIN_QUERY = 2
MAX_QUERY = 80
MAX_RESULTS = 20
MAX_TIME_MS = 3000
SNIPPET_CHARS = 160
SEARCHED_TYPES = ["human", "ai"]


def clean_query(raw: Any) -> str:
    """The text to search for: whitespace collapsed, cut to MAX_QUERY; "" when it is not text or shorter than MIN_QUERY. Pure."""
    if not isinstance(raw, str):
        return ""
    text = " ".join(raw.split())[:MAX_QUERY].strip()
    return text if len(text) >= MIN_QUERY else ""


def plain_text(content: Any) -> str:
    """A message's content as plain text: a string as it is, a list of parts as its text parts joined, anything else as ""."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(str(part.get("text", "")) if isinstance(part, dict) else str(part) for part in content)
    return ""


def snippet(content: Any, query: str, width: int = SNIPPET_CHARS) -> str:
    """About `width` characters of the message around the first place `query` appears (any case), on one line, with "…" where it was cut. Pure."""
    text = " ".join(plain_text(content).split())
    if len(text) <= width:
        return text
    at = text.lower().find(query.lower())
    at = 0 if at < 0 else at
    start = max(0, min(at - width // 4, len(text) - width))
    end = min(len(text), start + width)
    return ("…" if start else "") + text[start:end].strip() + ("…" if end < len(text) else "")


def _pattern(query: str) -> str:
    return re.escape(query)


def _split_hits(db: Any, username: str, pattern: str) -> List[Dict[str, Any]]:
    """[{_id: session_id, n: matches, seq: position of the newest match}] over the messages kept one document each."""
    pipeline = [
        {"$match": {"username": username, "message.type": {"$in": SEARCHED_TYPES}, "message.content": {"$regex": pattern, "$options": "i"}}},
        {"$group": {"_id": "$session_id", "n": {"$sum": 1}, "seq": {"$max": "$seq"}}},
    ]
    return list(db[message_store.COLLECTION].aggregate(pipeline, maxTimeMS=MAX_TIME_MS))


def array_pipeline(username: str, pattern: str) -> List[Dict[str, Any]]:
    """The stages that give {_id: session_id, n, seq} for threads that still keep their messages in an array on the thread's own document."""
    texts = {"$map": {"input": {"$ifNull": ["$messages", []]}, "as": "m", "in": {"$convert": {"input": "$$m.content", "to": "string", "onError": "", "onNull": ""}}}}
    types = {"$map": {"input": {"$ifNull": ["$messages", []]}, "as": "m", "in": "$$m.type"}}
    pipeline = [
        {"$match": {"username": username, f"{message_store.SPLIT}": {"$ne": True}}},
        {"$project": {"_id": 0, "session_id": 1, "texts": texts, "types": types}},
        {"$project": {"session_id": 1, "hits": {"$filter": {
            "input": {"$range": [0, {"$size": "$texts"}]}, "as": "i",
            "cond": {"$and": [
                {"$in": [{"$arrayElemAt": ["$types", "$$i"]}, SEARCHED_TYPES]},
                {"$regexMatch": {"input": {"$arrayElemAt": ["$texts", "$$i"]}, "regex": pattern, "options": "i"}},
            ]},
        }}}},
        {"$match": {"hits.0": {"$exists": True}}},
        {"$project": {"_id": "$session_id", "n": {"$size": "$hits"}, "seq": {"$max": "$hits"}}},
    ]
    return pipeline


def _array_hits(db: Any, username: str, pattern: str) -> List[Dict[str, Any]]:
    """The same rows over those threads."""
    return list(db["conversations"].aggregate(array_pipeline(username, pattern), maxTimeMS=MAX_TIME_MS))


def _lines(db: Any, username: str, shown: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """{session_id: the matching message ({type, content})} for the threads shown: one query for the split ones, one read each for the array ones."""
    found: Dict[str, Dict[str, Any]] = {}
    split_rows = [row for row in shown if row.get("split")]
    if split_rows:
        wanted = [{"session_id": row["session_id"], "seq": row["seq"]} for row in split_rows]
        for doc in db[message_store.COLLECTION].find({"username": username, "$or": wanted}, {"_id": 0, "session_id": 1, "message.type": 1, "message.content": 1}):
            found[doc["session_id"]] = doc.get("message") or {}
    for row in shown:
        if row.get("split"):
            continue
        doc = db["conversations"].find_one({"username": username, "session_id": row["session_id"]}, {"_id": 0, "messages": {"$slice": [row["seq"], 1]}}) or {}
        messages = doc.get("messages") or []
        found[row["session_id"]] = messages[0] if messages else {}
    return found


def _result(header: Dict[str, Any], hit: Dict[str, Any], message: Dict[str, Any], query: str) -> Dict[str, Any]:
    return {
        "session_id": header["session_id"],
        "title": header.get("title", "") or "",
        "updated_at": header.get("updated_at", "") or "",
        "seq": int(hit["seq"]),
        "who": "you" if message.get("type") == "human" else "sonic",
        "snippet": snippet(message.get("content"), query),
        "count": int(hit["n"]),
    }


def search_threads(threads: List[Dict[str, Any]], query: str) -> Dict[str, Any]:
    """The same search over whole threads already in memory (the file-backed fallback when there is no database). Pure."""
    needle = query.lower()
    rows = []
    for thread in threads:
        hits = [(i, m) for i, m in enumerate(thread.get("messages") or []) if isinstance(m, dict) and m.get("type") in SEARCHED_TYPES and needle in plain_text(m.get("content")).lower()]
        if hits:
            rows.append(_result(thread, {"seq": hits[-1][0], "n": len(hits)}, hits[-1][1], query))
    rows.sort(key=lambda r: str(r["updated_at"]), reverse=True)
    return {"results": rows[:MAX_RESULTS], "more": len(rows) > MAX_RESULTS, "timed_out": False}


def search(db: Any, username: str, raw_query: Any) -> Dict[str, Any]:
    """{results: [...], more: whether other threads matched too, timed_out: a query hit its time limit so the list may be missing threads}. `results` is [] for a query that is too short or has no match.
    Blocking: call it off the event loop."""
    query = clean_query(raw_query)
    if not query or not username:
        return {"results": [], "more": False, "timed_out": False}
    pattern = _pattern(query)
    hits: Dict[str, Dict[str, Any]] = {}
    timed_out = False
    for finder, is_split in ((_split_hits, True), (_array_hits, False)):
        try:
            for row in finder(db, username, pattern):
                hits[str(row["_id"])] = {"seq": row["seq"], "n": row["n"], "split": is_split}
        except PyMongoError:
            timed_out = True
            logger.warning("A conversation search query failed or ran out of time.")
    if not hits:
        return {"results": [], "more": False, "timed_out": timed_out}
    headers = list(db["conversations"].find({"username": username, "session_id": {"$in": list(hits)}}, {"_id": 0, "session_id": 1, "title": 1, "updated_at": 1}))
    headers.sort(key=lambda h: str(h.get("updated_at") or ""), reverse=True)
    shown = [{"session_id": h["session_id"], **hits[h["session_id"]]} for h in headers[:MAX_RESULTS]]
    lines = _lines(db, username, shown)
    by_id = {h["session_id"]: h for h in headers}
    results = [_result(by_id[row["session_id"]], row, lines.get(row["session_id"], {}), query) for row in shown]
    return {"results": results, "more": len(headers) > MAX_RESULTS, "timed_out": timed_out}
