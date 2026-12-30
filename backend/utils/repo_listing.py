"""What `list_repo_tree` hands the model (backend/services/agent_workflow.py): every path when they all fit in one tool result, and otherwise as many whole paths as fit, under a first line that says how
many there are and how to reach the rest. A list cut without that reads as the whole repository, and a file past the cut as a file that does not exist. Pure."""
from typing import Sequence


def _note(shown: int, total: int) -> str:
    return (f"[NOT the whole list: {shown} of {total} files are shown, in path order. Do not take a file to be missing because it is not here. The tool takes no arguments, so reach the others with "
            "find_file (by name) or search_literal (by text).]")


def listing(paths: Sequence[str], most_chars: int) -> str:
    paths = sorted(paths)          # a folder on disk is walked in whatever order it gives: the note says path order, and a gap in it would read as a missing file
    whole = "\n".join(paths)
    if len(whole) <= most_chars:
        return whole
    room = most_chars - len(_note(len(paths), len(paths)))          # the note is first, so nothing that cuts the end can take it
    shown = []
    for path in paths:
        room -= len(path) + 1
        if room < 0:
            break
        shown.append(path)
    return "\n".join([_note(len(shown), len(paths)), *shown])
