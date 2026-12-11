"""The Background tasks card's list (backend/utils/runner_jobs.py background_tasks, GET /api/runner/background): what is running on the person's computers because Sonic or they started it."""
import pathlib

from backend.tests.fake_runner_db import FakeDB
from backend.tests.test_runner_look_jobs import NOW, USER, later, run_job, setup_runner, started_session
from backend.utils import runner_jobs as rj

ROOT = pathlib.Path(__file__).resolve().parents[2]


def test_a_running_server_is_listed_with_what_stop_needs_and_goes_when_it_is_stopped():
    db = FakeDB()
    key, runner_id, project_id = setup_runner(db)
    assert rj.background_tasks(db, USER, NOW) == {"servers": [], "commands": [], "waiting": []}
    started_session(db, key, runner_id, project_id)
    listed = rj.background_tasks(db, USER, later(seconds=5))["servers"]
    assert listed == [{"runner_id": runner_id, "runner_name": "laptop", "project_id": project_id, "project_name": "myapp", "name": "dev", "port": 5173, "exposed": False, "connected": True}]
    stop = rj.stop_server_job(db, USER, runner_id, project_id, later(seconds=10), "dev")
    run_job(db, key, stop, {"exit_code": 0, "output_tail": "Stopped.", "server": {"status": "stopped", "name": "dev"}}, later(seconds=11))
    assert rj.background_tasks(db, USER, later(seconds=12))["servers"] == []


def test_a_server_nobody_has_used_for_half_an_hour_is_no_longer_listed_because_the_runner_stops_it_then_too():
    db = FakeDB()
    key, runner_id, project_id = setup_runner(db)
    started_session(db, key, runner_id, project_id)
    assert len(rj.background_tasks(db, USER, later(minutes=rj.SESSION_IDLE_MINUTES - 1))["servers"]) == 1
    assert rj.background_tasks(db, USER, later(minutes=rj.SESSION_IDLE_MINUTES + 1))["servers"] == []


def test_a_server_whose_runner_stopped_answering_is_still_listed_and_says_so():
    db = FakeDB()
    key, runner_id, project_id = setup_runner(db)
    started_session(db, key, runner_id, project_id)
    listed = rj.background_tasks(db, USER, later(minutes=rj.RUNNER_ALIVE_SECONDS // 60 + 3))["servers"]
    assert len(listed) == 1 and listed[0]["connected"] is False


def test_only_the_persons_own_servers_and_commands_are_listed():
    db = FakeDB()
    key, runner_id, project_id = setup_runner(db)
    started_session(db, key, runner_id, project_id)
    job = rj.create_job(db, USER, runner_id, "tests", None, later(seconds=1))
    assert rj.approve_job(db, USER, job["id"], later(seconds=2)) and rj.claim_next(db, key, later(seconds=3))["job_id"] == job["id"]
    assert len(rj.background_tasks(db, USER, later(seconds=5))["commands"]) == 1
    assert rj.background_tasks(db, "someone@else.com", later(seconds=5)) == {"servers": [], "commands": [], "waiting": []}


def test_no_more_than_ten_running_commands_are_listed():
    db = FakeDB()
    key, runner_id, project_id = setup_runner(db)
    for n in range(rj.MAX_BACKGROUND_COMMANDS + 3):
        db[rj.JOBS].insert_one({"_id": f"job{n}", "username": USER, "runner_id": runner_id, "project_id": project_id, "project_name": "myapp", "kind": "command", "check": "command",
                                "command_shown": f"sleep {n}", "status": rj.RUNNING, "started_at": later(seconds=n), "last_heartbeat": later(seconds=n)})
    assert len(rj.background_tasks(db, USER, later(seconds=20))["commands"]) == rj.MAX_BACKGROUND_COMMANDS


def test_a_running_check_is_listed_and_one_that_is_waiting_for_a_card_or_finished_is_not():
    db = FakeDB()
    key, runner_id, project_id = setup_runner(db)
    job = rj.create_job(db, USER, runner_id, "tests", None, NOW)
    assert rj.background_tasks(db, USER, later(seconds=1))["commands"] == [], "waiting for a press is not a process"
    assert rj.approve_job(db, USER, job["id"], later(seconds=2))
    claimed = rj.claim_next(db, key, later(seconds=3))
    assert claimed["job_id"] == job["id"]
    listed = rj.background_tasks(db, USER, later(seconds=4))["commands"]
    assert len(listed) == 1 and listed[0]["job_id"] == job["id"] and listed[0]["kind"] == "check" and listed[0]["label"] == "pytest" and listed[0]["cancelling"] is False
    rj.cancel_job(db, USER, job["id"], later(seconds=5))
    assert rj.background_tasks(db, USER, later(seconds=6))["commands"][0]["cancelling"] is True
    rj.complete_job(db, key, job["id"], {"exit_code": 0}, later(seconds=7))
    assert rj.background_tasks(db, USER, later(seconds=8))["commands"] == []


def test_a_look_or_a_server_start_is_not_listed_as_a_command():
    db = FakeDB()
    key, runner_id, project_id = setup_runner(db)
    job, _ = rj.start_server_job(db, USER, runner_id, "dev", project_id, NOW)
    assert rj.approve_job(db, USER, job["id"], later(seconds=1)) and rj.claim_next(db, key, later(seconds=2))["job_id"] == job["id"]          # running: starting up
    assert rj.background_tasks(db, USER, later(seconds=3))["commands"] == []


def test_the_endpoint_is_for_signed_in_members_and_calls_the_same_list():
    source = (ROOT / "app.py").read_text(encoding="utf-8")
    endpoint = source[source.index('@app.get("/api/runner/background")'):][:700]
    assert "Depends(get_member_user)" in endpoint and "_runner_person(current_user)" in endpoint and "runner_jobs.background_tasks, _runner_db_or_503(), username" in endpoint


def test_a_command_whose_runner_stopped_answering_mid_run_is_not_listed_as_running_any_more():
    db = FakeDB()
    key, runner_id, project_id = setup_runner(db)
    job = rj.create_job(db, USER, runner_id, "tests", None, NOW)
    assert rj.approve_job(db, USER, job["id"], later(seconds=1)) and rj.claim_next(db, key, later(seconds=2))["job_id"] == job["id"]
    assert len(rj.background_tasks(db, USER, later(seconds=10))["commands"]) == 1
    assert rj.background_tasks(db, USER, later(seconds=rj.RUN_SILENCE_SECONDS + 10))["commands"] == []


def test_a_card_still_waiting_for_the_persons_run_is_listed_until_it_is_pressed_or_cancelled():
    db = FakeDB()
    key, runner_id, project_id = setup_runner(db)
    check = rj.create_job(db, USER, runner_id, "tests", None, NOW)
    # Sonic can ask for two things in one breath, and both cards then wait at once (the busy check runs before either is stored): store the second the way start_server_job does.
    db[rj.JOBS].insert_one({"_id": "serve2", "username": USER, "runner_id": runner_id, "project_id": project_id, "project_name": "myapp", "kind": rj.KIND_SERVE, "check": "dev",
                            "command_shown": "npm run dev", "status": rj.AWAITING, "created_at": later(seconds=1), "expires_at": later(minutes=10)})
    server = {"id": "serve2"}
    waiting = rj.background_tasks(db, USER, later(seconds=2))["waiting"]
    assert [w["job_id"] for w in waiting] == [check["id"], server["id"]]
    assert waiting[1]["kind"] == "serve" and waiting[1]["label"] == "Start npm run dev" and waiting[1]["project_name"] == "myapp"
    assert waiting[0]["label"] == "pytest" and waiting[0]["kind"] == "check"
    assert rj.background_tasks(db, "someone@else.com", later(seconds=2))["waiting"] == [], "another person never sees these"
    assert rj.background_tasks(db, USER, later(seconds=2))["servers"] == [] and rj.background_tasks(db, USER, later(seconds=2))["commands"] == []
    assert rj.approve_job(db, USER, server["id"], later(seconds=3))
    rj.cancel_job(db, USER, check["id"], later(seconds=4))
    assert rj.background_tasks(db, USER, later(seconds=5))["waiting"] == []
    assert rj.background_tasks(db, "someone@else.com", later(seconds=5))["waiting"] == []


def test_a_card_nobody_pressed_in_time_is_no_longer_listed_as_waiting():
    db = FakeDB()
    _, runner_id, project_id = setup_runner(db)
    rj.start_server_job(db, USER, runner_id, "dev", project_id, NOW)
    assert len(rj.background_tasks(db, USER, later(seconds=5))["waiting"]) == 1
    assert rj.background_tasks(db, USER, later(hours=3))["waiting"] == []


def test_a_waiting_look_or_request_for_files_is_not_listed_as_something_that_would_run():
    db = FakeDB()
    _, runner_id, project_id = setup_runner(db)
    for n, kind in enumerate(("look", "stop", "http", "files")):
        db[rj.JOBS].insert_one({"_id": f"other{n}", "username": USER, "runner_id": runner_id, "project_id": project_id, "project_name": "myapp", "kind": kind, "check": kind,
                                "status": rj.AWAITING, "created_at": later(seconds=n), "expires_at": later(minutes=10)})
    assert rj.background_tasks(db, USER, later(seconds=10))["waiting"] == []


def test_no_more_than_ten_waiting_cards_are_listed():
    db = FakeDB()
    _, runner_id, project_id = setup_runner(db)
    for n in range(rj.MAX_BACKGROUND_COMMANDS + 3):
        db[rj.JOBS].insert_one({"_id": f"w{n}", "username": USER, "runner_id": runner_id, "project_id": project_id, "project_name": "myapp", "kind": "command", "check": "command",
                                "command_shown": f"echo {n}", "status": rj.AWAITING, "created_at": later(seconds=n), "expires_at": later(minutes=10)})
    assert len(rj.background_tasks(db, USER, later(seconds=20))["waiting"]) == rj.MAX_BACKGROUND_COMMANDS
