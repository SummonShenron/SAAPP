"""A Claude model that is asked not to think, and is sent one plain prompt, does not think even with CLAUDE_DROP_BLOCK on (backend/models/models.py). No model call: the client class is a recorder."""
import inspect

import pytest

from backend.models import claude_llm
from backend.models import models as models_module

SINGLE_PROMPT = {
    "haiku voice": lambda: models_module.get_haiku_stream_llm("u@example.com"),
    "sonnet voice": lambda: models_module.get_top_stream_llm("u@example.com"),
    "diff review": models_module.review_llm,
    "plan review": models_module.plan_review_llm,
    "summary": models_module.summary_llm,
}


@pytest.fixture()
def drop_block_on(monkeypatch):
    """The server's setting: every ClaudeLLM defaults to drop_block unless it says otherwise."""
    names = [p.name for p in inspect.signature(claude_llm.ClaudeLLM.__init__).parameters.values() if p.default is not inspect.Parameter.empty]
    defaults = list(claude_llm.ClaudeLLM.__init__.__defaults__)
    defaults[names.index("drop_block")] = True
    monkeypatch.setattr(claude_llm.ClaudeLLM.__init__, "__defaults__", tuple(defaults))
    assert claude_llm.ClaudeLLM().drop_block is True
    for cache in ("_lite_stream_llms", "_review_llm", "_plan_review_llm", "_summary_llm"):
        monkeypatch.setattr(models_module, cache, {})
    monkeypatch.setattr(models_module, "haiku_reply_available", lambda: True)
    monkeypatch.setattr(models_module, "sonnet_available", lambda: True)
    monkeypatch.setattr(claude_llm, "api_key", lambda: "test-not-real")
    built = {}

    class Recorder:
        def __init__(self, **kwargs):
            built.clear()
            built.update(kwargs)

    monkeypatch.setattr("langchain_anthropic.ChatAnthropic", Recorder)
    return built


@pytest.mark.parametrize("which", sorted(SINGLE_PROMPT))
def test_a_single_prompt_model_is_really_told_not_to_think(drop_block_on, which):
    llm = SINGLE_PROMPT[which]()
    llm._client()
    expected = "between_tools" if "sonnet" in llm.model_name else "disabled"
    assert drop_block_on["thinking"] == {"type": expected} and "default_headers" not in drop_block_on
