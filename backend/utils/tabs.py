"""Guitar tabs on Ultimate Guitar (2026-12-08): the parts of `find_tabs` that need no network. What to search for, which results are the song asked about, which facts to take from a tab page,
how to rank the versions, and what Sonic is told.

The site has no API, and its terms let an AI assistant show a few facts and a link, never the tab or the lyrics. So this module takes a FIXED LIST of fields from a page (tuning, capo, key, difficulty,
rating, votes, the other versions) and has no way to return anything else: that is code, not an instruction to a model. The pages that may be visited follow the tab host's robots.txt.

The page's facts sit in a `js-store` data block, not in its visible text (the ordinary page reader gets nothing from these pages). The shapes here are the real ones, read 2026-12-08. It is not an
API: if the site changes it, `read_page` returns None and Sonic gives links only.
"""
import html
import json
import re
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

SITE = "ultimate-guitar.com"
HOST = "tabs.ultimate-guitar.com"
_ROBOTS_BLOCKED = ("/tab/print", "/tab/download", "/tab/track/", "/tab/applicature/")      # the tab host's robots.txt
KINDS = ("chords", "tab", "bass", "ukulele", "drums")
_GUITAR = ("chords", "tab")                  # what "tabs for X" means when no kind is named
_SLUG = re.compile(r"^(?P<song>.+?)-(?P<kind>chords|tabs|bass|ukulele|drums|drum-tabs)-(?P<id>\d+)$")      # official, pro, power and video pages are paid or interactive formats: never visited
_SLUG_KIND = {"chords": "chords", "tabs": "tab", "bass": "bass", "ukulele": "ukulele", "drums": "drums", "drum-tabs": "drums"}
_FILLER = frozenset({"the", "a", "an"})
SEARCH_RESULTS = 8
OPEN_REFUSAL = (
    "ERROR: Ultimate Guitar tab and search pages are not opened this way: the site only allows a few facts and a link. Use find_tabs for the tuning, capo, key and rating if you have it, "
    "and give them the link. Never write out the tab or the lyrics."
)
HEADER = "TAB LOOKUP (facts from Ultimate Guitar's listing; the tab itself was not read. Give the link. Do not write out or guess any notes, chords or lyrics.)"

# A request for a tab, in the person's own words. Deliberately narrow: "tabs" alone is a browser or a screen far more often than music.
_ASKS = re.compile(
    r"ultimate[\s-]?guitar|\b(?:guitar|bass|uke|ukulele|drum)\s+(?:tabs?|chords?)\b|\b(?:tabs?|chords)\s+(?:for|to|of)\s+(?!(?:the|a|an|my|each|this|that|these|every)\b)\w|\bchords?\s+(?:for|to)\s+(?:the\s+song|that\s+song|this\s+song)\b"
    r"|\bwhat\s+tuning\b|\bwhat(?:'s|s| is)\s+the\s+tuning\b|\bdrop\s?[dc]\b|\bin\s+drop\s+[a-g]#?\b|\bopen\s+[a-g]\s+tuning\b|\bdadgad\b|\bhalf[\s-]step\s+down\b",
    re.I,
)


def looks_like_tab_request(text: Any) -> bool:
    return bool(isinstance(text, str) and _ASKS.search(text))


def refusal_for(url: Any) -> Optional[str]:
    """Why `read_url` and the browser must not open this address, or None when they may. Tab and search pages only: the site's articles are ordinary pages."""
    text = str(url or "").strip()
    try:
        parts = urlsplit(text if "://" in text else f"https://{text}")
        host = (parts.hostname or "").lower().rstrip(".")
    except ValueError:
        return None
    if host == HOST or ((host == SITE or host.endswith("." + SITE)) and parts.path.lower().startswith(("/tab/", "/search.php"))):
        return OPEN_REFUSAL
    return None


def is_tab_page(url: Any) -> bool:
    """Whether this is a free tab page that may be visited: the tab host, a song's own page, nothing robots.txt blocks."""
    try:
        parts = urlsplit(str(url or ""))
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError:
        return False
    if parts.scheme != "https" or host != HOST or port not in (None, 443) or parts.username or parts.password:
        return False
    path = parts.path.lower()
    pieces = path.strip("/").split("/")
    return not path.startswith(_ROBOTS_BLOCKED) and len(pieces) == 3 and pieces[0] == "tab" and bool(_SLUG.match(pieces[2]))


def _words(text: Any) -> List[str]:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower().replace("'", "").replace("’", "")).split()


def _line(value: Any, limit: int = 80) -> str:
    """One short line of text from the site. Song and artist names are typed by its users, so they are shortened and kept to one line."""
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def parse_request(args: Any) -> Any:
    """{"song", "artist", "kind"} from the tool's arguments, or a sentence saying what is wrong."""
    args = args if isinstance(args, dict) else {}
    song = _line(args.get("song"), 100)
    if not _words(song):
        return "ERROR: find_tabs needs `song`: the song's title."
    kind = _line(args.get("type"), 20).lower() or None
    kind = {"tabs": "tab", "chord": "chords", "uke": "ukulele", "drum": "drums"}.get(kind, kind)
    if kind is not None and kind not in KINDS:
        return f"ERROR: find_tabs `type` must be one of: {', '.join(KINDS)}."
    return {"song": song, "artist": _line(args.get("artist"), 80), "kind": kind}


def search_query(request: Dict[str, Any]) -> str:
    return " ".join(part for part in (request["song"], request["artist"], request["kind"] or "chords tab") if part)


def candidates(results: Any, request: Dict[str, Any]) -> List[Dict[str, str]]:
    """The search results that are tab pages for the song asked about, closest title first (the search's own order otherwise): [{"url", "kind"}]. Strays (another song, an article) are dropped."""
    wanted = [w for w in _words(request["song"]) if w not in _FILLER] or _words(request["song"])
    artist = [w for w in _words(request["artist"]) if w not in _FILLER]
    found: List[tuple] = []
    seen = set()
    for index, row in enumerate(results if isinstance(results, list) else []):
        url = str(row.get("link") or "").split("?")[0].split("#")[0] if isinstance(row, dict) else ""
        if url in seen or not is_tab_page(url):
            continue
        seen.add(url)
        _, artist_slug, last = urlsplit(url).path.lower().strip("/").split("/")
        match = _SLUG.match(last)
        kind = _SLUG_KIND[match.group("kind")]
        title = _words(match.group("song").replace("-", " "))
        if kind != request["kind"] and not (request["kind"] is None and kind in _GUITAR):
            continue
        if any(word not in title for word in wanted) or any(word not in _words(artist_slug.replace("-", " ")) for word in artist):
            continue
        extra = len([w for w in title if w not in _FILLER and w not in wanted])
        found.append((extra, index, {"url": url, "kind": kind}))
    return [entry for _, _, entry in sorted(found, key=lambda item: item[:2])]


def _kind_of(type_name: Any) -> Optional[str]:
    name = _line(type_name, 30).lower()
    for word, kind in (("ukulele", "ukulele"), ("bass", "bass"), ("drum", "drums")):
        if word in name:
            return kind
    return {"chords": "chords", "tabs": "tab", "tab": "tab"}.get(name)


def _entry(raw: Dict[str, Any], url: str) -> Optional[Dict[str, Any]]:
    kind = _kind_of(raw.get("type"))
    if kind is None or not is_tab_page(url):
        return None
    rating, votes, version = raw.get("rating"), raw.get("votes"), raw.get("version")
    return {
        "url": url,
        "kind": kind,
        "version": version if type(version) is int and version > 0 else 1,
        "rating": float(rating) if isinstance(rating, (int, float)) and 0 <= rating <= 5 else 0.0,
        "votes": votes if type(votes) is int and votes >= 0 else 0,
    }


def read_page(page_html: Any, url: str) -> Optional[Dict[str, Any]]:
    """The facts from one tab page, or None when the page does not hold them in the shape expected. Only the fields named here are ever taken."""
    block = re.search(r'class="js-store"\s+data-content="([^"]*)"', page_html if isinstance(page_html, str) else "")
    if not block:
        return None
    try:
        data = json.loads(html.unescape(block.group(1)))["store"]["page"]["data"]
        tab = data["tab"]
        view = data.get("tab_view") or {}
        own = _entry(tab, url)
        if own is None:
            return None
        meta = view.get("meta") if isinstance(view.get("meta"), dict) else {}       # the site sends [] when there is none
        tuning = meta.get("tuning") if isinstance(meta.get("tuning"), dict) else {}
        notes = _line(tuning.get("value"), 30)
        capo = meta.get("capo")
        key = _line(tab.get("tonality_name") or meta.get("tonality"), 4)
        difficulty = _line(meta.get("difficulty"), 15)
        others = [_entry(v, str(v.get("tab_url") or "")) for v in view.get("versions") or [] if isinstance(v, dict)]
        return {
            **own,
            "song": _line(tab.get("song_name")),
            "artist": _line(tab.get("artist_name")),
            "tuning_name": _line(tuning.get("name"), 30),
            "tuning_notes": notes if re.fullmatch(r"[A-Ga-g#b ]{4,30}", notes) else "",
            "capo": capo if type(capo) is int and 0 < capo <= 24 else None,
            "key": key if re.fullmatch(r"[A-G][#b]?m?", key) else "",
            "difficulty": difficulty if re.fullmatch(r"[A-Za-z ]{3,15}", difficulty) else "",
            "versions": [v for v in others if v is not None],
        }
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def _score(entry: Dict[str, Any]) -> float:
    """The rating, pulled towards 4.0 when few people voted, so one 5-star vote does not beat thousands at 4.8."""
    return (entry["rating"] * entry["votes"] + 4.0 * 50) / (entry["votes"] + 50)


def rank(page: Dict[str, Any], kind: Optional[str]) -> List[Dict[str, Any]]:
    """Every version the page knows of that is the kind wanted, itself included, best first."""
    every = [{k: page[k] for k in ("url", "kind", "version", "rating", "votes")}] + page["versions"]
    unique = {entry["url"]: entry for entry in reversed(every)}
    return sorted((e for e in unique.values() if (e["kind"] == kind if kind else e["kind"] in _GUITAR)), key=_score, reverse=True)


def _rating(entry: Dict[str, Any]) -> str:
    return f"{entry['rating']:.1f} from {entry['votes']:,} votes" if entry["votes"] else "no votes yet"


def _section(shown: Dict[str, Any], ranked: List[Dict[str, Any]], others_shown: int) -> List[str]:
    tuning = shown["tuning_name"]
    if shown["tuning_notes"]:
        tuning = f"{tuning} ({shown['tuning_notes']})" if tuning else shown["tuning_notes"]
    lines = [
        f"{shown['song'] or 'This song'} by {shown['artist'] or 'unknown'} ({shown['kind']}, version {shown['version']})",
        f"Tuning: {tuning or 'not listed'}",
        f"Capo: {shown['capo'] if shown['capo'] else 'none listed'}",
        f"Key: {shown['key'] or 'not listed'}",
        *([f"Difficulty: {shown['difficulty']}"] if shown["difficulty"] else []),
        f"Rating: {_rating(shown)}",
        f"Link: {shown['url']}",
    ]
    others = [e for e in ranked if e["url"] != shown["url"]][:others_shown]
    if others:
        lines.append(f"Other {shown['kind']} versions (their tuning was not checked):")
        lines += [f"- {e['kind']} version {e['version']}: {_rating(e)} {e['url']}" for e in others]
    return lines


def answer(sections: List[tuple]) -> str:
    """What Sonic is given when facts could be read: one block for each (page, its ranked versions): the tab and the chords when neither was asked for, since their tunings often differ."""
    lines = [HEADER]
    for shown, ranked in sections:
        lines += ([""] if len(lines) > 1 else []) + _section(shown, ranked, 2 if len(sections) > 1 else 3)
    return "\n".join(lines)


def links_only(found: List[Dict[str, str]]) -> str:
    lines = ["TAB LOOKUP: these pages matched, but their details could not be read, so the tuning is NOT known. Give the links and say you could not read the tuning. Do not guess it."]
    return "\n".join(lines + [f"- {entry['kind']}: {entry['url']}" for entry in found[:4]])


NOTHING_FOUND = "TAB LOOKUP: the search found no free tab page for that song. Say so; check the title or artist with them if it may be misspelled."
