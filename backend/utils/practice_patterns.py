"""Practice patterns built from theory (2026-12-16): scales, arpeggios and sweep-picking shapes in any key and any tuning, and the one entry point (`make`) that turns the tool's arguments into a checked tab.

THE IDEA. The notes are CALCULATED from the tuning and the notes of the scale or chord, never recalled, so a shape is right in every key and tuning by construction (tests check every key, every tuning and every
kind against the real pitch of each fret). A free-form riff comes in as a list of events in the note language (backend/utils/practice_tabs.py) and is held to the same checks.

SWEEPS. A sweep is one note per string on adjacent strings, ascending in pitch, the root on the lowest string, all inside a small window of frets (so the hand barres rather than leaps). The shape is SEARCHED:
for each window of four frets, take on each string the lowest chord tone above the one before; keep the windows where every string has one; prefer shapes with no open string, then the tightest, then the lowest on
the neck. That finds the standard shapes by itself: A minor on the top five strings comes out 12 14 14 13 12 (A E A C E), C major 3 5 5 5 3, A minor on six strings 5 7 7 5 5 5. Going up is down-picked, going down
is up-picked, and a hammer-on and pull-off on the top string is added when the next chord tone is within four frets.

ONE BAR IS ONE CYCLE. A pattern is drawn as a single bar of its own length (a five-string sweep up and down is ten sixteenths, drawn as 10/16), marked repeat, because the loop is what is practised. Scales are drawn
the same way; the bar is as long as the run.

Pure. No network, no clock, nothing logged."""
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from backend.utils import practice_tabs as pt
from backend.utils.practice_tabs import Event, Note, PracticeTabError, Tab

SCALES: Dict[str, Tuple[int, ...]] = {
    "major": (0, 2, 4, 5, 7, 9, 11), "minor": (0, 2, 3, 5, 7, 8, 10), "harmonic minor": (0, 2, 3, 5, 7, 8, 11), "melodic minor": (0, 2, 3, 5, 7, 9, 11),
    "dorian": (0, 2, 3, 5, 7, 9, 10), "phrygian": (0, 1, 3, 5, 7, 8, 10), "lydian": (0, 2, 4, 6, 7, 9, 11), "mixolydian": (0, 2, 4, 5, 7, 9, 10), "locrian": (0, 1, 3, 5, 6, 8, 10),
    "major pentatonic": (0, 2, 4, 7, 9), "minor pentatonic": (0, 3, 5, 7, 10), "blues": (0, 3, 5, 6, 7, 10), "phrygian dominant": (0, 1, 4, 5, 7, 8, 10), "whole tone": (0, 2, 4, 6, 8, 10),
    "diminished": (0, 2, 3, 5, 6, 8, 9, 11), "half whole diminished": (0, 1, 3, 4, 6, 7, 9, 10),
}
ARPEGGIOS: Dict[str, Tuple[int, ...]] = {
    "major": (0, 4, 7), "minor": (0, 3, 7), "diminished": (0, 3, 6), "augmented": (0, 4, 8), "dominant 7": (0, 4, 7, 10), "major 7": (0, 4, 7, 11), "minor 7": (0, 3, 7, 10),
    "half diminished": (0, 3, 6, 10), "diminished 7": (0, 3, 6, 9), "minor major 7": (0, 3, 7, 11),
}
_SCALE_ALIASES = {"min": "minor", "m": "minor", "aeolian": "minor", "natural minor": "minor", "maj": "major", "ionian": "major", "pentatonic minor": "minor pentatonic", "minor pent": "minor pentatonic",
                  "minor pentatonic scale": "minor pentatonic", "pentatonic major": "major pentatonic", "major pent": "major pentatonic", "pentatonic": "minor pentatonic", "harmonic": "harmonic minor",
                  "melodic": "melodic minor", "spanish": "phrygian dominant", "phrygian dom": "phrygian dominant", "whole half diminished": "diminished", "half whole": "half whole diminished",
                  "dim": "diminished"}
_ARP_ALIASES = {"min": "minor", "m": "minor", "maj": "major", "dim": "diminished", "aug": "augmented", "dom7": "dominant 7", "dominant": "dominant 7", "7": "dominant 7", "dominant seventh": "dominant 7",
                "maj7": "major 7", "major seventh": "major 7", "m7": "minor 7", "min7": "minor 7", "minor seventh": "minor 7", "m7b5": "half diminished", "min7b5": "half diminished", "dim7": "diminished 7",
                "diminished seventh": "diminished 7", "minmaj7": "minor major 7", "m maj7": "minor major 7", "major triad": "major", "minor triad": "minor", "triad": "major"}
KINDS = ("scale", "arpeggio", "sweep", "riff", "mix", "solo")
RHYTHMS = {"16ths": pt.BASE["s"], "sixteenths": pt.BASE["s"], "8ths": pt.BASE["e"], "eighths": pt.BASE["e"], "triplets": pt.BASE["e"] * 2 // 3, "quarters": pt.BASE["q"]}
VARIATIONS = ("straight", "groups3", "groups4", "thirds")
SWEEP_WINDOW = 4
SCALE_SPAN = 5
ARPEGGIO_SPAN = 6


def _norm(text: Any) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[-_]+", " ", str(text or "").lower())).strip()


def parse_key(text: Any) -> Tuple[Optional[int], str]:
    """(pitch class of the root, what follows it) for "A", "F#", "Bb minor", "Am", "C# harmonic minor", "B flat"; (None, "") when it does not start with a note. Pure."""
    match = re.match(r"^\s*([A-Ga-g])(?:\s*(sharp|flat)\b|(#|b|\u266f|\u266d)(?![a-ln-zA-LN-Z]))?\s*(.*)$", str(text or ""), re.IGNORECASE)
    if not match:
        return None, ""
    accidental = (match.group(2) or match.group(3) or "").lower()
    sign = "#" if accidental in ("#", "\u266f", "sharp") else "b" if accidental in ("b", "\u266d", "flat") else ""
    return pt.pc_of(match.group(1).upper() + sign), match.group(4).strip()


def spell_flats(key_text: Any, root: int, quality: str) -> bool:
    """Whether to name the notes with flats: the way the person wrote the key if it has a sharp or a flat ("F#", "Bb"), else the usual spelling for that key. Pure."""
    match = re.match(r"^\s*[A-Ga-g]\s*(#|sharp|\u266f|b\b|flat|\u266d)", str(key_text or ""), re.IGNORECASE)
    if match:
        return match.group(1).lower() in ("b", "flat", "\u266d")
    return _flats(root, quality)


def find_scale(text: Any) -> Optional[str]:
    name = _norm(text)
    name = _SCALE_ALIASES.get(name, name)
    return name if name in SCALES else None


def find_arpeggio(text: Any) -> Optional[str]:
    name = _norm(text)
    name = re.sub(r"\barpeggio\b", "", name).strip()
    name = _ARP_ALIASES.get(name, name)
    return name if name in ARPEGGIOS else None


def _flats(root: int, quality: str) -> bool:
    """Whether to spell this key with flats (F, Bb, Eb, Ab, Db, Gb, and minor keys on D G C F Bb Eb)."""
    minorish = "minor" in quality or quality in ("dorian", "phrygian", "locrian", "diminished")
    return root in ((5, 10, 3, 8, 1, 6) if not minorish else (2, 7, 0, 5, 10, 3, 8))


# ---- finding the notes ---------------------------------------------------------------------------------------------------------------------------------

def _used_strings(total: int, how_many: Optional[int], lowest: Optional[int], default_count: int) -> List[int]:
    """The string numbers used, from the lowest pitched up (string 1 is the highest). By default the TOP `how_many` strings; `lowest` moves the group."""
    count = int(how_many or default_count)
    if not 2 <= count <= total:
        raise PracticeTabError(f"strings: use 2 to {total} strings for this tuning, not {count}.")
    low = int(lowest) if lowest else count
    if not count <= low <= total:
        raise PracticeTabError(f"lowest_string {low} cannot hold {count} strings (it must be between {count} and {total}; string 1 is the highest).")
    return list(range(low, low - count, -1))


def _window_notes(tuning: List[int], pcs: Sequence[int], used: List[int], lo: int, hi: int) -> List[Tuple[int, int, int]]:
    """(pitch, string, fret) of every note of the set in the window, one per pitch (the one on the higher string, the lower fret), lowest first. Pure."""
    found: Dict[int, Tuple[int, int, int]] = {}
    allowed = set(pcs)
    for string in used:
        for fret in range(lo, min(hi, pt.MAX_FRET) + 1):
            value = tuning[string - 1] + fret
            if value % 12 in allowed and (value not in found or fret < found[value][2]):
                found[value] = (value, string, fret)
    return sorted(found.values())


def _auto_low(tuning: List[int], root: int, lowest_string: int, position: Optional[int]) -> int:
    if position is not None:
        return max(0, min(int(position), pt.MAX_FRET - 3))
    return (root - tuning[lowest_string - 1]) % 12            # the root under the first finger of the lowest string


@dataclass
class Pattern:
    events: List[Event]
    title: str
    summary: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    note_ticks: int = pt.BASE["s"]
    strings: int = 0


def _alternate(index: int) -> str:
    return pt.DOWN if index % 2 == 0 else pt.UP


def _run(notes: List[Tuple[int, int, int]], variation: str, legato: bool, ticks: int, direction: str) -> List[Event]:
    """The events for a run over `notes` (lowest first): up, down or both, straight or in groups. Picks alternate; with `legato` a second note on the same string is hammered on (going up) or pulled off
    (going down). Going up and then down drops the top note and the bottom note the second time, so the run loops without repeating one."""
    count = len(notes)
    if variation == "groups3":
        up = [i + k for i in range(count - 2) for k in range(3)]
    elif variation == "groups4":
        up = [i + k for i in range(count - 3) for k in range(4)]
    elif variation == "thirds":
        up = [x for i in range(count - 2) for x in (i, i + 2)]
    else:
        up = list(range(count))
    back = list(reversed(up))
    order = up if direction == "up" else back if direction == "down" else up + back[1:-1]
    events: List[Event] = []
    previous: Optional[Tuple[int, int, int]] = None
    for position, index in enumerate(order):
        _, string, fret = notes[index]
        tech, pick = "", _alternate(position)
        if legato and previous is not None and previous[1] == string and previous[2] != fret:
            tech, pick = ("h" if fret > previous[2] else "p"), ""
        events.append(Event(ticks, [Note(string, fret, tech)], pick))
        previous = notes[index]
    return events


def scale_or_arpeggio(kind: str, tuning: List[int], root: int, intervals: Sequence[int], *, how_many: Optional[int], lowest: Optional[int], position: Optional[int], variation: str,
                      legato: bool, direction: str, ticks: int, near: Optional[int] = None) -> Pattern:
    """`near` (a mixed tab, practice_mix.py): with no `position`, the box nearest this fret is used (the same box an octave up) instead of the one the root lands on first."""
    total = len(tuning)
    used = _used_strings(total, how_many, lowest, total)
    lo = _auto_low(tuning, root, used[0], position)
    span = ARPEGGIO_SPAN if kind == "arpeggio" else SCALE_SPAN
    pcs = [(root + i) % 12 for i in intervals]
    lows = [lo]
    if position is None and near is not None:
        lows = sorted({c for c in (lo, lo + 12) if c <= pt.MAX_FRET - 3}, key=lambda c: (abs(c - near), c))
    for lo in lows:
        notes = _window_notes(tuning, pcs, used, lo, lo + span - 1)
        if len(notes) >= max(5, len(intervals) // 2 + 3):
            break
    else:
        raise PracticeTabError(f"{kind}: frets {lo} to {lo + span - 1} on those strings hold only {len(notes)} notes of it; try another position or more strings.")
    variation = variation if kind == "scale" and variation in VARIATIONS else "straight"
    events = _run(notes, variation, legato, ticks, direction)
    summary = [f"position: frets {min(n[2] for n in notes)} to {max(n[2] for n in notes)} on strings {used[-1]} to {used[0]} ({len(notes)} notes, lowest first)",
               "frets by string (lowest note first): " + ", ".join(f"{s}:{f}" for _, s, f in notes)]
    return Pattern(events, "", summary, [], ticks, len(used))


def sweep_shapes(tuning: List[int], root: int, intervals: Sequence[int], used: List[int]) -> List[Tuple[int, ...]]:
    """Every one-note-per-string shape (frets, lowest string first) inside a four-fret window with the root on the lowest string and the pitch rising string by string, best first. Pure."""
    tones = {(root + i) % 12 for i in intervals}
    shapes: Dict[Tuple[int, ...], int] = {}
    for lo in range(0, pt.MAX_FRET - SWEEP_WINDOW + 2):
        hi = lo + SWEEP_WINDOW - 1
        frets: List[int] = []
        previous = -1
        for k, string in enumerate(used):
            base = tuning[string - 1]
            options = [f for f in range(lo, hi + 1) if base + f > previous and (base + f) % 12 in tones and (k > 0 or (base + f) % 12 == root)]
            if not options:
                frets = []
                break
            fret = min(options, key=lambda f: base + f)
            frets.append(fret)
            previous = base + fret
        if frets:
            shapes.setdefault(tuple(frets), lo)
    return sorted(shapes, key=lambda s: (0 in s, max(s) - min(s), min(s)))


def sweep(tuning: List[int], root: int, intervals: Sequence[int], *, how_many: Optional[int], lowest: Optional[int], position: Optional[int], direction: str, flourish: bool, ticks: int) -> Pattern:
    total = len(tuning)
    used = _used_strings(total, how_many, lowest, min(5, total) if total >= 5 else total)
    if len(used) < 3:
        raise PracticeTabError("a sweep needs at least 3 strings.")
    shapes = sweep_shapes(tuning, root, intervals, used)
    if not shapes:
        raise PracticeTabError("sweep: no shape of one note per string fits that chord on those strings; try another key, quality or number of strings.")
    shape = min(shapes, key=lambda s: (abs(min(s) - position), shapes.index(s))) if position is not None else shapes[0]
    notes = [(used[i], shape[i]) for i in range(len(used))]
    up_events = [Event(ticks, [Note(s, f)], pt.DOWN) for s, f in notes]
    warnings: List[str] = []
    turn: List[Event] = []
    if flourish and direction == "both":
        top_string, top_fret = notes[-1]
        tones = {(root + i) % 12 for i in intervals}
        above = next((f for f in range(top_fret + 1, min(top_fret + 4, pt.MAX_FRET) + 1) if (tuning[top_string - 1] + f) % 12 in tones), None)
        if above is not None:
            turn = [Event(ticks, [Note(top_string, above, "h")]), Event(ticks, [Note(top_string, top_fret, "p")])]
        else:
            warnings.append("no chord tone sits within four frets above the top note, so there is no hammer-on and pull-off at the top.")
    down_events = [Event(ticks, [Note(s, f)], pt.UP) for s, f in reversed(notes[1:-1])]
    if direction == "up":
        events = up_events
    elif direction == "down":
        events = [Event(ticks, [Note(s, f)], pt.UP) for s, f in reversed(notes)]
    else:
        events = up_events + turn + down_events
    names = " ".join(pt.pc_name((tuning[s - 1] + f) % 12) for s, f in notes)
    summary = [f"strings {used[0]} up to {used[-1]}, frets {' '.join(str(f) for _, f in notes)} ({names}): one note per string, the root on string {used[0]}",
               "going up every note is a down-pick in one sweeping motion; coming back down every note is an up-pick" if direction == "both" else "one sweeping motion across the strings"]
    return Pattern(events, "", summary, warnings, ticks, len(used))


# ---- the entry point -------------------------------------------------------------------------------------------------------------------------------------------

def _meter_for(total_ticks: int, note_ticks: int) -> str:
    notes = total_ticks // note_ticks if note_ticks else 0
    if note_ticks == pt.BASE["s"]:
        return f"{notes // 4}/4" if notes % 4 == 0 else f"{notes}/16"
    if note_ticks == pt.BASE["e"]:
        return f"{notes // 2}/4" if notes % 2 == 0 else f"{notes}/8"
    if note_ticks == pt.BASE["e"] * 2 // 3:
        return f"{notes // 3}/4, eighth-note triplets" if notes % 3 == 0 else f"{notes} eighth-note triplets"
    return f"{notes}/4" if note_ticks == pt.BASE["q"] else f"{notes} notes"


def parse_meter(text: Any) -> Tuple[int, str]:
    """(ticks in a bar, its label) from "4/4", "7/8", "11/16"; raises PracticeTabError for anything else. Pure."""
    match = re.fullmatch(r"\s*(\d{1,2})\s*/\s*(1|2|4|8|16)\s*", str(text or "4/4"))
    if not match or not 1 <= int(match.group(1)) <= 32:
        raise PracticeTabError("time: use a signature like 4/4, 3/4, 6/8, 7/8 or 11/16.")
    return int(match.group(1)) * 4 * pt.TPQ // int(match.group(2)), f"{match.group(1)}/{match.group(2)}"


def _int(value: Any, name: str, low: int, high: int) -> Optional[int]:
    if value in (None, ""):
        return None
    match = re.fullmatch(r"\s*(\d+)(?:st|nd|rd|th)?\s*", str(value))
    if not match:
        raise PracticeTabError(f"{name}: '{value}' is not a number.")
    number = int(match.group(1))
    if not low <= number <= high:
        raise PracticeTabError(f"{name}: {number} is out of range ({low} to {high}).")
    return number


@dataclass
class Made:
    tab: Tab
    summary: List[str]
    warnings: List[str]
    ladder: List[int]
    carry_in: Optional[List[Optional[int]]] = None       # a solo only: the length each bar starts with when its first event names none


_CHORD = re.compile(r"^\s*([A-Ga-g])([#b\u266f\u266d]?)(.*)$")


def parse_chord(text: Any) -> Optional[Tuple[int, str, str]]:
    """(pitch class of the root, the quality's name in ARPEGGIOS, the root as a note name with its sign: "F#", "Bb") for a chord written the usual way: A, Am, F#m7, Bbmaj7, Dm7b5, G7, Cdim7, Caug, EM7. None when it is not one this can build (slash chords, sus, add9, 5)
    or not a chord at all. Pure."""
    match = _CHORD.match(str(text or ""))
    if not match or "/" in str(text):
        return None
    sign = {"#": "#", "\u266f": "#", "b": "b", "\u266d": "b"}.get(match.group(2), "")
    root = pt.pc_of(match.group(1).upper() + sign)
    rest = match.group(3).strip()
    if root is None:
        return None
    name = match.group(1).upper() + sign
    if rest in ("M", "M7", "\u0394", "\u03947"):                 # capital M is major: the lower case lookup below would read it as minor
        return root, "major 7" if rest != "M" else "major", name
    quality = find_arpeggio(rest) if rest else "major"
    return (root, quality, name) if quality else None


def looks_like_progression(text: Any) -> bool:
    """True for "Am F C G": two or more words that are each a chord. A key with a quality ("A minor") is not one. Pure."""
    words = str(text or "").split()
    return len(words) >= 2 and all(parse_chord(w) is not None for w in words)


def _leftover(key_text: Any, rest: str, what: str) -> PracticeTabError:
    """The error for text after the key's note that nothing used: a progression gets told how to ask for one, anything else where to put it."""
    if looks_like_progression(key_text) and what == "solo":
        return PracticeTabError(f"key: '{key_text}' is a chord progression, but a solo takes one key (A, or A with scale minor). Put each bar's chord on the bar: {{\"n\": 1, \"chord\": \"Am\", \"notes\": \"...\"}}.")
    if looks_like_progression(key_text) and what == "mixed tab":
        return PracticeTabError(f"key: '{key_text}' is a chord progression, but the key of a mixed tab is one note (A or Am). Put the chords on the part that plays them: chords: [\"Am\", \"F\", \"C\", \"G\"] "
                                f"(the part's bars are shared out between them).")
    if looks_like_progression(key_text):
        return PracticeTabError(f"key: '{key_text}' is a chord progression, but a {what} takes one key or one chord. For a progression (Am F C G) make a mixed tab: kind mix with a part whose chords are "
                                f"[\"Am\", \"F\", \"C\", \"G\"] (the bars are shared out between them); or ask for one chord at a time.")
    return PracticeTabError(f"key: '{key_text}' has '{rest}' after the note, which I cannot use. Give the root note alone (A, F#, Bb) and put the quality in quality.")


@dataclass
class Built:
    pattern: Pattern
    root: int
    intervals: Sequence[int]
    name: str
    ticks: int
    default_title: str


def build_pattern(kind: str, args: Dict[str, Any], tuning: List[int], near: Optional[int] = None) -> Built:
    """The scale, arpeggio or sweep for `args` (key, quality, strings, lowest_string, position, direction, rhythm, technique, variation, flourish) on `tuning`. `near` (a mixed tab) is the fret to stay close to
    when no position was given. Raises PracticeTabError. Pure."""
    root, rest = parse_key(args.get("key"))
    if root is None:
        raise PracticeTabError("key: give the root note, like A, F# or Bb.")
    quality_text = args.get("quality") or rest
    table, finder = (ARPEGGIOS, find_arpeggio) if kind in ("arpeggio", "sweep") else (SCALES, find_scale)
    quality = finder(quality_text)
    if args.get("quality") and rest and finder(rest) is None and find_scale(rest) is None and find_arpeggio(rest) is None:
        raise _leftover(args.get("key"), rest, kind)
    if quality is None and not str(quality_text or "").strip():
        quality = "major"
    if quality is None:
        if not args.get("quality") and looks_like_progression(args.get("key")):
            raise _leftover(args.get("key"), rest, kind)
        raise PracticeTabError(f"quality: '{quality_text}' is not one I can build. Use one of: {', '.join(table)}.")
    intervals = table[quality]
    flats = spell_flats(args.get("key"), root, quality)
    rhythm = _norm(args.get("rhythm") or "16ths")
    if rhythm not in RHYTHMS:
        raise PracticeTabError(f"rhythm: use one of {', '.join(sorted(set(RHYTHMS)))}.")
    ticks = RHYTHMS[rhythm]
    direction = _norm(args.get("direction") or "both")
    direction = {"updown": "both", "up down": "both", "up and down": "both", "ascending": "up", "descending": "down"}.get(direction, direction)
    if direction not in ("up", "down", "both"):
        raise PracticeTabError("direction: use up, down or both.")
    how_many = _int(args.get("strings"), "strings", 2, len(tuning))
    lowest = _int(args.get("lowest_string"), "lowest_string", 1, len(tuning))
    position = _int(args.get("position"), "position", 0, pt.MAX_FRET - 3)
    name = f"{pt.pc_name(root, flats)} {quality}"
    if kind == "sweep":
        pattern = sweep(tuning, root, intervals, how_many=how_many, lowest=lowest, position=position if position is not None else near, direction=direction,
                        flourish=str(args.get("flourish", "true")).lower() not in ("false", "0", "no"), ticks=ticks)
        return Built(pattern, root, intervals, name, ticks, f"{name} sweep on {pattern.strings} strings")
    variation = _norm(args.get("variation") or "straight").replace(" ", "")
    if variation not in VARIATIONS:
        raise PracticeTabError(f"variation: use one of {', '.join(VARIATIONS)}.")
    legato = str(args.get("technique") or "").strip().lower() in ("legato", "hammer", "hammer-on", "hammers")
    pattern = scale_or_arpeggio(kind, tuning, root, intervals, how_many=how_many, lowest=lowest, position=position, variation=variation, legato=legato, direction=direction, ticks=ticks, near=near)
    title = f"{name} {'arpeggio' if kind == 'arpeggio' else 'scale'}" + (" (legato)" if legato else "") + ("" if variation == "straight" else f", {variation}")
    return Built(pattern, root, intervals, name, ticks, title)


def make(args: Dict[str, Any]) -> Made:
    """A checked tab from the tool's arguments: kind (scale, arpeggio, sweep, riff or mix), and for the first three key and quality, for a riff events, for a mix its parts (backend/utils/practice_mix.py). Raises
    PracticeTabError with a sentence that says what to change. Pure; the same arguments always give the same tab."""
    kind = _norm(args.get("kind"))
    if kind not in KINDS:
        raise PracticeTabError(f"kind: use one of {', '.join(KINDS)}.")
    if kind == "mix":
        from backend.utils import practice_mix                      # imported here: practice_mix builds its parts with the functions above

        return practice_mix.make_mix(args)
    if kind == "solo":
        from backend.utils import practice_bars                     # imported here: practice_bars uses parse_meter and the helpers above

        return practice_bars.make_solo(args)
    tuning_name, tuning = pt.tuning_for(args.get("tuning"))
    tempo = _int(args.get("tempo"), "tempo", 30, 300)
    title = " ".join(str(args.get("title") or "").split())[:80]
    summary: List[str] = []
    warnings: List[str] = []
    if kind == "riff":
        events, errors = pt.parse_events(args.get("events"), len(tuning))
        if errors:
            raise PracticeTabError("the riff could not be read: " + " ".join(errors[:6]))
        measure, label = parse_meter(args.get("time"))
        tab = Tab(tuning, events, measure, label, tuning_name, title or "Riff", tempo, False)
        root_scale = None
        if args.get("key"):
            key_root, key_rest = parse_key(args.get("key"))
            if key_root is not None and key_rest and find_scale(key_rest) is None and find_arpeggio(key_rest) is None:
                raise _leftover(args.get("key"), key_rest, "riff")
        if args.get("key") and args.get("scale"):
            root, rest = parse_key(args.get("key"))
            scale_name = find_scale(args.get("scale") or rest)
            if root is None or scale_name is None:
                raise PracticeTabError("key and scale: give a note like A and a scale like minor pentatonic, or leave both out.")
            root_scale = (root, SCALES[scale_name], f"{pt.pc_name(root, _flats(root, scale_name))} {scale_name}")
    else:
        built = build_pattern(kind, args, tuning)
        pattern = built.pattern
        total = sum(e.ticks for e in pattern.events)
        tab = Tab(tuning, pattern.events, total, _meter_for(total, built.ticks), tuning_name, title or built.default_title, tempo, True)
        summary, warnings = pattern.summary, list(pattern.warnings)
        root_scale = (built.root, built.intervals, built.name)
    errors, found = pt.check(tab)
    if errors:
        raise PracticeTabError("the tab did not pass its checks: " + " ".join(errors[:6]))
    warnings.extend(found)
    if kind == "riff" and root_scale:
        outside = pt.outside_scale(tab, root_scale[0], root_scale[1])
        if outside:
            warnings.append(f"these notes are not in {root_scale[2]}: {', '.join(outside)}.")
    if kind in ("scale", "arpeggio") and len(tab.events) % 2 and any(e.pick for e in tab.events):
        warnings.append("the pattern has an odd number of notes, so when it repeats the pick direction swaps on every pass.")
    return Made(tab, summary, warnings, pt.tempo_ladder(tempo))
