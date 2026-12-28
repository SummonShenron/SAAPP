"""Three writes on a pull request, each a card the person presses Apply on (backend/services/change_cards.py): a REPLY (an inline review comment's thread, or the pull request's conversation), RESOLVING
a review thread, and POSTING Sonic's own saved review of the pull request as one GitHub review (its findings as comments on the code). Both are made with the person's OWN GitHub token, so GitHub shows them as the person: a reply therefore ends with a line saying Sonic posted it, and the card shows the exact text first.

`prepare_*` reads the real comment or thread and changes nothing; `apply_*` writes, only after the press. One comment or thread per card.

REFUSED, with the reason and no card: no usable number, no text, no GitHub token of the person's own saved, the pull request is not found or not open, the comment is not on that pull request, or (resolve)
the thread is not found among the pull request's first 100 or is already resolved. GitHub's own error text is never passed on: a refusal is in our words (a missing right to write is the usual one).

WHAT IS NOT ENFORCED HERE. Whether a thread is really settled is the person's call, made on the card, which shows who started it, what they said and why Sonic thinks it is done. The tool's description asks
Sonic to resolve only after an applied edit or a clear reason, but nothing here can check that.

Comment text and pull request titles are other people's words: flattened and cut before they go on a card. Nothing is logged."""
import re
import uuid
from typing import Any, Callable, Dict, Optional

import requests

from backend.utils import pr_review_post
from backend.utils.change_error import ChangeError

API = "https://api.github.com"
TIMEOUT_SECONDS = 15
MAX_TEXT_CHARS = 1500
MIN_WHY_CHARS = 5
MAX_WHY_CHARS = 300
SIGNATURE = "\n\n— Posted by Sonic (an AI assistant), approved by the account owner."

_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")
_REPO = re.compile(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}")

THREADS_QUERY = (
    "query($owner:String!,$name:String!,$number:Int!){repository(owner:$owner,name:$name){pullRequest(number:$number){state "
    "reviewThreads(first:100){nodes{id isResolved path comments(first:50){totalCount nodes{databaseId body author{login}}}}}}}}"
)
RESOLVE_MUTATION = "mutation($id:ID!){resolveReviewThread(input:{threadId:$id}){thread{isResolved}}}"

REFUSED_WORDS = {
    "no_token": "Writing on GitHub needs your own GitHub token saved in the settings, with permission to write pull requests. Add it there, then ask me again.",
    "not_found": "I could not read that pull request with your GitHub token. It may not exist, or the token cannot see it.",
    "not_open": "That pull request is closed or merged, so I will not write on it.",
    "no_comment": "I could not find that comment on that pull request. Use the [id N] shown beside it when I read the review comments.",
    "no_thread": "I could not find a review thread with that comment among the first 100 on the pull request.",
    "resolved": "That thread is already resolved.",
}
WRITE_FAILED = {
    401: "GitHub did not accept your token. Check it in the settings.",
    403: "GitHub refused it: your token may not be allowed to write on this repository (it needs permission to write pull requests).",
    404: "GitHub could not find that comment or pull request any more.",
    422: "GitHub would not take that (the comment may have been deleted, or may itself be a reply).",
}


def _text(value: Any, limit: int) -> str:
    return " ".join(_CONTROL.sub(" ", str(value or "")).split())[:limit]


def _whole(value: Any) -> Optional[int]:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _own_token(username: str) -> Optional[str]:
    from backend.utils.user_settings_utils import get_user_github_token

    return get_user_github_token(username) or None


def _audit(username: str, repo: str, purpose: str) -> None:
    from backend.utils.github_audit import audit_github_token_use

    audit_github_token_use(username, "user", purpose, repo)


def _post(token: str, path: str, payload: Dict[str, Any]) -> Any:
    return requests.post(f"{API}{path}", headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}, json=payload, timeout=TIMEOUT_SECONDS)


def _checked(repo: Any, number: Any, username: str, has_token: Optional[Callable[[str], bool]]) -> int:
    n = _whole(number)
    if n is None or not _REPO.fullmatch(str(repo or "")) or ".." in str(repo):
        raise ChangeError("a pull request number is needed (list_pull_requests lists them), and the repository must be one GitHub knows.")
    if not (has_token or (lambda name: bool(_own_token(name))))(username):
        raise ChangeError(REFUSED_WORDS["no_token"])
    return n


def _open_pull(fetch: Callable[..., Any], repo: str, n: int) -> Dict[str, Any]:
    response = fetch(f"/repos/{repo}/pulls/{n}")
    pull = response.json() if response.status_code == 200 else None
    if not isinstance(pull, dict):
        raise ChangeError(REFUSED_WORDS["not_found"])
    if pull.get("state") != "open":
        raise ChangeError(REFUSED_WORDS["not_open"])
    return pull


# ---- reply ------------------------------------------------------------------------------------------------------------------------------------------

def prepare_reply(username: str, args: Dict[str, Any], repo: str, fetch: Callable[..., Any], has_token: Optional[Callable[[str], bool]] = None) -> Dict[str, Any]:
    """The proposal for a reply ({proposal_id, username, title, subject, card, request, apply}); raises ChangeError with the reason when there can be none. Changes nothing. Blocking."""
    n = _checked(repo, args.get("number"), username, has_token)
    text = str(args.get("text") or "").replace("\r\n", "\n").strip()
    if not text or len(text) > MAX_TEXT_CHARS:
        raise ChangeError(f"the reply needs some text, at most {MAX_TEXT_CHARS} characters.")
    _open_pull(fetch, repo, n)
    rows = []
    root = None
    if args.get("comment_id") is not None:
        wanted = _whole(args.get("comment_id"))
        found = fetch(f"/repos/{repo}/pulls/comments/{wanted}") if wanted else None
        comment = found.json() if found is not None and found.status_code == 200 else None
        if not isinstance(comment, dict) or not str(comment.get("pull_request_url") or "").endswith(f"/pulls/{n}"):
            raise ChangeError(REFUSED_WORDS["no_comment"])
        parent = _whole(comment.get("in_reply_to_id"))
        root = parent or wanted                    # GitHub takes a reply only to the first comment of a thread
        rows.append({"label": "Replying to", "value": f"{_text((comment.get('user') or {}).get('login'), 60) or 'someone'} on {_text(comment.get('path'), 90) or 'the code'}: {_text(comment.get('body'), 200)}"})
    else:
        rows.append({"label": "Where", "value": f"The conversation on pull request #{n}"})
    body = text + SIGNATURE
    rows.append({"label": "What I will post", "value": body})
    card = {"action": "reply_pr", "heading": "Post this reply?", "apply_label": "Post it", "decline_label": "Don't post", "title": f"#{n} on {repo}", "rows": rows,
            "notice": "It is posted with your GitHub account, so everyone on the pull request sees it as you, and GitHub may email them. The last line says Sonic wrote it.", "destructive": False}
    return {"proposal_id": uuid.uuid4().hex, "username": username, "title": card["title"], "subject": "pull request", "card": card,
            "request": {"repo": repo, "number": n, "root": root, "body": body}, "apply": apply_reply}


def _write_failed(status: int) -> ChangeError:
    return ChangeError(WRITE_FAILED.get(status, "GitHub could not take that just now. Nothing was posted."))


def apply_reply(proposal: Dict[str, Any], post: Callable[..., Any] = _post) -> str:
    """Posts the stored reply and returns one plain sentence (raises ChangeError with the reason when it could not). Only called after Apply. Blocking."""
    request = proposal["request"]
    token = _own_token(proposal["username"])
    if not token:
        raise ChangeError(REFUSED_WORDS["no_token"])
    path = f"/repos/{request['repo']}/pulls/{request['number']}/comments/{request['root']}/replies" if request["root"] else f"/repos/{request['repo']}/issues/{request['number']}/comments"
    _audit(proposal["username"], request["repo"], "pr_reply")
    try:
        response = post(token, path, {"body": request["body"]})
    except requests.RequestException:
        raise ChangeError("I could not reach GitHub, so nothing was posted.")
    if response.status_code != 201:
        raise _write_failed(response.status_code)
    return f"Posted your reply on #{request['number']}."


# ---- resolve ----------------------------------------------------------------------------------------------------------------------------------------

def prepare_resolve(username: str, args: Dict[str, Any], repo: str, fetch: Callable[..., Any], graphql: Callable[[str, Dict[str, Any]], Any], has_token: Optional[Callable[[str], bool]] = None) -> Dict[str, Any]:
    """The proposal for resolving one review thread. `graphql(query, variables)` is the turn's own read. Changes nothing. Blocking."""
    n = _checked(repo, args.get("number"), username, has_token)
    wanted = _whole(args.get("comment_id"))
    why = _text(args.get("why"), MAX_WHY_CHARS)
    if wanted is None:
        raise ChangeError("a comment_id is needed: the [id N] shown beside any comment in the thread when I read the review comments.")
    if len(why) < MIN_WHY_CHARS:
        raise ChangeError("say why the thread is settled (what was changed, or why nothing needs to be): it is shown on the card.")
    _open_pull(fetch, repo, n)
    owner, name = repo.split("/", 1)
    response = graphql(THREADS_QUERY, {"owner": owner, "name": name, "number": n})
    try:
        data = response.json() if response.status_code == 200 else None
        threads = (((data or {}).get("data") or {}).get("repository") or {}).get("pullRequest", {}).get("reviewThreads", {}).get("nodes")
    except (AttributeError, TypeError, ValueError):
        threads = None
    if not isinstance(threads, list):
        raise ChangeError(REFUSED_WORDS["not_found"])
    thread = next((t for t in threads if isinstance(t, dict) and any(isinstance(c, dict) and c.get("databaseId") == wanted for c in ((t.get("comments") or {}).get("nodes") or []))), None)
    if thread is None or not str(thread.get("id") or ""):
        raise ChangeError(REFUSED_WORDS["no_thread"])
    if thread.get("isResolved"):
        raise ChangeError(REFUSED_WORDS["resolved"])
    first = ((thread.get("comments") or {}).get("nodes") or [{}])[0] or {}
    replies = max(int((thread.get("comments") or {}).get("totalCount") or 1) - 1, 0)
    card = {"action": "resolve_thread", "heading": "Resolve this thread?", "apply_label": "Resolve it", "decline_label": "Leave it open",
            "title": f"{_text(thread.get('path'), 90) or 'A review thread'} on #{n}",
            "rows": [{"label": "Started by", "value": _text((first.get("author") or {}).get("login"), 60) or "someone"},
                     {"label": "What they said", "value": _text(first.get("body"), 200) or "(no text)"},
                     {"label": "Replies", "value": str(replies)},
                     {"label": "Why I think it is settled", "value": why}],
            "notice": "Resolving marks the thread as done on GitHub, as you. Anyone can reopen it, and nothing else changes.", "destructive": False}
    return {"proposal_id": uuid.uuid4().hex, "username": username, "title": card["title"], "subject": "pull request", "card": card,
            "request": {"repo": repo, "number": n, "thread_id": str(thread["id"])}, "apply": apply_resolve}


def apply_resolve(proposal: Dict[str, Any], post: Callable[..., Any] = _post) -> str:
    """Resolves the stored thread. Only called after Apply. Blocking."""
    request = proposal["request"]
    token = _own_token(proposal["username"])
    if not token:
        raise ChangeError(REFUSED_WORDS["no_token"])
    _audit(proposal["username"], request["repo"], "pr_resolve")
    try:
        response = post(token, "/graphql", {"query": RESOLVE_MUTATION, "variables": {"id": request["thread_id"]}})
    except requests.RequestException:
        raise ChangeError("I could not reach GitHub, so nothing was resolved.")
    if response.status_code != 200:
        raise _write_failed(response.status_code)
    try:
        resolved = (((response.json() or {}).get("data") or {}).get("resolveReviewThread") or {}).get("thread", {}).get("isResolved")
    except (AttributeError, TypeError, ValueError):
        resolved = None
    if resolved is not True:
        raise ChangeError("GitHub did not resolve it (your token may not be allowed to). Nothing was changed.")
    return f"Resolved the thread on #{request['number']}."


# ---- post a saved review ----------------------------------------------------------------------------------------------------------------------------

REVIEW_REFUSED = {
    "none": "I have no saved review of pull request #{n} for you (a review is kept for 14 days, and only one made by asking me to review that pull request). Ask me to review it first, then I can post it.",
    "moved": "Pull request #{n} has new commits since I reviewed it (I reviewed {old}, it is now at {new}), so my findings may no longer match the code. Ask me to review it again, then I can post that.",
    "range": "The review of #{n} has {count} findings, numbered 1 to {count}; {bad} is not one of them.",
    "none_left": "There is nothing left to post: every finding of that review was dismissed.",
    "other": "The review you were looking at (commit {asked}) is not the one I have saved: that is a newer review, of commit {saved}. Ask me to post that one, or to review the pull request again.",
    "files": "I could not read the changed files of that pull request, so I cannot tell which lines I can comment on.",
}
FILE_PAGES = 3                      # of 100 changed files each, as pr_review_service reads them


def _chosen(saved: Dict[str, Any], wanted: Any, dismissed: Any, n: int) -> tuple:
    """(the findings to post, how many were left out for being dismissed). `wanted` is the finding numbers as the person was shown them (1 is the first), or nothing for all of them."""
    findings = list(saved.get("findings") or [])
    if wanted in (None, [], ()):
        picks = list(range(1, len(findings) + 1))
    else:
        picks = []
        for item in wanted if isinstance(wanted, (list, tuple)) else [wanted]:
            number = _whole(item)
            if number is None or number > len(findings):
                raise ChangeError(REVIEW_REFUSED["range"].format(n=n, count=len(findings), bad=_text(str(item), 20) or "that"))
            if number not in picks:
                picks.append(number)
    skip = set(dismissed or ())
    kept = [findings[i - 1] for i in picks if str(findings[i - 1].get("id")) not in skip]
    return kept, len(picks) - len(kept)


def _changed_lines(fetch: Callable[..., Any], repo: str, n: int) -> Dict[str, Any]:
    """{file: the lines of it a comment may sit on} for the pull request as it is now."""
    lines: Dict[str, Any] = {}
    for page in range(1, FILE_PAGES + 1):
        response = fetch(f"/repos/{repo}/pulls/{n}/files", {"per_page": 100, "page": page})
        chunk = response.json() if response.status_code == 200 else None
        if not isinstance(chunk, list):
            if page == 1:
                raise ChangeError(REVIEW_REFUSED["files"])
            break
        for item in chunk:
            if isinstance(item, dict) and item.get("filename"):
                lines[str(item["filename"])] = pr_review_post.commentable_lines(item.get("patch"))
        if len(chunk) < 100:
            break
    return lines


def prepare_review(username: str, args: Dict[str, Any], repo: str, fetch: Callable[..., Any], saved: Optional[Dict[str, Any]], dismissed: Any = None,
                   has_token: Optional[Callable[[str], bool]] = None) -> Dict[str, Any]:
    """The proposal for posting the person's saved review of this pull request ({proposal_id, username, title, subject, card, request, apply}); raises ChangeError with the reason when there can be none. Changes nothing. Blocking.
    `saved` is what pr_review_store.load gave for this person, repository and number (the findings come from there, never from the model); `dismissed` the finding ids the person dismissed since."""
    n = _checked(repo, args.get("number"), username, has_token)
    if not saved or not saved.get("findings"):
        raise ChangeError(REVIEW_REFUSED["none"].format(n=n))
    asked = re.sub(r"[^0-9a-f]", "", str(args.get("commit") or "").lower())[:40]
    if asked and not str(saved.get("head") or "").lower().startswith(asked):
        raise ChangeError(REVIEW_REFUSED["other"].format(n=n, asked=asked[:7], saved=_text(saved.get("head"), 7)))
    pull = _open_pull(fetch, repo, n)
    head = str((pull.get("head") or {}).get("sha") or "")
    if not head or head != str(saved.get("head") or ""):
        raise ChangeError(REVIEW_REFUSED["moved"].format(n=n, old=_text(saved.get("head"), 7), new=_text(head, 7)))
    chosen, left_out = _chosen(saved, args.get("findings"), dismissed, n)
    if not chosen:
        raise ChangeError(REVIEW_REFUSED["none_left"])
    inline, loose = pr_review_post.split_findings(chosen, _changed_lines(fetch, repo, n))
    notes = saved.get("notes") or []
    body = pr_review_post.review_body(n, head, inline, loose, notes) + SIGNATURE
    fallback = pr_review_post.review_body(n, head, inline, loose, notes, everything_here=True) + SIGNATURE
    comments = pr_review_post.review_comments(inline)
    rows = [{"label": "Where", "value": f"A review of pull request #{n}, at the commit I reviewed ({head[:7]}), which is still its latest"},
            {"label": f"On the code ({len(inline)})", "value": "\n\n".join(f"{item.get('file')}:{item.get('line')}\n{pr_review_post.comment_text(item)}" for item in inline) or "none"}]
    if loose:
        rows.append({"label": f"In the review's text ({len(loose)})", "value": "\n".join(pr_review_post.one_line(item) for item in loose)})
    if left_out:
        rows.append({"label": "Left out", "value": f"{left_out} finding{'s' if left_out != 1 else ''} you dismissed earlier"})
    rows.append({"label": "What I will post", "value": body})
    card = {"action": "post_pr_review", "heading": "Post this review?", "apply_label": "Post it", "decline_label": "Don't post", "title": f"#{n} on {repo}", "rows": rows,
            "notice": "It is posted with your GitHub account, as a review that only comments (it does not approve or ask for changes), so everyone on the pull request sees it as you, and GitHub may email them. Each comment's text is shown above; the last line says Sonic wrote it.",
            "destructive": False}
    return {"proposal_id": uuid.uuid4().hex, "username": username, "title": card["title"], "subject": "pull request review", "card": card,
            "request": {"repo": repo, "number": n, "commit_id": head, "body": body, "comments": comments, "fallback_body": fallback, "in_text": len(loose)}, "apply": apply_review}


def apply_review(proposal: Dict[str, Any], post: Callable[..., Any] = _post) -> str:
    """Posts the stored review and returns one plain sentence (raises ChangeError with the reason when it could not). Only called after Apply. If GitHub will not take the comments on the code (a line it
    does not accept), the same findings are posted once more, all in the review's text, so the person's approval is not wasted. Blocking."""
    request = proposal["request"]
    token = _own_token(proposal["username"])
    if not token:
        raise ChangeError(REFUSED_WORDS["no_token"])
    path = f"/repos/{request['repo']}/pulls/{request['number']}/reviews"
    _audit(proposal["username"], request["repo"], "pr_review_post")
    payload = {"commit_id": request["commit_id"], "body": request["body"], "event": "COMMENT", "comments": request["comments"]}
    try:
        response = post(token, path, payload)
        if response.status_code == 422 and request["comments"]:
            payload = {"commit_id": request["commit_id"], "body": request["fallback_body"], "event": "COMMENT"}
            response = post(token, path, payload)
    except requests.RequestException:
        # A request that timed out may still have been received, so this does not say "nothing was posted": a second try could post the review twice.
        raise ChangeError("I lost the connection to GitHub, so I cannot tell whether the review was posted. Look at the pull request before asking me again.")
    if response.status_code == 422:
        raise ChangeError("GitHub would not take that review (the pull request may have changed since I read it). Nothing was posted.")
    if response.status_code not in (200, 201):
        raise _write_failed(response.status_code)
    on_code = len(payload.get("comments") or [])
    in_text = int(request.get("in_text") or 0)
    also = f" and {in_text} more finding{'s' if in_text != 1 else ''} in its text (not on a changed line)" if in_text else ""
    return f"Posted your review on #{request['number']}" + (f", with {on_code} comment{'s' if on_code != 1 else ''} on the code{also}." if on_code else ", with the findings in its text.")
