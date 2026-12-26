"""Asks Sonic something and waits for its answer: the MCP tool `ask_sonic`, or `saapp-runner ask-sonic "..."`. It is how "ask Sonic ..." works from a coding window on this computer.

It uses the home Sonnet link's key, the one kept when home Sonnet was connected in SAAPP (store.py), read here and put only into the Authorization header: whoever asks, a person or a model, never sees it.
Sonic answers in words only; it cannot do anything from here. Standard library only.
"""
import json
from typing import Callable, Dict, Optional

from ..config import load_credentials
from . import store
from .say import MAX_TEXT_CHARS, SayError, Sender, _detail, _send, base_url, check_key

NOT_CONNECTED = "Home Sonnet is not connected on this computer. Connect it in SAAPP, under Settings, Home Sonnet, then ask again."


def ask(text: str, send: Sender = _send, secret: Callable[[str], Optional[str]] = store.secret, credentials: Callable[[], Optional[Dict[str, str]]] = load_credentials) -> str:
    """Sonic's answer. Raises SayError with words for the person."""
    words = str(text or "").strip()
    if not words:
        raise SayError("Say something to ask Sonic.")
    if len(words) > MAX_TEXT_CHARS:
        raise SayError(f"That is longer than {MAX_TEXT_CHARS} characters.")
    key, paired = secret("key"), credentials()
    if not key or not paired:
        raise SayError(NOT_CONNECTED)
    url = base_url({"SONNET_LINK_URL": paired.get("server") or ""})
    status, payload = send("POST", f"{url}/api/sonnet/ask", {"Authorization": f"Bearer {check_key(key)}", "Content-Type": "application/json"}, json.dumps({"text": words}).encode("utf-8"))
    if status != 200:
        raise SayError(_detail(payload) or f"Sonic refused it (status {status}).")
    try:
        reply = json.loads(payload.decode("utf-8"))["reply"]
    except (ValueError, KeyError, TypeError):
        raise SayError("Sonic answered, but not in the shape expected.") from None
    if not isinstance(reply, str) or not reply.strip():
        raise SayError("Sonic answered, but not in the shape expected.")
    return reply.strip()
