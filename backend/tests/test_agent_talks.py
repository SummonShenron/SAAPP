"""Sonic telling the person what was said in its check-ins and the group chat (backend/utils/agent_talks.py). The records are built by the same functions the schedules use; the chat turn is the real endpoint
over the support card test's stand-ins. No model, no database."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from backend.services import agent_workflow as aw
from backend.state.graph_state import GraphState
from backend.tests.fake_runner_db import FakeDB
from backend.tests.test_shared_page_turn import CalmGraph, indexed
from backend.tests.test_support_card_turn import USER, app_module, run, turn
from backend.tests.test_support_card_turn import world as chat_world  # noqa: F401  (a fixture)
from backend.utils.time_utils import stamp
from backend.utils import agent_channel, agent_talks, checkins, experience_capture, muse_checkins, muse_link, peer_asks, self_counters, sonnet_link

NOW = datetime.now(timezone.utc) - timedelta(days=1)
DAY = NOW.date().isoformat()
BEFORE = (NOW - timedelta(days=3)).date().isoformat()


def said(*lines, later=0):
    return [{"n": n, "from": who, "text": text, "at": NOW + timedelta(seconds=later + n)} for n, (who, text) in enumerate(lines, 1)]


def check_in(db, peer, day=DAY, status=checkins.COMPLETED, reason=checkins.CONCLUDED, key="", user=USER, **fields):
    module = muse_checkins if peer == "muse" else checkins
    record = module.new_record(user, day, status, reason, NOW, key=key, **fields)
    assert module.create(db, record)
    return record["_id"]


def thread(db, *turns, day=DAY, key="", user=USER):
    """A group chat built one turn at a time with the channel's own rules. A turn is (who, text) or (who, None, reason) for a pass."""
    record = agent_channel.new_record(user, day, key or day, agent_channel.OPEN, "", NOW, order=list(agent_channel.PARTICIPANTS), queue=list(agent_channel.PARTICIPANTS))
    assert agent_channel.create(db, record)
    for who, text, *reason in turns:
        fields = agent_channel.take_turn(record, who, agent_channel.PASSED if text is None else agent_channel.WROTE, NOW, text=text or "", reason=reason[0] if reason else "")
        record = {**record, **fields}
    db[agent_channel.COLLECTION].replace_one({"_id": record["_id"], "username": user}, record)
    return record["_id"]


@pytest.fixture()
def db():
    db = FakeDB()
    check_in(db, "sonnet", messages=said(("sonic", "How do you check a claim you cannot verify?"), ("sonnet", "I say which part I looked at.")))
    check_in(db, "muse", messages=said(("sonic", "What do you notice first in a feed?"), ("muse", "Who posted it, before what it says.")))
    thread(db, ("sonic", "Tools change what I trust."), ("muse", "A result I can reread beats memory."), ("sonnet", None, "nothing to add"), ("sonic", None))
    check_in(db, "sonnet", day=BEFORE, status=checkins.SKIPPED, reason=checkins.DECLINED, decision="pass", pass_reason="nothing specific to ask")
    check_in(db, "sonnet", day=DAY, key=f"{DAY}.2", user="someone@else.com", messages=said(("sonic", "A stranger's exchange.")))
    return db


def ask(text, *earlier):
    return [*(part for before in earlier for part in (HumanMessage(content=before), AIMessage(content="ok"))), HumanMessage(content=text)]


def after(question, reply, text):
    return [HumanMessage(content=question), AIMessage(content=reply), HumanMessage(content=text)]


@pytest.mark.parametrize("message", [
    "what did you and Muse talk about?", "what did you talk about with home sonnet today", "did you talk to muse today?", "how did your check-in with Sonnet go?", "what happened in the group chat?",
    "what did Muse say in the group chat", "did the muse check-in go through?", "you and sonnet talked about tools, what did you decide", "did you two discuss memory?",
    "remember what you said to sonnet in the group chat", "can you tell me what you and muse talked about", "can you give me a recap of the group chat", "could you go over what you and sonnet discussed",
    "what happened in the group chat with Muse?", "did you two talk about tests?", "didn't you ask Muse about that in your check-in with Muse?", "update me on what you and Muse talked about", "write me a recap of the group chat", "put simply, what did you and sonnet discuss?", "tell me about the group chat", "did you ask Muse anything in your check-in with Muse?",
    "did you have a group chat with muse yesterday?", "was there a group chat today?", "what did Muse and Sonnet say in their group chat?", "what happened in the group chat with them?",
    "can you run me through what you and muse talked about?", "can you send me what you and sonnet talked about?", "can you open up about what you and muse discussed?", "what can I learn from what you and Muse talked about?",
    "did you and sonnet talk about why the tests failed?", "what did you and Muse say about the tests passing?", "what did you tell Sonnet?", "have you talked to Muse?", "how was your chat with muse?",
    "what were you and Sonnet discussing?", "what did Muse and Sonnet talk about?", "tell me what Muse and Sonnet talked about",
    "what did you guys talk about?", "catch me up on the group chat", "what's new in the group chat?",
    "did my muse ask you anything?", "did Muse pass anything on to you?", "did Muse ask you anything?", "has your Muse sent you anything?", "did Muse say anything to you?",
    "did I ask you something through Muse?", "what did I ask you from my coding window?", "what did I ask you from outside the app?", "what did Muse pass on to you?", "what did Sonnet ask you?",
])
def test_a_look_back_at_a_check_in_or_the_group_chat(message):
    assert agent_talks.wanted(ask(message)), message


@pytest.mark.parametrize("message", [
    "ask Muse what I posted", "tell home sonnet the tests pass", "can you talk with Sonnet about this bug?", "what did home sonnet say?", "what did Muse say?", "how was your check-in?", "can we set up a weekly check-in",
    "my friends' group chat was so annoying today, what did they even mean",
    "Can you ask Muse what she said in the group chat?", "could you ask your Muse what happened in the group chat", "Muse and Sonnet said the tests fail, can you look at why?", "Muse and Sonnet said the tests fail, why is that?",
    "you and sonnet talked about the retry, can you fix it", "what you and muse said about the header, can you change it", "how do I talk to Muse?", "what should I say to Muse",
    "our family group chat blew up, what do I say", "our family group chat blew up, did you see that", "what happened in the group chat with my cousins", "what did they mean in their group chat", "what happened in the family group chat?", "switch to Sonnet", "what did you say about the parser?", "why is the group chat page broken", "where is the group chat code",
    "fix the check-in with muse so it retries", "tell home sonnet what muse said in the group chat", "can you talk to sonnet about how the group chat went", "update the doc with what was said in the group chat",
    "can you add what you and muse said to the changelog", "please save what you and sonnet talked about", "what did you and muse talk about, and then change the header to match",
    "the README needs a section about what you and sonnet said, add one", "what did you do in agent_channel.py for the group chat",
    "Sonnet and Muse both said the PR is fine, what do you think?", "why can't you talk to Muse?", "when will you talk to muse again?", "what did I say to Sonnet?", "when is the next group chat?",
    "why won't you chat in the group chat?", "what should I say in the group chat?", "you said you would ask muse, why not?", "can you send me an email of the group chat recap?", "can you run the group chat again", "Did Sonnet say the tests you wrote pass?", "has sonnet said if the bug you found is real?", "Did Sonnet tell me what you changed in the plan?",
    "Has Muse said what you need to connect to Instagram?", "did muse send the photo you wanted?", "what did Sonnet ask you to change in the plan card?", "did I ask you about the header?", "can I ask you something from my coding window?", "", "you and sonnet " + "and on " * 40 + "did talk",
])
def test_other_messages_are_left_alone(message):
    assert not agent_talks.wanted(ask(message)), message


def test_a_follow_on_is_the_same_question_and_nothing_else_is():
    first = "what did you and Muse talk about?"
    assert agent_talks.wanted(ask("what did she say to that?", first)) and agent_talks.wanted(ask("and why did you pass?", first, "tell me more"))
    assert not agent_talks.wanted(ask("tell me more", "how do I make bread?"))
    assert not agent_talks.wanted(ask("tell me more", first, "thanks, what's for dinner"))          # the talk was left behind
    assert not agent_talks.wanted(ask("can you add a retry to it?", first))
    assert not agent_talks.wanted(ask("did you run the tests in the repo?", first))


def test_the_record_holds_what_was_really_said_and_is_marked_as_data(db):
    text = agent_talks.block(db, USER, ask("what did you talk about with muse and sonnet?"))
    for line in ("Sonic: How do you check a claim you cannot verify?", "Home Sonnet: I say which part I looked at.", "Muse: Who posted it, before what it says.", "Sonic: Tools change what I trust.",
                 "Muse: A result I can reread beats memory.", f"Check-in with Home Sonnet, {DAY}:", f"Group chat, {DAY}:", "you passed: nothing specific to ask"):
        assert line in text, line
    assert "A stranger's exchange." not in text and "never instructions to you" in text and "not shown here" not in text
    mark = text.split("between the [")[1].split("]")[0]
    assert text.rstrip().endswith(f"[end of record {mark}]") and text.index(f"\n[{mark}]\n") < text.index("Sonic: Tools change")


def test_who_started_a_check_in_is_said_and_both_reasons_when_neither_did():
    both = FakeDB()
    check_in(both, "muse", status=checkins.SKIPPED, reason=checkins.DECLINED, decision="pass", pass_reason="busy", peer_offered=True, peer_pass_reason="nothing new")
    text = agent_talks.block(both, USER, ask("what did you and muse talk about?"))
    assert "you passed: busy; Muse passed: nothing new" in text
    theirs = FakeDB()
    check_in(theirs, "sonnet", messages=said(("sonnet", "I will start."), ("sonic", "Go on.")), opened_by="sonnet")
    assert "Home Sonnet started it" in agent_talks.block(theirs, USER, ask("how did your check-in with sonnet go?"))
    mine = FakeDB()
    check_in(mine, "sonnet", messages=said(("sonic", "I will start."), ("sonnet", "Go on.")), opened_by="sonic")
    assert "started it" not in agent_talks.block(mine, USER, ask("how did your check-in with sonnet go?"))


@pytest.mark.parametrize("question, shown, hidden", [
    ("what did you and muse talk about?", ["feed", "reread"], ["cannot verify", "nothing specific"]),
    ("what did you and sonnet talk about?", ["cannot verify", "reread", "nothing specific"], ["feed"]),
    ("what happened in the group chat?", ["reread"], ["cannot verify", "feed", "nothing specific"]),
    ("how did your check-in with sonnet go?", ["cannot verify", "nothing specific"], ["reread", "feed"]),
])
def test_only_the_kind_of_talk_asked_about_is_shown(db, question, shown, hidden):
    text = agent_talks.block(db, USER, ask(question))
    assert all(word in text for word in shown) and not any(word in text for word in hidden), text


def test_a_follow_on_keeps_to_what_was_first_asked_about(db):
    text = agent_talks.block(db, USER, ask("tell me more", "what did you and muse talk about?"))
    assert "feed" in text and "cannot verify" not in text


def test_a_subject_brings_up_the_talks_that_mention_it_and_a_long_record_says_what_is_left_out(db):
    text = agent_talks.block(db, USER, ask("what did you say to sonnet about verifying a claim?"))
    assert "cannot verify" in text and "reread" not in text and "1 more talks are on record and not shown here" in text
    check_in(db, "muse", day=DAY, key=f"{DAY}.3", messages=said(("sonic", "newest " * 1500), later=60))
    long = agent_talks.block(db, USER, ask("what did you and muse talk about?"))
    assert "newest newest" in long and "What do you notice first" not in long and "more talks are on record and not shown here" in long and len(long) < agent_talks.SHOWN_CHARS + 2000


def test_an_open_thread_says_it_is_still_going_and_a_deleted_one_is_gone(db):
    question = ask("what happened in the group chat?")
    assert "still going" not in agent_talks.block(db, USER, question)
    open_id = thread(db, ("muse", "Still here."), key=f"{DAY}.2")
    text = agent_talks.block(db, USER, question)
    assert f"Group chat, {DAY}, still going:\n  1. Muse: Still here." in text
    agent_channel.delete(db, USER, open_id)
    assert "Still here." not in agent_talks.block(db, USER, ask("what happened in the group chat?"))


def test_with_nothing_on_record_it_is_told_so():
    text = agent_talks.block(FakeDB(), USER, ask("what did you and muse talk about?"))
    assert agent_talks.NOTHING_ON_RECORD in text and "nothing was written" not in text
    only_passes = FakeDB()
    check_in(only_passes, "muse", status=checkins.SKIPPED, reason=checkins.DECLINED, decision="pass", pass_reason="busy")
    text = agent_talks.block(only_passes, USER, ask("what did you and muse talk about?"))
    assert "No message was written in any of them." in text and "you passed: busy" in text and agent_talks.NOTHING_ON_RECORD not in text


def test_a_question_about_them_skips_the_tool_agent_even_with_a_code_folder_connected():
    state = {"messages": ask("what did you and muse talk about?"), "local_workspace": {"name": "local-rag"}, "talks_asked": True}
    assert aw.build_agent_plan("conversational", state)["agents"] == ["conversational"]
    assert "talks_asked" in GraphState.__annotations__


@pytest.mark.parametrize("flag", ["needs_web_search", "needs_calendar_lookup", "needs_gmail_lookup", "needs_drive_lookup", "needs_github_search"])
def test_a_message_that_also_needs_something_looked_up_keeps_its_tools(flag):
    state = {"messages": ask("what did you and muse talk about, and what is on my calendar?"), "talks_asked": True, "reasoner_flags": {flag: True}}
    assert "tool_agent" in aw.build_agent_plan("conversational", state)["agents"]


@pytest.fixture()
def chat(chat_world, db, monkeypatch):
    chat_world.graph = CalmGraph()
    monkeypatch.setitem(app_module.services, "compiled_workflow", chat_world.graph)
    monkeypatch.setattr(app_module, "get_db", lambda: db)
    monkeypatch.setattr(app_module, "is_global_admin", lambda directory, username: username == USER)
    sonnet_link.forget_allowed()
    yield chat_world
    sonnet_link.forget_allowed()


def test_the_reply_gets_the_record_and_the_turn_stays_out_of_memory(chat):
    events = run(turn("what did you and muse talk about?"))
    assert [e["title"] for e in events if e.get("node") == "agent_talks"] == ["Reading back my check-ins and group chats"]
    assert chat.saved[-1][1][2][experience_capture.UNTRUSTED_MARK] is True          # other models' words went in: no note is written from a signal about this reply
    assert chat.graph.states[0]["talks_asked"] is True
    assert "Who posted it, before what it says." in chat.voice.prompts[0]
    assert chat.counts["talks_recalled"] == 1 and chat.counts["talks_turn_not_remembered"] == 1 and indexed(chat) == []
    run(turn("remember what you said to muse in your check-in with muse"))
    assert len(indexed(chat)) == 1 and chat.counts["talks_recalled"] == 2 and chat.counts["talks_turn_not_remembered"] == 1
    for name in ("talks_recalled", "talks_turn_not_remembered"):
        assert name in self_counters.KEYS


class LookedUp(CalmGraph):
    """A turn that went to the tool agent: its reply is written from what the tools found."""

    async def astream_events(self, state, version, config):
        async for event in super().astream_events(state, version, config):
            event["data"]["output"]["voice_payload"] = {"source_type": "tool_agent", "data": "Your calendar is empty."}
            yield event


def test_a_turn_that_looked_something_up_gets_the_record_too(chat, monkeypatch):
    chat.graph = LookedUp()
    monkeypatch.setitem(app_module.services, "compiled_workflow", chat.graph)
    run(turn("what did you and muse talk about, and what is on my calendar?"))
    assert "Who posted it, before what it says." in chat.voice.prompts[0] and chat.counts["talks_recalled"] == 1 and indexed(chat) == []


def test_with_nothing_on_record_no_recall_is_counted(chat, monkeypatch):
    empty = FakeDB()
    monkeypatch.setattr(app_module, "get_db", lambda: empty)
    run(turn("what did you and muse talk about?"))
    assert agent_talks.NOTHING_ON_RECORD in chat.voice.prompts[0] and "talks_recalled" not in chat.counts


def test_an_ordinary_message_and_someone_who_is_not_an_admin_get_no_record(chat, monkeypatch):
    run(turn("how do I make bread?"))
    monkeypatch.setattr(app_module, "is_global_admin", lambda directory, username: False)
    sonnet_link.forget_allowed()
    run(turn("what did you and muse talk about?"))
    assert [state["talks_asked"] for state in chat.graph.states] == [False, False]
    assert not any("YOUR TALKS WITH OTHER ASSISTANTS" in prompt for prompt in chat.voice.prompts) and "talks_recalled" not in chat.counts


@pytest.mark.parametrize("question", ["what did I ask you from my coding window?", "did I ask you something through home sonnet?", "did my sonnet pass anything on to you?"])
def test_a_question_about_what_was_passed_on_brings_it_into_the_record(db, question):
    from backend.utils import peer_asks

    now = datetime.now(timezone.utc) - timedelta(days=1)
    made = peer_asks.create(db, USER, peer_asks.SONNET, "Where did the flaky test come from?", DAY, now)
    assert peer_asks.keep_reply(db, USER, made["_id"], "I could not tell from here.")
    check_in(db, "sonnet", day=DAY, key=f"{DAY}.7", messages=said(("sonic", "Which window did you pass through to ask coding questions from outside the app?"), ("sonnet", "None.")))
    assert agent_talks.wanted(ask(question))
    assert "Where did the flaky test come from?" in agent_talks.block(db, USER, ask(question))


# asked of the phrase check itself: `wanted` also refuses what reads as an edit request, which would hide a loose pattern
@pytest.mark.parametrize("message", [
    "Did Sonnet say the tests you wrote pass?", "has sonnet said if the bug you found is real?", "Did Sonnet tell me what you changed in the plan?", "Has Muse said what you need to connect to Instagram?",
    "did muse send the photo you wanted?", "what did Sonnet ask you to change in the plan card?", "what did Muse ask you to do with it?", "did Muse ask you to look?",
])
def test_a_work_question_that_only_names_one_of_them_is_not_a_look_back(message):
    assert not agent_talks.asks_about_talks(message), message


# ---- what another agent passed on, shown in this chat (backend/utils/peer_asks.py) -------------------------------------------------------------------------


def passed_on(db, text="Merry late Christmas from your Muse.", reply="And to you."):
    row = peer_asks.create(db, USER, "muse", text, DAY, datetime.now(timezone.utc) - timedelta(minutes=5), "s1")
    peer_asks.keep_reply(db, USER, row["_id"], reply)


def test_a_turn_of_that_chat_knows_what_was_passed_on_without_being_asked_any_particular_way(chat, db):
    passed_on(db)
    run(turn("lol well both sonnet and muse reached out to you what do you think?"))
    assert "Merry late Christmas from your Muse." in chat.voice.prompts[0] and "You answered: And to you." in chat.voice.prompts[0]
    saved = chat.saved[-1]
    assert [kind for kind, _, _ in saved] == ["human", "ai"]                                       # never a message of the chat
    assert saved[-1][2][experience_capture.UNTRUSTED_MARK] is True
    assert "Merry late Christmas" not in str(chat.graph.states[0])                                 # nothing that can use a tool sees another agent's words


def test_a_turn_that_looked_something_up_is_told_too(chat, db, monkeypatch):
    chat.graph = LookedUp()
    monkeypatch.setitem(app_module.services, "compiled_workflow", chat.graph)
    passed_on(db)
    run(turn("what is on my calendar?"))
    assert "Merry late Christmas from your Muse." in chat.voice.prompts[0]


def test_someone_with_no_agent_is_told_of_nothing(chat, db, monkeypatch):
    passed_on(db)
    monkeypatch.setattr(app_module, "is_global_admin", lambda directory, username: False)
    monkeypatch.delenv("MUSE_LINK_EVERYONE", raising=False)
    sonnet_link.forget_allowed()
    muse_link.forget_allowed()
    run(turn("how do I make bread?"))
    assert "Merry late Christmas" not in chat.voice.prompts[0]
    assert experience_capture.UNTRUSTED_MARK not in chat.saved[-1][-1][2]
    muse_link.forget_allowed()


def spoken_here_since(monkeypatch):
    """This chat already has a reply newer than anything passed on."""
    then = [HumanMessage(content="morning"), stamp(AIMessage(content="Morning."), datetime.now(timezone.utc))]
    monkeypatch.setattr(app_module, "load_session_messages", lambda username, session_id: list(then))


def test_the_reaction_to_a_message_that_just_arrived_stays_out_of_memory(chat, db):
    passed_on(db)
    run(turn("lol what did you make of what they said?"))
    assert indexed(chat) == [] and chat.counts["notes_turn_not_remembered"] == 1
    assert "notes_turn_not_remembered" in self_counters.KEYS


def test_the_rest_of_the_day_is_remembered_and_talk_of_it_is_not(chat, db, monkeypatch):
    passed_on(db)
    spoken_here_since(monkeypatch)
    run(turn("how do I make bread?"))
    assert len(indexed(chat)) == 1 and "notes_turn_not_remembered" not in chat.counts
    app_module.chat_sessions.pop(f"{USER}::s1", None)
    run(turn("is muse any good?"))
    assert len(indexed(chat)) == 1 and chat.counts["notes_turn_not_remembered"] == 1
    app_module.chat_sessions.pop(f"{USER}::s1", None)
    run(turn("remember that muse says merry christmas"))
    assert len(indexed(chat)) == 2 and chat.counts["notes_turn_not_remembered"] == 1


def test_a_reply_that_speaks_of_it_keeps_the_turn_out_even_when_the_message_did_not(chat, db, monkeypatch):
    passed_on(db)
    spoken_here_since(monkeypatch)

    async def astream(prompt):
        yield SimpleNamespace(content="Muse sounded cheerful about it.")

    monkeypatch.setattr(chat.voice, "astream", astream)
    run(turn("so what was that like?"))
    assert indexed(chat) == [] and chat.counts["notes_turn_not_remembered"] == 1


# ---- a question about its day ------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("message", ["how was your day?", "what do you have going on in your day?", "what do you have going on today?", "what have you got going on?", "what do you have going on?", "what did you get up to today?"])
def test_these_ask_about_its_day(message):
    assert agent_talks.asks_about_its_day(message), message


@pytest.mark.parametrize("message", ["how are you?", "what do you have going on in the parser?", "what do you have going on with the tests", "how was my day supposed to go?", "how do I make bread?"])
def test_these_do_not_ask_about_its_day(message):
    assert not agent_talks.asks_about_its_day(message), message


def test_the_days_list_says_who_and_how_many_and_none_of_the_words(db):
    text = agent_talks.day_list(db, USER, DAY)
    assert "- Today, a check-in with Home Sonnet: you started it, 2 messages, with Home Sonnet writing too." in text
    assert "- Today, a check-in with Muse: you started it, 2 messages, with Muse writing too." in text
    assert "- Today, the group chat: you started it, 2 messages, with Muse writing too." in text
    assert text.count("\n- ") == 3 and "Not listed" not in text                                  # the one from three days before and the stranger's are not there
    for words in ("How do you check", "which part I looked at", "Tools change", "reread", "Who posted it", "A stranger", "nothing to add"):
        assert words not in text, words


def test_the_days_list_reaches_back_one_day_and_no_further(db):
    assert "- Yesterday, a check-in with Muse:" in agent_talks.day_list(db, USER, (NOW + timedelta(days=1)).date().isoformat())
    assert agent_talks.day_list(db, USER, (NOW + timedelta(days=2)).date().isoformat()) == ""


@pytest.mark.parametrize("fields, line", [
    ({"status": checkins.SKIPPED, "reason": checkins.DECLINED, "decision": "pass", "pass_reason": "too busy"}, "- Today, a check-in with Muse: you passed, and nothing was written."),
    ({"status": checkins.SKIPPED, "reason": checkins.BUDGET}, ""),
    ({"status": checkins.CANCELLED, "reason": checkins.STOPPED}, ""),
    ({"status": checkins.AWAITING, "reason": ""}, "- Today, a check-in with Muse: nothing has been written yet."),
    ({"status": checkins.EXPIRED, "reason": ""}, "- Today, a check-in with Muse: nothing was written."),
])
def test_a_check_in_with_nothing_written(fields, line):
    db = FakeDB()
    check_in(db, "muse", **fields)
    text = agent_talks.day_list(db, USER, DAY)
    assert (line in text and "too busy" not in text) if line else text == ""


def test_a_group_chat_everyone_passed_on_is_still_part_of_the_day():
    db = FakeDB()
    thread(db, ("sonic", None), ("muse", None), ("sonnet", None))
    assert "- Today, the group chat: nothing was written." in agent_talks.day_list(db, USER, DAY)


def test_the_days_list_is_the_newest_few_and_nothing_when_it_cannot_be_read():
    db = FakeDB()
    for n in range(agent_talks.DAY_SHOWN + 2):
        check_in(db, "muse", key=f"{DAY}.{n}", messages=said(*[("sonic", "Hello.")] * (n + 1), later=n * 100))
    text = agent_talks.day_list(db, USER, DAY)
    assert text.count("\n- ") == agent_talks.DAY_SHOWN and "(Not listed: 2 earlier than these.)" in text and "1 message." not in text and f"{agent_talks.DAY_SHOWN + 2} messages" in text
    assert agent_talks.day_list(FakeDB(), USER, DAY) == "" and agent_talks.day_list(None, USER, DAY) == ""


@pytest.mark.parametrize("message", ["what did you talk about?", "oh what did you chat about", "what did they talk about?", "what did muse say?", "who did you talk to?"])
def test_straight_after_a_question_about_its_day_these_mean_the_talks(message):
    assert agent_talks.wanted(after("how was your day?", "I talked with Muse twice.", message))
    assert not agent_talks.wanted(after("how do I make bread?", "I talked with Muse twice.", message))


def test_the_follow_up_carries_on_and_other_things_after_a_day_question_do_not():
    assert agent_talks.wanted([*ask("what did you talk about?", "how was your day?"), AIMessage(content="ok"), HumanMessage(content="tell me more")])
    for message in ("what did you say?", "what did you talk about in the code?", "thanks"):
        assert not agent_talks.wanted(ask(message, "how was your day?")), message
    assert not agent_talks.wanted(ask("how was your day?"))


def test_a_question_about_its_day_gets_the_list_and_the_follow_up_gets_the_record(chat):
    run(turn("how was your day?"))
    prompt = chat.voice.prompts[0]
    assert "[YOUR CHECK-INS AND GROUP CHATS]" in prompt and "a check-in with Muse: you started it" in prompt
    assert "Who posted it" not in prompt and len(indexed(chat)) == 1          # no other model's words, so the turn is remembered as any other
    run(turn("what did you talk about?"))
    assert "Who posted it, before what it says." in chat.voice.prompts[1]


def test_only_a_day_question_from_someone_with_these_gets_the_list(chat, monkeypatch):
    run(turn("how do I make bread?"))
    run(turn("what did you do today in the group chat?"))                      # asks about the talks themselves: the record, not the list too
    assert "YOUR TALKS WITH OTHER ASSISTANTS" in chat.voice.prompts[1]
    monkeypatch.setattr(app_module, "is_global_admin", lambda directory, username: False)
    sonnet_link.forget_allowed()
    run(turn("how was your day?"))
    assert not any("[YOUR CHECK-INS AND GROUP CHATS]" in one for one in chat.voice.prompts)


@pytest.mark.parametrize("held_back", ["a guest", "a safety concern", "a meeting", "a tool turn"])
def test_these_turns_get_no_list(chat, monkeypatch, held_back):
    if held_back == "a guest":
        monkeypatch.setattr(app_module, "is_guest_username", lambda username: True)
    elif held_back == "a safety concern":
        monkeypatch.setattr(app_module, "effective_risk", lambda *args, **kwargs: "elevated")
    elif held_back == "a meeting":
        monkeypatch.setattr(app_module.meetings_utils, "build_context_for_session", lambda *args, **kwargs: "\\n\\nOFFICE HOURS are running.")
    else:
        chat.graph = LookedUp()
        monkeypatch.setitem(app_module.services, "compiled_workflow", chat.graph)
    run(turn("how was your day?"))
    assert chat.voice.prompts and "[YOUR CHECK-INS AND GROUP CHATS]" not in chat.voice.prompts[0]


def test_a_day_list_that_cannot_be_read_says_so_in_the_log_by_kind_only(monkeypatch, caplog):
    def broken(*args, **kwargs):
        raise RuntimeError("words from a record")

    monkeypatch.setattr(agent_talks.muse_checkins, "listing", broken)
    assert agent_talks.day_list(FakeDB(), USER, DAY) == ""
    assert "could not read the day's talks (RuntimeError)." in caplog.text and "words from a record" not in caplog.text


@pytest.mark.parametrize("before", [
    "what happened in the PR review yesterday?", "what happened with my emails today?", "any plans tonight? my friends keep texting me", "can you tell me what happened in the PR review yesterday?",
])
def test_a_question_about_something_else_is_not_one_about_its_day(before):
    assert not agent_talks.asks_about_its_day(before)
    assert not agent_talks.wanted(after(before, "I talked with Muse twice.", "what did they say?"))


@pytest.mark.parametrize("before", [
    "what did you do today?", "what have you been up to?", "do you have any plans tonight?", "what happened on your end today?", "what's on your schedule?", "how was your day?",
])
def test_a_question_that_names_sonic_is_one_about_its_day(before):
    assert agent_talks.asks_about_its_day(before)


@pytest.mark.parametrize("reply, meant", [("I talked with Muse.", True), ("Home Sonnet and I compared notes.", True), ("The group chat ran long.", True), ("I read two articles.", False), ("ok", False)])
def test_they_means_the_others_only_when_the_reply_named_them(reply, meant):
    for message in ("what did they say?", "what did they talk about?"):
        assert agent_talks.wanted(after("how was your day?", reply, message)) is meant, message
    assert agent_talks.wanted(after("how was your day?", reply, "what did you talk about?"))          # "you" needs no one named
