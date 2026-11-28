"""What a message is DOING, beside the mood it carries: joking through something, winding down, asking a question, or telling news.

WHY (2026-11-27). The mood read gives a valence and a need for the message, and every low message then got the same shape of reply: how they feel first, at length. But "lol of course she
cancelled again", "ok I'm going to bed", "did I do the right thing?" and "she finally texted back" are four different acts in the same mood, and a friend answers each differently.

WHAT. `kind(message)` reads the person's own words, by fixed patterns, and returns one of KINDS or None; the first that applies wins, in the order joking, winding_down, asking, news.
`build_block(kind)` is one line for the reply prompt saying what to do FIRST. It never overrides the rest of the emotional guidance or a safety plan (the caller leaves it out there), and it
says nothing about how long a reply to someone low should be, except for someone who is leaving for the night.

NOTHING IS SAID ABOUT A HEAVY MESSAGE (2026-11-27). The block only runs on low turns, and its first version read "i have to go to my grandpa's funeral tomorrow..." as winding down ("ask nothing
and open nothing new: let them go") and "lol i hate myself" as joking ("meet the joke first"). A message with grief, fear, despair or something harsh about themselves in it, or a feeling read as
strong (HEAVY_INTENSITY or more), gets no line at all: a wrong instruction there costs far more than a missing one. And "leaving" has to mean leaving now: "i should go apologize to her" is not.

Pure, no model call, nothing logged.
"""
import re
from typing import Optional

from backend.utils.low_moves import harsh_about_self

KINDS = ("joking", "winding_down", "asking", "news")
WINDING_DOWN_MAX_WORDS = 30
HEAVY_INTENSITY = 0.6

_HEAVY_RE = re.compile(
    r"\b(?:funeral|died|dies|dying|death|passed away|miscarriage|cancer|diagnos\w*|hospital|relapse\w*|suicid\w*|self[- ]harm)\b"
    r"|\b(?:terrified|scared|afraid|panic\w*|hopeless|worthless|lonely|crying|cried|sobbing|heartbroken|devastated|dumped|broke up|left me|breaking down|falling apart|all alone|so alone)\b"
    r"|\bhate (?:my life|it|this|that|going)\b|\bcan(?:'|’)?t stand\b"
    r"|\bcan(?:'|’)?t (?:do this|take (?:it|this)|cope|breathe|go on|stop (?:crying|thinking))\b"
    r"|\bget through (?:it|this|tomorrow|tonight|the (?:day|night|week))\b|\bdon(?:'|’)?t (?:want to be here|know how i(?:'|’)?(?:ll|m))\b|\bany ?more\b|\bwant (?:it|this|everything) to (?:stop|end)\b",
    re.IGNORECASE,
)

_JOKING_RE = re.compile(r"\b(?:lol|lmao|lmfao|rofl|haha+|hehe+|jk|just kidding|kidding)\b|😂|🤣|😅|💀", re.IGNORECASE)
# "sleep on it", "sleep over at hers", "crash out on her" are not goodnights.
_NOT_THAT_SLEEP = r"(?!\s+(?:on|over|with|out|it off|in)\b)"
# A bare "gotta go" / "i should go" is leaving only when the clause ends there or says it is now: "i have to go back to that job" is not.
_CLAUSE_ENDS = r"(?=\s*(?:$|[.!,;:)]|now\b|for (?:now|tonight)\b|soon\b))"
_WINDING_DOWN_RE = re.compile(
    r"\b(?:going|heading|off|headed) to (?:bed|sleep)\b" + _NOT_THAT_SLEEP
    + r"|\bgonna (?:sleep|crash|head to bed|go to bed|try (?:to|and) sleep)\b" + _NOT_THAT_SLEEP
    + r"|\bneed to (?:sleep|get some sleep|go to bed)\b" + _NOT_THAT_SLEEP
    + r"|\bcalling it (?:a night|for tonight)\b|\bi should (?:sleep|get to bed|go to bed|go to sleep|head to bed)\b" + _NOT_THAT_SLEEP
    + r"|\b(?:i should|gotta|got to|have to) (?:go|run|head out)\b" + _CLAUSE_ENDS
    + r"|\b(?:gotta|got to|have to) (?:sleep|go to bed|go to sleep)\b" + _NOT_THAT_SLEEP
    + r"|\btry(?:ing)? to (?:get some )?sleep\b" + _NOT_THAT_SLEEP,
    re.IGNORECASE,
)
# Talking ABOUT sleep, not leaving for it: "i can't go to sleep", "ive been going to sleep crying", "every night before i go to bed".
_NOT_LEAVING_RE = re.compile(
    r"\b(?:not|never|can(?:'|’)?t|cannot|couldn(?:'|’)?t|won(?:'|’)?t|been|keep|kept|before|when|trouble|hard|for hours|every night)\b[^.!?,;]{0,30}\b(?:sleep(?:ing)?|bed)\b"
    r"|\b(?:sleep(?:ing)?|bed)\b[^.!?,;]{0,30}\b(?:every night|for hours)\b",
    re.IGNORECASE,
)
_NEWS_TIME_RE = re.compile(r"\b(?:just|finally|today|tonight|this (?:morning|afternoon|evening)|earlier|yesterday|last night|a (?:minute|second|moment|while) ago)\b", re.IGNORECASE)
_NEWS_EVENT_RE = re.compile(
    r"\b(?:got|heard|texted|called|said|told|went|came|sent|replied|emailed|messaged|happened|found out|finished|passed|failed|quit|started|signed|booked|cancell?ed|showed up|"
    r"asked|offered|rejected|accepted|broke|fixed|moved|met|saw)\b",
    re.IGNORECASE,
)

_BLOCKS = {
    "joking": "they are joking through it. Meet the joke first, in one light clause of your own, before anything heavier; do not explain it or turn it into a concern.",
    "winding_down": "they are winding down for the night. Keep this one to a few sentences, ask nothing and open nothing new: let them go.",
    "asking": "they asked you something. Answer it in your first sentence, before anything about how they feel.",
    "news": "they are telling you something that happened. Respond to the news itself first, specifically: what happened and what it changes. Not a summary of it, and not a check on their feelings.",
}


def heavy(message: Optional[str], intensity: Optional[float] = None) -> bool:
    """Whether the message is too heavy for a one-line instruction about what it is doing: grief, fear, despair or something harsh about themselves, or a feeling read as strong. Pure."""
    text = str(message or "")
    return float(intensity or 0.0) >= HEAVY_INTENSITY or bool(_HEAVY_RE.search(text)) or harsh_about_self(text)


def kind(message: Optional[str], intensity: Optional[float] = None) -> Optional[str]:
    """One of KINDS for what the message is doing, or None when none of the patterns applies or the message is heavy (`intensity` is the feeling in force, when the caller has it). Pure."""
    text = str(message or "").strip()
    if not text or heavy(text, intensity):
        return None
    if _JOKING_RE.search(text):
        return "joking"
    if "?" not in text and len(text.split()) <= WINDING_DOWN_MAX_WORDS and _WINDING_DOWN_RE.search(text) and not _NOT_LEAVING_RE.search(text):
        return "winding_down"
    if "?" in text:
        return "asking"
    if _NEWS_TIME_RE.search(text) and _NEWS_EVENT_RE.search(text):
        return "news"
    return None


def build_block(found: Optional[str]) -> str:
    """The prompt line for what the message is doing ("" when nothing was read). Pure."""
    if found not in _BLOCKS:
        return ""
    return f"\nWHAT THIS MESSAGE IS DOING (read from their own words; do this first, and the rest of your guidance still holds): {_BLOCKS[found]}\n"
