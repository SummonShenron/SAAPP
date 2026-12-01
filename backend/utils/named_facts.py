"""Saved facts that name what the message names get a place in the reply, whatever their rank.

THE FAILURE (2026-11-30): "...going for a run... and still waiting to hear from Casey's" got "I don't have anything saved about it. Is Casey's a job?" Sixteen of the person's 911 facts mention Casey's.
The facts block is the five facts closest in MEANING to the message (memory_utils.fetch_relevant_user_facts), and a message mostly about a run sits closest to run and morning facts: the best
Casey's fact ranked 19th. The next message used the role's own words and only just made the five.

THE RULE: a name in the message (a capitalised word from the middle of a sentence in one of their facts: a place, an employer, a person, a product) that also appears in their facts brings the
best FACTS_PER_NAME facts that mention it, for up to NAMES_PER_MESSAGE names. Pure code, no model call, no name in any log line. A word in a large share of their facts (their own name,
the assistant's) is not a name worth matching, nor are days and months, and a word that is also an everyday word ("will", "may") counts only when the message capitalises it.
"""
import re
from typing import Any, Dict, List, Sequence, Tuple

from backend.utils.conversation_people import _mid_sentence_capitals

NAMES_PER_MESSAGE = 3
FACTS_PER_NAME = 2
COMMON_SHARE = 0.05             # a name in more than this share of all their facts says too little to pick facts by
MIN_COMMON_AT = 3

_SKIP = frozenset({
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
    "november", "december", "sonic", "saapp", "patchy", "the", "this", "that", "they", "their", "she", "her", "his", "him", "and", "but",
})
# Names that are also everyday words: matched only when the message writes them with a capital.
_EVERYDAY = frozenset({
    "will", "mark", "bill", "grace", "hope", "rose", "faith", "joy", "art", "max", "sky", "summer", "dawn", "rich", "frank", "pat", "sue", "chase", "page", "case", "cash", "jack", "jade",
    "amber", "ruby", "pearl", "iris", "lily", "ivy", "holly", "angel", "bob", "drew", "gene", "guy", "harry", "jean", "ken", "lee", "nick", "penny", "ray", "rob", "sandy", "tom", "wade", "west",
    "young", "king", "price", "cook", "baker", "hunter", "carter", "porter", "turner", "parker", "mason", "miles", "ford", "may", "august", "june", "april", "home", "work", "target",
})


def _words(text: str) -> set:
    """The words of a text, casefolded, with a possessive 's taken off ("Casey's" -> "casey")."""
    return {w[:-2] if w.endswith("'s") else w for w in re.findall(r"[a-z0-9]+(?:'s)?", text.casefold())}


def vocabulary(facts: Sequence[Any]) -> Dict[str, str]:
    """casefolded name -> the name as written, for the names in their active facts that are specific enough to pick facts by."""
    active = [f for f in facts if getattr(f, "active", True)]
    counts: Dict[str, int] = {}
    shown: Dict[str, str] = {}
    for fact in active:
        for word in {w for w in _mid_sentence_capitals(getattr(fact, "fact", "") or "")}:
            key = word.casefold()
            if key in _SKIP:
                continue
            shown.setdefault(key, word)
    for fact in active:
        for key in _words(getattr(fact, "fact", "") or "") & shown.keys():
            counts[key] = counts.get(key, 0) + 1
    common_at = max(COMMON_SHARE * len(active), MIN_COMMON_AT)
    return {key: word for key, word in shown.items() if counts.get(key, 0) <= common_at}


def named_in(question: str, names: Dict[str, str]) -> List[str]:
    """The names from `names` that the message uses, in the order it uses them, at most NAMES_PER_MESSAGE. Case does not matter (people type "caseys"), except for everyday words."""
    text = question or ""
    words = _words(text)
    words |= {w[:-1] for w in words if w.endswith("s") and len(w) > 3}          # "caseys": people drop the apostrophe
    lowered = text.casefold()
    found = []
    for key, word in names.items():
        if key in _EVERYDAY:
            match = re.search(r"\b" + re.escape(word) + r"(?:'s)?\b", text)          # case kept: "Will" is a name, "will" is not
            if match:
                found.append((match.start(), key))
        elif key in words:
            found.append((lowered.find(key), key))
    return [key for _, key in sorted(found)][:NAMES_PER_MESSAGE]


def pick(question: str, ranked_facts: Sequence[Any]) -> Tuple[List[Any], List[str]]:
    """(facts, names): for each name the message uses that their facts know, the first FACTS_PER_NAME of `ranked_facts` (best first) that mention it, and the names as written in the facts.
    ([], []) when it names nothing they have saved."""
    names = vocabulary(ranked_facts)
    used = named_in(question, names)
    chosen: List[Any] = []
    for key in used:
        taken = 0
        for fact in ranked_facts:
            if taken >= FACTS_PER_NAME:
                break
            if getattr(fact, "active", True) and key in _words(getattr(fact, "fact", "") or "") and fact not in chosen:
                chosen.append(fact)
                taken += 1
    return chosen, [names[key] for key in used]


EARLIER_NAMES = 2               # names from their earlier messages (backend/utils/recent_facts.py), one fact each, after the names in this message


def pick_earlier(texts: Sequence[str], ranked_facts: Sequence[Any], already: Sequence[Any] = (), skip: Sequence[str] = ()) -> Tuple[List[Any], List[str]]:
    """(facts, names) for the names in their EARLIER messages (`texts`, newest first) that this message did not use (`skip`, as written in the facts): for each of at most EARLIER_NAMES, the
    best of `ranked_facts` that mentions it and is not `already` given."""
    names = vocabulary(ranked_facts)
    keys: List[str] = []
    for text in texts or []:
        for key in named_in(text, names):
            if key not in keys and names[key] not in skip:
                keys.append(key)
    keys = keys[:EARLIER_NAMES]
    chosen: List[Any] = []
    for key in keys:
        for fact in ranked_facts:
            if getattr(fact, "active", True) and key in _words(getattr(fact, "fact", "") or "") and fact not in chosen and fact not in already:
                chosen.append(fact)
                break
    return chosen, [names[key] for key in keys]


def note(names: Sequence[str], earlier: Sequence[str] = ()) -> str:
    """The lines under the facts block when the message named something they have facts about, or an earlier message did."""
    lines = ""
    if names:
        lines += f"THEY NAMED {', '.join(names)}: the saved facts above that mention it are about what they mean. Use them, and never say you have nothing saved about it.\n"
    if earlier:
        lines += f"EARLIER IN THIS CONVERSATION THEY MENTIONED {', '.join(earlier)}: if this message is about it, the saved facts above that mention it apply.\n"
    return lines
