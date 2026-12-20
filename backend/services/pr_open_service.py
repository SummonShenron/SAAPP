"""Opening a pull request for a branch that is ALREADY on GitHub, as one card the person presses Open it on (the tool is `open_pull_request`; backend/services/change_cards.py).

WHY (2026-12-21). The pull request used to be opened only as part of a commit: propose_git_commit / propose_commit with open_pull_request. A person who committed and pushed in one message and asked "now open a pull
request" in the next had nothing to open it with: the commit tools found nothing left to commit, and the older write-approval drafter read the branch their browser last reported (which is not the branch Sonic just
pushed) and asked which branch to use. This is the pull request on its own: from a branch on GitHub into another, with nothing to commit.

`prepare` reads the real thing with the person's own token and changes nothing: the token may push to the repository, the branch and its target exist on GitHub, they are not the same, the branch really is ahead of
its target, and no open pull request already comes from it into that target (the number is given instead of a card). The title and body come from what the model wrote, or from the commits. `apply` opens it, only
after the press, with the same token, and says in one sentence what happened.

REFUSED, with the reason and no card: no token of their own, no branch, a branch that is not on GitHub (it has to be pushed first), the same branch twice, nothing to open (no commits ahead), an open pull request
already there, a token that cannot write. GitHub's own error text is never passed on. Commit subjects are other people's words: flattened and cut. Nothing is logged."""
import re
import uuid
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import quote

import requests

from backend.services import git_commit as gc
from backend.utils.change_error import ChangeError
from backend.utils.pr_review_post import quiet_mentions

API = "https://api.github.com"
TIMEOUT_SECONDS = 15
MAX_TITLE_CHARS = 120
MAX_BODY_CHARS = 4000
MAX_COMMITS_LISTED = 15
FOOTER = "Opened with Sonic Assistant, approved by the account owner."

_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")
_REPO = re.compile(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}")

REFUSED = {
    "no_token": "Opening a pull request needs your own GitHub token saved in the settings, with permission to write pull requests. Add it there, then ask me again.",
    "no_repo": "I do not know which repository to open the pull request in.",
    "no_head": "I do not know which branch the pull request is from. Tell me its name (or ask me to commit your changes to a new branch and open the pull request in one go).",
    "same": "A pull request needs a branch of its own: {head!r} is also the branch it would go into. Name the branch with the changes as head.",
    "unreachable": "I could not reach GitHub just now, so I did not draft a pull request. Nothing was opened. Ask me again in a moment.",
    "read": "I could not read that repository with your GitHub token. It may not exist, or the token cannot see it.",
    "no_push": "Your GitHub token can read {repo} but not write to it, so I could not open the pull request. It needs write access.",
    "no_branch": "The branch {name!r} is not on GitHub, so there is nothing to open a pull request from. Push it first (a commit with push does that), then ask again.",
    "no_base": "The branch {name!r} (where the pull request would go) is not on GitHub. Name another one as base.",
    "compare": "GitHub could not compare {base!r} with {head!r}, so I did not draft a pull request.",
    "nothing": "{head!r} has nothing that {base!r} does not already have, so there is nothing to open a pull request for.",
    "exists": "There is already an open pull request from {head!r} into {base!r}: #{number}. Tell the person, with its link, and do not open another.",
    "title": "The pull request needs a title (title) that says what the change does, 4 to 120 characters.",
}
WRITE_FAILED = {
    401: "GitHub did not accept your token. Check it in the settings.",
    403: "GitHub refused it: your token may not be allowed to write on this repository (it needs permission to write pull requests).",
    404: "GitHub could not find that repository or branch any more.",
    422: "GitHub would not open it: a pull request may already exist from that branch, or the branch may have nothing new.",
}


def _text(value: Any, limit: int) -> str:
    return " ".join(_CONTROL.sub(" ", str(value or "")).replace("`", "'").split())[:limit]


def _own_token(username: str) -> Optional[str]:
    from backend.utils.user_settings_utils import get_user_github_token

    return get_user_github_token(username) or None


def _audit(username: str, repo: str, purpose: str) -> None:
    from backend.utils.github_audit import audit_github_token_use

    audit_github_token_use(username, "user", purpose, repo)


def _post(token: str, path: str, payload: Dict[str, Any]) -> Any:
    return requests.post(f"{API}{path}", headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}, json=payload, timeout=TIMEOUT_SECONDS)


def _branch(value: Any) -> str:
    try:
        return gc.clean_branch(value)
    except gc.GitCommitError as problem:
        raise ChangeError(str(problem)) from None


def _json(response: Any) -> Any:
    try:
        return response.json() if response is not None and response.status_code == 200 else None
    except Exception:
        return None


def _read(fetch: Callable[..., Any], path: str, params: Optional[Dict[str, Any]] = None) -> Any:
    """One read from GitHub as JSON (None when it did not answer 200). A timeout or a dropped connection is a refusal in plain words, so it is counted and shown like the others."""
    try:
        return _json(fetch(path, params) if params else fetch(path))
    except requests.RequestException:
        raise ChangeError(REFUSED["unreachable"]) from None


def _branch_exists(fetch: Callable[..., Any], repo: str, name: str) -> bool:
    return isinstance(_read(fetch, f"/repos/{repo}/branches/{quote(name, safe='/')}"), dict)


def _subjects(commits: Any) -> List[str]:
    found = []
    for item in commits if isinstance(commits, list) else []:
        message = str(((item or {}).get("commit") or {}).get("message") or "") if isinstance(item, dict) else ""
        subject = _text(message.split("\n", 1)[0], MAX_TITLE_CHARS)
        if subject:
            found.append(subject)
    return found


def build_body(text: Any, subjects: List[str]) -> str:
    """The pull request's description: what the model wrote (or a list of the commits when it wrote nothing), then the footer. Pure."""
    written = quiet_mentions(str(text or "").replace("\r\n", "\n").strip()[:MAX_BODY_CHARS])
    if not written:
        shown = subjects[-MAX_COMMITS_LISTED:]
        written = "### Changes\n" + "\n".join(f"- {s}" for s in shown) if shown else ""
        if len(subjects) > len(shown):
            written += f"\n- and {len(subjects) - len(shown)} earlier commits"
    return (written + "\n\n" if written else "") + FOOTER


def prepare(username: str, args: Dict[str, Any], repo: str, fetch: Callable[..., Any], default_branch: str = "main", folder_branch: str = "",
            has_token: Optional[Callable[[str], bool]] = None) -> Dict[str, Any]:
    """The proposal for opening the pull request ({proposal_id, username, title, subject, card, request, apply}); raises ChangeError with the reason when there can be none. Changes nothing. Blocking.
    `head` is the branch with the changes: the one named, else `folder_branch` (the branch the person's folder was last reported on, which may be stale: the tool says to name it)."""
    if not _REPO.fullmatch(str(repo or "")) or ".." in str(repo):
        raise ChangeError(REFUSED["no_repo"])
    if not (has_token or (lambda name: bool(_own_token(name))))(username):
        raise ChangeError(REFUSED["no_token"])
    head_given = str(args.get("head") or "").strip() or str(folder_branch or "").strip()
    if not head_given:
        raise ChangeError(REFUSED["no_head"])
    head = _branch(head_given)
    base = _branch(args.get("base") or default_branch or "main")
    if head == base:
        raise ChangeError(REFUSED["same"].format(head=head))
    info = _read(fetch, f"/repos/{repo}")
    if not isinstance(info, dict):
        raise ChangeError(REFUSED["read"])
    if not (info.get("permissions") or {}).get("push"):
        raise ChangeError(REFUSED["no_push"].format(repo=repo))
    if not _branch_exists(fetch, repo, head):
        raise ChangeError(REFUSED["no_branch"].format(name=head))
    if not _branch_exists(fetch, repo, base):
        raise ChangeError(REFUSED["no_base"].format(name=base))
    owner = repo.split("/", 1)[0]
    open_now = _read(fetch, f"/repos/{repo}/pulls", {"state": "open", "head": f"{owner}:{head}", "per_page": 10})
    for pull in open_now if isinstance(open_now, list) else []:
        if isinstance(pull, dict) and (pull.get("base") or {}).get("ref") == base and isinstance(pull.get("number"), int):
            raise ChangeError(REFUSED["exists"].format(head=head, base=base, number=pull["number"]) + f" https://github.com/{repo}/pull/{pull['number']}")
    compared = _read(fetch, f"/repos/{repo}/compare/{quote(base, safe='/')}...{quote(head, safe='/')}")
    if not isinstance(compared, dict):
        raise ChangeError(REFUSED["compare"].format(base=base, head=head))
    ahead = compared.get("ahead_by")
    if not isinstance(ahead, int) or ahead <= 0:
        raise ChangeError(REFUSED["nothing"].format(base=base, head=head))
    subjects = _subjects(compared.get("commits"))
    title = _text(args.get("title"), MAX_TITLE_CHARS) or (subjects[-1] if len(subjects) == 1 else "")
    if len(title) < 4:
        raise ChangeError(REFUSED["title"])
    body = build_body(args.get("body"), subjects)
    draft = args.get("draft") is True
    files = len(compared.get("files") or []) if isinstance(compared.get("files"), list) else None
    changes = f"{ahead} commit{'s' if ahead != 1 else ''}" + (f", {files} file{'s' if files != 1 else ''}" if files else "")
    rows = [
        {"label": "Repository", "value": repo},
        {"label": "Branches", "value": f"{head} into {base}" + (" (as a draft)" if draft else "")},
        {"label": "Title", "value": title},
        {"label": "Changes", "value": changes},
        {"label": "Description", "value": body},
    ]
    card = {"action": "open_pr", "heading": "Open this pull request?", "apply_label": "Open it", "decline_label": "Don't open", "title": f"{head} into {base} on {repo}", "rows": rows,
            "notice": "It is opened with your GitHub account, so everyone on the repository sees it as yours, and GitHub may email reviewers.", "destructive": False}
    return {"proposal_id": uuid.uuid4().hex, "username": username, "title": card["title"], "subject": "pull request", "card": card,
            "request": {"repo": repo, "head": head, "base": base, "title": title, "body": body, "draft": draft}, "apply": apply}


def apply(proposal: Dict[str, Any], post: Callable[..., Any] = _post) -> str:
    """Opens the stored pull request and returns one plain sentence (raises ChangeError with the reason when it could not). Only called after Open it. Blocking."""
    request = proposal["request"]
    token = _own_token(proposal["username"])
    if not token:
        raise ChangeError(REFUSED["no_token"])
    _audit(proposal["username"], request["repo"], "pr_open")
    try:
        response = post(token, f"/repos/{request['repo']}/pulls", {"title": request["title"], "head": request["head"], "base": request["base"], "body": request["body"], "draft": request["draft"]})
    except requests.RequestException:
        # A request that timed out may still have been received, so this does not say "nothing was opened": a second try could open a duplicate.
        raise ChangeError("I lost the connection to GitHub, so I cannot tell whether the pull request was opened. Look at the repository's pull requests before asking me again.")
    if response.status_code != 201:
        raise ChangeError(WRITE_FAILED.get(response.status_code, "GitHub could not take that just now. Nothing was opened."))
    try:
        pull = response.json()
    except Exception:
        pull = {}
    number = pull.get("number") if isinstance(pull, dict) else None
    url = (pull.get("html_url") if isinstance(pull, dict) else None) or (f"https://github.com/{request['repo']}/pull/{number}" if number else "")
    return f"Opened pull request #{number} from {request['head']} into {request['base']}: {url}" if number else f"Opened the pull request from {request['head']} into {request['base']}."
