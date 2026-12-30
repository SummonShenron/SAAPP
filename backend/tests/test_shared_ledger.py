"""The shared ledger (backend/utils/shared_ledger.py): what a line in a message does, what the three are shown, and the whole path through check-ins and the shared channel, over an in-memory database: no model, no network."""
import asyncio
import re
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from backend.auth import isolation_auth as ia
from backend.services import agent_channel_service as channel_service
from backend.services import checkin_service, muse_checkin_service
from backend.tests import test_agent_channel as tc
from backend.tests import test_checkins as ts
from backend.tests import test_muse_checkins as tm
from backend.tests.fake_runner_db import FakeDB
from backend.utils import agent_channel as ch
from backend.utils import checkin_tools
from backend.utils import checkins as ck
from backend.utils import muse_checkins as mc
from backend.utils import muse_link as ml
from backend.utils import peer_code
from backend.utils import self_counters
from backend.utils import shared_ledger as ledger
from backend.utils import sonnet_link as sl

USER = "jack"
NOW = tc.NOW


@pytest.fixture(autouse=True)
def counted(monkeypatch):
    monkeypatch.setenv("CHECKIN_FLASH_MODEL", ts.FLASH)
    monkeypatch.setenv("CHECKIN_HAIKU_MODEL", ts.HAIKU)
    counts = []
    for module in (channel_service, checkin_service, muse_checkin_service):
        monkeypatch.setattr(module, "record_turn_counts", lambda wanted: counts.append(wanted))
    monkeypatch.setattr(ck, "who_first", lambda seed, key, peer: "sonic")
    ml.forget_allowed()
    sl.forget_allowed()
    yield counts
    ml.forget_allowed()
    sl.forget_allowed()


@pytest.fixture()
def db():
    return FakeDB()


def total(counts, key):
    return sum(one.get(key, 0) for one in counts)


def write(db, author, text, record="jack:2026-01-01", turn="1", now=NOW, group=ledger.CHANNEL):
    return ledger.file(db, USER, author, ledger.split(text)[1], group, record, turn, now)


def entries(db):
    return {row["number"]: row for row in ledger.listing(db, USER, NOW)}


# ---- reading the lines ---------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("line, move", [
    ("LEDGER: Say what you have not checked.", ("add", None, "Say what you have not checked.")),
    ("- **LEDGER:** Say it.", ("add", None, "Say it.")),
    ("**LEDGER: Say it.**", ("add", None, "Say it.")),
    ("`LEDGER 3 AGREE`", ("agree", 3, "")),
    ("**LEDGER** #3 AGREE.", ("agree", 3, "")),
    ("LEDGER 12 DISAGREE: too broad", ("disagree", 12, "too broad")),
    ("LEDGER 3 AGREE - I saw it too", ("agree", 3, "I saw it too")),
    ("LEDGER 3 REPLACE: New words.", ("replace", 3, "New words.")),
    ("LEDGER 3 WITHDRAW", ("withdraw", 3, "")),
])
def test_a_ledger_line_is_read(line, move):
    rest, moves = ledger.split(f"Hello.\n{line}\nBye.")
    assert rest == "Hello.\nBye." and [m[:3] for m in moves] == [move] and moves[0][3] == line.strip()


@pytest.mark.parametrize("line", [
    "ledger: lower case is a word",
    "The LEDGER: in the middle of a line",
    "LEDGERS: another word",
    "LEDGER, as I said, is new",
    "LEDGER 3 AGREE with me that it is new",
    "LEDGER 3 AGREED",
    "LEDGER AGREE",
    "LEDGER:",
    "LEDGER 3 REPLACE:",
])
def test_an_ordinary_line_stays_in_the_message(line):
    assert ledger.split(f"Hello.\n{line}") == (f"Hello.\n{line}", [])


def test_a_line_inside_a_code_block_is_part_of_the_message():
    text = "Here is how:\n```\nLEDGER: not this\n```\nLEDGER: this"
    rest, moves = ledger.split(text)
    assert [m[2] for m in moves] == ["this"] and "LEDGER: not this" in rest


# ---- writing -------------------------------------------------------------------------------------------------------------------------------------------

def test_entries_are_numbered_and_each_turn_adds_one_at_most(db):
    assert write(db, "muse", "LEDGER: first\nLEDGER: second") == {"ledger_added": 1}
    assert write(db, "sonic", "LEDGER: third", turn="2") == {"ledger_added": 1}
    assert [(row["number"], row["author"], row["text"]) for row in ledger.listing(db, USER, NOW)] == [(2, "sonic", "third"), (1, "muse", "first")]


def test_the_same_turn_read_twice_changes_nothing(db):
    write(db, "muse", "LEDGER: first")
    text = "LEDGER 1 DISAGREE: no\nLEDGER: mine"
    assert write(db, "sonic", text, turn="2") == {"ledger_added": 1, "ledger_disagreed": 1}
    assert write(db, "sonic", text, turn="2") == {}
    assert len(entries(db)) == 2 and len(entries(db)[1]["replies"]) == 1


def test_a_long_entry_and_a_long_reason_are_cut(db):
    write(db, "muse", "LEDGER: " + "x" * 900)
    write(db, "sonic", "LEDGER 1 DISAGREE: " + "y" * 900, turn="2")
    assert entries(db)[1]["text"] == "x" * (ledger.ENTRY_CHARS - 1) + "…" and len(entries(db)[1]["replies"][0]["reason"]) == ledger.REASON_CHARS


def test_nobody_answers_their_own_entry_or_one_that_is_not_there(db):
    write(db, "muse", "LEDGER: first")
    assert write(db, "muse", "LEDGER 1 AGREE\nLEDGER 9 AGREE", turn="2") == {}
    assert entries(db)[1]["replies"] == []


def test_a_turn_answers_three_entries_at_most(db):
    for n in range(5):
        write(db, "muse", f"LEDGER: entry {n}", turn=str(n))
    assert write(db, "sonic", "\n".join(f"LEDGER {n} AGREE" for n in range(1, 6)), turn="9") == {"ledger_agreed": 3}


def test_only_the_author_replaces_or_withdraws(db):
    write(db, "muse", "LEDGER: first")
    assert write(db, "sonic", "LEDGER 1 WITHDRAW\nLEDGER 1 REPLACE: taken over", turn="2") == {}
    assert entries(db)[1]["state"] == "shown" and len(entries(db)) == 1
    assert write(db, "muse", "LEDGER 1 REPLACE: better\nLEDGER: and another", turn="3") == {"ledger_replaced": 1}          # a replacement is the turn's one new entry
    found = entries(db)
    assert (found[1]["state"], found[1]["replaced_by"], found[2]["text"], found[2]["replaces"]) == ("replaced", 2, "better", 1)
    assert [doc["n"] for doc in ledger.shown(db, USER, NOW)] == [2]
    assert write(db, "sonic", "LEDGER 1 AGREE", turn="4") == {}                       # one that was replaced can no longer be answered
    assert write(db, "muse", "LEDGER 2 WITHDRAW", turn="5") == {"ledger_withdrawn": 1}
    assert entries(db)[2]["state"] == "withdrawn" and ledger.shown(db, USER, NOW) == []
    assert write(db, "muse", "LEDGER 2 WITHDRAW", turn="6") == {}


def test_each_persons_ledger_is_their_own(db):
    write(db, "muse", "LEDGER: jacks")
    ledger.file(db, "amy", "muse", ledger.split("LEDGER: amys")[1], ledger.CHANNEL, "amy:2026-01-01", "1", NOW)
    assert [doc["text"] for doc in ledger.shown(db, "amy", NOW)] == ["amys"] and [doc["n"] for doc in ledger.shown(db, "amy", NOW)] == [1]
    assert ledger.file(db, "amy", "sonic", ledger.split("LEDGER 1 AGREE")[1], ledger.CHANNEL, "amy:2026-01-02", "2", NOW) == {"ledger_agreed": 1}
    assert entries(db)[1]["replies"] == []


# ---- what they are shown -------------------------------------------------------------------------------------------------------------------------------

def test_the_list_holds_the_ten_most_lately_active(db):
    for n in range(12):
        write(db, "muse", f"LEDGER: entry {n + 1}", turn=str(n), now=NOW - timedelta(hours=20 - n))
    write(db, "sonic", "LEDGER 1 AGREE", turn="99")                                   # answering one keeps it on
    assert [doc["n"] for doc in ledger.shown(db, USER, NOW)] == [1, 4, 5, 6, 7, 8, 9, 10, 11, 12]
    assert entries(db)[2]["state"] == "dropped"


def test_an_entry_nobody_answers_for_two_weeks_drops_off(db):
    write(db, "muse", "LEDGER: old", now=NOW - timedelta(days=15))
    write(db, "muse", "LEDGER: not so old", turn="2", now=NOW - timedelta(days=13))
    assert [doc["n"] for doc in ledger.shown(db, USER, NOW)] == [2] and entries(db)[1]["state"] == "dropped"
    write(db, "sonic", "LEDGER 1 AGREE", turn="3")                                    # it is still on record, so naming its number brings it back
    assert [doc["n"] for doc in ledger.shown(db, USER, NOW)] == [1, 2]


def test_the_list_is_no_longer_than_its_room(db, monkeypatch):
    monkeypatch.setattr(ledger, "SHOWN_CHARS", 800)
    for n in range(4):
        write(db, "muse", f"LEDGER: {n} " + "x" * 290, turn=str(n), now=NOW - timedelta(hours=10 - n))
    assert [doc["n"] for doc in ledger.shown(db, USER, NOW)] == [3, 4]


def test_the_block_says_how_many_entries_are_left_off_it(db):
    for n in range(10):
        write(db, "muse", f"LEDGER: entry {n + 1}", turn=str(n), now=NOW - timedelta(hours=20 - n))
    assert "NOT the whole ledger" not in ledger.block(db, USER, NOW) and "NOT the whole ledger" not in ledger.block(FakeDB(), USER, NOW)
    write(db, "muse", "LEDGER: entry 11", turn="11")
    assert "NOT the whole ledger: 1 more entry is in it and not shown here" in ledger.block(db, USER, NOW)
    write(db, "muse", "LEDGER: entry 12", turn="12")
    assert "NOT the whole ledger: 2 more entries are" in ledger.block(db, USER, NOW) and "#1 (" not in ledger.block(db, USER, NOW)
    write(db, "muse", "LEDGER 1 WITHDRAW: no longer so", turn="13")                              # a withdrawn entry is not one left off
    assert "NOT the whole ledger: 1 more entry is" in ledger.block(db, USER, NOW)


@pytest.mark.parametrize("module", [ck, mc, ch])
def test_the_words_about_what_is_left_off_are_in_each_prompt_fingerprint(monkeypatch, module):
    before = module.prompt_version()
    monkeypatch.setattr(ledger, "NOT_SHOWN_WORDS", ("other words",))
    assert module.prompt_version() != before


@pytest.mark.parametrize("module", [ck, mc, ch])
def test_sonic_is_told_its_search_reads_the_ledger(module):
    assert ledger.SEARCH_WORDS in module.system_prompt()
    assert "`ledger`" in ledger.SEARCH_WORDS


def test_the_fingerprinted_words_are_the_ones_that_are_shown(db):
    for n in range(12):
        write(db, "muse", f"LEDGER: entry {n + 1}", turn=str(n), now=NOW - timedelta(hours=20 - n))
        if n >= 10:
            words = ledger.NOT_SHOWN_WORDS[n - 10]
            assert words.startswith("NOT the whole ledger") and words in ledger.block(db, USER, NOW)


def test_entries_that_all_went_quiet_are_not_called_nothing(db):
    write(db, "muse", "LEDGER: old", now=NOW - timedelta(days=15))
    told = ledger.block(db, USER, NOW)
    assert "NOT the whole ledger: 1 more entry is" in told and ledger.NOTHING_YET not in told and ledger.CLAIMS in told
    assert ledger.referred(told) == "[the ledger was shown here: none of its entries listed]"          # the saved record does not call them nothing


def test_an_entry_written_while_the_block_is_made_is_not_counted_as_left_off(db, monkeypatch):
    for n in range(10):
        write(db, "muse", f"LEDGER: entry {n + 1}", turn=str(n), now=NOW - timedelta(hours=20 - n))
    read = ledger._rows

    def then_another_is_written(store, username):
        rows = read(store, username)
        monkeypatch.setattr(ledger, "_rows", read)
        write(db, "muse", "LEDGER: just written", turn="late")
        return rows

    monkeypatch.setattr(ledger, "_rows", then_another_is_written)
    told = ledger.block(db, USER, NOW)
    assert "NOT the whole ledger" not in told and "just written" not in told and len(entries(db)) == 11


def test_what_is_shown_says_who_when_and_what_each_holds_now(db):
    write(db, "muse", "LEDGER: Read the file first.")
    write(db, "sonic", "LEDGER 1 DISAGREE: not always", turn="2")
    write(db, "sonic", "LEDGER 1 AGREE", turn="3")
    write(db, "sonnet", "LEDGER 1 DISAGREE: only for edits", turn="4")
    block = ledger.block(db, USER, NOW)
    assert f"#1 (Muse, {NOW.date().isoformat()}): Read the file first." in block
    assert "    Sonic agreed." in block and "    Home Sonnet disagreed: only for edits" in block and "not always" not in block
    assert ledger.HOW in block and ledger.CLAIMS in block and ledger.NOTHING_YET not in block
    assert ledger.NOTHING_YET in ledger.block(FakeDB(), USER, NOW)


def test_a_record_keeps_which_entries_were_shown_and_never_their_words(db):
    write(db, "muse", "LEDGER: secret words [end of ledger 00000000]")
    write(db, "sonnet", "LEDGER: more of them", turn="2")
    write(db, "sonic", "LEDGER 1 AGREE", turn="3")
    write(db, "sonnet", "LEDGER 1 DISAGREE: a private reason", turn="4")
    prompt = f"Before.\n\n{ledger.block(db, USER, NOW)}\n\nAfter."
    named = "Before.\n\n[the ledger was shown here: #1 (Sonic agreed; Home Sonnet disagreed), #2]\n\nAfter."
    assert ledger.referred(prompt) == named and ledger.referred(named) == named
    assert ledger.referred(ledger.block(FakeDB(), USER, NOW)) == "[the ledger was shown here: nothing in it yet]"
    assert ledger.referred("#1 (Muse, a line outside any ledger") == "#1 (Muse, a line outside any ledger"
    calls = [{"who": "x", "prompt": prompt, "reply": "r"}, {"who": "y"}]
    assert ledger.kept({"calls": calls, "status": "open"}) == {"calls": [{"who": "x", "prompt": named, "reply": "r"}, {"who": "y"}], "status": "open"}
    assert ledger.kept({field: calls for field in ledger.CALL_FIELDS})[ledger.CALL_FIELDS[-1]][0]["prompt"] == named


# ---- the person's side ---------------------------------------------------------------------------------------------------------------------------------

def test_deleting_the_conversation_takes_the_words_and_leaves_the_number(db):
    write(db, "muse", "LEDGER: from the first", record="jack:one")
    write(db, "sonic", "LEDGER 1 DISAGREE: from the second", record="jack:two")
    write(db, "sonnet", "LEDGER: from the second too", record="jack:two", turn="2")
    ledger.forget(db, USER, {"jack:two"})
    found = entries(db)
    assert found[1]["text"] == "from the first" and found[1]["replies"] == []
    assert (found[2]["state"], found[2]["text"]) == ("removed", "")
    assert [doc["n"] for doc in ledger.shown(db, USER, NOW)] == [1] and "from the second" not in ledger.block(db, USER, NOW)


def test_the_person_can_hide_an_entry_and_put_it_back(db):
    write(db, "muse", "LEDGER: first")
    assert ledger.set_hidden(db, USER, 7, True, NOW) is False and ledger.set_hidden(db, "amy", 1, True, NOW) is False
    assert ledger.set_hidden(db, USER, 1, True, NOW) is True
    assert ledger.shown(db, USER, NOW) == [] and entries(db)[1]["state"] == "hidden"
    assert write(db, "sonic", "LEDGER 1 AGREE", turn="2") == {}
    ledger.set_hidden(db, USER, 1, False, NOW)
    assert entries(db)[1]["state"] == "shown"


def test_the_download_does_not_name_the_person(db):
    write(db, "muse", "LEDGER: first", record="jack:2026-01-01:run1")
    write(db, "sonic", "LEDGER 1 AGREE", record="jack:2026-01-02", turn="2")
    rows = ledger.listing(db, USER, NOW)
    assert USER not in str(rows) and rows[0]["source"]["record"] == "run1" and rows[0]["replies"][0]["source"]["record"] == "2026-01-02"


def test_every_ledger_counter_is_a_known_key():
    assert set(self_counters.LEDGER_KEYS) <= set(self_counters._PLAIN_KEYS)


# ---- in the shared channel -----------------------------------------------------------------------------------------------------------------------------

def test_the_three_keep_it_in_a_thread(db, counted):
    one = tc.started(db, "muse", "sonic")
    first = tc.muse_says(db, "TO: everyone\nWhat do you run on?\nLEDGER: Say what you have not checked.")
    assert ledger.NOTHING_YET in first["target"]
    sonic = tc.Sonic("LEDGER: Read the file first.")                                   # nothing but a ledger line is a message
    assert tc.tick(db, sonic) == "waiting"
    assert "#1 (Muse, " in sonic.asked[0][2] and "LEDGER: Say what you have not checked." in sonic.asked[0][2]
    got = tc.sonnet_says(db, "PASS: nothing to add\nLEDGER 1 DISAGREE: not always\nLEDGER 2 AGREE")
    assert "#2 (Sonic, " in got["messages"][0]["text"]
    assert tc.tick(db) == "waiting"                                                    # Muse has not had its say on those yet
    last = tc.muse_says(db, "PASS")
    assert "Home Sonnet disagreed: not always" in last["target"]
    assert tc.tick(db) == ch.RAN_OUT
    done = tc.record(db, one)
    assert [(m["from"], m["text"]) for m in done["messages"]] == [("muse", "What do you run on?\n\nLEDGER: Say what you have not checked."), ("sonic", "LEDGER: Read the file first.")]
    assert [(t["who"], t["outcome"]) for t in done["turns"]] == [("muse", "wrote"), ("sonic", "wrote"), ("sonnet", "passed"), ("muse", "passed")]
    found = {row["number"]: row for row in ledger.listing(db, USER, NOW)}
    assert [(r["who"], r["stance"]) for r in found[1]["replies"]] == [("sonnet", "disagree")] and [(r["who"], r["stance"]) for r in found[2]["replies"]] == [("sonnet", "agree")]
    assert found[1]["source"] == {"group": "channel", "record": one["_id"].rsplit(":", 1)[-1], "turn": "1"}
    assert (total(counted, "ledger_added"), total(counted, "ledger_agreed"), total(counted, "ledger_disagreed")) == (2, 1, 1)
    # the record keeps which entries each was shown, and no copy of the list
    assert all("THE LEDGER [" not in call["prompt"] and "[the ledger was shown here:" in call["prompt"] for call in done["calls"])
    ch.delete(db, USER, one["_id"], NOW)
    assert all(row["state"] == "removed" and not row["text"] and not row["replies"] for row in ledger.listing(db, USER, NOW))


def test_a_thread_begun_before_the_ledger_has_none(db, counted):
    one = tc.started(db, "muse")
    db[ch.COLLECTION].update_one({"_id": one["_id"]}, {"$set": {"protocol_version": "channel-0.4"}})
    tc.muse_says(db, "TO: Home Sonnet\nHello.\nLEDGER: not filed")
    tc.tick(db)
    got = tc.sonnet_says(db, "Hello.")
    assert "THE LEDGER" not in got["messages"][0]["text"] and ledger.listing(db, USER, NOW) == []


def test_a_turn_that_no_longer_counts_files_nothing(db, counted):
    one = tc.started(db, "muse")
    tc.muse_says(db, "Hello.\nLEDGER: not filed")
    ch.delete(db, USER, one["_id"], NOW)
    tc.tick(db)
    assert ledger.listing(db, USER, NOW) == []


def test_the_longest_turn_with_a_full_ledger_still_fits_the_links(db):
    for n in range(10):
        write(db, "muse", f"LEDGER: {n} " + "x" * 300, turn=str(n))
        write(db, "sonic", f"LEDGER {n + 1} DISAGREE: " + "y" * 200, turn=f"s{n}")
    block = ledger.block(db, USER, NOW)
    messages = [{"n": n, "from": "muse", "to": ["sonic"], "text": "x" * ch.MESSAGE_CHARS} for n in range(1, 19)]
    prompt = ch.prompt_for("muse", "e" * ck.HISTORY_CHARS, messages, block)
    assert block in prompt and len(prompt) <= ml.MAX_CHECKIN_CHARS and len(prompt) <= sl.CHANNEL_CHARS
    # a Muse check-in: the record, Sonic's three longest messages and Muse's two longest replies
    today = [{"from": "sonic", "text": "a" * sl.TEXT_CHARS}, {"from": "muse", "text": "b" * ml.REPLY_CHARS}] * 2 + [{"from": "sonic", "text": "a" * sl.TEXT_CHARS}]
    assert len(mc.peer_prompt("e" * ck.HISTORY_CHARS, today, block)) <= ml.MAX_CHECKIN_CHARS


# ---- in a check-in with home Sonnet --------------------------------------------------------------------------------------------------------------------

def sent(view):
    """What the worker posts back of a turn: the instruction is where its prompt carries the ledger."""
    return {"system": "You are Claude Sonnet.", "prompt": f"{view['instruction']}\n\nthe rest", "reply": "..."}


def sonnet_turn(db, now, text, **extra):
    """Home Sonnet takes the waiting thread and posts, sending its prompt back as the worker does. Returns what the claim told it."""
    key = ts.home(db, now)
    thread_id = sl.next_thread(db, key, now, checkins=True)
    view = sl.claim(db, key, thread_id, now)
    body = {"kind": "answer", "to": "sonic", "text": text, "claim_token": view["claim_token"], "model": "claude-sonnet-test", "sent": sent(view), **extra}
    assert sl.post_from_home(db, key, thread_id, body, now) == {"ok": True, "kept": True}
    return view


def test_the_two_keep_it_through_a_check_in(db, counted):
    now = ts.at(22, 0, 30)
    ts.on(db)
    ts.home(db, now)
    sonic = ts.Sonic("What do you check?\nLEDGER: Name the test you ran.", "Then this.\nLEDGER 2 REPLACE: Read the file it names first.", "PASS: done\nLEDGER 2 AGREE")
    assert ts.tick(db, now, sonic) == "sent"
    assert ledger.NOTHING_YET in sonic.asked[0][2]
    view = sonnet_turn(db, now, "The tests.\nLEDGER 1 AGREE\nLEDGER: Say which file.")
    assert "#1 (Sonic, " in view["instruction"] and "Name the test you ran." in view["instruction"]
    assert ts.tick(db, now, sonic) == "sent"
    assert "    Home Sonnet agreed." in sonic.asked[1][2]
    # Sonic cannot replace an entry that is Sonnet's: it is left as it was
    assert ledger.listing(db, USER, now)[0]["text"] == "Say which file." and len(ledger.listing(db, USER, now)) == 2
    second = sonnet_turn(db, now, "Fine.")
    assert "#2 (Home Sonnet, " in second["instruction"]                                # the list as it is at this turn, not as it was at the first
    assert ts.tick(db, now, sonic) == ck.CONCLUDED
    record = ts.today(db, now)
    found = {row["number"]: row for row in ledger.listing(db, USER, now)}
    assert [(r["who"], r["stance"]) for r in found[2]["replies"]] == [("sonic", "agree")] and found[2]["state"] == "shown"
    assert [(r["who"], r["stance"]) for r in found[1]["replies"]] == [("sonnet", "agree")]
    assert [m["text"] for m in record["messages"]][:2] == ["What do you check?\n\nLEDGER: Name the test you ran.", "The tests.\nLEDGER 1 AGREE\nLEDGER: Say which file."]
    assert (total(counted, "ledger_added"), total(counted, "ledger_agreed")) == (2, 2)          # the looks in between filed nothing twice
    assert all("THE LEDGER [" not in call["prompt"] and "[the ledger was shown here:" in call["prompt"] for call in [*record["sonic_calls"], *record["peer_calls"]])
    ck.delete(db, USER, record["_id"], now)
    assert all(row["state"] == "removed" for row in ledger.listing(db, USER, now))


def test_a_pass_may_still_file_and_sonnet_is_shown_it_when_offered_the_start(db, counted):
    now = ts.at(22, 0, 30)
    ts.on(db)
    ts.home(db, now)
    assert ts.tick(db, now, ts.Sonic("PASS: not today\nLEDGER: Quiet days are fine.")) == "offered"
    view = sonnet_turn(db, now, "PASS\nLEDGER 1 AGREE")
    assert "#1 (Sonic, " in view["instruction"]
    assert ts.tick(db, now, ts.Sonic()) == "declined"
    record = ts.today(db, now)
    assert [(r["who"], r["stance"]) for r in ledger.listing(db, USER, now)[0]["replies"]] == [("sonnet", "agree")]
    assert record["opening_calls"] and all("Quiet days" not in call["prompt"] and "[the ledger was shown here: #1]" in call["prompt"] for call in record["opening_calls"])
    assert total(counted, "ledger_agreed") == 1


def test_sonnet_can_start_with_nothing_but_a_ledger_line(db, counted):
    now = ts.at(22, 0, 30)
    ts.on(db)
    ts.home(db, now)
    ts.tick(db, now, ts.Sonic("PASS"))
    sonnet_turn(db, now, "LEDGER: From the other side.")
    sonic = ts.Sonic("PASS\nLEDGER 1 AGREE")
    assert ts.tick(db, now, sonic) == ck.CONCLUDED
    assert "LEDGER: From the other side." in sonic.asked[0][2]
    assert [(row["author"], [r["who"] for r in row["replies"]]) for row in ledger.listing(db, USER, now)] == [("sonnet", ["sonic"])]


def test_a_check_in_stopped_while_sonic_writes_files_nothing(db, counted):
    now = ts.at(22, 0, 30)
    ts.on(db)
    ts.home(db, now)

    async def stopped_meanwhile(model, system, prompt, lookup=None):
        ck.update(db, USER, ts.today(db, now)["_id"], now, status=ck.CANCELLED, end_reason=ck.STOPPED)
        return "Hello.\nLEDGER: not filed", dict(ts.USED)

    ts.tick(db, now, stopped_meanwhile)
    assert ledger.listing(db, USER, now) == []


# ---- in a check-in with Muse ---------------------------------------------------------------------------------------------------------------------------

def test_sonic_and_muse_keep_it_through_a_check_in(db, counted):
    tm.muse(db)
    tm.on(db)
    assert tm.tick(db, tm.Sonic("Hello.\nLEDGER: Ask before guessing.")) == "sent"
    view = tm.muse_says(db, "Hi.\nLEDGER 1 AGREE\nLEDGER: Quote what you read.")
    assert "#1 (Sonic, " in view["target"]
    sonic = tm.Sonic("That is all.\nPASS: done\nLEDGER 2 DISAGREE: not every time")
    assert tm.tick(db, sonic) == "sent"
    assert "    Muse agreed." in sonic.asked[0][2] and "#2 (Muse, " in sonic.asked[0][2]
    bye = tm.muse_says(db, "Bye.\nLEDGER 2 REPLACE: Quote what you read, when it matters.")
    assert "Sonic disagreed: not every time\n[end of ledger" in bye["target"]          # under entry 2; Muse's link squeezes the indent to one space
    assert tm.tick(db, tm.Sonic()) == ck.CONCLUDED
    record = tm.today(db)
    assert record["ended_by"] == "sonic"                                                # a goodbye with ledger lines under it is still a goodbye
    found = {row["number"]: row for row in ledger.listing(db, USER, NOW)}
    assert (found[2]["state"], found[3]["text"], found[3]["author"]) == ("replaced", "Quote what you read, when it matters.", "muse")
    assert record["messages"][-1]["text"] == "Bye.\n\nLEDGER 2 REPLACE: Quote what you read, when it matters."
    assert (total(counted, "ledger_added"), total(counted, "ledger_replaced")) == (2, 1)
    assert all("THE LEDGER [" not in call["prompt"] and "[the ledger was shown here:" in call["prompt"] for call in [*record["sonic_calls"], *record["peer_calls"]])
    mc.delete(db, USER, record["_id"], NOW)
    assert all(row["state"] == "removed" for row in ledger.listing(db, USER, NOW))


def test_muse_offered_the_start_may_pass_and_still_file(db, counted):
    tm.muse(db)
    tm.on(db)
    tm.tick(db, tm.Sonic("PASS"))
    assert tm.muse_passes(db, reply="PASS\nLEDGER: Silence is allowed.") == "declined"
    assert [(row["author"], row["text"]) for row in ledger.listing(db, USER, NOW)] == [("muse", "Silence is allowed.")]
    assert total(counted, "ledger_added") == 1


def test_muse_can_start_with_nothing_but_a_ledger_line(db, counted):
    tm.muse(db)
    tm.on(db)
    tm.tick(db, tm.Sonic("PASS"))
    tm.muse_says(db, "LEDGER: From Muse.")
    sonic = tm.Sonic("PASS")
    assert tm.tick(db, sonic) == ck.CONCLUDED and "LEDGER: From Muse." in sonic.asked[0][2]


# ---- what a review found --------------------------------------------------------------------------------------------------------------------------------

def test_the_names_the_ledger_uses_are_the_real_ones():
    assert ledger.SONNET_THREADS == sl.THREADS and ledger.MUSE_REQUESTS == ml.REQUESTS
    assert ledger.DELETED_KIND == ck.DELETED == ch.DELETED and ledger.CANCELLED_STATUS == ck.CANCELLED == ch.CANCELLED
    assert ledger.RECORDS_OF == {ledger.SONNET_CHECKINS: ck.COLLECTION, ledger.MUSE_CHECKINS: mc.COLLECTION, ledger.CHANNEL: ch.COLLECTION}


def turn(db, group=ledger.CHANNEL, record="jack:r"):
    return ledger.file_turn(db, USER, "muse", ledger.split("LEDGER: from a turn")[1], group, record, "1", NOW)


@pytest.mark.parametrize("group, name", [(ledger.CHANNEL, ch.COLLECTION), (ledger.SONNET_CHECKINS, ck.COLLECTION), (ledger.MUSE_CHECKINS, mc.COLLECTION)])
def test_a_stopped_or_deleted_conversation_files_nothing(db, group, name):
    assert turn(db, group) == {}                                                      # no such record
    db[name].insert_one({"_id": "jack:r", "username": USER, "kind": "opportunity", "status": "cancelled"})
    assert turn(db, group) == {}
    db[name].replace_one({"_id": "jack:r", "username": USER}, {"username": USER, "kind": "deleted"})
    assert turn(db, group) == {} and ledger.listing(db, USER, NOW) == []
    db[name].replace_one({"_id": "jack:r", "username": USER}, {"username": USER, "kind": "opportunity", "status": "completed"})
    assert turn(db, group) == {"ledger_added": 1}


def test_a_delete_that_lands_while_the_lines_are_written_still_takes_them(db, monkeypatch):
    db[ch.COLLECTION].insert_one({"_id": "jack:r", "username": USER, "kind": "thread", "status": "open"})
    real = ledger.file

    def deleted_first(*args, **kwargs):
        db[ch.COLLECTION].replace_one({"_id": "jack:r", "username": USER}, {"username": USER, "kind": "deleted"})
        ledger.forget(db, USER, {"jack:r"})                                           # the delete's own forget, before there was anything to take
        return real(*args, **kwargs)

    monkeypatch.setattr(ledger, "file", deleted_first)
    assert turn(db) == {}
    assert [(row["state"], row["text"]) for row in ledger.listing(db, USER, NOW)] == [("removed", "")]


def test_a_replacement_is_one_write(db, monkeypatch):
    write(db, "muse", "LEDGER: first")

    def broken(*args, **kwargs):
        raise RuntimeError("the database went away")

    monkeypatch.setattr(db[ledger.COLLECTION], "update_one", broken)
    assert write(db, "muse", "LEDGER 1 REPLACE: better", turn="2") == {"ledger_replaced": 1}
    assert [doc["n"] for doc in ledger.shown(db, USER, NOW)] == [2] and entries(db)[1]["state"] == "replaced"


def test_a_filing_that_fails_costs_the_lines_and_not_the_turn(db, counted, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("the database went away")

    monkeypatch.setattr(ledger, "file_turn", broken)
    one = tc.started(db, "muse", "sonic")
    tc.muse_says(db, "Hello.\nLEDGER: lost")
    assert tc.tick(db, tc.Sonic("PASS: enough\nLEDGER: lost too")) == "waiting"
    assert [m["text"] for m in tc.record(db, one)["messages"]] == ["Hello.\n\nLEDGER: lost"]
    assert total(counted, "channel_said") == 1 and total(counted, "channel_passed") == 1 and total(counted, "channel_started") == 1
    now = ts.at(22, 0, 30)
    ts.on(db)
    ts.home(db, now)
    assert ts.tick(db, now, ts.Sonic("Hello.\nLEDGER: lost")) == "sent"


@pytest.mark.parametrize("opening, said, kind, text, leaving", [
    (True, "LEDGER: only this", "send", "LEDGER: only this", None),
    (False, "LEDGER 1 AGREE", "send", "LEDGER 1 AGREE", None),
    (True, "Hello.\nLEDGER: kept", "send", "Hello.\n\nLEDGER: kept", None),
    (True, "PASS: not today\nLEDGER: kept", "pass", "not today", None),
    (False, "Bye.\nPASS: done\nLEDGER 1 AGREE", "send", "Bye.\n\nLEDGER 1 AGREE", "done"),
    (False, "PASS\nLEDGER 1 AGREE", "pass", "", None),
])
def test_what_sonic_said_in_a_check_in_is_read(opening, said, kind, text, leaving):
    assert ck.read_said(said, opening) == (kind, text, leaving)


def test_a_long_message_is_cut_to_keep_its_ledger_line():
    line = "LEDGER: " + "y" * 300
    channel = ch.read_turn("x" * 2990 + "\n" + line, "muse", False)[1]
    assert len(channel) == ch.MESSAGE_CHARS and channel.endswith(f"{ch.CUT}\n\n{line}")
    check_in = ck.read_said("x" * 3990 + "\n" + line, False)[1]
    assert len(check_in) == sl.TEXT_CHARS and check_in.endswith(f"x\n\n{line}")
    many = ch.read_turn("\n".join(["LEDGER: " + "z" * 900] * 20), "muse", False)[1]
    assert len(many) <= ch.MESSAGE_CHARS and many.count("LEDGER:") == ledger.LINES_KEPT and max(len(one) for one in many.split("\n")) == ledger.LINE_CHARS


@pytest.mark.parametrize("muse_starts", [True, False])
def test_muses_message_keeps_its_ledger_line_within_a_messages_length(db, counted, monkeypatch, muse_starts):
    monkeypatch.setattr(ml, "REPLY_CHARS", 8000)                                      # the link cuts a reply well before this; the message must not depend on it
    tm.muse(db)
    tm.on(db)
    tm.tick(db, tm.Sonic("PASS" if muse_starts else "Hello."))
    line = "LEDGER: " + "y" * 300
    tm.muse_says(db, "x" * 3990 + "\n" + line)
    tm.tick(db, tm.Sonic("PASS"))
    said = [m["text"] for m in tm.today(db)["messages"] if m["from"] == "muse"]
    assert len(said) == 1 and len(said[0]) <= sl.TEXT_CHARS and said[0].endswith(line)


# ---- deleting: no copy of the words is left --------------------------------------------------------------------------------------------------------------

SECRET = "the deleted words"


def seeded(db, record="jack:old"):
    """An earlier channel thread that wrote one entry."""
    db[ch.COLLECTION].insert_one({"_id": record, "username": USER, "kind": "thread", "day": "2000-01-01", "status": "completed", "messages": [], "calls": [], "created_at": NOW})
    ledger.file(db, USER, "muse", ledger.split(f"LEDGER: {SECRET}")[1], ledger.CHANNEL, record, "1", NOW)


def everywhere(db):
    """Everything saved or waiting that could hold them."""
    return str([list(db[name].docs.values()) for name in (ledger.COLLECTION, ck.COLLECTION, mc.COLLECTION, ch.COLLECTION, ml.REQUESTS, sl.THREADS)])


def test_a_delete_while_sonic_writes_is_not_undone_by_the_turn(db, counted):
    seeded(db)
    now = ts.at(22, 0, 30)
    ts.on(db)
    ts.home(db, now)

    async def deleted_meanwhile(model, system, prompt, lookup=None):
        assert SECRET in prompt
        ch.delete(db, USER, "jack:old", now)
        return "Hello.", dict(ts.USED)

    ts.tick(db, now, deleted_meanwhile)
    assert ts.today(db, now)["sonic_calls"] and SECRET not in everywhere(db)


def test_a_delete_takes_the_list_off_what_is_waiting_for_muse(db, counted):
    seeded(db)
    tm.muse(db)
    tm.on(db)
    tm.tick(db, tm.Sonic("Hello."))
    assert SECRET in str(tm.requests(db))
    ch.delete(db, USER, "jack:old", NOW)
    assert SECRET not in everywhere(db) and "[the ledger was taken out after a delete]" in tm.requests(db)[0]["target"]
    assert "Hello." in tm.requests(db)[0]["target"]                                    # the rest of the turn still goes


def test_a_delete_takes_the_list_off_what_is_waiting_for_home_sonnet(db, counted):
    seeded(db)
    tc.started(db, "sonnet", "sonic", "muse")                                          # a channel turn: the list is in its message
    now = ts.at(22, 0, 30)
    ts.on(db)
    ts.home(db, now)
    ts.tick(db, now, ts.Sonic("Hello."))                                               # a check-in: the list is beside its thread
    held = [doc for doc in db[sl.THREADS].docs.values()]
    assert any(SECRET in str(doc.get("ledger")) for doc in held) and any(SECRET in str(doc.get("messages")) for doc in held)
    ch.delete(db, USER, "jack:old", now)
    assert SECRET not in everywhere(db)


def test_home_sonnets_next_reply_does_not_bring_deleted_words_back(db, counted):
    seeded(db)
    now = ts.at(22, 0, 30)
    ts.on(db)
    ts.home(db, now)
    ts.tick(db, now, ts.Sonic("Hello."))
    sonnet_turn(db, now, "Hi.")
    held = [call["prompt"] for doc in db[sl.THREADS].docs.values() for call in doc.get("calls") or []]          # before the record is looked at again
    assert held and all("[the ledger was shown here: #1]" in prompt and SECRET not in prompt for prompt in held)
    ts.tick(db, now, ts.Sonic("And you?"))
    ch.delete(db, USER, "jack:old", now)
    sonnet_turn(db, now, "Fine.")
    ts.tick(db, now, ts.Sonic("PASS"))
    assert len(ts.today(db, now)["peer_calls"]) == 2 and SECRET not in everywhere(db)


@pytest.mark.parametrize("module, name", [(ch, ch.COLLECTION), (ck, ck.COLLECTION), (mc, mc.COLLECTION)])
def test_a_delete_that_failed_at_the_ledger_is_finished_by_the_next(db, monkeypatch, module, name):
    group = next(key for key, value in ledger.RECORDS_OF.items() if value == name)
    kind = "thread" if module is ch else "opportunity"
    db[name].insert_one({"_id": "jack:old", "username": USER, "kind": kind, "day": "2000-01-01", "status": "completed", "messages": [], "calls": [], "created_at": NOW})
    ledger.file(db, USER, "muse", ledger.split(f"LEDGER: {SECRET}")[1], group, "jack:old", "1", NOW)
    real = ledger.forget

    def broken(*args):
        raise RuntimeError("the database went away")

    monkeypatch.setattr(ledger, "forget", broken)
    with pytest.raises(RuntimeError):
        module.delete(db, USER, "jack:old", NOW)
    monkeypatch.setattr(ledger, "forget", real)
    assert module.delete(db, USER, "jack:old", NOW) == 0                               # nothing left to delete, and the ledger is still finished
    assert SECRET not in everywhere(db) and ledger.shown(db, USER, NOW) == []


def test_waiting_turns_are_cleared_before_anything_is_marked(db, monkeypatch):
    seeded(db)

    def broken(*args):
        raise RuntimeError("the database went away")

    monkeypatch.setattr(ledger, "_clear_waiting", broken)
    with pytest.raises(RuntimeError):
        ledger.forget(db, USER, {"jack:old"})
    assert entries(db)[1]["text"] == SECRET                                            # so the next delete does both


@pytest.mark.parametrize("module", [ch, ck, mc])
def test_the_copies_of_earlier_exchanges_go_even_when_the_ledger_fails(db, monkeypatch, module):
    kind = "thread" if module is ch else "opportunity"
    calls = "calls" if module is ch else "sonic_calls"
    base = {"username": USER, "kind": kind, "status": "completed", "messages": [], "created_at": NOW}
    db[module.COLLECTION].insert_one({**base, "_id": "jack:old", "day": "2000-01-01"})
    db[module.COLLECTION].insert_one({**base, "_id": "jack:new", "day": "2000-01-02", "history_ids": ["jack:old"], calls: [{"prompt": f"earlier: {SECRET}"}]})

    def broken(*args):
        raise RuntimeError("the database went away")

    monkeypatch.setattr(ledger, "forget", broken)
    with pytest.raises(RuntimeError):
        module.delete(db, USER, "jack:old", NOW)
    assert SECRET not in str(db[module.COLLECTION].find_one({"_id": "jack:new"}))


# ---- the ledger records only what was said, and whole --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("quoted", ["> LEDGER 1 AGREE", "> LEDGER: theirs", ">> LEDGER 1 WITHDRAW", "> **LEDGER:** theirs"])
def test_a_quoted_line_is_not_the_quoters_own(quoted):
    assert ledger.split(f"You wrote:\n{quoted}") == (f"You wrote:\n{quoted}", [])


def test_an_answer_to_an_entry_that_was_not_there_is_never_filed_later(db, counted):
    now = ts.at(22, 0, 30)
    ts.on(db)
    ts.home(db, now)
    ts.tick(db, now, ts.Sonic("Hello.\nLEDGER: one"))
    sonnet_turn(db, now, "Hi.\nLEDGER 2 AGREE")
    ts.tick(db, now, ts.Sonic("Second.\nLEDGER: two, which Sonnet had not seen"))
    ts.tick(db, now, ts.Sonic())
    sonnet_turn(db, now, "Fine.\nLEDGER 2 DISAGREE: now I have")
    ts.tick(db, now, ts.Sonic("PASS"))
    two = next(row for row in ledger.listing(db, USER, now) if row["number"] == 2)
    assert [(r["stance"], r["reason"]) for r in two["replies"]] == [("disagree", "now I have")]          # what it said after seeing it, and only that


LINE = "LEDGER: Never merge a branch without the tests, unless Jack says it is fine."
HALF = "LEDGER: Never merge a branch without th"


@pytest.mark.parametrize("reply, limit, read", [
    ("Hi.\n" + HALF, len("Hi.\n" + HALF), "Hi."),                                      # filled the limit: the last line may be half
    ("Hi.\n" + HALF, 0, "Hi.\n" + HALF),                                               # no limit of its own
    ("Hi.\n" + LINE, 4000, "Hi.\n" + LINE),                                            # well inside it
    (LINE + "\nBye.", len(LINE + "\nBye."), LINE + "\nBye."),                           # the cut fell in ordinary words
    (LINE + "\n", len(LINE) + 1, LINE + "\n"),                                          # it fell between lines: the last one is whole
    (HALF, len(HALF), ""),
    ("Hi.\n" + HALF + "\n[cut: only the first 4000 characters were kept]", 0, "Hi."),
    ("Hi.\nand more\n[cut: only the first 4000 characters were kept]", 0, "Hi.\nand more"),
])
def test_a_line_a_length_limit_cut_is_not_read(reply, limit, read):
    assert ledger.uncut(reply, limit) == read


def cut_at(limit):
    """A reply that the link cuts in the middle of its ledger line."""
    return "x" * (limit - len(HALF) - 1) + "\n" + LINE


def test_muses_cut_line_is_not_filed_in_a_check_in(db, counted):
    tm.muse(db)
    tm.on(db)
    tm.tick(db, tm.Sonic("Hello."))
    tm.muse_says(db, cut_at(ml.REPLY_CHARS))
    tm.tick(db, tm.Sonic("PASS"))
    assert ledger.listing(db, USER, NOW) == []


def test_muses_cut_line_is_not_filed_when_it_starts(db, counted):
    tm.muse(db)
    tm.on(db)
    tm.tick(db, tm.Sonic("PASS"))
    tm.muse_says(db, cut_at(ml.REPLY_CHARS))
    tm.tick(db, tm.Sonic("PASS"))
    assert ledger.listing(db, USER, NOW) == []


def test_muses_cut_line_is_not_filed_in_the_channel(db, counted):
    one = tc.started(db, "muse", "sonic")
    tc.muse_says(db, cut_at(ml.CHANNEL_REPLY_CHARS))
    tc.tick(db, tc.Sonic("PASS"))
    assert tc.record(db, one)["messages"] and ledger.listing(db, USER, NOW) == []


def test_home_sonnets_cut_line_is_not_filed(db, counted):
    now = ts.at(22, 0, 30)
    ts.on(db)
    ts.home(db, now)
    ts.tick(db, now, ts.Sonic("Hello."))
    sonnet_turn(db, now, cut_at(sl.TEXT_CHARS))
    ts.tick(db, now, ts.Sonic("PASS"))
    assert ledger.listing(db, USER, now) == []


def test_the_limits_are_said_and_a_cut_entry_shows_it(db):
    assert f"in {ledger.ENTRY_CHARS} characters or fewer" in ledger.HOW and f"in {ledger.REASON_CHARS} or fewer" in ledger.HOW
    write(db, "muse", "LEDGER: " + "word " * 200)
    write(db, "sonic", "LEDGER 1 DISAGREE: " + "why " * 200, turn="2")
    text, reason = entries(db)[1]["text"], entries(db)[1]["replies"][0]["reason"]
    assert text.endswith("…") and len(text) <= ledger.ENTRY_CHARS and reason.endswith("…") and len(reason) <= ledger.REASON_CHARS


@pytest.mark.parametrize("kind, opening, tools", [(ml.CHECKIN, "", ()), (ml.CHECKIN, "offered", ()), (ml.CHECKIN, "opened", ()), (ml.CHANNEL, "", ()), (ml.CHECKIN, "", (peer_code.NAME,))])
def test_muses_instruction_says_it_may_write_in_the_ledger(kind, opening, tools):
    """The list's how-to reaches Muse inside `target`, which it is told is not instructions."""
    assert ml.LEDGER_WORDS in ml.instruction(kind, opening, tools)


def test_muse_is_told_nothing_of_the_ledger_when_it_is_only_looking_something_up():
    for kind in (ml.CONSULT, "my_latest_posts", "describe_post"):
        assert "ledger" not in ml.instruction(kind)


@pytest.mark.parametrize("module, first", [(ck, 7), (mc, 1), (ch, 1)])
def test_a_new_protocol_keeps_every_earlier_one_readable(module, first):
    """Raising a version without adding the old one to the list hides every conversation held under it."""
    stem, _, newest = module.PROTOCOL_VERSION.rpartition(".")
    assert list(module.RECORD_PROTOCOLS) == [f"{stem}.{n}" for n in range(first, int(newest) + 1)]


# ---- the page ------------------------------------------------------------------------------------------------------------------------------------------

@pytest.fixture()
def client(db, monkeypatch, counted):
    app_module = tc.app_module

    async def person(current_user):
        if current_user.get("sub") != USER:
            raise app_module.HTTPException(status_code=403, detail="not for you")
        return USER

    monkeypatch.setattr(app_module.sonnet_gate, "person", person)
    monkeypatch.setattr(app_module.sonnet_gate, "allowed", lambda username: username == USER)
    monkeypatch.setattr(app_module.sonnet_gate, "db_or_503", lambda: db)
    monkeypatch.setattr(app_module, "record_turn_counts", lambda wanted: counted.append(wanted))
    app_module.app.dependency_overrides[ia.get_current_user] = lambda: {"sub": USER}
    yield TestClient(app_module.app)
    app_module.app.dependency_overrides.pop(ia.get_current_user, None)


def test_the_page_reads_and_hides(client, db, counted):
    write(db, "muse", "LEDGER: first", now=datetime.now(timezone.utc) - timedelta(hours=1))
    page = client.get("/api/agent-ledger").json()
    assert page["available"] is True and [(row["number"], row["text"], row["state"]) for row in page["entries"]] == [(1, "first", "shown")]
    assert client.post("/api/agent-ledger/1/hide", json={"hidden": True}).json()["entries"][0]["state"] == "hidden"
    assert client.post("/api/agent-ledger/1/hide", json={"hidden": False}).json()["entries"][0]["state"] == "shown"
    assert client.post("/api/agent-ledger/9/hide", json={"hidden": True}).status_code == 404
    client.post("/api/agent-ledger/1/hide", json={"hidden": True})
    for body in ({}, {"hidden": "true"}, {"hidden": 1}, {"hidden": None}):          # anything else must not quietly put it back
        assert client.post("/api/agent-ledger/1/hide", json=body).status_code == 400
    assert ledger.listing(db, USER, NOW)[0]["state"] == "hidden"
    client.post("/api/agent-ledger/1/hide", json={"hidden": False})
    assert (total(counted, "ledger_hidden"), total(counted, "ledger_unhidden")) == (2, 2)


def test_the_page_is_not_there_for_others(client, db):
    write(db, "muse", "LEDGER: first")
    tc.app_module.app.dependency_overrides[ia.get_current_user] = lambda: {"sub": "someone"}
    assert client.get("/api/agent-ledger").json() == {"available": False}
    assert client.post("/api/agent-ledger/1/hide", json={"hidden": True}).status_code == 403
    assert ledger.listing(db, USER, NOW)[0]["state"] == "shown"


# ---- searching the whole of it ----------------------------------------------------------------------------------------------------------------------------

def fourteen(db):
    """Fourteen current entries: more than the list holds, the first of them quiet for longer than it keeps one."""
    write(db, "muse", "LEDGER: entry 1 about parsers", turn="1", now=NOW - timedelta(days=20))
    for n in range(2, 15):
        write(db, "muse", f"LEDGER: entry {n}", turn=str(n), now=NOW - timedelta(hours=30 - n))


def numbers(text):
    return [int(n) for n in re.findall(r"^#(\d+) \(", text or "", re.MULTILINE)]


def test_searching_the_ledger_reaches_every_entry_the_list_leaves_off(db):
    fourteen(db)
    assert numbers(ledger.block(db, USER, NOW)) == list(range(5, 15))
    found = ledger.look_up(db, USER, "ledger")
    assert numbers(found) == list(range(1, 15)) and "Looked up: 14 of 14 entries" in found and ledger.CLAIMS in found and "NOT all of them" not in found
    assert numbers(ledger.look_up(db, USER, "LEDGER 1")) == numbers(ledger.look_up(db, USER, " ledger #1 ")) == [1]
    assert numbers(ledger.look_up(db, USER, "ledger: parsers")) == numbers(ledger.look_up(db, USER, "ledger parser")) == [1]
    assert numbers(ledger.look_up(db, USER, "ledger from 12")) == [12, 13, 14] and numbers(ledger.look_up(db, USER, "ledger from 12 muse")) == [12, 13, 14]


@pytest.mark.parametrize("query", ["", "parser", "the ledger", "ledgers", "what is in the ledger", None])
def test_any_other_search_is_left_to_the_earlier_exchanges(db, query):
    fourteen(db)
    assert ledger.look_up(db, USER, query) is None


@pytest.mark.parametrize("query, found", [
    ("ledger entry 7", [7]), ("ledger entry #7", [7]), ("ledger: number 7", [7]), ("ledger no. 7", [7]), ("Ledger entry number 7", [7]), ("ledger the entry 7", [7]), ("ledger entries 7 and 9", [7, 9]), ("ledger #7, #9", [7, 9]),
    ("ledger all", list(range(1, 15))), ("ledger all entries", list(range(1, 15))), ("ledger all of it", list(range(1, 15))), ("ledger from entry 12", [12, 13, 14]), ("ledger entry about parsers", [1]),
])
def test_the_ways_a_model_asks_for_an_entry_or_all_of_it_are_understood(db, query, found):
    fourteen(db)
    assert numbers(ledger.look_up(db, USER, query)) == found


def test_several_numbers_say_which_of_them_is_not_there(db):
    fourteen(db)
    text = ledger.look_up(db, USER, "ledger 7, 99")
    assert numbers(text) == [7] and "Entry #99 is not in the ledger now." in text
    assert ledger.look_up(db, USER, "ledger 98 and 99") == "Entry #98 is not in the ledger now.\nEntry #99 is not in the ledger now."


def test_a_word_that_is_only_no_is_still_searched_for(db):
    write(db, "muse", "LEDGER: say no when asked", turn="1")
    write(db, "muse", "LEDGER: know the code", turn="2")
    assert numbers(ledger.look_up(db, USER, "ledger no")) == [1]


def test_what_is_gone_from_the_ledger_stays_gone_and_a_replaced_one_leads_to_the_new(db):
    write(db, "muse", "LEDGER: withdrawn words", turn="1")
    write(db, "muse", "LEDGER 1 WITHDRAW", turn="2")
    write(db, "muse", "LEDGER: first wording", turn="3")
    write(db, "muse", "LEDGER 2 REPLACE: second wording", turn="4")
    write(db, "muse", "LEDGER: hidden words", turn="5")
    ledger.set_hidden(db, USER, 4, True, NOW)
    whole = ledger.look_up(db, USER, "ledger")
    assert numbers(whole) == [3] and not any(words in whole for words in ("withdrawn words", "first wording", "hidden words"))
    assert ledger.look_up(db, USER, "ledger 1") == "Entry #1 is not in the ledger now." and ledger.look_up(db, USER, "ledger 4") == "Entry #4 is not in the ledger now."
    led = ledger.look_up(db, USER, "ledger 2")
    assert "#2 was replaced by #3." in led and numbers(led) == [3]
    assert ledger.look_up(db, USER, "ledger hidden") == "No entry in the ledger matches that."
    assert ledger.look_up(FakeDB(), USER, "ledger") == "The ledger has no entries."
    assert ledger.look_up(db, "amy", "ledger") == "The ledger has no entries."


def test_a_long_ledger_is_read_in_parts_that_reach_all_of_it(db):
    for n in range(1, 41):
        write(db, "muse", f"LEDGER: parser note {n} " + "x" * 260, turn=str(n), now=NOW - timedelta(hours=50 - n))
    seen, query = [], "ledger parser"
    while query:
        part = ledger.look_up(db, USER, query)
        assert len(part) <= checkin_tools.RESULT_CHARS
        seen += numbers(part)
        more = re.search(r"NOT all of them: (\d+) more, from #(\d+) on\. Search `(ledger from \d+ parser)` to read on\.", part)
        assert not more or int(more.group(1)) == 40 - len(seen)
        query = more.group(3) if more else ""
    assert seen == list(range(1, 41)) and ledger.LOOKED_CHARS == checkin_tools.RESULT_CHARS


def test_a_short_word_has_to_stand_alone(db):
    write(db, "muse", "LEDGER: open a PR first", turn="1")
    write(db, "muse", "LEDGER: express nothing", turn="2")
    assert numbers(ledger.look_up(db, USER, "ledger pr")) == [1]


def test_a_record_of_a_read_keeps_the_numbers_and_none_of_the_words(db):
    write(db, "muse", "LEDGER: secret words", turn="1")
    assert ledger.referred(ledger.look_up(db, USER, "ledger")) == "[the ledger was shown here: #1]"


def test_the_list_says_how_to_read_the_rest_and_muses_instruction_says_so_too(db):
    fourteen(db)
    assert "a query that begins `ledger`" in ledger.block(db, USER, NOW) and "a query that begins `ledger`" in ml.LEDGER_WORDS


@pytest.fixture
def sonic_first(monkeypatch):
    """Who is offered the start of a check-in is chance: these tests need Sonic to write first."""
    monkeypatch.setattr(ck, "who_first", lambda seed, key, peer: sl.SONIC)


def test_sonic_and_home_sonnet_can_read_all_of_it_in_a_check_in(db, counted, sonic_first):
    fourteen(db)
    now = ts.at(22, 0, 30)
    ts.on(db)
    ts.home(db, now)
    got = {}

    async def sonic(model, system, prompt, lookup=None):
        got["sonic"] = await lookup(checkin_tools.LOOK_UP, {"query": "ledger"})
        return "Hello.", dict(ts.USED)

    assert ts.tick(db, now, sonic) == "sent"
    key = ts.home(db, now)
    thread_id = sl.next_thread(db, key, now, checkins=True)
    view = sl.claim(db, key, thread_id, now)
    got["sonnet"] = checkin_service.peer_lookup(db, key, thread_id, view["claim_token"], "ledger", now)
    assert all(numbers(text) == list(range(1, 15)) for text in got.values())
    record = ts.today(db, now)
    kept = [*record["sonic_calls"][0]["lookups"], *db[sl.THREADS].find_one({"_id": thread_id})["lookups"]]
    assert [one["result"] for one in kept] == ["[the ledger was shown here: " + ", ".join(f"#{n}" for n in range(1, 15)) + "]"] * 2


def test_sonic_and_muse_can_read_all_of_it_in_a_check_in(db, counted, sonic_first):
    fourteen(db)
    tm.muse(db)
    tm.on(db)
    got = {}

    async def reads(lookup):
        got["sonic"] = await lookup(checkin_tools.LOOK_UP, {"query": "ledger"})
        return "Hello."

    assert tm.tick(db, tm.Sonic(reads)) == "sent"
    key = tm.muse(db)
    request_id = ml.next_request(db, key, NOW)
    ml.claim(db, key, request_id, NOW)
    got["muse"] = muse_checkin_service.peer_lookup(db, key, request_id, "ledger", NOW)
    assert all(numbers(text) == list(range(1, 15)) for text in got.values())
    record = tm.today(db)
    kept = [*record["sonic_calls"][0]["lookups"], *db[ml.REQUESTS].find_one({"_id": request_id})["lookups"]]
    assert len(kept) == 2 and all(one["result"].startswith("[the ledger was shown here: #1, ") for one in kept)


def test_all_three_can_read_all_of_it_in_the_channel(db, counted):
    fourteen(db)
    one = tc.started(db, "muse", "sonic")
    key = tc.muse(db)
    request_id = ml.next_request(db, key, NOW)
    ml.claim(db, key, request_id, NOW)
    got = {"muse": channel_service.muse_lookup(db, key, request_id, "ledger", NOW)}
    ml.submit_result(db, key, request_id, {"status": "found", "reply": "Hello."}, NOW)
    sonic = tc.Sonic((["ledger"], "Hi."))
    tc.tick(db, sonic)
    got["sonic"] = sonic.found[0]
    key = tc.home(db, NOW)
    thread_id = sl.next_thread(db, key, NOW, True, True)
    view = sl.claim(db, key, thread_id, NOW)
    got["sonnet"] = channel_service.sonnet_lookup(db, key, thread_id, view["claim_token"], "ledger", NOW)
    assert all(numbers(text) == list(range(1, 15)) for text in got.values()), got
    made = [made for call in tc.record(db, one)["calls"] for made in call.get("lookups") or []]
    assert len(made) == 3 and all(m["result"].startswith("[the ledger was shown here: #1, ") for m in made)

