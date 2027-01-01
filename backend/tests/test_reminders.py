"""Reminders at a named time: reading the request (backend/utils/reminders.py) and posting it in the chat (backend/services/reminder_service.py)."""
import asyncio
from datetime import timedelta

import pytest
from langchain_core.messages import HumanMessage

from backend.services import reminder_service as service
from backend.tests.fake_runner_db import FakeDB
from backend.utils import initiation, memory_erase, reminders, self_counters
from backend.utils.time_utils import local_now

USER, TZ, CHAT = "jack", "America/Chicago", "chat-1"
WEEKDAYS = reminders._WEEKDAYS


def at(hour, minute=0, days=0):
    """That time on their clock, today or `days` from now."""
    day = local_now(TZ) + timedelta(days=days)
    return day.replace(hour=hour, minute=minute, second=0, microsecond=0)


@pytest.fixture(autouse=True)
def counted(monkeypatch):
    counts = []
    monkeypatch.setattr(reminders, "_count", lambda wanted: counts.extend(wanted))
    monkeypatch.setattr(reminders, "get_user_timezone", lambda username: TZ)
    monkeypatch.setattr(service, "get_user_timezone", lambda username: TZ)
    return counts


@pytest.fixture()
def db():
    return FakeDB()


def read(message, now):
    return reminders.read(message, now, TZ)


# ---- reading the request -----------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("message, now, hour, minute, days, words", [
    ("hey remind me at 7 that i need to leave, or need to get up, etc", at(6, 25), 7, 0, 0, "i need to leave, or need to get up, etc"),
    ("remind me at 7 to leave", at(14), 19, 0, 0, "leave"),
    ("remind me at 7 to leave", at(20), 7, 0, 1, "leave"),
    ("Can you remind me to call the dentist at 3:30pm please", at(10), 15, 30, 0, "call the dentist"),
    ("remind me to stretch at 9 p.m.", at(10), 21, 0, 0, "stretch"),
    ("remind me at 6 tomorrow to water the plants", at(10), 18, 0, 1, "water the plants"),
    ("remind me tomorrow at 9 to email them", at(10), 9, 0, 1, "email them"),
    ("remind me tonight at 8 to take the bins out", at(10), 20, 0, 0, "take the bins out"),
    ("remind me at noon to eat", at(9), 12, 0, 0, "eat"),
    ("remind me at 17:15 to head out", at(9), 17, 15, 0, "head out"),
    ("wake me up at 7", at(22), 7, 0, 1, "wake up"),
    ("remind me to get up at 7", at(14), 7, 0, 1, "get up"),
    ("set an alarm for 7:45am", at(6), 7, 45, 0, ""),
    ("remind me in 20 minutes to check the oven", at(10), 10, 20, 0, "check the oven"),
    ("remind me to check the oven in an hour and a half", at(10), 11, 30, 0, "check the oven"),
    ("remind me in half an hour", at(10), 10, 30, 0, ""),
    ("remind me to book a table for 2 at 6", at(10), 18, 0, 0, "book a table for 2"),
    ("don't forget to remind me at 5 to stretch", at(10), 17, 0, 0, "stretch"),
    ("remind me at 4 to open example.com", at(10), 16, 0, 0, "open example.com"),
    ("at 7 remind me to leave", at(14), 19, 0, 0, "leave"),
    ("tomorrow at 9, can you remind me to email them", at(10), 9, 0, 1, "email them"),
    ("in 20 minutes remind me to check the oven", at(10), 10, 20, 0, "check the oven"),
    ("thanks. also remind me at 4 to stretch. and how was your day?", at(10), 16, 0, 0, "stretch"),
])
def test_the_time_and_the_words_are_read(message, now, hour, minute, days, words):
    found = read(message, now)
    local = local_now(TZ, found["at"])
    assert (local.hour, local.minute, (local.date() - now.date()).days, found["text"]) == (hour, minute, days, words)


def test_a_weekday_means_the_next_one():
    now = at(10)
    for ahead in range(1, 7):
        name = WEEKDAYS[(now.weekday() + ahead) % 7]
        local = local_now(TZ, read(f"remind me on {name} at 3 to call", now)["at"])
        assert ((local.date() - now.date()).days, local.hour) == (ahead, 15)
    today = WEEKDAYS[now.weekday()]
    assert (local_now(TZ, read(f"remind me {today} at 8am to call", now)["at"]).date() - now.date()).days == 7


@pytest.mark.parametrize("message", [
    "can you remind me what we said at 7",
    "remind me how this works",
    "you didn't remind me at 7",
    "did you remind me at 7?",
    "please don't remind me at 7",
    "the button says \"remind me at 7\"",
    "i have a date at 7",
    "set a timer on the page for 7 seconds",
    "my alarm went off at 7",
])
def test_other_talk_sets_nothing(message):
    assert read(message, at(10)) is None


@pytest.mark.parametrize("message, why", [
    ("remind me to leave", reminders.NO_TIME),
    ("i have a date at 7, remind me to call them", reminders.NO_TIME),
    ("remind me tomorrow to leave", reminders.NO_TIME),
    ("remind me at 25 to leave", reminders.NO_TIME),
    ("remind me every day at 7 to stretch", reminders.REPEATING),
    ("remind me on march 3 at 7", reminders.A_DATE),
    ("remind me in 3 days to check", reminders.A_DATE),
    ("remind me next week at 2", reminders.A_DATE),
    ("remind me today at 9am", reminders.PASSED),
])
def test_what_cannot_be_one_time_is_refused(message, why):
    assert read(message, at(14)) == {"why": why}


# ---- what the turn does and says ---------------------------------------------------------------------------------------------------------------------

def test_a_reminder_is_kept_and_the_reply_is_told_when(db, counted):
    now = at(6, 25)
    line = reminders.turn_line(db, USER, CHAT, "remind me at 7 to leave", now)
    assert "REMINDER SET" in line and "7:00 AM today" in line and "“leave”" in line and "no phone alarm" in line
    (kept,) = reminders.pending(db, USER)
    assert kept["session_id"] == CHAT and reminders.moment(kept) == at(7) and counted == ["reminder_set"]
    reminders.turn_line(db, USER, CHAT, "remind me at 7 to leave", now)
    assert len(reminders.pending(db, USER)) == 1


def test_one_that_cannot_be_set_says_so_and_keeps_nothing(db, counted):
    line = reminders.turn_line(db, USER, CHAT, "remind me to leave", at(10))
    assert "REMINDER NOT SET" in line and "do not say it will" in line and reminders.pending(db, USER) == [] and counted == ["reminder_not_set"]


def test_there_is_a_most_that_can_wait(db):
    for n in range(reminders.MAX_PENDING):
        reminders.turn_line(db, USER, CHAT, f"remind me in {n + 5} minutes to do {n}", at(10))
    assert "REMINDER NOT SET" in reminders.turn_line(db, USER, CHAT, "remind me in 90 minutes", at(10))
    assert len(reminders.pending(db, USER)) == reminders.MAX_PENDING


def test_a_worrying_message_keeps_its_reminder_and_none_of_its_words(db):
    message = "I want to kill myself, remind me at 7 to do the thing"
    assert reminders.detect_risk_language(message) != reminders.RISK_NONE
    line = reminders.turn_line(db, USER, CHAT, message, at(6))
    assert "REMINDER SET" in line and "do the thing" not in line
    assert [doc["text"] for doc in reminders.pending(db, USER)] == [""]


def test_they_can_be_listed_and_removed_and_only_their_own(db, counted):
    reminders.turn_line(db, USER, CHAT, "remind me at 7 to leave", at(6))
    reminders.turn_line(db, "other", CHAT, "remind me at 8 to hide", at(6))
    assert "“leave”" in reminders.turn_line(db, USER, CHAT, "what reminders do i have?", at(6))
    assert "“leave”" in reminders.turn_line(db, USER, CHAT, "cancel that reminder", at(6))
    assert reminders.pending(db, USER) == [] and len(reminders.pending(db, "other")) == 1 and "reminder_cancelled" in counted
    assert "none waiting" in reminders.turn_line(db, USER, CHAT, "cancel my reminders", at(6))


def test_every_other_message_adds_nothing_and_a_failure_is_quiet(db):
    assert reminders.turn_line(db, USER, CHAT, "how was your day?", at(10)) == ""
    assert reminders.turn_line(None, USER, CHAT, "remind me at 7 to leave", at(6)) == ""


# ---- posting it ----------------------------------------------------------------------------------------------------------------------------------------

class Chats:
    """The conversations as app.py reads and saves them."""

    def __init__(self, monkeypatch, known=(CHAT,)):
        self.saved, self.sessions, self.busy, self.fails = {}, {}, False, False
        monkeypatch.setattr(service, "list_user_conversation_summaries", lambda username: [{"session_id": session} for session in known])

    def load(self, username, session_id):
        return list(self.saved.get(session_id, [HumanMessage(content="hi")]))

    def save(self, username, session_id, messages):
        if self.fails:
            raise RuntimeError("no database")
        self.saved[session_id] = list(messages)

    def kw(self, now):
        return {"load": self.load, "sync": lambda *a: None, "save": self.save, "busy": lambda key: self.busy, "now": now}

    def page(self, db, now, session=CHAT):
        return asyncio.run(service.for_page(db, USER, session, self.sessions, **self.kw(now)))

    def server(self, db, now):
        return asyncio.run(service.pass_once(db, self.sessions, **self.kw(now)))


@pytest.fixture()
def chats(monkeypatch):
    return Chats(monkeypatch)


def set_for_seven(db, session=CHAT):
    reminders.turn_line(db, USER, session, "remind me at 7 to leave", at(6))


def test_an_open_page_is_given_it_at_its_time_once(db, chats, counted):
    set_for_seven(db)
    assert chats.page(db, at(6, 59)) is None
    message = chats.page(db, at(7), session="another-open-chat")
    assert message["content"] == "Hey, it's 7:00 AM. Here's your reminder: “leave”"
    posted = chats.saved["another-open-chat"][-1]
    assert posted.content == message["content"] and posted.additional_kwargs["sent_at"] == message["sent_at"] and initiation.INITIATED_KEY not in posted.additional_kwargs
    assert chats.page(db, at(7, 1), session="another-open-chat") is None and counted.count("reminder_sent") == 1 and "reminder_sent_late" not in counted


def test_the_server_waits_for_a_page_then_writes_it_and_the_page_is_handed_it(db, chats):
    set_for_seven(db)
    assert chats.server(db, at(7, 1)) == 0 and chats.saved == {}
    assert chats.server(db, at(7, 2)) == 1
    assert "“leave”" in chats.saved[CHAT][-1].content
    assert chats.page(db, at(7, 3), session="somewhere-else") is None
    assert "“leave”" in chats.page(db, at(7, 3))["content"]
    assert chats.page(db, at(7, 4)) is None and chats.server(db, at(7, 5)) == 0 and len(chats.saved[CHAT]) == 2


def test_a_deleted_chat_is_not_brought_back(db, monkeypatch):
    chats = Chats(monkeypatch, known=("newest", "older"))
    set_for_seven(db, session="deleted")
    assert chats.server(db, at(8)) == 1 and list(chats.saved) == ["newest"]
    assert chats.saved["newest"][-1].content.startswith("This is late, it was for 7:00 AM.")


def test_it_waits_while_a_reply_is_being_written_and_after_a_failed_save(db, chats):
    set_for_seven(db)
    chats.busy = True
    assert chats.page(db, at(7)) is None and len(reminders.pending(db, USER)) == 1 and chats.sessions == {}       # the chat is not even read
    chats.busy, chats.fails = False, True
    assert chats.page(db, at(7)) is None and len(reminders.pending(db, USER)) == 1 and [m.content for m in chats.sessions[f"{USER}::{CHAT}"]] == ["hi"]
    chats.fails = False
    assert chats.page(db, at(7, 1)) is not None and reminders.pending(db, USER) == []


def test_their_words_are_not_said_back_in_a_safety_context(db, chats):
    set_for_seven(db)
    db[initiation.SETTINGS_COLLECTION].insert_one({"username": USER, "no_initiation_until": (at(7) + timedelta(hours=1)).isoformat()})
    assert chats.page(db, at(7))["content"] == "Hey, it's 7:00 AM. This is the reminder you asked for."


# ---- the two ends ------------------------------------------------------------------------------------------------------------------------------------

def test_they_are_erased_with_clear_all_and_counted():
    assert reminders.COLLECTION in memory_erase.ERASED_COLLECTIONS
    assert set(self_counters.REMINDER_KEYS) <= set(self_counters._PLAIN_KEYS)


def test_the_turn_sets_it_and_both_the_reply_and_the_tools_are_told():
    app = open("app.py", encoding="utf-8").read()
    assert 'reminders.turn_line, get_db(), username, session_id, question' in app
    assert 'events_context + initial_state["reminder_line"]' in app
    assert '"/api/reminders/due"' in app and "reminder_service.run_schedule(" in app
    assert 'str(state.get("reminder_line") or "")' in open("backend/services/agent_workflow.py", encoding="utf-8").read()
    assert "reminder_line: Optional[str]" in open("backend/state/graph_state.py", encoding="utf-8").read()


def test_the_page_asks_for_it():
    hook = open("local/src/hooks/useFollowUpCheck.ts", encoding="utf-8").read()
    assert "requestDueReminder(sessionId, signal)" in hook and "REMINDER_EVERY_MS" in hook
    assert "/api/reminders/due" in open("local/src/api.ts", encoding="utf-8").read()
