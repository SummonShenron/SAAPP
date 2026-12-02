"""Measuring what helps when someone is low (2026-12-02): a clear recovery counts as a lift (backend/utils/emotion_utils.py, what_lands.py), only a reply to a low message is counted, numbers taken
the old way are not mixed in, and each saved message keeps one word for what it read as. An in-memory database; the text is made up; no model."""
import pathlib
from datetime import datetime, timedelta, timezone

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from backend.services import memory_search  # noqa: F401  (imported first: app_utils reaches it)
from backend.state.graph_state import GraphState
from backend.tests.fake_runner_db import FakeDB
from backend.utils import app_utils, low_moves, what_lands
from backend.utils import emotion_utils as eu

ROOT = pathlib.Path(__file__).resolve().parents[2]
NOW = datetime.now(timezone.utc)


def source(relative):
    return (ROOT / relative).read_text(encoding="utf-8").replace("\r\n", "\n")


def low(intensity=0.7, valence="low"):
    return eu.merge_emotional_state(None, {"valence": valence, "intensity": intensity, "need": "venting"}, NOW)


def then(state, valence, intensity):
    return eu.merge_emotional_state(state, {"valence": valence, "intensity": intensity}, NOW)


# ---- a clear recovery is a lift ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("intensity", [0.15, 0.3, 0.6, 0.9])
@pytest.mark.parametrize("valence", ["low", "distressed", "frustrated"])
def test_a_good_sign_of_any_strength_after_a_bad_feeling_counts(valence, intensity):
    assert what_lands.outcome(then(low(valence=valence), "positive", intensity), "ha, nice", False) == "lift"


def test_a_clear_recovery_still_ends_the_carried_feeling_and_says_so_for_that_turn_only():
    after = then(low(), "excited", 0.8)
    assert after["valence"] == "excited" and after["recovered_this_turn"] is True and not after.get("lift_this_turn")
    later = then(after, "neutral", 0.0)
    assert "recovered_this_turn" not in later and what_lands.outcome(later, "ok", False) == "flat"
    weak = then(after, "low", 0.1)                                           # a faint bad sign carries the good mood on, without the flag
    assert "recovered_this_turn" not in weak


def test_nothing_else_is_taken_for_a_recovery():
    assert "recovered_this_turn" not in eu.merge_emotional_state(None, {"valence": "positive", "intensity": 0.8}, NOW)          # nothing was wrong
    assert "recovered_this_turn" not in then(low(), "distressed", 0.9)                                                          # still bad
    happy = eu.merge_emotional_state(None, {"valence": "positive", "intensity": 0.8}, NOW)
    assert "recovered_this_turn" not in then(happy, "low", 0.8)                                                                 # the other direction
    long_ago = eu.merge_emotional_state(None, {"valence": "low", "intensity": 0.5}, NOW - timedelta(days=1))
    assert "recovered_this_turn" not in then(long_ago, "positive", 0.8)                                                         # faded long before: nothing to recover from
    assert what_lands.outcome(then(low(), "neutral", 0.0), "ok", False) == "flat"


# ---- only a reply to a low message is counted --------------------------------------------------------------------------------------------

def test_only_a_reply_to_a_message_that_itself_read_as_low_is_counted():
    assert what_lands.answers_a_low_message(low()) and what_lands.answers_a_low_message(low(valence="distressed"))
    assert not what_lands.answers_a_low_message(None) and not what_lands.answers_a_low_message({})
    assert not what_lands.answers_a_low_message(low(valence="frustrated"))
    assert not what_lands.answers_a_low_message(eu.merge_emotional_state(None, {"valence": "positive", "intensity": 0.6}, NOW))
    assert not what_lands.answers_a_low_message(then(low(), "neutral", 0.0))                      # carried from earlier, not what this message said
    assert not what_lands.answers_a_low_message(then(low(), "positive", 0.15))                    # already easing
    assert what_lands.LOW_VALENCES == low_moves.LOW_VALENCES
    app = source("app.py")
    assert 'not is_guest_username(username) and what_lands.answers_a_low_message(final_state.get("emotional_state")):\n                _kinds = what_lands.kinds_of(' in app


# ---- old numbers are left behind ---------------------------------------------------------------------------------------------------------

def test_numbers_taken_the_old_way_are_not_read_and_are_removed_at_the_first_new_record():
    db = FakeDB()
    db[what_lands.COLLECTION].insert_one({"username": "sam", "read_tries": 30, "view_tries": 28})
    db[what_lands.COLLECTION].insert_one({"username": "ana", "read_tries": 9})
    assert what_lands.load(db, "sam") == {} and what_lands.order(what_lands.load(db, "sam"), low_moves.KINDS) == list(low_moves.KINDS)
    assert what_lands.record(db, "sam", ["read"], "lift") is True
    assert what_lands.load(db, "sam") == {"read": {"tries": 1, "lifts": 1, "engaged": 1}}
    assert what_lands.record(db, "sam", ["read"], "flat") is True
    assert what_lands.load(db, "sam") == {"read": {"tries": 2, "lifts": 1, "engaged": 1}}              # new numbers add up; they are not wiped each time
    assert len(db[what_lands.COLLECTION].find({"username": "sam"})) == 1
    assert db[what_lands.COLLECTION].find_one({"username": "ana"})["read_tries"] == 9                   # nobody else's are touched


# ---- one word on each saved message ------------------------------------------------------------------------------------------------------

def test_the_word_is_this_messages_own_reading_or_nothing():
    assert eu.message_mood({"valence": "low", "intensity": 0.6}) == "low" and eu.message_mood({"valence": "Excited", "intensity": 1}) == "excited"
    assert eu.message_mood({"valence": "neutral", "intensity": 0.0}) == "neutral" and eu.message_mood({"valence": "low", "intensity": 0}) == "neutral"
    for unread in (None, {}, "low", {"intensity": 0.5}, {"valence": "sleepy", "intensity": 0.5}):
        assert eu.message_mood(unread) is None, unread


def test_only_a_known_word_is_put_on_a_message_and_it_survives_saving_and_loading():
    message = HumanMessage(content="made up")
    for wrong in (None, "sleepy", "", 3):
        eu.note_mood(message, wrong)
    assert eu.MOOD_KEY not in message.additional_kwargs
    eu.note_mood(message, "low")
    saved = app_utils._serialize_messages([message, AIMessage(content="reply"), HumanMessage(content="two", additional_kwargs={eu.MOOD_KEY: "<script>"})])
    assert saved[0]["mood"] == "low" and "mood" not in saved[1] and "mood" not in saved[2]
    loaded = app_utils._deserialize_messages([{"type": "human", "content": "x", "mood": "distressed"}, {"type": "human", "content": "y", "mood": "anything else"}])
    assert loaded[0].additional_kwargs == {"mood": "distressed"} and loaded[1].additional_kwargs == {}


def test_the_reasoner_sets_it_the_turn_clears_it_and_the_app_saves_it_for_signed_in_people_only():
    assert "message_mood" in GraphState.__annotations__                     # an undeclared key is dropped without a word
    workflow = source("backend/services/agent_workflow.py")
    assert 'state["message_mood"] = message_mood(emotion_reading)' in workflow
    app = source("app.py")
    assert '"message_mood": None,' in app
    assert 'if not is_guest_username(username):\n                note_mood(turn_message, final_state.get("message_mood"))' in app
    assert app.index('note_mood(turn_message') < app.index('support_choice_utils.show(username, support_card, turn_message)')          # set before the turn saves the message
