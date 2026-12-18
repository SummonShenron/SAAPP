"""Forgetting a fact also forgets its searchable copy (architecture audit, 2026-12-17).

"Remember that ..." stores the sentence twice: as a fact (the Memory page) and as a note that recall searches. Deleting the fact left the note, with nothing tying the two together, so
the thing the person told Sonic to forget could still be recalled. The note now carries the fact's id (older ones are matched by their exact text) and goes with the fact.
Also here: `embed_and_store_memory_chunk` says whether it stored the note, which compaction relies on before deleting anything."""
import asyncio
import re
from types import SimpleNamespace

import pytest
from langchain_core.messages import HumanMessage

from backend.services import agent_workflow as aw
from backend.services import memory_search
from backend.utils import memory_notes, memory_utils

ME, OTHER = "me@example.com", "other@example.com"


def matches(doc, query):
    for key, want in query.items():
        if key == "$or":
            if not any(matches(doc, clause) for clause in want):
                return False
        elif isinstance(want, dict):
            for op, arg in want.items():
                if op == "$in" and doc.get(key) not in arg:
                    return False
                if op == "$exists" and (key in doc) != arg:
                    return False
                if op == "$not" and not isinstance(arg, dict):
                    raise AssertionError("only {$not: {$regex: ...}} is used")
                if op == "$not" and re.search(arg["$regex"], str(doc.get(key) or "")):
                    return False
        elif doc.get(key) != want:
            return False
    return True


class Collection:
    def __init__(self, docs=()):
        self.docs = [dict(d) for d in docs]

    def delete_many(self, query):
        keep = [d for d in self.docs if not matches(d, query)]
        gone, self.docs = len(self.docs) - len(keep), keep
        return SimpleNamespace(deleted_count=gone)

    def ids(self):
        return sorted(d["_id"] for d in self.docs)


class Db(dict):
    pass


def db_with(notes, archive=()):
    return Db({memory_search.USER_MEMORY_COLLECTION: Collection(notes), memory_search.CHUNK_ARCHIVE_COLLECTION: Collection(archive)})


def note(_id, text, username=ME, **extra):
    return {"_id": _id, "username": username, "text": text, **extra}


# ---- the note a "remember that" leaves behind is removed with its fact ------------------------------------------------------------------------------------------------------

def test_the_note_tagged_with_the_fact_goes_and_other_notes_stay():
    db = db_with([
        note("tagged", "Likes jazz.", source_type="manual", fact_id="f1"),
        note("other-fact", "Likes tea.", source_type="manual", fact_id="f2"),
        note("chat", "Talked about music.", source_type="conversation_turn"),
    ])
    assert memory_notes.forget_chunks_of_fact(db, ME, "f1", "Likes jazz.") == 1
    assert db[memory_search.USER_MEMORY_COLLECTION].ids() == ["chat", "other-fact"]


def test_a_note_saved_before_notes_carried_an_id_is_matched_by_its_exact_text():
    db = db_with([
        note("legacy", "Likes jazz.", source_type="manual"),
        note("similar", "Likes jazz a lot.", source_type="manual"),
        note("same-words-from-a-chat", "Likes jazz.", source_type="conversation_turn"),
        note("merged", "Likes jazz.", source_type="compacted_summary", source_ref="compacted:2 chunks #0123456789ab"),
    ])
    assert memory_notes.forget_chunks_of_fact(db, ME, "f1", "  Likes jazz. ") == 1
    assert db[memory_search.USER_MEMORY_COLLECTION].ids() == ["merged", "same-words-from-a-chat", "similar"], "only the remembered sentence itself goes, not a look-alike or a merged summary"


def test_a_legacy_note_that_tidying_relabelled_without_merging_is_found_but_a_real_merge_and_another_facts_note_are_not():
    db = db_with([
        note("relabelled", "Likes jazz.", source_type="compacted_summary", source_ref="session-1"),
        note("relabelled-meta", "Likes jazz.", source_type="compacted_meta_summary"),
        note("merge", "Likes jazz.", source_type="compacted_summary", source_ref="compacted:3 chunks (session-1) #0123456789ab"),
        note("other-facts", "Likes jazz.", source_type="manual", fact_id="f2"),
        note("untagged", "Likes jazz.", source_type="manual"),
    ])
    assert memory_notes.forget_chunks_of_fact(db, ME, "f1", "Likes jazz.") == 3
    assert db[memory_search.USER_MEMORY_COLLECTION].ids() == ["merge", "other-facts"]


def test_nothing_of_another_persons_goes_even_with_the_same_text_or_fact_id():
    db = db_with([
        note("mine", "Likes jazz.", source_type="manual", fact_id="f1"),
        note("theirs-by-id", "Likes jazz.", username=OTHER, source_type="manual", fact_id="f1"),
        note("theirs-by-text", "Likes jazz.", username=OTHER, source_type="manual"),
    ])
    memory_notes.forget_chunks_of_fact(db, ME, "f1", "Likes jazz.")
    assert db[memory_search.USER_MEMORY_COLLECTION].ids() == ["theirs-by-id", "theirs-by-text"]


def test_an_archived_copy_goes_too_so_an_undo_cannot_bring_it_back():
    db = db_with(
        [note("n1", "Likes jazz.", source_type="manual", fact_id="f1")],
        archive=[note("a1", "Likes jazz.", source_type="manual", fact_id="f1"), note("a2", "Likes jazz.", source_type="manual"), note("a3", "Likes tea.", source_type="manual", fact_id="f2"),
                 note("a4", "Likes jazz.", username=OTHER, source_type="manual", fact_id="f1")],
    )
    memory_notes.forget_chunks_of_fact(db, ME, "f1", "Likes jazz.")
    assert db[memory_search.CHUNK_ARCHIVE_COLLECTION].ids() == ["a3", "a4"]


def test_no_database_no_guest_and_nothing_to_match_means_nothing_is_touched():
    class Untouchable:
        def __getitem__(self, name):
            raise AssertionError("the database was touched")

    assert memory_notes.forget_chunks_of_fact(None, ME, "f1", "x") == 0
    assert memory_notes.forget_chunks_of_fact(Untouchable(), "guest-recruiter@example.com", "f1", "x") == 0
    assert memory_notes.forget_chunks_of_fact(Untouchable(), ME, "", "   ") == 0
    assert memory_notes.forget_chunks_of_fact(Untouchable(), "", "f1", "x") == 0


def test_a_note_is_found_by_the_facts_id_even_after_the_fact_was_reworded():
    db = db_with([
        note("tagged-old-wording", "Likes jazz music.", source_type="manual", fact_id="f1"),
        note("untagged-new-wording", "Likes jazz and blues.", source_type="manual"),
    ])
    assert memory_notes.forget_chunks_of_fact(db, ME, "f1", "Likes jazz and blues.") == 2, "the id finds the old wording, the exact text finds the new"
    assert db[memory_search.USER_MEMORY_COLLECTION].ids() == []
    db = db_with([note("tagged-old-wording", "Likes jazz music.", source_type="manual", fact_id="f1")])
    assert memory_notes.forget_chunks_of_fact(db, ME, "f1", "Likes jazz and blues.") == 1


# ---- delete_user_fact ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------

@pytest.fixture
def local_facts(tmp_path, monkeypatch):
    monkeypatch.setattr(memory_utils, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(memory_utils, "get_db", lambda: None)
    monkeypatch.setattr(memory_utils, "embed_text", lambda text: None)          # no embeddings: facts are matched by wording, and nothing is judged by a model
    return tmp_path


def test_deleting_a_fact_asks_for_its_note_to_be_removed_by_id_and_text(local_facts, monkeypatch):
    saved = memory_utils.save_user_fact(ME, "Likes jazz.", category="preference")
    asked = []
    monkeypatch.setattr(memory_notes, "forget_chunks_of_fact", lambda db, username, fact_id, text: asked.append((username, fact_id, text)) or 1)
    assert memory_utils.delete_user_fact(ME, saved.id) is True
    assert asked == [(ME, saved.id, "Likes jazz.")]
    assert memory_utils.load_user_facts(ME) == []


def test_an_unknown_fact_id_removes_nothing_and_asks_for_nothing(local_facts, monkeypatch):
    memory_utils.save_user_fact(ME, "Likes jazz.", category="preference")
    monkeypatch.setattr(memory_notes, "forget_chunks_of_fact", lambda *a: pytest.fail("a note was removed for a fact that does not exist"))
    assert memory_utils.delete_user_fact(ME, "not-a-real-id") is False
    assert [f.fact for f in memory_utils.load_user_facts(ME)] == ["Likes jazz."]


def test_when_the_note_cannot_be_removed_the_fact_stays_so_forgetting_can_be_tried_again(local_facts, monkeypatch):
    saved = memory_utils.save_user_fact(ME, "Likes jazz.", category="preference")

    def down(*a):
        raise RuntimeError("database unreachable")

    monkeypatch.setattr(memory_notes, "forget_chunks_of_fact", down)
    with pytest.raises(RuntimeError):
        memory_utils.delete_user_fact(ME, saved.id)
    assert [f.id for f in memory_utils.load_user_facts(ME)] == [saved.id], "the fact is still on the page, so the person can delete it again"
    monkeypatch.undo()
    monkeypatch.setattr(memory_utils, "DATA_DIR", str(local_facts))
    monkeypatch.setattr(memory_utils, "get_db", lambda: None)
    assert memory_utils.delete_user_fact(ME, saved.id) is True


def test_with_a_real_database_the_copy_is_really_removed_with_the_fact(local_facts, monkeypatch):
    saved = memory_utils.save_user_fact(ME, "Likes jazz.", category="preference")
    db = db_with([note("n1", saved.fact, source_type="manual", fact_id=saved.id), note("n2", "Likes tea.", source_type="manual", fact_id="other")])
    real_get_db = memory_utils.get_db
    calls = {"n": 0}

    def get_db():
        # the facts themselves live in the local file in this test; only the forgetting step is given the fake database
        calls["n"] += 1
        return db if calls["n"] == 2 else real_get_db()

    monkeypatch.setattr(memory_utils, "get_db", get_db)
    assert memory_utils.delete_user_fact(ME, saved.id) is True
    assert db[memory_search.USER_MEMORY_COLLECTION].ids() == ["n2"]


# ---- saving: the copy is tagged with the fact's id ------------------------------------------------------------------------------------------------------------------------------

def test_remember_that_tags_the_searchable_copy_with_the_facts_id(monkeypatch):
    saved = memory_utils.UserFact(id="fact-123", username=ME, category="preference", fact="Likes jazz.", created_at="2026-12-17T10:00:00+00:00", updated_at="2026-12-17T10:00:00+00:00")
    stored = []
    monkeypatch.setattr(aw, "save_user_fact", lambda *a, **k: saved)
    monkeypatch.setattr(aw, "embed_and_store_memory_chunk", lambda *a, **k: stored.append((a, k)) or True)
    monkeypatch.setattr(aw, "get_user_timezone", lambda username: "UTC")

    async def no_model(prompt):
        raise RuntimeError("no model in tests")          # the node falls back to the person's own words

    monkeypatch.setattr(aw.lite_llm, "ainvoke", no_model)
    out = asyncio.run(aw.memory_save_node({"messages": [HumanMessage(content="remember that I like jazz")], "username": ME, "session_id": "s1"}, object()))
    assert len(stored) == 1
    (args, kwargs) = stored[0]
    assert args[1:3] == (ME, "Likes jazz.") and kwargs["fact_id"] == "fact-123" and kwargs["source_type"] == "manual"
    assert out["memory_facts"], "the reply still reports the saved fact"


# ---- embed_and_store_memory_chunk says whether it stored the note ---------------------------------------------------------------------------------------------------------

class Store:
    def __init__(self, fails=False):
        self.fails, self.added = fails, []

    def add_texts(self, texts, metadatas):
        if self.fails:
            raise RuntimeError("embedding service down")
        self.added.append((texts, metadatas))


def test_it_returns_true_only_when_the_note_was_stored_and_carries_the_fact_id():
    store = Store()
    assert memory_search.embed_and_store_memory_chunk(store, ME, " Likes jazz. ", source_type="manual", fact_id="f1") is True
    texts, metadatas = store.added[0]
    assert texts == ["Likes jazz."] and metadatas[0]["fact_id"] == "f1" and metadatas[0]["username"] == ME
    assert memory_search.embed_and_store_memory_chunk(store, ME, "Likes tea.") is True
    assert "fact_id" not in store.added[1][1][0], "a note that repeats no fact carries no id"


def test_it_returns_false_when_nothing_was_stored_and_never_raises():
    assert memory_search.embed_and_store_memory_chunk(Store(fails=True), ME, "Likes jazz.") is False
    assert memory_search.embed_and_store_memory_chunk(None, ME, "Likes jazz.") is False
    assert memory_search.embed_and_store_memory_chunk(Store(), ME, "   ") is False
    assert memory_search.embed_and_store_memory_chunk(Store(), ME, "") is False
    guest = Store()
    assert memory_search.embed_and_store_memory_chunk(guest, "guest-recruiter@example.com", "Likes jazz.") is False and guest.added == []


# ---- the endpoint does its blocking database work off the event loop -----------------------------------------------------------------------------------------------------------

def test_the_delete_endpoint_runs_the_blocking_delete_in_a_worker_thread(monkeypatch):
    import threading

    from backend.tests.import_app import import_app

    app_module = import_app()
    seen = {}

    def delete(username, fact_id):
        seen["thread"] = threading.current_thread()
        return True

    monkeypatch.setattr(app_module, "delete_user_fact", delete)
    out = asyncio.run(app_module.delete_memory_fact("f1", {"sub": ME}))
    assert out == {"status": "deleted", "id": "f1"}
    assert seen["thread"] is not threading.main_thread(), "called straight from the async endpoint it would block every other request while the database answers"


# ---- two writers at once for one person (PR 227 review) ---------------------------------------------------------------------------------------------------------------------

def test_two_deletes_for_one_person_at_once_both_take_effect_and_one_does_not_restore_the_other(local_facts, monkeypatch):
    import threading
    import time

    a = memory_utils.save_user_fact(ME, "Likes jazz.", category="preference")
    b = memory_utils.save_user_fact(ME, "Works at Acme.", category="identity")
    assert len(memory_utils.load_user_facts(ME)) == 2
    monkeypatch.setattr(memory_notes, "forget_chunks_of_fact", lambda *args: time.sleep(0.15) or 0)          # the gap between reading the list and saving it, in which the other delete used to read the same list
    results = {}
    threads = [threading.Thread(target=lambda fact=fact: results.__setitem__(fact.id, memory_utils.delete_user_fact(ME, fact.id))) for fact in (a, b)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results == {a.id: True, b.id: True}
    assert memory_utils.load_user_facts(ME) == [], "both were deleted: neither save restored the other's fact"


def test_every_writer_of_the_fact_list_runs_one_at_a_time_per_person_and_different_people_do_not_wait_for_each_other():
    for writer in (memory_utils.save_user_fact, memory_utils.delete_user_fact, memory_utils.edit_user_fact, memory_utils.link_user_facts, memory_utils.unlink_user_facts, memory_utils.delete_all_user_facts):
        assert hasattr(writer, "__wrapped__"), f"{writer.__name__} is not serialized"
    assert memory_utils._user_write_lock(ME) is memory_utils._user_write_lock(ME)
    assert memory_utils._user_write_lock(ME) is not memory_utils._user_write_lock(OTHER)
