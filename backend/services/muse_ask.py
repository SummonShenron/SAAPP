"""Sonic asking the person's Muse for one lookup (ask_muse; docs/connect-your-muse-plan.md, build step 3): save the request, wait for Muse's answer at no model cost, and hand back text.

The request is built ONLY from a kind off the fixed list and a target the code checked (backend/utils/muse_link.py clean_target): nothing from the conversation or from memory goes into it, so nothing a person
or a page said can become an instruction to a Muse that can send email and buy things. Counts only; nothing a request or an answer holds is logged (this module has no logger).

The wait is WAIT_SECONDS: one post took about a minute and five a little more when Muse was idle. Past that the request stays open and the reply says Muse is still working (slow answers and the notice
are build step 4). An error from the queue is turned into one plain sentence; the queue's own words are ours, never Muse's.
"""
import asyncio
from typing import Any, Awaitable, Callable, Dict

from backend.utils import muse_link, muse_reading

WAIT_SECONDS = 90
POLL_SECONDS = muse_link.POLL_SECONDS
MAX_ASKS_PER_TURN = 2

Emit = Callable[[str, Dict[str, Any]], Awaitable[None]]
Count = Callable[[Dict[str, int]], Any]


def waiting_text(seconds: int, state: str) -> Dict[str, str]:
    """The trace line while the turn waits: who is being waited for and how long, said without any lookup text."""
    taken = "Muse has picked it up and is looking." if state == muse_link.CLAIMED else "Waiting for your Muse to pick it up."
    return {"title": "Waiting for your Muse...", "detail": f"{seconds}s so far. {taken} Nothing is posted or changed on your accounts."}


async def ask(db: Any, username: str, args: Dict[str, Any], emit: Emit, count: Count) -> str:
    """One lookup, start to finish. `emit(name, data)` streams the trace line; `count({key: 1})` records a counter (both are awaited / called off the event loop by the caller's own rules)."""
    try:
        made = await asyncio.to_thread(muse_link.create_request, db, username, args.get("kind"), args.get("target"))
    except muse_link.Refused as refused:
        await asyncio.to_thread(count, {"muse_refused": 1})
        return f"ERROR: {refused.message}"
    await asyncio.to_thread(count, {"muse_asked": 1})
    await emit("trace_detail", {"node": "tool_agent_node", **waiting_text(0, muse_link.WAITING)})

    async def tick(seconds: int, state: str) -> None:
        await emit("trace_detail", {"node": "tool_agent_node", **waiting_text(seconds, state)})

    view = await muse_link.wait_for_result(db, username, made["request_id"], WAIT_SECONDS, on_tick=tick, poll=POLL_SECONDS)
    text = muse_reading.reading(view)
    state = (view or {}).get("status")
    if state in (muse_link.WAITING, muse_link.CLAIMED):
        key = "muse_slow"
    elif state == muse_link.DONE and (view.get("result") or {}).get("status") == "found" and (view.get("result") or {}).get("items"):
        key = "muse_answered"
    elif state == muse_link.DONE:
        key = "muse_empty"
    else:
        key = "muse_failed"
    await asyncio.to_thread(count, {key: 1})
    return text
