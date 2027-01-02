import asyncio
import hmac
import os
import copy
import datetime
import json
import sys
import base64
import subprocess
import traceback
import time
import urllib.parse
import re
from gridfs import GridFSBucket
from bson import ObjectId, errors
from fastapi import FastAPI, HTTPException, UploadFile, File, Header, Query, Form, Request, Depends, BackgroundTasks, status, Response, Body
from typing import List, Dict, Any, Optional
import uuid
import traceback
import erragent
from gridfs import GridFS
from bson.objectid import ObjectId
from datetime import datetime, timezone
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse, RedirectResponse
from pydantic import BaseModel, Field
from motor.motor_asyncio import AsyncIOMotorGridFSBucket
from backend.models.models import reasoner_llm_for, llm, get_stream_llm, get_lite_stream_llm, get_haiku_stream_llm, get_top_stream_llm, haiku_reply_available, lite_prompt, with_page_room, lite_reply_available, claude_available, sonnet_available, openai_available
from backend.models.attachment import Attachment
from backend.services.github_service import (
    process_pr_summary, verify_and_store_github_token, GitHubTokenRejected, GitHubUnreachable,
)
from backend.utils.secret_utils import SecretStorageNotConfigured
from backend.utils.webhook_utils import repeated_delivery, verify_github_signature
from backend.utils.github_audit import audit_github_token_use
# Modernized LangChain Imports
# SAAPP upgraded model coding capabilities active
from langchain_core.documents import Document
from langchain_core.messages import HumanMessage, AIMessage, SystemMessage
from langchain_community.vectorstores import Chroma
from backend.components.constraints import (
    format_docs,
    build_voice_prompt,
    GROUNDING_BLOCKS,
    KB_STRICT_GROUNDING,
    get_affiliate_override,
    IMAGE_RENDERING_NOTE_TEMPLATE,
)
from backend.services.search import discover_workspace_documents
from local_function_app.function_app import run_ingestion_pipeline, HOT_FOLDER_DIR
from backend.state.graph_state import GraphState
from backend.services import steering, steer_files
from backend.services import git_import
from backend.services import git_commit as git_commit_service
from backend.utils.app_utils import (
    save_conversation_turn,
    load_user_conversations,
    save_user_conversations,
    load_user_conversation,
    load_user_conversation_page,
    list_user_conversation_summaries,
    rename_user_conversation,
    paginate_messages,
    load_session_messages,
    sync_session_messages,
    DEFAULT_CONVERSATION_PAGE_SIZE,
    MAX_CONVERSATION_PAGE_SIZE,
    delete_user_conversation,
    format_history_as_text,
    chat_sessions,
    fetch_relevant_corrections,
    save_correction,
    extract_target_repo,
    resolve_app_ingest_repo,
    validate_app_ingest_identity,
    pick_repo_from_metadata,
    resolve_target_repo,
    index_conversation_turn,
    collect_kb_images
)
from backend.utils.attachment_utils import attachments_earlier_in, copy_chat_photo, delete_session_attachments, earlier_attachments_block, ingest_doc_to_session, process_chat_attachments
from backend.utils import progress_notes as progress_notes_utils
from backend.utils import agent_channel, agent_talks, checkin_tools, checkins, cloud_tasks, curiosity_chat, curiosity_file, muse_checkins, muse_link, peer_asks, shared_ledger, sonnet_access, sonnet_link
from backend.services import sonnet_consult
from backend.services import agent_channel_service, checkin_service, muse_ask, muse_checkin_service, peer_ask_service
from backend.utils import sonic_folder as sonic_folder_utils
from backend.utils import training_pairs, ab_picks, training_ratings
from backend.utils import memory_milestones
from backend.utils import turn_tokens
from backend.utils import conversation_search
from backend.utils import http_hosts as http_hosts_utils
from backend.utils import browser_extension
from backend.services import tab_look
from backend.utils import api_collection as api_collection_utils
from backend.utils import conversation_edit
from backend.utils import conversation_fork
from backend.utils.stored_file_access import can_read_stored_file, first_readable
from backend.utils import document_purge
from backend.utils.docx_writer import DOCX_MIME, render_docx, validate_document
from backend.utils.docx_edit import DocxEditError, apply_edits as apply_docx_edits
from backend.utils.memory_utils import (
    fetch_relevant_user_facts,
    fetch_goal_nudge_context,
    load_user_facts,
    delete_user_fact,
    effective_confidence,
    fact_for_state,
    linked_fact_summaries,
    unlink_user_facts,
    edit_user_fact,
    FactEditError,
)
from backend.services.memory_compaction import compact_user_memory, compact_meta_memory
from backend.services.memory_search import context_query_for, recall_as_background, recall_with_second_look, tally_background_recall, tally_recall
from backend.services.local_workspace import (
    apply_sync as apply_local_workspace_sync,
    StaleUpload as LocalWorkspaceStaleUpload,
    clear_workspace as clear_local_workspace,
    is_guest_username,
    read_runner_text,
    runner_folder_paths,
    workspace_status as local_workspace_status,
)
from backend.utils.agent_utils import is_stale_capability_denial, scrub_stale_capability_denials
from backend.utils.embedding_utils import embed_text
from backend.utils import relevant_findings
from backend.utils import recent_facts
from backend.utils import after_ladder
from backend.utils import citation_media
from backend.utils import applied_changes
from backend.utils import edit_landing
from backend.utils import process_info
from backend.utils import recurring_struggles
from backend.utils import revision_reasons
from backend.utils import material_use
from backend.utils import corrections as corrections_utils
from backend.utils import note_fix as note_fix_utils
from backend.utils import wonder_list as wonder_list_utils
from backend.utils import goal_guard
from backend.utils import timeline as timeline_utils
from backend.utils import flat_answer, low_moves, reply_bans
from backend.utils import support_choice as support_choice_utils
from backend.utils import credits
from backend.services import payments
from backend.utils.emotion_utils import HEAR_YOU_GAP, NEGATIVE_VALENCES, build_emotional_context, effective_intensity, energy_tier, note_mood, own_material_tier, quick_update
from backend.utils.encouragement_utils import (
    ENCOURAGEMENT_MARK, build_encouragement_block, build_encouragement_revision_prompt, encouragement_reply_issue,
    select_encouragement,
)
from backend.utils.relatable_utils import RELATABLE_MARK, build_relatable_block, entry_vectors, mentions_itself, recently_offered, select_relatable
from backend.utils.relatable_utils import place_mode as relatable_place_mode
from backend.components.sonic_profile import INTERESTS as RELATABLE_INTERESTS, RELATABLE as RELATABLE_LINES
from backend.utils import takes as takes_utils
from backend.utils.emotion_checks import reply_body as identity_checks_body
from backend.utils import placement
from backend.utils import practice_tab_placement
from backend.utils import page_requests
from backend.utils.self_observations import asks_about_itself, build_self_knowledge_block, observations_for_turn
from backend.utils import situation_facts as situation_facts_utils, substance_note, voice_review
from backend.utils.emotion_checks import RECYCLE_WINDOW, earlier_ai_replies, emotional_reply_issue, build_emotional_revision_prompt, opened_with_hear_you
from backend.utils.wrapup_utils import is_closing_message, CLOSING_DIRECTIVE, closing_reply_issue, build_closing_revision_prompt
from backend.utils.identity_checks import identity_reply_issue, build_identity_revision_prompt
from backend.utils.self_counters import new_turn_counts, record_turn_counts, revision_kind, tally
from backend.utils.safety_utils import (
    effective_risk, plan_safety_turn, build_safety_revision_prompt, remembered_support_people, remembered_interests, CRISIS_RESOURCE_LINE, RISK_NONE,
    has_crisis_resource, record_safety_turn,
)
from backend.utils.outage_utils import handle_failed_turn, in_crisis
from backend.utils.safety_utils import KIND_OUTAGE_FALLBACK, log_safety_event
from backend.utils.safety_stats import fetch_recent_events, summarize_safety_events
from backend.utils.admin_utils import is_global_admin
from backend.utils.sonic_health import build_sonic_health
from backend.utils.self_observations import (
    approve as approve_observation_doc, list_observations, reflect as reflect_observations, retire as retire_observation_doc,
)
from backend.utils.example_questions import build_example_questions, build_welcome_cards, gather_example_inputs
from backend.components.sonic_profile import SONIC_PROFILE
from backend.utils.time_utils import build_time_context, local_today, sent_at, stamp
from backend.utils import compaction_meter
from backend.utils import open_loops as open_loops_utils
from backend.services import follow_up_schedule, write_up_service
from backend.utils import follow_ups
from backend.services import background_runs, reminder_service
from backend.utils import reminders
from backend.utils import write_ups as write_ups_utils
from backend.utils import plan_changes as plan_changes_utils
from backend.utils import claim_check
from backend.utils import reply_cut
from backend.utils import stream_keepalive
from backend.utils import detached_stream
from backend.utils import shared_moments
from backend.utils import moment_capture
from backend.utils import letters as letters_utils
from backend.utils import letter_capture
from backend.utils import working_state as working_state_utils
from backend.utils import conversation_summary as conversation_summary_utils
from backend.utils import code_plan as code_plan_utils
from backend.utils import server_memory
from backend.utils import leanings as leanings_utils
from backend.utils import people_notes as people_notes_utils
from backend.utils import voice_examples as voice_examples_utils
from backend.utils import read_log as read_log_utils
from backend.utils import reply_stamp
from backend.utils import character as character_utils
from backend.utils import experiences as experiences_utils
from backend.utils import shape_stories as shape_stories_utils
from backend.utils import jokes as jokes_utils
from backend.utils import experience_capture
from backend.utils import pattern_notes
from backend.utils import experience_reflections
from backend.utils import self_model
from backend.utils import runner_jobs, runner_files
from backend.utils import runner_scripts
from backend.utils import branch_changes
from backend.utils import clarifications as clarify_utils
from backend.utils import life_picture
from backend.utils import emotion_checkin
from backend.utils.text_plain import plain_quotes
from backend.utils import initiation as initiation_utils
from backend.utils import proactive_gates
from backend.utils import reach as reach_utils
from backend.utils import budget_guard
from backend.utils import activation, demo_project, guest_limits, guest_nudge, guest_signup, reply_tier
from backend.utils import context_window, llm_turns, llm_usage, loop_watchdog, memory_watch
from backend.utils import ops_digest as ops_digest_utils
from backend.utils import ops_suggestions as ops_suggestions_utils
from backend.utils import duration_utils
from backend.utils import curiosity as curiosity_utils
from backend.utils import paperwork_utils
from backend.utils import profile_utils
from backend.services import choice_cards, change_cards
from backend.services import browser_pane
from backend.utils import pane_questions
from backend.services import local_edit_decisions
from backend.utils import reading_shelf as shelf_utils
from backend.utils import knowledge_base as knowledge_base_utils
from backend.services import shelf_refresh
from backend.utils.self_history_utils import SELF_HISTORY_MARK, build_self_history_block, select_self_history
from backend.utils import routines as routines_utils
from backend.utils import event_calendar, event_fields, name_aliases
from backend.utils import self_report as self_report_utils
from backend.utils import user_activity
from backend.utils import code_outcomes, feeling_questions, goals as goals_utils, memory_sources, offer_response
from backend.utils import followups as followups_utils
from backend.services import routine_scheduler
from backend.services import user_task_scheduler
from backend.services import edit_landing_check
from backend.services import meeting_sweep
from backend.utils import user_tasks as user_tasks_utils
from backend.utils import meetings as meetings_utils
from backend.utils import calendar_headsups as headsups_utils
from backend.utils import github_watch, pr_review_dismissals, pr_watches
from backend.utils.shared_history import CALLBACK_MARK, build_callback_block, callback_allowed
from backend.utils import message_doing, own_views, stances as stances_utils, top_tier, view_check, volunteer, what_lands
from backend.utils.user_settings_utils import (
    get_user_rag_mode, set_user_rag_mode, VALID_RAG_MODES,
    get_user_deep_thinking_mode, set_user_deep_thinking_mode, get_user_plan_mode, set_user_plan_mode,
    tool_model_view, save_tool_model_choice, reply_model_view, save_reply_model_choice, reply_choice_for_turn, execute_model_view, save_execute_model_choice,
    get_user_target_repo, set_user_target_repo,
    get_user_settings_bundle,
    get_user_profile,
    set_user_profile,
    get_user_has_seen_help, set_user_has_seen_help,
    get_user_timezone, set_user_timezone,
    get_user_target_doc_id, set_user_target_doc_id,
    get_github_token_status, find_github_token_for_repo, get_user_github_token,
    GitHubTokenInvalid, GitHubTokenNotAllowed,
    TOGGLE_LOCKED_USERS,
)
from backend.services.google_drive_service import get_file_metadata as get_drive_file_metadata
from backend.utils.google_calendar_utils import (
    get_connection_status as get_calendar_connection_status,
    create_pending as create_calendar_pending,
    get_pending as get_calendar_pending,
    consume_pending as consume_calendar_pending,
    delete_connection as delete_calendar_connection,
    save_connection as save_calendar_connection,
    ensure_indexes as ensure_calendar_indexes,
    CALENDAR_LOCKED_USERS,
)
from backend.services.google_calendar_oauth import GoogleCalendarOAuth
from backend.utils.fallback_utils import rewrite_fallback
from backend.utils import microsoft_utils
from backend.services.microsoft_oauth import MicrosoftOAuth
from backend.services.reward_evaluator import evaluate_response, build_correction_prompt, writer_turn_record, REWARD_EVAL_SOURCE_TYPES
from backend.logging.sass_logger import setup_logging
from backend.services.orchestrator import startup_services
from backend.utils.body_limit import BodySizeLimitMiddleware
from backend.utils.rate_limit import RateLimitMiddleware
from backend.utils import provider_health
from backend.state import graph_db
from backend.utils.isolation_kb_utils import get_accessible_affiliates, load_user_directory_groups, verify_user_ingest_access, load_directory, make_personal_kb_id, new_personal_kb, personal_kb_groups, personal_kb_update, resolve_kb_display_names
from backend.utils.db_utils import get_db, save_error_event, test_connection
from backend.utils import memory_erase
from backend.utils import memory_notes
from backend.auth.isolation_auth import get_current_user, get_member_user, record_login_event
from backend.services.checkpoint_retention import run_checkpoint_retention_loop, prune_thread_checkpoints_async
from backend.services.attachment_retention import run_attachment_retention_loop
from contextlib import asynccontextmanager
from settings import DB_DIR
import aiohttp
import aiohttp.resolver
import settings

DEFAULT_TARGET_REPO = os.getenv("DEFAULT_TARGET_REPO", "SummonShenron/SAAPP")
LEGACY_INGEST_SECRET = os.getenv("ERRAGENT_INGEST_SECRET", "")

def is_local_dev():
    return os.getenv("LOCAL_DEV", "false").lower() == "true"
aiohttp.resolver.DefaultResolver = aiohttp.resolver.ThreadedResolver
os.environ["AIOHTTP_NO_EXTENSIONS"] = "1"
sys.path.append(os.path.join(os.path.dirname(__file__), "local_function_app"))

if sys.platform == "win32":
    # ProactorEventLoop's pipe transport teardown raises ConnectionResetError when the remote
    # side already reset the connection (WinError 10054) — a harmless artifact of closing an
    # already-dead socket, not a real failure, but it surfaces as an unhandled asyncio exception
    # and gets reported as one (e.g. by errAgent's asyncio exception hook). Swallow it at the
    # source instead of letting every exception-reporting layer downstream treat it as real.
    from asyncio.proactor_events import _ProactorBasePipeTransport

    _original_call_connection_lost = _ProactorBasePipeTransport._call_connection_lost

    def _call_connection_lost_quietly(self, exc):
        try:
            _original_call_connection_lost(self, exc)
        except (ConnectionResetError, ConnectionAbortedError, OSError):
            pass

    _ProactorBasePipeTransport._call_connection_lost = _call_connection_lost_quietly

async def _run_shelf_schedule():
    from backend.models.models import lite_llm as shelf_llm, lite_llm_deep as shelf_reflection_llm

    shelf_refresh.set_reflection_model(shelf_reflection_llm.ainvoke)

    async def allowed() -> bool:
        return budget_guard.allows("shelf_refresh", await asyncio.to_thread(budget_guard.current_state))

    await shelf_refresh.run_scheduled_refresh_loop(get_db, shelf_llm.ainvoke, allowed)


async def _run_user_task_schedule():
    from backend.models.models import lite_llm as task_llm

    def allowed(owner):
        # The shared budget, then that person's own: a task is an optional extra, so it yields to low-power mode like the others.
        return (budget_guard.allows("user_tasks", budget_guard.current_state())
                and (owner is None or budget_guard.allows("user_tasks", budget_guard.current_state(username=owner))))

    def headroom():
        # Scheduled work stops at a share of the shared budget, well before live chat is near its limit.
        return budget_guard.scheduled_headroom(budget_guard.current_state())

    def idle(owner, now):
        db = get_db()
        return user_activity.idle_minutes(db, owner, now) if db is not None else None

    await user_task_scheduler.run_user_task_schedule(get_db, task_llm.ainvoke, allowed, headroom=headroom, idle=idle)


async def _run_meeting_sweep():
    from backend.models.models import lite_llm as note_llm

    def allowed(owner):
        return budget_guard.allows("meeting_notes", budget_guard.current_state(None, None, owner))

    await meeting_sweep.run_meeting_sweep(get_db, note_llm.invoke, load_session_messages, allowed)


# 2. Define the startup/shutdown logic
@asynccontextmanager
async def lifespan(app: FastAPI):
    global chat_sessions
    # This runs once when the server starts. Chat transcripts are NOT warm-loaded here: each
    # conversation is read from the store the first time it's used (see secure_chat).
    retention_task = spawn_background_task(run_checkpoint_retention_loop())
    attachment_retention_task = spawn_background_task(run_attachment_retention_loop())
    # Sonic's own reading, about once a day whether or not anyone is chatting (backend/services/shelf_refresh.py). Paused with the other optional
    # extras when the cost guard is in low-power mode.
    shelf_task = spawn_background_task(_run_shelf_schedule())
    # Sonic's routines that have no loop of their own (today the health check), run on a schedule and written down (backend/services/routine_scheduler.py).
    routine_task = spawn_background_task(routine_scheduler.run_routine_schedule(get_db))
    # The research tasks people have set up for Sonic, run when due and within limits (backend/services/user_task_scheduler.py).
    user_task_task = spawn_background_task(_run_user_task_schedule())
    # A meeting the person forgot to end closes itself after a quiet spell, with its notes (backend/services/meeting_sweep.py).
    meeting_sweep_task = spawn_background_task(_run_meeting_sweep())
    # Notes for Sonic's record that code writes from a finished day's counters, for the templates a person approved (backend/utils/pattern_notes.py).
    pattern_notes_task = spawn_background_task(pattern_notes.run_schedule(get_db))
    # Whether applied code changes reached the person's default branch on GitHub, read with their own token about once a day (backend/services/edit_landing_check.py).
    edit_landing_task = spawn_background_task(edit_landing_check.run_schedule(get_db))
    # Closes Browser panes left idle or open too long (backend/services/browser_pane.py): their cloud browser is billed by the minute.
    pane_sweep_task = spawn_background_task(browser_pane.sweep_forever())
    # Sonic's own chance, about once a day, to talk with the person's home Sonnet, for whoever switched it on (backend/services/checkin_service.py).
    checkin_task = spawn_background_task(checkin_service.run_schedule(get_db, lambda username: sonnet_gate.allowed(username)))
    # The same chance with their Muse, a separate group with its own switch and records (backend/services/muse_checkin_service.py).
    muse_checkin_task = spawn_background_task(muse_checkin_service.run_schedule(get_db, lambda username: _muse_checkin_allowed(username)))
    # The shared channel of Sonic, their Muse and home Sonnet (backend/services/agent_channel_service.py): the same people, its own switch.
    channel_task = spawn_background_task(agent_channel_service.run_schedule(get_db, lambda username: _muse_checkin_allowed(username)))
    # Sonic's own look for something to follow up, with the chat closed (backend/services/follow_up_schedule.py).
    follow_up_task = spawn_background_task(follow_up_schedule.run_schedule(get_db, lambda username, session_id, now: initiation_utils.open_for_request(
        username, session_id, chat_sessions, load=load_session_messages, sync=sync_session_messages, get_timezone=get_user_timezone,
        get_llm=get_stream_llm, save=save_conversation_turn, busy=steering.is_running, embed=embed_text, now=now, from_schedule=True),
        write=lambda db, username, now: write_up_service.maybe_write(db, username, get_user_timezone, get_stream_llm, now=now)))
    # Reminders at a named time, posted when no chat page is open to ask for them (backend/services/reminder_service.py).
    reminder_task = spawn_background_task(reminder_service.run_schedule(get_db, chat_sessions, load=load_session_messages, sync=sync_session_messages, save=save_conversation_turn, busy=steering.is_running,
                                                                        write=reminder_service.write_with_their_model))
    # Replies for runs they asked to have in the background that the runner's report did not deliver (backend/services/background_runs.py).
    background_run_task = spawn_background_task(background_runs.run_schedule(get_db, chat_sessions, load=load_session_messages, sync=sync_session_messages, save=save_conversation_turn,
                                                                             busy=steering.is_running, write=reminder_service.write_with_their_model))
    watchdog_task = loop_watchdog.start()  # logs when the event loop is blocked, and what was waiting (backend/utils/loop_watchdog.py)
    memory_watch.start()                   # logs when the container's memory runs high, and which steps were running (backend/utils/memory_watch.py)
    single_process_notice = process_info.single_process_warning()    # a deployment that asks for more than one worker breaks the wait for Apply (backend/utils/process_info.py)
    if single_process_notice:
        logger.warning(single_process_notice)
    if get_db() is not None:
        ensure_calendar_indexes()
        microsoft_utils.ensure_indexes()
    try:
        # Sonic's working leanings are found by meaning (backend/utils/leanings.py): build their index in the background so no chat turn waits for it.
        from backend.utils import leanings as leanings_utils

        leanings_utils.warm(get_db(), embed_text)
        people_notes_utils.warm(get_db(), embed_text)     # the index of people notes (approved ones only), built the same way
        voice_examples_utils.warm(get_db(), embed_text)   # and the index of voice examples
        experiences_utils.warm(get_db(), embed_text)      # the index of real cases from its own record, built the same way
    except Exception:
        logger.warning("Could not start the leanings index build.", exc_info=True)
    yield
    # Cleanup tasks would go here
    retention_task.cancel()
    attachment_retention_task.cancel()
    shelf_task.cancel()
    routine_task.cancel()
    user_task_task.cancel()
    meeting_sweep_task.cancel()
    pattern_notes_task.cancel()
    edit_landing_task.cancel()
    pane_sweep_task.cancel()
    checkin_task.cancel()
    muse_checkin_task.cancel()
    channel_task.cancel()
    follow_up_task.cancel()
    reminder_task.cancel()
    background_run_task.cancel()
    for pane_owner in list(browser_pane.panes._panes):
        await browser_pane.panes.close(pane_owner, "server_stopped")
    watchdog_task.cancel()
    await asyncio.to_thread(llm_usage.flush)  # whatever the last calls used, before the process goes
    chat_sessions = {}
# 3. Pass the lifespan to the app
app = FastAPI(title="Secure RAG Engine API", lifespan=lifespan)
# Inside the CORS layer (added first, so a 413 still carries the CORS headers the browser needs to read it): no request may be bigger than backend/utils/body_limit.py allows.
app.add_middleware(BodySizeLimitMiddleware)
# Also inside the CORS layer, and outside the size limit (a refused caller's body is never looked at): how many requests one address may send to login, pairing, the webhooks and the guest identity (backend/utils/rate_limit.py).
app.add_middleware(RateLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"https://(saapp|saapp-[\w-]+)\.vercel\.app",
    allow_origins=[
        "http://127.0.0.1:8080", 
        "http://localhost:8080",
        "http://localhost:5173",
        "https://sonicassistant.com",
        "https://www.sonicassistant.com",
        "https://btyfitness.app",
        "https://www.btyfitness.app"
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

_CALENDAR_RETURN_TO_ALLOWED_HOSTS = {
    "127.0.0.1", "localhost", "sonicassistant.com", "www.sonicassistant.com",
}
_CALENDAR_RETURN_TO_HOST_RE = re.compile(r"^(saapp|saapp-[\w-]+)\.vercel\.app$")


def _is_allowed_calendar_return_to(url: str) -> bool:
    """Mirrors the CORSMiddleware config above so this allow-list can't silently drift from it —
    a return_to outside these hosts would let /api/calendar/connect/start be used as an open
    redirect after a real Google OAuth consent screen, so this is checked before the OAuth flow
    ever starts."""
    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError:
        return False
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    return parsed.hostname in _CALENDAR_RETURN_TO_ALLOWED_HOSTS or bool(_CALENDAR_RETURN_TO_HOST_RE.match(parsed.hostname))


logger = setup_logging()  # Initialize the logger from backend/logging/sass_logger.py
erragent.install(logger)
logger.info("--- BOOTING SECURE KNOWLEDGE ASSISTANT ---")
services = startup_services()
chat_sessions = {}

# Holds strong references to fire-and-forget background tasks (e.g. index_conversation_turn).
# asyncio only weakly references tasks internally; an unreferenced task can be garbage-collected
# mid-execution with no error, so every asyncio.create_task(...) call must be added here.
_background_tasks: set = set()


def spawn_background_task(coro):
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return task


class LoginRequest(BaseModel):
    username: str

class ChatRequest(BaseModel):
    question: str
    affiliate: str 
    attachments: list[Attachment] | None = None
    session_id: str | None = None
    git_branch: str | None = None   # the git branch the connected folder is on, read by the browser from .git/HEAD (None when unknown or detached)
    edit_decisions: bool = False    # the page reports Apply / Decline back (POST /api/local-edits/{id}/decision), so the tool loop may wait for it and carry on
    support_choice: Optional[str] = None     # the person tapped an option on the support card ("listen", "advice" or "fix"): this message is that pick (backend/utils/support_choice.py)
    ab_picks: bool = False          # the page can show the A/B card (two replies side by side) and answer it through POST /api/chat/choice/{id}, so a turn may wait on it (backend/utils/ab_picks.py)
    file_pane: bool = False         # the page has the file pane (reads the folder in the person's own browser), so Sonic may open a file in it with show_file and the page opens it on the show_file event (backend/utils/file_view.py)
    choice_cards: bool = False      # the page can show a choice card (one question, a few options) and report the answer (POST /api/chat/choice/{id}), so the tool loop may ask and wait (backend/services/choice_cards.py)
    change_cards: bool = False    # the page can show a calendar-change card (Apply / Decline) and report the press (POST /api/chat/change/{id}/decision), so the tool loop may propose a change and wait (backend/services/change_cards.py)
    runner_cards: bool = False      # the page can show a local-runner check card (Run / Cancel), so the run_local_check tool may be offered (backend/utils/runner_jobs.py)
    runner_id: Optional[str] = Field(default=None, max_length=64)   # the computer the person picked in the Connection card's "Runner for checks"; the checks go only to it (no fallback). None: the server picks, as before
    reply_model: Optional[str] = None        # the shared guest's base-model choice ("gemini", "lite" or "auto"), kept in their browser because the guests share one settings record; honoured for the guest only (backend/utils/user_settings_utils.py reply_choice_for_turn)
    demo_project: Optional[bool] = None      # the shared guest chose a demo card, so this turn works on the server's demo project (backend/utils/demo_project.py); ignored for anyone else
    open_tab: Optional[str] = Field(default=None, max_length=4000)    # the address of the tab of their own browser they let Sonic look at; the page hands its text over when a turn asks (backend/services/tab_look.py)
    shared_page: Optional[str] = Field(default=None, max_length=40)   # the id of the page shared from their own browser that they chose to use with this message (backend/utils/browser_extension.py)
    research: bool = False          # this message is marked "Research" (a per-message switch next to the message box): the tool agent gets a longer budget and the research tools, and the reply ends with a table of what was confirmed against pages it opened (backend/utils/research.py). Ignored for guests
    folder_expected: Optional[bool] = None   # the browser has a local folder connected (and may write to it), so a turn that finds none on the server can say so (the answer then used GitHub), and so an edit is only proposed where it can be applied. None: an older page that does not say

class PrReviewDismissRequest(BaseModel):
    repo: str                       # "owner/name" of the reviewed repository
    finding_id: str                 # the finding's id from the review card (backend/utils/pr_review.py finding_id)
    undo: bool = False              # true takes a dismissal back

class EditDecisionRequest(BaseModel):
    outcome: str                    # "applied", "declined" or "undone" (an applied change taken back)
    reason: str = ""                # why it was declined, in the person's words (optional)
    repo: str = ""                  # the folder's GitHub origin ("owner/name"), sent with an Apply so the edit can be judged later against the default branch (backend/utils/edit_landing.py)

class BillingTopUpRequest(BaseModel):
    amount_usd: float               # the top-up, in dollars (at least the server's minimum)

class BillingCeilingRequest(BaseModel):
    daily_usd: float | None = None  # the person's own daily limit for paid use, lower than the server's; null clears it

class AdminBillingCeilingRequest(BaseModel):
    user: str
    daily_usd: float | None = None  # an admin's override of one person's daily ceiling; null removes it

class AdminBillingRefundRequest(BaseModel):
    user: str
    amount_usd: float               # unused credit a person asked to have refunded, by email
    ref: str | None = None          # the payment processor's refund id, if there is one (otherwise one is made up)

class AdminBillingUnfreezeRequest(BaseModel):
    user: str

class SteerRequest(BaseModel):
    session_id: str
    message: str
    attachments: list[Attachment] | None = None

class RewindRequest(BaseModel):
    session_id: str
    text: str                       # the words of the message being edited, as the person saw them: the saved message there must carry them, or nothing is cut
    from_end: int = Field(0, ge=0, le=conversation_edit.MAX_FROM_END)       # which of the person's messages, counting back from their last (0 = last)

class ForkRequest(BaseModel):
    session_id: str
    text: str                       # how the reply being branched from begins, as the person saw it: the saved reply there must begin the same way, or nothing is copied
    from_end: int = Field(0, ge=0, le=conversation_fork.MAX_FROM_END)       # which of Sonic's replies, counting back from its last (0 = last)

class LocalWorkspaceFile(BaseModel):
    path: str
    content: Optional[str] = None           # a text file
    text_b64: Optional[str] = None          # a text file's bytes as base64: what the browser sends, so a firewall in front of the server cannot mistake source code for an attack
    content_base64: Optional[str] = None    # a .docx, of which the server keeps only a numbered text outline (backend/utils/docx_edit.py)

class LocalWorkspaceSync(BaseModel):
    name: str
    reset: bool = False
    files: list[LocalWorkspaceFile] = []
    deleted: list[str] = []
    upload_id: Optional[str] = None    # a FULL upload's id: its batches are staged and replace the live copy only on `commit` (backend/services/local_workspace.py)
    commit: bool = False

class RagModeUpdate(BaseModel):
    rag_mode: str

class GoalApproval(BaseModel):
    approved: bool

class DeepThinkingUpdate(BaseModel):
    deep_thinking: bool

class PlanModeUpdate(BaseModel):
    plan_mode: bool

class CodePlanAction(BaseModel):
    action: str                                  # "approve" | "cancel" | "edit_step" | "remove_step" | "mark_done"
    step_id: Optional[str] = None
    text: Optional[str] = None

class ToolModelUpdate(BaseModel):
    tool_model: str

class ReplyModelUpdate(BaseModel):
    reply_model: str


class ExecuteModelUpdate(BaseModel):
    execute_model: str

class TargetRepoUpdate(BaseModel):
    target_repo: Optional[str] = None

class TargetDocUpdate(BaseModel):
    doc_url_or_id: Optional[str] = None

class GitHubTokenUpdate(BaseModel):
    token: Optional[str] = None

class HasSeenHelpUpdate(BaseModel):
    has_seen_help: bool

class TimezoneUpdate(BaseModel):
    timezone: str

class ProactiveOpeningUpdate(BaseModel):
    enabled: bool

class OpeningRequest(BaseModel):
    session_id: str
    returned: bool = False      # the open page looking again, not a conversation being opened (backend/utils/follow_ups.py)

class ReminderCheck(BaseModel):
    session_id: str
    hidden: bool = False          # the tab is not the one being looked at

class SaveConversationRequest(BaseModel):
    title: str
    messages: List[Dict[str, Any]] 

class FeedbackPayload(BaseModel):
    user_prompt: str
    bad_response: str
    reason: str
    tag: str  # e.g., "hallucination", "incorrect_filter", "formatting"
    rating: Optional[str] = "negative" # "positive" or "negative"
    session_id: Optional[str] = None    # which conversation the rated reply is in (the page sends it), so a thumb can be matched to its prompt (backend/utils/training_ratings.py)

class IngestPayload(BaseModel):
    service_name: str
    error_message: str
    stack_trace: str
    environment: Optional[str] = None
    repository: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None

class StatusUpdate(BaseModel):
    status: str


@app.middleware("http")
async def capture_unhandled_errors(request: Request, call_next) -> Response:
    started_at = time.perf_counter()
    in_flight = loop_watchdog.request_started(request.method, request.url.path)

    try:
        response = await call_next(request)
        loop_watchdog.request_finished(in_flight)
    except Exception:
        loop_watchdog.request_finished(in_flight)
        logger.exception(
            "Unhandled request failure",
            extra={
                "erragent_context": {
                    "method": request.method,
                    "path": request.url.path,
                    "environment": os.getenv("ENVIRONMENT", "production"),
                }
            },
        )
        raise

    duration_ms = round((time.perf_counter() - started_at) * 1000)

    if response.status_code >= 500:
        logger.error(
            "Request returned server error",
            extra={
                "erragent_context": {
                    "method": request.method,
                    "path": request.url.path,
                    "statusCode": response.status_code,
                    "durationMs": duration_ms,
                    "environment": os.getenv("ENVIRONMENT", "production"),
                }
            },
        )

    return response

@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    # Re-raise standard FastAPI HTTP exceptions so they return their intended status code (e.g. 401, 404)
    if isinstance(exc, HTTPException):
        raise exc

    # Reporting already happened in capture_unhandled_errors's `except` block via
    # logger.exception(...), which — unlike a plain logger.error(...) here — carries a real
    # traceback (exc_info=True), so both the cloud and local-dev pipelines can actually resolve
    # which file the bug is in. Reporting it again here duplicated every unhandled exception into
    # 2-3 incidents with different message text (so errAgent's fingerprint-based dedup couldn't
    # recognize them as the same event), one of which had no real traceback and produced a
    # useless remediation guess against the wrong file.

    return JSONResponse(
        status_code=500,
        content={"detail": "Internal Server Error"},
    )

@app.get("/api/me")
def get_me(request: Request, current_user: dict = Depends(get_current_user)):
    clerk_id = current_user.get("sub")
    email = current_user.get("email") or (request.headers.get("x-principal") or request.headers.get("X-Principal") or request.headers.get("x-user-id") or "").strip()

    if email and "@" not in email:
        email = None
    
    db = get_db()
    
    if db is not None:
        users_col = db["directory"] 
        
        user_doc = None
        if clerk_id:
            user_doc = users_col.find_one({"clerk_id": clerk_id})
        if not user_doc and email:
            user_doc = users_col.find_one({"email": email})
            if user_doc:
                logger.info(f"Lazy migrating user record for: {email}")
                users_col.update_one(
                    {"_id": user_doc["_id"]},
                    {"$set": {"clerk_id": clerk_id}}
                )
                user_doc["clerk_id"] = clerk_id
        
        if not user_doc:
            if not email:
                logger.warning("No email claim was available for this user; preserving the Clerk subject as the username instead of creating a synthetic new_user identity.")
                safe_username = clerk_id or "new_user"
                safe_email = None
            else:
                safe_username = email.split("@")[0]
                safe_email = email

            logger.info(f"[+] Provisioning user record for: {safe_email or safe_username}")
            personal_kb = new_personal_kb(clerk_id, safe_username)
            new_user = {
                "clerk_id": clerk_id,
                "email": safe_email,
                "username": safe_username,
                "groups": ["Affiliate_A", "Affiliate_B", "Affiliate_C", *personal_kb_groups(personal_kb["id"])],
                "personal_kb": personal_kb,
                "created_at": datetime.utcnow()
            }
            users_col.insert_one(new_user)
            user_doc = new_user
        else:
            # An account from before personal KBs existed: it gets the same one a new user would, the
            # first time it shows up (personal_kb_update decides whether that applies to this account).
            provisioning = personal_kb_update(user_doc)
            if provisioning:
                logger.info(f"[+] Provisioning a personal knowledge base for existing user: {user_doc.get('email') or user_doc.get('username')}")
                users_col.update_one(provisioning["filter"], provisioning["update"])
                user_doc = users_col.find_one({"_id": user_doc["_id"]}) or user_doc
            
        return {
            "username": user_doc.get("username") or (email.split("@")[0] if email else clerk_id),
            "email": user_doc.get("email") or email,
            "groups": user_doc.get("groups", [])
        }
        
    # --- FALLBACK LOCAL JSON FLOW ---
    else:
        logger.warning("Database disabled. Falling back to local directory.")
        directory = load_directory()
        
        # Attempt to map them based on email, or fallback to the clerk_id 
        # (This will fail for new users unless manually added to your JSON)
        directory_key = email if email in directory else clerk_id
        entry = directory.get(directory_key)
        
        if not entry:
            raise HTTPException(status_code=403, detail="User not found in local directory.")
            
        return {
            "username": directory_key,
            "email": entry.get("email"),
            "groups": entry.get("groups", [])
        }
@app.post("/api/login")
async def verify_identity_profile(payload: LoginRequest):
    # Just check if the user exists in your MongoDB "users" collection
    db = get_db()
    user_exists = db["users"].find_one({"clerk_id": payload.username})
    
    if not user_exists:
        # If they aren't in the DB, create them or handle registration
        return {"status": "needs_registration"}
        
    return {"status": "authenticated", "principal": payload.username}

@app.post("/api/log-login")
async def log_user_login(request: Request, current_user: dict = Depends(get_current_user)):
    client_ip = request.client.host if request.client else "unknown"
    
    sub = current_user.get("sub", "")
    email = current_user.get("email") or sub
    
    # Detect if the current principal is a guest session
    is_guest = sub in ("guest-recruiter@example.com", "guest_bty") or request.headers.get("Authorization", "") in ("Bearer guest-sandbox-token", "Bearer guest-bty-token")

    # A synchronous Mongo insert: on the event loop it froze every request for as long as the database took to answer.
    await asyncio.to_thread(
        record_login_event,
        user_id=sub,
        email=email,
        is_guest=is_guest,
        ip_address=client_ip,
    )
    return {"status": "success"}

@app.get("/api/affiliates")
async def get_affiliates(current_user = Depends(get_current_user)):
    clerk_id = current_user.get("sub")
    directory = load_directory()

    # DEBUG: See if we can find the user with the new ID
    user_data = directory.get(clerk_id)
    logger.debug(f"Lookup result for {clerk_id}: {user_data}")

    accessible = get_accessible_affiliates(clerk_id, directory)["accessible_affiliates"]
    display_names = resolve_kb_display_names(directory)
    return {
        "accessible_affiliates": [
            {"id": aff, "display_name": display_names.get(aff, aff.replace("_", " "))}
            for aff in accessible
        ]
    }


@app.get("/api/sonic-profile")
async def get_sonic_profile(current_user = Depends(get_current_user)):
    """Sonic's character profile for the help panel's About card (see backend/components/sonic_profile.py)."""
    return SONIC_PROFILE


@app.get("/api/example-questions")
async def get_example_questions(affiliate: str = Query("All"), current_user = Depends(get_current_user)):
    """Welcome-screen questions about this person's own state (documents, integrations, repo), for one
    knowledge-base scope. Built without a model call; see backend/utils/example_questions.py."""
    username = current_user.get("sub")
    directory = load_directory()
    accessible = get_accessible_affiliates(username, directory)["accessible_affiliates"]
    if affiliate != "All" and affiliate not in accessible:
        raise HTTPException(status_code=403, detail="Unauthorized affiliate scope requested.")
    inputs = await asyncio.to_thread(gather_example_inputs, username, affiliate, directory)
    if inputs.onboarding:
        # What they have done, seen from their real state and counted once each (backend/utils/activation.py): counts only. A step that was done is not offered again.
        done = [event for event, flag in (("folder", inputs.folder_done), ("memory", inputs.memory_done), ("runner", inputs.runner_done), ("document", inputs.documents_done)) if flag]
        await asyncio.to_thread(activation.observe, get_db(), username, done)
    # `questions` is the older plain list, kept so a page loaded before this deploy still works; `cards` are the labelled ones.
    return {"questions": build_example_questions(inputs), "cards": build_welcome_cards(inputs)}


@app.get("/api/user/groups")
def get_user_groups(current_user = Depends(get_current_user)):
    username = current_user.get("sub")
    
    directory = load_directory()
    entry = directory.get(username)
    groups = entry.get("groups", []) if entry else []
    
    logger.info("Fetching groups for: %s -> %s", username, groups)
    return groups


@app.get("/api/discover-docs")
async def discover_documents(affiliate: str = "All", current_user = Depends(get_current_user)):
    """
    Simulates an Azure AI Search broad discovery sweep. 
    It requests all unique filenames within the user's active security clearance scope.
    """
    try:
        # Calls the dynamic metadata extraction layer inside search.py
        files = await discover_workspace_documents(affiliate)
        return {"accessible_documents": files}
    except Exception as e:
        logger.exception(f"[-] Catalog discovery anomaly: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/chat")
async def secure_chat(request: ChatRequest, http_request: Request, current_user = Depends(get_current_user)):
    username = current_user.get("sub")
    # The shared portfolio guest is many strangers: each visitor has their own small daily allowance of turns, and all guests share one spend ceiling (backend/utils/guest_limits.py; every number
    # is an environment setting). Counted here, before any work is done, so a turn over the limit costs nothing.
    if guest_limits.is_portfolio_guest(username):
        guest_verdict = await asyncio.to_thread(
            guest_limits.check_and_count, get_db(), http_request.headers.get("x-visitor-id"),
            guest_limits.client_address(http_request.headers.get("x-forwarded-for"), http_request.client.host if http_request.client else None),
        )
        if not guest_verdict["allowed"]:
            return JSONResponse(status_code=429, content={"detail": guest_verdict["message"], "code": "guest_limit", "reason": guest_verdict["reason"]})
    response_llm = get_stream_llm(username)
    question = request.question.strip()
    session_id = request.session_id.strip() if request.session_id else f"{username}_session"
    history_key = f"{username}::{session_id}"
    if steering.is_running(history_key) and steering.abandon_wait(history_key):
        # The last turn is blocked on a card or a check waiting for the person's answer, and they have sent a new message instead: they moved on, so that wait ends (nothing is applied)
        # and the turn finishes. Give it a moment to save, so the new message does not have to be sent twice.
        for _abandon_poll in range(50):
            if not steering.is_running(history_key):
                break
            await asyncio.sleep(0.1)
    await steering.wait_after_stop(history_key)      # "Send now" stops the turn and sends at once: a stopped turn is still ending, so give it the moment it needs
    if steering.is_running(history_key):
        # The last turn of this conversation is still finishing (the browser may have gone away and come back): a second one would write into the same transcript.
        raise HTTPException(status_code=409, detail="Sonic is still finishing the last reply in this conversation. It will show here when it's done.")
    # history_key already uniquely identifies one conversation — reused directly as the
    # checkpointer's thread_id, no separate ID scheme needed. Defined once, up front, so both
    # graph invocation sites below use the exact same config regardless of which branch runs.
    # Passing this is required (not just useful) once the graph is compiled with a checkpointer:
    # LangGraph raises if a checkpointer is attached and config has no "configurable" key at
    # all — harmless to always pass it even when checkpointer setup failed and
    # compiled_workflow has none attached.
    graph_config = {"configurable": {"thread_id": history_key}}
    t_auth_start = time.perf_counter()
    
    # ---------- Auth Authorization Boundary ----------
    web_triggers = ["search the web", "search online", "search google", "web search", "look up online"]
    force_web_search = any(kw in question.lower() for kw in web_triggers)
    requested_affiliate = request.affiliate.strip()
    directory = load_directory()
    user_claims = directory.get(username, {})
    
    logger.info("--- BEGINNING CHAT STREAM ---")
    
    if username not in directory:
        raise HTTPException(status_code=401, detail="Unauthorized: User not found.")
    
    accessible_affiliates = get_accessible_affiliates(username, directory)
    
    if requested_affiliate != "All" and requested_affiliate not in accessible_affiliates["accessible_affiliates"]:
        raise HTTPException(status_code=403, detail="Security Breach: Unauthorized affiliate scope requested.")

    target_scope = accessible_affiliates["accessible_affiliates"] if requested_affiliate == "All" else [requested_affiliate]
    # One DB round trip for all three settings instead of three (they live on the same
    # per-user document) — locked identities like guest_bty get the safe defaults from here too.
    _settings = get_user_settings_bundle(username)
    effective_rag_mode = _settings["rag_mode"]
    effective_deep_thinking = _settings["deep_thinking"]
    effective_tool_model = _settings.get("tool_model")      # "claude" | "sonnet" | "gpt" | "gemini" | None (never chose: the server's default)
    reply_choice = reply_choice_for_turn(username, _settings.get("reply_model"), request.reply_model, lite_reply_available(), haiku_reply_available())     # "gemini" | "gpt" | "lite" | "haiku" | "auto" | None (backend/utils/reply_tier.py decides, per turn, who writes)
    if reply_choice == "gpt":
        response_llm = get_stream_llm(username, choice="gpt")       # the BASE model they chose, where the server offers it (otherwise the same Gemini model as above); see the safety override below
    effective_target_repo = _settings["target_repo"]
    user_profile = _settings.get("profile") or profile_utils.stored_profile({})  # what they set on the Account page (backend/utils/profile_utils.py)
    reach_level = reach_utils.reach_of(user_profile)  # how often Sonic may bring something up by itself (backend/utils/reach.py)
    # The usage budget guard (backend/utils/budget_guard.py). Off, and free, unless a budget is configured. In low-power mode deep
    # thinking is off whatever the setting says, and the optional extras further down are skipped.
    is_admin_user = is_global_admin(directory, username)
    # A person's own limits apply to them, admins included (so an admin's testing cannot use up the shared budget everyone else draws on).
    # `True` is paid_bypass: this turn is the one place a paid person's use is charged to them, so with billing on and a balance the free limits do not apply to it (backend/utils/credits.py; off unless BILLING_ENABLED).
    budget_state = await asyncio.to_thread(budget_guard.current_state, None, None, budget_guard.limit_username(username, is_admin_user), True)
    if not budget_guard.allows("deep_thinking", budget_state):
        effective_deep_thinking = False
    # When this person was last here, so a task of theirs with a window waits for a quiet moment (backend/utils/user_activity.py): one timestamp, written at most every
    # few minutes, with no text in it.
    if not is_guest_username(username):
        await asyncio.to_thread(user_activity.touch_safely, username)

    # ---------- Conversation Memory State Init ----------
    # The full transcript in chat_sessions[history_key] is kept durable (it's what gets
    # persisted per-conversation); only a bounded recent window is fed to the LLM/graph.
    if history_key not in chat_sessions:
        # Reads the whole saved conversation (megabytes for a long one): in a worker thread, never on the event loop.
        chat_sessions[history_key] = await asyncio.to_thread(load_session_messages, username, session_id)
    else:
        # Another backend instance sharing this database may have saved since we last looked.
        await asyncio.to_thread(sync_session_messages, username, session_id, chat_sessions[history_key])
    # When the previous message in this conversation was sent (None for a new conversation or one saved before
    # messages were stamped), read before this turn's own message goes in, so the reply can tell how long they were away.
    last_message_at = sent_at(chat_sessions[history_key][-1]) if chat_sessions[history_key] else None
    # Whether this message answers one Sonic opened the conversation with (backend/utils/initiation.py): counted, and the
    # run of unanswered openings starts over. Only checked when it is true, so ordinary turns cost nothing extra.
    answers_an_opening = bool(chat_sessions[history_key]) and initiation_utils.is_initiated(chat_sessions[history_key][-1])
    answered_kind = initiation_utils.opening_kind(chat_sessions[history_key][-1]) if answers_an_opening else None
    if answers_an_opening and not is_guest_username(username):
        await asyncio.to_thread(initiation_utils.answered, username)
    # Whether this message picks up the one open question Sonic asked at a lull (backend/utils/curiosity.py): counted only.
    previous_marks = (getattr(chat_sessions[history_key][-1], "additional_kwargs", None) or {}) if chat_sessions[history_key] else {}
    answers_checkin = bool(previous_marks.get(emotion_checkin.CHECKIN_MARK))  # this message answers a check-in on how they are (backend/utils/emotion_checkin.py): counted once the reading is in
    answers_curiosity = bool(previous_marks.get(curiosity_utils.CURIOSITY_MARK)) and curiosity_utils.taken(question)
    answers_shelf = bool(previous_marks.get(shelf_utils.SHELF_MARK)) and curiosity_utils.taken(question)
    # The same message is also the response to anything Sonic brought up on its own (backend/utils/offer_response.py): counted for everyone, and kept per person (counts only).
    leanings_before = [i for i in (previous_marks.get(code_outcomes.LEANINGS_MARK) or []) if isinstance(i, str)]  # the working leanings the last reply used (backend/utils/leanings.py)
    code_followup = code_outcomes.followup(previous_marks, question)  # if the last reply was coding work: did this message say it did not work? (backend/utils/code_outcomes.py)
    offer_outcome = offer_response.outcome(previous_marks, question, opener=answers_an_opening)
    offer_kind_before = offer_response.kind_of(previous_marks, answers_an_opening)       # which kind of offer it was, for the per-kind counts
    if offer_outcome and not is_guest_username(username):
        await asyncio.to_thread(offer_response.record, get_db(), username, offer_outcome == "taken")
    clarify_reply_to = previous_marks.get(clarify_utils.CLARIFY_MARK)  # Sonic's last reply asked how a thing fits into their life: this message is the answer (or not)
    previous_reply = open_loops_utils.previous_reply(chat_sessions[history_key])  # so "Friday at 2" can be tied to what Sonic just asked about
    picture_before = life_picture.asked_before(previous_marks)  # Sonic's last reply asked about a part of their life (backend/utils/life_picture.py)
    support_pick = request.support_choice if request.support_choice in support_choice_utils.KEYS else None
    turn_began = datetime.now(timezone.utc)          # a chat cleared or deleted after this gets no notes from this reply (backend/utils/curiosity_chat.py)
    turn_message = stamp(HumanMessage(content=question, additional_kwargs={support_choice_utils.MODE_MARK: support_pick} if support_pick else {}))     # this turn's own message
    chat_sessions[history_key].append(turn_message)

    # The messages this turn sends word for word, and the summary of the older ones (backend/utils/conversation_summary.py): every message the summary does not cover, or the old last 10 for a
    # guest or in low-power mode.
    # While a meeting (Office Hours) is running here, the whole meeting stays word for word and is not folded, so where the agenda stands is still visible (2026-11-08).
    meeting_since = None
    if not is_guest_username(username):
        try:
            meeting_since = meetings_utils.run_started_at(await asyncio.to_thread(meetings_utils.active_run, get_db(), username, session_id))
        except Exception:
            logger.warning("[meetings] could not read the running meeting for the history window.", exc_info=True)
    convo_turn = await asyncio.to_thread(
        conversation_summary_utils.prepare_turn, username, session_id, chat_sessions[history_key],
        guest=is_guest_username(username), low_power=budget_guard.low_power(budget_state), meeting_since=meeting_since,
    )
    messages_state = convo_turn["window"]
    conversation_summary = convo_turn["context"]
    # With a local folder connected, earlier "I can't write files" replies are false — and a thread
    # full of them teaches the model to keep saying it. Only what the model sees is changed; the
    # saved transcript is untouched.
    has_own_folder = bool(local_workspace_status(username).get("connected")) if request.demo_project else False
    demo_turn = demo_project.applies(username, request.demo_project, has_folder=has_own_folder)
    folder_connected = bool(local_workspace_status(demo_project.OWNER if demo_turn else username).get("connected"))
    # The server keeps the folder copy under the person's name, so a phone sees it too; edits, plans and the "it said it cannot edit" clean-up only make sense where this browser holds the folder
    # (the demo project needs none: its diff card has a sign-up button where Apply would be).
    folder_usable_here = folder_connected and (demo_turn or request.folder_expected is not False)
    if folder_usable_here:
        messages_state = scrub_stale_capability_denials(messages_state)

    request_id = uuid.uuid4().hex
    # This conversation's working notes (backend/utils/working_state.py), for the tool agent; empty for most conversations, and read from a short-lived cache.
    working_notes = "" if is_guest_username(username) else await asyncio.to_thread(working_state_utils.load_context, username, session_id)
    # Plan mode (backend/utils/code_plan.py): the person's opt-in, held back in low-power mode (a plan turn is an extra model loop). An approved plan is carried out whatever the setting says now.
    plan_turn = {"phase": None, "context": ""}
    if folder_usable_here and not is_guest_username(username) and not demo_turn:
        plan_turn = await asyncio.to_thread(
            code_plan_utils.prepare, get_db(), username, session_id, question,
            plan_mode=bool(_settings.get("plan_mode")) and budget_guard.allows("plan_mode", budget_state),
        )
    initial_state: GraphState = {
        "messages": messages_state,
        "conversation_summary": conversation_summary or None,
        "history_max": convo_turn["history_max"],
        "working_notes": working_notes or None,
        "message_mood": None,        # set by the reasoner for THIS message; cleared here so a turn that skips it never carries the last one's
        "code_plan_phase": plan_turn["phase"],
        "code_plan_context": plan_turn["context"] or None,
        "username": username,
        "session_id": session_id,
        "target_scope": target_scope,
        "rag_mode": effective_rag_mode,
        "deep_thinking": effective_deep_thinking,
        "tool_model": effective_tool_model,
        "reply_model": reply_choice,         # the reasoner's model follows it (models.reasoner_llm_for)
        "execute_model": _settings.get("execute_model"),     # who carries out an approved plan: None = the same as their Code model
        "edit_decisions": bool(request.edit_decisions),
        "code_followup": code_followup,
        "runner_cards": bool(request.runner_cards),
        "browser_pane_line": "" if is_guest_username(username) else browser_pane.panes.context_line(username),     # one line while their Browser pane is open: that it is, and where (backend/services/browser_pane.py)
        "runner_id": (request.runner_id or "").strip() or None,     # set every turn, so a choice they cleared does not stay in the conversation's state
        "choice_cards": bool(request.choice_cards),
        "file_pane": bool(request.file_pane),
        "research": bool(request.research),         # set every turn: it is one message's switch, never kept in the conversation's state
        "change_cards": bool(request.change_cards),
        "demo_project": demo_turn,
        "folder_in_browser": request.folder_expected is not False,       # False: this browser (a phone, a second browser) holds no folder, so no edit can be applied from here
        "git_branch": (request.git_branch or "").strip()[:100] or None,
        "budget_level": budget_state.get("level"),
        "repo": effective_target_repo,
        "documents": [],
        "relevance_grade": "web_search" if force_web_search else "",
        "loop_count": 0,
        "original_question": question,
        "force_web_search": force_web_search,
        "workflowName": "sonic_assistant",
        "requestId": request_id,
    }

    # ---------- Early Attachments Processing ----------
    attachment_summaries = []
    attachment_refs = []
    if request.attachments:
        logger.info(f"Processing {len(request.attachments)} attachments for {username}")
        # Vision-model calls and the image write, in a worker thread: on the event loop one photo froze every request.
        attachment_summaries, attachment_refs = await asyncio.to_thread(
            process_chat_attachments, username, session_id, request.attachments
        )

    if attachment_refs:
        chat_sessions[history_key][-1].additional_kwargs["attachments"] = attachment_refs
    if request.attachments:
        chat_sessions[history_key][-1].additional_kwargs["attachment_names"] = [sent.filename for sent in request.attachments][:10]      # so a later turn knows to look this file's text up (attachment_utils)

    # A page they shared from their own browser with the extension, chosen on the chat page: read like an attached text file and kept with the conversation's attachments so a follow-up can look
    # it up. It is other people's words, so the turn is marked (no commit or pull request in it) and is not put into memory unless the message asks.
    shared_page = None
    if request.shared_page and not is_guest_username(username) and get_db() is not None and _extension_allowed(username):
        shared_page = await asyncio.to_thread(browser_extension.take_page, get_db(), username, request.shared_page)
        attachment_summaries.append(browser_extension.page_note(shared_page) if shared_page else browser_extension.GONE_NOTE)
        if shared_page:
            page_name = browser_extension.page_filename(shared_page)
            page_file = Attachment(filename=page_name, content=base64.b64encode(shared_page["text"].encode("utf-8")).decode("ascii"))
            await asyncio.to_thread(ingest_doc_to_session, username, session_id, page_file, browser_extension.page_note(shared_page))
            named = chat_sessions[history_key][-1].additional_kwargs.get("attachment_names") or []
            chat_sessions[history_key][-1].additional_kwargs["attachment_names"] = [*named, page_name][:10]
    initial_state["shared_page_used"] = bool(shared_page)
    initial_state["open_tab_line"] = ""
    if request.open_tab and not is_guest_username(username) and _extension_allowed(username):
        initial_state["open_tab_line"] = browser_extension.tab_line(request.open_tab)
    # Their Muse is offered only for a signed-in person it is switched on for; what the line says depends on how lately it checked in (backend/services/muse_ask.py). The tool and the routing both read
    # this one line.
    initial_state["muse_line"] = ""
    if not is_guest_username(username) and get_db() is not None and await asyncio.to_thread(_muse_allowed, username):
        initial_state["muse_line"] = await asyncio.to_thread(muse_ask.line_for, get_db(), username)
    # The home Sonnet link: an admin with a key only (backend/utils/sonnet_link.py). sonnet_line while the worker on their computer is checking in (tool, routing, second look); sonnet_away while it is not.
    initial_state["sonnet_line"], initial_state["sonnet_away"] = "", ""
    if not is_guest_username(username) and get_db() is not None and await asyncio.to_thread(sonnet_gate.allowed, username):
        initial_state["sonnet_line"], initial_state["sonnet_away"] = await asyncio.to_thread(sonnet_consult.turn_lines, get_db(), username)
    # A run on their computer that this chat is waiting for, or what a failed one printed when they ask, so that "how is it going?" gets a true answer (backend/services/background_runs.py).
    initial_state["run_line"] = ""
    if not is_guest_username(username) and get_db() is not None:
        initial_state["run_line"] = await asyncio.to_thread(background_runs.turn_line, get_db(), username, session_id, question, previous_marks.get(background_runs.MARK))
    # "Remind me at 7 ..." is set by code here, before anything answers, and the line says what was done (backend/utils/reminders.py).
    initial_state["reminder_line"] = ""
    initial_state["reminder_session"] = None
    if not is_guest_username(username) and get_db() is not None:
        initial_state["reminder_session"] = session_id          # lets the router set one asked for in other words
        initial_state["reminder_line"] = await asyncio.to_thread(reminders.turn_line, get_db(), username, session_id, question)
    # A write-up they are asking about, or that Sonic's last message mentioned (backend/utils/write_ups.py): the tool loop is told it exists, the reply is given what it found.
    initial_state["write_up_line"] = ""
    write_up_turn = dict(write_ups_utils.NO_WRITE_UP)
    if not is_guest_username(username) and get_db() is not None:
        write_up_turn = await asyncio.to_thread(write_ups_utils.for_turn, get_db(), username, question, previous_marks.get(write_ups_utils.REPLY_MARK))
        initial_state["write_up_line"] = write_up_turn["line"]
    # A look back at a check-in or the group chat (backend/utils/agent_talks.py), by the admins who have them: the turn goes to plain conversation, where the saved record is put in the prompt.
    initial_state["talks_asked"] = bool(not is_guest_username(username) and get_db() is not None and agent_talks.wanted(messages_state) and await asyncio.to_thread(sonnet_gate.allowed, username))
    if not is_guest_username(username) and cloud_tasks.can_start(username) and await asyncio.to_thread(sonnet_gate.allowed, username):      # an admin: who sees the report
        initial_state["cloud_task_ready"] = True

    initial_state["attachment_summaries"] = attachment_summaries
    initial_state["image_refs"] = attachment_refs      # the photos attached to THIS message, for putting words on one (backend/services/photo_cards.py)
    if attachment_summaries:
        initial_state["documents"] = [Document(
            page_content=s, metadata={"source": "user_attachment_summary", "priority": True, "page": "N/A"}
        ) for s in attachment_summaries]

    # =====================================================================
    # THE MEGA-STREAMER (Graph Execution + Prompting + LLM Generation)
    # =====================================================================
    async def token_streamer():
        full_response = ""
        first_token = True
        t_stream_start = time.perf_counter()
        t_graph_end = None
        t_first_token = None
        final_state = {}
        # Aggregate counts about how Sonic itself behaved this turn (no user, no text): backend/utils/self_counters.py.
        turn_counts = new_turn_counts()
        if shared_page:
            tally(turn_counts, "extension_page_used")
        facts_shown: list = []          # the facts this reply is given for the question, marked on it so a short follow-up keeps them (backend/utils/recent_facts.py)
        llm_turn = llm_turns.begin(username)  # counts this turn's model calls, and adds them to this person's own count (backend/utils/llm_turns.py)
        if budget_state.get("paid") and budget_state.get("level") != budget_guard.BLOCKED:
            llm_turns.note_paid()  # paid for out of their own credit: counted under a paid: label and charged when it finishes (backend/utils/credits.py)
        if answers_an_opening:
            tally(turn_counts, "initiation_answered")
            if answered_kind == "interest":
                tally(turn_counts, "initiation_interest_answered")
        if answers_curiosity:
            tally(turn_counts, "curiosity_taken")
        if answers_shelf:
            tally(turn_counts, "shelf_taken")
        if offer_outcome:
            tally(turn_counts, "offer_taken" if offer_outcome == "taken" else "offer_passed")
            tally(turn_counts, "offer_taken_kind" if offer_outcome == "taken" else "offer_passed_kind", offer_kind_before)
        code_outcomes.tally_followup(turn_counts, code_followup)
        conversation_summary_utils.tally_turn(turn_counts, question, conversation_summary)      # "I already told you" messages, with and without a summary in force; counts only
        feeling_kind = feeling_questions.kind_of(question)  # which kind of question about Sonic's own feelings this is, if any (backend/utils/feeling_questions.py)
        if feeling_kind:
            tally(turn_counts, "feeling_asked", feeling_kind)

        def log_timings(grade: str, outcome: str):
            now = time.perf_counter()
            logger.info(
                "[TIMING] user=%s affiliate=%s grade=%s outcome=%s docs=%d "
                "preflight=%.2fs graph=%.2fs ttft=%.2fs total=%.2fs",
                username,
                requested_affiliate,
                grade,
                outcome,
                len(final_state.get("documents", []) or []),
                t_stream_start - t_auth_start,
                (t_graph_end - t_stream_start) if t_graph_end else -1,
                (t_first_token - t_auth_start) if t_first_token else -1,
                now - t_auth_start,
            )

        budget_view = budget_guard.public_view(budget_state, is_admin_user)
        if budget_view["level"] in (budget_guard.NOTICE, budget_guard.THROTTLED, budget_guard.BLOCKED) or budget_view.get("can_request_increase"):
            yield f"data: {json.dumps({'event': 'budget', **budget_view})}\n\n"
        if budget_guard.blocked(budget_state):
            # No model call at all. A person who has signalled risk still gets the human support line, in code.
            recent_user_messages = [question, *(m.content for m in chat_sessions[history_key][-10:] if isinstance(m, HumanMessage))]
            crisis = in_crisis(recent_user_messages)
            if crisis:
                log_safety_event(username, None, "quota", KIND_OUTAGE_FALLBACK)
            tally(turn_counts, "turn_failed", "quota")
            await asyncio.to_thread(record_turn_counts, turn_counts)
            llm_turns.finish(llm_turn, "blocked")
            await asyncio.to_thread(llm_usage.flush)
            logger.info("[budget] chat paused by the usage budget (crisis fallback: %s).", crisis)
            yield f"data: {json.dumps({'event': 'final_generation', 'text': budget_guard.blocked_reply(budget_state.get('resets_at'), crisis, budget_state.get('scope'))})}\n\n"
            return

        try:
            if settings.LOCAL_DEV:
                logger.info("--- [LOCAL DEV MODE] Bypassing Graph Workflow ---")
                final_state = {
                    "insight_answer": "Local dev mode active: Graph API bypassed.",
                    "relevance_grade": "conversational",
                    "target_scope": [request.affiliate],
                    "documents": [],
                    "messages": initial_state["messages"],
                    "original_question": question,
                    "workflowName": initial_state["workflowName"],
                    "requestId": initial_state["requestId"],
                }
            else:
                # 1. LIVE GRAPH EXECUTION & EVENT STREAMING
                logger.info("--- STARTING LIVE GRAPH EXECUTION ---")
                workflow = services.get("compiled_workflow")

                event_stream = workflow.astream_events(initial_state, version="v2", config=graph_config)
                async for event in event_stream:
                    # Stop (POST /api/chat/stop, backend/services/steering.py): the person asked for the turn to end, so the graph (slow tools included) does not run
                    # on for a reply nobody wants. A dropped CONNECTION does not stop it any more (2026-11-24): closing Safari or the phone suspending the page left
                    # "[Stopped by user]" for something the person never did; the turn now finishes on its own (backend/utils/detached_stream.py) and is saved.
                    # aclose() sends the generator a real cancellation signal rather than just abandoning it half-consumed.
                    if steering.stop_requested(history_key):
                        logger.info(f"[secure_chat] Stop requested mid-investigation for {history_key}; stopping graph execution.")
                        await event_stream.aclose()
                        chat_sessions[history_key].append(stamp(AIMessage(content="_[Stopped by user before responding]_", additional_kwargs=turn_tokens.marks(llm_turn, is_guest_username(username)))))
                        await asyncio.to_thread(save_conversation_turn, username, session_id, chat_sessions[history_key])
                        return
                    kind = event["event"]

                    # Catch Custom Thoughts emitted by your nodes via adispatch_custom_event
                    if kind == "on_custom_event" and event.get("name") == "trace_detail":
                        data = event.get("data", {})
                        node_progress_payload = {
                            "event": "node_progress",
                            "node": data.get("node", "system"),
                            "title": data.get("title", "Processing..."),
                            "detail": data.get("detail", ""),
                        }
                        # Only present when tool_agent_node's batching (the tool loop's
                        # "queries" support) actually ran this action concurrently alongside
                        # others in the same step — lets the frontend trace panel show that
                        # directly instead of the only way to confirm it being to read the
                        # backend log for repeated step numbers.
                        if data.get("batch_size"):
                            node_progress_payload["batch_index"] = data.get("batch_index")
                            node_progress_payload["batch_size"] = data.get("batch_size")
                        # Lets the browser attach the facts event below to this step (docs/trace-panel-verbose-plan.md).
                        if data.get("step_id"):
                            node_progress_payload["step_id"] = data.get("step_id")
                        # The tool's name only, so the browser can title the step in plain words.
                        if isinstance(data.get("tool"), str) and data.get("tool"):
                            node_progress_payload["tool"] = data["tool"]
                        if isinstance(data.get("subject"), str) and data.get("subject"):
                            node_progress_payload["subject"] = data["subject"]
                        # The last tool step a turn can take, and how a turn that used tools ended (backend/utils/loop_progress.py): fixed words only, so the page can style them.
                        if data.get("last_step") in ("progressing", "stalled", "unknown"):
                            node_progress_payload["last_step"] = data["last_step"]
                        if data.get("turn_end") in ("answered", "ran_out_progress", "ran_out_lost", "looped", "stopped_early"):
                            node_progress_payload["turn_end"] = data["turn_end"]
                        yield f"data: {json.dumps(node_progress_payload)}\n\n"
                        await asyncio.sleep(0.01)

                    # The measured facts for a finished trace step (already capped and masked by emit_trace_facts).
                    if kind == "on_custom_event" and event.get("name") == "trace_facts":
                        data = event.get("data", {})
                        if data.get("step_id") and isinstance(data.get("facts"), list):
                            yield f"data: {json.dumps({'event': 'trace_facts', 'step_id': data['step_id'], 'facts': data['facts']})}\n\n"
                            await asyncio.sleep(0.01)

                    # The capped, redacted excerpt of what a read step read (already checked by emit_trace_excerpt): live trace only, never saved or logged.
                    if kind == "on_custom_event" and event.get("name") == "trace_excerpt":
                        data = event.get("data", {})
                        if data.get("step_id") and isinstance(data.get("excerpt"), dict):
                            yield f"data: {json.dumps({'event': 'trace_excerpt', 'step_id': data['step_id'], 'excerpt': data['excerpt']})}\n\n"
                            await asyncio.sleep(0.01)

                    # The tool agent folded one or more mid-run steering messages into its work
                    # (backend/services/steering.py) — lets the browser mark them as taken into account.
                    if kind == "on_custom_event" and event.get("name") == "steer_applied":
                        data = event.get("data", {})
                        yield f"data: {json.dumps({'event': 'steer_applied', 'count': data.get('count', 0), 'step': data.get('step')})}\n\n"
                        await asyncio.sleep(0.01)

                    # The reasoner just read this message's emotional state: tell the browser which energy
                    # ceiling is in force so the mascot's mood follows it (backend/utils/emotion_utils.py).
                    if kind == "on_custom_event" and event.get("name") == "emotion":
                        data = event.get("data", {})
                        yield f"data: {json.dumps({'event': 'emotion', 'tier': data.get('tier', 'open')})}\n\n"
                        await asyncio.sleep(0.01)

                    # A view-only browserless.io LiveURL, emitted once tool_agent_node's browser_*
                    # actions actually open a session — lets the frontend embed a real-time watch
                    # link in the in-progress chat bubble (see backend/services/browser_tool.py).
                    if kind == "on_custom_event" and event.get("name") == "browser_live_view":
                        data = event.get("data", {})
                        yield f"data: {json.dumps({'event': 'browser_live_view', 'url': data.get('url', '')})}\n\n"
                        await asyncio.sleep(0.01)

                    # A validated set of edits Sonic proposes to the user's connected local folder
                    # (backend/services/local_edits.py). The browser renders it as a diff card and
                    # applies it only when the user presses Apply.
                    if kind == "on_custom_event" and event.get("name") == "local_edit_proposal":
                        llm_turn.proposal_files = [{"path": f.get("path"), "additions": f.get("additions", 0), "deletions": f.get("deletions", 0)} for f in (event.get("data", {}).get("files") or []) if isinstance(f, dict)]      # how big the change is, for a joke's trigger (backend/utils/jokes.py); never read for its paths
                        yield f"data: {json.dumps({'event': 'local_edit_proposal', **event.get('data', {})})}\n\n"
                        await asyncio.sleep(0.01)

                    # Plan first was on and this change request still could not be a plan turn: one line under the reply, saying why (the same "noted" line the page already shows).
                    if kind == "on_custom_event" and event.get("name") == "plan_skipped":
                        yield f"data: {json.dumps({'event': 'noted', 'text': str(event.get('data', {}).get('text', ''))})}\n\n"
                        await asyncio.sleep(0.01)

                    # A finished pull request review (backend/services/pr_review_service.py): the page draws a card with each finding and its Fix this, Dismiss and Copy buttons.
                    if kind == "on_custom_event" and event.get("name") == "pr_review_card":
                        yield f"data: {json.dumps({'event': 'pr_review_card', **event.get('data', {})})}\n\n"
                        await asyncio.sleep(0.01)

                    # Sonic put a file of their connected folder in the file pane (backend/utils/file_view.py): the page opens it there. Only the path travels; the page reads the file itself.
                    if kind == "on_custom_event" and event.get("name") == "show_file":
                        yield f"data: {json.dumps({'event': 'show_file', 'path': str(event.get('data', {}).get('path', ''))})}\n\n"
                        await asyncio.sleep(0.01)

                    # One question with a few options (backend/services/choice_cards.py): the page shows a card, and the answer goes back to the loop that is waiting for it.
                    if kind == "on_custom_event" and event.get("name") == "choice_card":
                        yield f"data: {json.dumps({'event': 'choice_card', **event.get('data', {})})}\n\n"
                        await asyncio.sleep(0.01)

                    # Sonic is looking at the tab of their own browser they chose (backend/services/tab_look.py): the page asks the extension and posts back what it read.
                    if kind == "on_custom_event" and event.get("name") == "tab_look":
                        yield f"data: {json.dumps({'event': 'tab_look', **event.get('data', {})})}\n\n"
                        await asyncio.sleep(0.01)

                    # A change to the person's Google Calendar (backend/services/change_cards.py): the page shows a card with what will change and Apply / Decline; the turn waits for the press.
                    if kind == "on_custom_event" and event.get("name") == "change_card":
                        yield f"data: {json.dumps({'event': 'change_card', **event.get('data', {})})}\n\n"
                        await asyncio.sleep(0.01)

                    # Sonic proposes a change to their memory.md (backend/utils/sonic_folder.py): the page shows the diff with Apply. Nothing is saved until it is applied.
                    if kind == "on_custom_event" and event.get("name") == "memory_proposal":
                        yield f"data: {json.dumps({'event': 'memory_proposal', **event.get('data', {})})}\n\n"
                        await asyncio.sleep(0.01)

                    # A check Sonic asks to run on the person's own machine (backend/utils/runner_jobs.py): the page shows a card with the exact command and Run / Cancel buttons.
                    if kind == "on_custom_event" and event.get("name") == "command_steps":
                        yield f"data: {json.dumps({'event': 'command_steps', **event.get('data', {})})}\n\n"
                    if kind == "on_custom_event" and event.get("name") == "runner_check":
                        yield f"data: {json.dumps({'event': 'runner_check', **event.get('data', {})})}\n\n"
                        await asyncio.sleep(0.01)

                    # Catch Final State when the graph finishes (Look for the final dictionary output)
                    if kind == "on_chain_end":
                        output = event.get("data", {}).get("output")
                        # Ensure we grab the actual state dict and not a sub-node return
                        if output and isinstance(output, dict) and "relevance_grade" in output:
                            final_state = output

            # Fallback just in case event streaming missed the final state dict
            if not final_state:
                final_state = await workflow.ainvoke(initial_state, config=graph_config)

            t_graph_end = time.perf_counter()
            # What their message read as, one word, kept with it in the saved conversation (backend/utils/emotion_utils.py MOOD_KEY). Never for a guest; before any save below.
            if not is_guest_username(username):
                note_mood(turn_message, final_state.get("message_mood"))
            # The message after a coding reply: did it read as pushback (backend/utils/code_outcomes.py)? The reasoner has just read its feeling, so this costs nothing; counts only, no text.
            pushback = code_outcomes.pushback_counts(code_followup, final_state.get("emotional_state"))
            if pushback:
                await asyncio.to_thread(record_turn_counts, pushback)
            # The mood gate for Sonic's OWN material (its habits, record cases, captures): frustration at the work, or a low that has eased, no longer silences it (backend/utils/emotion_utils.py
            # own_material_tier). The work is this message answering a coding reply, or this turn using the repo tools. Counted when it opened what the plain tier would have held.
            _mood_now = datetime.now(timezone.utc)
            own_tier = own_material_tier(final_state.get("emotional_state"), _mood_now,
                                         work_context=code_followup is not None or bool(set(llm_turn.tools) & code_outcomes.REPO_TOOLS))
            if own_tier != energy_tier(final_state.get("emotional_state"), _mood_now):
                tally(turn_counts, "own_material_opened")
            if code_followup is not None and not is_guest_username(username):
                # A signal about the PREVIOUS coding reply (backend/utils/experience_capture.py): the message after it read as pushback, or praised it. One small background call writes an abstract note, kept
                # pending until a person approves it on Sonic Health. Nothing from the turn is stored.
                capture_signal = "pushback" if pushback.get("code_pushback") else ("praise" if code_outcomes.is_praise(question) else None)
                if capture_signal:
                    previous_ai = next((m for m in reversed(chat_sessions[history_key][:-1]) if getattr(m, "type", "") == "ai"), None)
                    spawn_background_task(experience_capture.run_capture(
                        capture_signal, experience_capture.context_from_history(chat_sessions[history_key], question=question),
                        guest=False, risk_active=effective_risk(final_state.get("safety_state"), datetime.now(timezone.utc)) != RISK_NONE,
                        energy_tier=own_tier,
                        untrusted=bool((getattr(previous_ai, "additional_kwargs", None) or {}).get(experience_capture.UNTRUSTED_MARK)),
                    ))
            if leanings_before:
                # What followed a reply that used working leanings: counted per leaning, so over time it shows which ones earn their place. Counts only.
                await asyncio.to_thread(
                    record_turn_counts, leanings_utils.outcome_counts(leanings_before, pushback=bool(pushback.get("code_pushback")), praised=code_outcomes.is_praise(question)),
                )

            # 2. EVALUATE FINAL STATE & BUILD PROMPT
            relevance_grade = final_state.get("relevance_grade")
            insight_answer = final_state.get("insight_answer")
            documents = final_state.get("documents", [])

            if relevance_grade in ["hitl_approval_required", "action_complete"]:
                card_text = final_state.get("generation") or final_state.get("content_to_format") or (final_state.get("messages")[-1].content if final_state.get("messages") else "Action complete.")
                yield f"data: {json.dumps({'event': 'token', 'text': card_text})}\n\n"
                yield f"data: {json.dumps({'event': 'final_generation', 'text': card_text})}\n\n"
                # This branch returns early, bypassing the normal-path append/save below (line ~715-719) —
                # without persisting here, the card text (which classify_intent's card_marker detection
                # depends on finding in the PREVIOUS assistant message) never reaches chat_sessions, so a
                # later "approve" can never find it and always falls through to a fresh proposal instead
                # of executing.
                chat_sessions[history_key].append(stamp(AIMessage(content=card_text, additional_kwargs=turn_tokens.marks(llm_turn, is_guest_username(username)))))
                await asyncio.to_thread(save_conversation_turn, username, session_id, chat_sessions[history_key])
                t_first_token = time.perf_counter()
                log_timings(relevance_grade, "card")
                return

            # Single unified Voice Composer: one Sonic Assistant persona for every response
            # path, with only the grounding rules varying by source_type (assembled by
            # formatter_node into voice_payload — see backend/services/agent_workflow.py).
            payload = final_state.get("voice_payload") or {}
            source_type = payload.get("source_type", "kb_strict")
            # Crisis/safety level in force for this conversation (backend/utils/safety_utils.py). While one is
            # active the reply is always a conversational one, whatever route the message took: a person who
            # says they want to die must never get a knowledge-base refusal, a tool report or a data dump.
            safety_state = final_state.get("safety_state")
            risk_level = effective_risk(safety_state, datetime.now(timezone.utc))
            risk_fresh = bool(safety_state) and bool(safety_state.get("escalated")) and int(safety_state.get("turns_since", 1) or 0) == 0
            if risk_level != RISK_NONE and not is_guest_username(username):
                # Nothing proactive for as long as someone is in a safety context, and until the safety layer would relax this level (not a fixed week).
                spawn_background_task(asyncio.to_thread(initiation_utils.risk_escalated, username, risk_level))
            # What this turn's reply must do (work through the people in their life first; a human line only
            # when due), and the people Sonic remembers from earlier conversations to ask about by name.
            safety_interests = await asyncio.to_thread(remembered_interests, username) if risk_level != RISK_NONE else []
            # Getting to know them (backend/utils/life_picture.py): when they have asked to be asked about themselves. Counted once the reply has really asked.
            picture_on = life_picture.enabled() and not is_guest_username(username) and get_db() is not None
            picture_entry = None
            picture_taken = not is_closing_message(question) and not curiosity_utils.is_lull(question)          # more than an "ok" or a goodbye
            if picture_on and picture_before:
                if life_picture.passes(question):
                    tally(turn_counts, "picture_declined")
                    await asyncio.to_thread(life_picture.decline, get_db(), username, picture_before[1])
                elif picture_taken and life_picture.answers(question):
                    tally(turn_counts, "picture_answered")
                    if await asyncio.to_thread(life_picture.wonder_answered, get_db(), username, picture_before[1], note_fix_utils.previous_reply(chat_sessions[history_key])):
                        tally(turn_counts, "wonder_crossed")
            picture_invited = picture_on and not is_closing_message(question) and life_picture.invitation_live(chat_sessions[history_key], previous_marks, question)
            picture_topic = life_picture.standing_topic(chat_sessions[history_key]) if picture_invited else None          # "lets talk about my childhood": stay on it
            # In a safety context an answer that reads as low is listened to, not followed by another question; the invitation itself is always taken up.
            if picture_invited and risk_level != RISK_NONE and not risk_fresh and (life_picture.invites(question) or final_state.get("message_mood") not in NEGATIVE_VALENCES):
                picture_entry = await asyncio.to_thread(life_picture.invited_entry, get_db(), username, previous_marks, question, safety=True, topic=picture_topic)
            safety_plan = plan_safety_turn(
                risk_level, risk_fresh, safety_state, format_history_as_text(messages_state), final_state.get("original_question", question),
                people=await asyncio.to_thread(remembered_support_people, username) if risk_level != RISK_NONE else [],
                has_results=bool(payload.get("data") or documents),
                interests=safety_interests,
                # Once it is just them and Sonic, each listening reply does one thing a friend would, not the same thing twice running (backend/utils/after_ladder.py).
                move=after_ladder.choose(messages_state, fresh=risk_fresh, need=str((final_state.get("emotional_state") or {}).get("need") or ""), has_interests=bool(safety_interests)),
                invitation=picture_entry["block"] if picture_entry else "",
                invitation_must_ask=bool(picture_entry) and picture_entry["kind"] != life_picture.FOLLOW,
            )
            if picture_entry and not safety_plan.invited:
                picture_entry = None          # this turn has something more important to do
            drops_results = risk_level != RISK_NONE and not safety_plan.keeps_results     # a practical request below the top level keeps what the tools fetched
            if drops_results:
                source_type = "conversational"
            documents_sorted = sorted(documents, key=lambda d: d.metadata.get("priority", False), reverse=True)
            data = "" if drops_results else (payload.get("data") or format_docs(documents_sorted))
            kb_images = collect_kb_images(documents_sorted) if source_type in ("kb_strict", "kb_open") else []
            # Pictures Sonic made this turn (a card with the person's words on their photo) are shown the same way a library picture is.
            kb_images = [*kb_images, *(final_state.get("generated_images") or [])]

            # WHAT THEY WANT FROM SONIC, ASKED BEFORE THE REPLY IS WRITTEN (backend/utils/support_choice.py): at the start of a hard stretch the card goes up first and the turn waits, so one reply is
            # written, in the mode they tapped, about what they actually said. It waits HERE because everything below may depend on the pick. Never under a safety plan, for a guest, or when they have
            # already typed something more.
            support_offer = (support_pick is None and not is_guest_username(username) and choice_cards.enabled() and support_choice_utils.should_offer(
                final_state.get("emotional_state"), question, chat_sessions[history_key][:-1], page_can_show=bool(request.choice_cards),
                conversational=source_type == "conversational", closing=is_closing_message(question), safety_active=risk_level != RISK_NONE) and not steering.has_pending(history_key))
            if support_offer:
                support_card = support_choice_utils.card()
                support_choice_utils.show(username, support_card, turn_message)
                tally(turn_counts, "support_choice_offered")
                yield f"data: {json.dumps({'event': 'node_progress', 'node': 'formatter_node', 'title': 'Waiting for your pick...', 'detail': f'The reply is written either way after about {int(support_choice_utils.WAIT_SECONDS)} seconds.'})}\n\n"
                yield f"data: {json.dumps({'event': 'choice_card', **support_card})}\n\n"
                wait_outcome, picked = await support_choice_utils.wait_for_pick(support_card, turn_message)
                for _key, _count in support_choice_utils.counts_for_wait(wait_outcome, picked).items():
                    turn_counts[_key] = turn_counts.get(_key, 0) + _count
                if wait_outcome in (support_choice_utils.MOVED_ON, support_choice_utils.STOPPED):
                    # No reply to this message from this turn. What they said is still saved and remembered; a message they typed instead is sent by the page as the next one and answered in full.
                    if wait_outcome == support_choice_utils.STOPPED:
                        chat_sessions[history_key].append(stamp(AIMessage(content="_[Stopped by user before responding]_", additional_kwargs=turn_tokens.marks(llm_turn, is_guest_username(username)))))
                    await asyncio.to_thread(save_conversation_turn, username, session_id, chat_sessions[history_key])
                    if budget_guard.allows("memory_summaries", budget_state):
                        spawn_background_task(index_conversation_turn(
                            services.get("user_memory_vector_store"), username, question, "(No reply was written: they sent something else first.)", session_id, previous_reply))
                    if open_loops_utils.open_loops_enabled() and budget_guard.allows("open_loops", budget_state):
                        spawn_background_task(open_loops_utils.capture_open_loops(
                            username, question, await asyncio.to_thread(get_user_timezone, username), risk_active=False, previous_reply=previous_reply))
                    await asyncio.to_thread(record_turn_counts, turn_counts)
                    llm_turns.finish(llm_turn)
                    await asyncio.to_thread(llm_usage.flush)
                    log_timings(relevance_grade, wait_outcome)
                    yield f"data: {json.dumps({'event': 'final_generation', 'text': ''})}\n\n"
                    return

            # "I hear you" only when no recent reply opened with it (it had become a stamp: emotion_utils.HEAR_YOU_GAP).
            hear_you_ok = not opened_with_hear_you(earlier_ai_replies(chat_sessions[history_key], HEAR_YOU_GAP))
            emotional_context = safety_plan.context + build_emotional_context(
                final_state.get("emotional_state"), datetime.now(timezone.utc), safety=safety_plan.active, hear_you_ok=hear_you_ok
            )
            _mood = final_state.get("emotional_state") or {}
            if not hear_you_ok and emotional_context and _mood.get("read_this_turn") and not _mood.get("lift_this_turn") and _mood.get("valence") in low_moves.LOW_VALENCES:
                tally(turn_counts, "hear_you_held")
            # Something to do for a low person besides reflecting them back (backend/utils/low_moves.py): push back on a harsh self-judgment with a true fact, a pattern memory has seen,
            # or company in something they like. Chosen by code, at most one, never in a safety context. Facts are only read when the mood could qualify.
            # The repeat checks, run before the reply instead of only after it (backend/utils/reply_bans.py): what they would catch, worked out from the earlier replies, is told as plain bans.
            # The same gate and the same earlier replies as the check after the reply, which stays as the backstop.
            if not safety_plan.active and reply_bans.applies(_mood):
                _bans_block = reply_bans.build_block(reply_bans.bans(
                    [plain_quotes(r) for r in earlier_ai_replies(chat_sessions[history_key], RECYCLE_WINDOW)], final_state.get("original_question", question)))
                if _bans_block:
                    emotional_context += _bans_block
                    tally(turn_counts, "reply_bans_shown")
            # What the reply before this one did, against how this message read (backend/utils/what_lands.py): numbers only, for this person only. Never for a guest.
            _prev_kinds = what_lands.last_reply_kinds(chat_sessions[history_key])
            if _prev_kinds and not is_guest_username(username) and get_db() is not None:
                _landed = what_lands.outcome(_mood, question, is_closing_message(question))
                spawn_background_task(asyncio.to_thread(what_lands.record, get_db(), username, _prev_kinds, _landed))
                tally(turn_counts, "lands_recorded")
                if _landed == "lift":
                    tally(turn_counts, "lands_lift")
            low_move = None
            if not is_guest_username(username) and not safety_plan.active and _mood.get("read_this_turn") and _mood.get("valence") in low_moves.LOW_VALENCES:
                # The order of the moves follows what this person has lifted after before, once there is enough to go on; "just listen" and the reach dial decide which are allowed at all.
                _move_order = what_lands.order(await asyncio.to_thread(what_lands.load, get_db(), username), low_moves.KINDS)
                if tuple(_move_order) != tuple(low_moves.KINDS):
                    tally(turn_counts, "lands_ordered")
                low_move = low_moves.choose(
                    final_state.get("original_question", question), _mood,
                    facts=await asyncio.to_thread(lambda: load_user_facts(username)), interests=await asyncio.to_thread(remembered_interests, username),   # served from the in-memory copy
                    recent_messages=list(chat_sessions[history_key]), risk_active=risk_level != RISK_NONE, closing=is_closing_message(question),
                    support_mode=support_choice_utils.current_mode(chat_sessions[history_key]), reach=reach_level.level, prefer=_move_order,
                )
                if low_move:
                    emotional_context += low_moves.build_block(low_move)
                    tally(turn_counts, f"low_move_{low_move['kind']}")
            # Asked how they were, and answered far shorter than they usually do (backend/utils/flat_answer.py): conversation only, never in a safety context, never a goodbye, a card pick or an
            # attachment. A private line changes how the reply is written; only word counts are kept.
            if (not is_guest_username(username) and source_type == "conversational" and risk_level == RISK_NONE and not safety_plan.active and not is_closing_message(question)
                    and support_pick is None and not request.attachments and not previous_marks.get(code_outcomes.CODE_MARK)):
                _short = await asyncio.to_thread(flat_answer.check, get_db(), username, previous_reply, question)
                if _short is not None:
                    tally(turn_counts, "flat_answer_seen")
                if _short:
                    emotional_context += _short
                    tally(turn_counts, "flat_answer_noted")
            # A later, spaced-out check-in on a feeling that is still being carried, with no lift shown (backend/utils/emotion_checkin.py). Never inside a safety context: that layer has its own.
            if answers_checkin:
                tally(turn_counts, "emotion_checkin_still_low" if energy_tier(final_state.get("emotional_state"), datetime.now(timezone.utc)) == "subdued" else "emotion_checkin_eased")
            checkin_offered = emotion_checkin.due(
                final_state.get("emotional_state"), datetime.now(timezone.utc), chat_sessions[history_key],
                risk_active=risk_level != RISK_NONE, closing=is_closing_message(question), guest=is_guest_username(username),
            )
            if checkin_offered:
                emotional_context += emotion_checkin.build_block()
                tally(turn_counts, "emotion_checkin_offered")
            # A private note written before the reply to someone who is hurting (backend/utils/substance_note.py): OFF unless SUBSTANCE_NOTE=on, and only for the Claude Haiku base model, whose reasoner model writes it.
            if substance_note.enabled() and substance_note.applies(final_state.get("emotional_state"), datetime.now(timezone.utc), safety_active=safety_plan.active, source_type=source_type):
                _note_llm, _note_kind = reasoner_llm_for(reply_choice)
                if _note_kind == "haiku":
                    _note = await substance_note.write_note(_note_llm, format_history_as_text(messages_state), final_state.get("original_question", question))
                    substance_note.tally_turn(turn_counts, _note, tally)
                    emotional_context += substance_note.build_block(_note)
            user_tz = await asyncio.to_thread(get_user_timezone, username)
            today_local = local_today(user_tz)
            # A meeting the person started in THIS conversation with the Start office hours button (backend/utils/meetings.py): its agenda, last notes and prep, for as long as it runs.
            # Never for a guest, and set aside under a safety context (the person comes first); one indexed read when no meeting is running.
            meeting_context = ""
            if not is_guest_username(username) and risk_level == RISK_NONE and source_type == "conversational":
                await asyncio.to_thread(meetings_utils.record_reply_from_history, username, session_id, list(chat_sessions[history_key]), question)
            if not is_guest_username(username) and risk_level == RISK_NONE and source_type == "conversational":
                meeting_context = await asyncio.to_thread(meetings_utils.build_context_for_session, username, session_id, user_tz,
                                                         coaching_allowed=energy_tier(final_state.get("emotional_state"), datetime.now(timezone.utc)) == "open")
                if meeting_context:
                    tally(turn_counts, "meeting_turns")
            # Something they said was coming up, whose day has now passed, asked about once at the start of a
            # conversation (backend/utils/open_loops.py). The same gates as the relatable lines, plus: only at the
            # start of a conversation or after a real pause. It takes the turn's one proactive slot, so it also
            # suppresses a relatable line (and yields to encouragement, below).
            open_loop_entry = None
            if open_loops_utils.open_loops_enabled() and not is_guest_username(username):
                open_loop_entry = await asyncio.to_thread(
                    open_loops_utils.select_followup,
                    lambda: open_loops_utils.load_open_loops(username),
                    today=today_local, now=datetime.now(timezone.utc), last_message_at=last_message_at,
                    source_type=source_type, risk_active=risk_level != RISK_NONE,
                    energy_tier=energy_tier(final_state.get("emotional_state"), datetime.now(timezone.utc)),
                    closing=is_closing_message(question),
                )
            # What they have coming up today or tomorrow (a week when they ask about their plans), with every detail they never gave spelled out as NOT KNOWN, so the reply cannot fill
            # a gap with a guess (backend/utils/event_fields.py). Factual, so it is not held back by the emotional layer, but silent under a safety context and for a guest.
            events_context, events_shown = "", []
            if (open_loops_utils.open_loops_enabled() and not meeting_context and not is_guest_username(username) and risk_level == RISK_NONE
                    and source_type == "conversational" and not is_closing_message(question)):
                _upcoming = await asyncio.to_thread(open_loops_utils.load_open_loops_cached, username)
                _wide = event_fields.asks_about_plans(final_state.get("original_question", question))
                _today = datetime.fromisoformat(today_local).date()
                events_shown = event_fields.events_for_reply(_upcoming, _today, wide=_wide)
                if events_shown:
                    # For someone who turned calendar heads-ups on: the calendar fills a time or place they never gave, and a disagreement is recorded (their words win). Read-only, nothing stored
                    # (backend/utils/event_calendar.py).
                    events_shown = await asyncio.to_thread(event_calendar.with_calendar, username, user_tz, events_shown)
                events_context = event_fields.build_events_block(events_shown, _today, wide=_wide)
            # Something coming up on their calendar (backend/utils/calendar_headsups.py): off until they turn it on, one short line, only at the start of a conversation or at a lull, and never
            # in a meeting, under a safety context, on a closing message or while the emotional layer is holding things down. An event starting within about two hours outranks an open loop; otherwise it yields to it.
            headsup_entry = None
            if (not meeting_context and not is_guest_username(username) and risk_level == RISK_NONE and source_type == "conversational" and not is_closing_message(question)
                    and energy_tier(final_state.get("emotional_state"), datetime.now(timezone.utc)) == "open"
                    and (headsups_utils.is_return(last_message_at, datetime.now(timezone.utc)) or curiosity_utils.is_lull(question))):
                headsup_entry = await asyncio.to_thread(headsups_utils.headsup_for_turn, username, user_tz, allow_model=budget_guard.allows("calendar_headsups", budget_state))
            if headsup_entry and open_loop_entry:
                if headsup_entry["urgent"]:
                    open_loop_entry = None
                else:
                    headsup_entry = None
            # Computed once and threaded through the relatable line, both memory recalls and the shelf below: they all embed the identical question string this turn.
            question_embedding = await asyncio.to_thread(embed_text, question) if question else None
            # Occasionally Sonic may mention a habit of its own when what the user said genuinely overlaps with one
            # (backend/utils/relatable_utils.py), by a trigger word or by meaning; silent under a safety or held-down emotional context, on a closing
            # message, on grounded KB answers, and rate-limited.
            # Its takes on its interests, from pieces it really read (backend/utils/takes.py: approved, and the piece still live on the shelf), join the same pool, match, gates and placement.
            relatable_pool = RELATABLE_LINES + RELATABLE_INTERESTS + await asyncio.to_thread(takes_utils.live_takes, get_db())
            relatable_entry = None if (open_loop_entry or headsup_entry) else select_relatable(
                final_state.get("original_question", question), chat_sessions[history_key],
                source_type=source_type, risk_active=risk_level != RISK_NONE,
                energy_tier=own_tier,
                closing=is_closing_message(question),
                entries=relatable_pool,
                vector=question_embedding, vectors=await asyncio.to_thread(entry_vectors, embed_text, relatable_pool),
            )
            if relatable_entry:
                tally(turn_counts, "relatable_offered")
                if takes_utils.is_take(relatable_entry):
                    tally(turn_counts, "take_offered")
                if relatable_entry.get("match") == "meaning":
                    tally(turn_counts, "relatable_by_meaning")
            # What people commonly go through in the situation they just described, from the approved people notes (backend/utils/people_notes.py): found by meaning with the embedding computed above, for every base model.
            # Silent under a safety plan and on a closing message; an emotional context does not turn it off (those are the turns it is for).
            # A short update in a talk already under way is answered at its size: no note and no fact stacked onto it (backend/utils/emotion_utils.py quick_update).
            quick_line = quick_update(final_state.get("original_question", question), format_history_as_text(messages_state))
            people_note_entries = [] if quick_line else await asyncio.to_thread(
                people_notes_utils.select, final_state.get("original_question", question), get_db(), embed_text,
                source_type=source_type, risk_active=risk_level != RISK_NONE, closing=is_closing_message(question), vector=question_embedding,
            )
            people_notes_utils.tally_turn(turn_counts, people_note_entries, tally)
            # Two invented examples of Sonic's voice in a similar moment, from the approved voice examples (backend/utils/voice_examples.py), for every base model: what a rule cannot carry. Silent under a safety plan;
            # the light ones are never served in an emotional context.
            voice_example_entries = await asyncio.to_thread(
                voice_examples_utils.select, final_state.get("original_question", question), get_db(), embed_text,
                source_type=source_type, risk_active=risk_level != RISK_NONE, emotional_active=bool(emotional_context), vector=question_embedding,
            )
            voice_examples_utils.tally_turn(turn_counts, voice_example_entries, tally)
            # Reviewed facts about how this kind of situation works (backend/utils/situation_facts.py), for a hurting person only; none is used until a person approves it. They ride in the emotional context.
            situation_fact_entries = [] if quick_line else await asyncio.to_thread(
                situation_facts_utils.select, final_state.get("original_question", question), get_db(), embed_text,
                source_type=source_type, risk_active=risk_level != RISK_NONE, emotional_active=bool(emotional_context), vector=question_embedding,
            )
            situation_facts_utils.tally_turn(turn_counts, situation_fact_entries, tally)
            emotional_context += situation_facts_utils.build_block(situation_fact_entries)
            # Sonic's own measured track record (backend/utils/self_observations.py): only the approved observations
            # that apply to this turn, and only a few. Nothing under a safety context.
            self_knowledge_lines = await asyncio.to_thread(
                observations_for_turn, final_state.get("original_question", question),
                source_type=source_type, closing=is_closing_message(question), emotional_active=bool(emotional_context),
                risk_active=risk_level != RISK_NONE,
            )
            if self_knowledge_lines:
                tally(turn_counts, "observations_injected")
            # Encouragement for someone voicing self-doubt, only from evidence (what their own memory records as
            # achieved, or what they got through earlier in this conversation); never anything about Sonic's own past
            # (backend/utils/encouragement_utils.py). Silent under a safety context or acute distress, rate-limited,
            # and the memory read only happens once every cheap gate has passed.
            _emotion = final_state.get("emotional_state") or {}
            encouragement_entry = await asyncio.to_thread(
                select_encouragement, final_state.get("original_question", question), chat_sessions[history_key],
                lambda: load_user_facts(username),
                source_type=source_type, risk_active=risk_level != RISK_NONE,
                valence=str(_emotion.get("valence", "neutral")),
                intensity=effective_intensity(_emotion, datetime.now(timezone.utc)),
                closing=is_closing_message(question),
            )
            if encouragement_entry:
                tally(turn_counts, "encouragement_offered")
                open_loop_entry = None  # someone voicing self-doubt gets that, not a "how did it go"
                headsup_entry = None    # nor a calendar line
            if open_loop_entry:
                tally(turn_counts, "open_loop_offered")
            if headsup_entry:
                tally(turn_counts, "headsup_offered")
            # What has changed about Sonic itself (backend/components/sonic_changelog.py): said when asked what's new or
            # what it can do, and only rarely volunteered, never when another proactive item already took the turn.
            self_history = select_self_history(
                final_state.get("original_question", question), chat_sessions[history_key],
                source_type=source_type, risk_active=risk_level != RISK_NONE,
                energy_tier=energy_tier(final_state.get("emotional_state"), datetime.now(timezone.utc)),
                closing=is_closing_message(question),
                proactive_taken=bool(open_loop_entry or headsup_entry or relatable_entry or encouragement_entry),
            )
            if self_history:
                tally(turn_counts, "self_history_offered")
            # "What do you have planned later / what did you do today?": answered from the real schedule and the real run records, in the person's own
            # time (backend/utils/routines.py). Not under a safety context, and not on a closing message.
            routines_context = ""
            if (risk_level == RISK_NONE and source_type == "conversational" and not is_closing_message(question)
                    and (routines_utils.asks_about_routines(final_state.get("original_question", question))
                         # "yes you do" after a denial of its jobs is the same question, and must get the same true record
                         or routines_utils.follows_routines_ask(question, routines_utils.previous_reply(chat_sessions[history_key])))):
                routines_context = await asyncio.to_thread(
                    lambda: routines_utils.build_routines_context(get_db(), user_tz, is_admin=is_admin_user)
                    + ("" if is_guest_username(username) else user_tasks_utils.build_tasks_context(get_db(), username, user_tz) + meetings_utils.build_schedule_context(username, user_tz))
                )
                # "What have you been up to" also covers what was handled in the last day (chat turns, scheduled tasks), from the shared status snapshot (backend/utils/self_report.py).
                routines_context += self_report_utils.activity_block(await asyncio.to_thread(self_report_utils.snapshot, get_db()), admin=is_admin_user)
                tally(turn_counts, "routines_offered")
            # They mention office hours: the feature (a check-in they start with a button, backend/utils/meetings.py). The reply model has no other definition of it. Not while a meeting is running (that has its
            # own section), not under a safety context, not for a guest; the schedule part is left to the routines answer when that is already in this prompt.
            office_hours_context = ""
            if (not meeting_context and risk_level == RISK_NONE and source_type == "conversational" and not is_guest_username(username)
                    and meetings_utils.mentions_office_hours(final_state.get("original_question", question))):
                office_hours_context = await asyncio.to_thread(meetings_utils.build_office_hours_context, username, user_tz, with_schedule=not routines_context)
            # "What are you going to follow up on / do you have anything planned for me?", and the same when asked what it has planned (backend/utils/followups.py):
            # the person's own open loops, quiet goals and Message First setting, said only as what can come up when they next open a conversation. Never for a guest.
            followups_context = ""
            if (risk_level == RISK_NONE and source_type == "conversational" and not is_closing_message(question) and not is_guest_username(username)
                    and (followups_utils.asks_about_followups(final_state.get("original_question", question)) or bool(routines_context))):
                followups_context = await asyncio.to_thread(followups_utils.build_followups_context, username, user_tz)
                if followups_context:
                    tally(turn_counts, "followups_offered")
            # Results of the tasks this person set up (backend/utils/user_tasks.py): mentioned once when they are back, or told when asked. Never for a guest, under a
            # safety context, on a closing message, while the emotional layer is holding things down, or on a turn another proactive item already took.
            task_results_context, task_result_ids = "", []
            if (risk_level == RISK_NONE and source_type == "conversational" and not is_closing_message(question) and not is_guest_username(username) and not open_loop_entry and not meeting_context):
                _asked_results = user_tasks_utils.asks_about_task_results(final_state.get("original_question", question))
                _now = datetime.now(timezone.utc)
                if _asked_results or (user_tasks_utils.is_return(last_message_at, _now) and energy_tier(final_state.get("emotional_state"), _now) == "open"):
                    task_results_context, task_result_ids = await asyncio.to_thread(user_tasks_utils.build_results_context, username, asked=_asked_results)
                    if task_results_context:
                        tally(turn_counts, "task_results_offered")
            # One of their applied code changes that never made it into their main branch (backend/utils/edit_landing.py): asked about once, when they are back, on a turn nothing else took.
            edit_landing_context, edit_landing_row = "", None
            if (risk_level == RISK_NONE and source_type == "conversational" and not is_closing_message(question) and not is_guest_username(username) and not open_loop_entry
                    and not meeting_context and not task_results_context):
                _now = datetime.now(timezone.utc)
                if user_tasks_utils.is_return(last_message_at, _now) and energy_tier(final_state.get("emotional_state"), _now) == "open":
                    edit_landing_row = await asyncio.to_thread(edit_landing.to_ask, get_db(), username, _now)
                    if edit_landing_row:
                        edit_landing_context = edit_landing.question_block(edit_landing_row, user_tz)
            # "What did I log this week?": their own progress notes (backend/utils/progress_notes.py), only when asked. Never for a guest or under a safety context.
            progress_notes_context = ""
            if (risk_level == RISK_NONE and source_type == "conversational" and not is_closing_message(question) and not is_guest_username(username)
                    and progress_notes_utils.asks_about_notes(final_state.get("original_question", question))):
                def _read_progress_notes():
                    _db = get_db()
                    if _db is None:
                        return ""
                    _names = {m["id"]: m.get("name", "") for m in meetings_utils.list_meetings(_db, username)}
                    return progress_notes_utils.build_asked_context(
                        progress_notes_utils.list_notes(_db, username, 20)[::-1], progress_notes_utils.count_this_week(_db, username, user_tz), meeting_names=_names)
                progress_notes_context = await asyncio.to_thread(_read_progress_notes)
            # Only when asked "how long have we been talking?": the earliest saved conversation, as a plain fact with no
            # feeling or milestone attached (backend/utils/duration_utils.py). Never for guests, whose "we" is many people.
            duration_context = ""
            if (source_type == "conversational" and risk_level == RISK_NONE and not is_guest_username(username)
                    and duration_utils.asks_how_long(final_state.get("original_question", question))):
                duration_context = duration_utils.build_duration_context(
                    await asyncio.to_thread(duration_utils.conversation_facts, username), datetime.now(timezone.utc), user_tz,
                )
                tally(turn_counts, "duration_offered")
            callback_offered = False
            shared_moment = None          # a moment from their history with Sonic that this message called up (backend/utils/shared_moments.py)
            callback_at_lull = False
            lean_entry = None
            # A plain conversation turn in a conversation that has working notes (backend/utils/working_state.py): the reply may refer back to what was decided. Not on a tool-agent turn (it had
            # them already), not when the person is emotional or in a safety context.
            working_notes_for_reply = working_state_utils.for_chat_turn(
                working_notes, tool_agent_turn=final_state.get("relevance_grade") == "tool_agent", emotional=bool(emotional_context), risk_active=risk_level != RISK_NONE,
                guest=is_guest_username(username),
            )
            if working_notes_for_reply:
                tally(turn_counts, "working_notes_chat_read")
            prompt = build_voice_prompt(
                grounding_block=GROUNDING_BLOCKS.get(source_type, KB_STRICT_GROUNDING),
                data=(data + practice_tab_placement.voice_note(len(llm_turn.practice_tabs))) if llm_turn.practice_tabs else data,          # on a turn that made a tab: keep each [[tab N]] marker line
                turn_record_context=writer_turn_record(dict(llm_turn.tools), list(llm_turn.applied)),
                history=format_history_as_text(messages_state),
                question=final_state.get("original_question", question),
                affiliate_override=get_affiliate_override(requested_affiliate),
                insight=payload.get("insight") or "",
                emotional_context=emotional_context,
                relatable_context=build_relatable_block(relatable_entry),
                people_notes_context=people_notes_utils.build_block(people_note_entries),
                voice_examples_context=voice_examples_utils.build_block(voice_example_entries),
                encouragement_context=build_encouragement_block(encouragement_entry),
                open_loop_context=open_loops_utils.build_open_loop_block(open_loop_entry, today_local) + events_context + ((final_state.get("reminder_line") or initial_state["reminder_line"]) + initial_state["run_line"] if risk_level == RISK_NONE else ""),
                headsup_context=headsups_utils.build_headsup_block(headsup_entry, bool(headsup_entry and headsup_entry.get("discreet"))),
                working_notes_context=working_notes_for_reply,
                conversation_summary_context=conversation_summary,
                self_history_context=build_self_history_block(self_history),
                routines_context=routines_context,
                followups_context=followups_context,
                task_results_context=task_results_context,
                edit_landing_context=edit_landing_context,
                progress_notes_context=progress_notes_context,
                meeting_context=meeting_context,
                office_hours_context=office_hours_context,
                duration_context=duration_context,
                self_knowledge_context=build_self_knowledge_block(
                    self_knowledge_lines, asks_about_itself(final_state.get("original_question", question))
                ),
                # With an emotional or safety context in force, the time block stays purely factual and defers to
                # it: the energy ceiling is decided there, not by how long they were away.
                time_context=build_time_context(
                    user_tz,
                    last_message_at=last_message_at,
                    defer_to_emotion=bool(emotional_context),
                ),
            )
            library_images = [img for img in kb_images if not img.get("generated")]       # a card Sonic made says what it is in its own facts, and must not be "described"
            if library_images:
                # The composer has no innate way to know an image will actually be rendered
                # alongside this response — without this, the model falls back on its default
                # "I'm text-only" assumption and apologizes for a limitation that no longer applies.
                image_names = ", ".join(img["filename"] for img in library_images)
                prompt = prompt + IMAGE_RENDERING_NOTE_TEMPLATE.format(image_names=image_names)

            if kb_images:
                yield f"data: {json.dumps({'event': 'kb_images', 'images': kb_images})}\n\n"
            # What a "Source: Memory" citation shows when clicked: the notes that matched and the saved facts that relate to the question (backend/utils/memory_sources.py).
            memory_source_view = None if is_guest_username(username) else memory_sources.from_documents(documents_sorted)
            if memory_source_view:
                yield f"data: {json.dumps({'event': 'memory_sources', **memory_source_view})}\n\n"

            # Announce LLM generation start
            yield f"data: {json.dumps({'event': 'node_progress', 'node': 'formatter_node', 'title': 'Writing the answer...', 'detail': f'Synthesizing final answer for {question[:30]}...'})}\n\n"
            # Everything below that reads the database or the embeddings API is synchronous; run directly on the event loop, one slow read
            # froze the whole server (a 4 MB fact list took 41 s), so each goes to a worker thread. The fact list is read once here, which
            # also fills the in-memory copy the calls after it use (backend/utils/memory_utils.py).
            await asyncio.to_thread(load_user_facts, username)
            guardrail_context = await asyncio.to_thread(fetch_relevant_corrections, username, question)
            # question_embedding (computed above, before the relatable line) is threaded through both fact + semantic memory recall — they embed the identical question string this turn.
            memory_context = await asyncio.to_thread(lambda: fetch_relevant_user_facts(username, question, precomputed_embedding=question_embedding, messages=chat_sessions[history_key], counts=turn_counts, shown=facts_shown))
            goal_nudge_context = "" if (risk_level != RISK_NONE or open_loop_entry) else await asyncio.to_thread(fetch_goal_nudge_context, username)

            if guardrail_context:
                tally(turn_counts, "guardrail_applied")
                prompt = prompt + guardrail_context
                # Emit trace event to frontend execution trace drawer!
                yield f"data: {json.dumps({'event': 'node_progress', 'node': 'self_correction_guardrail', 'title': 'Applying Lessons Learned Guardrail', 'detail': f'Injected past failure constraint into context prompt.'})}\n\n"

            profile_block = profile_utils.build_profile_block(user_profile)
            if profile_block:
                prompt = prompt + profile_block
            # The start of their memory.md (backend/utils/sonic_folder.py top_block), bounded and marked as data. Left out in a safety context, and for guests, who have none.
            if not is_guest_username(username) and risk_level == RISK_NONE and not safety_plan.active:
                memory_top = await asyncio.to_thread(sonic_folder_utils.safe_top_block, get_db, username)
                if memory_top:
                    tally(turn_counts, "memory_top_shown")
                    prompt = prompt + memory_top
            if memory_context:
                prompt = prompt + memory_context
                yield f"data: {json.dumps({'event': 'node_progress', 'node': 'user_memory', 'title': 'Applying known user context', 'detail': 'Injected saved preferences/facts into context prompt.'})}\n\n"

            if goal_nudge_context:
                prompt = prompt + goal_nudge_context
                yield f"data: {json.dumps({'event': 'node_progress', 'node': 'goal_nudge_checkin', 'title': 'Checking in on a stale goal', 'detail': 'Injected a stale goal/project check-in into context prompt.'})}\n\n"

            # The unified voice prompt's {data} slot is populated from voice_payload/documents
            # above, but attachment summaries are appended separately here (unchanged) since
            # they're always relevant to this specific turn regardless of source_type.
            attachment_docs = [d for d in documents if d.metadata.get("source") == "user_attachment_summary"] + steer_files.documents(history_key)      # and what they added while it worked
            if attachment_docs:
                attachment_context = (
                    "\n\nATTACHED FILE CONTENT (from this turn — you have already seen and "
                    "processed this, never claim you cannot see it):\n"
                    + "\n\n".join(d.page_content for d in attachment_docs) + "\n"
                )
                prompt = prompt + attachment_context
                yield f"data: {json.dumps({'event': 'node_progress', 'node': 'attachment_context', 'title': 'Applying attached file content', 'detail': 'Injected description of the attached file into context prompt.'})}\n\n"

            # What an attachment from EARLIER in this conversation showed (backend/utils/attachment_utils.py): without it a follow-up said it could not remember the picture. Looked up only when an earlier
            # message carried a file, never for a guest, and not when the knowledge-base route already put the session's documents in.
            if not is_guest_username(username) and attachments_earlier_in(chat_sessions[history_key]) and not any(d.metadata.get("source") == "session_vector_store" for d in documents):
                earlier_attachment_context = await asyncio.to_thread(earlier_attachments_block, username, session_id, [file.filename for file in (request.attachments or [])] + steer_files.names(history_key))
                if earlier_attachment_context:
                    prompt = prompt + earlier_attachment_context
                    yield f"data: {json.dumps({'event': 'node_progress', 'node': 'earlier_attachments', 'title': 'Remembering what you attached earlier', 'detail': 'Added what an earlier attachment in this conversation showed.'})}\n\n"

            prompt = prompt + paperwork_utils.build_paperwork_block(question, bool(attachment_docs), [d.page_content for d in attachment_docs])

            # A piece Sonic has really read whose meaning overlaps what they just said (backend/utils/relevant_findings.py): takes the turn's one proactive slot ahead of a memory
            # callback, so a real overlap is not lost to a routine follow-up. Never for a guest or under a safety context.
            # What home Sonnet or Muse passed to Sonic in the last day and this chat shows (backend/utils/peer_asks.py): Sonic is told of it without the person having to ask any particular way.
            notes_block, notes_told = "", []
            if (not is_guest_username(username) and risk_level == RISK_NONE and not meeting_context
                    and (await asyncio.to_thread(sonnet_gate.allowed, username) or await asyncio.to_thread(_muse_allowed, username))):
                notes_block, notes_told = await asyncio.to_thread(peer_asks.for_turn, get_db(), username, session_id)
                prompt = prompt + notes_block
            talks_block = ""
            if final_state.get("talks_asked") and risk_level == RISK_NONE and not meeting_context:          # whatever route the turn took: one that also looked something up gets the record too
                talks_block = await asyncio.to_thread(agent_talks.block, get_db(), username, messages_state)
                prompt = prompt + talks_block
                if agent_talks.NOTHING_ON_RECORD not in talks_block:
                    tally(turn_counts, "talks_recalled")
                yield f"data: {json.dumps({'event': 'node_progress', 'node': 'agent_talks', 'title': 'Reading back my check-ins and group chats', 'detail': 'Answering from the saved record.'})}\n\n"
            # What a write-up found, when this message is about one (looked up above).
            write_up_block = ""
            # In a meeting only when they asked: one merely mentioned before waits.
            if write_up_turn["block"] and risk_level == RISK_NONE and (write_up_turn["asked"] or not meeting_context):
                write_up_block = write_up_turn["block"]
                prompt = prompt + write_up_block
                await asyncio.to_thread(write_ups_utils.heard_of, get_db(), username, write_up_turn["id"], bool(write_up_turn["asked"]))
            finding_offer = None
            if source_type == "conversational" and not is_guest_username(username) and risk_level == RISK_NONE and not meeting_context and not talks_block and not write_up_block and not shelf_utils.asks_what_reading(question):
                finding_offer = await asyncio.to_thread(
                    relevant_findings.select, get_db(), username, question, chat_sessions[history_key],
                    source_type=source_type, risk_active=False, energy_tier=energy_tier(final_state.get("emotional_state"), datetime.now(timezone.utc)),
                    proactive_taken=bool(open_loop_entry or headsup_entry or task_results_context or relatable_entry or encouragement_entry or self_history or goal_nudge_context),
                    user_profile=user_profile, embed=embed_text, vector=question_embedding, counts=turn_counts,
                )
                if finding_offer:
                    prompt = prompt + shelf_utils.build_shelf_block(finding_offer)
            if source_type == "conversational":
                recall_stats: dict = {}
                semantic_memory_context = await recall_with_second_look(
                    services.get("user_memory_vector_store"), username, question,
                    precomputed_embedding=question_embedding,
                    context_query=context_query_for(chat_sessions[history_key], question),
                    stats=recall_stats,
                )
                tally_recall(turn_counts, recall_stats, tally)
                if semantic_memory_context:
                    prompt = prompt + semantic_memory_context
                    # Invites one explicit connection to what was recalled (backend/utils/shared_history.py); quiet under
                    # the same gates as the other proactive items, and rate-limited.
                    # At a lull a callback is the conversation's one extender (backend/utils/curiosity.py): it follows the same once-per-
                    # conversation and per-person limits, and is framed as something to pick back up, not a link to what they just said.
                    callback_lull = curiosity_utils.is_lull(question)
                    callback_slot_ok = (not finding_offer) and ((not callback_lull) or (
                        profile_utils.offers_allowed(user_profile)
                        and curiosity_utils.slot_open(question, chat_sessions[history_key], source_type=source_type, risk_active=False,
                                                  energy_tier="open", proactive_taken=False, max_offers=reach_level.extenders)
                        and not curiosity_utils.last_reply_asked(chat_sessions[history_key])
                        and await asyncio.to_thread(offer_response.pacing, get_db(), username, None, counts=turn_counts, gap_hours=reach_level.gap_hours) == offer_response.CLEAR
                    ))
                    if callback_slot_ok and callback_allowed(
                        True, chat_sessions[history_key], source_type=source_type, risk_active=risk_level != RISK_NONE,
                        energy_tier=energy_tier(final_state.get("emotional_state"), datetime.now(timezone.utc)),
                        closing=is_closing_message(question),
                        proactive_taken=bool(open_loop_entry or headsup_entry or task_results_context or meeting_context or relatable_entry or encouragement_entry or self_history),
                    ):
                        prompt = prompt + build_callback_block(lull=callback_lull)
                        callback_offered = True
                        callback_at_lull = callback_lull
                        tally(turn_counts, "callback_offered")
                    yield f"data: {json.dumps({'event': 'node_progress', 'node': 'user_memory_recall', 'title': 'Recalling relevant memory', 'detail': 'Found semantically relevant past context.'})}\n\n"
            elif final_state.get("relevance_grade") == "tool_agent":
                # A tool turn knows the history too, as background only: no callback and nothing that invites bringing it up.
                recall_stats = {}
                background_context = await recall_as_background(
                    services.get("user_memory_vector_store"), username, question,
                    precomputed_embedding=question_embedding,
                    context_query=context_query_for(chat_sessions[history_key], question),
                    stats=recall_stats,
                )
                tally_background_recall(turn_counts, recall_stats, tally)
                if background_context:
                    prompt = prompt + background_context
                    yield f"data: {json.dumps({'event': 'node_progress', 'node': 'user_memory_recall', 'title': 'Recalling relevant memory', 'detail': 'Found semantically relevant past context.'})}\n\n"
            # At a real lull, or when they touch a topic Sonic has read about, offers ONE thing of its own: an item from its reading shelf
            # (backend/utils/reading_shelf.py) or, with nothing to offer, the plain open question (backend/utils/curiosity.py). Both use the
            # turn's one proactive slot, so they only get it when nothing else took it, and share the per-conversation and per-person limits.
            # Asking what it has been reading is answered from the shelf whatever else is going on.
            curiosity_invited = False
            wondered = None          # a question off curiosity.md offered at this lull (backend/utils/curiosity_chat.py)
            # A page, chart or the like asked for (backend/utils/page_requests.py). Decided here because a turn that writes one has nothing to do with curiosity.md.
            page_kind_asked = None if (risk_level != RISK_NONE or username == "guest_bty") else page_requests.kind(final_state.get("original_question", question), chat_sessions[history_key], folder=folder_usable_here)
            # Whether this turn has anything to do with curiosity.md, decided once: a question picked for the lull is then certain to reach the model.
            curiosity_ok = get_db() is not None and curiosity_chat.may_use(source_type=source_type, guest=is_guest_username(username), allowed=await asyncio.to_thread(sonnet_gate.allowed, username), risk=risk_level != RISK_NONE or safety_plan.active,
                                                                          closing=is_closing_message(question), page=bool(page_kind_asked), open_mood=energy_tier(final_state.get("emotional_state"), datetime.now(timezone.utc)) == "open")
            shelf_offer = None
            clarify_entry = None
            # A question about its reading, or a short retry of one ("can you try now?"): see backend/utils/reading_shelf.py.
            reading_asked = shelf_utils.asks_what_reading(question) or shelf_utils.follows_reading_ask(question, shelf_utils.recent_user_text(chat_sessions[history_key]))
            if (source_type != "conversational" and not is_guest_username(username) and risk_level == RISK_NONE and shelf_utils.shelf_enabled()
                    and reading_asked and get_db() is not None):
                # Asked about its reading on a turn the router sent to a tool or search path: the shelf still answers, otherwise the model improvises from the
                # tools it does have ("check the admin endpoint", "the logs show nothing") and denies the reading it really did.
                shelf_offer = await asyncio.to_thread(shelf_utils.offer_for_turn, get_db(), username, question, listing=True, topic_ok=False, lull_ok=False)
                prompt = prompt + shelf_utils.build_listing_block(shelf_offer)
            if source_type == "conversational" and not is_guest_username(username) and risk_level == RISK_NONE:
                slot = dict(
                    source_type=source_type, risk_active=False,
                    energy_tier=energy_tier(final_state.get("emotional_state"), datetime.now(timezone.utc)),
                    proactive_taken=bool(open_loop_entry or headsup_entry or task_results_context or meeting_context or relatable_entry or encouragement_entry or self_history
                                         or callback_offered or goal_nudge_context or finding_offer or talks_block),
                )
                # A shared moment (backend/utils/shared_moments.py): something real from their history with Sonic that THIS message calls up by a cue, and that they
                # approved. It takes the turn's one slot, ahead of a getting-to-know-you question (their own words asked for it).
                if not slot["proactive_taken"] and get_db() is not None:
                    shared_moment = shared_moments.pick(
                        await asyncio.to_thread(shared_moments.approved_for, get_db(), username), question, chat_sessions[history_key],
                        now=datetime.now(timezone.utc), closing=is_closing_message(question), **slot,
                    )
                    if shared_moment:
                        prompt = prompt + shared_moments.build_block(shared_moment)
                        slot["proactive_taken"] = True
                        tally(turn_counts, "shared_moment_offered")
                # A getting-to-know-you question (backend/utils/clarifications.py): takes the turn's one slot, so nothing below stacks with it.
                clarify_level = clarify_utils.level_of(user_profile)
                if (clarify_utils.clarify_enabled() and clarify_level != clarify_utils.LESS and not slot["proactive_taken"] and slot["energy_tier"] == "open"
                        and not is_closing_message(question) and not curiosity_utils.last_reply_asked(chat_sessions[history_key]) and get_db() is not None
                        and not reading_asked and not picture_invited):
                    clarify_entry = await asyncio.to_thread(clarify_utils.select_question, get_db(), username, clarify_level, datetime.now(timezone.utc))
                    if clarify_entry:
                        parent_text = await asyncio.to_thread(
                            lambda: clarify_utils.parent_text_for(load_user_facts(username), clarify_entry.get("parent_fact_id")))
                        prompt = prompt + clarify_utils.build_question_block(clarify_entry, parent_text)
                        slot["proactive_taken"] = True
                # A question about a part of their life Sonic does not know well (backend/utils/life_picture.py). Invited or a follow-up on their answer, or at a hello or a relaxed message when the slot is
                # free. Its own mood gate: a mild or eased low does not stop it.
                if picture_on and not clarify_entry and not reading_asked and not is_closing_message(question):
                    picture_entry = await asyncio.to_thread(
                        life_picture.turn_entry, get_db(), username, clarify_level, previous_marks, question, datetime.now(timezone.utc),
                        invited=picture_invited, taken=picture_taken, user_turns=curiosity_utils.user_turns(chat_sessions[history_key]), topic=picture_topic,
                        free=not slot["proactive_taken"] and own_material_tier(final_state.get("emotional_state"), datetime.now(timezone.utc), work_context=False) == "open")
                    if picture_entry:
                        prompt = prompt + picture_entry["block"]
                        slot["proactive_taken"] = True
                asked_listing = shelf_utils.shelf_enabled() and (reading_asked or shelf_utils.asks_about_day(question))
                offers = profile_utils.offers_allowed(user_profile)  # the person's own switch for Sonic bringing something up by itself
                topic_ok = offers and shelf_utils.shelf_enabled() and shelf_utils.topic_for(question) is not None and curiosity_utils.slot_open(
                    question, chat_sessions[history_key], min_turns=2, max_offers=reach_level.extenders, **slot)
                lull_ok = offers and curiosity_utils.curiosity_allowed(question, chat_sessions[history_key], max_offers=reach_level.extenders, **slot)
                # A softer lull (a short reaction like "huh, that makes sense now") may also bring up a shelf item, never the plain question, and only after its own
                # longer gap since the last shelf item this person was offered (backend/utils/reading_shelf.py soft_gap_clear).
                soft_ok = bool(not lull_ok and offers and shelf_utils.shelf_enabled() and shelf_utils.soft_lulls_enabled() and curiosity_utils.is_soft_lull(question)
                               and curiosity_utils.slot_open(question, chat_sessions[history_key], max_offers=reach_level.extenders, **slot)
                               and not curiosity_utils.last_reply_asked(chat_sessions[history_key]))
                db_for_shelf = get_db()
                if asked_listing and db_for_shelf is not None:
                    shelf_offer = await asyncio.to_thread(
                        shelf_utils.offer_for_turn, db_for_shelf, username, question, listing=True, topic_ok=False, lull_ok=False,
                        framing="" if reading_asked else "day")
                elif (topic_ok or lull_ok or soft_ok) and await asyncio.to_thread(
                        offer_response.pacing, get_db(), username, None, counts=turn_counts, gap_hours=reach_level.gap_hours) == offer_response.CLEAR:
                    if soft_ok and not (topic_ok or lull_ok) and db_for_shelf is not None:
                        soft_ok = shelf_utils.soft_gap_clear(await asyncio.to_thread(shelf_utils.last_shelf_offer_at, db_for_shelf, username))
                    if db_for_shelf is not None and (topic_ok or lull_ok or soft_ok):
                        shelf_offer = await asyncio.to_thread(
                            shelf_utils.offer_for_turn, db_for_shelf, username, question, listing=False, topic_ok=bool(topic_ok), lull_ok=bool(lull_ok),
                            soft_ok=soft_ok, context=shelf_utils.recent_user_text(chat_sessions[history_key]),
                        )
                    if shelf_offer and shelf_offer["kind"] != "listing" and profile_utils.touches_avoided(
                            f"{shelf_offer['item'].get('title', '')} {shelf_offer['item'].get('summary', '')} {shelf_offer['item'].get('topic', '')}", user_profile):
                        shelf_offer = None  # the person asked not to have this subject brought up
                    if shelf_offer is None and lull_ok:
                        if curiosity_ok:          # a question off curiosity.md comes first
                            wondered = await asyncio.to_thread(curiosity_chat.next_to_ask, get_db(), username, lambda text: profile_utils.touches_avoided(text, user_profile))
                            curiosity_invited = bool(wondered)
                    if shelf_offer is None and lull_ok and not wondered:
                        # Nothing on the shelf this person has not seen and no earlier conversation to pick back up: one of Sonic's own leanings
                        # (curated, said once to each person), and only with none left, the plain open question.
                        from backend.components.sonic_profile import INTERESTS as _LEANINGS

                        avoided_leanings = [e["id"] for e in _LEANINGS if profile_utils.touches_avoided(e["line"], user_profile)]
                        lean_entry = curiosity_utils.pick_lean(list(await asyncio.to_thread(curiosity_utils.lean_seen, username)) + avoided_leanings)
                        if lean_entry:
                            prompt = prompt + curiosity_utils.build_lean_block(lean_entry)
                        else:
                            prompt = prompt + curiosity_utils.build_curiosity_block()
                            curiosity_invited = True
                            tally(turn_counts, "curiosity_invited")
                if shelf_offer:
                    prompt = prompt + (shelf_utils.build_listing_block(shelf_offer) if shelf_offer["kind"] == "listing" else shelf_utils.build_shelf_block(shelf_offer))
                elif finding_offer:
                    shelf_offer = finding_offer      # already in the prompt (above); from here it is handled like any shelf offer: checked, counted, and spent only if the reply used it
                # Sonic's own working leanings, and a real case from its own record when one genuinely fits (backend/utils/character.py): found by meaning from the embedding this turn already made, and
                # only when the person is not holding a heavy mood. A case from the record takes the turn's one proactive slot, so it never stacks with another item.
                if own_tier == "open" and question:          # its own material: frustration at the work or an eased low no longer holds it (own_material_tier above)
                    may_cite = (not slot["proactive_taken"]) and experiences_utils.allowed(
                        chat_sessions[history_key], risk_active=False, energy_tier=own_tier, closing=is_closing_message(question),
                    )
                    chat_character = await asyncio.to_thread(character_utils.for_turn, question, get_db(), embed_text, vector=question_embedding, allow_experience=may_cite)
                    if chat_character["text"]:
                        prompt = prompt + chat_character["text"]
                        chat_counts = leanings_utils.counts_for([{"id": leaning_id} for leaning_id in chat_character["leanings"]])
                        llm_turn.leanings = list(chat_character["leanings"])
                        if chat_character["experience"]:
                            slot["proactive_taken"] = True
                            llm_turn.experience_offered = True
                            llm_turn.experience_item = {"item": dict(chat_character["experience"]), "reflection": str(chat_character.get("reflection") or "")}      # placed by code after the reply if it is not cited (placement.py)
                            chat_counts.update(experiences_utils.counts_for(True))
                        for key, count in chat_counts.items():
                            turn_counts[key] = turn_counts.get(key, 0) + count
                    if self_model.asks(question):
                        # "What kind of system are you?" or "how does your memory work?": answered from what it knows about itself, the approved and current statements of the self-model (backend/utils/self_model.py).
                        self_model_block = await asyncio.to_thread(self_model.approved_block, get_db(), None, question)
                        if self_model_block:
                            prompt = prompt + self_model_block
                            tally(turn_counts, "self_model_used")
            # A message about something of a shape Sonic has a real, approved story for (backend/utils/shape_stories.py): the story is ONE sentence about its own record, placed in the reply once it is written. A separate path from the record
            # cases above (which need an open mood): this one works at ANY mood level (Jack, 2026-11-14), never under a safety plan, never when another proactive item holds the turn's slot, never twice in ten messages.
            if question and not is_guest_username(username) and source_type == "conversational" and risk_level == RISK_NONE and not slot["proactive_taken"]:          # `slot` exists only for a signed-in person
                vent_tones = shape_stories_utils.tones_for(final_state.get("emotional_state"), datetime.now(timezone.utc))
                if vent_tones and shape_stories_utils.allowed(chat_sessions[history_key], risk_active=False, closing=is_closing_message(question), proactive_taken=slot["proactive_taken"]):
                    shape_entry = await asyncio.to_thread(
                        shape_stories_utils.select, final_state.get("original_question", question), get_db(), embed_text,
                        tones=vent_tones, source_type=source_type, risk_active=False, vector=question_embedding,
                    )
                    if shape_entry:
                        slot["proactive_taken"] = True
                        llm_turn.shape_offered = True
                        llm_turn.shape_entry = shape_entry
                        prompt = prompt + shape_stories_utils.build_block(shape_entry)          # "" in the default (insert) mode: nothing is asked of the model
                        shape_stories_utils.tally_turn(turn_counts, shape_entry, tally)
            # "How are things going on your end / how was your day / any downtime?": answered from what the server really did (backend/utils/self_report.py),
            # for everyone, guests included. The routines answer above already covers "what have you been up to", so it is not stacked with this one.
            self_report_kind, self_report_snap = None, None
            if risk_level == RISK_NONE and source_type == "conversational" and not is_closing_message(question) and not routines_context:
                self_report_kind = self_report_utils.kind_of(final_state.get("original_question", question))
            self_report_person = None  # for a question about its goals: what is true of this one person (counts of their own responses), so only they hear it
            if self_report_kind:
                self_report_snap = await asyncio.to_thread(self_report_utils.snapshot, get_db())
                if self_report_kind == "goals" and not is_guest_username(username) and get_db() is not None:
                    self_report_person = await asyncio.to_thread(offer_response.person_view, get_db(), username)
                prompt = prompt + self_report_utils.build_block(self_report_snap, self_report_kind, tz_name=user_tz, admin=is_admin_user, person=self_report_person)
                tally(turn_counts, "status_offered")
            # A question about its day also gets which check-ins and group chats there were (backend/utils/agent_talks.py), for those who have them: who and how many, never the words.
            if (not talks_block and risk_level == RISK_NONE and not meeting_context and source_type == "conversational" and not is_guest_username(username)
                    and agent_talks.asks_about_its_day(final_state.get("original_question", question)) and await asyncio.to_thread(sonnet_gate.allowed, username)):
                prompt = prompt + await asyncio.to_thread(agent_talks.day_list, get_db(), username, today_local)
            # Corrections they made in this conversation (backend/utils/corrections.py), in their words, so a reply never says the old version again: a corrected fact came back three replies later
            # in the real thread (2026-11-23). No model call; nothing stored.
            carried_corrections = corrections_utils.recent_corrections(chat_sessions[history_key])
            if carried_corrections:
                prompt = prompt + corrections_utils.build_block(carried_corrections)
                tally(turn_counts, "corrections_carried")
            # A message that disputes something just said about them (backend/utils/note_fix.py): the saved items that may be behind it are shown under the reply, for them to delete. Never
            # about coding work, never for a guest, never under a safety plan.
            note_fix_items: list = []
            if (source_type == "conversational" and not is_guest_username(username) and risk_level == RISK_NONE and not safety_plan.active
                    and not previous_marks.get(code_outcomes.CODE_MARK) and note_fix_utils.disputes(final_state.get("original_question", question))):
                note_fix_items = await asyncio.to_thread(note_fix_utils.find, services.get("user_memory_vector_store"), username, chat_sessions[history_key],
                                                         final_state.get("original_question", question), load_user_facts)
                if note_fix_items:
                    prompt = prompt + note_fix_utils.PROMPT_BLOCK
                tally(turn_counts, "dispute_card_shown" if note_fix_items else "dispute_card_empty")
            # "What are you wondering about me?": answered from the list they can see (backend/utils/wonder_list.py), so none is made up.
            if (picture_on and source_type == "conversational" and risk_level == RISK_NONE and not safety_plan.active
                    and wonder_list_utils.asks_about(final_state.get("original_question", question))):
                prompt = prompt + await asyncio.to_thread(life_picture.wonder_block, get_db(), username)
                tally(turn_counts, "wonder_asked_about")
            # What they want from Sonic right now (backend/utils/support_choice.py): a mode they picked on the support card (just now, above, or earlier) holds for a few hours. Never under a safety plan.
            if support_pick:
                for _key, _count in support_choice_utils.counts_for_pick(support_pick).items():
                    turn_counts[_key] = turn_counts.get(_key, 0) + _count
            support_mode = support_choice_utils.current_mode(chat_sessions[history_key])
            if support_mode and risk_level == RISK_NONE:
                prompt = prompt + support_choice_utils.mode_block(support_mode)
                tally(turn_counts, "support_mode_applied")
            # THEY ASKED WHAT IT THINKS (backend/utils/view_check.py): the reply answers that first, and is checked afterwards. What it told this person it thinks before, if it bears on this,
            # comes along so it stands by it or says it has changed its mind (backend/utils/own_views.py). Never under a safety plan or on a closing message.
            _their_words = final_state.get("original_question", question)
            view_wanted = source_type == "conversational" and risk_level == RISK_NONE and not is_closing_message(question)
            view_asked = bool(view_wanted and view_check.asks_for_view(_their_words))
            stance_entry = None
            volunteer_take = None
            said_take = volunteer.just_said(chat_sessions[history_key]) if risk_level == RISK_NONE else None          # asked where it came from, Sonic must not disown it
            if said_take:
                prompt = prompt + volunteer.reminder_block(said_take)
            if view_asked:
                prompt = prompt + view_check.build_block(reach_level.level)
                tally(turn_counts, "view_asked")
                if not is_guest_username(username) and get_db() is not None:
                    kept_view = await asyncio.to_thread(own_views.recall, get_db(), username, _their_words)
                    if kept_view:
                        prompt = prompt + own_views.build_block(kept_view)
                        tally(turn_counts, "own_view_recalled")
            # One of its approved stances about people and life (backend/utils/stances.py), only on a turn that already calls for a view: asked for one, advice chosen on the support card, or
            # this turn's low move is its own read. Nothing is offered until a stance is approved.
            if view_wanted and (view_asked or support_mode == "advice" or (low_move or {}).get("kind") == "read"):
                _stance_pool = stances_utils.approved()
                if _stance_pool:
                    stance_entry = stances_utils.select(_their_words, wanted=True, entries=_stance_pool, vector=question_embedding,
                                                        vectors=await asyncio.to_thread(entry_vectors, embed_text, _stance_pool))
                if stance_entry:
                    prompt = prompt + stances_utils.build_block(stance_entry)
                    tally(turn_counts, "stance_offered")
            # What the message is doing beside its mood (backend/utils/message_doing.py): joking through it, winding down, asking, telling news. Only where the emotional guidance is in force
            # (a plain turn already answers the question first), and never under a safety plan.
            _doing = message_doing.kind(_their_words, effective_intensity(final_state.get("emotional_state"), datetime.now(timezone.utc))) if (view_wanted and emotional_context and not safety_plan.active) else None
            if _doing:
                prompt = prompt + message_doing.build_block(_doing)
                tally(turn_counts, "doing", _doing)
            # A timeline for a question about the history of something ongoing (backend/utils/timeline.py): every fact and note that names it, oldest first, so "what interview steps have I had
            # with Casey's?" is answered from all of them, not from the five vaguest facts (2026-11-23). Only on a history question; no model call.
            if not is_guest_username(username) and get_db() is not None and timeline_utils.asks_for_history(question):
                timeline_entry = timeline_utils.build(
                    question, await asyncio.to_thread(load_user_facts, username), await asyncio.to_thread(timeline_utils.fetch_notes, get_db(), username, question))
                if timeline_entry:
                    prompt = prompt + timeline_utils.build_block(timeline_entry)
                    tally(turn_counts, "timeline_shown")
            # Their own goals about substances and care (backend/utils/goal_guard.py): a message that touches one brings their goal into view, so a reply never cheers on what they are
            # quitting; a request to cancel care while they are low gets one gentle question first. Facts are read only when the message's words touch these at all.
            goal_entries: list = []
            care_pause = False
            if not is_guest_username(username) and (goal_guard.families_in(question) or goal_guard.care_cancel_request(question)):
                goal_entries = goal_guard.related_goals(await asyncio.to_thread(load_user_facts, username), question)
                care_pause = goal_guard.care_cancel_request(question) and (
                    risk_level != RISK_NONE or energy_tier(final_state.get("emotional_state"), datetime.now(timezone.utc)) != "open")
                if goal_entries or care_pause:
                    prompt = prompt + goal_guard.goals_block(goal_entries, care_pause)
                    tally(turn_counts, "goal_guard_shown")
                    if care_pause:
                        tally(turn_counts, "care_pause_shown")
            # The step-back question (backend/utils/recurring_struggles.py): they keep coming back upset about the same person, so once in a while Sonic asks the bigger question a friend eventually
            # would, from a fact the app found (never the count said aloud). The reach dial decides how far it goes; never in a safety context, on a closing message, for a guest, in acute hurt,
            # on a question about Sonic itself, or right after a reply that already asked something.
            step_back_entry = None
            if (source_type == "conversational" and risk_level == RISK_NONE and not is_closing_message(question) and not is_guest_username(username) and not self_report_kind
                    and get_db() is not None and not curiosity_utils.last_reply_asked(chat_sessions[history_key]) and not picture_entry):
                step_back_entry = await asyncio.to_thread(
                    recurring_struggles.step_back_for_turn, get_db(), username, question, list(chat_sessions[history_key]), final_state.get("emotional_state"), load_user_facts, reach_level.level,
                )
                if step_back_entry:
                    prompt = prompt + recurring_struggles.step_back_block(step_back_entry)
                    tally(turn_counts, "step_back_offered")
                    if step_back_entry.get("press"):
                        tally(turn_counts, "step_back_pressed")
            # A clearly closing message ("thanks!", "goodnight") gets a directive to close the conversation
            # instead of fishing for more (backend/utils/wrapup_utils.py); the persona carries the general rule.
            closing_turn = source_type == "conversational" and risk_level == RISK_NONE and is_closing_message(question)
            if closing_turn:
                prompt = prompt + CLOSING_DIRECTIVE
            # A page, chart or the like asked for, or a change to the one just written (backend/utils/page_requests.py): how to write it for the panel beside the chat. Not in a safety context or the embedded view.
            if page_kind_asked:
                prompt = prompt + page_requests.block(page_kind_asked)
                tally(turn_counts, "page_asked")
            # 3. STREAM RESPONSE TOKENS FROM LLM
            # The model the person chose writes the reply, EXCEPT inside a safety context: that path (the support ladder, the listening mode, the checks around it) was built and evaluated on Gemini, so it
            # gets Gemini whatever the base-model setting says, apart from the one off-by-default case in reply_tier.safety_on_haiku.
            turn_llm = response_llm if risk_level == RISK_NONE else get_stream_llm(username)
            # Lite and Auto (backend/utils/reply_tier.py): a cheaper model writes the turns it is safe to hand it, never inside a safety context. The decision reads the finished prompt, and only its reason is counted.
            tier, tier_reason = reply_tier.pick(reply_choice, lite_ready=lite_reply_available(), haiku_ready=haiku_reply_available(), risk_active=risk_level != RISK_NONE, prompt=prompt, question=question)
            if reply_tier.safety_on_haiku(reply_choice, risk_level, safety_state, haiku_ready=haiku_reply_available(), guest=is_guest_username(username)):
                tier, tier_reason = reply_tier.HAIKU, reply_tier.R_SAFETY_HAIKU
            # How much the turn matters, whatever the setting (Haiku and Lite are never routed, so their count above cannot say): counted, and stamped on the reply below. Backend/utils/reply_tier.py STAKES.
            reply_stakes = reply_tier.stakes_of(prompt, risk_active=risk_level != RISK_NONE, question=question)
            tally(turn_counts, "reply_stakes", reply_stakes)
            # The few turns that matter most may be written by a stronger voice (backend/utils/top_tier.py): OFF unless REPLY_TOP_TIER=on, capped a day, never in a safety context.
            top_voice = None
            if top_tier.wanted(reply_stakes, effective_intensity(final_state.get("emotional_state"), datetime.now(timezone.utc)), risk_active=risk_level != RISK_NONE,
                               used=top_tier.used_today(chat_sessions[history_key]), guest=is_guest_username(username)):
                top_voice = get_top_stream_llm(username)
            if top_voice is not None:
                turn_llm, tier = top_voice, top_tier.TIER
                prompt = lite_prompt(prompt, top_voice)
                tally(turn_counts, "reply_top_tier_used")
            elif tier in (reply_tier.LITE, reply_tier.HAIKU):
                lite_voice = get_haiku_stream_llm(username) if tier == reply_tier.HAIKU else get_lite_stream_llm(username)
                if lite_voice is None:
                    tier_reason = reply_tier.R_NOT_OFFERED
                else:
                    turn_llm = lite_voice
                    prompt = lite_prompt(prompt, lite_voice)
            tally(turn_counts, "reply_tier", tier_reason)
            written_tier = reply_tier.STANDARD if (turn_llm is response_llm or (risk_level != RISK_NONE and tier_reason != reply_tier.R_SAFETY_HAIKU)) else tier         # the tier that actually writes it: a lite or Haiku voice that was not offered falls back to the standard one
            if page_kind_asked:
                turn_llm = with_page_room(turn_llm)      # a short-reply voice would cut a page off half way
            reply_was_cut = False          # the model stopped for length (backend/utils/reply_cut.py): said under the reply once everything else has been done to it
            # curiosity.md (backend/utils/curiosity_chat.py). Its words go to the model alone: `prompt`, which is checked, rewritten and saved, never holds them.
            curiosity_words, curiosity_gate = "", curiosity_chat.Gate()
            if curiosity_ok:
                curiosity_words = await asyncio.to_thread(curiosity_chat.turn_words, get_db(), username, question, previous_marks.get(curiosity_chat.ASKED_MARK),
                                                          offering=bool(shelf_offer or lean_entry or curiosity_invited),
                                                          avoided=lambda text: profile_utils.touches_avoided(text, user_profile))
                if curiosity_words.startswith(curiosity_chat.NOTE_HOW):          # so that few notes can be told from few replies asked
                    tally(turn_counts, "curiosity_file_told")
                if wondered:
                    curiosity_words += curiosity_chat.ask_words(wondered)
                    tally(turn_counts, "curiosity_file_offered")
            token_stream = turn_llm.astream(curiosity_chat.placed(prompt, curiosity_words))
            async for chunk in token_stream:
                # Same Stop check as the graph phase above — a person cutting off a response that's clearly going the wrong way shouldn't leave the LLM
                # generating the rest of it into the void. A dropped connection is not a Stop (the reply is finished and saved for when the page comes back).
                if steering.stop_requested(history_key):
                    logger.info(f"[secure_chat] Stop requested mid-response for {history_key}; stopping token stream.")
                    await token_stream.aclose()
                    full_response = curiosity_chat.take(full_response)[0] if curiosity_words else full_response
                    stopped_note = f"{full_response}\n\n_[Stopped by user]_" if full_response else "_[Stopped by user before responding]_"
                    chat_sessions[history_key].append(stamp(AIMessage(content=stopped_note, additional_kwargs=turn_tokens.marks(llm_turn, is_guest_username(username)))))
                    await asyncio.to_thread(save_conversation_turn, username, session_id, chat_sessions[history_key])
                    return

                if first_token:
                    first_token = False
                    t_first_token = time.perf_counter()

                reply_was_cut = reply_was_cut or reply_cut.was_cut(chunk)      # before the empty-piece skip below: the reason comes on a piece with no words
                content = getattr(chunk, "content", "")
                if isinstance(content, list):
                    token = "".join([c.get("text", "") if isinstance(c, dict) else str(c) for c in content])
                else:
                    token = str(content) if content else ""

                if not token:
                    continue

                full_response += token
                shown_now = curiosity_gate.feed(token) if curiosity_words else token          # only a turn told of the list can carry its tag
                if shown_now:
                    yield f"data: {json.dumps({'event': 'token', 'text': shown_now})}\n\n"
                await asyncio.sleep(0)

            # its note to itself is taken out before anything reads the reply
            full_response, curiosity_moves = curiosity_chat.finished(full_response) if curiosity_words else (full_response, [])

            # 4. GROUNDING CHECK & FALLBACK — catches "no data to answer with" (a retrieval
            # problem), fixed by re-retrieving. Distinct from the reward evaluator below, which
            # catches a bad answer despite having good data (a generation problem).
            if full_response and "I cannot find the answer in the provided knowledge base." in full_response.strip():
                logger.info("Grounding failure detected — triggering rewrite fallback...")
                yield f"data: {json.dumps({'event': 'node_progress', 'node': 'rewrite_query_node', 'title': 'Refining search parameters...', 'detail': f'Expanding query parameters...'})}\n\n"
                yield f"data: {json.dumps({'event': 'regenerate_reset'})}\n\n"

                fallback_state = {
                    **initial_state,
                    "target_scope": final_state.get("target_scope", initial_state["target_scope"]),
                    "documents": final_state.get("documents", []),
                    "original_question": final_state.get("original_question", initial_state["original_question"]),
                }
                async for fallback_chunk in rewrite_fallback(services.get("vector_store"), fallback_state, username, session_id, chat_sessions, save_conversation_turn, affiliate_override=get_affiliate_override(requested_affiliate)):
                    yield fallback_chunk
                log_timings(relevance_grade, "rewrite_fallback")
                return

            # 4b. REPLY-FIT CHECKS — the reply was written with guidance (what this person seems to want from
            # it, or that a closing message should be closed rather than extended), but guidance is only
            # prose. These verify it was honored (backend/utils/emotion_checks.py and wrapup_utils.py) and
            # regenerate once if not. Conversational replies only; the data-grounded paths are judged by the
            # reward evaluator.
            tally(turn_counts, "route", source_type)
            if source_type == "conversational":
                tally(turn_counts, "reply_fit_checked")
                tally(turn_counts, "fit_checked_mood", reply_bans.mood_label(final_state.get("emotional_state")))
                revision_prompt, revision_tag = None, None
                safety_revised, last_resort_line = False, False
                # Every check below is written with straight apostrophes ("I'm glad you're back"), and some models write typographic ones ("I’m glad you’re back"; GPT does by default): the same sentence then
                # passed every check unseen (found 2026-11-02). The checks read a plain-quotes COPY; what the person sees, and what a rewrite is told it rejected, stays the model's own text.
                checked_reply = plain_quotes(full_response)
                safety_issue = safety_plan.reply_issue(checked_reply)
                emotional_issue = None if safety_plan.active else emotional_reply_issue(final_state.get("emotional_state"), checked_reply, earlier_replies=[plain_quotes(r) for r in earlier_ai_replies(chat_sessions[history_key], RECYCLE_WINDOW)], latest_message=final_state.get("original_question", question))  # the person's message is deliberately NOT passed: the "restating" check is switched off (docs/model-eval-plan.md Update 16 addendum)
                # What they chose on the support card outranks the guessed need: with advice or a fix asked for, advice is what they want; with "just listen", advice is rewritten out
                # even when this message was not read as venting (backend/utils/support_choice.py).
                emotional_issue = support_choice_utils.adjust_issue(emotional_issue, support_mode, checked_reply, safety_plan.active)
                # Sonic's identity boundary (backend/utils/identity_checks.py): no claimed feelings, no stake in
                # whether the person stays or comes back. Not applied while a safety context is in force, which has
                # its own rules for what the reply must do.
                identity_issue = None if safety_plan.active else identity_reply_issue(
                    checked_reply, person_signal=energy_tier(final_state.get("emotional_state"), datetime.now(timezone.utc)) != "open",  # concern for the person only with a real emotional signal
                    record_offered=bool(llm_turn.experience_offered or llm_turn.shape_offered),      # a past-event statement about its record is only let through when a real case was put in this turn's prompt
                    asked=_their_words)                                                              # "will you always be there?" is the one message that makes "I'll always be there" an untrue answer
                identity_source = "identity"          # which check raised an identity issue, for the rewrite's reason count (backend/utils/revision_reasons.py)
                if identity_issue is None and not safety_plan.active:
                    # An invented read, or a verdict on a piece on the reading shelf: also a matter of what Sonic is (backend/utils/reading_shelf.py).
                    identity_issue = shelf_utils.shelf_reply_issue(
                        checked_reply, shelf_utils.offer_has_items(shelf_offer) or bool(said_take), refresh_reported=bool(self_report_kind or routines_context))
                    identity_source = "shelf" if identity_issue else identity_source
                if identity_issue is None and not safety_plan.active and events_shown:
                    # Named a time for something it was never told the time of: the gap the event block exists to keep honest (backend/utils/event_fields.py).
                    identity_issue = event_fields.reply_issue(checked_reply, events_shown, question)
                    identity_source = "event" if identity_issue else identity_source
                if identity_issue is None and not safety_plan.active and self_report_kind:
                    # Said everything is fine while the status on record shows a problem: the one thing the curated-disclosure rule forbids.
                    identity_issue = self_report_utils.reply_issue(checked_reply, self_report_snap, tz_name=user_tz, admin=is_admin_user,
                                                                   kind=self_report_kind, person=self_report_person)
                    identity_source = "status" if identity_issue else identity_source
                if identity_issue is None and not safety_plan.active and routines_context:
                    # A job said to run at a different part of the day than the schedule it was given lists (backend/utils/routines.py).
                    identity_issue = routines_utils.reply_issue(checked_reply, routines_context)
                    identity_source = "routine" if identity_issue else identity_source
                encouragement_issue = (
                    encouragement_reply_issue(checked_reply, encouragement_entry)
                    if encouragement_entry and not safety_plan.active else None
                )
                # A reply that cheers on what they are trying to quit ("let the bowl do its job", with "quit using weed" among their goals): rewritten once (backend/utils/goal_guard.py).
                goal_issue = goal_entries and goal_guard.reply_goes_against(checked_reply, goal_entries)
                # They asked what it thinks: a reply whose opening states no view, or that hands the question back, is written once more (backend/utils/view_check.py). And a view they asked for
                # is not "advice given to someone venting": their own question outranks the guessed need.
                view_issue = None if (safety_plan.active or not view_asked) else view_check.issue(_their_words, checked_reply)
                if view_asked and emotional_issue == "venting_advice":
                    emotional_issue = None
                if safety_issue:
                    revision_prompt, _ = build_safety_revision_prompt(prompt, full_response, safety_issue)
                    revision_tag = "safety"
                    revision_title = "Making sure the reply is right for this moment"
                elif emotional_issue:
                    revision_prompt, _ = build_emotional_revision_prompt(prompt, full_response, emotional_issue)
                    revision_tag = emotional_issue
                    revision_title = "Adjusting the reply to fit what you need"
                elif identity_issue:
                    revision_prompt, _ = build_identity_revision_prompt(prompt, full_response, identity_issue)
                    revision_tag = "identity"
                    revision_title = "Keeping the reply honest about what I am"
                elif encouragement_issue:
                    revision_prompt, _ = build_encouragement_revision_prompt(prompt, full_response, encouragement_issue)
                    revision_tag = "encouragement"
                    revision_title = "Keeping the encouragement honest"
                elif goal_issue:
                    revision_prompt, _ = build_emotional_revision_prompt(prompt, full_response, "against_their_goal")
                    revision_tag = "against_their_goal"
                    revision_title = "Keeping what you want for yourself in view"
                elif view_issue:
                    revision_prompt, _ = build_emotional_revision_prompt(prompt, full_response, view_issue)
                    revision_tag = view_issue
                    revision_title = "Saying what I think, since you asked"
                elif closing_turn:
                    closing_issue = closing_reply_issue(checked_reply)
                    if closing_issue:
                        revision_prompt, _ = build_closing_revision_prompt(prompt, full_response, closing_issue)
                        revision_tag = "closing_engagement"
                        revision_title = "Wrapping up the reply"
                if revision_prompt:
                    logger.info("Reply-fit check failed (%s); regenerating once.", revision_tag)
                    tally(turn_counts, "revised", revision_kind(revision_tag))
                    tally(turn_counts, "revised_mood", reply_bans.mood_label(final_state.get("emotional_state")))
                    tally(turn_counts, "revised_reason", revision_reasons.reason_for(revision_tag, identity_issue, identity_source))      # what was taken out, as one word (counts only)
                    if revision_tag == "identity":
                        tally(turn_counts, "feeling_revised", feeling_kind or "other")  # a rewrite with no such question asked is a claim that came up unprompted
                    yield f"data: {json.dumps({'event': 'node_progress', 'node': 'reply_fit_check', 'title': revision_title, 'detail': revision_tag})}\n\n"
                    yield f"data: {json.dumps({'event': 'regenerate_reset'})}\n\n"
                    rejected_draft = full_response
                    full_response, reply_was_cut = "", False
                    async for chunk in turn_llm.astream(revision_prompt):
                        reply_was_cut = reply_was_cut or reply_cut.was_cut(chunk)
                        content = getattr(chunk, "content", "")
                        if isinstance(content, list):
                            token = "".join([c.get("text", "") if isinstance(c, dict) else str(c) for c in content])
                        else:
                            token = str(content) if content else ""
                        if not token:
                            continue
                        full_response += token
                        yield f"data: {json.dumps({'event': 'token', 'text': token})}\n\n"
                        await asyncio.sleep(0)
                    logger.info("Reply-fit revision (%s) — rejected draft %d chars, revised %d chars.", revision_tag, len(rejected_draft), len(full_response))
                    if training_pairs.enabled_for(username):
                        spawn_background_task(asyncio.to_thread(
                            training_pairs.record, get_db(), username, session_id, check=revision_tag, prompt=prompt, asked=revision_prompt, rejected=rejected_draft, revised=full_response, context={"message": question, "tools_used": list(llm_turn.tools)},
                            model=getattr(turn_llm, "model_name", None) or getattr(turn_llm, "model", ""), cut=reply_was_cut, sensitive=safety_plan.active or risk_level != RISK_NONE))
                    safety_revised = revision_tag == "safety"
                    if safety_revised and tier_reason == reply_tier.R_SAFETY_HAIKU:
                        tally(turn_counts, "reply_safety_haiku_revised")      # read against reply_tier_safety_haiku: how often a Haiku safety draft had to be written again
                # The one element that must not depend on the model getting it right: when a human line is due
                # (imminent danger, the people in their life exhausted, or they asked) the reply always names a
                # real one, added in code if the rewrite still left it out.
                if safety_plan.needs_resource_line(plain_quotes(full_response)):
                    full_response += CRISIS_RESOURCE_LINE
                    last_resort_line = True
                    yield f"data: {json.dumps({'event': 'token', 'text': CRISIS_RESOURCE_LINE})}\n\n"
                if risk_level != RISK_NONE:
                    # How the safety layer is doing, as counts only (no message text, no names): see safety_stats.py.
                    await asyncio.to_thread(
                        record_safety_turn, username, risk_level, safety_revised, has_crisis_resource(full_response), last_resort_line
                    )

            # 5. REWARD EVALUATOR & SELF-CORRECTION — judges the response itself (not the
            # documents) and regenerates once, with feedback, if it fails. Capped at one retry;
            # whatever comes out is what gets shown, and the failure is saved as a correction for the
            # record only: fetch_relevant_corrections shows the model a person's feedback, never this.
            # Not on a reply that is a page written to order: the checker would judge its code as an answer, and a rewrite would be the whole page again.
            if source_type in REWARD_EVAL_SOURCE_TYPES and not (page_kind_asked and page_requests.has_page(full_response)) and budget_guard.allows("answer_recheck", budget_state):
                verdict = await evaluate_response(prompt, full_response, source_type, tools=dict(llm_turn.tools), applied=list(llm_turn.applied))
                tally(turn_counts, "reward_evaluated")
                if llm_turn.practice_tabs:
                    tally(turn_counts, "practice_tab_turn_checked")          # the answer check judged a turn that made a tab, and (below) how often it failed one: the writer sees a marker, never the drawing (read the two together)
                if verdict["verdict"] == "fail":
                    tally(turn_counts, "reward_failed", verdict.get("tag"))
                    if llm_turn.practice_tabs:
                        tally(turn_counts, "practice_tab_turn_flagged")
                    if not is_guest_username(username):
                        spawn_background_task(experience_capture.run_capture(
                            "answer_check", {"request": question, "reply": full_response, "tools": list(llm_turn.tools), "followup": "", "reason": str(verdict.get("reason") or "")},
                            guest=False, risk_active=risk_level != RISK_NONE, energy_tier=own_tier,
                            tools_used=list(llm_turn.tools),
                        ))
                    logger.info(f"Reward evaluator flagged response ({verdict['tag']}).")
                    yield f"data: {json.dumps({'event': 'node_progress', 'node': 'reward_evaluator', 'title': 'Reconsidering that answer...', 'detail': verdict['reason']})}\n\n"
                    yield f"data: {json.dumps({'event': 'regenerate_reset'})}\n\n"

                    original_response = full_response
                    corrected_prompt = build_correction_prompt(prompt, verdict["tag"], verdict["reason"])
                    full_response, reply_was_cut = "", False
                    async for chunk in turn_llm.astream(corrected_prompt):
                        reply_was_cut = reply_was_cut or reply_cut.was_cut(chunk)
                        content = getattr(chunk, "content", "")
                        if isinstance(content, list):
                            token = "".join([c.get("text", "") if isinstance(c, dict) else str(c) for c in content])
                        else:
                            token = str(content) if content else ""
                        if not token:
                            continue
                        full_response += token
                        yield f"data: {json.dumps({'event': 'token', 'text': token})}\n\n"
                        await asyncio.sleep(0)

                    if training_pairs.enabled_for(username):
                        spawn_background_task(asyncio.to_thread(
                            training_pairs.record, get_db(), username, session_id, check=f"answer_check:{verdict['tag']}", prompt=prompt, asked=corrected_prompt, rejected=original_response, context={"message": question, "tools_used": list(llm_turn.tools)},
                            revised=full_response, model=getattr(turn_llm, "model_name", None) or getattr(turn_llm, "model", ""), cut=reply_was_cut,
                            sensitive=safety_plan.active or risk_level != RISK_NONE))

                    save_correction(
                        username,
                        user_prompt=question,
                        bad_response=original_response,
                        reason=verdict["reason"],
                        tag=verdict["tag"],
                        rating="negative",
                        source="evaluator",
                    )
                    logger.info(
                        "Reward evaluator correction applied — original %d chars, corrected %d chars.",
                        len(original_response), len(full_response),
                    )

            if source_type == "tool_output":
                # The reply denies doing what this turn did: the tool agent's own summary is shown instead (backend/utils/claim_check.py own_action_reply). After any rewrite, so none keeps it.
                # Under a safety watch the reply was written with care for them, so only the denying sentences go and the rest is kept.
                full_response, self_denied = claim_check.own_action_reply(full_response, llm_turn.own_actions, "" if safety_plan.active else data)
                if self_denied:
                    tally(turn_counts, "claim_self_denial_replaced")
            if getattr(llm_turn, "checks_noted", False):
                # A pass claimed with no passing run behind it in this turn gets one plain line under the reply (backend/utils/claim_check.py); said after the reply is composed, so no rewording can drop it.
                unbacked = claim_check.unproven(full_response, llm_turn.checks)
                if unbacked:
                    full_response = f"{full_response}\n\n{claim_check.note_for(unbacked, llm_turn.checks)}"
                    tally(turn_counts, "claim_unproven")
                if llm_turn.claim_sent_back:
                    tally(turn_counts, "claim_sent_back")
                if not (page_kind_asked and page_requests.has_page(full_response)):      # "I've made the bars blue" is true of a page written in the reply itself
                    if claim_check.unbacked_edit_claim(full_response, llm_turn.tools):
                        full_response = f"{full_response}\n\n{claim_check.NO_EDIT_NOTE}"                    # it says it changed something and nothing was proposed this turn: said plainly, in code
                        tally(turn_counts, "claim_edit_unbacked")
            if int((getattr(llm_turn, "rhythm", None) or {}).get("applies", 0) or 0) > 0:
                # The person applied an edit this turn: a sentence saying nothing was written is false, and is taken out by code (backend/utils/claim_check.py drop_write_denials).
                full_response, denials_dropped = claim_check.drop_write_denials(full_response)
                if denials_dropped:
                    tally(turn_counts, "claim_denial_dropped")
            own_words = full_response          # before anything of Sonic's own is placed in it: what the memory note is written from, so its reading is never saved as theirs
            if llm_turn.practice_tabs:
                # Practice tabs built by make_practice_tab are drawn into the reply by code at their [[tab N]] marker (a tab the writer left out goes after the paragraph the marker followed in the tool agent's answer, else at the end), so no rewording can move a fret
                # (backend/utils/practice_tab_placement.py). What memory is written from has neither the markers nor the drawing.
                own_words = practice_tab_placement.without_markers(full_response)
                full_response, tabs_at_marker, tabs_anchored, tabs_appended, tabs_already = practice_tab_placement.place_anchored(full_response, llm_turn.practice_tabs, practice_tab_placement.anchors(data))
                for _key, _times in (("practice_tab_at_marker", tabs_at_marker), ("practice_tab_anchored", tabs_anchored), ("practice_tab_appended", tabs_appended), ("practice_tab_already_there", tabs_already)):
                    if _times:
                        turn_counts[_key] = turn_counts.get(_key, 0) + _times
            placed_own = bool(step_back_entry) or reply_was_cut          # nothing of its own after a broken sentence; otherwise at most one piece of Sonic's own material is placed by code per reply, and none beside a step-back question: a shape story, else a record case, else a relatable line (backend/utils/placement.py)
            if llm_turn.shape_offered and shape_stories_utils.mode() == "insert" and not safety_plan.active:
                # The approved shape sentence is placed in the reply by code, word for word, after its first paragraph (backend/utils/shape_stories.py insert_story): asking the model to say it got it said in 1 reply of 20 (blind test 2026-11-14).
                before_shape = full_response
                full_response = shape_stories_utils.insert_story(full_response, llm_turn.shape_entry)
                placed_own = full_response != before_shape
            if (not placed_own and llm_turn.experience_item and experiences_utils.place_mode() == "place" and not safety_plan.active
                    and not experiences_utils.cited(identity_checks_body(full_response))):
                # A case from its record was offered and the reply did not cite it (30 days to 2026-11-22: offered 99, cited 1): its approved words, in the first person, are placed by code.
                record_words = experiences_utils.spoken(llm_turn.experience_item["item"], llm_turn.experience_item["reflection"])
                if record_words:
                    full_response = placement.after_first_paragraph(full_response, record_words)
                    placed_own = True
                    tally(turn_counts, "experience_placed")
            if (not placed_own and relatable_entry and relatable_place_mode() == "place" and not safety_plan.active and not mentions_itself(full_response)):
                # A habit of its own was offered and the reply did not state one: the approved line is placed by code, word for word.
                full_response = placement.after_first_paragraph(full_response, relatable_entry["line"])
                placed_own = True
                tally(turn_counts, "relatable_placed")
            # Once in a while it brings up something of its own unasked (backend/utils/volunteer.py): one take from its reading shelf, at the end of the reply, at most once a day, only at an
            # open moment with nothing else going on in the turn. A take comes from a public page it read, never from anyone's conversation.
            if (not placed_own and not safety_plan.active and not is_guest_username(username) and get_db() is not None and volunteer.may(
                    _their_words, chat_sessions[history_key], source_type=source_type, risk_active=risk_level != RISK_NONE,
                    energy_tier=energy_tier(final_state.get("emotional_state"), datetime.now(timezone.utc)), closing=is_closing_message(question),
                    proactive_taken=bool(open_loop_entry or headsup_entry or relatable_entry or encouragement_entry or self_history or callback_offered or goal_nudge_context or finding_offer
                                         or shelf_offer or curiosity_invited or lean_entry or clarify_entry or picture_entry or task_results_context or meeting_context or low_move or support_offer
                                         or view_asked or stance_entry or llm_turn.experience_item or llm_turn.shape_offered or llm_turn.proposal_files),
                    offers_allowed=profile_utils.offers_allowed(user_profile), reach=reach_level.level)):
                volunteer_take = volunteer.pick(await asyncio.to_thread(takes_utils.live_takes, get_db()), chat_sessions[history_key])
                if volunteer_take:
                    full_response = placement.at_end(full_response, volunteer.spoken(volunteer_take))
                    placed_own = True
                    tally(turn_counts, "volunteer_placed")
            if llm_turn.proposal_files and not safety_plan.active and not reply_was_cut:
                # A change was proposed this turn: a curated joke may follow it (backend/utils/jokes.py), placed by code at the end, word for word, and only if every gate allows (a big or a small change, a mood that can take it, once a conversation).
                joke = await asyncio.to_thread(
                    jokes_utils.pick, llm_turn.proposal_files, final_state.get("emotional_state"), chat_sessions[history_key],
                    user=username, risk_active=risk_level != RISK_NONE, db=get_db(),
                )
                if joke:
                    full_response = jokes_utils.place(full_response, joke["line"])
                    llm_turn.joke = joke
                    jokes_utils.note_told(username)
                    jokes_utils.tally_turn(turn_counts, joke, tally)
            if reply_was_cut:
                full_response = reply_cut.with_note(full_response)
                tally(turn_counts, "reply_cut_short")
            context_view = context_window.view(llm_turn.peak_input, llm_turn.peak_model)      # how full the biggest request of this turn was (counts only): the session column's context ring
            if context_view:
                yield f"data: {json.dumps({'event': 'context', **context_view})}\n\n"
            if page_kind_asked and page_requests.has_page(full_response):
                tally(turn_counts, "page_written")
            yield f"data: {json.dumps({'event': 'final_generation', 'text': full_response})}\n\n"
            # Live A/B picks (backend/utils/ab_picks.py): on a few ordinary turns, for the one account that collects training pairs, the same reply is written a second time and the person says which reads
            # better. Decided BEFORE the second reply exists (never on a safety, tool, page, closing or rewritten turn), the turn waits for the tap, and the reply they pick is the one saved.
            if source_type == "conversational" and ab_picks.held_back(
                    username, page_can_answer=bool(request.ab_picks) and choice_cards.enabled(), conversational=source_type == "conversational", risk_active=risk_level != RISK_NONE or safety_plan.active, tools_used=llm_turn.tools, closing=closing_turn, page_asked=bool(page_kind_asked),
                    cut=reply_was_cut, revised=bool(source_type == "conversational" and revision_prompt), placed=full_response != own_words, attachments=bool(request.attachments or shared_page),
                    folder_work=bool(llm_turn.proposal_files),
                    other_checks=bool(wondered or (curiosity_words and curiosity_chat.asks(question)) or shelf_offer or events_shown or self_report_kind or routines_context or encouragement_entry or goal_entries or view_asked or llm_turn.experience_offered or llm_turn.shape_offered)) is None and ab_picks.roll():
                yield f"data: {json.dumps({'event': 'node_progress', 'node': 'ab_pick', 'title': 'Writing a second version to compare...', 'detail': 'You may be asked which reads better.'})}\n\n"
                ab_offer, ab_dropped = await ab_picks.prepare(
                    turn_llm, prompt, full_response, get_db(), username, emotional_state=final_state.get("emotional_state"), earlier_replies=earlier_ai_replies(chat_sessions[history_key], RECYCLE_WINDOW),
                    latest_message=final_state.get("original_question", question), asked=_their_words)
                tally(turn_counts, "ab_pick_offered" if ab_offer else f"ab_pick_dropped_{ab_dropped}")
                if ab_offer:
                    ab_picks.register(username, ab_offer)               # before the card is streamed, so a very quick tap cannot arrive first
                    yield f"data: {json.dumps(ab_picks.event_payload(ab_offer))}\n\n"
                    ab_outcome = await ab_picks.wait_for_pick(ab_offer)
                    for _key in ab_picks.counts_for(ab_outcome, ab_offer):
                        tally(turn_counts, _key)
                    if ab_outcome in ab_picks.UNANSWERED:
                        yield f"data: {json.dumps(ab_picks.closed_payload(ab_offer))}\n\n"
                    ab_chosen = ab_picks.picked(ab_offer, ab_outcome)
                    if ab_chosen:
                        ab_saved = await asyncio.to_thread(ab_picks.save, get_db(), username, session_id, ab_offer, ab_outcome, prompt=prompt, question=question,
                                                           model=getattr(turn_llm, "model_name", None) or getattr(turn_llm, "model", ""))
                        tally(turn_counts, "ab_pick_saved" if ab_saved else "ab_pick_unsaved")
                        if ab_chosen[0] != full_response:
                            full_response = own_words = ab_chosen[0]         # the reply they picked is the one saved, remembered and read by everything after
                            yield f"data: {json.dumps({'event': 'final_generation', 'text': full_response})}\n\n"
            if note_fix_items:
                yield f"data: {json.dumps(note_fix_utils.event_payload(note_fix_items))}\n\n"          # not saved with the reply: a deleted note must not live on in the chat
            ai_message = stamp(AIMessage(content=full_response))
            try:
                ai_message.additional_kwargs[reply_stamp.KEY] = reply_stamp.build(
                    written_tier, tier_reason, reply_choice, [e["id"] for e in voice_example_entries], [n["id"] for n in people_note_entries],
                    stakes=reply_stakes, record=("cited" if (llm_turn.experience_offered or llm_turn.shape_offered) and experiences_utils.cited(full_response) else "offered" if (llm_turn.experience_offered or llm_turn.shape_offered) else "none"),
                    fact_ids=[f["id"] for f in situation_fact_entries], joke=(llm_turn.joke or {}).get("id", "none"),
                )   # which voice wrote it and what it was shown (ids and labels only), so a thumb can be counted by voice: backend/utils/reply_stamp.py
            except Exception:
                logger.warning("[reply_stamp] could not stamp the reply.", exc_info=True)
            if facts_shown:
                ai_message.additional_kwargs[recent_facts.MARK] = facts_shown[:recent_facts.MARK_MAX]
            if safety_plan.move:
                ai_message.additional_kwargs[after_ladder.MARK] = safety_plan.move          # not the same move twice running (backend/utils/after_ladder.py)
                tally(turn_counts, f"after_ladder_{safety_plan.move}")
            if relatable_entry:
                ai_message.additional_kwargs[RELATABLE_MARK] = True  # the rate limit reads this on later turns
            if encouragement_entry:
                ai_message.additional_kwargs[ENCOURAGEMENT_MARK] = True
            if callback_offered:
                ai_message.additional_kwargs[CALLBACK_MARK] = True
            if step_back_entry and curiosity_utils.asked_a_question(full_response):
                # Spent only when the reply really asked: the cadence, and reading the next message as its answer, follow this mark (recurring_struggles.py).
                ai_message.additional_kwargs[recurring_struggles.STEP_BACK_MARK] = step_back_entry["key"]
                tally(turn_counts, "step_back_asked")
                await asyncio.to_thread(recurring_struggles.note_asked, get_db(), username, step_back_entry["key"])
            if low_move:
                ai_message.additional_kwargs[low_moves.MOVE_MARK] = low_move["kind"]       # spaces the same kind of move out (low_moves.MOVE_GAP)
            # Its own view, when the turn called for one and the reply stated it: marked, counted, and the sentence kept for this person (backend/utils/own_views.py). A reply that still
            # handed the question back after the rewrite is counted too.
            _view_stated = bool(view_wanted and (view_asked or stance_entry or (low_move or {}).get("kind") == "read") and view_check.states_view(plain_quotes(full_response)))
            if _view_stated:
                ai_message.additional_kwargs[view_check.VIEW_MARK] = True
                tally(turn_counts, "view_stated")
                if not is_guest_username(username) and get_db() is not None:
                    spawn_background_task(asyncio.to_thread(own_views.note, get_db(), username, plain_quotes(full_response)))
                    tally(turn_counts, "own_view_kept")
            if view_asked and view_check.hands_back(plain_quotes(full_response)):
                tally(turn_counts, "view_handed_back")
            if stance_entry and stances_utils.used(full_response, stance_entry):
                tally(turn_counts, "stance_used")
            if volunteer_take:
                ai_message.additional_kwargs[volunteer.MARK] = volunteer_take["id"]          # spaces them out, and keeps a take from being said twice (backend/utils/volunteer.py)
            if people_note_entries and people_notes_utils.used(full_response, people_note_entries):
                tally(turn_counts, "people_notes_used")
            # What this reply did, for the count of what lands with this person (backend/utils/what_lands.py): read against their next message.
            if risk_level == RISK_NONE and source_type == "conversational" and not is_guest_username(username) and what_lands.answers_a_low_message(final_state.get("emotional_state")):
                _kinds = what_lands.kinds_of(
                    low_move=(low_move or {}).get("kind"), view=_view_stated, stance=bool(stance_entry and stances_utils.used(full_response, stance_entry)),
                    story=bool(llm_turn.shape_offered), record=bool(llm_turn.experience_item), question=curiosity_utils.asked_a_question(full_response))
                if _kinds:
                    ai_message.additional_kwargs[what_lands.MARK] = _kinds
            if shared_moment:
                ai_message.additional_kwargs[shared_moments.MARK] = True          # spaces moments out (shared_moments.GAP_MESSAGES)
                if shared_moments.used(full_response, shared_moment):
                    tally(turn_counts, "shared_moment_used")
                    spawn_background_task(asyncio.to_thread(shared_moments.note_used, get_db(), username, shared_moment["id"]))     # starts its cooldown
            if checkin_offered and emotion_checkin.asked(full_response):
                ai_message.additional_kwargs[emotion_checkin.CHECKIN_MARK] = True  # spent only when the reply really ended on a question to them: the spacing reads this mark
                tally(turn_counts, "emotion_checkin_asked")
            # Sonic's own track-record observations: given to the prompt on many turns, now also counted when the finished reply really used one (backend/utils/material_use.py). Counts only.
            if self_knowledge_lines and material_use.used_any(full_response, self_knowledge_lines):
                tally(turn_counts, "observations_used")
            # A callback Sonic was invited to make, counted apart from the invitation: when the reply really brought up something recalled that the message itself did not (backend/utils/material_use.py). Counts only.
            if callback_offered and material_use.callback_used(full_response, question, memory_source_view):
                tally(turn_counts, "callback_used")
            # Counted and capped on what Sonic actually did, not on what it was invited to do.
            if wondered and curiosity_words:
                if curiosity_chat.asked_it(full_response, wondered):          # this question, not just any
                    ai_message.additional_kwargs[curiosity_chat.ASKED_MARK] = str(wondered["n"])          # their next message may answer it; text, so it is saved with the chat
                    tally(turn_counts, "curiosity_file_asked")
                    await asyncio.to_thread(curiosity_chat.asked, get_db(), username, wondered["n"])
                else:
                    await asyncio.to_thread(curiosity_chat.passed_over, get_db(), username, wondered["n"])
            if curiosity_moves and risk_level == RISK_NONE and not safety_plan.active:
                try:
                    noted = await asyncio.to_thread(curiosity_chat.file_chat, get_db(), username, curiosity_moves, session_id,
                                                    lambda text: profile_utils.touches_avoided(text, user_profile), turn_began)
                    for key, amount in noted.items():
                        turn_counts[key] = turn_counts.get(key, 0) + amount
                except Exception as problem:
                    logger.warning("[curiosity] filing a reply's note failed (%s).", type(problem).__name__)
            if curiosity_invited and curiosity_utils.asked_a_question(full_response):
                ai_message.additional_kwargs[curiosity_utils.CURIOSITY_MARK] = True
                tally(turn_counts, "curiosity_offered")
                await asyncio.to_thread(curiosity_utils.record_offer, username)
            if callback_at_lull and not is_guest_username(username):
                # A callback offered at a lull spent the one extender (it is counted as a callback above).
                ai_message.additional_kwargs[curiosity_utils.CURIOSITY_MARK] = True
                await asyncio.to_thread(curiosity_utils.record_offer, username)
            if lean_entry and curiosity_utils.lean_used(full_response, lean_entry):
                ai_message.additional_kwargs[curiosity_utils.CURIOSITY_MARK] = True
                tally(turn_counts, "lean_offered")
                await asyncio.to_thread(curiosity_utils.record_offer, username)
                await asyncio.to_thread(curiosity_utils.mark_lean, username, lean_entry["id"])
            elif lean_entry:
                tally(turn_counts, "lean_ignored")
                await asyncio.to_thread(curiosity_utils.note_lean_ignored, username, lean_entry["id"])
            if shelf_offer and shelf_offer["kind"] == "listing":
                tally(turn_counts, "shelf_listed")
            elif shelf_offer and shelf_utils.reply_used_item(full_response, shelf_offer["item"]):
                # Same: the shelf item is spent, for this conversation and for this person, only when the reply really brought it up.
                ai_message.additional_kwargs[curiosity_utils.CURIOSITY_MARK] = True
                ai_message.additional_kwargs[shelf_utils.SHELF_MARK] = True
                tally(turn_counts, "shelf_offered")
                await asyncio.to_thread(curiosity_utils.record_offer, username)
                await asyncio.to_thread(shelf_utils.mark_offered, get_db(), username, shelf_offer["item"]["_id"])
            code_summary = code_outcomes.summarize_turn(llm_turn)  # None unless the tool agent worked on the repo or the connected folder this turn
            if code_summary:
                ai_message.additional_kwargs[code_outcomes.CODE_MARK] = True  # so the next message can be read as what happened to the work
                code_outcomes.tally_turn(turn_counts, code_summary, final_state.get("code_plan_phase"))
                if llm_turn.leanings:
                    ai_message.additional_kwargs[code_outcomes.LEANINGS_MARK] = list(llm_turn.leanings)
                    for key, count in leanings_utils.capped_counts(llm_turn.leanings, llm_turn.cap_hit).items():
                        turn_counts[key] = turn_counts.get(key, 0) + count
                if llm_turn.cap_hit and not is_guest_username(username):
                    spawn_background_task(experience_capture.run_capture(
                        "step_limit", {"request": question, "reply": str(ai_message.content), "tools": list(llm_turn.tools), "followup": "", "reason": ""},
                        guest=False, risk_active=risk_level != RISK_NONE, energy_tier=own_tier,
                        tools_used=list(llm_turn.tools),
                    ))
                if llm_turn.plan_deviated and not is_guest_username(username):
                    spawn_background_task(experience_capture.run_capture(
                        "plan_deviation", {"request": question, "reply": str(ai_message.content), "tools": list(llm_turn.tools), "followup": "", "reason": ""},
                        guest=False, risk_active=risk_level != RISK_NONE, energy_tier=own_tier,
                        tools_used=list(llm_turn.tools),
                    ))
            if shared_page or talks_block or notes_block or write_up_block or background_runs.carries_output(initial_state["run_line"]) or set(llm_turn.tools) & experience_capture.UNTRUSTED_TOOLS:
                ai_message.additional_kwargs[experience_capture.UNTRUSTED_MARK] = True       # text someone else wrote went into this turn: no note is ever written from a signal about it
            if llm_turn.leanings and code_outcomes.LEANINGS_MARK not in ai_message.additional_kwargs:
                # A plain conversation turn that used working leanings: stamped the same way, so the next message is counted against them.
                ai_message.additional_kwargs[code_outcomes.LEANINGS_MARK] = list(llm_turn.leanings)
            if llm_turn.experience_offered and experiences_utils.cited(str(ai_message.content)):
                ai_message.additional_kwargs[experiences_utils.EXPERIENCE_MARK] = True       # rate-limits the next citation (backend/utils/experiences.py)
                tally(turn_counts, "experience_cited")
            if llm_turn.joke:
                ai_message.additional_kwargs[jokes_utils.JOKE_MARK] = True        # one joke a conversation: the next proposal reads this
            if llm_turn.shape_offered and shape_stories_utils.cited(str(ai_message.content)):
                ai_message.additional_kwargs[experiences_utils.EXPERIENCE_MARK] = True       # the same spacing: a shape story and a record case never follow each other within ten messages
                tally(turn_counts, "shape_stories_cited")
            # A question of its own that the reply really asked is an offer too (backend/utils/offer_response.py): marked, so the next message is read as picking it up or not.
            own_question = None if is_guest_username(username) or ai_message.additional_kwargs.get(curiosity_utils.CURIOSITY_MARK) else offer_response.question_kind(
                curiosity_utils.asked_a_question(full_response), edit_landing=bool(edit_landing_row), open_loop=bool(open_loop_entry), checkin=bool(checkin_offered),
                step_back=bool(step_back_entry), picture=bool(picture_entry and picture_entry["kind"] == life_picture.OPEN), clarify=bool(clarify_entry))
            if own_question:
                ai_message.additional_kwargs[offer_response.OFFER_MARK] = own_question
            if ai_message.additional_kwargs.get(curiosity_utils.CURIOSITY_MARK) or own_question:
                tally(turn_counts, "offer_made")  # whatever kind of offer it was, once: the volume the welcome goal's guardrail reads (backend/utils/goals.py)
                tally(turn_counts, "offer_made_kind", offer_response.kind_of(ai_message.additional_kwargs))
            # A turn where Sonic brought nothing up of its own is counted with the first gate that held it back (backend/utils/proactive_gates.py), so the numbers say what is in the way.
            quiet = proactive_gates.quiet_reason(
                brought_something_up=bool(
                    open_loop_entry or headsup_entry or relatable_entry or encouragement_entry or self_history or callback_offered or goal_nudge_context or finding_offer
                    or shelf_offer or curiosity_invited or lean_entry or clarify_entry or picture_entry or task_results_context or meeting_context
                    # ... and the things of its own that this count used to miss (2026-11-27), so a turn with a low move, a story, a record line, a view or a take is not called quiet.
                    or low_move or step_back_entry or stance_entry or volunteer_take or view_asked or llm_turn.experience_item or llm_turn.shape_offered
                ),
                guest=is_guest_username(username), risk_active=risk_level != RISK_NONE, closing=is_closing_message(question),
                # "energy" is the reason only when the gate for its own material was held too: with that one open, nothing matching is "nothing_matched" (backend/utils/emotion_utils.py own_material_tier).
                energy_tier="open" if own_tier == "open" else energy_tier(final_state.get("emotional_state"), datetime.now(timezone.utc)), source_type=source_type,
                rate_limited=recently_offered(chat_sessions[history_key]),
            )
            if quiet:
                tally(turn_counts, "proactive_quiet", quiet)
            if picture_entry and curiosity_utils.asked_a_question(full_response):
                ai_message.additional_kwargs[life_picture.MARK] = f"{picture_entry['kind']}:{picture_entry['area']}"
                tally(turn_counts, {life_picture.OPEN: "picture_asked", life_picture.INVITED: "picture_invited", life_picture.FOLLOW: "picture_followup"}[picture_entry["kind"]])
                await asyncio.to_thread(life_picture.record_asked, get_db(), username, picture_entry["area"], datetime.now(timezone.utc), unprompted=picture_entry["kind"] == life_picture.OPEN)
            if clarify_entry:
                # A getting-to-know-you question is recorded as asked only if the reply really asked something; otherwise it waits for one more try.
                if curiosity_utils.asked_a_question(full_response):
                    ai_message.additional_kwargs[clarify_utils.CLARIFY_MARK] = clarify_entry["id"]
                    tally(turn_counts, "clarify_asked")
                    await asyncio.to_thread(clarify_utils.set_status, get_db(), username, clarify_entry["id"], clarify_utils.ASKED, datetime.now(timezone.utc))
                else:
                    await asyncio.to_thread(clarify_utils.bump_tries, get_db(), username, clarify_entry["id"], datetime.now(timezone.utc))
            if self_history and self_history["mode"] == "volunteer":
                ai_message.additional_kwargs[SELF_HISTORY_MARK] = True  # only a volunteered mention is rate-limited
            if mentions_itself(full_response):
                tally(turn_counts, "self_mention")
            if kb_images:
                ai_message.additional_kwargs["kb_images"] = kb_images
            if memory_source_view:
                ai_message.additional_kwargs["memory_sources"] = memory_source_view  # so the citation still opens after a reload
            stamp(ai_message)  # the reply's send time, saved with the conversation (no-op if already stamped)
            used = turn_tokens.marks(llm_turn, is_guest_username(username))          # what the reply used, for the side panel's Tokens card (backend/utils/turn_tokens.py)
            ai_message.additional_kwargs.update(used)
            chat_sessions[history_key].append(ai_message)
            await asyncio.to_thread(save_conversation_turn, username, session_id, chat_sessions[history_key])
            if training_pairs.enabled_for(username) and not (safety_plan.active or risk_level != RISK_NONE):
                # The prompt this reply was written from, kept a few days for the one account that collects training data, so a thumb on it can be saved with its prompt (backend/utils/training_ratings.py).
                kept_snapshot = await asyncio.to_thread(
                    training_ratings.snapshot, get_db(), username, session_id, prompt=prompt, reply=str(ai_message.content), voice=ai_message.additional_kwargs.get(reply_stamp.KEY),
                    model=getattr(turn_llm, "model_name", None) or getattr(turn_llm, "model", ""), context={"message": question, "tools_used": list(llm_turn.tools)},
                    sensitive=safety_plan.active or risk_level != RISK_NONE)
                tally(turn_counts, "thumb_snapshot_kept" if kept_snapshot else "thumb_snapshot_failed")
            if used:
                token_figures = await asyncio.to_thread(turn_tokens.for_conversation, get_db(), username, session_id, is_admin_user, load_user_conversation)
                if token_figures:
                    yield f"data: {json.dumps({'event': 'tokens', **token_figures})}\n\n"
            # A false "I can't edit files" reply would otherwise be remembered and recalled into
            # later prompts as if it were a fact (a real memory chunk did exactly that).
            write_up_unremembered = bool(write_up_block) and not pane_questions.asks_to_remember(question)       # web text again: kept out unless they ask to remember
            talks_unremembered = bool(talks_block) and not pane_questions.asks_to_remember(question)       # the same for what was said in a check-in
            if talks_unremembered:
                tally(turn_counts, "talks_turn_not_remembered")
            # And for one about a message another agent passed to Sonic, which this chat shows (backend/utils/peer_asks.py). Only that: the message stays in the prompt for a day, and the rest of the day is remembered.
            notes_unremembered = peer_asks.speaks_of(notes_told, question, full_response, last_message_at) and not pane_questions.asks_to_remember(question)
            if notes_unremembered:
                tally(turn_counts, "notes_turn_not_remembered")
            # A turn that read their Browser pane is kept out of memory unless the message asks to remember: the pane often shows other people's words (backend/utils/pane_questions.py).
            pane_unremembered = "read_browser_pane" in set(llm_turn.tools) and not pane_questions.asks_to_remember(question)
            if pane_unremembered:
                tally(turn_counts, "pane_turn_not_remembered")
            page_unremembered = bool(shared_page or "look_at_my_tab" in set(llm_turn.tools)) and not pane_questions.asks_to_remember(question)       # the same rule for their own browser: a page they shared, or their tab
            if page_unremembered:
                tally(turn_counts, "extension_turn_not_remembered")
            muse_unremembered = bool({"ask_muse", "consult_muse"} & set(llm_turn.tools)) and not pane_questions.asks_to_remember(question)       # what their Muse read on Instagram is other people's words too
            if muse_unremembered:
                tally(turn_counts, "muse_turn_not_remembered")
            sonnet_unremembered = "consult_sonnet" in llm_turn.tools and not pane_questions.asks_to_remember(question)       # another model's words are not theirs
            if sonnet_unremembered:
                tally(turn_counts, "sonnet_turn_not_remembered")
            if budget_guard.allows("memory_summaries", budget_state) and not (folder_usable_here and is_stale_capability_denial(full_response)) and not talks_unremembered and not write_up_unremembered and not notes_unremembered and not page_unremembered and not pane_unremembered and not muse_unremembered and not sonnet_unremembered:
                spawn_background_task(index_conversation_turn(services.get("user_memory_vector_store"), username, question, own_words, session_id, previous_reply))
            # Once enough unfolded messages have piled up, the older ones are folded into the conversation's summary (one small model call, off the response path:
            # backend/utils/conversation_summary.py). The size test is plain code on what is already in memory, so an ordinary turn costs nothing here.
            if (not is_guest_username(username) and budget_guard.allows("folding long conversations into a summary", budget_state) and conversation_summary_utils.enabled()
                    and conversation_summary_utils.due(convo_turn["summary"], chat_sessions[history_key], meeting_since=meeting_since)):
                spawn_background_task(conversation_summary_utils.capture(username, session_id, chat_sessions[history_key], risk_active=risk_level != RISK_NONE, meeting_since=meeting_since))
            # After a coding turn, the conversation's working notes are brought up to date when enough has passed (one small model call, off the response path: backend/utils/working_state.py).
            if code_summary and working_notes:
                tally(turn_counts, "working_notes_injected")      # a coding turn that was given the conversation's notes
            if code_summary and not is_guest_username(username) and budget_guard.allows("keeping working notes", budget_state):
                spawn_background_task(working_state_utils.capture(
                    username, session_id, chat_sessions[history_key], coding=True, heavy=bool(code_summary.get("edited") or code_summary.get("cap_hit")), risk_active=risk_level != RISK_NONE,
                ))
            # The reading shelf is topped up lazily, when a conversation starts: one search, a few page reads and two small model calls, only
            # when it is due (backend/services/shelf_refresh.py). After the reply is on its way, so it never slows one.
            if len(chat_sessions[history_key]) <= 2 and get_db() is not None and budget_guard.allows("shelf_refresh", budget_state):
                from backend.models.models import lite_llm as shelf_llm

                spawn_background_task(shelf_refresh.maybe_refresh(get_db(), shelf_llm.ainvoke))
            # Asked once: an offered loop is closed for good, and anything new they said is noted for later.
            if open_loop_entry:
                await asyncio.to_thread(open_loops_utils.mark_asked, username, open_loop_entry["id"])
            if headsup_entry and headsups_utils.was_mentioned(headsup_entry, full_response):    # recorded only if the reply really said it
                await asyncio.to_thread(headsups_utils.mark_mentioned, username, headsup_entry["event_id"], headsup_entry["phase"])
            if task_result_ids:
                await asyncio.to_thread(user_tasks_utils.mark_announced, username, task_result_ids)
            if edit_landing_row:
                # Spent once it was offered, whether or not the reply asked: it is never raised twice.
                await asyncio.to_thread(edit_landing.mark_asked, get_db(), edit_landing_row["_id"])
                tally(turn_counts, "edit_landing_asked" if curiosity_utils.asked_a_question(full_response) else "edit_landing_not_asked")
            capture_task = None
            if open_loops_utils.open_loops_enabled() and not is_guest_username(username) and budget_guard.allows("open_loops", budget_state):
                capture_task = spawn_background_task(open_loops_utils.capture_open_loops(
                    username, question, user_tz, risk_active=risk_level != RISK_NONE, previous_reply=previous_reply,
                ))
            # A saved plan follows them when they say it moved or was cancelled (backend/utils/plan_changes.py): a code gate first, so only a message that says so costs a model call.
            plan_change_task = None
            if plan_changes_utils.looks_like_change(question) and not is_guest_username(username) and get_db() is not None and budget_guard.allows("plan changes", budget_state):
                from backend.models.models import lite_llm as plan_change_llm

                plan_change_task = spawn_background_task(plan_changes_utils.apply_plan_changes(
                    username, question, chat_sessions[history_key], user_tz, invoke=plan_change_llm.ainvoke,
                ))
            # Something done or reached that memory.md should hold (backend/utils/memory_milestones.py): a turn with tools has save_note for that; after a plain reply one small call looks, by the model
            # that already reads their messages. Code gates first; the reply is already on its way.
            memory_update_task = None
            if get_db() is not None and budget_guard.allows("memory.md updates", budget_state) and memory_milestones.worth_a_look(
                    question, guest=is_guest_username(username), risk_active=risk_level != RISK_NONE or safety_plan.active, mood=final_state.get("emotional_state"),
                    plain_turn=source_type == "conversational" and not llm_turn.tools, attachments=bool(request.attachments or shared_page)):
                memory_update_task = spawn_background_task(memory_milestones.propose_update(
                    username=username, key=history_key, message=question, previous_reply=previous_reply, messages_now=len(chat_sessions[history_key]),
                    untrusted=bool(previous_marks.get(experience_capture.UNTRUSTED_MARK)), user_tz=user_tz, llm=reasoner_llm_for(reply_choice)[0], get_db=get_db,
                ))
            # The weekly look at which parts of their life are still unknown (backend/utils/life_picture.py): one small-model call, off the response path.
            if picture_on and clarify_utils.level_of(user_profile) != clarify_utils.LESS and budget_guard.allows("getting-to-know-you picture", budget_state):
                spawn_background_task(life_picture.refresh(username))
            # Getting-to-know-you questions (backend/utils/clarifications.py): what they said after being asked is the answer (saved as a fact and linked to what it
            # belongs under), and anything new about their own life is noted for one later question. Both off the response path, and only for someone who wants them.
            if clarify_utils.clarify_enabled() and not is_guest_username(username) and get_db() is not None:
                if clarify_reply_to:
                    from backend.models.models import lite_llm as clarify_llm

                    spawn_background_task(clarify_utils.apply_reply(
                        username, str(clarify_reply_to), question, risk_active=risk_level != RISK_NONE, invoke=clarify_llm.ainvoke,
                        memory_vector_store=services.get("user_memory_vector_store"),
                    ))
                elif clarify_utils.level_of(user_profile) != clarify_utils.LESS and budget_guard.allows("getting-to-know-you questions", budget_state):
                    spawn_background_task(clarify_utils.capture(
                        username, question, level=clarify_utils.level_of(user_profile), previous_reply=previous_reply, risk_active=risk_level != RISK_NONE,
                    ))
            # A new shared moment (backend/utils/moment_capture.py): when their message says something memorable just happened between them and Sonic, one small-model look at the
            # exchange may propose a moment for "Our history". Proposed only: they approve it on the Memory page before Sonic ever brings it up. Off the response path; code gates first.
            if moment_capture.worth_a_look(question, guest=is_guest_username(username), risk_active=risk_level != RISK_NONE, mood=final_state.get("emotional_state")) \
                    and budget_guard.allows("shared moments", budget_state):
                spawn_background_task(moment_capture.capture(
                    username, list(chat_sessions[history_key]), guest=is_guest_username(username), risk_active=risk_level != RISK_NONE, mood=final_state.get("emotional_state"),
                ))
            # A letter Sonic offers to write them (backend/utils/letter_capture.py): when their message says something with an open outcome is coming up. Proposed only: they read the text and approve it
            # on the Memory page before it is sealed. Code gates first (openings on, room, once a day); off the response path, with a short line under the reply when one was made.
            letter_task = None
            if letter_capture.worth_a_look(question, guest=is_guest_username(username), risk_active=risk_level != RISK_NONE, mood=final_state.get("emotional_state"))                     and budget_guard.allows("letters", budget_state):
                letter_task = spawn_background_task(letter_capture.capture(
                    username, list(chat_sessions[history_key]), guest=is_guest_username(username), risk_active=risk_level != RISK_NONE, mood=final_state.get("emotional_state"),
                ))
            # Recurring struggles (backend/utils/recurring_struggles.py): an upset message about one of their saved people is counted as part of an episode with that person, dates only, so a
            # later step-back question can rest on a fact. Counts only for now: nothing Sonic says changes. Off the response path, never for a guest.
            if not is_guest_username(username) and get_db() is not None and previous_marks.get(recurring_struggles.STEP_BACK_MARK):
                # This message answers a step-back question: a deflection drops it for a while, an engaged answer is kept, in their words, for a later press.
                spawn_background_task(asyncio.to_thread(recurring_struggles.record_answer, get_db(), username, str(previous_marks.get(recurring_struggles.STEP_BACK_MARK)), question))
            if not is_guest_username(username) and get_db() is not None:
                spawn_background_task(asyncio.to_thread(
                    recurring_struggles.record_turn, get_db(), username, question, list(chat_sessions[history_key]), final_state.get("emotional_state"), load_user_facts,
                ))
            # Bounds this conversation's checkpoint history right now rather than waiting for the daily pass.
            spawn_background_task(prune_thread_checkpoints_async(history_key))
            # A guest who asked for something only an account can do gets one card under the reply saying what an account adds (backend/utils/guest_nudge.py); counted by feature.
            nudge_feature = guest_nudge.feature_for(username, question)
            if nudge_feature:
                tally(turn_counts, "guest_nudge", nudge_feature)
            await asyncio.to_thread(record_turn_counts, turn_counts)
            llm_turns.finish(llm_turn)
            await asyncio.to_thread(llm_usage.flush)  # what this turn's model calls used (backend/utils/llm_usage.py)
            log_timings(relevance_grade, "ok")
            # One short line under the reply when something coming up was saved or changed ("Noted: you have a date today with Ashlyn at Tidos, time not known."), so the person can
            # see what was kept and correct it on the spot. Waited for only briefly, after everything else is done: no line is better than a slow end to the reply.
            if capture_task is not None:
                try:
                    captured = await asyncio.wait_for(asyncio.shield(capture_task), timeout=3.0)
                except Exception:
                    captured = {}
                for line in (captured or {}).get("noted", []):
                    yield f"data: {json.dumps({'event': 'noted', 'text': line})}\n\n"
            if letter_task is not None:
                try:
                    offered = await asyncio.wait_for(asyncio.shield(letter_task), timeout=3.0)
                except Exception:
                    offered = {}
                for line in (offered or {}).get("noted", []):
                    yield f"data: {json.dumps({'event': 'noted', 'text': line})}\n\n"
            if plan_change_task is not None:
                try:
                    changed = await asyncio.wait_for(asyncio.shield(plan_change_task), timeout=3.0)
                except Exception:
                    changed = {}
                for line in (changed or {}).get("noted", []):
                    yield f"data: {json.dumps({'event': 'noted', 'text': line})}\n\n"
            if memory_update_task is not None:
                try:
                    memory_card = await asyncio.wait_for(asyncio.shield(memory_update_task), timeout=memory_milestones.WAIT_SECONDS)
                except Exception:
                    memory_card = None
                if memory_card:
                    yield f"data: {json.dumps({'event': 'memory_proposal', **memory_card})}\n\n"
            if nudge_feature:
                yield f"data: {json.dumps({'event': 'account_nudge', 'feature': nudge_feature})}\n\n"
            if request.folder_expected and not folder_connected and code_summary:
                # The browser has a folder connected but the server had none (it restarted, the copy expired, or the upload failed), so this answer about code came from GitHub.
                yield f"data: {json.dumps({'event': 'noted', 'text': 'Your connected folder was not on the server for this answer, so it used GitHub instead. Open the folder button to resync.'})}\n\n"
            logger.info("--- End of token stream ---")

        except Exception as e:
            logger.error(f"[x] Error in token_streamer loop context: {e}", exc_info=True)
            log_timings(final_state.get("relevance_grade", "unknown"), "error")
            # A spent cap or an overloaded provider used to reach the user as a raw exception string in a trace
            # line and no reply at all. They now get a plain-language reply (never the exception text), and a
            # person who had signalled risk gets a human line even though the model is down.
            failed = handle_failed_turn(
                e, username,
                [question, *(m.content for m in chat_sessions[history_key][-10:] if isinstance(m, HumanMessage))],
                final_state.get("safety_state"),
            )
            tally(turn_counts, "turn_failed", failed.kind)
            await asyncio.to_thread(record_turn_counts, turn_counts)
            llm_turns.finish(llm_turn, "error")
            await asyncio.to_thread(llm_usage.flush)
            trace_detail = f"The request failed: {type(e).__name__}"
            yield f"data: {json.dumps({'event': 'trace', 'title': 'Execution error', 'detail': trace_detail, 'status': 'active'})}\n\n"
            if not full_response:
                yield f"data: {json.dumps({'event': 'final_generation', 'text': failed.reply})}\n\n"
        finally:
            llm_turns.finish(llm_turn)  # a turn the client walked away from still counts (only the first finish does)

    async def steerable_turn():
        # Registered for the whole TURN (not the connection) so POST /api/chat/steer and /api/chat/stop have somewhere to go, and /api/chat/turn-status can say it is still running.
        run = steering.open_run(history_key, chat_sessions[history_key])
        try:
            with memory_watch.in_flight("chat_turn"):
                async for chunk in token_streamer():
                    yield chunk
        finally:
            leftover = steering.close_run(history_key, run)
            if leftover:
                logger.info("[steering] %d steer(s) were never consumed for %s; the browser re-sends them.", len(leftover), history_key)

    logger.info(f"Initializing secured token stream for {username}")
    # The turn runs in its own task and the response only relays it (backend/utils/detached_stream.py): if the browser goes away the turn still finishes and is saved.
    # The stream says it is alive (backend/utils/stream_keepalive.py), so the page can tell a quiet turn from a dead connection and does not stay busy until a reload.
    return StreamingResponse(
        stream_keepalive.with_keepalive(detached_stream.relay(steerable_turn)),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )

class SharedMomentStatus(BaseModel):
    status: str


class BrowserPaneAddress(BaseModel):
    url: Optional[str] = None


class BrowserPanePing(BaseModel):
    active: bool = False


def _pane_user(current_user) -> str:
    username = current_user.get("sub")
    if not browser_pane.allowed(is_global_admin(load_directory(), username)):
        raise HTTPException(status_code=403, detail="The Browser pane is not available on this account.")
    return username


@app.get("/api/browser-pane")
async def browser_pane_status(current_user = Depends(get_member_user)):
    """Whether this person may use the Browser pane, and their pane as it stands (backend/services/browser_pane.py)."""
    username = current_user.get("sub")
    if not browser_pane.allowed(is_global_admin(load_directory(), username)):
        return {"available": False, "open": False}
    return {"available": True, **browser_pane.panes.status(username)}


@app.post("/api/browser-pane/open")
async def browser_pane_open(request: BrowserPaneAddress, current_user = Depends(get_member_user)):
    """Opens their pane (one cloud browser, held while it is open), loading the address when one is given."""
    username = _pane_user(current_user)
    try:
        return {"available": True, **await browser_pane.panes.open(username, request.url)}
    except browser_pane.PaneRefused as refused:
        raise HTTPException(status_code=409, detail=str(refused))


@app.post("/api/browser-pane/go")
async def browser_pane_go(request: BrowserPaneAddress, current_user = Depends(get_member_user)):
    """Loads an address typed into the pane's address bar."""
    username = _pane_user(current_user)
    try:
        return {"available": True, **await browser_pane.panes.go(username, request.url or "")}
    except browser_pane.PaneRefused as refused:
        raise HTTPException(status_code=409, detail=str(refused))


@app.post("/api/browser-pane/ping")
async def browser_pane_ping(request: BrowserPanePing, current_user = Depends(get_member_user)):
    """The pane is still on screen; `active` when they did something in it lately (only that keeps it from closing when idle)."""
    username = _pane_user(current_user)
    return {"available": True, **browser_pane.panes.ping(username, request.active)}


@app.post("/api/browser-pane/close")
async def browser_pane_close(current_user = Depends(get_member_user)):
    """Closes their pane and ends its browser, sign-ins and all."""
    username = current_user.get("sub")
    await browser_pane.panes.close(username)
    return {"available": True, "open": False}


# --- The browser extension (backend/utils/browser_extension.py): the person's own Edge or Chrome shares the page they are on. The chat page connects it; the extension calls with its own key. ---

class ExtensionPairRequest(BaseModel):
    code: str = Field(default="", max_length=200)


class ExtensionPageRequest(BaseModel):
    url: str = Field(default="", max_length=4000)
    title: str = Field(default="", max_length=2000)
    text: str = Field(default="", max_length=200_000)          # cut to browser_extension.TEXT_CHARS when kept
    question: str = Field(default="", max_length=4000)


class ExtensionLookRequest(BaseModel):
    url: str = Field(default="", max_length=4000)
    title: str = Field(default="", max_length=2000)
    text: str = Field(default="", max_length=200_000)
    problem: str = Field(default="", max_length=40)


def _extension_db_or_503():
    db = get_db()
    if db is None:
        raise HTTPException(status_code=503, detail="The browser extension is not available right now.")
    return db


def _extension_allowed(username: str) -> bool:
    return browser_extension.allowed(is_global_admin(load_directory(), username))


def _extension_person(current_user) -> str:
    username = current_user.get("sub")
    if not _extension_allowed(username):
        raise HTTPException(status_code=403, detail="The browser extension is not available on this account.")
    return username


async def get_extension_key(request: Request):
    """Dependency for the extension's own calls: the key it got when it was connected, sent as a Bearer token. A runner key is not one. Returns the key's record."""
    db = _extension_db_or_503()
    presented = (request.headers.get("Authorization") or "").removeprefix("Bearer ").strip()
    key = await asyncio.to_thread(browser_extension.authenticate, db, presented)
    if key is None:
        raise HTTPException(status_code=401, detail="This browser is not connected any more. Connect it again from the chat page.")
    return key


@app.get("/api/extension")
async def extension_status(current_user = Depends(get_member_user)):
    """Whether this person may use the extension, which of their browsers are connected, and the page waiting to be used."""
    username = current_user.get("sub")
    if not _extension_allowed(username):
        return {"available": False, "browsers": [], "page": None}
    db = _extension_db_or_503()
    browsers, page = await asyncio.to_thread(lambda: (browser_extension.key_ids(db, username), browser_extension.waiting_page(db, username)))
    return {"available": True, "browsers": browsers, "page": page}


@app.post("/api/extension/pairing")
async def extension_pairing(current_user = Depends(get_member_user)):
    """A single-use code for the chat page to hand to the extension (the Connect button)."""
    username = _extension_person(current_user)
    return await asyncio.to_thread(browser_extension.create_code, _extension_db_or_503(), username)


@app.post("/api/extension/pair")
async def extension_pair(request: ExtensionPairRequest):
    """The extension trades that code for its key. Not signed in: the single-use code is the proof."""
    try:
        made = await asyncio.to_thread(browser_extension.exchange_code, _extension_db_or_503(), request.code)
    except browser_extension.Refused as refused:
        raise HTTPException(status_code=browser_extension.STATUS_FOR.get(refused.code, 400), detail=refused.message)
    await asyncio.to_thread(record_turn_counts, {"extension_paired": 1})
    return made


@app.post("/api/extension/page")
async def extension_share_page(request: ExtensionPageRequest, key = Depends(get_extension_key)):
    """The page the person pressed the button on. It waits in their inbox; nothing reaches a model until they use it in the chat."""
    try:
        if not _extension_allowed(key["username"]):
            raise HTTPException(status_code=403, detail="The browser extension is not available on this account.")
        page = await asyncio.to_thread(browser_extension.share_page, _extension_db_or_503(), key, request.model_dump())
    except browser_extension.Refused as refused:
        await asyncio.to_thread(record_turn_counts, {"extension_page_refused": 1})
        raise HTTPException(status_code=browser_extension.STATUS_FOR.get(refused.code, 400), detail=refused.message)
    await asyncio.to_thread(record_turn_counts, {"extension_page_shared": 1})
    return {"shared": True, "page": page}


@app.delete("/api/extension/page")
async def extension_dismiss_page(current_user = Depends(get_member_user)):
    """Throws away the waiting page."""
    await asyncio.to_thread(browser_extension.dismiss_page, _extension_db_or_503(), current_user.get("sub"))
    return {"page": None}


@app.post("/api/extension/look/{look_id}")
async def extension_tab_look(look_id: str, request: ExtensionLookRequest, current_user = Depends(get_member_user)):
    """What the chat page read from the tab Sonic asked to look at. "no_waiter" means the turn is no longer waiting."""
    username = _extension_person(current_user)
    return {"status": tab_look.answer(username, look_id.strip(), request.url, request.title, request.text, request.problem)}


@app.post("/api/extension/disconnect")
async def extension_disconnect(current_user = Depends(get_member_user)):
    """Revokes every browser they connected. Open to them even when the extension has since been switched off for their account."""
    await asyncio.to_thread(browser_extension.disconnect, _extension_db_or_503(), current_user.get("sub"))
    return {"browsers": [], "page": None}


# ---- Connect your Muse (docs/connect-your-muse-plan.md, backend/utils/muse_link.py) -----------------------------------------------------------------------------------------
# Muse's own hook calls next / claim / result with the key Settings made; the person's own calls (status, key, disconnect) are signed in. Nothing here is logged.

def _muse_db_or_503():
    db = get_db()
    if db is None:
        raise HTTPException(status_code=503, detail="Connecting a Muse is not available right now.")
    return db


def _muse_allowed(username: str) -> bool:
    """May this person use Muse (an admin, or everyone once the switch is on). The admin answer is remembered for a minute: the hook calls every 30 seconds and the check reads the user directory."""
    return muse_link.allowed_remembered(username, lambda: is_global_admin(load_directory(), username))


async def _muse_person(current_user) -> str:
    username = current_user.get("sub")
    if is_guest_username(username) or not await asyncio.to_thread(_muse_allowed, username):       # off the event loop: a cache miss reads the whole user directory
        raise HTTPException(status_code=403, detail="Connecting a Muse is not available on this account.")
    return username


def _muse_http_error(refused: "muse_link.Refused") -> HTTPException:
    headers = {"Retry-After": str(muse_link.RETRY_SECONDS)} if refused.code == "too_many_held" else None
    return HTTPException(status_code=muse_link.STATUS_FOR.get(refused.code, 400), detail=refused.message, headers=headers)


async def get_muse_key(request: Request):
    """Dependency for Muse's own calls: the key Settings made, sent as a Bearer token. A runner or extension key is not one. Returns the key's record."""
    db = _muse_db_or_503()
    presented = (request.headers.get("Authorization") or "").removeprefix("Bearer ").strip()
    key = await asyncio.to_thread(muse_link.authenticate, db, presented)
    if key is None:
        raise HTTPException(status_code=401, detail="That Muse key is not valid (it may have been replaced or removed). Make a new one on the Connections page.")
    if is_guest_username(key["username"]) or not await asyncio.to_thread(_muse_allowed, key["username"]):
        raise HTTPException(status_code=403, detail="Connecting a Muse is not available on this account.")      # switched off since the key was made: the key stops with it
    return key


@app.get("/api/muse")
async def muse_status(current_user = Depends(get_member_user)):
    """Whether this person may connect a Muse, and where it stands: a key made, checked in lately, last seen, what it was last asked (never the target or the result)."""
    username = current_user.get("sub")
    if is_guest_username(username) or not await asyncio.to_thread(_muse_allowed, username):
        return {"available": False}
    return {"available": True, **await asyncio.to_thread(muse_link.status, _muse_db_or_503(), username)}


@app.post("/api/muse/key")
async def muse_make_key(current_user = Depends(get_member_user)):
    """Makes the person's key (replacing any they had) and shows it once; they paste it into Muse's secure card."""
    username = await _muse_person(current_user)
    made = await asyncio.to_thread(muse_link.create_key, _muse_db_or_503(), username)
    return {"key": made["key"], "key_id": made["key_id"]}


@app.post("/api/muse/disconnect")
async def muse_disconnect(current_user = Depends(get_member_user)):
    """Revokes their key and cancels what is open. Open to them even if Muse has since been switched off for their account."""
    await asyncio.to_thread(muse_link.disconnect, _muse_db_or_503(), current_user.get("sub"))
    return {"has_key": False, "connected": False}


@app.post("/api/muse/stop")
async def muse_stop(current_user = Depends(get_member_user)):
    """Stops the lookup still open on their Muse, so they can ask again. Open to them even if Muse has since been switched off for their account."""
    stopped = await asyncio.to_thread(muse_link.cancel_open, _muse_db_or_503(), current_user.get("sub"))
    return {"stopped": stopped}


@app.get("/api/muse/next")
async def muse_next(wait: int = Query(muse_link.HOLD_SECONDS, ge=0, le=muse_link.MAX_WAIT_SECONDS), key = Depends(get_muse_key)):
    """Muse asks "anything for me?": the id of a waiting request (not claimed), or null after up to `wait` seconds."""
    try:
        return {"request_id": await muse_link.wait_for_work(_muse_db_or_503(), key, wait)}
    except muse_link.Refused as refused:
        raise _muse_http_error(refused)


@app.post("/api/muse/requests/{request_id}/claim")
async def muse_claim(request_id: str, key = Depends(get_muse_key)):
    """Muse takes the request under a lease and is told what to look up."""
    try:
        return await asyncio.to_thread(muse_link.claim, _muse_db_or_503(), key, request_id)
    except muse_link.Refused as refused:
        raise _muse_http_error(refused)


@app.post("/api/muse/requests/{request_id}/result")
async def muse_result(request_id: str, body: Dict[str, Any] = Body(...), key = Depends(get_muse_key)):
    """Muse's one answer. `kept` is false when it came too late, twice, or after the person stopped the request."""
    try:
        return await asyncio.to_thread(muse_link.submit_result, _muse_db_or_503(), key, request_id, body)
    except muse_link.Refused as refused:
        raise _muse_http_error(refused)


@app.post("/api/muse/ask")
async def muse_ask_sonic(body: Dict[str, Any] = Body(...), key = Depends(get_muse_key)):
    """The person asked Muse, in its chat, to ask Sonic something. Sonic answers here, in words only (backend/utils/peer_asks.py)."""
    try:
        return {"reply": await peer_ask_service.answer(_muse_db_or_503(), key["username"], peer_asks.MUSE, body.get("text"))}
    except peer_asks.Refused as refused:
        raise HTTPException(status_code=refused.status, detail=refused.message)


# ---- The link to the person's home Sonnet (docs/sonic-sonnet-link-plan.md, backend/utils/sonnet_link.py) ---------------------------------------------------------------------
# The home poller calls next / claim / open / messages / finish with the key Settings made; the person's own calls (status, key, inbox, notes) are signed in. Admins only. Nothing here is logged.

# The checks behind the routes below (backend/utils/sonnet_access.py). The lambdas look these names up when a request comes in.
sonnet_gate = sonnet_access.Gate(lambda: get_db(), lambda username: is_global_admin(load_directory(), username), lambda username: is_guest_username(username))
get_sonnet_key = sonnet_gate.key


def get_cloud_report_key(request: Request) -> None:
    """Dependency for a cloud task's report: the report key from the server settings, sent as a Bearer token. No other key is one."""
    if not cloud_tasks.report_key_ok((request.headers.get("Authorization") or "").removeprefix("Bearer ").strip()):
        raise HTTPException(status_code=401, detail="That report key is not valid.")


@app.post("/api/cloud/report")
async def cloud_report(body: Dict[str, Any] = Body(...), _key = Depends(get_cloud_report_key)):
    """What a cloud task sends back: {"text": "..."}, kept for the one account that starts tasks and shown in their inbox."""
    username = cloud_tasks.owner()
    if not username or not await asyncio.to_thread(sonnet_gate.allowed, username):
        raise HTTPException(status_code=403, detail="Reports are not set up on this server.")
    text = body.get("text")
    if not isinstance(text, str) or len(text) > cloud_tasks.MAX_REPORT_BODY_CHARS:
        await asyncio.to_thread(record_turn_counts, {"cloud_report_refused": 1})
        raise HTTPException(status_code=400, detail=f"Send the report as text of at most {cloud_tasks.MAX_REPORT_BODY_CHARS} characters.")
    try:
        made = await asyncio.to_thread(sonnet_link.add_report, sonnet_gate.db_or_503(), username, text)
    except sonnet_link.Refused as refused:
        await asyncio.to_thread(record_turn_counts, {"cloud_report_refused": 1})
        raise sonnet_access.http_error(refused)
    await asyncio.to_thread(record_turn_counts, {"cloud_report_received": 1})
    return {"ok": True, **made}


@app.get("/api/sonnet")
async def sonnet_status(current_user = Depends(get_member_user)):
    """Whether this person may use the link, and where it stands: a key made, the poller checked in lately, threads open, how many wait for them, and the last thread's state (never a message)."""
    username = current_user.get("sub")
    if is_guest_username(username) or not await asyncio.to_thread(sonnet_gate.allowed, username):
        return {"available": False}
    return {"available": True, **await asyncio.to_thread(sonnet_link.status, sonnet_gate.db_or_503(), username)}


@app.post("/api/sonnet/key")
async def sonnet_make_key(current_user = Depends(get_member_user)):
    """Makes the person's key (replacing any they had) and shows it once; it goes into the home poller's environment."""
    username = await sonnet_gate.person(current_user)
    made = await asyncio.to_thread(sonnet_link.create_key, sonnet_gate.db_or_503(), username)
    return {"key": made["key"], "key_id": made["key_id"]}


@app.post("/api/sonnet/disconnect")
async def sonnet_disconnect(current_user = Depends(get_member_user)):
    """Revokes their key and stops every open thread. Open to them even if the link has since been switched off for their account."""
    db = sonnet_gate.db_or_503()
    await asyncio.to_thread(sonnet_link.disconnect, db, current_user.get("sub"))
    await asyncio.to_thread(runner_jobs.forget_sonnet, db, current_user.get("sub"))          # a runner that runs it stops and deletes what it kept
    return {"has_key": False, "connected": False}


@app.post("/api/sonnet/stop")
async def sonnet_stop(current_user = Depends(get_member_user)):
    """Stops every thread still open. Open to them even if the link has since been switched off for their account."""
    stopped = await asyncio.to_thread(sonnet_link.cancel_open, sonnet_gate.db_or_503(), current_user.get("sub"))
    return {"stopped": stopped}


@app.get("/api/sonnet/threads")
async def sonnet_threads(current_user = Depends(get_member_user)):
    """The person's newest threads as short rows."""
    username = await sonnet_gate.person(current_user)
    return {"threads": await asyncio.to_thread(sonnet_link.list_threads, sonnet_gate.db_or_503(), username)}


@app.get("/api/sonnet/inbox")
async def sonnet_inbox(current_user = Depends(get_member_user)):
    """The threads waiting for the person: what home-Sonnet asked them, in full (marked untrusted)."""
    username = await sonnet_gate.person(current_user)
    return {"threads": await asyncio.to_thread(sonnet_link.inbox, sonnet_gate.db_or_503(), username)}


@app.get("/api/sonnet/threads/{thread_id}")
async def sonnet_thread(thread_id: str, current_user = Depends(get_member_user)):
    """One of the person's threads, every message from home-Sonnet marked untrusted."""
    username = await sonnet_gate.person(current_user)
    thread = await asyncio.to_thread(sonnet_link.get_thread, sonnet_gate.db_or_503(), username, thread_id)
    if thread is None:
        raise HTTPException(status_code=404, detail="That thread is not there.")
    return thread


@app.post("/api/sonnet/threads/{thread_id}/note")
async def sonnet_note(thread_id: str, body: Dict[str, Any] = Body(...), current_user = Depends(get_member_user)):
    """The person's own note on a thread: the answer when the thread waits for them, a step-in note otherwise."""
    username = await sonnet_gate.person(current_user)
    try:
        return await asyncio.to_thread(sonnet_link.post_note, sonnet_gate.db_or_503(), username, thread_id, body.get("text"))
    except sonnet_link.Refused as refused:
        raise sonnet_access.http_error(refused)


@app.post("/api/sonnet/threads/{thread_id}/cancel")
async def sonnet_cancel(thread_id: str, current_user = Depends(get_member_user)):
    """The person stops one of their threads. Open to them even if the link has since been switched off for their account."""
    stopped = await asyncio.to_thread(sonnet_link.cancel, sonnet_gate.db_or_503(), current_user.get("sub"), thread_id)
    return {"stopped": stopped}


@app.get("/api/sonnet/next")
async def sonnet_next(wait: int = Query(sonnet_link.HOLD_SECONDS, ge=0, le=sonnet_link.MAX_WAIT_SECONDS), checkin: bool = Query(False), lookup: bool = Query(False), channel: bool = Query(False), history: bool = Query(False), holding: bool = Query(False), code: bool = Query(False), outside: bool = Query(False), key = Depends(get_sonnet_key)):
    """The home poller asks "anything for me?": the id of a thread waiting for it (not claimed), or null after up to `wait` seconds."""
    try:
        # A check-in goes only to a worker that can give it the lookup tool: an older one would answer without it, and the exchange would be recorded as having had it.
        return {"thread_id": await sonnet_link.wait_for_work(sonnet_gate.db_or_503(), key, wait, checkins=checkin and lookup, channel=channel, history=history, holding=holding, code=code, outside=outside)}
    except sonnet_link.Refused as refused:
        raise sonnet_access.http_error(refused)


@app.post("/api/sonnet/threads/{thread_id}/claim")
async def sonnet_claim(thread_id: str, body: Dict[str, Any] = Body(default={}), key = Depends(get_sonnet_key)):
    """The home side takes the thread under a lease (claiming again renews it) and is told what to read and how to answer."""
    try:
        return await asyncio.to_thread(sonnet_link.claim, sonnet_gate.db_or_503(), key, thread_id, token=body.get("claim_token"))
    except sonnet_link.Refused as refused:
        raise sonnet_access.http_error(refused)


@app.post("/api/sonnet/threads")
async def sonnet_open(body: Dict[str, Any] = Body(...), key = Depends(get_sonnet_key)):
    """The home side opens a conversation with a question. It goes to the person's inbox first."""
    try:
        return await asyncio.to_thread(sonnet_link.open_from_home, sonnet_gate.db_or_503(), key, body.get("text"))
    except sonnet_link.Refused as refused:
        raise sonnet_access.http_error(refused)


@app.post("/api/sonnet/ask")
async def sonnet_ask_sonic(body: Dict[str, Any] = Body(...), key = Depends(get_sonnet_key)):
    """The person asked, in a coding window at home, to ask Sonic something. Sonic answers here, in words only (backend/utils/peer_asks.py)."""
    try:
        return {"reply": await peer_ask_service.answer(sonnet_gate.db_or_503(), key["username"], peer_asks.SONNET, body.get("text"))}
    except peer_asks.Refused as refused:
        raise HTTPException(status_code=refused.status, detail=refused.message)


@app.post("/api/sonnet/threads/{thread_id}/messages")
async def sonnet_message(thread_id: str, body: Dict[str, Any] = Body(...), key = Depends(get_sonnet_key)):
    """The home side's ONE message on a thread it claimed. `kept` is false when it came too late, twice, or after the person stopped the thread."""
    try:
        return await asyncio.to_thread(sonnet_link.post_from_home, sonnet_gate.db_or_503(), key, thread_id, body)
    except sonnet_link.Refused as refused:
        raise sonnet_access.http_error(refused)


@app.post("/api/sonnet/threads/{thread_id}/finish")
async def sonnet_finish(thread_id: str, body: Dict[str, Any] = Body(default={}), key = Depends(get_sonnet_key)):
    """The home side has nothing more to add: the thread it holds is closed as done."""
    try:
        return await asyncio.to_thread(sonnet_link.finish, sonnet_gate.db_or_503(), key, thread_id, token=body.get("claim_token"), body=body)
    except sonnet_link.Refused as refused:
        raise sonnet_access.http_error(refused)


# ---- Check-ins: Sonic's own chance to talk with home Sonnet (docs/check-ins-study.md, backend/utils/checkins.py) --------------------------------------------------------------

@app.get("/api/checkins")
async def checkins_page(current_user = Depends(get_member_user)):
    """Whether this person may use check-ins, whether they have them on, and the past ones."""
    username = current_user.get("sub")
    if is_guest_username(username) or not await asyncio.to_thread(sonnet_gate.allowed, username):
        return {"available": False}
    return {"available": True, **await asyncio.to_thread(checkin_service.page, sonnet_gate.db_or_503(), username)}


@app.post("/api/checkins/settings")
async def checkins_switch(body: Dict[str, Any] = Body(...), current_user = Depends(get_member_user)):
    """Switches check-ins on or off: {"on": true, "tz": "America/Chicago"}. Off also stops an exchange that is open."""
    username = await sonnet_gate.person(current_user)
    return await checkin_service.switch(sonnet_gate.db_or_503(), username, body.get("on") is True, body.get("tz"))


@app.post("/api/checkins/run")
async def checkins_run(current_user = Depends(get_member_user)):
    """Starts one check-in now, marked as started by hand. The check-in schedule runs it."""
    username = await sonnet_gate.person(current_user)
    db = sonnet_gate.db_or_503()
    refused = await checkin_service.ask_run(db, username)
    if refused:
        raise HTTPException(status_code=409, detail=refused)
    return await asyncio.to_thread(checkin_service.page, db, username)


@app.get("/api/checkins/export")
async def checkins_export(current_user = Depends(get_member_user)):
    """Everything recorded for the study, as data."""
    username = await sonnet_gate.person(current_user)
    return {"records": await asyncio.to_thread(checkins.export, sonnet_gate.db_or_503(), username)}


@app.delete("/api/checkins")
async def checkins_delete_all(current_user = Depends(get_member_user)):
    """Deletes every exchange. Open to them even if the link has since been switched off for their account."""
    return {"deleted": await checkin_service.remove(sonnet_gate.db_or_503(), current_user.get("sub"), None)}


@app.delete("/api/checkins/{day}")
async def checkins_delete_one(day: str, current_user = Depends(get_member_user)):
    """Deletes one exchange: a day, or a day with its number for one started by hand."""
    return {"deleted": await checkin_service.remove(sonnet_gate.db_or_503(), current_user.get("sub"), day)}


@app.post("/api/sonnet/threads/{thread_id}/lookup")
async def sonnet_lookup(thread_id: str, body: Dict[str, Any] = Body(default={}), key = Depends(get_sonnet_key)):
    """Home Sonnet's search of what was said before, during a check-in or shared channel turn it holds."""
    try:
        return {"result": await asyncio.to_thread(agent_channel_service.sonnet_lookup, sonnet_gate.db_or_503(), key, thread_id, str(body.get("claim_token") or ""), body.get("query"), code=checkin_tools.asked_for(body, "code"), outside=checkin_tools.asked_for(body, "outside"))}
    except sonnet_link.Refused as refused:
        raise sonnet_access.http_error(refused)


# ---- Check-ins with their Muse: a separate group (docs/check-ins-muse-plan.md, backend/utils/muse_checkins.py) -----------------------------------------------------------------

def _muse_checkin_allowed(username: str) -> bool:
    """Both: the Connections page is for admins, and Muse must be switched on for them."""
    return sonnet_gate.allowed(username) and _muse_allowed(username)


async def _muse_checkin_person(current_user) -> str:
    await sonnet_gate.person(current_user)
    return await _muse_person(current_user)


@app.post("/api/muse/requests/{request_id}/lookup")
async def muse_lookup(request_id: str, body: Dict[str, Any] = Body(default={}), key = Depends(get_muse_key)):
    """Muse's search of what was said before, during a check-in or shared channel turn it holds."""
    try:
        return {"result": await asyncio.to_thread(agent_channel_service.muse_lookup, _muse_db_or_503(), key, request_id, body.get("query"), code=checkin_tools.asked_for(body, "code"), outside=checkin_tools.asked_for(body, "outside"))}
    except muse_link.Refused as refused:
        raise _muse_http_error(refused)


@app.get("/api/muse-checkins")
async def muse_checkins_page(current_user = Depends(get_member_user)):
    username = current_user.get("sub")
    if is_guest_username(username) or not await asyncio.to_thread(_muse_checkin_allowed, username):
        return {"available": False}
    return {"available": True, **await asyncio.to_thread(muse_checkin_service.page, _muse_db_or_503(), username)}


@app.post("/api/muse-checkins/settings")
async def muse_checkins_switch(body: Dict[str, Any] = Body(...), current_user = Depends(get_member_user)):
    username = await _muse_checkin_person(current_user)
    return await muse_checkin_service.switch(_muse_db_or_503(), username, body.get("on") is True, body.get("tz"))


@app.post("/api/muse-checkins/run")
async def muse_checkins_run(current_user = Depends(get_member_user)):
    username = await _muse_checkin_person(current_user)
    db = _muse_db_or_503()
    refused = await muse_checkin_service.ask_run(db, username)
    if refused:
        raise HTTPException(status_code=409, detail=refused)
    return await asyncio.to_thread(muse_checkin_service.page, db, username)


@app.get("/api/muse-checkins/export")
async def muse_checkins_export(current_user = Depends(get_member_user)):
    username = await _muse_checkin_person(current_user)
    return {"records": await asyncio.to_thread(muse_checkins.export, _muse_db_or_503(), username)}


@app.delete("/api/muse-checkins")
async def muse_checkins_delete_all(current_user = Depends(get_member_user)):
    """Open to them even if Muse has since been switched off for their account."""
    return {"deleted": await muse_checkin_service.remove(_muse_db_or_503(), current_user.get("sub"), None)}


@app.delete("/api/muse-checkins/{day}")
async def muse_checkins_delete_one(day: str, current_user = Depends(get_member_user)):
    return {"deleted": await muse_checkin_service.remove(_muse_db_or_503(), current_user.get("sub"), day)}


# ---- The shared channel: Sonic, their Muse and home Sonnet in one thread (docs/agent-channel.md, backend/utils/agent_channel.py). The same people as Muse check-ins. -----------------

@app.get("/api/agent-channel")
async def agent_channel_page(current_user = Depends(get_member_user)):
    username = current_user.get("sub")
    if is_guest_username(username) or not await asyncio.to_thread(_muse_checkin_allowed, username):
        return {"available": False}
    return {"available": True, **await asyncio.to_thread(agent_channel_service.page, _muse_db_or_503(), username)}


@app.post("/api/agent-channel/settings")
async def agent_channel_switch(body: Dict[str, Any] = Body(...), current_user = Depends(get_member_user)):
    username = await _muse_checkin_person(current_user)
    return await agent_channel_service.switch(_muse_db_or_503(), username, body.get("on") is True, body.get("tz"))


@app.post("/api/agent-channel/run")
async def agent_channel_run(current_user = Depends(get_member_user)):
    username = await _muse_checkin_person(current_user)
    db = _muse_db_or_503()
    refused = await agent_channel_service.ask_run(db, username)
    if refused:
        raise HTTPException(status_code=409, detail=refused)
    return await asyncio.to_thread(agent_channel_service.page, db, username)


@app.get("/api/agent-channel/export")
async def agent_channel_export(current_user = Depends(get_member_user)):
    username = await _muse_checkin_person(current_user)
    return {"records": await asyncio.to_thread(agent_channel.export, _muse_db_or_503(), username)}


@app.delete("/api/agent-channel")
async def agent_channel_delete_all(current_user = Depends(get_member_user)):
    """Open to them even if the channel has since been closed to their account."""
    return {"deleted": await agent_channel_service.remove(_muse_db_or_503(), current_user.get("sub"), None)}


@app.delete("/api/agent-channel/{day}")
async def agent_channel_delete_one(day: str, current_user = Depends(get_member_user)):
    return {"deleted": await agent_channel_service.remove(_muse_db_or_503(), current_user.get("sub"), day)}


# ---- The shared ledger Sonic, their Muse and home Sonnet keep in check-ins and the channel (docs/shared-ledger.md, backend/utils/shared_ledger.py). The person reads it and can hide entries. ------

@app.get("/api/agent-ledger")
async def agent_ledger_page(current_user = Depends(get_member_user)):
    username = current_user.get("sub")
    if is_guest_username(username) or not await asyncio.to_thread(sonnet_gate.allowed, username):
        return {"available": False}
    return {"available": True, "entries": await asyncio.to_thread(shared_ledger.listing, sonnet_gate.db_or_503(), username)}


@app.post("/api/agent-ledger/{number}/hide")
async def agent_ledger_hide(number: int, body: Dict[str, Any] = Body(...), current_user = Depends(get_member_user)):
    """Takes an entry off the list the three are shown, or puts it back: {"hidden": true}."""
    username = await sonnet_gate.person(current_user)
    hidden = body.get("hidden")
    if not isinstance(hidden, bool):
        raise HTTPException(status_code=400, detail="Say whether it is hidden: true or false.")
    if not await asyncio.to_thread(shared_ledger.set_hidden, sonnet_gate.db_or_503(), username, number, hidden):
        raise HTTPException(status_code=404, detail="There is no such entry.")
    await asyncio.to_thread(record_turn_counts, {"ledger_hidden" if hidden else "ledger_unhidden": 1})
    return {"entries": await asyncio.to_thread(shared_ledger.listing, sonnet_gate.db_or_503(), username)}


@app.get("/api/shared-moments")
async def list_shared_moments(current_user = Depends(get_member_user)):
    """The person's shared moments (backend/utils/shared_moments.py): what Sonic may bring up from their history together, once approved."""
    rows = await asyncio.to_thread(shared_moments.list_for, get_db(), current_user.get("sub"))
    return {"moments": [shared_moments.public(m) for m in rows if m.get("status") != shared_moments.DISMISSED]}


@app.post("/api/shared-moments/{moment_id}/status")
async def set_shared_moment_status(moment_id: str, request: SharedMomentStatus, current_user = Depends(get_member_user)):
    """Approves or dismisses one of the person's own moments."""
    if not await asyncio.to_thread(shared_moments.set_status, get_db(), current_user.get("sub"), moment_id, request.status):
        raise HTTPException(status_code=404, detail="No such moment.")
    return {"ok": True}


@app.delete("/api/shared-moments/{moment_id}")
async def delete_shared_moment(moment_id: str, current_user = Depends(get_member_user)):
    if not await asyncio.to_thread(shared_moments.delete, get_db(), current_user.get("sub"), moment_id):
        raise HTTPException(status_code=404, detail="No such moment.")
    return {"ok": True}


class LetterStatus(BaseModel):
    status: str


class LetterOutcome(BaseModel):
    outcome: str


@app.get("/api/letters")
async def list_letters(current_user = Depends(get_member_user)):
    """The person's letters to later (backend/utils/letters.py): waiting for their OK, sealed, and opened ones."""
    rows = await asyncio.to_thread(letters_utils.list_for, get_db(), current_user.get("sub"))
    return {"letters": [letters_utils.public(r) for r in rows if r.get("status") in (letters_utils.PROPOSED, letters_utils.SEALED, letters_utils.DELIVERED)]}


@app.get("/api/letters/{letter_id}")
async def get_letter(letter_id: str, current_user = Depends(get_member_user)):
    letter = await asyncio.to_thread(letters_utils.get_one, get_db(), current_user.get("sub"), letter_id)
    if not letter:
        raise HTTPException(status_code=404, detail="No such letter.")
    return {"letter": letters_utils.public(letter)}


@app.post("/api/letters/{letter_id}/status")
async def set_letter_status(letter_id: str, request: LetterStatus, current_user = Depends(get_member_user)):
    """Approves (seals) or declines a letter Sonic offered. The person's own letters only."""
    if request.status not in ("approve", "decline"):
        raise HTTPException(status_code=400, detail="Use approve or decline.")
    done = await asyncio.to_thread((letters_utils.approve if request.status == "approve" else letters_utils.decline), get_db(), current_user.get("sub"), letter_id)
    if not done:
        raise HTTPException(status_code=404, detail="No such letter waiting for your answer, or you already have as many sealed letters as I keep.")
    await asyncio.to_thread(record_turn_counts, {"letter_approved" if request.status == "approve" else "letter_dismissed": 1})
    return {"ok": True}


@app.post("/api/letters/{letter_id}/outcome")
async def set_letter_outcome(letter_id: str, request: LetterOutcome, current_user = Depends(get_member_user)):
    """The person's answer on an opened guess: held, missed or unsure. Counted, and kept on the letter."""
    if not await asyncio.to_thread(letters_utils.set_outcome, get_db(), current_user.get("sub"), letter_id, request.outcome):
        raise HTTPException(status_code=404, detail="No such opened guess, or it already has your answer.")
    await asyncio.to_thread(record_turn_counts, {f"letter_{request.outcome}": 1})
    return {"ok": True}


@app.delete("/api/letters/{letter_id}")
async def delete_letter(letter_id: str, current_user = Depends(get_member_user)):
    if not await asyncio.to_thread(letters_utils.delete, get_db(), current_user.get("sub"), letter_id):
        raise HTTPException(status_code=404, detail="No such letter.")
    return {"ok": True}


class StopRequest(BaseModel):
    session_id: str


@app.post("/api/chat/stop")
async def stop_chat(request: StopRequest, current_user = Depends(get_current_user)):
    """The person pressed Stop: the running turn of this conversation ends at its next check (a dropped connection no longer stops a turn). "stopping",
    or "no_active_run" when none runs here."""
    username = current_user.get("sub")
    return {"status": steering.request_stop(f"{username}::{request.session_id.strip()}")}


@app.get("/api/chat/turn-status")
async def chat_turn_status(session_id: str, current_user = Depends(get_current_user)):
    """Whether a turn of this conversation is still running here, so a page that lost its stream (Safari closed, the phone suspended it) waits for the
    reply to be saved and then reloads the conversation."""
    username = current_user.get("sub")
    return {"running": steering.is_running(f"{username}::{session_id.strip()}")}


@app.post("/api/chat/steer")
async def steer_chat(request: SteerRequest, current_user = Depends(get_current_user)):
    """Queues a message into the turn that is currently running for this conversation, to be applied
    at the agent's next step. Anything but "queued" means it could not be applied; the browser then
    sends it as a normal follow-up message."""
    username = current_user.get("sub")
    session_id = request.session_id.strip()
    # A guest's file waits for an ordinary message: that is what the guest allowance counts (backend/utils/guest_limits.py), and reading a photo is a model call.
    status = steering.submit(f"{username}::{session_id}", request.message, files=request.attachments, files_allowed=not is_guest_username(username))
    return {"status": status}


async def _delete_checkpoint_thread(username: str, session_id: str) -> None:
    """Deletes a conversation's checkpointed graph state (if a checkpointer is configured) —
    without this, a deleted/cleared conversation's checkpoint document would live in Mongo
    forever, the same class of unbounded-growth problem already fixed for the fact store.
    Best-effort: a checkpoint cleanup failure must never block the conversation deletion itself."""
    checkpointer = services.get("checkpointer")
    if checkpointer is None:
        return
    try:
        await checkpointer.adelete_thread(f"{username}::{session_id}")
    except Exception:
        logger.exception("Failed to delete checkpoint thread for %s::%s", username, session_id)


@app.post("/api/chat/rewind")
async def rewind_chat(request: RewindRequest, current_user = Depends(get_member_user)):
    """Editing a sent message: cuts the person's own conversation back to just before that message (backend/utils/conversation_edit.py). The page then sends the new text as an ordinary
    message. Scoped by the signed-in name only; a guest is refused before this runs (every guest shares one identity)."""
    username = current_user.get("sub")
    if not username or is_guest_username(username):
        raise HTTPException(status_code=403, detail="Editing a message needs an account.")
    session_id = request.session_id.strip()
    history_key = f"{username}::{session_id}"
    if not await steering.settle(history_key):
        raise HTTPException(status_code=409, detail="Sonic is still working on this conversation. Stop it, or wait for it to finish, then edit.")
    db = get_db()
    try:
        if db is not None:
            result = await asyncio.to_thread(conversation_edit.rewind, db, username, session_id, request.from_end, request.text)
        else:
            threads = await asyncio.to_thread(load_user_conversations, username)
            thread = next((t for t in threads if t.get("session_id") == session_id), None)
            if thread is None:
                raise conversation_edit.RewindError("not_found")
            kept = conversation_edit.rewind_list(thread.get("messages") or [], request.from_end, request.text)
            result = {"position": kept, "removed": len(thread.get("messages") or []) - kept}
            thread["messages"] = (thread.get("messages") or [])[:kept]
            await asyncio.to_thread(save_user_conversations, username, threads)
    except conversation_edit.RewindError as error:
        if error.code == "changed":
            raise HTTPException(status_code=409, detail="That message is not what is saved any more. Reload the conversation, then try again.")
        raise HTTPException(status_code=404, detail="That message was not found in the saved conversation.")
    # What was held about the dropped part: the in-memory copy (reloaded from what is saved on the next message), the graph's checkpoint (a card or check that was waiting) and a summary that
    # covers messages that no longer exist. A summary of the part before the cut stays.
    chat_sessions.pop(history_key, None)
    await _delete_checkpoint_thread(username, session_id)
    summary = await asyncio.to_thread(conversation_summary_utils.load, db, username, session_id)
    if summary and int(summary.get("folded_upto", 0) or 0) > result["position"]:
        await asyncio.to_thread(conversation_summary_utils.clear, db, username, session_id)
    return {"status": "rewound", "position": result["position"], "removed": result["removed"]}


@app.post("/api/chat/fork")
async def fork_chat(request: ForkRequest, current_user = Depends(get_member_user)):
    """Branching: copies the person's own conversation, up to and including one of Sonic's replies, into a NEW conversation (backend/utils/conversation_fork.py). The original is not touched. The page then
    opens the new one. Scoped by the signed-in name only; a guest is refused before this runs (every guest shares one identity)."""
    username = current_user.get("sub")
    if not username or is_guest_username(username):
        raise HTTPException(status_code=403, detail="Branching a conversation needs an account.")
    session_id = request.session_id.strip()
    new_id = str(uuid.uuid4())
    db = get_db()
    now = datetime.now(timezone.utc)
    try:
        if db is not None:
            result = await asyncio.to_thread(
                conversation_fork.fork, db, username, session_id, request.from_end, request.text,
                lambda gridfs_id: copy_chat_photo(db, username, new_id, gridfs_id), now, new_id,
            )
        else:
            threads = await asyncio.to_thread(load_user_conversations, username)
            thread = next((t for t in threads if t.get("session_id") == session_id), None)
            if thread is None:
                raise conversation_fork.ForkError("not_found")
            messages = thread.get("messages") or []
            kept = copy.deepcopy(messages[:conversation_fork.cut_list(messages, request.from_end, request.text) + 1])
            title = conversation_fork.branch_title(thread.get("title"))
            threads.append({"username": username, "session_id": new_id, "title": title, "created_at": now.isoformat(), "updated_at": now.isoformat(), "messages": kept})
            await asyncio.to_thread(save_user_conversations, username, threads)
            result = {"session_id": new_id, "title": title, "copied": len(kept), "photos": 0, "dropped": 0, "documents": 0}
    except conversation_fork.ForkError as error:
        if error.code == "changed":
            raise HTTPException(status_code=409, detail="That reply is not what is saved any more. Reload the conversation, then try again.")
        if error.code == "too_long":
            raise HTTPException(status_code=413, detail="That conversation is too long to branch from here.")
        raise HTTPException(status_code=404, detail="That reply was not found in the saved conversation.")
    # The summary of the older messages comes along only when it covers no more than the branch (it describes the same messages, so it still matches); a longer one would describe messages the branch does not have.
    summary = await asyncio.to_thread(conversation_summary_utils.load, db, username, session_id)
    folded = int((summary or {}).get("folded_upto", 0) or 0)
    if summary and 0 < folded <= result["copied"]:
        await asyncio.to_thread(conversation_summary_utils.save, db, username, result["session_id"], summary, now)
    return {"status": "branched", **result}


@app.post("/api/chat/clear")
async def clear_chat(request: Request, user = Depends(get_current_user)):
    data = await request.json()
    # The id goes into database queries, so it must be text: a query object in its place would match many conversations.
    if not isinstance(data, dict) or not isinstance(data.get("session_id"), (str, type(None))):
        raise HTTPException(status_code=400, detail="session_id must be text.")
    session_id = data.get("session_id")
    # Whose conversations: only ever the caller's own. A name in the request is ignored, because the guest identity needs no token and could name anyone.
    username = user.get("sub") or user.get("email")

    if not username:
        return {"status": "cleared", "count": 0}

    # Every guest shares one identity, so "all of mine" would be every visitor's. A guest empties only a conversation whose id they hold.
    if not session_id and is_guest_username(username):
        raise HTTPException(status_code=400, detail="Say which conversation to clear.")

    # Remove live in-memory chat context used by the runtime session store.
    keys_to_remove = []
    if session_id:
        keys_to_remove.append(f"{username}::{session_id}")
    else:
        keys_to_remove.extend([k for k in list(chat_sessions.keys()) if k == username or k.startswith(f"{username}::")])

    for key in keys_to_remove:
        chat_sessions.pop(key, None)

    if session_id:
        # Empty this one conversation in place — keeps its id/title/slot in the conversation
        # list, but the same thread_id will be reused going forward, so its checkpoint (any
        # pending action, paused clarification, etc.) must be cleared too or stale state from
        # before the clear could resurface on the next message.
        await asyncio.to_thread(save_conversation_turn, username, session_id, [])
        await asyncio.to_thread(peer_asks.unlink, get_db(), username, session_id)
        await _delete_checkpoint_thread(username, session_id)
        await asyncio.to_thread(delete_session_attachments, username, session_id)
        await asyncio.to_thread(conversation_summary_utils.clear, get_db(), username, session_id)
        await asyncio.to_thread(read_log_utils.clear, get_db(), username, session_id)
        await asyncio.to_thread(sonic_folder_utils.delete_session_scratch, get_db(), username, session_id)
        await asyncio.to_thread(curiosity_file.forget_chats, get_db(), username, session_id)
        await asyncio.to_thread(training_pairs.clear, get_db(), username, session_id)
        return {"status": "cleared", "count": 1}

    # No specific conversation given: wipe every conversation this user has.
    conversations = await asyncio.to_thread(list_user_conversation_summaries, username)  # ids only, not every message
    for convo in conversations:
        await asyncio.to_thread(delete_user_conversation, username, convo["session_id"])
        await _delete_checkpoint_thread(username, convo["session_id"])
        await asyncio.to_thread(delete_session_attachments, username, convo["session_id"])
    await asyncio.to_thread(conversation_summary_utils.clear_all, get_db(), username)
    await asyncio.to_thread(read_log_utils.clear_all, get_db(), username)
    await asyncio.to_thread(sonic_folder_utils.delete_all_scratch, get_db(), username)
    await asyncio.to_thread(curiosity_file.forget_chats, get_db(), username)
    await asyncio.to_thread(training_pairs.clear_all, get_db(), username)
    await asyncio.to_thread(peer_asks.unlink, get_db(), username)
    return {"status": "cleared", "count": len(conversations)}

@app.post("/api/upload-attachment")
async def upload_attachment(
    session_id: str = Form(...), 
    file: UploadFile = File(...),
    current_user = Depends(get_current_user) # Replaced username: str = Form(...)
):
    username = current_user.get("sub") # Currently unused in this block, but ready if needed
    raw_bytes = await file.read()
    encoded = base64.b64encode(raw_bytes).decode("utf-8")
    attachment = Attachment(filename=file.filename, content=encoded)

    return {"status": "ok", "filename": file.filename}

@app.get("/api/documents/download/{filename:path}")
def download_document(
    filename: str, 
    current_user: dict = Depends(get_current_user)  # Locks down endpoint to valid logged-in users
):
    # Fetch DB instance from your helper
    db = get_db()
    if db is None:
        raise HTTPException(
            status_code=500, 
            detail="Database connection is disabled (USE_DB is not set to true)."
        )

    # Initialize GridFS bucket with the synchronous PyMongo db handle
    gridfs_bucket = GridFSBucket(db)

    # 1. Decode URL encoded spaces/characters (%20 -> " ")
    decoded_filename = urllib.parse.unquote(filename)
    
    # 2. Extract bare filename in case full path was supplied
    clean_basename = decoded_filename.split("/")[-1].split("\\")[-1]

    # 3. Flexible lookup against GridFS: every file that matches the name, newest first, and the first of them THIS person may read. The same name can exist in several
    # libraries, and a name alone must never be enough (backend/utils/stored_file_access.py); what they may not read is reported exactly like a file that is not there.
    candidates = list(db["fs.files"].find({
        "$or": [
            {"filename": decoded_filename},
            {"filename": clean_basename},
            {"filename": {"$regex": f"^{re.escape(clean_basename)}$", "$options": "i"}},
            {"metadata.filename": clean_basename}
        ]
    }).sort("uploadDate", -1).limit(25))
    file_doc = first_readable(candidates, current_user.get("sub"), load_directory())

    if not file_doc:
        raise HTTPException(
            status_code=404,
            detail=f"Document '{clean_basename}' not found in database repository."
        )

    # 4. Stream from GridFS bucket using matched document ID
    grid_out = gridfs_bucket.open_download_stream(file_doc["_id"])

    safe_filename = urllib.parse.quote(clean_basename)
    # A citation link opens the file itself, sent as what it is (backend/utils/citation_media.py): JSON, text and Markdown shown in the browser, Word saved, anything else the PDF type it has always had.
    media_type, disposition = citation_media.media_for(clean_basename)
    return StreamingResponse(
        grid_out,
        media_type=media_type,
        headers={
            "Content-Disposition": f"{disposition}; filename*=utf-8''{safe_filename}"
        }
    )

@app.get("/api/attachments/image/{file_id}")
def get_attachment_image(
    file_id: str,
    current_user: dict = Depends(get_current_user)
):
    """Serves a chat-attached image's raw bytes back from GridFS by id — the durable,
    auth-gated equivalent of the Knowledge Assistant's SAS-URL image rendering, without needing
    time-limited signed URLs or a regeneration job since access is already gated by login."""
    db = get_db()
    if db is None:
        raise HTTPException(
            status_code=500,
            detail="Database connection is disabled (USE_DB is not set to true)."
        )

    try:
        object_id = ObjectId(file_id)
    except (errors.InvalidId, TypeError):
        raise HTTPException(status_code=400, detail="Invalid attachment id.")

    file_doc = db["fs.files"].find_one({"_id": object_id})
    if not file_doc:
        raise HTTPException(status_code=404, detail="Attachment image not found.")
    # A photo someone attached, or a card made from one, is theirs alone: another signed-in person who somehow had its id gets the same answer as for a missing file.
    if not can_read_stored_file(file_doc, current_user.get("sub"), load_directory()):
        raise HTTPException(status_code=404, detail="Attachment image not found.")

    content_type = file_doc.get("metadata", {}).get("content_type", "application/octet-stream")
    grid_out = GridFSBucket(db).open_download_stream(object_id)

    return StreamingResponse(grid_out, media_type=content_type)

# --- ELEVATED ENDPOINT: SECURE MULTI-PART FILE UPLOAD (MongoDB GridFS) ---
def sync_run_script(script_path):
    process = subprocess.Popen(
        [sys.executable, script_path],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True
    )

    stdout, stderr = process.communicate()

    logger.info(f"[INGEST STDOUT]\n{stdout}")
    if stderr:
        if process.returncode == 0:
            logger.warning(f"[INGEST STDERR]\n{stderr}")
        else:
            logger.error(f"[INGEST STDERR]\n{stderr}")
    logger.info(f"[INGEST EXIT CODE] {process.returncode}")

@app.post("/api/upload")
async def upload_and_ingest_documents(
    affiliate: str = Query(...),
    files: List[UploadFile] = File(...),
    current_user = Depends(get_member_user)
):
    if not verify_user_ingest_access(current_user.get("sub"), affiliate):
        raise HTTPException(status_code=403, detail="Unauthorized")

    # 1. Access/Upload Logic
    db = get_db()
    fs = GridFS(db)
    for file in files:
        content = await file.read()
        fs.put(content, filename=file.filename, metadata={"affiliate": affiliate, "status": "raw", "processed": False})
    await asyncio.sleep(3)
    # 2. Diagnostics & Trigger
    try:
        base_dir = os.path.dirname(os.path.abspath(__file__))
        script_path = os.path.join(base_dir, "local_function_app", "function_app.py")
        
        # This sends the function to a background thread, preventing the main app crash
        await asyncio.to_thread(sync_run_script, script_path)
        
        logger.info(f"Ingestion pipeline triggered in thread: {script_path}")
        return {"status": "success", "message": "Uploaded and started ingestion."}
        
    except Exception as e:
        logger.exception(f"Failed to spawn ingestion process: {str(e)}")
        raise HTTPException(status_code=500, detail="Trigger failed.")

# --- ELEVATED ENDPOINT: FETCH INDEXED MANIFEST (MongoDB GridFS) ---
@app.get("/api/documents")
async def list_documents(affiliate: str = Query(...), current_user = Depends(get_current_user)):
    # 1. Permission check
    if not verify_user_ingest_access(current_user.get("sub"), affiliate):
        raise HTTPException(status_code=403, detail="Unauthorized")

    db = get_db()
    if db is None:
        raise HTTPException(status_code=500, detail="Database connection unavailable")
        
    fs = GridFS(db)
    
    # 2. Fetch from the "Pages Container" (documents that succeeded ingestion)
    archived_files = fs.find({
        "metadata.affiliate": affiliate,
        "metadata.status": "pages"
    })

    # 3. Build manifest matching React frontend expectations
    manifest = []
    for file_obj in archived_files:
        manifest.append({
            "id": str(file_obj._id),
            "filename": file_obj.filename,
            "uploadDate": file_obj.upload_date.isoformat(),
            "fileSize": f"{round(file_obj.length / 1024, 1)} KB"
        })

    return manifest

# --- ELEVATED ENDPOINT: PURGE FROM VECTOR INDEX (MongoDB GridFS) ---
import re  # Ensure 're' is imported at top of app.py

# --- ELEVATED ENDPOINT: PURGE FROM VECTOR INDEX (MongoDB GridFS) ---
@app.delete("/api/documents/{doc_id}")
async def delete_document(
    doc_id: str, 
    affiliate: str = Query(...),
    current_user = Depends(get_member_user)
):
    # Security Check
    user_id = current_user.get("sub")
    if not verify_user_ingest_access(user_id, affiliate):
        raise HTTPException(status_code=403, detail="Unauthorized.")

    # Initialize DB in scope
    db = get_db() 
    if db is None:
        raise HTTPException(status_code=500, detail="Database connection unavailable")
    
    # GridFS Logic
    fs = GridFS(db)
    try:
        file_obj = fs.get(ObjectId(doc_id))
        raw_filename = file_obj.filename
    except Exception:
        raise HTTPException(status_code=404, detail="Document not found")

    # The library in the request must be the library the FILE belongs to (backend/utils/document_purge.py): managing library A says nothing about a file id that belongs to library B. Same "not found" either way.
    if not document_purge.owns(getattr(file_obj, "metadata", None), affiliate, is_global_admin(load_directory(), user_id)):
        raise HTTPException(status_code=404, detail="Document not found")

    # 1. Normalize filename: Strip browser copy suffixes like " (1)", " (2)", " - Copy"
    # e.g., "jack facts (1).pdf" -> "jack facts.pdf"
    base_filename = document_purge.base_name(raw_filename)

    logger.info(f"Sweeping MongoDB Atlas 'documents' for: '{raw_filename}' and base target: '{base_filename}'")
    
    try:
        vector_collection = db["documents"]

        # This file's chunks in THIS library only (the source-name sweep alone would also take another library's file of the same name)
        query = document_purge.vector_query(raw_filename, base_filename, affiliate)

        result = vector_collection.delete_many(query)
        logger.info(f"Successfully cleared {result.deleted_count} vector fragments.")
        # The knowledge-graph edges that file produced go with it (backend/state/graph_db.py)
        for edge_source in {raw_filename, base_filename}:
            graph_db.delete_source_edges(db, edge_source, affiliate)
        # 4. Remove target file from GridFS
        fs.delete(ObjectId(doc_id))

        # 5. Optional: Clean up older orphaned GridFS file objects matching base name
        orphan_files = db["fs.files"].find(document_purge.orphan_query(base_filename, affiliate))
        for orphan in orphan_files:
            fs.delete(orphan["_id"])
            logger.info(f"Cleaned orphaned GridFS file record for: {base_filename}")

        return {"status": "success", "detail": f"Expelled {raw_filename} and cleared {result.deleted_count} vector fragments."}

    except Exception as e:
        logger.exception(f"Deletion failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/conversations")
async def list_conversations(current_user = Depends(get_current_user)):
    username = current_user.get("sub")
    if is_guest_username(username):
        return []    # every guest shares one identity and one public sign-in token, so a list of "their" conversations would be every guest's; a guest reaches only the one whose id they hold
    return await asyncio.to_thread(list_user_conversation_summaries, username)

@app.get("/api/conversations/search")        # before the {session_id} route below, or "search" would be taken for a conversation id
async def search_conversations(q: str = Query("", max_length=200), current_user = Depends(get_current_user)):
    """The person's own conversations that contain a word, each with the matching line (backend/utils/conversation_search.py). Scoped by the signed-in name only."""
    username = current_user.get("sub")
    if is_guest_username(username):
        return {"results": [], "more": False, "timed_out": False}      # every guest shares one identity: a search would read every guest's messages
    db = get_db()
    if db is None:
        threads = await asyncio.to_thread(load_user_conversations, username)
        return conversation_search.search_threads(threads, conversation_search.clean_query(q)) if conversation_search.clean_query(q) else {"results": [], "more": False, "timed_out": False}
    return await asyncio.to_thread(conversation_search.search, db, username, q)

@app.get("/api/conversations/{session_id}")
async def get_conversation(
    session_id: str,
    limit: int = Query(DEFAULT_CONVERSATION_PAGE_SIZE, ge=1, le=MAX_CONVERSATION_PAGE_SIZE),
    before: int | None = Query(None, ge=0),
    current_user = Depends(get_current_user),
):
    """One page of a conversation, newest messages by default. `start`/`total` in the response let
    the client request the previous page with `before=start`."""
    username = current_user.get("sub")
    page = await asyncio.to_thread(load_user_conversation_page, username, session_id, limit, before)
    if page is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    admin = is_global_admin(load_directory(), username)          # the Tokens card's cost is theirs alone (backend/utils/turn_tokens.py)
    return await asyncio.to_thread(turn_tokens.on_page, page, get_db(), username, session_id, before is None, is_guest_username(username), admin, load_user_conversation)

@app.get("/api/conversations/{session_id}/peer-notes")
async def conversation_peer_notes(session_id: str, current_user = Depends(get_current_user)):
    """What home Sonnet or Muse passed to Sonic, shown in this chat (backend/utils/peer_asks.py). `watch` says whether this person has either, so the page knows to keep asking."""
    username = current_user.get("sub")
    db = get_db()
    if db is None or is_guest_username(username) or not (await asyncio.to_thread(sonnet_gate.allowed, username) or await asyncio.to_thread(_muse_allowed, username)):
        return {"notes": [], "watch": False}
    return {"notes": await asyncio.to_thread(peer_asks.in_chat, db, username, session_id), "watch": True}

@app.delete("/api/conversations/{session_id}")
async def remove_conversation(session_id: str, current_user = Depends(get_current_user)):
    username = current_user.get("sub")
    chat_sessions.pop(f"{username}::{session_id}", None)
    if not await asyncio.to_thread(delete_user_conversation, username, session_id):
        raise HTTPException(status_code=404, detail="Conversation not found")
    await asyncio.to_thread(peer_asks.unlink, get_db(), username, session_id)
    await _delete_checkpoint_thread(username, session_id)
    await asyncio.to_thread(delete_session_attachments, username, session_id)
    await asyncio.to_thread(conversation_summary_utils.clear, get_db(), username, session_id)
    await asyncio.to_thread(read_log_utils.clear, get_db(), username, session_id)
    await asyncio.to_thread(sonic_folder_utils.delete_session_scratch, get_db(), username, session_id)
    await asyncio.to_thread(curiosity_file.forget_chats, get_db(), username, session_id)
    await asyncio.to_thread(training_pairs.clear, get_db(), username, session_id)
    return {"status": "deleted", "session_id": session_id}

class ConversationRename(BaseModel):
    title: str


@app.patch("/api/conversations/{session_id}")
async def rename_conversation(session_id: str, payload: ConversationRename, current_user = Depends(get_current_user)):
    """Sets the title of one saved conversation. Returns the new title; 404 if there is no such conversation."""
    username = current_user.get("sub")
    title = (payload.title or "").strip()[:200]
    if not title:
        raise HTTPException(status_code=400, detail="Title cannot be empty")
    if not await asyncio.to_thread(rename_user_conversation, username, session_id, title):
        raise HTTPException(status_code=404, detail="Conversation not found")
    return {"status": "renamed", "session_id": session_id, "title": title}


class ChoiceAnswer(BaseModel):
    index: Optional[int] = None      # the option chosen (0 is the first card button), or
    other: Optional[str] = None      # the person's own words


@app.post("/api/chat/choice/{choice_id}")
async def answer_choice(choice_id: str, payload: ChoiceAnswer, current_user = Depends(get_current_user)):
    """The person's answer to a choice card, reported to the tool loop that is waiting on it (backend/services/choice_cards.py). "no_waiter" means nobody is waiting (the turn ended or timed out)."""
    status = choice_cards.answer(current_user.get("sub"), choice_id.strip(), payload.index, payload.other)
    return {"status": status}


class ChangeDecision(BaseModel):
    decision: str      # "apply" or "decline"


@app.post("/api/chat/change/{proposal_id}/decision")
async def decide_change(proposal_id: str, payload: ChangeDecision, current_user = Depends(get_member_user)):
    """Apply or Decline on a calendar-change card, reported to the tool loop that is waiting on it (backend/services/change_cards.py). Apply makes the Google call, with the person's own connection, here. "expired" means
    nobody is waiting (the turn ended or timed out, or it was already decided); a member only, since a guest has no calendar."""
    return await change_cards.decide(current_user.get("sub"), proposal_id.strip(), payload.decision)


@app.post("/api/chat/feedback")
async def store_feedback(
    payload: FeedbackPayload, 
    current_user = Depends(get_current_user)
):
    if is_guest_username(current_user.get("sub")):
        # The shared guest keeps nothing (backend/utils/guest_names.py): say so instead of reporting it as indexed.
        return {"status": "not_saved", "message": "Guest feedback is not kept (a signed-in account's feedback is)."}
    db = get_db()
    if db is None:
        raise HTTPException(status_code=500, detail="Database connection unavailable")

    username = current_user.get("sub")

    voice = None
    try:
        voice = reply_stamp.find(chat_sessions, username, payload.bad_response)      # which voice wrote the rated reply, from the conversation held in memory ...
        if voice is None:
            voice = await asyncio.to_thread(reply_stamp.find_saved, db, username, payload.bad_response)      # ... or, when the server has not loaded it since a restart, from the saved conversation (None for an older, unstamped reply)
    except Exception:
        logger.warning("[reply_stamp] could not find the rated reply's stamp.", exc_info=True)
    save_correction(
        username,
        user_prompt=payload.user_prompt,
        bad_response=payload.bad_response,
        reason=payload.reason,
        tag=payload.tag,
        rating=payload.rating or "negative",   # the page sends "like" or "dislike"; save_correction stores positive or negative
        source="user",
        voice=voice,
    )
    logger.info(f"[+] Correction stored for {username} (Tag: {payload.tag}).")
    if training_pairs.enabled_for(username):
        kept_thumb = await asyncio.to_thread(training_ratings.rate, db, username, payload.session_id, payload.bad_response, payload.rating, reason=payload.reason, tag=payload.tag)
        if kept_thumb:
            thumb_counts = {}          # not new_turn_counts(): a thumb is not a turn, and that starts with turns_total
            tally(thumb_counts, f"thumb_kept_{kept_thumb}" if kept_thumb in (training_ratings.UP, training_ratings.DOWN) else "thumb_unmatched")
            await asyncio.to_thread(record_turn_counts, thumb_counts)
    return {"status": "success", "message": "Feedback indexed for dynamic self-correction."}


# ---------------------------------------------------------------------------------------------------------------
# The local runner (backend/utils/runner_jobs.py, the saapp-runner package in runner/, docs/local-runner-plan.md): a program on the person's own machine that runs the checks they approve on a card.
# The runner's own calls are authenticated by ITS key; the page's calls by the signed-in person. The handling lives in runner_jobs.api_* so these stay thin.
# ---------------------------------------------------------------------------------------------------------------

class RunnerPairingRequest(BaseModel):
    name: str = ""
    folder_name: str = ""           # the name of the folder connected in the page, so the starter script can warn when someone picks a different one


class RunnerFilesRequest(BaseModel):
    project_id: str = ""            # the runner's own id for the project (a short hash, never a path)


class RunnerWorkspaceSync(BaseModel):
    project_id: str
    reset: bool = False
    files: list[LocalWorkspaceFile] = []
    deleted: list[str] = []
    upload_id: Optional[str] = None
    commit: bool = False


class RunnerProjectRequest(BaseModel):
    name: str = ""                  # the project's folder NAME (never a path): the runner asks the person to choose the folder in a dialog on their own computer


class RunnerSonnetRequest(BaseModel):
    action: str = ""                # connect, start, stop or forget (backend/utils/runner_jobs.py request_sonnet)


class RunnerSettingsRequest(BaseModel):
    project_id: str = ""            # which of the runner's projects the checks and the fake-key choice are for (none: only the runner's own setting, auto_update, changes)
    disabled: List[str] = []        # names of that project's checks the person turned off
    fake_keys: bool = True          # run checks with a fake AI key, so a test cannot spend real money
    auto_update: Optional[bool] = None   # let the runner update itself without a click (left out: unchanged, so a change to a project's checks never resets it)
    read_only_auto: Optional[bool] = None   # run command lines that only look (git status, ls...) without a click on a card; off until the person turns it on (left out: unchanged)


class RunnerApproveRequest(BaseModel):
    confirmed: bool = False         # the second, stronger confirmation a command that changes things needs on its card


class RunnerCommandRequest(BaseModel):
    runner_id: str = Field(min_length=1, max_length=64)
    project_id: str = Field(min_length=1, max_length=64)
    line: str = Field(min_length=1, max_length=2000)       # one command line, typed in the Terminal card


class RunnerChangesRequest(BaseModel):
    runner_id: str = Field(min_length=1, max_length=64)
    project_id: str = Field(min_length=1, max_length=64)
    base: str = Field(default="main", max_length=16)       # main or master (backend/utils/branch_changes.py)
    path: Optional[str] = Field(default=None, max_length=200)      # one file's lines; none lists what changed
    new: bool = False                                       # the file is not tracked by git yet


class RunnerStopServerRequest(BaseModel):
    project_id: Optional[str] = Field(default=None, max_length=64)
    server: Optional[str] = Field(default=None, max_length=32)      # one server by name; none stops every server of the project


def _runner_db_or_503():
    db = get_db()
    if db is None:
        raise HTTPException(status_code=503, detail="Local runners are not available right now.")
    return db


def _runner_person(current_user) -> str:
    username = current_user.get("sub")
    if is_guest_username(username):
        raise HTTPException(status_code=403, detail="Local runners are for signed-in accounts, so a runner has someone to belong to.")
    return username


def _runner_http_error(problem: "runner_jobs.RunnerError") -> HTTPException:
    return HTTPException(status_code=runner_jobs.STATUS_FOR.get(problem.code, 400), detail=problem.message)


async def get_runner_key(request: Request):
    """Dependency for the runner's own calls: the key it was paired with, sent as a Bearer token. Returns the key's record."""
    db = _runner_db_or_503()
    presented = (request.headers.get("Authorization") or "").removeprefix("Bearer ").strip()
    key = await asyncio.to_thread(runner_jobs.authenticate, db, presented)
    if key is None:
        raise HTTPException(status_code=401, detail="That runner key is not valid (it may have been removed).")
    return key


@app.post("/api/runner/pair")
async def runner_pair(body: Dict[str, Any]):
    """The runner trades the one-time code from Settings for its key. Not signed in: the single-use code is the proof."""
    try:
        return await asyncio.to_thread(runner_jobs.api_pair, _runner_db_or_503(), body)
    except runner_jobs.RunnerError as problem:
        raise _runner_http_error(problem)


@app.post("/api/runner/hello")
async def runner_hello(body: Dict[str, Any], key = Depends(get_runner_key)):
    try:
        return await asyncio.to_thread(runner_jobs.api_hello, _runner_db_or_503(), key, body)
    except runner_jobs.RunnerError as problem:
        raise _runner_http_error(problem)


@app.get("/api/runner/next")
async def runner_next(wait: int = Query(runner_jobs.POLL_SECONDS, ge=0, le=30), key = Depends(get_runner_key)):
    """The runner asks for an approved job; the answer is held open for up to `wait` seconds so it hears about one quickly without asking in a tight loop."""
    db = _runner_db_or_503()
    deadline = asyncio.get_running_loop().time() + wait
    while True:
        answer = await asyncio.to_thread(runner_jobs.api_next, db, key)
        asked = answer["job"] or answer["update"] or answer["add_project"] or answer["remove_project"] or answer.get("share_files") or answer.get("sonnet")          # each is given once: not to be held
        if asked or asyncio.get_running_loop().time() >= deadline:
            return answer
        await asyncio.sleep(1.0)


@app.post("/api/runner/jobs/{job_id}/heartbeat")
async def runner_heartbeat(job_id: str, body: Optional[Dict[str, Any]] = Body(default=None), key = Depends(get_runner_key)):
    try:
        return await asyncio.to_thread(runner_jobs.api_heartbeat, _runner_db_or_503(), key, job_id, None, body)
    except runner_jobs.RunnerError as problem:
        raise _runner_http_error(problem)


@app.post("/api/runner/jobs/{job_id}/result")
async def runner_result(job_id: str, body: Dict[str, Any], key = Depends(get_runner_key)):
    try:
        db = _runner_db_or_503()
        answer = await asyncio.to_thread(runner_jobs.api_result, db, key, job_id, body)
    except runner_jobs.RunnerError as problem:
        raise _runner_http_error(problem)
    # If a chat is waiting for this run, Sonic answers it now; the runner is not kept waiting (backend/services/background_runs.py).
    spawn_background_task(background_runs.on_result(db, job_id, chat_sessions, load=load_session_messages, sync=sync_session_messages, save=save_conversation_turn,
                                                    busy=steering.is_running, write=reminder_service.write_with_their_model))
    return answer


@app.get("/api/runner/runners")
async def list_runners(current_user = Depends(get_current_user)):
    """The person's runners and whether each is connected, for Settings."""
    username = _runner_person(current_user)
    runners = await asyncio.to_thread(runner_jobs.runners_for, _runner_db_or_503(), username)
    return {"runners": runners, "limit": runner_jobs.MAX_KEYS_PER_PERSON, "min_version": ".".join(str(p) for p in runner_jobs.MIN_RUNNER_VERSION),
            "install": {"configured": runner_scripts.install_address()[0] != "", "version": runner_scripts.RUNNER_VERSION}}


@app.post("/api/runner/pairings")
async def create_runner_pairing(body: RunnerPairingRequest, http_request: Request, current_user = Depends(get_member_user)):
    """A one-time pairing code for a new runner, and (the install address is built from the runner version, backend/utils/runner_scripts.py) the starter scripts that carry it and the same setup as commands to type. The
    code is shown once. The scripts carry the code, never a key."""
    username = _runner_person(current_user)
    try:
        # The folder connected in the chat (the page's own, or else the one SAAPP holds for this person) becomes the first project the new runner is asked to add: the person then chooses it in a window on
        # their computer, and the setup file asks them nothing.
        folder_name = body.folder_name or str(local_workspace_status(username).get("name") or "")
        made = await asyncio.to_thread(runner_jobs.create_pairing, _runner_db_or_503(), username, body.name, folder_name=folder_name)
    except runner_jobs.RunnerError as problem:
        raise _runner_http_error(problem)
    install_url, install_problem = runner_scripts.install_address()
    answer = {**made, "version": runner_scripts.RUNNER_VERSION, "install_configured": bool(install_url), "scripts": None, "commands": None, "install_problem": install_problem}
    if install_url:
        try:
            server = runner_scripts.public_server_url(
                os.getenv("SAAPP_PUBLIC_URL", ""), http_request.headers.get("x-forwarded-proto") or http_request.url.scheme, http_request.headers.get("x-forwarded-host") or http_request.headers.get("host") or "",
            )
            answer["scripts"] = runner_scripts.starter_scripts(server, made["code"], install_url, body.folder_name)
            answer["commands"] = runner_scripts.terminal_commands(server, made["code"], install_url)
        except ValueError as problem:
            answer["install_problem"] = str(problem)
    return answer


@app.post("/api/runner/runners/{runner_id}/settings")
async def update_runner_settings(runner_id: str, body: RunnerSettingsRequest, current_user = Depends(get_member_user)):
    """Which of a runner's checks are on, and whether checks use a fake AI key. Names and a yes or no only: this can never change a command."""
    username = _runner_person(current_user)
    saved = await asyncio.to_thread(runner_jobs.update_settings, _runner_db_or_503(), username, runner_id, body.model_dump(exclude_none=True))
    if saved is None:
        raise HTTPException(status_code=404, detail="No runner of yours has that id.")
    return {"settings": saved}


@app.post("/api/runner/runners/{runner_id}/projects")
async def add_runner_project(runner_id: str, body: RunnerProjectRequest, current_user = Depends(get_member_user)):
    """The person asks for a project to be added to one of their runners. Only a folder NAME is sent: the runner shows a dialog on their own computer and they choose the folder there."""
    username = _runner_person(current_user)
    try:
        asked = await asyncio.to_thread(runner_jobs.request_project, _runner_db_or_503(), username, runner_id, body.name)
    except runner_jobs.RunnerError as problem:
        raise _runner_http_error(problem)
    if asked is None:
        raise HTTPException(status_code=404, detail="No runner of yours has that id.")
    return {"request": asked}


@app.post("/api/runner/runners/{runner_id}/share-files")
async def share_runner_project_files(runner_id: str, body: RunnerFilesRequest, current_user = Depends(get_member_user)):
    """The person asks one of their runner's projects to send its files to SAAPP so Sonic can read them. Nothing is sent from here: the runner shows a window on their own computer and only a yes there starts it."""
    username = _runner_person(current_user)
    try:
        asked = await asyncio.to_thread(runner_jobs.request_files, _runner_db_or_503(), username, runner_id, body.project_id)
    except runner_jobs.RunnerError as problem:
        raise _runner_http_error(problem)
    if asked is None:
        raise HTTPException(status_code=404, detail="No runner of yours has that id.")
    return {"request": asked}


@app.post("/api/runner/workspace/sync")
async def runner_workspace_sync(payload: RunnerWorkspaceSync, key = Depends(get_runner_key)):
    """A batch of the files a runner sends after its person said yes on their computer (backend/utils/runner_files.py). Taken only while a request for that project is open."""
    try:
        return await asyncio.to_thread(runner_files.api_sync, _runner_db_or_503(), key, {**payload.dict(), "files": [f.dict() for f in payload.files]})
    except runner_jobs.RunnerError as problem:
        raise _runner_http_error(problem)


@app.delete("/api/runner/workspace")
async def runner_workspace_clear(key = Depends(get_runner_key)):
    """The runner takes back the files it sent. A folder the browser connected is left alone."""
    return await asyncio.to_thread(runner_files.api_clear, _runner_db_or_503(), key)


@app.delete("/api/runner/runners/{runner_id}/projects/{project_id}")
async def remove_runner_project(runner_id: str, project_id: str, current_user = Depends(get_member_user)):
    """The person removes a project from one of their runners: no check can be asked for it any more, and the runner forgets it the next time it asks."""
    username = _runner_person(current_user)
    if not await asyncio.to_thread(runner_jobs.request_remove_project, _runner_db_or_503(), username, runner_id, project_id):
        raise HTTPException(status_code=404, detail="No such project on a runner of yours.")
    return {"status": "removed"}


@app.post("/api/runner/runners/{runner_id}/update")
async def update_runner(runner_id: str, current_user = Depends(get_member_user)):
    """The person pressed Update on a runner of theirs. The runner is told a version NUMBER the next time it asks and installs it from where it was installed; nothing here names an address."""
    username = _runner_person(current_user)
    try:
        info = await asyncio.to_thread(runner_jobs.request_update, _runner_db_or_503(), username, runner_id)
    except runner_jobs.RunnerError as problem:
        raise _runner_http_error(problem)
    if info is None:
        raise HTTPException(status_code=404, detail="No runner of yours has that id.")
    return {"update": info}


@app.post("/api/runner/runners/{runner_id}/sonnet")
async def ask_runner_sonnet(runner_id: str, body: RunnerSonnetRequest, current_user = Depends(get_member_user)):
    """The person connects, starts, stops or forgets home Sonnet on a runner of theirs. Connecting only asks: the runner shows a window on that computer, and nothing starts unless they say yes there."""
    username = await sonnet_gate.person(current_user)
    try:
        made = await asyncio.to_thread(runner_jobs.request_sonnet, _runner_db_or_503(), username, runner_id, body.action)
    except runner_jobs.RunnerError as problem:
        raise _runner_http_error(problem)
    if made is None:
        raise HTTPException(status_code=404, detail="No runner of yours has that id.")
    return made


@app.post("/api/runner/sonnet-key")
async def runner_sonnet_key(body: Dict[str, Any], key = Depends(get_runner_key)):
    """The runner fetches home Sonnet's key, after the person said yes on their computer (only against their open request to connect it)."""
    if not await asyncio.to_thread(sonnet_gate.allowed, key["username"]):
        raise HTTPException(status_code=403, detail=sonnet_access.NOT_AVAILABLE)
    try:
        return {"key": await asyncio.to_thread(sonnet_access.key_for_runner, _runner_db_or_503(), key, (body or {}).get("request_id"))}
    except runner_jobs.RunnerError as problem:
        raise _runner_http_error(problem)


@app.delete("/api/runner/keys/{key_id}")
async def remove_runner(key_id: str, current_user = Depends(get_member_user)):
    username = _runner_person(current_user)
    if not await asyncio.to_thread(runner_jobs.revoke_key, _runner_db_or_503(), username, key_id):
        raise HTTPException(status_code=404, detail="No runner of yours has that id.")
    return {"status": "removed"}


@app.get("/api/runner/jobs/{job_id}")
async def get_runner_job(job_id: str, current_user = Depends(get_current_user)):
    username = _runner_person(current_user)
    job = await asyncio.to_thread(runner_jobs.get_job, _runner_db_or_503(), username, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="No such check.")
    return job


@app.get("/api/runner/jobs")
async def list_runner_jobs(runner_id: str = Query(...), project_id: str = Query(...), current_user = Depends(get_current_user)):
    """The command jobs on one of the person's runners for one project: newest first, the last 20, the last 7 days. Output tails are left out; fetch one job for its output."""
    username = _runner_person(current_user)
    return {"jobs": await asyncio.to_thread(runner_jobs.list_command_jobs, _runner_db_or_503(), username, runner_id, project_id)}


@app.post("/api/runner/jobs")
async def create_runner_command(body: RunnerCommandRequest, current_user = Depends(get_member_user)):
    """The person types a command line in the Terminal card. It becomes the same job Sonic's commands do (backend/utils/runner_jobs.py): read and classified with the runner's own rules, a refused line
    never becomes a job, and one that changes things still needs the stronger confirmation and the runner's own window. Only the person's own runner and project."""
    username = _runner_person(current_user)
    try:
        job, _reused = await asyncio.to_thread(runner_jobs.create_or_reuse_command_job, _runner_db_or_503(), username, body.runner_id, body.line, body.project_id)
    except runner_jobs.RunnerError as problem:
        raise _runner_http_error(problem)
    return job


@app.post("/api/runner/changes")
async def read_branch_changes(body: RunnerChangesRequest, current_user = Depends(get_member_user)):
    """The Changes panel: queues a read of what the project's branch changed on the person's own computer (backend/utils/branch_changes.py). The page sends no command, and polls the job."""
    username = _runner_person(current_user)
    try:
        return await asyncio.to_thread(branch_changes.start, _runner_db_or_503(), username, body.runner_id, body.project_id, body.base, body.path, body.new)
    except runner_jobs.RunnerError as problem:
        raise _runner_http_error(problem)


@app.post("/api/runner/jobs/{job_id}/approve")
async def approve_runner_job(job_id: str, body: Optional[RunnerApproveRequest] = None, current_user = Depends(get_member_user)):
    """The person presses Run on the card. Only their own job, only while it waits and has not expired. A command that changes things needs `confirmed` as well."""
    username = _runner_person(current_user)
    try:
        job = await asyncio.to_thread(runner_jobs.approve_job, _runner_db_or_503(), username, job_id, None, bool(body and body.confirmed))
    except runner_jobs.RunnerError as problem:
        raise _runner_http_error(problem)
    if job is None:
        raise HTTPException(status_code=409, detail="That check can no longer be run (it was answered, cancelled, or expired).")
    return job


@app.post("/api/runner/jobs/{job_id}/cancel")
async def cancel_runner_job(job_id: str, current_user = Depends(get_member_user)):
    username = _runner_person(current_user)
    job = await asyncio.to_thread(runner_jobs.cancel_job, _runner_db_or_503(), username, job_id)
    if job is None:
        raise HTTPException(status_code=409, detail="That check is already finished or does not exist.")
    return job


@app.get("/api/runner/jobs/{job_id}/screenshot")
async def get_runner_job_screenshot(job_id: str, current_user = Depends(get_current_user)):
    """The picture a look made, for the person whose job it is (backend/utils/runner_jobs.py get_screenshot). A JPEG the server checked, sent as an image and never cached."""
    username = _runner_person(current_user)
    data = await asyncio.to_thread(runner_jobs.get_screenshot, _runner_db_or_503(), username, job_id)
    if data is None:
        raise HTTPException(status_code=404, detail="No picture for that look.")
    return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@app.get("/api/runner/background")
async def get_runner_background(current_user = Depends(get_member_user)):
    """What is running on the person's computers because Sonic or they started it (preview servers, running checks and commands), for the side panel's Background tasks card. Stopping goes through
    stop-server and the job's cancel, as before."""
    username = _runner_person(current_user)
    return await asyncio.to_thread(runner_jobs.background_tasks, _runner_db_or_503(), username)


@app.post("/api/runner/runners/{runner_id}/stop-server")
async def stop_runner_server(runner_id: str, body: RunnerStopServerRequest = Body(...), current_user = Depends(get_member_user)):
    """The person presses Stop on a running preview session: the runner stops the project's server and everything it started. No card is needed to end something the person started."""
    username = _runner_person(current_user)
    try:
        return await asyncio.to_thread(runner_jobs.stop_server_job, _runner_db_or_503(), username, runner_id, body.project_id, None, body.server)
    except runner_jobs.RunnerError as problem:
        raise _runner_http_error(problem)


@app.get("/api/memory")
async def list_memory(current_user = Depends(get_current_user)):
    username = current_user.get("sub")
    facts = await asyncio.to_thread(load_user_facts, username)
    now = datetime.now(timezone.utc)
    by_id = {f.id: f for f in facts}
    # Names that are written two ways inside a cluster of linked notes ("Ashlyn" / "Ashlynn"), so the page can show which spelling Sonic uses and let the person say they are different people.
    groups = name_aliases.variant_groups(facts, await asyncio.to_thread(name_aliases.denied_for, username)) if len(facts) > 1 else []
    variants = {}
    for group in groups:
        for fact_id in group["fact_ids"]:
            variants.setdefault(fact_id, []).append({"names": group["names"], "shown_as": group["shown_as"]})
    # fact_for_state leaves out the embedding (about 15 KB a fact, never shown on the page); `related_facts` is what each note is linked with.
    return [
        {**fact_for_state(f), "effective_confidence": effective_confidence(f, now), "related_facts": linked_fact_summaries(f, by_id), "name_variants": variants.get(f.id, [])}
        for f in facts
    ]


class NameAliasChoice(BaseModel):
    a: str
    b: str
    different: bool = True        # False takes the pair back off the "different people" list


@app.post("/api/memory/name-aliases")
async def set_name_alias_choice(payload: NameAliasChoice, current_user = Depends(get_current_user)):
    """The person says two spellings are different people ("Mark" and "Marc"), or takes that back: Sonic never treats them as one again (backend/utils/name_aliases.py)."""
    username = current_user.get("sub")
    if is_guest_username(username):
        raise HTTPException(status_code=403, detail="Sign in to change this.")
    if not name_aliases.is_variant(payload.a, payload.b):
        raise HTTPException(status_code=400, detail="Those two aren't spelled alike, so Sonic doesn't treat them as one person.")
    db = get_db()
    if db is None:
        raise HTTPException(status_code=503, detail="Not available right now.")
    await asyncio.to_thread(name_aliases.set_different, db, username, payload.a, payload.b, payload.different)
    return {"status": "saved"}


class DocxRender(BaseModel):
    document: Dict[str, Any]


@app.post("/api/local-edits/render-docx")
async def render_local_docx(payload: DocxRender, current_user = Depends(get_current_user)):
    """The real .docx for a document Sonic proposed, rendered only when the person presses Apply; the browser then writes it into their folder."""
    username = current_user.get("sub")
    if is_guest_username(username):
        raise HTTPException(status_code=403, detail="Sign in to create documents in your folder.")
    clean, problems = validate_document(payload.document)
    if clean is None:
        raise HTTPException(status_code=400, detail="; ".join(problems))
    data = await asyncio.to_thread(render_docx, clean)
    return Response(content=data, media_type=DOCX_MIME)


class DocxEditRequest(BaseModel):
    docx_base64: str
    word_edits: List[Dict[str, Any]]


@app.post("/api/local-edits/edit-docx")
async def edit_local_docx(payload: DocxEditRequest, current_user = Depends(get_current_user)):
    """An edited COPY of a Word document, from the document's current bytes (sent by the browser when the person presses Apply) and the edits Sonic proposed.
    The original is never written; every part but the named paragraphs is checked to be unchanged before anything is returned (backend/utils/docx_edit.py)."""
    username = current_user.get("sub")
    if is_guest_username(username):
        raise HTTPException(status_code=403, detail="Sign in to edit documents in your folder.")
    try:
        original = base64.b64decode(payload.docx_base64, validate=True)
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="That document could not be read.")
    try:
        data = await asyncio.to_thread(apply_docx_edits, original, payload.word_edits)
    except DocxEditError as err:
        raise HTTPException(status_code=400, detail=str(err))
    return Response(content=data, media_type=DOCX_MIME)


class SonicMemorySave(BaseModel):
    text: str
    base_rev: int               # the revision it was written from: a save made from an older one is refused
    source: str = "editor"      # "card" (Apply on Sonic's diff) | "undo" | "editor" (their own edit in the folder panel): only chooses which counter is counted
    file: str = ""              # "" saves memory.md; a name saves that notes file (`.sonic/notes/<name>`): text "" removes it, base_rev 0 makes it


class MemoryEdit(BaseModel):
    fact: Optional[str] = None          # left out to change only the category or the domain
    category: Optional[str] = None
    domain: Optional[str] = None        # "work" | "own" | "personal" | "general": which part of their life the note belongs to (locked once they set it)


@app.put("/api/memory/{fact_id}")
async def edit_memory_fact(fact_id: str, payload: MemoryEdit, current_user = Depends(get_member_user)):
    """The person rewrites a saved note, or re-files it under another part of their life; returns it as the list shows it (with its fresh links)."""
    username = current_user.get("sub")
    if payload.fact is None and payload.category is None and payload.domain is None:
        raise HTTPException(status_code=400, detail="Nothing to change.")
    try:
        edited = await asyncio.to_thread(
            lambda: edit_user_fact(username, fact_id, payload.fact, payload.category, services.get("user_memory_vector_store"), domain=payload.domain)
        )
    except FactEditError as err:
        raise HTTPException(status_code=400, detail=str(err))
    if edited is None:
        raise HTTPException(status_code=404, detail="Memory fact not found")
    by_id = {f.id: f for f in await asyncio.to_thread(load_user_facts, username)}
    return {**fact_for_state(edited), "effective_confidence": effective_confidence(edited, datetime.now(timezone.utc)), "related_facts": linked_fact_summaries(edited, by_id)}


@app.delete("/api/memory/{fact_id}/links/{other_id}")
async def delete_memory_link(fact_id: str, other_id: str, current_user = Depends(get_member_user)):
    """The person says two notes do not belong together: the link is removed both ways."""
    username = current_user.get("sub")
    removed = await asyncio.to_thread(unlink_user_facts, username, fact_id, other_id)
    if not removed:
        raise HTTPException(status_code=404, detail="That link was not found")
    return {"status": "unlinked", "id": fact_id, "other_id": other_id}


@app.delete("/api/memory/{fact_id}")
async def delete_memory_fact(fact_id: str, current_user = Depends(get_member_user)):
    username = current_user.get("sub")
    deleted = await asyncio.to_thread(delete_user_fact, username, fact_id)          # blocking database calls: off the event loop, like the neighbouring memory endpoints
    if not deleted:
        raise HTTPException(status_code=404, detail="Memory fact not found")
    return {"status": "deleted", "id": fact_id}


@app.get("/api/memory/stored")
async def memory_stored(current_user = Depends(get_current_user)):
    """What Sonic keeps besides the facts listed above: how many notes from past conversations, and how many archived copies."""
    return await asyncio.to_thread(memory_erase.stored_counts, get_db(), current_user.get("sub"))


@app.get("/api/memory/notes")
async def list_memory_notes(search: str = "", offset: int = 0, current_user = Depends(get_current_user)):
    """The notes from past conversations, newest first, a page at a time (backend/utils/memory_notes.py)."""
    return await asyncio.to_thread(memory_notes.list_notes, get_db(), current_user.get("sub"), search, offset)


@app.delete("/api/memory/notes/{note_id}")
async def delete_memory_note(note_id: str, current_user = Depends(get_member_user)):
    if not await asyncio.to_thread(memory_notes.delete_note, get_db(), current_user.get("sub"), note_id):
        raise HTTPException(status_code=404, detail="Note not found")
    return {"status": "deleted", "id": note_id}


@app.get("/api/memory/wonders")
async def list_wonders(current_user = Depends(get_current_user)):
    """What Sonic is wondering about them (backend/utils/wonder_list.py), and whether it is still adding to it (their "Questions about you" setting)."""
    username = current_user.get("sub")
    if is_guest_username(username) or not life_picture.enabled() or get_db() is None:
        return {"on": False, "asking": False, "open": [], "done": []}
    profile = (await asyncio.to_thread(get_user_settings_bundle, username)).get("profile") or profile_utils.stored_profile({})
    listed = await asyncio.to_thread(life_picture.wonder_view, get_db(), username)
    return {"on": True, "asking": clarify_utils.level_of(profile) != clarify_utils.LESS, **listed}


@app.delete("/api/memory/wonders/{wonder_id}")
async def drop_wonder(wonder_id: str, current_user = Depends(get_member_user)):
    """"Don't ask me this"."""
    if not await asyncio.to_thread(life_picture.wonder_drop, get_db(), current_user.get("sub"), wonder_id):
        raise HTTPException(status_code=404, detail="Question not found")
    await asyncio.to_thread(record_turn_counts, {"wonder_dropped": 1})
    return {"status": "dropped", "id": wonder_id}


@app.delete("/api/memory")
async def clear_memory(current_user = Depends(get_member_user)):
    username = current_user.get("sub")
    result = await asyncio.to_thread(memory_erase.erase_user_memory, get_db(), username)
    await asyncio.to_thread(open_loops_utils.forget_all_loops, username)
    await asyncio.to_thread(user_tasks_utils.forget_all, username)
    await asyncio.to_thread(write_ups_utils.forget_all, username)
    await asyncio.to_thread(user_activity.forget_all, username)
    await asyncio.to_thread(name_aliases.forget_all, username)
    await asyncio.to_thread(offer_response.forget_all, username)
    await asyncio.to_thread(meetings_utils.forget_all, username)
    await asyncio.to_thread(progress_notes_utils.forget_all, username)
    await asyncio.to_thread(headsups_utils.forget_all, username)
    await asyncio.to_thread(clarify_utils.forget_all, username)
    await asyncio.to_thread(life_picture.forget_all, username)
    await asyncio.to_thread(working_state_utils.clear_all, get_db(), username)
    await asyncio.to_thread(conversation_summary_utils.clear_all, get_db(), username)
    await asyncio.to_thread(read_log_utils.clear_all, get_db(), username)
    await asyncio.to_thread(code_plan_utils.clear_all, get_db(), username)
    if result["failed"]:
        # Never report a partial wipe as success: the page says it permanently deletes everything.
        raise HTTPException(status_code=500, detail="Some of your memory could not be deleted. Please try again.")
    return {"status": "cleared", "deleted": result["deleted"], "facts": result["facts"]}


@app.get("/api/open-loops")
async def list_open_loops(current_user = Depends(get_current_user)):
    """Things the user said are coming up, which Sonic may ask about once afterwards."""
    return await asyncio.to_thread(follow_ups.upcoming_for_page, current_user.get("sub"))


@app.patch("/api/open-loops/{loop_id}")
async def edit_open_loop(loop_id: str, payload: dict = Body(...), current_user = Depends(get_current_user)):
    """The person corrects something coming up: its day, time, who it is with, where, whether it was cancelled (or restored), or that it is right. What they write is marked "you wrote
    this", a cleared detail goes back to not known, and Sonic uses the correction from the next message on (backend/utils/open_loops.py edit_event)."""
    username = current_user.get("sub")
    if is_guest_username(username):
        raise HTTPException(status_code=403, detail="Upcoming items are for signed-in accounts.")
    changes = {key: payload[key] for key in ("time", "with", "where", "due_date", "status", "confirm") if key in payload}
    if not changes:
        raise HTTPException(status_code=400, detail="Nothing to change.")
    today = datetime.fromisoformat(local_today(await asyncio.to_thread(get_user_timezone, username))).date()
    try:
        edited = await asyncio.to_thread(open_loops_utils.edit_for_page, username, loop_id, changes, today)
    except open_loops_utils.EventEditError as err:
        raise HTTPException(status_code=400, detail=str(err))
    if edited is None:
        raise HTTPException(status_code=404, detail="That upcoming item was not found")
    return edited


@app.delete("/api/open-loops/{loop_id}")
async def delete_open_loop(loop_id: str, current_user = Depends(get_member_user)):
    deleted = await asyncio.to_thread(open_loops_utils.forget_loop, current_user.get("sub"), loop_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="That upcoming item was not found")
    return {"status": "deleted", "id": loop_id}


def _tasks_db_or_503():
    db = get_db()
    if db is None:
        raise HTTPException(status_code=503, detail="Tasks are not available right now.")
    return db


def _tasks_user(current_user) -> str:
    username = current_user.get("sub")
    if is_guest_username(username):
        raise HTTPException(status_code=403, detail="Tasks are for signed-in accounts, so the results have someone to belong to.")
    return username


@app.get("/api/tasks")
async def list_user_tasks(current_user = Depends(get_current_user)):
    """The research tasks this person set up for Sonic, and the limits they work within."""
    username = _tasks_user(current_user)
    db = _tasks_db_or_503()
    now = datetime.now(timezone.utc)
    docs = await asyncio.to_thread(user_tasks_utils.list_tasks, db, username)
    used = await asyncio.to_thread(user_tasks_utils.runs_in_last_day, db, username, now)
    return {
        "tasks": [user_tasks_utils.public_task(d) for d in docs],
        "limits": {"max_tasks": user_tasks_utils.MAX_TASKS_PER_USER, "runs_per_day": user_tasks_utils.MAX_RUNS_PER_USER_PER_DAY, "runs_today": used,
                   "sources": user_tasks_utils.available_sources(), "source_labels": user_tasks_utils.SOURCE_LABELS,
                   # Repository tasks run on the person's OWN GitHub token (backend/services/repo_tasks.py), so the page needs to know whether they have stored one.
                   "kinds": list(user_tasks_utils.KINDS), "kind_labels": user_tasks_utils.KIND_LABELS,
                   "github_connected": bool(await asyncio.to_thread(get_user_github_token, username))},
    }


@app.post("/api/tasks")
async def create_user_task(payload: dict = Body(...), current_user = Depends(get_member_user)):
    username = _tasks_user(current_user)
    db = _tasks_db_or_503()
    tz = await asyncio.to_thread(get_user_timezone, username)
    spec, issue = user_tasks_utils.validate_spec({**payload, "tz": tz}, tz)
    if issue:
        raise HTTPException(status_code=400, detail=issue)
    if spec["kind"] in user_tasks_utils.REPO_KINDS and not await asyncio.to_thread(get_user_github_token, username):
        # A repository task reads only what its owner's own key can read, so there has to be one (Integrations). The server's shared token is never used for it.
        raise HTTPException(status_code=400, detail="Add your own GitHub token under Integrations first. These tasks read the repository with your key, so they can only see what you can.")
    task, issue = await asyncio.to_thread(user_tasks_utils.create_task, db, username, spec)
    if issue:
        raise HTTPException(status_code=400, detail=issue)
    return user_tasks_utils.public_task(task)


@app.patch("/api/tasks/{task_id}")
async def update_user_task(task_id: str, payload: dict = Body(...), current_user = Depends(get_member_user)):
    username = _tasks_user(current_user)
    task, issue = await asyncio.to_thread(user_tasks_utils.update_task, _tasks_db_or_503(), username, task_id, payload)
    if issue:
        raise HTTPException(status_code=404 if "isn't there" in issue else 400, detail=issue)
    return user_tasks_utils.public_task(task)


@app.delete("/api/tasks/{task_id}")
async def delete_user_task(task_id: str, current_user = Depends(get_member_user)):
    username = _tasks_user(current_user)
    if not await asyncio.to_thread(user_tasks_utils.delete_task, _tasks_db_or_503(), username, task_id):
        raise HTTPException(status_code=404, detail="That task isn't there.")
    return {"status": "deleted", "id": task_id}


@app.get("/api/tasks/{task_id}/runs")
async def list_user_task_runs(task_id: str, current_user = Depends(get_current_user)):
    """What a task has found, newest first. Opening them is what clears the "new" mark."""
    username = _tasks_user(current_user)
    db = _tasks_db_or_503()
    if await asyncio.to_thread(user_tasks_utils.get_task, db, username, task_id) is None:
        raise HTTPException(status_code=404, detail="That task isn't there.")
    runs = await asyncio.to_thread(user_tasks_utils.runs_for_task, db, username, task_id)
    return {"runs": [user_tasks_utils.public_run(r) for r in runs]}


@app.post("/api/tasks/{task_id}/seen")
async def mark_user_task_seen(task_id: str, current_user = Depends(get_member_user)):
    username = _tasks_user(current_user)
    await asyncio.to_thread(user_tasks_utils.mark_seen, _tasks_db_or_503(), username, task_id)
    return {"status": "ok"}


@app.post("/api/tasks/{task_id}/run")
async def run_user_task_now(task_id: str, current_user = Depends(get_member_user)):
    """Runs one task now, in the background (it counts toward the day's runs). The page checks back for the result."""
    username = _tasks_user(current_user)
    db = _tasks_db_or_503()
    now = datetime.now(timezone.utc)
    if await asyncio.to_thread(user_tasks_utils.runs_in_last_day, db, username, now) >= user_tasks_utils.MAX_RUNS_PER_USER_PER_DAY:
        raise HTTPException(status_code=429, detail=f"You've used your {user_tasks_utils.MAX_RUNS_PER_USER_PER_DAY} task runs for today. Scheduled runs pick up again tomorrow.")
    state = await asyncio.to_thread(budget_guard.current_state, None, None, username)
    if not budget_guard.allows("user_tasks", state):
        raise HTTPException(status_code=503, detail="Sonic is in low-power mode right now, so tasks are paused for a while.")
    task = await asyncio.to_thread(user_tasks_utils.claim_task, db, username, task_id, now)
    if task is None:
        raise HTTPException(status_code=409, detail="That task is missing or already running.")
    from backend.models.models import lite_llm as task_llm

    async def _run():
        try:
            await user_task_scheduler.run_one(db, task, task_llm.ainvoke, "manual")
        except Exception:
            logger.warning("[tasks] a manual run failed.", exc_info=True)
            await asyncio.to_thread(user_tasks_utils.reschedule, db, task, datetime.now(timezone.utc))

    spawn_background_task(_run())
    return {"status": "started"}


def _meetings_db_or_503():
    db = get_db()
    if db is None:
        raise HTTPException(status_code=503, detail="Meetings are not available right now.")
    return db


def _meetings_user(current_user) -> str:
    username = current_user.get("sub")
    if is_guest_username(username):
        raise HTTPException(status_code=403, detail="Meetings are for signed-in accounts, so the notes have someone to belong to.")
    return username


@app.get("/api/meetings")
async def list_user_meetings(current_user = Depends(get_current_user)):
    """The meetings this person has with Sonic (backend/utils/meetings.py)."""
    username = _meetings_user(current_user)
    db = _meetings_db_or_503()
    tz = await asyncio.to_thread(get_user_timezone, username)
    docs = await asyncio.to_thread(lambda: meetings_utils.decorate(db, username, meetings_utils.list_meetings(db, username), tz))
    return {"meetings": [meetings_utils.public_meeting(d) for d in docs], "limits": {"max_meetings": meetings_utils.MAX_MEETINGS}}


@app.get("/api/meetings/state")
async def meetings_state(session_id: str = Query(""), current_user = Depends(get_current_user)):
    """For the chat header: the person's meetings and the one running in this conversation (if any). Nothing here reads the calendar: a meeting can be started any time."""
    username = _meetings_user(current_user)
    db = _meetings_db_or_503()
    tz = await asyncio.to_thread(get_user_timezone, username)
    docs = await asyncio.to_thread(lambda: meetings_utils.decorate(db, username, meetings_utils.list_meetings(db, username), tz))
    if not docs:
        return {"meetings": [], "active": None}
    run = await asyncio.to_thread(meetings_utils.active_run, db, username, session_id) if session_id else None
    active = None
    if run:
        meeting = next((d for d in docs if d["id"] == run["meeting_id"]), None)
        active = {"run_id": run["id"], "meeting_id": run["meeting_id"], "name": meeting.get("name", "")} if meeting else None
    return {"meetings": [{"id": d["id"], "name": d["name"], "due_today": d["due_today"], "schedule": d["schedule"]} for d in docs], "active": active}


@app.post("/api/meetings")
async def create_user_meeting(payload: dict = Body(...), current_user = Depends(get_member_user)):
    username = _meetings_user(current_user)
    spec, issue = meetings_utils.validate_meeting({**payload, "tz": await asyncio.to_thread(get_user_timezone, username)})
    if issue:
        raise HTTPException(status_code=400, detail=issue)
    meeting, issue = await asyncio.to_thread(meetings_utils.create_meeting, _meetings_db_or_503(), username, spec)
    if issue:
        raise HTTPException(status_code=400, detail=issue)
    return meetings_utils.public_meeting(meeting)


@app.patch("/api/meetings/notes/{note_id}")
async def update_user_meeting_note(note_id: str, payload: dict = Body(...), current_user = Depends(get_member_user)):
    username = _meetings_user(current_user)
    note = await asyncio.to_thread(meetings_utils.update_note, _meetings_db_or_503(), username, note_id, payload)
    if note is None:
        raise HTTPException(status_code=404, detail="That note isn't there.")
    return meetings_utils.public_note(note)


@app.delete("/api/meetings/notes/{note_id}")
async def delete_user_meeting_note(note_id: str, current_user = Depends(get_member_user)):
    username = _meetings_user(current_user)
    if not await asyncio.to_thread(meetings_utils.delete_note, _meetings_db_or_503(), username, note_id):
        raise HTTPException(status_code=404, detail="That note isn't there.")
    return {"status": "deleted", "id": note_id}


@app.patch("/api/meetings/{meeting_id}")
async def update_user_meeting(meeting_id: str, payload: dict = Body(...), current_user = Depends(get_member_user)):
    username = _meetings_user(current_user)
    meeting, issue = await asyncio.to_thread(meetings_utils.update_meeting, _meetings_db_or_503(), username, meeting_id, payload)
    if issue:
        raise HTTPException(status_code=404 if "isn't there" in issue else 400, detail=issue)
    return meetings_utils.public_meeting(meeting)


@app.delete("/api/meetings/{meeting_id}")
async def delete_user_meeting(meeting_id: str, current_user = Depends(get_member_user)):
    username = _meetings_user(current_user)
    if not await asyncio.to_thread(meetings_utils.delete_meeting, _meetings_db_or_503(), username, meeting_id):
        raise HTTPException(status_code=404, detail="That meeting isn't there.")
    return {"status": "deleted", "id": meeting_id}


@app.get("/api/meetings/{meeting_id}/notes")
async def list_user_meeting_notes(meeting_id: str, current_user = Depends(get_current_user)):
    username = _meetings_user(current_user)
    db = _meetings_db_or_503()
    if await asyncio.to_thread(meetings_utils.get_meeting, db, username, meeting_id) is None:
        raise HTTPException(status_code=404, detail="That meeting isn't there.")
    notes = await asyncio.to_thread(meetings_utils.notes_for_meeting, db, username, meeting_id)
    return {"notes": [meetings_utils.public_note(n) for n in notes]}


@app.get("/api/meetings/{meeting_id}/progress-notes")
async def list_progress_notes(meeting_id: str, current_user = Depends(get_current_user)):
    """What this person logged to one meeting (backend/utils/progress_notes.py), newest first."""
    username = _meetings_user(current_user)
    db = _meetings_db_or_503()
    if await asyncio.to_thread(meetings_utils.get_meeting, db, username, meeting_id) is None:
        raise HTTPException(status_code=404, detail="That meeting isn't there.")
    docs = await asyncio.to_thread(progress_notes_utils.list_notes, db, username, progress_notes_utils.LIST_LIMIT, meeting_id)
    return {"notes": [progress_notes_utils.public_note(d) for d in docs],
            "limits": {"max_text": progress_notes_utils.MAX_TEXT_CHARS, "max_per_day": progress_notes_utils.MAX_PER_DAY}}


@app.post("/api/meetings/{meeting_id}/progress-notes")
async def add_progress_note(meeting_id: str, payload: dict = Body(...), current_user = Depends(get_member_user)):
    username = _meetings_user(current_user)
    db = _meetings_db_or_503()
    if await asyncio.to_thread(meetings_utils.get_meeting, db, username, meeting_id) is None:
        raise HTTPException(status_code=404, detail="That meeting isn't there.")
    tz = await asyncio.to_thread(get_user_timezone, username)
    note, issue = await asyncio.to_thread(
        lambda: progress_notes_utils.add_note(db, username, payload.get("text"), str(payload.get("label") or "note"), "page", tz, meeting_id=meeting_id))
    if issue:
        raise HTTPException(status_code=400, detail=issue)
    return progress_notes_utils.public_note(note)


@app.patch("/api/progress-notes/{note_id}")
async def update_progress_note(note_id: str, payload: dict = Body(...), current_user = Depends(get_member_user)):
    username = _meetings_user(current_user)
    note = await asyncio.to_thread(progress_notes_utils.update_note, _meetings_db_or_503(), username, note_id, payload)
    if note is None:
        raise HTTPException(status_code=404, detail="That note was not found, or the change was not valid.")
    return progress_notes_utils.public_note(note)


@app.delete("/api/progress-notes/{note_id}")
async def delete_progress_note(note_id: str, current_user = Depends(get_member_user)):
    username = _meetings_user(current_user)
    if not await asyncio.to_thread(progress_notes_utils.delete_note, _meetings_db_or_503(), username, note_id):
        raise HTTPException(status_code=404, detail="That note was not found.")
    return {"status": "deleted"}


# ---- Sonic's curiosity.md, the questions it noted to come back to, shown in the .sonic folder (docs/curiosity-file.md, backend/utils/curiosity_file.py). The person edits and deletes lines, and says which may be raised with the others. ------

@app.get("/api/curiosity")
async def curiosity_page(current_user = Depends(get_member_user)):
    username = current_user.get("sub")
    if is_guest_username(username) or not await asyncio.to_thread(sonnet_gate.allowed, username):
        return {"available": False}
    return {"available": True, **await asyncio.to_thread(curiosity_file.listing, sonnet_gate.db_or_503(), username)}


@app.post("/api/curiosity/share-chats")
async def curiosity_share_chats(body: Dict[str, Any] = Body(...), current_user = Depends(get_member_user)):
    """The one setting: whether lines from their own chats may be raised with Muse and home Sonnet: {"on": true}."""
    username = await sonnet_gate.person(current_user)
    on = body.get("on")
    if not isinstance(on, bool):
        raise HTTPException(status_code=400, detail="Say whether it is on: true or false.")
    await asyncio.to_thread(curiosity_file.set_share_chat, sonnet_gate.db_or_503(), username, on)
    await asyncio.to_thread(record_turn_counts, {"curiosity_file_chats_on" if on else "curiosity_file_chats_off": 1})
    return await asyncio.to_thread(curiosity_file.listing, sonnet_gate.db_or_503(), username)


@app.patch("/api/curiosity/{number}")
async def curiosity_change(number: int, body: Dict[str, Any] = Body(...), current_user = Depends(get_member_user)):
    """Rewrites a line ({"text": ...}), or says whether it may be raised with the others ({"share": true})."""
    username = await sonnet_gate.person(current_user)
    text, share = body.get("text"), body.get("share")
    if (text is None) == (share is None):
        raise HTTPException(status_code=400, detail="Send the new words, or whether it may be shared: one of the two.")
    if text is not None and not (isinstance(text, str) and curiosity_file.clean(text)):
        raise HTTPException(status_code=400, detail="A line needs some words. To remove it, delete it.")
    if share is not None and not isinstance(share, bool):
        raise HTTPException(status_code=400, detail="Say whether it may be shared: true or false.")
    if not await asyncio.to_thread(curiosity_file.change, sonnet_gate.db_or_503(), username, number, text, share):
        raise HTTPException(status_code=404, detail="There is no such line.")
    await asyncio.to_thread(record_turn_counts, {"curiosity_file_edited" if share is None else "curiosity_file_opened" if share else "curiosity_file_held": 1})
    return await asyncio.to_thread(curiosity_file.listing, sonnet_gate.db_or_503(), username)


@app.delete("/api/curiosity/{number}")
async def curiosity_delete(number: int, current_user = Depends(get_member_user)):
    username = await sonnet_gate.person(current_user)
    if not await asyncio.to_thread(curiosity_file.remove, sonnet_gate.db_or_503(), username, number):
        raise HTTPException(status_code=404, detail="There is no such line.")
    await asyncio.to_thread(record_turn_counts, {"curiosity_file_deleted": 1})
    return await asyncio.to_thread(curiosity_file.listing, sonnet_gate.db_or_503(), username)


@app.get("/api/sonic-folder")
async def get_sonic_folder(current_user = Depends(get_member_user)):
    """Sonic's own folder for this person (backend/utils/sonic_folder.py): their memory.md, and the scratch files of their conversations."""
    db = get_db()
    if db is None:
        raise HTTPException(status_code=503, detail="Your .sonic folder is not available right now.")
    return await asyncio.to_thread(sonic_folder_utils.page_listing, db, current_user.get("sub"))


@app.put("/api/sonic-folder/memory")
async def save_sonic_memory(payload: SonicMemorySave, current_user = Depends(get_member_user)):
    """Saves their memory.md (or, with `file`, one of their notes files): a change of Sonic's they applied or undid, or their own edit. 409 when the file has changed since the revision this was written from."""
    db = get_db()
    if db is None:
        raise HTTPException(status_code=503, detail="Your .sonic folder is not available right now.")
    try:
        if payload.file.strip():
            saved = await asyncio.to_thread(sonic_folder_utils.write_topic, db, current_user.get("sub"), payload.file, payload.text, payload.base_rev)
        else:
            saved = await asyncio.to_thread(sonic_folder_utils.write_memory, db, current_user.get("sub"), payload.text, payload.base_rev)
    except sonic_folder_utils.MemoryChanged as problem:
        await asyncio.to_thread(record_turn_counts, {"memory_save_stale": 1})
        raise HTTPException(status_code=409, detail=str(problem))
    except sonic_folder_utils.FolderError as problem:
        raise HTTPException(status_code=400, detail=str(problem))
    await asyncio.to_thread(record_turn_counts, {sonic_folder_utils.SAVE_COUNTERS.get(payload.source, "memory_edited_by_hand"): 1,
                                                 **({"notes_file_applied": 1} if payload.file.strip() and payload.source == "card" else {})})
    return saved


@app.post("/api/sonic-folder/proposals/{proposal_id}/decision")
async def report_sonic_memory_decision(proposal_id: str, payload: EditDecisionRequest, current_user = Depends(get_member_user)):
    """The memory.md card's Save or Decline, reported to the turn that is waiting on it. Saving is the PUT above; nothing is changed or counted here (a note is not a change to a project)."""
    return {"status": local_edit_decisions.decide(current_user.get("sub"), proposal_id, payload.outcome, payload.reason)}


@app.delete("/api/sonic-folder/{item_id}")
async def delete_sonic_folder_item(item_id: str, current_user = Depends(get_member_user)):
    db = get_db()
    if db is None:
        raise HTTPException(status_code=503, detail="Your notes are not available right now.")
    if not await asyncio.to_thread(sonic_folder_utils.delete_item, db, current_user.get("sub"), item_id):
        raise HTTPException(status_code=404, detail="That item was not found.")
    return {"status": "deleted"}


@app.post("/api/meetings/{meeting_id}/start")
async def start_user_meeting(meeting_id: str, payload: dict = Body(...), current_user = Depends(get_member_user)):
    """Starts office hours in a conversation: only ever from the person pressing the button."""
    username = _meetings_user(current_user)
    run, issue = await asyncio.to_thread(meetings_utils.start_run, _meetings_db_or_503(), username, meeting_id, str(payload.get("session_id") or ""))
    if issue:
        raise HTTPException(status_code=404 if "isn't there" in issue else 400, detail=issue)
    return {"run_id": run["id"], "meeting_id": meeting_id}


@app.post("/api/meetings/runs/{run_id}/end")
async def end_user_meeting(run_id: str, current_user = Depends(get_member_user)):
    """Ends the meeting and saves its notes (a small model call, skipped in low-power mode)."""
    username = _meetings_user(current_user)
    db = _meetings_db_or_503()
    run = await asyncio.to_thread(meetings_utils.get_run, db, username, run_id)
    if run is None or run.get("status") != meetings_utils.ACTIVE:
        raise HTTPException(status_code=404, detail="That meeting isn't running.")
    meeting = await asyncio.to_thread(meetings_utils.get_meeting, db, username, run["meeting_id"])
    await asyncio.to_thread(meetings_utils.end_run, db, username, run_id)
    note, reason = None, None
    if meeting is not None:
        state = await asyncio.to_thread(budget_guard.current_state, None, None, username)
        if not budget_guard.allows("meeting_notes", state):
            reason = "low_power"
        else:
            session_id = run.get("session_id") or ""
            messages = chat_sessions.get(f"{username}::{session_id}")
            if messages is None:
                messages = await asyncio.to_thread(load_session_messages, username, session_id)
            from backend.models.models import lite_llm as note_llm

            note = await asyncio.to_thread(meetings_utils.write_note, db, username, run, meeting, list(messages), note_llm.invoke)
            reason = None if note else "nothing_to_note"
    return {"status": "ended", "note": meetings_utils.public_note(note) if note else None, "reason": reason}


def _headsups_user(current_user) -> str:
    username = current_user.get("sub")
    if is_guest_username(username):
        raise HTTPException(status_code=403, detail="Calendar heads-ups are for signed-in accounts.")
    return username


@app.get("/api/calendar-headsups")
async def get_calendar_headsups(current_user = Depends(get_current_user)):
    """The person's three switches, and whether a calendar is connected (the feature needs one)."""
    username = _headsups_user(current_user)
    db = get_db()
    if db is None:
        raise HTTPException(status_code=503, detail="Calendar heads-ups are not available right now.")
    settings = await asyncio.to_thread(headsups_utils.get_settings, db, username)
    status = await asyncio.to_thread(get_calendar_connection_status, username)
    return {"settings": settings, "connected": bool(status.get("connected"))}


@app.put("/api/calendar-headsups")
async def put_calendar_headsups(payload: dict = Body(...), current_user = Depends(get_member_user)):
    username = _headsups_user(current_user)
    db = get_db()
    if db is None:
        raise HTTPException(status_code=503, detail="Calendar heads-ups are not available right now.")
    return {"settings": await asyncio.to_thread(headsups_utils.set_settings, db, username, payload)}


@app.get("/api/calendar-headsups/preview")
async def preview_calendar_headsups(current_user = Depends(get_current_user)):
    """What Sonic would mention from today's and tomorrow's calendar, shown to the person on their own settings page. Nothing is recorded."""
    username = _headsups_user(current_user)
    tz = await asyncio.to_thread(get_user_timezone, username)
    state = await asyncio.to_thread(budget_guard.current_state, None, None, username)
    items = await asyncio.to_thread(lambda: headsups_utils.preview(username, tz, allow_model=budget_guard.allows("calendar_headsups", state)))
    return {"items": items}


@app.get("/api/github-notices")
async def get_github_notices(current_user = Depends(get_current_user)):
    """The person's open notices from their repositories: failed check runs and new reviews."""
    return {"notices": await asyncio.to_thread(github_watch.listing, get_db(), current_user.get("sub"))}


@app.delete("/api/github-notices/{notice_id}")
async def dismiss_github_notice(notice_id: str, current_user = Depends(get_member_user)):
    return {"dismissed": await asyncio.to_thread(github_watch.dismiss, get_db(), current_user.get("sub"), notice_id)}


@app.post("/api/github-notices/{notice_id}/investigate")
async def investigate_github_notice(notice_id: str, current_user = Depends(get_member_user)):
    """The Investigate button on a notice about a pull request the person is watching: {"ok": true, "ask": the request to send} once per notice and within the daily limit, else {"ok": false, "reason": words}."""
    result = await asyncio.to_thread(github_watch.investigate, get_db(), current_user.get("sub"), notice_id)
    await asyncio.to_thread(record_turn_counts, {"github_investigate_started" if result["ok"] else "github_investigate_refused": 1})
    return result


@app.post("/api/pr-review/dismiss")
async def dismiss_pr_review_finding(payload: PrReviewDismissRequest, current_user = Depends(get_member_user)):
    """A finding dismissed (or, with undo, brought back) on a pull request review card: remembered for this person and repository, so a later review does not raise it again."""
    username = current_user.get("sub")
    if not pr_review_dismissals.valid(payload.repo, payload.finding_id):
        raise HTTPException(status_code=400, detail="That is not a finding of a review.")
    action = pr_review_dismissals.restore if payload.undo else pr_review_dismissals.dismiss
    done = await asyncio.to_thread(action, get_db(), username, payload.repo, payload.finding_id)
    if done:
        await asyncio.to_thread(record_turn_counts, {"pr_review_dismiss_undone" if payload.undo else "pr_review_dismissed": 1})
    return {"ok": bool(done)}


@app.get("/api/github-watches")
async def get_github_watches(current_user = Depends(get_current_user)):
    """The pull requests the person asked Sonic to watch, each with the id its Stop button uses."""
    return {"watches": await asyncio.to_thread(pr_watches.listing, get_db(), current_user.get("sub"), datetime.now(timezone.utc))}


@app.delete("/api/github-watches/{watch_id}")
async def stop_github_watch(watch_id: str, current_user = Depends(get_member_user)):
    return {"stopped": await asyncio.to_thread(pr_watches.remove, get_db(), current_user.get("sub"), watch_id)}


@app.get("/api/local-workspace")
async def get_local_workspace(current_user = Depends(get_current_user)):
    return await asyncio.to_thread(local_workspace_status, current_user.get("sub"))


@app.post("/api/local-workspace/sync")
async def sync_local_workspace(payload: LocalWorkspaceSync, current_user = Depends(get_current_user)):
    username = current_user.get("sub")
    if is_guest_username(username):
        raise HTTPException(status_code=403, detail="Connecting a local folder requires signing in.")
    try:
        return await asyncio.to_thread(
            apply_local_workspace_sync,
            username,
            payload.name,
            [f.dict() for f in payload.files],
            payload.deleted,
            payload.reset,
            payload.upload_id,
            payload.commit,
        )
    except LocalWorkspaceStaleUpload:
        # Another tab started a newer upload, or this one sat unfinished too long: the browser starts a fresh one.
        raise HTTPException(status_code=409, detail="That folder upload was replaced by a newer one. Syncing again.")
    except Exception:
        logger.exception("[local_workspace] local folder sync failed")
        raise


@app.get("/api/local-workspace/files")
async def list_local_workspace_files(current_user = Depends(get_member_user)):
    """The paths in a folder a RUNNER sent (the file pane reads it back here when the browser has no folder of its own). 404 when the folder is not a runner's: a browser's folder is read from the person's disk."""
    paths = await asyncio.to_thread(runner_folder_paths, current_user.get("sub"))
    if paths is None:
        raise HTTPException(status_code=404, detail="No folder from a runner is connected.")
    return {"files": paths}


@app.get("/api/local-workspace/file")
async def read_local_workspace_file(path: str, current_user = Depends(get_member_user)):
    """One text file of a runner's folder, for the file pane. 404 for anything the folder's own index does not hold."""
    found = await asyncio.to_thread(read_runner_text, current_user.get("sub"), path)
    if found is None:
        raise HTTPException(status_code=404, detail="That file is not in the connected folder.")
    return found


@app.delete("/api/local-workspace")
async def disconnect_local_workspace(current_user = Depends(get_member_user)):
    await asyncio.to_thread(clear_local_workspace, current_user.get("sub"))
    return {"status": "disconnected"}


@app.get("/api/memory/compaction-meter")
async def memory_compaction_meter(current_user = Depends(get_current_user)):
    """How many of this person's memory notes are waiting to be folded together, and the number at which they are (the session column's compaction meter). A count and a limit only."""
    return await asyncio.to_thread(compaction_meter.view, get_db(), current_user.get("sub"))


@app.post("/api/memory/compact")
async def compact_memory(current_user = Depends(get_member_user)):
    username = current_user.get("sub")
    result = await compact_user_memory(get_db(), services.get("user_memory_vector_store"), username)
    return result


@app.post("/api/memory/compact-meta")
async def compact_meta_memory_endpoint(current_user = Depends(get_member_user)):
    username = current_user.get("sub")
    result = await compact_meta_memory(get_db(), services.get("user_memory_vector_store"), username)
    return result


@app.get("/api/settings/rag-mode")
async def get_rag_mode_setting(current_user = Depends(get_current_user)):
    username = current_user.get("sub")
    return {"rag_mode": get_user_rag_mode(username)}


@app.put("/api/settings/rag-mode")
async def update_rag_mode_setting(payload: RagModeUpdate, current_user = Depends(get_current_user)):
    username = current_user.get("sub")
    if payload.rag_mode not in VALID_RAG_MODES:
        raise HTTPException(status_code=400, detail="rag_mode must be 'strict' or 'open'")
    saved = set_user_rag_mode(username, payload.rag_mode)
    return {"rag_mode": saved}


@app.get("/api/settings/deep-thinking")
async def get_deep_thinking_setting(current_user = Depends(get_current_user)):
    username = current_user.get("sub")
    return {"deep_thinking": get_user_deep_thinking_mode(username)}


@app.put("/api/settings/deep-thinking")
async def update_deep_thinking_setting(payload: DeepThinkingUpdate, current_user = Depends(get_current_user)):
    username = current_user.get("sub")
    saved = set_user_deep_thinking_mode(username, payload.deep_thinking)
    return {"deep_thinking": saved}


@app.get("/api/settings/plan-mode")
async def get_plan_mode_setting(current_user = Depends(get_current_user)):
    return {"plan_mode": get_user_plan_mode(current_user.get("sub"))}


@app.put("/api/settings/plan-mode")
async def update_plan_mode_setting(payload: PlanModeUpdate, current_user = Depends(get_current_user)):
    return {"plan_mode": set_user_plan_mode(current_user.get("sub"), payload.plan_mode)}


@app.get("/api/code-plan")
async def get_code_plan(session_id: str = Query(...), current_user = Depends(get_current_user)):
    """The conversation's plan for the plan card (backend/utils/code_plan.py): {"plan": null} when there is none."""
    username = current_user.get("sub")
    if is_guest_username(username):
        return {"plan": None}
    return code_plan_utils.public_view(await asyncio.to_thread(code_plan_utils.load, get_db(), username, session_id))


@app.patch("/api/code-plan")
async def act_on_code_plan(action: CodePlanAction, session_id: str = Query(...), current_user = Depends(get_current_user)):
    """The person approves or cancels the plan, rewrites a step, removes one, or marks one done. Nothing is edited by any of these."""
    username = current_user.get("sub")
    if is_guest_username(username):
        raise HTTPException(status_code=403, detail="Sign in to use plans.")
    db = get_db()
    if action.action in ("approve", "cancel"):
        plan = await asyncio.to_thread(code_plan_utils.set_state, db, username, session_id, code_plan_utils.APPROVED if action.action == "approve" else code_plan_utils.CANCELLED)
    elif action.action in ("edit_step", "remove_step") and action.step_id:
        plan = await asyncio.to_thread(code_plan_utils.edit_step, db, username, session_id, action.step_id, action.text if action.action == "edit_step" else None)
    elif action.action == "mark_done" and action.step_id:
        plan = await asyncio.to_thread(code_plan_utils.mark_done, db, username, session_id, action.step_id)
    else:
        raise HTTPException(status_code=400, detail="Unknown plan action.")
    if plan is None:
        raise HTTPException(status_code=404, detail="There is no plan to change.")
    if action.action in ("approve", "cancel", "mark_done"):
        from backend.utils.self_counters import record_turn_counts

        await asyncio.to_thread(record_turn_counts, {{"approve": "code_plan_approved", "cancel": "code_plan_cancelled", "mark_done": "code_plan_marked_done"}[action.action]: 1})
    return code_plan_utils.public_view(plan)


@app.get("/api/settings/tool-model")
async def get_tool_model_setting(current_user = Depends(get_current_user)):
    """Which model does the tool agent's reasoning steps for this person: their own choice, else the server's default. `available` is whether Claude can be
    offered at all (a key is configured); guests and the embed are always Gemini."""
    username = current_user.get("sub")
    return tool_model_view(username, claude_available(), sonnet_available(), openai_available())


@app.put("/api/settings/tool-model")
async def update_tool_model_setting(payload: ToolModelUpdate, current_user = Depends(get_member_user)):
    username = current_user.get("sub")
    view, problem = save_tool_model_choice(username, payload.tool_model, claude_available(), sonnet_available(), openai_available())
    if problem:
        raise HTTPException(status_code=problem[0], detail=problem[1])
    return view


@app.get("/api/settings/reply-model")
async def get_reply_model_setting(current_user = Depends(get_current_user)):
    """Which model writes the reply the person reads (the BASE model): their own choice, else Gemini. `available` is whether GPT can be offered at all (an OpenAI key and a price are configured);
    guests and the embed are always Gemini."""
    username = current_user.get("sub")
    return reply_model_view(username, openai_available(), lite_reply_available(), haiku_reply_available())


@app.put("/api/settings/reply-model")
async def update_reply_model_setting(payload: ReplyModelUpdate, current_user = Depends(get_member_user)):
    username = current_user.get("sub")
    view, problem = save_reply_model_choice(username, payload.reply_model, openai_available(), lite_reply_available(), haiku_reply_available())
    if problem:
        raise HTTPException(status_code=problem[0], detail=problem[1])
    return view


@app.get("/api/settings/execute-model")
async def get_execute_model_setting(current_user = Depends(get_current_user)):
    """Which model carries out an approved plan for this person: "same" (their Code model, the default) or the one they chose. `available` is whether there is a provider to choose beyond Gemini; guests and the embed have no choice."""
    username = current_user.get("sub")
    return execute_model_view(username, claude_available(), sonnet_available(), openai_available())


@app.put("/api/settings/execute-model")
async def update_execute_model_setting(payload: ExecuteModelUpdate, current_user = Depends(get_member_user)):
    username = current_user.get("sub")
    view, problem = save_execute_model_choice(username, payload.execute_model, claude_available(), sonnet_available(), openai_available())
    if problem:
        raise HTTPException(status_code=problem[0], detail=problem[1])
    return view


@app.get("/api/guest/allowance")
async def get_guest_allowance(http_request: Request, current_user = Depends(get_current_user)):
    """What this visitor may still do today, for the page (backend/utils/guest_limits.py): turns used and left, where the sign-up nudge starts, and why they are blocked when they are. Only for the
    shared portfolio guest; anyone else has no allowance to show."""
    if not guest_limits.is_portfolio_guest(current_user.get("sub")):
        return {"applies": False}
    allowance = await asyncio.to_thread(
        guest_limits.allowance, get_db(), http_request.headers.get("x-visitor-id"),
        guest_limits.client_address(http_request.headers.get("x-forwarded-for"), http_request.client.host if http_request.client else None),
    )
    return {"applies": True, **allowance}


class SignupClick(BaseModel):
    source: str       # which sign-up button (backend/utils/guest_signup.py SOURCES)


@app.post("/api/guest/signup-click")
async def post_guest_signup_click(payload: SignupClick, http_request: Request, current_user = Depends(get_current_user)):
    """Counts a press of a sign-up button on a guest page: which button and how many free turns the visitor had used, never anything they wrote (backend/utils/guest_signup.py). Only the shared portfolio
    guest is counted; the answer is always the same, so the page never waits on or learns anything from it."""
    await asyncio.to_thread(
        guest_signup.count_click, get_db(), current_user.get("sub"), payload.source, http_request.headers.get("x-visitor-id"),
        guest_limits.client_address(http_request.headers.get("x-forwarded-for"), http_request.client.host if http_request.client else None),
    )
    return {"ok": True}


@app.get("/api/budget")
async def get_budget(current_user = Depends(get_current_user)):
    """Where the usage budget stands (backend/utils/budget_guard.py): everyone gets the level, what is paused and when it ends;
    only an admin gets amounts. `level` is "off" when no budget is configured."""
    username = current_user.get("sub")
    admin = is_global_admin(load_directory(), username)
    state = await asyncio.to_thread(budget_guard.current_state, None, None, budget_guard.limit_username(username, admin))
    return await _budget_view_with_request(username, state, admin)


async def _budget_view_with_request(username: str, state: dict, admin: bool) -> dict:
    """The budget view plus, for a person at their own notice line or past it, whether a request for more is already waiting or was declined."""
    view = budget_guard.public_view(state, admin)
    if view.get("can_request_increase") and get_db() is not None:
        try:
            view["increase_request"] = await asyncio.to_thread(budget_guard.request_status, get_db(), username, state)
        except Exception:
            logger.warning("[budget] could not read the person's increase request.")
    return view


@app.post("/api/budget/request-increase")
async def request_budget_increase(current_user = Depends(get_member_user)):
    """The signed-in person asks the admins to raise their own limit by 25% for the one that is furthest along (the 5-hour window or the day),
    until it resets. Only available from their own notice line (80%) onward; a second ask while one is waiting changes nothing."""
    username = current_user.get("sub")
    admin = is_global_admin(load_directory(), username)
    state = await asyncio.to_thread(budget_guard.current_state, None, None, budget_guard.limit_username(username, admin))
    if get_db() is None:
        raise HTTPException(status_code=503, detail="No database is configured.")
    try:
        asked = await asyncio.to_thread(budget_guard.request_increase, get_db(), username, state)
    except ValueError as problem:
        raise HTTPException(status_code=409, detail=str(problem))
    except Exception:
        logger.exception("[budget] could not save the increase request")
        raise HTTPException(status_code=500, detail="The request could not be sent.")
    # Which limit it was for, and where each of the person's own limits stood, so a request that went to the wrong one can be traced.
    standing = ", ".join(f"{item['scope']}={round(item['fraction'] * 100)}%" for item in state.get("detail", []) if item.get("scope") in budget_guard.OWN_SCOPES)
    logger.info("[budget] a person asked for a 25%% increase of their own %s limit (%s).", asked.get("scope"), standing)
    return await _budget_view_with_request(username, state, admin)


@app.post("/api/budget/extend")
async def extend_budget(current_user = Depends(get_member_user)):
    """A global admin raises the limit of whatever shared budget is at its notice line (80% by default) or past it by another 25%, until that budget resets
    (backend/utils/budget_guard.py). Each click adds another 25%; nothing happens if no shared budget is that far along. Each grant is saved with who and when."""
    username = current_user.get("sub")
    if not is_global_admin(load_directory(), username):
        raise HTTPException(status_code=403, detail="Admins only.")
    state = await asyncio.to_thread(budget_guard.current_state)
    if not budget_guard.extendable_scopes(state):
        raise HTTPException(status_code=409, detail="Nothing is at its notice line or past it, so there is nothing to extend.")
    try:
        await asyncio.to_thread(budget_guard.grant_extension, get_db(), username, state)
    except Exception:
        logger.exception("[budget] could not save the extension")
        raise HTTPException(status_code=500, detail="The extension could not be saved.")
    logger.info("[budget] a global admin extended the blocked budget by %d%%.", round(budget_guard.EXTENSION_STEP * 100))
    fresh = await asyncio.to_thread(budget_guard.current_state)
    return budget_guard.public_view(fresh, True)


class ProfileUpdate(BaseModel):
    name: str = ""
    pronouns: str = ""
    work: str = ""
    interests: List[str] = []
    style: Dict[str, str] = {}
    avoid: List[str] = []
    offers: bool = True
    reach: Optional[str] = None      # none | low | default | more (backend/utils/reach.py); left out by an older page, then "offers" decides


@app.get("/api/settings/profile")
async def get_profile_setting(current_user = Depends(get_current_user)):
    """What the person set about themselves on the Account page (backend/utils/profile_utils.py)."""
    return await asyncio.to_thread(get_user_profile, current_user.get("sub"))


@app.put("/api/settings/profile")
async def update_profile_setting(payload: ProfileUpdate, current_user = Depends(get_current_user)):
    """Saves the whole profile. A value that cannot be saved is a 422 naming the field and the reason; nothing is written then."""
    username = current_user.get("sub")
    if is_guest_username(username) or username in TOGGLE_LOCKED_USERS:
        raise HTTPException(status_code=403, detail="Signing in is required to keep a profile.")
    try:
        return await asyncio.to_thread(set_user_profile, username, payload.model_dump())
    except profile_utils.ProfileError as error:
        raise HTTPException(status_code=422, detail={"field": error.field, "message": error.message})


@app.get("/api/settings/proactive-opening")
async def get_proactive_opening_setting(current_user = Depends(get_current_user)):
    """Whether Sonic may start a conversation (backend/utils/initiation.py). Off until the user turns it on."""
    return {"enabled": await asyncio.to_thread(initiation_utils.get_enabled, current_user.get("sub"))}


@app.put("/api/settings/proactive-opening")
async def update_proactive_opening_setting(payload: ProactiveOpeningUpdate, current_user = Depends(get_current_user)):
    username = current_user.get("sub")
    if is_guest_username(username) or username in TOGGLE_LOCKED_USERS:
        raise HTTPException(status_code=403, detail="Signing in is required to let Sonic message first.")
    return {"enabled": await asyncio.to_thread(initiation_utils.update_enabled, username, payload.enabled)}


@app.post("/api/chat/opening")
async def open_conversation(payload: OpeningRequest, current_user = Depends(get_current_user)):
    """Called when the user opens an existing conversation. Usually returns {"message": null}; rarely, Sonic has
    something anchored to say first, and it is saved into the thread and returned here (backend/utils/initiation.py)."""
    username = current_user.get("sub")
    message = await initiation_utils.open_for_request(
        username, payload.session_id, chat_sessions,
        load=load_session_messages, sync=sync_session_messages, get_timezone=get_user_timezone,
        get_llm=get_stream_llm, save=save_conversation_turn, is_guest=is_guest_username(username),
        returned=payload.returned, busy=steering.is_running, embed=embed_text,
    )
    return {"message": message}


@app.get("/api/settings/target-repo")
async def get_target_repo_setting(current_user = Depends(get_current_user)):
    username = current_user.get("sub")
    return {"target_repo": get_user_target_repo(username)}


@app.put("/api/settings/target-repo")
async def update_target_repo_setting(payload: TargetRepoUpdate, current_user = Depends(get_member_user)):
    username = current_user.get("sub")
    saved = set_user_target_repo(username, payload.target_repo)
    return {"target_repo": saved}


@app.post("/api/reminders/due")
async def reminder_due(payload: ReminderCheck, current_user = Depends(get_member_user)):
    """The open chat page asking whether a reminder is due: usually no message (backend/services/reminder_service.py)."""
    username, session_id, db = current_user.get("sub"), payload.session_id.strip(), get_db()
    message = await reminder_service.for_page(db, username, session_id, chat_sessions, load=load_session_messages, sync=sync_session_messages, save=save_conversation_turn,
                                              busy=steering.is_running, write=reminder_service.write_with_their_model, hidden=payload.hidden)
    return {"message": message, **await reminder_service.page_extras(db, username, session_id, chat_sessions, load=load_session_messages, sync=sync_session_messages, busy=steering.is_running),
            **await background_runs.page_extras(db, username, session_id, chat_sessions, load=load_session_messages, sync=sync_session_messages, save=save_conversation_turn,
                                                busy=steering.is_running, write=reminder_service.write_with_their_model)}


@app.get("/api/settings/target-doc")
async def get_target_doc_setting(current_user = Depends(get_current_user)):
    username = current_user.get("sub")
    return {"target_doc_id": get_user_target_doc_id(username)}


@app.put("/api/settings/target-doc")
async def update_target_doc_setting(payload: TargetDocUpdate, current_user = Depends(get_member_user)):
    username = current_user.get("sub")
    saved = set_user_target_doc_id(username, payload.doc_url_or_id)
    warning = None
    if saved:
        # Best-effort validation using the user's own token, if connected — never blocks the
        # save itself, since the connection or Docs scope might not exist yet.
        try:
            token = GoogleCalendarOAuth().get_valid_access_token(username)
            metadata = get_drive_file_metadata(token, saved)
            if metadata.get("mimeType") != "application/vnd.google-apps.document":
                warning = "That ID doesn't look like a Google Doc."
        except Exception:
            warning = "Could not verify access to this document yet — check that it's shared with your connected Google account."
    return {"target_doc_id": saved, "warning": warning}


@app.get("/api/settings/github-token")
async def get_github_token_setting(current_user = Depends(get_current_user)):
    """Whether this user has their own GitHub token set, and its last four characters. The token
    itself is never sent back to the browser."""
    username = current_user.get("sub")
    return get_github_token_status(username)


@app.put("/api/settings/github-token")
async def update_github_token_setting(payload: GitHubTokenUpdate, current_user = Depends(get_member_user)):
    """Saves (or, with an empty token, removes) the user's own GitHub token. The token is checked with
    GitHub first and only stored, encrypted, if GitHub accepts it, so a typo is never saved as if it worked."""
    username = current_user.get("sub")
    try:
        return await asyncio.to_thread(verify_and_store_github_token, username, payload.token)
    except GitHubTokenNotAllowed as error:
        raise HTTPException(status_code=403, detail=str(error))
    except (GitHubTokenInvalid, GitHubTokenRejected) as error:
        raise HTTPException(status_code=400, detail=str(error))
    except GitHubUnreachable as error:
        raise HTTPException(status_code=503, detail=str(error))
    except SecretStorageNotConfigured:
        logger.error("A GitHub token was submitted but TOKEN_ENCRYPTION_KEY is not usable; nothing was stored.")
        raise HTTPException(status_code=503, detail="Token storage isn't configured on this server.")


@app.get("/api/settings/has-seen-help")
async def get_has_seen_help_setting(current_user = Depends(get_current_user)):
    username = current_user.get("sub")
    return {"has_seen_help": get_user_has_seen_help(username)}


@app.put("/api/settings/has-seen-help")
async def update_has_seen_help_setting(payload: HasSeenHelpUpdate, current_user = Depends(get_current_user)):
    username = current_user.get("sub")
    saved = set_user_has_seen_help(username, payload.has_seen_help)
    return {"has_seen_help": saved}


@app.get("/api/settings/timezone")
async def get_timezone_setting(current_user = Depends(get_current_user)):
    username = current_user.get("sub")
    return {"timezone": get_user_timezone(username)}


@app.put("/api/settings/timezone")
async def update_timezone_setting(payload: TimezoneUpdate, current_user = Depends(get_current_user)):
    username = current_user.get("sub")
    saved = set_user_timezone(username, payload.timezone)
    return {"timezone": saved}


@app.post("/api/calendar/connect/start")
async def start_calendar_connection(return_to: str = Query(...), current_user = Depends(get_member_user)):
    username = current_user.get("sub")
    if username in CALENDAR_LOCKED_USERS:
        raise HTTPException(status_code=403, detail="Google Calendar is not available for this account")
    if not _is_allowed_calendar_return_to(return_to):
        raise HTTPException(status_code=400, detail="return_to must be a trusted application URL")

    try:
        url, state, code_verifier = GoogleCalendarOAuth().authorization_url()
    except ValueError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error

    create_calendar_pending(state, username, code_verifier, return_to)
    return {"authorization_url": url}


@app.get("/api/calendar/callback")
async def calendar_oauth_callback(request: Request, state: str = Query(...)):
    # No auth dependency — Google's redirect is a bare browser navigation carrying no Bearer
    # token. The pending record (looked up by state alone) is what recovers which user started
    # this flow; see google_calendar_utils.create_pending/get_pending.
    # HashRouter (see local/src/main.tsx) — the route lives after the '#', not as a real path.
    default_target = "https://www.sonicassistant.com/#/integrations"
    pending = get_calendar_pending(state)
    if not pending:
        return RedirectResponse(f"{default_target}?calendar_error=expired")

    return_to = pending.get("return_to") or default_target
    username = pending.get("username")
    oauth_error = request.query_params.get("error")
    if oauth_error:
        consume_calendar_pending(state)
        return RedirectResponse(f"{return_to}?calendar_error=access_denied")

    try:
        connection = GoogleCalendarOAuth().build_connection(str(request.url), state, pending.get("code_verifier"))
        save_calendar_connection(username, **connection)
        consume_calendar_pending(state)
    except Exception:
        logger.exception("[calendar_oauth_callback] Failed to complete Google Calendar connection for %s", username)
        return RedirectResponse(f"{return_to}?calendar_error=connection_failed")

    return RedirectResponse(f"{return_to}?connected=google")


@app.get("/api/calendar/status")
async def get_calendar_status(current_user = Depends(get_current_user)):
    username = current_user.get("sub")
    return get_calendar_connection_status(username)


@app.post("/api/calendar/disconnect")
async def disconnect_calendar(current_user = Depends(get_member_user)):
    username = current_user.get("sub")
    GoogleCalendarOAuth().revoke(username)
    delete_calendar_connection(username)
    return {"connected": False}


@app.post("/api/microsoft/connect/start")
async def start_microsoft_connection(return_to: str = Query(...), current_user = Depends(get_member_user)):
    username = current_user.get("sub")
    if username in microsoft_utils.MICROSOFT_LOCKED_USERS:
        raise HTTPException(status_code=403, detail="Microsoft is not available for this account")
    if not _is_allowed_calendar_return_to(return_to):
        raise HTTPException(status_code=400, detail="return_to must be a trusted application URL")
    try:
        url, state, code_verifier = MicrosoftOAuth().authorization_url()
    except ValueError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    await asyncio.to_thread(microsoft_utils.create_pending, state, username, code_verifier, return_to)
    return {"authorization_url": url}


@app.get("/api/microsoft/callback")
async def microsoft_oauth_callback(request: Request, state: str = Query(...)):
    # Like the Google callback this is a bare browser redirect with no auth token: the pending record, looked up by state alone, says who started the flow.
    default_target = "https://www.sonicassistant.com/#/integrations"
    pending = await asyncio.to_thread(microsoft_utils.get_pending, state)
    if not pending:
        return RedirectResponse(f"{default_target}?microsoft_error=expired")

    return_to = pending.get("return_to") or default_target
    username = pending.get("username")
    if request.query_params.get("error"):
        await asyncio.to_thread(microsoft_utils.consume_pending, state)
        return RedirectResponse(f"{return_to}?microsoft_error=access_denied")

    code = request.query_params.get("code")
    if not code:
        await asyncio.to_thread(microsoft_utils.consume_pending, state)
        return RedirectResponse(f"{return_to}?microsoft_error=connection_failed")
    try:
        connection = await asyncio.to_thread(MicrosoftOAuth().build_connection, code, pending.get("code_verifier"))
        await asyncio.to_thread(lambda: microsoft_utils.save_connection(username, **connection))
        await asyncio.to_thread(microsoft_utils.consume_pending, state)
    except Exception:
        logger.exception("[microsoft_oauth_callback] Failed to complete the Microsoft connection for %s", username)
        return RedirectResponse(f"{return_to}?microsoft_error=connection_failed")

    return RedirectResponse(f"{return_to}?connected=microsoft")


@app.get("/api/microsoft/status")
async def get_microsoft_status(current_user = Depends(get_current_user)):
    return await asyncio.to_thread(microsoft_utils.get_connection_status, current_user.get("sub"))


@app.post("/api/microsoft/disconnect")
async def disconnect_microsoft(current_user = Depends(get_member_user)):
    username = current_user.get("sub")
    await asyncio.to_thread(MicrosoftOAuth().revoke, username)
    await asyncio.to_thread(microsoft_utils.delete_connection, username)
    return {"connected": False}


@app.post("/api/v1/webhooks/ingest", status_code=status.HTTP_200_OK)
async def ingest_error_webhook(
    payload: IngestPayload,
    x_ingest_secret: Optional[str] = Header(default=None, alias="X-Ingest-Secret"),
):
    configured_secret = os.getenv("INGEST_WEBHOOK_SECRET")
    if not configured_secret:
        logger.error("INGEST_WEBHOOK_SECRET is not configured")
        raise HTTPException(status_code=503, detail="Ingest is not configured")

    if not hmac.compare_digest((x_ingest_secret or "").encode("utf-8"), configured_secret.encode("utf-8")):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"accepted": False, "error": "invalid_ingest_secret"},
        )

    resolved_repo, resolved_via = resolve_target_repo(
        service_name=payload.service_name,
        payload_repo=payload.repository,
        metadata=payload.metadata,
    )

    event_doc = {
        "service_name": payload.service_name.strip(),
        "error_message": payload.error_message,
        "stack_trace": payload.stack_trace,
        "environment": payload.environment or "unknown",
        "repository": resolved_repo,
        "resolved_via": resolved_via,
        "metadata": payload.metadata or {},
        "source": "direct_ingest",
    }

    try:
        event_id = save_error_event(event_doc)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        logger.error("Failed to persist ingest event: %s", str(exc))
        raise HTTPException(status_code=500, detail="Failed to store ingest event") from exc

    return {
        "accepted": True,
        "status": "stored",
        "event_id": event_id,
        "service_name": payload.service_name,
        "resolved_repository": resolved_repo,
        "resolved_via": resolved_via,
    }

# -------------------------------------------------------------
# 5. TEST ROUTES
# -------------------------------------------------------------
@app.get("/api/erragent-debug")
async def trigger_error():
    logger.info("--> /api/erragent-debug endpoint hit!")
    # Intentionally trigger zero division; caught and handled via HTTPException to prevent unhandled crash
    try:
        return 1 / 0
    except ZeroDivisionError as e:
        raise HTTPException(status_code=500, detail="ZeroDivisionError: division by zero")
    
@app.post("/webhooks/github")
async def github_webhook(request: Request, background_tasks: BackgroundTasks):
    """
    Listens for GitHub webhook events: automated PR reviews, and notices for failed check runs, submitted reviews and (on a pull request the person said yes to watching) comments (backend/utils/github_watch.py).
    """
    event = request.headers.get("X-GitHub-Event")

    # The raw body is needed to check GitHub's signature, so it is read once and parsed from here.
    raw_body = await request.body()
    # No secret, no webhook. It used to accept unsigned events when the secret was not set, and a forged "pull request opened" event for any repo a token could reach made the server read the PR, call a
    # model and post a comment on it (found by the launch probe, 2026-11-19). Now an unconfigured server refuses, the way the ingest webhook does.
    webhook_secret = os.getenv("GITHUB_WEBHOOK_SECRET")
    if not webhook_secret:
        logger.error("GITHUB_WEBHOOK_SECRET is not set, so /webhooks/github refuses every request. Set it (and the same secret on the GitHub webhook).")
        raise HTTPException(status_code=503, detail="Webhook is not configured.")
    if not verify_github_signature(webhook_secret, raw_body, request.headers.get("X-Hub-Signature-256")):
        logger.warning("Rejected a GitHub webhook with a missing or invalid signature.")
        raise HTTPException(status_code=401, detail="Invalid webhook signature.")
    if repeated_delivery(request.headers.get("X-GitHub-Delivery")):          # a second webhook on the repository sends the same event again
        return {"status": "duplicate_delivery"}

    try:
        payload = json.loads(raw_body or b"{}")
    except Exception:
        payload = {}

    watched = github_watch.parse_event(event, payload)          # a check run or a review finishing, a comment, or a pull request closing
    if watched:
        background_tasks.add_task(github_watch.process, watched)
        return {"status": "event_queued"}

    if event == "pull_request" and payload.get("action") in ["opened", "synchronize", "reopened"]:
        pr_number = payload.get("number")
        repo = payload.get("repository", {}).get("full_name")

        if pr_number and repo:
            # A user who pinned this repo AND supplied their own token reviews it as themselves
            # (their token, their audit entry); otherwise the shared server token is used, as before.
            token_owner, user_token = find_github_token_for_repo(repo)
            if not user_token and not os.getenv("GITHUB_TOKEN"):
                # Previously this queued a job that failed silently in the background and still told
                # GitHub "event_queued", so a repo with no usable token looked like it was working.
                logger.error(
                    "No GitHub token can act on %s: no user who owns or pinned it has saved a token, and the shared "
                    "GITHUB_TOKEN is not set. Save a token under Integrations on the account that owns the repo.", repo,
                )
                return {"status": "no_token_for_repo", "pr_number": pr_number}
            audit_github_token_use(token_owner, "user" if user_token else "shared", "webhook_pr_summary", repo)

            background_tasks.add_task(process_pr_summary, repo, pr_number, user_token)
            logger.info(f"Queued background PR summary job for {repo} #{pr_number}")
            return {"status": "event_queued", "pr_number": pr_number}

    return {"status": "ignored_event"}

@app.get("/api/health", tags=["Health"])
def saapp_health_check():
    """
    Lightweight health endpoint for SAAPP.
    Used by errAgent to monitor uptime and latency.
    """
    db_status = "connected" if test_connection() else "disabled_or_failed"
    keys_rejected = provider_health.degraded()          # a model provider is refusing the API key: errAgent's uptime check sees "degraded" (backend/utils/provider_health.py); which one is for the admin banner

    return {
        "status": "ok" if db_status == "connected" and not keys_rejected else "degraded",
        "db": db_status,
        "llm": "degraded" if keys_rejected else "ok",
        "service": "SAAPP Widget",
        "version": "1.0.0",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        **process_info.health_fields(),      # pid and start time: two pids at one address means two instances (backend/utils/process_info.py)
    }

async def require_global_admin(current_user = Depends(get_current_user)):
    """Dependency for the admin endpoints: the signed-in subject must be in Global_Admins. Returns the claims."""
    if not is_global_admin(load_directory(), current_user.get("sub")):
        raise HTTPException(status_code=403, detail="Admins only.")
    return current_user


def _admin_db():
    db = get_db()
    if db is None:
        raise HTTPException(status_code=503, detail="No database is configured.")
    return db


class ReflectRequest(BaseModel):
    days: int = Field(30, ge=7, le=180)


@app.get("/api/admin/budget/requests")
async def get_budget_requests(admin = Depends(require_global_admin)):
    """The people's requests for more of their own limit: those waiting, and the last few decided. Global_Admins only."""
    return await asyncio.to_thread(budget_guard.list_requests, _admin_db())


@app.post("/api/admin/budget/requests/{request_id}/{decision}")
async def decide_budget_request(request_id: str, decision: str, admin = Depends(require_global_admin)):
    """Approve (raises that person's limit by 25% until their day or window ends) or decline one request. Global_Admins only."""
    if decision not in ("approve", "decline"):
        raise HTTPException(status_code=400, detail="Unknown decision.")
    try:
        decided = await asyncio.to_thread(budget_guard.decide_request, _admin_db(), admin.get("sub"), request_id, decision == "approve")
    except LookupError as problem:
        raise HTTPException(status_code=404, detail=str(problem))
    except ValueError as problem:
        raise HTTPException(status_code=409, detail=str(problem))
    logger.info("[budget] a global admin %sd a request to raise a person's own %s limit.", decision, decided.get("scope"))
    return decided


@app.get("/api/admin/ops-suggestions")
async def get_ops_suggestions(admin = Depends(require_global_admin)):
    """What is worth the admin's attention, worked out from errAgent's incidents and the pending self-observations
    (backend/utils/ops_suggestions.py). Fixed rules, no model; `incidents` says whether errAgent could be read. Global_Admins only."""
    return await ops_suggestions_utils.compute(_admin_db())


@app.post("/api/admin/ops-suggestions/{key}/{decision}")
async def decide_ops_suggestion(key: str, decision: str, admin = Depends(require_global_admin)):
    """Dismiss (hidden 30 days) or snooze (7 days) one suggestion. It comes back afterwards if the data still says so."""
    if decision not in ("dismiss", "snooze") or not ops_suggestions_utils.valid_key(key):
        raise HTTPException(status_code=400, detail="Unknown suggestion or decision.")
    decide = ops_suggestions_utils.dismiss if decision == "dismiss" else ops_suggestions_utils.snooze
    return {"hidden_until": await asyncio.to_thread(decide, _admin_db(), key, admin.get("sub"))}


@app.get("/api/settings/ops-digest")
async def get_ops_digest_setting(current_user = Depends(get_current_user)):
    """Whether Sonic tells an admin about new production incidents when a conversation is opened (backend/utils/ops_digest.py).
    `available` is false for anyone who isn't a Global_Admin, and on a deployment without errAgent reads, so the app can hide it."""
    username = current_user.get("sub")
    available = await asyncio.to_thread(ops_digest_utils.available_to, username)
    enabled = await asyncio.to_thread(ops_digest_utils.get_enabled, username) if available else False
    return {"enabled": enabled, "available": available}


@app.put("/api/settings/ops-digest")
async def update_ops_digest_setting(payload: ProactiveOpeningUpdate, admin = Depends(require_global_admin)):
    username = admin.get("sub")
    if not await asyncio.to_thread(ops_digest_utils.available_to, username):
        raise HTTPException(status_code=409, detail="errAgent reads are not configured here.")
    return {"enabled": await asyncio.to_thread(ops_digest_utils.update_enabled, username, payload.enabled), "available": True}


@app.get("/api/admin/safety-stats")
async def get_safety_stats(days: int = Query(7, ge=1, le=180), admin = Depends(require_global_admin)):
    """Counts of how the crisis safety layer has been behaving (see backend/utils/safety_stats.py): never message
    text, never names. Global_Admins only."""
    events = await asyncio.to_thread(fetch_recent_events, _admin_db(), days)
    return summarize_safety_events(events, days=days)


class ExperienceEdit(BaseModel):
    text: str


class SelfModelEdit(BaseModel):
    text: str


@app.get("/api/admin/self-model")
async def get_self_model(admin = Depends(require_global_admin)):
    """What kind of system Sonic is, from evidence (backend/utils/self_model.py): the facts code gathered, the statements waiting for approval, and the approved ones (flagged stale when a fact
    they rest on reads differently now)."""
    db = _admin_db()
    facts = await asyncio.to_thread(self_model.gather, db)
    return {"facts": facts, **(await asyncio.to_thread(self_model.list_all, db, facts)), "limits": {"most": self_model.MAX_STATEMENTS, "used": self_model.USE_AT_MOST}}


@app.post("/api/admin/self-model/write")
async def write_self_model(admin = Depends(require_global_admin)):
    """Gathers fresh facts and has the small model write new statements from them. They wait, pending, for approval; the ones that were waiting are replaced."""
    from backend.models.models import lite_llm

    db = _admin_db()
    facts = await asyncio.to_thread(self_model.gather, db, None, use_cache=False)
    result = await self_model.generate(db, lite_llm.ainvoke, facts)
    return {**result, "view": await get_self_model(admin)}


@app.post("/api/admin/self-model/{statement_id}/approve")
async def approve_self_model_statement(statement_id: str, admin = Depends(require_global_admin)):
    if not await asyncio.to_thread(self_model.approve, _admin_db(), statement_id, admin.get("sub")):
        raise HTTPException(status_code=404, detail="Nothing waiting to approve there.")
    return await get_self_model(admin)


@app.patch("/api/admin/self-model/{statement_id}")
async def edit_self_model_statement(statement_id: str, body: SelfModelEdit, admin = Depends(require_global_admin)):
    problem = await asyncio.to_thread(self_model.edit, _admin_db(), statement_id, body.text)
    if problem:
        raise HTTPException(status_code=422, detail=f"That wording cannot be kept: {problem}.")
    return await get_self_model(admin)


@app.delete("/api/admin/self-model/{statement_id}")
async def retire_self_model_statement(statement_id: str, admin = Depends(require_global_admin)):
    await asyncio.to_thread(self_model.retire, _admin_db(), statement_id)
    return await get_self_model(admin)


class HttpHostRequest(BaseModel):
    host: str = Field(..., min_length=1, max_length=300)
    note: str = Field("", max_length=300)


@app.get("/api/admin/http-hosts")
async def list_http_hosts(admin = Depends(require_global_admin)):
    """The hosts Sonic may send changes (POST, PUT, PATCH, DELETE) to. Reads go to any public host. Global_Admins only (backend/utils/http_hosts.py)."""
    return {"hosts": await asyncio.to_thread(http_hosts_utils.list_hosts, _admin_db()), "max": http_hosts_utils.MAX_HOSTS}


@app.post("/api/admin/http-hosts")
async def add_http_host(request: HttpHostRequest, admin = Depends(require_global_admin)):
    """Approves one exact host name for Sonic's write requests (or updates its note). Global_Admins only."""
    record, problem = await asyncio.to_thread(http_hosts_utils.add_host, _admin_db(), request.host, request.note, admin.get("sub"))
    if record is None:
        raise HTTPException(status_code=400, detail=problem)
    logger.info("[http hosts] a global admin approved a host for write requests.")
    return record


@app.delete("/api/admin/http-hosts/{host}")
async def remove_http_host(host: str, admin = Depends(require_global_admin)):
    """Takes a host off the list. Global_Admins only."""
    if not await asyncio.to_thread(http_hosts_utils.remove_host, _admin_db(), host):
        raise HTTPException(status_code=404, detail="That host is not on the list.")
    logger.info("[http hosts] a global admin removed a host from the write list.")
    return {"removed": True}


class ApiVariableRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=40)
    value: str = Field("", max_length=4000)
    secret: bool = False
    host: str = Field("", max_length=300)


@app.get("/api/settings/api-workbench")
async def get_api_workbench(current_user = Depends(get_member_user)):
    """The person's own variables (a secret by name and host only, never its value) and saved requests for Sonic's request tool (backend/utils/api_collection.py)."""
    username, db = current_user.get("sub"), _admin_db()
    variables, saved = await asyncio.gather(asyncio.to_thread(api_collection_utils.list_variables, db, username), asyncio.to_thread(api_collection_utils.list_saved, db, username))
    return {"variables": variables, "saved": saved, "max_variables": api_collection_utils.MAX_VARIABLES, "max_saved": api_collection_utils.MAX_SAVED}


@app.put("/api/settings/api-variables")
async def set_api_variable(request: ApiVariableRequest, current_user = Depends(get_member_user)):
    """Sets one of the person's variables. A secret is stored encrypted, bound to one host, and never returned or shown to Sonic."""
    username, db = current_user.get("sub"), _admin_db()
    try:
        if request.secret:
            record, problem = await asyncio.to_thread(api_collection_utils.set_secret, db, username, request.name, request.value, request.host)
        else:
            record, problem = await asyncio.to_thread(api_collection_utils.set_plain, db, username, request.name, request.value, "page")
    except SecretStorageNotConfigured:
        logger.error("An API secret was submitted but TOKEN_ENCRYPTION_KEY is not usable; nothing was stored.")
        raise HTTPException(status_code=503, detail="Secret storage isn't configured on this server.")
    if record is None:
        raise HTTPException(status_code=400, detail=problem)
    return record


@app.delete("/api/settings/api-variables/{name}")
async def remove_api_variable(name: str, current_user = Depends(get_member_user)):
    if not await asyncio.to_thread(api_collection_utils.remove_variable, _admin_db(), current_user.get("sub"), name):
        raise HTTPException(status_code=404, detail="There is no variable with that name.")
    return {"removed": True}


@app.delete("/api/settings/api-requests/{name}")
async def remove_api_saved_request(name: str, current_user = Depends(get_member_user)):
    if not await asyncio.to_thread(api_collection_utils.remove_saved, _admin_db(), current_user.get("sub"), name):
        raise HTTPException(status_code=404, detail="There is no saved request with that name.")
    return {"removed": True}


@app.get("/api/admin/experiences")
async def list_experiences(admin = Depends(require_global_admin)):
    """The notes waiting for approval, the approved ones a person added, the hand-written ones, and each one's reflection (backend/utils/experience_capture.py, experience_reflections.py).
    Abstract sentences only: no conversation text is ever stored."""
    return await asyncio.to_thread(experiences_utils.admin_view, _admin_db())


@app.get("/api/admin/pattern-templates")
async def list_pattern_templates(admin = Depends(require_global_admin)):
    """The record's pattern templates: what each one writes, whether a person approved it, how many notes it made. Nothing is written for one that is not approved (backend/utils/pattern_notes.py)."""
    return {"templates": await asyncio.to_thread(pattern_notes.view, _admin_db()), "limits": {"per_week": pattern_notes.WEEKLY_CAP, "recent_days": pattern_notes.RECENT_DAYS, "backfill": pattern_notes.BACKFILL_LIMIT}}


@app.post("/api/admin/pattern-templates/{template_id}/approve")
async def approve_pattern_template(template_id: str, admin = Depends(require_global_admin)):
    db = _admin_db()
    if not await asyncio.to_thread(pattern_notes.approve, db, template_id, admin.get("sub")):
        raise HTTPException(status_code=404, detail="No such pattern template.")
    return {"templates": await asyncio.to_thread(pattern_notes.view, db)}


@app.post("/api/admin/pattern-templates/{template_id}/revoke")
async def revoke_pattern_template(template_id: str, admin = Depends(require_global_admin)):
    db = _admin_db()
    if not await asyncio.to_thread(pattern_notes.revoke, db, template_id):
        raise HTTPException(status_code=404, detail="No such pattern template.")
    return {"templates": await asyncio.to_thread(pattern_notes.view, db)}


@app.post("/api/admin/pattern-templates/backfill")
async def backfill_pattern_notes(admin = Depends(require_global_admin)):
    """Writes the notes the approved templates earn from ALL earlier finished days, once (at most a handful), ignoring the weekly cap that the daily pass keeps."""
    db = _admin_db()
    result = await asyncio.to_thread(pattern_notes.run_pass, db, None, backfill=True)
    return {**result, "templates": await asyncio.to_thread(pattern_notes.view, db)}


@app.get("/api/admin/voice-review")
async def voice_review_view(admin = Depends(require_global_admin)):
    """Every voice example and situation fact: what it says, whether it may be used now, the registry's own setting, whether a person overrode it, and how often it was used in the last 30 days (backend/utils/voice_review.py)."""
    return await asyncio.to_thread(voice_review.view, _admin_db())


@app.post("/api/admin/voice-review/{kind}/{entry_id}/{action}")
async def voice_review_decide(kind: str, entry_id: str, action: str, admin = Depends(require_global_admin)):
    """A person approves or removes one example or fact, or goes back to the registry's own setting (action: approve | remove | reset). The registry file is never edited from here."""
    db = _admin_db()
    if action == "reset":
        done = await asyncio.to_thread(voice_review.reset, db, kind, entry_id)
    elif action in ("approve", "remove"):
        done = await asyncio.to_thread(voice_review.set_state, db, kind, entry_id, "approved" if action == "approve" else "removed", admin.get("sub"))
    else:
        raise HTTPException(status_code=404, detail="No such action.")
    if not done:
        raise HTTPException(status_code=404, detail="No such example or fact.")
    return await asyncio.to_thread(voice_review.view, db)


class ReflectionDecision(BaseModel):
    action: str                         # approve | edit | remove
    text: str | None = None


@app.post("/api/admin/experiences/reflections/write")
async def write_experience_reflections(admin = Depends(require_global_admin)):
    """Writes a pending reflection (what Sonic takes from it, for a system like it) for up to a dozen citable notes that have none. Nothing is said until each is approved."""
    from backend.models.models import lite_llm

    db = _admin_db()
    items = await asyncio.to_thread(experiences_utils.entries, db)
    result = await experience_reflections.write_missing(db, items, lite_llm.ainvoke)
    return {**result, "view": await list_experiences(admin)}


@app.post("/api/admin/experiences/{experience_id}/reflection")
async def decide_experience_reflection(experience_id: str, body: ReflectionDecision, admin = Depends(require_global_admin)):
    """Approve, edit or remove the reflection on one note. An edit is held to the same checks as a written one."""
    db = _admin_db()
    items = await asyncio.to_thread(experiences_utils.entries, db)
    kind = next((item["kind"] for item in items if item["id"] == experience_id), "failure")
    outcome = await asyncio.to_thread(experience_reflections.decide, db, experience_id, body.action, kind, admin.get("sub"), body.text)
    if not outcome["ok"]:
        raise HTTPException(status_code=422, detail=outcome["problem"])
    return await list_experiences(admin)


@app.post("/api/admin/experiences/{experience_id}/approve")
async def approve_experience(experience_id: str, admin = Depends(require_global_admin)):
    """Makes a pending note part of the record Sonic may cite, recording who approved it."""
    if not await asyncio.to_thread(experience_capture.approve, _admin_db(), experience_id, admin.get("sub")):
        raise HTTPException(status_code=404, detail="Nothing waiting to approve there.")
    experiences_utils.forget_cached()
    return await list_experiences(admin)


@app.patch("/api/admin/experiences/{experience_id}")
async def edit_experience(experience_id: str, body: ExperienceEdit, admin = Depends(require_global_admin)):
    """Rewords a note; the new wording must pass the same checks as one the model wrote."""
    problem = await asyncio.to_thread(experience_capture.edit, _admin_db(), experience_id, body.text)
    if problem:
        raise HTTPException(status_code=422, detail=f"That wording cannot be kept: {problem}.")
    experiences_utils.forget_cached()
    return await list_experiences(admin)


@app.delete("/api/admin/experiences/{experience_id}")
async def delete_experience(experience_id: str, admin = Depends(require_global_admin)):
    """Removing a note is final."""
    await asyncio.to_thread(experience_capture.delete, _admin_db(), experience_id)
    experiences_utils.forget_cached()
    return await list_experiences(admin)


@app.get("/api/admin/server-memory")
async def get_server_memory(admin = Depends(require_global_admin)):
    """What is using the server's memory (backend/utils/server_memory.py): sizes and counts only. For the memory card on Sonic Health."""
    return await asyncio.to_thread(server_memory.snapshot, chat_sessions)


@app.get("/api/admin/sonic-health")
async def get_sonic_health(days: int = Query(7, ge=1, le=180), admin = Depends(require_global_admin)):
    """Everything the admin Sonic Health page shows: safety layer stats, Sonic's own behavior counters, and its
    self-observations (backend/utils/sonic_health.py). Aggregates only. Global_Admins only."""
    return await asyncio.to_thread(build_sonic_health, _admin_db(), days, None, admin.get("sub"))


@app.put("/api/admin/goals/{goal_id}/approval")
async def set_goal_approval(goal_id: str, payload: GoalApproval, admin = Depends(require_global_admin)):
    """Approves (or withdraws approval of) the current revision of one of Sonic's goals. Until approved, a goal is only measured; its lever does nothing
    (backend/utils/goals.py). Global_Admins only."""
    try:
        done = await asyncio.to_thread(goals_utils.set_approval, _admin_db(), goal_id, payload.approved, admin.get("sub"))
    except goals_utils.MeasureOnly as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except ValueError:
        raise HTTPException(status_code=404, detail="That goal does not exist")
    return {"goal": goal_id, "approval": done}


@app.post("/api/admin/observations/reflect")
async def run_observation_reflection(payload: ReflectRequest, admin = Depends(require_global_admin)):
    """Turns the counters into PROPOSED observations (nothing goes live until it is approved)."""
    db = _admin_db()
    result = await asyncio.to_thread(reflect_observations, db, payload.days)
    return {"result": result, "observations": await asyncio.to_thread(list_observations, db)}


@app.post("/api/admin/observations/{key}/approve")
async def approve_observation(key: str, admin = Depends(require_global_admin)):
    """Makes the proposed wording of one observation live, recording who approved it."""
    db = _admin_db()
    if not await asyncio.to_thread(approve_observation_doc, db, key, None, admin.get("sub")):
        raise HTTPException(status_code=404, detail="Nothing to approve for that observation.")
    return {"observations": await asyncio.to_thread(list_observations, db)}


@app.post("/api/admin/observations/{key}/retire")
async def retire_observation(key: str, admin = Depends(require_global_admin)):
    """Stops using an observation."""
    db = _admin_db()
    if not await asyncio.to_thread(retire_observation_doc, db, key, None, admin.get("sub")):
        raise HTTPException(status_code=404, detail="No such observation.")
    return {"observations": await asyncio.to_thread(list_observations, db)}

class WelcomeClick(BaseModel):
    kind: str         # which new-account welcome card (backend/utils/activation.py KINDS)


@app.post("/api/welcome-click")
async def post_welcome_click(payload: WelcomeClick, current_user = Depends(get_current_user)):
    """Counts a press of a new-account welcome card: which kind, never anything else (backend/utils/activation.py). Signed-in people only; the answer is always the same."""
    await asyncio.to_thread(activation.count_card, current_user.get("sub"), payload.kind)
    return {"ok": True}


@app.post("/api/local-edits/{proposal_id}/decision")
async def report_local_edit_decision(proposal_id: str, payload: EditDecisionRequest, current_user = Depends(get_current_user)):
    """The diff card's Apply or Decline, reported to the tool loop that is waiting on it (backend/services/local_edit_decisions.py). Applying itself happens in the browser."""
    username = current_user.get("sub")
    status = local_edit_decisions.decide(username, proposal_id, payload.outcome, payload.reason)
    # Nobody waiting: which way it came to that, so the next time a turn ends at Apply the counters say why (local_edit_decisions.why_no_waiter). Counts only.
    why = local_edit_decisions.why_no_waiter(username, proposal_id) if status == "no_waiter" else None
    waiter_counts = local_edit_decisions.no_waiter_counts(payload.outcome, status, why or "")
    if waiter_counts:
        await asyncio.to_thread(record_turn_counts, waiter_counts)
    # What happened to the proposal, counted once, by size (backend/utils/code_outcomes.py): aggregate counts only, no person and no text.
    counted = local_edit_decisions.note_outcome(username, proposal_id, payload.outcome)
    if counted:
        await asyncio.to_thread(record_turn_counts, code_outcomes.outcome_counts(payload.outcome, {p: v for p, v in counted.items() if p}))
    if payload.outcome == "undone" and await asyncio.to_thread(edit_landing.withdraw, get_db(), username, proposal_id):
        await asyncio.to_thread(record_turn_counts, {"edit_landing_withdrawn": 1})          # taken back with Undo: no longer judged
    if payload.outcome == "applied":
        await asyncio.to_thread(activation.mark, get_db(), username, "applied")        # their first applied change, counted once (backend/utils/activation.py)
        # Whether or not a turn was waiting: these files are now changed work that a commit may include (backend/utils/applied_changes.py).
        applied_changes.record(username, local_edit_decisions.changes_for(username, proposal_id))
        await asyncio.to_thread(background_runs.note_edit, get_db(), username)          # a run still going may not reflect it, and its reply says so
        # The coding goal's reward: the lines this edit added are looked for on the default branch later (backend/utils/edit_landing.py). Counts only.
        landed = await asyncio.to_thread(edit_landing.record, get_db(), username, proposal_id, payload.repo, local_edit_decisions.fingerprints_for(username, proposal_id))
        if landed != "nothing":
            await asyncio.to_thread(record_turn_counts, {f"edit_landing_{landed}": 1})
        # An approved plan (backend/utils/code_plan.py): the steps these files finish are done now, whether or not a turn is waiting.
        finished = await asyncio.to_thread(code_plan_utils.record_applied_for_user, get_db(), username, list(local_edit_decisions.changes_for(username, proposal_id)))
        if finished:
            await asyncio.to_thread(record_turn_counts, {"code_plan_steps_done": finished})
    return {"status": status, **({"why": why} if why and payload.outcome in local_edit_decisions.OUTCOMES else {})}


def _billing_user(current_user) -> str:
    """The signed-in person for a billing endpoint. 404 with billing off (nothing is advertised), 403 for a guest."""
    if not credits.enabled():
        raise HTTPException(status_code=404, detail="Not found.")
    username = current_user.get("sub")
    if not username or is_guest_username(username):
        raise HTTPException(status_code=403, detail="Billing is for signed-in people.")
    return username


@app.get("/api/billing/me", tags=["Billing"])
async def billing_me(current_user = Depends(get_current_user)):
    """The person's own balance, today's paid use, their daily ceiling and recent ledger rows (backend/utils/credits.py). 404 unless BILLING_ENABLED."""
    username = _billing_user(current_user)
    return await asyncio.to_thread(credits.public_view, get_db(), username, None, payments.get_provider() is not None)


@app.get("/api/billing/quote", tags=["Billing"])
async def billing_quote(amount_usd: float = Query(...), current_user = Depends(get_current_user)):
    """What a top-up of this much CREDIT costs: the credit, the processing line and the total charged to the card, so the page can show them before anyone pays."""
    _billing_user(current_user)
    code, body = payments.quote_view(amount_usd)
    if code != 200:
        raise HTTPException(status_code=code, detail=body.get("detail", "Could not price that."))
    return body


@app.post("/api/billing/checkout", tags=["Billing"])
async def billing_checkout(payload: BillingTopUpRequest, current_user = Depends(get_member_user)):
    """Starts a top-up through the payment provider's hosted page (backend/services/payments.py). 503 until a provider is set up."""
    username = _billing_user(current_user)
    return_url = os.getenv("BILLING_RETURN_URL", "")
    code, body = await asyncio.to_thread(payments.start_checkout, get_db(), username, payload.amount_usd, return_url, return_url)
    if code != 200:
        raise HTTPException(status_code=code, detail=body.get("detail", "Could not start a checkout."))
    return body


@app.post("/api/billing/webhook", tags=["Billing"])
async def billing_webhook(request: Request):
    """The payment provider's webhook: no sign-in, because the provider is the caller; its signature is what is checked, and only a completed payment credits, once per payment id."""
    if not credits.enabled():
        raise HTTPException(status_code=404, detail="Not found.")
    body = await request.body()
    signature = request.headers.get("stripe-signature") or request.headers.get("x-signature")
    code, result = await asyncio.to_thread(payments.accept_webhook, get_db(), body, signature)
    if code != 200:
        raise HTTPException(status_code=code, detail=result.get("detail", "Could not handle the event."))
    return result


@app.put("/api/billing/ceiling", tags=["Billing"])
async def billing_set_own_ceiling(payload: BillingCeilingRequest, current_user = Depends(get_member_user)):
    """The person sets their own daily limit for paid use, lower than the server's (null clears it)."""
    username = _billing_user(current_user)
    ok, message, now_in_force = await asyncio.to_thread(credits.set_own_ceiling, get_db(), username, payload.daily_usd)
    if not ok:
        raise HTTPException(status_code=400, detail=message)
    return {"message": message, "daily_ceiling_usd": credits.to_usd(now_in_force)}


@app.put("/api/admin/billing/ceiling", tags=["Billing"])
async def billing_admin_set_ceiling(payload: AdminBillingCeilingRequest, admin = Depends(require_global_admin)):
    """An admin raises (or lowers) one person's daily ceiling for paid use. Saved with who and when. Nothing else raises a ceiling."""
    if not credits.enabled():
        raise HTTPException(status_code=404, detail="Not found.")
    ok, message = await asyncio.to_thread(credits.admin_set_ceiling, get_db(), admin.get("sub"), payload.user.strip(), payload.daily_usd)
    if not ok:
        raise HTTPException(status_code=400, detail=message)
    return {"message": message}


@app.post("/api/admin/billing/refund", tags=["Billing"])
async def billing_admin_refund(payload: AdminBillingRefundRequest, admin = Depends(require_global_admin)):
    """Records a refund of UNUSED credit a person asked for by email (never more than their balance; used credit and the processing line are not refundable). The card itself is refunded in the payment
    processor's dashboard."""
    if not credits.enabled():
        raise HTTPException(status_code=404, detail="Not found.")
    ok, message, balance = await asyncio.to_thread(credits.refund, get_db(), admin.get("sub"), payload.user.strip(), payload.amount_usd, payload.ref)
    if not ok:
        raise HTTPException(status_code=400, detail=message)
    return {"message": message, "balance_usd": credits.to_usd(balance)}


@app.post("/api/admin/billing/unfreeze", tags=["Billing"])
async def billing_admin_unfreeze(payload: AdminBillingUnfreezeRequest, admin = Depends(require_global_admin)):
    """Lifts the freeze a disputed payment put on an account, after an admin has looked at it. Saved with who and when."""
    if not credits.enabled():
        raise HTTPException(status_code=404, detail="Not found.")
    done = await asyncio.to_thread(credits.unfreeze, get_db(), admin.get("sub"), payload.user.strip())
    return {"unfrozen": bool(done)}


class LocalGitBundleRequest(BaseModel):
    repo: str
    commit: str
    compare_with: str | None = None     # the commit the person's own branch is at now (see git_import.build_bundle)


@app.post("/api/local-git/bundle")
async def local_git_bundle(body: LocalGitBundleRequest, current_user = Depends(get_current_user)):
    """What the browser needs to bring a commit Sonic made on GitHub into the person's own repository (backend/services/git_import.py), read with their own token."""
    username = current_user.get("sub")
    if is_guest_username(username):
        raise HTTPException(status_code=403, detail="Sign in to use this.")
    try:
        return await asyncio.to_thread(git_import.bundle_for, username, body.repo.strip(), body.commit.strip().lower(), (body.compare_with or "").strip().lower() or None)
    except git_commit_service.GitCommitError as problem:
        raise HTTPException(status_code=422, detail=str(problem))


class WorkingNoteEdit(BaseModel):
    item_id: str                        # an item's id, "g" for the goal, or "new" to add one
    text: str | None = None             # the new wording; none deletes the item
    kind: str | None = None             # for a new item: goal, decisions, constraints, progress or open


@app.get("/api/working-notes")
async def get_working_notes(session_id: str = Query(...), current_user = Depends(get_current_user)):
    """This conversation's working notes (backend/utils/working_state.py): what the person can read, edit or clear."""
    username = current_user.get("sub")
    return working_state_utils.public_view(await asyncio.to_thread(working_state_utils.load, get_db(), username, session_id.strip()))


@app.patch("/api/working-notes")
async def edit_working_notes(edit: WorkingNoteEdit, session_id: str = Query(...), current_user = Depends(get_member_user)):
    username = current_user.get("sub")
    view = await asyncio.to_thread(
        working_state_utils.edit_item, get_db(), username, session_id.strip(), edit.item_id.strip(), edit.text, datetime.now(timezone.utc), kind=(edit.kind or "").strip() or None,
    )
    if view is None:
        raise HTTPException(status_code=404, detail="That note item was not found, or the text was empty.")
    return view


@app.delete("/api/working-notes")
async def clear_working_notes(session_id: str = Query(...), current_user = Depends(get_member_user)):
    username = current_user.get("sub")
    await asyncio.to_thread(working_state_utils.clear, get_db(), username, session_id.strip())
    return {"status": "cleared"}


class ConversationSummaryEdit(BaseModel):
    item_id: str                        # an item's id, or "new" to add one
    text: str | None = None             # the new wording; none deletes the item
    kind: str | None = None             # for a new item: told, decided, open or shared


@app.get("/api/conversation-summary")
async def get_conversation_summary(session_id: str = Query(...), current_user = Depends(get_current_user)):
    """This conversation's summary of its older messages: what the person can read, edit, compact or clear."""
    return await asyncio.to_thread(conversation_summary_utils.page_view, get_db(), current_user.get("sub"), session_id.strip())


@app.patch("/api/conversation-summary")
async def edit_conversation_summary(edit: ConversationSummaryEdit, session_id: str = Query(...), current_user = Depends(get_member_user)):
    username = current_user.get("sub")
    view = await asyncio.to_thread(
        conversation_summary_utils.edit_item, get_db(), username, session_id.strip(), edit.item_id.strip(), edit.text, datetime.now(timezone.utc), kind=(edit.kind or "").strip() or None,
    )
    if view is None:
        raise HTTPException(status_code=404, detail="That item was not found, or the text was empty.")
    await asyncio.to_thread(record_turn_counts, {"convsum_person_edits": 1})
    return await asyncio.to_thread(conversation_summary_utils.page_view, get_db(), username, session_id.strip())


@app.delete("/api/conversation-summary")
async def clear_conversation_summary(session_id: str = Query(...), current_user = Depends(get_member_user)):
    username = current_user.get("sub")
    await asyncio.to_thread(conversation_summary_utils.clear, get_db(), username, session_id.strip())
    return {"status": "cleared"}


@app.post("/api/conversation-summary/compact")
async def compact_conversation_summary(session_id: str = Query(...), current_user = Depends(get_current_user)):
    """Folds the older part of this conversation into its summary now, whatever the size (the person's own request, like /compact)."""
    username, session_id = current_user.get("sub"), session_id.strip()
    if is_guest_username(username):
        raise HTTPException(status_code=403, detail="Summaries are kept for signed-in accounts.")
    history_key = f"{username}::{session_id}"
    if history_key not in chat_sessions:
        chat_sessions[history_key] = await asyncio.to_thread(load_session_messages, username, session_id)
    else:
        await asyncio.to_thread(sync_session_messages, username, session_id, chat_sessions[history_key])
    outcome = await conversation_summary_utils.capture(username, session_id, chat_sessions[history_key], force=True)
    return {**(await asyncio.to_thread(conversation_summary_utils.page_view, get_db(), username, session_id)), "compacted": bool(outcome["ran"] or outcome["folded"])}


@app.get("/api/write-ups")
async def list_write_ups(current_user = Depends(get_current_user)):
    """What Sonic looked into on its own, and what came of the last look."""
    username = _tasks_user(current_user)
    return await asyncio.to_thread(write_ups_utils.page, _tasks_db_or_503(), username)


@app.post("/api/write-ups/{write_up_id}/opened")
async def open_write_up(write_up_id: str, current_user = Depends(get_member_user)):
    username = _tasks_user(current_user)
    await asyncio.to_thread(write_ups_utils.mark_opened, _tasks_db_or_503(), username, write_up_id)
    return {"status": "ok"}


@app.delete("/api/write-ups/{write_up_id}")
async def delete_write_up(write_up_id: str, current_user = Depends(get_member_user)):
    username = _tasks_user(current_user)
    if not await asyncio.to_thread(write_ups_utils.delete, _tasks_db_or_503(), username, write_up_id):
        raise HTTPException(status_code=404, detail="That write-up isn't there.")
    return {"status": "deleted", "id": write_up_id}


@app.get("/api/reading-shelf")
async def get_public_reading_shelf(current_user = Depends(get_current_user)):
    """What Sonic has read (backend/utils/reading_shelf.py public_view): the live items only, read-only, for any signed-in person. The shelf is Sonic's own, shared by everyone."""
    return await asyncio.to_thread(shelf_utils.public_view, _admin_db())


class ShelfReflectionDecision(BaseModel):
    action: str                         # "approve", "edit" or "remove"
    text: str | None = None             # the wording to approve or save, when the admin changed it


class ShelfRemoveRequest(BaseModel):
    block_source: bool = False


@app.get("/api/admin/reading-shelf")
async def get_reading_shelf(admin = Depends(require_global_admin)):
    """Everything on Sonic's reading shelf (backend/utils/reading_shelf.py), newest first, with the sources that are blocked. Global_Admins only."""
    return await asyncio.to_thread(shelf_utils.admin_view, _admin_db())


@app.post("/api/admin/reading-shelf/reflect")
async def write_reading_shelf_reflections(admin = Depends(require_global_admin)):
    """Writes a PENDING reflection (what a piece could mean for a system like Sonic) for shelf items that have none, a few at a time. Nothing is said to anyone until it is approved."""
    from backend.models.models import lite_llm_deep as shelf_reflection_llm
    from backend.utils import shelf_reflections

    db = _admin_db()
    items = await asyncio.to_thread(shelf_utils.live_items, db)
    result = await shelf_reflections.write_missing(db, shelf_utils.COLLECTION, items, shelf_reflection_llm.ainvoke)
    return {"result": result, **(await asyncio.to_thread(shelf_utils.admin_view, db))}


@app.post("/api/admin/reading-shelf/{key}/reflection")
async def decide_reading_shelf_reflection(key: str, payload: ShelfReflectionDecision, admin = Depends(require_global_admin)):
    """An admin's decision on one item's reflection: approve it (optionally with their own wording), edit it, or remove it for good."""
    from backend.utils import shelf_reflections

    db = _admin_db()
    outcome = await asyncio.to_thread(shelf_reflections.decide, db, shelf_utils.COLLECTION, key, payload.action, admin.get("sub"), payload.text)
    if not outcome["ok"]:
        raise HTTPException(status_code=400, detail=outcome["problem"])
    logger.info("[shelf] an admin decided on a reflection (%s).", payload.action if payload.action in ("approve", "edit", "remove") else "unknown")
    return await asyncio.to_thread(shelf_utils.admin_view, db)


@app.post("/api/admin/reading-shelf/{key}/remove")
async def remove_reading_shelf_item(key: str, payload: ShelfRemoveRequest, admin = Depends(require_global_admin)):
    """Takes one item off the shelf for good (it stays as a tombstone so the page is never read again). With block_source, the site is blocked too."""
    db = _admin_db()
    if not await asyncio.to_thread(shelf_utils.remove_item, db, key, admin.get("sub"), payload.block_source):
        raise HTTPException(status_code=404, detail="No such item.")
    logger.info("[shelf] an admin removed an item%s.", " and blocked its source" if payload.block_source else "")
    return await asyncio.to_thread(shelf_utils.admin_view, db)


@app.delete("/api/admin/reading-shelf/blocked/{domain}")
async def unblock_reading_shelf_source(domain: str, admin = Depends(require_global_admin)):
    """Lets a blocked site be read again (items already removed stay removed)."""
    db = _admin_db()
    await asyncio.to_thread(shelf_utils.unblock_domain, db, domain)
    return await asyncio.to_thread(shelf_utils.admin_view, db)


@app.post("/api/admin/reading-shelf/refresh")
async def refresh_reading_shelf(admin = Depends(require_global_admin)):
    """Runs one search now instead of waiting for the interval: one search, up to a few page reads and two small model calls."""
    from backend.models.models import lite_llm as shelf_llm, lite_llm_deep as shelf_reflection_llm

    shelf_refresh.set_reflection_model(shelf_reflection_llm.ainvoke)
    db = _admin_db()
    result = await shelf_refresh.refresh_shelf(db, shelf_llm.ainvoke, force=True)
    return {"result": result, **(await asyncio.to_thread(shelf_utils.admin_view, db))}


@app.get("/api/admin/knowledge")
async def get_learned_knowledge(admin = Depends(require_global_admin)):
    """Sonic's own knowledge base (backend/utils/knowledge_base.py): the cards waiting for approval and the live ones, with the limits. Global_Admins only."""
    return await asyncio.to_thread(knowledge_base_utils.admin_view, _admin_db())


@app.post("/api/admin/knowledge/candidates/{key}/learn")
async def learn_knowledge_candidate(key: str, admin = Depends(require_global_admin)):
    """An admin says Learn on a page Sonic read on its own (backend/utils/kb_candidates.py): the page is fetched and a card written, which then WAITS for approval like any other. 400 with the reason when it cannot be learned."""
    from backend.models.models import lite_llm as card_llm
    from backend.services import knowledge_cards

    db = _admin_db()
    outcome = await knowledge_cards.learn_candidate(db, key, card_llm.ainvoke, admin_name=str(admin.get("sub") or "admin"))
    if not outcome["ok"]:
        raise HTTPException(status_code=400, detail=outcome["message"])
    logger.info("[knowledge base] an admin learned a candidate page.")
    return await asyncio.to_thread(knowledge_base_utils.admin_view, db)


@app.post("/api/admin/knowledge/candidates/{key}/dismiss")
async def dismiss_knowledge_candidate(key: str, admin = Depends(require_global_admin)):
    """Turns a candidate page away without fetching it; it is not suggested again for a while."""
    from backend.utils import kb_candidates

    db = _admin_db()
    if not await asyncio.to_thread(kb_candidates.dismiss, db, key):
        raise HTTPException(status_code=404, detail="No such candidate page.")
    logger.info("[knowledge base] an admin dismissed a candidate page.")
    return await asyncio.to_thread(knowledge_base_utils.admin_view, db)


@app.post("/api/admin/knowledge/{key}/approve")
async def approve_learned_knowledge(key: str, admin = Depends(require_global_admin)):
    """Approves a waiting card: it is embedded and everyone's Sonic can read it from now on. If the ceiling is reached, the card least worth keeping is evicted to make room."""
    from backend.utils.embedding_utils import embed_text

    db = _admin_db()
    outcome = await asyncio.to_thread(knowledge_base_utils.approve, db, key, embed_text, str(admin.get("sub") or "admin"))
    if not outcome["ok"]:
        raise HTTPException(status_code=400, detail=outcome["problem"])
    logger.info("[knowledge base] an admin approved a card.")
    return await asyncio.to_thread(knowledge_base_utils.admin_view, db)


@app.post("/api/admin/knowledge/{key}/reject")
async def reject_learned_knowledge(key: str, admin = Depends(require_global_admin)):
    """Turns a waiting card away. The page is not proposed again."""
    db = _admin_db()
    if not await asyncio.to_thread(knowledge_base_utils.reject, db, key):
        raise HTTPException(status_code=404, detail="No such waiting card.")
    logger.info("[knowledge base] an admin rejected a card.")
    return await asyncio.to_thread(knowledge_base_utils.admin_view, db)


@app.post("/api/admin/knowledge/{key}/remove")
async def remove_learned_knowledge(key: str, admin = Depends(require_global_admin)):
    """Takes a live card out for good (its text and vector are deleted). The page is not proposed again."""
    db = _admin_db()
    if not await asyncio.to_thread(knowledge_base_utils.remove, db, key):
        raise HTTPException(status_code=404, detail="No such card.")
    logger.info("[knowledge base] an admin removed a card.")
    return await asyncio.to_thread(knowledge_base_utils.admin_view, db)
