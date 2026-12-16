"""Whether a message about a pull request asks for more than a summary of its code changes: what was SAID (comments, feedback, a thread), what was DECIDED (approved, changes requested, who still has to review),
whether its checks pass, or one file's patch (2026-11-20).

WHY. A message about a pull request was routed to the one-shot review node (agent_workflow.pr_summarizer_node), which writes an overview from the description, commits and patches in a single model call. It never fetches
comments, reviews or checks, and cannot take a follow-up, so "what did Dana say about the retry logic on PR 4?" got a summary of the diff instead of an answer. Such a question goes to the tool agent, which has
read_pull_request and read_pr_file_diff for exactly this. Plain "review PR #4" or "summarize the latest pull request" stays on the one-shot node: this only fires on the detail words below.

WATCHING TOO (2026-12-16). "can you track the pr?" went to the one-shot overview as well: it named no detail word, the reasoner flagged a pull request, and the overview answered with the wrong pull request and no card. Asking Sonic to
track, watch or follow a pull request is the tool agent's too, because only it has watch_pull_request (the Yes / No card). `asks_to_watch` also takes "track it" when one of the last few messages is about a pull request.

Decided in code with no model call, like the other route gates. A miss keeps the old one-shot answer; a false hit costs one tool-agent turn. Pure, never raises."""
import re
from typing import Any, Iterable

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
