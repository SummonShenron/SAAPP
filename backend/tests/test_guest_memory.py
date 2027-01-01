"""The shared guest keeps no memory (backend/utils/guest_names.py).

The hole (architecture audit, 2026-12-17): every visitor to the public demo is ONE identity, yet the memory layer stored under that name. A guest's turn was summarised into a note, "remember this" saved a fact, and a
thumbs-down saved a correction, all under `guest-recruiter@example.com`; the next visitor's replies recalled them and `/api/memory/notes` listed them. The memory layer now refuses the guest itself, so a caller that
forgets to check cannot bring the leak back. Each test pairs the guest (nothing read, nothing written) with a signed-in person (everything still works). No database, no model.
"""
import asyncio
from types import SimpleNamespace

import pytest
from langchain_core.messages import HumanMessage

from backend.auth.isolation_auth import GUEST_SUBJECTS
from backend.services import agent_workflow as aw
from backend.services import local_workspace, memory_search
from backend.tests.import_app import import_app
from backend.utils import app_utils, guest_names, memory_erase, memory_notes, memory_utils

app_module = import_app()
GUEST = "guest-recruiter@example.com"
BTY = "guest_bty"
MEMBER = "jack@example.com"


class Untouchable:
    """A store or database that fails the test if anything at all is asked of it."""

    def __getattr__(self, name):
        raise AssertionError(f"the shared guest's memory was reached through .{name}")

    def __getitem__(self, name):
        raise AssertionError(f"the shared guest's memory was reached through [{name!r}]")


class Recorder:
    """A store that records what is asked of it and then fails, like a search that found a problem: the member path catches that, the guest path must never get this far."""

    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        self.calls.append(name)
        raise RuntimeError("recorded")

    def __getitem__(self, name):
        self.calls.append(f"[{name}]")
        raise RuntimeError("recorded")


# ---- who is a guest -----------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_every_name_the_guest_can_sign_in_as_is_a_guest_and_one_list_serves_the_whole_app():
    assert GUEST_SUBJECTS <= guest_names.GUEST_USERNAMES, "a name the token layer produces must be one the memory layer refuses"
    assert local_workspace._GUEST_USERNAMES is guest_names.GUEST_USERNAMES
    for name in (GUEST, BTY, "guest_bty@bty.local", "guest", "  Guest-Recruiter@Example.com "):
        assert guest_names.is_guest(name), name
    for name in (MEMBER, "", None, "guest2", "not-guest-recruiter@example.com", "default_user"):
        assert not guest_names.is_guest(name), name


# ---- facts ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_a_guest_has_no_facts_and_nothing_is_saved_for_one_while_a_member_still_saves_and_loads(monkeypatch, tmp_path):
    monkeypatch.setattr(memory_utils, "get_db", lambda: Untouchable())
    assert memory_utils.load_user_facts(GUEST) == [] and memory_utils.load_user_facts(BTY) == []
    fact = memory_utils.UserFact(id="f1", username=MEMBER, category="preference", fact="likes jazz", created_at="2026-12-17T00:00:00+00:00", updated_at="2026-12-17T00:00:00+00:00")
    memory_utils.save_user_facts(GUEST, [fact])          # would raise through Untouchable if it tried the database
    monkeypatch.setattr(memory_utils, "get_db", lambda: None)
    monkeypatch.setattr(memory_utils, "_get_user_file", lambda username: str(tmp_path / f"{username}.json"))
    memory_utils.save_user_facts(GUEST, [fact])
    assert not (tmp_path / f"{GUEST}.json").exists(), "not even the local file"
    memory_utils.save_user_facts(MEMBER, [fact])
    assert [f.fact for f in memory_utils.load_user_facts(MEMBER)] == ["likes jazz"] and memory_utils.load_user_facts(GUEST) == []


# ---- semantic notes -------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_nothing_is_written_to_semantic_memory_for_a_guest_and_a_member_still_writes():
    class Store:
        def __init__(self):
            self.added = []

        def add_texts(self, texts, metadatas):
            self.added.append((texts, metadatas))

    store = Store()
    memory_search.embed_and_store_memory_chunk(store, GUEST, "a note about the visitor")
    memory_search.embed_and_store_memory_chunk(store, BTY, "a note about the visitor")
    assert store.added == []
    memory_search.embed_and_store_memory_chunk(store, MEMBER, "a note about jack")
    assert len(store.added) == 1 and store.added[0][1][0]["username"] == MEMBER


def test_a_guest_recalls_nothing_and_the_store_is_never_asked_while_a_member_search_does_reach_it():
    store = Recorder()          # these searches catch a failing store and answer [], so "nothing came back" proves nothing: what matters is that it was never asked
    for name in (GUEST, BTY):
        assert memory_search.retrieve_user_memory(store, name, "what do I like") == []
        assert memory_search.retrieve_relevant_memory_items(store, name, "what do I like") == []
        assert memory_search.recall_explicit(store, name, "do you remember what I like") == []
        assert asyncio.run(memory_search.recall_with_second_look(store, name, "what do I like")) == ""
    assert store.calls == [], "the store was asked about a guest"
    for search in (lambda s: memory_search.retrieve_user_memory(s, MEMBER, "what do I like"),
                   lambda s: memory_search.retrieve_relevant_memory_items(s, MEMBER, "what do I like"),
                   lambda s: memory_search.recall_explicit(s, MEMBER, "do you remember what I like")):
        seen = Recorder()
        search(seen)
        assert seen.calls, "a signed-in person's search still reaches the store"


def test_a_guests_turn_is_never_summarised_into_a_note_and_costs_no_model_call_while_a_members_still_is(monkeypatch):
    asked = []

    async def summarize(question, answer, **kwargs):
        asked.append(question)
        return None                                    # "not worth remembering": enough to prove it was reached

    monkeypatch.setattr(app_utils, "summarize_turn", summarize)
    monkeypatch.setattr(app_utils, "_known_vocabulary", lambda username: "")
    asyncio.run(app_utils.index_conversation_turn(Untouchable(), GUEST, "I like jazz", "Nice to know."))
    asyncio.run(app_utils.index_conversation_turn(Untouchable(), BTY, "I like jazz", "Nice to know."))
    assert asked == []
    asyncio.run(app_utils.index_conversation_turn(Recorder(), MEMBER, "I like jazz", "Nice to know."))
    assert asked == ["I like jazz"]


# ---- corrections (feedback) ----------------------------------------------------------------------------------------------------------------------------------------------------

def test_a_guests_feedback_is_not_kept_and_no_one_elses_is_shown_to_a_guest_while_members_keep_theirs(monkeypatch):
    saved = []
    monkeypatch.setattr(app_utils, "get_db", lambda: {"corrections": SimpleNamespace(insert_one=lambda doc: saved.append(doc))})
    monkeypatch.setattr(app_utils, "embed_text", lambda text: [0.1, 0.2])
    app_utils.save_correction(GUEST, "what is this", "a bad reply", "wrong", "other")
    assert saved == []
    app_utils.save_correction(MEMBER, "what is this", "a bad reply", "wrong", "other")
    assert [doc["username"] for doc in saved] == [MEMBER]
    looked = Recorder()
    embedded = []
    monkeypatch.setattr(app_utils, "get_db", lambda: looked)
    monkeypatch.setattr(app_utils, "embed_text", lambda text: embedded.append(text) or None)
    assert app_utils.fetch_relevant_corrections(GUEST, "what is this thing then") == "" and looked.calls == [] and embedded == [], "nothing was embedded or searched for a guest"
    app_utils.fetch_relevant_corrections(MEMBER, "what is this thing then")
    assert embedded == ["what is this thing then"], "a signed-in person's feedback is still looked up"


# ---- what the Memory page and its endpoints return ---------------------------------------------------------------------------------------------------------------------

def test_a_guest_is_shown_no_notes_and_no_counts_whatever_is_stored_under_the_shared_name():
    db = Recorder()
    assert memory_notes.list_notes(db, GUEST) == {"notes": [], "total": 0}
    assert memory_erase.stored_counts(db, BTY) == {"notes": 0, "archived": 0, "reminders": 0}
    assert db.calls == [] and memory_erase.stored_counts(db, MEMBER) == {"notes": 0, "archived": 0, "reminders": 0} and db.calls, "a signed-in person's counts still read the database (and fail soft)"


def test_the_real_endpoints_return_nothing_to_a_guest_even_when_the_database_holds_the_previous_visitors_notes(monkeypatch):
    class Notes:
        def __init__(self):
            self.queries = []

        def find(self, *a, **k):
            self.queries.append("find")
            raise AssertionError("the notes collection was read for the guest")

        def count_documents(self, *a, **k):
            self.queries.append("count")
            raise AssertionError("the notes collection was counted for the guest")

    class Db(dict):
        pass

    monkeypatch.setattr(app_module, "get_db", lambda: Db({"user_memory_chunks": Notes(), "memory_chunk_archive": Notes()}))
    monkeypatch.setattr(memory_notes, "USER_MEMORY_COLLECTION", "user_memory_chunks")
    assert asyncio.run(app_module.list_memory_notes("", 0, {"sub": GUEST})) == {"notes": [], "total": 0}
    assert asyncio.run(app_module.memory_stored({"sub": GUEST})) == {"notes": 0, "archived": 0, "reminders": 0}
    monkeypatch.setattr(memory_utils, "get_db", lambda: Untouchable())
    listed = asyncio.run(app_module.list_memory({"sub": GUEST}))
    assert listed == [], "the facts list on the Memory page is empty for a guest"


# ---- "remember that ..." from a guest -------------------------------------------------------------------------------------------------------------------------------------------

def test_a_guest_who_says_remember_this_is_told_it_was_not_kept_and_nothing_is_saved(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("a fact was saved for the shared guest")

    monkeypatch.setattr(aw, "save_user_fact", boom)
    monkeypatch.setattr(aw, "embed_and_store_memory_chunk", boom)
    state = {"messages": [HumanMessage(content="remember that I like jazz")], "username": GUEST}
    out = asyncio.run(aw.memory_save_node(state, Untouchable()))
    assert out["memory_facts"] == [] and out["relevance_grade"] == "conversational"
    assert out["insight_answer"].startswith("Nothing was saved to memory") and "never say or imply that it was remembered" in out["insight_answer"]
    assert "keeps nothing" not in out["insight_answer"] and "never promise that the conversation itself is deleted or private" in out["insight_answer"], "the chat itself IS stored for a guest, so the reply must not promise otherwise"
    assert out["raw_generation"] == out["content_to_format"] == out["insight_answer"]


# ---- thumbs from a guest (PR 227 review) ---------------------------------------------------------------------------------------------------------------------------------------------

def test_a_guests_thumb_is_reported_as_not_kept_and_a_members_is_still_indexed(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("something was stored for a guest's thumb")

    body = {"user_prompt": "hi", "bad_response": "hello", "reason": "Positive feedback", "tag": "positive", "rating": "like", "session_id": "s1"}
    monkeypatch.setattr(app_module, "save_correction", boom)
    monkeypatch.setattr(app_module, "get_db", boom)
    for guest in (GUEST, BTY):
        out = asyncio.run(app_module.store_feedback(app_module.FeedbackPayload(**body), {"sub": guest}))
        assert out["status"] == "not_saved" and "not kept" in out["message"] and "indexed" not in out["message"]
    saved = []
    monkeypatch.setattr(app_module, "get_db", lambda: object())
    monkeypatch.setattr(app_module, "save_correction", lambda *a, **k: saved.append(a))
    monkeypatch.setattr(app_module.reply_stamp, "find", lambda *a, **k: None)
    monkeypatch.setattr(app_module.reply_stamp, "find_saved", lambda *a, **k: None)
    monkeypatch.setattr(app_module.training_pairs, "enabled_for", lambda username: False)
    out = asyncio.run(app_module.store_feedback(app_module.FeedbackPayload(**body), {"sub": MEMBER}))
    assert out["status"] == "success" and saved, "a signed-in person's thumb is stored as before"
