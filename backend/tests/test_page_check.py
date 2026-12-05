"""Sonic looking at a page it wrote (check_my_page): which page, when the tool exists, the sealed browser it is rendered in and what comes back.

The browser here is a stand-in that records what it was asked to do. That the sealing really holds was measured against a local Chromium, outside this suite."""
import ast
import asyncio
import pathlib
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from backend.components import sonic_changelog
from backend.services import agent_workflow as aw
from backend.services import native_tools, page_look
from backend.tests.test_local_edits import run_async
from backend.tests.test_page_requests import page, reply
from backend.utils import llm_turns, page_check, page_requests, self_counters

ROOT = pathlib.Path(__file__).resolve().parents[2]


def history(question="check the page", source=None, after=()):
    return [HumanMessage(content="chart my spending"), AIMessage(content=reply(source or page())), *after, HumanMessage(content=question)]


# ---- which message asks for a look ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("message", [
    "check the page",
    "can you check it",
    "take a look at that chart",
    "the chart looks wrong",
    "the labels are overlapping",
    "it looks off",
    "it's cut off on the right",
    "the button doesn't work",
    "that isn't showing up",
    "nothing happens when i press it",
    "check your work",
])
def test_asking_for_a_look(message):
    assert page_requests.asks_to_check(message, history(message))
    assert page_requests.kind(message, history(message)) == page_requests.CHANGE, "the reply needs the rule for writing the fixed page"


@pytest.mark.parametrize("message", [
    "thanks, that is great",
    "my week has gone wrong",
    "that's weird, my boss said the opposite",
    "i'm not working tomorrow",
    "check the weather",
    "the button in the app doesn't work",
    "check it " + "and then some " * 30,
])
def test_other_talk_is_not_a_look(message):
    assert not page_requests.asks_to_check(message, history(message))


def test_with_no_page_in_reach_there_is_nothing_to_check():
    assert not page_requests.asks_to_check("check the page", [HumanMessage(content="check the page")])
    old = history(after=[HumanMessage(content="x"), AIMessage(content="ok")] * 3)
    assert not page_requests.asks_to_check("check the page", old) and page_check.newest_page(old) is None


def test_the_page_looked_at_is_the_newest_one():
    messages = history(source=page("Old"), after=[HumanMessage(content="again"), AIMessage(content=reply(page("New")))])
    source = page_check.newest_page(messages)
    assert "<title>New</title>" in source and "Old" not in source and "```" not in source
    assert page_requests.title_of(source) == "New"


# ---- the sealed copy and the words that come back ------------------------------------------------------------------------------------------

def test_the_copy_that_is_rendered_has_the_policy_first_and_no_tag_that_reaches_out():
    source = '<!doctype html><link rel="prerender" href="https://x.test/"><LINK/rel=preconnect href=//x.test><base href=//x.test><meta http-equiv="refresh" content="0;url=//x.test"><meta charset="utf-8"><linked-list></linked-list><p>hi</p>'
    out = page_check.sealed_document(source)
    assert out.startswith('<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'none\';')
    body = out[out.index('base-uri'):]
    assert not re.search(r"<(link|base)(?![\w-])", body, re.IGNORECASE) and '<meta http-equiv="refresh"' not in body
    assert '<meta charset="utf-8">' in body and "<linked-list>" in body and "<p>hi</p>" in body


def test_the_policy_matches_the_one_a_running_page_gets_in_the_app():
    text = (ROOT / "local" / "src" / "pageSandbox.ts").read_text(encoding="utf-8")
    common = re.search(r'const COMMON = "([^"]+)";', text).group(1)
    assert page_check.POLICY == f"{common}; script-src 'unsafe-inline' 'unsafe-eval'"


FACTS = {"errors": ["x is  not\ndefined"], "views": [{"width": 380, "scheme": "dark", "over": 120, "out": ["div#chart", "table"], "text": "Spend\nby month"}, {"width": 900, "scheme": "light", "over": 0, "out": [], "text": ""}]}


def test_the_report_says_what_was_found():
    text = page_check.report("Spend", FACTS, "The bars overlap.")
    for needed in ('"Spend"', "No button was pressed.", "Errors it logged (1):", "1. x is not defined", "At 380px wide (dark): wider than the window by 120px. Sticking out: div#chart, table",
                   "At 900px wide (light): nothing sticks out sideways.", "Words that can be seen on it: Spend by month", "The bars overlap.", "Nothing was changed."):
        assert needed in text, needed
    empty = page_check.report("", {"errors": [], "views": [{"width": 380, "scheme": "dark", "over": 0, "out": [], "text": " "}]}, "")
    assert "It logged no errors." in empty and "No words can be seen on it." in empty and "could not be described" in empty
    assert page_check.has_problem(FACTS) and not page_check.has_problem({"errors": [], "views": [{"over": 0}]})
    assert page_check.has_problem({"errors": [], "views": [{"over": 3}]}) and page_check.has_problem({"errors": ["e"], "views": []})


def test_long_findings_are_cut():
    many = {"errors": [f"e{n} " + "x" * 900 for n in range(20)], "views": [{"width": 380, "scheme": "dark", "over": 0, "out": [], "text": "word " * 2000}]}
    text = page_check.report("t", many, "")
    assert "8. e7" in text and "9. e8" not in text and len(text) < 4500


# ---- the browser ---------------------------------------------------------------------------------------------------------------------------

class FakePage:
    def __init__(self, log, fail=False, tall=3000):
        self.log, self.fail, self.tall, self.handlers = log, fail, tall, {}

    def on(self, event, handler):
        self.handlers[event] = handler

    async def set_content(self, html, **kwargs):
        self.log.append(("set_content", html))
        if self.fail:
            raise RuntimeError("secret words from the page")
        self.handlers["console"](SimpleNamespace(type="error", text="boom"))
        self.handlers["console"](SimpleNamespace(type="log", text="chatter"))
        self.handlers["pageerror"](RuntimeError("thrown"))

    async def wait_for_timeout(self, ms):
        pass

    async def evaluate(self, script, arg=None):
        return {"over": 0, "out": [], "text": "hello"} if arg is not None else self.tall

    async def set_viewport_size(self, size):
        self.log.append(("viewport", size))

    async def screenshot(self, **kwargs):
        return b"png"


class FakeContext:
    def __init__(self, log, **options):
        self.log, self.options, self.fail = log, options, options.pop("fail")

    async def route(self, pattern, handler):
        self.log.append(("route", pattern, handler))

    async def set_offline(self, value):
        self.log.append(("offline", value))

    async def add_init_script(self, script):
        self.log.append(("init", script))

    async def new_page(self):
        self.log.append(("new_page",))
        return FakePage(self.log, self.fail)

    async def close(self):
        self.log.append(("closed",))


class FakeBrowser:
    def __init__(self, fail=False):
        self.log, self.contexts, self.fail = [], [], fail

    async def new_context(self, **options):
        self.contexts.append(options)
        return FakeContext(self.log, fail=self.fail, **options)

    async def close(self):
        self.log.append(("browser closed",))


@run_async
async def test_the_page_is_only_loaded_once_everything_that_seals_it_is_in_place():
    browser = FakeBrowser()
    facts, shots = await page_look.look(browser, page())
    assert [(c["viewport"]["width"], c["color_scheme"]) for c in browser.contexts] == [(380, "dark"), (900, "light")]
    assert all(c["proxy"] == {"server": "http://127.0.0.1:9"} and c["service_workers"] == "block" and c["accept_downloads"] is False for c in browser.contexts)
    first = browser.log[: browser.log.index(("closed",))]
    names = [entry[0] for entry in first]
    for sealing in ("route", "offline", "init", "new_page"):
        assert names.index(sealing) < names.index("set_content"), sealing
    assert names.index("init") < names.index("new_page")
    assert ("offline", True) in first and ("init", page_check.GUARD_SCRIPT) in first
    route = next(e for e in first if e[0] == "route")
    assert route[1] == "**/*"
    handed = SimpleNamespace(abort=AsyncMock(), continue_=AsyncMock())
    await route[2](handed)
    handed.abort.assert_awaited_once()
    handed.continue_.assert_not_awaited()
    assert next(e for e in first if e[0] == "set_content")[1] == page_check.sealed_document(page())
    assert facts["errors"] == ["boom", "thrown"], "each fault once, and only faults"
    assert [v["width"] for v in facts["views"]] == [380, 900] and len(shots) == 2
    assert ("viewport", {"width": 380, "height": page_check.MAX_SHOT_HEIGHT}) in browser.log
    assert browser.log.count(("closed",)) == 2


@run_async
async def test_a_page_that_will_not_open_still_closes_the_context():
    browser = FakeBrowser(fail=True)
    with pytest.raises(RuntimeError):
        await page_look.look(browser, page())
    assert browser.log.count(("closed",)) == 1


def _playwright(browser, seen):
    async def connect(endpoint):
        seen.append(endpoint)
        return browser

    async def stop():
        seen.append("stopped")

    async def start():
        return SimpleNamespace(chromium=SimpleNamespace(connect_over_cdp=connect), stop=stop)

    return lambda: SimpleNamespace(start=start)


class FakeEyes:
    def __init__(self, words="Looks fine."):
        self.words, self.sent = words, []

    async def ainvoke(self, messages):
        self.sent.append(messages)
        if self.words is None:
            raise RuntimeError("no")
        return SimpleNamespace(content=self.words)


@run_async
async def test_a_check_looks_describes_both_pictures_in_one_call_and_closes_everything(monkeypatch):
    browser, seen, eyes = FakeBrowser(), [], FakeEyes()
    monkeypatch.setattr(page_look, "async_playwright", _playwright(browser, seen))
    text, facts = await page_look.check("wss://browser.test", page(), "Spend", eyes)
    assert seen == ["wss://browser.test", "stopped"] and ("browser closed",) in browser.log
    assert len(eyes.sent) == 1 and [part["type"] for part in eyes.sent[0][0].content] == ["text", "image_url", "image_url"]
    assert "Looks fine." in text and "1. boom" in text and facts["views"]
    silent, facts = await page_look.check("wss://browser.test", page(), "Spend", FakeEyes(None))
    assert "could not be described" in silent and facts, "the facts stand without the description"


@run_async
async def test_a_failed_look_says_so_without_the_browsers_words(monkeypatch, caplog):
    monkeypatch.setattr(page_look, "async_playwright", _playwright(FakeBrowser(fail=True), []))
    text, facts = await page_look.check("wss://browser.test", page(), "Spend", FakeEyes())
    assert text == page_look.FAILED and text.startswith("ERROR:") and facts == {}
    assert "secret words" not in text and "secret words" not in caplog.text


@run_async
async def test_a_page_that_never_finishes_is_given_up_on(monkeypatch):
    async def forever(*args):
        await asyncio.sleep(60)

    monkeypatch.setattr(page_look, "_connect_and_look", forever)
    monkeypatch.setattr(page_look, "TOTAL_TIMEOUT_S", 0.05)
    text, facts = await page_look.check("wss://browser.test", page(), "Spend", FakeEyes())
    assert text.startswith("ERROR:") and "did not finish" in text and facts == {}


def test_the_service_logs_the_kind_of_failure_and_nothing_else():
    tree = ast.parse((ROOT / "backend" / "services" / "page_look.py").read_text(encoding="utf-8"))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and n.func.value.id == "logger"]
    assert calls
    for call in calls:
        assert isinstance(call.args[0], ast.Constant)
        for extra in call.args[1:]:
            assert ast.unparse(extra) == "type(error).__name__", ast.unparse(call)


# ---- when the tool exists, and the turn that uses it ---------------------------------------------------------------------------------------

def _state_for(username="jack", messages=None):
    return {"username": username, "messages": history() if messages is None else messages}


def test_the_tool_exists_only_for_a_signed_in_person_with_a_browser_and_a_page(monkeypatch):
    monkeypatch.setenv("BROWSERLESS_WS_ENDPOINT", "wss://browser.test")
    assert aw._page_to_check(_state_for()) and aw._page_check_wanted(_state_for())
    for who in ("", "guest_bty", "guest-recruiter@example.com"):
        assert aw._page_to_check(_state_for(who)) is None, who
    assert aw._page_to_check(_state_for(messages=[HumanMessage(content="check the page")])) is None
    assert aw._page_to_check(_state_for(messages=history("how are you"))) and not aw._page_check_wanted(_state_for(messages=history("how are you")))
    monkeypatch.delenv("BROWSERLESS_WS_ENDPOINT")
    assert aw._page_to_check(_state_for()) is None and not aw._page_check_wanted(_state_for())


def test_asking_for_a_check_sends_the_turn_to_the_tool_agent(monkeypatch):
    monkeypatch.setenv("BROWSERLESS_WS_ENDPOINT", "wss://browser.test")
    state = {**_state_for(), "reasoner_flags": {"needs_conversation": True}}
    assert "tool_agent" in aw.build_agent_plan("conversational", state)["agents"]
    quiet = {**_state_for(messages=history("how are you")), "reasoner_flags": {"needs_conversation": True}}
    assert "tool_agent" not in aw.build_agent_plan("conversational", quiet)["agents"]
    assert "page_check" in llm_turns.ROUTE_REASONS


async def _drive(monkeypatch, *, calls=1, endpoint="wss://browser.test", messages=None, outcome=None):
    """tool_agent_node on the native engine with a fake loop that calls check_my_page through the real dispatcher; page_look.check is recorded."""
    from backend.services import repo_checkout as rc
    from backend.tests.test_tool_agent_node import _setup_github_repo, _state

    monkeypatch.setenv("TOOL_AGENT_ENGINE", "native")
    monkeypatch.setenv("BROWSERLESS_WS_ENDPOINT", endpoint)
    monkeypatch.setattr(aw, "fetch_and_extract_checkout", lambda *a, **k: (_ for _ in ()).throw(rc.RepoCheckoutError("x")))
    _setup_github_repo(monkeypatch)
    monkeypatch.setattr(aw, "safe_emit_event", AsyncMock())
    recorded = []
    monkeypatch.setattr("backend.utils.self_counters.record_turn_counts", lambda counts, *a, **k: recorded.append(dict(counts)))
    check = AsyncMock(return_value=outcome or ("Looked.", {"errors": ["e"], "views": []}))
    monkeypatch.setattr(page_look, "check", check)
    seen = {"observations": [], "counts": recorded, "check": check}

    async def fake_native_run(**kwargs):
        seen["tools"] = [t["name"] for t in kwargs["tools"]]
        for _ in range(calls):
            seen["observations"].append(await kwargs["act"]({"tool_action": "check_my_page", "args": {}}))
        return {"final_answer": "done", "attempts": [], "show_work": False}

    monkeypatch.setattr(aw.native_loop, "run", fake_native_run)
    base = _state("check the page", username="jack")
    await aw.tool_agent_node({**base, "messages": messages if messages is not None else history()})
    return seen


def _checked(seen):
    return {k: v for counts in seen["counts"] for k, v in counts.items() if k.startswith("page_check")}


@run_async
async def test_the_agent_is_offered_the_tool_and_looks_once_a_turn(monkeypatch):
    seen = await _drive(monkeypatch, calls=2)
    assert "check_my_page" in seen["tools"]
    assert seen["observations"][0] == "Looked." and seen["observations"][1].startswith("ERROR: you already looked")
    seen["check"].assert_awaited_once()
    endpoint, source, title, llm = seen["check"].await_args.args
    assert (endpoint, title) == ("wss://browser.test", "Spend by month") and source == page_check.newest_page(history()) and llm is aw.lite_llm
    assert _checked(seen) == {"page_checked": 1, "page_check_problem": 1}


@run_async
async def test_a_clean_page_and_a_failed_look_are_counted_apart(monkeypatch):
    clean = await _drive(monkeypatch, outcome=("Looked.", {"errors": [], "views": [{"over": 0}]}))
    assert _checked(clean) == {"page_checked": 1}
    failed = await _drive(monkeypatch, outcome=(page_look.FAILED, {}))
    assert _checked(failed) == {"page_check_failed": 1} and failed["observations"][0] == page_look.FAILED


@run_async
async def test_with_no_page_the_tool_is_not_offered_and_refuses_if_called(monkeypatch):
    seen = await _drive(monkeypatch, messages=[HumanMessage(content="check the page")])
    assert "check_my_page" not in seen["tools"]
    assert seen["observations"][0].startswith("ERROR: there is no page of yours")
    seen["check"].assert_not_awaited()


# ---- the rest of the wiring ----------------------------------------------------------------------------------------------------------------

def test_the_tool_is_described_counted_marked_untrusted_and_shown_in_the_trace():
    assert native_tools.REGISTRY["check_my_page"]["properties"] == {} and "sealed browser" in native_tools.NATIVE_DESCRIPTIONS["check_my_page"]
    assert "check_my_page" in aw._UNTRUSTED_CONTENT_TOOLS and "check_my_page" in aw._THIRD_PARTY_TEXT_TOOLS
    assert {"page_checked", "page_check_problem", "page_check_failed"} <= set(self_counters.KEYS)
    assert "check_my_page: 'browser'" in (ROOT / "local" / "src" / "components" / "stepKinds.ts").read_text(encoding="utf-8")
    assert "check_my_page: 'Looked at the page it wrote'" in (ROOT / "local" / "src" / "components" / "traceFacts.ts").read_text(encoding="utf-8")


def test_sonic_says_it_can_do_this():
    entry = next(e for e in sonic_changelog.CHANGELOG if e["id"] == "pages_beside_chat")
    assert "check it" in entry["line"] and len(entry["line"]) <= 260
    assert "backend/services/page_look.py::async def check" in entry["requires"]
