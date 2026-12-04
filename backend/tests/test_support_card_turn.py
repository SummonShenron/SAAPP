"""The support card through the real chat turn (app.py secure_chat): the card goes up before anything is written, the turn waits, and each way the wait can end does what it should
(backend/utils/support_choice.py). The graph, the reply model, the saved conversation and the background work are stand-ins; the endpoint, the stream and the prompt it builds are real.
No model, no database."""
import asyncio
import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from backend.services import choice_cards, steering
from backend.tests.import_app import import_app
from backend.utils import support_choice as sc
from backend.utils.emotion_utils import merge_emotional_state

app_module = import_app()

USER = "support-card-test@example.com"
KEY = f"{USER}::s1"
HARD = "today was awful and she cancelled on me again"
REPLY = "That is a rough one, twice over."


class Voice:
    """The reply model: keeps every prompt it was given."""

    def __init__(self):
        self.prompts = []

    async def astream(self, prompt):
        self.prompts.append(str(prompt))
        yield SimpleNamespace(content=REPLY)


class Graph:
    async def astream_events(self, state, version, config):
        low = merge_emotional_state(None, {"valence": "low", "intensity": 0.6}, datetime.now(timezone.utc))
        output = {**state, "relevance_grade": "conversational", "voice_payload": {"source_type": "conversational", "data": ""}, "emotional_state": low, "safety_state": None, "documents": []}
        yield {"event": "on_chain_end", "data": {"output": output}}


@pytest.fixture()
def world(monkeypatch):
    voice, saved, counts, spawned = Voice(), [], {}, []

    def spawn(coro):
        spawned.append(getattr(coro, "__qualname__", getattr(getattr(coro, "cr_code", None), "co_name", "")))
        coro.close()
        done = asyncio.get_running_loop().create_future()
        done.set_result({})
        return done

    def count(turn_counts):
        for key, value in turn_counts.items():
            counts[key] = counts.get(key, 0) + value

    monkeypatch.setenv("USE_DB", "false")
    monkeypatch.setattr(app_module, "load_directory", lambda: {USER: {}})
    monkeypatch.setattr(app_module, "get_accessible_affiliates", lambda username, directory: {"accessible_affiliates": ["HQ"]})
    monkeypatch.setattr(app_module, "get_user_settings_bundle", lambda username: {"rag_mode": "open", "deep_thinking": False, "target_repo": None, "profile": {}})
    monkeypatch.setattr(app_module, "get_stream_llm", lambda *a, **k: voice)
    monkeypatch.setattr(app_module.budget_guard, "current_state", lambda *a, **k: {"level": "ok"})
    monkeypatch.setattr(app_module.budget_guard, "allows", lambda feature, state: feature in ("memory_summaries", "open_loops"))
    monkeypatch.setattr(app_module, "load_session_messages", lambda username, session_id: [])
    monkeypatch.setattr(app_module, "sync_session_messages", lambda *a, **k: None)
    monkeypatch.setattr(app_module, "save_conversation_turn", lambda username, session_id, messages: saved.append([(m.type, m.content, dict(m.additional_kwargs)) for m in messages]))
    monkeypatch.setattr(app_module, "embed_text", lambda text: None)
    monkeypatch.setattr(app_module, "load_user_facts", lambda username: [])
    monkeypatch.setattr(app_module, "record_turn_counts", count)
    monkeypatch.setattr(app_module, "spawn_background_task", spawn)
    monkeypatch.setattr(app_module.user_activity, "touch_safely", lambda username: None)
    monkeypatch.setattr(app_module.llm_usage, "flush", lambda: None)
    monkeypatch.setitem(app_module.services, "compiled_workflow", Graph())
    app_module.chat_sessions.pop(KEY, None)
    yield SimpleNamespace(voice=voice, saved=saved, counts=counts, spawned=spawned)
    app_module.chat_sessions.pop(KEY, None)


async def turn(question, on_card=None, **request):
    """Runs one real chat turn and returns its events. `on_card(card, events)` runs the moment the card reaches the page."""
    body = app_module.ChatRequest(question=question, affiliate="HQ", session_id="s1", choice_cards=True, **request)
    response = await app_module.secure_chat(body, SimpleNamespace(headers={}, client=None), {"sub": USER})
    events = []

    async def read():
        async for chunk in response.body_iterator:
            for line in str(chunk).splitlines():
                if not line.startswith("data: "):
                    continue
                event = json.loads(line[6:])
                events.append(event)
                if event.get("event") == "choice_card" and on_card:
                    await asyncio.sleep(0.05)          # let the turn reach its wait
                    on_card(event, events)

    await asyncio.wait_for(read(), 30)
    for _ in range(200):
        if not steering.is_running(KEY):
            break
        await asyncio.sleep(0.02)
    errors = [e for e in events if e.get("title") == "Execution error" or e.get("event") == "error"]
    assert not errors, errors
    return events


def run(coro):
    return asyncio.run(coro)


def of(events, name):
    return [e for e in events if e.get("event") == name]


def test_a_tap_is_answered_with_one_reply_in_that_mode_about_what_they_said(world):
    before_the_tap = {}

    def tap(card, events):
        before_the_tap["prompts"], before_the_tap["words"] = len(world.voice.prompts), [e for e in events if e.get("event") in ("token", "final_generation")]
        assert card["mode"] == "answer" and card["fallback"] == "message"
        assert choice_cards.answer(USER, card["choice_id"], index=1) == "recorded"

    events = run(turn(HARD, tap))
    assert before_the_tap == {"prompts": 0, "words": []}                                     # nothing was written before they chose
    assert len(world.voice.prompts) == 1 and HARD in world.voice.prompts[0] and "they asked for ADVICE" in world.voice.prompts[0]
    assert "A CARD WILL FOLLOW" not in world.voice.prompts[0]
    assert len(of(events, "choice_card")) == 1 and of(events, "final_generation")[-1]["text"] == REPLY
    assert events.index(of(events, "choice_card")[0]) < events.index(of(events, "final_generation")[-1])
    kind, content, marks = world.saved[-1][0]
    assert (kind, content, marks[sc.MODE_MARK], marks[sc.CARD_MARK]) == ("human", HARD, "advice", True)
    assert world.saved[-1][1][:2] == ("ai", REPLY) and sc.CARD_MARK not in world.saved[-1][1][2]
    assert world.counts["support_choice_offered"] == 1 and world.counts["support_choice_advice"] == 1 and world.counts["support_mode_applied"] == 1
    assert choice_cards.waiting_count() == 0 and not steering.is_running(KEY)


def test_no_tap_in_time_writes_the_reply_with_no_mode(world, monkeypatch):
    monkeypatch.setattr(sc, "WAIT_SECONDS", 0.3)
    events = run(turn(HARD))
    assert len(of(events, "choice_card")) == 1 and of(events, "final_generation")[-1]["text"] == REPLY
    assert len(world.voice.prompts) == 1 and "WHAT THEY WANT FROM YOU RIGHT NOW" not in world.voice.prompts[0]
    assert world.counts["support_card_none"] == 1 and "support_mode_applied" not in world.counts
    assert world.saved[-1][0][2][sc.CARD_MARK] is True and sc.MODE_MARK not in world.saved[-1][0][2]


def test_typing_instead_ends_the_turn_unanswered_and_the_next_message_is_answered_without_a_second_card(world):
    async def both():
        first = await turn(HARD, lambda card, events: steering.submit(KEY, "actually she just called"))
        first_counts, first_prompts, first_spawned = dict(world.counts), len(world.voice.prompts), list(world.spawned)
        second = await turn("actually she just called")
        return first, first_counts, first_prompts, first_spawned, second

    first, first_counts, first_prompts, first_spawned, second = run(both())
    assert first_prompts == 0 and of(first, "final_generation") == [{"event": "final_generation", "text": ""}]
    assert first_counts["support_card_moved_on"] == 1 and first_counts["support_choice_offered"] == 1
    assert [row[:2] for row in world.saved[0]] == [("human", HARD)]                          # their words are kept, with no reply made up for them
    assert any("index_conversation_turn" in name for name in first_spawned) and any("capture_open_loops" in name for name in first_spawned)      # the unanswered turn's own work
    assert of(second, "choice_card") == [] and of(second, "final_generation")[-1]["text"] == REPLY
    assert len(world.voice.prompts) == 1 and HARD in world.voice.prompts[0] and "actually she just called" in world.voice.prompts[0]      # the one reply sees both


def test_a_new_message_sent_as_its_own_request_ends_the_wait_and_gets_the_reply(world):
    async def both():
        later = []
        first = asyncio.create_task(turn(HARD, lambda card, events: later.append(asyncio.get_running_loop().create_task(turn("never mind, she called")))))
        events = await first
        return events, await later[0]

    first, second = run(both())
    assert of(first, "final_generation") == [{"event": "final_generation", "text": ""}] and of(second, "final_generation")[-1]["text"] == REPLY
    assert world.counts["support_card_moved_on"] == 1 and len(world.voice.prompts) == 1


def test_stop_ends_the_turn_with_the_stopped_note_and_writes_no_reply(world):
    events = run(turn(HARD, lambda card, seen: steering.request_stop(KEY)))
    assert world.voice.prompts == [] and of(events, "final_generation") == [{"event": "final_generation", "text": ""}]
    assert world.saved[-1][-1][:2] == ("ai", "_[Stopped by user before responding]_") and world.counts["support_card_stopped"] == 1


@pytest.mark.parametrize("request_extra, question", [({"support_choice": "listen"}, "Just listen"), ({"support_choice": "advice"}, HARD), ({}, "what should i do about her, today was awful")])
def test_no_card_for_a_message_that_is_a_pick_or_already_says_what_they_want(world, request_extra, question):
    events = run(turn(question, **request_extra))
    assert of(events, "choice_card") == [] and of(events, "final_generation")[-1]["text"] == REPLY


def test_no_card_when_they_have_already_typed_something_more_while_sonic_was_reading(world, monkeypatch):
    class TypedMeanwhile(Graph):
        async def astream_events(self, state, version, config):
            assert steering.submit(KEY, "and now she is calling") == "queued"
            async for event in super().astream_events(state, version, config):
                yield event

    monkeypatch.setitem(app_module.services, "compiled_workflow", TypedMeanwhile())
    events = run(turn(HARD))
    assert of(events, "choice_card") == [] and of(events, "final_generation")[-1]["text"] == REPLY


def test_no_card_under_a_safety_plan(world, monkeypatch):
    monkeypatch.setattr(app_module, "effective_risk", lambda state, now: "elevated")
    monkeypatch.setattr(app_module, "remembered_support_people", lambda username: [])
    monkeypatch.setattr(app_module, "remembered_interests", lambda username: [])
    monkeypatch.setattr(app_module, "record_safety_turn", lambda *a, **k: None)
    monkeypatch.setattr(app_module.initiation_utils, "risk_escalated", lambda *a, **k: None)
    events = run(turn(HARD))
    assert of(events, "choice_card") == [] and "support_choice_offered" not in world.counts


def test_no_card_when_choice_cards_are_switched_off(world, monkeypatch):
    monkeypatch.setenv("CHOICE_CARDS", "off")
    events = run(turn(HARD))
    assert of(events, "choice_card") == [] and of(events, "final_generation")[-1]["text"] == REPLY


def test_the_page_sends_a_late_tap_as_a_message_that_keeps_which_option_it_was():
    import pathlib

    chat = (pathlib.Path(__file__).resolve().parents[2] / "local" / "src" / "pages" / "Chat.tsx").read_text(encoding="utf-8")
    send = chat[chat.index("const sendFromCard = (text: string, supportChoice?: string) => {"):chat.index("const onSubmitForm = ")]
    assert "void handleSendMessage(text, attachmentsRef.current, [], supportChoice);" in send and "void handleSteer(text);" in send
    assert "pendingResendRef.current.push({ id: genId(), text, supportChoice });" in send and send.index("if (!loading)") < send.index("else if (!supportChoice)")
    assert "handleSendMessageRef.current(next.text, next.files ?? [], [], next.supportChoice);" in chat
    assert "sendFromCardRef.current = sendFromCard;" in chat and "onSendMessage={(text, key) => sendFromCardRef.current(text, key)}" in chat


def test_no_card_for_a_page_that_cannot_show_one(world):
    async def go():
        body = app_module.ChatRequest(question=HARD, affiliate="HQ", session_id="s1")
        response = await app_module.secure_chat(body, SimpleNamespace(headers={}, client=None), {"sub": USER})
        return "".join([str(chunk) async for chunk in response.body_iterator])

    text = run(go())
    assert "choice_card" not in text and REPLY in text
