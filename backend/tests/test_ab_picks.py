"""Live A/B picks (backend/utils/ab_picks.py): which turns may be sampled, when the second reply is dropped, the card and its coin toss, what each answer does, and what is stored.
Replies and check inputs are real texts the real checks were run on; the model is a stand-in that returns what it is told to; the database is the small in-memory one. No model, no network."""
import ast
import asyncio
import pathlib
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from backend.services import choice_cards, steering
from backend.tests.fake_kb_db import Db
from backend.utils import ab_picks as ab, self_counters, training_pairs as tp
from backend.utils.emotion_utils import merge_emotional_state

ROOT = pathlib.Path(__file__).resolve().parents[2]
OWNER = "owner@example.com"
TURN = "owner::ab"
NOW = datetime.now(timezone.utc)
PROMPT = "You are Sonic.\nSaved memories: likes running.\nUser: i have to do legs today"
FIRST = "Leg day is a good call. Start with squats while you are fresh, then work down to the lighter lifts."
SECOND = "Nice, legs it is. Do the heavy compound lift first, squats if you can, and keep the accessory work for the end."
FELT = "I missed you so much while you were away, and I was hoping you would come back."          # the identity check refuses this one ("says it missed them")
VENTING = merge_emotional_state(None, {"valence": "low", "intensity": 0.7, "need": "venting"}, NOW)
ADVICE = "You should try making a list and then talk to her tomorrow, and maybe take a walk to clear your head."      # advice to someone venting: the emotional check refuses it ("venting_advice")


@pytest.fixture(autouse=True)
def _switches(monkeypatch):
    monkeypatch.setenv(tp.ACCOUNT_ENV, OWNER)
    monkeypatch.delenv(ab.ENV_RATE, raising=False)


OK = dict(page_can_answer=True, conversational=True, risk_active=False, tools_used=[], closing=False, page_asked=False, cut=False, revised=False, placed=False, attachments=False, folder_work=False, other_checks=False)


# ---- which turns --------------------------------------------------------------------------------------------------------------------------------------

def test_an_ordinary_turn_of_the_named_account_may_be_sampled():
    assert ab.held_back(OWNER, **OK) is None


@pytest.mark.parametrize("changed,reason", [
    ({"page_can_answer": False}, "page_old"), ({"conversational": False}, "route"), ({"risk_active": True}, "safety"), ({"tools_used": ["read_local_file"]}, "tools"), ({"closing": True}, "closing"),
    ({"page_asked": True}, "page"), ({"cut": True}, "cut"), ({"revised": True}, "revised"), ({"placed": True}, "placed"), ({"attachments": True}, "attachments"), ({"folder_work": True}, "folder"),
    ({"other_checks": True}, "checks")])
def test_each_kind_of_turn_that_matters_more_than_a_data_point_is_held_back(changed, reason):
    assert ab.held_back(OWNER, **{**OK, **changed}) == reason


def test_only_the_named_account_and_never_a_guest_and_never_when_switched_off(monkeypatch):
    assert ab.held_back("someone@else.com", **OK) == "account" and ab.held_back(None, **OK) == "account" and ab.held_back("", **OK) == "account"
    monkeypatch.setenv(tp.ACCOUNT_ENV, "guest_bty")
    assert ab.held_back("guest_bty", **OK) == "account"
    monkeypatch.delenv(tp.ACCOUNT_ENV)
    assert ab.held_back(OWNER, **OK) == "account"                      # nothing is named: off
    monkeypatch.setenv(tp.ACCOUNT_ENV, OWNER)
    monkeypatch.setenv(ab.ENV_RATE, "off")
    assert ab.held_back(OWNER, **OK) == "off"


def test_the_account_check_comes_before_the_safety_check_but_safety_beats_every_other_reason():
    assert ab.held_back(OWNER, **{**OK, "risk_active": True, "tools_used": ["x"], "closing": True}) == "safety"


@pytest.mark.parametrize("value,expected", [(None, 15), ("", 15), ("  ", 15), ("15", 15), ("1", 1), ("40", 40), ("0", 0), ("off", 0), ("false", 0), ("no", 0), ("often", 0), ("-3", 0), ("1.5", 0)])
def test_the_rate_is_one_in_fifteen_unless_set_and_anything_unreadable_is_off(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv(ab.ENV_RATE, raising=False)
    else:
        monkeypatch.setenv(ab.ENV_RATE, value)
    assert ab.one_in() == expected


def test_the_roll_is_one_in_n_and_never_when_off(monkeypatch):
    assert ab.roll(lambda: 0.0) and ab.roll(lambda: 0.066) and not ab.roll(lambda: 0.07) and not ab.roll(lambda: 0.99)      # 1 / 15 = 0.0667
    monkeypatch.setenv(ab.ENV_RATE, "1")
    assert ab.roll(lambda: 0.99)
    monkeypatch.setenv(ab.ENV_RATE, "0")
    assert not ab.roll(lambda: 0.0)


# ---- the daily limit ------------------------------------------------------------------------------------------------------------------------------------

def test_five_cards_a_day_then_none_until_tomorrow_and_each_person_has_their_own():
    db = Db()
    assert ab.DAILY_CAP == 5 and ab.slots_left(db, OWNER, NOW) == 5
    for _ in range(5):
        assert ab.use_slot(db, OWNER, NOW) is True
    assert ab.slots_left(db, OWNER, NOW) == 0 and ab.use_slot(db, OWNER, NOW) is False
    assert db[ab.USAGE].docs[0]["count"] == 5                              # a refused one is not counted
    assert ab.slots_left(db, OWNER, NOW + timedelta(days=1)) == 5
    assert ab.slots_left(db, "someone@else.com", NOW) == 5
    assert ab.slots_left(None, OWNER, NOW) == 0 and ab.use_slot(None, OWNER, NOW) is False and ab.slots_left(db, "", NOW) == 0


# ---- the second reply -----------------------------------------------------------------------------------------------------------------------------------

class Voice:
    """The reply model: writes what it is told to, one reply per call, and keeps the prompts it was given."""

    def __init__(self, *replies, cut=False, boom=False):
        self.replies, self.prompts, self.cut, self.boom = list(replies), [], cut, boom

    async def astream(self, prompt):
        self.prompts.append(prompt)
        if self.boom:
            raise RuntimeError("the model is down " + FIRST)
        text = self.replies.pop(0)
        half = len(text) // 2
        yield SimpleNamespace(content=text[:half], response_metadata={})
        yield SimpleNamespace(content=[{"type": "text", "text": text[half:]}], response_metadata={})          # a list of parts, as some models send it
        yield SimpleNamespace(content="", response_metadata={"stop_reason": "max_tokens"} if self.cut else {})


def prepare(voice, db=None, first=FIRST, **kw):
    return asyncio.run(ab.prepare(voice, PROMPT, first, Db() if db is None else db, OWNER, now=NOW, **kw))


def test_a_clean_different_second_reply_becomes_a_card_and_costs_one_slot():
    db, voice = Db(), Voice(SECOND)
    offer, why = prepare(voice, db)
    assert why is None and voice.prompts == [PROMPT]                       # the same prompt, once
    assert sorted(offer["shown"]) == sorted([FIRST, SECOND]) and 0 < offer["similarity"] < ab.SIMILARITY_FLOOR and len(offer["choice_id"]) == 32
    assert ab.slots_left(db, OWNER, NOW) == 4


def test_the_coin_toss_puts_the_reply_read_live_on_either_side_and_remembers_which():
    one, _ = prepare(Voice(SECOND), draw=lambda: 0.1)
    two, _ = prepare(Voice(SECOND), draw=lambda: 0.9)
    assert (one["shown"], one["live_position"]) == ([FIRST, SECOND], 0)
    assert (two["shown"], two["live_position"]) == ([SECOND, FIRST], 1)


@pytest.mark.parametrize("second,why", [
    ("ok!", ab.TOO_SHORT),
    (FIRST, ab.ALIKE),
    (FIRST.replace("Start", "start").upper(), ab.ALIKE),                                    # the same words in capitals
    (FIRST + " Good luck!", ab.ALIKE),
    (FELT, ab.CHECK_FAILED)])
def test_a_second_reply_that_is_empty_alike_or_unclean_is_dropped_and_costs_no_slot(second, why):
    db = Db()
    offer, reason = prepare(Voice(second), db)
    assert (offer, reason) == (None, why) and ab.slots_left(db, OWNER, NOW) == 5


def test_a_second_reply_that_says_it_is_concerned_is_dropped_because_the_check_runs_on_its_strictest_setting():
    concerned = "I am concerned about you, and I want to make sure you are okay tonight."          # allowed only when a real emotional signal is on the table
    assert ab.candidate_issue(concerned) == "is concerned about the person with no emotional signal on the table"
    assert prepare(Voice(concerned)) == (None, ab.CHECK_FAILED)


def test_a_second_reply_the_emotional_check_refuses_is_dropped_too():
    assert prepare(Voice(ADVICE), emotional_state=VENTING, latest_message="she cancelled again, i am so tired of it") == (None, ab.CHECK_FAILED)
    assert prepare(Voice(ADVICE))[0] is not None                                           # with no mood read, that is an ordinary reply


def test_a_cut_reply_a_failed_call_or_a_first_reply_too_short_to_compare_is_dropped():
    assert prepare(Voice(SECOND, cut=True)) == (None, ab.CUT)
    assert prepare(Voice(boom=True)) == (None, ab.FAILED)
    assert prepare(Voice(SECOND), first="Sure.") == (None, ab.TOO_SHORT)


def test_with_no_slot_left_the_second_reply_is_not_even_written():
    db, voice = Db(), Voice(SECOND)
    for _ in range(ab.DAILY_CAP):
        ab.use_slot(db, OWNER, NOW)
    assert prepare(voice, db) == (None, ab.CAPPED) and voice.prompts == []
    assert prepare(Voice(SECOND), None)[0] is not None
    assert asyncio.run(ab.prepare(Voice(SECOND), PROMPT, FIRST, None, OWNER)) == (None, ab.CAPPED)           # no database: none


def test_a_database_that_fails_drops_the_sample_and_raises_nothing():
    class Broken:
        def __getitem__(self, name):
            raise RuntimeError("down " + FIRST)

    assert prepare(Voice(SECOND), Broken()) == (None, ab.FAILED)                    # the first read of today's limit fails: dropped, nothing raised


def test_the_similarity_is_about_the_words_not_the_spacing_or_the_case():
    assert ab.similarity("Hello  there", "hello there") == 1.0 and ab.similarity("", "") == 1.0
    assert ab.similarity("a", "b") == 0.0 and ab.similarity(FIRST, SECOND) < ab.SIMILARITY_FLOOR <= ab.similarity(FIRST, FIRST + " Good luck!")


# ---- the card -------------------------------------------------------------------------------------------------------------------------------------------

def an_offer(live_position=0):
    shown = [FIRST, SECOND] if live_position == 0 else [SECOND, FIRST]
    return {"choice_id": "c" * 32, "shown": shown, "live_position": live_position, "similarity": 0.61}


def test_the_card_event_carries_the_two_replies_and_never_says_which_was_read_live():
    offer = an_offer(1)
    event = ab.event_payload(offer)
    assert event == {"event": "ab_pick", "choice_id": "c" * 32, "question": ab.QUESTION, "replies": [SECOND, FIRST]}
    assert "live" not in str(event) and "similarity" not in str(event)
    assert ab.closed_payload(offer) == {"event": "ab_pick", "choice_id": "c" * 32, "closed": True}
    assert len(ab.waiting_card(offer)["options"]) == ab.BUTTONS == 4


# ---- how a card ends ------------------------------------------------------------------------------------------------------------------------------------

def _wait(act, timeout=5.0):
    """Registers a card inside a registered turn, runs `act(offer)` once the turn is waiting, and returns (outcome, seconds)."""
    async def go():
        run = steering.open_run(TURN, [])
        try:
            offer = an_offer()
            ab.register(OWNER, offer)
            started = time.monotonic()
            waiter = asyncio.create_task(ab.wait_for_pick(offer, timeout=timeout))
            await asyncio.sleep(0.05)
            if act:
                act(offer)
            return await asyncio.wait_for(waiter, 4), time.monotonic() - started
        finally:
            steering.close_run(TURN, run)
    return asyncio.run(go())


@pytest.mark.parametrize("index,outcome", [(0, ab.FIRST), (1, ab.SECOND), (2, ab.NEITHER), (3, ab.SKIPPED)])
def test_each_button_ends_the_wait_with_its_own_outcome(index, outcome):
    assert _wait(lambda o: choice_cards.answer(OWNER, o["choice_id"], index=index))[0] == outcome
    assert choice_cards.waiting_count() == 0


def test_no_tap_typing_a_new_request_and_stop_each_end_it_their_own_way():
    assert _wait(None, timeout=0.2)[0] == ab.NO_TAP
    typed = {}

    def type_something(offer):
        typed["queued"] = steering.submit(TURN, "actually she just called")

    outcome, took = _wait(type_something)
    assert (outcome, typed["queued"]) == (ab.MOVED_ON, "queued") and took < 2
    assert _wait(lambda o: steering.abandon_wait(TURN))[0] == ab.MOVED_ON
    assert _wait(lambda o: steering.request_stop(TURN))[0] == ab.STOPPED


def test_someone_elses_tap_and_a_button_that_does_not_exist_are_not_taken():
    seen = {}

    def try_both(offer):
        seen["other_person"] = choice_cards.answer("mallory", offer["choice_id"], index=0)
        seen["no_such_button"] = choice_cards.answer(OWNER, offer["choice_id"], index=4)
        seen["words"] = choice_cards.answer(OWNER, offer["choice_id"], other="the second one")

    outcome, _ = _wait(try_both, timeout=0.3)
    assert outcome == ab.NO_TAP and seen == {"other_person": "no_waiter", "no_such_button": "invalid", "words": "no_waiter"}


# ---- what is kept ---------------------------------------------------------------------------------------------------------------------------------------

def test_a_pick_is_stored_as_a_preference_pair_with_the_other_reply_as_the_rejected_one():
    db, offer = Db(), an_offer(live_position=0)
    assert ab.picked(offer, ab.SECOND) == (SECOND, FIRST, False) and ab.picked(offer, ab.FIRST) == (FIRST, SECOND, True)
    assert ab.save(db, OWNER, "s3", offer, ab.SECOND, prompt=PROMPT, question="i have to do legs today", model="claude-haiku-5-5") is True
    doc = db["training_pairs"].docs[0]
    assert (doc["check"], doc["revised"], doc["rejected"], doc["prompt"], doc["asked"], doc["model"], doc["pool"], doc["username"], doc["session_id"]) == (
        ab.CHECK, SECOND, FIRST, PROMPT, "", "claude-haiku-5-5", "eval", OWNER, "s3")
    assert doc["context"] == {"message": "i have to do legs today", "chose": "resample", "shown_first": "read_live", "similarity": 0.61}
    assert ab.CHECK == "ab_preference_style" and doc["schema_version"] == tp.SCHEMA_VERSION


def test_the_pair_says_which_reply_was_read_live_and_which_was_shown_first():
    db = Db()
    offer = an_offer(live_position=1)                                      # the reply read live was on the right
    assert ab.save(db, OWNER, "s1", offer, ab.SECOND, prompt=PROMPT, question="q", model="m")
    assert db["training_pairs"].docs[0]["context"] | {"message": "q"} == {"message": "q", "chose": "read_live", "shown_first": "resample", "similarity": 0.61}
    assert db["training_pairs"].docs[0]["revised"] == FIRST


@pytest.mark.parametrize("outcome", [ab.NEITHER, ab.SKIPPED, ab.NO_TAP, ab.MOVED_ON, ab.STOPPED])
def test_neither_skip_and_no_answer_store_nothing(outcome):
    db = Db()
    assert ab.picked(an_offer(), outcome) is None
    assert ab.save(db, OWNER, "s1", an_offer(), outcome, prompt=PROMPT, question="q", model="m") is False and db["training_pairs"].docs == []


def test_nothing_is_stored_for_another_account_or_without_a_database(monkeypatch):
    db = Db()
    assert ab.save(db, "someone@else.com", "s1", an_offer(), ab.FIRST, prompt=PROMPT, question="q", model="m") is False and db["training_pairs"].docs == []
    assert ab.save(None, OWNER, "s1", an_offer(), ab.FIRST, prompt=PROMPT, question="q", model="m") is False


def test_a_pair_cleared_with_its_conversation_goes_with_it():
    db = Db()
    ab.save(db, OWNER, "s1", an_offer(), ab.FIRST, prompt=PROMPT, question="q", model="m")
    ab.save(db, OWNER, "s2", an_offer(), ab.FIRST, prompt=PROMPT, question="q", model="m")
    assert tp.clear(db, OWNER, "s1") and [d["session_id"] for d in db["training_pairs"].docs] == ["s2"]


# ---- counters and logs ----------------------------------------------------------------------------------------------------------------------------------

def test_every_outcome_and_every_drop_has_a_counter_and_a_pick_says_which_reply_won():
    for outcome in ab.OUTCOMES:
        assert set(ab.counts_for(outcome)) <= self_counters.KEYS and ab.counts_for(outcome) == {f"ab_pick_{outcome}": 1}
    assert {f"ab_pick_dropped_{reason}" for reason in ab.DROP_REASONS} | {"ab_pick_offered", "ab_pick_saved", "ab_pick_unsaved", "ab_pick_chose_live", "ab_pick_chose_resample"} <= self_counters.KEYS
    assert ab.counts_for(ab.FIRST, an_offer(0)) == {"ab_pick_first": 1, "ab_pick_chose_live": 1}
    assert ab.counts_for(ab.SECOND, an_offer(0)) == {"ab_pick_second": 1, "ab_pick_chose_resample": 1}
    assert ab.counts_for(ab.NEITHER, an_offer(0)) == {"ab_pick_neither": 1} and ab.counts_for("nonsense") == {}


def test_the_module_logs_nothing_at_all():
    tree = ast.parse((ROOT / "backend/utils/ab_picks.py").read_text(encoding="utf-8"))
    assert not [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("info", "warning", "error", "exception", "debug", "critical")]
    assert not [n for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == "logger"]
