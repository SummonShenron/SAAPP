"""Sending a request (backend/services/api_request_service.py): the network and the host list are replaced, and every call the service makes is recorded. A read goes to a public host at once; a write is
prepared as a card (which sends nothing), goes only to an approved host, and is sent by `apply` alone; private addresses, redirects, timeouts, size and the daily limits are all handled in code."""
import asyncio
import json
import time

import pytest
import requests
from requests.structures import CaseInsensitiveDict

from backend.services import api_request_service as svc
from backend.tests.fake_runner_db import FakeDB
from backend.utils import api_requests as ar
from backend.utils import http_hosts, tabs
from backend.utils.change_error import ChangeError

HOST = "api.example.com"
URL = f"https://{HOST}/pets"


class Resp:
    def __init__(self, status=200, body=b'{"id": "a1", "name": "Rex"}', headers=None, reason="OK"):
        self.status_code, self.reason = status, reason
        self.headers = CaseInsensitiveDict({"Content-Type": "application/json", **(headers or {})})
        self._body, self.closed = body if isinstance(body, bytes) else body.encode(), False

    def iter_content(self, chunk_size):
        for i in range(0, len(self._body), chunk_size):
            yield self._body[i:i + chunk_size]

    def close(self):
        self.closed = True


@pytest.fixture()
def net(monkeypatch):
    """A fake network and database. `queue` holds the responses in order (the last one repeats); `calls` is every request made; `counted` every counter."""
    fake = type("Net", (), {})()
    fake.db, fake.calls, fake.counted, fake.queue, fake.private, fake.robots_blocked = FakeDB(), [], [], [Resp()], set(), False

    def request(method, url, **kwargs):
        fake.calls.append({"method": method, "url": url, **kwargs})
        item = fake.queue[min(len(fake.calls) - 1, len(fake.queue) - 1)]
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(svc.requests, "request", request)
    monkeypatch.setattr(svc, "_db", lambda: fake.db)
    monkeypatch.setattr(svc.url_reader, "check_url_allowed", lambda url: "that address is not a public website, so it can't be read" if ar.host_of(url) in fake.private else None)
    monkeypatch.setattr(svc.url_reader, "robots_refusal", lambda url: svc.url_reader.ROBOTS_REFUSAL if fake.robots_blocked else None)
    monkeypatch.setattr("backend.utils.self_counters.record_turn_counts", lambda counts, *a, **k: fake.counted.append(dict(counts)))
    svc._calls.clear()
    yield fake
    svc._calls.clear()


def approve(net, host=HOST, note="our test API"):
    http_hosts.add_host(net.db, host, note, "admin")


def read(**args):
    return asyncio.run(svc.run_read({"method": "GET", "url": URL, **args}, "jack"))


def keys(net):
    return [k for counts in net.counted for k in counts]


# ---- reads ----------------------------------------------------------------------------------------------------------------------------------------------

def test_a_get_to_a_public_host_is_made_at_once_and_reported_with_its_checks(net):
    text = read(headers=["Accept: application/json"], checks=["status 200", "json id is string", "json name == Cat"])
    call = net.calls[0]
    assert len(net.calls) == 1 and call["method"] == "GET" and call["url"] == URL and call["data"] is None and call["allow_redirects"] is False and call["stream"] is True
    assert call["headers"]["Accept"] == "application/json" and call["headers"]["User-Agent"] == svc.USER_AGENT and call["timeout"] == (svc.CONNECT_TIMEOUT, svc.READ_TIMEOUT)
    assert text.startswith("REQUEST RESULT") and f"GET {URL} -> 200 OK" in text and "CHECKS: 2 of 3 passed" in text and "FAIL json name == Cat (got \"Rex\")" in text
    assert keys(net) == ["http_read", "http_checks_failed"]
    assert net.queue[0].closed is True


def test_head_and_options_are_reads_too(net):
    assert read(method="HEAD").startswith("REQUEST RESULT") and read(method="OPTIONS").startswith("REQUEST RESULT")
    assert [c["method"] for c in net.calls] == ["HEAD", "OPTIONS"]


def test_a_write_is_refused_as_a_read_and_nothing_is_sent(net):
    approve(net)
    text = read(method="POST", body="{}")
    assert text.startswith("ERROR") and "card" in text and net.calls == []


def test_a_request_with_a_credential_or_a_bad_check_never_reaches_the_network(net):
    assert read(headers=["Authorization: Bearer x"]) == ar.CREDENTIALS_REFUSAL
    assert read(checks=["nonsense"]).startswith("ERROR: I cannot read the check")
    assert net.calls == [] and keys(net) == [], "refused before anything is counted or sent"


def test_a_host_not_on_the_list_is_asked_its_robots_file_and_the_ordinary_ports_only(net):
    net.robots_blocked = True
    assert "robots file" in read() and net.calls == []
    net.robots_blocked = False
    assert "ordinary web ports" in read(url=f"https://{HOST}:8443/pets") and net.calls == []
    assert read(url=f"https://{HOST}:443/pets").startswith("REQUEST RESULT") and keys(net).count("http_refused") == 2


def test_an_approved_host_is_read_on_any_port_without_asking_robots(net):
    approve(net)
    net.robots_blocked = True
    assert read(url=f"https://{HOST}:8443/pets").startswith("REQUEST RESULT") and net.calls[0]["url"] == f"https://{HOST}:8443/pets"


def test_private_loopback_and_metadata_addresses_are_refused_even_for_an_approved_name(net):
    approve(net, "internal.example.com")
    net.private = {"internal.example.com", "localhost", "169.254.169.254"}
    for url in ("https://internal.example.com/x", "http://localhost:8000/x", "http://169.254.169.254/latest/meta-data"):
        assert read(url=url).startswith("ERROR: that address is not a public website") and net.calls == [], url
    with pytest.raises(ChangeError, match="not a public website"):
        svc.prepare("jack", {"method": "POST", "url": "https://internal.example.com/x", "body": "{}"}, net.db)


def test_a_tab_page_is_refused_here_as_everywhere_even_if_the_host_were_listed(net):
    page = "https://tabs.ultimate-guitar.com/tab/foo-fighters/everlong-tabs-111"
    approve(net, "tabs.ultimate-guitar.com")
    assert read(url=page) == tabs.OPEN_REFUSAL and net.calls == []
    with pytest.raises(ChangeError, match="Ultimate Guitar"):
        svc.prepare("jack", {"method": "POST", "url": page, "body": "{}"}, net.db)


def test_the_response_is_cut_at_a_megabyte_and_then_not_parsed_as_json(net):
    net.queue = [Resp(body=b'{"a": "' + b"x" * 1_200_000 + b'"}')]
    text = read(checks=["json a exists"])
    assert "cut at 1,000,000 bytes" in text and "FAIL json a exists (the body is not JSON)" in text and "1,000,000 bytes" in text


def test_a_response_that_is_not_json_is_still_reported_and_checked_as_text(net):
    net.queue = [Resp(body=b"<h1>hello</h1>", headers={"Content-Type": "text/html"}, reason="")]
    text = read(checks=["body contains hello", "header content-type contains html"])
    assert "-> 200 in" in text and "<h1>hello</h1>" in text and "CHECKS: 2 of 2 passed" in text


def test_an_error_status_is_a_result_not_a_failure_of_the_tool(net):
    net.queue = [Resp(status=404, body=b'{"error": "no such pet"}', reason="Not Found")]
    text = read(checks=["status 200"])
    assert "-> 404 Not Found" in text and "FAIL status 200 (got 404)" in text and keys(net) == ["http_read", "http_checks_failed"]


# ---- redirects -------------------------------------------------------------------------------------------------------------------------------------------

def test_a_read_follows_up_to_three_redirects_checking_each_one(net):
    net.queue = [Resp(301, b"", {"Location": "https://www.example.org/a"}, "Moved"), Resp(302, b"", {"Location": "/b"}, "Found"), Resp(200)]
    text = read()
    assert [c["url"] for c in net.calls] == [URL, "https://www.example.org/a", "https://www.example.org/b"]
    assert "Followed a redirect: 301 to www.example.org" in text and "https://www.example.org/b -> 200" in text


def test_a_redirect_to_a_private_address_is_shown_not_followed(net):
    net.private = {"internal.example.com"}
    net.queue = [Resp(302, b"", {"Location": "http://internal.example.com/secret"}, "Found")]
    text = read()
    assert len(net.calls) == 1 and "-> 302 Found" in text and "was not followed" in text and "location: http://internal.example.com/secret" in text


def test_redirects_stop_after_three(net):
    net.queue = [Resp(302, b"", {"Location": "https://www.example.org/next"}, "Found")]
    text = read()
    assert len(net.calls) == 4 and "-> 302 Found" in text


def test_a_redirect_to_an_unlisted_host_on_an_odd_port_is_not_followed(net):
    net.queue = [Resp(302, b"", {"Location": "https://other.example.org:9000/x"}, "Found"), Resp(200)]
    read()
    assert len(net.calls) == 1


# ---- failures --------------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("error, words", [(requests.Timeout(), "timed out"), (requests.exceptions.SSLError(), "certificate"), (requests.ConnectionError(), "Could not connect"),
                                          (requests.exceptions.ChunkedEncodingError(), "could not be completed")])
def test_a_request_that_could_not_be_made_says_why_in_a_sentence(net, error, words):
    net.queue = [error]
    text = read()
    assert text.startswith("ERROR") and words in text and keys(net) == ["http_read_failed"]


def test_a_write_that_timed_out_does_not_claim_nothing_was_sent(net):
    approve(net)
    proposal = svc.prepare("jack", {"method": "POST", "url": URL, "body": "{}"}, net.db)
    net.queue = [requests.Timeout()]
    with pytest.raises(ChangeError) as info:
        proposal["apply"](proposal)
    assert "may or may not have reached the server" in str(info.value)
    net.queue = [requests.ConnectionError()]
    with pytest.raises(ChangeError) as refused:
        proposal["apply"](proposal)
    assert "Nothing was sent" in str(refused.value)


def test_the_tool_has_an_off_switch(net, monkeypatch):
    approve(net)
    monkeypatch.setenv("HTTP_REQUEST_TOOL", "off")
    assert read().startswith("ERROR: the request tool is switched off") and net.calls == []
    with pytest.raises(ChangeError, match="switched off"):
        svc.prepare("jack", {"method": "POST", "url": URL, "body": "{}"}, net.db)


# ---- writes: a card first, an approved host only, sent by apply alone -------------------------------------------------------------------------------------------

POST = {"method": "POST", "url": URL, "headers": ["Accept: application/json"], "body": '{"name": "Rex"}', "checks": ["status 201", "json id is string"]}


def test_preparing_a_write_builds_the_card_and_sends_nothing(net):
    approve(net)
    proposal = svc.prepare("jack", POST, net.db)
    card = proposal["card"]
    assert net.calls == [] and keys(net) == []
    assert (card["action"], card["heading"], card["apply_label"], card["title"], card["destructive"]) == ("send_request", "Send API request", "Send", f"POST {HOST}", False)
    rows = {r["label"]: r["value"] for r in card["rows"]}
    assert rows["Request"] == f"POST {URL}" and rows["Goes to"] == f"{HOST}, an approved host (our test API)" and rows["Body"] == '{"name": "Rex"}' and rows["Then checks"] == "status 201\njson id is string"
    assert "real POST request" in card["notice"] and "Nothing is sent until you press Send" in card["notice"]
    assert proposal["subject"] == "request" and proposal["username"] == "jack" and proposal["apply"] is svc.apply


def test_a_delete_is_drawn_as_the_careful_one_and_the_others_are_not(net):
    approve(net)
    assert svc.prepare("jack", {"method": "DELETE", "url": f"{URL}/1"}, net.db)["card"]["destructive"] is True
    for method in ("PUT", "PATCH"):
        assert svc.prepare("jack", {"method": method, "url": f"{URL}/1", "body": "{}"}, net.db)["card"]["destructive"] is False


def test_a_write_to_a_host_not_on_the_list_is_refused_with_no_card_and_no_request(net):
    with pytest.raises(ChangeError) as info:
        svc.prepare("jack", POST, net.db)
    assert "not on the list" in str(info.value) and "an admin" in str(info.value) and net.calls == []
    approve(net, "other.example.com")
    with pytest.raises(ChangeError, match="not on the list"):
        svc.prepare("jack", POST, net.db), "a different approved host does not approve this one"
    with pytest.raises(ChangeError, match="not on the list"):
        svc.prepare("jack", {**POST, "url": f"https://sub.{HOST}/pets"}, net.db), "a sub-domain is another host"


def test_a_write_that_breaks_the_rules_shows_no_card(net):
    approve(net)
    for args, word in (({**POST, "headers": ["Authorization: Bearer x"]}, "credential"), ({**POST, "checks": ["huh"]}, "check"), ({**POST, "method": "GET", "body": ""}, "only reads"),
                       ({**POST, "url": "ftp://api.example.com/x"}, "addresses can be called")):
        with pytest.raises(ChangeError, match=word):
            svc.prepare("jack", args, net.db)


def test_apply_sends_exactly_the_stored_request_and_keeps_the_full_report(net):
    approve(net)
    net.queue = [Resp(201, b'{"id": "a1"}', {"Location": "/pets/a1"}, "Created")]
    proposal = svc.prepare("jack", POST, net.db)
    sentence = proposal["apply"](proposal)
    call = net.calls[0]
    assert len(net.calls) == 1 and call["method"] == "POST" and call["url"] == URL and call["data"] == b'{"name": "Rex"}' and call["allow_redirects"] is False
    assert call["headers"]["Content-Type"] == "application/json" and call["headers"]["Accept"] == "application/json" and call["headers"]["User-Agent"] == svc.USER_AGENT
    assert sentence.startswith("201 Created in ") and sentence.endswith("2 of 2 checks passed.")
    assert proposal["report"].startswith("REQUEST RESULT") and "CHECKS: 2 of 2 passed" in proposal["report"] and "location: /pets/a1" in proposal["report"]


def test_a_text_body_is_sent_as_text_and_a_given_content_type_is_kept(net):
    approve(net)
    for body, headers, expected in (("hello there", [], "text/plain; charset=utf-8"), ('{"a": 1}', [], "application/json"), ("a=1&b=2", ["Content-Type: application/x-www-form-urlencoded"], "application/x-www-form-urlencoded")):
        proposal = svc.prepare("jack", {"method": "POST", "url": URL, "body": body, "headers": headers}, net.db)
        proposal["apply"](proposal)
        assert net.calls[-1]["headers"]["Content-Type"] == expected and net.calls[-1]["data"] == body.encode()


def test_a_write_redirect_is_shown_never_followed(net):
    approve(net)
    net.queue = [Resp(307, b"", {"Location": "https://www.example.org/pets"}, "Temporary Redirect"), Resp(200)]
    proposal = svc.prepare("jack", POST, net.db)
    proposal["apply"](proposal)
    assert len(net.calls) == 1 and "-> 307 Temporary Redirect" in proposal["report"]


def test_the_list_is_read_again_when_the_card_is_pressed(net):
    approve(net)
    proposal = svc.prepare("jack", POST, net.db)
    assert http_hosts.remove_host(net.db, HOST)
    with pytest.raises(ChangeError, match="not on the list"):
        proposal["apply"](proposal)
    assert net.calls == [], "a host taken off the list while the card waited is not sent to"


def test_a_failed_check_on_a_write_is_counted(net):
    approve(net)
    net.queue = [Resp(500, b"{}", None, "Internal Server Error")]
    proposal = svc.prepare("jack", POST, net.db)
    assert proposal["apply"](proposal).startswith("500 Internal Server Error") and keys(net) == ["http_checks_failed"]


# ---- limits ---------------------------------------------------------------------------------------------------------------------------------------------

def test_a_person_gets_a_hundred_requests_a_day_and_forty_of_them_may_be_writes():
    t0 = 5_000_000.0
    assert all(svc._allow("u", True, t0 + i) is None for i in range(ar.WRITES_PER_DAY))
    assert "changes sent today" in svc._allow("u", True, t0 + 100) and svc._allow("u", False, t0 + 100) is None, "reads still run when the writes are used up"
    assert all(svc._allow("u", False, t0 + 200 + i) is None for i in range(ar.REQUESTS_PER_DAY - ar.WRITES_PER_DAY - 1))
    assert "requests today" in svc._allow("u", False, t0 + 900) and "requests today" in svc._allow("u", True, t0 + 900)
    assert svc._allow("someone-else", False, t0 + 900) is None


def test_the_limit_lasts_a_day_not_an_hour():
    t0 = 7_000_000.0
    for i in range(ar.REQUESTS_PER_DAY):
        assert svc._allow("v", False, t0 + i) is None
    assert svc._allow("v", False, t0 + 3600) is not None and svc._allow("v", False, t0 + 86_399) is not None
    assert svc._allow("v", False, t0 + 86_401 + ar.REQUESTS_PER_DAY) is None


def test_a_read_is_counted_against_the_person_who_asked(net):
    read()
    assert list(svc._calls) == ["jack"] and len(svc._calls["jack"]) == 1 and svc._calls["jack"][0][1] is False
    asyncio.run(svc.run_read({"method": "GET", "url": URL}, "someone-else"))
    assert set(svc._calls) == {"jack", "someone-else"}


def test_the_daily_limit_is_enforced_for_reads_and_for_cards_and_counted(net):
    approve(net)
    t = time.time()
    svc._calls["jack"] = [(t, False)] * ar.REQUESTS_PER_DAY
    text = read()
    assert text.startswith("ERROR") and "requests today" in text and net.calls == [] and keys(net) == ["http_limited"]
    with pytest.raises(ChangeError, match="requests today"):
        svc.prepare("jack", POST, net.db)


# ---- the log ----------------------------------------------------------------------------------------------------------------------------------------------

def test_nothing_of_the_request_or_the_response_is_logged(net, caplog):
    approve(net)
    net.queue = [Resp(200, b'{"secret_value": "TOPSECRET"}')]
    with caplog.at_level("DEBUG", logger="SASS Logger"):
        read(url="https://api.example.com/pets?name=TOPSECRETNAME", checks=["json secret_value exists"])
        net.queue = [requests.exceptions.ChunkedEncodingError("TOPSECRETERROR https://api.example.com")]
        read()
    assert "TOPSECRET" not in caplog.text and HOST not in caplog.text and "pets" not in caplog.text


def test_the_service_logs_only_the_name_of_an_error_class():
    import ast

    tree = ast.parse(open(svc.__file__, encoding="utf-8").read())
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("info", "warning", "error", "exception", "debug")]
    assert len(calls) == 1 and "%s" in calls[0].args[0].value and isinstance(calls[0].args[1], ast.Attribute) and calls[0].args[1].attr == "__name__", "the one log line holds a fixed sentence and an exception class name"


def test_the_counters_are_registered():
    from backend.utils import self_counters

    assert set(self_counters.HTTP_KEYS) <= self_counters.KEYS
