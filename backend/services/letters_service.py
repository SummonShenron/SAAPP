"""The person-asked route for a letter to later (backend/utils/letters.py): `prepare` checks the request against the rules and the person's own limits and builds the Apply / Decline card, changing
nothing; `apply` seals the letter, only after the press (backend/services/change_cards.py runs both). The card shows the person the whole text first: nothing is sealed unseen.

A letter is opened when Sonic opens a conversation (backend/utils/initiation.py), which only happens for a person who turned "start conversations" on and has not set their reach to none; without
that it could never be delivered, so it is refused here with the reason, and nothing is stored. No letter text is logged."""
import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from backend.utils import letters
from backend.utils.change_error import ChangeError

REFUSED_WORDS = {
    "no_openings": "A letter is opened when I start a conversation with you, and that is switched off. Turn on \"start conversations\" in the settings menu, then ask me again.",
    "no_reach": "A letter is opened when I start a conversation with you, and your reach setting is on none. Raise it in the settings menu, then ask me again.",
    "no_database": "I cannot keep a letter right now.",
}


def _db() -> Any:
    from backend.utils.db_utils import get_db

    return get_db()


def delivery_problem(username: str) -> Optional[str]:
    """Why a letter could never be opened for this person (a key of REFUSED_WORDS), or None. Blocking."""
    from backend.utils import initiation, reach
    from backend.utils.user_settings_utils import get_user_profile

    if not initiation.proactive_opening_enabled() or not initiation.get_enabled(username):
        return "no_openings"
    if reach.reach_of(get_user_profile(username)).level == reach.NONE:
        return "no_reach"
    return None


def _kind_words(kind: str) -> str:
    return "A guess about how it goes, which you can tell me afterwards was right or not" if kind == letters.PREDICTION else "A question I will ask you then"


def prepare(username: str, args: Dict[str, Any], now: Optional[datetime] = None, db: Any = None) -> Dict[str, Any]:
    """The proposal for these arguments ({proposal_id, username, title, subject, card, request, apply}); raises ChangeError with the reason when there can be none. Changes nothing. Blocking."""
    now = now or datetime.now(timezone.utc)
    db = db if db is not None else _db()
    if db is None:
        raise ChangeError(REFUSED_WORDS["no_database"])
    cleaned, errors = letters.clean(args)
    if cleaned is None:
        raise ChangeError("that letter cannot be kept as written: " + "; ".join(errors))
    problem = delivery_problem(username)
    if problem:
        raise ChangeError(REFUSED_WORDS[problem])
    full = letters.room_problem(letters.list_for(db, username))
    if full:
        raise ChangeError(full[0].upper() + full[1:] + ".")
    opens = letters.pretty_day((now.date() + timedelta(days=cleaned["days"])).isoformat())
    card = {
        "action": "seal_letter", "heading": "Letter to later", "apply_label": "Seal it", "title": f"Opens on {opens}",
        "rows": [{"label": "What I will write", "value": cleaned["text"]}, {"label": "About", "value": cleaned["anchor"]}, {"label": "What it is", "value": _kind_words(cleaned["kind"])}],
        "notice": "Only you can see this, and you can read or delete it under Memory, Letters. I do not see it again until the day, when I open a conversation with it.",
        "destructive": False,
    }
    return {"proposal_id": uuid.uuid4().hex, "username": username, "title": card["title"], "subject": "letter", "card": card, "request": cleaned, "apply": apply}


def apply(proposal: Dict[str, Any]) -> str:
    """Seals the stored letter and returns one plain sentence (raises ChangeError with the reason when it could not). Only called after Apply. Blocking."""
    db = _db()
    if db is None:
        raise ChangeError(REFUSED_WORDS["no_database"])
    letter, errors = letters.add(db, proposal["username"], proposal["request"], status=letters.SEALED, source="asked")
    if letter is None:
        raise ChangeError(errors[0][0].upper() + errors[0][1:] + ".")
    return f"Sealed. It opens on {letters.pretty_day(letter['due'])}, the next time I start a conversation with you after that."
