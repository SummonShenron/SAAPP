"""curiosity.md in ordinary chat (backend/utils/curiosity_chat.py, app.py secure_chat): the hidden tag, what a turn is told, and whole chat turns through the real endpoint with the support card test's
stand-ins. No model, no database."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage

from backend.auth import isolation_auth as ia
from backend.tests.fake_runner_db import FakeDB
from backend.tests.test_reply_cut import Voice, words
from backend.tests.test_shared_page_turn import CalmGraph
from backend.tests.test_support_card_turn import KEY, USER, app_module, of, run, turn
from backend.tests.test_support_card_turn import world as chat_world  # noqa: F401  (a fixture)
from backend.utils import app_utils as au, curiosity, curiosity_chat as cc, curiosity_file as cf, self_counters

NOW = datetime.now(timezone.utc)


def note(db, text, group=cf.CHAT, record="s0", turn_id="1", now=NOW, username=USER):
    return cf.file(db, username, cf.split(text)[1], group, record, turn_id, now)


def lines(db, username=USER):
    return {row["number"]: row for row in cf.listing(db, username, datetime.now(timezone.utc))["lines"]}


# ---- the tag -------------------------------------------------------------------------------------------------------------------------------------------

def test_a_tag_is_taken_out_and_read():
    assert cc.take("Sure.\n<<<CURIOUS: which game?>>>") == ("Sure.", [("add", None, "which game?")])
    assert cc.take("Right. <<<CURIOUS 3 ANSWERED:\n Hades>>>") == ("Right.", [("answer", 3, "Hades")])
    assert cc.take("A <<<CURIOUS 3 DROP>>> B <<<CURIOUS: two?>>>")[1] == [("drop", 3, ""), ("add", None, "two?")]
    assert cc.take("Fine.\n<<<FOLLOW_UP: more?>>>\n<<<CURIOUS: why?>>>")[0] == "Fine.\n<<<FOLLOW_UP: more?>>>"
    assert cc.take("Cut off <<<CURIOUS: whi") == ("Cut off", [])
    assert cc.take("Ok. `<<<CURIOUS: why?>>>`") == ("Ok.", [("add", None, "why?")])


@pytest.mark.parametrize("reply", [
    "CURIOUS: not in a tag, so it is the reply's own words.  ",
    'The tag starts with TAG_OPEN = "<<<CURIOUS" in the code, and the rest of this reply stays.',
    "```\n<<<CURIOUS: an example in code>>>\n```\nThat is the format.",
    "a <<<CURIOUSLY>>> made word  ",
])
def test_a_reply_that_only_names_or_quotes_the_tag_is_left_as_written(reply):
    assert cc.take(reply) == (reply, [])


class Broken:
    def __getitem__(self, name):
        raise RuntimeError("down")


def test_a_chat_turn_never_fails_over_the_list():
    assert cc.turn_words(Broken(), USER, "what are you curious about?", 1) == "" and cc.next_to_ask(Broken(), USER) is None
    cc.asked(Broken(), USER, 1)
    cf.forget_chats(Broken(), USER, "s1")


@pytest.mark.parametrize("reply, shown", [
    ("Sure thing.\n<<<CURIOUS: which one?>>>", "Sure thing.\n"),
    ("a < b and <<<FOLLOW_UP: more?>>> done", "a < b and <<<FOLLOW_UP: more?>>> done"),
    ("one <<<CURIOUS: x?>>> two <<<CURIOUS 1 DROP>>> three", "one  two  three"),
    ("never closed <<<CURIOUS: x", "never closed "),
])
def test_no_piece_of_a_tag_is_streamed_however_it_is_split(reply, shown):
    for size in range(1, len(reply) + 1):
        gate = cc.Gate()
        assert "".join(gate.feed(reply[at:at + size]) for at in range(0, len(reply), size)) == shown, size


def test_what_may_be_the_start_of_a_tag_is_only_held_until_it_is_not():
    gate = cc.Gate()
    assert gate.feed("x <<<CU") == "x " and gate.feed("P") == "<<<CUP"


# ---- what a turn is told -------------------------------------------------------------------------------------------------------------------------------

ORDINARY = dict(source_type="conversational", guest=False, allowed=True, risk=False, closing=False, open_mood=True, page=False)


@pytest.mark.parametrize("change", [{"source_type": "tool_output"}, {"guest": True}, {"allowed": False}, {"risk": True}, {"closing": True}, {"open_mood": False}, {"page": True}])
def test_only_an_ordinary_chat_turn_of_an_admins_uses_the_list(change):
    assert cc.may_use(**ORDINARY) is True and cc.may_use(**{**ORDINARY, **change}) is False


@pytest.mark.parametrize("message, asking", [
    ("What are you curious about?", True), ("is there anything you're wondering about lately?", True), ("are you curious about anything", True), ("show me your curiosity list", True),
    ("what's in curiosity.md?", True), ("what do you wonder about?", True),
    ("what are you curious about, Sonic?", True), ("what's something you're curious about lately?", True), ("are you wondering about anything?", True),
    ("are you curious how the interview went? they offered me the job", False), ("are you wondering why i stopped?", False), ("anything you're wondering about my plan?", False),
    ("I love your curiosity", False), ("I have a surprise, are you curious?", False), ("what, are you curious how it ends?", False),
    ("I'm curious how this works", False), ("what are you doing", False), ("I was wondering if you could help", False),
])
def test_asking_what_sonic_is_curious_about(message, asking):
    assert cc.asks(message) is asking


def test_a_turn_is_told_how_to_note_until_ten_chat_lines_are_open():
    db = FakeDB()
    assert cc.turn_words(db, USER, "hi", None) == cc.NOTE_HOW
    for n in range(cc.MOST_OPEN_FROM_CHAT):
        note(db, f"CURIOUS: q{n}?", turn_id=str(n))
    assert cc.turn_words(db, USER, "hi", None) == ""
    note(db, "CURIOUS 1 DROP", turn_id="drop")
    assert cc.turn_words(db, USER, "hi", None) == cc.NOTE_HOW


def test_a_tag_written_anyway_does_not_get_past_the_chats_limit_and_stale_lines_hold_no_place():
    db = FakeDB()
    for n in range(cc.MOST_OPEN_FROM_CHAT - 1):
        note(db, f"CURIOUS: q{n}?", turn_id=str(n))
    note(db, "CURIOUS: long ago?", turn_id="old", now=NOW - timedelta(days=30))
    add = lambda text: cc.file_chat(db, USER, [("add", None, text)], "s1", lambda words: False, NOW)
    assert add("the tenth?") == {"curiosity_file_added": 1} and cc.turn_words(db, USER, "hi", None) == ""
    assert add("one too many?") == {}
    assert cc.file_chat(db, USER, [("answer", 1, "done"), ("add", None, "still full?")], "s1", lambda words: False, NOW) == {"curiosity_file_answered": 1}
    assert add("room again?") == {"curiosity_file_added": 1}


def test_asked_after_only_the_latest_touched_are_listed():
    db = FakeDB()
    for n in range(cc.MOST_LISTED + 2):
        note(db, f"CURIOUS: q{n}?", group=cf.CHANNEL, turn_id=str(n), now=NOW - timedelta(days=20 - n))
    told = cc.turn_words(db, USER, "what are you curious about?", None)
    assert "#1: q0?" not in told and "#2: q1?" not in told and "\n#3: q2?" in told and f"#12: q11?\n(These are the 10 latest of 12.)\n[end of list]" in told
    note(db, "CURIOUS 1 DROP", turn_id="a")
    note(db, "CURIOUS 2 DROP", turn_id="b")
    assert "latest of" not in cc.turn_words(db, USER, "what are you curious about?", None)


def test_a_question_on_a_subject_left_alone_is_never_the_one_for_a_lull():
    db = FakeDB()
    note(db, "CURIOUS: how is the divorce going?", group=cf.CHANNEL)
    note(db, "CURIOUS: which game?", group=cf.CHANNEL, turn_id="2")
    assert cc.next_to_ask(db, USER, lambda text: "divorce" in text)["n"] == 2
    assert cc.next_to_ask(db, USER)["n"] == 1


def test_at_a_lull_the_persons_left_alone_subjects_are_honoured(chat):
    note(chat.db, "CURIOUS: how is the divorce going?", group=cf.CHANNEL)
    quiet_history()
    seen = []
    chat.monkeypatch.setattr(app_module.profile_utils, "touches_avoided", lambda text, profile: seen.append((text, type(profile))) or "divorce" in str(text))
    voice = chat.use([words("Nice work.")])
    run(turn("lol yeah"))
    assert "A QUESTION YOU NOTED" not in voice.prompts[0] and ("how is the divorce going?", dict) in seen


def test_a_reply_already_bringing_something_of_its_own_is_not_told_how_to_note_but_the_rest_still_reaches_it():
    db = FakeDB()
    note(db, "CURIOUS: which game?")
    assert cc.turn_words(db, USER, "ok", None, offering=True) == ""
    assert "[#1: which game?]" in cc.turn_words(db, USER, "it is Hades", 1, offering=True)
    assert "[end of list]" in cc.turn_words(db, USER, "what are you curious about?", None, offering=True)


def test_a_lull_that_offers_a_leaning_is_not_told_how_to_note(chat):
    quiet_history()
    voice = chat.use([words("Nice work.")])
    run(turn("lol yeah"))
    assert "OFFER SOMETHING OF YOUR OWN" in voice.prompts[0] and cc.NOTE_HOW not in voice.prompts[0]
    assert not chat.world.counts.get("curiosity_file_told")


def test_a_turn_after_a_question_may_close_that_one_only_while_it_is_open():
    db = FakeDB()
    note(db, "CURIOUS: which game?")
    told = cc.turn_words(db, USER, "it is Hades", 1)
    assert "[#1: which game?]" in told and "<<<CURIOUS 1 ANSWERED" in told
    assert "which game?" not in cc.turn_words(db, USER, "it is Hades", None)
    note(db, "CURIOUS 1 DROP", turn_id="2")
    assert "which game?" not in cc.turn_words(db, USER, "it is Hades", 1)


def test_asking_shows_the_open_lines_private_ones_too():
    db = FakeDB()
    note(db, "CURIOUS: from a chat?")
    note(db, "CURIOUS: from the channel?", group=cf.CHANNEL, turn_id="2")
    note(db, "CURIOUS: let go?", turn_id="3")
    note(db, "CURIOUS 3 DROP", turn_id="4")
    told = cc.turn_words(db, USER, "what are you curious about?", None)
    assert "#1: from a chat?\n#2: from the channel?\n[end of list]" in told and "let go?" not in told
    assert "Nothing is on it now." in cc.turn_words(FakeDB(), USER, "what are you curious about?", None)


def test_asked_what_it_is_curious_about_it_also_reads_back_what_it_learned_and_no_other_turn_does():
    db = FakeDB()
    note(db, "CURIOUS: which game?")
    note(db, "CURIOUS 1 ANSWERED: Hades", turn_id="2")
    told = cc.turn_words(db, USER, "what are you curious about?", None)
    assert f"{cf.LEARNED_HOW}\n#1 (answered " in told and "in a chat): which game? Learned: Hades\n[end of closed questions]" in told
    assert "Hades" not in cc.turn_words(db, USER, "i finished the level", None)


def test_the_question_for_a_lull_is_the_longest_waiting_one_never_asked():
    db = FakeDB()
    assert cc.next_to_ask(db, USER) is None
    note(db, "CURIOUS: stale?", now=NOW - timedelta(days=30))
    note(db, "CURIOUS: first?", turn_id="2")
    note(db, "CURIOUS: second?", turn_id="3")
    assert cc.next_to_ask(db, USER)["n"] == 2
    cc.asked(db, USER, 2)
    assert cc.next_to_ask(db, USER)["n"] == 3 and "[#3: second?]" in cc.ask_words(cc.next_to_ask(db, USER))


def test_a_chat_may_close_any_line_of_theirs_and_keeps_nothing_on_an_avoided_subject():
    db = FakeDB()
    note(db, "CURIOUS: from a chat?")
    assert cc.file_chat(db, USER, [("answer", 1, "yes")], "s1", lambda text: False, NOW) == {"curiosity_file_answered": 1}
    assert lines(db)[1]["answered_in"] == "chat"
    assert cc.file_chat(db, USER, [("add", None, "about the divorce?")], "s1", lambda text: "divorce" in text, NOW) == {}
    assert list(lines(db)) == [1]


def test_two_turns_of_one_chat_can_each_note_a_question():
    db = FakeDB()
    for text in ("first?", "second?"):
        assert cc.file_chat(db, USER, [("add", None, text)], "s1", lambda words: False, NOW) == {"curiosity_file_added": 1}
    assert sorted(lines(db)) == [1, 2]


@pytest.mark.parametrize("cleared, kept", [("s1", False), (None, False), ("s2", True)])
def test_a_chat_cleared_or_deleted_while_its_reply_was_coming_notes_nothing(cleared, kept):
    db = FakeDB()
    cf.forget_chats(db, USER, cleared, now=NOW)
    done = cc.file_chat(db, USER, [("add", None, "why?")], "s1", lambda text: False, NOW - timedelta(seconds=30))
    assert bool(done) is kept and bool(lines(db)) is kept
    assert cc.file_chat(db, USER, [("add", None, "after?")], "s1", lambda text: False, NOW + timedelta(seconds=30))          # a turn begun after the clear notes as usual


def test_a_reply_of_a_deleted_chat_closes_no_question_from_elsewhere():
    db = FakeDB()
    note(db, "CURIOUS: from the channel?", group=cf.CHANNEL)
    cf.forget_chats(db, USER, "s1", now=NOW)
    assert cc.file_chat(db, USER, [("answer", 1, "said in the deleted chat")], "s1", lambda text: False, NOW - timedelta(seconds=30)) == {}
    assert lines(db)[1]["status"] == "open"


def test_a_delete_that_lands_while_the_line_is_written_takes_it_too(monkeypatch):
    db, real = FakeDB(), cf.file

    def deleted_meanwhile(*args, **kwargs):
        done = real(*args, **kwargs)
        cf.forget_chats(db, USER, "s1")
        return done

    monkeypatch.setattr(cf, "file", deleted_meanwhile)
    assert cc.file_chat(db, USER, [("add", None, "why?")], "s1", lambda text: False, NOW) == {} and lines(db) == {}


def test_only_the_latest_clears_are_remembered():
    db = FakeDB()
    for n in range(cf.CLEARED_KEPT + 3):
        cf.forget_chats(db, USER, f"s{n}")
    assert len(db[cf.SETTINGS].find_one({"username": USER})[cf.CLEARED]) == cf.CLEARED_KEPT


def test_clearing_a_chat_takes_its_lines_and_its_answers():
    db = FakeDB()
    note(db, "CURIOUS: noted in one?", record="s1")
    note(db, "CURIOUS: noted in two?", record="s2")
    note(db, "CURIOUS: noted elsewhere?", group=cf.CHANNEL, record="s1", turn_id="c")
    note(db, "CURIOUS 3 ANSWERED: said in one", record="s1", turn_id="5")
    cf.forget_chats(db, USER, "s1")
    assert list(lines(db)) == [3, 2] and lines(db)[3]["answer"] == ""
    cf.forget_chats(db, USER)
    assert list(lines(db)) == [3]


# ---- where the words go --------------------------------------------------------------------------------------------------------------------------------

def test_the_standing_instruction_goes_among_the_rules_and_what_is_about_this_turn_at_the_end():
    """On the prompt the app really builds, and as the Claude voice splits it."""
    from backend.components.constraints import ACTION_HONESTY, GROUNDING_BLOCKS, build_voice_prompt
    from backend.utils import claude_voice

    prompt = build_voice_prompt(grounding_block=GROUNDING_BLOCKS["conversational"], data="", history=[], question="i finished the level", emotional_context="") + "\nA LATER BLOCK\n"
    sent = cc.placed(prompt, cc.NOTE_HOW + "\nABOUT THIS TURN\n")
    system, user = claude_voice.split_prompt(sent)
    assert cc.NOTE_HOW.strip() in system and system.endswith(ACTION_HONESTY.strip())
    assert user.endswith("A LATER BLOCK\n\nABOUT THIS TURN") and "YOUR CURIOSITY.MD" not in user
    assert sent.replace(cc.NOTE_HOW.strip() + "\n\n", "") == prompt + "\nABOUT THIS TURN\n", "nothing else of the prompt changes"
    assert cc.placed(prompt, "") == prompt and cc.placed(prompt, "\nABOUT THIS TURN\n") == prompt + "\nABOUT THIS TURN\n"
    assert cc.placed("a prompt of another shape", cc.NOTE_HOW) == "a prompt of another shape" + cc.NOTE_HOW


# ---- whole chat turns ----------------------------------------------------------------------------------------------------------------------------------

@pytest.fixture()
def chat(chat_world, monkeypatch):
    db, filed = FakeDB(), {"admin": True}
    monkeypatch.setitem(app_module.services, "compiled_workflow", CalmGraph())
    monkeypatch.setattr(app_module, "get_db", lambda: db)
    monkeypatch.setattr(app_module.sonnet_gate, "allowed", lambda username: filed["admin"])
    monkeypatch.setattr(app_module.volunteer, "may", lambda *a, **k: False)
    monkeypatch.setattr(app_module.clarify_utils, "clarify_enabled", lambda: False)          # its getting-to-know-you question would take the lull first
    monkeypatch.setattr(app_module.life_picture, "turn_entry", lambda *a, **k: None)          # and so would the life picture's

    def use(*replies):
        voice = Voice(*replies)
        monkeypatch.setattr(app_module, "get_stream_llm", lambda *a, **k: voice)
        return voice

    return SimpleNamespace(db=db, use=use, world=chat_world, admin=filed, monkeypatch=monkeypatch)


def final(events):
    return of(events, "final_generation")[-1]["text"]


def streamed(events):
    return "".join(e.get("text", "") for e in of(events, "token"))


def test_a_question_is_noted_and_never_reaches_the_page_or_the_saved_chat(chat):
    voice = chat.use([words("Sure thing.\n<<<CUR"), words("IOUS: which game is it?>>"), words(">")])
    events = run(turn("i finished the level at last"))
    assert cc.NOTE_HOW in voice.prompts[0]
    assert final(events) == "Sure thing." and "<<<" not in streamed(events) and chat.world.saved[-1][1][:2] == ("ai", "Sure thing.")
    row = lines(chat.db)[1]
    assert (row["text"], row["origin"], row["shared"]) == ("which game is it?", "chat", False)
    assert chat.world.counts["curiosity_file_added"] == 1 and chat.world.counts["curiosity_file_told"] == 1


@pytest.mark.parametrize("message, admin", [("goodnight!", True), ("i finished the level", False)])
def test_a_turn_not_told_of_the_list_is_untouched_and_writes_nothing_to_it(chat, message, admin):
    chat.admin["admin"] = admin
    voice = chat.use([words("Night.\n<<<CURIOUS: which game?>>>")])
    events = run(turn(message))
    assert "CURIOUS" not in voice.prompts[0] and final(events) == "Night.\n<<<CURIOUS: which game?>>>" and lines(chat.db) == {}
    assert not chat.world.counts.get("curiosity_file_told")


def test_a_turn_that_reads_or_asks_off_the_list_is_never_one_of_two_replies_to_pick_between(chat):
    """The second version of an A/B pick is written without the list, so it could not answer from it."""
    seen = []
    chat.monkeypatch.setattr(app_module.ab_picks, "held_back", lambda username, **given: seen.append(given["other_checks"]) or True)
    chat.use([words("Nothing much.")])
    run(turn("i finished the level"))
    run(turn("show me your curiosity list"))
    assert [bool(x) for x in seen] == [False, True]
    seen.clear()
    app_module.chat_sessions.clear()
    note(chat.db, "CURIOUS: which game is it?")
    quiet_history()
    run(turn("lol yeah"))
    assert [bool(x) for x in seen] == [True]


def test_a_stopped_reply_is_saved_without_the_tag(chat):
    seen = {"stop": False}

    class Stops(Voice):
        async def astream(self, prompt):
            yield words("Partly. <<<CURIOUS: why?>>>")
            seen["stop"] = True
            yield words(" more")

    chat.monkeypatch.setattr(app_module, "get_stream_llm", lambda *a, **k: Stops())
    chat.monkeypatch.setattr(app_module.steering, "stop_requested", lambda key: seen["stop"])
    run(turn("i finished the level"))
    assert chat.world.saved[-1][1][1] == "Partly.\n\n_[Stopped by user]_" and lines(chat.db) == {}


def test_a_chat_deleted_while_the_reply_streams_keeps_no_note_from_it(chat):
    class Deleted(Voice):
        async def astream(self, prompt):
            cf.forget_chats(chat.db, USER, "s1")
            yield words("Sure.\n<<<CURIOUS: which game?>>>")

    chat.monkeypatch.setattr(app_module, "get_stream_llm", lambda *a, **k: Deleted())
    assert final(run(turn("i finished the level"))) == "Sure." and lines(chat.db) == {}


def quiet_history():
    said = []
    for text in ("i have been playing a lot", "the second world is hard", "the boss took an hour"):
        said += [HumanMessage(content=text), AIMessage(content="That sounds like a good fight.")]
    app_module.chat_sessions[KEY] = said


def test_at_a_lull_a_noted_question_is_offered_and_the_next_message_can_close_it(chat):
    note(chat.db, "CURIOUS: which game is it?")
    quiet_history()
    voice = chat.use([words("Nice work. Which game is it, by the way?")], [words("Great one.\n<<<CURIOUS 1 ANSWERED: Hades>>>")])
    run(turn("lol yeah"))
    assert cc.ask_words({"n": 1, "text": "which game is it?"}) in voice.prompts[0] and "YOUR CURIOSITY.MD (optional" not in voice.prompts[0]
    assert "OFFER SOMETHING OF YOUR OWN" not in voice.prompts[0] and "OPEN QUESTION (optional" not in voice.prompts[0]          # one thing at a lull
    assert chat.world.saved[-1][-1][2][cc.ASKED_MARK] == "1"
    assert chat.world.counts["curiosity_file_offered"] == 1 and chat.world.counts["curiosity_file_asked"] == 1
    assert cc.next_to_ask(chat.db, USER) is None
    run(turn("it is Hades, the roguelike one"))
    assert "<<<CURIOUS 1 ANSWERED" in voice.prompts[1]
    assert (lines(chat.db)[1]["status"], lines(chat.db)[1]["answer"], lines(chat.db)[1]["answered_in"]) == ("answered", "Hades", "chat")


def test_a_lull_turn_that_cannot_use_the_list_offers_as_it_would_without_one(chat):
    """A page asked for at a lull: the noted question could not be sent, so it must not take the lull's place."""
    note(chat.db, "CURIOUS: which game is it?")
    quiet_history()
    chat.monkeypatch.setattr(app_module.page_requests, "kind", lambda *a, **k: "page")
    chat.monkeypatch.setattr(app_module.page_requests, "block", lambda kind: "")
    voice = chat.use([words("Nice work. Anything else on today?")])
    run(turn("lol yeah"))
    assert "A QUESTION YOU NOTED" not in voice.prompts[0] and "OFFER SOMETHING OF YOUR OWN" in voice.prompts[0]
    assert cc.next_to_ask(chat.db, USER)["n"] == 1 and "curiosity_offered" not in chat.world.counts


@pytest.mark.parametrize("reply, line, asked", [
    ("Which game is it, by the way?", "which game is it?", True),
    ("Fair enough. Want me to run the tests next?", "does Muse keep a diary of its own?", False),
    ("Does that work for you?", "does Muse keep a diary of its own?", False),
    ("Out of interest, does Muse write a diary?", "does Muse keep a diary of its own?", True),
    ("Muse keeps a diary. Shall we go on?", "does Muse keep a diary of its own?", False),
    ("Nice. <<<FOLLOW_UP:which game is it?>>>", "which game is it?", False),
    ("Why?", "why?", False),
    ("Did Muse say goodbye?", "does Muse keep a diary of its own?", False),
    ("Does anything really matter?", "does anything really change over time?", False),
])
def test_only_a_reply_that_asks_that_question_has_asked_it(reply, line, asked):
    assert cc.asked_it(reply, {"n": 1, "text": line}) is asked


def test_another_question_at_the_lull_leaves_the_noted_one_unasked(chat):
    note(chat.db, "CURIOUS: does Muse keep a diary of its own?")
    quiet_history()
    voice = chat.use([words("Fair enough. Want me to run the tests next?")], [words("Sure, tomorrow.")])
    run(turn("lol yeah"))
    assert cc.ASKED_MARK not in chat.world.saved[-1][-1][2] and "curiosity_file_asked" not in chat.world.counts
    assert cc.next_to_ask(chat.db, USER)["n"] == 1 and chat.db[cf.COLLECTION].find_one({"username": USER, "n": 1})["passed"] == 1
    run(turn("no, leave the tests for tomorrow"))
    assert "YOUR LAST REPLY asked them" not in voice.prompts[1]


def test_a_question_passed_over_often_enough_is_not_offered_again():
    db = FakeDB()
    note(db, "CURIOUS: first?")
    note(db, "CURIOUS: second?", turn_id="2")
    for _ in range(cc.ASK_GIVE_UP - 1):
        cc.passed_over(db, USER, 1)
    assert cc.next_to_ask(db, USER)["n"] == 1
    cc.passed_over(db, USER, 1)
    assert cc.next_to_ask(db, USER)["n"] == 2 and lines(db)[1]["status"] == "open"


def test_subjects_left_alone_are_not_listed_when_they_ask():
    db = FakeDB()
    note(db, "CURIOUS: how is the divorce going?", group=cf.CHANNEL)
    note(db, "CURIOUS: which game?", group=cf.CHANNEL, turn_id="2")
    note(db, "CURIOUS: how was the week?", group=cf.CHANNEL, turn_id="3")
    note(db, "CURIOUS 3 ANSWERED: the divorce is final", group=cf.CHANNEL, turn_id="4")
    told = cc.turn_words(db, USER, "what are you curious about?", None, avoided=lambda text: "divorce" in text)
    assert "which game?" in told and "divorce" not in told and "how was the week?" not in told
    assert "divorce" in cc.turn_words(db, USER, "what are you curious about?", None)
    assert cc.file_chat(db, USER, [("answer", 2, "after the divorce")], "s1", lambda text: "divorce" in text, NOW) == {} and lines(db)[2]["status"] == "open"


def test_asked_after_in_chat_the_persons_left_alone_subjects_are_honoured(chat):
    note(chat.db, "CURIOUS: how is the divorce going?", group=cf.CHANNEL)
    chat.monkeypatch.setattr(app_module.profile_utils, "touches_avoided", lambda text, profile: "divorce" in str(text))
    voice = chat.use([words("Nothing much.")])
    run(turn("what are you curious about?"))
    assert "Nothing is on it now." in voice.prompts[0] and "divorce" not in voice.prompts[0]


def test_a_reply_that_is_only_the_tag_says_something(chat):
    chat.use([words("<<<CURIOUS: which game is it?>>>")])
    events = run(turn("i finished the level"))
    assert final(events) == cc.ONLY_A_NOTE and chat.world.saved[-1][1][:2] == ("ai", cc.ONLY_A_NOTE) and lines(chat.db)[1]["text"] == "which game is it?"
    assert cc.finished("") == ("", []) and cc.finished("Sure.") == ("Sure.", [])


def test_the_asked_question_is_still_waiting_after_the_chat_is_reloaded():
    reply = au._deserialize_messages(au._serialize_messages([AIMessage(content="made up", additional_kwargs={cc.ASKED_MARK: "1"})]))[0]
    db = FakeDB()
    note(db, "CURIOUS: which game?")
    assert "<<<CURIOUS 1 ANSWERED" in cc.turn_words(db, USER, "it is Hades", reply.additional_kwargs.get(cc.ASKED_MARK))


def test_a_question_offered_and_not_asked_is_still_waiting(chat):
    note(chat.db, "CURIOUS: which game is it?")
    quiet_history()
    chat.use([words("Nice work.")])
    run(turn("lol yeah"))
    assert cc.next_to_ask(chat.db, USER)["n"] == 1 and "curiosity_file_asked" not in chat.world.counts
    assert cc.ASKED_MARK not in chat.world.saved[-1][-1][2]


def test_a_leaning_passed_over_is_counted(chat):
    ignored = []
    chat.monkeypatch.setattr(curiosity, "note_lean_ignored", lambda username, entry_id: ignored.append(entry_id))
    quiet_history()
    chat.use([words("Nice work.")])
    run(turn("lol yeah"))
    assert len(ignored) == 1 and chat.world.counts["lean_ignored"] == 1


def test_a_leaning_passed_over_three_times_gives_way(monkeypatch):
    db = FakeDB()
    monkeypatch.setattr("backend.utils.db_utils.get_db", lambda: db)
    curiosity.mark_lean("sam", "scifi")
    for _ in range(curiosity.LEAN_GIVE_UP - 1):
        curiosity.note_lean_ignored("sam", "tabletop")
    assert curiosity.lean_seen("sam") == ["scifi"]
    curiosity.note_lean_ignored("sam", "tabletop")
    assert curiosity.lean_seen("sam") == ["scifi", "tabletop"] and curiosity.lean_seen("lee") == []


def test_every_new_counter_is_a_known_key():
    assert {"curiosity_file_offered", "curiosity_file_asked", "curiosity_invited", "lean_ignored"} <= set(self_counters._PLAIN_KEYS)


# ---- clearing and deleting a chat ----------------------------------------------------------------------------------------------------------------------

@pytest.fixture()
def client(monkeypatch):
    db = FakeDB()

    async def no_thread(*args):
        return None

    monkeypatch.setattr(app_module, "get_db", lambda: db)
    for name in ("save_conversation_turn", "delete_session_attachments"):
        monkeypatch.setattr(app_module, name, lambda *a, **k: None)
    for part in (app_module.conversation_summary_utils, app_module.read_log_utils):          # their clears need a fuller database than this stand-in
        for name in ("clear", "clear_all"):
            monkeypatch.setattr(part, name, lambda *a, **k: None)
    monkeypatch.setattr(app_module.training_pairs, "clear", lambda *a, **k: None)
    monkeypatch.setattr(app_module.training_pairs, "clear_all", lambda *a, **k: None)
    monkeypatch.setattr(app_module.sonic_folder_utils, "delete_session_scratch", lambda *a, **k: None)
    monkeypatch.setattr(app_module.sonic_folder_utils, "delete_all_scratch", lambda *a, **k: None)
    monkeypatch.setattr(app_module, "delete_user_conversation", lambda *a, **k: True)
    monkeypatch.setattr(app_module, "list_user_conversation_summaries", lambda username: [])
    monkeypatch.setattr(app_module, "_delete_checkpoint_thread", no_thread)
    app_module.app.dependency_overrides[ia.get_current_user] = lambda: {"sub": USER}
    yield TestClient(app_module.app), db
    app_module.app.dependency_overrides.pop(ia.get_current_user, None)


@pytest.mark.parametrize("call, left", [
    (lambda c: c.post("/api/chat/clear", json={"session_id": "s1"}), [2]),
    (lambda c: c.delete("/api/conversations/s1"), [2]),
    (lambda c: c.post("/api/chat/clear", json={}), []),
])
def test_clearing_or_deleting_a_chat_takes_what_was_noted_in_it(client, call, left):
    web, db = client
    note(db, "CURIOUS: noted in one?", record="s1")
    note(db, "CURIOUS: noted in two?", record="s2")
    assert call(web).status_code == 200
    assert sorted(lines(db)) == left
