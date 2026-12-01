"""What Sonic's folder tools do (save_note, read_notes, scratch_file, run_scratch): the tool agent's gate and counting are in backend/services/agent_workflow.py, the folder itself is
backend/utils/sonic_folder.py, and a script runs in backend/services/sandbox_tests.py.

A NOTE IS SAVED AT ONCE and shown on a card with Undo: the person asked for it, and it goes only into their own folder. THE EXCEPTION: when the message has already read text written by
someone else (a web page, an email, a shared document, logs), the same words are put on the shared Apply / Decline card (backend/services/change_cards.py) and nothing is saved before the press,
so an instruction hidden in that text cannot write itself into something Sonic reads back later. SCRATCH files are written without asking: they are throwaway, belong to one conversation, and
only ever run in the sandbox, against a copy.

No title, text or file name is logged.
"""
import uuid
from typing import Any, Dict, Optional, Tuple

from backend.services import sandbox_tests
from backend.utils import sonic_folder
from backend.utils.change_error import ChangeError
from backend.utils.sonic_folder import FolderError

CARD_TEXT_CHARS = 1500
ASK_REASON = "Sonic read text written by someone else in this message, so it asks before saving."
_DONE_WORDS = {"created": "a new note", "added": "added to the note", "replaced": "the note was rewritten"}


def _flag(value: Any) -> bool:
    return value is True or str(value).strip().lower() == "true"


def note_card(note: Dict[str, Any], mode: str, added: str) -> Dict[str, Any]:
    """What the page draws for a saved note: only what this save put there, and the revision Undo takes back. Pure."""
    shown = added if len(added) <= CARD_TEXT_CHARS else added[:CARD_TEXT_CHARS].rstrip() + "..."
    return {"note_id": note["id"], "rev": int(note.get("rev") or 1), "title": note["title"], "text": shown, "mode": mode}


def save_now(db: Any, username: str, args: Dict[str, Any]) -> Tuple[str, Optional[Dict[str, Any]]]:
    """Saves the note. Returns (what the model is told, the card to show), or (an ERROR line, None) having changed nothing."""
    try:
        note, mode = sonic_folder.save_note(db, username, args.get("title"), args.get("text"), replace=_flag(args.get("replace")))
    except FolderError as problem:
        return f"ERROR: nothing was saved. {problem}", None
    told = (f"SAVED to their notes: \"{note['title']}\" ({_DONE_WORDS[mode]}). They see it on a card with Undo, and on the Memory page under Notes. Say so in one short sentence. Do not repeat the note, "
            "do not save it again, and do not also write it into their project.")
    return told, note_card(note, mode, sonic_folder.clean_text(args.get("text")).strip())


def prepare_note_change(db: Any, username: str, args: Dict[str, Any]) -> Dict[str, Any]:
    """The same save as a proposal for the Apply / Decline card. Changes nothing; raises ChangeError with the reason when it could not be saved as asked."""
    title = sonic_folder.clean_title(args.get("title"))
    text = sonic_folder.clean_text(args.get("text")).strip()
    replace = _flag(args.get("replace"))
    if not title or not text:
        raise ChangeError("the note needs a short title and some text.")
    if len(text) > sonic_folder.MAX_NOTE_CHARS:
        raise ChangeError(f"it is too long for one note (the limit is {sonic_folder.MAX_NOTE_CHARS} characters).")
    existing = sonic_folder.find_note(db, username, title)
    action = "create" if existing is None else "replace" if replace else "append"
    heading = {"create": "Save a new note", "append": "Add to a note", "replace": "Rewrite a note"}[action]

    def apply(proposal: Dict[str, Any]) -> str:
        try:
            note, _ = sonic_folder.save_note(db, username, title, text, replace=replace)
        except FolderError as problem:
            raise ChangeError(str(problem)) from None
        return f"Saved to your notes as \"{note['title']}\"."

    return {
        "proposal_id": uuid.uuid4().hex, "username": username, "subject": "notes", "title": title, "apply": apply,
        "card": {"action": action, "heading": heading, "apply_label": "Save", "title": title, "rows": [{"label": "Text", "value": text}], "notice": ASK_REASON, "destructive": action == "replace"},
    }


def read(db: Any, username: str, args: Dict[str, Any]) -> str:
    return sonic_folder.notes_text(db, username, args.get("title"), args.get("query"))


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
