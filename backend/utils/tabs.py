"""Guitar tabs on Ultimate Guitar (2026-12-08): the parts of `find_tabs` that need no network. What to search for, which results are the song asked about, which facts to take from a tab page,
how to rank the versions, and what Sonic is told.

The site has no API, and its terms let an AI assistant show a few facts and a link, never the tab or the lyrics. So this module takes a FIXED LIST of fields from a page (tuning, capo, key, difficulty,
rating, votes, the other versions) and has no way to return anything else: that is code, not an instruction to a model. The pages that may be visited follow the tab host's robots.txt.

The page's facts sit in a `js-store` data block, not in its visible text (the ordinary page reader gets nothing from these pages). The shapes here are the real ones, read 2026-12-08. It is not an
API: if the site changes it, `read_page` returns None and Sonic gives links only.

Two additions (2026-12-09). Guitar Pro pages are read for the same fixed facts (and the song's length), but their tuning is only what the uploader TAGGED: the file itself can be in another tuning
(a real Guitar Pro page tagged "Standard" opened in the player as Drop A at 225 BPM). So the answer says "tagged", and for a Guitar Pro page the person asked for it tells Sonic to confirm in the
browser, one song at a time (`is_pro_page`, `MAX_PRO_PAGES_PER_TURN`). And "the songs in Drop A by this band" reads the band's one artist page once (`band_rows`) and answers with at most BAND_ROWS short
rows: song, tagged tuning, kinds of version, difficulty, rating, link. Nothing is kept, and no tab or lyric is on that page's list.
"""
import html
import json
import re
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

SITE = "ultimate-guitar.com"
HOST = "tabs.ultimate-guitar.com"
_ROBOTS_BLOCKED = ("/tab/print", "/tab/download", "/tab/track/", "/tab/applicature/")      # the tab host's robots.txt
KINDS = ("chords", "tab", "bass", "ukulele", "drums", "pro")
_GUITAR = ("chords", "tab")                  # what "tabs for X" means when no kind is named
_SLUG = re.compile(r"^(?P<song>.+?)-(?P<kind>chords|tabs|bass|ukulele|drums|drum-tabs|guitar-pro)-(?P<id>\d+)$")      # official, power and video pages are paid formats: never visited
_SLUG_KIND = {"chords": "chords", "tabs": "tab", "bass": "bass", "ukulele": "ukulele", "drums": "drums", "drum-tabs": "drums", "guitar-pro": "pro"}
_LISTED_SLUG = re.compile(r"^(?P<song>.+?)-(?P<kind>tabs|chords|guitar-pro|official)-(?P<id>\d+)$")      # what the band's list may link to (the official ones are listed, never opened)
_LISTED_KIND = {"tabs": "tab", "chords": "chords", "guitar-pro": "pro", "official": "official"}
_ARTIST_PATH = re.compile(r"^/artist/[a-z0-9_]+_\d+$")
ARTIST_HOST = "www.ultimate-guitar.com"
BAND_ROWS = 25               # the most rows one band answer holds
MAX_PRO_PAGES_PER_TURN = 2   # Guitar Pro pages the browser may open in one message: one song at a time, never a list
_FILLER = frozenset({"the", "a", "an"})
SEARCH_RESULTS = 8
OPEN_REFUSAL = (
    "ERROR: Ultimate Guitar tab and search pages are not opened this way: the site only allows a few facts and a link. Use find_tabs for the tuning, capo, key and rating if you have it, "
    "and give them the link. Never write out the tab or the lyrics."
)
PRO_PAGE_LIMIT = (
    f"ERROR: Guitar Pro pages are not opened this way more than {MAX_PRO_PAGES_PER_TURN} at a time: one song at a time, and only for the song they asked about. Give the links for the rest and say the "
    "tuning is only the uploader's tag."
)
HEADER = "TAB LOOKUP (facts from Ultimate Guitar's listing; the tab itself was not read. Give the link. Do not write out or guess any notes, chords or lyrics.)"

# A request for a tab, in the person's own words. Deliberately narrow: "tabs" alone is a browser or a screen far more often than music.
_ASKS = re.compile(
    r"ultimate[\s-]?guitar|\bguitar[\s-]?pro\b|\b(?:guitar|bass|uke|ukulele|drum)\s+(?:tabs?|chords?)\b|\b(?:tabs?|chords)\s+(?:for|to|of)\s+(?!(?:the|a|an|my|each|this|that|these|every)\b)\w|\bchords?\s+(?:for|to)\s+(?:the\s+song|that\s+song|this\s+song)\b"
    r"|\bwhat\s+tuning\b|\bwhat(?:'s|s| is)\s+the\s+tuning\b|\bdrop\s?[dc]\b|\bin\s+drop\s+[a-g]#?\b|\bopen\s+[a-g]\s+tuning\b|\bdadgad\b|\bhalf[\s-]step\s+down\b",
    re.I,
)


def looks_like_tab_request(text: Any) -> bool:
    return bool(isinstance(text, str) and _ASKS.search(text))


def refusal_for(url: Any, tool: str = "read_url") -> Optional[str]:
    """Why `read_url` and the browser must not open this address, or None when they may. Tab and search pages only: the site's articles are ordinary pages. The one exception: the browser may open a
    Guitar Pro tab page (`is_pro_page`), because its real tuning is only in the player."""
    text = str(url or "").strip()
    try:
        parts = urlsplit(text if "://" in text else f"https://{text}")
        host = (parts.hostname or "").lower().rstrip(".")
    except ValueError:
        return None
    if host == HOST or ((host == SITE or host.endswith("." + SITE)) and parts.path.lower().startswith(("/tab/", "/search.php"))):
        if tool == "browser_navigate" and is_pro_page(text if "://" in text else f"https://{text}"):
            return None
        return OPEN_REFUSAL
    return None


def is_pro_page(url: Any) -> bool:
    """Whether this is a Guitar Pro tab page on the tab host (the only tab page the browser may open, and only for the song the person asked about)."""
    if not is_tab_page(url):
        return False
    match = _SLUG.match(urlsplit(str(url)).path.strip("/").split("/")[-1].lower())
    return bool(match) and _SLUG_KIND[match.group("kind")] == "pro"


def is_artist_page(url: Any) -> bool:
    """Whether this is an artist's own page on the site's main host (what the band lookup reads: robots.txt allows it)."""
    try:
        parts = urlsplit(str(url or ""))
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError:
        return False
    return parts.scheme == "https" and host == ARTIST_HOST and port in (None, 443) and not (parts.username or parts.password) and not parts.query and bool(_ARTIST_PATH.match(parts.path.lower()))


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
    """{"song", "artist", "kind", "tuning"} from the tool's arguments, or a sentence saying what is wrong. With no song, an artist and a tuning ask for the band's songs in that tuning (`song` is "")."""
    args = args if isinstance(args, dict) else {}
    song = _line(args.get("song"), 100)
    artist, tuning = _line(args.get("artist"), 80), _line(args.get("tuning"), 30)
    if not _words(song):
        if not (_words(artist) and _words(tuning)):
            return "ERROR: find_tabs needs `song` (the song's title), or `artist` and `tuning` together to list a band's songs in one tuning."
        return {"song": "", "artist": artist, "kind": None, "tuning": tuning}
    kind = _line(args.get("type"), 20).lower() or None
    kind = {"tabs": "tab", "chord": "chords", "uke": "ukulele", "drum": "drums", "guitar pro": "pro", "guitar-pro": "pro", "gp": "pro", "guitarpro": "pro"}.get(kind, kind)
    if kind is not None and kind not in KINDS:
        return f"ERROR: find_tabs `type` must be one of: {', '.join(KINDS)}."
    return {"song": song, "artist": artist, "kind": kind, "tuning": ""}


def search_query(request: Dict[str, Any]) -> str:
    if not request["song"]:
        return f"{request['artist']} tab"
    return " ".join(part for part in (request["song"], request["artist"], {"pro": "guitar pro", None: "chords tab"}.get(request["kind"], request["kind"])) if part)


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
        if kind != request["kind"] and not (request["kind"] is None and (kind in _GUITAR or kind == "pro")):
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
    return {"chords": "chords", "tabs": "tab", "tab": "tab", "pro": "pro", "guitar pro": "pro"}.get(name)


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
        seconds = meta.get("duration")
        artist_page = str(tab.get("artist_url") or "").split("#")[0].split("?")[0]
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
            "length": f"{seconds // 60}:{seconds % 60:02d}" if type(seconds) is int and 10 <= seconds <= 3600 else "",
            "artist_page": artist_page if is_artist_page(artist_page) else "",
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


PRO_CONFIRM = (
    "This is a Guitar Pro file: the tuning above is only what the uploader TAGGED, and the file can be in another tuning. Because they asked for this Guitar Pro tab, confirm it: open the link with "
    "browser_navigate, then read the 'Tuning:' line and the tempo with browser_read_text (or browser_screenshot if the text does not show them). Look at this one song only, never click through to "
    "others, and never write out any notes. If the page will not open or asks you to prove you are human, stop and say the tuning is only the uploader's tag."
)


def _section(shown: Dict[str, Any], ranked: List[Dict[str, Any]], others_shown: int) -> List[str]:
    tuning = shown["tuning_name"]
    if shown["tuning_notes"]:
        tuning = f"{tuning} ({shown['tuning_notes']})" if tuning else shown["tuning_notes"]
    pro = shown["kind"] == "pro"
    lines = [
        f"{shown['song'] or 'This song'} by {shown['artist'] or 'unknown'} ({'guitar pro' if pro else shown['kind']}, version {shown['version']})",
        f"Tuning{' (as tagged by the uploader)' if pro else ''}: {tuning or 'not listed'}",
        f"Capo: {shown['capo'] if shown['capo'] else 'none listed'}",
        f"Key: {shown['key'] or 'not listed'}",
        *([f"Difficulty: {shown['difficulty']}"] if shown["difficulty"] else []),
        *([f"Length: {shown['length']}"] if shown.get("length") else []),
        f"Rating: {_rating(shown)}",
        f"Link: {shown['url']}",
        *([PRO_CONFIRM] if pro else []),
    ]
    others = [e for e in ranked if e["url"] != shown["url"]][:others_shown]
    if others:
        lines.append(f"Other {shown['kind']} versions (their tuning was not checked):")
        lines += [f"- {e['kind']} version {e['version']}: {_rating(e)} {e['url']}" for e in others]
    return lines


def answer(sections: List[tuple], pro_links: Optional[List[Dict[str, str]]] = None) -> str:
    """What Sonic is given when facts could be read: one block for each (page, its ranked versions): the tab and the chords when neither was asked for, since their tunings often differ. Guitar Pro
    versions that were found but not read come last, as links: their tuning is not known."""
    lines = [HEADER]
    for shown, ranked in sections:
        lines += ([""] if len(lines) > 1 else []) + _section(shown, ranked, 2 if len(sections) > 1 else 3)
    if pro_links:
        lines += ["", "Guitar Pro versions also exist (not read: a Guitar Pro file's real tuning can differ from its tag, so ask for the Guitar Pro one by name if they want it checked):"]
        lines += [f"- {entry['url']}" for entry in pro_links[:2]]
    return "\n".join(lines)


def links_only(found: List[Dict[str, str]]) -> str:
    lines = ["TAB LOOKUP: these pages matched, but their details could not be read, so the tuning is NOT known. Give the links and say you could not read the tuning. Do not guess it."]
    return "\n".join(lines + [f"- {entry['kind']}: {entry['url']}" for entry in found[:4]])


def _norm_tuning(text: Any) -> str:
    """A tuning name as one comparable string: "Drop-A", "drop a" and "DROP A tuning" are the same."""
    name = " ".join(re.sub(r"[^a-z0-9#]+", " ", str(text or "").lower().replace("\u266f", "#").replace("tuning", "")).split())
    return re.sub(r"^drop(?=[a-g]#?$)", "drop ", name)


def _walk(node: Any, budget: List[int]):
    """Every dict inside the page's data, within a size limit."""
    budget[0] -= 1
    if budget[0] < 0:
        return
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _walk(value, budget)
    elif isinstance(node, list):
        for value in node:
            yield from _walk(value, budget)


def band_rows(page_html: Any, tuning: str, artist_url: str = "") -> Optional[Dict[str, Any]]:
    """The artist page's listing as {"artist", "total", "songs": [...best first], "tunings": {tag: songs}}, or None when it is not in the expected shape. One row for each song, the best-scored version
    tagged with the tuning asked for. Only these fields are taken: the song, the tag, the kinds of version, the difficulty, the rating and the link. With the artist's page address, only tabs by that
    artist are taken (a page also lists other people's)."""
    block = re.search(r'class="js-store"\s+data-content="([^"]*)"', page_html if isinstance(page_html, str) else "")
    if not block:
        return None
    try:
        data = json.loads(html.unescape(block.group(1)))["store"]["page"]["data"]
        artist_block = data.get("artist") if isinstance(data.get("artist"), dict) else {}
        name = _line(artist_block.get("name") or artist_block.get("artist_name"), 80)
        wanted = _norm_tuning(tuning)
        owner = _words(urlsplit(artist_url).path.strip("/").split("/")[-1].rsplit("_", 1)[0].replace("_", " ")) if artist_url else []
        shown_tag: Dict[str, str] = {}
        tuning_songs: Dict[str, set] = {}
        songs: Dict[str, Dict[str, Any]] = {}
        seen = set()
        for raw in _walk(data, [200000]):
            url = str(raw.get("tab_url") or "").split("#")[0].split("?")[0]
            tag = _line(raw.get("tuning"), 30)
            title = _line(raw.get("song_name"), 80)
            if not (url and tag and title) or url in seen or not re.fullmatch(r"[A-Za-z0-9#\u266f\u266d /().+'-]{2,30}", tag):
                continue
            try:
                parts = urlsplit(url)
            except ValueError:
                continue
            pieces = parts.path.lower().strip("/").split("/")
            if parts.scheme != "https" or parts.hostname != HOST or len(pieces) != 3 or pieces[0] != "tab" or pieces[2].startswith(("print", "download")):
                continue
            if owner and _words(pieces[1].replace("-", " ")) != owner:
                continue
            match = _LISTED_SLUG.match(pieces[2])
            if not match:
                continue
            seen.add(url)
            if not name:
                name = _line(raw.get("artist_name"), 80)
            key = " ".join(_words(title))
            tuning_songs.setdefault(_norm_tuning(tag), set()).add(key)
            shown_tag.setdefault(_norm_tuning(tag), tag)
            if _norm_tuning(tag) != wanted:
                continue
            rating, votes = raw.get("rating"), raw.get("votes")
            difficulty = _line(raw.get("difficulty"), 15)
            entry = {
                "url": url,
                "kind": _LISTED_KIND[match.group("kind")],
                "rating": float(rating) if isinstance(rating, (int, float)) and 0 <= rating <= 5 else 0.0,
                "votes": votes if type(votes) is int and votes >= 0 else 0,
                "difficulty": difficulty if re.fullmatch(r"[A-Za-z ]{3,15}", difficulty) else "",
                "tag": tag,
            }
            row = songs.setdefault(key, {"song": title, "versions": []})
            row["versions"].append(entry)
        rows = []
        for row in songs.values():
            best = max(row["versions"], key=_score)
            order = {"tab": 0, "chords": 1, "pro": 2, "official": 3}
            rows.append({"song": row["song"], "tag": best["tag"], "kinds": sorted({v["kind"] for v in row["versions"]}, key=order.get), "difficulty": best["difficulty"],
                         "rating": best["rating"], "votes": best["votes"], "url": best["url"]})
        rows.sort(key=lambda r: (-_score(r), r["song"].lower()))
        if not tuning_songs:
            return None
        return {"artist": name, "total": len(rows), "songs": rows, "tunings": {shown_tag[norm]: len(found) for norm, found in sorted(tuning_songs.items(), key=lambda item: -len(item[1]))}}
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


BAND_HEADER = (
    "BAND LOOKUP (the artist's list on Ultimate Guitar, read once for this question. The tuning shown is what each UPLOADER tagged, so say 'listed as': a Guitar Pro or official file can be in "
    "another tuning than its tag. Show the rows as a short list with the links. Do not write out or guess any notes, chords or lyrics, and do not repeat this lookup for other bands in one answer.)"
)


def band_answer(info: Dict[str, Any], tuning: str) -> str:
    """What Sonic is given for a band's songs in one tuning: at most BAND_ROWS rows, and a count of the rest."""
    who = info["artist"] or "This artist"
    if not info["songs"]:
        listed = ", ".join(f"{tag} ({count})" for tag, count in list(info["tunings"].items())[:6])
        return f"{BAND_HEADER}\n{who}: no songs are listed as {tuning}. Tunings listed for this artist (songs each): {listed}. Say so, and offer one of those if one is close."
    shown = info["songs"][:BAND_ROWS]
    lines = [BAND_HEADER, f"{who}: {info['total']} song{'s' if info['total'] != 1 else ''} listed as {info['songs'][0]['tag']}."]
    for row in shown:
        rating = f"{row['rating']:.1f} from {row['votes']:,} votes" if row["votes"] else "no votes yet"
        lines.append(f"- {row['song']} | {', '.join(row['kinds'])} | {row['difficulty'] or 'difficulty not listed'} | {rating} | {row['url']}")
    if info["total"] > len(shown):
        lines.append(f"({info['total'] - len(shown)} more are listed and not shown here. Say so; they can name a song to look it up on its own.)")
    return "\n".join(lines)


def artist_candidates(results: Any, artist: str) -> List[str]:
    """Where the artist's page may be found, best first: the artist page itself when the search returned it, then tab pages by that artist (a tab page names its artist's page)."""
    wanted = [w for w in _words(artist) if w not in _FILLER]
    pages, tab_pages = [], []
    for row in results if isinstance(results, list) else []:
        url = str(row.get("link") or "").split("?")[0].split("#")[0] if isinstance(row, dict) else ""
        if is_artist_page(url):
            slug = urlsplit(url).path.lower().strip("/").split("/")[-1].rsplit("_", 1)[0]
            if all(word in _words(slug.replace("_", " ")) for word in wanted) and url not in pages:
                pages.append(url)
        elif is_tab_page(url):
            slug = urlsplit(url).path.lower().strip("/").split("/")[1]
            if all(word in _words(slug.replace("-", " ")) for word in wanted) and url not in tab_pages:
                tab_pages.append(url)
    return pages + tab_pages


NOTHING_FOUND = "TAB LOOKUP: the search found no free tab page for that song. Say so; check the title or artist with them if it may be misspelled."
