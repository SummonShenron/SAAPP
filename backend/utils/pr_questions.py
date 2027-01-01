"""Whether a message about a pull request asks for more than a summary of its code changes: what was SAID (comments, feedback, a thread), what was DECIDED (approved, changes requested, who still has to review),
whether its checks pass, or one file's patch (2026-11-20).

WHY. A message about a pull request was routed to the one-shot review node (agent_workflow.pr_summarizer_node), which writes an overview from the description, commits and patches in a single model call. It never fetches
comments, reviews or checks, and cannot take a follow-up, so "what did Dana say about the retry logic on PR 4?" got a summary of the diff instead of an answer. Such a question goes to the tool agent, which has
read_pull_request and read_pr_file_diff for exactly this. Plain "review PR #4" or "summarize the latest pull request" stays on the one-shot node: this only fires on the detail words below.

WATCHING TOO (2026-12-16). "can you track the pr?" went to the one-shot overview as well: it named no detail word, the reasoner flagged a pull request, and the overview answered with the wrong pull request and no card. Asking Sonic to
track, watch or follow a pull request is the tool agent's too, because only it has watch_pull_request (the Yes / No card). `asks_to_watch` also takes "track it" when one of the last few messages is about a pull request.

Decided in code with no model call, like the other route gates. A miss keeps the old one-shot answer; a false hit costs one tool-agent turn. Pure, never raises."""
import re
from typing import Any, Iterable, Optional

from backend.utils.accepted_offers import is_go_ahead

_PR = re.compile(r"\b(?:prs?|pull[- ]?requests?)\b|#\d+", re.IGNORECASE)
_DETAIL = re.compile(
    r"\b(?:comments?|commented|feedback|discussions?|threads?|conversations?|repl(?:y|ies|ied)|reviewers?|approv(?:ed|al|als|e)|changes? requested|requested changes|request(?:ed)? changes|"
    r"who (?:reviewed|approved|commented)|(?:reviewed|approved) by|waiting (?:on|for) (?:a )?review|"
    r"(?:status |ci |check )?checks?|check runs?|ci|passing|failing|green|red|mergeable|"
    r"what did \w+ (?:say|think|write|comment|ask|suggest)|which files|files? changed|"
    r"(?:diff|patch|changes?) (?:of|to|in|for|on) [\w./-]+\.\w+|line \d+ of|inline)\b",
    re.IGNORECASE,
)


_WATCH_VERBS = (r"track|watch|monitor|keep (?:an eye|eyes|tabs|track) on|keep an eye out for|stay on top of|follow(?: along| up on)?|"
                r"(?:let|tell) me (?:know )?(?:when|if)|notify me|alert me|ping me")
_WATCH = re.compile(rf"\b(?:{_WATCH_VERBS})\b", re.IGNORECASE)
# "track it", "keep an eye on this", "watch the PR": the verb is followed at once by what is watched (not "watch this weekend").
_WATCH_OBJECT = re.compile(rf"\b(?:{_WATCH_VERBS})\s+(?:it|this|that|them|the (?:pr|pull request)|this (?:pr|pull request))\b(?!\s+(?:week|weekend|morning|evening|afternoon|night|time|year|month|one|way)\b)", re.IGNORECASE)
_NOT_A_WATCH = re.compile(r"\b(?:watch|follow|track|monitor)(?:ed|ing)? (?:a |the |this |that )?(?:video|movie|show|game|channel|tutorial|account|me)\b", re.IGNORECASE)
RECENT_MESSAGES = 3     # how far back "track it" looks for a pull request


def asks_to_watch(text: str, recent: Iterable[Any] = ()) -> bool:
    """True when the message asks Sonic to track, watch or follow a pull request: it says so with the pull request named, or says "track it" / "watch this" with a pull request in one of the last few messages
    (`recent`, newest last: texts). Pure; never raises."""
    try:
        sample = str(text or "")
        if not sample.strip() or not _WATCH.search(sample) or _NOT_A_WATCH.search(sample):
            return False
        if _PR.search(sample):
            return True
        recent_texts = [str(item or "") for item in list(recent)[-RECENT_MESSAGES:]]
        return bool(_WATCH_OBJECT.search(sample)) and any(_PR.search(item) for item in recent_texts)
    except Exception:
        return False


def asks_pr_details(text: str) -> bool:
    """True when the message is about a pull request AND asks about its comments, reviews, approval, checks or one file's patch. Pure."""
    try:
        sample = str(text or "")
        if not sample.strip() or not _PR.search(sample):
            return False
        return bool(_DETAIL.search(sample))
    except Exception:
        return False


# A request for the file-by-file review (backend/services/pr_review_service.py) rather than the one-shot overview: the "Review with Sonic" button's own words ("Review pull request #N with Sonic: a full review,
# file by file."), or any "full / deep / careful review", or "find the bugs in PR 4". Plain "review PR #4" stays the overview.
_DEEP_REVIEW = re.compile(
    r"\b(?:(?:full|deep|thorough|thoroughly|careful|carefully|detailed|agentic|proper|real|code|file[- ]by[- ]file|line[- ]by[- ]line)\s+(?:code\s+)?review|review\b[^.\n]{0,60}\bwith sonic|"
    r"(?:find|look for|hunt for|check for|spot|catch)\s+(?:any |all |the )?(?:bugs?|problems?|issues?|defects?|mistakes?|vulnerabilit(?:y|ies))\b)",
    re.IGNORECASE,
)
_STRONG_REVIEW = re.compile(r"\b(?:stronger|strongest|better|bigger|smarter|best|more (?:capable|careful))\s+(?:model|review)|\bsonnet\b|\bextra careful\b|\bmost careful\b", re.IGNORECASE)


# A request to put Sonic's review findings on GitHub ("post those findings on PR 231", "comment the review on the pull request", "publish your review to GitHub"): post_pr_review (a card the person approves) is the
# tool agent's. It needs a pull request or GitHub named in the same message, and a posting verb near findings / review / comments.
_POST_REVIEW = re.compile(r"\b(?:post|publish|submit|send|leave|put|push|share|add|write|comment)\b[^.\n]{0,60}\b(?:findings?|review|comments?)\b", re.IGNORECASE)
_GITHUB = re.compile(r"\bgithub\b", re.IGNORECASE)
# "submit PR 5 for review", "send it back for code review", "put it up for review": a pull request SENT to be reviewed, which is not Sonic posting its own findings.
_FOR_REVIEW = re.compile(r"\b(?:for|up for|to be|awaiting|pending)\s+(?:a\s+|the\s+|my\s+|another\s+|an\s+)?(?:(?:code|peer|final|second|human|proper)\s+)?review\b", re.IGNORECASE)


# "review it and post it to github": the review comes first and the posting verb points back at it.
_REVIEW_THEN_POST = re.compile(r"\breview\b[^.\n]{0,80}?\b(?:post|publish|submit)\s+(?:(?:it|that|this|them)\b|(?:to|on|onto)\b)", re.IGNORECASE)
_NAMED_PR = re.compile(r"(?:\bprs?|\bpull[- ]?requests?|/pull/)\s*#?(\d+)\b", re.IGNORECASE)
_HASH_NUMBER = re.compile(r"(?<![\w&/])#(\d+)\b")
_OVERVIEW_HEADING = re.compile(r"\bPR Review Summary for \S+ #(\d+)\b")                      # what Sonic's own overview is about, whatever else its notes mention
_ISSUE_NUMBER = re.compile(r"\bissues?\s*(?:number\s*)?#\d+", re.IGNORECASE)          # GitHub numbers issues in the same run as pull requests


# The follow-ups that only make sense after a review: "post it", "yes please post the review", "post those findings", "post your review on 269". They name no pull request or GitHub, so they count only when one of
# the last few messages was about a review (2026-12-30: the card often had to be asked for twice).
_SHORT_POST = re.compile(r"\b(?:post|publish|submit)\s+(?:it|that|this|them|those|these)\b|\b(?:post|publish|submit|put|add|leave|send|share|comment)\b[^.\n]{0,40}\b(?:review|findings?|comments?)\b", re.IGNORECASE)
_NOT_POSTING = re.compile(r"\b(?:don'?t|do not|no need to|never|not|without|hold off(?: on)?|before you)\s+(?:\w+\s+)?(?:post|publish|submit)(?:ing)?\b", re.IGNORECASE)
_ASKS_ABOUT = re.compile(r"^\W*(?:did|have|has|had|was|were|why|when|where|is|does|how)\b", re.IGNORECASE)          # "did you post it?" asks, it does not ask for it
_ELSEWHERE = re.compile(r"\b(?:linkedin|instagram|slack|discord|muse|calendar|blog|feed)\b", re.IGNORECASE)
_OFFERS_POST = re.compile(r"\b(?:want me to|would you like(?: me)? to|should i|shall i|i can|i could|say the word|if you(?:'d)? like|let me know if)\b[^.?!\n]{0,80}\bpost\b|\bpost\b[^.?!\n]{0,60}\?", re.IGNORECASE)
_FINDINGS = re.compile(r"\bfindings?\b", re.IGNORECASE)


def _about_a_review(text: str) -> bool:
    return bool(re.search(r"\breview", text, re.IGNORECASE) and (_FINDINGS.search(text) or _PR.search(text) or _GITHUB.search(text)))


def named_pr_number(text: Any) -> Optional[int]:
    """The pull request a message names outright ("PR 7", "pull request #7", "#7", a /pull/7 link), or None. A bare number, a word like "first", or "issue #7" names none. Pure."""
    sample = str(text or "")
    match = _OVERVIEW_HEADING.search(sample) or _NAMED_PR.search(sample) or _HASH_NUMBER.search(_ISSUE_NUMBER.sub(" ", sample))
    return int(match.group(1)) if match else None


def asks_post_review(text: str, recent: Iterable[Any] = ()) -> bool:
    """True when the message asks Sonic to post its review findings (or a review) to a pull request or GitHub: said in full, or, with a review in one of the last few messages (`recent`, newest last: texts),
    as a short "post it", or a yes to the offer to post in the reply just before. Pure; never raises."""
    try:
        sample = _FOR_REVIEW.sub(" ", str(text or ""))
        if not sample.strip() or _NOT_POSTING.search(sample):
            return False
        if (_PR.search(sample) or _GITHUB.search(sample)) and (_POST_REVIEW.search(sample) or _REVIEW_THEN_POST.search(sample)):
            return True
        earlier = [str(item or "") for item in list(recent)[-RECENT_MESSAGES:]]
        if not any(_about_a_review(item) for item in earlier):
            return False
        if is_go_ahead(sample):
            return bool(_about_a_review(earlier[-1]) and _OFFERS_POST.search(earlier[-1]))
        return bool(_SHORT_POST.search(sample) and not _ASKS_ABOUT.search(sample) and not _ELSEWHERE.search(sample))
    except Exception:
        return False


def asks_deep_review(text: str) -> bool:
    """True when the message names a pull request AND asks for a real, file-by-file review of it (not a summary). Pure; never raises."""
    try:
        sample = str(text or "")
        return bool(sample.strip() and _PR.search(sample) and _DEEP_REVIEW.search(sample))
    except Exception:
        return False


# A request to review the person's own uncommitted changes (no pull request named): "review the current working changes", "look over my changes", "review what I changed", "code review my uncommitted work".
# A message that names a pull request is a pull request question, whatever else it says.
_WORKING_REVIEW = re.compile(
    r"\b(?:review|look over|look through|go over|audit|critique|proofread|check(?: over)?|code[- ]review)\b[^.\n]{0,40}?"
    r"(?:\b(?:working|uncommitted|unstaged|unpushed|unmerged|pending|local|current)(?:[- ]tree)?\s+(?:changes?|edits?|diffs?|work|code|files?|tree|copy)\b"
    r"|\b(?:my|our)\s+(?:changes?|edits?|diffs?|work|working tree)\b"
    r"|\bwhat\s+(?:i|we)\s+(?:changed|did|have changed)\b)",
    re.IGNORECASE,
)


def asks_working_review(text: str) -> bool:
    """True when the message asks to review the person's own uncommitted changes and names no pull request. Pure; never raises."""
    try:
        sample = str(text or "")
        return bool(sample.strip() and not _PR.search(sample) and _WORKING_REVIEW.search(sample))
    except Exception:
        return False


def asks_strong_review(text: str) -> bool:
    """True when the message asks for the stronger (dearer) model on the review. The review is run on the cheap model otherwise, whatever the model itself would like. Pure; never raises."""
    try:
        return bool(_STRONG_REVIEW.search(str(text or "")))
    except Exception:
        return False


def pull_request_number(value: Any) -> Any:
    """The pull request number a tool argument names (7, "7", "#7"), or None. Pure; never raises."""
    try:
        text = str(value if value is not None else "").strip().lstrip("#")
        return int(text) if text.isdigit() and 0 < int(text) < 10 ** 8 else None
    except Exception:
        return None
