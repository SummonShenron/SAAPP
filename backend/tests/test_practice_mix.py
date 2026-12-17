"""One practice tab with several styles in it (backend/utils/practice_mix.py, with its pieces in practice_patterns.py and practice_tabs.py). The pitch of a fret is never worked out by the code under test; the
drawing is read back into notes by a separate small reader here and compared with the notes it was drawn from. No model, no network."""
import itertools
import re

import pytest

from backend.utils import practice_mix as pm
from backend.utils import practice_patterns as pp
from backend.utils import practice_tabs as pt

S = pt.BASE["s"]          # a sixteenth in ticks (pt.TPQ is 480): lengths are written in terms of it, never as raw ticks

SIXTEENTHS_IN_A_BAR = {"4/4": 16, "3/4": 12, "7/8": 14}
KINDS = ("riff", "scale", "arpeggio", "sweep")


def riff_events(bars, per_bar, fret=5):
    """`bars` bars of alternate-picked sixteenths on string 3."""
    return [f"3:{fret + 2 * (i % 3)} s {'d' if i % 2 == 0 else 'u'}" for i in range(bars * per_bar)]


def part(kind, bars, per_bar=16, label=None, **extra):
    base = {"kind": kind, "label": label or kind.title(), "bars": bars}
    if kind == "riff":
        base["events"] = riff_events(bars, per_bar)
    return {**base, **extra}


def mix(parts, **extra):
    return pp.make({"kind": "mix", "key": "A", "quality": "minor", "tempo": 100, **extra, "parts": parts})


def read_back(text, tab):
    """The notes in a drawn tab, in the order played, read from the drawing alone: one set of (string, fret, technique) per column that has any note."""
    n = len(tab.tuning)
    prefix = len(pt.string_labels(tab.tuning)[0]) + 1
    lines = text.split("\n")
    out, i = [], 0
    while i < len(lines):
        if re.match(r"^[A-Za-z#]\S?\s*\|", lines[i]) and i + n <= len(lines):
            columns = {}
            for string, row in enumerate(lines[i:i + n], 1):
                for found in re.finditer(r"([hp/\\])?(\d+|x)([b~t])?", row[prefix:]):
                    fret = "x" if found.group(2) == "x" else int(found.group(2))
                    columns.setdefault(found.start(2), []).append((string, fret, found.group(1) or found.group(3) or ""))
            out.extend(frozenset(notes) for _, notes in sorted(columns.items()))
            i += n
        else:
            i += 1
    return out


def written(tab):
    return [frozenset((n.string, "x" if n.fret is None else n.fret, n.tech if n.tech in pt.CONNECTORS + pt.SUFFIXES else "") for n in e.notes) for e in tab.events if e.notes]


def prefix_ticks(tab):
    """Ticks played at the end of each event."""
    return list(itertools.accumulate(e.ticks for e in tab.events))


# ---- every pair of kinds, both ways, in three meters ---------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("meter", list(SIXTEENTHS_IN_A_BAR))
@pytest.mark.parametrize("first,second", [(a, b) for a in KINDS for b in KINDS if a != b])
def test_two_kinds_join_into_one_tab_of_whole_bars_with_each_part_filling_exactly_its_bars(first, second, meter):
    per_bar = SIXTEENTHS_IN_A_BAR[meter]
    made = mix([part(first, 2, per_bar, label="One"), part(second, 3, per_bar, label="Two")], time=meter)
    tab = made.tab
    measure = per_bar * pt.BASE["s"]
    assert tab.meter == meter and tab.measure_ticks == measure and tab.part_starts == {1: "One", 3: "Two"}
    ends = prefix_ticks(tab)
    assert ends[-1] == 5 * measure, "five bars in all, none short and none filled with rests"
    assert 2 * measure in ends, "the first part ends exactly on its bar line"
    bars, errors = pt._bars(tab)
    assert errors == [] and len(bars) == 5 and all(sum(e.ticks for e in bar) == measure and all(e.notes for e in bar) for bar in bars)
    boundary = ends.index(2 * measure)
    for last in (tab.events[boundary], tab.events[-1]):
        assert last.notes and not any(n.tech in pt.CONNECTORS for n in last.notes), "a part never ends on a hammer-on, pull-off or slide into nothing"


@pytest.mark.parametrize("kind", ["scale", "arpeggio", "sweep"])
def test_a_part_that_comes_first_has_the_same_notes_as_the_same_kind_alone(kind):
    args = {"key": "A", "quality": "minor", "flourish": "false"} if kind == "sweep" else {"key": "A", "quality": "minor"}
    alone = pp.make({"kind": kind, **args}).tab.events
    joined = mix([part(kind, 2, **{k: v for k, v in args.items() if k != "key"}), part("riff", 1)]).tab.events
    count = min(len(alone), 8)
    assert [(e.ticks, [(n.string, n.fret, n.tech) for n in e.notes], e.pick) for e in joined[:count]] == [(e.ticks, [(n.string, n.fret, n.tech) for n in e.notes], e.pick) for e in alone[:count]]


# ---- how a built pattern is made to fill its bars ------------------------------------------------------------------------------------------------------------------------

def sweep_events(flourish):
    return pp.build_pattern("sweep", {"key": "C", "quality": "dominant 7", "flourish": flourish}, pt.tuning_for("standard")[1]).pattern.events


def test_a_pattern_that_divides_the_bars_is_looped_whole_and_one_that_does_not_loses_its_top_hammer_on_first():
    tuning = pt.tuning_for("standard")[1]
    lean, full = sweep_events("false"), sweep_events("true")
    assert (len(lean), len(full)) == (8, 10)
    out, said = pm.fit(full, lean, 16 * S, 16 * S, S, tuning, {0, 4, 7, 10})
    assert said == "" or "left out" in said
    assert len(out) == 16 and [e.notes[0].fret for e in out[:8]] == [e.notes[0].fret for e in lean] and out[8:] != []
    assert not any(n.tech in pt.CONNECTORS for e in out for n in e.notes), "the dropped flourish is the only place a hammer-on lived"
    out, said = pm.fit(lean, None, 16 * S, 16 * S, S, tuning, {0, 4, 7, 10})
    assert said == "" and len(out) == 16


def test_a_pattern_that_cannot_divide_is_looped_and_its_last_bar_ends_on_a_chord_tone_held_to_the_bar_line():
    tuning = pt.tuning_for("standard")[1]
    full = sweep_events("true")                     # 10 notes: a hammer-on and a pull-off at the top
    out, said = pm.fit(full, None, 16 * S, 16 * S, S, tuning, {0, 4, 7, 10})          # 16 notes of room
    assert sum(e.ticks for e in out) == 16 * S and "ends on a held note" in said
    last = out[-1]
    assert not any(n.tech in pt.CONNECTORS for n in last.notes) and last.ticks >= 2 * S and not pt.length_word(last.ticks).endswith("ticks")
    assert all((tuning[n.string - 1] + n.fret) % 12 in {0, 4, 7, 10} for n in last.notes), "C7: C E G Bb"
    assert [e.ticks for e in out[:-1]] == [S] * (len(out) - 1)


def test_a_pattern_with_no_clean_ending_is_refused_rather_than_cut_off():
    tuning = pt.tuning_for("standard")[1]
    hammers = [pt.Event(S, [pt.Note(1, 5 + i, "h")]) for i in range(10)]
    with pytest.raises(pt.PracticeTabError, match="clean ending"):
        pm.fit(hammers, None, 16 * S, 16 * S, S, tuning, {9})


# ---- the arguments ----------------------------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("parts,extra,fragment", [
    ([part("riff", 1, technique="legato"), part("sweep", 1)], {}, "part 1 'Riff' (riff): technique: does not belong to a riff part"),
    ([part("riff", 1, label="Ending"), part("sweep", 1, events=["3:5 s"])], {}, "part 2 'Sweep' (sweep): events: does not belong to a sweep part"),
    ([part("riff", 1), part("sweep", 1, tuning="drop d")], {}, "tuning: belongs to the whole tab"),
    ([part("riff", 1), part("sweep", 1, tempo=120)], {}, "tempo: belongs to the whole tab"),
    ([part("riff", 1), part("scale", 1, flourish="true")], {}, "flourish: does not belong to a scale part"),
    ([part("riff", 1), part("sweep", 1)], {"events": ["3:5 q"]}, "events: not an argument of a mixed tab"),
    ([part("riff", 1), part("sweep", 1)], {"rhythm": "8ths"}, "rhythm: not an argument of a mixed tab"),
    ([part("sweep", 1)], {}, "parts: give 2 to 8 parts"),
    ([part("sweep", 1)] * 9, {}, "parts: give 2 to 8 parts"),
    ([part("riff", 1), {"kind": "mix", "bars": 1}], {}, "kind: use one of riff, scale, arpeggio, sweep (a part cannot be a mix)"),
    ([part("riff", 1), {"kind": "sweep"}], {}, "bars: say how many bars"),
    ([part("sweep", 20), part("scale", 13)], {}, "more than 32 bars"),
    ([part("riff", 1), part("sweep", 3, chords=["Am", "F"])], {}, "2 chords cannot share 3 bars evenly"),
    ([part("riff", 1), part("sweep", 2, chords=["Am", "G/B"])], {}, "'G/B' is not a chord I can build"),
    ([part("riff", 1, 14), part("scale", 1, rhythm="triplets")], {"time": "7/8"}, "do not divide a bar of 7/8"),
    ([part("riff", 1), part("sweep", 1)], {"key": "Am F C G"}, "chords: [\"Am\", \"F\", \"C\", \"G\"]"),
    ([part("riff", 1), part("sweep", 1)], {"tuning": "banana"}, "tuning"),
    ([part("riff", 1), part("sweep", 1)], {"time": "4/3"}, "time: use a signature"),
])
def test_a_part_or_argument_that_does_not_belong_is_an_error_that_says_where_it_goes(parts, extra, fragment):
    with pytest.raises(pt.PracticeTabError) as caught:
        mix(parts, **extra)
    assert fragment in str(caught.value), str(caught.value)


def test_a_riff_part_that_does_not_fill_its_bars_is_refused_with_the_part_and_the_bar_named():
    short = riff_events(2, 16)[:-3]
    with pytest.raises(pt.PracticeTabError) as caught:
        mix([{"kind": "riff", "label": "Ending", "bars": 2, "events": short}, part("sweep", 1)])
    text = str(caught.value)
    assert text.startswith("part 1 'Ending' (riff): bar 2 is short") and "ends 3 sixteenths early" in text
    with pytest.raises(pt.PracticeTabError, match=r"part 2 'Coda' \(riff\): event 2 runs over the bar line of bar 1"):
        mix([part("sweep", 1), {"kind": "riff", "label": "Coda", "bars": 1, "events": ["3:5 h", "3:7 w"]}])
    with pytest.raises(pt.PracticeTabError, match="the events fill 1 bar of 4/4 but 2 were asked for: add 1 bar"):
        mix([{"kind": "riff", "bars": 2, "events": riff_events(1, 16)}, part("sweep", 1)])
    with pytest.raises(pt.PracticeTabError, match="remove 1 bar of notes"):
        mix([{"kind": "riff", "bars": 1, "events": riff_events(2, 16)}, part("sweep", 1)])


def test_a_part_keeps_the_mixs_key_unless_it_names_its_own_and_a_quality_a_sweep_cannot_use_becomes_its_chord():
    pentatonic = mix([part("riff", 1), part("sweep", 1, flourish=False)], quality="minor pentatonic").tab
    plain = mix([part("riff", 1), part("sweep", 1, flourish=False)]).tab
    assert [n.fret for e in pentatonic.events[16:24] for n in e.notes] == [n.fret for e in plain.events[16:24] for n in e.notes]
    other = mix([part("riff", 1), part("sweep", 1, key="E", flourish=False)]).tab
    assert [n.fret for e in other.events[16:24] for n in e.notes] != [n.fret for e in plain.events[16:24] for n in e.notes]
    with pytest.raises(pt.PracticeTabError, match="key: give the root note"):
        mix([part("riff", 1), part("sweep", 1)], key="q")


# ---- chords ----------------------------------------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", pt.SHARP_NAMES + pt.FLAT_NAMES)
def test_every_root_is_read_as_a_chord_in_every_quality_the_builder_has(name):
    for suffix, quality in (("", "major"), ("m", "minor"), ("min", "minor"), ("dim", "diminished"), ("aug", "augmented"), ("7", "dominant 7"), ("maj7", "major 7"), ("M7", "major 7"), ("m7", "minor 7"),
                            ("m7b5", "half diminished"), ("dim7", "diminished 7")):
        chord = pp.parse_chord(name + suffix)
        assert chord == (pt.pc_of(name), quality, name), name + suffix


@pytest.mark.parametrize("text", ["G/B", "Csus4", "A5", "Cadd9", "minor", "xyz", "", None, "H", "Am7#9"])
def test_what_is_not_a_chord_this_builds_is_not_read_as_one(text):
    assert pp.parse_chord(text) is None


def test_a_progression_is_one_chord_after_another_with_the_bars_shared_out_and_the_chord_over_its_bar():
    made = mix([part("riff", 1), part("sweep", 4, label="Sweeps", chords=["Am", "F", "C", "G"], flourish=False)])
    tab = made.tab
    assert tab.bar_chords == {2: "Am", 3: "F", 4: "C", 5: "G"}
    roots = []
    for bar in range(4):
        events = tab.events[16 + bar * 8 * 2: 16 + (bar + 1) * 8 * 2]
        lowest = max((n for e in events for n in e.notes), key=lambda n: n.string)
        roots.append((tab.tuning[lowest.string - 1] + lowest.fret) % 12)
    assert roots == [9, 5, 0, 7], "A, F, C, G: each bar's lowest note is its chord's root"
    text = pt.block(tab)
    lines = text.split("\n")
    at = next(i for i, line in enumerate(lines) if "Sweeps" in line)
    assert lines[at + 1].strip().startswith("2 Am") and lines[at].index("Sweeps") == lines[at + 1].index("2 Am")
    assert all(f"{n} {c}" in text for n, c in ((3, "F"), (4, "C"), (5, "G")))


def test_each_chord_is_built_near_where_the_last_one_ended_so_a_progression_stays_in_one_area_of_the_neck():
    made = mix([part("riff", 1), part("sweep", 4, chords=["Am", "F", "C", "G"], flourish=False)])
    events = made.tab.events[16:]
    here = [min(n.fret for e in events[i * 16:(i + 1) * 16] for n in e.notes) for i in range(4)]
    alone = [min(n.fret for e in pp.make({"kind": "sweep", "key": c, "quality": q, "flourish": False}).tab.events for n in e.notes) for c, q in (("A", "minor"), ("F", "major"), ("C", "major"), ("G", "major"))]
    jumps = lambda values: sum(abs(a - b) for a, b in zip(values, values[1:]))
    assert jumps(here) < jumps(alone), (here, alone)
    assert jumps(here) <= 7


# ---- joins, warnings and limits --------------------------------------------------------------------------------------------------------------------------------------------

def test_a_move_the_hand_cannot_make_across_a_join_is_named_by_the_two_parts():
    high = [f"1:{15 + 2 * (i % 2)} s {'d' if i % 2 == 0 else 'u'}" for i in range(16)]
    made = mix([{"kind": "riff", "label": "Riff", "bars": 1, "events": high}, part("scale", 1, label="Legato", position=1, technique="legato")])
    joins = [w for w in made.warnings if w.startswith("Riff to Legato: the hand has to move between the parts")]
    assert len(joins) == 1 and "frets 1 to 17" in joins[0]
    close = mix([{"kind": "riff", "label": "Riff", "bars": 1, "events": riff_events(1, 16, fret=5)}, part("scale", 1, label="Legato", position=5, technique="legato")])
    assert not [w for w in close.warnings if " to Legato:" in w]


def test_a_warning_inside_a_part_says_which_part_and_which_event_of_it():
    made = mix([part("riff", 1), {"kind": "riff", "label": "Chords", "bars": 1, "events": ["6:1+5:6 e", "4:3 e", "r q", "r h"]}])
    assert any(w.startswith("Chords, event 1: frets 1 to 6 together is a stretch of 5 frets") for w in made.warnings), made.warnings


def test_a_riff_part_can_name_a_scale_and_its_stray_notes_come_back_as_a_warning_naming_the_part():
    odd = ["3:5 s d", "3:6 s u"] * 8
    made = mix([{"kind": "riff", "label": "Lick", "bars": 1, "events": odd, "scale": "minor pentatonic"}, part("sweep", 1)])
    assert any(w.startswith("Lick: these notes are not in A minor pentatonic:") for w in made.warnings)


def test_a_mix_may_hold_32_bars_and_512_events_but_a_plain_riff_may_not():
    made = mix([part("riff", 16, label="One"), part("riff", 16, label="Two")])
    assert len(made.tab.events) == 512 and made.tab.part_starts == {1: "One", 17: "Two"}
    with pytest.raises(pt.PracticeTabError, match="too long"):
        pp.make({"kind": "riff", "events": riff_events(11, 16)})
    assert pp.make({"kind": "riff", "events": riff_events(10, 16)}).tab.events


def test_the_same_arguments_make_the_same_tab_and_the_tempo_ladder_is_there():
    parts = [part("riff", 2), part("scale", 2, technique="legato"), part("sweep", 4, chords=["Am", "F", "C", "G"])]
    one, two = mix(parts), mix([dict(p) for p in parts])
    assert pt.block(one.tab) == pt.block(two.tab) and one.ladder == [60, 70, 80, 90, 100]
    assert one.summary[0] == "3 parts in one tab, 8 bars of 4/4 at 100 bpm." and len(one.summary) == 4
    assert one.summary[1].startswith("Part 1 'Riff' (riff, bars 1 to 2): ") and one.summary[3].startswith("Part 3 'Sweep' (sweep, bars 5 to 8): Am: ")


# ---- the drawing ------------------------------------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("meter", list(SIXTEENTHS_IN_A_BAR))
def test_the_drawing_reads_back_to_the_same_notes_it_was_made_from(meter):
    per_bar = SIXTEENTHS_IN_A_BAR[meter]
    parts = [part("riff", 2, per_bar), part("scale", 2, per_bar, technique="legato"), part("sweep", 4, per_bar, chords=["Am", "F", "C", "G"]), part("arpeggio", 1, per_bar), part("riff", 1, per_bar, label="End")]
    made = mix(parts, time=meter, tuning="drop d")
    text = pt.block(made.tab)
    assert read_back(text, made.tab) == written(made.tab)
    assert text.count("drop d: D A D G B E (low to high)") == 1, "one heading"
    lines = text.split("\n")
    assert all(any(label in line for line in lines) for label in ("Riff", "Scale", "Sweep", "Arpeggio", "End"))


def test_every_line_of_a_mixed_tab_stays_within_the_width_and_the_names_and_numbers_sit_above_their_bar():
    made = mix([part("riff", 2), part("sweep", 4, chords=["Am", "F", "C", "G"])], tuning="7 string standard")
    text = pt.block(made.tab, 62)
    assert max(len(line) for line in text.split("\n")) <= 64
    lines = text.split("\n")
    for i, line in enumerate(lines):
        match = re.match(r"^(\s*)(\d+)( [A-G]\S*)?\s*$", line)
        if match and i + 1 < len(lines):
            start = len(match.group(1))
            below = next(l for l in lines[i + 1:] if re.match(r"^[A-Za-z#]\S?\s*\|", l))
            assert below[start] in "-hp/\\0123456789", (line, below)


def test_a_plain_tab_has_no_names_or_bar_numbers_so_nothing_that_worked_before_looks_different():
    plain = pt.block(pp.make({"kind": "sweep", "key": "A", "quality": "minor"}).tab)
    assert not [line for line in plain.split("\n") if re.match(r"^\s*\d+\s*$", line)]
    assert plain.split("\n")[0] == "A minor sweep on 5 strings"


@pytest.mark.parametrize("meter", list(SIXTEENTHS_IN_A_BAR))
def test_a_seventh_chord_sweep_with_a_top_flourish_fills_the_bars_whichever_way_it_has_to(meter):
    per_bar = SIXTEENTHS_IN_A_BAR[meter]
    made = mix([part("riff", 1, per_bar), {"kind": "sweep", "label": "Sevenths", "bars": 2, "key": "C", "quality": "dominant 7"}], time=meter)
    ends = prefix_ticks(made.tab)
    measure = per_bar * pt.BASE["s"]
    assert ends[-1] == 3 * measure and measure in ends
    assert not any(n.tech in pt.CONNECTORS for n in made.tab.events[-1].notes)
    fact = made.summary[2]
    if meter == "7/8":
        assert "ends on a held note" in fact and made.tab.events[-1].ticks >= 2 * S
    else:
        assert "left out so that it fits the bars exactly" in fact and not any(n.tech in pt.CONNECTORS for e in made.tab.events[per_bar:] for n in e.notes)


def run_of(techs):
    """Five events on string 1, frets 5 to 9 (E A D G B pitch classes 9 1 4 7 11 on the high string: E4 + fret), each with the given technique."""
    return [pt.Event(S, [pt.Note(1, 5 + i, tech)], "") for i, tech in enumerate(techs)]


def test_the_held_ending_is_a_length_that_can_be_written_and_skips_a_note_reached_by_a_connector():
    tuning = pt.tuning_for("standard")[1]
    events = run_of(["", "", "h", "h", "h"])            # 16 slots of a 5 note loop: positions 14, 13 and 12 are all hammer-ons
    out, _ = pm.fit(events, None, 16 * S, 16 * S, S, tuning, set(range(12)))
    assert sum(e.ticks for e in out) == 16 * S and len(out) == 11
    assert out[-1].ticks == 6 * S and not pt.length_word(out[-1].ticks).endswith("ticks"), "5 slots (5 sixteenths) cannot be written as one note, so the ending is 6 slots (a dotted quarter)"
    assert out[-1].notes[0].fret == 5 and out[-1].notes[0].tech == ""


def test_the_held_ending_is_a_chord_tone_even_when_a_later_note_is_not_one():
    tuning = pt.tuning_for("standard")[1]
    events = run_of(["", "", "", "", ""])
    root = (tuning[0] + 5) % 12                           # only the first note of the loop is a chord tone
    out, _ = pm.fit(events, None, 16 * S, 16 * S, S, tuning, {root})
    assert sum(e.ticks for e in out) == 16 * S and (tuning[out[-1].notes[0].string - 1] + out[-1].notes[0].fret) % 12 == root
    assert out[-1].notes[0].fret == 5 and out[-1].ticks == 6 * S and len(out) == 11


def lowest_and_highest_fret(events):
    frets = [n.fret for e in events for n in e.notes if n.fret]
    return min(frets), max(frets)


def test_a_scale_or_arpeggio_part_is_built_in_the_box_nearest_where_the_last_part_ended():
    high = [f"1:{15 + 2 * (i % 2)} s {'d' if i % 2 == 0 else 'u'}" for i in range(16)]
    near_high = mix([{"kind": "riff", "label": "High", "bars": 1, "events": high}, part("scale", 2, position=None)]).tab
    alone = pp.make({"kind": "scale", "key": "A", "quality": "minor"}).tab
    assert lowest_and_highest_fret(alone.events)[1] <= 10 and lowest_and_highest_fret(near_high.events[16:])[0] >= 12, "the box an octave up, not the first one the root lands in"
    near_low = mix([{"kind": "riff", "label": "Low", "bars": 1, "events": riff_events(1, 16, fret=5)}, part("scale", 2)]).tab
    assert lowest_and_highest_fret(near_low.events[16:]) == lowest_and_highest_fret(alone.events)
    own = mix([{"kind": "riff", "label": "High", "bars": 1, "events": high}, part("scale", 2, position=5)]).tab
    assert lowest_and_highest_fret(own.events[16:])[1] <= 10, "a position the model chose is kept"


def test_when_the_nearest_box_is_too_thin_the_other_one_is_used_instead_of_refusing():
    tuning = pt.tuning_for("standard")[1]
    for near in (16, 20):
        built = pp.scale_or_arpeggio("arpeggio", tuning, 11, pp.ARPEGGIOS["major"], how_many=4, lowest=None, position=None, variation="straight", legato=False, direction="both", ticks=S, near=near)
        assert len(built.events) >= 5 and lowest_and_highest_fret(built.events)[1] <= 15
    with pytest.raises(pt.PracticeTabError, match="hold only"):
        pp.scale_or_arpeggio("arpeggio", tuning, 11, pp.ARPEGGIOS["major"], how_many=4, lowest=None, position=21, variation="straight", legato=False, direction="both", ticks=S)


# ---- review fixes 2026-12-17 (pull request 226) ----

@pytest.mark.parametrize("quality, kind, expected", [
    ("m7", "scale", "minor"), ("pentatonic", "sweep", "minor"), ("pentatonic", "arpeggio", "minor"), ("minor pentatonic", "arpeggio", "minor"), ("dorian", "sweep", "minor"), ("blues", "sweep", "minor"),
    ("lydian", "sweep", "major"), ("major pentatonic", "sweep", "major"), ("half diminished", "scale", "minor"), ("maj7", "scale", "major"), ("dominant 7", "scale", "major"),
    ("minor pentatonic", "scale", "minor pentatonic"), ("m7", "sweep", "minor 7"), ("dorian", "scale", "dorian"), ("something odd minor", "scale", "minor"), ("something odd", "sweep", "major"),
])
def test_the_whole_tabs_quality_is_read_by_what_it_is_not_by_how_it_is_spelled(quality, kind, expected):
    assert pm._inherited_quality(quality, kind) == expected


def test_a_minor_seventh_tab_gives_its_scale_part_the_minor_scale_and_a_pentatonic_tab_gives_its_sweep_a_minor_chord():
    def drawn(parts, quality):
        return pt.block(mix(parts, quality=quality).tab)

    scale_part, sweep_part = [part("scale", 2), part("riff", 1)], [part("sweep", 2), part("riff", 1)]            # a mix needs two parts; the riff is the same in every one
    assert drawn(scale_part, "m7") == drawn(scale_part, "minor") != drawn(scale_part, "major")            # "m7" is a minor chord, so its scale part is the minor scale
    assert drawn(sweep_part, "pentatonic") == drawn(sweep_part, "minor") != drawn(sweep_part, "major")    # "pentatonic" is the minor pentatonic scale, so its sweep is a minor chord
    assert drawn(scale_part, "maj7") == drawn(scale_part, "major")


@pytest.mark.parametrize("scale, root, expected", [
    ("minor pentatonic", 9, {9, 0, 4}),        # A C E: the notes of the A minor triad, not A D G
    ("major pentatonic", 0, {0, 4, 7}),        # C E G
    ("blues", 9, {9, 0, 4}),
    ("whole tone", 0, {0, 4}),                 # no fifth in it: the root and the third
    ("major", 0, {0, 4, 7}), ("minor", 9, {9, 0, 4}), ("dorian", 2, {2, 5, 9}),
])
def test_a_pattern_ends_on_the_root_third_or_fifth_of_a_short_scale_by_interval_not_by_position(scale, root, expected):
    assert pm._tones("scale", root, pp.SCALES[scale]) == expected
    assert pm._tones("arpeggio", 9, pp.ARPEGGIOS["minor"]) == {9, 0, 4}


def test_a_riff_parts_own_key_is_refused_when_it_is_a_progression_even_with_a_scale_beside_it():
    riff = part("riff", 2, key="Am F C G", scale="minor")
    with pytest.raises(pt.PracticeTabError, match="chord progression"):
        mix([riff, part("scale", 2)])
    assert mix([part("riff", 2, key="Am", scale="minor"), part("scale", 2)]).tab.events      # a real key and scale are still fine


def test_a_part_of_one_bar_with_one_note_for_the_whole_bar_is_made_and_held():
    made = pp.make({"kind": "mix", "time": "1/4", "key": "A", "quality": "minor", "parts": [
        {"kind": "sweep", "bars": 1, "rhythm": "quarters", "label": "Chord"}, {"kind": "scale", "bars": 1, "rhythm": "quarters", "label": "Scale"}]})
    assert [e.ticks for e in made.tab.events] == [pt.BASE["q"], pt.BASE["q"]], "one quarter note for each one-bar part, held for the whole bar"
