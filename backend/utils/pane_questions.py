"""Whether a message is about what is on the person's Browser pane (backend/services/browser_pane.py), decided in code with no model call.

Asked only while their pane is open. A yes sends the message to the tool agent, which can read the pane (read_browser_pane); a no costs nothing. It errs towards yes on short messages
that point at something ("what does this say", "who is this guy"), because a wrong yes costs one tool-agent turn and a wrong no gets "I can't see your screen" while the pane is open.
"""
import re
from typing import Any

MAX_WORDS = 60

_POINTS_AT_PANE = re.compile(
    r"\b(?:this|the|that|my|his|her|their) (?:page|site|website|web ?site|tab|screen|pane|browser|profile|post|thread|article|comment|comments|reply|replies|message|messages|dm|dms|chat|inbox|feed|story|bio|listing|video)s?\b"
    r"|\bon (?:the |my )?(?:screen|page|pane|browser)\b"
    r"|\b(?:what|who|whos|who's|what's|whats)(?:'s| is| are)? (?:this|that|these|on here|here|he|she|they)\b"
    r"|\b(?:read|summari[sz]e|look at|check|see|open) (?:it|this|that|these|them|here)\b"
    r"|\bcan you see\b|\bwhat do you see\b|\bwhat (?:does|do) (?:it|this|that|they|he|she) (?:say|mean)\b"
    r"|\b(?:go|navigate|head|take me) to\b|\bopen (?:up )?(?:https?://|www\.|\w+\.(?:com|org|net|io|dev|app|co)\b)",
    re.IGNORECASE,
)


def asks_about_pane(text: Any) -> bool:
    """True when the message points at something it does not name: the page in front of them."""
    message = str(text or "").strip()
    if not message or len(message.split()) > MAX_WORDS:
        return False
    return bool(_POINTS_AT_PANE.search(message))


# What people say when they talk ABOUT a conversation that is on the tab, without pointing at it: "he left me on read", "she just replied".
_ABOUT_A_THREAD = re.compile(
    r"\b(?:he|she|they)(?:'s| is| has| just)? (?:\w+ )?(?:said|says|saying|sent|send|texted|messaged|wrote|replied|reply|responded|typing|snapped|left|ghosted)\b"
    r"|\b(?:left me on (?:read|delivered|opened)|my (?:dm|dms|messages|texts|snaps|chat|chats)|the (?:convo|conversation|thread|group chat)|that (?:text|snap|dm|message|reply))\b"
    r"|\b(?:snapchat|snap chat|instagram|insta|messenger|whatsapp|discord|tinder|hinge|bumble|reddit)\b",
    re.IGNORECASE,
)


def asks_about_tab(text: Any, address: Any = "") -> bool:
    """Whether this message is about the tab they let Sonic look at (backend/services/tab_look.py): it points at it, talks about a message thread, or names the site. A wrong yes costs one tool-agent
    turn (the model still decides whether to look); a wrong no and Sonic goes by their retelling. Decided in code."""
    message = str(text or "").strip()
    if not message or len(message.split()) > 120:
        return False
    host = re.sub(r"^https?://(?:www\.)?([^/:]+).*$", r"\1", str(address or ""))
    name = host.split(".")[-2] if host.count(".") else ""
    if name and len(name) > 3 and re.search(rf"\b{re.escape(name)}\b", message, re.IGNORECASE):
        return True
    return asks_about_pane(message) or bool(_ABOUT_A_THREAD.search(message))


_REMEMBER = re.compile(r"\bremember\b|\b(?:save|note|keep|store) (?:this|that|it|these)\b|\bdon'?t forget\b", re.IGNORECASE)


def asks_to_remember(text: Any) -> bool:
    """True when the message asks Sonic to remember something. A turn that read the Browser pane is put into memory only then: what the pane shows is often other people's words."""
    return bool(_REMEMBER.search(str(text or "")))
