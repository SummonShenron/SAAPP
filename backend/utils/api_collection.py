"""A person's own API workbench for Sonic's request tool (2026-12-09): variables and saved requests. Each person's, never shared, never shown to anyone else.

- A VARIABLE is a name and a value, used in a request as {{name}}. A plain one may be set by the person, by Sonic when asked, or from a response ("json data.id as pet_id"); Sonic sees its value.
- A SECRET is a variable set only on the Integrations page (never through a chat), stored encrypted (backend/utils/secret_utils.py), bound to ONE exact host, and sent only to that host. Sonic sees its
  name and host, never its value; a response that echoes it back has it blanked out before Sonic reads it. A request that uses one never follows a redirect.
- A SAVED REQUEST is a request's template (method, address, headers, body, checks, save lines, with {{names}} as written), kept under a name so it can be run again.

Pure functions plus small store functions over `db` (Mongo, or FakeDB in tests). Nothing is logged here."""
import json
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote, urlsplit

from backend.utils import api_requests as ar
from backend.utils import http_hosts
from backend.utils.secret_utils import decrypt_secret, encrypt_secret

VARIABLES = "api_variables"
SAVED = "api_saved_requests"
MAX_VARIABLES = 50
MAX_SAVED = 100
MAX_VALUE = 2_000
MAX_SECRET = 4_000
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,39}$")
_SAVED_NAME = re.compile(r"^[a-z0-9][a-z0-9 _.-]{0,59}$")
REDACTED = "[secret not shown]"


def _now(now: Optional[datetime]) -> str:
    return (now or datetime.now(timezone.utc)).isoformat()


def normalize_placeholders(text: str) -> str:
    """"{{ token }}" -> "{{token}}", so one form is checked and filled."""
    return ar.PLACEHOLDER.sub(lambda m: "{{" + m.group(1) + "}}", text)


# ---- variables --------------------------------------------------------------------------------------------------------------------------------------------

def check_name(name: Any) -> Tuple[str, str]:
    text = str(name or "").strip()
    if not _NAME.match(text):
        return "", "A variable name is letters, digits and _ (starting with a letter or _), up to 40 characters, like pet_id."
    return text, ""


def plain_problem(name: str, value: Any) -> str:
    """Why this cannot be a plain variable, or "". A credential belongs in a secret; "{{" would let one variable pull in another."""
    text = str(value if value is not None else "")
    if len(text) > MAX_VALUE:
        return f"A value is at most {MAX_VALUE:,} characters."
    if "{{" in text or "}}" in text:
        return "A value cannot contain {{ or }}."
    if any(ord(ch) < 32 and ch not in "\t" for ch in text):
        return "A value is one line of text."
    if ar.looks_like_credential(name, text):
        return f"'{name}' looks like a credential, so it can only be a secret, saved on the Integrations page (APIs tab)."
    return ""


def _rows(db: Any, username: str) -> List[Dict[str, Any]]:
    return list(db[VARIABLES].find({"username": username}, {"_id": 0})) if db is not None else []


def secrets_of(db: Any, username: str) -> Dict[str, Dict[str, Any]]:
    """The person's secrets by name, as stored (the value still encrypted)."""
    return {r["name"]: r for r in _rows(db, username) if r.get("secret")}


def list_variables(db: Any, username: str) -> List[Dict[str, Any]]:
    """What the page and Sonic may see: a secret's name and host, never its value."""
    shown = []
    for row in sorted(_rows(db, username), key=lambda r: r.get("name", "").lower()):
        item = {"name": row.get("name"), "secret": bool(row.get("secret")), "source": row.get("source") or "page", "updated_at": row.get("updated_at") or ""}
        if item["secret"]:
            item["host"] = row.get("host") or ""
        else:
            item["value"] = row.get("value") or ""
        shown.append(item)
    return shown


def _existing(db: Any, username: str, name: str) -> Optional[Dict[str, Any]]:
    return db[VARIABLES].find_one({"username": username, "name": name}, {"_id": 0})


def _room_for(db: Any, username: str, name: str) -> str:
    if _existing(db, username, name) is None and db[VARIABLES].count_documents({"username": username}) >= MAX_VARIABLES:
        return f"You can keep {MAX_VARIABLES} variables. Remove one first."
    return ""


def set_plain(db: Any, username: str, name: Any, value: Any, source: str, now: Optional[datetime] = None) -> Tuple[Optional[Dict[str, Any]], str]:
    """(the variable as shown, "") or (None, why not). A plain variable never replaces a secret of the same name."""
    clean, problem = check_name(name)
    if not clean:
        return None, problem
    text = str(value if value is not None else "")
    problem = plain_problem(clean, text)
    if problem:
        return None, problem
    existing = _existing(db, username, clean)
    if existing and existing.get("secret"):
        return None, f"'{clean}' is a secret. A secret is changed only on the Integrations page."
    problem = _room_for(db, username, clean)
    if problem:
        return None, problem
    record = {"username": username, "name": clean, "secret": False, "value": text, "source": source, "updated_at": _now(now)}
    db[VARIABLES].update_one({"username": username, "name": clean}, {"$set": record}, upsert=True)
    return {"name": clean, "secret": False, "value": text, "source": source, "updated_at": record["updated_at"]}, ""


def set_secret(db: Any, username: str, name: Any, value: Any, host: Any, now: Optional[datetime] = None) -> Tuple[Optional[Dict[str, Any]], str]:
    """(the secret as shown, without its value, "") or (None, why not). Raises SecretStorageNotConfigured when the server cannot encrypt."""
    clean, problem = check_name(name)
    if not clean:
        return None, problem
    text = str(value if value is not None else "").strip()
    if not text:
        return None, "Enter the secret's value."
    if len(text) > MAX_SECRET or any(ord(ch) < 32 for ch in text) or "{{" in text:
        return None, f"A secret is one line of at most {MAX_SECRET:,} characters."
    bound, problem = http_hosts.normalize_host(host)
    if not bound:
        return None, f"A secret is sent to one host only. {problem}"
    problem = _room_for(db, username, clean)
    if problem:
        return None, problem
    record = {"username": username, "name": clean, "secret": True, "value_enc": encrypt_secret(text), "host": bound, "source": "page", "updated_at": _now(now)}
    db[VARIABLES].update_one({"username": username, "name": clean}, {"$set": record, "$unset": {"value": ""}}, upsert=True)
    return {"name": clean, "secret": True, "host": bound, "source": "page", "updated_at": record["updated_at"]}, ""


def remove_variable(db: Any, username: str, name: Any) -> bool:
    clean, _ = check_name(name)
    return bool(clean) and db[VARIABLES].delete_one({"username": username, "name": clean}).deleted_count > 0


# ---- filling a request in ---------------------------------------------------------------------------------------------------------------------------------

def _fill_plain(text: str, plain: Dict[str, str], secrets: Dict[str, Dict[str, Any]], unknown: List[str]) -> str:
    def one(match: "re.Match[str]") -> str:
        name = match.group(1)
        if name in plain:
            return plain[name]
        if name not in secrets and name not in unknown:
            unknown.append(name)
        return "{{" + name + "}}"

    return ar.PLACEHOLDER.sub(one, text)


def fill_plain_args(args: Dict[str, Any], db: Any, username: str) -> Tuple[Optional[Dict[str, Any]], Dict[str, Dict[str, Any]], str]:
    """(the arguments with every plain {{name}} filled in and each secret left as {{name}}, the person's secrets by name, "") or (None, {}, why not). A secret's value is not read here."""
    rows = _rows(db, username)
    plain = {r["name"]: str(r.get("value") or "") for r in rows if not r.get("secret")}
    secrets = {r["name"]: r for r in rows if r.get("secret")}
    unknown: List[str] = []
    filled = dict(args)
    filled["url"] = _fill_plain(normalize_placeholders(str(args.get("url") or "")), plain, secrets, unknown)
    headers = args.get("headers")
    if isinstance(headers, list):
        filled["headers"] = [_fill_plain(normalize_placeholders(line), plain, secrets, unknown) if isinstance(line, str) else line for line in headers]
    elif isinstance(headers, dict):
        filled["headers"] = {k: _fill_plain(normalize_placeholders(str(v)), plain, secrets, unknown) for k, v in headers.items()}
    body = args.get("body")
    if body not in (None, ""):
        text = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
        filled["body"] = _fill_plain(normalize_placeholders(text), plain, secrets, unknown)
    if unknown:
        known = ", ".join(sorted([*plain, *secrets])) or "none yet"
        return None, {}, (f"ERROR: there is no variable called {', '.join('{{' + n + '}}' for n in unknown)}. Your variables: {known}. A plain one can be set with api_saved (set_variable) or "
                          "saved from a response; a secret only on the Integrations page (APIs tab).")
    return filled, secrets, ""


def secret_problem(request: Dict[str, Any], secrets: Dict[str, Dict[str, Any]]) -> Tuple[List[str], str]:
    """(the secrets this request uses, "") or ([], why it may not use them): every secret must be bound to exactly the host the request goes to."""
    left = ar.placeholders(request)
    missing = [name for name in left if name not in secrets]
    if missing:
        return [], f"ERROR: there is no secret called {', '.join('{{' + n + '}}' for n in missing)} any more, so nothing was sent. Ask the person to save it on the Integrations page (APIs tab)."
    used = left
    host = ar.host_of(request["url"])
    for name in used:
        bound = secrets[name].get("host") or ""
        if bound != host:
            return [], f"ERROR: the secret {{{{{name}}}}} is only sent to {bound or 'its own host'}, and this request goes to {host}. Nothing was sent."
    return used, ""


def secret_values(secrets: Dict[str, Dict[str, Any]], names: List[str]) -> Tuple[Dict[str, str], str]:
    """({name: value}, "") or ({}, why not). The only place a secret is decrypted; called just before sending."""
    values = {}
    for name in names:
        value = decrypt_secret(secrets[name].get("value_enc") or "")
        if not value:
            return {}, f"ERROR: the secret {{{{{name}}}}} could not be read on the server. Ask the person to save it again on the Integrations page."
        values[name] = value
    return values, ""


def with_secrets(request: Dict[str, Any], values: Dict[str, str]) -> Dict[str, Any]:
    """A copy of the request with each secret put in: quoted in the address, as written in headers and the body."""
    def put(text: str, quoted: bool) -> str:
        return ar.PLACEHOLDER.sub(lambda m: (quote(values[m.group(1)], safe="") if quoted else values[m.group(1)]) if m.group(1) in values else m.group(0), text)

    return {**request, "url": put(request["url"], True), "headers": {k: put(v, False) for k, v in request["headers"].items()},
            "body": put(request["body"], False) if request.get("body") is not None else None, "secrets": sorted(values)}


def redact(text: str, values: Dict[str, str]) -> str:
    """Blanks out every secret value (as written and as quoted in an address) from what Sonic or the person is shown."""
    for value in sorted(values.values(), key=len, reverse=True):
        if len(value) >= 4:
            text = text.replace(value, REDACTED).replace(quote(value, safe=""), REDACTED)
    return text


def save_captures(db: Any, username: str, found: List[Dict[str, Any]], values: Dict[str, str], now: Optional[datetime] = None) -> List[str]:
    """Stores each value saved from a response as a plain variable. One line per save line, for the report."""
    lines = []
    for item in found:
        name, value = item["name"], item["value"]
        if value is None:
            lines.append(f"NOT SAVED {name} ({item['detail']})")
            continue
        if any(len(v) >= 4 and v in value for v in values.values()):
            lines.append(f"NOT SAVED {name} (it contains a secret)")
            continue
        saved, problem = set_plain(db, username, name, value, "response", now)
        if saved is None:
            lines.append(f"NOT SAVED {name} ({problem})")
        else:
            lines.append(f"SAVED {{{{{name}}}}} = {value if len(value) <= 120 else value[:117] + '...'}")
    return lines


# ---- saved requests ---------------------------------------------------------------------------------------------------------------------------------------

TEMPLATE_FIELDS = ("method", "url", "headers", "body", "checks", "save")


def check_saved_name(name: Any) -> Tuple[str, str]:
    text = " ".join(str(name or "").split()).lower()
    if not _SAVED_NAME.match(text):
        return "", "A saved request's name is up to 60 letters, digits, spaces, - _ or ., like 'create pet'."
    return text, ""


def _validation_copy(template: Dict[str, Any]) -> Dict[str, Any]:
    """The template with any {{name}} in the host written as a stand-in, so its shape can be checked before the variable is filled in."""
    url = re.sub(r"^\{\{[A-Za-z_][A-Za-z0-9_]*\}\}", "https://placeholder.example", str(template.get("url") or ""))       # "{{base_url}}/pets"
    try:
        netloc = urlsplit(url).netloc
    except ValueError:
        return {**template, "url": url}
    if "{{" in netloc:
        url = url.replace(netloc, ar.PLACEHOLDER.sub("placeholder", netloc), 1)
    return {**template, "url": url}


def template_of(args: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], str]:
    """(the template to keep, "") or (None, why not). It must read as a request, with its {{names}} as written."""
    template: Dict[str, Any] = {}
    template["method"] = str(args.get("method") or "GET").strip().upper()
    template["url"] = normalize_placeholders(str(args.get("url") or "").strip())
    headers = args.get("headers") or []
    if isinstance(headers, dict):
        headers = [f"{k}: {v}" for k, v in headers.items()]
    template["headers"] = [normalize_placeholders(line) if isinstance(line, str) else line for line in headers] if isinstance(headers, list) else headers
    body = args.get("body")
    template["body"] = None if body in (None, "") else normalize_placeholders(body if isinstance(body, str) else json.dumps(body, ensure_ascii=False))
    template["checks"] = args.get("checks") or []
    template["save"] = args.get("save") or []
    parsed = ar.parse_request(_validation_copy(template))
    if isinstance(parsed, str):
        return None, parsed
    template["checks"], template["save"] = parsed["check_lines"], parsed["capture_lines"]
    return template, ""


def save_request(db: Any, username: str, name: Any, args: Dict[str, Any], now: Optional[datetime] = None) -> Tuple[Optional[Dict[str, Any]], str]:
    clean, problem = check_saved_name(name)
    if not clean:
        return None, problem
    template, problem = template_of(args)
    if template is None:
        return None, problem
    exists = db[SAVED].find_one({"username": username, "name": clean}, {"_id": 0}) is not None
    if not exists and db[SAVED].count_documents({"username": username}) >= MAX_SAVED:
        return None, f"You can keep {MAX_SAVED} saved requests. Remove one first."
    record = {"username": username, "name": clean, **template, "updated_at": _now(now)}
    db[SAVED].update_one({"username": username, "name": clean}, {"$set": record}, upsert=True)
    return {k: v for k, v in record.items() if k != "username"}, ""


def list_saved(db: Any, username: str) -> List[Dict[str, Any]]:
    rows = db[SAVED].find({"username": username}, {"_id": 0})
    return sorted(({k: v for k, v in r.items() if k != "username"} for r in rows), key=lambda r: r.get("name", ""))


def get_saved(db: Any, username: str, name: Any) -> Optional[Dict[str, Any]]:
    clean, _ = check_saved_name(name)
    row = db[SAVED].find_one({"username": username, "name": clean}, {"_id": 0}) if clean and db is not None else None
    return {k: v for k, v in row.items() if k != "username"} if row else None


def remove_saved(db: Any, username: str, name: Any) -> bool:
    clean, _ = check_saved_name(name)
    return bool(clean) and db[SAVED].delete_one({"username": username, "name": clean}).deleted_count > 0


def merge_saved(saved: Dict[str, Any], args: Dict[str, Any]) -> Dict[str, Any]:
    """The saved template, with each field the call gives replacing the saved one."""
    merged = {field: saved.get(field) for field in TEMPLATE_FIELDS}
    for field in TEMPLATE_FIELDS:
        if args.get(field) not in (None, "", [], {}):
            merged[field] = args[field]
    return merged


def describe(db: Any, username: str) -> str:
    """What api_saved (list) tells Sonic: saved requests and variables; a secret by name and host only."""
    saved = list_saved(db, username)
    variables = list_variables(db, username)
    lines = [f"SAVED REQUESTS ({len(saved)}):"] + ([f"- {r['name']}: {r['method']} {r['url']}" + (f" (checks: {'; '.join(r['checks'])})" if r.get("checks") else "") for r in saved] or ["(none)"])
    lines.append(f"VARIABLES ({len(variables)}), used as {{{{name}}}}:")
    for v in variables:
        if v["secret"]:
            lines.append(f"- {v['name']}: a secret, sent only to {v['host']} (its value is never shown)")
        else:
            value = v["value"] if len(v["value"]) <= 200 else v["value"][:197] + "..."
            lines.append(f"- {v['name']} = {value}" + (" (saved from a response: another system's text)" if v["source"] == "response" else ""))
    if not variables:
        lines.append("(none)")
    return "\n".join(lines)
