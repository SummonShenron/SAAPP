"""The server's half of the browser extension (backend/utils/browser_extension.py and /api/extension/*): connecting a browser from the chat page, and the one page it has shared."""
import ast
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.auth import isolation_auth as ia
from backend.tests.fake_runner_db import FakeDB
from backend.tests.import_app import import_app
from backend.utils import browser_extension as ext
from backend.utils import rate_limit, runner_jobs, self_counters

app_module = import_app()
ROOT = Path(__file__).resolve().parents[2]
ADMIN, OTHER = "jack@example.com", "alice@example.com"
NOW = datetime.now(timezone.utc)
PAGE = {"url": "https://www.reddit.com/r/python/comments/abc/title/?token=s3cret#top", "title": "A thread\nabout  typing", "text": "First post\r\n\r\n\r\nA   reply", "question": "what do they say?"}


def connect(db, username=ADMIN, now=NOW):
    """A connected browser, the way the chat page and the extension do it: a code, traded once. Returns (the key's record, the key)."""
    made = ext.exchange_code(db, ext.create_code(db, username, now)["code"], now)
    return ext.authenticate(db, made["key"]), made["key"]


# ---- connecting ---------------------------------------------------------------------------------------------------------------------------------------------

def test_the_code_is_traded_once_for_a_key_that_is_kept_only_as_a_hash():
    db = FakeDB()
    code = ext.create_code(db, ADMIN, NOW)["code"]
    made = ext.exchange_code(db, code, NOW)
    record = ext.authenticate(db, made["key"])
    assert record["username"] == ADMIN and record["_id"] == made["key_id"] == ext.key_ids(db, ADMIN)[0]
    stored = str(db[ext.KEYS].docs) + str(db[ext.PAIRINGS].docs)
    assert made["key"].split(".")[1] not in stored and code not in stored
    with pytest.raises(ext.Refused) as again:
        ext.exchange_code(db, code, NOW)
    assert again.value.code == "bad_code"


def test_a_code_lasts_two_minutes_and_a_new_one_replaces_it():
    db = FakeDB()
    old = ext.create_code(db, ADMIN, NOW)["code"]
    late = NOW + timedelta(seconds=ext.CODE_SECONDS)
    with pytest.raises(ext.Refused):
        ext.exchange_code(db, old, late)
    first = ext.create_code(db, ADMIN, NOW)["code"]
    second = ext.create_code(db, ADMIN, NOW)["code"]
    someone_elses = ext.create_code(db, OTHER, NOW)["code"]
    with pytest.raises(ext.Refused):
        ext.exchange_code(db, first, NOW)
    assert ext.exchange_code(db, second, NOW)["key"] and ext.exchange_code(db, someone_elses, NOW)["key"]
    for junk in ("", None, "nope", "x" * 500):
        with pytest.raises(ext.Refused):
            ext.exchange_code(db, junk, NOW)


def test_only_the_right_secret_of_a_live_key_gets_in():
    db = FakeDB()
    record, key = connect(db)
    for wrong in ("", None, record["_id"], f"{record['_id']}.wrong", f"nope.{key.split('.')[1]}", "x" * 300):
        assert ext.authenticate(db, wrong) is None, wrong
    assert ext.authenticate(db, f"  {key} ")["_id"] == record["_id"]


def test_connecting_a_sixth_browser_drops_the_oldest_instead_of_failing():
    db = FakeDB()
    keys = [connect(db, now=NOW + timedelta(seconds=i))[1] for i in range(ext.MAX_BROWSERS + 1)]
    assert ext.authenticate(db, keys[0]) is None
    assert all(ext.authenticate(db, key) for key in keys[1:]) and len(ext.key_ids(db, ADMIN)) == ext.MAX_BROWSERS


def test_disconnecting_ends_their_keys_page_and_code_and_nobody_elses():
    db = FakeDB()
    record, key = connect(db)
    theirs, their_key = connect(db, OTHER)
    ext.share_page(db, record, PAGE, NOW)
    ext.share_page(db, theirs, PAGE, NOW)
    waiting = ext.create_code(db, ADMIN, NOW)["code"]
    assert ext.disconnect(db, ADMIN) == 1
    assert ext.authenticate(db, key) is None and ext.key_ids(db, ADMIN) == [] and ext.waiting_page(db, ADMIN, NOW) is None
    with pytest.raises(ext.Refused):
        ext.exchange_code(db, waiting, NOW)
    assert ext.authenticate(db, their_key) and ext.waiting_page(db, OTHER, NOW)


# ---- the shared page ----------------------------------------------------------------------------------------------------------------------------------------

def test_the_page_is_cleaned_and_the_address_keeps_nothing_that_could_be_a_secret():
    db = FakeDB()
    record, _ = connect(db)
    summary = ext.share_page(db, record, PAGE, NOW)
    assert summary == {"id": db[ext.PAGES].docs[ADMIN]["id"], "url": "https://www.reddit.com/r/python/comments/abc/title/", "title": "A thread about typing", "question": "what do they say?",
                       "chars": len("First post\nA reply"), "shared_at": NOW.isoformat()}
    assert db[ext.PAGES].docs[ADMIN]["text"] == "First post\nA reply"
    assert ext.clean_address("https://me:pw@example.com:8443/a?b=1#c") == "https://example.com:8443/a"
    for no in ("edge://extensions", "chrome://settings", "file:///C:/secrets.txt", "javascript:alert(1)", "data:text/html,x", "", None, "https://", "http://[bad", "https://x:99999/"):
        assert ext.clean_address(no) == "", no
    assert ext.clean_text("a\x00b\u202ec\td") == "abc d"


def test_long_fields_are_cut():
    db = FakeDB()
    record, _ = connect(db)
    summary = ext.share_page(db, record, {"url": "https://example.com/" + "p" * 900, "title": "t" * 900, "text": "w" * (ext.TEXT_CHARS + 500), "question": "q" * 900}, NOW)
    assert (len(summary["url"]), len(summary["title"]), summary["chars"], len(summary["question"])) == (ext.ADDRESS_CHARS, ext.TITLE_CHARS, ext.TEXT_CHARS, ext.QUESTION_CHARS)


def test_a_page_that_cannot_be_shared_is_refused_and_keeps_nothing():
    db = FakeDB()
    record, _ = connect(db)
    for body, words in (({"url": "edge://settings", "text": "x"}, "http"), ({"url": "https://example.com", "text": " \n "}, "no text"), ({}, "http")):
        with pytest.raises(ext.Refused, match=words) as refused:
            ext.share_page(db, record, body, NOW)
        assert refused.value.code == "bad_page"
    assert db[ext.PAGES].docs == {}


def test_one_page_waits_for_each_person_and_it_expires():
    db = FakeDB()
    record, _ = connect(db)
    ext.share_page(db, record, PAGE, NOW)
    ext.share_page(db, record, {"url": "https://example.com/second", "text": "newer"}, NOW)
    page = ext.waiting_page(db, ADMIN, NOW)
    assert page["url"] == "https://example.com/second" and page["title"] == "" and page["question"] == "" and len(db[ext.PAGES].docs) == 1
    assert "text" not in page, "the chat page is never sent the words"
    assert ext.waiting_page(db, OTHER, NOW) is None
    assert ext.waiting_page(db, ADMIN, NOW + timedelta(minutes=ext.PAGE_MINUTES) - timedelta(seconds=1))
    assert ext.waiting_page(db, ADMIN, NOW + timedelta(minutes=ext.PAGE_MINUTES)) is None
    ext.dismiss_page(db, ADMIN)
    assert ext.waiting_page(db, ADMIN, NOW) is None


def test_a_browser_can_share_only_so_often():
    db = FakeDB()
    record, key = connect(db)
    for _ in range(ext.SHARES_PER_HOUR):
        ext.share_page(db, ext.authenticate(db, key), PAGE, NOW)
    with pytest.raises(ext.Refused) as refused:
        ext.share_page(db, ext.authenticate(db, key), PAGE, NOW)
    assert refused.value.code == "too_many"
    assert ext.share_page(db, ext.authenticate(db, key), PAGE, NOW + timedelta(hours=1, seconds=1))


def test_who_may_use_it(monkeypatch):
    monkeypatch.delenv("BROWSER_EXTENSION_EVERYONE", raising=False)
    assert ext.allowed(True) and not ext.allowed(False)
    monkeypatch.setenv("BROWSER_EXTENSION_EVERYONE", " True ")
    assert ext.allowed(False)


# ---- the endpoints, through the real app --------------------------------------------------------------------------------------------------------------------

@pytest.fixture()
def server(monkeypatch):
    db, counted = FakeDB(), []
    monkeypatch.delenv("BROWSER_EXTENSION_EVERYONE", raising=False)
    monkeypatch.setenv("RATE_AUTH_PER_MIN", "1000")
    monkeypatch.setattr(app_module, "get_db", lambda: db)
    monkeypatch.setattr(app_module, "load_directory", lambda: {})
    monkeypatch.setattr(app_module, "is_global_admin", lambda directory, username: username == ADMIN)
    monkeypatch.setattr(app_module, "record_turn_counts", lambda counts: counted.append(counts))
    who = {"sub": ADMIN}
    app_module.app.dependency_overrides[ia.get_current_user] = lambda: dict(who)
    yield TestClient(app_module.app, raise_server_exceptions=False), db, counted, who
    app_module.app.dependency_overrides.clear()


def bearer(key):
    return {"Authorization": f"Bearer {key}"}


def test_the_whole_flow_from_the_chat_page_to_a_waiting_page_and_back_out(server):
    client, _, counted, _ = server
    assert client.get("/api/extension").json() == {"available": True, "browsers": [], "page": None}
    code = client.post("/api/extension/pairing").json()["code"]
    made = client.post("/api/extension/pair", json={"code": code}).json()
    shared = client.post("/api/extension/page", json=PAGE, headers=bearer(made["key"]))
    assert shared.status_code == 200 and shared.json()["page"]["title"] == "A thread about typing"
    status = client.get("/api/extension").json()
    assert status["browsers"] == [made["key_id"]] and status["page"]["question"] == "what do they say?" and "First post" not in str(status)
    assert client.delete("/api/extension/page").json() == {"page": None} and client.get("/api/extension").json()["page"] is None
    assert client.post("/api/extension/disconnect").json() == {"browsers": [], "page": None}
    assert client.post("/api/extension/page", json=PAGE, headers=bearer(made["key"])).status_code == 401
    assert counted == [{"extension_paired": 1}, {"extension_page_shared": 1}]


def test_refusals_are_said_in_words_and_counted(server):
    client, db, counted, _ = server
    bad_code = client.post("/api/extension/pair", json={"code": "nope"})
    assert bad_code.status_code == 400 and "Press Connect again" in bad_code.json()["detail"] and counted == []
    _, key = connect(db)
    refused = client.post("/api/extension/page", json={"url": "edge://settings", "text": "x"}, headers=bearer(key))
    assert refused.status_code == 400 and "http" in refused.json()["detail"]
    assert counted == [{"extension_page_refused": 1}]


def test_an_account_it_is_not_switched_on_for_can_neither_connect_nor_share_but_can_still_disconnect(server, monkeypatch):
    client, db, counted, who = server
    _, key = connect(db, OTHER)
    who["sub"] = OTHER
    assert client.get("/api/extension").json() == {"available": False, "browsers": [], "page": None}
    assert client.post("/api/extension/pairing").status_code == 403
    assert client.post("/api/extension/page", json=PAGE, headers=bearer(key)).status_code == 403
    assert db[ext.PAGES].docs == {} and counted == []
    assert client.post("/api/extension/disconnect").status_code == 200 and ext.authenticate(db, key) is None
    monkeypatch.setenv("BROWSER_EXTENSION_EVERYONE", "true")
    assert client.post("/api/extension/pairing").status_code == 200


def test_the_shared_guest_is_turned_away_from_every_member_endpoint(server):
    client, _, _, who = server
    who["sub"] = "guest-recruiter@example.com"
    for method, path in (("GET", "/api/extension"), ("POST", "/api/extension/pairing"), ("DELETE", "/api/extension/page"), ("POST", "/api/extension/disconnect")):
        assert client.request(method, path).status_code == 403, path


def test_an_extension_key_is_not_a_runner_key_and_a_runner_key_is_not_an_extension_key(server):
    client, db, _, _ = server
    _, extension_key = connect(db)
    runner_key = runner_jobs.exchange_pairing(db, runner_jobs.create_pairing(db, ADMIN, "laptop", NOW)["code"], NOW)["key"]
    assert client.get("/api/runner/next?wait=0", headers=bearer(extension_key)).status_code == 401
    assert client.post("/api/extension/page", json=PAGE, headers=bearer(runner_key)).status_code == 401
    assert client.get("/api/runner/next?wait=0", headers=bearer(runner_key)).status_code == 200
    assert client.post("/api/extension/page", json=PAGE, headers=bearer(extension_key)).status_code == 200
    assert client.post("/api/extension/page", json=PAGE).status_code == 401


def test_guessing_codes_is_held_to_the_sign_in_rate_limit():
    assert rate_limit.classify("POST", "/api/extension/pair", []) == "auth"


def test_the_counters_exist_and_nothing_here_logs():
    assert set(self_counters.EXTENSION_KEYS) <= self_counters.KEYS
    tree = ast.parse((ROOT / "backend/utils/browser_extension.py").read_text(encoding="utf-8"))
    imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    calls = {node.func.id for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
    assert "logging" not in imported and "print" not in calls
