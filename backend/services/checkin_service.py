"""Runs the check-ins (backend/utils/checkins.py): offers today's chance, carries the exchange over the home Sonnet link, and keeps the record.

Sonic's side is a plain model call with no tools: the only thing that can happen is that this module sends its words to home Sonnet. Nothing said on either side
is put in a log line.

Which model speaks as Sonic: Gemini Flash or Claude Haiku, set for each chance with the condition (checkins.cell). Each record names the one that spoke, and one
exchange keeps one model from start to end.

The schedule runs on the deployed server only: a local one on the same database would take up the same chances.
"""
import asyncio
import logging
import os
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from backend.utils import budget_guard, checkin_chats, checkin_tools, checkins, curiosity_file, llm_usage, own_things, peer_code, peer_outside, shared_ledger, sonnet_link
from backend.utils.self_counters import record_turn_counts
from backend.utils.time_utils import local_now

logger = logging.getLogger("SASS Logger")

FIRST_DELAY_SECONDS = 60.0
WAITING_SECONDS = 15.0                                 # while an exchange is open
IDLE_SECONDS = 300.0
STUCK_MINUTES = 5                                      # a chance still undecided after this long was cut off (a restart mid-call)
MAX_REPLY_TOKENS = 800

# Why Run now is refused, as the person reads it.
NOT_ON = "Switch check-ins on first."
STILL_GOING = "An exchange is still going. Wait for it to finish."
NO_WORKER = "Home Sonnet is not there. Start the home worker first."
LOW_POWER = "Check-ins are paused while Sonic is in low-power mode."
ENOUGH = f"That is {checkins.MANUAL_PER_DAY} runs in 24 hours, the most for now."

Write = Callable[..., Awaitable[Tuple[str, Dict[str, int]]]]     # (model, system, prompt, lookup=None) -> (words, tokens used)
MaySpend = Callable[[str], bool]

_models: Dict[str, Any] = {}
_wake: Optional[asyncio.Event] = None                   # set while the schedule runs, so a press does not wait out its pause
_press = threading.Lock()                              # a press is checked and noted, and a chance's record made, one at a time


def model_for(arm: str) -> str:
    if arm == "haiku":
        from backend.models import claude_llm

        return os.getenv("CHECKIN_HAIKU_MODEL", "").strip() or claude_llm.DEFAULT_MODEL
    from backend.models import models

    return os.getenv("CHECKIN_FLASH_MODEL", "").strip() or models.stream_llm.model_name


def runs_here() -> bool:
    """Whether this server takes the check-ins: the deployed one does. CHECKINS_SCHEDULE=true or false says otherwise (a deployment elsewhere, or trying it on a local server); a value that is neither changes nothing."""
    chosen = os.getenv("CHECKINS_SCHEDULE", "").strip().lower()
    if chosen in ("true", "1", "yes", "on"):
        return True
    if chosen in ("false", "0", "no", "off"):
        return False
    return bool(os.getenv("RENDER") or os.getenv("RENDER_GIT_COMMIT"))


def _make(name: str) -> Any:
    """The model, with NO fallback: a day answered by another model would not be the same experiment."""
    if name.startswith("claude"):
        from backend.models import claude_llm

        return claude_llm.ClaudeLLM(model_name=name, fallback=None, effort="low", thinking_off=True, max_tokens=MAX_REPLY_TOKENS, drop_block=False)
    from backend.models import models

    return models.LazyLLM(model_name=name, fallback_model=None, temperature=0.7, thinking_level="minimal")


async def write_as_sonic(name: str, system: str, prompt: str, lookup: Optional[checkin_tools.Lookup] = None) -> Tuple[str, Dict[str, int]]:
    """Sonic's words for one turn. Without `lookup` it is one plain call. With it the model may call the allowed tools first; each step is one more call."""
    from langchain_core.messages import HumanMessage, SystemMessage

    if name not in _models:
        _models[name] = _make(name)
    conversation: List[Any] = [SystemMessage(content=system), HumanMessage(content=prompt)]
    used: Dict[str, int] = {}
    try:
        return await _converse(name, conversation, lookup, used)
    except Exception as problem:
        problem.used = used                              # type: ignore[attr-defined]  # what was spent before it failed still counts
        raise


async def _converse(name: str, conversation: List[Any], lookup: Optional[checkin_tools.Lookup], used: Dict[str, int]) -> Tuple[str, Dict[str, int]]:
    from langchain_core.messages import ToolMessage

    for _ in range(lookup.steps + 2 if lookup else 1):     # the lookups, one refused extra, then the words
        reply = await (_models[name].ainvoke_tools(conversation, lookup.declarations) if lookup else _models[name].ainvoke(conversation))
        for key, value in (llm_usage.usage_of(reply) or {}).items():
            if isinstance(value, int):
                used[key] = used.get(key, 0) + value
        wanted = getattr(reply, "tool_calls", None) if lookup else None
        if not wanted:
            break
        conversation.append(reply)
        for call in wanted:
            found = await lookup(str(call.get("name")), call.get("args"))
            conversation.append(ToolMessage(content=found, tool_call_id=str(call.get("id") or ""), name=str(call.get("name"))))
    else:                                                # out of steps and still asking: any words beside that are about looking, not the message
        raise RuntimeError("still looking up")
    content = reply.content
    words = content if isinstance(content, str) else "".join(part if isinstance(part, str) else str(part.get("text", "")) for part in content if isinstance(part, str) or part.get("type") == "text")
    if words.lstrip().startswith(("[System Note:", "[DEV_MODE]")):      # the Gemini wrapper answers an overload with a note in place of a reply: those are not Sonic's words
        raise RuntimeError("no real reply")
    return words, used


def _peer_tools(record: Dict[str, Any]) -> List[str]:
    """What home Sonnet's turns may use: the record's search, and the code when its worker could read it as the chance began."""
    return [*record["tools"], *([peer_code.NAME] if record.get("peer_code") else []), *([peer_outside.NAME] if record.get("peer_outside") else [])]


def may_spend(username: str) -> bool:
    """A check-in is an optional extra: it stops in low-power mode, on the shared budget or the person's own."""
    return (budget_guard.allows("checkins", budget_guard.current_state())
            and budget_guard.allows("checkins", budget_guard.current_state(username=username)))


def _count(key: str, amount: int = 1) -> None:
    record_turn_counts({key: amount})


async def ledger_for(db: Any, record: Dict[str, Any], versions: Tuple[str, ...], now: datetime) -> str:
    """The shared ledger as this turn is shown it; "" for an exchange begun before there was one."""
    if record.get("protocol_version") not in versions:
        return ""
    return await asyncio.to_thread(shared_ledger.block, db, record["username"], now)


async def file_ledger(db: Any, record: Dict[str, Any], versions: Tuple[str, ...], group: str, who: str, said: Any, turn: int, now: datetime, limit: int = 0) -> None:
    """Does what the ledger lines of one turn ask (backend/utils/shared_ledger.py). Filing a turn again changes nothing. A failure is logged by its kind and costs only the lines, not the turn."""
    moves = shared_ledger.split(shared_ledger.uncut(said, limit))[1] if record.get("protocol_version") in versions else []
    if moves:
        try:
            done = await asyncio.to_thread(shared_ledger.file_turn, db, record["username"], who, moves, group, record["_id"], f"{who}:{turn}", now)
            for key, amount in done.items():
                await asyncio.to_thread(_count, key, amount)
        except Exception as problem:
            logger.warning("[ledger] filing a check-in's lines failed (%s).", type(problem).__name__)


async def notes_for(db: Any, record: Dict[str, Any], versions: Tuple[str, ...], now: datetime) -> str:
    """Sonic's curiosity.md as this turn is shown it (backend/utils/curiosity_file.py); "" for an exchange begun before there was one."""
    if record.get("protocol_version") not in versions:
        return ""
    shown = await asyncio.to_thread(curiosity_file.block, db, record["username"], now)
    if curiosity_file.listed(shown):
        await asyncio.to_thread(_count, "curiosity_file_shown")
    return shown


async def chats_for(db: Any, record: Dict[str, Any], versions: Tuple[str, ...], now: datetime) -> str:
    """Sonic's own recent chats as this turn is shown them (backend/utils/checkin_chats.py); "" for an exchange begun before it was shown any. Never for the other side."""
    if record.get("protocol_version") not in versions:
        return ""
    shown = await asyncio.to_thread(checkin_chats.block, db, record["username"], now)
    if shown:
        await asyncio.to_thread(_count, "checkin_chats_shown")
    return shown


async def file_notes(db: Any, record: Dict[str, Any], moves: List[curiosity_file.Move], group: str, turn: Any, now: datetime) -> None:
    """Does what the curiosity lines of one of Sonic's turns ask. A failure is logged by its kind and costs only the lines, not the turn."""
    if moves:
        try:
            done = await asyncio.to_thread(curiosity_file.file_turn, db, record["username"], moves, group, record["_id"], str(turn), now)
            for key, amount in done.items():
                await asyncio.to_thread(_count, key, amount)
        except Exception as problem:
            logger.warning("[curiosity] filing a turn's lines failed (%s).", type(problem).__name__)


async def _file_sonnets(db: Any, record: Dict[str, Any], messages: List[Dict[str, Any]], now: datetime) -> None:
    """Files each of home Sonnet's messages once, noted on the record. Read again on a later look, a line that could not be done the first time would be done once its number existed: an agreement with an
    entry it had never seen."""
    if record.get("protocol_version") not in checkins.WITH_LEDGER:
        return
    done = list(record.get("ledger_filed") or [])
    new = [m for m in messages if m.get("from") == sonnet_link.SONNET and f"{record.get('thread_id')}:{m.get('n')}" not in done]
    if not new:
        return
    done += [f"{record.get('thread_id')}:{m.get('n')}" for m in new]
    if not await asyncio.to_thread(checkins.update, db, record["username"], record["_id"], now, ledger_filed=done):
        return                                          # stopped or deleted meanwhile
    record["ledger_filed"] = done
    for message in new:
        await file_ledger(db, record, checkins.WITH_LEDGER, shared_ledger.SONNET_CHECKINS, sonnet_link.SONNET, message.get("text"), message.get("n"), now)


def _made_by(settings: Dict[str, Any]) -> Dict[str, str]:
    return {"tz": settings.get("tz") or "", "code_version": os.getenv("RENDER_GIT_COMMIT", "")[:12]}


def _add_usage(total: Dict[str, int], used: Dict[str, int]) -> Dict[str, int]:
    out = dict(total or {})
    out["calls"] = out.get("calls", 0) + 1
    for key, value in (used or {}).items():
        if isinstance(value, int):
            out[key] = out.get(key, 0) + value
    return out


def _kept(thread: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The thread's messages as the record keeps them: the exact words, who said them and when (the link's own copy goes after a week)."""
    return [{"n": m.get("n"), "from": m.get("from"), "text": m.get("text"), "origin": "assistant_generated", "at": datetime.fromisoformat(m["at"])} for m in thread.get("messages") or []]


async def _finish(db: Any, record: Dict[str, Any], status: str, reason: str, now: datetime, **fields: Any) -> str:
    if not await asyncio.to_thread(checkins.update, db, record["username"], record["_id"], now, status=status, end_reason=reason, **fields):
        return reason                                  # stopped or deleted meanwhile: nothing was recorded, so nothing is counted
    if status == checkins.COMPLETED:                   # a pass is counted when it is made, by whoever made it
        await asyncio.to_thread(_count, "checkin_completed")
    elif status in (checkins.FAILED, checkins.EXPIRED):
        await asyncio.to_thread(_count, "checkin_failed")
    return reason


async def cancel(db: Any, record: Dict[str, Any], now: datetime) -> str:
    """Stops an open exchange: nothing home Sonnet says later is kept."""
    record = await asyncio.to_thread(checkins.get, db, record["username"], record["_id"]) or record          # the thread it is on now, which may be a later one
    if record.get("thread_id"):
        await asyncio.to_thread(sonnet_link.cancel, db, record["username"], record["thread_id"], now)
    return await _finish(db, record, checkins.CANCELLED, checkins.STOPPED, now)


def page(db: Any, username: str) -> Dict[str, Any]:
    """What the Connections page shows. Blocking."""
    current = checkins.settings(db, username)
    return {"on": bool(current.get("on")), "peer_ready": sonnet_link.checkin_ready(db, username), "run_asked": checkins.run_asked(current, datetime.now(timezone.utc)), "items": checkins.listing(db, username)}


def run_refusal(db: Any, username: str, now: datetime, spend: MaySpend = may_spend) -> str:
    """Why a check-in cannot be started by hand right now, or "". A refusal records nothing: it is not one of the chances being studied. Blocking."""
    if not checkins.settings(db, username).get("on"):
        return NOT_ON
    if checkins.open_record(db, username):
        return STILL_GOING
    if not sonnet_link.checkin_ready(db, username, now):
        return NO_WORKER
    if checkins.manual_count(db, username, now - timedelta(hours=24)) >= checkins.MANUAL_PER_DAY:
        return ENOUGH
    try:
        sonnet_link.ensure_room(db, username, sonnet_link.CHECKIN, now)
    except sonnet_link.Refused as refused:
        return str(refused)
    return "" if spend(username) else LOW_POWER


def nudge() -> None:
    if _wake is not None:
        _wake.set()


async def ask_run(db: Any, username: str, now: Optional[datetime] = None, spend: MaySpend = may_spend) -> str:
    """Run now was pressed: "" when the schedule will run one, or why not."""
    now = now or datetime.now(timezone.utc)
    refused = await asyncio.to_thread(_note_press, db, username, now, spend)
    if not refused:
        nudge()
    return refused


def _note_press(db: Any, username: str, now: datetime, spend: MaySpend) -> str:
    with _press:
        refused = run_refusal(db, username, now, spend)
        if not refused:
            checkins.ask_run(db, username, now)
    return refused


def _make_record(db: Any, record: Dict[str, Any]) -> bool:
    """Makes the chance's record. A press stays noted until its record is there, so the page never sees neither, and a second press cannot slip between them. Blocking."""
    with _press:
        made = checkins.create(db, record)
        if made and record.get("trigger") == checkins.MANUAL:
            checkins.clear_run(db, record["username"])
    return made


async def switch(db: Any, username: str, on: bool, tz: Any) -> Dict[str, Any]:
    await asyncio.to_thread(checkins.set_on, db, username, on, tz)
    if not on:
        record = await asyncio.to_thread(checkins.open_record, db, username)
        if record:
            await cancel(db, record, datetime.now(timezone.utc))
    return await asyncio.to_thread(page, db, username)


async def remove(db: Any, username: str, key: Optional[str]) -> int:
    """Deletes one exchange, or all of them. An open one's thread goes with it, so nothing said later is kept."""
    wanted = None if key is None else checkins.record_id(username, key)
    return await asyncio.to_thread(checkins.delete, db, username, wanted)


async def _ask(db: Any, record: Dict[str, Any], messages: List[Dict[str, Any]], write: Write, now: datetime) -> Tuple[str, str, Dict[str, Any]]:
    """Sonic's turn: what it decided ("send", "pass" or "none"), its words, and what the record gains: the token counts, and exactly what Sonic was sent."""
    earlier = ""
    if record.get("history_ids"):                      # empty only when there is nothing earlier
        earlier, _ = await asyncio.to_thread(checkins.history, db, record["username"], record["_id"], record["history_ids"])
    own = await asyncio.to_thread(own_things.block, db, now) if record.get("protocol_version") in checkins.WITH_OWN else ""          # one begun under an earlier version goes on without it
    code = peer_code.about(record["code_repo"], "Home Sonnet" if record.get("peer_code") else "") if record.get("code_repo") else ""
    if record.get("outside"):
        code += peer_outside.about(record.get("code_repo") or "", "Home Sonnet" if record.get("peer_outside") else "")
    system = checkins.system_prompt(bool(earlier), bool(record.get("peer_history")), own, code)
    prompt = checkins.build_prompt(earlier, messages, await ledger_for(db, record, checkins.WITH_LEDGER, now), await notes_for(db, record, checkins.WITH_CURIOSITY, now), await chats_for(db, record, checkins.WITH_CHATS, now))
    calls = [*(record.get("sonic_calls") or []), {"who": sonnet_link.SONIC, "model": record["sonic_model"], "system": system, "prompt": prompt, "at": now.isoformat()}]
    lookup = None
    if record.get("tools"):                            # an exchange begun before there was a tool has none
        lookup = checkin_tools.Lookup(lambda query: checkins.look_up(db, record["username"], record["_id"], str(record.get("sonic_arm") or ""), query), checkin_tools.SONIC_DECLARATION, code=peer_code.reader(record["username"], record),
                                      outside=peer_outside.reader(record["username"], record))
    failed = False
    try:
        words, used = await (write(record["sonic_model"], system, prompt, lookup) if lookup else write(record["sonic_model"], system, prompt))
    except Exception as problem:
        logger.warning("[checkins] Sonic's turn failed (%s).", type(problem).__name__)
        failed, words, used = True, "", getattr(problem, "used", {})     # the lookup steps before it failed were still paid for
    if lookup and lookup.made:
        calls[-1]["lookups"] = lookup.made
        for key, amount in (("checkin_lookup_sonic", lookup.searches), ("peer_code_read", lookup.code_reads), ("peer_outside_read", lookup.outside_reads)):
            if amount:
                await asyncio.to_thread(_count, key, amount)
    # An exchange it was shown, up front or by looking, may have been deleted while it wrote: the copies are then not written back.
    latest = await asyncio.to_thread(checkins.get, db, record["username"], record["_id"])
    deleted = bool(latest and latest.get("history_removed")) or bool(lookup and not await asyncio.to_thread(checkins.still_kept, db, record["username"], lookup.ids))
    if deleted:
        calls = checkins.without_prompts(calls)
    if failed:
        return "none", "", {"usage": _add_usage(record.get("usage") or {}, used), "sonic_calls": calls}
    calls[-1]["reply"] = str(words or "")[:sonnet_link.SENT_PROMPT_CHARS]      # as it came: what follows may strip a PASS line or cut it, and a pass is otherwise only its reason
    # its notes to itself are taken out before the message is read, so they are never sent
    said, noted = curiosity_file.aside(words) if record.get("protocol_version") in checkins.WITH_CURIOSITY else (words, [])
    if not deleted:                                     # a reply that may quote a deleted exchange files nothing; neither does one stopped meanwhile (file_turn)
        await file_ledger(db, record, checkins.WITH_LEDGER, shared_ledger.SONNET_CHECKINS, sonnet_link.SONIC, said, len(messages), now)
        await file_notes(db, record, noted, curiosity_file.SONNET_CHECKINS, len(messages), now)
    kind, text, leaving = checkins.read_said(said, not messages)
    parting = {} if leaving is None else {"sonic_done": True, "pass_reason": leaving}     # it said goodbye: home Sonnet may answer, and Sonic takes no more turns
    return kind, text, {"usage": _add_usage(record.get("usage") or {}, used), "sonic_calls": calls, **parting}


def peer_lookup(db: Any, key: Dict[str, Any], thread_id: str, token: str, query: Any, now: Optional[datetime] = None, code: Any = None, outside: Any = None) -> str:
    """Home Sonnet's lookup during the turn it holds: the answer, which is also kept on the thread for the study. Raises sonnet_link.Refused. Blocking."""
    now = now or datetime.now(timezone.utc)
    thread = sonnet_link.claimed_checkin(db, key, thread_id, token, now)
    record = db[checkins.COLLECTION].find_one({"username": key["username"], "thread_id": str(thread_id)}) if thread else None
    if not record or checkin_tools.LOOK_UP not in (thread.get("tools") or []):
        raise sonnet_link.Refused("not_claimable", "That thread is not there, or has no lookup.")
    turn = len(thread.get("messages") or [])
    if code is not None:
        if peer_code.NAME not in thread["tools"] or not record.get("code_repo"):
            raise sonnet_link.Refused("not_claimable", "That thread is not there, or has no lookup.")
        text = peer_code.for_peer(key["username"], record["code_repo"], code, lambda: sonnet_link.take_lookup(db, key["username"], str(thread_id), turn, peer_code.MAX_LOOKS, "code"),
                                  lambda made: sonnet_link.add_lookup(db, key["username"], str(thread_id), {"turn": turn, **made}), now.isoformat())
        if text != peer_code.USED_UP:
            _count("peer_code_read")
        return text
    if outside is not None:
        if peer_outside.NAME not in thread["tools"]:
            raise sonnet_link.Refused("not_claimable", "That thread is not there, or has no lookup.")
        text = peer_outside.for_peer(key["username"], record.get("code_repo") or "", outside, thread.get("lookups"),
                                     lambda: sonnet_link.take_lookup(db, key["username"], str(thread_id), turn, peer_outside.MAX_LOOKS, "outside"),
                                     lambda made: sonnet_link.add_lookup(db, key["username"], str(thread_id), {"turn": turn, **made}), now.isoformat())
        if text != peer_outside.USED_UP:
            _count("peer_outside_read")
        return text
    if not sonnet_link.take_lookup(db, key["username"], str(thread_id), turn, checkin_tools.MAX_LOOKUPS):
        return checkin_tools.USED_UP
    asked = str(query or "")[:checkin_tools.QUERY_CHARS]
    text, ids = checkins.look_up(db, key["username"], record["_id"], str(record.get("sonic_arm") or ""), asked)
    sonnet_link.add_lookup(db, key["username"], str(thread_id), {"turn": turn, "query": asked, "result": shared_ledger.referred(text), "ids": ids, "at": now.isoformat()})
    _count("checkin_lookup_peer")
    return text


async def offer(db: Any, settings: Dict[str, Any], now: datetime, spend: MaySpend = may_spend, write: Write = write_as_sonic) -> str:
    """Today's chance, if its moment has come: recorded first, then put to Sonic. Returns what happened in a word."""
    username = settings["username"]
    local = local_now(settings.get("tz"), now)
    day = local.date().isoformat()
    if await asyncio.to_thread(checkins.for_day, db, username, day):
        return "done_today"
    hour, minute = checkins.moment(settings["seed"], day)
    if (local.hour, local.minute) < (hour, minute):
        return "early"
    ready = local.hour < checkins.CLOSE_HOUR and await asyncio.to_thread(sonnet_link.checkin_ready, db, username, now)
    if not ready:
        if local.hour < checkins.CLOSE_HOUR:
            return "no_peer_yet"
        since = local_now(settings.get("tz"), sonnet_link._aware(settings.get("since")) or now)
        if since.date() == local.date() and since.hour >= checkins.CLOSE_HOUR:
            return "switched_on_too_late"
        if await asyncio.to_thread(checkins.create, db, checkins.new_record(username, day, checkins.SKIPPED, checkins.NO_PEER, now, **_made_by(settings), **await asyncio.to_thread(sonnet_link.peer_state, db, username, now))):
            await asyncio.to_thread(_count, "checkin_no_peer")
        return checkins.NO_PEER
    if not await asyncio.to_thread(spend, username):
        if await asyncio.to_thread(checkins.create, db, checkins.new_record(username, day, checkins.SKIPPED, checkins.BUDGET, now, **_made_by(settings), **await asyncio.to_thread(sonnet_link.peer_state, db, username, now))):
            await asyncio.to_thread(_count, "checkin_budget")
        return checkins.BUDGET
    return await _invite(db, settings, day, day, checkins.SCHEDULED, now, write)


async def run_by_hand(db: Any, settings: Dict[str, Any], now: datetime, write: Write = write_as_sonic) -> str:
    """A chance the person started: the same as the daily one, at this moment, kept under its own key and marked."""
    username = settings["username"]
    day = local_now(settings.get("tz"), now).date().isoformat()
    key = await asyncio.to_thread(checkins.manual_key, db, username, day)
    return await _invite(db, settings, day, key, checkins.MANUAL, now, write)


async def _invite(db: Any, settings: Dict[str, Any], day: str, key: str, trigger: str, now: datetime, write: Write) -> str:
    """One chance, recorded before Sonic is asked, and carried as far as the message home Sonnet is waiting on."""
    username = settings["username"]
    index = await asyncio.to_thread(checkins.invited_count, db, username)
    condition, arm = checkins.cell(settings["seed"], index)
    speaker = model_for(arm)
    code_repo = await asyncio.to_thread(peer_code.repo_for, username)
    record = checkins.new_record(username, day, checkins.PROPOSED, "", now, invited=True, index=index, condition=condition, phase=checkins.phase(index), seed=settings["seed"], history_ids=[],
                                 sonic_arm=arm, sonic_model=speaker, prompt_version=checkins.prompt_version(), key=key, trigger=trigger, tools=list(checkin_tools.ALLOWED), looked_up=[], **_made_by(settings),
                                 first=checkins.who_first(settings["seed"], key, sonnet_link.SONNET), opened_by="",
                                 code_repo=code_repo, peer_code=bool(code_repo) and await asyncio.to_thread(sonnet_link.code_ready, db, username, now),
                                 outside=True, peer_outside=await asyncio.to_thread(sonnet_link.outside_ready, db, username, now),
                                 **await asyncio.to_thread(sonnet_link.peer_state, db, username, now))
    _, record["history_ids"] = await asyncio.to_thread(checkins.history, db, username, record["_id"], None, arm)
    if not await asyncio.to_thread(_make_record, db, record):
        return "done_today"
    current = await asyncio.to_thread(checkins.settings, db, username)          # the switch, read again: a switch-off before the record was there found nothing to stop
    if not current:                                    # cleared altogether
        await asyncio.to_thread(checkins.drop, db, username, record["_id"])
        return checkins.STOPPED
    if not current.get("on"):
        return await cancel(db, record, now)
    await asyncio.to_thread(_count, "checkin_offered")
    if record["first"] == sonnet_link.SONNET:
        return await _offer_peer(db, record, now)
    return await _offer_sonic(db, record, now, write)


async def _record_for_peer(db: Any, record: Dict[str, Any]) -> str:
    """Home Sonnet is shown the same record; read at the moment of sending, so an exchange deleted while Sonic wrote is not in it."""
    if not record.get("history_ids"):
        return ""
    text, _ = await asyncio.to_thread(checkins.history, db, record["username"], record["_id"], record["history_ids"])
    return text


async def _offer_peer(db: Any, record: Dict[str, Any], now: datetime) -> str:
    """Offers home Sonnet the start: a thread with no message yet. What it replies is read by `_opening` on a later look."""
    username = record["username"]
    shared = await _record_for_peer(db, record)
    thread_id = sonnet_link.new_thread_id()
    threads = [*(record.get("thread_ids") or []), thread_id]
    # saved before it is opened, as a message is: after a restart in between, the record knows which thread is its own
    if not await asyncio.to_thread(checkins.update, db, username, record["_id"], now, status=checkins.QUEUED, peer_offered=True, peer_opening=True, thread_id=thread_id, thread_ids=threads):
        return checkins.STOPPED
    try:
        await asyncio.to_thread(sonnet_link.open_opening, db, username, now, shared, thread_id, _peer_tools(record), await ledger_for(db, record, checkins.WITH_LEDGER, now))
    except sonnet_link.Refused:
        if record.get("decision") == "pass":                   # Sonic had its turn: nobody started
            return await _finish(db, record, checkins.SKIPPED, checkins.DECLINED, now)
        return await _finish(db, record, checkins.FAILED, checkins.NO_PEER, now)
    latest = await asyncio.to_thread(checkins.get, db, username, record["_id"]) or {}
    if latest.get("status") not in checkins.OPEN_STATES:
        await asyncio.to_thread(sonnet_link.cancel, db, username, thread_id, now)                # stopped in the moment between the two
        return checkins.STOPPED
    return "offered"


async def _offer_sonic(db: Any, record: Dict[str, Any], now: datetime, write: Write) -> str:
    """Offers Sonic the start. A pass hands the chance to home Sonnet, unless it already had it."""
    username = record["username"]
    kind, words, asked = await _ask(db, record, [], write, now)
    if kind == "none":
        return await _finish(db, record, checkins.FAILED, checkins.ERROR, now, **asked)
    if kind == "pass":
        declined = {"decision": "pass", "pass_reason": words, **asked}
        if not await asyncio.to_thread(checkins.update, db, username, record["_id"], now, **declined):
            return checkins.STOPPED
        await asyncio.to_thread(_count, "checkin_passed")                 # once it is on record
        if record.get("peer_offered"):
            return await _finish(db, {**record, **declined}, checkins.SKIPPED, checkins.DECLINED, now)
        return await _offer_peer(db, {**record, **declined}, now)
    shared = await _record_for_peer(db, record)
    thread_id = sonnet_link.new_thread_id()
    threads = [*(record.get("thread_ids") or []), thread_id]
    unsent = [{"n": 1, "from": sonnet_link.SONIC, "text": words, "origin": "assistant_generated", "at": now}]
    # saved before it is sent: after a restart in between, the record still has the decision and knows which thread is its own
    if not await asyncio.to_thread(checkins.update, db, username, record["_id"], now, status=checkins.QUEUED, decision="send", opened_by=sonnet_link.SONIC, thread_id=thread_id, thread_ids=threads, messages=unsent, **asked):
        return checkins.STOPPED                        # switched off or deleted while Sonic was writing: nothing is sent
    try:
        await asyncio.to_thread(sonnet_link.open_thread, db, username, sonnet_link.CHECKIN, sonnet_link.MESSAGE, words, now, shared, thread_id, _peer_tools(record), ledger=await ledger_for(db, record, checkins.WITH_LEDGER, now))
        thread = await asyncio.to_thread(sonnet_link.get_thread, db, username, thread_id, now)
    except sonnet_link.Refused:
        return await _finish(db, record, checkins.FAILED, checkins.NO_PEER, now, messages=[])
    if not await asyncio.to_thread(checkins.update, db, username, record["_id"], now, messages=_kept(thread)):
        await asyncio.to_thread(sonnet_link.cancel, db, username, thread_id, now)                # stopped in the moment between the two
        return checkins.STOPPED
    await asyncio.to_thread(_count, "checkin_sent")
    return "sent"


async def _opening(db: Any, record: Dict[str, Any], thread: Dict[str, Any], now: datetime, spend: MaySpend, write: Write) -> Optional[str]:
    """Home Sonnet was offered the start: what it did with it. None when it wrote, or the thread failed or lapsed, so the ordinary handling goes on."""
    username = record["username"]
    state = thread.get("status")
    said = [m for m in thread.get("messages") or [] if m.get("from") == sonnet_link.SONNET]
    if not said and state != sonnet_link.DONE:
        return None
    rest, moves = shared_ledger.split(said[0].get("text")) if said else ("", [])
    kind, reason = ("send", "") if moves and not rest else checkins.read_opening(rest) if said else ("pass", "")
    await _file_sonnets(db, record, said[:1], now)
    if kind == "send":
        if not await asyncio.to_thread(checkins.update, db, username, record["_id"], now, opened_by=sonnet_link.SONNET, peer_opening=False):
            return checkins.STOPPED
        record.update(opened_by=sonnet_link.SONNET, peer_opening=False)
        await asyncio.to_thread(_count, "checkin_peer_opened")
        return None
    if state == sonnet_link.CANCELLED and record.get("decision") != "pass":          # Stop was pressed before Sonic had its turn, so it is not asked
        return await _finish(db, record, checkins.CANCELLED, checkins.STOPPED, now, peer_opening=False, opening_calls=thread.get("calls") or [], opening_lookups=thread.get("lookups") or [])
    await asyncio.to_thread(sonnet_link.end_checkin, db, username, record["thread_id"], now)
    # kept apart from `peer_calls`, which follows the thread the exchange is on
    passed = {"peer_opening": False, "peer_passed": True, "peer_pass_reason": reason if kind == "pass" else "", "opening_calls": thread.get("calls") or [], "opening_lookups": thread.get("lookups") or [],
              "delivered": False, "peer_model": thread.get("peer_model") or ""}          # `delivered` is about Sonic's message, and there is none
    offered_sonic = record.get("decision") == "pass"                    # it had the first go, so this pass closes the chance
    moved = {} if offered_sonic else {"status": checkins.PROPOSED, "thread_id": ""}
    if not await asyncio.to_thread(checkins.update, db, username, record["_id"], now, **moved, **passed):
        return checkins.STOPPED
    record = {**record, **moved, **passed}
    await asyncio.to_thread(_count, "checkin_peer_passed")
    if offered_sonic:
        return await _finish(db, record, checkins.SKIPPED, checkins.DECLINED, now)
    if not await asyncio.to_thread(spend, username):
        await asyncio.to_thread(_count, "checkin_budget")
        return await _finish(db, record, checkins.SKIPPED, checkins.BUDGET, now)
    return await _offer_sonic(db, record, now, write)


async def advance(db: Any, record: Dict[str, Any], now: datetime, spend: MaySpend = may_spend, write: Write = write_as_sonic) -> str:
    """Moves an open exchange on: keeps what home Sonnet said, gives Sonic its turn, or closes the record the way the thread closed."""
    username = record["username"]
    recent = (sonnet_link._aware(record.get("updated_at")) or now) > now - timedelta(minutes=STUCK_MINUTES)
    if record.get("status") == checkins.PROPOSED:
        if recent:
            return "deciding"
        return await _finish(db, record, checkins.FAILED, checkins.ERROR, now)
    thread = await asyncio.to_thread(sonnet_link.get_thread, db, username, record.get("thread_id"), now)
    if thread is None:
        if recent:
            return "waiting"                           # the record is saved just before its thread is opened, and another server may be in between (a deploy)
        return await _finish(db, record, checkins.FAILED, checkins.ERROR, now)
    if record.get("peer_opening"):
        outcome = await _opening(db, record, thread, now, spend, write)
        if outcome is not None:
            return outcome
    messages = _kept(thread)
    replies = sum(1 for m in messages if m["from"] == sonnet_link.SONNET)
    new_replies = replies - sum(1 for m in record.get("messages") or [] if m.get("from") == sonnet_link.SONNET)
    if new_replies > 0:
        await asyncio.to_thread(_count, "checkin_reply", new_replies)
    kept = {"messages": messages, "delivered": bool(thread.get("delivered")), "peer_model": thread.get("peer_model") or record.get("peer_model") or "",
            "peer_calls": thread.get("calls") or record.get("peer_calls") or []}
    if thread.get("lookups"):
        kept["peer_lookups"] = thread["lookups"]
    record = {**record, **kept}
    await _file_sonnets(db, record, messages, now)
    state = thread.get("status")
    if state not in sonnet_link.OPEN_STATES:
        if state == sonnet_link.DONE:
            return await _finish(db, record, checkins.COMPLETED, checkins.CONCLUDED, now, ended_by="sonic" if record.get("sonic_done") else "peer", **kept)
        if state == sonnet_link.CAPPED:
            return await _finish(db, record, checkins.COMPLETED, checkins.CAP, now, **kept)
        if state == sonnet_link.EXPIRED:
            return await _finish(db, record, checkins.EXPIRED, checkins.TIMEOUT if thread.get("delivered") else checkins.NO_PEER, now, **kept)
        if state == sonnet_link.CANCELLED:
            return await _finish(db, record, checkins.CANCELLED, checkins.STOPPED, now, **kept)
        return await _finish(db, record, checkins.FAILED, checkins.ERROR, now, **kept)
    if thread.get("waiting_on") != sonnet_link.SONIC:
        status = checkins.AWAITING if state == sonnet_link.WORKING else checkins.QUEUED
        await asyncio.to_thread(checkins.update, db, username, record["_id"], now, status=status, **kept)
        return "waiting"
    await asyncio.to_thread(checkins.update, db, username, record["_id"], now, **kept)        # their words are kept before Sonic's turn, whatever happens in it
    if record.get("sonic_done"):                       # home Sonnet has answered the goodbye
        await asyncio.to_thread(sonnet_link.end_checkin, db, username, record["thread_id"], now)
        return await _finish(db, record, checkins.COMPLETED, checkins.CONCLUDED, now, ended_by="sonic")
    if not await asyncio.to_thread(spend, username):
        await asyncio.to_thread(sonnet_link.end_checkin, db, username, record["thread_id"], now)
        await asyncio.to_thread(_count, "checkin_budget")
        return await _finish(db, record, checkins.COMPLETED, checkins.BUDGET, now)
    kind, words, asked = await _ask(db, record, messages, write, now)
    if kind == "pass":
        asked.update(sonic_done=True, pass_reason=words)
    if not await asyncio.to_thread(checkins.update, db, username, record["_id"], now, **asked):   # saved before anything moves, as for the opening message
        return "changed"
    if kind != "send":
        await asyncio.to_thread(sonnet_link.end_checkin, db, username, record["thread_id"], now)
        if kind == "none":
            return await _finish(db, record, checkins.FAILED, checkins.ERROR, now)
        return await _finish(db, record, checkins.COMPLETED, checkins.CONCLUDED, now, ended_by="sonic")
    try:
        sent = await asyncio.to_thread(sonnet_link.post_checkin, db, username, record["thread_id"], words, now, await ledger_for(db, record, checkins.WITH_LEDGER, now))
    except sonnet_link.Refused:
        return "changed"                               # stopped or expired while Sonic was writing: the next look closes it
    await asyncio.to_thread(checkins.update, db, username, record["_id"], now, status=checkins.QUEUED, messages=_kept(sent))
    await asyncio.to_thread(_count, "checkin_sent")
    return "sent"


async def tick(db: Any, settings: Dict[str, Any], now: Optional[datetime] = None, spend: MaySpend = may_spend, write: Write = write_as_sonic) -> str:
    """One look for one person who has it on."""
    now = now or datetime.now(timezone.utc)
    record = await asyncio.to_thread(checkins.open_record, db, settings["username"])
    if record:
        return await advance(db, record, now, spend, write)
    if settings.get("run_asked_at") and checkins.run_asked(await asyncio.to_thread(checkins.settings, db, settings["username"]), now):
        if not await asyncio.to_thread(run_refusal, db, settings["username"], now, spend):      # looked at again: the worker or the budget may have gone since the press
            return await run_by_hand(db, settings, now, write)
        await asyncio.to_thread(checkins.clear_run, db, settings["username"])
    return await offer(db, settings, now, spend, write)


async def pass_once(db: Any, allowed: Callable[[str], bool], now: Optional[datetime] = None, spend: MaySpend = may_spend, write: Write = write_as_sonic) -> bool:
    """One pass over everyone who has it on. True while some exchange is open, so the next pass comes soon."""
    open_somewhere = False
    for settings in await asyncio.to_thread(checkins.turned_on, db):
        username = settings.get("username")
        try:
            if not await asyncio.to_thread(allowed, username):
                record = await asyncio.to_thread(checkins.open_record, db, username)
                if record:
                    await cancel(db, record, now or datetime.now(timezone.utc))
                continue
            await tick(db, settings, now, spend, write)
            open_somewhere = bool(await asyncio.to_thread(checkins.open_record, db, username)) or open_somewhere
        except Exception as problem:
            logger.warning("[checkins] a pass failed (%s).", type(problem).__name__)
    try:                                               # an exchange left open for someone who has it off is closed, not left waiting for good
        for record in await asyncio.to_thread(checkins.all_open, db):
            if not (await asyncio.to_thread(checkins.settings, db, record.get("username"))).get("on"):
                await cancel(db, record, now or datetime.now(timezone.utc))
    except Exception as problem:
        logger.warning("[checkins] closing what was left open failed (%s).", type(problem).__name__)
    return open_somewhere


async def _pause(wake: asyncio.Event, seconds: float) -> None:
    """Sleeps, or less when a press wakes it. Cleared only after waking, so a press during a pass is not lost."""
    try:
        await asyncio.wait_for(wake.wait(), seconds)
    except asyncio.TimeoutError:
        return
    wake.clear()


async def run_schedule(get_db: Callable[[], Any], allowed: Callable[[str], bool]) -> None:
    global _wake
    if not runs_here():
        logger.info("[checkins] not the deployed server: the schedule is left to that one.")
        return
    await asyncio.sleep(FIRST_DELAY_SECONDS)
    _wake = asyncio.Event()
    while True:
        soon = False
        try:
            db = get_db()
            if db is not None:
                soon = await pass_once(db, allowed)
        except Exception as problem:
            logger.warning("[checkins] the schedule could not look (%s).", type(problem).__name__)
        await _pause(_wake, WAITING_SECONDS if soon else IDLE_SECONDS)
