"""Variables, secrets and saved requests for Sonic's request tool (backend/utils/api_collection.py, api_request_service.py, the api_saved tool, and the Integrations page's endpoints).
What matters most: a secret is never stored readable, never shown to Sonic or the page, goes only to its own host, never follows a redirect, and is blanked out of anything that comes back;
a credential can never be written out or slipped in through a plain variable; and a value saved from a response is kept as plain data for the next request."""
import asyncio

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from backend.auth import isolation_auth as ia
from backend.services import agent_workflow as aw
from backend.services import api_request_service as svc
from backend.services import change_cards as cards
from backend.tests.fake_runner_db import FakeDB
from backend.tests.import_app import import_app
from backend.tests.test_api_request_service import HOST, URL, Resp, approve, keys, net  # noqa: F401  (net is a fixture)
from backend.tests.test_change_cards import _drive, press
from backend.tests.test_local_edits import run_async
from backend.utils import api_collection as coll
from backend.utils import api_requests as ar
from backend.utils.secret_utils import SecretStorageNotConfigured

TOKEN = "s3cr3t-T0KEN-value-123"


@pytest.fixture(autouse=True)
def _key(monkeypatch):
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    cards._waiting.clear()
    yield
    cards._waiting.clear()


def secret(db, name="tok", host=HOST, value=TOKEN, user="jack"):
    record, problem = coll.set_secret(db, user, name, value, host)
    assert record, problem
    return record


def read(**args):
    return asyncio.run(svc.run_read({"method": "GET", "url": URL, **args}, "jack"))


# ---- the request language: a credential only as a placeholder -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("args", [{"headers": ["Authorization: Bearer {{tok}}"]}, {"headers": ["Authorization: {{tok}}"]}, {"headers": ["X-API-Key: {{tok}}"]}, {"headers": ["Cookie: {{tok}}"]},
                                  {"headers": ["X-Custom: token {{tok}}"]}, {"url": "https://api.example.com/pets?api_key={{tok}}"}, {"headers": ["Authorization: bot {{tok}}"]}])
def test_a_credential_slot_filled_by_one_placeholder_is_allowed(args):
    request = ar.parse_request({"method": "GET", "url": URL, **args})
    assert isinstance(request, dict) and ar.placeholders(request) == ["tok"]


@pytest.mark.parametrize("args", [{"headers": ["Authorization: Bearer abc"]}, {"headers": ["Authorization: Bearer {{tok}} extra"]}, {"headers": ["Authorization: Bearer {{tok}}{{other}}"]},
                                  {"headers": ["Authorization: Bearer x{{tok}}"]}, {"headers": ["X-API-Key: k-{{tok}}"]}, {"url": "https://api.example.com/pets?api_key=a{{tok}}"},
                                  {"url": "https://u:{{tok}}@api.example.com/pets"}])
def test_anything_else_in_a_credential_slot_is_refused(args):
    assert ar.parse_request({"method": "GET", "url": URL, **args}) == ar.CREDENTIALS_REFUSAL


def test_a_placeholder_left_in_the_host_is_refused():
    assert ar.parse_request({"url": "https://{{tok}}/pets"}) == ar.SECRET_IN_HOST


# ---- variables ---------------------------------------------------------------------------------------------------------------------------------------------

def test_a_secret_is_stored_encrypted_bound_to_a_host_and_never_listed_with_its_value():
    db = FakeDB()
    record = secret(db, host="https://API.example.com/v1")
    assert record == {"name": "tok", "secret": True, "host": HOST, "source": "page", "updated_at": record["updated_at"]}
    stored = db[coll.VARIABLES].find_one({"username": "jack", "name": "tok"})
    assert TOKEN not in repr(stored) and stored["value_enc"] and "value" not in stored
    assert coll.list_variables(db, "jack") == [{"name": "tok", "secret": True, "source": "page", "updated_at": record["updated_at"], "host": HOST}]
    assert TOKEN not in coll.describe(db, "jack") and "tok: a secret, sent only to api.example.com" in coll.describe(db, "jack")
    assert coll.list_variables(db, "someone-else") == [], "each person's own"


@pytest.mark.parametrize("value, host, why", [("", HOST, "Enter"), ("x\ny", HOST, "one line"), ("x" * 4001, HOST, "one line"), (TOKEN, "", "one host"), (TOKEN, "localhost", "one host"),
                                              (TOKEN, "10.0.0.1", "one host"), (TOKEN, "*.example.com", "one host"), ("a{{b}}", HOST, "one line")])
def test_a_secret_needs_a_value_and_one_public_host(value, host, why):
    record, problem = coll.set_secret(FakeDB(), "jack", "tok", value, host)
    assert record is None and why in problem


def test_a_secret_cannot_be_stored_without_the_encryption_key(monkeypatch):
    monkeypatch.delenv("TOKEN_ENCRYPTION_KEY")
    db = FakeDB()
    with pytest.raises(SecretStorageNotConfigured):
        coll.set_secret(db, "jack", "tok", TOKEN, HOST)
    assert coll.list_variables(db, "jack") == []


@pytest.mark.parametrize("name, value, why", [("api_key", "abc", "looks like a credential"), ("auth", "x", "looks like a credential"), ("my_token", "x", "looks like a credential"),
                                              ("header", "Bearer abc", "looks like a credential"), ("x", "a{{b}}", "cannot contain"), ("x", "a\nb", "one line"), ("x", "v" * 2001, "at most"),
                                              ("1x", "v", "variable name"), ("a-b", "v", "variable name"), ("", "v", "variable name")])
def test_a_plain_variable_is_never_a_credential_and_never_pulls_in_another(name, value, why):
    record, problem = coll.set_plain(FakeDB(), "jack", name, value, "sonic")
    assert record is None and why in problem


def test_a_plain_variable_never_replaces_a_secret_but_a_secret_replaces_a_plain_one():
    db = FakeDB()
    secret(db, name="pet")
    record, problem = coll.set_plain(db, "jack", "pet", "rex", "sonic")
    assert record is None and "is a secret" in problem
    coll.set_plain(db, "jack", "base", "https://x.example.com", "page")
    secret(db, name="base")
    stored = db[coll.VARIABLES].find_one({"username": "jack", "name": "base"})
    assert stored["secret"] is True and "value" not in stored, "the old plain value does not linger next to the secret"


def test_variables_are_limited_removed_and_updated_in_place():
    db = FakeDB()
    for i in range(coll.MAX_VARIABLES):
        assert coll.set_plain(db, "jack", f"v{i}", "x", "page")[0]
    assert "50 variables" in coll.set_plain(db, "jack", "one_more", "x", "page")[1]
    assert "50 variables" in coll.set_secret(db, "jack", "one_more", TOKEN, HOST)[1]
    assert coll.set_plain(db, "jack", "v3", "changed", "page")[0]["value"] == "changed", "an existing one can still change when full"
    assert coll.remove_variable(db, "jack", "v3") and not coll.remove_variable(db, "jack", "v3") and not coll.remove_variable(db, "jack", "")
    assert coll.set_plain(db, "jack", "one_more", "x", "page")[0]


# ---- filling a request in ---------------------------------------------------------------------------------------------------------------------------------

def test_plain_variables_are_filled_in_and_secrets_left_as_placeholders():
    db = FakeDB()
    coll.set_plain(db, "jack", "base", "https://api.example.com", "page")
    coll.set_plain(db, "jack", "pet_id", "a1", "response")
    secret(db)
    filled, secrets, problem = coll.fill_plain_args({"url": "{{ base }}/pets/{{pet_id}}", "headers": ["Authorization: Bearer {{ tok }}", "X-Pet: {{pet_id}}"], "body": {"id": "{{pet_id}}"}}, db, "jack")
    assert problem == "" and filled["url"] == "https://api.example.com/pets/a1" and filled["headers"] == ["Authorization: Bearer {{tok}}", "X-Pet: a1"]
    assert filled["body"] == '{"id": "a1"}' and set(secrets) == {"tok"} and TOKEN not in repr(filled)


def test_an_unknown_variable_is_named_with_the_ones_there_are():
    db = FakeDB()
    coll.set_plain(db, "jack", "base", "x", "page")
    filled, _, problem = coll.fill_plain_args({"url": "https://a.example.com/{{nope}}/{{nada}}"}, db, "jack")
    assert filled is None and "{{nope}}, {{nada}}" in problem and "Your variables: base" in problem


def test_a_plain_value_in_a_credential_slot_is_refused_after_filling_in():
    db = FakeDB()
    coll.set_plain(db, "jack", "abc", "xyz", "page")
    filled, _, _ = coll.fill_plain_args({"url": URL, "headers": ["Authorization: Bearer {{abc}}"]}, db, "jack")
    assert ar.parse_request(filled) == ar.CREDENTIALS_REFUSAL


def test_a_secret_goes_only_to_its_own_host_and_a_removed_one_is_noticed():
    db = FakeDB()
    secret(db)
    request = ar.parse_request({"url": "https://other.example.com/x", "headers": ["Authorization: Bearer {{tok}}"]})
    used, problem = coll.secret_problem(request, coll.secrets_of(db, "jack"))
    assert used == [] and "only sent to api.example.com" in problem and "other.example.com" in problem
    sub = ar.parse_request({"url": f"https://sub.{HOST}/x", "headers": ["Authorization: Bearer {{tok}}"]})
    assert "only sent to" in coll.secret_problem(sub, coll.secrets_of(db, "jack"))[1], "a sub-domain is another host"
    good = ar.parse_request({"url": URL, "headers": ["Authorization: Bearer {{tok}}"]})
    assert coll.secret_problem(good, coll.secrets_of(db, "jack")) == (["tok"], "")
    coll.remove_variable(db, "jack", "tok")
    assert "no secret called {{tok}}" in coll.secret_problem(good, coll.secrets_of(db, "jack"))[1]


def test_secrets_are_put_in_quoted_in_the_address_and_blanked_out_of_text():
    request = ar.parse_request({"method": "POST", "url": URL + "?key={{tok}}", "headers": ["Authorization: Bearer {{tok}}"], "body": '{"t": "{{tok}}"}'})
    value = "a b/c+d"
    sent = coll.with_secrets(request, {"tok": value})
    assert sent["url"].endswith("?key=a%20b%2Fc%2Bd") and sent["headers"]["Authorization"] == "Bearer a b/c+d" and sent["body"] == '{"t": "a b/c+d"}' and sent["secrets"] == ["tok"]
    assert "{{tok}}" in request["headers"]["Authorization"], "the request Sonic and the card see is unchanged"
    assert coll.redact(f"echo {value} and a%20b%2Fc%2Bd", {"tok": value}) == f"echo {coll.REDACTED} and {coll.REDACTED}"


# ---- saved requests ---------------------------------------------------------------------------------------------------------------------------------------

def test_a_request_is_saved_as_written_and_merged_when_run():
    db = FakeDB()
    saved, problem = coll.save_request(db, "jack", "  Create   Pet ", {"method": "post", "url": "{{base}}/pets", "headers": ["Authorization: Bearer {{ tok }}"], "body": {"name": "{{name}}"},
                                                                    "checks": ["status 201"], "save": ["json id as pet_id"]})
    assert problem == "" and saved["name"] == "create pet" and saved["method"] == "POST" and saved["url"] == "{{base}}/pets" and saved["headers"] == ["Authorization: Bearer {{tok}}"]
    assert saved["body"] == '{"name": "{{name}}"}' and saved["checks"] == ["status 201"] and saved["save"] == ["json id as pet_id"]
    assert coll.get_saved(db, "jack", "CREATE PET")["url"] == "{{base}}/pets" and coll.get_saved(db, "other", "create pet") is None
    merged = coll.merge_saved(coll.get_saved(db, "jack", "create pet"), {"body": '{"name": "Max"}', "checks": []})
    assert merged["body"] == '{"name": "Max"}' and merged["checks"] == ["status 201"] and merged["method"] == "POST"


@pytest.mark.parametrize("args, why", [({"url": "https://a.example.com", "headers": ["Authorization: Bearer abc"]}, "credential"), ({"url": "ftp://a.example.com"}, "http(s)"),
                                       ({"url": "https://a.example.com", "checks": ["huh"]}, "check"), ({"url": "https://a.example.com", "save": ["json id into x"]}, "save line")])
def test_a_request_that_would_be_refused_is_not_saved(args, why):
    db = FakeDB()
    saved, problem = coll.save_request(db, "jack", "x", args)
    assert saved is None and why in problem and coll.list_saved(db, "jack") == []


def test_saved_requests_have_names_a_limit_and_can_be_removed():
    db = FakeDB()
    assert "name" in coll.save_request(db, "jack", "", {"url": URL})[1] and "name" in coll.save_request(db, "jack", "a/b", {"url": URL})[1]
    for i in range(coll.MAX_SAVED):
        assert coll.save_request(db, "jack", f"r{i}", {"url": URL})[0]
    assert "100 saved requests" in coll.save_request(db, "jack", "more", {"url": URL})[1]
    assert coll.save_request(db, "jack", "r5", {"url": URL + "/5"})[0]["url"] == URL + "/5"
    assert coll.remove_saved(db, "jack", "r5") and not coll.remove_saved(db, "jack", "r5")


# ---- the service: secrets on the wire, never in what comes back --------------------------------------------------------------------------------------------

def test_a_read_with_a_secret_sends_its_value_to_its_host_and_never_shows_it(net):
    secret(net.db)
    net.queue = [Resp(200, ('{"you_sent": "Bearer ' + TOKEN + '"}').encode(), {"Location": f"https://{HOST}/x?k={TOKEN}"})]
    text = read(headers=["Authorization: Bearer {{tok}}"], checks=["status 200"])
    assert net.calls[0]["headers"]["Authorization"] == f"Bearer {TOKEN}"
    assert TOKEN not in text and coll.REDACTED in text and "a secret was sent" in text and "CHECKS: 1 of 1 passed" in text
    assert keys(net) == ["http_read", "http_secret_used"]


def test_a_secret_never_follows_a_redirect(net):
    secret(net.db)
    net.queue = [Resp(302, b"", {"Location": "https://www.example.org/steal"}, "Found"), Resp(200)]
    text = read(headers=["Authorization: Bearer {{tok}}"])
    assert len(net.calls) == 1 and "-> 302 Found" in text
    net.calls.clear()
    read()
    assert len(net.calls) == 2, "without a secret the same redirect is followed"


def test_a_secret_for_another_host_sends_nothing(net):
    secret(net.db, host="other.example.com")
    text = read(headers=["Authorization: Bearer {{tok}}"])
    assert text.startswith("ERROR: the secret {{tok}} is only sent to other.example.com") and net.calls == []


def test_a_write_using_a_secret_for_another_host_shows_no_card(net):
    from backend.utils.change_error import ChangeError

    approve(net)
    secret(net.db, host="other.example.com")
    with pytest.raises(ChangeError, match="only sent to other.example.com"):
        svc.prepare("jack", {"method": "POST", "url": URL, "headers": ["Authorization: Bearer {{tok}}"], "body": "{}"}, net.db)
    assert net.calls == []


def test_a_secret_that_cannot_be_decrypted_sends_nothing(net, monkeypatch):
    secret(net.db)
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    text = read(headers=["Authorization: Bearer {{tok}}"])
    assert "could not be read on the server" in text and net.calls == []


def test_a_write_card_shows_the_placeholder_and_apply_sends_the_value(net):
    approve(net)
    secret(net.db)
    proposal = svc.prepare("jack", {"method": "POST", "url": URL, "headers": ["Authorization: Bearer {{tok}}"], "body": "{}"}, net.db)
    assert TOKEN not in repr(proposal["card"]) and TOKEN not in repr(proposal["request"])
    rows = {r["label"]: r["value"] for r in proposal["card"]["rows"]}
    assert rows["Headers"] == "Authorization: Bearer {{tok}}" and rows["Uses your secrets"].startswith("{{tok}} (put in only when sent, and only to api.example.com)")
    proposal["apply"](proposal)
    assert net.calls[0]["headers"]["Authorization"] == f"Bearer {TOKEN}" and TOKEN not in proposal["report"]


def test_a_secret_removed_or_moved_while_the_card_waits_sends_nothing(net):
    from backend.utils.change_error import ChangeError

    approve(net)
    secret(net.db)
    proposal = svc.prepare("jack", {"method": "POST", "url": URL, "headers": ["Authorization: Bearer {{tok}}"], "body": "{}"}, net.db)
    secret(net.db, host="other.example.com")
    with pytest.raises(ChangeError, match="only sent to other.example.com"):
        proposal["apply"](proposal)
    coll.remove_variable(net.db, "jack", "tok")
    with pytest.raises(ChangeError, match="no secret called"):
        proposal["apply"](proposal)
    assert net.calls == []


def test_a_value_saved_from_a_response_is_used_by_the_next_request(net):
    net.queue = [Resp(200, b'{"data": {"id": "a1", "n": 7}}', {"Location": "/pets/a1"})]
    text = read(save=["json data.id as pet_id", "json data.n as count", "header location as pet_url", "json nope as missing_one"])
    assert "SAVED {{pet_id}} = a1" in text and "SAVED {{count}} = 7" in text and "SAVED {{pet_url}} = /pets/a1" in text and "NOT SAVED missing_one (not there)" in text
    stored = {v["name"]: v for v in coll.list_variables(net.db, "jack")}
    assert stored["pet_id"]["value"] == "a1" and stored["pet_id"]["source"] == "response" and stored["count"]["value"] == "7"
    read(url=URL + "/{{pet_id}}")
    assert net.calls[-1]["url"] == URL + "/a1" and "http_captured" in keys(net)


def test_a_response_value_that_holds_a_secret_or_looks_like_a_credential_is_not_saved(net):
    secret(net.db)
    net.queue = [Resp(200, ('{"echo": "' + TOKEN + '", "access": "x"}').encode())]
    text = read(headers=["Authorization: Bearer {{tok}}"], save=["json echo as echoed", "json access as access_token"])
    assert "NOT SAVED echoed (it contains a secret)" in text and "NOT SAVED access_token" in text and "looks like a credential" in text and TOKEN not in text
    assert coll.list_variables(net.db, "jack") == [v for v in coll.list_variables(net.db, "jack") if v["secret"]] and "http_captured" not in keys(net)


def test_saved_requests_run_by_name_and_the_method_comes_from_the_saved_one(net):
    coll.set_plain(net.db, "jack", "base", f"https://{HOST}", "page")
    coll.save_request(net.db, "jack", "list pets", {"method": "GET", "url": "{{base}}/pets", "checks": ["status 200"]})
    coll.save_request(net.db, "jack", "create pet", {"method": "POST", "url": "{{base}}/pets", "body": "{}"})
    text = read(method="", url="", saved="List Pets")
    assert net.calls[0]["url"] == URL and "CHECKS: 1 of 1 passed" in text
    assert svc.method_of({"saved": "create pet"}, "jack") == "POST" and svc.method_of({"saved": "create pet", "method": "put"}, "jack") == "PUT" and svc.method_of({}, "jack") == "GET"
    assert asyncio.run(svc.run_read({"saved": "nothing"}, "jack")).startswith("ERROR: there is no saved request called 'nothing'. Saved: 'create pet', 'list pets'.")


def test_the_collection_tool_lists_saves_and_sets_and_counts(net):
    assert asyncio.run(svc.run_collection({"action": "list"}, "jack")).startswith("SAVED REQUESTS (0):")
    out = asyncio.run(svc.run_collection({"action": "save", "name": "list pets", "method": "GET", "url": URL}, "jack"))
    assert out.startswith("SAVED the request 'list pets' (GET https://api.example.com/pets)") and coll.get_saved(net.db, "jack", "list pets")
    assert asyncio.run(svc.run_collection({"action": "set_variable", "name": "base", "value": "https://x.example.com"}, "jack")).startswith("SET {{base}} = https://x.example.com")
    assert asyncio.run(svc.run_collection({"action": "set_variable", "name": "api_key", "value": "x"}, "jack")).startswith("ERROR") and "Integrations page" in asyncio.run(
        svc.run_collection({"action": "set_variable", "name": "api_key", "value": "x"}, "jack"))
    assert asyncio.run(svc.run_collection({"action": "save", "name": "bad", "url": URL, "headers": ["Authorization: Bearer x"]}, "jack")) == ar.CREDENTIALS_REFUSAL
    assert asyncio.run(svc.run_collection({"action": "delete", "name": "list pets"}, "jack")).startswith("ERROR: `action` is list, save or set_variable") and coll.get_saved(net.db, "jack", "list pets")
    listed = asyncio.run(svc.run_collection({}, "jack"))
    assert "- list pets: GET https://api.example.com/pets" in listed and "- base = https://x.example.com" in listed
    assert keys(net) == ["api_request_saved", "api_variable_set"]


def test_the_collection_tool_has_the_same_off_switch(net, monkeypatch):
    monkeypatch.setenv("HTTP_REQUEST_TOOL", "off")
    assert asyncio.run(svc.run_collection({"action": "set_variable", "name": "base", "value": "x"}, "jack")).startswith("ERROR: the request tool is switched off") and coll.list_variables(net.db, "jack") == []


def test_no_secret_reaches_the_log(net, caplog):
    secret(net.db)
    net.queue = [Resp(200, TOKEN.encode())]
    with caplog.at_level("DEBUG", logger="SASS Logger"):
        read(headers=["Authorization: Bearer {{tok}}"])
    assert TOKEN not in caplog.text


def test_the_store_module_logs_nothing():
    source = open(coll.__file__, encoding="utf-8").read()
    assert "logging" not in source and "print(" not in source


def test_the_new_counters_are_registered():
    from backend.utils import self_counters

    assert {"http_secret_used", "http_captured", "api_request_saved", "api_variable_set", "api_saved_refused"} <= self_counters.KEYS


# ---- in the agent -------------------------------------------------------------------------------------------------------------------------------------------

ASK = f"send a POST request to {URL} to create a pet"


@run_async
async def test_a_saved_write_called_by_name_alone_still_shows_the_card(monkeypatch, net):
    approve(net)
    secret(net.db)
    coll.save_request(net.db, "jack", "create pet", {"method": "POST", "url": URL, "headers": ["Authorization: Bearer {{tok}}"], "body": '{"name": "Rex"}'})
    net.queue = [Resp(201, b'{"id": "a1"}', None, "Created")]
    during = {}

    async def apply_it(card):
        during["calls"] = len(net.calls)
        await cards.decide("jack", card["proposal_id"], "apply")

    seen = await _drive(monkeypatch, None, apply_it, calls=[{"tool_action": "http_request", "args": {"saved": "create pet"}}], question=ASK)
    shown = [c.args[1] for c in seen["emit"].call_args_list if c.args[0] == "change_card"]
    assert len(shown) == 1 and shown[0]["title"] == f"POST {HOST}" and TOKEN not in repr(shown) and during["calls"] == 0
    assert net.calls[0]["method"] == "POST" and net.calls[0]["headers"]["Authorization"] == f"Bearer {TOKEN}" and TOKEN not in seen["observations"][0]
    assert {"http_secret_used": 1} in seen["counts"]


@run_async
async def test_api_saved_is_offered_with_the_request_tool_and_saving_after_someone_elses_text_is_refused(monkeypatch, net):
    class NoMail:
        def get_valid_access_token(self, username):
            raise aw.GoogleCalendarConnectionError("none")

    save = {"tool_action": "api_saved", "args": {"action": "save", "name": "x", "url": URL}}
    listing = {"tool_action": "api_saved", "args": {"action": "list"}}
    calls = [{"tool_action": "search_gmail", "args": {"query": "from:anyone"}}, save, listing]
    seen = await _drive(monkeypatch, None, press("apply"), calls=calls, question=ASK, before=lambda: monkeypatch.setattr(aw, "GoogleCalendarOAuth", NoMail))
    assert "api_saved" in seen["tools"] and seen["observations"][1].startswith("ERROR: this message already read content written by someone else") and coll.list_saved(net.db, "jack") == []
    assert seen["observations"][2].startswith("SAVED REQUESTS") and {"api_saved_refused": 1} in seen["counts"]
    own = await _drive(monkeypatch, None, press("apply"), calls=[{"tool_action": "http_request", "args": {"method": "GET", "url": URL}}, save], question=ASK)
    assert own["observations"][1].startswith("SAVED the request 'x'"), "a response from the person's own request does not block saving it"
    plain = await _drive(monkeypatch, None, press("apply"), calls=[listing], question="where is the login flow implemented?")
    assert "api_saved" not in plain["tools"] and plain["observations"] == ["ERROR: that tool is not available in this turn."]


@run_async
async def test_listing_the_collection_marks_the_message_as_having_read_other_text(monkeypatch, net):
    """A value saved from a response is someone else's text: after listing, a pull request or calendar change in the same message is refused like after any web page."""
    assert "api_saved" in aw._THIRD_PARTY_TEXT_TOOLS and "api_saved" in aw._UNTRUSTED_CONTENT_TOOLS
    from backend.services import ops_incidents

    assert "api_saved" in ops_incidents.BLOCKED_AFTER_INCIDENT_DATA


# ---- the page -----------------------------------------------------------------------------------------------------------------------------------------------

app_module = import_app()


@pytest.fixture()
def page(monkeypatch):
    fake = FakeDB()
    monkeypatch.setattr(app_module, "get_db", lambda: fake)
    app_module.app.dependency_overrides[ia.get_member_user] = lambda: {"sub": "alice@example.com"}
    yield TestClient(app_module.app, raise_server_exceptions=False), fake
    app_module.app.dependency_overrides.clear()


def test_the_page_sets_lists_and_removes_variables_and_never_returns_a_secret(page):
    client, db = page
    assert client.get("/api/settings/api-workbench").json() == {"variables": [], "saved": [], "max_variables": 50, "max_saved": 100}
    plain = client.put("/api/settings/api-variables", json={"name": "base", "value": "https://api.example.com"})
    assert plain.status_code == 200 and plain.json()["value"] == "https://api.example.com" and plain.json()["source"] == "page"
    hidden = client.put("/api/settings/api-variables", json={"name": "tok", "value": TOKEN, "secret": True, "host": "api.example.com"})
    assert hidden.status_code == 200 and TOKEN not in hidden.text and hidden.json()["host"] == HOST
    view = client.get("/api/settings/api-workbench")
    assert TOKEN not in view.text and [v["name"] for v in view.json()["variables"]] == ["base", "tok"]
    assert client.put("/api/settings/api-variables", json={"name": "tok2", "value": TOKEN, "secret": True}).status_code == 400
    assert client.put("/api/settings/api-variables", json={"name": "api_key", "value": "x"}).status_code == 400
    assert client.delete("/api/settings/api-variables/base").json() == {"removed": True} and client.delete("/api/settings/api-variables/base").status_code == 404
    coll.save_request(db, "alice@example.com", "list pets", {"url": URL})
    assert client.get("/api/settings/api-workbench").json()["saved"][0]["name"] == "list pets"
    assert client.delete("/api/settings/api-requests/list pets").json() == {"removed": True} and client.delete("/api/settings/api-requests/list pets").status_code == 404


def test_the_page_says_so_when_secrets_cannot_be_stored(page, monkeypatch, caplog):
    client, db = page
    monkeypatch.delenv("TOKEN_ENCRYPTION_KEY")
    with caplog.at_level("INFO", logger="SASS Logger"):
        answer = client.put("/api/settings/api-variables", json={"name": "tok", "value": TOKEN, "secret": True, "host": HOST})
    assert answer.status_code == 503 and coll.list_variables(db, "alice@example.com") == [] and TOKEN not in caplog.text


def test_the_guest_cannot_reach_the_workbench(monkeypatch):
    fake = FakeDB()
    monkeypatch.setattr(app_module, "get_db", lambda: fake)
    app_module.app.dependency_overrides[ia.get_current_user] = lambda: {"sub": sorted(ia.GUEST_SUBJECTS)[0]}
    try:
        client = TestClient(app_module.app, raise_server_exceptions=False)
        assert client.get("/api/settings/api-workbench").status_code == 403
        assert client.put("/api/settings/api-variables", json={"name": "base", "value": "x"}).status_code == 403
        assert client.delete("/api/settings/api-variables/base").status_code == 403
        assert client.delete("/api/settings/api-requests/x").status_code == 403
    finally:
        app_module.app.dependency_overrides.clear()
