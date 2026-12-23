"""Starting a cloud task from Sonic, and the report it sends back (docs/sonic-sonnet-link-plan.md, "A task started from the phone").

A cloud task is a Claude Code routine (claude.ai/code/routines, "cloud scheduled tasks" in the docs): a saved prompt that Anthropic runs on its own machines, so it works while the person's computer is off.
It is started by one request with the routine's own token. The reply holds a link to the session and nothing else, so the session sends its report back to Sonic itself, with a second key.

FOUR SETTINGS, ON THE SERVER ONLY (never typed into a chat, never saved by the app): CLOUD_TASK_USER (the one account that may start tasks: the routine spends that person's Claude plan),
CLOUD_ROUTINE_ID and CLOUD_ROUTINE_TOKEN (from the routine's API trigger), and CLOUD_REPORT_KEY (any long random string, also given to the cloud environment as a network secret). The first three are needed
to start a task; the first and the last to take a report. With one missing, that half does not exist.

This module reads those settings and decides; it makes no network call (backend/services/cloud_task_service.py does). No logger: a request here carries a token or a key."""
import hmac
import os
import re
from typing import Any, Dict, Optional

API_URL = "https://api.anthropic.com/v1/claude_code/routines/{routine_id}/fire"
API_VERSION = "2023-06-01"
SESSION_PREFIX = "https://claude.ai/"           # the only address a reply may give as the session's link
TASK_CHARS = 8000                               # refused when longer, never cut: the card shows exactly what is sent
MIN_REPORT_KEY_CHARS = 32
_ROUTINE_ID = re.compile(r"trig_[A-Za-z0-9]{6,100}")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")

# Words that ask for work to be done in the cloud. Only used for the one account that can start a task, to send the message to the tool agent (which has the tool) and to keep it from being read as a
# request to edit the connected folder.
_ASKS = re.compile(r"\bcloud (?:task|session)\b|\bcloud claude\b|\b(?:start|run|send|kick off|hand|have|let|do|put)\b[^.?!\n]{0,80}?\b(?:in|to|on) the cloud\b", re.IGNORECASE)


def _setting(name: str) -> str:
    return os.getenv(name, "").strip()


def owner() -> str:
    return _setting("CLOUD_TASK_USER")


def can_start(username: Any) -> bool:
    """Whether this account can start a cloud task: it is the named one, and the routine's id and token are set."""
    return bool(username) and username == owner() and bool(_ROUTINE_ID.fullmatch(_setting("CLOUD_ROUTINE_ID"))) and bool(_setting("CLOUD_ROUTINE_TOKEN"))


def asks_for_cloud_task(text: Any) -> bool:
    return bool(_ASKS.search(str(text or "")[:4000]))


def clean_task(value: Any) -> str:
    """The task as it will be shown and sent: line breaks kept, other control characters out, ends trimmed. Empty when it is not text."""
    if not isinstance(value, str):
        return ""
    return _CONTROL.sub("", value.replace("\r\n", "\n").replace("\r", "\n")).strip()


def fire_request(task: str) -> Dict[str, Any]:
    """The one request that starts the routine: its address, headers and body. Read the settings when it is sent, not when the card was drawn."""
    return {"url": API_URL.format(routine_id=_setting("CLOUD_ROUTINE_ID")),
            "headers": {"Authorization": f"Bearer {_setting('CLOUD_ROUTINE_TOKEN')}", "anthropic-version": API_VERSION, "Content-Type": "application/json"},
            "json": {"text": task}}


def session_link(body: Any) -> str:
    """The session's address from a successful reply, or "" when the reply does not give a claude.ai one."""
    if not isinstance(body, dict) or body.get("type") != "routine_fire":
        return ""
    link = body.get("claude_code_session_url")
    return link if isinstance(link, str) and link.startswith(SESSION_PREFIX) and len(link) <= 300 and not any(c.isspace() for c in link) else ""


# The reason told to the person for each refusal, in our words: the service's own error text is not passed on.
_NOT_STARTED = {
    400: "the service refused the request. The routine may be paused.",
    401: "the service did not accept the routine's token. Make a new one on the routine's page and put it in the server settings.",
    403: "the account does not have access to starting routines this way.",
    404: "the service found no routine with that id. Check CLOUD_ROUTINE_ID in the server settings.",
    429: "too many tasks have been started in the last hour. Try again later.",
}
UNSURE = "I could not tell whether it started. Look at claude.ai/code before asking again, so it does not run twice."


def failure_reason(status: Optional[int]) -> str:
    """What to say for a reply that was not a success. `None` is no reply at all. A server error or no reply may have started a session: the request has no way to be repeated safely."""
    return _NOT_STARTED.get(status, UNSURE) if status is not None else UNSURE


def report_key_ok(presented: Any) -> bool:
    """Whether this is the report key. Always False while none is set or it is too short to be one. Compared in constant time."""
    wanted = _setting("CLOUD_REPORT_KEY")
    if len(wanted) < MIN_REPORT_KEY_CHARS or not isinstance(presented, str) or not presented:
        return False
    return hmac.compare_digest(presented.encode("utf-8"), wanted.encode("utf-8"))
