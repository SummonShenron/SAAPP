"""The check that runs (or is named) right after the person applies a change (backend/utils/after_edit_check.py, runner_jobs.create_job(after_edit=True), tool_agent_node _after_edit_check)."""
from datetime import datetime, timedelta, timezone

import pytest

from backend.services import agent_workflow as aw
from backend.services import local_edit_decisions as led
from backend.tests.fake_runner_db import FakeDB
from backend.tests.test_local_edit_decisions import _drive
from backend.tests.test_local_edits import _connect_folder, run_async
from backend.utils import after_edit_check as aec
from backend.utils import llm_turns
from backend.utils import runner_jobs as rj
from backend.utils import self_counters

PYTEST = {"name": "tests", "command": ".venv/Scripts/python.exe -m pytest -q -p no:cacheprovider {files}", "ready": True}
TYPES = {"name": "types", "command": "npx tsc -b", "ready": True}
JS = {"name": "js-tests", "command": "npm test", "ready": True}
FOLDER = ["app.py", "backend/utils/thing.py", "backend/tests/test_thing.py", "backend/tests/test_other.py", "backend/utils/other.py", "local/src/a.ts"]


# ---- which check fits ------------------------------------------------------------------------------------------------------------------------

def test_a_python_change_runs_only_its_own_tests_found_anywhere_in_the_folder():
    assert aec.pick(["backend/utils/thing.py"], [PYTEST, TYPES], FOLDER) == {"check": "tests", "files": ["backend/tests/test_thing.py"]}


def test_a_changed_test_file_is_run_itself_first():
    assert aec.pick(["backend/tests/test_other.py", "backend/utils/thing.py"], [PYTEST], FOLDER) == {"check": "tests", "files": ["backend/tests/test_other.py", "backend/tests/test_thing.py"]}


def test_a_python_change_with_no_test_of_its_own_never_runs_the_whole_suite():
    assert aec.pick(["app.py"], [PYTEST], FOLDER) is None


def test_the_python_check_must_take_files_and_be_pytest():
    whole = {"name": "tests", "command": "pytest -q", "ready": True}
    assert aec.pick(["backend/utils/thing.py"], [whole], FOLDER) is None
    assert aec.pick(["backend/utils/thing.py"], [{"name": "lint", "command": "ruff check {files}", "ready": True}], FOLDER) is None


def test_a_check_whose_program_is_missing_is_not_picked():
    assert aec.pick(["backend/utils/thing.py"], [{**PYTEST, "ready": False}], FOLDER) is None
    assert aec.pick(["local/src/a.ts"], [{**TYPES, "ready": False}], FOLDER) is None


def test_typescript_gets_the_type_check():
    assert aec.pick(["local/src/a.tsx"], [PYTEST, TYPES, JS], FOLDER) == {"check": "types", "files": []}


def test_a_javascript_test_change_gets_the_js_tests_when_there_is_no_type_check():
    assert aec.pick(["local/src/a.test.mjs"], [PYTEST, JS], FOLDER) == {"check": "js-tests", "files": []}
    assert aec.pick(["local/src/a.css"], [PYTEST, TYPES, JS], FOLDER) is None


def test_python_tests_win_over_the_type_check_when_both_changed():
    assert aec.pick(["local/src/a.ts", "backend/utils/thing.py"], [TYPES, PYTEST], FOLDER)["check"] == "tests"


def test_at_most_a_few_test_files():
    many = [f"m{i}.py" for i in range(10)]
    folder = [f"tests/test_m{i}.py" for i in range(10)]
    assert len(aec.pick(many, [PYTEST], folder)["files"]) == aec.MAX_TEST_FILES


def test_nothing_changed_or_no_checks_picks_nothing():
    assert aec.pick([], [PYTEST], FOLDER) is None and aec.pick(["backend/utils/thing.py"], [], FOLDER) is None


def test_the_suggestion_names_the_exact_call_and_the_result_says_what_to_do():
    line = aec.suggestion({"check": "tests", "files": ["backend/tests/test_thing.py"]})
    assert 'run_local_check with check "tests"' in line and "backend/tests/test_thing.py" in line and "before you answer" in line
    failed = aec.result_note({"check": "types", "files": []}, "LOCAL CHECK types FAILED (exit code 2, 3 s).", False)
    assert "RAN BY ITSELF" in failed and "FAILED" in failed and "fix that now" in failed
    assert "do not run the same check again" in aec.result_note({"check": "types", "files": []}, "LOCAL CHECK types PASSED", True)


# ---- the job: approved ahead only when the person turned it on -------------------------------------------------------------------------------

NOW = datetime.now(timezone.utc) - timedelta(minutes=1)
PID = "aaaa1111"
USER = "jack@example.com"


def _computer(db):
    code = rj.create_pairing(db, USER, "laptop", NOW)["code"]
    key = rj.authenticate(db, rj.exchange_pairing(db, code, NOW)["key"])
    rj.hello(db, key, {"version": "0.2.0", "launch": "service", "status": "", "projects": [{"id": PID, "name": "local-rag", "status": "ok", "checks": [PYTEST]}]}, NOW)
    return key


def test_an_after_edit_check_waits_for_run_until_the_setting_is_on():
    db = FakeDB()
    key = _computer(db)
    off = rj.create_job(db, USER, key["_id"], "tests", ["backend/tests/test_thing.py"], NOW, PID, after_edit=True)
    assert off["status"] == rj.AWAITING
    rj.cancel_job(db, USER, off["id"], NOW)
    assert rj.update_settings(db, USER, key["_id"], {"after_edit_auto": True})["after_edit_auto"] is True
    on = rj.create_job(db, USER, key["_id"], "tests", ["backend/tests/test_thing.py"], NOW + timedelta(seconds=1), PID, after_edit=True)
    assert on["status"] == rj.APPROVED
    assert rj.claim_next(db, key, NOW + timedelta(seconds=2))["check"] == "tests"


def test_the_setting_never_approves_a_check_the_model_asked_for():
    db = FakeDB()
    key = _computer(db)
    rj.update_settings(db, USER, key["_id"], {"after_edit_auto": True})
    assert rj.create_job(db, USER, key["_id"], "tests", [], NOW, PID)["status"] == rj.AWAITING


def test_the_setting_is_shown_and_only_a_real_true_counts():
    db = FakeDB()
    key = _computer(db)
    assert rj.runners_for(db, USER, NOW)[0]["settings"]["after_edit_auto"] is False
    rj.update_settings(db, USER, key["_id"], {"after_edit_auto": True})
    rj.update_settings(db, USER, key["_id"], {"read_only_auto": True})          # another change does not undo it
    assert rj.runners_for(db, USER, NOW)[0]["settings"]["after_edit_auto"] is True
    view = rj.connected_runner(db, USER, "", NOW)
    assert rj.settings_of(view)["after_edit_auto"] is True
    rj.update_settings(db, USER, key["_id"], {"after_edit_auto": "yes"})
    assert rj.runners_for(db, USER, NOW)[0]["settings"]["after_edit_auto"] is False


# ---- through the tool agent -------------------------------------------------------------------------------------------------------------------

def _runner(monkeypatch, auto, outcome=None):
    """A connected runner with a pytest check, the folder's file list, and a run that ends with `outcome`. Returns what was asked and counted."""
    asked = {"jobs": [], "counts": []}
    view = {"id": "r1", "name": "laptop", "root_name": "local-rag", "project_id": PID, "checks": [PYTEST], "settings": {"disabled": [], "fake_keys": True, "after_edit_auto": auto}}
    monkeypatch.setattr(aw.runner_jobs, "connected_runner", lambda *a, **k: view)
    monkeypatch.setattr(aw, "snapshot_paths", lambda *a, **k: ["src/app.py", "tests/test_app.py"])
    fake = FakeDB()
    monkeypatch.setattr(aw, "get_db", lambda: fake)

    def create_job(db, username, runner_id, check, files=None, now=None, project_id=None, after_edit=False):
        asked["jobs"].append({"check": check, "files": files, "after_edit": after_edit})
        return {"id": "j1", "check": check, "status": rj.APPROVED}

    async def wait_for_result(db, username, job_id, timeout=None, on_tick=None, poll=1.5):
        asked["timeout"] = timeout
        return outcome

    monkeypatch.setattr(aw.runner_jobs, "create_job", create_job)
    monkeypatch.setattr(aw.runner_jobs, "wait_for_result", wait_for_result)
    monkeypatch.setattr(self_counters, "record_turn_counts", lambda counts, *a, **k: asked["counts"].append(dict(counts)))
    return asked


FAILED_RUN = {"id": "j1", "check": "tests", "status": rj.DONE, "exit_code": 1, "duration": 2, "output_tail": "E   assert 'hello' == 'hi'"}
PASSED_RUN = {"id": "j1", "check": "tests", "status": rj.DONE, "exit_code": 0, "duration": 2, "output_tail": "1 passed"}


@run_async
async def test_with_the_setting_on_an_applied_change_runs_its_tests_and_the_failure_goes_back_in_the_same_turn(monkeypatch):
    _connect_folder()
    asked = _runner(monkeypatch, True, FAILED_RUN)
    seen = await _drive(monkeypatch, lambda pid: led.decide("jack", pid, "applied"), state_extra={"runner_cards": True})
    assert asked["jobs"] == [{"check": "tests", "files": ["tests/test_app.py"], "after_edit": True}] and asked["timeout"] == aec.WAIT_SECONDS
    assert "APPLIED" in seen["observation"] and "RAN BY ITSELF" in seen["observation"] and "FAILED" in seen["observation"] and "assert 'hello' == 'hi'" in seen["observation"]
    assert {"code_after_edit_check_run": 1, "code_after_edit_check_failed": 1} in asked["counts"]


@run_async
async def test_the_turn_records_the_files_the_person_applied_and_none_they_declined(monkeypatch):
    _connect_folder()
    _runner(monkeypatch, False)
    turn = llm_turns.begin("jack")
    await _drive(monkeypatch, lambda pid: led.decide("jack", pid, "declined"), state_extra={"runner_cards": True})
    assert turn.applied == []
    turn = llm_turns.begin("jack")
    await _drive(monkeypatch, lambda pid: led.decide("jack", pid, "applied"), state_extra={"runner_cards": True})
    assert turn.applied == ["src/app.py"]
    llm_turns.note_applied(["src/app.py", "a\nb.py", "", None])
    assert turn.applied == ["src/app.py", "a b.py"]
    llm_turns.note_applied([f"f{i}.py" for i in range(100)])
    assert len(turn.applied) == llm_turns.MAX_APPLIED_FILES


@run_async
async def test_a_pass_is_counted_as_a_run_not_a_failure(monkeypatch):
    _connect_folder()
    asked = _runner(monkeypatch, True, PASSED_RUN)
    seen = await _drive(monkeypatch, lambda pid: led.decide("jack", pid, "applied"), state_extra={"runner_cards": True})
    assert "PASSED" in seen["observation"] and {"code_after_edit_check_run": 1} in asked["counts"]
    assert not any("code_after_edit_check_failed" in c for c in asked["counts"])


@run_async
async def test_after_edit_check_uses_the_chosen_runner(monkeypatch):
    _connect_folder()
    _runner(monkeypatch, True, PASSED_RUN)
    picked = []
    view = {"id": "r2", "name": "desktop", "root_name": "local-rag", "project_id": PID, "checks": [PYTEST], "settings": {"disabled": [], "fake_keys": True, "after_edit_auto": True}}

    def chosen(db, username, root, now, runner_id=None):
        picked.append(runner_id)
        return view if runner_id == "r2" else None

    monkeypatch.setattr(aw.runner_jobs, "connected_runner", chosen)
    await _drive(monkeypatch, lambda pid: led.decide("jack", pid, "applied"), state_extra={"runner_cards": True, "runner_id": "r2"})
    assert picked and all(choice == "r2" for choice in picked)


@run_async
async def test_a_run_that_did_not_finish_is_not_counted_as_failed(monkeypatch):
    _connect_folder()
    asked = _runner(monkeypatch, True, {"id": "j1", "check": "tests", "status": rj.RUNNING})
    seen = await _drive(monkeypatch, lambda pid: led.decide("jack", pid, "applied"), state_extra={"runner_cards": True})
    assert "NOT FINISHED" in seen["observation"] and {"code_after_edit_check_run": 1} in asked["counts"]


@run_async
async def test_a_check_called_off_by_a_typed_message_is_never_reported_or_counted_as_a_run(monkeypatch):
    _connect_folder()
    asked = _runner(monkeypatch, True, {"id": "j1", "check": "tests", "status": rj.CANCELLED, rj.TYPED_INSTEAD: True})
    seen = await _drive(monkeypatch, lambda pid: led.decide("jack", pid, "applied"), state_extra={"runner_cards": True})
    assert "APPLIED" in seen["observation"] and "NOT RUN: the person sent a message instead" in seen["observation"]
    assert aec.AUTO_RAN_MARK not in seen["observation"] and not aec.ran_in(seen["observation"]) and not any("code_after_edit_check_run" in c for c in asked["counts"])


@run_async
async def test_with_the_setting_off_nothing_runs_and_the_result_names_the_check(monkeypatch):
    _connect_folder()
    asked = _runner(monkeypatch, False, FAILED_RUN)
    seen = await _drive(monkeypatch, lambda pid: led.decide("jack", pid, "applied"), state_extra={"runner_cards": True})
    assert asked["jobs"] == [] and 'run_local_check with check "tests"' in seen["observation"] and "tests/test_app.py" in seen["observation"]
    assert {"code_after_edit_check_suggested": 1} in asked["counts"]


@run_async
async def test_a_declined_change_runs_nothing(monkeypatch):
    _connect_folder()
    asked = _runner(monkeypatch, True, FAILED_RUN)
    seen = await _drive(monkeypatch, lambda pid: led.decide("jack", pid, "declined"), state_extra={"runner_cards": True})
    assert "DECLINED" in seen["observation"] and asked["jobs"] == [] and "run_local_check" not in seen["observation"].split("DECLINED", 1)[1]


@run_async
async def test_a_busy_runner_falls_back_to_naming_the_check(monkeypatch):
    _connect_folder()
    _runner(monkeypatch, True, FAILED_RUN)

    def busy(*a, **k):
        raise rj.RunnerError("busy", "A check is already waiting or running on that runner.")

    monkeypatch.setattr(aw.runner_jobs, "create_job", busy)
    seen = await _drive(monkeypatch, lambda pid: led.decide("jack", pid, "applied"), state_extra={"runner_cards": True})
    assert 'run_local_check with check "tests"' in seen["observation"] and "RAN BY ITSELF" not in seen["observation"]


@run_async
async def test_no_runner_adds_nothing_and_logs_no_failure(monkeypatch, caplog):
    _connect_folder()
    with caplog.at_level("WARNING", logger="SASS Logger"):
        seen = await _drive(monkeypatch, lambda pid: led.decide("jack", pid, "applied"))
    assert "APPLIED" in seen["observation"] and "run_local_check" not in seen["observation"] and "RAN BY ITSELF" not in seen["observation"]
    assert not any("could not pick a check" in record.getMessage() for record in caplog.records)


def test_a_stored_value_that_is_not_a_real_true_does_not_turn_it_on():
    assert rj.settings_of({"settings": {"after_edit_auto": "yes"}})["after_edit_auto"] is False
    assert rj.settings_of({"settings": {"after_edit_auto": True}})["after_edit_auto"] is True


def test_the_counters_are_known_keys():
    for key in ("code_after_edit_check_run", "code_after_edit_check_failed", "code_after_edit_check_suggested"):
        assert key in self_counters._PLAIN_KEYS


@run_async
async def test_a_finished_automatic_run_counts_as_the_turn_checking_its_work_and_an_unfinished_one_does_not(monkeypatch):
    from backend.utils import llm_turns

    _connect_folder()
    _runner(monkeypatch, True, FAILED_RUN)
    turn = llm_turns.begin()
    await _drive(monkeypatch, lambda pid: led.decide("jack", pid, "applied"), state_extra={"runner_cards": True})
    assert turn.tools.get("run_local_check", {}).get("calls") == 1


@run_async
async def test_an_unfinished_automatic_run_does_not_count_as_checking(monkeypatch):
    from backend.utils import llm_turns

    _connect_folder()
    asked = _runner(monkeypatch, True, {"id": "j1", "check": "tests", "status": rj.RUNNING})
    turn = llm_turns.begin()
    seen = await _drive(monkeypatch, lambda pid: led.decide("jack", pid, "applied"), state_extra={"runner_cards": True})
    assert asked["jobs"] and "NOT FINISHED" in seen["observation"]          # it did run the check, so the assertion below is not vacuous
    assert "run_local_check" not in turn.tools


# ---- a check is chosen by what it runs, never by a word in its command (2026-11-27 review) ------------------------------------------------------

def _named(name, command, ready=True):
    return {"name": name, "command": command, "ready": ready}


def test_a_deploy_script_is_never_picked_because_its_command_says_npm():
    deploy, e2e = _named("deploy", "npm run deploy"), _named("e2e", "npm run e2e")
    assert aec.pick(["src/a.test.js"], [deploy, e2e], []) is None
    assert aec.pick(["src/a.test.js"], [deploy, JS], []) == {"check": "js-tests", "files": []}          # listed after it, and still the one picked
    assert aec.pick(["src/a.test.js"], [_named("unit", "npm run test -- --watch=false")], []) == {"check": "unit", "files": []}
    assert aec.pick(["src/a.test.js"], [_named("unit", "C:/nodejs/npm.cmd test")], []) == {"check": "unit", "files": []}
    for command in ("npm run testing-deploy", "npm install test", "echo npm test", "cargo test", "make run test"):
        assert aec.pick(["src/a.test.js"], [_named("x", command)], []) is None, command
    assert aec.pick(["src/a.test.js"], [_named("js-tests", "npx vitest run")], []) == {"check": "js-tests", "files": []}      # their own check under the preset's name


def test_the_type_check_is_a_command_that_runs_tsc_whatever_it_is_called():
    assert aec.pick(["a.ts"], [_named("release", "python scripts/tscribe_release.py")], []) is None
    assert aec.pick(["a.ts"], [_named("release", "echo tsc")], []) is None
    assert aec.pick(["a.ts"], [_named("types", "npm run deploy")], []) is None                           # the name alone is not enough
    for command in ("npx tsc -b", "tsc --noEmit", "node_modules/.bin/tsc -b", '"C:\\a b\\node_modules\\.bin\\tsc.cmd" -b'):
        assert aec.pick(["a.ts"], [_named("ts", command)], []) == {"check": "ts", "files": []}, command
    both = [_named("other-tsc", "tsc -p other"), TYPES]
    assert aec.pick(["a.ts"], both, [])["check"] == "types"                                               # the preset first


def test_the_python_check_runs_pytest_by_program_or_module_and_prefers_the_preset():
    for command in ("pytest -q {files}", '"C:\\my app\\.venv\\Scripts\\python.exe" -m pytest -q {files}', ".venv/bin/pytest {files}"):
        assert aec.pick(["backend/utils/thing.py"], [_named("t", command)], FOLDER)["check"] == "t", command
    for command in ("python scripts/pytest_report_upload.py {files}", "echo pytest {files}"):
        assert aec.pick(["backend/utils/thing.py"], [_named("t", command)], FOLDER) is None, command
    assert aec.pick(["backend/utils/thing.py"], [_named("slow", "pytest --runslow {files}"), PYTEST], FOLDER)["check"] == "tests"


# ---- when an automatic run waits for the press ---------------------------------------------------------------------------------------------------

def test_a_run_waits_for_the_press_after_someone_elses_text_was_read():
    choice = {"check": "tests", "files": ["tests/test_app.py"]}
    assert "written by someone else" in aec.held_back(choice, ["src/app.py"], [PYTEST], read_others_text=True)
    assert aec.held_back(choice, ["src/app.py"], [PYTEST], read_others_text=False) == ""


def test_a_run_waits_when_the_change_edits_the_file_that_defines_an_npm_check():
    js = {"check": "js-tests", "files": []}
    assert "package.json" in aec.held_back(js, ["local/package.json", "src/a.test.js"], [JS], read_others_text=False)
    assert aec.held_back(js, ["src/a.test.js", "package.json.md"], [JS], read_others_text=False) == ""
    assert aec.held_back({"check": "types", "files": []}, ["package.json", "a.ts"], [TYPES], read_others_text=False) == ""      # npx tsc is not an npm script


def test_every_tool_that_reads_server_logs_or_incidents_counts_as_someone_elses_text():
    assert set(aw.ops_incidents.OPS_ACTIONS) <= aw._THIRD_PARTY_TEXT_TOOLS
    assert {"read_url", "web_search", "read_gmail_message", "read_drive_file", "search_library"} <= aw._THIRD_PARTY_TEXT_TOOLS
    assert not {"run_local_check", "run_local_command", "read_repo_file"} & aw._THIRD_PARTY_TEXT_TOOLS      # their own machine and project do not


@run_async
async def test_with_the_setting_on_nothing_runs_by_itself_after_someone_elses_text_was_read(monkeypatch):
    _connect_folder()
    asked = _runner(monkeypatch, True, PASSED_RUN)

    async def read_others(act, kwargs=None):
        return await act({"tool_action": "list_app_incidents", "args": {}})          # refused for a non-admin, but it counts the moment it is asked for

    seen = await _drive(monkeypatch, lambda pid: led.decide("jack", pid, "applied"), before=read_others, state_extra={"runner_cards": True})
    assert asked["jobs"] == [] and 'run_local_check with check "tests"' in seen["observation"] and "did not run by itself" in seen["observation"]
    assert "RAN BY ITSELF" not in seen["observation"] and {"code_after_edit_check_held": 1} in asked["counts"]


@run_async
async def test_reading_their_own_project_does_not_hold_the_run(monkeypatch):
    _connect_folder()
    asked = _runner(monkeypatch, True, PASSED_RUN)

    async def read_own(act, kwargs=None):
        return await act({"tool_action": "read_repo_file", "args": {"path": "src/app.py"}})

    await _drive(monkeypatch, lambda pid: led.decide("jack", pid, "applied"), before=read_own, state_extra={"runner_cards": True})
    assert [job["after_edit"] for job in asked["jobs"]] == [True] and not any("code_after_edit_check_held" in c for c in asked["counts"])


@run_async
async def test_output_from_their_own_machine_does_not_hold_the_run(monkeypatch):
    _connect_folder()
    asked = _runner(monkeypatch, True, PASSED_RUN)

    async def look(act, kwargs=None):
        return await act({"tool_action": "look_at_local_page", "args": {}})          # their own app's page: untrusted for a commit, but not someone else's text

    await _drive(monkeypatch, lambda pid: led.decide("jack", pid, "applied"), before=look, state_extra={"runner_cards": True})
    assert [job["after_edit"] for job in asked["jobs"]] == [True] and not any("code_after_edit_check_held" in c for c in asked["counts"])


@run_async
async def test_a_held_check_is_not_held_when_the_setting_is_off_it_is_just_named(monkeypatch):
    _connect_folder()
    asked = _runner(monkeypatch, False, PASSED_RUN)

    async def read_others(act, kwargs=None):
        return await act({"tool_action": "list_app_incidents", "args": {}})

    seen = await _drive(monkeypatch, lambda pid: led.decide("jack", pid, "applied"), before=read_others, state_extra={"runner_cards": True})
    assert "did not run by itself" not in seen["observation"] and {"code_after_edit_check_suggested": 1} in asked["counts"] and asked["jobs"] == []


# ---- the rest of the loop sees an automatic run -------------------------------------------------------------------------------------------------

def _applied(exit_code=0, status=None, name="tests"):
    """The propose_local_edits result as the loop gets it when the check ran by itself, built with the real formatter."""
    job = {"id": "j1", "check": name, "status": status or rj.DONE, "exit_code": exit_code, "duration": 2, "output_tail": "1 passed"}
    return "Proposed 1 edit. APPLIED: the person applied the edits." + aec.result_note({"check": name, "files": []}, rj.format_result(job), exit_code == 0 and status is None)


def _receipt(tool, observation):
    return {"purpose": f"Run {tool}", "action_desc": f"{tool}(...)", "observation": observation}


def test_an_automatic_run_is_read_only_from_an_applied_result_after_its_mark():
    assert aec.ran_in(_applied(0)).startswith("LOCAL CHECK tests PASSED") and aec.finished_in(_applied(1))
    assert aec.ran_in("DECLINED: no " + aec.AUTO_RAN_MARK + "\nLOCAL CHECK tests PASSED (exit code 0)") == ""          # not applied
    assert aec.ran_in("Proposed. APPLIED: done. LOCAL CHECK tests PASSED (exit code 0)") == ""                              # no mark: nothing ran by itself
    assert aec.ran_in(aec.AUTO_RAN_MARK + " LOCAL CHECK tests PASSED ... APPLIED: later") == ""                             # a mark before the APPLIED is not one
    assert aec.finished_in(_applied(0, status=rj.RUNNING)) is False and aec.ran_in(_applied(0, status=rj.RUNNING)) != ""
    assert aec.finished_in("Proposed. APPLIED: done.") is False and aec.ran_in(None) == ""


def test_a_receipt_for_the_run_is_added_after_its_apply_and_nowhere_else():
    plain, applied = _receipt("read_repo_file", _applied(0)), _receipt("propose_local_edits", _applied(0))
    assert aec.with_runs([plain]) == [plain]                                                                              # only an Apply can hold one
    seen = aec.with_runs([plain, applied, _receipt("find_file", "x")])
    assert [r["purpose"] for r in seen] == ["Run read_repo_file", "Run propose_local_edits", "Run run_local_check", "Run find_file"]
    assert seen[2]["observation"].startswith("LOCAL CHECK tests PASSED") and aec.with_runs(None) == []


def test_a_pass_that_ran_by_itself_backs_the_claim_and_a_failure_reads_as_failed():
    from backend.utils import claim_check, handback_check

    passed, failed = [_receipt("propose_local_edits", _applied(0))], [_receipt("propose_local_edits", _applied(1))]
    assert claim_check.evidence(passed) == {"tests": "passed"} and claim_check.unproven("The tests pass.", claim_check.evidence(passed)) == []
    assert claim_check.evidence(failed) == {"tests": "failed"} and "failed in this turn" in claim_check.note_for(["tests"], claim_check.evidence(failed))
    assert handback_check.check_ran(passed) and handback_check.check_ran(failed) and not handback_check.check_ran([_receipt("propose_local_edits", "APPLIED: x")])
    assert handback_check.last_check_failed(failed) is True and handback_check.last_check_failed(passed) is False
    assert handback_check.last_check_failed(failed + [_receipt("read_repo_file", "text")]) is False                        # it did something about it since


def test_a_run_of_the_check_called_types_is_a_type_check():
    from backend.utils import claim_check

    by_hand = rj.format_result({"check": "types", "status": rj.DONE, "exit_code": 0, "duration": 1})
    assert claim_check.evidence([_receipt("run_local_check", by_hand)]) == {"typecheck": "passed"}                          # it read as no run at all, even by hand
    assert claim_check.evidence([_receipt("propose_local_edits", _applied(0, name="types"))]) == {"typecheck": "passed"}
    assert claim_check.evidence([_receipt("run_local_check", by_hand.replace("types", "prototypes"))]) == {}


def test_the_rhythm_and_the_combo_count_an_automatic_run():
    from backend.utils.combo import Combo
    from backend.utils.loop_rhythm import LoopRhythm

    ran, not_ran = LoopRhythm(), LoopRhythm()
    ran.after_step([("propose_local_edits", _applied(1))], 1)
    ran.after_step([("read_repo_file", "x")], 2)
    not_ran.after_step([("propose_local_edits", "Proposed. APPLIED: done.")], 1)
    assert (ran.applies, ran.applies_checked) == (1, 1) and (not_ran.applies, not_ran.applies_checked) == (1, 0)
    unfinished = LoopRhythm()
    unfinished.after_step([("propose_local_edits", _applied(0, status=rj.RUNNING))], 1)
    assert unfinished.applies_checked == 0
    tools = {"propose_local_edits", "run_local_check"}
    for result, failed_new in ((_applied(1), True), (_applied(0), False), ("Proposed. APPLIED: done.", False)):
        combo = Combo(tools)
        earned = combo.after_step([{"name": "propose_local_edits"}], [result])
        assert earned["failed_new"] is failed_new and combo.failed_new == int(failed_new) and earned["grant"] == 4, result[:60]


# ---- through the native loop ---------------------------------------------------------------------------------------------------------------------

def _loop(applied_result, answer_texts, **kwargs):
    import asyncio

    from backend.services import native_loop
    from backend.tests.test_loop_rhythm import Reply, ScriptedLLM, call

    llm = ScriptedLLM([Reply([call("propose_local_edits", 1, summary="s", edits=[])])] + [Reply([], text) for text in answer_texts])

    async def act(decision):
        return applied_result

    out = asyncio.run(native_loop.run(llm=llm, tools=[{"name": n} for n in ("read_repo_file", "propose_local_edits", "run_local_check")], act=act, question="make the greeting friendlier", max_steps=12,
                                      after_apply_hint="NEXT: run the check now.", **kwargs))
    return llm, out


def test_after_a_pass_the_loop_neither_asks_for_the_check_again_nor_sends_a_true_claim_back():
    llm, out = _loop(_applied(0), ["I changed the greeting and the tests pass."])
    assert out["final_answer"] == "I changed the greeting and the tests pass." and len(llm.seen) == 2
    assert not any("NEXT:" in text or "CHECK YOUR CLAIM" in text for text in llm.seen[1])


def test_an_unfinished_automatic_run_still_gets_the_hint():
    llm, _ = _loop(_applied(0, status=rj.RUNNING), ["I changed the greeting."])
    assert any(text == "NEXT: run the check now." for text in llm.seen[1])


def test_after_a_failure_a_claim_of_a_pass_is_sent_back_and_so_is_an_answer_that_ignores_it():
    llm, out = _loop(_applied(1), ["Done, the tests pass.", "I changed the greeting.", "The test fails because of an old assertion."])
    assert not any("NEXT:" in text for text in llm.seen[1])
    assert any("CHECK YOUR CLAIM" in text for text in llm.seen[2])
    assert any("Your last check FAILED" in text for text in llm.seen[3]) and out["final_answer"] == "The test fails because of an old assertion."
