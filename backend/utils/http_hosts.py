"""The hosts an admin has approved for Sonic's WRITE requests (POST, PUT, PATCH, DELETE: backend/utils/api_requests.py). Reads (GET, HEAD, OPTIONS) go to any public host, as the page reader does; a write
goes only to a host on this list, and only after the person presses Send on a card.

One global list, edited by a Global_Admin on the Sonic Health page. It is set by an admin and never by a conversation, so nothing a person says to Sonic can add to it. Exact host names only: no wildcard,
no address, no port (an approved host is approved on every port; the server still refuses private and internal addresses whatever is listed). A shared host such as `something.vercel.app` is one name:
approve only a host whose owner is you or has agreed to be tested.

The list is kept in the `http_hosts` collection: {host, note, added_by, added_at}. Nothing about a request is stored."""
import ipaddress
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

COLLECTION = "http_hosts"
MAX_HOSTS = 100
MAX_NOTE = 120
_HOST_RE = re.compile(r"^(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


def normalize_host(text: Any) -> Tuple[str, str]:
    """(the host, "") or ("", why not). Accepts a pasted address and keeps only its host name."""
    raw = str(text or "").strip().lower()
    raw = re.sub(r"^[a-z][a-z0-9+.-]*://", "", raw).split("/", 1)[0].split("?", 1)[0].rstrip(".")
    if not raw:
        return "", "Enter a host name such as api.example.com."
    if "@" in raw:
        return "", "A host name only, with no user name."
    if ":" in raw:
        return "", "A host name only, with no port: an approved host is approved on every port."
    if "*" in raw:
        return "", "No wildcards: approve exact host names."
    try:
        ipaddress.ip_address(raw)
        return "", "A host name, not an IP address."
    except ValueError:
        pass
    if not _HOST_RE.match(raw):
        return "", "That is not a public host name (it needs a domain like api.example.com)."
    return raw, ""


def list_hosts(db: Any) -> List[Dict[str, Any]]:
    rows = list(db[COLLECTION].find({}, {"_id": 0}))
    return sorted(({"host": r.get("host"), "note": r.get("note") or "", "added_by": r.get("added_by") or "", "added_at": r.get("added_at") or ""} for r in rows), key=lambda r: str(r["host"]))


def is_listed(db: Any, host: str) -> bool:
    return bool(host) and db[COLLECTION].find_one({"host": host}, {"_id": 0}) is not None


def add_host(db: Any, host: Any, note: Any, admin: str, now: Optional[datetime] = None) -> Tuple[Optional[Dict[str, Any]], str]:
    """(the record, "") or (None, why not). Adding a host that is already listed updates its note."""
    name, problem = normalize_host(host)
    if not name:
        return None, problem
    note_text = " ".join(str(note or "").split())[:MAX_NOTE]
    if is_listed(db, name):
        db[COLLECTION].update_one({"host": name}, {"$set": {"note": note_text}})
        return next(r for r in list_hosts(db) if r["host"] == name), ""
    if len(list_hosts(db)) >= MAX_HOSTS:
        return None, f"The list holds {MAX_HOSTS} hosts. Remove one first."
    record = {"host": name, "note": note_text, "added_by": str(admin or "")[:80], "added_at": (now or datetime.now(timezone.utc)).isoformat()}
    db[COLLECTION].insert_one(dict(record))
    return record, ""


def remove_host(db: Any, host: Any) -> bool:
    name, _ = normalize_host(host)
    if not name:
        return False
    return db[COLLECTION].delete_one({"host": name}).deleted_count > 0
