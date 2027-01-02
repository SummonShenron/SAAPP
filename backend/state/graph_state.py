from __future__ import annotations
import os
from typing import List, Any, Optional, Dict, Annotated
from typing_extensions import TypedDict
from backend.models.attachment import Attachment
from langchain_core.messages import BaseMessage
from langgraph.graph import add_messages
import logging

logger = logging.getLogger("SASS Logger")

# THE GRAPH'S CHECKPOINT HOLDS THE STATE, AND THE STATE USED TO HOLD THE WHOLE CONVERSATION. The checkpointer saves the full state after every graph step,
# and add_messages only ever appends, so a long chat's checkpoint grew without limit (one real thread: 3,417 messages, 2.5 MB) and every question read and
# rewrote that many megabytes a dozen times. On a database serving bulk transfers at ~0.1 MB/s that is 25 s per save, minutes per question, and the
# question never finishes. The full transcript is kept (and saved append-only) by app.py; the graph only ever reads the recent end (app.py sends the last
# 10 messages in, and nodes look back a handful at most), so the state keeps a bounded recent window. 0 means no limit.
# 82 (was 40, 2026-11-12): the state must hold at least the window a turn sends word for word, or the reasoner and the tool agent (which read the state) see a shorter conversation than the reply does:
# conversation_summary.HARD_MAX_MESSAGES is 52 since the fold moved to 50 messages, and an Office Hours meeting keeps up to MEETING_MAX_MESSAGES (80) plus the new message. At about 500 characters a message
# that is about 40 KB a checkpoint at most, against the megabytes this cap exists to prevent. A test pins this to stay at or above both.
MAX_STATE_MESSAGES = int(os.getenv("GRAPH_STATE_MAX_MESSAGES", "82"))


def add_and_trim_messages(left, right):
    """add_messages, then only the most recent MAX_STATE_MESSAGES are kept."""
    merged = add_messages(left, right)
    if MAX_STATE_MESSAGES > 0 and len(merged) > MAX_STATE_MESSAGES:
        return merged[-MAX_STATE_MESSAGES:]
    return merged


class GraphState(TypedDict):
    """
    Message-based state for LangGraph streaming.
    Every node receives this state, modifies it, and passes it forward.
    """
    workflowName: str               # single workflow instance identifier
    requestId: str                 # single replay correlation ID for the entire workflow
    messages: Annotated[List[BaseMessage], add_and_trim_messages]    # Recent conversation window (Human + AI), capped at MAX_STATE_MESSAGES
    username: str                   # Authenticated user identity
    session_id: Optional[str]       # Stable per-conversation identifier
    target_scope: List[str]         # Allowed tenant affiliates
    documents: List[Any]            # Retrieved vector + GraphRAG docs
    relevance_grade: str            # yes/no relevance evaluation
    loop_count: int                 # Rewrite loop counter
    original_question: str          # First question before rewrites
    attachment_summaries: List[str] # Summary of user attached content
    image_refs: Optional[List[Dict[str, Any]]]    # photos attached to THIS message ({filename, gridfs_id, content_type}); set by app.py every turn
    generated_images: Optional[List[Dict[str, Any]]]  # pictures Sonic made this turn ({filename, fileId, generated}); app.py shows them under the reply
    coordinator_intent: str         # e.g. "retrieve", "summarize", etc.
    coordinator_plan: List[str]     # ordered list of agents to run
    content_to_format: Optional[str]
    raw_generation: Optional[str]
    code_approval_status: Optional[str]
    drafted_code: Optional[str]
    github_query: str
    github_results: str
    repo: Optional[str]
    pr_number: Optional[int]
    pr_review_status: Optional[str]
    comment_url: Optional[str]
    voice_payload: Optional[Dict[str, Any]]  # Assembled by formatter_node; consumed by build_voice_prompt in app.py
    user_groups: List[str]
    pending_action: Optional[Dict[str, Any]]  # Stores original draft payload
    write_action: Optional[str]               # WRITE_ACTIONS key propose_write_node should draft
    user_decision: Optional[str]              # "approve" | "modify" | "reject"
    modified_details: Optional[Dict[str, Any]] # Overrides if user modified title/body/branches
    last_intent: Optional[str]
    memory_facts: Optional[List[Dict[str, Any]]]  # Persistent facts loaded/saved this turn
    memory_hits: Optional[List[Any]]              # Semantic memory documents retrieved this turn
    rag_mode: Optional[str]                       # "strict" (default) or "open"
    deep_thinking: Optional[bool]                 # raises tool_agent_node's step cap + retry-nudge budget
    code_plan_phase: Optional[str]                # "plan" (read-only turn that ends in submit_plan) | "execute" (an approved plan is carried out) | None (backend/utils/code_plan.py); set fresh each turn
    code_plan_context: Optional[str]              # the approved plan, or the earlier plan to revise, as a prompt block; set fresh each turn
    conversation_summary: Optional[str]           # this conversation's summary of its older messages as a prompt block (backend/utils/conversation_summary.py); set fresh each turn
    history_max: Optional[int]                    # how many recent messages this turn sends word for word (the summary covers the rest); nodes that look back read at most this many
    working_notes: Optional[str]                  # this conversation's working notes as a prompt block (backend/utils/working_state.py), for the tool agent; set fresh each turn
    git_branch: Optional[str]                   # the git branch the person's connected folder is on, as their browser reported it (for commits)
    edit_decisions: Optional[bool]                # the page reports Apply / Decline on a proposed folder change, so the native tool loop may wait for it and continue
    code_followup: Optional[str]                  # "redo" | "followed" when this message follows a coding reply of Sonic's, else None (backend/utils/code_outcomes.py): the cue for proposing a lesson (backend/utils/lesson_proposals.py)
    folder_in_browser: Optional[bool]             # this browser holds the connected folder and may write to it; False on a phone or a second browser, where an edit could not be applied (app.py sets it every turn)
    demo_project: Optional[bool]                  # the shared guest's turn started from a demo card, so the folder tools work on the server's demo project (backend/utils/demo_project.py); set fresh each turn
    research: Optional[bool]                      # this message is marked "Research": longer budget, research tools, and a table of confirmed rows at the end (backend/utils/research.py)
    file_pane: Optional[bool]                     # the page has the file pane beside the chat (it reads the person's own folder), so the show_file tool may be offered (backend/utils/file_view.py)
    choice_cards: Optional[bool]                  # the page can show a choice card and report the answer (POST /api/chat/choice/{id}), so the ask_choice tool may be offered (backend/services/choice_cards.py)
    change_cards: Optional[bool]                # the page can show a calendar-change card (Apply / Decline) and report the press (POST /api/chat/change/{id}/decision), so propose_calendar_change may be offered (backend/services/change_cards.py)
    open_tab_line: Optional[str]               # while they let Sonic look at one tab of their own browser: one line saying so and where (backend/utils/browser_extension.py tab_line)
    muse_line: Optional[str]                    # while their Muse (Meta's assistant) has checked in lately and may be asked: one line saying so (backend/utils/muse_reading.py LINE); empty otherwise
    run_line: Optional[str]                     # a run on their computer this chat is waiting for, or its last one if it failed (backend/services/background_runs.py turn_line); empty otherwise
    write_up_line: Optional[str]                # a write-up of Sonic's this message may be about: one line saying it exists and where (backend/utils/write_ups.py); empty otherwise
    reminder_session: Optional[str]             # the chat a reminder would be posted in, set only when they may have reminders (signed in, with a database): the router can then set one
    reminder_line: Optional[str]                # what code just did with "remind me ..." in this message, for the model writing the reply (backend/utils/reminders.py); empty otherwise
    talk_only_route: Optional[bool]             # a mention of Muse, home Sonnet or a place was the only reason for the tool agent and the message asks for nothing (backend/utils/talk_only.py); set by the router every turn
    talks_asked: Optional[bool]                 # this message looks back at a check-in or the group chat (backend/utils/agent_talks.py), for an admin: answered in conversation from the record
    sonnet_away: Optional[str]                  # while their home Sonnet is set up but its worker is not checking in: one line saying so and when it last did (sonnet_consult.away_line); empty otherwise
    sonnet_line: Optional[str]                  # while an admin's home Sonnet worker has checked in lately: one line saying so (backend/services/sonnet_consult.py LINE); empty otherwise
    cloud_task_ready: Optional[bool]             # this account can start a cloud task (backend/utils/cloud_tasks.py): the named one, with the routine's id and token set
    shared_page_used: Optional[bool]              # a page shared from their own browser is part of this message (backend/utils/browser_extension.py): other people's words
    browser_pane_line: Optional[str]            # while their Browser pane is open: one line saying so and where (backend/services/browser_pane.py); empty otherwise
    runner_cards: Optional[bool]                # the page can show a local-runner check card (Run / Cancel), so the run_local_check tool may be offered (backend/utils/runner_jobs.py)
    runner_id: Optional[str]                      # the computer they picked for checks (ChatRequest.runner_id); None: the server picks (runner_jobs.connected_runner)
    tool_model: Optional[str]                     # "claude" | "sonnet" | "gpt" | "gemini": the person's choice for the tool agent's reasoning steps; None = the server's default
    reply_model: Optional[str]                    # "gemini" | "gpt" | "lite" | "haiku" | "auto": the person's base-model setting this turn; the reasoner runs on Haiku for "haiku" only (models.reasoner_llm_for)
    execute_model: Optional[str]                  # "claude" | "sonnet" | "gpt" | "gemini": the person's choice for the model that carries out an approved plan; None = the same as their Code model
    budget_level: Optional[str]                   # the usage budget guard's level this turn (backend/utils/budget_guard.py)
    insight_answer: Optional[str]                 # Woven into CONVERSATIONAL_PROMPT's {insight} slot
    emotional_state: Optional[Dict[str, Any]]  # {"valence", "intensity", "updated_at", "turns_since", "need", "gist", "positive_peak", "lift_this_turn"} —
    # session-scoped, decaying read of the user's emotional state (see backend/utils/
    # emotion_utils.py); deliberately exempt from reset_transient_state so it survives across
    # topic changes via the checkpointer, which is keyed by session.
    message_mood: Optional[str]                 # what THIS message read as, one word, or None (backend/utils/emotion_utils.py message_mood): saved with their message
    safety_state: Optional[Dict[str, Any]]  # {"level": "acute"|"elevated", "updated_at", "turns_since"} — the crisis/
    # safety level carried through the conversation (backend/utils/safety_utils.py); same deliberate
    # reset_transient_state exemption as emotional_state, so a risky message is not forgotten the next turn.


# def route_user_query(state: GraphState) -> str:
#     """
#     Routes between conversational and retrieval modes.
#     Now uses the latest message instead of state['question'].
#     """
#     query = state["messages"][-1].content.lower().strip()
#     words = query.split()

#     info_markers = [
#         "find", "get", "doc", "pdf", "release",
#         "date", "status", "report", "what",
#         "how do", "how would"
#     ]
#     if any(marker in query for marker in info_markers):
#         return "retrieve_node"

#     conversational_triggers = [
#         "hello", "hi", "hey", "who are you",
#         "clear", "thanks", "thank you",
#         "how are", "how is"
#     ]
#     if any(trigger in query for trigger in conversational_triggers):
#         return "conversational_node"

#     if len(words) > 5:
#         return "retrieve_node"

#     return "retrieve_node"


def route_after_grading(state: GraphState) -> str:
    """
    Routes after grading: generate, rewrite, or fallback.
    Attachments ALWAYS skip rewrite.
    """
    if state.get("attachment_summaries"):
        logger.info("Priority attachment detected — skipping rewrite and routing directly to Generation.")
        return "generate_node"

    if state.get("rag_mode") == "open":
        logger.info("Open RAG mode — skipping strict relevance gate, routing directly to Generation.")
        return "generate_node"

    grade = state.get("relevance_grade")
    loops = state.get("loop_count", 0)

    if grade == "yes":
        logger.info("Documents graded RELEVANT. Routing to Generation.")
        return "generate_node"

    if loops < 2:
        logger.info(f"Documents graded IRRELEVANT (Loop {loops}/2). Routing to Query Rewrite.")
        return "rewrite_query_node"

    logger.warning("Max loops reached, routing to fallback")
    return "fallback_empty"

