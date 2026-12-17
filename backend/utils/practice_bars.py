"""A piece written bar by bar (2026-12-16): a solo, a lead line, a melody, an intro, a breakdown, over chords, of up to 64 bars.

WHY. A riff is one flat list of events that code cuts into bars by adding up lengths, so one wrong length early on moves every note after it, and the slip is only noticed (if at all) at the end. Here the model
writes BARS. Each bar states its notes (and, if it wants, its chord and the section it opens) and is checked ALONE against the time signature, so a wrong length is named in its own bar and cannot move the next one,
and every bad bar is reported in one answer so one retry can fix them all.

THE ARGUMENTS (kind "solo"): the whole piece takes title, key, scale, tuning, tempo, time, save and `bars` (1 to 64 bars, 1,024 events). A bar is an object:
    n        optional; when given it must be the bar's place (1, 2, 3...). Bars come in order, with no gaps.
    notes    the bar's events in the note language of practice_tabs.py as ONE string, no commas needed: "2:8 e 2:5 e 3:7 e 3:5~ q"  (a word with a colon, or r for a rest, starts a new event; the length and
             pick words after it belong to it). A list of event strings is also read. An event with no length gets the length of the one before it (the first of the piece an eighth).
    like     instead of notes: the number of an EARLIER bar to copy exactly, with `shift` (a whole number of frets, up or down) to move every note.
    chord    optional: the chord the bar is played over, drawn above the bar ("Am", "F#m7", "E7"). It is a label; nothing is checked against it yet.
    section  optional: a name ("Verse", "Solo") drawn above the bar where it starts.
A bar that does not add up to exactly the time signature is an ERROR, never filled with rests: "bar 3 is 1 sixteenth too long (17 sixteenths of 16)". A short bar is written with rests. Notes outside the scale
(when key and scale are given) are a warning, bar by bar.

Pure. Nothing here logs, reads a clock or touches the network; nothing a person wrote is kept."""
import re
from typing import Any, Dict, List, Optional, Tuple

from backend.utils import practice_patterns as pp
from backend.utils import practice_tabs as pt
from backend.utils.practice_tabs import Event, Note, PracticeTabError, Tab

BAR_FIELDS = ("n", "notes", "like", "shift", "chord", "section")
WHOLE_TAB_ARGS = ("kind", "title", "key", "scale", "tuning", "tempo", "time", "bars", "save")
LABEL_CHARS = 24
CHORD_CHARS = 12
SHOWN_BAD_BARS = 10
_CHORD_TEXT = re.compile(r"^[A-Ga-g][#b♯♭]?[A-Za-z0-9#b♯♭/()+\-Δ°]{0,10}$")


def _given(value: Any) -> bool:
    return not (value is None or value == "" or (isinstance(value, (list, tuple, dict)) and not value))


def _label(value: Any) -> str:
    return " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", str(value or "")).split())[:LABEL_CHARS].strip()


def _size(ticks: int) -> str:
    return pt.sixteenths(ticks)


def _bar_sum_problem(number: int, events: List[Event], measure: int, meter: str, texts: List[str]) -> Optional[str]:
    """Why `events` do not fill exactly one bar of `meter`, naming the bar and, for a bar that is too long, the event that crosses the bar line; None when they add up. Pure."""
    used = 0
    for index, event in enumerate(events, 1):
        if used + event.ticks > measure:
            over = sum(e.ticks for e in events) - measure
            return (f"bar {number} is {_size(over)} too long ({_size(sum(e.ticks for e in events))} in a bar of {meter}, which holds {_size(measure)}): event {index} ('{texts[index - 1]}') crosses the bar line, "
                    f"so everything from there is late. Shorten it or an earlier event.")
        used += event.ticks
    if used < measure:
        return (f"bar {number} is {_size(measure - used)} short ({_size(used)} in a bar of {meter}, which holds {_size(measure)}): its last event ends {_size(measure - used)} before the bar line. "
                f"Add the missing length (a rest like 'r s' works) or lengthen an event.")
    return None


def _event_texts(notes: Any) -> List[str]:
    return [str(item) for item in notes] if isinstance(notes, (list, tuple)) else pt.split_events(notes)


def _copy(events: List[Event], shift: int) -> Tuple[List[Event], Optional[Tuple[int, int]]]:
    """(the events moved `shift` frets, (string, fret) of the first note that would go off the neck or None). Pure."""
    out: List[Event] = []
    for event in events:
        notes: List[Note] = []
        for note in event.notes:
            fret = note.fret if note.fret is None else note.fret + shift
            if fret is not None and not 0 <= fret <= pt.MAX_FRET:
                return [], (note.string, fret)
            notes.append(Note(note.string, fret, note.tech))
        out.append(Event(event.ticks, notes, event.pick))
    return out, None


def _check_chord(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if len(text) > CHORD_CHARS or not _CHORD_TEXT.match(text):
        raise PracticeTabError(f"chord: '{text[:20]}' is not a chord name I can draw (like Am, F#m7, Bb, E7, Cmaj7).")
    return text


def _read_bar(number: int, bar: Any, built: List[List[Event]], failed: set, string_count: int, measure: int, meter: str, carried: Optional[int]) -> Tuple[List[Event], List[str], str, str]:
    """(events, the event strings as written, chord, section) of one bar; raises PracticeTabError naming the bar. Pure."""
    if not isinstance(bar, dict):
        raise PracticeTabError(f"bar {number} must be an object like {{\"n\": {number}, \"chord\": \"Am\", \"notes\": \"2:5 e 3:7 e ...\"}}.")
    stray = [name for name in bar if name not in BAR_FIELDS and _given(bar.get(name))]
    if stray:
        raise PracticeTabError(f"bar {number}: '{stray[0]}' is not a bar field. A bar takes {', '.join(BAR_FIELDS)}.")
    if _given(bar.get("n")):
        if str(bar.get("n")).strip() != str(number):
            raise PracticeTabError(f"bar {number} says n = {bar.get('n')}: bars come in order with no gaps, so this one is bar {number}.")
    chord = _check_chord(bar.get("chord"))
    section = _label(bar.get("section"))
    has_notes, has_like = _given(bar.get("notes")), _given(bar.get("like"))
    if has_notes == has_like:
        raise PracticeTabError(f"bar {number}: give either notes (the bar's events) or like (the number of an earlier bar to copy), not {'both' if has_notes else 'neither'}.")
    if _given(bar.get("shift")) and not has_like:
        raise PracticeTabError(f"bar {number}: shift only goes with like (it moves the copied bar by that many frets).")
    if has_like:
        try:
            source = int(str(bar.get("like")).strip())
            shift = int(str(bar.get("shift")).strip()) if _given(bar.get("shift")) else 0
        except ValueError:
            raise PracticeTabError(f"bar {number}: like and shift must be whole numbers (like = the bar to copy, shift = frets up or down).") from None
        if not 1 <= source < number:
            raise PracticeTabError(f"bar {number}: like {source} must be an EARLIER bar (1 to {number - 1}).")
        if source in failed:
            raise PracticeTabError(f"bar {number}: copies bar {source}, which has an error above.")
        if not -pt.MAX_FRET <= shift <= pt.MAX_FRET:
            raise PracticeTabError(f"bar {number}: shift {shift} is too far (at most {pt.MAX_FRET} frets).")
        moved, off = _copy(built[source - 1], shift)
        if off:
            raise PracticeTabError(f"bar {number}: copying bar {source} moved by {shift} frets puts string {off[0]} on fret {off[1]}, which is off the neck (0 to {pt.MAX_FRET}).")
        return moved, [f"like {source}" + (f" shift {shift}" if shift else "")], chord, section
    texts = _event_texts(bar.get("notes"))
    events, errors = pt.parse_events(texts, string_count, carried)
    if errors:
        raise PracticeTabError(f"bar {number}: " + " ".join(errors[:3]))
    problem = _bar_sum_problem(number, events, measure, meter, texts)
    if problem:
        raise PracticeTabError(problem)
    return events, texts, chord, section


def make_solo(args: Dict[str, Any]) -> pp.Made:
    """The checked tab for kind "solo" (see the top of this file). Raises PracticeTabError with sentences that say what to change, every bad bar at once. Pure; the same arguments always give the same tab."""
    stray = [name for name in args if name not in WHOLE_TAB_ARGS and _given(args.get(name))]
    if stray:
        raise PracticeTabError(f"{', '.join(stray)}: not an argument of a solo. Write the notes inside bars (each bar takes notes or like, and optionally chord and section); a solo itself takes {', '.join(WHOLE_TAB_ARGS)}.")
    tuning_name, tuning = pt.tuning_for(args.get("tuning"))
    tempo = pp._int(args.get("tempo"), "tempo", 30, 300)
    measure, meter = pp.parse_meter(args.get("time"))
    title = " ".join(str(args.get("title") or "").split())[:80]
    bars = args.get("bars")
    if not isinstance(bars, (list, tuple)) or not bars:
        raise PracticeTabError("bars: give the bars of the piece, a list like [{\"n\": 1, \"chord\": \"Am\", \"notes\": \"2:5 e 3:7 e 3:5 q\"}, {\"n\": 2, \"like\": 1}].")
    if len(bars) > pt.BARS_MAX_BARS:
        raise PracticeTabError(f"bars: a solo is at most {pt.BARS_MAX_BARS} bars; this has {len(bars)}.")
    root_scale = None
    if _given(args.get("key")) or _given(args.get("scale")):
        key_root, key_rest = pp.parse_key(args.get("key"))
        if key_root is None:
            raise PracticeTabError("key: give the root note, like A, F# or Bb (with scale, like minor pentatonic, to check the notes against).")
        scale_text = args.get("scale") or key_rest
        scale_name = pp.find_scale(scale_text) if _given(scale_text) else None
        if key_rest and pp.find_scale(key_rest) is None and pp.find_arpeggio(key_rest) is None:          # checked on its own: a valid scale given beside "Am F C G" must not hide the progression
            raise pp._leftover(args.get("key"), key_rest, "solo")
        if _given(args.get("scale")) and scale_name is None:
            raise PracticeTabError(f"scale: '{str(args.get('scale'))[:30]}' is not one I know. Use one of: {', '.join(pp.SCALES)}.")
        if scale_name is not None:
            root_scale = (key_root, pp.SCALES[scale_name], f"{pt.pc_name(key_root, pp._flats(key_root, scale_name))} {scale_name}")
    built: List[List[Event]] = []
    problems: List[str] = []
    chords: Dict[int, str] = {}
    sections: Dict[int, str] = {}
    carried: Optional[int] = None
    carry_in: List[Optional[int]] = []                  # the length each bar starts with when its first event gives none: the kept source needs it (backend/utils/practice_sources.py)
    failed: set = set()
    for number, bar in enumerate(bars, 1):
        carry_in.append(carried)
        try:
            events, _texts, chord, section = _read_bar(number, bar, built, failed, len(tuning), measure, meter, carried)
        except PracticeTabError as problem:
            problems.append(str(problem))
            failed.add(number)
            built.append([])                       # a later `like` of this bar is told it has an error, not given something made up
            continue
        built.append(events)
        carried = events[-1].ticks if events else carried
        if chord:
            chords[number] = chord
        if section:
            sections[number] = section
    if problems:
        shown = problems[:SHOWN_BAD_BARS]
        more = len(problems) - len(shown)
        raise PracticeTabError(f"{len(problems)} bar{'s' if len(problems) != 1 else ''} cannot be used: " + " ".join(shown) + (f" ...and {more} more." if more else "") + " Fix every bar listed and call again.")
    events = [e for bar in built for e in bar]
    tab = Tab(tuning, events, measure, meter, tuning_name, title or "Solo", tempo, False, part_starts=sections, bar_chords=chords, bar_numbers=True)
    starts = [0]
    for bar in built:
        starts.append(starts[-1] + len(bar))

    def where(event_number: int) -> str:
        bar_number = max(i for i in range(1, len(built) + 1) if starts[i - 1] < event_number)
        return f"bar {bar_number}, event {event_number - starts[bar_number - 1]}"

    errors, warnings = pt.check(tab, pt.BARS_MAX_EVENTS, pt.BARS_MAX_BARS, names=where)
    if errors:
        raise PracticeTabError("the tab did not pass its checks: " + " ".join(errors[:6]))
    summary = [f"{len(built)} bars of {meter}" + (f" at {tempo} bpm" if tempo else "") + f", {len(events)} events" + (f"; in {root_scale[2]}" if root_scale else "") + "."]
    if sections:
        summary.append("Sections: " + ", ".join(f"{name} (bar {at})" for at, name in sections.items()) + ".")
    if root_scale:
        out_by_bar = []
        for number, bar in enumerate(built, 1):
            outside = pt.outside_scale(Tab(tuning, bar, measure, meter), root_scale[0], root_scale[1])
            if outside:
                out_by_bar.append(f"bar {number}: {', '.join(outside)}")
        if out_by_bar:
            warnings.append(f"notes outside {root_scale[2]} (fine as passing notes, but say so): " + "; ".join(out_by_bar[:6]) + (f"; and {len(out_by_bar) - 6} more bars" if len(out_by_bar) > 6 else "") + ".")
    return pp.Made(tab, summary, list(dict.fromkeys(warnings)), pt.tempo_ladder(tempo), carry_in)
