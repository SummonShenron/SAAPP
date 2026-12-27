"""Whose conversations POST /api/chat/clear may empty. It once took the name from the request, and the guest identity needs no token, so anyone who knew a person's email could delete every conversation they had
(found 2026-12-04). Real route, a FastAPI TestClient, every delete replaced by a recorder: no model, no database."""
import pytest
from fastapi.testclient import TestClient

from backend.auth import isolation_auth as ia
from backend.tests.import_app import import_app

app_module = import_app()
GUEST = {"X-Principal": "guest"}
WIDGET = {"X-Principal": "guest_bty"}
GUEST_NAME, WIDGET_NAME = "guest-recruiter@example.com", "guest_bty"
VICTIM, MEMBER = "victim@example.com", "alice@example.com"


@pytest.fixture()
def calls(monkeypatch):
    """Every way the endpoint can delete something, recorded as (what, whose, which conversation)."""
    made = []

    def record(what):
        def fake(*args):
            who = [a for a in args if a is not None]                          # get_db() is None here
            made.append((what, who[0], who[1] if len(who) > 1 and what not in ("save",) else None))
        return fake

    async def checkpoint(username, session_id):
        made.append(("checkpoint", username, session_id))

    monkeypatch.setattr(app_module, "get_db", lambda: None)
    monkeypatch.setattr(app_module, "save_conversation_turn", lambda username, session_id, messages: made.append(("save", username, session_id)))
    monkeypatch.setattr(app_module, "delete_user_conversation", record("delete"))
    monkeypatch.setattr(app_module, "_delete_checkpoint_thread", checkpoint)
    monkeypatch.setattr(app_module, "delete_session_attachments", record("attachments"))
    monkeypatch.setattr(app_module, "list_user_conversation_summaries", lambda username: made.append(("list", username, None)) or [{"session_id": "c1"}, {"session_id": "c2"}])
    monkeypatch.setattr(app_module.conversation_summary_utils, "clear", record("summary"))
    monkeypatch.setattr(app_module.conversation_summary_utils, "clear_all", record("summaries"))
    monkeypatch.setattr(app_module.read_log_utils, "clear", record("read_log"))
    monkeypatch.setattr(app_module.read_log_utils, "clear_all", record("read_logs"))
    monkeypatch.setattr(app_module.sonic_folder_utils, "delete_session_scratch", record("scratch"))
    monkeypatch.setattr(app_module.sonic_folder_utils, "delete_all_scratch", record("all_scratch"))
    return made


@pytest.fixture()
def client():
    return TestClient(app_module.app, raise_server_exceptions=False)


@pytest.fixture()
def member(client):
    app_module.app.dependency_overrides[ia.get_current_user] = lambda: {"sub": MEMBER, "email": MEMBER}
    yield client
    app_module.app.dependency_overrides.clear()


@pytest.mark.parametrize("headers,own", [(GUEST, GUEST_NAME), (WIDGET, WIDGET_NAME)])
def test_a_guest_who_names_someone_else_only_ever_reaches_the_guests_own(client, calls, monkeypatch, headers, own):
    monkeypatch.setitem(app_module.chat_sessions, f"{VICTIM}::their-1", ["kept"])
    response = client.post("/api/chat/clear", headers=headers, json={"username": VICTIM, "session_id": "their-1"})
    assert response.status_code == 200
    assert calls and {whose for _, whose, _ in calls} == {own}
    assert app_module.chat_sessions[f"{VICTIM}::their-1"] == ["kept"]


@pytest.mark.parametrize("headers,own", [(GUEST, GUEST_NAME), (WIDGET, WIDGET_NAME)])
@pytest.mark.parametrize("body", [{"username": VICTIM}, {}, {"session_id": ""}, {"session_id": None}])
def test_a_guest_cannot_wipe_everything_because_every_visitor_shares_the_one_account(client, calls, monkeypatch, headers, own, body):
    monkeypatch.setitem(app_module.chat_sessions, f"{own}::another-visitor", ["kept"])
    monkeypatch.setitem(app_module.chat_sessions, f"{VICTIM}::their-1", ["kept"])
    response = client.post("/api/chat/clear", headers=headers, json=body)
    assert response.status_code == 400 and response.json()["detail"] == "Say which conversation to clear."
    assert calls == []
    assert app_module.chat_sessions[f"{own}::another-visitor"] == ["kept"] and app_module.chat_sessions[f"{VICTIM}::their-1"] == ["kept"]


def test_a_guest_can_still_empty_the_one_conversation_whose_id_they_hold(client, calls, monkeypatch):
    monkeypatch.setitem(app_module.chat_sessions, f"{GUEST_NAME}::mine", ["old"])
    response = client.post("/api/chat/clear", headers=GUEST, json={"session_id": "mine"})
    assert response.status_code == 200 and response.json() == {"status": "cleared", "count": 1}
    assert ("save", GUEST_NAME, "mine") in calls
    assert f"{GUEST_NAME}::mine" not in app_module.chat_sessions


def test_a_member_who_names_someone_else_clears_only_their_own(member, calls, monkeypatch):
    monkeypatch.setitem(app_module.chat_sessions, f"{VICTIM}::their-1", ["kept"])
    assert member.post("/api/chat/clear", json={"username": VICTIM, "session_id": "their-1"}).status_code == 200
    assert calls and {whose for _, whose, _ in calls} == {MEMBER}
    calls.clear()
    response = member.post("/api/chat/clear", json={"username": VICTIM})
    assert response.json() == {"status": "cleared", "count": 2}
    assert ("delete", MEMBER, "c1") in calls and ("delete", MEMBER, "c2") in calls
    assert {whose for _, whose, _ in calls} == {MEMBER}
    assert app_module.chat_sessions[f"{VICTIM}::their-1"] == ["kept"]


@pytest.mark.parametrize("body", [{"session_id": {"$ne": None}}, {"session_id": ["c1", "c2"]}, {"session_id": 7}, {"session_id": False}, ["c1"], "c1"])
def test_a_conversation_id_that_is_not_text_is_refused_before_anything_is_deleted(client, member, calls, body):
    """A query object in place of the id would have matched many conversations at once."""
    response = member.post("/api/chat/clear", json=body)
    assert response.status_code == 400
    assert calls == []
    app_module.app.dependency_overrides.clear()
    assert client.post("/api/chat/clear", headers=GUEST, json=body).status_code == 400
    assert calls == []


def test_clearing_or_deleting_takes_other_agents_messages_out_of_the_chats(member, calls, monkeypatch):
    """What Muse or home Sonnet passed to Sonic is shown in a chat (backend/utils/peer_asks.py): an emptied or deleted chat must not keep showing it."""
    unlinked = []
    monkeypatch.setattr(app_module.peer_asks, "unlink", lambda db, username, session_id=None: unlinked.append((username, session_id)))
    member.post("/api/chat/clear", json={"session_id": "c1"})
    member.post("/api/chat/clear", json={})
    monkeypatch.setattr(app_module, "delete_user_conversation", lambda username, session_id: True)
    monkeypatch.setattr(app_module.training_pairs, "clear", lambda *args: None)
    assert member.delete("/api/conversations/c2").status_code == 200
    assert unlinked == [(MEMBER, "c1"), (MEMBER, None), (MEMBER, "c2")]
