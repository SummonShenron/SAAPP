"""The list of things Sonic is wondering about someone (backend/utils/wonder_list.py): added from the weekly look, crossed off when answered, struck when they say so. Database and model are stand-ins;
the weekly look, the endpoints and the chat turns are the real code. The people and questions here are invented."""
import asyncio
import json
import pathlib
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend.components import sonic_changelog
from backend.tests import test_life_picture as picture_harness
from backend.tests.fake_runner_db import FakeDB
from backend.utils import life_picture as lp
from backend.utils import self_counters
from backend.utils import wonder_list as wl

world = picture_harness.world
life = picture_harness.life          # a real chat turn with a fake database
harness = picture_harness.harness
app_module = harness.app_module
ROOT = pathlib.Path(__file__).resolve().parents[2]

U = "u"
BOAT = "How did you end up restoring that old boat?"
LAKE = "What was it like growing up near the lake?"


def now():
    return datetime.now(timezone.utc)


def doc(**areas):
    return {"username": U, "areas": {name: {"status": "thin", "question": question} for name, question in areas.items()}}


def listed(*rows):
    """A document whose list already holds (id, area, text, state) rows."""
    return {"username": U, "areas": {}, "wonders": [{"id": i, "area": a, "text": t, "state": s, "added_at": now().isoformat(), **({"done_at": now().isoformat()} if s != wl.OPEN else {})} for i, a, t, s in rows]}


def texts(items, state=wl.OPEN):
    return [w["text"] for w in items if w.get("state", state) == state]


# --- the list itself ---------------------------------------------------------------------------------------------------------------

def test_a_drafted_question_is_listed_once_one_open_for_each_part():
    items = wl.sync(doc(joys=BOAT, origins=LAKE), now())
    assert texts(items) == [BOAT, LAKE] and len({w["id"] for w in items}) == 2
    have = {**doc(joys=BOAT, origins=LAKE), "wonders": items}
    assert wl.sync(have, now()) is None                                                      # nothing new: no write
    have["areas"]["joys"]["question"] = "What will you do with the boat once it floats?"
    assert wl.sync(have, now()) is None                                                      # that part already has an open one


def test_a_part_they_passed_on_and_a_question_already_closed_are_never_listed():
    passed = {"areas": {"joys": {"status": "declined", "question": BOAT}}}
    assert wl.sync(passed, now()) is None
    for state in (wl.DONE, wl.DROPPED):
        closed = {**listed(("w-1", "joys", BOAT, state)), "areas": {"joys": {"status": "thin", "question": "how did you END UP restoring that old boat??"}}}
        assert wl.sync(closed, now()) is None, state


def test_only_open_questions_close_and_old_closed_ones_are_trimmed():
    have = listed(("w-1", "joys", BOAT, wl.OPEN), ("w-2", "origins", LAKE, wl.DONE))
    assert wl.close(have, ["w-2", "nope"], wl.DROPPED, now()) is None
    items = wl.close(have, ["w-1"], wl.DONE, now())
    assert [(w["id"], w["state"]) for w in items] == [("w-1", "done"), ("w-2", "done")] and items[0]["done_at"]
    many = {"wonders": [{"id": f"w-{n}", "area": "joys", "text": f"q{n}?", "state": wl.DONE, "done_at": (now() - timedelta(days=100 - n)).isoformat()} for n in range(60)]
            + [{"id": "w-open", "area": "joys", "text": "open?", "state": wl.OPEN}]}
    kept = wl.close(many, ["w-open"], wl.DONE, now())
    assert len(kept) == wl.MAX_CLOSED_KEPT and kept[-1]["id"] == "w-open" and "w-0" not in {w["id"] for w in kept}


def test_the_page_sees_open_ones_and_the_last_crossed_off_never_struck_ones():
    have = listed(("w-1", "joys", BOAT, wl.OPEN), ("w-2", "origins", LAKE, wl.DROPPED))
    have["wonders"] += [{"id": f"d{n}", "area": "path", "text": f"q{n}?", "state": wl.DONE, "done_at": (now() - timedelta(days=30 - n)).isoformat()} for n in range(15)]
    seen = wl.view(have)
    assert [w["id"] for w in seen["open"]] == ["w-1"] and set(seen["open"][0]) == {"id", "text", "added_at"}
    assert len(seen["done"]) == wl.MAX_DONE_SHOWN and seen["done"][0]["id"] == "d14"
    assert LAKE not in json.dumps(seen)


def test_it_is_crossed_off_only_when_the_reply_really_asked_it():
    have = listed(("w-1", "joys", BOAT, wl.OPEN))
    assert wl.asked_one(have, "joys", "Nice one. So how did you end up restoring an old boat, of all things?") == "w-1"
    assert wl.asked_one(have, "joys", "You restore an old boat, nice. What do you cook on weekends?") is None          # said, not asked
    assert wl.asked_one(have, "origins", "How did you end up restoring that old boat?") is None
    assert wl.asked_one(listed(("w-1", "joys", BOAT, wl.DONE)), "joys", BOAT) is None


def test_the_weekly_look_may_only_cross_off_what_is_open():
    have = listed(("w-1", "joys", BOAT, wl.OPEN), ("w-2", "origins", LAKE, wl.DONE))
    assert wl.answered_ids({"answered": ["w-1", "w-2", "w-9", 3]}, have) == ["w-1"]
    assert wl.answered_ids({"answered": "w-1"}, have) == [] and wl.answered_ids(None, have) == []


@pytest.mark.parametrize("message", [
    "what are you wondering about me?", "What are you curious about with me", "what do you wonder about me", "what are you still wondering?", "what’s on your wonder list", "so what are you curious about?",
])
def test_asking_what_it_wonders_is_heard(message):
    assert wl.asks_about(message)


@pytest.mark.parametrize("message", ["", "what are you curious about in this codebase?", "i was wondering about the weather", "what were you wondering about the bug"])
def test_other_questions_are_not(message):
    assert not wl.asks_about(message)


def test_the_reply_is_given_the_real_list_or_told_it_is_empty():
    block = wl.chat_block(listed(("w-1", "joys", BOAT, wl.OPEN), ("w-2", "origins", LAKE, wl.DROPPED)))
    assert f"- {BOAT}" in block and LAKE not in block and "nothing that is not on it" in block
    assert "empty right now" in wl.chat_block({}) and "do not invent a list" in wl.chat_block({})


# --- kept with the person ----------------------------------------------------------------------------------------------------------

def stored(db):
    return lp.load(db, U).get("wonders") or []


def with_doc(document):
    db = FakeDB()
    db[lp.COLLECTION].insert_one(document)
    return db


def test_looking_at_the_list_takes_in_what_was_already_drafted():
    db = with_doc(doc(joys=BOAT))
    assert [w["text"] for w in lp.wonder_view(db, U)["open"]] == [BOAT] and texts(stored(db)) == [BOAT]
    assert lp.wonder_view(None, U) == {"open": [], "done": []}


def test_striking_a_question_hides_it_and_only_theirs_can_be_struck():
    db = with_doc(doc(joys=BOAT))
    wonder_id = lp.wonder_view(db, U)["open"][0]["id"]
    assert lp.wonder_drop(db, "someone-else", wonder_id) is False
    assert lp.wonder_drop(db, U, wonder_id) is True and lp.wonder_view(db, U) == {"open": [], "done": []}
    assert lp.wonder_drop(db, U, wonder_id) is False and lp.wonder_drop(None, U, wonder_id) is False


def test_the_asked_question_stays_listed_and_is_the_one_asked_again():
    db = with_doc(doc(joys=BOAT))
    lp.record_asked(db, U, "joys", now(), unprompted=False)          # the drafted copy is used up
    document = lp.load(db, U)
    assert texts(stored(db)) == [BOAT] and "question" not in document["areas"]["joys"]
    assert lp.question_for(document, "joys") == BOAT


def test_passing_on_a_part_strikes_its_question():
    db = with_doc(doc(joys=BOAT, origins=LAKE))
    lp.wonder_view(db, U)
    lp.decline(db, U, "joys")
    assert [w["text"] for w in lp.wonder_view(db, U)["open"]] == [LAKE] and texts(stored(db), wl.DROPPED) == [BOAT]


def look(db, answer, facts=("Is building a boat",), prompts=None, moment=None, during=None):
    async def invoke(prompt):
        if prompts is not None:
            prompts.append(prompt)
        if during:
            during()
        return SimpleNamespace(content=json.dumps(answer))

    notes = [SimpleNamespace(fact=f, category="project", updated_at="2026-01-01", active=True) for f in facts]
    return asyncio.run(lp.refresh(U, now=moment, invoke=invoke, get_db_fn=lambda: db, load_facts=lambda u: notes))


@pytest.fixture()
def counted(monkeypatch):
    seen = {}

    def record(counts, *a, **k):
        for key, value in counts.items():
            seen[key] = seen.get(key, 0) + value

    monkeypatch.setattr(self_counters, "record_turn_counts", record)
    monkeypatch.setattr(app_module, "record_turn_counts", record)
    return seen


def test_the_weekly_look_adds_new_ones_and_crosses_off_what_is_answered(counted):
    db = with_doc(listed(("w-1", "joys", BOAT, wl.OPEN), ("w-2", "path", "Who taught you to sail?", wl.DROPPED)))
    prompts = []
    assert look(db, {"areas": {"joys": {"status": "known", "question": "What will you do once it floats?"}, "origins": {"status": "thin", "question": LAKE}}, "answered": ["w-1"]}, prompts=prompts) is True
    assert f"- w-1: {BOAT}" in prompts[0] and "- Who taught you to sail?" in prompts[0].split("Never write any of these again")[1]
    assert [(w["text"], w["state"]) for w in stored(db)] == [
        (BOAT, "done"), ("Who taught you to sail?", "dropped"), ("What will you do once it floats?", "open"), (LAKE, "open")]
    assert counted == {"picture_refreshed": 1, "wonder_crossed": 1, "wonder_added": 2}


def test_an_answer_with_only_crossings_off_still_counts(counted):
    db = with_doc(listed(("w-1", "joys", BOAT, wl.OPEN)))
    assert look(db, {"areas": {}, "answered": ["w-1"]}) is True
    assert texts(stored(db), wl.DONE) == [BOAT] and counted == {"picture_refreshed": 1, "wonder_crossed": 1}


def test_a_question_struck_while_the_model_was_working_stays_struck(counted):
    db = with_doc(listed(("w-1", "joys", BOAT, wl.OPEN)))
    look(db, {"areas": {"origins": {"status": "thin", "question": LAKE}}}, during=lambda: lp.wonder_drop(db, U, "w-1"))
    assert [(w["text"], w["state"]) for w in stored(db)] == [(BOAT, "dropped"), (LAKE, "open")]
    assert counted["wonder_added"] == 1


# --- the page's two calls ------------------------------------------------------------------------------------------------------------

def user(name):
    return {"sub": name}


@pytest.fixture()
def page(monkeypatch):
    db = with_doc(doc(joys=BOAT))
    level = {"value": "balanced"}
    monkeypatch.setattr(app_module, "get_db", lambda: db)
    monkeypatch.setattr(app_module, "get_user_settings_bundle", lambda name: {"profile": {}})
    monkeypatch.setattr(app_module.clarify_utils, "level_of", lambda profile: level["value"])
    return SimpleNamespace(db=db, level=level)


def test_the_page_reads_the_list_and_says_when_it_is_not_being_added_to(page):
    seen = asyncio.run(app_module.list_wonders(user(U)))
    assert seen["on"] and seen["asking"] and [w["text"] for w in seen["open"]] == [BOAT]
    page.level["value"] = app_module.clarify_utils.LESS
    assert asyncio.run(app_module.list_wonders(user(U)))["asking"] is False


def test_a_guest_or_a_switched_off_feature_gets_nothing(page, monkeypatch):
    off = {"on": False, "asking": False, "open": [], "done": []}
    assert asyncio.run(app_module.list_wonders(user("guest"))) == off
    monkeypatch.setenv("LIFE_PICTURE", "false")
    assert asyncio.run(app_module.list_wonders(user(U))) == off


def test_dont_ask_me_this_strikes_and_counts(page, counted):
    wonder_id = asyncio.run(app_module.list_wonders(user(U)))["open"][0]["id"]
    assert asyncio.run(app_module.drop_wonder(wonder_id, user(U))) == {"status": "dropped", "id": wonder_id}
    assert counted == {"wonder_dropped": 1}
    with pytest.raises(HTTPException) as missing:
        asyncio.run(app_module.drop_wonder(wonder_id, user(U)))
    assert missing.value.status_code == 404 and counted == {"wonder_dropped": 1}


def test_striking_is_for_members_only():
    source = (ROOT / "app.py").read_text(encoding="utf-8")
    assert "async def drop_wonder(wonder_id: str, current_user = Depends(get_member_user)):" in source


# --- real chat turns -------------------------------------------------------------------------------------------------------------------

def give(life, document):
    life.db[lp.COLLECTION].insert_one({**document, "username": harness.USER, "refreshed_at": now().isoformat()})


def their_list(life):
    return lp.load(life.db, harness.USER).get("wonders") or []


def test_asking_in_chat_gives_the_reply_the_real_list(life):
    give(life, doc(joys=BOAT))
    asyncio.run(harness.turn("what are you wondering about me?"))
    assert "This is your real list" in life.voice.prompts[0] and f"- {BOAT}" in life.voice.prompts[0]
    assert life.world.counts["wonder_asked_about"] == 1


def test_an_ordinary_message_is_not_given_the_list(life):
    give(life, doc(joys=BOAT))
    asyncio.run(harness.turn("the weather turned cold this week"))
    assert all("This is your real list" not in p for p in life.voice.prompts) and "wonder_asked_about" not in life.world.counts


def test_answering_the_question_it_asked_crosses_it_off(life):
    class Boat(harness.Voice):
        async def astream(self, prompt):
            self.prompts.append(str(prompt))
            yield SimpleNamespace(content="Gladly. How did you end up restoring that old boat?")

    give(life, {"areas": {"joys": {"status": "thin", "question": BOAT}, **{a[0]: {"status": "declined"} for a in lp.AREAS if a[0] != "joys"}}})
    life.monkeypatch.setattr(app_module, "get_stream_llm", lambda *a, **k: Boat())

    async def talk():
        await harness.turn(picture_harness.INVITE)
        assert [(w["text"], w["state"]) for w in their_list(life)] == [(BOAT, "open")]
        await harness.turn("my grandfather left it to me in pieces and I couldn't bear to scrap it")

    asyncio.run(talk())
    assert [(w["text"], w["state"]) for w in their_list(life)] == [(BOAT, "done")]
    assert life.world.counts["wonder_crossed"] == 1


# --- the two ends ----------------------------------------------------------------------------------------------------------------------

def test_the_counters_changelog_and_page_know_about_it():
    assert {"wonder_added", "wonder_crossed", "wonder_dropped", "wonder_asked_about"} <= self_counters.KEYS
    entry = next(e for e in sonic_changelog.CHANGELOG if e["id"] == "wonder_list")
    assert len(entry["line"]) <= 260
    api = (ROOT / "local" / "src" / "api.ts").read_text(encoding="utf-8")
    assert "/api/memory/wonders`" in api and "/api/memory/wonders/${" in api
    assert "<WonderList key={cleared} />" in (ROOT / "local" / "src" / "pages" / "Memory.tsx").read_text(encoding="utf-8")
