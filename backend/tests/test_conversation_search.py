"""Searching a person's saved conversations (backend/utils/conversation_search.py, app.py /api/conversations/search). No database: a fake one returns the rows the real pipelines return, copied from their
$group / $project stages ({_id: session_id, n, seq}); what a real Mongo does with the pipelines was checked separately, read-only, against the real database."""
import os

import pytest
from pymongo.errors import ExecutionTimeout

from backend.utils import conversation_search as cs
from backend.utils import message_store

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


class FakeCollection:
    def __init__(self, aggregated=None, found=None, one=None, fail=False):
        self.aggregated, self.found, self.one, self.fail = aggregated or [], found or [], one or {}, fail
        self.pipelines, self.finds, self.reads = [], [], []

    def aggregate(self, pipeline, **kwargs):
        if self.fail:
            raise ExecutionTimeout("slow")
        self.pipelines.append((pipeline, kwargs))
        return iter(self.aggregated)

    def find(self, query, projection=None):
        self.finds.append(query)
        return iter(self.found)

    def find_one(self, query, projection=None):
        self.reads.append((query, projection))
        return self.one.get(query["session_id"])


class FakeDB:
    def __init__(self, messages=None, conversations=None):
        self.messages = messages or FakeCollection()
        self.conversations = conversations or FakeCollection()

    def __getitem__(self, name):
        return {message_store.COLLECTION: self.messages, "conversations": self.conversations}[name]


def test_a_query_is_cleaned_and_too_short_or_odd_ones_search_nothing():
    assert cs.clean_query("  hello   world ") == "hello world"
    assert cs.clean_query("a") == "" and cs.clean_query("   ") == "" and cs.clean_query(None) == "" and cs.clean_query(["x"]) == ""
    assert len(cs.clean_query("x" * 500)) == cs.MAX_QUERY


def test_the_snippet_is_the_matching_part_on_one_line_with_cut_marks():
    long_text = "word " * 60 + "NEEDLE here\nand more " + "tail " * 60
    out = cs.snippet(long_text, "needle")
    assert "NEEDLE here" in out and "\n" not in out and out.startswith("…") and out.endswith("…") and len(out) <= cs.SNIPPET_CHARS + 2
    assert cs.snippet("short note", "note") == "short note"
    assert cs.snippet([{"text": "a part about cats"}, {"text": "and more"}], "cats") == "a part about cats and more"
    assert cs.snippet(None, "x") == ""


def test_the_split_pipeline_starts_from_the_callers_name_escapes_the_query_and_has_a_time_limit():
    messages = FakeCollection(aggregated=[{"_id": "s1", "n": 3, "seq": 40}], found=[{"session_id": "s1", "message": {"type": "human", "content": "my passport expires soon"}}])
    conversations = FakeCollection(found=[{"session_id": "s1", "title": "Travel", "updated_at": "2026-12-01T00:00:00+00:00"}])
    db = FakeDB(messages, conversations)
    out = cs.search(db, "jack", "pass.port (")
    pipeline, kwargs = messages.pipelines[0]
    match = pipeline[0]["$match"]
    assert match["username"] == "jack" and match["message.content"]["$regex"] == r"pass\.port\ \(" and match["message.type"] == {"$in": ["human", "ai"]}
    assert kwargs == {"maxTimeMS": cs.MAX_TIME_MS}
    assert conversations.finds[0]["username"] == "jack" and messages.finds[0]["username"] == "jack"
    assert out["results"] == [{"session_id": "s1", "title": "Travel", "updated_at": "2026-12-01T00:00:00+00:00", "seq": 40, "who": "you", "snippet": "my passport expires soon", "count": 3}]


def test_the_array_pipeline_covers_threads_not_yet_moved_and_reads_one_message_of_each():
    conversations = FakeCollection(aggregated=[{"_id": "old", "n": 1, "seq": 2}], found=[{"session_id": "old", "title": "Old", "updated_at": "2026-01-01"}],
                                   one={"old": {"messages": [{"type": "ai", "content": "the answer was blue"}]}})
    db = FakeDB(FakeCollection(), conversations)
    out = cs.search(db, "jack", "blue")
    pipeline = conversations.pipelines[0][0]
    assert pipeline[0]["$match"] == {"username": "jack", "split": {"$ne": True}}
    assert conversations.reads[0][0] == {"username": "jack", "session_id": "old"} and conversations.reads[0][1]["messages"] == {"$slice": [2, 1]}
    assert out["results"][0]["who"] == "sonic" and out["results"][0]["snippet"] == "the answer was blue" and out["results"][0]["seq"] == 2


def test_threads_come_newest_first_and_the_list_is_capped_with_a_note_that_there_are_more():
    ids = [f"s{i}" for i in range(cs.MAX_RESULTS + 5)]
    rows = [{"_id": s, "n": 1, "seq": 0} for s in ids]
    heads = [{"session_id": s, "title": s, "updated_at": f"2026-11-{i + 1:02d}"} for i, s in enumerate(ids)]
    msgs = [{"session_id": s, "message": {"type": "human", "content": "hello there"}} for s in ids]
    out = cs.search(FakeDB(FakeCollection(rows, msgs), FakeCollection(found=heads)), "jack", "hello")
    assert len(out["results"]) == cs.MAX_RESULTS and out["more"] is True
    assert out["results"][0]["session_id"] == ids[-1] and out["results"][-1]["session_id"] == ids[5]


def test_a_query_that_runs_out_of_time_is_reported_not_raised_and_never_logged(caplog):
    db = FakeDB(FakeCollection(fail=True), FakeCollection(fail=True))
    with caplog.at_level("DEBUG", logger="SASS Logger"):
        out = cs.search(db, "jack", "secretword")
    assert out == {"results": [], "more": False, "timed_out": True}
    assert "secretword" not in caplog.text and "jack" not in caplog.text


def test_no_name_or_no_usable_query_reads_nothing():
    db = FakeDB()
    assert cs.search(db, "", "hello")["results"] == [] and cs.search(db, "jack", "h")["results"] == []
    assert db.messages.pipelines == [] and db.conversations.pipelines == []


def test_the_file_fallback_finds_the_newest_match_in_each_thread():
    threads = [
        {"session_id": "a", "title": "A", "updated_at": "2026-02", "messages": [{"type": "human", "content": "Cats are great"}, {"type": "ai", "content": "they are cats indeed"}]},
        {"session_id": "b", "title": "B", "updated_at": "2026-03", "messages": [{"type": "system", "content": "cats"}]},
        {"session_id": "c", "title": "C", "updated_at": "2026-04", "messages": [{"type": "human", "content": "CATS again"}]},
    ]
    out = cs.search_threads(threads, "cats")["results"]
    assert [r["session_id"] for r in out] == ["c", "a"] and out[1]["seq"] == 1 and out[1]["who"] == "sonic" and out[1]["count"] == 2


def test_the_endpoint_is_before_the_id_route_scopes_by_the_sign_in_and_refuses_guests():
    source = open(os.path.join(REPO, "app.py"), encoding="utf-8").read()
    search_at, id_at = source.index('@app.get("/api/conversations/search")'), source.index('@app.get("/api/conversations/{session_id}")')
    assert search_at < id_at
    block = source[search_at:id_at]
    assert 'username = current_user.get("sub")' in block
    assert 'if is_guest_username(username):\n        return {"results": [], "more": False, "timed_out": False}' in block.replace("\r\n", "\n")
    assert "conversation_search.search, db, username, q" in block and "asyncio.to_thread" in block
