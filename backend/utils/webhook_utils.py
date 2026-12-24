import hashlib
import hmac
import threading
import time

# GitHub sends one event, under one delivery id, to every webhook on a repository. With two pointed here every job ran twice (two overview comments on one pull request, 2026-12-23).
REPEAT_SECONDS = 60              # the copies arrive within a moment; "Redeliver" pressed by hand comes later than this and still works
_accepted: dict = {}
_accepted_lock = threading.Lock()


def repeated_delivery(delivery_id: str | None, now: float | None = None) -> bool:
    """Whether this delivery was already accepted in the last REPEAT_SECONDS. Ask only after the signature checks out, so that nobody else can use up a real id. Kept in memory: one server takes these."""
    if not delivery_id:
        return False
    now = time.monotonic() if now is None else now
    with _accepted_lock:
        for old in [key for key, at in _accepted.items() if now - at >= REPEAT_SECONDS]:
            del _accepted[old]
        if delivery_id in _accepted:
            return True
        _accepted[delivery_id] = now
    return False


def verify_github_signature(secret: str, body: bytes, signature_header: str | None) -> bool:
    """Checks GitHub's X-Hub-Signature-256 header ("sha256=<hex hmac of the raw body>") against the
    shared webhook secret, in constant time. Without this, anyone who can reach the endpoint can post
    a made-up pull_request event and make the server fetch diffs, run the LLM and comment on a PR
    using a user's token."""
    if not secret or not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header)
