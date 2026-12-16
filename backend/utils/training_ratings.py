"""Thumbs kept as training data: a thumbs-up or thumbs-down on a reply, saved with the whole prompt that reply answered (docs/SAAPP_training_data_phase_2_design.md, 3B).

WHY. A rating used to be saved as the prompt's last message and the first 400 characters of the reply (backend/utils/app_utils.py save_correction), which cannot be trained on: no history, no memories, no voice rules, and a thumb is a
one-sided signal. A thumbs-up is a supervised example (this prompt, this reply was good); a thumbs-down is the rejected side of a pair, to be put against a better reply later. Neither can be rebuilt afterwards, because the prompt a reply was
written from is not stored for past turns.

HOW. When a reply is finished, ONE account's prompt and reply are kept as a SNAPSHOT for SNAPSHOT_DAYS days (a database TTL removes it; most thumbs come within minutes). When that account rates a reply, the snapshot it matches
(the same conversation, the same first words) becomes a RATING: the prompt and the reply in full, the thumb, the voice stamp, the person's reason and tag, the model and the pool (train or the held-out eval pool, by conversation:
backend/utils/training_pairs.py pool_of). Rating the same reply again replaces the earlier thumb. A thumb with no snapshot (an older reply, or one past the retention) is counted and not kept.

WHO. Only the account named in SAVE_TRAINING_PAIRS_FOR, never a guest, never a turn with a safety context, off otherwise: the same gate as the pairs. Everything leaves with its conversation or with "Clear All" (training_pairs.clear and
clear_all, memory_erase). The reason is what the person typed on the dislike form, kept as they wrote it, up to MAX_REASON characters.
Nothing a person wrote is put in a log line: this module logs only an error's type."""
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from backend.utils import reply_stamp, training_pairs
from backend.utils.reply_stamp import _head as head

logger = logging.getLogger("SASS Logger")

SNAPSHOT_DAYS = 3
MAX_REASON = 500
SCHEMA_VERSION = 1
UP, DOWN = "up", "down"
_UP_WORDS, _DOWN_WORDS = ("up", "like", "positive"), ("down", "dislike", "negative")
_ttl_ready = False


def rating_of(raw: Any) -> Optional[str]:
    """"up" or "down" for what the page sends ("like", "dislike", "positive", "negative"...), else None. Pure."""
    word = str(raw or "").strip().lower()
    return UP if word in _UP_WORDS else DOWN if word in _DOWN_WORDS else None


def _ensure_ttl(db: Any) -> None:
    """Has the database remove snapshots after SNAPSHOT_DAYS, once per process. Never raises."""
    global _ttl_ready
    if _ttl_ready:
        return
    try:
        db[training_pairs.SNAPSHOTS].create_index("created_at", expireAfterSeconds=SNAPSHOT_DAYS * 24 * 3600)
        _ttl_ready = True
    except Exception as error:
        logger.warning("[training_ratings] could not set the snapshot retention (%s).", type(error).__name__)


def snapshot(db: Any, username: str, session_id: str, *, prompt: Any, reply: Any, model: str, voice: Any = None, sensitive: bool = False, context: Optional[dict] = None,
             now: Optional[datetime] = None) -> bool:
    """Keeps the prompt and the finished reply for SNAPSHOT_DAYS days; True when kept. Refused for another account, a guest, a sensitive turn, or an empty prompt or reply. Blocking. Never raises."""
    if db is None or sensitive or not training_pairs.enabled_for(username):
        return False
    prompt, reply = str(prompt or ""), str(reply or "")
    if not prompt.strip() or not reply.strip() or not head(reply):
        return False
    try:
        _ensure_ttl(db)
        db[training_pairs.SNAPSHOTS].insert_one({"username": username, "session_id": str(session_id or ""), "head": head(reply), "prompt": prompt, "reply": reply, "model": str(model or ""),
                                                 "voice": reply_stamp.clean(voice), "context": context if isinstance(context, dict) else {}, "created_at": now or datetime.now(timezone.utc)})
    except Exception as error:
        logger.warning("[training_ratings] could not keep a prompt snapshot (%s).", type(error).__name__)
        return False
    return True


def rate(db: Any, username: str, session_id: Optional[str], reply: Any, rating: Any, *, reason: Any = "", tag: Any = "", now: Optional[datetime] = None) -> str:
    """Keeps a thumb with the snapshot it matches. Returns "up" or "down" when it was kept, "unmatched" when no snapshot matches (nothing is kept), or "" when nothing applies (another account, an unreadable rating, no
    database). The match is the same conversation (when the page says which) and the same first words of the reply, the newest snapshot. Blocking. Never raises."""
    kind = rating_of(rating)
    if db is None or kind is None or not training_pairs.enabled_for(username) or not head(reply):
        return ""
    try:
        wanted: Dict[str, Any] = {"username": username, "head": head(reply)}
        if session_id:
            wanted["session_id"] = str(session_id)
        found = list(db[training_pairs.SNAPSHOTS].find(wanted))
        if not found:
            return "unmatched"
        snap = max(found, key=lambda doc: doc.get("created_at") or datetime.min.replace(tzinfo=timezone.utc))
        when = now or datetime.now(timezone.utc)
        kept = {"username": username, "session_id": snap.get("session_id", ""), "rating": kind, "prompt": snap["prompt"], "reply": snap["reply"], "model": snap.get("model", ""), "voice": snap.get("voice"),
                "context": snap.get("context") or {}, "pool": training_pairs.pool_of(snap.get("session_id", "")), "reason": " ".join(str(reason or "").split())[:MAX_REASON],
                "tag": " ".join(str(tag or "").split())[:60], "schema_version": SCHEMA_VERSION, "updated_at": when}
        db[training_pairs.RATINGS].update_one({"_id": f"{username}:{snap['_id']}"}, {"$set": kept}, upsert=True)
    except Exception as error:
        logger.warning("[training_ratings] could not keep a thumb (%s).", type(error).__name__)
        return ""
    return kind
