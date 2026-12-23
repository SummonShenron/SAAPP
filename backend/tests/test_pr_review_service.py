"""Sonic's own pull request review: the service that reads the pull request and runs a pass per changed file (backend/services/pr_review_service.py), and the tool in a turn (agent_workflow
_review_pull_request). No network, model or database: GitHub is a dict of canned answers, the reviewing model is a script, the code at the head commit is a temporary folder."""
import ast
import asyncio
import pathlib
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from backend.services import agent_workflow as aw
from backend.services import pr_review_service as svc
from backend.services import repo_checkout as rc
from backend.tests.test_local_edits import run_async
from backend.utils import guest_names, llm_usage, pr_review, self_counters

ROOT = pathlib.Path(__file__).resolve().parents[2]
REPO = "owner/repo"
HEAD = "5aeadf3920f2e1b3b0a8c2c0d5d8f5a0cb0e6d9"
MODEL = "claude-haiku-5-5"
PRICES = {MODEL: {"input": 0.1, "output": 0.5, "cached_input": 0.01}}

PURGE = "\n".join(["import re", "", "def base_name(name):", "    name = name.strip()", "    name = re.sub(r'copy', '', name)", "    return name"])
NOTES = "\n".join(["def forget(fact):", "    return delete_many({'text': fact.text})"])


@pytest.fixture(autouse=True)
def _prices(monkeypatch):
    monkeypatch.setattr(llm_usage, "cached_prices", lambda: PRICES)


class Reply:
    def __init__(self, status=200, body=None):
        self.status_code, self._body = status, body

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


def entry(path, **over):
    base = {"filename": path, "status": "modified", "additions": 10, "deletions": 1, "patch": f"@@ -1,2 +1,3 @@\n+changed {path}"}
    base.update(over)
    return base


def github(files, *, status=200, title="Fix the purge", body="Stops copy being stripped."):
    """A fetch(path, params) over canned answers for the pull request and its file pages."""
    seen = []

    def fetch(path, params=None):
        seen.append((path, dict(params or {})))
        if path.endswith("/pulls/7"):
            return Reply(status, {"title": title, "body": body, "head": {"sha": HEAD}})
        if path.endswith("/pulls/7/files"):
            page = (params or {}).get("page", 1)
            return Reply(200, files[(page - 1) * 100: page * 100])
        raise AssertionError(f"unexpected GET {path}")

    fetch.seen = seen
    return fetch


def code_at_head(tmp_path, files):
    for name, text in files.items():
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return tmp_path


@pytest.fixture
def checkout(monkeypatch, tmp_path):
    """The code at the head commit: `checkout.put({...})` fills it; `checkout.asked` lists what was downloaded, `checkout.cleaned` how often it was cleaned up."""
    state = SimpleNamespace(asked=[], cleaned=0, fail=False)
    state.put = lambda files: code_at_head(tmp_path, files)

    def download(repo, ref, headers, api_base):
        state.asked.append((repo, ref))
        if state.fail:
            raise rc.RepoCheckoutError("too big")
        return rc.CheckoutHandle(root=str(tmp_path), tempdir=str(tmp_path), owned=False)

    def clean(handle):
        state.cleaned += 1

    monkeypatch.setattr(svc, "fetch_and_extract_checkout", download)
    monkeypatch.setattr(svc, "cleanup_checkout", clean)
    return state


def call(name, **args):
    return {"name": name, "args": args, "id": f"id_{name}_{len(args)}"}


def usage(inp=1000, out=200):
    return {"input_tokens": inp, "output_tokens": out, "total_tokens": inp + out}


class Script:
    """A reviewing model that follows a script per file: each file maps to a list of steps, a step being the tool calls of one reply. `tools_seen` records the tool names offered at each call."""

    def __init__(self, steps_by_file, inp=1000, out=200):
        self.steps_by_file, self.inp, self.out = steps_by_file, inp, out
        self.calls = {}
        self.tools_seen = []
        self.first_messages = []
        self.running = self.peak = 0

    async def ainvoke_tools(self, messages, tools):
        path = next(re.search(r"REVIEW ONLY THE CHANGES IN (\S+)\. The other", m.content).group(1) for m in messages if "REVIEW ONLY THE CHANGES IN " in str(m.content))
        self.first_messages.append(messages[0].content)
        self.tools_seen.append([t["name"] for t in tools])
        self.running += 1
        self.peak = max(self.peak, self.running)
        try:
            await asyncio.sleep(0.01)
            n = self.calls[path] = self.calls.get(path, 0) + 1
            steps = self.steps_by_file.get(path, [])
            if isinstance(steps, Exception):
                raise steps
            step = steps[min(n - 1, len(steps) - 1)] if steps else []
            return AIMessage(content="" if step else "I looked and have no tools to call.", tool_calls=step, usage_metadata=usage(self.inp, self.out))
        finally:
            self.running -= 1


def submit(path, line, quote, claim="the match is too loose", severity="should_fix", why="copyright.pdf becomes right.pdf"):
    return call("submit_review", findings=[{"file": path, "line": line, "severity": severity, "claim": claim, "evidence_quote": quote, "why": why}], not_checked="did not run the tests")


async def run(llm, fetch, **kw):
    return await svc.review(llm, MODEL, fetch, REPO, 7, {"Authorization": "Bearer t"}, "https://api.github.com", **kw)


# ---- a whole review ---------------------------------------------------------------------------------------------------------------------------------

@run_async
async def test_each_changed_source_file_gets_its_own_pass_and_the_findings_are_checked_merged_and_counted(checkout):
    checkout.put({"backend/purge.py": PURGE, "backend/notes.py": NOTES})
    files = [entry("backend/purge.py"), entry("backend/notes.py"), entry("backend/tests/test_purge.py"), entry("README.md")]
    llm = Script({
        "backend/purge.py": [[call("read_diff", path="backend/purge.py")], [call("read_file", path="backend/purge.py", start_line=1, line_count=10)],
                             [submit("backend/purge.py", 5, "name = re.sub(r'copy', '', name)")]],
        "backend/notes.py": [[call("search", term="delete_many")], [submit("backend/notes.py", 2, "return delete_many({'text': fact.text})", claim="deletes by text")]],
    })
    seen_progress = []

    async def progress(done, total):
        seen_progress.append((done, total))

    result = await run(llm, github(files), progress=progress)
    assert sorted(result["reviewed"]) == ["backend/notes.py", "backend/purge.py"] and result["passes"] == 2
    assert sorted(result["context_only"]) == ["README.md", "backend/tests/test_purge.py"]
    assert [f["file"] for f in result["findings"]] == ["backend/notes.py", "backend/purge.py"] or {f["file"] for f in result["findings"]} == {"backend/notes.py", "backend/purge.py"}
    assert result["submitted"] == 2 and result["dropped_unverified"] == 0 and result["failed_passes"] == 0 and result["partial"] is False
    assert result["tokens"] == 1200 * 5 and result["cost"] > 0 and result["head"] == HEAD[:8] and result["title"] == "Fix the purge"
    assert result["head_full"] == HEAD, "the whole commit id, which a saved review is posted against"
    assert sorted(seen_progress) == [(1, 2), (2, 2)] and "did not run the tests" in " ".join(result["not_checked"])
    assert checkout.cleaned == 1


@run_async
async def test_the_code_is_downloaded_at_the_pull_requests_head_commit_not_the_default_branch(checkout):
    checkout.put({"backend/purge.py": PURGE})
    await run(Script({"backend/purge.py": [[submit("backend/purge.py", 5, "name = re.sub(r'copy', '', name)")]]}), github([entry("backend/purge.py")]))
    assert checkout.asked == [(REPO, HEAD)]


@run_async
async def test_a_finding_whose_quote_is_not_in_the_code_is_dropped_and_counted_and_never_shown(checkout):
    checkout.put({"backend/purge.py": PURGE})
    llm = Script({"backend/purge.py": [[submit("backend/purge.py", 5, "name = re.sub(r'paste', '', name)")]]})
    result = await run(llm, github([entry("backend/purge.py")]))
    assert result["findings"] == [] and result["submitted"] == 1 and result["dropped_unverified"] == 1


@run_async
async def test_a_finding_about_a_file_the_pass_was_not_given_is_ignored(checkout):
    checkout.put({"backend/purge.py": PURGE, "backend/notes.py": NOTES})
    llm = Script({"backend/purge.py": [[submit("backend/notes.py", 2, "return delete_many({'text': fact.text})")]]})
    result = await run(llm, github([entry("backend/purge.py")]))
    assert result["findings"] == [] and result["submitted"] == 0


@run_async
async def test_the_same_problem_found_by_two_passes_is_shown_once(checkout):
    checkout.put({"backend/purge.py": PURGE, "backend/other.py": PURGE})
    same = "name = re.sub(r'copy', '', name)"
    llm = Script({"backend/purge.py": [[submit("backend/purge.py", 5, same, claim="strips copy anywhere in a name")]], "backend/other.py": [[submit("backend/other.py", 5, same, claim="strips copy anywhere in a name")]]})
    result = await run(llm, github([entry("backend/purge.py"), entry("backend/other.py")]))
    assert len(result["findings"]) == 1 and result["repeats"] == 1 and result["submitted"] == 2


@run_async
async def test_a_finding_the_person_dismissed_before_is_left_out_and_counted_and_the_others_stay(checkout):
    checkout.put({"backend/purge.py": PURGE, "backend/notes.py": NOTES})
    notes_quote = "return delete_many({'text': fact.text})"
    llm = Script({"backend/purge.py": [[submit("backend/purge.py", 5, "name = re.sub(r'copy', '', name)")]], "backend/notes.py": [[submit("backend/notes.py", 2, notes_quote, claim="deletes by text")]]})
    mute = {pr_review.finding_id(REPO, {"file": "backend/purge.py", "quote": "name = re.sub(r'copy', '', name)"}), "0000000000000000"}
    result = await run(llm, github([entry("backend/purge.py"), entry("backend/notes.py")]), dismissed=mute)
    assert [f["file"] for f in result["findings"]] == ["backend/notes.py"] and result["suppressed"] == 1 and result["submitted"] == 2
    again = await run(Script({"backend/purge.py": [[submit("backend/purge.py", 5, "name = re.sub(r'copy', '', name)")]], "backend/notes.py": [[submit("backend/notes.py", 2, notes_quote, claim="deletes by text")]]}),
                      github([entry("backend/purge.py"), entry("backend/notes.py")]))
    assert len(again["findings"]) == 2 and again["suppressed"] == 0


@run_async
async def test_dismissed_findings_do_not_use_up_the_places_for_the_ones_that_are_shown(checkout):
    names = [f"backend/m{n}.py" for n in range(4)]
    wordy = ["alpha bravo charlie", "delta echo foxtrot", "golf hotel india", "juliet kilo lima"]
    code = {name: "\n".join(f"line_{n}_{row} = {row}" for row in range(1, 41)) for n, name in enumerate(names)}
    checkout.put(code)
    script = {}
    quotes = {}
    for n, name in enumerate(names):
        found = []
        for k, row in enumerate((2, 12, 22, 32)):
            quote = f"line_{n}_{row} = {row}"
            quotes[(n, k)] = quote
            found.append({"file": name, "line": row, "severity": "should_fix", "claim": f"{wordy[k]} problem{n}{k} uniqueword{n}{k}x", "evidence_quote": quote, "why": "w"})
        script[name] = [[call("submit_review", findings=found, not_checked="")]]
    files = [entry(name) for name in names]
    plain = await run(Script(script), github(files))
    assert len(plain["findings"]) == pr_review.MAX_FINDINGS == 12 and plain["suppressed"] == 0
    mute = {pr_review.finding_id(REPO, {"file": names[n], "quote": quotes[(n, 0)]}) for n in range(2)}
    result = await run(Script(script), github(files), dismissed=mute)
    assert len(result["findings"]) == 12 and result["suppressed"] == 2 and not mute & {pr_review.finding_id(REPO, f) for f in result["findings"]}


@run_async
async def test_a_dismissal_in_another_repository_does_not_hide_a_finding_here(checkout):
    checkout.put({"backend/purge.py": PURGE})
    quote = "name = re.sub(r'copy', '', name)"
    elsewhere = {pr_review.finding_id("someone/else", {"file": "backend/purge.py", "quote": quote})}
    result = await run(Script({"backend/purge.py": [[submit("backend/purge.py", 5, quote)]]}), github([entry("backend/purge.py")]), dismissed=elsewhere)
    assert len(result["findings"]) == 1 and result["suppressed"] == 0


@run_async
async def test_the_projects_own_checklist_at_the_head_commit_is_what_the_pass_is_given_and_a_default_is_used_without_one(checkout):
    checkout.put({"backend/purge.py": PURGE, ".sonic/review-checklist.md": "# Mine\n1. CHECK THE MARKER"})
    llm = Script({"backend/purge.py": [[submit("backend/purge.py", 5, "name = re.sub(r'copy', '', name)")]]})
    await run(llm, github([entry("backend/purge.py")]))
    assert "CHECK THE MARKER" in llm.first_messages[0] and pr_review.DEFAULT_CHECKLIST not in llm.first_messages[0]
    (pathlib.Path(rc_root(checkout)) / ".sonic" / "review-checklist.md").unlink()
    again = Script({"backend/purge.py": [[submit("backend/purge.py", 5, "name = re.sub(r'copy', '', name)")]]})
    await run(again, github([entry("backend/purge.py")]))
    assert pr_review.DEFAULT_CHECKLIST in again.first_messages[0]


def rc_root(checkout):
    return checkout.put({})


# ---- limits and failures ----------------------------------------------------------------------------------------------------------------------------

@run_async
async def test_a_pull_request_with_no_reviewable_source_downloads_nothing(checkout):
    result = await run(Script({}), github([entry("README.md"), entry("backend/tests/test_a.py")]))
    assert checkout.asked == [] and result["reviewed"] == [] and result["findings"] == [] and sorted(result["context_only"]) == ["README.md", "backend/tests/test_a.py"]


@run_async
async def test_when_the_budget_runs_out_the_review_is_partial_and_the_unreached_files_are_named(checkout):
    names = [f"backend/f{n}.py" for n in range(6)]
    checkout.put({name: PURGE for name in names})
    reads = [[call("read_file", path=name)] for name in ("backend/f0.py",)] * 20
    llm = Script({name: reads for name in names}, inp=60000, out=2000)
    result = await run(llm, github([entry(n) for n in names]), budget_tokens=200000)
    assert result["partial"] is True and result["tokens"] < 200000 + 4 * 62000
    unfinished = [s for s in result["skipped"] if "did not finish" in s["reason"]]
    assert unfinished and all("budget ran out" in s["reason"] for s in unfinished) and result["failed_passes"] == len(unfinished)


@run_async
async def test_the_dollar_budget_stops_a_dear_model_before_the_token_budget_would(checkout):
    checkout.put({"backend/purge.py": PURGE})
    monkey_prices = {MODEL: {"input": 100.0, "output": 500.0, "cached_input": 1.0}}
    llm = Script({"backend/purge.py": [[call("read_file", path="backend/purge.py")]] * 30}, inp=1000, out=200)
    old = llm_usage.cached_prices
    llm_usage.cached_prices = lambda: monkey_prices
    try:
        result = await run(llm, github([entry("backend/purge.py")]), budget_usd=0.5)
    finally:
        llm_usage.cached_prices = old
    assert result["partial"] is True and llm.calls["backend/purge.py"] <= 3


@run_async
async def test_a_pass_whose_model_call_fails_is_named_the_others_finish_and_the_error_text_is_not_in_the_result(checkout):
    checkout.put({"backend/purge.py": PURGE, "backend/notes.py": NOTES})
    llm = Script({"backend/purge.py": RuntimeError("secret internal detail 123"), "backend/notes.py": [[submit("backend/notes.py", 2, "return delete_many({'text': fact.text})")]]})
    result = await run(llm, github([entry("backend/purge.py"), entry("backend/notes.py")]))
    assert result["reviewed"] == ["backend/notes.py"] and result["failed_passes"] == 1
    assert [s["path"] for s in result["skipped"]] == ["backend/purge.py"] and "secret internal detail" not in repr(result)
    assert checkout.cleaned == 1


@run_async
async def test_a_pass_that_never_submits_ends_at_its_step_cap_and_its_last_call_offers_only_the_submission(checkout):
    checkout.put({"backend/purge.py": PURGE})
    llm = Script({"backend/purge.py": [[call("read_file", path="backend/purge.py")]]})
    result = await run(llm, github([entry("backend/purge.py")]))
    assert llm.calls["backend/purge.py"] == pr_review.STEPS_PER_FILE + 1 and llm.tools_seen[-1] == ["submit_review"] and "read_file" in llm.tools_seen[0]
    assert result["reviewed"] == [] and result["failed_passes"] == 1


@run_async
async def test_a_model_that_answers_in_words_twice_instead_of_calling_a_tool_is_a_failed_pass(checkout):
    checkout.put({"backend/purge.py": PURGE})
    llm = Script({"backend/purge.py": []})
    result = await run(llm, github([entry("backend/purge.py")]))
    assert llm.calls["backend/purge.py"] == 2 and result["failed_passes"] == 1


@run_async
async def test_no_more_than_the_allowed_number_of_passes_run_at_once(checkout):
    names = [f"backend/f{n}.py" for n in range(10)]
    checkout.put({name: PURGE for name in names})
    llm = Script({name: [[submit(name, 5, "name = re.sub(r'copy', '', name)", claim=f"unique complaint {n} wording{n}")]] for n, name in enumerate(names)})
    result = await run(llm, github([entry(n) for n in names]))
    assert svc.PARALLEL_PASSES == 4 and 1 < llm.peak <= 4 and len(result["reviewed"]) == 10


# ---- what the tools of a pass can reach -------------------------------------------------------------------------------------------------------------

def test_a_pass_cannot_read_outside_the_checkout_and_a_missing_or_unchanged_file_is_an_error(tmp_path):
    (tmp_path / "repo").mkdir()
    (tmp_path / "repo" / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("TOP SECRET", encoding="utf-8")
    root = tmp_path / "repo"
    assert "x = 1" in svc._run_tool(root, {}, "read_file", {"path": "a.py"})
    for bad in ("../secret.txt", "..\\secret.txt", "/etc/passwd", "nope.py", ""):
        assert svc._run_tool(root, {}, "read_file", {"path": bad}).startswith("ERROR"), bad
    assert svc._run_tool(root, {"a.py": "@@ patch"}, "read_diff", {"path": "a.py"}).startswith("@@ patch")
    assert svc._run_tool(root, {"a.py": "@@ patch"}, "read_diff", {"path": "b.py"}).startswith("ERROR")
    assert svc._run_tool(root, {}, "format_disk", {}).startswith("ERROR: unknown tool")


def test_search_skips_dependency_folders_and_reports_path_and_line(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "src" / "a.py").write_text("one\nneedle two\n", encoding="utf-8")
    (tmp_path / "node_modules" / "b.js").write_text("needle in a dependency", encoding="utf-8")
    assert svc._run_tool(tmp_path, {}, "search", {"term": "needle"}) == "src/a.py:2: needle two"


# ---- reading the pull request -----------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("status,words", [(404, "does not exist"), (403, "does not exist"), (401, "did not accept the token"), (500, "error 500")])
@run_async
async def test_a_pull_request_that_cannot_be_read_is_one_plain_sentence_and_nothing_is_downloaded(checkout, status, words):
    with pytest.raises(svc.ReviewError, match=words):
        await run(Script({}), github([], status=status))
    assert checkout.asked == []


@run_async
async def test_github_being_unreachable_or_answering_with_junk_is_a_plain_sentence_not_a_traceback(checkout):
    def down(path, params=None):
        raise ConnectionError("dns secret-host.internal")

    with pytest.raises(svc.ReviewError) as caught:
        await run(Script({}), down)
    assert "could not be reached" in str(caught.value) and "secret-host" not in str(caught.value)

    def junk(path, params=None):
        return Reply(200, ValueError("not json"))

    with pytest.raises(svc.ReviewError, match="could not be read"):
        await run(Script({}), junk)


@run_async
async def test_a_checkout_that_fails_is_a_plain_sentence_and_the_review_does_not_fall_back_to_the_diff_alone(checkout):
    checkout.fail = True
    with pytest.raises(svc.ReviewError, match="could not be downloaded"):
        await run(Script({"backend/purge.py": []}), github([entry("backend/purge.py")]))


@run_async
async def test_a_file_list_that_fills_all_its_pages_is_flagged_as_possibly_incomplete(checkout):
    files = [entry(f"docs/d{n}.md") for n in range(300)]
    result = await run(Script({}), github(files))
    assert any("more than 300 changed files" in note for note in result["not_checked"])
    fetch = github(files)
    await run(Script({}), fetch)
    assert [params.get("page") for path, params in fetch.seen if path.endswith("/files")] == [1, 2, 3]


@run_async
async def test_a_small_pull_request_asks_for_one_page_of_files_only(checkout):
    fetch = github([entry("docs/a.md"), entry("docs/b.md")])
    result = await run(Script({}), fetch)
    assert [params.get("page") for path, params in fetch.seen if path.endswith("/files")] == [1]
    assert not any("more than 300" in note for note in result["not_checked"])


# ---- logging ----------------------------------------------------------------------------------------------------------------------------------------

def test_the_service_logs_nothing_from_a_pull_request():
    tree = ast.parse((ROOT / "backend" / "services" / "pr_review_service.py").read_text(encoding="utf-8"))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("info", "warning", "error", "exception", "debug")]
    assert calls, "expected the service to log counts"
    for node in calls:
        assert isinstance(node.args[0], ast.Constant) and "%s" in node.args[0].value or isinstance(node.args[0], ast.Constant)
        for extra in node.args[1:]:
            assert isinstance(extra, ast.Attribute) or (isinstance(extra, ast.Call) and getattr(extra.func, "id", "") in ("type", "len")), ast.dump(extra)
        assert not any(isinstance(a, ast.JoinedStr) for a in node.args)


def test_the_tool_in_a_turn_logs_only_counts():
    source = (ROOT / "backend" / "services" / "agent_workflow.py").read_text(encoding="utf-8")
    start = source.index("working_cache: dict = {}")
    body = source[start: source.index("choice_asks = {", start)]
    for line in (l for l in body.splitlines() if "logger." in l):
        assert "len(result" in line or "type(error).__name__" in line or "result[" in line, line
        assert "title" not in line and "claim" not in line and "quote" not in line


# ---- the tool in a turn -----------------------------------------------------------------------------------------------------------------------------

def good_result(**over):
    base = {"number": 7, "title": "Fix the purge", "head": HEAD[:8], "reviewed": ["backend/purge.py"], "skipped": [], "context_only": [], "findings": [
        {"file": "backend/purge.py", "line": 5, "severity": "should_fix", "claim": "the match is too loose", "quote": "name = re.sub(r'copy', '', name)", "why": "copyright.pdf becomes right.pdf"}],
        "dropped_unverified": 1, "repeats": 2, "submitted": 4, "not_checked": [], "partial": False, "passes": 1, "tokens": 1200, "cost": 0.0123, "failed_passes": 0}
    base.update(over)
    return base


def working_changes(**over):
    base = {"branch": "feat/x", "files": [entry("backend/purge.py", additions=3, deletions=1)], "skipped": [], "notes": []}
    base.update(over)
    return base


async def drive(monkeypatch, *, tool_model="claude", username="jack", question="Review pull request #7 with Sonic: a full review, file by file.", args=None, review=None, llm_built=True,
                tool="review_pull_request", folder=True, changes=None, git_branch="feat/x", calls=None):
    """Runs tool_agent_node with a fake loop that makes one review_pull_request call through the real dispatcher. Records the tools offered, the observation, the counters and the trace lines."""
    from backend.tests.test_tool_agent_node import _setup_github_repo, _state

    monkeypatch.setenv("TOOL_AGENT_ENGINE", "native")
    monkeypatch.setattr(aw, "fetch_and_extract_checkout", lambda *a, **k: (_ for _ in ()).throw(rc.RepoCheckoutError("x")))
    _setup_github_repo(monkeypatch)
    emit = AsyncMock()
    monkeypatch.setattr(aw, "safe_emit_event", emit)
    recorded = []
    monkeypatch.setattr("backend.utils.self_counters.record_turn_counts", lambda counts, *a, **k: recorded.append(dict(counts)))
    built = []

    def fake_llm(strong=False):
        built.append(strong)
        return (object(), "claude-sonnet-5-5" if strong else MODEL) if llm_built else None

    monkeypatch.setattr(aw, "pr_review_llm", fake_llm)
    called = []

    async def fake_review(llm, model_name, fetch, repo, number, headers, api_base, budget_usd=None, budget_tokens=None, progress=None, dismissed=None):
        called.append({"model": model_name, "repo": repo, "number": number, "budget_usd": budget_usd, "auth": headers.get("Authorization"), "dismissed": set(dismissed or ())})
        if progress is not None:
            await progress(1, 2)
        if isinstance(review, Exception):
            raise review
        return review or good_result()

    monkeypatch.setattr(aw.pr_review_service, "review", fake_review)
    monkeypatch.setattr(aw, "workspace_status", lambda user: {"connected": folder})                 # the real _has_own_folder still refuses a guest
    monkeypatch.setattr(aw, "get_workspace_handle", lambda user: SimpleNamespace(root="/synced/folder") if folder else None)
    compared, ran = [], []

    def fake_read_working(api, repo, branch_hint, texts_for):
        compared.append({"repo": repo, "branch_hint": branch_hint, "texts_for": texts_for})
        if isinstance(changes, Exception):
            raise changes
        return changes or working_changes()

    async def fake_review_working(llm, model_name, repo, root, found, budget_usd=None, budget_tokens=None, progress=None, dismissed=None):
        ran.append({"model": model_name, "repo": repo, "root": str(root), "branch": found["branch"], "budget_usd": budget_usd, "dismissed": set(dismissed or ())})
        if progress is not None:
            await progress(1, 1)
        if isinstance(review, Exception):
            raise review
        return review or good_result(number=None, title="Working changes on feat/x", head="feat/x", working=True, branch="feat/x")

    monkeypatch.setattr(aw.pr_review_service, "read_working_changes", fake_read_working)
    monkeypatch.setattr(aw.pr_review_service, "review_working", fake_review_working)
    seen = {"emit": emit, "counts": recorded, "called": called, "built": built, "observations": [], "compared": compared, "ran": ran}

    async def fake_native_run(**kwargs):
        seen["tools"] = [t["name"] for t in kwargs["tools"]]
        for name, given in (calls or [(tool, args if args is not None else ({"number": 7} if tool == "review_pull_request" else {}))]):
            seen["observations"].append(await kwargs["act"]({"tool_action": name, "args": given}))
        return {"final_answer": "done", "attempts": [], "show_work": False}

    monkeypatch.setattr(aw.native_loop, "run", fake_native_run)
    await aw.tool_agent_node({**_state(question, username=username), "tool_model": tool_model, "git_branch": git_branch})
    return seen


@run_async
async def test_a_review_in_a_turn_hands_sonic_the_findings_with_the_persons_token_and_counts_what_happened(monkeypatch):
    seen = await drive(monkeypatch)
    assert "review_pull_request" in seen["tools"] and seen["observations"][0].startswith("REVIEW OF PULL REQUEST #7")
    assert "[should_fix] backend/purge.py:5" in seen["observations"][0]
    assert seen["called"] == [{"model": MODEL, "repo": "SummonShenron/SAAPP", "number": 7, "budget_usd": pr_review.BUDGET_USD, "auth": "Bearer fake-token", "dismissed": set()}]
    counts = {k: v for c in seen["counts"] for k, v in c.items() if k.startswith("pr_review")}
    assert counts == {"pr_review_run": 1, "pr_review_files": 1, "pr_review_findings_submitted": 4, "pr_review_findings_shown": 1, "pr_review_findings_dropped": 1, "pr_review_findings_merged": 2, "pr_review_card_shown": 1}
    lines = [c.args[1] for c in seen["emit"].call_args_list if c.args[0] == "trace_detail" and "file by file" in c.args[1].get("title", "")]
    assert lines and lines[0]["detail"] == "1 of 2 changed source files read."


@run_async
async def test_a_partial_review_and_the_stronger_model_are_counted(monkeypatch):
    seen = await drive(monkeypatch, question="Review pull request #7 with the stronger model", args={"number": 7, "strong": True}, review=good_result(partial=True))
    assert seen["built"][-1] is True and seen["built"].count(True) == 1 and seen["called"][0]["model"] == "claude-sonnet-5-5" and seen["called"][0]["budget_usd"] == pr_review.STRONG_BUDGET_USD
    counts = {k: v for c in seen["counts"] for k, v in c.items() if k.startswith("pr_review")}
    assert counts["pr_review_partial"] == 1 and counts["pr_review_strong"] == 1
    [card] = [c.args[1] for c in seen["emit"].call_args_list if c.args[0] == "pr_review_card"]
    assert card["strong"] is True and card["model"] == "Sonnet" and card["partial"] is True


@run_async
async def test_a_finished_review_puts_a_card_on_the_page_with_the_findings_their_fix_messages_and_the_cost(monkeypatch):
    seen = await drive(monkeypatch, review=good_result(suppressed=2))
    cards = [c.args[1] for c in seen["emit"].call_args_list if c.args[0] == "pr_review_card"]
    assert len(cards) == 1
    [card] = cards
    one = good_result()["findings"][0]
    assert card["repo"] == "SummonShenron/SAAPP" and card["number"] == 7 and card["model"] == "Haiku" and card["cost"] == 0.012 and card["hidden"] == 2 and card["reviewed"] == 1
    assert [f["id"] for f in card["findings"]] == [pr_review.finding_id("SummonShenron/SAAPP", one)]
    assert card["findings"][0]["fix"] == pr_review.fix_request("SummonShenron/SAAPP", 7, HEAD[:8], one)
    counts = {k: v for c in seen["counts"] for k, v in c.items() if k.startswith("pr_review")}
    assert counts["pr_review_card_shown"] == 1 and counts["pr_review_findings_hidden"] == 2


@run_async
async def test_a_review_with_nothing_to_report_still_shows_its_card_so_the_cost_and_what_was_not_read_are_visible(monkeypatch):
    seen = await drive(monkeypatch, review=good_result(findings=[], partial=True, not_checked=["a.py: no tests run"]))
    [card] = [c.args[1] for c in seen["emit"].call_args_list if c.args[0] == "pr_review_card"]
    assert card["findings"] == [] and card["partial"] is True and card["notes"] == ["a.py: no tests run"]


@run_async
async def test_a_review_that_fails_or_is_refused_shows_no_card(monkeypatch):
    seen = await drive(monkeypatch, review=svc.ReviewError("The pull request does not exist."))
    assert not [c for c in seen["emit"].call_args_list if c.args[0] == "pr_review_card"]
    seen = await drive(monkeypatch, tool_model="gemini")
    assert not [c for c in seen["emit"].call_args_list if c.args[0] == "pr_review_card"]


@run_async
async def test_the_persons_earlier_dismissals_for_this_repository_are_handed_to_the_review(monkeypatch):
    from backend.tests.fake_runner_db import FakeDB
    from backend.utils import pr_review_dismissals as dis

    db = FakeDB()
    dis.dismiss(db, "jack", "SummonShenron/SAAPP", "0123456789abcdef")
    dis.dismiss(db, "jack", "other/repo", "aaaaaaaaaaaaaaaa")
    dis.dismiss(db, "sam", "SummonShenron/SAAPP", "bbbbbbbbbbbbbbbb")
    monkeypatch.setattr("backend.utils.db_utils.get_db", lambda: db)
    seen = await drive(monkeypatch)
    assert seen["called"][0]["dismissed"] == {"0123456789abcdef"}


@run_async
async def test_a_database_that_cannot_be_read_does_not_stop_the_review(monkeypatch):
    def broken():
        raise RuntimeError("no database")

    monkeypatch.setattr("backend.utils.db_utils.get_db", broken)
    seen = await drive(monkeypatch)
    assert seen["called"][0]["dismissed"] == set() and seen["observations"][0].startswith("REVIEW OF PULL REQUEST #7")


@run_async
async def test_the_stronger_model_is_not_used_just_because_the_model_asked_for_it(monkeypatch):
    seen = await drive(monkeypatch, args={"number": 7, "strong": True})
    assert True not in seen["built"] and seen["called"][0]["model"] == MODEL and seen["called"][0]["budget_usd"] == pr_review.BUDGET_USD


@pytest.mark.parametrize("tool_model", ["gemini", "gpt", None])
@run_async
async def test_a_person_whose_code_model_is_not_claude_is_not_offered_the_review_and_refused_if_it_is_called_anyway(monkeypatch, tool_model):
    seen = await drive(monkeypatch, tool_model=tool_model)
    assert "review_pull_request" not in seen["tools"] and seen["observations"][0].startswith("ERROR: a review is run by Claude") and seen["called"] == []
    assert {"pr_review_refused": 1} in seen["counts"]


@run_async
async def test_the_shared_guest_is_neither_offered_the_review_nor_allowed_to_run_one(monkeypatch):
    guest = sorted(guest_names.GUEST_USERNAMES)[0]
    seen = await drive(monkeypatch, username=guest)
    assert "review_pull_request" not in seen["tools"] and seen["observations"][0].startswith("ERROR") and seen["called"] == []


@run_async
async def test_with_no_review_model_on_the_server_nothing_is_offered_and_a_call_is_refused_in_words(monkeypatch):
    seen = await drive(monkeypatch, llm_built=False)
    assert "review_pull_request" not in seen["tools"] and "not available on this server" in seen["observations"][0] and seen["called"] == [] and {"pr_review_refused": 1} in seen["counts"]


@pytest.mark.parametrize("args", [{}, {"number": 0}, {"number": "abc"}, {"number": None}])
@run_async
async def test_a_call_without_a_real_pull_request_number_reviews_nothing(monkeypatch, args):
    seen = await drive(monkeypatch, args=args)
    assert seen["observations"][0].startswith("ERROR: review_pull_request needs the pull request number") and seen["called"] == []


@run_async
async def test_a_number_written_with_a_hash_is_accepted(monkeypatch):
    seen = await drive(monkeypatch, args={"number": "#7"})
    assert seen["called"][0]["number"] == 7


@run_async
async def test_a_problem_the_person_can_act_on_is_passed_on_in_words_and_counted_as_failed(monkeypatch):
    seen = await drive(monkeypatch, review=svc.ReviewError("GitHub would not show pull request #7: it does not exist, or the token cannot see this repository."))
    assert seen["observations"][0] == "ERROR: GitHub would not show pull request #7: it does not exist, or the token cannot see this repository." and {"pr_review_failed": 1} in seen["counts"]


@run_async
async def test_an_unexpected_failure_says_so_without_its_own_text_and_is_counted(monkeypatch):
    seen = await drive(monkeypatch, review=RuntimeError("mongodb://user:password@host"))
    assert "could not be completed" in seen["observations"][0] and "password" not in seen["observations"][0] and {"pr_review_failed": 1} in seen["counts"]


# ---- the counters and the routing -------------------------------------------------------------------------------------------------------------------

def test_every_review_counter_is_a_known_key_and_the_route_is_counted_like_the_others():
    from backend.utils import llm_turns

    assert set(self_counters.PR_REVIEW_KEYS) <= set(self_counters.KEYS) and len(set(self_counters.PR_REVIEW_KEYS)) == len(self_counters.PR_REVIEW_KEYS)
    assert "pr_review" in llm_turns.ROUTE_REASONS and "route_pr_review_turns" in llm_turns.FIELDS and "route_alone_pr_review_turns" in llm_turns.FIELDS


def test_every_counter_the_tool_records_is_in_the_declared_list():
    source = (ROOT / "backend" / "services" / "agent_workflow.py").read_text(encoding="utf-8")
    body = source[source.index("working_cache: dict = {}"): source.index("choice_asks = {")]
    used = set(re.findall(r'"(pr_review_[a-z_]+)"', body)) - {"pr_review_card", "pr_review_post"}          # "pr_review_card" is the event's name, "pr_review_post" the prefix the posting card's counters are made from (PR_REVIEW_POST_KEYS)
    assert used and used <= set(self_counters.PR_REVIEW_KEYS)
    # the two the card's Dismiss and Undo record are counted by the endpoint, not in a turn
    endpoint = (ROOT / "app.py").read_text(encoding="utf-8")
    endpoint = endpoint[endpoint.index("async def dismiss_pr_review_finding"):][:1500]
    assert set(self_counters.PR_REVIEW_KEYS) - used == set(re.findall(r'"(pr_review_[a-z_]+)"', endpoint)) == {"pr_review_dismissed", "pr_review_dismiss_undone"}


def test_the_tool_is_in_every_set_that_has_to_know_about_it():
    from backend.services import native_loop, native_tools

    assert "review_pull_request" in aw._REPO_ONLY_TOOLS and "review_pull_request" in aw._REPO_SOURCE_TOOLS and "review_pull_request" in aw._UNTRUSTED_CONTENT_TOOLS
    assert "review_pull_request" in native_loop._SOLO_TOOLS and "review_pull_request" in native_tools.REGISTRY
    assert native_tools.REGISTRY["review_pull_request"]["properties"]["number"]["type"] == "integer" and native_tools.REGISTRY["review_pull_request"]["required"] == ["number"]
    stepkinds = (ROOT / "local" / "src" / "components" / "stepKinds.ts").read_text(encoding="utf-8")
    assert "review_pull_request: 'code'" in stepkinds


def plan(text, flags=None, intent="conversational"):
    from langchain_core.messages import HumanMessage

    return aw.build_agent_plan(intent, {"username": "jack", "messages": [HumanMessage(content=text)], "reasoner_flags": flags or {}})


@pytest.mark.parametrize("flags,intent", [({"needs_pr_summary": True}, "pr_summary"), ({"needs_pr_summary": True, "needs_github_search": True}, "conversational"), ({}, "conversational")])
def test_the_review_buttons_message_goes_to_the_tool_agent_and_not_to_the_one_shot_overview(monkeypatch, flags, intent):
    seen = []
    monkeypatch.setattr(aw.llm_turns, "note_route", lambda reasons: seen.append(list(reasons)))
    result = plan("Review pull request #230 with Sonic: a full review, file by file.", flags, intent)
    assert "tool_agent" in result["agents"] and "pr_summary" not in result["agents"] and "pr_review" in seen[0]


def test_a_plain_review_request_still_gets_the_one_shot_overview():
    result = plan("review PR #2", {"needs_pr_summary": True}, "pr_summary")
    assert "pr_summary" in result["agents"] and "tool_agent" not in result["agents"]


def test_a_person_who_said_the_talk_is_outside_the_repo_is_not_sent_to_review_a_pull_request():
    from langchain_core.messages import HumanMessage

    thread = [HumanMessage(content="this isn't about the repo, it's my other project"), HumanMessage(content="Review pull request #230 with Sonic: a full review, file by file.")]
    assert "tool_agent" not in aw.build_agent_plan("conversational", {"username": "jack", "messages": thread, "reasoner_flags": {}})["agents"]


BUTTON_SENTENCE = "In the repo `jack/my-app`, review pull request #12 with Sonic: a full review, file by file."          # what the page's Review with Sonic button sends (local/src/components/githubNoticesLogic.ts)


def test_the_sentence_the_review_button_sends_is_routed_to_the_tool_agent_and_names_its_repository():
    from backend.utils import pr_questions

    assert pr_questions.asks_deep_review(BUTTON_SENTENCE) and not pr_questions.asks_strong_review(BUTTON_SENTENCE)
    assert aw.extract_github_repo(BUTTON_SENTENCE, fallback=None) == "jack/my-app"
    result = plan(BUTTON_SENTENCE)
    assert "tool_agent" in result["agents"] and "pr_summary" not in result["agents"]


def test_the_review_model_thinks_and_has_room_for_it(monkeypatch):
    """The first build had thinking off: passes ended after a few calls and found 1 of Copilot's 16 comments where thinking found 6 (live trial 2026-12-18)."""
    from backend.models import models

    monkeypatch.setattr(models, "haiku_reply_available", lambda: True)
    monkeypatch.setattr(models, "sonnet_available", lambda: True)
    models._pr_review_llm.clear()
    for strong in (False, True):
        llm, name = models.pr_review_llm(strong=strong)
        assert llm.thinking_off is False and llm.max_tokens >= 6000 and llm.fallback is None and ("sonnet" in name) == strong
    monkeypatch.setattr(models, "haiku_reply_available", lambda: False)
    assert models.pr_review_llm() is None
    models._pr_review_llm.clear()


def test_a_pass_can_search_one_file_or_folder_and_is_told_what_was_left_out(tmp_path, monkeypatch):
    (tmp_path / "docs").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "docs" / "a.md").write_text("PASS\n" * 40, encoding="utf-8")
    (tmp_path / "tests" / "test_x.py").write_text("assert 'PASS'\n", encoding="utf-8")
    (tmp_path / "notes.ini").write_text("PASS\n", encoding="utf-8")
    everywhere = svc._run_tool(tmp_path, {}, "search", {"term": "PASS"})
    assert "tests/test_x.py (1)" in everywhere.splitlines()[-1]
    one = "tests/test_x.py:1: assert 'PASS'"
    for path in ("tests/test_x.py", "tests", "tests/"):
        assert svc._run_tool(tmp_path, {}, "search", {"term": "PASS", "path": path}) == one, path
    assert svc._run_tool(tmp_path, {}, "search", {"term": "PASS", "path": "notes.ini"}) == "notes.ini:1: PASS"
    for bad in ("../", "..", "nope.py"):
        assert svc._run_tool(tmp_path, {}, "search", {"term": "PASS", "path": bad}).startswith("ERROR"), bad
    monkeypatch.setattr(svc, "MAX_READ_BYTES", 100)
    assert "(not searched: docs/a.md (too large or unreadable))" in svc._run_tool(tmp_path, {}, "search", {"term": "PASS"})
    assert svc._run_tool(tmp_path, {}, "search", {"term": "PASS", "path": "docs/a.md"}).startswith("ERROR")
    monkeypatch.setattr(svc, "SEARCH_FILES", 0)
    assert "files past the first 0" in svc._run_tool(tmp_path, {}, "search", {"term": "PASS"})


@run_async
async def test_what_reaches_the_model_is_cut_with_that_said(checkout, monkeypatch):
    monkeypatch.setattr(svc, "_run_tool", lambda root, patches, name, args: "q" * (pr_review.RESULT_CHARS + 50))
    checkout.put({"backend/notes.py": NOTES})
    llm = Script({"backend/notes.py": [[call("search", term="x")], [submit("backend/notes.py", 2, "return delete_many({'text': fact.text})")]]})
    given, real = [], llm.ainvoke_tools

    async def keep(messages, tools):
        given.extend(message.content for message in messages if isinstance(message, ToolMessage))
        return await real(messages, tools)

    llm.ainvoke_tools = keep
    await run(llm, github([entry("backend/notes.py")]))
    assert given == [pr_review.fit("q" * (pr_review.RESULT_CHARS + 50))]
