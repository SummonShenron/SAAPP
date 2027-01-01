"""Check-ins with the person's Muse (backend/utils/muse_checkins.py, backend/services/muse_checkin_service.py): a group apart from the Sonnet study. Driven by a fake Muse and a scripted Sonic over an in-memory
database: no model, no network."""
from concurrent.futures import ThreadPoolExecutor
import re
import time
import asyncio
import inspect
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from backend.auth import isolation_auth as ia
from backend.services import checkin_service as shared
from backend.services import muse_checkin_service as service
from backend.tests.fake_runner_db import FakeDB
from backend.tests.import_app import import_app
from backend.utils import peer_code
from backend.utils import peer_outside
from backend.utils import checkin_tools, checkins, own_things
from backend.utils import muse_checkins as mc
from backend.utils import muse_link as ml
from backend.utils import self_counters, sonnet_link
from backend.utils.time_utils import local_now

app_module = import_app()
USER, TZ = "jack", "America/Chicago"
FLASH, HAIKU = "gemini-test-flash", "claude-test-haiku"
USED = {"input": 100, "output": 20}
POST = "https://www.instagram.com/p/Dgqxj20JAaE/"


def without_ledger(text):
    """A turn's words without the shared ledger block, which carries a code made up each time (backend/tests/test_shared_ledger.py covers it)."""
    return re.sub(r"\n*(?:THE LEDGER \[(\w+)\].*?\[end of ledger \1\]|\[the ledger was shown here: [^\]]*\])\n*", "", text, flags=re.DOTALL)


@pytest.fixture(autouse=True)
def counted(monkeypatch):
    monkeypatch.setenv("CHECKIN_FLASH_MODEL", FLASH)
    monkeypatch.setenv("CHECKIN_HAIKU_MODEL", HAIKU)
    counts = []
    monkeypatch.setattr(service, "record_turn_counts", lambda wanted: counts.append(wanted))
    monkeypatch.setattr(checkins, "who_first", lambda seed, key, peer: "sonic")          # chance decides it; here Sonic has the first go unless a test says otherwise
    ml.forget_allowed()
    sonnet_link.forget_allowed()
    yield counts
    ml.forget_allowed()
    sonnet_link.forget_allowed()


@pytest.fixture()
def db():
    return FakeDB()


def at(hour, days=0, minute=0):
    day = local_now(TZ) + timedelta(days=days)
    return day.replace(hour=hour, minute=minute, second=0, microsecond=0).astimezone(timezone.utc)


NOW = at(22, 0, 30)


def on(db, now=None):
    return mc.set_on(db, USER, True, TZ, now or at(0, -1))


def muse(db, now=NOW):
    """A connected Muse that has just checked in. Returns its key record."""
    live = ml._live_keys(db, USER)
    if live:
        db[ml.KEYS].update_one({"_id": live[0]["_id"]}, {"$set": {"last_seen_at": now}})
        return ml._live_keys(db, USER)[0]
    return ml.authenticate(db, ml.create_key(db, USER, now)["key"], now)


class Sonic:
    """Sonic's scripted turns; keeps what it was told. A reply may be a function of the lookup, to use the tool."""

    def __init__(self, *replies):
        self.replies, self.asked = list(replies), []

    async def __call__(self, model, system, prompt, lookup=None):
        self.asked.append((model, system, prompt))
        reply = self.replies.pop(0)
        if callable(reply):
            reply = await reply(lookup)
        if isinstance(reply, Exception):
            raise reply
        return reply, dict(USED)


def tick(db, sonic, now=NOW, spend=lambda username: True):
    return asyncio.run(service.tick(db, mc.settings(db, USER), now, spend, sonic))


def muse_says(db, reply, now=NOW, end=False, status="found", look=None):
    """Muse claims the waiting request and posts, as its hook's agent does. Returns what the claim told it."""
    key = muse(db, now)
    request_id = ml.next_request(db, key, now)
    view = ml.claim(db, key, request_id, now)
    if look is not None:
        service.peer_lookup(db, key, request_id, look, now)
    assert ml.submit_result(db, key, request_id, {"status": status, "reply": reply, "end": end}, now) == {"ok": True, "kept": True}
    return view


def today(db, now=NOW):
    return mc.for_day(db, USER, local_now(TZ, now).date().isoformat())


def muse_passes(db, now=NOW, reply="PASS"):
    """Muse, offered the start after Sonic passed it, passes too. Returns how the chance then closes."""
    muse_says(db, reply, now)
    return tick(db, Sonic(), now)


def one_exchange(db, now, opening="Hello Muse.", reply="Hello Sonic."):
    """A finished two-message exchange, started by hand."""
    settings = mc.settings(db, USER)
    asyncio.run(service.run_by_hand(db, settings, now, Sonic(opening)))
    muse_says(db, reply, now, end=True)
    tick(db, Sonic(), now)


def requests(db):
    return list(db[ml.REQUESTS].docs.values())


# ---- the queue ------------------------------------------------------------------------------------------------------------------------------------------

def test_a_check_in_and_a_lookup_do_not_block_or_count_against_each_other(db, monkeypatch):
    muse(db)
    ml.create_checkin(db, USER, "hello", "c1", NOW)
    ml.create_request(db, USER, "describe_post", POST, NOW)
    assert sorted(r["kind"] for r in requests(db)) == ["checkin", "describe_post"]
    with pytest.raises(ml.Refused) as busy:
        ml.create_checkin(db, USER, "again", "c2", NOW)
    assert busy.value.code == "busy"
    monkeypatch.setattr(ml, "DAILY_REQUESTS", 1)
    monkeypatch.setattr(ml, "CHECKIN_DAILY_REQUESTS", 1)
    ml.cancel_open(db, USER, NOW)
    assert [r["status"] for r in sorted(requests(db), key=lambda r: r["kind"])] == [ml.WAITING, ml.CANCELLED]       # Settings' Stop leaves the check-in alone
    with pytest.raises(ml.Refused) as capped:
        ml.ensure_room(db, USER, NOW)
    assert capped.value.code == "daily_cap"
    ml.cancel(db, USER, "c1", NOW)
    with pytest.raises(ml.Refused) as capped:
        ml.ensure_checkin_room(db, USER, NOW)
    assert capped.value.code == "daily_cap"
    monkeypatch.setattr(ml, "DAILY_REQUESTS", 2)
    ml.ensure_room(db, USER, NOW)                          # the cancelled check-in does not count against lookups
    assert ml.status(db, USER, NOW)["last_request"]["kind"] == "describe_post"


def test_only_the_link_code_can_save_a_check_in_and_it_is_capped(db):
    muse(db)
    with pytest.raises(ml.Refused):
        ml.clean_target("nothing", "x")
    assert "checkin" not in ml.LOOKUP_KINDS
    for bad in ("", "x" * (ml.MAX_CHECKIN_CHARS + 1)):
        with pytest.raises(ml.Refused) as refused:
            ml.create_checkin(db, USER, bad, "c1", NOW)
        assert refused.value.code == "bad_target"


def test_muse_is_told_nobody_read_it_first_and_to_do_nothing_but_answer(db):
    muse(db)
    on(db)
    assert tick(db, Sonic("Hello Muse.")) == "sent"
    view = muse_says(db, "Hello.")
    words = view["instruction"]
    assert "has NOT read them" in words and "words only" in words and "Say nothing about other people" in words
    assert sonnet_link.INSTRUCTIONS["checkin"] in words                       # the same invitation home Sonnet gets
    assert view["rules"] == ml.CHECKIN_RULES and view["result_shape"] == ml.CHECKIN_SHAPE
    assert view["lookup_path"] == f"/api/muse/requests/{view['request_id']}/lookup"
    assert "Hello Muse." in view["target"] and "--- Sonic [" in view["target"]


# ---- the exchange ---------------------------------------------------------------------------------------------------------------------------------------

def test_three_messages_each_then_the_cap(db, counted):
    muse(db)
    on(db)
    assert tick(db, Sonic("One.")) == "sent" and today(db)["status"] == checkins.QUEUED
    assert tick(db, Sonic()) == "waiting"
    for reply, mine in (("Two.", "Three."), ("Four.", "Five.")):
        muse_says(db, reply)
        sonic = Sonic(mine)
        assert tick(db, sonic) == "sent"
        assert reply in sonic.asked[0][2] and "--- Muse [" in sonic.asked[0][2]
    muse_says(db, "Six.")
    assert tick(db, Sonic()) == checkins.CAP
    record = today(db)
    assert (record["status"], record["end_reason"]) == (checkins.COMPLETED, checkins.CAP)
    assert [(m["from"], m["text"]) for m in record["messages"]] == [("sonic", "One."), ("muse", "Two."), ("sonic", "Three."), ("muse", "Four."), ("sonic", "Five."), ("muse", "Six.")]
    assert [call["reply"] for call in record["peer_calls"]] == ["Two.", "Four.", "Six."] and len(record["sonic_calls"]) == 3
    assert record["peer_calls"][0]["instruction"] == ml.KINDS["checkin"] + ml.OUTSIDE_WORDS and "One." in record["peer_calls"][0]["prompt"]
    totals = {}
    for wanted in counted:
        for key, value in wanted.items():
            totals[key] = totals.get(key, 0) + value
    assert totals == {"muse_checkin_offered": 1, "muse_checkin_sent": 3, "muse_checkin_reply": 3, "muse_checkin_completed": 1}
    assert set(totals) <= set(self_counters.CHECKIN_KEYS)


def test_sonic_passing_sends_muse_nothing(db, counted):
    muse(db)
    on(db)
    assert tick(db, Sonic("PASS: nothing today")) == "offered"
    (offer,) = requests(db)
    assert without_ledger(offer["target"]) == mc.NOTHING_YET and offer["opening"] == "offered"          # nothing of Sonic's goes with the offer
    assert muse_passes(db) == checkins.DECLINED
    record = today(db)
    assert (record["status"], record["pass_reason"], record["messages"]) == (checkins.SKIPPED, "nothing today", [])
    assert {"muse_checkin_passed": 1} in counted


def test_muse_declining_is_recorded_as_muse_declining(db):
    muse(db)
    on(db)
    tick(db, Sonic("Hello."))
    muse_says(db, "PASS: I was not asked to do this")
    sonic = Sonic()
    assert tick(db, sonic) == checkins.CONCLUDED and sonic.asked == []
    record = today(db)
    assert (record["status"], record["peer_passed"], record["peer_pass_reason"], record["ended_by"]) == (checkins.COMPLETED, True, "I was not asked to do this", "peer")
    assert [m["from"] for m in record["messages"]] == ["sonic"]


@pytest.mark.parametrize("reply,end", [("Bye.", True), ("Bye.\nPASS", False)])
def test_when_muse_finishes_sonic_is_not_asked_again(db, reply, end):
    muse(db)
    on(db)
    tick(db, Sonic("Hello."))
    muse_says(db, reply, end=end)
    sonic = Sonic()
    assert tick(db, sonic) == checkins.CONCLUDED and sonic.asked == []
    record = today(db)
    assert (record["ended_by"], record["messages"][-1]["text"]) == ("peer", "Bye.")


def test_when_sonic_says_goodbye_muse_may_answer_once(db):
    muse(db)
    on(db)
    assert tick(db, Sonic("Hello.")) == "sent"
    muse_says(db, "Hi.")
    assert tick(db, Sonic("That is all from me.\nPASS: done")) == "sent"
    muse_says(db, "Bye.")
    assert tick(db, Sonic()) == checkins.CONCLUDED
    record = today(db)
    assert (record["ended_by"], record["pass_reason"], len(record["messages"])) == ("sonic", "done", 4)


def test_muses_goodbye_worded_as_pass_after_this_is_sent_without_that_line_and_ends_it(db):
    muse(db)
    on(db)
    tick(db, Sonic("Hello."))
    muse_says(db, "That is all for now.\nPASS after this.")
    sonic = Sonic()
    assert tick(db, sonic) == checkins.CONCLUDED and sonic.asked == []
    record = today(db)
    assert (record["ended_by"], record["messages"][-1]["text"]) == ("peer", "That is all for now.")


def test_a_refusal_posted_as_failed_keeps_what_muse_said(db, counted):
    muse(db)
    on(db)
    tick(db, Sonic("Hello."))
    muse_says(db, "I only do lookups.", status="failed")
    assert tick(db, Sonic()) == checkins.ERROR
    assert (today(db)["status"], today(db)["peer_error"]) == (checkins.FAILED, "I only do lookups.") and {"muse_checkin_failed": 1} in counted


def test_a_request_nobody_takes_expires(db):
    muse(db)
    on(db)
    tick(db, Sonic("Hello."))
    assert tick(db, Sonic(), NOW + timedelta(minutes=ml.UNCLAIMED_MINUTES + 1)) == checkins.NO_PEER
    assert today(db)["status"] == checkins.EXPIRED


def test_no_muse_means_waiting_then_a_day_written_off(db, counted):
    on(db)
    sonic = Sonic()
    assert tick(db, sonic) == "no_peer_yet" and today(db) is None
    assert tick(db, sonic, at(23)) == checkins.NO_PEER and sonic.asked == []
    assert {"muse_checkin_no_peer": 1} in counted


def test_over_budget_is_recorded_and_sonic_is_not_asked(db, counted):
    muse(db)
    on(db)
    sonic = Sonic()
    assert tick(db, sonic, spend=lambda username: False) == checkins.BUDGET and sonic.asked == []
    assert {"muse_checkin_budget": 1} in counted


def test_switching_off_cancels_what_muse_was_asked(db):
    muse(db)
    on(db)
    tick(db, Sonic("Hello."))
    asyncio.run(service.switch(db, USER, False, TZ))
    assert today(db)["status"] == checkins.CANCELLED and [r["status"] for r in requests(db)] == [ml.CANCELLED]
    assert ml.submit_result(db, muse(db), requests(db)[0]["_id"], {"status": "found", "reply": "late"}, NOW)["kept"] is False


def test_nothing_here_reaches_the_sonnet_study(db):
    muse(db)
    on(db)
    one_exchange(db, NOW)
    assert db[checkins.COLLECTION].docs == {} and checkins.invited_count(db, USER) == 0 and checkins.listing(db, USER) == []


def test_each_model_is_shown_only_its_own_earlier_exchanges_with_muse(db, monkeypatch):
    muse(db)
    on(db)
    monkeypatch.setattr(mc, "arm", lambda seed, index: "flash")
    one_exchange(db, NOW, "About the parser.", "The parser is fine.")
    monkeypatch.setattr(mc, "arm", lambda seed, index: "haiku")
    other = Sonic("PASS")
    asyncio.run(service.run_by_hand(db, mc.settings(db, USER), NOW, other))
    assert other.asked[0][0] == HAIKU and "The parser is fine." not in other.asked[0][2]
    muse_passes(db)
    monkeypatch.setattr(mc, "arm", lambda seed, index: "flash")
    same = Sonic("Following up.")
    asyncio.run(service.run_by_hand(db, mc.settings(db, USER), NOW, same))
    assert "The parser is fine." in same.asked[0][2] and mc.SHARED.strip() in same.asked[0][1]
    assert "The parser is fine." in muse_says(db, "Yes.")["target"]             # Muse is shown the same record


def test_muses_record_says_how_many_exchanges_it_leaves_out(db, monkeypatch):
    muse(db)
    on(db)
    monkeypatch.setattr(mc, "arm", lambda seed, index: "flash")
    for n in range(5):
        one_exchange(db, NOW + timedelta(minutes=n), f"Opening {n}.", f"Reply {n}.")
    text, ids = mc.history(db, USER, "none", arm_name="flash")
    assert len(ids) == 3 and text.startswith("(2 other earlier exchanges are not shown here.")
    assert mc.history(db, USER, "none", ids) == (text, ids)


def test_sonic_is_haiku_with_muse_and_the_first_two_are_pilot():
    assert {mc.arm("seed", n) for n in range(200)} == {"haiku"}
    assert [mc.phase(n) for n in (0, 1, 2)] == ["pilot", "pilot", "main"]


# ---- Muse's lookup --------------------------------------------------------------------------------------------------------------------------------------

def test_muse_can_look_back_during_its_turn_and_it_is_kept(db, monkeypatch, counted):
    muse(db)
    on(db)
    monkeypatch.setattr(mc, "arm", lambda seed, index: "flash")
    one_exchange(db, NOW, "About the parser.", "The parser drops a row.")
    asyncio.run(service.run_by_hand(db, mc.settings(db, USER), NOW, Sonic("Again.")))
    muse_says(db, "I checked.", end=True, look="parser")
    tick(db, Sonic())
    record = [doc for doc in mc._records(db, USER) if doc.get("peer_lookups")][0]
    assert record["peer_lookups"][0]["query"] == "parser" and "drops a row" in record["peer_lookups"][0]["result"]
    assert len(record["looked_up"]) == 1 and {"muse_checkin_lookup_peer": 1} in counted
    exported = [row for row in mc.export(db, USER) if row.get("peer_lookups")][0]
    assert USER not in str(exported["looked_up"]) + str(exported["peer_lookups"][0]["ids"])


def test_a_lookup_is_only_for_the_turn_muse_holds_and_is_limited(db):
    muse(db)
    on(db)
    tick(db, Sonic("Hello."))
    key = muse(db)
    request_id = ml.next_request(db, key, NOW)
    with pytest.raises(ml.Refused):
        service.peer_lookup(db, key, request_id, "", NOW)          # not claimed yet
    ml.claim(db, key, request_id, NOW)
    said = [service.peer_lookup(db, key, request_id, "", NOW) for _ in range(checkin_tools.MAX_LOOKUPS + 1)]
    assert said == [checkin_tools.EMPTY] * checkin_tools.MAX_LOOKUPS + [checkin_tools.USED_UP]
    with pytest.raises(ml.Refused):
        service.peer_lookup(db, {**key, "gen": "another"}, request_id, "", NOW)
    ml.submit_result(db, key, request_id, {"status": "found", "reply": "Hi."}, NOW)
    with pytest.raises(ml.Refused):
        service.peer_lookup(db, key, request_id, "", NOW)


def test_sonics_lookup_is_kept_and_deleting_what_it_saw_takes_the_copy(db, monkeypatch, counted):
    muse(db)
    on(db)
    monkeypatch.setattr(mc, "arm", lambda seed, index: "flash")
    monkeypatch.setattr(checkins, "HISTORY_EXCHANGES", 0)                      # so only the lookup shows it
    monkeypatch.setattr(mc, "history", lambda *args, **kwargs: ("", []))
    one_exchange(db, NOW, "About the parser.", "The parser drops a row.")
    first = mc._records(db, USER)[0]["_id"]

    async def looks(lookup):
        assert "drops a row" in await lookup(checkin_tools.LOOK_UP, {"query": "parser"})
        return "I looked."

    asyncio.run(service.run_by_hand(db, mc.settings(db, USER), NOW, Sonic(looks)))
    record = mc.open_record(db, USER)
    assert record["looked_up"] == [first] and "drops a row" in record["sonic_calls"][0]["lookups"][0]["result"]
    assert {"muse_checkin_lookup_sonic": 1} in counted
    mc.delete(db, USER, first, NOW)
    record = mc.get(db, USER, record["_id"])
    assert "drops a row" not in str(record["sonic_calls"]) and record["history_removed"] is True


def test_deleting_takes_the_words_out_of_the_requests_too(db):
    muse(db)
    on(db)
    one_exchange(db, NOW, "A secret phrase.")
    assert "A secret phrase." in str(requests(db))
    assert asyncio.run(service.remove(db, USER, None)) == 1
    assert requests(db) == [] and mc.listing(db, USER) == [] and "secret phrase" not in str(db[mc.COLLECTION].docs)


# ---- Run now and the schedule ---------------------------------------------------------------------------------------------------------------------------

def test_run_now_says_why_it_cannot(db, monkeypatch):
    allow = lambda username: True
    assert service.run_refusal(db, USER, NOW, allow) == service.NOT_ON
    on(db)
    assert service.run_refusal(db, USER, NOW, allow) == service.NO_MUSE
    muse(db)
    assert service.run_refusal(db, USER, NOW, allow) == ""
    assert service.run_refusal(db, USER, NOW, lambda username: False) == shared.LOW_POWER
    monkeypatch.setattr(mc, "MANUAL_PER_DAY", 0)
    assert service.run_refusal(db, USER, NOW, allow) == service.ENOUGH


def test_a_pass_of_the_schedule_runs_a_press_and_stops_someone_no_longer_allowed(db):
    muse(db)
    on(db)
    assert asyncio.run(service.ask_run(db, USER, NOW, lambda username: True)) == ""
    assert asyncio.run(service.pass_once(db, lambda username: True, NOW, lambda username: True, Sonic("Hello."))) is True
    assert mc.open_record(db, USER)["trigger"] == checkins.MANUAL and not mc.settings(db, USER).get("run_asked_at")
    asyncio.run(service.pass_once(db, lambda username: False, NOW, lambda username: True, Sonic()))
    assert mc.open_record(db, USER) is None


def test_the_schedule_is_started_with_the_server_and_stopped_with_it():
    source = inspect.getsource(app_module.lifespan)
    assert "muse_checkin_service.run_schedule(get_db" in source and "muse_checkin_task.cancel()" in source


# ---- the routes -----------------------------------------------------------------------------------------------------------------------------------------

@pytest.fixture()
def server(monkeypatch, db):
    monkeypatch.setattr(app_module, "get_db", lambda: db)
    monkeypatch.setattr(app_module, "load_directory", lambda: {})
    monkeypatch.setattr(app_module, "is_global_admin", lambda directory, username: username == USER)
    app_module.app.dependency_overrides[ia.get_member_user] = lambda: {"sub": USER}
    yield TestClient(app_module.app, raise_server_exceptions=False)
    app_module.app.dependency_overrides.clear()


def test_the_page_routes_and_muses_lookup_route(server, db):
    assert server.get("/api/muse-checkins").json() == {"available": True, "on": False, "peer_ready": False, "run_asked": False, "items": []}
    assert server.post("/api/muse-checkins/settings", json={"on": True, "tz": TZ}).json()["on"] is True
    assert server.post("/api/muse-checkins/run").status_code == 409             # no Muse
    made = ml.create_key(db, USER)
    headers = {"Authorization": f"Bearer {made['key']}"}
    now = datetime.now(timezone.utc)
    ml.authenticate(db, made["key"], now)
    assert server.post("/api/muse-checkins/run").json()["run_asked"] is True
    asyncio.run(service.run_by_hand(db, mc.settings(db, USER), now, Sonic("Hello.")))
    listed = server.get("/api/muse-checkins").json()["items"]
    assert [item["status"] for item in listed] == [checkins.QUEUED] and not {"phase", "history_ids", "seed", "sonic_arm", "sonic_model"} & set(listed[0])
    request_id = server.get("/api/muse/next?wait=0", headers=headers).json()["request_id"]
    claimed = server.post(f"/api/muse/requests/{request_id}/claim", headers=headers).json()
    assert server.post(claimed["lookup_path"], headers=headers, json={"query": "x"}).json() == {"result": checkin_tools.EMPTY}
    assert server.post(claimed["lookup_path"], json={"query": "x"}).status_code == 401
    assert server.post("/api/muse/requests/nope/lookup", headers=headers, json={}).status_code == 409
    exported = server.get("/api/muse-checkins/export").json()["records"][0]
    assert exported["provider"] == "muse" and "request_id" not in exported and USER not in exported["id"]
    assert server.delete("/api/muse-checkins").json() == {"deleted": 1}


def test_the_routes_refuse_anyone_who_is_not_an_admin(server, db, monkeypatch):
    monkeypatch.setattr(app_module, "is_global_admin", lambda directory, username: False)
    ml.forget_allowed()
    sonnet_link.forget_allowed()
    assert server.get("/api/muse-checkins").json() == {"available": False}
    for method, path in (("post", "/api/muse-checkins/run"), ("get", "/api/muse-checkins/export")):
        assert getattr(server, method)(path).status_code == 403
    assert server.post("/api/muse-checkins/settings", json={"on": True}).status_code == 403


def test_nothing_said_is_logged():
    for module in (service, mc, checkin_tools):
        for line in inspect.getsource(module).splitlines():
            if "logger." in line:
                assert "type(problem).__name__" in line, line


def test_low_power_mode_also_stops_a_later_turn(db, counted):
    muse(db)
    on(db)
    tick(db, Sonic("Hello."))
    muse_says(db, "Hi.")
    sonic = Sonic()
    assert tick(db, sonic, spend=lambda username: False) == checkins.BUDGET and sonic.asked == []
    assert (today(db)["status"], today(db)["end_reason"]) == (checkins.COMPLETED, checkins.BUDGET) and {"muse_checkin_budget": 1} in counted


def test_a_muse_exchange_deleted_while_sonic_is_still_writing_is_not_written_back(db, monkeypatch):
    muse(db)
    on(db)
    monkeypatch.setattr(mc, "arm", lambda seed, index: "flash")
    monkeypatch.setattr(mc, "history", lambda *args, **kwargs: ("", []))       # only the lookup shows it
    one_exchange(db, NOW, "About the parser.", "The parser drops a row.")
    first = mc._records(db, USER)[0]["_id"]

    async def looks_then_it_is_deleted(lookup):
        await lookup(checkin_tools.LOOK_UP, {"query": "parser"})
        mc.delete(db, USER, first, NOW)
        return "I looked."

    asyncio.run(service.run_by_hand(db, mc.settings(db, USER), NOW, Sonic(looks_then_it_is_deleted)))
    record = mc.open_record(db, USER)
    assert "drops a row" not in str(record["sonic_calls"]) and record["sonic_calls"][0]["lookups"][0]["result"] == sonnet_link.REMOVED


def test_an_exchange_deleted_before_muses_reply_is_read_leaves_no_copy(db, monkeypatch):
    muse(db)
    on(db)
    monkeypatch.setattr(mc, "arm", lambda seed, index: "flash")
    monkeypatch.setattr(mc, "history", lambda *args, **kwargs: ("", []))       # only the lookup shows it
    one_exchange(db, NOW, "About the parser.", "The parser drops a row.")
    first = mc._records(db, USER)[0]["_id"]
    asyncio.run(service.run_by_hand(db, mc.settings(db, USER), NOW, Sonic("Again.")))
    key = muse(db)
    request_id = ml.next_request(db, key, NOW)
    ml.claim(db, key, request_id, NOW)
    assert "drops a row" in service.peer_lookup(db, key, request_id, "parser", NOW)
    mc.delete(db, USER, first, NOW)                        # before Muse has answered
    ml.submit_result(db, key, request_id, {"status": "found", "reply": "I checked.", "end": True}, NOW)
    tick(db, Sonic())
    assert "drops a row" not in str(mc._records(db, USER)) and "drops a row" not in str(requests(db))


def test_a_muse_delete_leaves_its_marker_even_if_nothing_more_can_be_written(db, monkeypatch):
    muse(db)
    on(db)
    one_exchange(db, NOW)
    first = mc._records(db, USER)[0]["_id"]

    def down(*args, **kwargs):
        raise RuntimeError("the database went away")

    monkeypatch.setattr(db[mc.COLLECTION], "insert_one", down)
    mc.delete(db, USER, first, NOW)
    marker = db[mc.COLLECTION].find_one({"_id": first})
    assert marker["kind"] == checkins.DELETED and "messages" not in marker


def test_an_exchange_deleted_while_muse_was_searching_is_not_shown(db, monkeypatch):
    muse(db)
    on(db)
    one_exchange(db, NOW, "About the parser.", "The parser drops a row.")
    first = mc._records(db, USER)[0]
    real = mc.note_looked

    def deleted_just_before(*args):
        mc.delete(db, USER, first["_id"], NOW)
        real(*args)

    monkeypatch.setattr(mc, "note_looked", deleted_just_before)
    assert mc.look_up(db, USER, "current", first["sonic_arm"], "parser") == (checkin_tools.EMPTY, [])


def test_muses_lookups_made_at_once_cannot_pass_the_limit(db, monkeypatch):
    muse(db)
    on(db)
    tick(db, Sonic("Hello."))
    key = muse(db)
    request_id = ml.next_request(db, key, NOW)
    ml.claim(db, key, request_id, NOW)
    real = mc.look_up

    def slowly(*args):
        time.sleep(0.05)
        return real(*args)

    monkeypatch.setattr(mc, "look_up", slowly)
    with ThreadPoolExecutor(6) as pool:
        said = list(pool.map(lambda _: service.peer_lookup(db, key, request_id, "", NOW), range(6)))
    assert said.count(checkin_tools.USED_UP) == 6 - checkin_tools.MAX_LOOKUPS and len(requests(db)[0]["lookups"]) == checkin_tools.MAX_LOOKUPS


def shown_then_replied(db, monkeypatch):
    """Exchange A, then exchange B, which shows A to Muse and has its first reply waiting to be read."""
    muse(db)
    on(db)
    monkeypatch.setattr(mc, "arm", lambda seed, index: "flash")
    one_exchange(db, NOW, "About the parser.", "The parser drops a row.")
    first = mc._records(db, USER)[0]["_id"]
    asyncio.run(service.run_by_hand(db, mc.settings(db, USER), NOW, Sonic("Again.")))
    assert "drops a row" in mc.open_record(db, USER)["peer_calls"][0]["prompt"]
    muse_says(db, "Yes?", look="parser")
    return first, mc.open_record(db, USER)["_id"]


def test_an_exchange_deleted_while_sonic_writes_a_later_turn_does_not_come_back(db, monkeypatch):
    first, second = shown_then_replied(db, monkeypatch)

    async def writes_while_it_is_deleted(lookup):
        mc.delete(db, USER, first, NOW)
        return "Still there?"

    assert tick(db, Sonic(writes_while_it_is_deleted)) == "sent"
    record = mc.get(db, USER, second)
    assert len(record["peer_calls"]) == 2 and record["peer_calls"][0]["reply"] == "Yes?"
    for where in (record, mc.export(db, USER), requests(db)):
        assert "drops a row" not in str(where)


def test_an_exchange_deleted_while_muses_reply_is_being_read_does_not_come_back(db, monkeypatch):
    first, second = shown_then_replied(db, monkeypatch)
    real = ml.get_request

    def deleted_after_the_record_was_read(*args):
        mc.delete(db, USER, first, NOW)
        return real(db, USER, mc.get(db, USER, second)["request_id"], NOW) or view

    view = real(db, USER, mc.open_record(db, USER)["request_id"], NOW)
    monkeypatch.setattr(ml, "get_request", deleted_after_the_record_was_read)
    tick(db, Sonic("Still there?"))
    record = mc.get(db, USER, second)
    assert record["peer_calls"][0]["reply"] == "Yes?" and record["peer_lookups"][0]["result"] == sonnet_link.REMOVED
    assert "drops a row" not in str(mc.export(db, USER))


def test_a_delete_waits_for_a_copy_being_written(db, monkeypatch):
    first, second = shown_then_replied(db, monkeypatch)
    real = mc.update
    with ThreadPoolExecutor(1) as pool:
        deleting = []

        def delete_in_the_middle(*args, **kwargs):
            if not deleting:
                deleting.append(pool.submit(mc.delete, db, USER, first, NOW))
                time.sleep(0.1)                              # it must still be waiting when the copies are written
            return real(*args, **kwargs)

        monkeypatch.setattr(mc, "update", delete_in_the_middle)
        mc.keep_peer(db, USER, second, NOW, answer={"reply": "Yes?"})
        deleting[0].result()
    assert "drops a row" not in str(mc.get(db, USER, second))


def test_an_unanswered_check_in_does_not_hold_up_a_lookup(db):
    key = muse(db)
    ml.create_checkin(db, USER, "hello", "c1", NOW)
    ml.claim(db, key, "c1", NOW)                                           # taken, never answered: the lease runs out and it goes back to waiting
    later = NOW + timedelta(seconds=ml.CHECKIN_LEASE_SECONDS + 1)
    key = muse(db, later)
    lookup = ml.create_request(db, USER, "describe_post", POST, later)
    assert ml.next_request(db, key, later) == lookup["request_id"]
    ml.claim(db, key, lookup["request_id"], later)
    assert ml.next_request(db, key, later) == "c1"                         # and the check-in is offered once there is nothing else


def test_history_keeps_how_a_long_exchange_ended(db):
    messages = [{"n": n, "from": mc.SONIC if n % 2 else mc.MUSE, "text": f"turn {n} " + "x" * 2500, "at": NOW} for n in range(1, 5)]
    assert mc.create(db, mc.new_record(USER, "d1", checkins.COMPLETED, "", NOW, messages=messages))
    text, ids = mc.history(db, USER, "none")
    assert "turn 4 " in text and "turn 1 " not in text and ids == [mc.record_id(USER, "d1")] and len(text) <= checkins.HISTORY_CHARS


def test_the_longest_check_in_fits(db):
    now = NOW
    longest = [{"n": n, "from": mc.SONIC if n % 2 else mc.MUSE, "text": "x" * (sonnet_link.TEXT_CHARS if n % 2 else ml.REPLY_CHARS), "at": now} for n in range(1, 2 * mc.MESSAGES_EACH)]
    target = mc.peer_prompt("y" * checkins.HISTORY_CHARS, longest)
    assert len(target) > 20000 and len(target) <= ml.MAX_CHECKIN_CHARS
    muse(db)
    ml.create_checkin(db, USER, target, "c1", now)


def test_a_message_muses_link_refuses_is_not_listed_as_said(db, monkeypatch):
    muse(db)
    on(db)
    tick(db, Sonic("Hello."))
    muse_says(db, "Hi.")
    monkeypatch.setattr(ml, "MAX_CHECKIN_CHARS", 10)
    assert tick(db, Sonic("And again.")) == checkins.NO_PEER
    record = today(db)
    assert [m["text"] for m in record["messages"]] == ["Hello.", "Hi."] and len(record["peer_calls"]) == 1


@pytest.mark.parametrize("ends", ["failed", "lapsed", "stopped"])
def test_what_muse_looked_up_is_kept_when_it_gives_no_answer(db, monkeypatch, ends):
    muse(db)
    on(db)
    monkeypatch.setattr(mc, "arm", lambda seed, index: "flash")
    one_exchange(db, NOW, "About the parser.", "The parser drops a row.")
    asyncio.run(service.run_by_hand(db, mc.settings(db, USER), NOW, Sonic("Again.")))
    second = mc.open_record(db, USER)
    key = muse(db)
    ml.claim(db, key, second["request_id"], NOW)
    service.peer_lookup(db, key, second["request_id"], "parser", NOW)
    if ends == "failed":
        ml.submit_result(db, key, second["request_id"], {"status": "failed", "reply": "No."}, NOW)
        tick(db, Sonic())
    elif ends == "lapsed":
        later = NOW + timedelta(seconds=ml.CHECKIN_LEASE_SECONDS + 1)
        tick(db, Sonic(), later)
        ml.claim(db, muse(db, later), second["request_id"], later)
        tick(db, Sonic(), later + timedelta(seconds=ml.CHECKIN_LEASE_SECONDS + 1))
    else:
        asyncio.run(service.switch(db, USER, False, TZ))
    record = mc.get(db, USER, second["_id"])
    assert record["status"] not in checkins.OPEN_STATES and record["delivered"] is True
    assert [one["query"] for one in record["peer_lookups"]] == ["parser"]


def test_a_sleeping_muse_is_still_sent_the_check_in_and_answers_when_it_wakes(db):
    muse(db, NOW - timedelta(minutes=14))                                  # asleep: it looked in a quarter of an hour ago
    on(db)
    assert not ml.is_connected(db, USER, NOW)                              # too long for a lookup someone is waiting on
    assert service.run_refusal(db, USER, NOW, lambda username: True) == ""
    assert tick(db, Sonic("Hello.")) == "sent"
    muse_says(db, "Just woke.", NOW + timedelta(minutes=15))
    tick(db, Sonic("Good morning."), NOW + timedelta(minutes=15))
    assert [m["text"] for m in today(db)["messages"]] == ["Hello.", "Just woke.", "Good morning."]


def test_a_muse_gone_too_long_is_waited_for_not_written_to(db):
    muse(db, NOW - timedelta(minutes=45))                                  # missed two looks and more
    on(db)
    assert service.run_refusal(db, USER, NOW, lambda username: True) == service.NO_MUSE
    sonic = Sonic()
    assert tick(db, sonic) == "no_peer_yet" and sonic.asked == [] and requests(db) == []


def test_the_page_counts_a_sleeping_muse_as_there(db):
    muse(db, datetime.now(timezone.utc) - timedelta(minutes=14))
    on(db)
    assert service.page(db, USER)["peer_ready"] is True


def test_muse_has_a_quarter_of_an_hour_for_a_check_in_turn_but_not_for_a_lookup(db):
    key = muse(db)
    ml.create_checkin(db, USER, "hello", "c1", NOW)
    ml.claim(db, key, "c1", NOW)
    slow = NOW + timedelta(minutes=14)
    assert ml.submit_result(db, muse(db, slow), "c1", {"status": "found", "reply": "Hi."}, slow) == {"ok": True, "kept": True}
    lookup = ml.create_request(db, USER, "describe_post", POST, muse(db, slow) and slow)["request_id"]
    ml.claim(db, muse(db, slow), lookup, slow)
    late = slow + timedelta(seconds=ml.LEASE_SECONDS + 1)
    assert ml.submit_result(db, muse(db, late), lookup, {"status": "found"}, late) == {"ok": True, "kept": False}


def test_a_check_in_put_back_waits_past_muses_next_look(db):
    key = muse(db)
    ml.create_checkin(db, USER, "hello", "c1", NOW)
    nearly = NOW + timedelta(minutes=ml.UNCLAIMED_MINUTES - 1)             # picked up at the end of its hour
    ml.claim(db, muse(db, nearly), "c1", nearly)
    lapsed = nearly + timedelta(seconds=ml.CHECKIN_LEASE_SECONDS + 1)
    assert ml.next_request(db, muse(db, lapsed), lapsed) == "c1"
    after = lapsed + timedelta(minutes=16)
    assert ml.next_request(db, muse(db, after), after) == "c1"


def test_exchanges_from_the_protocol_before_are_remembered_but_the_pilot_is_counted_afresh(db, monkeypatch):
    muse(db)
    on(db)
    monkeypatch.setattr(mc, "arm", lambda seed, index: "flash")
    one_exchange(db, NOW, "About the parser.", "The parser is fine.")
    (made,) = [doc for doc in list(db[mc.COLLECTION].docs.values()) if doc.get("messages")]
    assert mc.PROTOCOL_VERSION == "muse-0.9" == made["protocol_version"] and mc.invited_count(db, USER) == 1
    db[mc.COLLECTION].update_one({"_id": made["_id"]}, {"$set": {"protocol_version": "muse-0.1"}})
    assert "The parser is fine." in mc.history(db, USER, "none", arm_name="flash")[0] and mc.invited_count(db, USER) == 0
    db[mc.COLLECTION].update_one({"_id": made["_id"]}, {"$set": {"protocol_version": "muse-0.3"}})
    assert "The parser is fine." in mc.history(db, USER, "none", arm_name="flash")[0]
    db[mc.COLLECTION].update_one({"_id": made["_id"]}, {"$set": {"protocol_version": "muse-0.4"}})
    assert "The parser is fine." in mc.history(db, USER, "none", arm_name="flash")[0]


# ---- Muse may start (protocol muse-0.3) ------------------------------------------------------------------------------------------------------------

def muse_first(monkeypatch):
    monkeypatch.setattr(checkins, "who_first", lambda seed, key, peer: peer)


def test_muse_can_start_and_each_side_writes_three(db, counted, monkeypatch):
    muse_first(monkeypatch)
    muse(db)
    on(db)
    sonic = Sonic("Hello back.", "And again.", "Last from me.")
    assert tick(db, sonic) == "offered" and sonic.asked == []
    first = muse_says(db, "Morning, Sonic.")
    assert first["instruction"] == ml.CHECKIN_OFFERED + ml.OUTSIDE_WORDS and without_ledger(first["target"]) == mc.NOTHING_YET and first["kind"] == ml.CHECKIN
    assert tick(db, sonic) == "sent" and checkins.ASK_NEXT in sonic.asked[0][2] and "Morning, Sonic." in sonic.asked[0][2]
    second = muse_says(db, "Two.")
    assert second["instruction"] == ml.CHECKIN_OPENED + ml.OUTSIDE_WORDS and "Morning, Sonic." in second["target"] and mc.NOTHING_YET not in second["target"]
    assert tick(db, sonic) == "sent"
    muse_says(db, "Three.")
    assert tick(db, sonic) == checkins.CAP          # Muse has written its three: Sonic's third ends it, and is not sent for a fourth
    record = today(db)
    assert [m["from"] for m in record["messages"]] == [mc.MUSE, mc.SONIC] * 3 and len(requests(db)) == 3
    assert (record["first"], record["opened_by"], record.get("decision"), record["status"]) == (mc.MUSE, mc.MUSE, None, checkins.COMPLETED)
    assert {"muse_checkin_peer_opened": 1} in counted and mc.listing(db, USER)[0]["opened_by"] == mc.MUSE


@pytest.mark.parametrize("reply, end, status, reason", [("PASS: nothing to add", False, "found", "nothing to add"), ("", True, "found", "")])
def test_when_muse_passes_the_start_sonic_is_offered_it(db, counted, monkeypatch, reply, end, status, reason):
    muse_first(monkeypatch)
    muse(db)
    on(db)
    sonic = Sonic("I will open, then.")
    assert tick(db, sonic) == "offered"
    muse_says(db, reply, end=end, status=status)
    assert tick(db, sonic) == "sent" and checkins.ASK_FIRST in sonic.asked[0][2]
    record = today(db)
    assert (record["opened_by"], record["peer_passed"], record["peer_pass_reason"], record["decision"]) == (mc.SONIC, True, reason, "send")
    assert muse_says(db, "Good.", end=True)["instruction"] == ml.KINDS[ml.CHECKIN] + ml.OUTSIDE_WORDS
    assert {"muse_checkin_peer_passed": 1} in counted and {"muse_checkin_passed": 1} not in counted


def test_when_muse_and_sonic_both_pass_nobody_starts(db, counted, monkeypatch):
    muse_first(monkeypatch)
    muse(db)
    on(db)
    sonic = Sonic("PASS: quiet here")
    tick(db, sonic)
    muse_says(db, "PASS: nothing from me")
    assert tick(db, sonic) == checkins.DECLINED
    record = today(db)
    assert (record["status"], record["pass_reason"], record["peer_pass_reason"], record["messages"]) == (checkins.SKIPPED, "quiet here", "nothing from me", [])
    assert len(requests(db)) == 1 and {"muse_checkin_peer_passed": 1} in counted and {"muse_checkin_passed": 1} in counted


def test_muse_saying_nothing_to_the_offer_without_ending_is_a_failed_day(db, monkeypatch):
    muse_first(monkeypatch)
    muse(db)
    on(db)
    sonic = Sonic()
    tick(db, sonic)
    muse_says(db, "")
    assert tick(db, sonic) == checkins.ERROR and today(db)["status"] == checkins.FAILED and sonic.asked == []


def test_over_budget_when_muse_passes_sonic_is_not_asked(db, monkeypatch):
    muse_first(monkeypatch)
    muse(db)
    on(db)
    sonic = Sonic()
    tick(db, sonic)
    muse_says(db, "PASS")
    assert tick(db, sonic, spend=lambda username: False) == checkins.BUDGET and sonic.asked == []


def test_muses_offer_is_in_the_words_sonic_is_given():
    assert checkins.INVITATION in ml.CHECKIN_OFFERED and "has chosen to contact you" not in ml.CHECKIN_OFFERED + ml.CHECKIN_OPENED
    assert "do not open apps or connectors" in ml.CHECKIN_OFFERED and "do not open apps or connectors" in ml.CHECKIN_OPENED


def test_only_a_check_in_is_ever_worded_as_an_opening(db):
    muse(db)
    ml.create_checkin(db, USER, "target", "r1", NOW, [], ml.CHANNEL, "offered")
    assert "opening" not in db[ml.REQUESTS].docs["r1"]
    ml.create_checkin(db, USER, "target", "r2", NOW, [], ml.CHECKIN, "offered")
    assert db[ml.REQUESTS].docs["r2"]["opening"] == "offered"


def test_nothing_of_sonics_counts_as_delivered_on_an_offer_muse_passed(db, monkeypatch):
    muse_first(monkeypatch)
    muse(db)
    on(db)
    sonic = Sonic("PASS")
    tick(db, sonic)
    muse_says(db, "PASS")
    assert tick(db, sonic) == checkins.DECLINED
    assert today(db)["delivered"] is False


def test_the_days_limit_leaves_room_for_an_offer_on_every_chance():
    assert (mc.MANUAL_PER_DAY + 2) * (sonnet_link.MAX_MESSAGES[sonnet_link.CHECKIN] // 2 + 1) <= ml.CHECKIN_DAILY_REQUESTS


def test_sonic_is_shown_its_own_things_and_one_begun_under_an_earlier_version_is_not(db):
    muse(db)
    on(db)
    first, second = Sonic("Hello Muse."), Sonic("And again.")
    asyncio.run(service.run_by_hand(db, mc.settings(db, USER), NOW, first))
    assert own_things.HEADER in first.asked[0][1] and own_things.JOBS in first.asked[0][1]
    (made,) = [doc for doc in db[mc.COLLECTION].docs.values() if doc.get("messages")]
    db[mc.COLLECTION].update_one({"_id": made["_id"]}, {"$set": {"protocol_version": "muse-0.3"}})
    muse_says(db, "Hello Sonic.")
    tick(db, second)
    assert own_things.HEADER not in second.asked[0][1]


def readable(monkeypatch, repo="someone/thing"):
    """A selected public repository, with what a read returns made up here (backend/tests/test_peer_code.py covers the reading)."""
    monkeypatch.setattr(peer_code, "repo_for", lambda username: repo)
    monkeypatch.setattr(peer_code, "look", lambda username, found_in, args: f"code of {found_in} for {peer_code.asked(args)}")


def test_sonic_and_muse_can_read_the_code_in_a_check_in_and_both_are_on_the_record(db, monkeypatch, counted):
    readable(monkeypatch)
    muse(db)
    on(db)
    seen = {}

    async def reads(lookup):
        seen["names"] = [one["name"] for one in lookup.declarations]
        assert lookup.declaration == checkin_tools.SONIC_DECLARATION and "`ledger`" in lookup.declaration["description"]
        seen["found"] = await lookup(peer_code.NAME, {"path": "a.py"})
        return "I read a.py. What would you check there?"

    sonic = Sonic(reads)
    monkeypatch.setattr(mc.checkins, "who_first", lambda seed, key, peer: mc.SONIC)
    tick(db, sonic)
    assert seen == {"names": [checkin_tools.LOOK_UP, peer_code.NAME, peer_outside.NAME], "found": "code of someone/thing for path: a.py"}
    assert peer_code.about("someone/thing", "Muse") in sonic.asked[0][1]
    key = muse(db)
    request_id = ml.next_request(db, key, NOW)
    view = ml.claim(db, key, request_id, NOW)
    assert view["instruction"].endswith(ml.CODE_WORDS + ml.OUTSIDE_WORDS) and today(db)["peer_calls"][-1]["instruction"] == view["instruction"]
    got = [service.peer_lookup(db, key, request_id, None, NOW, code={"find": "x"}) for _ in range(peer_code.MAX_LOOKS + 1)]
    assert got == ["code of someone/thing for find: x"] * peer_code.MAX_LOOKS + [peer_code.USED_UP]
    made = today(db)
    assert made["code_repo"] == "someone/thing" and made["sonic_calls"][0]["lookups"][0]["tool"] == peer_code.NAME
    names = [name for wanted in counted for name in wanted]
    assert names.count("muse_peer_code_read") == 1 + peer_code.MAX_LOOKS and "peer_code_read" not in names and "muse_checkin_lookup_sonic" not in names


def test_the_record_keeps_the_instruction_muse_was_sent_when_it_may_read_code(db, monkeypatch):
    readable(monkeypatch)
    muse(db)
    on(db)
    monkeypatch.setattr(mc.checkins, "who_first", lambda seed, key, peer: mc.MUSE)
    sonic = Sonic("Hello Muse. What are you reading?")
    tick(db, sonic)
    first = muse_says(db, "Morning, Sonic.")
    assert first["instruction"] == ml.CHECKIN_OFFERED + ml.CODE_WORDS + ml.OUTSIDE_WORDS and today(db)["peer_calls"][0]["instruction"] == first["instruction"]
    assert tick(db, sonic) == "sent"
    second = muse_says(db, "Two.")
    assert second["instruction"] == ml.CHECKIN_OPENED + ml.CODE_WORDS + ml.OUTSIDE_WORDS and today(db)["peer_calls"][1]["instruction"] == second["instruction"]


def test_a_check_in_with_no_public_repository_offers_muse_no_code(db, monkeypatch):
    readable(monkeypatch, repo="")
    muse(db)
    on(db)
    monkeypatch.setattr(mc.checkins, "who_first", lambda seed, key, peer: mc.SONIC)
    tick(db, Sonic("Hello Muse."))
    key = muse(db)
    request_id = ml.next_request(db, key, NOW)
    assert ml.CODE_WORDS not in ml.claim(db, key, request_id, NOW)["instruction"]
    with pytest.raises(ml.Refused):
        service.peer_lookup(db, key, request_id, None, NOW, code={"find": "x"})
