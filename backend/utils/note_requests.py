"""Reading, in code and with no model call, whether a message asks about the person's own notes (memory.md in Sonic's folder, backend/utils/sonic_folder.py).

Two uses (backend/services/agent_workflow.py build_agent_plan): such a message goes to the tool agent, which has the note tools; and a message that only POINTS at something ("can you make a
note of that?") saves no memory fact. The memory save reads that one message, so on 2026-11-30 it kept a "preference" about asking for a note, with nothing of what was noted.

Deliberately narrow. Notes that belong somewhere else are left alone: the project's own files (a note in the README, a code comment, `.sonic/notes.md`), release notes, Office Hours'
progress and meeting notes, and a Google Doc. Their own `memory.md` (or `.sonic/memory.md`) is theirs by name, so naming it counts. Pure.
"""
import re

MAX_CHARS = 1500          # a longer message is a paste or a task that happens to mention notes

_ELSEWHERE_RE = re.compile(
    r"\b(?:progress|release|patch|meeting|foot|field)[\s-]*notes?\b|\boffice\s+hours\b|\bnotes?\.md\b|\.sonic\b|\bgoogle\s+docs?\b|\b(?:doc|document|spreadsheet|calendar|event|email)\b"
    r"|\b(?:readme|changelog|docstring|comments?|component|function|codebase|repo(?:sitory)?|commit|pull\s+request|button|tooltip)\b|\b[\w/\\-]+\.(?:py|ts|tsx|js|jsx|css|json|md|html|yml|yaml)\b",
    re.IGNORECASE,
)
_SAVE_RE = re.compile(
    r"\b(?:make|take|save|keep|add|create|start|write)\s+(?:me\s+)?(?:a|another)\s+(?:quick\s+|short\s+|little\s+)?note\b"
    r"|\b(?:make|take)\s+(?:a\s+)?notes?\s+of\b"
    r"|\b(?:note|jot|write)\s+(?:that|this|it|these|those)\s+(?:all\s+)?down\b"
    r"|(?<!did i )(?<!did we )\bjot\s+down\b"
    r"|\b(?:save|put|add|keep|stick|record|append)\s+(?:that|this|it|these|those)\b[^.?!\n]{0,30}?\b(?:as\s+a\s+note|(?:in|into|to|under)\s+(?:my|the|your)\s+(?:\w+\s+){0,3}?notes?)\b"
    r"|\b(?:add|append|put)\b[^.?!\n]{0,60}?\b(?:to|in|into)\s+(?:my|your)\s+(?:\w+\s+){0,3}?notes?\b",
    re.IGNORECASE,
)
_READ_RE = re.compile(
    r"\b(?:show|read|find|check|search|open|list|pull\s+up|look\s+(?:in|at|through))\b[^.?!\n]{0,40}?\b(?:my|your)\s+(?:\w+\s+){0,3}?notes?\b"
    r"|\bwhat(?:'?s|\s+is|\s+was|\s+are|\s+do\s+i\s+have)?\b[^.?!\n]{0,40}?\b(?:in|on)\s+(?:my|your)\s+(?:\w+\s+){0,3}?notes?\b"
    r"|\bwhat\s+did\s+(?:i|we)\s+(?:note|jot)(?:\s+down)?\s+(?:about|on|for)\b"      # without "about", "what did I note this week?" is a question about progress notes
    r"|\bmy\s+(?:\w+\s+){0,2}?note\s+(?:about|on|for)\b|\bdo\s+i\s+have\s+(?:a\s+|any\s+)?(?:\w+\s+){0,2}?notes?\b",
    re.IGNORECASE,
)
# Words that carry nothing to remember: what is left of a message once these are gone is what it says for itself.
_FILLER = frozenset(
    "a an the that thats this these those it its all one so and or but then too also just please pls plz can could would will you u me my your our we i im ill lets let us do did does for of on in into "
    "to as with about under down up note notes noted make take save keep add create start write jot put stick record append quick short little another new ok okay k yeah yep yes sure cool nice great good "
    "awesome perfect excellent solid fine sounds sound seems is was be really idea ideas plan point stuff thing things like love liked loved agree agreed definitely actually hey hi sonic thanks thank "
    "real now later future reference remember there here".split()
)


# Their memory file by name, read as "my notes" before the rules above are applied (which would otherwise take any *.md name for a project file).
_MEMORY_FILE_RE = re.compile(r"(?<![\w/\\.-])(?:(?:my|the|your)\s+)?(?:\.sonic[/\\])?memory\.md\b(?:\s+file\b)?|\b(?:my|your)\s+memory\s+file\b", re.IGNORECASE)


def _usable(message: str) -> str:
    text = str(message or "").strip()
    if not text or len(text) > MAX_CHARS:
        return ""
    text = _MEMORY_FILE_RE.sub("my notes", text)
    return "" if _ELSEWHERE_RE.search(text) else text


_MENTION_RE = re.compile(r"\bnotes?\b|\bmemory\.md\b|\bmemory file\b|\bjot\b|\b(?:write|note)\s+(?:that|this|it|these|those)\s+down\b", re.IGNORECASE)


def mentions_notes(message: str) -> bool:
    """Whether the message talks about notes at all. Wider than asks_about_notes on purpose: it decides whether a change to memory.md was theirs to ask for (the turn waits on the card) or Sonic's own idea
    (it does not)."""
    return bool(_MENTION_RE.search(str(message or "")))


def asks_to_save(message: str) -> bool:
    """Whether the message asks for something to be put in their notes."""
    text = _usable(message)
    return bool(text) and bool(_SAVE_RE.search(text))


def asks_about_notes(message: str) -> bool:
    """Whether the message asks for something to be saved in their notes, or asks what is in them."""
    text = _usable(message)
    return bool(text) and bool(_SAVE_RE.search(text) or _READ_RE.search(text))


def is_pointer_only(message: str) -> bool:
    """A request to note something that says nothing of its own ("that's a good idea, can you make a note of that?"): there is nothing in it to remember."""
    if not asks_to_save(message):
        return False
    words = re.findall(r"[a-z0-9]+", _MEMORY_FILE_RE.sub("my notes", str(message)).casefold().replace("'", "").replace("’", ""))
    return all(word in _FILLER for word in words)
