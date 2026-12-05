"""What wrote a reply and what it was shown: a small stamp kept on each reply, so a thumbs-up or thumbs-down can be told apart by voice.

WHY (Jack, 2026-11-08). He is running a mix of the standard voice (Gemini 3.6 Flash) and Claude Haiku and will rate turns to keep tuning the Haiku voice. A feedback record held the prompt, the first 400 characters of the reply, the rating, a reason and a tag, and nothing
about which model wrote the reply or which voice examples and people notes it was given, so a rating could not be traced to either. The stamp fixes that.

WHAT IT HOLDS: `label` (the voice that wrote the reply: "flash" for the standard voice, "gpt", "haiku", "lite", or "other"), `tier` (the tier that actually wrote it: standard, lite or haiku), `reason` (why the reply tier was chosen: one of reply_tier.REASONS), `choice`
(the person's base-model setting), `examples` and `notes` (the ids of the voice examples and the people notes the reply was shown, at most two of each), and three more added 2026-11-14 so that a thumb can be traced to
what Sonic was trying to do and not only to which model wrote it: `stakes` (how much the turn mattered, whatever the setting: one of reply_tier.STAKES, or "none"), `record` ("none", "offered": a case from Sonic's own
record was in the prompt, or "cited": and the reply used it) and `facts` (the ids of the situation facts the reply was shown, at most two). IDS AND LABELS ONLY: no text of the reply, the question, an example or a note.

WHERE IT GOES. On the reply message (it is saved with the conversation, so it survives a restart), and, when the person rates that reply, copied onto the feedback record. `find` locates the stamped reply by its text among the person's conversations held in memory.
The Sonic Health feedback page counts feedback by voice, by example and by note (`summarize`). A reply written before this existed has no stamp and its feedback is counted as unstamped.
"""
import re
from typing import Any, Dict, Iterable, List, Optional

from backend.utils import message_store, reply_tier

KEY = "voice"
LABELS = ("flash", "gpt", "haiku", "lite", "sonnet", "other")
TIERS = (reply_tier.STANDARD, reply_tier.LITE, reply_tier.HAIKU, "sonnet", "other")      # "sonnet": the capped stronger voice (backend/utils/top_tier.py TIER)
CHOICES = ("gemini", "gpt", "lite", "haiku", "auto")
MAX_IDS = 2
RECORD_STATES = ("none", "offered", "cited")
SEARCH_LAST_MESSAGES = 80
MATCH_CHARS = 160
_ID_RE = re.compile(r"^[a-z][a-z0-9_]{2,60}$")
_JOKE_ID_RE = re.compile(r"^[a-z][a-z_]{2,60}$")
_TAG_RE = re.compile(r"<<<.*?>>>", re.DOTALL)


def label_for(tier: str, choice: str) -> str:
    """The voice that wrote a reply, by the tier that did and the person's setting: the standard tier is Flash unless they chose GPT. Pure."""
    if tier == reply_tier.HAIKU:
        return "haiku"
    if tier == reply_tier.LITE:
        return "lite"
    if tier == "sonnet":
        return "sonnet"
    if tier == reply_tier.STANDARD:
        return "gpt" if choice == "gpt" else "flash"
    return "other"


def _ids(raw: Any) -> List[str]:
    return [i for i in (raw or []) if isinstance(i, str) and _ID_RE.match(i)][:MAX_IDS]


def build(tier: Any, reason: Any, choice: Any, example_ids: Iterable[Any] = (), note_ids: Iterable[Any] = (), stakes: Any = reply_tier.NO_STAKES, record: Any = "none", fact_ids: Iterable[Any] = (), joke: Any = "none") -> Dict[str, Any]:
    """The stamp for a reply. Anything outside the fixed lists becomes "other" (or "none" for the three added fields), so nothing but a label and an id can be stored. Pure."""
    tier = tier if tier in TIERS else "other"
    choice = choice if choice in CHOICES else "other"
    return {
        "label": label_for(tier, choice),
        "tier": tier,
        "reason": reason if reason in reply_tier.REASONS else "other",
        "choice": choice,
        "examples": _ids(list(example_ids or [])),
        "notes": _ids(list(note_ids or [])),
        "stakes": stakes if stakes in reply_tier.STAKES else reply_tier.NO_STAKES,
        "record": record if record in RECORD_STATES else "none",
        "facts": _ids(list(fact_ids or [])),
        "joke": joke if isinstance(joke, str) and (joke == "none" or _JOKE_ID_RE.match(joke)) else "none",          # the id of the joke told in this reply (backend/utils/jokes.py), or "none"
    }


def clean(raw: Any) -> Optional[Dict[str, Any]]:
    """A stamp read back from storage or from a message, made safe again, or None when it is not one. Pure."""
    if not isinstance(raw, dict) or raw.get("label") not in LABELS:
        return None
    return build(raw.get("tier"), raw.get("reason"), raw.get("choice"), raw.get("examples"), raw.get("notes"), raw.get("stakes"), raw.get("record"), raw.get("facts"), raw.get("joke")) | {"label": raw["label"]}


def _head(text: Any) -> str:
    return re.sub(r"\s+", " ", _TAG_RE.sub("", str(text or ""))).strip()[:MATCH_CHARS]


def find(sessions: Dict[str, Any], username: str, text: str) -> Optional[Dict[str, Any]]:
    """The stamp of the person's most recent reply whose text starts the way `text` does, among their conversations held in memory (`sessions` is {"username::session": [messages]}), or None. Pure."""
    wanted = _head(text)
    if not wanted or not username:
        return None
    prefix = f"{username}::"
    for key, messages in (sessions or {}).items():
        if not str(key).startswith(prefix):
            continue
        for message in reversed(list(messages or [])[-SEARCH_LAST_MESSAGES:]):
            kwargs = getattr(message, "additional_kwargs", None) or {}
            if getattr(message, "type", "") == "ai" and kwargs.get(KEY) and _head(getattr(message, "content", "")) == wanted:
                return clean(kwargs[KEY])
    return None


SEARCH_SAVED_CONVERSATIONS = 10


def find_saved(db: Any, username: str, text: str) -> Optional[Dict[str, Any]]:
    """The stamp of the person's most recent saved reply whose text starts the way `text` does, read from their SAVED conversations (their most recently updated few, the last SEARCH_LAST_MESSAGES messages of each),
    or None. The fallback for `find`: the server holds a conversation in memory only after it has been used since the last restart, and on 2026-11-09 six of Jack's nine thumbs (on replies that were stamped and saved)
    found nothing there, so the stamp was lost. Blocking (a database read); never raises."""
    wanted = _head(text)
    if db is None or not wanted or not username:
        return None
    try:
        rows = db["conversations"].find({"username": username}, {"_id": 0, "updated_at": 1, "session_id": 1, "split": 1, "messages": {"$slice": -SEARCH_LAST_MESSAGES}}).sort("updated_at", -1).limit(SEARCH_SAVED_CONVERSATIONS)
        for row in rows:
            saved = message_store.last(db, username, row["session_id"], SEARCH_LAST_MESSAGES)[0] if row.get(message_store.SPLIT) else list(row.get("messages") or [])
            for message in reversed(saved):
                if message.get("type") == "ai" and message.get(KEY) and _head(message.get("content")) == wanted:
                    return clean(message[KEY])
    except Exception:
        return None
    return None


# What a person can say was wrong with the VOICE of a reply, on the thumbs-down card (Chat.tsx). Jack, 2026-11-11: the blind A/B tests record a winner, not how often a model's replies lack substance, repeat him or miss how he feels,
# so the rate has to come from real use: each of these is a reason on a rated reply, and the Health page counts them by the voice that wrote it.
VOICE_QUALITY_TAGS = ("repeated_me", "nothing_new", "didnt_attune")


def summarize(rows: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """Counts of a person's thumbs by voice, by example and by note, from feedback rows that carry a stamp (`voice`) and a polarity ("positive" or "negative", already read by correction_kinds). Rows
    without a stamp are only counted. A thumbs-down whose reason (`tag`) is one of VOICE_QUALITY_TAGS is also counted under its voice in `reasons`. Counts and ids only. Pure."""
    labels: Dict[str, Dict[str, int]] = {}
    examples: Dict[str, Dict[str, int]] = {}
    notes: Dict[str, Dict[str, int]] = {}
    reasons: Dict[str, Dict[str, int]] = {}
    stakes: Dict[str, Dict[str, int]] = {}
    record: Dict[str, Dict[str, int]] = {}
    facts: Dict[str, Dict[str, int]] = {}
    jokes: Dict[str, Dict[str, int]] = {}
    stamped = unstamped = 0
    for row in rows:
        kind = row.get("kind")
        if kind not in ("positive", "negative"):
            continue
        stamp = clean(row.get("voice"))
        if stamp is None:
            unstamped += 1
            continue
        stamped += 1
        labels.setdefault(stamp["label"], {"positive": 0, "negative": 0})[kind] += 1
        tag = str(row.get("tag") or "").strip().lower()
        if kind == "negative" and tag in VOICE_QUALITY_TAGS:
            reasons.setdefault(stamp["label"], {name: 0 for name in VOICE_QUALITY_TAGS})[tag] += 1
        for example_id in stamp["examples"]:
            examples.setdefault(example_id, {"positive": 0, "negative": 0})[kind] += 1
        for note_id in stamp["notes"]:
            notes.setdefault(note_id, {"positive": 0, "negative": 0})[kind] += 1
        stakes.setdefault(stamp["stakes"], {"positive": 0, "negative": 0})[kind] += 1
        record.setdefault(stamp["record"], {"positive": 0, "negative": 0})[kind] += 1
        jokes.setdefault(stamp["joke"], {"positive": 0, "negative": 0})[kind] += 1
        for fact_id in stamp["facts"]:
            facts.setdefault(fact_id, {"positive": 0, "negative": 0})[kind] += 1

    def listed(table: Dict[str, Dict[str, int]], key: str) -> List[Dict[str, Any]]:
        return sorted(({key: name, **counts} for name, counts in table.items()), key=lambda r: (-(r["positive"] + r["negative"]), r[key]))

    reason_rows = sorted(({"label": name, **counts} for name, counts in reasons.items()), key=lambda r: (-sum(r[t] for t in VOICE_QUALITY_TAGS), r["label"]))
    return {
        "stamped": stamped, "unstamped": unstamped, "labels": listed(labels, "label"), "examples": listed(examples, "id"), "notes": listed(notes, "id"), "reasons": reason_rows,
        "stakes": listed(stakes, "label"), "record": listed(record, "label"), "facts": listed(facts, "id"), "jokes": listed(jokes, "id"),
    }
