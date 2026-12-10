"""Letters to later (backend/utils/letters.py, letters_service.py, letter_capture.py, and the delivery in initiation.py): what a letter may be, which one is due, the checks on what Sonic says when it
opens one, the storage rules, and the whole opening, with a fake database and a fake model. Nothing touches the real database or a model."""
import asyncio
import pathlib
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from backend.services import letters_service as svc
from backend.tests.fake_runner_db import FakeDB
from backend.utils import initiation as ini
from backend.utils import letter_capture as cap
from backend.utils import letters as lt
from backend.utils import memory_erase, self_counters
from backend.utils.change_error import ChangeError
from backend.utils.time_utils import stamp

ROOT = pathlib.Path(__file__).resolve().parents[2]
NOW = datetime.now(timezone.utc).replace(microsecond=0)
TODAY = NOW.date().isoformat()


def run(coro):
    return asyncio.run(coro)


def day(offset):
    return (NOW.date() + timedelta(days=offset)).isoformat()


PREDICTION = {"text": "I think the interview goes well, because you have already done the hard preparation", "kind": "prediction", "days": 7, "anchor": "interview on Friday, hoping it goes well"}
QUESTION = {"text": "How did the interview with the design team turn out?", "kind": "question", "days": 7, "anchor": "interview on Friday, hoping it goes well"}


def sealed(db, raw=PREDICTION, user="u", written_days_ago=7, **extra):
    letter, errors = lt.add(db, user, raw, status=lt.SEALED, source="asked", now=NOW - timedelta(days=written_days_ago))
    assert letter is not None, errors
    if extra:
        db[lt.COLLECTION].update_one({"id": letter["id"]}, {"$set": extra})
    return lt.get_one(db, user, letter["id"])


# ---- what a letter must be ----------------------------------------------------------------------------------------------------------------------

def test_a_clean_letter_has_a_kind_a_text_a_day_count_and_what_it_is_about():
    cleaned, errors = lt.clean({**PREDICTION, "text": "  I think the interview   goes well, because you prepared a lot  ", "days": "7"})
    assert errors == [] and cleaned == {"text": "I think the interview goes well, because you prepared a lot", "kind": "prediction", "days": 7, "anchor": PREDICTION["anchor"]}
    assert lt.clean({**QUESTION})[0]["kind"] == "question"
    assert lt.clean({**PREDICTION, "anchor": "", "about": "the interview on Friday"})[0]["anchor"] == "the interview on Friday"       # the tool's own argument name


@pytest.mark.parametrize("change, fragment", [
    ({"kind": "poem"}, "kind:"),
    ({"kind": ""}, "kind:"),
    ({"text": "too short"}, "characters"),
    ({"text": "x" * (lt.MAX_TEXT + 1)}, "characters"),
    ({"text": "Do you think the interview goes well, given how much you prepared?"}, "no question mark"),
    ({"kind": "question", "text": "Tell me how the interview with the design team went"}, "ending in a question mark"),
    ({"kind": "question", "text": "How did it go? And did you get the offer afterwards?"}, "ending in a question mark"),
    ({"days": 2}, "days:"),
    ({"days": 61}, "days:"),
    ({"days": "soon"}, "days:"),
    ({"days": None}, "days:"),
    ({"anchor": ""}, "about:"),
    ({"text": "I think the biopsy results will come back clear, you have been so careful"}, "sensitive"),
    ({"text": "I think the custody hearing goes your way, the judge sounds fair to me"}, "sensitive"),
    ({"anchor": "their divorce lawyer meeting on Friday"}, "sensitive"),
])
def test_a_letter_that_cannot_be_checked_or_touches_something_sensitive_is_refused_with_the_reason(change, fragment):
    cleaned, errors = lt.clean({**PREDICTION, **change})
    assert cleaned is None and any(fragment in e for e in errors), errors


def test_a_letter_may_not_claim_a_feeling_or_a_memory_sonic_does_not_have():
    for text in ("I will be so worried about how your interview goes, I can't stop thinking about it", "I miss talking to you, so I am writing this note for when you come back"):
        cleaned, errors = lt.clean({**PREDICTION, "text": text})
        assert cleaned is None and any("feeling or a memory" in e for e in errors), (text, errors)


def test_nothing_that_is_not_a_dict_can_be_a_letter():
    assert lt.clean(None)[0] is None and lt.clean("text")[0] is None and lt.clean([])[0] is None


# ---- which one is due ---------------------------------------------------------------------------------------------------------------------------

def _row(id, status=lt.SEALED, due=None, written=NOW - timedelta(days=30)):
    return {"id": id, "status": status, "due": due, "written_at": written.isoformat()}


def test_a_sealed_letter_is_due_from_its_day_until_two_weeks_after_and_never_before_or_unsealed():
    rows = [_row("today", due=TODAY), _row("past", due=day(-3)), _row("future", due=day(1)), _row("stale", due=day(-lt.EXPIRE_DAYS_AFTER_DUE - 1)),
            _row("edge", due=day(-lt.EXPIRE_DAYS_AFTER_DUE)), _row("proposed", status=lt.PROPOSED, due=day(-1)), _row("delivered", status=lt.DELIVERED, due=day(-1)), _row("declined", status=lt.DECLINED, due=day(-1))]
    assert [r["id"] for r in lt.due_letters(rows, TODAY)] == ["edge", "past", "today"], "earliest day first"
    assert lt.stale_ids(rows, TODAY) == ["stale"]
    assert lt.due_letters(rows, "not a date") == [] and lt.stale_ids(rows, "not a date") == []


def test_what_the_person_said_since_is_the_only_ground_and_must_be_about_the_same_thing():
    letter = {"text": PREDICTION["text"], "anchor": PREDICTION["anchor"], "written_at": (NOW - timedelta(days=7)).isoformat()}

    def fact(text, when, active=True, updated=None):
        return SimpleNamespace(fact=text, created_at=when.isoformat(), updated_at=(updated or when).isoformat(), active=active)

    facts = [fact("Got the interview offer after the Friday panel", NOW - timedelta(days=2)),
             fact("Interview prep notes: the old one", NOW - timedelta(days=20)),                      # before the letter
             fact("Interview went badly, forgot the question", NOW - timedelta(days=3), active=False),  # forgotten by them
             fact("Likes hiking on weekends", NOW - timedelta(days=1)),                                   # nothing in common
             fact("Interview rescheduled to next month", NOW - timedelta(days=30), updated=NOW - timedelta(days=1))]    # changed since
    assert lt.since_notes(letter, facts) == ["Got the interview offer after the Friday panel", "Interview rescheduled to next month"]
    many = [fact(f"Interview detail number {n}", NOW - timedelta(days=1)) for n in range(9)]
    assert len(lt.since_notes(letter, many)) == lt.MAX_SINCE
    assert lt.since_notes(letter, []) == [] and lt.since_notes(letter, None) == []


# ---- what Sonic may say when it opens one -------------------------------------------------------------------------------------------------------

WRITTEN = (NOW - timedelta(days=9)).date()
ANCHOR = {"kind": "letter", "id": "l1", "text": PREDICTION["text"], "letter_kind": "prediction", "written": WRITTEN.isoformat(), "today": TODAY, "since": []}
GOOD = f"On {WRITTEN.day} {WRITTEN.strftime('%B')} I wrote that I thought the interview goes well, because you had prepared. Did it hold up?"


def test_a_good_opener_passes_every_check():
    assert lt.opening_issue(GOOD, ANCHOR) is None and ini.opening_issue(GOOD, ANCHOR) is None


def test_the_opener_must_say_when_it_was_written_by_date_or_by_how_long_ago():
    assert "when the note was written" in lt.opening_issue("I wrote that the interview goes well, because you prepared. Did it hold up?", ANCHOR)
    assert lt.opening_issue("About nine days ago I wrote that the interview goes well. Did it hold up?", ANCHOR) is None
    assert lt.opening_issue("Last week I wrote that the interview goes well. Did it hold up?", ANCHOR) is None
    assert lt.opening_issue(f"On {WRITTEN.strftime('%b')} {WRITTEN.day} I wrote that the interview goes well. Did it?", ANCHOR) is None


@pytest.mark.parametrize("claim", ["I remember writing this", "I've been waiting to open this", "I was looking forward to this day", "I couldn't wait to ask", "I recalled it this morning"])
def test_the_opener_never_claims_to_remember_wait_or_feel_about_the_time_between(claim):
    assert lt.opening_issue(f"{claim}. {GOOD}", ANCHOR)


def test_a_guess_is_not_ruled_on_unless_the_person_has_said_something_since():
    verdict = f"On {WRITTEN.day} {WRITTEN.strftime('%B')} I wrote that the interview goes well, and I was right. Did it hold up?"
    assert "told you nothing since" in lt.opening_issue(verdict, ANCHOR)
    assert lt.opening_issue(verdict, {**ANCHOR, "since": ["Got the interview offer"]}) is None
    assert "told you nothing since" in lt.opening_issue(GOOD.replace("Did it hold up?", "It turned out well. Did it hold up?"), ANCHOR)


def test_the_shared_opener_checks_still_apply_to_a_letter():
    assert ini.opening_issue(GOOD + " Anything else?", ANCHOR) == "did not ask exactly one question"
    assert "identity check" in ini.opening_issue(GOOD.replace("Did it hold up?", "I miss talking to you. Did it hold up?"), ANCHOR)
    assert ini.opening_issue(f"On {WRITTEN.day} {WRITTEN.strftime('%B')} I wrote something. Did it hold up?", ANCHOR) == "never referred to what they actually mentioned"
    assert ini.opening_issue(GOOD + " " + "word " * 80, ANCHOR) is not None


def test_the_fallback_always_passes_the_checks_for_a_guess_and_for_a_question():
    assert ini.opening_issue(lt.fallback_opening(ANCHOR), ANCHOR) is None
    question = {**ANCHOR, "letter_kind": "question", "text": QUESTION["text"]}
    assert ini.opening_issue(lt.fallback_opening(question), question) is None and QUESTION["text"] in lt.fallback_opening(question)


def test_the_instruction_carries_the_stored_text_the_date_and_only_what_was_said_since():
    bare = ini._task(ANCHOR, TODAY)
    assert PREDICTION["text"] in bare and lt.pretty_day(ANCHOR["written"]) in bare and "do NOT say whether it held up" in bare
    grounded = ini._task({**ANCHOR, "since": ["Got the interview offer"]}, TODAY)
    assert "Got the interview offer" in grounded and "do NOT say whether it held up" not in grounded and "ONLY grounds" in grounded
    asked = ini._task({**ANCHOR, "letter_kind": "question", "text": QUESTION["text"]}, TODAY)
    assert QUESTION["text"] in asked and "ONE question" in asked and "did it hold up" not in asked


def test_a_message_asking_for_a_letter_is_recognised_and_ordinary_talk_about_letters_is_not():
    for yes in ("write me a letter for after the interview", "Tell me in a month what you think of how this went", "leave me a note to read later", "write a note to myself for after the launch",
                "circle back with me in two weeks", "a letter to myself for when I finish"):
        assert lt.looks_like_request(yes), yes
    for no in ("how do I write a cover letter", "my letter to the landlord is due", "what's the weather", "a letterbox", ""):
        assert not lt.looks_like_request(no), no


# ---- storage ------------------------------------------------------------------------------------------------------------------------------------

def test_a_sealed_letter_gets_its_day_from_today_and_a_proposed_one_gets_none_until_approved():
    db = FakeDB()
    sealed_letter, _ = lt.add(db, "u", PREDICTION, status=lt.SEALED, source="asked", now=NOW)
    assert sealed_letter["due"] == day(7) and sealed_letter["status"] == lt.SEALED and sealed_letter["written_at"] == NOW.isoformat() and sealed_letter["outcome"] is None
    offered, _ = lt.add(db, "u", QUESTION, status=lt.PROPOSED, source="offered", now=NOW - timedelta(days=4), proposing=True)
    assert offered["due"] is None and offered["status"] == lt.PROPOSED
    assert lt.approve(db, "u", offered["id"], NOW) is True
    approved = lt.get_one(db, "u", offered["id"])
    assert approved["status"] == lt.SEALED and approved["due"] == day(7), "its day counts from the approval, not from when it was offered"
    assert approved["written_at"] == (NOW - timedelta(days=4)).isoformat(), "it still says when it was really written"


def test_a_person_has_at_most_three_letters_waiting_and_one_offer_of_sonics_at_a_time():
    db = FakeDB()
    for n in range(3):
        assert lt.add(db, "u", {**PREDICTION, "text": PREDICTION["text"] + f" number {n}"}, status=lt.SEALED, source="asked", now=NOW)[0]
    letter, errors = lt.add(db, "u", {**PREDICTION, "text": PREDICTION["text"] + " number 9"}, status=lt.SEALED, source="asked", now=NOW)
    assert letter is None and "3 letters waiting" in errors[0]
    other = FakeDB()
    assert lt.add(other, "u", PREDICTION, status=lt.PROPOSED, source="offered", now=NOW, proposing=True)[0]
    assert "already waiting for your OK" in lt.add(other, "u", QUESTION, status=lt.PROPOSED, source="offered", now=NOW, proposing=True)[1][0]
    assert lt.add(other, "someone-else", PREDICTION, status=lt.PROPOSED, source="offered", now=NOW, proposing=True)[0], "one person's letters never use another's room"


def test_the_same_text_twice_is_one_letter_and_a_finished_one_does_not_count():
    db = FakeDB()
    first = sealed(db)
    assert "already there" in lt.add(db, "u", PREDICTION, status=lt.SEALED, source="asked", now=NOW)[1][0]
    lt.mark_delivered(db, "u", first["id"], NOW)
    assert lt.add(db, "u", PREDICTION, status=lt.SEALED, source="asked", now=NOW)[0] is not None


def test_a_person_cannot_approve_decline_delete_or_answer_someone_elses_letter():
    db = FakeDB()
    offered, _ = lt.add(db, "u", PREDICTION, status=lt.PROPOSED, source="offered", now=NOW, proposing=True)
    assert not lt.approve(db, "intruder", offered["id"], NOW) and not lt.decline(db, "intruder", offered["id"]) and not lt.delete(db, "intruder", offered["id"])
    assert lt.get_one(db, "intruder", offered["id"]) is None and lt.get_one(db, "u", offered["id"])["status"] == lt.PROPOSED
    assert lt.decline(db, "u", offered["id"]) and lt.get_one(db, "u", offered["id"])["status"] == lt.DECLINED
    assert not lt.approve(db, "u", offered["id"], NOW), "a declined letter cannot be sealed afterwards"
    assert lt.delete(db, "u", offered["id"]) and lt.get_one(db, "u", offered["id"]) is None


def test_approving_is_refused_when_the_person_already_has_all_the_sealed_letters_they_may():
    db = FakeDB()
    offered, _ = lt.add(db, "u", QUESTION, status=lt.PROPOSED, source="offered", now=NOW, proposing=True)
    for n in range(3):
        db[lt.COLLECTION].insert_one({"id": f"s{n}", "username": "u", "status": lt.SEALED, "text": f"t{n}", "due": day(5)})
    assert lt.approve(db, "u", offered["id"], NOW) is False and lt.get_one(db, "u", offered["id"])["status"] == lt.PROPOSED


def test_the_answer_on_a_guess_is_taken_once_and_only_for_an_opened_prediction():
    db = FakeDB()
    guess, question = sealed(db), sealed(db, QUESTION)
    assert lt.set_outcome(db, "u", guess["id"], lt.HELD) is False, "not opened yet"
    lt.mark_delivered(db, "u", guess["id"], NOW)
    lt.mark_delivered(db, "u", question["id"], NOW)
    assert lt.set_outcome(db, "u", guess["id"], "nonsense") is False and lt.set_outcome(db, "intruder", guess["id"], lt.HELD) is False
    assert lt.set_outcome(db, "u", question["id"], lt.HELD) is False, "a question has nothing to hold up"
    assert lt.set_outcome(db, "u", guess["id"], lt.MISSED) is True
    assert lt.set_outcome(db, "u", guess["id"], lt.HELD) is False and lt.get_one(db, "u", guess["id"])["outcome"] == lt.MISSED, "the first answer stands"


def test_a_decision_only_applies_to_a_letter_in_the_state_it_expects_and_a_stale_letter_is_two_weeks_past_its_day():
    db = FakeDB()
    letter = sealed(db)
    assert lt.decline(db, "u", letter["id"]) is False and lt.get_one(db, "u", letter["id"])["status"] == lt.SEALED, "a sealed letter cannot be declined"
    for status in (lt.EXPIRED, lt.DECLINED, lt.PROPOSED):
        db[lt.COLLECTION].update_one({"id": letter["id"]}, {"$set": {"status": status}})
        lt.mark_delivered(db, "u", letter["id"], NOW)
        after = lt.get_one(db, "u", letter["id"])
        assert after["status"] == status and after["delivered_at"] is None, f"a {status} letter is never marked delivered"
    assert lt.EXPIRE_DAYS_AFTER_DUE == 14 and lt.MAX_PENDING == 3 and (lt.MIN_DAYS, lt.MAX_DAYS) == (3, 60), "the numbers the design promises"


def test_delivery_closes_a_letter_once_and_expiry_only_touches_sealed_ones():
    db = FakeDB()
    letter = sealed(db)
    lt.mark_delivered(db, "u", letter["id"], NOW)
    done = lt.get_one(db, "u", letter["id"])
    assert done["status"] == lt.DELIVERED and done["delivered_at"] == NOW.isoformat()
    assert lt.expire(db, "u", [letter["id"]]) == 0 and lt.get_one(db, "u", letter["id"])["status"] == lt.DELIVERED
    other = sealed(db, QUESTION)
    assert lt.expire(db, "u", [other["id"]]) == 1 and lt.get_one(db, "u", other["id"])["status"] == lt.EXPIRED


def test_only_the_newest_finished_letters_are_kept_and_a_waiting_one_never_goes():
    db = FakeDB()
    for n in range(lt.MAX_KEPT + 5):
        db[lt.COLLECTION].insert_one({"id": f"d{n:03d}", "username": "u", "status": lt.DELIVERED, "written_at": (NOW - timedelta(days=100 - n)).isoformat(), "due": day(-n - 1)})
    waiting = sealed(db)
    lt._trim(db, "u")
    rows = lt.list_for(db, "u")
    assert len([r for r in rows if r["status"] == lt.DELIVERED]) == lt.MAX_KEPT and waiting["id"] in [r["id"] for r in rows]
    assert "d000" not in [r["id"] for r in rows] and f"d{lt.MAX_KEPT + 4:03d}" in [r["id"] for r in rows]


def test_the_page_sees_only_what_it_needs_of_a_letter():
    db = FakeDB()
    letter = sealed(db)
    shown = lt.public(letter)
    assert set(shown) == {"id", "text", "kind", "status", "anchor", "days", "written_at", "due", "delivered_at", "outcome", "source"} and "username" not in shown


def test_no_database_means_no_letters_and_nothing_breaks():
    assert lt.list_for(None, "u") == [] and lt.get_one(None, "u", "x") is None
    assert not lt.decline(None, "u", "x") and not lt.delete(None, "u", "x") and not lt.set_outcome(None, "u", "x", lt.HELD)


def test_clear_all_erases_the_letters_too():
    assert lt.COLLECTION in memory_erase.ERASED_COLLECTIONS


# ---- the person-asked route ---------------------------------------------------------------------------------------------------------------------

@pytest.fixture()
def world(monkeypatch):
    db = FakeDB()
    monkeypatch.setattr(svc, "_db", lambda: db)
    monkeypatch.setattr(svc, "delivery_problem", lambda username: None)
    return db


ARGS = {"text": PREDICTION["text"], "kind": "prediction", "days": 7, "about": PREDICTION["anchor"]}


def test_the_card_shows_the_whole_text_and_nothing_is_stored_until_apply(world):
    proposal = svc.prepare("u", ARGS, NOW)
    assert lt.list_for(world, "u") == [], "preparing changes nothing"
    card = proposal["card"]
    assert card["action"] == "seal_letter" and card["apply_label"] == "Seal it" and card["title"] == f"Opens on {lt.pretty_day(day(7))}" and card["destructive"] is False
    rows = {r["label"]: r["value"] for r in card["rows"]}
    assert rows["What I will write"] == PREDICTION["text"] and rows["About"] == PREDICTION["anchor"] and "guess" in rows["What it is"]
    assert "Only you can see this" in card["notice"] and proposal["subject"] == "letter"
    message = svc.apply(proposal)
    stored = lt.list_for(world, "u")
    assert len(stored) == 1 and stored[0]["status"] == lt.SEALED and stored[0]["text"] == PREDICTION["text"] and stored[0]["source"] == "asked" and "Sealed" in message


def test_a_letter_that_breaks_the_rules_is_refused_before_any_card(world):
    for bad in ({**ARGS, "kind": "novel"}, {**ARGS, "days": 1}, {**ARGS, "text": "I think the biopsy results come back clear, you were so careful"}):
        with pytest.raises(ChangeError) as problem:
            svc.prepare("u", bad, NOW)
        assert "cannot be kept as written" in str(problem.value)
    assert lt.list_for(world, "u") == []


@pytest.mark.parametrize("why", ["no_openings", "no_reach"])
def test_a_person_a_letter_could_never_reach_is_told_why_and_nothing_is_kept(world, monkeypatch, why):
    monkeypatch.setattr(svc, "delivery_problem", lambda username: why)
    with pytest.raises(ChangeError) as problem:
        svc.prepare("u", ARGS, NOW)
    assert str(problem.value) == svc.REFUSED_WORDS[why] and "settings menu" in str(problem.value) and lt.list_for(world, "u") == []


def test_delivery_depends_on_openings_being_on_and_reach_not_being_none(monkeypatch):
    from backend.utils import reach
    import backend.utils.user_settings_utils as settings

    monkeypatch.delenv("PROACTIVE_OPENING_ENABLED", raising=False)
    monkeypatch.setattr(ini, "get_enabled", lambda username: True)
    monkeypatch.setattr(settings, "get_user_profile", lambda username: {})
    assert svc.delivery_problem("u") is None
    monkeypatch.setattr(ini, "get_enabled", lambda username: False)
    assert svc.delivery_problem("u") == "no_openings"
    monkeypatch.setattr(ini, "get_enabled", lambda username: True)
    monkeypatch.setattr(settings, "get_user_profile", lambda username: {"reach": reach.NONE})
    assert svc.delivery_problem("u") == "no_reach"
    monkeypatch.setenv("PROACTIVE_OPENING_ENABLED", "false")
    monkeypatch.setattr(settings, "get_user_profile", lambda username: {})
    assert svc.delivery_problem("u") == "no_openings", "the kill switch for openers also stops letters"


def test_a_full_person_is_refused_at_the_card_and_again_at_the_press_if_it_filled_meanwhile(world):
    proposal = svc.prepare("u", ARGS, NOW)
    for n in range(3):
        lt.add(world, "u", {**PREDICTION, "text": PREDICTION["text"] + f" {n}"}, status=lt.SEALED, source="asked", now=NOW)
    with pytest.raises(ChangeError) as late:
        svc.apply(proposal)
    assert "3 letters waiting" in str(late.value)
    with pytest.raises(ChangeError) as early:
        svc.prepare("u", ARGS, NOW)
    assert "3 letters waiting" in str(early.value)


def test_no_database_is_a_plain_refusal(monkeypatch):
    monkeypatch.setattr(svc, "_db", lambda: None)
    with pytest.raises(ChangeError) as problem:
        svc.prepare("u", ARGS, NOW)
    assert str(problem.value) == svc.REFUSED_WORDS["no_database"]
    with pytest.raises(ChangeError):
        svc.apply({"username": "u", "request": lt.clean(PREDICTION)[0]})


# ---- letters Sonic offers ---------------------------------------------------------------------------------------------------------------------------

OFFER_TURN = "I think the demo on Friday will go fine but I'm not sure the new login will hold up under the load"


def human_msg(text):
    return HumanMessage(content=text)


MESSAGES = [human_msg(OFFER_TURN), AIMessage(content="That sounds like a real risk, worth a quick load check before then.")]
OFFER_JSON = '{"letter": "I think the login holds up on Friday, since the demo load is small compared with what you tested", "kind": "prediction", "days": 7, "about": "the demo on Friday will go fine"}'


@pytest.mark.parametrize("message, ok", [
    (OFFER_TURN, True),
    ("hopefully the release goes out next week without trouble from the build", True),
    ("what is the capital of France and why is it so famous for food", False),            # nothing open or coming
    ("I think it is fine", False),                                                           # too short
    ("I'm not sure if the trip will happen but I'm going to book it next month anyway", True),
    ("write me a letter about how I think the demo on Friday goes, I'm not sure it will", False),   # they asked: the tool's own route
    ("I think the weather has been really lovely and the food was great too", False),             # an opinion, nothing coming up
    ("I'm going to the shop tomorrow to buy some milk and bread for the house", False),         # a plan, nothing uncertain
    ("we'll see " + "word " * 130, False),                                                   # a long message is not a quick remark
])
def test_only_a_message_with_an_open_outcome_that_is_coming_up_is_worth_a_look(message, ok):
    assert cap.worth_a_look(message, guest=False, risk_active=False, mood=None) is ok


def test_it_stays_quiet_for_a_guest_under_a_safety_plan_or_a_low_moment():
    assert not cap.worth_a_look(OFFER_TURN, guest=True, risk_active=False, mood=None)
    assert not cap.worth_a_look(OFFER_TURN, guest=False, risk_active=True, mood=None)
    assert not cap.worth_a_look(OFFER_TURN, guest=False, risk_active=False, mood={"read_this_turn": True, "valence": "low"})
    assert not cap.worth_a_look(OFFER_TURN, guest=False, risk_active=False, mood={"read_this_turn": True, "valence": "distressed"})
    assert cap.worth_a_look(OFFER_TURN, guest=False, risk_active=False, mood={"read_this_turn": True, "valence": "high"})
    assert cap.worth_a_look(OFFER_TURN, guest=False, risk_active=False, mood={"read_this_turn": False, "valence": "low"}), "an old reading does not count"


def test_the_models_reply_is_read_when_it_is_a_letter_and_ignored_when_it_is_null_or_not_json():
    assert cap.parse(SimpleNamespace(content=OFFER_JSON))["kind"] == "prediction"
    assert cap.parse('Here you go: ' + OFFER_JSON + ' done')["days"] == 7
    for nothing in ('{"letter": null}', "no letter this time", "", '{"letter": ""}', '{"note": "x"}', "{not json}", None):
        assert cap.parse(nothing) is None, nothing


def _found(**change):
    return {**cap.parse(OFFER_JSON), **change}


def test_a_letter_must_hold_nothing_the_messages_do_not_hold_and_be_about_what_the_person_said():
    assert cap.validate(_found(), MESSAGES)["anchor"] == "the demo on Friday will go fine"
    assert cap.validate(None, MESSAGES) is None
    assert cap.validate(_found(text="I think the login holds up on Friday, since you tested it with 5000 users at once"), MESSAGES) is None, "an invented number"
    assert cap.validate(_found(text="I think the login holds up on Friday, since Marcus reviewed the load tests"), MESSAGES) is None, "an invented name"
    assert cap.validate(_found(about="their holiday in Spain"), MESSAGES) is None, "about must be in what THEY said"
    assert cap.validate(_found(text="This will certainly go beautifully on the day itself and everyone smiles"), MESSAGES) is None, "shares nothing with what they said"
    assert cap.validate(_found(kind="advice"), MESSAGES) is None and cap.validate(_found(days=1), MESSAGES) is None
    assert cap.validate(_found(about="the Friday demo"), [human_msg("I think the Friday demo is fine, not sure about the login under load"), AIMessage(content="ok")]) is not None
    assert cap.validate(_found(about="what Sonic said"), [human_msg("hello there"), AIMessage(content="That sounds like a real risk, what Sonic said")]) is None, "only their own words count"


class Offer:
    def __init__(self, reply=OFFER_JSON):
        self.reply, self.prompts = reply, []

    async def __call__(self, prompt):
        self.prompts.append(prompt)
        return SimpleNamespace(content=self.reply)


@pytest.fixture()
def offering(monkeypatch):
    cap.forget_calls()
    db = FakeDB()
    counts = []
    return SimpleNamespace(db=db, counts=counts, model=Offer(), kwargs=lambda model=None, problem=None: dict(
        guest=False, risk_active=False, mood=None, invoke=model or Offer(), get_db_fn=lambda: db, record=lambda c: counts.append(c), delivery_problem=lambda username: problem, now=NOW))


def test_a_good_offer_is_stored_proposed_with_a_line_under_the_reply_and_counted(offering):
    out = run(cap.capture("u", MESSAGES, **offering.kwargs(offering.model)))
    stored = lt.list_for(offering.db, "u")
    assert len(stored) == 1 and stored[0]["status"] == lt.PROPOSED and stored[0]["source"] == "offered" and stored[0]["due"] is None
    assert out == {"noted": [cap.noted_line({"days": 7, "text": stored[0]["text"]})]} and "Memory, Letters" in out["noted"][0] and stored[0]["text"] in out["noted"][0]
    assert offering.counts == [{"letter_capture_asked": 1, "letter_capture_proposed": 1}]
    assert OFFER_TURN in offering.model.prompts[0] and "Most of the time there is none" in offering.model.prompts[0]


def test_a_reply_the_checks_refuse_is_counted_as_refused_and_nothing_is_stored(offering):
    bad = Offer(OFFER_JSON.replace("the demo load is small", "five thousand users at 3pm"))
    assert run(cap.capture("u", MESSAGES, **offering.kwargs(bad))) == {} and lt.list_for(offering.db, "u") == []
    assert offering.counts == [{"letter_capture_asked": 1, "letter_capture_refused": 1}]
    cap.forget_calls()
    offering.counts.clear()
    assert run(cap.capture("u", MESSAGES, **offering.kwargs(Offer('{"letter": null}')))) == {} and offering.counts == [{"letter_capture_asked": 1}]


def test_no_offer_for_someone_a_letter_could_never_reach_and_no_model_call_is_made(offering):
    model = Offer()
    assert run(cap.capture("u", MESSAGES, **offering.kwargs(model, problem="no_openings"))) == {} and model.prompts == [] and offering.counts == []


def test_no_second_offer_while_one_waits_none_when_full_and_at_most_one_look_a_day(offering):
    assert run(cap.capture("u", MESSAGES, **offering.kwargs())) != {}
    model = Offer()
    assert run(cap.capture("u", MESSAGES, **offering.kwargs(model))) == {} and model.prompts == [], "one offer is already waiting for their OK"
    other = FakeDB()
    cap.forget_calls()
    for n in range(3):
        sealed(other, {**PREDICTION, "text": PREDICTION["text"] + f" {n}"})
    kwargs = offering.kwargs(model)
    kwargs["get_db_fn"] = lambda: other
    assert run(cap.capture("u", MESSAGES, **kwargs)) == {} and model.prompts == [], "no room"
    fresh, quiet = FakeDB(), Offer('{"letter": null}')
    kwargs.update(get_db_fn=lambda: fresh, invoke=quiet)
    cap.forget_calls()
    assert run(cap.capture("u", MESSAGES, **kwargs)) == {} and len(quiet.prompts) == 1
    assert run(cap.capture("u", MESSAGES, **kwargs)) == {} and len(quiet.prompts) == 1, "the second look inside a day never reaches the model"
    cap.forget_calls()
    assert run(cap.capture("u", MESSAGES, **kwargs)) == {} and len(quiet.prompts) == 2, "a day later it looks again"


def test_a_failing_model_never_breaks_the_turn(offering):
    async def boom(prompt):
        raise RuntimeError("model down")

    assert run(cap.capture("u", MESSAGES, **offering.kwargs(boom))) == {}
    assert run(cap.capture("u", MESSAGES, **{**offering.kwargs(), "guest": True})) == {}


def test_the_switch_that_turns_letters_off_turns_the_offers_off_too(offering, monkeypatch):
    monkeypatch.setenv("LETTERS_ENABLED", "false")
    model = Offer()
    assert run(cap.capture("u", MESSAGES, **offering.kwargs(model))) == {} and model.prompts == []
    assert lt.enabled() is False
    monkeypatch.delenv("LETTERS_ENABLED")
    assert lt.enabled() is True


# ---- the whole opening ------------------------------------------------------------------------------------------------------------------------

class Writer:
    def __init__(self, *answers):
        self.answers, self.prompts = list(answers), []

    async def __call__(self, prompt):
        self.prompts.append(prompt)
        return SimpleNamespace(content=self.answers.pop(0))


class Opening:
    """A person with openings on, a conversation last touched yesterday, and one sealed letter whose day has come."""

    def __init__(self, monkeypatch, *, raw=PREDICTION, due_in=0, status=lt.SEALED, answers=(GOOD,), facts=()):
        self.db = FakeDB()
        ini.set_enabled(self.db, "u", True)
        self.letter = sealed(self.db, raw, written_days_ago=9)
        self.db[lt.COLLECTION].update_one({"id": self.letter["id"]}, {"$set": {"due": day(due_in), "status": status}})
        self.transcript = [stamp(HumanMessage(content="first"), NOW - timedelta(days=1)), stamp(AIMessage(content="reply"), NOW - timedelta(days=1))]
        self.saved, self.counts, self.model = [], [], Writer(*answers)
        monkeypatch.setattr("backend.utils.self_counters.record_turn_counts", lambda counts, now=None: self.counts.append(counts))
        monkeypatch.setattr("backend.utils.memory_utils.find_stale_goal_to_nudge", lambda username, interval_days=None: None)
        monkeypatch.setattr("backend.utils.memory_utils.load_user_facts", lambda username: list(facts))
        self.written_day = lt.pretty_day((NOW - timedelta(days=9)).date().isoformat())

    def open(self):
        return run(ini.maybe_open_conversation("u", "s1", self.transcript, tz_name="UTC", invoke=self.model, save=lambda *a: self.saved.append(a), now=NOW, db=self.db))


def test_a_due_letter_is_what_the_opener_is_about_and_it_is_delivered_once(monkeypatch):
    w = Opening(monkeypatch)
    out = w.open()
    assert out["content"] == GOOD and out["initiated_kind"] == "letter" and out["letter_id"] == w.letter["id"] and out["letter_kind"] == "prediction"
    last = w.transcript[-1]
    assert last.additional_kwargs[ini.KIND_KEY] == "letter" and last.additional_kwargs["letter_id"] == w.letter["id"] and len(w.saved) == 1
    assert lt.get_one(w.db, "u", w.letter["id"])["status"] == lt.DELIVERED and lt.get_one(w.db, "u", w.letter["id"])["delivered_at"] == NOW.isoformat()
    assert {"initiation_offered": 1, "offer_made_kind_opener": 1, "letter_delivered": 1} in w.counts
    w.transcript[-1] = stamp(AIMessage(content="reply again"), NOW - timedelta(hours=30))
    ini.reset_unanswered(w.db, "u")
    assert w.open() is None, "a delivered letter is never offered again"


def test_the_writer_is_given_the_stored_text_the_real_date_and_what_the_person_said_since(monkeypatch):
    facts = [SimpleNamespace(fact="Got the interview offer after the Friday panel", created_at=(NOW - timedelta(days=2)).isoformat(), updated_at=(NOW - timedelta(days=2)).isoformat(), active=True)]
    w = Opening(monkeypatch, facts=facts)
    w.open()
    prompt = w.model.prompts[0]
    assert PREDICTION["text"] in prompt and w.written_day in prompt and "Got the interview offer after the Friday panel" in prompt and "ONLY grounds" in prompt
    assert "do NOT say whether it held up" not in prompt
    bare = Opening(monkeypatch)
    bare.open()
    assert "do NOT say whether it held up" in bare.model.prompts[0]


def test_a_writer_that_claims_to_remember_is_refused_and_the_plain_fallback_is_used(monkeypatch):
    claim = f"I remember writing on {w_day(monkeypatch)} that the interview goes well. Did it hold up?"
    w = Opening(monkeypatch, answers=(claim, claim))
    out = w.open()
    assert out["content"] == lt.fallback_opening(lt.anchor_of(w.letter, TODAY)) and len(w.model.prompts) == 2 and "remember" in w.model.prompts[1]
    assert {"initiation_offered": 1, "offer_made_kind_opener": 1, "letter_delivered": 1, "initiation_fallback": 1} in w.counts


def w_day(monkeypatch):
    return lt.pretty_day((NOW - timedelta(days=9)).date().isoformat())


def test_a_question_letter_is_delivered_as_its_own_question_without_answer_buttons_data(monkeypatch):
    written = lt.pretty_day((NOW - timedelta(days=9)).date().isoformat())
    answer = f"On {written} I wrote down a question for today: how did the interview with the design team turn out?"
    w = Opening(monkeypatch, raw=QUESTION, answers=(answer,))
    out = w.open()
    assert out["letter_kind"] == "question" and out["content"] == answer
    assert lt.get_one(w.db, "u", w.letter["id"])["status"] == lt.DELIVERED


def test_a_letter_that_is_not_due_yet_or_not_sealed_opens_nothing_and_nothing_is_delivered(monkeypatch):
    for due_in, status in ((1, lt.SEALED), (0, lt.PROPOSED), (0, lt.DECLINED)):
        w = Opening(monkeypatch, due_in=due_in, status=status)
        assert w.open() is None and lt.get_one(w.db, "u", w.letter["id"])["status"] == status
        assert not any("letter_delivered" in c for c in w.counts)


def test_a_letter_long_past_its_day_is_expired_counted_and_never_delivered(monkeypatch):
    w = Opening(monkeypatch, due_in=-(lt.EXPIRE_DAYS_AFTER_DUE + 3))
    assert w.open() is None
    assert lt.get_one(w.db, "u", w.letter["id"])["status"] == lt.EXPIRED and {"letter_expired": 1} in w.counts and w.model.prompts == []


def test_the_switch_that_turns_letters_off_stops_delivery_too(monkeypatch):
    w = Opening(monkeypatch)
    monkeypatch.setenv("LETTERS_ENABLED", "false")
    assert w.open() is None and lt.get_one(w.db, "u", w.letter["id"])["status"] == lt.SEALED and w.model.prompts == []


def test_every_opener_gate_still_applies_to_a_letter(monkeypatch):
    w = Opening(monkeypatch)
    ini.set_enabled(w.db, "u", False)
    assert w.open() is None and lt.get_one(w.db, "u", w.letter["id"])["status"] == lt.SEALED, "the person's own opt-in decides"
    ini.set_enabled(w.db, "u", True)
    w.transcript.append(stamp(AIMessage(content="an opener still unanswered", additional_kwargs={ini.INITIATED_KEY: True}), NOW - timedelta(days=1)))
    assert w.open() is None and lt.get_one(w.db, "u", w.letter["id"])["status"] == lt.SEALED, "never while an earlier opener is unanswered"


def test_a_letter_beats_an_open_loop_and_a_quiet_goal_for_the_opener():
    due = {**lt.public(sealed(FakeDB())), "status": lt.SEALED, "due": TODAY}
    loop = [{"id": "a1", "text": "has a first date", "due_date": "2026-10-08"}]
    anchor = ini.pick_anchor("u", TODAY, NOW, NOW - timedelta(days=1), lambda: [], lambda: None, lambda: [due], lambda letter: ["something since"])
    assert anchor["kind"] == "letter" and anchor["since"] == ["something since"] and anchor["id"] == due["id"]
    assert ini.pick_anchor("u", TODAY, NOW, NOW - timedelta(days=1), lambda: [], lambda: None, lambda: [], None) is None
    assert ini.pick_anchor("u", TODAY, NOW, NOW - timedelta(days=1), lambda: [], lambda: None, None, None) is None


def test_a_failing_letter_lookup_falls_back_to_the_other_anchors(monkeypatch):
    def broken():
        raise RuntimeError("db down")

    assert ini.pick_anchor("u", TODAY, NOW, NOW - timedelta(days=1), lambda: [], lambda: SimpleNamespace(id="g", fact="Is training for a half marathon."), broken, None)["kind"] == "goal"


def test_the_letter_marks_survive_saving_and_loading_a_conversation():
    from backend.utils import app_utils

    message = AIMessage(content=GOOD, additional_kwargs={"initiated": True, "initiated_kind": "letter", "letter_id": "abc123", "letter_kind": "prediction"})
    saved = app_utils._serialize_messages([message])
    assert saved[0]["letter_id"] == "abc123" and saved[0]["letter_kind"] == "prediction" and saved[0]["initiated_kind"] == "letter"


# ---- counters and the page's two ends --------------------------------------------------------------------------------------------------------

def test_every_letter_counter_is_a_real_key_and_is_recorded_somewhere():
    assert set(self_counters.LETTER_KEYS) <= set(self_counters.KEYS) and len(set(self_counters.LETTER_KEYS)) == len(self_counters.LETTER_KEYS)
    sources = "\n".join(p.read_text(encoding="utf-8") for p in [ROOT / "app.py", ROOT / "backend/utils/letter_capture.py", ROOT / "backend/utils/initiation.py", ROOT / "backend/services/agent_workflow.py"])
    built = {"letter_applied", "letter_declined", "letter_failed", "letter_timeout", "letter_typed", "letter_shown", "letter_refused"}       # made from the card tool's prefix in agent_workflow._propose_change
    outcomes = {"letter_held", "letter_missed", "letter_unsure"}                                                                     # made from the person's tap in app.py
    for key in self_counters.LETTER_KEYS:
        assert key in sources or key in built or key in outcomes, key
    assert 'f"letter_{request.outcome}"' in sources and '"letter_approved" if request.status == "approve" else "letter_dismissed"' in sources
    assert "letters\", budget_state" in sources and "_write_letter" in sources


def test_the_tool_has_a_schema_a_menu_line_a_dispatcher_branch_and_a_trace_icon():
    from backend.services import native_tools as nt

    assert "write_letter" in nt.REGISTRY and "write_letter" in nt.NATIVE_DESCRIPTIONS
    assert set(nt.REGISTRY["write_letter"]["properties"]) == {"text", "kind", "days", "about"} and nt.REGISTRY["write_letter"]["required"] == ["text", "kind", "days", "about"]
    agent = (ROOT / "backend/services/agent_workflow.py").read_text(encoding="utf-8")
    assert '"- write_letter — args:' in agent and 'if tool_action == "write_letter":' in agent and "if _letter_tool_wanted(state):" in agent
    assert "write_letter: 'add'" in (ROOT / "local/src/components/stepKinds.ts").read_text(encoding="utf-8")


def test_the_module_logs_nothing_built_from_what_a_person_wrote():
    import ast

    for name in ("backend/utils/letters.py", "backend/services/letters_service.py", "backend/utils/letter_capture.py"):
        tree = ast.parse((ROOT / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "attr", "") in ("debug", "info", "warning", "error", "exception") and getattr(getattr(node.func, "value", None), "id", "") == "logger":
                assert not any(isinstance(arg, (ast.JoinedStr, ast.BinOp)) for arg in node.args[1:]) and not any(isinstance(arg, ast.JoinedStr) for arg in node.args[:1]), (name, node.lineno)
