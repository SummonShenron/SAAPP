"""Reading a robots.txt file (RFC 9309): which paths a site asks automated visitors not to read. Pure; fetching it is backend/services/url_reader.py's job.

Python's urllib.robotparser is not used: it treats `*` and `$` as ordinary characters, so rules such as `Disallow: /*?print` were silently ignored.
"""
import re
from typing import List, Tuple

AGENT = "sonicassistant"      # the name in Sonic's User-Agent. A site's own group for it wins over the `*` group.
Rule = Tuple[bool, str]       # (allow, path pattern)


def parse(text: str, agent: str = AGENT) -> List[Rule]:
    """The rules that apply to `agent`: every group naming it, or else every `*` group."""
    groups: List[Tuple[List[str], List[Rule]]] = []
    names: List[str] = []
    rules: List[Rule] = []
    for line in str(text or "").splitlines():
        field, colon, value = line.split("#", 1)[0].partition(":")
        field, value = field.strip().lower(), value.strip()
        if not colon:
            continue
        if field == "user-agent":
            if rules:                       # a name after rules starts the next group
                groups.append((names, rules))
                names, rules = [], []
            names.append(value.lower())
        elif field in ("allow", "disallow") and names:
            if value:                       # an empty Disallow forbids nothing
                rules.append((field == "allow", value))
            else:
                rules.append((True, ""))
    groups.append((names, rules))
    own = [rule for group_names, group_rules in groups if agent in group_names for rule in group_rules]
    named = any(agent in group_names for group_names, _ in groups)
    chosen = own if named else [rule for group_names, group_rules in groups if "*" in group_names for rule in group_rules]
    return [rule for rule in chosen if rule[1]]


def _matches(pattern: str, path: str) -> bool:
    end = pattern.endswith("$")
    pieces = (pattern[:-1] if end else pattern).split("*")
    return re.match(".*?".join(re.escape(piece) for piece in pieces) + ("$" if end else ""), path) is not None


def allowed(rules: List[Rule], path: str) -> bool:
    """The longest matching pattern decides; on a tie, allow. No match means allowed."""
    path = path or "/"
    if path == "/robots.txt":
        return True
    best = max(((len(pattern), allow) for allow, pattern in rules if _matches(pattern, path)), default=None)
    return True if best is None else best[1]
