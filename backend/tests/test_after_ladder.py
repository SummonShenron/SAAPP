"""After the support ladder (2026-12-02): Sonic re-asked "is anyone around?" about people the person had already said no about (9 of 13 such questions in one person's last 3,000
messages came after "no one" or "just you"), and once the ladder was over it had one offer to make and then nothing. Now the answers are kept for the rest of the low stretch, "it's just me"
answers every group, the people remembered from earlier conversations are not named again after a "no", and each listening reply does one thing a friend would, not the same one twice running.
No model and no database; the text is made up."""
import datetime
from datetime import timezone
from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage

from backend.utils import after_ladder as al
from backend.utils import safety_utils as su

T0 = datetime.datetime(2026, 12, 2, 1, 0, tzinfo=timezone.utc)
ALL_NO = {key: su.UNAVAILABLE for key in ("immediate_family", "friends", "extended_family", "professional")}
ROOT = Path(__file__).resolve().parents[2]


def at(minutes):
    return T0 + datetime.timedelta(minutes=minutes)


def _answered(updates=None, alone=False, level=su.RISK_ELEVATED):
    state = su.merge_safety_state(None, level, at(0))
    return su.merge_safety_state(state, level, at(1), support_updates=updates, from_model=True, alone=alone)


def _relaxed(state, minutes):
    """The state after a calm message `minutes` after the start, long after the watch relaxed."""
    return su.merge_safety_state(state, su.RISK_NONE, at(minutes))


# ---- the answers are kept for the low stretch ---------------------------------------------------------------------------------------------------

def test_answers_outlive_the_watch_as_a_dormant_state_that_reads_as_no_risk():
    dormant = _relaxed(_answered({"friends": su.UNAVAILABLE}), 5 * 60)             # 5 hours: the elevated watch (4 h) is over, the answers (6 h) are not
    assert dormant["level"] == su.RISK_NONE and su.effective_risk(dormant, at(5 * 60)) == su.RISK_NONE
    assert dormant["support"] == {"friends": su.UNAVAILABLE}
    assert su.ladder_status(dormant)["next"] == "immediate_family"                  # and the ladder knows friends were answered


def test_a_new_low_moment_in_the_same_stretch_starts_where_they_left_off():
    dormant = _relaxed(_answered(ALL_NO), 5 * 60)
    again = su.merge_safety_state(dormant, su.RISK_ELEVATED, at(5 * 60 + 10))
    assert su.effective_risk(again, at(5 * 60 + 10)) == su.RISK_ELEVATED and again["escalated"]
    assert su.ladder_status(again)["exhausted"] and su.ladder_status(again)["listening"]   # no questions about the same people again


def test_answers_older_than_the_stretch_are_dropped():
    state = _answered(ALL_NO)
    assert _relaxed(state, su.LADDER_MEMORY_HOURS * 60 + 5) is None
    late = su.merge_safety_state(_relaxed(state, 5 * 60), su.RISK_ELEVATED, at(su.LADDER_MEMORY_HOURS * 60 + 30))
    assert "support" not in late and su.ladder_status(late)["next"] == "immediate_family"  # someone busy this afternoon may be free tonight


def test_answers_expire_inside_a_long_watch_too():
    state = _answered({"friends": su.UNAVAILABLE})
    renewed = state
    for hour in range(1, 8):                                                        # explicit words renew the watch every hour
        renewed = su.merge_safety_state(renewed, su.RISK_ELEVATED, at(hour * 60))
    assert su.effective_risk(renewed, at(7 * 60)) == su.RISK_ELEVATED and "support" not in renewed


def test_a_newer_answer_restarts_the_clock_and_a_dormant_state_without_answers_is_none():
    state = _answered({"friends": su.UNAVAILABLE})
    state = su.merge_safety_state(state, su.RISK_ELEVATED, at(5 * 60), support_updates={"immediate_family": su.UNAVAILABLE}, from_model=True)
    assert _relaxed(state, 10 * 60)["support"] == {"friends": su.UNAVAILABLE, "immediate_family": su.UNAVAILABLE}       # 5 h after the newer answer
    assert _relaxed(su.merge_safety_state(None, su.RISK_ELEVATED, at(0)), 5 * 60) is None


def test_a_state_from_before_answers_were_timed_counts_from_its_last_update():
    old = {"level": su.RISK_ELEVATED, "updated_at": at(0).isoformat(), "turns_since": 3, "support": {"friends": su.UNAVAILABLE}}
    assert _relaxed(old, 5 * 60)["support"] == {"friends": su.UNAVAILABLE}
    assert _relaxed(old, 7 * 60) is None


def test_skipped_questions_are_remembered_too():
    state = su.merge_safety_state(None, su.RISK_ELEVATED, at(0))
    for step in range(1, 4):
        state = su.merge_safety_state(state, su.RISK_ELEVATED, at(step), from_model=True)
    assert state["passed"] == 2
    again = su.merge_safety_state(_relaxed(state, 5 * 60), su.RISK_ELEVATED, at(5 * 60 + 5))
    assert su.ladder_status(again)["skipped"]


# ---- "it's just me" answers every group ------------------------------------------------------------------------------------------------------------

def test_just_me_answers_every_group_even_one_that_had_someone_earlier():
    state = _answered({"friends": su.AVAILABLE})
    state = su.merge_safety_state(state, su.RISK_ELEVATED, at(30), from_model=True, alone=True)
    assert state["support"] == ALL_NO and state["alone"] and su.ladder_status(state)["exhausted"]
    assert state["answered_at"] == at(30).isoformat()


def test_just_me_beside_a_named_person_is_not_alone():
    state = su.merge_safety_state(_answered(), su.RISK_ELEVATED, at(30), support_updates={"friends": su.AVAILABLE}, from_model=True, alone=True)
    assert state["support"] == {"friends": su.AVAILABLE} and "alone" not in state


def test_alone_outside_a_low_moment_records_nothing():
    assert su.merge_safety_state(None, su.RISK_NONE, at(0), alone=True) is None


def test_the_ways_people_say_it():
    for said in ("its just me", "it's just me tonight", "just you and me", "it is just us right now", "i have no one", "i dont have anyone", "i'm alone", "im all alone", "nobody",
                 "no one.", "theres nobody", "no one to talk to", "it's just you and me lol", "i got nobody"):
        assert su.says_alone(said), said
    for said in ("it's just me being dramatic", "i'm not alone", "nobody cares about me", "no one would notice", "its just me overthinking it", "i want to be alone",
                 "no one called me back", "", None):
        assert not su.says_alone(said), said


# ---- remembered people are not named again after a "no" -------------------------------------------------------------------------------------------

def test_remembered_people_are_asked_about_until_they_say_no_to_someone():
    people = ["A person they can turn to when things get dark: older sister Kayla."]
    fresh = su.merge_safety_state(None, su.RISK_ELEVATED, at(0))
    later = su.merge_safety_state(fresh, su.RISK_ELEVATED, at(1), from_model=True)
    assert "Kayla" in su.plan_safety_turn(su.RISK_ELEVATED, False, later, "", "i dont know", people=people).context
    after_no = _answered({"immediate_family": su.UNAVAILABLE})
    plan = su.plan_safety_turn(su.RISK_ELEVATED, False, after_no, "", "i dont know", people=people)
    assert "Kayla" not in plan.context and not plan.listening                     # the ladder goes on, about the groups not answered yet


# ---- what a listening reply does ---------------------------------------------------------------------------------------------------------------------

def _replies(*moves):
    out = []
    for move in moves:
        out += [HumanMessage(content="made up"), AIMessage(content="made up", additional_kwargs={al.MARK: move} if move else {})]
    return out


def test_no_move_on_the_reply_to_the_message_that_raised_the_level():
    assert al.choose(_replies(), fresh=True, has_interests=True) is None


def test_moves_rotate_so_the_same_one_is_not_made_twice_running():
    assert al.choose(_replies(), fresh=False, has_interests=True) == "stay"
    assert al.choose(_replies("stay"), fresh=False, has_interests=True) == "next_hour"
    assert al.choose(_replies("stay", "next_hour"), fresh=False, has_interests=True) == "together"
    assert al.choose(_replies("next_hour", "together"), fresh=False, has_interests=True) == "stay"
    assert al.choose(_replies("stay", "together", "next_hour"), fresh=False, has_interests=True) == "stay"     # only the last two count


def test_together_needs_something_they_are_into():
    assert al.choose(_replies("stay", "next_hour"), fresh=False, has_interests=False) == "stay"


def test_wanting_a_break_leads_with_lightness_then_something_together():
    assert al.choose(_replies(), fresh=False, need="distraction", has_interests=True) == "lightness"
    assert al.choose(_replies("lightness"), fresh=False, need="distraction", has_interests=True) == "together"
    assert al.choose(_replies("lightness"), fresh=False, need="distraction", has_interests=False) == "stay"


def test_a_reply_without_a_move_or_an_unknown_mark_does_not_count():
    assert al.recent_moves(_replies("stay", None)) == ["stay"] and al.recent_moves(_replies("bogus")) == []


def test_each_move_has_its_own_instructions_and_only_some_list_interests():
    assert al.block(None) == "" and al.block("bogus") == ""
    for move in al.MOVES:
        text = al.block(move, ["their game project"])
        assert al.LEAD in text and al.BLOCKS[move] in text
        assert ("their game project" in text) == (move in ("together", "lightness"))
    assert "ONE small, concrete thing for the next hour" in al.block("next_hour")
    assert "don't go back to asking who else is around" in al.LEAD


def test_a_listening_reply_carries_its_move_and_its_instructions():
    plan = su.plan_safety_turn(su.RISK_ELEVATED, False, _answered(ALL_NO), "", "it just hurts", interests=["their game project"], move="next_hour")
    assert plan.listening and plan.move == "next_hour" and al.BLOCKS["next_hour"] in plan.context and su._LISTEN_OFFER not in plan.context


def test_no_move_when_the_reply_is_not_a_listening_one_or_owes_a_line():
    on_ladder = su.plan_safety_turn(su.RISK_ELEVATED, False, _answered({"friends": su.UNAVAILABLE}), "", "i dont know", move="stay")
    assert not on_ladder.listening and on_ladder.move is None and al.LEAD not in on_ladder.context
    owed = su.plan_safety_turn(su.RISK_ACUTE, False, _answered(ALL_NO, level=su.RISK_ACUTE), "", "it hurts", move="stay")
    assert owed.line_required and owed.move is None
    raised = su.plan_safety_turn(su.RISK_ELEVATED, True, _answered(ALL_NO), "", "it hurts", move="stay")
    assert raised.move is None


def test_without_a_move_the_old_single_offer_stays():
    plan = su.plan_safety_turn(su.RISK_ELEVATED, False, _answered(ALL_NO), "", "it hurts", interests=["their game project"])
    assert plan.move is None and su._LISTEN_OFFER in plan.context


# ---- wiring --------------------------------------------------------------------------------------------------------------------------------------------

def test_the_turn_passes_alone_and_the_reply_picks_marks_and_counts_its_move():
    workflow = (ROOT / "backend" / "services" / "agent_workflow.py").read_text(encoding="utf-8")
    assert "alone=says_alone(msg)," in workflow
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert "move=after_ladder.choose(messages_state, fresh=risk_fresh" in app
    assert "ai_message.additional_kwargs[after_ladder.MARK] = safety_plan.move" in app and 'tally(turn_counts, f"after_ladder_{safety_plan.move}")' in app
    from backend.utils import self_counters

    assert {f"after_ladder_{move}" for move in al.MOVES} <= set(self_counters._PLAIN_KEYS)


def test_the_reasoner_is_told_that_no_one_means_every_group():
    from backend.components.constraints import REASONER_PROMPT

    assert "If they say they have no one at all right now" in REASONER_PROMPT and "every group is \"unavailable\"" in REASONER_PROMPT
