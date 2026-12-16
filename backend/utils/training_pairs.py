"""Keeps a reply that a check refused next to the reply written in its place, as material for training a model later.

A rewrite used to throw the first draft away (only its length was logged). A refused draft beside its rewrite is what preference training learns from, and one that was not kept cannot be got back.

OFF unless SAVE_TRAINING_PAIRS_FOR names one account, and then only that account's turns are kept: nobody else's conversations shape a model. A guest is never kept, and neither is a turn with a safety context.

What is kept: the whole prompt the draft answered (history and saved memories included, because a pair cannot be trained on without it), the refused draft, the rewrite, which check refused it, what the rewrite was told,
the model, which pool it belongs to (train or the held-out eval pool, by conversation: see pool_of), and any context the caller passes, kept as given (the app sends the message being answered and the names of the tools used: no tool results). A rewrite is not always better than the draft, so the pairs are to be read through before any of them is used.

They leave with what they came from (the prompt snapshots and thumbs of backend/utils/training_ratings.py with them): deleting or clearing a conversation removes its pairs, and "Clear All" on the Memory page removes all of them (memory_erase). That works with the switch off too.
Nothing a person wrote is put in a log line."""
import hashlib
import logging
import os
from datetime import datetime, timezone
from typing import Any, Optional

from backend.services.local_workspace import is_guest_username

logger = logging.getLogger("SASS Logger")

COLLECTION = "training_pairs"
SNAPSHOTS = "training_snapshots"      # the whole prompt behind each recent reply, kept a few days so a thumb can be matched to it (backend/utils/training_ratings.py)
RATINGS = "training_ratings"          # a thumb on a reply, with the prompt and the reply in full
ACCOUNT_ENV = "SAVE_TRAINING_PAIRS_FOR"
SCHEMA_VERSION = 3  # 2 adds schema_version and context; 3 adds pool. Pairs saved before 2 have no version field, and before 3 no pool (pool_of(session_id) gives it for any of them)

# The held-out evaluation pool, decided BEFORE anything is trained on so it can never leak. It is split by CONVERSATION (never by pair: two pairs from one conversation share a prompt, and a
# model that trained on one would look better than it is on the other), by a fixed rule on the conversation's id: one conversation in EVAL_ONE_IN is "eval", the rest "train". The rule is a
# hash, so it is the same for ever and for pairs saved before this existed. Never tune a prompt, a threshold or a training run against the eval pool; and do not change these two lines.
POOL_TRAIN, POOL_EVAL = "train", "eval"
EVAL_ONE_IN = 10


def pool_of(session_id: Any) -> str:
    """"eval" for one conversation in ten, "train" for the rest, from a hash of the conversation's id alone. Pure."""
    digest = hashlib.sha256(str(session_id or "").encode("utf-8")).digest()
    return POOL_EVAL if int.from_bytes(digest[:8], "big") % EVAL_ONE_IN == 0 else POOL_TRAIN


def enabled_for(username: Optional[str]) -> bool:
    """Whether this account's rewrites are kept: only the one the server names, and never a guest."""
    wanted = os.getenv(ACCOUNT_ENV, "").strip().casefold()
    return bool(wanted) and (username or "").strip().casefold() == wanted and not is_guest_username(username)


def record(db: Any, username: str, session_id: str, *, check: str, prompt: Any, asked: str, rejected: str, revised: str, model: str,
           cut: bool = False, sensitive: bool = False, context: Optional[dict] = None,
           now: Optional[datetime] = None) -> bool:
    """Saves one pair; True when it was saved. Refuses a rewrite that teaches nothing (cut short, empty, or the same as the draft) and a sensitive turn. Blocking. Never raises."""
    if db is None or sensitive or cut or not enabled_for(username):
        return False
    prompt, rejected, revised = str(prompt or ""), str(rejected or ""), str(revised or "")
    if not prompt or not rejected.strip() or not revised.strip() or revised.strip() == rejected.strip():
        return False
    told = str(asked or "")
    if told.startswith(prompt):      # the rewrite's prompt is usually the first one with a note added: keep the note, not the whole thing twice
        told = told[len(prompt):].strip()
    try:
        db[COLLECTION].insert_one({"username": username, "session_id": session_id, "check": str(check or ""), "prompt": prompt, "asked": told,
                                   "rejected": rejected, "revised": revised, "model": str(model or ""), "schema_version": SCHEMA_VERSION,
                                   "pool": pool_of(session_id), "context": context if isinstance(context, dict) else {}, "created_at": now or datetime.now(timezone.utc)})
    except Exception as error:
        logger.warning("[training_pairs] could not save a pair (%s).", type(error).__name__)
        return False
    return True


def clear(db: Any, username: str, session_id: str) -> bool:
    """Removes one conversation's pairs. True unless the database could not be reached. Blocking. Never raises."""
    try:
        if db is None or not username or not session_id:
            return False
        for name in (COLLECTION, SNAPSHOTS, RATINGS):
            db[name].delete_many({"username": username, "session_id": session_id})
        return True
    except Exception as error:
        logger.warning("[training_pairs] could not clear a conversation's pairs (%s).", type(error).__name__)
        return False


def clear_all(db: Any, username: str) -> bool:
    """Removes all of one person's pairs. True unless the database could not be reached. Blocking. Never raises."""
    try:
        if db is None or not username:
            return False
        for name in (COLLECTION, SNAPSHOTS, RATINGS):
            db[name].delete_many({"username": username})
        return True
    except Exception as error:
        logger.warning("[training_pairs] could not clear a person's pairs (%s).", type(error).__name__)
        return False
