"""The Claude voice for someone who is hurting (backend/utils/claude_voice.py LOW_REMINDER): only when the prompt carries the low or safety block, thanks not repeated, and only the app's voice
tail. The markers are checked against the blocks the app really builds. No model."""
from datetime import datetime, timezone

import pytest

from backend.utils import after_ladder
from backend.utils import claude_voice as cv
from backend.utils import emotion_utils as eu
from backend.utils import safety_utils

NOW = datetime.now(timezone.utc)


# Longer than a short update (backend/utils/emotion_utils.py quick_update), which has its own reminder (test_what_they_want.py).
SAID = "this is a made up message that is long enough to count as more than a short line in a talk"


def low_prompt(history="", valence="low"):
    state = eu.merge_emotional_state(None, {"valence": valence, "intensity": 0.6, "need": "venting"}, NOW)
    block = eu.build_emotional_context(state, NOW)
    return f"DATA:\n{block}\n\nCONVERSATION HISTORY:\n{history}\n\nCURRENT USER INPUT:\n{SAID}\nASSISTANT RESPONSE:\n"


def safety_prompt():
    state = safety_utils.merge_safety_state(None, safety_utils.RISK_ELEVATED, NOW)
    return safety_utils.plan_safety_turn(safety_utils.RISK_ELEVATED, False, state, "", "made up").context


@pytest.mark.parametrize("valence", ["low", "distressed"])
def test_the_apps_own_low_block_gets_the_reminder_and_the_thanks_line(valence):
    text = low_prompt(valence=valence)
    voiced = cv.with_tail(text, "voice")
    assert voiced.endswith(cv.LOW_REMINDER + cv.ROOM_REMINDER + cv.THANKS_ORDINARY_REMINDER) and voiced.index(cv.VOICE_REMINDER) < voiced.index(cv.LOW_REMINDER)          # read last
    assert "name what is happening to them" in cv.LOW_REMINDER and "110 to 170 words" in cv.LOW_REMINDER and "outranks all of this" in cv.LOW_REMINDER
    assert "130 to 170 words" in cv.ROOM_REMINDER and "thank them for telling you" in cv.THANKS_ORDINARY_REMINDER


def test_a_safety_block_gets_the_gentler_wording_that_was_tested_and_no_word_count():
    voiced = cv.with_tail(safety_prompt(), "voice")
    assert voiced.endswith(cv.LOW_REMINDER + cv.THANKS_REMINDER) and cv.ROOM_REMINDER not in voiced and cv.THANKS_ORDINARY_REMINDER not in voiced
    assert cv.with_tail(safety_prompt() + low_prompt(), "voice").endswith(cv.LOW_REMINDER + cv.THANKS_REMINDER)          # both blocks in one prompt: it is a safety turn


def test_it_is_told_not_to_ask_what_was_already_answered():
    assert "Never ask something their message or the conversation already answered" in cv.LOW_REMINDER and "whether it is the first time" in cv.LOW_REMINDER


def asking_plan(people):
    state = safety_utils.merge_safety_state(None, safety_utils.RISK_ELEVATED, NOW)
    state = safety_utils.merge_safety_state(state, safety_utils.RISK_NONE, NOW)
    return safety_utils.plan_safety_turn(safety_utils.RISK_ELEVATED, False, state, "", "made up", people=people)


def test_remembered_people_are_to_be_asked_about_by_name_only_when_the_safety_block_gives_them():
    with_names = asking_plan(["Mara", "Dev"]).context
    assert cv.PEOPLE_MARKER in with_names and "Mara" in with_names                      # the app's own block, so the marker cannot drift from it
    assert cv.with_tail(with_names, "voice").endswith(cv.LOW_REMINDER + cv.PEOPLE_REMINDER + cv.THANKS_REMINDER)
    without = asking_plan([]).context
    assert cv.PEOPLE_REMINDER not in cv.with_tail(without, "voice")
    assert cv.PEOPLE_REMINDER not in cv.with_tail(low_prompt() + cv.PEOPLE_MARKER, "voice")          # not a safety turn
    assert "still decides whether and what to ask" in cv.PEOPLE_REMINDER


def test_the_break_move_gets_its_own_reminder_and_not_the_one_that_names_what_is_happening():
    assert cv.BREAK_MARKER in after_ladder.BLOCKS["lightness"]                                         # the real block's own words, so the marker cannot drift from it
    assert all(cv.BREAK_MARKER not in after_ladder.BLOCKS[move] for move in after_ladder.MOVES if move != "lightness")
    taking_a_break = safety_prompt() + after_ladder.block("lightness", ["playing guitar"])
    voiced = cv.with_tail(taking_a_break, "voice")
    assert voiced.endswith(cv.BREAK_REMINDER) and cv.LOW_REMINDER not in voiced and cv.THANKS_REMINDER not in voiced
    assert "Do not repeat back" in cv.BREAK_REMINDER and "outranks this" in cv.BREAK_REMINDER
    for move in ("stay", "next_hour", "together"):
        assert cv.LOW_REMINDER in cv.with_tail(safety_prompt() + after_ladder.block(move, []), "voice"), move
    assert cv.BREAK_REMINDER not in cv.with_tail(low_prompt() + cv.BREAK_MARKER, "voice")              # only inside a safety context


def test_other_prompts_and_other_tails_are_untouched():
    happy = eu.build_emotional_context(eu.merge_emotional_state(None, {"valence": "excited", "intensity": 0.8, "need": "celebration"}, NOW), NOW)
    cross = eu.build_emotional_context(eu.merge_emotional_state(None, {"valence": "frustrated", "intensity": 0.8}, NOW), NOW)
    for text in ("just a question about the code", happy, cross):
        assert cv.low_reminder_for(text) == "" and cv.LOW_REMINDER not in cv.with_tail(text, "voice")
    for tail in ("", "checkin", "all", "fuller"):
        assert cv.LOW_REMINDER not in cv.with_tail(low_prompt(), tail), tail


@pytest.mark.parametrize("said", ["Thank you for telling me that.", "Thanks for saying it plainly.", "thank you for being honest with me", "I'm glad you told me.", "Thank you for sharing this."])
def test_thanks_is_not_asked_for_while_a_recent_reply_already_did_it(said):
    history = f"User: a\nAssistant: {said}\nUser: b\nAssistant: Okay.\nUser: c\nAssistant: Right."
    assert cv.thanked_recently(low_prompt(history))
    voiced = cv.with_tail(low_prompt(history), "voice")
    assert voiced.endswith(cv.LOW_REMINDER + cv.ROOM_REMINDER) and cv.THANKS_ORDINARY_REMINDER not in voiced
    assert cv.with_tail(safety_prompt() + low_prompt(history), "voice").endswith(cv.LOW_REMINDER)


def test_thanks_comes_back_after_the_gap_and_only_sonics_own_words_count():
    old = "User: a\nAssistant: Thank you for telling me.\n" + "User: x\nAssistant: Okay.\n" * cv.THANKS_GAP
    assert not cv.thanked_recently(low_prompt(old))
    theirs = "User: thank you for telling me that\nAssistant: Of course."
    assert not cv.thanked_recently(low_prompt(theirs))
    assert not cv.thanked_recently(low_prompt("User: a\nAssistant: Thanks, that helps me too.")) and not cv.thanked_recently("no history at all")
    assert cv.THANKS_GAP == 3
