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
    assert counted == [{"practice_tab_source_saved": 1}, {"practice_tab_solo": 1, "practice_tab_warned": 1}]          # kept first, then shown: an edit that lost a race is never shown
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
    assert counted == [{"practice_tab_source_saved": 1}, {"practice_tab_solo": 1, "practice_tab_warned": 1}, {"practice_tab_edited": 1}]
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


# ---- review fixes 2026-12-17 (pull request 226) ----

def test_a_bar_is_kept_whole_however_long_its_text_is():
    long_notes = "3:5 s d " * 400                                          # 3,200 characters
    kept_source = src.source_of({"kind": "solo", "bars": [{"notes": long_notes, "chord": "Am", "section": "S" * 50}]})
    assert kept_source["bars"][0]["notes"] == long_notes and kept_source["bars"][0]["section"] == "S" * 50
    merged, _, _ = src.merge(kept_source, {"bars": [{"n": 1, "notes": long_notes + "3:7 s d"}]})
    assert merged["bars"][0]["notes"] == long_notes + "3:7 s d"


def test_changing_an_earlier_bar_cannot_change_the_rhythm_of_a_later_bar_that_wrote_no_lengths(served):
    two_bars = {"kind": "solo", "title": "Rhythm", "bars": [{"notes": "2:5 q 2:7 2:5 2:7"}, {"notes": "2:5 2:7 2:5 2:7"}]}     # bar 2 writes no length: it takes the quarter note bar 1 ended on
    assert not call(two_bars).startswith("ERROR")
    assert kept(served)[0]["bars"][1]["notes"] == "2:5 q 2:7 2:5 2:7", "the length bar 2 started with is written in when the piece is kept"
    answer = call({"based_on": "Rhythm", "bars": [{"n": 1, "notes": "2:5 e 2:7 2:5 2:7 2:5 2:7 2:5 2:7"}]})        # bar 1 now ends on an eighth
    assert not answer.startswith("ERROR"), answer
    assert [bar["notes"] for bar in kept(served)[0]["bars"]][1] == "2:5 q 2:7 2:5 2:7"
    assert "Changed bars: 1." in answer


def test_a_bar_that_names_its_own_first_length_or_copies_another_is_kept_exactly_as_written():
    request = {"kind": "solo", "bars": [{"notes": "2:5 q 2:7 2:5 2:7"}, {"notes": "2:5 h 2:7 h"}, {"like": 1, "shift": 2}, {"notes": ["2:5", "2:7", "2:5", "2:7"]}]}
    kept_source = src.source_of(request, [None, pt.BASE["q"], pt.BASE["h"], pt.BASE["h"]])
    assert [bar.get("notes") for bar in kept_source["bars"][:3]] == ["2:5 q 2:7 2:5 2:7", "2:5 h 2:7 h", None]
    assert kept_source["bars"][3]["notes"] == ["2:5 h", "2:7", "2:5", "2:7"], "a bar written as a list keeps its list shape"
    assert src.source_of(request)["bars"][3]["notes"] == ["2:5", "2:7", "2:5", "2:7"], "without the carried lengths nothing is guessed"
    odd = src.source_of(request, [None, 7, 7, 7])          # a length that is no note length at all is never written in as a word the reader would refuse
    assert odd["bars"][3]["notes"] == ["2:5", "2:7", "2:5", "2:7"]


def test_a_failed_write_leaves_the_older_source_as_it_was_and_one_title_is_one_row(db, monkeypatch):
    src.remember(db, "jack", eight_bar_solo(), now=NOW)
    before = kept(db)
    boom = RuntimeError("the database went away")

    def fail(*args, **kwargs):
        raise boom

    monkeypatch.setattr(db[src.COLLECTION], "update_one", fail)
    with pytest.raises(RuntimeError):
        src.remember(db, "jack", eight_bar_solo(tempo=140), now=NOW + timedelta(minutes=1))
    assert kept(db) == before and src.titles(db, "jack") == ["Night Solo"], "the old piece is still there and still readable"
    monkeypatch.undo()
    for minute in range(1, 4):
        src.remember(db, "jack", eight_bar_solo(tempo=100 + minute), now=NOW + timedelta(minutes=minute))
    assert db[src.COLLECTION].count_documents({"username": "jack", "kind": src.SOURCE}) == 1
    row = db[src.COLLECTION].find_one({"username": "jack", "kind": src.SOURCE})
    assert row["rev"] == 4 and row["created_at"] == NOW.isoformat() and json.loads(row["text"])["tempo"] == 103


def test_two_edits_of_one_piece_in_one_step_run_one_after_the_other_in_the_models_order():
    from backend.services import native_loop
    assert "make_practice_tab" in native_loop._SERIAL_TOOLS and "make_practice_tab" in native_loop.PRACTICE_TOOLS and not native_loop.PRACTICE_TOOLS & native_loop._SOLO_TOOLS


# ---- review of pull request 226, round two ----

def go(request, username="jack"):
    async def run():
        turn = llm_turns.Turn()
        llm_turns._current.set(turn)
        return await svc.make_practice_tab(request, username), turn

    return asyncio.run(run())


def test_an_edit_made_from_a_piece_that_another_message_has_since_changed_is_refused_and_overwrites_nothing(served, counted):
    call(eight_bar_solo())
    old_read = src.source_for(served, "jack", "Night Solo")                                  # message B reads the piece here...
    first, _ = go({"based_on": "Night Solo", "bars": [{"n": 5, "notes": HARDER, "chord": "Am"}]})      # ...message A changes bar 5 and is kept (revision 2)...
    assert not first.startswith("ERROR")
    after_a = kept(served)[0]
    counted.clear()
    real = src.source_for
    try:
        src.source_for = lambda *a, **k: dict(old_read)                                       # ...and B, still holding what it read, now sends its own change to bar 2
        text, turn = go({"based_on": "Night Solo", "bars": [{"n": 2, "notes": BAR.replace("2:8b", "2:12b"), "chord": "F"}]})
    finally:
        src.source_for = real
    assert text.startswith("ERROR") and "changed by another message" in text and "action show" in text and "NOT applied" in text
    assert turn.practice_tabs == [], "no tab is shown for an edit that was not applied"
    assert kept(served)[0] == after_a, "A's bar 5 is still HARDER and B's change did not overwrite anything"
    assert src.source_for(served, "jack", "night solo")["_rev"] == 2
    assert counted == [{"practice_tab_refused": 1, "practice_tab_edit_stale": 1}]
    again, _ = go({"based_on": "Night Solo", "bars": [{"n": 2, "notes": BAR.replace("2:8b", "2:12b"), "chord": "F"}]})      # read afresh, the same change is applied
    assert not again.startswith("ERROR") and kept(served)[0]["bars"][4]["notes"] == HARDER and "2:12b" in kept(served)[0]["bars"][1]["notes"]


def test_remember_writes_an_edit_only_at_the_revision_it_was_read_at_and_a_new_title_is_a_new_piece(db):
    src.remember(db, "jack", eight_bar_solo(), now=NOW)
    row = lambda: db[src.COLLECTION].find_one({"username": "jack", "kind": src.SOURCE})
    with pytest.raises(src.StaleSource):
        src.remember(db, "jack", eight_bar_solo(tempo=150), now=NOW, expected=("Night Solo", 7))
    assert row()["rev"] == 1 and json.loads(row()["text"])["tempo"] == 100
    src.remember(db, "jack", eight_bar_solo(tempo=150), now=NOW, expected=("night solo", 1))
    assert row()["rev"] == 2 and json.loads(row()["text"])["tempo"] == 150
    src.remember(db, "jack", eight_bar_solo(title="Night Solo 2", tempo=90), now=NOW, expected=("Night Solo", 1))        # renamed: another piece, the old revision means nothing for it
    assert sorted(src.titles(db, "jack")) == ["Night Solo", "Night Solo 2"]
    db[src.COLLECTION].delete_many({"username": "jack", "kind": src.SOURCE, "key": "night solo"})
    with pytest.raises(src.StaleSource):                                                     # removed since it was read
        src.remember(db, "jack", eight_bar_solo(), now=NOW, expected=("Night Solo", 2))


def test_a_field_a_bar_does_not_take_is_refused_in_an_edit_as_it_is_in_a_new_piece_and_the_revision_never_reaches_the_builder(served):
    call(eight_bar_solo())
    before = kept(served)
    text, _ = go({"based_on": "Night Solo", "bars": [{"n": 1, "notes": BAR, "build": "sweep"}]})
    assert text.startswith("ERROR") and "'build' is not a bar field" in text and kept(served) == before
    merged, _, _ = src.merge(src.source_for(served, "jack", "Night Solo"), {"bars": [{"n": 1, "notes": BAR}]})
    assert "_rev" not in merged and merged["kind"] == "solo"
    with pytest.raises(pt.PracticeTabError, match="not a bar field"):
        src.merge({"bars": [{"n": 1, "notes": BAR}]}, {"bars": [{"n": 1, "notes": BAR, "sweep": "yes"}]})


def test_action_make_is_the_same_as_leaving_it_out(served):
    plain, _ = go({"kind": "solo", "title": "Plain", "bars": [{"notes": BAR}]})
    said, _ = go({"kind": "solo", "title": "Said", "action": "make", "bars": [{"notes": BAR}]})
    assert plain.startswith("PRACTICE TAB") and said.startswith("PRACTICE TAB"), said
    assert go({"kind": "solo", "action": "MAKE", "bars": [{"notes": BAR}]})[0].startswith("PRACTICE TAB")


# ---- review of pull request 226, round three ----

def test_an_edit_that_could_not_be_kept_is_refused_not_shown_as_done_and_a_new_piece_still_is_shown(served, counted, monkeypatch):
    call(eight_bar_solo())
    before = kept(served)
    real = src.remember

    def broken(*args, **kwargs):
        raise RuntimeError("the database went away")

    monkeypatch.setattr(src, "remember", broken)
    counted.clear()
    text, turn = go({"based_on": "Night Solo", "bars": [{"n": 5, "notes": HARDER, "chord": "Am"}]})
    assert text.startswith("ERROR") and "NOT applied" in text and "try the same call again" in text and turn.practice_tabs == [] and kept(served) == before
    assert counted == [{"practice_tab_refused": 1, "practice_tab_edit_unkept": 1}]
    fresh, fresh_turn = go(eight_bar_solo(title="A New One"))
    assert fresh.startswith("PRACTICE TAB 1") and "could not be kept" in fresh and len(fresh_turn.practice_tabs) == 1, "a new piece is still given to the person; only keeping it is best effort"
    monkeypatch.setattr(src, "remember", real)
    monkeypatch.setattr(src, "MAX_SOURCE_CHARS", 500)
    big, big_turn = go({"based_on": "Night Solo", "bars": [{"n": 5, "notes": HARDER, "chord": "Am"}]})
    assert big.startswith("ERROR") and "too big to keep" in big and "500" in big and big_turn.practice_tabs == [] and kept(served) == before
    assert "practice_tab_edit_unkept" in {k for c in counted for k in c}


def test_show_says_the_revision_and_an_edit_that_sends_an_older_one_is_refused_before_anything_is_built(served, counted, monkeypatch):
    call(eight_bar_solo())
    shown = call({"action": "show", "based_on": "Night Solo"})
    assert "revision 1" in shown and "revision set to the revision number below" in shown
    assert not go({"based_on": "Night Solo", "revision": 1, "bars": [{"n": 5, "notes": HARDER, "chord": "Am"}]})[0].startswith("ERROR")        # still at revision 1: applied (now revision 2)
    assert "revision 2" in call({"action": "show", "based_on": "Night Solo"})
    after = kept(served)
    counted.clear()
    builds = []
    real_make = svc.patterns.make
    monkeypatch.setattr(svc.patterns, "make", lambda request: builds.append(1) or real_make(request))
    text, turn = go({"based_on": "Night Solo", "revision": "1", "bars": [{"n": 2, "notes": BAR.replace("2:8b", "2:12b"), "chord": "F"}]})          # composed from the first show
    assert builds == [], "an older revision is refused before the piece is built again"
    monkeypatch.setattr(svc.patterns, "make", real_make)
    assert text.startswith("ERROR") and "changed by another message" in text and turn.practice_tabs == [] and kept(served) == after
    assert counted == [{"practice_tab_refused": 1, "practice_tab_edit_stale": 1}]
    assert not go({"based_on": "Night Solo", "revision": 2, "bars": [{"n": 2, "notes": BAR.replace("2:8b", "2:12b"), "chord": "F"}]})[0].startswith("ERROR")
    assert not go({"based_on": "Night Solo", "bars": [{"n": 3, "like": 1}]})[0].startswith("ERROR"), "no revision sent: the latest is used, as before"
    odd = go({"based_on": "Night Solo", "revision": "latest", "bars": [{"n": 3, "like": 1}]})[0]
    assert odd.startswith("ERROR") and "revision number that action show printed" in odd


def test_one_unique_index_per_person_and_title_is_asked_for_once_and_two_first_saves_at_one_instant_leave_one_row(db, monkeypatch):
    made = []
    monkeypatch.setattr(src, "_index_ready", False)
    monkeypatch.setattr(db[src.COLLECTION], "create_index", lambda *a, **k: made.append((a, k)))
    src.remember(db, "jack", eight_bar_solo(), now=NOW)
    src.remember(db, "jack", eight_bar_solo(tempo=120), now=NOW)
    assert len(made) == 1, "asked for once, not on every save"
    (keys,), options = made[0]
    assert keys == [("username", 1), ("kind", 1), ("key", 1)] and options["unique"] is True and options["partialFilterExpression"] == {"kind": src.SOURCE}, "only the kept pieces, never the folder's other rows"

    class DuplicateKeyError(Exception):
        pass

    real = db[src.COLLECTION].update_one
    tries = []

    def raced(*args, **kwargs):
        tries.append(1)
        if len(tries) == 1:
            real(*args, **kwargs)                      # the other message's first save lands...
            raise DuplicateKeyError("E11000")          # ...so this one's insert is refused by the index
        return real(*args, **kwargs)

    monkeypatch.setattr(db[src.COLLECTION], "update_one", raced)
    src.remember(db, "jack", eight_bar_solo(title="Raced", tempo=90), now=NOW)
    assert len(tries) == 2 and db[src.COLLECTION].count_documents({"username": "jack", "kind": src.SOURCE, "key": "raced"}) == 1
    other = []
    monkeypatch.setattr(db[src.COLLECTION], "update_one", lambda *a, **k: other.append(1) or (_ for _ in ()).throw(ValueError("a different failure")))
    with pytest.raises(ValueError):
        src.remember(db, "jack", eight_bar_solo(title="Other"), now=NOW)
    assert other == [1], "only a duplicate-key refusal is retried; any other failure is raised at once"


def test_after_an_edit_lost_a_race_the_same_show_and_the_same_edit_may_be_called_again_but_a_plain_repeat_is_still_a_repeat(monkeypatch):
    from backend.services import native_loop
    from backend.tests.test_tool_result_logging import Reply, ScriptedLLM
    monkeypatch.setenv("TOOL_AGENT_CHECKPOINTS", "off")
    show = {"name": "make_practice_tab", "args": {"action": "show", "based_on": "Night Solo"}, "id": "1"}
    edit = {"name": "make_practice_tab", "args": {"based_on": "Night Solo", "bars": [{"n": 2, "like": 1}]}, "id": "2"}
    stale = f"ERROR: 'Night Solo' {src.STALE_EDIT}, so these edits were NOT applied."

    def run(calls_by_step, answers):
        ran = []

        async def act(decision):
            ran.append(decision["args"].get("action") or "edit")
            return answers[len(ran) - 1]

        replies = [Reply([dict(c, id=str(i))]) for i, c in enumerate(calls_by_step)] + [Reply([], "done")]
        asyncio.run(native_loop.run(llm=ScriptedLLM(replies), tools=[{"name": "make_practice_tab"}], act=act, question="change bar 2", max_steps=8))
        return ran

    assert run([show, edit, show, edit], ["KEPT BARS", stale, "KEPT BARS now", "PRACTICE TAB 1"]) == ["show", "edit", "show", "edit"], "after the refusal the model can read the piece again and retry"
    assert run([show, show], ["KEPT BARS", "KEPT BARS"]) == ["show"], "without a refusal an identical repeat is still not run again"


# ---- review of pull request 226, round four ----

def test_a_failure_while_tidying_old_pieces_cannot_turn_a_kept_edit_into_a_failure(db, monkeypatch):
    for number in range(src.MAX_SOURCES):
        src.remember(db, "jack", eight_bar_solo(title=f"Piece {number}"), now=NOW + timedelta(minutes=number))
    monkeypatch.setattr(db[src.COLLECTION], "delete_one", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("the database went away")))
    assert src.remember(db, "jack", eight_bar_solo(title="Piece 20", tempo=77), now=NOW + timedelta(hours=1)) == "Piece 20"
    row = db[src.COLLECTION].find_one({"username": "jack", "kind": src.SOURCE, "key": "piece 20"})
    assert row["rev"] == 1 and json.loads(row["text"])["tempo"] == 77, "the write is there"
    assert db[src.COLLECTION].count_documents({"username": "jack", "kind": src.SOURCE}) == src.MAX_SOURCES + 1, "nothing was removed, and the next save will"


def test_the_oldest_piece_is_not_removed_when_it_was_edited_after_the_list_of_old_ones_was_read(db, monkeypatch):
    for number in range(src.MAX_SOURCES):
        src.remember(db, "jack", eight_bar_solo(title=f"Piece {number}"), now=NOW + timedelta(minutes=number))
    real_rows = src._rows

    def rows_then_an_edit_of_the_oldest(database, username):
        listed = real_rows(database, username)
        database[src.COLLECTION].update_one({"username": username, "kind": src.SOURCE, "key": "piece 0"}, {"$inc": {"rev": 1}, "$set": {"updated_at": (NOW + timedelta(days=1)).isoformat()}})       # another message edits it now
        return listed

    monkeypatch.setattr(src, "_rows", rows_then_an_edit_of_the_oldest)
    src.remember(db, "jack", eight_bar_solo(title="Piece 20"), now=NOW + timedelta(hours=1))
    monkeypatch.undo()
    have = src.titles(db, "jack")
    assert "Piece 0" in have and len(have) == src.MAX_SOURCES + 1, "the edit that had just been made kept its piece"
    src.remember(db, "jack", eight_bar_solo(title="Piece 21"), now=NOW + timedelta(hours=2))
    assert len(src.titles(db, "jack")) == src.MAX_SOURCES and "Piece 0" in src.titles(db, "jack"), "and the next save tidies the oldest by its real age"


def test_after_a_written_change_the_same_show_reads_the_new_bars_and_a_failed_keep_may_be_sent_again_but_a_repeated_write_is_still_a_repeat(monkeypatch):
    from backend.services import native_loop
    from backend.tests.test_tool_result_logging import Reply, ScriptedLLM
    monkeypatch.setenv("TOOL_AGENT_CHECKPOINTS", "off")
    show = {"name": "make_practice_tab", "args": {"action": "show", "based_on": "Night Solo"}}
    edit = {"name": "make_practice_tab", "args": {"based_on": "Night Solo", "bars": [{"n": 2, "like": 1}]}}
    unkept = "ERROR: the changed piece could not be kept just now, so these edits were NOT applied and nothing was made. Say so plainly and " + src.RETRY_EDIT + "."

    def run(calls, answers):
        ran = []

        async def act(decision):
            ran.append(decision["args"].get("action") or "edit")
            return answers[len(ran) - 1]

        replies = [Reply([dict(c, id=str(i))]) for i, c in enumerate(calls)] + [Reply([], "done")]
        asyncio.run(native_loop.run(llm=ScriptedLLM(replies), tools=[{"name": "make_practice_tab"}], act=act, question="change bar 2", max_steps=8))
        return ran

    assert run([show, edit, show], ["KEPT BARS r1", "PRACTICE TAB 1 (built", "KEPT BARS r2"]) == ["show", "edit", "show"]
    assert run([edit, edit], [unkept, "PRACTICE TAB 1 (built"]) == ["edit", "edit"], "a change that could not be kept is sent again as it was"
    assert run([edit, edit], ["PRACTICE TAB 1 (built", "PRACTICE TAB 1 (built"]) == ["edit"], "the same written change twice is still one"
    assert run([edit, edit], ["ERROR: bar 2 is 2 sixteenths short", "PRACTICE TAB 1"]) == ["edit"], "an ordinary refusal is still not retried unchanged"
