import asyncio
import functools
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from langchain_core.messages import HumanMessage

from backend.services import agent_workflow as aw


def run_async(fn):
    """Runs an async test function synchronously, avoiding a pytest-asyncio dependency."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        return asyncio.run(fn(*args, **kwargs))
    return wrapper


def _http_response(status_code, json_data=None, text=""):
    resp = Mock()
    resp.status_code = status_code
    resp.json = Mock(return_value=json_data or {})
    resp.text = text
    return resp


@run_async
async def test_pr_summarizer_resolves_repo_from_an_earlier_correction_turn(monkeypatch):
    """Regression: the old behavior joined ALL history into one string and searched once,
    which returns the FIRST (earliest) repo mention, not the most recent — backwards for a
    "no wait, I meant a different repo" correction. This must now resolve to the later one."""
    monkeypatch.setenv("GITHUB_TOKEN", "fake-token")
    files_resp = _http_response(200, [{"filename": "app.py", "status": "modified", "patch": "@@ -1 +1 @@"}])
    pr_direct_resp = _http_response(200, {"number": 3})

    requested_urls = []

    def fake_requests_get(url, headers=None, params=None, **kwargs):
        requested_urls.append(url)
        if "/repos/owner/second-repo/pulls/3" in url and "files" not in url:
            return pr_direct_resp
        if url.endswith("/repos/owner/second-repo/pulls/3/files"):
            return files_resp
        return _http_response(404, {}, "not found")

    monkeypatch.setattr(aw.requests, "get", fake_requests_get)
    monkeypatch.setattr(aw.lite_llm, "ainvoke", AsyncMock(return_value=SimpleNamespace(content="Looks good.")))

    state = {
        "username": "jack",
        "messages": [
            HumanMessage(content="look at owner/first-repo"),
            HumanMessage(content="actually never mind, look at owner/second-repo instead"),
            HumanMessage(content="review PR #3"),
        ],
    }

    await aw.pr_summarizer_node(state)

    assert any("owner/second-repo" in url for url in requested_urls)
    assert not any("owner/first-repo" in url for url in requested_urls)


@run_async
async def test_pr_summarizer_resolves_pr_number_from_an_earlier_turn(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "fake-token")
    files_resp = _http_response(200, [{"filename": "app.py", "status": "modified", "patch": "@@ -1 +1 @@"}])
    pr_direct_resp = _http_response(200, {"number": 7})

    requested_urls = []

    def fake_requests_get(url, headers=None, params=None, **kwargs):
        requested_urls.append(url)
        if url.endswith("/repos/SummonShenron/SAAPP/pulls/7") :
            return pr_direct_resp
        if url.endswith("/repos/SummonShenron/SAAPP/pulls/7/files"):
            return files_resp
        return _http_response(404, {}, "not found")

    monkeypatch.setattr(aw.requests, "get", fake_requests_get)
    monkeypatch.setattr(aw.lite_llm, "ainvoke", AsyncMock(return_value=SimpleNamespace(content="Looks good.")))

    state = {
        "username": "jack",
        "messages": [
            HumanMessage(content="review PR #7"),
            HumanMessage(content="any concerns with it?"),
        ],
    }

    result = await aw.pr_summarizer_node(state)

    assert any("/pulls/7/files" in url for url in requested_urls)
    assert "Could not locate" not in result.get("content_to_format", "")


@pytest.mark.parametrize("earlier,expected", [
    (["here is the plan:\n1. move the header\n2. the first draft of the styles"], None),          # a numbered list and "first" name no pull request
    (["### PR Review Summary for SummonShenron/SAAPP #7\n\n1. one note"], 7),
    (["open https://github.com/SummonShenron/SAAPP/pull/7", "thanks, 3 more things"], 7),
    (["Issue #12 is still failing", "the issues #4 asks about"], None),                          # an issue's number is not a pull request's
    (["I opened #7 for issue #12"], 7),
    (["### PR Review Summary for SummonShenron/SAAPP #7\n\nThis follows up on PR 5."], 7),          # the heading, not a pull request the notes mention
])
def test_an_earlier_message_picks_a_pull_request_only_when_it_names_one(monkeypatch, earlier, expected):
    monkeypatch.setenv("GITHUB_TOKEN", "fake-token")
    requested_urls = []

    def fake_requests_get(url, headers=None, params=None, **kwargs):
        requested_urls.append(url)
        if url.endswith("/files"):
            return _http_response(200, [{"filename": "app.py", "status": "modified", "patch": "@@ -1 +1 @@"}])
        return _http_response(200, {"number": 7})

    monkeypatch.setattr(aw.requests, "get", fake_requests_get)
    monkeypatch.setattr(aw.lite_llm, "ainvoke", AsyncMock(return_value=SimpleNamespace(content="Looks good.")))
    state = {"username": "jack", "messages": [HumanMessage(content=c) for c in [*earlier, "any concerns with it?"]]}

    result = asyncio.run(aw.pr_summarizer_node(state))

    if expected is None:
        assert "Could not locate" in result["content_to_format"] and not requested_urls, requested_urls
    else:
        assert any(url.endswith(f"/pulls/{expected}/files") for url in requested_urls), requested_urls
