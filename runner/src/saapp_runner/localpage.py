"""What the runner will open in a browser, and what it takes from the page. All of it is rules and data: no browser is started here (browser.py does that).

THE ADDRESS IS DECIDED HERE, ON THIS MACHINE, NEVER BY THE SERVER. A look names a page; the runner checks the address with these rules again, even when the server handed it out:
- only `http` (not file:, chrome:, data:, javascript:, view-source:, ftp: or anything else);
- only this machine: `localhost`, `127.0.0.1` or `[::1]`, exactly (not `localhost.evil.com`, not `127.0.0.1.nip.io`, not a LAN address like 192.168.1.5);
- no user name or password in the address, a real port from 1 to 65535, an ordinary path and query, no control characters, and a sane length.
When the person's approval covered a particular server (a preview session), the port must also be that server's.
"""
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "::1")
MAX_URL_CHARS = 400
_PATH_RE = re.compile(r"^/[A-Za-z0-9/_.~%:@!$&'()*+,;=\-]*$")
_QUERY_RE = re.compile(r"^[A-Za-z0-9/_.~%:@!$&'()*+,;=?\-]*$")

# (width, height, device scale factor, mobile): what the browser pretends to be. `phone` is a current mid-size phone, `tablet` a portrait tablet, `desktop` a laptop window.
DEVICES: Dict[str, Tuple[int, int, float, bool]] = {"phone": (390, 844, 2.0, True), "tablet": (820, 1180, 2.0, True), "desktop": (1280, 800, 1.0, False)}
MOBILE_USER_AGENT = "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Mobile Safari/537.36"

TEXT_CHARS = 6000
CONSOLE_LINES = 10
LINE_CHARS = 200
FAILED_LINES = 10
WIDE_ELEMENTS = 6
SCREENSHOT_B64_CAP = 900_000          # about 650 KB of image; a bigger one is taken again smaller
LOOK_SECONDS = 30.0                   # the whole look, start to finish


class LookRefused(Exception):
    """The address or the device is not one the runner will open."""


def clean_device(name: Any) -> str:
    device = str(name or "desktop").strip().lower()
    if device not in DEVICES:
        raise LookRefused(f"the device must be one of {', '.join(DEVICES)}.")
    return device


def parse_address(url: Any) -> Tuple[str, int, str]:
    """(host, port, path with query) for an address this runner may open, or a LookRefused saying why not. Pure."""
    text = str(url or "").strip()
    if not text or len(text) > MAX_URL_CHARS:
        raise LookRefused("the address is empty or too long.")
    if any(ord(ch) < 33 or ord(ch) == 127 for ch in text):
        raise LookRefused("the address has spaces or control characters in it.")
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:
        raise LookRefused("the address could not be read.") from None
    if parts.scheme != "http":
        raise LookRefused("only http addresses are opened (not file:, chrome:, data:, javascript: or others).")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise LookRefused("an address with a user name or password in it is not opened.")
    host = (parts.hostname or "").lower()
    if host not in LOOPBACK_HOSTS:
        raise LookRefused("only pages on this computer are opened: localhost, 127.0.0.1 or [::1].")
    if port is None:
        port = 80
    if not 1 <= port <= 65535:
        raise LookRefused("the port must be from 1 to 65535.")
    path = parts.path or "/"
    if not _PATH_RE.match(path) or not _QUERY_RE.match(parts.query or ""):
        raise LookRefused("the path has characters that are not allowed.")
    return host, port, path + (f"?{parts.query}" if parts.query else "")


def build_address(host: str, port: int, path: str) -> str:
    shown = f"[{host}]" if ":" in host else host
    return f"http://{shown}:{port}{path}"


def allowed_address(url: Any, port: Any = None) -> str:
    """The address to open, rebuilt from its parts, or a LookRefused. With `port` (the managed server's, or a list of the project's managed servers' ports), any other port is refused. Pure."""
    host, found, path = parse_address(url)
    if port is not None:
        ports = [port] if isinstance(port, int) else [int(p) for p in port]
        if found not in ports:
            shown = ", ".join(str(p) for p in ports) or "none"
            raise LookRefused(f"the approval covers the servers on port {shown}, not port {found}." if len(ports) > 1 else f"the approval covers the server on port {shown}, not port {found}.")
    return build_address(host, found, path)


def is_loopback_request(url: str) -> bool:
    """Whether a request the page makes stays on this machine: an http(s) or ws(s) address whose host is loopback, or a page's own data:, blob: or about: content. Anything else is failed. Pure."""
    text = str(url or "")
    lowered = text.lower()
    if lowered.startswith(("data:", "blob:", "about:")):
        return True
    try:
        parts = urlsplit(text)
        host = (parts.hostname or "").lower()
    except ValueError:
        return False
    return parts.scheme in ("http", "https", "ws", "wss") and host in LOOPBACK_HOSTS


def blocked_host(url: str) -> str:
    """The host of a request that was failed, for the report (just the host: no path, no query). Pure."""
    try:
        return (urlsplit(str(url or "")).hostname or "unknown")[:80]
    except ValueError:
        return "unknown"


def one_line(text: Any, limit: int = LINE_CHARS) -> str:
    flat = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]+", " ", str(text or ""))).strip()
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


# What the runner asks the page for once it has loaded. A fixed script, never anything the server sent. It reads the page; it changes nothing.
FACTS_SCRIPT = """(() => {
  const w = __DEVICE_WIDTH__, layout = window.innerWidth, doc = document.documentElement, body = document.body || doc;
  const wide = [];
  for (const el of body.querySelectorAll('*')) {
    const r = el.getBoundingClientRect();
    if (r.width > 0 && r.height > 0 && r.right > w + 1) {
      const name = el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + (el.classList.length ? '.' + Array.from(el.classList).slice(0, 2).join('.') : '');
      wide.push({ el: name.slice(0, 80), right: Math.round(r.right), width: Math.round(r.width) });
      if (wide.length >= 40) break;
    }
  }
  wide.sort((a, b) => b.right - a.right);
  return JSON.stringify({
    title: document.title || '', url: location.href, text: (body.innerText || '').slice(0, 20000),
    layoutWidth: layout, scrollWidth: Math.max(doc.scrollWidth, body.scrollWidth), scrollHeight: Math.max(doc.scrollHeight, body.scrollHeight), wide: wide.slice(0, 12),
    viewportMeta: !!document.querySelector('meta[name=viewport]'),
  });
})()"""


def facts_script(device_width: int) -> str:
    """FACTS_SCRIPT for a window `device_width` pixels wide. The width is the DEVICE's, not the page's `innerWidth`: a mobile browser grows its layout width to fit content that sticks out, so
    `innerWidth` would hide exactly the overflow being looked for. Pure."""
    return FACTS_SCRIPT.replace("__DEVICE_WIDTH__", str(int(device_width)))


def shape_facts(raw: Any, device_size: Optional[Tuple[int, int]] = None) -> Dict[str, Any]:
    """The page's own answer to FACTS_SCRIPT as a bounded dict. `viewport` is the emulated window (`device_size`); `layout_width` is what the page laid itself out at, which differs on a mobile browser
    for a page with no viewport tag (980) or one that sticks out. Anything unexpected becomes empty rather than an error. Pure."""
    import json

    try:
        data = json.loads(raw) if isinstance(raw, str) else {}
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    width, height = device_size if device_size else (0, 0)
    layout = int(data["layoutWidth"]) if isinstance(data.get("layoutWidth"), (int, float)) else 0
    scroll_width = int(data.get("scrollWidth") or 0) if isinstance(data.get("scrollWidth"), (int, float)) else 0
    wide: List[Dict[str, Any]] = []
    for item in data.get("wide") or []:
        if isinstance(item, dict) and isinstance(item.get("right"), (int, float)):
            wide.append({"el": one_line(item.get("el"), 80), "right": int(item["right"]), "width": int(item.get("width") or 0)})
    text = re.sub(r"\n{3,}", "\n\n", str(data.get("text") or "")).strip()
    return {
        "title": one_line(data.get("title"), 120), "final_url": one_line(data.get("url"), MAX_URL_CHARS), "text": text[:TEXT_CHARS], "text_cut": len(text) > TEXT_CHARS,
        "viewport": [width, height], "layout_width": layout, "scroll_width": scroll_width,
        "scroll_height": int(data.get("scrollHeight") or 0) if isinstance(data.get("scrollHeight"), (int, float)) else 0,
        "overflow_x": bool(width and scroll_width > width + 1), "wide_elements": wide[:WIDE_ELEMENTS], "viewport_meta": data.get("viewportMeta") is True,
    }


def open_error(error_text: Any) -> str:
    """What to tell the person (and the model) when the browser could not open the page, by the browser's own error code. Each reason is said as what it is: a closed port is the person's server, but a failed name
    lookup or a blocked redirect is the look's own doing and must not be blamed on their setup (an early version told everyone "is the server running?" even for a lookup failure the runner itself caused). Pure."""
    code = one_line(error_text, 60)
    if "ERR_CONNECTION_REFUSED" in code or "ERR_CONNECTION_RESET" in code or "ERR_EMPTY_RESPONSE" in code:
        return f"The page could not be opened: nothing answered on that port ({code}). Is the server running there?"
    if "ERR_NAME_NOT_RESOLVED" in code or "ERR_ADDRESS_INVALID" in code:
        return f"The page could not be opened: the look's own browser could not look the address up ({code}). That is a fault in the look, not in the person's setup; do not blame their machine, and say so plainly."
    if "ERR_BLOCKED_BY_CLIENT" in code:
        return f"The page could not be opened ({code}): it sent the browser somewhere outside this computer, which a look never follows."
    if "ERR_UNSAFE_PORT" in code:
        return f"The page could not be opened ({code}): browsers refuse that port number outright, so choose another port for the server."
    if "ERR_TIMED_OUT" in code or "ERR_CONNECTION_TIMED_OUT" in code:
        return f"The page could not be opened ({code}): the server did not answer in time."
    return f"The page could not be opened ({code}). The server may not be running on that port, or the address may be wrong."


# ---- outside hosts a project's own pages need --------------------------------------------------------------------------------------------------
# A launch file may name, per server, the few outside hosts its pages cannot work without (a sign-in service's script, say): `"allowHosts": ["example.clerk.accounts.dev"]`. The start card shows them,
# and only a look inside THAT server's preview session may reach them, over https only. Everything else stays blocked. Exact names only: no wildcard, scheme, port, path or IP address.

MAX_HOSTS = 5
_HOST_RE = re.compile(r"^(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


def clean_hosts(items: Any) -> List[str]:
    """The outside hosts a launch file names for one server, lower-cased and without repeats, or LookRefused for anything that is not a plain host name. None means none. Pure."""
    if items is None:
        return []
    if not isinstance(items, list):
        raise LookRefused("allowHosts must be a list of host names.")
    if len(items) > MAX_HOSTS:
        raise LookRefused(f"allowHosts may name at most {MAX_HOSTS} hosts.")
    hosts: List[str] = []
    for item in items:
        text = item.strip().lower() if isinstance(item, str) else ""
        if not _HOST_RE.match(text) or text in LOOPBACK_HOSTS or text.endswith(".localhost"):
            raise LookRefused(f"{one_line(item, 60)!r} is not a plain host name like example.clerk.accounts.dev (no scheme, port, path, wildcard or IP address).")
        if text not in hosts:
            hosts.append(text)
    return hosts


def is_allowed_request(url: str, hosts: Any = ()) -> bool:
    """Whether a look lets a request through: anything on this machine (is_loopback_request), or https/wss to one of `hosts` exactly (never plain http, never a subdomain of one). Pure."""
    if is_loopback_request(url):
        return True
    if not hosts:
        return False
    try:
        parts = urlsplit(str(url or ""))
        host = (parts.hostname or "").lower()
    except ValueError:
        return False
    return parts.scheme in ("https", "wss") and host in hosts


# ---- clicking and typing inside a preview session ----------------------------------------------------------------------------------------------
# A look inside a preview session (the person approved starting the server on a card) may first do a few steps on the page, then report what it saw. Each step finds ONE element by the words it shows
# (its text, label, placeholder, aria-label or title) or by a CSS selector, and clicks it, types into it, presses a key, or waits. Nothing else: no scripts of Sonic's own run in the page.

MAX_ACTIONS = 8
FIND_CHARS = 200
VALUE_CHARS = 500
MAX_WAIT_MS = 5000
ACTION_SECONDS = 20.0                 # added to the look's time limit when it has steps
# key name -> (code, Windows virtual key code, the character it types or "")
KEYS: Dict[str, Tuple[str, int, str]] = {"Enter": ("Enter", 13, "\r"), "Tab": ("Tab", 9, ""), "Escape": ("Escape", 27, ""), "Backspace": ("Backspace", 8, ""), "Space": ("Space", 32, " "),
                                         "ArrowUp": ("ArrowUp", 38, ""), "ArrowDown": ("ArrowDown", 40, ""), "ArrowLeft": ("ArrowLeft", 37, ""), "ArrowRight": ("ArrowRight", 39, "")}


def _short(value: Any, limit: int, what: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise LookRefused(f"{what} must be some text.")
    if len(value) > limit or re.search(r"[\x00-\x1f\x7f]", value):
        raise LookRefused(f"{what} must be at most {limit} characters on one line, with no control characters.")
    return value


def clean_actions(items: Any) -> List[Dict[str, Any]]:
    """The steps a look does before it reports, checked: [{"do": "click", "find" | "selector"}, {"do": "type", "value", "find"? | "selector"?}, {"do": "press", "key"}, {"do": "wait", "ms"}], at most
    MAX_ACTIONS. Anything else raises LookRefused. None means none. Pure."""
    if items is None:
        return []
    if not isinstance(items, list):
        raise LookRefused("the steps must be a list.")
    if len(items) > MAX_ACTIONS:
        raise LookRefused(f"at most {MAX_ACTIONS} steps in one look.")
    steps: List[Dict[str, Any]] = []
    for number, item in enumerate(items, 1):
        if not isinstance(item, dict):
            raise LookRefused(f"step {number} is not a step.")
        do = item.get("do")
        step: Dict[str, Any] = {"do": do}
        if do in ("click", "type"):
            find, selector = item.get("find"), item.get("selector")
            if find is not None and selector is not None:
                raise LookRefused(f"step {number}: give find or selector, not both.")
            if find is not None:
                step["find"] = _short(find, FIND_CHARS, f"step {number}'s find").strip()
            elif selector is not None:
                step["selector"] = _short(selector, FIND_CHARS, f"step {number}'s selector").strip()
            elif do == "click":
                raise LookRefused(f"step {number}: a click needs find (the words on the element) or selector.")
            if do == "type":
                value = item.get("value")
                if not isinstance(value, str) or len(value) > VALUE_CHARS or re.search(r"[\x00-\x08\x0b-\x1f\x7f]", value):
                    raise LookRefused(f"step {number}: type needs value, at most {VALUE_CHARS} characters with no control characters.")
                step["value"] = value
        elif do == "press":
            if item.get("key") not in KEYS:
                raise LookRefused(f"step {number}: key must be one of {', '.join(KEYS)}.")
            step["key"] = item["key"]
        elif do == "wait":
            ms = item.get("ms")
            if isinstance(ms, bool) or not isinstance(ms, int) or not 0 < ms <= MAX_WAIT_MS:
                raise LookRefused(f"step {number}: wait needs ms, a whole number from 1 to {MAX_WAIT_MS}.")
            step["ms"] = ms
        else:
            raise LookRefused(f"step {number}: do must be click, type, press or wait.")
        steps.append(step)
    return steps


def describe_action(step: Dict[str, Any]) -> str:
    """One step in a few words, for the card and the report. Pure."""
    where = f" {one_line(step['find'], 60)!r}" if step.get("find") else f" {one_line(step['selector'], 60)}" if step.get("selector") else ""
    if step.get("do") == "type":
        return f"type {one_line(step.get('value'), 60)!r}" + (f" into{where}" if where else "")
    if step.get("do") == "press":
        return f"press {step.get('key')}"
    if step.get("do") == "wait":
        return f"wait {step.get('ms')} ms"
    return f"click{where}"


# Finds ONE element for a step and returns where to click it: {"ok", "x", "y", "tag", "label", "matches"} or {"ok": false, "why"}. Words are matched against what a person sees on the element (its text,
# label, placeholder, aria-label, title, alt or value), exact before contained, case-insensitively, visible elements only; a selector is used as it is. The element is scrolled into view first.
FIND_SCRIPT = """((find, selector) => {
  const visible = (el) => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const words = (el) => {
    const parts = [el.innerText, el.getAttribute('aria-label'), el.getAttribute('placeholder'), el.getAttribute('title'), el.getAttribute('alt'), el.value];
    if (el.id) { const label = document.querySelector('label[for="' + CSS.escape(el.id) + '"]'); if (label) parts.push(label.innerText); }
    return parts.filter((p) => typeof p === 'string' && p.trim()).map((p) => p.replace(/\\s+/g, ' ').trim().toLowerCase());
  };
  let candidates = [];
  if (selector) {
    try { candidates = Array.from(document.querySelectorAll(selector)).filter(visible); } catch (e) { return { ok: false, why: 'that selector is not valid CSS' }; }
  } else {
    const want = find.replace(/\\s+/g, ' ').trim().toLowerCase();
    const pool = Array.from(document.querySelectorAll('button, a, input, textarea, select, label, summary, option, [role], [tabindex], [contenteditable=""], [contenteditable="true"], [aria-label], [title], [placeholder]')).filter(visible);
    const exact = pool.filter((el) => words(el).some((w) => w === want));
    candidates = exact.length ? exact : pool.filter((el) => words(el).some((w) => w.includes(want)));
    if (!candidates.length) {
      const leaves = Array.from(document.querySelectorAll('body *')).filter((el) => el.children.length === 0 && visible(el) && (el.innerText || '').replace(/\\s+/g, ' ').trim().toLowerCase() === want);
      candidates = leaves;
    }
    candidates = candidates.filter((el) => !candidates.some((other) => other !== el && el.contains(other)));     // the innermost match, not every wrapper around it
  }
  if (!candidates.length) return { ok: false, why: 'nothing visible on the page matches it' };
  const el = candidates[0];
  el.scrollIntoView({ block: 'center', inline: 'center' });
  const r = el.getBoundingClientRect();
  const label = (el.getAttribute('aria-label') || el.innerText || el.getAttribute('placeholder') || el.getAttribute('title') || '').replace(/\\s+/g, ' ').trim().slice(0, 80);
  return { ok: true, x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2), tag: el.tagName.toLowerCase(), label: label, matches: candidates.length };
})"""


def find_script(step: Dict[str, Any]) -> str:
    """The FIND_SCRIPT call for one step, its words or selector passed as JSON string literals (never pasted into the code). Pure."""
    import json

    return f"{FIND_SCRIPT}({json.dumps(step.get('find') or '')}, {json.dumps(step.get('selector') or '')})"
