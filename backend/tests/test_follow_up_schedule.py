"""Sonic looking on its own, with the chat closed (backend/services/follow_up_schedule.py): who is looked at, when, what reaches the page later, and what the Memory page says."""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from backend.services import follow_up_schedule as schedule
from backend.tests.fake_runner_db import FakeDB
from backend.tests.test_follow_ups import NOW, QUESTION, TODAY, TZ, World, add_plan, add_task, ai, human, run
from backend.utils import follow_ups as fu
from backend.utils import initiation as ini
from backend.utils import open_loops as ol


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for name in ("SAME_DAY_FOLLOW_UPS_PER_DAY", "SAME_DAY_FOLLOW_UP_DELAY_MINUTES", "PROACTIVE_OPENING_ENABLED", "OPEN_LOOPS_ENABLED", "FOLLOW_UP_SCHEDULE", "RENDER", "RENDER_GIT_COMMIT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(ol, "_index_ready", False)
    monkeypatch.setattr(fu, "_index_ready", False)
    monkeypatch.setattr(schedule, "get_user_timezone", lambda username: TZ)
    monkeypatch.setattr(schedule, "latest_chat", lambda username: "s1")
    monkeypatch.setattr("backend.utils.self_counters.record_turn_counts", lambda counts, now=None: None)
    fu._looking.clear()
    ol._events_cache.clear()


@pytest.fixture
def counted(monkeypatch):
    seen = []
    monkeypatch.setattr("backend.utils.self_counters.record_turn_counts", lambda counts, now=None: seen.append(dict(counts)))
    return seen


def switch_on(db, username="u", on=True):
    db[ini.SETTINGS_COLLECTION].insert_one({"username": username, "proactive_opening": on})


def asking():
    asked = []

    async def ask(username, session_id, now):
        asked.append((username, session_id))
        return {"content": QUESTION}

    return asked, ask


def test_only_the_deployed_server_looks_unless_told_otherwise(monkeypatch):
    assert not schedule.runs_here()
    monkeypatch.setenv("RENDER", "true")
    assert schedule.runs_here()
    monkeypatch.setenv("FOLLOW_UP_SCHEDULE", "false")
    assert not schedule.runs_here()
    monkeypatch.delenv("RENDER")
    monkeypatch.setenv("FOLLOW_UP_SCHEDULE", "true")
    assert schedule.runs_here()


def test_only_people_who_switched_it_on_and_never_a_guest():
    db = FakeDB()
    switch_on(db, "u")
    switch_on(db, "off", on=False)
    switch_on(db, "guest")
    assert schedule.switched_on(db) == ["u"]


def test_something_due_is_asked_in_the_latest_chat():
    db = FakeDB()
    switch_on(db)
    add_plan(db)
    asked, ask = asking()
    assert run(schedule.pass_once(db, ask, NOW)) == 1
    assert asked == [("u", "s1")]


@pytest.mark.parametrize("case", ["nothing due", "night", "no chat", "cap of none", "openers off on the server"])
def test_when_nothing_is_read_or_asked(case, monkeypatch):
    db = FakeDB()
    switch_on(db)
    now = NOW
    if case != "nothing due":
        add_plan(db)
    if case == "night":
        now = NOW + timedelta(hours=2)          # half past ten at night
    if case == "no chat":
        monkeypatch.setattr(schedule, "latest_chat", lambda username: "")
    if case == "cap of none":
        monkeypatch.setenv("SAME_DAY_FOLLOW_UPS_PER_DAY", "0")
    if case == "openers off on the server":
        monkeypatch.setenv("PROACTIVE_OPENING_ENABLED", "false")
    asked, ask = asking()
    assert run(schedule.pass_once(db, ask, now, can_embed=False)) == 0 and asked == []


def test_the_morning_starts_at_eight():
    db = FakeDB()
    switch_on(db)
    add_plan(db)                                                        # at seven the evening before
    asked, ask = asking()
    local_half_past_seven = NOW + timedelta(hours=11)
    assert run(schedule.pass_once(db, ask, local_half_past_seven, can_embed=False)) == 0
    assert run(schedule.pass_once(db, ask, local_half_past_seven + timedelta(hours=1), can_embed=False)) == 1


def test_one_person_failing_does_not_stop_the_rest():
    db = FakeDB()
    switch_on(db, "u")
    switch_on(db, "v")
    add_plan(db)
    db[ol.COLLECTION].insert_one({**db[ol.COLLECTION].find_one({"id": "p1"}), "_id": "other", "id": "p2", "username": "v"})

    async def ask(username, session_id, now):
        if username == "u":
            raise RuntimeError("down")
        return {"content": QUESTION}

    assert run(schedule.pass_once(db, ask, NOW)) == 1


def test_what_the_server_wrote_is_handed_to_the_page_once(counted):
    world = World()
    add_plan(world.db)
    sent = world.ask(from_schedule=True)
    assert sent and len(world.saved) == 1

    async def load():
        return world.transcript

    assert run(fu.hand_over("u", "another chat", load, db=world.db)) is None
    handed = run(fu.hand_over("u", "s1", load, db=world.db))
    assert handed == sent
    assert run(fu.hand_over("u", "s1", load, db=world.db)) is None
    assert counted.count({"follow_up_scheduled_sent": 1}) == 1 and counted.count({"follow_up_handed_over": 1}) == 1


def test_two_requests_at_once_hand_it_out_once(counted):
    world = World()
    add_plan(world.db)
    sent = world.ask(from_schedule=True)

    async def both():
        waiting, together = [], asyncio.Event()

        async def load():                                   # neither goes on until both have found it
            waiting.append(1)
            if len(waiting) == 2:
                together.set()
            await asyncio.wait_for(together.wait(), 5)
            return world.transcript

        return await asyncio.gather(fu.hand_over("u", "s1", load, db=world.db), fu.hand_over("u", "s1", load, db=world.db))

    got = run(both())
    assert got.count(sent) == 1 and got.count(None) == 1
    assert counted.count({"follow_up_handed_over": 1}) == 1


def test_what_a_page_asked_for_is_not_handed_out_again_and_the_chat_is_not_read_for_nothing(counted):
    world = World()
    add_plan(world.db)
    assert world.ask()
    assert not any("follow_up_scheduled_sent" in counts for counts in counted)
    reads = []

    async def load():
        reads.append(1)
        return world.transcript

    assert run(fu.hand_over("u", "s1", load, db=world.db)) is None and reads == []


def test_a_message_cleared_since_is_not_handed_out():
    world = World()
    add_plan(world.db)
    assert world.ask(from_schedule=True)

    async def load():
        return [human(), ai()]

    assert run(fu.hand_over("u", "s1", load, db=world.db)) is None


def test_the_one_handed_out_is_the_one_the_server_wrote_not_a_later_one_sonic_started():
    world = World()
    add_plan(world.db)
    sent = world.ask(from_schedule=True)
    world.transcript.append(ai("A digest.", minutes_ago=-5, initiated=True))

    async def load():
        return world.transcript

    assert run(fu.hand_over("u", "s1", load, db=world.db)) == sent


def test_two_looks_for_one_person_do_not_both_write():
    world = World()
    add_plan(world.db)
    fu._looking.add("u")
    assert world.ask() is None and world.saved == []
    fu._looking.discard("u")
    assert world.ask() and "u" not in fu._looking


def open_request(world, **kwargs):
    async def none(*args, **kw):
        return None

    return run(ini.open_for_request(
        "u", "s1", {"u::s1": world.transcript}, load=lambda *a: world.transcript, sync=lambda *a: None, get_timezone=lambda u: TZ,
        get_llm=lambda u: type("M", (), {"ainvoke": staticmethod(world.invoke)})(), save=lambda *a: world.saved.append(a), now=NOW, db=world.db, **kwargs))


def test_the_page_gets_what_the_server_wrote_the_next_time_it_asks(monkeypatch):
    world = World()
    add_plan(world.db)
    monkeypatch.setattr(ini, "get_enabled", lambda username: True)
    monkeypatch.setattr("backend.utils.user_settings_utils.get_user_profile", lambda username: {})
    monkeypatch.setattr("backend.utils.budget_guard.current_state", lambda *a, **k: {"level": "off"})
    wrote = open_request(world, from_schedule=True)
    assert wrote and wrote["content"] == QUESTION
    assert open_request(world, returned=True) == wrote and len(world.saved) == 1


def test_the_server_and_an_opening_page_at_once_add_one_message(monkeypatch):
    world = World()
    add_plan(world.db)                                                                       # due now: the server asks about it
    add_plan(world.db, text="has a dentist visit", at=None, said=None, due=(datetime.fromisoformat(TODAY) - timedelta(days=1)).date().isoformat(), loop_id="p0")
    switch_on(world.db)
    monkeypatch.setattr(ini, "get_enabled", lambda username: True)
    monkeypatch.setattr("backend.utils.user_settings_utils.get_user_profile", lambda username: {})
    monkeypatch.setattr("backend.utils.budget_guard.current_state", lambda *a, **k: {"level": "off"})

    async def slow(prompt):
        await asyncio.sleep(0.05)
        return await world.invoke(prompt)

    chats = {"u::s1": world.transcript}

    def open_for(**kwargs):
        return ini.open_for_request(
            "u", "s1", chats, load=lambda *a: world.transcript, sync=lambda *a: None, get_timezone=lambda u: TZ,
            get_llm=lambda u: type("M", (), {"ainvoke": staticmethod(slow)})(), save=lambda *a: world.saved.append(a), now=NOW, db=world.db, **kwargs)

    async def both():
        return await asyncio.gather(open_for(from_schedule=True), open_for())

    server, page = run(both())
    assert server and page is None and len(world.saved) == 1
    assert not fu._looking                                                                   # given back


def test_with_nobody_at_the_keyboard_their_own_budget_counts(monkeypatch):
    world = World()
    add_plan(world.db)
    monkeypatch.setattr(ini, "get_enabled", lambda username: True)
    monkeypatch.setattr("backend.utils.user_settings_utils.get_user_profile", lambda username: {})
    monkeypatch.setattr("backend.utils.budget_guard.current_state", lambda *a, username=None, **k: {"level": "stop" if username else "off"})
    monkeypatch.setattr("backend.utils.budget_guard.low_power", lambda state: state["level"] == "stop")
    assert open_request(world, from_schedule=True) is None
    assert ("p1", "skipped", "low_power") in world.rows()


def test_the_memory_page_says_when_it_will_look_and_what_it_decided():
    db = FakeDB()
    switch_on(db)
    add_plan(db, at="23:00", said="11", text="has a late call")                    # later tonight
    add_task(db)
    add_plan(db, text="has a trip", at=None, said=None, due=(datetime.fromisoformat(TODAY) + timedelta(days=3)).date().isoformat(), loop_id="p3")
    fu.note(db, "u", "t1", fu.SKIPPED, "already_waiting", NOW, TODAY)
    listed = {view["id"]: view["follow_up"] for view in fu.page_list(db, "u", NOW, TZ)}
    assert listed["p1"] == {"next": "May ask how it went Sat, Oct 10 around 8:00 AM, or sooner with the chat open", "last": ""}
    assert listed["t1"] == {"next": "Checks in today", "last": "Held back today: the last message was still unanswered"}
    assert listed["p3"] == {"next": "May ask how it went after Mon, Oct 12", "last": ""}
    fu.note(db, "u", "t1", fu.SENT, "", NOW + timedelta(minutes=5), TODAY)
    assert {view["id"]: view["follow_up"] for view in fu.page_list(db, "u", NOW, TZ)}["t1"]["last"] == "Asked today"


@pytest.mark.parametrize("at, said, expected", [
    ("21:00", "9pm", "May ask how it went Sat, Oct 10 around 8:00 AM, or sooner with the chat open"),        # asks at ten at night: past the hours
    ("20:59", "8:59pm", "May ask how it went today around 9:59 PM"),
    ("06:00", "6am", "May ask how it went Sat, Oct 10 around 8:00 AM, or sooner with the chat open"),        # asks at seven the next morning
    ("07:00", "7am", "May ask how it went Sat, Oct 10 around 8:00 AM"),
])
def test_the_memory_page_names_no_time_the_server_would_not_write_at(at, said, expected):
    db = FakeDB()
    switch_on(db)
    tomorrow = (datetime.fromisoformat(TODAY) + timedelta(days=1)).date().isoformat()
    add_plan(db, at=at, said=said, due=tomorrow if at < "12:00" else TODAY)
    now = NOW - timedelta(hours=4)                                    # half past four, before all of these
    assert fu.page_list(db, "u", now, TZ)[0]["follow_up"]["next"] == expected


def test_the_memory_page_says_nothing_of_it_when_sonic_does_not_start_conversations():
    db = FakeDB()
    add_plan(db)
    assert [view["follow_up"] for view in fu.page_list(db, "u", NOW, TZ)] == [None]
