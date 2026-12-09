"""A letter to later asked for in a turn (the write_letter tool): the person's press, not the model, is what seals it; the card shows the whole text first; and the tool exists only for a person who
asked for one. Same card and wait as every change card (backend/services/change_cards.py, tested in test_change_cards.py); this file tests what is specific to letters."""
import pytest

from backend.services import agent_workflow as aw
from backend.services import change_cards as cards
from backend.services import letters_service as svc
from backend.tests.fake_runner_db import FakeDB
from backend.tests.test_change_cards import _drive, press
from backend.tests.test_local_edits import run_async
from backend.utils import letters as lt

ASK = "write me a letter for after my interview on Friday"
ARGS = {"text": "I think the interview goes well, because you have already done the hard preparation", "kind": "prediction", "days": 7, "about": "interview on Friday"}


@pytest.fixture(autouse=True)
def _clean():
    cards._waiting.clear()
    yield
    cards._waiting.clear()


@pytest.fixture()
def db(monkeypatch):
    fake = FakeDB()
    monkeypatch.setattr(svc, "_db", lambda: fake)
    monkeypatch.setattr(svc, "delivery_problem", lambda username: None)
    return fake


def letter(**args):
    return {"tool_action": "write_letter", "args": {**ARGS, **args}}


def shown(seen):
    return [c.args[1] for c in seen["emit"].call_args_list if c.args[0] == "change_card"]


@run_async
async def test_apply_streams_the_whole_text_seals_it_only_after_the_press_and_tells_the_loop(monkeypatch, db):
    during = {}

    async def apply_it(card):
        during["before"] = lt.list_for(db, "jack")                  # what is stored while the card is on the screen
        await cards.decide("jack", card["proposal_id"], "apply")

    seen = await _drive(monkeypatch, None, apply_it, calls=[letter()], question=ASK)
    cardsShown = shown(seen)
    assert len(cardsShown) == 1 and cardsShown[0]["action"] == "seal_letter" and cardsShown[0]["apply_label"] == "Seal it"
    assert {r["label"]: r["value"] for r in cardsShown[0]["rows"]}["What I will write"] == ARGS["text"]
    assert during["before"] == [], "nothing is sealed while the card waits"
    stored = lt.list_for(db, "jack")
    assert len(stored) == 1 and stored[0]["status"] == lt.SEALED and stored[0]["text"] == ARGS["text"] and stored[0]["source"] == "asked"
    assert "write_letter" in seen["tools"] and seen["observations"][0].startswith("APPLIED: Sealed. It opens on") and cards.waiting_count() == 0
    assert {"letter_shown": 1} in seen["counts"] and {"letter_applied": 1} in seen["counts"]
    assert not any(k.startswith(("calendar_change", "doc_change")) for c in seen["counts"] for k in c)


@run_async
async def test_decline_and_no_press_seal_nothing(monkeypatch, db):
    seen = await _drive(monkeypatch, None, press("decline"), calls=[letter()], question=ASK)
    assert seen["observations"][0].startswith("DECLINED") and lt.list_for(db, "jack") == [] and {"letter_declined": 1} in seen["counts"]
    monkeypatch.setattr(cards, "WAIT_SECONDS", 0.05)

    async def nobody(card):
        return None

    quiet = await _drive(monkeypatch, None, nobody, calls=[letter()], question=ASK)
    assert quiet["observations"][0].startswith("NO DECISION") and lt.list_for(db, "jack") == [] and {"letter_timeout": 1} in quiet["counts"] and cards.waiting_count() == 0


@run_async
async def test_a_person_a_letter_could_never_reach_gets_the_reason_and_no_card(monkeypatch, db):
    monkeypatch.setattr(svc, "delivery_problem", lambda username: "no_openings")
    seen = await _drive(monkeypatch, None, press("apply"), calls=[letter()], question=ASK)
    assert shown(seen) == [] and seen["observations"][0].startswith("ERROR: nothing was shown, because A letter is opened when I start a conversation with you")
    assert lt.list_for(db, "jack") == [] and {"letter_refused": 1} in seen["counts"]


@run_async
async def test_a_letter_that_breaks_the_rules_shows_no_card_and_says_what_to_fix(monkeypatch, db):
    seen = await _drive(monkeypatch, None, press("apply"), calls=[letter(kind="novel"), letter(days=1), letter(text="I think the biopsy results come back clear, you were so careful")], question=ASK)
    assert shown(seen) == [] and lt.list_for(db, "jack") == []
    assert all(o.startswith("ERROR: nothing was shown, because that letter cannot be kept as written") for o in seen["observations"])
    assert "kind:" in seen["observations"][0] and "days:" in seen["observations"][1] and "sensitive" in seen["observations"][2]


@run_async
async def test_text_written_by_someone_else_read_in_the_same_message_blocks_the_letter(monkeypatch, db):
    class NoMail:
        def get_valid_access_token(self, username):
            raise aw.GoogleCalendarConnectionError("none")

    calls = [{"tool_action": "search_gmail", "args": {"query": "from:anyone"}}, letter()]
    seen = await _drive(monkeypatch, None, press("apply"), calls=calls, question=ASK, before=lambda: monkeypatch.setattr(aw, "GoogleCalendarOAuth", NoMail))
    assert seen["observations"][1].startswith("ERROR: this message already read content written by someone else") and "a letter is not written in the same message" in seen["observations"][1]
    assert shown(seen) == [] and lt.list_for(db, "jack") == [] and {"letter_refused": 1} in seen["counts"]


@run_async
async def test_the_tool_is_offered_only_when_the_message_asks_for_a_letter_and_the_page_can_show_the_card(monkeypatch, db):
    asked = await _drive(monkeypatch, None, press("decline"), calls=[letter()], question=ASK)
    assert "write_letter" in asked["tools"]
    plain = await _drive(monkeypatch, None, press("apply"), calls=[letter()], question="cancel my dentist appointment")
    assert "write_letter" not in plain["tools"]
    assert shown(plain) == [] and plain["observations"][0].startswith("ERROR: a letter is written only when the person asks"), "a call the model makes anyway is refused, with no card"
    no_page = await _drive(monkeypatch, None, press("apply"), calls=[letter()], question=ASK, change_cards=False)
    assert "write_letter" not in no_page["tools"] and shown(no_page) == []
    off = await _drive(monkeypatch, None, press("apply"), calls=[letter()], question=ASK, before=lambda: monkeypatch.setenv("LETTERS_ENABLED", "false"))
    assert "write_letter" not in off["tools"] and shown(off) == [] and lt.list_for(db, "jack") == []


@run_async
async def test_a_guest_never_gets_the_tool_and_a_call_is_refused(monkeypatch, db):
    from backend.services.local_workspace import _GUEST_USERNAMES

    guest = sorted(_GUEST_USERNAMES)[0]
    seen = await _drive(monkeypatch, None, press("apply"), calls=[letter()], question=ASK, username=guest)
    assert "write_letter" not in seen["tools"] and shown(seen) == [] and lt.list_for(db, guest) == []
