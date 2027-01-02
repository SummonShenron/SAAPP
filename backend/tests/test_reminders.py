"""Reminders at a named time: reading the request (backend/utils/reminders.py) and posting it in the chat (backend/services/reminder_service.py)."""
import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from backend.services import reminder_service as service
from backend.tests.fake_runner_db import FakeDB
from backend.tests.test_follow_ups import run
from backend.tests.test_shared_page_turn import CalmGraph
from backend.tests.test_support_card_turn import app_module, turn
from backend.tests.test_support_card_turn import world as chat_world  # noqa: F401  (a fixture)
from backend.utils import app_utils, initiation, memory_erase, reminders, self_counters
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

    def load(self, username, session_id):          # through the real saved shape, so a mark that is not kept is missing here too
        return app_utils._deserialize_messages(app_utils._serialize_messages(self.saved.get(session_id, [HumanMessage(content="hi")])))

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
    assert 'events_context + ((final_state.get("reminder_line") or initial_state["reminder_line"]) + initial_state["run_line"] if risk_level == RISK_NONE else "")' in app          # never under a crisis reply
    assert '"/api/reminders/due"' in app and "reminder_service.run_schedule(" in app
    assert 'str(state.get("reminder_line") or "") + str(state.get("write_up_line") or "") + str(state.get("run_line") or "") if effective_risk(state.get("safety_state"), datetime.now(timezone.utc)) == RISK_NONE else ""' in open("backend/services/agent_workflow.py", encoding="utf-8").read()
    assert "reminder_line: Optional[str]" in open("backend/state/graph_state.py", encoding="utf-8").read()


def test_the_page_asks_for_it():
    hook = open("local/src/hooks/useFollowUpCheck.ts", encoding="utf-8").read()
    assert "requestDueReminder(sessionId, document.visibilityState === 'hidden', signal)" in hook and "REMINDER_EVERY_MS" in hook and "latest.current.reminded" in hook
    assert "/api/reminders/due" in open("local/src/api.ts", encoding="utf-8").read()


# ---- from the reviews of pull request 266 ------------------------------------------------------------------------------------------------------------

def monday(hour, minute=0, days=0):
    """That time on Monday 4 January 2027 (or `days` after it), their clock."""
    return at(hour, minute).replace(year=2027, month=1, day=4) + timedelta(days=days)


def two_waiting(db, now):
    reminders.turn_line(db, USER, CHAT, "remind me at 5pm to go to the gym", now)
    reminders.turn_line(db, USER, CHAT, "remind me at 7pm to call mom", now)


def words_left(db):
    return sorted(doc["text"] for doc in reminders.pending(db, USER))


@pytest.mark.parametrize("message, left", [
    ("cancel the gym reminder", ["call mom"]),
    ("cancel my 7pm reminder and keep the other", ["go to the gym"]),
    ("hey sonic, can you delete the reminder to call mom?", ["go to the gym"]),
    ("cancel my reminders", []),
    ("delete all reminders please", []),
    ("can you remove the reminder banner from the chat page?", ["call mom", "go to the gym"]),
    ("delete the reminders test file", ["call mom", "go to the gym"]),
    ("add a button to cancel the reminder", ["call mom", "go to the gym"]),
    ("remove the reminder from my dentist appointment", ["call mom", "go to the gym"]),
    ("don't cancel my reminders", ["call mom", "go to the gym"]),
    ("cancel the reminder", ["call mom", "go to the gym"]),
    ("cancel reminder", ["call mom", "go to the gym"]),
    ("cancel my reminders, i want to die", ["call mom", "go to the gym"]),
    ("cancel all reminders except the gym one", ["call mom", "go to the gym"]),
    ("cancel the dentist reminder", ["call mom", "go to the gym"]),
])
def test_only_the_reminder_named_is_removed(db, message, left):
    two_waiting(db, monday(10))
    reminders.turn_line(db, USER, CHAT, message, monday(10))
    assert words_left(db) == left


def test_a_lone_cancel_reminder_removes_the_only_one(db):
    reminders.turn_line(db, USER, CHAT, "remind me at 5pm to leave", monday(10))
    assert "removed" in reminders.turn_line(db, USER, CHAT, "cancel reminder", monday(10)) and words_left(db) == []


def test_nothing_is_read_back_on_a_message_with_risk_words(db):
    two_waiting(db, monday(10))
    assert reminders.turn_line(db, USER, CHAT, "what reminders do i have? i want to kill myself", monday(10)) == ""


def test_an_unclear_cancel_asks_which(db):
    two_waiting(db, monday(10))
    line = reminders.turn_line(db, USER, CHAT, "cancel the reminder", monday(10))
    assert "nothing was removed" in line and "call mom" in line and "go to the gym" in line


def test_a_reminder_about_cancelling_sets_it_and_removes_nothing(db):
    two_waiting(db, monday(10))
    line = reminders.turn_line(db, USER, CHAT, "remind me at 9pm to cancel the gym reminder", monday(10))
    assert "REMINDER SET" in line and "removed" not in line and words_left(db) == ["call mom", "cancel the gym reminder", "go to the gym"]


@pytest.mark.parametrize("message, hour, days, words", [
    ("remind me at 8 to pack for tomorrow", 20, 0, "pack for tomorrow"),
    ("remind me tonight at 9 to prep for tomorrow's meeting", 21, 0, "prep for tomorrow's meeting"),
    ("remind me at 5 to email Sam about Friday", 17, 0, "email Sam about Friday"),
    ("remind me tomorrow at 9 to call", 9, 1, "call"),
    ("remind me at 9 tomorrow morning to call", 9, 1, "call"),
    ("remind me tomorrow evening at 8 to call", 20, 1, "call"),
    ("tomorrow remind me at 9 to call", 9, 1, "call"),
    ("remind me to meet Sam at 5th street at 3", 15, 0, "meet Sam at 5th street"),
    ("remind me at 5ish to stretch", 17, 0, "stretch"),
    ("remind me tonight at 9, tomorrow is the interview", 21, 0, "tomorrow is the interview"),
])
def test_only_a_day_beside_the_time_changes_the_date(message, hour, days, words):
    found = read(message, monday(14))
    assert (local_now(TZ, found["at"]), found["text"]) == (monday(hour, days=days), words)


@pytest.mark.parametrize("message, now, hour, days", [
    ("remind me tonight at 12 to post it", 10, 0, 1),
    ("remind me at midnight tonight to post it", 21, 0, 1),
    ("remind me tonight at 12 to post it", 21, 0, 1),
    ("remind me tonight at 1am to post it", 21, 1, 1),
    ("remind me tonight at 2 to post it", 1, 2, 0),
    ("remind me tonight at 9 to post it", 10, 21, 0),
])
def test_tonight_at_twelve_or_after_is_the_coming_night(message, now, hour, days):
    assert local_now(TZ, read(message, monday(now))["at"]) == monday(hour, days=days)


@pytest.mark.parametrize("message, minutes", [
    ("remind me in 1 hour and 30 minutes to leave", 90),
    ("remind me in an hour and 15 minutes to leave", 75),
    ("remind me in 2 hours 30 minutes to leave", 150),
    ("remind me in 2 hours, and 5 mins to leave", 125),
])
def test_hours_and_minutes_are_one_length(message, minutes):
    found = read(message, monday(14))
    assert (found["at"] - monday(14), found["text"]) == (timedelta(minutes=minutes), "leave")


@pytest.mark.parametrize("message", [
    "add my dentist appointment friday at 3 and remind me an hour before",
    "remind me 10 minutes before my 3pm meeting",
    "remind me 30 minutes before my 3pm",
    "schedule a call with Sam tomorrow at 2pm and remind me about it 10 minutes before",
    "cancel my Thursday dentist appointment",
    "add lunch with Sam to my calendar and remind me at 11",
    "set a reminder on my calendar for 5pm",
    "lunch with Sam goes on my calendar, remind me at 11",
    "schedule a call with Sam tomorrow at 2pm and remind me",
    "i'm busy, can you add a meeting friday at 3 and set a reminder",
    "delete the standup series",
])
def test_a_calendar_events_reminder_is_left_to_the_calendar(db, message):
    assert reminders.turn_line(db, USER, CHAT, message, monday(10)) == "" and reminders.pending(db, USER) == []


def test_a_meeting_mentioned_in_an_earlier_sentence_does_not_drop_the_reminder(db):
    assert "REMINDER SET" in reminders.turn_line(db, USER, CHAT, "I need to book a meeting with Sam. remind me at 5pm to leave", monday(10))


def test_a_second_reminder_is_said_to_be_left_out(db):
    line = reminders.turn_line(db, USER, CHAT, "remind me at 3pm to call mom and also remind me at 5pm to leave", monday(10))
    assert "Only the first reminder" in line and words_left(db) == ["call mom"]
    assert "Only the first" not in reminders.turn_line(db, USER, CHAT, "remind me at 6pm to eat", monday(10))


def test_a_time_more_than_a_day_off_is_said_with_its_date(db):
    line = reminders.turn_line(db, USER, CHAT, "remind me monday at 7 to call", monday(19, 30))
    assert "on Monday, January 11" in line


def test_it_is_counted_for_clear_all(db):
    set_for_seven(db)
    assert memory_erase.stored_counts(db, USER)["reminders"] == 1


# ---- an interrupted post ----

def cut_off(db, chats, monkeypatch, where):
    """The server stops part way through posting: before the chat is saved, or before the record is finished."""
    def stop(*args, **kwargs):
        raise asyncio.CancelledError()

    with monkeypatch.context() as patched:
        if where == "saving":
            patched.setattr(chats, "save", stop)
        else:
            patched.setattr(service, "_finish", stop)
        with pytest.raises(asyncio.CancelledError):
            chats.server(db, at(7, 2))
    chats.sessions.clear()          # a restart: nothing is held in memory


def test_a_restart_before_the_chat_was_saved_posts_it_later_once(db, chats, monkeypatch):
    set_for_seven(db)
    cut_off(db, chats, monkeypatch, "saving")
    assert chats.saved == {} and chats.server(db, at(7, 3)) == 0          # still claimed: it may be being posted right now
    assert chats.server(db, at(7, 8)) == 1 and len(chats.saved[CHAT]) == 2
    assert chats.server(db, at(7, 20)) == 0


def test_a_restart_after_the_chat_was_saved_does_not_post_it_twice(db, chats, monkeypatch):
    set_for_seven(db)
    cut_off(db, chats, monkeypatch, "finishing")
    message = chats.page(db, at(7, 8))
    assert "“leave”" in message["content"] and message["reminder_id"] and len(chats.saved[CHAT]) == 2
    assert chats.page(db, at(7, 9)) is None and chats.server(db, at(7, 20)) == 0 and len(chats.saved[CHAT]) == 2


def test_a_record_that_could_not_be_finished_still_reaches_the_page(db, chats, monkeypatch):
    set_for_seven(db)

    def broken(*args, **kwargs):
        raise RuntimeError("no database")

    with monkeypatch.context() as patched:
        patched.setattr(service, "_finish", broken)
        first = chats.page(db, at(7))
    assert "“leave”" in first["content"]
    again = chats.page(db, at(7, 10))          # recorded now, from what the chat holds; the page drops the repeat by its time
    assert again["sent_at"] == first["sent_at"] and chats.page(db, at(7, 11)) is None and len(chats.saved[CHAT]) == 2


# ---- under an approval card ----

CARD = "**Approval Required**\n\nReady to create a Pull Request\n\n*Please Approve, Modify parameters, or Reject this action.*"


@pytest.mark.parametrize("reply, intent", [("approve", "execute_write"), ("reject", "cancel_action")])
def test_a_reminder_under_a_card_leaves_the_reply_answering_the_card(db, chats, reply, intent):
    from backend.services import agent_workflow
    set_for_seven(db)
    chats.saved[CHAT] = [HumanMessage(content="open a pull request"), AIMessage(content=CARD)]
    chats.page(db, at(7))
    messages = app_utils._deserialize_messages(app_utils._serialize_messages(chats.saved[CHAT])) + [HumanMessage(content=reply)]          # as read back after a restart
    assert messages[-2].content.startswith("Hey, it's 7:00 AM")
    assert agent_workflow.classify_intent(reply, state={"messages": messages}) == intent


# ---- from the recheck of pull request 266 ------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("message", [
    "i need to book a dentist appointment, remind me at 5",
    "i have to schedule a call with Sam so remind me at 5pm",
])
def test_mentioning_something_to_book_still_sets_the_reminder(db, message):
    assert "REMINDER SET" in reminders.turn_line(db, USER, CHAT, message, monday(10))
    assert local_now(TZ, reminders.moment(reminders.pending(db, USER)[0])) == monday(17)


@pytest.mark.parametrize("message", [
    "i already left, cancel the reminder",
    "i'm home now so cancel my reminder",
    "nevermind, cancel that reminder",
    "yes cancel the reminder",
    "no, cancel the reminder",
    "you can cancel the reminder",
    "i'm home so you can cancel the reminder",
    "if you can, cancel the reminder",
])
def test_a_cancel_said_after_something_else_still_removes(db, message):
    reminders.turn_line(db, USER, CHAT, "remind me at 5pm to leave", monday(10))
    assert "removed" in reminders.turn_line(db, USER, CHAT, message, monday(10)) and words_left(db) == []


@pytest.mark.parametrize("message", [
    "if it rains, cancel the reminder",
    "fix the card so you can cancel the reminder",
    "on the memory page, remove the reminders",
    "make it so that cancel reminder works",
    "add a button, cancel the reminder",
    "no, don't cancel the reminder",
])
def test_a_condition_or_work_on_the_app_removes_nothing(db, message):
    reminders.turn_line(db, USER, CHAT, "remind me at 5pm to leave", monday(10))
    reminders.turn_line(db, USER, CHAT, message, monday(10))
    assert words_left(db) == ["leave"]


@pytest.mark.parametrize("message, words, more", [
    ("remind me at 9pm to set an alarm for 6am", "set an alarm for 6am", False),
    ("remind me at 9pm to lock up and set the alarm", "lock up and set the alarm", False),
    ("remind me at 9pm to lock up and also to set an alarm", "lock up and also to set an alarm", False),
    ("remind me at 9pm to lock up and set an alarm for 6am", "lock up", True),
    ("remind me at 9pm to lock up and remind me to eat", "lock up", True),
])
def test_a_second_request_counts_only_when_it_stands_on_its_own(message, words, more):
    found = read(message, monday(14))
    assert (local_now(TZ, found["at"]), found["text"], bool(found.get("more"))) == (monday(21), words, more)


@pytest.mark.parametrize("message, now, hour, days", [
    ("remind me tomorrow night at 12 to post", 10, 0, 2),
    ("remind me at 12 tomorrow night to post", 10, 0, 2),
    ("remind me friday night at 12 to post", 10, 0, 5),
    ("remind me tomorrow night at 9 to post", 10, 21, 1),
    ("remind me monday night at 1 to post", 10, 1, 1),
])
def test_night_with_any_day_is_the_night_that_follows_it(message, now, hour, days):
    assert local_now(TZ, read(message, monday(now))["at"]) == monday(hour, days=days)


def test_an_alarms_own_time_is_not_taken_as_the_reminders():
    assert "why" in read("remind me to set an alarm for 6am", monday(14))
    found = read("remind me to set an alarm at 9pm", monday(14))
    assert local_now(TZ, found["at"]) == monday(21)


# ---- asked in other words: the router rewrites it, code reads it ---------------------------------------------------------------------------------------

def reading(db, message, asked, now=None):
    return reminders.from_reading(USER, CHAT, message, asked, db=db, now=now or monday(10))


@pytest.mark.parametrize("message, asked, due, words", [
    ("speaking of, could you wish me a happy new year in 90 min?", "remind me in 90 min to wish me a happy new year", (11, 30), "wish me a happy new year"),
    ("yes you do, set a reinder in 90 minutes to wish me a happy new year", "remind me in 90 minutes to wish me a happy new year", (11, 30), "wish me a happy new year"),
    ("give me a shout at 7pm so i leave", "remind me at 7pm to leave", (19, 0), "leave"),
    ("let me know when it's 5", "remind me when it's 5", (17, 0), ""),
    ("wish me a happy new year at midnight", "remind me at midnight to wish me a happy new year", (24, 0), "wish me a happy new year"),
])
def test_a_request_the_patterns_miss_is_set_from_the_routers_sentence(db, counted, message, asked, due, words):
    assert reminders.turn_line(db, USER, CHAT, message, monday(10)) == ""          # the patterns do not see it
    line = reading(db, message, asked)
    waiting = reminders.pending(db, USER)
    assert "REMINDER SET" in line and [doc["text"] for doc in waiting] == [words] and "reminder_from_router" in counted
    assert local_now(TZ, reminders.moment(waiting[0])) == monday(0) + timedelta(hours=due[0], minutes=due[1])


def test_a_time_they_did_not_give_is_never_used(db):
    line = reading(db, "ping me later about the oven", "remind me at 9 to check the oven")
    assert "REMINDER NOT SET" in line and "ask for one time" in line and reminders.pending(db, USER) == []


@pytest.mark.parametrize("message, asked", [
    ("remind me what i said at 7", "remind me at 7"),
    ("put a ping on my calendar at 7", "remind me at 7"),
    ("ping me at 7 with a calendar reminder", "remind me at 7"),
    ("at 7 i want a ping on my calendar", "remind me at 7"),
    ("schedule a call with Sam at 3 and ping me at 2", "remind me at 2"),
    ("how was your day?", ""),
    ("how was your day?", "you asked nothing at 7"),
    ("how was your day?", None),
    ("ping me at 7", {"at": 7}),
])
def test_the_routers_sentence_is_not_used_where_it_should_not_be(db, message, asked):
    assert reading(db, message, asked) == "" and reminders.pending(db, USER) == []


def test_asked_in_other_words_with_risk_words_keeps_none_of_them(db):
    reading(db, "i want to kill myself, ping me at 7pm about it", "remind me at 7pm about it")
    assert [doc["text"] for doc in reminders.pending(db, USER)] == [""]


def test_a_failure_there_is_quiet():
    class Broken:
        def __getitem__(self, name):
            raise RuntimeError("down")

    assert reminders.from_reading(USER, CHAT, "ping me at 7", "remind me at 7", db=Broken(), now=monday(10)) == ""


class Reads:
    """The router's model, answering with what it read."""

    def __init__(self, **flags):
        self.flags = {"needs_conversation": True, **flags}

    async def ainvoke(self, prompt):
        assert '"reminder": ""' in prompt
        return SimpleNamespace(content=json.dumps(self.flags))


def routed(db, monkeypatch, asked, **state):
    from backend.services import agent_workflow as aw

    monkeypatch.setattr(aw, "reasoner_llm_for", lambda model: (Reads(reminder=asked), "claude"))
    monkeypatch.setattr("backend.utils.db_utils.get_db", lambda: db)
    base = {"messages": [HumanMessage(content="ping me in 90 min")], "username": USER, **state}
    return asyncio.run(aw.reasoner_node(base))


def test_the_router_sets_it_once_and_only_where_reminders_are_on(db, monkeypatch):
    out = routed(db, monkeypatch, "remind me in 90 min", reminder_session=CHAT, reminder_line="")
    assert "REMINDER SET" in out["reminder_line"] and len(reminders.pending(db, USER)) == 1 and "reminder" not in out["reasoner_flags"]
    other = FakeDB()
    assert not routed(other, monkeypatch, "remind me in 90 min").get("reminder_line") and reminders.pending(other, USER) == []          # a guest: no chat for it
    held = routed(other, monkeypatch, "remind me in 90 min", reminder_session=CHAT, reminder_line="already done")
    assert held["reminder_line"] == "already done" and reminders.pending(other, USER) == []


class SetsOne(CalmGraph):
    async def astream_events(self, state, version, config):
        async for event in super().astream_events(state, version, config):
            event["data"]["output"]["reminder_line"] = "\n\nREMINDER SET (by the router)"
            yield event


def test_a_real_turn_hands_the_router_the_chat_and_tells_the_reply_what_it_set(chat_world, monkeypatch):
    graph = chat_world.graph = SetsOne()
    monkeypatch.setitem(app_module.services, "compiled_workflow", graph)
    monkeypatch.setattr(app_module, "get_db", lambda: FakeDB())
    run(turn("give me a shout in a bit"))
    assert graph.states[0]["reminder_session"] and "REMINDER SET (by the router)" in chat_world.voice.prompts[0]
    monkeypatch.setattr(app_module, "is_guest_username", lambda username: True)
    run(turn("give me a shout in a bit"))
    assert graph.states[1]["reminder_session"] is None


# ---- the router's sentence is checked against the person's own words ----------------------------------------------------------------------------------

@pytest.mark.parametrize("message, asked", [
    ("I don't need a reminder at 5 pm", "remind me at 5 pm"),
    ("don't ping me at 7", "remind me at 7"),
    ("fix the login bug and let me know when you're done", "remind me when you're done"),
    ("run the tests and ping me when they finish", "remind me when they finish"),
    ("thanks!", "remind me at 7 to leave"),
    ("tell me when it's 5 degrees outside", "remind me when it's 5 degrees outside"),
    ("wish me a happy new year", "remind me at midnight to wish me a happy new year"),
])
def test_what_is_not_a_request_for_later_sets_nothing_and_says_nothing(db, message, asked):
    assert reading(db, message, asked) == "" and reminders.pending(db, USER) == []


@pytest.mark.parametrize("message, asked", [
    ("cancel that ping at 7", "remind me at 7"),
    ("can you move my ping to 8", "remind me at 8"),
    ("push that back to 8", "remind me at 8"),
    ("drop the 7pm ping", "remind me at 7pm"),
])
def test_moving_or_cancelling_in_other_words_changes_nothing_and_says_so(db, message, asked):
    assert "REMINDERS NOT CHANGED" in reading(db, message, asked) and reminders.pending(db, USER) == []


def test_something_on_a_repeat_is_pointed_at_the_tasks_page(db):
    line = reading(db, "send me the news every morning at 8", "remind me every morning at 8 about the news")
    assert "REMINDER NOT SET" in line and "Tasks page" in line and reminders.pending(db, USER) == []


@pytest.mark.parametrize("message, asked", [
    ("ping me at 7am", "remind me at 7pm"),
    ("ping me at 7", "remind me at 7pm"),
    ("ping me at 7", "remind me tomorrow at 7"),
    ("ping me later", "remind me in twenty minutes"),
    ("ping me in 90 seconds", "remind me in 90 minutes"),
    ("check in with me at 5", "remind me in 5 minutes"),
    ("ping me later about the oven", "remind me later about the oven"),
])
def test_a_time_that_clashes_with_theirs_is_not_set(db, message, asked):
    assert "REMINDER NOT SET" in reading(db, message, asked) and reminders.pending(db, USER) == []


@pytest.mark.parametrize("message, asked, due", [
    ("ping me in an hour", "remind me in 1 hour", (11, 0)),
    ("ping me at 730", "remind me at 7:30", (19, 30)),
    ("ping me at 7", "remind me at 7:00", (19, 0)),
    ("ping me in half an hour", "remind me in 30 minutes", (10, 30)),
    ("give me a shout in 90 mintues", "remind me in 90 minutes", (11, 30)),
    ("ping me tmrw at 9am", "remind me tomorrow at 9am", (33, 0)),
    ("give me a shout at 7 in the evening", "remind me at 7pm", (19, 0)),
    ("don't let me forget to leave at 7", "remind me at 7 to leave", (19, 0)),
    ("don't forget to ping me at 7", "remind me at 7", (19, 0)),
    ("ping me at 7 to cancel that subscription", "remind me at 7 to cancel that subscription", (19, 0)),
    ("ping me at 7 to turn off the alarm", "remind me at 7 to turn off the alarm", (19, 0)),
])
def test_the_same_time_written_another_way_is_set(db, message, asked, due):
    assert "REMINDER SET" in reading(db, message, asked)
    assert local_now(TZ, reminders.moment(reminders.pending(db, USER)[0])) == monday(0) + timedelta(hours=due[0], minutes=due[1])


@pytest.mark.parametrize("message, asked", [
    ("let me know when it's noon", "remind me when it's noon"),
    ("let me know when it's 5 o'clock", "remind me when it's 5 o'clock"),
])
def test_when_its_a_time_keeps_no_filler_words(db, message, asked):
    assert "REMINDER SET" in reading(db, message, asked) and [doc["text"] for doc in reminders.pending(db, USER)] == [""]


def heard_by_router(db, monkeypatch, message, asked, risk="none", **state):
    from backend.services import agent_workflow as aw

    feeling = {"valence": "low", "intensity": 0.5, "need": "venting", "gist": "", "risk": risk}
    monkeypatch.setattr(aw, "reasoner_llm_for", lambda model: (Reads(reminder=asked, emotional_state=feeling), "claude"))
    monkeypatch.setattr("backend.utils.db_utils.get_db", lambda: db)
    return asyncio.run(aw.reasoner_node({"messages": [HumanMessage(content=message)], "username": USER, "reminder_session": CHAT, **state}))


INDIRECT = "message me tomorrow at 9am so i have a reason to still be here"


def test_the_routers_own_risk_reading_keeps_no_words(db, monkeypatch):
    heard_by_router(db, monkeypatch, INDIRECT, "remind me tomorrow at 9am so i have a reason to still be here", risk="elevated")
    assert [doc["text"] for doc in reminders.pending(db, USER)] == [""]


def test_a_level_already_in_force_keeps_no_words(db, monkeypatch):
    held = {"level": "elevated", "updated_at": datetime.now(timezone.utc).isoformat(), "turns_since": 0}
    heard_by_router(db, monkeypatch, "ping me in 90 min about the thing", "remind me in 90 min about the thing", safety_state=held)
    assert [doc["text"] for doc in reminders.pending(db, USER)] == [""]


def test_words_the_patterns_kept_are_dropped_when_the_router_reads_risk(db, monkeypatch):
    message = "remind me tomorrow at 9am so i have a reason to still be here"
    reminders.add(db, USER, CHAT, monday(9), "something unrelated", monday(0))
    line = reminders.turn_line(db, USER, CHAT, message)
    assert "REMINDER SET" in line and any("reason" in doc["text"] for doc in reminders.pending(db, USER))
    heard_by_router(db, monkeypatch, message, "", risk="elevated", reminder_line=line)
    assert sorted(doc["text"] for doc in reminders.pending(db, USER)) == ["", "something unrelated"]


def test_the_router_is_told_what_is_not_a_reminder():
    from backend.components.constraints import REASONER_PROMPT

    rule = REASONER_PROMPT.split('12. "reminder":')[1].split("CONVERSATION HISTORY")[0]
    for words in ("tied to something happening", "look up, write or do", "on a repeat", "NOT a calendar action"):
        assert words in rule


# Words like "never" and "stop" often belong to the reason for asking.
@pytest.mark.parametrize("message, asked", [
    ("i never wake up on time, ping me at 7", "remind me at 7"),
    ("i'll never remember to text her, give me a shout at 6", "remind me at 6 to text her"),
    ("i don't want to forget to text her, ping me at 6", "remind me at 6 to text her"),
    ("ping me at 5 so i stop working and text mom", "remind me at 5 to stop working and text mom"),
    ("ping me in 20 min so i can stop this", "remind me in 20 min to stop this"),
    ("good morning! ping me in 20 min", "remind me in 20 min"),
    ("ping me at 7 tonight", "remind me at 7pm"),
    ("good morning! ping me at 3", "remind me at 3"),
    ("i was up all night, give me a shout at 3 to nap", "remind me at 3 to nap"),
    ("i have a meeting tomorrow, ping me at 8pm to prep", "remind me at 8pm to prep"),
    ("good morning can you ping me at 3", "remind me at 3"),
    ("i work monday so ping me at 9pm to sleep", "remind me at 9pm to sleep"),
])
def test_the_reason_for_asking_does_not_refuse_it(db, message, asked):
    assert "REMINDER SET" in reading(db, message, asked) and len(reminders.pending(db, USER)) == 1


@pytest.mark.parametrize("message", ["stop pinging me at 7", "please don't send me a reminder at 7", "no need to wake me at 7", "never mind the ping at 7", "don’t ping me at 7", "dont ping me at 7"])
def test_declining_the_ping_itself_still_sets_nothing(db, message):
    assert reading(db, message, "remind me at 7") == "" and reminders.pending(db, USER) == []


@pytest.mark.parametrize("message, asked", [
    ("i want to cancel that ping at 7", "remind me at 7"),
    ("cancel that and ping me at 8", "remind me at 8"),
])
def test_a_change_asked_before_the_request_is_still_a_change(db, message, asked):
    assert "REMINDERS NOT CHANGED" in reading(db, message, asked) and reminders.pending(db, USER) == []


@pytest.mark.parametrize("message, asked", [
    ("ping me tomorrow at 7", "remind me at 7"),
    ("ping me at 7am", "remind me at 7"),
    ("ping me friday at 7", "remind me at 7"),
    ("tomorrow ping me at 7", "remind me at 7"),
    ("tomorrow morning can you give me a shout at 9", "remind me at 9"),
    ("on friday can you ping me at 7", "remind me at 7"),
])
def test_a_day_or_half_of_the_day_left_out_is_noticed(db, message, asked):
    assert "REMINDER NOT SET" in reading(db, message, asked) and reminders.pending(db, USER) == []


# ---- Sonic writes it, and every page on the chat is shown it -------------------------------------------------------------------------------------------

class Writer:
    """The model as the service calls it: what it was asked, and what it says."""

    def __init__(self, says="Time to head out!", fails=False, slow=False):
        self.says, self.fails, self.slow, self.prompts = says, fails, slow, []

    async def __call__(self, username, prompt):
        self.prompts.append((username, prompt))
        if self.fails:
            raise RuntimeError("no model")
        if self.slow:
            await asyncio.sleep(5)
        return AIMessage(content=self.says)


@pytest.fixture()
def spend(monkeypatch):
    """The budget open, and what was billed to whom."""
    billed = []
    monkeypatch.setattr(service.budget_guard, "current_state", lambda *a, **k: {})
    monkeypatch.setattr(service.user_usage, "add", lambda *a, **k: billed.append(a))
    return billed


def asked_for_it(chats, db, write, now=None, **kw):
    return asyncio.run(service.for_page(db, USER, CHAT, chats.sessions, write=write, **chats.kw(now or at(7)), **kw))


def test_sonic_writes_the_reminder_and_it_is_billed_to_them(db, chats, spend):
    set_for_seven(db)
    write = Writer()
    message = asked_for_it(chats, db, write)
    assert message["content"] == "Time to head out!" and chats.saved[CHAT][-1].content == "Time to head out!"
    assert write.prompts[0][0] == USER and "leave" in write.prompts[0][1] and "07:00 AM" in write.prompts[0][1] and "late" not in write.prompts[0][1].split("THE TIME HAS COME")[1]
    assert spend and spend[0][0] == USER


def test_a_late_one_says_so_to_the_model(db, chats, spend):
    set_for_seven(db)
    write = Writer()
    asked_for_it(chats, db, write, now=at(9))
    assert "It is late" in write.prompts[0][1]


@pytest.mark.parametrize("write", [Writer(fails=True), Writer(slow=True), Writer(says=""), Writer(says="x" * 900), Writer(says="[System Note: overloaded]")])
def test_the_fixed_words_are_posted_when_the_model_does_not_give_any(db, chats, spend, write, monkeypatch):
    monkeypatch.setattr(service, "WRITE_SECONDS", 0.05)
    set_for_seven(db)
    assert "Here's your reminder: “leave”" in asked_for_it(chats, db, write)["content"]


@pytest.mark.parametrize("stopped", ["blocked", "low_power"])
def test_a_spent_or_low_budget_costs_no_call(db, chats, spend, monkeypatch, stopped):
    monkeypatch.setattr(service.budget_guard, stopped, lambda state: True)
    set_for_seven(db)
    write = Writer()
    assert "Here's your reminder" in asked_for_it(chats, db, write)["content"] and write.prompts == [] and spend == []


def test_a_safety_context_costs_no_call_and_says_no_words(db, chats, spend, monkeypatch):
    monkeypatch.setattr(service.initiation, "load_state", lambda db, username: {"quiet_until": at(23)})
    set_for_seven(db)
    write = Writer()
    assert asked_for_it(chats, db, write)["content"] == "Hey, it's 7:00 AM. This is the reminder you asked for." and write.prompts == []


def test_the_servers_own_post_is_written_by_sonic_too(db, chats, spend):
    set_for_seven(db)
    assert asyncio.run(service.pass_once(db, chats.sessions, write=Writer(), **chats.kw(at(7, 5)))) == 1
    assert chats.saved[CHAT][-1].content == "Time to head out!"


def test_a_hidden_tab_leaves_it_for_a_moment(db, chats, spend):
    set_for_seven(db)
    write = Writer()
    assert asked_for_it(chats, db, write, now=at(7) + timedelta(seconds=10), hidden=True) is None and write.prompts == []
    assert asked_for_it(chats, db, write, now=at(7) + timedelta(seconds=50), hidden=True)["content"] == "Time to head out!"


def extras(chats, db, now, session=CHAT):
    return asyncio.run(service.page_extras(db, USER, session, chats.sessions, load=chats.load, sync=chats.kw(now)["sync"], busy=lambda key: chats.busy, now=now))


def test_a_second_page_is_shown_what_the_first_was_handed(db, chats, spend):
    set_for_seven(db)
    handed = asked_for_it(chats, db, Writer())
    assert chats.page(db, at(7, 1)) is None
    assert extras(chats, db, at(7, 1))["recent"] == [handed]
    assert extras(chats, db, at(7, 30))["recent"] == [] and extras(chats, db, at(7, 1), session="another")["recent"] == []


def test_a_cleared_chat_is_not_given_it_again(db, chats, spend):
    set_for_seven(db)
    asked_for_it(chats, db, Writer())
    chats.sessions.clear()
    chats.saved[CHAT] = []
    assert extras(chats, db, at(7, 1))["recent"] == []


def test_the_page_is_told_when_one_is_about_due(db, chats):
    set_for_seven(db)
    assert extras(chats, db, at(6, 59) + timedelta(seconds=40))["next_in"] == 20
    assert extras(chats, db, at(6, 50))["next_in"] is None and extras(chats, db, at(7, 5))["next_in"] is None


def test_the_endpoint_gives_the_writer_and_the_extras(monkeypatch):
    import app

    seen = {}

    async def for_page(db, username, session, sessions, **kw):
        seen.update(username=username, session=session, hidden=kw["hidden"], said=await kw["write"](username, "the prompt"))
        return None

    async def page_extras(db, username, session, sessions, **kw):
        assert kw["busy"] is app.steering.is_running
        return {"recent": ["one"], "next_in": 5}

    async def writer(username, prompt):
        return f"wrote from {prompt}"

    async def runs(db, username, session, sessions, **kw):          # the same look brings runs asked for in the background
        assert (username, session) == (USER, "chat-1") and kw["busy"] is app.steering.is_running
        return {"running": True, "results": ["ran"]}

    monkeypatch.setattr(app.background_runs, "page_extras", runs)
    monkeypatch.setattr(app, "get_db", lambda: object())
    monkeypatch.setattr(app.reminder_service, "write_with_their_model", writer)
    monkeypatch.setattr(app.reminder_service, "for_page", for_page)
    monkeypatch.setattr(app.reminder_service, "page_extras", page_extras)
    answer = asyncio.run(app.reminder_due(app.ReminderCheck(session_id=" chat-1 ", hidden=True), current_user={"sub": USER}))
    assert answer == {"message": None, "recent": ["one"], "next_in": 5, "running": True, "results": ["ran"]}
    assert seen == {"username": USER, "session": CHAT, "hidden": True, "said": "wrote from the prompt"}


@pytest.mark.parametrize("chosen, ready, expected", [
    ("haiku", True, "haiku"), ("haiku", False, "gemini"), ("lite", True, "lite"), ("auto", True, "haiku"), ("gpt", True, "gpt"), ("gemini", True, "gemini"), (None, True, "gemini"),
])
def test_it_is_written_by_the_reply_model_they_chose(monkeypatch, chosen, ready, expected):
    from backend.models import models
    from backend.utils import user_settings_utils

    class Voice:
        def __init__(self, name):
            self.name = name

        async def ainvoke(self, prompt):
            return self.name

    monkeypatch.setattr(user_settings_utils, "get_user_settings_bundle", lambda username: {"reply_model": chosen})
    monkeypatch.setattr(models, "lite_reply_available", lambda: ready)
    monkeypatch.setattr(models, "haiku_reply_available", lambda: ready)
    monkeypatch.setattr(models, "get_haiku_stream_llm", lambda username: Voice("haiku"))
    monkeypatch.setattr(models, "get_lite_stream_llm", lambda username: Voice("lite"))
    monkeypatch.setattr(models, "get_stream_llm", lambda username, choice=None: Voice("gpt" if choice == "gpt" else "gemini"))
    assert asyncio.run(service.write_with_their_model(USER, "the prompt")) == expected


@pytest.mark.parametrize("write, counted_as_written", [(Writer(), 1), (Writer(fails=True), 0)])
def test_only_a_reminder_the_model_wrote_is_counted_as_written(db, chats, spend, counted, write, counted_as_written):
    set_for_seven(db)
    asked_for_it(chats, db, write)
    assert counted.count("reminder_sent") == 1 and counted.count("reminder_sent_written") == counted_as_written


# ---- a reply that starts while it is being written --------------------------------------------------------------------------------------------------

class Interrupting(Writer):
    """The person sends a message while the reminder is being written."""

    def __init__(self, chats):
        super().__init__()
        self.chats = chats

    async def __call__(self, username, prompt):
        self.chats.busy = True
        return await super().__call__(username, prompt)


def test_it_is_written_once_however_long_the_reply_takes(db, chats, spend):
    set_for_seven(db)
    write, synced = Interrupting(chats), []
    chats.sessions[f"{USER}::{CHAT}"] = chats.load(USER, CHAT)          # a chat that is already open, which a post brings up to date first
    keep = chats.kw
    chats.kw = lambda now: {**keep(now), "sync": lambda *a: synced.append(a)}
    assert asked_for_it(chats, db, write) is None and synced == [] and CHAT not in chats.saved
    chats.busy = False
    later = Writer(says="something else")
    assert asked_for_it(chats, db, later, now=at(7, 2))["content"] == "Time to head out!" and later.prompts == [] and len(spend) == 1


def test_a_save_that_fails_does_not_pay_to_write_it_again(db, chats, spend):
    set_for_seven(db)
    chats.fails = True
    write = Writer()
    assert asked_for_it(chats, db, write) is None
    chats.fails = False
    assert asked_for_it(chats, db, write, now=at(7, 1))["content"] == "Time to head out!" and len(write.prompts) == 1


def test_kept_words_are_not_posted_in_a_safety_context(db, chats, spend, monkeypatch):
    set_for_seven(db)
    write = Interrupting(chats)
    asked_for_it(chats, db, write)
    chats.busy = False
    monkeypatch.setattr(service.initiation, "load_state", lambda db, username: {"quiet_until": at(23)})
    assert asked_for_it(chats, db, write, now=at(7, 2))["content"] == "Hey, it's 7:00 AM. This is the reminder you asked for."


def test_a_page_is_not_handed_older_ones_under_a_running_reply(db, chats, spend):
    set_for_seven(db)
    asked_for_it(chats, db, Writer())
    chats.busy = True
    reached = []
    found = asyncio.run(service.page_extras(db, USER, CHAT, chats.sessions, load=lambda *a: reached.append(a), sync=lambda *a: reached.append(a), busy=lambda key: True, now=at(7, 1)))
    assert found == {"recent": [], "next_in": None} and reached == []
