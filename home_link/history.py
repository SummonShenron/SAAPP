"""A frozen copy of a Claude Code conversation, for the home worker's check-in and channel turns (`sonnet_worker.py --with-history`). Standard library only.

The copy is the live part of one saved conversation: everything from its last summary, and the few earlier messages that summary kept. Past reasoning is left out (the API refuses it once the instructions
or tools differ), past tool calls are written out as words, pictures and attached files are dropped, and anything shaped like a key, a password or an email address is blanked.

It is kept OUTSIDE the project (this repository is public), under the user's home folder, and is never sent to Sonic. What leaves is only what home Sonnet writes in reply, and `looks_private` is asked of
that first. Blanking by shape catches the usual forms, not every secret, and nothing here can tell a personal remark from any other sentence.
"""
import contextlib
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SNAPSHOT_DIR = Path.home() / ".saapp-home-link" / "history"
SNAPSHOT, ABOUT = "snapshot.jsonl", "snapshot.json"
SESSIONS_ROOT = Path.home() / ".claude" / "projects"
BLANK = "[left out]"
# What Claude Code saves about the session it ran, not about what was said. Resumed, it puts the old instructions and every old tool back in place of the copy's own, or reports commands it has lost.
HARNESS = frozenset({"prompt_snapshot", "deferred_tools_record", "deferred_tools_delta", "agent_listing_delta", "skill_listing", "mcp_instructions_delta", "task_status", "environment", "model",
                     "auto_mode", "silent_turn_reminder", "thinking_drop", "credential_org", "remote_session_change", "hook_additional_context", "session_context", "invoked_skills"})
CHARS_PER_TOKEN = 2.5                 # measured on 2026-12-24: the usual 4 came out far too low for this kind of history
CACHE_WRITE_PER_MILLION = 4.0         # dollars at API prices, for the first reply, when nothing is cached

_SHAPES = (
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)",
    r"\b(?:sk|rk)[-_][A-Za-z0-9_\-]{16,}",
    r"\bgh[pousr]_[A-Za-z0-9]{20,}", r"\bgithub_pat_[A-Za-z0-9_]{20,}",
    r"\bAIza[A-Za-z0-9_\-]{30,}", r"\bya29\.[A-Za-z0-9_\-]{20,}", r"\bxox[abprs]-[A-Za-z0-9\-]{10,}", r"\bAKIA[A-Z0-9]{16}\b",
    r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}",
    r"(?<=://)[^/\s:@\"']+:[^/\s@\"']+(?=@)",                                       # a password written into an address
    r"(?i:\bbearer)\s+[A-Za-z0-9._~+/=\-]{16,}",
    # exactly the length of the app's own keys (secrets.token_urlsafe(32)), with all three kinds of character
    r"(?<![A-Za-z0-9_\-])(?=[A-Za-z0-9_\-]{0,42}\d)(?=[A-Za-z0-9_\-]{0,42}[a-z])(?=[A-Za-z0-9_\-]{0,42}[A-Z])[A-Za-z0-9_\-]{43}(?![A-Za-z0-9_\-])",
    # NAME_KEY=value, "token": "value": the value only counts when it is long and has a digit, so that code such as `token = secrets.token_hex(4)` is left alone
    r"(?i:(?<=key)|(?<=token)|(?<=secret)|(?<=password))[\"']?\s*[:=]\s*[\"']?(?=[A-Za-z_\-+/=.]{0,200}\d)[A-Za-z0-9_\-+/=]{16,}",
    r"\b[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9.\-]{1,200}\.[A-Za-z]{2,24}\b",     # the lengths are capped: without them a long unbroken string takes minutes
)
_PRIVATE = re.compile("|".join(f"(?:{shape})" for shape in _SHAPES), re.DOTALL)
_UUID = re.compile(rb'"uuid":\s*"([^"]+)"')


class HistoryError(Exception):
    """Something to tell the person who runs the worker. Never holds any of the conversation."""


def looks_private(text: Any) -> bool:
    return bool(_PRIVATE.search(str(text or "")))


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


def plain(block: Any) -> Any:
    """One block of the history as the copy carries it. The copy has no tools to define, so calls and their results are words."""
    kind = block.get("type") if isinstance(block, dict) else None
    if kind in ("thinking", "redacted_thinking"):
        return _words("(reasoning left out)")
    if kind == "tool_use":
        return _words(f"(used the tool {block.get('name')}: {json.dumps(block.get('input'), ensure_ascii=False)})")
    if kind == "tool_result":
        content = block.get("content")
        if isinstance(content, list):
            content = " ".join(str(one.get("text") or "") for one in content if isinstance(one, dict) and one.get("type") == "text")
        return _words(f"(the tool returned: {content or ''})")
    return block


def sessions_of(project: Path) -> Path:
    """Where Claude Code keeps the saved conversations of `project`."""
    return SESSIONS_ROOT / re.sub(r"[^A-Za-z0-9]", "-", str(project))


def build(source: Path, target: Path) -> Dict[str, int]:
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
    written, chars, blanked = 0, 0, [0]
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
            if isinstance(attachment, dict) and attachment.get("type") in HARNESS:
                dropped[row.get("uuid")] = row.get("parentUuid")
                continue
            row.pop("toolUseResult", None)                # a second copy of what a tool returned
            row.pop("wireToolInputs", None)               # and one of what a tool was given
            message = row.get("message")
            if isinstance(message, dict) and isinstance(message.get("content"), list):
                message["content"] = [plain(block) for block in message["content"]]
            row = scrub(unpictured(row), blanked)         # every field: what is sent for an attachment sits beside it, not in it
            said = [row["message"].get("content") if isinstance(row.get("message"), dict) else None, row.get("rendered")]
            chars += sum(len(json.dumps(one, ensure_ascii=False)) for one in said if one)
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            written += 1
    return {"rows": written, "tokens": int(chars / CHARS_PER_TOKEN), "blanked": blanked[0], "title": _PRIVATE.sub(BLANK, title)}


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
    folder.mkdir(parents=True, exist_ok=True)
    part = folder / (SNAPSHOT + ".part")
    try:
        counts = build(source, part)
        digest = hashlib.sha256(part.read_bytes()).hexdigest()[:12]
        os.replace(part, folder / SNAPSHOT)
    finally:
        if part.exists():
            part.unlink()
    about = {"id": digest, "session": source.stem, "taken": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"), "tokens": counts["tokens"], "blanked": counts["blanked"], "rows": counts["rows"], "title": counts["title"]}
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
