"""list_repo_tree says when it is not showing every file (backend/utils/repo_listing.py). The paths are made up."""
import asyncio
from unittest.mock import AsyncMock

import pytest

from backend.services import agent_workflow as aw
from backend.services import native_loop
from backend.services import repo_checkout as rc
from backend.tests.test_tool_agent_node import _setup_github_repo, _state
from backend.utils import repo_listing

PATHS = [f"backend/utils/module_{n:04}.py" for n in range(1600)]


def test_a_list_that_fits_is_left_as_it_is():
    assert repo_listing.listing(PATHS[:3], 6000) == "\n".join(PATHS[:3])
    exact = "\n".join(PATHS[:10])
    assert repo_listing.listing(PATHS[:10], len(exact)) == exact
    assert repo_listing.listing([], 6000) == ""


@pytest.mark.parametrize("most", [400, 1000, 6000, 6001, 6017])
def test_a_longer_list_says_first_how_many_there_are_and_shows_only_whole_paths_within_the_limit(most):
    note, *shown = repo_listing.listing(PATHS, most).split("\n")
    assert note.startswith(f"[NOT the whole list: {len(shown)} of 1600 files are shown") and "find_file" in note and "search_literal" in note
    assert shown == PATHS[:len(shown)]
    size = len("\n".join([note, *shown]))
    assert size <= most and size + len(PATHS[0]) + 1 > most - 4          # as many as fit (the counts in the note can be a few characters shorter than reserved)


def test_paths_that_arrive_out_of_order_are_shown_in_path_order():
    mixed = ["docs/b.md", "app.py", "runner/c.py", "backend/a.py", "README.md"]          # a folder on disk is walked like this, not by name
    assert repo_listing.listing(mixed, 6000).split("\n") == sorted(mixed)
    note, *shown = repo_listing.listing(PATHS[::-1], 1000).split("\n")
    assert "in path order" in note and shown == PATHS[:len(shown)] and shown


def test_what_the_model_is_sent_is_not_cut_again(monkeypatch):
    monkeypatch.setenv("TOOL_AGENT_ENGINE", "native")
    monkeypatch.setattr(aw, "fetch_and_extract_checkout", lambda *a, **k: (_ for _ in ()).throw(rc.RepoCheckoutError("x")))
    _setup_github_repo(monkeypatch, tree_items=[{"type": "blob", "path": path, "size": 1, "sha": "s"} for path in PATHS])
    monkeypatch.setattr(aw, "safe_emit_event", AsyncMock())
    seen = {}

    async def fake_run(**kwargs):
        seen["result"] = await kwargs["act"]({"tool_action": "list_repo_tree", "args": {}})
        return {"final_answer": "done", "attempts": [], "show_work": False}

    monkeypatch.setattr(aw.native_loop, "run", fake_run)
    asyncio.run(aw.tool_agent_node(_state("what files are in the repo?")))
    assert seen["result"].startswith("[NOT the whole list: ") and "of 1600 files" in seen["result"]
    assert native_loop._clip(seen["result"], "list_repo_tree") == seen["result"]
