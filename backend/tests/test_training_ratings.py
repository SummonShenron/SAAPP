"""Thumbs kept as training data (backend/utils/training_ratings.py): the prompt snapshot taken when a reply is finished, the thumb matched to it, who it is kept for, and how it goes away.
Reply and prompt texts are shaped like the real ones (a stamped reply, a whole prompt); the database is the small in-memory one. No model, no network."""
import ast
import logging
import pathlib
from datetime import datetime, timedelta, timezone

import pytest

from backend.tests.fake_kb_db import Db
from backend.utils import memory_erase, reply_stamp, self_counters, training_pairs as tp, training_ratings as tr

ROOT = pathlib.Path(__file__).resolve().parents[2]
OWNER = "owner@example.com"
NOW = datetime.now(timezone.utc)
PROMPT = "You are Sonic.\nSaved memories: likes running.\nUser: i have to do legs today"
REPLY = "Leg day is a good call. Start with squats while you are fresh, then work down to the lighter lifts.\n\n<<<Want a plan?>>>"
STAMP = reply_stamp.build("lite", "default", "auto", ["ex_one"], ["note_one"])
CTX = {"message": "i have to do legs today", "tools_used": []}


@pytest.fixture(autouse=True)
def _switch(monkeypatch):
    monkeypatch.setenv(tp.ACCOUNT_ENV, OWNER)
    monkeypatch.setattr(tr, "_ttl_ready", False)


def keep(db, session_id="s1", **changed):
    args = dict(prompt=PROMPT, reply=REPLY, model="claude-haiku-5-5", voice=STAMP, context=CTX, now=NOW)
    args.update(changed)
    return tr.snapshot(db, changed.pop("username", OWNER), session_id, **args)


# ---- the snapshot --------------------------------------------------------------------------------------------------------------------------------------

def test_a_finished_reply_is_kept_with_its_whole_prompt_for_the_named_account():
    db = Db()
    assert keep(db) is True
    doc = db[tp.SNAPSHOTS].docs[0]
    doc.pop("_id")
    assert doc == {"username": OWNER, "session_id": "s1", "head": reply_stamp._head(REPLY), "prompt": PROMPT, "reply": REPLY, "model": "claude-haiku-5-5", "voice": reply_stamp.clean(STAMP),
                   "context": CTX, "created_at": NOW}


@pytest.mark.parametrize("changed", [{"sensitive": True}, {"prompt": ""}, {"prompt": "  "}, {"reply": ""}, {"reply": "   "}, {"reply": "<<<Want a plan?>>>"}])
def test_nothing_is_kept_for_a_sensitive_turn_or_an_empty_prompt_or_reply(changed):
    db = Db()
    assert keep(db, **changed) is False and db[tp.SNAPSHOTS].docs == []


def test_nothing_is_kept_for_another_account_a_guest_or_without_a_database(monkeypatch):
    db = Db()
    assert tr.snapshot(db, "someone@else.com", "s1", prompt=PROMPT, reply=REPLY, model="m") is False and db[tp.SNAPSHOTS].docs == []
    monkeypatch.setenv(tp.ACCOUNT_ENV, "guest_bty")
    assert tr.snapshot(db, "guest_bty", "s1", prompt=PROMPT, reply=REPLY, model="m") is False
    monkeypatch.setenv(tp.ACCOUNT_ENV, OWNER)
    assert tr.snapshot(None, OWNER, "s1", prompt=PROMPT, reply=REPLY, model="m") is False
    monkeypatch.delenv(tp.ACCOUNT_ENV)
    assert tr.snapshot(db, OWNER, "s1", prompt=PROMPT, reply=REPLY, model="m") is False        # nothing is named: off
    assert db[tp.SNAPSHOTS].docs == []


def test_the_database_is_told_to_forget_snapshots_after_three_days():
    created = []

    class Spy(Db):
        def __getitem__(self, name):
            collection = super().__getitem__(name)
            collection.create_index = lambda *a, **k: created.append((name, a, k))
            return collection

    db = Spy()
    assert tr.SNAPSHOT_DAYS == 3 and keep(db) and keep(db)
    assert created == [(tp.SNAPSHOTS, ("created_at",), {"expireAfterSeconds": 3 * 24 * 3600})]       # once, not once a reply


def test_a_database_that_cannot_set_the_retention_still_keeps_the_snapshot_and_says_so_without_words(caplog):
    class NoIndex(Db):
        def __getitem__(self, name):
            collection = super().__getitem__(name)
            collection.create_index = lambda *a, **k: (_ for _ in ()).throw(RuntimeError(REPLY))
            return collection

    db = NoIndex()
    with caplog.at_level(logging.WARNING, logger="SASS Logger"):
        assert keep(db) is True
    assert len(db[tp.SNAPSHOTS].docs) == 1 and "Leg day" not in caplog.text and "RuntimeError" in caplog.text


# ---- a thumb -------------------------------------------------------------------------------------------------------------------------------------------

def test_a_thumb_is_kept_with_the_prompt_and_the_reply_in_full_and_the_voice():
    db = Db()
    keep(db, session_id="s3")
    assert tr.rate(db, OWNER, "s3", REPLY.split("\n\n")[0], "dislike", reason="  too   generic ", tag="formatting", now=NOW) == "down"       # the page's text may lack the follow-up tag
    doc = db[tp.RATINGS].docs[0]
    assert (doc["rating"], doc["prompt"], doc["reply"], doc["model"], doc["voice"], doc["context"], doc["reason"], doc["tag"], doc["pool"], doc["session_id"], doc["username"]) == (
        "down", PROMPT, REPLY, "claude-haiku-5-5", reply_stamp.clean(STAMP), CTX, "too generic", "formatting", "eval", "s3", OWNER)
    assert doc["schema_version"] == tr.SCHEMA_VERSION and doc["updated_at"] == NOW


def test_a_long_reason_and_tag_are_cut_to_what_the_page_could_have_meant():
    db = Db()
    keep(db)
    assert tr.rate(db, OWNER, "s1", REPLY, "dislike", reason="word " * 400, tag="x" * 200) == "down"
    doc = db[tp.RATINGS].docs[0]
    assert len(doc["reason"]) == tr.MAX_REASON == 500 and len(doc["tag"]) == 60


def test_a_voice_stamp_that_is_not_one_is_not_stored_and_a_real_one_is_kept_clean():
    db = Db()
    keep(db, voice={"label": "gemini-secret", "free_text": REPLY})
    keep(db, session_id="s2", voice="not a dict")
    keep(db, session_id="s3", voice=STAMP)
    assert [d["voice"] for d in db[tp.SNAPSHOTS].docs] == [None, None, reply_stamp.clean(STAMP)]


@pytest.mark.parametrize("sent,kept", [("like", "up"), ("positive", "up"), ("up", "up"), ("dislike", "down"), ("negative", "down"), ("DOWN", "down"), (" Like ", "up")])
def test_the_page_words_for_a_thumb_are_read(sent, kept):
    db = Db()
    keep(db)
    assert tr.rate(db, OWNER, "s1", REPLY, sent) == kept and db[tp.RATINGS].docs[0]["rating"] == kept


@pytest.mark.parametrize("sent", ["", None, "meh", "neutral", 5])
def test_an_unreadable_rating_keeps_nothing(sent):
    db = Db()
    keep(db)
    assert tr.rate(db, OWNER, "s1", REPLY, sent) == "" and db[tp.RATINGS].docs == []


def test_rating_the_same_reply_again_replaces_the_thumb_rather_than_adding_one():
    db = Db()
    keep(db)
    assert tr.rate(db, OWNER, "s1", REPLY, "like") == "up" and tr.rate(db, OWNER, "s1", REPLY, "dislike", reason="changed my mind") == "down"
    assert len(db[tp.RATINGS].docs) == 1 and db[tp.RATINGS].docs[0]["rating"] == "down" and db[tp.RATINGS].docs[0]["reason"] == "changed my mind"


def test_the_thumb_goes_to_the_conversation_it_was_given_in_and_the_newest_of_two_alike_replies():
    db = Db()
    keep(db, session_id="s1", prompt="the older prompt", now=NOW - timedelta(hours=2))
    keep(db, session_id="s1", prompt="the newer prompt", now=NOW)
    keep(db, session_id="s2", prompt="another conversation's prompt", now=NOW + timedelta(hours=1))
    assert tr.rate(db, OWNER, "s1", REPLY, "like") == "up" and db[tp.RATINGS].docs[0]["prompt"] == "the newer prompt"
    assert tr.rate(db, OWNER, "s2", REPLY, "like") == "up" and [d["prompt"] for d in db[tp.RATINGS].docs] == ["the newer prompt", "another conversation's prompt"]
    assert tr.rate(db, OWNER, None, REPLY, "like") == "up"                                       # a page that does not say which conversation: the newest anywhere


def test_a_thumb_on_a_reply_with_no_snapshot_is_counted_as_unmatched_and_keeps_nothing():
    db = Db()
    keep(db)
    assert tr.rate(db, OWNER, "s1", "A reply from before this existed. It has no snapshot.", "like") == "unmatched"
    assert tr.rate(db, OWNER, "s9", REPLY, "like") == "unmatched"                                # right words, wrong conversation
    assert tr.rate(db, "someone@else.com", "s1", REPLY, "like") == "" and db[tp.RATINGS].docs == []


def test_a_thumb_from_another_account_or_without_a_database_or_with_no_reply_does_nothing():
    db = Db()
    keep(db)
    assert tr.rate(db, "someone@else.com", "s1", REPLY, "like") == "" and tr.rate(None, OWNER, "s1", REPLY, "like") == "" and tr.rate(db, OWNER, "s1", "", "like") == ""
    assert db[tp.RATINGS].docs == []


def test_a_broken_database_loses_the_thumb_quietly_and_logs_no_words(caplog):
    class Broken:
        def __getitem__(self, name):
            raise RuntimeError(REPLY + PROMPT)

    with caplog.at_level(logging.WARNING, logger="SASS Logger"):
        assert keep(Broken()) is False and tr.rate(Broken(), OWNER, "s1", REPLY, "like") == ""
    assert len(caplog.records) == 3 and "Leg day" not in caplog.text and "memories" not in caplog.text and OWNER not in caplog.text


# ---- leaving ---------------------------------------------------------------------------------------------------------------------------------------------

def test_snapshots_and_thumbs_leave_with_their_conversation_and_with_clear_all(monkeypatch):
    db = Db()
    for session in ("s1", "s2"):
        keep(db, session_id=session)
        tr.rate(db, OWNER, session, REPLY, "like")
    db[tp.SNAPSHOTS].insert_one({"username": "someone@else.com", "session_id": "s1"})
    monkeypatch.delenv(tp.ACCOUNT_ENV)                                                            # with the switch off too
    assert tp.clear(db, OWNER, "s1")
    assert sorted((d["username"], d["session_id"]) for d in db[tp.SNAPSHOTS].docs) == [("owner@example.com", "s2"), ("someone@else.com", "s1")]
    assert [d["session_id"] for d in db[tp.RATINGS].docs] == ["s2"]
    assert tp.clear_all(db, OWNER)
    assert [d["username"] for d in db[tp.SNAPSHOTS].docs] == ["someone@else.com"] and db[tp.RATINGS].docs == []


def test_forget_everything_removes_them_too():
    assert tp.SNAPSHOTS in memory_erase.ERASED_COLLECTIONS and tp.RATINGS in memory_erase.ERASED_COLLECTIONS


# ---- counters and logs -----------------------------------------------------------------------------------------------------------------------------------

def test_every_counter_is_a_known_key():
    assert set(self_counters.THUMB_KEYS) <= self_counters.KEYS and "thumb_kept_up" in self_counters.KEYS


def test_the_module_logs_only_an_error_type():
    tree = ast.parse((ROOT / "backend/utils/training_ratings.py").read_text(encoding="utf-8"))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("info", "warning", "error", "exception", "debug", "critical")]
    assert len(calls) == 3 and all(len(c.args) == 2 and ast.unparse(c.args[1]) == "type(error).__name__" for c in calls)
