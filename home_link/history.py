"""A frozen copy of a Claude Code conversation, for the home worker's check-in and channel turns (`sonnet_worker.py --with-history`). Standard library only.

The copy is the live part of one saved conversation: everything from its last summary, and the few earlier messages that summary kept. Past reasoning is left out (the API refuses it once the instructions
or tools differ), past tool calls are written out as words (those on the saved notes about the person are left out), pictures are dropped, and of the records saved beside the messages only those in CARRIED
stay, so saved instructions, memory and attached files do not. Anything shaped like a key, a password or an email address is blanked, and so is every line holding a word on the person's own list (LEAVE_OUT).

It is kept OUTSIDE the project (this repository is public), under the user's home folder, and is never sent to Sonic. What leaves is only what home Sonnet writes in reply, and `looks_private` is asked of
that first. Blanking by shape catches the usual forms, not every secret, and nothing here can tell a personal remark from any other sentence: the list is for what the person can name.
"""
import contextlib
import hashlib
import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

SNAPSHOT_DIR = Path.home() / ".saapp-home-link" / "history"
SNAPSHOT, ABOUT = "snapshot.jsonl", "snapshot.json"
SESSIONS_ROOT = Path.home() / ".claude" / "projects"
LEAVE_OUT = Path.home() / ".saapp-home-link" / "leave-out.txt"      # words or phrases the person does not want carried, one to a line
SHORTEST_WORD = 3                                                    # a shorter entry would blank nearly every line
BLANK = "[left out]"
# The only records saved beside the messages that are carried: what was typed while the assistant was working, and the date. Every other kind is left behind, a new one included: among them are the saved
# instructions and memory, attached and edited files, plans, and the old instructions and tool lists, which resumed would replace the copy's own.
CARRIED = frozenset({"queued_command", "date"})
TEXT_KEYS = frozenset({"content", "text", "prompt", "summary", "rendered", "blocks"})       # where a row keeps what was said
CHARS_PER_TOKEN = 2.5                 # measured on 2026-12-24: the usual 4 came out far too low for this kind of history
CACHE_WRITE_PER_MILLION = 4.0         # dollars at API prices, for the first reply, when nothing is cached

# the start of a word, also just after a line break or a tab that is written out as \n or \t
_START = r"(?:\b|(?<=\\[ntr]))"
_SHAPES = (
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)",
    _START + r"(?:sk|rk)[-_][A-Za-z0-9_\-]{16,}",
    _START + r"gh[pousr]_[A-Za-z0-9]{20,}", _START + r"github_pat_[A-Za-z0-9_]{20,}",
    _START + r"AIza[A-Za-z0-9_\-]{30,}", _START + r"ya29\.[A-Za-z0-9_\-]{20,}", _START + r"xox[abprs]-[A-Za-z0-9\-]{10,}", _START + r"AKIA[A-Z0-9]{16}\b",
    _START + r"eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}",
    r"(?<=://)[^/\s:@\"']+:[^/\s@\"']+(?=@)",                                       # a password written into an address
    _START + r"(?i:bearer)\s+[A-Za-z0-9._~+/=\-]{16,}",
    # exactly the length of the app's own keys (secrets.token_urlsafe(32)), with all three kinds of character
    r"(?:(?<![A-Za-z0-9_\-])|(?<=\\[ntr]))(?=[A-Za-z0-9_\-]{0,42}\d)(?=[A-Za-z0-9_\-]{0,42}[a-z])(?=[A-Za-z0-9_\-]{0,42}[A-Z])[A-Za-z0-9_\-]{43}(?![A-Za-z0-9_\-])",
    # NAME_KEY=value, "token": "value" (quotes may be escaped): the value only counts when it is long and has a digit, so that code such as `token = secrets.token_hex(4)` is left alone
    r"(?i:(?<=key)|(?<=token)|(?<=secret)|(?<=password))(?:\\*[\"'])?\s*[:=]\s*(?:\\*[\"'])?(?=[A-Za-z_\-+/=.]{0,200}\d)[A-Za-z0-9_\-+/=]{16,}",
    # a password is often short and has no digit: any quoted value of six or more, and any value on an ENV_PASSWORD= line
    r"(?i:(?<=password)|(?<=passwd))(?:\\*[\"'])?\s*[:=]\s*\\*[\"'][^\"'\\\s]{6,}\\*[\"']",
    r"(?<=PASSWORD=)[^\s\"'\\]{6,}",
    r"\b[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9.\-]{1,200}\.[A-Za-z]{2,24}\b",     # the lengths are capped: without them a long unbroken string takes minutes
)
_PRIVATE = re.compile("|".join(f"(?:{shape})" for shape in _SHAPES), re.DOTALL)
_UUID = re.compile(rb'"uuid":\s*"([^"]+)"')
# a tool call that reads or writes the notes Claude Code keeps about the person
_NOTES = re.compile(r"MEMORY\.md|\.claude[\\/]+projects[\\/]+[^\\/\"'\s]+[\\/]+memory\b")


class HistoryError(Exception):
    """Something to tell the person who runs the worker. Never holds any of the conversation."""


def looks_private(text: Any, words: Sequence[str] = ()) -> bool:
    """Whether `text` holds something shaped like a secret or an address, or one of `words` (from `listed`)."""
    said = str(text or "")
    return bool(_PRIVATE.search(said)) or any(word in said.casefold() for word in words)


def listed() -> List[str]:
    """The person's own words to leave out, lower-cased; none when they made no list. A list that cannot be read stops the work: going on would carry what they meant to keep."""
    try:
        raw = LEAVE_OUT.read_bytes()
        # PowerShell and Notepad write these three ways
        text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError):
        raise HistoryError("Your list of words to leave out could not be read. Save leave-out.txt as UTF-8 text.")
    return [word for word in (line.strip().casefold() for line in text.splitlines()) if len(word) >= SHORTEST_WORD]


def without(value: Any, words: Sequence[str], counted: List[int], said: bool = False) -> Any:
    """`value` with each line blanked that holds one of `words`. Only what was said is looked at (`said`): a word must not blank a row's type or ids and break the copy."""
    if isinstance(value, str):
        if not said:
            return value
        lines = value.split("\n")
        for index, line in enumerate(lines):
            if any(word in line.casefold() for word in words):
                lines[index] = BLANK
                counted[0] += 1
        return "\n".join(lines)
    if isinstance(value, dict):
        return {key: one if key in ("type", "role", "id", "tool_use_id") else without(one, words, counted, said or key in TEXT_KEYS) for key, one in value.items()}
    if isinstance(value, list):
        return [without(one, words, counted, said) for one in value]
    return value


def scrub(value: Any, counted: List[int]) -> Any:
    """`value` with every string in it blanked where it looks private; `counted[0]` grows by how many were."""
    if isinstance(value, str):
        clean, found = _PRIVATE.subn(BLANK, value)
        counted[0] += found
        return clean
    if isinstance(value, dict):
        return {key: scrub(one, counted) for key, one in value.items()}
    if isinstance(value, list):
        return [scrub(one, counted) for one in value]
    return value


def _words(text: str) -> Dict[str, str]:
    return {"type": "text", "text": text}


def unpictured(value: Any) -> Any:
    """`value` with every picture or attached file, at any depth, replaced by words: what they show cannot be checked."""
    if isinstance(value, dict):
        if value.get("type") in ("image", "document"):
            return _words("(a picture or file, left out)")
        return {key: unpictured(one) for key, one in value.items()}
    if isinstance(value, list):
        return [unpictured(one) for one in value]
    return value


def plain(block: Any, counted: List[int], noted: Set[Any]) -> Any:
    """One block of the history as the copy carries it. The copy has no tools to define, so calls and their results are words. `noted` collects the calls on the saved notes, whose results are left out too."""
    kind = block.get("type") if isinstance(block, dict) else None
    if kind in ("thinking", "redacted_thinking"):
        return _words("(reasoning left out)")
    if kind == "tool_use":
        # the strings are blanked first: written out as JSON, a line break or a quote beside a secret would hide its shape
        given = json.dumps(scrub(block.get("input"), counted), ensure_ascii=False)
        if _NOTES.search(given):
            noted.add(block.get("id"))
            return _words(f"(used the tool {block.get('name')} on saved notes about the person, left out)")
        return _words(f"(used the tool {block.get('name')}: {given})")
    if kind == "tool_result":
        if block.get("tool_use_id") in noted:
            return _words("(the tool returned: saved notes, left out)")
        content = block.get("content")
        if isinstance(content, list):
            content = " ".join(str(one.get("text") or "") for one in content if isinstance(one, dict) and one.get("type") == "text")
        return _words(f"(the tool returned: {content or ''})")
    return block


def sessions_of(project: Path) -> Path:
    """Where Claude Code keeps the saved conversations of `project`."""
    return SESSIONS_ROOT / re.sub(r"[^A-Za-z0-9]", "-", str(project))


def build(source: Path, target: Path, words: Sequence[str] = ()) -> Dict[str, Any]:
    """Writes the live part of the conversation at `source` to `target`. Returns counts, none of them holding any of it."""
    boundary, kept, title = None, set(), ""
    with source.open("rb") as fh:
        for index, line in enumerate(fh):
            if b'"custom-title"' in line or b'"ai-title"' in line:          # the name it has in the app, so the person can tell which was taken
                with contextlib.suppress(ValueError, AttributeError):
                    row = json.loads(line)
                    title = str(row.get("customTitle") or row.get("aiTitle") or title)[:80]
            if b'"compact_boundary"' in line:
                row = json.loads(line)
                if row.get("subtype") == "compact_boundary" and not row.get("isSidechain"):
                    boundary = index
                    kept = {str(one).encode() for one in ((row.get("compactMetadata") or {}).get("preservedMessages") or {}).get("allUuids") or []}
    written, chars, blanked, named, noted = 0, 0, [0], [0], set()
    dropped: Dict[str, Any] = {}                          # a removed row's id -> the id it hung from, so that the rows after it still join up
    with source.open("rb") as fh, target.open("w", encoding="utf-8", newline="\n") as out:
        for index, line in enumerate(fh):
            after = boundary is None or index >= boundary
            if not after and not any(found in kept for found in _UUID.findall(line)):
                continue                                  # looked at before it is read: a long conversation has tens of thousands of these
            try:
                row = json.loads(line)
            except ValueError:
                continue                                  # a half-written last line
            if not isinstance(row, dict) or row.get("isSidechain") or (not after and str(row.get("uuid")).encode() not in kept):
                continue
            if not row.get("uuid") and row.get("type") != "summary":
                continue                                  # Claude Code's own bookkeeping, not the conversation: it holds whole requests, which cannot be checked
            for link in ("parentUuid", "logicalParentUuid"):
                if row.get(link) in dropped:
                    row[link] = dropped[row[link]]
            attachment = row.get("attachment")
            if row.get("type") == "attachment" and not (isinstance(attachment, dict) and attachment.get("type") in CARRIED):
                dropped[row.get("uuid")] = row.get("parentUuid")
                continue
            row.pop("toolUseResult", None)                # a second copy of what a tool returned
            row.pop("wireToolInputs", None)               # and one of what a tool was given
            message = row.get("message")
            if isinstance(message, dict) and isinstance(message.get("content"), list):
                message["content"] = [plain(block, blanked, noted) for block in message["content"]]
            row = scrub(unpictured(row), blanked)         # every field: what is sent for an attachment sits beside it, not in it
            if words:
                row = without(row, words, named)
            said = [row["message"].get("content") if isinstance(row.get("message"), dict) else None, row.get("rendered")]
            chars += sum(len(json.dumps(one, ensure_ascii=False)) for one in said if one)
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            written += 1
    title = BLANK if any(word in title.casefold() for word in words) else _PRIVATE.sub(BLANK, title)
    return {"rows": written, "tokens": int(chars / CHARS_PER_TOKEN), "blanked": blanked[0], "listed": named[0], "title": title}


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def pin(about: Dict[str, Any], folder: Path, target: Path) -> None:
    """A worker's own copy of the frozen conversation, made as it starts, so that a snapshot taken while it runs cannot slip in under the old label."""
    shutil.copyfile(folder / SNAPSHOT, target)
    if _digest(target) != about.get("id"):
        raise HistoryError("The frozen copy changed while this was starting. Start it again.")


def take(project: Path, session: str = "", folder: Optional[Path] = None, now: Optional[datetime] = None) -> Dict[str, Any]:
    """Freezes a copy of one saved conversation of `project` (the one used most recently, or `session`), replacing any copy taken before. Returns what is written beside it."""
    folder = folder or SNAPSHOT_DIR
    saved = sessions_of(project)
    if session:
        source = saved / f"{session}.jsonl"
        if not re.fullmatch(r"[A-Za-z0-9\-]+", session) or not source.is_file():
            raise HistoryError(f"There is no saved conversation {session} for this project.")
    else:
        found = sorted(saved.glob("*.jsonl"), key=lambda path: path.stat().st_mtime)
        if not found:
            raise HistoryError("No saved conversation was found for this project.")          # no path: this goes to the log
        source = found[-1]
    words = listed()
    folder.mkdir(parents=True, exist_ok=True)
    part = folder / (SNAPSHOT + ".part")
    try:
        counts = build(source, part, words)
        digest = _digest(part)
        os.replace(part, folder / SNAPSHOT)
    finally:
        if part.exists():
            part.unlink()
    about = {"id": digest, "session": source.stem, "taken": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"), "tokens": counts["tokens"], "blanked": counts["blanked"], "listed": counts["listed"], "rows": counts["rows"], "title": counts["title"]}
    (folder / ABOUT).write_text(json.dumps(about), encoding="utf-8")
    return about


def load(folder: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """What is known about the frozen copy, or None when there is none that can be used."""
    folder = folder or SNAPSHOT_DIR
    try:
        about = json.loads((folder / ABOUT).read_text(encoding="utf-8"))
        usable = (folder / SNAPSHOT).is_file() and re.fullmatch(r"[A-Za-z0-9\-]+", str(about["session"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return about if usable else None


def first_reply_dollars(tokens: int) -> float:
    return tokens * CACHE_WRITE_PER_MILLION / 1e6
