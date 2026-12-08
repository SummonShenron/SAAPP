"""Branching a conversation (backend/utils/conversation_fork.py, POST /api/chat/fork): everything up to one of Sonic's replies is copied into a new conversation and the original is left alone. The two
storage shapes use the shared in-memory database (backend/tests/fake_message_db.py); the route is the real one, a FastAPI TestClient, with the database replaced."""
import copy

import pytest
from fastapi.testclient import TestClient

from backend.auth import isolation_auth as ia
from backend.tests.fake_message_db import FakeMessageDB
from backend.tests.import_app import import_app
from backend.utils import conversation_fork as cf
from backend.utils import message_move, message_store

app_module = import_app()
ME, OTHER = "alice@example.com", "bob@example.com"


def thread(n):
    return [{"type": "human" if i % 2 == 0 else "ai", "content": f"m{i}"} for i in range(n)]      # Sonic's replies are m1, m3, m5


def stored(db, n=6, user=ME, session="s", split=False, messages=None, title="T"):
    db["conversations"].docs.append({"username": user, "session_id": session, "title": title, "created_at": "c", "updated_at": "u", "messages": messages if messages is not None else thread(n)})
    if split:
        assert message_move.copy_thread(db, {"username": user, "session_id": session}) == "moved"
        next(d for d in db["conversations"].docs if d["username"] == user and d["session_id"] == session)["messages"] = []


def texts(db, user, session):
    header = next((d for d in db["conversations"].docs if d["username"] == user and d["session_id"] == session), None)
    if header is None:
        return None
    return [m["content"] for m in message_store.messages_of(db, header)]


def header_of(db, user, session):
    return next(d for d in db["conversations"].docs if d["username"] == user and d["session_id"] == session)


@pytest.fixture()
def db(monkeypatch):
    database = FakeMessageDB()
    monkeypatch.setattr(message_store, "_index_ready", False)
    return database


# ---- the copy, in both storage shapes ---------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("split", [True, False])
def test_the_branch_holds_everything_up_to_that_reply_and_the_original_is_untouched(db, split):
    stored(db, 6, split=split)
    stored(db, 6, user=OTHER, split=split)            # another person's thread with the same id and the same words
    out = cf.fork(db, ME, "s", 1, "m3", new_session_id="new")
    assert out["session_id"] == "new" and out["copied"] == 4 and out["title"] == "T (branch)"
    assert texts(db, ME, "new") == ["m0", "m1", "m2", "m3"]
    assert texts(db, ME, "s") == [f"m{i}" for i in range(6)]
    assert texts(db, OTHER, "s") == [f"m{i}" for i in range(6)] and texts(db, OTHER, "new") is None


@pytest.mark.parametrize("split", [True, False])
def test_the_last_reply_branches_the_whole_conversation_and_the_branch_has_its_own_dates_and_shape(db, split):
    stored(db, 6, split=split)
    out = cf.fork(db, ME, "s", 0, "m5", new_session_id="new")
    assert out["copied"] == 6 and texts(db, ME, "new") == [f"m{i}" for i in range(6)]
    header = header_of(db, ME, "new")
    assert bool(header.get(message_store.SPLIT)) == split and header["created_at"] == header["updated_at"] != "c"


@pytest.mark.parametrize("split", [True, False])
def test_a_reply_that_does_not_begin_as_the_page_said_copies_nothing(db, split):
    stored(db, 6, split=split)
    with pytest.raises(cf.ForkError) as caught:
        cf.fork(db, ME, "s", 1, "something else", new_session_id="new")
    assert caught.value.code == "changed" and texts(db, ME, "new") is None


@pytest.mark.parametrize("split", [True, False])
def test_a_missing_conversation_other_peoples_thread_or_too_few_replies_are_not_found(db, split):
    stored(db, 6, user=OTHER, split=split)
    stored(db, 2, split=split, session="short")
    for session, from_end in [("s", 0), ("gone", 0), ("short", 1)]:
        with pytest.raises(cf.ForkError) as caught:
            cf.fork(db, ME, session, from_end, "m1", new_session_id="new")
        assert caught.value.code == "not_found", (session, from_end)
    assert texts(db, ME, "new") is None


@pytest.mark.parametrize("bad", [-1, 1000, True, "1", None, 1.5])
def test_an_odd_from_end_is_refused_before_anything_is_read(db, bad):
    stored(db, 6, split=True)
    db["conversations"].reads.clear()
    with pytest.raises(cf.ForkError):
        cf.fork(db, ME, "s", bad, "m3")
    assert db["conversations"].reads == []


@pytest.mark.parametrize("split", [True, False])
def test_a_branch_longer_than_the_limit_is_refused(db, split, monkeypatch):
    stored(db, 6, split=split)
    monkeypatch.setattr(cf, "MAX_COPY", 3)
    with pytest.raises(cf.ForkError) as caught:
        cf.fork(db, ME, "s", 0, "m5", new_session_id="new")
    assert caught.value.code == "too_long" and texts(db, ME, "new") is None
    assert cf.fork(db, ME, "s", 2, "m1", new_session_id="new")["copied"] == 2          # a shorter branch of the same thread is fine


def test_the_branch_of_a_branch_keeps_one_suffix_and_a_long_title_stays_short():
    assert cf.branch_title("Trip plan") == "Trip plan (branch)"
    assert cf.branch_title("Trip plan (branch)") == "Trip plan (branch)"
    assert cf.branch_title("") == "New conversation (branch)" and cf.branch_title(None) == "New conversation (branch)"
    long = cf.branch_title("x" * 200)
    assert len(long) == cf.MAX_TITLE and long.endswith(" (branch)")


def test_only_the_beginning_of_a_reply_has_to_match_and_the_list_helpers_find_the_nth_reply():
    assert cf.same_start("hello there friend", "hello  there friend and more the page drew")
    assert cf.same_start("a" * 300, "a" * 200 + "b" * 50)         # beyond the first 200 characters the ends may differ
    assert not cf.same_start("hello", "help") and not cf.same_start("hello", "") and cf.same_start("", "")
    messages = thread(6) + [{"type": "system", "content": "marker"}]
    assert cf.ai_position(messages, 0) == 5 and cf.ai_position(messages, 2) == 1 and cf.ai_position(messages, 3) is None
    assert cf.cut_list(messages, 1, "m3") == 3
    with pytest.raises(cf.ForkError):
        cf.cut_list(messages, 1, "nope")


# ---- photos and the text of files --------------------------------------------------------------------------------------------------------------------

def with_files():
    messages = thread(6)
    messages[0] = {"type": "human", "content": "m0", "attachment_names": ["pic.png", "b.png", "notes.txt"],
                   "attachments": [{"filename": "pic.png", "gridfs_id": "old1"}, {"filename": "b.png", "gridfs_id": "old2"}]}
    messages[4] = {"type": "human", "content": "m4", "attachment_names": ["later.txt"]}
    return messages


@pytest.mark.parametrize("split", [True, False])
def test_each_photo_in_the_branch_points_at_its_own_copy_and_one_that_cannot_be_copied_is_dropped(db, split):
    stored(db, split=split, messages=with_files())
    asked = []

    def copier(old):
        asked.append(old)
        return {"old1": "new1"}.get(old)

    out = cf.fork(db, ME, "s", 1, "m3", copy_photo=copier, new_session_id="new")
    first = message_store.messages_of(db, header_of(db, ME, "new"))[0]
    assert first["attachments"] == [{"filename": "pic.png", "gridfs_id": "new1"}] and first["attachment_names"] == ["pic.png", "b.png", "notes.txt"]
    assert (out["photos"], out["dropped"], asked) == (1, 1, ["old1", "old2"])
    original = message_store.messages_of(db, header_of(db, ME, "s"))[0]
    assert [a["gridfs_id"] for a in original["attachments"]] == ["old1", "old2"]          # the original still has its own


def test_without_a_copier_no_photo_is_left_pointing_at_the_original(db):
    stored(db, messages=with_files())
    out = cf.fork(db, ME, "s", 1, "m3", new_session_id="new")
    first = header_of(db, ME, "new")["messages"][0]
    assert "attachments" not in first and out["dropped"] == 2 and first["attachment_names"][0] == "pic.png"


def test_the_text_of_the_files_in_the_branch_is_copied_and_nothing_else_is(db):
    stored(db, messages=with_files())
    docs = db["session_documents"]
    docs.docs += [{"username": ME, "session_id": "s", "filename": "notes.txt", "text": "N"}, {"username": ME, "session_id": "s", "filename": "later.txt", "text": "L"},
                  {"username": ME, "session_id": "other", "filename": "notes.txt", "text": "X"}, {"username": OTHER, "session_id": "s", "filename": "notes.txt", "text": "Y"}]
    out = cf.fork(db, ME, "s", 1, "m3", new_session_id="new")          # the branch ends at m3, so later.txt (sent with m4) is not in it
    copied = [d for d in docs.docs if d["session_id"] == "new"]
    assert out["documents"] == 1 and [(d["username"], d["filename"], d["text"]) for d in copied] == [(ME, "notes.txt", "N")]
    assert len(docs.docs) == 5 and [d["text"] for d in docs.docs if d["session_id"] == "s" and d["username"] == ME] == ["N", "L"]


def test_a_second_conversation_of_theirs_is_never_touched_by_a_branch(db):
    stored(db, 6, session="t")
    stored(db, 6, session="s")
    cf.fork(db, ME, "s", 1, "m3", new_session_id="new")
    assert texts(db, ME, "t") == [f"m{i}" for i in range(6)] and len([d for d in db["conversations"].docs if d["username"] == ME]) == 3


# ---- the route ---------------------------------------------------------------------------------------------------------------------------------------

@pytest.fixture()
def calls(monkeypatch, db):
    made = []
    monkeypatch.setattr(app_module, "get_db", lambda: db)
    monkeypatch.setattr(app_module.conversation_summary_utils, "load", lambda d, u, s: made.append(("load_summary", u, s)) or {"folded_upto": 2, "items": []})
    monkeypatch.setattr(app_module.conversation_summary_utils, "save", lambda d, u, s, summary, now: made.append(("save_summary", u, s, summary["folded_upto"])))
    monkeypatch.setattr(app_module, "copy_chat_photo", lambda d, u, new_session, old: made.append(("photo", u, new_session, old)) or f"copy-of-{old}")
    return made


@pytest.fixture()
def member():
    app_module.app.dependency_overrides[ia.get_current_user] = lambda: {"sub": ME, "email": ME}
    yield TestClient(app_module.app, raise_server_exceptions=False)
    app_module.app.dependency_overrides.clear()


def test_the_route_branches_into_a_new_conversation_and_carries_the_summary_that_fits(member, db, calls):
    stored(db, 6, split=True)
    response = member.post("/api/chat/fork", json={"session_id": "s", "text": "m3", "from_end": 1})
    body = response.json()
    assert response.status_code == 200 and body["status"] == "branched" and body["copied"] == 4 and body["title"] == "T (branch)"
    new = body["session_id"]
    assert new != "s" and texts(db, ME, new) == ["m0", "m1", "m2", "m3"] and texts(db, ME, "s") == [f"m{i}" for i in range(6)]
    assert calls == [("load_summary", ME, "s"), ("save_summary", ME, new, 2)]


def test_a_summary_that_reaches_past_the_branch_is_not_carried(member, db, calls, monkeypatch):
    stored(db, 6, split=True)
    monkeypatch.setattr(app_module.conversation_summary_utils, "load", lambda d, u, s: {"folded_upto": 5, "items": []})
    assert member.post("/api/chat/fork", json={"session_id": "s", "text": "m3", "from_end": 1}).status_code == 200
    assert not [c for c in calls if c[0] == "save_summary"]


def test_the_route_copies_each_photo_through_the_account_that_owns_it(member, db, calls):
    stored(db, messages=with_files())
    response = member.post("/api/chat/fork", json={"session_id": "s", "text": "m3", "from_end": 1})
    new = response.json()["session_id"]
    assert [c for c in calls if c[0] == "photo"] == [("photo", ME, new, "old1"), ("photo", ME, new, "old2")]
    assert [a["gridfs_id"] for a in header_of(db, ME, new)["messages"][0]["attachments"]] == ["copy-of-old1", "copy-of-old2"]


def test_a_changed_missing_or_too_long_reply_answers_plainly_and_copies_nothing(member, db, calls, monkeypatch):
    stored(db, 6, split=True)
    assert member.post("/api/chat/fork", json={"session_id": "s", "text": "not it", "from_end": 1}).status_code == 409
    assert member.post("/api/chat/fork", json={"session_id": "gone", "text": "m3", "from_end": 0}).status_code == 404
    monkeypatch.setattr(cf, "MAX_COPY", 2)
    assert member.post("/api/chat/fork", json={"session_id": "s", "text": "m5", "from_end": 0}).status_code == 413
    assert len([d for d in db["conversations"].docs]) == 1 and not [c for c in calls if c[0] == "save_summary"]


def test_a_guest_cannot_branch_and_names_in_the_request_are_ignored(db, calls):
    stored(db, 6, user="victim@example.com", split=True)
    client = TestClient(app_module.app, raise_server_exceptions=False)
    response = client.post("/api/chat/fork", headers={"X-Principal": "guest"}, json={"session_id": "s", "text": "m3", "from_end": 1, "username": "victim@example.com"})
    assert response.status_code == 403 and len(db["conversations"].docs) == 1 and calls == []


def test_a_request_with_odd_fields_is_refused_before_anything_runs(member, db, calls):
    stored(db, 6, split=True)
    for body in [{"session_id": "s", "text": "m3", "from_end": -1}, {"session_id": "s", "text": "m3", "from_end": 5000}, {"session_id": ["s"], "text": "m3"}, {"text": "m3"}]:
        assert member.post("/api/chat/fork", json=body).status_code == 422
    assert calls == [] and len(db["conversations"].docs) == 1


def test_without_a_database_the_local_file_thread_is_branched(member, calls, monkeypatch):
    saved = []
    threads = [{"session_id": "s", "title": "T", "messages": thread(6)}]
    monkeypatch.setattr(app_module, "get_db", lambda: None)
    monkeypatch.setattr(app_module, "load_user_conversations", lambda username: copy.deepcopy(threads))
    monkeypatch.setattr(app_module, "save_user_conversations", lambda username, rows: saved.append((username, rows)))
    response = member.post("/api/chat/fork", json={"session_id": "s", "text": "m3", "from_end": 1})
    assert response.status_code == 200 and response.json()["copied"] == 4
    (username, rows), = saved
    new = next(r for r in rows if r["session_id"] != "s")
    assert username == ME and [m["content"] for m in new["messages"]] == ["m0", "m1", "m2", "m3"] and new["title"] == "T (branch)"
    assert len(next(r for r in rows if r["session_id"] == "s")["messages"]) == 6


# ---- copying one stored photo -------------------------------------------------------------------------------------------------------------------------

class _FakeGridFS:
    """A stand-in for gridfs.GridFS: files by id, each with bytes, a name and metadata."""
    store = {}
    puts = []

    def __init__(self, db):
        pass

    def get(self, object_id):
        found = self.store[str(object_id)]
        return type("File", (), {"metadata": found["metadata"], "filename": found["filename"], "read": lambda _self: found["bytes"]})()

    def put(self, data, filename=None, metadata=None):
        self.puts.append((data, filename, metadata))
        return "f" * 23 + "9"


@pytest.fixture()
def photos(monkeypatch):
    from backend.utils import attachment_utils
    _FakeGridFS.store = {"a" * 24: {"bytes": b"PNG", "filename": "pic.png", "metadata": {"username": ME, "session_id": "s", "kind": "chat_attachment", "content_type": "image/png"}},
                         "b" * 24: {"bytes": b"X", "filename": "theirs.png", "metadata": {"username": OTHER, "session_id": "s", "kind": "chat_attachment"}},
                         "c" * 24: {"bytes": b"X", "filename": "kb.png", "metadata": {"username": ME, "kind": "kb_image"}}}
    _FakeGridFS.puts = []
    monkeypatch.setattr(attachment_utils, "GridFS", _FakeGridFS)
    return attachment_utils


def test_a_photo_is_copied_with_the_new_conversation_in_its_details_and_everything_else_kept(photos):
    new = photos.copy_chat_photo(object(), ME, "new", "a" * 24)
    assert new == "f" * 23 + "9"
    (data, filename, metadata), = _FakeGridFS.puts
    assert (data, filename) == (b"PNG", "pic.png") and metadata == {"username": ME, "session_id": "new", "kind": "chat_attachment", "content_type": "image/png"}


def test_somebody_elses_photo_a_non_chat_file_a_missing_file_and_a_bad_id_are_not_copied(photos):
    for gridfs_id in ["b" * 24, "c" * 24, "d" * 24, "not-an-id", ""]:
        assert photos.copy_chat_photo(object(), ME, "new", gridfs_id) is None, gridfs_id
    assert _FakeGridFS.puts == []
