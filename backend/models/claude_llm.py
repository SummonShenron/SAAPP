"""Claude as the model behind the tool agent's reasoning steps, with Gemini kept as the safety net.

WHY. The tool agent re-sends the whole conversation on every step, so a turn is mostly INPUT tokens, and the per-step price decides how many steps a turn
can afford. Claude Haiku 5.5 lists at $0.10 / $0.50 per million input / output tokens (cached input $0.01), against $0.75 / $3.75 for gemini-3.6-flash and
$0.25 / $1.50 for gemini-3.1-flash-lite. Whether it is also good enough at the work is an empirical question, answered by backend/evals/behavior_eval.py
(`--tool-model claude`), not assumed.

HOW. ClaudeLLM offers the same calls LazyLLM does for the loops (backend/models/models.py): invoke, ainvoke and ainvoke_tools, with the same metering
(backend/utils/llm_usage.py, so a Claude call shows up on the usage page and counts toward the budget and per-person limits under its own model name; price it
in LLM_PRICES). Any failure (no key, rate limit, overload, a bad request) is answered by the Gemini model it was given as `fallback`, so a Claude problem
degrades a turn to what it was, never to an error. Nothing the person wrote is put in a log line.

SWITCH. models.tool_agent_llm() picks it only when TOOL_AGENT_PROVIDER=anthropic and a key is present; with nothing set, the tool agent is exactly what it was.

NOTES learned from the live API. Haiku 5.5 rejects a `temperature` (fixed sampling), so none is sent. It thinks by default and returns "thinking" blocks mixed
into its content; the loops read only the blocks that have text, so those are ignored (they are billed as output, which is what `effort` below controls). The key is
read from ANTHROPIC_API_KEY, or CLAUDE_API_KEY.
"""
import logging
import os
from typing import Any, Dict, Optional

from langchain_core.messages import HumanMessage, SystemMessage

from backend.utils import llm_usage, provider_health

logger = logging.getLogger("SASS Logger")

DEFAULT_MODEL = os.getenv("CLAUDE_MODEL", "claude-haiku-5-5")
# The stronger option in the Code model chip (2026-11-01): Claude Sonnet 5.5 lists at $2.00 / $10.00 per million input / output tokens (cached input $0.20), 20 times Haiku's $0.10 / $0.50. It is offered
# only when LLM_PRICES lists it (models.sonnet_available), so its spend is always visible to the budget guard. Its effort defaults to "medium" here (the model's own default is "high", which spends
# more thinking on every step of a loop that already re-sends the whole conversation).
SONNET_MODEL = os.getenv("CLAUDE_SONNET_MODEL", "claude-sonnet-5-5")
SONNET_EFFORT = os.getenv("CLAUDE_SONNET_EFFORT", "medium").strip().lower() or None
DEFAULT_EFFORT = os.getenv("CLAUDE_EFFORT", "").strip().lower() or None          # "low" | "medium" | "high"; unset leaves the model's own default
THINKING_OFF = os.getenv("CLAUDE_THINKING", "").strip().lower() in ("0", "off", "false", "disabled")
# Anthropic ties every thinking block to the exact conversation that produced it. A loop that changes the tool list between steps, or re-renders anything earlier in the conversation, makes the API refuse the whole
# request with a 400 ("Invalid `signature` in `thinking` block... bound to a different conversation"), which is a silent fall back to Gemini in the app and a crash in an eval. Their stopgap (the "Preserved thinking" page)
# is a beta header plus `block_binding: drop_block`: a block that no longer matches is dropped and the request goes through (the loops read only the text blocks, so nothing here depends on it). Off by default
# (CLAUDE_DROP_BLOCK=on turns it on) until it is measured; it was found with the coding eval on 2026-11-02 (docs/model-eval-plan.md).
DROP_BLOCK = os.getenv("CLAUDE_DROP_BLOCK", "").strip().lower() in ("1", "on", "true", "yes")
THINKING_BINDING_BETA = "thinking-binding-controls-2026-08-01"
CACHE_DEFAULT = os.getenv("CLAUDE_CACHE", "on").strip().lower() not in ("0", "off", "false", "no")      # automatic prompt caching (see the class)
# A tool loop's opening (tool list + instructions, about 10K tokens) is the same on every turn, but the automatic breakpoint sits at the END of the conversation, so a new turn (whose first message
# differs) never read it back: each turn's first call paid for it in full (measured 2026-11-22: 24% of Sonnet's loop input uncached, 57% of its loop cost). A tool call's system message is now also marked
# on its own, so a later turn reads that much from the cache. One hour by default: coding turns are often more than five minutes apart. "5m" (or anything else) keeps the default five minutes.
def prefix_ttl_from(value: Optional[str]) -> str:
    """The cache lifetime for the marked system prompt from its setting: "1h" (also when unset), or "" (the API's default five minutes) for anything else. Pure."""
    return "1h" if (value if value is not None else "1h").strip().lower() == "1h" else ""


PREFIX_TTL = prefix_ttl_from(os.getenv("CLAUDE_PREFIX_TTL"))


def prefix_mark() -> Dict[str, Any]:
    """The cache mark on every stable start this wrapper marks itself: a tool loop's system prompt, a reply's system part and history, and the reasoner's instructions. One hour unless
    CLAUDE_PREFIX_TTL says otherwise (a one-hour write costs 2x the input price, a read 0.1x or less, so it pays as soon as one later turn within the hour reads it). An hour-long entry must come
    before any five-minute one in a request; these are all at or before the conversation tail that automatic caching marks, so the order holds."""
    return {"type": "ephemeral", **({"ttl": PREFIX_TTL} if PREFIX_TTL else {})}
MAX_TOKENS = int(os.getenv("CLAUDE_MAX_TOKENS", "8192"))
TIMEOUT_SECONDS = float(os.getenv("CLAUDE_TIMEOUT", "60"))
# Room for a chat reply in a Claude voice: the hidden thinking AND the words. It is a ceiling, not a target. At 2,000 a reply was cut mid-word after 1,688 of them went on thinking (2026-12-12).
REPLY_MAX_TOKENS = 8000


def api_key() -> Optional[str]:
    return os.getenv("ANTHROPIC_API_KEY") or os.getenv("CLAUDE_API_KEY") or None


def _messages(prompt: Any) -> Any:
    """A plain prompt string as a one-message conversation; a list of messages as it is."""
    return [HumanMessage(content=prompt)] if isinstance(prompt, str) else prompt


class ClaudeLLM:
    def __init__(self, model_name: str = DEFAULT_MODEL, fallback: Any = None, max_tokens: int = MAX_TOKENS, timeout: float = TIMEOUT_SECONDS,
                 max_retries: int = 1, effort: Optional[str] = DEFAULT_EFFORT, thinking_off: bool = THINKING_OFF, cache: bool = CACHE_DEFAULT,
                 drop_block: bool = DROP_BLOCK, voice_shape: bool = False, voice_tail: str = "", stable_prefix: str = ""):
        self.model_name = model_name
        self.fallback = fallback
        self.max_tokens, self.timeout, self.max_retries = max_tokens, timeout, max_retries
        self.effort, self.thinking_off, self.cache = effort, thinking_off, cache
        self.drop_block = drop_block
        self.voice_tail = voice_tail          # with voice_shape: "" none, "checkin" the check-in reminder, "all" the standing ones too: closing reminders at the end of the user message (backend/utils/claude_voice.py)
        self.voice_shape = voice_shape        # a reply prompt is sent as a system prompt plus a user message (backend/utils/claude_voice.py); off for every other job
        self.stable_prefix = stable_prefix    # a one-shot job whose prompt starts with the same long text every call (the reasoner's instructions): that start is sent as its own block and marked for the cache (_to_messages)
        self._chat: Any = None
        self._tool_runnables: Dict[tuple, Any] = {}

    @property
    def caches_prompt(self) -> bool:
        """True when this model is set up to cache the conversation prefix. A loop that rewrites earlier messages (shortening old tool results) must then stop
        doing so: an edited message invalidates the cache from that point on, and every later step would pay to write the whole tail again instead of
        reading it at a tenth of the price."""
        return bool(self.cache and self.available())

    def available(self) -> bool:
        return api_key() is not None

    def _client(self) -> Any:
        if self._chat is None:
            from langchain_anthropic import ChatAnthropic

            kwargs: Dict[str, Any] = {"model": self.model_name, "api_key": api_key(), "max_tokens": self.max_tokens, "timeout": self.timeout, "max_retries": self.max_retries}
            if self.effort:
                kwargs["effort"] = self.effort
            if self.thinking_off:
                # Sonnet 5.5 answers `disabled` with a 400; "between_tools" is how it is told not to think (accepted at effort high or below).
                kwargs["thinking"] = {"type": "between_tools"} if "sonnet" in self.model_name else {"type": "disabled"}
            if self.drop_block:
                # The header and the field go together (the field without the header is a 400). Only `adaptive` thinking accepts the field (`disabled` and Sonnet's `between_tools` answer
                # "block_binding: Extra inputs are not permitted", probed 2026-11-03), so a request for thinking off becomes adaptive at the lowest effort: it thinks rarely, and the control is allowed.
                kwargs["default_headers"] = {"anthropic-beta": THINKING_BINDING_BETA}
                if self.thinking_off:
                    kwargs["effort"] = "low"
                kwargs["thinking"] = {"type": "adaptive", "block_binding": {"prefix_mismatch_behavior": "drop_block"}}
            if self.cache and not self.voice_shape and not self.stable_prefix:
                # Automatic caching: one top-level field, and the API keeps the cache breakpoint at the end of the conversation as it grows.
                # Not for a job with a stable_prefix either: its prompt is ONE message that changes at its end every call, so the moving breakpoint wrote the whole prompt and never read it
                # (the reasoner, measured 2026-11-15: 70 calls, 0% read, 100% written); it marks the end of the stable start instead (_to_messages).
                # Not for a shaped reply (voice_shape): a reply's prompt changes before its end every turn (the mood, the memory lines, the message), so the
                # moving breakpoint wrote the whole prompt at 1.25x and never read it back (probed live 2026-11-14: a different turn of one conversation read 0).
                # A shaped reply marks the end of its stable system part instead (_to_messages).
                kwargs["model_kwargs"] = {"cache_control": {"type": "ephemeral"}}
            self._chat = ChatAnthropic(**kwargs)        # no temperature: the model rejects it
        return self._chat

    @staticmethod
    def anthropic_tools(tools: list) -> list:
        """The loop's function declarations ({name, description, parameters}) in Claude's shape ({name, description, input_schema}). A tool that takes no
        arguments is declared without `parameters` for Gemini (which rejects an empty schema); Claude requires one, so it gets an empty object schema."""
        converted = []
        for tool in tools:
            schema = tool.get("parameters") or tool.get("input_schema") or {"type": "object", "properties": {}}
            converted.append({"name": tool["name"], "description": tool.get("description") or tool["name"], "input_schema": schema})
        return converted

    def _runnable(self, tools: list) -> Any:
        if not tools:
            return self._client()
        key = tuple(sorted(str(tool.get("name")) for tool in tools))
        if key not in self._tool_runnables:
            self._tool_runnables[key] = self._client().bind_tools(self.anthropic_tools(tools))
        return self._tool_runnables[key]

    def _to_messages(self, prompt: Any) -> Any:
        """The prompt as messages: a reply prompt split into system and user when voice_shape is on and it has the usual shape, otherwise exactly what _messages gives."""
        if self.voice_shape and isinstance(prompt, str):
            from backend.utils import claude_voice

            parts = claude_voice.split_prompt(prompt, tail=self.voice_tail)
            if parts:
                mark = prefix_mark()          # an hour by default: chat turns are often more than five minutes apart, and a 5-minute entry expired unread (reply reads were ~12% of input, 2026-11-22)
                system = [{"type": "text", "text": parts[0], "cache_control": mark}] if self.cache else parts[0]
                moved = claude_voice.history_first(parts[1]) if self.cache and claude_voice.history_first_enabled() else None
                if moved:
                    # The history first, one block per message, the last one marked: the next turn's prompt starts with this one's history, so that much is read from the cache (claude_voice.history_first).
                    blocks = [{"type": "text", "text": text} for text in moved[0]]
                    blocks[-1]["cache_control"] = mark
                    blocks.append({"type": "text", "text": moved[1]})
                    return [SystemMessage(content=system), HumanMessage(content=blocks)]
                return [SystemMessage(content=system), HumanMessage(content=parts[1])]
        if self.cache and self.stable_prefix and isinstance(prompt, str) and len(prompt) > len(self.stable_prefix) and prompt.startswith(self.stable_prefix):
            # The same words as the prompt, in two blocks: the stable start (marked, so the next call reads it from the cache) and what changes this call.
            return [HumanMessage(content=[
                {"type": "text", "text": self.stable_prefix, "cache_control": prefix_mark()},      # the reasoner wrote 30% and read 18% of its input on 5-minute entries (2026-11-22)
                {"type": "text", "text": prompt[len(self.stable_prefix):]},
            ])]
        return _messages(prompt)

    def _metered(self, response: Any, label: str) -> Any:
        provider_health.note_ok("claude")          # a call that went through: a key that was refused is accepted again
        try:
            llm_usage.record(llm_usage.served_by(response, self.model_name), label, llm_usage.usage_of(response))
        except Exception:
            pass
        return response

    def _gave_up(self, error: Exception) -> None:
        provider_health.note_failure("claude", error)          # a refused key (401/403) is logged loudly, counted and shown to an admin (backend/utils/provider_health.py)
        # Only the kind of failure is logged, never its message: an API error can quote what was sent.
        logger.warning("[claude] %s failed (%s); using the fallback model.", self.model_name, type(error).__name__)

    def _no_fallback(self) -> Exception:
        return RuntimeError("Claude is unavailable and no fallback model is configured.")

    def invoke(self, prompt: Any, *args: Any, **kwargs: Any) -> Any:
        label = llm_usage.caller_label()
        if self.available():
            try:
                return self._metered(self._client().invoke(self._to_messages(prompt), *args, **kwargs), label)
            except Exception as error:
                self._gave_up(error)
        if self.fallback is None:
            raise self._no_fallback()
        return self.fallback.invoke(prompt, *args, **kwargs)

    async def ainvoke(self, prompt: Any, *args: Any, **kwargs: Any) -> Any:
        label = llm_usage.caller_label()
        if self.available():
            try:
                return self._metered(await self._client().ainvoke(self._to_messages(prompt), *args, **kwargs), label)
            except Exception as error:
                self._gave_up(error)
        if self.fallback is None:
            raise self._no_fallback()
        return await self.fallback.ainvoke(prompt, *args, **kwargs)

    async def astream(self, prompt: Any, *args: Any, **kwargs: Any):
        """The reply as it is written, for the app's streamed answer (a reply model: backend/models/models.py get_lite_stream_llm). Metered like the other calls. A failure BEFORE the first chunk is answered
        by the fallback model with the original prompt, so a Claude problem degrades a reply to the standard voice, never to an error; a failure after words have gone out is raised, since another model cannot
        carry on a sentence."""
        label = llm_usage.caller_label()
        if self.available():
            streamed = llm_usage.empty_usage()
            answered_by = self.model_name
            started = False
            try:
                async for chunk in self._client().astream(self._to_messages(prompt), *args, **kwargs):
                    llm_usage.add_into(streamed, llm_usage.usage_of(chunk))
                    answered_by = llm_usage.served_by(chunk, answered_by)
                    if not started:
                        provider_health.note_ok("claude")          # the first words arrived: the key is accepted
                    started = True
                    yield chunk
                return
            except Exception as error:
                if started or self.fallback is None:
                    provider_health.note_failure("claude", error)          # nothing to fall back to, so _gave_up is not called: a refused key must still be noticed
                    raise
                self._gave_up(error)
            finally:
                if streamed["input"] or streamed["output"]:           # counted even if the reader stopped early: what was reported so far was billed
                    try:
                        llm_usage.record(answered_by, label, streamed)
                    except Exception:
                        pass
        if self.fallback is None:
            raise self._no_fallback()
        async for chunk in self.fallback.astream(prompt, *args, **kwargs):
            yield chunk

    def _with_marked_system(self, messages: Any) -> Any:
        """A tool conversation whose first message is the system prompt, with that prompt sent as one block marked for the cache (PREFIX_TTL), so the tool list and instructions are read back
        on the next turn too. Same words, new message objects: the caller's list is never changed, and the fallback model is given the original. As it was when caching is off or the
        conversation does not start with a plain-text system prompt."""
        if not self.cache or self.voice_shape or self.stable_prefix or not isinstance(messages, list) or not messages:
            return messages
        first = messages[0]
        if not isinstance(first, SystemMessage) or not isinstance(first.content, str) or not first.content.strip():
            return messages
        mark = prefix_mark()
        return [SystemMessage(content=[{"type": "text", "text": first.content, "cache_control": mark}])] + list(messages[1:])

    async def ainvoke_tools(self, messages: Any, tools: list) -> Any:
        """One step of a tool-calling conversation, the same contract as LazyLLM.ainvoke_tools: `tools` are function declarations (name, description,
        parameters), and the returned message's `.tool_calls` are what the model wants run (none means it is answering)."""
        label = llm_usage.caller_label()
        if self.available():
            try:
                return self._metered(await self._runnable(tools).ainvoke(self._with_marked_system(messages)), label)
            except Exception as error:
                self._gave_up(error)
        if self.fallback is None:
            raise self._no_fallback()
        return await self.fallback.ainvoke_tools(messages, tools)

    def __getattr__(self, name: str) -> Any:
        # Anything else (astream, bind_tools, ...) is the fallback's business: this class only takes over the calls the tool loops make.
        if name.startswith("_") or self.fallback is None:
            raise AttributeError(name)
        return getattr(self.fallback, name)
