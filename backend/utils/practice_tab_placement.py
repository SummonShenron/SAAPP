"""Where a practice tab goes in the reply (2026-12-16). The tab is built, checked and drawn by code (backend/utils/practice_tabs.py); a writer model that retypes it can shift one column or drop a fret,
and the tab is the whole point. So the tool agent only writes a marker, [[tab 1]], on its own line where the tab belongs, and CODE puts the drawn tab there (in a code block, so the columns line up) after the
reply is composed, the same way code places a shape sentence or a claim note (app.py). A tab the writer left out is added at the end; one it pasted whole is left alone; a marker for a tab that does not
exist is removed. Pure; nothing is logged."""
import re
from typing import Iterable, List, Tuple

_MARKER = re.compile(r"[ \t]*\[\[\s*tab\s*(\d{1,2})\s*\]\][ \t]*", re.IGNORECASE)
FENCE = "```"


def marker(number: int) -> str:
    return f"[[tab {number}]]"


def fenced(block: str) -> str:
    return f"{FENCE}\n{block.rstrip()}\n{FENCE}"


def _rows(block: str) -> List[str]:
    """The drawn string lines of a block (the lines that start with a string letter and a bar): what a reply that pasted the tab itself would still contain, line for line."""
    return [line.rstrip() for line in block.split("\n") if re.match(r"^[A-Za-z#]\S?\s*\|", line)]


def without_markers(text: str) -> str:
    """The reply with its markers taken out (what memory and the next reading see: never the marker)."""
    return re.sub(r"\n{3,}", "\n\n", _MARKER.sub("", str(text or ""))).strip()


def place(text: str, blocks: Iterable[str]) -> Tuple[str, int, int, int]:
    """(the reply with every tab in it, tabs put at their marker, tabs added at the end, tabs the reply already held). Each tab appears once: a second marker for the same tab is removed."""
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
    had = 0
    added: List[str] = []
    for index, block in enumerate(found):
        if index in used:
            continue
        rows = _rows(block)
        if rows and all(row in body for row in rows):
            had += 1
            continue
        added.append(fenced(block))
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    if added:
        body = f"{body}\n\n" + "\n\n".join(added) if body else "\n\n".join(added)
    return body, at_marker, len(added), had
