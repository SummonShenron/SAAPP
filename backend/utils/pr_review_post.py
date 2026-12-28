"""Turning a saved review of a pull request into ONE GitHub review (docs/pr-review-plan.md, Phase 3): the pure half. No network, no database, no clock.

GitHub takes a review as {commit_id, body, event, comments:[{path, line, side, body}]}. A comment can only sit on a line the pull request's diff shows (an added line or an unchanged line inside a changed
hunk), and ONE comment on any other line makes GitHub refuse the whole review. So each finding is sorted first: on a line the diff shows, it becomes a comment on that code; on any other line it goes into the
review's own text instead, never lost and never able to sink the rest.

The text of a finding is the reviewing model's own words about other people's code, already flattened and clipped when the review was made (pr_review.py). It is shown on the approval card exactly as it will be posted.
"""
import re
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from backend.utils.pr_review import WHY_CHARS, at_sentence

MAX_COMMENTS = 30                    # a review holds at most MAX_FINDINGS (12); this only bounds a hand-made record
MAX_BODY_CHARS = 8000                # far under GitHub's own limit; a longer text is cut
LABELS = {"blocking": "Blocking", "should_fix": "Should fix", "note": "Note"}
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


_MENTION = re.compile(r"(?<![\w`])@([A-Za-z0-9][A-Za-z0-9._/-]*)")


def _flat(text: Any, limit: int) -> str:
    return " ".join(_CTRL.sub(" ", str(text or "")).split())[:limit]


def quiet_mentions(text: str) -> str:
    """The model's words with every @name put in code ("@dataclass" becomes `@dataclass`), so GitHub does not mention, and email, whoever has that name. Pure."""
    return _MENTION.sub(lambda found: f"`@{found.group(1)}`", text)


def commentable_lines(patch: Any) -> Set[int]:
    """The line numbers (in the new version of the file) a review comment may be put on: every added line and every unchanged line shown inside a hunk. A removed line has no new number, and a line outside
    the hunks is not part of the diff at all."""
    lines: Set[int] = set()
    current: Optional[int] = None
    rows = str(patch or "").split("\n")
    if rows and rows[-1] == "":
        rows.pop()                  # the end of the text, not a blank line of the diff (a blank unchanged line is written " ")
    for raw in rows:
        hunk = _HUNK.match(raw)
        if hunk:
            current = int(hunk.group(1))
            continue
        if current is None or raw.startswith("\\"):          # before the first hunk, or "\ No newline at end of file"
            continue
        if raw.startswith("-"):
            continue
        lines.add(current)
        current += 1
    return lines


def comment_text(finding: Dict[str, Any]) -> str:
    """One finding as the text of a comment on its line: its weight and claim, how it fails, and the quoted code."""
    label = LABELS.get(str(finding.get("severity")), "Note")
    parts = [f"**{label}** - {quiet_mentions(at_sentence(finding.get('claim'), 400, keep_tail=True))}"]
    why = quiet_mentions(at_sentence(finding.get("why"), WHY_CHARS, keep_tail=True))
    if why:
        parts.append(f"How it fails: {why}")
    quote = _CTRL.sub(" ", str(finding.get("quote") or "")).strip()[:300].replace("```", "'''")
    if quote:
        parts.append(f"```\n{quote}\n```")
    return "\n\n".join(parts)


def one_line(finding: Dict[str, Any]) -> str:
    """A finding in one line, for the review's own text and for the card: where it is, its weight, what it says."""
    label = LABELS.get(str(finding.get("severity")), "Note")
    return f"{_flat(finding.get('file'), 120)}:{finding.get('line')} - {label}: {quiet_mentions(at_sentence(finding.get('claim'), 220))}"


def split_findings(findings: Iterable[Dict[str, Any]], lines_by_file: Dict[str, Set[int]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """(those that can be comments on the code, those that go in the review's text), each in the order given."""
    inline: List[Dict[str, Any]] = []
    loose: List[Dict[str, Any]] = []
    for finding in findings:
        line = finding.get("line")
        if isinstance(line, int) and not isinstance(line, bool) and line in lines_by_file.get(str(finding.get("file")), set()) and len(inline) < MAX_COMMENTS:
            inline.append(finding)
        else:
            loose.append(finding)
    return inline, loose


def review_body(number: Any, head: str, inline: List[Dict[str, Any]], loose: List[Dict[str, Any]], notes: Iterable[Any], everything_here: bool = False) -> str:
    """The review's own text. `everything_here`: every finding is written out in it (the fallback when GitHub would not take the comments on the code)."""
    total = len(inline) + len(loose)
    first = f"Review of pull request #{number} at commit {_flat(head, 12)} by Sonic, an AI assistant: {total} finding{'s' if total != 1 else ''}."
    how = ("Each claim comes from an AI reviewer reading the code; each quote was checked to be in the file near that line, but whether the claim is right is for a person to judge.")
    parts = [first, how]
    listed = inline + loose if everything_here else loose
    if inline and not everything_here:
        parts.append(f"{len(inline)} {'is' if len(inline) == 1 else 'are'} left as comments on the code.")
    if listed:
        heading = "Findings:" if everything_here else "Not on a changed line, so listed here:"
        parts.append(heading + "\n" + "\n".join(f"- {one_line(item)}" for item in listed))
    checked = [quiet_mentions(_flat(note, 240)) for note in list(notes)[:3] if _flat(note, 240)]
    if checked:
        parts.append("Not checked: " + "; ".join(checked))
    return "\n\n".join(parts)[:MAX_BODY_CHARS]


def review_comments(inline: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The `comments` of the GitHub review: each on its file and line, on the new side of the diff."""
    return [{"path": str(item["file"]), "line": int(item["line"]), "side": "RIGHT", "body": comment_text(item)} for item in inline]
