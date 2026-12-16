"""The refused-and-rewritten pairs kept for training a model: off unless one account is named, never a guest or a sensitive turn, and gone with the conversation or with "forget everything"."""
import ast
import logging
import pathlib
from datetime import datetime, timedelta, timezone

import pytest

from backend.tests.fake_runner_db import FakeDB
from backend.utils import memory_erase, training_pairs as tp

ROOT = pathlib.Path(__file__).resolve().parents[2]
PROMPT = "You are Sonic.\nSaved memories: likes running.\nUser: i have to do legs today"


@pytest.fixture(autouse=True)
def _switch(monkeypatch):
    monkeypatch.setenv(tp.ACCOUNT_ENV, "Owner@example.com")


def keep(db, username="owner@example.com", session_id="s1", **changed):
    pair = {"check": "identity", "prompt": PROMPT, "asked": PROMPT + "\n\nRewrite it: it claimed a feeling.", "rejected": "I missed you!", "revised": "Good to hear from you.", "model": "claude-haiku-5-5"}
    pair.update(changed)
    return tp.record(db, username, session_id, **pair)


def saved(db):
    return list(db[tp.COLLECTION].find({}))


def test_it_is_off_until_an_account_is_named(monkeypatch):
    monkeypatch.delenv(tp.ACCOUNT_ENV)
    db = FakeDB()
    assert keep(db) is False and saved(db) == []
    for blank in ("", "   "):
        monkeypatch.setenv(tp.ACCOUNT_ENV, blank)
        assert not tp.enabled_for("owner@example.com") and not tp.enabled_for("") and not tp.enabled_for(None)


def test_only_the_named_account_is_kept(monkeypatch):
    db = FakeDB()
    assert keep(db, username="someone@else.com") is False and saved(db) == []
    assert keep(db) is True and len(saved(db)) == 1                    # the sign-in's letter case does not matter
    monkeypatch.setenv(tp.ACCOUNT_ENV, "guest_bty")
    assert not tp.enabled_for("guest_bty")                             # a guest is never kept, even if named


def test_a_pair_holds_the_prompt_both_replies_and_only_the_note_the_rewrite_was_given():
    db = FakeDB()
    when = datetime.now(timezone.utc) - timedelta(days=1)
    assert keep(db, now=when)
    doc = saved(db)[0]
    doc.pop("_id", None)
    assert doc == {"username": "owner@example.com", "session_id": "s1", "check": "identity", "prompt": PROMPT, "asked": "Rewrite it: it claimed a feeling.",
                   "rejected": "I missed you!", "revised": "Good to hear from you.", "model": "claude-haiku-5-5", "schema_version": tp.SCHEMA_VERSION, "pool": "train", "context": {}, "created_at": when}
    assert keep(db, asked="A different instruction") and saved(db)[1]["asked"] == "A different instruction"


def test_context_is_kept_with_the_pair():
    db = FakeDB()
    ctx = {"message": "make it shorter", "tools_used": ["read_local_file"]}
    assert keep(db, context=ctx)
    assert saved(db)[0]["context"] == ctx and saved(db)[0]["schema_version"] == tp.SCHEMA_VERSION


@pytest.mark.parametrize("changed", [{"cut": True}, {"sensitive": True}, {"revised": ""}, {"revised": "   "}, {"rejected": ""}, {"prompt": ""}, {"revised": " I missed you! "}])
def test_a_rewrite_that_teaches_nothing_or_a_sensitive_turn_is_not_kept(changed):
    db = FakeDB()
    assert keep(db, **changed) is False and saved(db) == []


def test_a_database_that_fails_breaks_nothing_and_logs_no_words(caplog):
    class Broken:
        def __getitem__(self, name):
            raise RuntimeError("I missed you! " + PROMPT)

    with caplog.at_level(logging.WARNING, logger="SASS Logger"):
        assert keep(Broken()) is False
        assert tp.clear(Broken(), "owner@example.com", "s1") is False and tp.clear_all(Broken(), "owner@example.com") is False
    assert len(caplog.records) == 3
    assert "missed" not in caplog.text and "memories" not in caplog.text and "owner@" not in caplog.text
    assert keep(None) is False and tp.clear(None, "u", "s") is False and tp.clear_all(None, "u") is False


def test_pairs_leave_with_their_conversation_even_with_the_switch_off(monkeypatch):
    db = FakeDB()
    keep(db, session_id="s1")
    keep(db, session_id="s2")
    db[tp.COLLECTION].insert_one({"username": "someone@else.com", "session_id": "s1"})
    monkeypatch.delenv(tp.ACCOUNT_ENV)
    assert tp.clear(db, "owner@example.com", "s1")
    assert sorted((d["username"], d["session_id"]) for d in saved(db)) == [("owner@example.com", "s2"), ("someone@else.com", "s1")]
    assert tp.clear(db, "owner@example.com", "") is False and len(saved(db)) == 2
    assert tp.clear_all(db, "owner@example.com")
    assert [d["username"] for d in saved(db)] == ["someone@else.com"]
    assert tp.clear_all(db, "") is False and len(saved(db)) == 1


def test_the_held_out_eval_pool_is_fixed_by_the_conversation_and_never_changes():
    # PINNED: these are the real hashes of these ids. If a change to pool_of or EVAL_ONE_IN makes this fail, the eval pool has moved, and anything trained or tuned since has seen some of it.
    assert tp.EVAL_ONE_IN == 10
    assert [tp.pool_of(f"s{i}") for i in (1, 3, 13, 17)] == ["train", "eval", "eval", "eval"]
    assert tp.pool_of("") == tp.pool_of(None) == "train"
    assert tp.pool_of("s3") == tp.pool_of("s3")                                # the same conversation, the same pool, whenever it is asked
    share = sum(tp.pool_of(f"conv-{i}") == "eval" for i in range(2000)) / 2000
    assert 0.07 < share < 0.13                                                 # about one conversation in ten


def test_every_pair_of_one_conversation_lands_in_the_same_pool():
    db = FakeDB()
    for session_id in ("s1", "s3"):
        assert keep(db, session_id=session_id) and keep(db, session_id=session_id, revised="Glad you came by.")
    assert [(d["session_id"], d["pool"]) for d in saved(db)] == [("s1", "train"), ("s1", "train"), ("s3", "eval"), ("s3", "eval")]


def test_forget_everything_removes_them():
    assert tp.COLLECTION in memory_erase.ERASED_COLLECTIONS


def test_the_app_keeps_both_kinds_of_rewrite_and_clears_them_in_all_three_places():
    source = (ROOT / "app.py").read_text(encoding="utf-8").replace("\r\n", "\n")
    calls = [node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Call) and any(isinstance(a, ast.Attribute) and a.attr == "record" and getattr(a.value, "id", "") == "training_pairs" for a in node.args)]
    given = [{k.arg: ast.unparse(k.value) for k in call.keywords} for call in calls]
    assert [(g["rejected"], g["revised"], g["asked"], g["cut"], g["sensitive"]) for g in sorted(given, key=lambda g: g["rejected"], reverse=True)] == [
        ("rejected_draft", "full_response", "revision_prompt", "reply_was_cut", "safety_plan.active or risk_level != RISK_NONE"),
        ("original_response", "full_response", "corrected_prompt", "reply_was_cut", "safety_plan.active or risk_level != RISK_NONE")]
    assert [g["context"] for g in given] == ["{'message': question, 'tools_used': list(llm_turn.tools)}"] * 2
    # the fit check's pair is taken after its rewrite has streamed, not before
    assert source.index("async for chunk in turn_llm.astream(revision_prompt):") < source.index("training_pairs.record, get_db()") < source.index("safety_revised = revision_tag == \"safety\"")
    for name, expected in (("remove_conversation", ["clear"]), ("clear_chat", ["clear", "clear_all"])):
        body = next(ast.unparse(n) for n in ast.walk(ast.parse(source)) if isinstance(n, ast.AsyncFunctionDef) and n.name == name)
        for call in expected:
            assert f"training_pairs.{call}, get_db(), username" in body, (name, call)
