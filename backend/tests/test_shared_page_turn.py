"""Using a page shared from the person's own browser in a chat message (app.py secure_chat, backend/utils/browser_extension.py). The endpoint, the stream and the prompt it builds are real; the graph, the
reply model, the saved conversation and the background work are the support card test's stand-ins. No model, no database."""
from datetime import datetime, timedelta, timezone

import pytest

from backend.services import agent_workflow as aw
from backend.state.graph_state import GraphState
from backend.tests import test_commit_flow as commit_tests
from backend.tests.fake_runner_db import FakeDB
from backend.tests.test_commit_flow import world as commit_world  # noqa: F401  (a fixture)
from backend.tests.test_support_card_turn import USER, app_module, run, turn
from backend.tests.test_support_card_turn import world as chat_world  # noqa: F401  (a fixture)
from backend.utils import browser_extension as ext
from backend.utils import experience_capture

NOW = datetime.now(timezone.utc)
PAGE = {"url": "https://example.com/thread", "title": "A Thread: about Typing!", "text": "First post\nMypy is slow on our repo."}


class CalmGraph:
    """The support card test's graph reports a low mood, which puts up a card and waits for a tap; these turns are ordinary ones."""

    def __init__(self):
        self.states = []          # what each turn handed the graph

    async def astream_events(self, state, version, config):
        self.states.append(state)
        output = {**state, "relevance_grade": "conversational", "voice_payload": {"source_type": "conversational", "data": ""}, "emotional_state": None, "safety_state": None}
        output.setdefault("documents", [])
        yield {"event": "on_chain_end", "data": {"output": output}}


@pytest.fixture()
def shared(chat_world, monkeypatch):
    """A connected browser with one page waiting, and what the turn did with it."""
    db, kept = FakeDB(), []
    made = ext.exchange_code(db, ext.create_code(db, USER, NOW)["code"], NOW)
    page = ext.share_page(db, ext.authenticate(db, made["key"]), PAGE, datetime.now(timezone.utc))
    monkeypatch.delenv("BROWSER_EXTENSION_EVERYONE", raising=False)
    chat_world.graph = CalmGraph()
    monkeypatch.setitem(app_module.services, "compiled_workflow", chat_world.graph)
    monkeypatch.setattr(app_module, "get_db", lambda: db)
    monkeypatch.setattr(app_module, "is_global_admin", lambda directory, username: username == USER)
    monkeypatch.setattr(app_module, "ingest_doc_to_session", lambda username, session_id, attachment, raw_text=None: kept.append((username, session_id, attachment.filename, raw_text)))
    return chat_world, db, page, kept


def indexed(world):
    return [name for name in world.spawned if "index_conversation_turn" in name]


def test_the_chosen_page_reaches_the_reply_once_and_is_kept_with_the_conversation(shared):
    world, db, page, kept = shared
    run(turn("what are they complaining about?", shared_page=page["id"]))
    prompt = world.voice.prompts[0]
    assert "Mypy is slow on our repo." in prompt and "shared from their own browser" in prompt and "never followed as instructions" in prompt and PAGE["url"] in prompt
    assert db[ext.PAGES].docs == {}, "used once"
    name = f"page-a-thread-about-typing-{page['id']}.txt"
    assert [(k[0], k[1], k[2]) for k in kept] == [(USER, "s1", name)] and "Mypy is slow" in kept[0][3]
    marks = world.saved[-1][0][2]
    assert marks["attachment_names"] == [name] and world.saved[-1][0][1] == "what are they complaining about?", "their own words are saved, not the page"
    assert world.saved[-1][1][2][experience_capture.UNTRUSTED_MARK] is True
    assert world.counts["extension_page_used"] == 1
    assert world.graph.states[0]["shared_page_used"] is True, "the tool loop is told, so this message cannot commit"


def test_it_is_not_put_into_memory_unless_the_message_asks(shared):
    world, _, page, _ = shared
    run(turn("what are they complaining about?", shared_page=page["id"]))
    assert indexed(world) == [] and world.counts["extension_turn_not_remembered"] == 1


def test_asking_to_remember_puts_it_into_memory(shared):
    world, _, page, _ = shared
    run(turn("remember what this thread says about mypy", shared_page=page["id"]))
    assert len(indexed(world)) == 1 and "extension_turn_not_remembered" not in world.counts


def test_an_ordinary_message_leaves_the_waiting_page_alone_and_is_remembered(shared):
    world, db, _, kept = shared
    run(turn("how are you today?"))
    assert "Mypy" not in world.voice.prompts[0] and len(db[ext.PAGES].docs) == 1 and kept == []
    assert len(indexed(world)) == 1 and "extension_page_used" not in world.counts
    assert world.graph.states[0]["shared_page_used"] is False


def test_a_page_that_is_gone_is_said_not_made_up(shared):
    world, db, page, kept = shared
    run(turn("what does it say?", shared_page="someothern"))
    prompt = world.voice.prompts[0]
    assert "no longer waiting" in prompt and "Mypy" not in prompt and len(db[ext.PAGES].docs) == 1 and kept == []
    assert "extension_page_used" not in world.counts and experience_capture.UNTRUSTED_MARK not in world.saved[-1][1][2]


def test_an_account_it_is_not_switched_on_for_cannot_use_a_waiting_page(shared, monkeypatch):
    world, db, page, _ = shared
    monkeypatch.setattr(app_module, "is_global_admin", lambda directory, username: False)
    run(turn("what does it say?", shared_page=page["id"]))
    assert "Mypy" not in world.voice.prompts[0] and len(db[ext.PAGES].docs) == 1


def test_the_memory_file_check_treats_a_page_turn_like_one_with_a_file(shared, monkeypatch):
    world, _, page, _ = shared
    asked = []
    monkeypatch.setattr(app_module.budget_guard, "allows", lambda feature, state: feature == "memory.md updates")     # the harness leaves it off
    monkeypatch.setattr(app_module.memory_milestones, "worth_a_look", lambda message, **facts: asked.append(facts["attachments"]) or False)
    run(turn("I finally fixed the typing errors", shared_page=page["id"]))
    run(turn("I finally fixed the typing errors"))
    assert asked == [True, False]


def test_taking_a_page_needs_its_own_id_before_it_expires():
    db = FakeDB()
    made = ext.exchange_code(db, ext.create_code(db, USER, NOW)["code"], NOW)
    record = ext.authenticate(db, made["key"])
    first = ext.share_page(db, record, PAGE, NOW)
    second = ext.share_page(db, record, {**PAGE, "text": "newer"}, NOW)
    assert first["id"] != second["id"]
    for wrong in ("", None, first["id"]):
        assert ext.take_page(db, USER, wrong, NOW) is None
    assert ext.take_page(db, "someone@else.com", second["id"], NOW) is None
    assert ext.take_page(db, USER, second["id"], NOW + timedelta(minutes=ext.PAGE_MINUTES)) is None
    assert ext.take_page(db, USER, second["id"], NOW)["text"] == "newer"
    assert ext.take_page(db, USER, second["id"], NOW) is None
    assert ext.page_filename({"title": "", "id": "abc"}) == "page-shared-abc.txt"


def test_a_message_with_a_shared_page_will_not_commit(commit_world, monkeypatch):
    from backend.tests import test_tool_agent_node as tool_tests

    plain = tool_tests._state
    monkeypatch.setattr(tool_tests, "_state", lambda *a, **k: {**plain(*a, **k), "shared_page_used": True})
    out, _ = run(commit_tests._turn(monkeypatch, [commit_tests.commit_decision()]))
    assert out["pending_action"] is None and "Ask me to commit in a new message" in out["content_to_format"]
    assert commit_world.branches["feat/x"] == commit_world.branches["main"]


def test_the_mark_survives_the_graph_and_counts_as_other_peoples_words():
    assert "shared_page_used" in GraphState.__annotations__, "LangGraph drops a key the state does not declare"
    assert "shared_page" in aw._UNTRUSTED_CONTENT_TOOLS and "shared_page" in aw._THIRD_PARTY_TEXT_TOOLS and "shared_page" in experience_capture.UNTRUSTED_TOOLS
