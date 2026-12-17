"""Whether a message asks for a practice tab (2026-12-16): a riff, a lick, a scale, an arpeggio, a sweep-picking pattern or a warm-up written out as tab for the person to play. Decided in code with no model
call, like the other route gates (backend/utils/pr_questions.py, backend/utils/tabs.py): only the tool agent has `practice_tab`, so a request it cannot see must be sent to it.

NOT THE SONG LOOKUP. "tabs for Blackbird" asks for a real song's tab and goes to `find_tabs` (a link and facts, never the notes). This is for original practice material, so it needs an exercise word
(sweep, arpeggio, scale, mode, lick, riff, exercise, drill, warm-up, legato, tapping, alternate picking) together with a tab word, or with a plain "make me one". "Give me tips on sweep picking" and
"what is a sweep" are questions, not requests, and stay with the ordinary reply. A false hit costs one tool-agent turn; a miss keeps the old reply (Sonic writes a tab freehand, with the notes unchecked).

Pure, never raises."""
import os
import re
from typing import Any


def enabled() -> bool:
    """PRACTICE_TABS=off switches the tool off at once."""
    return os.getenv("PRACTICE_TABS", "").strip().lower() not in ("0", "off", "false", "no")


_TAB = re.compile(r"\b(?:tabs?|tablature)\b", re.IGNORECASE)
_ITEM = re.compile(
    r"\b(?:sweeps?|sweep[- ]?picking|sweeping|arpeggios?|arps?|scales?|pentatonics?|modes?|lick|licks|riffs?|exercises?|drills?|warm[- ]?ups?|legato|tapping|alternate[- ]picking|"
    r"economy[- ]picking|shred(?:ding)?|(?:finger|picking) patterns?|picking patterns?|runs?|etudes?|phrases?)\b", re.IGNORECASE)
_STRONG_ITEM = re.compile(
    r"\b(?:sweeps?|sweep[- ]?picking|arpeggios?|arps?|pentatonics?|licks?|riffs?|exercises?|drills?|warm[- ]?ups?|legato|alternate[- ]picking|economy[- ]picking|etudes?)\b", re.IGNORECASE)
_MAKE = re.compile(
    r"\b(?:write|make|give|generate|create|come up with|design|build|put together|draft|compose|produce|whip up|cook up|invent|need|want|got any|have any|any)\b"
    r"|\bcan you (?:do|show|tab)\b|\b(?:tab|tabs) (?:me|out|up|this|that|it)\b", re.IGNORECASE)
_A_QUESTION = re.compile(r"\b(?:tips?|advice|how (?:do|to|can|should|does)|explain|what(?:'s| is| are| does| do)|why|difference between|which is|history of|who (?:invented|plays))\b", re.IGNORECASE)
_FOLLOW_UP = re.compile(r"\b(?:another|again|one more|in (?:the )?key of|but in|now (?:one|do|in|make)|same (?:but|thing)|make (?:it|that)|faster|slower|harder|easier|longer|shorter|drop [a-g]|"
                        r"with (?:more|fewer|four|five|six|seven|three) strings|on (?:three|four|five|six|seven|\d) strings|7[- ]string|"
                        r"add (?:\d+|more|another|a|some)(?: more)? (?:bars?|measures?|parts?|sections?|harmony|verse|chorus)|\d+ more bars?|change the (?:ending|intro|start|beginning|end|last)|extend (?:it|that|this|them)|"
                        r"(?:a )?harmony part|second guitar|combine|merge|put (?:them|those|these|it|that)(?: all)? together|mix (?:in|them|those|these|it|that)|(?:in|into|as) (?:one|a single) tab|one tab|"
                        # changing or reading some bars of a kept piece: "change bars 5 to 8", "show me bar 3", "make bars 5 to 8 harder", "redo the last 4 bars"
                        r"(?:change|edit|redo|rewrite|replace|fix|show|tweak|update|simplify|swap|rework|improve|read|print)(?: me)?(?: the)? (?:(?:first|last|next) (?:\d+ )?)?(?:bars?|measures?)\b|"
                        r"(?:bars?|measures?) \d+(?: ?(?:to|-|\u2013|through|and|&) ?\d+)? (?:harder|easier|faster|slower|different|simpler|shorter|longer|busier|again))", re.IGNORECASE)
# Longer pieces (2026-12-16): a solo, a lead line, a melody, an intro, an outro, a breakdown, a fingerstyle piece. Plain words like "solo", "lead", "intro" and "melody" are common in ordinary talk ("a solo trip",
# "she leads the team", "an intro for my essay"), so a piece word counts only with a request word AND something that makes it guitar: the word guitar, a tab word, a key or mode, a tuning, a progression, or a bar
# count. "The solo in <a song's name>" is the song lookup (find_tabs), never this.
_PIECE = re.compile(r"\b(?:solos?|lead(?: line| guitar| part)?|leads|melody|melodies|intro|outro|ending|breakdown|fingerstyle(?: piece| tune| part)?)\b", re.IGNORECASE)
_STRONG_PIECE = re.compile(r"\b(?:lead lines?|lead guitar|guitar leads?|guitar solos?|fingerstyle(?: piece| tune| part)?|lead licks?)\b", re.IGNORECASE)
_MODE = r"(?:minor|major|min|maj|pentatonic|blues|dorian|phrygian|lydian|mixolydian|locrian|harmonic|melodic)"
_GUITARISH = re.compile(
    r"\bguitars?\b|\bfret(?:board|s)?\b|\b(?:in|over) (?:the key of )?[A-G][#b\u266f\u266d]?(?:m(?:aj|in)?|M)?7?\b|\bdrop [a-g][#b]?\b|\bdadgad\b|\bhalf step down\b|\b(?:[5-9]|eight)[- ]strings?\b|\b\d{1,2}[- ]bars?\b|\b(?:in|over) (?:the key of )?[a-g][#b\u266f\u266d]? " + _MODE + r"\b"
    r"|\b[A-G][#b\u266f\u266d]? " + _MODE + r"\b|\b[A-G][#b]?m?(?:aj)?7?(?:\s+[A-G][#b]?m?(?:aj)?7?){2,}\b")
# Words that, after "solo in", are a key, a style, a tuning, a part of a song or a pronoun and so not the name of a song written in lower case ("the solo in eruption" is a song; "a solo in my style" is not).
_NOT_A_TITLE = (r"minor|major|min|maj|pentatonic|blues|dorian|phrygian|lydian|mixolydian|locrian|harmonic|melodic|key|keys|style|styles|my|your|our|his|her|their|its|this|that|these|those|an|any|some|each|every|"
                r"one|two|three|four|five|six|seven|eight|nine|ten|time|bars?|tuning|tune|tuned|half|full|middle|end|beginning|same|spirit|vein|manner|mood|tradition|way|order|case|general|verse|chorus|bridge|"
                r"song|songs|track|piece|rest|first|second|third|last|next|opening|closing|standard|open|drop|dadgad|the|and|or|with|for|over|under|between|about|like|each")
_NAMED_PIECE = re.compile(
    r"(?i:\b(?:solo|intro|outro|riff|lead|melody|breakdown|ending)s?\s+(?:in|from|of|to|on)\s+)"
    r"(?!(?i:the key of|the style|style of|a style|key of|the \w+ style|\d|drop\b|standard\b|open\b|dadgad\b|[a-g][#b\u266f\u266d]?(?![a-z])|[a-g][#b\u266f\u266d]?(?:m(?:aj|in)?)?7?(?![a-z])|[a-g][#b\u266f\u266d]?\s*" + _MODE + r"\b))"
    r"(?:(?i:(?:the|that|this|his|her|their)\s+(?:song|track|album)\b)|(?i:the\s+)?[A-Z0-9]|(?i:the\s+)?(?!(?i:" + _NOT_A_TITLE + r")\b)[a-z]{2,})")
_SAVE = re.compile(r"\b(?:save|keep|store|file)\b", re.IGNORECASE)          # "save that to a file" after a tab: the tool saves what code drew
_TAB_PATH = re.compile(r"\.sonic/tabs\b", re.IGNORECASE)          # their saved tabs live there; a message naming the folder is about a practice tab
_PLAYS = re.compile(r"\b(?:practice|practise|play|learn|work on|drill|warm up)\b", re.IGNORECASE)


def asks_for_practice_tab(text: Any, earlier: Any = "") -> bool:
    """True when `text` (the latest message; `earlier` is the person's message before it, for "now in E minor", or a list of their last few, newest first, for "one more in drop A" after "please save both") asks
    for original practice tab. Pure; never raises."""
    try:
        sample = str(text or "")
        if not sample.strip():
            return False
        if _TAB_PATH.search(sample) and not _A_QUESTION.search(sample):
            return True
        if _TAB.search(sample) and _ITEM.search(sample):
            return not _asks_how_only(sample)
        if _STRONG_ITEM.search(sample) and _MAKE.search(sample) and not _A_QUESTION.search(sample):
            return True
        if (_PIECE.search(sample) and not _NAMED_PIECE.search(sample) and _MAKE.search(sample) and not _A_QUESTION.search(sample) and not _SONG_FOR.search(sample)
                and (_STRONG_PIECE.search(sample) or _GUITARISH.search(sample) or _TAB.search(sample))):
            return True
        if _TAB.search(sample) and _PLAYS.search(sample) and _MAKE.search(sample) and not _A_QUESTION.search(sample) and not _SONG_FOR.search(sample):
            return True
        if (_FOLLOW_UP.search(sample) or _SAVE.search(sample)) and len(sample) < 200 and not _A_QUESTION.search(sample):
            before = earlier if isinstance(earlier, (list, tuple)) else [earlier]
            return any(str(b or "").strip() and asks_for_practice_tab(b) for b in before)
        return False
    except Exception:
        return False


_SONG_FOR = re.compile(r"\b(?:tabs?|chords) (?:for|to|of) (?!(?:the|a|an|my|each|this|that|these|every|some|me|practice)\b)\w", re.IGNORECASE)


def _asks_how_only(sample: str) -> bool:
    """A question about tab itself ("how do I read a tab for a scale?") with no request to write one."""
    return bool(_A_QUESTION.search(sample)) and not _MAKE.search(sample)
