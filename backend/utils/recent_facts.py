"""What the last few messages bring to the saved facts, so something said a message or two ago is not lost because THIS message does not repeat it.

The facts block was picked from the latest message alone (memory_utils.fetch_relevant_user_facts). Two ways a follow-up lost what it was about:
- a NAME said earlier ("still nothing from Casey's", then "any guess when I'll hear?"): on a short follow-up that names nothing itself, the names in the person's last EARLIER_MESSAGES messages
  bring facts (backend/utils/named_facts.py), one each;
- nothing named at all ("did they reply?" right after talking about the interview): the facts the last CARRY_REPLIES replies were given are given again, at most CARRY_MAX, when this message is
  a short follow-up (FOLLOW_UP_MAX_WORDS). A reply marks the ids of the facts it was given for the question (MARK, saved with the conversation: app_utils.SAVED_MARKS); a carried fact is not
  marked again, so a chain of short messages lets it go after CARRY_REPLIES replies.

Pure: no model call, no database, no text in any log line.
"""
from typing import Any, List, Sequence

MARK = "facts_shown"
EARLIER_MESSAGES = 3             # measured 2026-11-30 on Jack's last 60 turns: with 6, and on any message, an earlier name added a fact on 56 of 60
CARRY_REPLIES = 2
CARRY_MAX = 3
FOLLOW_UP_MAX_WORDS = 20
MARK_MAX = 12


def _kind(message: Any) -> str:
    return str(getattr(message, "type", "") or "")


def earlier_texts(messages: Sequence[Any], question: str) -> List[str]:
    """The person's messages before this one, newest first, at most EARLIER_MESSAGES; [] unless this message is a short follow-up (a longer one says what it is about itself). The current
    message (the last human one when it is the question) is left out."""
    if not is_follow_up(question):
        return []
    humans = [m.content for m in messages or [] if _kind(m) == "human" and isinstance(getattr(m, "content", None), str)]
    if humans and humans[-1].strip() == (question or "").strip():
        humans = humans[:-1]
    return list(reversed(humans))[:EARLIER_MESSAGES]


def is_follow_up(question: str) -> bool:
    return 0 < len((question or "").split()) <= FOLLOW_UP_MAX_WORDS


def carried_ids(messages: Sequence[Any], question: str) -> List[str]:
    """The ids of the facts the last CARRY_REPLIES replies were given, most recent reply first, at most CARRY_MAX; [] unless this message is a short follow-up."""
    if not is_follow_up(question):
        return []
    replies = [m for m in messages or [] if _kind(m) == "ai"][-CARRY_REPLIES:]
    ids: List[str] = []
    for reply in reversed(replies):
        for fact_id in (getattr(reply, "additional_kwargs", None) or {}).get(MARK) or []:
            if isinstance(fact_id, str) and fact_id not in ids:
                ids.append(fact_id)
    return ids[:CARRY_MAX]
