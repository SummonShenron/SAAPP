"""Sonic reviews a pull request itself: the service half (2026-12-18, docs/pr-review-plan.md). The pure half (files, prompts, quote checks, merging, the result text) is backend/utils/pr_review.py.

WHAT IT DOES. Reads the pull request and its changed files with the person's own GitHub token, downloads the code at the pull request's HEAD COMMIT (the repo tools only ever see the default branch, so
a review there would read the code as it was before the change), then gives each changed source file its own small pass: a cheap model with four tools (read that file's diff, read any file at the
head commit, search the code, submit findings). Passes run a few at a time. Every submitted finding has its quote looked up in the file; the ones that fail are dropped and counted. The rest are merged
(the same problem in two passes is one finding) and ordered, and the result comes back as a dict that pr_review.result_text writes for Sonic.

COST CONTROL. A token budget over all passes (pr_review.TOKEN_BUDGET), a step cap per pass, a file cap, and the model is Haiku unless the person asked for the stronger one. A review that runs out of budget
says so (`partial`) and names the files it never reached. Nothing here sends code to a provider the person did not choose: the caller only builds a review model for someone whose Code model is Claude.

NOTHING from the pull request goes to Sonic's logs: no titles, paths, code or findings, only counts.
"""
import asyncio
import logging
import os
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, Iterable, Iterator, List, Optional, Tuple

import requests
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

from backend.services import git_commit as gc
from backend.services.repo_checkout import RepoCheckoutError, cleanup_checkout, fetch_and_extract_checkout
from backend.utils import llm_usage, pr_review

logger = logging.getLogger("SASS Logger")

PARALLEL_PASSES = 4
FILE_PAGES = 3                      # of 100 changed files each
MAX_READ_BYTES = 1_000_000
SEARCH_FILES = 3000
_SKIP_DIRS = {".git", "node_modules", "dist", "build", ".venv", "venv", "__pycache__", ".next", "vendor", ".mypy_cache", ".pytest_cache"}
_SEARCH_SUFFIXES = (".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".go", ".java", ".kt", ".rb", ".rs", ".cs", ".php", ".md", ".json", ".yml", ".yaml", ".toml", ".sql", ".sh")
PROJECT_CHECKLIST = ".sonic/review-checklist.md"
GITHUB_TIMEOUT = 30

Fetch = Callable[..., Any]


class ReviewError(ValueError):
    """A sentence the person can act on (a missing pull request, a repository that could not be read). Never carries GitHub's own error text."""


def _get(fetch: Fetch, path: str, what: str, params: Optional[Dict[str, Any]] = None) -> Any:
    try:
        response = fetch(path, params)
    except Exception:
        raise ReviewError(f"GitHub could not be reached to read {what}.")
    status = getattr(response, "status_code", 0)
    if status == 401:
        raise ReviewError(f"GitHub did not accept the token, so {what} could not be read. The person can check it under Integrations.")
    if status in (403, 404):
        raise ReviewError(f"GitHub would not show {what}: it does not exist, or the token cannot see this repository.")
    if status != 200:
        raise ReviewError(f"GitHub could not return {what} (error {status}).")
    try:
        return response.json()
    except Exception:
        raise ReviewError(f"GitHub's answer for {what} could not be read.")


def read_pull_request(fetch: Fetch, repo: str, number: int) -> Tuple[Dict[str, Any], List[Dict[str, Any]], bool]:
    """(the pull request, its changed files, whether the file list may be incomplete). Raises ReviewError."""
    pr = _get(fetch, f"/repos/{repo}/pulls/{number}", f"pull request #{number}")
    if not isinstance(pr, dict) or not (pr.get("head") or {}).get("sha"):
        raise ReviewError(f"Pull request #{number} has no head commit to read.")
    files: List[Dict[str, Any]] = []
    full = False
    for page in range(1, FILE_PAGES + 1):
        chunk = _get(fetch, f"/repos/{repo}/pulls/{number}/files", f"the files of pull request #{number}", {"per_page": 100, "page": page})
        if not isinstance(chunk, list):
            break
        files.extend(item for item in chunk if isinstance(item, dict))
        if len(chunk) < 100:
            break
        full = page == FILE_PAGES
    return pr, files, full


def _inside(root: Path, path: str) -> Optional[Path]:
    """The file `path` names under `root`, or None when it is not a plain file inside it."""
    try:
        target = (root / path).resolve()
        target.relative_to(root.resolve())
    except (ValueError, OSError):
        return None
    return target if target.is_file() else None


def _read_text(root: Path, path: str) -> Optional[str]:
    target = _inside(root, path)
    if target is None or target.stat().st_size > MAX_READ_BYTES:
        return None
    try:
        return target.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _walk(root: Path, under: str = "", missed: Optional[List[str]] = None) -> Iterator[Tuple[str, str]]:
    """(path, text) of the files a search looks through: all of them, or the folder `under`. What had to be left unread goes in `missed`."""
    missed = [] if missed is None else missed
    seen = 0
    for current, dirs, names in os.walk(root / under):
        dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIRS)
        for name in sorted(names):
            if not name.endswith(_SEARCH_SUFFIXES):
                continue
            seen += 1
            if seen > SEARCH_FILES:
                missed.append(f"files past the first {SEARCH_FILES}")
                return
            relative = (Path(current) / name).relative_to(root).as_posix()
            text = _read_text(root, relative)
            if text is not None:
                yield relative, text
            else:
                missed.append(f"{relative} (too large or unreadable)")


def _search(root: Path, term: Any, under: str) -> str:
    under = under.strip().strip("/")
    missed: List[str] = []
    if not under:
        return pr_review.search_hits(_walk(root, "", missed), term, missed)
    target = (root / under).resolve()
    if not target.is_relative_to(root.resolve()) or not target.exists():
        return "ERROR: no such file or folder at the pull request's head commit."
    if target.is_file():                   # one named file is searched whatever its type
        text = _read_text(root, under)
        return pr_review.search_hits([(under, text)], term) if text is not None else "ERROR: that file is too large or unreadable, so it was not searched."
    return pr_review.search_hits(_walk(root, under, missed), term, missed)


class _Meter:
    """Tokens and dollars spent, shared by the passes. A pass asks before each model call; one that is refused ends and the review is marked partial. The dollar limit is what protects against a dear
    model (Sonnet costs 20 times Haiku per token); the token limit holds when the model has no price."""

    def __init__(self, model_name: str, budget_tokens: int, budget_usd: float):
        self.model_name, self.budget_tokens, self.budget_usd = model_name, budget_tokens, budget_usd
        self.counts = {"input": 0, "output": 0, "cached": 0, "cache_write": 0, "cache_write_1h": 0}
        self.exhausted = False

    @property
    def used(self) -> int:
        return self.counts["input"] + self.counts["output"]

    def cost(self) -> Optional[float]:
        return llm_usage.estimate_cost(self.model_name, self.counts, llm_usage.cached_prices())

    def allows(self) -> bool:
        spent = self.cost()
        if self.used >= self.budget_tokens or (spent is not None and spent >= self.budget_usd):
            self.exhausted = True
            return False
        return True

    def add(self, response: Any) -> None:
        usage = llm_usage.usage_of(response)
        for key in self.counts:
            self.counts[key] += int(usage.get(key) or 0)


async def _pass(llm: Any, meter: _Meter, root: Path, item: Dict[str, Any], patches: Dict[str, str], system: str, user: str) -> Dict[str, Any]:
    """One changed file's pass. Returns {"path", "findings" (unchecked), "not_checked", "failed"}; never raises."""
    path = str(item["filename"])
    messages: List[Any] = [SystemMessage(content=system), HumanMessage(content=user)]
    tools = pr_review.tool_declarations()
    submit_only = [tool for tool in tools if tool["name"] == "submit_review"]
    out: Dict[str, Any] = {"path": path, "findings": [], "not_checked": "", "failed": False, "submitted": False}
    nudged = False
    for step in range(pr_review.STEPS_PER_FILE + 1):
        if not meter.allows():
            out["failed"] = True
            return out
        last = step >= pr_review.STEPS_PER_FILE
        try:
            response = await llm.ainvoke_tools(messages, submit_only if last else tools)
        except Exception as error:
            logger.warning("[pr_review] a pass's model call failed (%s).", type(error).__name__)
            out["failed"] = True
            return out
        meter.add(response)
        messages.append(response)
        calls = [call for call in (getattr(response, "tool_calls", None) or []) if isinstance(call, dict)]
        if not calls:
            if nudged or last:
                out["failed"] = True
                return out
            nudged = True
            messages.append(HumanMessage(content="Finish by calling submit_review."))
            continue
        for index, call in enumerate(calls):
            name, args = str(call.get("name") or ""), call.get("args") if isinstance(call.get("args"), dict) else {}
            if name == "submit_review":
                found, not_checked = pr_review.parse_submission(args, path)
                out.update(findings=found, not_checked=not_checked, submitted=True)
                return out
            result = await asyncio.to_thread(_run_tool, root, patches, name, args)
            messages.append(ToolMessage(content=pr_review.fit(result), tool_call_id=str(call.get("id") or f"call_{step}_{index}"), name=name))
        if last:
            break
    out["failed"] = not out["submitted"]
    return out


def _run_tool(root: Path, patches: Dict[str, str], name: str, args: Dict[str, Any]) -> str:
    if name == "read_diff":
        patch = patches.get(str(args.get("path") or ""))
        return pr_review.diff_part(patch, args.get("part")) if patch else "ERROR: not a changed file with a diff. The changed files are listed in the first message."
    if name == "read_file":
        path = str(args.get("path") or "")
        text = _read_text(root, path)
        return pr_review.numbered_window(path, text, args.get("start_line"), args.get("line_count")) if text is not None else "ERROR: no such file at the pull request's head commit."
    if name == "search":
        return _search(root, args.get("term"), str(args.get("path") or ""))
    return f"ERROR: unknown tool {name[:40]}."


def _project_checklist(root: Path) -> Optional[str]:
    return _read_text(root, PROJECT_CHECKLIST)


async def review(llm: Any, model_name: str, fetch: Fetch, repo: str, number: int, headers: Dict[str, str], api_base: str, budget_usd: float = pr_review.BUDGET_USD,
                 budget_tokens: int = pr_review.TOKEN_BUDGET, progress: Optional[Callable[[int, int], Awaitable[None]]] = None,
                 dismissed: Optional[Iterable[str]] = None) -> Dict[str, Any]:
    """The whole review of a pull request. Raises ReviewError with a sentence for the person when the pull request or its code cannot be read. `progress(done, total)` is awaited after each file's pass
    (counts only). `dismissed` is the finding ids the person dismissed in earlier reviews of this repository: those are left out (and counted in result["suppressed"]) before the shown findings are
    chosen, so they do not use up one of the slots."""
    pr, files, files_cut = await asyncio.to_thread(read_pull_request, fetch, repo, number)
    plan = pr_review.plan_files(files)
    head = str((pr.get("head") or {}).get("sha"))
    result = _empty_result(number, pr.get("title"), head[:8])
    result["head_full"] = head          # the whole commit id: a saved review is posted against exactly this commit (utils/pr_review_store.py)
    if files_cut:
        result["not_checked"].append("the pull request has more than 300 changed files, so the list GitHub gave may be incomplete")
    result["skipped"] = list(plan["skipped"])
    result["context_only"] = plan["context_only"]
    if not plan["review"]:
        return result
    try:
        handle = await asyncio.to_thread(fetch_and_extract_checkout, repo, head, headers, api_base)
    except RepoCheckoutError:
        raise ReviewError("The code at the pull request's head commit could not be downloaded, so there is nothing to review (it may be too large, or the token may not read it).")
    try:
        await _review_files(llm, model_name, repo, Path(handle.root), files, plan, result, number=number, title=pr.get("title"), body=pr.get("body"), budget_usd=budget_usd,
                            budget_tokens=budget_tokens, progress=progress, dismissed=dismissed)
        return result
    finally:
        await asyncio.to_thread(cleanup_checkout, handle)


MAX_WORKING_FILES = 60                  # changed files of a working folder whose GitHub copy is read; the rest are named as not reviewed

TextsFor = Callable[[str], Tuple[Dict[str, str], List[str]]]


def read_working_changes(api: Any, repo: str, branch_hint: Optional[str], texts_for: TextsFor) -> Dict[str, Any]:
    """The person's working changes in the shape of a pull request's changed files, ready for the passes: {"branch", "files", "skipped", "notes"}. The folder is compared with the branch on GitHub, the one their
    folder is on when GitHub has it, otherwise the default branch (said in the notes). `texts_for(branch)` returns ({path: the folder's text of each file that differs from that branch}, notes): the commit tool's
    own comparison (backend/services/commit_flow.py working_files), so a file Sonic never commits (secrets, CI workflows, dependency files, very large files) is never read here either. Blocking (GitHub calls).
    Raises ReviewError, in words, when GitHub cannot be read or nothing differs."""
    try:
        notes: List[str] = []
        info = gc.repo_info(api, repo)
        branch = gc.clean_branch(branch_hint) if branch_hint else ""
        if branch and gc.branch_head(api, repo, branch) is None:
            notes.append(f"Your branch `{branch}` is not on GitHub yet, so your folder was compared with `{info['default_branch']}`.")
            branch = ""
        branch = branch or info["default_branch"]
        head = gc.branch_head(api, repo, branch)
        if head is None:
            raise ReviewError(f"The branch `{branch}` could not be read on GitHub, so there is nothing to compare your folder with.")
        texts, compare_notes = texts_for(branch)
        notes.extend(compare_notes)
        files: List[Dict[str, Any]] = []
        skipped: List[Dict[str, str]] = []
        cache: Dict[str, Any] = {}
        for index, path in enumerate(sorted(texts)):
            if index >= MAX_WORKING_FILES:
                skipped.append({"path": path, "reason": f"over the limit of {MAX_WORKING_FILES} changed files read per review"})
                continue
            entry = gc.tree_entry(api, repo, head["tree"], path, cache)
            try:
                base_text = gc.blob_text(api, repo, entry["sha"], path) if entry else None
            except gc.NotTextOnGitHub:
                skipped.append({"path": path, "reason": "its copy on GitHub is not text"})
                continue
            new_text = gc.match_line_endings(texts[path], base_text)
            if base_text is not None and new_text == base_text:
                continue
            files.append(pr_review.working_entry(path, base_text, new_text))
    except gc.GitCommitError as problem:
        raise ReviewError(str(problem)) from None
    if not files:
        raise ReviewError(f"Your synced folder has no text changes compared with `{branch}` on GitHub, so there is nothing to review.")
    return {"branch": branch, "files": files, "skipped": skipped, "notes": notes}


async def review_working(llm: Any, model_name: str, repo: str, root: Path, changes: Dict[str, Any], budget_usd: float = pr_review.BUDGET_USD, budget_tokens: int = pr_review.TOKEN_BUDGET,
                         progress: Optional[Callable[[int, int], Awaitable[None]]] = None, dismissed: Optional[Iterable[str]] = None) -> Dict[str, Any]:
    """The review of the person's working changes (`changes` from read_working_changes): one pass per changed source file, reading the code from `root`, their synced folder as it is now. Same checks,
    merge and budget as a pull request review. The result carries "working": True and the branch."""
    branch = changes["branch"]
    plan = pr_review.plan_files(changes["files"])
    result = _empty_result(None, f"Working changes on {branch}", branch)
    result.update({"working": True, "branch": branch, "skipped": list(changes["skipped"]) + list(plan["skipped"]), "context_only": plan["context_only"]})
    result["not_checked"].extend(changes["notes"])
    result["not_checked"].append("only the folder as Sonic last synced it was read, and it was compared with GitHub's copy of the branch rather than with a local commit")
    if not plan["review"]:
        return result
    await _review_files(llm, model_name, repo, root, changes["files"], plan, result, number=None, title=result["title"], body=None, budget_usd=budget_usd, budget_tokens=budget_tokens,
                        progress=progress, dismissed=dismissed)
    return result


def _empty_result(number: Any, title: Any, head: str) -> Dict[str, Any]:
    return {
        "number": number, "title": title, "head": head, "reviewed": [], "skipped": [], "context_only": [], "findings": [], "suppressed": 0, "dropped_unverified": 0, "repeats": 0, "submitted": 0,
        "not_checked": [], "partial": False, "passes": 0, "failed_passes": 0, "tokens": 0, "cost": None,
    }


async def _review_files(llm: Any, model_name: str, repo: str, root: Path, files: List[Dict[str, Any]], plan: Dict[str, Any], result: Dict[str, Any], *, number: Any, title: Any, body: Any,
                        budget_usd: float, budget_tokens: int, progress: Optional[Callable[[int, int], Awaitable[None]]], dismissed: Optional[Iterable[str]]) -> None:
    """One pass per file in plan["review"], over the code in `root`, then the quote checks, the merge and the dismissed findings, all written into `result`. Shared by the pull request review and the
    review of the person's working changes (`number` None)."""
    working = number is None
    system = pr_review.system_prompt(pr_review.checklist_text(await asyncio.to_thread(_project_checklist, root)), working=working)
    table = pr_review.file_table(files)
    patches = {str(f["filename"]): str(f.get("patch") or "") for f in files}
    meter = _Meter(model_name, budget_tokens, budget_usd)
    gate = asyncio.Semaphore(PARALLEL_PASSES)

    finished = {"n": 0}

    async def one(item: Dict[str, Any]) -> Dict[str, Any]:
        async with gate:
            user = pr_review.user_prompt(number, title, body, table, str(item["filename"]))
            done = await _pass(llm, meter, root, item, patches, system, user)
        finished["n"] += 1
        if progress is not None:
            try:
                await progress(finished["n"], len(plan["review"]))
            except Exception:
                logger.debug("[pr_review] the progress line could not be shown.", exc_info=True)
        return done

    passes = await asyncio.gather(*(one(item) for item in plan["review"]))
    candidates: List[Dict[str, Any]] = []
    for done in passes:
        if done["failed"] and not done["submitted"]:
            result["failed_passes"] += 1
            result["skipped"].append({"path": done["path"], "reason": "its review pass did not finish" + (" (the review's budget ran out)" if meter.exhausted else "")})
            continue
        result["reviewed"].append(done["path"])
        if done["not_checked"]:
            result["not_checked"].append(f"{done['path']}: {done['not_checked']}")
        candidates.extend(done["findings"])
    result["submitted"] = len(candidates)
    text_of: Dict[str, Optional[str]] = {}
    verified: List[Dict[str, Any]] = []
    for finding in candidates:
        if finding["file"] not in text_of:
            text_of[finding["file"]] = await asyncio.to_thread(_read_text, root, finding["file"])
        text = text_of[finding["file"]]
        if text is not None and pr_review.verify_quote(finding, text):
            verified.append(finding)
        else:
            result["dropped_unverified"] += 1
    merged, repeats = pr_review.merge(verified)
    result["repeats"] = repeats
    mute = set(dismissed or ())
    kept = [item for item in merged if pr_review.finding_id(repo, item) not in mute] if mute else merged
    result["suppressed"] = len(merged) - len(kept)
    result["findings"] = pr_review.order(kept)
    result["partial"] = meter.exhausted
    result["passes"] = len(passes)
    result["tokens"] = meter.used
    result["cost"] = meter.cost()
