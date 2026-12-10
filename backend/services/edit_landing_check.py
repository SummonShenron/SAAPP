"""Looks at the person's default branch on GitHub for the applied edits that are waiting to be judged (backend/utils/edit_landing.py), with THEIR OWN token, reading only.

Each waiting edit is looked at about once a day (edit_landing.CHECK_EVERY_HOURS): the repository's default branch, each file's text there (only to count fingerprints, never kept), and, while the edit
is not yet kept, whether any commit on that branch changed the file after the apply. A pass handles at most MAX_PER_PASS edits. No model, no write, nothing logged but counts.
"""
import asyncio
import base64
import logging
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Optional
from urllib.parse import quote

from backend.services import git_commit
from backend.utils import edit_landing

logger = logging.getLogger("SASS Logger")

CHECK_EVERY_SECONDS = 3600.0
FIRST_DELAY_SECONDS = 600.0
MAX_PER_PASS = 30


def _file_text(api: Any, repo: str, path: str, branch: str) -> Optional[str]:
    """The file's text on the branch; "" when it is not there; None when it could not be read (too big, not text, an error)."""
    status, data = api.request("GET", f"/repos/{repo}/contents/{quote(path)}?ref={quote(branch, safe='')}")
    if status == 404:
        return ""
    if status != 200 or not isinstance(data, dict) or data.get("encoding") != "base64":
        return None
    try:
        return base64.b64decode(data.get("content") or "").decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return None


def _touched_since(api: Any, repo: str, path: str, branch: str, since: datetime) -> Optional[bool]:
    stamp = since.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    status, data = api.request("GET", f"/repos/{repo}/commits?sha={quote(branch, safe='')}&path={quote(path)}&since={stamp}&per_page=1")
    if status != 200 or not isinstance(data, list):
        return None
    return bool(data)


def look(api: Any, row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """{"found": lines of this edit on the default branch now, "touched": a commit there changed one of its files after the apply}, or None when the repository could not be read."""
    try:
        branch = git_commit.repo_info(api, row["repo"])["default_branch"]
        salt = row["username"]
        applied = edit_landing._aware(row.get("applied_at")) or datetime.now(timezone.utc)
        found, touched, read_any = 0, bool(row.get("touched")), False
        for path, hashes in (row.get("files") or {}).items():
            text = _file_text(api, row["repo"], path, branch)
            if text is None:
                continue
            read_any = True
            found += edit_landing.present(hashes, text, salt)
        if not read_any:
            return None
        if not touched and found / max(int(row.get("lines") or 0), 1) < edit_landing.KEPT_SHARE:
            for path in row.get("files") or {}:
                if _touched_since(api, row["repo"], path, branch, applied):
                    touched = True
                    break
        return {"found": found, "touched": touched}
    except git_commit.GitCommitError:
        return None


def run_pass(db: Any, now: Optional[datetime] = None, *, token_for: Optional[Callable[[str], Optional[str]]] = None, api_for: Callable[[str], Any] = git_commit.GitHubApi) -> Dict[str, int]:
    """Looks at the edits that are due. Returns the counts it recorded. Blocking."""
    from backend.utils.self_counters import record_turn_counts

    if token_for is None:
        from backend.utils.user_settings_utils import get_user_github_token as token_for
    now = now or datetime.now(timezone.utc)
    counts: Dict[str, int] = {}
    tokens: Dict[str, Optional[str]] = {}
    for row in edit_landing.due(db, now, MAX_PER_PASS):
        owner = row["username"]
        if owner not in tokens:
            tokens[owner] = token_for(owner)
        token = tokens[owner]
        seen = look(api_for(token), row) if token else None
        if seen is None:
            counts["edit_landing_check_failed"] = counts.get("edit_landing_check_failed", 0) + 1
        fields = edit_landing.apply_look(row, seen, now)
        edit_landing.save_look(db, row, fields)
        if fields.get("status"):
            key = f"edit_landing_{fields['status']}"
            counts[key] = counts.get(key, 0) + 1
    if counts:
        record_turn_counts(counts)
    return counts


async def run_schedule(get_db: Callable[[], Any], *, check_every: float = CHECK_EVERY_SECONDS, first_delay: float = FIRST_DELAY_SECONDS) -> None:
    """Launched once from app.py's lifespan."""
    await asyncio.sleep(first_delay)
    while True:
        try:
            db = get_db()
            if db is not None:
                await asyncio.to_thread(run_pass, db)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("[edit landing] a pass failed.", exc_info=True)
        await asyncio.sleep(check_every)
