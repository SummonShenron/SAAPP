"""What a branch has changed compared with main, read from the person's own computer through their runner, for the Changes panel (local/src/components/ChangesBlade.tsx).

The page never sends a command: it says which of main or master to compare with and, for one file, its path. The lines are written here and only read. The page turns their output into the list
and the coloured lines (local/src/components/changesLogic.ts), so the two files must agree on the shape.
"""
from datetime import datetime
from typing import Any, Dict, Optional

from backend.utils import runner_commands, runner_jobs

BASES = ("main", "master")

# --no-ext-diff: a runner from before it added this itself leaves git with an empty external diff program, and without it every `git diff` that shows lines dies there. --relative: paths as seen from the
# project folder, the same as ls-files gives them. The branch name is last because only the END of a long output is kept, and a list too long loses new files before changed ones.
_DIFF = "diff --no-ext-diff --no-color --no-renames --relative"
_SUMMARY = "git ls-files --others --exclude-standard ; echo @@changed ; git " + _DIFF + " --numstat --merge-base {base} ; echo @@branch ; git branch --show-current"
_FILE = "git --literal-pathspecs " + _DIFF + " --merge-base {base} -- {path}"
_NEW_FILE = "cat {path}"


def summary_line(base: str) -> str:
    """The line that lists what changed: new files, then a count of lines per changed file, then the branch. Pure."""
    return _SUMMARY.format(base=base)


def _quoted(path: str) -> str:
    """The path as one word of the runner's command language: inside single quotes everything is literal; a name with an apostrophe goes in double quotes. Pure."""
    if "'" not in path:
        return f"'{path}'"
    return '"' + path.replace("\\", "\\\\").replace('"', '\\"') + '"'


def file_line(base: str, path: Any, new: bool = False) -> str:
    """The line that shows one file's changed lines, or all of a file git does not track yet. A path that is not a plain path inside the project is a RunnerError. Pure."""
    paths = runner_jobs.clean_files([path])
    line = (_NEW_FILE if new else _FILE).format(base=base, path=_quoted(paths[0]))
    # Read the line back as the runner will: one command, with the path as its last word, so a name can never become a second command or an option.
    try:
        commands = runner_commands.classify(line).commands()
    except runner_commands.commands.CommandError:
        commands = []
    if len(commands) != 1 or commands[0].argv[-1] != paths[0] or commands[0].redirect:
        raise runner_jobs.RunnerError("bad_files", "That file cannot be shown here (its name has characters the runner does not take, or it may hold secrets).")
    return line


def start(db: Any, username: str, runner_id: str, project_id: str, base: str, path: Optional[str] = None, new: bool = False, now: Optional[datetime] = None) -> Dict[str, Any]:
    """Queues the read on the person's runner and returns the job, which the page asks about until it is done. Blocking."""
    if base not in BASES:
        raise runner_jobs.RunnerError("bad_command", "Changes are compared with main or master.")
    line = summary_line(base) if path is None else file_line(base, path, new)
    return runner_jobs.create_command_job(db, username, runner_id, line, project_id, now, panel=True)
