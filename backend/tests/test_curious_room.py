"""Room for Sonic to be curious (backend/utils/life_picture.py, backend/utils/claude_voice.py, app.py secure_chat): more ways of inviting a question are heard and stay on the part of life they name, a reply that
ended on a question no longer holds the next one back, and the question about them replaces the small one about what they are doing. The chat turns are the real endpoint. No model, no database."""
import asyncio

import pytest
from langchain_core.messages import HumanMessage

from backend.tests import test_support_card_turn as harness
from backend.tests.fake_runner_db import FakeDB
from backend.tests.test_life_picture import LISTENING, _reply_marks, life, now  # noqa: F401  (a fixture)
from backend.tests.test_support_card_turn import app_module, world  # noqa: F401  (a fixture)
from backend.utils import claude_voice as cv
from backend.utils import life_picture as lp

POINTED = "ask one pointed question about it"


@pytest.mark.parametrize("text", [
    "what else do you want to know?", "ok so what else would you like to know about me", "Fun. What's the next thing you’d want to know?", "what is the next thing you would like to know",
    "right, can we get back to talking about my childhood now", "lets talk about my family", "could we chat some more about my past, i like this", "let's talk about me for once",
])
def test_these_are_invitations(text):
    assert lp.invites(text)


@pytest.mark.parametrize("text", [
    "what else do you want to know about the bug?", "what else do you want to know before you fix it", "what's the next thing you'd like to know about the deploy",
    "let's talk about my past commits", "can we talk about my life insurance", "lets talk about my family tree app", "let's not talk about my family", "i don't want to talk about my childhood",
    "what else should I know", "tell me what else you want me to run",
])
def test_these_are_not(text):
    assert not lp.invites(text)


def test_an_invitation_that_names_a_part_of_their_life_keeps_to_it():
    assert lp.named_area("lets talk about my childhood") == "origins" and lp.named_area("ask me about my parents") == "family" and lp.named_area("ask me something") is None
    said = [HumanMessage(content=t) for t in ("lets talk about my childhood", "we moved a lot", "mostly to the coast")]
    assert lp.standing_topic(said) == "origins"
    assert lp.standing_topic(said + [HumanMessage(content="ask me anything")]) is None          # the newest invitation decides
    assert lp.standing_topic(said + [HumanMessage(content="ok stop asking me questions")]) is None
    assert lp.standing_topic([HumanMessage(content="lets talk about my childhood")] + [HumanMessage(content="yes")] * lp.INVITE_MESSAGES) is None          # it has run out


def test_the_named_part_is_asked_after_a_follow_up_unless_it_may_not_be():
    db = FakeDB()

    def entry(topic, marks=None, **more):
        return lp.invited_entry(db, "u", marks or {}, "we moved a lot", topic=topic, **more)

    assert entry("origins")["area"] == "origins" and entry("family")["area"] == "family"
    assert entry("origins", {lp.MARK: "invited:origins"})["kind"] == lp.FOLLOW
    assert entry("origins", {lp.MARK: "follow:origins"}) | {"block": ""} == {"kind": lp.INVITED, "area": "origins", "block": ""}
    assert entry("family", safety=True)["area"] != "family"          # not a part asked about in a safety context
    lp.decline(db, "u", "family")
    assert entry("family")["area"] != "family"
    assert entry("nonsense")["area"] in {a[0] for a in lp.AREAS}


def test_waving_one_off_is_not_met_with_another():
    def turn_entry(marks, message):
        return lp.turn_entry(FakeDB(), "u", "more", marks, message, now(), invited=False, taken=True, free=True, user_turns=3)

    assert turn_entry({lp.MARK: "open:path"}, "i'd rather not get into that") is None
    assert turn_entry({}, "i'd rather not get into that")["kind"] == lp.OPEN          # said about something else, it holds nothing back


def test_a_question_about_them_follows_a_reply_that_ended_on_a_question(life):
    async def talk():
        await harness.turn("can you check something for me")          # the reply asks; a request gets no question about them
        first = dict(_reply_marks(life.world))
        await harness.turn("I spent the whole afternoon repotting plants")
        return first

    first = asyncio.run(talk())
    assert lp.MARK not in first and life.world.saved[-1][-2][0] == "human"
    assert _reply_marks(life.world)[lp.MARK].startswith("open:") and life.world.counts["picture_asked"] == 1
    prompt = life.voice.prompts[-1]
    system, user = cv.split_prompt(prompt, tail="voice")          # what the app's Claude Haiku voice is really sent
    assert cv.PICTURE_MARKER in prompt and cv.PICTURE_REMINDER in user and POINTED not in user
    assert "When they tell you something that hurt" in user and "REMINDER ON VOICE" in user          # only the one sentence goes
    _, before = cv.split_prompt(life.voice.prompts[0], tail="voice")
    assert POINTED in before and cv.PICTURE_REMINDER not in before


def test_talking_about_a_named_part_stays_on_it(life):
    async def talk():
        marks = []
        for message in ("lets talk about my childhood", "we moved around a lot when I was small", "mostly towns near the water, never for long"):
            await harness.turn(message)
            marks.append(_reply_marks(life.world)[lp.MARK])
        return marks

    assert asyncio.run(talk()) == ["invited:origins", "follow:origins", "invited:origins"]
    assert not life.db[lp.COLLECTION].find_one({"username": harness.USER}).get("asked_times"), "an invited question spends nothing of the daily limit"


def test_every_kind_of_block_carries_the_marker_and_a_meeting_still_comes_first():
    for kind in (lp.OPEN, lp.FOLLOW, lp.INVITED):
        assert cv.PICTURE_MARKER in lp.build_block(kind, "path", "q?")
    both = cv.voice_reminder_for(f"{cv.MEETING_MARKER}\n{cv.PICTURE_MARKER}")
    assert cv.MEETING_REMINDER in both and cv.PICTURE_REMINDER not in both and POINTED not in both
    assert cv.voice_reminder_for("an ordinary prompt") == cv.VOICE_REMINDER


def test_a_named_part_is_kept_to_in_listening_mode_as_well(life):
    life.use(LISTENING)
    asyncio.run(harness.turn("lets talk about my childhood"))
    assert _reply_marks(life.world)[lp.MARK] == "invited:origins"
