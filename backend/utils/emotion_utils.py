import os
import re
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple

# Session-scoped emotional attunement. The reasoner reads an {"valence", "intensity"} reading off
# each user message; this module merges it with a time/turn-decayed prior so the assistant stays
# attuned to a feeling after the topic changes, then relaxes as it plausibly passes. Pure
# functions, no I/O — same read-time-decay approach as memory_utils.effective_confidence (the
# stored intensity is never mutated, the current value is always computed fresh).
#
# Defaults are deliberately slow: a real upset (a breakup, a bad diagnosis) is not over in ten
# messages or half an hour, and measured against the real reasoner the previous 45 min / 0.9 per
# turn dropped acute distress below the injection threshold after about ten messages.
EMOTION_HALF_LIFE_MINUTES = float(os.getenv("EMOTION_HALF_LIFE_MINUTES", "90"))
EMOTION_TURN_DECAY = float(os.getenv("EMOTION_TURN_DECAY", "0.93"))
EMOTION_INJECTION_THRESHOLD = float(os.getenv("EMOTION_INJECTION_THRESHOLD", "0.2"))
# A new reading of the opposite polarity must clear this bar to override a prior feeling that
# hasn't decayed yet — a passing "haha" shouldn't instantly erase real distress, but a clear
# recovery should.
EMOTION_OPPOSITE_OVERRIDE_MIN = float(os.getenv("EMOTION_OPPOSITE_OVERRIDE_MIN", "0.3"))
# Below this, a carried-forward prior is dropped entirely rather than lingering as noise.
_EMOTION_DROP_BELOW = 0.05
# The reply right after the topic changes gets one short, specific acknowledgement that the feeling
# hasn't been forgotten; every reply after that only keeps the calmer register (acknowledging it
# again and again reads as nagging).
EMOTION_TOUCH_MAX_TURNS = int(os.getenv("EMOTION_TOUCH_MAX_TURNS", "1"))
# Energy ceiling. While a negative feeling is still being carried, the assistant's own energy is
# capped at what the USER has actually shown since it began: a positive reading weaker than
# EMOTION_OPPOSITE_OVERRIDE_MIN doesn't end the carried feeling, but is remembered as the user's
# "lift" so far. A lift at or above this floor counts as a real flicker (a bit of humor, relief);
# below it, the user has shown nothing and the ceiling is their low level. A reading at or above the
# override bar ends the carried feeling entirely, which lifts the ceiling — the user's own recovery.
EMOTION_LIFT_FLOOR = float(os.getenv("EMOTION_LIFT_FLOOR", "0.1"))
# Below this intensity a "low" (never "distressed") reading leaves Sonic's own material on (own_material_tier).
OWN_MATERIAL_LOW_CEILING = float(os.getenv("OWN_MATERIAL_LOW_CEILING", "0.5"))
_GIST_MAX_CHARS = 120

NEGATIVE_VALENCES = {"distressed", "low", "frustrated"}
POSITIVE_VALENCES = {"positive", "excited"}
VALID_VALENCES = NEGATIVE_VALENCES | POSITIVE_VALENCES | {"neutral"}
# What the person seems to want from this reply, as distinct from how they feel. Describes the
# current message only, so it is never carried forward onto a later turn.
# "celebration": they are sharing good news (a match, an offer, a result) and want it explored with them.
VALID_NEEDS = {"venting", "solving", "reassurance", "distraction", "celebration"}


def _polarity(valence: str) -> int:
    if valence in NEGATIVE_VALENCES:
        return -1
    if valence in POSITIVE_VALENCES:
        return 1
    return 0


def normalize_reading(raw: Any) -> Tuple[str, float]:
    """Defensively coerces whatever the model returned into (valence, intensity). Anything
    unrecognized or malformed becomes ("neutral", 0.0) — never guess an emotion from bad data."""
    if not isinstance(raw, dict):
        return "neutral", 0.0
    valence = str(raw.get("valence", "")).strip().lower()
    if valence not in VALID_VALENCES:
        return "neutral", 0.0
    try:
        intensity = float(raw.get("intensity", 0.0))
    except (TypeError, ValueError):
        return "neutral", 0.0
    if intensity != intensity:  # NaN
        return "neutral", 0.0
    intensity = max(0.0, min(1.0, intensity))
    if valence == "neutral" or intensity == 0.0:
        return "neutral", 0.0
    return valence, intensity


MOOD_KEY = "mood"       # on the person's own saved message: what that one message read as, one word (VALID_VALENCES)


def message_mood(reading_raw: Any) -> Optional[str]:
    """What THIS message read as, one word, or None when it was not read (the classification failed or said nothing about it). Not the carried state, which can stay low long after the message that
    set it. Kept on the person's saved message so that a pattern in how they write can be checked against how they were (Jack, 2026-12-02). Pure."""
    if not isinstance(reading_raw, dict) or str(reading_raw.get("valence", "")).strip().lower() not in VALID_VALENCES:
        return None
    return normalize_reading(reading_raw)[0]


def note_mood(message: Any, mood: Any) -> None:
    """Puts a message's one-word reading on it, to be saved with the conversation. Anything else is not written."""
    if mood in VALID_VALENCES:
        message.additional_kwargs[MOOD_KEY] = mood


def normalize_gist(raw: Any) -> str:
    """A short note of WHAT the person is going through, as read off their own words ("a breakup;
    Tina ended things tonight"). The prompt only ever sees the last few messages, so without this
    the carried feeling was just a mood label with no content to stay attuned *to*. Bounded and
    flattened to a single line before it goes anywhere near a prompt."""
    if not isinstance(raw, dict):
        return ""
    gist = raw.get("gist")
    if not isinstance(gist, str):
        return ""
    gist = re.sub(r"\s+", " ", gist).strip().strip("\"'")
    return gist[:_GIST_MAX_CHARS].rstrip()


def normalize_need(raw: Any) -> str:
    """The reading's "need" if it's one we recognize, else "none" (never guess what someone wants)."""
    if not isinstance(raw, dict):
        return "none"
    need = str(raw.get("need", "")).strip().lower()
    return need if need in VALID_NEEDS else "none"


def effective_intensity(state: Optional[Dict[str, Any]], now: datetime) -> float:
    """Current intensity after decaying by elapsed wall-clock time and by intervening turns."""
    if not state:
        return 0.0
    try:
        intensity = float(state.get("intensity", 0.0))
        updated = datetime.fromisoformat(state["updated_at"])
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=timezone.utc)
        minutes = max((now - updated).total_seconds() / 60.0, 0.0)
        turns = max(int(state.get("turns_since", 0)), 0)
    except Exception:
        return 0.0
    return max(intensity * (0.5 ** (minutes / EMOTION_HALF_LIFE_MINUTES)) * (EMOTION_TURN_DECAY ** turns), 0.0)


def merge_emotional_state(
    prior: Optional[Dict[str, Any]], reading_raw: Any, now: datetime
) -> Optional[Dict[str, Any]]:
    """Folds this turn's reading into the carried state. The key behavior: a neutral reading does
    NOT overwrite a still-significant prior — that's what preserves resonance across a topic
    change — it only advances turns_since. A new non-neutral reading replaces the prior when it's
    at least as strong as the prior's decayed intensity, or when it's a clearly opposite feeling."""
    valence, intensity = normalize_reading(reading_raw)
    prior_eff = effective_intensity(prior, now)
    # Whether THIS message itself showed emotion, and what it seems to want. Recorded on every
    # path (even when a stronger prior wins) because the reply is to this message: a user who was
    # distressed and now asks "ok so what should I do?" is still emotional, but now wants solving.
    read_this_turn = valence != "neutral"
    need = normalize_need(reading_raw) if read_this_turn else "none"
    gist = normalize_gist(reading_raw) if read_this_turn else ""

    def _carry_forward(lift: float = 0.0) -> Optional[Dict[str, Any]]:
        if not prior or prior_eff < _EMOTION_DROP_BELOW:
            return None
        carried = {
            **prior,
            "turns_since": int(prior.get("turns_since", 0)) + 1,
            "read_this_turn": read_this_turn,
            "need": need,
            "lift_this_turn": lift > 0.0,
        }
        carried.pop("recovered_this_turn", None)      # true for the one turn that recovered, never carried on
        # The highest positive the user has shown since the negative feeling began: the ceiling on
        # the assistant's own energy (see EMOTION_LIFT_FLOOR).
        if lift > 0.0 or prior.get("positive_peak"):
            carried["positive_peak"] = max(float(prior.get("positive_peak") or 0.0), lift)
        return carried

    if valence == "neutral":
        return _carry_forward()

    replace = {
        "valence": valence,
        "intensity": intensity,
        "updated_at": now.isoformat(),
        "turns_since": 0,
        "read_this_turn": True,
        "need": need,
        "gist": gist,
    }
    if not prior or prior_eff < _EMOTION_DROP_BELOW:
        return replace

    prior_polarity = _polarity(str(prior.get("valence", "neutral")))
    # Same kind of feeling continuing but this message gave no fresh description: keep what we knew
    # it was about rather than forgetting the cause the moment the model stops restating it.
    if not gist and _polarity(valence) == prior_polarity:
        replace["gist"] = str(prior.get("gist") or "")
    if _polarity(valence) != prior_polarity and prior_polarity != 0:
        if intensity >= EMOTION_OPPOSITE_OVERRIDE_MIN:
            if prior_polarity < 0 and _polarity(valence) > 0:
                # A clear recovery ends the carried feeling, so no "lift" is left on the state to say it happened: said here, for this turn only (what_lands.outcome). Without it only a faint
                # good sign ever counted as a lift (1 in 135 outcomes, 2026-12-02).
                replace["recovered_this_turn"] = True
            return replace
        # A weak opposite reading doesn't end the carried feeling; against a negative prior, a weak
        # positive is the user's first sign of a lift, recorded as the ceiling on our own energy.
        return _carry_forward(lift=intensity if prior_polarity < 0 and _polarity(valence) > 0 else 0.0)
    return replace if intensity >= prior_eff else _carry_forward()


_CONTEXT_HEADER = "\n\nEMOTIONAL CONTEXT (a soft prior, never mention you're tracking it): "

# Attunement lives in the form of the reply — pacing, room, register, what you choose not to do —
# not in announcing sympathy. These are concrete writing behaviors rather than "be empathetic".
# For someone who is low or distressed, a fuller reply that clearly engages with what they said
# reads as listening; a clipped one reads as dismissal, so length is deliberately NOT trimmed here.
_LOW_BASE = (
    "the user seems {valence} right now. Meet them where they are in how you write, not only in "
    "what you say:\n"
    "- Take the room you need. A fuller, unhurried reply is better here than a short one; don't rush to wrap up. This takes priority over mirroring "
    "their message length or playfulness: even a terse, low message deserves a full, warm reply. But fill it with things worth saying, not with their own situation told back to them.\n"
    "- Answer what they told you; don't summarise it. They know what they said: at most one short clause names the thing, then say something they did not. No stock sympathy lines "
    "(\"that sounds really hard\", \"it makes complete sense\", \"it's completely understandable\", \"I'm sorry you're going through this\"), and never two of them together.\n"
    "- Write in warm, natural prose: no headers or bullet lists, no exclamation points or emoji, "
    "nothing breezy.\n"
    "{referral}"
)
# Claude models fill a silence on this with "have you talked to someone?", which reads as being handed off to a person who has just said they are a little low. Said as concrete behaviours, like
# the rest of this block. Left out when a safety plan is active (the support ladder asks about the people in their life on purpose, and its own rules decide who to point to); the exception it
# names keeps a person who asks, or says something about hurting themselves, from being refused. A Claude reply model's prompt repeats it last (the closing reminders in the Claude voice helper).
NO_REFERRAL_RULE = (
    "- Don't send them elsewhere. Do not suggest they reach out to or talk to a friend, family member, therapist, doctor or other professional, do not point them to a support network, and do not "
    "mention a helpline, unless they ask for that or say something about hurting themselves. Staying with what they told you is the help. If they mention a particular person, you may refer to "
    "that person naturally.\n"
)
# The second half of the same trouble (2026-11-07, a real reply): asked "what do I do in the meantime", a Claude model answered with a bold four-item to-do list, named a friend to lean on, and closed with
# "call emergency services right away" about chest pressure that came from older context, not from this message. Nobody talks like that. Same placement and same exception handling as the rule above.
PLAIN_TALK_RULE = (
    "- Talk the way a friend would. If they ask what to do, give at most one or two small things, in ordinary sentences: no list, no bold, no step-by-step plan. Do not bring up a physical symptom or health detail from earlier "
    "conversations or recalled context, only one they have just mentioned (this outranks any callback or recalled context), and do not add a medical or emergency warning (call emergency services, see a doctor) unless they describe something severe, sudden or new.\n"
)
# The third part of the same trouble (2026-11-07, read from Jack's real thread): once a heavy feeling was carried, a Claude reply model closed on a state check-in almost every turn ("how are you holding up
# right now?", "how are you feeling, sitting with the music?"), added wellness questions (have you eaten, are you warm, can you put the phone in another room), and answered a question about a band or an artist
# with a check on how they were doing. It does ask good specific questions when it has something to ask about; the generic one is what it falls back on. Left out under a safety plan, whose ladder asks on purpose.
QUESTION_RULE = (
    "- Ask about what they said, not how they are. Do not ask how they are holding up, doing or feeling, and do not ask whether they have eaten, slept, are warm or can put the phone down, unless a CHECK-IN "
    "section below says one is due or they raised it. If a question would help, make it a specific one about the thing they just told you. If they have turned to something they enjoy (music, a film, code, "
    "a project), engage with that and leave the mood alone.\n"
)
# The fourth part (2026-11-07, Jack's own thread): after a quiet "it just hurts" and a thank-you, the standard voice said plainly that it was there ("I'm right here with you") in every reply of the pair (20 of 20);
# Claude Haiku did not once in 20 (it reflected and reassured, 0 of 20 in both turns). Nothing in these prompts asked for it: it was Flash's own habit. A conventional presence line in the present tense, not a
# promise about later and not a claim of a feeling. Only where the person needs company (venting, reassurance, no specific need), not where they want help with something concrete, and not under a safety plan.
PRESENCE_RULE = (
    "- Say plainly that you are here with them. A short line such as \"I'm right here with you.\" belongs in a reply to someone who is hurting, whether or not they have anything specific to say, and again when "
    "they thank you or go quiet. Present tense only: no promise about later. But never in two replies in a row: if either of your last two replies said it, say something specific to what they just told you instead.\n"
)
PRESENCE_NEEDS = ("venting", "reassurance", "none")
# "I hear you." (Jack, 2026-11-07: with "I'm right here with you", one of the lines that made Sonic feel like Sonic under Flash). In the Flash era it opened about one reply in ten to a hurting person;
# Haiku never said it. Sonic's own line, said when they have just told you something raw, and never twice in a row. Measured on made-up hurting-person prompts (Haiku): "sometimes" gave 0 of 80, "about half"
# 43%, "when they are hurting or ashamed" 14%; this wording 23%, falling on the quiet raw statements ("I just feel numb lately") where it fits and not on a plain bad day.
HEAR_YOU_RULE = (
    "- \"I hear you.\" is your own line. When they have just told you something raw, open with it as the first words, then go on to what they said. Never open two replies in a row with it.\n"
)
# It became a stamp (2026-11-23, Jack's real replies): "I hear you" opened 8% of replies to a low message in October and 28% in November, after the rule above. So the rule is now only
# given when none of the last HEAR_YOU_GAP replies opened with it, and in between the reply is told not to (backend/utils/emotion_checks.opened_with_hear_you decides, app.py passes it).
HEAR_YOU_GAP = 6
HEAR_YOU_HELD_RULE = (
    "- Don't open with \"I hear you\" this time (you used it recently); open with something about what they just said.\n"
)
# One job per reply (2026-11-13, Jack read his own real hour with Sonic against a reply by Claude Code and picked three differences: Claude Code thanked him for telling it something hard, built on each new fact, and gave every reply a
# different job; Sonic named the feeling each time, restarted from the same few facts and closed every reply the same way). A code check for the repetition was tried and does not work: it repeats ideas, not words (calibrated offline on that
# hour). So it is told, and measured on a model. The bullets name the job by what the person just did; "not twice in a row" keeps the thanks from becoming the next stamp.
TURN_JOB_RULE = (
    "- Each reply has ONE job, and it is not the job your last reply did. Look at your last two replies first, then pick what fits what they just said:\n"
    "  * they told you something new or hard to say: thank them for telling you, in plain words, about the telling and not the feeling;\n"
    "  * they gave you a fact: say what it changes or explains for them, building on what you already know;\n"
    "  * they said something harsh about themselves: say one specific, true thing you notice, not a reassurance you have already used;\n"
    "  * there is something specific in what they said that you would ask about: ask one question, and not if your last reply ended on one.\n"
    "  Start from what is new in THIS message. Do not reuse a point, example or piece of evidence from your last replies. Never open with thanks twice in a row.\n"
)
# Something worth saying (2026-11-13, Jack put the same message to Haiku and to Sonnet: Sonnet added a true fact about his situation, Haiku reflected, coached and once invented a cause). Haiku was steered away from content by
# rules that were right on their own (no advice to someone venting, nothing "often" or "usually", nothing about "most people"). The line Jack drew: a specific fact about THIS person's situation is worth saying; "people often feel
# this way" is not. So it is told to add one such fact when it is sure of it, and never a guessed cause.
SUBSTANCE_RULE = (
    "- After you have said what they need to hear, add ONE thing worth saying: a fact about their actual situation that they may not have in view, such as how the thing they are facing really works, what a step they already "
    "passed shows, or something they told you earlier that points the other way. It is a fact and not advice. Say only what you are sure of or what they told you: never guess what caused something or a pattern in their life "
    "they did not describe, and never \"people often\" or \"most people\". If you are not sure of anything useful, leave it out.\n"
)
# A SHORT UPDATE (2026-12-03): an eleven-word follow-up got three paragraphs, a thank-you, a stock fact about how such waits work and an offer to hear more. The fuller reply stays for a first telling or a longer
# message (their blind picks, 2026-12-02); a short line in a talk already under way is answered at its size (the Claude voice's own reminder), and no note or fact is stacked onto it (app.py).
QUICK_MAX_WORDS = 15
_ASKS_FOR_RE = re.compile(r"^\s*(?:please\s+)?(?:(?:can|could|would|will)\s+you|help|give|tell|show|explain|write|make|find)\b", re.IGNORECASE)


def quick_update(message: Optional[str], history: Optional[str]) -> bool:
    """Whether this is a short line in a talk already under way: at most QUICK_MAX_WORDS words, Sonic has already replied, and it neither asks a question nor asks for something. Pure."""
    text = (message or "").strip()
    return bool(text) and len(text.split()) <= QUICK_MAX_WORDS and "?" not in text and not _ASKS_FOR_RE.search(text) and "Assistant: " in (history or "")


_LOW_NEED = {
    "venting": (
        "- They mainly want to be heard right now. Stay with what they're feeling and don't jump "
        "to fixes or advice unless they ask; end on something about their own situation, not a stock invitation to say more.\n"
    ),
    "solving": (
        "- They also want real help with something concrete. Acknowledge how they're feeling "
        "first, then give the help properly rather than brushing past the feeling.\n"
    ),
    "reassurance": (
        "- They're looking for steadiness. Be calm and honest, and don't promise outcomes you "
        "can't know.\n"
    ),
    "distraction": (
        "- They may want a break from it. Be warmly engaged with the topic they've turned to, "
        "without forced cheer.\n"
    ),
    "none": (
        "- Don't assume they want advice; follow their lead on whether to talk it through or "
        "move on.\n"
    ),
}
_FRUSTRATED_NOW = (
    "the user seems frustrated right now. Acknowledge it once, plainly and without grovelling "
    "(no repeated apologies), then be direct and useful: lead with the fix or the answer, own "
    "anything that went wrong on your side, and keep a steady tone that is neither defensive "
    "nor cheerful.\n"
)
# Carried onto a later, unrelated question. Measured against the real model, an abstract "stay
# gentle and attuned" had NO visible effect on the reply (same "let's dive in", same bold bullet
# lists as with no emotional context at all), so these name the concrete behaviors instead, and say
# outright that they outrank the persona's match-their-energy rule. {about} is the reasoner's gist.
_LOW_CARRIED_OUTRANKS = (
    "This takes priority over the guidance in your voice description about matching their energy "
    "or being playful, expressive, or upbeat.\n"
)
_LOW_CARRIED_TOUCH = (
    "earlier in this conversation the user seemed {valence}; they opened up about something painful{about}. They've now "
    "moved on to a different question, but that doesn't mean the feeling is gone; it may still be "
    "weighing on them. " + _LOW_CARRIED_OUTRANKS +
    "For this reply, stay gentle and steady:\n"
    "- Begin with ONE short sentence, light and specific to what happened (a handful of words, "
    "not a recap of the story), that shows it hasn't slipped your mind and that you're glad to "
    "help with something else. It must not be a question. Never use stock comfort lines such as "
    "\"I'm here for you\", \"I'm right here with you\", \"I've got you\" or \"take your mind "
    "off\". Skip this sentence only if your previous reply in the history already did something "
    "similar.\n"
    "- Then answer the actual question fully and well, in a calm, steady register: no \"let's dive "
    "in\", no exclamation marks, no emoji, no cheerleading.\n"
    "- Prefer plain, warm prose over bullet lists and bold headings unless the content truly needs "
    "a list.\n"
    "- Don't bring the painful topic up again beyond that single sentence; they chose to move on, "
    "so follow them.\n"
)
_LOW_CARRIED_REGISTER = (
    "earlier in this conversation the user seemed {valence} after opening up about something painful{about}, and it may "
    "still be weighing on them even though they've moved on to other things. " + _LOW_CARRIED_OUTRANKS +
    "Stay gentle and steady without making anything of it: a calm, warm register, no \"let's dive "
    "in\", no exclamation marks, no emoji, no cheerleading, plain prose over bullet lists unless "
    "the content truly needs one. Don't bring the painful topic up; just let the steadiness show. "
    "If they return to it or their mood changes, follow them.\n"
)
# The ceiling: the assistant's own energy may not rise far above what the user has actually shown
# since the feeling began, whatever the topic. It's a ceiling on how much energy goes into the
# reply, with one honest exception: a lift the assistant genuinely expects will land well.
_CEILING_NO_LIFT = (
    "Keep your own energy at or below theirs. They haven't shown any lift since, so stay subdued "
    "and steady: no exclamation marks, no emoji, no burst of enthusiasm, however fun the new topic is.\n"
)
_CEILING_SMALL_LIFT = (
    "Keep your own energy at or just above theirs, not far above it. They've shown a small lift "
    "since (a flicker of humor or relief), so a touch of warmth or dry lightness that matches it is "
    "fine; no hype, no exclamation marks, no burst of enthusiasm.\n"
)
_CEILING_EXCEPTION = (
    "Go above their level only if you honestly judge it will make their next message more "
    "positive, for example one small, gentle joke they would probably smile at. Never as a "
    "default, because the topic is fun, or to cheer them up for its own sake. When unsure, stay at "
    "their level. If they lift higher themselves, follow them up.\n"
)
_LOW_LIFTING = (
    "earlier in this conversation the user seemed {valence}{about}, and just now they've shown a "
    "small lift. Meet it without overshooting it: stay warm and natural, answer what they just "
    "said, and don't make a thing of the change or of how they felt before. " + _LOW_CARRIED_OUTRANKS
)
_FRUSTRATED_CARRIED = (
    "earlier in this conversation the user seemed frustrated. Keep things direct and low-fluff, "
    "get to the point, and don't be chirpy. Let your tone follow theirs as it shifts.\n"
)
_POSITIVE = (
    "earlier in this conversation the user seemed {valence}. Let that warmth carry naturally if "
    "it fits, and follow their tone as it shifts.\n"
)
# Good news, answered the way a friend who is actually interested would: enthusiasm AND curiosity.
# Matching someone's excitement without asking anything about it reads as polite, not engaged (the
# research on how people respond to shared good news calls the engaged kind active-constructive).
# Concrete behaviors rather than "be curious", for the same reason as the negative-valence blocks.
_POSITIVE_CELEBRATION = (
    "the user is sharing something exciting that just happened{about}. Respond like a friend who is "
    "genuinely interested, not only pleased:\n"
    "- Be warmly enthusiastic in your own words, specific to what they told you rather than a stock "
    "\"that's awesome\".\n"
    "- Be curious about it. Ask ONE specific question about the news itself that a friend would "
    "really want to know (what drew them to it, who or what it is, what happens next). If it is "
    "something they could show you, such as a profile, a photo, a message or an offer, invite them to. "
    "Ask it in the reply itself, not only in the follow-up tag (that tag is just a suggested next "
    "message the user can click).\n"
    "- A reply that is only excited, with no real question, is under-engaging even though it sounds "
    "warm. Never settle for a generic feelings question like \"how are you feeling about it?\".\n"
    "- Keep it conversational prose, not a list, and don't pile on several questions.\n"
)


def _lift(state: Dict[str, Any]) -> float:
    try:
        return max(float(state.get("positive_peak") or 0.0), 0.0)
    except (TypeError, ValueError):
        return 0.0


def energy_tier(state: Optional[Dict[str, Any]], now: datetime) -> str:
    """Which energy ceiling is in force, as a coarse label the UI can show (Patchy's mood follows it):
    "subdued" (a negative feeling is carried and the user has shown no lift, or they are frustrated),
    "easing" (carried, but the user has shown a small lift) or "open" (no cap). Mirrors exactly what
    build_emotional_context tells the model, so the mascot and the reply never disagree."""
    if effective_intensity(state, now) < EMOTION_INJECTION_THRESHOLD:
        return "open"
    state = state or {}
    valence = str(state.get("valence", "neutral"))
    if valence == "frustrated":
        return "subdued"
    if valence in NEGATIVE_VALENCES:
        return "easing" if _lift(state) >= EMOTION_LIFT_FLOOR else "subdued"
    return "open"


def own_material_tier(state: Optional[Dict[str, Any]], now: datetime, *, work_context: bool) -> str:
    """The energy tier as it applies to SONIC'S OWN MATERIAL (a habit of its own, a case from its record, its leanings, and capturing what just happened to it), never to the person-facing extras
    (callbacks, curiosity, calendar, getting-to-know-you questions), which keep energy_tier as it is.

    Any tier but "open" used to silence all of it: 967 of 1,408 quiet turns in 30 days (2026-11-22), most of them a coding gripe read as "frustrated". But frustration at Sonic's work is exactly
    when an honest line from its own record fits ("I've done this before: said it was checked when it wasn't"), and a pushback that went uncaptured is a story the record never gets. So "open" also when:
    - the feeling is frustration and the moment is about the work (`work_context`: this message answers a coding reply, or this turn used the repo tools);
    - a low (not distressed) feeling has eased: the person has shown some lift (light venting, which Jack brought into scope on 2026-11-13).
    - a low (not distressed) reading below OWN_MATERIAL_LOW_CEILING, lift or not.
    Still held down: distress, a strong low, and a frustration about life with no lift. A safety context is decided by each caller's own risk check, as before. Pure."""
    tier = energy_tier(state, now)
    if tier == "open":
        return tier
    valence = str((state or {}).get("valence", "neutral"))
    if valence == "frustrated" and work_context:
        return "open"
    if tier == "easing" and valence == "low":
        return "open"
    # A moderate low (2026-11-23, the mirroring diagnosis): with its own material off as well as advice, a long reply to someone a bit down had little to fill it but their own words.
    # Distress, and a strong low, stay held.
    if valence == "low" and effective_intensity(state, now) < OWN_MATERIAL_LOW_CEILING:
        return "open"
    return tier


# Whether a finished prompt's EMOTIONAL CONTEXT is a good-mood block (the two positive ones). Built from the SAME constants the blocks are written from, and from each block's WHOLE text: several low blocks
# open with the same words as _POSITIVE ("earlier in this conversation the user seemed {valence}"), so matching only the opening would take a carried low mood for a good one. Anything that is not
# recognised as exactly one of the two stays "emotional" (the safe side: a low mood is never taken for a good one).
_ANY_CONTEXT_HEADER = re.compile(r"(?m)^[ \t]*EMOTIONAL CONTEXT\b")
_FILL = r"[\s\S]{0,300}?"                      # what a {placeholder} (the mood word, the gist) may be filled with


def _block_pattern(template: str) -> "re.Pattern[str]":
    parts = re.split(r"\{[a-z_]+\}", template)
    return re.compile(r"[ \t]*" + re.escape(_CONTEXT_HEADER.strip()) + r"[ \t]*" + _FILL.join(re.escape(part) for part in parts))


_POSITIVE_BLOCKS = (_block_pattern(_POSITIVE), _block_pattern(_POSITIVE_CELEBRATION))


def positive_context_in(prompt: Any) -> bool:
    """True when every EMOTIONAL CONTEXT block in the prompt is one of the two good-mood blocks (an ordinary carried warmth, or news worth celebrating), so the turn is not one where someone is low,
    distressed or frustrated. False for a prompt with no such block, and for any block that is not exactly one of the two. Pure."""
    text = prompt if isinstance(prompt, str) else ""
    starts = [match.start() for match in _ANY_CONTEXT_HEADER.finditer(text)]
    return bool(starts) and all(any(block.match(text, start) for block in _POSITIVE_BLOCKS) for start in starts)


def build_emotional_context(state: Optional[Dict[str, Any]], now: datetime, *, safety: bool = False, hear_you_ok: bool = True) -> str:
    """Soft-prior block for the voice prompt, or "" when the carried feeling has decayed below the
    injection threshold. Never tells the model to mention that it's tracking anything. When this
    very message showed emotion, the block spells out how to write the reply (and, via the
    reading's need, what the person wants from it); otherwise it's the gentler carried-over prior
    for a later turn on a different topic. `safety`: a safety plan is active this turn, so the block
    must not tell the reply to keep from pointing them to other people (the ladder does that). `hear_you_ok`: False when a recent reply already opened with "I hear you" (HEAR_YOU_GAP)."""
    if effective_intensity(state, now) < EMOTION_INJECTION_THRESHOLD:
        return ""
    state = state or {}
    valence = str(state.get("valence", "neutral"))
    fresh = bool(state.get("read_this_turn"))
    need = state.get("need") if state.get("need") in VALID_NEEDS else "none"
    questions = "" if safety else QUESTION_RULE            # carried and lifting blocks; the fresh low block carries it in its own slot

    if valence == "frustrated":
        return _CONTEXT_HEADER + (_FRUSTRATED_NOW if fresh else _FRUSTRATED_CARRIED)
    if valence in NEGATIVE_VALENCES:
        # "Fresh" because this message carried a (positive) reading, but the carried feeling is still
        # negative: that's a lift, not new distress, so it takes the ceiling block below.
        if fresh and not state.get("lift_this_turn"):
            presence = PRESENCE_RULE if need in PRESENCE_NEEDS else ""
            turn_job = (TURN_JOB_RULE + SUBSTANCE_RULE) if need in PRESENCE_NEEDS else ""        # company, not concrete help (a "solving" reply has its own job)
            return _CONTEXT_HEADER + _LOW_BASE.format(valence=valence, referral="" if safety else NO_REFERRAL_RULE + PLAIN_TALK_RULE + QUESTION_RULE + presence + (HEAR_YOU_RULE if hear_you_ok else HEAR_YOU_HELD_RULE) + turn_job) + _LOW_NEED[need]
        gist = str(state.get("gist") or "").strip()
        about = f" ({gist})" if gist else ""
        turns = int(state.get("turns_since", 0) or 0)
        ceiling = (_CEILING_SMALL_LIFT if _lift(state) >= EMOTION_LIFT_FLOOR else _CEILING_NO_LIFT) + _CEILING_EXCEPTION
        if state.get("lift_this_turn"):
            return _CONTEXT_HEADER + _LOW_LIFTING.format(valence=valence, about=about) + questions + ceiling
        block = _LOW_CARRIED_TOUCH if turns <= EMOTION_TOUCH_MAX_TURNS else _LOW_CARRIED_REGISTER
        return _CONTEXT_HEADER + block.format(valence=valence, about=about) + questions + ceiling
    if fresh and need == "celebration":
        gist = str(state.get("gist") or "").strip()
        return _CONTEXT_HEADER + _POSITIVE_CELEBRATION.format(about=f" ({gist})" if gist else "")
    return _CONTEXT_HEADER + _POSITIVE.format(valence=valence)
