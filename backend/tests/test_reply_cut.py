"""A reply that stopped at its length limit (backend/utils/reply_cut.py, app.py secure_chat). The stream pieces are made by the installed provider libraries from their own event types, and the chat turns run
through the real endpoint with the support card test's stand-ins. No model, no database."""
from types import SimpleNamespace

import pytest

from backend.models import claude_llm, models
from backend.tests.fake_runner_db import FakeDB
from backend.tests.test_shared_page_turn import CalmGraph
from backend.tests.test_support_card_turn import app_module, run, turn
from backend.tests.test_support_card_turn import world as chat_world  # noqa: F401  (a fixture)
from backend.utils import llm_turns, page_requests, reply_cut, self_counters

HALF = "What the page confirms: the adapter fits. One reviewer's adapter sn"
WHOLE = "The adapter fits your phone, and the seller ships it through Amazon."


def claude_stop(reason):
    """The last piece of a Claude stream, built by langchain-anthropic from the API's own event."""
    from anthropic.types import RawMessageDeltaEvent
    from langchain_anthropic import ChatAnthropic

    event = RawMessageDeltaEvent.model_validate({"type": "message_delta", "delta": {"stop_reason": reason, "stop_sequence": None}, "usage": {"output_tokens": 2000}})
    chat = ChatAnthropic(model="claude-haiku-5-5", api_key="test-not-real")
    chunk, _ = chat._make_message_chunk_from_anthropic_event(event, stream_usage=True, coerce_content_to_string=True, block_start_event=None)
    return chunk


def gemini_stop(reason):
    from google.genai.types import Candidate, Content, FinishReason, GenerateContentResponse, Part
    from langchain_core.language_models.chat_models import _gen_info_and_msg_metadata
    from langchain_google_genai.chat_models import _response_to_result

    response = GenerateContentResponse(candidates=[Candidate(content=Content(parts=[Part(text="")], role="model"), finish_reason=FinishReason[reason])], model_version="gemini-3.6-flash")
    generation = _response_to_result(response, stream=True).generations[0]
    generation.message.response_metadata = _gen_info_and_msg_metadata(generation)          # what BaseChatModel.astream does to each piece
    return generation.message


def openai_stop(reason):
    from langchain_core.language_models.chat_models import _gen_info_and_msg_metadata
    from langchain_core.messages import AIMessageChunk
    from langchain_openai import ChatOpenAI

    chat = ChatOpenAI(model="gpt-5.4-mini", api_key="test-not-real")
    piece = {"id": "c1", "object": "chat.completion.chunk", "model": "gpt-5.4-mini", "choices": [{"index": 0, "delta": {}, "finish_reason": reason}]}
    generation = chat._convert_chunk_to_generation_chunk(piece, AIMessageChunk, {})
    generation.message.response_metadata = _gen_info_and_msg_metadata(generation)
    return generation.message


def test_each_provider_saying_it_ran_out_is_read_as_cut():
    assert reply_cut.was_cut(claude_stop("max_tokens")) and reply_cut.was_cut(claude_stop("model_context_window_exceeded"))
    assert reply_cut.was_cut(gemini_stop("MAX_TOKENS"))
    assert reply_cut.was_cut(openai_stop("length"))
    responses_api = SimpleNamespace(response_metadata={"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}})
    assert reply_cut.was_cut(responses_api)


def test_an_ordinary_ending_is_not_a_cut():
    assert not reply_cut.was_cut(claude_stop("end_turn")) and not reply_cut.was_cut(claude_stop("refusal"))
    assert not reply_cut.was_cut(gemini_stop("STOP")) and not reply_cut.was_cut(openai_stop("stop"))
    assert not reply_cut.was_cut(SimpleNamespace(content="words")) and not reply_cut.was_cut(SimpleNamespace(response_metadata=None))
    filtered = SimpleNamespace(response_metadata={"status": "incomplete", "incomplete_details": {"reason": "content_filter"}})
    assert not reply_cut.was_cut(filtered) and not reply_cut.was_cut(SimpleNamespace(response_metadata={"status": "incomplete", "incomplete_details": None}))


def test_the_note_goes_under_the_words_and_outside_a_code_block_the_cut_left_open():
    assert reply_cut.with_note(HALF) == f"{HALF}\n\n{reply_cut.NOTE}"
    assert reply_cut.with_note("Here:\n```html\n<p>hi") == f"Here:\n```html\n<p>hi\n```\n\n{reply_cut.NOTE}"
    closed = "Here:\n```py\nx = 1\n```\nand then"
    assert reply_cut.with_note(closed) == f"{closed}\n\n{reply_cut.NOTE}"
    assert reply_cut.with_note("  \n") == reply_cut.NOTHING_WRITTEN


def test_the_claude_reply_voices_have_the_larger_limit_and_a_page_still_gets_more(monkeypatch):
    models._lite_stream_llms.clear()
    monkeypatch.setattr(claude_llm, "api_key", lambda: "key")
    monkeypatch.setattr(models.llm_usage, "cached_prices", lambda: {claude_llm.DEFAULT_MODEL: {}, claude_llm.SONNET_MODEL: {}})
    haiku, sonnet = models.get_haiku_stream_llm("jack"), models.get_top_stream_llm("jack")
    assert haiku.max_tokens == sonnet.max_tokens == claude_llm.REPLY_MAX_TOKENS == 8000
    assert haiku._client().max_tokens == 8000, "the limit that is sent, not only the one kept"
    assert models.with_page_room(haiku).max_tokens == page_requests.PAGE_ROOM_TOKENS > claude_llm.REPLY_MAX_TOKENS
    models._lite_stream_llms.clear()


class Voice:
    """The reply model: one list of pieces per call, the last list again for any call after."""

    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    async def astream(self, prompt):
        self.prompts.append(str(prompt))
        for piece in self.replies[min(len(self.prompts), len(self.replies)) - 1]:
            yield piece


def words(text):
    return SimpleNamespace(content=text)


@pytest.fixture()
def chat(chat_world, monkeypatch):
    """A turn with no support card, and what Sonic was about to add of its own."""
    added = []
    chat_world.graph = CalmGraph()
    monkeypatch.setitem(app_module.services, "compiled_workflow", chat_world.graph)
    monkeypatch.setattr(app_module, "get_db", lambda: FakeDB())
    monkeypatch.setattr(app_module.volunteer, "may", lambda *a, **k: added.append("volunteer") and False)
    monkeypatch.setattr(app_module.jokes_utils, "pick", lambda *a, **k: added.append("joke"))

    def use(*replies):
        voice = Voice(*replies)
        monkeypatch.setattr(app_module, "get_stream_llm", lambda *a, **k: voice)
        return voice

    return SimpleNamespace(world=chat_world, use=use, added=added, monkeypatch=monkeypatch)


def final(events):
    return [e for e in events if e.get("event") == "final_generation"][-1]["text"]


def test_a_cut_reply_says_so_is_saved_that_way_and_is_counted(chat):
    chat.use([words(HALF), claude_stop("max_tokens")])
    events = run(turn("does it fit my phone?"))
    assert final(events) == reply_cut.with_note(HALF)
    assert chat.world.saved[-1][1][:2] == ("ai", reply_cut.with_note(HALF))
    assert chat.world.counts["reply_cut_short"] == 1 and "reply_cut_short" in self_counters.KEYS


def test_a_whole_reply_has_no_note_and_is_not_counted(chat):
    chat.use([words(WHOLE), claude_stop("end_turn")])
    assert final(run(turn("does it fit my phone?"))) == WHOLE
    assert "reply_cut_short" not in chat.world.counts


def test_a_reply_that_ran_out_before_its_first_word_is_not_left_blank(chat):
    chat.use([claude_stop("max_tokens")])
    assert final(run(turn("does it fit my phone?"))) == reply_cut.NOTHING_WRITTEN


def test_nothing_of_its_own_follows_a_cut_sentence(chat):
    def proposed(state):
        llm_turns.current().proposal_files = [{"path": "a.py", "additions": 1, "deletions": 0}]

    plain = chat.world.graph.astream_events

    async def with_a_proposal(state, version, config):
        proposed(state)
        async for event in plain(state, version, config):
            yield event

    chat.world.graph.astream_events = with_a_proposal
    chat.use([words(WHOLE), claude_stop("end_turn")])
    run(turn("does it fit my phone?"))
    assert sorted(chat.added) == ["joke", "volunteer"], "both are considered on a whole reply"
    chat.added.clear()
    app_module.chat_sessions.clear()
    chat.use([words(HALF), claude_stop("max_tokens")])
    run(turn("does it fit my phone?"))
    assert chat.added == []


CLAIMS = "I missed you so much, and I was worried about you the whole time you were gone."


def test_a_rewrite_is_judged_on_its_own_ending(chat):
    voice = chat.use([words(CLAIMS), claude_stop("max_tokens")], [words(WHOLE), claude_stop("end_turn")])
    assert final(run(turn("i am back"))) == WHOLE, "the draft that was cut was thrown away"
    assert len(voice.prompts) == 2 and "reply_cut_short" not in chat.world.counts
    app_module.chat_sessions.clear()
    voice = chat.use([words(CLAIMS), claude_stop("end_turn")], [words(HALF), claude_stop("max_tokens")])
    assert final(run(turn("i am back"))) == reply_cut.with_note(HALF)
    assert len(voice.prompts) == 2 and chat.world.counts["reply_cut_short"] == 1


class ToolGraph(CalmGraph):
    """A turn whose reply is judged afterwards (backend/services/reward_evaluator.py REWARD_EVAL_SOURCE_TYPES)."""

    async def astream_events(self, state, version, config):
        output = {**state, "relevance_grade": "tool_output", "voice_payload": {"source_type": "tool_output", "data": "the order page"}, "emotional_state": None, "safety_state": None, "documents": []}
        yield {"event": "on_chain_end", "data": {"output": output}}


def test_a_correction_is_judged_on_its_own_ending_too(chat):
    verdicts = [{"verdict": "fail", "tag": "other", "reason": "not enough"}]

    async def judge(*a, **k):
        return verdicts.pop(0) if verdicts else {"verdict": "pass"}

    chat.monkeypatch.setitem(app_module.services, "compiled_workflow", ToolGraph())
    chat.monkeypatch.setattr(app_module.budget_guard, "allows", lambda feature, state: feature == "answer_recheck")
    chat.monkeypatch.setattr(app_module, "evaluate_response", judge)
    chat.monkeypatch.setattr(app_module, "save_correction", lambda *a, **k: None)
    voice = chat.use([words(HALF), claude_stop("max_tokens")], [words(WHOLE), claude_stop("end_turn")])
    assert final(run(turn("check my order"))) == WHOLE and len(voice.prompts) == 2 and "reply_cut_short" not in chat.world.counts
    app_module.chat_sessions.clear()
    verdicts.append({"verdict": "fail", "tag": "other", "reason": "not enough"})
    voice = chat.use([words(WHOLE), claude_stop("end_turn")], [words(HALF), claude_stop("max_tokens")])
    assert final(run(turn("check my order"))) == reply_cut.with_note(HALF) and len(voice.prompts) == 2
