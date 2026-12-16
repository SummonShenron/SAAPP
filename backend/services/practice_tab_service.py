"""`make_practice_tab` (2026-12-16): practice tab for the person to play (a riff, a scale, an arpeggio, a sweep-picking pattern) that code builds, checks and draws.

WHY NOT LET THE MODEL WRITE THE TAB. Freehand ASCII tab drifts: a column shifts, a fret is wrong for the key, a sweep climbs on two strings at once. Here the model only CHOOSES (the kind, the key, the strings, the
tuning, the tempo, or for a riff the notes as events) and code does the rest (backend/utils/practice_patterns.py): the notes of a scale, arpeggio or sweep are calculated from the tuning, a riff's events are held to
the same playability checks, and the drawing is aligned by code. The finished tab goes onto the turn (llm_turns.Turn.practice_tabs) and is put into the reply by code at the marker the model writes
(backend/utils/practice_tab_placement.py), so the voice that rewrites the answer cannot change it.

ORIGINAL EXERCISES ONLY. This never writes out a real song's tab (find_tabs gives a link for that). A riff the person invents or asks for in a style is fine; a song's own notes are not, and the tool says so.

Pure code behind it; nothing here is logged (no key, no events, no title)."""
import asyncio
import logging
from typing import Any, Dict, List

from backend.utils import llm_turns
from backend.utils import sonic_folder
from backend.utils import practice_patterns as patterns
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
        logger.warning("[practice tabs] could not save a tab to the .sonic folder.", exc_info=True)
        await _count("practice_tab_save_failed")
        return "NOT SAVED: the folder could not be written just now. Say so plainly; the tab is still in the answer."
    await _count("practice_tab_saved")
    prefix = "ALREADY SAVED (the same tab was saved before)" if how == "already saved" else "SAVED"
    return f"{prefix} as {sonic_folder.TABS_DIR}/{name}. {where}"


def _note(turn: Any) -> List[str]:
    return turn.practice_tabs if turn is not None and isinstance(getattr(turn, "practice_tabs", None), list) else []


async def make_practice_tab(args: Any, username: str = "") -> str:
    """What Sonic is told. Starts with ERROR when no tab was made (the sentence says what to change). With `save` true (they asked to keep it) the tab is also saved to their `.sonic/tabs/` folder."""
    request: Dict[str, Any] = args if isinstance(args, dict) else {}
    turn = llm_turns.current()
    held = _note(turn)
    if turn is not None and len(held) >= MAX_TABS_PER_TURN:
        await _count("practice_tab_limit")
        return f"ERROR: {MAX_TABS_PER_TURN} practice tabs are already made in this answer; that is the most for one reply. Tell the person you can make more in the next message."
    try:
        made = await asyncio.to_thread(patterns.make, request)
    except pt.PracticeTabError as problem:
        await _count("practice_tab_refused")
        return f"ERROR: {problem} Nothing was made; fix that and call make_practice_tab again."
    except Exception:
        await _count("practice_tab_refused")
        return "ERROR: the practice tab could not be built from those arguments. Check kind, key, quality and tuning, and try again."
    kind = str(request.get("kind") or "").strip().lower()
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
        lines.append("Heads-up (say these plainly): " + " ".join(made.warnings))
    if made.ladder:
        lines.append("Tempo ladder to practise up to the target: " + ", ".join(str(t) for t in made.ladder) + " bpm (quarter note).")
    if _flag(request.get("save")):
        lines.append(await _save(username, made.tab.title or str(request.get("title") or ""), block))
    lines.append(PRACTICE_ADVICE.get(kind, PRACTICE_ADVICE["riff"]))
    lines.append(SONG_NOTE)
    return "\n".join(lines)
