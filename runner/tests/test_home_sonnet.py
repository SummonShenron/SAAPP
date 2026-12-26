"""Home Sonnet inside the runner (docs/home-sonnet-in-runner-plan.md): what is kept, the connect window's rules, and the part that installs, starts and watches the worker."""
import json
import os
import pathlib
import subprocess
import sys
import time

import pytest

from saapp_runner import projects
from saapp_runner.home import __main__ as entry
from saapp_runner.home import history, manage, setup_window, store, worker
from saapp_runner.lock import InstanceLock
from saapp_runner.loop import Runner
from saapp_runner.client import Client

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "runner" / "src"
KEY, TOKEN = "linkkey-abcdefghijklmnopqrstuvwxyz0123456789", "sk-test-oat01-not-a-real-token"


@pytest.fixture()
def sealing(monkeypatch):
    """A stand-in for DPAPI, so what is around it can be tested on any system. The real one has its own test below."""
    monkeypatch.setattr(store, "available", lambda: True)
    monkeypatch.setattr(store, "_dpapi", lambda data, protect: (b"sealed:" + data[::-1]) if protect else data[len(b"sealed:"):][::-1])


@pytest.fixture()
def project(tmp_path):
    root = tmp_path / "myapp"
    root.mkdir()
    return root


# ---- what is kept --------------------------------------------------------------------------------------------------------------------------------

def test_the_file_holds_neither_secret_in_plain_words_and_forget_removes_it(sealing):
    store.save({"key": KEY, "token": TOKEN, "project": "p1", "enabled": True})
    written = store.path().read_text(encoding="utf-8")
    assert KEY not in written and TOKEN not in written and '"p1"' in written
    assert store.secret("key") == KEY and store.secret("token") == TOKEN
    store.save({"enabled": False})
    assert store.secret("token") == TOKEN and store.load()["enabled"] is False          # a change to one thing keeps the rest
    store.forget()
    assert not store.path().exists() and store.load() == {} and store.secret("key") is None
    store.forget()


def test_a_file_that_cannot_be_read_counts_as_nothing_kept(sealing):
    store.path().parent.mkdir(parents=True, exist_ok=True)
    for text in ("not json", "[1, 2]", ""):
        store.path().write_text(text, encoding="utf-8")
        assert store.load() == {}
    store.path().write_text(json.dumps({"token": "%%% not base64"}), encoding="utf-8")
    assert store.secret("token") is None


def test_where_nothing_can_encrypt_nothing_secret_is_written(monkeypatch):
    monkeypatch.setattr(store, "available", lambda: False)
    with pytest.raises(store.StoreError):
        store.save({"token": TOKEN})
    assert not store.path().exists()


def test_only_windows_is_said_to_be_able_to_keep_a_secret():
    assert store.available() is (os.name == "nt")


@pytest.mark.skipif(os.name != "nt", reason="DPAPI is Windows")
def test_windows_seals_a_secret_and_opens_it_again():
    sealed = store.seal(TOKEN)
    assert TOKEN not in sealed and store.unseal(sealed) == TOKEN
    with pytest.raises(store.StoreError):
        store.unseal("AAAA")


# ---- the window's rules ----------------------------------------------------------------------------------------------------------------------

PROJECTS = [{"id": "p1", "name": "one", "root": "/work/one"}, {"id": "p2", "name": "two", "root": "/work/two"}]
SESSIONS = [{"id": "abc-123", "title": "Our chat", "when": "Dec 25, 10:00"}]


def chosen(**over):
    return {"token": f"  {TOKEN}\n", "project": "p2", "follow": "abc-123", "delay": "3", **over}


def test_what_was_chosen_is_checked_before_it_is_kept():
    yes = lambda root: True
    assert setup_window.settings_from(chosen(), PROJECTS, SESSIONS, False, yes) == {"project": "p2", "follow": "abc-123", "delay_hours": 3.0, "token": TOKEN}
    assert setup_window.settings_from(chosen(token="", follow="", delay="5"), PROJECTS, SESSIONS, True, yes) == {"project": "p2", "follow": "", "delay_hours": 0.0}
    asked = []
    with pytest.raises(ValueError, match="Git cannot list"):
        setup_window.settings_from(chosen(), PROJECTS, SESSIONS, True, lambda root: asked.append(root) or False)
    assert asked == ["/work/two"]
    for values, has_token, words in [(chosen(token=""), False, "token first"), (chosen(token="two words"), True, "does not look like a token"), (chosen(token="x" * 501), True, "does not look like"),
                                     (chosen(project=""), True, "Choose a project"), (chosen(project="p9"), True, "Choose a project"), (chosen(follow="other"), True, "not one of this project's"),
                                     (chosen(delay="soon"), True, "a number"), (chosen(delay="-1"), True, "0 or more"), (chosen(delay="nan"), True, "0 or more"), (chosen(delay="9000"), True, "0 or more")]:
        with pytest.raises(ValueError, match=words):
            setup_window.settings_from(values, PROJECTS, SESSIONS, has_token, yes)


def test_the_window_keeps_the_choice_and_answers_with_nothing_that_was_typed(sealing):
    seen = []

    def ui(**given):
        seen.append(given)
        return chosen()

    yes = lambda root: True
    answer = setup_window.run_window(PROJECTS, ui=ui, recent=lambda root: SESSIONS if root == pathlib.Path("/work/two") else [], readable=yes)
    assert answer == {"result": "connected"} and seen[0]["has_token"] is False
    assert store.load() == {} and TOKEN not in store.pending_path().read_text(encoding="utf-8")          # set aside, and sealed
    store.promote({"key": KEY})
    assert store.secret("token") == TOKEN and store.load()["project"] == "p2" and store.load()["follow"] == "abc-123" and not store.pending_path().exists()
    assert setup_window.run_window(PROJECTS, ui=lambda **given: chosen(token=""), recent=lambda root: SESSIONS, readable=yes) == {"result": "connected"}          # the saved token is kept
    store.promote({})
    assert store.secret("token") == TOKEN and store.secret("key") == KEY


def test_cancel_no_window_and_a_bad_choice_keep_nothing(sealing):
    def broken(**given):
        raise RuntimeError("no display")

    assert setup_window.run_window(PROJECTS, ui=lambda **given: None, recent=lambda root: []) == {"result": "declined"}
    assert setup_window.run_window(PROJECTS, ui=broken, recent=lambda root: []) == {"result": "no_window"}
    assert setup_window.run_window(PROJECTS, ui=lambda **given: chosen(follow="made-up"), recent=lambda root: []) == {"result": "error"}
    assert not store.path().exists()


def test_only_a_folder_git_can_list_is_taken(tmp_path, monkeypatch):
    plain, repo = tmp_path / "plain", tmp_path / "repo"
    plain.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    assert setup_window.git_can_list(str(repo)) and not setup_window.git_can_list(str(plain))

    def missing(*args, **kwargs):
        raise FileNotFoundError("git")

    monkeypatch.setattr(setup_window.subprocess, "run", missing)
    assert not setup_window.git_can_list(str(repo))


# ---- the part that looks after it --------------------------------------------------------------------------------------------------------------

class Process:
    def __init__(self):
        self.code = None

    def poll(self):
        return self.code


class Window(Process):
    cancelled = False

    def cancel(self):
        self.cancelled = True


class World:
    """Everything HomeSonnet reaches for, standing in."""

    def __init__(self, root):
        self.root, self.clock, self.installed = root, 1000.0, True
        self.installs, self.windows, self.workers, self.killed, self.asked, self.said = [], [], [], [], [], []
        self.key_error = None

    def install(self):
        self.installs.append(Process())
        return self.installs[-1]

    def window(self):
        self.windows.append(Window())
        return self.windows[-1]

    def worker(self, command, key, token):
        process = Process()
        process.command, process.secrets = command, (key, token)
        self.workers.append(process)
        return process

    def fetch_key(self, request_id):
        self.asked.append(request_id)
        if self.key_error:
            raise self.key_error
        return KEY

    def make(self, **over):
        return manage.HomeSonnet("https://sonic.example", self.fetch_key, self.said.append,
                                 **{"roots": lambda: [self.root], "installed": lambda: self.installed, "install": self.install, "window": self.window, "worker": self.worker,
                                    "kill": self.killed.append, "now": lambda: self.clock, "supported": lambda: True, **over})

    def person_connects(self, follow=""):
        """What the window does when the person presses Connect in it."""
        store.hold({"token": TOKEN, "project": projects.project_id(self.root), "follow": follow, "delay_hours": 2.0 if follow else 0.0})
        self.windows[-1].code = "connected"


class WindowAnswer:
    """A window that has ended with `result` (or is still open: None)."""

    def __init__(self, result):
        self.result = result

    def poll(self):
        return self.result

    def cancel(self):
        self.result = "cancelled"


def connected(world, follow=""):
    home = world.make()
    home.instruct({"id": "r1", "action": "connect"})
    store.hold({"token": TOKEN, "project": projects.project_id(world.root), "follow": follow, "delay_hours": 2.0 if follow else 0.0})
    home._window = WindowAnswer("connected")
    home.tick()
    return home


def test_the_key_is_fetched_only_after_the_persons_yes_and_the_worker_gets_both_secrets_off_the_command_line(sealing, project):
    world = World(project)
    home = world.make()
    assert home.report() == {"state": "off", "code": "", "history": False, "project": ""}
    home.instruct({"id": "r1", "action": "connect"})
    assert home.state == "asking" and home.busy and len(world.windows) == 1 and world.asked == [] and home.results() == []
    home.tick()
    assert world.asked == [] and world.workers == []
    home.instruct({"id": "r1", "action": "connect"})          # the same request again opens nothing more
    assert len(world.windows) == 1

    home._window = WindowAnswer("connected")
    store.hold({"token": TOKEN, "project": projects.project_id(project), "follow": "abc", "delay_hours": 2.0})
    home.tick()
    assert world.asked == ["r1"] and home.state == "running" and not home.busy
    started = world.workers[0]
    assert started.secrets == (KEY, TOKEN) and KEY not in " ".join(started.command) and TOKEN not in " ".join(started.command)
    args = worker.arguments(started.command[3:])          # the real worker reads what the runner writes
    assert started.command[1:3] == ["-m", "saapp_runner.home"] and args.managed and args.url == "https://sonic.example" and args.project == str(project) and args.follow == "abc" and args.delay_hours == 2.0
    assert home.results() == [{"id": "r1", "result": "connected"}] and home.results() == []
    assert home.report() == {"state": "running", "code": "", "history": True, "project": "myapp"}


def test_without_a_conversation_the_command_names_none(project):
    command = manage.worker_command("https://s.example", project)
    args = worker.arguments(command[3:])
    assert args.follow == "" and args.delay_hours == 0 and "--follow" not in command and "--delay-hours" not in command
    assert "--delay-hours" not in manage.worker_command("https://s.example", project, "abc", 0)


@pytest.mark.parametrize("answer, result, state, code", [("declined", "declined", "off", ""), ("no_window", "no_picker", "failed", "no_window"), ("error", "error", "failed", "error")])
def test_a_window_that_does_not_end_in_connect_fetches_no_key(sealing, project, answer, result, state, code):
    world = World(project)
    home = world.make()
    home.instruct({"id": "r1", "action": "connect"})
    home._window = WindowAnswer(answer)
    home.tick()
    assert world.asked == [] and world.workers == [] and home.results() == [{"id": "r1", "result": result}] and (home.state, home.code) == (state, code)


def test_a_window_left_open_too_long_is_closed(sealing, project):
    world = World(project)
    home = world.make()
    home.instruct({"id": "r1", "action": "connect"})
    world.clock += manage.WINDOW_LIMIT + 1
    home.tick()
    assert world.windows[0].cancelled and home.results() == [{"id": "r1", "result": "declined"}] and home.state == "off"


def test_cancelling_a_change_leaves_what_was_connected_running(sealing, project):
    world = World(project)
    home = connected(world)
    home.results()
    home.instruct({"id": "r2", "action": "connect"})
    home._window = WindowAnswer("declined")
    home.tick()
    assert home.state == "running" and world.killed == [] and home.results() == [{"id": "r2", "result": "declined"}]


def test_a_refused_key_starts_nothing(sealing, project):
    world = World(project)
    world.key_error = RuntimeError("403")
    home = connected(world)
    assert world.workers == [] and (home.state, home.code) == ("failed", "no_key") and home.results() == [{"id": "r1", "result": "error"}]


def test_what_it_needs_is_installed_first_and_the_window_waits_for_that(sealing, project):
    world = World(project)
    world.installed = False
    home = world.make()
    home.instruct({"id": "r1", "action": "connect"})
    assert home.state == "installing" and home.busy and len(world.installs) == 1 and world.windows == []
    home.tick()
    assert world.windows == []
    world.installed, world.installs[0].code = True, 0
    home.tick()
    assert home.state == "asking" and len(world.windows) == 1


@pytest.mark.parametrize("exit_code, installed_after", [(1, False), (0, False), (1, True)])
def test_an_install_that_failed_opens_no_window(sealing, project, exit_code, installed_after):
    world = World(project)
    world.installed = False
    home = world.make()
    home.instruct({"id": "r1", "action": "connect"})
    world.installed, world.installs[0].code = installed_after, exit_code
    home.tick()
    assert world.windows == [] and (home.state, home.code) == ("failed", "install_failed") and home.results() == [{"id": "r1", "result": "error"}]


def test_an_install_that_hangs_is_stopped(sealing, project):
    world = World(project)
    world.installed = False
    home = world.make()
    home.instruct({"id": "r1", "action": "connect"})
    world.clock += manage.INSTALL_LIMIT + 1
    home.tick()
    assert world.killed == [world.installs[0]] and home.code == "install_failed" and world.windows == []


def test_a_newer_request_to_connect_replaces_the_one_being_worked_on(sealing, project):
    world = World(project)
    home = world.make()
    home.instruct({"id": "r1", "action": "connect"})
    home.instruct({"id": "r2", "action": "connect"})
    assert world.windows[0].cancelled and len(world.windows) == 2 and home.results() == [{"id": "r1", "result": "error"}]


def test_a_computer_that_cannot_keep_a_secret_safely_is_not_connected(sealing, project):
    world = World(project)
    home = world.make(supported=lambda: False)
    home.instruct({"id": "r1", "action": "connect"})
    assert world.windows == [] and (home.state, home.code) == ("failed", "not_windows") and home.results() == [{"id": "r1", "result": "no_picker"}]


def test_stop_stays_stopped_after_a_restart_and_start_brings_it_back(sealing, project):
    world = World(project)
    home = connected(world)
    home.results()
    home.instruct({"id": "r2", "action": "stop"})
    assert world.killed == [world.workers[0]] and home.state == "stopped" and home.results() == [{"id": "r2", "result": "done"}]
    again = world.make()
    again.tick()
    assert again.state == "stopped" and len(world.workers) == 1
    again.instruct({"id": "r3", "action": "start"})
    assert again.state == "running" and len(world.workers) == 2 and world.asked == ["r1"]          # no window and no new key


def test_one_left_running_is_started_again_when_the_runner_comes_back(sealing, project):
    world = World(project)
    connected(world).shutdown()
    assert world.killed == [world.workers[0]]
    again = world.make()
    assert again.state == "running" and len(world.workers) == 1
    again.tick()
    assert len(world.workers) == 2 and world.workers[1].secrets == (KEY, TOKEN)


def test_start_with_nothing_kept_says_it_needs_connecting(sealing, project):
    world = World(project)
    home = world.make()
    home.instruct({"id": "r1", "action": "start"})
    assert (home.state, home.code) == ("needs_setup", "not_connected") and world.workers == []
    home.instruct({"id": "r2", "action": "stop"})
    assert home.state == "needs_setup"


def test_forget_stops_it_and_deletes_what_was_kept(sealing, project):
    world = World(project)
    home = connected(world)
    home.results()
    home.instruct({"id": "r2", "action": "forget"})
    assert world.killed == [world.workers[0]] and not store.path().exists() and home.report() == {"state": "off", "code": "", "history": False, "project": ""}
    assert home.results() == [{"id": "r2", "result": "done"}]


def test_start_while_it_is_already_going_keeps_hold_of_the_one_that_is(sealing, project):
    world = World(project)
    home = connected(world)
    home.instruct({"id": "r2", "action": "start"})
    assert len(world.workers) == 1 and home.state == "running"
    home.instruct({"id": "r3", "action": "stop"})
    assert world.killed == [world.workers[0]]


def test_forget_while_connecting_closes_the_window_and_answers_both_requests(sealing, project):
    world = World(project)
    home = world.make()
    home.instruct({"id": "r1", "action": "connect"})
    home.instruct({"id": "r2", "action": "forget"})
    assert world.windows[0].cancelled and home.results() == [{"id": "r1", "result": "error"}, {"id": "r2", "result": "done"}] and home.state == "off"


def test_without_being_told_it_asks_whether_this_computer_can_keep_a_secret(monkeypatch, project):
    monkeypatch.setattr(store, "available", lambda: False)
    home = manage.HomeSonnet("https://sonic.example", lambda request_id: KEY, lambda line: None, roots=lambda: [project])
    home.instruct({"id": "r1", "action": "connect"})
    assert home.code == "not_windows"


def left_behind():
    """A scratch folder as a killed worker leaves it, with a file Windows marks read only."""
    folder = manage.scratch_path() / "history"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "snapshot.jsonl").write_text("made-up conversation", encoding="utf-8")
    os.chmod(folder / "snapshot.jsonl", 0o400)


@pytest.mark.parametrize("ending", ["stop", "forget", "shutdown", "change", "crash"])
def test_the_copies_are_deleted_however_the_worker_ends(sealing, project, ending):
    world = World(project)
    home = connected(world)
    left_behind()
    if ending == "shutdown":
        home.shutdown()
    elif ending == "change":
        home.instruct({"id": "r2", "action": "connect"})
        store.hold({"token": TOKEN, "project": projects.project_id(project)})
        home._window = WindowAnswer("connected")
        home.tick()
    elif ending == "crash":
        fall(world, home)
    else:
        home.instruct({"id": "r2", "action": ending})
    assert not manage.scratch_path().exists()


def test_the_folder_of_another_worker_still_going_is_left_alone(sealing, project):
    world = World(project)
    home = connected(world)
    left_behind()
    fall(world, home, code=manage.ALREADY_RUNNING)
    assert manage.scratch_path().exists()
    home.shutdown()          # nothing of this runner's own is running
    assert manage.scratch_path().exists()
    home.instruct({"id": "r2", "action": "forget"})          # forget means everything
    assert not manage.scratch_path().exists()


def test_each_runner_has_a_scratch_folder_of_its_own_and_tells_the_worker(project, monkeypatch, tmp_path):
    first = manage.scratch_path()
    assert worker.arguments(manage.worker_command("https://s.example", project)[3:]).scratch == str(first)
    monkeypatch.setenv("SAAPP_RUNNER_HOME", str(tmp_path / "another"))
    assert manage.scratch_path() != first and manage.scratch_path().name.startswith(worker.SCRATCH_PREFIX)


def test_a_project_taken_off_the_runner_stops_being_read(sealing, project):
    world = World(project)
    listed = [project]

    def roots():
        if listed is None:
            raise OSError("cannot be read")
        return list(listed)

    home = world.make(roots=roots)
    home.instruct({"id": "r1", "action": "connect"})
    world.person_connects()
    home._window = WindowAnswer("connected")
    home.tick()
    kept, listed = listed, None
    home.tick()
    assert world.killed == [] and home.state == "running"          # a list that cannot be read removes nothing
    listed = kept
    home.tick()
    assert world.killed == []
    listed = []
    home.tick()
    assert world.killed == [world.workers[0]] and (home.state, home.code) == ("needs_setup", "no_project")


@pytest.mark.parametrize("how", ["no key", "cancelled", "a newer one"])
def test_a_change_that_does_not_happen_leaves_what_was_kept_and_reported(sealing, project, tmp_path, how):
    other = tmp_path / "other"
    other.mkdir()
    world = World(project)
    home = world.make(roots=lambda: [project, other])
    home.instruct({"id": "r1", "action": "connect"})
    world.person_connects(follow="abc")
    home._window = WindowAnswer("connected")
    home.tick()
    before = store.load()
    home.instruct({"id": "r2", "action": "connect"})
    store.hold({"project": projects.project_id(other), "follow": "", "delay_hours": 0.0})
    if how == "no key":
        world.key_error = RuntimeError("500")
        home._window = WindowAnswer("connected")
        home.tick()
        assert (home.state, home.code) == ("running", "no_key")
    elif how == "cancelled":
        home._window = WindowAnswer("declined")
        home.tick()
    else:
        home.instruct({"id": "r3", "action": "connect"})
    assert store.load() == before and not store.pending_path().exists() and world.killed == []
    assert home.report()["project"] == "myapp" and home.report()["history"] is True


@pytest.mark.parametrize("during", ["asking", "installing"])
@pytest.mark.parametrize("action", ["stop", "start"])
def test_stop_or_start_calls_off_a_connect_that_is_under_way(sealing, project, during, action):
    world = World(project)
    world.installed = during == "asking"
    home = world.make()
    home.instruct({"id": "r1", "action": "connect"})
    assert home.state == during
    home.instruct({"id": "r2", "action": action})
    assert home.results() == [{"id": "r1", "result": "error"}, {"id": "r2", "result": "done"}]
    assert (home.state, home.code) == (("off", "") if action == "stop" else ("needs_setup", "not_connected"))
    assert world.windows[0].cancelled if during == "asking" else world.killed == [world.installs[0]]
    world.installed = True
    if world.installs:
        world.installs[0].code = 0
    home.tick()          # nothing is left to carry on with
    assert world.asked == [] and world.workers == [] and len(world.windows) == (1 if during == "asking" else 0)


def test_stop_while_a_change_is_open_stops_and_drops_the_change(sealing, project):
    world = World(project)
    home = connected(world)
    before = store.load()
    home.instruct({"id": "r2", "action": "connect"})
    store.hold({"token": TOKEN, "project": "other"})
    home.instruct({"id": "r3", "action": "stop"})
    home.tick()
    assert home.state == "stopped" and world.killed == [world.workers[0]] and world.asked == ["r1"] and len(world.workers) == 1
    assert world.windows[-1].cancelled and not store.pending_path().exists() and store.load() == {**before, "enabled": False}


@pytest.mark.parametrize("kept", [False, True])
def test_a_runner_that_stops_in_the_middle_of_connecting_answers_the_request(sealing, project, kept):
    world = World(project)
    home = connected(world) if kept else world.make()
    home.results()
    home.instruct({"id": "r9", "action": "connect"})
    home.shutdown()
    assert home.results() == [{"id": "r9", "result": "error"}] and world.windows[-1].cancelled and home.state == ("running" if kept else "off")


def test_unknown_requests_are_ignored(sealing, project):
    world = World(project)
    home = world.make()
    for request in ({"id": "r", "action": "run"}, {"id": "", "action": "connect"}, {}):
        home.instruct(request)
    assert home.results() == [] and world.windows == [] and home.state == "off"


def fall(world, home, code=1, after=1.0):
    world.clock += after
    world.workers[-1].code = code
    home.tick()


def test_one_that_falls_over_is_tried_again_a_few_times_with_longer_waits_and_then_left(sealing, project):
    world = World(project)
    home = connected(world)
    for number, wait in enumerate(manage.RESTART_AFTER, start=1):
        fall(world, home)
        assert (home.state, home.code) == ("running", "restarting") and len(world.workers) == number
        world.clock += wait - 1
        home.tick()
        assert len(world.workers) == number          # not before the wait is over
        world.clock += 1
        home.tick()
        assert len(world.workers) == number + 1 and home.code == ""
    fall(world, home)
    assert (home.state, home.code) == ("failed", "crashed")
    world.clock += 10_000
    home.tick()
    assert len(world.workers) == len(manage.RESTART_AFTER) + 1
    home.instruct({"id": "r9", "action": "start"})          # the person's Start begins the count again
    fall(world, home)
    assert home.code == "restarting"


def test_one_that_ran_a_long_while_starts_its_count_again(sealing, project):
    world = World(project)
    home = connected(world)
    for _ in range(len(manage.RESTART_AFTER) + 2):
        fall(world, home, after=manage.STEADY_SECONDS)
        assert home.code == "restarting"
        world.clock += manage.RESTART_AFTER[0]
        home.tick()


def test_another_one_still_going_is_waited_for_and_never_counts_as_a_fall(sealing, project):
    world = World(project)
    home = connected(world)
    for _ in range(len(manage.RESTART_AFTER) + 2):
        fall(world, home, code=manage.ALREADY_RUNNING)
        assert home.code == "restarting"
        world.clock += manage.RESTART_AFTER[-1]
        home.tick()


@pytest.mark.parametrize("exit_code, code", [(worker.KEY_REFUSED, "key_refused"), (worker.HISTORY_UNUSABLE, "history")])
def test_some_endings_are_not_tried_again(sealing, project, exit_code, code):
    world = World(project)
    home = connected(world)
    fall(world, home, code=exit_code)
    assert (home.state, home.code) == ("needs_setup", code) and store.load()["enabled"] is False
    world.clock += 10_000
    home.tick()
    assert len(world.workers) == 1


def test_the_exit_codes_agree():
    assert (manage.KEY_REFUSED, manage.HISTORY_UNUSABLE, manage.ALREADY_RUNNING) == (worker.KEY_REFUSED, worker.HISTORY_UNUSABLE, entry.ALREADY_RUNNING)


def test_a_project_no_longer_on_the_runner_is_not_read(sealing, project):
    world = World(project)
    connected(world).shutdown()
    again = world.make(roots=lambda: [])
    again.tick()
    assert (again.state, again.code) == ("needs_setup", "no_project") and len(world.workers) == 1


def test_a_token_that_cannot_be_opened_is_not_used(sealing, project):
    world = World(project)
    connected(world).shutdown()
    store.save({"token": ""})
    again = world.make()
    again.tick()
    assert (again.state, again.code) == ("needs_setup", "token_unreadable") and len(world.workers) == 1


def test_a_tick_never_raises(sealing, project):
    world = World(project)
    home = world.make()
    home.instruct({"id": "r1", "action": "connect"})

    class Broken:
        def poll(self):
            raise RuntimeError("boom")

        def cancel(self):
            pass

    home._window = Broken()
    home.tick()
    assert (home.state, home.code) == ("failed", "error") and home.results() == [{"id": "r1", "result": "error"}]


def test_the_sdk_the_runner_installs_is_the_one_the_by_hand_setup_installs():
    assert f"claude-agent-sdk=={manage.SDK_VERSION}" in (ROOT / "home_link" / "requirements.txt").read_text(encoding="utf-8")


def test_a_second_worker_does_not_start_beside_one_that_is_going(monkeypatch, capsys):
    started = []
    monkeypatch.setattr(entry, "main", lambda argv: started.append(argv) or 0)
    held = InstanceLock("-sonnet")
    assert held.acquire()
    try:
        assert entry.run(["--managed"]) == entry.ALREADY_RUNNING and started == []
        assert "already running" in capsys.readouterr().err
        other = InstanceLock()
        assert other.acquire()          # the runner's own lock is a different one
        other.release()
    finally:
        held.release()
    assert entry.run(["--managed"]) == 0 and started == [["--managed"]]


@pytest.mark.parametrize("printed, result", [('{"result": "connected"}', "connected"), ('noise\n{"result": "declined"}\n', "declined"), ('{"result": "no_window"}', "no_window"),
                                             ('{"result": "rm -rf"}', "error"), ('["connected"]', "error"), ("Traceback", "error"), ("", "error")])
def test_only_the_three_answers_the_window_can_give_are_taken_from_it(printed, result):
    import io

    process = Process()
    process.stdout = io.StringIO(printed)
    window = manage.Window(process)
    assert window.poll() is None
    process.code = 0
    assert window.poll() == result


@pytest.mark.parametrize("managed", [True, False])
def test_a_worker_started_by_the_runner_watches_the_pipe_it_was_given(monkeypatch, tmp_path, managed):
    watched, pipe = [], object()
    monkeypatch.setattr(worker, "take_input", lambda: pipe)
    monkeypatch.setattr(worker, "watch_runner", watched.append)
    monkeypatch.setattr(worker, "read_managed", lambda stream: (KEY, None) if stream is pipe else pytest.fail("read from somewhere else"))
    monkeypatch.setattr(worker, "read_keys", lambda *args, **kwargs: (KEY, None))
    monkeypatch.setattr(worker, "remove_left_behind", lambda *args: None)
    monkeypatch.setattr(worker, "setup_logging", lambda: None)
    monkeypatch.setattr(worker, "snapshot", lambda source, target: 1)
    monkeypatch.setattr(worker.Link, "next", lambda self, **kwargs: None)
    argv = ["--dry-run", "--url", "https://sonic.example", "--project", str(tmp_path)] + (["--managed"] if managed else [])
    assert worker.main(argv) == 0 and watched == ([pipe] if managed else [])


# ---- the real processes ------------------------------------------------------------------------------------------------------------------------

def test_the_real_worker_reads_its_secrets_from_the_runner_and_can_still_run_git(fake, tmp_path, monkeypatch):
    """Started the way the runner starts it, up to the model: it takes the key from its input, copies the project with git and reaches SAAPP. On Windows git never starts if the worker leaves the runner's pipe
    on standard input while it watches it."""
    project = tmp_path / "app"
    project.mkdir()
    (project / "a.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(project)], check=True)
    fake.routes[("GET", "/api/sonnet/next")] = (200, {"thread_id": None})
    monkeypatch.setenv("PYTHONPATH", str(SRC))
    command = [sys.executable, "-m", "saapp_runner.home", "--managed", "--dry-run", "--url", fake.url, "--project", str(project)]
    process = manage.start_worker(command, KEY, TOKEN)
    try:
        assert process.wait(60) == 0, manage.log_path().read_text(encoding="utf-8", errors="replace")
    finally:
        if process.poll() is None:
            process.kill()
        process.stdin.close()
    assert [seen["auth"] for seen in fake.seen] == [f"Bearer {KEY}"]
    written = manage.log_path().read_text(encoding="utf-8", errors="replace")
    assert "would be readable" in written and KEY not in written and TOKEN not in written


WATCHED = "import asyncio, time\nfrom saapp_runner.home import worker\npipe = worker.take_input()\npipe.readline()\n"


@pytest.mark.parametrize("waiting, said", [
    ("worker.watch_runner(pipe)\nprint('watching', flush=True)\ntry:\n    time.sleep(60)\nexcept KeyboardInterrupt:\n    print('stopped', flush=True)\n", "stopped"),
    ("worker.watch_runner(pipe)\nprint('watching', flush=True)\ntry:\n    asyncio.run(asyncio.sleep(60))\nexcept KeyboardInterrupt:\n    print('stopped', flush=True)\n", "stopped"),
    ("worker.watch_runner(pipe, lambda: worker.leave(1))\nprint('watching', flush=True)\nwhile True:\n    try:\n        time.sleep(60)\n    except KeyboardInterrupt:\n        pass\n", ""),
], ids=["waiting", "waiting in asyncio", "one that will not stop"])
def test_a_worker_whose_runner_has_gone_stops(monkeypatch, waiting, said):
    monkeypatch.setenv("PYTHONPATH", str(SRC))
    code = WATCHED + waiting
    process = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        process.stdin.write("{}\n")
        process.stdin.flush()
        assert process.stdout.readline().strip() == "watching"
        time.sleep(0.3)
        assert process.poll() is None          # it runs while the runner holds the pipe
        process.stdin.close()
        assert process.wait(15) == 0 and process.stdout.read().strip() == said
    finally:
        if process.poll() is None:
            process.kill()


@pytest.mark.parametrize("line", ['{"key": "k"}', "not json", '{"key": "", "token": "t"}', ""])
def test_the_worker_starts_only_with_both_secrets(line):
    import io

    with pytest.raises(worker.WorkerError):
        worker.read_managed(io.BytesIO(line.encode("utf-8") + b"\n"))


def test_any_anthropic_login_in_the_environment_is_removed(monkeypatch):
    import io

    for name in worker.KEY_VARIABLES:
        monkeypatch.setenv(name, "other")
    key, sign_in = worker.read_managed(io.BytesIO(json.dumps({"key": KEY, "token": TOKEN}).encode() + b"\n"))
    assert key == KEY and sign_in == (worker.PLAN_VARIABLE, TOKEN) and not any(name in os.environ for name in worker.KEY_VARIABLES)


# ---- the list of saved conversations -------------------------------------------------------------------------------------------------------------

def test_the_saved_conversations_are_listed_newest_first_with_their_names(tmp_path, monkeypatch):
    folder = tmp_path / "sessions"
    folder.mkdir()
    monkeypatch.setattr(history, "sessions_of", lambda project: folder)
    for number, (name, rows) in enumerate([("old-1", [{"type": "ai-title", "aiTitle": "First"}]), ("new-2", [{"type": "ai-title", "aiTitle": "Guess"}, {"type": "custom-title", "customTitle": "Mine"}]),
                                           ("not a session", [])]):
        path = folder / f"{name}.jsonl"
        path.write_text("".join(json.dumps(row) + "\n" for row in rows) + '"ai-title" broken\n', encoding="utf-8")
        os.utime(path, (1_700_000_000 + number * 100,) * 2)
    listed = history.recent(tmp_path)
    assert [(one["id"], one["title"]) for one in listed] == [("new-2", "Mine"), ("old-1", "First")] and all(one["when"] for one in listed)
    assert [one["id"] for one in history.recent(tmp_path, most=1)] == ["new-2"]
    monkeypatch.setattr(history, "sessions_of", lambda project: tmp_path / "missing")
    assert history.recent(tmp_path) == []


def test_a_long_conversation_is_named_from_its_end_not_read_whole(tmp_path, monkeypatch):
    folder = tmp_path / "sessions"
    folder.mkdir()
    monkeypatch.setattr(history, "sessions_of", lambda project: folder)
    monkeypatch.setattr(history, "TITLE_TAIL", 500)
    early, filler = json.dumps({"type": "custom-title", "customTitle": "Old name"}) + "\n", json.dumps({"type": "user", "text": "x" * 100}) + "\n"
    (folder / "renamed.jsonl").write_text(early + filler * 20 + json.dumps({"type": "custom-title", "customTitle": "New name"}) + "\n", encoding="utf-8")
    (folder / "named-only-at-the-start.jsonl").write_text(early + filler * 20, encoding="utf-8")
    assert {one["id"]: one["title"] for one in history.recent(tmp_path)} == {"renamed": "New name", "named-only-at-the-start": ""}


def test_what_was_spent_is_carried_over_once_from_beside_the_by_hand_command(tmp_path):
    old, new = tmp_path / "home_link", tmp_path / "state"
    old.mkdir()
    worker.carry_over(old, new)
    assert not new.exists()
    (old / "spend.json").write_text("old spend", encoding="utf-8")
    (old / "plan.json").write_text("old plan", encoding="utf-8")
    worker.carry_over(old, new)
    assert (new / "spend.json").read_text(encoding="utf-8") == "old spend" and (new / "plan.json").read_text(encoding="utf-8") == "old plan"
    (new / "spend.json").write_text("today's", encoding="utf-8")
    worker.carry_over(old, new)
    assert (new / "spend.json").read_text(encoding="utf-8") == "today's"


def test_the_by_hand_command_carries_it_over_before_it_does_anything(tmp_path):
    beside, user = tmp_path / "home_link", tmp_path / "user"
    beside.mkdir()
    user.mkdir()
    (beside / "sonnet_worker.py").write_text((ROOT / "home_link" / "sonnet_worker.py").read_text(encoding="utf-8"), encoding="utf-8")
    (beside / "spend.json").write_text("{}", encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(SRC), "HOME": str(user), "USERPROFILE": str(user)}
    done = subprocess.run([sys.executable, str(beside / "sonnet_worker.py"), "--help"], env=env, capture_output=True, timeout=60)
    assert done.returncode == 0 and (user / ".saapp-home-link" / "spend.json").read_text(encoding="utf-8") == "{}"


# ---- the runner's commands ---------------------------------------------------------------------------------------------------------------------------

def test_the_command_the_window_runs_in_offers_the_runners_projects_and_prints_one_line(monkeypatch, capsys, project, tmp_path):
    from saapp_runner import cli

    offered = []
    monkeypatch.setattr(projects, "load", lambda: [project, tmp_path / "gone"])
    monkeypatch.setattr(setup_window, "run_window", lambda listed: offered.append(listed) or {"result": "declined"})
    assert cli.main(["sonnet-setup"]) == 0
    assert capsys.readouterr().out == '{"result": "declined"}\n'
    assert offered == [[{"id": projects.project_id(project), "name": "myapp", "root": str(project)}]]


def test_the_window_is_opened_with_that_command(monkeypatch):
    started = []
    monkeypatch.setattr(manage.subprocess, "Popen", lambda argv, **kwargs: started.append((argv, kwargs)) or Process())
    manage.start_window()
    ((argv, kwargs),) = started
    assert argv[1:] == ["-m", "saapp_runner", "sonnet-setup"] and kwargs["stdout"] == subprocess.PIPE


@pytest.mark.parametrize("can", [True, False])
def test_a_started_runner_looks_after_home_sonnet_only_where_it_can(monkeypatch, can):
    from saapp_runner import cli

    made = []

    class Made:
        def __init__(self, *args, **kwargs):
            made.append(kwargs)

        def hello(self):
            return False          # ends the start here

    monkeypatch.setattr(cli, "Runner", Made)
    monkeypatch.setattr(cli, "load_credentials", lambda: {"server": "https://sonic.example", "key": "k.k"})
    monkeypatch.setattr(store, "available", lambda: can)
    assert cli.main(["start"]) == 1
    home = made[0]["home"]
    assert (isinstance(home, manage.HomeSonnet) and home.server == "https://sonic.example") if can else home is None


def test_the_worker_uses_the_folder_it_is_given_and_leaves_nothing(monkeypatch, tmp_path):
    scratch, seen = tmp_path / "given", []
    scratch.mkdir()
    (scratch / "left-over").write_text("x", encoding="utf-8")
    monkeypatch.setattr(worker, "remove_left_behind", lambda *args: None)
    monkeypatch.setattr(worker, "setup_logging", lambda: None)
    monkeypatch.setattr(worker, "read_keys", lambda *args, **kwargs: (KEY, None))
    monkeypatch.setattr(worker, "snapshot", lambda source, target: seen.append((target, sorted(one.name for one in target.parent.iterdir()))) or 1)
    monkeypatch.setattr(worker.Link, "next", lambda self, **kwargs: None)
    assert worker.main(["--dry-run", "--url", "https://sonic.example", "--project", str(tmp_path), "--scratch", str(scratch)]) == 0
    assert seen == [(scratch / "checkout", [])] and not scratch.exists()


@pytest.mark.parametrize("status, ends", [(401, True), (403, False), (500, False)])
def test_only_a_dead_key_stops_the_worker_for_good(monkeypatch, tmp_path, status, ends):
    import asyncio

    class Link:
        calls = 0

        def next(self, **kwargs):
            Link.calls += 1
            if Link.calls > 2:
                raise KeyboardInterrupt
            raise worker.LinkError(status, "refused")

    async def no_wait(seconds):
        return None

    async def inline(call, *args, **kwargs):
        return call(*args, **kwargs)

    going = worker.Worker(Link(), None, tmp_path, tmp_path / "scratch", worker.Ledger(tmp_path / "spend.json"), None, "model", 1.0)
    monkeypatch.setattr(worker.asyncio, "sleep", no_wait)
    monkeypatch.setattr(worker.asyncio, "to_thread", inline)
    run = going.run()
    try:
        if ends:
            assert asyncio.run(run) == worker.KEY_REFUSED and Link.calls == 1
        else:
            with pytest.raises(KeyboardInterrupt):
                asyncio.run(run)
            assert Link.calls == 3
    finally:
        run.close()


@pytest.mark.parametrize("busy", [True, False])
def test_no_update_while_home_sonnet_is_installing_or_asking(busy):
    updated = []

    class Offering(Server):
        def next_job(self, wait=25):
            super().next_job(wait)
            self.update_to = "9.9.9" if self.polls == 1 else None
            return None

    server, home = Offering(None), Home()
    home.busy = busy
    runner = Runner(server, None, None, say=lambda line: None, poll_wait=0, roots_provider=lambda: [], home=home, updater=lambda offered: updated.append(offered) or (False, ""))
    with pytest.raises(KeyboardInterrupt):
        runner.serve()
    assert bool(updated) is not busy


# ---- the runner's loop and its calls -----------------------------------------------------------------------------------------------------------

def test_the_client_takes_only_the_id_and_the_word_and_asks_for_a_key_by_request(fake):
    fake.routes[("GET", "/api/runner/next")] = (200, {"job": None, "sonnet": {"id": "r1", "action": "connect", "command": "evil"}})
    client = Client(fake.url, "k.k")
    client.next_job(0)
    assert client.sonnet == {"id": "r1", "action": "connect"}
    for half in ({"job": None}, {"job": None, "sonnet": {"id": "r1"}}, {"job": None, "sonnet": {"action": "connect"}}, {"job": None, "sonnet": "connect"}):
        fake.routes[("GET", "/api/runner/next")] = (200, half)
        client.next_job(0)
        assert client.sonnet is None
    fake.routes[("POST", "/api/runner/hello")] = (200, {"ok": True})
    client.hello([], sonnet={"state": "off"})
    assert fake.seen[-1]["body"]["sonnet"] == {"state": "off"}
    client.hello([])
    assert "sonnet" not in fake.seen[-1]["body"]
    fake.routes[("POST", "/api/runner/sonnet-key")] = (200, {"key": KEY})
    assert client.sonnet_key("r1") == KEY and fake.seen[-1]["body"] == {"request_id": "r1"} and fake.seen[-1]["auth"] == "Bearer k.k"
    fake.routes[("POST", "/api/runner/sonnet-key")] = (200, {})
    with pytest.raises(Exception, match="no key"):
        client.sonnet_key("r1")


class Server:
    """Hands the runner one instruction, then ends the loop."""

    server = "https://sonic.example"

    def __init__(self, instruction, stop_after=2):
        self.instruction, self.polls, self.waits, self.hellos, self.stop_after = instruction, 0, [], [], stop_after
        self.sonnet = None

    def hello(self, listed, status="", launch="", request_results=None, sonnet=None):
        self.hellos.append({"results": list(request_results or []), "sonnet": sonnet})
        return {"ok": True}

    def next_job(self, wait=25):
        self.polls += 1
        self.waits.append(wait)
        self.sonnet = self.instruction if self.polls == 1 else None
        if self.polls > self.stop_after:
            raise KeyboardInterrupt
        return None


class Home:
    def __init__(self):
        self.state, self.busy, self.instructed, self.done, self.stopped = "off", False, [], [], False

    def instruct(self, request):
        self.instructed.append(request)
        self.state, self.busy = "asking", True
        self.done = [{"id": request["id"], "result": "done"}]

    def tick(self):
        pass

    def results(self):
        done, self.done = self.done, []
        return done

    def report(self):
        return {"state": self.state}

    def shutdown(self):
        self.stopped = True


def test_the_loop_passes_the_request_on_says_how_it_stands_and_stops_it_when_the_runner_ends():
    server, home = Server({"id": "r1", "action": "connect"}), Home()
    runner = Runner(server, None, None, say=lambda line: None, poll_wait=25, roots_provider=lambda: [], home=home)
    assert runner.hello()
    with pytest.raises(KeyboardInterrupt):
        runner.serve()
    assert home.instructed == [{"id": "r1", "action": "connect"}] and home.stopped
    assert server.hellos[0]["sonnet"] == {"state": "off"}
    assert {"state": "asking"} in [hello["sonnet"] for hello in server.hellos]
    assert [{"id": "r1", "result": "done"}] in [hello["results"] for hello in server.hellos]
    assert len(server.hellos) == 2          # said again only when something changed
    assert server.waits[0] == 25 and server.waits[1] == 3          # looks again soon while something is under way


def test_the_loop_says_when_it_changes_by_itself():
    class Falls(Home):
        def tick(self):
            if server.polls:
                self.state = "failed"

    server, home = Server(None, stop_after=3), Falls()
    runner = Runner(server, None, None, say=lambda line: None, poll_wait=0, roots_provider=lambda: [], home=home)
    assert runner.hello()
    with pytest.raises(KeyboardInterrupt):
        runner.serve()
    assert [hello["sonnet"] for hello in server.hellos] == [{"state": "off"}, {"state": "failed"}]


def test_what_stopping_the_runner_cut_off_is_told_to_saapp():
    class Cut(Home):
        def shutdown(self):
            super().shutdown()
            self.state, self.done = "off", [{"id": "r1", "result": "error"}]

    server, home = Server(None, stop_after=1), Cut()
    runner = Runner(server, None, None, say=lambda line: None, poll_wait=0, roots_provider=lambda: [], home=home)
    assert runner.hello()
    with pytest.raises(KeyboardInterrupt):
        runner.serve()
    assert home.stopped and server.hellos[-1] == {"results": [{"id": "r1", "result": "error"}], "sonnet": {"state": "off"}}


def test_a_runner_that_cannot_run_it_says_so_when_asked():
    server = Server({"id": "r1", "action": "connect"})
    runner = Runner(server, None, None, say=lambda line: None, poll_wait=0, roots_provider=lambda: [])
    with pytest.raises(KeyboardInterrupt):
        runner.serve()
    assert [{"id": "r1", "result": "no_picker"}] in [hello["results"] for hello in server.hellos] and all(hello["sonnet"] is None for hello in server.hellos)
