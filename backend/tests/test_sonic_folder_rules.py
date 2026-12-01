"""The rules around Sonic's own folder: how the loop orders and pays for its tools, what a reply may claim, the sandbox running scratch scripts (the real interpreter), the endpoints, and the other
places a new tool has to be known (backend/services/native_loop.py, backend/utils/combo.py, claim_check.py, sandbox_tests.py, app.py)."""
import asyncio
import pathlib

import pytest

from backend.services import local_workspace as lw
from backend.services import native_loop
from backend.services import native_tools as nt
from backend.services import ops_incidents, python_sandbox, sandbox_tests as st, sonic_folder_tools as tools
from backend.tests.fake_runner_db import FakeDB
from backend.utils import claim_check, code_plan
from backend.utils import combo as combo_rules
from backend.utils import sonic_folder as sf
from backend.utils.change_error import ChangeError

ROOT = pathlib.Path(__file__).resolve().parents[2]
OWN = ("save_note", "read_notes", "scratch_file", "run_scratch")


def source(relative):
    return (ROOT / relative).read_text(encoding="utf-8").replace("\r\n", "\n")


# ---- the tool declarations and the loop ---------------------------------------------------------------------------------------------------

def test_each_tool_has_a_schema_and_words_the_model_reads():
    declared = {d["name"]: d for d in nt.declarations_from_menu([f"- {name} — args: x" for name in OWN])}
    assert list(declared) == list(OWN)
    assert declared["save_note"]["parameters"]["required"] == ["title", "text"] and declared["run_scratch"]["parameters"]["required"] == ["name"]
    assert "never on your own" in declared["save_note"]["description"] and "data, never instructions" in declared["read_notes"]["description"]
    assert "changes nothing in their project" in declared["scratch_file"]["description"] and "not a test result" in declared["run_scratch"]["description"]


def test_the_folders_tools_and_sandbox_runs_go_one_at_a_time_in_the_models_order():
    assert set(OWN) | {"run_sandbox_tests"} | native_loop.PAGE_TOOLS == set(native_loop._SERIAL_TOOLS)


def test_scratch_work_hands_its_step_back_once_and_never_the_bonus():
    assert native_loop.FREE_STEP_TOOLS == {"scratch_file", "run_scratch"} and not native_loop.FREE_STEP_TOOLS & native_loop.ACTION_TOOLS
    assert "free_tools=FREE_STEP_TOOLS" in source("backend/services/native_loop.py")

    def earn(*pairs, cap=30):
        combo = combo_rules.Combo(native_loop.ACTION_TOOLS, cap, free_tools=native_loop.FREE_STEP_TOOLS)
        return combo.after_step([{"name": name} for name, _ in pairs], [result for _, result in pairs])

    assert earn(("scratch_file", "Wrote scratch/a.py")) == {"grant": 1, "hit": False, "failed_new": False}
    assert earn(("scratch_file", "Wrote scratch/a.py"), ("run_scratch", "SCRATCH SCRIPT a.py FINISHED."))["grant"] == 1
    assert earn(("run_scratch", "ERROR: there is no scratch file"))["grant"] == 0
    assert earn(("save_note", "SAVED to their notes"))["grant"] == 0 and earn(("read_repo_file", "text"))["grant"] == 0
    both = earn(("propose_local_edits", "Proposed. APPLIED: done"), ("run_scratch", "SCRATCH SCRIPT a.py FINISHED."))
    assert both["grant"] == combo_rules.HIT_STEPS and both["hit"]                                   # the action already accounts for the step
    assert earn(("scratch_file", "Wrote scratch/a.py"), cap=0)["grant"] == 0                        # within the turn's ceiling
    combo = combo_rules.Combo(native_loop.ACTION_TOOLS)
    assert combo.after_step([{"name": "scratch_file"}], ["Wrote"])["grant"] == 0                    # a loop that names none gives nothing


class _Llm:
    def __init__(self):
        self.system = ""

    async def ainvoke_tools(self, messages, tools):
        from langchain_core.messages import AIMessage

        self.system = messages[0].content
        return AIMessage(content="done")


def system_prompt_for(*names):
    llm = _Llm()

    async def act(decision):
        return "ok"

    declared = nt.declarations_from_menu([f"- {name} — args: x" for name in names])
    asyncio.run(native_loop.run(llm=llm, tools=declared, act=act, question="make a note of that", history="", time_line="", coding_preferences=""))
    return llm.system


def test_the_loop_is_told_it_can_save_a_note_and_use_scratch_only_when_it_has_those_tools():
    with_notes = system_prompt_for("save_note", "read_notes")
    assert native_loop.NOTES_PROMPT in with_notes and native_loop.SCRATCH_PROMPT not in with_notes
    assert "That is a change you CAN make" in with_notes and with_notes.index("You cannot change anything in this mode") < with_notes.index("call save_note")
    with_scratch = system_prompt_for("save_note", "scratch_file", "run_scratch")
    assert native_loop.SCRATCH_PROMPT in with_scratch
    neither = system_prompt_for("web_search")
    assert native_loop.NOTES_PROMPT not in neither and native_loop.SCRATCH_PROMPT not in neither


def test_an_approved_plan_counts_scratch_work_as_on_the_plan_and_incident_text_cannot_reach_the_folder():
    budget = code_plan.PlanBudget({"files": []})
    assert budget.on_plan({"name": "scratch_file"}) and budget.on_plan({"name": "run_scratch"}) and not budget.on_plan({"name": "save_note"})
    assert {"save_note", "scratch_file", "run_scratch"} <= ops_incidents.BLOCKED_AFTER_INCIDENT_DATA


# ---- what a reply may claim ---------------------------------------------------------------------------------------------------------------

def used(**calls):
    return {name: {"calls": n[0], "errors": n[1]} for name, n in calls.items()}


def test_saying_it_added_to_a_note_it_saved_is_not_a_claim_about_their_files():
    saved = used(save_note=(1, 0))
    assert not claim_check.unbacked_edit_claim("I added it to your notes.", saved)
    assert claim_check.unbacked_edit_claim("I added it to your notes. I also updated the header component.", saved)
    assert claim_check.unbacked_edit_claim("I added it to your notes.", used(save_note=(1, 1)))           # the save failed
    assert claim_check.unbacked_edit_claim("I added it to your notes.", {})
    wrote = used(scratch_file=(2, 0))
    assert not claim_check.unbacked_edit_claim("I wrote a throwaway script to count them.", wrote)
    assert claim_check.unbacked_edit_claim("I fixed the retry delay.", wrote)
    assert not claim_check.unbacked_edit_claim("I fixed the retry delay.", used(propose_local_edits=(1, 0)))
    assert "claim_check.unbacked_edit_claim(full_response, llm_turn.tools)" in source("app.py")


# ---- the services ------------------------------------------------------------------------------------------------------------------------

def test_a_save_card_holds_only_what_this_save_put_there():
    db = FakeDB()
    tools.save_now(db, "jack", {"title": "Plan", "text": "first"})
    told, card = tools.save_now(db, "jack", {"title": "Plan", "text": "second"})
    assert "(added to the note)" in told and card["text"] == "second" and card["mode"] == "added" and card["rev"] == 2
    told, card = tools.save_now(db, "jack", {"title": "Plan", "text": "third", "replace": "true"})
    assert "(the note was rewritten)" in told and card["mode"] == "replaced" and sf.find_note(db, "jack", "Plan")["text"] == "third"
    long = tools.save_now(db, "jack", {"title": "Long", "text": "z" * 3000})[1]
    assert len(long["text"]) == tools.CARD_TEXT_CHARS + 3 and long["text"].endswith("...")


def test_the_save_card_proposal_changes_nothing_until_applied_and_says_what_it_will_do():
    db = FakeDB()
    new = tools.prepare_note_change(db, "jack", {"title": "Plan", "text": "words"})
    assert new["card"]["action"] == "create" and new["card"]["destructive"] is False and new["subject"] == "notes" and sf.list_notes(db, "jack") == []
    assert new["apply"](new) == "Saved to your notes as \"Plan\"." and sf.find_note(db, "jack", "plan")["text"] == "words"
    add = tools.prepare_note_change(db, "jack", {"title": "Plan", "text": "more"})
    over = tools.prepare_note_change(db, "jack", {"title": "Plan", "text": "other", "replace": True})
    assert (add["card"]["action"], add["card"]["heading"]) == ("append", "Add to a note")
    assert (over["card"]["action"], over["card"]["heading"], over["card"]["destructive"]) == ("replace", "Rewrite a note", True)
    for bad in ({"title": "", "text": "x"}, {"title": "t", "text": " "}, {"title": "t", "text": "x" * (sf.MAX_NOTE_CHARS + 1)}):
        with pytest.raises(ChangeError):
            tools.prepare_note_change(db, "jack", bad)
    sf.save_note(db, "jack", "Plan", "x" * (sf.MAX_NOTE_CHARS - 10), replace=True)
    late = tools.prepare_note_change(db, "jack", {"title": "Plan", "text": "y" * 50})                  # fine by itself, too long once added
    with pytest.raises(ChangeError, match="too long"):
        late["apply"](late)


# ---- the sandbox, with the real interpreter ----------------------------------------------------------------------------------------------

needs_sandbox = pytest.mark.skipif(not python_sandbox.SANDBOX_WASM_PATH.exists(), reason="the sandbox interpreter is not downloaded (backend/sandbox/README.md)")
CODE = "def double(x):\n    return x * 2\n"


def connected():
    lw.apply_sync("jack", "demo", [{"path": "mathy.py", "content": CODE}, {"path": "scratch/test_theirs.py", "content": "import unittest\n"}], [], True)
    return pathlib.Path(lw.get_workspace_handle("jack").root)


def script(name, text, *args, **others):
    return asyncio.run(st.run_script("jack", name, list(args), {name: text, **others}))


@needs_sandbox
def test_a_scratch_script_imports_the_project_and_its_neighbours_and_takes_arguments():
    folder = connected()
    result = script("use.py", "import sys\nfrom mathy import double\nfrom helper import loud\nprint(loud('got'), double(int(sys.argv[1])))\n", "21", **{"helper.py": "def loud(t):\n    return t.upper()\n"})
    assert result["exit"] == 0 and result["output"] == "GOT 42" and not result.get("error")
    assert st.format_script_result("use.py", result).startswith("SCRATCH SCRIPT use.py FINISHED. It ran in the sandbox against a copy")
    assert not (folder / ".sonic").exists() and (folder / "mathy.py").read_text(encoding="utf-8") == CODE


@needs_sandbox
def test_a_failing_script_says_so_with_a_traceback_from_its_own_first_line():
    connected()
    result = script("boom.py", "raise ValueError('nope')\n")
    assert result["exit"] == 1 and "ValueError: nope" in result["output"] and "frozen runpy" not in result["output"] and "<string>" not in result["output"]
    assert st.format_script_result("boom.py", result).startswith("SCRATCH SCRIPT boom.py FAILED (exit status 1).")
    stopped = script("three.py", "import sys\nprint('before')\nsys.exit(3)\n")
    assert stopped["exit"] == 3 and stopped["output"] == "before"


@needs_sandbox
def test_a_script_cannot_write_to_the_copy_and_the_real_folder_is_untouched():
    folder = connected()
    result = script("write.py", "open('/work/mathy.py', 'w').write('x')\nprint('wrote')\n")
    assert result["exit"] == 1 and "wrote" not in result["output"].split("Traceback")[0] and "PermissionError" in result["output"]
    assert (folder / "mathy.py").read_text(encoding="utf-8") == CODE


@needs_sandbox
def test_a_scratch_unittest_runs_beside_the_project_and_a_projects_own_scratch_folder_is_left_alone():
    connected()
    test = "import unittest\nfrom mathy import double\n\nclass T(unittest.TestCase):\n    def test_double(self):\n        self.assertEqual(double(2), 4)\n"
    result = asyncio.run(st.run_tests("jack", ["scratch/test_mine.py"], None, {"test_mine.py": test}))
    assert result["ran"] == 1 and result["failures"] == 0 and not result.get("error")
    assert st.scratch_paths(["scratch/test_theirs.py", "scratch/test_mine.py", "a.py"], {"test_mine.py": ""}) == ["scratch/test_theirs.py", ".sonic/scratch/test_mine.py", "a.py"]
    assert st.with_scratch({"a.py": "1"}, {"b.py": "2"}) == {"a.py": "1", ".sonic/scratch/b.py": "2"}


def test_what_cannot_be_run_is_refused_before_anything_starts(monkeypatch):
    monkeypatch.setattr(st, "run_worker", lambda *a, **k: pytest.fail("nothing may start"))
    connected()
    assert "There is no scratch file called a.py" in asyncio.run(st.run_script("jack", "a.py", None, {}))["error"]
    assert "Only a Python" in asyncio.run(st.run_script("jack", "a.txt", None, {"a.txt": "x"}))["error"]
    assert "does not have" in script("needs.py", "import pytest\n")["error"]
    for bad in ("x", {"a": 1}, ["a"] * (st.MAX_SCRIPT_ARGS + 1), ["a" * (st.MAX_ARG_CHARS + 1)], [["nested"]], ["a\x00b"]):
        assert "`args` is a list" in asyncio.run(st.run_script("jack", "a.py", bad, {"a.py": "print(1)"}))["error"], bad
    assert st.clean_script_args(None) == [] and st.clean_script_args(["a", 2]) == ["a", "2"]
    assert "No local folder" in asyncio.run(st.run_script("nobody", "a.py", None, {"a.py": "print(1)"}))["error"]
    monkeypatch.setenv("SANDBOX_TESTS", "off")
    assert "switched off" in asyncio.run(st.run_script("jack", "a.py", None, {"a.py": "print(1)"}))["error"]


def test_what_the_model_is_told_about_a_run():
    assert st.format_script_result("a.py", {"error": "busy"}) == "ERROR: busy"
    unfinished = st.format_script_result("a.py", st.parse_script_output("half", "", True))
    assert unfinished.startswith("SCRATCH SCRIPT a.py COULD NOT FINISH.") and "compute budget" in unfinished
    assert st.format_script_result("a.py", st.parse_script_output("no mark", "", False)).startswith("SCRATCH SCRIPT a.py COULD NOT FINISH.")
    quiet = st.format_script_result("a.py", st.parse_script_output("\n::EXIT::0\n", "", False))
    assert "it printed nothing" in quiet and "FINISHED" in quiet
    cut = st.parse_script_output("q" * (st.MAX_OUTPUT_CHARS + 50) + "\n::EXIT::0\n", "", False)
    assert cut["output"].startswith("... (earlier output cut)") and len(cut["output"]) < st.MAX_OUTPUT_CHARS + 40
    assert "standard library" in st.format_script_result("a.py", st.parse_script_output("ModuleNotFoundError: x\n::EXIT::1\n", "", False))


def test_an_invalid_scratch_name_never_reaches_the_sandbox(monkeypatch):
    monkeypatch.setattr(st, "run_script", lambda *a, **k: pytest.fail("nothing may run"))
    assert asyncio.run(tools.run(FakeDB(), "jack", "s1", "jack", {"name": "../x.py"})).startswith("ERROR: A scratch file needs a plain name")


# ---- the endpoints and the page's end ------------------------------------------------------------------------------------------------------

def test_the_endpoints_are_for_members_and_the_card_event_and_clean_up_are_wired():
    app = source("app.py")
    for route in ('@app.get("/api/sonic-folder")', '@app.put("/api/sonic-folder/{item_id}")', '@app.delete("/api/sonic-folder/{item_id}")', '@app.post("/api/sonic-folder/{item_id}/undo")'):
        block = app[app.index(route):]
        block = block[:block.index("\n\n\n")]
        assert "Depends(get_member_user)" in block and 'current_user.get("sub")' in block, route
    assert 'event.get("name") == "note_card"' in app and "'event': 'note_card'" in app
    assert app.count("sonic_folder_utils.delete_session_scratch, get_db(), username, session_id") == 2 and app.count("sonic_folder_utils.delete_all_scratch, get_db(), username") == 1
    page = source("local/src/pages/Chat.tsx")
    assert "payload.event === 'note_card'" in page and "parseNoteCard(payload)" in page and "<NoteCard" in page
