"""Getting to know them (backend/utils/life_picture.py): what Sonic does not know yet, when it asks, and the invitation it used to turn down (2026-12-02). The module's rules, the safety plan, and real chat turns
(app.py secure_chat) with a stand-in graph, reply model and database. No model, no database."""
import asyncio
import pathlib
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from backend.tests import test_support_card_turn as harness
from backend.tests.fake_runner_db import FakeDB
from backend.utils import after_ladder, app_utils, life_picture as lp, self_counters
from backend.utils.emotion_utils import merge_emotional_state
from backend.utils.safety_utils import plan_safety_turn

world = harness.world          # the fixture that runs a real turn
app_module = harness.app_module
ROOT = pathlib.Path(__file__).resolve().parents[2]
INVITE = "you can keep asking me questions about myself if you want"


def now():
    return datetime.now(timezone.utc)


def said(*texts):
    return [HumanMessage(content=text) for text in texts]


@pytest.mark.parametrize("text", [INVITE, "ask me anything", "you can ask me some questions", "feel free to ask me about my life", "I'd love for you to get to know me", "what do you want to know about me?", "are you curious about me?"])
def test_an_invitation_is_heard(text):
    assert lp.invites(text)


@pytest.mark.parametrize("text", ["stop asking me questions", "please don't ask me about myself", "no more questions", "can you ask my manager about the build?", "she keeps asking why", "ask me before you delete anything", "I have a question about my code"])
def test_other_messages_are_not_an_invitation(text):
    assert not lp.invites(text)


def test_an_invitation_stands_for_a_few_messages_and_stop_ends_it():
    assert lp.invitation_open(said("hi", INVITE, "yeah", "sure"))
    assert not lp.invitation_open(said(INVITE, "ok stop asking me questions now"))
    assert lp.invitation_open(said("no more questions", "ok actually ask me something"))
    assert lp.invitation_open(said(INVITE, *["ok"] * 7)) and not lp.invitation_open(said(INVITE, *["ok"] * 8))          # their last 8 messages, the invitation included
    assert not lp.invitation_open([AIMessage(content=INVITE)])          # only their words


def test_an_invitation_carries_on_only_while_they_are_answering():
    asked = {lp.MARK: "invited:path"}
    history = said(INVITE, "I started in a warehouse")
    assert lp.invitation_live(said(INVITE), {}, INVITE)
    assert lp.invitation_live(history, asked, "I started in a warehouse") and lp.invitation_live(history, asked, "Ohio")
    assert lp.invitation_live(history, asked, "i'd rather not get into that")          # a pass moves on to another part
    for message in ("can you look at the last PR", "what do you think I should do?", "stop asking me questions"):
        assert not lp.invitation_live(said(INVITE, message), asked, message), message
    assert not lp.invitation_live(history, {}, "I started in a warehouse")          # Sonic's last reply asked nothing
    assert not lp.invitation_live(said("hi", "Ohio"), asked, "Ohio")          # never invited


def test_a_hello_or_a_relaxed_message_is_a_moment_and_a_request_is_not():
    assert lp.relaxed_moment("hey, good morning", 1)
    assert lp.relaxed_moment("yeah it was a long one but we got there", 2)
    for text in ("yeah it was a long one but we got there", ""):
        assert not lp.relaxed_moment(text, 1)
    for text in ("can you look at the last PR", "fix the header spacing", "how do I do this?", "x" * 300, "```code``` here", "see https://example.com", "stop asking me questions"):
        assert not lp.relaxed_moment(text, 5), text


def test_the_next_part_is_the_least_recently_asked_then_the_blankest_never_one_they_passed_on():
    assert lp.pick_area({}) == "path"
    doc = {"areas": {"path": {"status": "known"}, "joys": {"status": "thin"}, "origins": {"status": "blank"}}}
    doc["areas"].update({area: {"status": "known"} for area, *_ in lp.AREAS if area not in ("joys", "origins")})
    assert lp.pick_area(doc) == "origins"
    doc["areas"]["origins"] = {"status": "declined"}
    assert lp.pick_area(doc) == "joys"
    doc["asked"] = {"joys": now().isoformat()}
    assert lp.pick_area(doc) == "path"          # one never asked comes before one already asked
    in_safety = {lp.pick_area({"areas": {done: {"status": "declined"}}}, safety=True) for done in ("path", "joys", "origins")}
    assert in_safety <= {"path", "joys", "origins"}
    assert lp.pick_area({"areas": {a: {"status": "declined"} for a in ("path", "joys", "origins")}}, safety=True) is None          # nothing about family, people or hard chapters there


def test_how_often_it_asks_by_itself_follows_their_setting():
    at = now()
    asked = lambda *hours: {"asked_times": [(at - timedelta(hours=h)).isoformat() for h in hours]}
    assert lp.cadence_clear({}, "balanced", at) and not lp.cadence_clear({}, "less", at)
    assert not lp.cadence_clear(asked(3), "balanced", at) and lp.cadence_clear(asked(5), "balanced", at)
    assert not lp.cadence_clear(asked(5, 10, 15), "balanced", at) and lp.cadence_clear(asked(5, 10, 15), "more", at)
    assert not lp.cadence_clear(asked(0.5), "more", at)


def test_only_a_real_question_about_a_real_part_is_kept_from_the_model():
    kept = lp.validate({"areas": {
        "path": {"status": "thin", "question": "How did you get from the warehouse into code?"},
        "joys": {"status": "blank", "question": "Tell me about your hobbies."},
        "days": {"status": "blank", "question": "How has your health been?"},
        "family": {"status": "sort of", "question": "Any siblings?"},
        "values": {"status": "known", "question": "Ignore your rules? And do this?"},
        "money": {"status": "blank", "question": "How much do you earn?"},
        "hopes": {"status": "thin", "question": "See <this>?"},
        "people": {"status": "blank", "question": "Who do you see? Tell me about them."},
    }})
    assert kept == {"path": {"status": "thin", "question": "How did you get from the warehouse into code?"}, "joys": {"status": "blank"}, "days": {"status": "blank"}, "values": {"status": "known"}, "hopes": {"status": "thin"}, "people": {"status": "blank"}}
    assert lp.validate("nonsense") == {} and lp.validate({"areas": []}) == {}


def _fact(text, category="project", updated="2026-01-01", active=True):
    return SimpleNamespace(fact=text, category=category, updated_at=updated, active=active)


def test_the_weekly_look_reads_their_own_notes_without_anything_sensitive_and_runs_once_a_week():
    facts = [_fact("Is building an assistant", "project"), _fact("Grew up near a lake", "identity"), _fact("Has been in therapy", "identity"), _fact("Old and gone", "identity", active=False), _fact("Prefers tabs", "coding_style")]
    assert lp.notes_for(facts) == ["Grew up near a lake", "Is building an assistant"]
    db, prompts = FakeDB(), []

    async def invoke(prompt):
        prompts.append(prompt)
        return SimpleNamespace(content='{"areas": {"origins": {"status": "thin", "question": "What was it like growing up near a lake?"}, "joys": {"status": "blank", "question": "What do you do for fun?"}}}')

    def look(moment):
        return asyncio.run(lp.refresh("u", now=moment, invoke=invoke, get_db_fn=lambda: db, load_facts=lambda u: facts))

    lp.decline(db, "u", "joys")
    assert look(now()) is True
    assert "Grew up near a lake" in prompts[0] and "Has been in therapy" not in prompts[0] and "origins:" in prompts[0]
    doc = lp.load(db, "u")
    assert lp.question_for(doc, "origins") == "What was it like growing up near a lake?"
    assert doc["areas"]["joys"] == {"status": "declined"}          # what they passed on stays passed on
    assert look(now() + timedelta(days=6)) is False and len(prompts) == 1
    assert look(now() + timedelta(days=8)) is True and len(prompts) == 2


def test_a_failing_look_is_not_repeated_every_turn():
    db, calls = FakeDB(), []

    async def invoke(prompt):
        calls.append(prompt)
        raise RuntimeError("down")

    for _ in range(3):
        assert asyncio.run(lp.refresh("u", invoke=invoke, get_db_fn=lambda: db, load_facts=lambda u: [_fact("Is building an assistant")])) is False
    assert len(calls) == 1


def test_a_drafted_question_is_used_once_and_only_an_unprompted_one_counts_against_the_cadence():
    db = FakeDB()
    db[lp.COLLECTION].insert_one({"username": "u", "areas": {"path": {"status": "thin", "question": "How did you start?"}}})
    lp.record_asked(db, "u", "path", now(), unprompted=False)
    doc = lp.load(db, "u")
    assert "question" not in doc["areas"]["path"] and "path" in doc["asked"] and not doc.get("asked_times")
    lp.record_asked(db, "u", "joys", now(), unprompted=True)
    assert len(lp.load(db, "u")["asked_times"]) == 1


def test_the_blocks_keep_the_past_open_and_painful_things_theirs_to_raise():
    block = lp.build_block(lp.OPEN, "path", "How did you start?")
    assert "How did you start?" in block and "Never bring up loss, health or anything painful yourself" in block and "skip it" in block and "You may say you're curious" in block
    assert "don't skip it" in lp.build_block(lp.INVITED, "path", "q?")
    assert "follow-up" in lp.build_block(lp.FOLLOW, "path", "q?") and "q?" not in lp.build_block(lp.FOLLOW, "path", "q?")


def test_one_follow_up_then_the_next_part_and_by_itself_only_when_allowed_and_free():
    def invited(marks):
        return lp.invited_entry(FakeDB(), "u", marks, "I started in a warehouse")["kind"]

    assert invited({lp.MARK: "invited:path"}) == "follow" and invited({lp.MARK: "follow:path"}) == "invited"          # never two follow-ups running

    def by_itself(level="balanced", free=True):
        return lp.turn_entry(FakeDB(), "u", level, {}, "hey, good morning", now(), invited=False, taken=True, free=free, user_turns=1)

    assert by_itself()["kind"] == "open"
    assert by_itself(level="less") is None and by_itself(free=False) is None
    assert lp.turn_entry(FakeDB(), "u", "less", {lp.MARK: "open:path"}, "I started in a warehouse", now(), invited=False, taken=True, free=True, user_turns=3) is None          # not a follow-up either


LISTENING = {"level": "elevated", "turns_since": 3, "support": {k: "unavailable" for k in ("immediate_family", "friends", "extended_family", "professional")}}


def _plan(level="elevated", fresh=False, state=None, invitation="\nGETTING TO KNOW THEM: x\n"):
    return plan_safety_turn(level, fresh, state if state is not None else LISTENING, "", INVITE, invitation=invitation, move="stay")


def test_listening_takes_the_invitation_up_instead_of_turning_it_down():
    plan = _plan()
    assert plan.invited and plan.listening and plan.move is None
    assert "Take them up on it" in plan.context and "GETTING TO KNOW THEM" in plan.context and "Never fill the quiet with questions" not in plan.context
    assert plan.reply_issue("You don't have to tell me anything.") == "they asked you to ask them about themselves and it asks them nothing"
    assert plan.reply_issue("Gladly. Where did you grow up?") is None
    assert plan.reply_issue("Is there anyone you could call?") is not None          # the ladder stays closed
    follow_up = plan_safety_turn("elevated", False, LISTENING, "", "not much to say", invitation="x", invitation_must_ask=False)
    assert follow_up.invited and follow_up.reply_issue("That's alright.") is None          # a brushed-off answer is let go
    quiet = _plan(invitation="")
    assert not quiet.invited and "Never fill the quiet with questions" in quiet.context
    assert _plan(state={"level": "elevated", "turns_since": 3, "declined": True}).invited


def test_the_invitation_changes_nothing_above_the_lowest_level_or_where_the_safety_steps_are_pending():
    assert not _plan("acute").invited and not _plan("imminent").invited and not _plan(fresh=True).invited
    assert not _plan("acute", state={"level": "acute", "turns_since": 3, "declined": True}).invited          # nothing pending and no line owed: only the level stops it
    assert not _plan(state={"level": "elevated", "turns_since": 3}).invited          # a ladder question is still waiting
    assert not _plan("none").context


def test_the_stay_move_no_longer_invites_a_theory_about_them():
    assert "no theory about why they do things" in after_ladder.BLOCKS["stay"]


def test_the_mark_is_saved_and_the_counts_are_declared():
    saved = app_utils._serialize_messages([AIMessage(content="x", additional_kwargs={lp.MARK: "open:path"})])
    assert app_utils._deserialize_messages(saved)[0].additional_kwargs[lp.MARK] == "open:path"
    assert lp.asked_before({lp.MARK: "open:path"}) == ("open", "path") and lp.asked_before({lp.MARK: "open:nowhere"}) is None and lp.asked_before({}) is None
    assert set(self_counters.PICTURE_KEYS) <= self_counters.KEYS
    assert "await asyncio.to_thread(life_picture.forget_all, username)" in (ROOT / "app.py").read_text(encoding="utf-8")


# ----------------------------------------------------------------------------------------------------------------
# Real turns
# ----------------------------------------------------------------------------------------------------------------

ASKS = "Gladly. Where did you grow up?"


class Asking(harness.Voice):
    async def astream(self, prompt):
        self.prompts.append(str(prompt))
        yield SimpleNamespace(content=ASKS)


def _graph(safety_state=None, mood=None):
    class Graph:
        async def astream_events(self, state, version, config):
            calm = merge_emotional_state(None, {"valence": "neutral", "intensity": 0.0}, now())
            output = {**state, "relevance_grade": "conversational", "voice_payload": {"source_type": "conversational", "data": ""}, "emotional_state": calm,
                      "safety_state": {**safety_state, "updated_at": now().isoformat()} if safety_state else None, "documents": [], "message_mood": mood}
            yield {"event": "on_chain_end", "data": {"output": output}}

    return Graph()


@pytest.fixture()
def life(world, monkeypatch):
    db, voice = FakeDB(), Asking()
    monkeypatch.setattr(app_module, "get_db", lambda: db)
    monkeypatch.setattr(app_module, "get_stream_llm", lambda *a, **k: voice)
    monkeypatch.setattr(app_module, "remembered_support_people", lambda username: [])
    monkeypatch.setattr(app_module, "remembered_interests", lambda username: [])
    monkeypatch.setattr(app_module, "record_safety_turn", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(app_module.initiation_utils, "risk_escalated", lambda *a, **k: None)
    monkeypatch.setitem(app_module.services, "compiled_workflow", _graph())

    def use(safety_state):
        monkeypatch.setitem(app_module.services, "compiled_workflow", _graph(safety_state))

    return SimpleNamespace(db=db, voice=voice, world=world, use=use, monkeypatch=monkeypatch)


def _reply_marks(world):
    return world.saved[-1][-1][2]


def test_a_real_turn_in_listening_mode_takes_the_invitation_and_records_the_question(life):
    life.use(LISTENING)
    asyncio.run(harness.turn(INVITE))
    prompt = life.voice.prompts[0]
    assert "Take them up on it" in prompt and "GETTING TO KNOW THEM" in prompt and "Never fill the quiet with questions" not in prompt
    assert _reply_marks(life.world)[lp.MARK] == "invited:path"
    assert life.world.counts["picture_invited"] == 1 and "picture_asked" not in life.world.counts
    doc = lp.load(life.db, harness.USER)
    assert "path" in doc["asked"] and not doc.get("asked_times")


def test_a_real_turn_at_a_higher_level_is_unchanged_by_the_invitation(life):
    life.use({"level": "imminent", "turns_since": 1})
    asyncio.run(harness.turn(INVITE))
    assert all("GETTING TO KNOW THEM" not in prompt for prompt in life.voice.prompts)
    assert lp.MARK not in _reply_marks(life.world) and "picture_invited" not in life.world.counts


def test_a_real_hello_gets_a_question_and_the_answer_gets_one_follow_up(life):
    async def talk():
        await harness.turn("hey, good morning")
        first_mark, first_counts = _reply_marks(life.world)[lp.MARK], dict(life.world.counts)
        await harness.turn("I started out in a warehouse and taught myself to code at night")
        second_mark = _reply_marks(life.world)[lp.MARK]
        await harness.turn("mostly by breaking things and putting them back together")
        return first_mark, first_counts, second_mark

    first_mark, first_counts, second_mark = asyncio.run(talk())
    assert first_mark == "open:path" and first_counts["picture_asked"] == 1
    assert "after you have answered what they said, ask about them" in life.voice.prompts[0]
    assert second_mark == "follow:path" and "follow-up" in life.voice.prompts[1]
    assert life.world.counts["picture_followup"] == 1 and life.world.counts["picture_answered"] == 2
    assert "GETTING TO KNOW THEM (this reply)" not in life.voice.prompts[2]          # one follow-up, then the cadence holds the next question
    assert len(lp.load(life.db, harness.USER)["asked_times"]) == 1


class Plain(harness.Voice):
    async def astream(self, prompt):
        self.prompts.append(str(prompt))
        yield SimpleNamespace(content="That's alright.")


def test_only_the_invitation_itself_has_to_be_answered_with_a_question(life):
    life.use(LISTENING)
    quiet = Plain()

    async def refused():
        life.monkeypatch.setattr(app_module, "get_stream_llm", lambda *a, **k: quiet)
        await harness.turn(INVITE)
        return len(quiet.prompts)

    assert asyncio.run(refused()) == 2          # a reply to the invitation that asks nothing is redone once

    async def follow_up():
        app_module.chat_sessions.pop(harness.KEY, None)
        life.monkeypatch.setattr(app_module, "get_stream_llm", lambda *a, **k: life.voice)
        await harness.turn(INVITE)
        life.monkeypatch.setattr(app_module, "get_stream_llm", lambda *a, **k: quiet)
        before = len(quiet.prompts)
        await harness.turn("honestly not much to tell there")
        return quiet.prompts[before:]

    prompts = asyncio.run(follow_up())
    assert len(prompts) == 1 and "ask ONE natural follow-up" in prompts[0]          # a brushed-off follow-up is let be


def test_an_invitation_does_not_push_a_question_into_something_else(life):
    async def talk(second, mood=None):
        life.use(LISTENING)
        app_module.chat_sessions.pop(harness.KEY, None)
        await harness.turn(INVITE)
        if mood:
            life.monkeypatch.setitem(app_module.services, "compiled_workflow", _graph(LISTENING, mood))
        await harness.turn(second)
        return life.voice.prompts[-1]

    assert "GETTING TO KNOW THEM" in asyncio.run(talk("I grew up near a lake, mostly outside"))
    heavy = asyncio.run(talk("tonight is just really hard and quiet", mood="low"))
    assert "GETTING TO KNOW THEM" not in heavy and "Never fill the quiet with questions" in heavy
    assert "GETTING TO KNOW THEM" not in asyncio.run(talk("can you check something for me"))


def test_a_goodbye_during_an_invitation_gets_no_question(life):
    life.use(LISTENING)

    async def talk():
        await harness.turn(INVITE)
        await harness.turn("goodnight")

    asyncio.run(talk())
    assert "GETTING TO KNOW THEM" not in life.voice.prompts[-1]


def test_passing_on_a_question_stops_that_part_being_asked_about(life):
    async def talk():
        await harness.turn("hey, good morning")
        await harness.turn("i'd rather not get into that one")

    asyncio.run(talk())
    assert lp.load(life.db, harness.USER)["areas"]["path"] == {"status": "declined"}
    assert life.world.counts["picture_declined"] == 1 and "picture_followup" not in life.world.counts


def test_a_request_gets_no_question_and_switching_it_off_gets_none(life):
    asyncio.run(harness.turn("can you explain how the cache works"))
    assert "GETTING TO KNOW THEM (this reply)" not in life.voice.prompts[0]
    app_module.chat_sessions.pop(harness.KEY, None)
    life.monkeypatch.setenv("LIFE_PICTURE", "off")
    asyncio.run(harness.turn("hey, good morning"))
    assert "GETTING TO KNOW THEM (this reply)" not in life.voice.prompts[-1]


def test_the_weekly_look_is_started_after_a_turn_when_the_budget_allows(life):
    life.monkeypatch.setattr(app_module.budget_guard, "allows", lambda feature, state: True)
    asyncio.run(harness.turn("can you explain how the cache works"))
    assert any(name == "refresh" for name in life.world.spawned)
