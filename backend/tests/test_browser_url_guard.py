"""The browser a tool turn drives may load only public web addresses (backend/services/browser_tool.py).

The hole (architecture audit, 2026-12-17): `read_url` and the Browser pane refuse a private, loopback or metadata address (url_reader.check_url_allowed), but `browser_navigate` went straight to `page.goto`, and the
dispatcher's robots check deliberately steps aside for an address the other checks refuse. So the model could be steered to `http://169.254.169.254/...`, to `file://` or to a page that redirects or embeds one.
Three layers now: refused before anything is contacted, every request the pages make is checked (redirects and iframes included), and where the page ends is checked again. No network: the address rule is a stand-in.
"""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from urllib.parse import urlsplit

import pytest

from backend.services import browser_tool as bt
from backend.services import url_reader

PRIVATE_HOSTS = {"169.254.169.254", "localhost", "127.0.0.1", "10.0.0.5", "internal.test"}
WHY = "that address is not a public website, so it can't be read"


def make_guard(calls=None):
    def guard(url):
        if calls is not None:
            calls.append(url)
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https"):
            return "only http(s) URLs can be read"
        return WHY if parts.hostname in PRIVATE_HOSTS else None

    return guard


def fake_page(url="https://example.com/"):
    page = MagicMock()
    page.url = url
    page.goto = AsyncMock(return_value=SimpleNamespace(status=200))
    page.title = AsyncMock(return_value="Example")
    return page


def session_on(page, guard):
    session = bt.BrowserSession("wss://fake-endpoint", url_guard=guard)
    session._ensure_started = AsyncMock()
    session.page = page
    return session


def run(coro):
    return asyncio.run(coro)


# ---- the address rule, per request -----------------------------------------------------------------------------------------------------------------------------------------------

def test_the_default_rule_is_the_one_read_url_uses(monkeypatch):
    asked = []
    monkeypatch.setattr(url_reader, "check_url_allowed", lambda url: asked.append(url) or "refused")
    assert bt.public_only("http://x.test/") == "refused" and asked == ["http://x.test/"]
    assert bt.BrowserSession("wss://x").url_guard is bt.public_only, "secure unless a test says otherwise"


def test_a_request_is_refused_for_a_private_host_and_for_any_scheme_but_http_and_the_no_network_ones():
    verdicts = {}
    refusal = lambda url: run(bt.request_refusal(url, make_guard(), verdicts))
    assert refusal("https://example.com/a?b=1") is None and refusal("http://93.184.216.34:8080/x") is None
    for url in ("http://169.254.169.254/latest/meta-data/", "http://localhost:3000/", "https://internal.test/", "http://127.0.0.1/"):
        assert refusal(url) == WHY, url
    for url in ("file:///etc/passwd", "ftp://example.com/x", "chrome://settings", "view-source:https://example.com", "javascript:alert(1)", "gopher://example.com"):
        assert "only http(s)" in refusal(url), url
    for url in ("about:blank", "data:text/html,<p>hi</p>", "blob:https://example.com/1234"):
        assert refusal(url) is None, url
    assert "no host" in refusal("https://") and refusal("") is not None


def test_a_websocket_is_checked_as_the_web_address_it_opens_and_a_hosts_answer_is_asked_once():
    calls, verdicts = [], {}
    guard = make_guard(calls)
    assert run(bt.request_refusal("wss://live.example.com/socket", guard, verdicts)) is None and calls == ["https://live.example.com/"]
    assert run(bt.request_refusal("ws://internal.test/socket", guard, verdicts)) == WHY and calls[-1] == "http://internal.test/"
    for path in ("a.js", "b.css", "c.png", "d.json"):
        run(bt.request_refusal(f"https://cdn.example.com/{path}", guard, verdicts))
    assert calls.count("https://cdn.example.com/") == 1, "a page with many requests to one host resolves it once"
    run(bt.request_refusal("https://cdn.example.com:8443/x", guard, verdicts))
    assert calls.count("https://cdn.example.com:8443/") == 1, "another port is another address"


def test_a_rule_that_fails_means_the_address_is_refused_not_allowed():
    def broken(url):
        raise RuntimeError("dns down")

    assert run(bt.request_refusal("https://example.com/", broken, {})) == "the address could not be checked"


# ---- every request the page makes ---------------------------------------------------------------------------------------------------------------------------------------------------

def routed(url, guard):
    session = bt.BrowserSession("wss://x", url_guard=guard)
    route = SimpleNamespace(abort=AsyncMock(), continue_=AsyncMock())
    run(session._guard_request(route, SimpleNamespace(url=url)))
    return session, route


def test_a_request_to_a_private_address_is_cancelled_and_a_public_one_goes_through():
    session, route = routed("http://169.254.169.254/latest/meta-data/", make_guard())
    route.abort.assert_awaited_once_with("blockedbyclient")
    route.continue_.assert_not_awaited()
    assert session.blocked_requests == 1
    session, route = routed("https://example.com/app.js", make_guard())
    route.continue_.assert_awaited_once()
    route.abort.assert_not_awaited()
    assert session.blocked_requests == 0


def test_a_request_that_cannot_be_checked_is_cancelled_and_a_route_that_fails_does_not_raise():
    def broken(url):
        raise RuntimeError("dns down")

    _, route = routed("https://example.com/", broken)
    route.abort.assert_awaited_once()
    session = bt.BrowserSession("wss://x", url_guard=make_guard())
    gone = SimpleNamespace(abort=AsyncMock(side_effect=RuntimeError("page closed")), continue_=AsyncMock(side_effect=RuntimeError("page closed")))
    run(session._guard_request(gone, SimpleNamespace(url="http://localhost/")))
    run(session._guard_request(gone, SimpleNamespace(url="https://example.com/")))


# ---- browser_navigate ------------------------------------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("url", ["http://169.254.169.254/latest/meta-data/", "localhost:8080/admin", "http://10.0.0.5/", "file:///etc/passwd", "ftp://example.com/x", "data://text/html,hi", "about://blank", "blob://abc"])
def test_navigating_to_a_private_or_non_web_address_is_refused_before_anything_is_contacted(url):
    page = fake_page()
    session = session_on(page, make_guard())
    result = run(bt.browser_navigate(session, url))
    assert result.startswith("ERROR: could not load it:") and "do not try to reach it another way" in result
    page.goto.assert_not_awaited()
    session._ensure_started.assert_not_awaited()          # no browser session was spent on it


def test_a_public_address_still_loads_and_the_page_is_left_where_it_landed():
    page = fake_page("https://example.com/docs")
    result = run(bt.browser_navigate(session_on(page, make_guard()), "example.com/docs"))
    assert result == "Navigated to https://example.com/docs (status 200). Page title: 'Example'"
    page.goto.assert_awaited_once()


def test_a_page_that_ends_at_a_private_address_is_parked_and_reported_not_returned():
    page = fake_page("http://169.254.169.254/latest/meta-data/")          # the redirect got through (the request guard failed to install, say)
    result = run(bt.browser_navigate(session_on(page, make_guard()), "https://redirector.example.com/go"))
    assert result.startswith("ERROR: could not load it: the page ended at an address that may not be loaded")
    assert [c.args[0] for c in page.goto.await_args_list] == ["https://redirector.example.com/go", "about:blank"]
    page.title.assert_not_awaited()


def test_a_navigation_the_request_guard_cancelled_is_reported_as_a_stop_not_as_a_network_error():
    page = fake_page()
    session = session_on(page, make_guard())

    async def cancelled(*args, **kwargs):
        session.blocked_requests += 1          # what _guard_request does when the page redirects to a private address
        raise RuntimeError("net::ERR_BLOCKED_BY_CLIENT")

    page.goto = AsyncMock(side_effect=cancelled)
    result = run(bt.browser_navigate(session, "https://redirector.example.com/go"))
    assert "an address that is not a public website, so it was stopped" in result and "ERR_BLOCKED" not in result
    broken = fake_page()
    broken.goto = AsyncMock(side_effect=RuntimeError("net::ERR_NAME_NOT_RESOLVED"))
    assert "ERR_NAME_NOT_RESOLVED" in run(bt.browser_navigate(session_on(broken, make_guard()), "https://nowhere.example.com/")), "other failures are reported as before"


# ---- the guard is installed when the session starts ----------------------------------------------------------------------------------------------------------------------------

def started(monkeypatch, guard, route_fails=False, switch=None):
    context = MagicMock()
    context.add_init_script = AsyncMock()
    context.new_page = AsyncMock(return_value=fake_page())
    context.new_cdp_session = AsyncMock(side_effect=RuntimeError("no live view"))
    context.route = AsyncMock(side_effect=RuntimeError("not supported") if route_fails else None)
    browser = MagicMock()
    browser.new_context = AsyncMock(return_value=context)
    driver = SimpleNamespace(chromium=SimpleNamespace(connect_over_cdp=AsyncMock(return_value=browser)), stop=AsyncMock())
    handle = MagicMock()
    handle.start = AsyncMock(return_value=driver)
    monkeypatch.setattr(bt, "async_playwright", lambda: handle)
    if switch is None:
        monkeypatch.delenv("BROWSER_REQUEST_GUARD", raising=False)
    else:
        monkeypatch.setenv("BROWSER_REQUEST_GUARD", switch)
    session = bt.BrowserSession("wss://x", url_guard=guard)
    run(session._ensure_started())
    return session, context


def test_the_request_guard_is_installed_for_every_request_before_the_first_page_opens(monkeypatch):
    session, context = started(monkeypatch, make_guard())
    context.route.assert_awaited_once()
    assert context.route.call_args.args[0] == "**/*" and context.route.call_args.args[1] == session._guard_request
    assert session.page is not None


def test_it_is_not_installed_when_switched_off_or_there_is_no_rule_and_a_browser_that_refuses_it_still_starts(monkeypatch):
    for switch in ("off", "0", "false", "no"):
        _, context = started(monkeypatch, make_guard(), switch=switch)
        context.route.assert_not_awaited()
    _, context = started(monkeypatch, None)
    context.route.assert_not_awaited()
    session, _ = started(monkeypatch, make_guard(), route_fails=True)
    assert session.page is not None, "the session comes up; the address is still checked before and after loading"
