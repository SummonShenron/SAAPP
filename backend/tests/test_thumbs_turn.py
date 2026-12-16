"""Thumbs through the app (app.py): a finished reply leaves a prompt snapshot for the one account that collects training data, and a thumb on it through POST /api/chat/feedback is kept with that prompt
(backend/utils/training_ratings.py). The turn is the real chat turn with the same stand-ins as test_ab_pick_turn.py; the database is the small in-memory one. No model, no network."""
import asyncio
import pathlib
from types import SimpleNamespace

import pytest

from backend.tests.fake_kb_db import Db
from backend.tests.test_ab_pick_turn import ASK, FIRST, KEY, USER, app_module, last_saved_reply, run, turn, world  # noqa: F401  (world is a fixture)
from backend.utils import ab_picks as ab, training_pairs as tp, training_ratings as tr


@pytest.fixture()
def thumbs(world, monkeypatch):                      # noqa: F811
    monkeypatch.setenv(ab.ENV_RATE, "off")             # no second reply: this is about the snapshot
    snapshots, db = [], Db()
    real = tr.snapshot

    def spy(database, username, session_id, **kw):
        snapshots.append((username, session_id, kw))
        return real(db, username, session_id, **kw)

    monkeypatch.setattr(tr, "snapshot", spy)
    monkeypatch.setattr(app_module, "get_db", lambda: db if False else None)          # the rest of the turn has no database, as in the other turn tests
    return SimpleNamespace(world=world, snapshots=snapshots, db=db)


def test_a_finished_reply_leaves_its_prompt_behind_for_the_named_account(thumbs):
    run(turn())
    ((username, session_id, kw),) = thumbs.snapshots
    assert (username, session_id, kw["reply"], kw["context"]) == (USER, "s3", FIRST, {"message": ASK, "tools_used": []})
    assert kw["prompt"] == thumbs.world.voice.prompts[0] and ASK in kw["prompt"]            # the prompt the writing step really saw
    assert kw["voice"] and kw["voice"]["label"] and kw["sensitive"] is False
    doc = thumbs.db[tp.SNAPSHOTS].docs[0]
    assert doc["reply"] == FIRST and doc["prompt"] == kw["prompt"] and doc["username"] == USER
    assert thumbs.world.counts["thumb_snapshot_kept"] == 1


def test_no_snapshot_for_another_account(thumbs, monkeypatch):
    monkeypatch.setenv(tp.ACCOUNT_ENV, "someone@else.com")
    run(turn())
    assert thumbs.snapshots == [] and thumbs.db[tp.SNAPSHOTS].docs == [] and not [k for k in thumbs.world.counts if k.startswith("thumb")]


def test_no_snapshot_under_a_safety_plan(thumbs, monkeypatch):
    monkeypatch.setattr(app_module, "effective_risk", lambda state, now: "elevated")
    monkeypatch.setattr(app_module, "remembered_support_people", lambda username: [])
    monkeypatch.setattr(app_module, "remembered_interests", lambda username: [])
    monkeypatch.setattr(app_module, "record_safety_turn", lambda *a, **k: None)
    monkeypatch.setattr(app_module.initiation_utils, "risk_escalated", lambda *a, **k: None)
    run(turn(question="today was awful and she cancelled on me again"))
    assert thumbs.snapshots == [] and thumbs.db[tp.SNAPSHOTS].docs == []


def feedback(thumbs, monkeypatch, **fields):
    """Sends a thumb the way the page does, through the real endpoint, with the saving of the old correction record stood in."""
    monkeypatch.setattr(app_module, "get_db", lambda: thumbs.db)
    monkeypatch.setattr(app_module, "save_correction", lambda *a, **k: None)
    counts = {}
    monkeypatch.setattr(app_module, "record_turn_counts", lambda c: counts.update(c))
    body = {"user_prompt": ASK, "bad_response": FIRST, "reason": "Positive feedback", "tag": "positive", "rating": "like", "session_id": "s3", **fields}
    reply = asyncio.run(app_module.store_feedback(app_module.FeedbackPayload(**body), {"sub": fields.pop("username", USER)}))
    return reply, counts


def test_a_thumb_through_the_endpoint_is_kept_with_the_prompt_that_reply_answered(thumbs, monkeypatch):
    run(turn())
    reply, counts = feedback(thumbs, monkeypatch)
    assert reply["status"] == "success" and counts == {"thumb_kept_up": 1}
    (doc,) = thumbs.db[tp.RATINGS].docs
    assert (doc["rating"], doc["reply"], doc["prompt"], doc["session_id"]) == ("up", FIRST, thumbs.world.voice.prompts[0], "s3")


def test_a_dislike_keeps_the_reason_and_a_thumb_on_an_unknown_reply_is_counted_not_kept(thumbs, monkeypatch):
    run(turn())
    _, counts = feedback(thumbs, monkeypatch, rating="dislike", reason="too stiff", tag="formatting")
    assert counts == {"thumb_kept_down": 1} and thumbs.db[tp.RATINGS].docs[0]["reason"] == "too stiff"
    _, counts = feedback(thumbs, monkeypatch, bad_response="A reply nobody kept a prompt for. It is not in any snapshot.")
    assert counts == {"thumb_unmatched": 1} and len(thumbs.db[tp.RATINGS].docs) == 1


def test_a_thumb_from_another_account_changes_nothing_here(thumbs, monkeypatch):
    run(turn())
    monkeypatch.setenv(tp.ACCOUNT_ENV, "someone@else.com")
    reply, counts = feedback(thumbs, monkeypatch)
    assert reply["status"] == "success" and counts == {} and thumbs.db[tp.RATINGS].docs == []


def test_the_wiring_in_app_py():
    source = pathlib.Path(app_module.__file__).read_text(encoding="utf-8").replace("\r\n", "\n")
    assert "session_id: Optional[str] = None" in source[source.index("class FeedbackPayload"):source.index("class IngestPayload")]
    saved = source.index("await asyncio.to_thread(save_conversation_turn, username, session_id, chat_sessions[history_key])\n            if training_pairs.enabled_for(username) and not (safety_plan.active or risk_level != RISK_NONE):")
    assert source.index("training_ratings.snapshot,", saved) - saved < 700
    feedback_body = source[source.index('@app.post("/api/chat/feedback")'):source.index("# The local runner (backend/utils/runner_jobs.py")]
    assert feedback_body.index("save_correction(") < feedback_body.index("training_ratings.rate, db, username, payload.session_id, payload.bad_response, payload.rating")
