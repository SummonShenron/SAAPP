"""read_url's `find` and its robots.txt check (backend/utils/page_find.py, robots.py, services/url_reader.py): a word is looked for in the whole page and its data blocks and only the parts around it
come back; a page the site's robots file asks us not to read is not read, not even in the browser. Pages here have the real shapes: JSON-LD and application/json scripts, a __NEXT_DATA__ script, and
a data block kept escaped in an attribute."""
import asyncio
import html
import json

import pytest

from backend.services import native_loop
from backend.services import url_reader as ur
from backend.tests.test_place_tools_in_the_agent import drive, run
from backend.tests.test_url_reader import FakeResponse, _browser, serve
from backend.utils import page_find, robots, self_counters, web_failures

URL = "https://example.com/guide"
PROSE = "A long guide to graphics cards that explains many things in ordinary sentences. " * 150
NL = chr(10)


def page(body="", data="", extra=""):
    return (f"<html><head><title>Guide</title><script>var hidden = 'SCRIPTWORD';</script><style>.STYLEWORD{{}}</style></head><body><nav><a>Menu</a></nav><article><h1>Guide</h1><p>{PROSE}</p>{body}</article>"
            f"{data}{extra}</body></html>")


def read(find=None, url=URL, session=None):
    async def get_session():
        if session is None:
            raise RuntimeError("no browser")
        return session

    return asyncio.run(ur.read_url(url, get_session, asyncio.Lock(), find=find))


@pytest.fixture()
def counted(monkeypatch):
    seen = []
    monkeypatch.setattr(self_counters, "record_turn_counts", lambda counts: seen.append(counts))
    return seen


# ---- find -------------------------------------------------------------------------------------------------------------------------------------------

def test_a_word_far_down_the_page_is_found_and_only_the_parts_around_it_come_back(monkeypatch, counted):
    serve(monkeypatch, {URL: FakeResponse(body=page("<p>The Zephyr card draws 250 watts at full load.</p>"))})
    plain = read()
    assert "Zephyr" not in plain
    found = read(find="zephyr")
    assert "Zephyr card draws 250 watts" in found and len(found) < 1500 and found.startswith(f"URL: {URL}") and "untrusted" in found
    assert counted == [{"reader_find": 1}] and set(self_counters.READER_KEYS) <= self_counters.KEYS


def test_a_long_page_says_how_to_search_the_rest_and_fits_what_the_model_is_sent(monkeypatch):
    serve(monkeypatch, {URL: FakeResponse(body=page())})
    plain = read()
    assert "call read_url again with `find`" in plain and plain.index("call read_url again") < 600 and len(plain) <= native_loop.MAX_OBSERVATION_CHARS


def test_a_table_the_article_text_leaves_out_is_still_searched(monkeypatch, counted):
    monkeypatch.setattr(ur, "_extract_main_text", lambda raw: PROSE)
    serve(monkeypatch, {URL: FakeResponse(body=page(extra="<div><table><tr><td>TDP</td><td>250 W</td></tr></table></div>"))})
    assert "TDP | 250 W" in read(find="tdp")


def test_when_the_article_holds_every_word_the_menus_are_not_searched(monkeypatch, counted):
    monkeypatch.setattr(ur, "_extract_main_text", lambda raw: PROSE + " The zephyr is quiet.")
    serve(monkeypatch, {URL: FakeResponse(body=page(extra="<nav><a>Zephyr coupons MENUWORD</a></nav>"))})
    found = read(find="zephyr")
    assert "zephyr is quiet" in found and "MENUWORD" not in found


def test_several_words_and_one_that_only_the_whole_page_has(monkeypatch, counted):
    monkeypatch.setattr(ur, "_extract_main_text", lambda raw: PROSE + " alpha here.")
    serve(monkeypatch, {URL: FakeResponse(body=page(extra="<div>bravo there</div><p>alpha here</p>"))})
    found = read(find="alpha, bravo")
    assert "alpha here" in found and "bravo there" in found


@pytest.mark.parametrize("data", [
    f'<script type="application/json">{json.dumps({"product": {"specs": {"tuning": "Drop D"}}})}</script>',
    f'<script type="application/ld+json">{json.dumps({"product": {"specs": {"tuning": "Drop D"}}})}</script>',
    f'<script id="__NEXT_DATA__" type="text/x">{json.dumps({"product": {"specs": {"tuning": "Drop D"}}})}</script>',
    f'<div class="js-store" data-content="{html.escape(json.dumps({"product": {"specs": {"tuning": "Drop D"}}}))}"></div>',
])
def test_facts_kept_in_a_data_block_are_found(monkeypatch, counted, data):
    serve(monkeypatch, {URL: FakeResponse(body=page(data=data))})
    found = read(find="tuning")
    assert "data blocks" in found and "product.specs.tuning: Drop D" in found


def test_scripts_and_styles_are_not_page_text_and_no_match_says_so(monkeypatch, counted):
    serve(monkeypatch, {URL: FakeResponse(body=page())})
    for word in ("scriptword", "styleword", "nothing-like-it"):
        assert "No match for" in read(find=word), word
    assert counted[-1] == {"reader_find": 1, "reader_find_none": 1}


def test_a_plain_text_file_is_searched_as_it_is(monkeypatch, counted):
    serve(monkeypatch, {URL: FakeResponse(body="line one\n" * 100 + "the zephyr line", content_type="text/plain")})
    assert "the zephyr line" in read(find="zephyr")


def test_the_result_stays_small_however_often_the_word_appears():
    text = ("zephyr " + "x" * 600 + NL) * 100
    pieces = page_find.passages(text, ["zephyr"])
    assert len(pieces) <= 12 and sum(map(len, pieces)) <= 3500
    hits = page_find.data_hits([f"a.b{i}: zephyr " + "y" * 900 for i in range(200)], ["zephyr"])
    assert len(hits) <= 25 and sum(map(len, hits)) <= 1800 and all(len(h) < 200 for h in hits)
    assert len(page_find.report(["zephyr"], text, [f"k{i}: zephyr {i}" for i in range(500)])) < native_loop.MAX_OBSERVATION_CHARS


def test_pieces_start_and_end_on_whole_words():
    text = "wonderful " * 100 + "ab zephyr " + "magnificent " * 100          # so the margins fall inside words
    piece = page_find.passages(text, ["zephyr"])[0]
    assert piece.startswith("wonderful ") and piece.endswith("magnificent") and "zephyr" in piece


def test_the_words_asked_for():
    assert page_find.terms(" TDP ,  Memory   Size | tdp ") == ["tdp", "memory size"]
    assert len(page_find.terms("a,b,c,d,e,f,g")) == 5 and page_find.terms("x" * 200) == ["x" * 60]
    assert page_find.terms(None) == [] and page_find.terms(" , ") == [] and page_find.terms(7) == []


def test_a_nearly_empty_page_with_no_match_is_tried_in_the_browser_and_searched_there(monkeypatch, counted):
    serve(monkeypatch, {URL: FakeResponse(body="<html><body><div id=root></div></body></html>")})
    nav, rd = _browser(monkeypatch)

    async def rendered(session, max_chars=0):
        assert max_chars == ur._FIND_BROWSER_CHARS
        return f"URL: {URL}\n" + "filler " * 2000 + "the Zephyr draws 250 watts " + "filler " * 200

    monkeypatch.setattr(ur, "browser_read_text", rendered)
    found = read(find="zephyr", session=object())
    assert "Zephyr draws 250 watts" in found and len(found) < 1500


def test_a_nearly_empty_page_whose_data_has_the_word_needs_no_browser(monkeypatch, counted):
    data = f'<script type="application/json">{json.dumps({"tuning": "Drop D", "note": "x" * 300})}</script>'
    serve(monkeypatch, {URL: FakeResponse(body=f"<html><body>{data}</body></html>")})
    assert "tuning: Drop D" in read(find="tuning")          # get_session raises, so a browser attempt would show


def test_with_no_browser_the_plain_page_result_says_so(monkeypatch, counted):
    serve(monkeypatch, {URL: FakeResponse(body="<html><body><p>just a little text here</p></body></html>")})
    found = read(find="zephyr")
    assert "No match" in found and "Only what the plain page holds was searched" in found


def test_a_long_rendered_page_says_how_to_search_it(monkeypatch):
    serve(monkeypatch, {URL: FakeResponse(403)})
    _browser(monkeypatch)

    async def rendered(session):
        return f"URL: {URL}\nrendered words\n... [truncated]"

    monkeypatch.setattr(ur, "browser_read_text", rendered)
    assert "call read_url again with `find`" in read(session=object())


def test_the_model_can_ask_for_it(monkeypatch):
    from backend.services import agent_workflow as aw

    asked = []

    async def fake(url, get_session, lock, ready=None, find=None):
        asked.append((url, find))
        return "URL: x"

    monkeypatch.setattr(aw, "read_url", fake)
    seen = run(drive(monkeypatch, "read example.com/guide for me", [{"tool_action": "read_url", "args": {"url": URL, "find": "tdp"}}]))
    assert asked == [(URL, "tdp")] and set(seen["tools"]["read_url"]["parameters"]["properties"]) == {"url", "find"}
    assert seen["tools"]["read_url"]["parameters"]["required"] == ["url"]
    assert "with `find` to search a long page" in native_loop.SYSTEM_PROMPT


# ---- robots.txt -------------------------------------------------------------------------------------------------------------------------------------

ROBOTS = """
# comment
User-agent: CCBot
Disallow: /

User-agent: *
Disallow: /private/
Allow: /private/open/
Disallow: /*?print=
Disallow: /*.pdf$
Disallow:
"""


@pytest.mark.parametrize("path,allowed", [
    ("/", True), ("/guide", True), ("/private/", False), ("/private/x", False), ("/private/open/x", True), ("/a?print=1", False), ("/a?printer", True), ("/doc.pdf", False), ("/doc.pdf?x", True), ("/robots.txt", True),
])
def test_the_rules_for_everyone_with_wildcards_and_the_longest_match(path, allowed):
    assert robots.allowed(robots.parse(ROBOTS), path) is allowed, path


def test_a_group_naming_us_replaces_the_general_one_and_shared_name_lines_count():
    text = "User-agent: *\nDisallow: /\n\nUser-agent: Other\nUser-agent: SonicAssistant\nDisallow: /only-this\n"
    rules = robots.parse(text)
    assert robots.allowed(rules, "/guide") and not robots.allowed(rules, "/only-this")
    assert robots.parse("User-agent: *\nDisallow: /\n\nUser-agent: SonicAssistant\nDisallow:\n") == []
    assert robots.parse("") == [] and robots.parse("Disallow: /") == []
    tie = robots.parse("User-agent: *\nDisallow: /x\nAllow: /x\n")
    assert robots.allowed(tie, "/x") is True          # the same length: allow wins, whatever the order


@pytest.fixture()
def checking(monkeypatch):
    monkeypatch.delenv("ROBOTS_CHECK", raising=False)
    ur._robots_cache.clear()
    yield
    ur._robots_cache.clear()


def robots_file(text="User-agent: *\nDisallow: /private\n", status=200):
    return FakeResponse(status, body=text, content_type="text/plain")


def test_a_disallowed_page_is_not_requested_and_no_browser_is_tried(monkeypatch, checking):
    requested = serve(monkeypatch, {"https://example.com/robots.txt": robots_file()})
    nav, _ = _browser(monkeypatch)
    for find in (None, "word"):
        out = read(url="https://example.com/private/x", find=find, session=object())
        assert out.startswith("ERROR") and "robots file asks" in out
    assert requested == ["https://example.com/robots.txt"] and nav.await_count == 0 and web_failures.reason_for("read_url", out) == "site_rules"


def test_an_allowed_page_is_read_and_the_file_is_kept_for_the_site(monkeypatch, checking):
    requested = serve(monkeypatch, {"https://example.com/robots.txt": robots_file(), URL: FakeResponse(body=page())})
    assert "long guide" in read() and "long guide" in read()
    assert requested == ["https://example.com/robots.txt", URL, URL]


def test_each_redirect_is_checked_against_its_own_sites_rules(monkeypatch, checking):
    requested = serve(monkeypatch, {
        "https://example.com/robots.txt": robots_file(), "https://example.com/go": FakeResponse(302, headers={"Location": "https://example.org/private/x"}),
        "https://example.org/robots.txt": robots_file(),
    })
    assert "robots file asks" in read(url="https://example.com/go")
    assert "https://example.org/private/x" not in requested


def test_the_query_is_part_of_what_is_checked(monkeypatch, checking):
    serve(monkeypatch, {"https://example.com/robots.txt": robots_file("User-agent: *\nDisallow: /*?q=\n")})
    assert ur.robots_refusal("https://example.com/find?q=x") == ur.ROBOTS_REFUSAL and ur.robots_refusal("https://example.com/find") is None


@pytest.mark.parametrize("status,refused", [(404, False), (403, False), (500, True), (503, True)])
def test_no_file_means_no_rules_and_a_failing_server_means_stay_out(monkeypatch, checking, status, refused):
    serve(monkeypatch, {"https://example.com/robots.txt": robots_file(status=status)})
    assert (ur.robots_refusal(URL) is not None) is refused


def test_a_network_failure_fetching_the_file_does_not_block_and_is_not_remembered(monkeypatch, checking):
    serve(monkeypatch, {"https://example.com/robots.txt": ur.requests.ConnectionError("x")})
    assert ur.robots_refusal(URL) is None and ur._robots_cache == {}


def test_the_robots_fetch_never_goes_to_a_private_address(monkeypatch, checking):
    requested = serve(monkeypatch, {"https://example.com/robots.txt": FakeResponse(302, headers={"Location": "http://169.254.169.254/latest"})})
    assert ur.robots_refusal(URL) is None and requested == ["https://example.com/robots.txt"]
    assert ur.robots_refusal("http://169.254.169.254/x") is None and len(requested) == 1
    assert ur.robots_refusal("https://[not-an-address") is None          # a malformed address is the other checks' business, not a crash


def test_the_off_switch(monkeypatch, checking):
    requested = serve(monkeypatch, {})
    monkeypatch.setenv("ROBOTS_CHECK", "off")
    assert ur.robots_refusal("https://example.com/private") is None and requested == []


def test_the_browser_is_checked_too_but_only_after_the_memory_rule(monkeypatch, counted):
    asked = []
    monkeypatch.setattr(ur, "robots_refusal", lambda url: asked.append(url) or ur.ROBOTS_REFUSAL)
    seen = run(drive(monkeypatch, "open example.com/private", [{"tool_action": "browser_navigate", "args": {"url": "example.com/private"}}]))
    assert asked == ["https://example.com/private"] and seen["observations"][0].startswith("ERROR") and "robots file asks" in seen["observations"][0]
    assert {"web_fail_site_rules": 1} in counted
    source = open("backend/services/agent_workflow.py", encoding="utf-8").read()
    assert source.index("refusal = memory_guard.refusal(") < source.index("url_reader.robots_refusal") < source.index("result = await _act(decision)")
