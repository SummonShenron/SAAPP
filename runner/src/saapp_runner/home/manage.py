"""The runner looking after home Sonnet: installing what it needs, opening the connect window, starting the worker, starting it again if it falls over, and saying how it stands.

THE SERVER CAN ASK FOR FOUR THINGS, by one word: "connect" (opens a window here: nothing is connected unless the person presses Connect in it), "start" and "stop" (what is already connected), and
"forget" (the person disconnected: stop and delete what was kept). It names no project, path, conversation or command. WHAT IS SAID BACK is a state and a reason code, whether it carries a
conversation and the project's folder name, never text from the worker.
"""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .. import projects as project_list
from ..config import home
from ..execute import kill_tree, no_window
from ..service import service_id
from . import store

SDK_VERSION = "0.2.201"          # the one the worker was written against (home_link/requirements.txt: a test holds them together)
ACTIONS = ("connect", "start", "stop", "forget")
STATES = ("off", "installing", "asking", "running", "stopped", "needs_setup", "failed")
RESTART_AFTER = (10.0, 60.0, 300.0)          # seconds before each new try when it falls over; after the last, it is left
STEADY_SECONDS = 600.0                       # one that ran this long starts its count of falls again
INSTALL_LIMIT, WINDOW_LIMIT = 15 * 60.0, 20 * 60.0
KEY_REFUSED, HISTORY_UNUSABLE, ALREADY_RUNNING = 3, 4, 5          # the worker's exit codes (worker.py, __main__.py)
LOG_BYTES = 1_000_000


def console_python(python: Optional[str] = None, windows: Optional[bool] = None) -> str:
    """The Python with a console, beside the windowless one the runner may have started with: pip and the worker write to their output."""
    exe = python or sys.executable
    if (os.name == "nt") if windows is None else windows:
        beside = Path(exe).with_name("python.exe")
        if Path(exe).name.lower() == "pythonw.exe" and beside.exists():
            return str(beside)
    return exe


def sdk_installed() -> bool:
    try:
        from importlib import metadata
        return metadata.version("claude-agent-sdk") == SDK_VERSION
    except Exception:
        return False


def log_path() -> Path:
    return home() / "sonnet.log"


def scratch_path() -> Path:
    """Where the worker the runner starts keeps its copies of the project and of the conversation. One known place, so the runner can delete it after ending a worker, which then cannot do it itself."""
    return Path(tempfile.gettempdir()) / f"sonnet-worker-{service_id()}"


def clear_scratch() -> None:
    def writable(function: Any, target: str, _problem: Any) -> None:          # a copied file keeps "read only", which Windows will not delete
        try:
            os.chmod(target, stat.S_IWRITE)
            function(target)
        except OSError:
            pass

    for _ in range(10):
        shutil.rmtree(scratch_path(), onerror=writable)
        if not scratch_path().exists():
            return
        time.sleep(0.2)          # what was just ended may not have let go yet


def _open_log() -> Any:
    home().mkdir(parents=True, exist_ok=True)
    path = log_path()
    try:
        if path.stat().st_size > LOG_BYTES:
            os.replace(path, path.with_name("sonnet.log.old"))
    except OSError:
        pass
    return open(path, "ab")


def _spawn(argv: List[str], **options: Any) -> "subprocess.Popen[bytes]":
    log = _open_log()
    try:
        return subprocess.Popen(argv, stdout=log, stderr=log, **{**no_window(), **({} if os.name == "nt" else {"start_new_session": True}), **options})
    finally:
        log.close()          # the child has its own handle


def start_install() -> "subprocess.Popen[bytes]":
    return _spawn([console_python(), "-m", "pip", "install", "--disable-pip-version-check", f"claude-agent-sdk=={SDK_VERSION}"], stdin=subprocess.DEVNULL)


class Window:
    """The connect window in its own process. `poll()` is None while it is open, then how it ended."""

    def __init__(self, process: "subprocess.Popen[str]") -> None:
        self.process = process

    def poll(self) -> Optional[str]:
        if self.process.poll() is None:
            return None
        try:
            lines = [line for line in (self.process.stdout.read() if self.process.stdout else "").splitlines() if line.strip()]
            result = json.loads(lines[-1]).get("result") if lines else None
        except (OSError, ValueError, AttributeError):
            result = None
        return result if result in ("connected", "declined", "no_window") else "error"

    def cancel(self) -> None:
        kill_tree(self.process)


def start_window() -> Window:
    from .. import service

    options = {} if os.name == "nt" else {"start_new_session": True}
    return Window(subprocess.Popen([service.python_for_service(), "-m", "saapp_runner", "sonnet-setup"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, **options))


def worker_command(server: str, root: Path, follow: str = "", delay_hours: float = 0) -> List[str]:
    command = [console_python(), "-m", "saapp_runner.home", "--managed", "--url", server, "--project", str(root), "--scratch", str(scratch_path())]
    if follow:
        command += ["--follow", follow] + (["--delay-hours", f"{delay_hours:g}"] if delay_hours else [])
    return command


def start_worker(command: List[str], key: str, token: str) -> "subprocess.Popen[bytes]":
    """Starts the worker and gives it the two secrets on its input, where no list of programs shows them. The input is then left open: the worker stops when it closes, so it does not outlive the runner."""
    process = _spawn(command, stdin=subprocess.PIPE)
    try:
        process.stdin.write((json.dumps({"key": key, "token": token}) + "\n").encode("utf-8"))
        process.stdin.flush()
    except OSError:
        pass          # it has already ended: its exit code says why
    return process


class HomeSonnet:
    def __init__(self, server: str, fetch_key: Callable[[str], str], say: Callable[[str], None] = print, *, roots: Callable[[], List[Path]] = project_list.load,
                 installed: Callable[[], bool] = sdk_installed, install: Callable[[], Any] = start_install, window: Callable[[], Any] = start_window,
                 worker: Callable[[List[str], str, str], Any] = start_worker, kill: Callable[[Any], None] = kill_tree, now: Callable[[], float] = time.monotonic,
                 supported: Optional[Callable[[], bool]] = None) -> None:
        self.server, self._fetch_key, self.say, self._roots = server, fetch_key, say, roots
        supported = supported or store.available
        self._installed, self._install_start, self._window_start, self._worker_start, self._kill, self._now, self._supported = installed, install, window, worker, kill, now, supported
        self.state, self.code = "off", ""
        self._worker: Any = None
        self._installing: Any = None
        self._window: Any = None
        self._request = ""                  # the connect request being worked on
        self._project = ""                  # which project the running worker was started on
        self._since = 0.0                   # when the install, the window or the worker started
        self._falls, self._try_at = 0, 0.0
        self._finished: List[Dict[str, str]] = []          # what became of requests, for the next hello
        self._lock = threading.RLock()
        if supported() and store.load().get("key"):
            self.state = "running" if store.load().get("enabled") else "stopped"          # "running" with no process yet: the first tick starts it

    @property
    def busy(self) -> bool:
        """Whether something is under way that should be looked at again soon."""
        return self.state in ("installing", "asking")

    def results(self) -> List[Dict[str, str]]:
        finished, self._finished = self._finished, []
        return finished

    def report(self) -> Dict[str, Any]:
        kept = store.load()
        name = ""
        if kept.get("project") and self.state != "off":
            name = next((root.name for root in self._safe_roots() if project_list.project_id(root) == kept["project"]), "")
        return {"state": self.state, "code": self.code, "history": bool(kept.get("follow")) and self.state != "off", "project": name}

    def instruct(self, request: Dict[str, Any]) -> None:
        action, request_id = str(request.get("action") or ""), str(request.get("id") or "")
        if action not in ACTIONS or not request_id:
            return
        with self._lock:
            if action == "connect":
                self._connect(request_id)
                return
            if action in ("stop", "start"):
                self._cancel_setup("error")          # what was pressed last wins: a window still open must not undo it a moment later
                self._settle()
            if action == "stop":
                self._end_worker()
                if store.load().get("key"):
                    store.save({"enabled": False})
                    self.state, self.code = "stopped", ""
            elif action == "start":
                if store.load().get("key"):
                    store.save({"enabled": True})
                    self._falls = 0
                    if self._worker is not None and self._worker.poll() is None:
                        self.state, self.code = "running", ""          # already going: starting over it would lose hold of it, and Stop would not reach it
                    else:
                        self._start()
                else:
                    self.state, self.code = "needs_setup", "not_connected"
            elif action == "forget":
                self._cancel_setup("error")
                self._end_worker()
                store.forget()
                clear_scratch()
                self.state, self.code = "off", ""
                self.say("Home Sonnet was disconnected in SAAPP: it was stopped and what this computer kept for it was deleted.")
            self._finished.append({"id": request_id, "result": "done"})

    def tick(self) -> None:
        """Moves whatever is under way one step on. Never raises."""
        with self._lock:
            try:
                if self._installing is not None:
                    self._check_install()
                elif self._window is not None:
                    self._check_window()
                elif self.state == "running":
                    self._check_worker()
            except Exception as problem:          # nothing about home Sonnet may stop the runner
                self.say(f"Home Sonnet: something went wrong ({type(problem).__name__}).")
                self._cancel_setup("error")
                self._end_worker()
                self.state, self.code = "failed", "error"

    def shutdown(self) -> None:
        with self._lock:
            self._cancel_setup("error")          # answered, so SAAPP is not left waiting for a window that is gone
            self._settle()
            self._end_worker()

    # ---- connecting --------------------------------------------------------------------------------------------------------------------------------

    def _connect(self, request_id: str) -> None:
        if self._request == request_id:
            return
        self._cancel_setup("error")
        if not self._supported():
            self._finished.append({"id": request_id, "result": "no_picker"})
            self.state, self.code = "failed", "not_windows"
            return
        self._request = request_id
        if self._installed():
            self._open_window()
            return
        self.say("Home Sonnet: installing what it needs (claude-agent-sdk). This happens once and can take a few minutes.")
        try:
            self._installing, self._since = self._install_start(), self._now()
        except OSError:
            self._give_up("install_failed")
            return
        self.state, self.code = "installing", ""

    def _check_install(self) -> None:
        done = self._installing.poll()
        if done is None:
            if self._now() - self._since > INSTALL_LIMIT:
                self._kill(self._installing)
                self._installing = None
                self._give_up("install_failed")
            return
        self._installing = None
        if done == 0 and self._installed():
            self._open_window()
        else:
            self.say(f"Home Sonnet could not be installed (see {log_path()}).")
            self._give_up("install_failed")

    def _open_window(self) -> None:
        try:
            self._window, self._since = self._window_start(), self._now()
        except OSError:
            self._give_up("no_window", "no_picker")
            return
        self.state, self.code = "asking", ""
        self.say("SAAPP asked to connect home Sonnet. A window on this computer asks you about it.")

    def _check_window(self) -> None:
        result = self._window.poll()
        if result is None:
            if self._now() - self._since <= WINDOW_LIMIT:
                return
            self._window.cancel()
            result = "declined"
        self._window = None
        if result != "connected":
            self._give_up({"declined": "declined", "no_window": "no_window"}.get(result, "error"), {"declined": "declined", "no_window": "no_picker"}.get(result, "error"))
            return
        request_id = self._request
        try:
            key = self._fetch_key(request_id)          # only now, after the person's yes here
            store.promote({"key": key, "enabled": True})
        except Exception:
            self._give_up("no_key")
            return
        self._request = ""
        self._end_worker()
        self._falls = 0
        self._start()
        self._finished.append({"id": request_id, "result": "connected" if self.state == "running" else "error"})

    def _give_up(self, code: str, result: str = "error") -> None:
        """A connect that did not happen. What was connected before carries on."""
        store.discard()
        if self._request:
            self._finished.append({"id": self._request, "result": result})
            self._request = ""
        if self._worker is not None and self._worker.poll() is None:
            self.state, self.code = "running", code
        elif store.load().get("key"):
            self.state, self.code = "stopped" if not store.load().get("enabled") else "running", code
        else:
            self.state, self.code = ("off" if code == "declined" else "failed"), "" if code == "declined" else code

    def _cancel_setup(self, result: str = "") -> None:
        if self._installing is not None:
            self._kill(self._installing)
        if self._window is not None:
            self._window.cancel()
        store.discard()
        if self._request and result:
            self._finished.append({"id": self._request, "result": result})
        self._installing, self._window, self._request = None, None, ""

    def _settle(self) -> None:
        """Where it stands once a connect is called off: whatever was kept before."""
        if self.state in ("installing", "asking"):
            kept = store.load()
            self.state, self.code = ("running" if kept.get("enabled") else "stopped") if kept.get("key") else "off", ""

    # ---- the worker --------------------------------------------------------------------------------------------------------------------------------

    def _safe_roots(self) -> List[Path]:
        try:
            return list(self._roots())
        except Exception:
            return []

    def _project_gone(self) -> bool:
        try:
            roots = list(self._roots())
        except Exception:          # a list that cannot be read just now says nothing about what was removed
            return False
        return all(project_list.project_id(one) != self._project for one in roots)

    def _start(self) -> None:
        kept = store.load()
        key, token = store.secret("key"), store.secret("token")
        root = next((one for one in self._safe_roots() if project_list.project_id(one) == kept.get("project") and one.is_dir()), None)
        if not key or not token:
            self.state, self.code = "needs_setup", "token_unreadable"
        elif root is None:
            self.state, self.code = "needs_setup", "no_project"
        elif not self._installed():
            self.state, self.code = "needs_setup", "not_installed"
        else:
            command = worker_command(self.server, root, str(kept.get("follow") or ""), float(kept.get("delay_hours") or 0))
            try:
                self._worker, self._since, self._project = self._worker_start(command, key, token), self._now(), str(kept.get("project"))
            except OSError:
                self.state, self.code = "failed", "crashed"
                return
            self.state, self.code = "running", ""

    def _check_worker(self) -> None:
        if self._worker is None:
            if self._now() >= self._try_at:
                self._start()
            return
        done = self._worker.poll()
        if done is None:
            if self._project_gone():
                self._end_worker()
                self.state, self.code = "needs_setup", "no_project"
                self.say("Home Sonnet stopped: the project it was reading is no longer on this runner. Connect it again in SAAPP.")
            return
        ran, self._worker = self._now() - self._since, None
        if done != ALREADY_RUNNING:          # then the folder is the other one's
            clear_scratch()
        if done == KEY_REFUSED:
            self.state, self.code = "needs_setup", "key_refused"
            store.save({"enabled": False})
            self.say("Home Sonnet stopped: SAAPP no longer accepts its key. Connect it again in SAAPP.")
        elif done == HISTORY_UNUSABLE:
            self.state, self.code = "needs_setup", "history"
            store.save({"enabled": False})
            self.say("Home Sonnet stopped: the conversation it was to carry cannot be used. Connect it again in SAAPP and choose.")
        else:
            if ran >= STEADY_SECONDS:
                self._falls = 0
            if self._falls >= len(RESTART_AFTER):
                self.state, self.code = "failed", "crashed"
                self.say(f"Home Sonnet keeps stopping, so it was left (see {log_path()}). Press Start in SAAPP to try again.")
                return
            self._try_at = self._now() + (RESTART_AFTER[-1] if done == ALREADY_RUNNING else RESTART_AFTER[self._falls])
            self._falls += done != ALREADY_RUNNING
            self.code = "restarting"

    def _end_worker(self) -> None:
        worker, self._worker = self._worker, None
        if worker is not None:
            alive = worker.poll() is None
            self._kill(worker)
            if alive:
                clear_scratch()          # killed, so it did not tidy up after itself
        self._try_at = 0.0
