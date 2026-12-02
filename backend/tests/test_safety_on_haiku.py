"""The one case Claude Haiku writes a safety reply (backend/utils/reply_tier.py safety_on_haiku): off unless switched on, the lowest level only, a signed-in Haiku choice only. No model."""
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from backend.utils import reply_stamp, reply_tier as rt, safety_utils as su, self_counters

NOW = datetime.now(timezone.utc)
ROOT = Path(__file__).resolve().parents[2]
APP = (ROOT / "app.py").read_text(encoding="utf-8")


def asked(choice="haiku", level=su.RISK_ELEVATED, episode=su.RISK_ELEVATED, ready=True, guest=False, state=None):
    state = state if state is not None else ({"level": episode} if episode else None)
    return rt.safety_on_haiku(choice, level, state, haiku_ready=ready, guest=guest)


@pytest.mark.parametrize("value", [None, "", "off", "0", "false", "no", "haiku"])
def test_it_is_off_unless_the_server_switches_it_on(monkeypatch, value):
    if value is None:
        monkeypatch.delenv(rt.SAFETY_SWITCH, raising=False)
    else:
        monkeypatch.setenv(rt.SAFETY_SWITCH, value)
    assert asked() is False


@pytest.mark.parametrize("value", ["on", "1", "true", " ON ", "yes"])
def test_switched_on_it_covers_a_signed_in_haiku_choice_at_the_lowest_level(monkeypatch, value):
    monkeypatch.setenv(rt.SAFETY_SWITCH, value)
    assert rt.SAFETY_SWITCH == "REPLY_SAFETY_HAIKU" and asked() is True


def test_switched_on_everything_else_stays_on_the_standard_voice(monkeypatch):
    monkeypatch.setenv(rt.SAFETY_SWITCH, "on")
    for choice in (None, "gemini", "gpt", "lite", "auto"):
        assert asked(choice=choice) is False, choice
    for level in (su.RISK_NONE, su.RISK_ACUTE, su.RISK_IMMINENT):
        assert asked(level=level, episode=level) is False, level
        assert asked(level=level) is False, level
    for episode in (None, su.RISK_ACUTE, su.RISK_IMMINENT):
        assert asked(episode=episode) is False, episode
    assert asked(ready=False) is False and asked(guest=True) is False


@pytest.mark.parametrize("crisis", [su.RISK_ACUTE, su.RISK_IMMINENT])
def test_the_watch_after_a_crisis_reads_as_elevated_and_still_stays_on_the_standard_voice(monkeypatch, crisis):
    monkeypatch.setenv(rt.SAFETY_SWITCH, "on")
    state = su.merge_safety_state(None, crisis, NOW - timedelta(minutes=30))
    later = NOW
    for _ in range(40):                                     # quiet messages until the level has stepped down to the lowest
        if su.effective_risk(state, later) == su.RISK_ELEVATED:
            break
        state = su.merge_safety_state(state, su.RISK_NONE, later)
    assert su.effective_risk(state, later) == su.RISK_ELEVATED and state["level"] == crisis          # the real state's own shape
    assert asked(level=su.effective_risk(state, later), state=state) is False
    own = su.merge_safety_state(None, su.RISK_ELEVATED, NOW)
    assert asked(level=su.effective_risk(own, NOW), state=own) is True and "after_crisis" not in own


def stepped_down(crisis):
    state = su.merge_safety_state(None, crisis, NOW - timedelta(minutes=30))
    for _ in range(40):
        if su.effective_risk(state, NOW) == su.RISK_ELEVATED:
            break
        state = su.merge_safety_state(state, su.RISK_NONE, NOW)
    return state


@pytest.mark.parametrize("crisis", [su.RISK_ACUTE, su.RISK_IMMINENT])
def test_a_mild_message_in_their_own_words_after_a_crisis_does_not_start_the_stretch_afresh(monkeypatch, crisis):
    monkeypatch.setenv(rt.SAFETY_SWITCH, "on")
    again = su.merge_safety_state(stepped_down(crisis), su.RISK_ELEVATED, NOW)
    assert again["level"] == su.RISK_ELEVATED and su.effective_risk(again, NOW) == su.RISK_ELEVATED and again["after_crisis"] is True
    assert asked(state=again) is False
    for message in (su.RISK_NONE, su.RISK_ELEVATED, su.RISK_NONE):          # it stays marked for as long as the watch holds
        again = su.merge_safety_state(again, message, NOW)
        assert again["after_crisis"] is True and asked(level=su.effective_risk(again, NOW), state=again) is False, message


def test_once_the_watch_has_fully_relaxed_a_new_mild_moment_is_a_new_one(monkeypatch):
    monkeypatch.setenv(rt.SAFETY_SWITCH, "on")
    old = su.merge_safety_state(stepped_down(su.RISK_ACUTE), su.RISK_ELEVATED, NOW - timedelta(days=3))
    assert old["after_crisis"] is True and su.effective_risk(old, NOW) == su.RISK_NONE
    fresh = su.merge_safety_state(old, su.RISK_ELEVATED, NOW)
    assert "after_crisis" not in fresh and asked(state=fresh) is True


def test_the_reason_is_a_known_word_that_is_counted_and_stamped_as_haiku():
    assert rt.R_SAFETY_HAIKU == "safety_haiku" and rt.R_SAFETY_HAIKU in rt.REASONS
    counts = self_counters.new_turn_counts()
    self_counters.tally(counts, "reply_tier", rt.R_SAFETY_HAIKU)
    self_counters.tally(counts, "reply_safety_haiku_revised")
    assert counts["reply_tier_safety_haiku"] == 1 and counts["reply_safety_haiku_revised"] == 1
    assert {"reply_tier_safety_haiku", "reply_safety_haiku_revised"} <= set(self_counters.KEYS)
    stamped = reply_stamp.build(rt.HAIKU, rt.R_SAFETY_HAIKU, "haiku", stakes=rt.R_SAFETY)
    assert stamped["label"] == "haiku" and stamped["reason"] == "safety_haiku" and stamped["stakes"] == "safety"


def test_the_app_decides_before_choosing_the_voice_and_counts_a_rewritten_draft():
    call = ('if reply_tier.safety_on_haiku(reply_choice, risk_level, safety_state, haiku_ready=haiku_reply_available(), guest=is_guest_username(username)):\n'
            "                tier, tier_reason = reply_tier.HAIKU, reply_tier.R_SAFETY_HAIKU")
    assert call in APP
    assert APP.index("tier, tier_reason = reply_tier.pick(") < APP.index(call) < APP.index("elif tier in (reply_tier.LITE, reply_tier.HAIKU):")
    assert 'if safety_revised and tier_reason == reply_tier.R_SAFETY_HAIKU:\n                        tally(turn_counts, "reply_safety_haiku_revised")' in APP
    assert "(risk_level != RISK_NONE and tier_reason != reply_tier.R_SAFETY_HAIKU)" in APP          # a safety turn is stamped Haiku only when Haiku was really chosen for it


def test_nothing_a_person_reads_still_promises_the_standard_voice_without_exception():
    for path in ("local/src/pages/Privacy.tsx", "local/src/components/composerChipsLogic.ts", "local/src/api.ts"):
        text = (ROOT / path).read_text(encoding="utf-8")
        assert "Claude Haiku (Anthropic) writes every reply, except inside a safety context where Sonic always uses Gemini" not in text, path
        assert "Inside a safety context Sonic always uses Gemini" not in text and "context the server always uses Gemini" not in text, path
    assert "Haiku may write the replies in the mildest safety moments" in (ROOT / "local/src/pages/Privacy.tsx").read_text(encoding="utf-8")
