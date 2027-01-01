"""Whether a message that went to the tool agent was only talk: a passing mention of Muse, their home Sonnet or a place that asks for nothing (2027-01-01). Such a turn, when no tool ran, is replied to as chat.

WHY THIS WAY ROUND. The first rule listed what had to stay a tool turn (an edit, a commit, a search...), and everything it did not list became chat: "ask Muse what I posted", "send Sam an email", "did the last test run pass?". A made-up
"Done, sent it" in a chat reply is not checked the way a tool turn's is. So a turn is chat only when it plainly is: when unsure it stays a tool turn, which is how it was before.

Pure: no model, no network, nothing logged."""
import re
from typing import Any, Iterable

# The reasons that send a message to the tool agent on a NAME alone. Any other reason beside them means something was asked for.
NAME_REASONS = frozenset({"muse", "sonnet", "place_lookup"})

MAX_WORDS = 30  # a longer message is likelier to have an ask somewhere inside it

# A question or an ask, anywhere in the message.
_ASKS = re.compile(
    r"\?|\b(?:what|who|whom|whose|where|when|why|how|which|whether|if)\b|\b(?:can|could|would|will|should|may|might|do|did|are|have) (?:you|u|we)\b|\byou (?:should|need|can|could|might|may|gotta)\b|"
    r"\b(?:please|pls|plz|let'?s|help|remind|wonder\w*|curious|recommend\w*|suggest\w*|idea|ideas|wanna|gonna need)\b|\b(?:i|we)(?:'d| would)? (?:could use|need|want|like|love)\b|\b(?:looking for|trying to|wish)\b|\bfor (?:me|us)\b|"
    r"\b(?:show|tell|give|get|send|find|remind) (?:me|us)\b|\b(?:need|needs|want|wants)\b|\bto (?:check|see|find|get|ask|look|know|hear|read|pull|post|send)\b",
    re.IGNORECASE)

# An instruction tucked after the statement: "muse is great, ask her again", "the bar was fun so find me another".
_THEN_DO = re.compile(
    r"(?:^(?:muse|sonnet)\b|[,;:\-–—(]|\b(?:and|so|but|then|also)\b)\s*(?:also |just |now |maybe )?(?:ask|tell|check|find|show|get|give|look|search|send|save|start|keep|watch|post|read|pull|open|run|review|make|add|set|see|go|do|book|call|email|"
    r"message|text|fix|change|update|write|create|delete|remove|commit|push|merge|try|pick|map|list|share|draft|schedule|cancel)\b", re.IGNORECASE)

# What the start of a sentence looks like when someone is telling rather than asking.
_OPENS = re.compile(r"^(?:(?:lol|haha|ha|honestly|man|wow|ugh|omg|also|yeah|and|so|but|today|tonight|yesterday|last night|this morning)[,\s]+)*(?:muse|sonnet|i|i'm|i've|i'd|im|ive|my|we|our|the|that|that's|this|it|it's|she|he|they|there)\b", re.IGNORECASE)
_TOLD = re.compile(r"\b(?:was|were|is|am|are|has|had|have|been|keeps|kept|seems|seemed|said|went|got|made|felt|sounds|sounded|did|took|came|saw|ran|told|gave|thought|found|loves?|likes?|\w{2,}ed)\b|(?:'s|'m|'re|'ve)\b", re.IGNORECASE)


def asks_for_nothing(text: Any) -> bool:
    """True only when every sentence of a short message plainly tells something and nothing in it asks, requests or answers an offer. Never raises."""
    try:
        message = str(text or "").replace("’", "'").strip()
        if not message or len(message.split()) > MAX_WORDS or _ASKS.search(message) or _THEN_DO.search(message):
            return False
        sentences = [part.strip(" \"'*_") for part in re.split(r"[.!\n]+", message)]
        return all(_OPENS.match(part) and _TOLD.search(part) for part in sentences if re.search(r"\w", part))
    except Exception:
        return False


def only_talk(reasons: Iterable[str], text: Any) -> bool:
    """True when nothing but a name sent this message to the tool agent AND the message asks for nothing."""
    found = set(reasons or ())
    return bool(found) and found <= NAME_REASONS and asks_for_nothing(text)
