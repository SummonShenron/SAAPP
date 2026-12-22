"""What a home session may do: read, inside its own folder, and nothing else. Used by the worker (sonnet_worker.py) and the measurement (phase0_spike.py). Pure, standard library only; tested by
backend/tests/test_sonnet_worker.py and by `phase0_spike.py --dry-run`."""
import os
import re
from typing import Any, Dict, List, Optional

READ_TOOLS = ("Read", "Glob", "Grep")
DENIED_TOOLS = ("Bash", "PowerShell", "Write", "Edit", "NotebookEdit", "WebFetch", "WebSearch", "Agent", "Task", "Skill")


def inside(path: str, root: str) -> bool:
    text = str(path)
    if text.startswith("~"):
        return False
    full = os.path.normcase(os.path.realpath(text if os.path.isabs(text) else os.path.join(root, text)))
    base = os.path.normcase(os.path.realpath(root))
    return full == base or full.startswith(base.rstrip("\\/") + os.sep)


MAX_SPELLINGS = 64


def _spellings(pattern: str) -> Optional[List[str]]:
    """The pattern with each {a,b} group written out, innermost first, so that what a group hides ("{..}", "{.}{.}", "{/etc,x}") can be looked at; None when there are too many to check."""
    todo, done = [pattern], []
    while todo:
        if len(todo) + len(done) > MAX_SPELLINGS:
            return None
        item = todo.pop()
        group = re.search(r"\{([^{}]*)\}", item)
        if group is None:
            done.append(item)
        else:
            todo.extend(item[:group.start()] + choice + item[group.end():] for choice in group.group(1).split(","))
    return done


def _leaves(pattern: str) -> bool:
    """Whether a file pattern could name something outside the folder it is searched in. A colon (a drive, even without a slash after it) is never needed in one."""
    spellings = _spellings(pattern)
    if spellings is None:
        return True
    for spelled in spellings:
        if spelled != spelled.strip():                  # " ../x": a tool that trims it would read another place than the one checked
            return True
        spelled = re.sub(r"\[(.)\]", r"\1", spelled)                                  # "[.]" spells a dot
        for reading in (spelled.replace("\\", "/"), spelled.replace("\\", "")):    # a backslash separates, or only escapes what follows
            if ":" in reading or reading.startswith(("~", "/", "!/", "!~")) or ".." in reading.split("/"):
                return True
    return False


def refusal(tool: str, args: Dict[str, Any], root: str, also: tuple = ()) -> str:
    """Why this call is refused, or "" to let it through. Only the read tools (and the names in `also`) are let through, and the read tools only for paths inside `root`."""
    if tool in also:
        return ""
    if tool not in READ_TOOLS:
        return f"{tool} is not available here"
    for name in ("file_path", "path"):
        value = args.get(name)
        if value and (str(value) != str(value).strip() or not inside(value, root)):
            return "that path is outside the folder under review"
    for name in (("pattern", "glob") if tool == "Glob" else ("glob",)):
        value = str(args.get(name) or "")
        if value and (os.path.isabs(value) or _leaves(value)):
            return "that pattern reaches outside the folder under review"
    return ""
