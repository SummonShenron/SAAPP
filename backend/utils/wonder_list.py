"""The things Sonic is wondering about one person, kept as a list they can see: added to, crossed off when answered, and theirs to strike.

WHY (2026-12-13). The weekly getting-to-know-you look (backend/utils/life_picture.py) already drafted a question for each part of their life it did not know, then forgot it once asked, so the curiosity had
nothing that lasted. This keeps those questions. It costs no model call of its own.

- ADDED from the drafted questions, at most one open for each part of a life.
- CROSSED OFF when they answer the one Sonic asked, or when the weekly look finds their notes now answer it.
- DROPPED when they say not to ask it ("Don't ask me this"). A dropped question is never listed again, and is given to the weekly look so it is not reworded and brought back.
- It lives in the person's own life-picture record, so "Clear all" removes it. Pure: the database reads and writes are in life_picture.py. No question's text is ever logged."""
import re
import uuid
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional

OPEN, DONE, DROPPED = "open", "done", "dropped"
DECLINED = "declined"          # a part of a life they passed on (life_picture.DECLINED)
MAX_DONE_SHOWN = 10
MAX_CLOSED_KEPT = 40           # crossed off and dropped, newest kept: enough to stop repeats without growing forever

_ASKS_RE = re.compile(
    r"\bwhat\s+(?:are|were)\s+you\s+(?:(?:still|currently)\s+)?(?:wondering|curious)\b(?:\s+about)?(?:\s+(?:with\s+|about\s+)?me\b|\s*[?.!]*\s*$)"
    r"|\bwhat\s+do\s+you\s+wonder\s+about(?:\s+me\b|\s*[?.!]*\s*$)"
    r"|\b(?:your\s+wonder(?:ing)?\s+list|the\s+wonder\s+list|the\s+list\s+of\s+things\s+you(?:'re|\s+are)\s+wondering)\b",
    re.IGNORECASE,
)
# Words a question shares with anything.
_PLAIN = {
    "what", "when", "where", "which", "who", "how", "why", "did", "does", "do", "you", "your", "the", "a", "an", "of", "to", "in", "on", "for", "and", "or", "is", "are", "was", "were", "it", "that",
    "this", "there", "they", "them", "with", "about", "from", "like", "have", "has", "had", "be", "been", "get", "got", "would", "could", "ever", "something", "anything", "one", "me", "my", "i",
    "if", "at", "as", "so", "up", "out", "into", "any", "some", "kind", "thing", "things", "most", "more", "really", "first", "now", "can", "will", "us",
}


def wonders(doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [w for w in (doc or {}).get("wonders") or [] if isinstance(w, dict) and w.get("id") and w.get("text")]


def open_for(doc: Dict[str, Any], area: str) -> Optional[Dict[str, Any]]:
    return next((w for w in wonders(doc) if w.get("state") == OPEN and w.get("area") == area), None)


def _norm(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", str(text or "").lower()))


def _trim(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    closed = [w for w in items if w.get("state") != OPEN]
    keep = {w["id"] for w in sorted(closed, key=lambda w: str(w.get("done_at") or ""))[-MAX_CLOSED_KEPT:]}
    return [w for w in items if w.get("state") == OPEN or w["id"] in keep]


def sync(doc: Dict[str, Any], now: datetime) -> Optional[List[Dict[str, Any]]]:
    """The list with any newly drafted question added, or None when nothing was."""
    items = wonders(doc)
    seen = {_norm(w["text"]) for w in items}
    taken = {w.get("area") for w in items if w.get("state") == OPEN}
    added = False
    for area, entry in ((doc or {}).get("areas") or {}).items():
        question = str((entry or {}).get("question") or "").strip()
        if not question or (entry or {}).get("status") == DECLINED or area in taken or _norm(question) in seen:
            continue
        items.append({"id": f"w-{uuid.uuid4().hex[:10]}", "area": area, "text": question, "added_at": now.isoformat(), "state": OPEN})
        seen.add(_norm(question))
        taken.add(area)
        added = True
    return _trim(items) if added else None


def close(doc: Dict[str, Any], ids: Iterable[str], state: str, now: datetime) -> Optional[List[Dict[str, Any]]]:
    """The list with those open questions crossed off (DONE) or struck (DROPPED), or None when none of them was open."""
    wanted = set(ids or [])
    items = wonders(doc)
    changed = False
    for index, item in enumerate(items):
        if item["id"] in wanted and item.get("state") == OPEN:
            items[index] = {**item, "state": state, "done_at": now.isoformat()}
            changed = True
    return _trim(items) if changed else None


def _telling(text: str) -> set:
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in re.findall(r"[a-z]{2,}", str(text or "").lower().replace("'", "")) if w not in _PLAIN}


def asked_one(doc: Dict[str, Any], area: str, reply: str) -> Optional[str]:
    """The id of the open question for this part that Sonic's reply really asked, or None. It puts the question in its own words, so this looks for shared words in the reply's questions."""
    item = open_for(doc, area)
    if not item:
        return None
    asked = " ".join(re.findall(r"[^.!?\n]*\?", str(reply or "")))
    mine = _telling(item["text"])
    return item["id"] if mine and len(mine & _telling(asked)) >= min(2, len(mine)) else None


def answered_ids(raw: Any, doc: Dict[str, Any]) -> List[str]:
    """The ids the weekly look says their notes now answer: only ones that are really open."""
    listed = raw.get("answered") if isinstance(raw, dict) else None
    open_ids = {w["id"] for w in wonders(doc) if w.get("state") == OPEN}
    return [i for i in listed if isinstance(i, str) and i in open_ids] if isinstance(listed, list) else []


def prompt_lists(doc: Dict[str, Any]) -> Dict[str, str]:
    """For the weekly look: the open questions by id, and the ones not to write again."""
    items = wonders(doc)
    opened = "\n".join(f"- {w['id']}: {w['text']}" for w in items if w.get("state") == OPEN)
    closed = "\n".join(f"- {w['text']}" for w in items if w.get("state") != OPEN)
    return {"open": opened or "(none)", "closed": closed or "(none)"}


def view(doc: Dict[str, Any]) -> Dict[str, List[Dict[str, str]]]:
    """For the Memory page: open questions oldest first, and the last few crossed off, newest first. Struck ones are not shown."""
    items = wonders(doc)
    done = sorted((w for w in items if w.get("state") == DONE), key=lambda w: str(w.get("done_at") or ""), reverse=True)[:MAX_DONE_SHOWN]
    return {
        "open": [{"id": w["id"], "text": w["text"], "added_at": str(w.get("added_at") or "")} for w in items if w.get("state") == OPEN],
        "done": [{"id": w["id"], "text": w["text"], "done_at": str(w.get("done_at") or "")} for w in done],
    }


def asks_about(message: str) -> bool:
    """True when they ask what Sonic is wondering about them. Pure."""
    return bool(_ASKS_RE.search(str(message or "").replace("’", "'")))


def chat_block(doc: Dict[str, Any]) -> str:
    """What the reply is told when they ask, so it answers from the list and does not make one up."""
    opened = [w["text"] for w in wonders(doc) if w.get("state") == OPEN]
    if not opened:
        return "\nTHEY ASK WHAT YOU ARE WONDERING ABOUT THEM: your list is empty right now. Say so simply; do not invent a list.\n"
    lines = "\n".join(f"- {text}" for text in opened)
    return (
        "\nTHEY ASK WHAT YOU ARE WONDERING ABOUT THEM. This is your real list; they can also see it on their Memory page:\n"
        f"{lines}\n"
        "Answer from it in your own words: one or two that fit the moment, not the whole list, and nothing that is not on it.\n"
    )
