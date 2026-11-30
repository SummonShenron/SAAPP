"""The computer a person picks for checks (Connection panel, "Runner for checks"): it travels from the chat request through the graph to the tool agent, checks go to that computer only, and when it
can take nothing Sonic is told why. Fake database; no model, no network."""
import pytest
from langgraph.graph import END, START, StateGraph

from backend.state.graph_state import GraphState
from backend.tests.fake_runner_db import FakeDB
from backend.tests.test_run_local_check_tool import CHECKS, call, drive, run
from backend.tests.test_support_card_turn import Graph, app_module, turn, world  # noqa: F401  (world is a fixture)
from backend.utils import runner_jobs as rj

USER = "jack"


def computer(db, name, root="demo", username=USER):
    """A paired computer of this person. With a `root` it has said hello with that project; without one it has never connected."""
    code = rj.create_pairing(db, username, name)["code"]
    made = rj.exchange_pairing(db, code)
    record = rj.authenticate(db, made["key"])
    if root:
        rj.hello(db, record, {"version": "0.1.0", "root_name": root, "checks": CHECKS})
    return record["_id"]


# ---- the choice reaches the tool agent ----------------------------------------------------------------------------------------------------------

def test_the_graph_keeps_the_choice_for_its_nodes():
    """LangGraph silently drops an input key the state does not declare, which is how a choice sent by the page could vanish before any node saw it."""
    seen = {}

    def node(state):
        seen["runner_id"] = state.get("runner_id")
        return {}

    graph = StateGraph(GraphState)
    graph.add_node("look", node)
    graph.add_edge(START, "look")
    graph.add_edge("look", END)
    graph.compile().invoke({"messages": [], "username": USER, "runner_id": "r2"})
    assert seen == {"runner_id": "r2"}


@pytest.mark.parametrize("sent, expected", [({"runner_id": "r2"}, "r2"), ({}, None), ({"runner_id": "   "}, None)])
def test_the_chat_request_puts_the_choice_in_the_turns_state_every_time(world, monkeypatch, sent, expected):  # noqa: F811
    states = []

    class Keeping(Graph):
        async def astream_events(self, state, version, config):
            states.append(dict(state))
            async for event in super().astream_events(state, version, config):
                yield event

    monkeypatch.setitem(app_module.services, "compiled_workflow", Keeping())
    monkeypatch.setattr(app_module.support_choice_utils, "should_offer", lambda *a, **k: False)
    run(turn("run the tests", **sent))
    assert "runner_id" in states[0] and states[0]["runner_id"] == expected          # present even when empty, so an old choice cannot linger in the conversation's saved state


# ---- checks go to that computer only ------------------------------------------------------------------------------------------------------------

def test_with_two_computers_in_the_folder_the_chosen_one_gets_the_check(monkeypatch):
    db = FakeDB()
    computer(db, "laptop")
    desktop = computer(db, "desktop")
    monkeypatch.setattr(rj, "WAIT_SECONDS", 0.3)
    seen = run(drive(monkeypatch, [call("tests")], db=db, state_extra={"runner_id": desktop}))
    assert [job["runner_id"] for job in db[rj.JOBS].find({})] == [desktop]
    assert "THEIR RUNNER" not in seen["question"]


def test_with_two_computers_and_no_choice_no_check_is_offered_and_nothing_is_said(monkeypatch):
    db = FakeDB()
    computer(db, "laptop")
    computer(db, "desktop")
    seen = run(drive(monkeypatch, [], db=db))
    assert "run_local_check" not in seen["tools"] and "THEIR RUNNER" not in seen["question"]


def test_a_chosen_computer_that_is_off_is_not_replaced_and_sonic_is_told(monkeypatch):
    db = FakeDB()
    computer(db, "laptop")                                   # connected, and would be used with no choice
    tablet = computer(db, "tablet", root=None)               # paired, never connected
    seen = run(drive(monkeypatch, [call("tests")], db=db, state_extra={"runner_id": tablet}))
    assert "run_local_check" not in seen["tools"] and not db[rj.JOBS].find({})
    assert 'THEIR RUNNER: The computer they picked for checks, "tablet", is not connected.' in seen["question"]
    assert "no other computer of theirs is used instead" in seen["question"]
    assert seen["question"].startswith("run the tests for me")          # their words stay first


def test_the_note_is_left_out_where_the_page_cannot_run_checks_anyway(monkeypatch):
    db = FakeDB()
    tablet = computer(db, "tablet", root=None)
    seen = run(drive(monkeypatch, [], db=db, runner_cards=False, state_extra={"runner_id": tablet}))
    assert "THEIR RUNNER" not in seen["question"]


# ---- why the chosen computer can take nothing ---------------------------------------------------------------------------------------------------

def test_each_reason_is_named():
    db = FakeDB()
    off = computer(db, "tablet", root=None)
    other = computer(db, "laptop", root="other-project")
    theirs = computer(db, "stranger", username="someone-else")
    why = lambda runner_id, folder="demo": rj.chosen_runner_problem(db, USER, folder, runner_id)
    assert why(off).endswith('"tablet", is not connected.')
    assert why(other).endswith('"laptop", has no single project named "demo".')
    assert why(other, "").endswith('"laptop", serves more than one project and no folder is connected to say which.')
    assert why("gone") == "The computer they picked for checks is no longer one of their runners."
    assert why(theirs) == why("gone") and "stranger" not in why(theirs)          # another person's computer is never described

    rj.hello(db, rj.authenticate(db, _key_of(db, "bare")), {"version": "0.1.0", "projects": []})
    assert why(_id_of(db, "bare")).endswith('"bare", has no project added.')


_BARE = {}


def _key_of(db, name):
    made = rj.exchange_pairing(db, rj.create_pairing(db, USER, name)["code"])
    _BARE[name] = made["key_id"]
    return made["key"]


def _id_of(db, name):
    return _BARE[name]
