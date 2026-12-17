"""A piece written bar by bar (backend/utils/practice_bars.py), the finer time it needs (practice_tabs.py: 480 ticks to a quarter, 32nds, quintuplets) and the grouping of warnings. The pitch of a fret is never
worked out by the code under test; the drawing is read back into notes by a separate small reader (the one in test_practice_mix.py) and compared with the notes it was drawn from. No model, no network."""
import re

import pytest

from backend.tests.test_practice_mix import read_back, written
from backend.utils import practice_bars as pb
from backend.utils import practice_patterns as pp
from backend.utils import practice_tabs as pt
from backend.utils.practice_tabs import PracticeTabError

S = pt.BASE["s"]          # a sixteenth in ticks (pt.TPQ is 480)

BAR_A = "2:8b q. 2:8 e 2:5 e 3:7 e 3:5~ q"                                   # 6 + 2 + 2 + 2 + 4 sixteenths = 16
BAR_B = "1:5 s d 1:8 s u 2:5 s d 2:8 s u 3:5 e 3:7 e 4:7 h"                  # 4 + 2 + 2 + 8 = 16


def solo(bars, **extra):
    return pp.make({"kind": "solo", "key": "A", "scale": "minor pentatonic", "tempo": 110, **extra, "bars": bars})


def refused(args, **extra):
    with pytest.raises(PracticeTabError) as problem:
        pp.make({"kind": "solo", **extra, **args} if "bars" in args else {"kind": "solo", "bars": args, **extra})
    return str(problem.value)


def ticks_of(bar):
    return sum(e.ticks for e in bar)


# ---- the grammar of a bar's notes -------------------------------------------------------------------------------------------------------------------------------------------

def test_a_bar_is_one_string_with_no_commas_a_colon_or_r_starts_an_event_and_the_words_after_it_belong_to_it():
    assert pt.split_events("2:8 e 2:5 e d 3:7 q. r e") == ["2:8 e", "2:5 e d", "3:7 q.", "r e"]
    assert pt.split_events("5:7+4:7 e. u, 3:5h s  2:5p") == ["5:7+4:7 e. u", "3:5h s", "2:5p"]
    assert pt.split_events("") == [] and pt.split_events(None) == [] and pt.split_events("   ") == []
    assert pt.split_events("q 3:5") == ["q", "3:5"], "a length with no note before it is kept as an event that parse_events refuses by name"
    events, errors = pt.parse_events(pt.split_events("q 3:5"), 6)
    assert errors and "is not string:fret" in errors[0]


def test_an_event_with_no_length_takes_the_one_before_it_and_a_bar_may_start_on_the_length_the_last_bar_ended_on():
    events, errors = pt.parse_events(["3:5", "3:7"], 6, first_length=pt.BASE["q"])
    assert errors == [] and [e.ticks for e in events] == [pt.BASE["q"]] * 2
    assert pt.parse_events(["3:5"], 6)[0][0].ticks == pt.BASE["e"], "with nothing carried the first event is an eighth, as before"
    made = solo([{"notes": "3:5 e 3:7 e 3:5 e 3:7 e 3:5 e 3:7 e 3:5 q"}, {"notes": "3:5 3:7 3:5 3:7"}])
    assert [e.ticks for e in made.tab.events[-4:]] == [pt.BASE["q"]] * 4, "bar 2 has no lengths at all: it carries the quarter bar 1 ended on"


def test_a_bar_given_as_a_list_of_event_strings_is_read_the_same_way():
    one, two = solo([{"notes": BAR_A}]), solo([{"notes": pt.split_events(BAR_A)}])
    assert written(one.tab) == written(two.tab) and [e.ticks for e in one.tab.events] == [e.ticks for e in two.tab.events]


# ---- bars that add up, bars that do not -------------------------------------------------------------------------------------------------------------------------------

def test_a_good_piece_is_drawn_with_bar_numbers_chords_and_sections_and_reads_back_to_exactly_the_notes_written():
    made = solo([{"n": 1, "chord": "Am", "section": "Opening", "notes": BAR_A}, {"n": 2, "chord": "F", "notes": BAR_B}, {"n": 3, "chord": "Am", "like": 1}, {"n": 4, "chord": "E", "like": 2, "shift": 2, "section": "Turn"}], title="Test solo")
    text = pt.block(made.tab)
    assert pt.check(made.tab)[0] == [] and len(made.tab.events) == 5 + 7 + 5 + 7
    assert "Opening" in text and "Turn" in text and "1 Am" in text and "2 F" in text and "3 Am" in text and "4 E" in text
    assert read_back(text, made.tab) == written(made.tab)
    bars = [made.tab.events[0:5], made.tab.events[5:12], made.tab.events[12:17], made.tab.events[17:24]]
    assert all(ticks_of(b) == made.tab.measure_ticks for b in bars)
    assert made.summary[0] == "4 bars of 4/4 at 110 bpm, 24 events; in A minor pentatonic." and made.summary[1] == "Sections: Opening (bar 1), Turn (bar 4)."


def test_a_bar_that_does_not_add_up_is_an_error_naming_the_bar_and_the_event_that_crosses_the_line_and_never_filled_with_rests():
    text = refused([{"notes": BAR_A}, {"notes": "2:8 q 2:5 q 3:7 q 3:5 q 1:5 s"}, {"notes": BAR_B}])
    assert text.startswith("1 bar cannot be used: bar 2 is 1 sixteenth too long (17 sixteenths in a bar of 4/4, which holds 16 sixteenths): event 5 ('1:5 s') crosses the bar line")
    assert "Fix every bar listed and call again." in text
    short = refused([{"notes": "2:8 q 2:5 q 3:7 q"}])
    assert "bar 1 is 4 sixteenths short (12 sixteenths in a bar of 4/4, which holds 16 sixteenths): its last event ends 4 sixteenths before the bar line" in short and "a rest like 'r s' works" in short


def test_every_bad_bar_is_named_in_one_answer_and_a_good_bar_between_them_is_not():
    text = refused([{"notes": "2:8 q 2:5 q 3:7 q 3:5 q 1:5 s"}, {"notes": BAR_A}, {"notes": "2:8 q"}, {"like": 9}, {"like": 2, "shift": 30}, {"notes": "1:5 s d d"}])
    assert text.startswith("5 bars cannot be used: ")
    for fragment in ("bar 1 is 1 sixteenth too long", "bar 3 is 12 sixteenths short", "bar 4: like 9 must be an EARLIER bar (1 to 3)", "bar 5: shift 30 is too far", "bar 6 is 15 sixteenths short"):
        assert fragment in text
    assert "bar 2" not in text, "the good bar is not mentioned"


def test_a_slip_in_one_bar_cannot_move_the_next_because_each_bar_must_add_up_on_its_own():
    slipped = " ".join(["3:5 s d"] * 15 + ["3:5 e d"])                      # bar 1: fifteen sixteenths and an eighth, one sixteenth too many
    text = refused([{"notes": slipped}, {"notes": " ".join(["3:7 s d"] * 16)}])
    assert text.startswith("1 bar cannot be used: bar 1 is 1 sixteenth too long") and "bar 2" not in text


def test_a_list_of_more_than_the_most_bars_or_more_than_the_most_events_is_refused_and_the_most_is_kept():
    bar = {"notes": " ".join(["3:5 s"] * 16)}
    assert len(solo([bar] * 64).tab.events) == 1024 and pt.BARS_MAX_BARS == 64 and pt.BARS_MAX_EVENTS == 1024
    assert "at most 64 bars; this has 65" in refused([bar] * 65)
    thirty_seconds = {"notes": " ".join(["3:5 32"] * 32)}
    assert "too long: 1056 events (a practice tab is at most 1024)" in refused([thirty_seconds] * 33)
    assert len(solo([thirty_seconds] * 32).tab.events) == 1024


def test_the_flat_riffs_own_limits_are_unchanged():
    assert pt.MAX_EVENTS == 160 and pt.MAX_BARS == 16 and pt.MIX_MAX_BARS == 32 and pt.MIX_MAX_EVENTS == 512


# ---- like and shift ------------------------------------------------------------------------------------------------------------------------------------------------------

def test_a_bar_that_is_like_an_earlier_one_is_a_perfect_copy_and_a_shift_moves_every_note_by_the_same_frets():
    made = solo([{"notes": BAR_A}, {"notes": BAR_B}, {"like": 1}, {"like": 2, "shift": 2}, {"like": 4, "shift": -2}])
    first, second, third, fourth, fifth = (made.tab.events[a:b] for a, b in ((0, 5), (5, 12), (12, 17), (17, 24), (24, 31)))
    assert written(pt.Tab(made.tab.tuning, third, 1, "4/4")) == written(pt.Tab(made.tab.tuning, first, 1, "4/4")) and [e.ticks for e in third] == [e.ticks for e in first]
    assert [[n.fret for n in e.notes] for e in fourth] == [[n.fret + 2 for n in e.notes] for e in second]
    assert [[(n.string, n.fret, n.tech) for n in e.notes] for e in fifth] == [[(n.string, n.fret, n.tech) for n in e.notes] for e in second], "a copy of a copy, moved back"
    assert [e.pick for e in fourth] == [e.pick for e in second]
    third[0].notes[0].fret = 99
    assert first[0].notes[0].fret == 8, "a copy shares nothing with the bar it came from"


def test_a_shift_that_puts_a_note_off_the_neck_names_the_bar_the_string_and_the_fret():
    assert "bar 2: copying bar 1 moved by 20 frets puts string 2 on fret 28, which is off the neck (0 to 24)" in refused([{"notes": BAR_A}, {"like": 1, "shift": 20}])
    assert "bar 2: copying bar 1 moved by -9 frets puts string 2 on fret -1" in refused([{"notes": BAR_A}, {"like": 1, "shift": -9}])
    assert len(solo([{"notes": BAR_A}, {"like": 1, "shift": 16}]).tab.events) == 10, "fret 24 is the last fret there is"


def test_like_and_shift_are_read_carefully():
    assert "bar 1: like 1 must be an EARLIER bar (1 to 0)" in refused([{"like": 1}])
    assert "bar 2: like 2 must be an EARLIER bar (1 to 1)" in refused([{"notes": BAR_A}, {"like": 2}])
    assert "bar 2: like and shift must be whole numbers" in refused([{"notes": BAR_A}, {"like": "first"}])
    assert "bar 2: like and shift must be whole numbers" in refused([{"notes": BAR_A}, {"like": 1, "shift": "up"}])
    assert "bar 2: shift only goes with like" in refused([{"notes": BAR_A}, {"notes": BAR_B, "shift": 2}])
    assert "bar 2: give either notes (the bar's events) or like (the number of an earlier bar to copy), not both." in refused([{"notes": BAR_A}, {"notes": BAR_B, "like": 1}])
    assert "bar 1: give either notes (the bar's events) or like (the number of an earlier bar to copy), not neither." in refused([{"chord": "Am"}])
    assert len(solo([{"notes": BAR_A}, {"like": "1", "shift": "2"}]).tab.events) == 10, "numbers given as text are read"


def test_a_copy_of_a_bar_that_could_not_be_read_is_its_own_error_said_once():
    text = refused([{"notes": "2:8 q"}, {"like": 1}])
    assert text.startswith("2 bars cannot be used: bar 1 is 12 sixteenths short") and "bar 2: copies bar 1, which has an error above." in text


# ---- the fields of a bar and of the piece ----------------------------------------------------------------------------------------------------------------------------

def test_bars_come_in_order_with_no_gaps_and_only_the_fields_a_bar_takes():
    assert "bar 2 says n = 5: bars come in order with no gaps, so this one is bar 2." in refused([{"n": 1, "notes": BAR_A}, {"n": 5, "notes": BAR_B}])
    assert len(solo([{"n": "1", "notes": BAR_A}, {"n": 2, "notes": BAR_B}]).tab.events) == 12
    assert "bar 1: 'build' is not a bar field. A bar takes n, notes, like, shift, chord, section." in refused([{"build": "sweep", "notes": BAR_A}])
    assert "bar 1 must be an object" in refused(["2:5 q"])


def test_a_chord_is_a_label_that_has_to_be_a_chord_name_and_a_section_is_a_short_clean_name():
    made = solo([{"chord": "F#m7", "notes": BAR_A, "section": "  Verse\n one  "}, {"chord": "Bb", "notes": BAR_B}, {"chord": "Cmaj7/G", "like": 1}, {"chord": "E7b9", "like": 2}])
    assert made.tab.bar_chords == {1: "F#m7", 2: "Bb", 3: "Cmaj7/G", 4: "E7b9"} and made.tab.part_starts == {1: "Verse one"}
    assert "chord: 'banana split' is not a chord name I can draw" in refused([{"chord": "banana split", "notes": BAR_A}])
    assert "chord: 'Am; DROP TABLE'" in refused([{"chord": "Am; DROP TABLE", "notes": BAR_A}])
    long = solo([{"section": "x" * 80, "notes": BAR_A}])
    assert len(long.tab.part_starts[1]) == pb.LABEL_CHARS


def test_an_argument_a_solo_does_not_take_is_an_error_that_says_where_notes_go():
    text = refused({"bars": [{"notes": BAR_A}], "events": ["3:5 q"]})
    assert text.startswith("events: not an argument of a solo. Write the notes inside bars") and "a solo itself takes kind, title, key, scale, tuning, tempo, time, bars, save" in text
    assert "parts" in refused({"bars": [{"notes": BAR_A}], "parts": [{"kind": "riff"}]})
    assert "bars: give the bars of the piece" in refused({"bars": []}) and "bars: give the bars of the piece" in refused({"bars": "2:5 q"})


def test_the_key_the_scale_and_the_time_of_a_solo():
    assert "chord progression" in refused({"bars": [{"notes": BAR_A}], "key": "Am F C G"}) and "Put each bar's chord on the bar" in refused({"bars": [{"notes": BAR_A}], "key": "Am F C G"})
    assert "key: give the root note" in refused({"bars": [{"notes": BAR_A}], "key": "H"})
    assert "scale: 'wibble' is not one I know" in refused({"bars": [{"notes": BAR_A}], "key": "A", "scale": "wibble"})
    waltz = pp.make({"kind": "solo", "time": "3/4", "bars": [{"notes": "3:5 q 3:7 q 3:5 q"}, {"notes": "3:5 h 3:7 q"}]})
    assert waltz.tab.meter == "3/4" and waltz.tab.measure_ticks == 12 * S
    assert "bar 1 is 4 sixteenths too long (16 sixteenths in a bar of 3/4, which holds 12 sixteenths)" in refused({"bars": [{"notes": BAR_A}], "time": "3/4"})
    assert pp.make({"kind": "solo", "bars": [{"notes": BAR_A}]}).tab.title == "Solo" and pp.make({"kind": "solo", "title": "Mine", "bars": [{"notes": BAR_A}]}).tab.title == "Mine"
    assert pp.make({"kind": "solo", "bars": [{"notes": BAR_A}]}).tab.repeat is False


def test_notes_outside_the_scale_come_back_as_one_warning_naming_the_bars():
    made = solo([{"notes": BAR_A}, {"notes": "2:8 q 2:6 q 3:7 q 3:5 q"}, {"notes": "2:8 q 2:5 q 3:7 q 3:4 q"}])
    outside = [w for w in made.warnings if w.startswith("notes outside A minor pentatonic")]
    assert len(outside) == 1 and "bar 2: " in outside[0] and "bar 3: " in outside[0] and "bar 1" not in outside[0]
    assert not [w for w in solo([{"notes": BAR_A}]).warnings if "outside" in w]
    assert not [w for w in pp.make({"kind": "solo", "bars": [{"notes": "2:6 q 2:6 q 2:6 q 2:6 q"}]}).warnings if "outside" in w], "with no scale named there is nothing to be outside of"


def test_a_playability_warning_names_the_bar_and_event():
    made = pp.make({"kind": "solo", "bars": [{"notes": "6:1 e 6:12 e 6:1 e 6:12 e 6:1 e 6:12 e 6:1 e 6:12 e"}]})
    assert any(w.startswith("bar 1, event 2: the hand has to move") for w in made.warnings)


def test_the_same_arguments_always_give_the_same_drawing():
    bars = [{"chord": "Am", "section": "A", "notes": BAR_A}, {"like": 1, "shift": 2}, {"notes": BAR_B}]
    assert pt.block(solo(bars).tab) == pt.block(solo(bars).tab)


# ---- finer time -------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_a_bar_of_thirty_seconds_and_a_bar_of_quintuplets_and_a_bar_of_sextuplets_each_add_up_exactly():
    eight_to_a_quarter = {"notes": " ".join(["3:5 32"] * 8) + " 3:7 e 3:5 e 3:7 h"}
    assert ticks_of(solo([eight_to_a_quarter]).tab.events) == 16 * S
    made = solo([{"notes": " ".join(["3:5 s5"] * 5) + " 3:7 q 3:5 h"}])
    assert ticks_of(made.tab.events) == 16 * S and made.tab.events[0].ticks * 5 == pt.TPQ and pt.length_word(made.tab.events[0].ticks) == "s5"
    assert ticks_of(solo([{"notes": " ".join(["3:5 s6"] * 6) + " 3:7 q 3:5 h"}]).tab.events) == 16 * S
    assert "short" in refused([{"notes": " ".join(["3:5 s5"] * 4) + " 3:7 q 3:5 h"}])


def test_a_bar_that_is_short_by_a_quintuplet_says_so_in_whole_units():
    text = refused([{"notes": " ".join(["3:5 s5"] * 4) + " 3:7 q 3:5 h"}])
    assert "ticks" in text and str(pt.TPQ) in text, "a length that is not a whole number of 32nds is said in ticks, with what a quarter is"
    assert pt.sixteenths(S) == "1 sixteenth" and pt.sixteenths(3 * S) == "3 sixteenths" and pt.sixteenths(S // 2) == "1 32nd" and pt.sixteenths(5 * S // 2) == "5 32nds"


def test_a_tab_of_thirty_seconds_and_quintuplets_draws_and_reads_back_to_the_same_notes():
    made = solo([{"notes": " ".join(["3:5 32"] * 8) + " 3:7 e 3:5 e 3:7 h"}, {"notes": " ".join(f"2:{5 + i} s5" for i in range(5)) + " 3:7 q 3:5 h"}])
    assert read_back(pt.block(made.tab), made.tab) == written(made.tab)


def test_every_old_length_is_the_same_note_as_before_just_in_finer_ticks():
    assert pt.TPQ == 480 and pt.BASE["q"] == 480 and pt.BASE["s"] == 120
    assert pt.length_ticks("s.") * 2 == pt.length_ticks("e") + pt.length_ticks("s") and pt.length_ticks("et") * 3 == pt.length_ticks("q")


# ---- warnings that say the same thing --------------------------------------------------------------------------------------------------------------------------------

def test_more_than_three_warnings_of_one_kind_become_one_line_with_three_places_and_a_few_stay_as_they_are():
    few = ["bar 1, event 2: the hand has to move: frets 1 to 12 are used in two events running.", "bar 2, event 2: the hand has to move: frets 1 to 12 are used in two events running."]
    assert pt.group_warnings(few) == few
    many = [f"bar {i}, event 2: the hand has to move: frets 1 to {10 + i} are used in two events running." for i in range(1, 11)] + ["bar 3, event 1: frets 2 to 9 together is a stretch of 7 frets."]
    out = pt.group_warnings(many)
    assert out == ["10 times, e.g. bar 1, event 2: the hand has to move: frets 1 to 11 are used in two events running.; also at bar 2, event 2, bar 3, event 2",
                   "bar 3, event 1: frets 2 to 9 together is a stretch of 7 frets."]
    assert pt.group_warnings([]) == [] and pt.group_warnings(["no colon here"] * 5) == ["5 times, e.g. no colon here"]


def test_a_sixty_four_bar_piece_of_leaps_gives_a_few_lines_of_warnings_not_hundreds():
    leap = {"notes": " ".join(f"{1 + i % 2}:{1 if i % 2 else 14} s" for i in range(16))}
    made = solo([leap] * 64)
    assert len(made.warnings) > 100 and len(pt.group_warnings(made.warnings)) <= 6 and len(" ".join(pt.group_warnings(made.warnings))) < 1200


def test_the_drawing_of_a_long_piece_is_numbered_bar_by_bar_and_its_size_is_known_before_it_is_saved():
    plain = " ".join(f"{1 + i % 4}:{3 + (i * 2) % 7} s" for i in range(16))
    made = solo([{"chord": "Am7", "notes": plain}] * 64)
    text = pt.block(made.tab)
    assert re.search(r"\b64 Am7", text) and re.search(r"\b33 Am7", text) and len(text) < 20_000
    assert read_back(text, made.tab) == written(made.tab)


def test_a_bar_of_eighth_triplets_is_counted_one_and_a_and_a_bar_on_neither_grid_is_not_counted_at_all():
    third = pt.length_ticks("et")
    triplets = pt.render(pt.Tab(pt.tuning_for(None)[1], [pt.Event(third, [pt.Note(3, 5)]) for _ in range(12)], 12 * third, "4/4")).split("\n")
    assert triplets[-1].split() == ["1", "&", "a", "2", "&", "a", "3", "&", "a", "4", "&", "a"]
    sixteenths = pt.render(solo([{"notes": " ".join(["3:5 s"] * 16)}]).tab).split("\n")
    assert sixteenths[-1].split()[:8] == ["1", "e", "&", "a", "2", "e", "&", "a"]
    quintuplets = pt.render(solo([{"notes": " ".join(["3:5 s5"] * 5) + " 3:7 q 3:5 h"}]).tab).split("\n")
    assert not re.search(r"\b1\b.*\b2\b", quintuplets[-1]), "quintuplets are on neither grid, so there is no counting row to be wrong"
    mixed = pt.render(solo([{"notes": "3:5 et 3:5 et 3:5 et 3:5 s 3:5 s 3:5 s 3:5 s 3:5 h"}]).tab).split("\n")
    assert not re.search(r"\b1\b.*\b2\b", mixed[-1]), "a bar with some events on each grid is not counted"


def test_more_than_ten_bad_bars_are_listed_ten_at_a_time_with_a_count_of_the_rest():
    text = refused([{"notes": "2:8 q"}] * 14)
    assert text.startswith("14 bars cannot be used: ") and text.count("is 12 sixteenths short") == pb.SHOWN_BAD_BARS == 10 and "...and 4 more." in text and "bar 11 is" not in text and "bar 10 is" in text


def test_exactly_three_warnings_of_one_kind_stay_as_they_are_and_a_fourth_makes_one_line():
    make = lambda n: [f"bar {i}, event 2: the hand has to move: frets 1 to {10 + i} are used in two events running." for i in range(1, n + 1)]
    assert pt.group_warnings(make(3)) == make(3)
    assert pt.group_warnings(make(4))[0].startswith("4 times, e.g. bar 1, event 2") and len(pt.group_warnings(make(4))) == 1


def test_a_solo_with_no_chords_and_no_sections_still_numbers_its_bars():
    text = pt.block(solo([{"notes": BAR_A}, {"notes": BAR_B}, {"like": 1}]).tab)
    assert re.search(r"^\s+1\s+2\s+3\s*$", text, re.M), "a row of bar numbers sits above the first string"
    assert not re.search(r"Am|Opening", text)


# ---- tapping (2026-12-16) ----------------------------------------------------------------------------------------------------------------------------------------------------

TAP_BAR = "1:17t s 1:12p s 1:8p s 1:12h s 1:17t s 1:12p s 1:8p s 2:13t s 2:10p s 2:6p s 2:10h s 2:13t s 2:10p s 2:6p s 3:5 s d 3:7 s u"


def test_a_tapped_note_is_drawn_with_a_t_the_pull_offs_after_it_follow_and_the_key_names_it():
    made = solo([{"notes": TAP_BAR}])
    text = pt.block(made.tab)
    assert "-17tp12p8h12-17tp12p8-" in text and "t = tap" in text and pt.check(made.tab)[0] == []
    assert read_back(text, made.tab) == written(made.tab)
    assert [n.tech for e in made.tab.events[:4] for n in e.notes] == ["t", "p", "p", "h"]


def test_a_tap_is_the_picking_hands_so_it_is_not_a_stretch_or_a_shift_of_the_fretting_hand():
    made = solo([{"notes": TAP_BAR}])
    assert not [w for w in made.warnings if "hand has to move" in w or "stretch" in w]
    far = ["1:19t s", "1:12p s", "1:8p s", "1:12h s", "1:9 s d", "1:19t s", "1:12p s", "1:8p s"] * 2
    assert not [w for w in pp.make({"kind": "riff", "events": far}).warnings if "hand has to move" in w], "tap 19 then pull off to 12 is seven frets apart, but the fretting hand never left 12"
    plain = pp.make({"kind": "riff", "events": [e.replace("19t", "19").replace("12p", "12").replace("8p", "8") for e in far]}).warnings
    assert any("the hand has to move" in w for w in plain), "the same frets WITHOUT taps are still a shift"


def test_a_tap_that_cannot_be_made_is_an_error_naming_the_event():
    for events, fragment in ((["1:0t s"] * 16, "an open string cannot be tapped"), (["1:17t+2:5 s"] * 16, "tapping is one note at a time")):
        with pytest.raises(PracticeTabError) as problem:
            pp.make({"kind": "riff", "events": events})
        assert fragment in str(problem.value) and "event 1:" in str(problem.value)
    with pytest.raises(PracticeTabError, match="a muted note takes no technique letter"):
        pp.make({"kind": "riff", "events": ["1:xt s"] * 16})


def test_a_pick_mark_on_a_tapped_note_is_dropped_with_a_warning_like_the_other_unpicked_notes():
    made = pp.make({"kind": "riff", "events": ["1:17t s d", "1:12p s", "1:8p s", "1:12h s"] * 4})
    assert all(e.pick == "" for e in made.tab.events) and any("a tapped note is not picked" in w for w in made.warnings)


# ---- review fixes 2026-12-17 (pull request 226) ----

def test_a_chord_progression_as_the_key_is_refused_even_when_a_scale_is_given_beside_it():
    for scale in ("minor", "minor pentatonic", ""):
        text = refused([{"notes": BAR_A}], key="Am F C G", scale=scale)
        assert "chord progression" in text and "Am F C G" in text, text
    assert solo([{"notes": BAR_A}], key="A minor", scale="minor pentatonic").tab.events and solo([{"notes": BAR_A}], key="Am", scale="minor").tab.events


def test_a_chord_and_a_section_name_wider_than_a_short_bar_are_never_cut_off():
    made = solo([{"chord": "Am7", "section": "Verse", "notes": "3:5 w"}, {"chord": "F#m7b5", "section": "Pre-chorus", "notes": "3:5 w"}, {"notes": "3:5 h 3:7 h"}])
    text = pt.block(made.tab)
    assert "1 Am7" in text and "Verse" in text and "2 F#m7b5" in text and "Pre-chorus" in text, text
    assert read_back(text, made.tab) == written(made.tab), "making a bar wider for its label must not move or lose a note"


# ---- review of pull request 226, round four ----

FIVE_IN_A_BEAT = ["3:5 {0}", "3:7 {0}", "3:5 {0}", "3:7 {0}", "3:5 {0}"]


def test_two_different_rhythms_that_have_no_beat_counting_do_not_draw_the_same_tab():
    quick = pp.make({"kind": "riff", "title": "T", "events": [e.format("s5") for e in FIVE_IN_A_BEAT] + ["3:7 q", "3:5 h"]})
    slow = pp.make({"kind": "riff", "title": "T", "events": [e.format("e5") for e in FIVE_IN_A_BEAT] + ["3:7 q", "3:5 q"]})
    assert [e.ticks for e in quick.tab.events][-2:] != [e.ticks for e in slow.tab.events][-2:] and sum(e.ticks for e in quick.tab.events) == sum(e.ticks for e in slow.tab.events)
    drawn_quick, drawn_slow = pt.render(quick.tab), pt.render(slow.tab)
    assert drawn_quick != drawn_slow, "the same seven notes in two different rhythms must not look identical"
    last_row = lambda text: text.split("\n")[-1]
    assert last_row(drawn_quick).split() == ["s5", "s5", "s5", "s5", "s5", "q", "h"] and last_row(drawn_slow).split() == ["e5", "e5", "e5", "e5", "e5", "q", "q"]
    assert "letters under the notes are note lengths" in pt.legend(quick.tab) and "5 = quintuplet" in pt.legend(quick.tab)
    assert read_back(drawn_quick, quick.tab) == written(quick.tab), "the lengths under the notes do not disturb reading the notes back"


def test_a_bar_that_has_beat_counting_still_shows_it_and_no_length_letters():
    sixteenths = pp.make({"kind": "riff", "title": "T", "events": ["3:5 s", "3:7 s", "3:5 s", "3:7 s"] * 4})
    drawn = pt.render(sixteenths.tab)
    assert drawn.split("\n")[-1].split()[:4] == ["1", "e", "&", "a"] and "letters under the notes" not in pt.legend(sixteenths.tab)
    seven_eight = pp.make({"kind": "riff", "title": "T", "time": "7/8", "events": ["3:5 e"] * 7})
    assert "letters under the notes" not in pt.legend(seven_eight.tab), "bars that are not in quarter-note beats are left as they were"


def test_each_length_word_stands_exactly_under_its_own_note_and_every_row_has_the_same_length():
    made = pp.make({"kind": "riff", "title": "T", "events": [e.format("s5") for e in FIVE_IN_A_BEAT] + ["3:7 q", "3:5 h"]})
    rows = pt.render(made.tab).split("\n")
    string_rows = [row for row in rows if re.match(r"^[A-Za-z#]\S?\s*\|", row)]
    length_row = rows[-1]
    third = next(row for row in string_rows if "5" in row and "7" in row)
    note_starts = [m.start() for m in re.finditer(r"\d+", third[third.index("|") + 1:])]
    prefix = third.index("|") + 1
    assert [start + prefix for start in note_starts] == [start for start in (m.start() for m in re.finditer(r"\S+", length_row))], (third, length_row)
    assert len({len(row) for row in string_rows}) == 1 and len(length_row.rstrip()) <= len(string_rows[0])
