"""make_practice_tab (backend/services/practice_tab_service.py), its route gate (backend/utils/practice_tab_questions.py), the placement of the finished tab in the reply (backend/utils/practice_tab_placement.py,
app.py), and how the tool agent offers and runs it. The tab is built by code; the writer only chooses and writes a marker. No model, no database; the real chat turn is run with a stand-in graph and voice."""
import ast
import asyncio
import json
import pathlib
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from backend.services import agent_workflow as aw
from backend.services import practice_tab_service as svc
from backend.services import steering
from backend.tests.import_app import import_app
from backend.tests.test_place_tools_in_the_agent import drive, run, state_for
from backend.utils import llm_turns, self_counters
from backend.utils import practice_tab_placement as placement
from backend.utils import practice_tab_questions as questions
from backend.utils import practice_tabs as pt
from backend.utils.emotion_utils import merge_emotional_state

ROOT = pathlib.Path(__file__).resolve().parents[2]
SWEEP = {"kind": "sweep", "key": "A", "quality": "minor", "tempo": 100}
RIFF = {"kind": "riff", "title": "Chug", "tuning": "drop d", "tempo": 110, "events": ["6:0 e d", "6:0 e d", "6:3 e u", "6:0 e d", "6:5 e u", "6:0 e d", "6:0 e d", "6:3 e u"]}


# ---- the route gate ------------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "can you write me a sweep picking tab to practice?", "make me an A minor pentatonic exercise", "give me a tab for a 5 string arpeggio in drop d", "i want a tab of an e phrygian scale",
    "write a riff in drop c for me", "tab out a legato warm-up", "generate a sweep exercise in F# minor", "give me a tab I can practice, like a 3 string sweep", "create a lick in the style of blues",
])
def test_a_request_for_practice_tab_is_noticed(text):
    assert questions.asks_for_practice_tab(text) is True


@pytest.mark.parametrize("text", [
    "tabs for blackbird", "what is sweep picking?", "give me tips on sweep picking", "how do I read a tab for a scale", "what tuning is eruption in", "explain arpeggios", "tabs for hotel california",
    "the riff in that song is hard", "how do i practice scales", "", None, "hello",
])
def test_songs_questions_and_chat_are_not(text):
    assert questions.asks_for_practice_tab(text) is False


def test_a_short_follow_up_after_a_practice_tab_request_is_one_too_and_after_other_talk_is_not():
    earlier = "write me a sweep picking tab"
    assert questions.asks_for_practice_tab("now in E minor, drop d", earlier) is True
    assert questions.asks_for_practice_tab("make it faster", earlier) is True
    assert questions.asks_for_practice_tab("what's a sweep", earlier) is False
    assert questions.asks_for_practice_tab("hello", earlier) is False
    assert questions.asks_for_practice_tab("why is it faster in drop d", earlier) is False and questions.asks_for_practice_tab("same but in drop d", earlier) is True
    assert questions.asks_for_practice_tab("now in E minor, drop d", "how was your day") is False
    assert questions.asks_for_practice_tab("make it faster " + "x" * 250, earlier) is False


def test_the_off_switch(monkeypatch):
    assert questions.enabled() is True
    for value in ("off", "0", "false", "NO"):
        monkeypatch.setenv("PRACTICE_TABS", value)
        assert questions.enabled() is False
    monkeypatch.setenv("PRACTICE_TABS", "on")
    assert questions.enabled() is True


def test_the_tool_is_for_a_signed_in_person_asking_for_practice_tab_or_following_up(monkeypatch):
    assert aw._practice_tab_wanted(state_for("write me a sweep picking tab to practice")) is True
    assert aw._practice_tab_wanted(state_for("now one in E minor", earlier=["write me a sweep picking tab"])) is True
    assert aw._practice_tab_wanted(state_for("hello", earlier=["write me a sweep picking tab", "thanks"])) is False
    assert aw._practice_tab_wanted(state_for("write me a sweep picking tab", username="guest-recruiter@example.com")) is False
    assert aw._practice_tab_wanted(state_for("find me tabs for blackbird")) is False
    assert aw._practice_tab_wanted({"username": "jack", "messages": []}) is False and aw._practice_tab_wanted({}) is False
    monkeypatch.setenv("PRACTICE_TABS", "off")
    assert aw._practice_tab_wanted(state_for("write me a sweep picking tab to practice")) is False


def test_the_asking_message_goes_to_the_tool_agent_but_not_a_coding_turn_or_chat():
    assert "practice_tab" in llm_turns.ROUTE_REASONS and "route_practice_tab_turns" in llm_turns.FIELDS
    plan = lambda state, flags: aw.build_agent_plan("conversational", {**state, "reasoner_flags": flags})["agents"]
    assert "tool_agent" in plan(state_for("write me a sweep picking tab to practice"), {})
    assert "tool_agent" not in plan(state_for("thanks!", earlier=["write me a sweep picking tab"]), {"needs_conversation": True})
    noted = []
    original = llm_turns.note_route
    llm_turns.note_route = lambda reasons: noted.append(list(reasons))
    try:
        aw.build_agent_plan("conversational", {**state_for("write me a riff for the song picker component"), "reasoner_flags": {"needs_github_search": True}})
        aw.build_agent_plan("conversational", {**state_for("write me a sweep picking tab to practice"), "reasoner_flags": {}})
    finally:
        llm_turns.note_route = original
    assert "practice_tab" not in noted[0] and "practice_tab" in noted[1]


# ---- where the tab goes in the reply -------------------------------------------------------------------------------------------------------------------

BLOCK_A = pt.block(__import__("backend.utils.practice_patterns", fromlist=["make"]).make(SWEEP).tab)
BLOCK_B = pt.block(__import__("backend.utils.practice_patterns", fromlist=["make"]).make(RIFF).tab)


def test_the_tab_replaces_its_marker_inside_a_code_block_and_nothing_else_moves():
    text = "Here is the shape.\n\n[[tab 1]]\n\nSlow it down first."
    body, at_marker, appended, had = placement.place(text, [BLOCK_A])
    assert (at_marker, appended, had) == (1, 0, 0)
    assert body == f"Here is the shape.\n\n```\n{BLOCK_A}\n```\n\nSlow it down first."
    assert placement.marker(1) == "[[tab 1]]"


def test_a_marker_may_be_spelled_loosely_and_a_second_marker_for_the_same_tab_or_a_missing_tab_is_removed():
    body, at_marker, appended, had = placement.place("one [[Tab  1]] two [[tab 1]] three [[tab 7]] four [[ TAB 2 ]]", [BLOCK_A, BLOCK_B])
    assert (at_marker, appended, had) == (2, 0, 0)
    assert body.count(BLOCK_A) == 1 and body.count(BLOCK_B) == 1 and "[[" not in body and body.index(BLOCK_A) < body.index(BLOCK_B)
    assert body.startswith("one \n\n```") or body.startswith("one")


def test_a_tab_the_writer_left_out_is_added_at_the_end_and_one_it_pasted_whole_is_left_alone():
    body, at_marker, appended, had = placement.place("Here you go.", [BLOCK_A])
    assert (at_marker, appended, had) == (0, 1, 0) and body == f"Here you go.\n\n```\n{BLOCK_A}\n```"
    pasted = f"Here you go:\n```\n{BLOCK_A}\n```\nEnjoy."
    body, at_marker, appended, had = placement.place(pasted, [BLOCK_A])
    assert (at_marker, appended, had) == (0, 0, 1) and body == pasted
    changed = pasted.replace("e|-----", "e|------")
    assert placement.place(changed, [BLOCK_A])[2] == 1, "a pasted tab that was altered is not the real one: the real one is added"
    assert placement.place("", [BLOCK_A])[0] == f"```\n{BLOCK_A}\n```"
    assert placement.place("fine", []) == ("fine", 0, 0, 0)


def test_the_text_memory_is_written_from_has_no_marker():
    assert placement.without_markers("Here.\n\n[[tab 1]]\n\nDone.") == "Here.\n\nDone."
    assert placement.without_markers(None) == "" and placement.without_markers("no marker") == "no marker"


# ---- the service ---------------------------------------------------------------------------------------------------------------------------------------------

@pytest.fixture()
def counted(monkeypatch):
    written = []
    monkeypatch.setattr(self_counters, "record_turn_counts", lambda counts, *a, **k: written.append(counts))
    return written


def in_a_turn(coro_fn):
    async def go():
        with llm_turns.begin("conversational", "test") if hasattr(llm_turns, "begin") else _Null():
            return await coro_fn(llm_turns.current())
    return asyncio.run(go())


class _Null:
    def __enter__(self):
        return None

    def __exit__(self, *a):
        return False


def fresh_turn():
    turn = llm_turns.Turn()
    llm_turns._current.set(turn)
    return turn


def test_a_good_call_returns_the_marker_instruction_and_the_facts_and_keeps_the_drawn_tab_on_the_turn(counted):
    async def go():
        turn = fresh_turn()
        return turn, await svc.make_practice_tab(SWEEP)

    turn, text = asyncio.run(go())
    assert turn.practice_tabs == [BLOCK_A]
    assert text.startswith("PRACTICE TAB 1 (built and checked by code") and "[[tab 1]]" in text and "do not retype" in text
    assert "A minor sweep on 5 strings" in text and "strings 5 up to 1, frets 12 14 14 13 12 (A E A C E)" in text
    assert "Tempo ladder to practise up to the target: 60, 70, 80, 90, 100 bpm" in text and "Heads-up" in text and "ONE smooth motion" in text and "find_tabs" in text
    assert "e|" not in text, "the drawing itself is not in what the model reads, so it has nothing to retype"
    assert counted == [{"practice_tab_sweep": 1, "practice_tab_warned": 1}]


def test_each_kind_is_counted_under_its_own_name_and_a_riff_is_checked_and_kept(counted):
    async def go():
        turn = fresh_turn()
        return [await svc.make_practice_tab(a) for a in ({"kind": "scale", "key": "A", "quality": "minor pentatonic"}, {"kind": "arpeggio", "key": "E", "quality": "minor 7"}, RIFF)], turn

    texts, turn = asyncio.run(go())
    assert [t.split("\n")[0][:15] for t in texts] == ["PRACTICE TAB 1 ", "PRACTICE TAB 2 ", "PRACTICE TAB 3 "] and "[[tab 3]]" in texts[2]
    assert counted == [{"practice_tab_scale": 1}, {"practice_tab_arpeggio": 1}, {"practice_tab_riff": 1}]
    assert len(turn.practice_tabs) == 3 and turn.practice_tabs[2] == BLOCK_B
    assert "Chug" in texts[2] and "66, 76, 88, 100, 110 bpm" in texts[2] and "loop the bar" in texts[2]


def test_a_call_that_cannot_be_built_says_what_to_change_makes_nothing_and_is_counted(counted):
    async def go():
        turn = fresh_turn()
        return turn, [await svc.make_practice_tab(a) for a in ({"kind": "sweep", "key": "Q"}, {"kind": "riff", "events": ["1:5 q", "1:99 q"]}, "not a dict", None, {"kind": "sweep", "key": "A", "quality": "wobbly"})]

    turn, texts = asyncio.run(go())
    assert all(t.startswith("ERROR: ") and t.endswith("fix that and call make_practice_tab again.") for t in texts[:2] + texts[4:])
    assert "key: give the root note" in texts[0] and "fret 99" in texts[1] and "not one I can build" in texts[4]
    assert texts[2].startswith("ERROR") and texts[3].startswith("ERROR")
    assert turn.practice_tabs == [] and counted == [{"practice_tab_refused": 1}] * 5


def test_a_bug_in_the_builder_is_an_error_to_the_model_not_a_crash(counted, monkeypatch):
    monkeypatch.setattr(svc.patterns, "make", lambda args: 1 / 0)
    async def go():
        fresh_turn()
        return await svc.make_practice_tab(SWEEP)

    text = asyncio.run(go())
    assert text.startswith("ERROR: the practice tab could not be built") and counted == [{"practice_tab_refused": 1}]


def test_one_reply_holds_at_most_four_tabs(counted):
    async def go():
        turn = fresh_turn()
        return turn, [await svc.make_practice_tab({"kind": "scale", "key": k, "quality": "minor"}) for k in "ABCDE"]

    turn, texts = asyncio.run(go())
    assert len(turn.practice_tabs) == svc.MAX_TABS_PER_TURN == 4 and texts[4].startswith("ERROR: 4 practice tabs are already made")
    assert counted[-1] == {"practice_tab_limit": 1}


def test_without_a_turn_the_tab_is_still_built_and_numbered_from_one(counted):
    llm_turns._current.set(None)
    text = asyncio.run(svc.make_practice_tab(SWEEP))
    assert text.startswith("PRACTICE TAB 1 ")


# ---- saving a tab to the person's own .sonic/tabs folder -----------------------------------------------------------------------------------------------------

@pytest.fixture()
def folder(monkeypatch):
    from backend.tests.fake_runner_db import FakeDB

    db = FakeDB()
    monkeypatch.setattr(svc, "get_db", lambda: db)
    return db


def saved_rows(db, username="jack"):
    return list(db["sonic_folder"].find({"username": username, "kind": "tab"}, {"_id": 0}))


def test_save_true_writes_the_tab_code_drew_to_their_tabs_folder_and_tells_the_model_where(counted, folder):
    async def go():
        fresh_turn()
        return await svc.make_practice_tab({**SWEEP, "save": True}, "jack")

    text = asyncio.run(go())
    rows = saved_rows(folder)
    assert len(rows) == 1 and rows[0]["title"] == "a_minor_sweep_on_5_strings.txt" and rows[0]["text"] == BLOCK_A + "\n", "the file holds exactly the drawing code made"
    assert "SAVED as tabs/a_minor_sweep_on_5_strings.txt" in text and ".sonic/tabs" in text and "Do not write the tab into their project" in text
    assert counted == [{"practice_tab_sweep": 1, "practice_tab_warned": 1}, {"practice_tab_saved": 1}]
    assert "e|" not in text


def test_without_save_nothing_is_written_and_the_model_is_not_told_of_a_file(counted, folder):
    async def go():
        fresh_turn()
        return await svc.make_practice_tab(SWEEP, "jack")

    text = asyncio.run(go())
    assert saved_rows(folder) == [] and "SAVED" not in text and ".sonic/tabs" not in text
    for odd in ("false", False, None, "no", 0):
        asyncio.run(svc.make_practice_tab({**SWEEP, "save": odd}, "jack"))
    assert saved_rows(folder) == []
    asyncio.run(svc.make_practice_tab({**SWEEP, "save": "true"}, "jack"))
    assert len(saved_rows(folder)) == 1, "the model may send the word true"


def test_asking_again_for_the_same_tab_saves_it_once_and_a_different_tab_with_the_same_name_does_not_overwrite(counted, folder):
    async def go():
        fresh_turn()
        first = await svc.make_practice_tab({**SWEEP, "save": True}, "jack")
        fresh_turn()
        again = await svc.make_practice_tab({**SWEEP, "save": True}, "jack")
        fresh_turn()
        other = await svc.make_practice_tab({**SWEEP, "tempo": 80, "save": True}, "jack")
        return first, again, other

    first, again, other = asyncio.run(go())
    assert first.count("SAVED as") == 1 and "ALREADY SAVED" in again and "SAVED as" in other
    names = sorted(r["title"] for r in saved_rows(folder))
    assert names == ["a_minor_sweep_on_5_strings.txt", "a_minor_sweep_on_5_strings_2.txt"]


def test_one_persons_saved_tabs_are_never_anothers(counted, folder):
    asyncio.run(svc.make_practice_tab({**SWEEP, "save": True}, "jack"))
    assert saved_rows(folder, "sam") == [] and len(saved_rows(folder, "jack")) == 1


def test_a_tab_that_could_not_be_saved_says_so_counts_it_and_still_gives_the_tab(counted, folder, monkeypatch):
    async def go(user):
        fresh_turn()
        return await svc.make_practice_tab({**SWEEP, "save": True}, user)

    nobody = asyncio.run(go(""))
    assert nobody.startswith("PRACTICE TAB 1") and "NOT SAVED" in nobody and saved_rows(folder, "") == []
    monkeypatch.setattr(svc, "get_db", lambda: None)
    no_db = asyncio.run(go("jack"))
    assert "NOT SAVED" in no_db and "not available" in no_db
    monkeypatch.setattr(svc, "get_db", lambda: (_ for _ in ()).throw(RuntimeError("db down")))
    broken = asyncio.run(go("jack"))
    assert "NOT SAVED" in broken and "db down" not in broken and "tab is still in the answer" in broken
    assert [c for c in counted if "practice_tab_save_failed" in c] == [{"practice_tab_save_failed": 1}] * 3 and not [c for c in counted if "practice_tab_saved" in c]


def test_a_full_tabs_folder_refuses_the_save_in_words_and_changes_nothing(counted, folder, monkeypatch):
    from backend.utils import sonic_folder

    monkeypatch.setattr(sonic_folder, "MAX_TABS", 1)
    asyncio.run(svc.make_practice_tab({**SWEEP, "save": True}, "jack"))
    text = asyncio.run(svc.make_practice_tab({**SWEEP, "key": "E", "save": True}, "jack"))
    assert "NOT SAVED" in text and "delete some" in text and len(saved_rows(folder)) == 1


def test_a_follow_up_to_save_a_tab_goes_to_the_tool_agent_but_not_after_other_talk_or_as_a_question():
    earlier = "write me a sweep picking tab"
    for text in ("save it to a file", "can you save that tab for me", "keep that one in my folder", "store it"):
        assert questions.asks_for_practice_tab(text, earlier) is True, text
    assert questions.asks_for_practice_tab("save it to a file", "how was your day") is False
    assert questions.asks_for_practice_tab("save it to a file") is False
    assert questions.asks_for_practice_tab("what is a file", earlier) is False


def test_the_same_tab_asked_for_twice_in_one_answer_is_kept_once_but_a_save_is_still_done(counted, folder):
    async def go():
        turn = fresh_turn()
        first = await svc.make_practice_tab(SWEEP, "jack")
        again = await svc.make_practice_tab({**SWEEP, "save": True}, "jack")
        other = await svc.make_practice_tab({**SWEEP, "key": "E"}, "jack")
        return turn, first, again, other

    turn, first, again, other = asyncio.run(go())
    assert len(turn.practice_tabs) == 2 and turn.practice_tabs[0] == BLOCK_A, "no second copy of the same drawing"
    assert first.startswith("PRACTICE TAB 1 (built") and again.startswith("PRACTICE TAB 1 again: this exact tab is already in your answer") and "SAVED as" in again
    assert other.startswith("PRACTICE TAB 2 (built") and len(saved_rows(folder)) == 1


def test_a_short_follow_up_may_refer_back_past_messages_that_were_not_requests_and_a_message_naming_the_tabs_folder_is_about_a_tab():
    recent = ["please save both, thank you", "omg thank you so much", "write me a sweep picking tab in drop a"]          # newest first, as the agent passes them
    assert questions.asks_for_practice_tab("can you add one more for me ? a scale in drop a?", recent) is True
    assert questions.asks_for_practice_tab("can you add one more for me ? a scale in drop a?", ["please save both, thank you", "how was your day"]) is False
    assert questions.asks_for_practice_tab("can you add one more for me ? a scale in drop a?", []) is False
    assert questions.asks_for_practice_tab("one more please", ["what is a sweep tab", "write something for me"]) is False, "each earlier message is judged on its own, never run together"
    assert questions.asks_for_practice_tab("hello", recent) is False
    assert questions.asks_for_practice_tab("could you append /.sonic/tabs/scale_a_minor_pentatonic_drop_a.txt to use all 6 strings?") is True
    assert questions.asks_for_practice_tab("what is the .sonic/tabs folder?") is False


def test_the_agent_hands_the_gate_the_last_few_human_messages_newest_first():
    from langchain_core.messages import AIMessage, HumanMessage

    from backend.utils.agent_utils import recent_human_texts

    messages = [HumanMessage(content=f"h{i}") if i % 2 == 0 else AIMessage(content=f"a{i}") for i in range(14)] + [HumanMessage(content="latest")]
    assert recent_human_texts(messages) == ["h12", "h10", "h8", "h6", "h4"] and recent_human_texts(messages, 2) == ["h12", "h10"] and recent_human_texts([HumanMessage(content="only")]) == []
    state = {"messages": [HumanMessage(content="write me a sweep picking tab"), AIMessage(content="here"), HumanMessage(content="please save both"), AIMessage(content="saved"),
                          HumanMessage(content="can you add one more for me ? a scale in drop a?")], "username": "jack@example.com"}
    assert aw._practice_tab_wanted(state) is True
    state["messages"][0] = HumanMessage(content="how was your day")
    assert aw._practice_tab_wanted(state) is False


def test_the_counters_exist_and_the_service_logs_nothing_but_the_one_save_failure_line():
    assert set(self_counters.PRACTICE_TAB_KEYS) <= self_counters.KEYS and len(self_counters.PRACTICE_TAB_KEYS) == 12
    for name in ("backend/utils/practice_tab_placement.py", "backend/utils/practice_tab_questions.py"):
        tree = ast.parse((ROOT / name).read_text(encoding="utf-8"))
        assert not [n for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id in ("logger", "logging", "print")], name
    tree = ast.parse((ROOT / "backend/services/practice_tab_service.py").read_text(encoding="utf-8"))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and n.func.value.id == "logger"]
    assert len(calls) == 1 and len(calls[0].args) == 1 and isinstance(calls[0].args[0], ast.Constant), "the one log line is a fixed sentence: no title, key, tab or error text"
    assert not [n for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == "print"]


# ---- through the tool agent ---------------------------------------------------------------------------------------------------------------------------

def test_the_model_gets_the_tool_only_on_a_request_for_practice_tab_and_its_call_reaches_the_service(monkeypatch, counted):
    calls = []

    async def fake(args, username=""):
        calls.append((args, username))
        return "PRACTICE TAB 1: fake"

    monkeypatch.setattr(svc, "make_practice_tab", fake)
    seen = run(drive(monkeypatch, "write me a sweep picking tab to practice", [{"tool_action": "make_practice_tab", "args": {"kind": "sweep", "key": "A", "quality": "minor"}}]))
    declared = seen["tools"]["make_practice_tab"]["parameters"]
    assert declared["required"] == ["kind"] and declared["properties"]["events"] == {"type": "array", "items": {"type": "string"}, "description": declared["properties"]["events"]["description"]}
    assert declared["properties"]["strings"]["type"] == "integer" and declared["properties"]["flourish"]["type"] == "boolean"
    assert calls == [({"kind": "sweep", "key": "A", "quality": "minor"}, calls[0][1])] and calls[0][1], "the person's name goes to the tool, which saves a tab to their own folder"
    assert declared["properties"]["save"]["type"] == "boolean" and "save" in seen["prompt"] and ".sonic/tabs" in seen["prompt"] and seen["observations"] == ["PRACTICE TAB 1: fake"]
    assert "never draw a tab by hand" in seen["prompt"] and "[[tab 1]]" in seen["prompt"]
    other = run(drive(monkeypatch, "where is the login flow implemented?", [{"tool_action": "make_practice_tab", "args": SWEEP}]))
    assert "make_practice_tab" not in other["tools"] and other["observations"][0].startswith("ERROR: that tool is not available") and len(calls) == 1
    guest = run(drive(monkeypatch, "write me a sweep picking tab to practice", [{"tool_action": "make_practice_tab", "args": SWEEP}], username="guest-recruiter@example.com"))
    assert "make_practice_tab" not in guest["tools"] and guest["observations"][0].startswith("ERROR: that tool is not available") and len(calls) == 1


def test_a_plan_turn_is_refused_the_tool_even_when_it_is_offered(monkeypatch, counted):
    """A plan turn (a connected folder, a change request, plan mode asking for a plan) is read-only: the tool is not run, whatever the model asks."""
    from unittest.mock import AsyncMock

    from langchain_core.messages import HumanMessage

    from backend.services import repo_checkout as rc
    from backend.tests.test_local_edits import _connect_folder
    from backend.tests.test_tool_agent_node import _setup_github_repo
    from backend.utils import code_plan

    async def fake(args, username=""):
        raise AssertionError("must not run in the plan phase")

    async def go():
        _connect_folder()
        monkeypatch.setenv("TOOL_AGENT_ENGINE", "native")
        monkeypatch.setattr(aw, "fetch_and_extract_checkout", lambda *a, **k: (_ for _ in ()).throw(rc.RepoCheckoutError("x")))
        _setup_github_repo(monkeypatch)
        monkeypatch.setattr(aw, "get_db", lambda: None)
        monkeypatch.setattr(aw, "safe_emit_event", AsyncMock())
        monkeypatch.setattr(svc, "make_practice_tab", fake)
        seen = {}

        async def fake_loop(**kwargs):
            seen["offered"] = [t["name"] for t in (kwargs.get("tools") or [])]
            seen["result"] = await kwargs["act"]({"tool_action": "make_practice_tab", "args": SWEEP})
            return {"final_answer": "done", "attempts": [], "show_work": False}

        monkeypatch.setattr(aw.native_loop, "run", fake_loop)
        text = "make a plan to add a sweep picking tab exercise to the practice page in Chat.tsx, write me a sweep picking tab to practice"
        await aw.tool_agent_node({"username": "jack", "messages": [HumanMessage(content=text)], "documents": [], "code_plan_phase": code_plan.PLAN_PHASE})
        return seen

    seen = asyncio.run(go())
    assert "submit_plan" in seen["offered"], "this really was a plan turn"
    assert seen["result"].startswith("ERROR: that tool is not available")


def test_the_real_service_runs_inside_the_agent_and_its_tab_lands_on_the_turn(monkeypatch, counted):
    seen = run(drive(monkeypatch, "write me a sweep picking tab to practice", [{"tool_action": "make_practice_tab", "args": SWEEP}]))
    assert seen["observations"][0].startswith("PRACTICE TAB 1 (built and checked by code")


def test_the_trace_names_the_tool():
    kinds = (ROOT / "local/src/components/stepKinds.ts").read_text(encoding="utf-8")
    facts = (ROOT / "local/src/components/traceFacts.ts").read_text(encoding="utf-8")
    assert "make_practice_tab: 'add'" in kinds and "make_practice_tab: 'Built a practice tab'" in facts


# ---- a real chat turn ----------------------------------------------------------------------------------------------------------------------------------------

app_module = import_app()
USER = "practice-tab-test@example.com"
KEY = f"{USER}::s9"


class Voice:
    def __init__(self, reply):
        self.reply, self.prompts = reply, []

    async def astream(self, prompt):
        self.prompts.append(str(prompt))
        yield SimpleNamespace(content=self.reply, response_metadata={})


class Graph:
    """Stands in for the whole graph: the tool agent made a tab, as it would through the loop (the real tool, on this turn), and then the voice writes the reply."""

    def __init__(self, calls):
        self.calls = calls

    async def astream_events(self, state, version, config):
        for args in self.calls:
            await svc.make_practice_tab(args)
        output = {**state, "relevance_grade": "conversational", "voice_payload": {"source_type": "conversational", "data": ""}, "emotional_state": merge_emotional_state(None, None, datetime.now(timezone.utc)),
                  "safety_state": None, "documents": []}
        yield {"event": "on_chain_end", "data": {"output": output}}


def a_turn(monkeypatch, reply, calls):
    saved, counts, remembered = [], {}, []

    def spawn(coro):
        coro.close()
        done = asyncio.get_running_loop().create_future()
        done.set_result({})
        return done

    def count(turn_counts):
        for key, value in turn_counts.items():
            counts[key] = counts.get(key, 0) + value

    def index(store, username, question, text, session_id, previous):
        remembered.append(text)
        return asyncio.sleep(0)

    voice = Voice(reply)
    monkeypatch.setattr(app_module, "index_conversation_turn", index)
    monkeypatch.setenv("USE_DB", "false")
    monkeypatch.setattr(app_module, "load_directory", lambda: {USER: {}})
    monkeypatch.setattr(app_module, "get_accessible_affiliates", lambda username, directory: {"accessible_affiliates": ["HQ"]})
    monkeypatch.setattr(app_module, "get_user_settings_bundle", lambda username: {"rag_mode": "open", "deep_thinking": False, "target_repo": None, "profile": {}})
    monkeypatch.setattr(app_module, "get_stream_llm", lambda *a, **k: voice)
    monkeypatch.setattr(app_module.budget_guard, "current_state", lambda *a, **k: {"level": "ok"})
    monkeypatch.setattr(app_module.budget_guard, "allows", lambda feature, state: feature in ("memory_summaries", "open_loops"))
    monkeypatch.setattr(app_module, "load_session_messages", lambda username, session_id: [])
    monkeypatch.setattr(app_module, "sync_session_messages", lambda *a, **k: None)
    monkeypatch.setattr(app_module, "save_conversation_turn", lambda username, session_id, messages: saved.append([(m.type, m.content) for m in messages]))
    monkeypatch.setattr(app_module, "embed_text", lambda text: None)
    monkeypatch.setattr(app_module, "load_user_facts", lambda username: [])
    monkeypatch.setattr(app_module, "record_turn_counts", count)
    monkeypatch.setattr(self_counters, "record_turn_counts", lambda counts_, *a, **k: count(counts_))
    monkeypatch.setattr(app_module, "spawn_background_task", spawn)
    monkeypatch.setattr(app_module.user_activity, "touch_safely", lambda username: None)
    monkeypatch.setattr(app_module.llm_usage, "flush", lambda: None)
    monkeypatch.setitem(app_module.services, "compiled_workflow", Graph(calls))
    app_module.chat_sessions.pop(KEY, None)

    async def go():
        body = app_module.ChatRequest(question="write me a sweep picking tab to practice", affiliate="HQ", session_id="s9")
        response = await app_module.secure_chat(body, SimpleNamespace(headers={}, client=None), {"sub": USER})
        events = []
        async for chunk in response.body_iterator:
            for line in str(chunk).splitlines():
                if line.startswith("data: "):
                    events.append(json.loads(line[6:]))
        for _ in range(200):
            if not steering.is_running(KEY):
                break
            await asyncio.sleep(0.02)
        return events

    try:
        events = asyncio.run(asyncio.wait_for(go(), 30))
    finally:
        app_module.chat_sessions.pop(KEY, None)
    assert not [e for e in events if e.get("title") == "Execution error" or e.get("event") == "error"], events
    final = [e for e in events if e.get("event") == "final_generation"][-1]["text"]
    return SimpleNamespace(final=final, saved=saved, counts=counts, remembered=remembered, voice=voice)


def test_the_finished_reply_has_the_exact_tab_where_the_marker_was_and_memory_never_gets_the_marker_or_the_drawing(monkeypatch):
    done = a_turn(monkeypatch, "Here is your sweep. Take it slow.\n\n[[tab 1]]\n\nStart at 60 and climb.", [SWEEP])
    assert done.final == f"Here is your sweep. Take it slow.\n\n```\n{BLOCK_A}\n```\n\nStart at 60 and climb."
    assert [m for m in done.saved[-1] if m[0] == "ai"][-1][1] == done.final
    assert done.remembered == ["Here is your sweep. Take it slow.\n\nStart at 60 and climb."], "what memory is written from has no marker and no drawing"
    assert done.counts["practice_tab_at_marker"] == 1 and done.counts["practice_tab_sweep"] == 1 and "practice_tab_appended" not in done.counts


def test_a_tab_the_voice_dropped_is_added_by_code_and_a_tab_it_garbled_is_replaced_by_the_real_one(monkeypatch):
    done = a_turn(monkeypatch, "Here is your sweep. Take it slow, and climb.", [SWEEP])
    assert done.final == f"Here is your sweep. Take it slow, and climb.\n\n```\n{BLOCK_A}\n```" and done.counts["practice_tab_appended"] == 1
    garbled = BLOCK_A.replace("e|-----", "e|---")
    done = a_turn(monkeypatch, f"Here:\n```\n{garbled}\n```", [SWEEP])
    assert done.final.count(BLOCK_A) == 1 and done.counts["practice_tab_appended"] == 1


def test_a_turn_with_no_tab_is_left_exactly_as_written(monkeypatch):
    done = a_turn(monkeypatch, "Just words. [[tab 1]] stays as the writer wrote it.", [])
    assert done.final == "Just words. [[tab 1]] stays as the writer wrote it." and not any(k.startswith("practice_tab") for k in done.counts)
