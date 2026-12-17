"""`make_practice_tab` (2026-12-16): practice tab for the person to play (a riff, a scale, an arpeggio, a sweep-picking pattern) that code builds, checks and draws.

WHY NOT LET THE MODEL WRITE THE TAB. Freehand ASCII tab drifts: a column shifts, a fret is wrong for the key, a sweep climbs on two strings at once. Here the model only CHOOSES (the kind, the key, the strings, the
tuning, the tempo, or for a riff the notes as events) and code does the rest (backend/utils/practice_patterns.py): the notes of a scale, arpeggio or sweep are calculated from the tuning, a riff's events are held to
the same playability checks, and the drawing is aligned by code. The finished tab goes onto the turn (llm_turns.Turn.practice_tabs) and is put into the reply by code at the marker the model writes
(backend/utils/practice_tab_placement.py), so the voice that rewrites the answer cannot change it.

ORIGINAL EXERCISES ONLY. This never writes out a real song's tab (find_tabs gives a link for that). A riff the person invents or asks for in a style is fine; a song's own notes are not, and the tool says so.

Pure code behind it; nothing here is logged (no key, no events, no title)."""
import asyncio
import logging
from typing import Any, Dict, List, Tuple

from backend.utils import llm_turns
from backend.utils import sonic_folder
from backend.utils import practice_patterns as patterns
from backend.utils import practice_sources as sources
from backend.utils import practice_tab_placement as placement
from backend.utils import practice_tabs as pt
from backend.utils.db_utils import get_db

logger = logging.getLogger("SASS Logger")

MAX_TABS_PER_TURN = 4

SONG_NOTE = ("These are original practice patterns. If the person wants a real song's tab, use find_tabs (a link and facts); never write a song's own notes or lyrics from memory.")

PRACTICE_ADVICE = {
    "sweep": "Practise it slowly with a metronome. The right hand makes ONE smooth motion across the strings (down-picks going up, up-picks coming down); the left hand frets each note and lets go as soon as the next string "
             "sounds, so only one note rings at a time. Start at the lowest tempo below and move up one step only when it is clean.",
    "arpeggio": "Play it with alternate picking, slowly, with a metronome; let each note ring only until the next one. Move up a tempo step when it is clean three times in a row.",
    "scale": "Use alternate picking (down, up, down, up) with a metronome, keeping the fretting hand close to the neck. Move up a tempo step when it is clean three times in a row.",
    "riff": "Play it slowly with a metronome and loop the bar; speed it up one step at a time only when it is clean.",
    "solo": "It is written bar by bar. Play it one section at a time at the lowest tempo below, then join the sections, and only then the whole piece. Say in a line what each section does musically; do not go "
            "through it note by note, and do not claim it sounds good: code only proves the bars add up and the frets exist.",
    "mix": "It is one tab made of parts. Practise one part at a time, slowly, with a metronome, then play two neighbouring parts together to get across the join (the join facts say where the hand has to move), and "
           "only then the whole tab. Say in a line what each part is for; do not describe the tab note by note.",
}


async def _count(*keys: str) -> None:
    from backend.utils.self_counters import record_turn_counts

    await asyncio.to_thread(record_turn_counts, {key: 1 for key in keys})


def _flag(value: Any) -> bool:
    return value is True or str(value).strip().lower() == "true"


async def _save(username: str, title: str, text: str) -> str:
    """Saves the tab code drew to their `.sonic/tabs/` folder (backend/utils/sonic_folder.py) and says what happened. Never raises; counts only, no title or text is logged."""
    where = "Say in one short sentence that it is saved in their .sonic/tabs folder (the folder icon in the top bar opens it, and they can copy or download the file there). Do not write the tab into their project and do not try to put the drawing in a file yourself."
    if not username:
        await _count("practice_tab_save_failed")
        return "NOT SAVED: saving needs a signed-in account. Say so plainly."
    try:
        db = await asyncio.to_thread(get_db)
        if db is None:
            raise sonic_folder.FolderError("Their .sonic folder is not available right now.")
        name, how = await asyncio.to_thread(sonic_folder.save_tab, db, username, title, text)
    except sonic_folder.FolderError as problem:
        await _count("practice_tab_save_failed")
        return f"NOT SAVED: {problem} Say so plainly; the tab is still in the answer."
    except Exception:
        logger.warning("[practice tabs] could not save a tab to the .sonic folder.")
        await _count("practice_tab_save_failed")
        return "NOT SAVED: the folder could not be written just now. Say so plainly; the tab is still in the answer."
    await _count("practice_tab_saved")
    prefix = "ALREADY SAVED (the same tab was saved before)" if how == "already saved" else "SAVED"
    return f"{prefix} as {sonic_folder.TABS_DIR}/{name}. {where}"


async def _remember(request: Dict[str, Any], username: str, carry_in: Any = None, expected: Any = None) -> Tuple[str, str]:
    """(what to tell the model, "kept", "stale", "failed" or "too_big"). Keeps the bars of a solo that was just built (backend/utils/practice_sources.py). `expected` is (the title, the revision) the edit was
    made from: when another message changed that piece since, nothing is written ("stale"). Never raises."""
    try:
        title = await asyncio.to_thread(lambda db: sources.remember(db, username, request, carry_in=carry_in, expected=expected), await _db())
    except sources.StaleSource:
        return "", "stale"
    except Exception:
        logger.warning("[practice tabs] could not keep the bars of a piece.")
        return "The bars could not be kept just now, so this piece cannot be changed bar by bar later; say so only if they ask to change it.", "failed"
    if title is None:
        return "The piece is too big to keep for changing bar by bar; if they ask to change it later it has to be written again.", "too_big"
    await _count("practice_tab_source_saved")
    return (f"The bars are kept as '{title}'. To change some later (even in a later message), call make_practice_tab with based_on '{title}' and ONLY the bars that change, each with its n "
            "(action show with based_on reads the kept bars first, and says the revision to send back with the change)."), "kept"


async def _stale(title: str) -> str:
    await _count("practice_tab_refused", "practice_tab_edit_stale")
    return (f"ERROR: '{title or 'that piece'}' {sources.STALE_EDIT}, so these edits were NOT applied and nothing was made or kept. Call make_practice_tab with action show "
            "and based_on set to the piece to read its bars as they are now, then send the bars to change again (with the new revision).")


def _note(turn: Any) -> List[str]:
    return turn.practice_tabs if turn is not None and isinstance(getattr(turn, "practice_tabs", None), list) else []


async def _db() -> Any:
    return await asyncio.to_thread(get_db)


async def _show(request: Dict[str, Any], username: str) -> str:
    """The kept bars of a piece as they were written, or the list of pieces kept. Starts with ERROR when there is nothing to show."""
    if not username:
        return "ERROR: kept pieces need a signed-in account."
    try:
        db = await _db()
        if not str(request.get("based_on") or "").strip():
            have = await asyncio.to_thread(sources.titles, db, username)
            return ("PIECES KEPT (newest first): " + ", ".join(have) + ". Call again with action show and based_on set to one of them to read its bars.") if have else \
                "No piece is kept yet. A solo built with make_practice_tab is kept automatically for changing bar by bar; tabs made earlier have no source, so write those again as a new solo."
        source = await asyncio.to_thread(sources.source_for, db, username, request.get("based_on"))
    except pt.PracticeTabError as problem:
        return f"ERROR: {problem}"
    except Exception:
        logger.warning("[practice tabs] could not read a kept piece.")
        return "ERROR: the kept pieces could not be read just now. Say so plainly."
    await _count("practice_tab_shown")
    return ("KEPT BARS (as they were written; `like N` means a copy of bar N). To change some, call make_practice_tab with based_on set to this piece's title, revision set to the revision number below, and ONLY the "
            "bars that change, each with its n; every bar you do not send stays exactly as it is. If another message changes the piece first, your change is refused instead of overwriting theirs.\n" + sources.show_text(source, request.get("first"), request.get("last")))


async def make_practice_tab(args: Any, username: str = "") -> str:
    """What Sonic is told. Starts with ERROR when no tab was made (the sentence says what to change). With `save` true (they asked to keep it) the tab is also saved to their `.sonic/tabs/` folder. A solo is
    kept bar by bar for a signed-in person; `based_on` changes bars of a kept one (only the sent bars change) and `action` show reads them."""
    request: Dict[str, Any] = args if isinstance(args, dict) else {}
    action = str(request.get("action") or "").strip().lower()
    if action == "show":
        return await _show(request, username)
    if action not in ("", "make"):
        return "ERROR: action must be show (to read a kept piece's bars) or left out (to make or change a tab)."
    request = {name: value for name, value in request.items() if name != "action"}          # a service field: the builders refuse any argument they do not know
    edited: List[int] = []
    copies: List[int] = []
    expected = None
    editing = bool(str(request.get("based_on") or "").strip())
    if editing:
        try:
            if str(request.get("kind") or "solo").strip().lower() != "solo":
                raise pt.PracticeTabError("based_on: only a solo can be changed bar by bar; leave kind out or use solo.")
            source = await asyncio.to_thread(sources.source_for, await _db() if username else None, username, request.get("based_on"))
            current = source.get("_rev")
            read_at = current
            if str(request.get("revision") if request.get("revision") is not None else "").strip():
                try:
                    read_at = int(str(request.get("revision")).strip())
                except ValueError:
                    raise pt.PracticeTabError("revision: give the revision number that action show printed for the piece.") from None
            if current is not None and read_at != current:
                return await _stale(str(source.get("title") or ""))          # the bars were read at an older revision: refused before anything is built
            expected = (str(source.get("title") or ""), read_at) if read_at is not None else None
            merged, edited, copies = await asyncio.to_thread(sources.merge, source, request)
        except pt.PracticeTabError as problem:
            await _count("practice_tab_refused", "practice_tab_bar_refused")
            return f"ERROR: {problem} Nothing was made; fix that and call make_practice_tab again."
        request = {**merged, "save": request.get("save")}
    turn = llm_turns.current()
    held = _note(turn)
    if turn is not None and len(held) >= MAX_TABS_PER_TURN:
        await _count("practice_tab_limit")
        return f"ERROR: {MAX_TABS_PER_TURN} practice tabs are already made in this answer; that is the most for one reply. Tell the person you can make more in the next message."
    try:
        made = await asyncio.to_thread(patterns.make, request)
    except pt.PracticeTabError as problem:
        await _count("practice_tab_refused", *(["practice_tab_bar_refused"] if str(request.get("kind") or "").strip().lower() == "solo" else []))
        return f"ERROR: {problem} Nothing was made; fix that and call make_practice_tab again."
    except Exception:
        await _count("practice_tab_refused")
        return "ERROR: the practice tab could not be built from those arguments. Check kind, key, quality and tuning, and try again."
    kind = str(request.get("kind") or "").strip().lower()
    kept = ""
    if kind == "solo" and username:
        kept, outcome = await _remember(request, username, made.carry_in, expected)          # before the tab is added to the answer: an edit that was not kept is not shown as done
        if outcome == "stale":
            return await _stale(expected[0] if expected else "")
        if editing and outcome in ("failed", "too_big"):
            await _count("practice_tab_refused", "practice_tab_edit_unkept")
            return ("ERROR: the changed piece could not be kept just now, so these edits were NOT applied and nothing was made. Say so plainly and " + sources.RETRY_EDIT + "." if outcome == "failed" else
                    f"ERROR: with these changes the piece is too big to keep bar by bar (at most {sources.MAX_SOURCE_CHARS} characters), so they were NOT applied and nothing was made. Shorten the piece or use like for repeated bars.")
    block = pt.block(made.tab)
    repeat = block in held          # the same tab again (a redraw to save it, or asked twice): shown once, not twice in the answer
    number = held.index(block) + 1 if repeat else len(held) + 1
    if turn is not None and not repeat:
        held.append(block)
    await _count(f"practice_tab_{kind}", *(["practice_tab_warned"] if made.warnings else []))
    lines = [
        (f"PRACTICE TAB {number} again: this exact tab is already in your answer, so it is not added a second time." if repeat
         else f"PRACTICE TAB {number} (built and checked by code: every fret is real for the tuning and playable as written)."),
        f"Put {placement.marker(number)} on a line by itself where the tab belongs in your answer. The system draws the tab there exactly as built; do not retype, redraw or change it, and do not describe it note by note.",
        "",
        f"What it is: {made.tab.title}" + (f" ({made.tab.tuning_name} tuning)" if made.tab.tuning_name else ""),
    ]
    lines.extend(made.summary)
    if made.warnings:
        lines.append("Heads-up (say these plainly): " + " ".join(pt.group_warnings(made.warnings)))
    if made.ladder:
        lines.append("Tempo ladder to practise up to the target: " + ", ".join(str(t) for t in made.ladder) + " bpm (quarter note).")
    if _flag(request.get("save")):
        lines.append(await _save(username, made.tab.title or str(request.get("title") or ""), block))
    if kind == "solo" and username:
        if edited:
            await _count("practice_tab_edited")
            lines.append(f"Changed bars: {', '.join(str(n) for n in edited)}." + (f" Bars that copy a changed bar (like) changed with it: {', '.join(str(n) for n in copies)}." if copies else "")
                         + " Every other bar is exactly as it was before; say which bars changed and why, not the rest.")
        lines.append(kept)
    lines.append(PRACTICE_ADVICE.get(kind, PRACTICE_ADVICE["riff"]))
    lines.append(SONG_NOTE)
    return "\n".join(lines)
