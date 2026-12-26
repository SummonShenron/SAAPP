"""The server's half of connecting home Sonnet from Settings (backend/utils/runner_jobs.py, sonnet_access.py; docs/home-sonnet-in-runner-plan.md): what a runner is asked, what it may say, and when it gets a key."""
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from backend.auth import isolation_auth as ia
from backend.tests.fake_runner_db import FakeDB
from backend.tests.import_app import import_app
from backend.utils import runner_jobs as rj
from backend.utils import sonnet_access
from backend.utils import sonnet_link as sl

app_module = import_app()

PERSON = "jack@example.com"
OFF = {"state": "off", "code": "", "history": False, "project": ""}


@pytest.fixture(autouse=True)
def nothing_remembered():
    sl.forget_allowed()
    yield
    sl.forget_allowed()


@pytest.fixture()
def db():
    return FakeDB()


def now():
    return datetime.now(timezone.utc)


def runner(db, username=PERSON, name="laptop", version="0.3.0", sonnet=OFF, when=None):
    """A paired runner that has said hello, as one that can run home Sonnet says it. Returns the key's record."""
    when = when or now()
    made = rj.exchange_pairing(db, rj.create_pairing(db, username, name, when)["code"], when)
    record = rj.authenticate(db, made["key"])
    hello(db, record, version=version, sonnet=sonnet, when=when)
    return record


def hello(db, record, version="0.3.0", sonnet=OFF, when=None, results=()):
    payload = {"version": version, "projects": [], "request_results": list(results)}
    if sonnet is not None:
        payload["sonnet"] = sonnet
    rj.hello(db, record, payload, when or now())


def listed(db, record):
    return next(one for one in rj.runners_for(db, record["username"]) if one["id"] == record["_id"])


def test_what_a_runner_says_about_it_is_kept_to_the_words_on_the_lists():
    said = {"state": "running", "code": "restarting", "history": True, "project": "my\napp", "token": "sk-secret"}
    assert rj.clean_sonnet(said) == {"state": "running", "code": "restarting", "history": True, "project": rj._clean_label("my\napp", 80)}
    assert rj.clean_sonnet({"state": "failed", "code": "Traceback: ...", "history": "yes"}) == {"state": "failed", "code": "", "history": False, "project": ""}
    for nothing in (None, "running", {}, {"state": "sleeping"}):
        assert rj.clean_sonnet(nothing) is None


def test_every_code_and_state_the_runner_can_send_is_one_the_server_keeps():
    import pathlib
    import re

    source = (pathlib.Path(__file__).resolve().parents[2] / "runner" / "src" / "saapp_runner" / "home" / "manage.py").read_text(encoding="utf-8")
    sent = set(re.findall(r'(?<!self\.state, )self\.code = "([a-z_]+)"', source)) | set(re.findall(r'_give_up\("([a-z_]+)"', source)) | set(re.findall(r'self\.state, self\.code = "[a-z_]+", "([a-z_]+)"', source))
    assert sent and sent <= set(rj.SONNET_CODES), sent - set(rj.SONNET_CODES)
    states = set(re.findall(r'self\.state, self\.code = "([a-z_]+)"', source))
    assert states and states <= set(rj.SONNET_STATES), states - set(rj.SONNET_STATES)


def test_a_runner_is_asked_once_and_only_the_id_and_the_word(db):
    record = runner(db)
    made = rj.request_sonnet(db, PERSON, record["_id"], "connect")
    assert made["state"] == "waiting" and made["action"] == "connect"
    assert listed(db, record)["requests"] == [{"id": made["id"], "name": "home Sonnet", "state": "waiting", "kind": "sonnet", "action": "connect"}]
    assert rj.instruction_for(db, record)["sonnet"] == {"id": made["id"], "action": "connect"}
    assert "sonnet" not in rj.instruction_for(db, record)          # given once; an answer without one has the shape it always had
    assert listed(db, record)["requests"][0]["state"] == "asked"


def test_the_next_poll_carries_it_and_offers_no_update_at_the_same_time(db, monkeypatch):
    monkeypatch.setattr(rj, "wanted_update", lambda *args: "9.9.9")
    record = runner(db)
    assert rj.api_next(db, record)["update"] == "9.9.9"
    made = rj.request_sonnet(db, PERSON, record["_id"], "stop")
    answer = rj.api_next(db, record)
    assert answer["sonnet"] == {"id": made["id"], "action": "stop"} and answer["update"] is None


def test_only_the_owner_with_a_runner_that_can_run_it_is_asked(db):
    record = runner(db)
    assert rj.request_sonnet(db, "someone@example.com", record["_id"], "connect") is None
    with pytest.raises(rj.RunnerError) as refused:
        rj.request_sonnet(db, PERSON, record["_id"], "run a command")
    assert refused.value.code == "bad_action"
    old = runner(db, name="old", version="0.2.8", sonnet=None)
    with pytest.raises(rj.RunnerError) as refused:
        rj.request_sonnet(db, PERSON, old["_id"], "connect")
    assert refused.value.code == "old_runner"
    other_system = runner(db, name="mac", sonnet=None)
    with pytest.raises(rj.RunnerError) as refused:
        rj.request_sonnet(db, PERSON, other_system["_id"], "connect")
    assert refused.value.code == "cannot"


def test_a_newer_request_replaces_one_still_open(db):
    record = runner(db)
    first = rj.request_sonnet(db, PERSON, record["_id"], "connect")
    second = rj.request_sonnet(db, PERSON, record["_id"], "connect")
    states = {one["id"]: one["state"] for one in listed(db, record)["requests"]}
    assert states == {first["id"]: "error", second["id"]: "waiting"}
    assert rj.instruction_for(db, record)["sonnet"]["id"] == second["id"]


@pytest.mark.parametrize("result", ["connected", "done", "declined"])
def test_the_runners_answer_settles_the_request(db, result):
    record = runner(db)
    made = rj.request_sonnet(db, PERSON, record["_id"], "connect")
    rj.instruction_for(db, record)
    hello(db, record, results=[{"id": made["id"], "result": result}])
    assert listed(db, record)["requests"][0]["state"] == result


def test_a_project_of_the_same_name_does_not_settle_it(db):
    record = runner(db)
    rj.request_sonnet(db, PERSON, record["_id"], "connect")
    request = db[rj.RUNNERS].docs[record["_id"]]["requests"][0]
    (settled,) = rj._settle_requests([request], [], [{"name": "home sonnet"}], now())          # the name a project is matched by, in any case
    assert not settled.get("result")
    (added,) = rj._settle_requests([{**request, "kind": None}], [], [{"name": "home sonnet"}], now())
    assert added["result"] == "added"


def test_it_stays_open_long_enough_for_an_install_and_then_runs_out(db):
    start = now()
    record = runner(db, when=start)
    rj.request_sonnet(db, PERSON, record["_id"], "connect", start)
    rj.instruction_for(db, record, start)
    request = db[rj.RUNNERS].docs[record["_id"]]["requests"][0]
    assert rj.request_state(request, start + timedelta(minutes=rj.SONNET_MINUTES - 1)) == "asked"
    assert rj.request_state(request, start + timedelta(minutes=rj.SONNET_MINUTES + 1)) == "expired"
    assert rj.request_state({**request, "kind": None}, start + timedelta(minutes=rj.REQUEST_MINUTES + 1)) == "expired"


def test_requests_about_it_do_not_fill_the_places_for_folder_dialogs(db, monkeypatch):
    monkeypatch.setattr(rj, "MAX_OPEN_REQUESTS", 1)
    record = runner(db)
    rj.request_sonnet(db, PERSON, record["_id"], "connect")
    assert rj.request_project(db, PERSON, record["_id"], "my-app")["state"] == "waiting"


def test_a_key_is_given_only_against_the_persons_open_request_to_connect_and_once(db):
    record = runner(db)
    for refused_id in ("nothing", None):
        with pytest.raises(rj.RunnerError) as refused:
            sonnet_access.key_for_runner(db, record, refused_id)
        assert refused.value.code == "no_request"
    made = rj.request_sonnet(db, PERSON, record["_id"], "connect")
    with pytest.raises(rj.RunnerError):
        sonnet_access.key_for_runner(db, record, made["id"])          # the runner has not been given it yet
    rj.instruction_for(db, record)
    other = runner(db, name="second")
    with pytest.raises(rj.RunnerError):
        sonnet_access.key_for_runner(db, other, made["id"])          # another runner's request
    assert sl.status(db, PERSON)["has_key"] is False
    key = sonnet_access.key_for_runner(db, record, made["id"])
    assert sl.authenticate(db, key)["username"] == PERSON
    with pytest.raises(rj.RunnerError):
        sonnet_access.key_for_runner(db, record, made["id"])
    assert sl.authenticate(db, key)          # the refused second ask replaced nothing


def test_two_calls_that_both_read_before_either_writes_get_one_key(db, monkeypatch):
    record = runner(db)
    made = rj.request_sonnet(db, PERSON, record["_id"], "connect")
    rj.instruction_for(db, record)
    runners = db[rj.RUNNERS]
    seen_before = runners.find_one({"_id": record["_id"]})
    monkeypatch.setattr(runners, "find_one", lambda *args, **kwargs: seen_before)          # both see the request not yet used
    rj.take_sonnet_request(db, record, made["id"])
    with pytest.raises(rj.RunnerError):
        rj.take_sonnet_request(db, record, made["id"])


def test_a_later_request_gets_its_own_key(db):
    record = runner(db)
    for _ in range(2):
        made = rj.request_sonnet(db, PERSON, record["_id"], "connect")
        rj.instruction_for(db, record)
        assert sonnet_access.key_for_runner(db, record, made["id"])


@pytest.mark.parametrize("action", ["start", "stop", "forget"])
def test_no_key_comes_with_any_other_request(db, action):
    record = runner(db)
    made = rj.request_sonnet(db, PERSON, record["_id"], action)
    rj.instruction_for(db, record)
    with pytest.raises(rj.RunnerError):
        sonnet_access.key_for_runner(db, record, made["id"])


def test_no_key_once_the_request_has_run_out(db):
    start = now() - timedelta(minutes=rj.SONNET_MINUTES + 5)
    record = runner(db, when=start)
    made = rj.request_sonnet(db, PERSON, record["_id"], "connect", start)
    rj.instruction_for(db, record, start)
    with pytest.raises(rj.RunnerError):
        sonnet_access.key_for_runner(db, record, made["id"])


def test_disconnecting_asks_only_the_runners_that_have_it_to_forget(db):
    with_it = runner(db, sonnet={"state": "running"})
    without = runner(db, name="second")
    cannot = runner(db, name="third", sonnet=None)
    someone = runner(db, username="someone@example.com", sonnet={"state": "running"})
    assert rj.forget_sonnet(db, PERSON) == 1
    assert rj.instruction_for(db, with_it)["sonnet"]["action"] == "forget"
    for record in (without, cannot, someone):
        assert "sonnet" not in rj.instruction_for(db, record)


# ---- over HTTP -------------------------------------------------------------------------------------------------------------------------------------

@pytest.fixture()
def client(monkeypatch, db):
    monkeypatch.setattr(app_module, "get_db", lambda: db)
    monkeypatch.setattr(app_module, "load_directory", lambda: {})
    monkeypatch.setattr(app_module, "is_global_admin", lambda directory, username: username == PERSON)
    app_module.app.dependency_overrides[ia.get_member_user] = lambda: {"sub": PERSON}
    yield TestClient(app_module.app, raise_server_exceptions=False)
    app_module.app.dependency_overrides.clear()


def as_runner(db, name="laptop", username=PERSON):
    made = rj.exchange_pairing(db, rj.create_pairing(db, username, name, now())["code"], now())
    record = rj.authenticate(db, made["key"])
    hello(db, record)
    return record, {"Authorization": f"Bearer {made['key']}"}


def test_connect_from_the_page_to_a_key_in_the_runners_hands(client, db):
    record, headers = as_runner(db)
    asked = client.post(f"/api/runner/runners/{record['_id']}/sonnet", json={"action": "connect"})
    assert asked.status_code == 200
    assert client.post("/api/runner/sonnet-key", json={"request_id": asked.json()["id"]}, headers=headers).status_code == 409          # not delivered yet
    assert rj.instruction_for(db, record)["sonnet"]["id"] == asked.json()["id"]
    answer = client.post("/api/runner/sonnet-key", json={"request_id": asked.json()["id"]}, headers=headers)
    assert answer.status_code == 200 and sl.authenticate(db, answer.json()["key"])["username"] == PERSON
    hello(db, record, sonnet={"state": "running"})
    assert client.post("/api/sonnet/disconnect").status_code == 200
    assert sl.authenticate(db, answer.json()["key"]) is None and rj.instruction_for(db, record)["sonnet"]["action"] == "forget"


def test_the_held_poll_hands_it_over_at_once(client, db):
    """The poll is held open until there is something to say, and a request is marked as given when it is read: one not passed on at once is lost."""
    record, headers = as_runner(db)
    made = client.post(f"/api/runner/runners/{record['_id']}/sonnet", json={"action": "connect"}).json()
    started = time.monotonic()
    answer = client.get("/api/runner/next?wait=4", headers=headers).json()
    assert answer["sonnet"] == {"id": made["id"], "action": "connect"} and time.monotonic() - started < 3


def test_the_key_call_needs_a_runners_own_key(client, db):
    assert client.post("/api/runner/sonnet-key", json={"request_id": "x"}).status_code == 401
    assert client.post("/api/runner/sonnet-key", json={"request_id": "x"}, headers={"Authorization": "Bearer nope"}).status_code == 401


def test_someone_who_may_not_use_the_link_can_neither_ask_nor_fetch(client, db):
    record, headers = as_runner(db, username="member@example.com")
    app_module.app.dependency_overrides[ia.get_member_user] = lambda: {"sub": "member@example.com"}
    assert client.post(f"/api/runner/runners/{record['_id']}/sonnet", json={"action": "connect"}).status_code == 403
    made = rj.request_sonnet(db, "member@example.com", record["_id"], "connect")          # even with a request there, however it got there
    rj.instruction_for(db, record)
    assert client.post("/api/runner/sonnet-key", json={"request_id": made["id"]}, headers=headers).status_code == 403
    assert sl.status(db, "member@example.com")["has_key"] is False


def test_asking_a_runner_that_is_not_yours_or_for_something_unknown_is_refused(client, db):
    theirs, _headers = as_runner(db, username="someone@example.com")
    assert client.post(f"/api/runner/runners/{theirs['_id']}/sonnet", json={"action": "connect"}).status_code == 404
    mine, _headers = as_runner(db)
    assert client.post(f"/api/runner/runners/{mine['_id']}/sonnet", json={"action": "shell"}).status_code == 422
