"""Headless-browser actions for tool_agent_node's tool loop, backed by browserless.io over CDP
(no local Chromium/Firefox/WebKit binaries — see requirements.txt for why that matters on Render).

Every public function here returns a plain string and never raises: failures come back as
"ERROR: ..." strings, matching _read_file/_search_code's convention in agent_workflow.py so
the tool loop's existing retry-nudge tracking (_is_empty_observation, unretried_inconclusive_tools)
picks up a failed/hung browser step exactly like a failed GitHub call, with no new plumbing.

BrowserSession is deliberately dumb: one CDP connection, one context, one page, reused across
every browser_* action within a single tool_agent_node call and closed exactly once when that
call's tool loop ends (see agent_workflow.py's finally block around the tool loop). It cannot be
checkpointed between turns: the next turn that needs a page connects a fresh session.
"""
import asyncio
import base64
import logging
import os
import re
import time
from typing import Any, Awaitable, Callable, Dict, Optional, Tuple
from urllib.parse import urlsplit, urlunsplit

from langchain_core.messages import HumanMessage

from backend.components.constraints import BROWSER_SCREENSHOT_DESCRIBE_PROMPT

logger = logging.getLogger("SASS Logger")


def async_playwright():
    """playwright's async_playwright, imported when a browser session first starts: the package costs the server about 8 MB and most turns never open a browser
    (backend/utils/server_memory.py). The name is kept so it can be replaced in tests."""
    from playwright.async_api import async_playwright as _async_playwright

    return _async_playwright()

BROWSER_ACTION_TIMEOUT_MS_DEFAULT = 20_000
_BROWSER_TEXT_CHAR_CAP = 6000

# Harmless on any site that isn't ours (nothing else reads these keys) — see
# backend/auth/isolation_auth.py's guest bypass and local/src/api.ts's getEffectivePrincipal().
# Added unconditionally rather than conditioned on the target origin, per design.
GUEST_SEED_INIT_SCRIPT = """
window.localStorage.setItem('principal', 'guest');
window.localStorage.setItem('guest_token', 'guest-sandbox-token');
"""


def public_only(url: str) -> Optional[str]:
    """None if the browser may load this address, else why not: only http(s) to a host whose every address is public (url_reader.check_url_allowed, the rule read_url and the Browser pane already use).
    Imported when used: url_reader imports this module."""
    from backend.services.url_reader import check_url_allowed

    return check_url_allowed(url)


# What the guard does NOT cover (so nobody assumes it does): it checks an address the way the SERVER resolves it, while the browser (on browserless.io's network) resolves it on its own, so a name that
# changes its answer between the two (DNS rebinding, split-horizon DNS) is not caught; and a redirect the browser follows on its own is not shown to the route handler again (Playwright routes only the
# first URL), so a subresource that redirects to a private address is not stopped, only a page that ENDS on one (browser_navigate parks it). Closing both needs egress rules on the browser's network.
VERDICT_TTL_SECONDS = 60.0          # a host's answer is trusted this long, so a name that later points somewhere private is asked again
_NO_NETWORK_SCHEMES = ("data", "blob", "about")          # these make no network request (about:blank is where a refused page is parked)
_NETWORK_SCHEMES = {"http": "http", "https": "https", "ws": "http", "wss": "https"}          # a websocket is checked as the web address it opens


async def request_refusal(url: str, guard: Callable[[str], Optional[str]], verdicts: Dict[Tuple[str, str], Any]) -> Optional[str]:
    """Why the browser may not make this request (None: it may). The page's own requests count as much as the address the model typed: a redirect, an iframe, a script or an image can name an address the model never
    did. The check resolves the host name (blocking), so it runs in a worker thread, and a host's answer is kept for VERDICT_TTL_SECONDS so a page with 80 requests to one site is checked once. Never raises."""
    try:
        parts = urlsplit(str(url or ""))
        scheme = (parts.scheme or "").lower()
        if scheme in _NO_NETWORK_SCHEMES:
            return None
        if scheme not in _NETWORK_SCHEMES:
            return f"only http(s) addresses can be loaded, not '{scheme or 'none'}'"
        if not parts.netloc:
            return "no host in the address"
        key = (_NETWORK_SCHEMES[scheme], parts.netloc.lower())
        known = verdicts.get(key)
        if isinstance(known, asyncio.Future):
            return await asyncio.shield(known)          # another request to this host is already being looked up: wait for that answer instead of starting a second lookup
        if known is None or time.monotonic() - known[0] > VERDICT_TTL_SECONDS:
            lookup = asyncio.ensure_future(asyncio.to_thread(guard, urlunsplit((key[0], parts.netloc, "/", "", ""))))
            verdicts[key] = lookup
            try:
                verdict = await asyncio.shield(lookup)
            except BaseException:
                if verdicts.get(key) is lookup:
                    del verdicts[key]          # a failed lookup is not remembered
                raise
            verdicts[key] = (time.monotonic(), verdict)
            return verdict
        return known[1]
    except Exception:
        return "the address could not be checked"


class BrowserSession:
    """One CDP connection, one context, one page — lazily created on first use, reused after
    that. Not safe for concurrent use from multiple tasks at once; the tool loop (native_loop.py)
    runs the page tools one at a time, in order, so this is never an issue in practice."""

    def __init__(self, ws_endpoint: str, action_timeout_ms: int = BROWSER_ACTION_TIMEOUT_MS_DEFAULT, url_guard: Optional[Callable[[str], Optional[str]]] = public_only):
        self.ws_endpoint = ws_endpoint
        self.url_guard = url_guard          # decides which addresses this browser may load; None only in tests that stand in for the network
        self._verdicts: Dict[Tuple[str, str], Any] = {}          # a host's (checked at, answer), or the lookup in flight for it
        self.blocked_requests = 0
        self.action_timeout_ms = action_timeout_ms
        self._playwright = None
        self._browser = None
        self._context = None
        self.page = None
        self.live_url: str | None = None
        self._live_url_announced = False

    async def _ensure_started(self) -> None:
        if self.page is not None:
            return

        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.connect_over_cdp(self.ws_endpoint)
        guarded = self.url_guard is not None and os.getenv("BROWSER_REQUEST_GUARD", "").strip().lower() not in ("0", "off", "false", "no")
        # A page's service worker makes requests the route handler never sees (older Playwright versions allow them by default), so with the guard on there are none.
        self._context = await (self._browser.new_context(service_workers="block") if guarded else self._browser.new_context())
        await self._context.add_init_script(GUEST_SEED_INIT_SCRIPT)
        if guarded:
            try:
                await self._context.route("**/*", self._guard_request)          # every request the pages make, subresources and iframes included
                route_web_socket = getattr(self._context, "route_web_socket", None)          # a WebSocket handshake is not a routed request: it has its own hook (Playwright 1.48+, the minimum in requirements.txt)
                if route_web_socket is None:
                    raise RuntimeError("this Playwright cannot guard WebSockets")
                await route_web_socket("**/*", self._guard_websocket)
            except Exception:
                # Fails closed: a browser whose pages could reach private addresses unchecked is not handed out (BROWSER_REQUEST_GUARD=off is the explicit way to run without the guard).
                logger.error("[browser_tool] could not install the request guard; the browser session was not started.")
                await self.close()
                self._playwright = self._browser = self._context = self.page = None
                raise RuntimeError("the browser could not be made safe to use, so it was not started")
        self.page = await self._context.new_page()
        self.page.set_default_timeout(self.action_timeout_ms)
        await self._mint_live_url()

    async def _guard_request(self, route, request) -> None:
        """Lets a request through only when its address may be loaded; anything else is cancelled before it leaves the browser (fails closed: an address that cannot be checked is refused)."""
        refusal = await request_refusal(getattr(request, "url", ""), self.url_guard, self._verdicts)
        try:
            if refusal:
                self.blocked_requests += 1
                await route.abort("blockedbyclient")
            else:
                await route.continue_()
        except Exception:
            pass          # the page closed, or the request was already handled

    async def _guard_websocket(self, ws) -> None:
        """A page's WebSocket is opened only for an address that may be loaded; otherwise the handshake is closed before it reaches the server. Allowed ones connect through unchanged."""
        refusal = await request_refusal(getattr(ws, "url", ""), self.url_guard, self._verdicts)
        try:
            if refusal:
                self.blocked_requests += 1
                await ws.close(code=1008, reason="blocked")
            else:
                ws.connect_to_server()
        except Exception:
            pass          # the page closed

    async def _mint_live_url(self) -> None:
        """Best-effort: browserless.io's LiveURL feature returns a shareable link to watch this
        exact session in real time. interactable=False is deliberate, not the default — the
        model is actively driving this same page at the same time, so an interactive embed
        would let a human and the AI fight over control of one session; view-only just lets
        someone watch. Not every plan/token has LiveURL enabled, so a failure here is silent —
        the browser tool works fine either way, it just has nothing to offer a human to watch by."""
        try:
            cdp = await self._context.new_cdp_session(self.page)
            result = await cdp.send("Browserless.liveURL", {"interactable": False})
            self.live_url = result.get("liveURL")
        except Exception:
            logger.info("[browser_tool] LiveURL not available for this session — continuing without it.")
            self.live_url = None

    def pop_live_url_announcement(self) -> str:
        """A one-time human-readable line pointing at the live view — returned once (right
        after the first successful navigate) and empty forever after, so it doesn't clutter
        every subsequent observation this turn."""
        if self.live_url and not self._live_url_announced:
            self._live_url_announced = True
            return f"(You can watch this browser session live: {self.live_url})\n"
        return ""

    async def close(self) -> None:
        """Best-effort — each step is guarded so one failure doesn't skip the rest."""
        if self._context is not None:
            try:
                await self._context.close()
            except Exception:
                logger.exception("[browser_tool] failed to close browser context cleanly.")
        if self._browser is not None:
            try:
                await self._browser.close()
            except Exception:
                logger.exception("[browser_tool] failed to close browser connection cleanly.")
        if self._playwright is not None:
            try:
                await self._playwright.stop()
            except Exception:
                logger.exception("[browser_tool] failed to stop the Playwright driver cleanly.")


def _with_scheme(url: str) -> str:
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url):
        return f"https://{url}"
    return url


async def browser_navigate(session: BrowserSession, url: str | None) -> str:
    if not url:
        return "ERROR: no url given"
    from playwright.async_api import TimeoutError as PlaywrightTimeoutError

    target = _with_scheme(url)
    if session.url_guard is not None:
        # Before anything is contacted: the same rule read_url and the Browser pane use (a private, loopback or metadata address, or anything but http(s), is refused).
        try:
            scheme = urlsplit(target).scheme.lower()
        except ValueError:          # a malformed address such as "http://[" cannot even be read
            return "ERROR: could not load it: that is not a valid web address."
        why = "only http(s) addresses can be loaded" if scheme not in ("http", "https") else await request_refusal(target, session.url_guard, session._verdicts)
        if why:
            return f"ERROR: could not load it: {why}. Say so; do not try to reach it another way."
    blocked_before = session.blocked_requests
    try:
        await session._ensure_started()
        response = await session.page.goto(
            target, wait_until="domcontentloaded", timeout=session.action_timeout_ms
        )
        if session.url_guard is not None:
            landed = await request_refusal(session.page.url, session.url_guard, session._verdicts)
            if landed:          # a redirect led somewhere that may not be loaded (the request guard normally cancels it first): park the page and say so
                try:
                    await session.page.goto("about:blank")
                except Exception:
                    pass
                return f"ERROR: could not load it: the page ended at an address that may not be loaded ({landed}). Say so; do not try to reach it another way."
        title = await session.page.title()
        status = response.status if response is not None else "unknown"
        return f"Navigated to {session.page.url} (status {status}). Page title: '{title}'"
    except PlaywrightTimeoutError:
        return f"ERROR: timed out loading {url}"
    except Exception as e:
        if session.blocked_requests > blocked_before:
            return "ERROR: could not load it: the page tried to go to an address that is not a public website, so it was stopped. Say so; do not try to reach it another way."
        return f"ERROR: could not load {url}: {e}"


async def browser_read_text(session: BrowserSession, max_chars: int = _BROWSER_TEXT_CHAR_CAP) -> str:
    if session.page is None:
        return "ERROR: no page loaded yet — use browser_navigate first"
    try:
        text = await session.page.inner_text("body")
        collapsed = re.sub(r"\s+", " ", text).strip()
        snippet = collapsed[:max_chars] + (
            "\n... [truncated]" if len(collapsed) > max_chars else ""
        )
        return f"URL: {session.page.url}\n{snippet}"
    except Exception as e:
        return f"ERROR: could not read page text: {e}"


async def _locate(page, text: str):
    """A model can only ever see rendered text (from browser_read_text), never a DOM/selector —
    so it can only reasonably supply visible text/labels. Tries the common ways a user would
    identify something by eye, falls through to the next if the first finds nothing."""
    for locator_fn in (
        lambda: page.get_by_role("button", name=text, exact=False),
        lambda: page.get_by_role("link", name=text, exact=False),
        lambda: page.get_by_label(text, exact=False),
        lambda: page.get_by_placeholder(text, exact=False),
        lambda: page.get_by_text(text, exact=False),
    ):
        locator = locator_fn()
        if await locator.count() > 0:
            return locator.first
    return None


async def browser_click(session: BrowserSession, target: str | None) -> str:
    if session.page is None:
        return "ERROR: no page loaded yet — use browser_navigate first"
    if not target:
        return "ERROR: no target text given"
    try:
        locator = await _locate(session.page, target)
        if locator is None:
            return f"ERROR: could not find anything matching '{target}' to click"
        await locator.click(timeout=session.action_timeout_ms)
        await session.page.wait_for_load_state("domcontentloaded", timeout=session.action_timeout_ms)
        title = await session.page.title()
        return f"Clicked '{target}'. Now at {session.page.url} — page title: '{title}'"
    except Exception as e:
        return f"ERROR: could not click '{target}': {e}"


async def browser_type(session: BrowserSession, label: str | None, value: str | None, submit: bool = False) -> str:
    if session.page is None:
        return "ERROR: no page loaded yet — use browser_navigate first"
    if not label or value is None:
        return "ERROR: both label and value are required"
    try:
        locator = await _locate(session.page, label)
        if locator is None:
            return f"ERROR: could not find an input matching '{label}'"
        await locator.fill(value, timeout=session.action_timeout_ms)
        if submit:
            await locator.press("Enter")
            await session.page.wait_for_load_state("domcontentloaded", timeout=session.action_timeout_ms)
        return f"Typed into '{label}'" + (f" and submitted — now at {session.page.url}" if submit else ".")
    except Exception as e:
        return f"ERROR: could not type into '{label}': {e}"


async def browser_screenshot(session: BrowserSession, llm) -> str:
    if session.page is None:
        return "ERROR: no page loaded yet — use browser_navigate first"
    try:
        png_bytes = await session.page.screenshot(type="png")
        b64 = base64.b64encode(png_bytes).decode("ascii")
        response = await llm.ainvoke([
            HumanMessage(content=[
                {"type": "text", "text": BROWSER_SCREENSHOT_DESCRIBE_PROMPT},
                {"type": "image_url", "image_url": f"data:image/png;base64,{b64}"},
            ])
        ])
        description = response.content if hasattr(response, "content") else str(response)
        return f"URL: {session.page.url}\n{description}"
    except Exception as e:
        return f"ERROR: could not capture/describe screenshot: {e}"
