"""Reviewing the person's own uncommitted changes (2026-12-18, after "review the current working changes" got a Sonic that could not see a diff): the pure helpers (backend/utils/pr_review.py), the
comparison with GitHub (pr_review_service.read_working_changes), the review of the synced folder (review_working), and the two tools in a turn (read_working_changes for any Code model, review_working_changes
on Claude). No network, model or database: GitHub is the in-memory FakeGitHub, the reviewing model is a script."""
import ast
import pathlib
import re

import pytest

from backend.services import agent_workflow as aw
from backend.services import commit_flow as cf
from backend.services import git_commit as gc
from backend.services import local_workspace as lw
from backend.services import pr_review_service as svc
from backend.tests.fake_github import FakeGitHub
from backend.tests.test_local_edits import run_async
from backend.tests.test_pr_review_service import PRICES, Script, call, drive, entry, good_result, submit, working_changes
from backend.utils import guest_names
from backend.utils import llm_usage, pr_questions, pr_review
from backend.utils.agent_utils import looks_like_edit_request

ROOT = pathlib.Path(__file__).resolve().parents[2]
REPO = "SummonShenron/SAAPP"
APP = "import os\n\ndef greet(name):\n    return 'hi ' + name\n"
APP_NEW = "import os\n\ndef greet(name):\n    return 'hello ' + name\n"


@pytest.fixture(autouse=True)
def _prices(monkeypatch):
    monkeypatch.setattr(llm_usage, "cached_prices", lambda: PRICES)


# ---- the patch ---------------------------------------------------------------------------------------------------------------------------------------

def test_a_change_is_written_as_github_writes_a_patch_without_file_header_lines():
    patch = pr_review.patch_between(APP, APP_NEW)
    assert patch.startswith("@@ ") and "--- " not in patch and "+++ " not in patch
    assert "-    return 'hi ' + name" in patch and "+    return 'hello ' + name" in patch and " def greet(name):" in patch          # context lines carry a leading space


def test_a_new_file_is_all_added_lines_and_identical_text_has_no_patch():
    patch = pr_review.patch_between(None, "a\nb\n")
    assert patch.splitlines() == ["@@ -0,0 +1,2 @@", "+a", "+b"]
    assert pr_review.patch_between(APP, APP) == "" and pr_review.patch_between(None, "") == ""


def test_a_working_entry_has_the_shape_of_a_changed_file_from_github_with_counts_and_a_status():
    modified = pr_review.working_entry("src/app.py", APP, APP_NEW)
    assert (modified["filename"], modified["status"], modified["additions"], modified["deletions"]) == ("src/app.py", "modified", 1, 1)
    added = pr_review.working_entry("src/new.py", None, "x = 1\ny = 2\n")
    assert (added["status"], added["additions"], added["deletions"]) == ("added", 2, 0)
    plan = pr_review.plan_files([modified, added, pr_review.working_entry("README.md", "a\n", "b\n")])
    assert sorted(f["filename"] for f in plan["review"]) == ["src/app.py", "src/new.py"] and plan["context_only"] == ["README.md"]


def test_a_line_that_starts_with_dashes_or_pluses_in_the_code_is_still_counted_as_a_change():
    entry_ = pr_review.working_entry("notes.py", 'x = 1\n', 'x = 1\n--- not a header\n')
    assert (entry_["additions"], entry_["deletions"]) == (1, 0)
    bumped = pr_review.working_entry("loop.js", "--count;\nkeep\n", "++count;\nkeep\n")                  # a deleted "--count;" is "---count;" in the patch, an added "++count;" is "+++count;"
    assert (bumped["additions"], bumped["deletions"]) == (1, 1)


# ---- what read_working_changes returns ------------------------------------------------------------------------------------------------------------------

def changes(**over):
    base = {"branch": "feat/x", "files": [pr_review.working_entry("src/app.py", APP, APP_NEW), pr_review.working_entry("src/new.py", None, "x = 1\n")],
            "skipped": [{"path": "big.bin", "reason": "its copy on GitHub is not text"}], "notes": ["Compared your synced folder with `feat/x` on GitHub."]}
    base.update(over)
    return base


def test_the_list_names_the_branch_every_file_with_its_counts_what_was_not_read_and_how_to_read_one():
    text = pr_review.working_diff_text(changes())
    assert "compared with `feat/x` on GitHub (not a local commit): 2 changed text files" in text
    assert "- src/app.py (modified, +1 -1)" in text and "- src/new.py (added, +1 -0)" in text
    assert "not read: big.bin (its copy on GitHub is not text)" in text and "note: Compared your synced folder" in text and "read_working_changes(path)" in text


def test_one_files_diff_comes_with_its_status_and_the_branch_and_a_long_one_in_parts():
    text = pr_review.working_diff_text(changes(), "src/app.py")
    assert text.startswith("src/app.py (modified, +1 -1), compared with feat/x on GitHub:") and "+    return 'hello ' + name" in text and "(part 1 of 1)" in text
    long = changes(files=[pr_review.working_entry("big.py", None, "line\n" * 6000)])
    assert "(part 1 of 3)" in pr_review.working_diff_text(long, "big.py") and "(part 3 of 3)" in pr_review.working_diff_text(long, "big.py", 3)
    assert "(no more)" in pr_review.working_diff_text(long, "big.py", 9)


def test_a_path_that_is_not_a_changed_file_is_an_error_that_lists_the_ones_that_are():
    text = pr_review.working_diff_text(changes(), "nope.py")
    assert text.startswith("ERROR: nope.py is not among the changed files") and "src/app.py, src/new.py" in text
    assert pr_review.working_diff_text(changes(), "app.py").startswith("ERROR: app.py is not among the changed files")          # a file name alone is not a path: no guessing which one was meant


def test_a_long_list_is_cut_and_says_how_many_more():
    many = changes(files=[pr_review.working_entry(f"f{n}.py", None, "x\n") for n in range(90)], skipped=[], notes=[])
    text = pr_review.working_diff_text(many)
    assert "- f79.py" in text and "- f80.py" not in text and "... and 10 more" in text
    one_over = pr_review.working_diff_text(changes(files=[pr_review.working_entry(f"f{n}.py", None, "x\n") for n in range(81)], skipped=[], notes=[]))
    assert "- f79.py" in one_over and "- f80.py" not in one_over and "... and 1 more" in one_over            # the 81st file is named as missing, never dropped silently
    exactly = pr_review.working_diff_text(changes(files=[pr_review.working_entry(f"f{n}.py", None, "x\n") for n in range(80)], skipped=[], notes=[]))
    assert "- f79.py" in exactly and "more" not in exactly.split("note:")[0].replace("changed text files", "")


# ---- the prompts, the text Sonic is given, the card -----------------------------------------------------------------------------------------------------

def test_the_passes_are_told_they_are_reviewing_uncommitted_changes_and_not_a_pull_request():
    system = pr_review.system_prompt("1. Safety", working=True)
    assert "uncommitted working changes" in system and "a pull request" not in system and "THE CHECKLIST:\n1. Safety" in system
    assert "a pull request like" in pr_review.system_prompt("1. Safety")
    user = pr_review.user_prompt(None, "Working changes on feat/x", None, "- a.py (modified, +1 -1)", "a.py")
    assert user.startswith("The person's uncommitted working changes: Working changes on feat/x") and "Pull request #" not in user and "REVIEW ONLY THE CHANGES IN a.py." in user


def working_result(**over):
    base = good_result(number=None, title="Working changes on feat/x", head="feat/x", working=True, branch="feat/x")
    base.update(over)
    return base


def test_sonic_is_told_it_is_the_working_changes_on_that_branch_and_that_nothing_is_committed():
    text = pr_review.result_text(working_result(branch="feature/a-very-long-branch-name-here"))
    assert text.startswith("REVIEW OF THE PERSON'S WORKING CHANGES on branch feature/a-very-long-branch-name-here") and "nothing is committed or pushed" in text
    assert "PULL REQUEST" not in text.splitlines()[0]


def test_the_working_card_has_no_number_names_the_branch_in_full_and_its_fix_message_says_working_changes():
    long_branch = "feature/a-very-long-branch-name-here"
    card = pr_review.card_data(REPO, None, working_result(branch=long_branch), "claude-haiku-5-5")
    assert (card["kind"], card["number"], card["head"]) == ("working", None, long_branch) and card["review_id"] == f"{REPO.lower()}#working@{long_branch}"
    fix = card["findings"][0]["fix"]
    assert "my working changes" in fix and long_branch in fix and "pull request" not in fix and "as it was when it was reviewed" in fix
    assert looks_like_edit_request([__import__("langchain_core.messages", fromlist=["HumanMessage"]).HumanMessage(content=fix)]) is True
    assert pr_review.card_data(REPO, 7, good_result(), "claude-haiku-5-5")["kind"] == "pr"


@pytest.mark.parametrize("text", [
    "lol review the current working changes please?", "review my changes", "can you look over what I changed", "Code review my uncommitted work", "please review our working tree",
    "check my changes for bugs", "go over the local changes", "audit my working changes", "Review the unstaged diff",
])
def test_these_ask_for_a_review_of_the_persons_own_uncommitted_changes(text):
    assert pr_questions.asks_working_review(text) is True


@pytest.mark.parametrize("text", [
    "review PR 12 with sonic", "review my changes in pull request #4", "what is the weather", "review the document I sent", "please review my essay", "I changed my mind", "can you review the plan",
    "my working hours changed", "", "check the weather", "review this paragraph",
])
def test_these_do_not(text):
    assert pr_questions.asks_working_review(text) is False


@pytest.mark.parametrize("flags,intent", [({"needs_pr_summary": True}, "pr_summary"), ({"needs_github_search": True}, "conversational"), ({}, "conversational")])
def test_a_working_review_request_goes_to_the_tool_agent_and_not_to_the_one_shot_overview(monkeypatch, flags, intent):
    from backend.tests.test_pr_review_service import plan

    seen = []
    monkeypatch.setattr(aw.llm_turns, "note_route", lambda reasons: seen.append(list(reasons)))
    result = plan("lol review the current working changes please?", flags, intent)
    assert "tool_agent" in result["agents"] and "pr_summary" not in result["agents"] and "pr_review" in seen[0]


def test_a_person_who_said_the_talk_is_outside_the_repo_is_not_sent_to_review_working_changes(monkeypatch):
    from langchain_core.messages import HumanMessage

    state = {"username": "jack", "messages": [HumanMessage(content="I am working on another project, not this repo."), HumanMessage(content="review my working changes")]}
    monkeypatch.setattr(aw, "_outside_repo", lambda s: True)
    assert aw._pr_review_wanted(state) is False
    monkeypatch.setattr(aw, "_outside_repo", lambda s: False)
    assert aw._pr_review_wanted(state) is True


# ---- comparing the folder with GitHub -------------------------------------------------------------------------------------------------------------------

def github(**kw):
    files = {"src/app.py": APP, "README.md": "# app\n", "data/blob.bin": "binary-ish\n"}
    files.update(kw.pop("files", {}))
    fake = FakeGitHub(repo="owner/app", files=files, **kw)
    fake.add_branch("feat/x")
    return fake


def texts_of(mapping, notes=None):
    asked = []

    def texts_for(branch):
        asked.append(branch)
        return dict(mapping), list(notes or [])

    texts_for.asked = asked
    return texts_for


def test_the_branch_the_folder_is_on_is_the_one_it_is_compared_with_and_each_change_becomes_a_patch():
    fake = github()
    texts = texts_of({"src/app.py": APP_NEW, "src/brand_new.py": "x = 1\n"}, ["1 file left out: secrets"])
    found = svc.read_working_changes(fake, "owner/app", "feat/x", texts)
    assert texts.asked == ["feat/x"] and found["branch"] == "feat/x"
    by = {f["filename"]: f for f in found["files"]}
    assert (by["src/app.py"]["status"], by["src/app.py"]["additions"], by["src/app.py"]["deletions"]) == ("modified", 1, 1)
    assert (by["src/brand_new.py"]["status"], by["src/brand_new.py"]["additions"]) == ("added", 1)
    assert found["notes"] == ["1 file left out: secrets"] and found["skipped"] == []


def test_a_branch_that_is_not_on_github_falls_back_to_the_default_branch_and_says_so():
    fake = github()
    texts = texts_of({"src/app.py": APP_NEW})
    for hint in ("local-only-branch", None, ""):
        texts.asked.clear()
        found = svc.read_working_changes(fake, "owner/app", hint, texts)
        assert texts.asked == ["main"] and found["branch"] == "main"
    named = svc.read_working_changes(fake, "owner/app", "local-only-branch", texts)
    assert any("`local-only-branch` is not on GitHub yet" in n and "`main`" in n for n in named["notes"])
    assert not any("is not on GitHub yet" in n for n in svc.read_working_changes(fake, "owner/app", None, texts)["notes"])


def test_a_file_whose_only_difference_is_its_line_endings_is_not_a_change():
    fake = github()
    crlf = APP.replace("\n", "\r\n")
    found = svc.read_working_changes(fake, "owner/app", "feat/x", texts_of({"src/app.py": crlf, "src/other.py": "y = 2\n"}))
    assert [f["filename"] for f in found["files"]] == ["src/other.py"]


def test_a_change_to_a_file_that_is_not_text_on_github_is_named_as_not_read_and_the_rest_is_reviewed():
    fake = github()
    fake.blobs[fake.trees[fake.commits[fake.branches["feat/x"]]["tree"]]["data/blob.bin"][1]] = b"\xff\xfe\x00binary"
    found = svc.read_working_changes(fake, "owner/app", "feat/x", texts_of({"data/blob.bin": "text now\n", "src/app.py": APP_NEW}))
    assert [f["filename"] for f in found["files"]] == ["src/app.py"]
    assert found["skipped"] == [{"path": "data/blob.bin", "reason": "its copy on GitHub is not text"}]


def test_no_more_than_the_limit_of_changed_files_are_read_and_the_rest_are_named():
    fake = github()
    many = {f"new/f{n:03d}.py": "x = 1\n" for n in range(svc.MAX_WORKING_FILES + 5)}
    found = svc.read_working_changes(fake, "owner/app", "feat/x", texts_of(many))
    assert len(found["files"]) == svc.MAX_WORKING_FILES and len(found["skipped"]) == 5
    assert all("limit of 60" in s["reason"] for s in found["skipped"]) and found["skipped"][0]["path"] == "new/f060.py"


def test_nothing_that_differs_is_an_error_in_words_and_so_is_a_github_that_cannot_be_read():
    fake = github()
    with pytest.raises(svc.ReviewError, match="no text changes compared with `feat/x` on GitHub, so there is nothing to review"):
        svc.read_working_changes(fake, "owner/app", "feat/x", texts_of({"src/app.py": APP}))
    with pytest.raises(svc.ReviewError, match="no text changes"):
        svc.read_working_changes(fake, "owner/app", "feat/x", texts_of({}))
    broken = github()
    broken.fail["GET /repos/owner/app"] = (403, "Resource not accessible")
    with pytest.raises(svc.ReviewError) as caught:
        svc.read_working_changes(broken, "owner/app", "feat/x", texts_of({"src/app.py": APP_NEW}))
    assert "Resource not accessible" not in str(caught.value) and str(caught.value)


def test_a_folder_compared_with_a_branch_github_cannot_read_stops_in_words():
    fake = github()
    fake.fail["GET /repos/owner/app/git/ref"] = (500, "boom")
    with pytest.raises(svc.ReviewError):
        svc.read_working_changes(fake, "owner/app", "feat/x", texts_of({"src/app.py": APP_NEW}))


# ---- the review of the folder -----------------------------------------------------------------------------------------------------------------------------

PURGE = "\n".join(["import re", "", "def base_name(name):", "    name = name.strip()", "    name = re.sub(r'copy', '', name)", "    return name"])


def folder_changes(branch="feat/x", **over):
    base = {"branch": branch, "files": [pr_review.working_entry("backend/purge.py", None, PURGE + "\n")], "skipped": [{"path": "big.bin", "reason": "its copy on GitHub is not text"}], "notes": ["a note"]}
    base.update(over)
    return base


@run_async
async def test_the_folder_is_reviewed_pass_by_pass_with_the_findings_checked_against_the_folder_as_it_is(tmp_path):
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend" / "purge.py").write_text(PURGE, encoding="utf-8")
    llm = Script({"backend/purge.py": [[call("read_diff", path="backend/purge.py")], [submit("backend/purge.py", 5, "name = re.sub(r'copy', '', name)"), ]]})
    result = await svc.review_working(llm, "claude-haiku-5-5", REPO, tmp_path, folder_changes())
    assert result["working"] is True and result["branch"] == "feat/x" and result["number"] is None and result["title"] == "Working changes on feat/x"
    assert result["reviewed"] == ["backend/purge.py"] and [f["line"] for f in result["findings"]] == [5]
    assert result["skipped"] == [{"path": "big.bin", "reason": "its copy on GitHub is not text"}]
    assert "a note" in result["not_checked"] and any("compared with GitHub's copy of the branch rather than with a local commit" in n for n in result["not_checked"])
    assert all("uncommitted working changes" in m for m in llm.first_messages)                     # the pass was told what it is reviewing
    assert not any("pull request" in m.lower().replace("a pull request like", "") for m in llm.first_messages)


@run_async
async def test_a_quote_that_is_not_in_the_folder_is_dropped_and_a_dismissed_finding_is_hidden(tmp_path):
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend" / "purge.py").write_text(PURGE, encoding="utf-8")
    invented = Script({"backend/purge.py": [[submit("backend/purge.py", 5, "this line does not exist anywhere")]]})
    dropped = await svc.review_working(invented, "claude-haiku-5-5", REPO, tmp_path, folder_changes())
    assert dropped["findings"] == [] and dropped["dropped_unverified"] == 1
    real = Script({"backend/purge.py": [[submit("backend/purge.py", 5, "name = re.sub(r'copy', '', name)")]]})
    first = await svc.review_working(real, "claude-haiku-5-5", REPO, tmp_path, folder_changes())
    ident = pr_review.finding_id(REPO, first["findings"][0])
    hidden = await svc.review_working(Script({"backend/purge.py": [[submit("backend/purge.py", 5, "name = re.sub(r'copy', '', name)")]]}), "claude-haiku-5-5", REPO, tmp_path, folder_changes(), dismissed={ident})
    assert hidden["findings"] == [] and hidden["suppressed"] == 1


@run_async
async def test_changes_with_no_source_file_to_review_cost_nothing_and_say_what_was_left_out(tmp_path):
    llm = Script({})
    result = await svc.review_working(llm, "claude-haiku-5-5", REPO, tmp_path, folder_changes(files=[pr_review.working_entry("README.md", "a\n", "b\n")]))
    assert result["reviewed"] == [] and result["context_only"] == ["README.md"] and llm.first_messages == [] and result["working"] is True


# ---- the two tools in a turn ------------------------------------------------------------------------------------------------------------------------------

@run_async
async def test_the_review_tool_compares_the_synced_folder_with_the_branch_the_page_reported_and_shows_a_working_card(monkeypatch):
    seen = await drive(monkeypatch, tool="review_working_changes", question="lol review the current working changes please?")
    assert seen["compared"][0]["repo"] and seen["compared"][0]["branch_hint"] == "feat/x"
    assert seen["ran"][0]["root"].replace("\\", "/") == "/synced/folder" and seen["ran"][0]["branch"] == "feat/x" and seen["ran"][0]["budget_usd"] == pr_review.BUDGET_USD
    assert seen["observations"][0].startswith("REVIEW OF THE PERSON'S WORKING CHANGES on branch feat/x")
    name, data = seen["emit"].await_args_list[-1].args
    assert name == "pr_review_card" and data["kind"] == "working" and data["number"] is None and data["head"] == "feat/x"
    counts = {k: v for c in seen["counts"] for k, v in c.items()}
    assert counts["pr_review_working"] == 1 and counts["pr_review_run"] == 1 and counts["pr_review_card_shown"] == 1


@run_async
async def test_a_pull_request_review_is_not_counted_as_a_working_review_and_the_other_way_round(monkeypatch):
    pull = await drive(monkeypatch)
    assert not any("pr_review_working" in c for c in pull["counts"]) and pull["ran"] == [] and pull["compared"] == []
    own = await drive(monkeypatch, tool="review_working_changes")
    assert own["called"] == []


@run_async
async def test_the_working_review_is_offered_with_the_read_tool_and_the_read_tool_alone_to_a_model_that_is_not_claude(monkeypatch):
    seen = await drive(monkeypatch)
    assert "review_working_changes" in seen["tools"] and "read_working_changes" in seen["tools"]
    other = await drive(monkeypatch, tool_model="gemini")
    assert "read_working_changes" in other["tools"] and "review_working_changes" not in other["tools"]


@pytest.mark.parametrize("kw", [{"folder": False}])
@run_async
async def test_with_no_connected_folder_neither_tool_is_offered_and_a_call_says_so(monkeypatch, kw):
    seen = await drive(monkeypatch, tool="review_working_changes", **kw)
    assert "review_working_changes" not in seen["tools"] and "read_working_changes" not in seen["tools"]
    assert seen["observations"][0].startswith("ERROR: no folder is connected") and seen["ran"] == [] and seen["compared"] == []


@run_async
async def test_the_shared_guest_is_neither_offered_the_working_tools_nor_allowed_to_run_them(monkeypatch):
    guest = sorted(guest_names.GUEST_USERNAMES)[0]
    seen = await drive(monkeypatch, username=guest, calls=[("review_working_changes", {}), ("read_working_changes", {})])
    assert "review_working_changes" not in seen["tools"] and "read_working_changes" not in seen["tools"]
    assert all(o.startswith("ERROR") for o in seen["observations"]) and seen["ran"] == [] and seen["compared"] == []


@run_async
async def test_a_person_whose_code_model_is_not_claude_is_refused_the_review_in_words_that_name_the_working_read_tool(monkeypatch):
    seen = await drive(monkeypatch, tool="review_working_changes", tool_model="gemini")
    assert seen["observations"][0].startswith("ERROR: a review is run by Claude") and "read_working_changes" in seen["observations"][0] and "read_pull_request" not in seen["observations"][0]
    assert seen["ran"] == [] and seen["compared"] == [] and {"pr_review_refused": 1} in seen["counts"]


@run_async
async def test_with_no_review_model_on_the_server_the_working_review_is_refused_without_naming_a_pull_request(monkeypatch):
    seen = await drive(monkeypatch, tool="review_working_changes", llm_built=False)
    assert "review_working_changes" not in seen["tools"] and "not available on this server" in seen["observations"][0] and "pull request" not in seen["observations"][0] and seen["ran"] == []


@run_async
async def test_the_stronger_model_is_used_for_working_changes_only_when_the_person_asked_for_it(monkeypatch):
    plain = await drive(monkeypatch, tool="review_working_changes", args={"strong": True})
    assert plain["ran"][0]["budget_usd"] == pr_review.BUDGET_USD and True not in plain["built"]
    asked = await drive(monkeypatch, tool="review_working_changes", args={"strong": True}, question="review my working changes with the stronger model please")
    assert asked["ran"][0]["budget_usd"] == pr_review.STRONG_BUDGET_USD and True in asked["built"]


@run_async
async def test_findings_the_person_dismissed_before_are_handed_to_the_working_review(monkeypatch):
    from backend.tests.fake_runner_db import FakeDB
    from backend.utils import pr_review_dismissals as dis

    db = FakeDB()
    repo = (await drive(monkeypatch, tool="review_working_changes"))["compared"][0]["repo"]
    dis.dismiss(db, "jack", repo, "0123456789abcdef")
    monkeypatch.setattr("backend.utils.db_utils.get_db", lambda: db)
    seen = await drive(monkeypatch, tool="review_working_changes")
    assert seen["ran"][0]["dismissed"] == {"0123456789abcdef"}


@pytest.mark.parametrize("problem,expect", [
    (svc.ReviewError("Your synced folder has no text changes compared with `feat/x` on GitHub, so there is nothing to review."), "ERROR: Your synced folder has no text changes"),
    (RuntimeError("mongodb://user:password@host"), "ERROR: the review could not be completed"),
])
@run_async
async def test_a_comparison_that_fails_is_said_in_words_without_its_own_text_and_counted(monkeypatch, problem, expect):
    seen = await drive(monkeypatch, tool="review_working_changes", changes=problem)
    assert seen["observations"][0].startswith(expect) and "password" not in seen["observations"][0] and seen["ran"] == [] and {"pr_review_failed": 1} in seen["counts"]


@run_async
async def test_the_read_tool_lists_the_changes_then_one_diff_and_compares_with_github_only_once_for_the_turn(monkeypatch):
    seen = await drive(monkeypatch, calls=[("read_working_changes", {}), ("read_working_changes", {"path": "backend/purge.py"}), ("review_working_changes", {})],
                       changes=working_changes(files=[pr_review.working_entry("backend/purge.py", None, "x = 1\n")]))
    listing, one, review = seen["observations"]
    assert "WORKING CHANGES" in listing and "- backend/purge.py (added, +1 -0)" in listing
    assert one.startswith("backend/purge.py (added, +1 -0), compared with feat/x on GitHub:") and "+x = 1" in one
    assert review.startswith("REVIEW OF THE PERSON'S WORKING CHANGES") and len(seen["compared"]) == 1


@run_async
async def test_the_read_tool_says_so_when_nothing_differs_or_github_cannot_be_read_and_never_runs_a_model(monkeypatch):
    seen = await drive(monkeypatch, tool="read_working_changes", changes=svc.ReviewError("Your synced folder has no text changes compared with `feat/x` on GitHub, so there is nothing to review."))
    assert seen["observations"][0].startswith("ERROR: Your synced folder has no text changes") and seen["ran"] == []
    broken = await drive(monkeypatch, tool="read_working_changes", changes=RuntimeError("token ghp_secret"))
    assert broken["observations"][0].startswith("ERROR: the working changes could not be compared") and "ghp_secret" not in broken["observations"][0]


# ---- the lists that must agree, and what is logged ------------------------------------------------------------------------------------------------------

def test_the_working_tools_are_in_every_list_the_review_tool_is_in():
    from backend.services import native_loop, native_tools
    from backend.utils import code_outcomes

    for name in ("read_working_changes", "review_working_changes"):
        assert name in native_tools.REGISTRY and name in aw._REPO_SOURCE_TOOLS and name in aw._REPO_ONLY_TOOLS and name in code_outcomes.REPO_TOOLS
        assert f"{name}: 'code'" in (ROOT / "local" / "src" / "components" / "stepKinds.ts").read_text(encoding="utf-8")
    assert "review_working_changes" in native_loop._SOLO_TOOLS and "read_working_changes" not in native_loop._SOLO_TOOLS
    assert "strong" in native_tools.REGISTRY["review_working_changes"]["properties"] and not native_tools.REGISTRY["review_working_changes"].get("required")


def test_the_new_counter_is_declared_recorded_and_the_read_tool_is_not_treated_as_other_peoples_text():
    from backend.utils import self_counters

    assert "pr_review_working" in self_counters.PR_REVIEW_KEYS and "pr_review_working" in self_counters.KEYS
    source = (ROOT / "backend" / "services" / "agent_workflow.py").read_text(encoding="utf-8")
    assert 'counts["pr_review_working"] = 1' in source
    untrusted = re.search(r"_UNTRUSTED_CONTENT_TOOLS\s*=\s*frozenset\(\{(.*?)\}\)", source, re.S).group(1)
    assert "read_working_changes" not in untrusted and "review_working_changes" not in untrusted


def test_what_the_working_tools_log_is_only_counts_and_exception_names():
    source = (ROOT / "backend" / "services" / "agent_workflow.py").read_text(encoding="utf-8")
    start = source.index("working_cache: dict = {}")
    body = source[start: source.index("choice_asks = {", start)]
    lines = [l for l in body.splitlines() if "logger." in l]
    assert len(lines) >= 3
    for line in lines:
        assert "len(result" in line or "type(error).__name__" in line, line
    service = (ROOT / "backend" / "services" / "pr_review_service.py").read_text(encoding="utf-8")
    for line in (l for l in service.splitlines() if "logger." in l):
        assert not re.search(r"\b(path|branch|patch|text|title|claim|quote)\b\s*[,)]", line.split('"', 2)[-1]), line


# ---- the commit tool's own comparison, offered to the review -------------------------------------------------------------------------------------------

def test_the_working_files_are_the_synced_folders_text_of_what_differs_from_the_branch_on_github_and_nothing_else():
    fake = FakeGitHub(repo=REPO, files={"src/app.py": APP, "README.md": "# app\n"})
    fake.add_branch("feat/x")
    lw.apply_sync("jack-wc", "demo", [{"path": "src/app.py", "content": APP_NEW}, {"path": "README.md", "content": "# app\n"}, {"path": "src/brand_new.py", "content": "x = 1\n"},
                                      {"path": ".env", "content": "SECRET=1\n"}], [], True)
    texts, notes = cf.working_files("jack-wc", fake, REPO, "feat/x")
    assert texts == {"src/app.py": APP_NEW, "src/brand_new.py": "x = 1\n"}                         # README.md is unchanged; a secrets file is never read
    assert ".env" not in texts and any(n.startswith("Compared your synced folder with `feat/x` on GitHub.") for n in notes)


def test_a_person_with_no_connected_folder_gets_an_error_in_words_and_not_an_empty_review():
    fake = FakeGitHub(repo=REPO, files={"src/app.py": APP})
    with pytest.raises(gc.GitCommitError):
        cf.working_files("nobody-here", fake, REPO, "main")


def test_a_branch_name_from_the_page_is_cleaned_and_a_junk_one_is_refused_in_words_before_github_is_asked():
    fake = github()
    texts = texts_of({"src/app.py": APP_NEW})
    assert svc.read_working_changes(fake, "owner/app", "  feat/x  ", texts)["branch"] == "feat/x"
    calls_before = len(fake.calls)
    for junk in ("bad..name", "feat/x/", "a b", "x@{1}", "-rm"):
        with pytest.raises(svc.ReviewError, match="is not a branch name GitHub accepts"):
            svc.read_working_changes(fake, "owner/app", junk, texts)
    assert texts.asked == ["feat/x"] and len(fake.calls) > calls_before                      # only repo_info was asked for the junk ones, no branch was looked up


@run_async
async def test_a_pull_request_number_in_a_working_review_call_changes_nothing(monkeypatch):
    seen = await drive(monkeypatch, tool="review_working_changes", args={"number": 7})
    name, data = seen["emit"].await_args_list[-1].args
    assert data["kind"] == "working" and data["number"] is None and seen["called"] == [] and len(seen["ran"]) == 1
