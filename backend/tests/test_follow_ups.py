"""Same-day follow-ups (backend/utils/follow_ups.py): once the time they gave for a plan has passed, Sonic asks how it went."""
import asyncio
import json
import pathlib
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from backend.tests.fake_runner_db import FakeDB
from backend.utils import follow_ups as fu
from backend.utils import initiation as ini
from backend.utils import open_loops as ol
from backend.utils.time_utils import local_now, stamp

TZ = "America/Chicago"
# 20:30 on a Friday in Chicago. Every function here is given the time, so nothing reads the clock.
NOW = datetime(2026, 10, 10, 1, 30, tzinfo=timezone.utc)
TODAY = local_now(TZ, NOW).date().isoformat()
QUESTION = "How did the first date with Ashlyn go?"


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for name in ("SAME_DAY_FOLLOW_UPS_PER_DAY", "SAME_DAY_FOLLOW_UP_DELAY_MINUTES", "PROACTIVE_OPENING_ENABLED", "OPEN_LOOPS_ENABLED"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(ol, "_index_ready", False)
    monkeypatch.setattr(fu, "_index_ready", False)
    ol._events_cache.clear()


@pytest.fixture
def counted(monkeypatch):
    seen = []
    monkeypatch.setattr("backend.utils.self_counters.record_turn_counts", lambda counts, now=None: seen.append(dict(counts)))
    return seen


def time_field(value="19:00", said="7"):
    return {"value": value, "said": said, "ambiguous": value is None, "assumed": None, "source": "user"}


def add_plan(db, text="has a first date", at="19:00", due=TODAY, loop_id="p1", said="7", **fields):
    doc = {"id": loop_id, "username": "u", "text": text, "due_date": due, "kind": "social", "status": ol.OPEN,
           "fields": {**({"time": time_field(at, said)} if at or said else {}), **fields}, "created_at": (NOW - timedelta(hours=8)).isoformat()}
    db[ol.COLLECTION].insert_one(doc)
    return doc


def human(text="ok", minutes_ago=600):
    return stamp(HumanMessage(content=text), NOW - timedelta(minutes=minutes_ago))


def ai(text="sure", minutes_ago=599, initiated=False):
    return stamp(AIMessage(content=text, additional_kwargs={ini.INITIATED_KEY: True} if initiated else {}), NOW - timedelta(minutes=minutes_ago))


class World:
    def __init__(self, transcript=None, reply=QUESTION):
        self.db = FakeDB()
        self.transcript = [human(), ai()] if transcript is None else transcript
        self.saved, self.loads, self.prompts = [], 0, []
        self.reply = reply

    async def load(self):
        self.loads += 1
        return self.transcript

    async def invoke(self, prompt):
        self.prompts.append(prompt)
        return SimpleNamespace(content=self.reply)

    def ask(self, **kwargs):
        options = {"tz_name": TZ, "invoke": self.invoke, "save": lambda *a: self.saved.append(a), "now": NOW, "db": self.db}
        options.update(kwargs)
        return run(fu.maybe_follow_up("u", "s1", self.load, **options))

    def status(self, loop_id="p1"):
        return self.db[ol.COLLECTION].find_one({"id": loop_id})["status"]

    def rows(self):
        return [(r["loop_id"], r["state"], r["reason"]) for r in self.db[fu.COLLECTION].find({})]


# ---- when a plan's time was -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("said, created_hour, expected", [
    ("7", None, (19, 0)), ("2:30", None, (14, 30)), ("9", None, (9, 0)), ("11", None, (11, 0)), ("12", None, (12, 0)),
    ("9", 14, (21, 0)),       # mentioned that day after nine in the morning had gone by
    ("9", 7, (9, 0)),
    ("13", None, None), ("noonish", None, None),
])
def test_an_hour_with_no_am_or_pm_is_given_its_likelier_reading(said, created_hour, expected):
    tz = local_now(TZ, NOW).tzinfo
    loop = {"due_date": TODAY, "fields": {"time": time_field(None, said)}}
    if created_hour is not None:
        loop["created_at"] = datetime.fromisoformat(TODAY).replace(hour=created_hour, tzinfo=tz).isoformat()
    at = fu.plan_time(loop, tz)
    assert ((at.hour, at.minute) if at else None) == expected


def test_a_plan_with_no_time_has_none():
    tz = local_now(TZ, NOW).tzinfo
    assert fu.plan_time({"due_date": TODAY, "fields": {}}, tz) is None
    assert fu.plan_time({"due_date": TODAY}, tz) is None


def test_due_from_an_hour_after_the_time_until_a_day_after_it():
    at = datetime.fromisoformat(TODAY).replace(hour=19, tzinfo=local_now(TZ, NOW).tzinfo)
    loop = {"status": ol.OPEN, "due_date": TODAY, "fields": {"time": time_field()}}
    for minutes, expected in ((59, False), (60, True), (24 * 60, True), (24 * 60 + 1, False), (-30, False)):
        assert bool(fu.due_now([loop], at + timedelta(minutes=minutes), TZ)) is expected, minutes
    for status in (ol.ASKED, ol.RESOLVED, ol.CANCELLED):
        assert fu.due_now([{**loop, "status": status}], at + timedelta(hours=2), TZ) == []


def test_the_wait_and_the_limit_are_one_setting_each(monkeypatch):
    assert fu.per_day() == 8 and fu.delay() == timedelta(minutes=60)
    monkeypatch.setenv("SAME_DAY_FOLLOW_UPS_PER_DAY", "20")
    monkeypatch.setenv("SAME_DAY_FOLLOW_UP_DELAY_MINUTES", "5")
    assert fu.per_day() == 20 and fu.delay() == timedelta(minutes=5)
    monkeypatch.setenv("SAME_DAY_FOLLOW_UPS_PER_DAY", "lots")
    assert fu.per_day() == 8


# ---- noting a plan that only has a clock time ------------------------------------------------------------------------

@pytest.mark.parametrize("said", [
    "i have a date at 7", "dinner at 6 with sam", "I've got a shift at 9", "at 7 i have a date", "i have to be there at 6", "I need to call the venue at 4:30",
])
def test_a_bare_hour_beside_a_plan_is_worth_a_look(said):
    assert ol.should_extract(said)


@pytest.mark.parametrize("said", ["i'm at 7% battery", "look at 7 of these", "the score was 7"])
def test_a_number_on_its_own_is_not(said):
    assert not ol.should_extract(said)


@pytest.mark.parametrize("said, clock, due_offset, fine", [
    ("i have a date at 7", 14, 0, True),                 # still ahead today
    ("i have a date at 7", 20, 0, False),                # already gone, and no am or pm to say it means tomorrow
    ("i have a date at 7", 20, 1, False),
    ("leaving at 8am", 23, 1, True),
    ("leaving at 8am", 23, 0, False),
    ("leaving at 8pm", 14, 0, True),
    ("leaving at 8pm", 14, 1, False),
    ("i have an interview", 14, 0, False),
])
def test_with_no_day_said_the_clock_decides_the_day(said, clock, due_offset, fine):
    now_local = datetime(2026, 10, 9, clock, 0)
    due = (now_local.date() + timedelta(days=due_offset)).isoformat()
    assert (ol.due_date_issue(due, user_text=said, now_local=now_local) is None) is fine


def test_a_date_at_7_is_noted_for_today_with_its_time():
    db = FakeDB()
    morning = NOW - timedelta(hours=8)          # 12:30 in Chicago
    model_says = {"loops": [{"what": "has a date", "due_date": TODAY, "kind": "social", "time_said": "7", "with": "", "where": ""}],
                  "resolved_ids": [], "cancelled_ids": []}

    async def invoke(prompt):
        return SimpleNamespace(content=json.dumps(model_says))

    out = run(ol.capture_open_loops("u", "i have a date at 7", TZ, now=morning, invoke=invoke, get_db_fn=lambda: db))
    saved = db[ol.COLLECTION].find_one({"username": "u"})
    assert out["captured"] == 1 and saved["due_date"] == TODAY and saved["fields"]["time"]["value"] == "19:00"


# ---- the question ----------------------------------------------------------------------------------------------------

def test_it_asks_saves_and_records_it(counted):
    world = World()
    add_plan(world.db, **{"with": {"value": "Ashlyn", "source": "user"}})
    out = world.ask()
    assert out["content"] == QUESTION and out[ini.INITIATED_KEY] is True
    assert ini.is_initiated(world.transcript[-1]) and ini.opening_kind(world.transcript[-1]) == "loop"
    assert len(world.saved) == 1 and world.status() == ol.ASKED
    assert world.rows() == [("p1", "sent", "")]
    assert counted == [{"follow_up_sent": 1, "initiation_offered": 1, "offer_made_kind_opener": 1}]
    assert "with Ashlyn" in world.prompts[0]
    assert world.ask() is None and len(world.saved) == 1          # once


def test_the_day_is_given_as_the_plans_own_not_as_when_they_mentioned_it():
    world = World()
    add_plan(world.db)
    world.db[ol.COLLECTION].update_one({"id": "p1"}, {"$set": {"created_at": (NOW - timedelta(days=4)).isoformat()}})          # told on Monday, for Friday
    world.ask()
    assert "Today was the day for something they told you was coming up" in world.prompts[0] and "earlier today" not in world.prompts[0].lower() and "today they mentioned" not in world.prompts[0].lower()
    task = {"kind": "loop", "text": "plans to apply for an AI job", "due_date": TODAY, "task": True}
    assert "Today was the day they gave for it" in ini._task(task, TODAY)


def test_with_nothing_due_the_conversation_is_not_even_read(counted):
    world = World()
    add_plan(world.db, at="23:00", said="11pm")
    assert world.ask() is None
    assert world.loads == 0 and world.rows() == [] and counted == []


@pytest.mark.parametrize("transcript, reason", [
    ([ai()], "new_thread"),
    ([human(), ai(), ai("How was it?", 90, initiated=True)], "already_waiting"),
    ([human(), ai(minutes_ago=4)], "recent_activity"),
])
def test_the_thread_can_hold_it_back(transcript, reason, counted):
    world = World(transcript=transcript)
    add_plan(world.db)
    assert world.ask() is None
    assert world.rows() == [("p1", "skipped", reason)] and world.status() == ol.OPEN
    assert world.ask() is None
    assert len(world.rows()) == 1 and counted == [{f"follow_up_skipped_{reason}": 1}]      # once per plan and reason, however often it is looked at


def test_five_quiet_minutes_are_enough_though_an_opener_would_wait_two_hours():
    world = World(transcript=[human(minutes_ago=7), ai(minutes_ago=6)])
    add_plan(world.db)
    assert world.ask() is not None


def test_safety_quiet_a_reply_being_written_and_a_blocked_reach_hold_it_back(counted):
    for reason, prepare, kwargs in (
        ("recent_risk", lambda w: w.db[ini.SETTINGS_COLLECTION].insert_one({"username": "u", "no_initiation_until": (NOW + timedelta(hours=1)).isoformat()}), {}),
        ("turn_running", lambda w: None, {"busy": lambda key: key == "u::s1"}),
        ("low_power", lambda w: None, {"blocked": "low_power"}),
        ("reach_none", lambda w: None, {"blocked": "reach_none"}),
    ):
        world = World()
        add_plan(world.db)
        prepare(world)
        assert world.ask(**kwargs) is None, reason
        assert world.rows() == [("p1", "skipped", reason)] and not world.prompts and world.loads == 0, reason


def test_the_daily_limit_counts_what_was_sent_today(monkeypatch, counted):
    monkeypatch.setenv("SAME_DAY_FOLLOW_UPS_PER_DAY", "1")
    world = World()
    add_plan(world.db)
    fu.note(world.db, "u", "older", fu.SENT, "", NOW - timedelta(days=1), "2000-01-01")
    fu.note(world.db, "someone else", "x", fu.SENT, "", NOW, TODAY)
    assert world.ask() is not None
    add_plan(world.db, text="has a job interview", loop_id="p2")
    world.transcript.append(human("fine thanks", 10))
    world.transcript.append(ai(minutes_ago=9))
    assert world.ask() is None and ("p2", "skipped", "cap") in world.rows()


def test_a_limit_of_nothing_turns_it_off(monkeypatch):
    monkeypatch.setenv("SAME_DAY_FOLLOW_UPS_PER_DAY", "0")
    world = World()
    add_plan(world.db)
    assert world.ask() is None and world.rows() == []


def test_something_they_have_already_spoken_of_is_not_asked_about_and_the_next_one_is(counted):
    world = World(transcript=[human(), human("the date was lovely", 20), ai(minutes_ago=19)], reply="How did the interview go?")
    add_plan(world.db)
    add_plan(world.db, text="has a job interview", at="14:00", said="2", loop_id="p2")
    out = world.ask()
    assert out["content"] == "How did the interview go?"
    assert ("p1", "skipped", "already_mentioned") in world.rows() and ("p2", "sent", "") in world.rows()
    assert world.status("p1") == ol.OPEN and world.status("p2") == ol.ASKED


def test_what_they_said_before_the_time_is_not_speaking_of_how_it_went():
    world = World(transcript=[human("nervous about the date", 8 * 60), ai(minutes_ago=8 * 60 - 1)])
    add_plan(world.db)
    assert world.ask() is not None


def test_a_name_or_a_place_counts_as_speaking_of_it_but_a_generic_word_does_not():
    at = NOW - timedelta(hours=1)
    loop = {"text": "has a first date", "fields": {"with": {"value": "Ashlyn"}, "where": {"value": "Tidos"}}}
    for said, expected in (("Ashlyn is great", True), ("Tidos was packed", True), ("first thing tomorrow", False)):
        assert fu.already_mentioned([human(said, 10)], loop, at) is expected, said


def test_if_they_write_while_it_is_being_worded_nothing_is_added(counted):
    world = World()
    add_plan(world.db)

    async def interrupted(prompt):
        world.transcript.append(human("hey", 0))
        return SimpleNamespace(content=QUESTION)

    assert world.ask(invoke=interrupted) is None
    assert world.saved == [] and not ini.is_initiated(world.transcript[-1])
    assert world.status() == ol.OPEN and world.rows() == [("p1", "skipped", "turn_running")]


def test_if_saving_fails_the_message_is_taken_back_and_the_plan_stays_open(counted):
    world = World()
    add_plan(world.db)

    def broken(*args):
        raise RuntimeError("disk")

    assert world.ask(save=broken) is None
    assert len(world.transcript) == 2 and world.status() == ol.OPEN and world.rows() == []


@pytest.mark.parametrize("what", ["plan", "shelf"])
def test_a_conversation_deleted_while_it_is_being_written_does_not_come_back(what, goals, monkeypatch):
    """With the app's own save and delete."""
    from backend.utils import app_utils

    world = World()
    db = world.db
    monkeypatch.setattr(app_utils, "get_db", lambda: db)
    held = app_utils.TranscriptMessages(world.transcript)
    app_utils.save_conversation_turn("u", "s1", held)
    assert db["conversations"].find_one({"session_id": "s1"})
    sessions = {"u::s1": held}

    async def load():          # as open_for_request does: the copy held, or a new one read from what is stored
        return sessions.setdefault("u::s1", app_utils.TranscriptMessages())

    def delete():
        sessions.pop("u::s1", None)
        app_utils.delete_user_conversation("u", "s1")

    async def writing(prompt):
        delete()
        return SimpleNamespace(content=QUESTION)

    def embedding(text):
        delete()
        return embed(text)

    if what == "plan":
        add_plan(db)
    else:
        add_piece(db)
        goals.append("Wants to get an AI job")
    out = run(fu.maybe_follow_up("u", "s1", load, tz_name=TZ, invoke=writing, save=app_utils.save_conversation_turn, embed=embedding if what == "shelf" else None,
                                 now=NOW, db=db))
    assert out is None and sessions["u::s1"] is not held and db["conversations"].find_one({"session_id": "s1"}) is None
    if what == "plan":
        assert world.status() == ol.OPEN          # it can be asked about in another conversation


def test_only_one_of_two_pages_gets_a_plan():
    db = FakeDB()
    add_plan(db)
    assert ol.claim_for_follow_up(db, "u", "p1", NOW) is True
    assert ol.claim_for_follow_up(db, "u", "p1", NOW) is False


# ---- the request the page makes --------------------------------------------------------------------------------------

def _request(world, *, returned, monkeypatch, enabled=True, profile=None):
    monkeypatch.setattr("backend.utils.db_utils.get_db", lambda: world.db)
    monkeypatch.setattr("backend.utils.user_settings_utils.get_user_profile", lambda username: profile or {})
    monkeypatch.setattr("backend.utils.budget_guard.current_state", lambda: None)
    monkeypatch.setattr("backend.utils.budget_guard.low_power", lambda state: False)
    monkeypatch.setattr("backend.utils.memory_utils.find_stale_goal_to_nudge", lambda username, interval_days=None: None)
    if enabled:
        ini.set_enabled(world.db, "u", True)
    sessions = {}

    def load(username, session_id):
        world.loads += 1
        return world.transcript

    return run(ini.open_for_request(
        "u", "s1", sessions, load=load, sync=lambda *a: None, get_timezone=lambda u: TZ,
        get_llm=lambda u: SimpleNamespace(ainvoke=world.invoke), save=lambda *a: world.saved.append(a),
        now=NOW, db=world.db, returned=returned,
    ))


@pytest.mark.parametrize("returned", [True, False])
def test_both_kinds_of_request_can_ask_about_a_plan(returned, monkeypatch, counted):
    world = World()
    add_plan(world.db)
    out = _request(world, returned=returned, monkeypatch=monkeypatch)
    assert out["content"] == QUESTION and world.loads == 1


def test_looking_again_never_writes_an_ordinary_opener_or_counts_a_no(monkeypatch, counted):
    world = World(transcript=[human(minutes_ago=3000), ai(minutes_ago=2999)])
    yesterday = (datetime.fromisoformat(TODAY) - timedelta(days=2)).date().isoformat()
    add_plan(world.db, at=None, said=None, due=yesterday)          # the ordinary opener's kind of plan
    assert _request(world, returned=True, monkeypatch=monkeypatch) is None
    assert world.loads == 0 and world.saved == [] and counted == []
    assert _request(world, returned=False, monkeypatch=monkeypatch) is not None          # opening the conversation still can


def test_without_the_opt_in_no_plan_is_asked_about(monkeypatch, counted):
    world = World()
    add_plan(world.db)
    assert _request(world, returned=True, monkeypatch=monkeypatch, enabled=False) is None
    assert world.loads == 0 and world.rows() == []


def test_reach_set_to_none_holds_it_back_and_says_so(monkeypatch, counted):
    world = World()
    add_plan(world.db)
    assert _request(world, returned=True, monkeypatch=monkeypatch, profile={"reach": "none"}) is None
    assert world.rows() == [("p1", "skipped", "reach_none")] and world.loads == 0


def test_the_endpoint_passes_on_why_it_was_called_and_whether_a_reply_is_running():
    source = pathlib.Path("app.py").read_text(encoding="utf-8")
    assert "returned: bool = False" in source
    assert "returned=payload.returned, busy=steering.is_running," in source


def test_the_counters_know_every_reason():
    from backend.utils.self_counters import KEYS

    reasons = ("reach_none", "low_power", "recent_risk", "cap", "turn_running", "new_thread", "already_waiting", "recent_activity", "unknown_gap", "already_mentioned")
    assert {f"follow_up_skipped_{r}" for r in reasons} | {"follow_up_sent"} <= KEYS


# ---- tasks: "I'll do it this week" ------------------------------------------------------------------------------------

MONDAY = datetime.fromisoformat(TODAY) - timedelta(days=4)          # NOW is that week's Friday evening
SUNDAY = (MONDAY + timedelta(days=6)).date().isoformat()


def add_task(db, text="plans to apply for an AI job", due=SUNDAY, loop_id="t1", **extra):
    doc = {"id": loop_id, "username": "u", "text": text, "due_date": due, "kind": ol.TASK, "status": ol.OPEN, "fields": {},
           "created_at": MONDAY.replace(hour=12, tzinfo=local_now(TZ, NOW).tzinfo).isoformat(), **extra}
    db[ol.COLLECTION].insert_one(doc)
    return doc


@pytest.mark.parametrize("span, expected", [(0, []), (1, []), (2, [1]), (3, [2]), (4, [2, 3]), (6, [3, 5]), (30, [15, 29])])
def test_a_stretch_is_checked_halfway_and_the_day_before_it_ends(span, expected):
    start = MONDAY.date()
    assert fu.check_days(start, start + timedelta(days=span)) == [start + timedelta(days=d) for d in expected]


def test_a_check_in_is_due_from_its_day_at_ten_once_until_the_stretch_ends():
    tz = local_now(TZ, NOW).tzinfo
    loop = add_task(FakeDB())
    at = lambda days, hour=12: (MONDAY + timedelta(days=days)).replace(hour=hour, tzinfo=tz)
    due = lambda moment, **change: bool(fu.check_in_due([{**loop, **change}], moment, TZ))
    assert [due(at(d)) for d in (2, 3, 4, 6, 7)] == [False, True, True, True, False]
    assert not due(at(3, hour=9)) and due(at(3, hour=10))
    asked_thursday = at(3).date().isoformat()
    assert not due(at(4), last_check_day=asked_thursday)          # Friday: nothing new since Thursday's
    assert due(at(5), last_check_day=asked_thursday)              # Saturday is the second one
    assert not due(at(4), status=ol.RESOLVED) and not due(at(4), kind="social")


def test_a_check_in_asks_whether_they_started_and_leaves_the_task_open(counted):
    world = World(reply="Have you started applying for that AI job yet?")
    add_task(world.db)
    assert world.ask()["content"] == "Have you started applying for that AI job yet?"
    assert world.status("t1") == ol.OPEN and world.db[ol.COLLECTION].find_one({"id": "t1"})["last_check_day"] == TODAY
    assert "whether they have started on it yet" in world.prompts[0] and "by Sunday" in world.prompts[0]
    assert counted[-1] == {"follow_up_sent": 1, "follow_up_check_in_sent": 1, "initiation_offered": 1, "offer_made_kind_opener": 1}
    world.transcript += [human("not yet", 10), ai(minutes_ago=9)]
    assert world.ask() is None                                    # not twice for the same check day


@pytest.mark.parametrize("asked, fine", [
    ("Have you started applying yet?", True), ("Any luck with that job search?", True), ("Have you booked the flights yet?", False),
])
def test_a_check_in_may_word_the_task_its_own_way_but_must_name_it(asked, fine):
    anchor = {"kind": "loop", "text": "plans to apply for an AI job", "due_date": TODAY, "task": True, "check_in": True}
    assert (ini.opening_issue(asked, anchor) is None) is fine


def test_the_second_check_in_asks_if_it_is_done_and_counts_toward_that_day(monkeypatch, counted):
    world = World(reply="")                                       # nothing usable from the model: the plain line
    add_task(world.db)
    fu.note(world.db, "u", "t1", fu.SENT, "", NOW - timedelta(days=1), (datetime.fromisoformat(TODAY) - timedelta(days=1)).date().isoformat())
    saturday = NOW + timedelta(days=1)
    world.db[ol.COLLECTION].update_one({"id": "t1"}, {"$set": {"last_check_day": TODAY}})
    out = world.ask(now=saturday)
    assert out["content"] == 'You said you\'d get to this: "plans to apply for an AI job". Is it done yet?'
    assert fu.sent_today(world.db, "u", local_now(TZ, saturday).date().isoformat()) == 1


def test_a_task_they_have_spoken_of_today_is_left_alone(counted):
    world = World(transcript=[human("that job hunt is going badly", 60), ai(minutes_ago=59)])
    add_task(world.db)
    assert world.ask() is None and world.rows() == [("t1", "skipped", "already_mentioned")]


def test_a_check_in_that_cannot_be_saved_can_be_tried_again(counted):
    world = World()
    add_task(world.db, last_check_day="2000-01-01")

    def broken(*args):
        raise RuntimeError("disk")

    assert world.ask(save=broken) is None
    assert world.db[ol.COLLECTION].find_one({"id": "t1"})["last_check_day"] == "2000-01-01"
    assert ol.claim_check_in(world.db, "u", "t1", TODAY) is True
    assert ol.claim_check_in(world.db, "u", "t1", TODAY) is False


def test_after_its_last_day_a_task_is_asked_about_as_something_to_get_to():
    anchor = {"kind": "loop", "text": "plans to apply for an AI job", "due_date": TODAY, "task": True}
    later = (datetime.fromisoformat(TODAY) + timedelta(days=2)).date().isoformat()
    assert "ask whether they got to this" in ini._task(anchor, later)
    assert ini.fallback_opening(anchor).endswith("Did you?")
    picked = ini.pick_anchor("u", later, NOW + timedelta(days=2), None, lambda: [{**anchor, "id": "t1", "status": ol.OPEN, "kind": ol.TASK}], lambda: None)
    assert picked["task"] is True and picked["kind"] == "loop"


def _capture(db, message, answer, now):
    calls = []

    async def invoke(prompt):
        calls.append(prompt)
        return SimpleNamespace(content=json.dumps(answer))

    return run(ol.capture_open_loops("u", message, TZ, now=now, invoke=invoke, get_db_fn=lambda: db)), calls


def test_something_to_do_this_week_is_noted_as_a_task_and_done_closes_it():
    db = FakeDB()
    monday_noon = MONDAY.replace(hour=17, tzinfo=timezone.utc)
    said = {"loops": [{"what": "plans to apply for an AI job", "due_date": SUNDAY, "kind": "task", "time_said": "", "with": "", "where": ""}], "resolved_ids": [], "cancelled_ids": []}
    out, _ = _capture(db, "I'm going to apply for an AI job this week", said, monday_noon)
    saved = db[ol.COLLECTION].find_one({"username": "u"})
    assert out["captured"] == 1 and saved["kind"] == ol.TASK
    assert out["noted"] == ["Noted: you plan to apply for an AI job by Sunday."]
    out, calls = _capture(db, "ok I applied!", {"loops": [], "resolved_ids": [saved["id"]], "cancelled_ids": []}, monday_noon + timedelta(days=2))
    assert calls and out["resolved"] == 1 and db[ol.COLLECTION].find_one({"id": saved["id"]})["status"] == ol.RESOLVED


@pytest.mark.parametrize("said, expected", [
    ("done!", True), ("finally sent it", True), ("forget it, not going to", True), ("i've cleaned the whole garage", True),
    ("i watched a movie", False), ("not yet", False), ("how are you", False),
])
def test_a_message_is_only_read_for_a_task_when_it_could_be_reporting_on_one(said, expected):
    tasks = [{"text": "plans to clean the garage"}]
    assert ol.reports_on_task(said, tasks) is expected
    assert ol.reports_on_task(said, []) is False


def test_with_no_open_task_done_alone_costs_no_model_call():
    db = FakeDB()
    out, calls = _capture(db, "done", {"loops": [], "resolved_ids": [], "cancelled_ids": []}, NOW)
    assert calls == [] and out["captured"] == 0


# ---- the reading shelf ------------------------------------------------------------------------------------------------

from backend.utils import reading_shelf as shelf
from backend.utils import shelf_question as sq


def embed(text):
    return [1.0, 0.0] if "job" in text.lower() or "hiring" in text.lower() else [0.0, 1.0]


def add_piece(db, key="k1", title="How teams hire for AI", summary="The piece describes how companies screen applicants for AI roles.", vector=(1.0, 0.0)):
    db[shelf.COLLECTION].insert_one({"_id": key, "status": shelf.LIVE, "title": title, "summary": summary, "url": f"https://example.org/{key}",
                                     "topic": "ai", "read_at": (NOW - timedelta(days=2)).isoformat(), "embedding": list(vector)})


@pytest.fixture
def goals(monkeypatch):
    held = []
    monkeypatch.setattr(sq, "_goal_texts", lambda username: list(held))
    return held


def test_two_a_week_and_three_days_apart():
    day = lambda back: (datetime.fromisoformat(TODAY) - timedelta(days=back)).date().isoformat()
    assert sq.spaced_out([], TODAY) and sq.spaced_out([day(3)], TODAY) and sq.spaced_out([day(8), day(7)], TODAY)
    assert not sq.spaced_out([day(2)], TODAY)
    assert not sq.spaced_out([day(6), day(3)], TODAY)


def test_what_is_on_the_go_leaves_out_the_private_and_the_past(goals):
    db = FakeDB()
    add_task(db)
    add_task(db, text="plans to renew a prescription", loop_id="t2")
    add_task(db, text="plans to paint the shed", due="2000-01-01", loop_id="t3")
    goals.extend(["Wants to quit smoking", "Wants to get an AI job"])
    assert sq.things_on_the_go(db, "u", TODAY) == ["plans to apply for an AI job", "Wants to get an AI job"]


def test_the_shelf_question_is_the_piece_itself_and_a_question(goals, counted):
    world = World()
    add_plan(world.db, text="has a job interview", at=None, said=None, due=SUNDAY)          # ahead of them, and nothing due yet
    add_piece(world.db)
    add_piece(world.db, key="k2", title="Old compilers", vector=(0.0, 1.0))
    goals.append("Wants to learn guitar")
    out = world.ask(embed=lambda text: [1.0, 0.0] if "interview" in text else [0.6, -0.8])
    assert out["content"] == ('Something on my reading shelf seemed close to this: you have a job interview.\n\n'
                              '**How teams hire for AI**\nThe piece describes how companies screen applicants for AI roles.\nhttps://example.org/k1\n\n'
                              'Does that match what you\'re seeing?')
    assert not world.prompts                                                            # no model wrote it
    assert world.transcript[-1].additional_kwargs[shelf.SHELF_MARK] is True
    assert shelf.seen_keys(world.db, "u") == {"k1"} and ("shelf", "sent", "") in world.rows()
    assert counted[-1] == {"follow_up_sent": 1, "follow_up_shelf_sent": 1, "initiation_offered": 1, "offer_made_kind_opener": 1}


def test_the_shelf_is_searched_once_a_day_and_says_when_nothing_is_close(goals, counted):
    world = World()
    add_piece(world.db, vector=(0.0, 1.0))
    goals.append("Wants to get an AI job")
    embedded = []
    look = lambda text: embedded.append(text) or embed(text)
    assert world.ask(embed=look) is None and world.ask(embed=look) is None
    assert len(embedded) == 1 and ("shelf", "skipped", "no_shelf_match") in world.rows()
    assert counted == [{"follow_up_skipped_no_shelf_match": 1}]


@pytest.mark.parametrize("case", ["early", "blocked", "something due", "no offers", "sent lately", "recent activity"])
def test_when_the_shelf_is_left_alone(case, goals, counted):
    transcript = [human(minutes_ago=3), ai(minutes_ago=2)] if case == "recent activity" else [human(minutes_ago=3000), ai(minutes_ago=2999)]
    world = World(transcript=transcript)
    add_piece(world.db)
    goals.append("Wants to get an AI job")
    kwargs = {"embed": embed}
    if case == "early":
        kwargs["now"] = NOW - timedelta(hours=12)          # 8:30 in the morning
    if case == "blocked":
        kwargs["blocked"] = "low_power"
    if case == "something due":
        add_plan(world.db)
    if case == "no offers":
        kwargs["profile"] = {"reach": "none"}
    if case == "sent lately":
        fu.note(world.db, "u", "shelf", fu.SENT, "", NOW - timedelta(days=1), (datetime.fromisoformat(TODAY) - timedelta(days=1)).date().isoformat())
    out = world.ask(**kwargs)
    assert shelf.seen_keys(world.db, "u") == set()
    assert not out or "reading shelf" not in out["content"]
    if case == "recent activity":
        assert world.rows() == []                          # a question held back is not worth a line


def test_a_piece_they_have_already_been_shown_is_not_shown_again(goals):
    db = FakeDB()
    add_piece(db)
    goals.append("Wants to get an AI job")
    shelf.mark_offered(db, "u", "k1", NOW - timedelta(days=30))
    assert sq.find(db, "u", TODAY, {}, embed, NOW) is None


def test_a_piece_about_something_they_asked_not_to_hear_of_is_not_brought_up(goals):
    db = FakeDB()
    add_piece(db)
    goals.append("Wants to get an AI job")
    found = lambda profile: sq.find(db, "u", TODAY, profile, embed, NOW)
    assert found({})["item"]["_id"] == "k1"
    assert found({"avoid": ["hire"]}) is None


def test_the_page_request_can_bring_the_shelf_question(monkeypatch, goals, counted):
    world = World()
    add_piece(world.db)
    goals.append("Wants to get an AI job")
    monkeypatch.setattr("backend.utils.db_utils.get_db", lambda: world.db)
    monkeypatch.setattr("backend.utils.user_settings_utils.get_user_profile", lambda username: {})
    monkeypatch.setattr("backend.utils.budget_guard.current_state", lambda: None)
    monkeypatch.setattr("backend.utils.budget_guard.low_power", lambda state: False)
    ini.set_enabled(world.db, "u", True)

    async def load():
        return world.transcript

    out = run(ini.open_for_request("u", "s1", {}, load=lambda u, s: world.transcript, sync=lambda *a: None, get_timezone=lambda u: TZ,
                                   get_llm=lambda u: SimpleNamespace(ainvoke=world.invoke), save=lambda *a: None, now=NOW, db=world.db,
                                   returned=True, embed=embed))
    assert "reading shelf" in out["content"]
    assert "embed=embed_text" in pathlib.Path("app.py").read_text(encoding="utf-8")


def test_the_extraction_prompt_says_what_a_task_is_and_when_it_is_done():
    from backend.components.constraints import OPEN_LOOP_EXTRACTION_PROMPT as prompt

    flat = " ".join(prompt.split())
    assert 'Use kind "task". "what" starts with "plans to"' in flat and '"due_date" is the LAST day of the stretch ("this week" is the coming Sunday' in flat
    assert "A task is noted even when it is ordinary or ongoing work" in flat and "A wish with no day or stretch" in flat
    assert "A task is resolved only when they say it is done, not when they have started it." in flat


@pytest.mark.parametrize("due, expected", [(0, "by today"), (1, "by tomorrow"), (3, "by Sunday")])
def test_a_noted_task_says_the_day_it_is_to_be_done_by(due, expected):
    from backend.utils import event_fields as ef

    today = datetime(2026, 10, 22).date()          # a Thursday; the day is passed in, so no clock is read
    task = {"text": "plans to finish the write-up", "due_date": (today + timedelta(days=due)).isoformat(), "kind": ol.TASK, "fields": {}}
    assert ef.noted_line(task, today) == f"Noted: you plan to finish the write-up {expected}."


@pytest.mark.parametrize("breaks", ["note", "_count"])
def test_a_message_that_was_saved_is_shown_even_if_it_cannot_be_written_down(breaks, monkeypatch):
    world = World()
    add_plan(world.db)
    real = getattr(fu, breaks)

    def down(*args, **kwargs):
        raise RuntimeError("down")

    monkeypatch.setattr(fu, breaks, down)
    out = world.ask()
    assert out and out["content"] == QUESTION and len(world.saved) == 1
    assert real is not down


def test_a_shelf_piece_that_was_saved_is_shown_even_if_it_cannot_be_marked(goals, monkeypatch):
    world = World()
    add_piece(world.db)
    goals.append("Wants to get an AI job")

    def down(*args, **kwargs):
        raise RuntimeError("down")

    monkeypatch.setattr(fu.shelf, "mark_offered", down)
    out = world.ask(embed=embed)
    assert out and "reading shelf" in out["content"] and ("shelf", "sent", "") in world.rows()
