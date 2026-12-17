"""The source of a piece written bar by bar, kept so a later message can change some bars and leave the rest exactly as they were (2026-12-16).

WHY. Only the DRAWING of a tab reaches the history the model sees later (and an old reply is cut to 1,500 characters there), so "make bars 5 to 8 harder" used to mean inventing the whole piece again, and every
other bar could change. Here the bars of every solo built for a signed-in person (backend/utils/practice_bars.py) are kept as written, a few at a time, and a later call can name that piece (`based_on`) and send
ONLY the bars that change: code lays them over the kept ones, builds the whole piece again and checks all of it. The bars not sent are the same strings as before, so they cannot drift.

THE ROW. One row per piece in the `sonic_folder` collection (kind "tab_source", backend/utils/sonic_folder.py), keyed by the title folded to lower case; the same title replaces the older source (rev + 1). At most
MAX_SOURCES pieces are kept per person, the oldest dropped. It is never shown in the folder panel (that lists tabs, memory and scratch only) and is erased with everything else they have ("forget everything").
Tabs saved before this, or made by another kind, have no source: `source_for` says so and the model offers to rebuild the piece as a new one; a source is never guessed from a drawing.

Owner-scoped: every query carries the username. No title, bar or note is logged: this module does not log. The database is passed in, so it is tested without one."""
import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from backend.utils import practice_bars
from backend.utils import practice_tabs as pt
from backend.utils.practice_tabs import BARS_MAX_BARS, PracticeTabError

class StaleSource(PracticeTabError):
    """The piece an edit was made from has been changed (or removed) by another message since it was read: nothing is written."""


RETRY_EDIT = "try the same call again"                                                                    # the words of a refusal that is worth sending again exactly as it was (services/native_loop.py)
STALE_EDIT = "was changed by another message after you read it"          # the words of the refusal; the tool loop reads them to let the model read the piece again and retry (services/native_loop.py)
COLLECTION = "sonic_folder"
SOURCE = "tab_source"
MAX_SOURCES = 20
MAX_SOURCE_CHARS = 60_000
SHOW_CHARS = 7_000                 # what one show returns at most
KEPT_ARGS = ("kind", "title", "key", "scale", "tuning", "tempo", "time")
EDITABLE_ARGS = ("title", "key", "scale", "tuning", "tempo", "time")
_TITLE_CHARS = 80
_index_ready = False


def _ensure_index(db: Any) -> None:
    """One kept piece per person and title, whatever happens at the same moment: a unique index on the `tab_source` rows only (the folder's other rows are not touched). Best effort and once; without it
    remember still works, and two first saves of one title at the same instant could leave two rows."""
    global _index_ready
    if _index_ready:
        return
    try:
        db[COLLECTION].create_index([("username", 1), ("kind", 1), ("key", 1)], unique=True, partialFilterExpression={"kind": SOURCE}, name="tab_source_one_per_title")
        _index_ready = True
    except Exception:
        pass


def _key(title: Any) -> str:
    return " ".join(str(title or "").split())[:_TITLE_CHARS].casefold()


def _clean_bar(bar: Any) -> Dict[str, Any]:
    """One bar as kept: only the fields a bar takes, text exactly as given (the whole source is bounded by MAX_SOURCE_CHARS; cutting one bar's text would change the notes), numbers as numbers."""
    out: Dict[str, Any] = {}
    for name in practice_bars.BAR_FIELDS:
        value = bar.get(name) if isinstance(bar, dict) else None
        if value in (None, "", [], {}):
            continue
        out[name] = value if isinstance(value, (int, float, list)) else str(value)
    return out


def _explicit_start(bar: Dict[str, Any], carried: Optional[int]) -> Dict[str, Any]:
    """The bar with the length its first event starts with written out when the model left it out (an event with no length takes the one before it, which may be in the previous bar). Kept this way, changing
    the previous bar later cannot change this one's rhythm. A bar that already says it, or a copy (`like`), is returned as it is. Pure."""
    notes = bar.get("notes")
    texts = [str(item) for item in notes] if isinstance(notes, (list, tuple)) else pt.split_events(notes)
    if not texts or not carried or any(pt.length_ticks(word.lower()) is not None for word in texts[0].split()[1:]):
        return bar
    word = pt.length_word(carried)
    if word.endswith("ticks"):
        return bar
    texts[0] = f"{texts[0]} {word}"
    return {**bar, "notes": texts if isinstance(notes, (list, tuple)) else " ".join(texts)}


def source_of(request: Dict[str, Any], carry_in: Optional[List[Optional[int]]] = None) -> Dict[str, Any]:
    """What is kept of a solo's arguments: the whole-piece arguments and every bar, with the bars numbered 1.. in order. `carry_in` is what Made.carry_in says (the length each bar starts with); with it, a bar
    whose first event names no length has it written in. Pure."""
    kept = {name: request[name] for name in KEPT_ARGS if request.get(name) not in (None, "", [], {})}
    kept["kind"] = "solo"
    bars = [{**_clean_bar(bar), "n": number} for number, bar in enumerate(request.get("bars") or [], 1)]
    if carry_in and len(carry_in) == len(bars):
        bars = [_explicit_start(bar, carry_in[index]) for index, bar in enumerate(bars)]
    kept["bars"] = bars
    return kept


def _rows(db: Any, username: str) -> List[Dict[str, Any]]:
    return sorted(list(db[COLLECTION].find({"username": username, "kind": SOURCE}, {"_id": 0})), key=lambda r: r.get("updated_at", ""), reverse=True)


def remember(db: Any, username: str, request: Dict[str, Any], *, now: Optional[datetime] = None, carry_in: Optional[List[Optional[int]]] = None, expected: Optional[Tuple[str, Any]] = None) -> Optional[str]:
    """Keeps the source of a solo that was just built and returns the title it is kept under, or None when nothing was kept (no one signed in, or too big). The same title replaces the older one. Never raises
    for a source that is too big: it is simply not kept, and the caller says so."""
    if db is None or not username:
        return None
    source = source_of(request, carry_in)
    title = " ".join(str(source.get("title") or "Solo").split())[:_TITLE_CHARS] or "Solo"
    source["title"] = title
    text = json.dumps(source, ensure_ascii=False, separators=(",", ":"))
    if len(text) > MAX_SOURCE_CHARS:
        return None
    stamp = (now or datetime.now(timezone.utc)).isoformat()
    # ONE write that replaces the piece of this title or makes it: a failed write leaves the older source as it was, and two saves of one title cannot leave two rows.
    where = {"username": username, "kind": SOURCE, "key": _key(title)}
    change = {"$set": {"title": title, "text": text, "updated_at": stamp}, "$inc": {"rev": 1}, "$setOnInsert": {"id": uuid.uuid4().hex, "created_at": stamp}}
    if expected is not None and expected[1] is not None and _key(expected[0]) == _key(title):
        # An edit of a kept piece is written only if the piece is still at the revision it was read at; another message got there first otherwise, and its bars are not overwritten with these.
        if not db[COLLECTION].update_one({**where, "rev": expected[1]}, change).matched_count:
            raise StaleSource("that piece was changed after it was read")
    else:
        _ensure_index(db)
        try:
            db[COLLECTION].update_one(where, change, upsert=True)
        except Exception as problem:
            if type(problem).__name__ != "DuplicateKeyError":
                raise
            db[COLLECTION].update_one(where, change, upsert=True)          # another message saved this title in the same instant: this one now replaces it (the row exists, so this cannot duplicate)
    try:
        for row in _rows(db, username)[MAX_SOURCES:]:
            db[COLLECTION].delete_one({"username": username, "id": row["id"], "rev": row.get("rev")})          # only if nobody has edited it since the list was read: an edit made a moment ago keeps its piece
    except Exception:
        pass                                           # housekeeping after a write that has already happened: it must not turn a kept edit into a reported failure; the next save removes what is left
    return title


def titles(db: Any, username: str) -> List[str]:
    """The pieces they can change, newest first."""
    return [row.get("title", "") for row in _rows(db, username)] if db is not None and username else []


def source_for(db: Any, username: str, title: Any) -> Dict[str, Any]:
    """The kept source of a piece, found by its title (case and spacing ignored). Raises PracticeTabError saying what to do when there is none. Pure apart from the read."""
    if db is None or not username:
        raise PracticeTabError("based_on: no pieces are kept without a signed-in account.")
    row = db[COLLECTION].find_one({"username": username, "kind": SOURCE, "key": _key(title)}, {"_id": 0}) if _key(title) else None
    if row is None:
        have = titles(db, username)
        called = " ".join(str(title or "").split())[:40]
        raise PracticeTabError(f"based_on: no kept piece is called '{called}'. " + (f"Pieces kept: {', '.join(have[:8])}. " if have else "No piece is kept yet. ")
                               + "A tab made before this, or saved as a file, has no source to change bar by bar: write the whole piece again as a new solo (and say so).")
    try:
        source = json.loads(row.get("text") or "{}")
    except ValueError:
        raise PracticeTabError("based_on: that kept piece could not be read; write the whole piece again as a new solo.") from None
    source["_rev"] = row.get("rev")                    # which revision this was read at: an edit is written only if the piece is still at it (remember), and merge leaves it out of the arguments
    return source


def _bar_number(bar: Any, count: int) -> int:
    try:
        number = int(str(bar.get("n") if isinstance(bar, dict) else "").strip())
    except ValueError:
        number = 0
    if not 1 <= number <= count + 1:
        raise PracticeTabError(f"bars: a changed bar needs n, the number of the bar it replaces (1 to {count}), or {count + 1} to add one at the end; this has {bar.get('n') if isinstance(bar, dict) else bar!r}.")
    return number


def merge(source: Dict[str, Any], request: Dict[str, Any]) -> Tuple[Dict[str, Any], List[int], List[int]]:
    """(the arguments for a whole solo, the bars that were replaced or added, the bars that are copies of one of those and so change with it). `request` carries only the bars that change, each with n, plus any
    whole-piece argument to change (title, key, scale, tuning, tempo, time). Everything else is the kept source, unchanged. Raises PracticeTabError. Pure."""
    stray = [name for name in request if name not in ("kind", "based_on", "action", "save", "bars", "revision", *EDITABLE_ARGS) and request.get(name) not in (None, "", [], {})]
    if stray:
        raise PracticeTabError(f"{', '.join(stray)}: not an argument when changing a kept piece. Send only bars (each with n) and whole-piece changes ({', '.join(EDITABLE_ARGS)}).")
    bars = [dict(bar) for bar in source.get("bars") or []]
    sent = request.get("bars")
    if sent is not None and not isinstance(sent, (list, tuple)):
        raise PracticeTabError("bars: give the changed bars as a list like [{\"n\": 5, \"notes\": \"...\"}].")
    changed: List[int] = []
    for bar in sent or []:
        number = _bar_number(bar, len(bars))
        unknown = [name for name in bar if name not in practice_bars.BAR_FIELDS and bar.get(name) not in (None, "", [], {})]
        if unknown:                                     # refused here, as creating the bar would: cleaning the bar first would drop the field and report the edit as done
            raise PracticeTabError(f"bar {number}: '{unknown[0]}' is not a bar field. A bar takes {', '.join(practice_bars.BAR_FIELDS)}.")
        replacement = {**_clean_bar(bar), "n": number}
        if number > len(bars):
            bars.append(replacement)
        else:
            bars[number - 1] = replacement
        changed.append(number)
    if len(bars) > BARS_MAX_BARS:
        raise PracticeTabError(f"bars: a solo is at most {BARS_MAX_BARS} bars.")
    moved: Set[int] = set(changed)
    copies: List[int] = []
    for number, bar in enumerate(bars, 1):                              # a copy of a bar that changed changes with it, down the chain
        try:
            source_bar = int(str(bar.get("like")).strip()) if bar.get("like") not in (None, "") else 0
        except ValueError:
            source_bar = 0
        if source_bar in moved and number not in moved:
            moved.add(number)
            copies.append(number)
    merged = {name: value for name, value in source.items() if name != "bars" and not name.startswith("_")}
    for name in EDITABLE_ARGS:
        if request.get(name) not in (None, "", [], {}):
            merged[name] = request[name]
    merged["kind"] = "solo"
    merged["bars"] = bars
    return merged, sorted(set(changed)), copies


def show_text(source: Dict[str, Any], first: Any = None, last: Any = None) -> str:
    """The bars `first` to `last` (the whole piece when left out) as they were written, one line a bar, for the model to read before it changes some. Cut at SHOW_CHARS with a line saying so. Pure."""
    bars = source.get("bars") or []

    def number(value: Any, default: int) -> int:
        try:
            return max(1, min(len(bars), int(str(value).strip())))
        except ValueError:
            return default

    start, end = number(first, 1) if first not in (None, "") else 1, number(last, len(bars)) if last not in (None, "") else len(bars)
    head = [f"{source.get('title', 'Solo')}: {len(bars)} bars" + "".join(f", {name} {source[name]}" for name in ("time", "tempo", "key", "scale", "tuning") if source.get(name))
            + (f", revision {source['_rev']}" if source.get("_rev") is not None else "")]
    lines: List[str] = []
    used = 0
    for index in range(start - 1, end):
        bar = bars[index]
        body = f"like {bar['like']}" + (f" shift {bar['shift']}" if bar.get("shift") else "") if bar.get("like") not in (None, "") else str(bar.get("notes") if not isinstance(bar.get("notes"), list) else " ".join(bar["notes"]))
        line = f"bar {index + 1}" + (f" [{bar['chord']}]" if bar.get("chord") else "") + (f" ({bar['section']})" if bar.get("section") else "") + f": {body}"
        if used + len(line) > SHOW_CHARS:
            lines.append(f"...cut here: bars {index + 1} to {end} not shown; ask for them with first and last.")
            break
        lines.append(line)
        used += len(line) + 1
    return "\n".join(head + lines)
