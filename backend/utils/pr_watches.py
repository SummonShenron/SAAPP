"""Which pull requests Sonic is watching for a person, and how many investigations they may start in a day (2026-12-15).

A WATCH is something the person said yes to, on a card (backend/services/pr_watch_service.py): "keep an eye on pull request 12". It changes two things only. A comment on that pull request (top-level
comments are not announced for any other) puts up a notice, and the notices for its failed runs and reviews that look like an issue carry an "Investigate" button (backend/utils/github_watch.py).

IT ENDS. A watch is deleted when GitHub says the pull request closed or merged (the webhook's `closed` event), when any later event shows the pull request is no longer open, when the person presses Stop,
and, if every one of those were missed, after WATCH_DAYS. A watch cannot be made for a pull request that is not open.

INVESTIGATIONS cost model money, so the button is capped: one per notice, DAILY_INVESTIGATIONS a day per person (UTC days). The count is kept here, not on the page.

Nothing here reads a comment, a title or a branch from GitHub; callers pass already-flattened text. No repository, number or name is logged.
"""
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

COLLECTION = "github_watches"
USAGE = "github_investigations"
MAX_WATCHES = 10
WATCH_DAYS = 30
DAILY_INVESTIGATIONS = 5

ADDED, ALREADY, FULL = "added", "already", "full"


def _when(row: Dict[str, Any]) -> Optional[datetime]:
    try:
        value = datetime.fromisoformat(str(row.get("created_at") or ""))
    except ValueError:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _live(row: Dict[str, Any], now: datetime) -> bool:
    created = _when(row)
    return created is not None and now - created < timedelta(days=WATCH_DAYS)


def _mine(db: Any, username: str, now: datetime) -> List[Dict[str, Any]]:
    """The person's watches that have not run out. The ones that have are deleted here, so an expired watch never counts against the limit or announces anything."""
    live = []
    for row in db[COLLECTION].find({"username": username}):
        if _live(row, now):
            live.append(row)
        else:
            db[COLLECTION].delete_many({"_id": row["_id"]})
    return live


def add(db: Any, username: str, repo: str, number: int, branch: str, now: datetime) -> str:
    """Starts watching. ADDED, ALREADY (it was being watched) or FULL (MAX_WATCHES others are)."""
    rows = _mine(db, username, now)
    if any(row.get("repo") == repo and row.get("number") == number for row in rows):
        return ALREADY
    if len(rows) >= MAX_WATCHES:
        return FULL
    db[COLLECTION].insert_one({"_id": uuid.uuid4().hex, "username": username, "repo": repo, "number": number, "branch": branch, "created_at": now.isoformat()})
    return ADDED


def watching(db: Any, username: str, repo: str, number: int, now: datetime) -> bool:
    return any(row.get("repo") == repo and row.get("number") == number for row in _mine(db, username, now))


def number_for_run(db: Any, username: str, repo: str, numbers: Iterable[int], branch: str, now: datetime) -> Optional[int]:
    """The watched pull request a run belongs to: one GitHub lists on the run, or the one whose own branch the run was on. None when it is not on a watched one."""
    wanted = set(numbers or [])
    for row in _mine(db, username, now):
        if row.get("repo") == repo and (row.get("number") in wanted or (branch and row.get("branch") == branch)):
            return row.get("number")
    return None


def watchers_of(db: Any, repo: str, number: int, now: datetime) -> List[str]:
    """The people watching this pull request, whose watches have not run out."""
    names = []
    for row in db[COLLECTION].find({"repo": repo, "number": number}):
        if _live(row, now) and row.get("username") and row["username"] not in names:
            names.append(row["username"])
        elif not _live(row, now):
            db[COLLECTION].delete_many({"_id": row["_id"]})
    return names


def end(db: Any, repo: str, number: int) -> int:
    """Stops every watch on this pull request (it closed or merged). Returns how many there were."""
    rows = db[COLLECTION].find({"repo": repo, "number": number})
    db[COLLECTION].delete_many({"repo": repo, "number": number})
    return len(rows)


def listing(db: Any, username: str, now: datetime) -> List[Dict[str, Any]]:
    """The person's watches, newest first: what the page shows with a Stop button."""
    if db is None or not username:
        return []
    rows = sorted(_mine(db, username, now), key=lambda row: str(row.get("created_at") or ""), reverse=True)
    return [{"id": row["_id"], "repo": row.get("repo") or "", "number": row.get("number") or 0, "created_at": row.get("created_at") or ""} for row in rows]


def remove(db: Any, username: str, watch_id: str) -> bool:
    """Stops one of the person's own watches."""
    mine = {"_id": str(watch_id or "")[:64], "username": username}
    if db is None or not username or not db[COLLECTION].find_one(mine):
        return False
    db[COLLECTION].delete_many(mine)
    return True


def investigations_today(db: Any, username: str, now: datetime) -> int:
    row = db[USAGE].find_one({"_id": f"{username}:{now.date().isoformat()}"})
    return int((row or {}).get("count") or 0)


def begin_investigation(db: Any, notice_id: str, username: str, notices: str, now: datetime) -> Dict[str, Any]:
    """The person pressed Investigate on one of their notices (collection `notices`). {"ok": True, "ask": text} when it may start (it is counted and the notice marked), else {"ok": False, "reason": words}.
    Refused: not theirs or gone, nothing to investigate on it, already investigated, or DAILY_INVESTIGATIONS reached today."""
    if db is None or not username:
        return {"ok": False, "reason": "I cannot start an investigation right now."}
    notice = db[notices].find_one({"_id": str(notice_id or "")[:64], "username": username})
    if not notice or not str(notice.get("investigate") or ""):
        return {"ok": False, "reason": "That notice is gone, or there is nothing to investigate on it."}
    if notice.get("investigated_at"):
        return {"ok": False, "reason": "I already investigated that one. Ask me in the chat if you want another look."}
    if investigations_today(db, username, now) >= DAILY_INVESTIGATIONS:
        return {"ok": False, "reason": f"That is {DAILY_INVESTIGATIONS} investigations today, my daily limit. Use Ask Sonic to put the request in your message box, or try again tomorrow."}
    db[USAGE].update_one({"_id": f"{username}:{now.date().isoformat()}"}, {"$set": {"username": username, "day": now.date().isoformat()}, "$inc": {"count": 1}}, upsert=True)
    db[notices].update_one({"_id": notice["_id"]}, {"$set": {"investigated_at": now.isoformat()}})
    return {"ok": True, "ask": str(notice["investigate"])}
