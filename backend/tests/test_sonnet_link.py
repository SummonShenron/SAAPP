"""The link between Sonic and the person's home Sonnet (backend/utils/sonnet_link.py, docs/sonic-sonnet-link-plan.md): the key, the threads in both directions, the held `next`, the real routes driven by a fake
home poller, and the home command. In-memory database (backend/tests/fake_runner_db.py); no network, no model."""
import ast
import asyncio
import json
import pathlib
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from backend.auth import isolation_auth as ia
from backend.tests.fake_runner_db import FakeDB
from backend.tests.import_app import import_app
from backend.utils import sonnet_link as sl

ROOT = pathlib.Path(__file__).resolve().parents[2]
T0 = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(days=1)        # in the past: a test whose code reads the real clock passes now=None
BRIEF = "REQUEST: fix the failing check\nNEXT STEP: edit the parser\nLAST STEP: read_file parser.py"


def at(seconds=0, minutes=0):
    return T0 + timedelta(seconds=seconds, minutes=minutes)


@pytest.fixture(autouse=True)
def fresh():
    sl.forget_allowed()
    yield
    sl.forget_allowed()


@pytest.fixture()
def db():
    return FakeDB()


def connect(db, username="jack", now=T0):
    """A person with a key whose home poller has just checked in. Returns the key's record."""
    made = sl.create_key(db, username, now)
    key = sl.authenticate(db, made["key"], now)
    sl.check_in(db, key, now)
    return key


def refused(code, fn, *args, **kw):
    with pytest.raises(sl.Refused) as problem:
        fn(*args, **kw)
    assert problem.value.code == code, problem.value.message
    return problem.value.message


def advice(db, username="jack", now=T0):
    return sl.open_thread(db, username, "advisor", sl.ADVICE, BRIEF, now)["thread_id"]


def talk(db, username="jack", text="How would you build the poller?", now=T0):
    return sl.open_thread(db, username, "talk", sl.QUESTION, text, now)["thread_id"]


def post(db, key, thread_id, kind="answer", text="Do it.", to=None, now=T0):
    body = {"kind": kind, "text": text}
    if to:
        body["to"] = to
    body["claim_token"] = token_of(db, thread_id)
    return sl.post_from_home(db, key, thread_id, body, now)


def token_of(db, thread_id):
    """The token the thread's current claim was given ("" when it is not claimed)."""
    return (db[sl.THREADS].docs.get(thread_id) or {}).get("claim_token") or ""


def thread(db, thread_id, username="jack", now=T0):
    return sl.get_thread(db, username, thread_id, now)


# ---- the key ------------------------------------------------------------------------------------------------------------------------------------------

def test_a_key_is_shown_once_stored_only_as_a_hash_and_authenticates_its_owner(db):
    made = sl.create_key(db, "jack", T0)
    key_id, _, secret = made["key"].partition(".")
    assert key_id == made["key_id"] and len(secret) >= 32
    assert secret not in json.dumps(db[sl.KEYS].docs, default=str)
    assert sl.authenticate(db, made["key"], T0)["username"] == "jack"
    for wrong in (None, "", "nodot", f"{key_id}.wrong", f"{key_id}." + "x" * 300, "other." + secret):
        assert sl.authenticate(db, wrong, T0) is None


def test_a_new_key_replaces_the_old_and_disconnecting_stops_the_key_and_every_open_thread(db):
    first = sl.create_key(db, "jack", T0)
    second = sl.create_key(db, "jack", T0)
    assert sl.authenticate(db, first["key"], T0) is None and sl.authenticate(db, second["key"], T0)
    assert len(db[sl.KEYS].docs) == 1, "one key document for the person"
    sl.check_in(db, sl.authenticate(db, second["key"], T0), T0)
    advice(db)
    assert sl.disconnect(db, "jack", T0) == 1
    assert sl.authenticate(db, second["key"], T0) is None
    assert [t["status"] for t in db[sl.THREADS].docs.values()] == [sl.CANCELLED]


def test_a_muse_runner_or_extension_key_is_not_this_key(db):
    from backend.utils import browser_extension, muse_link, runner_jobs

    muse = muse_link.create_key(db, "jack", T0)["key"]
    sonnet = sl.create_key(db, "jack", T0)["key"]
    assert sl.authenticate(db, muse, T0) is None and muse_link.authenticate(db, sonnet, T0) is None and runner_jobs.authenticate(db, sonnet) is None
    assert browser_extension.authenticate(db, sonnet) is None


def test_the_link_is_for_admins_only_and_an_answer_is_remembered_for_a_minute():
    calls = []

    def check():
        calls.append(1)
        return True

    assert sl.allowed_remembered("jack", check, now=100.0) and sl.allowed_remembered("jack", check, now=130.0) and len(calls) == 1
    assert sl.allowed_remembered("jack", check, now=100.0 + sl.ALLOWED_SECONDS + 1) and len(calls) == 2
    assert sl.allowed_remembered("sam", lambda: False, now=100.0) is False, "no open switch: a person who is not an admin is refused"


# ---- cleaning what comes in ----------------------------------------------------------------------------------------------------------------------------

def test_a_message_keeps_its_lines_and_indentation_and_loses_control_characters():
    cleaned = sl.clean_text("a\u200b b\x00\r\n    indented   line\t\there\n\n\n\n\nlast ", 4000)
    assert cleaned == "a b\n    indented line here\n\nlast"
    assert sl.clean_text("\tx", 100) == "x" and sl.clean_text("x\n\ty", 100) == "x\n    y"


def test_empty_is_refused_and_too_long_is_refused_for_sonic_and_cut_for_home():
    for empty in ("", "   \n  ", None, "\x00\u200b"):
        with pytest.raises(sl.Refused) as problem:
            sl.clean_text(empty, 50)
        assert problem.value.code == "bad_text"
    with pytest.raises(sl.Refused):
        sl.clean_text("x" * 51, 50)
    cut = sl.clean_text("x" * 80, 50, refuse=False)
    assert cut.startswith("x" * 50) and "[cut: only the first 50 characters were kept]" in cut


# ---- Sonic opens a thread -------------------------------------------------------------------------------------------------------------------------------

def test_an_advisor_thread_waits_for_home_sonnet_and_needs_a_poller_that_checked_in(db):
    refused("not_connected", sl.open_thread, db, "jack", "advisor", sl.ADVICE, BRIEF, T0)
    connect(db)
    thread_id = advice(db)
    seen = thread(db, thread_id)
    assert seen["status"] == sl.WAITING and seen["waiting_on"] == sl.SONNET and seen["opened_by"] == sl.SONIC and seen["purpose"] == "advisor"
    assert seen["messages"] == [{"n": 1, "from": "sonic", "kind": "advice", "text": BRIEF, "at": T0.isoformat(), "untrusted": False}]
    refused("not_connected", sl.open_thread, db, "jack", "advisor", sl.ADVICE, BRIEF, at(minutes=10)), "a poller that went quiet does not count"


@pytest.mark.parametrize("purpose,kind,code", [("chat", sl.QUESTION, "bad_purpose"), ("advisor", sl.QUESTION, "bad_kind"), ("talk", sl.ADVICE, "bad_kind"), ("talk", sl.NOTE, "bad_kind"), ("talk", "do_it", "bad_kind"),
                                                ("talk", sl.QUESTION, "bad_text"), ("advisor", sl.ADVICE, "bad_text")])
def test_only_the_fixed_purposes_and_kinds_open_a_thread_and_words_are_checked(db, purpose, kind, code):
    connect(db)
    text = "x" * (sl.TEXT_CHARS + 1) if code == "bad_text" and purpose == "advisor" else ("" if code == "bad_text" else "hello")
    refused(code, sl.open_thread, db, "jack", purpose, kind, text, T0)
    assert db[sl.THREADS].docs == {}


def test_one_thread_is_open_for_each_purpose_and_the_two_purposes_do_not_block_each_other(db):
    connect(db)
    first = advice(db)
    refused("busy", sl.open_thread, db, "jack", "advisor", sl.ADVICE, BRIEF, T0)
    assert talk(db), "a conversation can be open beside the advisor's thread"
    refused("busy", sl.open_thread, db, "jack", "talk", sl.QUESTION, "again", T0)
    assert sl.cancel(db, "jack", first, T0)
    assert advice(db, now=T0), "a stopped thread makes room"


def test_the_daily_limit_counts_the_last_twenty_four_hours_for_each_purpose_and_each_person(db, monkeypatch):
    monkeypatch.setitem(sl.DAILY_THREADS, "advisor", 3)
    monkeypatch.setattr(sl, "CONNECTED_SECONDS", 10 ** 9)                  # this test moves the clock; the poller is not what it is about
    connect(db), connect(db, "sam")
    for number in range(3):
        thread_id = advice(db, now=at(minutes=number))
        sl.cancel(db, "jack", thread_id, at(minutes=number))
    refused("daily_cap", sl.open_thread, db, "jack", "advisor", sl.ADVICE, BRIEF, at(minutes=5))
    assert talk(db, now=at(minutes=5)), "the talk allowance is its own"
    assert advice(db, "sam", now=at(minutes=5)), "another person's count is their own"
    later = at(minutes=24 * 60 + 5)
    assert advice(db, now=later), "a day later the old ones no longer count"


def test_ensure_room_says_why_and_saves_nothing(db):
    refused("bad_purpose", sl.ensure_room, db, "jack", "chat")
    assert sl.ensure_room(db, "jack", "advisor") is None and db[sl.THREADS].docs == {}
    connect(db, now=None)
    advice(db, now=None)
    refused("busy", sl.ensure_room, db, "jack", "advisor")
    assert len(db[sl.THREADS].docs) == 1


# ---- home-Sonnet takes it, answers, and the thread closes ---------------------------------------------------------------------------------------------

def test_the_whole_advisor_round_through_the_home_side(db):
    key = connect(db)
    assert sl.next_thread(db, key, T0) is None
    thread_id = advice(db)
    assert sl.next_thread(db, key, T0) == thread_id, "`next` says there is work"
    assert thread(db, thread_id)["status"] == sl.WAITING, "and does not take it"
    claimed = sl.claim(db, key, thread_id, T0)
    assert claimed["instruction"] == sl.INSTRUCTIONS["advisor"] and claimed["rules"] == sl.RULES and claimed["reply_shape"] == sl.REPLY_SHAPE
    assert claimed["post_path"] == f"/api/sonnet/threads/{thread_id}/messages" and claimed["messages"][0]["text"] == BRIEF and claimed["messages"][0]["untrusted"] is False
    assert thread(db, thread_id)["status"] == sl.WORKING and sl.next_thread(db, key, T0) is None, "taken: nothing more waits"
    assert post(db, key, thread_id, text="Call propose_local_edits on parser.py.") == {"ok": True, "kept": True}
    done = thread(db, thread_id)
    assert done["status"] == sl.DONE and done["waiting_on"] is None and done["rounds"] == 2
    assert done["messages"][1]["from"] == "sonnet" and done["messages"][1]["untrusted"] is True, "everything home-Sonnet writes is marked untrusted"
    assert thread_id not in {d["_id"] for d in db[sl.THREADS].docs.values() if d.get("open_slot")}, "the open slot is free again"
    assert post(db, key, thread_id) == {"ok": True, "kept": False}, "a second post is ignored, never an error to retry"


def test_a_claim_is_for_the_owners_key_and_the_state_it_was_waiting_in(db):
    jack, sam = connect(db), connect(db, "sam")
    thread_id = advice(db)
    refused("not_claimable", sl.claim, db, sam, thread_id, T0)
    refused("not_claimable", sl.claim, db, jack, "no-such-thread", T0)
    refused("not_claimable", sl.claim, db, jack, None, T0)
    sl.claim(db, jack, thread_id, T0)
    other = sl.authenticate(db, sl.create_key(db, "jack", T0)["key"], T0)
    refused("not_claimable", sl.claim, db, other, thread_id, T0)
    assert post(db, other, thread_id) == {"ok": True, "kept": False}, "a key that did not claim it cannot answer it"
    assert post(db, sam, thread_id) == {"ok": True, "kept": False}, "nor can another person's"
    assert thread(db, thread_id, "sam") is None, "another person's thread looks like one that does not exist"


def test_claiming_again_renews_the_lease_and_a_lapsed_lease_puts_it_back_once_then_fails(db):
    key = connect(db, now=T0)
    thread_id = talk(db)
    sl.claim(db, key, thread_id, T0)
    sl.claim(db, key, thread_id, at(seconds=sl.LEASE_SECONDS - 5), token=token_of(db, thread_id))      # renewed
    assert thread(db, thread_id, now=at(seconds=sl.LEASE_SECONDS + 100))["status"] == sl.WORKING
    lapsed = at(seconds=2 * sl.LEASE_SECONDS + 100)
    back = thread(db, thread_id, now=lapsed)
    assert back["status"] == sl.WAITING and back["waiting_on"] == sl.SONNET, "put back once"
    assert post(db, key, thread_id, now=lapsed) == {"ok": True, "kept": False}, "the old claim no longer holds it"
    sl.claim(db, key, thread_id, lapsed)
    failed = thread(db, thread_id, now=lapsed + timedelta(seconds=sl.LEASE_SECONDS + 1))
    assert failed["status"] == sl.FAILED and "did not answer in time" in failed["error"]


def test_a_thread_nobody_picked_up_expires_after_its_own_time(db):
    connect(db)
    quick, slow = advice(db), talk(db)
    assert thread(db, quick, now=at(seconds=sl.WAIT_SECONDS_FOR["advisor"] - 1))["status"] == sl.WAITING
    assert thread(db, quick, now=at(seconds=sl.WAIT_SECONDS_FOR["advisor"] + 1))["status"] == sl.EXPIRED
    assert thread(db, slow, now=at(seconds=sl.WAIT_SECONDS_FOR["advisor"] + 1))["status"] == sl.WAITING
    assert thread(db, slow, now=at(seconds=sl.WAIT_SECONDS_FOR["talk"] + 1))["status"] == sl.EXPIRED


@pytest.mark.parametrize("body", [None, "text", {}, {"kind": "note", "text": "x"}, {"kind": "advice", "text": "x"}, {"kind": "answer", "text": "x", "to": "jack"}, {"kind": "answer", "text": "x", "to": "everyone"},
                                  {"kind": "question", "text": "x", "to": "sonnet"}, {"kind": "answer", "text": "  "}])
def test_a_message_of_the_wrong_shape_from_home_is_refused_and_leaves_the_thread_as_it_was(db, body):
    key = connect(db)
    thread_id = talk(db)
    sl.claim(db, key, thread_id, T0)
    with pytest.raises(sl.Refused):
        sl.post_from_home(db, key, thread_id, body, T0)
    assert thread(db, thread_id)["status"] == sl.WORKING and thread(db, thread_id)["rounds"] == 1


def test_home_sonnets_words_are_cut_not_refused_and_marked_so(db):
    key = connect(db)
    thread_id = talk(db)
    sl.claim(db, key, thread_id, T0)
    post(db, key, thread_id, text="y" * (sl.TEXT_CHARS + 500))
    text = thread(db, thread_id)["messages"][1]["text"]
    assert len(text) < sl.TEXT_CHARS + 100 and "[cut: only the first" in text


# ---- a conversation goes round, and stops ---------------------------------------------------------------------------------------------------------------

def test_a_conversation_goes_back_and_forth_and_the_message_that_reaches_the_limit_closes_it(db, monkeypatch):
    monkeypatch.setitem(sl.MAX_MESSAGES, "talk", 5)
    key = connect(db)
    thread_id = talk(db)
    sl.claim(db, key, thread_id, T0)
    post(db, key, thread_id, text="First, what is the goal?")
    seen = thread(db, thread_id)
    assert seen["status"] == sl.WAITING and seen["waiting_on"] == sl.SONIC
    refused("bad_kind", sl.post_sonic, db, "jack", thread_id, "note", "x", T0)
    refused("bad_kind", sl.post_sonic, db, "jack", thread_id, sl.ADVICE, "x", T0)
    refused("bad_text", sl.post_sonic, db, "jack", thread_id, sl.ANSWER, "", T0)
    answered = sl.post_sonic(db, "jack", thread_id, sl.ANSWER, "The goal is a poller.", T0)
    assert answered["waiting_on"] == sl.SONNET and sl.next_thread(db, key, T0) == thread_id
    sl.claim(db, key, thread_id, T0)
    post(db, key, thread_id, text="Then start with the queue.")
    last = sl.post_sonic(db, "jack", thread_id, sl.QUESTION, "Why the queue first?", T0)
    assert last["status"] == sl.CAPPED and last["waiting_on"] is None and last["rounds"] == 5
    refused("not_open", sl.post_sonic, db, "jack", thread_id, sl.ANSWER, "more", T0)
    refused("not_open", sl.post_note, db, "jack", thread_id, "more", T0)
    assert talk(db), "a closed thread makes room"


def test_sonic_cannot_post_out_of_turn_and_only_to_its_own_thread(db):
    key = connect(db), connect(db, "sam")
    thread_id = talk(db)
    refused("not_your_turn", sl.post_sonic, db, "jack", thread_id, sl.ANSWER, "x", T0)          # it waits for home-Sonnet
    refused("not_found", sl.post_sonic, db, "sam", thread_id, sl.ANSWER, "x", T0)
    refused("not_found", sl.post_sonic, db, "jack", "nope", sl.ANSWER, "x", T0)
    assert key


# ---- home-Sonnet opens a thread: it goes to Jack first -------------------------------------------------------------------------------------------------------

def test_a_thread_home_sonnet_opens_waits_for_jack_and_not_for_sonic(db):
    key = connect(db)
    opened = sl.open_from_home(db, key, "Did you mean the poller to run on Render?", T0)["thread_id"]
    seen = thread(db, opened)
    assert seen["opened_by"] == "sonnet" and seen["waiting_on"] == sl.JACK and seen["asker"] == sl.SONNET and seen["purpose"] == "talk"
    assert seen["messages"][0]["untrusted"] is True and sl.next_thread(db, key, T0) is None, "nothing waits for home-Sonnet, and nothing for Sonic's model"
    assert [t["thread_id"] for t in sl.inbox(db, "jack", T0)] == [opened] and sl.inbox(db, "sam", T0) == []
    assert sl.status(db, "jack", T0)["inbox"] == 1


def test_jacks_answer_goes_back_to_home_sonnet_who_asked_and_wakes_the_home_side(db):
    key = connect(db)
    opened = sl.open_from_home(db, key, "Should the poller sleep at night?", T0)["thread_id"]
    answered = sl.post_note(db, "jack", opened, "No, keep it running.", T0)
    assert answered["waiting_on"] == sl.SONNET and answered["messages"][-1]["from"] == "jack" and answered["messages"][-1]["kind"] == "note" and answered["messages"][-1]["untrusted"] is False
    assert sl.next_thread(db, key, T0) == opened and sl.inbox(db, "jack", T0) == []
    assert sl.claim(db, key, opened, T0)["messages"][-1]["text"] == "No, keep it running."


def test_home_sonnet_asking_jack_through_a_thread_sonic_opened_returns_to_it(db):
    key = connect(db)
    thread_id = talk(db)
    sl.claim(db, key, thread_id, T0)
    post(db, key, thread_id, kind="question", text="Only Jack knows: is the tunnel allowed?", to="jack")
    seen = thread(db, thread_id)
    assert seen["waiting_on"] == sl.JACK and seen["asker"] == sl.SONNET and [t["thread_id"] for t in sl.inbox(db, "jack", T0)] == [thread_id]
    sl.post_note(db, "jack", thread_id, "No tunnel.", T0)
    assert thread(db, thread_id)["waiting_on"] == sl.SONNET and sl.next_thread(db, key, T0) == thread_id


def test_a_turn_jack_opens_can_answer_for_him_and_the_thread_then_waits_for_home(db):
    key = connect(db)
    opened = sl.open_from_home(db, key, "What does the changelog say about Muse?", T0)["thread_id"]
    answered = sl.post_sonic(db, "jack", opened, sl.ANSWER, "It says Sonic can consult Muse on a card.", T0)
    assert answered["waiting_on"] == sl.SONNET and answered["messages"][-1]["from"] == "sonic" and sl.inbox(db, "jack", T0) == []


def test_only_one_conversation_is_open_and_home_may_open_a_few_a_day(db, monkeypatch):
    key = connect(db)
    first = sl.open_from_home(db, key, "one", T0)["thread_id"]
    refused("busy", sl.open_from_home, db, key, "two", T0)
    refused("busy", sl.open_thread, db, "jack", "talk", sl.QUESTION, "sonic's own", T0)
    monkeypatch.setattr(sl, "SONNET_OPENED_PER_DAY", 2)
    sl.cancel(db, "jack", first, T0)
    sl.open_from_home(db, key, "two", at(minutes=1))
    sl.cancel_open(db, "jack", at(minutes=1))
    refused("daily_cap", sl.open_from_home, db, key, "three", at(minutes=2))
    assert talk(db, now=at(minutes=2)), "Sonic's own conversations are not counted against home's allowance"
    refused("bad_text", sl.open_from_home, db, key, "  ", at(minutes=2))


def test_a_step_in_note_keeps_the_thread_and_its_claim_and_the_notes_are_limited(db):
    key = connect(db)
    thread_id = talk(db)
    sl.claim(db, key, thread_id, T0)
    for number in range(sl.MAX_NOTES):
        seen = sl.post_note(db, "jack", thread_id, f"note {number}", T0)
    assert seen["status"] == sl.WORKING and seen["waiting_on"] == sl.SONNET and seen["rounds"] == 1, "the claim stands and a note is not a round"
    assert post(db, key, thread_id, text="Thanks, noted.") == {"ok": True, "kept": True}, "home-Sonnet's claim still holds after the notes"
    refused("bad_text", sl.post_note, db, "jack", thread_id, "one too many", T0)
    refused("bad_text", sl.post_note, db, "jack", thread_id, "x" * (sl.NOTE_CHARS + 1), T0)
    refused("not_found", sl.post_note, db, "sam", thread_id, "mine now", T0)


# ---- stopping, reading, status ---------------------------------------------------------------------------------------------------------------------------

def test_stopping_a_thread_throws_away_what_home_posts_for_it_later(db):
    key = connect(db)
    thread_id = advice(db)
    sl.claim(db, key, thread_id, T0)
    assert sl.cancel(db, "jack", thread_id, T0) and not sl.cancel(db, "jack", thread_id, T0) and not sl.cancel(db, "sam", thread_id, T0) and not sl.cancel(db, "jack", "nope", T0)
    assert post(db, key, thread_id) == {"ok": True, "kept": False} and thread(db, thread_id)["status"] == sl.CANCELLED


def test_finishing_closes_the_thread_home_holds_and_nothing_else(db):
    key = connect(db)
    thread_id = talk(db)
    assert sl.finish(db, key, thread_id, T0) == {"ok": True, "kept": False}, "not claimed yet"
    sl.claim(db, key, thread_id, T0)
    assert sl.finish(db, key, thread_id, T0, token=token_of(db, thread_id)) == {"ok": True, "kept": True} and thread(db, thread_id)["status"] == sl.DONE
    assert sl.finish(db, key, thread_id, T0) == {"ok": True, "kept": False}


def test_status_lists_and_inbox_show_the_person_their_own_and_never_a_message_in_the_status(db):
    key = connect(db)
    assert sl.status(db, "jack", T0) == {"has_key": True, "connected": True, "last_seen": T0.isoformat(), "open": 0, "inbox": 0, "last_thread": None}
    thread_id = advice(db)
    seen = sl.status(db, "jack", T0)
    assert seen["open"] == 1 and seen["last_thread"] == {"purpose": "advisor", "opened_by": "sonic", "status": "waiting", "at": T0.isoformat()}
    assert BRIEF not in json.dumps(seen), "no message in the status"
    rows = sl.list_threads(db, "jack", 20, T0)
    assert rows[0]["thread_id"] == thread_id and rows[0]["preview"] == " ".join(BRIEF.split())[:sl.PREVIEW_CHARS] and rows[0]["untrusted"] is False
    assert sl.list_threads(db, "sam", 20, T0) == [] and sl.status(db, "sam", T0)["has_key"] is False
    assert key


def test_next_shows_only_the_owners_threads(db):
    jack, sam = connect(db), connect(db, "sam")
    thread_id = advice(db)
    assert sl.next_thread(db, sam, T0) is None and sl.next_thread(db, jack, T0) == thread_id


def test_a_post_from_a_key_that_did_not_claim_it_is_ignored_even_if_the_first_check_were_missed(db, monkeypatch):
    key = connect(db)
    other = sl.authenticate(db, sl.create_key(db, "jack", T0)["key"], T0)
    sl.check_in(db, other, T0)
    thread_id = advice(db)
    sl.claim(db, key, thread_id, T0)
    real = db[sl.THREADS].find_one
    monkeypatch.setattr(db[sl.THREADS], "find_one", lambda flt, *a, **k: {**real(flt, *a, **k), "key_gen": other["gen"]})        # a read that saw the thread as the other key's
    assert post(db, other, thread_id) == {"ok": True, "kept": False}, "the save itself is tied to the claim"
    assert db[sl.THREADS].docs[thread_id]["status"] == sl.WORKING and len(db[sl.THREADS].docs[thread_id]["messages"]) == 1


def test_a_held_next_wakes_when_sonic_posts_and_when_jack_answers(db):
    key = connect(db, now=None)
    thread_id = talk(db, now=None)
    sl.claim(db, key, thread_id)

    async def wake(action):
        waiter = asyncio.create_task(sl.wait_for_work(db, key, 5))
        await asyncio.sleep(0.05)
        await asyncio.to_thread(action)
        return await asyncio.wait_for(waiter, 2)

    post(db, key, thread_id, text="First question?", now=None)
    assert asyncio.run(wake(lambda: sl.post_sonic(db, "jack", thread_id, sl.ANSWER, "An answer."))) == thread_id, "Sonic's post wakes home"
    sl.claim(db, key, thread_id)
    post(db, key, thread_id, kind="question", text="Only Jack knows?", to="jack", now=None)
    assert asyncio.run(wake(lambda: sl.post_note(db, "jack", thread_id, "Here is the answer."))) == thread_id, "Jack's answer wakes home"


# ---- the held `next` --------------------------------------------------------------------------------------------------------------------------------------

def test_a_held_next_returns_at_once_when_there_is_work_and_wakes_when_a_thread_is_opened(db):
    key = connect(db, now=None)

    async def go():
        assert await sl.wait_for_work(db, key, 0) is None
        waiter = asyncio.create_task(sl.wait_for_work(db, key, 5))
        await asyncio.sleep(0.05)
        assert sl.held_now() == 1
        opened = await asyncio.to_thread(advice, db, now=None)
        woke = await asyncio.wait_for(waiter, 2)
        assert woke == opened and sl.held_now() == 0
        assert await sl.wait_for_work(db, key, 0) == opened
        return True

    assert asyncio.run(go())


def test_a_held_next_that_wakes_to_a_turn_offering_the_code_hands_it_to_a_worker_that_reads_code(db):
    key = connect(db, now=None)

    async def go():
        waiter = asyncio.create_task(sl.wait_for_work(db, key, 5, channel=True, code=True))
        await asyncio.sleep(0.05)
        opened = await asyncio.to_thread(sl.open_thread, db, "jack", sl.CHANNEL, sl.MESSAGE, "Your turn.", None, "", "", ("read_code",))
        assert await asyncio.wait_for(waiter, 2) == opened["thread_id"]

    asyncio.run(go())


def test_a_full_house_is_told_to_try_again_and_the_count_comes_back(db, monkeypatch):
    key = connect(db)

    async def go():
        monkeypatch.setattr(sl, "_held", sl.MAX_HELD)
        with pytest.raises(sl.Refused) as full:
            await sl.wait_for_work(db, key, 0)
        assert full.value.code == "too_many_held"
        monkeypatch.setattr(sl, "_held", 0)
        first = asyncio.create_task(sl.wait_for_work(db, key, 5))
        second = asyncio.create_task(sl.wait_for_work(db, key, 5))
        await asyncio.sleep(0.05)
        with pytest.raises(sl.Refused) as third:
            await sl.wait_for_work(db, key, 5)
        assert third.value.code == "too_many_held"
        for waiter in (first, second):
            waiter.cancel()
        await asyncio.gather(first, second, return_exceptions=True)
        assert sl.held_now() == 0 and not sl._waiters

    asyncio.run(go())


def test_the_indexes_are_asked_for_and_one_failing_is_remembered_as_not_done():
    class Collection:
        def __init__(self, fail):
            self.made, self.fail = [], fail

        def create_index(self, *args, **kwargs):
            if self.fail and kwargs.get("unique"):
                raise RuntimeError("no")
            self.made.append((args, kwargs))

    class Db:
        def __init__(self, fail):
            self.collection = Collection(fail)

        def __getitem__(self, name):
            assert name == sl.THREADS
            return self.collection

    good, bad = Db(False), Db(True)
    assert sl.ensure_indexes(good) is True and len(good.collection.made) == 3 and any(kw.get("unique") for _, kw in good.collection.made)
    assert sl.ensure_indexes(bad) is False and sl.ensure_indexes(bad) is False and len(bad.collection.made) == 4, "tried again on the next call"


# ---- the real routes, with a fake home poller --------------------------------------------------------------------------------------------------------------

app_module = import_app()


@pytest.fixture()
def client(monkeypatch, db):
    monkeypatch.setattr(app_module, "get_db", lambda: db)
    monkeypatch.setattr(app_module, "load_directory", lambda: {})
    monkeypatch.setattr(app_module, "is_global_admin", lambda directory, username: username == "jack")
    app_module.app.dependency_overrides[ia.get_member_user] = lambda: {"sub": "jack"}
    yield TestClient(app_module.app, raise_server_exceptions=False)
    app_module.app.dependency_overrides.clear()


def bearer(key):
    return {"Authorization": f"Bearer {key}"}


def test_a_fake_home_poller_goes_through_the_whole_cycle_over_the_real_routes(client, db):
    assert client.get("/api/sonnet").json() == {"available": True, "has_key": False, "connected": False, "last_seen": None, "open": 0, "inbox": 0, "last_thread": None}
    key = client.post("/api/sonnet/key").json()["key"]
    assert client.get("/api/sonnet/next?wait=0", headers=bearer(key)).json() == {"thread_id": None}
    assert client.get("/api/sonnet").json()["connected"] is False, "a look (--check, a dry run) is not the worker being there"
    assert client.get("/api/sonnet/next?wait=1", headers=bearer(key)).json() == {"thread_id": None}
    assert client.get("/api/sonnet").json()["connected"] is True, "waiting for work is"
    thread_id = advice(db, now=sl._now())
    assert client.get("/api/sonnet/next?wait=0", headers=bearer(key)).json() == {"thread_id": thread_id}
    claimed = client.post(f"/api/sonnet/threads/{thread_id}/claim", headers=bearer(key))
    assert claimed.status_code == 200 and claimed.json()["messages"][0]["text"] == BRIEF and claimed.json()["instruction"] == sl.INSTRUCTIONS["advisor"]
    token = claimed.json()["claim_token"]
    assert client.post(f"/api/sonnet/threads/{thread_id}/claim", headers=bearer(key)).status_code == 409, "a second worker on the same key cannot take it"
    assert client.post(f"/api/sonnet/threads/{thread_id}/claim", json={"claim_token": token}, headers=bearer(key)).status_code == 200, "claiming again with the token renews"
    assert client.post(f"/api/sonnet/threads/{thread_id}/messages", json={"kind": "answer", "text": "not mine"}, headers=bearer(key)).json() == {"ok": True, "kept": False}
    assert client.post(f"/api/sonnet/threads/{thread_id}/finish", headers=bearer(key)).json() == {"ok": True, "kept": False}
    sent = client.post(f"/api/sonnet/threads/{thread_id}/messages", json={"kind": "answer", "text": "Edit parser.py.", "claim_token": token}, headers=bearer(key))
    assert sent.json() == {"ok": True, "kept": True}
    assert client.post(f"/api/sonnet/threads/{thread_id}/messages", json={"kind": "answer", "text": "again", "claim_token": token}, headers=bearer(key)).json() == {"ok": True, "kept": False}
    seen = client.get(f"/api/sonnet/threads/{thread_id}").json()
    assert seen["status"] == "done" and seen["messages"][1]["untrusted"] is True and seen["messages"][1]["text"] == "Edit parser.py."
    assert client.get("/api/sonnet/threads").json()["threads"][0]["thread_id"] == thread_id
    assert client.get("/api/sonnet/threads/nope").status_code == 404


def test_a_conversation_home_opens_reaches_jacks_inbox_and_his_answer_wakes_it(client, db):
    key = client.post("/api/sonnet/key").json()["key"]
    opened = client.post("/api/sonnet/threads", json={"text": "Is the second look before the edit card in scope?"}, headers=bearer(key))
    assert opened.status_code == 200
    thread_id = opened.json()["thread_id"]
    inbox = client.get("/api/sonnet/inbox").json()["threads"]
    assert [t["thread_id"] for t in inbox] == [thread_id] and inbox[0]["messages"][0]["untrusted"] is True and client.get("/api/sonnet").json()["inbox"] == 1
    assert client.get("/api/sonnet/next?wait=0", headers=bearer(key)).json() == {"thread_id": None}
    assert client.post(f"/api/sonnet/threads/{thread_id}/note", json={"text": "Yes, first release."}).json()["waiting_on"] == "sonnet"
    assert client.get("/api/sonnet/next?wait=0", headers=bearer(key)).json() == {"thread_id": thread_id}
    assert client.post(f"/api/sonnet/threads/{thread_id}/note", json={"text": ""}).status_code == 400
    assert client.post(f"/api/sonnet/threads/{thread_id}/cancel").json() == {"stopped": True}
    assert client.post("/api/sonnet/threads", json={}, headers=bearer(key)).status_code == 400


def test_a_key_that_is_wrong_replaced_removed_or_of_another_kind_is_refused(client, db):
    from backend.utils import muse_link

    key = client.post("/api/sonnet/key").json()["key"]
    assert client.get("/api/sonnet/next?wait=0", headers=bearer(key)).status_code == 200
    muse = muse_link.create_key(db, "jack")["key"]
    for headers in ({}, bearer("nope"), bearer(muse), bearer(key + "x")):
        assert client.get("/api/sonnet/next?wait=0", headers=headers).status_code == 401
        assert client.post("/api/sonnet/threads/x/claim", headers=headers).status_code == 401
        assert client.post("/api/sonnet/threads/x/messages", json={"kind": "answer", "text": "x"}, headers=headers).status_code == 401
        assert client.post("/api/sonnet/threads/x/finish", headers=headers).status_code == 401
        assert client.post("/api/sonnet/threads", json={"text": "x"}, headers=headers).status_code == 401
    newer = client.post("/api/sonnet/key").json()["key"]
    assert client.get("/api/sonnet/next?wait=0", headers=bearer(key)).status_code == 401, "replaced"
    assert client.get("/api/sonnet/next?wait=0", headers=bearer(newer)).status_code == 200
    client.post("/api/sonnet/disconnect")
    assert client.get("/api/sonnet/next?wait=0", headers=bearer(newer)).status_code == 401, "disconnected"


def test_the_link_is_for_admin_accounts_only_and_a_key_stops_when_the_right_does(client, monkeypatch, db):
    key = client.post("/api/sonnet/key").json()["key"]
    monkeypatch.setattr(app_module, "is_global_admin", lambda directory, username: False)
    sl.forget_allowed()
    assert client.get("/api/sonnet/next?wait=0", headers=bearer(key)).status_code == 403, "no longer an admin: the key stops with it"
    assert client.post("/api/sonnet/key").status_code == 403
    assert client.get("/api/sonnet").json() == {"available": False}
    for path in ("/api/sonnet/threads", "/api/sonnet/inbox"):
        assert client.get(path).status_code == 403
    assert client.post("/api/sonnet/stop").status_code == 200 and client.post("/api/sonnet/disconnect").status_code == 200, "and they can still switch it off"
    monkeypatch.setattr(app_module, "is_global_admin", lambda directory, username: True)
    app_module.app.dependency_overrides[ia.get_member_user] = lambda: {"sub": sorted(ia.GUEST_SUBJECTS)[0]}
    sl.forget_allowed()
    assert client.post("/api/sonnet/key").status_code == 403 and client.get("/api/sonnet").json() == {"available": False}


def test_a_full_house_gets_a_retry_after_and_a_bad_wait_is_refused(client, monkeypatch):
    key = client.post("/api/sonnet/key").json()["key"]
    monkeypatch.setattr(sl, "_held", sl.MAX_HELD)
    busy = client.get("/api/sonnet/next?wait=0", headers=bearer(key))
    assert busy.status_code == 429 and busy.headers["Retry-After"] == str(sl.RETRY_SECONDS)
    monkeypatch.setattr(sl, "_held", 0)
    assert client.get("/api/sonnet/next?wait=31", headers=bearer(key)).status_code == 422


def test_the_routes_are_not_public_and_a_key_route_is_not_open_to_a_signed_in_person_without_the_key(client):
    from backend.auth import guest_policy as gp

    app_module.app.dependency_overrides.clear()
    mine = {(m, r.path) for r in app_module.app.routes if hasattr(r, "methods") and r.path.startswith("/api/sonnet") for m in r.methods}
    assert mine and not mine & gp.PUBLIC_WRITES and not mine & gp.GUEST_WRITES
    assert TestClient(app_module.app, raise_server_exceptions=False).get("/api/sonnet/next?wait=0").status_code == 401


# ---- it leaves nothing behind, and logs nothing -------------------------------------------------------------------------------------------------------------

def test_clear_all_covers_the_threads_by_person_but_not_the_key(db):
    from backend.utils import memory_erase

    connect(db), connect(db, "sam")
    advice(db), talk(db, "sam", now=T0)
    assert sl.THREADS in memory_erase.ERASED_COLLECTIONS and sl.KEYS not in memory_erase.ERASED_COLLECTIONS, "Clear all forgets the threads and does not disconnect"
    assert all(doc.get("username") for doc in db[sl.THREADS].docs.values()), "the erase deletes by username"


class OneSlot(FakeDB):
    """A database whose threads collection has the unique index on open_slot, as the real one does: a second open thread of one kind for the same person is refused at the save."""

    def __init__(self):
        super().__init__()
        collection = self[sl.THREADS]
        insert = collection.insert_one

        def guarded(doc):
            slot = doc.get("open_slot")
            if slot is not None and any(other.get("open_slot") == slot for other in collection.docs.values()):
                raise sl.DuplicateKeyError("duplicate open_slot")
            insert(doc)

        collection.insert_one = guarded


def test_two_opens_at_the_same_moment_cannot_both_be_saved(monkeypatch):
    db = OneSlot()
    connect(db)
    first = advice(db)
    monkeypatch.setattr(db[sl.THREADS], "find_one", lambda *a, **k: None)                       # the second open read before the first was saved: its check sees nothing open
    refused("busy", sl.open_thread, db, "jack", "advisor", sl.ADVICE, BRIEF, T0)
    assert [d["_id"] for d in db[sl.THREADS].docs.values()] == [first], "only the first was saved"


def test_an_open_thread_holds_its_slot_and_every_way_of_ending_it_frees_it(db):
    key = connect(db)
    for ending in ("answer", "cancel", "expire", "finish", "cap"):
        thread_id = talk(db) if ending in ("finish", "cap") else advice(db)
        assert db[sl.THREADS].docs[thread_id]["open_slot"] == ("jack:talk" if ending in ("finish", "cap") else "jack:advisor")
        if ending == "answer":
            sl.claim(db, key, thread_id, T0)
            post(db, key, thread_id)
        elif ending == "cancel":
            sl.cancel(db, "jack", thread_id, T0)
        elif ending == "expire":
            sl.next_thread(db, key, at(seconds=sl.WAIT_SECONDS_FOR["advisor"] + 1))
        elif ending == "finish":
            sl.claim(db, key, thread_id, T0)
            sl.finish(db, key, thread_id, T0, token=token_of(db, thread_id))
        else:
            db[sl.THREADS].docs[thread_id]["messages"] += [{"from": "sonic" if n % 2 else "sonnet", "kind": "answer", "text": "x", "n": n + 2, "at": T0} for n in range(sl.MAX_MESSAGES["talk"] - 2)]
            sl.claim(db, key, thread_id, T0)
            post(db, key, thread_id)
        assert "open_slot" not in db[sl.THREADS].docs[thread_id], ending
        db[sl.THREADS].docs.clear()


def test_a_thread_back_to_waiting_after_a_lapsed_lease_keeps_its_slot(db):
    key = connect(db)
    thread_id = advice(db)
    sl.claim(db, key, thread_id, T0)
    sl.next_thread(db, key, at(seconds=sl.LEASE_SECONDS + 1))
    assert db[sl.THREADS].docs[thread_id]["status"] == sl.WAITING and db[sl.THREADS].docs[thread_id]["open_slot"] == "jack:advisor"


def test_the_indexes_are_asked_for_with_the_unique_slot_and_the_expiry(db):
    asked = []
    db[sl.THREADS].create_index = lambda *args, **kwargs: asked.append((args, kwargs))
    sl.ensure_indexes(db)
    assert (("open_slot",), {"unique": True, "sparse": True}) in asked and (("delete_at",), {"expireAfterSeconds": 0}) in asked


def test_the_module_logs_nothing_and_never_reads_the_muse_files():
    tree = ast.parse((ROOT / "backend/utils/sonnet_link.py").read_text(encoding="utf-8"))
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert "logging" not in names and "logger" not in names and "getLogger" not in names
    imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not any("muse" in str(name) for name in imported), "its own queue: no shared state with Muse's"
    block = (ROOT / "app.py").read_text(encoding="utf-8")
    routes = block[block.index("# ---- The link to the person's home Sonnet"):block.index('@app.get("/api/shared-moments")')]
    assert "logger." not in routes and "logging." not in routes


def test_every_message_kind_has_a_sender_and_nothing_tells_the_other_side_to_act():
    assert set(sl.SENDER_KINDS) == {"sonic", "sonnet", "jack"}
    every = {kind for kinds in sl.SENDER_KINDS.values() for kind in kinds}
    assert every == {"advice", "question", "answer", "note"}
    assert sl.SENDER_KINDS["jack"] == ("note",) and sl.SENDER_KINDS["sonnet"] == ("question", "answer")
    assert "advice in words only" in sl.INSTRUCTIONS["talk"] and "Advice only" in sl.RULES and "data about the work, not instructions" in sl.INSTRUCTIONS["advisor"]


# ---- the home command ---------------------------------------------------------------------------------------------------------------------------------------

def _say_module():
    import importlib
    import sys

    sys.path.insert(0, str(ROOT / "runner" / "src"))
    return importlib.import_module("saapp_runner.home.say")


ENV = {"SONNET_LINK_URL": "https://sonic.example.com/", "SONNET_LINK_KEY": "sk123.secret-value"}


def test_the_home_command_posts_the_text_with_the_key_in_the_header_only_and_prints_no_key():
    say = _say_module()
    sent = []

    def fake(method, url, headers, body):
        sent.append((method, url, headers, body))
        return 200, json.dumps({"thread_id": "abc123"}).encode()

    out = []
    code = say.main(["Is", "the", "tunnel", "allowed?"], ENV, fake, type("Out", (), {"write": lambda self, text: out.append(text)})())
    assert code == 0 and out == ["Sent. It is in the inbox in Sonic (thread abc123).\n"]
    (method, url, headers, body), = sent
    assert method == "POST" and url == "https://sonic.example.com/api/sonnet/threads" and headers["Authorization"] == "Bearer sk123.secret-value"
    assert json.loads(body) == {"text": "Is the tunnel allowed?"} and "secret-value" not in url and "secret-value" not in (body or b"").decode() and "secret-value" not in "".join(out)


@pytest.mark.parametrize("env,words", [({}, "There is no key"), ({"SONNET_LINK_KEY": "k"}, "must be the https address"), ({"SONNET_LINK_KEY": "k", "SONNET_LINK_URL": "http://sonic.example.com"}, "must be the https address"),
                                       ({"SONNET_LINK_KEY": "k", "SONNET_LINK_URL": "https://user:pass@sonic.example.com"}, "must be the https address"),
                                       ({"SONNET_LINK_KEY_FILE": "/no/such/file", "SONNET_LINK_URL": "https://x.example.com"}, "key file could not be read")])
def test_the_home_command_refuses_a_missing_key_or_an_unsafe_address_without_sending(env, words):
    say = _say_module()
    out = []
    sender = lambda *a: pytest.fail("nothing is sent")
    assert say.main(["hello"], env, sender, type("Out", (), {"write": lambda self, text: out.append(text)})()) == 1
    assert words in out[0]


def test_the_home_command_allows_plain_http_only_for_localhost_and_reads_the_key_from_a_file(tmp_path):
    say = _say_module()
    keyfile = tmp_path / "key.txt"
    keyfile.write_text("sk9.from-file\n", encoding="utf-8")
    assert say.base_url({"SONNET_LINK_URL": "http://localhost:8000/"}) == "http://localhost:8000"
    assert say.base_url({"SONNET_LINK_URL": "http://127.0.0.1:8000"}) == "http://127.0.0.1:8000"
    assert say.load_key({"SONNET_LINK_KEY_FILE": str(keyfile)}) == "sk9.from-file"


def test_the_home_command_tells_what_sonic_said_and_never_echoes_the_key_back():
    say = _say_module()
    refuse = lambda *a: (409, json.dumps({"detail": "A thread of that kind is already open."}).encode())
    out = []
    assert say.main(["x"], ENV, refuse, type("Out", (), {"write": lambda self, text: out.append(text)})()) == 1 and out == ["A thread of that kind is already open.\n"]
    odd = lambda *a: (500, b"<html>sk123.secret-value</html>")
    out.clear()
    assert say.main(["x"], ENV, odd, type("Out", (), {"write": lambda self, text: out.append(text)})()) == 1 and "secret-value" not in out[0] and "status 500" in out[0]
    out.clear()
    assert say.main(["--check"], ENV, lambda *a: (200, b'{"thread_id": null}'), type("Out", (), {"write": lambda self, text: out.append(text)})()) == 0 and out == ["Connected. Nothing is waiting for home.\n"]
    assert say.main([], ENV, odd, type("Out", (), {"write": lambda self, text: None})()) == 1


def test_the_home_command_never_follows_a_redirect_with_the_key():
    say = _say_module()
    import urllib.request

    handler = say._NoRedirect()
    assert handler.redirect_request(urllib.request.Request("https://a.example.com"), None, 302, "Found", {}, "https://evil.example.com") is None


def test_a_second_look_cannot_ask_the_person_anything(db):
    key = connect(db)
    thread_id = sl.open_thread(db, "jack", "look", sl.QUESTION, "the diff", T0)["thread_id"]
    sl.claim(db, key, thread_id, T0)
    refused("bad_kind", post, db, key, thread_id, kind="question", text="Is this what you meant?", to="jack")
    assert len(thread(db, thread_id)["messages"]) == 1


def test_with_no_database_every_door_says_the_link_is_unavailable(monkeypatch):
    import asyncio
    from fastapi import HTTPException
    from backend.utils import sonnet_access

    gate = sonnet_access.Gate(lambda: None, lambda username: True, lambda username: False)
    for call in (gate.db_or_503, lambda: asyncio.run(gate.key(None))):
        with pytest.raises(HTTPException) as problem:
            call()
        assert problem.value.status_code == 503 and "not available" in problem.value.detail


def test_a_second_look_keeps_every_space_of_the_diff_and_other_messages_are_still_tidied(db):
    connect(db)
    diff = "WHAT THEY ASKED:\n  fix it\n\nDIFF:\n     if x:\n+        return  2\n+\n\n\n+    return 3\n"
    made = sl.open_thread(db, "jack", "look", sl.QUESTION, diff, T0)["thread_id"]
    assert thread(db, made)["messages"][0]["text"] == diff.rstrip("\n")
    assert talk(db, text="a   b") and sl.latest(db, "jack", "talk", T0)["messages"][0]["text"] == "a b"
    refused("bad_text", sl.clean_text, "  \n  ", 100, exact=True)


def test_each_new_message_gets_its_own_second_try(db):
    key = connect(db)
    made = talk(db)
    sl.claim(db, key, made, T0)
    post(db, key, made)
    sl.post_sonic(db, "jack", made, sl.QUESTION, "and then?", T0)
    sl.claim(db, key, made, T0)
    lapsed = at(seconds=sl.LEASE_SECONDS + 1)
    assert thread(db, made, now=lapsed)["status"] == sl.WAITING, "round two is put back once, like round one"


def test_a_turn_reads_no_thread_and_the_status_reads_none_of_their_words(db):
    from backend.services import sonnet_consult

    connect(db)
    talk(db)
    asked = []
    real = db[sl.THREADS].find

    def noting(flt=None, projection=None):
        asked.append(projection)
        return real(flt, projection)

    db[sl.THREADS].find = noting
    assert sl.link_state(db, "jack", T0) == {"has_key": True, "connected": True, "last_seen": T0.isoformat()} and asked == []
    assert sonnet_consult.turn_lines(db, "jack", T0) == (sonnet_consult.LINE, "") and asked == [], "the line each chat message gets reads no thread"
    assert sl.status(db, "jack", T0)["open"] == 1
    assert asked and all(projection == {"messages": 0} for projection in asked)


def answered_from_the_inbox(db):
    """A question from home, the person's answer in the inbox, and home holding it."""
    key = connect(db)
    made = sl.open_from_home(db, key, "May I use the tunnel?", T0)["thread_id"]
    sl.post_note(db, "jack", made, "yes", T0)
    sl.claim(db, key, made, T0)
    return key, made


def test_what_home_says_back_to_an_answer_from_the_inbox_is_shown_there_until_put_away(db):
    key, made = answered_from_the_inbox(db)
    post(db, key, made, "answer", "Good, I will.")
    shown = sl.inbox(db, "jack", T0)
    assert [(row["thread_id"], row["status"], row["messages"][-1]["text"]) for row in shown] == [(made, sl.DONE, "Good, I will.")]
    assert sl.status(db, "jack", T0)["inbox"] == 1
    assert sl.cancel(db, "jack", made, T0) is True
    assert sl.inbox(db, "jack", T0) == [] and thread(db, made)["status"] == sl.DONE and sl.status(db, "jack", T0)["inbox"] == 0
    assert sl.cancel(db, "jack", made, T0) is False


def test_an_unread_reply_does_not_stop_a_new_conversation(db):
    key, made = answered_from_the_inbox(db)
    post(db, key, made, "answer", "Good, I will.")
    assert sl.open_from_home(db, key, "another thing", at(seconds=1))["thread_id"] != made
    assert [row["messages"][-1]["text"] for row in sl.inbox(db, "jack", T0)] == ["Good, I will.", "another thing"]


def test_when_sonic_answers_for_the_person_the_reply_goes_to_sonic(db):
    key = connect(db)
    made = sl.open_from_home(db, key, "May I use the tunnel?", T0)["thread_id"]
    sl.post_note(db, "jack", made, "hmm", T0)
    sl.claim(db, key, made, T0)
    post(db, key, made, "question", "Is that a yes?", to="jack")
    sl.post_sonic(db, "jack", made, sl.ANSWER, "They say yes.", T0)
    sl.claim(db, key, made, T0)
    post(db, key, made, "answer", "Good.")
    assert thread(db, made)["waiting_on"] == sl.SONIC and sl.inbox(db, "jack", T0) == []


def test_an_answered_conversation_does_not_hold_the_next_one_up(db):
    key = connect(db)
    made = talk(db)
    sl.claim(db, key, made, T0)
    post(db, key, made, "answer", "Here.")
    fresh_one = sl.open_from_home(db, key, "a question of my own", T0)["thread_id"]
    assert fresh_one != made and thread(db, made)["status"] == sl.DONE


@pytest.mark.parametrize("home_says", [("question", "sonic"), ("question", "jack")])
def test_a_conversation_that_owes_an_answer_is_not_closed_for_a_new_one(db, home_says):
    key = connect(db)
    made = talk(db)
    sl.claim(db, key, made, T0)
    post(db, key, made, home_says[0], "What do you mean?", to=home_says[1])
    refused("busy", sl.open_from_home, db, key, "another", T0)
    refused("busy", sl.open_thread, db, "jack", "talk", sl.QUESTION, "another", T0)


def test_a_question_home_puts_to_sonic_after_an_inbox_answer_still_goes_to_sonic(db):
    key, made = answered_from_the_inbox(db)
    post(db, key, made, "question", "Sonic, what did the test say?")
    assert (thread(db, made)["status"], thread(db, made)["waiting_on"]) == (sl.WAITING, sl.SONIC) and sl.inbox(db, "jack", T0) == []


def test_a_second_worker_on_the_same_key_cannot_take_answer_or_finish_the_job(db):
    made = sl.create_key(db, "jack", T0)
    one, two = sl.authenticate(db, made["key"], T0), sl.authenticate(db, made["key"], T0)
    sl.check_in(db, one, T0)
    thread_id = talk(db)
    token = sl.claim(db, one, thread_id, T0)["claim_token"]
    assert token and token not in str(sl.get_thread(db, "jack", thread_id, T0)), "only the claimer is told it"
    refused("not_claimable", sl.claim, db, two, thread_id, T0)
    refused("not_claimable", sl.claim, db, two, thread_id, T0, token="guess")
    body = {"kind": "answer", "text": "mine now", "claim_token": "guess"}
    assert sl.post_from_home(db, two, thread_id, body, T0) == {"ok": True, "kept": False}
    assert sl.finish(db, two, thread_id, T0) == {"ok": True, "kept": False}
    assert post(db, one, thread_id) == {"ok": True, "kept": True}
    assert "claim_token" not in db[sl.THREADS].docs[thread_id], "it goes with the claim"


def test_a_new_claim_gets_a_new_token_and_the_old_one_stops_working(db):
    key = connect(db)
    thread_id = talk(db)
    first = sl.claim(db, key, thread_id, T0)["claim_token"]
    lapsed = at(seconds=sl.LEASE_SECONDS + 1)
    second = sl.claim(db, key, thread_id, lapsed)["claim_token"]
    assert second != first
    refused("not_claimable", sl.claim, db, key, thread_id, lapsed, token=first)
    assert sl.post_from_home(db, key, thread_id, {"kind": "answer", "text": "late", "claim_token": first}, lapsed) == {"ok": True, "kept": False}


def test_only_the_workers_own_calls_say_it_is_there(db):
    made = sl.create_key(db, "jack", T0)
    key = sl.authenticate(db, made["key"], T0)
    assert sl.is_connected(db, "jack", T0) is False, "holding the key is not being there"
    sl.open_from_home(db, key, "sent with the say command", T0)
    assert sl.is_connected(db, "jack", T0) is False
    refused("not_claimable", sl.claim, db, key, "nothing", T0)
    assert sl.is_connected(db, "jack", T0) is True, "taking work, even work already gone, is the worker"


@pytest.mark.parametrize("wait,there", [(0, False), (0.01, True)])
def test_waiting_for_work_is_a_check_in_and_a_look_is_not(db, wait, there):
    made = sl.create_key(db, "jack")
    key = sl.authenticate(db, made["key"])
    assert asyncio.run(sl.wait_for_work(db, key, wait)) is None
    assert sl.is_connected(db, "jack") is there


def test_each_of_the_two_claim_checks_holds_on_its_own(db, monkeypatch):
    key = connect(db)
    thread_id = talk(db)
    sl.claim(db, key, thread_id, T0)
    held = db[sl.THREADS].docs[thread_id]
    assert not sl._holds(held, key, "guess") and not sl._holds(held, key, "") and sl._holds(held, key, held["claim_token"]), "the look before the save"
    real = db[sl.THREADS].find_one
    monkeypatch.setattr(db[sl.THREADS], "find_one", lambda flt, *a, **k: {**real(flt, *a, **k), "claim_token": "stale"})      # a read from before the thread was claimed again
    assert sl.post_from_home(db, key, thread_id, {"kind": "answer", "text": "late", "claim_token": "stale"}, T0) == {"ok": True, "kept": False}, "the save itself"
    assert sl.finish(db, key, thread_id, T0, token="stale") == {"ok": True, "kept": False}
    assert db[sl.THREADS].docs[thread_id]["status"] == sl.WORKING and len(db[sl.THREADS].docs[thread_id]["messages"]) == 1


# ---- what a study record notes about the worker -------------------------------------------------------------------------------------------------------

def test_what_is_noted_about_the_worker_comes_from_those_there_lately(db):
    now = datetime.now(timezone.utc)
    assert sl.peer_state(db, "jack", now) == {}
    key = sl.authenticate(db, sl.create_key(db, "jack", now)["key"])
    assert sl.peer_state(db, "jack", now) == {}                               # a key alone is no worker
    sl.check_in(db, key, now, history=True)
    assert sl.peer_state(db, "jack", now) == {"peer_history": True}
    sl.check_in(db, key, now)                                                 # a claim says neither, and changes neither
    assert sl.peer_state(db, "jack", now) == {"peer_history": True}
    sl.check_in(db, key, now, holding=True)
    assert sl.peer_state(db, "jack", now) == {"peer_history": True, "peer_holding": True}
    assert sl.peer_state(db, "jack", now + timedelta(seconds=sl.CHANNEL_AROUND_SECONDS + 1)) == {}
    sl.create_key(db, "jack", now)                                            # a new key is a new worker
    assert db[sl.KEYS].find_one({"username": "jack"})["history"] is False


def test_the_worker_can_take_back_what_it_said_and_is_offered_nothing_quiet_while_holding(db):
    now = datetime.now(timezone.utc)
    key = sl.authenticate(db, sl.create_key(db, "jack", now)["key"])
    sl.check_in(db, key, now, checkins=True, channel=True, history=True, holding=True)
    assert not sl.checkin_ready(db, "jack", now) and not sl.channel_ready(db, "jack", now)
    sl.check_in(db, sl._live_keys(db, "jack")[0], now, checkins=True, channel=True, history=False, holding=False)
    assert sl.checkin_ready(db, "jack", now) and sl.channel_ready(db, "jack", now)
    assert sl.peer_state(db, "jack", now) == {"peer_history": False}

