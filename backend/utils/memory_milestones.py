"""Sonic noticing, on its own, that memory.md should change: something noted there has happened, been finished or changed, or the person reports a milestone (2026-12-02).

WHY HERE. A turn with tools has save_note and is told to use it for this. A plain reply has no tools, so after it is on its way ONE small model call looks at their message against the file and may
propose a change, shown as a card under the reply. The reply is never held for it, and nothing is saved here: the card is saved on a press, or at once if their edit-approval setting says so.

GATES, in code, before any model call: signed in; no safety context; not low; a plain reply (no tools ran, no attachment); not a message about notes (that is a tool turn); something in it reads as
done or reached, or it is about what the file already says. At most one card in GAP_MESSAGES messages of a conversation.

WHAT IS REFUSED after the call: a time, number, weekday or month neither their message nor the file holds; sensitive ground (backend/utils/interest_anchor.py); a line that reads as an order; and a
bare removal. Nothing of the message or the file is logged; counts only.
"""
import asyncio
import json
import logging
import re
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Optional
from zoneinfo import ZoneInfo

from backend.utils import note_requests, sonic_folder

logger = logging.getLogger("SASS Logger")

GAP_MESSAGES = 8                # after a card, this many messages of the conversation (theirs and Sonic's) before another is considered: a declined one is not offered again at once
MIN_MESSAGE_CHARS = 8
MAX_MESSAGE_CHARS = 1500        # longer is a paste or a task, not news
MAX_PREVIOUS_CHARS = 600
WAIT_SECONDS = 8.0              # how long the end of the stream waits for the card; later than this it is dropped
LOW_VALENCES = ("low", "distressed")
SUMMARY = "Something that looks finished or new, if you want it kept"

# Something done, reached or changed. Deliberately wide: the model decides, and says nothing most of the time.
_CUE_RE = re.compile(
    r"\b(?:finished|completed|passed|shipped|launched|merged|deployed|released|submitted|signed|booked|cancel(?:l)?ed|postponed|rescheduled|graduated|finally|milestone|checkpoint"
    r"|wrapped (?:it )?up|handed (?:it )?in|turned (?:it )?in|(?:dropped|picked) (?:(?:it|them|\w+) ){0,3}(?:off|up)"
    r"|went (?:really |pretty |so )?(?:well|great|good|fine|ok|okay|badly|amazing|smoothly)|(?:it'?s|that'?s|all|now) done"
    r"|(?:i|we)(?:'?ve| have)? (?:just |finally |already )?(?:did|done|made|got|fixed|sent|paid|bought|moved|started|quit|went|restrung|set up))\b",
    re.IGNORECASE,
)
_WORD_RE = re.compile(r"[a-z][a-z']{4,}")
_COMMON = frozenset(
    "about after again being could doing going their there these thing things think those would should really today tomorrow yesterday which while where because still other first memory notes might "
    "maybe something anything".split()
)

_shown: Dict[str, int] = {}          # conversation -> how many messages it held when a card was last made


def forget_shown() -> None:
    _shown.clear()


def _only_questions(message: str) -> bool:
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", message) if s.strip()]
    return bool(sentences) and all(s.endswith("?") for s in sentences)


def worth_a_look(message: str, *, guest: bool, risk_active: bool, mood: Optional[Dict[str, Any]], plain_turn: bool, attachments: bool) -> bool:
    """The gates that need nothing from the database. Pure."""
    text = str(message or "").strip()
    if guest or risk_active or not plain_turn or attachments:
        return False
    if not MIN_MESSAGE_CHARS <= len(text) <= MAX_MESSAGE_CHARS or _only_questions(text) or note_requests.asks_about_notes(text):
        return False
    mood = mood or {}
    return not (str(mood.get("valence")) in LOW_VALENCES and not mood.get("lift_this_turn"))


def cue(message: str, memory_text: str) -> bool:
    """Whether the message reads as something done or reached, or shares two or more telling words with the file (it is about something noted there). Pure."""
    if _CUE_RE.search(str(message or "")):
        return True
    words = lambda text: set(_WORD_RE.findall(str(text or "").casefold())) - _COMMON
    return len(words(message) & words(memory_text)) >= 2


def spaced(key: str, messages_now: int) -> bool:
    last = _shown.get(key)
    return last is None or messages_now < last or messages_now - last >= GAP_MESSAGES


def today_for(user_tz: Optional[str], now: Optional[datetime] = None) -> datetime:
    now = now or datetime.now(timezone.utc)
    try:
        return now.astimezone(ZoneInfo(str(user_tz)))
    except Exception:
        return now


def parse(reply: Any) -> Optional[Dict[str, str]]:
    """The change the model named, as save_note's arguments, or None (the usual answer). Pure."""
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
    if not isinstance(data, dict) or data.get("none") or not isinstance(data.get("text"), str) or not data["text"].strip():
        return None          # an empty text would only remove: nothing is taken out without being asked
    return {key: data[key] for key in ("text", "old_text", "title") if isinstance(data.get(key), str)}


def allowed(args: Dict[str, str], *, message: str, memory_text: str, today: datetime) -> bool:
    """Whether the model's words may be shown: no time, number, weekday or month that neither the message nor the file (nor today's date) holds, nothing sensitive, no line that reads as an order."""
    from backend.services.tool_agent_memory import reads_as_an_order
    from backend.utils.interest_anchor import is_sensitive
    from backend.utils.memory_grounding import ungrounded_kinds

    written = f"{args.get('title', '')}\n{args.get('text', '')}"
    old = args.get("old_text", "")
    new_lines = [line for line in written.splitlines() if line.strip() and line.strip() not in old]
    new = "\n".join(new_lines)
    if is_sensitive(new) or any(reads_as_an_order(line) for line in new_lines):
        return False
    source = f"{message}\n{memory_text}\n{today:%A, %B} {today.day}, {today.year} {today:%Y-%m-%d}"
    return not ungrounded_kinds(new, user_text=source)


async def propose_update(
    *, username: str, key: str, message: str, previous_reply: str, messages_now: int, untrusted: bool, user_tz: Optional[str], llm: Any, get_db: Callable[[], Any],
    record: Optional[Callable[[Dict[str, int]], None]] = None, now: Optional[datetime] = None,
) -> Optional[Dict[str, Any]]:
    """The card (the `memory_proposal` event's body) for a change worth offering after this message, or None. `untrusted`: the previous reply carried text someone else wrote, so the card must wait for a
    press. Call only after worth_a_look. Never raises; saves nothing."""
    try:
        from backend.components.constraints import MEMORY_UPDATE_PROMPT
        from backend.services import sonic_folder_tools

        if record is None:
            from backend.utils.self_counters import record_turn_counts as record
        if not spaced(key, messages_now):
            return None
        db = await asyncio.to_thread(get_db)
        if db is None:
            return None
        current = (await asyncio.to_thread(sonic_folder.memory_file, db, username))["text"]
        if not cue(message, current):
            return None
        today = today_for(user_tz, now)
        prompt = MEMORY_UPDATE_PROMPT.format(
            today=f"{today:%A, %B} {today.day}, {today.year}", memory=current[:sonic_folder.READ_CHARS] or "(empty)",
            previous="" if untrusted else " ".join(str(previous_reply or "").split())[:MAX_PREVIOUS_CHARS], message=str(message).strip(),
        )
        args = parse(await llm.ainvoke(prompt))
        if args is None:
            await asyncio.to_thread(record, {"memory_check_run": 1})
            return None
        card = None
        if allowed(args, message=message, memory_text=current, today=today):
            _told, card = await asyncio.to_thread(lambda: sonic_folder_tools.propose(db, username, args, must_ask=untrusted))
        if card is None:
            await asyncio.to_thread(record, {"memory_check_run": 1, "memory_check_refused": 1})
            return None
        _shown[key] = messages_now
        await asyncio.to_thread(record, {"memory_check_run": 1, "memory_check_proposed": 1})
        return {**card, "summary": SUMMARY, "awaiting_decision": False, "after_reply": True}
    except Exception as problem:
        # The kind of error only: a database or model error can quote what it was given, which here is the person's file and message.
        logger.warning("[memory_milestones] could not look for an update (%s).", type(problem).__name__)
        return None
