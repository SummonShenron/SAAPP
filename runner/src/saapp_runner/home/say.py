"""Opens a conversation from home with Sonic (docs/sonic-sonnet-link-plan.md): `python sonnet_say.py "your question"`. It lands in Jack's inbox in Sonic; nothing reaches Sonic's model until Jack, or a turn he
opens, answers it.

THE KEY IS NEVER SHOWN. It is read from the environment (SONNET_LINK_KEY, or the file named by SONNET_LINK_KEY_FILE) and goes only into the Authorization header: it is not an argument, it is not printed, and
no error message contains it. Whoever runs this, a person or a model, never sees it. The address is SONNET_LINK_URL (https; plain http only for localhost). Standard library only, so it runs anywhere Python does.

`python sonnet_say.py --check` asks whether anything is waiting for home (it does not take it): a quick way to see that the key and the address work.
"""
import http.client
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple
from urllib.parse import urlsplit

TIMEOUT_SECONDS = 30
MAX_TEXT_CHARS = 4000


class SayError(Exception):
    """Something to tell the person who ran the command, in words. Never contains the key."""


def check_key(key: str) -> str:
    """The key, when it is made only of what a key is made of. Anything else (a space, a second line) would make the request fail with an error that repeats the header, key and all."""
    if not all(33 <= ord(letter) <= 126 for letter in key):
        raise SayError("That is not the key as Settings gave it: it holds a space, a line break or an odd character. Copy it again.")
    return key


def load_key(env: Mapping[str, str]) -> str:
    key = (env.get("SONNET_LINK_KEY") or "").strip()
    path = (env.get("SONNET_LINK_KEY_FILE") or "").strip()
    if not key and path:
        try:
            with open(path, "r", encoding="utf-8") as handle:
                key = handle.read().strip()
        except OSError:
            raise SayError("The key file could not be read.") from None
    if not key:
        raise SayError("There is no key. Set SONNET_LINK_KEY, or SONNET_LINK_KEY_FILE to a file that holds it.")
    return check_key(key)


def base_url(env: Mapping[str, str]) -> str:
    url = (env.get("SONNET_LINK_URL") or "").strip().rstrip("/")
    parts = urlsplit(url)
    local = parts.hostname in ("localhost", "127.0.0.1", "::1")
    if not url or not parts.hostname or parts.username or parts.password or (parts.scheme != "https" and not (parts.scheme == "http" and local)):
        raise SayError("SONNET_LINK_URL must be the https address of Sonic's server.")
    return url


Sender = Callable[[str, str, Dict[str, str], Optional[bytes]], Tuple[int, bytes]]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is never followed: urllib would send the Authorization header, the key, on to wherever it points."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def _send(method: str, url: str, headers: Dict[str, str], body: Optional[bytes], timeout: float = TIMEOUT_SECONDS) -> Tuple[int, bytes]:
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=timeout) as response:
            return response.status, response.read(100_000)
    except urllib.error.HTTPError as problem:
        return problem.code, problem.read(100_000)
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError, ValueError):      # ValueError: a header that cannot be sent; its words hold the key
        raise SayError("Sonic's server could not be reached.") from None


def _detail(payload: bytes) -> str:
    try:
        detail = json.loads(payload.decode("utf-8", "replace")).get("detail")
    except (ValueError, AttributeError):
        return ""
    return detail if isinstance(detail, str) else ""


def say(text: str, env: Mapping[str, str], send: Sender = _send) -> str:
    """Opens a conversation. Returns the new thread's id. Raises SayError with words for the person."""
    words = str(text or "").strip()
    if not words:
        raise SayError("Say something: python sonnet_say.py \"your question\"")
    if len(words) > MAX_TEXT_CHARS:
        raise SayError(f"That is longer than {MAX_TEXT_CHARS} characters.")
    key, url = load_key(env), base_url(env)
    status, payload = send("POST", f"{url}/api/sonnet/threads", {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, json.dumps({"text": words}).encode("utf-8"))
    if status == 200:
        try:
            return str(json.loads(payload.decode("utf-8"))["thread_id"])
        except (ValueError, KeyError, TypeError):
            raise SayError("Sonic answered, but not in the shape expected.") from None
    raise SayError(_detail(payload) or f"Sonic refused it (status {status}).")


def check(env: Mapping[str, str], send: Sender = _send) -> Optional[str]:
    """Asks whether a thread is waiting for home, without taking it. Returns its id or None. Raises SayError."""
    key, url = load_key(env), base_url(env)
    status, payload = send("GET", f"{url}/api/sonnet/next?wait=0", {"Authorization": f"Bearer {key}"}, None)
    if status != 200:
        raise SayError(_detail(payload) or f"Sonic refused it (status {status}).")
    try:
        found = json.loads(payload.decode("utf-8")).get("thread_id")
    except (ValueError, AttributeError):
        raise SayError("Sonic answered, but not in the shape expected.") from None
    return str(found) if found else None


def main(argv: List[str], env: Optional[Mapping[str, str]] = None, send: Sender = _send, out: Any = None) -> int:
    env = os.environ if env is None else env
    out = out or sys.stdout
    try:
        if argv[:1] == ["--check"]:
            waiting = check(env, send)
            out.write("Connected. " + (f"A thread is waiting for home ({waiting}).\n" if waiting else "Nothing is waiting for home.\n"))
            return 0
        thread_id = say(" ".join(argv), env, send)
        out.write(f"Sent. It is in the inbox in Sonic (thread {thread_id}).\n")
        return 0
    except SayError as problem:
        out.write(f"{problem}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
