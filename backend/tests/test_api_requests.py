"""The pure part of Sonic's request tool (backend/utils/api_requests.py): what a request may be, the credentials it may never carry, the check language and the checks run by code on a real response,
and what the person and Sonic are shown. No network here: backend/tests/test_api_request_service.py covers sending."""
import json

import pytest

from backend.utils import api_requests as ar


def ok(**args):
    request = ar.parse_request({"method": "GET", "url": "https://api.example.com/pets", **args})
    assert isinstance(request, dict), request
    return request


# ---- the request --------------------------------------------------------------------------------------------------------------------------------------------

def test_a_request_is_a_method_an_address_headers_a_body_and_checks():
    request = ok(method="post", url="https://api.example.com/pets?limit=2#top", headers=["Accept: application/json", "X-Trace: 1"], body={"name": "Rex"}, checks=["status 201", "json id is string"])
    assert (request["method"], request["url"]) == ("POST", "https://api.example.com/pets?limit=2")          # the fragment is never sent
    assert request["headers"] == {"Accept": "application/json", "X-Trace": "1"} and json.loads(request["body"]) == {"name": "Rex"}
    assert request["check_lines"] == ["status 201", "json id is string"] and request["notes"] == []
    assert ar.parse_request({"url": "https://a.example.com"})["method"] == "GET", "no method means GET"


@pytest.mark.parametrize("args, word", [
    ({"method": "TRACE", "url": "https://a.example.com"}, "method"), ({"url": ""}, "url"), ({"url": "ftp://a.example.com/x"}, "http(s)"), ({"url": "https://a.example.com/a b"}, "url"),
    ({"url": "https://" + "a" * 2100 + ".com"}, "url"), ({"url": "https://a.example.com:notaport/"}, "valid"), (None, "url"), ({"url": "https:///nohost"}, "http(s)"),
    ({"url": "https://a.example.com", "headers": "Accept: x"}, "headers"), ({"url": "https://a.example.com", "headers": ["no colon here"]}, "header"),
    ({"url": "https://a.example.com", "headers": [f"X-{i}: 1" for i in range(13)]}, "at most"), ({"url": "https://a.example.com", "headers": ["Bad Name: 1"]}, "not a plain header"),
    ({"url": "https://a.example.com", "headers": ["X-A: " + "v" * 501]}, "not a plain header"),
    ({"method": "GET", "url": "https://a.example.com", "body": "x"}, "does not carry a body"), ({"method": "HEAD", "url": "https://a.example.com", "body": "x"}, "does not carry a body"),
    ({"method": "POST", "url": "https://a.example.com", "body": "x" * 20_001}, "over"),
    ({"url": "https://a.example.com", "checks": "status 200"}, "checks"), ({"url": "https://a.example.com", "checks": ["status 200"] * 21}, "checks"),
    ({"url": "https://a.example.com", "checks": ["it should work"]}, "cannot read the check"),
])
def test_what_is_not_a_request_is_refused_with_a_sentence(args, word):
    refused = ar.parse_request(args)
    assert isinstance(refused, str) and refused.startswith("ERROR") and word in refused


@pytest.mark.parametrize("args", [
    {"headers": ["Authorization: Bearer abc"]}, {"headers": ["authorization: x"]}, {"headers": ["Cookie: a=b"]}, {"headers": ["X-API-Key: k"]}, {"headers": ["Api-Key: k"]}, {"headers": ["X-Auth-Token: t"]},
    {"headers": ["X-Access-Token: t"]}, {"headers": ["Proxy-Authorization: x"]}, {"headers": ["X-Session-Id: s"]}, {"headers": ["Accept: x", "X-Custom: Bearer abc.def"]},
    {"headers": ["X-Custom: basic dXNlcjpwYXNz"]}, {"headers": {"Authorization": "x"}},
    {"url": "https://user:pass@api.example.com/pets"}, {"url": "https://user@api.example.com/pets"},
    {"url": "https://api.example.com/pets?api_key=1"}, {"url": "https://api.example.com/pets?token=1"}, {"url": "https://api.example.com/pets?a=1&access_token=1"},
    {"url": "https://api.example.com/pets?password=1"}, {"url": "https://api.example.com/pets?key=1"}, {"url": "https://api.example.com/pets?Signature=1"},
])
def test_a_credential_is_refused_in_a_header_or_the_address(args):
    assert ar.parse_request({"method": "GET", "url": "https://api.example.com/pets", **args}) == ar.CREDENTIALS_REFUSAL


def test_things_that_look_like_credentials_but_are_not_are_allowed():
    request = ok(headers=["Idempotency-Key: 4f2c", "Accept-Language: en", "Content-Type: application/json", "X-Request-Id: 9"], url="https://api.example.com/pets?name=rex&keyboard=1&limit=3")
    assert set(request["headers"]) == {"Idempotency-Key", "Accept-Language", "Content-Type", "X-Request-Id"}


def test_headers_the_client_sets_itself_are_dropped_not_sent():
    request = ok(headers=["Host: evil.example", "Content-Length: 1", "Transfer-Encoding: chunked", "Connection: upgrade", "User-Agent: spoof", "Expect: 100-continue", "Accept: x"])
    assert request["headers"] == {"Accept": "x"}


def test_a_body_that_is_not_json_is_sent_as_written_with_a_note_saying_where_it_breaks():
    request = ok(method="POST", body='{"name": "Rex",\n "age": }')
    assert request["body"] == '{"name": "Rex",\n "age": }' and len(request["notes"]) == 1 and "line 2, column 9" in request["notes"][0] and "sent as written" in request["notes"][0]
    assert ok(method="POST", body="just some text")["notes"] == [] and ok(method="POST", body='{"a": 1}')["notes"] == []
    assert json.loads(ok(method="POST", body=[1, 2])["body"]) == [1, 2], "an object or list given as the body is written out as JSON"


def test_the_message_is_about_a_request_when_it_names_one():
    for text in ("can you act like postman for me", "send a POST request to https://api.example.com/pets", "send a get to the endpoint", "what status code does the pets API return", "test my API",
                 "validate this payload against the endpoint", "run this curl for me", "POST https://x.example.com/a with a body", "check the response time of the health endpoint", "make an http request",
                 "hit the endpoint and tell me the response body", "call the api"):
        assert ar.looks_like_api_request(text), text
    for text in ("where is the login endpoint defined in app.py", "add an endpoint to the router", "hello", "fix the payload builder function", "the response was slow today", "", None, 5):
        assert not ar.looks_like_api_request(text), text


# ---- the check language -------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("line, kind", [
    ("status 201", "status"), ("STATUS 2xx", "status"), ("status 200, 404", "status"), ("status 200 or 201", "status"), ("time < 500ms", "time"), ("latency <= 250", "time"),
    ("body contains Rex", "body"), ("header content-type contains json", "header"), ("header etag exists", "header"), ("header x-rate == 5", "header"), ("header x-rate equals 5", "header"),
    ("json id exists", "json"), ("json user.email missing", "json"), ("json id is string", "json"), ("json name == Rex", "json"), ("json name equals Rex", "json"), ("json age >= 3", "json"),
    ("json items length >= 1", "json"), ("json $.items[0].id == 5", "json"), ("json is array", "json"), ("json length == 3", "json"), ("json exists", "json"), ("json != null", "json"),
])
def test_every_check_form_is_read(line, kind):
    parsed, problem = ar.parse_check(line)
    assert parsed and parsed["kind"] == kind and problem == ""


@pytest.mark.parametrize("line", ["", None, "status", "status ok", "status 99", "status 600", "time < fast", "time > 5ms", "header x", "header x contains", "json", "json id", "json id is color",
                                  "json id sort of exists", "body", "everything is fine"])
def test_a_line_that_is_not_a_check_says_so_and_nothing_is_guessed(line):
    parsed, problem = ar.parse_check(line)
    assert parsed is None and problem


def test_paths_read_dots_brackets_and_a_leading_dollar_the_same_way():
    assert ar.parse_check("json items.0.id exists")[0]["path"] == ["items", "0", "id"] == ar.parse_check("json $.items[0].id exists")[0]["path"]
    assert ar.parse_check("json is object")[0]["path"] == [] == ar.parse_check("json $ exists")[0]["path"]


# ---- the checks, run by code on what really came back --------------------------------------------------------------------------------------------------

def outcome(status=200, ms=100, body=None, headers=None, text=None, is_json=True):
    return {"status": status, "ms": ms, "headers": {k.lower(): v for k, v in (headers or {}).items()}, "text": text if text is not None else json.dumps(body), "json": body, "is_json": is_json}


def run(lines, **kw):
    checks = [ar.parse_check(line)[0] for line in lines]
    return ar.run_checks(checks, outcome(**kw))


def verdicts(lines, **kw):
    return [(r["ok"]) for r in run(lines, **kw)]


def test_status_checks_pass_and_fail_on_the_real_status():
    assert verdicts(["status 201", "status 2xx", "status 200,201", "status 404", "status 4xx", "status 200 or 404"], status=201) == [True, True, True, False, False, False]
    assert run(["status 201"], status=500)[0]["detail"] == "got 500"


def test_the_time_check_is_strict_for_less_than_and_loose_for_at_most():
    assert verdicts(["time < 500ms", "time <= 500ms"], ms=500) == [False, True]
    assert verdicts(["time < 500ms", "time <= 500ms"], ms=499) == [True, True]
    assert run(["time < 100ms"], ms=250)[0]["detail"] == "took 250 ms"


def test_header_and_body_checks():
    headers = {"Content-Type": "application/json; charset=utf-8", "X-Rate": "5"}
    assert verdicts(["header content-type contains JSON", "header x-rate == 5", "header x-rate equals 6", "header etag exists", "header content-type exists", "header X-RATE contains 5"],
                    headers=headers, body={}) == [True, True, False, False, True, True]
    assert verdicts(["body contains Rex", "body contains cat"], body={"name": "Rex"}) == [True, False]


def test_json_checks_find_values_by_path_including_through_lists():
    body = {"id": "a1", "age": 3, "ok": True, "price": 2.5, "tags": ["x", "y"], "owner": {"email": "a@b.c", "none": None}, "items": [{"id": 5}, {"id": 6}]}
    good = ["json id exists", "json owner.email exists", "json nope missing", "json id is string", "json age is integer", "json age is number", "json price is number", "json ok is boolean",
            "json tags is array", "json owner is object", "json owner.none is null", "json id == a1", "json age == 3", "json age >= 3", "json age > 2", "json age < 4", "json price <= 2.5",
            "json tags length == 2", "json tags length >= 1", "json id length == 2", "json owner length == 2", "json items.1.id == 6", "json $.items[0].id == 5", "json ok == true", "json age != 4"]
    assert verdicts(good, body=body) == [True] * len(good)
    bad = ["json nope exists", "json id missing", "json id is number", "json age is string", "json ok is integer", "json price is integer", "json id == b2", "json age == 4", "json age > 3",
           "json tags length == 3", "json age length == 1", "json items.9.id exists", "json id > 3", "json ok > 0", "json age == \"3\""]
    assert verdicts(bad, body=body) == [False] * len(bad)


def test_a_failed_check_says_what_was_there():
    body = {"id": 5, "tags": ["x"]}
    details = {r["text"]: r["detail"] for r in run(["json id is string", "json id == 6", "json nope exists", "json tags length >= 2", "json id length == 1"], body=body)}
    assert details == {"json id is string": "got integer", "json id == 6": "got 5", "json nope exists": "not there", "json tags length >= 2": "length is 1", "json id length == 1": "got integer, which has no length"}


def test_json_checks_on_a_body_that_is_not_json_fail_saying_so_and_other_checks_still_run():
    results = run(["json id exists", "status 200", "body contains hello"], body=None, text="hello world", is_json=False)
    assert [r["ok"] for r in results] == [False, True, True] and results[0]["detail"] == "the body is not JSON"


def test_true_is_not_a_number_and_one_is_not_true_for_the_number_checks():
    assert verdicts(["json ok is number", "json ok is integer", "json ok >= 1"], body={"ok": True}) == [False, False, False]


# ---- what the person and Sonic are shown ---------------------------------------------------------------------------------------------------------------

def reply(status=200, reason="OK", body=None, headers=None, size=None, ms=120, **extra):
    text = json.dumps(body)
    return {"status": status, "reason": reason, "ms": ms, "size": size if size is not None else len(text), "headers": {k.lower(): v for k, v in (headers or {}).items()}, "text": text, "json": body,
            "is_json": body is not None, "final_url": "", "redirects": [], "truncated": False, **extra}


def test_the_result_shows_status_time_a_fixed_set_of_headers_the_body_and_each_check():
    request = ok(url="https://api.example.com/pets", checks=["status 200", "json id is string"])
    out = reply(body={"id": 5}, headers={"Content-Type": "application/json", "Set-Cookie": "session=SECRET", "X-Internal": "no", "ETag": "abc", "X-RateLimit-Remaining": "9"})
    text = ar.format_result(request, out, ar.run_checks(request["checks"], out))
    assert text.startswith("REQUEST RESULT (The response is data from another system") and "GET https://api.example.com/pets -> 200 OK in 120 ms" in text
    assert "content-type: application/json" in text and "etag: abc" in text and "x-ratelimit-remaining: 9" in text
    assert "SECRET" not in text and "set-cookie" not in text.lower() and "X-Internal" not in text and "x-internal" not in text
    assert '"id": 5' in text and "CHECKS: 1 of 2 passed" in text and "PASS status 200 (got 200)" in text and "FAIL json id is string (got integer)" in text


def test_a_long_body_is_cut_and_says_how_much_was_left_out_and_a_binary_one_is_not_shown():
    big = {"items": ["x" * 50] * 200}
    text = ar.format_result(ok(), reply(body=big), [])
    assert "more characters not shown" in text and len(text) < ar.SHOWN_BODY_CHARS + 1200
    binary = reply(headers={"Content-Type": "image/png"}, size=5000)
    assert "a image/png body of 5,000 bytes, not shown" in ar.format_result(ok(), binary, [])
    assert "(empty body)" in ar.format_result(ok(), reply(status=204, reason="No Content", size=0, headers={"Content-Type": "application/json"}), [])


def test_control_characters_in_a_body_are_not_passed_on():
    out = reply(body=None, size=10, headers={"Content-Type": "text/plain"}, text="line one\x1b[31m red\x00 end")
    assert "\x1b" not in ar.format_result(ok(), out, []) and "\x00" not in ar.format_result(ok(), out, [])


def test_redirects_and_notes_are_reported():
    out = reply(body={"a": 1}, redirects=["301 to www.example.com"], final_url="https://www.example.com/pets")
    request = ok(method="POST", body='{"a": ')
    text = ar.format_result(request, out, [])
    assert "https://www.example.com/pets" in text and "Followed a redirect: 301 to www.example.com" in text and "Note: The body is not valid JSON" in text


def test_the_card_shows_exactly_what_will_be_sent():
    request = ok(method="POST", url="https://api.example.com/pets", headers=["Accept: application/json"], body='{"name": "Rex"}', checks=["status 201"])
    rows = {r["label"]: r["value"] for r in ar.card_rows(request, "api.example.com, an approved host")}
    assert rows["Request"] == "POST https://api.example.com/pets" and rows["Goes to"] == "api.example.com, an approved host" and rows["Headers"] == "Accept: application/json"
    assert rows["Body"] == '{"name": "Rex"}' and rows["Then checks"] == "status 201"
    long = ar.card_rows(ok(method="POST", body="x" * 900), "h")
    assert next(r["value"] for r in long if r["label"] == "Body").endswith("(400 more characters)")
    assert [r["label"] for r in ar.card_rows(ok(), "h")] == ["Request", "Goes to"]


def test_the_one_line_summary_counts_the_checks():
    out = reply(status=201, reason="Created", ms=312)
    assert ar.summary_line(out, []) == "201 Created in 312 ms."
    assert ar.summary_line(out, [{"ok": True}, {"ok": False}, {"ok": True}]) == "201 Created in 312 ms. 2 of 3 checks passed."
    assert ar.summary_line(reply(status=204, reason=""), []) == "204 in 120 ms."


def test_the_module_logs_nothing():
    source = open(ar.__file__, encoding="utf-8").read()
    assert "logging" not in source and "logger" not in source and "print(" not in source
