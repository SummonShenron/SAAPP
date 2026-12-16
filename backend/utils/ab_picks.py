"""Live A/B picks: now and then Sonic writes its reply a second time and the person says which one reads better. The pick is a preference pair for training a model later (docs/SAAPP_training_data_phase_2_design.md).

WHAT IT IS. The reply streams as usual. On a few ordinary turns, for the ONE account that collects training pairs (backend/utils/training_pairs.py: SAVE_TRAINING_PAIRS_FOR, never a guest), the same final writing step is run again from the
same prompt. If that second reply is clean and different enough, a card puts the two side by side and the turn WAITS for a tap (the same wait as a choice card: backend/services/choice_cards.py, answered through POST /api/chat/choice/{id}).
The reply they pick is the one that is saved in the conversation. "Neither" and "Skip" (and no answer) keep the first reply and store nothing.

WHAT IT KEEPS HONEST.
- ONE ACCOUNT, OFF ELSEWHERE. Nobody else's turn is ever sampled or interrupted; a guest never is.
- NEVER WHEN SOMETHING MATTERS MORE THAN A DATA POINT. Not in a safety context, not on a closing message, not on a turn that used tools, wrote a page, read a shared page or folder, or whose first reply was cut, rewritten or had anything placed in it by code. The gate runs
  BEFORE the second reply is written, so no extra reply is ever generated on a turn like that.
- BOTH REPLIES CLEAN. The first reply came out of every reply check unrevised. The second must pass the checks that need nothing from the turn but the text (identity, emotional fit), and the turns that other checks apply to (a shelf item, an event, a status, a routine, an
  encouragement, a goal, a view asked for) are not sampled at all. So the person is never offered a reply with an invented feeling to pick.
- NOT NEAR-IDENTICAL. Two replies that are almost the same teach nothing and cost an interruption; they are dropped and the person sees one reply as usual.
- POSITION IS RANDOM, AND RECORDED. Which reply is on the left is a coin toss, and which of the two was read live as it streamed is kept with the pair (the one read first is likelier to be liked), so a later look can correct for it.
- A LIMIT. One turn in AB_PICK_RATE (default 15; 0 or "off" switches it off), at most DAILY_CAP cards a day.
- NO TEXT IN A LOG. This module logs nothing at all.

Haiku and Sonnet reject a temperature (fixed sampling), so the second reply is a plain resample at the same settings, not a hotter one.
"""
import asyncio
import difflib
import os
import random
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from backend.services import choice_cards, steering
from backend.utils import reply_cut, training_pairs
from backend.utils.emotion_checks import emotional_reply_issue
from backend.utils.identity_checks import identity_reply_issue
from backend.utils.text_plain import plain_quotes

CHECK = "ab_preference_style"          # the `check` tag on the saved pair: a different tag from a pair a check refused, so the two kinds are never mixed
USAGE = "ab_pick_usage"                # one small document a day for the account: how many cards were put up (backend/utils/memory_erase.py clears it)
ENV_RATE = "AB_PICK_RATE"
DEFAULT_ONE_IN = 15
DAILY_CAP = 5
WAIT_SECONDS = float(os.getenv("AB_PICK_WAIT_SECONDS", "120"))
SIMILARITY_FLOOR = 0.9          # a plain text ratio at or above this: the two replies are the same reply
MIN_CHARS = 40                  # a reply shorter than this ("Sounds good!") has nothing to compare
QUESTION = "Which reads better?"

# How a card ends. FIRST and SECOND are positions on the card, not "the reply read live".
FIRST, SECOND, NEITHER, SKIPPED, NO_TAP, MOVED_ON, STOPPED = "first", "second", "neither", "skipped", "no_tap", "moved_on", "stopped"
OUTCOMES = (FIRST, SECOND, NEITHER, SKIPPED, NO_TAP, MOVED_ON, STOPPED)
UNANSWERED = (NO_TAP, MOVED_ON, STOPPED)
# Why a second reply was not offered (counted as ab_pick_dropped_<reason>).
FAILED, CUT, TOO_SHORT, ALIKE, CHECK_FAILED, CAPPED = "failed", "cut", "short", "alike", "check", "capped"
DROP_REASONS = (FAILED, CUT, TOO_SHORT, ALIKE, CHECK_FAILED, CAPPED)
_POSITION = {0: FIRST, 1: SECOND, 2: NEITHER, 3: SKIPPED}      # the answer index the page sends: the two replies as shown, then Neither, then Skip
BUTTONS = 4


def one_in() -> int:
    """The rate as "one turn in N": 15 when AB_PICK_RATE is not set, 0 (off) for 0, "off", "false", "no", or anything that is not a whole number."""
    raw = os.getenv(ENV_RATE)
    if raw is None or not raw.strip():
        return DEFAULT_ONE_IN
    try:
        return max(int(raw.strip()), 0)
    except ValueError:
        return 0


def roll(draw: Callable[[], float] = random.random) -> bool:
    """One turn in `one_in()`. Never when the rate is off."""
    n = one_in()
    return n > 0 and draw() < 1.0 / n


def held_back(username: Optional[str], *, page_can_answer: bool, conversational: bool, risk_active: bool, tools_used: Any, closing: bool, page_asked: bool, cut: bool, revised: bool, placed: bool, attachments: bool,
              folder_work: bool, other_checks: bool) -> Optional[str]:
    """Why this turn is not sampled, in one word, or None when it may be. Pure. `placed` means the finished reply is not what the model wrote (something was placed in it by code); `other_checks` means a check that needs
    the turn's own material applies to it (a shelf item, an event, a status, a routine, an encouragement, a goal, a view asked for).
    `page_can_answer` is false for a page from before the card existed (it would never answer, and the turn would wait for nothing)."""
    if not training_pairs.enabled_for(username):
        return "account"
    if one_in() <= 0:
        return "off"
    if risk_active:
        return "safety"
    for reason, holds in (("page_old", not page_can_answer), ("route", not conversational), ("tools", bool(tools_used)), ("closing", closing), ("page", page_asked), ("cut", cut), ("revised", revised), ("placed", placed),
                          ("attachments", attachments), ("folder", folder_work), ("checks", other_checks)):
        if holds:
            return reason
    return None


def slots_left(db: Any, username: str, now: Optional[datetime] = None) -> int:
    """How many more cards may be put up today. 0 with no database. Blocking."""
    if db is None or not username:
        return 0
    day = (now or datetime.now(timezone.utc)).date().isoformat()
    doc = db[USAGE].find_one({"_id": f"{username}:{day}"}) or {}
    return max(DAILY_CAP - int(doc.get("count", 0) or 0), 0)


def use_slot(db: Any, username: str, now: Optional[datetime] = None) -> bool:
    """Counts one card against today's limit; False when the limit is already reached. Blocking."""
    when = now or datetime.now(timezone.utc)
    if slots_left(db, username, when) <= 0:
        return False
    day = when.date().isoformat()
    db[USAGE].update_one({"_id": f"{username}:{day}"}, {"$set": {"username": username, "day": day}, "$inc": {"count": 1}}, upsert=True)
    return True


def similarity(a: str, b: str) -> float:
    """How alike two replies are, 0 to 1, on their words with the spacing and case ignored. Pure."""
    return difflib.SequenceMatcher(None, " ".join(str(a or "").lower().split()), " ".join(str(b or "").lower().split()), autojunk=False).ratio()


def candidate_issue(text: str, *, emotional_state: Any = None, earlier_replies: Optional[List[str]] = None, latest_message: str = "", asked: str = "") -> Optional[str]:
    """What a second reply does wrong by the checks that need only its text, or None. The identity check is run with no emotional signal on the table, which is the STRICTER setting (it also refuses saying it is concerned
    about the person). Pure."""
    checked = plain_quotes(text)
    return (identity_reply_issue(checked, person_signal=False, record_offered=False, asked=asked)
            or emotional_reply_issue(emotional_state, checked, earlier_replies=[plain_quotes(r) for r in (earlier_replies or [])], latest_message=latest_message))


async def resample(llm: Any, prompt: str) -> Tuple[str, bool]:
    """The same writing step run again from the same prompt: (text, cut). Raises what the model raises."""
    text, cut = "", False
    async for chunk in llm.astream(prompt):
        cut = cut or reply_cut.was_cut(chunk)
        content = getattr(chunk, "content", "")
        text += "".join(c.get("text", "") if isinstance(c, dict) else str(c) for c in content) if isinstance(content, list) else (str(content) if content else "")
    return text, cut


async def prepare(llm: Any, prompt: str, first: str, db: Any, username: str, *, emotional_state: Any = None, earlier_replies: Optional[List[str]] = None, latest_message: str = "", asked: str = "",
                  draw: Callable[[], float] = random.random, now: Optional[datetime] = None) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Writes the second reply and, if it is clean and different enough and today's limit allows, the card for it: (offer, None), else (None, why). Never raises."""
    try:
        if await asyncio.to_thread(slots_left, db, username, now) <= 0:
            return None, CAPPED
        second, cut = await resample(llm, prompt)
    except Exception:
        return None, FAILED
    second = second.strip()
    if cut:
        return None, CUT
    if len(second) < MIN_CHARS or len(str(first or "").strip()) < MIN_CHARS:
        return None, TOO_SHORT
    ratio = similarity(first, second)
    if ratio >= SIMILARITY_FLOOR:
        return None, ALIKE
    if candidate_issue(second, emotional_state=emotional_state, earlier_replies=earlier_replies, latest_message=latest_message, asked=asked):
        return None, CHECK_FAILED
    try:
        if not await asyncio.to_thread(use_slot, db, username, now):
            return None, CAPPED
    except Exception:
        return None, FAILED
    read_live_first = draw() < 0.5          # the coin toss: the reply read as it streamed goes on the left half the time
    return {"choice_id": uuid.uuid4().hex, "shown": [str(first), second] if read_live_first else [second, str(first)], "live_position": 0 if read_live_first else 1, "similarity": round(ratio, 3)}, None


def waiting_card(offer: Dict[str, Any]) -> Dict[str, Any]:
    """What the shared wait needs to know of the card: its id and how many answers are valid (the two replies, Neither, Skip). Pure."""
    return {"choice_id": offer["choice_id"], "options": [{} for _ in range(BUTTONS)]}


def register(username: str, offer: Dict[str, Any]) -> None:
    """Gets ready to wait for the tap. Call before the card is streamed, so a very quick tap cannot arrive first."""
    choice_cards.register(username, waiting_card(offer), words=False)


def event_payload(offer: Dict[str, Any]) -> Dict[str, Any]:
    """The stream event that draws the card. Only the two replies as they are shown and the id: nothing says which was read live. Pure."""
    return {"event": "ab_pick", "choice_id": offer["choice_id"], "question": QUESTION, "replies": list(offer["shown"])}


def closed_payload(offer: Dict[str, Any]) -> Dict[str, Any]:
    """The stream event that takes the card away again when nobody answered it. Pure."""
    return {"event": "ab_pick", "choice_id": offer["choice_id"], "closed": True}


async def wait_for_pick(offer: Dict[str, Any], timeout: Optional[float] = None) -> str:
    """Waits for the tap and says how the card ended, as one of OUTCOMES. Never raises except when the turn itself is cancelled."""
    answer = await choice_cards.wait_for(offer["choice_id"], timeout=WAIT_SECONDS if timeout is None else timeout)
    if answer and answer["kind"] == "picked":
        return _POSITION.get(answer["index"], SKIPPED)
    if (answer and answer["kind"] == "typed") or steering.moved_on():
        return MOVED_ON
    if steering.wait_stopped():
        return STOPPED
    return NO_TAP


def picked(offer: Dict[str, Any], outcome: str) -> Optional[Tuple[str, str, bool]]:
    """(the reply they picked, the other one, whether the pick was the one read live) for FIRST or SECOND, else None. Pure."""
    if outcome not in (FIRST, SECOND):
        return None
    index = 0 if outcome == FIRST else 1
    return offer["shown"][index], offer["shown"][1 - index], index == offer["live_position"]


def save(db: Any, username: str, session_id: str, offer: Dict[str, Any], outcome: str, *, prompt: str, question: str, model: str) -> bool:
    """Stores a pick as a preference pair (chosen as `revised`, the other as `rejected`), tagged CHECK; True when it was saved. Nothing for Neither, Skip or no answer. Blocking. Never raises."""
    chosen = picked(offer, outcome)
    if chosen is None:
        return False
    text, other, was_live = chosen
    return training_pairs.record(db, username, session_id, check=CHECK, prompt=prompt, asked="", rejected=other, revised=text, model=model,
                                 context={"message": question, "chose": "read_live" if was_live else "resample", "shown_first": "read_live" if offer["live_position"] == 0 else "resample", "similarity": offer["similarity"]})


def counts_for(outcome: str, offer: Optional[Dict[str, Any]] = None) -> Dict[str, int]:
    """The counters for how a card ended (self_counters AB_PICK_KEYS): the outcome, and for a pick whether it was the reply read live or the resample (a count far from half says the first read is winning). Pure."""
    if outcome not in OUTCOMES:
        return {}
    counts = {f"ab_pick_{outcome}": 1}
    chosen = picked(offer, outcome) if offer else None
    if chosen:
        counts["ab_pick_chose_live" if chosen[2] else "ab_pick_chose_resample"] = 1
    return counts
