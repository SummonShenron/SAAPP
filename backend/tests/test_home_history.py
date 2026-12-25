"""The frozen copy of a coding conversation (home_link/history.py) and the home worker answering as it (--with-history). A made-up saved conversation, a fake SDK and an in-memory database: no model,
no network, and nothing of the person's own conversations is read. The secret-shaped strings are put together as the tests run, so that none sits in this public repository."""
import asyncio
import json
import os
import pathlib
import shutil
import sys
import tempfile
import time
from types import SimpleNamespace

import pytest

from backend.tests import test_sonnet_worker as base
from backend.tests.test_sonnet_worker import FakeSDK, both, once, said, thread, w
from backend.utils import sonnet_link as sl

db, project, server, home, fresh, logged = base.db, base.project, base.server, base.home, base.fresh, base.logged          # the worker tests' own fixtures

history = w.history


@pytest.fixture(autouse=True)
def no_list_of_ones_own(tmp_path, monkeypatch):
    """The person's real list is never read here; a test makes its own by writing this file."""
    monkeypatch.setattr(history, "LEAVE_OUT", tmp_path / "leave-out.txt")
NOTES_PATH = "C:\\Users\\someone\\.claude\\projects\\C--code\\memory\\about_them.md"
KEY = "sk-ant-" + "A1b2" * 10
MAIL = "someone" + "@" + "example.com"
APP_KEY = "Ab1_" * 10 + "Ab1"                      # as long as the app's own keys
SESSION = "11111111-2222-3333-4444-555555555555"


def rows():
    def user(uuid, content, **more):
        return {"type": "user", "uuid": uuid, "message": {"role": "user", "content": content}, **more}

    def assistant(uuid, content, **more):
        return {"type": "assistant", "uuid": uuid, "message": {"role": "assistant", "content": content}, **more}

    def note(uuid, parent, kind, **more):
        return {"type": "attachment", "uuid": uuid, "parentUuid": parent, "attachment": {"type": kind, "content": f"the {kind} words"}, **more}

    picture = {"type": "image", "source": {"data": "PICTUREBYTES"}}
    return [
        user("old", "dropped, though it says keep"),
        user("keep", "carried over by the summary"),
        {"type": "system", "subtype": "compact_boundary", "uuid": "b", "compactMetadata": {"preservedMessages": {"allUuids": ["keep"]}}},
        user("s", "This session is being continued"),
        assistant("a1", [{"type": "thinking", "thinking": "a private thought", "signature": "x"}, {"type": "tool_use", "id": "t", "name": "Bash", "input": {"command": f"echo {KEY}"}}]),
        user("u2", [{"type": "tool_result", "tool_use_id": "t", "content": [{"type": "text", "text": f"the output, mail {MAIL}"}, picture]}], toolUseResult={"stdout": KEY}),
        assistant("side", "sidechain words", isSidechain=True),
        assistant("a2", [picture, {"type": "text", "text": "done"}], wireToolInputs={"t": {"command": "the wire copy"}}),
        note("h1", "a2", "prompt_snapshot"),
        note("h2", "h1", "task_status"),
        # what is really saved beside a conversation: the instructions and memory notes, attached and edited files, a plan, and a kind nobody has seen yet
        note("h3", "h2", "instructions", files=[{"path": NOTES_PATH, "content": "MEMORYWORDS"}]),
        note("h4", "h3", "file"),
        note("h5", "h4", "plan_file_reference", planContent="PLANWORDS"),
        note("h6", "h5", "edited_text_file", snippet="SNIPPETWORDS"),
        note("h7", "h6", "a_kind_added_later"),
        {"type": "attachment", "uuid": "at", "parentUuid": "h7", "attachment": {"type": "queued_command", "blocks": [picture]}, "rendered": [{"content": f"address {MAIL}"}]},
        {"type": "api-request-blob", "message": "a whole request, kept by the program", "hash": "x"},
        {"type": "summary", "summary": "a short title"},
    ]


def saved(short, monkeypatch, project, name=SESSION, extra="", more=()):
    monkeypatch.setattr(history, "SESSIONS_ROOT", short / "sessions")
    folder = history.sessions_of(project)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.jsonl").write_text("".join(json.dumps(row) + "\n" for row in [*rows(), *more]) + extra, encoding="utf-8")
    return folder


@pytest.fixture()
def frozen(tmp_path, monkeypatch, project, short):
    saved(short, monkeypatch, project)
    about = history.take(project, folder=tmp_path / "snap")
    return about, tmp_path / "snap"


# ---- what goes into the copy --------------------------------------------------------------------------------------------------------------------------

def test_the_copy_is_the_live_part_without_reasoning_pictures_or_anything_shaped_like_a_secret(frozen):
    about, folder = frozen
    text = (folder / history.SNAPSHOT).read_text(encoding="utf-8")
    for gone in ("dropped, though", "a private thought", "sidechain words", "PICTUREBYTES", KEY, MAIL, "toolUseResult", "wireToolInputs", "the wire copy", "prompt_snapshot words", "MEMORYWORDS", "the file words", "PLANWORDS", "SNIPPETWORDS", "a_kind_added_later", "task_status words", "a whole request"):
        assert gone not in text, gone
    for there in ("carried over by the summary", "This session is being continued", "(used the tool Bash:", "(the tool returned: the output", "(reasoning left out)", "(a picture or file, left out)", "done"):
        assert there in text, there
    kept = [json.loads(line) for line in text.splitlines()]
    assert [row.get("uuid") for row in kept] == ["keep", "b", "s", "a1", "u2", "a2", "at", None] and about["rows"] == 8 and about["blanked"] == 3          # the key once, the address twice
    assert kept[6]["parentUuid"] == "a2"                          # what hung from the removed rows joins the row before them
    assert all(block["type"] == "text" for row in kept if isinstance(row.get("message", {}).get("content"), list) for block in row["message"]["content"])
    assert about["session"] == SESSION and len(about["id"]) == 12 and about["tokens"] > 0


def test_a_half_written_last_line_is_passed_over_and_no_part_file_is_left(tmp_path, monkeypatch, project, short):
    saved(short, monkeypatch, project, extra='{"type": "user", "uuid": "half')
    assert history.take(project, folder=tmp_path / "snap")["rows"] == 8 and sorted(p.name for p in (tmp_path / "snap").iterdir()) == [history.ABOUT, history.SNAPSHOT]


def test_the_conversation_used_last_is_taken_unless_one_is_named_and_its_name_is_said(tmp_path, monkeypatch, project, short):
    folder = saved(short, monkeypatch, project)
    saved(short, monkeypatch, project, name="bigger", more=[{"type": "user", "uuid": "z", "message": {"role": "user", "content": "x" * 5000}}])
    saved(short, monkeypatch, project, name="latest", more=[{"type": "custom-title", "customTitle": "older name"}, {"type": "custom-title", "customTitle": f"The home link for {MAIL}"}])
    for age, name in enumerate(("latest", SESSION, "bigger")):
        os.utime(folder / f"{name}.jsonl", (time.time() - 100 * age,) * 2)
    about = history.take(project, folder=tmp_path / "snap")
    assert (about["session"], about["title"]) == ("latest", f"The home link for {history.BLANK}")
    assert history.take(project, SESSION, folder=tmp_path / "snap")["title"] == ""
    shutil.copy(folder / f"{SESSION}.jsonl", folder.parent / "outside.jsonl")           # a file that is there, but not one of this project's conversations
    for wrong in ("nothing-here", "../outside"):
        with pytest.raises(history.HistoryError):
            history.take(project, wrong, folder=tmp_path / "snap")


def test_with_no_saved_conversation_it_says_so_and_there_is_nothing_to_load(tmp_path, monkeypatch, project):
    monkeypatch.setattr(history, "SESSIONS_ROOT", tmp_path / "none")
    with pytest.raises(history.HistoryError):
        history.take(project, folder=tmp_path / "snap")
    assert history.load(tmp_path / "snap") is None


def test_a_copy_whose_conversation_is_gone_is_not_used(frozen):
    about, folder = frozen
    assert history.load(folder) == about
    (folder / history.SNAPSHOT).unlink()
    assert history.load(folder) is None


@pytest.mark.parametrize("text", [KEY, "ghp_" + "a1" * 12, "github_pat_" + "a1" * 15, "AIza" + "b2" * 18, "xoxb-" + "1" * 12, "AKIA" + "A" * 16, "eyJ" + "a" * 10 + "." + "b" * 10 + "." + "c" * 10,
                                  "mongodb+srv://bob:" + "hunter2pw" + "@db.invalid/x", "Authorization: Bearer " + "abc123" * 4, "-----BEGIN " + "PRIVATE KEY-----\nMIIBVgIBADAN\n",
                                  "redis://bob:" + "hunter2pw" + "@localhost:6379", APP_KEY, "0a1b2c3d." + APP_KEY, "MUSE_PROBE_TOKEN=" + "abc123def456ghi789", '"client_secret": "' + "q1w2e3r4t5y6u7i8o9" + '"', "password: " + "correct9horse9battery", MAIL])
def test_what_looks_private(text):
    assert history.looks_private(f"before {text} after")
    counted = [0]
    cleaned = history.scrub({"a": [f"before {text}"]}, counted)
    assert history.BLANK in cleaned["a"][0] and counted[0] >= 1


@pytest.mark.parametrize("text", ["token = secrets.token_hex(4)", "api_key = os.environ.get('GOOGLE_API_KEY')", "backend/tests/test_checkin_tools.py::def search", "uses: actions/checkout@v4",
                                  "commit 34742319c0ffee34742319c0ffee34742319c0ff", "GOOGLE_API_KEY=test-not-real", "claim_token: str(token)", "npm i @types/node", "a" * 43, "Ab1" * 15, "the key is in the settings"])
def test_ordinary_words_and_code_are_left_alone(text):
    assert not history.looks_private(text)


# ---- the worker answering as the copy ----------------------------------------------------------------------------------------------------------------

class Watched:
    """What was in the session's folder of saved conversations when it was asked, and after."""

    def __init__(self, sdk):
        self.seen, self.folders = [], []
        sdk.on_question = self.look

    async def look(self, client):
        projects = pathlib.Path(client.options.env["CLAUDE_CONFIG_DIR"]) / "projects"
        self.seen.append({p.name: p.read_bytes() for p in projects.rglob("*.jsonl")})
        self.folders.append(projects)


@pytest.fixture()
def short():
    """A scratch folder with a short path: the saved conversation's folder is named after it, whole, and pytest's own paths would pass Windows' limit."""
    folder = pathlib.Path(tempfile.mkdtemp(prefix="h-"))
    yield folder
    shutil.rmtree(folder, ignore_errors=True)


@pytest.fixture()
def copying(home, frozen, tmp_path, short):
    """copying(sdk) gives a worker that answers as the frozen copy."""
    def build(sdk, daily=5.0, sign_in=None, **more):
        about, folder = frozen
        worker = home(sdk, daily=daily, scratch=short / "w", sign_in=sign_in, copy=about, snapshot_folder=folder, plan_path=tmp_path / "plan.json")
        for name, value in more.items():
            setattr(worker, name, value)
        return worker

    return build


def with_tools(sdk):
    sdk.tool = lambda name, words, parameters: (lambda handler: SimpleNamespace(name=name, handler=handler))
    sdk.create_sdk_mcp_server = lambda name, tools: SimpleNamespace(tools=tools)
    return sdk


def test_a_channel_turn_resumes_a_fork_of_the_copy_says_so_and_takes_the_copy_away_after(db, home, frozen, tmp_path, copying):
    about, folder = frozen
    sdk = FakeSDK(said("I remember the history bug.", 0.98))
    watched = Watched(sdk)
    worker = copying(sdk)
    first = []
    both(worker, lambda: first.append(base.channel_turn(db)))
    (client,) = sdk.clients
    options = client.options
    assert (options.resume, options.fork_session, options.max_budget_usd, options.env["DISABLE_AUTO_COMPACT"]) == (SESSION, True, w.HISTORY_LIMITS.budget, "1")
    assert options.tools == [] == options.allowed_tools and options.setting_sources == [] and "Read" in options.disallowed_tools
    assert options.system_prompt.startswith("You are a copy") and about["taken"][:10] in options.system_prompt and "look_up" not in options.system_prompt and "Muse" in options.system_prompt
    assert client.prompts[0] == w.NEW_CONVERSATION + f"{sl.INSTRUCTIONS['channel']}\n\nYou are Home Sonnet.\n\nIt is your turn."
    assert watched.seen == [{f"{SESSION}.jsonl": (folder / history.SNAPSHOT).read_bytes()}]
    assert not list(watched.folders[0].rglob("*.jsonl")) and (folder / history.SNAPSHOT).exists()
    call = thread(db, first[0])["calls"][0]
    assert call["history"] == {"id": about["id"], "taken": about["taken"], "tokens": about["tokens"]} and call["system"] == options.system_prompt


def test_without_a_copy_nothing_is_resumed_and_nothing_is_labelled(db, home):
    sdk = FakeSDK(said("Hello.", 0.02))
    worker = home(sdk)
    first = []
    both(worker, lambda: first.append(base.channel_turn(db)))
    assert not hasattr(sdk.clients[0].options, "resume") and "DISABLE_AUTO_COMPACT" not in sdk.clients[0].options.env
    assert "history" not in thread(db, first[0])["calls"][0] and sdk.clients[0].options.max_budget_usd == w.LIMITS["channel"].budget


def test_a_task_from_sonic_is_never_answered_with_the_history(db, home, frozen, tmp_path, copying):
    sdk = FakeSDK(said("Sure.", 0.02))
    watched = Watched(sdk)
    made = base.ask_talk(db)
    once(copying(sdk))
    (client,) = sdk.clients
    assert not hasattr(client.options, "resume") and client.options.system_prompt == w.SYSTEM and client.options.max_budget_usd == w.LIMITS["talk"].budget
    assert watched.seen == [{}] and thread(db, made)["messages"][-1]["text"] == "Sure."


def test_the_answer_to_a_task_is_not_filtered_as_the_copys_words_are(db, home, copying):
    made = base.ask_talk(db)
    once(copying(FakeSDK(said(f"Write to {MAIL}.", 0.02))))
    assert thread(db, made)["messages"][-1]["text"] == f"Write to {MAIL}."


def test_the_copy_is_never_put_behind_a_task_even_if_asked(frozen, tmp_path):
    sdk = FakeSDK()
    options = w.make_options(sdk, tmp_path, tmp_path / "config", ("X", "y"), w.MODEL, 1.0, 3, copy=frozen[0])
    assert not hasattr(options, "resume") and options.system_prompt == w.SYSTEM and "DISABLE_AUTO_COMPACT" not in options.env


def test_a_check_in_keeps_its_session_and_says_it_is_new_only_once(db, home, frozen, tmp_path, copying):
    sdk = FakeSDK(said("The names.", 1.0), said("Bye.\nEND", 1.03))
    worker = copying(sdk, daily=1.2, copy={**frozen[0], "tokens": 250_000})          # the second turn has 0.20 left: enough to go on, not to load the copy again
    first = []
    both(worker, lambda: first.append(base.checkin(db)), lambda: sl.post_checkin(db, "jack", first[0], "Why those?"))
    (client,) = sdk.clients
    assert client.prompts[0].startswith(w.NEW_CONVERSATION) and w.NEW_CONVERSATION not in client.prompts[1]
    assert [m["text"] for m in thread(db, first[0])["messages"] if m["from"] == "sonnet"] == ["The names.", "Bye."]


def test_the_copy_is_not_loaded_without_room_in_the_day_for_it(db, home, frozen, tmp_path, copying):
    sdk = FakeSDK()
    worker = copying(sdk, daily=1.0, copy={**frozen[0], "tokens": 300_000})          # about $1.20 to load
    first = []
    both(worker, lambda: first.append(base.channel_turn(db)))
    assert thread(db, first[0])["status"] == sl.FAILED and sdk.clients == []


@pytest.mark.parametrize("leak", [KEY, MAIL])
def test_a_reply_that_looks_private_is_neither_sent_nor_kept(db, home, frozen, tmp_path, leak, copying):
    worker = copying(FakeSDK(said(f"Here it is: {leak}", 0.9)))
    first = []
    both(worker, lambda: first.append(base.channel_turn(db)))
    view = thread(db, first[0])
    assert view["status"] == sl.FAILED and [m["from"] for m in view["messages"]] == ["sonic"] and "reply" not in view["calls"][0]
    assert leak not in json.dumps(view, default=str) and any("held back" in line for line in home.lines) and not any(leak in line for line in home.lines)


def test_without_a_copy_a_reply_is_sent_as_it_is(db, home):
    worker = home(FakeSDK(said(f"Write to {MAIL}.", 0.02)))
    first = []
    both(worker, lambda: first.append(base.channel_turn(db)))
    assert thread(db, first[0])["messages"][-1]["text"] == f"Write to {MAIL}."


def test_a_search_that_looks_private_is_not_sent(db, home, frozen, tmp_path, copying):
    sdk, answers = with_tools(FakeSDK(said("Hello.", 0.9))), []

    async def search(client):
        answers.append(await client.options.mcp_servers["sonic"].tools[0].handler({"query": f"mail {MAIL}"}))

    sdk.on_question = search
    worker = copying(sdk)
    sent = []
    worker.link.lookup = lambda *args: sent.append(args) or "found"

    def turn():
        sl.check_in(db, sl._live_keys(db, "jack")[0], checkins=True, channel=True)
        sl.open_thread(db, "jack", sl.CHANNEL, sl.MESSAGE, "It is your turn.", tools=("look_up_threads",))

    both(worker, turn)
    assert sent == [] and "not run" in answers[0]["content"][0]["text"]
    assert "searches the saved record of earlier threads" in sdk.clients[0].options.system_prompt


def test_a_session_that_cannot_start_leaves_no_copy_of_the_conversation(db, home, frozen, tmp_path, copying):
    sdk = FakeSDK()

    async def refuse(self):
        raise RuntimeError("no")

    sdk.ClaudeSDKClient.connect = refuse
    worker = copying(sdk)
    first = []
    both(worker, lambda: first.append(base.channel_turn(db)))
    assert thread(db, first[0])["status"] == sl.FAILED and not list((worker.scratch / "config").rglob("*.jsonl"))


def test_every_thread_as_the_copy_works_in_the_same_folder_so_the_history_stays_cached(db, home, copying):
    sdk = FakeSDK(said("One.", 0.5), said("Two.", 0.5))
    worker = copying(sdk)
    both(worker, lambda: base.channel_turn(db), lambda: base.channel_turn(db))
    first, second = sdk.clients
    assert first.options.cwd == second.options.cwd and pathlib.Path(first.options.cwd).parent.name == "history"


def test_without_a_copy_each_thread_has_its_own_folder(db, home):
    sdk = FakeSDK(said("One.", 0.02), said("Two.", 0.02))
    worker = home(sdk)
    both(worker, lambda: base.channel_turn(db), lambda: base.channel_turn(db))
    assert sdk.clients[0].options.cwd != sdk.clients[1].options.cwd


# ---- the plan's use ------------------------------------------------------------------------------------------------------------------------------------

def signal(five, week, resets=None, overage=False):
    resets = resets or int(time.time()) + 3600
    return {"isUsingOverage": overage, "unifiedWindows": {"five_hour": {"utilization": five, "resetsAt": resets}, "seven_day": {"utilization": week, "resetsAt": resets}}}


def signalling(sdk, raw):
    """The fake SDK, sending a rate limit event before each reply as the real one does."""
    class Signal:
        def __init__(self):
            self.rate_limit_info = SimpleNamespace(raw=raw)

    class Client(sdk.ClaudeSDKClient):
        async def receive_response(self):
            yield Signal()
            async for message in super().receive_response():
                yield message

    sdk.RateLimitEvent, sdk.ClaudeSDKClient = Signal, Client
    return sdk


def test_the_plans_use_is_kept_with_the_turn_and_remembered(db, home, frozen, tmp_path, copying):
    worker = copying(signalling(FakeSDK(said("Hello.", 0.9)), signal(0.16, 0.12)))
    first = []
    both(worker, lambda: first.append(base.channel_turn(db)))
    assert thread(db, first[0])["calls"][0]["plan"] == {"five_hour": 0.16, "seven_day": 0.12, "overage": False}
    assert json.loads((tmp_path / "plan.json").read_text(encoding="utf-8"))["five_hour"] == 0.16 and worker.blocked() == ""
    again = w.Worker(worker.link, worker.sdk, worker.project, worker.scratch, worker.ledger, ("x", "y"), copy=frozen[0], snapshot_folder=frozen[1], plan_path=tmp_path / "plan.json")
    assert again.plan == worker.plan


@pytest.mark.parametrize("five, week, overage, past, says", [
    (0.79, 0.94, False, False, ""), (0.80, 0.10, False, False, "5-hour window was 80% used"), (0.10, 0.95, False, False, "week was 95% used"),
    (0.10, 0.10, True, False, "usage credits"), (0.99, 0.99, True, True, "")])          # once the windows have reset, what was seen counts no more
def test_when_the_copy_takes_no_turns(five, week, overage, past, says):
    plan = w.read_plan(signal(five, week, resets=int(time.time()) + (-60 if past else 3600), overage=overage))
    found = w.plan_block(plan, time.time())
    assert says in found and bool(found) == bool(says)


def _window(used=0.1, resets=1):
    return {"unifiedWindows": {"five_hour": {"utilization": used, "resetsAt": resets}}}


@pytest.mark.parametrize("raw", [_window(used=float("nan")), _window(used=float("inf")), _window(used=-1), _window(used=101), _window(used=10**400), _window(resets=float("nan")), _window(resets=float("inf")),
                                 _window(resets=10**400), None, "no", {}, {"unifiedWindows": "no"}, {"unifiedWindows": {"five_hour": {"utilization": "high", "resetsAt": 1}}}, {"isUsingOverage": True}])
def test_a_signal_not_in_the_expected_shape_is_left_out(raw):
    assert w.read_plan(raw) == {} and w.plan_block(w.read_plan(raw), time.time()) == ""


def test_with_the_window_nearly_full_quiet_turns_wait_and_tasks_are_still_taken(db, home, frozen, tmp_path, copying):
    sdk = FakeSDK(said("On it.", 0.02))
    worker = copying(sdk, plan=w.read_plan(signal(0.9, 0.2)))
    waiting = base.channel_turn(db)
    task = base.ask_talk(db)
    once(worker)
    assert thread(db, waiting)["status"] == sl.WAITING and thread(db, task)["messages"][-1]["text"] == "On it."
    assert any("are waiting: your 5-hour window was 90% used" in line for line in home.lines)


def test_without_a_copy_a_full_window_holds_nothing_back(db, home):
    worker = home(FakeSDK())
    worker.plan = w.read_plan(signal(0.99, 0.99))
    assert worker.blocked() == ""


# ---- what the server keeps -----------------------------------------------------------------------------------------------------------------------------

def test_the_server_keeps_the_label_and_the_plan_only_in_their_expected_shape():
    told = sl._told({"history": {"id": "i" * 50, "taken": "t" * 80, "tokens": "lots", "words": KEY}, "plan": {"five_hour": 0.123456, "seven_day": "x", "overage": "yes", "more": 1}})
    assert told == {"history": {"id": "i" * 20, "taken": "t" * 40, "tokens": 0}, "plan": {"five_hour": 0.1235, "overage": False}}
    assert sl._told({"history": "yes", "plan": {"seven_day": None}}) == {} == sl._told({})


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -1, 101, 10**400, int("9" * 30)])
def test_a_number_that_cannot_be_kept_or_sent_back_is_left_out(bad):
    told = sl._told({"history": {"tokens": bad if isinstance(bad, int) and bad != 101 else -1}, "plan": {"five_hour": bad, "seven_day": 0.5}})
    assert told == {"history": {"id": "", "taken": "", "tokens": 0}, "plan": {"seven_day": 0.5, "overage": False}}
    json.dumps(told, allow_nan=False)


def test_the_largest_figures_that_can_be_kept_are():
    told = sl._told({"history": {"tokens": 10**9}, "plan": {"five_hour": 100, "seven_day": 0}})
    assert told["history"]["tokens"] == 10**9 and told["plan"] == {"five_hour": 100.0, "seven_day": 0.0, "overage": False}


# ---- the command --------------------------------------------------------------------------------------------------------------------------------------

def test_taking_a_copy_needs_no_key_and_calls_no_model(tmp_path, monkeypatch, project, capsys, short, logged):
    saved(short, monkeypatch, project)
    monkeypatch.setattr(history, "SNAPSHOT_DIR", tmp_path / "snap")
    monkeypatch.setattr(w, "read_keys", lambda *args, **kwargs: pytest.fail("no key is needed"))
    assert w.main(["--project", str(project), "--take-snapshot"]) == 0
    shown, told = capsys.readouterr().out, "\n".join(logged)
    assert SESSION in shown and "(no name)" in shown and "3 things that looked private blanked" in told
    assert "carried over" not in shown + told and MAIL not in shown + told and str(tmp_path) not in told
    assert history.load(tmp_path / "snap")["session"] == SESSION
    assert w.main(["--project", str(project), "--take-snapshot", "--session", "nothing-here"]) == 1


def test_with_history_needs_a_copy_first(tmp_path, monkeypatch, logged):
    monkeypatch.setattr(history, "SNAPSHOT_DIR", tmp_path / "snap")
    monkeypatch.setattr(w, "read_keys", lambda *args, **kwargs: pytest.fail("not reached"))
    assert w.main(["--url", base.URL, "--with-history"]) == 1 and "--take-snapshot" in logged[-1]


@pytest.mark.parametrize("flags, has_copy, daily", [([], False, w.DAILY_BUDGET), (["--with-history"], True, w.HISTORY_DAILY_BUDGET), (["--with-history", "--daily-budget", "3"], True, 3.0)])
def test_only_the_flag_answers_with_history_and_it_has_its_own_daily_budget(frozen, monkeypatch, flags, has_copy, daily):
    seen = {}

    def worker(*args, **kwargs):
        seen.update(daily=args[7], copy=kwargs["copy"])
        raise w.WorkerError("stop here")

    monkeypatch.setattr(history, "SNAPSHOT_DIR", frozen[1])
    monkeypatch.setitem(sys.modules, "claude_agent_sdk", SimpleNamespace())
    monkeypatch.setattr(w, "read_keys", lambda *args, **kwargs: ("a.b", ("x", "y")))
    monkeypatch.setattr(w, "Worker", worker)
    assert w.main(["--url", base.URL, *flags]) == 1
    assert seen["daily"] == daily and bool(seen["copy"]) == has_copy


# ---- the private preview ------------------------------------------------------------------------------------------------------------------------------

@pytest.fixture()
def previewing(frozen, tmp_path, monkeypatch):
    """previewing(sdk, *flags) runs `--preview` as the command would, with no link key and nowhere to send anything. Gives the exit code."""
    def run(sdk, *flags):
        monkeypatch.setattr(history, "SNAPSHOT_DIR", frozen[1])
        monkeypatch.setattr(w, "HERE", tmp_path)
        monkeypatch.setitem(sys.modules, "claude_agent_sdk", sdk)
        monkeypatch.setenv(w.PLAN_VARIABLE, "sk-ant-TEST")
        monkeypatch.delenv("SONNET_LINK_KEY", raising=False)
        monkeypatch.delenv("SONNET_LINK_URL", raising=False)
        monkeypatch.setattr(w, "Link", lambda *a, **k: pytest.fail("the preview talks to nobody"))
        monkeypatch.setattr(w.getpass, "getpass", lambda *a: pytest.fail("nothing more is asked for"))
        return w.main(["--preview", *flags])
    return run


def spent(tmp_path):
    return w.Ledger(tmp_path / "spend.json").spent()


def test_the_preview_asks_the_copy_once_and_shows_the_answer_only_here(previewing, tmp_path, capsys, logged):
    sdk = FakeSDK(said("I would tell it about the history cut.", 0.61))
    watched = Watched(sdk)
    assert previewing(sdk) == 0
    (client,) = sdk.clients
    assert client.options.resume == SESSION and client.options.allowed_tools == [] and client.options.system_prompt.startswith("You are a copy")
    assert client.prompts == [w.NEW_CONVERSATION + w.PREVIEW_QUESTION] and not client.connected
    shown, told = capsys.readouterr().out, "\n".join(logged)
    assert "I would tell it about the history cut." in shown and w.PREVIEW_QUESTION in shown
    assert "history cut" not in told and "Nothing is sent to Sonic or Muse" in told and "About $0.61" in told
    assert spent(tmp_path) == pytest.approx(0.61) and not list(watched.folders[0].rglob("*.jsonl")) and not pathlib.Path(client.options.cwd).exists()


def test_a_question_of_your_own_is_asked_as_written(previewing):
    sdk = FakeSDK(said("Fine.", 0.5))
    assert previewing(sdk, "What are you?") == 0
    assert sdk.clients[0].prompts == [w.NEW_CONVERSATION + "What are you?"]


def test_the_preview_says_how_full_the_plan_is(previewing, logged):
    assert previewing(signalling(FakeSDK(said("Hello.", 0.6)), signal(0.16, 0.12))) == 0
    assert "5-hour window is 16% used and your week 12%" in logged[-1]


@pytest.mark.parametrize("leak", [KEY, MAIL])
def test_a_preview_answer_that_looks_private_is_not_shown(previewing, capsys, logged, leak):
    assert previewing(FakeSDK(said(f"Here: {leak}", 0.6))) == 0
    assert leak not in capsys.readouterr().out and leak not in "\n".join(logged) and any("not shown" in line for line in logged)


def test_a_preview_answer_holding_a_listed_word_is_not_shown(previewing, capsys, logged):
    history.LEAVE_OUT.write_text("gardening\n", encoding="utf-8")
    assert previewing(FakeSDK(said("They like Gardening.", 0.6))) == 0
    assert "Gardening" not in capsys.readouterr().out + "\n".join(logged) and any("not shown" in line for line in logged)


def test_the_preview_waits_when_the_plan_is_nearly_full(previewing, tmp_path, logged):
    (tmp_path / "plan.json").write_text(json.dumps(w.read_plan(signal(0.9, 0.2))), encoding="utf-8")
    sdk = FakeSDK()
    assert previewing(sdk) == 1 and sdk.clients == [] and "5-hour window was 90% used" in logged[-1]


def test_the_preview_is_not_run_without_room_in_the_day_for_it(previewing, tmp_path, logged):
    w.Ledger(tmp_path / "spend.json").add(w.HISTORY_DAILY_BUDGET - 0.01)
    sdk = FakeSDK()
    assert previewing(sdk) == 1 and sdk.clients == [] and "budget" in logged[-1]


@pytest.mark.parametrize("reply, words, cost", [(RuntimeError("secret words"), "failed (RuntimeError)", w.HISTORY_LIMITS.budget), (said("half", 0.2, is_error=True), "did not finish", 0.2)])
def test_a_preview_that_fails_says_only_what_kind_and_is_still_counted(previewing, tmp_path, capsys, logged, reply, words, cost):
    assert previewing(FakeSDK(reply)) == 1
    assert words in logged[-1] and "secret words" not in "\n".join(logged) + capsys.readouterr().out and spent(tmp_path) == pytest.approx(cost)


def test_the_preview_needs_a_copy_first(tmp_path, monkeypatch, logged):
    monkeypatch.setattr(history, "SNAPSHOT_DIR", tmp_path / "none")
    monkeypatch.setattr(w, "read_keys", lambda *args, **kwargs: pytest.fail("not reached"))
    assert w.main(["--preview"]) == 1 and "--take-snapshot" in logged[-1]


# ---- what a past tool call was given ------------------------------------------------------------------------------------------------------------------

def built(tmp_path, *messages, words=()):
    """The copy made from these (role, content) messages, as text."""
    source, target = tmp_path / "in.jsonl", tmp_path / "out.jsonl"
    source.write_text("".join(json.dumps({"type": role, "uuid": f"u{n}", "message": {"role": role, "content": content}}) + "\n" for n, (role, content) in enumerate(messages)), encoding="utf-8")
    counts = history.build(source, target, words)
    return target.read_text(encoding="utf-8"), counts


def call(name, given, ident="t"):
    return [{"type": "tool_use", "id": ident, "name": name, "input": given}]


SECRETS = [KEY, "ghp_" + "a1" * 12, "AKIA" + "A" * 16, APP_KEY, "hunter2" * 3, "c0rrectHorse!"]
WRITTEN = ["a\n{}", "a\t{}", "a\r{}", '"token": "{}"', 'password = "{}"', "password = '{}'", "{}"]


@pytest.mark.parametrize("secret, around", [(KEY, "a\n{}"), (KEY, "a\t{}"), (SECRETS[1], "a\n{}"), (SECRETS[2], "a\r{}"), (APP_KEY, "a\t{}"), (APP_KEY, "a\n{}"), (SECRETS[4], '"token": "{}"'),
                                            (SECRETS[5], 'password = "{}"'), (SECRETS[5], "password = '{}'")])
def test_a_secret_is_blanked_wherever_a_call_or_its_result_holds_it(tmp_path, secret, around):
    words = around.format(secret)
    for messages in ([("assistant", call("Write", {"content": words}))], [("assistant", call("Write", {"nested": [{"content": words}]}))],
                     [("user", [{"type": "tool_result", "tool_use_id": "t", "content": words}])], [("user", words)],
                     [("assistant", call("Write", {"content": json.dumps({"copied": words})}))], [("user", json.dumps(words))]):
        text, counts = built(tmp_path, *messages)
        assert secret not in text and counts["blanked"] >= 1, messages


@pytest.mark.parametrize("words, secret", [("Authorization: Bearer\n" + "abc123" * 4, "abc123abc123"), ('password =\n"c0rrect!"', "c0rrect!"), ("token:\n" + "a1b2" * 6, "a1b2a1b2")])
def test_a_secret_on_the_line_after_its_name_is_blanked_inside_a_call(tmp_path, words, secret):
    text, _ = built(tmp_path, ("assistant", call("Write", {"content": words})))
    assert secret not in text


def test_a_call_whose_input_is_a_key_and_value_is_blanked_too(tmp_path):
    text, _ = built(tmp_path, ("assistant", call("Set", {"api_key": "a1b2" * 6, "password": "c0rrect!"})))
    assert "a1b2a1b2" not in text and "c0rrect!" not in text


@pytest.mark.parametrize("text", ["password: str", '<input type="password" name="password" />', 'const password = ""', "password = os.environ['PASSWORD']", "def check(password, hashed):",
                                  "getElementById('password').value = typed", "PASSWORD=$x"])
def test_code_that_names_a_password_without_holding_one_is_left_alone(text):
    assert not history.looks_private(text)


@pytest.mark.parametrize("text", ['password = "correct-horse-battery"', "passwd: 'Summer2026!'", '{\\"password\\": \\"letmein-now\\"}', "DB_PASSWORD=plainwords"])
def test_a_password_with_no_digit_or_only_a_few_letters_is_blanked(text):
    assert history.looks_private(text)


@pytest.mark.parametrize("given", [{"file_path": NOTES_PATH, "content": "NOTEWORDS"}, {"command": "cd /c/Users/someone/.claude/projects/C--code/memory && cat x.md # NOTEWORDS"},
                                   {"path": "somewhere/MEMORY.md", "new_string": "NOTEWORDS"}])
def test_calls_on_the_saved_notes_are_left_out_with_what_they_returned(tmp_path, given):
    text, _ = built(tmp_path, ("assistant", call("Edit", given, "n") + call("Read", {"file_path": "app.py"}, "other")),
                    ("user", [{"type": "tool_result", "tool_use_id": "n", "content": "NOTEWORDS back"}, {"type": "tool_result", "tool_use_id": "other", "content": "APPWORDS"}]))
    assert "NOTEWORDS" not in text and "used the tool Edit on saved notes" in text and "saved notes, left out" in text
    assert "APPWORDS" in text and "app.py" in text


def test_sonics_own_memory_file_is_still_part_of_the_work(tmp_path):
    text, _ = built(tmp_path, ("assistant", call("Read", {"file_path": ".sonic/memory.md"})), ("assistant", "the memory folder of the app"))
    assert ".sonic/memory.md" in text and "left out" not in text


# ---- the person's own list ----------------------------------------------------------------------------------------------------------------------------

def test_every_line_holding_a_listed_word_is_blanked_and_nothing_else(tmp_path):
    text, counts = built(tmp_path, ("user", "keep this line\nabout my Gardening habit\nand this"), ("assistant", call("Write", {"content": "one\ngardening two"})),
                         ("assistant", [{"type": "text", "text": "You said GARDENING."}]), words=("gardening", "user", "text", "message"))
    assert "ardening" not in text and "ARDENING" not in text and "keep this line" in text and "and this" in text
    rows_ = [json.loads(line) for line in text.splitlines()]
    assert [row["type"] for row in rows_] == ["user", "assistant", "assistant"] and [row["message"]["role"] for row in rows_] == ["user", "assistant", "assistant"]
    assert [row["uuid"] for row in rows_] == ["u0", "u1", "u2"] and rows_[2]["message"]["content"][0]["type"] == "text" and counts["listed"] >= 3


def test_the_list_leaves_a_rows_own_bookkeeping_alone(tmp_path):
    row = {"type": "user", "uuid": "gardening-1", "sessionId": "gardening-2", "cwd": "C:/gardening", "message": {"role": "user", "content": "about gardening"}}
    source, target = tmp_path / "in.jsonl", tmp_path / "out.jsonl"
    source.write_text(json.dumps(row) + "\n", encoding="utf-8")
    history.build(source, target, ("gardening",))
    assert json.loads(target.read_text(encoding="utf-8")) == {**row, "message": {"role": "user", "content": history.BLANK}}


def test_a_listed_word_is_taken_from_the_summary_the_attached_record_and_the_name(tmp_path, monkeypatch, project, short):
    saved(short, monkeypatch, project, more=[{"type": "attachment", "uuid": "q", "attachment": {"type": "queued_command", "prompt": "ZEBRA in the prompt"}, "rendered": [{"content": "a ZEBRA too"}]},
                                             {"type": "summary", "summary": "the zebra summary"}, {"type": "custom-title", "customTitle": "Zebra talk"}])
    history.LEAVE_OUT.write_text("zebra\n", encoding="utf-8")
    about = history.take(project, folder=tmp_path / "snap")
    text = (tmp_path / "snap" / history.SNAPSHOT).read_text(encoding="utf-8")
    assert "zebra" not in text.lower() and about["listed"] == 3 and about["title"] == history.BLANK


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16"])
def test_the_list_is_read_however_windows_saved_it(encoding):
    history.LEAVE_OUT.write_text("  Gardening \n\nab\nnew topic\n", encoding=encoding)
    assert history.listed() == ["gardening", "new topic"]


def test_with_no_list_nothing_is_listed():
    assert history.listed() == []


@pytest.mark.parametrize("unreadable", [b"caf\xe9 words", None])
def test_a_list_that_cannot_be_read_stops_the_copy_being_made(tmp_path, monkeypatch, project, short, unreadable):
    saved(short, monkeypatch, project)
    history.LEAVE_OUT.write_bytes(unreadable) if unreadable else history.LEAVE_OUT.mkdir()
    with pytest.raises(history.HistoryError):
        history.take(project, folder=tmp_path / "snap")
    assert not (tmp_path / "snap" / history.SNAPSHOT).exists()


def test_a_reply_or_search_holding_a_listed_word_is_not_sent(db, home, frozen, tmp_path, copying):
    history.LEAVE_OUT.write_text("gardening\n", encoding="utf-8")
    sdk, answers = with_tools(FakeSDK(said("They like Gardening.", 0.9))), []

    async def search(client):
        answers.append(await client.options.mcp_servers["sonic"].tools[0].handler({"query": "their gardening"}))

    sdk.on_question = search
    worker = copying(sdk)
    assert worker.words == ["gardening"]
    sent, first = [], []
    worker.link.lookup = lambda *args: sent.append(args) or "found"

    def turn():
        sl.check_in(db, sl._live_keys(db, "jack")[0], checkins=True, channel=True)
        first.append(sl.open_thread(db, "jack", sl.CHANNEL, sl.MESSAGE, "It is your turn.", tools=("look_up_threads",))["thread_id"])

    both(worker, turn)
    assert sent == [] and "not run" in answers[0]["content"][0]["text"]
    kept = json.dumps(thread(db, first[0]), default=str)
    assert "Gardening" not in kept and thread(db, first[0])["status"] == sl.FAILED


def test_the_same_reply_is_sent_when_the_word_is_not_listed(db, home, frozen, tmp_path, copying):
    worker = copying(FakeSDK(said("They like Gardening.", 0.9)))
    first = []
    both(worker, lambda: first.append(base.channel_turn(db)))
    assert "Gardening" in json.dumps(thread(db, first[0]), default=str)


# ---- the copy a running worker holds ------------------------------------------------------------------------------------------------------------------

def test_a_snapshot_taken_while_the_worker_runs_does_not_take_its_place(db, home, frozen, tmp_path, monkeypatch, project, short, copying):
    about, folder = frozen
    sdk = FakeSDK(said("ok", 0.9))
    watched = Watched(sdk)
    worker = copying(sdk)
    saved(short, monkeypatch, project, name="other", more=[{"type": "user", "uuid": "z", "message": {"role": "user", "content": "THE OTHER CONVERSATION"}}])
    newer = history.take(project, "other", folder=folder)
    assert newer["id"] != about["id"]
    session = asyncio.run(worker._start("0" * 16, w.HISTORY_LIMITS, 5.0, channel=True))
    (held,) = session.saved.glob("*.jsonl")
    assert held.name == f"{SESSION}.jsonl" and "THE OTHER CONVERSATION" not in held.read_text(encoding="utf-8") and session.copy == about


def test_a_copy_that_changed_as_the_worker_started_is_refused(frozen, home, short):
    about, folder = frozen
    (folder / history.SNAPSHOT).write_text("{}\n", encoding="utf-8")
    with pytest.raises(history.HistoryError):
        home(FakeSDK(), scratch=short / "w", copy=about, snapshot_folder=folder)


# ---- the plan's limits and an API key -----------------------------------------------------------------------------------------------------------------

def test_the_plans_limits_do_not_hold_an_api_key_back(tmp_path, copying):
    (tmp_path / "plan.json").write_text(json.dumps(w.read_plan(signal(0.99, 0.97))), encoding="utf-8")
    assert copying(FakeSDK()).blocked()
    assert copying(FakeSDK(), sign_in=(w.API_VARIABLE, "sk-ant-TEST")).blocked() == ""


# ---- a copy too long to use ---------------------------------------------------------------------------------------------------------------------------

def test_the_size_a_copy_may_be():
    assert w.oversize(312_500) == "" and "compact" in w.oversize(312_501) and "$1.50" in w.oversize(400_000)


@pytest.mark.parametrize("command", [["--with-history"], ["--preview"]])
def test_a_copy_too_long_to_use_is_refused_before_anything_is_asked(tmp_path, monkeypatch, logged, command):
    monkeypatch.setattr(history, "load", lambda folder=None: {"id": "x", "session": "y", "taken": "z", "tokens": 400_000})
    monkeypatch.setattr(w, "read_keys", lambda *args, **kwargs: pytest.fail("not reached"))
    assert w.main(["--url", base.URL, *command]) == 1 and "/compact" in logged[-1]


@pytest.mark.parametrize("tokens, code", [(1000, 0), (400_000, 1)])
def test_taking_a_snapshot_says_what_the_list_did_and_whether_the_copy_is_usable(monkeypatch, capsys, logged, tokens, code):
    monkeypatch.setattr(history, "take", lambda project, session: {"title": "t", "session": "s", "tokens": tokens, "blanked": 0, "listed": 4 if code else 0})
    assert w.main(["--take-snapshot"]) == code
    told = "\n".join(logged)
    assert ("4 lines were left out for your list" in told) == bool(code) and ("leave-out.txt" in told) == (not code) and ("/compact" in told) == bool(code)


def test_a_bad_list_is_said_and_nothing_starts(tmp_path, monkeypatch, logged, frozen):
    history.LEAVE_OUT.write_bytes(b"caf\xe9")
    monkeypatch.setattr(history, "SNAPSHOT_DIR", frozen[1])
    monkeypatch.setattr(w, "read_keys", lambda *args, **kwargs: ("key", (w.PLAN_VARIABLE, "sk-ant-TEST")))
    monkeypatch.setitem(sys.modules, "claude_agent_sdk", FakeSDK())
    monkeypatch.setattr(w, "HERE", tmp_path)
    for command in (["--url", base.URL, "--with-history"], ["--preview"]):
        assert w.main(command) == 1 and "could not be read" in logged[-1]
