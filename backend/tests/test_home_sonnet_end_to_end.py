"""Home Sonnet from the button to a running worker, over real HTTP: app.py's own routes, the real runner loop and a real worker process.

What stands in: the database, the signed-in person, the window a person would press Connect in, the install, and the Claude SDK (nothing here reaches a model). Every message between the three programs
is the real one, which is what caught nothing when each side was tested alone: the server marked a request as given and then held the answer back.
"""
import json
import pathlib
import subprocess
import threading
import time
import urllib.request

import pytest
import uvicorn

from backend.auth import isolation_auth as ia
from backend.tests.fake_runner_db import FakeDB
from backend.tests.import_app import import_app
from backend.utils import runner_jobs as rj
from backend.utils import sonnet_link as sl

app_module = import_app()

from saapp_runner import projects  # noqa: E402
from saapp_runner.client import Client  # noqa: E402
from saapp_runner.home import manage, setup_window, store  # noqa: E402
from saapp_runner.loop import Runner  # noqa: E402

SRC = pathlib.Path(__file__).resolve().parents[2] / "runner" / "src"
PERSON, TOKEN = "jack@example.com", "sk-test-oat01-not-a-real-token"


def until(true, what, seconds=40):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if true():
            return
        time.sleep(0.2)
    pytest.fail(f"never happened: {what}")


@pytest.fixture()
def world(tmp_path, monkeypatch):
    db = FakeDB()
    monkeypatch.setattr(app_module, "get_db", lambda: db)
    monkeypatch.setattr(app_module, "load_directory", lambda: {})
    monkeypatch.setattr(app_module, "is_global_admin", lambda directory, username: username == PERSON)
    app_module.app.dependency_overrides[ia.get_member_user] = lambda: {"sub": PERSON}
    sl.forget_allowed()

    # this computer: its own home folder, a git project, and an empty stand-in for the SDK the real worker imports
    user, sdk, project = tmp_path / "user", tmp_path / "sdk", tmp_path / "my-app"
    for folder in (user, sdk, project):
        folder.mkdir()
    (sdk / "claude_agent_sdk.py").write_text("", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(project)], check=True)
    for name, value in (("SAAPP_RUNNER_HOME", str(tmp_path / "runner-home")), ("HOME", str(user)), ("USERPROFILE", str(user)), ("PYTHONPATH", f"{SRC}{__import__('os').pathsep}{sdk}")):
        monkeypatch.setenv(name, value)
    if not store.available():          # DPAPI is Windows; elsewhere a stand-in, so the rest of the path is still run
        monkeypatch.setattr(store, "available", lambda: True)
        monkeypatch.setattr(store, "_dpapi", lambda data, protect: data[::-1])

    server = uvicorn.Server(uvicorn.Config(app_module.app, host="127.0.0.1", port=0, lifespan="off", log_level="critical", timeout_graceful_shutdown=1))
    serving = threading.Thread(target=server.run, daemon=True)
    serving.start()
    until(lambda: server.started, "the server starting")
    url = f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"

    made = rj.exchange_pairing(db, rj.create_pairing(db, PERSON, "laptop")["code"])
    client = Client(url, made["key"])
    workers = []

    class PressedConnect:
        """The window, with the person's press: the real rules and the real store, no tkinter."""

        def __init__(self):
            listed = [{"id": projects.project_id(project), "name": project.name, "root": str(project)}]
            self.result = setup_window.run_window(listed, ui=lambda **given: {"token": TOKEN, "project": listed[0]["id"], "follow": "", "delay": "0"}, recent=lambda root: [])["result"]

        def poll(self):
            return self.result

        def cancel(self):
            pass

    def start_worker(command, key, token):
        workers.append(manage.start_worker(command, key, token))
        return workers[-1]

    home = manage.HomeSonnet(url, client.sonnet_key, lambda line: None, roots=lambda: [project], installed=lambda: True, window=PressedConnect, worker=start_worker)
    runner = Runner(client, None, None, say=lambda line: None, poll_wait=2, roots_provider=lambda: [project], home=home)
    assert runner.hello()
    running = threading.Thread(target=runner.serve, daemon=True)
    running.start()

    def post(path, body=None):
        request = urllib.request.Request(url + path, data=json.dumps(body or {}).encode(), headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(request, timeout=30) as answer:
            return json.load(answer)

    try:
        yield type("World", (), {"db": db, "post": staticmethod(post), "runner_id": rj.authenticate(db, made["key"])["_id"], "workers": workers})
    finally:
        runner.stop.set()
        running.join(30)
        for process in workers:
            if process.poll() is None:
                process.kill()
        server.should_exit = True
        serving.join(15)
        app_module.app.dependency_overrides.clear()
        sl.forget_allowed()


def test_connect_stop_start_and_disconnect_reach_the_computer_and_the_worker(world):
    said = lambda: next(one for one in rj.runners_for(world.db, PERSON) if one["id"] == world.runner_id)["sonnet"] or {}
    ask = lambda action: world.post(f"/api/runner/runners/{world.runner_id}/sonnet", {"action": action})

    ask("connect")
    until(lambda: said().get("state") == "running", "connecting")
    assert said() == {"state": "running", "code": "", "history": False, "project": "my-app"}
    until(lambda: sl.status(world.db, PERSON)["connected"], "the worker reaching SAAPP with the key it was given")
    first = world.workers[0]
    assert first.poll() is None and manage.scratch_path().exists()

    ask("stop")
    until(lambda: said().get("state") == "stopped" and first.poll() is not None, "stopping")
    assert not manage.scratch_path().exists()

    ask("start")
    until(lambda: said().get("state") == "running" and len(world.workers) == 2, "starting again")

    world.post("/api/sonnet/disconnect")
    until(lambda: said().get("state") == "off" and world.workers[1].poll() is not None, "disconnecting")
    assert not store.path().exists() and not manage.scratch_path().exists() and sl.status(world.db, PERSON)["has_key"] is False
