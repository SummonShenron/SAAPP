"""Looking outside in a check-in or the shared channel (backend/utils/peer_outside.py): a web search, a page it found and the public side of the repository, with the web and GitHub made up here."""
import asyncio
import base64
import re
from types import SimpleNamespace

import pytest

from backend.services import agent_channel_service as channel_service
from backend.services import checkin_service, muse_checkin_service, url_reader, web_search
from backend.tests import test_agent_channel as tc
from backend.tests import test_checkins as ts
from backend.tests import test_muse_checkins as tm
from backend.tests.fake_runner_db import FakeDB
from backend.utils import checkin_tools, peer_code, peer_outside, self_counters
from backend.utils import checkins as ck
from backend.utils import muse_link as ml
from backend.utils import sonnet_link as sl

USER = "jack"
NOW = tc.NOW
REPO = "someone/thing"
NAME = peer_outside.NAME
LINK = "https://example.org/lighthouses"


@pytest.fixture
def db():
    return FakeDB()


@pytest.fixture
def web(monkeypatch):
    """A search that finds one page, and that page."""
    asked = SimpleNamespace(searches=[], pages=[])

    def search(query, max_results=3, *, username=None, **more):
        asked.searches.append((query, max_results, username))
        return [{"title": "Lighthouses", "snippet": "Lamps by the sea.", "link": LINK}]

    def fetch(url):
        asked.pages.append(url)
        return url_reader.LightweightFetch("The lamp turns.", url)

    monkeypatch.setattr(web_search, "search", search)
    monkeypatch.setattr(url_reader, "try_lightweight_fetch", fetch)
    return asked


@pytest.fixture
def counted(monkeypatch):
    kept = []
    for module in (checkin_service, channel_service, muse_checkin_service):
        monkeypatch.setattr(module, "record_turn_counts", lambda counts: kept.append(counts))
    return kept


@pytest.fixture
def sonic_first(monkeypatch):
    """Who is offered the start of a check-in is chance: these tests need Sonic to write first."""
    monkeypatch.setattr(ck, "who_first", lambda seed, key, peer: sl.SONIC)


def keys(counted):
    return [key for counts in counted for key in counts]


# ---- the web -----------------------------------------------------------------------------------------------------------------------------------------------

def test_a_search_gives_titles_links_and_words_and_counts_apart_from_the_persons_own(web):
    text, links = peer_outside.look(USER, "", {"what": "search", "value": "  old   lighthouses "}, set())
    assert links == [LINK] and "Lighthouses\n" + LINK + "\nLamps by the sea." in text
    assert web.searches == [("old lighthouses", peer_outside.SEARCH_RESULTS, "assistants:jack")]


def test_a_search_with_no_words_nothing_found_or_no_provider_says_so(monkeypatch):
    assert peer_outside.look(USER, "", {"what": "search"}, set()) == (peer_outside.NO_WORDS, [])
    monkeypatch.setattr(web_search, "search", lambda *args, **more: [])
    assert peer_outside.look(USER, "", {"what": "search", "value": "x"}, set()) == (peer_outside.NOTHING_FOUND, [])

    def down(*args, **more):
        raise web_search.SearchUnavailable("none")

    monkeypatch.setattr(web_search, "search", down)
    assert peer_outside.look(USER, "", {"what": "search", "value": "x"}, set()) == (peer_outside.UNAVAILABLE, [])


def test_a_long_search_answer_keeps_whole_results_and_only_their_links(monkeypatch):
    rows = [{"title": f"t{n}", "snippet": "s" * 2500, "link": f"https://example.org/{n}"} for n in range(4)]
    monkeypatch.setattr(web_search, "search", lambda *args, **more: rows)
    text, links = peer_outside.look(USER, "", {"what": "search", "value": "x"}, set())
    assert links == ["https://example.org/0", "https://example.org/1"] and len(text) <= peer_outside.RESULT_CHARS + 40


def test_only_a_link_a_search_returned_is_opened(web):
    for address in (LINK + "?said=something+private", "https://evil.example/", "http://169.254.169.254/"):
        assert peer_outside.look(USER, "", {"what": "page", "value": address}, {LINK}) == (peer_outside.NOT_FOUND_BY_SEARCH, [])
    assert web.pages == []
    text, _ = peer_outside.look(USER, "", {"what": "page", "value": LINK}, {LINK})
    assert text == f"{LINK}\n\nThe lamp turns." and web.pages == [LINK]


def test_a_long_page_is_cut_and_says_so_and_an_unreadable_one_says_why(monkeypatch):
    monkeypatch.setattr(url_reader, "try_lightweight_fetch", lambda url: url_reader.LightweightFetch("word " * 3000, url))
    text, _ = peer_outside.look(USER, "", {"what": "page", "value": LINK}, {LINK})
    assert len(text) <= peer_outside.RESULT_CHARS
    monkeypatch.setattr(url_reader, "try_lightweight_fetch", lambda url: url_reader.LightweightFetch(None, url, "the site answered HTTP 403"))
    assert peer_outside.look(USER, "", {"what": "page", "value": LINK}, {LINK})[0] == "The page could not be read: the site answered HTTP 403."


# ---- the repository -------------------------------------------------------------------------------------------------------------------------------------

class GitHub:
    def __init__(self, private=False):
        self.private, self.asked = private, []

    def get(self, url, headers=None, params=None, timeout=None):
        path = url.removeprefix(peer_code.API)
        self.asked.append((path, params))
        if path == f"/repos/{REPO}":
            body = {"private": self.private, "default_branch": "trunk"}
        elif path == f"/repos/{REPO}/pulls":
            body = [{"number": 3, "title": "Closed and not merged", "merged_at": None},
                    {"number": 1, "title": "The first", "merged_at": "2026-01-02T00:00:00Z"},
                    {"number": 2, "title": "The  second\nchange", "merged_at": "2026-03-04T00:00:00Z"}]
        elif path == f"/repos/{REPO}/commits":
            body = [{"sha": "abcdef123456", "commit": {"message": "Fix the lamp\n\nlonger words", "committer": {"date": "2026-03-04T10:00:00Z"}}}]
        else:
            body = {}
        return SimpleNamespace(status_code=200, json=lambda: body, headers={}, text="")


@pytest.fixture
def github(monkeypatch):
    made = GitHub()
    monkeypatch.setattr(peer_outside.requests, "get", made.get)
    monkeypatch.setattr(peer_code, "_headers", lambda username, repo: {})
    return made


def test_merged_pull_requests_come_newest_first_and_the_unmerged_are_left_out(github):
    text, _ = peer_outside.look(USER, REPO, {"what": "merged"}, set())
    assert text.splitlines()[1:] == ["#2  merged 2026-03-04  The second change", "#1  merged 2026-01-02  The first"]


def test_commits_show_their_first_line(github):
    assert peer_outside.look(USER, REPO, {"what": "commits"}, set())[0].splitlines()[1:] == ["abcdef12  2026-03-04  Fix the lamp"]


def test_a_pull_request_and_one_files_changes_go_to_the_readers_sonic_has(github, monkeypatch):
    seen = []
    monkeypatch.setattr(peer_outside.pr_read, "read_pull_request", lambda fetch, repo, number: seen.append((repo, number)) or "PR text; call read_pr_file_diff for a file")
    monkeypatch.setattr(peer_outside.pr_read, "read_pr_file_diff", lambda fetch, repo, number, path, part: seen.append((repo, number, path, part)) or "patch")
    assert peer_outside.look(USER, REPO, {"what": "pr", "value": "#257"}, set())[0] == "PR text; call `pr` with the number and a file's path for its changes"
    assert peer_outside.look(USER, REPO, {"what": "pr", "value": "257 backend/a b.py"}, set())[0] == "patch"
    peer_outside.look(USER, REPO, {"what": "pr", "value": "257 backend/a b.py part 2"}, set())
    peer_outside.look(USER, REPO, {"what": "pr", "value": "257 docs/part 3.md"}, set())
    assert seen == [(REPO, "257"), (REPO, "257", "backend/a b.py", None), (REPO, "257", "backend/a b.py", "2"), (REPO, "257", "docs/part 3.md", None)]


class OnePullRequest(GitHub):
    """Pull request 7 as GitHub gives it: one long patch, a comment with code in it, and people who write the readers' own tool names."""

    PATCH = "\n".join(["@@ -1 +1,300 @@", *(f"+line {n} " + "x" * 60 for n in range(300)), "+call again with part=9 for the rest"])

    def get(self, url, headers=None, params=None, timeout=None):
        path, first = url.removeprefix(peer_code.API), (params or {}).get("page", 1) == 1
        if path == f"/repos/{REPO}/pulls/7":
            body = {"number": 7, "title": "Rename read_pr_file_diff for a file", "state": "open", "body": "ci_status gives the jobs and logs", "user": {"login": "x"},
                    "head": {"sha": "abcdef1234", "ref": "h"}, "base": {"ref": "main"}}
        elif path.endswith("/pulls/7/files"):
            body = [{"filename": "a/big.py", "status": "modified", "additions": 301, "deletions": 0, "patch": self.PATCH}] if first else []
        elif path.endswith("/pulls/7/comments"):
            body = [{"id": 5, "path": "a/big.py", "line": 1, "user": {"login": "x"}, "body": "```\ncode\n```"}] if first else []
        elif path.endswith("/reviews") or path.endswith("/issues/7/comments"):
            body = []
        elif path.endswith("/check-runs"):
            body = {"check_runs": [{"name": "t", "status": "completed", "conclusion": "success"}]}
        else:
            return super().get(url, headers, params, timeout)
        return SimpleNamespace(status_code=200, json=lambda: body, headers={}, text="")


BORROWED = ("ci_status", "read_ci_log", "read_pr_file_diff", "read_pull_request", "list_pull_requests", "review_comments", "job_id", "part=")


@pytest.fixture
def one_pull_request(monkeypatch):
    monkeypatch.setattr(peer_outside.requests, "get", OnePullRequest().get)
    monkeypatch.setattr(peer_code, "_headers", lambda username, repo: {})
    return lambda what, value: peer_outside.look(USER, REPO, {"what": what, "value": value}, set())[0]


def test_every_part_of_a_long_patch_can_be_read_by_following_what_each_says(one_pull_request):
    value, read = "7 a/big.py", ""
    while value:
        first, _, rest = one_pull_request("pr", value).partition("\n")
        body, more, tail = rest.partition("\n... part ")
        read += body
        value = f"7 a/big.py {re.search('`(part [0-9]+)` for the rest', tail).group(1)}" if more else ""
        assert "Part " in first and not any(name in first + tail for name in BORROWED)
    assert read == OnePullRequest.PATCH          # whole, and what is in the patch is not reworded


def test_no_answer_names_a_tool_these_assistants_do_not_have_and_what_people_wrote_is_left_alone(one_pull_request):
    text = one_pull_request("pr", "7")
    assert "Title: Rename read_pr_file_diff for a file" in text and "Description: ci_status gives the jobs and logs" in text
    ours = [line for line in text.splitlines() if not line.startswith(peer_outside._THEIRS)]
    assert "`ci` gives the jobs" in text and "gives its patch" in text and "Some are cut or lost their layout here.)" in text
    for said in ("\n".join(ours), one_pull_request("pr", "x"), one_pull_request("pr", "7 nowhere.py"), one_pull_request("log", "x")):
        assert said and not any(name in said for name in BORROWED), said


def test_the_changes_of_a_file_that_may_hold_secrets_are_not_shown(github, monkeypatch):
    monkeypatch.setattr(peer_outside.pr_read, "read_pr_file_diff", lambda *args: pytest.fail("it was read"))
    for path in (".env", "config/credentials.json", "keys/server.pem", "keys/id_rsa", "keys\\id_rsa", "keys\\id_rsa part 2"):
        assert peer_outside.look(USER, REPO, {"what": "pr", "value": f"1 {path}"}, set())[0] == peer_code.NOT_SHOWN


def test_ci_asks_about_the_default_branch_and_the_log_of_a_job(github, monkeypatch):
    seen = []
    monkeypatch.setattr(peer_outside.ci_status, "ci_status", lambda fetch, repo, branch, ref: seen.append((repo, branch, ref)) or "failed (call read_ci_log with a job id to read why)")
    monkeypatch.setattr(peer_outside.ci_status, "read_ci_log", lambda fetch, repo, job: seen.append((repo, job)) or "the log")
    assert peer_outside.look(USER, REPO, {"what": "ci"}, set())[0] == "failed (`log` with a job number says why)"
    assert peer_outside.look(USER, REPO, {"what": "log", "value": "77"}, set())[0] == "the log"
    assert seen == [(REPO, "trunk", None), (REPO, "77")]


@pytest.mark.parametrize("what", ["merged", "pr", "commits", "ci", "log"])
def test_a_private_repository_or_none_is_never_read(monkeypatch, what):
    made = GitHub(private=True)
    monkeypatch.setattr(peer_outside.requests, "get", made.get)
    monkeypatch.setattr(peer_code, "_headers", lambda username, repo: {})
    assert peer_outside.look(USER, REPO, {"what": what, "value": "1"}, set())[0] == peer_outside.UNAVAILABLE and [path for path, _ in made.asked] == [f"/repos/{REPO}"]
    assert peer_outside.look(USER, "", {"what": what, "value": "1"}, set())[0] == peer_outside.NO_REPOSITORY and len(made.asked) == 1


def test_an_unknown_kind_or_a_failure_says_so_without_logging_what_was_asked(monkeypatch, caplog):
    assert peer_outside.look(USER, REPO, {"what": "mail"}, set()) == (peer_outside.NO_KIND, [])
    assert peer_outside.look(USER, REPO, None, set()) == (peer_outside.NO_KIND, [])

    def broken(*args, **more):
        raise RuntimeError("the secret words")

    monkeypatch.setattr(web_search, "search", broken)
    assert peer_outside.look(USER, "", {"what": "search", "value": "the secret words"}, set()) == (peer_outside.UNAVAILABLE, [])
    assert "secret words" not in caplog.text and "RuntimeError" in caplog.text


# ---- turns ----------------------------------------------------------------------------------------------------------------------------------------------

def test_sonics_tool_remembers_what_it_searched_and_keeps_to_its_own_limit(web):
    lookup = checkin_tools.Lookup(lambda query: ("found", []), outside=peer_outside.Reader(USER, ""))
    assert [one["name"] for one in lookup.declarations] == [checkin_tools.LOOK_UP, NAME] and lookup.steps == checkin_tools.MAX_LOOKUPS + peer_outside.MAX_LOOKS

    async def turn():
        first = [await lookup(NAME, {"what": "page", "value": LINK}), await lookup(NAME, {"what": "search", "value": "lamps"}), await lookup(NAME, {"what": "page", "value": LINK})]
        return first, await lookup(NAME, {"what": "search", "value": "more"}), await lookup(checkin_tools.LOOK_UP, {"query": "a"})

    (refused, _, opened), fourth, record = asyncio.run(turn())
    assert refused == peer_outside.NOT_FOUND_BY_SEARCH and opened.endswith("The lamp turns.") and fourth == peer_outside.USED_UP and record == "found"
    assert lookup.outside_reads == 3 and lookup.searches == 1 and lookup.code_reads == 0
    assert [one.get("links") for one in lookup.made] == [None, [LINK], None, None]


def test_a_peers_page_is_one_its_earlier_searches_found_and_a_spent_turn_looks_at_nothing(web):
    kept = []
    peer_outside.for_peer(USER, "", {"what": "search", "value": "lamps"}, kept, lambda: True, kept.append, "now")
    assert kept[0]["links"] == [LINK] and kept[0]["query"] == "search: lamps" and kept[0]["tool"] == NAME
    assert peer_outside.for_peer(USER, "", {"what": "page", "value": LINK}, kept, lambda: True, kept.append, "now").endswith("The lamp turns.")
    before = len(web.searches)
    assert peer_outside.for_peer(USER, "", {"what": "search", "value": "x"}, kept, lambda: False, lambda made: pytest.fail("kept"), "now") == peer_outside.USED_UP and len(web.searches) == before
    assert peer_outside.links_in([{"tool": "read_code", "links": ["https://no.example/"]}, {"query": "ledger"}]) == set()


# ---- check-ins and the channel -----------------------------------------------------------------------------------------------------------------------------

def able(db, now):
    """A home worker that can look outside."""
    key = ts.home(db, now)
    sl.check_in(db, key, now, checkins=True, channel=True, code=True, outside=True)
    return sl._live_keys(db, USER)[0]


def test_sonic_and_home_sonnet_can_look_outside_in_a_check_in(db, web, counted, monkeypatch, sonic_first):
    monkeypatch.setattr(peer_code, "repo_for", lambda username: REPO)
    now = ts.at(22, 0, 30)
    ts.on(db)
    able(db, now)
    got = {}

    async def sonic(model, system, prompt, lookup=None):
        got["system"] = system
        got["sonic"] = [await lookup(NAME, {"what": "search", "value": "lamps"}), await lookup(NAME, {"what": "page", "value": LINK})]
        return "Hello.", dict(ts.USED)

    assert ts.tick(db, now, sonic) == "sent"
    assert peer_outside.about(REPO, "Home Sonnet") in got["system"] and got["sonic"][1].endswith("The lamp turns.")
    record = ts.today(db, now)
    assert record["outside"] is True and record["peer_outside"] is True
    key = able(db, now)
    thread_id = sl.next_thread(db, key, now, checkins=True, code=True, outside=True)
    view = sl.claim(db, key, thread_id, now)
    assert NAME in view["tools"] and view["outside_words"] == peer_outside.words()
    ask = lambda args: checkin_service.peer_lookup(db, key, thread_id, view["claim_token"], None, now, outside=args)
    assert ask({"what": "page", "value": LINK}) == peer_outside.NOT_FOUND_BY_SEARCH          # what Sonic searched is not its search
    assert LINK in ask({"what": "search", "value": "lamps"})
    assert ask({"what": "page", "value": LINK}).endswith("The lamp turns.")
    assert ask({"what": "search", "value": "again"}) == peer_outside.USED_UP
    assert keys(counted).count("peer_outside_read") == 4          # Sonic's two counted together, then the peer's three
    assert sum(counts.get("peer_outside_read", 0) for counts in counted) == 5


def test_the_links_of_a_search_go_with_the_rest_of_it_after_a_delete(db):
    made = {"turn": 1, "tool": NAME, "query": "search: lamps", "result": LINK, "links": [LINK], "at": "now"}
    able(db, NOW)
    sl.open_thread(db, USER, sl.CHANNEL, sl.MESSAGE, "Your turn.", NOW, thread_id="t1")
    sl.add_lookup(db, USER, "t1", made)
    assert db[sl.THREADS].find_one({"_id": "t1"})["lookups"] == [made]
    sl.forget_shown(db, USER, "t1")
    sl.add_lookup(db, USER, "t1", made)          # one that arrives after the delete
    gone = {"turn": 1, "tool": NAME, "query": sl.REMOVED, "result": sl.REMOVED, "at": "now"}
    assert db[sl.THREADS].find_one({"_id": "t1"})["lookups"] == [gone, gone]
    assert ck.without_lookups([made]) == [gone] and ck.without_prompts([{"who": "sonic", "lookups": [made]}])[0]["lookups"] == [gone]


def test_a_worker_that_cannot_look_outside_is_not_offered_it(db, web, counted, sonic_first):
    now = ts.at(22, 0, 30)
    ts.on(db)
    ts.home(db, now)
    assert ts.tick(db, now, ts.Sonic("Hello.")) == "sent"
    record = ts.today(db, now)
    assert record["outside"] is True and record["peer_outside"] is False
    key = ts.home(db, now)
    thread_id = sl.next_thread(db, key, now, checkins=True)
    view = sl.claim(db, key, thread_id, now)
    assert NAME not in view["tools"] and "outside_words" not in view
    with pytest.raises(sl.Refused):
        checkin_service.peer_lookup(db, key, thread_id, view["claim_token"], None, now, outside={"what": "search", "value": "x"})


def test_a_thread_that_offers_it_waits_for_a_worker_that_can(db):
    key = tc.home(db, NOW)
    sl.open_thread(db, USER, sl.CHANNEL, sl.MESSAGE, "Your turn.", NOW, tools=("look_up_threads", NAME))
    assert sl.next_thread(db, key, NOW, True, True) is None
    assert sl.next_thread(db, key, NOW, True, True, outside=True)
    assert not sl.outside_ready(db, USER, NOW)
    able(db, NOW)
    assert sl.outside_ready(db, USER, NOW)


def test_sonic_and_muse_can_look_outside_in_a_check_in(db, web, counted, monkeypatch, sonic_first):
    tm.muse(db)
    tm.on(db)
    got = {}

    async def reads(lookup):
        got["sonic"] = await lookup(NAME, {"what": "search", "value": "lamps"})
        return "Hello."

    assert tm.tick(db, tm.Sonic(reads)) == "sent"
    key = tm.muse(db)
    request_id = ml.next_request(db, key, NOW)
    claimed = ml.claim(db, key, request_id, NOW)
    assert claimed["instruction"].endswith(ml.OUTSIDE_WORDS)
    ask = lambda args: muse_checkin_service.peer_lookup(db, key, request_id, None, NOW, outside=args)
    assert LINK in ask({"what": "search", "value": "lamps"}) and ask({"what": "page", "value": LINK}).endswith("The lamp turns.")
    ask({"what": "merged"})
    assert ask({"what": "merged"}) == peer_outside.USED_UP
    assert sum(counts.get("muse_peer_outside_read", 0) for counts in counted) == 4 and LINK in got["sonic"]
    assert len(db[ml.REQUESTS].find_one({"_id": request_id})["lookups"]) == 3


def test_all_three_can_look_outside_in_the_channel(db, web, counted):
    key = tc.home(db, NOW)
    sl.check_in(db, key, NOW, checkins=True, channel=True, outside=True)
    one = tc.started(db, "muse", "sonic")
    key = tc.muse(db)
    request_id = ml.next_request(db, key, NOW)
    assert ml.claim(db, key, request_id, NOW)["instruction"].endswith(ml.OUTSIDE_WORDS)
    assert LINK in channel_service.muse_lookup(db, key, request_id, None, NOW, outside={"what": "search", "value": "lamps"})
    ml.submit_result(db, key, request_id, {"status": "found", "reply": "Hello."}, NOW)

    class Looks(tc.Sonic):
        async def __call__(self, model, system, prompt, lookup=None):
            self.system, self.found = system, await lookup(NAME, {"what": "search", "value": "lamps"})
            return "Hi.", dict(tc.USED)

    sonic = Looks()
    tc.tick(db, sonic)
    assert peer_outside.about("", "Muse and Home Sonnet") in sonic.system and LINK in sonic.found
    key = tc.home(db, NOW)
    thread_id = sl.next_thread(db, key, NOW, True, True, outside=True)
    view = sl.claim(db, key, thread_id, NOW)
    assert view["outside_words"] == peer_outside.words()
    assert LINK in channel_service.sonnet_lookup(db, key, thread_id, view["claim_token"], None, NOW, outside={"what": "search", "value": "lamps"})
    made = [made for call in tc.record(db, one)["calls"] for made in call.get("lookups") or []]
    assert [m["tool"] for m in made] == [NAME] * 3 and sum(counts.get("channel_outside_read", 0) for counts in counted) == 3


def test_an_exchange_begun_before_there_was_one_goes_on_without_it():
    assert peer_outside.reader(USER, {}) is None and peer_outside.reader(USER, {"outside": True}).repo == ""
    assert NAME not in checkin_service._peer_tools({"tools": ["look_up_check_ins"]}) and NAME not in muse_checkin_service._peer_tools({"tools": ["look_up_check_ins"]})


def test_the_counters_exist_and_the_study_dates_the_words():
    assert {"peer_outside_read", "muse_peer_outside_read"} <= set(self_counters.CHECKIN_KEYS) and "channel_outside_read" in self_counters.CHANNEL_KEYS


@pytest.mark.parametrize("path, service, name", [("/api/sonnet/threads/t1/lookup", "sonnet_lookup", "get_sonnet_key"), ("/api/muse/requests/r1/lookup", "muse_lookup", "get_muse_key")])
def test_the_endpoints_pass_it_on(monkeypatch, path, service, name):
    import app as application
    from fastapi.testclient import TestClient

    seen = {}
    monkeypatch.setattr(application.agent_channel_service, service, lambda *args, **more: seen.update(more) or "ok")
    monkeypatch.setattr(application.sonnet_gate, "db_or_503", lambda: None)
    monkeypatch.setattr(application, "_muse_db_or_503", lambda: None)
    monkeypatch.setitem(application.app.dependency_overrides, getattr(application, name), lambda: {"username": USER})
    found = TestClient(application.app).post(path, json={"outside": {"what": "merged"}})
    assert found.json() == {"result": "ok"} and seen["outside"] == {"what": "merged"}
    for nothing in (False, "", 0, None):          # an ordinary search, not one of the turn's looks
        TestClient(application.app).post(path, json={"query": "x", "outside": nothing, "code": nothing})
        assert seen["outside"] is None and seen["code"] is None
    for asked in ({}, "search"):                  # asked for, if badly: it is told so, not given a search it did not ask for
        TestClient(application.app).post(path, json={"outside": asked, "code": asked})
        assert seen["outside"] == asked and seen["code"] == asked
