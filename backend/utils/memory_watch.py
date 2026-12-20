"""Says what the server was doing when its memory ran high, so a restart for running out of memory is no longer a mystery.

THE FAILURE IT IS FOR. On 2026-12-19 Render restarted the one instance ("Ran out of memory (used over 512MB)") in the middle of a coding turn. A killed process leaves nothing behind: the turn was never saved, the log
ends at the last line written, and nothing in it said which step had been running or how full the container was. The same had happened before in ordinary chat turns, and the server-side test sandbox had been
refused for lack of memory for months ("69 MB free, 200 MB needed"). The container's limit is small (512 MB) and the app itself takes a large part of it, so ANY heavy step can be the one that tips it over; what was
missing is a record of which.

WHAT IT DOES.
- A background THREAD (not an asyncio task: it must keep running while the event loop is blocked, which is one of the ways a turn goes wrong) reads the container's working set every SAMPLE_SECONDS. Below the
  warning fraction of the limit it writes nothing. At the warning fraction, and again at the critical fraction, it logs one line naming what is IN FLIGHT right then ("chat_turn x2, tool:run_sandbox_tests x1"), how
  full the container is, and how big this process is. The same line repeats at most every REPEAT_SECONDS while the level holds, and one line says when it drops back
  (a level is left only once use is RECOVER_MARGIN under its line, and a reading that failed changes nothing). Render keeps the log after a restart, so the last
  such lines before a kill name the likely culprits.
- Steps register themselves while they run (`in_flight("tool:read_repo_file")`): chat turns, every tool call of the tool agent, a folder sync, a repository download, a sandbox test run. When a step ends and
  the process has grown by STEP_DELTA_MB or more since it began, one line says so: a profile of the heavy steps even on the days nothing is killed. Other work that ran at the same time counts toward that growth too,
  which the line says (`alongside N others`).

WHAT IS LOGGED: megabytes, percentages and step LABELS, nothing else. A label is a fixed name or a tool's registered name; anything else is written as "other" (`clean_label`). Never a message, a path, a person, a
file name or a tool's arguments or output.

OFF where there is nothing to watch: with no container limit readable (a developer's machine) and no MEMORY_LIMIT_MB the sampler does not start, and steps only count themselves. MEMORY_WATCH=off turns it all off.
Settings (environment, read when used): MEMORY_WARN_FRACTION (0.70), MEMORY_CRITICAL_FRACTION (0.85), MEMORY_LIMIT_MB (used only when the container reports none), MEMORY_STEP_DELTA_MB (50).
"""
import contextlib
import logging
import os
import re
import threading
import time
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from backend.utils import server_memory

logger = logging.getLogger("SASS Logger")

SAMPLE_SECONDS = 2.0
REPEAT_SECONDS = 20.0
RECOVER_MARGIN = 0.03       # how far under a line (as a share of the limit) use must fall before that level is left: without it, use hovering on the line would log on every sample
MAX_LISTED = 8
OK, WARN, CRITICAL = "ok", "warn", "critical"
_RANK = {OK: 0, WARN: 1, CRITICAL: 2}
_LABEL_RE = re.compile(r"^(?:[a-z][a-z0-9_]{0,40}|tool:[a-z][a-z0-9_]{0,60}|mcp__[a-z0-9_]{1,60})$")

_lock = threading.Lock()
_active: Dict[str, int] = {}


def _float_env(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, "") or default)
    except ValueError:
        return default


def enabled() -> bool:
    return os.getenv("MEMORY_WATCH", "on").strip().lower() not in ("off", "0", "false", "no")


def warn_fraction() -> float:
    return min(max(_float_env("MEMORY_WARN_FRACTION", 0.70), 0.05), 0.99)


def critical_fraction() -> float:
    return min(max(_float_env("MEMORY_CRITICAL_FRACTION", 0.85), warn_fraction()), 1.0)


def step_delta_mb() -> float:
    return max(_float_env("MEMORY_STEP_DELTA_MB", 50.0), 1.0)


def clean_label(label: Any) -> str:
    """A step's name as it may appear in a log: a fixed lowercase name, `tool:<registered name>` or an MCP tool name; anything else is "other". Pure."""
    text = str(label or "")
    return text if _LABEL_RE.match(text) else "other"


def level_of(used_mb: Optional[float], limit_mb: Optional[float], warn: float, critical: float) -> str:
    """ok / warn / critical for the container's use against its limit. ok when either figure is missing. Pure."""
    if not used_mb or not limit_mb or limit_mb <= 0:
        return OK
    fraction = used_mb / limit_mb
    return CRITICAL if fraction >= critical else WARN if fraction >= warn else OK


def describe_inflight(active: Dict[str, int]) -> str:
    """"chat_turn x2, tool:run_sandbox_tests" (busiest first, at most MAX_LISTED); "nothing" when there are none. Pure."""
    items = sorted(((n, c) for n, c in active.items() if c > 0), key=lambda item: (-item[1], item[0]))
    if not items:
        return "nothing"
    shown = [f"{name} x{count}" if count > 1 else name for name, count in items[:MAX_LISTED]]
    if len(items) > MAX_LISTED:
        shown.append(f"and {len(items) - MAX_LISTED} more")
    return ", ".join(shown)


def snapshot_inflight() -> Dict[str, int]:
    with _lock:
        return dict(_active)


def _process_mb() -> Optional[float]:
    return server_memory.process().get("rss_mb")


class Monitor:
    """The decisions of the sampler, with the clock and the readings handed in so they can be tested: when a line is due, and what it says. One instance per sampler thread."""

    def __init__(self, warn: float, critical: float, repeat_seconds: float = REPEAT_SECONDS):
        self.warn, self.critical, self.repeat = warn, critical, repeat_seconds
        self.level = OK
        self.last_emit = 0.0
        self.peak_mb = 0.0

    def check(self, now: float, used_mb: Optional[float], limit_mb: Optional[float], process_mb: Optional[float], inflight: Dict[str, int]) -> Optional[Tuple[str, str]]:
        """(level, line) when a line is due, else None. Pure apart from the monitor's own state."""
        if not used_mb or not limit_mb:
            return None                 # no reading is not a recovery: the level and the high point stay as they were
        level = level_of(used_mb, limit_mb, self.warn, self.critical)
        if _RANK[level] < _RANK[self.level]:
            lower = level_of(used_mb, limit_mb, self.warn - RECOVER_MARGIN, self.critical - RECOVER_MARGIN)
            level = min(lower, self.level, key=_RANK.__getitem__)
        self.peak_mb = max(self.peak_mb, used_mb)
        if level == OK:
            if self.level != OK:
                peak, self.level, self.peak_mb = self.peak_mb, OK, used_mb
                return OK, f"[memory] back under {int(self.warn * 100)}% ({used_mb:.0f} of {limit_mb:.0f} MB; the high point was {peak:.0f} MB)."
            return None
        rising = _RANK[level] > _RANK[self.level]
        due = rising or (level == self.level and now - self.last_emit >= self.repeat)
        previous, self.level = self.level, level
        if not due:
            return None
        self.last_emit = now
        share = used_mb / limit_mb * 100
        name = "CRITICAL" if level == CRITICAL else "high"
        mine = f", this process {process_mb:.0f} MB" if process_mb is not None else ""
        return level, f"[memory] {name}: {used_mb:.0f} of {limit_mb:.0f} MB in use ({share:.0f}%){mine}; in flight: {describe_inflight(inflight)}."


def limits() -> Tuple[Optional[float], Optional[float], Optional[float]]:
    """(limit MB, used MB, this process's MB) now. The container's working set (use minus the file cache the kernel gives back) when there is a container limit, else MEMORY_LIMIT_MB against this process's own size."""
    box = server_memory.container()
    mine = _process_mb()
    limit = box.get("limit_mb")
    if limit:
        return limit, box.get("working_set_mb") or box.get("used_mb"), mine
    fallback = _float_env("MEMORY_LIMIT_MB", 0.0)
    return (fallback or None), mine, mine


_thread: Optional[threading.Thread] = None
_stop = threading.Event()


def _run(read: Callable[[], Tuple[Optional[float], Optional[float], Optional[float]]], monitor: Monitor, sleep: Callable[[float], bool]) -> None:
    while True:
        try:
            limit, used, mine = read()
            due = monitor.check(time.monotonic(), used, limit, mine, snapshot_inflight())
            if due:
                logger.warning(due[1]) if due[0] != OK else logger.info(due[1])
        except Exception:
            logger.debug("[memory] a sample could not be taken.", exc_info=True)
        if sleep(SAMPLE_SECONDS):
            return


def start(read: Optional[Callable[[], Tuple[Optional[float], Optional[float], Optional[float]]]] = None) -> Optional[threading.Thread]:
    """Starts the sampler thread once; returns it, or None when memory watching is off or there is no limit to watch. Never raises."""
    global _thread
    try:
        if not enabled() or (_thread is not None and _thread.is_alive()):
            return _thread if enabled() else None
        reader = read or limits
        limit = reader()[0]
        if not limit:
            return None
        _stop.clear()
        monitor = Monitor(warn_fraction(), critical_fraction())
        _thread = threading.Thread(target=_run, args=(reader, monitor, _stop.wait), name="memory-watch", daemon=True)
        _thread.start()
        logger.info("[memory] watching: limit %.0f MB, warning at %.0f MB, critical at %.0f MB.", limit, limit * warn_fraction(), limit * critical_fraction())
        return _thread
    except Exception:
        logger.warning("[memory] the memory watch could not start.", exc_info=True)
        return None


def stop() -> None:
    """Stops the sampler (tests, shutdown)."""
    global _thread
    _stop.set()
    if _thread is not None:
        _thread.join(timeout=5)
    _thread = None


@contextlib.contextmanager
def in_flight(label: Any, process_mb: Callable[[], Optional[float]] = _process_mb) -> Iterator[None]:
    """Counts one running step under `label` while the block runs, so a high-memory line can name it; when the step ends and this process has grown by STEP_DELTA_MB or more, says so. Never raises into the
    step, and costs a dictionary update and one small file read."""
    name = clean_label(label)
    try:
        with _lock:
            _active[name] = _active.get(name, 0) + 1
        before = process_mb() if enabled() else None
    except Exception:
        before = None
    try:
        yield
    finally:
        try:
            with _lock:
                left = _active.get(name, 1) - 1
                if left > 0:
                    _active[name] = left
                else:
                    _active.pop(name, None)
                others = sum(_active.values())
            after = process_mb() if before is not None else None
            if before is not None and after is not None and after - before >= step_delta_mb():
                logger.info("[memory] %s grew this process by %.0f MB to %.0f MB%s.", name, after - before, after,
                            f" (alongside {others} other step{'s' if others != 1 else ''}, which share the growth)" if others else "")
        except Exception:
            logger.debug("[memory] a step could not be closed.", exc_info=True)
