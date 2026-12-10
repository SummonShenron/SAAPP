"""The admin's list of hosts Sonic may send changes to (backend/utils/http_hosts.py) and its endpoints (app.py: /api/admin/http-hosts): exact public host names only, one global list that only a
Global_Admin edits, and nothing a conversation says can change it."""
import pytest
from fastapi.testclient import TestClient

from backend.auth import isolation_auth as ia
from backend.tests.fake_runner_db import FakeDB
from backend.tests.import_app import import_app
from backend.utils import http_hosts as hh

app_module = import_app()


# ---- the names ------------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, host", [("api.example.com", "api.example.com"), ("  API.Example.COM  ", "api.example.com"), ("https://api.example.com/v1/pets?x=1", "api.example.com"),
                                        ("http://api.example.com", "api.example.com"), ("api.example.com.", "api.example.com"), ("my-api.sub.example.co.uk", "my-api.sub.example.co.uk")])
def test_a_pasted_address_is_reduced_to_its_host_name(text, host):
    assert hh.normalize_host(text) == (host, "")


@pytest.mark.parametrize("text, why", [("", "Enter a host"), (None, "Enter a host"), ("*.example.com", "wildcards"), ("api.example.com:8443", "no port"), ("user@api.example.com", "no user name"),
                                       ("127.0.0.1", "not an IP"), ("::1", "no port"), ("10.0.0.5", "not an IP"), ("localhost", "not a public host name"), ("intranet", "not a public host name"),
                                       ("exa mple.com", "not a public host name"), ("-bad.example.com", "not a public host name"), ("a.b", "not a public host name"), ("example.c", "not a public host name"),
                                       ("x" * 300 + ".com", "not a public host name"), ("ex_ample.com", "not a public host name")])
def test_what_is_not_an_exact_public_host_name_is_refused_with_the_reason(text, why):
    host, problem = hh.normalize_host(text)
    assert host == "" and why in problem


# ---- the list -------------------------------------------------------------------------------------------------------------------------------------------

def test_a_host_is_added_listed_found_and_removed():
    db = FakeDB()
    record, problem = hh.add_host(db, "https://API.example.com/x", "  our   test API ", "admin@example.com")
    assert problem == "" and record["host"] == "api.example.com" and record["note"] == "our test API" and record["added_by"] == "admin@example.com" and record["added_at"]
    assert hh.is_listed(db, "api.example.com") and not hh.is_listed(db, "other.example.com") and not hh.is_listed(db, "") and not hh.is_listed(db, "sub.api.example.com")
    assert [r["host"] for r in hh.list_hosts(db)] == ["api.example.com"] and "_id" not in hh.list_hosts(db)[0]
    assert hh.remove_host(db, "API.example.com") is True and hh.list_hosts(db) == [] and hh.remove_host(db, "api.example.com") is False and hh.remove_host(db, "") is False


def test_adding_a_host_again_updates_its_note_and_does_not_double_it():
    db = FakeDB()
    hh.add_host(db, "api.example.com", "first", "a")
    record, problem = hh.add_host(db, "api.example.com", "second", "b")
    assert problem == "" and record["note"] == "second" and record["added_by"] == "a" and len(hh.list_hosts(db)) == 1


def test_a_bad_host_adds_nothing_and_the_list_has_a_limit():
    db = FakeDB()
    assert hh.add_host(db, "localhost", "", "a") == (None, "That is not a public host name (it needs a domain like api.example.com).") and hh.list_hosts(db) == []
    for i in range(hh.MAX_HOSTS):
        assert hh.add_host(db, f"h{i}.example.com", "", "a")[0]
    record, problem = hh.add_host(db, "one-more.example.com", "", "a")
    assert record is None and "holds 100 hosts" in problem and len(hh.list_hosts(db)) == hh.MAX_HOSTS
    assert hh.add_host(db, "h3.example.com", "new note", "a")[0]["note"] == "new note", "an existing host can still be edited when the list is full"


def test_a_note_is_kept_short():
    db = FakeDB()
    assert len(hh.add_host(db, "api.example.com", "n" * 500, "a")[0]["note"]) == hh.MAX_NOTE


def test_nothing_about_a_conversation_can_reach_the_list():
    import ast

    for path in ("backend/services/agent_workflow.py", "backend/services/api_request_service.py", "backend/utils/api_requests.py"):
        tree = ast.parse(open(path, encoding="utf-8").read())
        called = {n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
        assert not ({"add_host", "remove_host"} & called), f"{path} must never add to or remove from the list"


# ---- the endpoints --------------------------------------------------------------------------------------------------------------------------------------

@pytest.fixture()
def db(monkeypatch):
    fake = FakeDB()
    monkeypatch.setattr(app_module, "get_db", lambda: fake)
    return fake


@pytest.fixture()
def admin():
    app_module.app.dependency_overrides[app_module.require_global_admin] = lambda: {"sub": "admin@example.com"}
    yield TestClient(app_module.app, raise_server_exceptions=False)
    app_module.app.dependency_overrides.clear()


def test_an_admin_lists_adds_updates_and_removes_hosts(admin, db):
    assert admin.get("/api/admin/http-hosts").json() == {"hosts": [], "max": hh.MAX_HOSTS}
    added = admin.post("/api/admin/http-hosts", json={"host": "https://api.example.com/v1", "note": "our test API"})
    assert added.status_code == 200 and added.json()["host"] == "api.example.com" and added.json()["added_by"] == "admin@example.com"
    assert [h["host"] for h in admin.get("/api/admin/http-hosts").json()["hosts"]] == ["api.example.com"]
    assert admin.post("/api/admin/http-hosts", json={"host": "api.example.com", "note": "renamed"}).json()["note"] == "renamed"
    assert admin.delete("/api/admin/http-hosts/api.example.com").json() == {"removed": True}
    assert admin.get("/api/admin/http-hosts").json()["hosts"] == [] and admin.delete("/api/admin/http-hosts/api.example.com").status_code == 404


def test_a_host_that_is_not_a_public_name_is_a_400_with_the_reason(admin, db):
    for bad, word in (("localhost", "public host name"), ("10.0.0.1", "IP address"), ("*.example.com", "wildcards"), ("a.example.com:81", "no port")):
        answer = admin.post("/api/admin/http-hosts", json={"host": bad})
        assert answer.status_code == 400 and word in answer.json()["detail"], bad
    assert admin.post("/api/admin/http-hosts", json={"host": ""}).status_code == 422
    assert hh.list_hosts(db) == []


def test_only_a_global_admin_may_touch_the_list(monkeypatch, db):
    monkeypatch.setattr(app_module, "is_global_admin", lambda directory, sub: False)
    monkeypatch.setattr(app_module, "load_directory", lambda: {})
    app_module.app.dependency_overrides[ia.get_current_user] = lambda: {"sub": "alice@example.com", "email": "alice@example.com"}
    try:
        client = TestClient(app_module.app, raise_server_exceptions=False)
        assert client.get("/api/admin/http-hosts").status_code == 403
        assert client.post("/api/admin/http-hosts", json={"host": "api.example.com"}).status_code == 403
        assert client.delete("/api/admin/http-hosts/api.example.com").status_code == 403
        assert hh.list_hosts(db) == []
    finally:
        app_module.app.dependency_overrides.clear()


def test_the_admin_endpoints_log_no_host_name(admin, db, caplog):
    with caplog.at_level("INFO", logger="SASS Logger"):
        admin.post("/api/admin/http-hosts", json={"host": "secret-name.example.com", "note": "private note"})
        admin.delete("/api/admin/http-hosts/secret-name.example.com")
    assert "secret-name" not in caplog.text and "private note" not in caplog.text and "approved a host" in caplog.text and "removed a host" in caplog.text
