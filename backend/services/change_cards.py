"""The approval card for a change to one of the person's Google things (their calendar, their documents), and the wait for Apply or Decline: the same mechanism as a proposed edit's card
(backend/services/local_edit_decisions.py) and a choice card (backend/services/choice_cards.py).

BEFORE (text). A calendar or document change used to be a paragraph in the chat ("Approval Required ... Please Approve, Modify parameters, or Reject"); the person typed or tapped "approve", the NEXT turn found the card by its
wording and rebuilt the details from that text. Every part of that could go wrong (a reworded card, a lost detail, a stale "approve" two turns later), and Sonic could not carry on afterwards.

NOW (a card). `propose_calendar_change` / `propose_doc_change` prepare the change against the real event or document (backend/services/calendar_changes_service.py, backend/services/doc_changes_service.py), stream ONE card (what will
change, to what, who else sees it) with Apply and Decline, and WAIT in the same turn, at no model cost, for the person's press (POST /api/chat/change/{id}/decision). Apply runs the stored request on the server, so the Google call is made
once, by the person's own token, only after the press; the tool then returns what really happened to the loop, which says so and carries on.

A PROPOSAL is a plain dict made by the service: {proposal_id, username, title, subject ("calendar" or "document", for the words), card: {action, heading, apply_label, title, rows, notice, destructive}, apply: a function that takes the
proposal, makes the Google call and returns one sentence, raising ChangeError (backend/utils/change_error.py) with the reason when it could not}. This module knows nothing else about it.

- ONE PERSON'S. A press is accepted only from the person the card was shown to.
- ONCE. The first press decides; a second press (a double click, another tab) changes nothing.
- BOUNDED. CHANGE_CARD_WAIT_SECONDS (default 600). A turn that is cancelled, or that the person stops (Stop) or answers with a new message instead of pressing, stops waiting at once (steering.wait_event); a browser that merely went away does not end it. No press means nothing was changed, and the card says it is no longer waiting. Nothing is ever applied without a waiting turn.
- ONLY WHEN THE PAGE CAN ANSWER. The chat request carries `change_cards`; without it the tools are not offered and the older text path (Outlook, or a page from before this) is used.
- NO EVENT OR DOCUMENT TEXT IS LOGGED: only that a wait ended, and how.
"""
import asyncio
import logging
import os
from typing import Any, Awaitable, Callable, Dict, Optional

from backend.services import steering
from backend.utils.change_error import ChangeError

logger = logging.getLogger("SASS Logger")

WAIT_SECONDS = float(os.getenv("CHANGE_CARD_WAIT_SECONDS", "600"))
HEARTBEAT_SECONDS = 20.0
CARRY_OUT_SECONDS = 120.0          # how much longer a press that is being carried out is waited for; every apply has its own, shorter, network timeout
MAX_PROPOSALS_PER_TURN = 6
DECISIONS = ("apply", "decline")
_waiting: Dict[str, Dict[str, Any]] = {}


def enabled() -> bool:
    return os.getenv("CHANGE_CARDS", "on").strip().lower() not in ("0", "false", "no", "off")


def card_payload(proposal: Dict[str, Any]) -> Dict[str, Any]:
    """What is streamed to the page: only what the card draws (never the stored request, the etag or the token)."""
    card = proposal["card"]
    payload = {"proposal_id": proposal["proposal_id"], "action": card["action"], "heading": card["heading"], "apply_label": card["apply_label"], "title": card["title"], "rows": card["rows"], "notice": card["notice"],
               "destructive": card["destructive"]}
    if card.get("decline_label"):          # a question with a plain Yes / No (watching a pull request) names its second button; the others keep "Decline"
        payload["decline_label"] = card["decline_label"]
    return payload


def register(proposal: Dict[str, Any]) -> None:
    """Starts waiting for this proposal's decision. Call before the card is streamed, so a very quick press cannot arrive first."""
    _waiting[proposal["proposal_id"]] = {"proposal": proposal, "event": asyncio.Event(), "outcome": None, "deciding": False, "mark": steering.typed_mark()}


def forget(proposal_id: str) -> None:
    _waiting.pop(proposal_id, None)


def waiting_count() -> int:
    return len(_waiting)


async def decide(username: str, proposal_id: str, decision: Any) -> Dict[str, Any]:
    """The person's press. Returns {"status": ..., "message": ...}: "applied" (it is done), "declined", "failed" (nothing was changed; the message says why), "expired" (nobody is waiting: the turn ended or timed
    out, the id is not theirs, or it was already decided) or "invalid" (not apply or decline). Applying makes the Google call here, off the event loop (the proposal's own `apply`)."""
    entry = _waiting.get(proposal_id)
    if entry is None or entry["proposal"]["username"] != username or entry["deciding"]:
        return {"status": "expired", "message": ""}
    word = str(decision or "").strip().lower()
    if word not in DECISIONS:
        return {"status": "invalid", "message": ""}
    entry["deciding"] = True                 # the first press decides; a second one finds this set
    entry["task"] = asyncio.ensure_future(_carry_out(entry, word))
    await asyncio.shield(entry["task"])      # the browser going away must not leave the change made and the turn never told
    return {"status": entry["outcome"]["kind"], "message": entry["outcome"]["message"]}


async def _carry_out(entry: Dict[str, Any], word: str) -> None:
    """Does what the press asked and keeps how it ended for the turn that is waiting."""
    if word == "decline":
        entry["outcome"] = {"kind": "declined", "message": ""}
    else:
        try:
            entry["outcome"] = {"kind": "applied", "message": await asyncio.to_thread(entry["proposal"]["apply"], entry["proposal"])}
        except ChangeError as problem:
            entry["outcome"] = {"kind": "failed", "message": str(problem)}
        except Exception:
            logger.exception("[calendar cards] applying a change failed unexpectedly.")
            entry["outcome"] = {"kind": "failed", "message": "Something went wrong, so nothing was changed."}
    entry["event"].set()


async def wait_for(proposal_id: str, timeout: Optional[float] = None, on_tick: Optional[Callable[[int], Awaitable[None]]] = None) -> Optional[Dict[str, Any]]:
    """Waits for the decision on `proposal_id` and returns the outcome ({"kind", "message"}; "typed" when they sent a message instead of pressing), or None when there was none within `timeout` seconds or the turn
    was stopped. `on_tick(seconds_waited)` runs every HEARTBEAT_SECONDS so the stream stays open. Always forgets the proposal afterwards, including when the wait is cancelled."""
    entry = _waiting.get(proposal_id)
    if entry is None:
        return None
    limit = WAIT_SECONDS if timeout is None else timeout
    waited = 0.0
    ended = "timeout"
    try:
        while waited < limit or (entry["deciding"] and waited < limit + CARRY_OUT_SECONDS):
            step = min(HEARTBEAT_SECONDS, (limit + CARRY_OUT_SECONDS if entry["deciding"] else limit) - waited)
            if entry["deciding"]:            # pressed, and being carried out: only its outcome ends the wait, or the turn would be told nothing happened while it does
                try:
                    await asyncio.wait_for(entry["event"].wait(), step)
                    how = "set"
                except asyncio.TimeoutError:
                    how = "timeout"
            else:
                how = await steering.wait_event(entry["event"], step, entry["mark"])
            if how == "set":
                ended = entry["outcome"]["kind"]
                return entry["outcome"]
            if how in ("typed", "stopped") and entry["deciding"]:
                continue
            if how == "typed":
                ended = "typed"
                return {"kind": "typed", "message": ""}
            if how == "stopped":
                ended = "stopped"           # Stop, or a new message instead of an answer: nobody is waiting any more, so nothing is applied
                return None
            waited += step
            if on_tick is not None and waited < limit:
                try:
                    await on_tick(int(waited))
                except Exception:
                    pass
        if entry["deciding"]:
            ended = "unsure"
            return {"kind": "unsure", "message": ""}
        return None
    except asyncio.CancelledError:
        ended = "cancelled"
        raise
    finally:
        logger.info("[calendar cards] a wait for a calendar decision ended: %s after about %ds.", ended, int(waited))     # no title, no time, no person
        forget(proposal_id)


def result_text(proposal: Dict[str, Any], outcome: Optional[Dict[str, Any]]) -> str:
    """What the tool returns to the loop. Pure."""
    if outcome is not None and outcome["kind"] == "unsure":
        return ("UNSURE: they pressed the button and it was still being carried out when the wait ended, so it may have happened. Say that, and that they should check before asking again. Do not say it was done, "
                "or that nothing happened, and do not propose it again.")
    if proposal.get("subject") == "request":
        return _request_result_text(proposal, outcome)
    if proposal.get("subject") == "muse":
        return _muse_result_text(outcome)
    if proposal.get("subject") == "cloud task":
        return _cloud_result_text(outcome)
    if outcome is None:
        minutes = max(int(WAIT_SECONDS // 60), 1)
        return (f"NO DECISION: nothing was pressed within {minutes} minutes, so nothing in their {proposal.get('subject', 'calendar')} was changed, and the card no longer works. Say that plainly in your final answer and stop; "
                "they can ask again.")
    if outcome["kind"] == "typed":
        return (f"NOT DECIDED: they sent a message instead of pressing, so nothing in their {proposal.get('subject', 'calendar')} was changed, and the card no longer works. Their message follows: act on it. "
                "If it asks for a different change, propose that one.")
    if outcome["kind"] == "applied":
        return f"APPLIED: {outcome['message']} It is done. Say so in one short sentence and, if the person asked for more, carry on with the rest. Do not propose the same change again."
    if outcome["kind"] == "declined":
        return "DECLINED: the person pressed Decline, so nothing was changed. Do not propose the same change again. Ask what they would like instead, or stop."
    return f"FAILED: nothing was changed. {outcome['message']} Tell the person exactly that, and what they can do about it; do not claim it was done."


def _cloud_result_text(outcome: Optional[Dict[str, Any]]) -> str:
    """The same, for starting a cloud task (backend/services/cloud_task_service.py): a failed start may still have started, so the words do not claim otherwise."""
    if outcome is None:
        minutes = max(int(WAIT_SECONDS // 60), 1)
        return f"NO DECISION: the card was not answered (they stopped the turn, or nothing was pressed within {minutes} minutes), so no cloud task was started, and it no longer works. Say that plainly; they can ask again."
    if outcome["kind"] == "typed":
        return "NOT DECIDED: they sent a message instead of pressing, so no cloud task was started, and the card no longer works. Their message follows: act on it. If it asks for a different task, propose that one."
    if outcome["kind"] == "applied":
        return f"STARTED: {outcome['message']} Tell them that in one or two short sentences, with the link exactly as given. Do not start it again. You will not see the result."
    if outcome["kind"] == "declined":
        return "DECLINED: the person pressed Decline, so no cloud task was started. Do not propose the same task again. Ask what they would like instead, or stop."
    return f"FAILED: {outcome['message']} Tell the person exactly that; do not claim it started, and do not propose it again unless they ask."


def _muse_result_text(outcome: Optional[Dict[str, Any]]) -> str:
    """The same, for a note to the person's Muse (backend/services/muse_consult.py). Only the cases where the note was NOT sent come back here: a sent one carries on to wait for Muse's answer."""
    if outcome is None:
        minutes = max(int(WAIT_SECONDS // 60), 1)
        return f"NO DECISION: nothing was pressed within {minutes} minutes, so the note was NOT sent to Muse, and the card no longer works. Say that plainly; they can ask again."
    if outcome["kind"] == "typed":
        return "NOT DECIDED: they sent a message instead of pressing, so the note was NOT sent to Muse, and the card no longer works. Their message follows: act on it. If it asks for a different note, propose that one."
    if outcome["kind"] == "applied":
        return "SENT to Muse. Now wait for its answer."
    if outcome["kind"] == "declined":
        return "DECLINED: the person pressed Decline, so nothing was sent to Muse. Do not propose the same note again. Ask what they would like instead, or stop."
    return f"FAILED: the note was NOT sent to Muse. {outcome['message']} Tell the person exactly that; do not claim it was sent."


def _request_result_text(proposal: Dict[str, Any], outcome: Optional[Dict[str, Any]]) -> str:
    """The same, for an API request (backend/services/api_request_service.py): the words differ because a request that failed may still have reached the server, and an applied one has a response to report."""
    if outcome is None:
        minutes = max(int(WAIT_SECONDS // 60), 1)
        return f"NO DECISION: nothing was pressed within {minutes} minutes, so the request was NOT sent, and the card no longer works. Say that plainly; they can ask again."
    if outcome["kind"] == "typed":
        return ("NOT DECIDED: they sent a message instead of pressing, so the request was NOT sent, and the card no longer works. Their message follows: " + str(outcome.get("message") or "")[:500] +
                " If it asks for a different request, propose that one.")
    if outcome["kind"] == "applied":
        return ("SENT. " + str(proposal.get("report") or outcome["message"]) + "\nTell them what came back in a few plain lines: the status, and each check that passed or failed with its detail. "
                "Do not send the same request again unless they ask.")
    if outcome["kind"] == "declined":
        return "DECLINED: the person pressed Decline, so nothing was sent. Do not propose the same request again. Ask what they would like instead, or stop."
    return f"FAILED: {outcome['message']} Tell the person exactly that, and do not claim the request succeeded."
