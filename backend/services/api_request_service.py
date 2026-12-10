"""`http_request` (2026-12-09): Sonic as a Postman. One HTTP request made from the server, then checked by code against what really came back (backend/utils/api_requests.py).

- A READ (GET, HEAD, OPTIONS) runs at once. It goes to a public host only, on the ordinary ports unless an admin approved the host, and a host not on the list is asked the same question the page reader asks:
  its robots.txt (ROBOTS_CHECK=off turns that off, as for the reader).
- A WRITE (POST, PUT, PATCH, DELETE) is PREPARED as a card (`prepare` changes nothing and sends nothing) and sent by `apply` only after the person presses Send. It goes only to a host on the admin list
  (backend/utils/http_hosts.py), and the list is read again when it is sent.
- Private, loopback, link-local and metadata addresses are refused whatever is listed (url_reader.check_url_allowed). Redirects are followed for reads only, up to three, each one checked again; a write's
  redirect is shown, never followed. A tab page of Ultimate Guitar is refused here as it is everywhere (backend/utils/tabs.py).
- Variables and saved requests (backend/utils/api_collection.py): a plain {{name}} is filled in before the request is read and checked; a secret stays {{name}} on the card and everywhere Sonic looks,
  is put in only by `_run` just before sending, only to the one host it is bound to, never with a redirect, and is blanked out of the response before anyone reads it. "save" lines keep values from
  a response as plain variables for the next request.
- A request to THIS person's own computer (localhost, 127.0.0.1, [::1]) is never sent from the server: it becomes a job for their runner (backend/utils/runner_jobs.py http_job, runner/localhttp.py),
  which waits for their press on a card, asks again in a window on their computer before a change, and sends it there. `local_request` recognises one; `finish_local` reports on what came back.
- A person gets REQUESTS_PER_DAY requests and WRITES_PER_DAY writes a day (counted in this process, which is enough to keep them few). HTTP_REQUEST_TOOL=off stops the tool at once.

Known limit, the page reader's too: the name is resolved here and again by the HTTP client. Nothing about an address, a header, a body or a response is logged."""
import asyncio
import json
import logging
import os
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlsplit

import requests

from backend.services import url_reader
from backend.utils import api_collection as coll
from backend.utils import api_requests as ar
from backend.utils import http_hosts, tabs
from backend.utils.change_error import ChangeError

logger = logging.getLogger("SASS Logger")

USER_AGENT = "SonicAssistant/1.0 (API request tool)"
CONNECT_TIMEOUT = 5
READ_TIMEOUT = 15
MAX_REDIRECTS = 3
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
_calls: Dict[str, List[Tuple[float, bool]]] = {}      # (when, was it a write) for each person's requests in the last day


def enabled() -> bool:
    return os.getenv("HTTP_REQUEST_TOOL", "").strip().lower() not in ("0", "off", "false", "no")


def _db() -> Any:
    from backend.utils.db_utils import get_db

    return get_db()


async def _count(*keys: str) -> None:
    from backend.utils.self_counters import record_turn_counts

    await asyncio.to_thread(record_turn_counts, {key: 1 for key in keys})


def _allow(username: Optional[str], write: bool, now_ts: Optional[float] = None) -> Optional[str]:
    """None when this person may make one more request today (and counts it), else the sentence saying they may not."""
    now_ts = time.time() if now_ts is None else now_ts
    key = str(username or "")
    recent = [(t, w) for t, w in _calls.get(key, []) if now_ts - t < 86400]
    _calls[key] = recent
    if len(recent) >= ar.REQUESTS_PER_DAY:
        return f"that is {ar.REQUESTS_PER_DAY} requests today, which is the most. Try again tomorrow."
    if write and sum(1 for _, w in recent if w) >= ar.WRITES_PER_DAY:
        return f"that is {ar.WRITES_PER_DAY} changes sent today, which is the most. Try again tomorrow."
    recent.append((now_ts, write))
    return None


def not_listed_message(host: str) -> str:
    return (f"ERROR: {host} is not on the list of hosts Sonic may send changes to. Reads work on any public host; a write needs an admin to approve the host first (Sonic Health, API hosts). "
            "Tell them so, and that they can still run a GET against it.")


def target_problem(request: Dict[str, Any], db: Any) -> Tuple[Optional[str], bool, str]:
    """(a sentence starting ERROR when this request must not be made, whether the host is on the admin list, the list's note for it). Blocking: it resolves the name and may fetch robots.txt."""
    url, host = request["url"], ar.host_of(request["url"])
    reason = url_reader.check_url_allowed(url)
    if reason:
        return f"ERROR: {reason}.", False, ""
    refusal = tabs.refusal_for(url, "http_request")
    if refusal:
        return refusal, False, ""
    row = db[http_hosts.COLLECTION].find_one({"host": host}, {"_id": 0}) if db is not None else None
    listed = row is not None
    if request["method"] in ar.WRITE_METHODS:
        return (None, True, row.get("note") or "") if listed else (not_listed_message(host), False, "")
    if not listed:
        if request.get("port") not in (None, 80, 443):
            return f"ERROR: {host} is not on the approved list, so only the ordinary web ports (80 and 443) can be called on it.", False, ""
        if url_reader.robots_refusal(url):
            return f"ERROR: {url_reader.ROBOTS_REFUSAL}.", False, ""
    return None, listed, (row or {}).get("note") or ""


def _followable(url: str, listed_hosts_db: Any, port_rule: bool) -> bool:
    """Whether a redirect target may be followed for a read: a public host, not a tab page, and (when its host is not an approved one) an ordinary port."""
    if url_reader.check_url_allowed(url) or tabs.refusal_for(url, "http_request"):
        return False
    try:
        port = urlsplit(url).port
    except ValueError:
        return False
    host = ar.host_of(url)
    listed = listed_hosts_db is not None and listed_hosts_db[http_hosts.COLLECTION].find_one({"host": host}, {"_id": 0}) is not None
    return listed or not port_rule or port in (None, 80, 443)


def _send(request: Dict[str, Any], db: Any) -> Dict[str, Any]:
    """The response as {status, reason, ms, size, headers, text, json, is_json, final_url, redirects, truncated}. Blocking. Raises ChangeError with a sentence for a request that could not be made."""
    method, url = request["method"], request["url"]
    headers = {"User-Agent": USER_AGENT, **request["headers"]}
    body = request["body"].encode("utf-8") if request["body"] is not None else None
    if body is not None and not any(name.lower() == "content-type" for name in headers):
        headers["Content-Type"] = "application/json" if body.lstrip()[:1] in (b"{", b"[") else "text/plain; charset=utf-8"
    redirects: List[str] = []
    started = time.monotonic()
    try:
        for hop in range(MAX_REDIRECTS + 1):
            response = requests.request(method, url, headers=headers, data=body, timeout=(CONNECT_TIMEOUT, READ_TIMEOUT), allow_redirects=False, stream=True)
            try:
                location = response.headers.get("Location")
                if method in ar.READ_METHODS and not request.get("secrets") and response.status_code in (301, 302, 303, 307, 308) and location and hop < MAX_REDIRECTS:
                    target = urljoin(url, location)
                    if _followable(target, db, True):
                        redirects.append(f"{response.status_code} to {ar.host_of(target)}")
                        url = target
                        continue
                    redirects.append(f"{response.status_code} to {ar.host_of(target) or 'another address'} was not followed (it is not an address Sonic may call)")
                data, truncated = b"", False
                for chunk in response.iter_content(chunk_size=65536):
                    data += chunk
                    if len(data) >= ar.MAX_RESPONSE_BYTES:
                        data, truncated = data[:ar.MAX_RESPONSE_BYTES], True
                        break
                status, reason = int(response.status_code), str(response.reason or "")
                headers_in = {str(k).lower(): str(v) for k, v in response.headers.items()}
            finally:
                response.close()
            break
    except requests.Timeout:
        raise ChangeError(f"The request timed out after {READ_TIMEOUT} seconds. " + ("It may or may not have reached the server, so check before sending it again." if method in ar.WRITE_METHODS else "Nothing came back."))
    except requests.exceptions.SSLError:
        raise ChangeError("The host's security certificate was refused, so the request was not made.")
    except requests.ConnectionError:
        raise ChangeError("Could not connect to that host." + (" Nothing was sent." if method in ar.WRITE_METHODS else ""))
    except requests.RequestException as error:
        logger.info("[http_request] a request failed (%s).", type(error).__name__)
        raise ChangeError("The request could not be completed.")
    ms = int((time.monotonic() - started) * 1000)
    text = data.decode("utf-8", errors="replace")
    parsed: Any = None
    is_json = False
    if not truncated and (("json" in headers_in.get("content-type", "").lower()) or text.lstrip()[:1] in ("{", "[")):
        try:
            parsed, is_json = json.loads(text), True
        except ValueError:
            pass
    return {"status": status, "reason": reason, "ms": ms, "size": len(data), "headers": headers_in, "text": text, "json": parsed, "is_json": is_json, "final_url": url if url != request["url"] else "",
            "redirects": redirects, "truncated": truncated}


def method_of(args: Any, username: Optional[str]) -> str:
    """The method a call will use: its own, else its saved request's, else GET. Decides whether the call is a read or a card. Blocking."""
    args = args if isinstance(args, dict) else {}
    method = str(args.get("method") or "").strip().upper()
    if not method and str(args.get("saved") or "").strip():
        saved = coll.get_saved(_db(), username or "", args["saved"])
        method = str((saved or {}).get("method") or "").upper()
    return method or "GET"


def _build(args: Any, username: Optional[str], db: Any) -> Tuple[Optional[Dict[str, Any]], str]:
    """(the request with each plain variable filled in and each secret still {{name}}, "") or (None, a sentence starting ERROR). Reads no secret's value. Blocking."""
    args = dict(args) if isinstance(args, dict) else {}
    if str(args.get("saved") or "").strip():
        saved = coll.get_saved(db, username or "", args["saved"])
        if saved is None:
            names = ", ".join(f"'{r['name']}'" for r in coll.list_saved(db, username or "")) if db is not None else ""
            return None, f"ERROR: there is no saved request called '{ar._clean_text(args['saved'], 60)}'. Saved: {names or 'none yet'}."
        args = coll.merge_saved(saved, args)
    filled, secrets, problem = coll.fill_plain_args(args, db, username or "")
    if problem:
        return None, problem
    request = ar.parse_request(filled)
    if isinstance(request, str):
        return None, request
    used, problem = coll.secret_problem(request, secrets)
    if problem:
        return None, problem
    request["secret_names"] = used
    return request, ""


def _run(request: Dict[str, Any], db: Any, username: str) -> Tuple[str, str, int, bool]:
    """(what Sonic is told, the one-line summary, how many checks failed, whether a secret went): reads the secrets again, puts them in, sends, checks, saves what was asked, and blanks the
    secrets out of everything said back. Blocking; raises ChangeError with a sentence when it could not send."""
    used, problem = coll.secret_problem(request, coll.secrets_of(db, username))          # read again: a secret may have been removed or moved to another host since the card was drawn
    if problem:
        raise ChangeError(problem.removeprefix("ERROR: "))
    values, problem = coll.secret_values(coll.secrets_of(db, username), used)
    if problem:
        raise ChangeError(problem.removeprefix("ERROR: "))
    outcome = _send(coll.with_secrets(request, values) if values else request, db)
    report, summary, failed = _report_on(request, outcome, db, username, values)
    return report, summary, failed, bool(values)


def _report_on(request: Dict[str, Any], outcome: Dict[str, Any], db: Any, username: str, values: Dict[str, str]) -> Tuple[str, str, int]:
    """(what Sonic is told, the one-line summary, how many checks failed) about one response: the checks, the values to save, and every secret blanked out. Blocking (it may save variables)."""
    results = ar.run_checks(request["checks"], outcome)
    report = ar.format_result(request, outcome, results)
    if outcome["truncated"]:
        report += f"\nNote: the response was cut at {ar.MAX_RESPONSE_BYTES:,} bytes, so JSON checks could not be run on it."
    if request.get("captures"):
        found = ar.run_captures(request["captures"], outcome)
        lines = coll.save_captures(db, username, found, values) if db is not None else [f"NOT SAVED {f['name']} (no database)" for f in found]
        report += "\nSAVE:\n" + "\n".join(lines)
        if any(line.startswith("SAVED") for line in lines):
            from backend.utils.self_counters import record_turn_counts

            record_turn_counts({"http_captured": 1})
    if values:
        report = coll.redact(report, values) + "\nNote: a secret was sent; wherever the response repeated it, it is shown as " + coll.REDACTED + "."
    return report, ar.summary_line(outcome, results), sum(1 for r in results if not r["ok"])


def local_request(args: Any, username: Optional[str]) -> Tuple[Optional[Dict[str, Any]], str]:
    """(the request, "") when this call is for a server on the person's own computer and may go to their runner; (None, "") when it is not one (the ordinary path then handles it, refusals included);
    (None, a sentence starting ERROR) when it is one that cannot be sent. Counts it against the daily limit. Blocking."""
    if not enabled():
        return None, ""
    request, _ = _build(args, username, _db())
    if request is None or ar.host_of(request["url"]) not in LOCAL_HOSTS:
        return None, ""
    if request.get("secret_names"):
        return None, "ERROR: a saved secret is never sent to a server on the person's own computer. Nothing was sent. Put the value in that server's own settings instead."
    problem = _allow(username, request["method"] in ar.WRITE_METHODS)
    if problem:
        from backend.utils.self_counters import record_turn_counts

        record_turn_counts({"http_limited": 1})
        return None, f"ERROR: {problem}"
    return request, ""


def finish_local(request: Dict[str, Any], job: Optional[Dict[str, Any]], username: Optional[str]) -> str:
    """What Sonic is told about a request the person's runner sent (or did not): the same report, checks and saved values as any request. Blocking."""
    from backend.utils import runner_jobs
    from backend.utils.self_counters import record_turn_counts

    if not job:
        return "ERROR: that request is no longer there."
    answer = job.get("http") or {}
    if job.get("status") != runner_jobs.DONE or not answer.get("status"):
        record_turn_counts({"http_local_failed": 1})
        return runner_jobs.format_result(job)
    text = answer.get("text") or ""
    parsed, is_json = None, False
    if not answer.get("truncated") and ("json" in (answer.get("headers") or {}).get("content-type", "").lower() or text.lstrip()[:1] in ("{", "[")):
        try:
            parsed, is_json = json.loads(text), True
        except ValueError:
            pass
    outcome = {"status": answer["status"], "reason": answer.get("reason") or "", "ms": answer.get("ms") or 0, "size": answer.get("size") or len(text), "headers": answer.get("headers") or {},
               "text": text, "json": parsed, "is_json": is_json, "final_url": "", "redirects": [], "truncated": bool(answer.get("truncated"))}
    report, _, failed = _report_on(request, outcome, _db(), username or "", {})
    if outcome["status"] in (301, 302, 303, 307, 308):
        report += "\nNote: the runner never follows a redirect; the address it points to is in the location header."
    record_turn_counts({"http_local_sent": 1, **({"http_checks_failed": 1} if failed else {})})
    return report.replace("REQUEST RESULT (", "REQUEST RESULT (sent by the person's runner on their own computer. ", 1)


async def run_read(args: Any, username: Optional[str]) -> str:
    """A read request: made at once. What Sonic is told; starts with ERROR when no request could be made."""
    if not enabled():
        return "ERROR: the request tool is switched off."
    db = _db()
    request, problem = await asyncio.to_thread(_build, args, username, db)
    if request is None:
        return problem
    if request["method"] in ar.WRITE_METHODS:
        return f"ERROR: {request['method']} changes things, so it is shown to the person as a card first. Call it as a change, not a read."
    problem = _allow(username, False)
    if problem:
        await _count("http_limited")
        return f"ERROR: {problem}"
    refused, _, _ = await asyncio.to_thread(target_problem, request, db)
    if refused:
        await _count("http_refused")
        return refused
    try:
        report, _, failed, secret_sent = await asyncio.to_thread(_run, request, db, username or "")
    except ChangeError as problem_text:
        await _count("http_read_failed")
        return f"ERROR: {problem_text}"
    await _count("http_read", *(["http_checks_failed"] if failed else []), *(["http_secret_used"] if secret_sent else []))
    return report


def prepare(username: str, args: Any, db: Any = None) -> Dict[str, Any]:
    """The proposal for a write ({proposal_id, username, title, subject, card, request, apply}); raises ChangeError with the reason when there can be none. Sends nothing. Blocking."""
    if not enabled():
        raise ChangeError("the request tool is switched off.")
    db = db if db is not None else _db()
    request, problem = _build(args, username, db)
    if request is None:
        raise ChangeError(problem.removeprefix("ERROR: "))
    if request["method"] not in ar.WRITE_METHODS:
        raise ChangeError(f"{request['method']} only reads, so it needs no card: call it as a read.")
    refused, _, note = target_problem(request, db)
    if refused:
        raise ChangeError(refused.removeprefix("ERROR: "))
    problem = _allow(username, True)
    if problem:
        raise ChangeError(problem)
    host = ar.host_of(request["url"])
    rows = ar.card_rows(request, f"{host}, an approved host" + (f" ({note})" if note else ""))
    if request["secret_names"]:
        rows.insert(2, {"label": "Uses your secrets", "value": ", ".join("{{" + n + "}}" for n in request["secret_names"]) + f" (put in only when sent, and only to {host})"})
    card = {
        "action": "send_request", "heading": "Send API request", "apply_label": "Send", "title": f"{request['method']} {host}",
        "rows": rows,
        "notice": f"This sends a real {request['method']} request to {host} from Sonic's server. It can change data there and cannot be undone from here. Nothing is sent until you press Send.",
        "destructive": request["method"] == "DELETE",
    }
    return {"proposal_id": uuid.uuid4().hex, "username": username, "title": card["title"], "subject": "request", "card": card, "request": request, "apply": apply}


def apply(proposal: Dict[str, Any]) -> str:
    """Sends the stored request, only after Send, and returns one sentence (the full report is kept on the proposal for the loop). Raises ChangeError when it could not be sent. Blocking."""
    request, db = proposal["request"], _db()
    refused, _, _ = target_problem(request, db)          # the list is read again: an admin may have removed the host while the card waited
    if refused:
        raise ChangeError(refused.removeprefix("ERROR: "))
    report, summary, failed, secret_sent = _run(request, db, proposal["username"])
    proposal["report"] = report
    if failed or secret_sent:
        from backend.utils.self_counters import record_turn_counts

        record_turn_counts({**({"http_checks_failed": 1} if failed else {}), **({"http_secret_used": 1} if secret_sent else {})})
    return summary


async def run_collection(args: Any, username: Optional[str]) -> str:
    """`api_saved`: list the person's saved requests and variables, save a request under a name, or set a plain variable. What Sonic is told."""
    if not enabled():
        return "ERROR: the request tool is switched off."
    args = args if isinstance(args, dict) else {}
    action = str(args.get("action") or "list").strip().lower()
    db = _db()
    if db is None:
        return "ERROR: saved requests and variables need the database, which is not available here."
    user = username or ""
    if action == "list":
        return await asyncio.to_thread(coll.describe, db, user)
    if action == "save":
        saved, problem = await asyncio.to_thread(coll.save_request, db, user, args.get("name"), args)
        if saved is None:
            return problem if problem.startswith("ERROR") else f"ERROR: {problem}"
        await _count("api_request_saved")
        return (f"SAVED the request '{saved['name']}' ({saved['method']} {saved['url']}). Run it with http_request saved='{saved['name']}'; fields given with it replace the saved ones. "
                "The person can see and remove it on the Integrations page (APIs tab).")
    if action == "set_variable":
        saved, problem = await asyncio.to_thread(coll.set_plain, db, user, args.get("name"), args.get("value"), "sonic")
        if saved is None:
            return f"ERROR: {problem}"
        await _count("api_variable_set")
        return f"SET {{{{{saved['name']}}}}} = {saved['value'][:200]}. Use it in a request as {{{{{saved['name']}}}}}."
    return "ERROR: `action` is list, save or set_variable."
