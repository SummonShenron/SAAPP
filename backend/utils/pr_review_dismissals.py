"""Findings the person dismissed on a pull request review card (docs/pr-review-plan.md, Phase 2), so a later review of the same code does not raise them again.

ONE PERSON'S, PER REPOSITORY. A dismissal is a record {username, repo, finding_id}; the finding id (backend/utils/pr_review.py finding_id) is made from the repository, the file and the quoted code, not the line
or the wording, so it still matches when the code moves or the model words the problem differently. Nobody's dismissal reaches another person's review.

BOUNDED. At most MAX_PER_PERSON records for one person: past that the oldest go. Nothing here is logged beyond counts.
"""
import re
from datetime import datetime, timezone
from typing import Any, Optional, Set

COLLECTION = "pr_review_dismissals"
MAX_PER_PERSON = 500
_REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}/(?!\.{1,2}$)[A-Za-z0-9_.-]{1,100}$")          # GitHub's own shapes: an owner of letters, digits and hyphens; a repository that is not "." or ".."
_ID = re.compile(r"^[0-9a-f]{16}$")


def valid(repo: Any, finding_id: Any) -> bool:
    return bool(_REPO.match(str(repo or ""))) and bool(_ID.match(str(finding_id or "")))


def _key(username: str, repo: str, finding_id: str) -> str:
    return f"{username}|{repo.lower()}|{finding_id}"


def dismiss(db: Any, username: str, repo: Any, finding_id: Any, now: Optional[datetime] = None) -> bool:
    """Remembers that this person dismissed this finding. False when the repository or id is not well formed, or there is no database."""
    if db is None or not username or not valid(repo, finding_id):
        return False
    repo, finding_id = str(repo), str(finding_id)
    stamp = (now or datetime.now(timezone.utc)).isoformat()
    db[COLLECTION].update_one({"_id": _key(username, repo, finding_id)}, {"$set": {"username": username, "repo": repo.lower(), "finding_id": finding_id, "at": stamp}}, upsert=True)
    rows = list(db[COLLECTION].find({"username": username}))
    if len(rows) > MAX_PER_PERSON:
        for row in sorted(rows, key=lambda r: str(r.get("at") or ""))[: len(rows) - MAX_PER_PERSON]:
            db[COLLECTION].delete_one({"_id": row["_id"]})
    return True


def restore(db: Any, username: str, repo: Any, finding_id: Any) -> bool:
    """Takes a dismissal back (the card's Undo). True when there was one."""
    if db is None or not username or not valid(repo, finding_id):
        return False
    mine = {"_id": _key(username, str(repo), str(finding_id)), "username": username}
    if not db[COLLECTION].find_one(mine):
        return False
    db[COLLECTION].delete_one(mine)
    return True


def dismissed_ids(db: Any, username: str, repo: Any) -> Set[str]:
    """The finding ids this person dismissed in this repository."""
    if db is None or not username or not _REPO.match(str(repo or "")):
        return set()
    return {str(row.get("finding_id")) for row in db[COLLECTION].find({"username": username, "repo": str(repo).lower()}) if row.get("finding_id")}
