"""Research mode (backend/utils/research.py, native_loop.py, combo.py, agent_workflow.py): a message marked "Research" gets a longer budget, a plan of what a result must satisfy, and rows that code
marks confirmed only when the quote is in a page opened this turn; the table at the end of the reply is written by code. Reading alone never earns steps; a confirmed row earns two."""
import asyncio
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage

from backend.services import agent_workflow as aw
from backend.services import native_loop as nl
from backend.tests.test_native_loop import Acts, ToolLLM, answers, asks, call
from backend.tests.test_place_tools_in_the_agent import run, state_for
from backend.utils import combo, llm_turns, research, self_counters

PAGE = "https://shop.example.com/gpu/rx-9070"
TEXT = f"URL: {PAGE}\n(untrusted)\nRadeon RX 9070 XT, 16 GB GDDR6, MSRP $599. In stock at 3 stores. Board power 304 W."


def opened(*pages):
    log = research.ResearchLog()
    for url, text in pages or ((PAGE, TEXT),):
        log.observe(url, text)
    return log


def row(log, **over):
    args = {"item": "RX 9070 XT", "value": "$599", "source": PAGE, "quote": "MSRP $599"}
    args.update(over)
    return log.record(args)


# ---- the pure rules -------------------------------------------------------------------------------------------------------------------------------

def test_an_address_is_compared_without_scheme_www_fragment_or_trailing_slash():
    assert research.normalize_url("https://www.Shop.example.com/gpu/x/#top") == research.normalize_url("shop.example.com/gpu/x") == "shop.example.com/gpu/x"
    assert research.normalize_url("https://a.com/p?id=2") != research.normalize_url("https://a.com/p?id=3")
    assert research.normalize_url("ftp://a.com/x") == "" and research.normalize_url("") == "" and research.normalize_url(None) == "" and research.normalize_url("javascript:alert(1)") == "" and research.normalize_url("mailto:a@b.com") == "" and research.normalize_url("example.com:8080/x") == "example.com/x"


def test_a_value_must_be_in_its_quote_by_words_or_by_every_number():
    assert research.value_in_quote("Drop D", "Tuning: drop d (D A D G B E)")
    assert research.value_in_quote("$1,299.00", "now only 1299.00 dollars")
    assert research.value_in_quote("9070 XT, 16 GB", "the 16 GB card, a 9070 xt") is True           # every number is there
    assert not research.value_in_quote("$599", "MSRP $649")
    assert not research.value_in_quote("Drop D", "Standard tuning") and not research.value_in_quote("", "anything")


def test_the_plan_needs_checkable_criteria_keeps_six_and_can_be_changed_three_times():
    log = research.ResearchLog()
    assert log.plan("tabs in Drop D").startswith("ERROR") and log.plan([]).startswith("ERROR") and log.plan(["  ", ""]).startswith("ERROR")
    said = log.plan([f"criterion {n}" for n in range(9)], items_wanted="5")
    assert said.startswith("PLAN SAVED") and len(log.criteria) == research.MAX_CRITERIA and log.items_wanted == 5 and "5 confirmed" in said
    assert log.plan(["free"], items_wanted="lots").startswith("PLAN SAVED") and log.items_wanted is None and log.criteria == ["free"]
    assert log.plan(["a"]).startswith("PLAN SAVED") and log.plan(["b"]).startswith("ERROR") and log.criteria == ["a"]


def test_a_row_is_confirmed_only_by_a_quote_found_in_a_page_that_was_opened_with_the_value_in_it():
    assert row(opened()) == research.CHECKED
    log = opened()
    assert row(log, source="https://shop.example.com/other").startswith(research.NOT_CHECKED) and "not opened" in row(log, item="b", source="https://elsewhere.example.com/x")
    assert "no quote" in row(log, item="c", quote="")
    assert "not in the page" in row(log, item="d", quote="MSRP $549")
    assert "value is not in the quote" in row(log, item="e", value="$549", quote="MSRP $599")
    assert [r["checked"] for r in log.rows] == [False, False, False, False, False]


def test_the_same_page_is_found_under_the_address_it_was_asked_for_or_the_one_it_ended_at_and_an_error_is_never_a_page():
    log = research.ResearchLog()
    log.observe("https://short.example.com/g", f"URL: {PAGE}\n(untrusted)\nMSRP $599")
    assert row(log) == research.CHECKED and log.opened("short.example.com/g/")
    failed = research.ResearchLog()
    failed.observe(PAGE, "ERROR: could not load it: the site answered HTTP 403")
    assert not failed.opened(PAGE) and row(failed).startswith(research.NOT_CHECKED)


def test_a_row_that_was_not_confirmed_is_replaced_not_doubled_when_it_is_recorded_again_after_the_page_is_read():
    log = research.ResearchLog()
    assert row(log).startswith(research.NOT_CHECKED) and len(log.rows) == 1
    log.observe(PAGE, TEXT)
    assert row(log) == research.CHECKED and len(log.rows) == 1 and log.rows[0]["checked"]


def test_a_row_can_be_refused_for_a_bad_source_a_long_quote_a_repeat_or_too_many():
    log = opened()
    assert row(log, source="not a link").startswith("ERROR") and row(log, item="").startswith("ERROR") and row(log, quote="x" * 400).startswith("ERROR")
    assert row(log) == research.CHECKED and row(log).startswith("ERROR") and row(log, item="rx 9070 xt").startswith("ERROR")        # the same item from the same page, whatever its case, once it is confirmed
    for number in range(research.MAX_ROWS):
        row(log, item=f"card {number}", quote="MSRP $599")
    assert len(log.rows) == research.MAX_ROWS and row(log, item="one more").startswith("ERROR")


def test_only_so_many_pages_are_kept_and_each_is_bounded():
    log = research.ResearchLog()
    for number in range(research.MAX_PAGES + 5):
        log.observe(f"https://a.example.com/{number}", "x" * (research.MAX_PAGE_CHARS * 2))
    assert len(log._pages) == research.MAX_PAGES and all(len(text) <= research.MAX_PAGE_CHARS for text in log._pages.values())


def test_the_table_lists_confirmed_rows_first_escapes_bars_and_says_how_many_were_confirmed():
    log = opened()
    row(log, item="Unchecked | card", value="$1", source="https://nowhere.example.com/x", quote="")
    row(log)
    log.plan(["16 GB or more", "under $700"], items_wanted=3)
    table = log.table()
    assert table.index("RX 9070 XT") < table.index("Unchecked / card") and "yes |" in table and "not confirmed |" in table
    assert "Looking for: 16 GB or more; under $700." in table and "1 of 2 rows are confirmed" in table and "treat them as leads" in table and "not that the result meets what you asked for" in table and "You asked for 3; 1 could be confirmed." in table
    assert "[shop.example.com](https://shop.example.com/gpu/rx-9070)" in table


def test_the_instructions_hold_the_answer_to_the_rows_and_the_criteria():
    prompt = research.RESEARCH_PROMPT
    assert "only results you recorded" in prompt and "fails a criterion" in prompt and "could not be checked on a page you opened" in prompt


def test_a_turn_with_no_rows_says_so_and_counts_it():
    log = research.ResearchLog()
    assert "Nothing was recorded" in log.table() and log.counts() == {"research_turns": 1, "research_pages_opened": 0, "research_no_rows": 1} or log.counts() == {"research_turns": 1, "research_no_rows": 1}
    done = opened()
    row(done)
    row(done, item="b", value="$1", quote="")
    done.plan(["x"])
    assert done.counts() == {"research_turns": 1, "research_rows_checked": 1, "research_rows_unconfirmed": 1, "research_pages_opened": 1, "research_planned": 1}


def test_every_research_counter_is_a_plain_key_the_day_tally_accepts():
    assert set(self_counters.RESEARCH_KEYS) <= set(self_counters._PLAIN_KEYS)
    assert set(opened().counts()) <= set(self_counters.RESEARCH_KEYS) and set(research.ResearchLog().counts()) <= set(self_counters.RESEARCH_KEYS)


# ---- steps: reading earns nothing, a confirmed row earns two --------------------------------------------------------------------------------------

def test_a_confirmed_row_is_a_hit_and_nothing_else_the_tool_says_is():
    assert combo.is_hit("research_record", research.CHECKED) and not combo.is_hit("research_record", f"{research.NOT_CHECKED}: x.") and not combo.is_hit("research_record", "ERROR: x")
    assert combo.is_hit("research_record", research.CHECKED + " and more") and not combo.is_hit("research_record", " " + research.CHECKED)


def test_a_confirmed_row_hands_back_two_steps_not_the_four_an_edit_earns_and_a_failed_one_only_its_own():
    tools = ["research_record"]
    earn = lambda *results: combo.Combo(tools, 12).after_step([{"name": "research_record"}] * len(results), list(results))
    assert earn(research.CHECKED)["grant"] == combo.RESEARCH_HIT_STEPS == 2 and combo.HIT_STEPS > combo.RESEARCH_HIT_STEPS
    assert earn(research.CHECKED, research.CHECKED)["grant"] == 4
    assert earn(f"{research.NOT_CHECKED}: x.")["grant"] == 0 and earn("ERROR: x")["grant"] == 0          # no progress: the step is spent like a read, not handed back
    reads = combo.Combo(tools, 12).after_step([{"name": "read_url"}, {"name": "web_search"}], ["page", "links"])
    assert reads == {"grant": 0, "hit": False, "failed_new": False}


def test_a_research_turn_never_earns_back_more_than_its_ceiling():
    log = combo.Combo(["research_record"], 12)
    granted = sum(log.after_step([{"name": "research_record"}], [research.CHECKED])["grant"] for _ in range(20))
    assert granted == 12 and log.ceiling_hit


def many_reads(count):
    return [asks(call("read_url", {"url": f"https://a.example.com/{n}"}, id=f"r{n}")) for n in range(count)] + [answers("done")]


def test_a_turn_with_the_research_tools_starts_with_more_steps_than_other_turns_may_have():
    tools = [{"name": "read_url", "description": "read"}]
    plain = Acts()
    nl_run = lambda tool_list, acts: asyncio.run(nl.run(llm=ToolLLM(*many_reads(40)), tools=tool_list, act=acts, question="find GPUs", max_steps=nl.RESEARCH_STEPS))
    nl_run(tools, plain)
    assert len(plain.decisions) == nl.MAX_STEPS < nl.RESEARCH_STEPS                   # without the tools the ceiling holds, whatever was asked for
    researching = Acts()
    nl_run(tools + [{"name": "research_plan", "description": "p"}, {"name": "research_record", "description": "r"}], researching)
    assert len(researching.decisions) == nl.RESEARCH_STEPS
    assert nl.RESEARCH_STEPS + nl.RESEARCH_REFUND_CAP <= 30                          # the turn's cost cap: at most this many steps, whatever it earns


def test_a_confirmed_row_buys_two_more_steps_and_an_unconfirmed_one_buys_none():
    tools = [{"name": "read_url", "description": "read"}, {"name": "research_plan", "description": "p"}, {"name": "research_record", "description": "r"}]
    rows = lambda verdict: [asks(call("research_record", {"item": f"i{n}", "value": "v", "source": "s", "quote": "q"}, id=f"w{n}")) for n in range(40)] + [answers("done")]
    confirmed, unconfirmed = Acts(results={"research_record": research.CHECKED}), Acts(results={"research_record": f"{research.NOT_CHECKED}: x."})
    asyncio.run(nl.run(llm=ToolLLM(*rows(1)), tools=tools, act=confirmed, question="q", max_steps=nl.RESEARCH_STEPS))
    asyncio.run(nl.run(llm=ToolLLM(*rows(0)), tools=tools, act=unconfirmed, question="q", max_steps=nl.RESEARCH_STEPS))
    assert len(unconfirmed.decisions) == nl.RESEARCH_STEPS
    assert len(confirmed.decisions) == nl.RESEARCH_STEPS + nl.RESEARCH_REFUND_CAP        # 2 a row, up to the ceiling: 28 steps at most, so a turn cannot run away


def test_writing_the_plan_costs_no_step_but_a_refused_plan_does():
    tools = [{"name": "research_plan", "description": "p"}, {"name": "research_record", "description": "r"}]
    plans = [asks(call("research_plan", {"criteria": [f"c{n}"]}, id=f"p{n}")) for n in range(40)] + [answers("done")]
    saved, refused = Acts(results={"research_plan": "PLAN SAVED. Each result must satisfy: x."}), Acts(results={"research_plan": "ERROR: nope"})
    asyncio.run(nl.run(llm=ToolLLM(*plans), tools=tools, act=saved, question="q", max_steps=nl.RESEARCH_STEPS))
    asyncio.run(nl.run(llm=ToolLLM(*plans), tools=tools, act=refused, question="q", max_steps=nl.RESEARCH_STEPS))
    assert len(refused.decisions) == nl.RESEARCH_STEPS and len(saved.decisions) == nl.RESEARCH_STEPS + nl.RESEARCH_REFUND_CAP


def test_the_research_instructions_reach_the_model_only_on_a_research_turn():
    tools = [{"name": "read_url", "description": "read"}]
    research_tools = tools + [{"name": "research_plan", "description": "p"}, {"name": "research_record", "description": "r"}]
    first = lambda tool_list: asyncio.run(_first_prompt(tool_list))
    assert "RESEARCH MODE is on" in first(research_tools) and "RESEARCH MODE" not in first(tools)


async def _first_prompt(tools):
    llm = ToolLLM(answers("done"))
    await nl.run(llm=llm, tools=tools, act=Acts(), question="q")
    return llm.calls[0][0][0].content


# ---- through the tool agent -----------------------------------------------------------------------------------------------------------------------

async def drive_research(monkeypatch, question, decisions=(), *, username="jack", **state_extra):
    from backend.tests.test_tool_agent_node import _setup_github_repo

    monkeypatch.setenv("TOOL_AGENT_ENGINE", "native")
    _setup_github_repo(monkeypatch)
    monkeypatch.setattr(aw, "get_db", lambda: None)
    monkeypatch.setattr(aw, "safe_emit_event", AsyncMock())
    seen = {"observations": []}

    async def fake_run(**kwargs):
        for decision in decisions:
            seen["observations"].append(await kwargs["act"](decision))
        seen["tools"] = {t["name"]: t for t in (kwargs.get("tools") or [])}
        seen["max_steps"] = kwargs.get("max_steps")
        seen["question"] = kwargs.get("question")
        return {"final_answer": "Here is what I found.", "attempts": [], "show_work": False}

    monkeypatch.setattr(aw.native_loop, "run", fake_run)
    seen["state"] = await aw.tool_agent_node({**state_for(question, username), **state_extra})
    return seen


@pytest.fixture
def counted(monkeypatch):
    counts = []
    monkeypatch.setattr(self_counters, "record_turn_counts", lambda c, *a, **k: counts.append(c))
    return counts


def test_the_research_tools_the_longer_budget_and_the_route_exist_only_when_the_message_was_marked(monkeypatch, counted):
    on = run(drive_research(monkeypatch, "find me three GPUs under $600", research=True))
    assert {"research_plan", "research_record"} <= set(on["tools"]) and on["max_steps"] == nl.RESEARCH_STEPS
    assert set(on["tools"]["research_record"]["parameters"]["required"]) == {"item", "value", "source", "quote"} and on["tools"]["research_plan"]["parameters"]["required"] == ["criteria"]
    off = run(drive_research(monkeypatch, "find me three GPUs under $600"))
    assert not {"research_plan", "research_record"} & set(off["tools"]) and off["max_steps"] < nl.RESEARCH_STEPS
    assert "research" in llm_turns.ROUTE_REASONS
    plan = lambda state: aw.build_agent_plan("conversational", {**state, "reasoner_flags": {"needs_conversation": True}})["agents"]
    assert "tool_agent" in plan({**state_for("find me three GPUs under $600"), "research": True}) and "tool_agent" not in plan(state_for("find me three GPUs under $600"))


def test_a_guest_or_a_turn_in_low_power_mode_is_never_a_research_turn(monkeypatch, counted):
    assert aw._research_wanted({**state_for("x"), "research": True}) is True and aw._research_wanted(state_for("x")) is False and aw._research_wanted({}) is False
    assert aw._research_wanted({**state_for("x", username="guest"), "research": True}) is False
    assert aw._research_wanted({**state_for("x"), "research": True, "budget_level": "throttled"}) is False
    guest = run(drive_research(monkeypatch, "find me three GPUs", username="guest", research=True))
    assert "research_record" not in guest["tools"] and "Research table" not in repr(guest["state"])


def test_a_row_is_confirmed_after_the_page_was_read_in_this_turn_and_the_table_is_added_by_code(monkeypatch, counted):
    async def fake_read(url, get_session, lock, on_ready, find=None):
        return TEXT

    monkeypatch.setattr(aw, "read_url", fake_read)
    decisions = [
        {"tool_action": "research_plan", "args": {"criteria": ["16 GB or more", "under $700"], "items_wanted": 2}},
        {"tool_action": "research_record", "args": {"item": "RX 9070 XT", "value": "$599", "source": PAGE, "quote": "MSRP $599"}},        # before the page was read
        {"tool_action": "read_url", "args": {"url": PAGE}},
        {"tool_action": "research_record", "args": {"item": "RX 9070 XT", "value": "$599", "source": PAGE, "quote": "MSRP $599"}},
        {"tool_action": "research_record", "args": {"item": "RX 9070 XT power", "value": "400 W", "source": PAGE, "quote": "Board power 304 W"}},
    ]
    seen = run(drive_research(monkeypatch, "find me two GPUs", decisions, research=True))
    assert seen["observations"][0].startswith("PLAN SAVED") and seen["observations"][1].startswith(research.NOT_CHECKED) and "not opened" in seen["observations"][1]
    assert seen["observations"][3] == research.CHECKED and "value is not in the quote" in seen["observations"][4]
    text = repr(seen["state"])
    assert "Here is what I found." in text and "**Research table**" in text and "1 of 2 rows are confirmed" in text and "Looking for: 16 GB or more; under $700." in text
    assert counted and {"research_turns": 1, "research_rows_checked": 1, "research_rows_unconfirmed": 1, "research_pages_opened": 1, "research_planned": 1} in counted


def test_a_search_result_alone_never_confirms_a_row(monkeypatch, counted):
    async def fake_search(*args, **kwargs):
        return [{"title": "RX 9070 XT", "url": PAGE, "content": "MSRP $599"}]

    monkeypatch.setattr(aw, "run_web_search", fake_search)
    decisions = [{"tool_action": "web_search", "args": {"query": "rx 9070 xt price"}},
                 {"tool_action": "research_record", "args": {"item": "RX 9070 XT", "value": "$599", "source": PAGE, "quote": "MSRP $599"}}]
    seen = run(drive_research(monkeypatch, "find me a GPU", decisions, research=True))
    assert seen["observations"][1].startswith(research.NOT_CHECKED) and "0 of 1 rows are confirmed" in repr(seen["state"])


def test_find_tabs_counts_as_opening_the_tab_pages_it_names(monkeypatch, counted):
    from backend.services import tabs_service

    tab = "https://tabs.ultimate-guitar.com/tab/foo-fighters/everlong-tabs-222"

    async def fake_tabs(args, username=None):
        return f"TAB LOOKUP: Everlong. Tuning: Drop D. Rating 4.8. {tab}"

    monkeypatch.setattr(tabs_service, "find_tabs", fake_tabs)
    monkeypatch.setattr(tabs_service, "enabled", lambda: True)
    decisions = [{"tool_action": "find_tabs", "args": {"song": "Everlong"}},
                 {"tool_action": "research_record", "args": {"item": "Everlong", "value": "Drop D", "source": tab, "quote": "Tuning: Drop D"}}]
    seen = run(drive_research(monkeypatch, "find me tabs in drop d, like everlong", decisions, research=True))
    assert seen["observations"][1] == research.CHECKED


def test_the_tools_are_refused_outside_a_research_turn(monkeypatch, counted):
    seen = run(drive_research(monkeypatch, "find me a GPU", [{"tool_action": "research_record", "args": {"item": "a", "value": "b", "source": PAGE, "quote": "c"}}]))
    assert seen["observations"][0].startswith("ERROR") and "Research table" not in repr(seen["state"])


# ---- the request ----------------------------------------------------------------------------------------------------------------------------------

def test_the_chat_request_carries_the_switch_off_by_default_and_the_state_gets_it_every_turn():
    from backend.tests.import_app import import_app

    app = import_app()
    assert app.ChatRequest(question="q", affiliate="a").research is False and app.ChatRequest(question="q", affiliate="a", research=True).research is True
    source = open(app.__file__, encoding="utf-8").read()
    assert '"research": bool(request.research),' in source
    from backend.state.graph_state import GraphState

    assert "research" in GraphState.__annotations__                       # a key the state does not declare is silently dropped by LangGraph
