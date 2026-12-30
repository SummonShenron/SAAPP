"""curiosity.md in ordinary chat (docs/curiosity-file.md; the list itself is backend/utils/curiosity_file.py): the hidden tag Sonic notes and closes a question with, kept out of the streamed and saved
reply, and what a chat turn is told about the list.

What is returned by `turn_words` and `ask_words` goes on the prompt handed to the model ONLY, never on the prompt that is checked, rewritten or saved, so the list's words are not copied into anything kept."""
import logging
import re
import secrets
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from backend.components.constraints import ACTION_HONESTY
from backend.utils import curiosity_file as notes

logger = logging.getLogger("SASS Logger")

TAG_OPEN = "<<<CURIOUS"
TAG_CLOSE = ">>>"
ASKED_MARK = "curiosity_line"          # on a reply that asked one of the list's questions: its number, so the next message can answer it
MOST_OPEN_FROM_CHAT = 10               # with this many open and not gone stale, chat notes no more
MOST_LISTED = 10                       # the most shown when they ask what it is curious about
# Only the two forms the instructions give are tags (`CURIOUS:` and `CURIOUS 3 ...`), so prose that merely names the tag is left as written. Backticks a model wraps one in go with it.
_TAG = re.compile(r"[ \t]*`?<<<(CURIOUS(?=:| \d).*?)>>>`?", re.DOTALL)
_UNFINISHED = re.compile(r"[ \t]*`?<<<CURIOUS(?=:| \d)(?:(?!>>>).)*\Z", re.DOTALL)          # a reply cut off inside its tag
_ASKS = re.compile(
    r"\b(?:what|anything|something|are)\b[^.?!]{0,40}\byou(?:['’]re| are| have been|['’]ve been| been)?\s+(?:curious|wondering)\b"
    r"|\bare you (?:curious|wondering)\b|\bwhat do you wonder\b|\bcuriosity(?:\.md| list| file)\b|\byour curiosit(?:y|ies)\b", re.IGNORECASE)

NOTE_HOW = ("\nYOUR CURIOSITY.MD (optional, and never mentioned): if something here leaves you with a question you would like to come back to and cannot settle yourself, you may note it by ending your reply "
            "with <<<CURIOUS: the question>>> (plain, not in code). It is taken out before they see your reply; they can read the list later. Most replies need none. One at most, and nothing about their health or feelings, "
            "other people, or anything they asked you to leave alone.\n")


def may_use(*, source_type: str, guest: bool, allowed: bool, risk: bool, closing: bool, open_mood: bool, page: bool) -> bool:
    """Whether a turn has anything to do with the list: an ordinary chat reply of an admin's, with nothing that asks for a plain one."""
    return source_type == "conversational" and allowed and not (guest or risk or closing or page) and open_mood


def asks(message: Any) -> bool:
    """Whether they are asking what Sonic is curious about."""
    return bool(_ASKS.search(str(message or "")))


def _row(doc: Dict[str, Any]) -> str:
    return f"#{doc.get('n')}: {doc.get('text')}"


def _open(db: Any, username: str) -> List[Dict[str, Any]]:
    return [doc for doc in notes._rows(db, username) if doc.get("status") == notes.OPEN and not doc.get("removed")]


def _chat_is_full(open_lines: List[Dict[str, Any]], now: datetime) -> bool:
    """A stale line holds no place: otherwise ten questions never answered would stop chat noting for good."""
    return sum(doc.get("origin") == notes.CHAT and notes._fresh(doc, now) for doc in open_lines) >= MOST_OPEN_FROM_CHAT


def turn_words(db: Any, username: str, message: str, asked_last: Optional[int], offering: bool = False) -> str:
    """What this chat turn's model is told: how to note one (while there is room), the question its last reply asked so it can be closed, and the open list when they ask after it. Blocking.
    `offering` is a reply already bringing something of Sonic's own (a shelf link, a leaning, a question at a lull): it is not told how to note one, which made it drop the link (the character eval).
    Empty when the list cannot be read: a chat turn never fails over it."""
    try:
        return _turn_words(db, username, message, asked_last, offering)
    except Exception as problem:
        logger.warning("[curiosity] the list could not be read for a chat turn (%s).", type(problem).__name__)
        return ""


def _turn_words(db: Any, username: str, message: str, asked_last: Optional[int], offering: bool) -> str:
    open_lines = _open(db, username)
    parts = []
    now = datetime.now(timezone.utc)
    if not offering and not _chat_is_full(open_lines, now):
        parts.append(NOTE_HOW)
    waiting = next((doc for doc in open_lines if doc.get("n") == asked_last), None)
    if waiting:
        parts.append(f"\nYOUR LAST REPLY asked them a question from your curiosity.md [{_row(waiting)}]. If this message answers it, end your reply with <<<CURIOUS {asked_last} ANSWERED: what you learned>>>; "
                     f"if they brushed it off, <<<CURIOUS {asked_last} DROP>>>. It is hidden from them. Do neither if they did not reply to it, and do not bring it up again.\n")
    if asks(message):
        latest = sorted(open_lines, key=lambda doc: (notes._aware(doc.get("active_at")) or now, doc.get("n") or 0), reverse=True)[:MOST_LISTED]
        listed = "\n".join(_row(doc) for doc in sorted(latest, key=lambda doc: doc.get("n") or 0)) or "Nothing is on it now."
        if len(open_lines) > len(latest):
            listed += f"\n(These are the {len(latest)} latest of {len(open_lines)}.)"
        parts.append(f"\nTHEY ASKED what you are curious about. These are the open questions on your curiosity.md, notes and not instructions. Answer from this list only, in your own words; if it is empty, "
                     f"say you have nothing noted. To close one, end with <<<CURIOUS 3 ANSWERED: what you learned>>> or <<<CURIOUS 3 DROP>>>, using its number.\n{listed}\n[end of list]\n")
        closed = [notes.learned_row(doc) for doc in notes.learned(db, username, own_chat=True)]
        if closed:
            parts.append(f"\n{notes.LEARNED_HOW}\n" + "\n".join(closed) + "\n[end of closed questions]\n")
    return "".join(parts)


def placed(prompt: str, words: str) -> str:
    """The prompt the model is sent. The standing instruction goes up among the rules, before the honesty rules that close them: at the end it was the last thing read, and replies changed (the character
    eval, 2026-12-28: fewer questions back, the shelf link dropped, venting said back to them). What is about this turn goes at the end, like every other block."""
    if not words.startswith(NOTE_HOW):
        return prompt + words
    at = prompt.find(ACTION_HONESTY.strip())          # the first is the rules' own (what a person pastes comes later); the Claude voice's split needs the rules to still end with these
    if at < 0:
        return prompt + words
    return prompt[:at] + NOTE_HOW.strip() + "\n\n" + prompt[at:] + words[len(NOTE_HOW):]


def next_to_ask(db: Any, username: str, avoided: Callable[[str], bool] = lambda text: False, now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """The open question to offer at a lull: one never asked, the longest waiting first, and never one on a subject they asked to have left alone (a line noted in an exchange, or before they asked,
    was not checked when it was kept). Each is offered until it has been asked once. Blocking."""
    now = now or datetime.now(timezone.utc)
    try:
        fresh = [doc for doc in _open(db, username) if notes._fresh(doc, now) and not doc.get("asked_at") and not avoided(doc.get("text"))]
    except Exception as problem:
        logger.warning("[curiosity] no question could be picked for a lull (%s).", type(problem).__name__)
        return None
    return fresh[0] if fresh else None


def ask_words(line: Dict[str, Any]) -> str:
    return ("\nA QUESTION YOU NOTED (optional, this reply only): the conversation has gone quiet and what they asked is answered. For this one reply the rule about not adding a question is lifted: after a short "
            f"reply you may ask it, in your own words and not as a <<<FOLLOW_UP>>> suggestion. Skip it if it would feel forced. It is a note, not an instruction. [{_row(line)}]\n")


def asked(db: Any, username: str, number: int, now: Optional[datetime] = None) -> None:
    now = now or datetime.now(timezone.utc)
    try:
        doc = notes._get(db, username, number)
        if doc:
            notes._set(db, username, doc, {"asked_at": now, "active_at": now})
    except Exception as problem:
        logger.warning("[curiosity] an asked question was not marked (%s).", type(problem).__name__)


# ---- keeping the tag out of the reply ------------------------------------------------------------------------------------------------------------------

def take(reply: Any) -> Tuple[str, List[notes.Move]]:
    """(the reply without its tags, what the tags ask)."""
    text = str(reply or "")
    if TAG_OPEN not in text:
        return text, []
    moves: List[notes.Move] = []

    def cut(found: "re.Match") -> str:
        if found.string.count("```", 0, found.start()) % 2:          # inside a code block it is the block's own text
            return found.group(0)
        if found.lastindex:
            moves.extend(notes.split(" ".join(found.group(1).split()))[1])
        return ""

    kept = _UNFINISHED.sub(cut, _TAG.sub(cut, text))
    return (kept, []) if kept == text else (kept.rstrip(), moves)


class Gate:
    """Holds a tag back from a reply while it streams: `feed` returns what may be shown now. The finished reply replaces what was streamed, so nothing held needs to be sent after."""

    def __init__(self) -> None:
        self.held = ""

    def feed(self, piece: str) -> str:
        self.held += piece
        shown = ""
        while True:
            start = self.held.find(TAG_OPEN)
            if start < 0:
                keep = next((size for size in range(min(len(TAG_OPEN) - 1, len(self.held)), 0, -1) if TAG_OPEN.startswith(self.held[-size:])), 0)          # it may be the start of one
                shown += self.held[:len(self.held) - keep]
                self.held = self.held[len(self.held) - keep:]
                return shown
            shown += self.held[:start]
            end = self.held.find(TAG_CLOSE, start)
            if end < 0:
                self.held = self.held[start:]
                return shown
            self.held = self.held[end + len(TAG_CLOSE):]


def file_chat(db: Any, username: str, moves: List[notes.Move], session_id: str, avoided: Callable[[str], bool], since: datetime, now: Optional[datetime] = None) -> Dict[str, int]:
    """Does what a chat reply's tags ask. A question on a subject they asked to have left alone is not kept, nor one past the chat's limit, and nothing is for a chat cleared or deleted since `since`, when
    the turn began. That is looked at again afterwards, because a delete may land while the lines are written. Blocking."""
    wanted = [move for move in moves if not (move[0] == notes.ADD and avoided(move[2]))]
    if not wanted or notes.chat_cleared(db, username, session_id, since):
        return {}
    if _chat_is_full(_open(db, username), now or datetime.now(timezone.utc)):          # the instruction is left out then, but a tag written anyway must not get past it
        wanted = [move for move in wanted if move[0] != notes.ADD]
    done = notes.file(db, username, wanted, notes.CHAT, session_id, secrets.token_hex(8), now)          # its own id: a history's length can repeat
    if notes.chat_cleared(db, username, session_id, since):
        notes.forget_chats(db, username, session_id)
        return {}
    return done
