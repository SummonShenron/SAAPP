"""Runs the check-ins with the person's Muse (backend/utils/muse_checkins.py): offers today's chance, carries the exchange over the Muse link, and keeps the record.

Sonic's side is the same plain model call with no tools as in the Sonnet check-ins (backend/services/checkin_service.py), with the same models, spend limit and
rule for which server runs the schedule. The only thing that can happen is that Sonic's words are queued for their Muse. Nothing said on either side is put in a
log line.
"""
import asyncio
import logging
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from backend.services import checkin_service as shared
from backend.utils import checkin_tools, checkins, curiosity_file, muse_checkins, muse_link, own_things, peer_code, peer_outside, shared_ledger, sonnet_link
from backend.utils.self_counters import record_turn_counts
from backend.utils.time_utils import local_now

logger = logging.getLogger("SASS Logger")

# Why Run now is refused, as the person reads it.
NOT_ON = "Switch Muse check-ins on first."
NO_MUSE = "Your Muse has not checked in lately. Check that its hook is still running."
ENOUGH = f"That is {muse_checkins.MANUAL_PER_DAY} runs in 24 hours, the most for now, so your Muse's allowance is not used up."

_wake: Optional[asyncio.Event] = None                   # set while the schedule runs, so a press does not wait out its pause
_press = threading.Lock()                              # a press is checked and noted, and a chance's record made, one at a time


def _count(key: str, amount: int = 1) -> None:
    record_turn_counts({key: amount})


def _peer_tools(record: Dict[str, Any]) -> List[str]:
    return [*record["tools"], *([peer_code.NAME] if record.get("code_repo") else []), *([peer_outside.NAME] if record.get("outside") else [])]


async def _finish(db: Any, record: Dict[str, Any], status: str, reason: str, now: datetime, **fields: Any) -> str:
    if not await asyncio.to_thread(muse_checkins.update, db, record["username"], record["_id"], now, status=status, end_reason=reason, request_id="", **fields):
        return reason                                  # stopped or deleted meanwhile: nothing was recorded, so nothing is counted
    if status == checkins.COMPLETED:                   # a pass is counted when it is made, by whoever made it
        await asyncio.to_thread(_count, "muse_checkin_completed")
    elif status in (checkins.FAILED, checkins.EXPIRED):
        await asyncio.to_thread(_count, "muse_checkin_failed")
    return reason


async def cancel(db: Any, record: Dict[str, Any], now: datetime) -> str:
    """Stops an open exchange: nothing Muse says later is kept."""
    record = await asyncio.to_thread(muse_checkins.get, db, record["username"], record["_id"]) or record          # the request out now, which may be a later one
    if record.get("request_id"):
        await asyncio.to_thread(muse_link.cancel, db, record["username"], record["request_id"], now)
        await _keep_searches(db, record, await asyncio.to_thread(muse_link.get_request, db, record["username"], record["request_id"], now), now)
    return await _finish(db, record, checkins.CANCELLED, checkins.STOPPED, now)


def page(db: Any, username: str) -> Dict[str, Any]:
    """What the Connections page shows. Blocking."""
    current = muse_checkins.settings(db, username)
    return {"on": bool(current.get("on")), "peer_ready": muse_link.can_take_checkin(db, username), "run_asked": checkins.run_asked(current, datetime.now(timezone.utc)), "items": muse_checkins.listing(db, username)}


def run_refusal(db: Any, username: str, now: datetime, spend: shared.MaySpend = shared.may_spend) -> str:
    """Why a check-in cannot be started by hand right now, or "". A refusal records nothing. Blocking."""
    if not muse_checkins.settings(db, username).get("on"):
        return NOT_ON
    if muse_checkins.open_record(db, username):
        return shared.STILL_GOING
    if not muse_link.can_take_checkin(db, username, now):
        return NO_MUSE
    if muse_checkins.manual_count(db, username, now - timedelta(hours=24)) >= muse_checkins.MANUAL_PER_DAY:
        return ENOUGH
    try:
        muse_link.ensure_checkin_room(db, username, now)
    except muse_link.Refused as refused:
        return refused.message
    return "" if spend(username) else shared.LOW_POWER


def nudge() -> None:
    if _wake is not None:
        _wake.set()


async def ask_run(db: Any, username: str, now: Optional[datetime] = None, spend: shared.MaySpend = shared.may_spend) -> str:
    """Run now was pressed: "" when the schedule will run one, or why not."""
    now = now or datetime.now(timezone.utc)
    refused = await asyncio.to_thread(_note_press, db, username, now, spend)
    if not refused:
        nudge()
    return refused


def _note_press(db: Any, username: str, now: datetime, spend: shared.MaySpend) -> str:
    with _press:
        refused = run_refusal(db, username, now, spend)
        if not refused:
            muse_checkins.ask_run(db, username, now)
    return refused


def _make_record(db: Any, record: Dict[str, Any]) -> bool:
    with _press:
        made = muse_checkins.create(db, record)
        if made and record.get("trigger") == checkins.MANUAL:
            muse_checkins.clear_run(db, record["username"])
    return made


async def switch(db: Any, username: str, on: bool, tz: Any) -> Dict[str, Any]:
    await asyncio.to_thread(muse_checkins.set_on, db, username, on, tz)
    if not on:
        record = await asyncio.to_thread(muse_checkins.open_record, db, username)
        if record:
            await cancel(db, record, datetime.now(timezone.utc))
    return await asyncio.to_thread(page, db, username)


async def remove(db: Any, username: str, key: Optional[str]) -> int:
    wanted = None if key is None else muse_checkins.record_id(username, key)
    return await asyncio.to_thread(muse_checkins.delete, db, username, wanted)


async def _earlier(db: Any, record: Dict[str, Any]) -> str:
    if not record.get("history_ids"):
        return ""
    text, _ = await asyncio.to_thread(muse_checkins.history, db, record["username"], record["_id"], record["history_ids"])
    return text


async def _ask(db: Any, record: Dict[str, Any], messages: List[Dict[str, Any]], write: shared.Write, now: datetime) -> Tuple[str, str, Dict[str, Any]]:
    """Sonic's turn: what it decided ("send", "pass" or "none"), its words, and what the record gains: the token counts, and exactly what Sonic was sent."""
    earlier = await _earlier(db, record)
    own = await asyncio.to_thread(own_things.block, db, now) if record.get("protocol_version") in muse_checkins.WITH_OWN else ""          # one begun under an earlier version goes on without it
    code = peer_code.about(record["code_repo"], "Muse") if record.get("code_repo") else ""
    if record.get("outside"):
        code += peer_outside.about(record.get("code_repo") or "", "Muse")
    system = muse_checkins.system_prompt(bool(earlier), own, code)
    prompt = muse_checkins.build_prompt(earlier, messages, await shared.ledger_for(db, record, muse_checkins.WITH_LEDGER, now), await shared.notes_for(db, record, muse_checkins.WITH_CURIOSITY, now), await shared.chats_for(db, record, muse_checkins.WITH_CHATS, now))
    calls = [*(record.get("sonic_calls") or []), {"who": muse_checkins.SONIC, "model": record["sonic_model"], "system": system, "prompt": prompt, "at": now.isoformat()}]
    lookup = checkin_tools.Lookup(lambda query: muse_checkins.look_up(db, record["username"], record["_id"], str(record.get("sonic_arm") or ""), query), checkin_tools.SONIC_DECLARATION, code=peer_code.reader(record["username"], record), outside=peer_outside.reader(record["username"], record))
    failed = False
    try:
        words, used = await write(record["sonic_model"], system, prompt, lookup)
    except Exception as problem:
        logger.warning("[muse-checkins] Sonic's turn failed (%s).", type(problem).__name__)
        failed, words, used = True, "", getattr(problem, "used", {})     # the lookup steps before it failed were still paid for
    if lookup.made:
        calls[-1]["lookups"] = lookup.made
        for key, amount in (("muse_checkin_lookup_sonic", lookup.searches), ("muse_peer_code_read", lookup.code_reads), ("muse_peer_outside_read", lookup.outside_reads)):
            if amount:
                await asyncio.to_thread(_count, key, amount)
    # An exchange it was shown, up front or by looking, may have been deleted while it wrote: the copies are then not written back.
    latest = await asyncio.to_thread(muse_checkins.get, db, record["username"], record["_id"])
    deleted = bool(latest and latest.get("history_removed")) or bool(lookup and not await asyncio.to_thread(muse_checkins.still_kept, db, record["username"], lookup.ids))
    if deleted:
        calls = checkins.without_prompts(calls)
    if failed:
        return "none", "", {"usage": shared._add_usage(record.get("usage") or {}, used), "sonic_calls": calls}
    calls[-1]["reply"] = str(words or "")[:muse_link.MAX_CHECKIN_CHARS]
    # its notes to itself are taken out before the message is read, so they are never sent
    said, noted = curiosity_file.aside(words) if record.get("protocol_version") in muse_checkins.WITH_CURIOSITY else (words, [])
    if not deleted:                                     # a reply that may quote a deleted exchange files nothing; neither does one stopped meanwhile (file_turn)
        await shared.file_ledger(db, record, muse_checkins.WITH_LEDGER, shared_ledger.MUSE_CHECKINS, muse_checkins.SONIC, said, len(messages), now)
        await shared.file_notes(db, record, noted, curiosity_file.MUSE_CHECKINS, len(messages), now)
    kind, text, leaving = checkins.read_said(said, not messages)
    parting = {} if leaving is None else {"sonic_done": True, "pass_reason": leaving}     # it said goodbye: Muse may answer, and Sonic takes no more turns
    return kind, text, {"usage": shared._add_usage(record.get("usage") or {}, used), "sonic_calls": calls, **parting}


def peer_lookup(db: Any, key: Dict[str, Any], request_id: str, query: Any, now: Optional[datetime] = None, code: Any = None, outside: Any = None) -> str:
    """Muse's lookup during the turn it holds: the answer, which is also kept on the request for the study. Raises muse_link.Refused. Blocking."""
    now = now or datetime.now(timezone.utc)
    request = muse_link.claimed_checkin(db, key, request_id, now)
    record = muse_checkins.open_record(db, key["username"]) if request else None
    if not record or record.get("request_id") != str(request_id) or checkin_tools.LOOK_UP not in (request.get("tools") or []):
        raise muse_link.Refused("not_claimable", "That request is not there, or has no lookup.")
    if code is not None:
        if peer_code.NAME not in request["tools"] or not record.get("code_repo"):
            raise muse_link.Refused("not_claimable", "That request is not there, or has no lookup.")
        text = peer_code.for_peer(key["username"], record["code_repo"], code, lambda: muse_link.take_lookup(db, key["username"], str(request_id), peer_code.MAX_LOOKS, "codes_made"),
                                  lambda made: muse_link.add_lookup(db, key["username"], str(request_id), made), now.isoformat())
        if text != peer_code.USED_UP:
            _count("muse_peer_code_read")
        return text
    if outside is not None:
        if peer_outside.NAME not in request["tools"]:
            raise muse_link.Refused("not_claimable", "That request is not there, or has no lookup.")
        text = peer_outside.for_peer(key["username"], record.get("code_repo") or "", outside, request.get("lookups"),
                                     lambda: muse_link.take_lookup(db, key["username"], str(request_id), peer_outside.MAX_LOOKS, "outside_made"),
                                     lambda made: muse_link.add_lookup(db, key["username"], str(request_id), made), now.isoformat())
        if text != peer_outside.USED_UP:
            _count("muse_peer_outside_read")
        return text
    if not muse_link.take_lookup(db, key["username"], str(request_id), checkin_tools.MAX_LOOKUPS):
        return checkin_tools.USED_UP
    asked = str(query or "")[:checkin_tools.QUERY_CHARS]
    text, ids = muse_checkins.look_up(db, key["username"], record["_id"], str(record.get("sonic_arm") or ""), asked)
    muse_link.add_lookup(db, key["username"], str(request_id), {"query": asked, "result": shared_ledger.referred(text), "ids": ids, "at": now.isoformat()})
    _count("muse_checkin_lookup_peer")
    return text


async def _send(db: Any, record: Dict[str, Any], messages: List[Dict[str, Any]], words: str, now: datetime, **asked: Any) -> str:
    """Records Sonic's message and the request that will carry it, then queues it: after a restart in between, the record still knows which request is its own."""
    username = record["username"]
    messages = [*messages, {"n": len(messages) + 1, "from": muse_checkins.SONIC, "text": words, "origin": "assistant_generated", "at": now}]
    request_id = uuid.uuid4().hex[:16]
    request_ids = [*(record.get("request_ids") or []), request_id]
    opened_by = record.get("opened_by") or muse_checkins.SONIC
    first = {} if record.get("opened_by") else {"decision": "send", "opened_by": muse_checkins.SONIC}          # Sonic's own decision is only about starting
    if not await asyncio.to_thread(muse_checkins.update, db, username, record["_id"], now, status=checkins.QUEUED, messages=messages, request_id=request_id, request_ids=request_ids, **first, **asked):
        return checkins.STOPPED                        # switched off or deleted while Sonic was writing: nothing is sent
    earlier = await _earlier(db, record)               # read now, so one deleted while Sonic wrote is not in it
    target = muse_checkins.peer_prompt(earlier, messages, await shared.ledger_for(db, record, muse_checkins.WITH_LEDGER, now))
    opening = "opened" if opened_by == muse_checkins.MUSE else ""
    try:
        await asyncio.to_thread(muse_link.create_checkin, db, username, target, request_id, now, _peer_tools(record), muse_link.CHECKIN, opening)
    except muse_link.Refused:
        return await _finish(db, record, checkins.FAILED, checkins.NO_PEER, now, messages=messages[:-1])      # never sent, so not listed as said
    call = {"who": muse_checkins.MUSE, "instruction": muse_link.instruction(muse_link.CHECKIN, opening, _peer_tools(record)), "rules": muse_link.CHECKIN_RULES, "prompt": target, "at": now.isoformat()}
    if not await asyncio.to_thread(muse_checkins.keep_peer, db, username, record["_id"], now, call=call):
        await asyncio.to_thread(muse_link.cancel, db, username, request_id, now)                # stopped in the moment between the two
        return checkins.STOPPED
    await asyncio.to_thread(_count, "muse_checkin_sent")
    return "sent"


async def offer(db: Any, settings: Dict[str, Any], now: datetime, spend: shared.MaySpend = shared.may_spend, write: shared.Write = shared.write_as_sonic) -> str:
    """Today's chance, if its moment has come: recorded first, then put to Sonic. Returns what happened in a word."""
    username = settings["username"]
    local = local_now(settings.get("tz"), now)
    day = local.date().isoformat()
    if await asyncio.to_thread(muse_checkins.for_day, db, username, day):
        return "done_today"
    hour, minute = checkins.moment(settings["seed"], day)
    if (local.hour, local.minute) < (hour, minute):
        return "early"
    ready = local.hour < checkins.CLOSE_HOUR and await asyncio.to_thread(muse_link.can_take_checkin, db, username, now)
    if not ready:
        if local.hour < checkins.CLOSE_HOUR:
            return "no_peer_yet"
        since = local_now(settings.get("tz"), muse_link._aware(settings.get("since")) or now)
        if since.date() == local.date() and since.hour >= checkins.CLOSE_HOUR:
            return "switched_on_too_late"
        if await asyncio.to_thread(muse_checkins.create, db, muse_checkins.new_record(username, day, checkins.SKIPPED, checkins.NO_PEER, now, **shared._made_by(settings))):
            await asyncio.to_thread(_count, "muse_checkin_no_peer")
        return checkins.NO_PEER
    if not await asyncio.to_thread(spend, username):
        if await asyncio.to_thread(muse_checkins.create, db, muse_checkins.new_record(username, day, checkins.SKIPPED, checkins.BUDGET, now, **shared._made_by(settings))):
            await asyncio.to_thread(_count, "muse_checkin_budget")
        return checkins.BUDGET
    return await _invite(db, settings, day, day, checkins.SCHEDULED, now, write)


async def run_by_hand(db: Any, settings: Dict[str, Any], now: datetime, write: shared.Write = shared.write_as_sonic) -> str:
    username = settings["username"]
    day = local_now(settings.get("tz"), now).date().isoformat()
    key = await asyncio.to_thread(muse_checkins.manual_key, db, username, day)
    return await _invite(db, settings, day, key, checkins.MANUAL, now, write)


async def _invite(db: Any, settings: Dict[str, Any], day: str, key: str, trigger: str, now: datetime, write: shared.Write) -> str:
    """One chance, recorded before Sonic is asked, and carried as far as the message Muse is waiting to be given."""
    username = settings["username"]
    index = await asyncio.to_thread(muse_checkins.invited_count, db, username)
    arm = muse_checkins.arm(settings["seed"], index)
    speaker = shared.model_for(arm)
    code_repo = await asyncio.to_thread(peer_code.repo_for, username)
    record = muse_checkins.new_record(username, day, checkins.PROPOSED, "", now, invited=True, index=index, phase=muse_checkins.phase(index), seed=settings["seed"], history_ids=[],
                                      sonic_arm=arm, sonic_model=speaker, prompt_version=muse_checkins.prompt_version(), key=key, trigger=trigger, tools=list(checkin_tools.ALLOWED), looked_up=[], **shared._made_by(settings),
                                      first=checkins.who_first(settings["seed"], key, muse_checkins.MUSE), opened_by="", code_repo=code_repo, outside=True)
    _, record["history_ids"] = await asyncio.to_thread(muse_checkins.history, db, username, record["_id"], None, arm)
    if not await asyncio.to_thread(_make_record, db, record):
        return "done_today"
    current = await asyncio.to_thread(muse_checkins.settings, db, username)    # the switch, read again: a switch-off before the record was there found nothing to stop
    if not current:                                    # cleared altogether
        await asyncio.to_thread(muse_checkins.drop, db, username, record["_id"])
        return checkins.STOPPED
    if not current.get("on"):
        return await cancel(db, record, now)
    await asyncio.to_thread(_count, "muse_checkin_offered")
    if record["first"] == muse_checkins.MUSE:
        return await _offer_peer(db, record, now)
    return await _offer_sonic(db, record, now, write)


async def _offer_peer(db: Any, record: Dict[str, Any], now: datetime) -> str:
    """Offers Muse the start: a request with no message of Sonic's. What it replies is read by `_take_opening` on a later look."""
    username = record["username"]
    request_id = uuid.uuid4().hex[:16]
    request_ids = [*(record.get("request_ids") or []), request_id]
    # saved before it is queued, as a message is: after a restart in between, the record knows which request is its own
    if not await asyncio.to_thread(muse_checkins.update, db, username, record["_id"], now, status=checkins.QUEUED, peer_offered=True, peer_opening=True, request_id=request_id, request_ids=request_ids):
        return checkins.STOPPED
    target = muse_checkins.peer_prompt(await _earlier(db, record), [], await shared.ledger_for(db, record, muse_checkins.WITH_LEDGER, now))
    try:
        await asyncio.to_thread(muse_link.create_checkin, db, username, target, request_id, now, _peer_tools(record), muse_link.CHECKIN, "offered")
    except muse_link.Refused:
        if record.get("decision") == "pass":                   # Sonic had its turn: nobody started
            return await _finish(db, record, checkins.SKIPPED, checkins.DECLINED, now)
        return await _finish(db, record, checkins.FAILED, checkins.NO_PEER, now)
    call = {"who": muse_checkins.MUSE, "instruction": muse_link.instruction(muse_link.CHECKIN, "offered", _peer_tools(record)), "rules": muse_link.CHECKIN_RULES, "prompt": target, "at": now.isoformat()}
    if not await asyncio.to_thread(muse_checkins.keep_peer, db, username, record["_id"], now, call=call):
        await asyncio.to_thread(muse_link.cancel, db, username, request_id, now)                # stopped in the moment between the two
        return checkins.STOPPED
    return "offered"


async def _offer_sonic(db: Any, record: Dict[str, Any], now: datetime, write: shared.Write) -> str:
    """Offers Sonic the start. A pass hands the chance to Muse, unless it already had it."""
    kind, words, asked = await _ask(db, record, [], write, now)
    if kind == "none":
        return await _finish(db, record, checkins.FAILED, checkins.ERROR, now, **asked)
    if kind == "pass":
        declined = {"decision": "pass", "pass_reason": words, **asked}
        if not await asyncio.to_thread(muse_checkins.update, db, record["username"], record["_id"], now, **declined):
            return checkins.STOPPED
        await asyncio.to_thread(_count, "muse_checkin_passed")                 # once it is on record
        if record.get("peer_offered"):
            return await _finish(db, {**record, **declined}, checkins.SKIPPED, checkins.DECLINED, now)
        return await _offer_peer(db, {**record, **declined}, now)
    return await _send(db, record, [], words, now, **asked)


async def _take_opening(db: Any, record: Dict[str, Any], view: Dict[str, Any], now: datetime, spend: shared.MaySpend, write: shared.Write) -> Tuple[Optional[str], Dict[str, Any]]:
    """Muse answered the offer to start. Returns (what happened, or None when it opened and Sonic's turn comes; the record as it now is)."""
    username = record["username"]
    result = view.get("result") or {}
    raw = str(result.get("reply") or "")
    rest, moves = shared_ledger.split(raw)
    written = shared_ledger.lines(moves)
    kind, text = ("send", written) if moves and not rest else checkins.read_opening(rest)
    if kind == "send" and moves and rest:
        text = shared_ledger.under(text, moves, sonnet_link.TEXT_CHARS)
    ended = bool(result.get("end"))
    if kind not in ("send", "pass") and not ended:
        return await _finish(db, record, checkins.FAILED, checkins.ERROR, now), record
    fields: Dict[str, Any] = {"request_id": "", "delivered": False, "peer_opening": False}          # `delivered` is about Sonic's message, and there is none yet
    if kind == "send":
        fields.update(opened_by=muse_checkins.MUSE, messages=[{"n": 1, "from": muse_checkins.MUSE, "text": text, "origin": "assistant_generated", "at": now}])
        if ended:
            fields["peer_done"] = True
    else:
        fields.update(peer_passed=True, peer_pass_reason=text if kind == "pass" else "")
    if not await asyncio.to_thread(muse_checkins.keep_peer, db, username, record["_id"], now, answer={"reply": raw, "end": ended}, lookups=view.get("lookups"), **fields):
        return "changed", record
    record = {**record, **fields}
    await shared.file_ledger(db, record, muse_checkins.WITH_LEDGER, shared_ledger.MUSE_CHECKINS, muse_checkins.MUSE, raw, 1, now, muse_link.REPLY_CHARS)
    if kind == "send":
        await asyncio.to_thread(_count, "muse_checkin_peer_opened")
        return None, record
    await asyncio.to_thread(_count, "muse_checkin_peer_passed")
    if record.get("decision") == "pass":
        return await _finish(db, record, checkins.SKIPPED, checkins.DECLINED, now), record
    if not await asyncio.to_thread(muse_checkins.update, db, username, record["_id"], now, status=checkins.PROPOSED):
        return checkins.STOPPED, record
    if not await asyncio.to_thread(spend, username):
        await asyncio.to_thread(_count, "muse_checkin_budget")
        return await _finish(db, record, checkins.SKIPPED, checkins.BUDGET, now), record
    return await _offer_sonic(db, record, now, write), record


async def _take_reply(db: Any, record: Dict[str, Any], view: Dict[str, Any], now: datetime) -> Tuple[Optional[str], Dict[str, Any]]:
    """Muse has answered the pending request: keeps its words. Returns (how the exchange ended, or None when it goes on; the record as it now is)."""
    result = view.get("result") or {}
    raw = str(result.get("reply") or "")
    rest, moves = shared_ledger.split(raw)
    written = shared_ledger.lines(moves)
    words, farewell = checkins.split_farewell(rest)
    kind, text = ("send", written) if moves and not rest else checkins.read_reply(words)
    if kind == "send" and moves and rest:
        text = shared_ledger.under(text, moves, sonnet_link.TEXT_CHARS)
    ended = bool(result.get("end")) or farewell is not None
    messages = list(record.get("messages") or [])
    turn = len(messages) + 1
    fields: Dict[str, Any] = {"request_id": "", "delivered": True}
    if farewell:
        fields["peer_pass_reason"] = farewell
    if kind == "send":
        messages.append({"n": len(messages) + 1, "from": muse_checkins.MUSE, "text": text, "origin": "assistant_generated", "at": now})
        fields["messages"] = messages
        if ended:
            fields["peer_done"] = True
    if not await asyncio.to_thread(muse_checkins.keep_peer, db, record["username"], record["_id"], now, answer={"reply": raw, "end": bool(result.get("end"))}, lookups=view.get("lookups"), **fields):
        return "changed", record
    record = {**record, **fields}
    await shared.file_ledger(db, record, muse_checkins.WITH_LEDGER, shared_ledger.MUSE_CHECKINS, muse_checkins.MUSE, raw, turn, now, muse_link.REPLY_CHARS)
    if kind == "send":
        await asyncio.to_thread(_count, "muse_checkin_reply")
        return None, record
    if kind == "pass" or ended:
        more = {} if kind != "pass" else {"peer_passed": True, "peer_pass_reason": text}
        return await _finish(db, record, checkins.COMPLETED, checkins.CONCLUDED, now, ended_by="peer", **more), record
    return await _finish(db, record, checkins.FAILED, checkins.ERROR, now), record


async def _keep_searches(db: Any, record: Dict[str, Any], view: Optional[Dict[str, Any]], now: datetime) -> None:
    """Muse took the turn and gave no answer (it failed, ran out of time or was stopped): what it looked up, and that it was reached, are still part of the study record."""
    if view and view.get("claims"):
        await asyncio.to_thread(muse_checkins.keep_peer, db, record["username"], record["_id"], now, lookups=view.get("lookups"), delivered=True)


async def advance(db: Any, record: Dict[str, Any], now: datetime, spend: shared.MaySpend = shared.may_spend, write: shared.Write = shared.write_as_sonic) -> str:
    """Moves an open exchange on: keeps what Muse said, gives Sonic its turn, or closes the record the way the request closed."""
    username = record["username"]
    recent = (muse_link._aware(record.get("updated_at")) or now) > now - timedelta(minutes=shared.STUCK_MINUTES)
    if record.get("status") == checkins.PROPOSED:
        return "deciding" if recent else await _finish(db, record, checkins.FAILED, checkins.ERROR, now)
    if record.get("request_id"):
        view = await asyncio.to_thread(muse_link.get_request, db, username, record["request_id"], now)
        if view is None:                               # recorded just before the request is saved, and another server may be in between (a deploy)
            return "waiting" if recent else await _finish(db, record, checkins.FAILED, checkins.ERROR, now)
        state = view["status"]
        if state in muse_link.OPEN_STATES:
            status = checkins.AWAITING if state == muse_link.CLAIMED else checkins.QUEUED
            if status != record.get("status"):
                await asyncio.to_thread(muse_checkins.update, db, username, record["_id"], now, status=status, delivered=record.get("delivered") or state == muse_link.CLAIMED)
            return "waiting"
        if state != muse_link.DONE:
            await _keep_searches(db, record, view, now)
        if state == muse_link.EXPIRED:
            return await _finish(db, record, checkins.EXPIRED, checkins.TIMEOUT if view.get("claims") else checkins.NO_PEER, now)
        if state == muse_link.CANCELLED:
            return await _finish(db, record, checkins.CANCELLED, checkins.STOPPED, now)
        if state != muse_link.DONE:
            return await _finish(db, record, checkins.FAILED, checkins.ERROR, now, peer_error=view.get("error") or "")
        if record.get("peer_opening"):
            ended, record = await _take_opening(db, record, view, now, spend, write)
        else:
            ended, record = await _take_reply(db, record, view, now)
        if ended:
            return ended
    messages = record.get("messages") or []
    if not messages or messages[-1].get("from") != muse_checkins.MUSE:          # nothing pending and nothing to answer: a send that was cut off
        return "waiting" if recent else await _finish(db, record, checkins.FAILED, checkins.ERROR, now)
    if record.get("sonic_done"):                       # Muse has answered the goodbye
        return await _finish(db, record, checkins.COMPLETED, checkins.CONCLUDED, now, ended_by="sonic")
    if record.get("peer_done"):
        return await _finish(db, record, checkins.COMPLETED, checkins.CONCLUDED, now, ended_by="peer")
    if sum(1 for m in messages if m.get("from") == muse_checkins.SONIC) >= muse_checkins.MESSAGES_EACH:
        return await _finish(db, record, checkins.COMPLETED, checkins.CAP, now)
    if not await asyncio.to_thread(spend, username):
        await asyncio.to_thread(_count, "muse_checkin_budget")
        return await _finish(db, record, checkins.COMPLETED, checkins.BUDGET, now)
    kind, words, asked = await _ask(db, record, messages, write, now)
    if kind == "send" and sum(1 for m in messages if m.get("from") == muse_checkins.MUSE) >= muse_checkins.MESSAGES_EACH:          # Muse started and has written its three: this one ends it
        last = {"n": len(messages) + 1, "from": muse_checkins.SONIC, "text": words, "origin": "assistant_generated", "at": now}
        return await _finish(db, record, checkins.COMPLETED, checkins.CAP, now, messages=[*messages, last], **asked)
    if kind == "send":
        return await _send(db, {**record, **asked}, messages, words, now, **asked)
    if kind == "none":
        return await _finish(db, record, checkins.FAILED, checkins.ERROR, now, **asked)
    asked.update(sonic_done=True, pass_reason=words)
    return await _finish(db, record, checkins.COMPLETED, checkins.CONCLUDED, now, ended_by="sonic", **asked)


async def tick(db: Any, settings: Dict[str, Any], now: Optional[datetime] = None, spend: shared.MaySpend = shared.may_spend, write: shared.Write = shared.write_as_sonic) -> str:
    """One look for one person who has it on."""
    now = now or datetime.now(timezone.utc)
    record = await asyncio.to_thread(muse_checkins.open_record, db, settings["username"])
    if record:
        return await advance(db, record, now, spend, write)
    if settings.get("run_asked_at") and checkins.run_asked(await asyncio.to_thread(muse_checkins.settings, db, settings["username"]), now):
        if not await asyncio.to_thread(run_refusal, db, settings["username"], now, spend):
            return await run_by_hand(db, settings, now, write)
        await asyncio.to_thread(muse_checkins.clear_run, db, settings["username"])
    return await offer(db, settings, now, spend, write)


async def pass_once(db: Any, allowed: Callable[[str], bool], now: Optional[datetime] = None, spend: shared.MaySpend = shared.may_spend, write: shared.Write = shared.write_as_sonic) -> bool:
    """One pass over everyone who has it on. True while some exchange is open, so the next pass comes soon."""
    open_somewhere = False
    for settings in await asyncio.to_thread(muse_checkins.turned_on, db):
        username = settings.get("username")
        try:
            if not await asyncio.to_thread(allowed, username):
                record = await asyncio.to_thread(muse_checkins.open_record, db, username)
                if record:
                    await cancel(db, record, now or datetime.now(timezone.utc))
                continue
            await tick(db, settings, now, spend, write)
            open_somewhere = bool(await asyncio.to_thread(muse_checkins.open_record, db, username)) or open_somewhere
        except Exception as problem:
            logger.warning("[muse-checkins] a pass failed (%s).", type(problem).__name__)
    try:                                               # an exchange left open for someone who has it off is closed, not left waiting for good
        for record in await asyncio.to_thread(muse_checkins.all_open, db):
            if not (await asyncio.to_thread(muse_checkins.settings, db, record.get("username"))).get("on"):
                await cancel(db, record, now or datetime.now(timezone.utc))
    except Exception as problem:
        logger.warning("[muse-checkins] closing what was left open failed (%s).", type(problem).__name__)
    return open_somewhere


async def run_schedule(get_db: Callable[[], Any], allowed: Callable[[str], bool]) -> None:
    global _wake
    if not shared.runs_here():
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
            logger.warning("[muse-checkins] the schedule could not look (%s).", type(problem).__name__)
        await shared._pause(_wake, shared.WAITING_SECONDS if soon else shared.IDLE_SECONDS)
