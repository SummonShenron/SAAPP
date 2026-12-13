"""What the memory note writer is shown (backend/utils/app_utils.py summarize_turn, app.py secure_chat). A film someone was describing was saved as a story they were writing, and a line from Sonic's
own reading as something they had read (2026-12-12). The model is a stand-in that keeps its prompt; the chat turn is the real endpoint with the support card test's stand-ins. No model, no database."""
import asyncio
from types import SimpleNamespace

from langchain_core.messages import AIMessage

from backend.components.constraints import MEMORY_TURN_SUMMARY_PROMPT
from backend.tests.fake_runner_db import FakeDB
from backend.tests.test_shared_page_turn import CalmGraph
from backend.tests.test_support_card_turn import REPLY, app_module, run, turn
from backend.tests.test_support_card_turn import world  # noqa: F401  (a fixture)
from backend.utils import app_utils, open_loops, volunteer

TAKE = {"id": "take_lighthouses", "line": "I read about lighthouse keepers lately."}
MARKER = "SONIC'S MESSAGE BEFORE"


def prompt_for(previous_reply):
    seen = []

    async def llm(prompt):
        seen.append(prompt)
        return SimpleNamespace(content="NONE")

    asyncio.run(app_utils.summarize_turn("its about a lighthouse keeper i think", "Ha, what a hook!", llm=llm, previous_reply=previous_reply))
    return seen[0]


def test_the_writer_sees_what_was_being_replied_to():
    prompt = prompt_for("I haven't seen that one. What's the film about?")
    before = prompt[prompt.index(MARKER):prompt.index("USER: its about")]
    assert "What's the film about?" in before and "record nothing from it" in before
    assert "(nothing)" in prompt_for("") and "is not writing it" in MEMORY_TURN_SUMMARY_PROMPT


def test_a_take_at_the_end_of_the_message_before_is_left_out():
    reply = volunteer.spoken(TAKE)
    history = [AIMessage(content=f"What's the film about?\n\n{reply}\n\n<<<FOLLOW_UP>>>")]
    prompt = prompt_for(open_loops.previous_reply(history))          # the text exactly as the app clips it
    assert "What's the film about?" in prompt and TAKE["line"] not in prompt and volunteer.LEAD_IN not in prompt
    assert volunteer.without_take("No take here. ") == "No take here." and volunteer.without_take("") == ""


def test_only_a_long_message_before_is_clipped_from_the_front():
    prompt = prompt_for("x" * 500 + " What's the film about?")
    before = prompt[prompt.index(MARKER):prompt.index("USER: its about")]
    assert before.count("x") < 400 and "What's the film about?" in before


def test_the_note_is_written_from_the_reply_without_what_code_added_to_it(world, monkeypatch):
    noted = []

    async def nothing():
        return None

    def index(store, username, question, answer, session_id=None, previous_reply=""):
        noted.append(answer)
        return nothing()

    monkeypatch.setitem(app_module.services, "compiled_workflow", CalmGraph())
    monkeypatch.setattr(app_module, "index_conversation_turn", index)
    monkeypatch.setattr(app_module, "get_db", lambda: FakeDB())
    monkeypatch.setattr(app_module.volunteer, "may", lambda *a, **k: True)
    monkeypatch.setattr(app_module.volunteer, "pick", lambda *a, **k: TAKE)
    monkeypatch.setattr(app_module.takes_utils, "live_takes", lambda *a, **k: [TAKE])
    events = run(turn("i have been watching films all evening"))
    shown = [e for e in events if e.get("event") == "final_generation"][-1]["text"]
    assert TAKE["line"] in shown and noted == [REPLY]
