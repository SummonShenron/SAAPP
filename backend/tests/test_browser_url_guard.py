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

def started(monkeypatch, guard, route_fails=False, switch=None, ws_hook=True, ws_fails=False):
    context = MagicMock()
    context.add_init_script = AsyncMock()
    context.new_page = AsyncMock(return_value=fake_page())
    context.new_cdp_session = AsyncMock(side_effect=RuntimeError("no live view"))
    context.route = AsyncMock(side_effect=RuntimeError("not supported") if route_fails else None)
    context.route_web_socket = AsyncMock(side_effect=RuntimeError("not supported") if ws_fails else None)
    context.close = AsyncMock()
    if not ws_hook:
        del context.route_web_socket          # an older Playwright has no hook for WebSockets
    browser = MagicMock()
    browser.new_context = AsyncMock(return_value=context)
    browser.close = AsyncMock()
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
    return session, context, browser


def test_the_request_guard_is_installed_for_every_request_before_the_first_page_opens(monkeypatch):
    session, context, browser = started(monkeypatch, make_guard())
    context.route.assert_awaited_once()
    assert context.route.call_args.args[0] == "**/*" and context.route.call_args.args[1] == session._guard_request
    assert session.page is not None


def test_a_websocket_is_guarded_too_and_service_workers_are_blocked_so_neither_goes_round_the_guard(monkeypatch):
    session, context, browser = started(monkeypatch, make_guard())
    context.route_web_socket.assert_awaited_once()
    assert context.route_web_socket.call_args.args == ("**/*", session._guard_websocket)
    browser.new_context.assert_awaited_once_with(service_workers="block")


def test_without_the_guard_the_context_is_made_as_before(monkeypatch):
    for switch, guard in (("off", make_guard()), (None, None)):
        session, context, browser = started(monkeypatch, guard, switch=switch)
        context.route.assert_not_awaited()
        context.route_web_socket.assert_not_awaited()
        browser.new_context.assert_awaited_once_with()


@pytest.mark.parametrize("failing", [{"route_fails": True}, {"ws_fails": True}, {"ws_hook": False}], ids=["request route", "websocket route", "no websocket hook in this Playwright"])
def test_a_browser_that_cannot_be_guarded_is_not_started_and_is_closed(monkeypatch, failing):
    """Fails closed: handing out a usable page that can reach private addresses unchecked is worse than no browser."""
    holder = {}
    try:
        started(monkeypatch, make_guard(), **failing)
    except RuntimeError as error:
        assert "not started" in str(error)
        holder["raised"] = True
    assert holder.get("raised")


def test_the_session_is_torn_down_when_the_guard_cannot_be_installed_and_can_start_again(monkeypatch):
    context = MagicMock()
    context.add_init_script, context.close = AsyncMock(), AsyncMock()
    context.route = AsyncMock(side_effect=RuntimeError("not supported"))
    browser = MagicMock()
    browser.new_context, browser.close = AsyncMock(return_value=context), AsyncMock()
    driver = SimpleNamespace(chromium=SimpleNamespace(connect_over_cdp=AsyncMock(return_value=browser)), stop=AsyncMock())
    handle = MagicMock()
    handle.start = AsyncMock(return_value=driver)
    monkeypatch.setattr(bt, "async_playwright", lambda: handle)
    monkeypatch.delenv("BROWSER_REQUEST_GUARD", raising=False)
    session = bt.BrowserSession("wss://x", url_guard=make_guard())
    with pytest.raises(RuntimeError):
        run(session._ensure_started())
    context.close.assert_awaited_once()
    browser.close.assert_awaited_once()
    driver.stop.assert_awaited_once()
    assert session.page is None and session._context is None and session._browser is None and session._playwright is None
    result = run(bt.browser_navigate(session, "https://example.com"))
    assert result.startswith("ERROR: could not load https://example.com: the browser could not be made safe")


# ---- a WebSocket handshake ---------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_a_websocket_to_a_private_address_is_closed_and_a_public_one_connects():
    session = bt.BrowserSession("wss://x", url_guard=make_guard())
    refused = SimpleNamespace(url="ws://169.254.169.254/socket", close=AsyncMock(), connect_to_server=MagicMock())
    run(session._guard_websocket(refused))
    refused.close.assert_awaited_once()
    refused.connect_to_server.assert_not_called()
    assert session.blocked_requests == 1
    allowed = SimpleNamespace(url="wss://live.example.com/socket", close=AsyncMock(), connect_to_server=MagicMock())
    run(session._guard_websocket(allowed))
    allowed.connect_to_server.assert_called_once()
    allowed.close.assert_not_awaited()
    assert session.blocked_requests == 1
    gone = SimpleNamespace(url="ws://localhost/x", close=AsyncMock(side_effect=RuntimeError("page closed")), connect_to_server=MagicMock())
    run(session._guard_websocket(gone))          # must not raise


# ---- a host's answer is not trusted for ever ----------------------------------------------------------------------------------------------------------------------------------

def test_a_hosts_answer_is_asked_again_after_it_expires(monkeypatch):
    calls, verdicts = [], {}
    guard = make_guard(calls)
    now = {"t": 1000.0}
    monkeypatch.setattr(bt.time, "monotonic", lambda: now["t"])
    run(bt.request_refusal("https://example.com/a", guard, verdicts))
    now["t"] += bt.VERDICT_TTL_SECONDS - 1
    run(bt.request_refusal("https://example.com/b", guard, verdicts))
    assert len(calls) == 1, "still fresh"
    now["t"] += 2
    run(bt.request_refusal("https://example.com/c", guard, verdicts))
    assert len(calls) == 2, "asked again once it expired, so a name that now points somewhere private is caught"


# ---- a malformed address --------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_a_malformed_address_is_an_error_result_not_an_exception():
    page = fake_page()
    session = session_on(page, make_guard())
    result = run(bt.browser_navigate(session, "http://["))
    assert result == "ERROR: could not load it: that is not a valid web address."
    page.goto.assert_not_awaited()
    assert run(bt.request_refusal("http://[", make_guard(), {})) is not None, "and the per-request check refuses it too"


# ---- one lookup per host at a time ---------------------------------------------------------------------------------------------------------------------------------------------------------

def test_a_burst_of_requests_to_one_new_host_shares_one_lookup_and_other_hosts_are_looked_up_separately():
    import threading
    import time as real_time

    calls, lock = [], threading.Lock()

    def slow_guard(url):
        with lock:
            calls.append(url)
        real_time.sleep(0.05)          # long enough for the others to arrive while this one is still being looked up
        return None

    async def burst():
        verdicts = {}
        same = [bt.request_refusal(f"https://cdn.example.com/asset{i}.js", slow_guard, verdicts) for i in range(12)]
        other = [bt.request_refusal("https://api.example.org/x", slow_guard, verdicts)]
        return await asyncio.gather(*same, *other)

    answers = run(burst())
    assert answers == [None] * 13
    assert sorted(calls) == ["https://api.example.org/", "https://cdn.example.com/"], "one lookup for each host, not one for each request"


def test_a_lookup_that_fails_is_not_remembered_and_every_request_waiting_on_it_is_refused():
    state = {"fail": True, "calls": 0}

    def flaky(url):
        state["calls"] += 1
        if state["fail"]:
            raise RuntimeError("dns down")
        return None

    async def go():
        verdicts = {}
        first = await asyncio.gather(*[bt.request_refusal("https://example.com/a", flaky, verdicts) for _ in range(3)])
        state["fail"] = False
        second = await bt.request_refusal("https://example.com/a", flaky, verdicts)
        return first, second

    first, second = run(go())
    assert first == ["the address could not be checked"] * 3
    assert second is None and state["calls"] == 2, "asked again after the failure instead of remembering it"
