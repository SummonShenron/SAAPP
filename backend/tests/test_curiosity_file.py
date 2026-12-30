"""Sonic's curiosity.md (backend/utils/curiosity_file.py): what a line does, what Sonic is shown where the others are, and the whole path through check-ins and the shared channel, over an in-memory database:
no model, no network."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from backend.auth import isolation_auth as ia
from backend.services import agent_channel_service as channel_service
from backend.services import checkin_service, muse_checkin_service
from backend.tests import test_agent_channel as tc
from backend.tests import test_checkins as ts
from backend.tests import test_muse_checkins as tm
from backend.tests import test_shared_ledger as tl
from backend.tests.fake_runner_db import FakeDB
from backend.utils import agent_channel as ch
from backend.utils import checkins as ck
from backend.utils import curiosity_file as cf
from backend.utils import muse_checkins as mc
from backend.utils import muse_link as ml
from backend.utils import self_counters
from backend.utils import shared_ledger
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


def note(db, text, group=cf.CHANNEL, record="jack:2026-01-01", turn="1", now=NOW):
    return cf.file(db, USER, cf.split(text)[1], group, record, turn, now)


def lines(db, now=NOW):
    return {row["number"]: row for row in cf.listing(db, USER, now)["lines"]}


def numbers(db, now=NOW):
    return [doc["n"] for doc in cf.shown(db, USER, now)]


def stored(db):
    """Every word kept anywhere in the database."""
    return repr({name: list(collection.find({})) for name, collection in db.collections.items()})


# ---- reading the lines ---------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("line, move", [
    ("CURIOUS: What does Muse keep overnight?", ("add", None, "What does Muse keep overnight?")),
    ("- **CURIOUS:** Why?", ("add", None, "Why?")),
    ("**CURIOUS: Why?**", ("add", None, "Why?")),
    ("CURIOUS 3 ANSWERED: a file, says Muse", ("answer", 3, "a file, says Muse")),
    ("**CURIOUS** #3 ANSWERED - a file", ("answer", 3, "a file")),
    ("CURIOUS 12 DROP", ("drop", 12, "")),
    ("`CURIOUS 12 DROP`", ("drop", 12, "")),
])
def test_a_curiosity_line_is_read(line, move):
    rest, moves = cf.split(f"Hello.\n{line}\nBye.")
    assert rest == "Hello.\nBye." and moves == [move]


@pytest.mark.parametrize("line", [
    "> CURIOUS: theirs, quoted", "curious: lower case", "I am CURIOUS: mid line", "CURIOUSLY: not the word", "CURIOUS about that.", "CURIOUS:", "CURIOUS 3 ANSWERED", "CURIOUS 3 DROP by later",
    "CURIOUS 3 ANSWERED with that said, no",
])
def test_an_ordinary_line_stays_in_the_message(line):
    assert cf.split(line) == (line, [])


def test_a_line_inside_a_code_block_is_part_of_the_message():
    text = "```\nCURIOUS: not mine\n```"
    assert cf.split(text) == (text, [])


def test_a_reply_that_was_only_notes_passed():
    assert cf.aside("CURIOUS: why?")[0] == "PASS"
    assert cf.aside("Hi.\nCURIOUS: why?")[0] == "Hi."
    assert cf.aside("") == ("", [])


# ---- the store -----------------------------------------------------------------------------------------------------------------------------------------

def test_lines_are_numbered_and_each_turn_adds_one_at_most(db):
    assert note(db, "CURIOUS: first?\nCURIOUS: second?") == {"curiosity_file_added": 1}
    assert note(db, "CURIOUS: again?") == {}                                             # the same turn read twice
    assert note(db, "CURIOUS: third?", turn="2") == {"curiosity_file_added": 1}
    assert {n: row["text"] for n, row in lines(db).items()} == {1: "first?", 2: "third?"}
    assert lines(db)[1]["origin"] == "channel" and lines(db)[1]["at"] == NOW.isoformat()


def test_an_open_question_is_not_noted_twice(db):
    note(db, "CURIOUS: Why?")
    assert note(db, "CURIOUS: why?", turn="2") == {}
    note(db, "CURIOUS 1 DROP", turn="3")
    assert note(db, "CURIOUS: why?", turn="4") == {"curiosity_file_added": 1}            # once it was let go, it may be wondered about again


def test_a_long_question_is_cut(db):
    note(db, "CURIOUS: " + "x" * 500)
    assert len(lines(db)[1]["text"]) == cf.TEXT_CHARS


def test_an_answer_closes_the_line_and_says_where_it_came(db):
    note(db, "CURIOUS: why?")
    assert note(db, "CURIOUS 1 ANSWERED: because, says Muse", group=cf.MUSE_CHECKINS, turn="2") == {"curiosity_file_answered": 1}
    row = lines(db)[1]
    assert (row["status"], row["answer"], row["answered_in"], row["origin"]) == ("answered", "because, says Muse", "muse_checkins", "channel")
    assert note(db, "CURIOUS 1 ANSWERED: other\nCURIOUS 1 DROP\nCURIOUS 9 DROP", turn="3") == {} and lines(db)[1]["answer"] == "because, says Muse"


def test_a_line_may_be_let_go(db):
    note(db, "CURIOUS: why?")
    assert note(db, "CURIOUS 1 DROP", turn="2") == {"curiosity_file_dropped": 1} and lines(db)[1]["status"] == "dropped" and numbers(db) == []


@pytest.mark.parametrize("origin, chosen, setting, may", [
    ("channel", None, False, True), ("sonnet_checkins", None, False, True), ("muse_checkins", None, False, True),
    ("chat", None, False, False), ("chat", None, True, True), ("chat", True, False, True), ("chat", False, True, False), ("channel", False, True, False),
])
def test_who_a_line_may_be_raised_with(origin, chosen, setting, may):
    assert cf.may_share({"origin": origin, "share": chosen}, setting) is may


def test_a_chat_line_is_not_shown_answered_or_dropped_until_they_say(db):
    note(db, "CURIOUS: private?", group=cf.CHAT)
    assert numbers(db) == [] and "private?" not in cf.block(db, USER, NOW) and lines(db)[1]["shared"] is False
    assert note(db, "CURIOUS 1 ANSWERED: guessed\nCURIOUS 1 DROP", turn="2") == {}
    assert cf.change(db, USER, 1, share=True, now=NOW) and numbers(db) == [1] and lines(db)[1]["chosen"] is True
    cf.change(db, USER, 1, share=False, now=NOW)
    cf.set_share_chat(db, USER, True)
    assert numbers(db) == [] and cf.listing(db, USER, NOW)["share_chat"] is True          # their own switch wins over the setting


def test_the_setting_opens_chat_lines_without_a_switch_of_their_own(db):
    note(db, "CURIOUS: private?", group=cf.CHAT)
    cf.set_share_chat(db, USER, True)
    assert numbers(db) == [1] and lines(db)[1]["chosen"] is False
    cf.set_share_chat(db, USER, False)
    assert numbers(db) == [] and cf.share_chat(db, "someone else") is False


def test_sonic_is_shown_the_five_most_lately_touched_open_lines(db):
    for n in range(7):
        note(db, f"CURIOUS: q{n}?", turn=str(n), now=NOW - timedelta(hours=10 - n))
    assert numbers(db) == [3, 4, 5, 6, 7]
    cf.change(db, USER, 1, text="q0, sharper?", now=NOW)
    assert numbers(db) == [1, 4, 5, 6, 7]
    shown = cf.block(db, USER, NOW)
    assert "#1 (noted " in shown and "in the shared channel): q0, sharper?" in shown and "q1?" not in shown and cf.listed(shown) == 5


def test_holding_a_line_back_does_not_count_as_touching_it(db):
    note(db, "CURIOUS: old?", now=NOW - timedelta(days=20))
    assert numbers(db) == [] and lines(db)[1]["status"] == "stale"
    cf.change(db, USER, 1, share=False, now=NOW)
    assert lines(db)[1]["status"] == "stale"
    cf.change(db, USER, 1, share=True, now=NOW)
    assert numbers(db) == [1] and lines(db)[1]["status"] == "open"


def test_an_empty_list_says_so_and_lists_nothing(db):
    shown = cf.block(db, USER, NOW)
    assert cf.NOTHING_YET in shown and cf.listed(shown) == 0 and cf.HOW in shown


def answered(db, question, answer, turn, group=cf.CHANNEL, origin=cf.CHANNEL, when=NOW):
    """A line noted in `origin` and answered in `group`."""
    note(db, f"CURIOUS: {question}", group=origin, turn=f"{turn}a", now=when)
    number = max(lines(db, when))
    note(db, f"CURIOUS {number} ANSWERED: {answer}", group=group, turn=f"{turn}b", now=when)
    return number


def test_the_latest_answers_are_read_back_so_a_question_leads_somewhere(db):
    for n in range(4):
        answered(db, f"q{n}?", f"a{n}", str(n), when=NOW - timedelta(days=4 - n))
    answered(db, "long ago?", "an old answer", "old", when=NOW - timedelta(days=cf.LEARNED_DAYS + 1))
    shown = cf.block(db, USER, NOW)
    assert cf.NOTHING_YET in shown and f"{cf.LEARNED_HOW}\n#4 (answered " in shown and "in the shared channel): q3? Learned: a3" in shown
    assert "a2" in shown and "a1" in shown and "q0?" not in shown and "long ago?" not in shown          # the latest three, newest first
    assert shown.index("Learned: a3") < shown.index("Learned: a2") < shown.index("Learned: a1") < shown.index("[end of curiosity")
    assert cf.LEARNED_HOW not in cf.block(FakeDB(), USER, NOW)
    assert cf.referred(shown) == "[curiosity.md was shown here: #4, #3, #2]", "a saved prompt keeps no answer"


def test_an_answer_given_in_a_chat_or_on_a_line_held_back_is_never_read_back_to_the_others(db):
    answered(db, "asked in the channel?", "what they told me in chat", "1", group=cf.CHAT)
    cf.set_share_chat(db, USER, True)          # a peer can only answer a chat question while it may be raised with them
    answered(db, "a chat question?", "Muse said so", "2", group=cf.MUSE_CHECKINS, origin=cf.CHAT)
    cf.set_share_chat(db, USER, False)
    held = answered(db, "held back?", "quietly", "3")
    cf.change(db, USER, held, share=False, now=NOW)
    assert cf.learned(db, USER, NOW) == [] and "told me" not in cf.block(db, USER, NOW) and "quietly" not in cf.block(db, USER, NOW)
    assert [doc["n"] for doc in cf.learned(db, USER, NOW, own_chat=True)] == [3, 2, 1]
    cf.set_share_chat(db, USER, True)          # the chat question may now be raised there, so what a peer answered may be read back; the chat answer still may not
    assert [doc["n"] for doc in cf.learned(db, USER, NOW)] == [2]


def test_an_old_answer_or_one_whose_words_were_deleted_is_not_read_back(db):
    answered(db, "long ago?", "an old answer", "old", when=NOW - timedelta(days=cf.LEARNED_DAYS + 1))
    assert cf.learned(db, USER, NOW) == [] and cf.LEARNED_HOW not in cf.block(db, USER, NOW)
    answered(db, "asked here?", "said in one chat", "1", group=cf.CHAT)
    assert [doc["n"] for doc in cf.learned(db, USER, NOW, own_chat=True)] == [2]
    cf.forget_chats(db, USER)          # the answer's words go; the line stays answered
    assert cf.learned(db, USER, NOW, own_chat=True) == [] and lines(db)[2]["status"] == "answered"


def test_an_answered_line_keeps_its_words_so_the_answer_stays_with_its_question(db):
    answered(db, "why is the tide high?", "the moon", "1")
    assert cf.change(db, USER, 1, text="what is a cyclone?", now=NOW) is True
    assert lines(db)[1]["text"] == "why is the tide high?" and "Learned: the moon" in cf.block(db, USER, NOW)
    cf.change(db, USER, 1, share=False, now=NOW)          # the switch still works on it
    assert lines(db)[1]["shared"] is False


def test_each_persons_list_is_their_own(db):
    note(db, "CURIOUS: mine?")
    cf.file(db, "someone", cf.split("CURIOUS: theirs?")[1], cf.CHANNEL, "someone:r", "1", NOW)
    assert [row["text"] for row in cf.listing(db, "someone", NOW)["lines"]] == ["theirs?"] and [row["text"] for row in lines(db).values()] == ["mine?"]
    assert cf.remove(db, "someone", 2) is False and cf.change(db, "someone", 2, share=False) is False


# ---- what a record keeps, and what a delete takes ------------------------------------------------------------------------------------------------------

def test_a_record_keeps_which_lines_were_shown_and_never_their_words(db):
    note(db, "CURIOUS: a secret word?")
    note(db, "CURIOUS: another one?", turn="2")
    shown = cf.block(db, USER, NOW)
    kept = cf.kept({"sonic_calls": [{"who": "sonic", "prompt": f"before\n\n{shown}\n\nafter", "reply": "Hi.\nCURIOUS 1 DROP\nCURIOUS: a third?"}],
                    "calls": [{"who": "muse", "reply": "CURIOUS: theirs stays"}], "status": "open"})
    call = kept["sonic_calls"][0]
    assert call["prompt"] == "before\n\n[curiosity.md was shown here: #1, #2]\n\nafter"
    assert call["reply"] == f"Hi.\n{cf.WRITTEN_AS}\n{cf.WRITTEN_AS}"
    assert kept["calls"][0]["reply"] == "CURIOUS: theirs stays" and kept["status"] == "open" and "peer_calls" not in kept
    assert cf.referred(cf.block(FakeDB(), USER, NOW)) == "[curiosity.md was shown here: nothing on it]"


def test_a_deleted_line_loses_its_words_and_keeps_its_number(db):
    note(db, "CURIOUS: a secret word?")
    note(db, "CURIOUS 1 ANSWERED: a secret answer", turn="2")
    assert cf.remove(db, USER, 1) is True and cf.remove(db, USER, 1) is False
    assert lines(db) == {} and "a secret" not in stored(db) and cf.change(db, USER, 1, text="back?") is False
    note(db, "CURIOUS: next?", turn="3")
    assert list(lines(db)) == [2]


def record(db, collection, record_id, **fields):
    db[collection].insert_one({"_id": record_id, "username": USER, **fields})


def test_deleting_a_conversation_takes_its_questions_and_its_answers(db):
    note(db, "CURIOUS: from the first?", record="jack:first")
    note(db, "CURIOUS: from the second?", record="jack:second")
    note(db, "CURIOUS 2 ANSWERED: said in the first", record="jack:first", turn="2")
    cf.forget(db, USER, {"jack:first"})
    assert list(lines(db)) == [2] and lines(db)[2]["status"] == "answered" and lines(db)[2]["answer"] == ""
    assert "from the first" not in stored(db) and "said in the first" not in stored(db)


def test_a_delete_that_failed_is_finished_by_the_next(db):
    note(db, "CURIOUS: left behind?", record="jack:earlier")
    record(db, "agent_channel", "jack:earlier", kind="deleted")
    cf.forget(db, USER, {"jack:another"})
    assert lines(db) == {}


@pytest.mark.parametrize("fields", [{"status": "cancelled"}, {"kind": "deleted"}, None])
def test_a_stopped_or_deleted_conversation_notes_nothing(db, fields):
    if fields is not None:
        record(db, "agent_channel", "jack:r", **fields)
    assert cf.file_turn(db, USER, cf.split("CURIOUS: why?")[1], cf.CHANNEL, "jack:r", "1", NOW) == {} and lines(db) == {}


def test_a_delete_that_lands_while_the_line_is_written_still_takes_it(db, monkeypatch):
    record(db, "agent_channel", "jack:r", status="open")
    real = cf.file

    def then_deleted(*args, **kwargs):
        done = real(*args, **kwargs)
        db["agent_channel"].update_one({"_id": "jack:r", "username": USER}, {"$set": {"kind": "deleted"}})
        return done

    monkeypatch.setattr(cf, "file", then_deleted)
    assert cf.file_turn(db, USER, cf.split("CURIOUS: why?")[1], cf.CHANNEL, "jack:r", "1", NOW) == {} and lines(db) == {}


def test_every_curiosity_counter_is_a_known_key():
    assert len(self_counters.CURIOSITY_FILE_KEYS) == 12 and set(self_counters.CURIOSITY_FILE_KEYS) <= set(self_counters._PLAIN_KEYS)


# ---- in a check-in with home Sonnet --------------------------------------------------------------------------------------------------------------------

def test_sonic_keeps_it_through_a_check_in_and_sonnet_never_sees_the_line(db, counted):
    now = ts.at(22, 0, 30)
    ts.on(db)
    ts.home(db, now)
    sonic = ts.Sonic("What do you check first?\nCURIOUS: how Sonnet checks", "Thanks.\nCURIOUS 1 ANSWERED: tests, says Sonnet", "PASS: done")
    assert ts.tick(db, now, sonic) == "sent"
    assert cf.NOTHING_YET in sonic.asked[0][2]
    view = tl.sonnet_turn(db, now, "The tests.")
    assert "how Sonnet checks" not in repr(view) and view["messages"][0]["text"] == "What do you check first?" and "CURIOSITY" not in view["instruction"]
    assert ts.tick(db, now, sonic) == "sent"
    assert "#1 (noted " in sonic.asked[1][2] and "in a check-in with Home Sonnet): how Sonnet checks" in sonic.asked[1][2]
    tl.sonnet_turn(db, now, "Fine.")
    assert ts.tick(db, now, sonic) == ck.CONCLUDED
    record = ts.today(db, now)
    assert [m["text"] for m in record["messages"]] == ["What do you check first?", "The tests.", "Thanks.", "Fine."]
    assert "Learned: tests, says Sonnet" in sonic.asked[2][2]                                                     # read back on the next turn
    row = lines(db, now)[1]
    assert (row["status"], row["answer"], row["answered_in"]) == ("answered", "tests, says Sonnet", "sonnet_checkins")
    assert "how Sonnet checks" not in repr(record) and "tests, says Sonnet" not in repr(record)                       # the words are kept in the list alone
    assert "[curiosity.md was shown here: #1]" in record["sonic_calls"][1]["prompt"] and cf.WRITTEN_AS in record["sonic_calls"][0]["reply"]
    assert (total(counted, "curiosity_file_added"), total(counted, "curiosity_file_answered"), total(counted, "curiosity_file_shown")) == (1, 1, 2)
    ck.delete(db, USER, record["_id"], now)
    assert lines(db, now) == {} and "how Sonnet checks" not in stored(db)


def test_a_first_turn_of_only_a_note_passes_and_still_notes_it(db, counted):
    now = ts.at(22, 0, 30)
    ts.on(db)
    ts.home(db, now)
    ts.tick(db, now, ts.Sonic("CURIOUS: for another day"))
    record = ts.today(db, now)
    assert record["decision"] == "pass" and record["messages"] == [] and lines(db, now)[1]["text"] == "for another day"


def test_a_check_in_begun_before_the_list_has_none(db, counted):
    now = ts.at(22, 0, 30)
    ts.on(db)
    ts.home(db, now)
    sonic = ts.Sonic("Hello.\nCURIOUS: not filed", "Again.\nCURIOUS: nor this", "PASS")
    ts.tick(db, now, sonic)
    record = ts.today(db, now)
    db[ck.COLLECTION].update_one({"_id": record["_id"]}, {"$set": {"protocol_version": "0.13"}})
    tl.sonnet_turn(db, now, "Hi.")
    ts.tick(db, now, sonic)
    assert "YOUR CURIOSITY.MD" not in sonic.asked[1][2]
    assert ts.today(db, now)["messages"][-1]["text"] == "Again.\nCURIOUS: nor this" and [row["text"] for row in lines(db, now).values()] == ["not filed"]


def test_a_note_that_fails_to_be_filed_costs_the_line_and_not_the_turn(db, counted, monkeypatch):
    now = ts.at(22, 0, 30)
    ts.on(db)
    ts.home(db, now)

    def broke(*args, **kwargs):
        raise RuntimeError("no")

    monkeypatch.setattr(cf, "file_turn", broke)
    assert ts.tick(db, now, ts.Sonic("Hello.\nCURIOUS: lost")) == "sent"
    assert ts.today(db, now)["messages"][0]["text"] == "Hello."


# ---- with Muse, and in the channel ---------------------------------------------------------------------------------------------------------------------

def test_sonic_keeps_it_through_a_check_in_with_muse(db, counted):
    tm.muse(db)
    tm.on(db)
    note(db, "CURIOUS: a private one?", group=cf.CHAT)
    sonic = tm.Sonic("Hello.\nCURIOUS: what Muse keeps", "That is all.\nCURIOUS 2 ANSWERED: a file, says Muse\nPASS: done")
    assert tm.tick(db, sonic) == "sent"
    view = tm.muse_says(db, "Hi.")
    assert "what Muse keeps" not in repr(view) and "a private one" not in repr(view)
    assert tm.tick(db, sonic) == "sent"
    assert "#2 (noted " in sonic.asked[1][2] and "a private one" not in sonic.asked[0][2] + sonic.asked[1][2]
    tm.muse_says(db, "Bye.")
    tm.tick(db, tm.Sonic())
    record = tm.today(db)
    assert [m["text"] for m in record["messages"]] == ["Hello.", "Hi.", "That is all.", "Bye."] and record["ended_by"] == "sonic"
    assert (lines(db)[2]["status"], lines(db)[2]["answered_in"]) == ("answered", "muse_checkins")
    assert "what Muse keeps" not in repr(record)
    mc.delete(db, USER, record["_id"], NOW)
    assert list(lines(db)) == [1]          # the one noted elsewhere stays


def test_sonic_keeps_it_in_a_thread_and_the_others_never_see_it(db, counted):
    note(db, "CURIOUS: a private one?", group=cf.CHAT, record="jack:elsewhere")
    one = tc.started(db, "muse", "sonic")
    first = tc.muse_says(db, "TO: everyone\nWhat do you run on?")
    sonic = tc.Sonic("Haiku.\nCURIOUS: what Muse runs on")
    assert tc.tick(db, sonic) == "waiting"
    assert cf.NOTHING_YET in sonic.asked[0][2] and "a private one" not in sonic.asked[0][2] and "CURIOSITY" not in first["target"]
    got = tc.sonnet_says(db, "PASS")
    assert "what Muse runs on" not in repr(got)
    done = tc.record(db, one)
    assert done["messages"][-1]["text"] == "Haiku." and lines(db)[2]["origin"] == "channel" and "what Muse runs on" not in repr(done)
    assert total(counted, "curiosity_file_added") == 1
    ch.delete(db, USER, one["_id"], NOW)
    assert list(lines(db)) == [1]


def test_a_thread_begun_before_the_list_has_none(db, counted):
    one = tc.started(db, "muse", "sonic")
    db[ch.COLLECTION].update_one({"_id": one["_id"]}, {"$set": {"protocol_version": "channel-0.6"}})
    tc.muse_says(db, "Hello.")
    sonic = tc.Sonic("Hi.\nCURIOUS: not filed")
    tc.tick(db, sonic)
    assert "YOUR CURIOSITY.MD" not in sonic.asked[0][2] and lines(db) == {} and "CURIOUS: not filed" in tc.record(db, one)["messages"][-1]["text"]


def next_version(monkeypatch, module):
    """As after a deploy that moves the version on while an exchange is open."""
    monkeypatch.setattr(module, "PROTOCOL_VERSION", "next")


def entries(db):
    return sorted(row["text"] for row in db[shared_ledger.COLLECTION].find({}))


def had_everything(asked):
    """The ledger, Sonic's curiosity.md and own jobs and reading were all in what Sonic was asked."""
    return "THE LEDGER [" in asked[2] and "YOUR CURIOSITY.MD" in asked[2] and "YOURS, BETWEEN CONVERSATIONS" in asked[1]


def test_a_check_in_left_open_across_a_new_version_keeps_what_it_began_with(db, counted, monkeypatch):
    now = ts.at(22, 0, 30)
    ts.on(db)
    ts.home(db, now)
    sonic = ts.Sonic("Hello.", "Again.\nCURIOUS: how Sonnet checks\nLEDGER: from Sonic", "PASS")
    ts.tick(db, now, sonic)
    next_version(monkeypatch, ck)
    tl.sonnet_turn(db, now, "Hi.\nLEDGER: from Sonnet")
    ts.tick(db, now, sonic)
    assert "from Sonic" in tl.sonnet_turn(db, now, "Fine.")["instruction"]          # the list as it is now, not the copy the thread opened with
    assert had_everything(sonic.asked[1]) and lines(db, now)[1]["text"] == "how Sonnet checks" and "CURIOUS" not in ts.today(db, now)["messages"][-1]["text"]
    assert entries(db) == ["from Sonic", "from Sonnet"]


def test_a_muse_check_in_left_open_across_a_new_version_keeps_what_it_began_with(db, counted, monkeypatch):
    tm.muse(db)
    tm.on(db)
    sonic = tm.Sonic("Hello.", "Again.\nCURIOUS: what Muse keeps\nLEDGER: from Sonic", "PASS")
    tm.tick(db, sonic)
    next_version(monkeypatch, mc)
    tm.muse_says(db, "Hi.\nLEDGER: from Muse")
    tm.tick(db, sonic)
    assert "THE LEDGER [" in tm.muse_says(db, "Fine.")["target"]
    assert had_everything(sonic.asked[1]) and lines(db)[1]["text"] == "what Muse keeps" and "CURIOUS" not in tm.today(db)["messages"][-1]["text"]
    assert entries(db) == ["from Muse", "from Sonic"]


def test_a_thread_left_open_across_a_new_version_keeps_what_it_began_with(db, counted, monkeypatch):
    one = tc.started(db, "muse", "sonic")
    next_version(monkeypatch, ch)
    tc.muse_says(db, "Hello.\nLEDGER: from Muse")
    sonic = tc.Sonic("Hi.\nCURIOUS: what Muse runs on\nLEDGER: from Sonic")
    tc.tick(db, sonic)
    assert had_everything(sonic.asked[0]) and lines(db)[1]["text"] == "what Muse runs on" and "CURIOUS" not in tc.record(db, one)["messages"][-1]["text"]
    assert entries(db) == ["from Muse", "from Sonic"]


def as_a_version_lands(monkeypatch, module, sonic):
    """Sonic's turn, with the version moving on while it is written: what is sent after it must not change."""
    async def write(*args, **kwargs):
        next_version(monkeypatch, module)
        return await sonic(*args, **kwargs)
    return write


def test_home_sonnet_offered_the_start_after_a_new_version_is_still_shown_the_ledger(db, counted, monkeypatch):
    now = ts.at(22, 0, 30)
    ts.on(db)
    ts.home(db, now)
    assert ts.tick(db, now, as_a_version_lands(monkeypatch, ck, ts.Sonic("PASS: quiet"))) == "offered"
    assert "THE LEDGER [" in ts.sonnet_says(db, now, "PASS")["instruction"]


def test_sonic_opening_after_home_sonnet_passed_across_a_new_version_still_sends_the_ledger(db, counted, monkeypatch):
    monkeypatch.setattr(ck, "who_first", lambda seed, key, peer: peer)
    now = ts.at(22, 0, 30)
    ts.on(db)
    ts.home(db, now)
    sonic = ts.Sonic("I will open, then.")
    assert ts.tick(db, now, sonic) == "offered"
    next_version(monkeypatch, ck)
    ts.sonnet_says(db, now, "PASS")
    assert ts.tick(db, now, sonic) == "sent" and "THE LEDGER [" in ts.sonnet_says(db, now, "Good.")["instruction"]


def test_muse_offered_the_start_after_a_new_version_is_still_shown_the_ledger(db, counted, monkeypatch):
    tm.muse(db)
    tm.on(db)
    assert tm.tick(db, as_a_version_lands(monkeypatch, mc, tm.Sonic("PASS: quiet"))) == "offered"
    assert "THE LEDGER [" in tm.muse_says(db, "PASS")["target"]


def test_what_muse_opens_with_is_filed_across_a_new_version(db, counted, monkeypatch):
    monkeypatch.setattr(ck, "who_first", lambda seed, key, peer: peer)
    tm.muse(db)
    tm.on(db)
    sonic = tm.Sonic("Hello back.")
    assert tm.tick(db, sonic) == "offered"
    next_version(monkeypatch, mc)
    tm.muse_says(db, "Morning.\nLEDGER: from Muse")
    tm.tick(db, sonic)
    assert entries(db) == ["from Muse"]


@pytest.mark.parametrize("module, firsts", [(ck, ("0.10", "0.12", "0.14")), (mc, ("muse-0.4", "muse-0.6", "muse-0.8")), (ch, ("channel-0.3", "channel-0.5", "channel-0.7"))])
def test_each_thing_is_had_from_the_version_that_brought_it_to_the_latest(module, firsts):
    for held, first in zip((module.WITH_OWN, module.WITH_LEDGER, module.WITH_CURIOSITY), firsts):
        assert held[0] == first and held == module.RECORD_PROTOCOLS[module.RECORD_PROTOCOLS.index(first):] and held[-1] == module.PROTOCOL_VERSION


@pytest.mark.parametrize("module, collection", [(ck, ck.COLLECTION), (mc, mc.COLLECTION)])
def test_a_check_in_turn_that_may_quote_a_deleted_exchange_notes_nothing(db, counted, module, collection):
    """An earlier exchange is deleted while Sonic is writing: the reply may repeat it, so its note is not kept."""
    now = ts.at(22, 0, 30) if module is ck else NOW
    if module is ck:
        ts.on(db)
        ts.home(db, now)
    else:
        tm.muse(db)
        tm.on(db)

    async def while_it_writes(model, system, prompt, lookup=None):
        db[collection].update_one({"username": USER, "kind": ck.OPPORTUNITY}, {"$set": {"history_removed": True}})
        return "Hello.\nCURIOUS: about what was deleted", dict(ts.USED)

    ts.tick(db, now, while_it_writes) if module is ck else tm.tick(db, while_it_writes)
    assert lines(db, now) == {}


def test_a_channel_turn_that_may_quote_a_deleted_thread_notes_nothing(db, counted):
    one = tc.started(db, "muse", "sonic")
    tc.muse_says(db, "Hello.")

    class Writes(tc.Sonic):
        async def __call__(self, model, system, prompt, lookup=None):
            db[ch.COLLECTION].update_one({"_id": one["_id"]}, {"$set": {"history_removed": True}})
            return await super().__call__(model, system, prompt, lookup)

    tc.tick(db, Writes("Hi.\nCURIOUS: about what was deleted"))
    assert lines(db) == {} and tc.record(db, one)["messages"][-1]["text"] == "Hi."


# ---- the person's side ---------------------------------------------------------------------------------------------------------------------------------

@pytest.fixture()
def client(db, monkeypatch, counted):
    yield from tl.client.__wrapped__(db, monkeypatch, counted)


def test_the_page_reads_changes_and_deletes(client, db, counted):
    recent = datetime.now(timezone.utc) - timedelta(hours=1)
    note(db, "CURIOUS: why?", group=cf.CHAT, now=recent)
    page = client.get("/api/curiosity").json()
    assert page["available"] is True and page["share_chat"] is False
    assert [(row["number"], row["text"], row["status"], row["shared"]) for row in page["lines"]] == [(1, "why?", "open", False)]
    assert client.patch("/api/curiosity/1", json={"share": True}).json()["lines"][0]["shared"] is True
    assert client.patch("/api/curiosity/1", json={"share": False}).json()["lines"][0]["shared"] is False
    assert client.patch("/api/curiosity/1", json={"text": "  why,\n exactly?  "}).json()["lines"][0]["text"] == "why, exactly?"
    for body in ({}, {"share": "true"}, {"share": 1}, {"text": "   "}, {"text": 5}, {"text": "x", "share": True}):
        assert client.patch("/api/curiosity/1", json=body).status_code == 400, body
    assert lines(db, datetime.now(timezone.utc))[1]["text"] == "why, exactly?"
    assert client.post("/api/curiosity/share-chats", json={"on": True}).json()["share_chat"] is True
    assert client.post("/api/curiosity/share-chats", json={"on": "yes"}).status_code == 400 and cf.share_chat(db, USER) is True
    assert client.post("/api/curiosity/share-chats", json={"on": False}).json()["share_chat"] is False
    assert client.patch("/api/curiosity/9", json={"share": True}).status_code == 404
    assert client.delete("/api/curiosity/1").json()["lines"] == [] and client.delete("/api/curiosity/1").status_code == 404
    keys = ("curiosity_file_opened", "curiosity_file_held", "curiosity_file_edited", "curiosity_file_chats_on", "curiosity_file_chats_off", "curiosity_file_deleted")
    assert [total(counted, key) for key in keys] == [1, 1, 1, 1, 1, 1]


def test_the_page_is_not_there_for_others(client, db):
    note(db, "CURIOUS: why?")
    tc.app_module.app.dependency_overrides[ia.get_current_user] = lambda: {"sub": "someone"}
    assert client.get("/api/curiosity").json() == {"available": False}
    for response in (client.patch("/api/curiosity/1", json={"share": False}), client.delete("/api/curiosity/1"), client.post("/api/curiosity/share-chats", json={"on": True})):
        assert response.status_code == 403
    assert lines(db)[1]["shared"] is True and cf.share_chat(db, USER) is False
