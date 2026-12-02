"""A short, flat answer where the person usually says more (backend/utils/flat_answer.py): which of Sonic's questions count, which replies count as answers, when one is far shorter than usual, what
is kept, and where app.py lets it act. An in-memory database; the text is made up; no model."""
import ast
import pathlib

import pytest

from backend.tests.fake_runner_db import FakeDB
from backend.utils import flat_answer as fa
from backend.utils import memory_erase, self_counters

ROOT = pathlib.Path(__file__).resolve().parents[2]
ASKED = "That sounds like a long one. How are you holding up?"
USUAL = [18] * fa.MIN_SAMPLES


@pytest.mark.parametrize("reply", [
    ASKED, "How are you?", "how was your day?", "How’s work going?", "How did the interview go?", "Good to see you. What's on your mind?", "How do you feel about it now?", "How have you been?",
    "How are things going?", "How's she doing?", "I read that. How is the new job going? Tell me when you can.", "**How are you tonight?**", "How are you?\n\n<<<FOLLOW_UP: tell me more>>>\n<<<FOLLOW_UP: not now>>>\n<<<FOLLOW_UP: later>>>",
])
def test_a_question_about_how_they_or_theirs_are_going(reply):
    assert fa.asked_about_them(reply)


@pytest.mark.parametrize("reply", [
    "", "Done.", "Want me to apply that?", "Which file did you mean?", "How about we try the other one?", "How would you like it formatted?", "Should I save this?",
    "How are you? Anyway, here is the long explanation. It has several parts. Each one matters. That is the end of it.",          # asked long before the end
    "```py\nx = 1\n```\nHow are you holding up?",                                                                              # code work, whatever it asks after
])
def test_other_replies_are_not(reply):
    assert not fa.asked_about_them(reply)


@pytest.mark.parametrize("message", [
    "fine", "not much", "its whatever", "who cares", "who cares?", "whats the point", "What's the point?", "what’s the point??", "why bother", "so what?", "does it even matter?", "idk, why bother?",
    "what for?", "what else is new?", "who knows", "what am i supposed to do?", "when has it ever?", "what's the point of even trying?", "who cares anymore?", "why bother trying lol?",
])
def test_statements_and_stock_rhetorical_questions_are_answers(message):
    assert fa.counts_as_answer(message)


@pytest.mark.parametrize("message", [
    "", "   ", "are you there?", "why are they on hold?", "can you reopen it?", "fine, you?", "why dont they want me?", "what time is it?", "who cares for the dog while i am away?",
    "what's the point of this function and how does it work?",
])
def test_real_questions_are_not(message):
    assert not fa.counts_as_answer(message)


@pytest.mark.parametrize("message", [
    "commit it", "ok push that", "yeah merge it", "can you check the logs", "please run it again", "lets continue", "reopen the plan", "so open a pr", "pr it", "summarize that", "could u fix this",
    "and delete the old one", "show me",
])
def test_a_request_for_work_is_not_an_answer_and_is_not_kept(message):
    assert not fa.counts_as_answer(message)
    db = seeded()
    assert fa.check(db, "sam", ASKED, message) is None and fa.load(db, "sam") == USUAL


@pytest.mark.parametrize("message", ["stop asking", "do whatever", "dont know", "look, whatever", "try telling that to me", "make it stop", "start of a bad week", "find out soon i guess", "used to be better", "yeah no", "nothing to add", "cant even read today", "nothing left to fix"])
def test_openers_a_low_person_might_use_are_still_answers(message):
    assert fa.counts_as_answer(message)


def test_flat_means_far_under_their_own_usual_once_there_is_enough_to_go_on():
    assert fa.is_flat(1, USUAL) and fa.is_flat(4, USUAL) and not fa.is_flat(5, USUAL) and not fa.is_flat(18, USUAL)          # a quarter of 18 is 4.5
    assert not fa.is_flat(1, [18] * (fa.MIN_SAMPLES - 1)) and not fa.is_flat(1, [])
    assert fa.is_flat(3, [8] * 20) and not fa.is_flat(4, [8] * 20)                                                             # never fewer than 3 words of room
    assert not fa.is_flat(1, [7] * 20)                                                                                         # someone brief has no flat answer
    assert fa.is_flat(10, [40] * 20) and not fa.is_flat(11, [40] * 20)
    assert (fa.MIN_SAMPLES, fa.SHARE, fa.FLOOR_WORDS, fa.MIN_USUAL, fa.KEEP) == (20, 0.25, 3, 8, 200)


def seeded(lengths=USUAL, username="sam"):
    db = FakeDB()
    db[fa.COLLECTION].insert_one({"username": username, "lengths": list(lengths)})
    return db


def test_a_flat_answer_gets_the_note_and_an_ordinary_one_does_not():
    db = seeded()
    got = fa.check(db, "sam", ASKED, "fine")
    assert got == fa.note() and "never mention it" in got and "Do not shrink to match them" in got and "do not press or ask why" in got
    assert fa.check(db, "sam", ASKED, "It was a long day but I got the report in and had a walk after dinner.") == ""
    assert fa.check(db, "sam", ASKED, "who cares?") == fa.note()


def test_only_word_counts_are_kept_for_that_person_after_judging():
    db = seeded([18] * 19)
    assert fa.check(db, "sam", ASKED, "fine") == ""                                      # the twentieth sample is not judged against itself
    assert fa.load(db, "sam") == [18] * 19 + [1]
    assert fa.check(db, "sam", ASKED, "ok then") == fa.note()
    stored = db[fa.COLLECTION].find_one({"username": "sam"})
    assert set(stored) <= {"_id", "username", "lengths"} and all(isinstance(n, int) for n in stored["lengths"])
    assert fa.load(db, "someone_else") == []


def test_the_history_is_bounded(monkeypatch):
    monkeypatch.setattr(fa, "KEEP", 3)
    db = FakeDB()
    for words in ("a", "a b", "a b c", "a b c d"):
        fa.check(db, "sam", ASKED, words)
    assert fa.load(db, "sam") == [2, 3, 4]


def test_what_is_not_an_answer_is_neither_judged_nor_kept(monkeypatch):
    db = seeded()
    assert fa.check(db, "sam", "Want me to apply that?", "no") is None
    assert fa.check(db, "sam", ASKED, "are you there?") is None and fa.check(db, "sam", ASKED, "") is None
    assert fa.check(None, "sam", ASKED, "fine") is None and fa.check(db, "", ASKED, "fine") is None
    monkeypatch.setenv("FLAT_ANSWER", "off")
    assert fa.check(db, "sam", ASKED, "fine") is None
    assert fa.load(db, "sam") == USUAL


def test_a_broken_database_never_breaks_the_reply():
    class Broken:
        def __getitem__(self, name):
            raise RuntimeError("down")

    assert fa.check(Broken(), "sam", ASKED, "fine") is None


def test_forget_everything_erases_it_and_the_counters_are_declared():
    assert fa.COLLECTION in memory_erase.ERASED_COLLECTIONS
    assert set(self_counters.FLAT_KEYS) == {"flat_answer_seen", "flat_answer_noted"} and set(self_counters.FLAT_KEYS) <= set(self_counters.KEYS)


def test_the_app_lets_it_act_only_in_conversation_outside_safety_goodbyes_card_picks_attachments_and_code_work():
    app = (ROOT / "app.py").read_text(encoding="utf-8").replace("\r\n", "\n")
    start = app.index("flat_answer.check, get_db(), username, previous_reply, question")
    gate = app[app.rindex("if (not is_guest_username(username)", 0, start): start]
    for condition in ('source_type == "conversational"', "risk_level == RISK_NONE", "not safety_plan.active", "not is_closing_message(question)", "support_pick is None", "not request.attachments",
                      "not previous_marks.get(code_outcomes.CODE_MARK)"):
        assert condition in gate, condition
    after = app[start: start + 500]
    assert 'tally(turn_counts, "flat_answer_seen")' in after and "emotional_context += _short" in after and 'tally(turn_counts, "flat_answer_noted")' in after


def test_nothing_about_a_message_is_logged():
    tree = ast.parse((ROOT / "backend" / "utils" / "flat_answer.py").read_text(encoding="utf-8"))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and n.func.value.id == "logger"]
    assert len(calls) == 1 and ast.unparse(calls[0].args[1]) == "type(problem).__name__"
