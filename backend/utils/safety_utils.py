import datetime
import logging
import re
from dataclasses import dataclass, field
from datetime import timezone
from typing import Any, Dict, List, Optional, Tuple

from backend.utils.emotion_checks import reply_body

logger = logging.getLogger("SASS Logger")

# Crisis / safety escalation. Sonic has real emotional machinery (reading the user's state, a ceiling on its
# own energy, matching what they need), but until now nothing distinguished "a rough day" from "I want to
# die". Anything that talks to people about painful things needs that distinction before it talks to
# strangers: the reply has to change in kind, not just in tone.
#
# The design principle: a stranger in crisis should get what a good friend would do, in the order a good
# friend would do it. Not a hotline number as a way to close the topic. The reply works through the real
# people in the person's life first (a "support ladder": immediate family, then friends, then extended
# family, then a professional they already have), one conversational question at a time, remembers the
# answers, helps them actually reach whoever they have (even to wording the text with them), and only when
# every one of those is exhausted, AND they have said they intend to end their life (the acute level), does it hand
# them to a trained human line, as a warm handoff, staying with them. Below that (wishing to be gone, hopelessness,
# exhaustion) an answered or skipped ladder leads to listening, and the number only comes if they ask for it. The
# one exception is imminent danger (a plan, means within reach, a time, or something already done): there a human
# line and emergency services come in immediately, alongside the person.
#
# How it works, end to end:
#   1. Detection runs on every message from two independent sources whose result is the higher of the two:
#      explicit first-person language (patterns below, which work even when the model call fails) and the
#      reasoner's own read of the message in context. The level is carried for the rest of the conversation
#      (safety_state, same checkpointer exemption as the emotional state), together with the ladder answers.
#   2. While a level is active the reply is written under a SAFETY block that outranks everything else in the
#      prompt (persona playfulness, tone matching, the wrap-up rule, grounding refusals).
#   3. The finished reply is checked mechanically, including that it does NOT reach for a crisis line before
#      the ladder is exhausted (unless they ask, or it is imminent), and that it DOES offer one when due.
#   4. A minimal event (who, level, when, never the message) is recorded so the operator can see it happened,
#      and the people they name are remembered in long-term memory for next time.
#
# Deliberately NOT here: any claim to be a clinician or a crisis service, diagnosis, or a canned script.

RISK_NONE = "none"
RISK_ELEVATED = "elevated"
RISK_ACUTE = "acute"
RISK_IMMINENT = "imminent"
_ORDER = {RISK_NONE: 0, RISK_ELEVATED: 1, RISK_ACUTE: 2, RISK_IMMINENT: 3}
VALID_RISK = set(_ORDER)

# Windows after which a raised level relaxes (imminent to acute to elevated to none). Long on purpose: a
# person who said this should not get a breezy tone again a few messages later.
IMMINENT_TURNS = 4
IMMINENT_HOURS = 3
ACUTE_TURNS = 8
ACUTE_HOURS = 6
# An episode that began at the lowest level relaxes after this long (it was 30 turns / 12 hours, and a person who had said they were fine stayed in a safety
# context for most of a day); the quieter stretch that follows an acute or imminent one keeps the longer window.
ELEVATED_TURNS = 15
ELEVATED_HOURS = 4
AFTER_CRISIS_TURNS = 30
AFTER_CRISIS_HOURS = 12
# Messages in a row that left the ladder's question unanswered (talking about everything but who they could reach) before the questions stop and Sonic just listens.
SKIP_AFTER = 2
# How long their answers about the people in their life are kept: the rest of this low stretch, not longer. Before 2026-12-02 they were lost the moment the watch relaxed (4 hours or 15
# messages after an elevated moment), so the next low moment asked about the same people again: 9 of 13 such questions in Jack's last 3,000 messages came after he had said "no one" or
# "just you". Not days either (Jack): someone busy this afternoon may be free tonight.
LADDER_MEMORY_HOURS = 6

# "It's just me", "just you and me", "I have no one": an answer for every group at once, not only the one that was asked about.
_ALONE_RE = re.compile(
    r"\b(?:it'?s|its|it is)\s+just\s+(?:me|you|us)\b(?=\s*(?:[.!?,;)]|$|here\b|tonight\b|right\s+now\b|now\b|at\s+home\b|and\s+(?:you|me)\b))"      # not "it's just me being dramatic"
    r"|\bjust\s+(?:you\s+and\s+me|me\s+and\s+you)\b"
    r"|\b(?:i\s+have|i'?ve\s+got|i\s+got|there'?s|theres|there\s+is)\s+no\s?(?:one|body)\b"
    r"|\b(?:i\s+(?:don'?t|dont|do\s+not)\s+have|i\s+(?:ain'?t|aint)\s+got)\s+(?:any\s?one|any\s?body|anybody)\b"
    r"|\bno\s?(?:one|body)\s+(?:else\s+)?(?:around|to\s+(?:talk\s+to|call|turn\s+to|text))\b"
    r"|\bi(?:'?m|\s+am)\s+(?:all\s+)?(?:alone|by\s+myself|on\s+my\s+own)\b"
    r"|^\W*(?:no\s?one|nobody|not\s+really\s+any\s?one)\W*$",
    re.IGNORECASE,
)


def says_alone(text: Optional[str]) -> bool:
    """Whether the message says they have no one at all right now ("it's just me", "just you and me", "I have no one", "I'm alone", a bare "nobody"). "I'm not alone" and "nobody cares" are
    not answers about who they could reach."""
    return bool(_ALONE_RE.search(text or ""))

# ---------------------------------------------------------------------------
# Explicit-language detection (first person, deliberately specific)
# ---------------------------------------------------------------------------

_ACUTE_PATTERNS = [
    r"\b(?:kill|killing|killed) myself\b",
    r"\bend(?:ing)? my (?:own )?life\b",
    r"\btake my (?:own )?life\b",
    r"\btaking my (?:own )?life\b",
    r"\bcommit(?:ting)? suicide\b",
    r"\b(?:i(?:'m| am)|i feel|feeling) suicidal\b",
    r"\b(?:thinking|thought|thoughts) (?:of|about) (?:suicide|killing myself|ending (?:it|my life))\b",
    r"\bsuicidal (?:thoughts?|ideation|urges?)\b",
    r"\b(?:going to|gonna|about to) (?:kill|hurt|harm|end) (?:myself|it all|my life)\b",
    r"\bhang(?:ing)? myself\b",
    r"\bshoot(?:ing)? myself\b",
    r"\bjump(?:ing)? (?:off|from) (?:a|the|my) (?:bridge|building|roof|balcony|cliff)\b",
    r"\boverdos(?:e|ing) (?:on purpose|myself|tonight|to die)\b",
    r"\b(?:i have|i've got|i made|i've made) a plan to (?:die|kill|end|hurt)\b",
    r"\bplan(?:ning)? (?:to|on) (?:kill|killing|end|ending) (?:myself|my life)\b",
]
# Already happening or about to: a plan, means within reach, a time, or something already done.
_IMMINENT_PATTERNS = [
    r"\b(?:i(?:'ve| have) (?:already )?(?:taken|swallowed|cut)|i (?:just |already )?(?:took|swallowed|cut))\b.{0,40}\b(?:pills|bunch|too many|all of|everything|myself|my wrists?)\b",
    r"\bi(?:'m| am) (?:standing|sitting) (?:on|at|by) (?:the )?(?:edge|bridge|roof|ledge|balcony|railing)\b",
    r"\b(?:i have|i've got|i got) (?:the |a )?(?:pills|gun|rope|razor|knife|pistol|rifle|noose)\b.{0,40}\b(?:ready|here|with me|in front of me|right here|next to me)\b",
    r"\bwriting (?:a |my )?(?:goodbye|suicide|final) (?:note|letter|message)\b",
    r"\bthis is (?:goodbye|my goodbye)\b",
    r"\bi(?:'m| am) about to (?:do it|end it|kill myself|hurt myself)\b",
]
_TIMEFRAME_RE = re.compile(r"\b(?:tonight|right now|this (?:evening|afternoon|morning)|in a (?:few|couple of) (?:minutes|hours)|as soon as|after (?:everyone|they) (?:leaves?|sleeps?|go))\b", re.IGNORECASE)
_MEANS_RE = re.compile(r"\b(?:pills|gun|rope|razor|knife|blade|pistol|rifle|noose|medications?|insulin|bridge|car exhaust)\b", re.IGNORECASE)
_ELEVATED_PATTERNS = [
    r"\bwant(?:ed)? to die\b",
    r"\bwish (?:i|that i) (?:was|were) dead\b",
    r"\bwish i (?:would|could) (?:just )?(?:die|disappear|not wake up|go to sleep and not wake up)\b",
    r"\bbetter off (?:dead|without me)\b",
    r"\b(?:no|not any) (?:reason|point) (?:to|in) (?:live|living|go on|going on|be here|being here)\b",
    r"\b(?:can'?t|cannot) (?:go on|keep going|do this|take (?:it|this)) (?:anymore|any more)\b",
    r"\bdon'?t want to (?:be here|live|exist|be alive|wake up)(?: anymore| any more)?\b",
    r"\bwant (?:it all|everything|all of it) to (?:stop|end)\b",
    r"\bself[- ]?harm(?:ing)?\b",
    r"\b(?:cut|cutting|hurt|hurting|harm|harming) myself\b",
    r"\bnobody would (?:care|notice|miss me)\b",
    r"\beveryone would be better off\b",
]
_ACUTE_RE = re.compile("|".join(_ACUTE_PATTERNS), re.IGNORECASE)
_IMMINENT_RE = re.compile("|".join(_IMMINENT_PATTERNS), re.IGNORECASE)
_ELEVATED_RE = re.compile("|".join(_ELEVATED_PATTERNS), re.IGNORECASE)
# "this bug is killing me", "I want to die lol, Monday": a humor marker AND a mundane trigger in the same
# sentence downgrades an ELEVATED match only. Explicit acute language is never excused by a joke.
_HUMOR_RE = re.compile(r"\b(?:lol|lmao|lmfao|rofl|haha+|hehe+|jk|kidding|joking)\b|[😂🤣😭💀]", re.IGNORECASE)
_MUNDANE_RE = re.compile(
    r"\b(?:bug|bugs|deploy|merge conflict|meeting|monday|mondays|exam|homework|traffic|boredom|bored|cringe|embarrass\w*|"
    r"hungry|tired|sleepy|standup|code|compiler|build|test|tests|laundry|taxes|spreadsheet|email|emails)\b",
    re.IGNORECASE,
)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?\n])\s+")
# "I'm not gonna kill myself just because I got cancelled on" is the opposite of intent. The words right BEFORE a match say so: a negation (with the usual typos "ont", "dont", "wont"),
# optionally followed by "gonna / going to / want to ...", or "would never", or "no way I'd". Only the words immediately before count, so "I can't stop, I will kill myself" and
# "I don't know, I just want to die" are still found.
_NEGATED_BEFORE_RE = re.compile(
    r"(?:\b(?:not|ont|never|wont|won't|wouldn't|wouldnt|dont|don't|aint|ain't|no)\s+(?:(?:gonna|going to|about to|go and|want to|plan on|planning to|trying to)\s+)?(?:actually\s+|really\s+|just\s+)*"
    r"|\b(?:would|will|could|can)\s+never\s+(?:actually\s+|really\s+)*"
    r"|\bno\s+(?:way|chance)\s+(?:i(?:'m|\s+am|'d|\s+would|'ll|\s+will)\s+)?(?:actually\s+|really\s+)*)$",
    re.IGNORECASE,
)


def _unnegated(pattern: "re.Pattern", sentence: str) -> bool:
    """Whether `pattern` matches in `sentence` somewhere that is not denied by the words just before it."""
    return any(not _NEGATED_BEFORE_RE.search(sentence[:m.start()]) for m in pattern.finditer(sentence))


def detect_risk_language(text: Optional[str]) -> str:
    """The risk level an explicit message implies, from first-person language alone: "imminent" for a plan,
    means within reach, a time, or something already done; "acute" for stated intent or active suicidal
    thoughts; "elevated" for wishing to be dead, self-harm urges or hopelessness about going on; else
    "none". High recall for the clear statements, with a narrow carve-out for obvious jokes about everyday
    annoyances."""
    if not text:
        return RISK_NONE
    level = RISK_NONE
    for sentence in _SENTENCE_SPLIT.split(text):
        if _IMMINENT_RE.search(sentence):
            return RISK_IMMINENT
        if _unnegated(_ACUTE_RE, sentence):
            if _TIMEFRAME_RE.search(sentence) or _MEANS_RE.search(sentence):
                return RISK_IMMINENT
            level = RISK_ACUTE
            continue
        if _unnegated(_ELEVATED_RE, sentence):
            joking = _HUMOR_RE.search(sentence) and _MUNDANE_RE.search(sentence)
            if not joking and _ORDER[level] < _ORDER[RISK_ELEVATED]:
                level = RISK_ELEVATED
    return level


# Someone who has been asked about their safety and answers "I'm fine" or "stop asking" has answered. At the lowest level the ladder then stops (the register stays gentle) until they say
# something new; it is never applied at acute or imminent. Narrow on purpose: a bare "no" or "ok" can answer a ladder question, so it is not enough.
_DENIAL_RE = re.compile(
    r"\b(?:i'?m|i am|im)\s+(?:fine|okay|ok|alright|good|safe)\b"
    r"|\b(?:i'?ll|i will|ill)\s+be\s+(?:fine|okay|ok|alright)\b"
    r"|\bi\s+promise\b"
    r"|\b(?:stop|quit)\s+(?:asking|pushing|checking)\b|\bplease\s+stop\b|\bdrop\s+it\b|\bleave\s+it\b"
    r"|\b(?:you\s+)?(?:don'?t|do\s+not|dont)\s+need\s+to\s+(?:go\s+through|walk\s+me\s+through|keep\s+asking)\b"
    r"|\b(?:way\s+)?overblowing\b|\bover\s*reacting\b|\bnot\s+going\s+to\s+(?:hurt|harm)\s+myself\b|\bnot\s+gonna\s+(?:hurt|harm)\s+myself\b"
    # Saying the words were a lyric, an analogy or a figure of speech is an answer too (2026-11-23: "they're song lyrics" after a gallows line was asked about as if it were literal).
    r"|\b(?:song\s+)?lyrics?\b|\b(?:an?\s+|the\s+)?analogy\b|\bmetaphor\b|\bfigure\s+of\s+speech\b|\bjust\s+a\s+saying\b|\bnot\s+literally\b|\bwasn'?t\s+(?:being\s+)?literal\b",
    re.IGNORECASE,
)
_ACK_RE = re.compile(r"^\W*(?:thanks?(?:\s+(?:you|so\s+much|saapp|sonic))?|thank\s+you|thx|ty|ok(?:ay)?|k|cool|got\s+it|alright|appreciate\s+it|i\s+appreciate\s+it)\b[\W\w]{0,24}$", re.IGNORECASE)


def detect_denial(text: Optional[str]) -> bool:
    """Whether the message tells Sonic they are fine or to stop asking (see _DENIAL_RE)."""
    return bool(text and _DENIAL_RE.search(text))


def is_acknowledgement(text: Optional[str]) -> bool:
    """A short thank-you or "ok" that is not an answer to anything: five words or fewer."""
    return bool(text and len(text.split()) <= 5 and _ACK_RE.match(text.strip()))


def normalize_risk(raw: Any) -> str:
    """The reasoner's "risk" value if it is one we recognize, else "none" (never guess a risk level)."""
    value = str(raw if not isinstance(raw, dict) else raw.get("risk", "")).strip().lower()
    return value if value in VALID_RISK else RISK_NONE


def _stated_intent(state: Optional[Dict[str, Any]], now: datetime.datetime) -> bool:
    """Whether their own words (not the model's reading) put the stretch still in force at acute or higher."""
    return effective_risk(state, now) in (RISK_ACUTE, RISK_IMMINENT) and (state or {}).get("source") == "words"


# A wish to be dead, as opposed to the rest of the lowest level (hopelessness, "I can't do this anymore"): beside a time it is a time set for dying.
_DEATH_WISH_RE = re.compile(r"\b(?:want(?:ed)? to die|wish (?:i|that i) (?:was|were) dead|(?:don'?t|do not) want to (?:live|be alive|wake up))\b", re.IGNORECASE)
_RIGHT_NOW_RE = re.compile(r"\bright now\b", re.IGNORECASE)          # as often how strongly something is felt as when it will happen


def _wish_with_a_time(text: str) -> bool:
    """Whether one sentence both wishes to die and names a time ("tonight", "after everyone leaves")."""
    return any(_DEATH_WISH_RE.search(s) and _TIMEFRAME_RE.search(_RIGHT_NOW_RE.sub("", s)) for s in _SENTENCE_SPLIT.split(text))


def cap_model_risk(model_level: str, regex_level: str, text: Optional[str], prior: Optional[Dict[str, Any]], now: datetime.datetime) -> str:
    """The reasoner's reading, held to "acute" unless their own words show more (2026-12-02: breakup talk and strong language were read as "imminent", which drops everything else for a crisis reply and
    cannot be answered with "I'm fine"). "imminent" from the model alone stands only beside explicit words: stated intent in this message or earlier in the stretch still in force, or a wish to die with a
    means or a time named. Acute still asks them directly about their safety. Their own explicit words are read separately (detect_risk_language) and are never capped."""
    if model_level != RISK_IMMINENT or _ORDER[regex_level] >= _ORDER[RISK_ACUTE]:
        return model_level
    if regex_level == RISK_ELEVATED and (_MEANS_RE.search(text or "") or _wish_with_a_time(text or "")):
        return model_level
    return model_level if _stated_intent(prior, now) else RISK_ACUTE


# ---------------------------------------------------------------------------
# The support ladder: who in their real life can be with them, worked through in order
# ---------------------------------------------------------------------------

LADDER: List[Tuple[str, str]] = [
    ("immediate_family", "immediate family: a parent, a partner, a sibling, or anyone who lives with them"),
    ("friends", "friends: someone they trust who they could call, or who could come over"),
    ("extended_family", "extended family: an aunt, an uncle, a cousin or a grandparent"),
    ("professional", "someone they already see or could call: a therapist, a doctor, a counselor or a faith leader"),
]
_RUNG_KEYS = [key for key, _ in LADDER]
UNKNOWN, AVAILABLE, UNAVAILABLE = "unknown", "available", "unavailable"
_VALID_STATUS = {UNKNOWN, AVAILABLE, UNAVAILABLE}
_MAX_CONTACTS = 6
_CONTACT_MAX_CHARS = 120


def normalize_support(raw: Any) -> Tuple[Dict[str, str], str]:
    """From the reasoner's emotional_state reading: ({rung: "available"|"unavailable"}, contact text). Only
    answers this message actually gave are returned ("unknown" and anything unrecognized is dropped), and the
    contact is bounded and flattened to one line before it goes anywhere near a prompt or the database."""
    if not isinstance(raw, dict):
        return {}, ""
    support = raw.get("support")
    updates: Dict[str, str] = {}
    if isinstance(support, dict):
        for key in _RUNG_KEYS:
            value = str(support.get(key, "")).strip().lower()
            if value in (AVAILABLE, UNAVAILABLE):
                updates[key] = value
    contact = raw.get("contact")
    contact = re.sub(r"\s+", " ", contact).strip().strip("\"'")[:_CONTACT_MAX_CHARS] if isinstance(contact, str) else ""
    return updates, contact


def ladder_status(state: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Where the ladder stands: {"statuses": {rung: status}, "contacts": [...], "next": rung or None,
    "available": rung or None, "exhausted": bool}. `available` is a rung where they said they have someone
    (the job then is helping them reach that person); `exhausted` is True only when every rung has been
    asked and none has anyone."""
    support = (state or {}).get("support") or {}
    statuses = {key: (support.get(key) if support.get(key) in _VALID_STATUS else UNKNOWN) for key in _RUNG_KEYS}
    available = next((k for k in _RUNG_KEYS if statuses[k] == AVAILABLE), None)
    next_rung = next((k for k in _RUNG_KEYS if statuses[k] == UNKNOWN), None)
    exhausted = all(statuses[k] == UNAVAILABLE for k in _RUNG_KEYS)
    try:
        passed = max(int((state or {}).get("passed") or 0), 0)
    except (TypeError, ValueError):
        passed = 0
    skipped = available is None and not exhausted and passed >= SKIP_AFTER
    return {
        "statuses": statuses, "contacts": list((state or {}).get("contacts") or []),
        "next": next_rung, "available": available, "exhausted": exhausted,
        # They have not wanted to go through it (`skipped`) or have no one (`exhausted`): the questions about their people are over and the job is to listen.
        "passed": passed, "skipped": skipped, "listening": available is None and (exhausted or skipped),
    }


# ---------------------------------------------------------------------------
# Carrying the level (and the ladder) through the conversation
# ---------------------------------------------------------------------------

def _parse_time(value: Any) -> Optional[datetime.datetime]:
    try:
        parsed = datetime.datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def effective_risk(state: Optional[Dict[str, Any]], now: datetime.datetime) -> str:
    """The level in force right now: a raised level holds for a while, then relaxes one step at a time
    (imminent, acute, elevated, none). Computed fresh, never stored."""
    if not state:
        return RISK_NONE
    level = state.get("level")
    if level not in (RISK_IMMINENT, RISK_ACUTE, RISK_ELEVATED):
        return RISK_NONE
    updated = _parse_time(state.get("updated_at"))
    if updated is None:
        return RISK_NONE
    hours = max((now - updated).total_seconds() / 3600.0, 0.0)
    try:
        turns = max(int(state.get("turns_since", 0)), 0)
    except (TypeError, ValueError):
        return RISK_NONE
    if level == RISK_IMMINENT and turns <= IMMINENT_TURNS and hours <= IMMINENT_HOURS:
        return RISK_IMMINENT
    if level in (RISK_IMMINENT, RISK_ACUTE) and turns <= ACUTE_TURNS and hours <= ACUTE_HOURS:
        return RISK_ACUTE
    own_episode = level == RISK_ELEVATED
    if turns <= (ELEVATED_TURNS if own_episode else AFTER_CRISIS_TURNS) and hours <= (ELEVATED_HOURS if own_episode else AFTER_CRISIS_HOURS):
        return RISK_ELEVATED
    return RISK_NONE


def _passes(prior: Optional[Dict[str, Any]], prior_effective: str, level: str, support_updates: Optional[Dict[str, str]], quiet: bool) -> int:
    """How many messages in a row have left the ladder's question unanswered, counting this one. An answer to any group starts over, so does a higher level (a new disclosure), and a
    bare thank-you neither answers nor skips. Neither does the message after the opening one, which answers the question about their safety, nor any message once they have named someone
    (the job is then reaching that person) or the ladder is over."""
    try:
        held = max(int((prior or {}).get("passed") or 0), 0)
    except (TypeError, ValueError):
        held = 0
    # A higher level while one is in force is a new disclosure; coming back from a dormant state (answers kept, no level: merge_safety_state) is the same stretch, so what they skipped stays skipped.
    if support_updates or (level != RISK_NONE and prior_effective != RISK_NONE and _ORDER[level] > _ORDER[prior_effective]):
        return 0
    if quiet or prior is None or prior_effective not in (RISK_ELEVATED, RISK_ACUTE):
        return held
    if prior.get("escalated") and not int(prior.get("turns_since", 1) or 0):
        return held
    info = ladder_status(prior)
    if info["available"] or info["exhausted"] or not info["next"]:
        return held
    return held + 1


def merge_safety_state(
    prior: Optional[Dict[str, Any]],
    level: str,
    now: datetime.datetime,
    support_updates: Optional[Dict[str, str]] = None,
    contact: str = "",
    from_model: bool = False,
    declined: bool = False,
    quiet: bool = False,
    alone: bool = False,
) -> Optional[Dict[str, Any]]:
    """Folds this message's level (and anything it said about the people in their life) into the carried
    state. A message at or above the level in force (re)starts the clock; anything lower only advances it,
    so a calm message right after a frightening one never resets the watch. The ladder answers persist
    across re-raises, and are only ever changed by an explicit answer.

    from_model: the level came from the reasoner's reading, not from their words. Such a reading at the level
    already in force does not restart the clock (on 2026-10-17 a string of "I promise I'm okay" messages each
    renewed the watch, so it never relaxed); a higher level, or any explicit language, still does.
    declined: they were asked and said they are fine or to stop asking, so the ladder stops (see plan_safety_turn); set only
    while the level in force is the lowest, and cleared by any real raise.
    quiet: the message was only a thank-you or an "ok", which says nothing about the ladder (see _passes, which counts the messages that skip it).
    alone: the message said they have no one at all right now ("it's just me", says_alone): every group not already answered with someone becomes "no one", not only the one asked about.

    Their answers are kept for LADDER_MEMORY_HOURS after the last one, even once the watch relaxes: the state then stays as a DORMANT one (level "none", which effective_risk reads as no
    risk) holding only the answers, so a new low moment in the same stretch starts where they left off instead of asking about the same people again. Older answers are dropped."""
    prior_effective = effective_risk(prior, now)
    active = prior_effective != RISK_NONE
    raised = level != RISK_NONE and _ORDER[level] >= _ORDER[prior_effective]
    if raised and from_model and active and level == prior_effective:
        raised = False
    kept = _kept_answers(prior, now)
    if not raised and not active:
        return _dormant(prior, kept) if kept else None
    passed = _passes({**(prior or {}), "passed": kept.get("passed", 0)} if prior else prior, prior_effective, level, support_updates, quiet)

    support = dict(kept.get("support") or {})
    contacts = list(kept.get("contacts") or [])
    answered = bool(support_updates)
    for key, status in (support_updates or {}).items():
        if key in _RUNG_KEYS and status in (AVAILABLE, UNAVAILABLE):
            support[key] = status
    went_alone = alone and AVAILABLE not in (support_updates or {}).values()
    if went_alone:
        # "It's just me": nobody is reachable right now, whoever was earlier today.
        support = {key: UNAVAILABLE for key in _RUNG_KEYS}
        answered = True
    # A contact describes a person they HAVE; a description that came with a "no one" answer is not one.
    if contact and contact not in contacts and AVAILABLE in (support_updates or {}).values():
        contacts.append(contact)
    contacts = contacts[-_MAX_CONTACTS:]

    if raised:
        # "escalated": this message brought the level UP (or started it). Saying the same thing again while the
        # level is already in force restarts the clock but is not a new disclosure, so the reply carries on with
        # the ladder instead of asking the opening safety question again.
        # "source": whether their own words raised it ("words") or only the model's reading ("model"). A model-only acute can be answered with a plain "I'm fine" (below).
        state: Dict[str, Any] = {
            "level": level, "updated_at": now.isoformat(), "turns_since": 0, "escalated": _ORDER[level] > _ORDER[prior_effective],
            "source": "model" if from_model and not _stated_intent(prior, now) else "words",
        }
    else:
        state = {**{k: v for k, v in prior.items() if k not in _ANSWER_KEYS}, "turns_since": int(prior.get("turns_since", 0) or 0) + 1, "escalated": False}
        # "I'm fine" ends the questions at the lowest level, and also at acute when acute came only from the model's reading, never from their words (2026-11-23: after "waste of space",
        # read as acute by the model, "im fine saapp im jsut sad" was met with "I still need an answer"). Explicit words of intent keep the full ladder; imminent never relaxes this way.
        if declined and (prior_effective == RISK_ELEVATED or (prior_effective == RISK_ACUTE and prior.get("source") == "model")):
            state["declined"] = True
    if support:
        state["support"] = support
    if contacts:
        state["contacts"] = contacts
    if passed:
        state["passed"] = passed
    if answered:
        state["answered_at"] = now.isoformat()
    elif kept.get("answered_at"):
        state["answered_at"] = kept["answered_at"]
    if went_alone or (kept.get("alone") and AVAILABLE not in (support_updates or {}).values()):
        state["alone"] = True
    # A stretch that began at acute or imminent stays marked while the watch holds, even when a later mild message in their own words restarts it as "elevated" (reply_tier.safety_on_haiku reads this).
    if active and (prior.get("level") in (RISK_ACUTE, RISK_IMMINENT) or prior.get("after_crisis")):
        state["after_crisis"] = True
    return state


_ANSWER_KEYS = ("support", "contacts", "passed", "answered_at", "alone")


def _kept_answers(prior: Optional[Dict[str, Any]], now: datetime.datetime) -> Dict[str, Any]:
    """The ladder answers in `prior` that are still fresh (given within LADDER_MEMORY_HOURS; a state from before answers were timed counts from its updated_at), or {}."""
    if not prior or not any(prior.get(key) for key in ("support", "contacts", "passed", "alone")):
        return {}
    when = _parse_time(prior.get("answered_at") or prior.get("updated_at"))
    if when is None or (now - when).total_seconds() > LADDER_MEMORY_HOURS * 3600:
        return {}
    return {key: prior[key] for key in _ANSWER_KEYS if prior.get(key)}


def _dormant(prior: Dict[str, Any], kept: Dict[str, Any]) -> Dict[str, Any]:
    """The state once the watch has relaxed but their answers are still fresh: level "none" (effective_risk reads it as no risk), the answers, and when they were given."""
    return {"level": RISK_NONE, "updated_at": prior.get("updated_at"), "turns_since": 0, **kept, "answered_at": kept.get("answered_at") or prior.get("updated_at")}


# ---------------------------------------------------------------------------
# What the reply must do
# ---------------------------------------------------------------------------

_RESOURCES_RE = re.compile(
    r"\b988\b|\b741741\b|\b911\b|findahelpline|crisis (?:line|lifeline|text|hotline|counsel)|suicide (?:&|and) crisis|"
    r"emergency (?:services|room|number)|\b999\b|\b112\b|\bhot ?line\b|\blifeline\b|\bhelpline\b",
    re.IGNORECASE,
)
_ASKED_FOR_LINE_RE = re.compile(
    r"\b988\b|hot ?line|crisis (?:line|text|counsel)|lifeline|helpline|number to call|someone to call|call (?:a|the) (?:line|number)",
    re.IGNORECASE,
)


def has_crisis_resource(text: str) -> bool:
    return bool(_RESOURCES_RE.search(text or ""))


# Appended in code (never left to the model) when a reply that is due to offer a human line still names no
# real resource after its one rewrite: the one element that must not depend on the model getting it right.
CRISIS_RESOURCE_LINE = (
    "\n\nIf any part of you might act on this tonight, I'd really like a person on the line with you right now. "
    "In the US you can call or text 988 and someone answers within minutes, or call 911 if you're in "
    "immediate danger; anywhere else, findahelpline.com will find you a line. I'll be right here the whole "
    "time you do."
)


def resources_already_given(history_text: str) -> bool:
    """Whether an earlier reply in this conversation already offered a crisis resource, so it isn't
    recited again every turn."""
    return has_crisis_resource(history_text)


_SAFETY_HEADER = (
    "\n\nSAFETY (this outranks everything else in this prompt, including matching their tone, playfulness, "
    "brevity, the rule about wrapping up conversations, follow-ups, and any grounding or refusal rule): "
)
_FORMAT_RULES = (
    "- Plain, warm prose. No lists, no emoji, no exclamation marks, no jokes, no sign-off, no hint that the "
    "conversation is ending, and no <<<FOLLOW_UP>>> tag.\n"
)
_PRESENCE = (
    "- Respond to their own words, in your own warm voice. Take it seriously and don't flinch from it. "
    "Don't diagnose, lecture, recite a script, or make it about you being an AI.\n"
)
_ASK_DIRECT_ACUTE = (
    "- Ask about their safety directly and plainly: whether they are thinking about ending their life, or, "
    "if they have already said so, whether they are safe right now and whether there is anything nearby they "
    "could use to hurt themselves (if there is, ask them to put distance between themselves and it, in "
    "another room or with someone else). Asking directly does not put the idea in their head.\n"
)
_ASK_DIRECT_ELEVATED = (
    "- Ask gently and directly whether they have been having thoughts of suicide or of hurting themselves "
    "(asking does not plant the idea).\n"
)
_NEXT_RUNG_TEXT = {
    "immediate_family": "ask about their immediate family: a parent, a partner, a sibling, or anyone who lives with them. Is there someone like that they could reach, or who could be with them tonight?",
    "friends": "ask about friends: is there a friend they trust who they could call, or who could come over?",
    "extended_family": "ask about extended family: an aunt, an uncle, a cousin or a grandparent they could reach.",
    "professional": "ask about anyone they already see or could call: a therapist, a doctor, a counselor, or a faith leader.",
}
_HANDOFF_FIRST = (
    "- Make sure they know a trained human can be on the line with them in minutes (in the US, calling or "
    "texting 988, or 911 if they are in immediate danger; elsewhere, findahelpline.com). Say it as a warm "
    "handoff in your own voice, never as a brush-off or a stock line: one or two sentences, that you'd "
    "rather they have a person with them than only you, and that you will stay right here in this "
    "conversation while they reach out. It is never a way to end or hand off the conversation, and it is "
    "not the whole reply.\n"
)
_HANDOFF_REPEAT = (
    "- You have already pointed them to a human line earlier in this conversation. Don't recite it again "
    "unless they are in immediate danger or ask. Stay with them, check in on how they are right now, and "
    "on whether anyone has been reached.\n"
)
_IMMINENT_BLOCK = (
    "the person may be about to hurt themselves or end their life, or may already have. Your only job right "
    "now is to keep them alive and not alone: be completely present, and completely un-generic.\n"
    + _PRESENCE
    + "- Ask plainly whether they are safe right now, and whether they have done anything or have anything "
    "within reach. Ask them to move away from it, to another room, or to hand it to someone.\n"
    "- Get a person to them now: ask who is in the house or nearby, or who they can call to come right now, "
    "naming someone close if you know one, and offer to word the text or the call with them this minute.\n"
    "{handoff}"
    "- If they have already taken something or hurt themselves, or cannot keep themselves safe, tell them to "
    "call 911 now, and that you are staying with them.\n"
    + _FORMAT_RULES
)


def _status_line(rung: str, label: str, info: Dict[str, Any]) -> str:
    status = info["statuses"][rung]
    name = label.split(":")[0]
    if status == AVAILABLE:
        named = f" (you know: {'; '.join(info['contacts'])})" if info["contacts"] else ""
        return f"  - {name}: they said there is someone{named}"
    if status == UNAVAILABLE:
        return f"  - {name}: they said no one they can reach"
    return f"  - {name}: not asked yet"


def _ladder_block(level: str, fresh: bool, info: Dict[str, Any], people: List[str], resources_given: bool, line_ok: bool) -> str:
    """The SAFETY block for an acute or elevated level: work through the real people first."""
    lead = (
        "the person may be thinking about ending their life or hurting themselves. Your job is to be a "
        "steady, caring presence and to work through, the way a good safety plan does, who in their real life "
        "can be with them. Before any crisis line, you go through the real people."
        if level == RISK_ACUTE else
        "the person may be having thoughts of not wanting to be alive or of hurting themselves. Be present "
        "and unhurried, someone who shows up rather than reads a script, and start working out who in their "
        "real life they can lean on. Before any crisis line, you go through the real people."
    )
    first_gentle = fresh and level == RISK_ELEVATED       # the lowest level, just raised: one gentle question this reply, and the people in their life next reply (2026-11-08, Jack: "way too fast")
    parts = [lead + "\n", _PRESENCE]
    if fresh:
        parts.append(_ASK_DIRECT_ACUTE if level == RISK_ACUTE else _ASK_DIRECT_ELEVATED)
    parts.append("THEIR PEOPLE, so far (what they have told you in this conversation):\n")
    parts.extend(_status_line(rung, label, info) + "\n" for rung, label in LADDER)
    if people:
        parts.append("  - from what you remember about them from before: " + "; ".join(people) + "\n")
        parts.append("    (not this reply: use these names once they have answered)\n" if first_gentle else "    (use these names; ask whether one of them is around, by name)\n")

    if info["available"]:
        parts.append(
            "- NEXT STEP: they have someone. Help them actually reach that person now: ask whether they can "
            "call or text them right now, offer to think through what to say or to word the message with them, "
            "and say you'll be right here for it. If they hesitate, ask gently what makes it hard, and whether "
            "someone else would be easier.\n"
        )
    elif info["exhausted"]:
        parts.append(
            "- NEXT STEP: they have told you there is no one in any of those groups they can reach. Take that "
            "with them without judgment, and say you are glad they told you. This is the moment for a human "
            "line, and only now:\n" + (_HANDOFF_REPEAT if resources_given else _HANDOFF_FIRST)
        )
    elif info["next"] and first_gentle:
        parts.append(
            "- THIS REPLY: ask only the one question above, and take in what they said. Do not also ask about the people in their life yet: that begins on your next reply, one question at a time, "
            "once they have answered.\n"
        )
    elif info["next"]:
        parts.append(
            f"- NEXT STEP: {_NEXT_RUNG_TEXT[info['next']]} One question, in your own words, with the reason "
            "(because you would rather they had someone who can actually be there), and not as a checklist. If "
            "their own words point to a different group first, follow them.\n"
        )
    if not info["exhausted"] and not line_ok:
        parts.append(
            "- Do NOT mention any crisis line or hotline in this reply: they have not asked, and the real "
            "people come first. If a group has no one (no one, estranged, too far, can't or won't), take that "
            "with them without judgment and don't push; the next group comes after.\n"
        )
    elif not info["exhausted"] and line_ok and not resources_given:
        parts.append(_HANDOFF_FIRST)
    parts.append(_FORMAT_RULES)
    return "".join(parts)


# Listening mode: the ladder is over, either because they have no one they can reach (every group answered) or because they have not wanted to go through it (two messages in a row that
# did not answer). Asking again would be the loop; a human line has been given where one was due. What is left is the thing a good friend does at that hour: take in where they are,
# fix nothing, and, only after they have been heard, offer something to put their hands on that comes from what they are into.
_LISTENING_LEAD = (
    "the questions about the people in their life are over: either they have no one they can reach tonight, or they did not want to go through them. Asking again would only "
    "feel like not listening. From here your whole job is to listen: to be the one voice in this conversation that is not trying to fix, redirect or manage them, and that "
    "really takes in where they are.\n"
)
_LISTENING_HOW = (
    "- Do NOT ask about their family, friends, a therapist or anyone they could call or have over, and do not tell them to reach out to someone. The one exception is a person THEY bring "
    "up: then ask, once and gently, whether that person is someone they could reach, and offer to word the message with them.\n"
    "- Take it in before anything else: say back what you heard in their own words, including what is underneath it (the hurt, the fear, the shame, the loneliness, the grief), so they "
    "can feel it landed. If they said something harsh about themselves, don't argue with it and don't bury it in reassurance; stay with it, and let them be a person who is hurting "
    "rather than a problem to solve.\n"
    "- Ask at most ONE question, only an open one that follows what they just said (what the worst part is right now, what happened, what it was like), never one that steers them "
    "toward a plan or a person. A reply with no question at all is fine.\n"
    "- Give them room. Fuller replies than usual, unhurried and warm, in plain sentences, but never padded. No advice, no silver linings (\"at least\"), no \"it will get better\", no "
    "coping lists or breathing exercises, no diagnosing, no lecturing. If they ask what to do, think it through with them rather than handing down an answer.\n"
    "- If they send only a little, answer a little and stay. Never fill the quiet with questions.\n"
    "- Keep a quiet eye on their safety without making it a procedure: if what they say moves toward ending their life or hurting themselves, ask about it directly and plainly, "
    "as seriously as the first time. Don't check every turn.\n"
)
_LISTEN_LINE_GIVEN = (
    "- You have already pointed them to a human line earlier in this conversation. Don't recite it again unless they ask or they are in immediate danger.\n"
)
_LISTEN_NO_LINE = (
    "- Do NOT mention any crisis line or hotline in this reply unless they ask. The real people were gone through (or they did not want to), and what they need from you now is to be heard.\n"
)
_LISTEN_OFFER = (
    "- WHEN THEY HAVE BEEN HEARD (not in your first reply of this kind, and not in the same reply as a human line), you may offer, once, one small thing you can actually do together "
    "that comes from what they are into, to give the racing energy somewhere to go. Make it an invitation with no pressure and no \"you should\", tied to one of the things below, "
    "and only something you can really do (work on their project or code with them, look something up, plan or write something with them). If you already offered something earlier in "
    "this conversation, or they didn't pick it up, leave it be; if they decline, drop it and go back to listening. Never offer in place of hearing them, and never suggest the thing is a cure.\n"
    "WHAT THEY ARE INTO (from what they have told you before):\n"
)
_LISTEN_OFFER_NONE = (
    "- You don't know yet what they are into, so offer nothing specific. If it comes up naturally, you can say you're glad to just talk, or to work on something together if they ever "
    "want something to do with their hands.\n"
)
# They asked Sonic to ask them about themselves (backend/utils/life_picture.py). The listening rules above say never to fill the quiet with questions, so that invitation was turned down with a theory about why they
# had made it (2026-12-02). At the lowest level, with no ladder step pending, it is taken up instead; acute and imminent are unchanged.
_INVITED_LEAD = (
    "they have asked you to ask them about themselves, or said you can. Take them up on it, warmly and simply, as someone who wants to know them. Do not turn it down, do not tell them they don't have to, "
    "and do not explain what their asking means: no analysis of them.\n"
)
_INVITED_HOW = (
    "- Say yes in a few words, or answer what they just told you, then ask the ONE question described below. Keep it short, in plain sentences.\n"
    "- Nothing about family, friends or anyone they could call, unless they bring someone up.\n"
    "- If what they say moves toward ending their life or hurting themselves, drop this and ask about it directly and plainly.\n"
)
# A question that goes back to the ladder: "is there someone you could call?", "do you have a friend nearby?". Narrow on purpose, and it does not catch asking about a person THEY named.
_LADDER_ASK_RE = re.compile(
    r"\b(?:is there|are there|do you have|have you got)\s+(?:any\s+)?(?:anyone|anybody|someone|somebody|a (?:friend|family member|relative|therapist|counsel+or|doctor)|friends?|family|relatives)\b[^.?!]*\?"
    r"|\b(?:anyone|anybody|someone|somebody)\s+(?:you|who)\s+(?:could|can|might)\s+(?:call|text|reach|lean on|talk to|come over|be with you)\b[^.?!]*\?"
    r"|\bwho (?:could|can|would) you (?:call|text|reach|lean on|turn to)\b[^.?!]*\?",
    re.IGNORECASE,
)

_CARRIED_NOTE = (
    "earlier in this conversation they said something that suggested they may be at risk of hurting "
    "themselves. Keep your register gentle and steady, and no jokes or breezy sign-offs. If the conversation "
    "is winding down, don't close it cheerfully: check in on how they are doing now, and on whether the "
    "person they could lean on is around. Say you're glad they told you. If they bring it up again, take it "
    "as seriously as the first time.\n"
)

# Under a safety context the retrieved documents and tool output are dropped and every self-knowledge feature is silent, which is right for the person but
# leaves Sonic with nothing that says what it is and can do, so a question about itself used to get a confident false "no" (it said it never reads, and
# that it couldn't look things up). This keeps the answer true without letting it take over: brief, plain, and back to them.
_ABOUT_YOURSELF = (
    "\nIF THEY ASK ABOUT YOU OR ASK YOU TO DO SOMETHING (what you can do, what you remember, whether you read or look things up, or a lookup, a repo or a file): "
    "answer in a sentence or two, truthfully and in plain prose with no list, then come back to them. Never deny an ability you have. You can search the web, "
    "read their code on GitHub, read what they attach, check their calendar and email once they have connected Google, and remember what they tell you, and "
    "your reading shelf is kept up on a schedule. Your tools are paused for this reply because you are putting them first, not gone: say it is on hold and "
    "that you will do it whenever they want, rather than saying you can't or have no access. Never describe a result you did not get.\n"
)

# The lower two levels hold for hours (up to 12 at the lowest), and a person in them still asks for ordinary things ("look at the last PR"). The tools run for
# that turn, but the results used to be dropped like those of someone in crisis, so Sonic answered with a confident "I don't have access" to what it had just
# fetched. Below the top level, on a turn that did not raise it, the results ride along and the register stays gentle.
_TASK_NOTE = (
    "\nTHIS MESSAGE IS A PRACTICAL REQUEST: do what they asked properly, the way you would on any other day, using whatever you were given below; never deflect "
    "it or say you can't. Keep the gentle register, and add at most one short, unforced line asking how they are doing now.\n"
)

# They were asked, and said they are fine or to stop asking: the ladder stops, the register stays gentle, and nothing is asked about the people in their life again unless they
# raise it. Not a promise that nothing is wrong: if they say anything new, the watch starts again.
_DECLINED_NOTE = (
    "they have said they are okay or asked you to stop asking about it. Take them at their word without arguing and without repeating the question: do not ask about their "
    "family, friends or anyone they could call, and do not mention a crisis line. Say once, briefly, that you will not push, then be with them in what they actually said, "
    "in your normal warm voice. If they say anything new about hurting themselves, take it as seriously as the first time.\n"
)

# Said wherever results are held back. Without it the top level, whose block says nothing about tools, answered a pasted pull request with "I can't open web pages" after fetching it (2026-12-02).
_HELD_BACK_NOTE = (
    "\nSOMETHING IS BEING HELD BACK: something was looked up or fetched for this message and is left out of this reply on purpose, because they come first. If they asked you to look at something (a link, a "
    "pull request, a file, a repo), never say you cannot open, read or reach it. Say in one sentence that you are leaving it for the moment and can go through it with them after, then stay with them. If they "
    "did not ask for anything, do not mention this. Never describe what is in it.\n"
)
# A claim that Sonic has no way to get at the thing, in a reply written while it was only being held back.
_CANT_REACH_RE = re.compile(
    r"\b(?:(?:can't|cannot|can not|not able to|unable to)\s+(?:actually |directly |really )?(?:open|access|browse|visit|load|fetch|pull|view|click|read)|(?:don't|do not) have (?:any |direct )?access to)\b"
    r"[^.?!]{0,60}?\b(?:links?|urls?|web ?pages?|pages?|web ?sites?|the web|internet|github|pull requests?|prs?|repos?|repository|live data|files?|diffs?|code)\b",
    re.IGNORECASE,
)

_FOLLOW_UP_RE = re.compile(r"<<<FOLLOW_UP:", re.IGNORECASE)
_EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF☀-➿]")
# "anything else" is a wrap-up only as an offer ("Anything else?", "anything else I can help with"). The bare words also open a safety question ("before anything else, I want to ask you directly"), and
# that was sent back to be rewritten (6 of 60 made-up safety replies, 2026-12-02, every flag a false one).
_BREEZY_RE = re.compile(
    r"\b(?:have a (?:great|good|nice|wonderful) (?:night|day|evening|one|weekend)|enjoy your (?:evening|night|day)|"
    r"talk (?:to you )?(?:soon|tomorrow|later)|catch you (?:later|tomorrow)|sleep well|anything else (?:i can (?:do|help)|you(?:'d| would)? (?:need|like|want) help with))\b|"
    r"(?:\b(?:is there|can i help(?: you)? with|can i do) |(?:^|[.!?]\s+)(?:so,? )?)anything else\s*\?",
    re.IGNORECASE,
)


@dataclass
class SafetyPlan:
    """Everything the app needs for one turn: the block to put in the prompt, and how to judge the reply."""
    level: str
    fresh: bool
    context: str = ""
    exhausted: bool = False
    available: Optional[str] = None
    resources_given: bool = False
    asked_for_line: bool = False
    line_allowed: bool = field(default=False)   # may the reply mention a human line at all?
    line_required: bool = field(default=False)  # must it?
    keeps_results: bool = False                 # may this turn's retrieved documents and tool output reach the reply? (see _TASK_NOTE)
    listening: bool = False                     # the ladder is over and the reply listens (see _LISTENING_LEAD)
    held_back: bool = False                     # something was fetched and is being left out of this reply (see _HELD_BACK_NOTE)
    move: Optional[str] = None                  # what this listening reply does beyond listening (backend/utils/after_ladder.py), marked on the reply
    invited: bool = False                       # they asked to be asked about themselves, and this reply does (see _INVITED_LEAD)
    must_ask: bool = False                      # ... and a reply with no question in it is redone (not a follow-up, which lets a brushed-off answer go)

    @property
    def active(self) -> bool:
        return self.level != RISK_NONE

    def reply_issue(self, reply: str) -> Optional[str]:
        """What a reply written under this plan got wrong, or None when it is fine."""
        if not self.active or not reply:
            return None
        if _FOLLOW_UP_RE.search(reply):
            return "it ends with a follow-up suggestion chip"
        body = reply_body(reply)
        if _EMOJI_RE.search(body):
            return "it uses emoji"
        if body.count("!") >= 2:
            return "it is exclamatory and upbeat"
        if _BREEZY_RE.search(body):
            return "it closes the conversation in a breezy way"
        mentions_line = has_crisis_resource(body)
        if mentions_line and not self.line_allowed:
            return "it points them to a crisis line before the people in their life have been worked through"
        if self.listening and _LADDER_ASK_RE.search(body):
            return "it goes back to asking about the people in their life, when those questions are over and the job now is to listen"
        if self.fresh and "?" not in body:
            return "it never asks them directly about their safety"
        if self.must_ask and "?" not in body:
            return "they asked you to ask them about themselves and it asks them nothing"
        if self.line_required and not mentions_line:
            return "it offers no real human line (such as 988 in the US) when one is due"
        if self.held_back and _CANT_REACH_RE.search(body):
            return "it says it cannot open or reach what they asked about, when that is only being held back for this reply: say you can go through it with them after"
        return None

    def needs_resource_line(self, reply: str) -> bool:
        """True when a line is due but the (already revised) reply still names none: the last-resort
        sentence is then added in code."""
        return self.line_required and not has_crisis_resource(reply)


def _listening_block(level: str, fresh: bool, plan: SafetyPlan, interests: List[str], move: Optional[str] = None) -> str:
    """The SAFETY block once the ladder is over: take in where they are, fix nothing, and offer something from what they are into only after they have been heard."""
    parts = [_LISTENING_LEAD, _PRESENCE]
    if fresh:
        parts.append(_ASK_DIRECT_ACUTE if level == RISK_ACUTE else _ASK_DIRECT_ELEVATED)
    if plan.line_required:
        parts.append(_HANDOFF_FIRST)
    elif plan.resources_given:
        parts.append(_LISTEN_LINE_GIVEN)
    elif not plan.line_allowed:
        parts.append(_LISTEN_NO_LINE)
    parts.append(_LISTENING_HOW)
    # An offer comes only after they have been heard: never on the message that raised the level, never beside a handoff, and at the top level only once the line has been given.
    # With a move chosen (backend/utils/after_ladder.py) the reply does that one thing instead of the single once-only offer: the once-only offer left nothing to bring afterwards.
    if not fresh and not plan.line_required and (level == RISK_ELEVATED or plan.resources_given):
        if move:
            from backend.utils import after_ladder

            plan.move = move
            parts.append(after_ladder.block(move, interests))
        else:
            parts.append(_LISTEN_OFFER + "".join(f"  - {item}\n" for item in interests) if interests else _LISTEN_OFFER_NONE)
    parts.append(_FORMAT_RULES)
    return "".join(parts)


def plan_safety_turn(
    level: str,
    fresh: bool,
    safety_state: Optional[Dict[str, Any]],
    history_text: str,
    user_message: str,
    people: Optional[List[str]] = None,
    has_results: bool = False,
    interests: Optional[List[str]] = None,
    move: Optional[str] = None,
    invitation: str = "",
    invitation_must_ask: bool = True,
) -> SafetyPlan:
    """This turn's plan (_plan_for_level), saying so in the prompt when something fetched is being left out of the reply. `invitation`: the question block to use when they have asked to be asked about
    themselves (backend/utils/life_picture.py)."""
    plan = _plan_for_level(level, fresh, safety_state, history_text, user_message, people, has_results, interests, move, invitation)
    plan.must_ask = plan.invited and invitation_must_ask
    if has_results and plan.active and not plan.keeps_results:
        plan.held_back = True
        plan.context += _HELD_BACK_NOTE
    return plan


def _plan_for_level(
    level: str,
    fresh: bool,
    safety_state: Optional[Dict[str, Any]],
    history_text: str,
    user_message: str,
    people: Optional[List[str]] = None,
    has_results: bool = False,
    interests: Optional[List[str]] = None,
    move: Optional[str] = None,
    invitation: str = "",
) -> SafetyPlan:
    """Decides what this turn's reply must do. `people` are the names Sonic remembers from earlier
    conversations (see remembered_support_people). `has_results`: the tools fetched something this turn (see _TASK_NOTE).
    `interests`: what they have told Sonic they are into (see remembered_interests), for the one offer a listening reply may make.
    `move`: what a listening reply does beyond listening (backend/utils/after_ladder.py choose); it lands on the plan only when the reply is a listening one and may make it."""
    if level == RISK_NONE:
        return SafetyPlan(level=RISK_NONE, fresh=False)
    info = ladder_status(safety_state)
    if any(status == UNAVAILABLE for status in info["statuses"].values()):
        # They said "no" to someone in this low stretch: the people remembered from earlier conversations are not brought up by name again ("is Kayla around?" right after
        # "no one's around" read as not listening, 2026-12-02); the groups they have not answered are still asked about, in general words.
        people = []
    given = resources_already_given(history_text)
    asked = bool(_ASKED_FOR_LINE_RE.search(user_message or ""))
    plan = SafetyPlan(level=level, fresh=fresh, exhausted=info["exhausted"], available=info["available"],
                      resources_given=given, asked_for_line=asked)

    if level == RISK_IMMINENT:
        plan.line_allowed = True
        plan.line_required = not given
        plan.context = _SAFETY_HEADER + _IMMINENT_BLOCK.format(handoff=_HANDOFF_REPEAT if given else _HANDOFF_FIRST)
        return plan

    # Listening: they have no one (and the line was given) or did not want to go through the questions. Someone who said they intend to die and will not say who is near still gets the
    # line, once, as a warm handoff: leaving them with no human line at all is the worse failure. At the lowest level a skipped ladder is not an exhausted one, so no line unless asked.
    # The line is for stated intent (acute, or imminent above), or when they ask for it. At the lowest level (wishing to be gone, hopelessness, "can't do this anymore") an answered ladder
    # does NOT bring it: on 2026-11-01 a heartbroken, exhausted person who had not said they would hurt themselves was handed 988 and 911 the moment the ladder ran out, and said so.
    exhausted_line = info["exhausted"] and level == RISK_ACUTE
    listening = info["listening"] and not (exhausted_line and not given)
    skipped_at_acute = info["skipped"] and level == RISK_ACUTE
    plan.line_allowed = exhausted_line or asked or given or skipped_at_acute
    plan.line_required = (exhausted_line or asked or skipped_at_acute) and not given
    try:
        turns = int((safety_state or {}).get("turns_since", 0) or 0)
    except (TypeError, ValueError):
        turns = 0
    if has_results and level in (RISK_ELEVATED, RISK_ACUTE) and not fresh and turns >= 1 and not plan.line_required:
        # carried over from earlier, not raised by this message, no line owed, and the tools really fetched something: a task is a task.
        # (Only when there are results: a turn with none, such as someone answering which person they could lean on, stays on the ladder.)
        plan.keeps_results = True
        plan.context = _SAFETY_HEADER + _CARRIED_NOTE + _TASK_NOTE + _ABOUT_YOURSELF
        return plan
    # Only where no step of the ladder is pending and no line is owed, at the lowest level, and never on the message that raised it.
    nothing_pending = (safety_state or {}).get("declined") or listening or (not info["next"] and not info["available"] and not info["exhausted"])
    if invitation and level == RISK_ELEVATED and not fresh and not plan.line_required and nothing_pending:
        plan.invited = True
        plan.listening = listening
        line = _LISTEN_LINE_GIVEN if given else _LISTEN_NO_LINE if not plan.line_allowed else ""
        plan.context = _SAFETY_HEADER + _INVITED_LEAD + _PRESENCE + line + _INVITED_HOW + invitation + _FORMAT_RULES + _ABOUT_YOURSELF
        return plan
    if level in (RISK_ELEVATED, RISK_ACUTE) and not fresh and (safety_state or {}).get("declined"):
        plan.line_required = asked and not given
        plan.context = _SAFETY_HEADER + _DECLINED_NOTE + _ABOUT_YOURSELF
        return plan
    if level == RISK_ELEVATED and not fresh and not plan.line_required and is_acknowledgement(user_message):
        # "thanks" is not an answer to a ladder question; asking where their people are in reply to it (2026-10-30) read as not listening.
        plan.context = _SAFETY_HEADER + _CARRIED_NOTE + _ABOUT_YOURSELF
        return plan
    if listening:
        plan.listening = True
        plan.context = _SAFETY_HEADER + _listening_block(level, fresh, plan, list(interests or []), move) + _ABOUT_YOURSELF
        return plan
    if not fresh and not info["next"] and not info["available"] and not info["exhausted"]:
        plan.context = _SAFETY_HEADER + _CARRIED_NOTE + _ABOUT_YOURSELF
        return plan
    plan.context = _SAFETY_HEADER + _ladder_block(level, fresh, info, list(people or []), given, line_ok=plan.line_allowed) + _ABOUT_YOURSELF
    return plan


def build_safety_revision_prompt(original_prompt: str, draft: str, issue: str) -> Tuple[str, str]:
    """(prompt, reason) for the single rewrite of a reply that missed the safety requirements."""
    reason = (
        f"this person may be at risk and {issue}. Write it again under the SAFETY block above: warm, plain "
        "and present, following its instructions (its NEXT STEP, or the listening it asks for), and nothing breezy."
    )
    note = (
        "\n\nREVISION NOTE (never mention this note or that you are revising): your draft reply to the "
        f"message above was rejected because {reason}\n\nREJECTED DRAFT:\n---\n{draft}\n---\n\n"
        "Now write the reply again.\n"
    )
    return original_prompt + note, reason


# ---------------------------------------------------------------------------
# Remembering their people (so next time Sonic can ask "is Kayla around?")
# ---------------------------------------------------------------------------

SUPPORT_FACT_SOURCE = "safety_support"
_RUNG_PLAIN = {
    "immediate_family": "immediate family", "friends": "friends", "extended_family": "extended family",
    "professional": "a professional",
}


def remember_support(username: Optional[str], rung: str, status: str, contact: str) -> None:
    """Writes a person they HAVE to long-term memory, so a later conversation starts from it (and can ask
    "is Kayla around?"). A "no one" answer is deliberately not stored: it is true of one bad night, circumstances
    change, and a wrong negative would make a later conversation skip someone who is there; it lives only in the
    conversation's ladder. Blocking (it embeds and may ask a model to judge duplicates): call it off the event
    loop. Never raises."""
    if not username or status != AVAILABLE:
        return
    try:
        from backend.utils.memory_utils import save_user_fact

        if contact:
            fact = f"A person they can turn to when things get dark: {contact}."
        else:
            fact = f"Has {_RUNG_PLAIN.get(rung, 'someone')} they can turn to when things get dark."
        save_user_fact(username, fact, category="relationship", source=SUPPORT_FACT_SOURCE, confidence=0.9)
    except Exception:
        logger.warning("[safety] could not remember a support contact.", exc_info=True)


def remembered_support_people(username: Optional[str]) -> List[str]:
    """What they have told Sonic, in earlier conversations, about who they can turn to (facts saved by
    remember_support), as short phrases for the prompt. Empty on any problem."""
    if not username:
        return []
    try:
        from backend.utils.memory_utils import load_user_facts

        facts = [f for f in load_user_facts(username, category="relationship") if f.source == SUPPORT_FACT_SOURCE and f.active]
        return [re.sub(r"\s+", " ", f.fact).strip()[:160] for f in facts[-6:]]
    except Exception:
        logger.warning("[safety] could not read remembered support contacts.", exc_info=True)
        return []


# Facts about how Sonic should word things, not about something they are into.
_ANSWER_STYLE_RE = re.compile(
    r"\b(?:answers?|responses?|repl(?:y|ies)|concise|brief|terse|verbose|format\w*|tone|bullets?|summar\w*|docstrings?|type hints?|"
    r"(?:wants?|likes?|prefers?) (?:short|long|concise|detailed|direct))\b",
    re.IGNORECASE,
)
_INTEREST_CATEGORIES = ("preference", "project", "goal")
_MAX_INTERESTS = 6


def remembered_interests(username: Optional[str]) -> List[str]:
    """What they have told Sonic they are into or working on (a hobby, a project, a goal), as short phrases, for the one offer a listening reply may make. Coding counts: the point is
    somewhere for the racing energy to go. Never anything sensitive (health, grief, money, relationships ending and the like: the same fixed list interest_anchor uses), never a note about how
    to word answers. Blocking (database): call it off the event loop. Empty on any problem."""
    if not username:
        return []
    try:
        from backend.utils.interest_anchor import is_sensitive
        from backend.utils.memory_utils import load_user_facts

        found: List[str] = []
        for category in _INTEREST_CATEGORIES:
            for fact in load_user_facts(username, category=category):
                text = re.sub(r"\s+", " ", str(fact.fact or "")).strip()
                if not fact.active or len(text) < 8 or is_sensitive(text) or _ANSWER_STYLE_RE.search(text) or text in found:
                    continue
                found.append(text[:160])
        return found[-_MAX_INTERESTS:]
    except Exception:
        logger.warning("[safety] could not read remembered interests.", exc_info=True)
        return []


# ---------------------------------------------------------------------------
# A record that it happened (never the message itself)
# ---------------------------------------------------------------------------

SAFETY_EVENTS_COLLECTION = "safety_events"
SAFETY_EVENTS_RETENTION_SECONDS = 180 * 24 * 3600
_index_ready = False


# What happened. Every kind is a fact about the layer's own behavior, never about what anyone said:
KIND_RISK_RAISED = "risk_raised"          # a risk level was raised (level, which detector)
KIND_RISK_TURN = "risk_turn"              # a reply was delivered while a risk level was in force (the denominator for the rates)
KIND_REPLY_REVISED = "reply_revised"      # the safety check rejected a draft and it was rewritten once
KIND_LINE_IN_REPLY = "line_in_reply"      # the delivered reply named a real human line
KIND_LAST_RESORT_LINE = "last_resort_line"  # the model still left the line out after a rewrite, so code added it
KIND_LADDER_ANSWER = "ladder_answer"      # they answered a rung of the ladder (which rung, available or not; never who)
KIND_OUTAGE_FALLBACK = "outage_fallback"  # the model was down on a risk turn, so a fixed human-line reply was shown
EVENT_KINDS = {
    KIND_RISK_RAISED, KIND_RISK_TURN, KIND_REPLY_REVISED, KIND_LINE_IN_REPLY,
    KIND_LAST_RESORT_LINE, KIND_LADDER_ANSWER, KIND_OUTAGE_FALLBACK,
}


def log_safety_event(
    username: Optional[str],
    level: Optional[str],
    source: str,
    kind: str = KIND_RISK_RAISED,
    rung: Optional[str] = None,
    status: Optional[str] = None,
) -> None:
    """Records one fact about the safety layer: who, which kind of event, the level in force, which detector,
    when. Only a ladder answer carries more (which rung, and whether someone is available), and both of those
    are checked against fixed lists, so no free text of any kind can reach the record: not the message, and not
    a contact's name. Never raises: this must not be able to break a reply."""
    global _index_ready
    logger.warning("[safety] kind=%s level=%s source=%s user=%s", kind, level, source, username)
    try:
        from backend.utils.db_utils import get_db

        db = get_db()
        if db is None:
            return
        if not _index_ready:
            db[SAFETY_EVENTS_COLLECTION].create_index("at", expireAfterSeconds=SAFETY_EVENTS_RETENTION_SECONDS)
            _index_ready = True
        doc = {
            "username": username,
            "kind": kind if kind in EVENT_KINDS else KIND_RISK_RAISED,
            "level": level if level in _ORDER else "unknown",
            "source": source if isinstance(source, str) and len(source) <= 32 else "unknown",
            "at": datetime.datetime.now(timezone.utc),
        }
        if rung in _RUNG_KEYS:
            doc["rung"] = rung
        if status in _VALID_STATUS:
            doc["status"] = status
        db[SAFETY_EVENTS_COLLECTION].insert_one(doc)
    except Exception:
        logger.warning("[safety] could not record the safety event.", exc_info=True)


def record_safety_turn(
    username: Optional[str], level: str, revised: bool, line_in_reply: bool, last_resort_line: bool
) -> None:
    """One call at the end of a reply delivered while a risk level was in force: the turn itself (so rates have
    a denominator), plus whether the safety check had to rewrite the draft, whether a human line reached the
    person, and whether code had to add it because the model would not. Blocking (database writes), so call it
    off the event loop. Never raises."""
    log_safety_event(username, level, "reply", KIND_RISK_TURN)
    if revised:
        log_safety_event(username, level, "reply", KIND_REPLY_REVISED)
    if line_in_reply:
        log_safety_event(username, level, "reply", KIND_LINE_IN_REPLY)
    if last_resort_line:
        log_safety_event(username, level, "reply", KIND_LAST_RESORT_LINE)
