"""Corrections mined from saved conversations (backend/utils/correction_mining.py) and the script that reviews and saves them (backend/evals/mine_corrections.py).
Messages have the shape the app really stores ({type, content, mood, reply_stamp...}: backend/utils/app_utils.py _serialize_messages); the database is the small in-memory one. No model, no network."""
import ast
import json
import pathlib

import pytest

from backend.evals import mine_corrections as mc
from backend.tests.fake_kb_db import Db
from backend.utils import correction_mining as cm
from backend.utils import reply_stamp, training_pairs as tp

ROOT = pathlib.Path(__file__).resolve().parents[2]
OWNER = "owner@example.com"
STAMP = reply_stamp.build("lite", "default", "auto", ["ex_one"], ["note_one"])
ASK = "can you help me write the retry logic for the upload client"
BAD = "Retries are a good idea in general. You could add a loop around the call and wait a little between attempts."
FIX = "Here is a version that retries the upload three times with a growing wait, and gives up with the last error."


def human(text, **extra):
    return {"type": "human", "content": text, "mood": "neutral", **extra}


def ai(text, **extra):
    return {"type": "ai", "content": text, **extra}


def thread(correction="no, i meant the download client not the upload one", tail=()):
    return [human(ASK), ai(BAD, **{reply_stamp.KEY: STAMP}), human(correction), ai(FIX), *tail]


@pytest.fixture(autouse=True)
def _switch(monkeypatch):
    monkeypatch.setenv(tp.ACCOUNT_ENV, OWNER)


# ---- what a correction sounds like -----------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "no, i meant the download client", "No I meant the other one", "nope that's not it", "that's not what I asked for", "That is not right", "not what i meant", "wrong, it is the second file", "that's wrong",
    "i meant the second one", "I said the download client", "i didn't ask for tests", "you misunderstood me", "try again", "no.", "Nope", "not quite, i want it shorter", "incorrect",
])
def test_a_message_that_says_the_reply_missed_is_a_correction(text):
    assert cm.is_correction(text), text


@pytest.mark.parametrize("text", [
    "no thanks", "no worries", "no problem at all", "no, i'm good", "no rush on this", "no need to apologise", "no that's great, thanks", "no it's fine", "i think the wrong one is the first", "can you try again later maybe",
    "yes that works", "thanks, that helps", "now do the download client", "", "   ", None, "I know that's not it but ok",
])
def test_thanks_new_requests_and_talk_about_other_things_are_not(text):
    assert not cm.is_correction(text), text


# ---- finding a pair --------------------------------------------------------------------------------------------------------------------------------------

def test_a_correction_after_a_reply_and_a_new_reply_is_one_candidate_with_everything_a_reviewer_needs():
    earlier = [human("hi"), ai("Hello, what are you working on today?")]
    found, left_out = cm.mine("s1", earlier + thread())
    assert left_out == {} and len(found) == 1
    (item,) = found
    assert item["id"] == cm.mine_id("s1", 4) and item["seq"] == 4 and item["session_id"] == "s1" and item["pool"] == tp.pool_of("s1")
    assert (item["asked"], item["rejected"], item["correction"], item["revised"]) == (ASK, BAD, "no, i meant the download client not the upload one", FIX)
    assert item["history"] == [{"role": "user", "text": "hi"}, {"role": "sonic", "text": "Hello, what are you working on today?"}, {"role": "user", "text": ASK}]
    assert item["after"] == "ended" and item["voice"] == reply_stamp.clean(STAMP)


def test_a_conversation_that_went_on_afterwards_is_marked_so_and_the_id_is_stable():
    found, _ = cm.mine("s1", thread(tail=[human("great, now the tests"), ai("Sure. " + "x" * 60)]))
    assert found[0]["after"] == "continued" and found[0]["id"] == cm.mine_id("s1", 2) == cm.mine_id("s1", 2) != cm.mine_id("s2", 2)


def test_a_correction_must_come_at_the_start_of_the_message_and_not_deep_inside_a_long_one():
    assert cm.is_correction("not what i meant at all")
    assert not cm.is_correction("so i went through everything we talked about earlier with the team and wrote it all down in one long note, and honestly it is not what i meant to say")
    (item,), _ = cm.mine("s3", thread())
    assert item["pool"] == "eval" == tp.pool_of("s3"), "the held-out pool is decided by the conversation, the same rule the pairs use"
    (other,), _ = cm.mine("s1", thread())
    assert other["pool"] == "train" == tp.pool_of("s1")


def test_the_history_a_pair_carries_is_capped():
    long_start = [m for n in range(20) for m in (human(f"question {n}"), ai(f"answer number {n} " + "y" * 50))]
    (item,), _ = cm.mine("s1", long_start + thread())
    assert len(item["history"]) == cm.HISTORY_MESSAGES == 12
    assert item["history"][-1] == {"role": "user", "text": ASK} and item["history"][0] == {"role": "sonic", "text": "answer number 14 " + "y" * 50}


@pytest.mark.parametrize("build,reason", [
    (lambda: [human(ASK, attachments=[{"name": "a.png"}]), ai(BAD), human("no, i meant the other"), ai(FIX)], "files"),
    (lambda: [human(ASK), ai(BAD, kb_images=["x"]), human("no, i meant the other"), ai(FIX)], "files"),
    (lambda: [human(ASK, mood="frustrated"), ai(BAD), human("no, i meant the other"), ai(FIX)], "low_moment"),
    (lambda: [human(ASK), ai(BAD), human("no, i meant the other", mood="low"), ai(FIX)], "low_moment"),
    (lambda: [human("i feel like i could just disappear, but can you help with the retry logic"), ai(BAD), human("no, i meant the other"), ai(FIX)], "low_moment"),
    (lambda: [human(ASK), ai("Sure."), human("no, i meant the other"), ai(FIX)], "short"),
    (lambda: [human(ASK), ai(BAD), human("no, i meant the other"), ai("Ok.")], "short"),
    (lambda: [human(ASK), ai("x" * 7000), human("no, i meant the other"), ai(FIX)], "long_reply"),
    (lambda: [human(ASK), ai(BAD), human("no, i meant the download client. " + "and then " * 60), ai(FIX)], "long_correction"),
    (lambda: [human(ASK), ai(BAD), human("no, i meant the other"), ai(BAD + " ")], "alike"),
    (lambda: [human(ASK), ai(BAD), human("no, i meant the other"), ai(FIX), human("no, that's not it either"), ai("Another try " + "z" * 60)], "corrected_again"),
])
def test_what_is_left_out_is_counted_by_reason_and_never_shown(build, reason):
    found, left_out = cm.mine("s1", build())
    assert found == [] and left_out == {reason: 2 if reason == "corrected_again" else 1}, "a chain of two corrections is two pairs left out: the first was not settled, the second answered a correction"


def test_a_conversation_with_a_distressed_message_gives_nothing_even_where_the_correction_is_far_from_it():
    messages = [human("rough week, i can't cope with any of it", mood="distressed"), ai("I'm here. Want to talk about it?")] + thread()
    assert cm.mine("s1", messages) == ([], {"low_conversation": 1})
    assert cm.mine("s1", messages[:2]) == ([], {}), "nothing to report when there was no correction anyway"


def test_only_a_person_message_after_a_reply_counts_and_the_four_messages_must_alternate():
    assert cm.mine("s1", [human(ASK), human("no, i meant the other"), ai(FIX)])[0] == []
    assert cm.mine("s1", [ai(BAD), human("no, i meant it"), ai(FIX)])[0] == []
    assert cm.mine("s1", [human(ASK), ai(BAD), human("no, i meant the other")])[0] == [], "no reply after the correction yet"
    assert cm.mine("s1", [human(ASK), ai(BAD), ai(BAD), human("no, i meant the other"), ai(FIX)])[0] == []
    assert cm.mine("s1", [human(ASK), ai(BAD), {"type": "system", "content": "x"}, human("no, i meant the other"), ai(FIX)])[0][0]["asked"] == ASK


def test_odd_input_never_raises():
    assert cm.mine(None, None) == ([], {})
    assert cm.mine("s1", [None, 5, {"type": "human"}, {"type": "ai", "content": None}, {"content": "x"}])[0] == []
    assert cm.mine("s1", [human(ASK), ai(BAD), human(None), ai(FIX)])[0] == []


def test_the_prompt_of_a_mined_pair_is_the_saved_conversation_as_plain_text():
    assert cm.render_history([{"role": "user", "text": "hi"}, {"role": "sonic", "text": "hello"}, {"role": "user", "text": ASK}]) == f"User: hi\n\nSonic: hello\n\nUser: {ASK}"
    assert cm.KIND == "history_only" and cm.render_history([]) == ""


# ---- the review file and the script ------------------------------------------------------------------------------------------------------------------------

def world():
    db = Db()
    db["conversations"].docs.extend([
        {"username": OWNER, "session_id": "c1", "messages": thread()},
        {"username": OWNER, "session_id": "c2", "messages": [human("hello"), ai("hi there, what can I do for you today?")]},
        {"username": OWNER, "session_id": "c3", "messages": [human("rough week", mood="distressed"), ai("I'm here.")] + thread()},
        {"username": "someone@else.com", "session_id": "c4", "messages": thread()},
    ])
    return db


def test_find_adds_only_this_accounts_candidates_as_pending_and_returns_counts_not_words(tmp_path):
    path = tmp_path / "out" / mc.FILE_NAME
    summary = mc.find(world(), OWNER, path)
    assert summary == {"conversations": 3, "added": 1, "total": 1, "pending": 1, "left_out": {"low_conversation": 1}}
    assert ASK not in json.dumps(summary)
    (item,) = mc.read_items(path)
    assert item["session_id"] == "c1" and item["decision"] == mc.PENDING


def test_a_second_find_adds_nothing_and_keeps_what_the_person_decided(tmp_path):
    path = tmp_path / mc.FILE_NAME
    db = world()
    mc.find(db, OWNER, path)
    items = mc.read_items(path)
    items[0]["decision"] = mc.APPROVED
    mc.write_items(path, items)
    again = mc.find(db, OWNER, path)
    assert again["added"] == 0 and again["total"] == 1 and again["pending"] == 0 and mc.read_items(path)[0]["decision"] == mc.APPROVED


def test_a_damaged_line_in_the_file_is_skipped_and_a_missing_file_is_empty(tmp_path):
    path = tmp_path / mc.FILE_NAME
    assert mc.read_items(path) == []
    path.write_text('{"id": "a", "decision": "pending"}\nnot json\n[1]\n{"no_id": 1}\n', encoding="utf-8")
    assert [i["id"] for i in mc.read_items(path)] == ["a"]


def test_review_shows_each_pending_one_and_saves_after_every_answer(tmp_path):
    path = tmp_path / mc.FILE_NAME
    db = world()
    db["conversations"].docs.append({"username": OWNER, "session_id": "c5", "messages": thread("nope that's not what i meant")})
    db["conversations"].docs.append({"username": OWNER, "session_id": "c6", "messages": thread("wrong, i meant the download client")})
    mc.find(db, OWNER, path)
    answers, shown = iter(["x", "a", "d", "q"]), []

    class Out:
        def write(self, text):
            shown.append(text)

    saved_midway = []

    def ask(prompt):
        saved_midway.append([i["decision"] for i in mc.read_items(path)])
        return next(answers)

    result = mc.review(path, ask=ask, out=Out())
    assert result == {mc.APPROVED: 1, mc.DROPPED: 1, "left": 1}
    assert [i["decision"] for i in mc.read_items(path)] == [mc.APPROVED, mc.DROPPED, mc.PENDING]
    assert saved_midway[2] == [mc.APPROVED, mc.PENDING, mc.PENDING], "the file already held the first answer when the second was asked"
    text = "".join(shown)
    assert "FIRST REPLY (rejected)" in text and BAD in text and FIX in text and "would have been a fine answer to your first message alone" in text


def test_quit_stops_at_once_and_leaves_the_rest_pending(tmp_path):
    path = tmp_path / mc.FILE_NAME
    db = world()
    db["conversations"].docs.append({"username": OWNER, "session_id": "c5", "messages": thread("nope that's not what i meant")})
    mc.find(db, OWNER, path)
    asked = []
    result = mc.review(path, ask=lambda prompt: asked.append(prompt) or "q", out=type("O", (), {"write": lambda self, t: None})())
    assert len(asked) == 1 and result == {mc.APPROVED: 0, mc.DROPPED: 0, "left": 2}


def test_skip_leaves_it_pending_and_a_run_with_nothing_pending_does_nothing(tmp_path):
    path = tmp_path / mc.FILE_NAME
    mc.find(world(), OWNER, path)
    assert mc.review(path, ask=lambda prompt: "s", out=type("O", (), {"write": lambda self, t: None})()) == {mc.APPROVED: 0, mc.DROPPED: 0, "left": 1}
    assert mc.review(tmp_path / "none.jsonl", ask=lambda prompt: "a") == {mc.APPROVED: 0, mc.DROPPED: 0, "left": 0}


def approve_all(path):
    items = mc.read_items(path)
    for item in items:
        item["decision"] = mc.APPROVED
    mc.write_items(path, items)


def test_import_saves_only_approved_ones_as_pairs_with_the_limits_marked_and_never_twice(tmp_path):
    path = tmp_path / mc.FILE_NAME
    db = world()
    db["conversations"].docs.append({"username": OWNER, "session_id": "c5", "messages": thread("nope that's not what i meant")})
    mc.find(db, OWNER, path)
    items = mc.read_items(path)
    items[0]["decision"] = mc.APPROVED
    items[1]["decision"] = mc.DROPPED
    items.append({**items[0], "id": "pending-one", "session_id": "c9", "decision": mc.PENDING})
    mc.write_items(path, items)
    assert mc.import_approved(db, OWNER, path) == {"saved": 1, "refused": 0, "already_saved": 0, "approved_total": 1}
    (pair,) = db[tp.COLLECTION].docs
    assert (pair["check"], pair["session_id"], pair["rejected"], pair["revised"], pair["asked"], pair["model"], pair["username"]) == (
        "mined_correction", "c1", BAD, FIX, "no, i meant the download client not the upload one", "", OWNER)
    assert pair["prompt"] == f"User: {ASK}" and pair["pool"] == tp.pool_of("c1") and pair["schema_version"] == tp.SCHEMA_VERSION
    assert pair["context"] == {"mine_id": items[0]["id"], "prompt_kind": "history_only", "source": "history", "after": "ended", "voice": reply_stamp.clean(STAMP)}
    assert mc.read_items(path)[0]["imported"] is True and not mc.read_items(path)[1].get("imported")
    assert mc.import_approved(db, OWNER, path) == {"saved": 0, "refused": 0, "already_saved": 0, "approved_total": 1} and len(db[tp.COLLECTION].docs) == 1


def test_a_pair_already_in_the_database_is_not_saved_again_even_if_the_file_lost_its_mark(tmp_path):
    path = tmp_path / mc.FILE_NAME
    db = world()
    mc.find(db, OWNER, path)
    approve_all(path)
    mc.import_approved(db, OWNER, path)
    items = mc.read_items(path)
    items[0].pop("imported")
    mc.write_items(path, items)
    assert mc.import_approved(db, OWNER, path) == {"saved": 0, "refused": 0, "already_saved": 1, "approved_total": 1} and len(db[tp.COLLECTION].docs) == 1


def test_import_saves_nothing_for_another_account_or_with_the_switch_off(tmp_path, monkeypatch):
    path = tmp_path / mc.FILE_NAME
    db = world()
    mc.find(db, OWNER, path)
    approve_all(path)
    monkeypatch.setenv(tp.ACCOUNT_ENV, "someone@else.com")
    assert mc.import_approved(db, OWNER, path)["refused"] == 1 and db[tp.COLLECTION].docs == [] and not mc.read_items(path)[0].get("imported")
    monkeypatch.delenv(tp.ACCOUNT_ENV)
    assert mc.import_approved(db, OWNER, path)["saved"] == 0 and db[tp.COLLECTION].docs == []


def test_the_command_line_needs_a_name_and_the_import_needs_the_switch(tmp_path, monkeypatch, capsys):
    from backend.utils import db_utils

    monkeypatch.setattr(db_utils, "get_db", lambda: world())
    out = str(tmp_path)
    assert mc.main(["find", "--out", out]) == 2
    monkeypatch.delenv(tp.ACCOUNT_ENV)
    assert mc.main(["import", "--username", OWNER, "--out", out]) == 2 and not (tmp_path / mc.FILE_NAME).exists()
    assert mc.main(["find", "--username", OWNER, "--out", out]) == 0
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1]) == {"conversations": 3, "added": 1, "total": 1, "pending": 1, "left_out": {"low_conversation": 1}}
    monkeypatch.setattr(db_utils, "get_db", lambda: None)
    assert mc.main(["find", "--username", OWNER, "--out", out]) == 2


# ---- what must not happen ----------------------------------------------------------------------------------------------------------------------------------

def test_the_finder_logs_and_prints_nothing_and_the_script_prints_only_counts_apart_from_the_review_screen():
    finder = ast.parse((ROOT / "backend/utils/correction_mining.py").read_text(encoding="utf-8"))
    assert not [n for n in ast.walk(finder) if isinstance(n, ast.Name) and n.id in ("print", "logger", "logging")]
    script = (ROOT / "backend/evals/mine_corrections.py").read_text(encoding="utf-8")
    assert "logging" not in script and "logger" not in script
    prints = [n for n in ast.walk(ast.parse(script)) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "print"]
    assert all("file=out" in ast.unparse(p) or "file=sys.stderr" in ast.unparse(p) or "json.dumps" in ast.unparse(p) for p in prints), [ast.unparse(p) for p in prints]


def test_no_model_is_called_and_the_review_folder_is_never_committed():
    script = (ROOT / "backend/evals/mine_corrections.py").read_text(encoding="utf-8")
    assert "llm" not in script.lower() and "get_stream_llm" not in script
    assert "training_review/" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
