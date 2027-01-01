"""A short yes to Sonic's own offer to open a page or look something up goes to the tools, whatever the classifier said.

2026-12-03: Sonic's follow-up asked "Should I open the page and go through that section with you?", the person answered "yes please", and the turn went to the plain chat reply, which has no tools, so it said it could not
open the page. A bare yes names no page, so the classifier had nothing to flag. This is decided in code (no model call) from the person's message and the reply before it:

- the message is a go-ahead ("yes please", "sure, go ahead", "open it"), or it is that reply's follow-up suggestion sent as it stands (the button under the reply);
- the reply offered to open or read a page, with a link in the recent messages, or to search or look something up.

Coding offers have their own rules (agent_utils.looks_like_edit_request). `is_go_ahead` and `reply_parts` are also used for a yes to Sonic's offer to post a review (pr_questions.py). Pure: no I/O, and nothing here is logged.
"""
import re

GO_AHEAD_MAX_WORDS = 10
LINK_LOOKBACK = 6          # how many earlier messages may hold the link "open it" means
BODY_SENTENCES = 2         # an offer is near the end of a reply

_ACCEPT = (
    r"yes|yeah|yea|yep|yup|ya|sure|ok|okay|please do|please|absolutely|definitely|go ahead|go on|go for it|do it|do that|sounds good|sounds great|why not"
    r"|that(?: would|'?d) be (?:great|good|nice|helpful|awesome)|i(?:'d| would) (?:like|love|appreciate) (?:that|it)|let'?s(?: do (?:it|that|this))?"
    r"|(?:open|read|check|search|look)(?: (?:at|for|into))?(?: (?:it|that|this|them|the (?:page|link|article|site)))?(?: up| out)?(?: again)?|try(?: it| that)?(?: again)?"
)
_TRAILER = r"then|now|for me|sonic|thanks|thank you"
_GO_AHEAD_RE = re.compile(rf"^\W*(?:(?:{_ACCEPT}|{_TRAILER})(?![\w'])\W*)+$", re.IGNORECASE)
_ACCEPT_RE = re.compile(rf"(?<![\w'])(?:{_ACCEPT})(?![\w'])", re.IGNORECASE)
_YES_WORD_RE = re.compile(r"\b(?:yes|yeah|yea|yep|yup|ya|sure|please)\b", re.IGNORECASE)
_ONLY_ACKNOWLEDGES = frozenset({"ok", "okay"})                       # "ok" by itself is as likely "I read that" as "go on"
_NAMES_THE_ACTION_RE = re.compile(r"\b(?:open|read|search|look|check)\b", re.IGNORECASE)

# What makes a sentence an offer. "I can't open it" and "I couldn't" are not one.
_OFFER_RE = re.compile(
    r"\b(?:should (?:i|we)|shall (?:i|we)|want me to|would you like(?: me)? to|do you want to|want to|would it help if i|i can(?!'?t\b|\s*not\b)|i could(?!n'?t\b|\s+not\b)"
    r"|i'll|i will|say the word|if you(?:'d)? like|let me know if)\b",
    re.IGNORECASE,
)
_DOMAIN = r"\b[a-z0-9-]+\.(?:com|org|net|io|dev|edu|gov|co|ai)\b"
_PAGE_NOUN = r"(?:page|web ?page|link|article|site|website|blog post|url|source(?!\s+code))s?\b"
_OPEN_VERB = r"(?:open(?:ing)?|visit(?:ing)?|fetch(?:ing)?|load(?:ing)?|pull(?:ing)? up|bring(?:ing)? up)"
_OPEN_RE = re.compile(
    rf"\b{_OPEN_VERB}(?:\s+up)?\s+(?:(?:it|them)\b|(?:that|this)(?:\s+(?:one|up))?(?=\s*(?:[?.!,;)]|and\b|so\b|for\b|to\b|again\b|$))"
    rf"|(?:the|that|this|a|his|her|their)\s+(?:[\w'()-]+\s+){{0,3}}?{_PAGE_NOUN}|\[|https?://|{_DOMAIN})",
    re.IGNORECASE,
)
_READ_RE = re.compile(
    r"\b(?:read(?:ing)?|look(?:ing)? (?:at|through|over)|go(?:ing)? (?:through|over)|check(?:ing)?(?: out)?|skim(?:ming)?|dig(?:ging)? into|walk(?:ing)?(?: you)? through|summari[sz](?:e|ing)|pull(?:ing)?(?: \w+)? from)\b"
    rf"[^?!]{{0,60}}?(?:\b{_PAGE_NOUN}|https?://|\]\(|{_DOMAIN})",
    re.IGNORECASE,
)
_SEARCH_RE = re.compile(
    r"\bsearch(?:ing)?\s+(?:the (?:web|internet)|online|for\b|up\b|(?:it|that|this) (?:up|online))|\blook(?:ing)?\s+(?:(?:it|that|this|them|some|one|those|these)\s+up\b|up\b|online\b)"
    r"|\bgoogl(?:e|ing) (?:it|that|this|them|for)\b|\bfind\b[^?!]{0,40}\b(?:online|on the web)\b|\bweb search\b",
    re.IGNORECASE,
)
# A search of the person's own things or of this project is not a web search; those have their own routes.
_NOT_THE_WEB_RE = re.compile(r"\b(?:your|the|my) (?:notes?|memor(?:y|ies)|library|files?|folder|repo(?:sitory)?|code(?:base)?|calendar|e-?mails?|inbox|drive|logs?)\b", re.IGNORECASE)
_LINK_RE = re.compile(r"https?://|\bwww\.[a-z0-9-]+\.", re.IGNORECASE)
_DOMAIN_RE = re.compile(_DOMAIN, re.IGNORECASE)
_FOLLOW_UP_RE = re.compile(r"<<<FOLLOW_UP:\s*(.*?)>>>", re.DOTALL)
_ANY_TAG_RE = re.compile(r"<<<.*?>>>", re.DOTALL)
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+|\n+")


def _text(message) -> str:
    content = getattr(message, "content", message)
    if isinstance(content, list):
        content = "".join(block.get("text", "") if isinstance(block, dict) else str(block) for block in content)
    return str(content or "").replace("’", "'")


def is_go_ahead(text: str) -> bool:
    words = re.findall(r"[a-z']+", text.lower())
    if not words or len(words) > GO_AHEAD_MAX_WORDS or set(words) <= _ONLY_ACKNOWLEDGES:
        return False
    if not (_GO_AHEAD_RE.match(text) and _ACCEPT_RE.search(text)):
        return False
    # "thanks" closes a conversation as often as it accepts: it counts only beside a yes word.
    return not re.search(r"\bthank", text, re.IGNORECASE) or bool(_YES_WORD_RE.search(text))


def reply_parts(reply: str) -> tuple:
    """A reply's follow-up suggestion ("" when it has none) and the sentences of its text, hidden tags left out."""
    tag = _FOLLOW_UP_RE.search(reply)
    return (tag.group(1).strip() if tag else ""), [s.strip() for s in _SENTENCE_RE.split(_ANY_TAG_RE.sub("", reply)) if s.strip()]


def _is_look_offer(sentence: str, has_link: bool, *, needs_offer: bool = True) -> bool:
    """Whether `sentence` offers to open or read a page (with a link to open) or to search the web."""
    if needs_offer:
        offer = _OFFER_RE.search(sentence)
        if not offer:
            return False
        sentence = sentence[offer.start():]
    if _SEARCH_RE.search(sentence) and not _NOT_THE_WEB_RE.search(sentence):
        return True
    return bool((has_link or _DOMAIN_RE.search(sentence)) and (_OPEN_RE.search(sentence) or _READ_RE.search(sentence)))


def accepted_look_offer(messages) -> bool:
    """Whether the newest message takes up the offer, in the reply before it, to open a page or look something up."""
    items = list(messages or [])
    if len(items) < 2 or getattr(items[-1], "type", "") != "human" or getattr(items[-2], "type", "") != "ai":
        return False
    last, reply = _text(items[-1]).strip(), _text(items[-2])
    has_link = any(_LINK_RE.search(_text(m)) for m in items[:-1][-LINK_LOOKBACK:])
    suggestion, sentences = reply_parts(reply)

    def plain(value: str) -> str:
        return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()

    # The button under the reply sends the suggestion word for word, so it may be worded either way ("Should I open the page?", "Open the page for me").
    if suggestion and plain(last) == plain(suggestion):
        return _is_look_offer(suggestion, has_link, needs_offer=False)
    if not is_go_ahead(last):
        return False
    # A reply that ended on some other question: a bare "yes" answers that one, not the suggestion under it.
    if sentences and sentences[-1].endswith("?") and not _is_look_offer(sentences[-1], has_link) and not _NAMES_THE_ACTION_RE.search(last):
        return False
    return any(_is_look_offer(s, has_link) for s in [suggestion, *sentences[-BODY_SENTENCES:]] if s)
