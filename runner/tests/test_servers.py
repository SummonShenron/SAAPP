"""A project's own server, kept running between jobs (saapp_runner/servers.py), with real stand-in server processes."""
import json
import socket
import sys
import threading
import time

import pytest

from saapp_runner import servers as servers_module
from saapp_runner.servers import ServerManager, detect, find_port, load_launch, says_exposed, servers_of

# A stand-in dev server: picks a free port, prints the line a real one prints, and serves until it is killed.
SERVER = (
    "import http.server, socketserver, sys\n"
    "class H(http.server.BaseHTTPRequestHandler):\n"
    "    def do_GET(self):\n"
    "        self.send_response(200); self.end_headers(); self.wfile.write(b'ok')\n"
    "    def log_message(self, *a): pass\n"
    "s = socketserver.TCPServer(('127.0.0.1', 0), H)\n"
    "print('  VITE v5  ready'); print('  Local: http://localhost:%d/' % s.server_address[1], flush=True)\n"
    "s.serve_forever()\n"
)


def words():
    return [sys.executable, "-u", "-c", SERVER]


def listening(port):
    with socket.socket() as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def wait_closed(port, seconds=5):
    deadline = time.monotonic() + seconds
    while listening(port) and time.monotonic() < deadline:
        time.sleep(0.1)
    return not listening(port)


@pytest.fixture()
def manager():
    manager = ServerManager(idle_seconds=60, port_wait=20)
    yield manager
    manager.stop_all()


def test_a_project_offers_npm_run_dev_or_start_by_name_from_its_own_package_file(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({"scripts": {"dev": "vite", "start": "node x", "test": "t"}}), encoding="utf-8")
    assert detect(tmp_path) == {"dev": ["npm", "run", "dev"]}
    (tmp_path / "package.json").write_text(json.dumps({"scripts": {"start": "node x"}}), encoding="utf-8")
    assert detect(tmp_path) == {"start": ["npm", "start"]}
    for body in ('{"scripts": {"test": "t"}}', "{}", "not json", '{"scripts": "oops"}', "[]"):
        (tmp_path / "package.json").write_text(body, encoding="utf-8")
        assert detect(tmp_path) == {}
    assert detect(tmp_path / "missing") == {}


@pytest.mark.parametrize("output, port", [
    ("  VITE v5.4.0  ready in 300 ms\n\n  \x1b[32m➜\x1b[39m  Local:   http://localhost:5173/\n", 5173),
    ("Running on http://127.0.0.1:5000\nPress CTRL+C to quit", 5000),
    ("ready - started server on 0.0.0.0:3000, url: http://localhost:3000", 3000),
    ("Server listening on port 8080", 8080),
    ("Local: http://[::1]:4321/", 4321),
    ("nothing useful here", None), ("", None), (None, None), ("listening on port 99999", None),
])
def test_the_port_is_read_from_what_the_server_prints(output, port):
    assert find_port(output) == port


def test_the_output_says_whether_other_computers_can_reach_the_server():
    assert says_exposed("  Local:   http://localhost:5173/\n  Network: http://192.168.1.20:5173/") is True
    assert says_exposed("Listening on 0.0.0.0:3000") is True
    assert says_exposed("  Local:   http://localhost:5173/\n  Network: use --host to expose") is False
    assert says_exposed("Running on http://127.0.0.1:5000") is False


def test_it_starts_waits_for_the_port_and_the_server_really_answers(manager, tmp_path):
    result = manager.start("p1", tmp_path, "dev", words())
    assert result["status"] == "running" and result["name"] == "dev" and result["exposed"] is False and "Local: http://localhost:" in result["output_tail"]
    port = result["port"]
    assert listening(port) and manager.port_of("p1") == port and manager.status("p1")["port"] == port
    assert manager.start("p1", tmp_path, "dev", words())["port"] == port, "the same server is not started twice"


def test_stopping_really_ends_the_process_and_frees_the_port(manager, tmp_path):
    port = manager.start("p1", tmp_path, "dev", words())["port"]
    assert manager.stop("p1") is True and manager.stop("p1") is False
    assert wait_closed(port) and manager.status("p1") is None and manager.port_of("p1") is None


def test_a_server_that_exits_by_itself_reports_its_exit_code_and_what_it_printed(manager, tmp_path):
    result = manager.start("p1", tmp_path, "dev", [sys.executable, "-c", "import sys; print('Error: port in use'); sys.exit(3)"])
    assert result["status"] == "exited" and result["exit_code"] == 3 and "port in use" in result["output_tail"] and manager.status("p1") is None


def test_a_server_that_never_says_its_port_is_stopped_and_reported(tmp_path):
    manager = ServerManager(port_wait=1.5)
    result = manager.start("p1", tmp_path, "dev", [sys.executable, "-u", "-c", "import time; print('starting...'); time.sleep(60)"])
    assert result["status"] == "no_port" and "starting..." in result["output_tail"] and manager.status("p1") is None


def test_a_missing_program_is_a_plain_answer_not_an_exception(manager, tmp_path):
    result = manager.start("p1", tmp_path, "dev", ["definitely-not-a-program-xyz", "run"])
    assert result["status"] == "exited" and "not found" in result["output_tail"]


def test_cancelling_while_it_starts_stops_it(tmp_path):
    manager = ServerManager(port_wait=20)
    cancel = threading.Event()
    threading.Timer(0.8, cancel.set).start()
    result = manager.start("p1", tmp_path, "dev", [sys.executable, "-u", "-c", "import time; print('starting...'); time.sleep(60)"], cancel=cancel)
    assert result == {"status": "cancelled"} and manager.status("p1") is None


def test_a_server_nobody_uses_is_stopped_after_the_idle_limit_and_using_it_keeps_it(manager, tmp_path):
    manager.idle_seconds = 100
    port = manager.start("p1", tmp_path, "dev", words())["port"]
    assert manager.sweep(time.monotonic() + 50) == [] and listening(port)
    manager.touch("p1")
    assert manager.sweep(time.monotonic() + 99) == [] and listening(port)
    assert manager.sweep(time.monotonic() + 101) == ["p1"]
    assert wait_closed(port)


def test_a_project_keeps_several_servers_running_and_stopping_one_leaves_the_others(manager, tmp_path):
    front = manager.start("p1", tmp_path, "frontend", words())["port"]
    back = manager.start("p1", tmp_path, "backend", words())["port"]
    other = manager.start("p2", tmp_path, "dev", words())["port"]
    assert len({front, back, other}) == 3 and listening(front) and listening(back) and listening(other), "starting one never stops another"
    assert sorted(manager.ports_of("p1")) == sorted([front, back]) and manager.ports_of("p2") == [other]
    assert manager.port_of("p1") == back and manager.port_of("p1", "frontend") == front, "the newest by default, or the one named"
    assert manager.start("p1", tmp_path, "frontend", words())["port"] == front, "the same one is not started twice"
    assert manager.stop("p1", "backend") is True and wait_closed(back) and listening(front) and listening(other)
    assert manager.stop("p1", "backend") is False
    assert manager.stop("p1") is True and wait_closed(front) and listening(other)
    assert manager.stop_all() == 1


def test_a_project_keeps_at_most_three_servers(manager, tmp_path):
    for name in ("a", "b", "c"):
        assert manager.start("p1", tmp_path, name, words())["status"] == "running"
    refused = manager.start("p1", tmp_path, "d", words())
    assert refused["status"] == "too_many" and sorted(refused["running"]) == ["a", "b", "c"] and len(manager.ports_of("p1")) == 3
    assert manager.start("p2", tmp_path, "d", words())["status"] == "running", "the limit is per project"


# A stand-in server on a port it is TOLD, printing nothing about it: a launch file's port is what is waited on.
QUIET = (
    "import http.server, socketserver, sys, os\n"
    "class H(http.server.BaseHTTPRequestHandler):\n"
    "    def do_GET(self):\n"
    "        self.send_response(200); self.end_headers(); self.wfile.write(os.getcwd().encode())\n"
    "    def log_message(self, *a): pass\n"
    "s = socketserver.TCPServer(('127.0.0.1', int(sys.argv[1])), H)\n"
    "print('cwd=' + os.getcwd(), flush=True)\n"
    "s.serve_forever()\n"
)


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_a_named_port_is_waited_on_even_when_the_server_never_prints_it_and_runs_in_its_cwd(manager, tmp_path):
    (tmp_path / "web").mkdir()
    port = free_port()
    result = manager.start("p1", tmp_path, "web", [sys.executable, "-u", "-c", QUIET, str(port)], port=port, cwd="web")
    assert result["status"] == "running" and result["port"] == port and listening(port)
    assert "cwd=" + str((tmp_path / "web").resolve()) in result["output_tail"]


def test_a_named_port_already_in_use_is_not_started_over_it(manager, tmp_path):
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]
        result = manager.start("p1", tmp_path, "web", [sys.executable, "-u", "-c", QUIET, str(port)], port=port)
    assert result["status"] == "in_use" and result["port"] == port and manager.ports_of("p1") == []


def test_a_program_named_by_a_relative_path_runs_from_the_project_and_one_outside_it_never_runs(manager, tmp_path):
    venv = __import__("pathlib").Path(sys.executable).parent
    port = free_port()
    result = manager.start("p1", venv, "web", ["./" + __import__("pathlib").Path(sys.executable).name, "-u", "-c", QUIET, str(port)], port=port)
    assert result["status"] == "running"
    outside = manager.start("p2", tmp_path, "web", ["../escape/python.exe", "-c", "print(1)"], port=free_port())
    assert outside["status"] == "exited" and "not inside the project" in outside["output_tail"]
    assert manager.start("p3", tmp_path, "web", [sys.executable, "-c", "print(1)"], cwd="../elsewhere")["status"] == "exited"


# ---- the launch file -------------------------------------------------------------------------------------------------------------------------------------

def launch(root, configurations, where=".sonic/launch.json"):
    path = root / where
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": "0.0.1", "configurations": configurations}), encoding="utf-8")


def test_the_sonic_launch_file_wins_then_the_claude_one_then_the_package_file(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({"scripts": {"dev": "vite"}}), encoding="utf-8")
    assert servers_of(tmp_path) == {"dev": {"words": ["npm", "run", "dev"], "port": None, "cwd": "", "source": "package.json", "hosts": []}}
    launch(tmp_path, [{"name": "local-backend", "runtimeExecutable": ".venv/Scripts/python.exe", "runtimeArgs": ["-m", "uvicorn", "app:app", "--port", "8000"], "port": 8000}], ".claude/launch.json")
    assert servers_of(tmp_path) == {"local-backend": {"words": [".venv/Scripts/python.exe", "-m", "uvicorn", "app:app", "--port", "8000"], "port": 8000, "cwd": "", "source": ".claude/launch.json", "hosts": []}}
    launch(tmp_path, [{"name": "Web", "runtimeExecutable": "npm", "runtimeArgs": ["run", "dev"], "port": 5173, "cwd": "local"}])
    assert servers_of(tmp_path) == {"web": {"words": ["npm", "run", "dev"], "port": 5173, "cwd": "local", "source": ".sonic/launch.json", "hosts": []}}
    assert detect(tmp_path) == {"web": ["npm", "run", "dev"]}


def test_a_broken_launch_file_gives_no_servers_rather_than_a_guess(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({"scripts": {"dev": "vite"}}), encoding="utf-8")
    (tmp_path / ".sonic").mkdir()
    for body in ("not json", "[]", '{"configurations": "oops"}', "{}"):
        (tmp_path / ".sonic" / "launch.json").write_text(body, encoding="utf-8")
        assert servers_of(tmp_path) == {} and load_launch(tmp_path)[1] == ".sonic/launch.json", body


@pytest.mark.parametrize("bad", [
    {"name": "", "runtimeExecutable": "npm"},
    {"name": "has space", "runtimeExecutable": "npm"},
    {"name": "x" * 33, "runtimeExecutable": "npm"},
    {"name": "web"},
    {"name": "web", "runtimeExecutable": "  "},
    {"name": "web", "runtimeExecutable": "npm", "runtimeArgs": "run dev"},
    {"name": "web", "runtimeExecutable": "npm", "runtimeArgs": [1]},
    {"name": "web", "runtimeExecutable": "npm", "runtimeArgs": ["x"] * 41},
    {"name": "web", "runtimeExecutable": "npm", "runtimeArgs": ["x" * 501]},
    {"name": "web", "runtimeExecutable": "npm", "port": 0},
    {"name": "web", "runtimeExecutable": "npm", "port": 70000},
    {"name": "web", "runtimeExecutable": "npm", "port": "5173"},
    {"name": "web", "runtimeExecutable": "npm", "port": True},
    {"name": "web", "runtimeExecutable": "npm", "cwd": "../outside"},
    {"name": "web", "runtimeExecutable": "npm", "cwd": "C:/Windows"},
    {"name": "web", "runtimeExecutable": "../outside/run.exe"},
    {"name": "web", "runtimeExecutable": "npm", "allowHosts": "x.clerk.accounts.dev"},
    {"name": "web", "runtimeExecutable": "npm", "allowHosts": ["https://x.clerk.accounts.dev"]},
    {"name": "web", "runtimeExecutable": "npm", "allowHosts": ["*.clerk.accounts.dev"]},
    {"name": "web", "runtimeExecutable": "npm", "allowHosts": ["a.example.com"] * 6},
    "not an object",
])
def test_a_configuration_that_is_not_acceptable_is_left_out_and_the_good_ones_stay(tmp_path, bad):
    launch(tmp_path, [bad, {"name": "good", "runtimeExecutable": "npm", "runtimeArgs": ["start"]}])
    assert list(servers_of(tmp_path)) == ["good"]


def test_at_most_ten_servers_are_listed_and_a_repeated_name_keeps_the_first(tmp_path):
    launch(tmp_path, [{"name": "web", "runtimeExecutable": "first"}, {"name": "web", "runtimeExecutable": "second"}] + [{"name": f"s{i}", "runtimeExecutable": "npm"} for i in range(20)])
    found = servers_of(tmp_path)
    assert len(found) == servers_module.MAX_LISTED and found["web"]["words"] == ["first"]



def test_the_server_is_told_not_to_open_a_browser_and_does_not_see_ci(manager, tmp_path):
    script = "import os; print('BROWSER=' + os.environ.get('BROWSER', '') + ' CI=' + os.environ.get('CI', 'unset'), flush=True); import time; time.sleep(30)"
    manager.port_wait = 2
    result = manager.start("p1", tmp_path, "dev", [sys.executable, "-u", "-c", script])
    assert result["status"] == "no_port" and "BROWSER=none CI=unset" in result["output_tail"]


def test_fake_keys_reach_the_server_only_when_asked(manager, tmp_path):
    script = "import os; print('KEY=' + os.environ.get('GOOGLE_API_KEY', 'none'), flush=True); import time; time.sleep(30)"
    manager.port_wait = 2
    assert "KEY=test-not-real" in manager.start("p1", tmp_path, "dev", [sys.executable, "-u", "-c", script], {"GOOGLE_API_KEY": "test-not-real"})["output_tail"]
    assert "KEY=none" in manager.start("p2", tmp_path, "dev", [sys.executable, "-u", "-c", script])["output_tail"]


def test_a_launch_files_outside_hosts_are_read_and_kept_by_the_server_that_was_started_with_them(manager, tmp_path):
    launch(tmp_path, [{"name": "web", "runtimeExecutable": "npm", "runtimeArgs": ["run", "dev"], "allowHosts": ["X.Clerk.Accounts.Dev", "x.clerk.accounts.dev", "fonts.example.com"]}])
    assert servers_of(tmp_path)["web"]["hosts"] == ["x.clerk.accounts.dev", "fonts.example.com"], "lower-cased, no repeats"
    manager.start("p1", tmp_path, "front", words(), hosts=["x.clerk.accounts.dev"])
    manager.start("p1", tmp_path, "back", words())
    other = manager.start("p2", tmp_path, "dev", words(), hosts=["other.example.com"])
    assert manager.hosts_of("p1") == ["x.clerk.accounts.dev"] and manager.hosts_of("p2") == ["other.example.com"], "per project, only what each server was started with"
    manager.stop("p1", "front")
    assert manager.hosts_of("p1") == [], "a stopped server's hosts go with it"
    assert other["status"] == "running"
