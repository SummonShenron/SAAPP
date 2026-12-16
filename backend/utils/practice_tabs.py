"""Guitar practice tabs made by CODE (2026-12-16): the model of a tab, the small note language riffs are written in, the checks, and the ASCII drawing.

WHY. A model that writes ASCII tab freehand drifts: columns slide out of line, a fret does not make the note it is said to, a "sweep" has two notes on one string or a stretch nobody can play. Sonic chooses the exercise (or
writes a riff as a list of notes in the language below) and this module checks it and draws it, so what the person reads is aligned and playable by construction. Scales, arpeggios and sweeps are built from theory in
backend/utils/practice_patterns.py; a free-form riff comes in as notes, never as drawn tab.

THE NOTE LANGUAGE (one string per event; the order is the order played):
    notes   `S:F` is string S (1 = the highest string) and fret F (0 to 24, or x for a muted note). `+` plays several together (`5:7+4:7`). `r` is a rest.
            A technique letter after the fret says how that note is reached: `h` hammer-on, `p` pull-off, `/` slide up into it, `\\` slide down into it (all four need the note before to be on the SAME string,
            `h` and `/` need a higher fret than that note and `p` and `\\` a lower one), `b` bend up, `~` vibrato.   Example: `1:12h`.
    length  `w h q e s` (whole to sixteenth); `.` after it makes it dotted (`e.`), `t` after it a triplet (`et`). Left out, it is the length of the event before (the first is `e`).
    pick    `d` down, `u` up. Left out, none is shown. (Hammer-ons, pull-offs and slides are not picked.)
    Example events:  "3:5 s d", "2:5 s d", "1:5 s d", "1:8h", "1:5p", "2:5 s u"

WHAT IS CHECKED (errors stop the tab; warnings are handed to the model to say): every string and fret exists in the tuning, no two notes on one string in one event, hammer-ons and slides go the way their letter says on
the same string, no event runs over a bar line, the length of the tab is sane; and as warnings: a chord or a position that needs more than a five-fret stretch, a shift of more than five frets between two events, a
last bar left short (it is filled with rests), and notes that are outside a scale the caller named.

Pure. Nothing here logs, reads a clock or touches the network; nothing a person wrote is kept."""
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

TPQ = 24                          # ticks in a quarter note: divides evenly into dotted sixteenths, sixteenth and eighth triplets
MAX_FRET = 24
MAX_EVENTS = 160                  # a practice tab is a pattern, not a song
MAX_BARS = 16
MAX_SPAN = 5                      # frets one hand covers without moving: index finger to pinky
MAX_SHIFT = 5
BASE = {"w": 4 * TPQ, "h": 2 * TPQ, "q": TPQ, "e": TPQ // 2, "s": TPQ // 4}
_LENGTH = re.compile(r"^(w|h|q|e|s)(\.|t)?$")
_NOTE = re.compile(r"^(\d{1,2}):(\d{1,2}|x)([hp/\\b~]?)$")
TECH_LABELS = {"h": "h = hammer-on", "p": "p = pull-off", "/": "/ = slide up", "\\": "\\ = slide down", "b": "b = bend", "~": "~ = vibrato", "x": "x = muted"}
CONNECTORS = ("h", "p", "/", "\\")
SUFFIXES = ("b", "~")
DOWN, UP = "d", "u"
PICK_MARK = {DOWN: "v", UP: "^"}

_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
SHARP_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
FLAT_NAMES = ("C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B")


class PracticeTabError(ValueError):
    """The tab cannot be made; the message says why in words the model can act on."""


def pc_of(name: Any) -> Optional[int]:
    """The pitch class (0 to 11) of a note name like C, F#, Bb, Ab or the unicode sharp and flat; None when it is not a note. Pure."""
    text = str(name or "").strip().replace("♯", "#").replace("♭", "b")
    match = re.fullmatch(r"([A-Ga-g])([#b]?)", text)
    if not match:
        return None
    value = _PC[match.group(1).upper()] + (1 if match.group(2) == "#" else -1 if match.group(2) == "b" else 0)
    return value % 12


def pc_name(pc: int, flats: bool = False) -> str:
    return (FLAT_NAMES if flats else SHARP_NAMES)[int(pc) % 12]


# ---- tunings ---------------------------------------------------------------------------------------------------------------------------------------------

def _midi(name: str, octave: int) -> int:
    return 12 * (octave + 1) + int(pc_of(name))


def _from_low(text: str) -> List[int]:
    """Pitches from the LOWEST string up, from names with octaves ("E2 A2 D3")."""
    out = []
    for token in text.split():
        match = re.fullmatch(r"([A-G][#b]?)(\d)", token)
        out.append(_midi(match.group(1), int(match.group(2))))
    return out


_PRESETS = {
    "standard": "E2 A2 D3 G3 B3 E4",
    "half step down": "Eb2 Ab2 Db3 Gb3 Bb3 Eb4",
    "d standard": "D2 G2 C3 F3 A3 D4",
    "c standard": "C2 F2 Bb2 Eb3 G3 C4",
    "drop d": "D2 A2 D3 G3 B3 E4",
    "drop c": "C2 G2 C3 F3 A3 D4",
    "drop b": "B1 F#2 B2 E3 G#3 C#4",
    "drop a": "A1 E2 A2 D3 F#3 B3",
    "a standard": "A1 D2 G2 C3 E3 A3",
    "dadgad": "D2 A2 D3 G3 A3 D4",
    "open d": "D2 A2 D3 F#3 A3 D4",
    "open g": "D2 G2 D3 G3 B3 D4",
    "open e": "E2 B2 E3 G#3 B3 E4",
    "7 string standard": "B1 E2 A2 D3 G3 B3 E4",
    "7 string drop a": "A1 E2 A2 D3 G3 B3 E4",
    "8 string standard": "F#1 B1 E2 A2 D3 G3 B3 E4",
}
PRESET_NAMES = tuple(_PRESETS)
_ALIASES = {"e standard": "standard", "standard e": "standard", "eb": "half step down", "e flat": "half step down", "eb standard": "half step down", "half step": "half step down",
            "d drop": "drop d", "a drop": "drop a", "c drop": "drop c", "b drop": "drop b", "seven string": "7 string standard", "7 string": "7 string standard", "eight string": "8 string standard",
            "8 string": "8 string standard", "d a d g a d": "dadgad", "7 string drop a tuning": "7 string drop a"}


def _custom(tokens: List[str]) -> List[int]:
    """Pitches (lowest string first) from note names given low to high ("D A D G B E"): each string is the nearest pitch class above the one before, a unison counts as an octave, and the lowest is placed between
    33 (A1) and 44 so that the usual tunings come out right."""
    pcs = [pc_of(t) for t in tokens]
    if len(tokens) < 4 or len(tokens) > 9 or any(p is None for p in pcs):
        raise PracticeTabError("tuning: give a name (standard, drop d, drop a, d standard, dadgad, open g, 7 string standard...) or 4 to 9 note names from the lowest string up, like D A D G B E.")
    low = 33 + (pcs[0] - 33) % 12
    pitches = [low]
    for pc in pcs[1:]:
        step = (pc - pitches[-1]) % 12
        pitches.append(pitches[-1] + (step or 12))
    return pitches


def tuning_for(spec: Any = None) -> Tuple[str, List[int]]:
    """(name, pitches from string 1 = HIGHEST to the lowest) for a tuning named in words or given as note names low to high. Standard when empty. Raises PracticeTabError for one it cannot read. Pure."""
    text = re.sub(r"\s+", " ", re.sub(r"[-_]+", " ", str(spec or "").lower())).strip()
    text = re.sub(r"\b(tuning|guitar|tuned)\b", "", text).strip()
    text = re.sub(r"\s+", " ", text)
    if not text:
        text = "standard"
    text = _ALIASES.get(text, text)
    if text in _PRESETS:
        return text, list(reversed(_from_low(_PRESETS[text])))
    tokens = re.split(r"[\s,]+", text.strip())
    if len(tokens) == 1 and re.fullmatch(r"[a-g]#?(?:[a-g]#?){3,8}", tokens[0]):
        tokens = re.findall(r"[a-g]#?", tokens[0])                        # "dadgbe" (sharps only: in a run of letters a b is a string, not a flat)
    low_to_high = _custom([t.upper() if len(t) == 1 else t[0].upper() + t[1:] for t in tokens])
    return "custom (" + " ".join(pc_name(p) for p in low_to_high) + ")", list(reversed(low_to_high))


def string_labels(tuning: List[int]) -> List[str]:
    """The letters at the start of each tab line, string 1 first. The highest string is lower case, as tab is written (e B G D A E; e B G D A D in drop D)."""
    names = [pc_name(p) for p in tuning]
    if names:
        names[0] = names[0].lower()
    width = max(len(n) for n in names) if names else 1
    return [n.ljust(width) for n in names]


def tuning_line(name: str, tuning: List[int]) -> str:
    return f"{name}: " + " ".join(pc_name(p) for p in reversed(tuning)) + " (low to high)"


# ---- the model --------------------------------------------------------------------------------------------------------------------------------------------

@dataclass
class Note:
    string: int
    fret: Optional[int]          # None for a muted note
    tech: str = ""               # how it is reached or played: one of h p / \ b ~ (or "" for none)


@dataclass
class Event:
    ticks: int
    notes: List[Note] = field(default_factory=list)     # empty for a rest
    pick: str = ""               # "d", "u" or ""


@dataclass
class Tab:
    tuning: List[int]
    events: List[Event]
    measure_ticks: int
    meter: str
    tuning_name: str = "standard"
    title: str = ""
    tempo: Optional[int] = None
    repeat: bool = False
    notes_for_reader: List[str] = field(default_factory=list)


def length_ticks(token: str) -> Optional[int]:
    """The ticks of a length word (w h q e s, with . dotted or t triplet), or None. Pure."""
    match = _LENGTH.match(str(token or "").strip().lower())
    if not match:
        return None
    base = BASE[match.group(1)]
    return base * 3 // 2 if match.group(2) == "." else base * 2 // 3 if match.group(2) == "t" else base


def length_word(ticks: int) -> str:
    for letter, base in BASE.items():
        for suffix, value in (("", base), (".", base * 3 // 2), ("t", base * 2 // 3)):
            if value == ticks:
                return letter + suffix
    return f"{ticks} ticks"


def parse_events(items: Any, string_count: int) -> Tuple[List[Event], List[str]]:
    """(events, errors) from a list of event strings in the note language (see the top of this file). Every error names the event by number. Never raises."""
    errors: List[str] = []
    events: List[Event] = []
    if not isinstance(items, (list, tuple)) or not items:
        return [], ["events: give a list of events, one string each, like \"3:5 s d\"."]
    last = BASE["e"]
    for number, raw in enumerate(items, 1):
        tokens = str(raw or "").strip().split()
        if not tokens:
            errors.append(f"event {number} is empty.")
            continue
        spec, rest = tokens[0], tokens[1:]
        notes: List[Note] = []
        problem = None
        if spec.lower() != "r":
            for part in spec.split("+"):
                match = _NOTE.match(part)
                if not match:
                    problem = f"event {number} ({raw}): '{part}' is not string:fret like 3:5 (a technique letter may follow the fret: h p / \\ b ~)."
                    break
                string, fret, tech = int(match.group(1)), match.group(2), match.group(3)
                if fret == "x":
                    notes.append(Note(string, None, "x"))
                    if tech:
                        problem = f"event {number} ({raw}): a muted note takes no technique letter."
                        break
                else:
                    notes.append(Note(string, int(fret), tech))
        if problem:
            errors.append(problem)
            continue
        ticks, pick = last, ""
        for token in rest:
            word = token.lower()
            if length_ticks(word) is not None:
                ticks = length_ticks(word)
            elif word in (DOWN, UP):
                pick = word
            else:
                problem = f"event {number} ({raw}): '{token}' is neither a length (w h q e s, dotted '.', triplet 't') nor a pick (d or u)."
                break
        if problem:
            errors.append(problem)
            continue
        last = ticks
        events.append(Event(ticks, notes, pick))
    return events, errors


def pitch(tab: Tab, note: Note) -> Optional[int]:
    return None if note.fret is None else tab.tuning[note.string - 1] + note.fret


def _bars(tab: Tab) -> Tuple[List[List[Event]], List[str]]:
    """The events cut into bars by their lengths, and the errors (an event over a bar line). A last bar that is short is filled with rests and said so by the caller."""
    bars: List[List[Event]] = []
    errors: List[str] = []
    current: List[Event] = []
    used = 0
    for number, event in enumerate(tab.events, 1):
        if used + event.ticks > tab.measure_ticks:
            errors.append(f"event {number} runs over the bar line of bar {len(bars) + 1}: split it, or change the lengths before it so the bar adds up to {tab.meter}.")
            return bars, errors
        current.append(event)
        used += event.ticks
        if used == tab.measure_ticks:
            bars.append(current)
            current, used = [], 0
    if current:
        gap = tab.measure_ticks - used
        current = current + _rests(gap)
        bars.append(current)
    return bars, errors


def _rests(ticks: int) -> List[Event]:
    out: List[Event] = []
    for size in sorted({v for v in (*BASE.values(), *(b * 3 // 2 for b in BASE.values()), *(b * 2 // 3 for b in BASE.values()))}, reverse=True):
        while ticks >= size:
            out.append(Event(size))
            ticks -= size
    if ticks:
        out.append(Event(ticks))
    return out


def check(tab: Tab) -> Tuple[List[str], List[str]]:
    """(errors, warnings). Errors mean the tab must not be shown. Pure."""
    errors: List[str] = []
    warnings: List[str] = []
    count = len(tab.tuning)
    if not tab.events:
        return ["the tab has no events."], warnings
    if len(tab.events) > MAX_EVENTS:
        return [f"too long: {len(tab.events)} events (a practice tab is at most {MAX_EVENTS})."], warnings
    previous: Optional[Event] = None
    for number, event in enumerate(tab.events, 1):
        seen = set()
        for note in event.notes:
            if not 1 <= note.string <= count:
                errors.append(f"event {number}: string {note.string} does not exist (this tuning has {count} strings, 1 = the highest).")
            elif note.string in seen:
                errors.append(f"event {number}: two notes on string {note.string} at once.")
            seen.add(note.string)
            if note.fret is not None and not 0 <= note.fret <= MAX_FRET:
                errors.append(f"event {number}: fret {note.fret} is off the neck (0 to {MAX_FRET}).")
            if note.tech in CONNECTORS:
                before = next((n for n in previous.notes if n.string == note.string and n.fret is not None), None) if previous else None
                if before is None or note.fret is None:
                    errors.append(f"event {number}: '{note.tech}' needs the event before it to have a played note on the same string (string {note.string}).")
                elif note.tech in ("h", "/") and note.fret <= before.fret:
                    errors.append(f"event {number}: '{note.tech}' goes UP to a higher fret than {before.fret} on string {note.string}, but this is fret {note.fret}.")
                elif note.tech in ("p", "\\") and note.fret >= before.fret:
                    errors.append(f"event {number}: '{note.tech}' goes DOWN to a lower fret than {before.fret} on string {note.string}, but this is fret {note.fret}.")
                if event.pick:
                    warnings.append(f"event {number}: a '{note.tech}' note is not picked, so its pick mark was left out.")
                    event.pick = ""
        fretted = [n.fret for n in event.notes if n.fret]
        if fretted and max(fretted) - min(fretted) > MAX_SPAN - 1:
            warnings.append(f"event {number}: frets {min(fretted)} to {max(fretted)} together is a stretch of {max(fretted) - min(fretted)} frets.")
        before_fretted = [n.fret for n in previous.notes if n.fret] if previous else []
        if fretted and before_fretted and not any(n.tech in ("/", "\\") for n in event.notes) and max(fretted + before_fretted) - min(fretted + before_fretted) > MAX_SHIFT:
            warnings.append(f"event {number}: the hand has to move: frets {min(fretted + before_fretted)} to {max(fretted + before_fretted)} are used in two events running.")
        previous = event if event.notes else None
    bars, bar_errors = _bars(tab)
    errors.extend(bar_errors)
    if not bar_errors:
        if len(bars) > MAX_BARS:
            errors.append(f"too long: {len(bars)} bars (a practice tab is at most {MAX_BARS}).")
        total = sum(e.ticks for e in tab.events)
        if total % tab.measure_ticks:
            warnings.append(f"the last bar was short by {length_word_sum(tab.measure_ticks - total % tab.measure_ticks)} and is filled with rests.")
    return errors, _dedupe(warnings)


def length_word_sum(ticks: int) -> str:
    sixteenths = ticks / BASE["s"]
    return f"{int(sixteenths)} sixteenth note{'s' if sixteenths != 1 else ''}" if sixteenths == int(sixteenths) else f"{ticks} ticks"


def _dedupe(items: Iterable[str]) -> List[str]:
    seen, out = set(), []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def outside_scale(tab: Tab, root_pc: int, intervals: Iterable[int]) -> List[str]:
    """The names of the played notes that are not in the scale ({root + each interval}), in the order first heard. Muted notes are not counted. Pure."""
    allowed = {(root_pc + i) % 12 for i in intervals}
    flats = root_pc in (5, 10, 3, 8, 1, 6)
    out: List[str] = []
    for event in tab.events:
        for note in event.notes:
            value = pitch(tab, note)
            if value is not None and value % 12 not in allowed and pc_name(value, flats) not in out:
                out.append(pc_name(value, flats))
    return out


# ---- drawing ---------------------------------------------------------------------------------------------------------------------------------------------

def _count_labels(bar: List[Event], measure_ticks: int, quarter_bars: bool) -> Optional[List[str]]:
    """Counting for a bar of quarter-note beats whose events all sit on the sixteenth-note grid: 1 e & a 2 e & a. None otherwise."""
    if not quarter_bars:
        return None
    labels, at = [], 0
    for event in bar:
        if at % (TPQ // 4):
            return None
        labels.append(("1234567890"[(at // TPQ) % 10] if at % TPQ == 0 else "e" if at % TPQ == TPQ // 4 else "&" if at % TPQ == TPQ // 2 else "a"))
        at += event.ticks
    return labels


def _cell(event: Event, string: int) -> Tuple[str, str]:
    """(connector slot, fret text + suffix) for one string in one event; ('-', '') when the string is not played."""
    for note in event.notes:
        if note.string == string:
            fret = "x" if note.fret is None else str(note.fret)
            if note.tech in CONNECTORS:
                return note.tech, fret
            return "-", fret + (note.tech if note.tech in SUFFIXES else "")
    return "-", ""


def render(tab: Tab, max_width: int = 62) -> str:
    """The drawn tab: a pick row above, one line per string, a counting row below when the rhythm allows, wrapped at bar lines (and inside a very long bar). Pure."""
    bars, _ = _bars(tab)
    labels = string_labels(tab.tuning)
    strings = range(1, len(labels) + 1)
    prefix = len(labels[0]) + 1                           # the label and the first bar line
    quarter_bars = tab.measure_ticks % TPQ == 0
    columns_by_bar: List[List[Dict[str, Any]]] = []
    for bar in bars:
        counts = _count_labels(bar, tab.measure_ticks, quarter_bars)
        columns_by_bar.append([
            {"cells": {s: _cell(event, s) for s in strings}, "pick": PICK_MARK.get(event.pick, " "), "count": counts[i] if counts else " "}
            for i, event in enumerate(bar)
        ])
    for columns in columns_by_bar:
        for column in columns:
            column["width"] = max([len(text) for _, text in column["cells"].values()] + [1])
    use_picks = any(e.pick for e in tab.events)
    use_counts = any(c["count"] != " " for columns in columns_by_bar for c in columns)

    def fresh() -> Dict[str, Any]:
        return {"pick": " " * prefix, "count": " " * prefix, "rows": [labels[s - 1] + "|" for s in strings], "width": prefix, "empty": True}

    blocks: List[str] = []
    line = fresh()

    def emit() -> None:
        nonlocal line
        if not line["empty"]:
            blocks.append("\n".join(([line["pick"].rstrip()] if use_picks else []) + line["rows"] + ([line["count"].rstrip()] if use_counts else [])))
        line = fresh()

    for columns in columns_by_bar:
        if not line["empty"] and line["width"] + sum(1 + c["width"] for c in columns) + 1 > max_width:
            emit()                                                       # the bar does not fit in what is left of this line: it starts the next one
        for column in columns:
            if not line["empty"] and line["width"] + 1 + column["width"] > max_width:
                emit()                                                   # a bar longer than a whole line carries on without a bar line
            line["pick"] += " " + column["pick"] + " " * (column["width"] - 1)
            line["count"] += " " + column["count"] + " " * (column["width"] - 1)
            for s in strings:
                connector, text = column["cells"][s]
                line["rows"][s - 1] += connector + text.ljust(column["width"], "-")
            line["width"] += 1 + column["width"]
            line["empty"] = False
        line["pick"] += " "
        line["count"] += " "
        line["rows"] = [row + "|" for row in line["rows"]]
        line["width"] += 1
    emit()
    return "\n\n".join(blocks)


def legend(tab: Tab) -> str:
    used = []
    for event in tab.events:
        for note in event.notes:
            for key in (note.tech if note.tech in TECH_LABELS else ""):
                if TECH_LABELS[key] not in used:
                    used.append(TECH_LABELS[key])
    picks = [f"{PICK_MARK[p]} = {'down' if p == DOWN else 'up'} pick" for p in (DOWN, UP) if any(e.pick == p for e in tab.events)]
    return ", ".join(picks + used)


def block(tab: Tab, max_width: int = 62) -> str:
    """The whole thing to show: a heading, the drawn tab and a one-line key, as plain text (put it in a code fence). Pure."""
    head = [tab.title] if tab.title else []
    info = [tuning_line(tab.tuning_name, tab.tuning), tab.meter + (f", quarter note = {tab.tempo} bpm" if tab.tempo else "") + (", repeat" if tab.repeat else "")]
    key = legend(tab)
    return "\n".join(head + info + [""] + [render(tab, max_width)] + ([""] + [key] if key else []))


def tempo_ladder(target: Optional[int]) -> List[int]:
    """Tempos to climb to a target: about 60 percent of it, then steps of about 10 percent, each rounded to 2 bpm. A short list, ending at the target. Empty without a sane target. Pure."""
    try:
        goal = int(target)
    except (TypeError, ValueError):
        return []
    if not 30 <= goal <= 300:
        return []
    steps = [round(goal * f / 2) * 2 for f in (0.6, 0.7, 0.8, 0.9)]
    out: List[int] = []
    for value in steps + [goal]:
        if value >= 30 and (not out or value > out[-1]):
            out.append(value)
    return out
