"""Corrections mined from saved conversations, as material for a review list (docs/SAAPP_training_data_phase_2_design.md, 3C).

WHAT. A person says "no, I meant X" after a reply, and Sonic's NEXT reply is the better one. That is a pair: the reply before the correction (rejected) and the reply after it (revised), under the history up to the first reply.
This module only FINDS them, in code, from the messages of one saved conversation. Nothing it finds goes into the training pool by itself: backend/evals/mine_corrections.py puts them in a review list that the person reads, and only
the ones they approve are saved (as check "mined_correction", through backend/utils/training_pairs.py, which also refuses another account).

THE LIMITS, in the pair itself so a reviewer sees them:
- The prompt each old reply was written from (the rules, the memories, the history window) was NOT stored. A mined pair carries the saved conversation up to the first reply as plain text, `prompt_kind` "history_only": it is not the
  prompt the model really saw, so anything trained on it learns from a different prompt than the one it will meet.
- The revised reply was written AFTER the correction, so it may lean on what the correction said. The reviewer approves a pair only when the revised reply would have been a fine answer to the first message alone.
- Rules find candidates, not truths: "no" can mean "no thanks". The review list is the check.

WHAT IS LEFT OUT, counted by reason and never shown: a message that carried files or pictures, a pair whose replies are short or alike, a correction that is a long new request, a correction that was followed by another one, or that answered one (the chain
was not settled by one reply), and anything near a low moment (a message read as low, distressed or frustrated, or a risk word): those conversations are not training material.
Pure and never raises. Nothing here writes a log line."""
import hashlib
import re
from collections import Counter
from typing import Any, Dict, Iterable, List, Optional, Tuple

from backend.utils import reply_stamp
from backend.utils.ab_picks import similarity
from backend.utils.emotion_utils import MOOD_KEY, NEGATIVE_VALENCES
from backend.utils.training_pairs import pool_of

MIN_REPLY_CHARS = 40
MAX_REPLY_CHARS = 6000
MAX_CORRECTION_CHARS = 400
HISTORY_MESSAGES = 12          # how many messages before the first reply a pair carries (the asked message included)
ALIKE_FLOOR = 0.9              # revised this close to rejected teaches nothing
KIND = "history_only"

# What a correction sounds like, at the START of the person's message. "no" alone is not enough ("no thanks", "no worries", "no, I'm good" are not corrections).
_NOT_A_CORRECTION = re.compile(
    r"^\W*(?:no|nope|nah)\b[,.!]?\s*(?:thanks?|thank you|worries|worry|problem|rush|need|big deal|i'?m (?:good|fine|ok|okay|all set|done)|that'?s (?:great|fine|good|perfect|ok|okay|all)|it'?s (?:fine|ok|okay|good|great)|i (?:don'?t|do not) (?:need|want))",
    re.IGNORECASE,
)
_CORRECTION = re.compile(
    r"^\W*(?:"
    r"(?:no|nope|nah)\b[,.!]?\s+(?:i\b|that'?s\b|that is\b|that isn'?t\b|it'?s\b|it is\b|it isn'?t\b|you\b|not\b|wait\b|what i\b|my\b)"
    r"|(?:no|nope|nah)\b[,.!]?\s*$"
    r"|(?:not|nope)[,.!]?\s+(?:quite|really|that)\b"
    r"|that'?s not (?:what|right|it|true|correct|quite)\b|that is not (?:what|right|it|true|correct)\b|that'?s (?:wrong|incorrect)\b|(?:wrong|incorrect)\b"
    r"|i (?:meant|said|asked|was asking|didn'?t (?:ask|mean|say))\b"
    r"|(?:you )?(?:misunderstood|misread|got (?:it|that) wrong)\b"
    r"|try again\b)",
    re.IGNORECASE,
)
_NOT_WHAT_I = re.compile(r"\bnot what i (?:meant|asked|said|wanted|was (?:asking|looking))", re.IGNORECASE)
_RISK = re.compile(
    r"\b(?:kill|die|dying|dead|suicid\w*|end it|fade away|disappear|hurt(?:ing)? myself|cut(?:ting)? myself|pills|overdose|not be here|hopeless|self[- ]harm|relapse|panic attack|abuse\w*)\b",
    re.IGNORECASE,
)
_FILE_KEYS = ("attachments", "attachment_names", "kb_images")


def is_correction(text: Any) -> bool:
    """Whether a message from the person reads as telling Sonic its last reply was wrong or missed what they meant. Looks at how the message STARTS. Pure."""
    try:
        head = " ".join(str(text or "").split())[:120]
        if not head or _NOT_A_CORRECTION.match(head):
            return False
        return bool(_CORRECTION.match(head) or _NOT_WHAT_I.search(head))
    except Exception:
        return False


def _text(message: Any) -> str:
    content = message.get("content") if isinstance(message, dict) else None
    return content.strip() if isinstance(content, str) else ""


def _kind(message: Any) -> str:
    return str(message.get("type") or "") if isinstance(message, dict) else ""


def _low(message: Any) -> bool:
    return isinstance(message, dict) and (message.get(MOOD_KEY) in NEGATIVE_VALENCES or bool(_RISK.search(_text(message))))


def _has_files(message: Any) -> bool:
    return isinstance(message, dict) and any(message.get(key) for key in _FILE_KEYS)


def mine_id(session_id: Any, seq: int) -> str:
    """A short stable id for one candidate (the conversation and the position of the correction), so a second run does not make a second entry. Pure."""
    return hashlib.sha256(f"{session_id}:{seq}".encode("utf-8")).hexdigest()[:16]


def render_history(history: Iterable[Dict[str, str]]) -> str:
    """The saved conversation up to the first reply as plain text: the `prompt` of a mined pair (see KIND). Pure."""
    return "\n\n".join(f"{'User' if turn.get('role') == 'user' else 'Sonic'}: {turn.get('text', '')}" for turn in history)


def mine(session_id: Any, messages: Iterable[Any]) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """(candidates, why others were left out as {reason: count}) for ONE conversation's saved messages ({type, content, ...}, in order). Never raises."""
    drops: Counter = Counter()
    found: List[Dict[str, Any]] = []
    try:
        thread = [m for m in messages if isinstance(m, dict) and _kind(m) in ("human", "ai")]
        if any(m.get(MOOD_KEY) == "distressed" for m in thread if _kind(m) == "human"):
            corrected = any(_kind(m) == "human" and is_correction(_text(m)) for m in thread)
            return [], ({"low_conversation": 1} if corrected else {})
        for i in range(2, len(thread) - 1):
            asked_msg, rejected_msg, correction_msg, revised_msg = thread[i - 2], thread[i - 1], thread[i], thread[i + 1]
            if (_kind(correction_msg), _kind(rejected_msg), _kind(asked_msg), _kind(revised_msg)) != ("human", "ai", "human", "ai") or not is_correction(_text(correction_msg)):
                continue
            asked, rejected, correction, revised = (_text(m) for m in (asked_msg, rejected_msg, correction_msg, revised_msg))
            first = max(0, i - 2 - HISTORY_MESSAGES + 1)
            window = thread[first:i + 2]
            reason: Optional[str] = None
            if any(_has_files(m) for m in window):
                reason = "files"
            elif any(_low(m) for m in window):
                reason = "low_moment"
            elif min(len(rejected), len(revised)) < MIN_REPLY_CHARS or not asked:
                reason = "short"
            elif max(len(rejected), len(revised)) > MAX_REPLY_CHARS:
                reason = "long_reply"
            elif len(correction) > MAX_CORRECTION_CHARS:
                reason = "long_correction"
            elif similarity(rejected, revised) >= ALIKE_FLOOR:
                reason = "alike"
            elif is_correction(asked) or (i + 2 < len(thread) and _kind(thread[i + 2]) == "human" and is_correction(_text(thread[i + 2]))):
                reason = "corrected_again"        # either side of a chain: the first reply was itself an answer to a correction, or the revised one did not settle it
            if reason:
                drops[reason] += 1
                continue
            found.append({
                "id": mine_id(session_id, i), "session_id": str(session_id or ""), "seq": i, "pool": pool_of(session_id),
                "history": [{"role": "user" if _kind(m) == "human" else "sonic", "text": _text(m)} for m in thread[first:i - 1]],
                "asked": asked, "rejected": rejected, "correction": correction, "revised": revised, "after": "continued" if i + 2 < len(thread) else "ended",
                "voice": reply_stamp.clean(rejected_msg.get(reply_stamp.KEY)),
            })
    except Exception:
        return found, dict(drops)
    return found, dict(drops)
