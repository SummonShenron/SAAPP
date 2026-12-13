"""Disputing something Sonic said shows the saved items that may be behind it (backend/utils/note_fix.py), through the real chat turn (app.py secure_chat). The graph, the reply model, the note search and the
saved conversation are stand-ins; the endpoint, the stream and the prompt it builds are real. No model, no database. The conversations here are invented."""
import asyncio
import json
import pathlib
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from langchain_core.documents import Document
from langchain_core.messages import AIMessage, HumanMessage

from backend.components import sonic_changelog
from backend.services import steering
from backend.tests.import_app import import_app
from backend.utils import code_outcomes, identity_checks, self_counters
from backend.utils import note_fix as nf
from backend.utils.safety_utils import RISK_ACUTE, merge_safety_state

app_module = import_app()

ROOT = pathlib.Path(__file__).resolve().parents[2]
USER = "note-fix-test@example.com"
KEY = f"{USER}::s1"
GUEST = "guest"
SAID = "Good luck with the lighthouse story. Is the keeper still your narrator?"
DISPUTE = "that's wrong, I was only watching a film about a lighthouse"
REPLY = "You're right, I had that wrong."
NOTE_ID = "65f0c0ffee0000000000000a"
NOTE = "They are writing a story whose narrator is a lighthouse keeper."


def note(note_id=NOTE_ID, text=NOTE, days=3):
    return Document(id=note_id, page_content=text, metadata={"created_at": (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()})


def fact(fact_id, text, active=True):
    return SimpleNamespace(id=fact_id, fact=text, active=active, category="general")


# --- when it runs -------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("message", [
    "that's wrong, I never wrote anything", "That’s not true", "you got that wrong", "where did you get that?", "wait, where'd you get that from", "what makes you think I write?",
    "did you just make that up", "you made that up", "that never happened", "I never told you that", "i'm not actually writing anything", "huh, who told you that", "no, I didn't do that",
])
def test_a_dispute_opens_with_one_of_these(message):
    assert nf.disputes(message)


@pytest.mark.parametrize("message", [
    "", "that's a good point", "you made that so much easier", "no worries, thanks", "i'm not sure what to cook", "how do lighthouses work?",
    "I spent the whole afternoon reading about old harbour towns and their records and then somebody said that's wrong to me",
    "the bus was late again and I got home far later than I had planned on, and that never happened before",
])
def test_an_ordinary_message_is_not_a_dispute(message):
    assert not nf.disputes(message)


# --- what it offers -----------------------------------------------------------------------------------------------------------------

def test_only_items_sharing_real_words_with_the_disputed_reply_are_offered():
    one_word = note("n-one", "Went to a lighthouse on holiday.")
    unrelated = note("n-none", "Prefers oat milk in coffee.")
    nameless = note("", NOTE)          # nothing to delete it by
    picked = nf.pick(SAID, DISPUTE, [one_word, unrelated, nameless, note()], [], USER)
    assert picked == [{"kind": "note", "id": NOTE_ID, "text": NOTE, "when": "about 3 days ago"}]
    assert nf.pick("", DISPUTE, [note()], [], USER) == []


def test_their_own_name_and_filler_words_do_not_count_as_a_link():
    reply = "Robin, you really did say something about today."
    assert nf.pick(reply, DISPUTE, [note("n", "Robin really said something about today.")], [], "robin@example.com") == []
    assert nf.pick("Robin, how is the allotment?", DISPUTE, [note("n", "Robin has an allotment.")], [], "robin@example.com") == []


def test_the_item_that_also_matches_what_they_disputed_comes_first():
    keeper = note("n-keeper", "Their story narrator keeps bees.")
    film = note("n-film", "A story narrator watching a film.")
    assert [i["id"] for i in nf.pick(SAID, DISPUTE, [keeper, film], [], USER)] == ["n-film", "n-keeper"]


def test_saved_memories_are_offered_too_but_not_superseded_ones():
    assert nf.pick(SAID, DISPUTE, [], [fact("f-one-word", "Visited a lighthouse on holiday.")], USER) == []          # alone, so the two-memory limit cannot hide it
    facts = [fact("f-old", "Writing a lighthouse story.", active=False), fact("f-new", "Writing a lighthouse story."), {"id": "f-dict", "fact": "Has a keeper narrator."}]
    picked = nf.pick(SAID, DISPUTE, [], facts, USER)
    assert [(i["kind"], i["id"], i["when"]) for i in picked] == [("fact", "f-new", None), ("fact", "f-dict", None)]


def test_the_list_stays_short():
    notes = [note(f"n{i}") for i in range(6)]
    facts = [fact(f"f{i}", "Writing a lighthouse story narrator keeper.") for i in range(6)]
    assert [i["kind"] for i in nf.pick(SAID, DISPUTE, notes, facts, USER)] == ["note", "note", "note", "fact"]          # four in all, at equal strength notes first
    assert [i["kind"] for i in nf.pick(SAID, DISPUTE, notes, [], USER)] == ["note"] * 3
    assert [i["kind"] for i in nf.pick(SAID, DISPUTE, [], facts, USER)] == ["fact"] * 2


class Store:
    """The note search: records what was asked of it."""

    def __init__(self, docs=(), fail=False):
        self.docs, self.fail, self.searches = list(docs), fail, []

    def similarity_search(self, query, k=4, pre_filter=None):
        if self.fail:
            raise RuntimeError("search is down")
        self.searches.append((query, k, pre_filter))
        return self.docs

    def similarity_search_with_score(self, query, k=4, pre_filter=None):
        return []          # the ordinary recall of the turn finds nothing here

    def _similarity_search_with_score(self, vector, k=4, pre_filter=None):
        return []


HISTORY = [HumanMessage(content="I put something on last night"), AIMessage(content=SAID)]


def test_the_search_is_for_their_own_live_notes_about_what_was_said():
    store = Store([note()])
    assert [i["id"] for i in nf.find(store, USER, HISTORY + [HumanMessage(content=DISPUTE)], DISPUTE, lambda u: [])] == [NOTE_ID]
    (query, k, pre_filter), = store.searches
    assert SAID in query and DISPUTE in query and k == nf.NOTE_POOL
    assert pre_filter == {"username": USER, "stale": {"$ne": True}}


def test_nothing_said_before_means_nothing_searched_and_a_failure_offers_nothing():
    store = Store([note()])
    assert nf.find(store, USER, [HumanMessage(content=DISPUTE)], DISPUTE, lambda u: []) == [] and store.searches == []
    assert nf.find(Store(fail=True), USER, HISTORY, DISPUTE, lambda u: []) == []

    def broken(username):
        raise RuntimeError("facts are down")

    assert nf.find(Store([note()]), USER, HISTORY, DISPUTE, broken) == []


# --- the chat turn ------------------------------------------------------------------------------------------------------------------

class Voice:
    def __init__(self):
        self.prompts = []

    async def astream(self, prompt):
        self.prompts.append(str(prompt))
        yield SimpleNamespace(content=REPLY)


class Graph:
    source_type = "conversational"
    safety_state = None

    async def astream_events(self, state, version, config):
        output = {**state, "relevance_grade": self.source_type, "voice_payload": {"source_type": self.source_type, "data": ""}, "emotional_state": None, "safety_state": self.safety_state, "documents": []}
        yield {"event": "on_chain_end", "data": {"output": output}}


@pytest.fixture()
def world(monkeypatch):
    voice, saved, counts, graph = Voice(), [], {}, Graph()
    store, history, facts = Store([note()]), list(HISTORY), []

    def spawn(coro):
        coro.close()
        done = asyncio.get_running_loop().create_future()
        done.set_result({})
        return done

    def count(turn_counts):
        for key, value in turn_counts.items():
            counts[key] = counts.get(key, 0) + value

    monkeypatch.setenv("USE_DB", "false")
    monkeypatch.setattr(app_module, "load_directory", lambda: {USER: {}})
    monkeypatch.setattr(app_module, "get_accessible_affiliates", lambda username, directory: {"accessible_affiliates": ["HQ"]})
    monkeypatch.setattr(app_module, "get_user_settings_bundle", lambda username: {"rag_mode": "open", "deep_thinking": False, "target_repo": None, "profile": {}})
    monkeypatch.setattr(app_module, "get_stream_llm", lambda *a, **k: voice)
    monkeypatch.setattr(app_module.budget_guard, "current_state", lambda *a, **k: {"level": "ok"})
    monkeypatch.setattr(app_module.budget_guard, "allows", lambda feature, state: feature in ("memory_summaries", "open_loops"))
    monkeypatch.setattr(app_module, "load_session_messages", lambda username, session_id: list(history))
    monkeypatch.setattr(app_module, "sync_session_messages", lambda *a, **k: None)
    monkeypatch.setattr(app_module, "save_conversation_turn", lambda username, session_id, messages: saved.append([(m.type, m.content, dict(m.additional_kwargs)) for m in messages]))
    monkeypatch.setattr(app_module, "embed_text", lambda text: None)
    monkeypatch.setattr(app_module, "load_user_facts", lambda username: list(facts))
    monkeypatch.setattr(app_module, "record_turn_counts", count)
    monkeypatch.setattr(app_module, "spawn_background_task", spawn)
    monkeypatch.setattr(app_module.user_activity, "touch_safely", lambda username: None)
    monkeypatch.setattr(app_module.llm_usage, "flush", lambda: None)
    monkeypatch.setitem(app_module.services, "compiled_workflow", graph)
    monkeypatch.setitem(app_module.services, "user_memory_vector_store", store)
    for key in (KEY, f"{GUEST}::s1"):
        app_module.chat_sessions.pop(key, None)
    yield SimpleNamespace(voice=voice, saved=saved, counts=counts, graph=graph, store=store, history=history, facts=facts)
    for key in (KEY, f"{GUEST}::s1"):
        app_module.chat_sessions.pop(key, None)


def turn(question, user=USER):
    async def go():
        body = app_module.ChatRequest(question=question, affiliate="HQ", session_id="s1")
        response = await app_module.secure_chat(body, SimpleNamespace(headers={}, client=None), {"sub": user})
        events = []
        async for chunk in response.body_iterator:
            events.extend(json.loads(line[6:]) for line in str(chunk).splitlines() if line.startswith("data: "))
        for _ in range(200):
            if not steering.is_running(f"{user}::s1"):
                break
            await asyncio.sleep(0.02)
        errors = [e for e in events if e.get("title") == "Execution error" or e.get("event") == "error"]
        assert not errors, errors
        return events

    return asyncio.run(asyncio.wait_for(go(), 30))


def of(events, name):
    return [e for e in events if e.get("event") == name]


def note_counts(world):
    return {k: v for k, v in world.counts.items() if k.startswith("dispute_card")}


def test_disputing_a_reply_shows_the_note_behind_it_under_the_new_one(world):
    events = turn(DISPUTE)
    card, = of(events, "note_fix")
    assert card["items"] == [{"kind": "note", "id": NOTE_ID, "text": NOTE, "when": "about 3 days ago"}]
    assert events.index(card) > events.index(of(events, "final_generation")[-1])          # under the finished reply
    assert nf.PROMPT_BLOCK in world.voice.prompts[0]                                    # and the reply knows the list is there
    assert note_counts(world) == {"dispute_card_shown": 1}
    assert NOTE not in json.dumps([[marks for _kind, _content, marks in one] for one in world.saved])          # not kept with the chat


def test_a_saved_memory_can_be_the_thing_offered(world):
    world.store.docs = []
    world.facts.append(fact("f-1", "Is writing a lighthouse story."))
    assert [(i["kind"], i["id"]) for i in of(turn(DISPUTE), "note_fix")[0]["items"]] == [("fact", "f-1")]


def test_when_nothing_saved_looks_like_the_source_there_is_no_card(world):
    world.store.docs = [note("n-x", "Prefers oat milk in coffee.")]
    events = turn(DISPUTE)
    assert of(events, "note_fix") == [] and nf.PROMPT_BLOCK not in world.voice.prompts[0]
    assert note_counts(world) == {"dispute_card_empty": 1}


def nothing_happened(world, events):
    assert of(events, "note_fix") == [] and world.store.searches == [] and note_counts(world) == {}
    assert all(nf.PROMPT_BLOCK not in p for p in world.voice.prompts)


def test_an_ordinary_message_searches_for_nothing(world):
    nothing_happened(world, turn("tell me more about lighthouses"))


def test_a_guest_is_never_offered_saved_items(world, monkeypatch):
    monkeypatch.setattr(app_module, "load_directory", lambda: {GUEST: {}})
    nothing_happened(world, turn(DISPUTE, GUEST))


def test_a_guest_can_chat(world, monkeypatch):
    # Every ordinary guest message failed from 2026-11-14 to 2026-12-13: a value set only for signed-in people was read for everyone.
    monkeypatch.setattr(app_module, "load_directory", lambda: {GUEST: {}})
    events = turn("tell me about lighthouses", GUEST)          # turn() fails on an execution error
    assert of(events, "final_generation")[-1]["text"] == REPLY


def test_a_correction_about_coding_work_is_not_about_saved_notes(world):
    world.history[-1] = AIMessage(content=SAID, additional_kwargs={code_outcomes.CODE_MARK: True})
    nothing_happened(world, turn(DISPUTE))


def test_a_turn_that_is_not_conversation_is_left_alone(world):
    world.graph.source_type = "web"
    nothing_happened(world, turn(DISPUTE))


def test_nothing_is_offered_in_a_safety_moment(world):
    world.graph.safety_state = merge_safety_state(None, RISK_ACUTE, datetime.now(timezone.utc))
    nothing_happened(world, turn(DISPUTE))


# --- the two ends ----------------------------------------------------------------------------------------------------------------------

def test_saying_they_can_delete_it_below_is_not_taken_for_sonic_claiming_to(world):
    assert identity_checks.memory_removal_issue("I had that wrong. You can delete that note below.") is None
    assert identity_checks.memory_removal_issue("I had that wrong. I've deleted that note.") == identity_checks.REMOVES_MEMORY


def test_the_counters_the_changelog_and_the_page_know_about_it():
    assert {"dispute_card_shown", "dispute_card_empty"} <= self_counters.KEYS
    entry = next(e for e in sonic_changelog.CHANGELOG if e["id"] == "note_fix_from_chat")
    assert entry["line"].startswith("When you tell me") and len(entry["line"]) <= 260
    chat = (ROOT / "local" / "src" / "pages" / "Chat.tsx").read_text(encoding="utf-8")
    assert f"payload.event === '{nf.event_payload([])['event']}'" in chat and "<NoteFixCard items={msg.noteFix} />" in chat
