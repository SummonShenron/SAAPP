"""backend/utils/memory_watch.py: a log line that says which steps were running when the container's memory ran high.

What is checked: the pure decisions (label cleaning, level thresholds, when a line is due), that steps register and release themselves (also when they fail), the growth line,
that the sampler thread starts only where there is a limit to watch, that nothing but labels and numbers reach the log, and that the real places (the tool loop, the sandbox,
the chat turn, startup) are wired. Memory readings are handed in; nothing here reads the real container.
"""
import asyncio
import logging
import re
import threading
import time
from pathlib import Path

import pytest

from backend.services import local_workspace as lw
from backend.services import native_loop as nl
from backend.services import repo_checkout as rc
from backend.tests.test_native_loop import Acts, ToolLLM, answers, asks, call, go
from backend.utils import memory_watch as mw

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    mw.stop()
    with mw._lock:
        mw._active.clear()
    for name in ("MEMORY_WATCH", "MEMORY_WARN_FRACTION", "MEMORY_CRITICAL_FRACTION", "MEMORY_LIMIT_MB", "MEMORY_STEP_DELTA_MB"):
        monkeypatch.delenv(name, raising=False)
    yield
    mw.stop()
    with mw._lock:
        mw._active.clear()


# ---- labels: only fixed names reach a log -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("label", ["chat_turn", "sandbox_tests", "folder_sync", "repo_download", "tool:read_repo_file", "tool:run_sandbox_tests", "mcp__google_maps_search"])
def test_a_fixed_name_or_registered_tool_name_is_kept(label):
    assert mw.clean_label(label) == label


@pytest.mark.parametrize("label", ["C:\\Users\\jack\\secret.txt", "tool:read /etc/passwd", "Hello World", "tool:", "", None, "x" * 80, "tool:Read_File", "a\nb", 12])
def test_anything_else_is_written_as_other(label):
    assert mw.clean_label(label) == "other"


# ---- levels -----------------------------------------------------------------------------------------------------------------------------

def test_levels_use_the_warning_and_critical_fractions_with_the_boundary_inclusive():
    assert mw.level_of(349, 512, 0.70, 0.85) == mw.OK
    assert mw.level_of(0.70 * 512, 512, 0.70, 0.85) == mw.WARN
    assert mw.level_of(434, 512, 0.70, 0.85) == mw.WARN
    assert mw.level_of(0.85 * 512, 512, 0.70, 0.85) == mw.CRITICAL
    assert mw.level_of(600, 512, 0.70, 0.85) == mw.CRITICAL


@pytest.mark.parametrize("used,limit", [(None, 512), (300, None), (0, 512), (300, 0), (None, None)])
def test_a_missing_figure_is_ok_not_an_alarm(used, limit):
    assert mw.level_of(used, limit, 0.70, 0.85) == mw.OK


def test_settings_are_read_from_the_environment_and_a_bad_value_falls_back(monkeypatch):
    assert (mw.warn_fraction(), mw.critical_fraction(), mw.step_delta_mb()) == (0.70, 0.85, 50.0)
    monkeypatch.setenv("MEMORY_WARN_FRACTION", "0.5")
    monkeypatch.setenv("MEMORY_CRITICAL_FRACTION", "0.9")
    monkeypatch.setenv("MEMORY_STEP_DELTA_MB", "10")
    assert (mw.warn_fraction(), mw.critical_fraction(), mw.step_delta_mb()) == (0.5, 0.9, 10.0)
    monkeypatch.setenv("MEMORY_WARN_FRACTION", "banana")
    assert mw.warn_fraction() == 0.70
    monkeypatch.setenv("MEMORY_WARN_FRACTION", "0.9")
    monkeypatch.setenv("MEMORY_CRITICAL_FRACTION", "0.6")
    assert mw.critical_fraction() >= mw.warn_fraction(), "the critical line can never sit below the warning line"


def test_describe_inflight_lists_the_busiest_first_and_caps_the_list():
    assert mw.describe_inflight({}) == "nothing"
    assert mw.describe_inflight({"a": 0}) == "nothing"
    assert mw.describe_inflight({"tool:b": 1, "chat_turn": 2}) == "chat_turn x2, tool:b"
    many = {f"step_{i:02d}": 1 for i in range(mw.MAX_LISTED + 3)}
    text = mw.describe_inflight(many)
    assert text.endswith("and 3 more") and text.count(",") == mw.MAX_LISTED


# ---- when a line is due -----------------------------------------------------------------------------------------------------------------

def monitor():
    return mw.Monitor(0.70, 0.85, repeat_seconds=20.0)


def test_nothing_is_written_while_memory_is_comfortable():
    m = monitor()
    assert m.check(0, 200, 512, 180, {"chat_turn": 1}) is None
    assert m.check(10, 340, 512, 300, {}) is None


def test_crossing_the_warning_line_writes_one_line_naming_what_was_running_and_the_numbers():
    m = monitor()
    level, line = m.check(100, 380, 512, 300, {"chat_turn": 1, "tool:run_sandbox_tests": 1})
    assert level == mw.WARN
    assert "380 of 512 MB" in line and "74%" in line and "this process 300 MB" in line
    assert "chat_turn" in line and "tool:run_sandbox_tests" in line


def test_the_same_level_is_not_repeated_before_the_repeat_interval_but_is_after_it():
    m = monitor()
    assert m.check(100, 380, 512, None, {}) is not None
    assert m.check(110, 385, 512, None, {}) is None
    assert m.check(119.9, 385, 512, None, {}) is None
    assert m.check(120, 385, 512, None, {}) is not None


def test_rising_to_critical_writes_at_once_even_inside_the_repeat_interval():
    m = monitor()
    m.check(100, 380, 512, None, {})
    level, line = m.check(101, 450, 512, None, {"tool:x": 1})
    assert level == mw.CRITICAL and "CRITICAL" in line


def test_falling_back_to_warn_from_critical_is_quiet_until_the_repeat_interval():
    m = monitor()
    m.check(100, 450, 512, None, {})
    assert m.check(101, 380, 512, None, {}) is None


def test_dropping_back_under_the_line_writes_one_line_with_the_high_point_then_nothing():
    m = monitor()
    m.check(100, 380, 512, None, {})
    m.check(102, 470, 512, None, {})
    level, line = m.check(130, 250, 512, None, {})
    assert level == mw.OK and "back under 70%" in line and "high point was 470 MB" in line
    assert m.check(132, 250, 512, None, {}) is None


@pytest.mark.parametrize("used,limit", [(None, 512), (0, 512), (400, None), (None, None)])
def test_a_reading_that_failed_is_never_logged_as_a_recovery(used, limit):
    m = monitor()
    m.check(100, 470, 512, None, {})
    assert m.check(102, used, limit, None, {}) is None
    assert m.level == mw.CRITICAL
    assert m.check(104, 465, 512, None, {}) is None, "the next good reading is the same alarm still on, not a new one"
    level, line = m.check(106, 250, 512, None, {})
    assert level == mw.OK and "back under 70% (250 of 512 MB; the high point was 470 MB)" in line


def test_use_hovering_on_the_warning_line_writes_once_per_interval_not_on_every_sample():
    m = monitor()                                                                  # the line is at 358.4 of 512 MB
    lines = [m.check(100 + 2 * i, 360 if i % 2 == 0 else 357, 512, None, {}) for i in range(10)]
    assert lines[0][0] == mw.WARN and lines[1:] == [None] * 9
    assert m.check(120, 360, 512, None, {})[0] == mw.WARN, "still said again after the interval"


def test_use_hovering_on_the_critical_line_does_not_raise_a_new_alarm_each_time():
    m = monitor()                                                                  # the line is at 435.2 of 512 MB
    lines = [m.check(100 + 2 * i, 437 if i % 2 == 0 else 433, 512, None, {}) for i in range(10)]
    assert lines[0][0] == mw.CRITICAL and lines[1:] == [None] * 9


def test_a_real_fall_out_of_critical_is_a_warning_again_and_a_new_rise_is_said_at_once():
    m = monitor()
    m.check(100, 450, 512, None, {})
    assert m.check(102, 380, 512, None, {}) is None and m.level == mw.WARN
    assert m.check(104, 450, 512, None, {})[0] == mw.CRITICAL


def test_recovery_is_said_once_use_is_clearly_under_the_line():
    m = monitor()
    m.check(100, 380, 512, None, {})
    assert m.check(102, 344, 512, None, {}) is None                                # 67.2%: inside the margin
    assert m.check(104, 342, 512, None, {})[0] == mw.OK                            # 66.8%: under it


def test_without_a_process_reading_the_line_still_reads_properly():
    level, line = monitor().check(1, 400, 512, None, {})
    assert "this process" not in line and "400 of 512 MB" in line


# ---- steps register and release ---------------------------------------------------------------------------------------------------------

def test_a_step_counts_while_it_runs_and_not_after():
    with mw.in_flight("tool:read_repo_file", process_mb=lambda: None):
        assert mw.snapshot_inflight() == {"tool:read_repo_file": 1}
        with mw.in_flight("tool:read_repo_file", process_mb=lambda: None):
            assert mw.snapshot_inflight() == {"tool:read_repo_file": 2}
        assert mw.snapshot_inflight() == {"tool:read_repo_file": 1}
    assert mw.snapshot_inflight() == {}


def test_a_step_that_fails_is_still_released_and_its_error_passes_through():
    with pytest.raises(ValueError):
        with mw.in_flight("chat_turn", process_mb=lambda: None):
            raise ValueError("boom")
    assert mw.snapshot_inflight() == {}


def test_a_broken_memory_reader_never_breaks_the_step():
    def broken():
        raise OSError("no /proc")

    ran = []
    with mw.in_flight("chat_turn", process_mb=broken):
        ran.append(1)
    assert ran == [1] and mw.snapshot_inflight() == {}


def test_an_unclean_label_is_counted_as_other_so_it_cannot_reach_a_log(caplog):
    with mw.in_flight("C:\\Users\\jack\\secret.txt", process_mb=lambda: None):
        assert mw.snapshot_inflight() == {"other": 1}
    assert "secret" not in caplog.text


def test_steps_on_several_threads_are_counted_exactly():
    entered, read, inside = threading.Barrier(8), threading.Barrier(8), []

    def worker():
        with mw.in_flight("sandbox_tests", process_mb=lambda: None):
            entered.wait(timeout=5)                      # all eight are inside
            inside.append(mw.snapshot_inflight().get("sandbox_tests"))
            read.wait(timeout=5)                         # nobody leaves until everyone has looked

    threads = [threading.Thread(target=worker) for _ in range(8)]
    [t.start() for t in threads]
    [t.join(timeout=10) for t in threads]
    assert inside == [8] * 8 and mw.snapshot_inflight() == {}


# ---- the growth line --------------------------------------------------------------------------------------------------------------------

def readings(*values):
    it = iter(values)
    return lambda: next(it)


def test_a_step_that_grew_the_process_by_the_threshold_is_logged_with_its_name_and_size(caplog):
    caplog.set_level(logging.INFO, logger="SASS Logger")
    with mw.in_flight("tool:run_sandbox_tests", process_mb=readings(200.0, 262.0)):
        pass
    assert "tool:run_sandbox_tests grew this process by 62 MB to 262 MB" in caplog.text
    assert "alongside" not in caplog.text


def test_growth_of_exactly_the_threshold_is_logged(caplog):
    caplog.set_level(logging.INFO, logger="SASS Logger")
    with mw.in_flight("tool:x", process_mb=readings(200.0, 250.0)):
        pass
    assert "grew this process by 50 MB" in caplog.text


def test_a_step_under_the_threshold_writes_nothing(caplog):
    caplog.set_level(logging.INFO, logger="SASS Logger")
    with mw.in_flight("tool:read_repo_file", process_mb=readings(200.0, 249.9)):
        pass
    assert "[memory]" not in caplog.text


def test_the_growth_line_says_when_other_steps_shared_the_growth(caplog):
    caplog.set_level(logging.INFO, logger="SASS Logger")
    with mw.in_flight("chat_turn", process_mb=lambda: None):
        with mw.in_flight("tool:x", process_mb=readings(100.0, 180.0)):
            pass
    assert "alongside 1 other step, which share the growth" in caplog.text


def test_the_threshold_follows_the_setting(monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="SASS Logger")
    monkeypatch.setenv("MEMORY_STEP_DELTA_MB", "10")
    with mw.in_flight("tool:x", process_mb=readings(100.0, 111.0)):
        pass
    assert "grew this process by 11 MB" in caplog.text


def test_with_the_watch_switched_off_a_step_reads_no_memory_and_writes_nothing(monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="SASS Logger")
    monkeypatch.setenv("MEMORY_WATCH", "off")

    reads = []                                   # counted, not raised: a step swallows anything its reader raises

    def reader():
        reads.append(1)
        return 100.0

    with mw.in_flight("tool:x", process_mb=reader):
        pass
    assert reads == [] and "[memory]" not in caplog.text


# ---- the sampler thread -----------------------------------------------------------------------------------------------------------------

def watchers():
    return [t for t in threading.enumerate() if t.name == "memory-watch"]


def test_the_sampler_does_not_start_where_there_is_no_limit_to_watch():
    assert mw.start(read=lambda: (None, None, 120.0)) is None
    assert watchers() == [] and mw._thread is None
    assert mw.stop() is None


def test_the_sampler_does_not_start_when_switched_off(monkeypatch):
    monkeypatch.setenv("MEMORY_WATCH", "off")
    assert mw.start(read=lambda: (512.0, 400.0, 300.0)) is None
    assert watchers() == []


def test_the_sampler_thread_logs_a_high_reading_with_what_is_in_flight(monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="SASS Logger")
    monkeypatch.setattr(mw, "SAMPLE_SECONDS", 0.02)
    with mw.in_flight("tool:run_sandbox_tests", process_mb=lambda: None):
        thread = mw.start(read=lambda: (512.0, 460.0, 330.0))
        assert thread is not None and thread.daemon and thread.name == "memory-watch"
        deadline = time.time() + 5
        while "[memory] CRITICAL" not in caplog.text and time.time() < deadline:
            time.sleep(0.02)
    mw.stop()
    assert "watching: limit 512 MB, warning at 358 MB, critical at 435 MB" in caplog.text
    assert "[memory] CRITICAL: 460 of 512 MB in use (90%), this process 330 MB; in flight: tool:run_sandbox_tests" in caplog.text


def test_a_second_start_does_not_make_a_second_thread(monkeypatch):
    monkeypatch.setattr(mw, "SAMPLE_SECONDS", 0.05)
    first = mw.start(read=lambda: (512.0, 100.0, 90.0))
    second = mw.start(read=lambda: (512.0, 100.0, 90.0))
    assert first is second
    assert len(watchers()) == 1


def test_a_failing_reading_is_swallowed_and_the_sampler_keeps_going(monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="SASS Logger")
    monkeypatch.setattr(mw, "SAMPLE_SECONDS", 0.02)
    calls = {"n": 0}

    def read():
        calls["n"] += 1
        if calls["n"] == 1:
            return 512.0, 100.0, 90.0           # the start-up reading (a limit exists)
        if calls["n"] == 2:
            raise OSError("cgroup vanished")
        return 512.0, 480.0, 400.0

    mw.start(read=read)
    deadline = time.time() + 5
    while "[memory] CRITICAL" not in caplog.text and time.time() < deadline:
        time.sleep(0.02)
    mw.stop()
    assert "[memory] CRITICAL" in caplog.text


def test_limits_uses_the_container_when_it_reports_a_limit_and_the_fallback_setting_otherwise(monkeypatch):
    monkeypatch.setattr(mw.server_memory, "process", lambda *a, **k: {"rss_mb": 150.0, "peak_rss_mb": 200.0})
    monkeypatch.setattr(mw.server_memory, "container", lambda *a, **k: {"limit_mb": 512.0, "used_mb": 480.0, "working_set_mb": 400.0})
    assert mw.limits() == (512.0, 400.0, 150.0), "the working set (use minus reclaimable cache), not raw use, is what the kill is about"
    monkeypatch.setattr(mw.server_memory, "container", lambda *a, **k: {"limit_mb": None, "used_mb": None, "working_set_mb": None})
    assert mw.limits() == (None, 150.0, 150.0)
    monkeypatch.setenv("MEMORY_LIMIT_MB", "512")
    assert mw.limits() == (512.0, 150.0, 150.0)


# ---- the real places --------------------------------------------------------------------------------------------------------------------

def test_a_tool_call_in_the_real_loop_is_counted_while_it_runs_and_released_after():
    seen = []

    class Watching(Acts):
        async def __call__(self, decision):
            seen.append(mw.snapshot_inflight())
            return await super().__call__(decision)

    llm = ToolLLM(asks(call("read_repo_file", {"path": "a.py"}, id="r1")), answers("done"))
    result = go(llm, Watching())
    assert result["final_answer"] == "done"
    assert seen == [{"tool:read_repo_file": 1}]
    assert mw.snapshot_inflight() == {}


def test_a_tool_that_raises_in_the_real_loop_is_still_released():
    llm = ToolLLM(asks(call("search_code", {"query": "q"}, id="s1")), answers("done"))
    go(llm, Acts(fail=("search_code",)))
    assert mw.snapshot_inflight() == {}


def test_startup_starts_the_watch_and_the_chat_turn_and_both_sandbox_runs_register_themselves():
    app_text = (ROOT / "app.py").read_text(encoding="utf-8")
    assert re.search(r"^\s+memory_watch\.start\(\)", app_text, re.M), "the lifespan must start the sampler"
    assert 'with memory_watch.in_flight("chat_turn"):' in app_text
    sandbox = (ROOT / "backend" / "services" / "sandbox_tests.py").read_text(encoding="utf-8")
    assert sandbox.count('memory_watch.in_flight("sandbox_tests")') == 2


@pytest.mark.parametrize("kwargs,inner", [({}, "_apply_direct"), ({"upload_id": "u1"}, "_apply_staged")])
def test_a_folder_sync_is_counted_while_it_runs_and_released_after_it_ends_or_fails(monkeypatch, kwargs, inner):
    seen = []

    def run(*a, **k):
        seen.append(mw.snapshot_inflight())
        return {"accepted": 0}

    monkeypatch.setattr(lw, inner, run)
    assert lw.apply_sync("jack@example.com", "proj", [], [], False, **kwargs) == {"accepted": 0}
    assert seen == [{"folder_sync": 1}] and mw.snapshot_inflight() == {}

    def fail(*a, **k):
        raise RuntimeError("disk full")

    monkeypatch.setattr(lw, inner, fail)
    with pytest.raises(RuntimeError):
        lw.apply_sync("jack@example.com", "proj", [], [], False, **kwargs)
    assert mw.snapshot_inflight() == {}


def test_a_repository_download_is_counted_while_it_runs_and_released_after_it_fails(monkeypatch):
    seen = []

    class Refused:
        status_code = 404
        headers = {}

        def close(self):
            pass

    def get(*a, **k):
        seen.append(mw.snapshot_inflight())
        return Refused()

    monkeypatch.setattr(rc.requests, "get", get)
    with pytest.raises(rc.RepoCheckoutError):
        rc.fetch_and_extract_checkout("owner/repo", "main", {}, "https://api.github.com")
    assert seen == [{"repo_download": 1}] and mw.snapshot_inflight() == {}


# ---- log hygiene ------------------------------------------------------------------------------------------------------------------------

def test_every_log_call_in_the_module_is_built_from_numbers_and_labels_only():
    source = (ROOT / "backend" / "utils" / "memory_watch.py").read_text(encoding="utf-8")
    calls = re.findall(r"logger\.(?:info|warning|debug)\(([^\n]*)", source)
    assert calls, "the module logs"
    for call_text in calls:
        assert not re.search(r"\b(message|query|username|user|path|text|content|args|output|result)\b\s*[,)]", call_text), call_text
