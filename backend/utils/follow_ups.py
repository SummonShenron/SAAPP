"""Messages Sonic sends first about what the person has on the go, while the chat page is open or when it is next opened:

1. A same-day follow-up: once the time they gave for a plan has passed, how it went.
2. A check-in on a task they gave a stretch for ("apply for an AI job this week"): partway through, and again near the end.
3. A question from the reading shelf (backend/utils/shelf_question.py), once or twice a week, when nothing above is due.

The plans are the open loops (backend/utils/open_loops.py). The ordinary follow-up waits for the next day and for the opener's long spacing
(backend/utils/initiation.py). This one has a time to go on, so it waits an hour after that time, has its own daily limit, and needs only a few
minutes' quiet. It rides on the same opt-in ("Let Sonic start conversations"), the same safety quiet, and the same wording checks.

Every plan considered leaves a row in `user_follow_ups`: sent, or skipped and why. A row holds no words, only the plan's id and the reason.

Asked for by the chat page (when a conversation is opened, when the tab comes back and now and then while it is showing), and by the server on its
own every few minutes (backend/services/follow_up_schedule.py). What the server writes waits in the latest chat: an open page picks it up the next
time it asks (`hand_over`), and nothing reaches a closed app.
"""
import asyncio
import logging
import os
import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from backend.utils import initiation as ini
from backend.utils import open_loops as ol
from backend.utils import write_ups
from backend.utils import reading_shelf as shelf
from backend.utils import shelf_question
from backend.utils.time_utils import local_now, sent_at, stamp

logger = logging.getLogger("SASS Logger")

COLLECTION = "user_follow_ups"
SENT, SKIPPED = "sent", "skipped"
DEFAULT_PER_DAY = 8
DEFAULT_DELAY_MINUTES = 60
MAX_LATE = timedelta(hours=24)            # after this the ordinary next-day follow-up takes over
MIN_PAUSE_SECONDS = 5 * 60                # not in the middle of an exchange
KEEP_DAYS = 90
CHECK_FROM_HOUR = 10                      # a check-in or a shelf question is not the first thing after midnight
LOOKED = "looked"                         # the shelf was searched today, so it is not searched again (each search costs embedding calls)
UNSEEN = "unseen"                         # written by the server's own look and not yet handed to an open page
UNSEEN_DAYS = 2                           # after this the page has loaded it with the rest of the chat
# The server's own look writes nothing outside these hours on the person's clock: "how did it go?" dated in the middle of the night reads wrong in the morning.
AWAKE_FROM_HOUR = 8
AWAKE_UNTIL_HOUR = 22

_looking: set = set()                     # who something is being written for now: the page and the schedule must not both write


def claim(username: str) -> bool:
    """Takes the one turn to write for a person; False when someone has it. Give it back with `release`."""
    if username in _looking:
        return False
    _looking.add(username)
    return True


def release(username: str) -> None:
    _looking.discard(username)

_index_ready = False


def _number(name: str, default: int) -> int:
    try:
        return max(0, int(os.getenv(name, "") or default))
    except ValueError:
        return default


def per_day() -> int:
    """How many of these one person may get in a day (SAME_DAY_FOLLOW_UPS_PER_DAY; 0 turns them off)."""
    return _number("SAME_DAY_FOLLOW_UPS_PER_DAY", DEFAULT_PER_DAY)


def delay() -> timedelta:
    """How long after the plan's time Sonic asks (SAME_DAY_FOLLOW_UP_DELAY_MINUTES)."""
    return timedelta(minutes=_number("SAME_DAY_FOLLOW_UP_DELAY_MINUTES", DEFAULT_DELAY_MINUTES))


# ---------------------------------------------------------------------------------------------------------------
# When a plan's time was
# ---------------------------------------------------------------------------------------------------------------

_BARE_HOUR_RE = re.compile(r"^(\d{1,2})(?::(\d{2}))?$")


def _unsettled_clock(said: Any, due: date, created: Optional[datetime]) -> Optional[Tuple[int, int]]:
    """The likelier reading of an hour given without am or pm. 1 to 7 is the afternoon or evening. 8 to 11 is the morning, unless they
    mentioned it on the day itself after that hour had already gone by. 12 is noon."""
    match = _BARE_HOUR_RE.match(str(said or "").strip())
    if not match:
        return None
    hour, minute = int(match.group(1)), int(match.group(2) or 0)
    if not 1 <= hour <= 12 or minute > 59:
        return None
    if hour == 12:
        return 12, minute
    if hour >= 8 and not (created and created.date() == due and (created.hour, created.minute) >= (hour, minute)):
        return hour, minute
    return hour + 12, minute


def plan_time(loop: Dict[str, Any], tz) -> Optional[datetime]:
    """When the thing was due to happen, on their clock, or None when they never gave a time."""
    field = (loop.get("fields") or {}).get("time")
    if not field:
        return None
    try:
        due = date.fromisoformat(str(loop.get("due_date")))
    except ValueError:
        return None
    value = field.get("value")
    if value:
        try:
            hour, minute = (int(part) for part in str(value).split(":"))
            clock = time(hour, minute)
        except ValueError:
            return None
    else:
        created = ini._parse(loop.get("created_at"))
        reading = _unsettled_clock(field.get("said"), due, created.astimezone(tz) if created else None)
        if reading is None:
            return None
        clock = time(*reading)
    return datetime.combine(due, clock, tzinfo=tz)


def due_now(loops: List[Dict[str, Any]], now: datetime, tz_name: Optional[str]) -> List[Tuple[Dict[str, Any], datetime]]:
    """Open plans whose time passed long enough ago to ask about and not too long ago, the latest first."""
    tz = local_now(tz_name, now).tzinfo
    wait = delay()
    found = []
    for loop in loops:
        if loop.get("status") != ol.OPEN:
            continue
        at = plan_time(loop, tz)
        if at is not None and at + wait <= now <= at + MAX_LATE:
            found.append((loop, at))
    return sorted(found, key=lambda pair: pair[1], reverse=True)


# ---------------------------------------------------------------------------------------------------------------
# Tasks with a stretch: when to check in
# ---------------------------------------------------------------------------------------------------------------

def check_days(created: date, due: date) -> List[date]:
    """The days to ask on: halfway through the stretch, and the day before its end when there is room. A stretch of under two days gets none (the ordinary follow-up covers it)."""
    span = (due - created).days
    if span < 2:
        return []
    days = {created + timedelta(days=(span + 1) // 2)}
    if span >= 4:
        days.add(due - timedelta(days=1))
    return sorted(days)


def check_in_due(loops: List[Dict[str, Any]], now: datetime, tz_name: Optional[str]) -> List[Dict[str, Any]]:
    """Open tasks with a check day that has come and not been asked about since. A day that was missed (the page was closed) is made up once, not once per missed day."""
    local = local_now(tz_name, now)
    if local.hour < CHECK_FROM_HOUR:
        return []
    today = local.date()
    found = []
    for loop in loops:
        if loop.get("status") != ol.OPEN or loop.get("kind") != ol.TASK:
            continue
        created = ini._parse(loop.get("created_at"))
        try:
            due = date.fromisoformat(str(loop.get("due_date")))
        except ValueError:
            continue
        if created is None or today > due:
            continue
        come = [day for day in check_days(created.astimezone(local.tzinfo).date(), due) if day <= today]
        if come and str(loop.get("last_check_day") or "") < come[-1].isoformat():
            found.append(loop)
    return sorted(found, key=lambda loop: loop.get("due_date", ""))


# ---------------------------------------------------------------------------------------------------------------
# Whether they have already brought it up
# ---------------------------------------------------------------------------------------------------------------

_GENERIC = frozenset({"first", "next", "new", "big", "going", "upcoming", "giving", "attending", "the", "and", "for", "with", "has", "have", "their"})


def _words(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9']+", (text or "").lower()) if len(w) > 2 and w not in _GENERIC}


def already_mentioned(transcript: List[Any], loop: Dict[str, Any], at: datetime) -> bool:
    """Whether a message of theirs since the plan's time speaks of it: its own words, who it was with, or where. Asking then would be asking about something they just said."""
    fields = loop.get("fields") or {}
    wanted = _words(" ".join([loop.get("text", "")] + [str((fields.get(k) or {}).get("value", "")) for k in ("with", "where")]))
    for message in transcript:
        if ini._type_of(message) != "human":
            continue
        when = sent_at(message)
        if when is not None and when >= at and wanted & _words(str(getattr(message, "content", ""))):
            return True
    return False


# ---------------------------------------------------------------------------------------------------------------
# The record
# ---------------------------------------------------------------------------------------------------------------

def _ensure_indexes(db) -> None:
    global _index_ready
    if _index_ready:
        return
    try:
        db[COLLECTION].create_index("expires_at", expireAfterSeconds=0)
        db[COLLECTION].create_index([("username", 1), ("day", 1)])
        _index_ready = True
    except Exception:
        logger.warning("[follow ups] could not create the indexes.", exc_info=True)


def note(db, username: str, loop_id: str, state: str, reason: str, now: datetime, day: str) -> bool:
    """One row per plan, state, reason and day, however often it is looked at. True when this is the first time."""
    _ensure_indexes(db)
    key = {"username": username, "loop_id": loop_id, "state": state, "reason": reason, "day": day}
    if db[COLLECTION].find_one(key):
        db[COLLECTION].update_one(key, {"$set": {"last_at": now.isoformat()}})
        return False
    db[COLLECTION].insert_one({**key, "first_at": now.isoformat(), "last_at": now.isoformat(),
                               "expires_at": now + timedelta(days=KEEP_DAYS)})
    return True


def sent_today(db, username: str, day: str) -> int:
    return len(list(db[COLLECTION].find({"username": username, "state": SENT, "day": day})))


def _count(counts: Dict[str, int]) -> None:
    from backend.utils.self_counters import record_turn_counts

    record_turn_counts(counts)


async def _skip(db, username: str, loop_id: str, reason: str, now: datetime, day: str) -> None:
    if await asyncio.to_thread(note, db, username, loop_id, SKIPPED, reason, now, day):
        from backend.utils.self_counters import tally

        counts: Dict[str, int] = {}
        tally(counts, "follow_up_skipped", reason)
        await asyncio.to_thread(_count, counts)


# ---------------------------------------------------------------------------------------------------------------
# The decision
# ---------------------------------------------------------------------------------------------------------------

def _anchor(loop: Dict[str, Any]) -> Dict[str, Any]:
    fields = loop.get("fields") or {}
    anchor = {"kind": "loop", "id": loop["id"], "text": loop["text"], "due_date": loop["due_date"]}
    if loop.get("kind") == ol.TASK:
        anchor["task"] = True
    for key in ("with", "where"):
        if (fields.get(key) or {}).get("value"):
            anchor[key] = fields[key]["value"]
    return anchor


async def maybe_follow_up(
    username: str,
    session_id: str,
    load_transcript: Callable[[], Awaitable[List[Any]]],
    *,
    tz_name: Optional[str],
    invoke: Callable[[str], Awaitable[Any]],
    save: Callable[[str, str, list], Any],
    busy: Callable[[str], bool] = lambda key: False,
    blocked: Optional[str] = None,
    profile: Optional[Dict[str, Any]] = None,
    embed: Optional[Callable[[str], Optional[List[float]]]] = None,
    now: Optional[datetime] = None,
    db=None,
    from_schedule: bool = False,
    claimed: bool = False,
) -> Optional[Dict[str, Any]]:
    """Sends at most one message: about a plan whose time has passed, else a task due for a check-in, else a write-up made and not yet mentioned,
    else (now and then) a piece from the reading shelf. Appends it to the conversation, saves and returns it, or returns None. `blocked` is why nothing may be said at all
    ("reach_none", "low_power"), so it can be recorded. `from_schedule`: no page asked, so the message is noted for the next page that does. `claimed`: the caller already holds `claim` for them. Never raises."""
    if not claimed and not claim(username):
        return None                                       # one look at a time for a person
    try:
        limit = per_day()
        if not limit or not ol.open_loops_enabled() or not ini.proactive_opening_enabled():
            return None
        if db is None:
            from backend.utils.db_utils import get_db

            db = get_db()
        if db is None:
            return None
        moment = now or datetime.now(timezone.utc)
        local = local_now(tz_name, moment)
        today = local.date().isoformat()
        loops = await asyncio.to_thread(ol.list_loops, db, username)
        start_of_day = local.replace(hour=0, minute=0, second=0, microsecond=0)
        candidates = [(loop, at, False) for loop, at in due_now(loops, moment, tz_name)]
        asking = {loop["id"] for loop, _, _ in candidates}
        candidates += [(loop, start_of_day, True) for loop in check_in_due(loops, moment, tz_name) if loop["id"] not in asking]
        write_up = await asyncio.to_thread(write_ups.untold, db, username)
        look_at_shelf = False
        if not candidates and not write_up and embed and not blocked and local.hour >= CHECK_FROM_HOUR:
            look_at_shelf = await asyncio.to_thread(_shelf_may_look, db, username, today, moment)
        if not candidates and not write_up and not look_at_shelf:
            return None                                   # the usual case: nothing else is read

        state = await asyncio.to_thread(ini.load_state, db, username)
        reason = blocked
        if not reason and state["quiet_until"] and moment < state["quiet_until"]:
            reason = "recent_risk"
        if not reason and await asyncio.to_thread(sent_today, db, username, today) >= limit:
            reason = "cap"
        key = f"{username}::{session_id}"
        if not reason and busy(key):
            reason = "turn_running"
        transcript: List[Any] = []
        if not reason:
            transcript = await load_transcript()
            reason = ini.thread_refusal(transcript, moment, min_pause=MIN_PAUSE_SECONDS)
        if reason:
            if candidates:                                # a shelf question held back is not worth a line in the record
                await _skip(db, username, candidates[0][0]["id"], reason, moment, today)
            return None

        for loop, since, check_in in candidates:
            if already_mentioned(transcript, loop, since):
                await _skip(db, username, loop["id"], "already_mentioned", moment, today)
                continue
            sent = await _ask(db, username, session_id, key, load_transcript, transcript, loop, check_in, today, tz_name, invoke, save, busy, moment)
            return await _written(db, username, session_id, sent, moment, from_schedule)
        if write_up:
            from backend.services import write_up_service

            if await asyncio.to_thread(write_up_service.still_current, db, username, write_up, today, moment):
                sent = await _about_write_up(db, username, session_id, key, load_transcript, transcript, write_up, today, save, busy, moment)
                return await _written(db, username, session_id, sent, moment, from_schedule)
            # The topic has gone quiet or been settled since it was written: it stays on the Tasks page and is not brought up.
            await _record((write_ups.mark_told, db, username, write_up["id"]))
            await _skip(db, username, f"writeup:{write_up['id']}", "stale", moment, today)
        if look_at_shelf:
            sent = await _from_the_shelf(db, username, session_id, key, load_transcript, transcript, today, profile, embed, save, busy, moment)
            return await _written(db, username, session_id, sent, moment, from_schedule)
        return None
    except Exception:
        logger.warning("[follow ups] could not follow up.", exc_info=True)
        return None
    finally:
        if not claimed:
            release(username)


def anything_to_consider(db, username: str, tz_name: Optional[str], now: datetime, can_embed: bool = True) -> bool:
    """Whether a look could send anything, asked before the chat is read. Blocking."""
    loops = ol.list_loops(db, username)
    if due_now(loops, now, tz_name) or check_in_due(loops, now, tz_name) or write_ups.untold(db, username):
        return True
    local = local_now(tz_name, now)
    return bool(can_embed and local.hour >= CHECK_FROM_HOUR and _shelf_may_look(db, username, local.date().isoformat(), now))


# ---------------------------------------------------------------------------------------------------------------
# What the server wrote, given to the page
# ---------------------------------------------------------------------------------------------------------------

def _leave_for_page(db, username: str, session_id: str, sent_at_text: str, now: datetime) -> None:
    db[COLLECTION].insert_one({"username": username, "state": UNSEEN, "session_id": session_id, "sent_at": sent_at_text,
                               "expires_at": now + timedelta(days=UNSEEN_DAYS)})


async def _written(db, username, session_id, sent, moment, from_schedule) -> Optional[Dict[str, Any]]:
    if sent and from_schedule:
        await _record((_leave_for_page, db, username, session_id, sent["sent_at"], moment), (_count, {"follow_up_scheduled_sent": 1}))
    return sent


async def hand_over(username: str, session_id: str, load_transcript: Callable[[], Awaitable[List[Any]]], db=None) -> Optional[Dict[str, Any]]:
    """A message the server wrote into this chat that no page has been given yet, or None. The chat is read only when there is one. Never raises."""
    try:
        if db is None:
            from backend.utils.db_utils import get_db

            db = get_db()
        if db is None:
            return None
        row = await asyncio.to_thread(db[COLLECTION].find_one, {"username": username, "state": UNSEEN, "session_id": session_id})
        if not row:
            return None
        transcript = await load_transcript()
        if not (await asyncio.to_thread(db[COLLECTION].delete_one, {"_id": row["_id"]})).deleted_count:
            return None                                   # another request took it between the two
        for message in reversed(transcript):
            extra = getattr(message, "additional_kwargs", None) or {}
            if extra.get(ini.INITIATED_KEY) and extra.get("sent_at") == row.get("sent_at"):
                await asyncio.to_thread(_count, {"follow_up_handed_over": 1})
                return {"type": "ai", "content": message.content, "sent_at": row["sent_at"], ini.INITIATED_KEY: True}
        return None                                       # the chat was cleared since
    except Exception:
        logger.warning("[follow ups] could not hand a message to the page.", exc_info=True)
        return None


# ---------------------------------------------------------------------------------------------------------------
# What the person can read: the Memory page
# ---------------------------------------------------------------------------------------------------------------

_WHY = {
    "already_waiting": "the last message was still unanswered",
    "recent_activity": "you were in the middle of chatting",
    "turn_running": "a reply was being written",
    "cap": "the day's limit was reached",
    "recent_risk": "a quiet spell",
    "low_power": "Sonic was in low-power mode",
    "reach_none": "reaching out is turned off",
    "already_mentioned": "you had already brought it up",
    "stale": "its topic was no longer current",
    "new_thread": "the chat was empty",
    "unknown_gap": "the chat's last message had no time on it",
}


def _day_words(day: date, today: date) -> str:
    return "today" if day == today else f"{day.strftime('%a, %b')} {day.day}"


def _next_look(loop: Dict[str, Any], now: datetime, tz_name: Optional[str]) -> str:
    local = local_now(tz_name, now)
    today = local.date()
    try:
        due = date.fromisoformat(str(loop.get("due_date")))
    except ValueError:
        return ""
    created = ini._parse(loop.get("created_at"))
    if loop.get("kind") == ol.TASK and created and today <= due:
        waiting = [day for day in check_days(created.astimezone(local.tzinfo).date(), due) if str(loop.get("last_check_day") or "") < day.isoformat()]
        if waiting:
            return f"Checks in {_day_words(max(waiting[0], today), today)}"
    at = plan_time(loop, local.tzinfo)
    if at is not None and at + delay() > now:
        ask_at = at + delay()
        sooner = ""
        if not AWAKE_FROM_HOUR <= ask_at.hour < AWAKE_UNTIL_HOUR:          # an open chat can still be asked then; the server waits for morning
            morning = ask_at + timedelta(days=1) if ask_at.hour >= AWAKE_UNTIL_HOUR else ask_at
            ask_at, sooner = morning.replace(hour=AWAKE_FROM_HOUR, minute=0, second=0, microsecond=0), ", or sooner with the chat open"
        return f"May ask how it went {_day_words(ask_at.date(), today)} around {ask_at.strftime('%I:%M %p').lstrip('0')}{sooner}"
    return f"May ask how it went after {_day_words(due, today)}" if due >= today else ""


def _last_decision(rows: List[Dict[str, Any]], today: date) -> str:
    decided = [row for row in rows if row.get("state") in (SENT, SKIPPED)]
    if not decided:
        return ""
    row = max(decided, key=lambda one: str(one.get("last_at", "")))
    try:
        day = _day_words(date.fromisoformat(str(row.get("day"))), today)
    except ValueError:
        return ""
    if row["state"] == SENT:
        return f"Asked {day}"
    return f"Held back {day}: {_WHY.get(row.get('reason'), 'not the moment')}"


def page_list(db, username: str, now: datetime, tz_name: Optional[str]) -> List[Dict[str, Any]]:
    """The Memory page's plans, each with when Sonic will look at it next and what it last decided, in words. Nothing about that when Message First is off. Blocking."""
    docs = ol.list_loops(db, username, (ol.OPEN, ol.CANCELLED))
    on = ini.load_state(db, username)["enabled"] and per_day() > 0 and ini.proactive_opening_enabled()
    rows = list(db[COLLECTION].find({"username": username})) if on else []
    today = local_now(tz_name, now).date()
    listed = []
    for doc in docs:
        view = ol.public_view(doc)
        view["follow_up"] = None
        if on and doc.get("status") == ol.OPEN:
            view["follow_up"] = {"next": _next_look(doc, now, tz_name), "last": _last_decision([row for row in rows if row.get("loop_id") == doc.get("id")], today)}
        listed.append(view)
    return listed


def upcoming_for_page(username: str) -> List[Dict[str, Any]]:
    """`page_list` for the endpoint (a database and a clock of its own). Blocking."""
    from backend.utils.db_utils import get_db
    from backend.utils.user_settings_utils import get_user_timezone

    db = get_db()
    return page_list(db, username, datetime.now(timezone.utc), get_user_timezone(username)) if db is not None else []


def _shelf_may_look(db, username: str, today: str, now: datetime) -> bool:
    """Cheap checks before anything is embedded: not already searched today, and the week's shelf questions are not used up."""
    if not shelf.shelf_enabled() or db[COLLECTION].find_one({"username": username, "loop_id": "shelf", "state": LOOKED, "day": today}):
        return False
    return shelf_question.spaced_out(shelf_question.sent_days(db, COLLECTION, username, now), today)


async def _say(username, session_id, key, load, transcript, content, marks, length, save, busy, moment) -> Optional[Dict[str, Any]]:
    """Appends and saves one message, unless they wrote, or deleted or cleared the conversation, while it was being put together. Raises if it cannot be saved,
    leaving the thread as it was."""
    # Asked for again: a deleted or cleared conversation is no longer the one held here, and saving this one would bring it back.
    if await load() is not transcript or busy(key) or len(transcript) != length:
        return None
    from langchain_core.messages import AIMessage

    message = stamp(AIMessage(content=content, additional_kwargs={ini.INITIATED_KEY: True, **marks}), moment)
    transcript.append(message)
    try:
        await asyncio.to_thread(save, username, session_id, transcript)
    except Exception:
        transcript.remove(message)
        raise
    return {"type": "ai", "content": content, "sent_at": message.additional_kwargs.get("sent_at"), ini.INITIATED_KEY: True}


async def _record(*steps) -> None:
    """What is written down once a message is saved. A failure here must not hide the message from the page, so each step stands alone."""
    for step, *args in steps:
        try:
            await asyncio.to_thread(step, *args)
        except Exception:
            logger.warning("[follow ups] could not record a sent message.", exc_info=True)


async def _ask(db, username, session_id, key, load, transcript, loop, check_in, today, tz_name, invoke, save, busy, moment) -> Optional[Dict[str, Any]]:
    """Claims the plan (so two tabs cannot both ask), writes the question and saves it. The claim is given back if nothing was said."""
    if check_in:                                          # the task stays open: it is not over
        claimed = await asyncio.to_thread(ol.claim_check_in, db, username, loop["id"], today)
    else:
        claimed = await asyncio.to_thread(ol.claim_for_follow_up, db, username, loop["id"], moment)
    if not claimed:
        return None
    sent = None
    try:
        length = len(transcript)
        anchor = _anchor(loop)
        if check_in:
            anchor.update({"check_in": True, "asked_before": bool(loop.get("last_check_day"))})
        written = await ini.write_opening(invoke, anchor, today, tz_name, moment)
        sent = await _say(username, session_id, key, load, transcript, written["text"], {ini.KIND_KEY: "loop"}, length, save, busy, moment)
        if sent is None:
            await _skip(db, username, loop["id"], "turn_running", moment, today)
            return None
    finally:
        if sent is None:
            if check_in:
                await asyncio.to_thread(ol.release_check_in, db, username, loop["id"], loop.get("last_check_day"))
            else:
                await asyncio.to_thread(ol.set_status, db, username, loop["id"], ol.OPEN, moment)

    counts = {"follow_up_sent": 1, "initiation_offered": 1, "offer_made_kind_opener": 1}      # an opener too, so its reply rate stays a rate
    if check_in:
        counts["follow_up_check_in_sent"] = 1
    if written["fallback"]:
        counts["initiation_fallback"] = 1
    await _record((note, db, username, loop["id"], SENT, "", moment, today), (_count, counts))
    return sent


def write_up_message(doc: Dict[str, Any]) -> str:
    """Fixed words around theirs and the title: nothing from the web goes into the chat. Only words they typed are called something they mentioned."""
    opening = f'You mentioned "{doc["quote"]}", so I looked into it.' if doc.get("source") == write_ups.SAID else "I looked into something from your saved plans and goals."
    return f'{opening} There is a short write-up, "{doc["title"]}", on the Tasks page.'


async def _about_write_up(db, username, session_id, key, load, transcript, doc, today, save, busy, moment) -> Optional[Dict[str, Any]]:
    marks = {ini.KIND_KEY: "write_up", write_ups.REPLY_MARK: doc["id"]}
    sent = await _say(username, session_id, key, load, transcript, write_up_message(doc), marks, len(transcript), save, busy, moment)
    if sent is None:
        return None
    await _record((write_ups.mark_told, db, username, doc["id"]),
                  (note, db, username, f"writeup:{doc['id']}", SENT, "", moment, today),
                  (_count, {"follow_up_sent": 1, "follow_up_write_up_sent": 1, "initiation_offered": 1, "offer_made_kind_opener": 1}))
    return sent


async def _from_the_shelf(db, username, session_id, key, load, transcript, today, profile, embed, save, busy, moment) -> Optional[Dict[str, Any]]:
    await asyncio.to_thread(note, db, username, "shelf", LOOKED, "", moment, today)
    length = len(transcript)
    found = await asyncio.to_thread(shelf_question.find, db, username, today, profile, embed, moment)
    if not found:
        await _skip(db, username, "shelf", "no_shelf_match", moment, today)
        return None
    sent = await _say(username, session_id, key, load, transcript, shelf_question.message(found),
                      {ini.KIND_KEY: "shelf", shelf.SHELF_MARK: True}, length, save, busy, moment)
    if sent is None:
        return None
    await _record((shelf.mark_offered, db, username, found["item"]["_id"], moment),      # never the same piece twice, here or in a reply
                  (note, db, username, "shelf", SENT, "", moment, today),
                  (_count, {"follow_up_sent": 1, "follow_up_shelf_sent": 1, "initiation_offered": 1, "offer_made_kind_opener": 1}))
    return sent
