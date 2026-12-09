"""Web tools (2026-12-08): why one failed is counted as one fixed word (backend/utils/web_failures.py), a refused page read says to search first and can be tried again once a search has run
(backend/services/tool_agent_memory.py, native_loop.py), and the agent asks for five results and is told that snippets are leads. The error strings here are the ones the tools really return."""
import asyncio

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from backend.services import native_loop, url_reader, web_search
from backend.services.tool_agent_memory import FETCH_REFUSAL_START, MemoryTurnGuard
from backend.utils import self_counters, web_failures

REFUSAL = MemoryTurnGuard("go check ultimate guitar").refusal("read_url", {"url": "https://www.ultimate-guitar.com/"})


@pytest.mark.parametrize("tool,result,reason", [
    ("read_url", REFUSAL, "guard"),
    ("browser_navigate", REFUSAL, "guard"),
    ("browser_navigate", "ERROR: BROWSERLESS_WS_ENDPOINT is not configured", "not_configured"),
    ("read_url", "ERROR: could not read https://a.example/x: the site answered HTTP 403; a real browser session isn't configured to try the page rendered", "not_configured"),
    ("web_search", web_search.UNAVAILABLE_MESSAGE, "search_unavailable"),
    ("browser_navigate", "ERROR: could not load https://a.example: BrowserType.connect_over_cdp: WebSocket error: connect ECONNREFUSED", "browser_service"),
    ("read_url", "ERROR: could not read https://a.example/x: the site answered HTTP 403; the browser could not load it either (could not load https://a.example/x: BrowserType.connect_over_cdp: 429)", "browser_service"),
    ("read_url", "ERROR: could not read https://a.example/x: the page was not found (HTTP 404)", "not_found"),
    ("read_url", "ERROR: could not read https://a.example/x: the site answered HTTP 403; the browser could not load it either (x)", "refused"),
    ("browser_navigate", "ERROR: timed out loading https://a.example", "timeout"),
    ("read_url", "ERROR: could not read https://a.example/x: could not fetch it: ReadTimeout; the browser failed (Error)", "timeout"),
    ("read_url", "ERROR: could not read https://nope.example: could not resolve the host 'nope.example'", "address"),
    ("read_url", "ERROR: could not read http://10.0.0.1: that address is not a public website, so it can't be read", "address"),
    ("read_url", "ERROR: could not read https://a.example/f.zip: that is a application/zip file, not a web page with readable text", "not_a_page"),
    ("browser_click", "ERROR: could not find anything matching 'Sign in' to click", "page_action"),
    ("browser_read_text", "ERROR: no page loaded yet — use browser_navigate first", "page_action"),
    ("read_url", "ERROR: read_url failed (KeyError).", "other"),
])
def test_each_real_failure_is_one_fixed_word(tool, result, reason):
    assert web_failures.reason_for(tool, result) == reason


def test_the_pages_own_address_does_not_decide_the_word_and_only_web_failures_are_counted():
    assert web_failures.reason_for("read_url", "ERROR: could not read https://a.example/timed-out-websocket: too many redirects (more than 5)") == "other"
    assert web_failures.reason_for("read_url", "URL: https://a.example\nthe words timed out appear on the page") is None
    assert web_failures.reason_for("read_local_file", "ERROR: timed out") is None
    assert web_failures.reason_for("web_search", [{"link": "https://a.example"}]) is None


def test_the_refusals_the_reader_really_makes_are_recognised(monkeypatch):
    result = asyncio.run(url_reader.read_url("ftp://a.example/file", None, asyncio.Lock()))
    assert web_failures.reason_for("read_url", result) == "address", result


def test_every_word_has_a_counter_and_a_failure_is_counted_once_under_it(monkeypatch):
    assert set(web_failures.KEYS) == set(self_counters.WEB_FAIL_KEYS) and set(web_failures.KEYS) <= self_counters.KEYS
    counted = []
    monkeypatch.setattr(self_counters, "record_turn_counts", lambda counts: counted.append(counts))
    assert asyncio.run(web_failures.note("browser_navigate", "ERROR: timed out loading https://a.example")) == "timeout"
    assert asyncio.run(web_failures.note("browser_navigate", "Navigated to https://a.example (status 200).")) is None
    assert counted == [{"web_fail_timeout": 1}]


def test_what_is_logged_holds_the_tool_and_the_word_only(caplog, monkeypatch):
    monkeypatch.setattr(self_counters, "record_turn_counts", lambda counts: None)
    with caplog.at_level("INFO", logger="SASS Logger"):
        asyncio.run(web_failures.note("read_url", "ERROR: could not read https://private.example/their-page: the site answered HTTP 403"))
    assert "read_url failed: refused" in caplog.text and "private.example" not in caplog.text and "their-page" not in caplog.text


def test_the_workflow_counts_both_a_refused_call_and_a_failed_one():
    source = open("backend/services/agent_workflow.py", encoding="utf-8").read()
    assert "await web_failures.note(name, refusal)" in source and "await web_failures.note(name, result)" in source
    assert source.count('refusal = memory_guard.refusal(name, decision.get("args"))') == 1


# ---- the refusal says what to do next, and the same address can be tried again after a search ---------------------------------------------------------

def test_a_refused_page_read_says_to_search_first_and_still_refuses_other_things_the_old_way():
    assert REFUSAL.startswith(FETCH_REFUSAL_START) and "call web_search for it now" in REFUSAL and "ask them for the address" in REFUSAL
    database = MemoryTurnGuard("hello").refusal("run_mongo_query", {"code": "db.x.find()"})
    assert "let the user ask for it directly" in database and "web_search" not in database


class _LLM:
    def __init__(self, steps):
        self.steps, self.calls = list(steps), []

    async def ainvoke_tools(self, messages, tools):
        self.calls.append(list(messages))
        return self.steps.pop(0) if self.steps else AIMessage(content="done")


def _step(name, args, number):
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"c{number}", "type": "tool_call"}])


def _run(steps, outcomes):
    """Drives the real loop. `outcomes` maps a tool name to the results it gives, in order. Returns (the calls that really ran, the last tool message the model saw)."""
    ran = []

    async def act(decision):
        ran.append(decision["tool_action"])
        return outcomes[decision["tool_action"]].pop(0)

    llm = _LLM([_step(name, args, i) for i, (name, args) in enumerate(steps)])
    tools = [{"name": name, "description": name} for name in outcomes]
    asyncio.run(native_loop.run(llm=llm, tools=tools, act=act, question="go check ultimate guitar"))
    return ran, [m.content for m in llm.calls[-1] if isinstance(m, ToolMessage)][-1]


PAGE = {"url": "https://www.ultimate-guitar.com/"}


def test_after_a_search_the_address_the_rule_refused_can_be_opened():
    ran, last = _run([("read_url", PAGE), ("web_search", {"query": "ultimate guitar"}), ("read_url", PAGE)],
                     {"read_url": [REFUSAL, "URL: https://www.ultimate-guitar.com/\nTabs"], "web_search": [[{"link": PAGE["url"]}]]})
    assert ran == ["read_url", "web_search", "read_url"] and "Tabs" in last


def test_without_a_search_or_after_a_failed_one_the_same_call_is_still_a_repeat():
    ran, last = _run([("read_url", PAGE), ("read_url", PAGE)], {"read_url": [REFUSAL, "never"]})
    assert ran == ["read_url"] and "already made this exact call" in last
    ran, last = _run([("read_url", PAGE), ("web_search", {"query": "x"}), ("read_url", PAGE)], {"read_url": [REFUSAL, "never"], "web_search": [web_search.UNAVAILABLE_MESSAGE]})
    assert ran == ["read_url", "web_search"] and "already made this exact call" in last


def test_a_page_that_failed_for_another_reason_is_still_not_run_twice():
    ran, last = _run([("read_url", PAGE), ("web_search", {"query": "x"}), ("read_url", PAGE)],
                     {"read_url": ["ERROR: could not read it: the site answered HTTP 403", "never"], "web_search": [[{"link": PAGE["url"]}]]})
    assert ran == ["read_url", "web_search"] and "already made this exact call" in last


# ---- five results, and snippets are leads --------------------------------------------------------------------------------------------------------------

def test_the_agent_asks_for_five_results_and_is_told_to_read_past_snippets():
    assert web_search.AGENT_RESULTS == 5 <= web_search.MAX_RESULTS_CAP
    source = open("backend/services/agent_workflow.py", encoding="utf-8").read()
    assert "run_web_search(query, max_results=WEB_SEARCH_RESULTS, username=username)" in source and "AGENT_RESULTS as WEB_SEARCH_RESULTS" in source
    prompt = native_loop.SYSTEM_PROMPT
    assert "a search's snippets are leads" in prompt and "two or three honest tries" in prompt and "say what you looked for and what was missing" in prompt
