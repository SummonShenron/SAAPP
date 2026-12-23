import pytest


class _RealEmbeddingCallBlocked(RuntimeError):
    pass


@pytest.fixture(autouse=True)
def block_real_embedding_calls(monkeypatch):
    """Global safety net for embeddings, mirroring block_real_llm_calls below. The fixture this
    replaced patched langchain_google_genai.GoogleGenerativeAIEmbeddings directly, but
    embedding_utils.py already imports that class into its own module namespace at import time
    (`from langchain_google_genai import GoogleGenerativeAIEmbeddings`) — patching the original
    module's attribute afterward never reaches that already-bound local reference, so this suite
    was structurally unprotected against a real, billed embedding call the moment any code path
    called embed_text() without separately mocking it. Confirmed live, not hypothetical: a real
    GOOGLE_API_KEY is present in .env. Patching _get_embeddings_client directly is the actual
    choke point every embed_text() call goes through regardless of which module imported it —
    same reasoning as _ensure_initialized below."""
    def _blocked():
        raise _RealEmbeddingCallBlocked(
            "A test attempted a real, billed Gemini embedding API call instead of mocking it — "
            "this is blocked on purpose. Mock the specific module's own embed_text reference "
            "(e.g. monkeypatch.setattr(my_module, 'embed_text', fake_fn), the pattern every "
            "existing test in this suite already uses) instead of letting it fall through to a "
            "real network call."
        )
    monkeypatch.setattr("backend.utils.embedding_utils._get_embeddings_client", _blocked)


class _RealDBCallBlocked(RuntimeError):
    pass


@pytest.fixture(autouse=True)
def no_real_robots_files(monkeypatch):
    """read_url and the browser fetch a site's robots.txt before a page (url_reader.robots_refusal): a test would reach the real network for it. The tests of that check turn it back on with a faked fetch."""
    monkeypatch.setenv("ROBOTS_CHECK", "off")


@pytest.fixture(autouse=True)
def block_real_db_calls(monkeypatch):
    """Global safety net for MongoDB, same family as block_real_embedding_calls above. get_db()
    (backend/utils/db_utils.py) constructs a real MongoClient directly whenever USE_DB=true — and
    confirmed live in this repo's own .env, it is. Every consuming module does
    `from backend.utils.db_utils import get_db`, binding its own separate reference at import
    time, so patching db_utils.get_db itself would never reach those already-bound references —
    the same gotcha already fixed above for LLM/embedding calls. The actual choke point is the
    MongoClient name get_db() resolves from db_utils.py's OWN module globals at call time;
    patching that blocks every get_db() call regardless of which module holds a reference to it.
    Also resets the module-level _client cache each test, since one real connection would
    otherwise be cached and silently reused by every later test for the rest of the process."""
    monkeypatch.setattr("backend.utils.db_utils._client", None)

    def _blocked(*args, **kwargs):
        raise _RealDBCallBlocked(
            "A test attempted a real MongoDB connection via get_db() instead of mocking it — "
            "this is blocked on purpose. Mock the specific module's own get_db reference (e.g. "
            "monkeypatch.setattr(my_module, 'get_db', lambda: fake_db_or_None), the pattern most "
            "existing tests in this suite already use) instead of letting it fall through to a "
            "real database."
        )

    monkeypatch.setattr("backend.utils.db_utils.MongoClient", _blocked)


class _RealLLMCallBlocked(RuntimeError):
    pass


@pytest.fixture(autouse=True)
def block_real_llm_calls(monkeypatch):
    """Global safety net: makes it structurally impossible for a test to make a real, billed
    call to the Gemini API, regardless of whether that specific test remembers to mock its own
    LLM call. Every real call path in this app (llm, lite_llm, lite_llm_deep, stream_llm,
    embedded_llm, and everything get_chat_llm/get_stream_llm return) is a models.LazyLLM
    instance, and every one of them funnels through _ensure_initialized() before ever
    constructing a real client — patching it here at the class level is one choke point that
    covers all of them. A test that already replaces an instance's own .ainvoke/.invoke (the
    normal pattern throughout this suite) never reaches this at all, since that replacement
    shadows the class method entirely — this only fires for a call this suite forgot to mock."""
    def _blocked(self):
        # Mirrors the real method's own guard: a test that pre-sets ._real_llm to a fake client
        # directly (test_models.py's own LazyLLM unit tests do exactly this, to exercise
        # invoke/ainvoke/astream's graceful-degradation logic without a real client) must still
        # work unchanged — only an attempt to build a REAL client for the first time is blocked.
        if self._real_llm is None and not self.dev_mode:
            raise _RealLLMCallBlocked(
                "A test attempted a real, billed Gemini API call instead of mocking its LLM — "
                "this is blocked on purpose. Mock the specific .ainvoke()/.invoke() call this "
                "test actually exercises (see existing tests in this suite for the pattern) "
                "instead of letting it fall through to a real network call."
            )

    monkeypatch.setattr("backend.models.models.LazyLLM._ensure_initialized", _blocked)


@pytest.fixture(autouse=True)
def no_real_diff_reviews(monkeypatch):
    """The second reading of an applied change (backend/utils/diff_review.py) is a real Haiku call whenever a Claude key is configured, and a dev machine has one in its .env. The block above covers
    Gemini only, so this keeps every test from billing a review by accident: reviews are off, and the tests of the reviewer turn them on with a fake model of their own."""
    monkeypatch.setattr("backend.utils.diff_review.ENABLED", False)


@pytest.fixture(autouse=True)
def isolate_local_workspace_dir(monkeypatch, tmp_path):
    """Points the local-folder snapshot store at a per-test temp directory, so no test can ever
    read (or leave behind) a real snapshot in the system temp dir."""
    monkeypatch.setattr("backend.services.local_workspace.WORKSPACE_BASE_DIR", tmp_path / "local_workspaces")


@pytest.fixture(autouse=True)
def isolate_user_settings(monkeypatch, tmp_path_factory):
    """Every agent turn now looks up the requesting user's own GitHub token, which is a read of their
    settings record, and each such lookup is audited. Without this default, any test that runs the
    agent would reach for real MongoDB (blocked above) or a real settings file. Tests that exercise
    the settings store or the audit trail patch these themselves, and their patch wins."""
    # Its own temp directory (not inside tmp_path), so tests that assert tmp_path stays empty still hold.
    settings_dir = tmp_path_factory.mktemp("user_settings")
    monkeypatch.setattr("backend.utils.user_settings_utils.get_db", lambda: None)
    monkeypatch.setattr("backend.utils.user_settings_utils.DATA_DIR", str(settings_dir))
    monkeypatch.setattr("backend.utils.github_audit.get_db", lambda: None)


@pytest.fixture(autouse=True)
def clear_facts_cache_between_tests():
    """The saved-facts list is cached in memory per user (backend/utils/memory_utils.py); a list cached by one test must never reach the next."""
    from backend.utils import memory_utils

    memory_utils.clear_facts_cache()
    yield
    memory_utils.clear_facts_cache()


@pytest.fixture(autouse=True)
def background_index_builds_never_outlive_their_test(block_real_embedding_calls, block_real_db_calls, block_real_llm_calls):
    """The leanings and experiences indexes are built by background threads (backend/utils/leanings.py and experiences.py `warm`), and a turn that finds an entry missing starts one. A test
    that reaches that code starts a thread, and a daemon thread is not stopped when the test ends: it keeps embedding after this file's block_real_* fixtures have been undone, so its calls land
    in a LATER test's setup, where nothing blocks them. With the fake key that is a failed call and a stack trace in the log (seen 2026-10-27, traced to these two threads); with a real key in .env
    it would be real, billed embedding calls. It takes the block fixtures as arguments ON PURPOSE: a fixture is torn down before the ones it depends on, so this waits for the threads while the
    blocks are still in place, and a thread that is still going finds its embedding calls refused, finishes at once, and is waited for here. (Declaring only an order by where it sits in this file does
    not work: autouse fixtures are not set up in the order they are written, and the first version of this one ran after the blocks were gone.)"""
    yield
    import threading

    for thread in threading.enumerate():
        if thread.name in ("leanings-index", "experiences-index") and thread.is_alive():
            thread.join(timeout=15)


@pytest.fixture(autouse=True)
def fresh_rate_limits():
    """Each test starts with no requests counted against it (backend/tests/import_app.py says why)."""
    from backend.tests.import_app import forget_rate_limits

    forget_rate_limits()


@pytest.fixture(autouse=True)
def scripted_tool_agent_model(monkeypatch):
    """The tool agent runs on the native loop (the old ReAct loop is gone). The Gemini models the tool agent uses by default answer through ScriptedDecisionLLM, so a test that
    scripts aw.lite_llm.ainvoke drives the loop and no test can reach a real model through the tool agent. (tool_agent_llm itself is untouched: a test of which model it picks still sees the real choice.)"""
    from backend.services import agent_workflow as aw

    from backend.tests.legacy_loop import ScriptedDecisionLLM, reset

    reset()
    scripted = ScriptedDecisionLLM()
    monkeypatch.setattr(aw.lite_llm, "ainvoke_tools", scripted.ainvoke_tools, raising=False)
    monkeypatch.setattr(aw.lite_llm_deep, "ainvoke_tools", scripted.ainvoke_tools, raising=False)


class _RealNetworkCallBlocked(RuntimeError):
    pass


_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1", "[::1]", "testserver"}


@pytest.fixture(autouse=True)
def block_real_network_calls(monkeypatch):
    """Global safety net for the internet, same family as the model, embedding and database blocks above. A test that fakes `requests.post` but forgets the call that follows it (a PUT to GitHub's merge
    endpoint, found 2026-11-20) quietly sends a REAL request: it passes while the machine is online, the service answers 401 to the fake token and the code carries on, and it fails the moment the machine is
    offline, so a green run can depend on the network. The choke points are the places each web library really sends from: `requests`' adapter, `httpx`'s transports (the Gemini and Claude libraries send
    through these) and `aiohttp`'s session. Anything not aimed at this machine is refused. A test that replaces `requests.get`, `post`, `put` and so on (the normal pattern in this suite), or hands
    `httpx` a mock transport, never reaches them. Calls to localhost are left alone (some tests talk to a server they start themselves).

    WHY httpx and aiohttp (2026-12-14). Only `requests` was covered, and the knowledge graph builds its own Gemini client (local_function_app extract_relationships), so approving a card in a test sent
    real requests to Google: refused with the fake key, billed with a real one, and slow either way."""
    from urllib.parse import urlparse

    import aiohttp
    import httpx
    import requests.adapters

    real_send = requests.adapters.HTTPAdapter.send
    real_handle = httpx.HTTPTransport.handle_request
    real_handle_async = httpx.AsyncHTTPTransport.handle_async_request
    real_aiohttp = aiohttp.ClientSession._request

    def refuse_outside(method, host):
        if (host or "").lower() not in _LOOPBACK_HOSTS:
            raise _RealNetworkCallBlocked(
                f"A test attempted a real network request ({method} to {host}) instead of mocking it. "
                "Mock the call (monkeypatch.setattr(module.requests, 'put', fake)); every verb the code under test uses needs one."
            )

    def guarded(self, request, *args, **kwargs):
        refuse_outside(request.method, urlparse(request.url).hostname)
        return real_send(self, request, *args, **kwargs)

    def guarded_httpx(self, request):
        refuse_outside(request.method, request.url.host)
        return real_handle(self, request)

    async def guarded_httpx_async(self, request):
        refuse_outside(request.method, request.url.host)
        return await real_handle_async(self, request)

    async def guarded_aiohttp(self, method, str_or_url, *args, **kwargs):
        host = urlparse(str(str_or_url)).hostname or urlparse(str(getattr(self, "_base_url", None) or "")).hostname
        refuse_outside(method, host)
        return await real_aiohttp(self, method, str_or_url, *args, **kwargs)

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", guarded)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", guarded_httpx)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", guarded_httpx_async)
    monkeypatch.setattr(aiohttp.ClientSession, "_request", guarded_aiohttp)
