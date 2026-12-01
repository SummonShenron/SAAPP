"""What the last few messages bring to the saved facts (backend/utils/recent_facts.py, named_facts.pick_earlier, memory_utils.fetch_relevant_user_facts): a name said a message or two ago, and the
facts the last replies were given, on a short follow-up. No database and no model: facts are stored in a temporary folder and the embedding is faked. The text is made up."""
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from backend.utils import memory_utils
from backend.utils import named_facts as nf
from backend.utils import recent_facts as rf

RUN = "Jack runs most mornings and finds the first mile hard when he is tired."
SLEEP = "Jack has been sleeping badly before early runs."
SHOES = "Jack bought new running shoes in October."
MORNING = "Jack prefers to run before work in the cold."
GOAL = "Jack wants to run a half marathon next spring."
CASEY_ROLE = "Jack interviewed for a software engineer role in the AI Center of Excellence at Casey's."
CASEY_ONSITE = "Jack finished the four-round onsite at Casey's on Monday, November 16."
PRIYA = "Jack's friend Priya is moving to Denver in January."
FOLLOW_UP = "any guess when ill hear back"
LONG = "i went for the run anyway and it was cold and slow but i kept going the whole way and honestly i feel a lot better now than i did before i left the house"
FAR = [0.2, 0.98]
VECTORS = {
    FOLLOW_UP: [1.0, 0.0], LONG: [1.0, 0.0], "did they reply yet": [1.0, 0.0], "priya called": [1.0, 0.0],
    RUN: [0.99, 0.1], SLEEP: [0.98, 0.15], SHOES: [0.97, 0.2], MORNING: [0.96, 0.25], GOAL: [0.95, 0.3],
    CASEY_ROLE: FAR, CASEY_ONSITE: [0.25, 0.97], PRIYA: [0.1, 0.99],                # far from every question: never in the five by meaning
}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(memory_utils, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(memory_utils, "get_db", lambda: None)
    monkeypatch.setattr(memory_utils, "embed_text", lambda text: VECTORS.get(text.strip(), [0.0, 0.1]))
    for text in (RUN, SLEEP, SHOES, MORNING, GOAL):
        memory_utils.save_user_fact("jack", text, category="goal")
    for text in (CASEY_ROLE, CASEY_ONSITE):
        memory_utils.save_user_fact("jack", text, category="career")
    memory_utils.save_user_fact("jack", PRIYA, category="relationship")
    yield


def _ids(*texts):
    by_text = {f.fact: f.id for f in memory_utils.load_user_facts("jack")}
    return [by_text[t] for t in texts]


def _lookup(question, messages, **kwargs):
    counts, shown = {}, []
    block = memory_utils.fetch_relevant_user_facts("jack", question, limit=5, messages=messages + [HumanMessage(content=question)], counts=counts, shown=shown, **kwargs)
    return block, counts, shown


# ---- a name said a message or two ago ---------------------------------------------------------------------------------------------------------

def test_a_name_from_an_earlier_message_brings_one_fact_on_a_short_follow_up():
    block, counts, _ = _lookup(FOLLOW_UP, [HumanMessage(content="still nothing from caseys"), AIMessage(content="made up")])
    assert CASEY_ONSITE in block and CASEY_ROLE not in block                  # one fact for an earlier name: the better ranked of the two
    assert "EARLIER IN THIS CONVERSATION THEY MENTIONED Casey" in block and counts.get("memory_earlier_facts") == 1


def test_a_long_message_says_what_it_is_about_itself():
    block, counts, _ = _lookup(LONG, [HumanMessage(content="still nothing from caseys"), AIMessage(content="made up")])
    assert "Casey" not in block and "memory_earlier_facts" not in counts


def test_a_follow_up_that_names_something_itself_does_not_reach_back():
    block, counts, _ = _lookup("priya called", [HumanMessage(content="still nothing from caseys"), AIMessage(content="made up")])
    assert PRIYA in block and "Casey" not in block and "memory_earlier_facts" not in counts


def test_only_the_last_few_messages_count():
    old = [HumanMessage(content="still nothing from caseys")] + [HumanMessage(content=f"filler {i}") for i in range(rf.EARLIER_MESSAGES)]
    block, counts, _ = _lookup(FOLLOW_UP, old)
    assert "Casey" not in block and "memory_earlier_facts" not in counts


def test_the_current_message_is_not_counted_as_an_earlier_one():
    msgs = [HumanMessage(content="a"), HumanMessage(content="b"), HumanMessage(content=FOLLOW_UP)]
    assert rf.earlier_texts(msgs, FOLLOW_UP) == ["b", "a"]
    assert rf.earlier_texts(msgs, LONG) == []


def test_earlier_names_skip_what_this_message_named_and_what_is_already_given():
    facts = [SimpleNamespace(fact="Jack met Priya at Casey's.", active=True), SimpleNamespace(fact="Jack and Priya cook.", active=True)] + [SimpleNamespace(fact=f"Plain {i}.", active=True) for i in range(60)]
    chosen, shown = nf.pick_earlier(["priya and casey's"], facts, already=[facts[0]], skip=["Casey"])
    assert shown == ["Priya"] and chosen == [facts[1]]
    names = [f"Zed{c}" for c in "abc"]
    many = [SimpleNamespace(fact=f"Jack knows {n}.", active=True) for n in names] + [SimpleNamespace(fact=f"Plain {i}.", active=True) for i in range(80)]
    assert len(nf.pick_earlier([" ".join(names).lower()], many)[1]) == nf.EARLIER_NAMES


# ---- the facts the last replies were given --------------------------------------------------------------------------------------------------------

def test_a_short_follow_up_keeps_the_facts_the_last_reply_was_given():
    reply = AIMessage(content="made up", additional_kwargs={rf.MARK: _ids(CASEY_ROLE, CASEY_ONSITE)})
    block, counts, shown = _lookup("did they reply yet", [HumanMessage(content="made up"), reply])
    assert CASEY_ROLE in block and CASEY_ONSITE in block and counts.get("memory_carried_facts") == 1
    assert set(shown).isdisjoint(_ids(CASEY_ROLE, CASEY_ONSITE))           # carried, not marked again: a chain of short messages lets them go


def test_a_long_message_carries_nothing():
    reply = AIMessage(content="made up", additional_kwargs={rf.MARK: _ids(CASEY_ROLE)})
    block, counts, _ = _lookup(LONG, [HumanMessage(content="made up"), reply])
    assert CASEY_ROLE not in block and "memory_carried_facts" not in counts


def test_only_the_last_two_replies_and_at_most_three_facts_most_recent_first():
    older = AIMessage(content="made up", additional_kwargs={rf.MARK: ["old"]})
    mid = AIMessage(content="made up", additional_kwargs={rf.MARK: ["m1", "m2"]})
    last = AIMessage(content="made up", additional_kwargs={rf.MARK: ["l1", "l2", "m1"]})
    assert rf.carried_ids([older, HumanMessage(content="x"), mid, HumanMessage(content="y"), last], "ok") == ["l1", "l2", "m1"]
    assert rf.carried_ids([older, HumanMessage(content="x"), mid], "ok") == ["m1", "m2", "old"]
    assert rf.carried_ids([last], LONG) == [] and rf.carried_ids([last], "") == []
    one = lambda fact_id: AIMessage(content="made up", additional_kwargs={rf.MARK: [fact_id]})
    assert rf.carried_ids([one("old"), HumanMessage(content="x"), one("m1"), HumanMessage(content="y"), one("l1")], "ok") == ["l1", "m1"]      # the reply three back is not carried, though the cap has room


def test_a_fact_that_is_gone_or_inactive_is_not_carried():
    gone = AIMessage(content="made up", additional_kwargs={rf.MARK: ["no-such-id"]})
    _, counts, _ = _lookup("did they reply yet", [gone])
    assert "memory_carried_facts" not in counts
    facts = memory_utils.load_user_facts("jack")
    casey = next(f for f in facts if f.fact == CASEY_ROLE)
    casey.active = False
    memory_utils.save_user_facts("jack", facts)
    block, counts, _ = _lookup("did they reply yet", [AIMessage(content="made up", additional_kwargs={rf.MARK: [casey.id]})])
    assert CASEY_ROLE not in block and "memory_carried_facts" not in counts
    assert rf.carried_ids([AIMessage(content="x", additional_kwargs={rf.MARK: [5, None, "ok-id"]})], "ok") == ["ok-id"]


def test_the_reply_is_told_what_it_was_given_for_the_question():
    block, _, shown = _lookup(FOLLOW_UP, [])
    assert shown and set(shown) <= set(_ids(RUN, SLEEP, SHOES, MORNING, GOAL)) and len(shown) == len(set(shown))


def test_the_mark_is_saved_with_the_conversation_and_the_counters_are_known():
    from backend.utils import app_utils as au
    from backend.utils import self_counters

    back = au._deserialize_messages(au._serialize_messages([AIMessage(content="made up", additional_kwargs={rf.MARK: ["a1", "b2"]})]))[0]
    assert back.additional_kwargs[rf.MARK] == ["a1", "b2"]
    assert {"memory_earlier_facts", "memory_carried_facts"} <= set(self_counters._PLAIN_KEYS)
