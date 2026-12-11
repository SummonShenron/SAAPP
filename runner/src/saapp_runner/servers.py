"""Background servers: a project's own dev server (`npm run dev`), started on the person's say-so and kept running so a page can be looked at.

WHY THIS IS NOT A CHECK. A check has a time limit and is killed when it ends; a dev server never ends. So the runner keeps this process itself, one per project, and stops it on request, after it has sat
unused for a while, and when the runner stops.

THE COMMAND COMES FROM THE PROJECT'S OWN FILES, NEVER FROM THE SERVER. `servers_of` reads, in this order and stopping at the first that exists: `.sonic/launch.json`, `.claude/launch.json` (the same format:
{"configurations": [{"name", "runtimeExecutable", "runtimeArgs", "port", "cwd"}]}), or `package.json` (`npm run dev`, else `npm start`). SAAPP can ask for a server by NAME and nothing else. It is the same
trust as running the project's tests: it runs the person's own programs with their own privileges, which is why it is approved on a card that shows the exact command first. A program named by a path must be
inside the project, and so must a `cwd`.

SEVERAL AT ONCE. A project may keep up to MAX_RUNNING servers running together (a frontend and the backend it calls); starting one never stops another.

NOTHING HERE LISTENS. The runner opens no port. Whether the dev server itself is open to the person's network is the project's own configuration; when its output says so (a "Network:" address, or
0.0.0.0) the result says so too, so the card can warn.
"""
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import execute, localpage

IDLE_SECONDS = 30 * 60
LAUNCH_FILES = (".sonic/launch.json", ".claude/launch.json")
MAX_LISTED = 10                # servers read from a launch file
MAX_RUNNING = 3                # servers one project keeps running at once
MAX_ARGS, MAX_ARG_CHARS = 40, 500
_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")      # the server's own rule for a name (backend/utils/runner_jobs.py clean_check_name)
PORT_WAIT_SECONDS = 60.0
TAIL_CHARS = 4000

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_ADDRESS_RE = re.compile(r"https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1?\]):(\d{2,5})", re.IGNORECASE)
_PORT_WORDS_RE = re.compile(r"(?:listening on|running on|started on|ready on|port)\D{0,12}(\d{4,5})", re.IGNORECASE)
_EXPOSED_RE = re.compile(r"Network:\s+https?://|0\.0\.0\.0:\d|on all (?:addresses|interfaces)", re.IGNORECASE)


def _absolute(text: str) -> bool:
    return Path(text).is_absolute() or (len(text) > 1 and text[1] == ":")


def inside(root: Path, relative: Any) -> Optional[Path]:
    """`relative` resolved inside the project, or None when it is absolute, empty or leads out of it. Pure apart from resolving links."""
    text = str(relative or "").strip()
    if not text or "\x00" in text:
        return None
    if _absolute(text):
        return None
    base = Path(root).resolve()
    try:
        found = (base / text).resolve()
        found.relative_to(base)
    except (OSError, ValueError):
        return None
    return found


def _launch_entry(root: Path, item: Any, source: str) -> Optional[Dict[str, Any]]:
    """One configuration of a launch file, checked, or None when any part of it is not acceptable (it is then left out, not guessed at)."""
    if not isinstance(item, dict):
        return None
    name = str(item.get("name") or "").strip().lower()
    program, args, port, cwd = item.get("runtimeExecutable"), item.get("runtimeArgs", []), item.get("port"), item.get("cwd")
    try:
        hosts = localpage.clean_hosts(item.get("allowHosts"))        # outside hosts its pages need (a sign-in script, say): reached only in its own preview session, over https
    except localpage.LookRefused:
        return None
    if not _NAME_RE.match(name) or not isinstance(program, str) or not program.strip() or len(program) > 300 or "\x00" in program:
        return None
    if not isinstance(args, list) or len(args) > MAX_ARGS or not all(isinstance(a, str) and len(a) <= MAX_ARG_CHARS and "\x00" not in a for a in args):
        return None
    if port is not None and (isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535):
        return None
    if cwd is not None and (not isinstance(cwd, str) or inside(root, cwd) is None):
        return None
    if ("/" in program or "\\" in program) and not _absolute(program.strip()) and inside(root, program) is None:
        return None                                                   # a relative path must stay in the project (an absolute one is the person's own choice, like a name on the PATH)
    return {"words": [program.strip(), *args], "port": port, "cwd": (cwd or "").strip(), "source": source, "hosts": hosts}


def load_launch(root: Path) -> Tuple[Dict[str, Dict[str, Any]], str]:
    """({name: {"words", "port", "cwd", "source", "hosts"}}, the file read) from the first launch file that exists, or ({}, "") when there is none. A file that cannot be read gives no servers (the
    package.json is NOT used instead: the person said what to run, so nothing else is guessed). Nothing is run to read it."""
    for relative in LAUNCH_FILES:
        path = Path(root) / relative
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError):
            return {}, relative
        configs = data.get("configurations") if isinstance(data, dict) else None
        found: Dict[str, Dict[str, Any]] = {}
        for item in configs if isinstance(configs, list) else []:
            entry = _launch_entry(root, item, relative)
            name = str((item or {}).get("name") or "").strip().lower() if isinstance(item, dict) else ""
            if entry and name not in found:
                found[name] = entry
            if len(found) >= MAX_LISTED:
                break
        return found, relative
    return {}, ""


def servers_of(root: Path) -> Dict[str, Dict[str, Any]]:
    """Every server this project can start, {name: {"words", "port", "cwd", "source", "hosts"}}: from its launch file when it has one, else from its package.json (no hosts)."""
    found, source = load_launch(root)
    if source:
        return found
    return {name: {"words": words, "port": None, "cwd": "", "source": "package.json", "hosts": []} for name, words in _from_package(root).items()}


def detect(root: Path) -> Dict[str, List[str]]:
    """The servers this project can start, {name: words}. Nothing is run to find them."""
    return {name: entry["words"] for name, entry in servers_of(root).items()}


def _from_package(root: Path) -> Dict[str, List[str]]:
    """`dev` for `npm run dev`, else `start` for `npm start`, from the project's package.json."""
    try:
        scripts = json.loads((Path(root) / "package.json").read_text(encoding="utf-8", errors="replace")).get("scripts") or {}
    except (OSError, ValueError, AttributeError):
        return {}
    if not isinstance(scripts, dict):
        return {}
    if "dev" in scripts:
        return {"dev": ["npm", "run", "dev"]}
    if "start" in scripts:
        return {"start": ["npm", "start"]}
    return {}


def find_port(text: str) -> Optional[int]:
    """The port a server's output says it is on ("Local: http://localhost:5173/", "Running on http://127.0.0.1:5000", "listening on port 3000"), or None. Pure."""
    clean = _ANSI_RE.sub("", text or "")
    match = _ADDRESS_RE.search(clean) or _PORT_WORDS_RE.search(clean)
    if not match:
        return None
    port = int(match.group(1))
    return port if 1 <= port <= 65535 else None


def says_exposed(text: str) -> bool:
    """Whether the output says the server is reachable from other computers, not only this one. Pure."""
    return bool(_EXPOSED_RE.search(_ANSI_RE.sub("", text or "")))


def accepts_connections(port: int) -> bool:
    """Whether something on this machine accepts a connection on the port (a server may listen on IPv4 or IPv6 only)."""
    for host in ("127.0.0.1", "::1"):
        try:
            with socket.create_connection((host, port), timeout=0.5):
                return True
        except OSError:
            continue
    return False


class _Server:
    def __init__(self, name: str, proc: "subprocess.Popen[bytes]") -> None:
        self.name, self.proc, self.port, self.exposed = name, proc, None, False
        self.hosts: List[str] = []           # the outside hosts its launch file named when it was STARTED (what the card the person approved showed), not as the file says now
        self.text, self.lock = "", threading.Lock()
        self.started = self.last_used = time.monotonic()

    def add(self, piece: str) -> None:
        with self.lock:
            self.text = (self.text + piece)[-TAIL_CHARS * 3:]

    def tail(self) -> str:
        with self.lock:
            return _ANSI_RE.sub("", self.text)[-TAIL_CHARS:]


class ServerManager:
    """The servers this runner keeps, by (project id, server name)."""

    def __init__(self, idle_seconds: float = IDLE_SECONDS, port_wait: float = PORT_WAIT_SECONDS, ready: Callable[[int], bool] = accepts_connections) -> None:
        self.idle_seconds, self.port_wait, self._ready = idle_seconds, port_wait, ready
        self._servers: Dict[Tuple[str, str], _Server] = {}
        self._lock = threading.Lock()

    def _of(self, project_id: str) -> List[Tuple[Tuple[str, str], _Server]]:
        """The project's servers, newest first."""
        with self._lock:
            items = [(key, server) for key, server in self._servers.items() if key[0] == project_id]
        return sorted(items, key=lambda pair: pair[1].started, reverse=True)

    # ---- starting ------------------------------------------------------------------------------------------------------------------------------

    def start(self, project_id: str, root: Path, name: str, words: List[str], env: Optional[Dict[str, str]] = None, cancel: Optional[threading.Event] = None, *,
              port: Optional[int] = None, cwd: str = "", hosts: Optional[List[str]] = None) -> Dict[str, Any]:
        """Starts the server and waits (up to `port_wait` seconds) until it accepts connections: on `port` when its launch file names one, else on the port its output says. Returns {"status": "running",
        "port", "name", "exposed", "output_tail"}, or {"status": "exited", "exit_code", "output_tail"} when it stopped by itself, {"status": "no_port", "output_tail"} when it never said where it listens
        (it is stopped), {"status": "in_use", "port"} when its named port is already taken before it starts, {"status": "too_many", "running": [names]} when the project already keeps MAX_RUNNING, or
        {"status": "cancelled"}. The same server already running is returned as it is; others of the project keep running. Never raises."""
        key = (project_id, name)
        try:
            with self._lock:
                running = self._servers.get(key)
            if running is not None and running.proc.poll() is None:
                if running.port:
                    running.last_used = time.monotonic()
                    return self._running(running)
                self.stop(project_id, name)
            alive = [server.name for _, server in self._of(project_id) if server.proc.poll() is None]
            if len(alive) >= MAX_RUNNING:
                return {"status": "too_many", "running": alive, "output_tail": ""}
            if port is not None and self._ready(port):
                return {"status": "in_use", "port": port, "output_tail": f"Something on this computer is already using port {port}."}
            folder = inside(root, cwd) if cwd else Path(root)
            if folder is None:
                return {"status": "exited", "exit_code": None, "output_tail": "its cwd is not a folder inside the project"}
            merged = execute.clean_env(env)
            merged.pop("CI", None)                                   # a dev server run with CI set can treat warnings as errors
            merged.update({"BROWSER": "none", "FORCE_COLOR": "0"})   # and must not open a window of its own
            if ("/" in words[0] or "\\" in words[0]) and not _absolute(words[0]):
                local = inside(root, words[0])                       # a program of the project's own (.venv/Scripts/python.exe), never one outside it
                if local is None:
                    return {"status": "exited", "exit_code": None, "output_tail": "its program is not inside the project"}
                program = str(local)
            else:
                program = shutil.which(words[0], path=merged.get("PATH")) or words[0]
            kwargs: Dict[str, Any] = {"cwd": str(folder), "env": merged, "stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE, "stderr": subprocess.STDOUT}
            if os.name != "nt":
                kwargs["start_new_session"] = True
            kwargs.update(execute.no_window())
            try:
                proc = subprocess.Popen([program, *words[1:]], **kwargs)
            except FileNotFoundError:
                return {"status": "exited", "exit_code": None, "output_tail": f"command not found: {words[0]}"}
            except OSError as problem:
                return {"status": "exited", "exit_code": None, "output_tail": f"could not start it: {problem.__class__.__name__}"}
            server = _Server(name, proc)
            server.hosts = list(hosts or [])

            def read() -> None:
                import codecs

                decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
                assert proc.stdout is not None
                while True:
                    chunk = proc.stdout.read1(4096)
                    if not chunk:
                        break
                    server.add(decoder.decode(chunk))

            threading.Thread(target=read, daemon=True).start()
            with self._lock:
                self._servers[key] = server
            deadline = time.monotonic() + self.port_wait
            while time.monotonic() < deadline:
                if cancel is not None and cancel.is_set():
                    self.stop(project_id, name)
                    return {"status": "cancelled"}
                if proc.poll() is not None:
                    time.sleep(0.2)                                    # let the reader take the last of the output
                    with self._lock:
                        self._servers.pop(key, None)
                    return {"status": "exited", "exit_code": proc.returncode, "output_tail": server.tail()}
                found = port or find_port(server.tail())
                if found and self._ready(found):
                    server.port, server.exposed = found, says_exposed(server.tail())
                    return self._running(server)
                time.sleep(0.25)
            output = server.tail()
            self.stop(project_id, name)
            return {"status": "no_port", "output_tail": output}
        except Exception as problem:
            return {"status": "exited", "exit_code": None, "output_tail": f"could not start it ({problem.__class__.__name__})"}

    @staticmethod
    def _running(server: _Server) -> Dict[str, Any]:
        return {"status": "running", "name": server.name, "port": server.port, "exposed": server.exposed, "output_tail": server.tail()}

    # ---- asking, using, stopping ---------------------------------------------------------------------------------------------------------------

    def _live(self, project_id: str) -> List[_Server]:
        """The project's servers that are running and know their port, newest first. One that has exited since is forgotten."""
        live: List[_Server] = []
        for key, server in self._of(project_id):
            if server.proc.poll() is not None:
                with self._lock:
                    self._servers.pop(key, None)
            elif server.port:
                live.append(server)
        return live

    def status(self, project_id: str, name: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """What is running for the project (the named server, or the newest one), in the shape `start` answers with, or None."""
        for server in self._live(project_id):
            if name is None or server.name == name:
                return self._running(server)
        return None

    def port_of(self, project_id: str, name: Optional[str] = None) -> Optional[int]:
        info = self.status(project_id, name)
        return int(info["port"]) if info else None

    def hosts_of(self, project_id: str) -> List[str]:
        """The outside hosts the project's running servers were started with: what a look inside a preview session may reach, besides this machine."""
        found: List[str] = []
        for server in self._live(project_id):
            found += [host for host in server.hosts if host not in found]
        return found

    def ports_of(self, project_id: str) -> List[int]:
        """The ports of every server the project keeps running: what a look inside a preview session may open."""
        return [int(server.port) for server in self._live(project_id) if server.port]

    def touch(self, project_id: str) -> None:
        for _, server in self._of(project_id):
            server.last_used = time.monotonic()

    def stop(self, project_id: str, name: Optional[str] = None) -> bool:
        """Stops the named server of the project, or all of them, and everything they started. True when there was one."""
        with self._lock:
            keys = [key for key in self._servers if key[0] == project_id and (name is None or key[1] == name)]
            found = [self._servers.pop(key) for key in keys]
        for server in found:
            execute.kill_tree(server.proc)
            try:
                server.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                execute.kill_tree(server.proc)
        return bool(found)

    def stop_all(self) -> int:
        with self._lock:
            keys = list(self._servers)
        return sum(1 for project_id, name in keys if self.stop(project_id, name))

    def sweep(self, now: Optional[float] = None) -> List[str]:
        """Stops servers nobody has used for the idle limit, and forgets ones that exited. Returns the project ids it stopped."""
        moment = time.monotonic() if now is None else now
        stopped: List[str] = []
        with self._lock:
            items = list(self._servers.items())
        for (project_id, name), server in items:
            if server.proc.poll() is not None:
                with self._lock:
                    self._servers.pop((project_id, name), None)
            elif moment - server.last_used > self.idle_seconds:
                if self.stop(project_id, name):
                    stopped.append(project_id)
        return stopped
