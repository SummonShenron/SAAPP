"""Sonic looking on its own, with the chat closed: the second stage of the follow-ups (backend/utils/follow_ups.py).

Every few minutes the server looks, for each person who switched "Let Sonic start conversations" on, whether anything is due. Only code decides
that. When something is, it goes through the same request the chat page makes (backend/utils/initiation.py `open_for_request`), so it has the
same gates, and the message is written into their latest chat. An open page picks it up the next time it looks; nothing reaches a closed app, so
otherwise it is waiting when they open it.

Runs on the deployed server only (FOLLOW_UP_SCHEDULE=true or false says otherwise): a server on someone's computer shares the database, and
would write a second one. No words are logged.
"""
import asyncio
import logging
import os
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, List, Optional

from backend.services.local_workspace import is_guest_username
from backend.utils import follow_ups, initiation, llm_turns, open_loops, user_usage
from backend.utils.app_utils import list_user_conversation_summaries
from backend.utils.time_utils import local_now
from backend.utils.user_settings_utils import get_user_timezone

logger = logging.getLogger("SASS Logger")

EVERY_SECONDS = 5 * 60
FIRST_DELAY_SECONDS = 90.0
# Nothing is written on their clock outside these hours: "how did it go?" dated in the middle of the night reads wrong in the morning.
AWAKE_FROM_HOUR = 8
AWAKE_UNTIL_HOUR = 22

# (username, session_id, now) -> the message that was written, or None
Ask = Callable[[str, str, datetime], Awaitable[Any]]
# (db, username, now): the once-a-day look for something to write up (backend/services/write_up_service.py)
Write = Callable[[Any, str, datetime], Awaitable[Any]]


def runs_here() -> bool:
    chosen = os.getenv("FOLLOW_UP_SCHEDULE", "").strip().lower()
    if chosen in ("true", "1", "yes", "on"):
        return True
    if chosen in ("false", "0", "no", "off"):
        return False
    return bool(os.getenv("RENDER") or os.getenv("RENDER_GIT_COMMIT"))


def switched_on(db: Any) -> List[str]:
    """Who has Message First on. Blocking."""
    rows = db[initiation.SETTINGS_COLLECTION].find({"proactive_opening": True}, {"_id": 0, "username": 1})
    return [str(row["username"]) for row in rows if row.get("username") and not is_guest_username(str(row["username"]))]


def latest_chat(username: str) -> str:
    """The chat they used last, or "" when there is none. Blocking."""
    chats = list_user_conversation_summaries(username)
    return str(chats[0]["session_id"]) if chats else ""


async def look(db: Any, username: str, ask: Ask, now: datetime, can_embed: bool = True) -> bool:
    """One look for one person. True when a message was written."""
    tz_name = await asyncio.to_thread(get_user_timezone, username)
    if not AWAKE_FROM_HOUR <= local_now(tz_name, now).hour < AWAKE_UNTIL_HOUR:
        return False
    # The cheap question first: nothing else, the chat included, is read unless something is due.
    if not await asyncio.to_thread(follow_ups.anything_to_consider, db, username, tz_name, now, can_embed):
        return False
    session_id = await asyncio.to_thread(latest_chat, username)
    if not session_id:
        return False
    turn = llm_turns.begin(username)
    try:
        return bool(await ask(username, session_id, now))
    finally:
        turn.done = True                                 # not a chat turn in the day's counts; its cost is still the person's
        await asyncio.to_thread(user_usage.add, username, turn.input + turn.output, turn.calls, None, turn.cost_micro)


async def pass_once(db: Any, ask: Ask, now: Optional[datetime] = None, can_embed: bool = True, write: Optional[Write] = None) -> int:
    """One look for everyone who has it on. How many messages were written."""
    if not initiation.proactive_opening_enabled():
        return 0
    asking = bool(follow_ups.per_day() and open_loops.open_loops_enabled())
    written = 0
    for username in await asyncio.to_thread(switched_on, db):
        try:
            moment = now or datetime.now(timezone.utc)
            if write:                                    # first, so what it makes can be mentioned in the same pass
                await write(db, username, moment)
            if asking:
                written += await look(db, username, ask, moment, can_embed)
        except Exception as problem:
            logger.warning("[follow ups] a scheduled look failed (%s).", type(problem).__name__)
    return written


async def run_schedule(get_db: Callable[[], Any], ask: Ask, write: Optional[Write] = None) -> None:
    if not runs_here():
        return
    await asyncio.sleep(FIRST_DELAY_SECONDS)
    while True:
        try:
            db = await asyncio.to_thread(get_db)
            if db is not None:
                await pass_once(db, ask, write=write)
        except Exception as problem:
            logger.warning("[follow ups] the schedule could not look (%s).", type(problem).__name__)
        await asyncio.sleep(EVERY_SECONDS)
