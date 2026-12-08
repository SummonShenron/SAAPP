"""Editing a sent message (backend/utils/conversation_edit.py, POST /api/chat/rewind): the conversation is cut back to just before it. The two storage shapes use the shared in-memory database
(backend/tests/fake_message_db.py); the route is the real one, a FastAPI TestClient, with the database, the checkpoint and the running-turn check replaced."""
import asyncio

import pytest
from fastapi.testclient import TestClient

from backend.auth import isolation_auth as ia
from backend.services import steering
from backend.tests.fake_message_db import FakeMessageDB
from backend.tests.import_app import import_app
from backend.utils import conversation_edit as ce
from backend.utils import message_move, message_store

app_module = import_app()
ME, OTHER = "alice@example.com", "bob@example.com"


def thread(n):
    return [{"type": "human" if i % 2 == 0 else "ai", "content": f"m{i}"} for i in range(n)]


def stored(db, n=6, user=ME, session="s", split=False):
    db["conversations"].docs.append({"username": user, "session_id": session, "title": "T", "created_at": "c", "updated_at": "u", "messages": thread(n)})
    if split:
        assert message_move.copy_thread(db, {"username": user, "session_id": session}) == "moved"
        next(d for d in db["conversations"].docs if d["username"] == user and d["session_id"] == session)["messages"] = []


def left(db, user=ME, session="s"):
    rows = sorted((d for d in db[message_store.COLLECTION].docs if d["username"] == user and d["session_id"] == session), key=lambda d: d["seq"])
    return [r["message"]["content"] for r in rows]


def array_left(db, user=ME, session="s"):
    doc = next(d for d in db["conversations"].docs if d["username"] == user and d["session_id"] == session)
    return [m["content"] for m in doc["messages"]]


@pytest.fixture()
def db(monkeypatch):
    database = FakeMessageDB()
    monkeypatch.setattr(message_store, "_index_ready", False)
    return database


# ---- the cut, in both storage shapes -------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("split", [True, False])
def test_the_message_and_everything_after_it_go_and_everything_before_stays(db, split):
    stored(db, 6, split=split, session="s")
    stored(db, 6, user=OTHER, split=split, session="s")            # another person's thread with the same id, and the same words
    out = ce.rewind(db, ME, "s", 1, "m2")                          # their second-last message is m2 (m4 is the last)
    assert out == {"position": 2, "removed": 4}
    assert (left(db) if split else array_left(db)) == ["m0", "m1"]
    assert (left(db, OTHER) if split else array_left(db, OTHER)) == [f"m{i}" for i in range(6)]
    assert next(d for d in db["conversations"].docs if d["username"] == ME)["updated_at"] != "u"


@pytest.mark.parametrize("split", [True, False])
def test_their_other_conversations_are_not_touched(db, split):
    stored(db, 6, split=split, session="t")
    stored(db, 6, split=split, session="s")            # the same person has another conversation, saved first, with the same words and positions
    ce.rewind(db, ME, "s", 1, "m2")
    assert (left(db, session="t") if split else array_left(db, session="t")) == [f"m{i}" for i in range(6)]
    assert (left(db, session="s") if split else array_left(db, session="s")) == ["m0", "m1"]


@pytest.mark.parametrize("split", [True, False])
def test_their_last_message_is_from_end_zero_and_the_first_can_be_cut_too(db, split):
    stored(db, 6, split=split)
    assert ce.rewind(db, ME, "s", 0, "m4") == {"position": 4, "removed": 2}
    assert ce.rewind(db, ME, "s", 1, "m0") == {"position": 0, "removed": 4}      # m2 is now their last message, so m0 is the one before it
    assert (left(db) if split else array_left(db)) == []


@pytest.mark.parametrize("split", [True, False])
def test_words_that_do_not_match_what_is_saved_cut_nothing(db, split):
    stored(db, 6, split=split)
    with pytest.raises(ce.RewindError) as caught:
        ce.rewind(db, ME, "s", 1, "something else")
    assert caught.value.code == "changed"
    assert (left(db) if split else array_left(db)) == [f"m{i}" for i in range(6)]
    assert ce.rewind(db, ME, "s", 1, "  m2 ") == {"position": 2, "removed": 4}      # spacing around the words does not matter


@pytest.mark.parametrize("split", [True, False])
def test_missing_threads_too_few_messages_and_other_peoples_threads_are_not_found(db, split):
    stored(db, 6, split=split)
    for args in [(ME, "nope", 0, "m4"), (ME, "s", 3, "m0"), (OTHER, "s", 0, "m4")]:
        with pytest.raises(ce.RewindError) as caught:
            ce.rewind(db, *args)
        assert caught.value.code == "not_found"
    assert (left(db) if split else array_left(db)) == [f"m{i}" for i in range(6)]


@pytest.mark.parametrize("bad", [-1, 50, True, "1", None, 1.0])
def test_an_odd_from_end_reads_nothing(db, bad):
    stored(db, 6)
    db["conversations"].reads.clear()
    with pytest.raises(ce.RewindError):
        ce.rewind(db, ME, "s", bad, "m4")
    assert db["conversations"].reads == []


def test_the_list_helpers_find_the_nth_human_message_from_the_end():
    messages = thread(6) + [{"type": "system", "content": "marker"}]
    assert ce.human_position(messages, 0) == 4 and ce.human_position(messages, 2) == 0 and ce.human_position(messages, 3) is None
    assert ce.rewind_list(messages, 1, "m2") == 2
    assert ce.same_words("a   b\nc", "a b c") and not ce.same_words("a b", "a b c") and ce.same_words([{"text": "a b"}], "a b")


# ---- the route --------------------------------------------------------------------------------------------------------------------------------------

@pytest.fixture()
def calls(monkeypatch, db):
    made = []

    async def checkpoint(username, session_id):
        made.append(("checkpoint", username, session_id))

    async def settled(key, polls=50, interval=0.1):
        made.append(("settle", key))
        return True

    monkeypatch.setattr(app_module, "get_db", lambda: db)
    monkeypatch.setattr(app_module, "_delete_checkpoint_thread", checkpoint)
    monkeypatch.setattr(steering, "settle", settled)
    monkeypatch.setattr(app_module.conversation_summary_utils, "load", lambda d, u, s: made.append(("load_summary", u, s)) or {"folded_upto": 3})
    monkeypatch.setattr(app_module.conversation_summary_utils, "clear", lambda d, u, s: made.append(("clear_summary", u, s)))
    return made


@pytest.fixture()
def member():
    app_module.app.dependency_overrides[ia.get_current_user] = lambda: {"sub": ME, "email": ME}
    yield TestClient(app_module.app, raise_server_exceptions=False)
    app_module.app.dependency_overrides.clear()


def test_the_route_cuts_ends_the_wait_forgets_the_old_state_and_drops_a_summary_of_cut_messages(member, db, calls, monkeypatch):
    stored(db, 6, split=True)
    monkeypatch.setitem(app_module.chat_sessions, f"{ME}::s", ["stale"])
    response = member.post("/api/chat/rewind", json={"session_id": "s", "text": "m2", "from_end": 1})
    assert response.status_code == 200 and response.json() == {"status": "rewound", "position": 2, "removed": 4}
    assert left(db) == ["m0", "m1"]
    assert f"{ME}::s" not in app_module.chat_sessions
    assert calls == [("settle", f"{ME}::s"), ("checkpoint", ME, "s"), ("load_summary", ME, "s"), ("clear_summary", ME, "s")]      # the summary covered 3 messages and the cut was at 2


def test_a_summary_of_only_what_came_before_the_cut_stays(member, db, calls, monkeypatch):
    stored(db, 6, split=True)
    monkeypatch.setattr(app_module.conversation_summary_utils, "load", lambda d, u, s: {"folded_upto": 2})
    assert member.post("/api/chat/rewind", json={"session_id": "s", "text": "m2", "from_end": 1}).status_code == 200
    assert not [c for c in calls if c[0] == "clear_summary"]


def test_a_turn_that_is_still_working_blocks_the_edit_and_nothing_is_cut(member, db, calls, monkeypatch):
    stored(db, 6, split=True)

    async def busy(key, polls=50, interval=0.1):
        return False

    monkeypatch.setattr(steering, "settle", busy)
    response = member.post("/api/chat/rewind", json={"session_id": "s", "text": "m4", "from_end": 0})
    assert response.status_code == 409 and left(db) == [f"m{i}" for i in range(6)] and calls == []


def test_a_changed_or_missing_message_answers_plainly_and_forgets_nothing(member, db, calls):
    stored(db, 6, split=True)
    assert member.post("/api/chat/rewind", json={"session_id": "s", "text": "not it", "from_end": 1}).status_code == 409
    assert member.post("/api/chat/rewind", json={"session_id": "gone", "text": "m4", "from_end": 0}).status_code == 404
    assert left(db) == [f"m{i}" for i in range(6)] and not [c for c in calls if c[0] in ("checkpoint", "clear_summary")]


def test_a_request_with_odd_fields_is_refused_before_anything_runs(member, db, calls):
    stored(db, 6, split=True)
    for body in [{"session_id": "s", "text": "m4", "from_end": -1}, {"session_id": "s", "text": "m4", "from_end": 500}, {"session_id": ["s"], "text": "m4"}, {"text": "m4"}]:
        assert member.post("/api/chat/rewind", json=body).status_code == 422
    assert calls == [] and len(left(db)) == 6


def test_a_guest_cannot_edit_and_names_in_the_request_are_ignored(db, calls):
    stored(db, 6, user="victim@example.com", split=True)
    client = TestClient(app_module.app, raise_server_exceptions=False)
    response = client.post("/api/chat/rewind", headers={"X-Principal": "guest"}, json={"session_id": "s", "text": "m4", "from_end": 0, "username": "victim@example.com"})
    assert response.status_code == 403 and len(left(db, "victim@example.com")) == 6 and calls == []


def test_without_a_database_the_local_file_thread_is_cut(member, calls, monkeypatch):
    saved = []
    threads = [{"session_id": "s", "messages": thread(6)}, {"session_id": "t", "messages": thread(2)}]
    monkeypatch.setattr(app_module, "get_db", lambda: None)
    monkeypatch.setattr(app_module, "load_user_conversations", lambda username: threads)
    monkeypatch.setattr(app_module, "save_user_conversations", lambda username, rows: saved.append((username, rows)))
    response = member.post("/api/chat/rewind", json={"session_id": "s", "text": "m2", "from_end": 1})
    assert response.status_code == 200 and response.json()["position"] == 2
    assert saved[0][0] == ME and [len(t["messages"]) for t in saved[0][1]] == [2, 2]


# ---- getting the conversation to a stop first -------------------------------------------------------------------------------------------------------

def test_settle_is_true_with_nothing_running_and_false_while_a_turn_is_working():
    key = f"{ME}::settle-1"
    assert asyncio.run(steering.settle(key, polls=3, interval=0.001)) is True
    run = steering.open_run(key, [])
    try:
        assert asyncio.run(steering.settle(key, polls=3, interval=0.001)) is False      # working, not waiting for them: left alone
    finally:
        steering.close_run(key, run)


def test_settle_ends_a_turn_that_waits_for_their_answer_and_waits_for_it_to_finish():
    key = f"{ME}::settle-2"

    async def scenario():
        run = steering.open_run(key, [])
        run.waiting = 1                                    # blocked on a card
        asyncio.get_running_loop().call_later(0.03, lambda: steering.close_run(key, run))       # the turn saves and ends a moment after being told
        return await steering.settle(key, polls=100, interval=0.01), run.stop

    assert asyncio.run(scenario()) == (True, True)
    assert not steering.is_running(key)
