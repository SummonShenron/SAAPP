"""Letters to later (design: docs/SAAPP_letters_to_later_design.md, 2026-12-09): a short note Sonic writes to one person now, sealed for a day, and reopened with them when that day comes.

WHAT IT IS. Retrieval gated on a date, like the facts and shared moments: the stored text comes back word for word, and Sonic says when it was written and, only if the person has told it
something since, how it held up. It never claims to remember writing it, to have waited, or to have felt anything about the gap (the checks below, and backend/utils/identity_checks.py).

PRIVATE. A letter belongs to one person: only they see it (the Memory page), it is deletable one by one, and wiped by "Clear all" (backend/utils/memory_erase.py). It never feeds anything
shared; only counts leave it (backend/utils/self_counters.py LETTER_KEYS).

TWO KINDS, both checkable. `prediction`: Sonic's guess about how something they said turns out (no question mark; they answer Held up / Didn't / Not sure, and that tap, never Sonic's own
say-so, is the record). `question`: one question to ask once the time has passed (it ends in a question mark).

STATES. proposed (Sonic offered it; used only once the person approves) -> sealed (waiting for its day) -> delivered; or declined, or expired (more than EXPIRE_DAYS_AFTER_DUE past its day:
a stale letter is never delivered). A letter the person asked for is sealed at once, after they pressed Apply on its card (backend/services/letters_service.py).

DELIVERY. On the opening path (backend/utils/initiation.py): a due letter is the first thing an opener may be about, under every gate that applies to any opener. Pure apart from the storage
functions, which take the database.
"""
import os
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

COLLECTION = "letters"
KIND = "letter"                                    # the opener's anchor kind (backend/utils/initiation.py)
PROPOSED, SEALED, DELIVERED, DECLINED, EXPIRED = "proposed", "sealed", "delivered", "declined", "expired"
STATUSES = (PROPOSED, SEALED, DELIVERED, DECLINED, EXPIRED)
PREDICTION, QUESTION = "prediction", "question"
KINDS = (PREDICTION, QUESTION)
HELD, MISSED, UNSURE = "held", "missed", "unsure"
OUTCOMES = (HELD, MISSED, UNSURE)

MIN_TEXT, MAX_TEXT = 15, 300
MIN_DAYS, MAX_DAYS = 3, 60
MAX_PENDING = 3                                    # proposed + sealed letters one person may have at once
MAX_PROPOSED = 1                                   # Sonic's own offers waiting for the person's OK
EXPIRE_DAYS_AFTER_DUE = 14
MAX_ANCHOR_CHARS = 140
MAX_WORDS = 55                                     # an opener about a letter says when, what, and asks: a little longer than the usual 40
MAX_SINCE = 4
MAX_KEPT = 40                                      # delivered and finished letters kept per person

_STOP = frozenset("that this with have been just like what your they them there their about from would could should really still very much when then than into also some more were will the and for you "
                  "are was has had not but all can its our out how why who she him his her one any get got".split())


def _words(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9']{4,}", (text or "").lower()) if w not in _STOP}


def enabled() -> bool:
    """A kill switch (LETTERS_ENABLED=false) for the whole feature."""
    return os.getenv("LETTERS_ENABLED", "true").strip().lower() not in ("0", "false", "no", "off")


# A message that asks for a note to be opened later. Loose on purpose: it only decides whether the tool is offered; the card is what the person actually agrees to.
_REQUEST_RE = re.compile(
    r"\bletters? (?:to|for) (?:me|myself|later|the future|after|when)\b|\b(?:write|leave|seal|make) me a letter\b|\bnote (?:to|for) (?:me|myself|later|the future)\b|\b(?:write|leave|seal|make) (?:me )?(?:a )?(?:note|message)\b[^.?!]{0,40}\b(?:later|open|read|in (?:a|\d+)|after)\b"
    r"|\btell me (?:in|after|when|once)\b[^.?!]{0,50}\b(?:what you think|how (?:it|that|this) (?:went|turned)|if (?:you|it))\b|\b(?:check back|circle back|come back to (?:this|that)|revisit (?:this|that|it))\b[^.?!]{0,30}\b(?:with me )?(?:in|after|on)\b"
    r"|\bremind me what you (?:thought|think)\b|\bguess now\b[^.?!]{0,60}\b(?:later|then|check)\b",
    re.I,
)


def looks_like_request(message: str) -> bool:
    """Whether the message asks Sonic for a letter or a note to be opened later. Pure."""
    return bool(_REQUEST_RE.search(message or ""))


def pretty_day(day: str) -> str:
    """'2026-11-03' as '3 November' (the year is left off: a letter is at most 60 days old). Pure."""
    try:
        parsed = date.fromisoformat(str(day)[:10])
    except ValueError:
        return str(day)
    return f"{parsed.day} {parsed.strftime('%B')}"


# What a note written NOW for later must not promise about the time in between (the shared identity check does not look for these forward-looking claims).
_GAP_FEELING_RE = re.compile(r"\bI(?:'ll| will| am going to|'m going to) (?:be )?(?:so |very |really )?(?:thinking|hoping|waiting|worrying|worried|rooting|nervous|anxious|excited|eager|looking forward|missing|counting)\b"
                             r"|\bI(?:'ll| will) (?:miss|worry|wait|hope|think of you|think about you)\b|\bI (?:can't|cannot) wait\b|\bI(?:'m| am) (?:looking forward|counting the)\b", re.I)


def clean(raw: Any) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    """({text, kind, days, anchor}, []) for a letter that may be stored, or (None, the reasons, phrased for the model that wrote it). Pure."""
    from backend.utils.identity_checks import identity_reply_issue
    from backend.utils.interest_anchor import is_sensitive
    from backend.utils.open_loops import is_sensitive as loop_sensitive

    errors: List[str] = []
    raw = raw if isinstance(raw, dict) else {}
    text = " ".join(str(raw.get("text") or "").split())
    kind = str(raw.get("kind") or "").strip().lower()
    anchor = " ".join(str(raw.get("anchor") or raw.get("about") or "").split())[:MAX_ANCHOR_CHARS]
    try:
        days = int(raw.get("days"))
    except (TypeError, ValueError):
        days = 0
    if kind not in KINDS:
        errors.append(f"kind: one of {', '.join(KINDS)}")
    if not MIN_TEXT <= len(text) <= MAX_TEXT:
        errors.append(f"text: {MIN_TEXT} to {MAX_TEXT} characters")
    if kind == PREDICTION and "?" in text:
        errors.append("text: a prediction is a statement, with no question mark")
    if kind == QUESTION and not (text.endswith("?") and text.count("?") == 1):
        errors.append("text: a question is one question, ending in a question mark")
    if not MIN_DAYS <= days <= MAX_DAYS:
        errors.append(f"days: a whole number from {MIN_DAYS} to {MAX_DAYS}")
    if not anchor:
        errors.append("about: the thing they told you that this is about")
    if text and (is_sensitive(text) or loop_sensitive(text) or is_sensitive(anchor) or loop_sensitive(anchor)):
        errors.append("text: it touches health, law, money trouble, loss or a sensitive topic, which is never kept as a letter")
    if text and (identity_reply_issue(text) or _GAP_FEELING_RE.search(text)):
        errors.append("text: it claims a feeling or a memory Sonic does not have")
    if errors:
        return None, errors
    return {"text": text, "kind": kind, "days": days, "anchor": anchor}, []


# ---- which one is due, and what to say about it -----------------------------------------------------------------------------------------------

def _day_of(value: Any) -> str:
    return str(value or "")[:10]


def due_letters(rows: Iterable[Dict[str, Any]], today: str) -> List[Dict[str, Any]]:
    """Sealed letters whose day has come and is not stale, the earliest day first. Pure."""
    try:
        limit = (date.fromisoformat(today) - timedelta(days=EXPIRE_DAYS_AFTER_DUE)).isoformat()
    except ValueError:
        return []
    return sorted((r for r in rows if r.get("status") == SEALED and limit <= _day_of(r.get("due")) <= today), key=lambda r: (_day_of(r.get("due")), str(r.get("written_at") or "")))


def stale_ids(rows: Iterable[Dict[str, Any]], today: str) -> List[str]:
    """Ids of sealed letters more than EXPIRE_DAYS_AFTER_DUE past their day. Pure."""
    try:
        limit = (date.fromisoformat(today) - timedelta(days=EXPIRE_DAYS_AFTER_DUE)).isoformat()
    except ValueError:
        return []
    return [r["id"] for r in rows if r.get("status") == SEALED and _day_of(r.get("due")) and _day_of(r.get("due")) < limit]


def since_notes(letter: Dict[str, Any], facts: Iterable[Any]) -> List[str]:
    """What the person has told Sonic SINCE the letter was written that is about the same thing (an active saved note, made or changed after `written_at`, sharing a content word with the
    letter or what it was about), at most MAX_SINCE, each trimmed. These are the only grounds for saying how a letter held up. Pure."""
    written = str(letter.get("written_at") or "")
    wanted = _words(f"{letter.get('text', '')} {letter.get('anchor', '')}")
    found: List[str] = []
    for fact in facts or []:
        stamp = str(getattr(fact, "updated_at", "") or getattr(fact, "created_at", "") or "")
        text = " ".join(str(getattr(fact, "fact", "") or "").split())
        if not getattr(fact, "active", True) or not text or not stamp or stamp <= written:
            continue
        if wanted & _words(text) and text not in found:
            found.append(text[:MAX_ANCHOR_CHARS])
    return found[:MAX_SINCE]


def anchor_of(letter: Dict[str, Any], today: str, since: Optional[List[str]] = None) -> Dict[str, Any]:
    """What the opener is built from (initiation.pick_anchor's shape plus what only a letter needs). Pure."""
    return {"kind": KIND, "id": letter["id"], "text": letter["text"], "letter_kind": letter.get("kind"), "written": _day_of(letter.get("written_at")), "today": today, "since": list(since or [])}


def task(anchor: Dict[str, Any]) -> str:
    """The instruction for the opener's writer (initiation._task). Pure."""
    when = pretty_day(anchor["written"])
    if anchor.get("since"):
        known = "What they have told you since, and the ONLY grounds for saying how it went: " + " | ".join(f'"{note}"' for note in anchor["since"]) + ". Say whether it held up only as far as these say."
    else:
        known = "They have not told you anything since that settles it, so do NOT say whether it held up or was right or wrong; say you cannot tell yet and ask."
    if anchor.get("letter_kind") == QUESTION:
        return (f"open a note you wrote for them on {when}, to be opened today. It was a question to ask them today: \"{anchor['text']}\". Say that you wrote this question on {when} (use the date or "
                f"\"N days ago\"), then ask it as your ONE question, in your own words if you like but keeping its meaning")
    return (f"open a note you wrote for them on {when}, to be opened today. You wrote this guess: \"{anchor['text']}\". Say that you wrote it on {when} (use the date or \"N days ago\"), say "
            f"in a few words what it said, then ask ONE question: did it hold up? {known} Do not say you remember writing it, that you waited, or how you felt about the time between")


_REMEMBER_RE = re.compile(r"\bI (?:still )?(?:remember|recall|remembered|recalled)\b|\bI(?:'ve| have) been (?:waiting|looking forward|holding|saving)\b|\bI waited\b|\bI (?:was|am) (?:looking forward|excited|nervous|eager|anxious)\b|\bI (?:couldn'?t|could not) wait\b", re.I)
_VERDICT_RE = re.compile(r"\bI was (?:right|wrong)\b|\byou were (?:right|wrong)\b|\bit (?:held|turned out|worked out)\b|\bI (?:got|called) it\b|\bturned out\b", re.I)
_AGO_RE = re.compile(r"\b(?:\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten|a couple of|a few|several) (?:days?|weeks?|months?) ago\b|\blast (?:week|month)\b|\bthe other week\b", re.I)


def opening_issue(text: str, anchor: Dict[str, Any]) -> Optional[str]:
    """What is wrong with a proposed opener about a letter, phrased to follow "it ", or None: it must say when the letter was written, claim no memory or feeling about the gap, and not rule on
    how the guess went unless the person has told Sonic something since. (The shared opener checks run as well.) Pure."""
    body = text or ""
    try:
        written = date.fromisoformat(anchor["written"])
        month = written.strftime("%B").lower()
        dated = month in body.lower() or written.strftime("%b").lower() + " " in body.lower() or bool(_AGO_RE.search(body))
    except (KeyError, ValueError):
        dated = True
    if not dated:
        return "never said when the note was written"
    if _REMEMBER_RE.search(body):
        return "claimed to remember writing it, to have waited, or to have felt something about the time between"
    if anchor.get("letter_kind") == PREDICTION and not anchor.get("since") and _VERDICT_RE.search(body):
        return "said how the guess went although they have told you nothing since that settles it"
    return None


def fallback_opening(anchor: Dict[str, Any]) -> str:
    """A plain opener that passes every check, for when the model cannot write one. Pure."""
    when = pretty_day(anchor["written"])
    text = anchor["text"].rstrip(" .")
    if anchor.get("letter_kind") == QUESTION:
        return f"On {when} I wrote down a question to ask you today: {anchor['text']}"
    return f"On {when} I wrote you this note to open today: \"{text}\". Did it hold up?"


# ---- storage -----------------------------------------------------------------------------------------------------------------------------------

def list_for(db: Any, username: str) -> List[Dict[str, Any]]:
    """Every letter of this person, soonest day first. Blocking; none without a database."""
    if db is None or not username:
        return []
    rows = list(db[COLLECTION].find({"username": username}, {"_id": 0}))
    return sorted(rows, key=lambda r: (str(r.get("due") or r.get("written_at") or ""), str(r.get("written_at") or "")))


def pending(rows: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [r for r in rows if r.get("status") in (PROPOSED, SEALED)]


def room_problem(rows: Iterable[Dict[str, Any]], *, proposing: bool = False) -> Optional[str]:
    """Why one more letter may not be added now (a sentence the person can act on), or None. Pure."""
    waiting = pending(rows)
    if len(waiting) >= MAX_PENDING:
        return f"you already have {MAX_PENDING} letters waiting; open or delete one first"
    if proposing and len([r for r in waiting if r.get("status") == PROPOSED]) >= MAX_PROPOSED:
        return "one letter is already waiting for your OK"
    return None


def _due_from(now: datetime, days: int) -> str:
    return (now.date() + timedelta(days=days)).isoformat()


def add(db: Any, username: str, raw: Any, *, status: str, source: str, now: Optional[datetime] = None, proposing: bool = False) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    """Stores a letter as `status` (SEALED for one they asked for and pressed Apply on, PROPOSED for one Sonic offered). Refuses a letter that does not pass `clean`, the same text twice, and a
    person who has no room. A sealed letter's day is set here, from today. Blocking."""
    now = now or datetime.now(timezone.utc)
    cleaned, errors = clean(raw)
    if cleaned is None:
        return None, errors
    existing = list_for(db, username)
    problem = room_problem(existing, proposing=proposing)
    if problem:
        return None, [problem]
    if any(r.get("text", "").lower() == cleaned["text"].lower() and r.get("status") in (PROPOSED, SEALED) for r in existing):
        return None, ["this letter is already there"]
    letter = {**cleaned, "id": uuid.uuid4().hex, "username": username, "status": status, "source": source, "written_at": now.isoformat(), "due": _due_from(now, cleaned["days"]) if status == SEALED else None,
              "sealed_at": now.isoformat() if status == SEALED else None, "delivered_at": None, "outcome": None}
    db[COLLECTION].insert_one(dict(letter))
    _trim(db, username)
    return letter, []


def _trim(db: Any, username: str) -> None:
    """Keeps the newest MAX_KEPT finished letters (delivered, declined, expired). Never raises."""
    try:
        done = [r for r in list_for(db, username) if r.get("status") in (DELIVERED, DECLINED, EXPIRED)]
        for old in sorted(done, key=lambda r: str(r.get("written_at") or ""))[:-MAX_KEPT]:
            db[COLLECTION].delete_one({"username": username, "id": old["id"]})
    except Exception:
        pass


def get_one(db: Any, username: str, letter_id: str) -> Optional[Dict[str, Any]]:
    if db is None:
        return None
    return db[COLLECTION].find_one({"username": username, "id": letter_id}, {"_id": 0})


def approve(db: Any, username: str, letter_id: str, now: Optional[datetime] = None) -> bool:
    """The person approves a proposed letter: it is sealed, and its day counts from today. False when it is not theirs, not proposed, or they have no more room. Blocking."""
    now = now or datetime.now(timezone.utc)
    letter = get_one(db, username, letter_id)
    if not letter or letter.get("status") != PROPOSED:
        return False
    if len([r for r in pending(list_for(db, username)) if r.get("status") == SEALED]) >= MAX_PENDING:
        return False
    result = db[COLLECTION].update_one({"username": username, "id": letter_id, "status": PROPOSED},
                                       {"$set": {"status": SEALED, "sealed_at": now.isoformat(), "due": _due_from(now, int(letter.get("days") or MIN_DAYS))}})
    return bool(getattr(result, "matched_count", 0))


def decline(db: Any, username: str, letter_id: str) -> bool:
    if db is None:
        return False
    result = db[COLLECTION].update_one({"username": username, "id": letter_id, "status": PROPOSED}, {"$set": {"status": DECLINED}})
    return bool(getattr(result, "matched_count", 0))


def delete(db: Any, username: str, letter_id: str) -> bool:
    if db is None:
        return False
    result = db[COLLECTION].delete_one({"username": username, "id": letter_id})
    return bool(getattr(result, "deleted_count", 0))


def mark_delivered(db: Any, username: str, letter_id: str, now: Optional[datetime] = None) -> None:
    """Closes a letter for good once an opener has been written about it (it is offered once). Blocking; never raises."""
    try:
        db[COLLECTION].update_one({"username": username, "id": letter_id, "status": SEALED}, {"$set": {"status": DELIVERED, "delivered_at": (now or datetime.now(timezone.utc)).isoformat()}})
    except Exception:
        pass


def expire(db: Any, username: str, ids: Iterable[str]) -> int:
    """Marks stale sealed letters expired; returns how many. Blocking; never raises."""
    count = 0
    try:
        for letter_id in ids:
            result = db[COLLECTION].update_one({"username": username, "id": letter_id, "status": SEALED}, {"$set": {"status": EXPIRED}})
            count += int(bool(getattr(result, "matched_count", 0)))
    except Exception:
        pass
    return count


def set_outcome(db: Any, username: str, letter_id: str, outcome: str) -> bool:
    """The person's tap on a delivered prediction: held, missed or unsure. Set once (a second tap changes nothing); False for anything else. Blocking."""
    if outcome not in OUTCOMES or db is None:
        return False
    result = db[COLLECTION].update_one({"username": username, "id": letter_id, "status": DELIVERED, "kind": PREDICTION, "outcome": None}, {"$set": {"outcome": outcome}})
    return bool(getattr(result, "matched_count", 0))


def public(letter: Dict[str, Any]) -> Dict[str, Any]:
    """What the Memory page and the opener's buttons show of a letter. Pure."""
    return {k: letter.get(k) for k in ("id", "text", "kind", "status", "anchor", "days", "written_at", "due", "delivered_at", "outcome", "source")}
