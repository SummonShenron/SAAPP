"""Sending one HTTP request to a server on THIS computer, for Sonic's request tool in SAAPP ("http" jobs, runner 0.2.3).

THE REQUEST IS CHECKED HERE AGAIN, WHATEVER THE SERVER SENDS:
- the address by the same rules as looking at a page (localpage.py): http only, `localhost`, `127.0.0.1` or `[::1]` exactly, a real port, no user name or password, an ordinary path and query;
- the method is one of seven; header names are plain, values one line, at most MAX_HEADERS of them; the headers the client sets itself (Host, Content-Length, ...) are never taken from the job;
  the body is at most MAX_BODY characters, and a read (GET, HEAD, OPTIONS) carries none.
Then: no redirect is followed and no proxy is used (a proxy setting would send a "local" request off this computer); the response is cut at MAX_RESPONSE_BYTES; it gives up after TIMEOUT seconds.
A request that changes something (POST, PUT, PATCH, DELETE) is asked about in a window here before it is sent (loop.py), like a command that changes things.
Nothing about the request or the response is logged.
"""
import re
import socket
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

from . import __version__, localpage

READ_METHODS = ("GET", "HEAD", "OPTIONS")
WRITE_METHODS = ("POST", "PUT", "PATCH", "DELETE")
MAX_HEADERS = 20
MAX_HEADER_VALUE = 1_000
MAX_BODY = 20_000
MAX_RESPONSE_BYTES = 262_144
MAX_RESPONSE_HEADERS = 40
TIMEOUT = 15.0
SHOWN_BODY_CHARS = 1_500            # in the window on this computer
_HEADER_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,39}$")
_NEVER_SENT = frozenset({"host", "content-length", "transfer-encoding", "connection", "upgrade", "te", "trailer", "keep-alive", "expect", "user-agent", "proxy-connection", "proxy-authorization"})
USER_AGENT = f"saapp-runner/{__version__} (API request)"


class RequestRefused(Exception):
    """The request is not one the runner will send."""


def clean_request(job: Dict[str, Any]) -> Dict[str, Any]:
    """{"method", "url", "headers", "body"} for a request this runner may send, or RequestRefused saying why not. Pure."""
    method = str(job.get("method") or "").strip().upper()
    if method not in READ_METHODS + WRITE_METHODS:
        raise RequestRefused("the method must be one of GET, HEAD, OPTIONS, POST, PUT, PATCH or DELETE.")
    try:
        url = localpage.allowed_address(job.get("url"))
    except localpage.LookRefused as problem:
        raise RequestRefused(str(problem)) from None
    raw = job.get("headers")
    raw = raw if isinstance(raw, dict) else {}
    if len(raw) > MAX_HEADERS:
        raise RequestRefused(f"at most {MAX_HEADERS} headers.")
    headers: Dict[str, str] = {}
    for name, value in raw.items():
        name, value = str(name), str(value)
        if not _HEADER_NAME.match(name) or len(value) > MAX_HEADER_VALUE or any(ord(ch) < 32 and ch != "\t" for ch in value):
            raise RequestRefused("a header is not a plain one-line header.")
        if name.lower() not in _NEVER_SENT:
            headers[name] = value
    body = job.get("body")
    if body is not None and not isinstance(body, str):
        raise RequestRefused("the body must be text.")
    if body == "":
        body = None
    if body is not None and method in READ_METHODS:
        raise RequestRefused(f"a {method} request carries no body.")
    if body is not None and len(body) > MAX_BODY:
        raise RequestRefused(f"the body is over {MAX_BODY:,} characters.")
    return {"method": method, "url": url, "headers": headers, "body": body}


def render(request: Dict[str, Any]) -> str:
    """The request as the window on this computer shows it. Pure."""
    lines = [f"{request['method']} {request['url']}"] + [f"{name}: {value}" for name, value in request["headers"].items()]
    body = request.get("body")
    if body is not None:
        lines += ["", body if len(body) <= SHOWN_BODY_CHARS else body[:SHOWN_BODY_CHARS] + f"... ({len(body) - SHOWN_BODY_CHARS:,} more characters)"]
    return "\n".join(lines)


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        return None                     # a 3xx comes back as the response itself, never followed


def _opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirects())


def send(request: Dict[str, Any], opener: Optional[urllib.request.OpenerDirector] = None) -> Dict[str, Any]:
    """Sends it. {"ok": True, "status", "reason", "ms", "headers": [[name, value]], "text", "size", "truncated"} or {"ok": False, "error": a sentence}. Never raises for a network problem."""
    headers = {"User-Agent": USER_AGENT, **request["headers"]}
    data = request["body"].encode("utf-8") if request.get("body") is not None else None
    if data is not None and not any(name.lower() == "content-type" for name in headers):
        headers["Content-Type"] = "application/json" if data.lstrip()[:1] in (b"{", b"[") else "text/plain; charset=utf-8"
    wire = urllib.request.Request(request["url"], data=data, method=request["method"], headers=headers)
    write = request["method"] in WRITE_METHODS
    started = time.monotonic()
    try:
        try:
            response: Any = (opener or _opener()).open(wire, timeout=TIMEOUT)
        except urllib.error.HTTPError as answer:
            response = answer           # a 4xx, 5xx or an unfollowed redirect is still the server's answer
        try:
            body = response.read(MAX_RESPONSE_BYTES + 1) or b""
        finally:
            response.close()
    except (socket.timeout, TimeoutError):
        return {"ok": False, "error": f"The request timed out after {int(TIMEOUT)} seconds." + (" It may or may not have reached the server, so check before sending it again." if write else "")}
    except urllib.error.URLError as problem:
        if isinstance(getattr(problem, "reason", None), (socket.timeout, TimeoutError)):
            return {"ok": False, "error": f"The request timed out after {int(TIMEOUT)} seconds." + (" It may or may not have reached the server, so check before sending it again." if write else "")}
        return {"ok": False, "error": "Nothing answered at that address on this computer. Is the server running, on that port?" + (" Nothing was sent." if write else "")}
    except (ConnectionError, OSError):
        return {"ok": False, "error": "The connection to the server on this computer failed." + (" It may or may not have reached the server." if write else "")}
    ms = int((time.monotonic() - started) * 1000)
    kept = body[:MAX_RESPONSE_BYTES]
    pairs: List[List[str]] = [[str(k), str(v)[:500]] for k, v in list(response.headers.items())[:MAX_RESPONSE_HEADERS]] if getattr(response, "headers", None) is not None else []
    return {"ok": True, "status": int(getattr(response, "status", None) or getattr(response, "code", 0) or 0), "reason": str(getattr(response, "reason", "") or "")[:60], "ms": ms,
            "headers": pairs, "text": kept.decode("utf-8", errors="replace"), "size": len(kept), "truncated": len(body) > MAX_RESPONSE_BYTES}
