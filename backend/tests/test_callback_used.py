"""Whether a callback Sonic was invited to make was really made (backend/utils/material_use.py callback_used, tallied in app.py as `callback_used`). Before, `callback_offered` was counted (447 in 60 days)
and nothing said whether a reply ever used one."""
from datetime import datetime, timezone
from pathlib import Path

from langchain_core.documents import Document

from backend.utils import material_use, memory_sources, self_counters

NOW = datetime.now(timezone.utc)
APP = Path("app.py").read_text(encoding="utf-8")

NOTE = "Worked through the retry backoff problem in the payments service: capped the exponential delay and added jitter so the queue stopped stampeding after an outage."
FACT = "Prefers morning runs along the canal before standup."


def view(question, notes=(NOTE,), facts=(FACT,)):
    """The memory view the turn builds, the way it builds it: notes as the documents the recall step found, facts as the dicts the graph state holds."""
    docs = [Document(page_content=text, metadata={"created_at": NOW.isoformat()}) for text in notes]
    return memory_sources.build(question, docs, [{"id": f"f{i}", "fact": text, "category": "habit"} for i, text in enumerate(facts)], NOW)


def test_a_reply_that_brings_up_an_earlier_conversation_the_message_did_not_mention_is_a_callback_used():
    question = "my upload worker keeps timing out when the service comes back after a restart"
    reply = "That has the same shape as the retry backoff problem in the payments service you sorted out a few weeks back: capping the delay and adding jitter might be the same fix here."
    assert material_use.callback_used(reply, question, view(question)) is True


def test_a_reply_that_makes_no_callback_is_not_counted():
    question = "my upload worker keeps timing out when the service comes back after a restart"
    reply = "Check the worker's timeout setting first, then look at whether the health check passes before traffic returns."
    assert material_use.callback_used(reply, question, view(question)) is False


def test_a_recalled_line_the_message_itself_echoes_is_ordinary_recall_not_a_callback():
    question = "remember the retry backoff problem in the payments service? the delay cap and jitter fix, does it apply to the queue stampede too?"
    reply = "Yes, the delay cap and jitter you added to the retry backoff in the payments service would help the queue stampede after an outage as well."
    assert material_use.callback_used(reply, question, view(question)) is False


def test_a_saved_fact_can_be_the_thing_brought_up_too():
    question = "i keep skipping my morning routine, any ideas to make exercise stick"          # shares one word with the fact, so the turn recalls it (memory_sources.fact_entries) without echoing it
    reply = "You have said you like morning runs along the canal before standup: attaching exercise to that routine might stick better than a gym slot."
    recalled = view(question)
    assert [f["text"] for f in recalled["facts"]] == [FACT], "the turn really did recall the fact"
    assert material_use.callback_used(reply, question, recalled) is True


def test_nothing_recalled_means_no_callback_used_for_every_shape_the_view_can_take():
    reply = "This is the same shape as the retry backoff problem in the payments service you sorted out."
    for nothing in (None, {}, {"notes": [], "facts": []}, {"notes": [{"text": ""}], "facts": None}, "not a view", {"notes": ["not a dict"]}):
        assert material_use.recalled_lines(nothing) == [], nothing
        assert material_use.callback_used(reply, "anything", nothing) is False, nothing


def test_the_lines_are_the_notes_then_the_facts_the_turn_recalled():
    assert material_use.recalled_lines(view("what is my plan for the weekend and the runs along the canal")) == [NOTE, FACT]


def test_the_counter_is_declared_and_tallied_only_when_a_callback_was_offered_and_used():
    assert "callback_used" in self_counters.KEYS and "callback_offered" in self_counters.KEYS
    block = 'if callback_offered and material_use.callback_used(full_response, question, memory_source_view):\n                tally(turn_counts, "callback_used")'
    assert block.replace("\n", "\r\n") in APP or block in APP
    assert APP.index("callback_offered = True") < APP.index('tally(turn_counts, "callback_used")')          # set before the reply, read after it
