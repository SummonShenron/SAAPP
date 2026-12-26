"""What the runner keeps to start home Sonnet again by itself: ~/.saapp-runner/sonnet.json.

THE TWO SECRETS in it (the link key and the Claude sign-in token) are encrypted to the person's Windows account with DPAPI, so the file holds neither in plain text and is no use on another account or
computer. That is not protection from a program running as the same person, which can ask Windows to decrypt them as this one does. Nothing is kept on a system without DPAPI.
"""
import base64
import json
import os
from pathlib import Path
from typing import Any, Dict, Optional

from ..config import _private, home

SECRETS = ("key", "token")


class StoreError(Exception):
    pass


def available() -> bool:
    return os.name == "nt"


def _dpapi(data: bytes, protect: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]

    crypt32, kernel32 = ctypes.WinDLL("crypt32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    held = ctypes.create_string_buffer(data, len(data))
    given, made = Blob(len(data), ctypes.cast(held, ctypes.POINTER(ctypes.c_char))), Blob()
    call = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    if not call(ctypes.byref(given), None, None, None, None, 0x1, ctypes.byref(made)):          # 0x1: never a window asking anything
        raise StoreError("Windows would not encrypt or decrypt it.")
    try:
        return ctypes.string_at(made.data, made.size)
    finally:
        kernel32.LocalFree(made.data)


def seal(text: str) -> str:
    if not available():
        raise StoreError("This computer cannot keep it safely (Windows only for now).")
    return base64.b64encode(_dpapi(text.encode("utf-8"), True)).decode("ascii")


def unseal(sealed: str) -> str:
    if not available():
        raise StoreError("This computer cannot read it (Windows only for now).")
    try:
        return _dpapi(base64.b64decode(sealed, validate=True), False).decode("utf-8")
    except (ValueError, TypeError):
        raise StoreError("What was kept cannot be read.") from None


def path() -> Path:
    return home() / "sonnet.json"


def load() -> Dict[str, Any]:
    """The settings kept, secrets still sealed; {} when there are none or they cannot be read."""
    try:
        data = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save(changes: Dict[str, Any]) -> Dict[str, Any]:
    """Writes `changes` over what is kept. A secret is given in plain words and is sealed here."""
    data = load()
    for name, value in changes.items():
        data[name] = seal(value) if name in SECRETS and value else value
    _write(path(), data)
    return data


def _write(target: Path, data: Dict[str, Any]) -> None:
    home().mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    part.write_text(json.dumps(data), encoding="utf-8")
    _private(part, 0o600)
    os.replace(part, target)


def pending_path() -> Path:
    return home() / "sonnet.next.json"


def hold(changes: Dict[str, Any]) -> None:
    """What was chosen in the window, set aside until there is a key to go with it: until then what was connected before stays as it was, and is what gets reported."""
    _write(pending_path(), {name: seal(value) if name in SECRETS and value else value for name, value in changes.items()})


def promote(changes: Dict[str, Any]) -> Dict[str, Any]:
    """The held choices become the kept ones, with `changes` over them."""
    try:
        held = json.loads(pending_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        held = {}
    data = {**load(), **(held if isinstance(held, dict) else {}), **{name: seal(value) if name in SECRETS and value else value for name, value in changes.items()}}
    _write(path(), data)
    discard()
    return data


def discard() -> None:
    try:
        pending_path().unlink()
    except FileNotFoundError:
        pass


def secret(name: str) -> Optional[str]:
    """One secret in plain words, or None when there is none or it cannot be read here."""
    sealed = load().get(name)
    if not sealed:
        return None
    try:
        return unseal(str(sealed))
    except StoreError:
        return None


def forget() -> None:
    for one in (path(), pending_path(), path().with_name("sonnet.json.part"), pending_path().with_name("sonnet.next.json.part")):
        try:
            one.unlink()
        except FileNotFoundError:
            pass
