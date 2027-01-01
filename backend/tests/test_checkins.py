"""Check-ins (backend/utils/checkins.py, backend/services/checkin_service.py): Sonic's own chance to talk with home Sonnet. No model and no real database here:
Sonic's words are scripted and home Sonnet posts through the link's own functions, as the worker's calls do."""
import asyncio
import inspect
import re
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.auth import isolation_auth as ia
from backend.services import checkin_service as service
from backend.tests.fake_runner_db import FakeDB
from backend.tests.import_app import import_app
from backend.utils import checkin_chats, checkin_tools
from backend.utils import checkins as ck
from backend.utils import memory_erase
from backend.utils import own_things
from backend.utils import peer_code
from backend.utils import shared_ledger
from backend.utils import peer_outside
from backend.utils import muse_link as ml_words
from backend.utils import self_counters
from backend.utils import curiosity_file, shared_ledger
from backend.utils import sonnet_link as sl
from backend.utils.time_utils import local_now

app_module = import_app()
USER, TZ = "jack", "America/Chicago"
FLASH, HAIKU = "gemini-test-flash", "claude-test-haiku"
USED = {"input": 100, "output": 20}
WHO_FIRST = ck.who_first          # the real one: a fixture pins the order for the rest


def without_ledger(text):
    """A turn's words without the shared ledger block, which carries a code made up each time (backend/tests/test_shared_ledger.py covers it)."""
    return re.sub(r"\n*(?:THE LEDGER \[(\w+)\].*?\[end of ledger \1\]|\[the ledger was shown here: [^\]]*\])\n*", "", text, flags=re.DOTALL)


@pytest.fixture(autouse=True)
def fixed_models_and_counts(monkeypatch):
    monkeypatch.setenv("CHECKIN_FLASH_MODEL", FLASH)
    monkeypatch.setenv("CHECKIN_HAIKU_MODEL", HAIKU)
    counts = []
    monkeypatch.setattr(service, "record_turn_counts", lambda wanted: counts.append(wanted))
    monkeypatch.setattr(ck, "who_first", lambda seed, key, peer: sl.SONIC)          # chance decides it; here Sonic has the first go unless a test says otherwise
    sl.forget_allowed()
    yield counts
    sl.forget_allowed()


@pytest.fixture()
def db():
    return FakeDB()


def at(hour, days=0, minute=0):
    """That hour of the person's own day, today or `days` from now, as the UTC moment the code is handed."""
    day = local_now(TZ) + timedelta(days=days)
    return day.replace(hour=hour, minute=minute, second=0, microsecond=0).astimezone(timezone.utc)


def on(db, now=None):
    return ck.set_on(db, USER, True, TZ, now or at(0, -1))


def home(db, now):
    """A home worker that can take check-ins, seen just now. Returns its key record."""
    made = sl.create_key(db, USER, now) if not sl._live_keys(db, USER) else None
    key = sl.authenticate(db, made["key"]) if made else sl._live_keys(db, USER)[0]
    sl.check_in(db, key, now, checkins=True)
    return key


class Sonic:
    """Sonic's scripted turns; keeps what it was told."""

    def __init__(self, *replies):
        self.replies, self.asked = list(replies), []

    async def __call__(self, model, system, prompt, lookup=None):
        self.asked.append((model, system, prompt))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply, dict(USED)


def tick(db, now, sonic, spend=lambda username: True):
    return asyncio.run(service.tick(db, ck.settings(db, USER), now, spend, sonic))


def sonnet_says(db, now, text, kind="answer", **extra):
    """Home Sonnet takes the waiting thread and posts, the way the worker does."""
    key = home(db, now)
    thread_id = sl.next_thread(db, key, now, checkins=True)
    view = sl.claim(db, key, thread_id, now)
    body = {"kind": kind, "to": "sonic", "text": text, "claim_token": view["claim_token"], "model": "claude-sonnet-test", **extra}
    assert sl.post_from_home(db, key, thread_id, body, now) == {"ok": True, "kept": True}
    return view


def today(db, now):
    return ck.for_day(db, USER, local_now(TZ, now).date().isoformat())


def sonnet_passes(db, now, text="PASS"):
    """Home Sonnet, offered the start after Sonic passed it, passes too. Returns how the chance then closes."""
    view = sonnet_says(db, now, text)
    assert view["messages"] == []
    return tick(db, now, Sonic())


def nothing_of_sonics_was_sent(db):
    return not any(m["from"] == sl.SONIC for doc in db[sl.THREADS].docs.values() for m in doc["messages"])


# ---- switched on, and when --------------------------------------------------------------------------------------------------------------------------

def test_it_is_off_until_switched_on_and_the_seed_is_kept(db):
    assert ck.settings(db, USER) == {} and ck.turned_on(db) == []
    first = on(db)
    ck.set_on(db, USER, False)
    again = ck.set_on(db, USER, True, TZ)
    assert first["seed"] == again["seed"] and len(first["seed"]) >= 16 and [s["username"] for s in ck.turned_on(db)] == [USER]
    ck.set_on(db, USER, False)
    assert ck.turned_on(db) == []


def test_each_days_moment_is_in_waking_hours_and_every_chance_is_one_that_shows_the_record():
    days = [f"day-{n}" for n in range(200)]
    hours = {ck.moment("seed", day)[0] for day in days}
    assert min(hours) == ck.FIRST_HOUR and max(hours) == ck.LAST_HOUR - 1
    assert {ck.cell(seed, n) for seed in ("seed", "another") for n in range(400)} == {("B", "haiku")}
    assert [ck.phase(n) for n in (0, 3, 4)] == ["pilot", "pilot", "main"]


@pytest.mark.parametrize("reply,kind,text", [
    ("PASS", "pass", ""), ("pass.", "pass", ""), ("  Pass!\n", "pass", ""), ("PASS: nothing to ask today", "pass", "nothing to ask today"), ("PASS\nquiet day", "pass", "quiet day"),
    ("Pass me your view on this: tabs or spaces?", "send", "Pass me your view on this: tabs or spaces?"), ("pass: the salt, please, is an old joke", "send", "pass: the salt, please, is an old joke"),
    ("I would rather not guess. What do you think?", "send", "I would rather not guess. What do you think?"), ("", "none", ""), (None, "none", ""),
])
def test_what_sonics_answer_is_taken_to_be(reply, kind, text):
    assert ck.read_reply(reply) == (kind, text)


def test_nothing_happens_before_the_moment(db, fixed_models_and_counts):
    seed = on(db)["seed"]
    now = at(8)
    home(db, now)
    sonic = Sonic()
    assert tick(db, now, sonic) == "early" and sonic.asked == [] and today(db, now) is None
    hour, minute = ck.moment(seed, local_now(TZ, now).date().isoformat())
    assert tick(db, at(hour, 0, minute) - timedelta(minutes=1), sonic) == "early"


def test_no_home_worker_means_waiting_and_then_a_day_written_off(db, fixed_models_and_counts):
    on(db)
    sonic = Sonic()
    assert tick(db, at(22, 0, 30), sonic) == "no_peer_yet" and today(db, at(22)) is None
    assert tick(db, at(23), sonic) == ck.NO_PEER
    record = today(db, at(23))
    assert (record["status"], record["end_reason"], record["invited"]) == (ck.SKIPPED, ck.NO_PEER, False) and sonic.asked == [] and {"checkin_no_peer": 1} in fixed_models_and_counts
    assert tick(db, at(23, 0, 5), sonic) == "done_today"


def test_an_old_worker_is_neither_counted_as_there_nor_given_a_check_in(db):
    on(db)
    now = at(22, 0, 30)
    made = sl.create_key(db, USER, now)
    key = sl.authenticate(db, made["key"])
    sl.check_in(db, key, now)                              # an older worker: it asks for work and says nothing about check-ins
    assert sl.is_connected(db, USER, now) and not sl.checkin_ready(db, USER, now)
    assert tick(db, now, Sonic()) == "no_peer_yet"
    home(db, now)
    assert tick(db, now, Sonic("Hello.")) == "sent"
    assert sl.next_thread(db, key, now) is None and sl.next_thread(db, key, now, checkins=True) is not None


def test_switching_on_after_the_day_has_closed_records_no_miss(db):
    on(db, at(23, 0, 10))
    assert tick(db, at(23, 0, 20), Sonic()) == "switched_on_too_late" and today(db, at(23)) is None


def test_over_budget_is_recorded_and_sonic_is_not_asked(db, fixed_models_and_counts):
    on(db)
    now = at(22, 0, 30)
    home(db, now)
    sonic = Sonic()
    assert tick(db, now, sonic, spend=lambda username: False) == ck.BUDGET and sonic.asked == []
    assert (today(db, now)["status"], today(db, now)["end_reason"]) == (ck.SKIPPED, ck.BUDGET) and {"checkin_budget": 1} in fixed_models_and_counts
    assert today(db, now)["peer_history"] is False                                 # what the worker on offer was is noted on these days too


# ---- the exchange -----------------------------------------------------------------------------------------------------------------------------------

def test_passing_is_recorded_with_the_record_made_first(db, fixed_models_and_counts):
    on(db)
    now = at(22, 0, 30)
    home(db, now)

    class Watching(Sonic):
        async def __call__(self, model, system, prompt, lookup=None):
            assert today(db, now)["status"] == ck.PROPOSED          # on record before Sonic decides
            return await super().__call__(model, system, prompt, lookup)

    sonic = Watching("PASS: not today")
    assert tick(db, now, sonic) == "offered" and sonnet_passes(db, now) == ck.DECLINED
    record = today(db, now)
    assert (record["status"], record["decision"], record["pass_reason"], record["invited"], record["messages"]) == (ck.SKIPPED, "pass", "not today", True, [])
    assert record["usage"] == {"calls": 1, "input": 100, "output": 20} and nothing_of_sonics_was_sent(db)
    assert {"checkin_offered": 1} in fixed_models_and_counts and {"checkin_passed": 1} in fixed_models_and_counts


def test_the_opening_turn_is_the_frozen_invitation_with_nothing_about_the_person(db, monkeypatch):
    as_condition(monkeypatch, "A", "flash")
    on(db)
    now = at(22, 0, 30)
    home(db, now)
    sonic = Sonic("PASS")
    tick(db, now, sonic)
    model, system, prompt = sonic.asked[0]
    assert model == FLASH and prompt.startswith(ck.INVITATION) and prompt.endswith(ck.ASK_FIRST) and "Earlier exchanges" not in prompt
    assert ck.ABOUT_PEER in system and "WHO YOU ARE" in system and USER not in system + prompt


def test_a_whole_exchange_runs_to_the_cap_and_keeps_every_word(db, fixed_models_and_counts, monkeypatch):
    as_condition(monkeypatch, "A", "flash")
    on(db)
    now = at(22, 0, 30)
    home(db, now)
    sonic = Sonic("What do you notice first in a codebase?", "Why that?", "Then I will leave it there.")
    assert tick(db, now, sonic) == "sent" and today(db, now)["status"] == ck.QUEUED
    assert tick(db, now, sonic) == "waiting" and len(sonic.asked) == 1
    for number, reply in enumerate(("The names.", "They say what the writer meant."), 1):
        sonnet_says(db, now, reply)
        assert tick(db, now, sonic) == "sent"
        assert len(today(db, now)["messages"]) == number * 2 + 1
    sonnet_says(db, now, "Good talk.")
    assert tick(db, now, sonic) == ck.CAP
    record = today(db, now)
    assert (record["status"], record["delivered"], record["peer_model"], record["sonic_model"]) == (ck.COMPLETED, True, "claude-sonnet-test", FLASH)
    assert [(m["from"], m["text"]) for m in record["messages"]] == [("sonic", "What do you notice first in a codebase?"), ("sonnet", "The names."), ("sonic", "Why that?"),
                                                                     ("sonnet", "They say what the writer meant."), ("sonic", "Then I will leave it there."), ("sonnet", "Good talk.")]
    assert [asked[0] for asked in sonic.asked] == [FLASH, FLASH, FLASH] and record["usage"]["calls"] == 3       # one exchange keeps one model, though Sonnet has now spoken
    assert "The names." in sonic.asked[1][2] and sonic.asked[1][2].endswith(ck.ASK_NEXT)
    assert sum(c.get("checkin_reply", 0) for c in fixed_models_and_counts) == 3 and sum(c.get("checkin_sent", 0) for c in fixed_models_and_counts) == 3
    assert {"checkin_completed": 1} in fixed_models_and_counts
    assert tick(db, now + timedelta(minutes=1), sonic) == "done_today"


def test_sonic_can_end_it_and_so_can_sonnet(db):
    on(db)
    now = at(22, 0, 30)
    home(db, now)
    sonic = Sonic("Hello.", "PASS: that will do")
    tick(db, now, sonic)
    sonnet_says(db, now, "Hello yourself.")
    assert tick(db, now, sonic) == ck.CONCLUDED
    record = today(db, now)
    assert (record["status"], record["ended_by"], record["pass_reason"], len(record["messages"])) == (ck.COMPLETED, "sonic", "that will do", 2)
    assert [doc["status"] for doc in db[sl.THREADS].docs.values()] == [sl.DONE]

    later = at(22, 1, 30)
    home(db, later)
    sonic = Sonic("Once more?")
    tick(db, later, sonic)
    sonnet_says(db, later, "Only to say goodbye.", end=True)
    assert tick(db, later, sonic) == ck.CONCLUDED and today(db, later)["ended_by"] == "peer" and len(sonic.asked) == 1


def test_every_chance_shows_the_record_of_the_latest_exchanges(db):
    on(db)
    for day in range(1, 7):
        now = at(22, day, 30)
        home(db, now)
        sonic = Sonic(f"Question {day}?", "PASS")
        tick(db, now, sonic)
        record = today(db, now)
        assert record["condition"] == "B" and sonic.asked[0][0] == HAIKU == record["sonic_model"]
        sonnet_says(db, now, f"Answer {day}.")
        tick(db, now, sonic)
        prompt, earlier = sonic.asked[0][2], [f"Answer {before}." for before in range(1, day)]
        assert (ck.INVITATION in sonic.asked[1][2]) and (("Earlier exchanges" in sonic.asked[1][2]) == ("Earlier exchanges" in prompt))
        assert len(record["history_ids"]) == min(len(earlier), ck.HISTORY_EXCHANGES) and all(words in prompt for words in earlier[-ck.HISTORY_EXCHANGES:])
        assert not any(words in prompt for words in earlier[:-ck.HISTORY_EXCHANGES])


@pytest.mark.parametrize("version,shown", [("0.7", True), ("0.9", True), (ck.PROTOCOL_VERSION, True), ("0.6", False)])
def test_what_was_said_under_the_protocol_before_is_still_remembered(db, version, shown):
    now = at(12)
    old = a_past(db, now)
    db[ck.COLLECTION].update_one({"_id": old}, {"$set": {"protocol_version": version}})
    assert (ck.history(db, USER, "none", arm="haiku")[1] == [old]) is shown
    assert (ck.look_up(db, USER, "none", "haiku", "names")[1] == [old]) is shown


def test_a_worded_goodbye_does_not_change_how_an_opening_is_read():
    words = "What do you make of this?\nPASS after this."
    assert ck.read_opening(words) == ("send", words)


def test_history_keeps_how_a_long_exchange_ended(db):
    now = at(12)
    messages = [{"n": n, "from": "sonic" if n % 2 else "sonnet", "text": f"turn {n} " + "x" * 2500, "at": now} for n in range(1, 5)]
    ck.create(db, ck.new_record(USER, "d1", ck.COMPLETED, "", now, messages=messages))
    text, ids = ck.history(db, USER, "none")
    assert "turn 4 " in text and "turn 1 " not in text and ids == [ck.record_id(USER, "d1")] and len(text) <= ck.HISTORY_CHARS


def test_what_is_left_out_is_counted_only_among_this_models_own_exchanges(db):
    now = at(12)
    mine = [a_past(db, now, f"d{n}", f"answer {n}") for n in range(1, 6)]
    a_past(db, now, "e1", "another model's", arm="flash")
    text, ids = ck.history(db, USER, "none", arm="haiku")
    assert ids == mine[2:] and text.startswith("(2 other earlier exchanges are not shown here.")
    assert ck.history(db, USER, "none", ids) == (text, ids)              # a later turn passes only the ids: whose they were is read from the records


def test_history_holds_only_answered_finished_exchanges_within_the_size_limit(db):
    now = at(12)
    for day, status, speaker, size in (("d1", ck.COMPLETED, "sonnet", 10), ("d2", ck.SKIPPED, "sonic", 10), ("d3", ck.QUEUED, "sonnet", 10), ("d4", ck.COMPLETED, "sonnet", 4000), ("d5", ck.COMPLETED, "sonnet", 4000)):
        ck.create(db, ck.new_record(USER, day, status, "", now, messages=[{"n": 1, "from": speaker, "text": day * (size // 2), "at": now}]))
    text, ids = ck.history(db, USER, "none")
    assert ids == [ck.record_id(USER, "d5")] and len(text) <= ck.HISTORY_CHARS          # d4 is dropped to fit; d2 had no answer; d3 is still open
    assert text.startswith("(2 other earlier exchanges are not shown here.")             # d1 and d4: what a search reaches, so not d2 or d3
    assert ck.history(db, USER, "none", ids) == (text, ids)                              # the later turns are shown the same words
    assert ck.history(db, USER, "none", [ck.record_id(USER, "d1")])[1] == [ck.record_id(USER, "d1")]


# ---- when it goes wrong -----------------------------------------------------------------------------------------------------------------------------

def test_a_model_failure_is_a_failed_day_and_nothing_is_sent(db, fixed_models_and_counts):
    on(db)
    now = at(22, 0, 30)
    home(db, now)
    assert tick(db, now, Sonic(RuntimeError("boom"))) == ck.ERROR
    assert (today(db, now)["status"], today(db, now)["end_reason"]) == (ck.FAILED, ck.ERROR) and db[sl.THREADS].docs == {} and {"checkin_failed": 1} in fixed_models_and_counts


def test_a_reply_that_never_comes_expires_and_says_whether_it_arrived(db):
    on(db)
    now = at(20)
    seed = ck.settings(db, USER)["seed"]
    hour, minute = ck.moment(seed, local_now(TZ, now).date().isoformat())
    now = at(hour, 0, minute)
    home(db, now)
    sonic = Sonic("Anyone there?")
    tick(db, now, sonic)
    assert tick(db, now + timedelta(seconds=sl.WAIT_SECONDS_FOR["checkin"] + 1), sonic) == ck.NO_PEER
    assert (today(db, now)["status"], today(db, now)["end_reason"]) == (ck.EXPIRED, ck.NO_PEER)


def test_a_worker_that_could_not_answer_is_not_recorded_as_having_spoken(db):
    on(db)
    now = at(22, 0, 30)
    home(db, now)
    sonic = Sonic("Hello.")
    tick(db, now, sonic)
    sonnet_says(db, now, "Home Sonnet has reached its limit for today.", failed=True)
    assert tick(db, now, sonic) == ck.ERROR
    record = today(db, now)
    assert record["status"] == ck.FAILED and [m["from"] for m in record["messages"]] == ["sonic"] and record["delivered"]


def test_a_turn_cut_off_mid_decision_is_closed_after_a_while(db):
    on(db)
    now = at(22, 0, 30)
    ck.create(db, ck.new_record(USER, local_now(TZ, now).date().isoformat(), ck.PROPOSED, "", now, invited=True))
    assert tick(db, now + timedelta(minutes=1), Sonic()) == "deciding"
    assert tick(db, now + timedelta(minutes=service.STUCK_MINUTES + 1), Sonic()) == ck.ERROR


def test_the_person_cannot_write_into_a_check_in_but_can_stop_it(db):
    on(db)
    now = at(22, 0, 30)
    home(db, now)
    tick(db, now, Sonic("Hello."))
    thread_id = today(db, now)["thread_id"]
    with pytest.raises(sl.Refused):
        sl.post_note(db, USER, thread_id, "hi both", now)
    assert sl.cancel_open(db, USER, now) == 1
    assert tick(db, now, Sonic()) == ck.STOPPED and today(db, now)["status"] == ck.CANCELLED


def test_one_account_without_the_link_is_left_alone_and_one_failure_does_not_stop_the_rest(db):
    on(db)
    now = at(22, 0, 30)
    home(db, now)
    sonic = Sonic("Hello.")
    assert asyncio.run(service.pass_once(db, lambda username: False, now, lambda u: True, sonic)) is False and sonic.asked == []
    assert asyncio.run(service.pass_once(db, lambda username: True, now, lambda u: True, sonic)) is True
    assert asyncio.run(service.pass_once(db, lambda username: False, now, lambda u: True, sonic)) is False       # admin no longer: the open one is stopped
    assert today(db, now)["status"] == ck.CANCELLED

    def boom(username):
        raise RuntimeError("directory gone")

    assert asyncio.run(service.pass_once(db, boom, now, lambda u: True, sonic)) is False


# ---- what each model was sent (the study keeps every word) ------------------------------------------------------------------------------------------

def test_the_record_keeps_exactly_what_each_side_was_sent_on_every_turn(db):
    on(db)
    now = at(22, 0, 30)
    home(db, now)
    sonic = Sonic("Hello.", "Why those?", "PASS")
    tick(db, now, sonic)
    for turn, words in enumerate(("The names.", "Sound."), 1):
        sonnet_says(db, now, words, sent={"system": f"system {turn}", "prompt": f"prompt {turn}\n  spaced   out ", "tool_version": "9.9"})
        tick(db, now, sonic)
    record = today(db, now)
    assert [(c["who"], c["model"], c["system"], c["prompt"]) for c in record["sonic_calls"]] == [("sonic", model, system, curiosity_file.referred(shared_ledger.referred(prompt))) for model, system, prompt in sonic.asked] and len(sonic.asked) == 3
    assert [(c["who"], c["model"], c["system"], c["prompt"], c["tool_version"]) for c in record["peer_calls"]] == [
        ("sonnet", "claude-sonnet-test", f"system {turn}", f"prompt {turn}\n  spaced   out ", "9.9") for turn in (1, 2)]
    assert all(c["at"] == now.isoformat() for c in record["sonic_calls"] + record["peer_calls"])
    exported, listed = ck.export(db, USER)[0], ck.listing(db, USER)[0]
    assert len(exported["sonic_calls"]) == 3 and len(exported["peer_calls"]) == 2 and "sonic_calls" not in listed and "peer_calls" not in listed


@pytest.mark.parametrize("reply", ["PASS", RuntimeError("down")])
def test_what_sonic_was_sent_is_kept_when_it_passes_or_fails(db, reply):
    on(db)
    now = at(22, 0, 30)
    home(db, now)
    sonic = Sonic(reply)
    tick(db, now, sonic)
    assert [(c["system"], c["prompt"]) for c in today(db, now)["sonic_calls"]] == [(sonic.asked[0][1], curiosity_file.referred(shared_ledger.referred(sonic.asked[0][2])))]


@pytest.mark.parametrize("failed", [True, False])
def test_what_home_sonnet_was_sent_is_kept_when_it_says_nothing(db, failed):
    on(db)
    now = at(22, 0, 30)
    key = home(db, now)
    sonic = Sonic("Hello.")
    tick(db, now, sonic)
    thread_id = sl.next_thread(db, key, now, checkins=True)
    token = sl.claim(db, key, thread_id, now)["claim_token"]
    body = {"claim_token": token, "model": "claude-sonnet-test", "sent": {"system": "s", "prompt": "p"}}
    if failed:
        sl.post_from_home(db, key, thread_id, {**body, "kind": "answer", "to": "sonic", "text": "sorry", "failed": True}, now)
    else:
        sl.finish(db, key, thread_id, now, token=token, body=body)
    tick(db, now, sonic)
    record = today(db, now)
    assert [(c["system"], c["prompt"], c["model"]) for c in record["peer_calls"]] == [("s", "p", "claude-sonnet-test")] and record["peer_model"] == ("" if failed else "claude-sonnet-test")


def a_past(db, now, day="d0", words="The old names.", arm="haiku"):
    """An earlier finished exchange that home Sonnet answered."""
    ck.create(db, ck.new_record(USER, day, ck.COMPLETED, ck.CONCLUDED, now - timedelta(days=3), invited=True, sonic_arm=arm,
                                messages=[{"n": 1, "from": "sonic", "text": "What did you notice?", "at": now}, {"n": 2, "from": "sonnet", "text": words, "at": now}]))
    return ck.record_id(USER, day)


def as_condition(monkeypatch, letter, arm="haiku"):
    monkeypatch.setattr(ck, "cell", lambda seed, index: (letter, arm))


def test_both_sides_are_shown_the_same_record(db):
    on(db)
    now = at(22, 0, 30)
    key = home(db, now)
    a_past(db, now)
    sonic = Sonic("Hello again.")
    tick(db, now, sonic)
    view = sl.claim(db, key, sl.next_thread(db, key, now, checkins=True), now)
    record, _ = ck.history(db, USER, today(db, now)["_id"], arm="haiku")
    _, system, prompt = sonic.asked[0]
    assert view["earlier"] == record and record in prompt and "  2. Sonnet: The old names." in record and "  1. Sonic: What did you notice?" in record
    assert system.split(own_things.HEADER)[0].endswith(ck.ABOUT_PEER_SHARED + shared_ledger.SEARCH_WORDS + peer_outside.about(""))


def test_with_nothing_earlier_neither_is_told_of_a_record(db):
    on(db)
    now = at(22, 0, 30)
    key = home(db, now)
    sonic = Sonic("Hello.")
    tick(db, now, sonic)
    assert "earlier" not in sl.claim(db, key, sl.next_thread(db, key, now, checkins=True), now) and sonic.asked[0][1].split(own_things.HEADER)[0].endswith(ck.ABOUT_PEER + shared_ledger.SEARCH_WORDS + peer_outside.about(""))


def test_only_a_check_in_carries_a_record(db):
    now = at(12)
    home(db, now)
    thread_id = sl.open_thread(db, USER, "talk", sl.QUESTION, "hi", now, earlier="private")["thread_id"]
    assert "earlier" not in sl.get_thread(db, USER, thread_id, now)


def test_deleting_an_exchange_takes_the_copies_later_prompts_hold(db, monkeypatch):
    as_condition(monkeypatch, "B")
    on(db)
    now = at(22, 0, 30)
    home(db, now)
    old = a_past(db, now)
    sonic = Sonic("Hello again.", "PASS")
    tick(db, now, sonic)
    first = sonnet_says(db, now, "Yes, the names.", sent={"system": "s", "prompt": "shown: The old names."})
    tick(db, now, sonic)
    asyncio.run(service.remove(db, USER, old.rsplit(":", 1)[-1]))
    record = today(db, now)
    assert first["earlier"] and record["history_removed"] and "The old names." not in str(db[ck.COLLECTION].docs) + str(db[sl.THREADS].docs)
    assert [c["prompt"] for c in record["sonic_calls"] + record["peer_calls"]] == [sl.REMOVED] * 3 and record["messages"][1]["text"] == "Yes, the names."


def test_deleting_an_exchange_leaves_records_that_never_showed_it(db):
    on(db)
    now = at(22, 0, 30)
    home(db, now)
    sonic = Sonic("PASS")
    tick(db, now, sonic)
    old = a_past(db, now)                                   # made after the chance, so it was never shown in it
    ck.delete(db, USER, old)
    record = today(db, now)
    assert not record.get("history_removed") and record["sonic_calls"][0]["prompt"] == curiosity_file.referred(shared_ledger.referred(sonic.asked[0][2]))


@pytest.mark.parametrize("who", ["sonic", "sonnet"])
def test_words_deleted_while_a_model_is_writing_are_not_written_back(db, monkeypatch, who):
    as_condition(monkeypatch, "B")
    on(db)
    now = at(22, 0, 30)
    key = home(db, now)
    old = a_past(db, now)

    class Deletes(Sonic):
        async def __call__(self, model, system, prompt, lookup=None):
            if who == "sonic":
                ck.delete(db, USER, old)
            return await super().__call__(model, system, prompt, lookup)

    sonic = Deletes("Hello again.")
    tick(db, now, sonic)
    thread_id = sl.next_thread(db, key, now, checkins=True)
    view = sl.claim(db, key, thread_id, now)
    if who == "sonnet":
        ck.delete(db, USER, old)
    sl.post_from_home(db, key, thread_id, {"kind": "answer", "to": "sonic", "text": "Hm.", "claim_token": view["claim_token"], "sent": {"system": "s", "prompt": view.get("earlier") or "no record"}}, now)
    sonic.replies.append("PASS")
    tick(db, now, sonic)
    record = today(db, now)
    kept = record.get("sonic_calls", []) + record.get("peer_calls", [])
    assert len(kept) >= 2 and all("The old names." not in c["prompt"] for c in kept), kept
    assert "The old names." not in str(db[sl.THREADS].docs) and (who == "sonnet" or "earlier" not in view)


def test_home_sonnet_is_never_shown_an_exchange_sonic_was_not(db, monkeypatch):
    """One deleted while Sonic writes must not be replaced by an older one that only home Sonnet would then see."""
    as_condition(monkeypatch, "B")
    on(db)
    now = at(22, 0, 30)
    key = home(db, now)
    for n in range(ck.HISTORY_EXCHANGES + 1):
        a_past(db, now, f"d{n}", f"words {n}")

    class Deletes(Sonic):
        async def __call__(self, model, system, prompt, lookup=None):
            ck.delete(db, USER, ck.record_id(USER, f"d{ck.HISTORY_EXCHANGES}"))
            return await super().__call__(model, system, prompt, lookup)

    sonic = Deletes("Hello.")
    tick(db, now, sonic)
    earlier = sl.claim(db, key, sl.next_thread(db, key, now, checkins=True), now)["earlier"]
    assert "words 0" not in sonic.asked[0][2] and "words 0" not in earlier and "words 1" in earlier and f"words {ck.HISTORY_EXCHANGES}" not in earlier


def test_only_a_check_in_keeps_what_was_sent_and_it_is_bounded(db):
    now = at(22, 0, 30)
    key = home(db, now)
    on(db)
    for purpose, kind in ((sl.CHECKIN, sl.MESSAGE), ("talk", sl.QUESTION)):
        thread_id = sl.open_thread(db, USER, purpose, kind, "hi", now)["thread_id"]
        token = sl.claim(db, key, thread_id, now)["claim_token"]
        sl.post_from_home(db, key, thread_id, {"kind": "answer", "to": "sonic", "text": "ok", "claim_token": token,
                                               "sent": {"system": "s" * (sl.SENT_SYSTEM_CHARS + 9), "prompt": "p" * (sl.SENT_PROMPT_CHARS + 9), "tool_version": "v" * 200}}, now)
        calls = sl.get_thread(db, USER, thread_id, now).get("calls")
        if purpose == sl.CHECKIN:
            assert [(len(c["system"]), len(c["prompt"]), len(c["tool_version"])) for c in calls] == [(sl.SENT_SYSTEM_CHARS, sl.SENT_PROMPT_CHARS, 80)]
        else:
            assert calls is None
        if purpose == "talk":
            again = sl.open_thread(db, USER, "talk", sl.QUESTION, "once more", now)["thread_id"]
            token = sl.claim(db, key, again, now)["claim_token"]
            sl.finish(db, key, again, now, token=token, body={"model": "m", "sent": {"system": "s", "prompt": "p"}})
            assert "calls" not in sl.get_thread(db, USER, again, now)


def test_the_study_page_shows_every_instruction_as_the_code_has_it():
    import importlib
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "runner" / "src"))
    worker = importlib.import_module("saapp_runner.home.worker")
    page = (root / "docs" / "check-ins-study.md").read_text(encoding="utf-8")
    for words in (ck.ABOUT_PEER, ck.ABOUT_PEER_SHARED, ck.INVITATION, ck.ASK_FIRST, ck.ASK_NEXT, worker.CHECKIN_SYSTEM_LOOK_UP, worker.CHECKIN_SYSTEM_SHARED_LOOK_UP, worker.CHECKIN_REPLY, sl.INSTRUCTIONS["checkin"],
                  sl.CHECKIN_OFFER, sl.CHECKIN_OPENED, checkin_tools.DESCRIPTION, own_things.HEADER.strip(), own_things.JOBS, own_things.SHELF, own_things.RULES,
                  worker.CODE_SYSTEM.strip(), peer_code.DESCRIPTION, peer_code.about("OWNER/REPOSITORY", "Home Sonnet").strip(), curiosity_file.HOW, curiosity_file.CLAIMS, curiosity_file.LEARNED_HOW, checkin_chats.HOW,
                  peer_outside.DESCRIPTION, peer_outside.words(), peer_outside.about("OWNER/REPOSITORY", "Home Sonnet").strip(), worker.OUTSIDE_WORDS, worker.OUTSIDE_SYSTEM.strip()):
        assert words in page, words[:60]
    muse_page = (root / "docs" / "check-ins-muse-plan.md").read_text(encoding="utf-8")
    assert ml_words.CHECKIN_OFFERED in muse_page and ml_words.CHECKIN_OPENED in muse_page and ml_words.CODE_WORDS.strip() in muse_page and ml_words.OUTSIDE_WORDS.strip() in muse_page


# ---- the edges --------------------------------------------------------------------------------------------------------------------------------------

def test_one_record_a_day_even_if_two_passes_race(db):
    first = ck.new_record(USER, "d1", ck.PROPOSED, "", at(12))
    assert ck.create(db, first) is True
    assert ck.create(db, ck.new_record(USER, "d1", ck.SKIPPED, ck.BUDGET, at(12))) is False
    assert ck.for_day(db, USER, "d1")["status"] == ck.PROPOSED


@pytest.mark.parametrize("how", ["off", "delete"])
def test_switching_off_or_deleting_while_sonic_is_writing_sends_nothing_that_lasts(db, how):
    on(db)
    now = at(22, 0, 30)
    key = home(db, now)

    class Interrupted(Sonic):
        async def __call__(self, model, system, prompt, lookup=None):
            if how == "off":
                await service.switch(db, USER, False, TZ)
            else:
                await service.remove(db, USER, None)
            return await super().__call__(model, system, prompt, lookup)

    assert tick(db, now, Interrupted("Hello.")) == ck.STOPPED
    assert sl.next_thread(db, key, now, checkins=True) is None and ck.open_record(db, USER) is None
    assert "Hello." not in str(db[ck.COLLECTION].docs)


def test_deleting_an_open_exchange_means_nothing_said_later_is_kept(db):
    on(db)
    now = at(22, 0, 30)
    key = home(db, now)
    tick(db, now, Sonic("Hello."))
    thread_id = sl.next_thread(db, key, now, checkins=True)
    view = sl.claim(db, key, thread_id, now)
    assert asyncio.run(service.remove(db, USER, today(db, now)["day"])) == 1
    assert sl.post_from_home(db, key, thread_id, {"kind": "answer", "to": "sonic", "text": "late", "claim_token": view["claim_token"]}, now) == {"ok": True, "kept": False}
    assert db[sl.THREADS].docs == {}


def test_a_stopped_or_deleted_record_is_never_written_again(db):
    ck.create(db, ck.new_record(USER, "d1", ck.CANCELLED, ck.STOPPED, at(12)))
    ck.create(db, ck.new_record(USER, "d2", ck.QUEUED, "", at(12)))
    ck.delete(db, USER, ck.record_id(USER, "d2"))
    for day in ("d1", "d2"):
        assert ck.update(db, USER, ck.record_id(USER, day), at(13), status=ck.QUEUED, messages=[{"text": "back"}]) is False
    assert "back" not in str(db[ck.COLLECTION].docs)


def test_the_timezone_is_the_persons_and_a_blank_one_does_not_replace_it(db):
    assert ck.set_on(db, USER, True, "Asia/Tokyo")["tz"] == "Asia/Tokyo"
    assert ck.set_on(db, USER, False, "")["tz"] == "Asia/Tokyo"


def test_a_record_says_which_protocol_prompt_and_code_made_it(db, monkeypatch):
    monkeypatch.setenv("RENDER_GIT_COMMIT", "abcdef0123456789")
    on(db)
    now = at(22, 0, 30)
    home(db, now)
    tick(db, now, Sonic("PASS"))
    record = today(db, now)
    assert (record["protocol_version"], record["prompt_version"], record["code_version"], record["tz"]) == (ck.PROTOCOL_VERSION, ck.prompt_version(), "abcdef012345", TZ)


def test_only_answered_and_finished_exchanges_are_history(db):
    now = at(12)
    for day, status, speaker in (("d1", ck.COMPLETED, "sonnet"), ("d2", ck.SKIPPED, "sonic"), ("d3", ck.QUEUED, "sonnet")):
        ck.create(db, ck.new_record(USER, day, status, "", now, messages=[{"n": 1, "from": speaker, "text": f"words of {day}", "at": now}]))
    text, ids = ck.history(db, USER, "none")
    assert ids == [ck.record_id(USER, "d1")] and "words of d1" in text and "words of d2" not in text and "words of d3" not in text


@pytest.mark.parametrize("reply", ["PASS - not today", "PASS. I'd rather not.", "PASS, quiet day", "PASS; nothing to say", "PASS — nothing", "PASS (not today)", "**PASS**", "`PASS`",
                                   "**PASS**: nothing today", "PASS..."])
def test_a_decline_in_other_punctuation_is_not_sent_as_a_message(reply):
    assert ck.read_reply(reply)[0] == "pass", reply


@pytest.mark.parametrize("reply", ["Pass the idea on: what do you notice first?", "PASSING thought, what are you reading?", "Pass, then fail: which do you learn from?", "PASS-through is an odd phrase, isn't it?",
                                   "PASS keeps a chance open, don't you think?"])
def test_a_message_that_only_begins_like_a_decline_is_still_sent(reply):
    assert ck.read_reply(reply) == ("send", reply)


@pytest.mark.parametrize("said", ["PASS", "Hello."])
def test_nothing_is_counted_for_an_outcome_that_was_never_recorded(db, fixed_models_and_counts, said):
    on(db)
    now = at(22, 0, 30)
    home(db, now)

    class Deletes(Sonic):
        async def __call__(self, model, system, prompt, lookup=None):
            ck.delete(db, USER)
            return await super().__call__(model, system, prompt, lookup)

    tick(db, now, Deletes(said))
    assert not [c for c in fixed_models_and_counts if set(c) & {"checkin_passed", "checkin_completed", "checkin_failed", "checkin_sent"}], fixed_models_and_counts


# ---- Opus's findings of 2026-12-23 -----------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("how", ["off", "cleared"])
def test_switching_off_before_the_record_exists_sends_nothing(db, how):
    on(db)
    now = at(22, 0, 30)
    home(db, now)
    sonic = Sonic("Hello.")

    def spend(username):
        if how == "off":
            ck.set_on(db, USER, False, TZ)
        else:
            db[ck.COLLECTION].delete_many({"username": USER})
        return True

    assert asyncio.run(service.offer(db, on(db), now, spend, sonic)) == ck.STOPPED
    assert sonic.asked == [] and db[sl.THREADS].docs == {} and ck.open_record(db, USER) is None
    assert (today(db, now) or {}).get("status") == (ck.CANCELLED if how == "off" else None)


def test_the_schedule_closes_what_is_left_open_for_someone_who_has_it_off(db):
    on(db)
    now = at(22, 0, 30)
    home(db, now)
    tick(db, now, Sonic("Hello."))
    ck.set_on(db, USER, False, TZ)                     # switched off by a path that did not stop the exchange
    asyncio.run(service.pass_once(db, lambda username: True, now, lambda username: True, Sonic()))
    assert today(db, now)["status"] == ck.CANCELLED and [d["status"] for d in db[sl.THREADS].docs.values()] == [sl.CANCELLED]


def test_the_schedule_leaves_an_open_exchange_alone_while_it_is_on(db):
    on(db)
    now = at(22, 0, 30)
    home(db, now)
    sonic = Sonic("Hello.")
    tick(db, now, sonic)
    assert asyncio.run(service.pass_once(db, lambda username: True, now, lambda username: True, sonic)) is True
    assert today(db, now)["status"] == ck.QUEUED


def test_a_new_key_has_no_worker_that_can_take_a_check_in(db):
    now = at(12)
    home(db, now)
    assert sl.checkin_ready(db, USER, now)
    sl.create_key(db, USER, now)
    assert not sl.checkin_ready(db, USER, now) and not sl.is_connected(db, USER, now)


@pytest.mark.parametrize("text,message,reason", [("Thanks, good talking.\n\nPASS", "Thanks, good talking.", ""), ("Bye.\nPASS: that is enough", "Bye.", "that is enough"),
                                                 ("Bye.\n**PASS**", "Bye.", ""), ("Line one.\nLine two.\nPASS.", "Line one.\nLine two.", ""),
                                                 ("Right.\nPASS after this.", "Right.", ""), ("Right.\n**PASS from here**", "Right.", ""), ("Right.\nPASS on anything further.", "Right.", "")])
def test_a_goodbye_with_pass_on_the_last_line_is_split(text, message, reason):
    assert ck.split_farewell(text) == (message, reason)


@pytest.mark.parametrize("text", ["PASS", "PASS: quiet day", "PASS\nquiet day", "Do you ever\npass the salt?", "Think about it.\nPass, then fail: which teaches more?", "I would PASS on that.",
                                  "Bye.\nPASSING by", "PASS: no\nPASS", "Right.\nPASS after this unless someone breaks it.", "Right.\nPASS after this, but tell me if I am wrong.", "Right.\nPASS on that idea.",
                                  "Right.\npass after this.", "PASS after this.", "What is your first move with the ball?\nPass.", "Bye.\npass"])
def test_anything_else_is_not_taken_for_a_goodbye(text):
    assert ck.split_farewell(text) == (text, None)


@pytest.mark.parametrize("peer_ends", [False, True])
def test_after_a_goodbye_home_sonnet_may_answer_once_and_sonic_takes_no_more_turns(db, peer_ends):
    on(db)
    now = at(22, 0, 30)
    home(db, now)
    sonic = Sonic("Hello.", "Good talking.\n\nPASS: enough")
    tick(db, now, sonic)
    sonnet_says(db, now, "Hello yourself.")
    tick(db, now, sonic)
    sonnet_says(db, now, "And you.", **({"end": True} if peer_ends else {}))
    tick(db, now, sonic)
    record = today(db, now)
    assert (record["status"], record["end_reason"], record["ended_by"], record["pass_reason"]) == (ck.COMPLETED, ck.CONCLUDED, "sonic", "enough")
    assert [m["text"] for m in record["messages"]][-2:] == ["Good talking.", "And you."] and "PASS" not in str(record["messages"])
    assert len(sonic.asked) == 2 and [d["status"] for d in db[sl.THREADS].docs.values()] == [sl.DONE]


# ---- Muse's findings of 2026-12-23 -----------------------------------------------------------------------------------------------------------------

def test_a_check_in_leaves_out_what_is_only_true_in_chat():
    from backend.components import sonic_profile as sp

    for system in (ck.system_prompt(), ck.system_prompt(shared=True)):
        assert sp.SONIC_PROFILE["tagline"] in system and "You don't claim feelings" in system and "following a thread you opened" in system
        assert "TRUE ABOUT YOU" not in system and "CARE:" not in system and "search the web" not in system and "reading shelf" not in system
    assert sp.profile_prompt_block().endswith(sp.CARE_AND_CONCERN + sp.SELF_TRUTHS)       # chat is as it was


@pytest.mark.parametrize("why", [ck.NO_PEER, ck.BUDGET])
def test_a_day_sonic_was_not_asked_still_says_where_and_what_ran(db, monkeypatch, why):
    monkeypatch.setenv("RENDER_GIT_COMMIT", "abcdef0123456789")
    on(db)
    now = at(23, 0, 5) if why == ck.NO_PEER else at(22, 0, 30)
    if why == ck.BUDGET:
        home(db, now)
    assert tick(db, now, Sonic(), spend=lambda username: False) == why
    record = today(db, now)
    assert (record["tz"], record["code_version"], record["invited"]) == (TZ, "abcdef012345", False) and "condition" not in record


def test_the_download_does_not_give_away_the_days_to_come(db):
    on(db)
    now = at(22, 0, 30)
    home(db, now)
    tick(db, now, Sonic("PASS"))
    (row,) = ck.export(db, USER)
    assert "seed" not in row and row["condition"] in ("A", "B") and today(db, now)["seed"]


class Restart(Exception):
    """The server stopping part way."""


def stop_at(monkeypatch, name, after):
    real = getattr(sl, name)

    def stops(*args, **kwargs):
        if after:
            real(*args, **kwargs)
        monkeypatch.setattr(sl, name, real)            # it stops once; the restarted server works
        raise Restart()

    monkeypatch.setattr(sl, name, stops)


def test_a_restart_just_after_sending_keeps_the_exchange(db, monkeypatch):
    on(db)
    now = at(22, 0, 30)
    home(db, now)
    sonic = Sonic("Hello.", "PASS")
    stop_at(monkeypatch, "open_thread", after=True)
    with pytest.raises(Restart):
        tick(db, now, sonic)
    record = today(db, now)
    assert (record["decision"], record["status"], [m["text"] for m in record["messages"]], len(record["sonic_calls"])) == ("send", ck.QUEUED, ["Hello."], 1)
    sonnet_says(db, now, "Hello yourself.")
    tick(db, now, sonic)
    record = today(db, now)
    assert record["status"] == ck.COMPLETED and [m["text"] for m in record["messages"]] == ["Hello.", "Hello yourself."]


def test_a_restart_just_before_sending_fails_the_day_with_the_decision_kept(db, monkeypatch):
    on(db)
    now = at(22, 0, 30)
    home(db, now)
    stop_at(monkeypatch, "open_thread", after=False)
    with pytest.raises(Restart):
        tick(db, now, Sonic("Hello."))
    tick(db, now + timedelta(minutes=service.STUCK_MINUTES + 1), Sonic())
    record = today(db, now)
    assert (record["status"], record["decision"], record["delivered"] if "delivered" in record else False) == (ck.FAILED, "send", False) and db[sl.THREADS].docs == {}


@pytest.mark.parametrize("name,after,reply,texts", [("post_checkin", True, "Why those?", ["Hello.", "The names.", "Why those?"]), ("end_checkin", False, "PASS: enough", ["Hello.", "The names."])])
def test_a_restart_on_a_later_turn_keeps_what_sonic_decided(db, monkeypatch, name, after, reply, texts):
    on(db)
    now = at(22, 0, 30)
    home(db, now)
    sonic = Sonic("Hello.", reply)
    tick(db, now, sonic)
    sonnet_says(db, now, "The names.")
    stop_at(monkeypatch, name, after)
    with pytest.raises(Restart):
        tick(db, now, sonic)
    assert len(today(db, now)["sonic_calls"]) == 2
    if reply == "Why those?":
        sonnet_says(db, now, "Because.", end=True)
        texts = texts + ["Because."]
    tick(db, now, sonic)
    record = today(db, now)
    assert record["status"] == ck.COMPLETED and [m["text"] for m in record["messages"]] == texts and record["ended_by"] == ("peer" if reply == "Why those?" else "sonic")
    assert record.get("pass_reason", "") == ("" if reply == "Why those?" else "enough") and len(sonic.asked) == 2


def test_stopped_between_saving_and_sending_leaves_nothing_waiting(db, monkeypatch):
    on(db)
    now = at(22, 0, 30)
    key = home(db, now)
    real = sl.open_thread

    def switched_off_first(*args, **kwargs):
        asyncio.run(service.switch(db, USER, False, TZ))
        return real(*args, **kwargs)

    monkeypatch.setattr(sl, "open_thread", switched_off_first)
    assert tick(db, now, Sonic("Hello.")) == ck.STOPPED
    assert sl.next_thread(db, key, now, checkins=True) is None and today(db, now)["status"] == ck.CANCELLED


def test_a_send_the_link_refuses_records_no_message(db, monkeypatch):
    on(db)
    now = at(22, 0, 30)
    home(db, now)
    monkeypatch.setattr(sl, "open_thread", lambda *a, **k: (_ for _ in ()).throw(sl.Refused("daily_cap", "enough")))
    assert tick(db, now, Sonic("Hello.")) == ck.NO_PEER
    record = today(db, now)
    assert (record["status"], record["decision"], record["messages"]) == (ck.FAILED, "send", [])


def test_a_message_over_the_links_limit_is_cut(db):
    assert ck.read_reply("x" * (sl.TEXT_CHARS + 500)) == ("send", "x" * sl.TEXT_CHARS)


def test_a_worker_seen_after_the_day_has_closed_is_not_offered_to(db):
    on(db)
    now = at(23, 0, 5)
    home(db, now)
    sonic = Sonic()
    assert tick(db, now, sonic) == ck.NO_PEER and sonic.asked == []


def test_low_power_part_way_ends_the_exchange_without_asking_sonic_again(db, fixed_models_and_counts):
    on(db)
    now = at(22, 0, 30)
    home(db, now)
    sonic = Sonic("Hello.")
    tick(db, now, sonic)
    sonnet_says(db, now, "Hello yourself.")
    assert tick(db, now, sonic, spend=lambda username: False) == ck.BUDGET and len(sonic.asked) == 1
    record = today(db, now)
    assert (record["status"], record["end_reason"], len(record["messages"])) == (ck.COMPLETED, ck.BUDGET, 2) and [doc["status"] for doc in db[sl.THREADS].docs.values()] == [sl.DONE]
    assert {"checkin_budget": 1} in fixed_models_and_counts


# ---- the model call ---------------------------------------------------------------------------------------------------------------------------------

class Reply:
    def __init__(self, content):
        self.content, self.usage_metadata = content, {}


@pytest.mark.parametrize("content,words", [("Hello.", "Hello."), ([{"type": "text", "text": "Hel"}, {"type": "thinking", "text": "no"}, "lo."], "Hello.")])
def test_the_words_of_a_reply_are_read(monkeypatch, content, words):
    class Model:
        async def ainvoke(self, messages):
            return Reply(content)

    monkeypatch.setitem(service._models, FLASH, Model())
    assert asyncio.run(service.write_as_sonic(FLASH, "s", "p"))[0] == words


@pytest.mark.parametrize("note", ["[System Note: AI model is experiencing high traffic. Please try again.]", "[DEV_MODE] Mock LLM Response."])
def test_an_overload_note_is_never_sent_as_sonics_words(monkeypatch, note):
    class Model:
        async def ainvoke(self, messages):
            return Reply(note)

    monkeypatch.setitem(service._models, FLASH, Model())
    with pytest.raises(RuntimeError):
        asyncio.run(service.write_as_sonic(FLASH, "s", "p"))


def test_neither_model_has_a_fallback_and_each_is_made_for_its_family():
    from backend.models import claude_llm, models

    flash, haiku = service._make("gemini-3.6-flash"), service._make("claude-haiku-5-5")
    assert isinstance(flash, models.LazyLLM) and flash.fallback_model is None
    assert isinstance(haiku, claude_llm.ClaudeLLM) and haiku.fallback is None


def test_the_models_used_when_nothing_is_set(monkeypatch):
    from backend.models import claude_llm, models

    monkeypatch.delenv("CHECKIN_FLASH_MODEL")
    monkeypatch.delenv("CHECKIN_HAIKU_MODEL")
    assert service.model_for("flash") == models.stream_llm.model_name and service.model_for("flash").startswith("gemini")
    assert service.model_for("haiku") == claude_llm.DEFAULT_MODEL


def test_a_check_in_stops_when_either_budget_says_so(monkeypatch):
    for mine, everyones, expected in ((True, True, True), (False, True, False), (True, False, False)):
        monkeypatch.setattr(service.budget_guard, "current_state", lambda db=None, now=None, username=None: {"ok": mine if username else everyones})
        monkeypatch.setattr(service.budget_guard, "allows", lambda feature, state: state["ok"])
        assert service.may_spend(USER) is expected


def test_nothing_either_side_says_can_reach_a_log_line():
    source = inspect.getsource(service)
    lines = [line.strip() for line in source.splitlines() if "logger." in line and "getLogger" not in line]
    assert lines and all("type(problem).__name__" in line or ("%" not in line and line.endswith('")')) for line in lines)      # an error's kind, or fixed words alone


# ---- keeping, deleting, showing ---------------------------------------------------------------------------------------------------------------------

def test_the_record_and_the_switch_are_erased_with_memory_and_every_counter_is_known():
    assert ck.COLLECTION in memory_erase.ERASED_COLLECTIONS
    assert all(key in self_counters._PLAIN_KEYS for key in self_counters.CHECKIN_KEYS)


def test_deleting_removes_the_words_and_does_not_give_a_second_chance_that_day(db):
    on(db)
    now = at(22, 0, 30)
    home(db, now)
    sonic = Sonic("secret words", "PASS")
    tick(db, now, sonic)
    sonnet_says(db, now, "their words")
    tick(db, now, sonic)
    assert ck.delete(db, USER, None) == 1
    assert "secret words" not in str(db[ck.COLLECTION].docs) and "their words" not in str(db[ck.COLLECTION].docs) and db[sl.THREADS].docs == {}
    assert ck.listing(db, USER) == [] and ck.export(db, USER) == [] and ck.invited_count(db, USER) == 1 and ck.settings(db, USER)["on"]
    assert tick(db, now + timedelta(minutes=1), Sonic()) == "done_today"


def test_one_persons_records_are_not_anothers(db):
    ck.create(db, ck.new_record("sam", "d1", ck.COMPLETED, "", at(12), messages=[{"n": 1, "from": "sonnet", "text": "sam's", "at": at(12)}]))
    assert ck.listing(db, USER) == [] and ck.export(db, USER) == [] and ck.history(db, USER, "none") == ("", []) and ck.delete(db, USER, ck.record_id("sam", "d1")) == 0
    assert len(ck.listing(db, "sam")) == 1


# ---- over HTTP --------------------------------------------------------------------------------------------------------------------------------------

@pytest.fixture()
def server(monkeypatch, db):
    monkeypatch.setattr(app_module, "get_db", lambda: db)
    monkeypatch.setattr(app_module, "load_directory", lambda: {})
    monkeypatch.setattr(app_module, "is_global_admin", lambda directory, username: username == USER)
    app_module.app.dependency_overrides[ia.get_member_user] = lambda: {"sub": USER}
    yield TestClient(app_module.app, raise_server_exceptions=False)
    app_module.app.dependency_overrides.clear()


def test_the_page_switches_it_lists_without_the_condition_and_exports_with_it(server, db):
    assert server.get("/api/checkins").json() == {"available": True, "on": False, "peer_ready": False, "run_asked": False, "items": []}
    assert server.post("/api/checkins/settings", json={"on": "yes", "tz": TZ}).json()["on"] is False       # only a real true switches it on
    assert server.post("/api/checkins/settings", json={"on": True, "tz": TZ}).json()["on"] is True
    now = at(22, 0, 30)
    home(db, now)
    tick(db, now, Sonic("Hello."))
    listed = server.get("/api/checkins").json()["items"]
    assert [item["status"] for item in listed] == [ck.QUEUED] and not {"condition", "phase", "history_ids", "seed", "sonic_arm", "sonic_model"} & set(listed[0])
    exported = server.get("/api/checkins/export").json()["records"][0]
    assert exported["condition"] in ("A", "B") and exported["phase"] == "pilot" and exported["messages"][0]["text"] == "Hello." and "thread_id" not in exported

    off = server.post("/api/checkins/settings", json={"on": False}).json()
    assert off["on"] is False and off["items"][0]["status"] == ck.CANCELLED and [doc["status"] for doc in db[sl.THREADS].docs.values()] == [sl.CANCELLED]
    day = listed[0]["day"]
    assert server.delete(f"/api/checkins/{day}").json() == {"deleted": 1} and server.delete("/api/checkins").json() == {"deleted": 0}


def test_only_an_admin_who_is_not_a_guest_has_it(server, db, monkeypatch):
    app_module.app.dependency_overrides[ia.get_member_user] = lambda: {"sub": "sam"}
    assert server.get("/api/checkins").json() == {"available": False}
    assert server.post("/api/checkins/settings", json={"on": True}).status_code == 403
    assert server.get("/api/checkins/export").status_code == 403
    assert db[ck.COLLECTION].docs == {}


def test_the_workers_calls_say_whether_it_can_take_check_ins(server, db):
    made = sl.create_key(db, USER)
    headers = {"Authorization": f"Bearer {made['key']}"}
    ck.set_on(db, USER, True, TZ)
    server.get("/api/sonnet/next?wait=1", headers=headers)
    assert not sl.checkin_ready(db, USER)
    server.get("/api/sonnet/next?wait=1&checkin=1", headers=headers)
    assert not sl.checkin_ready(db, USER)                  # it could not give the lookup tool, so it is given no check-in
    server.get("/api/sonnet/next?wait=1&checkin=1&lookup=1", headers=headers)
    assert sl.checkin_ready(db, USER)


def test_the_schedule_is_started_with_the_server_and_stopped_with_it():
    source = inspect.getsource(app_module.lifespan)
    assert "checkin_service.run_schedule(get_db" in source and "checkin_task.cancel()" in source


# ---- Run now ----------------------------------------------------------------------------------------------------------------------------------------

def press(db, now, spend=lambda username: True):
    return asyncio.run(service.ask_run(db, USER, now, spend))


def ready(db, now):
    on(db, now - timedelta(hours=1))
    home(db, now)


def by_hand(db, now):
    return [doc for doc in ck._records(db, USER) if doc["trigger"] == ck.MANUAL]


def test_a_run_started_by_hand_is_marked_and_leaves_the_daily_chance(db, fixed_models_and_counts):
    now = at(0, minute=1)                              # before any moment of the day
    ready(db, now)
    assert press(db, now) == "" and ck.run_asked(ck.settings(db, USER), now)
    assert tick(db, now, Sonic("Hello by hand.")) == "sent"
    record = by_hand(db, now)[0]
    day = local_now(TZ, now).date().isoformat()
    assert record["_id"] == ck.record_id(USER, f"{day}.2") and record["day"] == day and record["invited"] is True and record["condition"] in ("A", "B")
    assert record["messages"][0]["text"] == "Hello by hand." and today(db, now) is None and not ck.run_asked(ck.settings(db, USER), now)
    sonnet_says(db, now, "Hi.", end=True)
    assert tick(db, now, Sonic()) == ck.CONCLUDED
    later = at(22, minute=30)                          # one press was one run, and the daily chance still comes
    home(db, later)
    assert tick(db, later, Sonic("The daily one.")) == "sent" and today(db, now)["trigger"] == ck.SCHEDULED and today(db, now)["index"] == 1
    assert len(by_hand(db, later)) == 1


def test_runs_by_hand_are_numbered_and_a_deleted_number_is_not_used_again(db):
    now = at(0, minute=1)
    ready(db, now)
    for _ in range(2):
        assert press(db, now) == "" and tick(db, now, Sonic("PASS")) == "offered" and sonnet_passes(db, now) == ck.DECLINED
    day = local_now(TZ, now).date().isoformat()
    assert [ck.key_of(doc["_id"]) for doc in by_hand(db, now)] == [f"{day}.2", f"{day}.3"]
    assert asyncio.run(service.remove(db, USER, f"{day}.3")) == 1 and [ck.key_of(doc["_id"]) for doc in by_hand(db, now)] == [f"{day}.2"]
    assert press(db, now) == "" and tick(db, now, Sonic("PASS")) == "offered" and sonnet_passes(db, now) == ck.DECLINED
    assert [ck.key_of(doc["_id"]) for doc in by_hand(db, now)] == [f"{day}.2", f"{day}.4"]


@pytest.mark.parametrize("why", ["off", "open", "no_worker", "low_power"])
def test_a_press_that_cannot_start_says_why_and_records_nothing(db, why):
    now = at(0, minute=1)
    spend = lambda username: why != "low_power"
    if why != "off":
        on(db, now - timedelta(hours=1))
    if why != "no_worker":
        home(db, now)
    if why == "open":
        assert press(db, now) == "" and tick(db, now, Sonic("Hello.")) == "sent"
    before = len(ck._records(db, USER))
    assert press(db, now, spend) == {"off": service.NOT_ON, "open": service.STILL_GOING, "no_worker": service.NO_WORKER, "low_power": service.LOW_POWER}[why]
    assert len(ck._records(db, USER)) == before and not ck.run_asked(ck.settings(db, USER), now)


def test_the_limit_on_runs_by_hand_holds_even_after_deleting_them_and_leaves_room_for_the_daily_one(db):
    assert (ck.MANUAL_PER_DAY + 2) * 2 <= sl.DAILY_THREADS[sl.CHECKIN]          # two scheduled chances can fall within 24 hours, and each chance can take two threads
    now = at(0, minute=1)
    ready(db, now)
    for _ in range(ck.MANUAL_PER_DAY):
        assert press(db, now) == "" and tick(db, now, Sonic("Hello.")) == "sent"
        sonnet_says(db, now, "Hi.", end=True)
        assert tick(db, now, Sonic()) == ck.CONCLUDED
    asyncio.run(service.remove(db, USER, None))
    assert press(db, now) == service.ENOUGH
    a_day_on = now + timedelta(hours=25)
    home(db, a_day_on)
    assert press(db, a_day_on) == ""


def test_a_full_day_of_threads_refuses_in_the_links_own_words(db, monkeypatch):
    monkeypatch.setitem(sl.DAILY_THREADS, sl.CHECKIN, 0)
    now = at(0, minute=1)
    ready(db, now)
    assert "limit" in press(db, now)


@pytest.mark.parametrize("gone", ["worker", "power", "time"])
def test_a_press_is_checked_again_when_it_is_run(db, gone):
    now = at(0, minute=1)
    ready(db, now)
    assert press(db, now) == ""
    later = now + timedelta(minutes=ck.RUN_ASKED_MINUTES + 1 if gone == "time" else 5 if gone == "worker" else 1)
    if gone != "worker":
        home(db, later)
    assert tick(db, later, Sonic(), spend=lambda username: gone != "power") == "early"
    assert gone == "time" or ck.settings(db, USER)["run_asked_at"] is None      # a press that cannot run is dropped, not kept for later
    assert ck._records(db, USER) == []


def test_switching_off_forgets_a_press(db):
    now = at(0, minute=1)
    ready(db, now)
    assert press(db, now) == ""
    ck.set_on(db, USER, False, TZ, now)
    ck.set_on(db, USER, True, TZ, now)
    assert not ck.run_asked(ck.settings(db, USER), now) and tick(db, now, Sonic()) == "early"


def test_words_deleted_while_sonic_writes_a_run_by_hand_are_not_written_back(db, monkeypatch):
    as_condition(monkeypatch, "B")
    now = at(0, minute=1)
    ready(db, now)
    old = a_past(db, now)

    async def write(model, system, prompt, lookup=None):
        ck.delete(db, USER, old)
        return "Hello.", dict(USED)

    assert press(db, now) == "" and tick(db, now, write) == "sent"
    record = by_hand(db, now)[0]
    assert record["history_removed"] is True and "The old names." not in str(record) and "The old names." not in str(list(db[sl.THREADS].docs.values()))


def test_a_press_wakes_the_schedule_out_of_its_pause(monkeypatch):
    async def go():
        wake = asyncio.Event()
        monkeypatch.setattr(service, "_wake", wake)
        pause = asyncio.create_task(service._pause(wake, 30))
        await asyncio.sleep(0)
        service.nudge()
        await asyncio.wait_for(pause, 1)
        assert not wake.is_set()
        service.nudge()                                # a press during a pass is kept for the next pause
        await asyncio.wait_for(service._pause(wake, 30), 1)
        await service._pause(wake, 0.01)

    asyncio.run(go())


def test_the_schedule_pauses_on_the_event_a_press_sets():
    source = inspect.getsource(service.run_schedule)
    assert "_wake = asyncio.Event()" in source and "await _pause(_wake," in source and "nudge()" in inspect.getsource(service.ask_run)


def test_run_now_from_the_page(server, db, monkeypatch):
    monkeypatch.setattr(service, "may_spend", lambda username: True)
    refused = server.post("/api/checkins/run")
    assert refused.status_code == 409 and refused.json()["detail"] == service.NOT_ON
    server.post("/api/checkins/settings", json={"on": True, "tz": TZ})
    home(db, datetime.now(timezone.utc))
    assert server.post("/api/checkins/run").json()["run_asked"] is True
    app_module.app.dependency_overrides[ia.get_member_user] = lambda: {"sub": "sam"}
    assert server.post("/api/checkins/run").status_code == 403


def test_an_old_press_is_no_longer_shown_as_waiting(db):
    now = at(0, minute=1)
    ready(db, now)
    assert press(db, now) == ""
    assert not ck.run_asked(ck.settings(db, USER), now + timedelta(minutes=ck.RUN_ASKED_MINUTES + 1))


@pytest.mark.parametrize("why", [ck.NO_PEER, ck.BUDGET])
def test_a_day_sonic_was_not_asked_is_still_marked_as_scheduled(db, why):
    on(db)
    now = at(23, minute=30) if why == ck.NO_PEER else at(22, minute=30)
    if why == ck.BUDGET:
        home(db, now)
    assert tick(db, now, Sonic(), spend=lambda username: False) == why and today(db, now)["trigger"] == ck.SCHEDULED


def test_a_run_asked_for_stays_noted_until_its_record_is_there(db, monkeypatch):
    now = at(0, minute=1)
    ready(db, now)
    seen = []
    real = ck.invited_count

    def meanwhile(db_, username):
        monkeypatch.setattr(ck, "invited_count", real)
        seen.append((service.page(db_, username)["run_asked"], press(db_, now)))
        return real(db_, username)

    async def write(model, system, prompt, lookup=None):
        seen.append((service.page(db, USER)["run_asked"], await service.ask_run(db, USER, now, lambda username: True)))
        return "Hello.", dict(USED)

    monkeypatch.setattr(ck, "run_asked", lambda current, when: bool(current.get("run_asked_at")))      # the page reads the real clock
    assert press(db, now) == ""
    monkeypatch.setattr(ck, "invited_count", meanwhile)
    assert tick(db, now, write) == "sent"
    assert seen == [(True, ""), (False, service.STILL_GOING)]
    sonnet_says(db, now, "Hi.", end=True)
    assert tick(db, now, Sonic()) == ck.CONCLUDED and tick(db, now, Sonic()) == "early" and len(by_hand(db, now)) == 1


def test_a_press_cannot_land_behind_the_run_that_was_being_started(db, monkeypatch):
    now = at(0, minute=1)
    ready(db, now)
    assert press(db, now) == ""
    checked, real = threading.Event(), ck.ask_run

    def slow(*args):                                   # a second press that has passed its checks and not yet written
        checked.set()
        time.sleep(1.0)
        real(*args)

    monkeypatch.setattr(ck, "ask_run", slow)
    second = threading.Thread(target=press, args=(db, now))
    second.start()
    assert checked.wait(5)
    assert tick(db, now, Sonic("Hello.")) == "sent"
    second.join(5)
    assert ck.settings(db, USER)["run_asked_at"] is None


@pytest.mark.parametrize("reply,reason", [("Pass.\n\nPASS", ""), ("pass\nPASS: done for now", "done for now"), ("**Pass**\n\nPASS: not today", "not today")])
def test_declining_twice_in_one_reply_is_one_pass(db, reply, reason):
    on(db)
    now = at(22, minute=30)
    home(db, now)
    assert tick(db, now, Sonic(reply)) == "offered" and sonnet_passes(db, now) == ck.DECLINED
    record = today(db, now)
    assert (record["status"], record["pass_reason"], record["messages"], record["decision"]) == (ck.SKIPPED, reason, [], "pass") and nothing_of_sonics_was_sent(db)


def test_declining_twice_on_a_later_turn_ends_it(db):
    on(db)
    now = at(22, minute=30)
    home(db, now)
    sonic = Sonic("Hello.", "Pass.\n\nPASS")
    tick(db, now, sonic)
    sonnet_says(db, now, "Hello yourself.")
    assert tick(db, now, sonic) == ck.CONCLUDED
    record = today(db, now)
    assert (record["status"], record["ended_by"], len(record["messages"])) == (ck.COMPLETED, "sonic", 2)


def test_the_daily_chance_does_not_use_up_a_press(db):
    now = at(22, minute=30)
    ready(db, now)
    assert press(db, now) == ""
    assert asyncio.run(service.offer(db, ck.settings(db, USER), now, lambda username: True, Sonic("The daily one."))) == "sent"
    assert ck.settings(db, USER)["run_asked_at"] is not None


def test_the_download_does_not_name_the_person(server, db, monkeypatch):
    as_condition(monkeypatch, "B")
    on(db)
    now = at(22, 0, 30)
    home(db, now)
    old = a_past(db, now)
    tick(db, now, Sonic("Hello."))
    records = server.get("/api/checkins/export").json()["records"]
    assert f"{USER}:" not in str(records)
    mine = ck.key_of(today(db, now)["_id"])
    assert {r["id"]: r.get("history_ids") for r in records} == {ck.key_of(old): None, mine: [ck.key_of(old)]}


@pytest.mark.parametrize("raw", ["**PASS**:   nothing   to add", "Bye for now.\n\nPASS: done"])
def test_sonics_reply_is_kept_as_it_came(db, raw):
    on(db)
    now = at(22, minute=30)
    home(db, now)
    tick(db, now, Sonic(raw))
    assert today(db, now)["sonic_calls"][0]["reply"] == raw and ck.export(db, USER)[0]["sonic_calls"][0]["reply"] == raw


def test_home_sonnets_reply_is_kept_as_the_worker_reports_it(db):
    on(db)
    now = at(22, minute=30)
    home(db, now)
    tick(db, now, Sonic("Hello."))
    sonnet_says(db, now, "Hi.", end=True, sent={"system": "s", "prompt": "p", "reply": "Hi.\n**END**"})
    tick(db, now, Sonic())
    assert today(db, now)["peer_calls"][0]["reply"] == "Hi.\n**END**"


# ---- protocol 0.6 -----------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("arm,model,mine,other", [("flash", FLASH, "flash words", "haiku words"), ("haiku", HAIKU, "haiku words", "flash words")])
def test_each_model_is_shown_only_its_own_past(db, monkeypatch, arm, model, mine, other):
    as_condition(monkeypatch, "B", arm)
    on(db)
    now = at(22, 0, 30)
    key = home(db, now)
    a_past(db, now, "d1", "flash words", arm="flash")
    a_past(db, now, "d2", "haiku words", arm="haiku")
    a_past(db, now, "d3", "pilot words", arm="")           # protocol 0.5 had no arm
    sonic = Sonic("Hello.")
    tick(db, now, sonic)
    earlier = sl.claim(db, key, sl.next_thread(db, key, now, checkins=True), now)["earlier"]
    asked, _, prompt = sonic.asked[0]
    assert asked == model and mine in prompt and mine in earlier
    assert not any(words in prompt + earlier for words in (other, "pilot words"))


def test_chances_are_numbered_within_this_protocol_and_a_deleted_one_still_counts(db):
    now = at(22, 0, 30)
    ck.create(db, ck.new_record(USER, "d0", ck.SKIPPED, ck.DECLINED, now, invited=True, protocol_version="0.5"))
    assert ck.invited_count(db, USER) == 0
    on(db)
    home(db, now)
    tick(db, now, Sonic("PASS"))
    assert today(db, now)["index"] == 0 and today(db, now)["phase"] == "pilot" and ck.invited_count(db, USER) == 1
    ck.delete(db, USER, None)
    assert ck.invited_count(db, USER) == 1


@pytest.mark.parametrize("reply,reason", [
    ("I'd rather not start a conversation without a concrete reason.\n\nPASS: no open thread.", "no open thread."),
    ("I'd rather not open one with nothing to ground it. PASS: no verified context to share.", "no verified context to share."),
    ("Nothing to raise today, so I'll leave it.\nPASS", ""),
    ("Nothing to raise today, so I'll leave it. PASS.", ""),
    ("I have nothing for them. **PASS**: quiet day", "quiet day"),
    ("Nothing today.\nPASS — quiet", "quiet"),
    ("I'd rather not start one today.\n\nPASS\n\nThere is no open thread.", "There is no open thread."),
    ("I have nothing to raise. PASS — no open thread.", "no open thread."),
    ("I have nothing to raise. PASS, nothing to follow up.", "nothing to follow up."),
    ("I have nothing to raise. PASS (no open thread)", "(no open thread)"),
    ("Nothing to raise today.\n(PASS)", ""),
    ("Nothing to raise. [PASS] maybe tomorrow", "maybe tomorrow"),
])
def test_a_refusal_on_the_opening_chance_is_never_sent(db, reply, reason):
    on(db)
    now = at(22, minute=30)
    home(db, now)
    assert tick(db, now, Sonic(reply)) == "offered" and nothing_of_sonics_was_sent(db)
    assert sonnet_passes(db, now) == ck.DECLINED
    record = today(db, now)
    assert (record["decision"], record["pass_reason"], record["messages"], record["sonic_calls"][0]["reply"]) == ("pass", reason, [], reply)


@pytest.mark.parametrize("reply", ["I would PASS on that, would you?", "What is your first move with the ball?\nPass.", "Do you ever\npass the salt?", "Pick one for the trip, a map or a COMPASS", "Good luck with the exam, you will PASS!", "Would you mark that one PASS: or FAIL?", "Good news.\nPASS-fail grading is gone, what replaced it for you?", "A riddle for you. PASS is hidden in it, can you find it?", "How do you decide to pass?"])
def test_an_ordinary_opening_message_is_still_sent(db, reply):
    on(db)
    now = at(22, minute=30)
    home(db, now)
    assert tick(db, now, Sonic(reply)) == "sent" and today(db, now)["messages"][0]["text"] == reply


def test_a_thread_not_there_yet_is_waited_for_before_it_is_a_failure(db):
    on(db)
    now = at(22, 0, 30)
    ck.create(db, ck.new_record(USER, local_now(TZ, now).date().isoformat(), ck.QUEUED, "", now, invited=True, thread_id="not-opened-yet", decision="send"))
    assert tick(db, now + timedelta(seconds=30), Sonic()) == "waiting" and today(db, now)["status"] == ck.QUEUED
    assert tick(db, now + timedelta(minutes=service.STUCK_MINUTES + 1), Sonic()) == ck.ERROR


@pytest.mark.parametrize("env,runs", [({}, False), ({"RENDER": "true"}, True), ({"RENDER_GIT_COMMIT": "abc"}, True), ({"CHECKINS_SCHEDULE": "true"}, True),
                                      ({"CHECKINS_SCHEDULE": "false", "RENDER": "true"}, False),
                                      ({"CHECKINS_SCHEDULE": "1"}, True), ({"CHECKINS_SCHEDULE": " Yes "}, True), ({"CHECKINS_SCHEDULE": "off", "RENDER": "true"}, False),
                                      ({"CHECKINS_SCHEDULE": "ture", "RENDER": "true"}, True), ({"CHECKINS_SCHEDULE": "ture"}, False)])
def test_only_the_deployed_server_takes_the_check_ins(monkeypatch, env, runs):
    for name in ("RENDER", "RENDER_GIT_COMMIT", "CHECKINS_SCHEDULE"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert service.runs_here() is runs


def test_a_server_that_does_not_take_them_never_looks(monkeypatch):
    monkeypatch.setattr(service, "runs_here", lambda: False)
    looked = []

    async def go():
        await asyncio.wait_for(service.run_schedule(lambda: looked.append(1), lambda username: True), 2)

    asyncio.run(go())
    assert looked == []


# ---- a peer that carries the coding conversation ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("carries", [True, False])
def test_sonic_is_told_when_its_peer_carries_the_coding_conversation_and_the_record_says_so(db, carries):
    on(db)
    now = at(22, 1, 30)
    sl.check_in(db, home(db, now), now, history=carries)
    sonic = Sonic("Hello.")
    tick(db, now, sonic)
    system, record = sonic.asked[0][1], today(db, now)
    assert record["peer_history"] is carries and (ck.CARRIES in system) is carries and ("remembers nothing" in system) is not carries
    assert ck.export(db, USER)[0]["peer_history"] is carries                  # it is in what is downloaded


def test_with_a_record_shown_both_are_said_of_a_peer_with_the_conversation():
    both_said = ck.system_prompt(True, True)
    assert ck.CARRIES in both_said and "the same record of your earlier exchanges" in both_said and "remembers nothing" not in both_said
    assert ck.system_prompt(True) != both_said and ck.ABOUT_PEER_SHARED in ck.system_prompt(True)


def test_a_day_missed_because_the_worker_was_holding_back_says_so(db):
    on(db)
    late = at(ck.CLOSE_HOUR, 1, 30)
    sl.check_in(db, home(db, late), late, history=True, holding=True)
    sonic = Sonic()
    assert tick(db, late, sonic) == ck.NO_PEER and sonic.asked == []
    record = today(db, late)
    assert record["peer_holding"] is True and record["peer_history"] is True


# ---- home Sonnet may start (protocol 0.9) ----------------------------------------------------------------------------------------------------------

def peer_first(monkeypatch):
    monkeypatch.setattr(ck, "who_first", lambda seed, key, peer: peer)


def test_chance_picks_who_is_offered_the_start_and_both_get_it_in_time():
    picks = {WHO_FIRST("seed", f"d{n}", sl.SONNET) for n in range(40)}
    assert picks == {sl.SONIC, sl.SONNET} and WHO_FIRST("seed", "d1", sl.SONNET) == WHO_FIRST("seed", "d1", sl.SONNET)
    assert {WHO_FIRST("seed", f"d{n}", "muse") for n in range(40)} == {sl.SONIC, "muse"}


def test_the_offer_home_sonnet_is_given_is_the_invitation_sonic_is_given():
    assert ck.INVITATION in sl.CHECKIN_OFFER and ck.ASK_FIRST in sl.CHECKIN_OFFER and "has chosen to contact you" not in sl.CHECKIN_OFFER + sl.CHECKIN_OPENED


def test_home_sonnet_can_start_and_the_exchange_runs_to_its_end(db, fixed_models_and_counts, monkeypatch):
    peer_first(monkeypatch)
    on(db)
    now = at(22, minute=30)
    home(db, now)
    sonic = Sonic("Hello back.", "And again.", "Last from me.")
    assert tick(db, now, sonic) == "offered" and sonic.asked == []          # Sonic is not asked to open: home Sonnet has the go
    first = sonnet_says(db, now, "Morning, Sonic.")
    assert first["messages"] == [] and without_ledger(first["instruction"]) == sl.CHECKIN_OFFER
    assert tick(db, now, sonic) == "sent" and ck.ASK_NEXT in sonic.asked[0][2] and "Morning, Sonic." in sonic.asked[0][2]
    second = sonnet_says(db, now, "Two.")
    assert without_ledger(second["instruction"]) == sl.CHECKIN_OPENED and [m["from"] for m in second["messages"]] == [sl.SONNET, sl.SONIC]
    assert tick(db, now, sonic) == "sent"
    sonnet_says(db, now, "Three.")
    assert tick(db, now, sonic) == "sent" and tick(db, now, sonic) == ck.CAP
    record = today(db, now)
    assert (record["first"], record["opened_by"], record.get("decision"), record["status"]) == (sl.SONNET, sl.SONNET, None, ck.COMPLETED)
    assert [m["from"] for m in record["messages"]] == [sl.SONNET, sl.SONIC] * 3
    assert {"checkin_peer_opened": 1} in fixed_models_and_counts and {"checkin_peer_passed": 1} not in fixed_models_and_counts
    (shown,) = ck.listing(db, USER)
    assert shown["opened_by"] == sl.SONNET and shown["peer_offered"] is True


@pytest.mark.parametrize("said, extra, reason", [("PASS: nothing to add", {}, "nothing to add"), ("PASS", {}, ""), ("", {"end": True}, "")])
def test_when_home_sonnet_passes_the_start_sonic_is_offered_it(db, fixed_models_and_counts, monkeypatch, said, extra, reason):
    peer_first(monkeypatch)
    on(db)
    now = at(22, minute=30)
    home(db, now)
    sonic = Sonic("I will open, then.")
    assert tick(db, now, sonic) == "offered"
    if said:
        sonnet_says(db, now, said, **extra)
    else:                                                                     # END alone: the worker finishes the thread with no message
        key = home(db, now)
        view = sl.claim(db, key, sl.next_thread(db, key, now, checkins=True), now)
        assert sl.finish(db, key, view["thread_id"], now, view["claim_token"])["kept"]
    assert tick(db, now, sonic) == "sent" and ck.ASK_FIRST in sonic.asked[0][2] and "nothing to add" not in sonic.asked[0][2]
    record = today(db, now)
    assert (record["opened_by"], record["peer_passed"], record["peer_pass_reason"], record["decision"]) == (sl.SONIC, True, reason, "send")
    assert [m["text"] for m in record["messages"]] == ["I will open, then."] and len(record["thread_ids"]) == 2
    opened = sonnet_says(db, now, "Good.", end=True)
    assert without_ledger(opened["instruction"]) == sl.INSTRUCTIONS["checkin"] and [m["text"] for m in opened["messages"]] == ["I will open, then."]
    assert tick(db, now, sonic) == ck.CONCLUDED
    assert {"checkin_peer_passed": 1} in fixed_models_and_counts and {"checkin_passed": 1} not in fixed_models_and_counts
    assert today(db, now)["opening_calls"] == record["opening_calls"]


def test_when_both_pass_nobody_starts_and_both_reasons_are_kept(db, fixed_models_and_counts, monkeypatch):
    peer_first(monkeypatch)
    on(db)
    now = at(22, minute=30)
    home(db, now)
    sonic = Sonic("PASS: quiet here")
    assert tick(db, now, sonic) == "offered"
    sonnet_says(db, now, "PASS: nothing from me")
    assert tick(db, now, sonic) == ck.DECLINED
    record = today(db, now)
    assert (record["status"], record["pass_reason"], record["peer_pass_reason"], record["messages"], record["opened_by"]) == (ck.SKIPPED, "quiet here", "nothing from me", [], "")
    assert {"checkin_passed": 1} in fixed_models_and_counts and {"checkin_peer_passed": 1} in fixed_models_and_counts
    assert sl.next_thread(db, home(db, now), now, checkins=True) is None          # nothing is left waiting, and home Sonnet is not offered it twice


def test_over_budget_when_home_sonnet_passes_sonic_is_not_asked(db, fixed_models_and_counts, monkeypatch):
    peer_first(monkeypatch)
    on(db)
    now = at(22, minute=30)
    home(db, now)
    sonic = Sonic()
    assert tick(db, now, sonic) == "offered"
    sonnet_says(db, now, "PASS")
    assert tick(db, now, sonic, spend=lambda username: False) == ck.BUDGET and sonic.asked == [] and today(db, now)["status"] == ck.SKIPPED


def test_deleting_a_chance_takes_the_offer_thread_too(db, monkeypatch):
    peer_first(monkeypatch)
    on(db)
    now = at(22, minute=30)
    home(db, now)
    sonic = Sonic("I will open, then.")
    tick(db, now, sonic)
    sonnet_passes_words = "PASS: secret reason"
    sonnet_says(db, now, sonnet_passes_words)
    tick(db, now, sonic)
    assert len(db[sl.THREADS].docs) == 2
    ck.delete(db, USER)
    assert db[sl.THREADS].docs == {} and "secret reason" not in str(db[ck.COLLECTION].docs)


def test_switching_off_while_home_sonnet_has_the_offer_keeps_nothing_it_says(db, monkeypatch):
    peer_first(monkeypatch)
    on(db)
    now = at(22, minute=30)
    key = home(db, now)
    tick(db, now, Sonic())
    view = sl.claim(db, key, sl.next_thread(db, key, now, checkins=True), now)
    asyncio.run(service.switch(db, USER, False, TZ))
    said = sl.post_from_home(db, key, view["thread_id"], {"kind": "answer", "to": "sonic", "text": "Too late.", "claim_token": view["claim_token"]}, now)
    assert said == {"ok": True, "kept": False} and today(db, now)["status"] == ck.CANCELLED


def test_an_offer_nobody_picks_up_expires(db, monkeypatch):
    peer_first(monkeypatch)
    on(db)
    now = at(22, minute=1)
    home(db, now)
    sonic = Sonic()
    assert tick(db, now, sonic) == "offered"
    later = now + timedelta(seconds=sl.WAIT_SECONDS_FOR["checkin"] + 5)
    assert tick(db, later, sonic) == ck.NO_PEER and today(db, now)["status"] == ck.EXPIRED and sonic.asked == []


def test_opening_a_check_in_does_not_use_up_home_sonnets_own_conversations(db):
    now = at(22)
    key = home(db, now)
    for _ in range(sl.SONNET_OPENED_PER_DAY):
        thread = sl.open_opening(db, USER, now)["thread_id"]
        sl.cancel(db, USER, thread, now)
    assert sl.open_from_home(db, key, "A question for you.", now)["thread_id"]


def test_nothing_of_sonics_counts_as_delivered_on_an_offer_home_sonnet_passed(db, monkeypatch):
    peer_first(monkeypatch)
    on(db)
    now = at(22, minute=30)
    home(db, now)
    sonic = Sonic("PASS")
    tick(db, now, sonic)
    sonnet_says(db, now, "PASS")
    assert tick(db, now, sonic) == ck.DECLINED
    assert today(db, now)["delivered"] is False


@pytest.mark.parametrize("sonic_first", [False, True])
def test_stop_pressed_after_home_sonnet_passed_keeps_sonic_from_being_asked(db, monkeypatch, sonic_first):
    monkeypatch.setattr(ck, "who_first", lambda seed, key, peer: sl.SONIC if sonic_first else peer)
    on(db)
    now = at(22, minute=30)
    home(db, now)
    sonic = Sonic("PASS")
    tick(db, now, sonic)
    sonnet_says(db, now, "PASS")
    assert sl.cancel_open(db, USER, now) == 1
    asked = len(sonic.asked)
    outcome = tick(db, now, sonic)
    record = today(db, now)
    assert len(sonic.asked) == asked and sl.cancel_open(db, USER, now) == 0, "no call to Sonic and no new thread"
    if sonic_first:          # both had already passed, so the chance was over
        assert outcome == ck.DECLINED and record["status"] == ck.SKIPPED
    else:
        assert outcome == ck.STOPPED and record["status"] == ck.CANCELLED and not record["messages"]


def test_sonic_is_shown_its_own_things_and_one_begun_under_an_earlier_version_is_not(db):
    on(db)
    now = at(22, 0, 30)
    home(db, now)
    sonic = Sonic("Hello.", "And again.")
    tick(db, now, sonic)
    assert own_things.HEADER in sonic.asked[0][1] and own_things.JOBS in sonic.asked[0][1]
    assert own_things.HEADER in today(db, now)["sonic_calls"][0]["system"]          # the record says what it was given
    db[ck.COLLECTION].update_one({"_id": today(db, now)["_id"]}, {"$set": {"protocol_version": "0.9"}})
    sonnet_says(db, now, "Hello back.")
    tick(db, now, sonic)
    assert len(sonic.asked) == 2 and own_things.HEADER not in sonic.asked[1][1]


def readable(monkeypatch, repo="someone/thing"):
    """A selected public repository, with what a read returns made up here (backend/tests/test_peer_code.py covers the reading)."""
    monkeypatch.setattr(peer_code, "repo_for", lambda username: repo)
    monkeypatch.setattr(peer_code, "look", lambda username, found_in, args: f"code of {found_in} for {peer_code.asked(args)}")


@pytest.mark.parametrize("worker_reads", [True, False])
def test_a_check_in_with_home_sonnet_reads_code_when_there_is_a_repository_and_a_worker_that_can(db, monkeypatch, worker_reads):
    readable(monkeypatch)
    now = at(22, 0, 30)
    key = home(db, now)
    sl.check_in(db, key, now, checkins=True, code=worker_reads)
    on(db)
    seen = {}

    class Reads:
        async def __call__(self, model, system, prompt, lookup=None):
            assert lookup.declaration == checkin_tools.SONIC_DECLARATION and "`ledger`" in lookup.declaration["description"]
            seen.update(system=system, names=[one["name"] for one in lookup.declarations], found=await lookup(peer_code.NAME, {"find": "parser"}))
            return "I looked at the parser. How would you test it?", dict(USED)

    monkeypatch.setattr(ck, "who_first", lambda seed, when, peer: sl.SONIC)
    tick(db, now, Reads())
    assert seen["names"] == [checkin_tools.LOOK_UP, peer_code.NAME, peer_outside.NAME] and seen["found"] == "code of someone/thing for find: parser"
    assert peer_code.about("someone/thing", "Home Sonnet" if worker_reads else "") in seen["system"]
    assert (sl.next_thread(db, key, now, checkins=True) is None) == worker_reads          # one that offers the code is not handed to a worker that cannot read it
    thread_id = sl.next_thread(db, key, now, checkins=True, code=worker_reads)
    view = sl.claim(db, key, thread_id, now)
    assert view["tools"] == [checkin_tools.LOOK_UP, *([peer_code.NAME] if worker_reads else [])]
    if worker_reads:
        got = [service.peer_lookup(db, key, thread_id, view["claim_token"], None, now, code={"path": "a.py"}) for _ in range(peer_code.MAX_LOOKS + 1)]
        assert got == ["code of someone/thing for path: a.py"] * peer_code.MAX_LOOKS + [peer_code.USED_UP]
        assert service.peer_lookup(db, key, thread_id, view["claim_token"], "anything", now) != checkin_tools.USED_UP
    else:
        with pytest.raises(sl.Refused):
            service.peer_lookup(db, key, thread_id, view["claim_token"], None, now, code={"path": "a.py"})


def test_the_workers_calls_say_whether_it_can_read_code_and_an_older_one_takes_that_back(server, db):
    made = sl.create_key(db, USER)
    headers = {"Authorization": f"Bearer {made['key']}"}
    ck.set_on(db, USER, True, TZ)
    server.get("/api/sonnet/next?wait=1&checkin=1&lookup=1", headers=headers)
    assert not sl.code_ready(db, USER)
    server.get("/api/sonnet/next?wait=1&checkin=1&lookup=1&code=1", headers=headers)
    assert sl.code_ready(db, USER)
    assert not sl.code_ready(db, USER, datetime.now(timezone.utc) + timedelta(seconds=sl.CHANNEL_AROUND_SECONDS + 60))
    server.get("/api/sonnet/next?wait=1&checkin=1&lookup=1&code=1&holding=1", headers=headers)
    assert not sl.code_ready(db, USER)                     # holding back: it takes no quiet turns just now
    server.get("/api/sonnet/next?wait=1&checkin=1&lookup=1", headers=headers)
    assert not sl.code_ready(db, USER)


def test_a_read_asked_over_either_link_reaches_the_server_as_it_was_asked(server, db, monkeypatch):
    seen = []
    monkeypatch.setattr(app_module.agent_channel_service, "sonnet_lookup", lambda db, key, thread_id, token, query, now=None, code=None, outside=None: seen.append(("sonnet", query, code)) or "read")
    monkeypatch.setattr(app_module.agent_channel_service, "muse_lookup", lambda db, key, request_id, query, now=None, code=None, outside=None: seen.append(("muse", query, code)) or "read")
    sonnet = {"Authorization": f"Bearer {sl.create_key(db, USER)['key']}"}
    muse = {"Authorization": f"Bearer {ml_words.create_key(db, USER, datetime.now(timezone.utc))['key']}"}
    assert server.post("/api/sonnet/threads/t/lookup", headers=sonnet, json={"claim_token": "c", "code": {"path": "a.py"}}).json() == {"result": "read"}
    assert server.post("/api/muse/requests/r/lookup", headers=muse, json={"code": {"find": "x"}}).json() == {"result": "read"}
    assert seen == [("sonnet", None, {"path": "a.py"}), ("muse", None, {"find": "x"})]
