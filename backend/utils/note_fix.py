"""When someone says Sonic has something wrong about them, the saved items that may be where it came from, so they can delete the bad one from the chat.

WHY (2026-12-13). A wrong saved note ("is writing a story", about a film they were watching) is recalled again and again. Deleting it meant knowing it existed and finding it among thousands on the Memory page.

- ONLY ON A DISPUTE. The message must correct or question what was said, near its start (corrections.py, plus the "where did you get that?" family). Found by pattern: no model call.
- ONLY WHAT PLAUSIBLY LED THERE. A saved note or fact is offered only when it shares real words with the reply being disputed. Nothing matching means no card.
- THE PERSON DELETES, NEVER SONIC. The card calls the same owner-checked delete endpoints as the Memory page. Nothing is kept with the chat, so a deleted note does not live on in the history.
- Nothing here is logged but the fact of a failure."""
import logging
import re
from typing import Any, Callable, Dict, Iterable, List, Optional

from backend.services.memory_search import retrieve_user_memory
from backend.utils import corrections
from backend.utils.memory_sources import _clip, _when, _words

logger = logging.getLogger("SASS Logger")

MATCH_WITHIN = 60          # the dispute has to open the message, not sit deep inside a long one
QUERY_REPLY_CHARS = 1500
NOTE_POOL = 12
MIN_SHARED = 2             # words a saved item must share with the disputed reply
MAX_NOTES = 3
MAX_FACTS = 2
MAX_ITEMS = 4

# Beyond corrections.CORRECTION_RE: asking where something came from, or saying it never happened.
_DISPUTE_RE = re.compile(
    r"\b(?:where (?:did|do) you (?:get|hear) th(?:at|is)|where'?d you get th(?:at|is)|where are you getting th(?:at|is)|what (?:made|makes) you think|who told you"
    r"|(?:did )?you (?:just )?(?:made|make) that up|that never happened|i never (?:told you|did that|wrote|mentioned)|i didn'?t (?:tell you|mention)"
    r"|that'?s not (?:me|how (?:it|that) (?:went|happened))|that isn'?t (?:true|right)|that is (?:not (?:true|right)|wrong)|you(?:'ve| have)? got that wrong|you have that wrong"
    r"|you got (?:that|it) (?:backwards|mixed up)|i'?m not actually|i don'?t actually)\b",
    re.IGNORECASE,
)

# Words that say nothing about which note a claim came from.
_FILLER = {
    "really", "still", "thing", "things", "something", "anything", "sound", "sounds", "good", "more", "kind", "back", "feel", "feeling", "want", "think", "thought", "make", "made", "one",
    "way", "day", "today", "tonight", "week", "now", "too", "very", "also", "here", "there", "though", "because", "right", "wrong", "true", "said", "say", "says", "user", "mentioned",
    "talked", "told", "been", "being", "off", "new", "little", "lot", "bit", "even", "well", "okay", "yeah", "sure", "maybe", "let", "see", "look", "keep", "take", "going", "gone",
    "around", "other", "another", "first", "next", "where", "while", "their", "him", "she", "her", "only", "same", "such", "each", "own", "yes", "guess", "mean", "meant", "sorry",
}

PROMPT_BLOCK = (
    "\nTHEY ARE DISPUTING SOMETHING YOU SAID ABOUT THEM. Under your reply the page shows the saved items that may be where it came from, each with a Delete button they can press. "
    "Say plainly that you had it wrong and drop the old version; you may point to those items in a few words. You cannot delete anything yourself: never say you have removed, "
    "updated or fixed a saved memory.\n"
)


def _plain(text: str) -> str:
    return " ".join(str(text or "").replace("’", "'").split())


def disputes(text: str) -> bool:
    """True when the message corrects, or asks for the source of, something just said. Pure."""
    plain = _plain(text)
    if corrections.is_correction(plain):
        return True
    match = _DISPUTE_RE.search(plain[: MATCH_WITHIN + 60])
    return bool(match) and match.start() <= MATCH_WITHIN


def previous_reply(messages: Iterable[Any]) -> str:
    """Sonic's last reply in the conversation so far, or "" when there is none. Pure."""
    for message in reversed(list(messages or [])):
        if getattr(message, "type", "") == "ai" and isinstance(getattr(message, "content", None), str):
            return message.content
    return ""


def _telling_words(text: str, username: str) -> set:
    return _words(_plain(text)) - _FILLER - _words(username)


def _fact_value(fact: Any, key: str, default: Any = None) -> Any:
    return fact.get(key, default) if isinstance(fact, dict) else getattr(fact, key, default)


def pick(reply: str, message: str, note_docs: Iterable[Any], facts: Iterable[Any], username: str = "") -> List[Dict[str, Any]]:
    """The saved items to show, the likeliest first: [{kind: "note"|"fact", id, text, when}]. Pure apart from the clock in "when"."""
    from datetime import datetime, timezone

    said = _telling_words(reply, username)
    disputed = _telling_words(message, username)
    if not said:
        return []
    now = datetime.now(timezone.utc)
    scored: List[tuple] = []
    for doc in note_docs or []:
        note_id = str(getattr(doc, "id", "") or "")
        text = str(getattr(doc, "page_content", "") or "")
        words = _telling_words(text, username)
        shared = len(words & said)
        if note_id and shared >= MIN_SHARED:
            scored.append((shared + len(words & disputed), "note", {"kind": "note", "id": note_id, "text": _clip(text), "when": _when(doc, now)}))
    for fact in facts or []:
        if not _fact_value(fact, "active", True):
            continue
        fact_id = str(_fact_value(fact, "id") or "")
        text = str(_fact_value(fact, "fact") or "")
        words = _telling_words(text, username)
        shared = len(words & said)
        if fact_id and shared >= MIN_SHARED:
            scored.append((shared + len(words & disputed), "fact", {"kind": "fact", "id": fact_id, "text": _clip(text), "when": None}))
    scored.sort(key=lambda row: -row[0])          # stable: equal scores keep the search's own order
    room = {"note": MAX_NOTES, "fact": MAX_FACTS}
    picked: List[Dict[str, Any]] = []
    for _score, kind, entry in scored:
        if room[kind] and len(picked) < MAX_ITEMS:
            room[kind] -= 1
            picked.append(entry)
    return picked


def find(vector_store: Any, username: str, messages: Iterable[Any], message: str, load_facts: Callable[[str], Iterable[Any]]) -> List[Dict[str, Any]]:
    """What to offer for this disputed message. Blocking (one search of their notes, their saved facts). Never raises: a failure offers nothing."""
    reply = previous_reply(messages)
    if not reply:
        return []
    try:
        query = f"{_plain(message)}\n{_plain(reply)[:QUERY_REPLY_CHARS]}"
        docs = retrieve_user_memory(vector_store, username, query, top_k=NOTE_POOL)
        return pick(reply, message, docs, load_facts(username), username)
    except Exception:
        logger.exception("[note_fix] Could not look for the source of a disputed reply.")
        return []


def event_payload(items: Optional[List[Dict[str, Any]]]) -> Dict[str, Any]:
    """The stream event the page draws the card from."""
    return {"event": "note_fix", "items": list(items or [])}
