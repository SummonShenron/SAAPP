"""API requests to a server on this computer ("http" jobs, localhttp.py and loop.py): the runner checks the request again whatever SAAPP sends, sends a read at once, asks in a window here before a
request that changes something, never follows a redirect or uses a proxy, cuts a big answer, and reports what really came back. A real HTTP server on 127.0.0.1 answers."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from saapp_runner import confirm, localhttp
from saapp_runner.loop import Runner


class FakeClient:
    def __init__(self):
        self.reported = []

    def hello(self, projects, status="", launch="", request_results=None, browser=""):
        return {"ok": True}

    def next_job(self, wait=25):
        return None

    def heartbeat(self, job_id, output=""):
        return {}

    def result(self, job_id, payload):
        self.reported.append((job_id, payload))
        return {"ok": True}


class FakeAsk:
    """The window on the person's computer: answers at once and remembers what it was asked."""

    def __init__(self, answer="chosen"):
        self.answer, self.asked = answer, []

    def __call__(self, line, notes):
        self.asked.append((line, list(notes)))
        return self

    def poll(self):
        return {"result": self.answer}

    def cancel(self):
        pass


def make(root, asker=None, rules=None):
    said = []
    client = FakeClient()
    runner = Runner(client, root, {}, say=said.append, poll_wait=0, heartbeat_every=0.2, asker=asker, rules_provider=(lambda: rules) if rules is not None else (lambda: confirm.Rules()))
    return runner, client, said


def reported(client):
    return client.reported[0][1]


class Handler(BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *args):
        pass

    def _answer(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode() if length else ""
        Handler.seen.append({"method": self.command, "path": self.path, "headers": dict(self.headers), "body": body})
        if self.path.startswith("/redirect"):
            self.send_response(302)
            self.send_header("Location", "http://example.com/elsewhere")
            self.end_headers()
            return
        if self.path.startswith("/big"):
            data = b"x" * (localhttp.MAX_RESPONSE_BYTES + 5000)
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if self.path.startswith("/missing"):
            data = b'{"error": "no such pet"}'
            self.send_response(404)
        else:
            data = json.dumps({"id": "a1", "method": self.command, "got": body}).encode()
            self.send_response(201 if self.command == "POST" else 200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Pet", "rex")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_OPTIONS = _answer


@pytest.fixture()
def api():
    Handler.seen = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


@pytest.fixture()
def root(tmp_path):
    folder = tmp_path / "myapp"
    folder.mkdir()
    return folder


def http_job(url, method="GET", klass="read", **extra):
    return {"job_id": "j1", "kind": "http", "check": "http", "project_id": "", "method": method, "url": url, "class": klass, **extra}


# ---- the rules -----------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("job, why", [
    ({"method": "TRACE", "url": "http://localhost:8000/"}, "method"), ({"method": "GET", "url": "https://localhost:8000/"}, "only http"),
    ({"method": "GET", "url": "http://example.com/"}, "only pages on this computer"), ({"method": "GET", "url": "http://localhost.evil.com:8000/"}, "only pages on this computer"),
    ({"method": "GET", "url": "http://192.168.1.5:8000/"}, "only pages on this computer"), ({"method": "GET", "url": "http://u:p@localhost:8000/"}, "user name"),
    ({"method": "GET", "url": "http://localhost:8000/", "body": "x"}, "carries no body"), ({"method": "POST", "url": "http://localhost:8000/", "body": "x" * 20_001}, "over"),
    ({"method": "POST", "url": "http://localhost:8000/", "body": {"a": 1}}, "must be text"), ({"method": "GET", "url": "http://localhost:8000/", "headers": {"Bad Name": "x"}}, "plain"),
    ({"method": "GET", "url": "http://localhost:8000/", "headers": {"X-A": "a\nb"}}, "plain"), ({"method": "GET", "url": "http://localhost:8000/", "headers": {f"X-{i}": "1" for i in range(21)}}, "at most"),
])
def test_a_request_the_runner_will_not_send_is_refused_with_the_reason(job, why):
    with pytest.raises(localhttp.RequestRefused, match=why):
        localhttp.clean_request(job)


def test_headers_the_client_sets_itself_are_never_taken_from_the_job():
    request = localhttp.clean_request({"method": "GET", "url": "http://localhost:8000/a?x=1", "headers": {"Host": "evil.com", "Content-Length": "9", "Proxy-Authorization": "x", "Accept": "a"}})
    assert request == {"method": "GET", "url": "http://localhost:8000/a?x=1", "headers": {"Accept": "a"}, "body": None}


# ---- sending -----------------------------------------------------------------------------------------------------------------------------------------

def test_a_read_is_sent_at_once_and_reported_with_status_headers_and_body(root, api):
    runner, client, said = make(root, asker=FakeAsk())
    runner.handle(http_job(f"{api}/pets?limit=2", headers={"Accept": "application/json"}))
    result = reported(client)
    answer = result["http"]
    assert result["exit_code"] == 0 and answer["status"] == 200 and json.loads(answer["text"])["method"] == "GET" and ["X-Pet", "rex"] in answer["headers"] and answer["truncated"] is False
    assert Handler.seen[0]["path"] == "/pets?limit=2" and Handler.seen[0]["headers"]["Accept"] == "application/json" and Handler.seen[0]["headers"]["User-Agent"].startswith("saapp-runner/")
    assert not any("pets" in line or "127.0.0.1" in line for line in said), "the log names no address"


def test_an_error_status_is_still_the_servers_answer(root, api):
    runner, client, _ = make(root)
    runner.handle(http_job(f"{api}/missing"))
    assert reported(client)["exit_code"] == 0 and reported(client)["http"]["status"] == 404 and "no such pet" in reported(client)["http"]["text"]


def test_a_redirect_is_reported_never_followed(root, api):
    runner, client, _ = make(root)
    runner.handle(http_job(f"{api}/redirect"))
    answer = reported(client)["http"]
    assert answer["status"] == 302 and ["Location", "http://example.com/elsewhere"] in answer["headers"] and len(Handler.seen) == 1


def test_a_big_answer_is_cut(root, api):
    runner, client, _ = make(root)
    runner.handle(http_job(f"{api}/big"))
    answer = reported(client)["http"]
    assert answer["truncated"] is True and answer["size"] == localhttp.MAX_RESPONSE_BYTES and len(answer["text"]) == localhttp.MAX_RESPONSE_BYTES


def test_a_huge_answer_is_never_read_past_the_cap():
    asked = []

    class Endless:
        status, reason, headers = 200, "OK", {}

        def getheaders(self):
            return []

        def read(self, amount=None):
            asked.append(amount)
            return b"x" * (amount if amount is not None else 50_000_000)

        def close(self):
            pass

    class Opener:
        def open(self, wire, timeout=None):
            return Endless()

    sent = localhttp.send({"method": "GET", "url": "http://localhost:8000/", "headers": {}, "body": None}, opener=Opener())
    assert asked == [localhttp.MAX_RESPONSE_BYTES + 1] and sent["truncated"] is True and sent["size"] == localhttp.MAX_RESPONSE_BYTES


def test_nothing_listening_is_a_plain_sentence(root):
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    runner, client, _ = make(root, asker=FakeAsk())
    runner.handle(http_job(f"http://127.0.0.1:{port}/x", method="POST", klass="change", body="{}"))
    assert reported(client)["exit_code"] is None and "Nothing answered" in reported(client)["error"] and "Nothing was sent" in reported(client)["error"]


def test_a_proxy_setting_is_ignored(root, api, monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    runner, client, _ = make(root)
    runner.handle(http_job(f"{api}/pets"))
    assert reported(client)["http"]["status"] == 200


# ---- a request that changes something --------------------------------------------------------------------------------------------------------------

def test_a_write_is_asked_about_here_first_then_sent(root, api):
    asker = FakeAsk("chosen")
    runner, client, _ = make(root, asker=asker)
    runner.handle(http_job(f"{api}/pets", method="POST", klass="change", body='{"name": "Rex"}'))
    (shown, notes), = asker.asked
    assert shown.startswith(f"POST {api}/pets") and '{"name": "Rex"}' in shown and "change data" in notes[0]
    assert reported(client)["http"]["status"] == 201 and Handler.seen[0]["body"] == '{"name": "Rex"}' and Handler.seen[0]["headers"]["Content-Type"] == "application/json"


def test_a_no_in_the_window_sends_nothing(root, api):
    runner, client, _ = make(root, asker=FakeAsk("declined"))
    runner.handle(http_job(f"{api}/pets", method="DELETE", klass="change"))
    assert reported(client)["exit_code"] is None and "said no" in reported(client)["error"] and Handler.seen == []


def test_a_write_with_no_window_is_refused(root, api):
    runner, client, _ = make(root, asker=None)
    runner.handle(http_job(f"{api}/pets", method="PUT", klass="change", body="{}"))
    assert "cannot show the window" in reported(client)["error"] and Handler.seen == []


def test_a_write_the_card_called_a_read_is_refused(root, api):
    asker = FakeAsk()
    runner, client, _ = make(root, asker=asker)
    runner.handle(http_job(f"{api}/pets", method="PATCH", klass="read", body="{}"))
    assert "only reading" in reported(client)["error"] and Handler.seen == [] and asker.asked == []


def test_a_read_is_never_asked_about(root, api):
    asker = FakeAsk()
    runner, client, _ = make(root, asker=asker)
    runner.handle(http_job(f"{api}/pets", method="HEAD"))
    assert asker.asked == [] and reported(client)["http"]["status"] == 200


def test_the_person_can_turn_the_question_off_on_this_computer(root, api):
    asker = FakeAsk()
    runner, client, _ = make(root, asker=asker, rules=confirm.Rules(confirm_changes=False))
    runner.handle(http_job(f"{api}/pets", method="POST", klass="change", body="{}"))
    assert asker.asked == [] and reported(client)["http"]["status"] == 201


def test_a_refused_address_reaches_nothing(root, api):
    runner, client, _ = make(root)
    runner.handle(http_job("http://example.com/pets"))
    assert reported(client)["exit_code"] is None and reported(client)["error"].startswith("The runner refused it: only pages on this computer")
