"""Pages Sonic writes for the panel beside the chat (local/src/components/PagePanel.tsx).

THREE THINGS. (1) When a message asks for a page, a chart or the like, or asks to change the page just written, the reply is given the rule for writing one (`kind`, `block`): one complete ```html block, nothing from the
internet, visible with scripts off, because that is how the panel opens it. (2) A voice with a short reply limit is given more room for that turn (backend/models/models.py with_page_room). (3) A page's code is long, so
only the newest one stays in the history the models read, and none goes into a memory note (`without_pages`, `page_to_keep`).

Pure: decides from the words; app.py applies it. Nothing from a message or a page is logged or counted, only that it happened.
"""
import re
from typing import Any, List, Optional

PAGE_ROOM_TOKENS = 10_000      # more than a voice's usual limit, which can cut a page off half way
MAX_QUESTION_WORDS = 60        # a longer message that mentions a colour is not "make the bars blue"
MIN_PAGE_CHARS = 400           # shorter blocks are snippets, not pages
KEEP_WITHIN = 3                # the newest page stays in the history only while it is among Sonic's last replies

NEW = "new"
CHANGE = "change"

_FENCE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})[ \t]*([\w+-]*)[^\n]*\n(.*?)^[ \t]{0,3}\1[`~]*[ \t]*$", re.MULTILINE | re.DOTALL)
_PAGE_START = re.compile(r"^\s*(?:<\?xml.*?\?>\s*)?(?:<!--.*?-->\s*)*<(?:!doctype\s+(?:html|svg)|html|svg)[\s>]", re.IGNORECASE | re.DOTALL)
_TITLE = re.compile(r"<title[^>]*>(.*?)</title>|<h1[^>]*>(.*?)</h1>", re.IGNORECASE | re.DOTALL)

_ASK = r"(?:make|build|create|draw|design|generate|write|give|show|plot|chart|graph|visuali[sz]e|mock(?:\s+|-)?up|put together|whip up|code up)"
_THING = r"(?:html|svg|web\s?page|chart|graph|diagram|infographic|visuali[sz]ation|mock-?up|dashboard|flow\s?chart)"
_NEW_ASK = re.compile(
    rf"\b{_ASK}(?:\s+(?:me|us))?(?:\s+(?:up|out))?(?:\s+(?:a|an|the|some|another|this|that|it|these|those|my|our))?(?:\s+(?!(?:how|what|why|whether)\b)[\w'-]+){{0,3}}?\s+{_THING}s?\b"
    rf"|\b{_ASK}\b[^.?!\n]{{0,60}}\b(?:as|in|into|with|using)\s+(?:an?\s+)?(?:html|svg|chart|graph|diagram|web\s?page)\b"
    r"|\b(?:make|build|create|design|give|show)\s+(?:me|us)\s+(?:a|an)\s+(?:[\w'-]+\s+){0,3}?(?:page|calculator|game|widget|animation)\b"
    r"|\b(?:chart|graph|plot|visuali[sz]e|diagram)\s+(?:this|these|that|those|my|our)\b"
    r"|\bput\s+(?:this|that|these|those|it)\b[^.?!\n]{0,30}\b(?:in|into|on)\s+(?:an?\s+)?(?:chart|graph|diagram)\b",
    re.IGNORECASE,
)
# A change to their project, not a page for the panel: that is the edit tools' work.
_PROJECT_ASK = re.compile(
    r"\b(?:to|in|on|into)\s+(?:the|my|our|this)\s+(?:app|repo|project|codebase|site|website|frontend)\b"
    r"|\.(?:tsx|jsx|ts|py|css)\b|\b(?:component|endpoint|pull request)\b",
    re.IGNORECASE,
)
# With a folder connected, "make me an html page" and "make the title bigger" read as edits to it. These are the ones that are for the panel instead: something new asked for THEMSELVES that can only be a page
# here (not "a settings page", which is their app), or a change to the page just written. Naming their folder, a file or saving it keeps it an edit.
_FOR_ME = re.compile(
    rf"\b{_ASK}(?:\s+up)?\s+(?:me|us)(?:\s+up)?\s+(?:a|an|another|some)\s+(?:(?!(?:how|what|why|whether)\b)[\w'-]+\s+){{0,3}}?(?:{_THING}|calculator|game|animation|countdown|timer)s?\b"
    rf"|\b{_ASK}\s+(?:a|an)\s+(?:[\w'-]+\s+){{0,2}}?(?:html|svg)\b"
    r"|\b(?:in the chat|in this chat|beside the chat|here in chat)\b",
    re.IGNORECASE,
)
_THEIR_FILES = re.compile(
    r"\b(?:folder|files?|repo|repository|project|codebase|save|apply|commit)\b|\b[\w./-]+\.(?:py|tsx?|jsx?|css|json|md|html|ya?ml|toml|sh|ps1)\b",
    re.IGNORECASE,
)
_CHANGE_ASK = re.compile(
    r"\b(?:make|change|add|remove|drop|switch|swap|move|sort|use|show|hide|turn|put|rename|fix|redo|update|try|instead|bigger|smaller|darker|lighter|wider|taller|colou?r|blue|red|green|orange|title|labels?|"
    r"legend|axis|font|button|bars?|pie|lines?)\b",
    re.IGNORECASE,
)


# Asking Sonic to look at the page it wrote, or saying it looks or works wrong. Only read this way while a page is still in the conversation.
_NAMED = r"(?:the|that|this|my|your)\s+(?:[\w-]+\s+)?(?:page|chart|graph|diagram|buttons?|bars?|text|labels?|legend|title|calculator|game|layout|animation)"
_REF = rf"(?:{_NAMED}|it|that|this|them)"
_CHECK_ASK = re.compile(
    rf"\b(?:check|test|screenshot|look\s+at|take\s+a\s+look\s+at|have\s+a\s+look\s+at|see\s+how)\s+{_REF}\b"
    rf"|\b{_NAMED}\s+(?:is|are|looks?|seems?)\s+(?:(?:a\s+bit|kind\s+of|really|all|totally)\s+)?(?:wrong|off|broken|weird|cut\s+off|overlapping|blank|empty|squished|squashed|messed\s+up|unreadable)\b"
    r"|\b(?:it|that|this)\s+(?:looks?|seems?)\s+(?:(?:a\s+bit|kind\s+of|really|all|totally)\s+)?(?:wrong|off|broken|weird)\b"
    r"|\b(?:it'?s|it\s+is|(?:it|that|this)\s+(?:looks?|seems?))\s+(?:(?:a\s+bit|kind\s+of|really|all|totally)\s+)?(?:cut\s+off|overlapping|blank|squished|squashed|unreadable|broken)\b"
    rf"|\b{_REF}\s+(?:doesn'?t|does\s+not|isn'?t|is\s+not|won'?t)\s+(?:work(?:ing)?|show(?:ing)?(?:\s+up)?|render(?:ing)?|load(?:ing)?|display(?:ing)?|do(?:ing)?\s+anything|fit(?:ting)?)\b"
    r"|\bnothing\s+(?:happens|shows(?:\s+up)?)\b|\bcheck\s+your\s+work\b",
    re.IGNORECASE,
)


def _page_blocks(text: str) -> List["re.Match[str]"]:
    return [m for m in _FENCE.finditer(text) if len(m.group(3)) >= MIN_PAGE_CHARS and _PAGE_START.match(m.group(3))]


def _text(message: Any) -> str:
    content = getattr(message, "content", message)
    if isinstance(content, list):
        content = "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in content)
    return str(content or "")


def has_page(text: Any) -> bool:
    return bool(_page_blocks(_text(text)))


def page_source(text: Any) -> Optional[str]:
    """The code of the last whole page in a reply, or None."""
    blocks = _page_blocks(_text(text))
    return blocks[-1].group(3) if blocks else None


def title_of(source: str) -> str:
    found = _TITLE.search(source or "")
    return " ".join(re.sub(r"<[^>]*>", "", (found.group(1) or found.group(2) or "") if found else "").split())[:80]


def asks_to_check(question: Any, messages: Any) -> bool:
    """True when they ask Sonic to look at the page it wrote, or say it looks or works wrong, while that page is still in the conversation."""
    text = _text(question).strip()
    if not text or len(text.split()) > MAX_QUESTION_WORDS or _PROJECT_ASK.search(text):
        return False
    return bool(_CHECK_ASK.search(text)) and page_to_keep(messages) is not None


def without_pages(text: Any) -> str:
    """The text with each whole page's code replaced by one line naming it."""
    out = _text(text)
    for match in reversed(_page_blocks(out)):
        title = title_of(match.group(3))
        named = f' titled "{title}"' if title else ""
        out = f"{out[:match.start()]}(An HTML page{named} was written here. Its code is left out of this copy.){out[match.end():]}"
    return out


def _replies(messages: Any) -> list:
    return [m for m in list(messages or []) if getattr(m, "type", "") == "ai"]


def page_to_keep(messages: Any) -> Optional[Any]:
    """The one message whose page stays in the history: the newest with a page, among Sonic's last few replies. None otherwise."""
    return next((m for m in reversed(_replies(messages)[-KEEP_WITHIN:]) if has_page(m)), None)


def _asked(question: Any, messages: Any) -> Optional[str]:
    text = str(question or "").strip()
    if not text or _PROJECT_ASK.search(text):
        return None
    replies = _replies(messages)
    follows_page = bool(replies) and has_page(replies[-1])
    if follows_page and len(text.split()) <= MAX_QUESTION_WORDS and _CHANGE_ASK.search(text):
        return CHANGE
    if asks_to_check(text, messages):
        return CHANGE      # what is found wrong is fixed in the reply, which needs the rule for writing a page
    return NEW if _NEW_ASK.search(text) else None


def for_the_panel(question: Any, messages: Any) -> bool:
    """True when a message that reads like a folder edit is really for the page beside the chat, so no change to their files is required of the turn."""
    text = _text(question).strip()
    if _THEIR_FILES.search(text):
        return False
    asked = _asked(text, messages)
    return asked == CHANGE or (asked == NEW and bool(_FOR_ME.search(text)))


def kind(question: Any, messages: Any, folder: bool = False) -> Optional[str]:
    """NEW when this message asks for a page or a chart, CHANGE when it asks to change the page in Sonic's last reply, else None. With a folder this browser can edit (`folder`), a message that is an edit to it gets no page rule."""
    asked = _asked(question, messages)
    if asked and folder and not for_the_panel(question, messages):
        from backend.utils.agent_utils import looks_like_edit_request      # here, not at the top: models.py imports this module

        if looks_like_edit_request(messages):
            return None
    return asked


_RULES = """- Write ONE complete page in a single ```html block, from <!doctype html> to </html>, with all of its CSS and JavaScript inside it, and a <title>. Nothing can be loaded from the internet (no CDN, no libraries,
  no web fonts, no images by address): draw charts as inline SVG.
- It opens with scripts OFF, so everything that matters (the chart, the figures, the text) must be visible without them. Use scripts only for interaction, with buttons (no forms, no alert(), nothing that must be saved).
- Support light and dark with prefers-color-scheme, and fit a narrow panel (about 380px) as well as a wide one.
- Use only figures you really have. With none, say so, or label sample figures as samples on the page itself.
- Keep it as short as does the job well. Outside the block say one or two plain sentences and do not explain the code."""


def block(page_kind: str) -> str:
    """What is added to the reply prompt for a page turn."""
    if page_kind == CHANGE:
        head = ("PAGE CHANGE (this reply only): an earlier reply of yours wrote a page, and it is in the conversation above. If they are asking you to change it, or DATA above reports something wrong with it, write the WHOLE page "
                "again with that changed or fixed and nothing else changed. If neither, answer normally and write no page. Never say you looked at the page unless DATA says it was looked at.")
    else:
        head = ("PAGE REQUEST (this reply only): they can open an HTML page beside this chat. If they are asking you to make a page, chart or diagram, write it as below; if they are not, answer normally and write no page. "
                "If DATA above already holds a complete page, give it unchanged.")
    return f"\n\n{head}\nThis overrides any rule about keeping the reply short.\n{_RULES}\n"
