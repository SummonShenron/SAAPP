"""Practice tabs made by code (backend/utils/practice_tabs.py, backend/utils/practice_patterns.py): the tunings, the note language riffs are written in, the checks, the drawing, and the shapes built from theory.
The pitch of every fret is worked out here from the real open-string pitches (E2 A2 D3 G3 B3 E4 are MIDI 40 45 50 55 59 64), not from the module under test. No model, no network."""
import ast
import pathlib
import re

import pytest

from backend.utils import practice_patterns as pp
from backend.utils import practice_tabs as pt

S = pt.BASE["s"]          # a sixteenth in ticks: every length here is written in terms of it, never as raw ticks (pt.TPQ is 480)

ROOT = pathlib.Path(__file__).resolve().parents[2]
STANDARD = [64, 59, 55, 50, 45, 40]            # string 1 (high e) first
NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def make(**args):
    return pp.make({"kind": "sweep", "key": "A", "quality": "minor", **args})


def frets_of(tab):
    return [(e.notes[0].string, e.notes[0].fret) for e in tab.events if e.notes]


# ---- tunings ---------------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("spec,expected", [
    ("standard", [64, 59, 55, 50, 45, 40]), ("", [64, 59, 55, 50, 45, 40]), (None, [64, 59, 55, 50, 45, 40]), ("E standard", [64, 59, 55, 50, 45, 40]),
    ("drop d", [64, 59, 55, 50, 45, 38]), ("Drop-D tuning", [64, 59, 55, 50, 45, 38]), ("D drop", [64, 59, 55, 50, 45, 38]),
    ("drop a", [59, 54, 50, 45, 40, 33]), ("Drop A", [59, 54, 50, 45, 40, 33]),
    ("half step down", [63, 58, 54, 49, 44, 39]), ("Eb", [63, 58, 54, 49, 44, 39]),
    ("d standard", [62, 57, 53, 48, 43, 38]), ("drop c", [62, 57, 53, 48, 43, 36]), ("dadgad", [62, 57, 55, 50, 45, 38]),
    ("7 string standard", [64, 59, 55, 50, 45, 40, 35]), ("7-string", [64, 59, 55, 50, 45, 40, 35]), ("7 string drop a", [64, 59, 55, 50, 45, 40, 33]),
    ("D A D G B E", [64, 59, 55, 50, 45, 38]), ("dadgbe", [64, 59, 55, 50, 45, 38]), ("A E A D F# B", [59, 54, 50, 45, 40, 33]), ("E A D G B E", [64, 59, 55, 50, 45, 40]),
])
def test_a_tuning_is_read_from_its_name_or_from_its_notes_into_the_real_pitches(spec, expected):
    assert pt.tuning_for(spec)[1] == expected


@pytest.mark.parametrize("spec", ["banana", "E A", "D A D G B E F G H", "lowest"])
def test_a_tuning_that_cannot_be_read_says_how_to_name_one(spec):
    with pytest.raises(pt.PracticeTabError, match="tuning"):
        pt.tuning_for(spec)


def test_the_label_of_each_string_and_the_tuning_line():
    assert pt.string_labels(pt.tuning_for("standard")[1]) == ["e", "B", "G", "D", "A", "E"]
    assert pt.string_labels(pt.tuning_for("drop d")[1]) == ["e", "B", "G", "D", "A", "D"], "the high string is always lower case"
    assert pt.string_labels(pt.tuning_for("drop a")[1]) == ["b ", "F#", "D ", "A ", "E ", "A "], "labels share a width so the bar lines line up"
    assert pt.tuning_line("drop d", pt.tuning_for("drop d")[1]) == "drop d: D A D G B E (low to high)"


def test_note_names_and_pitch_classes():
    assert [pt.pc_of(n) for n in ("C", "c#", "Db", "F#", "Gb", "Bb", "B", "E#", "A♯", "B♭")] == [0, 1, 1, 6, 6, 10, 11, 5, 10, 10]
    assert [pt.pc_of(n) for n in ("H", "", None, "C##", "Cb4")] == [None, None, None, None, None]
    assert pt.pc_name(10) == "A#" and pt.pc_name(10, flats=True) == "Bb"


# ---- the note language -------------------------------------------------------------------------------------------------------------------------------------

def test_events_are_read_with_their_lengths_picks_and_techniques():
    events, errors = pt.parse_events(["3:5 s d", "2:5", "1:12h", "1:5p", "r q", "5:7+4:7 e. u", "6:x et", "2:7/ s", "2:5\\", "1:14b", "1:14~ h"], 6)
    assert errors == []
    assert [e.ticks for e in events] == [S, S, S, S, 4 * S, 3 * S, 4 * S // 3, S, S, S, 8 * S], "a missing length repeats the one before"
    assert [e.pick for e in events][:6] == ["d", "", "", "", "", "u"]
    assert [(n.string, n.fret, n.tech) for n in events[2].notes] == [(1, 12, "h")] and [(n.string, n.fret) for n in events[5].notes] == [(5, 7), (4, 7)]
    assert events[4].notes == [] and events[6].notes[0].fret is None and events[6].notes[0].tech == "x"
    assert [n.tech for e in events[7:11] for n in e.notes] == ["/", "\\", "b", "~"]
    assert pt.parse_events(["1:5"], 6)[0][0].ticks == pt.BASE["e"], "the first event with no length is an eighth"


@pytest.mark.parametrize("word,ticks", [("w", 16 * S), ("h", 8 * S), ("q", 4 * S), ("e", 2 * S), ("s", S), ("q.", 6 * S), ("e.", 3 * S), ("s.", 3 * S // 2), ("qt", 8 * S // 3), ("et", 4 * S // 3), ("st", 2 * S // 3),
                                        ("32", S // 2), ("32.", 3 * S // 4), ("32t", S // 3), ("s5", 4 * S // 5), ("e5", 8 * S // 5), ("q5", 16 * S // 5)])
def test_lengths_in_ticks_and_back_into_words(word, ticks):
    assert pt.length_ticks(word) == ticks and pt.length_word(ticks) == word


def test_a_sextuplet_is_six_in_the_time_of_four_which_is_the_same_length_as_a_triplet_and_every_length_is_a_whole_number_of_ticks():
    assert pt.length_ticks("s6") == pt.length_ticks("st") and pt.length_ticks("e6") == pt.length_ticks("et") and pt.length_word(pt.length_ticks("s6")) == "st"
    for base in pt.BASE:
        for suffix in ("", ".", "t", "5", "6"):
            top, bottom = pt.SUFFIX_RATIO[suffix]
            assert pt.BASE[base] * top % bottom == 0, (base, suffix)
            assert pt.length_ticks(base + suffix) == pt.BASE[base] * top // bottom
    assert pt.length_ticks("s5") * 5 == pt.length_ticks("q") and pt.length_ticks("32") * 8 == pt.length_ticks("q") and pt.length_ticks("x") is None and pt.length_ticks("s7") is None


@pytest.mark.parametrize("item,fragment", [
    ("3-5", "is not string:fret"), ("x", "is not string:fret"), ("3:25z", "is not string:fret"), ("3:5 zz", "neither a length"), ("3:5 s d d2", "neither a length"), ("", "is empty"),
    ("3:xh", "muted note takes no technique letter"), ("1:5+", "is not string:fret"),
])
def test_an_event_that_cannot_be_read_is_named_by_its_number_and_text(item, fragment):
    events, errors = pt.parse_events(["1:5", item], 6)
    assert len(errors) == 1 and errors[0].startswith("event 2") and fragment in errors[0]


@pytest.mark.parametrize("bad", [None, [], "3:5", 5, {}])
def test_events_must_be_a_non_empty_list(bad):
    assert pt.parse_events(bad, 6) == ([], ["events: give a list of events, one string each, like \"3:5 s d\"."])


# ---- the checks --------------------------------------------------------------------------------------------------------------------------------------------

def tab_of(items, tuning="standard", measure=16 * S, meter="4/4"):
    events, errors = pt.parse_events(items, len(pt.tuning_for(tuning)[1]))
    assert errors == []
    return pt.Tab(pt.tuning_for(tuning)[1], events, measure, meter, tuning)


@pytest.mark.parametrize("items,fragment", [
    (["7:5 s"], "string 7 does not exist"), (["0:5 s"], "string 0 does not exist"), (["1:25 s"], "fret 25 is off the neck"), (["2:5+2:7 s"], "two notes on string 2 at once"),
    (["1:5h s"], "needs the event before it to have a played note on the same string"), (["2:5 s", "1:7h"], "needs the event before it to have a played note on the same string"),
    (["1:5 s", "1:3h"], "goes UP"), (["1:5 s", "1:7p"], "goes DOWN"), (["1:5 s", "1:3/"], "goes UP"), (["1:5 s", "1:7\\"], "goes DOWN"), (["1:5 s", "1:5h"], "goes UP"), (["1:5 s", "1:5p"], "goes DOWN"),
    (["r s", "1:5p"], "needs the event before"), (["1:x s", "1:5h"], "needs the event before"),
])
def test_what_cannot_be_played_is_an_error_that_says_which_event(items, fragment):
    errors, _ = pt.check(tab_of(items, measure=S * len(items)))
    assert any(fragment in e for e in errors), errors


def test_an_event_over_a_bar_line_and_too_long_a_tab_are_errors():
    errors, _ = pt.check(tab_of(["1:5 h", "1:7 h", "1:5 h"], measure=12 * S))
    assert any("event 2 runs over the bar line of bar 1" in e for e in errors)
    errors, _ = pt.check(tab_of(["1:5 s"] * (pt.MAX_EVENTS + 1), measure=S * (pt.MAX_EVENTS + 1)))
    assert errors == [f"too long: {pt.MAX_EVENTS + 1} events (a practice tab is at most {pt.MAX_EVENTS})."]
    assert pt.check(tab_of(["1:5 s"] * pt.MAX_EVENTS, measure=S * pt.MAX_EVENTS))[0] == []
    errors, _ = pt.check(tab_of(["1:5 s"] * 20, measure=S))
    assert any("bars" in e and "too long" in e for e in errors)
    assert pt.check(pt.Tab([64], [], 16 * S, "4/4")) == (["the tab has no events."], [])


def test_a_stretch_a_shift_and_a_short_last_bar_are_warnings_not_errors():
    errors, warnings = pt.check(tab_of(["6:1+5:6 e", "4:3 e"], measure=4 * S))
    assert errors == [] and any("event 1" in w and "stretch of 5 frets" in w for w in warnings)
    errors, warnings = pt.check(tab_of(["6:2 s", "6:9 s"], measure=2 * S))
    assert errors == [] and any("the hand has to move" in w for w in warnings)
    assert not any("hand has to move" in w for w in pt.check(tab_of(["6:2 s", "6:7 s"], measure=2 * S))[1]), "five frets apart is one hand position"
    assert any("hand has to move" in w for w in pt.check(tab_of(["6:2 s", "6:8 s"], measure=2 * S))[1]), "six frets apart is a move"
    errors, warnings = pt.check(tab_of(["6:2 s", "6:9/ s"], measure=2 * S))
    assert not any("hand has to move" in w for w in warnings), "a slide is how the hand moves"
    errors, warnings = pt.check(tab_of(["1:5 q", "1:7 q", "1:8 q"], measure=16 * S))
    assert errors == [] and any("the last bar was short by" in w and "4 sixteenth notes" in w for w in warnings)
    errors, warnings = pt.check(tab_of(["1:5 s", "2:5 s", "3:5 s"], measure=3 * S))
    assert errors == [] and warnings == [], "open strings and a three-fret hand are fine"


def test_a_pick_on_a_hammer_on_is_dropped_with_a_warning():
    tab = tab_of(["1:5 s d", "1:8h s u"], measure=2 * S)
    errors, warnings = pt.check(tab)
    assert errors == [] and tab.events[1].pick == "" and any("is not picked" in w for w in warnings)


def test_notes_outside_a_named_scale_are_listed_once_in_order_and_muted_notes_are_ignored():
    tab = tab_of(["3:2 s", "3:3 s", "1:x s", "3:3 s", "3:1 s"], measure=5 * S)        # A, A#, (muted), A#, G#
    assert pt.outside_scale(tab, 9, pp.SCALES["minor"]) == ["A#", "G#"]
    assert pt.outside_scale(tab, 5, pp.SCALES["major"]) == ["Ab"], "in F major A# is Bb and is allowed; the wrong note is spelled with flats there"


# ---- the drawing ---------------------------------------------------------------------------------------------------------------------------------------------

def test_a_small_tab_is_drawn_exactly_so():
    tab = tab_of(["3:5 s d", "2:5 s d", "1:5 s d", "1:8h", "1:5p", "2:5 s u", "3:5 s u", "2:10 s u"], measure=8 * S, meter="2/4")
    assert pt.render(tab) == "\n".join([
        "   v v v     ^ ^ ^",
        "e|-----5h8p5-------|",
        "B|---5-------5---10|",
        "G|-5-----------5---|",
        "D|-----------------|",
        "A|-----------------|",
        "E|-----------------|",
        "   1 e & a 2 e & a"])


def string_rows(text):
    return [line for line in text.split("\n") if re.match(r"^[A-Za-z#]\S?\s*\|", line)]


def test_every_string_line_of_a_drawn_tab_is_the_same_length_and_each_pick_mark_sits_over_its_note():
    for items in (["3:5 s d", "2:5 s d", "1:12 s d", "1:15h", "1:12p", "2:12 s u", "3:12 s u", "4:10+3:9 s u"],
                  ["6:10 e d", "5:12 e u", "4:1 e d", "3:3 e u", "6:x e d", "2:11b e u", "2:13~ e d", "1:5 e u"]):
        tab = tab_of(items, measure=sum(e.ticks for e in pt.parse_events(items, 6)[0]), meter="x")
        text = pt.render(tab)
        rows = string_rows(text)
        assert len(rows) == 6 and len({len(row) for row in rows}) == 1, text
        picks = text.split("\n")[0]
        assert picks.strip() and all(len(picks) <= len(rows[0]) for _ in [0])
        for column, mark in enumerate(picks):
            if mark in "v^":
                assert any(row[column].isdigit() or row[column] == "x" for row in rows), (column, text)


def test_double_digit_frets_keep_every_column_in_line_and_a_connector_sits_between_its_two_frets():
    tab = tab_of(["1:5 s d", "1:12h", "1:5p", "2:7 s d", "2:10/", "2:7\\"], measure=6 * S, meter="6/16")
    assert pt.render(tab) == "\n".join([
        "   v      v",
        "e|-5h12p5-------|",
        "B|--------7/10\\7|",
        "G|--------------|",
        "D|--------------|",
        "A|--------------|",
        "E|--------------|"])


def test_a_bend_and_vibrato_follow_their_fret_and_a_muted_note_is_an_x():
    tab = tab_of(["2:7b s d", "2:9~ s u", "3:x s d"], measure=3 * S, meter="3/16")
    assert pt.render(tab) == "\n".join([
        "   v  ^  v",
        "e|--------|",
        "B|-7b-9~--|",
        "G|-------x|",
        "D|--------|",
        "A|--------|",
        "E|--------|"])


def test_a_long_tab_is_wrapped_at_bar_lines_within_the_width_and_a_bar_longer_than_a_line_is_split():
    items = ["1:5 s d", "2:5 s u"] * 6
    tab = tab_of(items, measure=4 * S, meter="2/4")
    blocks = pt.render(tab, max_width=20).split("\n\n")
    assert len(blocks) > 1 and all(len(line) <= 20 for b in blocks for line in b.split("\n"))
    assert all(b.split("\n")[1].endswith("|") for b in blocks), "a line that ends on a bar line closes it"
    one_bar = tab_of(items, measure=12 * S, meter="12/16")
    blocks = pt.render(one_bar, max_width=24).split("\n\n")
    assert len(blocks) > 1 and all(len(line) <= 24 for b in blocks for line in b.split("\n"))
    assert not blocks[0].split("\n")[1].endswith("|") and blocks[-1].split("\n")[1].endswith("|"), "no bar line inside a bar"


def test_the_count_shows_for_sixteenths_in_quarter_note_bars_and_not_for_odd_bars():
    even = pt.render(tab_of(["1:5 s d", "2:5 s u"] * 4, measure=8 * S, meter="2/4")).split("\n")
    assert even[-1].strip() == "1 e & a 2 e & a" and even[0].strip() == "v ^ v ^ v ^ v ^"
    odd = pt.render(tab_of(["1:5 s d"] * 7, measure=7 * S, meter="7/16")).split("\n")
    assert not any(line.strip().startswith("1 e") for line in odd)
    triplets = pt.render(tab_of(["1:5 et d"] * 6, measure=8 * S, meter="2/4")).split("\n")
    assert not any(line.strip().startswith("1 e") for line in triplets), "an eighth-note triplet is off the sixteenth grid"


def test_the_block_has_a_heading_the_tuning_the_meter_the_tempo_and_a_key_of_only_what_is_used():
    tab = tab_of(["3:5 s d", "3:8h", "3:5p", "2:5 s u"], measure=4 * S, meter="1/4")
    tab.title, tab.tempo, tab.repeat = "Test run", 90, True
    text = pt.block(tab)
    assert text.startswith("Test run\nstandard: E A D G B E (low to high)\n1/4, quarter note = 90 bpm, repeat\n\n")
    assert text.endswith("v = down pick, ^ = up pick, h = hammer-on, p = pull-off")
    tab.title, tab.tempo, tab.repeat = "", None, False
    plain = pt.block(tab)
    assert plain.startswith("standard: E A D G B E (low to high)\n1/4\n\n") and "bpm" not in plain
    no_marks = pt.block(tab_of(["3:5 s", "2:5 s"], measure=2 * S, meter="2/16"))
    assert "=" not in no_marks.split("\n")[-1], "no key line when no technique or pick is used"


def test_a_tempo_ladder_climbs_to_the_target_and_a_bad_target_gives_none():
    assert pt.tempo_ladder(100) == [60, 70, 80, 90, 100] and pt.tempo_ladder("120") == [72, 84, 96, 108, 120] and pt.tempo_ladder(110) == [66, 76, 88, 100, 110]
    assert pt.tempo_ladder(40) == [32, 36, 40], "a step under the slowest tempo (30) is left out"
    assert pt.tempo_ladder(None) == [] and pt.tempo_ladder("fast") == [] and pt.tempo_ladder(10) == [] and pt.tempo_ladder(400) == []


# ---- reading a key and a quality -----------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text,expected", [
    ("A", (9, "")), ("a", (9, "")), ("F#", (6, "")), ("Bb minor", (10, "minor")), ("Am", (9, "m")), ("C# harmonic minor", (1, "harmonic minor")), ("B flat", (10, "")), ("E sharp major", (5, "major")),
    ("B blues", (11, "blues")), ("c#m", (1, "m")), ("Bbm", (10, "m")), ("Eb", (3, "")), ("D dorian", (2, "dorian")), ("hello", (None, "")), ("", (None, "")), (None, (None, "")), ("H", (None, "")),
])
def test_a_key_is_read_into_a_root_and_what_follows(text, expected):
    assert pp.parse_key(text) == expected


@pytest.mark.parametrize("text,expected", [("minor", "minor"), ("Natural Minor", "minor"), ("aeolian", "minor"), ("pentatonic", "minor pentatonic"), ("minor-pentatonic", "minor pentatonic"),
                                          ("harmonic", "harmonic minor"), ("Phrygian Dominant", "phrygian dominant"), ("spanish", "phrygian dominant"), ("ionian", "major"), ("nonsense", None), ("", None)])
def test_scale_names_and_their_other_names(text, expected):
    assert pp.find_scale(text) == expected


@pytest.mark.parametrize("text,expected", [("minor", "minor"), ("m7", "minor 7"), ("maj7", "major 7"), ("dom7", "dominant 7"), ("7", "dominant 7"), ("dim7", "diminished 7"), ("m7b5", "half diminished"),
                                          ("minor arpeggio", "minor"), ("major triad", "major"), ("dorian", None), ("", None)])
def test_arpeggio_names_and_their_other_names(text, expected):
    assert pp.find_arpeggio(text) == expected


# ---- the shapes ------------------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("args,frets", [
    ({"key": "A", "quality": "minor"}, [(5, 12), (4, 14), (3, 14), (2, 13), (1, 12)]),                       # A E A C E, the standard five-string minor shape
    ({"key": "C", "quality": "major"}, [(5, 3), (4, 5), (3, 5), (2, 5), (1, 3)]),                           # C G C E G
    ({"key": "E", "quality": "minor", "tuning": "drop d"}, [(5, 7), (4, 9), (3, 9), (2, 8), (1, 7)]),        # E B E G B
    ({"key": "A", "quality": "minor", "strings": 6}, [(6, 5), (5, 7), (4, 7), (3, 5), (2, 5), (1, 5)]),     # A E A C E A
    ({"key": "C", "quality": "major", "strings": 3}, [(3, 5), (2, 5), (1, 3)]),
])
def test_the_standard_sweep_shapes_come_out_of_the_search(args, frets):
    made = make(direction="up", **args)
    assert frets_of(made.tab) == frets


def test_a_sweep_goes_up_down_picked_and_back_down_up_picked_with_the_top_flourish_when_one_fits():
    made = make(strings=6)
    events = made.tab.events
    assert [(e.notes[0].string, e.notes[0].fret, e.notes[0].tech, e.pick) for e in events] == [
        (6, 5, "", "d"), (5, 7, "", "d"), (4, 7, "", "d"), (3, 5, "", "d"), (2, 5, "", "d"), (1, 5, "", "d"), (1, 8, "h", ""), (1, 5, "p", ""),
        (2, 5, "", "u"), (3, 5, "", "u"), (4, 7, "", "u"), (5, 7, "", "u")]
    assert made.tab.measure_ticks == 12 * S and made.tab.meter == "3/4" and made.tab.repeat is True
    five = make()
    assert [e.pick for e in five.tab.events] == ["d"] * 5 + ["u"] * 3 and any("no chord tone sits within four frets" in w for w in five.warnings)
    assert [e.pick for e in make(direction="down").tab.events] == ["u"] * 5 and [e.notes[0].string for e in make(direction="down").tab.events] == [1, 2, 3, 4, 5]
    assert len(make(flourish="false", strings=6).tab.events) == 10


def test_every_sweep_in_every_key_quality_tuning_and_string_count_is_one_note_per_string_rising_and_inside_four_frets():
    built = 0
    for tuning, open_pitches in (("standard", STANDARD), ("drop d", [64, 59, 55, 50, 45, 38]), ("drop a", [59, 54, 50, 45, 40, 33]), ("7 string standard", [64, 59, 55, 50, 45, 40, 35]),
                                 ("dadgad", [62, 57, 55, 50, 45, 38])):
        for root, name in enumerate(NAMES):
            for quality, intervals in pp.ARPEGGIOS.items():
                for strings in range(3, min(6, len(open_pitches)) + 1):
                    made = pp.make({"kind": "sweep", "key": name, "quality": quality, "tuning": tuning, "strings": strings, "direction": "up"})
                    built += 1
                    notes = [e.notes[0] for e in made.tab.events]
                    pitches = [open_pitches[n.string - 1] + n.fret for n in notes]
                    assert len(notes) == strings and len({n.string for n in notes}) == strings
                    assert [n.string for n in notes] == sorted((n.string for n in notes), reverse=True) and all(b - a == 1 for a, b in zip((n.string for n in notes[1:]), (n.string for n in notes)))
                    assert pitches == sorted(pitches) and len(set(pitches)) == len(pitches), "rising, never repeating"
                    assert pitches[0] % 12 == root and all((p - root) % 12 in intervals for p in pitches), (tuning, name, quality, strings)
                    assert max(n.fret for n in notes) - min(n.fret for n in notes) <= 3 and max(n.fret for n in notes) <= pt.MAX_FRET
                    assert pt.check(made.tab)[0] == []
    assert built == 5 * 12 * 10 * 4, "every combination was built"


@pytest.mark.parametrize("kind,key,quality", [(k, root, q) for k, table in (("scale", pp.SCALES), ("arpeggio", pp.ARPEGGIOS)) for root in ("C", "F#", "Bb", "E") for q in table])
def test_every_scale_and_arpeggio_run_has_only_notes_of_it_ascending_then_descending_without_repeating_the_top(kind, key, quality):
    made = pp.make({"kind": kind, "key": key, "quality": quality})
    root, rest = pp.parse_key(key)
    intervals = (pp.SCALES if kind == "scale" else pp.ARPEGGIOS)[quality]
    pitches = [STANDARD[e.notes[0].string - 1] + e.notes[0].fret for e in made.tab.events]
    assert all((p - root) % 12 in intervals for p in pitches)
    top = max(pitches)
    peak = pitches.index(top)
    assert pitches[:peak + 1] == sorted(set(pitches[:peak + 1])) and pitches.count(top) == 1
    assert pitches[peak:] == sorted(pitches[peak:], reverse=True)
    assert pitches[0] % 12 == root and min(pitches) == pitches[0], "the run starts on the root"
    assert pt.check(made.tab)[0] == [] and made.tab.measure_ticks == sum(e.ticks for e in made.tab.events)


def test_a_scale_box_is_the_familiar_one_and_a_position_moves_it():
    made = pp.make({"kind": "scale", "key": "A", "quality": "minor pentatonic", "direction": "up"})
    assert frets_of(made.tab) == [(6, 5), (6, 8), (5, 5), (5, 7), (4, 5), (4, 7), (3, 5), (3, 7), (2, 5), (2, 8), (1, 5), (1, 8)], "box one: two notes on each string"
    moved = pp.make({"kind": "scale", "key": "A", "quality": "minor pentatonic", "direction": "up", "position": 12})
    assert frets_of(moved.tab)[0] == (6, 12) and all(f >= 12 for _, f in frets_of(moved.tab))
    assert pp.make({"kind": "scale", "key": "E", "quality": "minor pentatonic", "direction": "up"}).tab.events[0].notes[0].fret == 0, "the root on an open string: the open position"


def test_legato_groups_and_thirds_change_the_run_the_way_their_names_say():
    base = [(e.notes[0].string, e.notes[0].fret) for e in pp.make({"kind": "scale", "key": "A", "quality": "minor pentatonic", "direction": "up"}).tab.events]
    legato = pp.make({"kind": "scale", "key": "A", "quality": "minor pentatonic", "direction": "up", "technique": "legato"}).tab.events
    assert [(e.notes[0].string, e.notes[0].fret) for e in legato] == base
    assert [e.notes[0].tech for e in legato] == ["", "h"] * 6 and [e.pick for e in legato][:4] == ["d", "", "d", ""]
    assert all(e.pick == "" for e in legato if e.notes[0].tech) and all(e.pick for e in legato if not e.notes[0].tech)
    down = pp.make({"kind": "scale", "key": "A", "quality": "minor pentatonic", "direction": "down", "technique": "legato"}).tab.events
    assert [e.notes[0].tech for e in down] == ["", "p"] * 6
    threes = pp.make({"kind": "scale", "key": "A", "quality": "minor pentatonic", "direction": "up", "variation": "groups3"}).tab.events
    order = [base.index((e.notes[0].string, e.notes[0].fret)) for e in threes]
    assert order == [i + k for i in range(10) for k in range(3)]
    fours = [base.index((e.notes[0].string, e.notes[0].fret)) for e in pp.make({"kind": "scale", "key": "A", "quality": "minor pentatonic", "direction": "up", "variation": "groups4"}).tab.events]
    assert fours == [i + k for i in range(9) for k in range(4)]
    thirds = [base.index((e.notes[0].string, e.notes[0].fret)) for e in pp.make({"kind": "scale", "key": "A", "quality": "minor pentatonic", "direction": "up", "variation": "thirds"}).tab.events]
    assert thirds == [x for i in range(10) for x in (i, i + 2)]
    both = [base.index((e.notes[0].string, e.notes[0].fret)) for e in pp.make({"kind": "scale", "key": "A", "quality": "minor pentatonic", "variation": "groups3"}).tab.events]
    assert both[:30] == order and both[30:33] == [10, 9, 10] and both[-3:] == [1, 2, 1], "going back down drops the top note and the bottom one, so it loops without repeating either"


def test_rhythm_sets_the_note_length_and_the_meter_follows_the_length_of_the_pattern():
    assert make(rhythm="8ths").tab.events[0].ticks == 2 * S and make(rhythm="8ths").tab.meter == "4/4" and make(rhythm="eighths").tab.events[0].ticks == 2 * S
    assert make(rhythm="triplets").tab.events[0].ticks == 4 * S // 3 and "triplets" in make(rhythm="triplets").tab.meter
    assert make().tab.meter == "2/4" and make(strings=6).tab.meter == "3/4" and make(strings=3).tab.meter == "1/4"
    assert pp.make({"kind": "sweep", "key": "A", "quality": "minor", "strings": 3, "direction": "up"}).tab.meter == "3/16"


# ---- from the tool's arguments, and riffs -----------------------------------------------------------------------------------------------------------------------------

def test_the_same_arguments_always_make_the_same_tab():
    args = {"kind": "sweep", "key": "F#", "quality": "dominant 7", "tuning": "drop a", "tempo": 96}
    assert pt.block(pp.make(args).tab) == pt.block(pp.make(dict(args)).tab)


def test_a_riff_is_checked_drawn_and_looped_by_the_bar():
    made = pp.make({"kind": "riff", "title": "Chug", "tuning": "drop d", "time": "4/4", "tempo": 110,
                    "events": ["6:0 e d", "6:0 e d", "6:3 e u", "6:0 e d", "6:5 e u", "6:0 e d", "6:0 e d", "6:3 e u"]})
    assert made.tab.title == "Chug" and made.tab.meter == "4/4" and made.tab.measure_ticks == 16 * S and made.tab.repeat is False and made.ladder == [66, 76, 88, 100, 110]
    assert made.warnings == [] and made.summary == []
    text = pt.block(made.tab)
    assert "D|" in text and text.startswith("Chug\ndrop d: D A D G B E (low to high)\n4/4, quarter note = 110 bpm\n")


def test_a_riff_with_notes_outside_the_named_scale_gets_a_warning_and_one_inside_none():
    inside = pp.make({"kind": "riff", "key": "E", "scale": "minor pentatonic", "events": ["6:0 e d", "6:3 e u", "6:5 e d", "5:2 e u"], "time": "2/4"})
    assert inside.warnings == []
    outside = pp.make({"kind": "riff", "key": "E", "scale": "minor pentatonic", "events": ["6:0 e d", "6:1 e u", "6:5 e d", "5:3 e u"], "time": "2/4"})
    assert any("not in E minor pentatonic: F, C" in w for w in outside.warnings)
    with pytest.raises(pt.PracticeTabError, match="key and scale"):
        pp.make({"kind": "riff", "key": "E", "scale": "wobbly", "events": ["6:0 e"]})


@pytest.mark.parametrize("args,fragment", [
    ({"kind": "banana"}, "kind: use one of"), ({"kind": "sweep"}, "key: give the root note"), ({"kind": "sweep", "key": "A", "quality": "wobbly"}, "not one I can build"),
    ({"kind": "scale", "key": "A", "quality": "dominant 7"}, "not one I can build"), ({"kind": "sweep", "key": "A", "rhythm": "fast"}, "rhythm: use one of"),
    ({"kind": "sweep", "key": "A", "direction": "sideways"}, "direction: use up, down or both"), ({"kind": "sweep", "key": "A", "strings": 9}, "strings: 9 is out of range (2 to 6)"),
    ({"kind": "sweep", "key": "A", "strings": 2}, "at least 3 strings"), ({"kind": "sweep", "key": "A", "strings": 5, "lowest_string": 3}, "lowest_string 3 cannot hold 5 strings"),
    ({"kind": "scale", "key": "A", "variation": "spiral"}, "variation: use one of"), ({"kind": "sweep", "key": "A", "tempo": 5}, "tempo: 5 is out of range"),
    ({"kind": "sweep", "key": "A", "tempo": "fast"}, "tempo: 'fast' is not a number"), ({"kind": "sweep", "key": "A", "tuning": "banana"}, "tuning"),
    ({"kind": "riff"}, "events: give a list"), ({"kind": "riff", "events": ["1:5", "1:99"]}, "fret 99"), ({"kind": "riff", "events": ["1:5 q"], "time": "4/3"}, "time: use a signature"),
    ({"kind": "riff", "events": ["1:5h q"]}, "needs the event before it"), ({"kind": "riff", "events": ["1:5 q", "7:3 q"]}, "string 7 does not exist"),
    ({"kind": "riff", "events": ["1:5 w", "1:7 q"], "time": "3/4"}, "runs over the bar line"), ({"kind": "riff", "events": ["1:5 q", "oops"]}, "event 2 (oops)"),
])
def test_an_argument_that_cannot_be_used_raises_one_sentence_that_says_what_to_change(args, fragment):
    with pytest.raises(pt.PracticeTabError) as caught:
        pp.make(args)
    assert fragment in str(caught.value), str(caught.value)


def test_a_position_and_a_number_with_a_suffix_are_accepted_and_the_closest_shape_to_the_position_is_chosen():
    assert pp.make({"kind": "sweep", "key": "A", "quality": "minor", "position": "12th", "direction": "up"}).tab.events[0].notes[0].fret == 12
    assert pp.make({"kind": "sweep", "key": "A", "quality": "minor", "position": 0, "direction": "up"}).tab.events[0].notes[0].fret in (0, 12)
    low = pp.make({"kind": "sweep", "key": "E", "quality": "minor", "strings": 6, "direction": "up", "position": 0}).tab.events[0].notes[0].fret
    assert low == 0, "an open-string shape is kept when the position asks for it"


def test_no_module_here_logs_anything():
    for name in ("practice_tabs.py", "practice_patterns.py", "practice_mix.py", "practice_bars.py", "practice_sources.py"):
        tree = ast.parse((ROOT / "backend/utils" / name).read_text(encoding="utf-8"))
        assert not [n for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id in ("logger", "logging", "print")], name


def test_a_run_on_too_few_strings_to_hold_a_scale_is_refused_and_the_string_choice_is_checked_directly():
    with pytest.raises(pt.PracticeTabError, match="hold only"):
        pp.make({"kind": "scale", "key": "A", "quality": "minor pentatonic", "strings": 2})
    assert pp._used_strings(6, None, None, 5) == [5, 4, 3, 2, 1] and pp._used_strings(6, 3, 5, 5) == [5, 4, 3]
    for how_many, lowest in ((1, None), (7, None), (3, 2), (3, 7)):
        with pytest.raises(pt.PracticeTabError):
            pp._used_strings(6, how_many, lowest, 5)


def test_a_key_is_named_the_way_the_person_wrote_it_and_the_usual_way_when_they_gave_no_sign():
    title = lambda key, quality="minor": pp.make({"kind": "arpeggio", "key": key, "quality": quality}).tab.title
    assert title("F#") == "F# minor arpeggio" and title("Gb") == "Gb minor arpeggio" and title("A#") == "A# minor arpeggio" and title("Bb") == "Bb minor arpeggio"
    assert title("B flat") == "Bb minor arpeggio" and title("C sharp") == "C# minor arpeggio"
    assert title("D", "major").startswith("D major") and title("F", "major").startswith("F major")
    scale = pp.make({"kind": "scale", "key": "Bb", "quality": "major"}).tab.title
    assert scale == "Bb major scale"
    # with no sign, the usual spelling of the key: Bb, not A#, for the relative minors of flat keys is handled by the root; D minor and G minor are flat keys
    assert pp.spell_flats("D", 2, "minor") is True and pp.spell_flats("D", 2, "major") is False and pp.spell_flats("E", 4, "minor") is False and pp.spell_flats("F", 5, "major") is True


def test_what_check_finds_comes_back_as_warnings_of_the_made_tab():
    made = pp.make({"kind": "riff", "events": ["6:2 s d", "6:8 s u", "6:2 s d", "6:8 s u"], "time": "1/4"})
    assert any("the hand has to move" in w for w in made.warnings)


# ---- bars that do not add up (2026-12-16) -------------------------------------------------------------------------------------------------------------------------------------

def test_a_riff_of_several_bars_whose_lengths_do_not_add_up_is_refused_and_says_which_bar_holds_the_odd_count():
    events = ["3:5 s d"] * 64
    events[20] = "3:5 e d"                              # one sixteenth written as an eighth: every note after it moves
    with pytest.raises(pt.PracticeTabError) as caught:
        pp.make({"kind": "riff", "events": events})
    text = str(caught.value)
    assert "the bars do not add up" in text and "4 bars of 4/4 and 1 sixteenth more" in text and "ends 15 sixteenths early" in text
    assert "bar 1 has 16, bar 2 has 15, bar 3 has 16, bar 4 has 16, bar 5 has 1" in text
    assert pp.make({"kind": "riff", "events": ["3:5 s d"] * 64}).warnings == [], "the same riff with every length right is accepted without a word"


def test_a_riff_of_one_bar_may_still_be_short_but_two_bars_with_a_short_end_may_not():
    made = pp.make({"kind": "riff", "events": ["1:5 q", "1:7 q", "1:8 q"]})
    assert any("the last bar was short by 4 sixteenth notes" in w for w in made.warnings)
    with pytest.raises(pt.PracticeTabError, match="the last bar ends 4 sixteenths early"):
        pp.make({"kind": "riff", "events": ["1:5 q"] * 4 + ["1:7 q"] * 3})
    assert pp.make({"kind": "riff", "events": ["1:5 q"] * 8}).warnings == []


def test_what_stops_events_filling_whole_bars_names_the_bar():
    tab = tab_of(["1:5 q"] * 4 + ["1:7 q"] * 2)
    assert pt.bar_problems(tab.events, 16 * S, "4/4") == ["bar 2 is short: the events add up to 1 bar and 8 sixteenths of 4/4, so bar 2 ends 8 sixteenths early. Every bar must add up to exactly 4/4 (16 sixteenths); "
                                                       "add the missing 8 sixteenths, or check that no earlier event is too long."]
    assert pt.bar_problems(tab_of(["1:5 q"] * 4).events, 16 * S, "4/4") == [] and pt.bar_problems(tab_of(["1:5 q"] * 4).events, 16 * S, "4/4", 1) == []
    over = pt.bar_problems(tab_of(["1:5 h", "1:5 q", "1:5 h"]).events, 16 * S, "4/4")
    assert len(over) == 1 and over[0].startswith("event 3 runs over the bar line of bar 1: it is 8 sixteenths long but only 4 sixteenths of 4/4 is left in that bar.")
    assert pt.bar_problems(tab_of(["1:5 q"] * 8).events, 16 * S, "4/4", 3)[0].startswith("the events fill 2 bars of 4/4 but 3 were asked for: add 1 bar")
    assert pt.bar_problems(tab_of(["1:5 q"] * 4).events, 16 * S, "4/4", 1, who="part 2: ") == []
    assert pt.bar_problems(tab_of(["1:5 q"] * 3).events, 16 * S, "4/4", who="part 2: ")[0].startswith("part 2: bar 1 is short")


# ---- a key with leftover words (2026-12-16) -------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("args", [
    {"kind": "sweep", "key": "Am F C G", "quality": "minor"}, {"kind": "sweep", "key": "Am F C G"},     {"kind": "riff", "key": "Am F C G", "scale": "minor", "events": ["3:5 q"] * 4}, {"kind": "riff", "key": "Am F C G", "events": ["3:5 q"] * 4},
])
def test_a_progression_in_the_key_is_refused_and_says_how_to_ask_for_one(args):
    with pytest.raises(pt.PracticeTabError) as caught:
        pp.make(args)
    text = str(caught.value)
    assert "chord progression" in text or "not one I can build" in text
    if "chord progression" in text:
        assert "kind mix" in text and "chords are" in text


@pytest.mark.parametrize("args", [
    {"kind": "sweep", "key": "Am", "quality": "minor"}, {"kind": "sweep", "key": "A minor", "quality": "minor"}, {"kind": "sweep", "key": "A", "quality": "minor"}, {"kind": "scale", "key": "A minor pentatonic", "quality": "minor pentatonic"},
    {"kind": "riff", "key": "A minor", "scale": "minor pentatonic", "events": ["3:5 q"] * 4}, {"kind": "riff", "key": "E", "events": ["3:5 q"] * 4}, {"kind": "riff", "events": ["3:5 q"] * 4},
])
def test_a_key_that_is_just_a_note_and_perhaps_its_quality_is_still_accepted(args):
    assert pp.make(args).tab.events


def test_a_key_with_words_nothing_can_use_says_so_instead_of_dropping_them():
    with pytest.raises(pt.PracticeTabError, match="has 'wobbly' after the note, which I cannot use"):
        pp.make({"kind": "sweep", "key": "A wobbly", "quality": "minor"})
    with pytest.raises(pt.PracticeTabError, match="has 'minor F C G' after the note, which I cannot use"):
        pp.make({"kind": "arpeggio", "key": "A minor F C G", "quality": "minor"})
