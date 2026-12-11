"""How long a look's step waits for its element (runner/src/saapp_runner/browser.py _find_element). A fake page stands in for the browser, so these need no Chrome or Edge."""
import time

from saapp_runner import browser

NOT_THERE = {"result": {"value": {"ok": False, "why": "nothing visible on the page matches it"}}}
BAD_SELECTOR = {"result": {"value": {"ok": False, "why": "that selector is not valid CSS"}}}
THERE = {"result": {"value": {"ok": True, "x": 10, "y": 20}}}


class FakePage:
    def __init__(self, answers):
        self.answers, self.calls, self.loaded, self.navigating = list(answers), 0, False, False

    def call(self, method, params=None, timeout=10.0, cancel=None):
        self.calls += 1
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]

    def pump(self, seconds, cancel=None, until=None):
        time.sleep(min(seconds, 0.05))              # time passes without really waiting the whole of it


def test_an_element_that_is_not_there_yet_is_looked_for_again_until_it_appears(monkeypatch):
    monkeypatch.setattr(browser, "FIND_WAIT_SECONDS", 5.0)
    page = FakePage([NOT_THERE, NOT_THERE, THERE])
    found = browser._find_element(page, {"find": "Come in"}, float("inf"), None)
    assert found["ok"] and page.calls == 3


def test_an_element_that_never_appears_is_given_up_on_after_the_wait_and_says_it_is_not_there(monkeypatch):
    monkeypatch.setattr(browser, "FIND_WAIT_SECONDS", 0.5)
    page = FakePage([NOT_THERE])
    started = time.monotonic()
    found = browser._find_element(page, {"find": "Nothing"}, float("inf"), None)
    assert not found["ok"] and "nothing visible" in found["why"]
    assert 0.4 <= time.monotonic() - started < 3 and page.calls > 1


def test_a_bad_selector_is_final_at_once_not_waited_for(monkeypatch):
    monkeypatch.setattr(browser, "FIND_WAIT_SECONDS", 20.0)
    page = FakePage([BAD_SELECTOR])
    started = time.monotonic()
    found = browser._find_element(page, {"selector": "div["}, float("inf"), None)
    assert not found["ok"] and page.calls == 1 and time.monotonic() - started < 2


def test_the_wait_never_runs_past_the_looks_own_deadline_when_steps_are_done_in_turn(monkeypatch):
    monkeypatch.setattr(browser, "FIND_WAIT_SECONDS", 20.0)
    page = FakePage([NOT_THERE])
    started = time.monotonic()
    done = browser._do_steps(page, [{"do": "click", "find": "Nothing"}], started + 5.0, None)       # 3 s are kept back for reading the page, so about 2 s may be spent waiting
    assert not done[0]["ok"] and "nothing visible" in done[0]["note"]
    assert time.monotonic() - started < 4
