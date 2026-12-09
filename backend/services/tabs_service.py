"""`find_tabs` (2026-12-08): search for the song on Ultimate Guitar through the search provider (the site's own search is off limits to automated visitors), then visit at most two tab pages for
their tuning, capo, key and rating (backend/utils/tabs.py takes only those facts). With no type named, that is
up to two for the tab and two for the chords.

A site that refuses is left alone: no retry, no real browser, no other way in. Sonic then gives the links. Nothing about the song or the address is logged.
"""
import asyncio
import logging
import os
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin

import requests

from backend.services import web_search
from backend.utils import tabs

logger = logging.getLogger("SASS Logger")

USER_AGENT = "Mozilla/5.0 (SonicAssistant)"      # says who is asking, as the page reader does
MAX_PAGE_VISITS = 2      # for each kind read: one to find the versions, one for the best of them
_TIMEOUT_SECONDS = 12
_MAX_BYTES = 3_000_000
_REFUSED = (401, 403, 429, 503)


def enabled() -> bool:
    return os.getenv("TABS_TOOL", "").strip().lower() not in ("0", "off", "false", "no")


def _fetch(url: str) -> Tuple[Optional[Dict[str, Any]], bool]:
    """(the page's facts or None, whether the site refused us). One request, and one more only if the site moved the page to another tab page."""
    try:
        for _ in range(2):
            if not tabs.is_tab_page(url):
                return None, False
            response = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=_TIMEOUT_SECONDS, allow_redirects=False, stream=True)
            try:
                if response.status_code in (301, 302, 307, 308) and response.headers.get("Location"):
                    url = urljoin(url, response.headers["Location"])
                    continue
                if response.status_code != 200:
                    logger.info("[tabs] a page answered HTTP %s.", response.status_code)
                    return None, response.status_code in _REFUSED
                body = b""
                for chunk in response.iter_content(chunk_size=65536):
                    body += chunk
                    if len(body) >= _MAX_BYTES:
                        break
            finally:
                response.close()
            facts = tabs.read_page(body.decode("utf-8", errors="replace"), url)
            if facts is None:
                logger.warning("[tabs] a page loaded but did not hold its facts in the expected shape.")
            return facts, False
    except requests.RequestException as error:
        logger.info("[tabs] a page could not be fetched (%s).", type(error).__name__)
    return None, False


async def _count(*keys: str) -> None:
    from backend.utils.self_counters import record_turn_counts

    await asyncio.to_thread(record_turn_counts, {key: 1 for key in keys})


async def _best_of(found: List[Dict[str, str]], kind: str) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]], bool]:
    """(the facts to show, the ranked versions, whether the site refused) for one kind, in at most MAX_PAGE_VISITS visits."""
    visits, page, refused = 0, None, False
    for entry in found:
        if visits >= MAX_PAGE_VISITS or refused:
            break
        visits += 1
        page, refused = await asyncio.to_thread(_fetch, entry["url"])
        if page is not None:
            break
    if page is None:
        return None, [], refused
    ranked = tabs.rank(page, kind)
    if ranked and ranked[0]["url"] != page["url"] and visits < MAX_PAGE_VISITS:
        better, refused = await asyncio.to_thread(_fetch, ranked[0]["url"])      # its tuning may differ from this one's, so it is read, not assumed
        page = better or page
    return page, ranked, refused


async def find_tabs(args: Any, username: Optional[str] = None) -> str:
    """What Sonic is told. Starts with ERROR only when the lookup could not be made at all."""
    if not enabled():
        return "ERROR: the tab lookup is switched off."
    request = tabs.parse_request(args)
    if isinstance(request, str):
        return request
    await _count("tabs_looked")
    try:
        results = await web_search.search_async(tabs.search_query(request), max_results=tabs.SEARCH_RESULTS, username=username, news=False, site=tabs.SITE)
    except web_search.SearchUnavailable:
        return web_search.UNAVAILABLE_MESSAGE
    found: List[Dict[str, str]] = tabs.candidates(results, request)
    if not found:
        await _count("tabs_none_found")
        return tabs.NOTHING_FOUND

    sections, refused = [], False
    # With no type named, both the tab and the chords are read: chord sheets are often written for standard tuning where the song itself is not.
    for kind in ([request["kind"]] if request["kind"] else ["tab", "chords"]):
        group = [entry for entry in found if entry["kind"] == kind]
        if not group or refused:
            continue
        shown, ranked, refused = await _best_of(group, kind)
        if shown is not None:
            sections.append((shown, ranked))
    if refused:
        await _count("tabs_site_refused")
    if not sections:
        await _count("tabs_links_only")
        return tabs.links_only(found)
    await _count("tabs_answered")
    return tabs.answer(sections)
