"""The shared channel (backend/utils/agent_channel.py, backend/services/agent_channel_service.py): Sonic, a fake Muse and a fake home worker over an in-memory database: no model, no network."""
import asyncio
import inspect
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from backend.auth import isolation_auth as ia
from backend.services import agent_channel_service as service
from backend.services import checkin_service as shared
from backend.tests.fake_runner_db import FakeDB
from backend.utils import peer_code
from backend.utils import peer_outside
from backend.utils import checkin_tools, own_things
from backend.tests.import_app import import_app
from backend.utils import agent_channel as ch
from backend.utils import checkins, memory_erase, self_counters, sonnet_link
from backend.utils import muse_link as ml
from backend.utils.time_utils import local_now

app_module = import_app()
USER, TZ = "jack", "America/Chicago"
HAIKU = "claude-test-haiku"
USED = {"input": 100, "output": 20}


@pytest.fixture(autouse=True)
def counted(monkeypatch):
    monkeypatch.setenv("CHECKIN_HAIKU_MODEL", HAIKU)
    counts = []
    monkeypatch.setattr(service, "record_turn_counts", lambda wanted: counts.append(wanted))
    ml.forget_allowed()
    sonnet_link.forget_allowed()
    yield counts
    ml.forget_allowed()
    sonnet_link.forget_allowed()


def keys(counts):
    return [key for one in counts for key in one]


@pytest.fixture()
def db():
    return FakeDB()


def at(hour, days=0, minute=0):
    day = local_now(TZ) + timedelta(days=days)
    return day.replace(hour=hour, minute=minute, second=0, microsecond=0).astimezone(timezone.utc)


NOW = at(22, 0, 30)


def on(db, now=None):
    return ch.set_on(db, USER, True, TZ, now or at(0, -1))


def muse(db, now=NOW):
    """A connected Muse that has just checked in. Returns its key record."""
    live = ml._live_keys(db, USER)
    if live:
        db[ml.KEYS].update_one({"_id": live[0]["_id"]}, {"$set": {"last_seen_at": now}})
        return ml._live_keys(db, USER)[0]
    return ml.authenticate(db, ml.create_key(db, USER, now)["key"], now)


def home(db, now=NOW, channel=True):
    """A home worker seen just now; `channel` False is an older one, that does not say it can take channel turns. Returns its key record."""
    made = sonnet_link.create_key(db, USER, now) if not sonnet_link._live_keys(db, USER) else None
    key = sonnet_link.authenticate(db, made["key"]) if made else sonnet_link._live_keys(db, USER)[0]
    sonnet_link.check_in(db, key, now, checkins=True, channel=channel)
    return key


def there(db, now=NOW):
    muse(db, now)
    home(db, now)


class Sonic:
    def __init__(self, *replies):
        self.replies, self.asked = list(replies), []

    async def __call__(self, model, system, prompt, lookup=None):
        assert lookup.declaration == ch.SONIC_DECLARATION        # the channel's one tool, not the check-ins'
        self.asked.append((model, system, prompt))
        reply = self.replies.pop(0)
        if isinstance(reply, tuple):                             # (what it searches for, then what it says)
            queries, reply = reply
            self.found = [await lookup(ch.LOOK_UP, {"query": query}) for query in queries]
        if isinstance(reply, Exception):
            raise reply
        return reply, dict(USED)


def tick(db, sonic=None, now=NOW, spend=lambda username: True):
    return asyncio.run(service.tick(db, ch.settings(db, USER), now, spend, sonic or Sonic()))


def muse_says(db, reply, now=NOW, status="found"):
    key = muse(db, now)
    request_id = ml.next_request(db, key, now)
    view = ml.claim(db, key, request_id, now)
    assert ml.submit_result(db, key, request_id, {"status": status, "reply": reply}, now) == {"ok": True, "kept": True}
    return view


def sonnet_says(db, reply, now=NOW, extra=None):
    key = home(db, now)
    thread_id = sonnet_link.next_thread(db, key, now, True, True)
    view = sonnet_link.claim(db, key, thread_id, now)
    body = {"kind": "answer", "to": "sonic", "text": reply, "claim_token": view["claim_token"], "model": "claude-test-sonnet", "sent": {"system": "You are Claude Sonnet.", "prompt": "what was sent", "reply": reply}, **(extra or {})}
    assert sonnet_link.post_from_home(db, key, thread_id, body, now) == {"ok": True, "kept": True}
    return view


def started(db, *order, sonic=None, now=NOW):
    """A thread begun by hand with the offer order given (a seed is found that yields it)."""
    there(db, now)
    on(db)
    wanted = list(order)
    day = local_now(TZ, now).date().isoformat()
    key = ch.manual_key(db, USER, day)
    seed = next(f"s{n}" for n in range(500) if ch.opening_order(f"s{n}", key)[:len(wanted)] == wanted)
    db[ch.COLLECTION].update_one({"_id": f"settings:{USER}"}, {"$set": {"seed": seed}})
    ch.ask_run(db, USER, now)
    tick(db, sonic, now)
    return ch.for_day(db, USER, key)


def record(db, one):
    return ch.get(db, USER, one["_id"])


# ---- who is addressed, and whose turn -----------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, to, words", [
    ("TO: Muse\nHello.", ["muse"], "Hello."),
    ("**TO:** home sonnet\n\nHello.", ["sonnet"], "Hello."),
    ("TO: Muse and Home Sonnet\nHello.", ["muse", "sonnet"], "Hello."),
    ("TO: everyone\nHello.", ["muse", "sonnet"], "Hello."),
    ("Hello, no line.", ["muse", "sonnet"], "Hello, no line."),
    ("TO: the person reading this, hi", ["muse", "sonnet"], "TO: the person reading this, hi"),        # not a list of names: part of the message
    ("TO: Sonic\nHello.", ["muse", "sonnet"], "Hello."),                                              # only itself named: for everyone else
])
def test_the_to_line(text, to, words):
    assert ch.parse_to(text, "sonic") == (to, words)


def test_a_pass_is_a_pass_and_an_opening_with_one_sends_nothing():
    assert ch.read_turn("PASS: nothing to add", "muse", True) == (ch.PASSED, "nothing to add", [])
    assert ch.read_turn("I would rather not.\nPASS", "muse", True)[0] == ch.PASSED
    assert ch.read_turn("Good to talk.\nPASS", "muse", False) == (ch.WROTE, "Good to talk.", ["sonic", "sonnet"])      # later, the goodbye is kept
    assert ch.read_turn("", "muse", False) == (ch.BROKE, "", [])
    long = ch.read_turn("x" * 9000, "muse", False)[1]
    assert len(long) == ch.MESSAGE_CHARS and long.endswith(ch.CUT) and ch.read_turn("x" * ch.MESSAGE_CHARS, "muse", False)[1] == "x" * ch.MESSAGE_CHARS


def thread_of(**fields):
    return {"order": ["sonic", "muse", "sonnet"], "queue": ["sonic", "muse", "sonnet"], "messages": [], "turns": [], **fields}


def test_being_named_earns_the_next_turn_and_the_others_sit_out():
    fields = ch.take_turn(thread_of(), "sonic", ch.WROTE, NOW, "hi", ["sonnet"])
    assert fields["queue"] == ["sonnet"] and fields["messages"][0]["sat_out"] == ["muse"] and fields["messages"][0]["to"] == ["sonnet"]
    assert "status" not in fields


def test_a_reply_to_everyone_goes_first_to_whoever_was_offered_longest_ago():
    thread = thread_of(turns=[{"who": "muse", "outcome": "passed"}, {"who": "sonic", "outcome": "wrote"}], queue=["sonnet"], messages=[{"from": "sonic"}])
    assert ch.take_turn(thread, "sonnet", ch.WROTE, NOW, "hi")["queue"] == ["muse", "sonic"]


def test_a_thread_ends_when_no_one_is_left_to_reply_and_says_why():
    passed = ch.take_turn(thread_of(queue=["muse"], messages=[{"from": "sonic"}]), "muse", ch.PASSED, NOW)
    assert (passed["status"], passed["end_reason"]) == (ch.COMPLETED, ch.RAN_OUT)
    nobody = ch.take_turn(thread_of(queue=["sonnet"]), "sonnet", ch.PASSED, NOW)
    assert (nobody["status"], nobody["end_reason"]) == (ch.SKIPPED, ch.NOBODY)


def test_nobody_writes_more_than_six_and_the_end_is_marked_as_the_limit():
    full = [{"from": who} for who in ("muse", "sonnet") for _ in range(ch.MESSAGES_EACH)] + [{"from": "sonic"}] * (ch.MESSAGES_EACH - 1)
    fields = ch.take_turn(thread_of(queue=["sonic"], messages=full), "sonic", ch.WROTE, NOW, "last one")
    assert fields["queue"] == [] and (fields["status"], fields["end_reason"]) == (ch.COMPLETED, ch.CAP)
    five = [{"from": "muse"}] * (ch.MESSAGES_EACH - 1)
    assert ch.take_turn(thread_of(queue=["sonic"], messages=five), "sonic", ch.WROTE, NOW, "hi", ["muse"])["queue"] == ["muse"]


def test_the_offer_order_is_fixed_by_the_seed_and_each_can_be_first():
    assert ch.opening_order("seed", "2026-01-01") == ch.opening_order("seed", "2026-01-01")
    assert {ch.opening_order(f"seed{n}", "day")[0] for n in range(60)} == set(ch.PARTICIPANTS)


def test_the_three_are_sent_the_same_words_but_for_who_they_are():
    messages = [{"n": 1, "from": "muse", "to": ["sonic", "sonnet"], "text": "hi"}]
    sent = {who: ch.prompt_for(who, "", messages) for who in ch.PARTICIPANTS}
    for who, prompt in sent.items():
        assert f"You are {ch.NAMES[who]}." in prompt and ch.INVITATION in prompt and ch.HOW in prompt and prompt.endswith(ch.ASK_TURN) and "Muse (to everyone): hi" in prompt
    assert ch.ASK_START in ch.prompt_for("sonic", "", [])


def test_the_longest_possible_turn_fits_muses_link():
    messages = [{"n": n, "from": "muse", "to": ["sonic"], "text": "x" * ch.MESSAGE_CHARS} for n in range(1, 19)]
    prompt = ch.prompt_for("muse", "e" * checkins.HISTORY_CHARS, messages)
    assert len(prompt) <= ml.MAX_CHECKIN_CHARS and len(prompt) <= sonnet_link.CHANNEL_CHARS
    assert "earlier messages are left out" in prompt and "--- message 18 " in prompt and "--- message 1 " not in prompt


# ---- a thread, end to end -----------------------------------------------------------------------------------------------------------------------------

def test_muse_can_start_and_addressing_decides_who_answers(db, counted):
    one = started(db, "muse")
    assert one["pending"]["who"] == "muse" and one["messages"] == []
    view = muse_says(db, "TO: Home Sonnet\nWhat do you run on?")
    assert view["kind"] == "channel" and view["instruction"] == ml.KINDS["channel"] + ml.OUTSIDE_WORDS and view["rules"] == ml.CHANNEL_RULES and view["lookup_path"].endswith(f"/{view['request_id']}/lookup")
    assert ch.ASK_START in view["target"] and "You are Muse." in view["target"]
    sonic = Sonic()                                              # not addressed: asking it would fail the test
    assert tick(db, sonic) == "waiting" and sonic.asked == []
    got = sonnet_says(db, "A Sonnet model.")
    assert got["purpose"] == "channel" and got["instruction"] == sonnet_link.INSTRUCTIONS["channel"] and "You are Home Sonnet." in got["messages"][0]["text"] and "What do you run on?" in got["messages"][0]["text"]
    assert tick(db, Sonic("TO: Muse\nNice to meet you both.")) == "waiting"
    muse_says(db, "PASS: that is enough for me")
    assert tick(db) == ch.RAN_OUT
    done = record(db, one)
    assert done["status"] == ch.COMPLETED
    assert [(m["from"], m["to"], m["sat_out"]) for m in done["messages"]] == [("muse", ["sonnet"], ["sonic"]), ("sonnet", ["sonic", "muse"], []), ("sonic", ["muse"], ["sonnet"])]
    assert [(t["who"], t["outcome"], t["opening"]) for t in done["turns"]] == [("muse", "wrote", True), ("sonnet", "wrote", False), ("sonic", "wrote", False), ("muse", "passed", False)]
    assert done["turns"][-1]["reason"] == "that is enough for me"
    assert keys(counted).count("channel_said") == 3 and keys(counted).count("channel_started") == 1 and keys(counted).count("channel_passed") == 1
    assert done["usage"] == {"calls": 1, "input": 100, "output": 20}
    by_who = {call["who"]: call for call in done["calls"]}
    assert by_who["sonic"]["system"].startswith("WHO YOU ARE") and by_who["sonic"]["reply"].startswith("TO: Muse")
    assert by_who["sonnet"]["model"] == "claude-test-sonnet" and by_who["sonnet"]["system"] == "You are Claude Sonnet." and by_who["sonnet"]["instruction"] == sonnet_link.INSTRUCTIONS["channel"]
    assert by_who["muse"]["instruction"] == ml.KINDS["channel"] + ml.OUTSIDE_WORDS and by_who["muse"]["prompt"] and len(done["calls"]) == 4


def test_a_turn_home_sonnet_took_as_the_copy_is_labelled_on_the_channels_record(db, counted):
    one = started(db, "sonnet", "sonic", "muse")
    sent = {"system": "You are a copy.", "prompt": "p", "reply": "Hello.", "history": {"id": "abc", "taken": "then", "tokens": 7}, "plan": {"five_hour": 0.2, "seven_day": 0.1, "overage": False}}
    sonnet_says(db, "Hello.", extra={"sent": sent})
    tick(db, Sonic("PASS: enough"))
    call = record(db, one)["calls"][0]
    assert call["who"] == "sonnet" and call["history"] == sent["history"] and call["plan"] == sent["plan"]
    (row,) = ch.export(db, USER)
    assert row["calls"][0]["history"] == sent["history"]


def test_when_all_three_pass_nothing_is_said_and_each_refusal_is_kept(db, counted):
    one = started(db, "sonic", "muse", "sonnet", sonic=Sonic("PASS: nothing yet"))
    muse_says(db, "PASS")
    tick(db)
    sonnet_says(db, "PASS: no")
    assert tick(db) == ch.NOBODY
    done = record(db, one)
    assert done["status"] == ch.SKIPPED and done["messages"] == []
    assert [(t["who"], t["outcome"], t["reason"]) for t in done["turns"]] == [("sonic", "passed", "nothing yet"), ("muse", "passed", ""), ("sonnet", "passed", "no")]
    assert keys(counted).count("channel_nobody") == 1 and "channel_started" not in keys(counted)


def test_a_pass_on_the_start_offers_it_to_the_next(db):
    sonic = Sonic("PASS", "Glad you started.")
    one = started(db, "sonic", "muse", sonic=sonic)
    assert record(db, one)["pending"]["who"] == "muse" and ch.ASK_START in muse_says(db, "TO: Sonic\nI will start.")["target"]
    tick(db, sonic)
    assert [m["from"] for m in record(db, one)["messages"]] == ["muse", "sonic"]


def test_a_muse_that_has_gone_is_recorded_as_unreachable(db):
    one = started(db, "sonic", "muse", sonic=Sonic("PASS"), now=NOW)
    db[ml.REQUESTS].delete_one({"_id": record(db, one)["pending"]["ref"]})
    ch.change(db, USER, one["_id"], NOW, lambda doc: {"pending": None})          # as if Sonic had just passed and Muse was next
    db[ml.KEYS].update_one({"username": USER}, {"$set": {"last_seen_at": NOW - timedelta(hours=2)}})
    home(db)
    tick(db)
    assert [(t["who"], t["outcome"]) for t in record(db, one)["turns"]] == [("sonic", "passed"), ("muse", "unreachable")]
    assert record(db, one)["pending"]["who"] == "sonnet"


@pytest.mark.parametrize("minutes, outcome", [(9, None), (11, "unreachable")])
def test_a_worker_busy_for_a_few_minutes_still_gets_its_turn(db, minutes, outcome):
    one = started(db, "muse")
    later = NOW + timedelta(minutes=minutes)
    muse_says(db, "TO: Home Sonnet\nHello.", later)
    tick(db, now=later)
    turns = record(db, one)["turns"]
    assert [t["outcome"] for t in turns[1:]] == ([outcome] if outcome else []) and (record(db, one)["pending"] or {}).get("who") == (None if outcome else "sonnet")


def test_each_of_home_sonnets_turns_says_which_conversation_it_belongs_to(db):
    one = started(db, "sonnet", "sonic")
    marks = [sonnet_says(db, "TO: Sonic\nHello.")["conversation"]]
    tick(db, Sonic("TO: Home Sonnet\nAnd you."))
    tick(db)
    marks.append(sonnet_says(db, "Fine.")["conversation"])
    assert marks == [checkins.key_of(one["_id"])] * 2 and USER not in marks[0]


def test_a_turn_nobody_answers_expires(db):
    one = started(db, "muse", "sonic")                        # both named: who is second is otherwise drawn from the date
    later = NOW + timedelta(minutes=ml.UNCLAIMED_MINUTES + 1)
    home(db, later)
    tick(db, Sonic("PASS"), later)
    assert record(db, one)["turns"][0]["outcome"] == ch.EXPIRED and record(db, one)["turns"][1]["who"] == "sonic"


def test_a_home_session_that_failed_is_not_taken_as_something_sonnet_said(db, counted):
    one = started(db, "sonnet")
    sonnet_says(db, "I could not answer this one.", extra={"failed": True})
    tick(db, Sonic("PASS"))
    assert record(db, one)["turns"][0]["outcome"] == ch.BROKE and record(db, one)["messages"] == [] and "channel_failed" in keys(counted)


def test_sonics_model_failing_is_recorded_and_the_others_still_get_their_turn(db):
    one = started(db, "sonic", "muse", sonic=Sonic(RuntimeError("boom")))
    assert record(db, one)["turns"][0]["outcome"] == ch.BROKE and record(db, one)["pending"]["who"] == "muse"


def test_low_power_stops_sonics_turn_and_closes_the_thread(db, counted):
    one = started(db, "muse")
    muse_says(db, "TO: Sonic\nHello.")
    assert tick(db, Sonic(), spend=lambda username: False) == ch.BUDGET
    assert record(db, one)["status"] == ch.COMPLETED and record(db, one)["end_reason"] == ch.BUDGET and "channel_budget" in keys(counted)


def test_an_older_home_worker_is_never_given_a_channel_turn(db):
    muse(db)
    key = home(db, channel=False)
    on(db)
    assert service.ready(db, USER, NOW) == service.NO_WORKER
    with pytest.raises(sonnet_link.Refused):
        sonnet_link.open_thread(db, USER, sonnet_link.CHANNEL, sonnet_link.MESSAGE, "x", NOW)
    home(db)                                                     # a newer one is there, and a turn is put on the link
    sonnet_link.open_thread(db, USER, sonnet_link.CHANNEL, sonnet_link.MESSAGE, "x", NOW)
    assert sonnet_link.next_thread(db, key, NOW, True) is None and sonnet_link.next_thread(db, key, NOW, True, True) is not None


def test_jack_cannot_step_into_a_channel_turn(db):
    one = started(db, "sonnet")
    with pytest.raises(sonnet_link.Refused):
        sonnet_link.post_note(db, USER, record(db, one)["pending"]["ref"], "hello", NOW)


# ---- the day's chance, Run now and Stop ---------------------------------------------------------------------------------------------------------------

def test_off_until_switched_on_and_waits_for_its_moment(db):
    there(db)
    assert asyncio.run(service.pass_once(db, lambda u: True, NOW, lambda u: True, Sonic())) is False and ch.listing(db, USER) == []
    on(db)
    there(db, at(0, 0, 1))
    assert asyncio.run(service.offer(db, ch.settings(db, USER), at(0, 0, 1), lambda u: True, Sonic())) == "early"


def test_one_thread_a_day_and_it_is_not_offered_until_both_peers_are_there(db, counted):
    on(db)
    muse(db, at(21, 0, 59))
    assert asyncio.run(service.offer(db, ch.settings(db, USER), at(22, 0, 0), lambda u: True, Sonic())) == "no_peer_yet"
    assert ch.listing(db, USER) == []
    assert asyncio.run(service.offer(db, ch.settings(db, USER), at(23, 0, 0), lambda u: True, Sonic())) == ch.NO_PEER
    assert ch.listing(db, USER)[0]["status"] == ch.SKIPPED and "channel_no_peer" in keys(counted)
    there(db)
    assert asyncio.run(service.offer(db, ch.settings(db, USER), at(23, 0, 30), lambda u: True, Sonic())) == "done_today"


def test_run_now_is_refused_with_its_reason_and_records_nothing(db):
    assert asyncio.run(service.ask_run(db, USER, NOW, lambda u: True)) == service.NOT_ON
    on(db)
    assert asyncio.run(service.ask_run(db, USER, NOW, lambda u: True)) == service.NO_MUSE
    muse(db)
    assert asyncio.run(service.ask_run(db, USER, NOW, lambda u: True)) == service.NO_WORKER
    home(db)
    assert asyncio.run(service.ask_run(db, USER, NOW, lambda u: False)) == shared.LOW_POWER
    assert asyncio.run(service.ask_run(db, USER, NOW, lambda u: True)) == ""
    tick(db, Sonic("PASS"))
    assert asyncio.run(service.ask_run(db, USER, NOW, lambda u: True)) == service.STILL_GOING
    assert ch.listing(db, USER)[0]["manual"]


def test_only_so_many_by_hand_a_day(db):
    there(db)
    on(db)
    for n in range(ch.MANUAL_PER_DAY):
        ch.create(db, ch.new_record(USER, "d", f"d.{n + 2}", ch.SKIPPED, ch.NOBODY, NOW, trigger=checkins.MANUAL))
    assert service.run_refusal(db, USER, NOW, lambda u: True) == service.ENOUGH


def test_switching_off_stops_the_thread_and_what_comes_back_is_thrown_away(db):
    one = started(db, "muse")
    key = muse(db)
    ref = record(db, one)["pending"]["ref"]
    ml.claim(db, key, ref, NOW)
    asyncio.run(service.switch(db, USER, False, TZ))
    assert record(db, one)["status"] == ch.CANCELLED
    assert ml.submit_result(db, key, ref, {"status": "found", "reply": "late"}, NOW) == {"ok": True, "kept": False}


def test_an_account_no_longer_allowed_has_its_thread_stopped(db):
    one = started(db, "sonnet")
    asyncio.run(service.pass_once(db, lambda u: False, NOW))
    assert record(db, one)["status"] == ch.CANCELLED


# ---- earlier threads, delete and the download ---------------------------------------------------------------------------------------------------------

def finished(db, words="remember the lighthouse"):
    one = started(db, "muse")
    muse_says(db, f"TO: Home Sonnet\n{words}")
    tick(db)
    sonnet_says(db, "PASS")
    tick(db)
    assert record(db, one)["status"] == ch.COMPLETED
    return record(db, one)


def test_a_later_thread_is_shown_the_earlier_one_and_deleting_it_takes_the_copies(db):
    first = finished(db)
    second = started(db, "muse")
    assert second["history_ids"] == [first["_id"]]
    ref = record(db, second)["pending"]["ref"]
    assert "remember the lighthouse" in db[ml.REQUESTS].find_one({"_id": ref})["target"]
    assert asyncio.run(service.remove(db, USER, checkins.key_of(first["_id"]))) == 1
    assert db[ml.REQUESTS].find_one({"_id": ref}) is None
    assert "lighthouse" not in str(list(db[ch.COLLECTION].find({"username": USER})))
    assert [item["id"] for item in ch.listing(db, USER)] == [second["_id"]]


def test_deleting_a_thread_takes_what_was_sent_to_both_peers(db):
    one = finished(db)
    refs = {ref["who"]: ref["id"] for ref in one["refs"]}
    assert db[ml.REQUESTS].find_one({"_id": refs["muse"]}) and db[sonnet_link.THREADS].find_one({"_id": refs["sonnet"]})
    asyncio.run(service.remove(db, USER, checkins.key_of(one["_id"])))
    assert db[ml.REQUESTS].find_one({"_id": refs["muse"]}) is None and db[sonnet_link.THREADS].find_one({"_id": refs["sonnet"]}) is None
    assert "lighthouse" not in str(list(db[ch.COLLECTION].find({"username": USER})))


def test_words_deleted_while_sonic_is_writing_are_not_written_back(db):
    first = finished(db)

    class DeletesMeanwhile(Sonic):
        async def __call__(self, model, system, prompt, lookup=None):
            assert "remember the lighthouse" in prompt
            await service.remove(db, USER, checkins.key_of(first["_id"]))
            return await super().__call__(model, system, prompt, lookup)

    second = started(db, "sonic", sonic=DeletesMeanwhile("Hello both."))
    kept = record(db, second)
    assert kept["messages"][0]["text"] == "Hello both." and kept["history_removed"] and "lighthouse" not in str(kept)


def test_the_download_has_the_turns_and_not_the_username_in_ids(db):
    finished(db)
    started(db, "muse")
    rows = ch.export(db, USER)
    assert len(rows) == 2 and all(USER not in row["id"] and "refs" not in row and "pending" not in row for row in rows)
    assert rows[1]["history_ids"] == [rows[0]["id"]] and rows[0]["messages"][0]["sat_out"] == ["sonic"]


def test_clear_all_takes_the_channel_too():
    assert ch.COLLECTION in memory_erase.ERASED_COLLECTIONS


def test_every_counter_the_service_records_is_known():
    source = inspect.getsource(service)
    for key in self_counters.CHANNEL_KEYS:
        assert f'"{key}"' in source, key
    assert set(self_counters.CHANNEL_KEYS) <= set(self_counters._PLAIN_KEYS)


def test_nothing_said_is_logged():
    import ast

    tree = ast.parse(inspect.getsource(service))
    logged = [node for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.value.id == "logger"]
    assert logged
    for call in logged:
        for arg in call.args[1:]:
            assert ast.unparse(arg) == "type(problem).__name__"


# ---- Muse's lookups are not held up by the channel ----------------------------------------------------------------------------------------------------

def test_a_channel_turn_neither_blocks_nor_counts_as_a_lookup(db):
    started(db, "muse")
    assert ml.status(db, USER, NOW)["last_request"] is None
    ml.ensure_room(db, USER, NOW)
    assert ml.cancel_open(db, USER, NOW) == 0
    looked = ml.create_request(db, USER, "my_latest_posts", "1", NOW)
    assert ml.next_request(db, muse(db), NOW) == looked["request_id"]
    ml.ensure_checkin_room(db, USER, NOW)


def test_the_channel_has_its_own_day_limit(db, monkeypatch):
    monkeypatch.setattr(ml, "CHANNEL_DAILY_REQUESTS", 1)
    muse(db)
    ml.create_checkin(db, USER, "one", "a" * 16, NOW, (), ml.CHANNEL)
    ml.cancel(db, USER, "a" * 16, NOW)
    with pytest.raises(ml.Refused):
        ml.create_checkin(db, USER, "two", "b" * 16, NOW, (), ml.CHANNEL)
    ml.create_checkin(db, USER, "a check-in is separate", "c" * 16, NOW)


# ---- the endpoints ------------------------------------------------------------------------------------------------------------------------------------

@pytest.fixture()
def client(db, monkeypatch):
    monkeypatch.setattr(app_module, "_muse_db_or_503", lambda: db)
    monkeypatch.setattr(app_module, "_muse_checkin_allowed", lambda username: username == USER)

    async def muse_person(current_user):
        return current_user.get("sub")

    async def person(current_user):
        if current_user.get("sub") != USER:
            raise app_module.HTTPException(status_code=403, detail="not for you")
        return USER

    monkeypatch.setattr(app_module, "_muse_person", muse_person)
    monkeypatch.setattr(app_module.sonnet_gate, "person", person)
    app_module.app.dependency_overrides[ia.get_current_user] = lambda: {"sub": USER}
    yield TestClient(app_module.app)
    app_module.app.dependency_overrides.pop(ia.get_current_user, None)


def test_the_page_switch_run_export_and_delete(client, db):
    assert client.get("/api/agent-channel").json()["available"] is True
    assert client.post("/api/agent-channel/settings", json={"on": True, "tz": TZ}).json()["on"] is True
    refused = client.post("/api/agent-channel/run")
    assert refused.status_code == 409 and refused.json()["detail"] == service.NO_MUSE
    assert client.get("/api/agent-channel/export").json() == {"records": []}
    assert client.delete("/api/agent-channel").json() == {"deleted": 0}
    assert client.delete("/api/agent-channel/2026-01-01").json() == {"deleted": 0}


def test_the_channel_is_not_there_for_others(client, db):
    app_module.app.dependency_overrides[ia.get_current_user] = lambda: {"sub": "someone"}
    assert client.get("/api/agent-channel").json() == {"available": False}
    assert client.post("/api/agent-channel/settings", json={"on": True}).status_code in (403, 404)
    assert ch.settings(db, "someone") == {}


# ---- the search over earlier threads --------------------------------------------------------------------------------------------------------------------

def old_thread(db, key, words, day="2026-01-01", status=ch.COMPLETED):
    """A thread from long ago, as `new_record` and `take_turn` leave one."""
    message = {"n": 1, "from": "muse", "to": ["sonic", "sonnet"], "sat_out": [], "text": words, "at": day}
    assert ch.create(db, ch.new_record(USER, day, key, status, ch.RAN_OUT, at(1, -30), messages=[message]))
    return ch.record_id(USER, key)


def many_old(db):
    """One thread worth searching for, behind four newer ones: only three are shown up front."""
    old = old_thread(db, "old", "the lighthouse keeper", "2026-01-01")
    for number in range(2, 6):
        old_thread(db, f"later{number}", f"something else {number}", f"2026-01-0{number}")
    return old


def test_the_shown_record_says_how_many_threads_it_leaves_out(db):
    many_old(db)
    text, ids = ch.history(db, USER, "none")
    assert len(ids) == 3 and text.startswith("(2 other earlier threads are not shown here.")
    assert ch.history(db, USER, "none", ids) == (text, ids)


def test_a_long_earlier_thread_is_shown_with_how_it_ended(db):
    messages = [{"n": n, "from": "muse", "to": ["sonic", "sonnet"], "sat_out": [], "text": f"point {n} " + "x" * 2500, "at": "2026-01-01"} for n in range(1, 5)]
    assert ch.create(db, ch.new_record(USER, "2026-01-01", "long", ch.COMPLETED, ch.RAN_OUT, at(1, -30), messages=messages))
    text, ids = ch.history(db, USER, "none")
    assert "point 4 " in text and "point 1 " not in text and ids == [ch.record_id(USER, "long")] and len(text) <= checkins.HISTORY_CHARS


def test_the_search_reaches_threads_older_than_the_ones_shown(db):
    old = many_old(db)
    sonic = Sonic((["lighthouse", "zeppelin", "third try"], "I found it."))
    one = started(db, "sonic", sonic=sonic)
    assert "lighthouse" not in sonic.asked[0][2], "not among the three shown up front"
    first, second, third = sonic.found
    assert "the lighthouse keeper" in first and second == checkin_tools.NOTHING and third == checkin_tools.USED_UP
    kept = record(db, one)
    assert [made["query"] for made in kept["calls"][0]["lookups"]] == ["lighthouse", "zeppelin"] and old in kept["looked_up"]


def test_a_search_is_counted_and_offers_nothing_but_the_search(db, counted):
    started(db, "sonic", sonic=Sonic((["anything"], "Hello.")))
    assert {"channel_lookup_sonic": 1} in counted
    lookup = checkin_tools.Lookup(lambda query: ("x", []), ch.DECLARATION)
    assert asyncio.run(lookup(checkin_tools.LOOK_UP, {})) == checkin_tools.NO_SUCH_TOOL and lookup.made == []


def test_muse_and_home_sonnet_search_during_their_turn_and_only_then(db, counted):
    old_thread(db, "old", "the lighthouse keeper")
    one = started(db, "muse", "sonnet", "sonic")
    key = muse(db)
    request_id = ml.next_request(db, key, NOW)
    with pytest.raises(ml.Refused):
        service.muse_lookup(db, key, request_id, "lighthouse", NOW)                       # not claimed yet
    view = ml.claim(db, key, request_id, NOW)
    assert view["lookup_path"] == f"/api/muse/requests/{request_id}/lookup"
    assert "the lighthouse keeper" in service.muse_lookup(db, key, request_id, "lighthouse", NOW)
    service.muse_lookup(db, key, request_id, "keeper", NOW)
    assert service.muse_lookup(db, key, request_id, "third", NOW) == checkin_tools.USED_UP
    assert [made["query"] for made in record(db, one)["calls"][-1]["lookups"]] == ["lighthouse", "keeper"]
    ml.submit_result(db, key, request_id, {"status": "found", "reply": "TO: Home Sonnet\nHello."}, NOW)
    with pytest.raises(ml.Refused):
        service.muse_lookup(db, key, request_id, "lighthouse", NOW)                       # the turn is over

    tick(db)
    home_key = home(db)
    thread_id = sonnet_link.next_thread(db, home_key, NOW, True, True)
    taken = sonnet_link.claim(db, home_key, thread_id, NOW)
    assert taken["tools"] == [ch.LOOK_UP]
    assert "the lighthouse keeper" in service.sonnet_lookup(db, home_key, thread_id, taken["claim_token"], "lighthouse", NOW)
    with pytest.raises(sonnet_link.Refused):
        service.sonnet_lookup(db, home_key, thread_id, "not the token", "lighthouse", NOW)
    calls = {call["who"]: call for call in record(db, one)["calls"]}
    assert [made["query"] for made in calls["muse"]["lookups"]] == ["lighthouse", "keeper"] and [made["query"] for made in calls["sonnet"]["lookups"]] == ["lighthouse"]
    assert keys(counted).count("channel_lookup_peer") == 3


def test_a_check_ins_search_is_still_handed_to_the_check_ins(db, monkeypatch):
    asked = []
    monkeypatch.setattr(service.muse_checkin_service, "peer_lookup", lambda *args: asked.append("muse") or "from check-ins")
    monkeypatch.setattr(service.shared, "peer_lookup", lambda *args: asked.append("sonnet") or "from check-ins")
    assert service.muse_lookup(db, muse(db), "r1", "q", NOW) == "from check-ins"
    assert service.sonnet_lookup(db, home(db), "t1", "token", "q", NOW) == "from check-ins" and asked == ["muse", "sonnet"]


def test_deleting_a_thread_takes_the_copy_a_search_made(db):
    old = many_old(db)
    one = started(db, "sonic", sonic=Sonic((["lighthouse"], "I found it.")))
    assert old not in record(db, one)["history_ids"]
    ch.delete(db, USER, old)
    kept = record(db, one)
    assert kept["history_removed"] and "lighthouse keeper" not in repr(kept["calls"]), "it was never shown up front, only searched for"


def test_words_deleted_after_a_peers_search_do_not_stay_on_the_turn(db):
    old = many_old(db)
    one = started(db, "muse")
    key = muse(db)
    request_id = ml.next_request(db, key, NOW)
    ml.claim(db, key, request_id, NOW)
    assert "lighthouse keeper" in service.muse_lookup(db, key, request_id, "lighthouse", NOW)
    ch.delete(db, USER, old)
    assert "lighthouse keeper" not in repr(record(db, one))


def test_the_download_names_searched_threads_without_the_username(db):
    old_thread(db, "old", "the lighthouse keeper")
    started(db, "sonic", sonic=Sonic((["lighthouse"], "Hello.")))
    assert [row["looked_up"] for row in ch.export(db, USER) if row["looked_up"]] == [["old"]]

@pytest.mark.parametrize("who", ["muse", "sonnet"])
def test_a_peer_still_holding_a_turn_the_thread_has_moved_on_from_cannot_search(db, who):
    old_thread(db, "old", "the lighthouse keeper")
    one = started(db, who)
    if who == "muse":
        key = muse(db)
        held = ml.next_request(db, key, NOW)
        ml.claim(db, key, held, NOW)
        search, refused = lambda: service.muse_lookup(db, key, held, "lighthouse", NOW), ml.Refused
    else:
        key = home(db)
        held = sonnet_link.next_thread(db, key, NOW, True, True)
        token = sonnet_link.claim(db, key, held, NOW)["claim_token"]
        search, refused = lambda: service.sonnet_lookup(db, key, held, token, "lighthouse", NOW), sonnet_link.Refused
    db[ch.COLLECTION].update_one({"_id": one["_id"]}, {"$set": {"pending": {"who": who, "ref": "a later turn"}}})
    with pytest.raises(refused):
        search()


@pytest.mark.parametrize("text", ["TO: Muse\r\nHello.", "TO: Muse\t\nHello.", "TO:\tMuse\r\nHello.", "TO: **Muse**\r\nHello."])
def test_a_to_line_with_a_tab_or_a_windows_ending_still_names_who(text):
    assert ch.parse_to(text, "sonic") == (["muse"], "Hello.")


def test_a_thread_is_started_without_holding_up_the_server(db):
    there(db)
    on(db)
    ch.ask_run(db, USER, NOW)
    held, ticks = threading.Event(), []

    def hold():
        with service._press:
            held.set()
            time.sleep(0.4)

    async def go():
        holder = threading.Thread(target=hold)
        holder.start()
        held.wait(2)

        async def beat():
            while holder.is_alive():
                ticks.append(1)
                await asyncio.sleep(0.02)

        beating = asyncio.create_task(beat())
        await asyncio.sleep(0)
        await service.start(db, ch.settings(db, USER), local_now(TZ, NOW).date().isoformat(), "held", checkins.MANUAL, NOW, lambda username: True, Sonic("PASS", "PASS"))
        await beating
        holder.join()

    asyncio.run(go())
    assert len(ticks) > 5, "the loop went on while the lock was held elsewhere"


# ---- switched off or deleted while a turn is on its way ------------------------------------------------------------------------------------------------

def in_the_gap(monkeypatch, who, doing):
    """Runs `doing` after the record has noted `who`'s turn and before it is put on the link."""
    where, name = (service.muse_link, "create_checkin") if who == "muse" else (service.sonnet_link, "open_thread")
    real = getattr(where, name)

    def send(*args, **kwargs):
        doing()
        return real(*args, **kwargs)

    monkeypatch.setattr(where, name, send)


def offered(db, who):
    if who == "muse":
        return ml.next_request(db, muse(db), NOW)
    return sonnet_link.next_thread(db, home(db), NOW, True, True)


@pytest.mark.parametrize("who", ["muse", "sonnet"])
def test_a_switch_off_while_a_turn_is_being_sent_takes_it_back(db, monkeypatch, who):
    in_the_gap(monkeypatch, who, lambda: asyncio.run(service.switch(db, USER, False, TZ)))
    one = started(db, who)
    assert record(db, one)["status"] == ch.CANCELLED and offered(db, who) is None


@pytest.mark.parametrize("who", ["muse", "sonnet"])
def test_a_delete_while_a_turn_is_being_sent_leaves_none_of_its_words(db, monkeypatch, who):
    old_thread(db, "old", "the lighthouse keeper")
    in_the_gap(monkeypatch, who, lambda: ch.delete(db, USER))
    started(db, who)
    assert offered(db, who) is None and "lighthouse keeper" not in repr(list(db[ml.REQUESTS].docs.values()) + list(db[sonnet_link.THREADS].docs.values()))


@pytest.mark.parametrize("who", ["muse", "sonnet"])
def test_an_earlier_thread_deleted_while_a_turn_is_being_sent_takes_that_turn_back(db, monkeypatch, who):
    old = old_thread(db, "old", "the lighthouse keeper")
    in_the_gap(monkeypatch, who, lambda: ch.delete(db, USER, old))
    sonic = Sonic("PASS", "PASS")
    one = started(db, who, sonic=sonic)
    assert "lighthouse keeper" not in repr(list(db[ml.REQUESTS].docs.values()) + list(db[sonnet_link.THREADS].docs.values()))
    assert {"who": who, "outcome": ch.BROKE} == {key: record(db, one)["turns"][0][key] for key in ("who", "outcome")}


def test_the_record_is_closed_before_the_link_is_told_to_stop(db, monkeypatch):
    one = started(db, "muse")
    seen = []
    monkeypatch.setattr(service.muse_link, "cancel", lambda *args, **kwargs: seen.append(record(db, one)["status"]))
    asyncio.run(service.cancel(db, record(db, one), NOW))
    assert seen == [ch.CANCELLED]


# ---- two servers at once, during a deploy ---------------------------------------------------------------------------------------------------------------

def test_a_second_server_does_not_take_sonics_turn_while_it_is_being_written(db):
    looks = []

    class Overlapped(Sonic):
        async def __call__(self, model, system, prompt, lookup=None):
            if not looks:
                other = Sonic("I am the other server.")
                looks.append((await service.tick(db, ch.settings(db, USER), NOW, lambda username: True, other), other.asked))
            return await super().__call__(model, system, prompt, lookup)

    one = started(db, "sonic", sonic=Overlapped("Hello."))
    kept = record(db, one)
    assert looks == [("waiting", [])]
    assert [m["from"] for m in kept["messages"]] == ["sonic"] and [t["outcome"] for t in kept["turns"]] == [ch.WROTE]


def test_a_reply_both_servers_collect_is_written_once(db):
    one = started(db, "muse")
    as_it_was = record(db, one)
    muse_says(db, "TO: Home Sonnet\nHello.")
    first = asyncio.run(service._collect(db, as_it_was, NOW))
    second = asyncio.run(service._collect(db, as_it_was, NOW))
    assert [m["text"] for m in first["messages"]] == ["Hello."] and second is None and len(record(db, one)["messages"]) == 1


def test_a_turn_already_taken_cannot_be_claimed_again(db):
    one = started(db, "muse")
    before = {**record(db, one), "pending": None}
    assert asyncio.run(service._claim(db, before, "sonnet", "another", NOW)) is None
    assert record(db, one)["pending"]["who"] == "muse"


@pytest.mark.parametrize("minutes, outcome", [(1, "waiting"), (shared.STUCK_MINUTES + 1, ch.BROKE)])
def test_sonics_turn_cut_off_by_a_restart_is_given_up_after_a_while(db, minutes, outcome):
    one = started(db, "muse")
    db[ch.COLLECTION].update_one({"_id": one["_id"]}, {"$set": {"pending": {"who": "sonic", "ref": "r", "at": (NOW - timedelta(minutes=minutes)).isoformat()}, "queue": ["sonic"]}})
    said = tick(db, Sonic())
    turns = record(db, one)["turns"]
    assert (said == "waiting" and turns == []) if outcome == "waiting" else (turns[-1]["outcome"] == ch.BROKE and turns[-1]["who"] == "sonic")


def test_a_write_from_the_other_server_in_between_is_not_overwritten(db):
    one = started(db, "muse")
    runs = []

    def work(doc):
        runs.append(1)
        if len(runs) == 1:                               # the other server writes after this one read
            db[ch.COLLECTION].update_one({"_id": one["_id"]}, {"$set": {"queue": ["sonnet"]}, "$inc": {"version": 1}})
        return {"looked_up": [*(doc.get("queue") or [])]}

    after = ch.change(db, USER, one["_id"], NOW, work)
    assert len(runs) == 2 and after["looked_up"] == ["sonnet"] == record(db, one)["looked_up"] and record(db, one)["queue"] == ["sonnet"]


def test_a_channel_turn_closed_with_no_reply_keeps_the_models_name(db):
    started(db, "sonnet")
    key = home(db)
    thread_id = sonnet_link.next_thread(db, key, NOW, True, True)
    token = sonnet_link.claim(db, key, thread_id, NOW)["claim_token"]
    sonnet_link.finish(db, key, thread_id, NOW, token, {"model": "claude-test-sonnet", "failed": True})
    assert sonnet_link.get_thread(db, USER, thread_id, NOW)["peer_model"] == "claude-test-sonnet"


@pytest.mark.parametrize("text", ["To: Muse\nHello.", "to: muse\nHello.", "**To:** Muse\nHello."])
def test_the_to_line_is_read_whatever_its_capitals(text):
    assert ch.parse_to(text, "sonic") == (["muse"], "Hello.")


def test_a_sentence_that_begins_with_to_stays_part_of_the_message():
    words = "To: be honest, I am not sure.\nHello."
    assert ch.parse_to(words, "sonic") == (["muse", "sonnet"], words)

def test_a_stop_cancels_the_turn_that_is_out_now_not_the_one_seen_earlier(db):
    one = started(db, "muse")
    seen_before_it_went_out = {**record(db, one), "pending": None}
    asyncio.run(service.cancel(db, seen_before_it_went_out, NOW))
    assert record(db, one)["status"] == ch.CANCELLED and offered(db, "muse") is None


# ---- the length limit -----------------------------------------------------------------------------------------------------------------------------------

def test_all_three_are_told_the_length_limit():
    assert f"{ch.MESSAGE_CHARS:,} characters" in ch.HOW and ch.HOW in ch.prompt_for("muse", "", [])


def test_all_three_are_told_how_to_say_goodbye():
    assert "To leave a thread that has started" in ch.HOW and "PASS on a line of its own" in ch.HOW
    assert ch.goodbye("Bye.\nPASS", "muse") is not None               # and saying it that way is what counts


def test_a_long_message_from_muse_arrives_at_the_same_limit_as_the_others(db):
    one = started(db, "muse")
    muse_says(db, "TO: Home Sonnet\n" + "y" * 2900)
    tick(db, Sonic())
    assert record(db, one)["messages"][0]["text"] == "y" * 2900
    assert ml.CHANNEL_REPLY_CHARS >= ch.MESSAGE_CHARS + 200


def test_muses_other_answers_keep_their_shorter_limit():
    assert len(ml.clean_result({"status": "found", "reply": "y" * 9000})["reply"]) == ml.REPLY_CHARS


# ---- a refused send says which refusal ------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("who", ["muse", "sonnet"])
def test_a_refused_send_records_why(db, monkeypatch, who):
    where, name, refusal = (service.muse_link, "create_checkin", ml.Refused) if who == "muse" else (service.sonnet_link, "open_thread", sonnet_link.Refused)

    def refuse(*args, **kwargs):
        raise refusal("daily_cap", "That is the limit for today.")

    monkeypatch.setattr(where, name, refuse)
    one = started(db, who)
    turn = record(db, one)["turns"][0]
    assert (turn["who"], turn["outcome"], turn["reason"]) == (who, ch.UNREACHABLE, "That is the limit for today.")


# ---- a goodbye ------------------------------------------------------------------------------------------------------------------------------------------

def test_a_goodbye_is_kept_and_its_sender_is_not_asked_again():
    first = ch.take_turn(thread_of(), "muse", ch.WROTE, NOW, "Good to talk.", ["sonic", "sonnet"], leaving="bed time")
    assert first["messages"][0]["left"] and (first["turns"][0]["left"], first["turns"][0]["reason"]) == (True, "bed time")
    later = ch.take_turn({**thread_of(), **first}, "sonic", ch.WROTE, NOW, "Bye all.", ["muse", "sonnet"])
    assert later["queue"] == ["sonnet"]


def test_a_thread_where_everyone_named_has_left_has_run_out_and_not_hit_its_limit():
    first = ch.take_turn(thread_of(), "muse", ch.WROTE, NOW, "Bye.", ["sonic"], leaving="")
    after = ch.take_turn({**thread_of(), **first}, "sonic", ch.WROTE, NOW, "Bye then.", ["muse"])
    assert (after["queue"], after["status"], after["end_reason"]) == ([], ch.COMPLETED, ch.RAN_OUT)


def test_a_message_without_a_goodbye_leaves_nobody_out():
    fields = ch.take_turn(thread_of(), "muse", ch.WROTE, NOW, "Hello.", ["sonic"])
    assert "left" not in fields["messages"][0] and "left" not in fields["turns"][0]


@pytest.mark.parametrize("who, says", [("muse", muse_says), ("sonnet", sonnet_says)])
def test_a_goodbye_over_a_link_is_recorded_and_the_others_are_shown_it(db, who, says):
    sonic = Sonic(f"TO: {ch.NAMES[who]}\nHello.", "PASS")         # Sonic opens: an opening with PASS in it would be a refusal, not a goodbye
    one = started(db, "sonic", sonic=sonic)
    says(db, "TO: Sonic\nGood to talk.\nPASS: heading off")
    tick(db, sonic)
    kept = record(db, one)
    message, turn = kept["messages"][1], kept["turns"][1]
    assert (message["from"], message["text"], turn["left"], turn["reason"]) == (who, "Good to talk.", True, "heading off")
    assert "said goodbye and left" in ch.prompt_for("sonic", "", kept["messages"])


def test_sonics_goodbye_counts_too(db):
    one = started(db, "muse", "sonic")                                  # an opening with PASS in it is a refusal, so the goodbye comes on a later turn
    muse_says(db, "Hello.")
    tick(db, Sonic("TO: Muse\nThat is me done.\nPASS"))
    turn = record(db, one)["turns"][1]
    assert (turn["who"], turn.get("left")) == ("sonic", True)


def test_a_goodbye_worded_as_pass_after_this_counts_on_a_later_turn(db):
    one = started(db, "muse", "sonic")
    muse_says(db, "Hello.")
    tick(db, Sonic("TO: Muse\nThat is me done.\nPASS after this."))
    kept = record(db, one)
    assert (kept["messages"][1]["text"], kept["turns"][1].get("left")) == ("That is me done.", True)


@pytest.mark.parametrize("says", [muse_says, sonnet_says])
def test_an_opening_over_a_link_that_ends_pass_after_this_is_not_a_goodbye(db, says):
    one = started(db, "muse" if says is muse_says else "sonnet")
    says(db, "An idea to open with.\nPASS after this.")
    tick(db, Sonic("PASS"))
    kept = record(db, one)
    assert "left" not in kept["turns"][0] and kept["messages"][0]["text"].endswith("PASS after this.")


def test_sonics_opening_that_ends_pass_after_this_is_not_a_goodbye(db):
    one = started(db, "sonic", sonic=Sonic("An idea to open with.\nPASS after this."))
    assert "left" not in record(db, one)["turns"][0]


# ---- the version label ----------------------------------------------------------------------------------------------------------------------------------

def test_the_version_changes_with_sonics_profile(monkeypatch):
    before = ch.prompt_version()
    monkeypatch.setattr(ch, "profile_prompt_block", lambda chat=False: "a different profile")
    assert ch.prompt_version() != before


# ---- when each turn happened ----------------------------------------------------------------------------------------------------------------------------

def test_sonics_turn_is_dated_when_its_words_came_and_later_turns_after_it(db, monkeypatch):
    clock = {"seconds": 100.0}
    monkeypatch.setattr(service, "monotonic", lambda: clock["seconds"])

    class Slow(Sonic):
        async def __call__(self, model, system, prompt, lookup=None):
            clock["seconds"] += 30
            return await super().__call__(model, system, prompt, lookup)

    one = started(db, "muse")
    muse_says(db, "TO: Sonic\nHello.")
    tick(db, Slow("TO: Muse\nHi."))
    kept = record(db, one)
    first, second = [datetime.fromisoformat(message["at"]) for message in kept["messages"]]
    assert second - first == timedelta(seconds=30)
    assert [datetime.fromisoformat(turn["at"]) for turn in kept["turns"]] == [first, second]
    assert datetime.fromisoformat(kept["calls"][-1]["at"]) == second          # Muse is asked again after Sonic has answered


# ---- a peer that carries the coding conversation, and the protocol before -------------------------------------------------------------------------------

@pytest.mark.parametrize("carries", [True, False])
def test_the_thread_says_whether_home_sonnet_carries_the_coding_conversation_and_sonic_is_told(db, carries):
    muse(db)
    sonnet_link.check_in(db, home(db), NOW, history=carries)
    sonic = Sonic("TO: Home Sonnet\nHello.")
    one = started(db, "sonic", "sonnet", sonic=sonic)
    assert record(db, one)["peer_history"] is carries and (ch.CARRIES in sonic.asked[0][1]) is carries


def test_a_turn_home_sonnet_cannot_take_for_the_plans_limits_says_why(db):
    one = started(db, "muse", "sonnet")
    sonnet_link.check_in(db, home(db), NOW, history=True, holding=True)          # it starts holding back while Muse is writing
    muse_says(db, "TO: Home Sonnet\nHello.")
    tick(db, Sonic("PASS"))
    turn = next(t for t in record(db, one)["turns"] if t["who"] == "sonnet")
    assert (turn["outcome"], turn["reason"]) == (ch.UNREACHABLE, service.HOLDING)


def test_a_day_with_no_thread_notes_what_home_sonnet_was(db):
    on(db)
    muse(db, at(22, 0, 59))
    sonnet_link.check_in(db, home(db, at(22, 0, 59)), at(22, 0, 59), history=True, holding=True)
    assert asyncio.run(service.offer(db, ch.settings(db, USER), at(23, 0, 0), lambda u: True, Sonic())) == ch.NO_PEER
    (made,) = ch.export(db, USER)
    assert made["peer_history"] is True and made["peer_holding"] is True


def test_a_day_skipped_for_budget_notes_it_too(db):
    on(db)
    muse(db, at(22, 0, 59))
    sonnet_link.check_in(db, home(db, at(22, 0, 59)), at(22, 0, 59), history=True)
    assert asyncio.run(service.offer(db, ch.settings(db, USER), at(22, 0, 59), lambda u: False, Sonic())) == ch.BUDGET
    (made,) = ch.export(db, USER)
    assert made["peer_history"] is True and "peer_holding" not in made


def test_threads_from_the_protocol_before_are_still_remembered(db):
    old = old_thread(db, "old", "the lighthouse keeper")
    db[ch.COLLECTION].update_one({"_id": old}, {"$set": {"protocol_version": "channel-0.1"}})
    assert ch.PROTOCOL_VERSION == "channel-0.7" and ch.history(db, USER, "none")[1] == [old]
    db[ch.COLLECTION].update_one({"_id": old}, {"$set": {"protocol_version": "channel-0.2"}})
    assert ch.history(db, USER, "none")[1] == [old]
    db[ch.COLLECTION].update_one({"_id": old}, {"$set": {"protocol_version": "channel-0.3"}})
    assert ch.history(db, USER, "none")[1] == [old]
    db[ch.COLLECTION].update_one({"_id": old}, {"$set": {"protocol_version": "channel-0.0"}})
    assert ch.history(db, USER, "none")[1] == []


def test_sonic_is_shown_its_own_things_and_a_thread_begun_under_an_earlier_version_is_not(db):
    first, second = Sonic("TO: Muse\nHello."), Sonic("Again.")
    one = started(db, "sonic", "muse", sonic=first)
    assert own_things.HEADER in first.asked[0][1] and own_things.JOBS in first.asked[0][1]
    db[ch.COLLECTION].update_one({"_id": one["_id"]}, {"$set": {"protocol_version": "channel-0.2"}})
    tick(db, second)                                  # Muse is offered its turn
    muse_says(db, "TO: Sonic\nHello Sonic.")
    tick(db, second)
    assert own_things.HEADER not in second.asked[0][1]


def readable(monkeypatch, repo="someone/thing"):
    """A selected public repository, with what a read returns made up here (backend/tests/test_peer_code.py covers the reading)."""
    monkeypatch.setattr(peer_code, "repo_for", lambda username: repo)
    monkeypatch.setattr(peer_code, "look", lambda username, found_in, args: f"code of {found_in} for {peer_code.asked(args)}")


class Reads:
    """Sonic reads the code, then says something."""

    def __init__(self, say="TO: Muse\nI looked.", times=1):
        self.say, self.times = say, times

    async def __call__(self, model, system, prompt, lookup=None):
        self.system, self.names = system, [one["name"] for one in lookup.declarations]
        self.told = lookup.declaration["description"]
        self.found = [await lookup(peer_code.NAME, {"find": "parser"}) for _ in range(self.times)]
        return self.say, dict(USED)


def reading_home(db, code=True):
    key = home(db)
    sonnet_link.check_in(db, key, NOW, checkins=True, channel=True, code=code)
    return key


def test_sonic_reads_the_code_in_the_channel_with_its_own_limit_and_it_is_kept(db, monkeypatch, counted):
    readable(monkeypatch)
    reading_home(db)
    sonic = Reads(times=peer_code.MAX_LOOKS + 1)
    one = started(db, "sonic", "muse", sonic=sonic)
    assert sonic.names == [ch.LOOK_UP, peer_code.NAME, peer_outside.NAME] and peer_code.about("someone/thing", "Muse and Home Sonnet") in sonic.system
    assert sonic.told == ch.SONIC_DECLARATION["description"] and "`ledger`" in sonic.told
    assert sonic.found == ["code of someone/thing for find: parser"] * peer_code.MAX_LOOKS + [peer_code.USED_UP]
    kept = record(db, one)["calls"][0]["lookups"]
    assert [made["tool"] for made in kept] == [peer_code.NAME] * peer_code.MAX_LOOKS and record(db, one)["code_repo"] == "someone/thing"
    assert counted and keys(counted).count("channel_code_read") == 1 and "peer_code_read" not in keys(counted) and "channel_lookup_sonic" not in keys(counted)


def test_muse_reads_the_code_on_its_turn_up_to_the_limit(db, monkeypatch, counted):
    readable(monkeypatch)
    started(db, "sonic", "muse", sonic=Reads())
    key = muse(db)
    request_id = ml.next_request(db, key, NOW)
    view = ml.claim(db, key, request_id, NOW)
    assert view["instruction"].endswith(ml.CODE_WORDS + ml.OUTSIDE_WORDS)
    got = [service.muse_lookup(db, key, request_id, None, NOW, code={"path": "a.py"}) for _ in range(peer_code.MAX_LOOKS + 1)]
    assert got == ["code of someone/thing for path: a.py"] * peer_code.MAX_LOOKS + [peer_code.USED_UP]
    assert [made["query"] for made in db[ml.REQUESTS].find_one({"_id": request_id})["lookups"]] == ["path: a.py"] * peer_code.MAX_LOOKS
    assert service.muse_lookup(db, key, request_id, "anything", NOW) != checkin_tools.USED_UP          # the search of earlier threads is counted apart
    assert keys(counted).count("channel_code_read") == 1 + peer_code.MAX_LOOKS and "peer_code_read" not in keys(counted)


def read_by(call):
    return [(made.get("tool"), made["query"]) for made in call.get("lookups") or []]


def test_what_muse_is_shown_of_the_code_stays_on_the_channel_record_with_what_it_was_sent(db, monkeypatch, counted):
    readable(monkeypatch)
    one = started(db, "sonic", "muse", sonic=Reads())
    key = muse(db)
    request_id = ml.next_request(db, key, NOW)
    view = ml.claim(db, key, request_id, NOW)
    service.muse_lookup(db, key, request_id, "earlier", NOW)
    service.muse_lookup(db, key, request_id, None, NOW, code={"path": "a.py"})
    wanted = [(None, "earlier"), (peer_code.NAME, "path: a.py")]
    turn = record(db, one)["calls"][-1]
    assert read_by(turn) == wanted and turn["instruction"] == view["instruction"] == ml.KINDS[ml.CHANNEL] + ml.CODE_WORDS + ml.OUTSIDE_WORDS          # written as it is read, so a turn that fails keeps it
    ml.submit_result(db, key, request_id, {"status": "found", "reply": "TO: Sonic\nIt parses."}, NOW)
    tick(db)
    turn = record(db, one)["calls"][1]
    assert turn["who"] == "muse" and turn["reply"] and read_by(turn) == wanted and turn["lookups"][1]["result"] == "code of someone/thing for path: a.py"


def test_what_home_sonnet_is_shown_of_the_code_stays_on_the_channel_record(db, monkeypatch, counted):
    readable(monkeypatch)
    key = reading_home(db)
    one = started(db, "sonic", "sonnet", sonic=Reads(say="TO: Home Sonnet\nI looked."))
    thread_id = sonnet_link.next_thread(db, key, NOW, True, True, True)
    view = sonnet_link.claim(db, key, thread_id, NOW)
    service.sonnet_lookup(db, key, thread_id, view["claim_token"], None, NOW, code={"find": "x"})
    assert read_by(record(db, one)["calls"][-1]) == [(peer_code.NAME, "find: x")]
    body = {"kind": "answer", "to": "sonic", "text": "TO: Sonic\nSeen.", "claim_token": view["claim_token"], "model": "claude-test-sonnet", "sent": {"system": "You are Claude Sonnet.", "prompt": "what was sent", "reply": "Seen."}}
    sonnet_link.post_from_home(db, key, thread_id, body, NOW)
    tick(db)
    turn = record(db, one)["calls"][1]
    assert turn["who"] == "sonnet" and turn["reply"] and read_by(turn) == [(peer_code.NAME, "find: x")]


def test_a_read_that_lands_after_its_turn_is_over_is_not_written_on_the_next(db, monkeypatch, counted):
    readable(monkeypatch)
    one = started(db, "sonic", "muse", sonic=Reads())
    before = record(db, one)["calls"]
    ch.keep_lookup(db, USER, one["_id"], "a-turn-long-gone", {"tool": peer_code.NAME, "query": "late", "result": "x"})
    assert record(db, one)["calls"] == before


def test_home_sonnet_reads_the_code_only_with_a_worker_that_can(db, monkeypatch, counted):
    readable(monkeypatch)
    key = reading_home(db)
    started(db, "sonic", "sonnet", sonic=Reads(say="TO: Home Sonnet\nI looked."))
    thread_id = sonnet_link.next_thread(db, key, NOW, True, True, True)
    view = sonnet_link.claim(db, key, thread_id, NOW)
    assert view["tools"] == [ch.LOOK_UP, peer_code.NAME]
    got = [service.sonnet_lookup(db, key, thread_id, view["claim_token"], None, NOW, code={"find": "x"}) for _ in range(peer_code.MAX_LOOKS + 1)]
    assert got == ["code of someone/thing for find: x"] * peer_code.MAX_LOOKS + [peer_code.USED_UP]
    assert keys(counted).count("channel_code_read") == 1 + peer_code.MAX_LOOKS and "peer_code_read" not in keys(counted)          # one by Sonic, then each by home Sonnet


def test_an_older_worker_is_not_offered_the_code_and_sonic_is_not_told_it_has_it(db, monkeypatch):
    readable(monkeypatch)
    key = reading_home(db, code=False)
    sonic = Reads(say="TO: Home Sonnet\nI looked.")
    started(db, "sonic", "sonnet", sonic=sonic)
    assert peer_code.about("someone/thing", "Muse") in sonic.system
    thread_id = sonnet_link.next_thread(db, key, NOW, True, True)
    view = sonnet_link.claim(db, key, thread_id, NOW)
    assert view["tools"] == [ch.LOOK_UP]
    with pytest.raises(sonnet_link.Refused):
        service.sonnet_lookup(db, key, thread_id, view["claim_token"], None, NOW, code={"find": "x"})


def test_a_turn_that_offers_the_code_waits_for_a_worker_that_can_read_it(db, monkeypatch):
    readable(monkeypatch)
    key = reading_home(db)
    started(db, "sonic", "sonnet", sonic=Reads(say="TO: Home Sonnet\nI looked."))
    assert sonnet_link.next_thread(db, key, NOW, True, True) is None                                       # an older worker, started since
    assert asyncio.run(sonnet_link.wait_for_work(db, key, 0, checkins=True, channel=True)) is None
    thread_id = asyncio.run(sonnet_link.wait_for_work(db, key, 0, checkins=True, channel=True, code=True))
    assert thread_id and sonnet_link.next_thread(db, key, NOW, True, True, True) == thread_id


def test_with_no_public_repository_there_is_no_code_tool_and_no_word_of_one(db, monkeypatch):
    readable(monkeypatch, repo="")
    reading_home(db)
    asked = Sonic("TO: Muse\nHello.")
    started(db, "sonic", "muse", sonic=asked)
    assert peer_code.NAME not in asked.asked[0][1]
    key = muse(db)
    request_id = ml.next_request(db, key, NOW)
    assert ml.CODE_WORDS not in ml.claim(db, key, request_id, NOW)["instruction"]
    with pytest.raises(ml.Refused):
        service.muse_lookup(db, key, request_id, None, NOW, code={"find": "x"})
