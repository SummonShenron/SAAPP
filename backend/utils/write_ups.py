"""The short write-ups Sonic makes on its own about something the person brought up (the work is in backend/services/write_up_service.py): what may be
looked into, what a write-up may claim, where they are kept and what the Tasks page shows. No model and no web here.

Rules, each checked by code: a topic must quote the person's own words; health, legal, money, loss, therapy and substances never go in; the search wording
carries no address, link or number that could be theirs; a claim is kept only when it names a page it came from and its numbers are on that page. A write-up
is shown to the person and nothing else: nothing is sent, posted or saved anywhere outside Sonic.
"""
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from backend.utils import goal_guard, open_loops, profile_utils, user_tasks

COLLECTION = "sonic_write_ups"
LOOKS_COLLECTION = "sonic_write_up_looks"          # one row per person per day: what came of looking

WRITTEN, NOTHING, FAILED = "written", "nothing", "failed"
DEFAULT_PER_WEEK = 5                   # a look happens at most once a day, so seven is the most there can be
KEEP_DAYS = 90
REST_AFTER_UNOPENED = 2                # this many newest ones never opened: stop writing for a while
REST_DAYS = 7
MAX_LINES = 30
LINE_CHARS = 300
MIN_POINTS = 2
MAX_POINTS = 6
POINT_CHARS = 400
TITLE_CHARS = 80
QUERY_CHARS = 120
QUOTE_CHARS = 200

_EMAIL_RE = re.compile(r"\S+@\S+")
_LONG_NUMBER_RE = re.compile(r"\d[\d\s().-]{6,}\d")
_LINK_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")


def per_week() -> int:
    """SONIC_WRITE_UPS_PER_WEEK: how many for one person in seven days; 0 turns them off."""
    try:
        return max(0, int(os.getenv("SONIC_WRITE_UPS_PER_WEEK", "").strip() or DEFAULT_PER_WEEK))
    except ValueError:
        return DEFAULT_PER_WEEK


def _flat(text: Any, limit: int) -> str:
    return " ".join(str(text or "").split())[:limit]


def private(text: str, profile: Optional[Dict[str, Any]] = None) -> bool:
    """Whether something is left out altogether: the sensitive subjects, substances and care, and what they asked not to be brought up."""
    return bool(open_loops.is_sensitive(text) or goal_guard.families_in(text) or profile_utils.touches_avoided(text, profile))


def own_lines(lines: List[str], profile: Optional[Dict[str, Any]] = None) -> List[str]:
    """What the person said, newest last, without the private ones. The whole line goes when any of it is private."""
    kept = [_flat(line, LINE_CHARS) for line in lines if str(line or "").strip() and not private(str(line), profile)]
    return kept[-MAX_LINES:]


def _words(text: Any) -> str:
    return " ".join(re.findall(r"[a-z0-9']+", str(text or "").lower().replace("’", "'")))


def check_pick(pick: Any, lines: List[str], done_titles: List[str], profile: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, str]]:
    """{"title", "query", "quote"} when the model's choice can be acted on, else None. The quote must be the person's words, not the model's."""
    if not isinstance(pick, dict):
        return None
    title, query, quote = _flat(pick.get("title"), TITLE_CHARS), _flat(pick.get("query"), QUERY_CHARS), _flat(pick.get("quote"), QUOTE_CHARS)
    said = _words(quote)
    if not title or len(query) < 8 or len(said.split()) < 2 or not any(f" {said} " in f" {_words(line)} " for line in lines):
        return None
    if any(private(text, profile) for text in (title, query, quote)):
        return None
    if user_tasks.problems_with_text(title, query) or _EMAIL_RE.search(query) or _LONG_NUMBER_RE.search(query):
        return None
    if _words(title) in {_words(done) for done in done_titles}:
        return None
    return {"title": _LINK_RE.sub("", title).strip(), "query": query, "quote": quote}


def _numbers(text: str) -> set:
    return {number.replace(",", "") for number in _NUMBER_RE.findall(text or "")}


def check_points(points: Any, pages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The claims that can be kept: each names at least one of the pages it was given, and every number in it is on a page it names."""
    kept = []
    for point in points if isinstance(points, list) else []:
        if not isinstance(point, dict):
            continue
        text = _LINK_RE.sub("", _flat(point.get("text"), POINT_CHARS)).strip()
        named = point.get("sources") if isinstance(point.get("sources"), list) else []
        # Kept to whole numbers before repeats are dropped: the model can send anything here, and a list inside the list cannot be compared.
        numbers = list(dict.fromkeys(n for n in named if isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= len(pages)))
        if not text or not numbers:
            continue
        there = _numbers(" ".join(f"{pages[n - 1].get('title', '')} {pages[n - 1].get('text', '')}" for n in numbers))
        if not _numbers(text) <= there:
            continue
        kept.append({"text": text, "sources": numbers})
    return kept[:MAX_POINTS]


# ---------------------------------------------------------------------------------------------------------------
# Keeping them
# ---------------------------------------------------------------------------------------------------------------

def of(db, username: str) -> List[Dict[str, Any]]:
    """Theirs, newest first. Blocking."""
    return sorted(db[COLLECTION].find({"username": username}), key=lambda d: str(d.get("created_at", "")), reverse=True)


def save(db, username: str, pick: Dict[str, str], points: List[Dict[str, Any]], pages: List[Dict[str, Any]], next_step: str, now: datetime) -> Dict[str, Any]:
    doc = {
        "id": uuid.uuid4().hex[:12], "username": username, "title": pick["title"], "quote": pick["quote"], "query": pick["query"],
        "points": [{"text": p["text"], "sources": [{k: pages[n - 1][k] for k in ("url", "title", "domain")} for n in p["sources"]]} for p in points],
        "next_step": _LINK_RE.sub("", _flat(next_step, 200)).strip(), "created_at": now.astimezone(timezone.utc).isoformat(), "opened_at": None, "told": False,
        "expires_at": now + timedelta(days=KEEP_DAYS),
    }
    db[COLLECTION].insert_one(dict(doc))
    return doc


def resting(docs: List[Dict[str, Any]], now: datetime) -> bool:
    """Whether to stop for now: the newest ones were never opened, and it has not been long."""
    newest = docs[:REST_AFTER_UNOPENED]
    if len(newest) < REST_AFTER_UNOPENED or any(doc.get("opened_at") for doc in newest):
        return False
    return str(newest[0].get("created_at", "")) > (now - timedelta(days=REST_DAYS)).astimezone(timezone.utc).isoformat()


def this_week(docs: List[Dict[str, Any]], now: datetime) -> int:
    since = (now - timedelta(days=7)).astimezone(timezone.utc).isoformat()
    return sum(1 for doc in docs if str(doc.get("created_at", "")) > since)


def untold(db, username: str) -> Optional[Dict[str, Any]]:
    """The oldest one the person has neither opened nor been told about. Blocking."""
    waiting = [doc for doc in of(db, username) if not doc.get("told") and not doc.get("opened_at")]
    return waiting[-1] if waiting else None


def mark_told(db, username: str, write_up_id: str) -> None:
    db[COLLECTION].update_one({"username": username, "id": write_up_id}, {"$set": {"told": True}})


def mark_opened(db, username: str, write_up_id: str, now: Optional[datetime] = None) -> bool:
    """Marks it read and counts it. True the first time."""
    doc = db[COLLECTION].find_one({"username": username, "id": write_up_id})
    if not doc or doc.get("opened_at"):
        return False
    db[COLLECTION].update_one({"username": username, "id": write_up_id}, {"$set": {"opened_at": (now or datetime.now(timezone.utc)).isoformat()}})
    from backend.utils.self_counters import record_turn_counts

    record_turn_counts({"write_up_opened": 1})
    return True


def delete(db, username: str, write_up_id: str) -> bool:
    return bool(db[COLLECTION].delete_one({"username": username, "id": write_up_id}).deleted_count)


def forget_all(username: str) -> None:
    from backend.utils.db_utils import get_db

    db = get_db()
    if db is None or not username:
        return
    db[COLLECTION].delete_many({"username": username})
    db[LOOKS_COLLECTION].delete_many({"username": username})


def last_look(db, username: str) -> Optional[Dict[str, Any]]:
    rows = list(db[LOOKS_COLLECTION].find({"username": username}))
    return max(rows, key=lambda row: str(row.get("at", ""))) if rows else None


def record_look(db, username: str, day: str, outcome: str, now: datetime, title: str = "", reason: str = "") -> None:
    db[LOOKS_COLLECTION].update_one(
        {"username": username, "day": day},
        {"$set": {"outcome": outcome, "title": title, "reason": reason, "at": now.astimezone(timezone.utc).isoformat()},
         "$setOnInsert": {"expires_at": now + timedelta(days=KEEP_DAYS)}},
        upsert=True,
    )


def page(db, username: str) -> Dict[str, Any]:
    """What the Tasks page shows: the write-ups, and what came of the last look. Blocking."""
    look = last_look(db, username)
    fields = ("id", "title", "quote", "points", "next_step", "created_at", "opened_at")
    return {
        "write_ups": [{key: doc.get(key) for key in fields} for doc in of(db, username)],
        "last_look": {key: look.get(key, "") for key in ("at", "outcome", "title", "reason")} if look else None,
    }
