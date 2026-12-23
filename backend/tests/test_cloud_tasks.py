"""Starting a cloud task from Sonic and taking its report (backend/utils/cloud_tasks.py, backend/services/cloud_task_service.py, `add_report` in backend/utils/sonnet_link.py). No network: the service
that starts a task is faked, and its replies are the shapes its API reference gives (platform.claude.com, "routines-fire", read 2026-12-22)."""
import asyncio
import importlib.util
import io
import json
import sys
import threading
from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
import requests

from backend.services import agent_workflow as aw
from backend.services import change_cards as cards
from backend.services import native_tools
from backend.services import steering
from backend.services import cloud_task_service as service
from backend.state.graph_state import GraphState
from backend.tests.fake_runner_db import FakeDB
from backend.tests.import_app import import_app
from backend.tests.test_support_card_turn import USER as CHAT_USER, run, turn
from backend.tests.test_support_card_turn import world as chat_world  # noqa: F401  (a fixture)
from backend.utils import cloud_tasks, self_counters, sonnet_link as sl
from backend.utils.change_error import ChangeError

app_module = import_app()
ROOT = Path(__file__).resolve().parents[2]
USER = "jack"
ROUTINE, TOKEN, REPORT_KEY = "trig_01ABCDEFGHJKLMNOPQRSTUVW", "sk-ant-oat01-routine-token", "r" * 40
LINK = "https://claude.ai/code/session_01HJKLMNOPQRSTUVWXYZ"
STARTED = {"type": "routine_fire", "claude_code_session_id": "session_01HJKLMNOPQRSTUVWXYZ", "claude_code_session_url": LINK}
TASK = "Read docs/plan.md and do step 1.\n  Done looks like: its tests pass."


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    monkeypatch.setenv("CLOUD_TASK_USER", USER)
    monkeypatch.setenv("CLOUD_ROUTINE_ID", ROUTINE)
    monkeypatch.setenv("CLOUD_ROUTINE_TOKEN", TOKEN)
    monkeypatch.setenv("CLOUD_REPORT_KEY", REPORT_KEY)
    cards._waiting.clear()
    sl.forget_allowed()
    yield
    cards._waiting.clear()
    sl.forget_allowed()


class Reply:
    def __init__(self, status=200, body=STARTED):
        self.status_code, self._body = status, body

    def json(self):
        if isinstance(self._body, str):
            raise ValueError("not JSON")
        return self._body


def fake_post(monkeypatch, reply=None):
    """Stands in for requests.post; returns the list of calls made to it."""
    calls = []

    def post(url, **kwargs):
        calls.append({"url": url, **kwargs})
        if isinstance(reply, Exception):
            raise reply
        return reply or Reply()

    monkeypatch.setattr(service.requests, "post", post)
    return calls


# ---- who may, and what counts as asking -------------------------------------------------------------------------------------------------------------------

def test_only_the_named_account_can_start_and_only_with_the_routine_set(monkeypatch):
    assert cloud_tasks.can_start(USER)
    assert not cloud_tasks.can_start("sam") and not cloud_tasks.can_start("") and not cloud_tasks.can_start(None)
    for name, bad in [("CLOUD_ROUTINE_ID", ""), ("CLOUD_ROUTINE_ID", "routine_01ABCDEF"), ("CLOUD_ROUTINE_ID", "trig_abc/../x"), ("CLOUD_ROUTINE_TOKEN", "  ")]:
        monkeypatch.setenv(name, bad)
        assert not cloud_tasks.can_start(USER), (name, bad)
        monkeypatch.setenv(name, ROUTINE if name == "CLOUD_ROUTINE_ID" else TOKEN)
    monkeypatch.delenv("CLOUD_TASK_USER")
    assert not cloud_tasks.can_start("") and not cloud_tasks.can_start(USER)


@pytest.mark.parametrize("text", ["start a cloud task to fix the login bug", "Run this in the cloud", "kick off a cloud session for docs/plan.md", "have cloud Claude review the spec",
                                  "can you send this to the cloud while I'm out", "do it in the cloud"])
def test_words_that_ask_for_work_in_the_cloud(text):
    assert cloud_tasks.asks_for_cloud_task(text)


@pytest.mark.parametrize("text", ["fix the login bug", "what is cloud computing", "the icon looks like a cloud", "add a cloud storage option to settings", "", None])
def test_other_words_do_not(text):
    assert not cloud_tasks.asks_for_cloud_task(text)


# ---- the card ---------------------------------------------------------------------------------------------------------------------------------------------

def test_the_card_shows_exactly_what_will_be_sent_and_drawing_it_sends_nothing(monkeypatch):
    calls = fake_post(monkeypatch)
    proposal = service.prepare(USER, {"task": "\r\n " + TASK.replace("\n", "\r\n") + "\x00\x07 "})
    assert proposal["card"]["rows"] == [{"label": "Task", "value": TASK}] and proposal["request"] == {"task": TASK}
    assert proposal["card"]["action"] == "start_cloud_task" and proposal["card"]["apply_label"] == "Start" and "your Claude plan" in proposal["card"]["notice"]
    assert cards.card_payload(proposal)["rows"][0]["value"] == TASK and calls == []
    assert TOKEN not in json.dumps(cards.card_payload(proposal))


def test_no_card_for_no_task_a_task_too_long_or_another_account():
    for args in ({}, {"task": "   "}, {"task": 7}, {"task": "x" * (cloud_tasks.TASK_CHARS + 1)}):
        with pytest.raises(ChangeError):
            service.prepare(USER, args)
    assert service.prepare(USER, {"task": "x" * cloud_tasks.TASK_CHARS})
    with pytest.raises(ChangeError):
        service.prepare("sam", {"task": TASK})


def test_the_model_is_told_the_one_thing_to_give():
    declared = native_tools.REGISTRY["start_cloud_task"]
    assert declared["required"] == ["task"] and list(declared["properties"]) == ["task"]


# ---- starting it ------------------------------------------------------------------------------------------------------------------------------------------

def test_start_makes_the_one_documented_request_and_gives_the_link(monkeypatch):
    calls = fake_post(monkeypatch)
    said = service.apply(service.prepare(USER, {"task": TASK}))
    assert calls == [{"url": f"https://api.anthropic.com/v1/claude_code/routines/{ROUTINE}/fire",
                      "headers": {"Authorization": f"Bearer {TOKEN}", "anthropic-version": "2023-06-01", "Content-Type": "application/json"},
                      "json": {"text": TASK}, "timeout": service.TIMEOUT_SECONDS, "allow_redirects": False}]
    assert LINK in said and said.startswith("The cloud task has started.")


@pytest.mark.parametrize("status,part", [(400, "paused"), (401, "token"), (403, "does not have access"), (404, "CLOUD_ROUTINE_ID"), (429, "last hour")])
def test_a_refusal_is_told_in_our_words_and_never_in_the_services(monkeypatch, status, part):
    fake_post(monkeypatch, Reply(status, {"type": "error", "error": {"type": "not_found_error", "message": "SECRET SERVICE WORDS"}}))
    with pytest.raises(ChangeError) as problem:
        service.apply(service.prepare(USER, {"task": TASK}))
    assert part in str(problem.value) and "SECRET" not in str(problem.value)


@pytest.mark.parametrize("reply", [Reply(500, {}), Reply(503, {}), Reply(302, {}), requests.Timeout("slow " + TOKEN), requests.ConnectionError(TOKEN)])
def test_when_it_may_have_started_that_is_said_and_it_is_not_tried_again(monkeypatch, reply):
    calls = fake_post(monkeypatch, reply)
    with pytest.raises(ChangeError) as problem:
        service.apply(service.prepare(USER, {"task": TASK}))
    assert str(problem.value) == cloud_tasks.UNSURE and len(calls) == 1 and TOKEN not in str(problem.value)


class Broken(Reply):
    """A reply that fails in a way nobody planned for, after the request has gone."""

    def json(self):
        raise RuntimeError("unexpected " + TOKEN)


@pytest.mark.parametrize("reply", [RuntimeError(TOKEN), UnicodeError(TOKEN), Broken()])
def test_an_unplanned_error_after_sending_never_says_nothing_happened(monkeypatch, reply):
    calls = fake_post(monkeypatch, reply)

    async def go():
        proposal = service.prepare(USER, {"task": TASK})
        cards.register(proposal)
        return await cards.decide(USER, proposal["proposal_id"], "apply")

    assert asyncio.run(go()) == {"status": "failed", "message": cloud_tasks.UNSURE} and len(calls) == 1


@pytest.mark.parametrize("body", ["<html>", {}, {**STARTED, "type": "other"}, {**STARTED, "claude_code_session_url": "https://evil.example/x"},
                                  {**STARTED, "claude_code_session_url": LINK + " click https://evil.example"}, {**STARTED, "claude_code_session_url": None}])
def test_a_success_without_a_claude_link_points_to_the_site_instead(monkeypatch, body):
    fake_post(monkeypatch, Reply(200, body))
    said = service.apply(service.prepare(USER, {"task": TASK}))
    assert "Find it at claude.ai/code." in said and "evil" not in said


def test_a_card_pressed_after_the_settings_went_away_sends_nothing(monkeypatch):
    calls = fake_post(monkeypatch)
    proposal = service.prepare(USER, {"task": TASK})
    monkeypatch.delenv("CLOUD_ROUTINE_TOKEN")
    with pytest.raises(ChangeError):
        service.apply(proposal)
    assert calls == []


def test_the_words_the_loop_gets_never_claim_a_failed_start_did_nothing():
    proposal = service.prepare(USER, {"task": TASK})
    said = cards.result_text(proposal, {"kind": "failed", "message": cloud_tasks.UNSURE})
    assert said.startswith("FAILED: " + cloud_tasks.UNSURE) and "nothing was" not in said
    assert cards.result_text(proposal, {"kind": "applied", "message": "Watch it here: " + LINK}).startswith("STARTED: Watch it here: " + LINK)
    for kind in (None, {"kind": "declined", "message": ""}, {"kind": "typed", "message": ""}):
        assert "no cloud task was started" in cards.result_text(proposal, kind)


# ---- through Sonic's real tool step -----------------------------------------------------------------------------------------------------------------------

async def _drive(monkeypatch, on_card, *, calls=None, username=USER, extra=None, question="start a cloud task to do step 1"):
    from backend.services import repo_checkout as rc
    from backend.tests.test_tool_agent_node import _setup_github_repo, _state

    monkeypatch.setenv("TOOL_AGENT_ENGINE", "native")
    monkeypatch.setattr(aw, "fetch_and_extract_checkout", lambda *a, **k: (_ for _ in ()).throw(rc.RepoCheckoutError("x")))
    _setup_github_repo(monkeypatch)
    emit = AsyncMock()
    monkeypatch.setattr(aw, "safe_emit_event", emit)
    recorded = []
    monkeypatch.setattr("backend.utils.self_counters.record_turn_counts", lambda counts, *a, **k: recorded.append(dict(counts)))
    seen = {"observations": [], "counts": recorded, "cards": []}

    async def press_when_shown():
        for _ in range(400):
            shown = [c.args[1] for c in emit.call_args_list if c.args[0] == "change_card"]
            if len(shown) > len(seen["cards"]):
                seen["cards"].append(shown[-1])
                await on_card(shown[-1])
                return
            await asyncio.sleep(0.005)

    async def fake_native_run(**kwargs):
        seen["tools"] = [t["name"] for t in kwargs["tools"]]
        for call in calls if calls is not None else [{"task": TASK}]:
            helper = asyncio.create_task(press_when_shown())
            seen["observations"].append(await kwargs["act"]({"tool_action": "start_cloud_task", "args": call}))
            helper.cancel()
        return {"final_answer": "done", "attempts": [], "show_work": False}

    monkeypatch.setattr(aw.native_loop, "run", fake_native_run)
    state = {**_state(question, username=username), "change_cards": True, "cloud_task_ready": True, **(extra or {})}
    await aw.tool_agent_node(state)
    return seen


def drive(monkeypatch, on_card, **kw):
    return asyncio.run(_drive(monkeypatch, on_card, **kw))


def press(decision, user=USER, before=None):
    async def on_card(card):
        if before is not None:
            before.append(len(before))
        await cards.decide(user, card["proposal_id"], decision)
    return on_card


def test_nothing_is_sent_until_start_is_pressed_and_then_it_is_sent_once(monkeypatch):
    calls = fake_post(monkeypatch)
    sent_before_the_press = []

    async def look_then_press(card):
        sent_before_the_press.append(len(calls))
        await cards.decide(USER, card["proposal_id"], "apply")

    seen = drive(monkeypatch, look_then_press)
    assert sent_before_the_press == [0] and len(calls) == 1 and calls[0]["json"] == {"text": TASK}
    assert "start_cloud_task" in seen["tools"] and seen["observations"][0].startswith("STARTED: ") and LINK in seen["observations"][0]
    assert {"cloud_task_shown": 1} in seen["counts"] and {"cloud_task_applied": 1} in seen["counts"]


def test_decline_sends_nothing(monkeypatch):
    calls = fake_post(monkeypatch)
    seen = drive(monkeypatch, press("decline"))
    assert calls == [] and seen["observations"][0].startswith("DECLINED") and {"cloud_task_declined": 1} in seen["counts"]


def test_no_press_sends_nothing(monkeypatch):
    calls = fake_post(monkeypatch)
    monkeypatch.setattr(cards, "WAIT_SECONDS", 0.05)

    async def nobody(card):
        return None

    seen = drive(monkeypatch, nobody)
    assert calls == [] and seen["observations"][0].startswith("NO DECISION") and {"cloud_task_timeout": 1} in seen["counts"]


@pytest.mark.parametrize("extra,username", [({"cloud_task_ready": False}, USER), ({"change_cards": False}, USER), ({}, "guest")])
def test_the_tool_is_not_offered_where_it_should_not_be(monkeypatch, extra, username):
    calls = fake_post(monkeypatch)
    seen = drive(monkeypatch, press("apply"), extra=extra, username=username, calls=[])
    assert "start_cloud_task" not in seen["tools"] and calls == []


def test_a_call_for_another_account_shows_no_card(monkeypatch):
    calls = fake_post(monkeypatch)
    seen = drive(monkeypatch, press("apply", user="sam"), username="sam")      # the flag says ready, the settings name someone else
    assert seen["cards"] == [] and calls == [] and seen["observations"][0].startswith("ERROR: nothing was shown") and {"cloud_task_refused": 1} in seen["counts"]


def test_a_tool_that_was_not_offered_shows_no_card_when_called_anyway(monkeypatch):
    calls = fake_post(monkeypatch)
    seen = drive(monkeypatch, press("apply"), extra={"cloud_task_ready": False})
    assert seen["cards"] == [] and calls == [] and seen["observations"][0].startswith("ERROR: cloud tasks are not available") and {"cloud_task_refused": 1} in seen["counts"]


def test_no_cloud_task_in_a_message_that_read_someone_elses_words(monkeypatch):
    calls = fake_post(monkeypatch)
    seen = drive(monkeypatch, press("apply"), extra={"shared_page_used": True})
    assert seen["cards"] == [] and calls == [] and seen["observations"][0].startswith("ERROR: this message already read content written by someone else")
    assert {"cloud_task_refused": 1} in seen["counts"]


# ---- the way there ----------------------------------------------------------------------------------------------------------------------------------------

def _plan(question, **extra):
    state = {"messages": [{"role": "user", "content": question}], "username": USER, "reasoner_flags": {}, **extra}
    return aw.build_agent_plan("chitchat", state)["agents"]


def test_asking_for_cloud_work_reaches_the_tool_agent_only_for_the_ready_account():
    assert "cloud_task_ready" in GraphState.__annotations__      # LangGraph drops a key that is not declared
    ready = {"change_cards": True, "cloud_task_ready": True}
    assert "tool_agent" in _plan("start a cloud task to do step 1", **ready)
    for extra in ({}, {"change_cards": True}, {"cloud_task_ready": True}):
        assert "tool_agent" not in _plan("start a cloud task to do step 1", **extra), extra
    assert "tool_agent" not in _plan("how are you", **ready)


def test_a_cloud_task_is_not_taken_for_an_edit_of_the_connected_folder():
    state = {"messages": [{"role": "user", "content": "start a cloud task to fix the login bug"}], "change_cards": True, "cloud_task_ready": True}
    assert aw._cloud_task_wanted(state) and not aw._cloud_task_wanted({**state, "messages": []})
    source = (ROOT / "backend" / "services" / "agent_workflow.py").read_text(encoding="utf-8")
    assert source.count("not _cloud_task_wanted(state)") == 2          # the reasoner's edit route and the loop's required edit


def test_a_chat_turn_says_cloud_tasks_are_ready_only_for_the_named_account(chat_world, monkeypatch):
    seen = []

    class Graph:
        async def astream_events(self, state, version, config):
            seen.append(state.get("cloud_task_ready"))
            yield {"event": "on_chain_end", "data": {"output": {**state, "relevance_grade": "conversational", "voice_payload": {"source_type": "conversational", "data": ""}, "documents": []}}}

    monkeypatch.setitem(app_module.services, "compiled_workflow", Graph())
    for named, admin in (("someone-else", True), (CHAT_USER, False), (CHAT_USER, True)):
        monkeypatch.setenv("CLOUD_TASK_USER", named)
        monkeypatch.setattr(app_module, "is_global_admin", lambda directory, username, admin=admin: admin)
        sl.forget_allowed()
        run(turn("start a cloud task to do step 1", change_cards=True))
    assert seen == [None, None, True]           # not the named account; named but not an admin (no inbox for the report); both


# ---- the report -------------------------------------------------------------------------------------------------------------------------------------------

def test_a_report_is_shown_in_the_inbox_until_done_and_sonic_does_not_read_it():
    db = FakeDB()
    made = sl.add_report(db, USER, "Step 1 is done.\nBranch: claude/step-1")
    shown = sl.inbox(db, USER)
    assert [(t["thread_id"], t["purpose"], t["opened_by"], t["status"]) for t in shown] == [(made["thread_id"], "report", "cloud", "done")]
    assert shown[0]["messages"][0]["text"] == "Step 1 is done.\nBranch: claude/step-1" and shown[0]["messages"][0]["from"] == "cloud" and shown[0]["messages"][0]["untrusted"]
    assert sl.list_threads(db, USER)[0]["untrusted"]
    assert sl.latest(db, USER, "talk") is None and sl.inbox(db, "sam") == []
    assert db[sl.THREADS].docs[made["thread_id"]]["delete_at"] is not None
    assert sl.cancel(db, USER, made["thread_id"]) and sl.inbox(db, USER) == []
    with pytest.raises(sl.Refused):
        sl.open_thread(db, USER, sl.REPORT, sl.QUESTION, "x")


def test_reports_are_cut_when_long_refused_when_empty_and_limited_each_day():
    db = FakeDB()
    sl.add_report(db, USER, "y" * (sl.TEXT_CHARS + 50))
    assert "[cut: only the first" in sl.inbox(db, USER)[0]["messages"][0]["text"]
    with pytest.raises(sl.Refused):
        sl.add_report(db, USER, "   ")
    now = sl._now()
    for _ in range(sl.REPORTS_PER_DAY - 1):
        sl.add_report(db, USER, "ok", now)
    with pytest.raises(sl.Refused) as problem:
        sl.add_report(db, USER, "one too many", now)
    assert problem.value.code == "daily_cap"
    assert sl.add_report(db, USER, "tomorrow", now + timedelta(hours=25))


def test_the_report_key_must_be_long_and_exact(monkeypatch):
    assert cloud_tasks.report_key_ok(REPORT_KEY)
    for presented in ("", None, REPORT_KEY[:-1], REPORT_KEY + "x", "r" * 39 + "é", TOKEN):
        assert not cloud_tasks.report_key_ok(presented), presented
    monkeypatch.setenv("CLOUD_REPORT_KEY", "short")
    assert not cloud_tasks.report_key_ok("short")
    monkeypatch.delenv("CLOUD_REPORT_KEY")
    assert not cloud_tasks.report_key_ok("")


# ---- the route --------------------------------------------------------------------------------------------------------------------------------------------

@pytest.fixture
def server(monkeypatch):
    from fastapi.testclient import TestClient

    db, counts = FakeDB(), []
    monkeypatch.setattr(app_module, "get_db", lambda: db)
    monkeypatch.setattr(app_module, "load_directory", lambda: {})
    monkeypatch.setattr(app_module, "is_global_admin", lambda directory, username: username == USER)
    monkeypatch.setattr(app_module, "record_turn_counts", lambda made, *a, **k: counts.append(dict(made)))
    return TestClient(app_module.app), db, counts


def bearer(key):
    return {"Authorization": f"Bearer {key}"}


def test_the_route_takes_a_report_with_the_report_key_and_nothing_else(server, monkeypatch):
    client, db, counts = server
    for headers in ({}, bearer("wrong" * 10), bearer(TOKEN)):
        assert client.post("/api/cloud/report", json={"text": "hi"}, headers=headers).status_code == 401
    assert db[sl.THREADS].docs == {}
    taken = client.post("/api/cloud/report", json={"text": "Step 1 is done."}, headers=bearer(REPORT_KEY))
    assert taken.status_code == 200 and taken.json()["ok"] is True and sl.inbox(db, USER)[0]["messages"][0]["text"] == "Step 1 is done."
    assert counts == [{"cloud_report_received": 1}]
    assert client.post("/api/cloud/report", json={"text": "  "}, headers=bearer(REPORT_KEY)).status_code == 400
    assert counts[-1] == {"cloud_report_refused": 1}


@pytest.mark.parametrize("text", [None, 7, {"a": "b"}, ["x"], "x" * (cloud_tasks.MAX_REPORT_BODY_CHARS + 1)], ids=["nothing", "number", "object", "list", "too long"])
def test_the_route_takes_only_text_of_a_sensible_size(server, text):
    client, db, counts = server
    assert client.post("/api/cloud/report", json={"text": text}, headers=bearer(REPORT_KEY)).status_code == 400
    assert db[sl.THREADS].docs == {} and counts == [{"cloud_report_refused": 1}]


def test_the_script_never_sends_more_than_the_route_takes():
    assert _script().MAX_READ_CHARS == cloud_tasks.MAX_REPORT_BODY_CHARS


def test_the_route_is_shut_when_the_named_account_is_not_an_admin(server, monkeypatch):
    client, db, _ = server
    monkeypatch.setenv("CLOUD_TASK_USER", "sam")
    assert client.post("/api/cloud/report", json={"text": "hi"}, headers=bearer(REPORT_KEY)).status_code == 403
    assert db[sl.THREADS].docs == {}


def test_every_counter_here_is_known():
    assert set(self_counters.CLOUD_TASK_KEYS) <= set(self_counters._PLAIN_KEYS)
    assert {f"cloud_task_{end}" for end in ("shown", "applied", "declined", "failed", "timeout", "refused", "typed")} | {"cloud_report_received", "cloud_report_refused"} == set(self_counters.CLOUD_TASK_KEYS)


# ---- the script the cloud session runs --------------------------------------------------------------------------------------------------------------------

def _script():
    spec = importlib.util.spec_from_file_location("cloud_report", ROOT / "home_link/cloud_report.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_script_sends_the_report_with_or_without_a_key_of_its_own(tmp_path, capsys):
    script, sent = _script(), []

    def sender(method, url, headers, body):
        sent.append((method, url, headers, json.loads(body)))
        return 200, b"{}"

    report = tmp_path / "report.md"
    report.write_text("Step 1 is done.", encoding="utf-8")
    env = {"SAAPP_URL": "https://sonic.example.com/"}
    assert script.main([str(report)], env, sender) == 0
    assert sent[-1] == ("POST", "https://sonic.example.com/api/cloud/report", {"Content-Type": "application/json"}, {"text": "Step 1 is done."})     # the network secret is added outside the machine
    assert script.main([str(report)], {**env, "SAAPP_REPORT_KEY": REPORT_KEY}, sender) == 0
    assert sent[-1][2]["Authorization"] == f"Bearer {REPORT_KEY}"
    assert REPORT_KEY not in capsys.readouterr().out


@pytest.mark.parametrize("env", [{}, {"SAAPP_URL": "http://sonic.example.com"}, {"SAAPP_URL": "https://user:pw@sonic.example.com"},
                                 {"SAAPP_URL": "https://sonic.example.com", "SAAPP_REPORT_KEY": "two words"}])
def test_the_script_sends_nothing_to_an_unsafe_address_or_with_a_broken_key(env, tmp_path, capsys):
    script, sent = _script(), []
    report = tmp_path / "report.md"
    report.write_text("done", encoding="utf-8")
    assert script.main([str(report)], env, lambda *a: sent.append(a)) == 1
    assert sent == [] and "two words" not in capsys.readouterr().out


def test_a_report_piped_in_with_a_stray_byte_is_still_sent(monkeypatch, capsys):
    script, sent = _script(), []
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"done \xff here"), encoding="utf-8"))
    assert script.main(["-"], {"SAAPP_URL": "https://sonic.example.com"}, lambda method, url, headers, body: sent.append(json.loads(body)) or (200, b"{}")) == 0
    assert sent == [{"text": "done \ufffd here"}]


def test_the_script_says_when_sonic_refused_it_and_when_there_is_nothing_to_send(tmp_path, capsys):
    script = _script()
    report = tmp_path / "report.md"
    report.write_text("done", encoding="utf-8")
    env = {"SAAPP_URL": "https://sonic.example.com"}
    assert script.main([str(report)], env, lambda *a: (401, b"{}")) == 1 and "report key" in capsys.readouterr().out
    assert script.main([str(report)], env, lambda *a: (429, b'{"detail": "That is the limit."}')) == 1 and "That is the limit." in capsys.readouterr().out
    report.write_text("  \n", encoding="utf-8")
    assert script.main([str(report)], env, lambda *a: (200, b"{}")) == 1 and "empty" in capsys.readouterr().out
    assert script.main([str(tmp_path / "missing.md")], env) == 1 and script.main([], env) == 2


# ---- what Opus's review found (PR #236) -------------------------------------------------------------------------------------------------------------------

def _slow_card(outcome="Started."):
    """A registered card whose apply does not return until `release` is set: a start that is still on its way."""
    release = threading.Event()

    def apply(proposal):
        release.wait(5)
        return outcome

    proposal = {"proposal_id": "slow", "username": USER, "title": "t", "subject": "cloud task", "card": {}, "apply": apply}
    cards.register(proposal)
    return release


@pytest.mark.parametrize("stop", [False, True])
def test_a_press_still_being_carried_out_is_waited_for_past_the_limit_and_past_stop(stop):
    async def go():
        run = steering.open_run("jack::cloud", [])
        try:
            release = _slow_card()
            waiter = asyncio.create_task(cards.wait_for("slow", timeout=0.05))
            await asyncio.sleep(0.01)
            pressed = asyncio.create_task(cards.decide(USER, "slow", "apply"))
            await asyncio.sleep(0.01)
            if stop:
                steering.request_stop("jack::cloud")
            await asyncio.sleep(0.2)
            early = waiter.done()
            release.set()
            return early, await waiter, await pressed
        finally:
            steering.close_run("jack::cloud", run)

    early, told, replied = asyncio.run(go())
    assert not early and told == {"kind": "applied", "message": "Started."} and replied["status"] == "applied"


def test_a_press_that_outlives_the_extra_wait_is_told_as_unsure_never_as_nothing(monkeypatch):
    monkeypatch.setattr(cards, "CARRY_OUT_SECONDS", 0.05)

    async def go():
        release = _slow_card()
        waiter = asyncio.create_task(cards.wait_for("slow", timeout=0.05))
        await asyncio.sleep(0.01)
        pressed = asyncio.create_task(cards.decide(USER, "slow", "apply"))
        told = await asyncio.wait_for(waiter, 3)
        release.set()
        await pressed
        return told

    told = asyncio.run(go())
    assert told == {"kind": "unsure", "message": ""}
    said = cards.result_text({"subject": "cloud task"}, told)
    assert said.startswith("UNSURE") and "it may have happened" in said


def test_the_turn_still_hears_when_the_request_that_carried_the_press_is_dropped():
    async def go():
        release = _slow_card()
        waiter = asyncio.create_task(cards.wait_for("slow", timeout=2))
        await asyncio.sleep(0.01)
        pressed = asyncio.create_task(cards.decide(USER, "slow", "apply"))
        await asyncio.sleep(0.01)
        pressed.cancel()                       # the browser went away mid-press
        await asyncio.sleep(0.01)
        release.set()
        return await asyncio.wait_for(waiter, 1)

    assert asyncio.run(go()) == {"kind": "applied", "message": "Started."}


@pytest.mark.parametrize("text", ["fix the cloud task card so the button is blue", "don't start a cloud task, just fix it here in app.py", "Don’t run this in the cloud", "do not send it to the cloud",
                                  "fix it here instead of using a cloud session", "why does the cloud session link 404? fix it", "make the cloud task card wider", "run the cloud task tests",
                                  "create a cloud task card in settings", "add the report line, then start the cloud task card animation",
                                  "uploads fail when I have files in the cloud, fix that"])
def test_a_mention_or_a_refusal_leaves_the_edit_alone(text):
    assert not cloud_tasks.asks_for_cloud_task(text)


@pytest.mark.parametrize("text", ["kick off a cloud routine to fix the tests", "spin up a claude session in the cloud to fix it", "create a cloud job for the docs", "kick this off in the cloud",
                                  "I can't get to it, so start a cloud task", "don't wait for me. start a cloud task"])
def test_more_ways_of_asking(text):
    assert cloud_tasks.asks_for_cloud_task(text)


@pytest.mark.parametrize("key", ["", "short", None])
def test_no_report_is_promised_when_none_could_arrive(monkeypatch, key):
    fake_post(monkeypatch)
    monkeypatch.delenv("CLOUD_REPORT_KEY") if key is None else monkeypatch.setenv("CLOUD_REPORT_KEY", key)
    said = service.apply(service.prepare(USER, {"task": TASK}))
    assert "Reports are not set up" in said and "will show" not in said and LINK in said
    monkeypatch.setenv("CLOUD_REPORT_KEY", REPORT_KEY)
    assert "Its report will show" in service.apply(service.prepare(USER, {"task": TASK}))


@pytest.mark.parametrize("hidden", ["\u202e", "\u200b", "\u200d", "\u2066", "\u2060", "\ufeff", "\u00ad", "\x85", "\U000e0041", "\ufe0f", "\U000e0101", "\u3164", "\u180e", "\u034f", "\ue000", "\ud800"])
def test_nothing_the_card_cannot_show_is_sent(hidden):
    assert cloud_tasks.clean_task(f"delete{hidden} nothing") == "delete nothing", hex(ord(hidden))


def test_ordinary_text_in_any_language_is_kept_and_odd_line_breaks_become_lines():
    text = "Fix café, naïve, 日本語, العربية, हिन्दी and 🎉.\n\t- step"
    assert cloud_tasks.clean_task(text) == text
    assert cloud_tasks.clean_task("one\u2028two\u2029three") == "one\ntwo\nthree"
