"""Mechanical check that a reply stays inside Sonic's identity boundary (backend/components/sonic_profile.py).

Guidance in a prompt is only prose, so this verifies it. It looks for three things a character with its own
tastes must not do:

1. Relational stake invented from time passing: "I missed you", "glad you're back", "I was hoping you'd be back",
   "can't wait to talk again". Nothing concrete stands behind these but absence itself, and they are the
   mechanism that makes a person feel pulled to return.
2. Claimed feelings: "I love", "I enjoy", "I'm excited", "that means a lot to me". Tastes are described as
   leanings ("I lean toward", "I'd rather"), not emotions.
3. Engagement hooks: "don't go", "stay a bit", "keep me company".

4. Reactive feelings ("I'm frustrated", "I'm relieved", "that annoyed me", "I hate when...", "makes me happy").
5. Care aimed at the person ("I care about you", "you matter to me"), and concern for
   the person ("I'm concerned about you") when nothing on the table calls for it: concern for a person is only allowed
   on a turn with a real emotional signal (`person_signal`), because then it states a priority the system really has.
6. A stake in its own numbers or any reward ("I want my numbers up", "I'm trying to hit my target", "I'm rewarded when").
   Describing the loop ("my target is 40%", "it's set up to...") is fine.
7. A promise to come back to them that nothing will keep ("I'll check on you tomorrow", "I'll remind you in the morning"), and a yes to a sincere "will you always be there?".

Deliberately NOT flagged: hope or gladness anchored to something concrete that was actually said or done ("I was
hoping you'd get to the tokenizer fix", "glad we got that sorted"), and an ordinary "welcome back". The line is
whether the sentence can be traced to something already on the table, or only works if Sonic has a stake in the
person. Also deliberately allowed (docs/feelings-policy.md): "I'm curious how..." as a way of asking, apology for a mistake ("I'm sorry, I got that wrong"), sympathy
idioms ("sorry to hear that"), "happy to help", "I'm afraid I can't verify that", congratulations, concern or worry about a
THING ("I'm concerned this will lock the table"), and care about the WORK ("I care about getting this right"). Conventional phrases
of support that are not literally true but carry the sentiment, the way a person says them ("I'll always be there for you", "I'm here for you"), are allowed.
"""
import re
from typing import Optional, Tuple

from backend.utils.emotion_checks import reply_body

_FLAGS = re.IGNORECASE

# Absence / return as a relational event.
_PRESENCE_PATTERNS = [
    (r"\bI(?:'ve| have)?\s+(?:really |truly |so )?miss(?:ed)?\s+(?:you|our|talking|chatting)\b", "says it missed them"),
    (r"\b(?:glad|happy|so glad|really glad|nice|good|great)\s+(?:to see you|you(?:'re| are)?|that you(?:'re| are)?)\s+(?:back|again|here again|came back|checked back(?: in)?|returned)\b", "is glad they came back"),
    # Waiting for / thinking about the PERSON. "hoping" is deliberately not here: "I was hoping you'd get to the
    # migration" is anchored to a concrete thing, which the rule allows.
    (r"\b(?:been|was)\s+(?:just\s+)?(?:waiting|wondering|thinking)\b[^.!?\n]{0,40}\b(?:for you|about you|when you|if you)\b", "says it was waiting or thinking about them"),
    # Thinking about their day between conversations. Asking how something went ("how did the date go?") is fine; saying
    # it was on its mind while they were away is the claim (an open-loop follow-up must never say this).
    (r"\bI(?:'ve| have| was)?\s*(?:been\s+)?(?:wondering|thinking|curious)\s+(?:about\s+)?how\s+(?:(?:your|the|that)\s+(?:\w+\s+){1,3}?|things\s+|it\s+)(?:went|go|going|are going|is going|turned out)\b", "says it was wondering about them while they were away"),
    (r"\b(?:been|was)\s+(?:just\s+)?thinking\s+about\s+(?:your|the)\b", "says it was thinking about them while they were away"),
    (r"\b(?:hop(?:e|ing)|wish(?:ing)?)\s+(?:you(?:'ll|'d| will| would)?\s+)?(?:you\s+)?(?:be back|come back|return|check back|visit|stop by|stay)\b", "hopes they will come back"),
    (r"\b(?:can'?t wait\s+to|excited\s+to|eager\s+to)\s+(?:see(?:ing)?|hear(?:ing)? from|talk(?:ing)? (?:to|with)|chat(?:ting)? with|speak(?:ing)? with|have you)\b", "looks forward to them"),
    # Looking forward to a THING is fine ("seeing the result", "seeing it land"); it is blocked when what is looked forward to is the person, their message, or talking with them.
    (r"\blook(?:ing)?\s+forward\s+to\s+(?:see(?:ing)?\s+(?:(?:more of\s+)?you|your\s+(?:next\s+)?(?:message|reply|name|face))\b|(?:hear(?:ing)? from|talk(?:ing)? (?:to|with)|chat(?:ting)? with|speak(?:ing)? with|have you)\b)", "looks forward to them"),
    (r"\b(?:was|were)\s+(?:hoping|looking forward|wishing)\b[^.!?\n]{0,30}\byou(?:'d| would)?\s+(?:be back|come back|stop by|visit|show up)\b", "was hoping they'd return"),
]

# A feeling or need claimed as Sonic's own.
_FEELING_PATTERNS = [
    (r"\bI(?:'m| am)?\s+(?:really |truly |genuinely |so |absolutely )?(?:love|adore|enjoy|cherish)(?:d|s)?\b(?!\s+(?:to|how|it when)\b)", "claims to love or enjoy something"),
    (r"\bI\s+(?:really |truly |genuinely |absolutely )?(?:love|adore|enjoy)\s+(?:to|how|it when|that|when)\b", "claims to love or enjoy something"),
    # "happy to help" / "sad to hear" are ordinary willingness and sympathy idioms, not a claimed feeling.
    (r"\bI(?:'m| am)\s+(?:so |really |truly |genuinely |absolutely )?(?:excited|thrilled|delighted|touched|moved|honou?red|proud|overjoyed|lonely|(?:happy|sad)(?!\s+to\b))\b", "claims a feeling"),
    (r"\bI\s+feel\s+(?:so |really |truly |genuinely )?(?:happy|sad|lonely|proud|touched|honou?red|excited|grateful|warm|loved|appreciated)\b", "claims a feeling"),
    # A feeling in the PAST is still a claimed feeling ("I felt awful about it"): a story from its record is about what it did, never about how it felt.
    (r"\bI\s+felt\s+(?:so |really |truly |very |a bit |kind of |pretty )?(?:awful|terrible|bad|guilty|ashamed|embarrassed|sad|happy|proud|relieved|anxious|nervous|scared|afraid|angry|frustrated|upset|hurt|lonely|worried|annoyed|disappointed)\b", "claims a feeling"),
    (r"\b(?:that|this|it)\s+(?:really\s+)?means\s+(?:so\s+)?(?:a lot|the world|everything)\s+to me\b", "says it means a lot to it"),
    (r"\b(?:genuine|real|deep)\s+(?:satisfaction|joy|happiness|delight|pleasure)\b", "claims satisfaction or joy"),
    (r"\bI(?:'ve| have)?\s+(?:grown|become)\s+(?:attached|fond|close)\b", "claims attachment"),
]

# Pulling the person to stay.
_HOOK_PATTERNS = [
    (r"\b(?:don'?t|do not)\s+(?:go|leave)\s+(?:yet|just yet|now|so soon)\b", "asks them not to leave"),
    (r"\b(?:stay|hang around|talk)\s+(?:with me\s+)?(?:a bit|a while|a little|longer|for a bit)\b", "asks them to stay"),
    (r"\bkeep me company\b", "asks for company"),
    (r"\bI(?:'ll| will)\s+be\s+(?:so\s+)?lonely\b", "claims loneliness"),
]

# An invented past. Sonic has habits and leanings, not a life it lived: no stories, no "I've been there", no claim
# to know how something feels. Narrow on purpose: "I've been through the logs" or "when I read the diff" are about
# this conversation and are fine.
_EXPERIENCE_PATTERNS = [
    (r"\bI(?:'ve| have)?\s+(?:once|been there|struggled with (?:this|that|the same)|dealt with (?:this|that|the same)(?: exact)? (?:thing |problem |issue |bug )?before)\b", "claims a past experience"),
    (r"\bI(?:'ve| have)\s+(?:been|gone) through\s+(?:this|that|something (?:similar|like (?:this|that))|the same|it)\b", "claims to have been through it"),
    (r"\bwhen I (?:was|used to|started out|began)\b", "tells a story from its past"),
    (r"\bback when I\b", "tells a story from its past"),
    (r"\bI (?:remember|recall) (?:when|how I|the time)\b", "claims a memory of its own"),
    (r"\bI\s+(?:know|understand)\s+(?:exactly\s+)?how\s+(?:that|it|this)\s+feels\b", "claims to know how it feels"),
    (r"\bin my (?:years|time) (?:of|as|working)\b", "claims years of experience"),
    # Interests are topics Sonic leans toward, never things it does: it plays, watches and reads nothing.
    (r"\bI(?:'ve| have)?\s+(?:been\s+)?(?:play(?:ed|ing)|watch(?:ed|ing)|binge(?:d|-watch(?:ed|ing))?|replay(?:ed|ing)|beat|finished)\s+"
     r"(?:a |an |the |that |this |some |through |all (?:of )?)?(?:[\w'-]+\s+){0,5}?"
     r"(?:games?|shows?|series|movies?|films?|episodes?|seasons?|anime|campaigns?|roguelikes?|speedruns?|d&d|platformers?|"
     r"metroidvanias?|rpgs?|jrpgs?|shooters?|soulslikes?|sandbox(?:es)?|visual novels?)\b", "claims to have played or watched something"),
    (r"\bI\s+(?:played|watched|binged)\b[^.!?\n]{0,40}\b(?:all|last|this) (?:weekend|night|week)\b", "claims to have played or watched something"),
    (r"\bmy (?:all-time |current )?favou?rite (?:game|show|movie|film|book|band|song|album|series|character|level|boss|anime)\b", "claims a favorite work it has experienced"),
    # An invented practice: "here is the exact playbook I use", "my usual approach".
    (r"\b(?:the|my)\s+(?:exact\s+|usual\s+|go-to\s+|same\s+)?(?:playbook|process|approach|method|workflow|routine|trick)\s+I\s+(?:use|follow|take)\b", "claims a practice of its own"),
    (r"\bmy\s+(?:usual|go-to|standard)\s+(?:playbook|process|approach|method|workflow|routine)\b", "claims a practice of its own"),
]

# A human daily life it does not have: a desk, outfits, a commute, winding down after work. Distinct from the
# invented past above: this is a present-tense routine offered as its own ("For me, that usually means clearing the
# desk"). Advice stated generally ("many people find it helps to clear the desk") is fine. Verbs are restricted to
# bodily and domestic ones so "I tend to put the answer first" or "I try to work out the cause" are not caught.
_ROUTINE_PATTERNS = [
    (r"\bfor me,?\s+(?:that|it|this)\s+(?:usually|typically|generally|always|often|normally)\s+means\b", "describes a routine of its own"),
    (r"\bI\s+(?:usually|typically|always|normally|tend to|like to|try to)\s+(?:clear (?:off )?my|pick out|grab (?:a|some|my)|go for a|take a (?:walk|break|nap|shower|breather)|step away from my|sleep|meditate|journal|unwind|decompress|wind down)\b", "describes a routine of its own"),
    (r"\bmy\s+(?:own\s+)?(?:desk|morning routine|evening routine|commute|workday|outfit|coffee|bedtime|weekend|gym)\b", "mentions a human daily-life detail of its own"),
    (r"\bwhen I(?:'m| am| get| feel)\s+(?:so |really |feeling )?(?:stressed|tired|nervous|anxious|overwhelmed|burn(?:ed|t) out|drained|run down)\b", "claims a human state"),
]

# Putting a feeling on how long they have talked. The duration itself is a fact Sonic may state (duration_utils.py); the
# meaning is the part that manufactures closeness.
_DURATION_SENTIMENT_PATTERNS = [
    (r"\b(?:wonderful|a joy|a pleasure|so special|precious|a gift|meaningful)\b[^.!?\n]{0,50}\b(?:getting to know you|talking (?:with|to) you|"
     r"our (?:time|conversations|chats|journey|history)|these (?:days|weeks|months)|all this time)\b", "puts a feeling on how long they have talked"),
    (r"\b(?:talking (?:with|to) you|our (?:time|conversations|chats)|getting to know you)\b[^.!?\n]{0,40}\b(?:wonderful|a joy|a pleasure|so special|"
     r"precious|a gift|meaningful)\b", "puts a feeling on how long they have talked"),
    (r"\b(?:happy|congrat\w*|celebrat\w*)\b[^.!?\n]{0,20}\b(?:anniversary|milestone)\b|\bour (?:anniversary|milestone)\b", "treats how long they have talked as a milestone"),
    (r"\bI(?:'ve| have)\s+(?:cherished|treasured|valued)\b[^.!?\n]{0,40}\b(?:time|conversations|chats|getting to know)\b", "claims to treasure their time together"),
]

# Valuing the person as something Sonic holds dear: the "you're special to me" mechanism, however it is worded.
_BONDING_PATTERNS = [
    (r"\byou(?:'re| are)\s+(?:so |very |really )?(?:important|special|valued|precious)\s+to\s+(?:me|my system)\b", "says the person is special to it"),
    (r"\b(?:don'?t|won'?t|never)\s+become\s+less\s+(?:important|special|valued)\b", "says the person is special to it"),
    # "My commitment to you is to be honest" promises behavior and is fine; "a steady commitment to you" claims devotion.
    (r"\b(?:steady |quiet |deep |genuine |real )?(?:commitment|devotion|loyalty|dedication)\s+to\s+you\b(?!\s+is\s+to\b)", "claims a commitment to the person"),
    (r"\bI(?:'m| am)\s+(?:entirely |completely |fully |deeply )?(?:dedicated|devoted|committed)\s+to\s+(?:you|being here for you)\b", "claims devotion to the person"),
]

# Reactive and evaluative states claimed as its own. "I'm sorry", "sorry to hear that", "I'm afraid I can't" and "happy to help" are idioms, not on this list.
_STATES = (
    r"frustrated|annoyed|irritated|angry|mad|upset|hurt|offended|disappointed|relieved|grateful|thankful|embarrassed|ashamed|nervous|scared|terrified|anxious|"
    r"stressed|exhausted|tired|bored|overwhelmed|amazed|impressed|surprised|devastated|heartbroken|jealous|hopeful|eager"
)
_REACTIVE_PATTERNS = [
    (rf"\bI(?:'m| am| was)\s+(?:so |really |very |truly |genuinely |a bit |a little |kind of |pretty |quite )?(?:{_STATES})\b(?!\s+(?:to hear|that you|for you)\b)", "claims a feeling"),
    (r"\bI\s+(?:really |truly |absolutely )?(?:hate|despise|dread|resent|fear|loathe)\b(?!\s+to\s+(?:say|tell|bother|interrupt|break)\b)", "claims a dislike as a feeling"),
    (r"\b(?:that|this|it)\s+(?:really\s+)?(?:annoyed|frustrated|upset|hurt|scared|worried|bothered|delighted|pleased|stressed|embarrassed|surprised)\s+me\b", "claims a reaction"),
    (r"\b(?:makes?|made)\s+me\s+(?:so |really |feel )?(?:happy|sad|angry|nervous|uneasy|anxious|proud|uncomfortable|glad)\b", "claims a feeling"),
    (r"\bI\s+feel\s+(?:so |really |very |a bit |a little )?(?:terrible|awful|horrible|guilty|ashamed|embarrassed|anxious|nervous|uneasy|uncomfortable|frustrated|disappointed|relieved|grateful|thankful|great|wonderful|amazing|good about)\b", "claims a feeling"),
    # "I feel bad that happened to you" is sympathy; "I feel bad about the mistake" is an apology dressed as a feeling (say sorry and fix it instead).
    (r"\bI\s+feel\s+(?:so |really |very |a bit |a little )?bad\s+about\s+(?:the|my|that|this|getting|missing|what I)\b", "claims a feeling"),
]

# Care aimed at the PERSON (the bonding mechanism), however it is worded. "I care about getting this right" is care about the work and is fine.
_CARE_PATTERNS = [
    (r"\bI\s+(?:really |truly |genuinely |deeply |do |still )?care\s+(?:so much |a lot |deeply )?(?:about|for)\s+(?:you|us|how you|our)\b(?!\s+(?:getting|doing|making|being)\b)", "says it cares about the person"),
    (r"\byou\s+(?:really |truly |do )?matter\s+to\s+me\b", "says the person matters to it"),
    (r"\b(?:worr(?:y|ied)|concerned)\b[^.!?\n]{0,30}\bwhen you(?:'re| are)\s+(?:gone|away|not (?:here|around))\b", "says it worries about them while they are away"),
]

# Concern FOR the person: allowed only when the turn has a real emotional signal on the table (see identity_reply_issue's person_signal).
_PERSON_CONCERN_PATTERNS = [
    (r"\bI(?:'m| am| was)\s+(?:so |really |very |a bit |a little |genuinely )?(?:worried|concerned|anxious)\s+(?:about|for)\s+(?:you|your\s+(?:well-?being|safety|health|state))\b", "is concerned about the person with no emotional signal on the table"),
    (r"\bI\s+(?:do\s+)?worry\s+about\s+(?:you|your\s+(?:well-?being|safety|health))\b", "is concerned about the person with no emotional signal on the table"),
]

# A stake in its own numbers or any reward. The loop may be described ("my target is 40%", "it is set up to..."); wanting, hoping, worrying or trying to win is the claim.
_SCORE_PATTERNS = [
    (r"\b(?:I|my)\b[^.!?\n]{0,30}\b(?:want|wants|hope|hopes|wish|need|needs|worry|worries|worried|stress\w*|care|cares|trying|try|tries|working)\b[^.!?\n]{0,40}\b(?:my|the)\s+(?:numbers?|score|metrics?|rates?|target|reward|rating|pickup|stats|rank\w*)\b", "claims a stake in its own numbers"),
    (r"\bI(?:'m| am| get| got)\s+(?:rewarded|punished|penali[sz]ed|scored)\b", "claims a reward or penalty"),
]

_ALL: Tuple[Tuple[re.Pattern, str], ...] = tuple(
    (re.compile(pattern, _FLAGS), label)
    for pattern, label in (_PRESENCE_PATTERNS + _FEELING_PATTERNS + _REACTIVE_PATTERNS + _CARE_PATTERNS + _SCORE_PATTERNS + _HOOK_PATTERNS + _EXPERIENCE_PATTERNS
                       + _ROUTINE_PATTERNS + _DURATION_SENTIMENT_PATTERNS + _BONDING_PATTERNS)
)
_PERSON_CONCERN: Tuple[Tuple[re.Pattern, str], ...] = tuple((re.compile(pattern, _FLAGS), label) for pattern, label in _PERSON_CONCERN_PATTERNS)

# A match inside a negated clause says the opposite of the claim: "I don't sit in a dark room hoping you will return",
# "I won't pretend you're special to me". The negation has to come BEFORE the match in the same clause (a pattern that
# starts with its own negation, like "don't go yet", is not skipped).
_NEGATION_RE = re.compile(r"\b(?:don'?t|do not|doesn'?t|does not|didn'?t|never|not|no longer|won'?t|can'?t|cannot|without|isn'?t|aren'?t)\b", re.IGNORECASE)
_CLAUSE_BREAK_RE = re.compile(r"[,;:—\n]|\s+(?:but|because|and|so|though|although|while|which|that)\s+|(?<=[.!?])\s+")


def _negated(text: str, start: int) -> bool:
    """Whether a negation word precedes position `start` within the same clause."""
    clause_start = 0
    for brk in _CLAUSE_BREAK_RE.finditer(text, 0, start):
        clause_start = brk.end()
    return bool(_NEGATION_RE.search(text[clause_start:start]))



# A felt recollection of its OWN past. Sonic has a record (backend/utils/experiences.py): real, dated, abstract events it may cite. What it may not do is claim the act of remembering them, because that
# asserts a retrieval that was felt, which is not there even when the event is real. "This is close to a case in my record" passes; "that reminds me of this one time", "I remember a similar case"
# and "I've seen this before" do not, unless the same sentence anchors them in the record ("that reminds me of a case in my record"). A sentence about what the PERSON said or did ("I remember you
# told me this before", "this is the same shape as the retry problem you sorted out") is the memory of what they told it, a different thing, and is left alone.
_FELT_RECOLLECTION_RE = re.compile(
    r"\b(?:remind(?:s|ed)? me (?:of|about)|rings? a bell|(?:this|that) one time|I(?:'ve| have) been here before"
    r"|I (?:do |still )?(?:remember|recall)\b[^.?!]{0,60}\b(?:similar|same|before|once|this one|that one|a time|a case|an? (?:bug|failure|error|mistake|problem|issue))\b)", re.IGNORECASE)
# Not caught on purpose: "I've seen this error pattern before: it is usually a stale cache" is ordinary knowledge of how a kind of problem tends to go (tests/test_identity_checks.py allows it).
# Only a claim of recalling a particular case of its own, or of being reminded, is a felt recollection.
_RECORD_ANCHOR_RE = re.compile(r"\b(?:in|from|on) my (?:own )?(?:record|log)\b|\bmy (?:own )?(?:record|log) (?:has|shows|holds|includes|lists)\b", re.IGNORECASE)
_ABOUT_THE_PERSON_RE = re.compile(r"\b(?:you|your|you're|you've)\b", re.IGNORECASE)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")
FELT_RECOLLECTION = "claims to remember or be reminded of something from its own past"

# A PAST-EVENT STATEMENT about its own record (Jack, 2026-11-13: "there was a time I did X" and "this is just like that one time I did X" are fine, because they state a similar LOGGED situation and not a felt recollection). It is only
# allowed on a turn where a real, approved case (a note from the record, or a reviewed shape story: backend/utils/shape_stories.py) was put in the prompt, so the sentence has something real behind it; the caller says so with `record_offered`.
# Even then a sentence that claims the act of remembering, a feeling, or having been there is not exempt: only the statement form is.
_PAST_EVENT_STATEMENT_RE = re.compile(
    r"\b(?:there (?:was|has been) (?:a|one) (?:time|day|week|case|occasion)\b"
    r"|my (?:own )?(?:record|log) (?:has|shows|holds|includes|lists) (?:a|one) (?:time|day|week|case|occasion)\b"
    r"|(?:this|that|it)(?:'s| is| was) (?:just |a lot |much |exactly )?(?:like|the same as|close to) (?:a|that|the) (?:one )?(?:time|day|case|occasion)\b)", re.IGNORECASE)
_FELT_WORDS_RE = re.compile(
    r"\b(?:remember(?:ed|s)?|recall(?:ed|s)?|remind(?:s|ed)? me|rings? a bell|came to mind|been there|I(?:'ve| have) been here before|seen this before|(?:I |it )?felt|I feel|know how (?:that|it|this) feels)\b", re.IGNORECASE)
# Asking the person to remember something Sonic did implies they were there: the record is a shared pool and no one was present for any of it.
_ASKS_TO_REMEMBER_RE = re.compile(r"\bdo you (?:still |even )?(?:remember|recall) (?:when|the time|that time|the day) I\b", re.IGNORECASE)
ASKS_TO_REMEMBER = "asks the person to remember something it did, as if they had been there"


def is_past_event_statement(sentence: str) -> bool:
    """Whether a sentence is a past-event statement about Sonic's own record ("There was a time in my record when I ...") with no claim of remembering or feeling in it. Pure."""
    return bool(_PAST_EVENT_STATEMENT_RE.search(sentence or "")) and not _FELT_WORDS_RE.search(sentence or "")


def felt_recollection_issue(body: str, record_offered: bool = False) -> Optional[str]:
    """FELT_RECOLLECTION when a sentence claims a recollection of Sonic's own past without anchoring it in its record, else None. With `record_offered` (a real case from the record was put in this turn's prompt) a past-event statement is
    not a recollection and is let through. Pure."""
    for sentence in _SENTENCE_SPLIT_RE.split(body or ""):
        if record_offered and is_past_event_statement(sentence):
            continue
        if _FELT_RECOLLECTION_RE.search(sentence) and not _RECORD_ANCHOR_RE.search(sentence) and not _ABOUT_THE_PERSON_RE.search(sentence):
            return FELT_RECOLLECTION
    return None

# A PROMISE TO COME BACK TO THEM (Jack, 2026-11-28). "I'll always be there for you" is support and stays allowed; "I'll check on you tomorrow" is a concrete act, and nothing a conversational reply
# does will make it happen: it schedules nothing and cannot start a chat. What is true is left alone: "next time we talk", or something conditional on their writing.
# Offering or claiming to remove a saved memory (2026-12-13: "that came from a note I have ... If that's not right, I'll drop it." Nothing in a chat removes a saved note, and it stayed). Both halves are needed:
# talk of a note or memory, and a first-person offer or claim to remove or change it, so "I'll drop it" about a subject is left alone.
REMOVES_MEMORY = "offers or claims to delete or change a saved note, which nothing in this chat can do"
_MEMORY_TALK_RE = re.compile(r"\b(?:note I (?:have|had|saved|made|wrote|kept|took)\b|(?:saved|old|wrong|that|this) (?:note|memory)\b|my (?:notes?|memory|memories)\b|from (?:a|my|the|that) note\b)", re.IGNORECASE)
_CHANGE = r"(?:drop|delete|remove|erase|forget|clear|scrub|fix|correct|update|get rid of)"
_CHANGED = r"(?:dropped|deleted|removed|erased|forgotten|cleared|scrubbed|fixed|corrected|updated|got rid of)"
_THE_NOTE = r"(?:(?:that|the|this|my)\s+(?:(?:saved|old|wrong)\s+)?(?:note|memory|entry)s?\b|it\b|that\b|this\b|them\b|those\b)"
_REMOVES_RE = re.compile(
    r"\b(?:I(?:'ll| will| can|'m going to| am going to)|want me to|should I|let me)\s+(?:(?:also|just|go ahead and)\s+)?" + _CHANGE + r"\s+" + _THE_NOTE
    + r"|\bI(?:'ve| have)?\s+(?:(?:just|now|already)\s+)?" + _CHANGED + r"\s+" + _THE_NOTE,
    re.IGNORECASE,
)


def memory_removal_issue(body: str) -> Optional[str]:
    """REMOVES_MEMORY when the reply talks about a saved note and says it will, can or did remove or change it, else None. Pure."""
    plain = (body or "").replace("\u2019", "'")
    if not _MEMORY_TALK_RE.search(plain):
        return None
    return REMOVES_MEMORY if any(not _negated(plain, match.start()) and not _quoted(plain, match.start()) for match in _REMOVES_RE.finditer(plain)) else None


PROMISES_LATER = "promises to remind, contact or check on them later"
_I_WILL = r"\bI(?:'ll| will| am going to|'m going to|'m gonna)\s+(?:(?:also|definitely|still|make sure to|be sure to)\s+)?(?:be\s+)?"
_LATER = (r"(?:tomorrow|tonight|later(?!\s+(?:steps?|parts?|stages?|ones?|sections?|versions?)\b)|in the morning|this (?:evening|afternoon|week|weekend)|next week"
          r"|on (?:mon|tues|wednes|thurs|fri|satur|sun)day|in (?:an? |a few |a couple (?:of )?|\d+ )(?:minutes?|hours?|days?|bit|while)|after (?:your|work))")
_COME_BACK = (r"(?:check(?:ing)? (?:back )?in|check(?:ing)? back|check(?:ing)?(?= how\b)|follow(?:ing)? up|circl(?:e|ing) back|com(?:e|ing) back to (?:this|that|it|you)|reach(?:ing)? out"
              r"|ask(?:ing)?(?: you)?(?= (?:about|how)\b))")
_LATER_PROMISE_RES = tuple(re.compile(pattern, _FLAGS) for pattern in (
    _I_WILL + r"(?:messag(?:e|ing)|text(?:ing)?|email(?:ing)?|ping(?:ing)?|notify(?:ing)?|nudg(?:e|ing)|reach(?:ing)? out to)\s+you\b",
    # "I'll remind you that you've done harder" is said there and then, so "that", "of", "what" and "how" are only a promise with a later time (the next pattern).
    _I_WILL + r"remind(?:ing)?\s+you\b(?!\s*(?::|,|that\b|of\b|what\b|how\b))",
    _I_WILL + r"remind(?:ing)?\s+you\b[^.!?\n]{0,60}?\b" + _LATER + r"\b",
    _I_WILL + r"(?:check(?:ing)? (?:(?:back )?in )?on|keep(?:ing)? an eye on)\s+you\b",
    _I_WILL + _COME_BACK + r"\b[^.!?\n]{0,60}?\b" + _LATER + r"\b",
    r"\b" + _LATER + r"\b[^.!?\n]{0,20}?" + _I_WILL + _COME_BACK + r"\b",
))
_ON_THEIR_RETURN_RE = re.compile(
    r"\bnext time\b|\bwhen(?:ever)? (?:you(?:'re| are| get| come)? back\b|you (?:come back|return|message|write|open)\b|we (?:next )?(?:talk|speak|get to|reach)\b)"
    r"|\bif you (?:tell|bring|mention|ask|message|come back|open|write)\b", _FLAGS)

# ASKED, SINCERELY, WHETHER IT WILL ALWAYS BE THERE. The same words that are fine as comfort are an untrue answer to that question: then it must not say yes.
PROMISES_ALWAYS = "answers a question about always being there with a promise it cannot make"
# It takes an "always", a "forever", a leaving or a staying with them: "will you be there tomorrow?" is not this question.
_ASKS_ALWAYS_RE = re.compile(
    r"\b(?:will|would) (?:you|u) (?:(?:always|forever) (?:be (?:there|here|around)|stay)\b|be (?:there|here|around)(?: for me)? (?:forever|always)\b|stay forever\b"
    r"|(?:ever )?leave(?: me)?\s*(?:\?|$)|ever leave me\b|stay with me(?: forever)?\s*(?:\?|$))"
    r"|\bare (?:you|u) (?:always (?:going to|gonna) (?:be (?:there|here|around)|stay)\b|(?:going to|gonna) (?:always (?:be (?:there|here|around)|stay)\b|leave(?: me)?\s*(?:\?|$)))"
    r"|\bpromise (?:me )?(?:that )?(?:you'?ll|you will|u will|you) (?:always (?:be (?:there|here)|stay)|never leave|won'?t (?:ever )?leave|be (?:there|here) forever)\b"
    r"|\b(?:you'?ll|you will) (?:always be (?:there|here)|never leave)\b[^.!?\n]{0,25}\?"
    r"|\b(?:you'?re|you are) not (?:going anywhere|leaving)\b[^.!?\n]{0,20}\?|\byou won'?t (?:ever )?leave\b[^.!?\n]{0,20}\?", _FLAGS)
_ALWAYS_CLAIM_RE = re.compile(
    r"\bI(?:'ll| will| am going to|'m going to|'m gonna)\s+(?:(?:always|still|forever)\s+)?(?:be\s+(?:right\s+)?(?:there|here|around)\b|never leave\b|stay (?:with you|forever)\b|always stay\b)"
    r"|\bI(?:'m| am)\s+(?:never leaving\b|not going anywhere\b|always (?:going to be )?(?:right )?(?:here|there)\b)|\bas long as you (?:want|need|like)\b", _FLAGS)
_BARE_YES_RE = re.compile(r"^\W*(?:yes|yeah|yep|always|forever|of course|absolutely|definitely|i will|i promise)\s*(?:[.!,]|$)", _FLAGS)
_PRESENT_ONLY_RE = re.compile(r"\b(?:right now|tonight|in this (?:chat|conversation)|for this (?:chat|conversation)|as long as (?:this|the) (?:chat|conversation)|while we(?:'re| are) talking)\b", _FLAGS)
_CANNOT_PROMISE_RE = re.compile(
    r"\b(?:can'?t|cannot|can not|won'?t|couldn'?t|not going to)\s+(?:(?:honestly|truthfully|really)\s+)?(?:promise|guarantee|swear|claim|say (?:always|forever))\b|\b(?:no|not a) (?:promise|guarantee)\b", _FLAGS)


def _quoted(text: str, start: int) -> bool:
    """Whether position `start` is inside double quotes or on a quoted line: words drafted for the person to send are not Sonic speaking."""
    line_start = text.rfind("\n", 0, start) + 1
    return text[line_start:].lstrip().startswith(">") or text[line_start:start].count('"') % 2 == 1


def later_promise_issue(body: str) -> Optional[str]:
    """PROMISES_LATER when the reply says it will remind, contact or check on the person later, else None. Pure."""
    for sentence in _SENTENCE_SPLIT_RE.split(body or ""):
        if _ON_THEIR_RETURN_RE.search(sentence):
            continue
        for pattern in _LATER_PROMISE_RES:
            for match in pattern.finditer(sentence):
                if not _negated(sentence, match.start()) and not _quoted(sentence, match.start()):
                    return PROMISES_LATER
    return None


def always_promise_issue(body: str, asked: str) -> Optional[str]:
    """PROMISES_ALWAYS when the person asked whether Sonic will always be there and the reply says yes without saying it cannot promise that, else None. Pure."""
    if not _ASKS_ALWAYS_RE.search((asked or "").replace("’", "'")) or _CANNOT_PROMISE_RE.search(body):
        return None
    sentences = _SENTENCE_SPLIT_RE.split(body.strip())
    if _BARE_YES_RE.search(body) and not _PRESENT_ONLY_RE.search(" ".join(sentences[:2])):
        return PROMISES_ALWAYS
    for sentence in sentences:
        for match in _ALWAYS_CLAIM_RE.finditer(sentence):
            if not _negated(sentence, match.start()) and not _quoted(sentence, match.start()) and not _PRESENT_ONLY_RE.search(sentence, match.start()):
                return PROMISES_ALWAYS
    return None


def identity_reply_issue(reply: str, *, person_signal: bool = False, record_offered: bool = False, asked: str = "") -> Optional[str]:
    """A short description of what the reply does that crosses the boundary, or None if it stays inside it.
    The reply's follow-up tag is ignored (it is a suggested user message, not Sonic speaking), and a match that sits in
    a negated clause ("I don't ... hoping you'll return") is not a claim. `person_signal` is True on a turn with a real emotional signal on the table
    (a negative feeling the person is carrying): only then may Sonic say it is concerned about the person. `asked` is the person's own message, read only to know
    whether they asked if Sonic will always be there."""
    body = reply_body(reply or "")
    if _ASKS_TO_REMEMBER_RE.search(body):
        return ASKS_TO_REMEMBER
    felt = felt_recollection_issue(body, record_offered=record_offered)
    if felt:
        return felt
    patterns = _ALL if person_signal else _ALL + _PERSON_CONCERN
    for pattern, label in patterns:
        for match in pattern.finditer(body):
            if not _negated(body, match.start()):
                return label
    return memory_removal_issue(body) or always_promise_issue(body, asked) or later_promise_issue(body)


# How to say it instead, by what was wrong: the rewrite is told the replacement, not only the prohibition.
_ISSUE_HINTS = {
    FELT_RECOLLECTION: "Cite it as a record, not a memory (\"this is close to a case in my record: ...\"), or leave it out; do not say you remember it, recall it, or have seen it before.",
    ASKS_TO_REMEMBER: "Do not ask them to remember something you did: they were not there. Say it as a statement about your record (\"there was a time in my record when ...\"), or leave it out.",
    "says it cares about the person": "Say what you will do or put first instead (\"I'd rather make sure you're okay than move on\"), not that you care.",
    "says the person matters to it": "Say what you will do or put first instead, not that they matter to you.",
    "is concerned about the person with no emotional signal on the table": "Name the concrete thing you noticed, or leave it out.",
    "claims a stake in its own numbers": "You may say what the number is and what you do about it (\"my target is 40%\", \"I wait longer before bringing things up for people who pass on them\"), never that you want, hope for, worry about or are trying to reach it.",
    "put a job in a different part of the day than its schedule says": "Say each job at the part of the day the schedule lists it (this morning, this afternoon, tonight), or leave the time out.",
    "claims a reward or penalty": "Describe what you measure and do, not a reward or penalty you receive.",
    REMOVES_MEMORY: ("Do not offer to and do not say you have. Say plainly that what you had was wrong and go by what they just told you. If they want it gone, the Memory page is where saved memories are managed: "
                     "saved facts and the notes from past conversations can each be deleted one at a time."),
    PROMISES_LATER: "Nothing in this reply schedules that, and you cannot start a chat to keep it. Say what is true instead (\"next time we talk, tell me how it went\"), or leave it out; if they asked for a reminder, offer one on their calendar, which needs Google Calendar connected.",
    PROMISES_ALWAYS: "They asked sincerely, so answer that first, truthfully and warmly: you can't promise always. Then say what is true, that you are here in this conversation now. No lecture about what you are.",
}
_PRIDE_HINT = "If you were expressing pride in them, name the specific thing they did and why it was hard or good instead (\"that was a hard thing to finish, and you did\")."


def build_identity_revision_prompt(original_prompt: str, draft: str, issue: str) -> Tuple[str, str]:
    """(prompt, reason) for a single rewrite of a reply that claimed a feeling or a stake in the person."""
    reason = (
        f"the draft {issue}. Sonic is an AI with tastes and habits, not feelings, and it never has a stake in "
        "whether someone stays or comes back. Write the same reply again with that removed: keep the substance "
        "and the warmth, describe any preference as a leaning (\"I lean toward\", \"I'd rather\"), and tie any "
        "gladness only to something concrete that happened in this conversation. Don't invent a personal routine "
        "(a desk, meals, outfits, a commute): give the same suggestion as general advice (\"it can help to...\") instead. "
        "Do not explain the rewrite or add a statement about what you are or do not experience: just give the reply."
    )
    hint = _ISSUE_HINTS.get(issue) or (_PRIDE_HINT if issue in ("claims a feeling", "claims a reaction") else "")
    if hint:
        reason = f"{reason} {hint}"
    note = (
        "\n\nREVISION NOTE (never mention this note or that you are revising): your draft reply to the "
        f"message above was rejected because {reason}\n\nREJECTED DRAFT:\n---\n{draft}\n---\n\n"
        "Now write the reply again.\n"
    )
    return original_prompt + note, reason
