"""A note from Sonic to the person's Muse, sent only after the person pressed Send on a card that showed them the exact words (consult_muse; docs/connect-your-muse-plan.md, "Consult").

`prepare` checks the note and that Muse is there and free, and builds the card; it saves nothing. `apply` is what the press runs: it puts the request on the queue (backend/utils/muse_link.py), where Muse's own hook
picks it up. backend/services/change_cards.py runs both, as it does for a letter or a calendar change. The wait for Muse's answer is the same one a lookup uses (backend/services/muse_ask.py await_answer).

WHY A CARD, EVERY TIME. Muse can send email and buy things, and a note is free text. The words on the card are the words Muse gets: nothing is added, cut or reworded between the card and the queue, and `apply` saves
the text the card was built from, never one passed in again. The tool refuses once anything somebody else wrote was read in the same message, so a page cannot write the note either. Counts only; no note and no answer is
logged (this module has no logger).
"""
import uuid
from typing import Any, Dict

from backend.utils import muse_link
from backend.utils.change_error import ChangeError

NOTICE = ("Muse gets exactly this text, with the instruction to answer in words and do nothing else. It is Muse that decides what to do with it, and it may use its own memory and your Meta accounts to answer. "
          "Its answer comes back to me, and the note and answer are kept for 7 days. It can take a minute or more: if it answers while I wait (about a minute and a half) I will tell you what it says, "
          "and if not you can ask me again later. Pressing Decline sends nothing.")


ASLEEP_NOTICE = "Your Muse is asleep just now, so the note will be queued; it usually looks in about every 15 minutes."


def prepare(db: Any, username: str, args: Dict[str, Any]) -> Dict[str, Any]:
    """The proposal for this note ({proposal_id, username, title, subject, card, request, apply}); raises ChangeError with the reason when it cannot be sent. Saves nothing. Blocking."""
    if db is None:
        raise ChangeError("I cannot reach your Muse right now.")
    try:
        note = muse_link.clean_target(muse_link.CONSULT, args.get("note"))
    except muse_link.Refused as refused:
        raise ChangeError(refused.message) from None
    if not muse_link.can_queue(db, username):
        raise ChangeError("Your Muse has not checked in lately, so there is nothing to send to. They can connect it on the Connections page, or check that its hook is still running.")
    try:
        muse_link.ensure_room(db, username)                      # a lookup already open or the day's limit: say so now, not after they press Send on a card that cannot work
    except muse_link.Refused as refused:
        raise ChangeError(refused.message) from None
    card = {"action": "consult_muse", "heading": "Send this to your Muse?", "apply_label": "Send", "title": "A note for your Muse",
            "rows": [{"label": "To", "value": "Your Muse (Meta's assistant)"}, {"label": "The note", "value": note}],
            "notice": NOTICE if muse_link.is_connected(db, username) else f"{NOTICE} {ASLEEP_NOTICE}", "destructive": False}
    return {"proposal_id": uuid.uuid4().hex, "username": username, "title": card["title"], "subject": "muse", "card": card, "request": {"note": note}, "apply": _apply(db)}


def _apply(db: Any):
    def apply(proposal: Dict[str, Any]) -> str:
        """Puts the stored note on the queue and returns one sentence (raises ChangeError with the reason when it could not). Only called after Send. Remembers the request's id on the proposal, so the tool can wait
        for the answer. Blocking."""
        try:
            made = muse_link.create_request(db, proposal["username"], muse_link.CONSULT, proposal["request"]["note"])
        except muse_link.Refused as refused:
            raise ChangeError(refused.message) from None
        proposal["request_id"] = made["request_id"]
        return "Sent to your Muse."
    return apply
