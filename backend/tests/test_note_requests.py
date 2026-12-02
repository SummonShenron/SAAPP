"""Reading in code whether a message asks about the person's own notes (backend/utils/note_requests.py), and what that changes about the turn: it goes to the tool agent, it is not an edit of
their folder, and a request that only points ("make a note of that") saves no memory fact (backend/services/agent_workflow.py build_agent_plan)."""
import pytest
from langchain_core.messages import AIMessage, HumanMessage

from backend.services import agent_workflow as aw
from backend.utils import note_requests as nr
from backend.utils.agent_utils import looks_like_edit_request

# the exchange of 2026-11-30 that started this, and its neighbours
POINTERS = [
    "thats a good idea. can you make a note of that?", "that's a good idea, can you make a note of that?", "can you note that down?", "save that as a note", "jot that down", "add that to memory.md", "save that in my memory file",
    "add that to my notes", "put this in my notes for later", "take notes of this", "ok perfect, write that down please",
]
WITH_CONTENT = ["make a note that I prefer tabs", "make a note: call the shop on friday", "add the ibanez strings to my guitar note", "take a note of the shop hours: nine to five",
                "add the shop hours to memory.md", "put the tuner in my .sonic/memory.md file: korg"]
READS = ["what's in my notes?", "show me my notes", "what did i note about the guitar", "do I have a note about strings", "find my note about the tuner", "what did I jot down about the tuner?", "what's in memory.md?", "show me my memory file"]
NOT_OURS = [
    "add a note to the README", "add a note in the docstring", "update the release notes", "show my progress notes", "add that to my google doc", "note that this breaks on mobile", "i noticed that",
    "fix the notes page component", "log: finished the resume", "add that to the notes.md file", "save that in .sonic please", "add that to src/memory.md", "add that to old_memory.md", "fix the memory leak in app.py", "remember that I prefer dark mode", "what did I note this week?",
    "add that to the meeting notes", "put a note on the calendar event", "write that down in a comment in Chat.tsx", "",
]


@pytest.mark.parametrize("message", POINTERS)
def test_a_request_that_only_points_is_a_save_with_nothing_of_its_own(message):
    assert nr.asks_to_save(message) and nr.asks_about_notes(message) and nr.is_pointer_only(message)


@pytest.mark.parametrize("message", WITH_CONTENT)
def test_a_request_that_says_what_to_note_is_a_save_with_content(message):
    assert nr.asks_to_save(message) and nr.asks_about_notes(message) and not nr.is_pointer_only(message)


@pytest.mark.parametrize("message", READS)
def test_asking_what_is_noted_is_about_notes_and_never_a_pointer(message):
    assert nr.asks_about_notes(message) and not nr.is_pointer_only(message)


@pytest.mark.parametrize("message", NOT_OURS)
def test_notes_that_belong_elsewhere_are_left_alone(message):
    assert not nr.asks_about_notes(message) and not nr.asks_to_save(message) and not nr.is_pointer_only(message)


def test_a_pasted_wall_of_text_that_mentions_notes_is_not_a_request():
    assert not nr.asks_about_notes("make a note of that. " + "words " * 400)


def test_a_note_request_after_coding_work_is_not_an_edit_of_their_folder():
    before = [HumanMessage(content="fix the header colour in Chat.tsx"), AIMessage(content="Here is the diff. Apply it when ready.")]
    for message in ("make a note that I prefer tabs", "add that to my notes", "can you make a note of that?"):
        assert not looks_like_edit_request(before + [HumanMessage(content=message)]), message
    assert looks_like_edit_request(before + [HumanMessage(content="add a note to the README")])                      # their file: still an edit
    assert looks_like_edit_request(before + [HumanMessage(content="add that to the notes.md file")])


def plan(monkeypatch, message, *, username="jack", **flags):
    routed = []
    monkeypatch.setattr(aw.llm_turns, "note_route", lambda reasons: routed.extend(reasons))
    state = {"username": username, "messages": [AIMessage(content="Take the Ibanez to a shop."), HumanMessage(content=message)], "reasoner_flags": flags}
    return aw.build_agent_plan("conversational", state)["agents"], routed


def test_make_a_note_of_that_goes_to_the_tool_agent_and_saves_no_memory(monkeypatch):
    agents, routed = plan(monkeypatch, POINTERS[0], needs_memory_save=True)
    assert agents == ["tool_agent", "formatter"] and routed == ["own_notes"]
    assert "own_notes" in aw.llm_turns.ROUTE_REASONS


def test_a_note_with_something_to_remember_still_saves_it_to_memory_too(monkeypatch):
    agents, routed = plan(monkeypatch, "make a note that I prefer tabs", needs_memory_save=True)
    assert agents == ["memory_save", "tool_agent", "formatter"] and routed == ["own_notes"]


def test_asking_what_is_in_the_notes_goes_to_the_tool_agent_without_any_flag(monkeypatch):
    agents, routed = plan(monkeypatch, "what's in my notes?")
    assert agents == ["tool_agent", "formatter"] and routed == ["own_notes"]


def test_a_guest_and_an_ordinary_message_are_routed_as_before(monkeypatch):
    agents, routed = plan(monkeypatch, POINTERS[0], username="guest", needs_memory_save=True)
    assert agents == ["memory_save", "formatter"] and routed == []
    agents, routed = plan(monkeypatch, "remember that I prefer dark mode", needs_memory_save=True)
    assert agents == ["memory_save", "formatter"] and routed == []
    agents, routed = plan(monkeypatch, "that's a good idea")
    assert agents == ["conversational", "formatter"] and routed == []


def test_a_progress_note_is_still_logged_by_its_own_handler(monkeypatch):
    agents, _ = plan(monkeypatch, "add a note: finished the resume")
    assert agents == ["progress_note", "formatter"]
