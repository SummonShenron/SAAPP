"""Saved facts that name what the message names get a place in the reply, whatever their rank (backend/utils/named_facts.py, memory_utils.fetch_relevant_user_facts).
The real case (2026-11-30): a message mostly about a run named Casey's in passing; the best of sixteen Casey's facts ranked 19th and the reply said it had nothing saved about it.
No database and no model: facts are stored in a temporary folder and the embedding is faked."""
from types import SimpleNamespace

import pytest

from backend.utils import memory_utils
from backend.utils import named_facts as nf

QUESTION = "going out for the run anyway even though i dont want to. still nothing from caseys, no idea when theyll get back to me"
RUN = "Jack runs most mornings and finds the first mile hard when he is tired."
SLEEP = "Jack has been sleeping badly before early runs."
SHOES = "Jack bought new running shoes in October."
MORNING = "Jack prefers to run before work in the cold."
GOAL = "Jack wants to run a half marathon next spring."
CASEY_ROLE = "Jack interviewed for a software engineer role in the AI Center of Excellence at Casey's."
CASEY_ONSITE = "Jack finished the four-round onsite at Casey's on Monday, November 16."
CASEY_OLD = "Jack missed an earlier interview at Casey's and tried to reschedule it."
VECTORS = {
    QUESTION: [1.0, 0.0],
    "going out for the run anyway": [1.0, 0.0],
    RUN: [0.99, 0.1], SLEEP: [0.98, 0.15], SHOES: [0.97, 0.2], MORNING: [0.96, 0.25], GOAL: [0.95, 0.3],
    CASEY_ROLE: [0.3, 0.95], CASEY_ONSITE: [0.25, 0.97], CASEY_OLD: [0.2, 0.98],          # far from the run-shaped message: they lose every one of the five slots
}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(memory_utils, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(memory_utils, "get_db", lambda: None)
    monkeypatch.setattr(memory_utils, "embed_text", lambda text: VECTORS.get(text.strip(), [0.0, 0.1]))
    yield


def _store(*texts, category="goal"):
    for text in texts:
        memory_utils.save_user_fact("jack", text, category=category)


def _all():
    _store(RUN, SLEEP, SHOES, MORNING, GOAL)
    _store(CASEY_ROLE, CASEY_ONSITE, CASEY_OLD, category="career")


def _fact(text, active=True):
    return SimpleNamespace(fact=text, active=active)


# ---- the real case through the lookup ----------------------------------------------------------------------------------------------------------

def test_a_name_mentioned_in_passing_brings_its_facts_although_they_rank_last():
    _all()
    counts = {}
    block = memory_utils.fetch_relevant_user_facts("jack", QUESTION, limit=5, counts=counts)
    assert RUN in block                                                       # the ranking itself is unchanged
    assert CASEY_ROLE in block and CASEY_ONSITE in block                      # the two best facts that name it
    assert CASEY_OLD not in block                                             # at most FACTS_PER_NAME
    assert "THEY NAMED Casey: " in block and "never say you have nothing saved about it" in block
    assert counts == {"memory_mentioned_facts": 1}


def test_without_the_name_nothing_is_added_and_nothing_is_counted():
    _all()
    counts = {}
    block = memory_utils.fetch_relevant_user_facts("jack", "going out for the run anyway", limit=5, counts=counts)
    assert "Casey" not in block and "THEY NAMED" not in block and counts == {}


def test_a_named_fact_already_in_the_five_is_not_counted_as_added():
    _all()
    counts = {}
    block = memory_utils.fetch_relevant_user_facts("jack", QUESTION, limit=20, counts=counts)
    assert CASEY_ROLE in block and "THEY NAMED Casey" in block and counts == {}


# ---- which words are names -----------------------------------------------------------------------------------------------------------------------

def test_names_come_from_the_middle_of_a_sentence_and_skip_days_months_and_the_assistant():
    facts = [_fact("Jack met Priya at Casey's on Monday in November."), _fact("Jack asked Sonic about it."), _fact("Priya works nights.")]
    names = nf.vocabulary(facts)
    assert "casey" in names and "priya" in names
    assert "monday" not in names and "november" not in names and "sonic" not in names
    assert names["casey"] == "Casey"


def test_a_name_in_a_large_share_of_facts_says_too_little():
    facts = [_fact(f"Every day Jack works on thing {i} with Robin.") for i in range(10)] + [_fact(f"Once Jack saw Quinn at the park {i}.") for i in range(1)] + [_fact(f"Plain fact {i}.") for i in range(30)]
    names = nf.vocabulary(facts)                                              # 10 of 41 facts name Robin: more than COMMON_SHARE
    assert "robin" not in names and "quinn" in names


def test_inactive_facts_neither_name_nor_count():
    assert nf.vocabulary([_fact("Jack met Priya once.", active=False)]) == {}
    facts = [_fact("Jack met Priya once.", active=False), _fact("Jack likes Priya's cooking.")]
    chosen, _ = nf.pick("priya called", facts)
    assert chosen == [facts[1]]


def test_the_message_may_be_lowercase_possessive_or_typographic():
    names = {"casey": "Casey", "priya": "Priya"}
    assert nf.named_in("still nothing from caseys", names) == ["casey"]       # people drop the apostrophe
    assert nf.named_in("still nothing from casey's", names) == ["casey"]
    assert nf.named_in("still nothing from Casey’s", names) == ["casey"]
    assert nf.named_in("priya and casey both called", names) == ["priya", "casey"]      # in the order the message uses them


def test_an_everyday_word_counts_only_with_a_capital():
    names = {"will": "Will", "hope": "Hope"}
    assert nf.named_in("i will go and i hope so", names) == []
    assert nf.named_in("Will said Hope is coming", names) == ["will", "hope"]
    assert nf.named_in("Will's car broke", names) == ["will"]


def test_at_most_three_names_and_two_facts_each_best_first():
    names = {k: k.title() for k in ("ann", "bea", "cal", "dee")}
    assert nf.named_in("ann bea cal dee", names) == ["ann", "bea", "cal"]
    ranked = [_fact(f"Jack saw Ann at place {i}.") for i in range(4)] + [_fact(f"Plain fact {i}.") for i in range(80)]     # filler, so Ann is not in too large a share
    chosen, shown = nf.pick("ann again", ranked)
    assert chosen == ranked[:nf.FACTS_PER_NAME] and shown == ["Ann"]


def test_one_fact_naming_two_things_is_given_once():
    both = _fact("Jack met Priya at Casey's.")
    chosen, shown = nf.pick("priya and casey's", [both, _fact("Jack and Priya cook.")])
    assert chosen.count(both) == 1 and shown == ["Priya", "Casey"]


def test_nothing_named_gives_nothing():
    assert nf.pick("just tired today", [_fact("Jack met Priya at Casey's.")]) == ([], [])
    assert nf.note([]) == ""


def test_the_reply_passes_its_turn_counters_and_the_counter_is_known():
    from pathlib import Path

    from backend.utils import self_counters

    app_source = (Path(__file__).resolve().parents[2] / "app.py").read_text(encoding="utf-8")
    assert "messages=chat_sessions[history_key], counts=turn_counts, shown=facts_shown))" in app_source and "ai_message.additional_kwargs[recent_facts.MARK] = facts_shown[:recent_facts.MARK_MAX]" in app_source
    assert "memory_mentioned_facts" in self_counters._PLAIN_KEYS
