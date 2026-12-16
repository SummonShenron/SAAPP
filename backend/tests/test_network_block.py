"""The test suite's own safety net (conftest.block_real_network_calls): no test reaches an outside service, through any of the three web libraries in use. Outside hosts here end in .invalid, which can
never resolve, so a broken block fails these tests without sending anything anywhere."""
import asyncio
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import aiohttp
import httpx
import pytest
import requests

from local_function_app import function_app as ingest

REFUSED = "attempted a real network request"


def test_requests_and_httpx_cannot_leave_this_machine():
    with pytest.raises(RuntimeError, match=REFUSED):
        requests.get("https://service.invalid/", timeout=5)
    with pytest.raises(RuntimeError, match=REFUSED):
        httpx.get("https://service.invalid/", timeout=5)


def test_the_async_libraries_cannot_leave_this_machine_either():
    async def with_httpx():
        async with httpx.AsyncClient() as client:
            await client.get("https://service.invalid/", timeout=5)

    async def with_aiohttp(base=None, path="https://service.invalid/"):
        async with aiohttp.ClientSession(base_url=base) as session:
            await session.get(path)

    for call in (with_httpx(), with_aiohttp(), with_aiohttp("https://service.invalid", "/v1")):
        with pytest.raises(RuntimeError, match=REFUSED):
            asyncio.run(call)


def test_a_server_the_test_started_itself_is_still_reachable():
    class Hello(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Hello)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    address = f"http://127.0.0.1:{server.server_address[1]}/"
    try:
        async def fetch():
            async with httpx.AsyncClient(trust_env=False) as client:
                first = (await client.get(address)).text
            async with aiohttp.ClientSession() as session:
                async with session.get(address) as response:
                    return first, await response.text()

        assert httpx.get(address, trust_env=False).text == "ok" and requests.get(address, timeout=10).text == "ok"
        assert asyncio.run(fetch()) == ("ok", "ok")
    finally:
        server.shutdown()
        server.server_close()


def test_the_knowledge_graphs_own_gemini_client_is_stopped_before_it_reaches_google(monkeypatch, caplog):
    class RefusedClient:
        def __init__(self, *args, **kwargs):
            pass

        def invoke(self, prompt):
            raise RuntimeError(f"{REFUSED} (POST to generativelanguage.googleapis.com) instead of mocking it")

    monkeypatch.setattr(ingest, "ChatGoogleGenerativeAI", RefusedClient)
    monkeypatch.setenv("GOOGLE_API_KEY", "test-not-real")
    assert ingest.extract_relationships(["The harbour council keeps a tide table for the ferry pier."]) == []
    assert REFUSED in caplog.text and "generativelanguage.googleapis.com" in caplog.text
