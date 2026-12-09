"""Letters Sonic offers on its own (phase 2 of docs/SAAPP_letters_to_later_design.md, backend/utils/letters.py).

WHEN. After a turn, and only when the person's message says something is coming up or being tried and the outcome is open (UNCERTAIN_RE with a time or a plan), never when they asked for a letter
(that is the tool's route, with its own card), never for a guest, under a safety plan, or when they are low or distressed, never for a person a letter could not be delivered to (they have not turned
on "start conversations", or their reach is none), at most once every CALL_GAP_HOURS per person, and only while they have room (letters.room_problem) and no earlier offer of Sonic's is waiting.

WHAT. One small-model call reads the last few messages and returns one letter or nothing (the usual answer). Code then refuses anything not grounded: the same checks as a letter they asked for
(letters.clean: kind, length, days, nothing sensitive, no claimed memory or feeling), no number, time or name the messages do not hold (backend/utils/memory_grounding.py), `about` must be in what
THEY said, and the note must share a word with it. What survives is stored PROPOSED: the person reads the whole text and approves it on the Memory page before it is sealed; a short line under the
reply says it is there. Counts only, no content, are recorded.
"""
import asyncio
import json
import logging
import re
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional

from backend.utils import letters

logger = logging.getLogger("SASS Logger")

# Something with an open outcome ("I think", "hoping", "not sure if", "we'll see") ...
UNCERTAIN_RE = re.compile(
    r"\b(?:i think|i hope|hoping|hopefully|not sure|no idea (?:if|whether)|wonder(?:ing)? (?:if|whether)|we'?ll see|see how (?:it|this|that) goes|if (?:it|this|that) works|fingers crossed|bet (?:it|you|that))\b",
    re.I,
)
# ... that is coming up or being tried.
PLAN_RE = re.compile(
    r"\b(?:going to|gonna|planning to|plan to|about to|will be|trying to|try(?:ing)? (?:out|to)|next (?:week|month)|this (?:week|weekend|month)|tomorrow|on (?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)|"
    r"in (?:a|\d+|two|three|a few) (?:days?|weeks?|months?)|interview|launch|deadline|demo|presentation|release|trip|move|submit)\b",
    re.I,
)
LOW_VALENCES = ("low", "distressed")
CALL_GAP_HOURS = 24
MAX_MESSAGES = 8
MAX_CHARS_PER_MESSAGE = 600
MAX_MESSAGE_WORDS = 120
_last_call: Dict[str, float] = {}


def worth_a_look(message: str, *, guest: bool, risk_active: bool, mood: Optional[Dict[str, Any]]) -> bool:
    """The cheap gates, before any database read or model call. Pure."""
    mood = mood or {}
    text = (message or "").strip()
    if guest or risk_active or not text or len(text.split()) > MAX_MESSAGE_WORDS or len(text.split()) < 6:
        return False
    if mood.get("read_this_turn") and str(mood.get("valence")) in LOW_VALENCES:
        return False
    if letters.looks_like_request(text):
        return False                           # they asked: the tool's own route, with its card
    return bool(UNCERTAIN_RE.search(text) and PLAN_RE.search(text))


def _allow_call(username: str, now_ts: Optional[float] = None) -> bool:
    now_ts = time.time() if now_ts is None else now_ts
    last = _last_call.get(username)
    if last is not None and now_ts - last < CALL_GAP_HOURS * 3600:
        return False
    _last_call[username] = now_ts
    return True


def forget_calls() -> None:
    _last_call.clear()


def exchange_text(messages: List[Any]) -> str:
    """The last MAX_MESSAGES messages as "Person:" / "Sonic:" lines, oldest first. Pure."""
    lines = []
    for message in list(messages or [])[-MAX_MESSAGES:]:
        kind = getattr(message, "type", "")
        content = getattr(message, "content", "")
        if kind not in ("human", "ai") or not isinstance(content, str) or not content.strip():
            continue
        lines.append(f"{'Person' if kind == 'human' else 'Sonic'}: {' '.join(content.split())[:MAX_CHARS_PER_MESSAGE]}")
    return "\n".join(lines)


def parse(reply: Any) -> Optional[Dict[str, Any]]:
    """{"text", "kind", "days", "about"} from the model's reply, or None (null, not JSON, or no note). Pure."""
    text = reply.content if hasattr(reply, "content") else reply
    if isinstance(text, list):
        text = "".join(part.get("text", "") if isinstance(part, dict) else str(part) for part in text)
    match = re.search(r"\{.*\}", str(text or ""), re.DOTALL)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("letter"), str) or not data["letter"].strip():
        return None
    return {"text": data["letter"], "kind": data.get("kind"), "days": data.get("days"), "about": data.get("about")}


def validate(found: Optional[Dict[str, Any]], messages: List[Any]) -> Optional[Dict[str, Any]]:
    """The letter as it may be stored ({text, kind, days, anchor}), or None: it passes letters.clean, holds nothing the messages do not, and is about what the PERSON said. Pure."""
    if not found:
        return None
    from backend.utils.memory_grounding import ground_note

    recent = list(messages or [])[-MAX_MESSAGES:]
    person = " ".join(str(getattr(m, "content", "")) for m in recent if getattr(m, "type", "") == "human")
    sonic = " ".join(str(getattr(m, "content", "")) for m in recent if getattr(m, "type", "") == "ai")
    cleaned, _errors = letters.clean(found)
    if cleaned is None:
        return None
    if ground_note(cleaned["text"], user_text=person, assistant_text=sonic, names_anywhere=True).dropped:
        return None                              # a number, time, day or name the messages do not hold
    theirs = letters._words(person)
    if not (letters._words(cleaned["anchor"]) & theirs) or not (letters._words(cleaned["text"]) & theirs):
        return None
    return cleaned


def noted_line(letter: Dict[str, Any]) -> str:
    """The short line under the reply that says a letter is waiting for the person's OK. Pure."""
    return f"I wrote you a note to open in about {letter['days']} days: \"{letter['text']}\" Read it, and approve or delete it, under Memory, Letters."


async def capture(
    username: str,
    messages: List[Any],
    *,
    guest: bool,
    risk_active: bool,
    mood: Optional[Dict[str, Any]],
    invoke: Optional[Callable[[str], Awaitable[Any]]] = None,
    get_db_fn: Optional[Callable[[], Any]] = None,
    record: Optional[Callable[[Dict[str, int]], None]] = None,
    delivery_problem: Optional[Callable[[str], Optional[str]]] = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Proposes one letter from the latest exchange, if there is one. Runs as a background task: never raises. Returns {"noted": [line]} when a letter was proposed, else {}."""
    try:
        latest = next((str(m.content) for m in reversed(messages or []) if getattr(m, "type", "") == "human" and isinstance(getattr(m, "content", None), str)), "")
        if not letters.enabled() or not worth_a_look(latest, guest=guest, risk_active=risk_active, mood=mood):
            return {}
        if get_db_fn is None:
            from backend.utils.db_utils import get_db as get_db_fn
        if record is None:
            from backend.utils.self_counters import record_turn_counts as record
        if delivery_problem is None:
            from backend.services.letters_service import delivery_problem
        db = get_db_fn()
        if db is None:
            return {}
        if await asyncio.to_thread(delivery_problem, username):
            return {}                            # it could never be opened for them
        rows = await asyncio.to_thread(letters.list_for, db, username)
        if letters.room_problem(rows, proposing=True) or not _allow_call(username):
            return {}
        from backend.components.constraints import LETTER_CAPTURE_PROMPT

        if invoke is None:
            from backend.models.models import lite_llm

            invoke = lite_llm.ainvoke
        found = parse(await invoke(LETTER_CAPTURE_PROMPT.format(exchange=exchange_text(messages))))
        letter = validate(found, list(messages or []))
        if letter is None:
            await asyncio.to_thread(record, {"letter_capture_asked": 1, **({"letter_capture_refused": 1} if found else {})})
            return {}
        stored, _errors = await asyncio.to_thread(lambda: letters.add(db, username, letter, status=letters.PROPOSED, source="offered", now=now, proposing=True))
        await asyncio.to_thread(record, {"letter_capture_asked": 1, **({"letter_capture_proposed": 1} if stored else {})})
        return {"noted": [noted_line(letter)]} if stored else {}
    except Exception:
        logger.warning("[letter_capture] could not look for a letter to offer.", exc_info=True)
        return {}
