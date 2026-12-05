"""What a reply used, saved with it and shown in the side panel's Tokens card (2026-12-02): input, cached input and output tokens, model calls and an estimated cost. Counts only, never text.

Taken at the moment the reply is saved, so it holds the model calls that made the reply. Work after that (memory indexing, summaries, notes) is not in it, and neither are embeddings.
Signed-in people see tokens; the cost is for admins only, and is left out HERE on the server, not just hidden by the page: no message a browser is sent carries its counts."""
import logging
from typing import Any, Callable, Dict, Iterable, Optional

from backend.utils import message_store

logger = logging.getLogger("SASS Logger")

MARK = "tokens"
_KEYS = ("in", "cached", "out", "calls", "cost_micro")
_SHOWN = ("in", "cached", "out", "calls")
_MAX = 10 ** 12


def clean(raw: Any) -> Optional[Dict[str, int]]:
    """A saved count as it may be read back: whole, non-negative numbers with at least one model call; None for anything else. Pure."""
    if not isinstance(raw, dict):
        return None
    counts = {}
    for key in _KEYS:
        value = raw.get(key, 0)
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= _MAX:
            return None
        counts[key] = int(value)
    return counts if counts["calls"] else None


def of(turn: Any) -> Optional[Dict[str, int]]:
    """What the turn has used so far (backend/utils/llm_turns.py Turn), or None when it made no model call. Never raises."""
    try:
        return clean({"in": turn.input, "cached": turn.cached, "out": turn.output, "calls": turn.calls, "cost_micro": turn.cost_micro})
    except Exception:
        return None


def marks(turn: Any, guest: bool) -> Dict[str, Dict[str, int]]:
    """What to save on the reply: {MARK: counts}, or nothing for a guest or a turn with no model call."""
    counts = None if guest else of(turn)
    return {MARK: counts} if counts else {}


def _view(counts: Dict[str, int], admin: bool) -> Dict[str, Any]:
    shown: Dict[str, Any] = {key: counts[key] for key in _SHOWN}
    if admin and counts["cost_micro"]:          # nothing priced means no figure, not "free" (LLM_PRICES)
        shown["cost_usd"] = counts["cost_micro"] / 1_000_000
    return shown


def summarize(messages: Iterable[Any], admin: bool) -> Optional[Dict[str, Any]]:
    """{"last": ..., "conversation": ..., "replies": n} from saved messages; None when none carries a count. Pure."""
    kept = [counts for counts in (clean(m.get(MARK)) for m in messages or [] if isinstance(m, dict)) if counts]
    if not kept:
        return None
    total = {key: sum(counts[key] for counts in kept) for key in _KEYS}
    return {"last": _view(kept[-1], admin), "conversation": _view(total, admin), "replies": len(kept)}


def for_conversation(db: Any, username: str, session_id: str, admin: bool, load_local: Callable[[str, str], Optional[dict]]) -> Optional[Dict[str, Any]]:
    """One conversation's figures, from the whole saved thread (a page holds only its end). Only the counts are read from the database. Never raises."""
    try:
        if db is None:
            doc = load_local(username, session_id)
        else:
            doc = db["conversations"].find_one({"username": username, "session_id": session_id}, {"_id": 0, "split": 1, f"messages.{MARK}": 1})
            if doc and doc.get(message_store.SPLIT):
                doc = {"messages": message_store.with_field(db, username, session_id, MARK)}
        return summarize((doc or {}).get("messages") or [], admin)
    except Exception:
        logger.warning("[turn_tokens] could not add up a conversation's tokens.", exc_info=True)
        return None


def on_page(page: Dict[str, Any], db: Any, username: str, session_id: str, newest: bool, guest: bool, admin: bool, load_local: Callable[[str, str], Optional[dict]]) -> Dict[str, Any]:
    """A page of a conversation as the browser gets it: no message carries its counts (a cost must not reach someone who is not an admin that way), and the newest page of a signed-in
    person's carries the conversation's figures."""
    shown = {**page, "messages": [{k: v for k, v in m.items() if k != MARK} if isinstance(m, dict) else m for m in page.get("messages") or []]}
    if newest and not guest:
        figures = for_conversation(db, username, session_id, admin, load_local)
        if figures:
            shown["token_usage"] = figures
    return shown
