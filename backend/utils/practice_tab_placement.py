"""Where a practice tab goes in the reply (2026-12-16). The tab is built, checked and drawn by code (backend/utils/practice_tabs.py); a writer model that retypes it can shift one column or drop a fret,
and the tab is the whole point. So the tool agent only writes a marker, [[tab 1]], on its own line where the tab belongs, and CODE puts the drawn tab there (in a code block, so the columns line up) after the
reply is composed, the same way code places a shape sentence or a claim note (app.py). A tab the writer left out is added at the end; one it pasted whole is left alone; a marker for a tab that does not
exist is removed. Pure; nothing is logged.

WHY THE MARKER USED TO BE LOST (2026-12-16). The tool agent writes the marker in ITS answer, but that answer is only DATA for the voice that writes the reply, and nothing told the voice to keep the line: in 12
of 12 real tabs it dropped it and the tab was added at the end. Two fixes: `voice_note` tells the voice, on a turn that made a tab, to keep each marker line where the tab belongs; and `anchors` remembers the
paragraph the tool agent put in front of each marker, so when the voice drops the line anyway, `place_anchored` puts the tab after the paragraph of the reply that says the same thing, and only when nothing
matches does it go at the end."""
import re
from typing import Dict, Iterable, List, Tuple

_MARKER = re.compile(r"[ \t]*\[\[\s*tab\s*(\d{1,2})\s*\]\][ \t]*", re.IGNORECASE)
FENCE = "```"


def marker(number: int) -> str:
    return f"[[tab {number}]]"


def fenced(block: str) -> str:
    return f"{FENCE}\n{block.rstrip()}\n{FENCE}"


def _rows(block: str) -> List[str]:
    """The drawn string lines of a block (the lines that start with a string letter and a bar): what a reply that pasted the tab itself would still contain, line for line."""
    return [line.rstrip() for line in block.split("\n") if re.match(r"^[A-Za-z#]\S?\s*\|", line)]


def voice_note(count: int) -> str:
    """What the voice that writes the reply is told on a turn that made `count` tabs ("" for none). Placed beside DATA, never in the always-present rules, so other turns do not pay for it."""
    if count < 1:
        return ""
    names = ", ".join(marker(n) for n in range(1, min(int(count), 9) + 1))
    return (f"\nPRACTICE TAB MARKERS: code has built {count} practice tab{'s' if count != 1 else ''} and draws {'each' if count != 1 else 'it'} into your reply at its marker line ({names}). Keep each marker line from DATA, exactly as written "
            "and on a line of its own, at the place in your reply where that tab belongs (right after the sentence that introduces it). Never draw, retype, copy or describe the tab yourself.\n")


def anchors(draft: str) -> Dict[int, str]:
    """{tab number: the paragraph of `draft` (the tool agent's answer) that comes right before its marker}. A marker with nothing before it has no anchor. The first marker for a number wins. Pure."""
    text = str(draft or "")
    out: Dict[int, str] = {}
    for found in _MARKER.finditer(text):
        number = int(found.group(1))
        if number in out:
            continue
        before = _MARKER.sub("", text[:found.start()])
        before = re.sub(r"```.*?```", "", before, flags=re.S)
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", before) if p.strip()]
        if paragraphs:
            out[number] = paragraphs[-1][-400:]
    return out


_WORD = re.compile(r"[a-z0-9']{3,}")
MATCH_AT_LEAST = 0.4              # the share of the anchor's words a paragraph of the reply must hold to be where the tab goes


def _words(text: str) -> set:
    return set(_WORD.findall(str(text or "").lower()))


def _paragraph_ends(body: str) -> List[Tuple[str, int]]:
    """[(paragraph, offset where it ends)] for the paragraphs of `body` that are not inside a code fence."""
    out: List[Tuple[str, int]] = []
    position, inside = 0, False
    for found in list(re.finditer(r"\n{2,}", body)) + [None]:
        end = found.start() if found else len(body)
        piece = body[position:end]
        fences = piece.count(FENCE)
        if not inside and fences % 2 == 0 and piece.strip() and FENCE not in piece:
            out.append((piece, end))
        if fences % 2:
            inside = not inside
        position = found.end() if found else len(body)
    return out


def _after_best_paragraph(body: str, anchor: str, block: str) -> Tuple[str, bool]:
    wanted = _words(anchor)
    if not wanted:
        return body, False
    best, best_end = 0.0, -1
    for paragraph, end in _paragraph_ends(body):
        score = len(wanted & _words(paragraph)) / len(wanted)
        if score >= best and score >= MATCH_AT_LEAST:
            best, best_end = score, end
    if best_end < 0:
        return body, False
    return f"{body[:best_end]}\n\n{fenced(block)}{body[best_end:]}", True


def without_markers(text: str) -> str:
    """The reply with its markers taken out (what memory and the next reading see: never the marker)."""
    return re.sub(r"\n{3,}", "\n\n", _MARKER.sub("", str(text or ""))).strip()


def place(text: str, blocks: Iterable[str]) -> Tuple[str, int, int, int]:
    """(the reply with every tab in it, tabs put at their marker, tabs added at the end, tabs the reply already held). Each tab appears once: a second marker for the same tab is removed."""
    body, at_marker, _anchored, appended, had = place_anchored(text, blocks, None)
    return body, at_marker, appended, had


def place_anchored(text: str, blocks: Iterable[str], where: "Dict[int, str] | None") -> Tuple[str, int, int, int, int]:
    """(the reply with every tab in it, tabs put at their marker, tabs put after the paragraph that matches where the tool agent had put the marker, tabs added at the end, tabs the reply already held).
    `where` is `anchors(the tool agent's answer)`; a tab the writer dropped the marker of goes after the paragraph of the reply that holds at least 40 percent of the anchor's words, else at the end."""
    body = str(text or "")
    found = list(blocks)
    used: set = set()
    at_marker = 0

    def swap(match: "re.Match[str]") -> str:
        nonlocal at_marker
        index = int(match.group(1)) - 1
        if not 0 <= index < len(found) or index in used:
            return ""
        used.add(index)
        at_marker += 1
        return f"\n\n{fenced(found[index])}\n\n"

    body = _MARKER.sub(swap, body)
    had = anchored = 0
    added: List[Tuple[int, str]] = []
    for index, block in reversed(list(enumerate(found))):          # last tab first: each goes in right after its paragraph, so tabs that share one end up in their own order
        if index in used:
            continue
        rows = _rows(block)
        if rows and all(row in body for row in rows):
            had += 1
            continue
        if where and where.get(index + 1):
            body, put = _after_best_paragraph(body, where[index + 1], block)
            if put:
                anchored += 1
                continue
        added.append((index, fenced(block)))
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    if added:
        tail = [text for _, text in sorted(added)]
        body = f"{body}\n\n" + "\n\n".join(tail) if body else "\n\n".join(tail)
    return body, at_marker, anchored, len(added), had
