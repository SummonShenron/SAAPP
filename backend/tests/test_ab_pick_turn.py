"""Live A/B picks through the real chat turn (app.py secure_chat): the reply streams as usual, a second one is written on a sampled turn, the card goes up, the turn waits, and whichever reply the person picks
is the one saved (backend/utils/ab_picks.py). The graph, the reply model, the saved conversation, the database and the background work are stand-ins; the endpoint, the stream, the checks and the prompt are real.
No model, no database."""
import asyncio
import json
import pathlib
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from backend.services import choice_cards, steering
from backend.tests.import_app import import_app
from backend.utils import ab_picks as ab, training_pairs as tp
from backend.utils.emotion_utils import merge_emotional_state

app_module = import_app()

USER = "ab-pick-test@example.com"
KEY = f"{USER}::s3"
ASK = "i have to do legs today"
FIRST = "Leg day is a good call. Start with squats while you are fresh, then work down to the lighter lifts."
SECOND = "Nice, legs it is. Do the heavy compound lift first, squats if you can, and keep the accessory work for the end."
FELT = "I missed you so much while you were away, and I was hoping you would come back."


class Voice:
    """The reply model: writes the replies it is given in order (the last one again if it runs out), and keeps every prompt."""

    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    async def astream(self, prompt):
        self.prompts.append(str(prompt))
        yield SimpleNamespace(content=self.replies.pop(0) if len(self.replies) > 1 else self.replies[0], response_metadata={})


class Graph:
    async def astream_events(self, state, version, config):
        output = {**state, "relevance_grade": "conversational", "voice_payload": {"source_type": "conversational", "data": ""}, "emotional_state": merge_emotional_state(None, None, datetime.now(timezone.utc)),
                  "safety_state": None, "documents": []}
        yield {"event": "on_chain_end", "data": {"output": output}}


@pytest.fixture()
def world(monkeypatch):
    voice, saved, counts, kept, remembered = Voice(FIRST, SECOND), [], {}, [], []

    def spawn(coro):
        coro.close()
        done = asyncio.get_running_loop().create_future()
        done.set_result({})
        return done

    def count(turn_counts):
        for key, value in turn_counts.items():
            counts[key] = counts.get(key, 0) + value

    def keep(db, username, session_id, **pair):
        kept.append({"username": username, "session_id": session_id, **pair})
        return True

    def index(store, username, question, reply, session_id, previous):
        remembered.append(reply)            # called when the turn hands the reply to memory; the background work itself is a stand-in
        return asyncio.sleep(0)

    monkeypatch.setattr(app_module, "index_conversation_turn", index)
    monkeypatch.setenv("USE_DB", "false")
    monkeypatch.setenv(tp.ACCOUNT_ENV, USER)
    monkeypatch.setenv(ab.ENV_RATE, "1")                                           # every turn is sampled, so a test does not depend on luck
    monkeypatch.setattr(ab, "WAIT_SECONDS", 5.0)
    monkeypatch.setattr(ab, "slots_left", lambda db, username, now=None: 5)           # the limit has its own tests; there is no database here
    monkeypatch.setattr(ab, "use_slot", lambda db, username, now=None: True)
    monkeypatch.setattr(tp, "record", keep)
    monkeypatch.setattr(app_module, "load_directory", lambda: {USER: {}})
    monkeypatch.setattr(app_module, "get_accessible_affiliates", lambda username, directory: {"accessible_affiliates": ["HQ"]})
    monkeypatch.setattr(app_module, "get_user_settings_bundle", lambda username: {"rag_mode": "open", "deep_thinking": False, "target_repo": None, "profile": {}})
    monkeypatch.setattr(app_module, "get_stream_llm", lambda *a, **k: voice)
    monkeypatch.setattr(app_module.budget_guard, "current_state", lambda *a, **k: {"level": "ok"})
    monkeypatch.setattr(app_module.budget_guard, "allows", lambda feature, state: feature in ("memory_summaries", "open_loops"))
    monkeypatch.setattr(app_module, "load_session_messages", lambda username, session_id: [])
    monkeypatch.setattr(app_module, "sync_session_messages", lambda *a, **k: None)
    monkeypatch.setattr(app_module, "save_conversation_turn", lambda username, session_id, messages: saved.append([(m.type, m.content, dict(m.additional_kwargs)) for m in messages]))
    monkeypatch.setattr(app_module, "embed_text", lambda text: None)
    monkeypatch.setattr(app_module, "load_user_facts", lambda username: [])
    monkeypatch.setattr(app_module, "record_turn_counts", count)
    monkeypatch.setattr(app_module, "spawn_background_task", spawn)
    monkeypatch.setattr(app_module.user_activity, "touch_safely", lambda username: None)
    monkeypatch.setattr(app_module.llm_usage, "flush", lambda: None)
    monkeypatch.setitem(app_module.services, "compiled_workflow", Graph())
    app_module.chat_sessions.pop(KEY, None)
    yield SimpleNamespace(voice=voice, saved=saved, counts=counts, kept=kept, remembered=remembered)
    app_module.chat_sessions.pop(KEY, None)


async def turn(on_card=None, question=ASK, **request):
    """Runs one real chat turn and returns its events. `on_card(card, events)` runs the moment the card reaches the page."""
    body = app_module.ChatRequest(question=question, affiliate="HQ", session_id="s3", ab_picks=True, choice_cards=True, **request)
    response = await app_module.secure_chat(body, SimpleNamespace(headers={}, client=None), {"sub": USER})
    events = []

    async def read():
        async for chunk in response.body_iterator:
            for line in str(chunk).splitlines():
                if not line.startswith("data: "):
                    continue
                event = json.loads(line[6:])
                events.append(event)
                if event.get("event") == "ab_pick" and not event.get("closed") and on_card:
                    await asyncio.sleep(0.05)          # let the turn reach its wait
                    on_card(event, events)

    await asyncio.wait_for(read(), 30)
    for _ in range(200):
        if not steering.is_running(KEY):
            break
        await asyncio.sleep(0.02)
    errors = [e for e in events if e.get("title") == "Execution error" or e.get("event") == "error"]
    assert not errors, errors
    return events


def run(coro):
    return asyncio.run(coro)


def of(events, name):
    return [e for e in events if e.get("event") == name]


def tap_reply(text):
    """The tap on the button of the card that holds `text`."""
    def tap(card, events):
        assert choice_cards.answer(USER, card["choice_id"], index=card["replies"].index(text)) == "recorded"
    return tap


def tap_button(index):
    def tap(card, events):
        assert choice_cards.answer(USER, card["choice_id"], index=index) == "recorded"
    return tap


def last_saved_reply(world):
    ai = [m for m in world.saved[-1] if m[0] == "ai"]
    return ai[-1][1]


def test_the_reply_streams_first_then_the_card_goes_up_and_nothing_is_saved_until_a_tap(world):
    seen = {}

    def look(card, events):
        seen["saved_at_the_card"], seen["kinds"] = len(world.saved), [e.get("event") for e in events]
        seen["finals"] = [e["text"] for e in events if e.get("event") == "final_generation"]
        seen["card"] = card
        tap_reply(FIRST)(card, events)

    events = run(turn(look))
    assert seen["saved_at_the_card"] == 0                                             # the turn is waiting: the reply is not saved yet
    assert seen["finals"] == [FIRST]                                                  # the person had already read the first reply in full
    assert seen["kinds"].index("final_generation") < seen["kinds"].index("ab_pick")
    assert sorted(seen["card"]["replies"]) == sorted([FIRST, SECOND]) and seen["card"]["question"] == ab.QUESTION
    assert "live_position" not in seen["card"] and "similarity" not in seen["card"]
    assert [e["text"] for e in of(events, "final_generation")] == [FIRST]
    assert len(world.voice.prompts) == 2 and world.voice.prompts[0] == world.voice.prompts[1]          # the same prompt, written again


def test_picking_the_reply_already_read_keeps_it_and_stores_the_pair(world):
    run(turn(tap_reply(FIRST)))
    assert last_saved_reply(world) == FIRST
    (pair,) = world.kept
    assert (pair["check"], pair["revised"], pair["rejected"], pair["session_id"], pair["asked"]) == (ab.CHECK, FIRST, SECOND, "s3", "")
    assert pair["prompt"] == world.voice.prompts[0] and pair["context"]["message"] == ASK and pair["context"]["chose"] == "read_live"
    for key in ("ab_pick_offered", "ab_pick_chose_live", "ab_pick_saved"):
        assert world.counts[key] == 1, key
    assert "ab_pick_chose_resample" not in world.counts


def test_picking_the_second_reply_replaces_what_is_shown_and_what_is_saved(world):
    events = run(turn(tap_reply(SECOND)))
    assert [e["text"] for e in of(events, "final_generation")] == [FIRST, SECOND]          # the page is told the reply it keeps
    assert last_saved_reply(world) == SECOND
    assert [(p["revised"], p["rejected"], p["context"]["chose"]) for p in world.kept] == [(SECOND, FIRST, "resample")]
    assert world.counts["ab_pick_chose_resample"] == 1 and world.counts["ab_pick_saved"] == 1


@pytest.mark.parametrize("button,key", [(2, "ab_pick_neither"), (3, "ab_pick_skipped")])
def test_neither_and_skip_keep_the_first_reply_and_store_nothing(world, button, key):
    events = run(turn(tap_button(button)))
    assert last_saved_reply(world) == FIRST and world.kept == [] and [e["text"] for e in of(events, "final_generation")] == [FIRST]
    assert world.counts[key] == 1 and "ab_pick_saved" not in world.counts and not of(events, "ab_pick")[0].get("closed")


def test_no_answer_takes_the_card_away_keeps_the_first_reply_and_stores_nothing(world, monkeypatch):
    monkeypatch.setattr(ab, "WAIT_SECONDS", 0.2)
    events = run(turn())
    cards = of(events, "ab_pick")
    assert len(cards) == 2 and "replies" in cards[0] and cards[1] == {"event": "ab_pick", "choice_id": cards[0]["choice_id"], "closed": True}
    assert last_saved_reply(world) == FIRST and world.kept == [] and world.counts["ab_pick_no_tap"] == 1 and choice_cards.waiting_count() == 0


def test_the_pick_is_the_reply_the_rest_of_the_turn_reads(world):
    run(turn(tap_reply(SECOND)))
    ai = [m for m in world.saved[-1] if m[0] == "ai"][-1]
    assert ai[1] == SECOND and app_module.chat_sessions[KEY][-1].content == SECOND
    assert world.remembered == [SECOND]                                               # and what memory is told it said


# ---- the turns it must stay out of ----------------------------------------------------------------------------------------------------------------------

def no_card(world, events, key=None):
    assert not of(events, "ab_pick") and len(world.voice.prompts) == 1 and world.kept == [] and last_saved_reply(world) == FIRST
    assert "ab_pick_offered" not in world.counts and (key is None or world.counts.get(key) == 1)


def test_a_page_from_before_the_card_existed_is_never_asked(world):
    async def go():
        body = app_module.ChatRequest(question=ASK, affiliate="HQ", session_id="s3", choice_cards=True)               # no ab_picks flag
        response = await app_module.secure_chat(body, SimpleNamespace(headers={}, client=None), {"sub": USER})
        return [json.loads(line[6:]) async for chunk in response.body_iterator for line in str(chunk).splitlines() if line.startswith("data: ")]

    events = run(go())
    assert not of(events, "ab_pick") and len(world.voice.prompts) == 1 and last_saved_reply(world) == FIRST


def test_another_account_is_never_sampled(world, monkeypatch):
    monkeypatch.setenv(tp.ACCOUNT_ENV, "someone@else.com")
    no_card(world, run(turn()))


def test_it_is_off_when_the_rate_is_off(world, monkeypatch):
    monkeypatch.setenv(ab.ENV_RATE, "off")
    no_card(world, run(turn()))


def test_a_second_reply_that_is_the_same_reply_is_dropped_and_the_person_sees_one(world):
    world.voice.replies[:] = [FIRST, FIRST + " Good luck!"]
    events = run(turn())
    assert not of(events, "ab_pick") and len(world.voice.prompts) == 2 and world.kept == [] and last_saved_reply(world) == FIRST
    assert world.counts["ab_pick_dropped_alike"] == 1 and "ab_pick_offered" not in world.counts


def test_a_second_reply_that_claims_a_feeling_is_never_put_on_the_card(world):
    world.voice.replies[:] = [FIRST, FELT]
    events = run(turn())
    assert not of(events, "ab_pick") and last_saved_reply(world) == FIRST and world.counts["ab_pick_dropped_check"] == 1


def test_a_first_reply_the_checks_rewrote_is_not_sampled(world):
    world.voice.replies[:] = [FELT, FIRST]                                           # the first draft claims a feeling, so a rewrite replaces it
    events = run(turn())
    assert not of(events, "ab_pick") and "ab_pick_offered" not in world.counts and last_saved_reply(world) == FIRST
    assert len(world.voice.prompts) == 2                                              # the draft and its one rewrite: no third call for a card


def test_a_closing_message_is_never_sampled(world):
    world.voice.replies[:] = ["Anytime. Sleep well, and good luck with legs tomorrow.", SECOND]
    events = run(turn(question="thanks, that helps. goodnight!"))
    assert not of(events, "ab_pick") and len(world.voice.prompts) == 1 and "ab_pick_offered" not in world.counts       # one call: the closing reply passed its own check, and no second one was written


def test_a_turn_under_a_safety_plan_is_never_sampled(world, monkeypatch):
    monkeypatch.setattr(app_module, "effective_risk", lambda state, now: "elevated")
    monkeypatch.setattr(app_module, "remembered_support_people", lambda username: [])
    monkeypatch.setattr(app_module, "remembered_interests", lambda username: [])
    monkeypatch.setattr(app_module, "record_safety_turn", lambda *a, **k: None)
    monkeypatch.setattr(app_module.initiation_utils, "risk_escalated", lambda *a, **k: None)
    events = run(turn(question="today was awful and she cancelled on me again"))
    assert not of(events, "ab_pick") and "ab_pick_offered" not in world.counts and world.kept == []
    assert not [key for key in world.counts if key.startswith("ab_pick")]            # not offered, and not dropped either: it was never tried


# ---- the block in app.py ---------------------------------------------------------------------------------------------------------------------------------

def test_the_block_sits_after_the_reply_is_final_and_before_it_is_built_and_saved():
    source = pathlib.Path(app_module.__file__).read_text(encoding="utf-8").replace("\r\n", "\n")
    final = source.index("yield f\"data: {json.dumps({'event': 'final_generation', 'text': full_response})}\\n\\n\"\n            # Live A/B picks")
    gate = source.index("ab_picks.held_back(", final)
    prepared = source.index("await ab_picks.prepare(", gate)
    registered = source.index("ab_picks.register(username, ab_offer)", prepared)
    streamed = source.index("ab_picks.event_payload(ab_offer)", registered)
    waited = source.index("await ab_picks.wait_for_pick(ab_offer)", streamed)
    closed = source.index("ab_picks.closed_payload(ab_offer)", waited)
    stored = source.index("ab_picks.save, get_db(), username, session_id, ab_offer, ab_outcome", closed)
    swapped = source.index("full_response = own_words = ab_chosen[0]", stored)
    built = source.index("ai_message = stamp(AIMessage(content=full_response))", swapped)
    saved = source.index("await asyncio.to_thread(save_conversation_turn, username, session_id, chat_sessions[history_key])", built)
    assert final < gate < prepared < registered < streamed < waited < closed < stored < swapped < built < saved
    assert "ab_picks: bool = False" in source and "page_can_answer=bool(request.ab_picks) and choice_cards.enabled()" in source
    assert source.count("ab_picks.held_back(") == 1 and source.count("ab_picks.prepare(") == 1
    block = source[gate:prepared]
    # each hold is given the real thing it stands for: a turn the checks rewrote, a reply with something placed in it, a closing message, a safety context
    for given in ("revised=bool(source_type == \"conversational\" and revision_prompt)", "placed=full_response != own_words", "closing=closing_turn,", "risk_active=risk_level != RISK_NONE or safety_plan.active",
                  "tools_used=llm_turn.tools", "cut=reply_was_cut", "page_asked=bool(page_kind_asked)", "attachments=bool(request.attachments or shared_page)"):
        assert given in block, given
