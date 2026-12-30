"""Sonic speaking first: a message waiting in the conversation when the user comes back.

Everything proactive so far rides inside a reply to something the user sent. This is the first time Sonic writes a message
nobody asked for, so it carries a stricter bar than anything else, and every rule below is mechanical:

- OPT-IN. Off until the user turns it on (a menu setting), and a user whose settings say otherwise is never messaged.
- ANCHORED. Only to something concrete the user already gave Sonic: an open loop whose day has passed (see open_loops.py),
  a goal that has gone quiet (memory_utils.find_stale_goal_to_nudge), or, when there is neither, a topic they told Sonic
  they're into (interest_anchor.py, which has stricter limits of its own). Never to a wish of Sonic's own: the wording is
  checked for "I wanted to check in", "I was curious", "I've been wondering", and the identity check runs on it too.
- RARE. At most one every MIN_HOURS_BETWEEN hours, never while its last message in the thread is still unanswered, never
  more than MAX_UNANSWERED in a row, and never until the person is out of a safety context (the time the safety layer itself takes to relax that level).
- QUIET. Only in an existing conversation, and only after a real pause since the last message.
- ON RETURN, NOT IN THE BACKGROUND. It is decided when the user opens a conversation (POST /api/chat/opening), so there is no
  scheduler, no push, and no message written while nobody was there. The timestamp is the moment it was written, so it never
  pretends otherwise, and Sonic must never say it looked into something "while you were away": nothing ran.
- VISIBLE. The message is stored with an `initiated` mark and shown as "Sonic started this".

If the model can't write an opener that passes the checks (one retry), a plain template is used instead, so the feature never
depends on the model behaving.
"""
import logging
import os
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Dict, Iterable, List, Optional

from backend.utils import interest_anchor
from backend.utils import letters
from backend.utils import open_loops as ol
from backend.utils.identity_checks import identity_reply_issue
from backend.utils.safety_utils import AFTER_CRISIS_HOURS, ELEVATED_HOURS, RISK_ACUTE, RISK_ELEVATED, RISK_IMMINENT
from backend.utils.time_utils import build_time_context, gap_seconds, local_today, sent_at, stamp

logger = logging.getLogger("SASS Logger")

SETTINGS_COLLECTION = "user_settings"
INITIATED_KEY = "initiated"
KIND_KEY = "initiated_kind"

MIN_HOURS_BETWEEN = 20
MAX_UNANSWERED = 3
# After a turn in a safety context no opening message is written until the person is out of it: as long as the safety layer takes to relax that level to "none" (backend/utils/safety_utils.py
# effective_risk), counted from the last turn that was in force, so a fixed week no longer keeps Sonic quiet after a moment that has passed. An unknown level waits the longest.
RISK_QUIET_HOURS = {RISK_ELEVATED: ELEVATED_HOURS, RISK_ACUTE: AFTER_CRISIS_HOURS, RISK_IMMINENT: AFTER_CRISIS_HOURS}
MIN_PAUSE_SECONDS = ol.FOLLOW_UP_MIN_GAP_SECONDS  # a real pause since the thread's last message
MAX_WORDS = 40
MAX_ANCHOR_CHARS = 140


def proactive_opening_enabled() -> bool:
    """A server-side kill switch (PROACTIVE_OPENING_ENABLED=false) for the whole feature, whatever users have chosen."""
    return os.getenv("PROACTIVE_OPENING_ENABLED", "true").strip().lower() not in ("0", "false", "no", "off")


# ---------------------------------------------------------------------------------------------------------------
# Per-user state (lives on the same per-user settings document as the other toggles)
# ---------------------------------------------------------------------------------------------------------------

def _parse(raw: Any) -> Optional[datetime]:
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(str(raw))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def load_state(db, username: str) -> Dict[str, Any]:
    doc = db[SETTINGS_COLLECTION].find_one(
        {"username": username},
        {"_id": 0, "proactive_opening": 1, "last_initiated_at": 1, "unanswered_initiations": 1, "no_initiation_until": 1,
         "last_interest_opening_at": 1},
    ) or {}
    return {
        "enabled": doc.get("proactive_opening") is True,
        "last_initiated_at": _parse(doc.get("last_initiated_at")),
        "unanswered": int(doc.get("unanswered_initiations") or 0),
        "quiet_until": _parse(doc.get("no_initiation_until")),
        "last_interest_at": _parse(doc.get("last_interest_opening_at")),
    }


def set_enabled(db, username: str, enabled: bool) -> bool:
    enabled = bool(enabled)
    db[SETTINGS_COLLECTION].update_one({"username": username}, {"$set": {"proactive_opening": enabled}}, upsert=True)
    return enabled


def record_initiation(db, username: str, now: datetime) -> None:
    db[SETTINGS_COLLECTION].update_one(
        {"username": username},
        {"$set": {"last_initiated_at": now.isoformat()}, "$inc": {"unanswered_initiations": 1}},
        upsert=True,
    )


def record_interest_opening(db, username: str, now: datetime) -> None:
    """An opener about something they're into was written: the next one of that kind waits interest_anchor.MIN_DAYS_BETWEEN days."""
    db[SETTINGS_COLLECTION].update_one({"username": username}, {"$set": {"last_interest_opening_at": now.isoformat()}}, upsert=True)


def opening_kind(message: Any) -> Optional[str]:
    """What an opener was anchored to ("loop", "goal" or "interest"), or None for a message that isn't one."""
    return (getattr(message, "additional_kwargs", None) or {}).get(KIND_KEY)


def reset_unanswered(db, username: str) -> None:
    """The user replied in the thread right after one: it was answered, so the run of unanswered ones starts over. A
    conditional update, so it writes only when there is something to reset."""
    db[SETTINGS_COLLECTION].update_one(
        {"username": username, "unanswered_initiations": {"$gt": 0}}, {"$set": {"unanswered_initiations": 0}}
    )


def note_risk(db, username: str, now: datetime, level: str = RISK_IMMINENT) -> None:
    """A turn was in a safety context at `level`: no opening message until the person is out of it (RISK_QUIET_HOURS), whatever else is due. `$max` only ever extends it."""
    until = (now + timedelta(hours=RISK_QUIET_HOURS.get(level, AFTER_CRISIS_HOURS))).isoformat()
    db[SETTINGS_COLLECTION].update_one({"username": username}, {"$max": {"no_initiation_until": until}}, upsert=True)


def _with_db(fn: Callable, *args, default=None):
    """Runs a state function against the real database, or returns `default` with none. Never raises."""
    try:
        from backend.utils.db_utils import get_db

        db = get_db()
        return fn(db, *args) if db is not None else default
    except Exception:
        logger.warning("[initiation] state operation failed.", exc_info=True)
        return default


def get_enabled(username: str) -> bool:
    return bool(_with_db(lambda db, u: load_state(db, u)["enabled"], username, default=False))


def update_enabled(username: str, enabled: bool) -> bool:
    return bool(_with_db(set_enabled, username, enabled, default=False))


def answered(username: str) -> None:
    _with_db(reset_unanswered, username)


def risk_escalated(username: str, level: str = RISK_IMMINENT, now: Optional[datetime] = None) -> None:
    _with_db(note_risk, username, now or datetime.now(timezone.utc), level)


# ---------------------------------------------------------------------------------------------------------------
# Whether to speak first at all
# ---------------------------------------------------------------------------------------------------------------

def _type_of(message: Any) -> str:
    return str(getattr(message, "type", "") or "")


def is_initiated(message: Any) -> bool:
    return bool((getattr(message, "additional_kwargs", None) or {}).get(INITIATED_KEY))


def refusal_reason(
    state: Dict[str, Any], transcript: List[Any], now: datetime, *, is_guest: bool = False, min_hours: Optional[float] = None
) -> Optional[str]:
    """Why Sonic must NOT open this conversation, or None if every gate passes."""
    if is_guest:
        return "guest"
    if not state["enabled"]:
        return "disabled"
    if state["quiet_until"] and now < state["quiet_until"]:
        return "recent_risk"
    if state["unanswered"] >= MAX_UNANSWERED:
        return "ignored"
    last = state["last_initiated_at"]
    if last and (now - last) < timedelta(hours=MIN_HOURS_BETWEEN if min_hours is None else min_hours):
        return "too_soon"
    return thread_refusal(transcript, now)


def thread_refusal(transcript: List[Any], now: datetime, min_pause: Optional[float] = None) -> Optional[str]:
    """The checks about the conversation itself, shared by every message Sonic writes first (the opener here and the admin
    digest in ops_digest.py): an existing thread, nothing already waiting, and a real pause since the last message."""
    if not any(_type_of(m) == "human" for m in transcript):
        return "new_thread"  # only an existing conversation, so a thread is never started by Sonic's own message
    final = transcript[-1]
    if _type_of(final) == "ai" and is_initiated(final):
        return "already_waiting"  # never twice in a row
    seconds = gap_seconds(sent_at(final), now)
    if seconds is None:
        return "unknown_gap"  # an unstamped (older) thread: an unknown time is never guessed
    if seconds < (MIN_PAUSE_SECONDS if min_pause is None else min_pause):
        return "recent_activity"
    return None


def pick_anchor(
    username: str,
    today: str,
    now: datetime,
    last_message_at: Optional[datetime],
    load_loops: Callable[[], List[Dict[str, Any]]],
    find_goal: Callable[[], Any],
    load_letters: Optional[Callable[[], List[Dict[str, Any]]]] = None,
    load_since: Optional[Callable[[Dict[str, Any]], List[str]]] = None,
) -> Optional[Dict[str, Any]]:
    """What the opener is about: a letter whose day has come (backend/utils/letters.py), else the most recent due open loop, else a goal that has gone quiet. Nothing else qualifies."""
    if load_letters is not None:
        try:
            due = letters.due_letters(load_letters(), today)
            if due:
                return letters.anchor_of(due[0], today, load_since(due[0]) if load_since else [])
        except Exception:
            logger.warning("[initiation] could not look for a letter that is due.", exc_info=True)
    loop = ol.select_followup(
        load_loops, today=today, now=now, last_message_at=last_message_at,
        source_type="conversational", risk_active=False, energy_tier="open", closing=False,
    )
    if loop:
        return {"kind": "loop", "id": loop["id"], "text": loop["text"], "due_date": loop["due_date"], **({"task": True} if loop.get("kind") == ol.TASK else {})}
    try:
        fact = find_goal()
    except Exception:
        logger.warning("[initiation] could not look for a quiet goal.", exc_info=True)
        return None
    if fact is not None:
        return {"kind": "goal", "id": fact.id, "text": str(fact.fact)[:MAX_ANCHOR_CHARS]}
    return None


# ---------------------------------------------------------------------------------------------------------------
# Writing it, and checking what was written
# ---------------------------------------------------------------------------------------------------------------

def _by_day(due_date: str, today: str) -> str:
    """A task's last day as it is said: "today", "tomorrow", "Friday"."""
    try:
        due, now = date.fromisoformat(due_date), date.fromisoformat(today)
    except ValueError:
        return "then"
    ahead = (due - now).days
    if ahead <= 1:
        return "today" if ahead <= 0 else "tomorrow"
    return due.strftime("%A") if ahead < 7 else f"{due.strftime('%A, %B')} {due.day}"


def _task(anchor: Dict[str, Any], today: str) -> str:
    if anchor["kind"] == letters.KIND:
        return letters.task(anchor)
    if anchor["kind"] == "loop" and anchor.get("check_in"):
        asking = "whether it is done yet" if anchor.get("asked_before") else "whether they have started on it yet"
        return (f"ask {asking}, make \"not yet\" an easy answer, and give no advice. They said they would get to this by "
                f"{_by_day(anchor.get('due_date', ''), today)}: \"{anchor['text']}\"")
    if anchor["kind"] == "loop":
        when = ol.describe_when(anchor.get("due_date", ""), today)
        if anchor.get("task"):
            return f"ask whether they got to this. {when.capitalize()} was the day they gave for it: \"{anchor['text']}\""
        known = [f"{word} {anchor[key]}" for key, word in (("with", "with"), ("where", "at")) if anchor.get(key)]
        detail = f" ({', '.join(known)}; you may use these names, they told you them)" if known else ""
        if when == "today":          # they may have mentioned it days ago
            return f"ask how this went. Today was the day for something they told you was coming up: \"{anchor['text']}\"{detail}"
        return f"ask how this went. {when.capitalize()} they mentioned something coming up: \"{anchor['text']}\"{detail}"
    if anchor["kind"] == interest_anchor.KIND:
        return (
            "ask ONE short, plain question (under 20 words) that invites them to tell you more about something they said "
            "they're into. Use only what this fact says: do NOT add details, names, titles, dates or plans, and do not guess "
            "what they have been doing or are looking for. Ask about the topic itself, never about their feelings, health, "
            "work, money or relationships. For the fact \"Plays in a band\" a good question is \"How's the band going "
            f"lately?\". The fact: \"{anchor['text']}\""
        )
    return f"ask how this is going. They told you about it and haven't mentioned it in a while: \"{anchor['text']}\""


def build_opening_prompt(anchor: Dict[str, Any], today: str, tz_name: Optional[str], now: datetime, issue: str = "") -> str:
    from backend.components.constraints import SONIC_ASSISTANT_PERSONA
    from backend.components.sonic_profile import profile_prompt_block

    prompt = (
        SONIC_ASSISTANT_PERSONA + profile_prompt_block() + build_time_context(tz_name, now)
        + "\nYOU ARE OPENING THIS CONVERSATION. The user hasn't typed anything; this is the first thing they will see when "
        f"they come back. Write ONE short message, at most {MAX_WORDS} words, in your own voice, that does exactly this: "
        f"{_task(anchor, today)}.\n"
        "Rules: ask exactly one question. Refer to what they told you plainly. Don't say you were thinking about them, "
        "wondering, curious, waiting, or that you wanted to check in; you didn't exist between conversations, and the only "
        "reason to write is that they mentioned this. Don't say 'welcome back' or remark on how long they've been away. No "
        "emoji, no exclamation marks, no preamble or sign-off, and don't mention settings or that you keep track of things.\n"
    )
    if issue:
        prompt += f"\nYour previous attempt was rejected because it {issue}. Write it again without that problem.\n"
    return prompt + "\nOPENING MESSAGE:\n"


_DESIRE_RES = [
    (re.compile(r"\bI(?:'d| would| just)?\s*(?:just\s+)?wanted to (?:check in|see how|touch base|reach out|ask)\b", re.I), "says it wanted to check in"),
    (re.compile(r"\bI(?:'ve| have| was)?\s*(?:been\s+)?(?:wondering|curious|thinking about|worried)\b", re.I), "claims it was wondering or curious"),
    (re.compile(r"\b(?:couldn'?t|can'?t) stop thinking\b|\bon my mind\b|\bkept thinking\b", re.I), "claims it kept thinking about it"),
    (re.compile(r"\bwelcome back\b|\bgood to see you\b|\b(?:it'?s been|been) (?:a while|a bit|so long)\b|\blong time\b|\bI missed\b", re.I), "remarks on their absence"),
    (re.compile(r"\bwhile you(?:'ve| have| were)? (?:been )?(?:away|gone|out)\b|\bsince you(?:'ve| have)? (?:been )?(?:gone|away)\b", re.I), "talks about the time they were away"),
    (re.compile(r"\b(?:I looked|I checked|I went|I did some|I dug)\b[^.?!]{0,40}\b(?:into|up|through)\b", re.I), "claims work it did while they were away"),
]
_EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF☀-➿]")
_STOPWORDS = {"the", "and", "has", "have", "with", "for", "that", "this", "from", "your", "about", "their", "they", "them",
              "was", "were", "will", "going", "coming", "mentioned", "something", "thing"}


def _content_words(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9']+", (text or "").lower()) if len(w) > 3 and w not in _STOPWORDS}


def _stems(text: str) -> set:
    """A task is named by its verb and a short noun ("plans to apply for an AI job"), and a question words them differently ("applying"), so these are compared by their start."""
    return {w[:4] for w in re.findall(r"[a-z0-9']+", (text or "").lower()) if len(w) >= 3 and w not in _STOPWORDS and w not in ("plan", "plans", "you", "get", "out")}


def opening_issue(text: str, anchor: Dict[str, Any]) -> Optional[str]:
    """What is wrong with a proposed opener, phrased to follow "it ", or None when it is fine."""
    body = (text or "").strip()
    if not body:
        return "was empty"
    words = len(body.split())
    if words > (letters.MAX_WORDS if anchor.get("kind") == letters.KIND else MAX_WORDS) + 5:
        return f"ran to {words} words"
    if body.count("?") != 1:
        return "did not ask exactly one question"
    if "!" in body or _EMOJI_RE.search(body):
        return "used an exclamation mark or emoji"
    if "<<<" in body or "\n\n" in body:
        return "was more than one short message"
    identity = identity_reply_issue(body)
    if identity:
        return f"was flagged by the identity check ({identity})"
    for pattern, label in _DESIRE_RES:
        if pattern.search(body):
            return label
    words_of = _stems if anchor.get("task") or anchor.get("check_in") else _content_words
    anchor_words = words_of(anchor.get("text", ""))
    if anchor_words and not (anchor_words & words_of(body)):
        return "never referred to what they actually mentioned"
    if anchor.get("kind") == interest_anchor.KIND:
        return interest_anchor.opening_issue(body, anchor.get("text", ""))
    if anchor.get("kind") == letters.KIND:
        return letters.opening_issue(body, anchor)
    return None


def fallback_opening(anchor: Dict[str, Any]) -> str:
    """A plain, always-acceptable opener, used when the model can't write one that passes the checks."""
    if anchor["kind"] == letters.KIND:
        return letters.fallback_opening(anchor)
    text = anchor["text"][:MAX_ANCHOR_CHARS].rstrip(" .")
    if anchor["kind"] == "loop" and (anchor.get("task") or anchor.get("check_in")):
        ask = "Did you?" if not anchor.get("check_in") else "Is it done yet?" if anchor.get("asked_before") else "Have you started yet?"
        return f"You said you'd get to this: \"{text}\". {ask}"
    if anchor["kind"] == "loop":
        return f"You mentioned this was coming up: \"{text}\". How did it go?"
    if anchor["kind"] == interest_anchor.KIND:
        return f"You mentioned this a while back: \"{text}\". What have you been up to with it lately?"
    return f"You mentioned this goal a while back: \"{text}\". How is it going?"


def _response_text(response: Any) -> str:
    content = response.content if hasattr(response, "content") else response
    if isinstance(content, list):
        content = "".join(part.get("text", "") if isinstance(part, dict) else str(part) for part in content)
    return re.sub(r"<<<FOLLOW_UP:.*?>>>", "", str(content or ""), flags=re.S).strip().strip('"').strip()


async def write_opening(
    invoke: Callable[[str], Awaitable[Any]], anchor: Dict[str, Any], today: str, tz_name: Optional[str], now: datetime
) -> Dict[str, Any]:
    """`{"text": ..., "fallback": bool}`: the model's opener if it passes the checks (one retry), else the template."""
    issue = ""
    for _ in range(2):
        try:
            text = _response_text(await invoke(build_opening_prompt(anchor, today, tz_name, now, issue)))
        except Exception:
            logger.warning("[initiation] the model failed to write an opener.", exc_info=True)
            break
        issue = opening_issue(text, anchor) or ""
        if not issue:
            return {"text": text, "fallback": False}
    return {"text": fallback_opening(anchor), "fallback": True}


# ---------------------------------------------------------------------------------------------------------------
# The whole decision, run when a conversation is opened
# ---------------------------------------------------------------------------------------------------------------

def _stamp_goal_nudged(username: str, fact_id: str, now: datetime) -> None:
    if str(fact_id).startswith("profile-interest-"):  # an interest from the profile page: no remembered fact to stamp, so it is kept with the settings
        from backend.utils.user_settings_utils import stamp_profile_interest_asked

        stamp_profile_interest_asked(username, fact_id, now.isoformat())
        return
    from backend.utils.memory_utils import load_user_facts, save_user_facts

    facts = load_user_facts(username)
    for fact in facts:
        if fact.id == fact_id:
            fact.last_nudged_at = now.isoformat()
    save_user_facts(username, facts)


async def count_refusal(reason: str) -> None:
    """Counts one declined opening under initiation_refused_<reason> (backend/utils/self_counters.py): a fixed list of reasons, no person and no text. An attempt is counted every time a
    conversation is opened and Sonic holds back, so the numbers measure how often it declined, not how many people. Never raises."""
    import asyncio

    try:
        from backend.utils.self_counters import record_turn_counts, tally

        counts: Dict[str, int] = {}
        tally(counts, "initiation_refused", reason)
        await asyncio.to_thread(record_turn_counts, counts)
    except Exception:
        logger.debug("[initiation] could not count a declined opening.", exc_info=True)


async def maybe_open_conversation(
    username: str,
    session_id: str,
    transcript: List[Any],
    *,
    tz_name: Optional[str],
    invoke: Callable[[str], Awaitable[Any]],
    save: Callable[[str, str, list], Any],
    now: Optional[datetime] = None,
    is_guest: bool = False,
    db=None,
    min_hours: Optional[float] = None,
) -> Optional[Dict[str, Any]]:
    """Appends and saves one opening message to `transcript` and returns it as `{type, content, sent_at, initiated}`, or
    returns None (the usual case) when any gate says no or nothing qualifies. Never raises: a failure here must not stop
    a conversation from opening."""
    import asyncio

    try:
        if not proactive_opening_enabled():
            return None
        if db is None:
            from backend.utils.db_utils import get_db

            db = get_db()
        if db is None:
            return None
        moment = now or datetime.now(timezone.utc)
        state = await asyncio.to_thread(load_state, db, username)
        reason = refusal_reason(state, transcript, moment, is_guest=is_guest, min_hours=min_hours)
        if reason:
            logger.debug("[initiation] not opening %s::%s: %s", username, session_id, reason)
            await count_refusal(reason)
            return None

        today = local_today(tz_name, moment)
        last_message_at = sent_at(transcript[-1])

        def find_goal():
            from backend.utils.memory_utils import find_stale_goal_to_nudge

            return find_stale_goal_to_nudge(username)

        def load_since(letter: Dict[str, Any]) -> List[str]:
            from backend.utils.memory_utils import load_user_facts

            return letters.since_notes(letter, load_user_facts(username))

        def load_letters() -> List[Dict[str, Any]]:
            rows = letters.list_for(db, username)
            stale = letters.stale_ids(rows, today)
            if stale:
                letters.expire(db, username, stale)           # a letter long past its day is never delivered
                expired[0] = len(stale)
                rows = [r for r in rows if r.get("id") not in stale]
            return rows

        expired = [0]
        anchor = await asyncio.to_thread(
            pick_anchor, username, today, moment, last_message_at, lambda: ol.list_loops(db, username), find_goal,
            load_letters if letters.enabled() else None, load_since,
        )
        if expired[0]:
            from backend.utils.self_counters import record_turn_counts as _record

            await asyncio.to_thread(_record, {"letter_expired": expired[0]})
        if not anchor and interest_anchor.allowed(state, moment):
            # Last and lightest: nothing to follow up on, so a topic they told Sonic they're into (interest_anchor.py).
            anchor = await interest_anchor.choose_interest(username, invoke, moment)
        if not anchor:
            await count_refusal("no_anchor")
            return None

        written = await write_opening(invoke, anchor, today, tz_name, moment)
        from langchain_core.messages import AIMessage

        marks = {INITIATED_KEY: True, KIND_KEY: anchor["kind"]}
        if anchor["kind"] == letters.KIND:
            marks.update({"letter_id": anchor["id"], "letter_kind": anchor.get("letter_kind")})       # so the page can offer Held up / Didn't / Not sure under a delivered guess
        message = stamp(AIMessage(content=written["text"], additional_kwargs=marks), moment)
        transcript.append(message)
        await asyncio.to_thread(save, username, session_id, transcript)

        # Offered once: the loop or goal is closed for good, and the run of unanswered openings counts it.
        if anchor["kind"] == letters.KIND:
            await asyncio.to_thread(letters.mark_delivered, db, username, anchor["id"], moment)
        elif anchor["kind"] == "loop":
            await asyncio.to_thread(ol.set_status, db, username, anchor["id"], ol.ASKED, moment)
        else:
            # A goal or an interest: the fact's own "last nudged" stamp is what spaces out asking about it again.
            await asyncio.to_thread(_stamp_goal_nudged, username, anchor["id"], moment)
        await asyncio.to_thread(record_initiation, db, username, moment)
        if anchor["kind"] == interest_anchor.KIND:
            await asyncio.to_thread(record_interest_opening, db, username, moment)

        from backend.utils.self_counters import record_turn_counts

        counts = {"initiation_offered": 1, "offer_made_kind_opener": 1}      # an opener is also an offer the welcome goal counts (backend/utils/offer_response.py)
        if anchor["kind"] == interest_anchor.KIND:
            counts["initiation_interest_offered"] = 1
        if anchor["kind"] == letters.KIND:
            counts["letter_delivered"] = 1
        if written["fallback"]:
            counts["initiation_fallback"] = 1
        await asyncio.to_thread(record_turn_counts, counts)
        opened = {"type": "ai", "content": written["text"], "sent_at": message.additional_kwargs.get("sent_at"), INITIATED_KEY: True}
        if anchor["kind"] == letters.KIND:
            opened.update({KIND_KEY: anchor["kind"], "letter_id": anchor["id"], "letter_kind": anchor.get("letter_kind")})
        return opened
    except Exception:
        logger.warning("[initiation] could not open the conversation.", exc_info=True)
        return None


async def open_for_request(
    username: str,
    session_id: str,
    chat_sessions: Dict[str, Any],
    *,
    load: Callable[[str, str], List[Any]],
    sync: Callable[[str, str, List[Any]], Any],
    get_timezone: Callable[[str], str],
    get_llm: Callable[[str], Any],
    save: Callable[[str, str, list], Any],
    is_guest: bool = False,
    now: Optional[datetime] = None,
    db=None,
    returned: bool = False,
    busy: Callable[[str], bool] = lambda key: False,
    embed: Optional[Callable[[str], Optional[List[float]]]] = None,
    from_schedule: bool = False,
) -> Optional[Dict[str, Any]]:
    """The body of POST /api/chat/opening. `returned` is the open page looking again (the tab came back, or some minutes passed): only a
    same-day follow-up (backend/utils/follow_ups.py) is considered then, never an opener or a digest, and a "no" is not counted. It loads the conversation the way a chat turn does (so an opener lands in the same
    in-memory transcript the next turn will use) and decides. For a user who hasn't opted in, nothing is loaded at all.
    `from_schedule` is the server looking on its own (backend/services/follow_up_schedule.py): as `returned`, with the person's own budget checked too."""
    import asyncio

    from backend.utils import follow_ups, ops_digest
    from backend.utils.user_settings_utils import TOGGLE_LOCKED_USERS

    session_id = (session_id or "").strip()
    if not session_id or is_guest or username in TOGGLE_LOCKED_USERS:
        return None
    returned = returned or from_schedule
    opener_on = await asyncio.to_thread(get_enabled, username)
    opted_in = opener_on
    digest_on = False if returned else await asyncio.to_thread(ops_digest.get_enabled, username)  # a separate, admin-only toggle
    held_back = None if opener_on else "opener_off"          # why no opener is possible before any gate looks at the conversation (counted below)
    reach_hours = None
    profile: Dict[str, Any] = {}
    if opener_on:
        # The person's reach dial (backend/utils/reach.py): "none" turns openers off with everything else, and the other levels set the wait between two.
        from backend.utils import reach
        from backend.utils.user_settings_utils import get_user_profile

        profile = await asyncio.to_thread(get_user_profile, username)
        level = reach.reach_of(profile)
        reach_hours = level.opener_hours
        opener_on = level.level != reach.NONE
        held_back = None if opener_on else "reach_none"
    if opener_on:
        from backend.utils import budget_guard

        # An opener costs model calls and nobody asked for it: paused in low-power mode (the usage budget guard).
        low = budget_guard.low_power(await asyncio.to_thread(budget_guard.current_state))
        if not low and from_schedule:                 # nobody is at the keyboard: their own limit counts as well
            low = budget_guard.low_power(await asyncio.to_thread(budget_guard.current_state, username=username))
        if low:
            opener_on = False
            held_back = "low_power"
    key = f"{username}::{session_id}"

    async def transcript() -> List[Any]:
        # Reads the stored thread, megabytes for a long one: on the event loop that froze every request for as long as the database took.
        if key not in chat_sessions:
            chat_sessions[key] = await asyncio.to_thread(load, username, session_id)
        else:
            await asyncio.to_thread(sync, username, session_id, chat_sessions[key])
        return chat_sessions[key]

    if opted_in and not from_schedule:
        handed = await follow_ups.hand_over(username, session_id, transcript, db=db)
        if handed:
            return handed
    # One writer per person: the server's own look and an opening page must not each add a message (the opener does not check the thread again before saving).
    if not follow_ups.claim(username):
        return None                                   # something is being written for them right now: the next look gets it
    try:
        if digest_on:
            # First, and never together with the opener: once a digest is waiting, the opener's own "already waiting" gate holds.
            posted = await ops_digest.maybe_post_digest(
                username, session_id, await transcript(), save=save, now=now, is_guest=is_guest, db=db,
            )
            if posted:
                return posted
        if opted_in:
            # A plan whose time has passed comes before anything else Sonic might open with. The thread is only read when there is one.
            asked = await follow_ups.maybe_follow_up(
                username, session_id, transcript, tz_name=await asyncio.to_thread(get_timezone, username),
                invoke=lambda prompt: get_llm(username).ainvoke(prompt), save=save, busy=busy, blocked=held_back, profile=profile, embed=embed, now=now, db=db, from_schedule=from_schedule, claimed=True,
            )
            if asked:
                return asked
        if returned:
            return None
        if not opener_on:
            if not digest_on:
                await count_refusal(held_back or "opener_off")
            return None
        return await maybe_open_conversation(
            username, session_id, await transcript(),
            tz_name=await asyncio.to_thread(get_timezone, username),
            invoke=get_llm(username).ainvoke, save=save, now=now, is_guest=is_guest, db=db, min_hours=reach_hours,
        )
    finally:
        follow_ups.release(username)
