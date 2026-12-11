"""The look action against a REAL Chrome or Edge on this computer (saapp_runner/browser.py). Skipped where no browser is installed.

These are the tests that prove the safety claims, not just the plumbing: a page that tries to reach outside the machine is stopped, nothing is left behind, and the answer is bounded.
"""
import base64
import glob
import http.server
import os
import socket
import tempfile
import threading
import time

import pytest

from saapp_runner import browser

FOUND = browser.find_browser()
pytestmark = pytest.mark.skipif(FOUND is None, reason="no Chrome or Edge on this computer")

PAGE = b"""<!doctype html><html><head><title>Look test page</title><meta name="viewport" content="width=device-width, initial-scale=1"></head>
<body style="margin:0"><h1>Hello from the page</h1>
<div id="wide" style="width:600px;height:20px;background:#fcc">a box wider than a phone</div>
<script>console.error("boom from the page"); fetch('/missing.json');</script></body></html>"""

NO_VIEWPORT = b"<!doctype html><html><head><title>No viewport</title></head><body><p>plain</p></body></html>"

# A page to act on: a toggle, a labelled box in a form that answers on Enter, and a link to another page of the same server.
STEPS = b"""<!doctype html><html><head><title>Steps page</title></head><body>
<button onclick="this.textContent = this.textContent === 'Agent' ? 'Plan' : 'Agent'">Agent</button>
<form onsubmit="event.preventDefault(); document.getElementById('said').textContent = 'Sent: ' + document.getElementById('box').value;">
<label for="box">Message</label><input id="box" placeholder="Ask Sonic"></form>
<p id="said">Nothing sent</p><a href="/late">Slow page</a></body></html>"""
# Pages that stop and ask with a browser dialog, as SAAPP's own sign-in does (alert) and its delete buttons do (confirm): an open dialog freezes the page, so nothing could be read until it is dealt with.
DIALOGS = b"""<!doctype html><html><head><title>Dialog page</title></head><body>
<button onclick="var yes = confirm('Delete everything?'); document.getElementById('out').textContent = yes ? 'DELETED' : 'kept'; alert('Finished the question');">Delete it</button>
<p id="out">untouched</p></body></html>"""
# A button the page draws a moment after it loads (a sign-in page with an intro does this).
APPEARS_LATER = b"""<!doctype html><title>Appears later</title><body><p id="out">waiting</p>
<script>setTimeout(function () { var b = document.createElement('button'); b.textContent = 'Come in'; b.onclick = function () { document.getElementById('out').textContent = 'came in'; }; document.body.appendChild(b); }, 1500);</script></body>"""
ALERT_ON_LOAD = b"<!doctype html><title>Alert page</title><body><p>the body text</p><script>alert('Authorization failed: unknown profile.');</script></body></html>"
LATE = b'<!doctype html><title>Late parts</title><body><p>before</p><script src="/slowjs"></script><p>after the slow script</p></body>'


class Outside:
    """A server on a non-loopback address of this machine that records every request: a stand-in for the rest of the person's network."""

    def __init__(self, host):
        self.hits = []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                outer.hits.append(self.path)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"secret")

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer((host, 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


def lan_address():
    """An address of this computer that is not loopback, or None."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("10.255.255.255", 1))
            address = sock.getsockname()[0]
    except OSError:
        return None
    return None if address.startswith("127.") else address


@pytest.fixture()
def site():
    outside_host = lan_address()
    outside = Outside("0.0.0.0") if outside_host else None
    state = {"outside": outside, "host": outside_host}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.startswith("/hang/"):
                import time

                time.sleep(float(self.path.rsplit("/", 1)[-1]))     # a picture that takes this many seconds: the page's load event waits for it, as a dev server's first build makes it wait
                self.send_response(200)
                self.send_header("Content-Type", "image/gif")
                self.end_headers()
                self.wfile.write(b"GIF89a\x01\x00\x01\x00\x00\x00\x00;")
                return
            if self.path.startswith("/loads/"):
                seconds = self.path.rsplit("/", 1)[-1]
                body = f'<!doctype html><title>Loading</title><body><p>Some words</p><img src="/hang/{seconds}"></body>'.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path.startswith("/slowjs"):
                import time

                time.sleep(2.5)                      # a script that arrives late: a look must wait for the page a click opened to FINISH loading, not just to start
                self.send_response(200)
                self.send_header("Content-Type", "text/javascript")
                self.end_headers()
                self.wfile.write(b"document.title = 'Script ran';")
                return
            if self.path.startswith("/missing"):
                self.send_response(404)
                self.end_headers()
                return
            if self.path.startswith("/redirect"):
                self.send_response(302)
                self.send_header("Location", "http://example.com/")
                self.end_headers()
                return
            body = NO_VIEWPORT if self.path.startswith("/plain") else APPEARS_LATER if self.path.startswith("/later") else DIALOGS if self.path.startswith("/dialogs") else ALERT_ON_LOAD if self.path.startswith("/alertload") else LATE if self.path.startswith("/late") else STEPS if self.path.startswith("/steps") else PAGE
            if self.path.startswith("/leaky") and outside_host:
                body = (f'<!doctype html><title>Leaky</title><body><img src="http://{outside_host}:{outside.port}/leak.png">'
                        f'<script>fetch("http://{outside_host}:{outside.port}/fetch").catch(() => {{}}); try {{ new WebSocket("ws://{outside_host}:{outside.port}/ws"); }} catch (e) {{}}</script>'
                        f'<p>after</p></body>').encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state["port"] = server.server_address[1]
    yield state
    server.shutdown()
    server.server_close()


def test_it_looks_at_a_local_page_at_phone_size_and_reports_what_it_saw(site):
    result = browser.look(f"http://localhost:{site['port']}/", "phone")
    assert result["ok"] is True, result.get("error")
    assert result["title"] == "Look test page" and "Hello from the page" in result["text"] and result["device"] == "phone" and result["browser"] == FOUND["name"]
    assert result["viewport"] == [390, 844] and result["viewport_meta"] is True and result["layout_width"] >= 600
    assert result["overflow_x"] is True and result["wide_elements"] and result["wide_elements"][0]["el"].startswith("div#wide"), "the 600 px box sticks out of a 390 px window"
    assert any("boom from the page" in line for line in result["console"]) and "404 /missing.json" in result["failed"]
    shot = base64.b64decode(result["screenshot_b64"])
    assert shot[:3] == b"\xff\xd8\xff" and 1000 < len(shot) < 700_000 and result["screenshot_bytes"] == len(shot), "a real JPEG, not too big"


def test_the_same_page_at_desktop_size_does_not_overflow(site):
    result = browser.look(f"http://localhost:{site['port']}/", "desktop")
    assert result["ok"] is True and result["viewport"] == [1280, 800] and result["layout_width"] == 1280 and result["overflow_x"] is False and result["wide_elements"] == []


def test_a_mobile_page_with_no_viewport_tag_is_noticed(site):
    result = browser.look(f"http://localhost:{site['port']}/plain", "phone")
    assert result["ok"] is True and result["viewport_meta"] is False and result["layout_width"] > 390, "such a page is laid out at about 980 px and zoomed out"


@pytest.mark.skipif(lan_address() is None, reason="this computer has no non-loopback address to test against")
def test_a_page_cannot_reach_anything_outside_the_machine_by_any_route(site):
    result = browser.look(f"http://localhost:{site['port']}/leaky", "desktop")
    assert result["ok"] is True and "after" in result["text"]
    assert site["outside"].hits == [], "an image, a fetch and a WebSocket to another address of this computer all got nowhere"
    assert site["host"] in result["blocked"]


def test_a_page_that_redirects_off_the_machine_is_not_followed(site):
    result = browser.look(f"http://localhost:{site['port']}/redirect", "desktop")
    assert result["ok"] is False and "could not be opened" in result["error"]


def test_a_port_with_nothing_on_it_says_so_in_words():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    result = browser.look(f"http://localhost:{port}/", "phone")
    assert result["ok"] is False and "nothing answered on that port" in result["error"] and "Is the server running there?" in result["error"] and "screenshot_b64" not in result


def test_an_address_off_the_machine_never_starts_a_browser():
    before = set(glob.glob(os.path.join(tempfile.gettempdir(), "saapp-look-*")))
    for url in ("http://example.com/", "https://localhost:5173/", "file:///C:/Windows/win.ini"):
        result = browser.look(url, "desktop")
        assert result["ok"] is False and result["error"].startswith("The runner refused it:")
    assert set(glob.glob(os.path.join(tempfile.gettempdir(), "saapp-look-*"))) == before


def test_nothing_is_left_behind_a_throwaway_profile_that_is_deleted_and_no_browser_running(site):
    before = set(glob.glob(os.path.join(tempfile.gettempdir(), "saapp-look-*")))
    result = browser.look(f"http://localhost:{site['port']}/", "phone")
    assert result["ok"] is True
    assert set(glob.glob(os.path.join(tempfile.gettempdir(), "saapp-look-*"))) == before


def test_cancelling_stops_the_look_and_cleans_up(site):
    cancel = threading.Event()
    cancel.set()
    before = set(glob.glob(os.path.join(tempfile.gettempdir(), "saapp-look-*")))
    result = browser.look(f"http://localhost:{site['port']}/", "phone", cancel=cancel)
    assert result["ok"] is False and "Stopped" in result["error"]
    assert set(glob.glob(os.path.join(tempfile.gettempdir(), "saapp-look-*"))) == before


def test_a_look_that_runs_out_of_time_is_stopped_and_cleaned_up(site):
    before = set(glob.glob(os.path.join(tempfile.gettempdir(), "saapp-look-*")))
    result = browser.look(f"http://localhost:{site['port']}/", "phone", timeout=0.05)
    assert result["ok"] is False and result["error"]
    assert set(glob.glob(os.path.join(tempfile.gettempdir(), "saapp-look-*"))) == before


def test_no_browser_gives_a_plain_instruction(monkeypatch, site):
    monkeypatch.setattr(browser, "find_browser", lambda *a, **k: None)
    result = browser.look(f"http://localhost:{site['port']}/", "phone")
    assert result["ok"] is False and "No Chrome or Edge was found" in result["error"]


# ---- every way of writing "this computer" must open (a first version only excluded the name `localhost` from the browser's name lookup rule, so http://127.0.0.1 failed with ERR_NAME_NOT_RESOLVED) ----

class _V6Server(http.server.ThreadingHTTPServer):
    address_family = socket.AF_INET6


def _simple_page_server(server_class, host):
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<!doctype html><title>Loopback ok</title><body><h1>reached</h1></body>")

        def log_message(self, *args):
            pass

    server = server_class((host, 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.mark.parametrize("spelling", ["127.0.0.1", "localhost"])
def test_the_ipv4_address_and_the_name_both_open(spelling):
    server = _simple_page_server(http.server.ThreadingHTTPServer, "127.0.0.1")
    try:
        result = browser.look(f"http://{spelling}:{server.server_address[1]}/", "desktop")
        assert result["ok"] is True, result.get("error")
        assert result["title"] == "Loopback ok" and "reached" in result["text"]
    finally:
        server.shutdown()
        server.server_close()


def test_the_ipv6_loopback_address_opens_too():
    try:
        server = _simple_page_server(_V6Server, "::1")
    except OSError:
        pytest.skip("this computer has no IPv6 loopback")
    try:
        result = browser.look(f"http://[::1]:{server.server_address[1]}/", "desktop")
        assert result["ok"] is True, result.get("error")
        assert result["title"] == "Loopback ok"
    finally:
        server.shutdown()
        server.server_close()


def test_the_launch_flags_exclude_exactly_the_loopback_spellings_and_nothing_else_from_name_lookup():
    import inspect

    source = inspect.getsource(browser._launch)
    rule = source[source.index("--host-resolver-rules="):].split('"')[0]
    assert rule == "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE localhost , EXCLUDE 127.0.0.1 , EXCLUDE [::1] , EXCLUDE ::1"
    assert "--proxy-server=socks5://127.0.0.1:9" in source


# ---- steps on the page inside a session, and the hosts a launch file names --------------------------------------------------------------------

def test_steps_click_type_and_press_like_a_person_and_the_report_is_of_the_page_after_them(site):
    steps = [{"do": "click", "find": "Agent"}, {"do": "type", "find": "Message", "value": "hello there"}, {"do": "press", "key": "Enter"}]
    result = browser.look(f"http://localhost:{site['port']}/steps", "desktop", FOUND, wait_ms=300, actions=steps)
    assert result["ok"], result.get("error")
    assert [a["ok"] for a in result["actions"]] == [True, True, True]
    assert "Plan" in result["text"] and "Sent: hello there" in result["text"] and "Agent" not in result["text"]


def test_a_dialog_the_page_opens_is_dismissed_never_accepted_and_what_it_said_is_reported(site):
    result = browser.look(f"http://localhost:{site['port']}/dialogs", "desktop", FOUND, wait_ms=300, actions=[{"do": "click", "find": "Delete it"}])
    assert result["ok"], result.get("error")
    assert "kept" in result["text"] and "DELETED" not in result["text"], "a confirm is answered No: a delete button must never be pressed through by a look"
    said = " | ".join(result["console"])
    assert "Delete everything?" in said and "Finished the question" in said and "dismissed" in said


def test_a_step_waits_for_a_button_the_page_draws_a_moment_after_it_loads(site):
    result = browser.look(f"http://localhost:{site['port']}/later", "desktop", FOUND, wait_ms=200, actions=[{"do": "click", "find": "Come in"}])
    assert result["ok"], result.get("error")
    assert result["actions"][0]["ok"], result["actions"]
    assert "came in" in result["text"]


def test_a_step_that_can_never_work_does_not_wait_for_the_element_a_bad_selector_fails_at_once(site):
    started = time.monotonic()
    result = browser.look(f"http://localhost:{site['port']}/later", "desktop", FOUND, wait_ms=200, actions=[{"do": "click", "selector": "div["}])
    assert result["ok"] and not result["actions"][0]["ok"] and "not valid" in result["actions"][0]["note"]
    assert time.monotonic() - started < browser.FIND_WAIT_SECONDS + 3, "a bad selector is not something that appears later"


def test_a_page_that_opens_a_dialog_while_it_loads_is_still_read_and_says_what_the_dialog_said(site):
    result = browser.look(f"http://localhost:{site['port']}/alertload", "desktop", FOUND, wait_ms=300)
    assert result["ok"], result.get("error")
    assert "the body text" in result["text"]
    assert any("Authorization failed: unknown profile." in line for line in result["console"])


def test_a_step_that_finds_nothing_stops_the_rest_and_says_why(site):
    steps = [{"do": "click", "find": "No such button"}, {"do": "click", "find": "Agent"}]
    result = browser.look(f"http://localhost:{site['port']}/steps", "desktop", FOUND, wait_ms=300, actions=steps)
    assert result["ok"] and result["actions"][0] == {"step": "click 'No such button'", "ok": False, "note": "nothing visible on the page matches it"}
    assert result["actions"][1]["ok"] is False and "earlier step failed" in result["actions"][1]["note"] and "Agent" in result["text"], "the second click never happened"


def test_a_click_that_opens_another_page_waits_for_it_and_reports_that_page(site):
    result = browser.look(f"http://localhost:{site['port']}/steps", "desktop", FOUND, wait_ms=200, actions=[{"do": "click", "find": "Slow page"}])
    assert result["ok"] and result["actions"][0]["ok"] and result["final_url"].endswith("/late")
    assert result["title"] == "Script ran" and "after the slow script" in result["text"], "the page the click opened is reported once it has finished loading"


def test_steps_that_break_the_rules_never_start_a_browser(monkeypatch, site):
    monkeypatch.setattr(browser, "_launch", lambda *a, **k: (_ for _ in ()).throw(AssertionError("a browser was started")))
    result = browser.look(f"http://localhost:{site['port']}/steps", "desktop", FOUND, actions=[{"do": "eval", "value": "alert(1)"}])
    assert result["ok"] is False and result["error"].startswith("The runner refused it:")
    result = browser.look(f"http://localhost:{site['port']}/steps", "desktop", FOUND, hosts=["*.example.com"])
    assert result["ok"] is False and result["error"].startswith("The runner refused it:")


def test_named_hosts_get_through_both_walls_and_nothing_else_does(monkeypatch, tmp_path):
    started = []

    class Stop(Exception):
        pass

    def popen(args, **kwargs):
        started.append(args)
        raise Stop()

    monkeypatch.setattr(browser.subprocess, "Popen", popen)
    for hosts in ([], ["x.clerk.accounts.dev", "fonts.example.com"]):
        with pytest.raises(Stop):
            browser._launch("chrome", tmp_path, hosts)
    plain, named = started
    rule = lambda args: next(a for a in args if a.startswith("--host-resolver-rules="))
    assert not any(a.startswith("--proxy-bypass-list") for a in plain) and rule(plain).endswith("EXCLUDE ::1")
    assert rule(named) == rule(plain) + " , EXCLUDE x.clerk.accounts.dev , EXCLUDE fonts.example.com"
    assert "--proxy-bypass-list=x.clerk.accounts.dev;fonts.example.com" in named and "--proxy-server=socks5://127.0.0.1:9" in named and named[-1] == "about:blank"


def test_a_page_still_loading_when_the_look_runs_out_of_time_is_read_but_said_to_be_unfinished(site):
    result = browser.look(f"http://localhost:{site['port']}/loads/60", "desktop", FOUND, timeout=8.0)
    assert result["ok"] and result["still_loading"] is True and "Some words" in result["text"]
    done = browser.look(f"http://localhost:{site['port']}/plain", "desktop", FOUND)
    assert done["ok"] and done["still_loading"] is False


def test_a_slow_first_load_is_waited_for_as_long_as_the_look_allows_not_cut_at_fifteen_seconds(site):
    result = browser.look(f"http://localhost:{site['port']}/loads/17", "desktop", FOUND)
    assert result["ok"] and result["still_loading"] is False, "a dev server's first build can take this long"
    assert result["duration"] < browser.localpage.LOOK_SECONDS + 5
