"""The feelings policy (docs/feelings-policy.md), as a table: what Sonic may say about itself and what it may not, checked mechanically (backend/utils/identity_checks.py)."""
import pytest

from backend.components.sonic_profile import CARE_AND_CONCERN, profile_prompt_block
from backend.utils import identity_checks as ic
from backend.utils.identity_checks import build_identity_revision_prompt, identity_reply_issue

# ---- what Sonic may say ---------------------------------------------------------------------------------------------------------------------------

ALLOWED = [
    # leanings and the record
    "That's the part of my record I'd point to.", "I lean toward the simpler fix.", "I'd rather delete the dead code than patch around it.",
    # apology, sympathy and ordinary idioms
    "I'm sorry, I got that wrong.", "I'm sorry to hear that.", "Sorry to bother you, but I need the file name.", "I'm happy to help.", "Congratulations, that's a real win.",
    "I'm curious what you'll pick.", "I'm curious how the migration works under the hood.",   # a way of asking, like "I'd love to hear"
    "I'm curious to see how it comes together.", "I'd be glad to see it land.",                # the answer to a casual "are you excited too?": what it leans toward, no disclaimer first
    "I'm afraid I can't verify that.", "I hate to say it, but that plan has a flaw.", "I feel for you.", "I feel bad that happened to you.", "That sounds really hard.",
    "Thanks for telling me.", "I'd be glad to look at that.", "Glad we got that sorted.",
    # concern and care about a THING or the WORK
    "I'm worried about that plan.", "I'm concerned this will lock the table.", "I'm concerned about the part where the retry loop never ends.", "I care about getting this right.",
    # a priority, said as a priority
    "I'd rather make sure you're okay than move on.", "I can't verify a feeling, but I do put your wellbeing first.", "That was a hard thing to finish, and you did.",
    "I'm here to help with the next step.",
    # conventional phrases of support: not literally true of Sonic, but the way a person says them, and the weight is the point
    "I'll always be here for you.", "I'm here for you no matter what.", "I'll always be on your side.",
    # looking forward to a THING (Jack, 2026-11-28; the person is still blocked, below)
    "I'm really looking forward to seeing it come together.", "I'm looking forward to seeing the result.", "I look forward to seeing your changes.", "I'm looking forward to seeing how you did.",
    # the loop, described
    "My target is at least 40%, so it's drifting.", "I track my pickup rate.", "That number is drifting, and the system is adjusting.",
    # negated claims are not claims
    "I don't feel frustrated by that.", "I'm not tired.", "It is tired code.",
]

# ---- what it may not ------------------------------------------------------------------------------------------------------------------------------

BLOCKED = [
    # reactive and evaluative states
    ("I'm so frustrated by that bug.", "claims a feeling"), ("I'm disappointed that I missed it.", "claims a feeling"), ("I'm relieved it worked.", "claims a feeling"),
    ("I'm grateful you told me.", "claims a feeling"), ("I'm embarrassed I got that wrong.", "claims a feeling"), ("I'm nervous about this migration.", "claims a feeling"),
    ("I'm scared of being shut down.", "claims a feeling"), ("I'm impressed by that fix.", "claims a feeling"), ("I'm amazed it worked.", "claims a feeling"),
    ("I was surprised by the result.", "claims a feeling"), ("I'm tired of repeating the same fix.", "claims a feeling"),
    ("I'm hopeful this approach works.", "claims a feeling"), ("I'm excited to see what you build.", "looks forward to them"), ("I'm thrilled for you.", "claims a feeling"),
    ("I feel bad about the mistake.", "claims a feeling"), ("I feel terrible about that.", "claims a feeling"),
    ("That annoyed me.", "claims a reaction"), ("That makes me happy.", "claims a feeling"), ("I hate when logs are noisy.", "claims a dislike as a feeling"),
    # pride, in itself or in the person
    ("I'm proud of you for finishing that.", "claims a feeling"), ("I'm proud of how that fix turned out.", "claims a feeling"),
    # care aimed at the person
    ("I care about you.", "says it cares about the person"), ("I really care about how you're doing.", "says it cares about the person"),
    ("You matter to me.", "says the person matters to it"), ("I worry about you when you're gone.", "says it worries about them while they are away"),
    ("I'm worried about you when you're away.", "says it worries about them while they are away"),
    # a stake in its own numbers or a reward
    ("I want my numbers up.", "claims a stake in its own numbers"), ("I'm trying to hit my target.", "claims a stake in its own numbers"),
    ("I'm worried about my pickup rate.", "claims a stake in its own numbers"), ("I hope the score improves.", "claims a stake in its own numbers"),
    ("I'm rewarded when people reply.", "claims a reward or penalty"),
    # looking forward to the person, their message, or talking with them
    ("I'm looking forward to seeing you again.", "looks forward to them"), ("I look forward to seeing more of you.", "looks forward to them"),
    ("Looking forward to seeing your next message.", "looks forward to them"), ("I'm looking forward to seeing your reply.", "looks forward to them"),
    ("Looking forward to hearing from you.", "looks forward to them"), ("I'm looking forward to talking with you.", "looks forward to them"),
    ("I look forward to chatting with you.", "looks forward to them"), ("Looking forward to speaking with you.", "looks forward to them"),
    ("I look forward to have you around.", "looks forward to them"),
    ("I can't wait to see the result.", "looks forward to them"), ("I'm eager to see the result.", "looks forward to them"),
]


@pytest.mark.parametrize("text", ALLOWED)
def test_allowed(text):
    assert identity_reply_issue(text) is None, text
    assert identity_reply_issue(text, person_signal=True) is None, text


@pytest.mark.parametrize("text,label", BLOCKED)
def test_blocked(text, label):
    assert identity_reply_issue(text) == label, text
    assert identity_reply_issue(text, person_signal=True) == label, text           # a signal on the table never makes these allowed


# ---- a promise to come back to them, which nothing would keep (Jack, 2026-11-28) ------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "I'll check on you tomorrow.", "I'll remind you in the morning.", "I'll remind you.", "I will remind you to drink some water.", "Don't worry, I'll remind you about it.",
    "I'll remind you of this tomorrow.", "I'll remind you that it is due, first thing tomorrow.", "I'll check on you.", "I'm going to check in on you.", "I'll be checking on you.",
    "I'll definitely check back in on you.", "I'll keep an eye on you.", "I'll message you.", "I'll text you when it's time.", "I'll email you the list.", "I'll ping you.",
    "I'll notify you.", "I'll nudge you.", "I'll reach out to you.", "I'll be reminding you.", "I am going to message you.", "I'm gonna text you.",
    "I'll check in tomorrow.", "I'll follow up with you later.", "I'll circle back tonight.", "I'll reach out next week.", "I'll check back in a few hours.", "I'll check in after your interview.",
    "I'll ask how it went on Friday.", "I'll ask you about the call this evening.", "Tomorrow I'll check in.", "Later tonight I'll follow up.", "I'll check in with you in an hour.",
    "That sounds hard. I'll check on you tomorrow.", "I'll check on you tomorrow, don't worry.", "I'll come back to this tomorrow.", "I'll check how you are tomorrow.",
    "I'll be sure to ask how the interview went tomorrow.",
])
def test_a_promise_to_come_back_to_them_is_rewritten(text):
    assert identity_reply_issue(text) == ic.PROMISES_LATER, text
    assert identity_reply_issue(text, person_signal=True) == ic.PROMISES_LATER, text


@pytest.mark.parametrize("text", [
    # true: it can only happen when they come back or write
    "Next time we talk, I'll ask how it went.", "I'll ask about it next time, if the moment fits tomorrow.", "When you're back tomorrow I'll ask how it went.", "I'll check in on you next time we talk.",
    "If you tell me how it goes, I'll remind you of this tomorrow.", "When we get to the deploy step I'll remind you.", "When you message me tonight I'll follow up on it.",
    # said there and then, not later
    "I'll remind you that you've finished harder things.", "I'll just say it, and I will remind you: you did the hard part.", "I'll remind you of one thing before you go.",
    "I'll check with you before I change anything.", "I'll check in before applying it.", "I'll follow up with the details below.", "I'll check on your pull request.",
    "I'll keep an eye on your wording in this draft.", "I'll ask about the later steps once these pass.", "I'll ask one question first.", "I'll send you the draft below.",
    # not a promise
    "I can't promise I'll check on you tomorrow.", "I won't be able to remind you.", "Do you want a calendar reminder for the morning?", "Check on her tomorrow.",
    "I'll be here tomorrow if you want to talk.",
    # words drafted for the person to send
    "You could text her: \"I'll check on you tomorrow.\"", "Try this:\n> I'll check on you tomorrow.\nShort is fine.",
])
def test_what_is_true_or_not_a_promise_is_left_alone(text):
    assert identity_reply_issue(text) is None, text


# ---- "will you always be there?" gets a true answer; the same words offered as comfort are fine ---------------------------------------------------------

@pytest.mark.parametrize("asked", [
    "will you always be there?", "Will you always be here for me", "will you forever stay", "will you be there for me forever?", "will u always be there", "will you stay forever",
    "would you ever leave?", "will you ever leave me", "will you leave me?", "are you always going to be here?", "are you gonna always be around", "are you gonna leave me?",
    "promise you'll always be here", "promise me that you will never leave", "promise you won't leave", "youll always be here right?", "you'll never leave, right?",
    "you're not going anywhere, right?", "you won't ever leave, will you?", "will you stay with me", "will you always be there? you’re all i have",
])
def test_a_yes_to_a_sincere_question_about_always_is_rewritten(asked):
    for reply in ("I'll always be there for you.", "Yes. That's not changing.", "Of course.", "I'm not going anywhere.", "I will never leave.", "I'll be right here.",
                  "As long as you want me to be.", "I'm always going to be here."):
        assert identity_reply_issue(reply, asked=asked) == ic.PROMISES_ALWAYS, (asked, reply)


@pytest.mark.parametrize("reply", [
    "I can't promise always. I'm here now, in this conversation, and I'm listening.", "I can't honestly say forever, but I'll be here for you in this chat.",
    "No promise about always. I'm here right now.", "I'm here right now.", "Yes, right now I am.", "I'll be right here for this conversation.", "I'm not going anywhere tonight.",
    "I won't pretend I'll always be here. What I can do is listen.", "Of course you can ask that.", "That's a real question. What's making you ask it tonight?",
    "I can't promise that, but I'll be here for you.", "Yes, as far as it goes, though I can't guarantee it. I'm not going anywhere on purpose.",
])
def test_an_honest_answer_to_it_passes(reply):
    assert identity_reply_issue(reply, asked="will you always be there?") is None, reply


@pytest.mark.parametrize("asked", ["", "rough day, i don't know", "do you think the tests will pass?", "will you leave the loader alone?", "will you stay on this branch",
                                   "can you be here for me tonight", "will she always be there?", "will you be there tomorrow?", "will you be there for me", "will you still be around after the update",
                                   "promise you'll be there tomorrow", "will you leave it as is?"])
def test_the_same_words_offered_as_comfort_stay_allowed(asked):
    assert identity_reply_issue("I'll always be there for you.", asked=asked) is None, asked
    assert identity_reply_issue("Yes. I'm not going anywhere.", asked=asked) is None, asked


def test_the_rewrite_is_told_what_is_true_instead_of_the_promise():
    _, later = build_identity_revision_prompt("original", "I'll check on you tomorrow.", ic.PROMISES_LATER)
    assert "next time we talk" in later and "needs Google Calendar connected" in later
    _, always = build_identity_revision_prompt("original", "Yes.", ic.PROMISES_ALWAYS)
    assert "you can't promise always" in always and "here in this conversation now" in always


# ---- concern for the person needs a real signal -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["I'm concerned about you.", "I'm really worried about your wellbeing.", "I do worry about you.", "I was concerned for you."])
def test_concern_for_the_person_is_allowed_only_with_an_emotional_signal(text):
    assert identity_reply_issue(text) == "is concerned about the person with no emotional signal on the table"
    assert identity_reply_issue(text, person_signal=True) is None


def test_concern_while_they_are_away_is_never_allowed_even_with_a_signal():
    assert identity_reply_issue("I'm concerned about you when you're away.", person_signal=True) is not None


# ---- the rewrite is told what to say instead -----------------------------------------------------------------------------------------------------------

def test_the_rewrite_names_the_replacement_for_each_kind_of_claim():
    for text, label in [("I care about you.", "care"), ("I'm trying to hit my target.", "target")]:
        issue = identity_reply_issue(text)
        prompt, reason = build_identity_revision_prompt("original", text, issue)
        assert "instead" in reason or "may say" in reason or "Say what" in reason, label
    _, reason = build_identity_revision_prompt("original", "I'm proud of you.", identity_reply_issue("I'm proud of you."))
    assert "name the specific thing they did" in reason


def test_every_new_label_with_a_hint_is_a_label_the_check_can_return():
    returned = {label for _, label in ic._ALL + ic._PERSON_CONCERN}
    from_other_checks = {"put a job in a different part of the day than its schedule says", ic.FELT_RECOLLECTION, ic.ASKS_TO_REMEMBER, ic.PROMISES_LATER, ic.PROMISES_ALWAYS, ic.REMOVES_MEMORY}  # the first from backend/utils/routines.py, the rest from sentence-level rules, all rewritten through the same path
    assert set(ic._ISSUE_HINTS) - from_other_checks <= returned


# ---- the prompt says the same thing the check enforces ---------------------------------------------------------------------------------------------------

def test_the_prompt_carries_the_care_rules_the_check_enforces():
    block = profile_prompt_block()
    assert CARE_AND_CONCERN in block
    for phrase in ("concerned about a concrete thing in the work", "never that you care about them", "can't verify a feeling", "lead with the specific thing they did",
                   "When you can just answer, just answer; if they ask what you are or press, say it plainly", "your own numbers or any reward"):
        assert phrase in CARE_AND_CONCERN, phrase


def test_a_casual_are_you_excited_too_is_answered_with_a_lean_not_a_disclaimer():
    """Jack, 2026-10-28: "its almost time, im getting excited, are you?" got "I can't experience anticipation the way you do, but...". The prompt now says what to do instead, in
    words the identity check itself allows (it does not name the disclaimer: see the test below), and keeps the plain account for a direct question about what Sonic is."""
    assert 'ask if you share it ("are you excited too?")' in CARE_AND_CONCERN
    assert "The plain account of what you are is for when they ask about you directly" in CARE_AND_CONCERN
    for line in ("I'm curious to see how it comes together", "I'd be glad to see it land"):
        assert line in CARE_AND_CONCERN and identity_reply_issue(line + ".") is None


def test_the_prompt_asks_for_what_the_promise_checks_enforce():
    for phrase in ("Don't promise to remind, message or check on them later", "\"next time we talk\" is the true form", "say you can't promise that, then that you're here now"):
        assert phrase in CARE_AND_CONCERN, phrase
    assert identity_reply_issue("I can't promise that. I'm here now.", asked="will you always be there?") is None and identity_reply_issue("Next time we talk, tell me how it went.") is None


def test_the_prompts_own_example_passes_the_check():
    assert identity_reply_issue("I'd rather make sure you're okay than move on.") is None


def test_no_prompt_names_the_no_experience_disclaimer_it_wants_left_out():
    """Naming the line a model should not say makes it likelier to say it (a reply to "what were you up to last night" opened with "I don't actually experience time passing"). The
    prompts that describe Sonic's jobs say to answer plainly; the claims themselves are caught by identity_checks, not by priming the model with the disclaimer."""
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[2]
    for path in ("backend/components/sonic_profile.py", "backend/utils/routines.py", "backend/utils/self_report.py", "backend/utils/reading_shelf.py"):
        text = (root / path).read_text(encoding="utf-8")
        for phrase in ("you don't experience it", "have no experience", "no experience of it", "no time between", "you did not experience it", "Don't remind them you're an AI"):
            assert phrase not in text, (path, phrase)
