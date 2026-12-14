"""The Changes panel's reads (backend/utils/branch_changes.py): the lines it writes, run for real through the runner's own code on a throwaway repository, and the rule that its jobs stay out of the
way of everything the person or Sonic asked to have run."""
import json
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from backend.tests.fake_runner_db import FakeDB
from backend.utils import branch_changes as bc
from backend.utils import runner_commands, runner_jobs as rj

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "runner" / "src"))
from saapp_runner import shell  # noqa: E402

NOW = datetime.now(timezone.utc) - timedelta(days=1)
PID = "aaaa1111"
USER = "jack@example.com"


def computer(db, **settings):
    code = rj.create_pairing(db, USER, "laptop", NOW)["code"]
    key = rj.authenticate(db, rj.exchange_pairing(db, code, NOW)["key"])
    rj.hello(db, key, {"version": "0.2.7", "launch": "service", "status": "", "projects": [
        {"id": PID, "name": "local-rag", "status": "ok", "checks": [{"name": "tests", "command": "pytest -q", "ready": True}]}]}, NOW)
    return key


def read(db, key, **kwargs):
    return bc.start(db, USER, key["_id"], PID, kwargs.pop("base", "main"), now=NOW, **kwargs)


# ---- the lines ----------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("base", bc.BASES)
def test_the_lines_only_read(base):
    for line in (bc.summary_line(base), bc.file_line(base, "src/app.py"), bc.file_line(base, "src/app.py", new=True)):
        assert runner_commands.classify(line).klass == "read", line
        assert base in line or line.startswith("cat ")


@pytest.mark.parametrize("path", ["old name.txt", "it's here.md", "café.md", "app/[id]/page.tsx", "a;b|c&d.txt", "-", "x>y", "sub/.hidden"])
def test_a_name_stays_one_word_or_is_refused_and_never_becomes_a_second_command(path):
    for new in (False, True):
        try:
            line = bc.file_line("main", path, new)
        except rj.RunnerError as problem:
            assert problem.code == "bad_files"
            continue
        commands = runner_commands.classify(line).commands()
        assert len(commands) == 1 and commands[0].argv[-1] == path and commands[0].redirect is None


def test_ordinary_names_with_spaces_apostrophes_and_brackets_can_be_shown():
    for path in ("old name.txt", "it's here.md", "app/[id]/page.tsx"):
        assert bc.file_line("main", path)


@pytest.mark.parametrize("path", ["../secrets.txt", "/etc/passwd", "C:/Windows/x", "-rf", "", "a\nb", None])
def test_a_path_outside_the_project_or_an_option_is_refused(path):
    with pytest.raises(rj.RunnerError) as error:
        bc.file_line("main", path)
    assert error.value.code == "bad_files"


def test_a_secret_file_is_not_read():
    with pytest.raises(rj.RunnerError):
        bc.file_line("main", ".env", new=True)


@pytest.mark.parametrize("base", ["develop", "HEAD~5", "main ; git log", "main; rm -rf .", ""])          # most of these would make a line that only reads, so nothing later would stop them
def test_only_main_or_master_is_compared_with(base):
    db = FakeDB()
    key = computer(db)
    with pytest.raises(rj.RunnerError) as error:
        read(db, key, base=base)
    assert error.value.code == "bad_command" and not db[rj.JOBS].docs


# ---- the jobs -----------------------------------------------------------------------------------------------------------------------------------

def test_a_read_starts_at_once_and_the_runner_is_handed_the_line():
    db = FakeDB()
    key = computer(db)
    job = read(db, key)
    assert job["status"] == rj.APPROVED and job["command_class"] == "read" and job["auto_approved"] is True
    claimed = rj.claim_next(db, key, NOW + timedelta(seconds=1))
    assert claimed["line"] == job["command_shown"] and claimed["class"] == "read" and claimed["job_id"] == job["id"]
    assert rj.get_job(db, USER, job["id"], NOW + timedelta(seconds=2))["status"] == rj.RUNNING


def test_a_panel_job_can_only_ever_read():
    db = FakeDB()
    key = computer(db)
    with pytest.raises(rj.RunnerError) as error:
        rj.create_command_job(db, USER, key["_id"], "git add -A", PID, NOW, panel=True)
    assert error.value.code == "bad_command" and not db[rj.JOBS].docs


def test_panel_reads_stay_out_of_the_terminal_and_background_tasks():
    db = FakeDB()
    key = computer(db)
    job = read(db, key)
    typed = rj.create_command_job(db, USER, key["_id"], "git status", PID, NOW)
    assert [row["id"] for row in rj.list_command_jobs(db, USER, key["_id"], PID, NOW)] == [typed["id"]]
    rj.claim_next(db, key, NOW + timedelta(seconds=1))                                    # the oldest approved job is the panel's: it is now running
    assert db[rj.JOBS].docs[job["id"]]["status"] == rj.RUNNING
    assert rj.background_tasks(db, USER, NOW + timedelta(seconds=2))["commands"] == []


def test_an_open_panel_read_never_makes_the_runner_busy_for_anything_else():
    db = FakeDB()
    key = computer(db)
    read(db, key)
    typed = rj.create_command_job(db, USER, key["_id"], "git status", PID, NOW)
    assert typed["status"] == rj.AWAITING
    rj.cancel_job(db, USER, typed["id"], NOW)
    assert rj.create_job(db, USER, key["_id"], "tests", now=NOW, project_id=PID)["status"] == rj.AWAITING
    db2 = FakeDB()
    key2 = computer(db2)
    read(db2, key2)
    rj._busy(db2, key2["_id"])                                                            # servers and looks ask this; it must not raise


def test_a_read_still_works_while_something_else_is_running_and_waits_its_turn():
    db = FakeDB()
    key = computer(db)
    rj.create_job(db, USER, key["_id"], "tests", now=NOW, project_id=PID)
    assert read(db, key)["status"] == rj.APPROVED


def test_typing_the_same_line_does_not_hand_back_the_panels_hidden_job():
    db = FakeDB()
    key = computer(db)
    job = read(db, key)
    typed, reused = rj.create_or_reuse_command_job(db, USER, key["_id"], job["command_shown"], PID, NOW)
    assert not reused and typed["id"] != job["id"]


# ---- for real, through the runner's own code -----------------------------------------------------------------------------------------------------

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed here")


@pytest.fixture
def repo(tmp_path):
    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    def put(name, text):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))

    git("init", "-b", "main")
    git("config", "user.email", "t@example.invalid")
    git("config", "user.name", "t")
    put("src/app.py", "def a():\n    return 1\n")
    put("old name.txt", "spaced\n")
    git("add", "-A")
    git("commit", "-m", "one")
    git("switch", "-c", "feature/panel")
    put("src/app.py", "def a():\n    return 2\n")
    git("commit", "-am", "committed on the branch")
    put("old name.txt", "spaced\nand changed\n")                                          # not committed
    put("new dir/fresh file.ts", "export const x = 1;\n")                                 # not tracked
    return tmp_path


@needs_git
def test_the_summary_lists_committed_uncommitted_and_new_files_and_the_branch(repo):
    result = shell.run_line(bc.summary_line("main"), repo)
    out = result["output_tail"]
    new, rest = out.split("@@changed\n")
    changed, branch = rest.split("@@branch\n")
    assert "new dir/fresh file.ts" in new.splitlines()
    assert "1\t1\tsrc/app.py" in changed.splitlines() and "1\t0\told name.txt" in changed.splitlines()
    assert branch.strip() == "feature/panel"


@needs_git
def test_a_files_lines_come_through_the_runner(repo):
    committed = shell.run_line(bc.file_line("main", "src/app.py"), repo)
    assert committed["exit_code"] == 0 and "-    return 1\n+    return 2\n" in committed["output_tail"]
    spaced = shell.run_line(bc.file_line("main", "old name.txt"), repo)
    assert spaced["exit_code"] == 0 and "+and changed" in spaced["output_tail"]
    fresh = shell.run_line(bc.file_line("main", "new dir/fresh file.ts", new=True), repo)
    assert fresh["output_tail"] == "export const x = 1;\n"
