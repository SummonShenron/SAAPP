"""What Sonic's folder tools do (save_note, read_notes, scratch_file, run_scratch): the tool agent's gate and counting are in backend/services/agent_workflow.py, the folder itself is
backend/utils/sonic_folder.py, and a script runs in backend/services/sandbox_tests.py.

save_note PROPOSES A CHANGE TO memory.md (or, with `file`, to a notes file, `.sonic/notes/<name>.md`: the same card and rules, the detail memory.md points to), the way a change to a file of their project is proposed: the page shows the diff with Apply (their edit-approval setting counts), and Apply saves exactly
what was shown over the revision it was made from. NOTHING IS SAVED HERE. When the message has already read text written by someone else (a web page, an email, a shared document, logs) the card
always waits for the press, whatever their setting, so an instruction hidden in that text cannot write itself into something Sonic reads back later. SCRATCH files are written without asking: they
are throwaway, belong to one conversation, and only ever run in the sandbox, against a copy.

No title, text or file name is logged.
"""
import uuid
from typing import Any, Dict, Optional, Tuple

from backend.services import local_edits, sandbox_tests
from backend.utils import sonic_folder
from backend.utils.sonic_folder import FolderError

FOLDER_NAME = "Sonic's .sonic folder"
ASK_REASON = "Sonic read text written by someone else in this message"
MAX_PROPOSALS_PER_TURN = 3          # a second or third only after the one before was answered (they asked for it worded differently)
UNASKED_NOTE = " They did not ask for this one: say in one short sentence that you suggest it, and give your answer to what they did ask."


def _proposed_text(current: str, args: Dict[str, Any], label: str = "memory.md", heading: str = sonic_folder.MEMORY_HEADING) -> str:
    """The file as this call would leave it. Raises FolderError."""
    text = sonic_folder.clean_text(args.get("text"))
    old = sonic_folder.clean_text(args.get("old_text"))
    if old.strip():
        if old == text:
            return current          # nothing to change: said as such by propose()
        changed, problem = local_edits.apply_replace(current, old, text)
        if problem:
            problem = problem.replace("old_string", "old_text").replace("the file", label)          # worded for this tool's own arguments
            raise FolderError(f"{label} was not changed: {problem} Read it with read_notes and give old_text exactly as it is written there.")
        return sonic_folder._tidy(changed)
    if not text.strip():
        raise FolderError("There is nothing to add: give the words in text.")
    return sonic_folder.with_addition(current, text, args.get("title"), heading)


def propose(db: Any, username: str, args: Dict[str, Any], *, must_ask: bool = False) -> Tuple[str, Optional[Dict[str, Any]]]:
    """One save_note call. Returns (what the model is told, the card to show), or (an ERROR line, None). Changes nothing. The card names its file (`file`: "" for memory.md, else the notes file's name)."""
    name = ""
    if str(args.get("file") or "").strip():
        try:
            name = sonic_folder.clean_topic_name(args.get("file"))
        except FolderError as problem:
            return f"ERROR: nothing was proposed. {problem}", None
        existing = sonic_folder.topic_row(db, username, name)
        name = existing["title"] if existing is not None else name          # the spelling it was made with
        current = sonic_folder.topic_file(db, username, name)
        label, path, limit = f"notes/{name}", sonic_folder.TOPICS_PATH + name, sonic_folder.MAX_TOPIC_CHARS
        heading = sonic_folder.topic_heading(name)
        if existing is None and len(sonic_folder.topic_names(db, username)) >= sonic_folder.MAX_TOPICS:
            return f"ERROR: nothing was proposed. They already have {sonic_folder.MAX_TOPICS} notes files. Add to one of them (file), or ask them to delete one first.", None
    else:
        current = sonic_folder.memory_file(db, username)
        label, path, limit, heading = "memory.md", sonic_folder.MEMORY_PATH, sonic_folder.MAX_MEMORY_CHARS, sonic_folder.MEMORY_HEADING
    before = current["text"]
    try:
        after = _proposed_text(before, args, label, heading)
    except FolderError as problem:
        return f"ERROR: nothing was proposed. {problem}", None
    if after == before:
        return f"ERROR: nothing was proposed: {label} already says exactly that.", None
    if len(after) > limit:
        if name:
            return f"ERROR: nothing was proposed. {label} can hold at most {limit} characters. Put this in another notes file, or shorten what is there first (old_text).", None
        return f"ERROR: nothing was proposed. memory.md can hold at most {limit} characters. Shorten what is there first (old_text).", None
    new_file = bool(name) and current["rev"] == 0
    card = {
        "proposal_id": uuid.uuid4().hex,
        "summary": f"A new file, {label}" if new_file else f"A change to {label}",
        "folder": FOLDER_NAME,
        "files": [local_edits._diff_for(path, before or None, after)],
        "file": name,
        "base_rev": current["rev"],
        "before": before,
        "after": after,
        "must_ask": ASK_REASON if must_ask else "",
    }
    pointer = (f" memory.md is the index you see each turn: unless a line there already points to this file, propose one short line (a separate save_note with no file) after this one is answered, "
               f"in the form '- what it holds: notes/{name}', for example '- Guitar gear and practice plan: notes/{name}'. Never write 'I created' or any sentence about the file: only the pointer."
               if new_file else "")
    told = (
        f"PROPOSED a change to their {label}. They see it as a diff: it is saved when they press Save to {label}, or at once if their edit setting applies .sonic changes. Say in one short sentence what you "
        f"put in it, without claiming it is saved. Do not repeat the note, do not propose it again, and do not also write it into their project.{pointer}"
    )
    return told, card


def decided(decision: Optional[Dict[str, str]], waited_seconds: float, label: str = "memory.md") -> str:
    """What the model is told once the person has answered a card it was waiting on (backend/services/local_edit_decisions.py), or has not within the wait. The page saves first and reports
    afterwards, so "applied" means it is saved."""
    if decision is None:
        return (f"NO DECISION: there was no answer within {int(waited_seconds // 60)} minutes, so nothing is saved; the card is still on their screen. "
                "Say that plainly in a short answer; do not propose it again.")
    if decision["outcome"] == "applied":
        return f"APPLIED: they saved it, so {label} now holds that change. Say in one short sentence what is in it now. Do not repeat the note."
    if decision["outcome"] == "typed":
        return ("NOT DECIDED YET: they sent a message instead of pressing, so nothing is saved and the card is still on their screen. Their message follows: read it and act on it. "
                "Do not say it is saved.")
    reason = decision.get("reason") or ""
    why = f" Their reason: {reason}" if reason else ""
    return f"DECLINED: they did not save it, so {label} is unchanged.{why} Say so briefly. Propose it differently only if their reason asks for that."


def read(db: Any, username: str, args: Dict[str, Any]) -> str:
    return sonic_folder.memory_text(db, username, args.get("query"), args.get("file"))


def _flag(value: Any) -> bool:
    return value is True or str(value).strip().lower() == "true"


def scratch(db: Any, username: str, session_id: str, args: Dict[str, Any]) -> Tuple[str, str]:
    """One scratch_file call: write (`content` given), delete (`delete`), read (a name alone) or list (nothing). Returns (what the model is told, which of those it was; "" for an error)."""
    name = args.get("name")
    try:
        if not str(name or "").strip():
            files = sonic_folder.list_scratch(db, username, session_id) if session_id else []
            if not files:
                return "There are no scratch files in this conversation yet.", "listed"
            lines = "\n".join(f"- scratch/{f['title']} ({len(f.get('text', ''))} characters)" for f in files)
            return f"SCRATCH FILES in this conversation:\n{lines}", "listed"
        clean = sonic_folder.clean_scratch_name(name)
        if _flag(args.get("delete")):
            if not sonic_folder.delete_scratch(db, username, session_id, clean):
                return f"ERROR: there is no scratch file called {clean} in this conversation.", ""
            return f"Deleted scratch/{clean}.", "deleted"
        if args.get("content") is None:
            text = sonic_folder.scratch_files(db, username, session_id).get(clean)
            if text is None:
                return f"ERROR: there is no scratch file called {clean} in this conversation.", ""
            return f"scratch/{clean}:\n<<<\n{text}\n>>>", "read"
        clean, how = sonic_folder.write_scratch(db, username, session_id, clean, args.get("content"))
    except FolderError as problem:
        return f"ERROR: {problem}", ""
    run = f" Run it with run_scratch (name {clean}), or, if it is a unittest file, with run_sandbox_tests as scratch/{clean}." if clean.lower().endswith(".py") else ""
    return f"Wrote scratch/{clean} ({how}). It is in your own folder; nothing in theirs changed.{run}", "written"


async def run(db: Any, username: str, session_id: str, workspace_user: str, args: Dict[str, Any]) -> str:
    """Runs one of this conversation's scratch scripts in the sandbox against a copy of the folder."""
    try:
        name = sonic_folder.clean_scratch_name(args.get("name"))
    except FolderError as problem:
        return f"ERROR: {problem}"
    files = sonic_folder.scratch_files(db, username, session_id)
    return sandbox_tests.format_script_result(name, await sandbox_tests.run_script(workspace_user, name, args.get("args"), files))
