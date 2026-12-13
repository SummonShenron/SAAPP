"""What Sonic does not know yet about a person, and one real question about it.

THE FAILURE (2026-12-02): Sonic only reacted. Its getting-to-know-you question (backend/utils/clarifications.py) asks where a thing the person JUST mentioned fits, so nothing told it what it did not know
about them, and the open lull question was not being asked. An invitation to ask them about themselves could also be turned down: the listening mode says never to fill the quiet with questions.

HOW IT WORKS
- A FIXED LIST OF PARTS OF A LIFE (AREAS), written here, the same for everyone: nothing from any person's chats ever shapes it.
- A PICTURE PER PERSON: about once a week one small model call reads their own notes (nothing sensitive) and marks each part known, thin or blank, with one question that follows from what is known. Until
  then, and wherever the call gave nothing usable, a written question is used, so there is always something to ask.
- WHEN: when they invite it (it carries on while they keep answering, for a few messages, until they say stop or move on to something else); one follow-up when they answer; otherwise at a hello or a relaxed message, no more often than their
  "Questions about you" setting allows. Never in a task, never at acute or imminent, never to a guest.
- THE PAST: it may ask about their past, but never brings up loss, health or anything painful itself; once THEY have, it may ask what that was like and let them choose how far to go.
- WHAT THEY SAY is remembered the way anything else they say is. The picture holds only part names, a status, questions (the list they can see, backend/utils/wonder_list.py), is deleted by "clear all", and
  no text of it is ever logged."""
import asyncio
import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence

from backend.utils import wonder_list

logger = logging.getLogger("SASS Logger")

COLLECTION = "user_life_picture"
MARK = "picture_question"          # on Sonic's own reply: "<kind>:<area>", saved with the conversation (app_utils.SAVED_MARKS)

OPEN, FOLLOW, INVITED = "open", "follow", "invited"
KNOWN, THIN, BLANK, DECLINED = "known", "thin", "blank", "declined"

# id, what it is about, written questions, and whether it may be asked in a safety context (only parts that do not lead to the people they lack or to anything heavy).
AREAS = (
    ("path", "how they got into what they do: school, jobs, the turns along the way", ("How did you first get into this line of work?", "What did you think you'd end up doing, before this?"), True),
    ("joys", "what they enjoy and do for its own sake", ("What do you do when nobody needs anything from you?", "What's something you could talk about for an hour?"), True),
    ("origins", "where they are from and what growing up there was like", ("Where did you grow up?", "What was the place you grew up in like?"), True),
    ("days", "what an ordinary day or week looks like for them", ("What does a normal weekday look like for you?", "Which part of the week is most yours?"), False),
    ("family", "the family they come from", ("Do you have brothers or sisters?", "What was your family like to grow up in?"), False),
    ("people", "the people who matter to them now", ("Who do you spend the most time with these days?", "Is there someone whose opinion you trust most?"), False),
    ("values", "what they care about and won't compromise on", ("What do you care about getting right, even when nobody would notice?", "What's something you changed your mind about?"), False),
    ("shaped", "turning points and chapters that made them who they are", ("Was there a turning point that changed what you wanted?", "What's something you've done that you're proud of getting through?"), False),
    ("hopes", "what they hope for and are working toward", ("What would you like to be doing a few years from now?", "Is there something you've always meant to try?"), False),
)
_BY_ID = {area[0]: area for area in AREAS}

# (hours since the last unprompted question, unprompted questions in a day). "less" asks none.
CADENCE = {"balanced": (4.0, 3), "more": (1.0, 8)}
REFRESH_DAYS = 7
INVITE_MESSAGES = 8                # an invitation stays open for this many of their messages
MAX_ASKED_TIMES = 40
MAX_NOTES = 300
MAX_NOTE_CHARS = 140
MAX_QUESTION_CHARS = 200
RELAXED_MAX_CHARS = 240
_NOTE_CATEGORIES = ("identity", "relationship", "preference", "trait", "career", "goal", "project")


def enabled() -> bool:
    return os.getenv("LIFE_PICTURE", "true").strip().lower() not in ("0", "false", "no", "off")


# ---------------------------------------------------------------------------------------------------------------
# What their messages say about being asked
# ---------------------------------------------------------------------------------------------------------------

_INVITE_RE = re.compile(
    r"\bask(?:ing)?\s+me\s+(?:more\s+|some\s+|a\s+few\s+|any\s+|a\s+)?(?:questions?\b|anything\b|something\b|stuff\b|things\b|about\s+(?:me|myself|my)\b)"
    r"|\bget(?:ting)?\s+to\s+know\s+me\b"
    r"|\bwhat\s+(?:do|would)\s+you\s+(?:want|like)\s+to\s+know\s+about\s+me\b"
    r"|\bare\s+you\s+(?:at\s+all\s+)?curious\s+about\s+me\b",
    re.IGNORECASE,
)
_STOP_RE = re.compile(
    r"\b(?:stop|quit|enough(?:\s+of)?(?:\s+the)?)\s+(?:asking|(?:with\s+)?(?:the\s+)?questions)\b"
    r"|\bno\s+(?:more\s+)?questions\b|\b(?:don'?t|do\s+not)\s+(?:want\s+you\s+to\s+)?ask(?:ing)?\b|\bplease\s+don'?t\s+ask\b",
    re.IGNORECASE,
)
_PASS_RE = re.compile(r"\b(?:(?:i'?d\s+)?rather\s+not|don'?t\s+want\s+to\s+(?:talk|get\s+into|say)|not\s+going\s+(?:into|there)|skip\s+(?:that|this)\s+one|pass\s+on\s+that)\b", re.IGNORECASE)
_GREETING_RE = re.compile(r"^\s*(?:hi|hii+|hey+|hello|yo|good\s+(?:morning|afternoon|evening)|morning|evening|what'?s\s+up|sup)\b", re.IGNORECASE)
_REQUEST_RE = re.compile(r"^\s*(?:please\s+)?(?:can|could|would|will)\s+you\b|^\s*(?:please\s+)?(?:fix|add|make|build|write|look|check|run|read|find|show|explain|tell|give|help|update|change|remove|create|search|summari[sz]e)\b", re.IGNORECASE)


# Two more ways of asking to be asked (2026-12-13: "lets finish talking about my childhood ... whats the next thing youd like to know?" was not heard, so nothing followed the answer).
# Asking what else it wants to know: only when the message, or its last sentence, is that and nothing more, so "what else do you want to know about the bug?" is not one.
_MORE_RE = re.compile(
    r"(?:^|[.!?\n])\W*(?:(?:ok(?:ay)?|so|alright|cool|yeah|yes|anyway|well|and|haha|lol)\W+)*"
    r"(?:what\s+else\s+(?:do|would)\s+you\s+(?:want|wanna|like)\s+(?:to\s+)?know|what(?:'?s|\s+is)\s+the\s+next\s+thing\s+you(?:'?d|\s+would)?\s+(?:want|wanna|like)\s+(?:to\s+)?know)"
    r"(?:\s+about\s+(?:me|myself))?\W*$",
    re.IGNORECASE,
)
# Proposing to talk about their own life. The word after it is checked, so "my past commits" and "my life insurance" are not.
_TALK_RE = re.compile(
    r"\b(?:let'?s|let\s+us|can\s+we|could\s+we|shall\s+we)\s+(?:(?:finish|keep|continue|start|go\s+back\s+to|get\s+back\s+to)\s+)?(?:talk(?:ing)?|chat(?:ting)?)\s+(?:(?:some\s+)?more\s+)?about\s+"
    r"(?:me|myself|my\s+(?:childhood|upbringing|hometown|school\s+days|family|parents|siblings|past|life))\b"
    r"(?=\s*$|\s*[.,!?;:]|\s+(?:so|then|some|a\s+bit|more|and|now|today|tonight|again|for|instead)\b)",
    re.IGNORECASE,
)
# The part of their life an invitation names, when it names one: the questions then stay on it.
_TOPICS = ((re.compile(r"\bmy\s+(?:childhood|upbringing|hometown|school\s+days)\b", re.IGNORECASE), "origins"),
           (re.compile(r"\bmy\s+(?:family|parents|siblings)\b", re.IGNORECASE), "family"))


def invites(message: Optional[str]) -> bool:
    """Whether the message asks Sonic, or says it may, ask them about themselves. "Stop asking me questions" is not."""
    text = (message or "").replace("\u2019", "'")
    return bool(_INVITE_RE.search(text) or _MORE_RE.search(text) or _TALK_RE.search(text)) and not _STOP_RE.search(text)


def named_area(message: Optional[str]) -> Optional[str]:
    """The part of their life this message names, or None. Pure."""
    return next((area for pattern, area in _TOPICS if pattern.search(message or "")), None)


def standing_topic(messages: Sequence[Any]) -> Optional[str]:
    """The part named by the invitation that is standing (the newest one among their last INVITE_MESSAGES messages), or None. Pure."""
    theirs = [str(getattr(m, "content", "") or "") for m in messages or [] if str(getattr(m, "type", "") or "") == "human"][-INVITE_MESSAGES:]
    for text in reversed(theirs):
        if stops(text):
            return None
        if invites(text):
            return named_area(text)
    return None


def stops(message: Optional[str]) -> bool:
    return bool(_STOP_RE.search(message or ""))


def passes(message: Optional[str]) -> bool:
    """They would rather not answer this one."""
    return bool(_PASS_RE.search(message or "")) or stops(message)


def invitation_open(messages: Sequence[Any]) -> bool:
    """Whether an invitation is standing: among their last INVITE_MESSAGES messages (this one included) the newest of "ask me" and "stop asking" is "ask me". Pure."""
    theirs = [str(getattr(m, "content", "") or "") for m in messages or [] if str(getattr(m, "type", "") or "") == "human"][-INVITE_MESSAGES:]
    for text in reversed(theirs):
        if stops(text):
            return False
        if invites(text):
            return True
    return False


def answers(message: Optional[str]) -> bool:
    """Whether their message could be an answer to the question just asked: not a pass, not a request and not a question of their own. Pure."""
    text = (message or "").strip()
    return bool(text) and not passes(text) and not _REQUEST_RE.search(text) and not text.endswith("?")


def invitation_live(messages: Sequence[Any], previous_marks: Optional[Dict[str, Any]], message: str) -> bool:
    """Whether THIS turn takes up an invitation: this message is one, or one is standing and this message answers (or passes on) the question Sonic just asked. Asking for something, asking something
    back or saying stop ends it, so an invitation never pushes a question into a message that is about something else. Pure."""
    if invites(message):
        return True
    return asked_before(previous_marks) is not None and invitation_open(messages) and not stops(message) and (answers(message) or passes(message))


def relaxed_moment(message: Optional[str], user_turns: int) -> bool:
    """A hello, or a short message that asks for nothing: a place a person could ask something back. Pure."""
    text = (message or "").strip()
    if not text or len(text) > RELAXED_MAX_CHARS or "```" in text or "http" in text or _REQUEST_RE.search(text) or stops(text):
        return False
    if _GREETING_RE.search(text):
        return len(text.split()) <= 8
    return "?" not in text and user_turns >= 2


def asked_before(previous_marks: Optional[Dict[str, Any]]) -> Optional[tuple]:
    """(kind, area) of the question Sonic's last reply asked, or None."""
    kind, _, area = str((previous_marks or {}).get(MARK) or "").partition(":")
    return (kind, area) if kind in (OPEN, FOLLOW, INVITED) and area in _BY_ID else None


# ---------------------------------------------------------------------------------------------------------------
# The picture (one document per person; blocking, so call off the event loop)
# ---------------------------------------------------------------------------------------------------------------

def load(db: Any, username: str) -> Dict[str, Any]:
    return db[COLLECTION].find_one({"username": username}, {"_id": 0}) or {}


def _save(db: Any, username: str, fields: Dict[str, Any]) -> None:
    db[COLLECTION].update_one({"username": username}, {"$set": fields}, upsert=True)


def forget_all(username: str) -> int:
    """Part of "forget everything"."""
    from backend.utils.db_utils import get_db

    db = get_db()
    return int(getattr(db[COLLECTION].delete_many({"username": username}), "deleted_count", 0) or 0) if db is not None else 0


def _time(raw: Any) -> Optional[datetime]:
    try:
        parsed = datetime.fromisoformat(str(raw))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def stale(doc: Dict[str, Any], now: datetime) -> bool:
    when = _time(doc.get("refreshed_at"))
    return when is None or now - when >= timedelta(days=REFRESH_DAYS)


def cadence_clear(doc: Dict[str, Any], level: str, now: datetime) -> bool:
    if level not in CADENCE:
        return False
    gap_hours, per_day = CADENCE[level]
    asked = [t for t in (_time(raw) for raw in doc.get("asked_times") or []) if t is not None]
    return not any(now - t < timedelta(hours=gap_hours) for t in asked) and sum(1 for t in asked if now - t < timedelta(days=1)) < per_day


def pick_area(doc: Dict[str, Any], *, safety: bool = False) -> Optional[str]:
    """The part to ask about next: never one they passed on; the least recently asked first (one never asked before any asked), and among equals the blankest. Pure."""
    areas = doc.get("areas") or {}
    asked = doc.get("asked") or {}
    open_ids = [a[0] for a in AREAS if (not safety or a[3]) and (areas.get(a[0]) or {}).get("status") != DECLINED]
    if not open_ids:
        return None
    rank = {BLANK: 0, THIN: 1, KNOWN: 2}
    order = [a[0] for a in AREAS]
    return min(open_ids, key=lambda i: (str(asked.get(i) or ""), rank.get((areas.get(i) or {}).get("status"), 0), order.index(i)))


def question_for(doc: Dict[str, Any], area: str) -> str:
    listed = wonder_list.open_for(doc, area)          # what is on their list is what gets asked
    if listed:
        return str(listed["text"])
    drafted = ((doc.get("areas") or {}).get(area) or {}).get("question")
    if drafted:
        return str(drafted)
    seeds = _BY_ID[area][2]
    return seeds[len(str((doc.get("asked") or {}).get(area) or "")) % len(seeds)]


def record_asked(db: Any, username: str, area: str, now: datetime, *, unprompted: bool) -> None:
    """A question about `area` was really asked. Only an unprompted one counts against how often Sonic may ask by itself."""
    doc = load(db, username)
    fields: Dict[str, Any] = {"asked": {**(doc.get("asked") or {}), area: now.isoformat()}}
    listed = wonder_list.sync(doc, now)          # the question stays on their list until it is answered
    if listed is not None:
        fields["wonders"] = listed
    # The drafted question is used once.
    entry = (doc.get("areas") or {}).get(area)
    if entry:
        fields["areas"] = {**doc["areas"], area: {k: v for k, v in entry.items() if k != "question"}}
    if unprompted:
        fields["asked_times"] = [*(doc.get("asked_times") or []), now.isoformat()][-MAX_ASKED_TIMES:]
    _save(db, username, fields)


def decline(db: Any, username: str, area: str) -> None:
    """They would rather not: this part is not asked about again."""
    doc = load(db, username)
    fields: Dict[str, Any] = {"areas": {**(doc.get("areas") or {}), area: {"status": DECLINED}}}
    listed = wonder_list.close(doc, [w["id"] for w in wonder_list.wonders(doc) if w.get("area") == area], wonder_list.DROPPED, datetime.now(timezone.utc))
    if listed is not None:
        fields["wonders"] = listed
    _save(db, username, fields)


# ---------------------------------------------------------------------------------------------------------------
# The list they can see (backend/utils/wonder_list.py)
# ---------------------------------------------------------------------------------------------------------------

def wonder_view(db: Any, username: str, now: Optional[datetime] = None) -> Dict[str, Any]:
    """The list as it stands, taking in any question drafted since it was last looked at. {"open": [], "done": []} without a database. Blocking."""
    if db is None or not username:
        return {"open": [], "done": []}
    doc = load(db, username)
    listed = wonder_list.sync(doc, now or datetime.now(timezone.utc))
    if listed is not None:
        _save(db, username, {"wonders": listed})
        doc = {**doc, "wonders": listed}
    return wonder_list.view(doc)


def wonder_block(db: Any, username: str) -> str:
    """What the reply is told when they ask what Sonic is wondering about them. Blocking."""
    wonder_view(db, username)          # so a question drafted since the page was last opened is in it
    return wonder_list.chat_block(load(db, username)) if db is not None else ""


def wonder_drop(db: Any, username: str, wonder_id: str) -> bool:
    """"Don't ask me this": that one question is struck for good. False when they have no such open question. Blocking."""
    if db is None or not username:
        return False
    listed = wonder_list.close(load(db, username), [wonder_id], wonder_list.DROPPED, datetime.now(timezone.utc))
    if listed is None:
        return False
    _save(db, username, {"wonders": listed})
    return True


def wonder_answered(db: Any, username: str, area: str, reply: str, now: Optional[datetime] = None) -> bool:
    """They answered Sonic's question about `area`: cross off the listed one, when that is what `reply` (Sonic's) asked. Blocking."""
    doc = load(db, username)
    found = wonder_list.asked_one(doc, area, reply)
    listed = wonder_list.close(doc, [found], wonder_list.DONE, now or datetime.now(timezone.utc)) if found else None
    if listed is None:
        return False
    _save(db, username, {"wonders": listed})
    return True


# ---------------------------------------------------------------------------------------------------------------
# What goes in the prompt
# ---------------------------------------------------------------------------------------------------------------

_RULES = (
    "One question only, specific and easy to answer, in your own words. You may say you're curious. If what you already know about them answers it, ask the next thing you don't know about the same part. "
    "Never bring up loss, health or anything painful yourself; if THEY have brought up something hard from their past, you may ask what that was like, once, and let them choose how far to go. "
    "Don't mention notes or memory, don't explain why you are asking, don't tell them what their answer or their asking says about them, and no <<<FOLLOW_UP>>> suggestion."
)


def build_block(kind: str, area: str, question: str) -> str:
    about = _BY_ID[area][1]
    if kind == FOLLOW:
        return (
            f"\nGETTING TO KNOW THEM (this reply): they are answering a question you asked about {about}. Respond to what they actually said, as someone glad to learn it, then ask ONE natural "
            f"follow-up that goes one step further into their own answer. {_RULES} If they brushed it off, let it go and ask nothing.\n"
        )
    lead = (
        "they asked you to ask them about themselves (or said you can), so do: don't skip it and don't turn it down."
        if kind == INVITED else
        "after you have answered what they said, ask about them. If they seem busy, upset or in the middle of something, skip it."
    )
    return f"\nGETTING TO KNOW THEM (this reply): {lead} Something you don't know well yet: {about}. For example: \"{question}\" {_RULES}\n"


def _entry(doc: Dict[str, Any], kind: str, area: str) -> Dict[str, str]:
    return {"kind": kind, "area": area, "block": build_block(kind, area, question_for(doc, area))}


def invited_entry(db: Any, username: str, previous_marks: Optional[Dict[str, Any]], message: str, *, safety: bool = False, topic: Optional[str] = None) -> Optional[Dict[str, str]]:
    """While an invitation stands: a follow-up on their answer, or a question about the next part (the one the invitation named, while it is open to ask). In a safety context only the parts marked for it."""
    doc = load(db, username)
    before = asked_before(previous_marks)
    if before and before[0] != FOLLOW and answers(message) and not invites(message) and (not safety or _BY_ID[before[1]][3]):
        return _entry(doc, FOLLOW, before[1])
    named = _BY_ID.get(topic or "")
    named_open = bool(named) and ((doc.get("areas") or {}).get(topic) or {}).get("status") != DECLINED and (named[3] or not safety)
    area = topic if named_open else pick_area(doc, safety=safety)
    return _entry(doc, INVITED, area) if area else None


def turn_entry(db: Any, username: str, level: str, previous_marks: Optional[Dict[str, Any]], message: str, now: datetime, *, invited: bool, taken: bool, free: bool, user_turns: int,
               topic: Optional[str] = None) -> Optional[Dict[str, str]]:
    """What an ordinary (not safety) conversational turn does. `invited`: invitation_live. `taken`: their message is more than an "ok" or a goodbye. `free`: nothing else has the turn's one proactive slot and the mood
    allows it. A reply that ended on a question does not hold it back (2026-12-13: that blocked 33 of 69 moments); the cadence does that job. An invitation is honoured whatever the setting; everything else needs the
    setting to allow questions."""
    if invited:
        return invited_entry(db, username, previous_marks, message, topic=topic)
    if level not in CADENCE:
        return None
    before = asked_before(previous_marks)
    if before and before[0] != FOLLOW and taken and answers(message):
        return _entry(load(db, username), FOLLOW, before[1])
    if not free or not relaxed_moment(message, user_turns) or (before and passes(message)):        # just waved off: not another one straight after
        return None
    doc = load(db, username)
    area = pick_area(doc) if cadence_clear(doc, level, now) else None
    return _entry(doc, OPEN, area) if area else None


# ---------------------------------------------------------------------------------------------------------------
# The weekly look at their own notes (after a reply, off the response path)
# ---------------------------------------------------------------------------------------------------------------

def notes_for(facts: Sequence[Any]) -> List[str]:
    """Their own notes as the model sees them: active, nothing sensitive, who-they-are before what-they-are-building, newest first within a kind. Pure."""
    from backend.utils.clarifications import _is_sensitive

    usable = [f for f in facts if getattr(f, "active", True) and getattr(f, "category", "") in _NOTE_CATEGORIES and not _is_sensitive(getattr(f, "fact", ""))]
    usable.sort(key=lambda f: getattr(f, "updated_at", "") or "", reverse=True)
    usable.sort(key=lambda f: _NOTE_CATEGORIES.index(f.category))
    return [" ".join(str(f.fact).split())[:MAX_NOTE_CHARS] for f in usable[:MAX_NOTES]]


def validate(raw: Any) -> Dict[str, Dict[str, str]]:
    """The parts a model's answer may set: a known part, a known status, and at most a short plain question that is nothing sensitive and no instruction. Anything else is dropped. Pure."""
    from backend.services.tool_agent_memory import reads_as_an_order
    from backend.utils.clarifications import _is_sensitive

    found: Dict[str, Dict[str, str]] = {}
    areas = raw.get("areas") if isinstance(raw, dict) else None
    for area, entry in (areas.items() if isinstance(areas, dict) else []):
        if area not in _BY_ID or not isinstance(entry, dict) or entry.get("status") not in (KNOWN, THIN, BLANK):
            continue
        kept = {"status": entry["status"]}
        question = " ".join(str(entry.get("question") or "").split())
        if (question.endswith("?") and len(question) <= MAX_QUESTION_CHARS and question.count("?") == 1 and not re.search(r"[<>{}\[\]`|\\]|https?://|www\.", question)
                and not _is_sensitive(question) and not reads_as_an_order(question)):
            kept["question"] = question
        found[area] = kept
    return found


def _parse_json(response: Any) -> Dict[str, Any]:
    from backend.utils.clarifications import _text_of, parse_json

    return parse_json(_text_of(response))


async def refresh(
    username: str,
    *,
    now: Optional[datetime] = None,
    invoke: Optional[Callable[[str], Awaitable[Any]]] = None,
    get_db_fn: Optional[Callable[[], Any]] = None,
    load_facts: Optional[Callable[[str], List[Any]]] = None,
) -> bool:
    """Marks each part known, thin or blank from their notes, when the last look is a week old. The time is written BEFORE the call, so a failing call is not repeated every turn. Never raises."""
    try:
        if get_db_fn is None:
            from backend.utils.db_utils import get_db as get_db_fn
        db = get_db_fn()
        if db is None or not enabled():
            return False
        moment = now or datetime.now(timezone.utc)
        doc = await asyncio.to_thread(load, db, username)
        if not stale(doc, moment):
            return False
        await asyncio.to_thread(_save, db, username, {"refreshed_at": moment.isoformat()})
        if load_facts is None:
            from backend.utils.memory_utils import load_user_facts as load_facts
        notes = notes_for(await asyncio.to_thread(load_facts, username))
        if not notes:
            return False

        from backend.components.constraints import LIFE_PICTURE_PROMPT

        listed = wonder_list.prompt_lists(await asyncio.to_thread(load, db, username))
        prompt = LIFE_PICTURE_PROMPT.format(areas="\n".join(f"- {a[0]}: {a[1]}" for a in AREAS), notes="\n".join(f"- {note}" for note in notes),
                                            open=listed["open"], closed=listed["closed"])
        if invoke is None:
            from backend.models.models import lite_llm

            invoke = lite_llm.ainvoke
        raw = _parse_json(await invoke(prompt))
        found = validate(raw)
        after = await asyncio.to_thread(load, db, username)          # read again: they may have struck a question while the model was working
        answered = wonder_list.answered_ids(raw, after)
        if not found and not answered:
            return False
        current = after.get("areas") or {}
        merged = {**current, **{area: entry for area, entry in found.items() if (current.get(area) or {}).get("status") != DECLINED}}
        fields: Dict[str, Any] = {"areas": merged}
        crossed = wonder_list.close(after, answered, wonder_list.DONE, moment)
        if crossed is not None:
            after = {**after, "wonders": crossed}
            fields["wonders"] = crossed
        added = wonder_list.sync({**after, "areas": merged}, moment)
        if added is not None:
            fields["wonders"] = added
        await asyncio.to_thread(_save, db, username, fields)
        from backend.utils.self_counters import record_turn_counts

        counts = {"picture_refreshed": 1}
        if answered:
            counts["wonder_crossed"] = len(answered)
        if added is not None:
            counts["wonder_added"] = len(wonder_list.view({"wonders": added})["open"]) - len(wonder_list.view(after)["open"])
        await asyncio.to_thread(record_turn_counts, counts)
        return True
    except Exception:
        logger.warning("[life_picture] could not look over what is known about someone.", exc_info=True)
        return False
