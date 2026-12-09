"""`read_url`'s `find` (2026-12-08): search a WHOLE web page for a word, and give back only the parts around it. Pure.

An ordinary read keeps the page's main text and only its start (the model is sent 6,000 characters), so a spec table, the lower half of a long guide, or facts a site keeps in a hidden data block
were never seen. This looks at all the page's text and its JSON data blocks, and returns short pieces, so a long page costs about the same as a short one.
"""
import html as html_lib
import json
import re
from typing import Any, List

MAX_TERMS = 5
_MAX_TERM_CHARS = 60
_BEFORE, _AFTER = 150, 300
_MAX_PASSAGES = 12
_TEXT_BUDGET = 3500
_MAX_DATA_HITS = 25
_DATA_VALUE_CHARS = 160
_DATA_BUDGET = 1800
_MAX_DATA_LINES = 20000

_DROP = re.compile(r"(?is)<(script|style|noscript|svg|template)\b[^>]*>.*?</\1\s*>|<!--.*?-->")
_JSON_SCRIPT = re.compile(r"(?is)<script\b(?=[^>]*(?:type=[\"']application/(?:ld\+)?json[\"']|id=[\"']__NEXT_DATA__[\"']))[^>]*>(.*?)</script\s*>")
_JSON_ATTRIBUTE = re.compile(r"\bdata-[a-z-]+=\"((?:\{|\[)&quot;[^\"]{20,})\"")      # a data block kept in an attribute, quotes escaped


def terms(find: Any) -> List[str]:
    """The phrases to look for, lower case: up to five, separated by commas or `|`."""
    if not isinstance(find, str):
        return []
    found = (" ".join(part.split()).lower()[:_MAX_TERM_CHARS] for part in re.split(r"[,|]", find))
    return list(dict.fromkeys(t for t in found if t))[:MAX_TERMS]


def page_text(page_html: str) -> str:
    """Every visible word of the page, one block to a line, table cells kept apart."""
    text = _DROP.sub(" ", page_html or "")
    text = re.sub(r"(?i)</\s*(td|th)\s*>", " | ", text)
    text = re.sub(r"(?i)<\s*br\s*/?\s*>|</\s*(p|div|h[1-6]|li|tr|table|section|article|dt|dd|pre)\s*>", "\n", text)
    text = html_lib.unescape(re.sub(r"<[^>]+>", " ", text))
    lines = (" ".join(line.split()).strip(" |") for line in text.split("\n"))
    return "\n".join(line for line in lines if line)


def _leaves(value: Any, path: str, lines: List[str], depth: int) -> None:
    if len(lines) >= _MAX_DATA_LINES or depth > 14:
        return
    if isinstance(value, dict):
        for key, inner in value.items():
            _leaves(inner, f"{path}.{key}" if path else str(key), lines, depth + 1)
    elif isinstance(value, list):
        for inner in value:
            _leaves(inner, path, lines, depth + 1)
    elif value is not None and value != "" and not isinstance(value, bool):
        lines.append(f"{path[-80:]}: {' '.join(str(value).split())}")


def data_lines(page_html: str) -> List[str]:
    """The page's JSON data blocks as "where.in.it: value" lines."""
    blocks = [m.group(1) for m in _JSON_SCRIPT.finditer(page_html or "")] + [html_lib.unescape(m.group(1)) for m in _JSON_ATTRIBUTE.finditer(page_html or "")]
    lines: List[str] = []
    for block in blocks:
        try:
            _leaves(json.loads(block.strip()), "", lines, 0)
        except ValueError:
            continue
    return lines


def passages(text: str, wanted: List[str]) -> List[str]:
    """The pieces of `text` around each match, overlapping ones joined, within a fixed total size."""
    low = text.lower()
    spans = []
    for term in wanted:
        start = 0
        for _ in range(_MAX_PASSAGES):
            at = low.find(term, start)
            if at < 0:
                break
            spans.append((max(0, at - _BEFORE), min(len(text), at + len(term) + _AFTER)))
            start = at + len(term) + _AFTER
    joined: List[List[int]] = []
    for begin, end in sorted(spans):
        if joined and begin <= joined[-1][1]:
            joined[-1][1] = max(joined[-1][1], end)
        else:
            joined.append([begin, end])
    out, used = [], 0
    for begin, end in joined[:_MAX_PASSAGES]:
        # Start and end on whole words (the match itself sits well inside the margins).
        space = re.search(r"\s", text[begin : begin + 40]) if begin else None
        begin += space.end() if space else 0
        if end < len(text):
            last = max(text.rfind(" ", end - 40, end), text.rfind(chr(10), end - 40, end))
            end = last if last > begin else end
        piece = text[begin:end][: _TEXT_BUDGET - used].strip()
        if not piece:
            break
        out.append(piece)
        used += len(piece)
    return out


def data_hits(lines: List[str], wanted: List[str]) -> List[str]:
    out, used, seen = [], 0, set()
    for line in lines:
        low = line.lower()
        at = next((low.find(t) for t in wanted if t in low), -1)
        if at < 0:
            continue
        name, _, value = line.partition(": ")
        if len(value) > _DATA_VALUE_CHARS:
            from_at = max(0, at - len(name) - 2 - 60)
            value = ("…" if from_at else "") + value[from_at : from_at + _DATA_VALUE_CHARS] + "…"
        entry = f"{name}: {value}"
        if entry in seen:
            continue
        if len(out) >= _MAX_DATA_HITS or used + len(entry) > _DATA_BUDGET:
            break
        seen.add(entry)
        out.append(entry)
        used += len(entry)
    return out


def report(wanted: List[str], text: str, data: List[str]) -> str:
    """What the model is told: the matching pieces, or plainly that there were none."""
    asked = ", ".join(f"'{t}'" for t in wanted)
    found, hits = passages(text, wanted), data_hits(data, wanted)
    if not found and not hits:
        return f"No match for {asked} anywhere in this page ({len(text):,} characters of text searched, and its data blocks). Try another word, or another page."
    parts = [f"Matches for {asked}, from {len(text):,} characters of this page:"]
    if found:
        parts.append("\n---\n".join(found))
    if hits:
        parts.append("From the page's data blocks (not shown on screen):\n" + "\n".join(hits))
    return "\n\n".join(parts)
