"""Sends a cloud task's report to Sonic (docs/sonic-sonnet-link-plan.md, "A task started from the phone"): `python home_link/cloud_report.py report.md`, or `-` to read it from standard input. It lands in the
strip at the top of the person's page. Run by the cloud session at the end of its task.

THE ADDRESS is SAAPP_URL (https; plain http only for localhost). THE KEY is normally not here at all: the cloud environment holds it as a network secret, which is added to the request after it has left
the machine. Where there is no network secret, SAAPP_REPORT_KEY in the environment is sent instead. Either way it is never an argument, never printed, and in no error message. Standard library only."""
import json
import os
import sys
from typing import Dict, List, Mapping, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sonnet_say import SayError, Sender, _detail, _send, check_key  # noqa: E402  (the same care with a key: no redirects followed, no error that repeats a header)

MAX_READ_CHARS = 100_000          # the server keeps the first part of a long report and says it was cut; this only stops a runaway file from being sent


def server(env: Mapping[str, str]) -> str:
    try:
        from sonnet_say import base_url

        return base_url({"SONNET_LINK_URL": env.get("SAAPP_URL") or ""})
    except SayError:
        raise SayError("SAAPP_URL must be the https address of Sonic's server.") from None


def send(text: str, env: Mapping[str, str], sender: Optional[Sender] = None) -> str:
    """Sends one report and returns a sentence about it. Raises SayError with words that never hold the key."""
    if not text.strip():
        raise SayError("The report is empty, so nothing was sent.")
    url = server(env) + "/api/cloud/report"
    headers: Dict[str, str] = {"Content-Type": "application/json"}
    key = (env.get("SAAPP_REPORT_KEY") or "").strip()
    if key:
        headers["Authorization"] = f"Bearer {check_key(key)}"
    status, payload = (sender or _send)("POST", url, headers, json.dumps({"text": text[:MAX_READ_CHARS]}).encode("utf-8"))
    if status == 200:
        return "The report was sent."
    if status == 401:
        raise SayError("Sonic did not accept the report key. Check the network secret (or SAAPP_REPORT_KEY) against CLOUD_REPORT_KEY on the server.")
    raise SayError(f"The report was not taken ({status}). {_detail(payload)}".strip())


def main(argv: List[str], env: Mapping[str, str], sender: Optional[Sender] = None) -> int:
    if len(argv) != 1:
        print("Usage: python cloud_report.py <file with the report, or - for standard input>")
        return 2
    try:
        if argv[0] == "-":
            text = sys.stdin.buffer.read(MAX_READ_CHARS).decode("utf-8", "replace")      # as the file is read: a stray byte from a tool's output must not lose the report
        else:
            with open(argv[0], "r", encoding="utf-8", errors="replace") as handle:
                text = handle.read(MAX_READ_CHARS)
        print(send(text, env, sender))
    except OSError:
        print("The report file could not be read.")
        return 1
    except SayError as problem:
        print(problem)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], os.environ))
