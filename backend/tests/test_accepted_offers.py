"""A short yes to Sonic's own offer to open a page or look something up goes to the tools (backend/utils/accepted_offers.py, the backstop in agent_workflow.reasoner_node).

2026-12-03: "Should I open the page and go through that section with you?" -> "yes please" went to the reply with no tools, which said it could not open the page. The messages here are made up."""
import asyncio
import json
import re
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from backend.services import agent_workflow as aw
from backend.utils import accepted_offers as ao
from backend.utils import llm_turns as lt
from backend.utils import safety_utils

LINK = "[Example overview](https://example.com/rl)"
SUMMARY = f"There is a short overview here: {LINK}. My notes on it are only that summary, so I can't go further from here."
OFFER = "Should I open the page and go through the exploration section with you?"


def reply(body=SUMMARY, suggestion=OFFER):
    return AIMessage(content=f"{body}\n<<<FOLLOW_UP: {suggestion} >>>" if suggestion else body)


def thread(answer, previous=None):
    return [HumanMessage(content="tell me about the example topic"), previous or reply(), HumanMessage(content=answer)]


@pytest.mark.parametrize("answer", [
    "yes please", "yes", "Yes please!", "yeah", "yep", "sure", "sure, go ahead", "go for it", "do it", "please do", "absolutely", "ok sure", "okay yes", "yes open it", "open the page", "yes, read it for me",
    "yes thank you", "that would be great", "i'd love that", "I’d like that", "sounds good", "let's do it", "why not", "try again",
])
def test_a_go_ahead_after_an_offer_to_open_the_page_is_taken_up(answer):
    assert ao.accepted_look_offer(thread(answer))


@pytest.mark.parametrize("answer", [
    "no", "no thanks", "not now", "ok", "okay", "ok thanks", "thanks", "thank you", "", "👍", "yes but first what did you mean by that", "what was it about?", "yes, though i'd rather talk about my day",
    "i feel pretty tired today", "yes " * 11,
])
def test_anything_but_a_plain_go_ahead_is_left_to_the_router(answer):
    assert not ao.accepted_look_offer(thread(answer))


@pytest.mark.parametrize("offer", [
    "Want me to open it?", "Should I open that for you?", "Would you like me to read the whole article?", "Shall we go through the page together?", "I can pull up the link if you like.",
    "Want me to try opening it again?", "Do you want me to check out the site?", "Should I visit that source and summarise the page?", "Want me to open up that blog post?",
])
def test_offers_to_open_or_read_the_linked_page(offer):
    assert ao.accepted_look_offer(thread("yes please", reply(suggestion=offer)))
    assert ao.accepted_look_offer(thread("yes please", reply(body=f"{SUMMARY} {offer}", suggestion="")))


@pytest.mark.parametrize("offer", [
    "Want me to search the web for newer work?", "Should I look it up?", "I can look online if you like.", "Want me to search for examples?", "Should I google that?", "Want me to find some reviews online?",
])
def test_an_offer_to_search_needs_no_link(offer):
    assert ao.accepted_look_offer(thread("yes please", reply(body="That is all I remember about it.", suggestion=offer)))


@pytest.mark.parametrize("offer", [
    "I can't open the page right now.", "I couldn't open that link.", "I cannot open it from here.", "Want me to open a pull request?", "Should I open that PR?", "Want me to put it on your Google Calendar?",
    "Should I search your notes?", "Want me to search for it in your code?", "Should I look through your files?", "Want me to quiz you on it?", "Does that help?", "Should I keep going?",
    "Should I check the source code?", "Do you want to talk about what happened?", "You could open the page yourself.",
])
def test_what_is_not_an_offer_to_look(offer):
    assert not ao.accepted_look_offer(thread("yes please", reply(suggestion=offer)))
    assert not ao.accepted_look_offer(thread("yes please", reply(body=f"{SUMMARY} {offer}", suggestion="")))


def test_curly_apostrophes_do_not_turn_a_refusal_into_an_offer():
    assert not ao.accepted_look_offer(thread("yes please", reply(suggestion="I can’t open the page.")))


def test_opening_needs_a_link_in_the_recent_messages():
    bare = reply(body="I remember a page about it but not where.")
    assert not ao.accepted_look_offer(thread("yes please", bare))
    near = [AIMessage(content=f"Here: {LINK}"), HumanMessage(content="hm"), AIMessage(content="ok"), HumanMessage(content="go on")]
    assert ao.accepted_look_offer(near + [bare, HumanMessage(content="yes please")])
    far = [AIMessage(content=f"Here: {LINK}")] + [HumanMessage(content="and"), AIMessage(content="then")] * 3
    assert not ao.accepted_look_offer(far + [bare, HumanMessage(content="yes please")])
    assert ao.accepted_look_offer(thread("yes please", reply(body="", suggestion="Want me to open example.com?")))


def test_only_the_reply_just_before_counts_and_only_near_its_end():
    assert not ao.accepted_look_offer([reply(), HumanMessage(content="hang on"), HumanMessage(content="yes please")])
    # The person's own words are never Sonic's offer.
    assert not ao.accepted_look_offer([AIMessage(content=f"Here: {LINK}"), HumanMessage(content=OFFER), HumanMessage(content="yes please")])
    assert not ao.accepted_look_offer([HumanMessage(content="yes please")])
    assert not ao.accepted_look_offer([reply()])
    assert not ao.accepted_look_offer([])
    early = reply(body=f"{OFFER} Anyway, here is more. {LINK} covers it. That is the gist. It is a long field.", suggestion="")
    assert not ao.accepted_look_offer(thread("yes please", early))


def test_a_reply_that_ended_on_another_question_is_answering_that_question():
    asked = reply(body=f"{SUMMARY} Does that match what you had in mind?")
    assert not ao.accepted_look_offer(thread("yes", asked))
    assert not ao.accepted_look_offer(thread("yes please", asked))
    assert ao.accepted_look_offer(thread("yes, open it", asked))
    both = reply(body=f"{SUMMARY} {OFFER}", suggestion="What is a policy?")
    assert ao.accepted_look_offer(thread("yes", both))


@pytest.mark.parametrize("suggestion", [OFFER, "Open the page and walk me through it", "Can you read that article for me?", "Search the web for newer work"])
def test_the_button_under_the_reply_sends_the_suggestion_itself(suggestion):
    assert ao.accepted_look_offer(thread(suggestion, reply(suggestion=suggestion)))


def test_a_pressed_suggestion_that_is_not_about_looking_is_left_alone():
    for suggestion in ("What are the main kinds?", "Tell me more about the history"):
        assert not ao.accepted_look_offer(thread(suggestion, reply(suggestion=suggestion)))


def test_content_in_blocks_is_read_too():
    blocks = AIMessage(content=[{"type": "text", "text": reply().content}])
    assert ao.accepted_look_offer(thread("yes please", blocks))


# ---- in the router ----------------------------------------------------------------------------------------------------------

def classified(monkeypatch, **flags):
    answer = type("Reply", (), {"content": json.dumps({"needs_conversation": True, "emotional_state": {"valence": "neutral", "intensity": 0.0, "need": "none", "gist": "", "risk": "none"}, **flags})})()
    monkeypatch.setattr(aw.lite_llm, "ainvoke", AsyncMock(return_value=answer))
    monkeypatch.setattr(aw, "safe_emit_event", AsyncMock())
    monkeypatch.setattr(aw, "log_safety_event", lambda *a, **k: None)
    monkeypatch.setattr(aw, "remember_support", lambda *a, **k: None)
    monkeypatch.setattr(aw, "workspace_status", lambda user: {"connected": False})
    monkeypatch.setattr("backend.utils.self_counters.record_turn_counts", lambda *a, **k: None)


def route(messages, **state):
    return asyncio.run(aw.reasoner_node({"username": "casey", "messages": messages, **state}))


def test_the_router_sends_the_yes_to_the_tool_agent_and_counts_why(monkeypatch):
    classified(monkeypatch)
    state = route(thread("yes please"))
    flags = state["reasoner_flags"]
    assert flags["accepted_offer"] and flags["needs_web_search"] and flags["follow_up_intent"] and flags["needs_conversation"] is False
    lt.reset()
    turn = lt.begin()
    plan = aw.build_agent_plan(aw.classify_intent("yes please", state=state), state)
    lt.note_tool_agent("native", False, False, False)
    lt.finish(turn, "ok", "2026-01-01")
    slot = lt.snapshot()["2026-01-01"]
    lt.reset()
    assert plan["agents"] == ["tool_agent", "formatter"]
    assert slot["route_accepted_offer_turns"] == 1 and slot["route_alone_accepted_offer_turns"] == 1
    assert not slot.get("route_web_search_turns"), "counted as the backstop, not as the router reading a web request"


def test_without_an_offer_the_router_is_left_as_it_was(monkeypatch):
    classified(monkeypatch)
    flags = route(thread("yes please", AIMessage(content="Glad that helped.")))["reasoner_flags"]
    assert "accepted_offer" not in flags and not flags.get("needs_web_search") and flags["needs_conversation"] is True


@pytest.mark.parametrize("flag", ["needs_web_search", "needs_github_search", "needs_code_interpreter", "needs_create_pr", "needs_calendar_lookup", "needs_gmail_lookup", "needs_send_email"])
def test_a_turn_the_router_already_sent_somewhere_is_left_alone(monkeypatch, flag):
    classified(monkeypatch, **{flag: True})
    assert "accepted_offer" not in route(thread("yes please"))["reasoner_flags"]


def test_while_a_safety_concern_is_in_force_the_reply_that_handles_it_keeps_the_turn(monkeypatch):
    classified(monkeypatch)
    carried = safety_utils.merge_safety_state(None, "elevated", datetime.now(timezone.utc) - timedelta(minutes=2), {}, "")
    state = route(thread("yes please"), safety_state=carried)
    assert safety_utils.effective_risk(state["safety_state"], datetime.now(timezone.utc)) != safety_utils.RISK_NONE
    assert "accepted_offer" not in state["reasoner_flags"]


def test_a_failed_classification_still_gets_the_yes_to_the_tools(monkeypatch):
    classified(monkeypatch)
    monkeypatch.setattr(aw.lite_llm, "ainvoke", AsyncMock(side_effect=RuntimeError("down")))
    assert route(thread("yes please"))["reasoner_flags"]["accepted_offer"]


def test_the_reason_is_one_the_counters_keep_and_the_health_pages_can_name():
    assert "accepted_offer" in lt.ROUTE_REASONS
    assert lt.tool_agent_reasons({"accepted_offer": True, "needs_web_search": True}) == ["accepted_offer"]
    for page in ("local/src/pages/SonicHealth.tsx", "local/src/pages/SonicHealthHome.tsx"):
        assert re.search(r"\n  accepted_offer: '", open(page, encoding="utf-8").read()), page
