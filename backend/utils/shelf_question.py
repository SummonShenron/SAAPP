"""A question from the reading shelf: once or twice a week, a piece Sonic has really read that is close to something the person is working on.

The shelf (backend/utils/reading_shelf.py) is offered inside a reply when what they just said is close to a piece. This is the same match against what
they have on the go (noted plans and active goals), for a message Sonic sends first (backend/utils/follow_ups.py).

The message is put together here, with no model: the title, the summary and the link are the shelf item's own, so it cannot say more than was read.
Some weeks nothing on the shelf is close, and then nothing is sent.
"""
import logging
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional

from backend.utils import event_fields, goal_guard, profile_utils
from backend.utils import open_loops as ol
from backend.utils import reading_shelf as shelf

logger = logging.getLogger("SASS Logger")

PER_WEEK = 2
MIN_DAYS_BETWEEN = 3
MAX_THINGS = 6          # each costs one embedding, once a day at most


def _goal_texts(username: str) -> List[str]:
    from backend.utils.memory_utils import load_user_facts

    return [str(f.fact) for f in load_user_facts(username) if f.category in ("goal", "project") and (f.goal_status or "active") == "active"]


def spaced_out(sent_days: List[str], today: str) -> bool:
    """Whether another one may go out today, given the days earlier ones did."""
    now = datetime.fromisoformat(today).date()
    ages = [(now - datetime.fromisoformat(day).date()).days for day in sent_days]
    recent = [age for age in ages if age < 7]
    return len(recent) < PER_WEEK and all(age >= MIN_DAYS_BETWEEN for age in recent)


def things_on_the_go(db, username: str, today: str, goals: Optional[Callable[[str], List[str]]] = None) -> List[str]:
    """What they are working on, in their own noted words: plans and tasks still ahead, then active goals. Nothing private (health, money, loss) and nothing about substances or care."""
    noted = [loop.get("text", "") for loop in ol.list_loops(db, username) if loop.get("due_date", "") >= today]
    try:
        held = (goals or _goal_texts)(username)
    except Exception:
        logger.warning("[shelf question] could not read the goals.", exc_info=True)
        held = []
    things = [t for t in noted + held if t and not ol.is_sensitive(t) and not goal_guard.families_in(t)]
    return things[:MAX_THINGS]


def find(db, username: str, today: str, profile: Optional[Dict[str, Any]], embed: Callable[[str], Optional[List[float]]], now: datetime,
         goals: Optional[Callable[[str], List[str]]] = None) -> Optional[Dict[str, Any]]:
    """{"item", "about", "score"} for the closest unread piece to anything they have on the go, or None. Blocking (database reads and embedding calls)."""
    if not shelf.shelf_enabled() or not profile_utils.offers_allowed(profile):
        return None
    seen = shelf.seen_keys(db, username)
    fresh = [item for item in shelf.live_items(db, now) if item["_id"] not in seen]
    if not fresh:
        return None
    if any(not item.get("embedding") for item in fresh):
        shelf.ensure_embeddings(db, embed, limit=3)
        fresh = [item for item in shelf.live_items(db, now) if item["_id"] not in seen]
    fresh = [item for item in fresh if not profile_utils.touches_avoided(f"{item.get('title', '')} {item.get('summary', '')} {item.get('topic', '')}", profile)]
    best = None
    for about in things_on_the_go(db, username, today, goals):
        if profile_utils.touches_avoided(about, profile):
            continue
        vector = embed(about)
        match = shelf.best_match(fresh, vector) if vector else None
        if match and (best is None or match["score"] > best["score"]):
            best = {**match, "about": about}
    return best


def message(found: Dict[str, Any]) -> str:
    item = found["item"]
    return (f"Something on my reading shelf seemed close to this: {event_fields.second_person(found['about'])}.\n\n"
            f"**{item.get('title', '').strip()}**\n{item.get('summary', '').strip()}\n{item.get('url', '')}\n\n"
            "Does that match what you're seeing?")


def sent_days(db, collection: str, username: str, now: datetime) -> List[str]:
    rows = db[collection].find({"username": username, "loop_id": "shelf", "state": "sent"})
    cutoff = (now - timedelta(days=9)).date().isoformat()
    return [r.get("day", "") for r in rows if r.get("day", "") >= cutoff]
