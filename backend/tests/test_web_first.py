"""The web-first line (backend/utils/web_first.py, agent_workflow.py): a turn flagged for the web and nothing else is told to search before it answers, and nothing else is. 14 of 66 such turns used no tool at all
(2026-12-08), so two counts say whether the line works: nudged turns, and nudged turns that still used no web tool."""
from unittest.mock import AsyncMock

import pytest

from backend.services import agent_workflow as aw
from backend.tests.test_place_tools_in_the_agent import run
from backend.tests.test_research import drive_research
from backend.utils import self_counters, web_first

WEB = {"needs_web_search": True}


def test_only_a_turn_flagged_for_the_web_and_nothing_else_is_nudged():
    assert web_first.wanted(WEB) is True and web_first.note(WEB) == web_first.NOTE and "call web_search first" in web_first.NOTE
    for other in ("needs_github_search", "needs_code_interpreter", "needs_calendar_lookup", "needs_gmail_lookup", "needs_drive_lookup", "accepted_offer"):
        assert web_first.wanted({**WEB, other: True}) is False and web_first.note({**WEB, other: True}) == "", other
    assert web_first.wanted({}) is False and web_first.wanted(None) is False and web_first.wanted({"needs_web_search": False}) is False
    assert web_first.wanted(WEB, other_tools=True) is False and web_first.note(WEB, other_tools=True) == ""


def test_the_counts_say_nudged_and_whether_it_still_used_no_web_tool():
    assert web_first.counts(False, []) == {}
    assert web_first.counts(True, []) == {"web_first_nudged": 1, "web_first_still_no_tool": 1}
    assert web_first.counts(True, ["search_code"]) == {"web_first_nudged": 1, "web_first_still_no_tool": 1}          # a tool, but not one that reaches the web
    for tool in ("web_search", "read_url", "browser_navigate", "find_tabs"):
        assert web_first.counts(True, [tool]) == {"web_first_nudged": 1}, tool
    assert set(self_counters.WEB_FIRST_KEYS) <= set(self_counters._PLAIN_KEYS)


@pytest.fixture
def counted(monkeypatch):
    counts = []
    monkeypatch.setattr(self_counters, "record_turn_counts", lambda c, *a, **k: counts.append(c))
    return counts


def test_the_line_reaches_the_model_on_a_web_only_turn_and_on_no_other(monkeypatch, counted):
    ask = "what is the weather in Portland this week"
    on = run(drive_research(monkeypatch, ask, reasoner_flags=WEB))
    assert web_first.NOTE in on["question"]
    for state in ({"reasoner_flags": {}}, {"reasoner_flags": {**WEB, "needs_github_search": True}}, {"reasoner_flags": WEB, "research": True}, {}):
        assert web_first.NOTE not in run(drive_research(monkeypatch, ask, **state))["question"], state
    assert web_first.NOTE not in run(drive_research(monkeypatch, "find me tabs for everlong", reasoner_flags=WEB))["question"]         # find_tabs says how to look that up


def test_a_nudged_turn_that_did_not_search_is_counted_and_one_that_did_is_not(monkeypatch, counted):
    ask = "what is the weather in Portland this week"
    run(drive_research(monkeypatch, ask, reasoner_flags=WEB))
    assert {"web_first_nudged": 1, "web_first_still_no_tool": 1} in counted
    counted.clear()
    monkeypatch.setattr(aw, "run_web_search", AsyncMock(return_value=[{"title": "t", "url": "https://w.example.com/a", "content": "rain"}]))
    run(drive_research(monkeypatch, ask, [{"tool_action": "web_search", "args": {"query": "portland weather"}}], reasoner_flags=WEB))
    assert {"web_first_nudged": 1} in counted and {"web_first_nudged": 1, "web_first_still_no_tool": 1} not in counted
    counted.clear()
    run(drive_research(monkeypatch, ask))
    assert not any("web_first_nudged" in c for c in counted)
