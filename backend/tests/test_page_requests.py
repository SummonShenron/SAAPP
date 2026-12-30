"""Pages Sonic writes for the panel beside the chat (backend/utils/page_requests.py): when a message asks for one, the room the reply gets, and keeping old page code out of history and memory notes."""
import asyncio
import pathlib

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from backend.utils import app_utils, page_requests as pages, placement, self_counters, shape_stories
from backend.utils.agent_utils import looks_like_edit_request

ROOT = pathlib.Path(__file__).resolve().parents[2]


def page(title="Spend by month", body="<p>x</p>"):
    return f"<!doctype html>\n<html><head><title>{title}</title><style>body{{margin:0}}</style></head>\n\n<body>{body}{'<i>pad</i>' * 40}</body></html>"


def reply(source, lead="Here it is."):
    return f"{lead}\n\n```html\n{source}\n```\n\nWant it changed?"


@pytest.mark.parametrize("message", [
    "make me a chart of these numbers: 3, 5, 9",
    "can you build me an html page with a countdown",
    "draw a diagram of how a request flows",
    "give me an svg of a sun",
    "plot this as a bar chart",
    "put that in a graph",
    "make me a little tip calculator",
    "chart my spending by month",
    "can you visualize these results",
    "show me a mockup of a settings screen",
])
def test_asking_for_a_page_or_chart(message):
    assert pages.kind(message, []) == pages.NEW


@pytest.mark.parametrize("message", [
    "how are you doing",
    "what's on the front page of the news",
    "add a chart to the app",
    "build a graph component in Chart.tsx",
    "can you show me how the memory graph works",
    "make me feel better",
    "write up what we decided",
    "make the bars blue",
    "",
])
def test_other_messages_are_left_alone(message):
    assert pages.kind(message, [HumanMessage(content="hi"), AIMessage(content="hello")]) is None


def test_a_change_is_only_a_change_when_the_last_reply_wrote_a_page():
    history = [HumanMessage(content="chart it"), AIMessage(content=reply(page()))]
    for message in ("make the bars blue", "can you add a title", "switch it to a pie", "darker please, and bigger labels"):
        assert pages.kind(message, history) == pages.CHANGE, message
        assert pages.kind(message, history + [HumanMessage(content=message)]) == pages.CHANGE, "the app's list already holds the new message"
    assert pages.kind("thanks, that is perfect", history) is None
    assert pages.kind("make " + "very " * 70 + "sure", history) is None, "a long message is not a tweak"
    assert pages.kind("make the title bigger in the app", history) is None, "their project, not the page"
    later = history + [HumanMessage(content="ok"), AIMessage(content="No problem.")]
    assert pages.kind("make the bars blue", later) is None


@pytest.mark.parametrize("message", [
    "make me an html page with a countdown",
    "can you make me a little web page for splitting a bill",
    "build me a tip calculator",
    "create an html page that lists the planets",
    "make a color chart of the planets in the chat",
])
def test_a_page_for_the_panel_is_not_a_change_to_the_folder(message):
    assert pages.for_the_panel(HumanMessage(content=message), [HumanMessage(content=message)])
    assert pages.kind(message, [HumanMessage(content=message)], folder=True) == pages.NEW


@pytest.mark.parametrize("message", [
    "build me a settings page",                          # their app
    "make me an html page and save it to my folder",
    "create index.html with a chart",
    "make the dashboard darker",
    "change the header text",
])
def test_work_on_their_project_stays_an_edit(message):
    assert not pages.for_the_panel(message, [HumanMessage(content=message)])


def test_changing_the_page_just_written_is_not_a_folder_edit():
    history = [HumanMessage(content="chart it"), AIMessage(content=reply(page())), HumanMessage(content="change the title color")]
    assert looks_like_edit_request(history), "it reads as an edit, which is why it needs saying"
    assert pages.for_the_panel("change the title color", history)
    assert pages.kind("change the title color", history, folder=True) == pages.CHANGE
    assert not pages.for_the_panel("add it to my folder", history[:-1] + [HumanMessage(content="add it to my folder")])


def test_an_edit_to_the_folder_gets_no_page_rule_only_where_there_is_a_folder():
    message = "update the dashboard layout, make the chart bigger"
    messages = [HumanMessage(content=message)]
    assert looks_like_edit_request(messages)
    assert pages.kind(message, messages, folder=True) is None
    assert pages.kind(message, messages) == pages.NEW


def test_the_tool_agent_does_not_require_an_edit_for_a_panel_page():
    source = (ROOT / "backend" / "services" / "agent_workflow.py").read_text(encoding="utf-8")
    assert source.count("page_requests.for_the_panel(") == 2
    assert 'and not page_requests.for_the_panel(state["messages"][-1], state["messages"])' in source
    assert 'and not page_requests.for_the_panel(latest_message_content, state.get("messages", [])))' in source


def test_only_a_whole_page_counts():
    assert pages.has_page(reply(page()))
    assert pages.has_page(reply("<svg viewBox='0 0 1 1'>" + "<circle r='1'/>" * 40 + "</svg>"))
    assert pages.has_page(AIMessage(content=reply(page())))
    assert not pages.has_page("```html\n<div class='a'>a snippet</div>\n```")
    assert not pages.has_page("```html\n<svg viewBox='0 0 8 8'><circle r='4'/></svg>\n```"), "a small icon is a snippet, though it starts like a page"
    assert not pages.has_page("```html\n<div>" + "x" * 900 + "</div>\n```"), "a long piece of a page is code being discussed"
    assert not pages.has_page("```python\n" + "print(1)\n" * 90 + "```")
    assert not pages.has_page("```html\n" + page()), "a block that never closed"
    assert not pages.has_page(page()), "not in a block"


def test_a_page_is_replaced_by_one_line_that_names_it():
    text = reply(page("A <b>big</b>\n chart")) + "\n\n```py\nx = 1\n```\n\n" + reply(page(title=""), lead="Another.")
    out = pages.without_pages(text)
    assert "<!doctype" not in out and "<i>pad</i>" not in out
    assert '(An HTML page titled "A big chart" was written here. Its code is left out of this copy.)' in out
    assert "(An HTML page was written here. Its code is left out of this copy.)" in out
    assert out.startswith("Here it is.") and "x = 1" in out and out.endswith("Want it changed?")
    assert pages.without_pages("no page") == "no page" and pages.without_pages(None) == ""


def test_only_the_newest_page_stays_in_the_history_and_only_for_a_while():
    old, new = AIMessage(content=reply(page("Old one"))), AIMessage(content=reply(page("New one")))
    history = [HumanMessage(content="a"), old, HumanMessage(content="b"), new]
    text = app_utils.format_history_as_text(history)
    assert '<title>New one</title>' in text and "<title>Old one</title>" not in text
    assert 'titled "Old one" was written here' in text
    assert old.content == reply(page("Old one")), "the saved message is not touched"
    for _ in range(2):
        history += [HumanMessage(content="c"), AIMessage(content="sure")]
    assert "<title>New one</title>" in app_utils.format_history_as_text(history)
    history += [HumanMessage(content="d"), AIMessage(content="sure")]
    assert "<title>New one</title>" not in app_utils.format_history_as_text(history)


def test_a_memory_note_is_written_without_page_code(monkeypatch):
    seen = {}

    async def fake_summary(question, answer, previous_reply="", known_text="", report=None):
        seen.update(answer=answer, previous=previous_reply)
        return None

    monkeypatch.setattr(app_utils, "summarize_turn", fake_summary)
    monkeypatch.setattr(app_utils, "_known_vocabulary", lambda username: "")
    asyncio.run(app_utils.index_conversation_turn(object(), "someone", "chart it", reply(page()), "s", previous_reply=reply(page("Before"))))
    assert "<!doctype" not in seen["answer"] and "Spend by month" in seen["answer"]
    assert "<!doctype" not in seen["previous"] and "Before" in seen["previous"]


def test_the_rules_say_what_the_panel_needs():
    for kind in (pages.NEW, pages.CHANGE):
        text = pages.block(kind)
        for needed in ("single ```html block", "Nothing can be loaded from the internet", "inline SVG", "scripts OFF", "prefers-color-scheme", "overrides any rule about keeping the reply short", "answer normally and write no page"):
            assert needed in text, (kind, needed)
    assert pages.block(pages.NEW).lstrip().startswith("PAGE REQUEST") and pages.block(pages.CHANGE).lstrip().startswith("PAGE CHANGE")
    assert "WHOLE page again" in pages.block(pages.CHANGE)


def test_a_short_reply_voice_gets_room_for_a_page_and_keeps_its_own_limit_otherwise():
    from backend.models import claude_llm, models

    models._lite_stream_llms.pop("claude-test:page", None)
    voice = claude_llm.ClaudeLLM(model_name="claude-test", fallback=None, max_tokens=2000, voice_shape=True, voice_tail="voice")
    voice._chat = object()
    roomy = models.with_page_room(voice)
    assert roomy is not voice and roomy.max_tokens == pages.PAGE_ROOM_TOKENS and voice.max_tokens == 2000
    assert roomy._chat is None and voice._chat is not None, "the new limit needs a client of its own"
    assert (roomy.voice_shape, roomy.voice_tail, roomy.model_name) == (True, "voice", "claude-test")
    assert models.with_page_room(voice) is roomy
    assert models.with_page_room(models.stream_llm) is models.stream_llm
    already = claude_llm.ClaudeLLM(model_name="claude-big", fallback=None, max_tokens=pages.PAGE_ROOM_TOKENS)
    assert models.with_page_room(already) is already
    models._lite_stream_llms.pop("claude-test:page", None)


def test_words_placed_in_a_reply_never_land_inside_a_code_block():
    text = reply(page(), lead="```html\nfirst\n\nstill code\n```")
    placed = placement.after_first_paragraph(text, "A line of my own.")
    assert placed.startswith("```html\nfirst\n\nstill code\n```\n\nA line of my own.\n\n```html")
    only_block = "```html\n" + page() + "\n```"
    assert placement.after_first_paragraph(only_block, "Mine.") == only_block + "\n\nMine."
    assert placement.after_first_paragraph("One.\n\nTwo.", "Mine.") == "One.\n\nMine.\n\nTwo."
    told = shape_stories.insert_story(only_block, {"story": "I did a thing once.", "spoken": "I did a thing once."}, bridge=False)
    assert told.startswith(only_block), "the page is whole"


def test_the_turn_is_wired_and_counted():
    source = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'page_kind_asked = None if (risk_level != RISK_NONE or username == "guest_bty") else page_requests.kind(' in source
    assert 'chat_sessions[history_key], folder=folder_usable_here)' in source
    asked = source.index("prompt = prompt + page_requests.block(page_kind_asked)")
    assert asked < source.index("tier, tier_reason = reply_tier.pick(")
    assert source.index("turn_llm = with_page_room(turn_llm)") < source.index("token_stream = turn_llm.astream(curiosity_chat.placed(prompt, curiosity_words))")
    assert source.index("written_tier = reply_tier.STANDARD") < source.index("turn_llm = with_page_room(turn_llm)"), "the tier is read before the model is swapped for the roomy one"
    assert "source_type in REWARD_EVAL_SOURCE_TYPES and not (page_kind_asked and page_requests.has_page(full_response))" in source
    claim = source.index("if claim_check.unbacked_edit_claim(full_response, llm_turn.tools):")
    assert "if not (page_kind_asked and page_requests.has_page(full_response)):" in source[claim - 200: claim]
    assert 'tally(turn_counts, "page_asked")' in source and 'tally(turn_counts, "page_written")' in source
    assert {"page_asked", "page_written"} <= set(self_counters.KEYS)
