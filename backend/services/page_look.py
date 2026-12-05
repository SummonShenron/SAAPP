"""Renders a page Sonic wrote in the hosted browser, sealed off from the internet, and says what happened (backend/utils/page_check.py holds the rules and the words). A browser session of its own: the one the
browser_* tools drive carries a sign-in seed and a live view, and has the internet.

Never raises: a failure comes back as an "ERROR: ..." string. Only the kind of failure is logged, never the page or the browser's own message.
"""
import asyncio
import base64
import logging
from typing import Any, Dict, Tuple

from langchain_core.messages import HumanMessage

from backend.components.constraints import PAGE_SCREENSHOT_DESCRIBE_PROMPT
from backend.services.browser_tool import async_playwright
from backend.utils import page_check

logger = logging.getLogger("SASS Logger")

DEAD_PROXY = "http://127.0.0.1:9"       # nothing listens: every request that gets past the rest ends here
LOAD_TIMEOUT_MS = 8_000
SETTLE_MS = 700                          # for what a script draws after the page has loaded
TOTAL_TIMEOUT_S = 40                     # a script that never ends must not hold the turn

FAILED = "ERROR: the sealed browser could not open the page, so it was not looked at."


async def _abort(route: Any) -> None:
    await route.abort()


async def look(browser: Any, source: str) -> Tuple[Dict[str, Any], list]:
    """(facts, screenshots) for the page at each of page_check.VIEWS, in a context that cannot reach anything."""
    document = page_check.sealed_document(source)
    facts: Dict[str, Any] = {"errors": [], "views": []}
    shots = []

    def note(text: Any) -> None:
        text = page_check.tidy_error(text)
        if text and text not in facts["errors"] and len(facts["errors"]) < page_check.MAX_ERRORS:
            facts["errors"].append(text)

    for width, height, scheme in page_check.VIEWS:
        context = await browser.new_context(viewport={"width": width, "height": height}, color_scheme=scheme, proxy={"server": DEAD_PROXY}, service_workers="block", accept_downloads=False)
        try:
            await context.route("**/*", _abort)
            await context.set_offline(True)
            await context.add_init_script(page_check.GUARD_SCRIPT)
            page = await context.new_page()
            page.on("console", lambda message: note(message.text) if message.type == "error" else None)
            page.on("pageerror", lambda error: note(error))
            await page.set_content(document, wait_until="load", timeout=LOAD_TIMEOUT_MS)
            await page.wait_for_timeout(SETTLE_MS)
            seen = await page.evaluate(page_check.MEASURE_SCRIPT, page_check.MAX_STICKS_OUT)
            facts["views"].append({"width": width, "scheme": scheme, **seen})
            tall = int(await page.evaluate("() => document.documentElement.scrollHeight") or height)
            await page.set_viewport_size({"width": width, "height": max(height, min(tall, page_check.MAX_SHOT_HEIGHT))})
            shots.append(await page.screenshot(type="png"))
        finally:
            await context.close()
    return facts, shots


async def _connect_and_look(ws_endpoint: str, source: str) -> Tuple[Dict[str, Any], list]:
    playwright = await async_playwright().start()
    try:
        browser = await playwright.chromium.connect_over_cdp(ws_endpoint)
        try:
            return await look(browser, source)
        finally:
            await browser.close()
    finally:
        await playwright.stop()


async def describe(llm: Any, shots: list) -> str:
    """One image-model call for all the pictures, or "" when it fails."""
    try:
        content = [{"type": "text", "text": PAGE_SCREENSHOT_DESCRIBE_PROMPT}]
        content += [{"type": "image_url", "image_url": f"data:image/png;base64,{base64.b64encode(png).decode('ascii')}"} for png in shots]
        response = await llm.ainvoke([HumanMessage(content=content)])
        words = getattr(response, "content", response)
        if isinstance(words, list):
            words = "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in words)
        return str(words or "").strip()
    except Exception as error:
        logger.warning("[page_look] the pictures could not be described (%s).", type(error).__name__)
        return ""


async def check(ws_endpoint: str, source: str, title: str, llm: Any) -> Tuple[str, Dict[str, Any]]:
    """(what to tell the model, the facts). The facts are empty when the page was not looked at."""
    try:
        facts, shots = await asyncio.wait_for(_connect_and_look(ws_endpoint, source), TOTAL_TIMEOUT_S)
    except asyncio.TimeoutError:
        logger.info("[page_look] a page did not finish rendering in time.")
        return "ERROR: the page did not finish loading in time. A script that never ends would do that.", {}
    except Exception as error:
        logger.warning("[page_look] could not render a page (%s).", type(error).__name__)
        return FAILED, {}
    return page_check.report(title, facts, await describe(llm, shots)), facts
