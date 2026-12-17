"""One practice tab with several styles in it (2026-12-16): a riff, a legato run, sweeps over a chord progression and a melodic ending, joined into ONE tab of whole bars.

WHY. A tab used to have exactly one `kind`, and every sweep, scale or arpeggio is a single looping bar of its own odd length, so two of them could not share a tab. This joins the pieces that already exist
(backend/utils/practice_patterns.py builds each shape, backend/utils/practice_tabs.py checks and draws), so every shape is the one that is tested today; this module only decides how many bars each part gets,
makes each part fill them exactly, and picks where on the neck each part starts.

THE ARGUMENTS (kind "mix"): the whole tab takes key, quality, tuning, tempo, time, title, save and `parts` (2 to 8, 32 bars in all). A part is the arguments its own kind already takes (riff: events, key, scale;
scale, arpeggio, sweep: key, quality, strings, lowest_string, position, direction, rhythm, technique, variation, flourish) plus `label`, `bars`, and for a sweep or arpeggio `chords` (["Am", "F", "C", "G"]: the part's
bars are shared out between them, one chord after another). A part inherits the whole tab's key and quality unless it names its own key. An argument that does not belong to a part's kind, or that belongs to the
whole tab, is an error that says where it goes: it is never ignored.

EVERY PART FILLS WHOLE BARS. A hand-written riff must add up to exactly its bars, or the error names the bar. A pattern built by code is looped when it divides the bars exactly; else, for a sweep, the hammer-on and
pull-off at the top are dropped when that makes it divide; else it is looped and the last bar ends on a chord tone held to the bar line. It never ends on a hammer-on or pull-off into nothing.

WHERE EACH PART STARTS. With no position of its own a part is built as near as it can be to where the last part ended (the nearest sweep shape, the nearest scale box), and a move across a join that a hand cannot
make in time is named in the warnings ("Legato to Sweeps").

Pure. Nothing here logs, reads a clock or touches the network; nothing a person wrote is kept."""
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from backend.utils import practice_patterns as pp
from backend.utils import practice_tabs as pt
from backend.utils.practice_tabs import Event, Note, PracticeTabError, Tab

MIN_PARTS = 2
MAX_PARTS = 8
LABEL_CHARS = 24
PART_KINDS = ("riff", "scale", "arpeggio", "sweep")
PART_ARGS: Dict[str, Set[str]] = {
    "riff": {"events", "key", "scale"},
    "scale": {"key", "quality", "strings", "lowest_string", "position", "direction", "rhythm", "technique", "variation"},
    "arpeggio": {"key", "quality", "strings", "lowest_string", "position", "direction", "rhythm", "technique", "chords"},
    "sweep": {"key", "quality", "strings", "lowest_string", "position", "direction", "rhythm", "flourish", "chords"},
}
_COMMON = {"kind", "label", "bars"}
WHOLE_TAB_ARGS = ("kind", "title", "key", "quality", "tuning", "tempo", "time", "parts", "save")
_ONLY_ON_THE_TAB = ("tuning", "tempo", "time", "title", "save")


def _given(value: Any) -> bool:
    return not (value is None or value == "" or (isinstance(value, (list, tuple, dict)) and not value))


def _clean_label(value: Any, number: int) -> str:
    text = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", str(value or "")).split())[:LABEL_CHARS].strip()
    return text or f"Part {number}"


def _copy(event: Event) -> Event:
    return Event(event.ticks, [Note(n.string, n.fret, n.tech) for n in event.notes], event.pick)


def _inherited_quality(quality: str, kind: str) -> str:
    """The whole tab's quality as this kind of part can use it: a sweep over "minor pentatonic" is a minor chord, a scale over "minor 7" is the minor scale. A quality of the right kind is used as it is."""
    scale, arpeggio = pp.find_scale(quality), pp.find_arpeggio(quality)
    if kind == "scale" and scale:
        return scale
    if kind != "scale" and arpeggio:
        return arpeggio
    # The other kind's name, by what it really is (not by the spelling): "m7" is a minor chord, "pentatonic" is the minor pentatonic scale.
    if kind == "scale" and arpeggio:
        return "minor" if pp.ARPEGGIOS[arpeggio][1] == 3 else "major"
    if scale:
        steps = pp.SCALES[scale]
        return "minor" if 3 in steps and 4 not in steps else "major"
    return "minor" if "minor" in pp._norm(quality) else "major"


def _last_position(events: List[Event], measure: int) -> Optional[int]:
    """The average fret of the fretted notes in the last bar of `events`: where the hand is when the part ends; None when it ends on open strings or rests only."""
    frets: List[int] = []
    used = 0
    for event in reversed(events):
        frets.extend(n.fret for n in event.notes if n.fret)
        used += event.ticks
        if used >= measure:
            break
    return round(sum(frets) / len(frets)) if frets else None


def _tones(kind: str, root: int, intervals: Any) -> Set[int]:
    """The notes a pattern may end on: every note of a chord; of a scale its root, third and fifth. A seven-note scale has them as its 1st, 3rd and 5th notes; a five or six note scale (the pentatonics, the blues
    scale, whole tone) does not, so there they are the notes a third and a fifth above the root."""
    if kind in ("arpeggio", "sweep"):
        steps = list(intervals)
    elif len(intervals) >= 7:
        steps = [intervals[i] for i in (0, 2, 4)]
    else:
        steps = [step for step in intervals if step in (0, 3, 4, 7)]
    return {(root + step) % 12 for step in steps}


def _length_is_a_word(ticks: int) -> bool:
    return not pt.length_word(ticks).endswith("ticks")


def fit(events: List[Event], alt: Optional[List[Event]], target: int, measure: int, ticks: int, tuning: List[int], tones: Set[int]) -> Tuple[List[Event], str]:
    """(events filling exactly `target` ticks, a sentence about how it was made to fit or ""). `events` all last `ticks` (a built pattern) and `target` is a whole number of them. Looped if it divides; else `alt`
    (the same pattern without its top flourish) looped if that divides; else looped and cut so that the last bar ends on a held chord tone. Raises PracticeTabError when no ending can be found. Pure."""
    slots = target // ticks
    for candidate, said in ((events, ""), (alt, "the hammer-on and pull-off at the top of the sweep were left out so that it fits the bars exactly")):
        if candidate and slots % len(candidate) == 0:
            return [_copy(candidate[i % len(candidate)]) for i in range(slots)], said
    sequence = [_copy(events[i % len(events)]) for i in range(slots)]
    per_bar = max(1, measure // ticks)
    for strict in (True, False):
        for keep in range(slots if slots == 1 else slots - 1, max(0, slots - per_bar), -1):          # one note for the whole part: it is kept and held (range(0, 0) would find no ending)
            last = sequence[keep - 1]
            held = (slots - keep + 1) * ticks
            played = [n for n in last.notes if n.fret is not None]
            if not played or any(n.tech in pt.CONNECTORS for n in last.notes) or not _length_is_a_word(held):
                continue
            if strict and any((tuning[n.string - 1] + n.fret) % 12 not in tones for n in played):
                continue
            out = sequence[:keep]
            out[-1].ticks = held
            return out, f"the pattern ({len(events)} notes) does not divide the bars exactly, so it was looped and the last bar ends on a held note"
    raise PracticeTabError("it cannot be made to fill those bars with a clean ending: change bars, the rhythm or the time signature.")


def _stray(part: Dict[str, Any], kind: str) -> Optional[str]:
    for name in part:
        if not _given(part.get(name)) or name in _COMMON or name in PART_ARGS[kind]:
            continue
        if name in _ONLY_ON_THE_TAB:
            return f"{name}: belongs to the whole tab, so set it on the mix itself and not on a part."
        return f"{name}: does not belong to a {kind} part (a {kind} part takes {', '.join(sorted(PART_ARGS[kind] | {'label', 'bars'}))}); it is not ignored, so remove it or put it on the part it belongs to."
    return None


def _chords(part: Dict[str, Any], bars: int) -> List[Tuple[str, Dict[str, str]]]:
    """[(chord as written, {"key": root, "quality": name})] for a part's `chords`, each chord given the same number of bars."""
    raw = part.get("chords")
    if not _given(raw):
        return []
    if not isinstance(raw, (list, tuple)) or not all(isinstance(c, str) for c in raw):
        raise PracticeTabError("chords: give a list of chord names, like [\"Am\", \"F\", \"C\", \"G\"].")
    if bars % len(raw):
        raise PracticeTabError(f"chords: {len(raw)} chords cannot share {bars} bars evenly; make bars a multiple of {len(raw)} (such as {len(raw)} or {2 * len(raw)}).")
    found = []
    for text in raw:
        chord = pp.parse_chord(text)
        if chord is None:
            raise PracticeTabError(f"chords: '{text}' is not a chord I can build. Use a note and Maj, m, dim, aug, 7, maj7, m7, m7b5 or dim7 (Am, F#m7, Bb, G7, Dm7b5); slash chords and sus chords are not built yet.")
        found.append((text.strip()[:8], {"key": chord[2], "quality": chord[1]}))
    return found


def _riff_part(part: Dict[str, Any], bars: int, measure: int, meter: str, tuning: List[int], key: Any) -> Tuple[List[Event], List[str], List[str]]:
    _check_key(key)                                   # the part's own key is held to the same rule as the mix's: "Am F C G" is refused, not cut down to A
    events, errors = pt.parse_events(part.get("events"), len(tuning))
    if errors:
        raise PracticeTabError("the riff could not be read: " + " ".join(errors[:6]))
    problems = pt.bar_problems(events, measure, meter, bars)
    if problems:
        raise PracticeTabError(problems[0])
    warnings: List[str] = []
    if _given(part.get("scale")):
        root, rest = pp.parse_key(key)
        scale_name = pp.find_scale(part.get("scale") or rest)
        if root is None or scale_name is None:
            raise PracticeTabError("key and scale: give a note like A and a scale like minor pentatonic, or leave both out.")
        outside = pt.outside_scale(Tab(tuning, events, measure, meter), root, pp.SCALES[scale_name])
        if outside:
            warnings.append(f"these notes are not in {pt.pc_name(root, pp._flats(root, scale_name))} {scale_name}: {', '.join(outside)}.")
    return events, [f"{len(events)} events as written"], warnings


def _pattern_part(kind: str, part: Dict[str, Any], bars: int, measure: int, meter: str, tuning: List[int], key: Any, quality: Any, near: Optional[int]) -> Tuple[List[Event], List[str], List[str], List[Tuple[int, str]], Optional[int]]:
    """(events, one-line facts, warnings, [(bar offset in the part, chord)], where the hand ended) for a scale, arpeggio or sweep part."""
    base = {name: part[name] for name in PART_ARGS[kind] if _given(part.get(name)) and name != "chords"}
    if "key" not in base and _given(key):
        base["key"] = key
        if "quality" not in base and _given(quality):
            base["quality"] = _inherited_quality(str(quality), kind)
    chords = _chords(part, bars)
    segments = chords or [("", {})]
    seg_bars = bars // len(segments)
    events: List[Event] = []
    facts: List[str] = []
    warnings: List[str] = []
    marks: List[Tuple[int, str]] = []
    for index, (chord_text, chord_args) in enumerate(segments):
        args = {**base, **chord_args}
        built = pp.build_pattern(kind, args, tuning, near=near)
        if measure % built.ticks:
            raise PracticeTabError(f"rhythm: notes of {built.ticks} ticks do not divide a bar of {meter} ({measure} ticks) evenly, so the part cannot fill whole bars; use another rhythm or another time signature.")
        alt = None
        if kind == "sweep" and str(args.get("flourish", "true")).lower() not in ("false", "0", "no"):
            lean = pp.build_pattern(kind, {**args, "flourish": "false"}, tuning, near=near).pattern.events
            alt = lean if len(lean) != len(built.pattern.events) else None
        filled, said = fit(built.pattern.events, alt, seg_bars * measure, measure, built.ticks, tuning, _tones(kind, built.root, built.intervals))
        events.extend(filled)
        if chord_text:
            marks.extend((index * seg_bars + b, chord_text) for b in range(seg_bars))
        fact = (f"{chord_text}: " if chord_text else "") + (built.pattern.summary[0] if built.pattern.summary else built.default_title)
        facts.append(fact + (f" ({said})" if said else ""))
        warnings.extend(built.pattern.warnings)
        near = _last_position(filled, measure) or near
    return events, facts, warnings, marks, near


def _check_key(key: Any) -> None:
    if not _given(key):
        return
    root, rest = pp.parse_key(key)
    if root is None:
        raise PracticeTabError("key: give the root note, like A, F# or Bb.")
    if rest and pp.find_scale(rest) is None and pp.find_arpeggio(rest) is None:
        raise pp._leftover(key, rest, "mixed tab")


def make_mix(args: Dict[str, Any]) -> pp.Made:
    """The checked tab for kind "mix" (see the top of this file). Raises PracticeTabError with a sentence that says what to change. Pure; the same arguments always give the same tab."""
    stray = [name for name in args if name not in WHOLE_TAB_ARGS and _given(args.get(name))]
    if stray:
        raise PracticeTabError(f"{', '.join(stray)}: not an argument of a mixed tab. Put it on the part it belongs to (inside parts); a mixed tab itself takes {', '.join(WHOLE_TAB_ARGS)}.")
    tuning_name, tuning = pt.tuning_for(args.get("tuning"))
    tempo = pp._int(args.get("tempo"), "tempo", 30, 300)
    measure, meter = pp.parse_meter(args.get("time"))
    title = " ".join(str(args.get("title") or "").split())[:80]
    key, quality = args.get("key"), args.get("quality")
    _check_key(key)
    parts = args.get("parts")
    if not isinstance(parts, (list, tuple)) or not all(isinstance(p, dict) for p in parts) or not MIN_PARTS <= len(parts) <= MAX_PARTS:
        raise PracticeTabError(f"parts: give {MIN_PARTS} to {MAX_PARTS} parts, each an object like {{\"label\": \"Riff\", \"kind\": \"riff\", \"bars\": 2, \"events\": [...]}}. "
                               "For one style on its own, use that kind directly instead of mix.")
    events: List[Event] = []
    warnings: List[str] = []
    summary: List[str] = []
    part_starts: Dict[int, str] = {}
    bar_chords: Dict[int, str] = {}
    spans: List[Tuple[int, str]] = []                  # (first event number, label) of every part
    bar_at = 1
    near: Optional[int] = None
    for number, part in enumerate(parts, 1):
        label = _clean_label(part.get("label"), number)
        who = f"part {number}" + (f" '{label}'" if _given(part.get("label")) else "")
        try:
            kind = pp._norm(part.get("kind"))
            if kind not in PART_KINDS:
                raise PracticeTabError(f"kind: use one of {', '.join(PART_KINDS)} (a part cannot be a mix).")
            problem = _stray(part, kind)
            if problem:
                raise PracticeTabError(problem)
            bars = pp._int(part.get("bars"), "bars", 1, pt.MIX_MAX_BARS)
            if bars is None:
                raise PracticeTabError("bars: say how many bars this part fills.")
            if bar_at - 1 + bars > pt.MIX_MAX_BARS:
                raise PracticeTabError(f"bars: the parts add up to more than {pt.MIX_MAX_BARS} bars, the most one tab holds.")
            if kind == "riff":
                filled, facts, found = _riff_part(part, bars, measure, meter, tuning, part.get("key") if _given(part.get("key")) else key)
                marks: List[Tuple[int, str]] = []
                near = _last_position(filled, measure) or near
            else:
                filled, facts, found, marks, near = _pattern_part(kind, part, bars, measure, meter, tuning, key, quality, near)
        except PracticeTabError as problem:
            raise PracticeTabError(f"{who} ({pp._norm(part.get('kind')) or 'no kind'}): {problem}") from None
        spans.append((len(events) + 1, label))
        events.extend(filled)
        part_starts[bar_at] = label
        for offset, chord in marks:
            bar_chords[bar_at + offset] = chord
        summary.append(f"Part {number} '{label}' ({kind}, bar{'s' if bars != 1 else ''} {bar_at}" + (f" to {bar_at + bars - 1}" if bars != 1 else "") + "): " + "; ".join(facts))
        warnings.extend(f"{label}: {text}" for text in found)
        bar_at += bars
    tab = Tab(tuning, events, measure, meter, tuning_name, title or "Mixed practice tab", tempo, False, part_starts=part_starts, bar_chords=bar_chords)

    def where(event_number: int) -> str:
        first, name = max((s for s in spans if s[0] <= event_number), key=lambda s: s[0])
        return f"{name}, event {event_number - first + 1}"

    joins = {spans[i][0]: f"{spans[i - 1][1]} to {spans[i][1]}" for i in range(1, len(spans))}
    errors, found = pt.check(tab, pt.MIX_MAX_EVENTS, pt.MIX_MAX_BARS, names=where, joins=joins)
    if errors:
        raise PracticeTabError("the tab did not pass its checks: " + " ".join(errors[:6]))
    warnings.extend(found)
    summary.insert(0, f"{len(parts)} parts in one tab, {bar_at - 1} bars of {meter}" + (f" at {tempo} bpm" if tempo else "") + ".")
    return pp.Made(tab, summary, list(dict.fromkeys(warnings)), pt.tempo_ladder(tempo))
