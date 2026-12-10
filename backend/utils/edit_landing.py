"""Whether Sonic's applied code changes actually made it into the person's main branch: the coding goal's reward (Jack, 2026-12-10).

WHY. People apply most of Sonic's edits so they can review them in place; applying is not a verdict. What shows whether a change was right is whether it survived into the code that was kept. So when
an edit is applied, the lines Sonic added are FINGERPRINTED, and later the server looks at the file on the repository's default branch on GitHub (backend/services/edit_landing_check.py) and counts how
many of those lines are there.

- FINGERPRINTS, NEVER TEXT. A line is normalised (surrounding and repeated whitespace ignored), kept only if it has some substance (MIN_LINE_CHARS, a letter or digit) and is new to the file (not a line
  the file already had, so a common `return None` the file held before proves nothing), and stored as a short salted hash. The salt is the person, so the same line in two people's code does not match.
  The file's path is kept (to look it up and to name it if Sonic asks), never its text.
- ONE VERDICT PER APPLIED EDIT. KEPT as soon as KEPT_SHARE of its lines are on the default branch. Otherwise it waits WAIT_DAYS from the apply and is then judged on the best share ever seen:
  REWORKED (at least REWORKED_SHARE), DROPPED (less), or NEVER_SHIPPED (no commit on the default branch touched those files after the apply). An edit that could not be read at all (no token, no access,
  no GitHub origin) is UNJUDGED and counts neither way; an edit taken back with Undo is WITHDRAWN and counts neither way. Pure deletions leave nothing to find and are not recorded.
- THE GOAL reads the last WINDOW judged edits (KEPT against the rest), not a calendar week, so a quiet week delays the number instead of erasing it (backend/utils/goals.py coding_numbers).
- A DROPPED EDIT IS ASKED ABOUT ONCE, at the start of a later conversation (question_block): was it wrong, or just not needed. Then never again.

THEIR DATA. Owner-scoped, erased by "forget everything" (backend/utils/memory_erase.py), expired after RETENTION_DAYS. No path, line or repository name is logged: counts only.
The database is passed in, so everything here is tested without one (backend/tests/test_edit_landing.py).
"""
import hashlib
import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

logger = logging.getLogger("SASS Logger")

COLLECTION = "sonic_edit_landings"
WAIT_DAYS = 14                 # how long an applied edit waits to reach the default branch
KEPT_SHARE = 0.8               # at least this share of its lines on the default branch: kept
REWORKED_SHARE = 0.2           # at least this (and under KEPT_SHARE): reworked; less: dropped
WINDOW = 30                    # the goal reads this many of the latest judged edits
MIN_LINE_CHARS = 4             # a normalised line shorter than this ("}", "),", "end") says nothing about whose code it is
MAX_FILES = 20
MAX_LINES_PER_FILE = 400
RETENTION_DAYS = 120
ASK_WITHIN_DAYS = 14           # a dropped edit judged longer ago than this is no longer worth a question
CHECK_EVERY_HOURS = 24         # an edit still waiting is looked at again this much later
MAX_PATH_CHARS = 300

PENDING, KEPT, REWORKED, DROPPED, NEVER_SHIPPED, UNJUDGED, WITHDRAWN = "pending", "kept", "reworked", "dropped", "never_shipped", "unjudged", "withdrawn"
JUDGED = (KEPT, REWORKED, DROPPED, NEVER_SHIPPED)          # what the goal counts
NOT_PROJECT_PREFIX = ".sonic/"                             # Sonic's own notes and guidance in the project are not code it wrote for the person

REPO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,38}/[A-Za-z0-9_.-]{1,100}$")
_ORIGIN_RE = re.compile(r"github\.com[:/]+([A-Za-z0-9][A-Za-z0-9_.-]{0,38}/[A-Za-z0-9_.-]{1,100}?)(?:\.git)?/?$", re.IGNORECASE)
_SUBSTANCE_RE = re.compile(r"[A-Za-z0-9]")

_index_ready = False


def _now(now: Optional[datetime] = None) -> datetime:
    return now or datetime.now(timezone.utc)


def _aware(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return None


# ---- fingerprints (pure) ----------------------------------------------------------------------------------------------------------------------------

def normalize(line: str) -> str:
    return " ".join(str(line).split())


def meaningful(normalized: str) -> bool:
    return len(normalized) >= MIN_LINE_CHARS and bool(_SUBSTANCE_RE.search(normalized))


def line_hash(salt: str, normalized: str) -> str:
    return hashlib.sha256(f"{salt}\n{normalized}".encode("utf-8")).hexdigest()[:16]


def fingerprint(old_text: Optional[str], new_text: str, salt: str) -> List[str]:
    """The hashes of the lines of `new_text` that have substance and that `old_text` did not have anywhere, in order, each once. Pure."""
    before = {normalize(line) for line in (old_text or "").splitlines()}
    found: List[str] = []
    seen = set()
    for line in str(new_text or "").splitlines():
        norm = normalize(line)
        if not meaningful(norm) or norm in before:
            continue
        digest = line_hash(salt, norm)
        if digest not in seen:
            seen.add(digest)
            found.append(digest)
            if len(found) >= MAX_LINES_PER_FILE:
                break
    return found


def fingerprints(old_texts: Dict[str, Optional[str]], new_texts: Dict[str, str], salt: str) -> Dict[str, List[str]]:
    """{path: hashes} for a proposal's changed files ({path: old text or None for a new file}, {path: new text}). Files with no new line of substance, and Sonic's own `.sonic/` files, are left out. Pure."""
    out: Dict[str, List[str]] = {}
    for path, text in list((new_texts or {}).items())[:MAX_FILES]:
        if not isinstance(path, str) or not path or len(path) > MAX_PATH_CHARS or path.startswith(NOT_PROJECT_PREFIX):
            continue
        hashes = fingerprint((old_texts or {}).get(path), text, salt)
        if hashes:
            out[path] = hashes
    return out


def present(hashes: Iterable[str], text: Optional[str], salt: str) -> int:
    """How many of `hashes` are lines of `text`. Pure."""
    have = {line_hash(salt, normalize(line)) for line in (text or "").splitlines()}
    return sum(1 for digest in hashes if digest in have)


def verdict(share: float) -> str:
    """The verdict for a waiting edit whose time is up, from the best share of its lines ever seen on the default branch. Pure."""
    if share >= KEPT_SHARE:
        return KEPT
    return REWORKED if share >= REWORKED_SHARE else DROPPED


def repo_from_origin(value: Any) -> str:
    """"owner/name" from what the browser sends: an "owner/name" or a GitHub remote URL (https or ssh). "" for anything else (not GitHub, or not a repository). Pure."""
    text = str(value or "").strip()
    if REPO_RE.match(text):
        return text
    match = _ORIGIN_RE.search(text)
    return match.group(1) if match and REPO_RE.match(match.group(1)) else ""


# ---- the store ---------------------------------------------------------------------------------------------------------------------------------------

def _ensure_indexes(db: Any) -> None:
    global _index_ready
    if _index_ready:
        return
    try:
        db[COLLECTION].create_index([("status", 1), ("next_check_at", 1)])
        db[COLLECTION].create_index([("username", 1), ("judged_at", -1)])
        db[COLLECTION].create_index("expires_at", expireAfterSeconds=0)
        _index_ready = True
    except Exception:
        logger.warning("[edit landing] could not make the indexes.", exc_info=True)


def record(db: Any, username: str, proposal_id: str, repo: Any, files: Dict[str, List[str]], now: Optional[datetime] = None) -> str:
    """Notes an applied edit to be judged later. Returns "recorded", "no_repo" (the folder has no GitHub origin, so it cannot be judged) or "nothing" (no line to look for, or already noted)."""
    if db is None or not username or not files:
        return "nothing"
    name = repo_from_origin(repo)
    if not name:
        return "no_repo"
    now = _now(now)
    _ensure_indexes(db)
    if db[COLLECTION].find_one({"username": username, "proposal_id": proposal_id}):
        return "nothing"
    clean = {path: list(hashes)[:MAX_LINES_PER_FILE] for path, hashes in list(files.items())[:MAX_FILES] if hashes}
    db[COLLECTION].insert_one({
        "_id": uuid.uuid4().hex, "username": username, "proposal_id": str(proposal_id)[:64], "repo": name, "files": clean,
        "lines": sum(len(h) for h in clean.values()), "applied_at": now, "status": PENDING, "best_share": 0.0, "touched": False,
        "next_check_at": now + timedelta(hours=CHECK_EVERY_HOURS), "deadline": now + timedelta(days=WAIT_DAYS), "expires_at": now + timedelta(days=RETENTION_DAYS),
    })
    return "recorded"


def withdraw(db: Any, username: str, proposal_id: str) -> bool:
    """An applied edit taken back with Undo: it is no longer judged."""
    if db is None:
        return False
    result = db[COLLECTION].update_one({"username": username, "proposal_id": proposal_id, "status": PENDING}, {"$set": {"status": WITHDRAWN}})
    return bool(getattr(result, "modified_count", 0))


def due(db: Any, now: Optional[datetime] = None, limit: int = 30) -> List[Dict[str, Any]]:
    """Waiting edits whose next look is due, oldest first."""
    if db is None:
        return []
    rows = db[COLLECTION].find({"status": PENDING, "next_check_at": {"$lte": _now(now)}})
    rows = sorted(rows, key=lambda row: _aware(row.get("next_check_at")) or _now(now))
    return rows[:limit]


def apply_look(row: Dict[str, Any], look: Optional[Dict[str, Any]], now: Optional[datetime] = None) -> Dict[str, Any]:
    """What one look at the default branch changes about a waiting edit. `look` is {"found": lines present now, "touched": whether a commit on the default branch changed any of its files after
    the apply}, or None when it could not be read. Returns the fields to set (status, best_share, judged_at...). Pure."""
    now = _now(now)
    total = max(int(row.get("lines") or 0), 1)
    best = float(row.get("best_share") or 0.0)
    touched = bool(row.get("touched"))
    fields: Dict[str, Any] = {"checked_at": now, "next_check_at": now + timedelta(hours=CHECK_EVERY_HOURS)}
    if look is not None:
        share = min(int(look.get("found") or 0) / total, 1.0)
        best = max(best, share)
        touched = touched or bool(look.get("touched"))
        fields.update(best_share=round(best, 3), touched=touched, read_ok=True)
        if share >= KEPT_SHARE:
            return {**fields, "status": KEPT, "judged_at": now}
    deadline = _aware(row.get("deadline")) or now
    if now < deadline:
        return fields
    if not (look is not None or row.get("read_ok")):
        return {**fields, "status": UNJUDGED, "judged_at": now}
    if not touched and best < KEPT_SHARE:
        return {**fields, "status": NEVER_SHIPPED, "judged_at": now}
    return {**fields, "status": verdict(best), "judged_at": now}


def save_look(db: Any, row: Dict[str, Any], fields: Dict[str, Any]) -> None:
    db[COLLECTION].update_one({"_id": row["_id"], "status": PENDING}, {"$set": fields})


# ---- the goal's numbers --------------------------------------------------------------------------------------------------------------------------------

def window_numbers(db: Any) -> Dict[str, Any]:
    """The last WINDOW judged edits (everyone's, as counts) and the WINDOW before them: {"kept", "not_kept", "previous_kept", "previous_not_kept", "by_verdict"}."""
    empty = {"kept": 0, "not_kept": 0, "previous_kept": 0, "previous_not_kept": 0, "by_verdict": {name: 0 for name in JUDGED}, "waiting": 0}
    if db is None:
        return empty
    rows = [row for row in db[COLLECTION].find({"status": {"$in": list(JUDGED)}}, {"status": 1, "judged_at": 1})]
    rows.sort(key=lambda row: _aware(row.get("judged_at")) or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    latest, before = rows[:WINDOW], rows[WINDOW:2 * WINDOW]
    by_verdict = {name: sum(1 for row in latest if row.get("status") == name) for name in JUDGED}
    kept = by_verdict[KEPT]
    previous_kept = sum(1 for row in before if row.get("status") == KEPT)
    return {"kept": kept, "not_kept": len(latest) - kept, "previous_kept": previous_kept, "previous_not_kept": len(before) - previous_kept, "by_verdict": by_verdict,
            "waiting": db[COLLECTION].count_documents({"status": PENDING})}


# ---- the question after a dropped edit ---------------------------------------------------------------------------------------------------------------

def to_ask(db: Any, username: str, now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """The newest dropped edit of this person that was judged recently and never asked about, or None."""
    if db is None or not username:
        return None
    since = _now(now) - timedelta(days=ASK_WITHIN_DAYS)
    rows = [row for row in db[COLLECTION].find({"username": username, "status": DROPPED, "asked_at": None}) if (_aware(row.get("judged_at")) or since) >= since]
    rows.sort(key=lambda row: _aware(row.get("judged_at")), reverse=True)
    return rows[0] if rows else None


def mark_asked(db: Any, row_id: str, now: Optional[datetime] = None) -> None:
    db[COLLECTION].update_one({"_id": row_id}, {"$set": {"asked_at": _now(now)}})


def question_block(row: Dict[str, Any], user_tz: Optional[str] = None) -> str:
    """The prompt section that asks about one dropped edit. Facts only, from the record: which files, when, and that its lines are not on the default branch. Pure."""
    from zoneinfo import ZoneInfo

    applied = _aware(row.get("applied_at")) or _now()
    try:
        applied = applied.astimezone(ZoneInfo(user_tz)) if user_tz else applied
    except Exception:
        pass
    paths = sorted(row.get("files") or {})
    named = ", ".join(f"`{p}`" for p in paths[:3]) + (f" and {len(paths) - 3} more" if len(paths) > 3 else "")
    share = int(round(float(row.get("best_share") or 0) * 100))
    return (
        "ONE OF YOUR CODE CHANGES DID NOT MAKE IT INTO THEIR MAIN BRANCH (checked by code on GitHub, a fact):\n"
        f"On {applied.strftime('%A %B')} {applied.day} they applied your change to {named} in {row.get('repo')}. {WAIT_DAYS} days later, at most {share}% of the lines you added are on its default branch.\n"
        "If it fits this moment, ask them ONCE, briefly and plainly, whether that change was wrong or just not needed, and if it was wrong, what was wrong with it. One question, no apology, no "
        "guessing at the reason. If they are busy with something else or the moment does not fit, leave it: it is not raised again either way."
    )
