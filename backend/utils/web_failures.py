"""Why a web tool failed (2026-12-08). `read_url` was failing about half the time and `browser_navigate` most of the time, and nothing recorded why: only that the call came back as an error.

Each failure is put in one fixed word from REASONS, counted (backend/utils/self_counters.py, `web_fail_<reason>`) and logged. The words come from the error text the tools really return
(backend/services/url_reader.py, browser_tool.py, web_search.py, tool_agent_memory.py). Only the tool's name and the word are kept: never the address, the query or the error text.
"""
import asyncio
import logging
import re
from typing import Any, Optional

logger = logging.getLogger("SASS Logger")

WEB_TOOLS = frozenset({"web_search", "read_url", "browser_navigate", "browser_read_text", "browser_click", "browser_type", "browser_screenshot", "find_tabs"})

# Order matters: the first match wins. A page the site refused, read again in a browser that could not start, is the browser's fault (that is the part to fix).
_PATTERNS = (
    ("guard", ("the request did not name that site",)),                                   # the rule for turns that carry remembered text
    ("site_rules", ("are not opened this way", "robots file asks")),                                         # a tab or search page (backend/utils/tabs.py), or one the site's robots file asks us not to read
    ("not_configured", ("browserless_ws_endpoint is not configured", "browser session isn't configured")),
    ("search_unavailable", ("web search is unavailable",)),
    ("browser_service", ("connect_over_cdp", "websocket", "browser has been closed", "target page, context or browser has been closed", "browser closed")),
    ("not_found", ("not found (http", "http 404", "http 410")),
    ("refused", ("site answered http", "err_blocked", "err_http2_protocol_error")),
    ("timeout", ("timed out", "timeout")),
    ("address", ("could not resolve the host", "err_name_not_resolved", "not a public website", "not a valid url", "only http(s)", "no host in the url", "no url given")),
    ("not_a_page", ("not a web page",)),
    ("page_action", ("no page loaded yet", "could not find", "could not click", "could not type")),
)
REASONS = tuple(name for name, _ in _PATTERNS) + ("other",)
KEYS = tuple(f"web_fail_{reason}" for reason in REASONS)


def reason_for(tool: Any, result: Any) -> Optional[str]:
    """The fixed word for why this web tool call failed, or None when it is not a web tool or it did not fail. Pure."""
    if tool not in WEB_TOOLS or not isinstance(result, str) or not result.startswith("ERROR"):
        return None
    text = re.sub(r"https?://\S+", " ", result).lower()          # the page's own address must not decide the word
    for reason, needles in _PATTERNS:
        if any(needle in text for needle in needles):
            return reason
    return "other"


async def note(tool: Any, result: Any) -> Optional[str]:
    """Counts and logs one failed web call. Returns the word, or None when there was nothing to count. Never raises."""
    reason = reason_for(tool, result)
    if reason is None:
        return None
    logger.info("[web tools] %s failed: %s", tool, reason)      # a tool's name and one of the fixed words: nothing of the person's
    try:
        from backend.utils.self_counters import record_turn_counts

        await asyncio.to_thread(record_turn_counts, {f"web_fail_{reason}": 1})
    except Exception:
        logger.warning("[web tools] could not count a failure.")
    return reason
