"""The letter endpoints (app.py: /api/letters...): the real routes through a FastAPI TestClient, with the database and the counters replaced. A person sees and changes only their own letters, a
guest has none, and each decision is counted by name with no text."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from backend.auth import isolation_auth as ia
from backend.tests.fake_runner_db import FakeDB
from backend.tests.import_app import import_app
from backend.utils import letters as lt

app_module = import_app()
ME, OTHER = "alice@example.com", "bob@example.com"
NOW = datetime.now(timezone.utc)
TEXT = "I think the interview goes well, because you have already done the hard preparation"


@pytest.fixture()
def db(monkeypatch):
    fake, counts = FakeDB(), []
    monkeypatch.setattr(app_module, "get_db", lambda: fake)
    monkeypatch.setattr(app_module, "record_turn_counts", lambda c, *a, **k: counts.append(dict(c)))
    fake.counts = counts
    return fake


@pytest.fixture()
def member():
    app_module.app.dependency_overrides[ia.get_current_user] = lambda: {"sub": ME, "email": ME}
    yield TestClient(app_module.app, raise_server_exceptions=False)
    app_module.app.dependency_overrides.clear()


def put(db, id, status, user=ME, kind="prediction", text=TEXT, **extra):
    db[lt.COLLECTION].insert_one({"id": id, "username": user, "status": status, "kind": kind, "text": text, "anchor": "the interview", "days": 7, "written_at": NOW.isoformat(),
                                  "due": (NOW + timedelta(days=3)).date().isoformat() if status == lt.SEALED else None, "delivered_at": None, "outcome": None, "source": "asked", **extra})


def test_the_list_has_a_persons_waiting_sealed_and_opened_letters_and_nothing_of_anyone_elses(member, db):
    for id, status in (("p", lt.PROPOSED), ("s", lt.SEALED), ("d", lt.DELIVERED), ("x", lt.DECLINED), ("e", lt.EXPIRED)):
        put(db, id, status)
    put(db, "theirs", lt.SEALED, user=OTHER)
    body = member.get("/api/letters").json()
    assert sorted(l["id"] for l in body["letters"]) == ["d", "p", "s"]
    assert all("username" not in l for l in body["letters"]) and {"text", "kind", "status", "due", "outcome"} <= set(body["letters"][0])


def test_one_letter_is_found_by_its_owner_only(member, db):
    put(db, "mine", lt.DELIVERED)
    put(db, "theirs", lt.DELIVERED, user=OTHER)
    assert member.get("/api/letters/mine").json()["letter"]["id"] == "mine"
    assert member.get("/api/letters/theirs").status_code == 404 and member.get("/api/letters/nothing").status_code == 404


def test_approving_seals_a_letter_sonic_offered_and_declining_drops_it_each_counted(member, db):
    put(db, "a", lt.PROPOSED)
    put(db, "b", lt.PROPOSED)
    assert member.post("/api/letters/a/status", json={"status": "approve"}).status_code == 200
    assert lt.get_one(db, ME, "a")["status"] == lt.SEALED and lt.get_one(db, ME, "a")["due"]
    assert member.post("/api/letters/b/status", json={"status": "decline"}).status_code == 200 and lt.get_one(db, ME, "b")["status"] == lt.DECLINED
    assert db.counts == [{"letter_approved": 1}, {"letter_dismissed": 1}]
    assert member.post("/api/letters/a/status", json={"status": "approve"}).status_code == 404, "already sealed"
    assert member.post("/api/letters/a/status", json={"status": "bless"}).status_code == 400
    assert len(db.counts) == 2, "a refused decision is not counted"


def test_nobody_can_decide_someone_elses_letter(member, db):
    put(db, "theirs", lt.PROPOSED, user=OTHER)
    assert member.post("/api/letters/theirs/status", json={"status": "approve"}).status_code == 404
    assert member.delete("/api/letters/theirs").status_code == 404
    assert lt.get_one(db, OTHER, "theirs")["status"] == lt.PROPOSED and db.counts == []


def test_the_answer_on_an_opened_guess_is_kept_once_and_counted_by_its_word(member, db):
    put(db, "g", lt.DELIVERED)
    put(db, "q", lt.DELIVERED, kind="question")
    put(db, "early", lt.SEALED)
    assert member.post("/api/letters/g/outcome", json={"outcome": "held"}).status_code == 200 and lt.get_one(db, ME, "g")["outcome"] == "held"
    assert member.post("/api/letters/g/outcome", json={"outcome": "missed"}).status_code == 404 and lt.get_one(db, ME, "g")["outcome"] == "held"
    for refused in ({"id": "q", "outcome": "held"}, {"id": "early", "outcome": "held"}, {"id": "g", "outcome": "great"}, {"id": "nothing", "outcome": "held"}):
        assert member.post(f"/api/letters/{refused['id']}/outcome", json={"outcome": refused["outcome"]}).status_code == 404
    assert db.counts == [{"letter_held": 1}]


def test_a_person_can_delete_their_own_letter(member, db):
    put(db, "s", lt.SEALED)
    assert member.delete("/api/letters/s").status_code == 200 and lt.get_one(db, ME, "s") is None
    assert member.delete("/api/letters/s").status_code == 404


def test_a_guest_has_no_letters_and_cannot_touch_any(db):
    put(db, "victim", lt.SEALED, user=OTHER)
    client = TestClient(app_module.app, raise_server_exceptions=False)
    headers = {"X-Principal": "guest"}
    for response in (client.get("/api/letters", headers=headers), client.get("/api/letters/victim", headers=headers), client.delete("/api/letters/victim", headers=headers),
                     client.post("/api/letters/victim/status", headers=headers, json={"status": "approve"}), client.post("/api/letters/victim/outcome", headers=headers, json={"outcome": "held"})):
        assert response.status_code == 403
    assert lt.get_one(db, OTHER, "victim")["status"] == lt.SEALED and db.counts == []
