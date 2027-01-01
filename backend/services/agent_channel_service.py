"""Runs the shared channel (backend/utils/agent_channel.py): starts a thread, offers each turn over that participant's own link, and records how it ended.

Sonic's turn is a model call whose one tool searches earlier threads. Muse's is one request on the Muse link, home Sonnet's one thread on the Sonnet link; each can make the same search. The spend limit and the rule for which server runs
the schedule are the check-ins' (backend/services/checkin_service.py). Nothing said in a thread is put in a log line.
"""
import asyncio
import logging
import threading
import uuid
from datetime import datetime, timedelta, timezone
from time import monotonic
from typing import Any, Callable, Dict, List, Optional, Tuple

from backend.services import checkin_service as shared
from backend.services import muse_checkin_service
from backend.utils import agent_channel as channel
from backend.utils import checkin_tools, checkins, curiosity_file, muse_link, own_things, peer_code, peer_outside, shared_ledger, sonnet_link
from backend.utils.self_counters import record_turn_counts
from backend.utils.time_utils import local_now

logger = logging.getLogger("SASS Logger")

NOT_ON = "Switch the shared channel on first."
NO_MUSE = "Your Muse has not checked in lately. Check that its hook is still running."
NO_WORKER = "Home Sonnet is not there. Start the home worker (a new enough one) first."
HOLDING = "Home Sonnet was holding back for your plan's limits."
STILL_GOING = "A thread is still going. Wait for it to finish."
ENOUGH = f"That is {channel.MANUAL_PER_DAY} threads started by hand in 24 hours, the most for now."
MOST_AT_ONCE = 24                        # turns decided in one look: more than a thread can hold, so a mistake cannot loop

_wake: Optional[asyncio.Event] = None
_press = threading.Lock()


def _count(key: str, amount: int = 1) -> None:
    record_turn_counts({key: amount})


def ready(db: Any, username: str, now: Optional[datetime] = None) -> str:
    """Why the two peers cannot both be offered a turn just now, or "". Blocking."""
    if not muse_link.can_take_checkin(db, username, now):
        return NO_MUSE
    if not sonnet_link.channel_ready(db, username, now):
        return NO_WORKER
    return ""


def page(db: Any, username: str) -> Dict[str, Any]:
    current = channel.settings(db, username)
    waiting = ready(db, username)
    return {"on": bool(current.get("on")), "peer_ready": not waiting, "not_ready": waiting, "run_asked": checkins.run_asked(current, datetime.now(timezone.utc)), "items": channel.listing(db, username)}


def run_refusal(db: Any, username: str, now: datetime, spend: shared.MaySpend = shared.may_spend) -> str:
    """Why a thread cannot be started by hand right now, or "". A refusal records nothing. Blocking."""
    if not channel.settings(db, username).get("on"):
        return NOT_ON
    if channel.open_record(db, username):
        return STILL_GOING
    if channel.manual_count(db, username, now - timedelta(hours=24)) >= channel.MANUAL_PER_DAY:
        return ENOUGH
    return ready(db, username, now) or ("" if spend(username) else shared.LOW_POWER)


def nudge() -> None:
    if _wake is not None:
        _wake.set()


async def ask_run(db: Any, username: str, now: Optional[datetime] = None, spend: shared.MaySpend = shared.may_spend) -> str:
    now = now or datetime.now(timezone.utc)
    refused = await asyncio.to_thread(_note_press, db, username, now, spend)
    if not refused:
        nudge()
    return refused


def _note_press(db: Any, username: str, now: datetime, spend: shared.MaySpend) -> str:
    with _press:
        refused = run_refusal(db, username, now, spend)
        if not refused:
            channel.ask_run(db, username, now)
    return refused


async def _close(db: Any, record: Dict[str, Any], status: str, reason: str, now: datetime) -> str:
    done = await asyncio.to_thread(channel.change, db, record["username"], record["_id"], now, lambda doc: {"status": status, "end_reason": reason, "pending": None, "queue": []})
    if done and reason == channel.BUDGET:
        await asyncio.to_thread(_count, "channel_budget")
    return reason


async def cancel(db: Any, record: Dict[str, Any], now: datetime) -> str:
    """Stops an open thread: nothing said after this is kept. The record is closed first, so a turn being sent just now sees it closed and takes itself back."""
    pending: Dict[str, Any] = {}

    def work(doc: Dict[str, Any]) -> Dict[str, Any]:
        pending.clear()
        pending.update(doc.get("pending") or {})          # the turn out now, which may be later than the one `record` saw
        return {"status": channel.CANCELLED, "end_reason": channel.STOPPED, "pending": None, "queue": []}

    await asyncio.to_thread(channel.change, db, record["username"], record["_id"], now, work)
    if pending.get("who") == channel.MUSE:
        await asyncio.to_thread(muse_link.cancel, db, record["username"], pending.get("ref"), now)
    elif pending.get("who") == channel.SONNET:
        await asyncio.to_thread(sonnet_link.cancel, db, record["username"], pending.get("ref"), now)
    return channel.STOPPED


async def switch(db: Any, username: str, on: bool, tz: Any) -> Dict[str, Any]:
    await asyncio.to_thread(channel.set_on, db, username, on, tz)
    if not on:
        record = await asyncio.to_thread(channel.open_record, db, username)
        if record:
            await cancel(db, record, datetime.now(timezone.utc))
    return await asyncio.to_thread(page, db, username)


async def remove(db: Any, username: str, key: Optional[str]) -> int:
    wanted = None if key is None else channel.record_id(username, key)
    return await asyncio.to_thread(channel.delete, db, username, wanted)


def _turn_of(record: Dict[str, Any]) -> Tuple[Any, int]:
    """Which turn a record is at: the one out, if any, and how many have been finished."""
    return (record.get("pending") or {}).get("ref"), len(record.get("turns") or [])


async def _claim(db: Any, record: Dict[str, Any], who: str, ref: str, now: datetime, **added: Any) -> Optional[Dict[str, Any]]:
    """Notes that `who`'s turn is being taken, before anything is asked of them, and adds each of `added` to that list on the record. None when the thread was stopped, or another server took it first."""
    seen = _turn_of(record)
    mine: List[bool] = []

    def work(doc: Dict[str, Any]) -> Dict[str, Any]:
        mine[:] = [_turn_of(doc) == seen]
        if not mine[0]:
            return {}
        return {"pending": {"who": who, "ref": ref, "at": now.isoformat()}, **{key: [*(doc.get(key) or []), value] for key, value in added.items()}}

    after = await asyncio.to_thread(channel.change, db, record["username"], record["_id"], now, work)
    return after if after is not None and mine[0] else None


async def _ledger(db: Any, record: Dict[str, Any], now: datetime) -> str:
    """The ledger as this turn is shown it; "" for a thread begun before there was one."""
    if record.get("protocol_version") not in channel.WITH_LEDGER:
        return ""
    return await asyncio.to_thread(shared_ledger.block, db, record["username"], now)


async def _file(db: Any, record: Dict[str, Any], who: str, said: str, turn: int, now: datetime) -> None:
    """Does what the ledger lines of a turn that stands ask (backend/utils/shared_ledger.py). A failure is logged by its kind and costs only the lines: the turn is already recorded and counted."""
    limit = muse_link.CHANNEL_REPLY_CHARS if who == channel.MUSE else 0          # Muse's link cuts without saying; the others' cuts say so
    moves = shared_ledger.split(shared_ledger.uncut(said, limit))[1] if record.get("protocol_version") in channel.WITH_LEDGER else []
    if moves:
        try:
            done = await asyncio.to_thread(shared_ledger.file_turn, db, record["username"], who, moves, shared_ledger.CHANNEL, record["_id"], str(turn), now)
            for key, amount in done.items():
                await asyncio.to_thread(_count, key, amount)
        except Exception as problem:
            logger.warning("[ledger] filing a channel turn's lines failed (%s).", type(problem).__name__)


async def _decided(db: Any, record: Dict[str, Any], who: str, outcome: str, now: datetime, text: str = "", to: Optional[list] = None, reason: str = "",
                   call: Optional[Dict[str, Any]] = None, usage: Optional[Dict[str, int]] = None, leaving: Optional[str] = None, said: str = "", noted: Optional[list] = None) -> Optional[Dict[str, Any]]:
    """Writes how one turn ended, and whatever was sent and said for it. Returns the record after it, or None when it was stopped meanwhile or `record`'s turn is no longer the one out (another server
    finished it): then nothing is written."""
    seen = _turn_of(record)
    stale: List[bool] = []

    def work(doc: Dict[str, Any]) -> Dict[str, Any]:
        stale[:] = [_turn_of(doc) != seen]
        if stale[0]:
            return {}
        fields = channel.take_turn(doc, who, outcome, now, text, to, reason, leaving)
        calls = [dict(one) for one in doc.get("calls") or []]
        if call:
            if calls and calls[-1].get("who") == who and "reply" not in calls[-1]:
                calls[-1].update(call)                    # what was noted when the turn was sent, filled in with what came back
            else:
                calls.append(call)
            fields["calls"] = calls
        if usage is not None:
            fields["usage"] = shared._add_usage(doc.get("usage") or {}, usage)
        return fields

    after = await asyncio.to_thread(channel.change, db, record["username"], record["_id"], now, work)
    if after is None or stale[0]:
        return None
    if outcome in (channel.WROTE, channel.PASSED):
        await _file(db, after, who, said, len(after.get("turns") or []), now)
        if noted and not after.get("history_removed"):          # Sonic's alone; one that may quote a deleted exchange notes nothing
            await shared.file_notes(db, after, noted, curiosity_file.CHANNEL, len(after.get("turns") or []), now)
    if outcome == channel.WROTE:
        await asyncio.to_thread(_count, "channel_said")
        if len(after.get("messages") or []) == 1:
            await asyncio.to_thread(_count, "channel_started")
    elif outcome == channel.PASSED:
        await asyncio.to_thread(_count, "channel_passed")
    elif outcome == channel.BROKE:
        await asyncio.to_thread(_count, "channel_failed")
    if after.get("status") == channel.SKIPPED:
        await asyncio.to_thread(_count, "channel_nobody")
    return after


async def _sonic_turn(db: Any, record: Dict[str, Any], earlier: str, now: datetime, write: shared.Write) -> Optional[Dict[str, Any]]:
    record = await _claim(db, record, channel.SONIC, uuid.uuid4().hex[:16], now)
    if record is None:
        return None
    messages = record.get("messages") or []
    own = await asyncio.to_thread(own_things.block, db, now) if record.get("protocol_version") in channel.WITH_OWN else ""          # one begun under an earlier version goes on without it
    code = ""
    if record.get("code_repo"):
        sonnet_too = await asyncio.to_thread(sonnet_link.code_ready, db, record["username"], now)
        code = peer_code.about(record["code_repo"], "Muse and Home Sonnet" if sonnet_too else "Muse")
    if record.get("outside"):
        sonnet_too = await asyncio.to_thread(sonnet_link.outside_ready, db, record["username"], now)
        code += peer_outside.about(record.get("code_repo") or "", "Muse and Home Sonnet" if sonnet_too else "Muse")
    system = channel.system_prompt(bool(record.get("peer_history")), own, code)
    prompt = channel.prompt_for(channel.SONIC, earlier, messages, await _ledger(db, record, now), await shared.notes_for(db, record, channel.WITH_CURIOSITY, now), await shared.chats_for(db, record, channel.WITH_CHATS, now))
    call = {"who": channel.SONIC, "model": record["sonic_model"], "system": system, "prompt": prompt, "at": now.isoformat()}
    lookup = checkin_tools.Lookup(lambda query: channel.look_up(db, record["username"], record["_id"], query), channel.SONIC_DECLARATION, code=peer_code.reader(record["username"], record),
                                  outside=peer_outside.reader(record["username"], record))
    words, used, problem_used = "", {}, None
    asked = monotonic()
    try:
        words, used = await write(record["sonic_model"], system, prompt, lookup)
    except Exception as problem:
        logger.warning("[channel] Sonic's turn failed (%s).", type(problem).__name__)
        problem_used = getattr(problem, "used", {})       # what was spent before it failed still counts
    now += timedelta(seconds=monotonic() - asked)          # the turn is dated when its words came, not when it was asked for
    if lookup.made:
        call["lookups"] = lookup.made
        for key, amount in (("channel_lookup_sonic", lookup.searches), ("channel_code_read", lookup.code_reads), ("channel_outside_read", lookup.outside_reads)):
            if amount:
                await asyncio.to_thread(_count, key, amount)
    if problem_used is not None:
        return await _decided(db, record, channel.SONIC, channel.BROKE, now, call={**call, "reply": ""}, usage=problem_used)
    # its notes to itself are taken out before the message is read, so they are never sent
    said, noted = curiosity_file.aside(words) if record.get("protocol_version") in channel.WITH_CURIOSITY else (str(words or ""), [])
    outcome, text, to = channel.read_turn(said, channel.SONIC, not messages)
    leaving = channel.goodbye(said, channel.SONIC, not messages)
    reason = text if outcome == channel.PASSED else ""
    return await _decided(db, record, channel.SONIC, outcome, now, text if outcome == channel.WROTE else "", to, reason, call={**call, "reply": str(words or "")[:sonnet_link.SENT_PROMPT_CHARS]}, usage=used, leaving=leaving, said=said, noted=noted)


def _still_wanted(db: Any, username: str, record: str, ref: str, shown: List[str]) -> bool:
    """Whether the turn just sent should stand: its thread is still waiting on it, and nothing its prompt was built from has been deleted. Blocking."""
    latest = channel.get(db, username, record) or {}
    return latest.get("status") == channel.OPEN and (latest.get("pending") or {}).get("ref") == ref and all(channel.is_thread(db, username, one) for one in shown)


async def _send_turn(db: Any, record: Dict[str, Any], who: str, earlier: str, shown: List[str], now: datetime) -> Optional[Dict[str, Any]]:
    """Puts a peer's turn on its link. The record notes it before it is sent, so a restart in between still knows which request or thread is its own; and it is looked at again after, so a switch-off
    or a delete in between takes back what was sent."""
    username = record["username"]
    if who == channel.MUSE:
        there = await asyncio.to_thread(muse_link.can_take_checkin, db, username, now)
    else:
        there = await asyncio.to_thread(sonnet_link.channel_ready, db, username, now, sonnet_link.CHANNEL_AROUND_SECONDS)
    if not there:
        holding = who == channel.SONNET and (await asyncio.to_thread(sonnet_link.peer_state, db, username, now)).get("peer_holding")
        return await _decided(db, record, who, channel.UNREACHABLE, now, reason=HOLDING if holding else "")
    prompt = channel.prompt_for(who, earlier, record.get("messages") or [], await _ledger(db, record, now))
    ref = uuid.uuid4().hex[:16] if who == channel.MUSE else sonnet_link.new_thread_id()
    can_read = bool(record.get("code_repo")) and (who == channel.MUSE or await asyncio.to_thread(sonnet_link.code_ready, db, username, now))
    can_look = bool(record.get("outside")) and (who == channel.MUSE or await asyncio.to_thread(sonnet_link.outside_ready, db, username, now))
    tools = (channel.LOOK_UP, *((peer_code.NAME,) if can_read else ()), *((peer_outside.NAME,) if can_look else ()))
    told = {"instruction": muse_link.instruction(muse_link.CHANNEL, "", tools), "rules": muse_link.CHANNEL_RULES} if who == channel.MUSE else {"instruction": sonnet_link.INSTRUCTIONS[sonnet_link.CHANNEL]}
    call = {"who": who, "prompt": prompt, "at": now.isoformat(), **told}
    noted = await _claim(db, record, who, ref, now, refs={"who": who, "id": ref}, calls=call)
    if noted is None:
        return None
    try:
        if who == channel.MUSE:
            await asyncio.to_thread(muse_link.create_checkin, db, username, prompt, ref, now, tools, muse_link.CHANNEL)
        else:
            await asyncio.to_thread(sonnet_link.open_thread, db, username, sonnet_link.CHANNEL, sonnet_link.MESSAGE, prompt, now, "", ref, tools, checkins.key_of(record["_id"]))
    except (muse_link.Refused, sonnet_link.Refused) as refused:     # the daily limit, one already waiting, or gone: the turn says which
        return await _decided(db, noted, who, channel.UNREACHABLE, now, reason=refused.message)
    if not await asyncio.to_thread(_still_wanted, db, username, record["_id"], ref, shown):
        await asyncio.to_thread(channel.drop_sent, db, username, who, ref)
        return await _decided(db, noted, who, channel.BROKE, now)     # a thread still open ends this turn as failed; a stopped one is left as it is
    return noted


async def _collect(db: Any, record: Dict[str, Any], now: datetime) -> Optional[Dict[str, Any]]:
    """The answer to the turn that is out, if it has come. Returns the record after it, the record unchanged while it is still waiting, or None when it was stopped meanwhile."""
    username, pending = record["username"], record["pending"]
    who, ref = pending["who"], pending["ref"]
    fresh = (datetime.fromisoformat(pending["at"]) if pending.get("at") else now) > now - timedelta(minutes=shared.STUCK_MINUTES)
    opening = not record.get("messages")
    raw, call = None, None
    if who == channel.SONIC:                             # being written just now, here or on the other server; long after, a restart cut it off
        return record if fresh else await _decided(db, record, who, channel.BROKE, now)
    if who == channel.MUSE:
        view = await asyncio.to_thread(muse_link.get_request, db, username, ref, now)
        if view is None:
            return record if fresh else await _decided(db, record, who, channel.BROKE, now)
        if view["status"] in muse_link.OPEN_STATES:
            return record
        if view["status"] == muse_link.EXPIRED:
            return await _decided(db, record, who, channel.EXPIRED, now)
        if view["status"] != muse_link.DONE:
            return await _decided(db, record, who, channel.BROKE, now, reason=str(view.get("error") or ""))
        raw = str((view.get("result") or {}).get("reply") or "")
        call = {"who": who, "reply": raw}
    else:
        thread = await asyncio.to_thread(sonnet_link.get_thread, db, username, ref, now)
        if thread is None:
            return record if fresh else await _decided(db, record, who, channel.BROKE, now)
        if thread.get("status") in sonnet_link.OPEN_STATES:
            return record
        sent = (thread.get("calls") or [{}])[-1]
        call = {"who": who, "model": thread.get("peer_model") or "", "system": sent.get("system") or "", "reply": "", **{key: sent[key] for key in ("history", "plan") if sent.get(key)}}
        if thread.get("status") == sonnet_link.EXPIRED:
            return await _decided(db, record, who, channel.EXPIRED, now, call=call)
        replies = [m for m in thread.get("messages") or [] if m.get("from") == sonnet_link.SONNET]
        if not replies:                              # failed, stopped, or closed with nothing said: a reply is only ever kept by finishing the thread
            return await _decided(db, record, who, channel.BROKE, now, call=call)
        raw = str(replies[-1].get("text") or "")
        call["reply"] = raw
    outcome, text, to = channel.read_turn(raw, who, opening)
    leaving = channel.goodbye(raw, who, opening)
    return await _decided(db, record, who, outcome, now, text if outcome == channel.WROTE else "", to, text if outcome == channel.PASSED else "", call=call, leaving=leaving, said=raw)


def _waiting_on(db: Any, username: str, who: str, ref: str) -> Optional[Dict[str, Any]]:
    """The open thread whose turn out just now is `who`'s, carried by `ref`, or None."""
    record = channel.open_record(db, username)
    pending = (record or {}).get("pending") or {}
    return record if pending.get("who") == who and pending.get("ref") == ref else None


def _peer_found(db: Any, record: Dict[str, Any], query: Any) -> str:
    text, _ids = channel.look_up(db, record["username"], record["_id"], str(query or "")[:checkin_tools.QUERY_CHARS], keep=True)
    _count("channel_lookup_peer")
    return text


def muse_lookup(db: Any, key: Dict[str, Any], request_id: str, query: Any, now: Optional[datetime] = None, code: Any = None, outside: Any = None) -> str:
    """Muse's search during a turn it holds: a channel turn's here, any other handed to the check-ins' own. Raises muse_link.Refused. Blocking."""
    now = now or datetime.now(timezone.utc)
    request = muse_link.claimed_checkin(db, key, request_id, now, muse_link.CHANNEL)
    if request is None:
        return muse_checkin_service.peer_lookup(db, key, request_id, query, now, code, outside)
    record = _waiting_on(db, key["username"], channel.MUSE, str(request_id))
    if not record or channel.LOOK_UP not in (request.get("tools") or []):
        raise muse_link.Refused("not_claimable", "That request is not there, or has no lookup.")
    if code is not None:
        if peer_code.NAME not in request["tools"] or not record.get("code_repo"):
            raise muse_link.Refused("not_claimable", "That request is not there, or has no lookup.")

        def keep(made: Dict[str, Any]) -> None:
            muse_link.add_lookup(db, key["username"], str(request_id), made)
            channel.keep_lookup(db, key["username"], record["_id"], str(request_id), made)          # the request is dropped later; the record is what stays

        text = peer_code.for_peer(key["username"], record["code_repo"], code, lambda: muse_link.take_lookup(db, key["username"], str(request_id), peer_code.MAX_LOOKS, "codes_made"), keep, now.isoformat())
        if text != peer_code.USED_UP:
            _count("channel_code_read")
        return text
    if outside is not None:
        if peer_outside.NAME not in request["tools"]:
            raise muse_link.Refused("not_claimable", "That request is not there, or has no lookup.")

        def keep_outside(made: Dict[str, Any]) -> None:
            muse_link.add_lookup(db, key["username"], str(request_id), made)
            channel.keep_lookup(db, key["username"], record["_id"], str(request_id), made)

        text = peer_outside.for_peer(key["username"], record.get("code_repo") or "", outside, request.get("lookups"),
                                     lambda: muse_link.take_lookup(db, key["username"], str(request_id), peer_outside.MAX_LOOKS, "outside_made"), keep_outside, now.isoformat())
        if text != peer_outside.USED_UP:
            _count("channel_outside_read")
        return text
    if not muse_link.take_lookup(db, key["username"], str(request_id), checkin_tools.MAX_LOOKUPS):
        return checkin_tools.USED_UP
    return _peer_found(db, record, query)


def sonnet_lookup(db: Any, key: Dict[str, Any], thread_id: str, token: str, query: Any, now: Optional[datetime] = None, code: Any = None, outside: Any = None) -> str:
    """Home Sonnet's search during a turn it holds: a channel turn's here, any other handed to the check-ins' own. Raises sonnet_link.Refused. Blocking."""
    now = now or datetime.now(timezone.utc)
    thread = sonnet_link.claimed_checkin(db, key, thread_id, token, now, sonnet_link.CHANNEL)
    if thread is None:
        return shared.peer_lookup(db, key, thread_id, token, query, now, code, outside)
    record = _waiting_on(db, key["username"], channel.SONNET, str(thread_id))
    if not record or channel.LOOK_UP not in (thread.get("tools") or []):
        raise sonnet_link.Refused("not_claimable", "That thread is not there, or has no lookup.")
    if code is not None:
        if peer_code.NAME not in thread["tools"] or not record.get("code_repo"):
            raise sonnet_link.Refused("not_claimable", "That thread is not there, or has no lookup.")
        turn = len(thread.get("messages") or [])

        def keep(made: Dict[str, Any]) -> None:
            sonnet_link.add_lookup(db, key["username"], str(thread_id), {"turn": turn, **made})
            channel.keep_lookup(db, key["username"], record["_id"], str(thread_id), made)

        text = peer_code.for_peer(key["username"], record["code_repo"], code, lambda: sonnet_link.take_lookup(db, key["username"], str(thread_id), turn, peer_code.MAX_LOOKS, "code"), keep, now.isoformat())
        if text != peer_code.USED_UP:
            _count("channel_code_read")
        return text
    if outside is not None:
        if peer_outside.NAME not in thread["tools"]:
            raise sonnet_link.Refused("not_claimable", "That thread is not there, or has no lookup.")
        turn = len(thread.get("messages") or [])

        def keep_outside(made: Dict[str, Any]) -> None:
            sonnet_link.add_lookup(db, key["username"], str(thread_id), {"turn": turn, **made})
            channel.keep_lookup(db, key["username"], record["_id"], str(thread_id), made)

        text = peer_outside.for_peer(key["username"], record.get("code_repo") or "", outside, thread.get("lookups"),
                                     lambda: sonnet_link.take_lookup(db, key["username"], str(thread_id), turn, peer_outside.MAX_LOOKS, "outside"), keep_outside, now.isoformat())
        if text != peer_outside.USED_UP:
            _count("channel_outside_read")
        return text
    if not sonnet_link.take_lookup(db, key["username"], str(thread_id), len(thread.get("messages") or []), checkin_tools.MAX_LOOKUPS):
        return checkin_tools.USED_UP
    return _peer_found(db, record, query)


async def advance(db: Any, record: Dict[str, Any], now: datetime, spend: shared.MaySpend = shared.may_spend, write: shared.Write = shared.write_as_sonic) -> str:
    """Moves an open thread as far as it will go now: until a peer has to answer, or it is over."""
    began, start = monotonic(), now
    for _ in range(MOST_AT_ONCE):
        now = start + timedelta(seconds=monotonic() - began)          # several turns can pass in one go, and each has its own time
        if record.get("pending"):
            record = await _collect(db, record, now)
            if record is None:
                return "stopped"
            if record.get("pending"):
                return "waiting"
        if record.get("status") != channel.OPEN:
            return record.get("end_reason") or record.get("status")
        queue = record.get("queue") or []
        if not queue:                                    # cannot happen by the rules; a record left like this is closed, not looked at for ever
            return await _close(db, record, channel.FAILED, channel.RAN_OUT, now)
        earlier, shown = "", []
        if record.get("history_ids"):                    # read now, so a thread deleted since is not in it
            earlier, shown = await asyncio.to_thread(channel.history, db, record["username"], record["_id"], record["history_ids"])
        who = queue[0]
        if who == channel.SONIC:
            if not await asyncio.to_thread(spend, record["username"]):
                return await _close(db, record, channel.COMPLETED if record.get("messages") else channel.SKIPPED, channel.BUDGET, now)
            record = await _sonic_turn(db, record, earlier, now, write)
        else:
            record = await _send_turn(db, record, who, earlier, shown, now)
        if record is None:
            return "stopped"
        if record.get("pending"):
            return "waiting"
    return "more"


def _make_record(db: Any, record: Dict[str, Any]) -> bool:
    """Makes the thread's record. A press stays noted until its record is there, so a second press cannot slip between them. Blocking."""
    with _press:
        made = channel.create(db, record)
        if made and record.get("trigger") == checkins.MANUAL:
            channel.clear_run(db, record["username"])
    return made


async def start(db: Any, settings: Dict[str, Any], day: str, key: str, trigger: str, now: datetime, spend: shared.MaySpend = shared.may_spend, write: shared.Write = shared.write_as_sonic) -> str:
    """A new thread, recorded before anyone is offered it."""
    username = settings["username"]
    order = channel.opening_order(settings["seed"], key)
    code_repo = await asyncio.to_thread(peer_code.repo_for, username)
    record = channel.new_record(username, day, key, channel.OPEN, "", now, trigger=trigger, order=order, queue=list(order), sonic_model=shared.model_for(channel.SPEAKS_AS_SONIC), code_repo=code_repo, outside=True,
                                prompt_version=channel.prompt_version(), **shared._made_by(settings), **await asyncio.to_thread(sonnet_link.peer_state, db, username, now))
    _, record["history_ids"] = await asyncio.to_thread(channel.history, db, username, record["_id"])
    if not await asyncio.to_thread(_make_record, db, record):
        return "done_today"
    if not (await asyncio.to_thread(channel.settings, db, username)).get("on"):          # switched off before the record was there to be stopped
        return await cancel(db, record, now)
    return await advance(db, record, now, spend, write)


async def offer(db: Any, settings: Dict[str, Any], now: datetime, spend: shared.MaySpend = shared.may_spend, write: shared.Write = shared.write_as_sonic) -> str:
    """Today's thread, if its moment has come and all three can be there."""
    username = settings["username"]
    local = local_now(settings.get("tz"), now)
    day = local.date().isoformat()
    if await asyncio.to_thread(channel.for_day, db, username, day):
        return "done_today"
    hour, minute = checkins.moment(settings["seed"] + ":channel", day)
    if (local.hour, local.minute) < (hour, minute):
        return "early"
    waiting = local.hour >= checkins.CLOSE_HOUR or await asyncio.to_thread(ready, db, username, now)
    if waiting:
        if local.hour < checkins.CLOSE_HOUR:
            return "no_peer_yet"
        since = local_now(settings.get("tz"), sonnet_link._aware(settings.get("since")) or now)
        if since.date() == local.date() and since.hour >= checkins.CLOSE_HOUR:
            return "switched_on_too_late"
        if await asyncio.to_thread(channel.create, db, channel.new_record(username, day, day, channel.SKIPPED, channel.NO_PEER, now, **shared._made_by(settings), **await asyncio.to_thread(sonnet_link.peer_state, db, username, now))):
            await asyncio.to_thread(_count, "channel_no_peer")
        return channel.NO_PEER
    if not await asyncio.to_thread(spend, username):
        if await asyncio.to_thread(channel.create, db, channel.new_record(username, day, day, channel.SKIPPED, channel.BUDGET, now, **shared._made_by(settings), **await asyncio.to_thread(sonnet_link.peer_state, db, username, now))):
            await asyncio.to_thread(_count, "channel_budget")
        return channel.BUDGET
    return await start(db, settings, day, day, checkins.SCHEDULED, now, spend, write)


async def tick(db: Any, settings: Dict[str, Any], now: Optional[datetime] = None, spend: shared.MaySpend = shared.may_spend, write: shared.Write = shared.write_as_sonic) -> str:
    """One look for one person who has it on."""
    now = now or datetime.now(timezone.utc)
    username = settings["username"]
    record = await asyncio.to_thread(channel.open_record, db, username)
    if record:
        return await advance(db, record, now, spend, write)
    if settings.get("run_asked_at") and checkins.run_asked(await asyncio.to_thread(channel.settings, db, username), now):
        if not await asyncio.to_thread(run_refusal, db, username, now, spend):
            day = local_now(settings.get("tz"), now).date().isoformat()
            key = await asyncio.to_thread(channel.manual_key, db, username, day)
            return await start(db, settings, day, key, checkins.MANUAL, now, spend, write)
        await asyncio.to_thread(channel.clear_run, db, username)
    return await offer(db, settings, now, spend, write)


async def pass_once(db: Any, allowed: Callable[[str], bool], now: Optional[datetime] = None, spend: shared.MaySpend = shared.may_spend, write: shared.Write = shared.write_as_sonic) -> bool:
    """One pass over everyone who has it on. True while some thread is open, so the next pass comes soon."""
    open_somewhere = False
    for settings in await asyncio.to_thread(channel.turned_on, db):
        username = settings.get("username")
        try:
            if not await asyncio.to_thread(allowed, username):
                record = await asyncio.to_thread(channel.open_record, db, username)
                if record:
                    await cancel(db, record, now or datetime.now(timezone.utc))
                continue
            await tick(db, settings, now, spend, write)
            open_somewhere = bool(await asyncio.to_thread(channel.open_record, db, username)) or open_somewhere
        except Exception as problem:
            logger.warning("[channel] a pass failed (%s).", type(problem).__name__)
    try:                                               # a thread left open for someone who has it off is closed, not left waiting for good
        for record in await asyncio.to_thread(channel.all_open, db):
            if not (await asyncio.to_thread(channel.settings, db, record.get("username"))).get("on"):
                await cancel(db, record, now or datetime.now(timezone.utc))
    except Exception as problem:
        logger.warning("[channel] closing what was left open failed (%s).", type(problem).__name__)
    return open_somewhere


async def run_schedule(get_db: Callable[[], Any], allowed: Callable[[str], bool]) -> None:
    global _wake
    if not shared.runs_here():
        logger.info("[channel] not the deployed server: the schedule is left to that one.")
        return
    await asyncio.sleep(shared.FIRST_DELAY_SECONDS)
    _wake = asyncio.Event()
    while True:
        soon = False
        try:
            db = get_db()
            if db is not None:
                soon = await pass_once(db, allowed)
        except Exception as problem:
            logger.warning("[channel] the schedule could not look (%s).", type(problem).__name__)
        await shared._pause(_wake, shared.WAITING_SECONDS if soon else shared.IDLE_SECONDS)
