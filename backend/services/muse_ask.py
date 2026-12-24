"""Sonic asking the person's Muse for one lookup (ask_muse; docs/connect-your-muse-plan.md, build step 3): save the request, wait for Muse's answer at no model cost, and hand back text.

The request is built ONLY from a kind off the fixed list and a target the code checked (backend/utils/muse_link.py clean_target): no sentence from the conversation or from memory goes into it, so no
text can become an INSTRUCTION to a Muse that can send email and buy things. What the model still chooses is WHICH post: so the tool step refuses after anything untrusted was read in the turn, and a
describe_post address must be one the person typed themselves (`given_addresses`, from their own messages): a page or an email cannot pick what Muse opens. Counts only; nothing a request or an answer holds is
logged (this module has no logger).

The wait is WAIT_SECONDS: one post took about a minute and five a little more when Muse was idle. Past that the request stays open and the reply says Muse is still working (slow answers and the notice
are build step 4). An error from the queue is turned into one plain sentence; the queue's own words are ours, never Muse's.
"""
import asyncio
from typing import Any, Awaitable, Callable, Dict, Optional, Set

from backend.utils import muse_link, muse_reading

WAIT_SECONDS = 90
POLL_SECONDS = muse_link.POLL_SECONDS
MAX_ASKS_PER_TURN = 2
LAST_ANSWER = "last_answer"               # not sent to Muse: reads what it answered to the last lookup or note, for one that came after the wait

Emit = Callable[[str, Dict[str, Any]], Awaitable[None]]
Count = Callable[[Dict[str, int]], Any]


KIND_WORDS = {"my_latest_posts": "their latest Instagram posts", "describe_post": "one post", "consult": "the note you approved"}
NOT_THEIRS = "that address is not one the person typed in their own messages, so it cannot be looked up. Ask them to paste the address of the post."


def waiting_text(seconds: int, state: str, kind: Any = None) -> Dict[str, str]:
    """The trace line while the turn waits: what was asked (the kind only, never the address), who is being waited for and how long."""
    taken = "Muse has picked it up and is looking." if state == muse_link.CLAIMED else "Waiting for your Muse to pick it up."
    return {"title": "Waiting for your Muse...", "detail": f"Asked for {KIND_WORDS.get(str(kind), 'a lookup')}{'' if kind == 'consult' else ', read only'}. {seconds}s so far. {taken}"}


def line_for(db: Any, username: str) -> str:
    """The state line one message carries about their Muse: awake, asleep but due back, gone quiet (something sent earlier can still be read), or "" when none is connected. Blocking."""
    if not muse_link.is_linked(db, username):
        return ""
    if muse_link.can_queue(db, username):
        return muse_reading.LINE if muse_link.is_connected(db, username) else muse_reading.ASLEEP_LINE
    return muse_reading.GONE_LINE


async def ask(db: Any, username: str, args: Dict[str, Any], emit: Emit, count: Count, given_addresses: Optional[Set[str]] = None) -> str:
    """One lookup, start to finish. `emit(name, data)` streams the trace line; `count({key: 1})` records a counter (both are awaited / called off the event loop by the caller's own rules).
    `given_addresses` are the post addresses the person typed (muse_link.post_addresses): a describe_post for any other address is refused, so nothing the model read can choose what Muse opens."""
    kind = args.get("kind")
    if kind == LAST_ANSWER:
        view = await asyncio.to_thread(muse_link.latest_request, db, username)
        await asyncio.to_thread(count, {"muse_read_later": 1})
        if not view:
            return muse_reading.NOTHING_SENT
        quiet = view["status"] == muse_link.WAITING and not await asyncio.to_thread(muse_link.can_queue, db, username)
        return muse_reading.reading(view) + (muse_reading.GONE_QUIET if quiet else "")
    try:
        if kind not in muse_link.LOOKUP_KINDS:                       # a consult has words in it and is saved only from a card (backend/services/muse_consult.py)
            raise muse_link.Refused("bad_kind", "kind must be one of: " + ", ".join([*muse_link.LOOKUP_KINDS, LAST_ANSWER]))
        checked = muse_link.clean_target(kind, args.get("target"))
        if kind == "describe_post" and checked not in (given_addresses or set()):
            raise muse_link.Refused("bad_target", NOT_THEIRS)
        made = await asyncio.to_thread(muse_link.create_request, db, username, kind, args.get("target"))
    except muse_link.Refused as refused:
        await asyncio.to_thread(count, {"muse_refused": 1})
        return f"ERROR: {refused.message}"
    await asyncio.to_thread(count, {"muse_asked": 1})
    return await await_answer(db, username, made["request_id"], kind, emit, count)


async def await_answer(db: Any, username: str, request_id: str, kind: str, emit: Emit, count: Count) -> str:
    """Waits (WAIT_SECONDS, at no model cost) for Muse's answer to a saved request, shows the trace line, counts how it went and returns the tool's text. Shared by a lookup and a consult. A Muse that is asleep
    is not waited for: the request stays queued and the text says so."""
    if not await asyncio.to_thread(muse_link.is_connected, db, username):
        await asyncio.to_thread(count, {"muse_queued": 1})
        return muse_reading.QUEUED
    await emit("trace_detail", {"node": "tool_agent_node", **waiting_text(0, muse_link.WAITING, kind)})

    async def tick(seconds: int, state: str) -> None:
        await emit("trace_detail", {"node": "tool_agent_node", **waiting_text(seconds, state, kind)})

    view = await muse_link.wait_for_result(db, username, request_id, WAIT_SECONDS, on_tick=tick, poll=POLL_SECONDS)
    text = muse_reading.reading(view)
    state = (view or {}).get("status")
    result = (view or {}).get("result") or {}
    if state in (muse_link.WAITING, muse_link.CLAIMED):
        key = "muse_slow"
    elif state == muse_link.DONE and result.get("status") == "found" and (result.get("reply") if kind == muse_link.CONSULT else result.get("items")):
        key = "muse_answered"
    elif state == muse_link.DONE:
        key = "muse_empty"
    else:
        key = "muse_failed"
    await asyncio.to_thread(count, {key: 1})
    return text
