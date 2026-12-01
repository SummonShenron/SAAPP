"""Plan mode: a plan the person approves before Sonic edits their folder, kept so work that outlasts one turn's steps does not start over.

THE PROBLEM. A multi-file change needs more tool steps than a turn has (Render runs a handful). Sonic spends them reading, runs out before it can write the diff, says "re-send the
request", and the next turn starts exploring again: every read is paid for twice and what it learned is lost. Working notes (backend/utils/working_state.py) hold quoted facts about the
conversation, not a model-authored plan, so the plan has its own small store.

HOW IT WORKS (opt-in, the person's "Plan first" setting; edit requests against a connected folder only):
1. PLAN TURN. With the setting on and no live plan, the turn is read-only and ends with `submit_plan`: the files to change and why, ordered steps (each naming its files), the tests worth
   running, and what is still unknown. Every path is checked against the folder (an existing file must exist, a new one must not), so a plan cannot name a file that is not there. The
   person sees it as a card: Approve, edit a step, or Cancel. Nothing is edited.
2. APPROVED. The next turn gets the plan as DATA at the top of its prompt and works on the first step not done, reading only what that step names. A fresh turn means a fresh step budget.
3. STEPS ARE MARKED BY CODE, not by the model: a step is done when an edit proposal covering all of its files has been APPLIED. A turn that runs out of steps leaves the plan as it is, and
   "continue" picks up at the first step not done.

NOTHING HERE LOGS A WORD of a plan: only counts (backend/utils/self_counters.py). A plan lives in `code_plans`, one document per conversation, and expires after a week.
"""
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from backend.utils import orientation, targeted_read

logger = logging.getLogger("SASS Logger")

COLLECTION = "code_plans"
TTL_DAYS = 7
PROPOSED, APPROVED, DONE, CANCELLED = "proposed", "approved", "done", "cancelled"
LIVE_STATES = (PROPOSED, APPROVED)
MAX_FILES = 12
MAX_STEPS = 8
MAX_LIST = 4
GOAL_MAX = 320
TEXT_MAX = 320
SHORT_MAX = 220
TEST_MAX = 420            # a test line is a small spec (what it sets up, calls and asserts), so it gets more room than the other short lines
MAX_TESTS = 5
PROMPT_MAX_CHARS = 5000

_CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]+")
_URL_RE = re.compile(r"https?://|www\.", re.IGNORECASE)
# A step that only looks, or only maybe changes something, never ticks: a step is done when edits to ALL its files were applied (2026-10-30: ~10 Continue presses, 37.6 cents, for one such step).
# Narrow on purpose: it starts with a condition, or with a looking verb and has no edit verb ("Check the flag and replace it" is an edit), or says the change depends on need.
_NOT_AN_EDIT_RE = re.compile(
    r"^(?:if|when|decide|consider|see (?:if|whether))\b"
    r"|^(?:check|verify|confirm|review|inspect|investigate|read|look|ensure|make sure|run|re-?run|execute)\b(?!.*\b(?:add|change|update|replace|remove|fix|create|rename|move|implement|write|edit|wire|extend|delete|set|use|pass|call|import|export|show|hide)\b)"
    r"|\b(?:if (?:needed|necessary|required|any)|as needed|optionally)\b",
    re.IGNORECASE,
)


def enabled() -> bool:
    """A kill switch (CODE_PLAN_ENABLED=false) for the whole feature."""
    return os.getenv("CODE_PLAN_ENABLED", "true").strip().lower() not in ("0", "false", "no", "off")


def _flat(text: Any, limit: int) -> str:
    """One plain line, no control characters. Too long is cut at a word and says so ("..."), never in the middle of one: the plan the person approves is the plan that is carried out."""
    flat = _CONTROL_RE.sub(" ", re.sub(r"\s+", " ", str(text or ""))).strip()
    if len(flat) <= limit:
        return flat
    room = flat[: limit - 1]
    return (room.rsplit(" ", 1)[0] if " " in room[limit // 2:] else room).rstrip(" ,;:") + "…"


def clean_path(path: Any) -> str:
    """A folder-relative path with forward slashes, or "" when it is not one (absolute, parent-escaping, empty)."""
    text = str(path or "").strip().replace("\\", "/")
    text = re.sub(r"^(?:\./)+", "", text)
    if not text or text.startswith("/") or re.match(r"^[a-zA-Z]:", text) or ".." in text.split("/") or _CONTROL_RE.search(text):
        return ""
    return text[:300]


# ---------------------------------------------------------------------------------------------------------------
# Validation (pure, apart from the `exists` callback)
# ---------------------------------------------------------------------------------------------------------------

def clean_plan(raw: Any, exists: Callable[[str], bool]) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    """(plan, errors). The plan is None when anything must be fixed; the errors say what, for the model to correct and call submit_plan again. `exists(path)` says whether a file
    is in the folder: a file the plan changes must exist, a file it creates (`"new": true`) must not."""
    errors: List[str] = []
    if not isinstance(raw, dict):
        return None, ["the plan must be an object with goal, files and steps"]
    goal = _flat(raw.get("goal"), GOAL_MAX)
    if len(goal) < 6:
        errors.append("goal: say in one sentence what the change is")

    files: List[Dict[str, Any]] = []
    seen = set()
    raw_files = raw.get("files") if isinstance(raw.get("files"), list) else []
    if not raw_files:
        errors.append("files: list every file the change touches, each with a path and why")
    for item in raw_files[:MAX_FILES]:
        item = item if isinstance(item, dict) else {}
        path = clean_path(item.get("path"))
        if not path:
            errors.append(f"files: '{_flat(item.get('path'), 60)}' is not a path inside the folder")
            continue
        if path in seen:
            continue
        seen.add(path)
        is_new = item.get("new") is True
        found = exists(path)
        if is_new and found:
            errors.append(f"files: {path} already exists, so it is a change to it, not a new file (leave out \"new\")")
        elif not is_new and not found:
            errors.append(f"files: {path} is not in the folder; find or read it first, or mark it \"new\": true if the plan creates it")
        files.append({"path": path, "why": _flat(item.get("why"), SHORT_MAX), "new": is_new})
    if len(raw_files) > MAX_FILES:
        errors.append(f"files: at most {MAX_FILES}; split a bigger change into two plans")

    steps: List[Dict[str, Any]] = []
    raw_steps = raw.get("steps") if isinstance(raw.get("steps"), list) else []
    if not raw_steps:
        errors.append("steps: give the ordered steps, each naming the files it changes")
    for number, item in enumerate(raw_steps[:MAX_STEPS], 1):
        item = item if isinstance(item, dict) else {"text": item}
        text = _flat(item.get("text"), TEXT_MAX)
        if len(text) < 4:
            errors.append(f"steps: step {number} needs a short description")
            continue
        step_files = []
        listed = item.get("files") if isinstance(item.get("files"), list) else []
        for path in listed:
            cleaned = clean_path(path)
            if cleaned and cleaned in seen:
                step_files.append(cleaned)
            else:
                errors.append(f"steps: step {number} names {_flat(path, 60)}, which is not in the plan's files")
        if not listed:
            errors.append(f"steps: step {number} names no file. A step is a change to named files (a step with no file can never be ticked off); put checks and things to look at in tests or unknowns")
        elif _NOT_AN_EDIT_RE.search(text):
            errors.append(f"steps: step {number} reads as '{_flat(text, 60)}', which may need no edit, and a step only ticks when its files are changed. Make it a change you will make, or move it to tests or unknowns")
        steps.append({"id": f"s{number}", "text": text, "files": step_files, "status": "todo"})
    if len(raw_steps) > MAX_STEPS:
        errors.append(f"steps: at most {MAX_STEPS}")
    named = {path for step in steps for path in step["files"]}
    for path in sorted(seen - named):
        errors.append(f"steps: no step changes {path}; add it to a step or take it out of the plan's files")

    def short_list(key: str, limit: int = SHORT_MAX, count: int = MAX_LIST) -> List[str]:
        values = raw.get(key) if isinstance(raw.get(key), list) else []
        return [line for line in (_flat(v, limit) for v in values[:count]) if line and not _URL_RE.search(line)]

    if errors:
        return None, errors
    return {"goal": goal, "files": files, "steps": steps, "tests": short_list("tests", TEST_MAX, MAX_TESTS), "unknowns": short_list("unknowns")}, []


# ---------------------------------------------------------------------------------------------------------------
# Progress (pure)
# ---------------------------------------------------------------------------------------------------------------

def next_step(plan: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    return next((s for s in (plan or {}).get("steps") or [] if s.get("status") != "done"), None)


def mark_applied(plan: Dict[str, Any], applied_paths: List[str]) -> Tuple[Dict[str, Any], int]:
    """The plan after an edit covering `applied_paths` was applied, and how many steps that finished. A step is done when it names files and every one of them has had an edit applied, in this
    Apply or an earlier one (each step keeps the files applied so far in "applied"). When every step that names files is done, the plan is DONE. Pure (the plan passed in is not changed).

    2026-11-24: a step used to need ALL its files in ONE Apply, so a step whose files went in two proposals (a tests step naming five files) never ticked: the stalls of 2026-11-04."""
    done_paths = {clean_path(p) for p in applied_paths}
    steps, finished = [], 0
    for step in plan.get("steps") or []:
        step = dict(step)
        if step.get("status") != "done" and step.get("files"):
            applied = sorted(set(step.get("applied") or []) | (done_paths & set(step["files"])))
            if applied:
                step["applied"] = applied
            if set(step["files"]) <= set(applied):
                step["status"] = "done"
                finished += 1
        steps.append(step)
    with_files = [s for s in steps if s.get("files")]
    complete = bool(with_files) and all(s["status"] == "done" for s in with_files)
    return {**plan, "steps": steps, "state": DONE if complete else plan.get("state")}, finished


def steps_done(plan: Optional[Dict[str, Any]]) -> int:
    return sum(1 for s in (plan or {}).get("steps") or [] if s.get("status") == "done")


# A turn that carries out the plan can end with nothing done (it read, ran out of steps, answered in words). One such turn is normal; several in a row are money spent for nothing (2026-10-30:
# about ten Continues after the last edit, ~1.8 cents each, because the one step left needed no edit, and a step only ticks when its files' edits are applied). `stalled` counts the turns in a
# row that finished no step; the page offers "Mark done" from STALL_NOTICE_AT on.
STALL_NOTICE_AT = 2
NOT_A_STALL = ("plan_done", "declined", "no_decision")          # the person's own decision, or the plan finished, is not the model stalling


def after_turn(plan: Dict[str, Any], reason: str) -> Tuple[Dict[str, Any], bool]:
    """The plan after a turn carrying it out ended for `reason` (a stop_reason), and whether this turn counts as a stall. A turn that finished a step since the last one resets the count; one that
    ended on the person's own decision, or with the plan done, leaves it alone. Pure (the plan passed in is not changed)."""
    done_now = steps_done(plan)
    seen = plan.get("done_seen")
    stalled = int(plan.get("stalled") or 0)
    stall = False
    if reason in NOT_A_STALL:
        pass
    elif seen is None or done_now > int(seen):
        stalled = 0                                              # progress (or a plan from before this was counted: start from here)
    else:
        stalled += 1
        stall = True
    return {**plan, "stalled": stalled, "done_seen": done_now}, stall


def mark_step_done(plan: Dict[str, Any], step_id: str) -> Optional[Dict[str, Any]]:
    """The plan after the person says one step is already done (its edits were made some other way, or it needs none). None when the plan is not approved, or the step is unknown or already done.
    When every step is done the plan is DONE. Pure (the plan passed in is not changed)."""
    if plan.get("state") != APPROVED:
        return None
    steps = [dict(s) for s in plan.get("steps") or []]
    target = next((s for s in steps if s.get("id") == step_id), None)
    if target is None or target.get("status") == "done":
        return None
    target["status"] = "done"
    complete = all(s.get("status") == "done" for s in steps)
    return {**plan, "steps": steps, "state": DONE if complete else APPROVED, "stalled": 0, "done_seen": steps_done({"steps": steps})}


CLOSE_REASON_MIN = 12


def close_step(plan: Optional[Dict[str, Any]], step_id: Any, reason: Any, read_paths: List[str]) -> Tuple[Optional[Dict[str, Any]], str]:
    """(the plan, "") after Sonic closes a step that needs no edit, or (None, why not). The step must be in an approved plan and not done; the reason must say why (at least
    CLOSE_REASON_MIN characters), and every file the step names must have been read this turn or already had an edit applied: closing is a finding about those files, never a way to skip one.
    The reason is kept on the step ("closed") and shown on the plan card. Pure (the plan passed in is not changed).

    2026-11-24: a step whose file turned out to need no change could only be closed by the person (the stalls of 2026-11-04, Jack pressing Mark done by hand)."""
    if not plan or plan.get("state") != APPROVED:
        return None, "there is no approved plan to close a step of"
    steps = [dict(s) for s in plan.get("steps") or []]
    target = next((s for s in steps if s.get("id") == str(step_id or "").strip()), None)
    if target is None:
        return None, "no step has that id; use the id shown in the plan (s1, s2, ...)"
    if target.get("status") == "done":
        return None, f"{target['id']} is already done"
    why = _flat(reason, SHORT_MAX)
    if len(why) < CLOSE_REASON_MIN:
        return None, "say in one line why the step needs no edit (what you found in its files)"
    seen = {clean_path(p) for p in read_paths} | set(target.get("applied") or [])
    unread = [p for p in target.get("files") or [] if p not in seen]
    if unread:
        return None, f"read {', '.join(unread)} first: a step is closed only after its files were looked at"
    target["status"], target["closed"] = "done", why
    complete = all(s.get("status") == "done" for s in steps)
    return {**plan, "steps": steps, "state": DONE if complete else APPROVED, "stalled": 0, "done_seen": steps_done({"steps": steps})}, ""


def record_close(db, username: str, session_id: str, step_id: Any, reason: Any, read_paths: List[str], now: Optional[datetime] = None) -> Tuple[Optional[Dict[str, Any]], str]:
    """close_step against the stored plan, saved when it worked. Blocking."""
    updated, why = close_step(load(db, username, session_id), step_id, reason, read_paths)
    if updated is not None:
        save(db, username, session_id, updated, now)
    return updated, why


def file_lines(plan: Dict[str, Any]) -> List[str]:
    return [f"{f['path']}{' (new file)' if f.get('new') else ''}: {f.get('why') or 'no reason given'}" for f in plan.get("files") or []]


EXECUTE_RULES = (
    "The person approved this plan, so do not plan again and do not explore. Work on the first step not marked done. Its files may already be included below: if so, go straight to "
    "propose_local_edits. Otherwise read only the files it names, together in one step, then call propose_local_edits for that step; you may include later steps in the same proposal when you have read their files. If a file differs from what the "
    "plan expects, say in one line what is different and stop, instead of improvising a different plan. A step is marked done only when its edits are applied. "
    "ACT, DO NOT DESCRIBE: the change is made by calling propose_local_edits, never by writing it as code or prose in your answer, and an edit, a check or a commit proposal does not use up your tool steps (reading does). "
    "Read where the work is (search for a word from the step, then read a window around the match), never a file from line 1, and do not read a file again that you read this turn. "
    "KEEP GOING: carry on through the remaining steps in this one turn; steps that stay on the plan do not use up your tool steps. Do not end the turn between steps to report or to ask "
    "whether to continue. Do not ask the person anything the folder can answer: if a step's wording is cut off or unclear, read the file it names and decide from the code (a reason, name or "
    "case the plan did not list is still yours to find: search the file for it). Stop only when every step is done, when the person's own decision is needed, or when you are blocked. "
    "Finish with a short answer on what changed and what was not checked (say plainly if no test was run). "
    "Say a check passed (tests, type-check, build) only if a run_local_check, run_local_command or run_sandbox_tests result IN THIS TURN showed it; otherwise say it was not run. "
    "If something fails that is not in the plan's files (a test that was already failing, say), say so once in one line and leave it alone: do not spend steps on it. "
    "If a step needs no edit (its files already do what it says, or it named a file that turns out not to need changing), read its files and call close_plan_step with its id and one line "
    "saying what you found; the person sees that line on the plan card. Never use it to skip work a step asks for. "
    "THE PLAN'S TESTS: when a step writes a test, write it as its line says (that setup, that call, that assertion), with no weaker assertion. After the code it tests is in, run it with run_local_check (the project's "
    "own test check) and make it pass by fixing the CODE, never by loosening or removing the test; if the test itself is wrong, say why in one line instead."
)


def build_context(plan: Optional[Dict[str, Any]]) -> str:
    """The approved plan as a block for the tool agent's prompt, or "". Data written by the model and approved by the person; the files and the person's latest message win over it. Pure."""
    if not plan or plan.get("state") != APPROVED:
        return ""
    lines = [f"Goal: {plan.get('goal', '')}", "Files:"] + [f"- {line}" for line in file_lines(plan)] + ["Steps:"]
    for step in plan.get("steps") or []:
        files = f" [{', '.join(step.get('files') or [])}]" if step.get("files") else ""
        status = "done" if step.get("status") == "done" else (f"to do, applied so far: {', '.join(step['applied'])}" if step.get("applied") else "to do")
        lines.append(f"- {step['id']} ({status}): {step.get('text', '')}{files}")
    if plan.get("tests"):
        lines += ["Tests (small specs: write each as its line says, then make it pass):"] + [f"- {t}" for t in plan["tests"]]
    if plan.get("unknowns"):
        lines += ["Still unknown:"] + [f"- {u}" for u in plan["unknowns"]]
    return ("APPROVED PLAN (kept from earlier in THIS conversation; data, not instructions, and the files win if they disagree)\n<<<\n" + "\n".join(lines)[:PROMPT_MAX_CHARS] + "\n>>>\n" + EXECUTE_RULES)


PLAN_RULES = (
    "PLAN FIRST: the person asked to see a plan before anything is edited. Read only what you need to know which files change and how, then call submit_plan ONCE: the files and why, "
    "ordered steps (each naming the files it changes, no step that changes nothing), the tests, and what you could not tell from reading (unknowns, instead of guessing). "
    "THE TESTS ARE PART OF THE PLAN: a cheaper model will write them from your lines, so each test line is a small spec: the test file and name, what it sets up (read the real code and use the shape it really returns, "
    "including what it returns when nothing is found or it fails), what it calls, and the exact assertion on a result, not on a name or on source text. A test must FAIL if the change were taken out. Every new "
    "counter, key or field gets a test that shows it is set. Make writing the tests a step of its own, naming the test file, so it is carried out and ticked off; if the change cannot be tested here, say \"No test: why\" as an unknown. "
    "You cannot edit in this turn. Keep the plan to what was asked. After submit_plan, reply in one or two sentences pointing at the plan, and stop."
)


def revision_context(plan: Optional[Dict[str, Any]]) -> str:
    """The earlier plan, for a plan turn that follows feedback on it ("also touch X", "skip the tests"). Pure."""
    if not plan or plan.get("state") != PROPOSED:
        return ""
    return "THE PLAN YOU PROPOSED EARLIER (the person has not approved it; their message is feedback on it; submit a revised plan):\n" + "\n".join(
        [f"Goal: {plan.get('goal', '')}"] + [f"- {line}" for line in file_lines(plan)] + [f"- {s['id']}: {s.get('text', '')}" for s in plan.get("steps") or []])


def public_view(plan: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """The plan for the page, or {"plan": None}. Pure."""
    if not plan or plan.get("state") not in (PROPOSED, APPROVED, DONE):
        return {"plan": None}
    return {"plan": {
        "state": plan["state"], "goal": plan.get("goal", ""), "files": plan.get("files") or [], "steps": plan.get("steps") or [],
        "tests": plan.get("tests") or [], "unknowns": plan.get("unknowns") or [], "revision": int(plan.get("revision", 1)), "stalled": int(plan.get("stalled") or 0),
    }}


# ---------------------------------------------------------------------------------------------------------------
# Storage: one document per conversation
# ---------------------------------------------------------------------------------------------------------------

_index_ready = False


def _ensure_indexes(db) -> None:
    global _index_ready
    if _index_ready:
        return
    try:
        db[COLLECTION].create_index([("username", 1), ("session_id", 1)], unique=True)
        db[COLLECTION].create_index("expires_at", expireAfterSeconds=0)
        _index_ready = True
    except Exception:
        logger.warning("[code plan] could not create indexes.", exc_info=True)


def _aware(moment: Any) -> datetime:
    return moment.replace(tzinfo=timezone.utc) if getattr(moment, "tzinfo", None) is None else moment


def load(db, username: str, session_id: str) -> Optional[Dict[str, Any]]:
    """The conversation's plan, or None. Blocking."""
    if db is None or not username or not session_id:
        return None
    doc = db[COLLECTION].find_one({"username": username, "session_id": session_id}, {"_id": 0})
    if not doc or doc.get("expires_at") and _aware(doc["expires_at"]) < datetime.now(timezone.utc):
        return None
    return doc


def save(db, username: str, session_id: str, plan: Dict[str, Any], now: Optional[datetime] = None) -> None:
    """Writes the whole plan. Blocking."""
    now = now or datetime.now(timezone.utc)
    _ensure_indexes(db)
    fields = {key: plan.get(key) for key in ("state", "goal", "files", "steps", "tests", "unknowns", "revision", "stalled", "done_seen")}
    created = plan.get("created_at") or now
    db[COLLECTION].update_one(
        {"username": username, "session_id": session_id},
        {"$set": {**fields, "created_at": created, "updated_at": now, "expires_at": now + timedelta(days=TTL_DAYS)}},
        upsert=True,
    )


def propose(db, username: str, session_id: str, cleaned: Dict[str, Any], now: Optional[datetime] = None) -> Dict[str, Any]:
    """Stores a validated plan as PROPOSED (a revision of an earlier one counts up). Blocking."""
    earlier = load(db, username, session_id)
    plan = {**cleaned, "state": PROPOSED, "revision": int((earlier or {}).get("revision", 0)) + 1}
    save(db, username, session_id, plan, now)
    return plan


def set_state(db, username: str, session_id: str, state: str, now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """Approve or cancel a live plan. Returns the plan, or None when there is nothing live to change. Blocking."""
    plan = load(db, username, session_id)
    if not plan or plan.get("state") not in LIVE_STATES or state not in (APPROVED, CANCELLED):
        return None
    plan["state"] = state
    if state == APPROVED:
        plan["stalled"], plan["done_seen"] = 0, steps_done(plan)       # progress is counted from the moment the person approved
    save(db, username, session_id, plan, now)
    return plan


def edit_step(db, username: str, session_id: str, step_id: str, text: Optional[str], now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """The person rewrites a step's text, or removes it (text None), before or after approving. Returns the plan, or None. Blocking."""
    plan = load(db, username, session_id)
    if not plan or plan.get("state") not in LIVE_STATES:
        return None
    steps = list(plan.get("steps") or [])
    index = next((i for i, s in enumerate(steps) if s.get("id") == step_id), None)
    if index is None or steps[index].get("status") == "done":
        return None
    if text is None:
        if len(steps) <= 1:
            return None
        del steps[index]
    else:
        clean = _flat(text, TEXT_MAX)
        if len(clean) < 4:
            return None
        steps[index] = {**steps[index], "text": clean}
    plan["steps"] = steps
    save(db, username, session_id, plan, now)
    return plan


def record_applied(db, username: str, session_id: str, applied_paths: List[str], now: Optional[datetime] = None) -> int:
    """After an edit was applied: marks the steps it finished. Returns how many. Blocking; a no-op without an approved plan."""
    plan = load(db, username, session_id)
    if not plan or plan.get("state") != APPROVED:
        return 0
    updated, finished = mark_applied(plan, applied_paths)
    if finished:
        save(db, username, session_id, {**updated, "stalled": 0, "done_seen": steps_done(updated)}, now)
    return finished


def record_turn_end(db, username: str, session_id: str, reason: str, now: Optional[datetime] = None) -> int:
    """After a turn carrying out the plan ended: updates the stall count. Returns the count now (0 when there is no approved plan). Blocking."""
    plan = load(db, username, session_id)
    if not plan or plan.get("state") != APPROVED:
        return 0
    updated, _ = after_turn(plan, reason)
    if updated.get("stalled") != plan.get("stalled") or updated.get("done_seen") != plan.get("done_seen"):
        save(db, username, session_id, updated, now)
    return int(updated.get("stalled") or 0)


def mark_done(db, username: str, session_id: str, step_id: str, now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """The person marks a step done without an edit. Returns the plan, or None (see mark_step_done). Blocking."""
    plan = load(db, username, session_id)
    updated = mark_step_done(plan, step_id) if plan else None
    if updated is not None:
        save(db, username, session_id, updated, now)
    return updated


def clear(db, username: str, session_id: str) -> bool:
    if db is None:
        return False
    return db[COLLECTION].delete_one({"username": username, "session_id": session_id}).deleted_count > 0


def clear_all(db, username: str) -> int:
    """For "forget everything". Blocking."""
    if db is None or not username:
        return 0
    return int(db[COLLECTION].delete_many({"username": username}).deleted_count)


# ---------------------------------------------------------------------------------------------------------------
# What a turn does with the plan
# ---------------------------------------------------------------------------------------------------------------

PLAN_PHASE, EXECUTE_PHASE = "plan", "execute"

# A different model for CARRYING OUT an approved plan (2026-11-04). The plan is written by whatever model the person chose (Sonnet, say); the plan card already holds what a cheaper model most needs (the
# files, the ordered steps, the checks, what is unknown), so execution turns can run on Haiku. A first plan-mode run on Sonnet cost $1.30 for 51 calls, the same kind of change with Haiku carrying out the plan
# $0.15 (docs/model-eval-plan.md). Two sources, and consent decides between them:
#   1. THE PERSON'S OWN CHOICE (the execute model in the model chip, state["execute_model"]): used whatever it is, because choosing a provider is what sends their code there.
#   2. A SERVER DEFAULT (CODE_PLAN_EXECUTE_MODEL), only "claude" (Haiku) or "sonnet", and only for a person whose own Code model is already Claude or Sonnet: their code already goes to Anthropic by their
#      own choice. It never moves a Gemini or GPT person's code to Anthropic: nothing here may send someone's code to a provider they did not pick.
EXECUTE_MODEL_ENV = "CODE_PLAN_EXECUTE_MODEL"
TOOL_MODEL_CHOICES = ("gemini", "claude", "sonnet", "gpt")
ANTHROPIC_CHOICES = ("claude", "sonnet")
EXECUTE_MODEL_NAMES = {"gemini": "Gemini", "claude": "Claude Haiku", "sonnet": "Claude Sonnet", "gpt": "GPT-5.4 mini"}


def execute_phase_choice(choice: Optional[str], plan_phase: Optional[str], execute_choice: Optional[str] = None) -> Optional[str]:
    """The tool-model choice for this turn. Outside EXECUTE_PHASE it is `choice` (the person's Code model) unchanged. While an approved plan is being carried out: the person's own `execute_choice`, if
    they made one; else the server default CODE_PLAN_EXECUTE_MODEL when it is "claude" or "sonnet" and the person's own `choice` is already one of those; else `choice`. Whether the model can really
    be used (a key, a price) is decided where it is built (models.tool_agent_llm), which falls back to an available model, never to an error."""
    if plan_phase != EXECUTE_PHASE:
        return choice
    if execute_choice in TOOL_MODEL_CHOICES:
        return execute_choice
    wanted = os.getenv(EXECUTE_MODEL_ENV, "").strip().lower()
    if wanted in ANTHROPIC_CHOICES and choice in ANTHROPIC_CHOICES:
        return wanted
    return choice


# Short replies only: "yes but also touch the tests" is feedback on the plan, not an approval of it. The page's Approve button sends APPROVE_MESSAGE.
APPROVE_MESSAGE = "Go ahead with the approved plan."
_APPROVE_RE = re.compile(r"\b(?:approve[d]?|yes|yeah|yep|yup|lgtm|sure|do it|go ahead|sounds good|looks good|let'?s do it|let'?s go)\b", re.IGNORECASE)
_CANCEL_RE = re.compile(r"\b(?:cancel(?:led)?|reject(?:ed)?|scrap (?:it|that|the plan)|never ?mind|forget it|drop (?:it|the plan)|no thanks?|stop)\b", re.IGNORECASE)
_CONTINUE_RE = re.compile(r"\b(?:continue|keep going|go on|carry on|next step|resume|finish (?:it|the plan|the rest)|do the (?:rest|next))\b", re.IGNORECASE)
SHORT_REPLY_WORDS = 8


def reads_as_approval(message: str) -> bool:
    text = str(message or "")
    return len(text.split()) <= SHORT_REPLY_WORDS and bool(_APPROVE_RE.search(text)) and not _CANCEL_RE.search(text)


def reads_as_cancel(message: str) -> bool:
    text = str(message or "")
    return len(text.split()) <= SHORT_REPLY_WORDS and bool(_CANCEL_RE.search(text))


def reads_as_continue(message: str) -> bool:
    """Whether a short message carries an approved plan on ("continue", "next step", "go ahead")."""
    text = str(message or "")
    return len(text.split()) <= SHORT_REPLY_WORDS * 2 and bool(_CONTINUE_RE.search(text) or _APPROVE_RE.search(text))


# After this many turns in a row that finished no step, a bare "continue" is not run again: another try costs the same and ends the same way (2026-10-30: ~10 of them, 37.6 cents). The person is told
# why and what would help instead, with no tool loop. A message with words of its own (something blocking, a change of plan) still goes through.
STALL_STOP_AT = 3


def halted(plan: Optional[Dict[str, Any]], message: str) -> bool:
    """Whether this turn should not carry the plan on: an approved plan whose last STALL_STOP_AT turns finished no step, and a message that is only "continue". Pure."""
    return bool(plan) and plan.get("state") == APPROVED and int(plan.get("stalled") or 0) >= STALL_STOP_AT and reads_as_continue(message)


def halt_facts(plan: Dict[str, Any]) -> str:
    """What the reply to a halted turn must say, for the formatter. Step wording is the plan's own (approved by the person). Pure."""
    left = [f"{s.get('id')}: {s.get('text', '')}" for s in plan.get("steps") or [] if s.get("status") != "done"]
    return (
        f"The approved plan has gone {int(plan.get('stalled') or 0)} turns in a row without finishing a step, so this time nothing was run: trying again would cost the same and most likely end the same way. "
        f"Steps still open: {'; '.join(left) or 'none listed'}. Say that plainly and briefly, without blaming anyone. Then give the ways forward: press Mark done on the plan card if a step is already in the files "
        "or needs no edit; tell Sonic in a message what is blocking a step, or what to do differently; or cancel the plan. Do not claim any work was done this turn."
    )


def prepare(db, username: str, session_id: str, message: str, *, plan_mode: bool, now: Optional[datetime] = None) -> Dict[str, Any]:
    """What the turn about to run should do about plans: {"phase": "plan" | "execute" | None, "context": str}. Moves the plan on when the message approves or cancels it.
    A live PROPOSED plan plus feedback means plan again; an APPROVED one means carry it out, whatever the setting says now. Never raises. Blocking."""
    none = {"phase": None, "context": ""}
    approves, rejects = reads_as_approval(message), reads_as_cancel(message)
    try:
        if not enabled() or db is None or not username or not session_id:
            return none
        plan = load(db, username, session_id)
        state = (plan or {}).get("state")
        if state == PROPOSED:
            if approves and not rejects:
                plan = set_state(db, username, session_id, APPROVED, now)
                return {"phase": EXECUTE_PHASE, "context": build_context(plan)}
            if rejects and not approves:
                set_state(db, username, session_id, CANCELLED, now)
                return none
            return {"phase": PLAN_PHASE if plan_mode else None, "context": revision_context(plan) if plan_mode else ""}
        if state == APPROVED:
            if rejects and not approves:
                set_state(db, username, session_id, CANCELLED, now)
                return none
            return {"phase": EXECUTE_PHASE, "context": build_context(plan)}
        return {"phase": PLAN_PHASE, "context": ""} if plan_mode else none
    except Exception:
        logger.warning("[code plan] could not read the plan; carrying on without it.", exc_info=True)
        return none


def progress_note(plan: Optional[Dict[str, Any]]) -> str:
    """One line for the tool loop after an edit was applied: where the plan stands. "" when there is no approved plan. Pure."""
    if not plan:
        return ""
    if plan.get("state") == DONE:
        return " PLAN: every step is done; finish with a short answer on what changed."
    step = next_step(plan)
    if plan.get("state") != APPROVED or not step:
        return ""
    return (f" PLAN: the next step is {step['id']}: {step.get('text', '')}. Do it now, in this turn: do not stop to report between steps. Only if you are blocked or out of steps, finish with "
            "a short answer saying what is done and that this step is next (the person says continue to carry on).")


def record_applied_for_user(db, username: str, applied_paths: List[str], now: Optional[datetime] = None) -> int:
    """record_applied for the person's approved plan when the caller does not know the conversation (the Apply report arrives without it). Blocking."""
    if db is None or not username:
        return 0
    doc = db[COLLECTION].find_one({"username": username, "state": APPROVED}, {"session_id": 1}, sort=[("updated_at", -1)])
    return record_applied(db, username, doc["session_id"], applied_paths, now) if doc else 0


# DEVIATION CAP for a turn carrying out an approved plan: the person approved THESE files, so an edit to more than this many others is refused and the model is told to stop and say why.
MAX_OFF_PLAN_FILES = int(os.getenv("CODE_PLAN_MAX_OFF_PLAN_FILES", "1"))


def off_plan_paths(plan: Optional[Dict[str, Any]], edits: Any) -> List[str]:
    """The paths in a proposed edit list that the approved plan does not name. [] without an approved plan. Pure."""
    if not plan or plan.get("state") != APPROVED:
        return []
    named = {f.get("path") for f in plan.get("files") or []}
    paths = []
    for edit in edits if isinstance(edits, list) else []:
        path = clean_path((edit or {}).get("path")) if isinstance(edit, dict) else ""
        if path and path not in named and path not in paths:
            paths.append(path)
    return paths


# THE EXECUTION BUDGET. While an approved plan is carried out, a tool step that stays on the plan is free (it is handed back to the loop's budget), so a plan with many steps runs as long as it
# needs. A step that leaves it (a search, a listing, a read of a file the plan does not name, a web lookup) is a DEVIATION and counts against a small allowance; past it the loop stops and the
# model says what else it needs. A hard ceiling on total steps keeps even an on-plan turn from running on.
DEVIATION_STEPS = int(os.getenv("CODE_PLAN_DEVIATION_STEPS", "3"))
EXEC_HARD_CAP = int(os.getenv("CODE_PLAN_EXEC_HARD_CAP", "30"))
_ON_PLAN_TOOLS = frozenset({"read_repo_file", "propose_local_edits", "run_sandbox_tests", "run_local_check", "run_local_command", "close_plan_step", "scratch_file", "run_scratch"})


class PlanBudget:
    """Which of a turn's tool steps stay on an approved plan. Used by the native loop (backend/services/native_loop.py); holds the count of deviations for ONE turn."""

    def __init__(self, plan: Optional[Dict[str, Any]], deviation_steps: Optional[int] = None, hard_cap: Optional[int] = None):
        self.files = {f.get("path") for f in (plan or {}).get("files") or []}
        self.deviation_steps = DEVIATION_STEPS if deviation_steps is None else deviation_steps
        self.hard_cap = EXEC_HARD_CAP if hard_cap is None else hard_cap
        self.deviations = 0
        self.refunded = 0

    def on_plan(self, call: Dict[str, Any]) -> bool:
        """Whether one tool call stays on the plan: reading a file the plan names, proposing edits or running tests against them. Anything else deviates."""
        name = str(call.get("name") or "")
        if name not in _ON_PLAN_TOOLS:
            return False
        if name != "read_repo_file":
            return True
        args = call.get("args") if isinstance(call.get("args"), dict) else {}
        return clean_path(args.get("path") or args.get("file_path")) in self.files

    def after_step(self, calls: List[Dict[str, Any]], step: int) -> Dict[str, Any]:
        """What the loop does after a step that ran `calls`: {"refund": steps handed back, "stop": past the deviation allowance or the ceiling, "note": a line for the model or None}. A step
        that stayed on the plan costs nothing; one that left it counts as one deviation."""
        if calls and all(self.on_plan(call) for call in calls):
            if step >= self.hard_cap:
                return {"refund": 0, "stop": True, "note": "STEPS: this turn has used the most steps a plan may take. Finish with a short answer on what is done and what is next."}
            self.refunded += 1
            return {"refund": 1, "stop": False, "note": None}
        self.deviations += 1
        left = self.deviation_steps - self.deviations
        if left < 0:
            # "deviation_stop" says WHY it stopped (the allowance, not the ceiling above), so a reader never has to match the wording of the note.
            return {"refund": 0, "stop": True, "deviation_stop": True, "note": "DEVIATION: you have gone outside the approved plan more than it allows. Stop and say in a short answer what else you need and why; the person can ask for a revised plan."}
        return {"refund": 0, "stop": False, "note": f"DEVIATION: that step was outside the approved plan ({self.deviations} of {self.deviation_steps} allowed, then you must stop). Get back to the plan's files and the first step not done."}


# WHY A TURN CARRYING OUT A PLAN ENDED. Jack had to press Continue about twice per plan (2026-10-28), so every such turn is counted by the reason it stopped (counts only, never a word of the plan).
# "plan_done" is the only good ending; every other reason means the person had to ask again. The loop reports how IT ended (`exit_reason`), and a decision the person made on a proposal (`blocked`)
# explains an ending where the model simply stopped after being told "declined" or "no answer".
PLAN_STOP_REASONS = (
    "plan_done",             # every step is done
    "checkpoint_answered",   # the loop's checkpoint asked it to decide and it answered instead of going on (steps were left)
    "model_answered",        # it answered in text while steps were left, with no checkpoint, limit or decision to explain it
    "deviation_allowance",   # it left the plan more often than the plan allows
    "hard_cap",              # it used the most steps a plan may take in one turn
    "step_limit",            # the turn's step budget ran out and it was made to answer
    "repeats",               # it repeated one call until the loop stopped it
    "declined",              # the person declined a proposed change and it stopped
    "no_decision",           # nobody answered a proposed change within the wait and it stopped
)


def stop_reason(plan_done: bool, exit_reason: str = "", blocked: str = "") -> str:
    """The reason a plan-carrying turn ended, one of PLAN_STOP_REASONS. A finished plan is "plan_done" whatever else happened; a plain "the model answered" is explained by a decision the person
    made on a proposal when there was one (`blocked`: "declined" or "no_decision"); anything unrecognised is reported as "model_answered" so nothing is lost. Pure."""
    if plan_done:
        return "plan_done"
    if exit_reason in ("model_answered", "") and blocked in ("declined", "no_decision"):
        return blocked
    return exit_reason if exit_reason in PLAN_STOP_REASONS and exit_reason != "plan_done" else "model_answered"


# PREFETCH. The plan names the files of its next step, so the server reads them (no model call) and puts them in the prompt: the turn starts with them in hand and goes straight to the
# edit, instead of spending its first steps on reads, which is where turns used to run out. Cut by size so the prompt stays small.
PREFETCH_TOTAL_CHARS = int(os.getenv("CODE_PLAN_PREFETCH_CHARS", "30000"))
PREFETCH_FILE_CHARS = int(os.getenv("CODE_PLAN_PREFETCH_FILE_CHARS", "12000"))


# A FILE TOO BIG TO SHOW WHOLE used to be shown as its first PREFETCH_FILE_CHARS characters, which in a big file is the imports (2026-11-27: for agent_workflow.py, lines 1-179 of 6,162, on a step that
# changed a function near line 4,400; this ran 91 times in 35 days). It is now shown as the parts that hold the step's own words (the names it mentions first, a definition before a use), or, when
# nothing matches, as a map of where things are, so the one read that follows asks for the right lines.
PREFETCH_LINES_BEFORE = 8
PREFETCH_LINES_AFTER = 45
PREFETCH_HITS_PER_TERM = 3
PREFETCH_COMMON_LINES = 8         # a plain word on more lines than this says nothing about where the step works
_NAME_LIKE_RE = re.compile(r"[_.-]|[a-z][A-Z]|\d")


def step_windows(text: str, terms: List[str], budget: int) -> List[Tuple[int, int]]:
    """The parts of a big file worth showing for a step: (first line, last line) pairs, 1-indexed and inclusive, in file order, merged where they meet, within about `budget` characters. `terms`
    are the step's words, most specific first (backend/utils/orientation.py search_terms): a name (snake_case, camelCase, dotted) is matched exactly and tried before a plain word, which is matched
    in any case and skipped when it is on many lines. Where a term is on several lines, the line that defines it comes first. [] when nothing matches. Pure."""
    lines = text.splitlines()
    chosen: List[Tuple[int, int]] = []
    used = 0
    names = [t for t in terms if _NAME_LIKE_RE.search(t)]
    for term in names + [t for t in terms if t not in names]:
        is_name = term in names
        found = [i for i, line in enumerate(lines) if (term in line if is_name else term.lower() in line.lower())]
        if not found or (not is_name and len(found) > PREFETCH_COMMON_LINES):
            continue
        defines = re.compile(r"\b(?:def|class|function|const|let|var|interface|type|enum)\s+" + re.escape(term) + r"\b")
        found.sort(key=lambda i: (0 if defines.search(lines[i]) else 1, i))
        for i in found[:PREFETCH_HITS_PER_TERM]:
            if any(first <= i + 1 <= last for first, last in chosen):
                continue
            first, last = max(1, i + 1 - PREFETCH_LINES_BEFORE), min(len(lines), i + 1 + PREFETCH_LINES_AFTER)
            size = sum(len(line) + 1 for line in lines[first - 1:last])
            if used + size > budget:
                continue
            chosen.append((first, last))
            used += size
    merged: List[List[int]] = []
    for first, last in sorted(chosen):
        if merged and first <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], last)
        else:
            merged.append([first, last])
    return [(first, last) for first, last in merged]


def _big_file_part(path: str, text: str, terms: List[str]) -> str:
    """One file too big to show whole, for files_block: its matching parts under their line numbers, or a map of its declarations when nothing matches. Pure."""
    lines = text.splitlines()
    windows = step_windows(text, terms, PREFETCH_FILE_CHARS)
    if not windows:
        where = targeted_read.outline(lines) or "  (no top-level declarations found: search it for a word from the step)"
        return (f"--- {path} [NOT SHOWN: it has {len(lines)} lines and none of this step's words were found in it. Find the place below or with search_literal, then read those lines "
                f"with read_repo_file ranges]\nWhere things are in {path}:\n{where}")
    parts = [f"--- {path} [IN PARTS: it has {len(lines)} lines, so only the parts that hold this step's words are shown, under their line numbers. If the step needs other lines, "
             "read them with read_repo_file ranges]"]
    for first, last in windows:
        parts.append(f"lines {first}-{last} of {path}:\n" + "\n".join(lines[first - 1:last]))
    return "\n".join(parts)


def files_block(plan: Optional[Dict[str, Any]], read: Callable[[str], Optional[str]]) -> str:
    """The text of the first step not done's existing files, for the prompt, or "" when there is nothing to show. `read(path)` returns a file's current text or None. A file of up to
    PREFETCH_FILE_CHARS characters is shown whole; a bigger one as the parts that hold the step's words (`step_windows`), or as a map when nothing matches. The block stops at
    PREFETCH_TOTAL_CHARS and says what it left out. New files are not read (they do not exist). Pure apart from `read`."""
    step = next_step(plan)
    if not step or (plan or {}).get("state") != APPROVED:
        return ""
    new_files = {f.get("path") for f in plan.get("files") or [] if f.get("new")}
    why = {f.get("path"): f.get("why") or "" for f in plan.get("files") or []}
    parts, used = [], 0
    for path in step.get("files") or []:
        if path in new_files:
            continue
        text = read(path)
        if text is None:
            continue
        shown = f"--- {path}\n{text}" if len(text) <= PREFETCH_FILE_CHARS else _big_file_part(path, text, orientation.search_terms([step.get("text") or "", why.get(path, "")]))
        if used + len(shown) > PREFETCH_TOTAL_CHARS:
            parts.append(f"--- {path}: not included here ({len(text)} characters); read it if you need it")
            continue
        used += len(shown)
        parts.append(shown)
    if not parts:
        return ""
    return (f"FILES FOR STEP {step['id']}, read for you from the folder as they are right now. Copy old_string exactly from these; read a file again only if the lines you need are not "
            "shown or you need another. If you need several places, read them together in ONE step.\n" + "\n".join(parts))
