"""The person-asked (or Sonic-offered) route for watching a pull request: `prepare` reads the pull request with the turn's GitHub token and builds a Yes / No card, changing nothing; `apply` starts the watch,
only after the press (backend/services/change_cards.py runs both). What a watch does and when it ends is in backend/utils/pr_watches.py.

Refused with the reason, and no card shown: no number, no database, no GitHub token of the person's own saved (the notices for runs and reviews are read with it), the pull request is not found, it is not
open (a closed or merged one has nothing to watch), it is already watched, or MAX_WATCHES others are. The pull request's title is another person's text: flattened and cut before it goes on the card.
Nothing is logged."""
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Optional

from backend.utils import pr_watches
from backend.utils.change_error import ChangeError

_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")
_REPO = re.compile(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}")

REFUSED_WORDS = {
    "no_database": "I cannot keep a watch right now.",
    "no_token": "Watching needs your own GitHub token saved in the settings, because the notices are read with it. Add it there, then ask me again.",
    "not_found": "I could not read that pull request with your GitHub token. It may not exist, or the token cannot see it.",
    "not_open": "That pull request is already closed or merged, so there is nothing left to watch.",
    "already": "I am already watching that one.",
    "full": f"I am already watching {pr_watches.MAX_WATCHES} pull requests for you, the most I keep. Stop one first (the Stop link under the top bar), then ask me again.",
}


def _text(value: Any, limit: int) -> str:
    return " ".join(_CONTROL.sub(" ", str(value or "")).split())[:limit]


def _own_token_saved(username: str) -> bool:
    from backend.utils.user_settings_utils import get_user_github_token

    return bool(get_user_github_token(username))


def prepare(username: str, args: Dict[str, Any], repo: str, fetch: Callable[..., Any], now: Optional[datetime] = None, db: Any = None, has_token: Optional[Callable[[str], bool]] = None) -> Dict[str, Any]:
    """The proposal for this pull request ({proposal_id, username, title, subject, card, request, apply}); raises ChangeError with the reason when there can be none. Changes nothing. Blocking."""
    now = now or datetime.now(timezone.utc)
    number = args.get("number")
    if isinstance(number, bool) or not isinstance(number, int) or number < 1 or not _REPO.fullmatch(str(repo or "")) or ".." in str(repo):
        raise ChangeError("a pull request number is needed (list_pull_requests lists them), and the repository must be one GitHub knows.")
    if db is None:
        from backend.utils.db_utils import get_db

        db = get_db()
    if db is None:
        raise ChangeError(REFUSED_WORDS["no_database"])
    if not (has_token or _own_token_saved)(username):
        raise ChangeError(REFUSED_WORDS["no_token"])
    response = fetch(f"/repos/{repo}/pulls/{number}")
    if response.status_code != 200 or not isinstance(response.json(), dict):
        raise ChangeError(REFUSED_WORDS["not_found"])
    pull = response.json()
    if pull.get("state") != "open":
        raise ChangeError(REFUSED_WORDS["not_open"])
    if pr_watches.watching(db, username, repo, number, now):
        raise ChangeError(REFUSED_WORDS["already"])
    if len(pr_watches.listing(db, username, now)) >= pr_watches.MAX_WATCHES:
        raise ChangeError(REFUSED_WORDS["full"])
    head = pull.get("head") if isinstance(pull.get("head"), dict) else {}
    base_repo = (pull.get("base") or {}).get("repo") if isinstance(pull.get("base"), dict) else {}
    branch = _text(head.get("ref"), 100)
    own = str((head.get("repo") or {}).get("full_name") or "") == repo and branch != str((base_repo or {}).get("default_branch") or "")      # a fork's branch, or the default one, says nothing about this pull request's runs
    title = _text(pull.get("title"), 100)
    card = {
        "action": "watch_pr", "heading": "Watch this pull request?", "apply_label": "Yes, watch it", "decline_label": "No", "title": f"#{number} on {repo}",
        "rows": [{"label": "Pull request", "value": title or f"#{number}"},
                 {"label": "What I will do", "value": "Put up a notice under the top bar when a run fails, someone reviews it, or someone comments. A notice that looks like an issue has an Investigate button; nothing starts until you press it."},
                 {"label": "When it ends", "value": f"When it is merged or closed, when you press Stop, or after {pr_watches.WATCH_DAYS} days."}],
        "notice": "The notices come from the repository's GitHub webhook (Settings, Webhooks), so this works only once that points at Sonic. I change nothing on GitHub.",
        "destructive": False,
    }
    return {"proposal_id": uuid.uuid4().hex, "username": username, "title": card["title"], "subject": "watch list", "card": card,
            "request": {"repo": repo, "number": number, "branch": branch if own else ""}, "apply": apply}


def apply(proposal: Dict[str, Any], db: Any = None, now: Optional[datetime] = None) -> str:
    """Starts the stored watch and returns one plain sentence (raises ChangeError with the reason when it could not). Only called after the press. Blocking."""
    if db is None:
        from backend.utils.db_utils import get_db

        db = get_db()
    if db is None:
        raise ChangeError(REFUSED_WORDS["no_database"])
    request = proposal["request"]
    result = pr_watches.add(db, proposal["username"], request["repo"], request["number"], request["branch"], now or datetime.now(timezone.utc))
    if result == pr_watches.FULL:
        raise ChangeError(REFUSED_WORDS["full"])
    return f"Watching #{request['number']}. I will stop when it is merged or closed."
