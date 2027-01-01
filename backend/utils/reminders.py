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
                 r"(?P<and_half> and a half)?(?:\s*,?(?:\s*and)?\s+(?P<more>\d+|a|an|one|two|three|four|five|six|ten|fifteen|twenty|thirty|forty five) ?(?:minutes?|mins?)\b)?)", re.IGNORECASE)
_CLOCK = r"(?:(?P<word>noon|midnight)|(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?(?:\s?(?P<half>am|pm)\b)?)(?:ish\b)?(?![\d:A-Za-z]|\s*(?:%|percent|minutes?|mins?|hours?|days?|weeks?)\b)"          # not "5th street"
_AT = re.compile(r"(?:\bat|\baround|@)\s*" + _CLOCK, re.IGNORECASE)
_BY = re.compile(r"\bby\s+" + _CLOCK, re.IGNORECASE)
_FOR = re.compile(r"\bfor\s+" + _CLOCK, re.IGNORECASE)                        # only after "set an alarm"
_BARE = re.compile(r"\b(?:(?P<word>noon|midnight)|(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s?(?P<half>am|pm))\b", re.IGNORECASE)
_DAY = re.compile(r"\b(?:(?:on |next )?(?P<day>today|tonight|tomorrow|" + "|".join(_WEEKDAYS) + r")(?:\s+(?P<part>morning|afternoon|evening|night))?|(?:this |in the )(?P<when>morning|afternoon|evening))\b",
                  re.IGNORECASE)
# A day belongs to the time only beside it ("tomorrow at 9", "at 9 on friday") or right after "remind me"; any other day is part of what to remember ("at 8 to pack for tomorrow").
_BEFORE_TIME = re.compile(r"[\s,]*(?:(?:at|around|by|for)\b[\s,]*|@\s*)?", re.IGNORECASE)
_AFTER_TIME = re.compile(r"[\s,]*")
_LEADING_DAY = re.compile(r"[\s,]*(?:(?:again|please|also|just)\b[\s,]*)*", re.IGNORECASE)
_MORNING_THING = re.compile(r"\b(?:wake|get(?:ting)? up)\b", re.IGNORECASE)
# Removing reminders is only ever a command about their own: the sentence may hold nothing but politeness before the verb, and nothing but a time or subject after "reminder". "delete the reminders test file",
# "add a button to cancel the reminder" and "remove the reminder from my appointment" are about something else.
_CANCEL = re.compile(r"\b(?:cancel|delete|remove|drop|forget|scrap|nevermind|never mind)\s+(?:(?P<all>all(?: of)?|both(?: of)?)\s+)?(?:(?P<det>my|the|that|this|those|these)\s+)?"
                     r"(?P<which>(?:(?!(?:reminders?|alarms?)\b)[\w:'-]+\s+){0,4})(?P<noun>reminders?|alarms?)\b(?P<tail>\s+(?:for|at|to|about|on)\b[^.!?\n]{0,60}?)?"
                     r"(?=\s*(?:$|[.!?;,\n]|(?:please|thanks|thank you|lol|now|today|tonight|tomorrow|and|but|except|instead)\b))", re.IGNORECASE)
_COMMAND_LEAD = re.compile(r"^(?:[\s,]|\b(?:yes|yeah|yep|no|nope|never ?mind|you can|you may|go ahead(?: and)?|now|please|pls|can you|could you|would you|will you|hey|sonic|ok|okay|actually|also|and|then|so|oh|um|just|i (?:want|need|would like)(?: you)? to|i'?d like(?: you)? to|let'?s)\b)*$",
                           re.IGNORECASE)
_CLAUSE = re.compile(r",|\bso\b(?!\s+that\b)", re.IGNORECASE)          # "i'm home now so cancel my reminder": the command is what follows the last one
# A sentence that sets a condition, or is about building the app, removes nothing however it ends: "if it rains, cancel the reminder", "fix the card so you can cancel the reminder".
_NOT_NOW = re.compile(r"^[\s,]*(?:(?:and|but|so|oh|ok|okay|please)\b[\s,]*)*(?:(?:if|unless)\b(?!\s+you\s+(?:can|could|would))|(?:add|make|build|fix|write|change|update|create|implement)\b)"
                      r"|\b(?:page|button|banner|screen|component|endpoint|function|panel)\b", re.IGNORECASE)
_NOT_ALL = re.compile(r"\b(?:except|but|keep|other than)\b", re.IGNORECASE)
_CLOCK_SAID = re.compile(r"\b(?:(?P<word>noon|midnight)|(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?(?:\s?(?P<half>am|pm)\b)?)(?![\d:A-Za-z])", re.IGNORECASE)
_FILLER = {"for", "the", "and", "about", "one", "that", "this", "with", "reminder", "reminders", "alarm", "alarms", "please", "today", "tonight", "tomorrow", "clock", "set", "instead", "noon", "midnight", "keep", "other",
           "thanks", "now", *_WEEKDAYS}
# A time counted back from something else ("an hour before") belongs to a calendar event, as does anything asked alongside one: the calendar tools do those.
_DURATION = r"(?:\d+|a|an|one|two|three|five|ten|fifteen|thirty|half an|a few)\s*(?:minutes?|mins?|hours?|hrs?|days?|weeks?)"
_BEFORE_EVENT = re.compile(r"^[\s,]*(?:(?:again|please|also|about it|of it)\b[\s,]*)*(?:" + _DURATION + r"\s+(?:before|beforehand|earlier|ahead|prior)\b|before\s+(?:my|the|that|it)\b)"
                           r"|" + _DURATION + r"\s+(?:before|beforehand|earlier|prior)(?:\s+(?:it|that))?[\s,]*(?:please)?[\s,]*$", re.IGNORECASE)
_ON_CALENDAR = re.compile(r"^\s*(?:on|in|to) (?:my|the) (?:google |outlook )?calendar\b", re.IGNORECASE)          # "set a reminder on my calendar"
# Only a command to add the event counts ("schedule a call ... and remind me"), not a mention of one ("i need to book the dentist, remind me at 5"), unless the calendar itself is named.
_EVENT = re.compile(r"^(?:[\s,]|\b(?:please|pls|can you|could you|would you|will you|hey|sonic|ok|okay|actually|also|and|then|so|oh|um|just|yes|yeah|go ahead and|today|tomorrow|i (?:want|need|would like) you to|i'?d like you to|let'?s)\b)*"
                    r"(?:add|create|schedule|book|put)\b[^.!?\n]{0,60}\b(?:appointment|meeting|event|call|calendar|invite)\b", re.IGNORECASE)
_CALENDAR_NAMED = re.compile(r"\b(?:calendar|meeting|event|appointment) reminders?\b|\b(?:on|to|in) (?:my|the) (?:google |outlook )?calendar\b", re.IGNORECASE)
_ALARMS_TIME = re.compile(r"\bto\s+(?:set|give)(?: me)? (?:a |an |another )?(?:reminder|alarm)\s+for\s+$", re.IGNORECASE)          # "remind me to set an alarm for 6am": 6am is the alarm's
_AFTER_TO = re.compile(r"\bto\s+(?:(?:also|please)\s+)?$", re.IGNORECASE)          # "remind me at 9 to set an alarm for 6": part of what to remember
_LEADS = re.compile(r"^(?:[\s,]|\b(?:today|tonight|tomorrow|morning|afternoon|evening|monday|tuesday|wednesday|thursday|friday|saturday|sunday|on|this|next|can you|could you|will you|would you|please|hey|sonic|then|ok|okay|so|also|and|oh)\b)*$", re.IGNORECASE)    # all that may sit around "at 7" before "remind me"
_LIST = re.compile(r"\b(?:what|which|any|list|show)\b[^.!?\n]{0,30}\breminders?\b", re.IGNORECASE)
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


def _asks(message: str) -> List[Tuple[str, str, str]]:
    """Each reminder asked for, in order: (what was asked for, the rest of its sentence up to the next one, the sentence up to it)."""
    text = _plain(message)
    taken = []
    for found in _ASK.finditer(text):
        before = _DONT_FORGET.sub("", text[max(0, found.start() - 40):found.start()])
        if _NOT_ASKING.search(before) or before.rstrip().endswith(QUOTES):
            continue
        rest = re.split(_SENTENCE_END, text[found.end():found.end() + 500], maxsplit=1)[0]
        kind = found.group(1).lower()
        same_sentence = re.split(_SENTENCE_END, text[max(0, found.start() - 200):found.start()])[-1]
        if (kind == "remind me" and _RECALL.search(rest)) or _BEFORE_EVENT.search(rest) or _ON_CALENDAR.search(rest):
            continue
        if _CALENDAR_NAMED.search(same_sentence) or any(_EVENT.match(part) for part in _CLAUSE.split(same_sentence)):
            continue
        # A later one counts only when it stands on its own: not after "to", and "set an alarm" needs its own time ("lock up and set the alarm" is one thing to remember).
        if taken and (_AFTER_TO.search(text[max(0, found.start() - 30):found.start()]) or (kind.startswith(("set", "give")) and not (_IN.search(rest) or _clock_match(kind, rest)))):
            continue
        taken.append((found, kind))
        if len(taken) == 5:          # only the first is set: the rest only need to be known about
            break
    asks = []
    for index, (found, kind) in enumerate(taken):
        end = taken[index + 1][0].start() if index + 1 < len(taken) else found.end() + 500
        rest = re.split(_SENTENCE_END, text[found.end():end], maxsplit=1)[0]
        asks.append((kind, rest, re.split(_SENTENCE_END, text[max(0, found.start() - 200):found.start()])[-1]))
    return asks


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


def _days_beside(text: str, start: int, end: int) -> List["re.Match[str]"]:
    """The days in `text` that belong to the time at `start`..`end`."""
    return [m for m in _DAY.finditer(text)
            if (m.end() <= start and _BEFORE_TIME.fullmatch(text, m.end(), start)) or (m.start() >= end and _AFTER_TIME.fullmatch(text, end, m.start())) or _LEADING_DAY.fullmatch(text, 0, m.start())]


def _day_words(found: List["re.Match[str]"]) -> List[str]:
    return [word.lower() for m in found for word in (m.group("day"), m.group("part"), m.group("when")) if word]


def _on_clock(found: "re.Match[str]", days: List[str], morning: bool, now: datetime) -> Tuple[Optional[datetime], str]:
    """When a clock time falls, on their clock. `now` is their local time. Returns (when, "") or (None, why not)."""
    word = (found.groupdict().get("word") or "").lower()
    hour = 12 if word == "noon" else 0 if word == "midnight" else int(found.group("hour"))
    minute = 0 if word else int(found.group("minute") or 0)
    half = "" if word else (found.group("half") or "").lower()
    if minute > 59 or hour > 23 or (half and not 1 <= hour <= 12):
        return None, NO_TIME
    weekday = next((day for day in days if day in _WEEKDAYS), None)
    later_day = "tomorrow" in days or weekday is not None

    def on(day: date, at_hour: int) -> datetime:
        return datetime.combine(day, time(at_hour, minute), tzinfo=now.tzinfo)

    # "tonight at 12", "friday night at 1": the night that follows that day, not its noon or afternoon.
    if {"tonight", "night"} & set(days) and word != "noon" and half != "pm" and (word == "midnight" or (hour <= 5 if half == "am" else hour == 12 or 1 <= hour <= 4)):
        today = now.date()
        if weekday:
            evening = today + timedelta(days=(_WEEKDAYS.index(weekday) - today.weekday()) % 7)
        elif "tomorrow" in days:
            evening = today + timedelta(days=1)
        else:
            evening = today - timedelta(days=1 if now.hour < 5 else 0)          # before 5 AM, "tonight" is still last evening's night
        when = on(evening + timedelta(days=1), 0 if word or hour == 12 else hour)
        if when <= now and weekday:
            when += timedelta(days=7)
        return (when, "") if when > now else (None, PASSED)
    if half:
        hours = [hour % 12 + (12 if half == "pm" else 0)]
    elif word or hour == 0 or hour > 12:
        hours = [hour]
    elif "morning" in days or (morning and not {"tonight", "night", "evening", "afternoon"} & set(days)):
        hours = [hour % 12]
    elif {"tonight", "night", "evening", "afternoon"} & set(days):
        hours = [hour % 12 + 12]
    elif later_day:
        hours = [hour % 12 if 7 <= hour <= 11 else hour % 12 + 12]          # "tomorrow at 9" is the morning, "tomorrow at 3" the afternoon
    else:
        hours = [hour % 12, hour % 12 + 12]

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
    rest = re.sub(r"(?:[\s,]+(?:and|also|then|please|thanks|thank you|lol))+$", "", " " + rest, flags=re.IGNORECASE).strip(" ,;:-")
    if kind.startswith("wake"):
        return rest or "wake up"
    return rest[:MAX_TEXT].strip()


def read(message: str, now: datetime, tz_name: Optional[str]) -> Optional[Dict[str, Any]]:
    """None when no reminder is asked for. Otherwise {"at": aware UTC time, "text": ...} or {"why": why none can be set}, for the first one asked; "more" when the message asks for others too."""
    asks = _asks(message)
    if not asks:
        return None
    found = _read_one(*asks[0], now, tz_name)
    if len(asks) > 1:
        found["more"] = True
    return found


def _read_one(kind: str, rest: str, lead: str, now: datetime, tz_name: Optional[str]) -> Dict[str, Any]:
    local = local_now(tz_name, now)
    if _REPEATS.search(rest):
        return {"why": REPEATING}
    if _DATES.search(rest):
        return {"why": A_DATE}
    words = rest
    if not _IN.search(rest) and not _clock_match(kind, rest) and _leading_time(lead):
        rest = lead                                     # the time, and its day, are read from before "remind me"; the words stay the ones after it
    after, clock = _IN.search(rest), _clock_match(kind, rest)
    if clock and _ALARMS_TIME.search(rest[:clock.start()]):
        clock = None
    if after and (not clock or after.start() < clock.start()):
        if after.group("half"):
            minutes = 30.0
        else:
            count, more = after.group("count").lower(), (after.group("more") or "").lower()
            size = 60 if after.group("unit").lower().startswith("h") else 1
            minutes = (float(_NUMBERS.get(count, 0) or count) + (0.5 if after.group("and_half") else 0)) * size + float(_NUMBERS.get(more, 0) or more or 0)
        if not 1 <= minutes <= 24 * 60:
            return {"why": NO_TIME}
        return {"at": (now + timedelta(minutes=minutes)).astimezone(timezone.utc), "text": _words(kind, words, [after.span()] if words is rest else [])}
    if not clock:
        return {"why": NO_TIME}
    beside = _days_beside(rest, clock.start(), clock.end())
    said = beside + (list(_DAY.finditer(lead)) if rest is not lead and _LEADS.match(lead) else [])          # "tomorrow remind me at 9"
    if "tonight" in _day_words(said):          # "tonight" wins over "tomorrow", which then stays in the words
        said = [m for m in said if (m.group("day") or "").lower() != "tomorrow"]
        beside = [m for m in beside if m in said]
    morning = bool(kind.startswith("wake") or _MORNING_THING.search(rest))
    when, why = _on_clock(clock, _day_words(said), morning, local)
    if when is None:
        return {"why": why}
    return {"at": when.astimezone(timezone.utc), "text": _words(kind, words, [clock.span(), *(m.span() for m in beside)] if words is rest else [])}


def said_when(at: datetime, now: datetime, tz_name: Optional[str]) -> str:
    """"7:00 PM today", "7:00 AM tomorrow (Friday)", "3:30 PM on Monday"."""
    local, today = local_now(tz_name, at), local_now(tz_name, now).date()
    clock = local.strftime("%I:%M %p").lstrip("0")
    days = (local.date() - today).days
    return f"{clock} today" if days == 0 else f"{clock} tomorrow ({local:%A})" if days == 1 else f"{clock} on {local:%A}, {local:%B} {local.day}"          # further off, the date says which week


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


def _cancel_request(text: str) -> Optional["re.Match[str]"]:
    """The command in a message that removes reminders, or None."""
    for found in _CANCEL.finditer(text):
        lead = re.split(_SENTENCE_END, text[max(0, found.start() - 120):found.start()])[-1]
        if not _NOT_NOW.search(lead) and _COMMAND_LEAD.match(_CLAUSE.split(lead)[-1]):
            return found
    return None


def _chosen(found: "re.Match[str]", text: str, waiting: List[Dict[str, Any]], now: datetime, tz_name: Optional[str]) -> List[Dict[str, Any]]:
    """The waiting reminders a cancel names: all of them only when it says so, otherwise the single one its time, day or words pick out. [] when that is not clear."""
    selector = f"{found.group('which')} {found.group('tail') or ''}".lower()
    own_all = not selector.strip() and (found.group("det") or "").lower() == "my" and found.group("noun").lower().endswith("s")
    if found.group("all") or own_all:
        sentence = re.split(_SENTENCE_END, text[found.start():found.start() + 200])[0]
        return [] if _NOT_ALL.search(sentence) else waiting
    left = waiting
    clock = _CLOCK_SAID.search(selector)
    if clock:
        word, half = (clock.group("word") or "").lower(), (clock.group("half") or "").lower()
        hour = 12 if word == "noon" else 0 if word == "midnight" else int(clock.group("hour"))
        minute = 0 if word else int(clock.group("minute") or 0)
        exact = hour % 12 + (12 if half == "pm" else 0) if half else hour if word or hour > 12 else None
        left = [doc for doc in left if (local_now(tz_name, moment(doc)).minute == minute) and
                (local_now(tz_name, moment(doc)).hour == exact if exact is not None else local_now(tz_name, moment(doc)).hour % 12 == hour % 12)]
    today = local_now(tz_name, now).date()
    for day in _day_words(list(_DAY.finditer(selector))):
        if day in _WEEKDAYS:
            left = [doc for doc in left if local_now(tz_name, moment(doc)).weekday() == _WEEKDAYS.index(day)]
        elif day in ("today", "tonight", "tomorrow"):
            left = [doc for doc in left if (local_now(tz_name, moment(doc)).date() - today).days == (1 if day == "tomorrow" else 0)]
    for word in re.findall(r"[a-z']{3,}", _CLOCK_SAID.sub(" ", selector)):
        if word not in _FILLER:
            left = [doc for doc in left if re.search(rf"\b{re.escape(word)}", str(doc.get("text") or "").lower())]
    return left if len(left) == 1 else []


def _cancelled(db: Any, username: str, found: "re.Match[str]", text: str, now: datetime) -> str:
    waiting = pending(db, username)
    if not waiting:
        return "\n\nREMINDERS: they asked to remove one, but there were none waiting. Say so."
    tz_name = get_user_timezone(username)
    gone = _chosen(found, text, waiting, now, tz_name)
    if not gone:
        return f"\n\nREMINDERS: nothing was removed, because it is not clear which one they mean. Waiting: {_listed(waiting, now, tz_name)}. Ask which one."
    for doc in gone:
        db[COLLECTION].delete_many({"_id": doc["_id"], "state": PENDING})
    _count(["reminder_cancelled"] * len(gone))
    left = [doc for doc in waiting if doc not in gone]
    return f"\n\nREMINDERS (done by code, just now): removed: {_listed(gone, now, tz_name)}." + (f" Still waiting: {_listed(left, now, tz_name)}." if left else " None are left waiting.") + " Say so."


def _set(db: Any, username: str, session_id: str, found: Dict[str, Any], tz_name: Optional[str], moment_now: datetime, worried: bool) -> str:
    """Sets what was read, or not, and says which, for the model writing the reply. Blocking."""
    if "why" not in found and worried:
        found["text"] = ""
    if "why" not in found and not add(db, username, session_id, found["at"], found["text"], moment_now):
        found = {**found, "why": TOO_MANY}
    others = " Only the first reminder in their message was handled: say so, and ask them to send each other one on its own." if found.get("more") else ""
    if "why" in found:
        _count(["reminder_not_set"])
        return (f"\n\nREMINDER NOT SET: they asked to be reminded, but {found['why']}. Nothing will be posted for this message, so do not say it will. "
                "Say so and ask for one time, such as 7:30 pm or in 20 minutes." + others)
    _count(["reminder_set"])
    about = f" saying “{found['text']}”" if found["text"] else ""
    return (f"\n\nREMINDER SET (done by code, just now): a message will be posted in this chat at {said_when(found['at'], moment_now, tz_name)}{about}. Tell them that time in your reply, "
            "so they can correct it. It shows in SAAPP only: no phone alarm or notification. Do not make a calendar event or a task for it unless they ask for one." + others)


def turn_line(db: Any, username: str, session_id: str, message: str, now: Optional[datetime] = None) -> str:
    """Sets, removes or lists what this message asks, and says what was done, for the model writing the reply. "" for every other message, and when anything fails. Blocking."""
    try:
        text = _plain(message)
        if not (_CANCEL.search(text) or _LIST.search(text) or _ASK.search(text)):
            return ""
        moment_now = now or datetime.now(timezone.utc)
        worried = detect_risk_language(message) != RISK_NONE          # then nothing is removed or read back, and a reminder keeps none of the words
        cancelling = None if worried else _cancel_request(text)
        done = _cancelled(db, username, cancelling, text, moment_now) if cancelling else ""
        tz_name = get_user_timezone(username)
        found = read(message, moment_now, tz_name)
        if found is None:
            if done or worried or not _LIST.search(text):
                return done
            waiting = pending(db, username)
            return f"\n\nREMINDERS WAITING: {_listed(waiting, moment_now, tz_name) if waiting else 'none'}. Answer from this."
        return done + _set(db, username, session_id, found, tz_name, moment_now, worried)
    except Exception as problem:
        logger.warning("[reminders] a request could not be handled (%s).", type(problem).__name__)
        return ""


# ---- a request the router reworded ----------------------------------------------------------------------------------------------------------------------
# The router's sentence is a model's, so before it is used the person's own words are checked: that they want something later, and that the sentence gives no time they did not.

# The declining or changing words have to be about the ping itself: "never" and "stop" often belong to the reason ("i never wake up on time, ping me at 7").
_DECLINES = re.compile(
    r"\b(?:don'?t|do not|no need(?: to| for)?|never|stop|no more)\b"
    r"(?: (?:need|want|you|to|have to|bother|keep|send|sending|set|setting|give|giving|me|a|an|the|any|another|that|this|my|more|mind|please|even))*"
    r" (?:(?:ping|message|remind|tell|nudge|wake|wish|text|pinging|messaging|reminding|telling|nudging|waking|texting) me|pings?|nudges?|reminders?|alarms?|shouts?|let me know|check(?:ing)? in (?:with|on) me)\b",
    re.IGNORECASE)
# "cancel that ping", "push that back to 8". After a plain request it is the reason for it ("ping me at 7 to cancel that subscription"), not a change.
_CHANGES = re.compile(r"\b(?:cancel|delete|remove|drop|scrap|turn off|stop|move|reschedule|push|change|snooze|postpone)\b"
                      r"(?:[^.!?,]{0,30}?\b(?:pings?|nudges?|reminders?|alarms?|shouts?)\b| (?:that|it|this)(?: one)?(?: back| up| to \d| until| at \d|\s*$))", re.IGNORECASE)
_PLAIN_ASK = re.compile(r"\b(?:(?:ping|message|tell|nudge|wake|wish|text) me|give me a (?:shout|ping|nudge|buzz|heads up)|(?:shoot|send|drop) me a (?:message|ping|nudge|note|line)|let me know|check in (?:with|on) me)\b", re.IGNORECASE)
_HOURS = "one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve"
# Something in their words that says when, or "later". Without it there is nothing to set and nothing to say: "thanks!", "let me know when you're done".
_TIME_SAID = re.compile(r"\d|\b(?:noon|midnight|today|tonight|tomorrow|morning|afternoon|evening|later|soon|shortly|in a (?:bit|while|few)|seconds?|secs?|minutes?|mins?|hours?|hrs?|"
                        + "|".join(_WEEKDAYS) + r")\b|\b(?:at|in|by|around) (?:" + _HOURS + r")\b", re.IGNORECASE)
_MEASURE = re.compile(r"\bwhen (?:it'?s|it is) \d+\s*(?:degrees?\b|percent\b|%|°)", re.IGNORECASE)          # "tell me when it's 5 degrees outside" waits on the weather
_WHEN_ITS = re.compile(r"\bwhen (?:it'?s|it is) (?=(?:\d{1,2}(?::\d\d)?\s?(?:am|pm)?|noon|midnight)\b)", re.IGNORECASE)          # "let me know when it's 5" comes back as "remind me when it's 5"


def _comparable(text: str) -> str:
    """The same time written one way, so two sentences can be compared."""
    text = re.sub(r"\b(?:tmr|tmrw|tmw|tomorow|tommorow|tommorrow)\b", "tomorrow", text.lower())
    text = re.sub(r"\b(?:half an hour|a half hour)\b", "30 minutes", text)
    text = re.sub(r"\b(?:an?|one) hour and a half\b", "90 minutes", text)
    text = re.sub(r"\b(?:an?) (?=(?:second|minute|min|hour|hr)\b)", "1 ", text)
    return re.sub(r":00\b", "", text.replace("forty five", "45"))


def _numbers_said(text: str) -> set:
    out = set()
    for digits in re.findall(r"\d+", text):
        out.update((int(digits[:-2]), int(digits[-2:])) if len(digits) in (3, 4) else (int(digits),))          # "730" is 7:30
    words = {**{word: value for word, value in _NUMBERS.items() if word not in ("a", "an")}, **{word: n for n, word in enumerate(_HOURS.split("|"), 1)}}
    return out | {words[word] for word in re.findall(r"[a-z]+", text) if word in words}


def _clashes(said: str, plain: str) -> bool:
    """Whether the reworded sentence changes their time: a number or unit that is not in their words, or a day or half of the day added or left out. Only a clash
    refuses, so a misspelled word ("90 mintues") still works."""
    said, plain = _comparable(said), _comparable(plain)
    if not _numbers_said(plain) <= _numbers_said(said):
        return True
    # "in 20 minutes" is the same whatever day it is said about, so only a clock time loses something when their day or "am" is left out.
    # Left out is judged from the start of the request's own clause: "tomorrow ping me at 7" names a day, "i have a meeting tomorrow, ping me at 8pm" and "good morning" do not.
    asked = _PLAIN_ASK.search(said)
    request = said[max(said.rfind(mark, 0, asked.start()) for mark in (".", "!", "?", ",", ";", " so ")) + 1:] if asked else said
    request = re.sub(r"\bgood (?:morning|afternoon|evening|night)\b", "", request)
    relative = bool(re.search(r"\bin (?:\d|\w+(?: \w+)? (?:seconds?|secs?|minutes?|mins?|hours?|hrs?)\b)", plain))
    for pattern in (r"\d\s?am\b|\bmorning\b", r"\d\s?pm\b|\b(?:afternoon|evening|night|tonight)\b"):
        written = bool(re.search(pattern, plain))
        if (written and not re.search(pattern, said)) or (not written and not relative and re.search(pattern, request)):
            return True
    days = r"\b(?:today|tonight|tomorrow|noon|midnight|" + "|".join(_WEEKDAYS) + r")\b"
    written = set(re.findall(days, plain))
    if written - set(re.findall(days, said)) or (not relative and set(re.findall(days, request)) - {"today", "tonight"} - written):
        return True
    units = [{word[0] for word in re.findall(r"\b(second|sec|minute|min|hour|hr)s?\b", text)} for text in (said, plain)]
    if units[0] and not units[1] <= units[0]:
        return True
    # "at 5" is not "in 5 minutes", nor the other way round.
    forms = [(bool(re.search(r"(?:\bat|@) ?\d", text)), bool(re.search(r"\bin \d", text))) for text in (said, plain)]
    return (forms[1][1] and forms[0][0] and not forms[0][1]) or (forms[1][0] and forms[0][1] and not forms[0][0])


def _changes(said: str) -> bool:
    found, asked = _CHANGES.search(said), _PLAIN_ASK.search(said)
    return bool(found) and (not asked or asked.start() > found.start())


def drop_words(username: str, message: str, db: Any = None, now: Optional[datetime] = None) -> None:
    """For a message the router reads as worrying where the word patterns did not: a reminder already set from it keeps no words. Never raises. Blocking."""
    try:
        if not _ASK.search(_plain(message)):
            return
        if db is None:
            from backend.utils.db_utils import get_db

            db = get_db()
        found = read(message, now or datetime.now(timezone.utc), get_user_timezone(username))
        if db is not None and found and found.get("text"):
            db[COLLECTION].update_many({"username": username, "text": found["text"]}, {"$set": {"text": ""}})
    except Exception as problem:
        logger.warning("[reminders] words could not be dropped (%s).", type(problem).__name__)


def from_reading(username: str, session_id: str, message: str, asked: Any, db: Any = None, now: Optional[datetime] = None, worried: bool = False) -> str:
    """For a request the patterns did not see ("wish me a happy new year in 90 min", a typo): the router writes it again as "remind me ...", keeping their time words, and
    that sentence is read like any other, so code still works out the time. `worried` keeps none of the words. "" when it is not used, and on any failure. Blocking."""
    try:
        said, plain = _plain(message), _plain(asked if isinstance(asked, str) else "").strip()[:500]
        # Words the patterns did read were left alone on purpose ("remind me what I said"), and anything for the calendar is the calendar tools' to do.
        if not _ASK.match(plain) or _ASK.search(said) or _CALENDAR_NAMED.search(said) or any(_EVENT.match(part) for part in _CLAUSE.split(said)):
            return ""
        if _DECLINES.search(said):
            return ""
        if _changes(said):
            return ("\n\nREMINDERS NOT CHANGED: this message did not set, move or remove one. If they want one removed or moved, ask which, and ask them to say "
                    "\"cancel my reminder\" and, for a new time, \"remind me at ...\".")
        if _REPEATS.search(said):
            return "\n\nREMINDER NOT SET: only one-off reminders can be set this way. For something on a repeat, point them to scheduled tasks on the Tasks page."
        if not _TIME_SAID.search(_comparable(said)) or _MEASURE.search(said):
            return ""
        plain = re.sub(r"\s*\bo'?clock\b", "", _WHEN_ITS.sub("at ", plain), flags=re.IGNORECASE)
        if _clashes(said, plain):
            plain = "remind me"          # a time they did not give: ask for one
        if db is None:
            from backend.utils.db_utils import get_db

            db = get_db()
        if db is None:
            return ""
        moment_now = now or datetime.now(timezone.utc)
        tz_name = get_user_timezone(username)
        found = read(plain, moment_now, tz_name)
        if found is None:
            return ""
        _count(["reminder_from_router"])
        return _set(db, username, session_id, found, tz_name, moment_now, worried or detect_risk_language(message) != RISK_NONE)
    except Exception as problem:
        logger.warning("[reminders] a reworded request could not be handled (%s).", type(problem).__name__)
        return ""
