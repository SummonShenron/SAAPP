"""The Tokens card's figures (backend/utils/turn_tokens.py): saved with each reply, added up for the conversation, and the cost kept to admins on the server."""
import asyncio
import pathlib

from langchain_core.messages import AIMessage

from backend.utils import app_utils, llm_turns, turn_tokens

ROOT = pathlib.Path(__file__).resolve().parents[2]
SAVED = {"in": 1000, "cached": 400, "out": 50, "calls": 2, "cost_micro": 5000}


def _message(**counts):
    return {"type": "ai", "content": "x", "tokens": {**SAVED, **counts}}


class _Conversations:
    def __init__(self, doc):
        self.doc, self.asked = doc, []

    def find_one(self, query, projection):
        self.asked.append((query, projection))
        return self.doc


def _db(*messages):
    return {"conversations": _Conversations({"messages": list(messages)})}


def test_the_counts_come_from_the_turn_the_app_already_keeps():
    turn = llm_turns.Turn("jack")
    assert turn_tokens.of(turn) is None          # no model call, nothing to say
    turn.calls, turn.input, turn.cached, turn.output, turn.cost_micro = 2, 1000, 400, 50, 5000
    assert turn_tokens.of(turn) == SAVED
    assert turn_tokens.marks(turn, guest=False) == {"tokens": SAVED}
    assert turn_tokens.marks(turn, guest=True) == {}
    assert turn_tokens.of(None) is None


def test_only_whole_counts_are_read_back():
    assert turn_tokens.clean(SAVED) == SAVED
    for bad in (None, "1000", {**SAVED, "in": -1}, {**SAVED, "out": "5"}, {**SAVED, "calls": True}, {**SAVED, "calls": 0}, {**SAVED, "in": 10 ** 13}):
        assert turn_tokens.clean(bad) is None, bad


def test_a_conversation_adds_up_and_only_an_admin_is_told_the_cost():
    messages = [{"type": "human", "content": "hi"}, _message(), {"type": "ai", "content": "older, no counts"}, _message(**{"in": 3000, "out": 10, "cost_micro": 2000})]
    admin = turn_tokens.summarize(messages, admin=True)
    assert admin["replies"] == 2
    assert admin["conversation"] == {"in": 4000, "cached": 800, "out": 60, "calls": 4, "cost_usd": 0.007}
    assert admin["last"] == {"in": 3000, "cached": 400, "out": 10, "calls": 2, "cost_usd": 0.002}
    other = turn_tokens.summarize(messages, admin=False)
    assert "cost_usd" not in other["conversation"] and "cost_usd" not in other["last"] and "cost_micro" not in str(other)
    assert other["conversation"]["in"] == 4000
    assert turn_tokens.summarize([{"type": "ai", "content": "x"}], admin=True) is None


def test_a_cost_of_nothing_priced_is_left_out_rather_than_shown_as_free():
    assert "cost_usd" not in turn_tokens.summarize([_message(cost_micro=0)], admin=True)["last"]


def test_only_the_counts_are_read_from_the_database_and_a_failure_is_no_figure():
    db = _db(_message())
    assert turn_tokens.for_conversation(db, "jack", "s1", False, None)["conversation"]["in"] == 1000
    assert db["conversations"].asked == [({"username": "jack", "session_id": "s1"}, {"_id": 0, "split": 1, "messages.tokens": 1})]
    assert turn_tokens.for_conversation(None, "jack", "s1", False, lambda u, s: {"messages": [_message()]})["replies"] == 1
    assert turn_tokens.for_conversation({}, "jack", "s1", False, None) is None          # no collection: it raises inside, and the reply goes on


def test_a_page_never_carries_a_messages_counts_and_the_newest_page_carries_the_figures():
    page = {"messages": [_message()], "start": 0, "total": 1}
    shown = turn_tokens.on_page(page, _db(_message()), "jack", "s1", True, False, False, None)
    assert shown["messages"] == [{"type": "ai", "content": "x"}] and shown["token_usage"]["conversation"]["in"] == 1000
    assert page["messages"][0]["tokens"] == SAVED          # the caller's page is not changed
    for newest, guest in ((False, False), (True, True)):
        other = turn_tokens.on_page(page, _db(_message()), "jack", "s1", newest, guest, True, None)
        assert "token_usage" not in other and "tokens" not in other["messages"][0]


def test_the_counts_survive_being_saved_and_loaded():
    saved = app_utils._serialize_messages([AIMessage(content="x", additional_kwargs={"tokens": SAVED}), AIMessage(content="y", additional_kwargs={"tokens": {"in": "nonsense"}})])
    assert saved[0]["tokens"] == SAVED and "tokens" not in saved[1]
    loaded = app_utils._deserialize_messages(saved)
    assert loaded[0].additional_kwargs["tokens"] == SAVED and "tokens" not in loaded[1].additional_kwargs


def test_the_conversation_endpoint_shows_the_cost_to_an_admin_only(monkeypatch):
    from backend.tests.import_app import import_app

    app = import_app()
    page = {"session_id": "s1", "title": "t", "messages": [_message()], "start": 0, "total": 1}
    monkeypatch.setattr(app, "load_user_conversation_page", lambda *a: dict(page))
    monkeypatch.setattr(app, "get_db", lambda: _db(_message()))
    monkeypatch.setattr(app, "load_directory", lambda: {})
    for admin in (True, False):
        monkeypatch.setattr(app, "is_global_admin", lambda directory, username, admin=admin: admin)
        result = asyncio.run(app.get_conversation("s1", limit=100, before=None, current_user={"sub": "jack"}))
        assert ("cost_usd" in result["token_usage"]["conversation"]) is admin
        assert "tokens" not in result["messages"][0]
    older = asyncio.run(app.get_conversation("s1", limit=100, before=5, current_user={"sub": "jack"}))
    assert "token_usage" not in older


def test_the_reply_saves_its_counts_before_it_is_stored_and_then_sends_the_figures():
    source = (ROOT / "app.py").read_text(encoding="utf-8")
    marked = source.index("used = turn_tokens.marks(llm_turn, is_guest_username(username))")
    saved = source.index("await asyncio.to_thread(save_conversation_turn, username, session_id, chat_sessions[history_key])", marked)
    sent = source.index("{'event': 'tokens', **token_figures}", saved)
    assert "ai_message.additional_kwargs.update(used)" in source[marked:saved]
    assert "turn_tokens.for_conversation, get_db(), username, session_id, is_admin_user, load_user_conversation" in source[saved:sent]
    assert "AIMessage(content=stopped_note, additional_kwargs=turn_tokens.marks(llm_turn, is_guest_username(username)))" in source          # a stopped reply was paid for too


def test_a_reply_that_ends_early_still_saves_what_it_used():
    source = (ROOT / "app.py").read_text(encoding="utf-8")
    mark = "additional_kwargs=turn_tokens.marks(llm_turn, is_guest_username(username))"
    assert source.count('AIMessage(content="_[Stopped by user before responding]_", ' + mark + ")") == 2          # Stop mid-investigation, and Stop at the support card
    assert "chat_sessions[history_key].append(stamp(AIMessage(content=card_text, " + mark + ")))" in source          # a reply that ends at an approval card
