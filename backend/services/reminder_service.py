"""Posting a reminder in the chat when its time comes (backend/utils/reminders.py).

An open chat page asks every half minute and the message is written into the chat it has open. With no page asking, the server writes it into the chat the reminder was set in, after a short wait,
and the page is handed it the next time it asks. A reminder is claimed before it is written, so it is posted once. No words are logged.
"""
import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

from backend.services import follow_up_schedule
from backend.utils import initiation, reminders
from backend.utils.app_utils import list_user_conversation_summaries
from backend.utils.time_utils import local_now, stamp
from backend.utils.user_settings_utils import get_user_timezone

logger = logging.getLogger("SASS Logger")

EVERY_SECONDS = 30
FIRST_DELAY_SECONDS = 60
PAGE_FIRST = timedelta(seconds=90)          # how long an open page has to ask before the server writes it unasked
KIND = "reminder"

_index_ready = False


def message_for(doc: Dict[str, Any], now: datetime, tz_name: Optional[str], quiet: bool = False) -> str:
    """What is posted. `quiet` (a safety context): their words are not said back."""
    at = reminders.moment(doc)
    clock = local_now(tz_name, at).strftime("%I:%M %p").lstrip("0")
    words = "" if quiet else doc.get("text") or ""
    about = f"Here's your reminder: “{words}”" if words else "This is the reminder you asked for."
    if now - at > reminders.LATE_AFTER:
        day = "" if local_now(tz_name, at).date() == local_now(tz_name, now).date() else f" {local_now(tz_name, at):%A}"
        return f"This is late, it was for {clock}{day}. {about}"
    return f"Hey, it's {clock}. {about}"


def _claim(db: Any, doc: Dict[str, Any]) -> bool:
    return bool(db[reminders.COLLECTION].update_one({"_id": doc["_id"], "state": reminders.PENDING}, {"$set": {"state": reminders.SENDING}}).modified_count)


def _finish(db: Any, doc: Dict[str, Any], session_id: str, sent_at: str, text: str, seen: bool, now: datetime) -> None:
    global _index_ready
    if not _index_ready:
        db[reminders.COLLECTION].create_index("expires_at", expireAfterSeconds=0)
        _index_ready = True
    db[reminders.COLLECTION].update_one({"_id": doc["_id"]}, {"$set": {"state": reminders.SENT, "sent_at": sent_at, "sent_session": session_id, "message": text, "seen": seen,
                                                                       "expires_at": now + reminders.KEPT_AFTER_SENT}})


def _as_page(text: str, sent_at: str) -> Dict[str, Any]:
    return {"type": "ai", "content": text, "sent_at": sent_at}


async def _post(db: Any, username: str, session_id: str, doc: Dict[str, Any], chat_sessions: Dict[str, Any], *, load: Callable, sync: Callable, save: Callable, busy: Callable,
                now: datetime, seen: bool) -> Optional[Dict[str, Any]]:
    """Writes one due reminder into the chat. None when a reply is being written or someone else has it; the reminder then waits for the next look."""
    from langchain_core.messages import AIMessage

    key = f"{username}::{session_id}"
    if busy(key) or not await asyncio.to_thread(_claim, db, doc):
        return None
    try:
        tz_name = await asyncio.to_thread(get_user_timezone, username)
        state = await asyncio.to_thread(initiation.load_state, db, username)
        text = message_for(doc, now, tz_name, quiet=bool(state["quiet_until"] and now < state["quiet_until"]))
        if key not in chat_sessions:
            chat_sessions[key] = await asyncio.to_thread(load, username, session_id)
        else:
            await asyncio.to_thread(sync, username, session_id, chat_sessions[key])
        transcript: List[Any] = chat_sessions[key]
        if busy(key):
            await asyncio.to_thread(db[reminders.COLLECTION].update_one, {"_id": doc["_id"]}, {"$set": {"state": reminders.PENDING}})
            return None
        message = stamp(AIMessage(content=text, additional_kwargs={initiation.KIND_KEY: KIND}), now)
        transcript.append(message)
        try:
            await asyncio.to_thread(save, username, session_id, transcript)
        except Exception:
            transcript.remove(message)
            raise
    except Exception:
        await asyncio.to_thread(db[reminders.COLLECTION].update_one, {"_id": doc["_id"]}, {"$set": {"state": reminders.PENDING}})
        raise
    sent_at = message.additional_kwargs["sent_at"]
    await asyncio.to_thread(_finish, db, doc, session_id, sent_at, text, seen, now)
    await asyncio.to_thread(reminders._count, ["reminder_sent"] + (["reminder_sent_late"] if now - reminders.moment(doc) > reminders.LATE_AFTER else []))
    return _as_page(text, sent_at)


async def for_page(db: Any, username: str, session_id: str, chat_sessions: Dict[str, Any], *, load: Callable, sync: Callable, save: Callable, busy: Callable,
                   now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """What an open page is given for this chat, one at a time: a reminder the server wrote here that no page has had, else one that is due now. Never raises."""
    try:
        moment = now or datetime.now(timezone.utc)
        if db is None or not session_id:
            return None
        for doc in await asyncio.to_thread(lambda: list(db[reminders.COLLECTION].find({"username": username, "state": reminders.SENT, "sent_session": session_id, "seen": False}))):
            await asyncio.to_thread(db[reminders.COLLECTION].update_one, {"_id": doc["_id"]}, {"$set": {"seen": True}})
            return _as_page(doc["message"], doc["sent_at"])
        for doc in await asyncio.to_thread(reminders.pending, db, username):
            if reminders.moment(doc) <= moment:
                return await _post(db, username, session_id, doc, chat_sessions, load=load, sync=sync, save=save, busy=busy, now=moment, seen=True)
        return None
    except Exception as problem:
        logger.warning("[reminders] could not give a page its reminder (%s).", type(problem).__name__)
        return None


def _chat_for(username: str, session_id: str) -> str:
    """The chat the reminder was set in, or the one used last when that is gone."""
    known = [str(chat["session_id"]) for chat in list_user_conversation_summaries(username)]
    return session_id if session_id in known or not known else known[0]


async def pass_once(db: Any, chat_sessions: Dict[str, Any], *, load: Callable, sync: Callable, save: Callable, busy: Callable, now: Optional[datetime] = None) -> int:
    """Writes what is due and no page has asked for. How many were posted."""
    moment = now or datetime.now(timezone.utc)
    posted = 0
    for doc in await asyncio.to_thread(lambda: list(db[reminders.COLLECTION].find({"state": reminders.PENDING}))):
        if reminders.moment(doc) + PAGE_FIRST > moment:
            continue
        try:
            session_id = await asyncio.to_thread(_chat_for, doc["username"], doc["session_id"])
            posted += bool(await _post(db, doc["username"], session_id, doc, chat_sessions, load=load, sync=sync, save=save, busy=busy, now=moment, seen=False))
        except Exception as problem:
            logger.warning("[reminders] one could not be posted (%s).", type(problem).__name__)
    return posted


async def run_schedule(get_db: Callable[[], Any], chat_sessions: Dict[str, Any], *, load: Callable, sync: Callable, save: Callable, busy: Callable) -> None:
    if not follow_up_schedule.runs_here():
        return
    await asyncio.sleep(FIRST_DELAY_SECONDS)
    while True:
        try:
            db = await asyncio.to_thread(get_db)
            if db is not None:
                await pass_once(db, chat_sessions, load=load, sync=sync, save=save, busy=busy)
        except Exception as problem:
            logger.warning("[reminders] the schedule could not look (%s).", type(problem).__name__)
        await asyncio.sleep(EVERY_SECONDS)
