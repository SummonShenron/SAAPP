"""Sonic does not say untrue things about itself (backend/utils/volunteer.py, backend/utils/identity_checks.py, app.py secure_chat): asked where its own reading line came from it can say so, and it does not
offer to delete a saved note, which nothing in a chat can do. The chat turns are the real endpoint. No model, no database."""
import asyncio
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from backend.components.sonic_takes import TAKES
from backend.tests import test_support_card_turn as harness
from backend.tests.test_support_card_turn import app_module, world  # noqa: F401  (a fixture)
from backend.utils import identity_checks as ic
from backend.utils import volunteer

TAKE = next(t for t in TAKES if t["id"] == "take_economy_values_first")          # one whose "I read a piece" the invented-reading check catches
SAID = AIMessage(content=f"Ha, research night.\n\n{volunteer.spoken(TAKE)}", additional_kwargs={volunteer.MARK: TAKE["id"]})
TRUE_ANSWER = "I read a piece on that for my reading shelf, so that part is real."


def test_the_take_it_just_said_is_found_with_where_it_came_from():
    assert volunteer.just_said([HumanMessage(content="hi"), SAID, HumanMessage(content="where'd you get that?")]) == TAKE
    assert volunteer.just_said([SAID] + [HumanMessage(content="ok")] * (volunteer.RECENT_MESSAGES - 1)) == TAKE
    assert volunteer.just_said([SAID] + [HumanMessage(content="ok")] * volunteer.RECENT_MESSAGES) is None          # long past
    assert volunteer.just_said([HumanMessage(content="hi", additional_kwargs={volunteer.MARK: TAKE["id"]})]) is None          # only its own replies
    assert volunteer.just_said([AIMessage(content="x", additional_kwargs={volunteer.MARK: "take_that_was_removed"})]) is None
    block = volunteer.reminder_block(TAKE)
    assert TAKE["line"] in block and TAKE["source_url"] in block and "never take it back" in block and "Do not bring it up yourself" in block


class Saying(harness.Voice):
    def __init__(self, text):
        super().__init__()
        self.text = text

    async def astream(self, prompt):
        self.prompts.append(str(prompt))
        yield SimpleNamespace(content=self.text)


@pytest.fixture()
def calm(world, monkeypatch):
    class Graph:
        async def astream_events(self, state, version, config):
            yield {"event": "on_chain_end", "data": {"output": {**state, "relevance_grade": "conversational", "voice_payload": {"source_type": "conversational", "data": ""}, "safety_state": None, "documents": []}}}

    monkeypatch.setitem(app_module.services, "compiled_workflow", Graph())

    def say(text):
        voice = Saying(text)
        monkeypatch.setattr(app_module, "get_stream_llm", lambda *a, **k: voice)
        return voice

    return SimpleNamespace(say=say, world=world)


def test_a_true_answer_about_its_own_reading_is_left_as_it_is(calm):
    voice = calm.say(TRUE_ANSWER)
    app_module.chat_sessions[harness.KEY] = [HumanMessage(content="its about a girl and an ai"), SAID]
    asyncio.run(harness.turn("where did you get that from?"))
    assert len(voice.prompts) == 1 and TAKE["source_url"] in voice.prompts[0]
    assert calm.world.saved[-1][-1][1] == TRUE_ANSWER


def test_with_nothing_said_a_claim_of_reading_is_still_rewritten(calm):
    voice = calm.say(TRUE_ANSWER)
    asyncio.run(harness.turn("where did you get that from?"))
    assert len(voice.prompts) == 2 and "YOUR OWN READING" not in voice.prompts[0]


@pytest.mark.parametrize("reply", [
    "That came from a note I have from earlier. If that's not right, I'll drop it.",
    "You're right, my memory had that wrong. I've deleted that note.",
    "Want me to remove it? It's a saved note from tonight.",
    "I have that note from earlier and I can fix it.",
    "I’ll get rid of that memory.",
])
def test_offering_or_claiming_to_remove_a_note_is_caught(reply):
    assert ic.identity_reply_issue(reply) == ic.REMOVES_MEMORY


@pytest.mark.parametrize("reply", [
    "Fair enough, I'll drop it.",                                                    # a subject, no note talked of
    "That came from a note I have, and it's wrong. I can't delete it from here.",
    "That came from a note I have. It isn't something where I can delete it from here.",
    "That came from a note I have. I'll go by what you just told me.",
    "My memory of the film is hazy, so I'll drop the subject.",
    "You asked me to write \"I've deleted that note\" for your story, so there it is in my notes style.",
])
def test_other_talk_is_left_alone(reply):
    assert ic.identity_reply_issue(reply) != ic.REMOVES_MEMORY


def test_the_rewrite_is_told_what_is_true_instead(calm):
    voice = calm.say("That came from a note I have from earlier. If that's not right, I'll drop it.")
    asyncio.run(harness.turn("i havent been writing anything, where'd you get that?"))
    assert len(voice.prompts) == 2 and ic.REMOVES_MEMORY in voice.prompts[1]
    assert "Memory page" in voice.prompts[1] and "one at a time" in voice.prompts[1]
