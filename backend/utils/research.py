"""Research mode: a turn the person marked "Research" (one message at a time).

Sonic writes down what a result must satisfy (research_plan), then records one row per finding (research_record): the item, its value, the page it came from and a short quote copied
from that page. CODE decides whether a row is "checked": only when the page was really opened this turn (read_url, find_tabs) AND the quote is in what came back AND the value is in the quote.
A row that was only seen in a search result, or whose quote is not in the page, is kept but marked "not confirmed". The table at the end of the reply is written here, from the rows, so a row cannot
look confirmed when it was not, and the reply says how many were.

Pure: no network, no clock, no logging of what was found (nothing here keeps text beyond the turn)."""
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

MAX_CRITERIA = 6
MAX_CRITERION_CHARS = 140
MAX_ROWS = 40
MAX_PAGES = 24
MAX_PAGE_CHARS = 60_000
MAX_ITEM_CHARS = 120
MAX_VALUE_CHARS = 200
MAX_QUOTE_CHARS = 300
MIN_QUOTE_CHARS = 4

CHECKED = "RECORDED (checked)"
NOT_CHECKED = "RECORDED (not confirmed)"

_SPACE = re.compile(r"\s+")
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
_OTHER_SCHEME = re.compile(r"^[a-z][a-z0-9+.\-]*:(?!\d)", re.IGNORECASE)         # a scheme with no "//" (a host with a port, "example.com:8080", has digits after its colon)
_HOST = re.compile(r"[a-z0-9.-]+")
_HEADER_URL = re.compile(r"^URL:\s*(\S+)", re.MULTILINE)


def normalize_url(url: Any) -> str:
    """A page's address as one comparable string: no scheme, no www., no fragment, no trailing slash. "" for anything that is not an http(s) address."""
    text = str(url or "").strip()
    if not text:
        return ""
    if "://" not in text:
        if _OTHER_SCHEME.match(text):          # "javascript:..." or "mailto:..." is not a bare host
            return ""
        text = "https://" + text
    try:
        parts = urlsplit(text)
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return ""
    host = parts.hostname.lower()
    if "." not in host or not _HOST.fullmatch(host):          # a real site has a dot and no spaces ("not a link" is not one)
        return ""
    if host.startswith("www."):
        host = host[4:]
    path = parts.path.rstrip("/")
    return host + path + (f"?{parts.query}" if parts.query else "")


def _flat(text: Any) -> str:
    return _SPACE.sub(" ", str(text or "")).strip().lower()


def _numbers(text: str) -> set:
    return {match.replace(",", "") for match in _NUMBER.findall(text)}


def value_in_quote(value: str, quote: str) -> bool:
    """Whether the value is what the quote says: the value's words are inside the quote, or (for a value with numbers in it, such as "$479" or "9070 XT, 16 GB") every number in the value is in the quote."""
    wanted, said = _flat(value), _flat(quote)
    if not wanted:
        return False
    if wanted in said:
        return True
    numbers = _numbers(wanted)
    return bool(numbers) and numbers <= _numbers(said)


class ResearchLog:
    """One research turn's notes: what a result must satisfy, the pages opened, and the rows."""

    def __init__(self) -> None:
        self.criteria: List[str] = []
        self.items_wanted: Optional[int] = None
        self.rows: List[Dict[str, Any]] = []
        self._pages: Dict[str, str] = {}
        self.plans = 0

    # ---- what the turn opened

    def observe(self, url: Any, text: Any) -> None:
        """A page was read this turn (read_url or find_tabs): keep its words (bounded) so a quote can be held to them. Also files it under the address it ended at, when the result says."""
        body = str(text or "")
        if not body or body.lstrip().startswith("ERROR"):
            return
        keys = {normalize_url(url)}
        header = _HEADER_URL.search(body[:600])
        if header:
            keys.add(normalize_url(header.group(1)))
        keys.discard("")
        for key in keys:
            if key not in self._pages and len(self._pages) >= MAX_PAGES:
                continue
            self._pages[key] = (self._pages.get(key, "") + "\n" + body)[:MAX_PAGE_CHARS]

    def opened(self, url: Any) -> bool:
        return normalize_url(url) in self._pages

    # ---- the tools

    def plan(self, criteria: Any, items_wanted: Any = None) -> str:
        """research_plan: what a result must satisfy. A second call replaces the first (the question may have narrowed), up to three times."""
        if not isinstance(criteria, list):
            return "ERROR: criteria must be a list of short sentences, each saying one thing a result must satisfy."
        cleaned = [_SPACE.sub(" ", str(item)).strip()[:MAX_CRITERION_CHARS] for item in criteria if str(item or "").strip()]
        if not cleaned:
            return "ERROR: give at least one thing a result must satisfy (for example: \"a free tab in Drop D\", \"under $500\", \"in stock\")."
        if self.plans >= 3:
            return "ERROR: the plan was already changed three times. Carry on with it."
        self.plans += 1
        self.criteria = cleaned[:MAX_CRITERIA]
        try:
            wanted = int(items_wanted) if items_wanted is not None else None
        except (TypeError, ValueError):
            wanted = None
        self.items_wanted = wanted if wanted and 1 <= wanted <= MAX_ROWS else None
        goal = f" You need {self.items_wanted} confirmed row(s)." if self.items_wanted else ""
        return ("PLAN SAVED. Each result must satisfy: " + "; ".join(self.criteria) + "." + goal
                + " Search, open the best pages with read_url (with `find` for a long page), and record each finding with research_record: a quote copied from the page you opened.")

    def record(self, args: Dict[str, Any]) -> str:
        """research_record: one finding. Returns CHECKED or NOT_CHECKED (with the reason), or an ERROR for a row that cannot be kept."""
        item = _SPACE.sub(" ", str(args.get("item") or "")).strip()
        value = _SPACE.sub(" ", str(args.get("value") or "")).strip()
        quote = _SPACE.sub(" ", str(args.get("quote") or "")).strip()
        source = str(args.get("source") or "").strip()
        if not item or not value:
            return "ERROR: a row needs an item (what it is) and a value (what you found)."
        if len(quote) > MAX_QUOTE_CHARS:
            return f"ERROR: the quote is too long; copy only the short piece of the page that states the value ({MAX_QUOTE_CHARS} characters at most)."
        key = normalize_url(source)
        if not key:
            return "ERROR: source must be the http(s) address of the page the value came from."
        earlier = next((row for row in self.rows if row["item"].lower() == item.lower() and row["key"] == key), None)
        if earlier is not None and earlier["checked"]:
            return "ERROR: that item is already recorded, and confirmed, from that page."
        if earlier is None and len(self.rows) >= MAX_ROWS:
            return f"ERROR: {MAX_ROWS} rows are already recorded. Stop and answer."
        item, value = item[:MAX_ITEM_CHARS], value[:MAX_VALUE_CHARS]
        if key not in self._pages:
            reason = "that page was not opened this turn (a search result alone does not count): open it with read_url, then record it again"
            checked = False
        elif len(quote) < MIN_QUOTE_CHARS:
            reason = "no quote was given: copy the short piece of the page that states the value"
            checked = False
        elif _flat(quote) not in _flat(self._pages[key]):
            reason = "the quote is not in the page as it was read: copy it exactly"
            checked = False
        elif not value_in_quote(value, quote):
            reason = "the value is not in the quote you gave"
            checked = False
        else:
            reason, checked = "", True
        new_row = {"item": item, "value": value, "source": source, "key": key, "checked": checked}
        if earlier is not None:
            self.rows[self.rows.index(earlier)] = new_row            # a row that was not confirmed is recorded again once the page is open: it replaces itself, it is not a second row
        else:
            self.rows.append(new_row)
        return CHECKED if checked else f"{NOT_CHECKED}: {reason}."

    # ---- the end of the turn

    def counts(self) -> Dict[str, int]:
        """Whole numbers only, for the day's tally (backend/utils/self_counters.RESEARCH_KEYS)."""
        checked = sum(1 for row in self.rows if row["checked"])
        counts = {"research_turns": 1, "research_rows_checked": checked, "research_rows_unconfirmed": len(self.rows) - checked,
                  "research_pages_opened": len(self._pages)}
        if self.criteria:
            counts["research_planned"] = 1
        if not self.rows:
            counts["research_no_rows"] = 1
        return {key: value for key, value in counts.items() if value}

    def table(self) -> str:
        """The part of the reply the code writes: what was looked for, the rows with their source and whether each was confirmed, and how many were. Never empty on a research turn."""
        checked = [row for row in self.rows if row["checked"]]
        lines: List[str] = ["", "---", "**Research table**"]
        if self.criteria:
            lines.append("Looking for: " + "; ".join(self.criteria) + ".")
        if not self.rows:
            lines.append("Nothing was recorded: no value was found in a page I opened this turn.")
            return "\n".join(lines)
        lines += ["", "| Item | Value | Source | Confirmed |", "|---|---|---|---|"]
        for row in sorted(self.rows, key=lambda r: not r["checked"]):
            lines.append(f"| {_cell(row['item'])} | {_cell(row['value'])} | {_source_link(row['source'])} | {'yes' if row['checked'] else 'not confirmed'} |")
        lines.append("")
        summary = (f"{len(checked)} of {len(self.rows)} rows are confirmed: the value is quoted from a page opened in this turn. "
                   "Confirmed means the page says it, not that the result meets what you asked for: check each row against what you wanted.")
        if len(checked) < len(self.rows):
            summary += " The rest were not found in the page they point to, or the page was not opened; treat them as leads."
        if self.items_wanted and len(checked) < self.items_wanted:
            summary += f" You asked for {self.items_wanted}; {len(checked)} could be confirmed."
        lines.append(summary)
        return "\n".join(lines)


def _cell(text: str) -> str:
    return text.replace("|", "/").replace("\n", " ")


def _source_link(source: str) -> str:
    try:
        host = (urlsplit(source).hostname or source).removeprefix("www.")
    except ValueError:
        return "(bad link)"
    return f"[{_cell(host)}]({source})" if source.startswith(("http://", "https://")) and ")" not in source and " " not in source else _cell(host)


RESEARCH_PROMPT = """

- RESEARCH MODE is on for this message. Work in this order. (1) Call research_plan once, first: the things a result must satisfy, as short checkable sentences taken from the request (for example "free, in Drop D tuning", "under $600", "16 GB or more"), and how many results were asked for, if a number was. (2) Search, then OPEN the best pages with read_url (use `find` to search a long page) or find_tabs; a search snippet is only a lead. (3) For each finding call research_record with the item, the value, the page's address as source, and a SHORT quote copied exactly from the page you opened that states the value. The system marks a row confirmed only when that quote is in the page you opened; one that was not is shown as not confirmed, so open the page first. Record rows as you go, several in one step. (4) Stop when the plan is met, when more searching stops turning up new rows, or when your steps run low. Do not write the table in your answer: the system adds it. In your answer say what you found in plain words, which results are solid, what you could not confirm and why, and what you would check next. Never present a not-confirmed row as a fact. Name in your answer only results you recorded, and leave out any whose value fails a criterion (a price of $700 is not under $700): say it was left out and why. Prefer a page that is the seller's or the source itself over a roundup; if a criterion such as "in stock" or "current price" could not be checked on a page you opened, say so."""
