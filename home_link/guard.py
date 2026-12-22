"""What a home session may do: read, inside its own folder, and nothing else. Used by the worker (sonnet_worker.py) and the measurement (phase0_spike.py). Pure, standard library only; tested by
backend/tests/test_sonnet_worker.py and by `phase0_spike.py --dry-run`."""
import os
from typing import Any, Dict

READ_TOOLS = ("Read", "Glob", "Grep")
DENIED_TOOLS = ("Bash", "PowerShell", "Write", "Edit", "NotebookEdit", "WebFetch", "WebSearch", "Agent", "Task", "Skill")


def inside(path: str, root: str) -> bool:
    text = str(path)
    if text.startswith("~"):
        return False
    full = os.path.normcase(os.path.realpath(text if os.path.isabs(text) else os.path.join(root, text)))
    base = os.path.normcase(os.path.realpath(root))
    return full == base or full.startswith(base.rstrip("\\/") + os.sep)


def refusal(tool: str, args: Dict[str, Any], root: str, also: tuple = ()) -> str:
    """Why this call is refused, or "" to let it through. Only the read tools (and the names in `also`) are let through, and the read tools only for paths inside `root`."""
    if tool in also:
        return ""
    if tool not in READ_TOOLS:
        return f"{tool} is not available here"
    for name in ("file_path", "path"):
        value = args.get(name)
        if value and not inside(value, root):
            return "that path is outside the folder under review"
    for name in (("pattern", "glob") if tool == "Glob" else ("glob",)):
        value = str(args.get(name) or "")
        if value and (os.path.isabs(value) or value.startswith(("~", "/", "\\")) or ".." in value.replace("\\", "/").split("/")):
            return "that pattern reaches outside the folder under review"
    return ""
