"""Which of the person's own checks fits a change they just applied, so the check runs (or is named) in the same turn instead of being left to the model's choice.

Measured 2026-11-27: with a runner connected on 104 coding turns, only 3 of 23 edits since 11-17 were checked afterwards (32% before), and the loader change was called done with a logo test failing.
After an Apply, code picks ONE check from what changed and the project's own files:

- Python files changed: the project's pytest check (one that takes `{files}`), limited to the tests that belong to the change: test files that were changed, plus `test_<name>.py` for each changed
  module found anywhere in the folder. Never the whole suite (this repository's takes 15 minutes). No matching test file: no Python check.
- TypeScript changed: the type check (`tsc`), which is whole-project but quick.
- A JavaScript/TypeScript test file changed (`.test.mjs`, `.test.ts`, ...) and there is no type check: the project's JS test script.

It runs without a press only when the person turned that on for this runner (runner_jobs settings `after_edit_auto`, off until they do); otherwise the Apply result names the check so the model runs it
(the person then presses Run on the usual card). EVEN WITH IT ON, it waits for the press (`held_back`) when the message read text someone else wrote (the Run button is what stands between a
hidden instruction and code running on their machine), or when the change edits package.json and the check is an npm script, which package.json defines.

A CHECK IS CHOSEN BY WHAT IT RUNS, never by a word somewhere in its command (2026-11-27: "npm" anywhere picked a deploy script, "tsc" inside "tscribe_release.py" picked a release).

THE REST OF THE LOOP MUST SEE THE RUN (`with_runs`): its result is folded into the propose_local_edits result, and what asks "did a check run, and did it pass?" reads run_local_check results.
Pure: no I/O, no clock.
"""

from __future__ import annotations

import posixpath
import re
from typing import Any, Callable, Dict, Iterable, List, Optional

MAX_TEST_FILES = 6
WAIT_SECONDS = 240          # how long an automatic run may hold the turn; a slower check is reported as not finished and the model can carry on
_JS_TEST_SUFFIXES = (".test.mjs", ".test.js", ".test.ts", ".test.tsx", ".spec.ts", ".spec.js")
_TS_SUFFIXES = (".ts", ".tsx")
AUTO_RAN_MARK = "THEIR CHECK RAN BY ITSELF AFTER THE APPLY"
_FINISHED_RE = re.compile(r"^LOCAL CHECK \S+ (?:PASSED|FAILED)\b")
_WORD_RE = re.compile(r"'[^']*'|\"[^\"]*\"|\S+")


def _is_python_test(path: str) -> bool:
    name = posixpath.basename(path)
    return name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py"))


def _words(command: Any) -> List[str]:
    """A check's command as the words that are run (it is shown quoted where a word has spaces). Pure."""
    return [word.strip("'\"") for word in _WORD_RE.findall(str(command or ""))]


def _program(word: str) -> str:
    """The program a command word names: "C:\\x\\.venv\\Scripts\\python.exe" is "python", "npm.cmd" is "npm". Pure."""
    name = re.split(r"[\\/]", word)[-1].lower()
    return re.sub(r"\.(?:exe|cmd)$", "", name)


def runs_pytest(words: List[str]) -> bool:
    return bool(words) and (_program(words[0]) == "pytest" or any(first == "-m" and second == "pytest" for first, second in zip(words, words[1:])))


def runs_tsc(words: List[str]) -> bool:
    return bool(words) and (_program(words[0]) == "tsc" or (_program(words[0]) == "npx" and words[1:2] == ["tsc"]))


def runs_npm_test(words: List[str]) -> bool:
    return bool(words) and _program(words[0]) == "npm" and (words[1:2] == ["test"] or words[1:3] == ["run", "test"])


def _check(checks: Iterable[Dict[str, Any]], preset: str, fits: Callable[[List[str]], bool], *, takes_files: bool = False, preset_is_enough: bool = False) -> Optional[Dict[str, Any]]:
    """The check to use for one kind of change: one whose command really runs that kind (`fits`), the runner's preset name first. With `preset_is_enough`, a check carrying the preset's name
    counts whatever it runs (the person named it so in their own config)."""
    usable = [item for item in checks if item.get("ready") is not False and (not takes_files or "{files}" in str(item.get("command") or ""))]
    usable.sort(key=lambda item: item.get("name") != preset)          # stable: otherwise the runner's own order
    for item in usable:
        if fits(_words(item.get("command"))) or (preset_is_enough and item.get("name") == preset):
            return item
    return None


def python_tests_for(changed: Iterable[str], folder_paths: Iterable[str]) -> List[str]:
    """The test files that belong to a change: changed test files first, then `test_<module>.py` / `<module>_test.py` found anywhere in the folder for each changed module. At most MAX_TEST_FILES."""
    changed = [str(path) for path in changed if str(path).endswith(".py")]
    found: List[str] = [path for path in changed if _is_python_test(path)]
    wanted = {f"test_{posixpath.basename(path)}" for path in changed if not _is_python_test(path)}
    wanted |= {posixpath.basename(path)[:-3] + "_test.py" for path in changed if not _is_python_test(path)}
    for path in folder_paths:
        if posixpath.basename(str(path)) in wanted and str(path) not in found:
            found.append(str(path))
    return found[:MAX_TEST_FILES]


def pick(changed: Iterable[str], checks: Iterable[Dict[str, Any]], folder_paths: Iterable[str]) -> Optional[Dict[str, Any]]:
    """{"check": name, "files": [...]} for the one check that fits the applied change, or None when none of the project's checks fits it."""
    changed = [str(path) for path in changed if path]
    checks = list(checks or [])
    if not changed or not checks:
        return None
    tests = python_tests_for(changed, folder_paths)
    if tests:
        pytest_check = _check(checks, "tests", runs_pytest, takes_files=True)
        if pytest_check:
            return {"check": pytest_check["name"], "files": tests}
    if any(path.endswith(_TS_SUFFIXES) for path in changed):
        types = _check(checks, "types", runs_tsc)
        if types:
            return {"check": types["name"], "files": []}
    if any(path.endswith(_JS_TEST_SUFFIXES) for path in changed):
        js_tests = _check(checks, "js-tests", runs_npm_test, preset_is_enough=True)
        if js_tests:
            return {"check": js_tests["name"], "files": []}
    return None


def held_back(choice: Dict[str, Any], changed: Iterable[str], checks: Iterable[Dict[str, Any]], *, read_others_text: bool) -> str:
    """Why a check that would run by itself waits for the person's press instead, in words for the model, or "". Pure."""
    if read_others_text:
        return "this message read text written by someone else (a web page, an email, a shared document or a log), so running it needs their press"
    command = next((item.get("command") for item in checks or [] if item.get("name") == choice.get("check")), "")
    words = _words(command)
    if words and _program(words[0]) == "npm" and any(posixpath.basename(str(path)) == "package.json" for path in changed or []):
        return "this change edits package.json, which decides what that npm check runs"
    return ""


def ran_in(result: Any) -> str:
    """The check's own result (from "LOCAL CHECK ..." on) inside an Apply result when the check ran by itself, or "". Read only after the mark in an APPLIED result. Pure."""
    text = str(result or "")
    applied = text.find(" APPLIED:")
    mark = text.find(AUTO_RAN_MARK, applied) if applied >= 0 else -1
    head = text.find("LOCAL CHECK ", mark) if mark >= 0 else -1
    return text[head:] if head >= 0 else ""


def finished_in(result: Any) -> bool:
    """Whether an Apply result holds an automatic run that came back with a result, passed or failed. Pure."""
    return bool(_FINISHED_RE.match(ran_in(result)))


def with_runs(attempts: Optional[Iterable[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """The turn's receipts ({"purpose", "action_desc", "observation"}) with one run_local_check receipt added after each Apply whose check ran by itself, so that a pass, a failure and "a check
    ran" read the same as when the model called the check. Pure."""
    seen: List[Dict[str, Any]] = []
    for attempt in attempts or []:
        seen.append(attempt)
        if str(attempt.get("purpose") or "") != "Run propose_local_edits":
            continue
        ran = ran_in(attempt.get("observation"))
        if ran:
            seen.append({"purpose": "Run run_local_check", "action_desc": "run_local_check(automatic, after the Apply)", "observation": ran})
    return seen


def describe(choice: Dict[str, Any]) -> str:
    files = choice.get("files") or []
    return f"{choice['check']}" + (f" on {', '.join(files)}" if files else "")


def suggestion(choice: Dict[str, Any]) -> str:
    """The Apply result's line when the check does not run by itself: the exact call, so checking costs the model no thinking."""
    files = choice.get("files") or []
    call = f"run_local_check with check \"{choice['check']}\"" + (f" and files {files}" if files else "")
    return f" A check of theirs fits this change: call {call} now, before you answer, and fix what it finds."


def result_note(choice: Dict[str, Any], formatted: str, passed: bool) -> str:
    """The Apply result's line after the check ran by itself: its real result, and what to do with it."""
    head = f"\n\n{AUTO_RAN_MARK} ({describe(choice)}):\n{formatted}"
    if passed:
        return head + "\nIt passed: do not run the same check again for this change."
    return head + "\nIf it failed because of this change, fix that now with propose_local_edits before you answer. If the failure is not from this change, say so plainly in your answer."
