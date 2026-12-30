"""Same-day follow-ups: once the time a person gave for a plan has passed, Sonic asks how it went.

The plans are the open loops (backend/utils/open_loops.py). The ordinary follow-up waits for the next day and for the opener's long spacing
(backend/utils/initiation.py). This one has a time to go on, so it waits an hour after that time, has its own daily limit, and needs only a few
minutes' quiet. It rides on the same opt-in ("Let Sonic start conversations"), the same safety quiet, and the same wording checks.

Every plan considered leaves a row in `user_follow_ups`: sent, or skipped and why. A row holds no words, only the plan's id and the reason.

Nothing runs in the background: this is asked for by the chat page, when a conversation is opened, when the tab comes back and now and then while it
is showing. A closed app gets nothing.
"""
import asyncio
import logging
import os
import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from backend.utils import initiation as ini
from backend.utils import open_loops as ol
from backend.utils.time_utils import local_now, sent_at, stamp

logger = logging.getLogger("SASS Logger")

COLLECTION = "user_follow_ups"
SENT, SKIPPED = "sent", "skipped"
DEFAULT_PER_DAY = 8
DEFAULT_DELAY_MINUTES = 60
MAX_LATE = timedelta(hours=24)            # after this the ordinary next-day follow-up takes over
MIN_PAUSE_SECONDS = 5 * 60                # not in the middle of an exchange
KEEP_DAYS = 90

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
    """One row per plan, state and reason, however often it is looked at. True when this is the first time."""
    _ensure_indexes(db)
    key = {"username": username, "loop_id": loop_id, "state": state, "reason": reason}
    if db[COLLECTION].find_one(key):
        db[COLLECTION].update_one(key, {"$set": {"last_at": now.isoformat()}})
        return False
    db[COLLECTION].insert_one({**key, "day": day, "first_at": now.isoformat(), "last_at": now.isoformat(),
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
    now: Optional[datetime] = None,
    db=None,
) -> Optional[Dict[str, Any]]:
    """Asks about one plan whose time has passed: appends the message to the conversation, saves it and returns it, or returns None.
    `blocked` is why nothing may be said at all ("reach_none", "low_power"), so it can be recorded. Never raises."""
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
        loops = await asyncio.to_thread(ol.list_loops, db, username)
        due = due_now(loops, moment, tz_name)
        if not due:
            return None                                   # the usual case: nothing else is read
        today = local_now(tz_name, moment).date().isoformat()
        first = due[0][0]["id"]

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
            await _skip(db, username, first, reason, moment, today)
            return None

        for loop, at in due:
            if already_mentioned(transcript, loop, at):
                await _skip(db, username, loop["id"], "already_mentioned", moment, today)
                continue
            return await _ask(db, username, session_id, key, transcript, loop, today, tz_name, invoke, save, busy, moment)
        return None
    except Exception:
        logger.warning("[follow ups] could not follow up.", exc_info=True)
        return None


async def _ask(db, username, session_id, key, transcript, loop, today, tz_name, invoke, save, busy, moment) -> Optional[Dict[str, Any]]:
    """Claims the plan (so two tabs cannot both ask), writes the question and saves it. The plan is given back if nothing was said."""
    if not await asyncio.to_thread(ol.claim_for_follow_up, db, username, loop["id"], moment):
        return None
    said = False
    try:
        length = len(transcript)
        written = await ini.write_opening(invoke, _anchor(loop), today, tz_name, moment)
        if busy(key) or len(transcript) != length:          # they wrote while it was being worded: not now
            await _skip(db, username, loop["id"], "turn_running", moment, today)
            return None
        from langchain_core.messages import AIMessage

        message = stamp(AIMessage(content=written["text"], additional_kwargs={ini.INITIATED_KEY: True, ini.KIND_KEY: "loop"}), moment)
        transcript.append(message)
        try:
            await asyncio.to_thread(save, username, session_id, transcript)
        except Exception:
            transcript.remove(message)
            raise
        said = True
    finally:
        if not said:
            await asyncio.to_thread(ol.set_status, db, username, loop["id"], ol.OPEN, moment)

    await asyncio.to_thread(note, db, username, loop["id"], SENT, "", moment, today)
    counts = {"follow_up_sent": 1, "initiation_offered": 1, "offer_made_kind_opener": 1}      # an opener too, so its reply rate stays a rate
    if written["fallback"]:
        counts["initiation_fallback"] = 1
    await asyncio.to_thread(_count, counts)
    return {"type": "ai", "content": written["text"], "sent_at": message.additional_kwargs.get("sent_at"), ini.INITIATED_KEY: True}
