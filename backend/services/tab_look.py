"""Sonic looking at the one tab the person let it look at, in their own browser (extension/, docs/browser-extension-plan.md).

The server cannot reach their browser. So the tool asks the CHAT PAGE (a stream event), the page asks the extension, and posts what it read back (POST /api/extension/look/{look_id}). The turn waits here a
few seconds, as it waits for a card (backend/services/choice_cards.py), at no model cost.

- ONE PERSON'S. An answer is accepted only from the person whose turn asked, once.
- BOUNDED. WAIT_SECONDS, or Stop. A chat page that is closed or has no extension simply does not answer, and the tool says the tab was not seen.
- WHAT COMES BACK is text other people wrote: cleaned and capped like a shared page, and the address loses its query.
- NOTHING IS LOGGED but how a wait ended.
"""
import asyncio
import logging
import uuid
from typing import Any, Dict, Optional

from backend.services import steering
from backend.utils import browser_extension

logger = logging.getLogger("SASS Logger")

WAIT_SECONDS = 25.0
MAX_LOOKS_PER_TURN = 4
_waiting: Dict[str, Dict[str, Any]] = {}


def register(username: str) -> str:
    """Starts waiting for one look. Call before the event is streamed, so a very quick answer cannot arrive first."""
    look_id = uuid.uuid4().hex
    _waiting[look_id] = {"username": username, "event": asyncio.Event(), "answer": None}
    return look_id


def forget(look_id: str) -> None:
    _waiting.pop(look_id, None)


def waiting_count() -> int:
    return len(_waiting)


def answer(username: str, look_id: str, url: Any = "", title: Any = "", text: Any = "", problem: Any = "") -> str:
    """Records what the chat page read. "recorded", or "no_waiter" (nobody is waiting: it ended, or the id is not theirs)."""
    entry = _waiting.get(look_id)
    if entry is None or entry["username"] != username or entry["answer"] is not None:
        return "no_waiter"
    words = browser_extension.clean_text(text)
    reason = str(problem or "")
    if reason or not words:
        entry["answer"] = {"problem": reason if reason in browser_extension.TAB_PROBLEMS else "failed"}
    else:
        entry["answer"] = {"url": browser_extension.clean_address(url), "title": browser_extension.clean_line(title, browser_extension.TITLE_CHARS), "text": words}
    entry["event"].set()
    return "recorded"


async def wait_for(look_id: str, timeout: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """What the page read, or None if nothing came back in time or the turn was stopped. Always forgets the look."""
    entry = _waiting.get(look_id)
    if entry is None:
        return None
    ended = "timeout"
    try:
        how = await steering.wait_event(entry["event"], WAIT_SECONDS if timeout is None else timeout)
        ended = how
        return entry["answer"] if how == "set" else None
    finally:
        logger.info("[tab_look] a wait for a tab ended: %s.", ended)
        forget(look_id)
