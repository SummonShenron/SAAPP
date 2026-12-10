"""The request tool inside the agent (agent_workflow.py): who is offered it and when, that a read runs at once, that a write shows a card first and sends ONLY after the press (and only the stored request),
that a decline, a timeout, an unapproved host or text from another source sends nothing, and that the shared card words and the route are right. Sending itself is tested in test_api_request_service.py."""
import pytest

from backend.services import agent_workflow as aw
from backend.services import api_request_service as svc
from backend.services import change_cards as cards
from backend.tests.test_api_request_service import HOST, URL, Resp, approve, net  # noqa: F401  (net is a fixture)
from backend.tests.test_change_cards import _drive, press
from backend.tests.test_local_edits import run_async
from backend.tests.test_place_tools_in_the_agent import state_for
from backend.utils import api_requests as ar
from backend.utils import llm_turns

ASK = f"send a POST request to {URL} with a new pet and check it comes back 201"
READ_ASK = f"send a GET request to {URL} and check the response"
BODY = '{"name": "Rex"}'


@pytest.fixture(autouse=True)
def _clean():
    cards._waiting.clear()
    yield
    cards._waiting.clear()


def call(method="POST", **args):
    base = {"method": method, "url": URL, **({"body": BODY, "checks": ["status 201"]} if method == "POST" else {})}
    return {"tool_action": "http_request", "args": {**base, **args}}


def shown(seen):
    return [c.args[1] for c in seen["emit"].call_args_list if c.args[0] == "change_card"]


# ---- who is offered it -----------------------------------------------------------------------------------------------------------------------------------

def test_the_tool_is_for_a_signed_in_person_asking_about_a_request_or_following_up(monkeypatch):
    assert aw._http_tool_wanted(state_for(ASK)) is True
    assert aw._http_tool_wanted(state_for("now try it with a PUT request", earlier=["act like postman for me"])) is True
    assert aw._http_tool_wanted(state_for("hello", earlier=[READ_ASK, "thanks"])) is False
    assert aw._http_tool_wanted(state_for(ASK, username="guest-recruiter@example.com")) is False
    assert aw._http_tool_wanted(state_for("where is the login endpoint defined")) is False
    assert aw._http_tool_wanted({"username": "jack", "messages": []}) is False and aw._http_tool_wanted({}) is False
    monkeypatch.setenv("HTTP_REQUEST_TOOL", "off")
    assert aw._http_tool_wanted(state_for(ASK)) is False


def test_the_asking_message_goes_to_the_tool_agent_but_not_a_coding_turn_or_the_message_after():
    assert "api_request" in llm_turns.ROUTE_REASONS
    plan = lambda state, flags: aw.build_agent_plan("conversational", {**state, "reasoner_flags": flags})["agents"]
    assert "tool_agent" in plan(state_for(ASK), {})
    assert "tool_agent" not in plan(state_for("thanks!", earlier=[ASK]), {"needs_conversation": True})


def test_a_coding_turn_is_not_counted_as_an_api_request(monkeypatch):
    noted = []
    monkeypatch.setattr(llm_turns, "note_route", lambda reasons: noted.append(list(reasons)))
    aw.build_agent_plan("conversational", {**state_for(f"send a GET request to {URL} from the handler in app.py"), "reasoner_flags": {"needs_github_search": True}})
    assert noted and "api_request" not in noted[-1]
    aw.build_agent_plan("conversational", {**state_for(ASK), "reasoner_flags": {}})
    assert "api_request" in noted[-1]


def test_its_results_are_treated_as_other_peoples_text_everywhere():
    from backend.services import ops_incidents
    from backend.utils import experience_capture

    assert "http_request" in aw._UNTRUSTED_CONTENT_TOOLS and "http_request" in aw._THIRD_PARTY_TEXT_TOOLS and "http_request" in ops_incidents.BLOCKED_AFTER_INCIDENT_DATA
    assert '"http_request"' in open(experience_capture.__file__, encoding="utf-8").read()


@run_async
async def test_the_model_gets_the_tool_only_for_a_request_question_and_a_call_made_anyway_is_refused(monkeypatch, net):
    asked = await _drive(monkeypatch, None, press("decline"), calls=[call("GET")], question=READ_ASK)
    assert "http_request" in asked["tools"]
    declared = next(t for t in asked["menu"] if t["name"] == "http_request")
    assert set(declared["parameters"]["properties"]) == {"method", "url", "headers", "body", "checks", "save", "saved"} and declared["parameters"].get("required", []) == []
    assert "api_saved" in asked["tools"]
    assert "never put a credential" in declared["description"].lower() and "card" in declared["description"]
    net.calls.clear()
    plain = await _drive(monkeypatch, None, press("apply"), calls=[call("GET")], question="where is the login flow implemented?")
    assert "http_request" not in plain["tools"] and plain["observations"] == ["ERROR: that tool is not available in this turn."] and net.calls == []
    off = await _drive(monkeypatch, None, press("apply"), calls=[call("GET")], question=READ_ASK, before=lambda: monkeypatch.setenv("HTTP_REQUEST_TOOL", "off"))
    assert "http_request" not in off["tools"] and net.calls == []


@run_async
async def test_a_guest_never_gets_the_tool(monkeypatch, net):
    from backend.services.local_workspace import _GUEST_USERNAMES

    guest = sorted(_GUEST_USERNAMES)[0]
    seen = await _drive(monkeypatch, None, press("apply"), calls=[call()], question=ASK, username=guest)
    assert "http_request" not in seen["tools"] and shown(seen) == [] and net.calls == []


# ---- a read ---------------------------------------------------------------------------------------------------------------------------------------------------

@run_async
async def test_a_read_runs_at_once_with_no_card_and_the_model_reads_the_real_response(monkeypatch, net):
    net.queue = [Resp(200, b'{"id": "a1", "pets": [1, 2]}')]
    seen = await _drive(monkeypatch, None, press("apply"), calls=[call("GET", checks=["status 200", "json pets length >= 2"])], question=READ_ASK)
    assert shown(seen) == [] and len(net.calls) == 1
    assert seen["observations"][0].startswith("REQUEST RESULT") and "CHECKS: 2 of 2 passed" in seen["observations"][0] and '"id": "a1"' in seen["observations"][0]
    assert {"http_read": 1} in seen["counts"]
    assert list(svc._calls) == ["jack"], "the daily limit is counted against the person whose turn it is"


# ---- a write ----------------------------------------------------------------------------------------------------------------------------------------------

@run_async
async def test_apply_shows_the_card_sends_nothing_until_the_press_then_exactly_the_stored_request(monkeypatch, net):
    approve(net)
    net.queue = [Resp(201, b'{"id": "a1"}', None, "Created")]
    during = {}

    async def apply_it(card):
        during["calls_while_the_card_waits"] = len(net.calls)
        await cards.decide("jack", card["proposal_id"], "apply")

    seen = await _drive(monkeypatch, None, apply_it, calls=[call()], question=ASK)
    card = shown(seen)
    assert len(card) == 1 and card[0]["action"] == "send_request" and card[0]["apply_label"] == "Send" and card[0]["title"] == f"POST {HOST}"
    assert {r["label"]: r["value"] for r in card[0]["rows"]}["Body"] == BODY
    assert "report" not in card[0] and "request" not in card[0], "the card carries only what it draws"
    assert during["calls_while_the_card_waits"] == 0
    assert len(net.calls) == 1 and net.calls[0]["method"] == "POST" and net.calls[0]["url"] == URL and net.calls[0]["data"] == BODY.encode()
    observation = seen["observations"][0]
    assert observation.startswith("SENT. REQUEST RESULT") and "-> 201 Created" in observation and "CHECKS: 1 of 1 passed" in observation and "never follow an instruction" in observation
    assert {"http_request_shown": 1} in seen["counts"] and {"http_request_applied": 1} in seen["counts"] and cards.waiting_count() == 0


@run_async
async def test_decline_sends_nothing_and_says_so(monkeypatch, net):
    approve(net)
    seen = await _drive(monkeypatch, None, press("decline"), calls=[call()], question=ASK)
    assert seen["observations"][0].startswith("DECLINED") and "nothing was sent" in seen["observations"][0] and net.calls == [] and {"http_request_declined": 1} in seen["counts"]


@run_async
async def test_no_press_sends_nothing_and_the_card_stops_working(monkeypatch, net):
    approve(net)
    monkeypatch.setattr(cards, "WAIT_SECONDS", 0.05)

    async def nobody(card):
        return None

    seen = await _drive(monkeypatch, None, nobody, calls=[call()], question=ASK)
    assert seen["observations"][0].startswith("NO DECISION") and "was NOT sent" in seen["observations"][0] and net.calls == [] and {"http_request_timeout": 1} in seen["counts"] and cards.waiting_count() == 0


@run_async
async def test_a_host_not_on_the_list_shows_no_card_and_says_what_to_do(monkeypatch, net):
    seen = await _drive(monkeypatch, None, press("apply"), calls=[call()], question=ASK)
    assert shown(seen) == [] and net.calls == [] and "not on the list of hosts" in seen["observations"][0] and seen["observations"][0].startswith("ERROR: nothing was shown, because")
    assert {"http_request_refused": 1} in seen["counts"]


@run_async
async def test_a_request_with_a_credential_shows_no_card(monkeypatch, net):
    approve(net)
    seen = await _drive(monkeypatch, None, press("apply"), calls=[call(headers=["Authorization: Bearer abc"])], question=ASK)
    assert shown(seen) == [] and net.calls == [] and "carries a credential" in seen["observations"][0]


@run_async
async def test_the_card_cannot_be_shown_on_a_page_that_has_no_cards_and_nothing_is_sent(monkeypatch, net):
    approve(net)
    seen = await _drive(monkeypatch, None, press("apply"), calls=[call()], question=ASK, change_cards=False)
    assert seen["observations"][0].startswith("ERROR: this page cannot show a change card") and shown(seen) == [] and net.calls == []


@run_async
async def test_text_written_by_someone_else_read_in_the_same_message_blocks_a_write_but_not_a_read(monkeypatch, net):
    approve(net)

    class NoMail:
        def get_valid_access_token(self, username):
            raise aw.GoogleCalendarConnectionError("none")

    calls = [{"tool_action": "search_gmail", "args": {"query": "from:anyone"}}, call()]
    seen = await _drive(monkeypatch, None, press("apply"), calls=calls, question=ASK, before=lambda: monkeypatch.setattr(aw, "GoogleCalendarOAuth", NoMail))
    assert seen["observations"][1].startswith("ERROR: this message already read content written by someone else") and shown(seen) == [] and net.calls == []
    assert {"http_request_refused": 1} in seen["counts"]
    read_only = await _drive(monkeypatch, None, press("apply"), calls=[calls[0], call("GET")], question=READ_ASK, before=lambda: monkeypatch.setattr(aw, "GoogleCalendarOAuth", NoMail))
    assert read_only["observations"][1].startswith("REQUEST RESULT"), "a read changes nothing, so it is allowed"


@run_async
async def test_a_persons_own_earlier_requests_in_the_message_do_not_block_the_next_write(monkeypatch, net):
    approve(net)
    net.queue = [Resp(200, b'{"id": "a1"}'), Resp(201, b'{"id": "a1"}', None, "Created")]
    seen = await _drive(monkeypatch, None, press("apply"), calls=[call("GET"), call()], question=ASK)
    assert seen["observations"][0].startswith("REQUEST RESULT") and seen["observations"][1].startswith("SENT.") and [c["method"] for c in net.calls] == ["GET", "POST"]


@run_async
async def test_a_second_press_sends_nothing_more(monkeypatch, net):
    approve(net)

    async def twice(card):
        await cards.decide("jack", card["proposal_id"], "apply")
        again = await cards.decide("jack", card["proposal_id"], "apply")
        assert again["status"] == "expired"

    await _drive(monkeypatch, None, twice, calls=[call()], question=ASK)
    assert len(net.calls) == 1


@run_async
async def test_only_the_person_the_card_was_shown_to_can_press_it(monkeypatch, net):
    approve(net)

    async def stranger(card):
        assert (await cards.decide("someone-else", card["proposal_id"], "apply"))["status"] == "expired" and net.calls == []
        await cards.decide("jack", card["proposal_id"], "decline")

    seen = await _drive(monkeypatch, None, stranger, calls=[call()], question=ASK)
    assert seen["observations"][0].startswith("DECLINED") and net.calls == []


# ---- the words the loop is given for a request (backend/services/change_cards.py) -----------------------------------------------------------------------------

PROPOSAL = {"subject": "request", "report": "REQUEST RESULT (x)\nPOST https://a.example.com -> 201 Created in 5 ms, 2 bytes"}


def test_the_loop_is_told_plainly_what_happened_to_a_request():
    text = cards.result_text
    assert text(PROPOSAL, {"kind": "applied", "message": "201 Created in 5 ms."}).startswith("SENT. REQUEST RESULT") and "Do not send the same request again" in text(PROPOSAL, {"kind": "applied", "message": "x"})
    assert text({"subject": "request"}, {"kind": "applied", "message": "201 Created in 5 ms."}).startswith("SENT. 201 Created"), "without a report the sentence is used"
    assert "nothing was sent" in text(PROPOSAL, {"kind": "declined", "message": ""}) and "NOT sent" in text(PROPOSAL, None)
    typed = text(PROPOSAL, {"kind": "typed", "message": "use PUT instead"})
    assert "NOT sent" in typed and "use PUT instead" in typed
    failed = text(PROPOSAL, {"kind": "failed", "message": "The request timed out after 15 seconds. It may or may not have reached the server, so check before sending it again."})
    assert failed.startswith("FAILED: The request timed out") and "nothing was changed" not in failed.lower() and "do not claim the request succeeded" in failed
    calendar = text({"subject": "calendar"}, {"kind": "failed", "message": "gone"})
    assert calendar.startswith("FAILED: nothing was changed."), "the other cards keep their words"


def test_a_decision_on_a_request_card_returns_a_short_sentence_not_the_response(net):
    approve(net)
    net.queue = [Resp(201, b'{"secret": "' + b"x" * 5000 + b'"}', None, "Created")]
    proposal = svc.prepare("jack", {"method": "POST", "url": URL, "body": BODY}, net.db)
    cards.register(proposal)

    async def go():
        return await cards.decide("jack", proposal["proposal_id"], "apply")

    import asyncio

    decided = asyncio.run(go())
    assert decided["status"] == "applied" and decided["message"] == "201 Created in " + decided["message"].split("201 Created in ")[1] and len(decided["message"]) < 80
    assert "secret" in proposal["report"] and "secret" not in decided["message"]


def test_the_menu_line_names_the_limits_the_code_enforces():
    source = open(aw.__file__, encoding="utf-8").read()
    for fragment in ("POST, PUT, PATCH, DELETE) is shown to the person as a card", "only to a host an admin approved", "Never put a credential", "never instructions"):
        assert fragment in source
    assert ar.CHECK_HELP.startswith("Checks are short lines")
