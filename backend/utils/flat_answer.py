"""A short, flat answer where the person usually says more (Jack, 2026-12-02).

WHY. Text has no tone of voice, but a person's own habit can stand in for it: someone who usually answers "how are you" with a few sentences and now says "fine" may be keeping something back.
The mood read looks at one message and its recent context, so a lone "fine" gives it nothing. Looked at against Jack's own past short answers to such questions, 10 of 14 were low moments; the
other 4 were two code requests and two real questions, and the gate below leaves all four out (chosen on those 14, so expect worse in use).

THE GATE, all of it:
- a conversational turn, signed in, no safety context, not a goodbye, a card pick or an attachment (the caller's checks, app.py);
- Sonic's last reply asked how they, or something of theirs, was going (asked_about_them), and was not code work;
- their message is a statement or a stock rhetorical question ("who cares", "what's the point"): any other question is a question, not an answer, and a hurting one ("why don't they want me")
  carries its feeling in its words, where the mood read can see it; and it does not open by asking for work ("commit it", "can you check") (counts_as_answer);
- it is only for SHORT answers: a low moment told at length is left to the mood read, on purpose;
- it is far shorter than their usual answer to such a question (is_flat): at most a quarter of the median, or 3 words, once there are MIN_SAMPLES to go on, and only for someone whose usual is
  at least MIN_USUAL words.

WHAT THEN. The reply gets one private line (note): do not shrink to match, do not mention length, do not press. It changes how Sonic replies and nothing else: no card, no safety level.

WHAT IS KEPT. The word counts of their last KEEP answers to such questions, per person, in `answer_lengths`: numbers only, never a word they wrote. Erased by "forget everything"
(backend/utils/memory_erase.py). Nothing is read back from their conversations, so it starts with nothing and stays quiet until it has MIN_SAMPLES.

The database is passed in. No model call. Nothing about a message is logged.
"""
import logging
import os
import re
from statistics import median
from typing import Any, List, Optional

logger = logging.getLogger("SASS Logger")

COLLECTION = "answer_lengths"
KEEP = 200
MIN_SAMPLES = 20
MIN_USUAL = 8               # someone whose usual answer is a few words has no flat one
SHARE = 0.25
FLOOR_WORDS = 3

_TAG_RE = re.compile(r"<<<.*?>>>", re.DOTALL)
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+|\n+")
# A question about THEM: how they are, how something of theirs is going or went, what is on their mind.
_ABOUT_THEM_RE = re.compile(
    r"\bhow (?:are|r) (?:you|u)\b|\bhow(?:'re| are) (?:you|things|we)\b|\bhow(?:'s| is| has| was| did)\b[^?]{0,70}\b(?:you|your|it|that|things|day|night|week|weekend|morning|evening|going|go|been|feel\w*|sleep\w*)\b"
    r"|\bhow (?:are|have) you (?:been|doing|feeling|holding)\b|\bwhat(?:'s| is) (?:been )?(?:on your mind|going on|up with you|new with you)\b|\bhow do you feel\b|\bhow(?:'s| is) (?:he|she|they)\b",
    re.IGNORECASE,
)
# Questions that ask for nothing. Apostrophes are removed before matching. A short list on purpose: anything else with a question mark is left to the mood read.
_RHETORICAL_RE = re.compile(
    r"^\W*(?:(?:i mean|idk|ugh|man|like|but|and|so|well|honestly)\W+)*(?:"
    r"who cares|who even cares|whats the point|what is the point|why bother|why even (?:try|bother)|why do i (?:even )?(?:try|bother)|so what|what for|what else is new|who knows|why me|what now"
    r"|does it (?:even |really )?matter|what (?:does it|difference does it) (?:matter|make)|whats it matter|when has it ever|what am i (?:supposed|meant) to do"
    r")"
    # only a few closing words may follow, so "who cares for the dog while i am away?" stays a question
    r"(?:\s+(?:anyway|anyways|anymore|now|then|though|really|trying|at all|at this point|lol|honestly|tbh|man|about (?:it|that|this|me)|of (?:it|this|that|anything|any of (?:it|this)|even trying|trying)))*"
    r"\W*$",
    re.IGNORECASE,
)


# A message that opens by asking for work to be done is a request, not an answer. The app only calls this on a conversational turn, but a short "commit it" after talk can still be read as one.
# Left out on purpose: stop, do, try, look, make, use, start and find, which a low person may well open a sentence with. On Jack's history this dropped all 8 request flags and none of his 10 real ones.
_REQUEST_RE = re.compile(
    r"^\W*(?:(?:ok(?:ay)?|yeah|yes|so|now|also|and|please|pls|lets?|let's|can (?:you|u)|could (?:you|u)|would (?:you|u))\W+)*"
    r"(?:commit|push|merge|open|create|add|fix|update|remove|delete|run|check|review|read|show|list|write|build|implement|propose|apply|rename|test|deploy|pull|branch|pr|summari[sz]e|explain|search|continue|reopen|retry)\b",
    re.IGNORECASE,
)


def enabled() -> bool:
    return os.getenv("FLAT_ANSWER", "on").strip().lower() not in ("0", "false", "no", "off")


def asked_about_them(reply: Any) -> bool:
    """Whether one of the last three sentences of Sonic's reply asks how they, or something of theirs, is going. A reply with code in it is code work. Pure."""
    text = _TAG_RE.sub("", str(reply or ""))
    if "```" in text:
        return False
    sentences = [s for s in _SENTENCE_RE.split(text) if s.strip()]
    return any(s.rstrip(" *_\"')").endswith("?") and _ABOUT_THEM_RE.search(s.replace("’", "'")) for s in sentences[-3:])


def counts_as_answer(message: Any) -> bool:
    """A statement, or a stock rhetorical question. A request for work, or any other question, asks something and is not an answer. Pure."""
    text = str(message or "").strip()
    if not text or _REQUEST_RE.search(text):
        return False
    if "?" not in text:
        return True
    return bool(_RHETORICAL_RE.match(text.replace("'", "").replace("’", "")))


def is_flat(words: int, lengths: List[int]) -> bool:
    """Whether an answer of `words` words is far shorter than this person's usual one. Pure."""
    if len(lengths) < MIN_SAMPLES:
        return False
    usual = median(lengths)
    return usual >= MIN_USUAL and words <= max(FLOOR_WORDS, SHARE * usual)


def note() -> str:
    """The private line the reply is given. Pure."""
    return (
        "\n\nA SHORT ANSWER (private: never mention it): you asked how they, or something of theirs, was going, and they answered in far fewer words than they usually give a question like that. "
        "They may be holding something back, or they may simply be done or busy. Do not shrink to match them, which takes priority over mirroring their style. Do not say anything about how "
        "short it was, and do not press or ask why. Respond to what they did say, then leave one easy, warm way in if they want it."
    )


def load(db: Any, username: str) -> List[int]:
    doc = db[COLLECTION].find_one({"username": username}, {"_id": 0}) or {}
    return [int(n) for n in doc.get("lengths") or [] if isinstance(n, int) and n > 0]


def check(db: Any, username: str, previous_reply: Any, message: Any) -> Optional[str]:
    """For one conversational turn that passed the caller's checks: None when this message is not an answer to a question about them; "" when it is one of ordinary length; the note when it is flat.
    The answer's length is then kept (after the judging, so an answer never counts towards its own usual). Blocking; never raises."""
    if db is None or not username or not enabled() or not asked_about_them(previous_reply) or not counts_as_answer(message):
        return None
    words = len(str(message).split())
    try:
        lengths = load(db, username)
        flat = is_flat(words, lengths)
        db[COLLECTION].update_one({"username": username}, {"$set": {"lengths": (lengths + [words])[-KEEP:]}}, upsert=True)
    except Exception as problem:
        logger.warning("[flat answer] could not read or keep the answer lengths (%s).", type(problem).__name__)
        return None
    return note() if flat else ""
