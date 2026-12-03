"""Saying what is obviously wanted, and answering a short update at its size (2026-12-03). The rule in the reply prompt (backend/components/constraints.py WHAT_THEY_WANT), the Claude voice's reminders
(backend/utils/claude_voice.py), and a real chat turn (app.py secure_chat) for what is no longer stacked onto a short line. Made-up messages. No model, no database."""
import asyncio
from datetime import datetime, timezone

import pytest

from backend.components import constraints as c
from backend.tests import test_life_picture as life_tests
from backend.tests import test_support_card_turn as harness
from backend.utils import claude_voice as cv
from backend.utils import emotion_utils as eu
from backend.utils import safety_utils

world = harness.world          # the fixtures that run a real turn
life = life_tests.life
app_module = harness.app_module
NOW = datetime.now(timezone.utc)
TALK = "User: had my last interview on monday\nAssistant: That's a big one to have behind you."
SHORT = "they said friday and it's friday and nothing yet.."


def low_block():
    return eu.build_emotional_context(eu.merge_emotional_state(None, {"valence": "low", "intensity": 0.6, "need": "venting"}, NOW), NOW)


def safety_block():
    state = safety_utils.merge_safety_state(None, safety_utils.RISK_ELEVATED, NOW)
    return safety_utils.plan_safety_turn(safety_utils.RISK_ELEVATED, False, state, "", "made up").context


def prompt(question=SHORT, history=TALK, emotional=None, grounding="conversational"):
    return c.build_voice_prompt(grounding_block=c.GROUNDING_BLOCKS[grounding], data="", history=history, question=question, emotional_context=low_block() if emotional is None else emotional)


def voiced(**kwargs):
    return cv.split_prompt(prompt(**kwargs), "voice")[1]


def test_a_conversational_reply_is_told_to_say_what_is_obvious_and_hoping_is_not_predicting():
    for text in (prompt(), prompt(emotional="")):
        assert c.WHAT_THEY_WANT in text and "Never ask what they want or are hoping for when it is obvious" in text and "That is not predicting" in text and "when what they want is from another person" in text and "do not decide it for them" in text


def test_it_is_left_out_beside_a_safety_section_and_for_other_work():
    assert safety_block().strip().startswith("SAFETY (this outranks everything else")          # the mark is the real one
    assert c.WHAT_THEY_WANT not in prompt(emotional=safety_block() + low_block())
    assert c.WHAT_THEY_WANT not in prompt(grounding="web")


def test_the_claude_voice_is_reminded_near_the_end_only_where_the_section_is():
    text = voiced()
    assert text.index(cv.WANT_REMINDER) < text.index(cv.VOICE_REMINDER)
    assert cv.WANT_REMINDER not in voiced(emotional=safety_block())
    assert cv.WANT_REMINDER not in voiced(grounding="web")


@pytest.mark.parametrize("message", [SHORT, "still nothing", "phone hasn't rung and the vet said today"])
def test_a_short_line_in_a_talk_under_way_is_a_quick_update(message):
    assert eu.quick_update(message, TALK)


@pytest.mark.parametrize("message,history", [
    (SHORT, ""), (SHORT, "User: hello"),                                        # a first telling gets room
    ("what do you think that means?", TALK), ("can you help me write to them", TALK), ("give me a plan for the week", TALK),
    ("one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen", TALK), ("", TALK),
])
def test_a_first_telling_a_question_a_request_or_a_longer_message_is_not(message, history):
    assert not eu.quick_update(message, history)


def test_fifteen_words_is_still_short():
    assert eu.quick_update(" ".join(["word"] * 15), TALK) and not eu.quick_update(" ".join(["word"] * 16), TALK)


def test_a_short_update_is_answered_at_its_size_without_thanks_room_or_an_offer():
    text = voiced()
    assert cv.QUICK_REMINDER in text and cv.LOW_REMINDER not in text and cv.ROOM_REMINDER not in text and cv.THANKS_ORDINARY_REMINDER not in text
    assert "30 to 70 words" in cv.QUICK_REMINDER and "no offer or invitation to say more" in cv.QUICK_REMINDER


def test_a_first_telling_a_longer_message_and_a_safety_turn_keep_the_fuller_reply():
    for kwargs in ({"history": ""}, {"question": "it is friday and they said friday and i have been checking since i woke up and nothing at all"}):
        text = voiced(**kwargs)
        assert cv.LOW_REMINDER in text and cv.ROOM_REMINDER in text and cv.QUICK_REMINDER not in text
    safety = voiced(emotional=safety_block())
    assert cv.LOW_REMINDER in safety and cv.QUICK_REMINDER not in safety


def test_no_rule_hands_the_reply_a_stock_invitation_to_say_more():
    assert "say more." not in cv.VOICE_REMINDER and "it needs no offer to hear more" in cv.VOICE_REMINDER
    assert "it's fine to end by inviting" not in low_block() and "not a stock invitation to say more" in low_block()


@pytest.mark.parametrize("history,expected", [([], 2), ([("human", "had my last interview on monday"), ("ai", "That's a big one.")], 0)])
def test_a_real_turn_stacks_no_note_or_fact_onto_a_short_update(life, history, expected):
    from langchain_core.messages import AIMessage, HumanMessage

    chosen, monkeypatch = [], life.monkeypatch
    monkeypatch.setattr(app_module.people_notes_utils, "select", lambda *a, **k: chosen.append("note") or [])
    monkeypatch.setattr(app_module.situation_facts_utils, "select", lambda *a, **k: chosen.append("fact") or [])
    app_module.chat_sessions.pop(harness.KEY, None)
    if history:
        app_module.chat_sessions[harness.KEY] = [(HumanMessage if kind == "human" else AIMessage)(content=text) for kind, text in history]
    asyncio.run(harness.turn(SHORT))
    assert len(chosen) == expected
