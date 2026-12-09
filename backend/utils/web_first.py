"""A turn the router flagged for the web and for nothing else gets one line telling the tool agent to search before it answers.

Measured 2026-12-08 over 46 days: of 66 turns flagged for the web only, 14 used no tool at all and answered from memory. The line is added in code, only to such a turn, so no other turn pays for it.
`nudged` and `still_no_tool` are the two counts (self_counters.WEB_FIRST_KEYS) that say whether it works: the second is a nudged turn that still used no web tool. Pure: no network, no logging."""
from typing import Any, Dict, FrozenSet, Iterable, Optional

from backend.utils import llm_turns, web_failures

NOTE = ("\n\nThis question needs current information from the web: call web_search first, then answer from what it returns. "
        "If the snippets do not say it, open the best result or search again in different words.")


def wanted(flags: Optional[Dict[str, Any]], other_tools: bool = False) -> bool:
    """Whether the turn is web-only: the router flagged the web and no other reason sent it to the tool agent (a repository question, code, calendar, mail, a drive, an accepted offer). `other_tools` is True when this turn
    already has tools of its own for the question (a tab or place lookup, a research turn): they say how to look it up."""
    return not other_tools and llm_turns.tool_agent_reasons(flags) == ["web_search"]


def note(flags: Optional[Dict[str, Any]], other_tools: bool = False) -> str:
    return NOTE if wanted(flags, other_tools) else ""


def counts(nudged: bool, tools_used: Iterable[str]) -> Dict[str, int]:
    """The turn's counts. Nothing for a turn that was not nudged; `still_no_tool` when it used none of the web tools."""
    if not nudged:
        return {}
    used: FrozenSet[str] = frozenset(tools_used)
    out = {"web_first_nudged": 1}
    if not used & web_failures.WEB_TOOLS:
        out["web_first_still_no_tool"] = 1
    return out
