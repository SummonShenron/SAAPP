"""A tool turn's reply gets the relevant past conversations as background (backend/services/memory_search.py recall_as_background), through the real chat turn (app.py secure_chat). The graph, the reply model, the
memory store and the saved conversation are stand-ins; the endpoint, the recall code and the prompt are real. No model, no database."""
import asyncio
import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from langchain_core.documents import Document

from backend.services import memory_search, steering
from backend.tests.import_app import import_app
from backend.utils import self_counters
from backend.utils.emotion_utils import merge_emotional_state

app_module = import_app()

USER = "recall-test@example.com"
KEY = f"{USER}::s4"
NOTE = "The export job of their side project writes to a bucket in Frankfurt."
REPLY = "The export job is fine: the last run finished."


class Voice:
    def __init__(self):
        self.prompts = []

    async def astream(self, prompt):
        self.prompts.append(str(prompt))
        yield SimpleNamespace(content=REPLY, response_metadata={})


class Graph:
    def __init__(self):
        self.grade, self.source = "tool_agent", "tool_output"

    async def astream_events(self, state, version, config):
        output = {**state, "relevance_grade": self.grade, "voice_payload": {"source_type": self.source, "data": "The last run finished."}, "emotional_state": merge_emotional_state(None, None, datetime.now(timezone.utc)),
                  "safety_state": None, "documents": []}
        yield {"event": "on_chain_end", "data": {"output": output}}


class Store:
    def __init__(self, hits):
        self.hits = hits

    def similarity_search_with_score(self, query, k=3, pre_filter=None):
        assert pre_filter == {"username": USER, "stale": {"$ne": True}}, "only this person's own notes"
        return list(self.hits)


@pytest.fixture()
def world(monkeypatch):
    voice, graph, counts, store = Voice(), Graph(), {}, Store([(Document(page_content=NOTE), 0.93)])

    def spawn(coro):
        coro.close()
        done = asyncio.get_running_loop().create_future()
        done.set_result({})
        return done

    def count(turn_counts):
        for key, value in turn_counts.items():
            counts[key] = value

    monkeypatch.setattr(app_module, "index_conversation_turn", lambda *a, **k: asyncio.sleep(0))
    monkeypatch.setenv("USE_DB", "false")
    monkeypatch.setattr(app_module, "load_directory", lambda: {USER: {}})
    monkeypatch.setattr(app_module, "get_accessible_affiliates", lambda username, directory: {"accessible_affiliates": ["HQ"]})
    monkeypatch.setattr(app_module, "get_user_settings_bundle", lambda username: {"rag_mode": "open", "deep_thinking": False, "target_repo": None, "profile": {}})
    monkeypatch.setattr(app_module, "get_stream_llm", lambda *a, **k: voice)
    monkeypatch.setattr(app_module.budget_guard, "current_state", lambda *a, **k: {"level": "ok"})
    monkeypatch.setattr(app_module.budget_guard, "allows", lambda feature, state: False)
    monkeypatch.setattr(app_module, "load_session_messages", lambda username, session_id: [])
    monkeypatch.setattr(app_module, "sync_session_messages", lambda *a, **k: None)
    monkeypatch.setattr(app_module, "save_conversation_turn", lambda *a, **k: None)
    monkeypatch.setattr(app_module, "embed_text", lambda text: None)
    monkeypatch.setattr(app_module, "load_user_facts", lambda username: [])
    monkeypatch.setattr(app_module, "record_turn_counts", count)
    monkeypatch.setattr(app_module, "spawn_background_task", spawn)
    monkeypatch.setattr(app_module.user_activity, "touch_safely", lambda username: None)
    monkeypatch.setattr(app_module.llm_usage, "flush", lambda: None)
    monkeypatch.setitem(app_module.services, "compiled_workflow", graph)
    monkeypatch.setitem(app_module.services, "user_memory_vector_store", store)
    app_module.chat_sessions.pop(KEY, None)
    yield SimpleNamespace(voice=voice, graph=graph, counts=counts, store=store)
    app_module.chat_sessions.pop(KEY, None)


def turn(question="is the export job ok?"):
    async def go():
        body = app_module.ChatRequest(question=question, affiliate="HQ", session_id="s4")
        response = await app_module.secure_chat(body, SimpleNamespace(headers={}, client=None), {"sub": USER})
        events = [json.loads(line[6:]) async for chunk in response.body_iterator for line in str(chunk).splitlines() if line.startswith("data: ")]
        for _ in range(200):
            if not steering.is_running(KEY):
                break
            await asyncio.sleep(0.02)
        assert not [e for e in events if e.get("title") == "Execution error" or e.get("event") == "error"], events
        return events

    return asyncio.run(asyncio.wait_for(go(), 30))


def recalled(events):
    return [e for e in events if e.get("node") == "user_memory_recall"]


def test_a_tool_turn_gets_the_past_conversations_as_background_with_nothing_inviting_it_to_raise_them(world):
    events = turn()
    prompt = world.voice.prompts[0]
    assert "EARLIER CONVERSATIONS (background" in prompt and NOTE in prompt and "where the two differ DATA is right" in prompt
    assert "RELEVANT PAST CONTEXT" not in prompt and "weave it in naturally" not in prompt
    assert world.counts.get("tool_turn_notes_one") == 1 and not any(k.startswith("notes_recalled") for k in world.counts)
    assert recalled(events), "the trace says it looked back"
    assert self_counters._GROUPS["tool_turn_notes"] == ("none", "one", "two", "three")


def test_a_tool_turn_with_nothing_to_recall_says_nothing_about_it_and_counts_that(world):
    world.store.hits = []
    events = turn()
    assert "EARLIER CONVERSATIONS" not in world.voice.prompts[0] and not recalled(events)
    assert world.counts.get("tool_turn_notes_none") == 1


def test_a_chat_turn_is_recalled_the_way_it_always_was(world):
    world.graph.grade, world.graph.source = "conversational", "conversational"
    turn()
    prompt = world.voice.prompts[0]
    assert "RELEVANT PAST CONTEXT" in prompt and "EARLIER CONVERSATIONS (background" not in prompt
    assert not any(k.startswith("tool_turn_notes") for k in world.counts)


def test_a_turn_that_is_not_the_tool_agents_gets_neither(world):
    world.graph.grade, world.graph.source = "web_search", "web"
    turn()
    assert NOTE not in world.voice.prompts[0]


def test_the_background_block_is_empty_without_notes(monkeypatch):
    assert asyncio.run(memory_search.recall_as_background(None, USER, "anything")) == ""
