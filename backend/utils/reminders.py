"""Reminders at a time the person names: "remind me at 7 that I need to leave". Sonic posts a message in the chat then (backend/services/reminder_service.py).

Read by code, with no model call. A request code cannot turn into one time (no time, a date, a repeat) sets nothing, and the line given to the reply says so, so Sonic asks instead of claiming it will.
Only in SAAPP: nothing reaches a phone or a closed app, the message is waiting there.

A message with risk language still sets its reminder, but none of its words are kept or said back later.

Theirs: one document per reminder in `user_reminders`, at most MAX_PENDING waiting, erased with "Clear all". No words are logged.
"""
import logging
import re
import uuid
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from backend.utils.safety_utils import RISK_NONE, detect_risk_language
from backend.utils.time_utils import local_now
from backend.utils.user_settings_utils import get_user_timezone

logger = logging.getLogger("SASS Logger")

COLLECTION = "user_reminders"
PENDING, SENDING, SENT = "pending", "sending", "sent"
MAX_PENDING = 10
MAX_TEXT = 200
KEPT_AFTER_SENT = timedelta(days=7)          # then the database removes it
LATE_AFTER = timedelta(minutes=10)           # a reminder this late says so
QUOTES = ('"', "“", "`")

_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30, "forty five": 45}

_ASK = re.compile(r"\b(remind me|wake me(?: up)?|(?:set|give)(?: me)? (?:a |an |another )?(?:reminder|alarm))\b", re.IGNORECASE)
_DONT_FORGET = re.compile(r"\b(?:do not|don'?t) (?:you )?forget (?:to )?$", re.IGNORECASE)
_NOT_ASKING = re.compile(r"(?:n['’]t|\bnot|\bnever|\bdont|\bdidnt|\bstop)\s+(?:\w+\s+){0,2}$|\b(?:did|always) you\s+$|\byou (?:did|always|never)\s+$", re.IGNORECASE)
_RECALL = re.compile(r"^[\s,]*(?:(?:again|please|also)\s+)*(?:what|who|where|how|why|which|whether|if|of)\b", re.IGNORECASE)          # "remind me what I said" is a question, not a reminder
_REPEATS = re.compile(r"\b(?:every|each) (?:day|morning|night|evening|week|month|" + "|".join(_WEEKDAYS) + r")\b|\beveryday\b|\b(?:daily|weekly) at\b|^\s*(?:daily|weekly)\b", re.IGNORECASE)
_DATES = re.compile(r"\b(?:next (?:week|month|year)|(?:january|february|march|april|june|july|august|september|october|november|december) \d|\d{1,2}/\d{1,2}|on the \d{1,2}(?:st|nd|rd|th)"
                    r"|in (?:\d+|a|an|a few|a couple of|two|three) (?:days?|weeks?|months?))\b", re.IGNORECASE)

_IN = re.compile(r"\bin (?:(?P<half>half an hour|a half hour)|(?P<count>\d+(?:\.\d+)?|a|an|one|two|three|four|five|six|ten|fifteen|twenty|thirty|forty five) ?(?P<unit>minutes?|mins?|hours?|hrs?)\b"
                 r"(?P<and_half> and a half)?)", re.IGNORECASE)
_CLOCK = r"(?:(?P<word>noon|midnight)|(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?(?:\s?(?P<half>am|pm)\b)?)(?![\d:]|\s*(?:%|percent|minutes?|mins?|hours?|days?|weeks?)\b)"
_AT = re.compile(r"(?:\bat|\baround|@)\s*" + _CLOCK, re.IGNORECASE)
_BY = re.compile(r"\bby\s+" + _CLOCK, re.IGNORECASE)
_FOR = re.compile(r"\bfor\s+" + _CLOCK, re.IGNORECASE)                        # only after "set an alarm"
_BARE = re.compile(r"\b(?:(?P<word>noon|midnight)|(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s?(?P<half>am|pm))\b", re.IGNORECASE)
_DAY = re.compile(r"\b(?:(?P<day>today|tonight|tomorrow)|(?:this |in the )(?P<part>morning|afternoon|evening)|(?:on |next )?(?P<weekday>" + "|".join(_WEEKDAYS) + r"))\b", re.IGNORECASE)
_MORNING_THING = re.compile(r"\b(?:wake|get(?:ting)? up)\b", re.IGNORECASE)
_CANCEL = re.compile(r"\b(?:cancel|delete|remove|drop|forget|scrap|nevermind|never mind)\b[^.!?\n]{0,30}\b(?:reminders?|alarms?)\b", re.IGNORECASE)
_LEADS = re.compile(r"^(?:[\s,]|\b(?:today|tonight|tomorrow|morning|afternoon|evening|can you|could you|will you|would you|please|hey|sonic|then|ok|okay|so|also|and|oh)\b)*$", re.IGNORECASE)    # all that may sit around "at 7" before "remind me"
_SENTENCE_END = r"[\n!?]|\.(?=\s|$)"
_LIST = re.compile(r"\b(?:what|which|any|list|show)\b[^.!?\n]{0,30}\breminders?\b", re.IGNORECASE)

NO_TIME = "they gave no one time"
REPEATING = "only one-off reminders can be set, not repeating ones"
A_DATE = "only a time today, tomorrow or on a weekday can be set, not a date further off"
PASSED = "that time has already passed today"
TOO_MANY = f"they already have {MAX_PENDING} waiting, the most there can be"


# ---- reading the request -----------------------------------------------------------------------------------------------------------------------------

def _plain(message: str) -> str:
    return re.sub(r"\b([ap])\.\s?m\.?", r"\1m", str(message or ""), flags=re.IGNORECASE).replace("’", "'")


def _request(message: str) -> Optional[Tuple[str, str, str]]:
    """(what was asked for, the rest of that sentence, the sentence up to it), or None when the message asks for no reminder."""
    text = _plain(message)
    for found in _ASK.finditer(text):
        before = _DONT_FORGET.sub("", text[max(0, found.start() - 40):found.start()])
        if _NOT_ASKING.search(before) or before.rstrip().endswith(QUOTES):
            continue
        rest = re.split(_SENTENCE_END, text[found.end():], maxsplit=1)[0]
        kind = found.group(1).lower()
        if kind == "remind me" and _RECALL.search(rest):
            continue
        return kind, rest, re.split(_SENTENCE_END, text[:found.start()])[-1]
    return None


def _leading_time(lead: str) -> str:
    """The sentence up to "remind me" when it ends in a time ("at 7 remind me to leave"), else "". A time about something else ("I have a date at 7, remind me to call") is not taken."""
    found = [m for pattern in (_IN, _AT, _BARE) for m in pattern.finditer(lead)]
    last = max(found, key=lambda m: m.end(), default=None)
    return lead if last and _LEADS.match(lead[:last.start()]) and _LEADS.match(lead[last.end():]) else ""


def _clock_match(kind: str, rest: str) -> Optional["re.Match[str]"]:
    for pattern in (_AT, _BY, *((_FOR,) if kind.startswith(("set", "give")) else ()), _BARE):
        found = pattern.search(rest)
        if found:
            return found
    return None


def _on_clock(found: "re.Match[str]", day_words: str, morning: bool, now: datetime) -> Tuple[Optional[datetime], str]:
    """When a clock time falls, on their clock. `now` is their local time. Returns (when, "") or (None, why not)."""
    word = (found.groupdict().get("word") or "").lower()
    hour = 12 if word == "noon" else 0 if word == "midnight" else int(found.group("hour"))
    minute = 0 if word else int(found.group("minute") or 0)
    half = "" if word else (found.group("half") or "").lower()
    if minute > 59 or hour > 23 or (half and not 1 <= hour <= 12):
        return None, NO_TIME
    days = [m.lastgroup and m.group(m.lastgroup).lower() for m in _DAY.finditer(day_words)]
    weekday = next((word for word in days if word in _WEEKDAYS), None)
    later_day = "tomorrow" in days or weekday is not None
    if half:
        hours = [hour % 12 + (12 if half == "pm" else 0)]
    elif word or hour == 0 or hour > 12:
        hours = [hour]
    elif "morning" in days or (morning and not {"tonight", "evening", "afternoon"} & set(days)):
        hours = [hour % 12]
    elif {"tonight", "evening", "afternoon"} & set(days):
        hours = [hour % 12 + 12]
    elif later_day:
        hours = [hour % 12 if 7 <= hour <= 11 else hour % 12 + 12]          # "tomorrow at 9" is the morning, "tomorrow at 3" the afternoon
    else:
        hours = [hour % 12, hour % 12 + 12]

    def on(day: date, at_hour: int) -> datetime:
        return datetime.combine(day, time(at_hour, minute), tzinfo=now.tzinfo)

    first = now.date()
    if weekday:
        first += timedelta(days=(_WEEKDAYS.index(weekday) - first.weekday()) % 7)
    elif "tomorrow" in days:
        first += timedelta(days=1)
    for day in (first, first + timedelta(days=7 if weekday else 1)):
        ahead = [on(day, each) for each in hours if on(day, each) > now]
        if ahead:
            return min(ahead), ""
        if {"today", "tonight"} & set(days):
            return None, PASSED
    return None, NO_TIME


def _words(kind: str, rest: str, used: List[Tuple[int, int]]) -> str:
    """What to remind them of: the sentence without its time and day."""
    for start, end in sorted(used, reverse=True):
        rest = rest[:start] + " " + rest[end:]
    rest = re.sub(r"\s+", " ", rest).strip(" ,;:-")
    rest = re.sub(r"^(?:(?:again|please|also|and|that|to|about)\b[\s,]*)+", "", rest, flags=re.IGNORECASE)
    rest = re.sub(r"[\s,]*\b(?:please|thanks|thank you|lol)$", "", rest, flags=re.IGNORECASE).strip(" ,;:-")
    if kind.startswith("wake"):
        return rest or "wake up"
    return rest[:MAX_TEXT].strip()


def read(message: str, now: datetime, tz_name: Optional[str]) -> Optional[Dict[str, Any]]:
    """None when no reminder is asked for. Otherwise {"at": aware UTC time, "text": ...} or {"why": why none can be set}."""
    asked = _request(message)
    if not asked:
        return None
    kind, rest, lead = asked
    local = local_now(tz_name, now)
    if _REPEATS.search(rest):
        return {"why": REPEATING}
    if _DATES.search(rest):
        return {"why": A_DATE}
    words = rest
    if not _IN.search(rest) and not _clock_match(kind, rest) and _leading_time(lead):
        rest = lead                                     # the time, and its day, are read from before "remind me"; the words stay the ones after it
    after, clock = _IN.search(rest), _clock_match(kind, rest)
    if after and (not clock or after.start() < clock.start()):
        if after.group("half"):
            minutes = 30.0
        else:
            count = after.group("count").lower()
            size = 60 if after.group("unit").lower().startswith("h") else 1
            minutes = (float(_NUMBERS.get(count, 0) or count) + (0.5 if after.group("and_half") else 0)) * size
        if not 1 <= minutes <= 24 * 60:
            return {"why": NO_TIME}
        return {"at": (now + timedelta(minutes=minutes)).astimezone(timezone.utc), "text": _words(kind, words, [after.span()] if words is rest else [])}
    if not clock:
        return {"why": NO_TIME}
    days = [m.span() for m in _DAY.finditer(rest)]
    morning = bool(kind.startswith("wake") or _MORNING_THING.search(rest))
    when, why = _on_clock(clock, rest, morning, local)
    if when is None:
        return {"why": why}
    return {"at": when.astimezone(timezone.utc), "text": _words(kind, words, [clock.span(), *days] if words is rest else [])}


def said_when(at: datetime, now: datetime, tz_name: Optional[str]) -> str:
    """"7:00 PM today", "7:00 AM tomorrow (Friday)", "3:30 PM on Monday"."""
    local, today = local_now(tz_name, at), local_now(tz_name, now).date()
    clock = local.strftime("%I:%M %p").lstrip("0")
    days = (local.date() - today).days
    return f"{clock} today" if days == 0 else f"{clock} tomorrow ({local:%A})" if days == 1 else f"{clock} on {local:%A}"


# ---- what is kept -------------------------------------------------------------------------------------------------------------------------------------

def _count(counts: List[str]) -> None:
    from backend.utils.self_counters import record_turn_counts

    record_turn_counts(counts)


def moment(doc: Dict[str, Any]) -> datetime:
    return datetime.fromisoformat(doc["at"])


def pending(db: Any, username: str) -> List[Dict[str, Any]]:
    """Theirs that are still to come, the soonest first."""
    return sorted(db[COLLECTION].find({"username": username, "state": PENDING}), key=lambda doc: doc["at"])


def add(db: Any, username: str, session_id: str, at: datetime, text: str, now: datetime) -> bool:
    """False when they have the most there can be. The same time and words again is the same reminder."""
    waiting = pending(db, username)
    if any(doc["at"] == at.isoformat() and doc["text"] == text for doc in waiting):
        return True
    if len(waiting) >= MAX_PENDING:
        return False
    db[COLLECTION].insert_one({"_id": uuid.uuid4().hex, "username": username, "session_id": session_id, "at": at.isoformat(), "text": text, "state": PENDING, "created_at": now.isoformat()})
    return True


def _listed(docs: List[Dict[str, Any]], now: datetime, tz_name: Optional[str]) -> str:
    return "; ".join(f"{said_when(moment(doc), now, tz_name)}" + (f" “{doc['text']}”" if doc["text"] else "") for doc in docs)


def turn_line(db: Any, username: str, session_id: str, message: str, now: Optional[datetime] = None) -> str:
    """Sets, cancels or lists what this message asks, and says what was done, for the model writing the reply. "" for every other message, and when anything fails. Blocking."""
    try:
        text = _plain(message)
        cancelling, listing = _CANCEL.search(text), _LIST.search(text)
        if not (cancelling or listing or _ASK.search(text)):
            return ""
        moment_now = now or datetime.now(timezone.utc)
        if cancelling and not _NOT_ASKING.search(text[max(0, cancelling.start() - 40):cancelling.start()]):
            gone = pending(db, username)
            db[COLLECTION].delete_many({"username": username, "state": PENDING})
            _count(["reminder_cancelled"] * len(gone))
            tz_name = get_user_timezone(username)
            done = f"all waiting reminders are removed: {_listed(gone, moment_now, tz_name)}" if gone else "there were none waiting"
            return f"\n\nREMINDERS (done by code, just now): {done}. Say so."
        tz_name = get_user_timezone(username)
        found = read(message, moment_now, tz_name)
        if found is None:
            if not listing:
                return ""
            waiting = pending(db, username)
            return f"\n\nREMINDERS WAITING: {_listed(waiting, moment_now, tz_name) if waiting else 'none'}. Answer from this."
        if "why" not in found and detect_risk_language(message) != RISK_NONE:
            found["text"] = ""
        if "why" not in found and not add(db, username, session_id, found["at"], found["text"], moment_now):
            found = {"why": TOO_MANY}
        if "why" in found:
            _count(["reminder_not_set"])
            return (f"\n\nREMINDER NOT SET: they asked to be reminded, but {found['why']}. Nothing will be posted for this message, so do not say it will. "
                    "Say so and ask for one time, such as 7:30 pm or in 20 minutes.")
        _count(["reminder_set"])
        about = f" saying “{found['text']}”" if found["text"] else ""
        return (f"\n\nREMINDER SET (done by code, just now): a message will be posted in this chat at {said_when(found['at'], moment_now, tz_name)}{about}. Tell them that time in your reply, "
                "so they can correct it. It shows in SAAPP only: no phone alarm or notification. Do not make a calendar event or a task for it unless they ask for one.")
    except Exception as problem:
        logger.warning("[reminders] a request could not be handled (%s).", type(problem).__name__)
        return ""
