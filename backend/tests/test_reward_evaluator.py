import asyncio
import functools
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

from backend.services import reward_evaluator as re_mod


def run_async(fn):
    """Runs an async test function synchronously, avoiding a pytest-asyncio dependency."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        return asyncio.run(fn(*args, **kwargs))
    return wrapper


@run_async
async def test_evaluate_response_skips_unevaluated_source_type(monkeypatch):
    mock_ainvoke = AsyncMock()
    monkeypatch.setattr(re_mod.lite_llm, "ainvoke", mock_ainvoke)

    verdict = await re_mod.evaluate_response("prompt", "response", "conversational")

    assert verdict["verdict"] == "pass"
    mock_ainvoke.assert_not_called()


@run_async
async def test_evaluate_response_returns_pass_verdict(monkeypatch):
    monkeypatch.setattr(
        re_mod.lite_llm, "ainvoke",
        AsyncMock(return_value=SimpleNamespace(content=json.dumps({
            "verdict": "pass", "tag": None, "reason": None
        })))
    )

    verdict = await re_mod.evaluate_response("prompt", "a well-grounded response", "kb_strict")

    assert verdict == {"verdict": "pass", "tag": None, "reason": None}


@run_async
async def test_evaluate_response_returns_fail_verdict_with_tag_and_reason(monkeypatch):
    monkeypatch.setattr(
        re_mod.lite_llm, "ainvoke",
        AsyncMock(return_value=SimpleNamespace(content=json.dumps({
            "verdict": "fail", "tag": "hallucination", "reason": "Claims a fact not in the data."
        })))
    )

    verdict = await re_mod.evaluate_response("prompt", "a hallucinated response", "kb_open")

    assert verdict["verdict"] == "fail"
    assert verdict["tag"] == "hallucination"
    assert verdict["reason"] == "Claims a fact not in the data."


@run_async
async def test_evaluate_response_fails_open_on_malformed_json(monkeypatch):
    monkeypatch.setattr(
        re_mod.lite_llm, "ainvoke",
        AsyncMock(return_value=SimpleNamespace(content="not valid json at all"))
    )

    verdict = await re_mod.evaluate_response("prompt", "response", "tool_output")

    assert verdict["verdict"] == "pass"


@run_async
async def test_evaluate_response_fails_open_on_llm_exception(monkeypatch):
    monkeypatch.setattr(
        re_mod.lite_llm, "ainvoke",
        AsyncMock(side_effect=RuntimeError("model unavailable"))
    )

    verdict = await re_mod.evaluate_response("prompt", "response", "kb_strict")

    assert verdict["verdict"] == "pass"


@run_async
async def test_evaluate_response_fails_open_on_unexpected_verdict_value(monkeypatch):
    monkeypatch.setattr(
        re_mod.lite_llm, "ainvoke",
        AsyncMock(return_value=SimpleNamespace(content=json.dumps({"verdict": "maybe"})))
    )

    verdict = await re_mod.evaluate_response("prompt", "response", "kb_strict")

    assert verdict["verdict"] == "pass"


def test_build_correction_prompt_embeds_tag_and_reason():
    result = re_mod.build_correction_prompt("ORIGINAL PROMPT", "formatting", "Broke the markdown table.")

    assert "ORIGINAL PROMPT" in result
    assert "formatting" in result
    assert "Broke the markdown table." in result
    assert result.startswith("ORIGINAL PROMPT")


def test_the_evaluator_is_told_which_tools_really_ran_this_turn_and_that_already_is_not_an_earlier_turn():
    facts = re_mod.turn_facts({"propose_local_edits": {"calls": 1, "errors": 0}, "run_local_check": {"calls": 2, "errors": 1}})
    assert "propose_local_edits x1" in facts and "run_local_check x2 (1 failed)" in facts and "THIS turn" in facts
    assert "\"already\"" in facts and "not evidence that the work happened in an earlier turn" in facts
    assert re_mod.turn_facts({}) == "" and re_mod.turn_facts(None) == "" and re_mod.turn_facts("nonsense") == ""
    many = re_mod.turn_facts({f"tool_{i}": {"calls": 1} for i in range(40)})
    assert many.count(" x1") == re_mod.MAX_TOOLS_LISTED


@run_async
async def test_the_record_reaches_the_judge_prompt_only_when_there_is_one_and_the_prompt_still_formats(monkeypatch):
    seen = []

    async def fake(prompt):
        seen.append(prompt)
        return SimpleNamespace(content=json.dumps({"verdict": "pass", "tag": None, "reason": None}))

    monkeypatch.setattr(re_mod.lite_llm, "ainvoke", fake)
    await re_mod.evaluate_response("P {with} braces", "I put the file in place and ran it.", "tool_output", tools={"run_local_check": {"calls": 1, "errors": 0}})
    await re_mod.evaluate_response("P", "R", "tool_output")
    assert "TOOLS THE ASSISTANT ACTUALLY CALLED THIS TURN" in seen[0] and "run_local_check x1" in seen[0] and "P {with} braces" in seen[0]
    assert "TOOLS THE ASSISTANT ACTUALLY CALLED" not in seen[1]


def test_the_answer_check_in_app_py_passes_the_turns_tools():
    from pathlib import Path

    source = (Path(__file__).resolve().parents[2] / "app.py").read_text(encoding="utf-8")
    assert "evaluate_response(prompt, full_response, source_type, tools=dict(llm_turn.tools), applied=list(llm_turn.applied))" in source


@run_async
async def test_the_record_sits_ahead_of_the_response_and_is_marked_as_not_part_of_it(monkeypatch):
    seen = []

    async def fake(prompt):
        seen.append(prompt)
        return SimpleNamespace(content=json.dumps({"verdict": "pass", "tag": None, "reason": None}))

    monkeypatch.setattr(re_mod.lite_llm, "ainvoke", fake)
    await re_mod.evaluate_response("THE PROMPT", "Which file did you mean?", "tool_output", tools={"read_repo_file": {"calls": 2, "errors": 0}})
    judged = seen[0]
    assert "NOT part of the assistant's response" in judged and "never say the response claimed" in judged
    assert judged.index("read_repo_file x2") < judged.index("--- response starts ---")
    assert judged.split("--- response starts ---\n", 1)[1].split("\n--- response ends ---", 1)[0] == "Which file did you mean?"
    assert "<<<" not in judged          # the reply's own follow-up tags use <<<; markers like that made the checker fail a reply for not using them
    assert "not proof that it worked" in judged


def test_the_writer_gets_the_same_calls_with_failures_and_nothing_when_no_tool_ran():
    record = re_mod.writer_turn_record({"read_repo_file": {"calls": 2, "errors": 0}, "run_local_check": {"calls": 1, "errors": 1}})
    assert "read_repo_file x2, run_local_check x1 (1 failed)." in record
    assert "never say that nothing ran" in record and "not proof that it worked" in record and "only when DATA says so" in record
    assert re_mod.writer_turn_record({}) == "" and re_mod.writer_turn_record(None) == "" and re_mod.writer_turn_record("nonsense") == ""
    assert re_mod.writer_turn_record({f"tool_{i}": {"calls": 1} for i in range(40)}).count(" x1") == re_mod.MAX_TOOLS_LISTED


def test_the_writers_record_goes_right_after_data_and_changes_neither_the_cached_part_nor_the_voice_choice():
    from backend.components.constraints import GROUNDING_BLOCKS, build_voice_prompt
    from backend.utils import claude_voice, reply_tier

    record = re_mod.writer_turn_record({"read_repo_file": {"calls": 1, "errors": 0}})
    base = dict(grounding_block=GROUNDING_BLOCKS["tool_output"], data="THE DATA", history="User: hi", question="what does that file do?")
    plain, with_record = build_voice_prompt(**base), build_voice_prompt(**base, turn_record_context=record)
    assert "WHAT RAN THIS TURN" not in plain
    assert with_record.index("THE DATA") < with_record.index("WHAT RAN THIS TURN") < with_record.index("CONVERSATION HISTORY:")
    system, user = claude_voice.split_prompt(with_record)
    assert system == claude_voice.split_prompt(plain)[0] and "WHAT RAN THIS TURN" in user
    assert reply_tier.full_reason(with_record) == reply_tier.full_reason(plain)


def test_app_py_gives_the_writer_the_turns_record():
    from pathlib import Path

    source = (Path(__file__).resolve().parents[2] / "app.py").read_text(encoding="utf-8")
    assert "turn_record_context=writer_turn_record(dict(llm_turn.tools), list(llm_turn.applied))," in source


def test_applied_files_reach_the_writer_and_the_checker_even_when_the_summary_never_says_so():
    record = re_mod.writer_turn_record({"propose_local_edits": {"calls": 2, "errors": 0}}, ["app.py", "backend/utils/thing.py"])
    assert "CHANGES THE PERSON APPLIED THIS TURN" in record and "app.py, backend/utils/thing.py." in record
    assert "Never say you did not change these files or cannot edit from here" in record and "true even where DATA does not mention it" in record
    assert "WHAT RAN THIS TURN" in record                                                                        # beside the calls, not instead of them
    facts = re_mod.turn_facts({"propose_local_edits": {"calls": 1}}, ["app.py"])
    assert "TOOLS THE ASSISTANT ACTUALLY CALLED" in facts and "EDITS TO THIS TURN (a real record): app.py." in facts and "contradicts it" in facts
    assert "app.py" in re_mod.turn_facts({}, ["app.py"]) and "app.py" in re_mod.writer_turn_record({}, ["app.py"])
    for nothing in ((), [], ["", "  "], None, "app.py"):
        assert "APPLIED" not in re_mod.writer_turn_record({"read_repo_file": {"calls": 1}}, nothing)
        assert "APPLIED" not in re_mod.turn_facts({"read_repo_file": {"calls": 1}}, nothing)
    many = re_mod.writer_turn_record({}, [f"f{i}.py" for i in range(20)])
    assert many.count(".py") == re_mod.MAX_APPLIED_LISTED and "and 8 more" in many
    assert "a b.py" in re_mod.writer_turn_record({}, ["a\nb.py"])                                                 # a path cannot start a line of its own


@run_async
async def test_the_checker_is_shown_what_was_applied(monkeypatch):
    seen = []

    async def judge(prompt):
        seen.append(prompt)
        return SimpleNamespace(content='{"verdict": "pass"}')

    monkeypatch.setattr(re_mod, "lite_llm", SimpleNamespace(ainvoke=judge))
    await re_mod.evaluate_response("prompt", "reply", "tool_output", applied=["app.py"])
    assert "EDITS TO THIS TURN (a real record): app.py." in seen[0]
