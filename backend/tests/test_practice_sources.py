"""The kept source of a piece written bar by bar (backend/utils/practice_sources.py) and how make_practice_tab changes some bars of it (based_on) or reads them (action show). Done means: changing bars 5 to 8 in a
later message leaves every other bar identical, shown by comparing the sources. No model, no real database (FakeDB)."""
import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest

from backend.services import practice_tab_service as svc
from backend.tests.fake_runner_db import FakeDB
from backend.utils import llm_turns, self_counters
from backend.utils import practice_patterns as pp
from backend.utils import practice_sources as src
from backend.utils import practice_tabs as pt

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
BAR = "2:8b q. 2:8 e 2:5 e 3:7 e 3:5~ q"
HARDER = "1:5 s d 1:8 s u 2:5 s d 2:8 s u 2:5 s d 2:8 s u 3:5 s d 3:7 s u 3:5 s d 3:7 s u 4:7 s d 4:5 s u 3:7 s d 3:5 s u 4:5 s d 4:7 s u"


def eight_bar_solo(**extra):
    bars = [{"chord": "Am", "section": "Verse", "notes": BAR}, {"chord": "F", "notes": BAR.replace("2:8b", "2:10b")}, {"chord": "C", "like": 1, "shift": 3}, {"chord": "G", "like": 2},
            {"chord": "Am", "notes": BAR}, {"chord": "F", "like": 5}, {"chord": "C", "notes": BAR.replace("3:7", "3:9")}, {"chord": "G", "like": 7}]
    return {"kind": "solo", "title": "Night Solo", "key": "A", "scale": "minor pentatonic", "tempo": 100, "bars": bars, **extra}


@pytest.fixture()
def db():
    return FakeDB()


@pytest.fixture()
def counted(monkeypatch):
    written = []
    monkeypatch.setattr(self_counters, "record_turn_counts", lambda counts, *a, **k: written.append(counts))
    return written


@pytest.fixture()
def served(monkeypatch, db):
    monkeypatch.setattr(svc, "get_db", lambda: db)
    return db


def call(request, username="jack"):
    async def go():
        llm_turns._current.set(llm_turns.Turn())
        return await svc.make_practice_tab(request, username)

    return asyncio.run(go())


def kept(db, username="jack"):
    return [json.loads(r["text"]) for r in db[src.COLLECTION].find({"username": username, "kind": src.SOURCE})]


# ---- keeping ---------------------------------------------------------------------------------------------------------------------------------------------------------

def test_the_bars_of_a_solo_are_kept_as_written_numbered_in_order_with_only_the_fields_a_bar_takes(db):
    request = eight_bar_solo(save=True, events=["3:5 q"])
    request["bars"][0]["junk"] = "x"
    title = src.remember(db, "jack", request, now=NOW)
    assert title == "Night Solo"
    (source,) = kept(db)
    assert set(source) == {"kind", "title", "key", "scale", "tempo", "bars"} and source["kind"] == "solo" and source["tempo"] == 100
    assert [b["n"] for b in source["bars"]] == list(range(1, 9)) and "junk" not in source["bars"][0] and source["bars"][2] == {"chord": "C", "like": 1, "shift": 3, "n": 3}


def test_the_same_title_replaces_the_older_source_and_counts_up_and_a_person_keeps_at_most_twenty_newest_first(db):
    src.remember(db, "jack", eight_bar_solo(), now=NOW)
    src.remember(db, "jack", eight_bar_solo(title="  night   SOLO "), now=NOW + timedelta(minutes=1))
    rows = db[src.COLLECTION].find({"username": "jack", "kind": src.SOURCE})
    assert len(rows) == 1 and rows[0]["rev"] == 2 and rows[0]["created_at"] == NOW.isoformat() and rows[0]["updated_at"] == (NOW + timedelta(minutes=1)).isoformat()
    for number in range(25):
        src.remember(db, "jack", eight_bar_solo(title=f"Piece {number}"), now=NOW + timedelta(minutes=2 + number))
    names = src.titles(db, "jack")
    assert len(names) == src.MAX_SOURCES == 20 and names[0] == "Piece 24" and "Night Solo" not in names and "Piece 5" in names and "Piece 4" not in names


def test_a_source_is_private_to_its_owner_and_nothing_is_kept_without_one(db):
    src.remember(db, "jack", eight_bar_solo(), now=NOW)
    assert src.titles(db, "someone else") == [] and src.remember(db, "", eight_bar_solo()) is None and src.remember(None, "jack", eight_bar_solo()) is None
    with pytest.raises(pt.PracticeTabError, match="no kept piece is called 'night solo'"):
        src.source_for(db, "someone else", "night solo")
    assert src.source_for(db, "jack", "NIGHT  solo")["title"] == "Night Solo"
    with pytest.raises(pt.PracticeTabError, match="signed-in"):
        src.source_for(db, "", "night solo")


def test_a_piece_too_big_to_keep_is_not_kept_and_not_an_error(db):
    huge = eight_bar_solo()
    huge["bars"] = [{"notes": BAR + " " + "x" * 1900} for _ in range(64)]
    assert src.remember(db, "jack", huge) is None and src.titles(db, "jack") == []


def test_a_missing_piece_says_which_are_kept_and_that_an_old_tab_has_no_source(db):
    src.remember(db, "jack", eight_bar_solo(), now=NOW)
    with pytest.raises(pt.PracticeTabError) as problem:
        src.source_for(db, "jack", "other")
    assert "Pieces kept: Night Solo." in str(problem.value) and "has no source to change bar by bar" in str(problem.value)
    with pytest.raises(pt.PracticeTabError, match="No piece is kept yet"):
        src.source_for(db, "nobody", "x")


# ---- changing some bars ----------------------------------------------------------------------------------------------------------------------------------------------

def test_only_the_bars_sent_change_every_other_bar_is_the_same_string_and_the_copies_of_a_changed_bar_are_named(db):
    src.remember(db, "jack", eight_bar_solo(), now=NOW)
    before = src.source_for(db, "jack", "night solo")
    merged, changed, copies = src.merge(before, {"based_on": "night solo", "bars": [{"n": 5, "notes": HARDER, "chord": "Am"}, {"n": 7, "notes": HARDER}]})
    assert changed == [5, 7] and copies == [6, 8], "bar 6 is like 5 and bar 8 is like 7"
    for number in (1, 2, 3, 4):
        assert merged["bars"][number - 1] == before["bars"][number - 1]
    assert merged["bars"][4]["notes"] == HARDER and merged["bars"][6]["notes"] == HARDER and merged["bars"][5] == before["bars"][5] and merged["title"] == "Night Solo" and merged["tempo"] == 100
    again, _, _ = src.merge(before, {"bars": [{"n": 5, "notes": HARDER}], "tempo": 120, "title": "Night Solo 2"})
    assert again["tempo"] == 120 and again["title"] == "Night Solo 2" and before["tempo"] == 100, "the kept source itself is never changed by a merge"


def test_a_copy_of_a_copy_of_a_changed_bar_changes_too_and_a_changed_bar_that_is_itself_a_copy_is_not_listed_twice():
    source = {"title": "T", "bars": [{"n": 1, "notes": BAR}, {"n": 2, "like": 1}, {"n": 3, "like": 2, "shift": 1}, {"n": 4, "like": 1}]}
    merged, changed, copies = src.merge(source, {"bars": [{"n": 1, "notes": HARDER}]})
    assert changed == [1] and copies == [2, 3, 4]
    merged, changed, copies = src.merge(source, {"bars": [{"n": 1, "notes": HARDER}, {"n": 3, "notes": BAR}]})
    assert changed == [1, 3] and copies == [2, 4]


def test_a_bar_can_be_added_at_the_end_but_not_with_a_gap_and_a_changed_bar_needs_its_number():
    source = {"title": "T", "bars": [{"n": 1, "notes": BAR}]}
    assert len(src.merge(source, {"bars": [{"n": 2, "notes": BAR}]})[0]["bars"]) == 2
    for bad in ({"n": 3, "notes": BAR}, {"notes": BAR}, {"n": 0, "notes": BAR}, {"n": "five", "notes": BAR}, "2:5 q"):
        with pytest.raises(pt.PracticeTabError, match="a changed bar needs n"):
            src.merge(source, {"bars": [bad]})
    with pytest.raises(pt.PracticeTabError, match="a solo is at most 64 bars"):
        src.merge({"bars": [{"n": i, "notes": BAR} for i in range(1, 65)]}, {"bars": [{"n": 65, "notes": BAR}]})
    with pytest.raises(pt.PracticeTabError, match="not an argument when changing a kept piece"):
        src.merge(source, {"bars": [{"n": 1, "notes": BAR}], "events": ["3:5 q"], "strings": 4})
    with pytest.raises(pt.PracticeTabError, match="give the changed bars as a list"):
        src.merge(source, {"bars": "bar 1"})


def test_show_text_lists_the_bars_as_written_with_chords_sections_and_copies_and_cuts_a_long_one():
    source = src.source_of(eight_bar_solo())
    text = src.show_text(source)
    assert text.splitlines()[0] == "Night Solo: 8 bars, tempo 100, key A, scale minor pentatonic"
    assert f"bar 1 [Am] (Verse): {BAR}" in text and "bar 3 [C]: like 1 shift 3" in text and "bar 4 [G]: like 2" in text
    assert src.show_text(source, 5, 6).splitlines()[1:] == [f"bar 5 [Am]: {BAR}", "bar 6 [F]: like 5"]
    assert len(src.show_text(source, "7", None).splitlines()) == 3 and len(src.show_text(source, 99, 100).splitlines()) == 2, "numbers out of range are held to the piece"
    big = {"title": "B", "bars": [{"n": i, "notes": "3:5 s " * 200} for i in range(1, 65)]}
    out = src.show_text(big)
    assert len(out) < src.SHOW_CHARS + 600 and "...cut here: bars " in out and out.splitlines()[-1].endswith("with first and last.")


# ---- through the real service ----------------------------------------------------------------------------------------------------------------------------------------

def test_a_solo_built_for_a_signed_in_person_is_kept_and_the_answer_says_how_to_change_it(served, counted):
    text = call(eight_bar_solo())
    assert counted == [{"practice_tab_solo": 1, "practice_tab_warned": 1}, {"practice_tab_source_saved": 1}]
    assert "The bars are kept as 'Night Solo'. To change some later" in text and "based_on 'Night Solo' and ONLY the bars that change" in text
    assert [b["n"] for b in kept(served)[0]["bars"]] == list(range(1, 9))


def test_no_source_is_kept_for_a_guest_or_a_riff_or_a_refused_solo(served, counted):
    guest = call(eight_bar_solo(), username="")
    assert guest.startswith("PRACTICE TAB 1") and "The bars are kept" not in guest and kept(served, "") == [] and "practice_tab_source_saved" not in {k for c in counted for k in c}
    call({"kind": "riff", "events": ["3:5 s d"] * 16})
    call({**eight_bar_solo(), "bars": [{"notes": "2:8 q"}]})
    assert kept(served) == []


def test_changing_bars_in_a_later_call_builds_the_whole_piece_again_with_every_other_bar_identical_and_says_what_changed(served, counted):
    call(eight_bar_solo())
    before = kept(served)[0]
    counted.clear()
    text = call({"kind": "solo", "based_on": "night solo", "bars": [{"n": 5, "notes": HARDER, "chord": "Am"}]})
    after = kept(served)[0]
    assert [b for i, b in enumerate(after["bars"], 1) if i not in (5, 6)] == [b for i, b in enumerate(before["bars"], 1) if i not in (5, 6)], "every other bar is the same, bar for bar"
    assert after["bars"][4]["notes"] == HARDER and after["bars"][5] == before["bars"][5] and after["title"] == "Night Solo" and len(kept(served)) == 1
    assert "Changed bars: 5. Bars that copy a changed bar (like) changed with it: 6. Every other bar is exactly as it was before" in text
    assert counted == [{"practice_tab_solo": 1, "practice_tab_warned": 1}, {"practice_tab_source_saved": 1}, {"practice_tab_edited": 1}]
    assert text.startswith("PRACTICE TAB 1 (built") and "8 bars of 4/4 at 100 bpm" in text


def test_a_change_that_does_not_add_up_is_refused_names_the_bar_and_leaves_the_kept_piece_untouched(served, counted):
    call(eight_bar_solo())
    before = kept(served)[0]
    counted.clear()
    text = call({"kind": "solo", "based_on": "night solo", "bars": [{"n": 5, "notes": "2:8 q 2:5 q"}]})
    assert text.startswith("ERROR: 2 bars cannot be used: bar 5 is 8 sixteenths short") and "bar 6: copies bar 5, which has an error above." in text and kept(served)[0] == before
    assert counted == [{"practice_tab_refused": 1, "practice_tab_bar_refused": 1}]


def test_changing_a_piece_that_is_not_kept_or_is_not_a_solo_is_an_error_the_model_can_act_on(served, counted):
    text = call({"kind": "solo", "based_on": "nothing here", "bars": [{"n": 1, "notes": BAR}]})
    assert text.startswith("ERROR: based_on: no kept piece is called 'nothing here'. No piece is kept yet.") and "write the whole piece again as a new solo" in text
    assert call({"kind": "riff", "based_on": "x", "bars": []}).startswith("ERROR: based_on: only a solo can be changed bar by bar")
    assert call({"kind": "solo", "based_on": "x", "bars": [{"n": 1, "notes": BAR}]}, username="").startswith("ERROR: based_on: no pieces are kept without a signed-in account")
    assert call({"kind": "solo", "action": "wibble"}).startswith("ERROR: action must be show")


def test_show_lists_the_pieces_kept_or_reads_one_back_bar_by_bar_and_is_counted(served, counted):
    assert call({"kind": "solo", "action": "show"}).startswith("No piece is kept yet.")
    call(eight_bar_solo())
    counted.clear()
    listing = call({"kind": "solo", "action": "show"})
    assert listing.startswith("PIECES KEPT (newest first): Night Solo.") and counted == []
    text = call({"kind": "solo", "action": "show", "based_on": "Night Solo", "first": 5, "last": 6})
    assert text.startswith("KEPT BARS (as they were written; `like N` means a copy of bar N)") and f"bar 5 [Am]: {BAR}" in text and "bar 4" not in text and "ONLY the bars that change" in text
    assert counted == [{"practice_tab_shown": 1}]
    assert call({"kind": "solo", "action": "show", "based_on": "unknown"}).startswith("ERROR: based_on: no kept piece is called 'unknown'. Pieces kept: Night Solo.")
    assert call({"kind": "solo", "action": "show"}, username="") == "ERROR: kept pieces need a signed-in account."


def test_the_kept_bars_come_back_from_the_database_the_same_as_they_went_in(served):
    call(eight_bar_solo())
    first = pt.block(pp.make(eight_bar_solo()).tab)
    merged, _, _ = src.merge(src.source_for(served, "jack", "night solo"), {"bars": []})
    assert pt.block(pp.make(merged).tab) == first, "a kept piece rebuilds to exactly the drawing it was first made as"


def test_a_change_with_save_true_is_saved_like_any_other_tab_and_a_guest_is_not_told_it_was_kept_or_too_big(served, counted, monkeypatch):
    saved = []

    async def fake_save(username, title, text):
        saved.append((username, title, len(text)))
        return "SAVED as tabs/x.txt."

    monkeypatch.setattr(svc, "_save", fake_save)
    call(eight_bar_solo())
    text = call({"kind": "solo", "based_on": "night solo", "save": True, "bars": [{"n": 5, "notes": HARDER, "chord": "Am"}]})
    assert saved == [("jack", "Night Solo", saved[0][2])] and "SAVED as tabs/x.txt." in text
    guest = call(eight_bar_solo(), username="")
    assert "too big" not in guest and "kept as" not in guest


def test_forget_everything_reaches_the_kept_pieces_because_they_live_in_the_folder_collection_it_already_erases():
    from backend.utils import memory_erase

    assert src.COLLECTION in memory_erase.ERASED_COLLECTIONS
