"""A claim that a check passed is true only if a check ran and passed in THIS turn. Pure, no model call, nothing logged.

WHY. On 2026-10-30 Sonic told Jack "the changes pass `npx tsc -b` and the node test suite cleanly" when it had not run either, and the type-check failed. Telling the model not to (backend/utils/code_plan.py
EXECUTE_RULES) is a request; this is the check in code. Three parts:

- `claimed_kinds(text)`: which kinds of check a reply says passed (type-check, tests, lint, build). A sentence counts only when it names a kind and a passing word together and is not hedged, negated, a
  question or a plan ("should pass", "did not run", "want me to run the tests?").
- `evidence(attempts)`: which kinds really ran in the turn and how the LAST run of each ended, read from the tool results the runner and the sandbox produce ("LOCAL CHECK x PASSED", "LOCAL COMMAND `...`
  FINISHED with exit code 0"). A command line that joins several programs with && counts for each, because exit code 0 means none of them reported a problem.
- `unproven(text, status)` and `note_for(...)`: the claimed kinds with no passing run, and the one plain line that says so.

The loop sends the model back once to run the check (when it can) or reword; app.py appends the line to the composed reply when a claim is still unbacked. A check that was run and failed, with a reply that
says it passed, is the worst case, and reads the same here: the claim is not backed.
"""
import re
from typing import Any, Dict, Iterable, List, Set

from backend.utils import after_edit_check

KINDS = ("typecheck", "tests", "lint", "build")
LABEL = {"typecheck": "the type-check", "tests": "the tests", "lint": "the lint check", "build": "the build"}
_PLURAL = {"tests"}
PASSED, FAILED = "passed", "failed"

# What a reply calls each kind of check.
_REPLY_WORDS = {
    "typecheck": re.compile(r"\b(?:tsc|type[- ]?check(?:s|ing|ed)?|typecheck|mypy|pyright)\b", re.I),
    "tests": re.compile(r"\b(?:tests?|test suites?|pytest|unit tests?|specs?|vitest|jest)\b", re.I),
    "lint": re.compile(r"\b(?:lint(?:er|ing)?|eslint|ruff|flake8)\b", re.I),
    "build": re.compile(r"\b(?:builds?|compiles?|compilation)\b", re.I),
}
_PASSING = re.compile(r"\b(?:pass(?:es|ed|ing)?|green|clean(?:ly)?|succe(?:ed|eds|eded|ssful(?:ly)?|ss)|no (?:errors?|failures?|issues?)|without (?:errors?|failures?|issues?)|all good)\b", re.I)
# A sentence that is not a claim of something done: a plan, a hope, a condition, a question, a negation, or a report of failure.
_NOT_A_CLAIM = re.compile(
    r"\b(?:should|would|will|won'?t|might|may|could|can|hopefully|expect(?:ed|s)?|once|until|unless|whether|if|when|before|after|need(?:s)? to|want|wants|let me know|please|ready to|next|remaining|"
    r"run|confirm|verify|make|makes|making|check that|"
    r"still|haven'?t|have not|hasn'?t|did not|didn'?t|do not|don'?t|not|never|unable|couldn'?t|can'?t|cannot|wasn'?t|weren'?t|isn'?t|aren'?t|no tests?|fail(?:s|ed|ing|ure|ures)?|to make|so that)\b",
    re.I,
)
_FOLLOW_UP = re.compile(r"<<<FOLLOW_UP:.*?>>>", re.S)
_SENTENCES = re.compile(r"(?<=[.!?])\s+|\n+")

# What a command line or check name runs.
_RUN_WORDS = {
    "typecheck": re.compile(r"\b(?:tsc|mypy|pyright|type[- ]?check)\b", re.I),
    "tests": re.compile(r"\b(?:pytest|vitest|jest|unittest|node\s+--test|npm\s+(?:run\s+)?test|npx\s+(?:vitest|jest))\b", re.I),
    "lint": re.compile(r"\b(?:ruff|eslint|flake8|lint)\b", re.I),
    "build": re.compile(r"\b(?:vite\s+build|npm\s+run\s+build|cargo\s+build|go\s+build|make\s+build|webpack)\b", re.I),
}
_TESTS_BY_NAME = re.compile(r"(?:^|[-_ ])tests?(?:$|[-_ ])", re.I)          # a check NAMED "tests" or "backend-tests" (a command line that only mentions a tests folder is not a test run)
_TYPES_BY_NAME = re.compile(r"(?:^|[-_ ])types?(?:$|[-_ ])", re.I)          # the runner's own preset is called "types" (npx tsc -b): a run of it was read as no type check at all
_COMMAND_HEAD = re.compile(r"LOCAL COMMAND `([^`]*)` FINISHED with exit code (-?\d+)")
_CHECK_HEAD = re.compile(r"LOCAL CHECK (\S+) (PASSED|FAILED)\b")
_SANDBOX_TOOLS = ("run_sandbox_tests", "run_repo_tests")


def claimed_kinds(text: str) -> Set[str]:
    """The kinds of check the reply says passed. Pure."""
    found: Set[str] = set()
    for sentence in _SENTENCES.split(_FOLLOW_UP.sub(" ", str(text or ""))):
        sentence = sentence.strip()
        if len(sentence) < 8 or sentence.endswith("?") or _NOT_A_CLAIM.search(sentence) or not _PASSING.search(sentence):
            continue
        for kind, words in _REPLY_WORDS.items():
            if words.search(sentence):
                found.add(kind)
    return found


def _kinds_run(line: str) -> Set[str]:
    return {kind for kind, words in _RUN_WORDS.items() if words.search(line)}


def evidence(attempts: Iterable[Dict[str, Any]]) -> Dict[str, str]:
    """{kind: "passed" | "failed"} for the checks this turn ran, the last run of each kind winning. `attempts` are the loop's receipts: {"purpose": "Run <tool>", "observation": <result text>}. Pure."""
    status: Dict[str, str] = {}
    for attempt in after_edit_check.with_runs(attempts):
        tool = str(attempt.get("purpose") or "").removeprefix("Run ").strip()
        result = str(attempt.get("observation") or "")
        if result.startswith("ERROR"):
            continue
        if tool == "run_local_command":
            head = _COMMAND_HEAD.search(result)
            if head:
                for kind in _kinds_run(head.group(1)):
                    status[kind] = PASSED if int(head.group(2)) == 0 else FAILED
        elif tool == "run_local_check":
            head = _CHECK_HEAD.search(result)
            if head:
                by_name = ({"tests"} if _TESTS_BY_NAME.search(head.group(1)) else set()) | ({"typecheck"} if _TYPES_BY_NAME.search(head.group(1)) else set())
                for kind in _kinds_run(head.group(1)) | by_name:
                    status[kind] = PASSED if head.group(2) == "PASSED" else FAILED
        elif tool in _SANDBOX_TOOLS:
            status["tests"] = FAILED if re.search(r"\b(?:fail(?:ed|ures?)?|errors?)\b", result[:3000], re.I) else PASSED
    return status


def unproven(text: str, status: Dict[str, str]) -> List[str]:
    """The kinds the reply says passed that have no passing run in this turn, in a fixed order. Pure."""
    claimed = claimed_kinds(text)
    return [kind for kind in KINDS if kind in claimed and (status or {}).get(kind) != PASSED]


# A reply that says it CHANGED something when no edit was proposed this turn (2026-11-10, the Office Hours run: "I passed `covered` into build_meeting_context ... I also added unit tests", on a turn that had no edit tool and
# changed nothing). A pass claimed without a run is already held to the run (above); this is the same rule for the edit itself, said in code under the reply so no rewording can drop it.
_EDIT_CLAIM_RE = re.compile(
    r"\bI(?:'ve| have)?\s+(?:also |now |just |already |successfully )?(?:added|changed|updated|edited|wired|passed|created|written|wrote|fixed|implemented|modified|removed|renamed|moved|replaced|built|hooked|forwarded|applied)"
    r"(?!\s+(?:the |all |every |both )?(?:tests?|checks?|type ?check))\b",
    re.IGNORECASE,
)
NO_EDIT_NOTE = "_Nothing was changed in this turn: no edit was proposed or applied, so anything above described as added, changed or wired has not been done._"


def claims_edit(text: str) -> bool:
    """Whether a reply says, in the first person and past tense, that it changed something. Pure."""
    return bool(_EDIT_CLAIM_RE.search(str(text or "")[:4000]))


# What Sonic may truthfully say it wrote in its own folder (backend/utils/sonic_folder.py), when that tool worked this turn: a sentence about it is not a claim about their files.
_OWN_FOLDER_CLAIMS = (
    ("save_note", re.compile(r"\bnotes?\b|\bmemory\.md\b|\bmemory file\b", re.IGNORECASE)),
    ("scratch_file", re.compile(r"\b(?:scratch|script|throwaway)\b", re.IGNORECASE)),
)


def unbacked_edit_claim(text: str, tools: Dict[str, Dict[str, int]]) -> bool:
    """Whether a reply says it changed something that nothing in this turn did: no edit was proposed, and the sentence is not about its own note or scratch file that was written. Pure."""
    if edit_made(tools):
        return False
    mine = []
    for name, words in _OWN_FOLDER_CLAIMS:
        used = (tools or {}).get(name) or {}
        if int(used.get("calls", 0) or 0) - int(used.get("errors", 0) or 0) > 0:
            mine.append(words)
    if mine:
        text = " ".join(sentence for sentence in _SENTENCES.split(str(text or "")) if not any(words.search(sentence) for words in mine))
    return claims_edit(text)


def edit_made(tools: Dict[str, Dict[str, int]]) -> bool:
    """Whether this turn proposed at least one edit that did not come back as an error (`tools` is the turn's {name: {"calls", "errors"}}). Pure."""
    used = (tools or {}).get("propose_local_edits") or {}
    return int(used.get("calls", 0) or 0) - int(used.get("errors", 0) or 0) > 0


def note_for(kinds: Iterable[str], status: Dict[str, str]) -> str:
    """One plain line for the end of a reply, or "". Pure."""
    parts = [f"{LABEL[kind]} " + ("failed" if (status or {}).get(kind) == FAILED else ("were" if kind in _PLURAL else "was") + " not run") + " in this turn" for kind in KINDS if kind in set(kinds)]
    if not parts:
        return ""
    return "_Not checked: " + "; ".join(parts) + ". Treat what I said about " + ("it" if len(parts) == 1 else "them") + " as unverified._"


def send_back_notice(kinds: Iterable[str], can_run: bool) -> str:
    """What the model is told when its answer claims a pass that no run backs. Pure."""
    names = ", ".join(LABEL[kind] for kind in KINDS if kind in set(kinds))
    if can_run:
        return (f"CHECK YOUR CLAIM: your answer says {names} passed, but no passing run of it happened in this turn. Run it now with run_local_check or run_local_command, then answer from the result; "
                "or, if you cannot run it, say plainly that it was not run.")
    return f"CHECK YOUR CLAIM: your answer says {names} passed, but no run of it happened in this turn and none is possible here. Say plainly that it was not run."


# A reply that says NOTHING WAS WRITTEN on a turn where the person applied an edit (2026-11-27, the loader session: the edit to thinkingLogoMotion.ts was applied mid-turn, and the reply said "this reply didn't write any
# files. My tools only read and search, so I can't confirm the change is on disk"). The opposite of NO_EDIT_NOTE above, and the same idea: said by code after the reply is composed, so no rewording keeps it. The
# sentence is taken out (no model call), and only when an Apply was really reported in this turn (loop_rhythm's `applies`).
_WRITE_DENIAL_RE = re.compile(
    r"\b(?:this reply|this turn|i)\b[^.!?\n]{0,40}\b(?:didn'?t|did not|haven'?t|have not|hasn'?t|has not|can'?t|cannot|couldn'?t|could not|wasn'?t able to)\s+"
    r"(?:actually )?(?:write|written|change|changed|edit|edited|touch|touched|modify|modified)\s+(?:any |the )?(?:files?|anything)\b"
    r"|\bmy tools (?:can )?only (?:read|search|look)"
    r"|\b(?:needs?|requires?) (?:a |an )?(?:new|separate|another|actual) (?:request|write)\b",
    re.IGNORECASE,
)


# Said when the denials WERE the whole reply: taking them out would leave the person an empty message. True because this runs only on a turn where an Apply was reported.
APPLIED_LINE = "The edit you applied is in your files."


def drop_write_denials(text: str) -> "tuple[str, int]":
    """The reply without its sentences that deny writing files, and how many were dropped. Only for a turn where an edit was applied. A reply that was nothing but denials becomes APPLIED_LINE, never an
    empty message. Pure."""
    paragraphs = str(text or "").split("\n")
    dropped = 0
    kept_paragraphs = []
    for paragraph in paragraphs:
        sentences = re.split(r"(?<=[.!?])\s+", paragraph)
        kept = [sentence for sentence in sentences if not _WRITE_DENIAL_RE.search(sentence)]
        dropped += len(sentences) - len(kept)
        if kept or not paragraph.strip():
            kept_paragraphs.append(" ".join(kept) if len(kept) != len(sentences) else paragraph)
    cleaned = re.sub(r"\n{3,}", "\n\n", "\n".join(kept_paragraphs)).strip()
    return (cleaned or APPLIED_LINE if dropped else cleaned), dropped

# A reply that says Sonic cannot do, from here, what this very turn did (2026-12-27: a turn opened a pull request, watched it, reviewed it and posted the review, and the writer answered "I can't open a PR,
# watch it, or post a review from here"; the answer check sent it back and the rewrite said it again). The writer has no tools of its own and can take the tool agent's summary for someone else's report.
# Matched per tool, and only for an action that really happened this turn (own_action_happened): "I can't merge it" or "I can't run the tests" says nothing false after a pull request was opened.
_CANNOT = (r"\b(?:I|we|Sonic)(?:\s+(?:really|actually|still))?(?:\s+(?:can['’]?t|cannot)|(?:\s+(?:am|are|is)|['’]m|['’]re|['’]s)\s+(?:not\s+able|unable)\s+to|\s+(?:have|has)\s+no\s+way\s+(?:to|of)"
           r"|\s+(?:don|doesn)['’]?t\s+have\s+(?:the\s+(?:ability|tools?|access)|a\s+way)\s+to)\s+")
# The denied verb comes straight after "I can't", or later in the same list: "I can't open the PR or post the review".
_IN_LIST = r"(?:(?:(?!\bbut\b)[^.!?;\n]){0,80}?(?:,\s*(?:(?:or|and|nor)\s+)?|\s(?:or|and|nor)\s+))?"
_THE = r"(?:(?:a|an|the|that|this|your|my|its|any|either|GitHub)\s+){0,2}"
_PR = _THE + r"(?:pull\s+request|PR)s?\b"
_REVIEW = _THE + r"(?:(?:inline|code)\s+)?reviews?\b"
# What may follow for the sentence to be about the action itself: its end, the rest of a list, or where it was said. Anything else ("the PR's binary files", "review comments", "the PR as a draft") names a part
# or a condition, and that limit may be true.
# The ways a denial of the whole action still goes on: when, for whom, with what, or for this very work ("a PR for these changes", not "for changes you haven't pushed").
_AS_USUAL = (r"yet|either|at\s+the\s+moment|currently|on\s+your\s+behalf|on\s+my\s+end|from\s+my\s+end|with\s+(?:the|my|these)\s+tools|in\s+the\s+background"
             r"|for\s+(?:this|these|that|those|your|the|my)\s+(?:branch|changes?|repo(?:sitory)?|code|work)(?!['’\w])")
_WHOLE = (r"(?:\s+(?:on|to|for|in)\s+(?:GitHub|it|you|" + _PR + r"))*(?:\s*#\d+)?"
          r"(?=\s*(?:$|[.,;:!?)]|[-\u2013\u2014]\s)|\s+(?:or|and|nor|but|because|since|so|here|myself|directly|right\s+now|from\s+(?:here|this|the\s+chat)|in\s+(?:here|this|the\s+chat)|" + _AS_USUAL + r")\b)")
_NEW = r"(?!\s*#\d)"          # "I can't open PR #240" is about looking at one that exists, not about opening one
_CONFIRM = r"(?:confirm|verify)\s+(?:(?:that|whether)\s+)?"


def _denials(*verbs: str) -> "tuple":
    return tuple(re.compile(_CANNOT + _IN_LIST + verb, re.IGNORECASE) for verb in verbs)


_OWN_ACTIONS = {
    "open_pull_request": _denials(r"(?:open|create|raise)\s+" + _PR + _NEW + _WHOLE,
                                  _CONFIRM + _PR + r"(?:\s*#\d+)?\s+(?:exists|is\s+(?:open|up|there)|(?:was|got|has\s+been)\s+(?:opened|created))" + _WHOLE),
    "watch_pull_request": _denials(r"(?:watch|monitor|track)\s+" + _PR + _WHOLE),
    "review_pull_request": _denials(r"review\s+" + _PR + _WHOLE),
    "post_pr_review": _denials(r"(?:post|submit|leave|publish)\s+" + _REVIEW + _WHOLE, _CONFIRM + _REVIEW + r"\s+(?:was|is|has\s+been|got)\s+(?:posted|submitted)" + _WHOLE),
}
# A limit that is true even though the action ran: a second one, one that waits on their press, or one that depends on something.
_STILL_TRUE_RE = re.compile(r"\b(?:again|another|second|twice|until|unless|without|if|declined?|on my own)\b", re.IGNORECASE)
_QUOTED_RE = re.compile(r"`[^`\n]*`|\"[^\"\n]*\"|“[^”\n]*”")          # someone's words repeated are not the reply saying it
_AUTHORITATIVE_RE = re.compile(r"NOTE \(authoritative\)")                        # the loop's own instruction to the writer (agent_workflow.py): never shown to the person
_STEP_LOG_RE = re.compile(r"\n\s*\*\*Step 1 \u2014 [^\n]*:\*\*\n```\n")             # where the log of every tool call begins after the summary (agent_utils._format_attempts_steps): for the writer, never the person
_SONIC_IS_RE = re.compile(r"\bSonic is\b")                                       # the tool agent writes about Sonic; the reply is Sonic
DID_LINE = "What you asked for was run in this turn; GitHub shows the result."


def own_action_happened(name: Any, result: Any) -> bool:
    """Whether this tool result means the action really happened. A card that was declined, failed, timed out or ended unsure is not an error to the loop, but nothing is known to have been done, so "I can't open it:
    GitHub refused" is true after one; only "APPLIED" (change_cards.result_text) says it was. A review has no card: any result but an error is one. Pure."""
    if name not in _OWN_ACTIONS:
        return False
    text = str(result or "")
    return bool(text) and not text.startswith("ERROR") if name == "review_pull_request" else text.startswith("APPLIED")


def _without_denials(text: str, happened: Iterable[str]) -> "tuple[str, int]":
    """The text less its sentences that deny something this turn did, and how many there were. Code blocks are left as they are. Pure."""
    done = [name for name in _OWN_ACTIONS if name in (happened or ())]
    if not done:
        return str(text or ""), 0
    dropped, fenced, kept_lines = 0, False, []
    for line in str(text or "").split("\n"):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced:
            sentences = re.split(r"(?<=[.!?])\s+", line)
            kept = []
            for sentence in sentences:
                said = _QUOTED_RE.sub(lambda m: m.group(0)[1:-1] if len(m.group(0)[1:-1].split()) <= 3 else " ", sentence)  # a short quoted word is the reply's own; a quoted clause is someone else's
                if not _STILL_TRUE_RE.search(said) and any(pattern.search(said) for name in done for pattern in _OWN_ACTIONS[name]):
                    dropped += 1
                else:
                    kept.append(sentence)
            if len(kept) != len(sentences):
                if kept:
                    kept_lines.append(" ".join(kept))
                continue
        kept_lines.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept_lines)).strip(), dropped


def own_action_reply(reply: str, happened: Iterable[str], summary: str) -> "tuple[str, bool]":
    """(the reply to show, whether it was changed). A reply that denies what this turn did is replaced by the tool agent's own summary of the turn, which saw each result. `happened`: the
    actions that really happened (own_action_happened), so a true "I can't, GitHub refused" is never touched. With no summary fit to show, the denying sentences are taken out. Any other reply comes back as it is. Pure."""
    kept, dropped = _without_denials(reply, happened)
    if not dropped:
        return reply, False
    told = _STEP_LOG_RE.split(str(summary or ""), maxsplit=1)[0].strip()
    if told and not told.startswith("ERROR") and not _AUTHORITATIVE_RE.search(told) and not _without_denials(told, happened)[1]:
        return _SONIC_IS_RE.sub("I'm", told), True
    return kept or DID_LINE, True
