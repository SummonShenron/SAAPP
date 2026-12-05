"""One document per message (backend/utils/message_store.py) and the move to it (backend/utils/message_move.py): every reader must give the same answer before and after, and nothing may be lost on the way there or back."""
import pytest
from langchain_core.messages import AIMessage, HumanMessage
from pymongo.errors import BulkWriteError

from backend.evals import mirroring_replay
from backend.tests.fake_message_db import FakeMessageDB
from backend.utils import app_utils, conversation_summary, message_move, message_store, reply_stamp, turn_tokens

STAMP = {"label": "flash", "tier": "standard", "model": "m", "route": "chat"}


@pytest.fixture
def db(monkeypatch):
    database = FakeMessageDB()
    monkeypatch.setattr(app_utils, "get_db", lambda: database)
    monkeypatch.setattr(app_utils, "TAIL_MESSAGES", 50)
    monkeypatch.setattr(message_store, "_index_ready", False)
    monkeypatch.setattr(message_store.time, "sleep", lambda seconds: None)
    return database


def thread(n, start=0):
    return [{"type": "human" if i % 2 == 0 else "ai", "content": f"m{i}"} for i in range(start, start + n)]


def stored(db, n, session="s", user="jack", messages=None):
    db["conversations"].docs.append({"username": user, "session_id": session, "title": "T", "created_at": "c", "updated_at": "u",
                                     "messages": thread(n) if messages is None else messages})


def header(db, session="s", user="jack"):
    return next((d for d in db["conversations"].docs if d["username"] == user and d["session_id"] == session), None)


def rows(db, session="s", user="jack"):
    found = [d for d in db[message_store.COLLECTION].docs if d["username"] == user and d["session_id"] == session]
    return sorted(found, key=lambda d: d["seq"])


def contents(db, session="s"):
    return [row["message"]["content"] for row in rows(db, session)]


def positions(db, session="s"):
    return [row["seq"] for row in rows(db, session)]


def moved(db, n=120, session="s", poison=True):
    """A thread that has been moved. Its old array is then filled with junk, so a reader still looking there is caught."""
    stored(db, n, session)
    assert message_move.copy_thread(db, {"username": "jack", "session_id": session}) == "moved"
    if poison:
        header(db, session)["messages"] = [{"type": "human", "content": "OLD ARRAY"}] * 3


# ---- every reader gives the same answer after the move -------------------------------------------------------------------------------------------

def _everything(db):
    page = app_utils.load_user_conversation_page("jack", "s", limit=40)
    older = app_utils.load_user_conversation_page("jack", "s", limit=40, before=page["start"])
    transcript = app_utils.load_session_messages("jack", "s")
    return {
        "one": app_utils.load_user_conversation("jack", "s"), "all": app_utils.load_user_conversations("jack"),
        "page": page, "older": older, "tail": [m.content for m in transcript], "base": transcript.base, "persisted": transcript.persisted,
        "total": conversation_summary.stored_total(db, "jack", "s"),
    }


@pytest.mark.parametrize("n", [0, 1, 40, 120])
def test_every_reader_answers_the_same_before_and_after_the_move(db, n):
    stored(db, n)
    before = _everything(db)
    assert message_move.copy_thread(db, {"username": "jack", "session_id": "s"}) == "moved"
    assert header(db)["moved_count"] == n and header(db)["messages"] == thread(n)      # the old array stays, as the way back
    header(db)["messages"] = [{"type": "human", "content": "OLD ARRAY"}] * 3
    assert _everything(db) == before
    assert before["total"] == n and before["persisted"] == n and before["base"] == max(n - 50, 0)
    assert positions(db) == list(range(n))


def test_a_split_threads_old_array_is_not_sent_by_the_tail_read(db):
    moved(db, 120, poison=False)
    db["conversations"].reads.clear()
    db[message_store.COLLECTION].reads.clear()
    app_utils.load_session_messages("jack", "s")
    (pipeline,) = [query for what, query, _ in db["conversations"].reads if what == "aggregate"]
    assert list(db["conversations"].aggregate(pipeline))[0]["tail"] == []
    assert [q for what, q, _ in db[message_store.COLLECTION].reads if what == "find"] == [{"username": "jack", "session_id": "s"}]      # one read of the messages


def test_a_page_reads_only_its_own_positions(db):
    moved(db, 120)
    db[message_store.COLLECTION].reads.clear()
    page = app_utils.load_user_conversation_page("jack", "s", limit=30, before=90)
    assert [m["content"] for m in page["messages"]] == [f"m{i}" for i in range(60, 90)] and (page["start"], page["total"]) == (60, 120)
    assert [q["seq"] for what, q, _ in db[message_store.COLLECTION].reads if what == "find"] == [{"$gte": 60, "$lt": 90}]


# ---- saving a split thread ------------------------------------------------------------------------------------------------------------------------

def test_a_turn_adds_documents_after_the_last_one_and_leaves_the_array_alone(db):
    moved(db, 120)
    transcript = app_utils.load_session_messages("jack", "s")
    transcript += [HumanMessage(content="new question"), AIMessage(content="new answer")]
    app_utils.save_conversation_turn("jack", "s", transcript)
    assert positions(db) == list(range(122)) and contents(db)[-3:] == ["m119", "new question", "new answer"]
    assert transcript.persisted == 122 and header(db)["updated_at"] != "u" and header(db)["title"] == "T"
    assert [m["content"] for m in header(db)["messages"]] == ["OLD ARRAY"] * 3
    app_utils.save_conversation_turn("jack", "s", transcript)       # nothing new: nothing written twice
    assert positions(db) == list(range(122))


def test_sync_picks_up_what_another_server_saved(db):
    moved(db, 120)
    transcript = app_utils.load_session_messages("jack", "s")
    transcript.append(HumanMessage(content="local, not saved yet"))
    message_store.append(db, "jack", "s", [{"type": "human", "content": "elsewhere-1"}, {"type": "ai", "content": "elsewhere-2"}])
    app_utils.sync_session_messages("jack", "s", transcript)
    assert [m.content for m in transcript][-3:] == ["elsewhere-1", "elsewhere-2", "local, not saved yet"]
    assert transcript.persisted == 122 and transcript.base == 70
    app_utils.save_conversation_turn("jack", "s", transcript)
    assert positions(db) == list(range(123)) and contents(db)[-3:] == ["elsewhere-1", "elsewhere-2", "local, not saved yet"]


def test_a_position_taken_while_saving_is_not_overwritten_and_leaves_no_gap(db):
    moved(db, 4)
    transcript = app_utils.load_session_messages("jack", "s")
    transcript += [HumanMessage(content="ours-1"), AIMessage(content="ours-2")]
    db[message_store.COLLECTION].before_insert = lambda: db[message_store.COLLECTION].docs.append({"username": "jack", "session_id": "s", "seq": 4, "message": {"type": "human", "content": "theirs"}})
    app_utils.save_conversation_turn("jack", "s", transcript)
    assert contents(db)[4:] == ["theirs", "ours-1", "ours-2"] and positions(db) == list(range(7))


def test_when_only_part_of_a_save_gets_in_the_rest_follows_and_nothing_is_doubled(db):
    moved(db, 4)
    db[message_store.COLLECTION].before_insert = lambda: db[message_store.COLLECTION].docs.append({"username": "jack", "session_id": "s", "seq": 5, "message": {"type": "human", "content": "theirs"}})
    message_store.append(db, "jack", "s", [{"type": "human", "content": "ours-1"}, {"type": "ai", "content": "ours-2"}])
    assert contents(db)[4:] == ["ours-1", "theirs", "ours-2"] and positions(db) == list(range(7))


def test_a_writer_that_keeps_losing_waits_and_still_gets_in(db, monkeypatch):
    moved(db, 4)
    collection, waits = db[message_store.COLLECTION], []
    monkeypatch.setattr(message_store.time, "sleep", waits.append)
    monkeypatch.setattr(message_store.random, "uniform", lambda low, high: high)
    real_insert = collection.insert_many
    lost = []

    def beaten(documents, ordered=True):
        if len(lost) < 8:       # another server takes the position first, eight times running
            lost.append(documents[0]["seq"])
            collection.docs.append({"username": "jack", "session_id": "s", "seq": documents[0]["seq"], "message": {"type": "ai", "content": "theirs"}})
        return real_insert(documents, ordered=ordered)

    monkeypatch.setattr(collection, "insert_many", beaten)
    message_store.append(db, "jack", "s", [{"type": "human", "content": "ours"}])
    assert contents(db)[-1] == "ours" and positions(db) == list(range(13))
    assert waits == [0.1, 0.2, 0.4, 0.8, 1.0, 1.0, 1.0, 1.0]       # longer each time, up to a second


def test_a_gap_never_stops_later_saves_or_puts_them_out_of_order(db):
    for seq in (0, 1, 3):
        db[message_store.COLLECTION].docs.append({"username": "jack", "session_id": "s", "seq": seq, "message": {"type": "human", "content": f"m{seq}"}})
    for n in range(3):
        message_store.append(db, "jack", "s", [{"type": "human", "content": f"new{n}"}])
    assert contents(db) == ["m0", "m1", "m3", "new0", "new1", "new2"] and positions(db) == [0, 1, 3, 4, 5, 6]


def test_a_save_that_cannot_be_placed_says_so(db, monkeypatch):
    moved(db, 4)
    monkeypatch.setattr(message_store, "count", lambda *a: 0)       # every try aims at a taken position
    with pytest.raises(RuntimeError):
        message_store.append(db, "jack", "s", [{"type": "human", "content": "x"}])
    assert positions(db) == list(range(4))


def test_a_refusal_that_is_not_a_taken_position_is_raised_not_retried(db, monkeypatch):
    calls = []

    def refuse(documents, ordered=True):
        calls.append(documents)
        raise BulkWriteError({"writeErrors": [{"code": 121}], "nInserted": 0})

    monkeypatch.setattr(db[message_store.COLLECTION], "insert_many", refuse)
    with pytest.raises(BulkWriteError):
        message_store.append(db, "jack", "s", [{"type": "human", "content": "x"}])
    assert len(calls) == 1


def test_the_position_index_is_unique(db):
    message_store.append(db, "jack", "s", thread(1))
    assert db[message_store.COLLECTION].unique == [["username", "session_id", "seq"]]


@pytest.mark.parametrize("how", ["plain", "tracked"])
def test_a_clear_removes_the_words_from_both_places(db, how):
    stored(db, 6)
    assert message_move.copy_thread(db, {"username": "jack", "session_id": "s"}) == "moved"
    cleared = []
    if how == "tracked":
        cleared = app_utils.TranscriptMessages()
        cleared.persisted = 6
    app_utils.save_conversation_turn("jack", "s", cleared)
    assert rows(db) == [] and header(db)["messages"] == [] and header(db)["split"] is True and header(db)["moved_count"] == 0
    assert app_utils.load_user_conversation("jack", "s")["messages"] == [] and header(db)["title"] == "T"


def test_a_plain_list_still_replaces_the_whole_thread(db):
    moved(db, 6)
    app_utils.save_conversation_turn("jack", "s", [HumanMessage(content="only")])
    assert contents(db) == ["only"] and positions(db) == [0]


def test_a_tail_that_somehow_shrinks_is_never_written_back(db):
    moved(db, 120)
    transcript = app_utils.load_session_messages("jack", "s")
    del transcript[:]
    app_utils.save_conversation_turn("jack", "s", transcript)
    assert positions(db) == list(range(120))


def test_clearing_a_thread_not_moved_yet_also_removes_a_half_made_copy(db):
    stored(db, 3)
    message_store.append(db, "jack", "s", thread(2))        # what a move that stopped halfway leaves
    app_utils.save_conversation_turn("jack", "s", [])
    assert rows(db) == [] and header(db)["messages"] == []


# ---- new threads and deleting ---------------------------------------------------------------------------------------------------------------------

def test_new_threads_start_as_an_array_until_the_move_has_begun(db):
    stored(db, 2, "old")
    app_utils.save_conversation_turn("jack", "before", [HumanMessage(content="hello there")])
    assert "split" not in header(db, "before") and len(header(db, "before")["messages"]) == 1 and rows(db, "before") == []

    assert message_move.copy_thread(db, {"username": "jack", "session_id": "old"}) == "moved"
    transcript = app_utils.load_session_messages("jack", "after")
    transcript.append(HumanMessage(content="hello again"))
    app_utils.save_conversation_turn("jack", "after", transcript)
    new = header(db, "after")
    assert new["split"] is True and "messages" not in new and new["title"] == "hello again" and new["created_at"]
    assert contents(db, "after") == ["hello again"]
    transcript.append(AIMessage(content="hi"))
    app_utils.save_conversation_turn("jack", "after", transcript)
    assert contents(db, "after") == ["hello again", "hi"] and header(db, "after")["title"] == "hello again"
    assert [m["content"] for m in app_utils.load_user_conversation("jack", "after")["messages"]] == ["hello again", "hi"]

    app_utils.save_conversation_turn("jack", "before", [HumanMessage(content="hello there")])        # an existing thread keeps its shape
    assert "split" not in header(db, "before") and rows(db, "before") == []


def test_a_new_thread_saved_as_a_plain_list_is_split_too(db):
    moved(db, 2, "old")
    app_utils.save_conversation_turn("jack", "new", [HumanMessage(content="a"), AIMessage(content="b")])
    assert header(db, "new")["split"] is True and header(db, "new")["messages"] == [] and contents(db, "new") == ["a", "b"]


def test_deleting_a_conversation_removes_its_messages_and_only_its_own(db):
    moved(db, 4)
    moved(db, 3, "other")
    assert app_utils.delete_user_conversation("jack", "s") is True
    assert header(db) is None and rows(db) == [] and len(rows(db, "other")) == 3
    assert app_utils.delete_user_conversation("jack", "s") is False


def test_a_delete_that_fails_leaves_the_thread_so_it_can_be_deleted_again(db, monkeypatch):
    moved(db, 4)

    def down(_query):
        raise ConnectionError("down")

    monkeypatch.setattr(db[message_store.COLLECTION], "delete_many", down)
    with pytest.raises(ConnectionError):
        app_utils.delete_user_conversation("jack", "s")
    assert header(db) is not None


# ---- the other readers ----------------------------------------------------------------------------------------------------------------------------

def test_the_token_card_adds_up_a_split_thread(db):
    marks = {"in": 100, "cached": 0, "out": 5, "calls": 1, "cost_micro": 10}
    stored(db, 0, messages=[{"type": "human", "content": "q"}, {"type": "ai", "content": "a", "tokens": marks}, {"type": "ai", "content": "b", "tokens": marks}])
    assert message_move.copy_thread(db, {"username": "jack", "session_id": "s"}) == "moved"
    header(db)["messages"] = []
    figures = turn_tokens.for_conversation(db, "jack", "s", False, None)
    assert figures["replies"] == 2 and figures["conversation"]["in"] == 200
    asked = [p for what, _, p in db[message_store.COLLECTION].reads if what == "find" and p and "message.tokens" in p]
    assert asked == [{"_id": 0, "message.tokens": 1}]       # the counts only, not the words


def test_a_rated_reply_is_found_in_a_split_thread(db):
    stored(db, 0, messages=[{"type": "ai", "content": "That is huge! Nice work.", reply_stamp.KEY: STAMP}])
    assert message_move.copy_thread(db, {"username": "jack", "session_id": "s"}) == "moved"
    header(db)["messages"] = []
    found = reply_stamp.find_saved(db, "jack", "That is huge! Nice work.")
    assert (found["label"], found["tier"]) == ("flash", "standard")
    assert reply_stamp.find_saved(db, "kim", "That is huge! Nice work.") is None


def test_the_replay_script_reads_split_threads(db):
    stored(db, 0, messages=[{"type": "human", "content": "i am so tired and stressed today", "sent_at": "2026-11-20T10:00:00"}])
    assert message_move.copy_thread(db, {"username": "jack", "session_id": "s"}) == "moved"
    header(db)["messages"] = []
    assert [p["message"] for p in mirroring_replay.pick_messages(db, "jack", 5, "2026-11-01")] == ["i am so tired and stressed today"]


# ---- the move -------------------------------------------------------------------------------------------------------------------------------------

def _snapshot(db):
    return {name: [dict(d) for d in collection.docs] for name, collection in db.collections.items() if collection.docs}


def _two_threads(db):
    stored(db, 5, "secret-session", messages=[{"type": "human", "content": f"private words {i}"} for i in range(5)])
    stored(db, 3, "s2", user="kim")


def test_without_a_choice_the_script_writes_nothing(db, capsys):
    _two_threads(db)
    before = _snapshot(db)
    assert message_move.main([], db=db) == 0
    assert _snapshot(db) == before
    said = capsys.readouterr().out
    assert "nothing written" in said and "to move: 2 (8 messages)" in said


def test_apply_needs_a_backup_file(db, tmp_path):
    _two_threads(db)
    with pytest.raises(SystemExit):
        message_move.main(["--apply"], db=db)
    assert "split" not in header(db, "s2", "kim")


def test_a_backup_inside_the_project_or_over_an_old_one_is_refused_before_anything_moves(db, tmp_path):
    _two_threads(db)
    before = _snapshot(db)
    inside = message_move.PROJECT / "never-written-backup.jsonl"
    with pytest.raises(SystemExit):
        message_move.main(["--apply", "--backup", str(inside)], db=db)
    assert not inside.exists()
    earlier = tmp_path / "earlier.jsonl"
    earlier.write_text("keep me", encoding="utf-8")
    with pytest.raises(FileExistsError):
        message_move.main(["--apply", "--backup", str(earlier)], db=db)
    assert earlier.read_text(encoding="utf-8") == "keep me" and _snapshot(db) == before


def test_apply_backs_up_first_moves_everything_and_prints_no_words_or_names(db, tmp_path, capsys):
    from bson import json_util

    _two_threads(db)
    target = tmp_path / "backup.jsonl"
    assert message_move.main(["--apply", "--backup", str(target)], db=db) == 0
    saved = [json_util.loads(line) for line in target.read_text(encoding="utf-8").splitlines()]
    assert [len(d["messages"]) for d in saved] == [5, 3] and all("split" not in d for d in saved)       # taken before the move
    assert header(db, "secret-session")["split"] is True and header(db, "s2", "kim")["split"] is True
    assert positions(db, "secret-session") == list(range(5))
    assert message_move.main(["--check"], db=db) == 0
    assert message_move.main(["--apply", "--backup", str(tmp_path / "again.jsonl")], db=db) == 0        # nothing left: running again is harmless
    said = capsys.readouterr().out
    assert "moved: 2" in said and "split: 2" in said
    for private in ("private words", "secret-session", "jack", "kim"):
        assert private not in said


def test_a_message_arriving_during_the_copy_leaves_the_thread_unmoved(db, tmp_path):
    stored(db, 3)
    db[message_store.COLLECTION].before_insert = lambda: header(db)["messages"].append({"type": "human", "content": "just now"})
    assert message_move.main(["--apply", "--backup", str(tmp_path / "b.jsonl")], db=db) == 1
    assert "split" not in header(db) and rows(db) == [] and len(header(db)["messages"]) == 4
    assert message_move.copy_thread(db, {"username": "jack", "session_id": "s"}) == "moved"
    assert contents(db)[-1] == "just now"


def test_a_copy_that_does_not_read_back_the_same_is_thrown_away(db, monkeypatch):
    stored(db, 3)
    real = message_store.read
    monkeypatch.setattr(message_store, "read", lambda *a, **k: [{**m, "content": "changed"} for m in real(*a, **k)])
    assert message_move.copy_thread(db, {"username": "jack", "session_id": "s"}) == "mismatch"
    assert "split" not in header(db) and rows(db) == []


def test_a_half_made_copy_is_started_again_and_a_moved_thread_is_left_alone(db):
    stored(db, 3)
    message_store.append(db, "jack", "s", thread(2))
    assert message_move.copy_thread(db, {"username": "jack", "session_id": "s"}) == "moved"
    assert contents(db) == ["m0", "m1", "m2"]
    message_store.append(db, "jack", "s", thread(1, 3))
    assert message_move.copy_thread(db, {"username": "jack", "session_id": "s"}) == "already"
    assert contents(db) == ["m0", "m1", "m2", "m3"]


def test_a_thread_with_no_array_at_all_can_be_moved(db):
    db["conversations"].docs.append({"username": "jack", "session_id": "s", "title": "T"})
    assert message_move.copy_thread(db, {"username": "jack", "session_id": "s"}) == "moved"
    assert header(db)["split"] is True


def test_check_reports_an_older_server_writing_the_array_and_a_gap(db, capsys):
    moved(db, 4, poison=False)
    header(db)["messages"].append({"type": "human", "content": "from an old server"})
    assert message_move.main(["--check"], db=db) == 1
    assert "written_to_old_array: 1" in capsys.readouterr().out
    header(db)["messages"].pop()
    db[message_store.COLLECTION].docs.remove(rows(db)[1])
    assert message_move.main(["--check"], db=db) == 1
    assert "broken_positions: 1" in capsys.readouterr().out


def test_moving_back_keeps_what_was_said_since(db, capsys):
    stored(db, 3, "s")
    stored(db, 2, "untouched", user="kim")
    assert message_move.copy_thread(db, {"username": "jack", "session_id": "s"}) == "moved"
    message_store.append(db, "jack", "s", thread(2, 3))
    app_utils.save_conversation_turn("jack", "born-split", [HumanMessage(content="made after the move")])
    assert message_move.main(["--back"], db=db) == 0
    assert header(db)["messages"] == thread(5) and "split" not in header(db) and "moved_count" not in header(db)
    assert header(db, "born-split")["messages"] == [{"type": "human", "content": "made after the move"}] and "split" not in header(db, "born-split")
    assert header(db, "untouched", "kim")["messages"] == thread(2)
    assert db[message_store.COLLECTION].docs == []
    assert "Moved back 2 threads; 3 messages" in capsys.readouterr().out
    assert message_move.move_back(db, {"username": "jack", "session_id": "s"}) == 0 and header(db)["messages"] == thread(5)
