"""A reply that stopped because it hit its length limit, and what the person is told about it.

WHY (Jack, 2026-12-12). A reply stopped mid-word on the chat page and was saved as if it were finished. The Claude reply voice had 2,000 tokens for the hidden thinking and the words together, and one turn
spent 1,688 of them thinking. The voice now has far more room (backend/models/claude_llm.py REPLY_MAX_TOKENS), and a reply that still runs out says so under its last words.

Each provider says why it stopped on the LAST piece of the stream, which carries no words: Claude in `stop_reason`, Gemini and OpenAI chat completions in `finish_reason`, OpenAI's Responses API in `status`
with `incomplete_details`. Pure: no network, no clock, nothing logged."""
from typing import Any

CUT_REASONS = ("max_tokens", "model_context_window_exceeded", "MAX_TOKENS", "length", "max_output_tokens")

NOTE = "_[This reply hit its length limit and was cut off. Say \"finish that\" for the rest.]_"
NOTHING_WRITTEN = "_[This reply hit its length limit before any of it was written. Please ask again.]_"


def was_cut(chunk: Any) -> bool:
    """Whether this piece of a streamed reply says the model stopped for length."""
    meta = getattr(chunk, "response_metadata", None)
    if not isinstance(meta, dict):
        return False
    if meta.get("stop_reason") in CUT_REASONS or meta.get("finish_reason") in CUT_REASONS:
        return True
    details = meta.get("incomplete_details")
    return meta.get("status") == "incomplete" and isinstance(details, dict) and details.get("reason") in CUT_REASONS


def with_note(reply: str) -> str:
    """The reply with the note under it. A code block the cut left open is closed first, or the note would be shown as part of the code."""
    if not reply.strip():
        return NOTHING_WRITTEN
    fences = sum(1 for line in reply.splitlines() if line.lstrip().startswith("```"))
    closed = f"{reply}\n```" if fences % 2 else reply
    return f"{closed}\n\n{NOTE}"
