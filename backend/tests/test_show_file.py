"""Sonic opening a file of the connected folder in the file pane (backend/utils/file_view.py, the show_file tool in tool_agent_node). Nothing is written or read from the person's disk by the server:
the page reads the file itself, so these tests are about WHICH paths may be sent, who is offered the tool, and that it is wired at both ends."""
import ast
import pathlib

import pytest
from unittest.mock import AsyncMock

from backend.services import agent_workflow as aw
from backend.services import local_workspace as lw
from backend.services import native_tools as nt
from backend.services import repo_checkout as rc
from backend.tests.legacy_loop import react_style
from backend.tests.test_local_edits import run_async
from backend.utils import file_view

ROOT = pathlib.Path(__file__).resolve().parents[2]

FILES = {
    "README.md": "# Project\n",
    "docs/guide.md": "# Guide\n",
    "docs/plan.md": "# Plan\n",
    "plans/plan.md": "# Another plan\n",
    "src/app.py": "print('hi')\n",
    "notes/Todo.md": "- a\n",
    ".sonic/memory.md": "private\n",
}


# ---- which path may be sent ------------------------------------------------------------------------------------------------------------------

def test_a_file_the_folder_holds_is_shown_by_its_exact_path():
    assert file_view.resolve("docs/guide.md", FILES) == ("docs/guide.md", "")
    assert file_view.resolve("README.md", FILES) == ("README.md", "")


def test_the_decoration_models_add_is_removed_before_the_lookup():
    for written in ("./docs/guide.md", "`docs/guide.md`", '"docs/guide.md"', "docs/guide.md:12", "docs/guide.md:12-40", "  docs/guide.md  "):
        assert file_view.resolve(written, FILES) == ("docs/guide.md", ""), written


def test_a_difference_of_case_finds_the_one_file_but_a_made_up_path_finds_nothing():
    assert file_view.resolve("readme.md", FILES) == ("README.md", "")
    assert file_view.resolve("notes/todo.md", FILES) == ("notes/Todo.md", "")
    path, problem = file_view.resolve("docs/nope.md", FILES)
    assert path is None and problem == file_view.NOT_FOUND and "find_file" in problem


def test_two_files_that_differ_only_in_case_are_never_guessed_between_but_the_exact_path_still_opens():
    held = {**FILES, "readme.md": "lower\n"}
    assert file_view.resolve("README.md", held) == ("README.md", "")
    assert file_view.resolve("readme.md", held) == ("readme.md", "")
    assert file_view.resolve("Readme.md", held) == (None, file_view.AMBIGUOUS)


@pytest.mark.parametrize("raw", ["", None, 5, "/etc/passwd", "../outside.md", "docs/../../x.md", "C:/x.md", "a\\b.md", "docs//guide.md", "docs/./guide.md", "x" * 600])
def test_a_path_that_could_leave_the_folder_is_refused_without_a_lookup(raw):
    path, problem = file_view.resolve(raw, FILES)
    assert path is None and problem == file_view.NOT_A_PATH


def test_hidden_files_and_secrets_are_refused_even_when_the_snapshot_holds_them():
    held = {**FILES, ".env": "KEY=1\n", "keys/server.pem": "x", "config/credentials.json": "{}"}
    assert file_view.resolve(".sonic/memory.md", held) == (None, file_view.HIDDEN)
    assert file_view.resolve(".env", held) == (None, file_view.SECRET)
    assert file_view.resolve("keys/server.pem", held) == (None, file_view.SECRET)
    assert file_view.resolve("config/credentials.json", held) == (None, file_view.SECRET)


def test_a_case_difference_cannot_reach_a_hidden_file():
    path, problem = file_view.resolve(".SONIC/Memory.md", FILES)
    assert path is None and problem in (file_view.HIDDEN, file_view.NOT_FOUND)


def test_the_result_names_the_path_and_tells_the_model_not_to_paste_the_file_as_well():
    text = file_view.result_text("docs/guide.md")
    assert text.startswith("Opened docs/guide.md in the person's file pane") and "Do not paste the file" in text


# ---- through the tool agent ------------------------------------------------------------------------------------------------------------------

def _connect(user="jack", source="browser"):
    lw.apply_sync(user, "local-rag", [{"path": p, "content": c} for p, c in FILES.items() if not p.startswith(".")], [], True, source=source)


async def _drive(monkeypatch, calls, *, file_pane=True, folder_in_browser=None, username="jack"):
    """Runs tool_agent_node on the native engine with a fake loop that calls each of `calls` through the real dispatcher. Returns what the loop was offered, what each call returned, the events and the counts."""
    from backend.tests.test_tool_agent_node import _setup_github_repo, _state

    monkeypatch.setenv("TOOL_AGENT_ENGINE", "native")
    monkeypatch.setattr(aw, "fetch_and_extract_checkout", lambda *a, **k: (_ for _ in ()).throw(rc.RepoCheckoutError("x")))
    _setup_github_repo(monkeypatch)
    emit = AsyncMock()
    monkeypatch.setattr(aw, "safe_emit_event", emit)
    counts = []
    monkeypatch.setattr("backend.utils.self_counters.record_turn_counts", lambda c, *a, **k: counts.append(dict(c)))
    seen = {"observations": [], "counts": counts, "emit": emit}

    async def fake_run(**kwargs):
        seen["tools"] = [t["name"] for t in kwargs["tools"]]
        seen["menu"] = kwargs["prompt_template"]
        for call in calls:
            seen["observations"].append(await kwargs["act"](call))
        return {"final_answer": "done", "attempts": [], "show_work": False}

    monkeypatch.setattr(aw.native_loop, "run", react_style(fake_run))
    state = {**_state("show me the guide", username=username), "file_pane": file_pane}
    if folder_in_browser is not None:
        state["folder_in_browser"] = folder_in_browser
    await aw.tool_agent_node(state)
    return seen


def _shown(seen):
    return [c.args[1] for c in seen["emit"].call_args_list if c.args[0] == "show_file"]


@run_async
async def test_an_existing_file_is_streamed_to_the_page_once_and_counted(monkeypatch):
    _connect()
    seen = await _drive(monkeypatch, [{"tool_action": "show_file", "args": {"path": "docs/guide.md"}}])
    assert "show_file" in seen["tools"]
    assert _shown(seen) == [{"path": "docs/guide.md"}]
    assert seen["observations"][0].startswith("Opened docs/guide.md in the person's file pane")
    assert {"file_shown": 1} in seen["counts"] and {"file_show_refused": 1} not in seen["counts"]


@run_async
async def test_a_path_the_folder_does_not_hold_streams_nothing_and_says_how_to_find_the_file(monkeypatch):
    _connect()
    seen = await _drive(monkeypatch, [{"tool_action": "show_file", "args": {"path": "docs/made-up.md"}}, {"tool_action": "show_file", "args": {"path": "../x.md"}}])
    assert _shown(seen) == []
    assert seen["observations"][0] == file_view.NOT_FOUND and seen["observations"][1] == file_view.NOT_A_PATH
    assert seen["counts"].count({"file_show_refused": 1}) == 2 and {"file_shown": 1} not in seen["counts"]


@run_async
async def test_the_tool_is_not_offered_and_refuses_when_the_page_has_no_pane(monkeypatch):
    _connect()
    seen = await _drive(monkeypatch, [{"tool_action": "show_file", "args": {"path": "docs/guide.md"}}], file_pane=False)
    assert "show_file" not in seen["tools"] and "- show_file —" not in seen["menu"]
    assert _shown(seen) == [] and seen["observations"][0].startswith("ERROR: this page cannot show a file")
    assert {"file_shown": 1} not in seen["counts"]


@run_async
async def test_the_tool_is_not_offered_and_refuses_when_this_browser_holds_no_folder(monkeypatch):
    _connect()
    seen = await _drive(monkeypatch, [{"tool_action": "show_file", "args": {"path": "docs/guide.md"}}], folder_in_browser=False)
    assert "show_file" not in seen["tools"] and _shown(seen) == [] and seen["observations"][0].startswith("ERROR: this page cannot show a file")


@run_async
async def test_a_folder_a_runner_sent_is_offered_the_tool_even_where_this_browser_holds_no_folder(monkeypatch):
    # The pane reads a runner's folder back from the server's copy (a phone, a browser with no folder access), so "no folder in this browser" does not matter for it.
    _connect(source="runner")
    seen = await _drive(monkeypatch, [{"tool_action": "show_file", "args": {"path": "docs/guide.md"}}], folder_in_browser=False)
    assert "show_file" in seen["tools"] and _shown(seen) == [{"path": "docs/guide.md"}]
    assert seen["observations"][0].startswith("Opened docs/guide.md in the person's file pane") and {"file_shown": 1} in seen["counts"]


def test_what_the_model_is_told_never_promises_pictures_for_a_runner_folder():
    """A runner's folder is text files only; the description and the menu line both say so, and so does the result."""
    assert "only for a folder opened in their browser" in nt.NATIVE_DESCRIPTIONS["show_file"]
    assert "pictures are shown" not in nt.NATIVE_DESCRIPTIONS["show_file"].replace("pictures are shown only for a folder opened in their browser", "")
    source = open(aw.__file__, encoding="utf-8").read()
    line = source[source.index('"- show_file \u2014 args: path'):] if '"- show_file \u2014 args: path' in source else source[source.index("- show_file — args: path"):]
    line = line[:line.index("\n            )")]
    assert "only for a folder opened in their browser" in line and "pictures are shown." not in line
    assert "pictures" in file_view.PANE_NOTE and "in their own browser" in file_view.PANE_NOTE


@run_async
async def test_a_runner_folder_still_refuses_a_path_the_server_copy_does_not_hold(monkeypatch):
    _connect(source="runner")
    seen = await _drive(monkeypatch, [{"tool_action": "show_file", "args": {"path": "docs/made-up.md"}}], folder_in_browser=False)
    assert _shown(seen) == [] and seen["observations"][0] == file_view.NOT_FOUND


@run_async
async def test_with_no_connected_folder_there_is_nothing_to_show(monkeypatch):
    seen = await _drive(monkeypatch, [{"tool_action": "show_file", "args": {"path": "docs/guide.md"}}])
    assert "show_file" not in seen["tools"] and _shown(seen) == []


# ---- wired at both ends ----------------------------------------------------------------------------------------------------------------------

def test_the_schema_the_description_and_the_counters_exist_and_every_counter_is_recorded():
    from backend.utils import self_counters

    assert "show_file" in nt.REGISTRY and set(nt.REGISTRY["show_file"]["required"]) == {"path"} and "show_file" in nt.NATIVE_DESCRIPTIONS
    assert [d["name"] for d in nt.declarations_from_menu(["- show_file — args: path"])] == ["show_file"]
    assert set(self_counters.FILE_PANE_KEYS) == {"file_shown", "file_show_refused"} and set(self_counters.FILE_PANE_KEYS) <= set(self_counters.KEYS)
    workflow = (ROOT / "backend" / "services" / "agent_workflow.py").read_text(encoding="utf-8")
    for key in self_counters.FILE_PANE_KEYS:
        assert f'"{key}"' in workflow, f"{key} is never recorded"


def test_the_request_flag_the_state_key_and_the_stream_event_are_wired_to_the_page_and_back():
    from backend.state.graph_state import GraphState

    assert "file_pane" in GraphState.__annotations__
    app_source = (ROOT / "app.py").read_text(encoding="utf-8")
    assert "file_pane: bool = False" in app_source and '"file_pane": bool(request.file_pane)' in app_source
    assert 'event.get("name") == "show_file"' in app_source and "'event': 'show_file'" in app_source
    api_source = (ROOT / "local" / "src" / "api.ts").read_text(encoding="utf-8")
    assert "file_pane: filePane" in api_source
    chat = (ROOT / "local" / "src" / "pages" / "Chat.tsx").read_text(encoding="utf-8")
    assert "payload.event === 'show_file'" in chat and "pagePanel.openFile(payload.path, true)" in chat and "!isEmbedded\n      );" in chat
    kinds = (ROOT / "local" / "src" / "components" / "stepKinds.ts").read_text(encoding="utf-8")
    assert "show_file: 'read'" in kinds


def test_the_helper_logs_nothing_and_the_dispatcher_logs_no_path():
    tree = ast.parse((ROOT / "backend" / "utils" / "file_view.py").read_text(encoding="utf-8"))
    assert not [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") in ("info", "warning", "error", "exception", "debug")]
    source = (ROOT / "backend" / "services" / "agent_workflow.py").read_text(encoding="utf-8")
    body = source[source.index("async def _show_file"):source.index("choice_asks = {")]
    assert "logger." not in body


@run_async
async def test_what_the_page_is_sent_is_the_checked_path_not_what_the_model_wrote(monkeypatch):
    _connect()
    seen = await _drive(monkeypatch, [
        {"tool_action": "show_file", "args": {"path": "readme.md"}},
        {"tool_action": "show_file", "args": {"path": "`./docs/guide.md:3`"}},
    ])
    assert _shown(seen) == [{"path": "README.md"}, {"path": "docs/guide.md"}]
    assert seen["observations"][0].startswith("Opened README.md ") and seen["counts"].count({"file_shown": 1}) == 2


@run_async
async def test_a_signed_in_person_on_the_demo_project_is_not_offered_the_tool(monkeypatch):
    seen = await _drive_demo(monkeypatch)
    assert "show_file" not in seen["tools"] and _shown(seen) == [] and seen["observations"][0].startswith("ERROR: this page cannot show a file")


async def _drive_demo(monkeypatch):
    from backend.tests.test_tool_agent_node import _setup_github_repo, _state

    monkeypatch.setenv("TOOL_AGENT_ENGINE", "native")
    monkeypatch.setattr(aw, "fetch_and_extract_checkout", lambda *a, **k: (_ for _ in ()).throw(rc.RepoCheckoutError("x")))
    _setup_github_repo(monkeypatch)
    emit = AsyncMock()
    monkeypatch.setattr(aw, "safe_emit_event", emit)
    seen = {"observations": [], "emit": emit}

    async def fake_run(**kwargs):
        seen["tools"] = [t["name"] for t in kwargs["tools"]]
        seen["observations"].append(await kwargs["act"]({"tool_action": "show_file", "args": {"path": "README.md"}}))
        return {"final_answer": "done", "attempts": [], "show_work": False}

    monkeypatch.setattr(aw.native_loop, "run", react_style(fake_run))
    await aw.tool_agent_node({**_state("show me the readme", username="jack"), "file_pane": True, "demo_project": True})
    return seen
