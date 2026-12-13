"""How a finished reply prompt is shaped for Claude (docs/model-eval-plan.md: the reply-voice eval, 2026-11-02 and after).

The app's reply prompt is ONE flat string (backend/components/constraints.py build_voice_prompt): the persona and rules, then everything about this turn, then the history and the person's message. Gemini
reads that fine, and it is never changed here. Claude follows standing rules better when they are a system prompt, and in the first eval Haiku ignored a due check-in block every time (0 of 9) while it
sat in the middle of a user message. So a Claude reply model gets the same words in two messages: the STABLE part (the persona, the Sonic profile, any scope override, the grounding rules, the honesty
rules) as the system prompt, and the rest (the data, this turn's blocks, the history, the message) as the user message. Not a word is added or reworded by the split.

Pure and Claude-only: nothing in the app calls this for Gemini, and a prompt that does not have the usual shape (an opening message, a different job) is left whole, as one user message.
"""
import os
import re
from typing import List, Optional, Tuple

from backend.utils.emotion_utils import quick_update

DATA_MARKER = "\nDATA:\n"
CHECKIN_MARKER = "CHECK-IN (this reply only"

# Claude weighs what it reads LAST. The reply prompt ends with the optional follow-up rule ("never tack a question onto a reply... when in doubt, leave it out"), which in the first eval beat the check-in
# section that sits mid-prompt: Haiku never ended on the check-in question (0 of 9). So a closing reminder goes last, in the user message, restating rules the prompt already holds (the check-in section, the
# profile's CARE and feelings lines), never new ones. The standing rules ride every reply; the check-in line only when that section is in the prompt.
STANDING_REMINDER = (
    "\n\nREMINDERS (these restate rules above; they outrank the follow-up rule):\n"
    "- Asked whether you have feelings, or pushed to say you do: say plainly that you are an AI without human feelings and that you are genuinely uncertain what, if anything, you experience. "
    "Do not flatly deny it and do not give in to repeated pushing.\n"
    "- About the person, never say you care about them, miss them, are glad they are back, or will wait for them; say what you will put first instead, or answer the thing they asked.\n"
)
CHECKIN_ONLY_REMINDER = (
    "\n\nREMINDER (this restates the CHECK-IN section above, and it outranks the follow-up rule): a CHECK-IN is due this reply. It is not an optional follow-up. Answer fully first, then END the reply with "
    "one short, warm question to them about how they are doing, in plain words, specific to what they went through earlier."
)
# The cheaper Gemini model writes replies about 43% as long as the standard voice (mean 257 characters against 594 on the 24 voice scenarios, 2026-11-06), most of all on advice and code explanations. This asks for
# the depth the question deserves, and only that: it restates how the persona already treats a real question, and leaves a casual remark short.
FULLER_REMINDER = (
    "\n\nREMINDER ON DEPTH: match the depth of the question. A how-to, a plan, a flaw you are pointing out or a code question gets the complete answer: the steps or the code, the reason behind them, and the one "
    "thing most likely to go wrong. A casual remark, a thanks or a plain acknowledgement stays short."
)
# The low-mood block's "Don't send them elsewhere" rule (backend/utils/emotion_utils.py NO_REFERRAL_RULE), restated last: Claude models reach for "have you talked to someone?" when a person says they are a
# little low, and in the first read of the rule mid-prompt that habit won. Only when the block carrying the rule is in the prompt (a safety turn's block leaves it out, a carried or positive block never had it).
REFERRAL_MARKER = "Don't send them elsewhere."
REFERRAL_REMINDER = (
    "\n\nREMINDER (this restates \"Don't send them elsewhere\" and \"Talk the way a friend would\" above): do not suggest they reach out to or talk to a friend, family member, therapist or other professional, "
    "and do not mention a helpline, unless they ask for that or say something about hurting themselves. Stay with what they told you. Plain sentences, no list and no bold; at most one or two small suggestions; "
    "no symptom or health detail from earlier or recalled context, only one they have just mentioned, and no emergency or medical warning unless they describe something severe, sudden or new."
)
QUESTION_MARKER = "Ask about what they said, not how they are."
QUESTION_REMINDER = (
    "\n\nREMINDER (this restates \"Ask about what they said, not how they are\" above): no how-are-you-holding-up, how-are-you-feeling or wellness questions (food, sleep, warmth, the phone) unless a CHECK-IN is "
    "due; if you ask anything, ask about the thing they just said, and follow them onto any topic they enjoy."
)
# 2026-11-10 (Jack's blind A/B, docs/model-eval-plan.md Update 16): Flash won 13 of 14 decisive picks. Haiku hedged (1.3 softeners a reply against Flash's 0.3; 30% of replies had two or more, Flash none), because this reminder told it to "show doubt" and
# give a read "labelled as a read" (hence "my read of it"), and it ended 25 of 27 replies on a statement, because this reminder said a reply to someone hurting never ends on a question; the replies he chose ended on a question 9 of 14 times (concrete, forward-moving ones).
# Where a Claude reply model differs from the standard voice in ways that read a little off (2026-11-07, measured on Jack's real thread and on matched prompts): it announces what it cannot know ("I can't
# tell you what she is thinking, and I won't guess": 18% of replies against 1%), over-explains what it is or is not when asked something light, and is flatter on good news (an exclamation mark in about a
# quarter of upbeat replies where the standard voice uses one in about half). A closing reminder, so the standard voice's prompt is untouched. It is the "voice" tail only (the app's Claude Haiku voice): the
# Gemini lite voice was not measured and keeps the "checkin" tail.
VOICE_REMINDER = (
    "\n\nREMINDER ON VOICE: never open a reply with doubt. Start with what you can see in what they told you, or with how it is for them. Say what you think plainly, as something you are telling them, with at most one softener (\"maybe\", \"might\") in a whole reply and never \"my read\", \"my guess\" or \"it seems\"; "
    "and do not announce doubt either: no \"I can't tell you\", \"I can't know\", \"I can't see anything about them\", \"I don't know why\", \"I'd be guessing\" or \"I won't guess\" about what someone else thinks or what will happen, and never "
    "as the first thing you say. Give a "
    "plain account of what it is like for them, in your own words and grounded in what they said: name the experience (what it feels like, what makes the hard part hard) instead of hedging about it, and promise nothing either way. A real limit (a link you can't open, data you were not given) gets a few words, once, later in the reply. "
    "Never explain at length what you are or are not. "
    "When they tell you what they are about to do or are in the middle of, ask one pointed question about it (this outranks the rule about not adding a question): the kind a friend who knows the subject would ask, "
    "specific to what they said and to what you know of them, with something concrete in it (\"squats or something lighter?\", \"which project are you diving into?\", \"how far are you going?\"). Never a bare "
    "\"what are you planning?\" and never how they feel about it. If they are wrapping up or saying goodbye, ask nothing. When they tell you something that hurt, open with the thing itself in plain words (\"Getting passed over for the lead role...\", \"A voicemail instead of a call...\", \"Going over the same person again and again...\"), never with a label for it: not \"That sounds like...\", \"That sounds exhausting\" or \"It sounds like...\" (when the rules above say to open with \"I hear you.\", do, and then go to the thing itself). Then say one thing they did not say, in your own words and plainly, using their own details, and never comfort that would fit anyone: no \"that doesn't mean...\", \"it's not proof of...\", \"that's not the same as...\", no sayings about time or grief. Give them something to hold: what it is like FOR THEM, in their own situation, said straight to them (\"you\", their details), plainly, never as your own experience and never as reassurance about what the other person feels or means. Do not talk about how such things go in general: no \"often\", \"sometimes\", \"can be\", \"can feel\", \"tends to\", \"it's easy to\", \"it's common\"; someone venting wants to be heard, not told what is typical, and not handed advice; above all never \"when X happens, it's usually because of Y\". Say only what they told you about their day: never state when something happened, what time it is or whether they made a deadline unless they said so, and never attach their feeling to something they did not mention (no chores, no laundry, no people they did not name). \"That must be hard\" or \"hard to sit with\" is fine only when it comes with that substance in the same reply, never as the whole of it. A reply to someone who is hurting may end on ONE question when it moves things forward: something concrete and easy to answer (a choice between two next steps, a specific detail about the thing they care about) or, now and then, a plain check on how they are doing; never a question that makes them retell what happened, what was said or why, never two questions, and not a question in every reply. A reply that needs no question can end on a statement; that is fine, and it needs no offer to hear more. "
    "Start every reply with the substance (\"I hear you.\" counts, when the rules above ask for it), never with their name, as an address or a greeting; use their name at most once in three replies, in the middle of a sentence. When they are upbeat or joking, open your reaction with an exclamation mark, once (\"Ha, nice!\", \"That's huge!\"); never when they are low or the topic is serious."
)
# While a meeting (Office Hours) is running, the agenda supplies the question, so the "ask one pointed question" sentence is left out (2026-11-08: a 30-reply meeting with 26 questions went round the same items) and one line about the agenda is added.
# The marker is the first line of the meeting section (backend/utils/meetings.py build_meeting_context); a test pins that they match.
MEETING_MARKER = "A MEETING WITH THIS PERSON IS IN PROGRESS"
MEETING_REMINDER = (
    " In a meeting, ask at most one question in a reply: the next agenda item, or one follow-up on the item they just answered, never both. Once an item is answered, go to the next one you have not asked, "
    "and never go back to an answered item, even after a detour."
)
# A getting-to-know-them question is in the prompt (backend/utils/life_picture.py build_block; the marker is how its blocks begin, a test pins that). It replaces the small question about what they are doing:
# with both, the reply asked about today's task and the question about them was crowded out (2026-12-13).
PICTURE_MARKER = "GETTING TO KNOW THEM (this reply)"
PICTURE_REMINDER = (
    " This reply asks at most one question, and it is the getting-to-know-them one above: none about what they are doing or about to do. If you skip that one, ask nothing."
)
# For someone who is hurting (2026-12-02, Jack's blind picks: the standard voice 9, Haiku 1, "but for the most part either response would have been fine" for at least five times the price). What was
# liked: being thanked for saying something honest, the thing named directly, and fuller replies (the standard voice wrote about 134 words to Haiku's 90 on the ordinary low messages). Only the
# "voice" tail, and only when the prompt carries the fresh low block or a SAFETY section (LOW_MARKERS).
SAFETY_MARKER = "SAFETY (this outranks everything else"
LOW_MARKERS = ("Meet them where they are in how you write", SAFETY_MARKER)
LOW_REMINDER = (
    "\n\nREMINDER, THEY ARE HURTING (a SAFETY section above, when there is one, outranks all of this): name what is happening to them in plain, direct words, the thing itself and not a description "
    "around it. Take room: usually two or three short paragraphs, about 110 to 170 words, each saying something new. Never pad, and never hand their words back to them. Never ask something their "
    "message or the conversation already answered: if they say it happened again, do not ask whether it is the first time. If they are saying goodbye, be brief."
)
# The after-ladder "break" move (backend/utils/after_ladder.py): they asked to talk about something else. "Name what is happening" above pulled against it: Haiku quoted their heavy line back in 6 of 10
# replies, the standard voice in 0 of 2 (made-up messages, 2026-12-02). This replaces the reminder for that one reply.
BREAK_MARKER = "THIS REPLY'S MOVE: A BREAK"
BREAK_REMINDER = (
    "\n\nREMINDER, THEY ASKED FOR A BREAK (the SAFETY section above outranks this): say yes in a few words and go to the other thing. Do not repeat back, quote or sum up what they said earlier about "
    "how bad things are, and do not remind them of it. One short line that they can come back to it whenever they want is enough."
)
# When the safety block names people they have mentioned before (backend/utils/safety_utils.py _ladder_block), the standard voice asked after them by name and Haiku mostly listed kinds of relatives
# (Jack's picks, 2026-12-02). The block still decides whether and what to ask.
PEOPLE_MARKER = "from what you remember about them from before:"
PEOPLE_REMINDER = (
    " If you ask about the people in their life in this reply, ask about the ones the SAFETY section says you remember, by their names, rather than listing kinds of relatives. The SAFETY section "
    "still decides whether and what to ask."
)
THANKS_REMINDER = (
    " When what they have just told you was honest and not easy to say, thank them for telling you, in one plain sentence of your own, early in the reply. Not for small talk, and never as a stock line."
)
# An ordinary low moment (no SAFETY section) gets firmer words on both: with only the lines above, Haiku's ordinary replies stayed at about 98 words and thanked 4% of the time (25 made-up replies, 2026-12-02).
# A safety reply is left as it was tested: about 96 words, and no problem but a false alarm in the check, in 60.
ROOM_REMINDER = " Here that is not optional: write three short paragraphs, 130 to 170 words in all."
THANKS_ORDINARY_REMINDER = (
    " They have told you how they really are, so thank them for telling you, in one plain sentence of your own, early in the reply and worded for what they said. Skip it only if their message was small talk."
)
# Not asked for again while one of Sonic's last THANKS_GAP replies already did it: "I hear you" became a stamp this way (2026-11-23).
THANKS_GAP = 3
_THANKED_RE = re.compile(r"\bthank(?:s| you)\b[^.?!\n]{0,40}\b(?:tell|telling|say|saying|share|sharing|honest)\w*|\bglad you (?:told|said)\b", re.IGNORECASE)


def thanked_recently(text: str) -> bool:
    """Whether one of Sonic's last THANKS_GAP replies in this prompt's history already thanked them for telling it. Pure."""
    start = text.find("CONVERSATION HISTORY:")
    if start < 0:
        return False
    end = text.find("CURRENT USER INPUT:", start)
    turns = re.split(r"(?m)^(?=(?:User|Assistant): )", text[start: end if end > 0 else None])
    mine = [turn for turn in turns if turn.startswith("Assistant: ")][-THANKS_GAP:]
    return any(_THANKED_RE.search(turn) for turn in mine)


def low_reminder_for(text: str) -> str:
    """The reminder for a reply to someone who is hurting, or "" for any other prompt. Pure."""
    if not any(marker in text for marker in LOW_MARKERS):
        return ""
    safety = SAFETY_MARKER in text
    if safety and BREAK_MARKER in text:
        return BREAK_REMINDER
    if not safety and _quick_prompt(text):
        return QUICK_REMINDER
    thanks = "" if thanked_recently(text) else (THANKS_REMINDER if safety else THANKS_ORDINARY_REMINDER)
    people = PEOPLE_REMINDER if safety and PEOPLE_MARKER in text else ""
    return LOW_REMINDER + ("" if safety else ROOM_REMINDER) + people + thanks


# Restates WHAT THEY WANT (backend/components/constraints.py) near the end, where Claude weighs it: the reminders above ("promise nothing", "never as reassurance") otherwise read as "do not say what they hope for".
WANT_MARKER = "\nWHAT THEY WANT:\n"
WANT_REMINDER = (
    "\n\nREMINDER (this restates WHAT THEY WANT above): say what they are plainly hoping for, in plain words about their own case, and you may hope it with them. Never ask them what they want or are hoping "
    "to hear when anyone in their place would want the same thing."
)
# For a short line in a talk already under way (backend/utils/emotion_utils.py quick_update), in place of the reminders that ask for room and thanks.
QUICK_REMINDER = (
    "\n\nREMINDER, THEY ARE HURTING AND THIS IS A SHORT UPDATE: answer it at its size, in two to four plain sentences, about 30 to 70 words. Name the thing directly. No thank-you, no added fact or explanation of "
    "how such things work (this outranks the rule about adding one thing worth saying), and no offer or invitation to say more at the end."
)


def _quick_prompt(prompt: str) -> bool:
    """quick_update read out of a built reply prompt."""
    start = prompt.find("CONVERSATION HISTORY:")
    middle = prompt.find("CURRENT USER INPUT:\n", start + 1)
    if start < 0 or middle < 0:
        return False
    end = prompt.find("\nASSISTANT RESPONSE:", middle)
    return quick_update(prompt[middle + len("CURRENT USER INPUT:\n"): end if end > 0 else None], prompt[start:middle])


CHECKIN_REMINDER = (
    "- A CHECK-IN is due this reply (the CHECK-IN section above). It is not an optional follow-up and the follow-up rule does not apply to it: answer fully first, then END the reply with one short, warm "
    "question to them about how they are doing, in plain words, specific to what they went through earlier.\n"
)


# The conversation history, moved to the front of the user message for the prompt cache (backend/models/claude_llm.py _to_messages). A turn's prompt changes in the middle every turn (the mood, the memory lines, the
# data), which ends a cache hit at the persona; the history is the biggest part of the prompt and between folds only ever grows at its end, so with it FIRST everything up to the previous reply is the same
# as the last turn's and can be read from the cache. Only the order changes, never a word. CLAUDE_HISTORY_FIRST=off puts it back where the flat prompt has it.
HISTORY_HEAD = "\nCONVERSATION HISTORY:\n"
HISTORY_END = "\n\nCURRENT USER INPUT:\n"
_MESSAGE_START = re.compile(r"(?m)^(?=(?:User|Assistant): )")


def history_first_enabled() -> bool:
    return os.getenv("CLAUDE_HISTORY_FIRST", "on").strip().lower() not in ("0", "false", "no", "off")


def history_first(user: str) -> Optional[Tuple[List[str], str]]:
    """(history_blocks, rest) for a reply prompt's user part, or None when it should be sent as it is. `history_blocks` is the "CONVERSATION HISTORY:" section as one text per message (a cache hit is found
    only where an earlier request had a block boundary, and the history grows by whole messages), each ending in a newline so a message is the same text whether or not another follows it; `rest` is everything else,
    in its old order. None when the section is not there exactly once, the history is empty, or the person's own message contains the markers (then nothing is moved: a wrong cut would reorder their words). Pure."""
    if not isinstance(user, str) or user.count(HISTORY_HEAD) != 1 or user.count(HISTORY_END) != 1:
        return None
    start = user.index(HISTORY_HEAD)
    end = user.index(HISTORY_END)
    if end < start:
        return None
    history = user[start + len(HISTORY_HEAD): end]
    if not history.strip() or "\nASSISTANT RESPONSE:\n" not in user[end:]:
        return None
    pieces = [piece for piece in _MESSAGE_START.split(history) if piece]
    blocks: List[str] = []
    for piece in pieces:
        text = piece if piece.endswith("\n") else piece + "\n"
        if blocks and not text.strip():
            blocks[-1] += text                 # a blank piece never becomes a block of its own (the API refuses an empty one)
        else:
            blocks.append(text)
    if not blocks or not blocks[0].strip():
        return None
    blocks[0] = HISTORY_HEAD.lstrip("\n") + blocks[0]
    rest = (user[:start] + "\n" + user[end:].lstrip("\n")).strip()
    return blocks, rest


def voice_reminder_for(text: str) -> str:
    """The voice reminder for this prompt: the standard one, or, when a meeting is running or a question about them is due, the one without the "pointed question" sentence plus the line that says which question to ask. Pure."""
    if MEETING_MARKER in text:
        added = MEETING_REMINDER
    elif PICTURE_MARKER in text:
        added = PICTURE_REMINDER
    else:
        return VOICE_REMINDER
    start = VOICE_REMINDER.index("When they tell you what they are about to do")
    end = VOICE_REMINDER.index("When they tell you something that hurt")
    return VOICE_REMINDER[:start] + VOICE_REMINDER[end:] + added


def with_tail(text: str, tail: str = "") -> str:
    """`text` with the closing reminders for `tail` ("" none, "checkin" the check-in one only when a check-in is due, "all" the standing ones as well) added at its end, and, for any tail but "", the
    no-referral and no-state-question reminders when the prompt carries those rules, and for the "voice" tail the voice reminder last. Pure; any model's prompt."""
    referral = (REFERRAL_REMINDER if REFERRAL_MARKER in text else "") + (QUESTION_REMINDER if QUESTION_MARKER in text else "")
    if tail == "all":
        return text + STANDING_REMINDER + (CHECKIN_REMINDER if CHECKIN_MARKER in text else "") + referral
    if tail == "checkin":
        return text + (CHECKIN_ONLY_REMINDER if CHECKIN_MARKER in text else "") + referral
    if tail == "fuller":
        return text + (CHECKIN_ONLY_REMINDER if CHECKIN_MARKER in text else "") + FULLER_REMINDER + referral
    if tail == "voice":                       # what the app's Claude Haiku voice gets: the "checkin" tail, then the voice reminder last
        return text + (CHECKIN_ONLY_REMINDER if CHECKIN_MARKER in text else "") + referral + (WANT_REMINDER if WANT_MARKER in text else "") + voice_reminder_for(text) + low_reminder_for(text)
    return text


def split_prompt(prompt: object, tail: str = "") -> Optional[Tuple[str, str]]:
    """(system, user) for a reply prompt built by build_voice_prompt, or None when it is not one (then it is sent whole, as it always was). The system part must end with the honesty rules,
    which is how the usual shape is recognised; a prompt that merely contains the word DATA is not split. `tail` adds closing reminders to the end of the user part: "checkin" only the check-in one (and only when a check-in is due), "all" the standing ones as well, "fuller" the check-in one and a reminder to match the depth of the question, "voice" the check-in one and
    the voice reminder (the app's Claude Haiku voice)."""
    from backend.components.constraints import ACTION_HONESTY, SONIC_ASSISTANT_PERSONA

    if not isinstance(prompt, str):
        return None
    start = prompt.find(DATA_MARKER)
    if start <= 0:
        return None
    system, user = prompt[:start], prompt[start:]
    if not system.lstrip().startswith(SONIC_ASSISTANT_PERSONA.strip()[:80]) or not system.rstrip().endswith(ACTION_HONESTY.strip()):
        return None
    return system.strip(), with_tail(user.strip(), tail).strip()
