"""Sonic answering a question the person had their home Sonnet or their Muse pass on (backend/utils/peer_asks.py). One plain model call with no tools, charged to that person.

No logger: everything here is words.
"""
import asyncio
from datetime import datetime, timezone
from typing import Any, Optional

from backend.services import checkin_service
from backend.utils import checkins, llm_turns, muse_checkins, own_things, peer_asks, user_usage
from backend.utils.app_utils import list_user_conversation_summaries
from backend.utils.self_counters import record_turn_counts
from backend.utils.time_utils import local_now
from backend.utils.user_settings_utils import get_user_timezone

ARM = "haiku"                    # the model that speaks as Sonic in check-ins


def _count(key: str) -> None:
    record_turn_counts({key: 1})


def _latest_chat(username: str) -> str:
    """The chat they used last, or "" (none, or it could not be read: the answer matters more than where it is shown). Blocking."""
    try:
        chats = list_user_conversation_summaries(username)
    except Exception:
        return ""
    return str(chats[0]["session_id"]) if chats else ""


async def answer(db: Any, username: str, peer: str, text: Any, now: Optional[datetime] = None, spend: checkin_service.MaySpend = checkin_service.may_spend,
                 write: checkin_service.Write = checkin_service.write_as_sonic) -> str:
    """Sonic's words back. Raises peer_asks.Refused: nothing to ask, the day's limit, low-power mode, or no answer."""
    now = now or datetime.now(timezone.utc)
    words = peer_asks.clean(text)                        # refused before anything is counted or spent
    if not await asyncio.to_thread(spend, username):
        await asyncio.to_thread(_count, f"{peer}_ask_budget")
        raise peer_asks.Refused("Sonic is in low-power mode, so it is not answering from outside the app for now.", 429)
    earlier = await asyncio.to_thread(peer_asks.listing, db, username, peer)
    day = local_now(await asyncio.to_thread(get_user_timezone, username), now).date().isoformat()
    chat = await asyncio.to_thread(_latest_chat, username)
    try:
        asked = await asyncio.to_thread(peer_asks.create, db, username, peer, words, day, now, chat)
    except peer_asks.Refused:
        await asyncio.to_thread(_count, f"{peer}_ask_refused")
        raise
    record = muse_checkins if peer == peer_asks.MUSE else checkins
    talks, _ = await asyncio.to_thread(record.history, db, username, "", None, ARM)          # what this same peer has already seen
    own = await asyncio.to_thread(own_things.block, db, now)
    turn = llm_turns.begin(username)
    try:
        reply, _used = await write(checkin_service.model_for(ARM), peer_asks.system_prompt(peer, own), peer_asks.build_prompt(peer, words, earlier, talks))
    except Exception:
        reply = ""
    finally:
        turn.done = True                                 # not a chat turn in the day's counts; its cost is still the person's
        await asyncio.to_thread(user_usage.add, username, turn.input + turn.output, turn.calls, None, turn.cost_micro)
    reply = str(reply or "").strip()[:peer_asks.REPLY_CHARS]
    if not reply or not await asyncio.to_thread(peer_asks.keep_reply, db, username, asked["_id"], reply):
        await asyncio.to_thread(peer_asks.forget, db, username, asked["_id"])
        await asyncio.to_thread(_count, f"{peer}_ask_failed")
        raise peer_asks.Refused("Sonic did not manage to answer. Try again.", 502)
    await asyncio.to_thread(_count, f"{peer}_ask_answered")
    return reply
