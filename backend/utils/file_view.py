"""show_file: Sonic puts one file of the person's connected folder in the file pane beside the chat (local/src/components/FileReader.tsx).

The pane reads the file itself, from the folder in the person's own browser, so this module only decides WHICH path may be sent to the page: one that is safely inside the folder, not hidden, not a secret, and
that the server's copy of the folder actually holds (so a path Sonic made up is refused here, in words it can act on, instead of opening a pane that says "could not be read"). Pure: no network, no clock.
"""
from typing import Iterable, Optional, Tuple

from backend.services.local_workspace import path_rejection, safe_relative_path

PANE_NOTE = (
    "The pane shows markdown drawn properly and other text with highlighting (and pictures, for a folder in their own browser). It shows the file as it is in their folder now."
)

NOT_A_PATH = "ERROR: show_file needs the path of one file in the connected folder, for example docs/guide.md (find_file or list_repo_tree will give you the exact path)."
HIDDEN = "ERROR: the file pane never shows hidden files or folders (a name that starts with a dot). Read it with read_repo_file and quote what matters instead."
SECRET = "ERROR: the file pane never shows a file that looks like it holds secrets. Do not try another way to show it."
AMBIGUOUS = "ERROR: the connected folder holds two files whose names differ only in capital letters. Give the path exactly as find_file or list_repo_tree shows it."
NOT_FOUND = "ERROR: no file at that path in the connected folder. Use find_file or list_repo_tree to get the exact path, then call show_file again."


def clean_path(raw: object) -> str:
    """What the model wrote as a path, without the decoration it tends to add: quotes or backticks, a leading ./, and a :12 or :12-40 line suffix."""
    text = (raw if isinstance(raw, str) else "").strip().strip("`'\"").strip()
    while text.startswith("./"):
        text = text[2:]
    head, _, tail = text.rpartition(":")
    if head and tail.replace("-", "").isdigit():
        text = head
    return text


def resolve(raw: object, paths: Iterable[str]) -> Tuple[Optional[str], str]:
    """(the path to show, "") or (None, the error text for the model)."""
    text = clean_path(raw)
    safe = safe_relative_path(text)
    if safe is None:
        return None, NOT_A_PATH
    if path_rejection(safe):
        return None, SECRET
    if any(part.startswith(".") for part in safe.split("/")):
        return None, HIDDEN
    known = set(paths)
    if safe in known:
        return safe, ""
    # A person's folder is often case-insensitive: README.md written as readme.md is still that file. When a folder holds both README.md and readme.md, the capitals alone do not say which: nothing is guessed.
    same = [path for path in sorted(known) if path.lower() == safe.lower()]
    if len(same) == 1:
        return same[0], ""          # no hidden part can be here: `safe` has none, and a case difference cannot make one
    if len(same) > 1:
        return None, AMBIGUOUS
    return None, NOT_FOUND


def result_text(path: str) -> str:
    """What the model is told after the pane was asked to open the file."""
    return (
        f"Opened {path} in the person's file pane beside the chat. " + PANE_NOTE + " Do not paste the file into your answer: say in a line or two what it is or what to look at in it."
    )
