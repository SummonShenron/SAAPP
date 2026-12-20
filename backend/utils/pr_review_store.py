"""The last review Sonic made of each pull request, kept so a later message ("post those findings") can find it (docs/pr-review-plan.md, Phase 3).

WHY IT EXISTS. The review card is drawn on the page and is not part of the saved chat, and Sonic's own reply is a short summary, so by the next message Sonic no longer holds the findings. Posting from memory of
a summary, or from whatever review happened to be nearby (a review of #11 was once taken for #231), would be wrong. So the findings are kept here, by person, repository and pull request number, and the posting
tool reads them back from here and never from the model.

ONE PERSON'S. A record is {username, repo, number, head (full commit id), findings, notes, at}. Nobody reads another person's. A newer review of the same pull request replaces the older one.
BOUNDED. A record is only used for TTL_DAYS; at most MAX_PER_PERSON are kept (the oldest go). Only pull request reviews are kept (a review of working changes has no pull request to post on).
The findings are the model's own words about code, already clipped by pr_review.card_data. Nothing here is logged.
"""
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

COLLECTION = "pr_review_results"
TTL_DAYS = 14
MAX_PER_PERSON = 20
_REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}/(?!\.{1,2}$)[A-Za-z0-9_.-]{1,100}$")
_FIELDS = ("id", "file", "line", "severity", "claim", "why", "quote")


def _key(username: str, repo: str, number: int) -> str:
    return f"{username}|{repo.lower()}|{number}"


def _whole(value: Any) -> Optional[int]:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def save(db: Any, username: str, repo: Any, number: Any, head: Any, findings: List[Dict[str, Any]], notes: Any = None, now: Optional[datetime] = None) -> bool:
    """Keeps this review as the person's latest of this pull request. `findings` are the card's (pr_review.card_data: each with its id), in the order the person was shown them. False when there is nothing to
    keep or no database."""
    n = _whole(number)
    if db is None or not username or n is None or not _REPO.match(str(repo or "")) or not str(head or "").strip() or not findings:
        return False
    repo = str(repo)
    stamp = (now or datetime.now(timezone.utc)).isoformat()
    kept = [{name: item.get(name) for name in _FIELDS} for item in findings if isinstance(item, dict)]
    db[COLLECTION].update_one(
        {"_id": _key(username, repo, n)},
        {"$set": {"username": username, "repo": repo.lower(), "number": n, "head": str(head).strip(), "findings": kept, "notes": [str(x)[:240] for x in (notes or [])[:3]], "at": stamp}},
        upsert=True,
    )
    rows = []
    for row in db[COLLECTION].find({"username": username}):
        try:
            saved_at = datetime.fromisoformat(str(row.get("at")))
            if saved_at.tzinfo is None:
                saved_at = saved_at.replace(tzinfo=timezone.utc)
            expired = (now or datetime.now(timezone.utc)) - saved_at > timedelta(days=TTL_DAYS)
        except ValueError:
            expired = True
        if expired:
            db[COLLECTION].delete_one({"_id": row["_id"]})          # older than TTL_DAYS: deleted, not just ignored, so a review really is kept only that long
        else:
            rows.append(row)
    if len(rows) > MAX_PER_PERSON:
        for row in sorted(rows, key=lambda r: str(r.get("at") or ""))[: len(rows) - MAX_PER_PERSON]:
            db[COLLECTION].delete_one({"_id": row["_id"]})
    return True


def load(db: Any, username: str, repo: Any, number: Any, now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """The person's latest review of this pull request, or None when there is none, it is older than TTL_DAYS, or there is no database."""
    n = _whole(number)
    if db is None or not username or n is None or not _REPO.match(str(repo or "")):
        return None
    row = db[COLLECTION].find_one({"_id": _key(username, str(repo), n), "username": username})
    if not row:
        return None
    try:
        saved_at = datetime.fromisoformat(str(row.get("at")))
    except ValueError:
        return None
    if saved_at.tzinfo is None:
        saved_at = saved_at.replace(tzinfo=timezone.utc)
    if (now or datetime.now(timezone.utc)) - saved_at > timedelta(days=TTL_DAYS):
        return None
    return {"head": str(row.get("head") or ""), "findings": [f for f in (row.get("findings") or []) if isinstance(f, dict)], "notes": list(row.get("notes") or []), "at": saved_at.isoformat()}
