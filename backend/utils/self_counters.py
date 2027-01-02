"""Aggregate counters about how Sonic itself is behaving: the raw material for a grounded picture of its own
tendencies (see backend/components/sonic_profile.py for who it is; this is what it measurably does).

One document per day, `{"day": "2026-10-07", "counts": {"turns_total": 41, "revised_identity": 2, ...}}`, updated
with a single `$inc` per turn. By construction it cannot hold anything about a person or a conversation:

- there is no user id, session id or text field anywhere in it;
- a count is only ever recorded under a key from a fixed list (below), so a model-written tag or any free text
  is dropped or mapped to "other" before it gets near the database.

Read it back with:

    python -m backend.utils.self_counters             # the last 7 days, against the 7 before
    python -m backend.utils.self_counters --days 30
"""
import argparse
import datetime
import logging
from datetime import timezone
from typing import Any, Dict, Iterable, Optional

logger = logging.getLogger("SASS Logger")

COUNTERS_COLLECTION = "sonic_counters"
RETENTION_SECONDS = 400 * 24 * 3600
_index_ready = False

# What the key groups may contain. Anything else is dropped (or, for the reward tag, mapped to "other").
ROUTES = ("kb_strict", "kb_open", "web", "tool_output", "conversational")
REVISION_KINDS = ("safety", "emotional", "identity", "encouragement", "closing")
REWARD_TAGS = ("hallucination", "incorrect_filter", "formatting", "incomplete", "other")
FAILURE_KINDS = ("quota", "overloaded", "other")
from backend.components.sonic_leanings import LEANINGS  # noqa: E402  (plain data)
from backend.components.sonic_people_notes import NOTES as PEOPLE_NOTES  # noqa: E402  (plain data)
from backend.components.sonic_voice_examples import EXAMPLES as VOICE_EXAMPLES  # noqa: E402  (plain data)
from backend.components.sonic_situation_facts import FACTS as SITUATION_FACTS  # noqa: E402  (plain data)
from backend.components.sonic_shapes import SHAPES as SHAPE_STORIES  # noqa: E402  (plain data)
from backend.components.sonic_jokes import JOKES  # noqa: E402  (plain data)
from backend.utils.revision_reasons import REASONS as REVISION_REASONS  # noqa: E402  (a plain tuple of names; that module imports nothing)
from backend.utils.feeling_questions import KINDS as FEELING_KINDS  # noqa: E402  (a plain tuple of names; that module imports nothing from here)
from backend.utils.code_plan import PLAN_STOP_REASONS  # noqa: E402  (a plain tuple of names)
from backend.utils.reading_waste import OPENING_KINDS, ORIENT_RANKS  # noqa: E402  (plain tuples of names)

_GROUPS: Dict[str, tuple] = {
    "route": ROUTES,
    "revised": REVISION_KINDS,
    # Why a reply was rewritten, as one word (backend/utils/revision_reasons.py): the emotional check's tag, or what an identity rewrite was about. Counts only.
    "revised_reason": REVISION_REASONS,
    # Replies checked and rewritten, by the mood read this turn (2026-11-23: "most replies in a distressed state get rewritten" could not be checked, the counts had no mood). Counts only.
    "fit_checked_mood": ("distressed", "low", "frustrated", "other"),
    "revised_mood": ("distressed", "low", "frustrated", "other"),
    # How many earlier-conversation notes a conversational turn recalled (backend/services/memory_search.py; 2026-11-23 there was no count, and every turn was getting three). Counts only.
    "notes_recalled": ("none", "one", "two", "three"),
    "tool_turn_notes": ("none", "one", "two", "three"),
    "reward_failed": REWARD_TAGS,
    "turn_failed": FAILURE_KINDS,
    # Questions about Sonic's own feelings, by kind, and the identity rewrites on turns with and without one (backend/utils/feeling_questions.py).
    "feeling_asked": FEELING_KINDS,
    # Which working leanings were put in a tool turn's prompt (backend/utils/leanings.py): one count per entry, so one that never matches can be reworded or removed.
    "leaning_used": tuple(entry["id"] for entry in LEANINGS),
    # Which people notes were put in a reply's prompt (backend/utils/people_notes.py): one count per note, so one that never matches can be reworded or removed.
    "people_note_used": tuple(note["id"] for note in PEOPLE_NOTES),
    # Which voice examples were put in a reply's prompt (backend/utils/voice_examples.py): one count per example, so one that never matches can be reworded or removed.
    "voice_example_used": tuple(example["id"] for example in VOICE_EXAMPLES),
    # Which reviewed situation facts were put in a reply's prompt (backend/utils/situation_facts.py): one count per fact, so one that never matches can be reworded or removed.
    "situation_fact_used": tuple(fact["id"] for fact in SITUATION_FACTS),
    # Which reviewed shape story was put in a reply's prompt (backend/utils/shape_stories.py): one count per shape, so one that never matches, or is never used, can be reworded or removed.
    "shape_story_used": tuple(shape["id"] for shape in SHAPE_STORIES),
    # Which approved joke was placed in a reply (backend/utils/jokes.py): one count per joke, so one that never fires, or is rated down, can be reworded or removed.
    "joke_used": tuple(joke["id"] for joke in JOKES),
    # What happened after a reply that used a leaning (backend/utils/leanings.py): a message followed, it read as pushback, it praised, or the turn hit its step limit. Evidence of which leanings earn their place, never a target.
    "leaning_followed": tuple(entry["id"] for entry in LEANINGS),
    "leaning_pushback": tuple(entry["id"] for entry in LEANINGS),
    "leaning_praise": tuple(entry["id"] for entry in LEANINGS),
    "leaning_capped": tuple(entry["id"] for entry in LEANINGS),
    "feeling_revised": FEELING_KINDS + ("other",),
    # Why maybe_open_conversation (backend/utils/initiation.py) declined to open a conversation: one count per reason, and no_anchor for nothing to follow up on.
    # Why a turn carrying out an approved plan ended (backend/utils/code_plan.py PLAN_STOP_REASONS): one count per reason, "plan_done" being the only good one.
    "code_plan_stop": PLAN_STOP_REASONS,
    # How a coding turn's loop began, and the same for turns that were given the "where to look" block; where the best edited file ranked in that block (backend/utils/reading_waste.py).
    "loop_open": OPENING_KINDS,
    "loop_open_block": OPENING_KINDS,
    "orient_rank": ORIENT_RANKS,
    # The loop step the first edit proposal was made at (backend/utils/loop_rhythm.py), and how big a coding turn's biggest prompt was (backend/utils/code_outcomes.py).
    "code_first_edit_at": ("very_early", "early", "late", "very_late"),
    "code_ctx_peak": ("small", "medium", "large", "huge"),
    # Why a plan whose time had passed was not asked about (backend/utils/follow_ups.py): once per plan and reason.
    "follow_up_skipped": ("reach_none", "low_power", "recent_risk", "cap", "turn_running", "new_thread", "already_waiting", "recent_activity", "unknown_gap", "already_mentioned", "no_shelf_match", "stale"),
    # Why no research write-up was looked for (backend/services/write_up_service.py): once per day and reason.
    "write_up_skipped": ("resting", "week_full", "quiet", "nothing_new", "no_budget", "offers_off"),
    "initiation_refused": ("guest", "disabled", "recent_risk", "ignored", "too_soon", "new_thread", "already_waiting", "recent_activity", "unknown_gap", "no_anchor", "opener_off", "reach_none", "low_power"),
    # Why a turn brought nothing up on Sonic's own (backend/utils/proactive_gates.py): the first thing that held it back, or "nothing_matched" when every gate was open and nothing overlapped.
    # The account card the shared guest was shown under a reply (backend/utils/guest_nudge.py): which feature their message asked for. Counts only.
    "guest_nudge": ("checks", "fix", "tidy", "memory"),
    # Which sign-up button a guest pressed, and how many of their free turns they had used that day (backend/utils/guest_signup.py SOURCES and BUCKETS; counts only).
    "guest_signup": ("banner", "limit", "demo_diff", "card_checks", "card_fix", "card_tidy", "card_memory", "nudge_checks", "nudge_fix", "nudge_tidy", "nudge_memory"),
    "guest_signup_after": ("none", "one_or_two", "three_to_five", "six_plus"),
    # A signed-in person's first steps to value, once each (backend/utils/activation.py EVENTS), and which new-account welcome card was pressed (KINDS); counts only.
    "activation": ("folder", "applied", "memory", "runner", "document"),
    "welcome_card": ("demo", "remember", "runner", "document"),
    # Which voice wrote each reply and why (backend/utils/reply_tier.py REASONS; counts only): lite_setting and auto_plain are lite replies, the rest stayed on the standard voice.
    "reply_tier": ("standard_setting", "lite_setting", "haiku_setting", "auto_plain", "not_offered", "safety", "safety_haiku", "emotional", "checkin", "companion", "identity", "frustration"),
    "proactive_quiet": ("guest", "risk", "closing", "energy", "route", "rate_limit", "nothing_matched"),
    # The welcome goal by kind of offer (backend/utils/offer_response.py KINDS): what Sonic brought up on its own, and whether the next message picked it up. Counts only.
    "offer_made_kind": ("lull", "opener", "open_loop", "picture", "clarify", "checkin", "step_back", "edit_landing"),
    "offer_taken_kind": ("lull", "opener", "open_loop", "picture", "clarify", "checkin", "step_back", "edit_landing"),
    "offer_passed_kind": ("lull", "opener", "open_loop", "picture", "clarify", "checkin", "step_back", "edit_landing"),
    # What an emotional turn was doing beside its mood, read by fixed patterns (backend/utils/message_doing.py KINDS). Counts only.
    "doing": ("joking", "winding_down", "asking", "news"),
    # How much each turn mattered, whatever model wrote it (backend/utils/reply_tier.py STAKES, plus "none" for a plain turn): sizes the turns a stronger reply voice would be spent on. Counts only.
    "reply_stakes": ("safety", "emotional", "checkin", "companion", "identity", "frustration", "none"),
}
_PLAIN_KEYS = ("turns_total", "self_model_used", "experience_captured", "experience_capture_merged", "experience_capture_invalid", "experience_offered", "experience_cited", "native_runs", "native_calls", "memory_mentioned_facts", "after_ladder_stay", "after_ladder_next_hour", "after_ladder_together", "after_ladder_lightness", "memory_earlier_facts", "memory_carried_facts", "code_thinking_turns", "tool_turn_as_chat", "native_cache_expired_shrinks", "native_cache_expired_chars", "native_chars_sent", "native_chars_results", "native_chars_instructions", "native_chars_tools", "native_chars_preferences", "native_chars_architecture", "native_chars_memory", "native_chars_history", "native_chars_leanings", "leaning_turns", "native_chars_environment", "native_chars_request", "code_plan_turns", "code_plan_exec_tool_steps", "code_plan_exec_early", "code_plan_fed_next", "code_plan_turn_cap_hit", "code_plan_submitted", "code_plan_invalid", "code_plan_approved", "code_plan_cancelled", "code_plan_stalled", "code_plan_halted", "code_plan_marked_done", "claim_unproven", "claim_sent_back", "claim_edit_unbacked", "claim_denial_dropped", "claim_self_denial_replaced", "edit_turn_correction", "code_plan_exec_turns", "code_plan_exec_cap_hit", "code_plan_exec_edited", "code_plan_steps_done", "code_plan_prefetched", "code_plan_deviation", "code_pushback", "code_frustrated", "code_proposals", "code_proposal_rework", "code_edit_calls", "code_edit_errors", "code_test_runs", "code_edit_applied", "code_edit_declined", "code_edit_undone", "code_edit_applied_small", "code_edit_applied_large", "code_edit_declined_small", "code_edit_declined_large", "code_edit_undone_small", "code_edit_undone_large", "working_notes_updated", "working_notes_item_added", "working_notes_item_dropped", "working_notes_injected", "working_notes_chat_read", "reply_fit_checked", "reward_evaluated", "relatable_offered", "self_mention", "observations_injected", "observations_used", "experience_placed", "relatable_placed", "take_offered", "corrections_carried", "goal_guard_shown", "care_pause_shown", "timeline_shown", "vague_fact_skipped", "hear_you_held", "shared_moment_offered", "shared_moment_used", "moment_capture_asked", "moment_capture_proposed", "moment_capture_refused", "code_plan_step_closed", "code_cross_file_refused", "code_cross_file_overridden", "code_after_edit_check_run", "code_after_edit_check_failed", "code_after_edit_check_suggested", "code_after_edit_check_held", "reply_bans_shown", "notes_standout_held", "notes_second_look", "notes_second_look_kept", "low_move_push_back", "low_move_pattern", "low_move_company", "support_choice_offered", "support_choice_listen", "support_choice_advice", "support_choice_fix", "support_mode_applied", "support_card_none", "support_card_moved_on", "support_card_stopped","encouragement_offered", "open_loop_captured", "open_loop_offered", "open_loop_resolved", "callback_offered", "callback_used", "self_history_offered", "initiation_offered", "initiation_fallback", "initiation_answered", "initiation_interest_offered", "initiation_interest_answered", "duration_offered", "curiosity_offered", "curiosity_taken", "shelf_offered", "shelf_taken", "shelf_listed", "finding_selected", "lean_offered", "guardrail_applied", "routines_offered", "page_asked", "page_written", "reply_cut_short", "page_checked", "page_check_problem", "page_check_failed", "followups_offered", "task_results_offered", "meeting_turns", "headsup_offered", "clarify_noted", "clarify_asked", "clarify_answered", "memory_note_dropped", "memory_note_trimmed", "status_offered", "offer_made", "offer_taken", "offer_passed", "offer_held_back", "code_turns", "code_cap_hit", "code_edited", "code_verified", "code_followed", "code_redo", "github_notice_run_failed", "github_notice_review", "github_notice_resolved", "github_notice_comment", "github_watch_ended", "github_investigate_started", "github_investigate_refused")
# The rhythm of a coding turn (backend/utils/loop_rhythm.py): turns it was followed on, turns that acted at all, reads before the first act (summed), edits applied, applied edits checked in the next
# step, and reading-streak notices shown. Counts only.
RHYTHM_KEYS = ("code_rhythm_turns", "code_rhythm_acted_turns", "code_rhythm_reads_before_first_act", "code_rhythm_applies", "code_rhythm_applies_checked", "code_rhythm_streak_notices")
# Attached recordings listened to (backend/utils/music_listen.py): listened, too large to send, and failed. Counts only, never a file or a note.
MUSIC_KEYS = ("music_listened", "music_listen_too_big", "music_listen_failed")
# Sonic's place tools (backend/services/maps_tools.py): turns that were given them, calls of each, and calls that came back as errors. Counts only: no place, no query, no person.
MAPS_KEYS = ("maps_turns", "maps_find_places", "maps_travel_times", "maps_errors")
# How much of a coding turn's reading was the right material (backend/utils/reading_waste.py): turns that read, distinct files read, re-reads, searches and empty ones, whole-tree listings, find_file calls, and
# in turns where an edit was applied: how many files were read and how many of those were the ones edited. Counts only.
READING_KEYS = ("reading_turns", "reading_multi_reads", "reading_files_read", "reading_rereads", "reading_searches", "reading_empty_searches", "reading_tree_listings", "reading_find_files", "reading_edit_turns",
                "reading_edit_turn_files_read", "reading_edit_turn_files_used", "reading_top_reads", "reading_window_reads",
                # Turns given the "where to look" block (backend/utils/orientation.py): how many, how many read, whether the first read was one of its files, edit turns, and reads / the step of the first
                # edit for those turns (to set against all turns). Prompt size of coding turns: turns, input and cached tokens, calls over 100K.
                "orient_turns", "orient_read_turns", "orient_first_read_in_block", "orient_edit_turns", "orient_acted_turns", "orient_reads_before_first_act", "orient_first_edit_turns", "orient_first_edit_steps",
                "code_first_edit_turns", "code_first_edit_steps", "code_ctx_turns", "code_ctx_input", "code_ctx_cached", "code_ctx_calls_huge")
# Turns that were given the connected folder's own guidance file (backend/utils/project_guidance.py).
GUIDANCE_KEYS = ("project_guidance_turns",)
# A saved plan changed because they said it moved or was cancelled (backend/utils/plan_changes.py): rewritten with the new day, removed, and turns where the model was asked and changed nothing.
PLAN_CHANGE_KEYS = ("plan_change_updated", "plan_change_cancelled", "plan_change_unchanged")
# Combos in a coding turn (backend/utils/combo.py): turns where an action landed, actions that landed, steps handed back for them, checks that failed in a new way, times the chain dropped (a step with no
# landed action), turns that hit the per-turn ceiling, and turns that chained three or more steps. Counts only.
COMBO_KEYS = ("combo_turns", "combo_hits", "combo_steps_granted", "combo_failed_checks", "combo_drops", "combo_ceiling_hit", "combo_long",
              # Turns that landed an action and still ran out of steps, and of those the ones whose last step was a hit (the chain was alive: more steps per hit would have helped).
              "combo_limit_turns", "combo_limit_alive",
              # Second readings of an applied change (backend/utils/diff_review.py): how many ran, and how many found something blocking (and so gave steps back).
              "review_runs", "review_blocked",
              # The plan-end reading by Sonnet (the same module, PLAN_REVIEW_PROMPT): how many ran, and how many found something blocking.
              "plan_review_runs", "plan_review_blocked")
# Lessons for the project's guidance file (backend/utils/lesson_proposals.py): turns that were told they could propose one, and proposals that touched the guidance file. Counts only.
LESSON_KEYS = ("lesson_offered", "guidance_edit_proposed")
# Apply or Decline pressed when no turn was waiting for it (backend/services/local_edit_decisions.py why_no_waiter): the stream was cut while the turn waited, the wait timed out, the proposal was already answered,
# or this process never held it (another instance, a restart). Counts only.
APPLY_WAIT_KEYS = ("apply_no_waiter_cancelled", "apply_no_waiter_timeout", "apply_no_waiter_decided", "apply_no_waiter_not_here", "apply_no_waiter_typed")
# The conversation summary (backend/utils/conversation_summary.py): messages that said Sonic should already know something ("I already told you"), and the same inside a conversation that had a
# summary in force; turns that had one and the characters it added to their prompts; folds (and the ones the person asked for), items kept and thrown out by the checks, and edits by the person. Counts only.
CONVSUM_KEYS = ("convsum_forgot", "convsum_forgot_summarized", "convsum_summarized_turns", "convsum_chars_injected", "convsum_folds", "convsum_manual_folds", "convsum_item_added", "convsum_item_dropped",
                "convsum_person_edits")
# Looking at the person's own pages through their runner (backend/utils/runner_jobs.py, runner/): servers started and ones that did not come up, looks made, looks inside a preview session (no click),
# looks where a problem showed (horizontal overflow or console errors), and looks that failed. Counts only: no address, page or picture.
LOOK_KEYS = ("server_started", "server_failed", "look_done", "look_in_preview", "look_problem_seen", "look_failed", "look_not_run", "look_with_steps", "look_step_failed")
# The cloud page-driving tools run on the native engine (backend/services/native_tools.py, native_loop.py): calls of each. Counts only: no address, page or text.
BROWSER_KEYS = ("browser_navigate_native", "browser_read_native", "browser_click_native", "browser_type_native", "browser_screenshot_native")
# The person's Browser pane (backend/services/browser_pane.py): panes opened, closed by the idle timer or the time limit, Sonic's reads and loads there, and turns kept out of memory because they
# read the pane without being asked to remember. Counts only: no address, page or text.
PANE_KEYS = ("pane_opened", "pane_closed_idle", "pane_closed_time_limit", "pane_read", "pane_read_failed", "pane_go", "pane_turn_not_remembered")
# The admin datastore query on the native engine (backend/services/native_tools.py, native_loop.py): calls made. Counts only: no query, collection or result.
MONGO_KEYS = ("run_mongo_query_native",)
# Sonic's own knowledge base (backend/utils/knowledge_base.py), counts only: pages proposed and refused, cards approved / rejected / removed, cards pushed out by the ceiling or by age, searches (and the ones
# that found nothing), and cards returned to the model, which is what eviction reads.
KB_KEYS = ("kb_proposed", "kb_proposal_refused", "kb_approved", "kb_rejected", "kb_removed", "kb_evicted", "kb_expired", "kb_searches", "kb_search_empty", "kb_card_used",
           "kb_candidate_seen", "kb_candidate_repeat", "kb_candidate_skipped", "kb_candidate_learned", "kb_candidate_dismissed")
# The admin's test runs on the native engine (run_repo_tests, run_snippet): calls made. Counts only: no command, code or result.
CI_KEYS = ("run_repo_tests_native", "run_snippet_native")
# Final answers the native loop sent back once, by which check (backend/utils/answer_checks.py): a capability denied while the tool was offered, a diff that no real read backed, code with nothing real read. Counts only.
# Choice cards (backend/services/choice_cards.py): asks, and how each was answered or refused. Counts only: no question, option or answer.
CHOICE_KEYS = ("choice_asked", "choice_picked", "choice_other", "choice_timeout", "choice_refused")
# The file pane (backend/utils/file_view.py, the show_file tool): a file Sonic put in the pane, and a call that was refused (a path that is not a safe, shown, existing file). Counts only: no path.
FILE_PANE_KEYS = ("file_shown", "file_show_refused")
# How a tool turn ended and what its last step looked like (backend/utils/loop_progress.py): ran out of steps while still finding things, ran out going in circles, answered on its own, repeated itself.
PROGRESS_KEYS = ("turn_end_answered", "turn_end_ran_out_progress", "turn_end_ran_out_lost", "turn_end_looped", "turn_end_stopped_early", "last_step_progressing", "last_step_stalled")
# An answer that handed the next step back (offered to carry on, or told the person to run it themselves) with steps left, and was sent back once to do it (backend/utils/handback_check.py); and, per coding turn
# with a folder, whether the turn could run checks itself or had no test runner.
ANSWER_CHECK_KEYS = ("answer_sent_back_denial", "answer_sent_back_diff", "answer_sent_back_no_read", "answer_sent_back_handback_offer", "answer_sent_back_handback_verify", "answer_sent_back_handback_failed", "answer_sent_back_handback_unfinished", "answer_sent_back_handback_choice")
VERIFY_KEYS = ("coding_turns_can_verify", "coding_turns_no_runner")
# Plan turns where the model answered with a step left: told once to carry on (free), and the second opinions the next tier up gave when a lite model was stuck (backend/utils/advisor.py), by what it was stuck on (an early answer, a third identical call, no proposal for a change, a reading streak, a check failing twice), and the ones that failed. Counts only.
ADVISOR_KEYS = ("keep_going_sent_back", "advisor_early_answer", "advisor_repeat", "advisor_no_proposal", "advisor_reading_streak", "advisor_failing_check", "advisor_handback", "advisor_failed")
# Which model read each turn's routing and risk (agent_workflow.reasoner_node via models.reasoner_llm_for): Claude Haiku for a person whose base model is Haiku or Auto, the Gemini lite model for everyone else. Counts only.
REASONER_KEYS = ("reasoner_on_haiku", "reasoner_on_lite")
# The private note written before a reply to someone who is hurting (backend/utils/substance_note.py, off unless SUBSTANCE_NOTE=on): notes asked for, notes that came back empty or unusable, notes put in the prompt, and notes that
# carried something the person said earlier. Counts only.
# Replies that were shown a reviewed situation fact (backend/utils/situation_facts.py): a share of turns_total. Counts only.
SUBSTANCE_KEYS = ("substance_note_asked", "substance_note_empty", "substance_note_used", "substance_note_earlier", "situation_facts_offered", "shape_stories_offered", "shape_stories_cited", "jokes_placed")
# A runner sending a project's files so Sonic can read them (backend/utils/runner_files.py): batches taken, batches refused (nobody had asked, or the project is not the runner's), and batches that failed. Counts only.
# Notes the record's pattern templates wrote from a finished day's counters (backend/utils/pattern_notes.py), and days a template would have written one but the weekly cap held it back. Counts only.
PATTERN_KEYS = ("pattern_note_written", "pattern_note_capped")
RUNNER_FILES_KEYS = ("runner_files_ok", "runner_files_refused", "runner_files_failed")
# Step lists Sonic put on a card for the person to run themselves (backend/utils/command_steps.py): lists shown, steps in them, and lists refused because a step was not allowed. Counts only.
STEPS_KEYS = ("steps_proposed", "steps_in_lists", "steps_refused")
# Relatable lines picked by meaning rather than by a trigger word (backend/utils/relatable_utils.py): a share of relatable_offered, to see whether the meaning match earns its place. Counts only.
PROACTIVE_KEYS = ("relatable_by_meaning",
                  # Replies that were given a people note (backend/utils/people_notes.py): a share of turns_total. Counts only.
                  "people_notes_offered",
                  # Replies that were shown voice examples (backend/utils/voice_examples.py): a share of turns_total. Counts only.
                  "voice_examples_offered",
                  # Later check-ins on a feeling still being carried (backend/utils/emotion_checkin.py): turns that were told to end with one, replies that really did, and on the next message whether the person's
                  # ceiling had eased or they were still low. Counts only.
                  "emotion_checkin_offered", "emotion_checkin_asked", "emotion_checkin_eased", "emotion_checkin_still_low",
                  # Turns where Sonic's own material (its habits, record cases, captures) was allowed although the plain energy tier would have held it: frustration at the work, or a low that eased
                  # (backend/utils/emotion_utils.py own_material_tier). Read against relatable_offered / experience_offered / experience_captured. Counts only.
                  "own_material_opened",
                  # Sonic's own views and what it brings up unasked (2026-11-27). A view was asked for, a reply stated one, a reply handed the question back (backend/utils/view_check.py); a view
                  # kept for the person and one recalled later (own_views.py); an approved stance put in the prompt and really used (stances.py); a take placed unprompted (volunteer.py); an
                  # outcome recorded for the reply before, one that showed a lift, and a turn whose low moves were ordered by them (what_lands.py); the low move "read" (low_moves.py); a reply
                  # written by the capped stronger voice (top_tier.py); and a reply that really used a people note it was shown (people_notes.used). Counts only.
                  "view_asked", "view_stated", "view_handed_back", "own_view_kept", "own_view_recalled", "stance_offered", "stance_used", "volunteer_placed", "lands_recorded", "lands_lift",
                  "lands_ordered", "low_move_read", "reply_top_tier_used", "people_notes_used", "reply_safety_haiku_revised",
                  # A message disputed something said about them (backend/utils/note_fix.py): the card of saved items was shown, or nothing saved looked like the source. Counts only.
                  "dispute_card_shown", "dispute_card_empty",
                  # A same-day follow-up was sent (backend/utils/follow_ups.py). Why one was not is follow_up_skipped_<reason>.
                  "follow_up_sent", "follow_up_check_in_sent", "follow_up_shelf_sent",
                  # Of those, written by the server with no page asking, and later handed to an open page (backend/services/follow_up_schedule.py).
                  "follow_up_scheduled_sent", "follow_up_handed_over", "follow_up_write_up_sent",
                  # Write-ups Sonic makes on its own (backend/services/write_up_service.py).
                  "write_up_written", "write_up_nothing", "write_up_failed", "write_up_opened")
_PLAIN_KEYS = _PLAIN_KEYS + RHYTHM_KEYS + MUSIC_KEYS + MAPS_KEYS + READING_KEYS + GUIDANCE_KEYS + PLAN_CHANGE_KEYS + COMBO_KEYS + LESSON_KEYS + APPLY_WAIT_KEYS + CONVSUM_KEYS + LOOK_KEYS + BROWSER_KEYS + PANE_KEYS + MONGO_KEYS + KB_KEYS + CI_KEYS + CHOICE_KEYS + FILE_PANE_KEYS + PROGRESS_KEYS + ANSWER_CHECK_KEYS + VERIFY_KEYS + ADVISOR_KEYS + REASONER_KEYS + SUBSTANCE_KEYS + RUNNER_FILES_KEYS + PATTERN_KEYS + STEPS_KEYS + PROACTIVE_KEYS
# A model provider refusing Sonic's API key, and accepting it again (backend/utils/provider_health.py). Counted at most once a minute while it lasts: minutes with a refusal, not calls.
PROVIDER_KEYS = ("llm_key_rejected_claude", "llm_key_rejected_openai", "llm_key_recovered_claude", "llm_key_recovered_openai")
_PLAIN_KEYS = _PLAIN_KEYS + PROVIDER_KEYS
# The browser extension (backend/utils/browser_extension.py): a browser connected, a page shared from one, a share that was refused, a shared page used in a message, and such a turn kept out of memory. Counts only.
EXTENSION_KEYS = ("extension_paired", "extension_page_shared", "extension_page_refused", "extension_page_used", "extension_turn_not_remembered",
                  "extension_tab_looked", "extension_tab_missed")          # Sonic reading the tab they let it look at: it saw it, or it did not (backend/services/tab_look.py)
_PLAIN_KEYS = _PLAIN_KEYS + EXTENSION_KEYS
# Lookups Sonic asked their Muse for (backend/services/muse_ask.py): asked, answered with something, answered with nothing to show, failed or dropped, still open when the wait ran out, refused before
# it was saved, and a turn that read Muse's answer kept out of memory. A note to Muse (consult_muse) has its card counted the same way as a letter's: shown, sent (applied), declined, refused before a card,
# failed, not decided in time, or answered by typing. Counts only.
MUSE_KEYS = ("muse_queued", "muse_read_later", "muse_asked", "muse_answered", "muse_empty", "muse_failed", "muse_slow", "muse_refused", "muse_turn_not_remembered",
             "muse_consult_shown", "muse_consult_applied", "muse_consult_declined", "muse_consult_refused", "muse_consult_failed", "muse_consult_timeout", "muse_consult_typed")
_PLAIN_KEYS = _PLAIN_KEYS + MUSE_KEYS
# Sonic and the person's home Sonnet (backend/services/sonnet_consult.py): a message sent, a reply that came, one still not there when the wait ran out, a refusal, the conversation read, a turn kept out of
# memory, and second looks at a change asked for or not possible. Counts only.
SONNET_KEYS = ("sonnet_asked", "sonnet_answered", "sonnet_slow", "sonnet_refused", "sonnet_read", "sonnet_turn_not_remembered", "sonnet_look_asked", "sonnet_look_skipped")
_PLAIN_KEYS = _PLAIN_KEYS + SONNET_KEYS
# The other way round: a question the person had home Sonnet or Muse pass to Sonic (backend/services/peer_ask_service.py): answered, refused at the day's limit, not answered, or turned away in low-power mode.
PEER_ASK_KEYS = tuple(f"{peer}_ask_{outcome}" for peer in ("sonnet", "muse") for outcome in ("answered", "refused", "failed", "budget"))
_PLAIN_KEYS = _PLAIN_KEYS + PEER_ASK_KEYS
# Sonic answering from its check-ins and group chats (backend/utils/agent_talks.py): a reply given the record, and one kept out of memory. Counts only.
_PLAIN_KEYS = _PLAIN_KEYS + ("talks_recalled", "talks_turn_not_remembered", "notes_turn_not_remembered")
# Cloud tasks (backend/services/cloud_task_service.py): the card to start one and how it ended, and the reports sent back or refused. Counts only.
CLOUD_TASK_KEYS = ("cloud_task_shown", "cloud_task_applied", "cloud_task_declined", "cloud_task_failed", "cloud_task_timeout", "cloud_task_refused", "cloud_task_typed", "cloud_report_received", "cloud_report_refused")
_PLAIN_KEYS = _PLAIN_KEYS + CLOUD_TASK_KEYS
CHECKIN_KEYS = ("checkin_offered", "checkin_passed", "checkin_sent", "checkin_reply", "checkin_completed", "checkin_failed", "checkin_no_peer", "checkin_budget", "checkin_lookup_sonic", "checkin_lookup_peer", "peer_code_read", "peer_outside_read", "checkin_peer_opened", "checkin_peer_passed")
# The same for check-ins with their Muse (backend/services/muse_checkin_service.py).
CHECKIN_KEYS = CHECKIN_KEYS + tuple(f"muse_{key}" for key in CHECKIN_KEYS)
_PLAIN_KEYS = _PLAIN_KEYS + CHECKIN_KEYS
# Sonic's turns in check-ins and the shared channel that were shown its own recent chats (backend/utils/checkin_chats.py). A count only.
_PLAIN_KEYS = _PLAIN_KEYS + ("checkin_chats_shown",)
# Reminders at a named time (backend/utils/reminders.py): set, asked for but not settable, removed, posted, posted late, read from the router's rewording (set or not), and posted in words the model wrote. Counts only.
REMINDER_KEYS = ("reminder_set", "reminder_not_set", "reminder_cancelled", "reminder_sent", "reminder_sent_late", "reminder_from_router", "reminder_sent_written")
_PLAIN_KEYS = _PLAIN_KEYS + REMINDER_KEYS

# A check or command run in the background, and how its reply was delivered (backend/services/background_runs.py).
BACKGROUND_RUN_KEYS = ("background_started", "background_delivered", "background_fallback", "background_dropped", "background_moved_itself")
_PLAIN_KEYS = _PLAIN_KEYS + BACKGROUND_RUN_KEYS
# The shared channel (backend/services/agent_channel_service.py): threads someone started, messages, turns passed, chances nobody took, turns that failed, and days skipped. Counts only.
CHANNEL_KEYS = ("channel_started", "channel_said", "channel_passed", "channel_nobody", "channel_failed", "channel_no_peer", "channel_budget", "channel_lookup_sonic", "channel_lookup_peer", "channel_code_read", "channel_outside_read")
_PLAIN_KEYS = _PLAIN_KEYS + CHANNEL_KEYS
# The shared ledger (backend/utils/shared_ledger.py): entries added, replaced and withdrawn, answers to them, and entries the person hid or put back. Counts only.
LEDGER_KEYS = ("ledger_added", "ledger_replaced", "ledger_withdrawn", "ledger_agreed", "ledger_disagreed", "ledger_hidden", "ledger_unhidden")
_PLAIN_KEYS = _PLAIN_KEYS + LEDGER_KEYS
# Sonic's curiosity.md (backend/utils/curiosity_file.py): chat replies told how to note one, lines noted, put in front of it, answered and dropped, and what the person did: deleted, rewrote, opened or held back one, and turned the
# setting for their chats' lines on or off. Counts only.
CURIOSITY_FILE_KEYS = ("curiosity_file_added", "curiosity_file_shown", "curiosity_file_answered", "curiosity_file_dropped", "curiosity_file_deleted", "curiosity_file_edited", "curiosity_file_opened", "curiosity_file_held",
                       "curiosity_file_chats_on", "curiosity_file_chats_off", "curiosity_file_offered", "curiosity_file_asked", "curiosity_file_told")
# The chat lull: the plain question offered, and a leaning offered and passed over.
_PLAIN_KEYS = _PLAIN_KEYS + CURIOSITY_FILE_KEYS + ("curiosity_invited", "lean_ignored")
# Turns where the person had said the conversation is about a project outside the connected repo, so the repo tools were switched off (backend/utils/repo_scope.py). Counts only.
REPO_SCOPE_KEYS = ("repo_scope_outside_turns",)
# Commit, push and pull request on ONE runner card (backend/utils/pr_followup.py): cards shown with a pull request on them, pull requests opened after the push, and ones that could not be (the push worked). Counts only.
COMMIT_PR_KEYS = ("commit_pr_one_card_shown", "commit_pr_one_card_opened", "commit_pr_one_card_failed", "commit_merge_merged", "commit_merge_not_merged")
# Command lines Sonic put on a runner card, by program family (git, a text search, a look at files, the project's tools, other), by class (read, run, change) and `git grep` (backend/utils/cli_use.py). Counts only.
CLI_KEYS = ("cli_prog_git", "cli_prog_search", "cli_prog_look", "cli_prog_tool", "cli_prog_other", "cli_git_grep", "cli_class_read", "cli_class_run", "cli_class_change")
# Requests refused by the per-address rate limit (backend/utils/rate_limit.py), by rule (auth, webhook, guest): one address over its limit, and `_all` for everyone together over the rule's total. Flushed at most once a minute. Counts only.
RATE_LIMIT_KEYS = ("rate_limited_auth", "rate_limited_auth_all", "rate_limited_webhook", "rate_limited_webhook_all", "rate_limited_guest", "rate_limited_guest_all")
# Calendar-change cards (backend/services/change_cards.py): shown, then how each ended (applied, declined, failed, or no press before the wait ran out), and proposals refused before a card was shown. Counts only.
CALENDAR_CHANGE_KEYS = ("calendar_change_shown", "calendar_change_applied", "calendar_change_declined", "calendar_change_failed", "calendar_change_timeout", "calendar_change_refused", "calendar_change_typed")
# The same for Google Doc changes (backend/services/doc_changes_service.py). Counts only.
# The same for watching a pull request (backend/services/pr_watch_service.py). Counts only.
PR_REPLY_KEYS = ("pr_reply_shown", "pr_reply_applied", "pr_reply_declined", "pr_reply_failed", "pr_reply_timeout", "pr_reply_refused", "pr_reply_typed")
PR_RESOLVE_KEYS = ("pr_resolve_shown", "pr_resolve_applied", "pr_resolve_declined", "pr_resolve_failed", "pr_resolve_timeout", "pr_resolve_refused", "pr_resolve_typed")
PR_WATCH_KEYS = ("pr_watch_shown", "pr_watch_applied", "pr_watch_declined", "pr_watch_failed", "pr_watch_timeout", "pr_watch_refused", "pr_watch_typed")
# Sonic's own pull request review (backend/services/pr_review_service.py): reviews run, refused (no Claude for code, no price, no GitHub), failed, partial (the budget ran out), stronger-model reviews, files given a pass,
# findings submitted, shown, dropped because their quote was not in the code, and merged as repeats. Counts only.
# Posting a saved review of a pull request as a GitHub review (a card the person presses Post it on): how each one ended.
PR_OPEN_KEYS = ("pr_open_shown", "pr_open_applied", "pr_open_declined", "pr_open_failed", "pr_open_timeout", "pr_open_refused", "pr_open_typed")
PR_REVIEW_POST_KEYS = ("pr_review_post_shown", "pr_review_post_applied", "pr_review_post_declined", "pr_review_post_failed", "pr_review_post_timeout", "pr_review_post_refused", "pr_review_post_typed")
PR_REVIEW_KEYS = ("pr_review_run", "pr_review_refused", "pr_review_failed", "pr_review_partial", "pr_review_strong", "pr_review_files", "pr_review_findings_submitted", "pr_review_findings_shown", "pr_review_findings_dropped", "pr_review_findings_merged",
                  "pr_review_card_shown", "pr_review_saved", "pr_review_findings_hidden", "pr_review_dismissed", "pr_review_dismiss_undone", "pr_review_working")
# Live A/B picks (backend/utils/ab_picks.py): a second reply offered, why one was not, and how each card ended. Counts only.
AB_PICK_KEYS = ("ab_pick_offered", "ab_pick_dropped_failed", "ab_pick_dropped_cut", "ab_pick_dropped_short", "ab_pick_dropped_alike", "ab_pick_dropped_check", "ab_pick_dropped_capped",
                "ab_pick_first", "ab_pick_second", "ab_pick_neither", "ab_pick_skipped", "ab_pick_no_tap", "ab_pick_moved_on", "ab_pick_stopped",
                "ab_pick_chose_live", "ab_pick_chose_resample", "ab_pick_saved", "ab_pick_unsaved")
# Thumbs kept for training (backend/utils/training_ratings.py): prompt snapshots taken, and each thumb kept or not matched to one. Counts only.
THUMB_KEYS = ("thumb_snapshot_kept", "thumb_snapshot_failed", "thumb_kept_up", "thumb_kept_down", "thumb_unmatched")
DOC_CHANGE_KEYS = ("doc_change_shown", "doc_change_applied", "doc_change_declined", "doc_change_failed", "doc_change_timeout", "doc_change_refused", "doc_change_typed")
# The connected project's own skills (backend/utils/skills.py): coding turns where some were listed, skills loaded with use_skill, and loads that named none the project has. Counts only: a name is never counted.
SKILL_KEYS = ("skill_turns_with_skills", "skill_used", "skill_not_found")
# Tool loops run with one tool list for every call so the prompt cache is read (backend/services/native_loop.py STABLE_CONTINUE_TOOL), and forced endings that used a tool they may not use there and were
# asked again with the narrow list (each such retry is an uncached call: if this grows, the one-list idea is not paying). Counts only.
CACHE_KEYS = ("native_stable_tools", "native_narrow_fallback")
# Recurring struggles (backend/utils/recurring_struggles.py): messages read as upset about one of the person's saved people, the ones that started a new episode (a new sitting), and the ones
# about a person who has become recurring (where a step-back question could later be considered). Counts only: no person, no name, no text.
STRUGGLE_KEYS = ("struggle_turns", "struggle_episodes", "struggle_recurring", "step_back_offered", "step_back_asked", "step_back_pressed", "step_back_deflected", "step_back_engaged")
# Sonic's own folder (backend/utils/sonic_folder.py): changes to memory.md proposed (and those that had to ask because outside text was read), refused, applied, undone, refused as out of date;
# their own edits; the file read, and its start shown with a turn; scratch files written, refused and run (and runs that failed); a project-log change sent to memory.md instead; and a note
# request that saved no memory fact; and notes files (`.sonic/notes/`): cards proposed for one, saved by a press or the setting, and read. Counts only.
FOLDER_KEYS = ("notes_file_proposed", "notes_file_applied", "notes_file_read", "memory_proposed", "memory_proposed_asked", "memory_refused", "memory_read", "memory_top_shown", "memory_applied", "memory_undone", "memory_edited_by_hand", "memory_save_stale",
               "scratch_written", "scratch_refused", "scratch_run", "scratch_run_failed", "project_note_redirected", "note_memory_skipped",
               # Changes Sonic offered without being asked: in a tool turn, and from the look after a plain reply (backend/utils/memory_milestones.py: looks made, cards shown, answers refused).
               "memory_proposed_unasked", "memory_check_run", "memory_check_proposed", "memory_check_refused")
# A short answer where the person usually says more (backend/utils/flat_answer.py): answers to a question about them that were judged, and those found far shorter than their usual. Counts only.
FLAT_KEYS = ("flat_answer_seen", "flat_answer_noted")
# Getting to know them (backend/utils/life_picture.py): weekly looks at their notes, questions Sonic asked by itself, because they invited it, and as a follow-up, answers that picked one up, and passes. Counts only.
PICTURE_KEYS = ("picture_refreshed", "picture_asked", "picture_invited", "picture_followup", "picture_answered", "picture_declined",
                # The list of what it is wondering about them (backend/utils/wonder_list.py): questions added, crossed off, struck by them, and asked about in chat. Counts only.
                "wonder_added", "wonder_crossed", "wonder_dropped", "wonder_asked_about")
# Why a web tool failed, one fixed word each (backend/utils/web_failures.py KEYS: a test holds the two together). Counts only: no address, query or error text.
WEB_FAIL_KEYS = ("web_fail_guard", "web_fail_site_rules", "web_fail_not_configured", "web_fail_search_unavailable", "web_fail_browser_service", "web_fail_not_found", "web_fail_refused", "web_fail_timeout",
                 "web_fail_address", "web_fail_not_a_page", "web_fail_page_action", "web_fail_other")
# find_tabs (backend/services/tabs_service.py): lookups made, answered with a tuning, answered with links only (and the ones where the site refused), and nothing found; a band's list asked for / answered /
# stopped by the daily limit / unreadable; Guitar Pro pages the browser was let onto. Counts only: no song or artist.
# read_url's whole-page search (backend/utils/page_find.py): searches made, and the ones that found nothing. Counts only: no word searched for.
READER_KEYS = ("reader_find", "reader_find_none")
# Research mode (backend/utils/research.py): turns marked Research, the rows they ended with (confirmed against a page opened that turn, or not), pages opened, turns that wrote a plan, and turns with no row at all.
RESEARCH_KEYS = ("research_turns", "research_rows_checked", "research_rows_unconfirmed", "research_pages_opened", "research_planned", "research_no_rows")
# The web-first line (backend/utils/web_first.py): turns flagged for the web only that were told to search first, and those that still used no web tool.
WEB_FIRST_KEYS = ("web_first_nudged", "web_first_still_no_tool")
# Letters to later (backend/utils/letters.py): asked for in a turn (the card shown / pressed / declined / refused / failed / timed out / answered by typing), offered by Sonic (looked at, refused by the code
# checks, proposed), decided on the Memory page, delivered in an opener (and left to expire), and the person's tap on a delivered guess. Counts only: no text, no person.
LETTER_KEYS = ("letter_shown", "letter_applied", "letter_declined", "letter_refused", "letter_failed", "letter_timeout", "letter_typed",
               "letter_capture_asked", "letter_capture_refused", "letter_capture_proposed", "letter_approved", "letter_dismissed",
               "letter_delivered", "letter_expired", "letter_held", "letter_missed", "letter_unsure")
# http_request (backend/services/api_request_service.py): reads made / failed / refused before sending / over the daily limit, requests that had a check fail, and the card for a write
# (shown, sent, declined, failed, timed out, answered by typing, refused). Counts only: no address, header, body or response.
HTTP_KEYS = ("http_read", "http_read_failed", "http_refused", "http_limited", "http_checks_failed", "http_request_shown", "http_request_applied", "http_request_declined", "http_request_failed",
             "http_request_timeout", "http_request_typed", "http_request_refused", "http_secret_used", "http_captured", "api_request_saved", "api_variable_set", "api_saved_refused",
             "http_local_sent", "http_local_failed", "http_local_unavailable")
# Whether applied code changes reached the default branch (backend/utils/edit_landing.py): the coding goal's reward.
LANDING_KEYS = ("edit_landing_recorded", "edit_landing_no_repo", "edit_landing_withdrawn", "edit_landing_check_failed", "edit_landing_kept", "edit_landing_reworked", "edit_landing_dropped",
                "edit_landing_never_shipped", "edit_landing_unjudged", "edit_landing_asked", "edit_landing_not_asked")
TAB_KEYS = ("tabs_looked", "tabs_answered", "tabs_links_only", "tabs_site_refused", "tabs_none_found",
            "tabs_band_asked", "tabs_band_answered", "tabs_band_limited", "tabs_band_unreadable", "tabs_browser_opened")
# Practice tabs (backend/services/practice_tab_service.py): tabs built and checked by code, by kind, ones refused (the arguments could not be used: the writer is told what to change and tries again), ones that
# carried a warning (a stretch, a shift, a note outside the named scale), ones over the per-turn limit, and where code put each in the reply: at its [[tab N]] marker, after the paragraph the marker had followed in the tool agent's answer, added at the end, or already pasted by the
# writer (backend/utils/practice_tab_placement.py). Counts only: no key, no riff, no tab.
PRACTICE_TAB_KEYS = ("practice_tab_sweep", "practice_tab_scale", "practice_tab_arpeggio", "practice_tab_riff", "practice_tab_mix", "practice_tab_solo", "practice_tab_bar_refused", "practice_tab_source_saved", "practice_tab_edited", "practice_tab_edit_stale", "practice_tab_edit_unkept", "practice_tab_shown", "practice_tab_refused", "practice_tab_warned", "practice_tab_limit",
                     "practice_tab_at_marker", "practice_tab_anchored", "practice_tab_appended", "practice_tab_already_there", "practice_tab_saved", "practice_tab_save_failed", "practice_tab_turn_checked", "practice_tab_turn_flagged")
_PLAIN_KEYS = _PLAIN_KEYS + PRACTICE_TAB_KEYS + REPO_SCOPE_KEYS + COMMIT_PR_KEYS + CLI_KEYS + RATE_LIMIT_KEYS + CALENDAR_CHANGE_KEYS + DOC_CHANGE_KEYS + AB_PICK_KEYS + THUMB_KEYS + PR_WATCH_KEYS + PR_REPLY_KEYS + PR_RESOLVE_KEYS + PR_REVIEW_KEYS + PR_REVIEW_POST_KEYS + PR_OPEN_KEYS + SKILL_KEYS + CACHE_KEYS + STRUGGLE_KEYS + FOLDER_KEYS + FLAT_KEYS + PICTURE_KEYS + WEB_FAIL_KEYS + TAB_KEYS + HTTP_KEYS + LANDING_KEYS + READER_KEYS + RESEARCH_KEYS + WEB_FIRST_KEYS + LETTER_KEYS
KEYS = frozenset(
    list(_PLAIN_KEYS) + [f"{group}_{name}" for group, names in _GROUPS.items() for name in names]
)


def new_turn_counts() -> Dict[str, int]:
    """The tally for one turn, which starts as one turn."""
    return {"turns_total": 1}


def revision_kind(tag: Optional[str]) -> str:
    """The kind of reply-fit rewrite a revision tag belongs to. The emotional check has several tags; they are
    one kind here, so the key list stays closed."""
    if tag == "safety":
        return "safety"
    if tag == "identity":
        return "identity"
    if tag == "encouragement":
        return "encouragement"
    if tag == "closing_engagement":
        return "closing"
    return "emotional"


def tally(counts: Dict[str, int], group: str, name: Optional[str] = None) -> None:
    """Adds one to a counter on this turn's tally. `tally(c, "reply_fit_checked")` for a plain key,
    `tally(c, "route", source_type)` for a grouped one. An unknown key is ignored, and an unknown reward or failure
    value is counted as "other", so nothing outside the fixed list is ever recorded."""
    try:
        if group in _GROUPS:
            if name not in _GROUPS[group]:
                # A failure with a missing or unrecognized label still happened, so it is counted as "other".
                if group in ("reward_failed", "turn_failed"):
                    name = "other"
                else:
                    return
            key = f"{group}_{name}"
        else:
            key = group
        if key in KEYS:
            counts[key] = counts.get(key, 0) + 1
    except Exception:
        logger.warning("[self counters] could not tally %r.", group, exc_info=True)


def record_turn_counts(counts: Dict[str, int], now: Optional[datetime.datetime] = None) -> None:
    """Writes one turn's tally with a single upsert. Blocking (a database write), so call it off the event loop.
    Never raises: counting must not be able to break a reply."""
    global _index_ready
    try:
        clean = {key: int(value) for key, value in (counts or {}).items() if key in KEYS and int(value) > 0}
        if not clean:
            return
        from backend.utils.db_utils import get_db

        db = get_db()
        if db is None:
            return
        now = now or datetime.datetime.now(timezone.utc)
        if not _index_ready:
            db[COUNTERS_COLLECTION].create_index("day_dt", expireAfterSeconds=RETENTION_SECONDS)
            db[COUNTERS_COLLECTION].create_index("day", unique=True)
            _index_ready = True
        day = now.strftime("%Y-%m-%d")
        db[COUNTERS_COLLECTION].update_one(
            {"day": day},
            {
                "$inc": {f"counts.{key}": value for key, value in clean.items()},
                "$setOnInsert": {"day_dt": now.replace(hour=0, minute=0, second=0, microsecond=0)},
            },
            upsert=True,
        )
    except Exception:
        logger.warning("[self counters] could not record this turn's counts.", exc_info=True)


def _totals(docs: Iterable[Dict[str, Any]], start_day: str, end_day: str) -> Dict[str, int]:
    """Counts summed over the days start_day <= day < end_day."""
    totals: Dict[str, int] = {}
    for doc in docs:
        day = doc.get("day")
        if not isinstance(day, str) or not (start_day <= day < end_day):
            continue
        for key, value in (doc.get("counts") or {}).items():
            if key in KEYS and isinstance(value, (int, float)):
                totals[key] = totals.get(key, 0) + int(value)
    return totals


def _rate(part: int, whole: int) -> Optional[float]:
    return round(part / whole, 4) if whole else None


def _rates(totals: Dict[str, int]) -> Dict[str, Optional[float]]:
    checked = totals.get("reply_fit_checked", 0)
    turns = totals.get("turns_total", 0)
    evaluated = totals.get("reward_evaluated", 0)
    rates: Dict[str, Optional[float]] = {}
    for kind in REVISION_KINDS:
        rates[f"revised_{kind}"] = _rate(totals.get(f"revised_{kind}", 0), checked)
    rates["reward_failed"] = _rate(sum(totals.get(f"reward_failed_{t}", 0) for t in REWARD_TAGS), evaluated)
    rates["turn_failed"] = _rate(sum(totals.get(f"turn_failed_{k}", 0) for k in FAILURE_KINDS), turns)
    rates["relatable_offered"] = _rate(totals.get("relatable_offered", 0), turns)
    rates["self_mention"] = _rate(totals.get("self_mention", 0), turns)
    rates["open_loop_captured"] = _rate(totals.get("open_loop_captured", 0), turns)
    rates["open_loop_offered"] = _rate(totals.get("open_loop_offered", 0), turns)
    rates["callback_offered"] = _rate(totals.get("callback_offered", 0), turns)
    # How often a message Sonic started was answered, and how often the template had to stand in for the model.
    rates["initiation_answered"] = _rate(totals.get("initiation_answered", 0), totals.get("initiation_offered", 0))
    rates["initiation_fallback"] = _rate(totals.get("initiation_fallback", 0), totals.get("initiation_offered", 0))
    # The same answer rate for just the openers about something they're into, so that kind can be judged on its own.
    rates["initiation_interest_answered"] = _rate(totals.get("initiation_interest_answered", 0), totals.get("initiation_interest_offered", 0))
    rates["curiosity_offered"] = _rate(totals.get("curiosity_offered", 0), turns)
    # How often the one open question was picked up.
    rates["curiosity_taken"] = _rate(totals.get("curiosity_taken", 0), totals.get("curiosity_offered", 0))
    rates["lean_offered"] = _rate(totals.get("lean_offered", 0), turns)
    rates["shelf_offered"] = _rate(totals.get("shelf_offered", 0), turns)
    rates["shelf_taken"] = _rate(totals.get("shelf_taken", 0), totals.get("shelf_offered", 0))
    # The welcome goal's signal (backend/utils/goals.py): of the offers whose answer was not a sign-off, the share picked up. offer_made / offer_held_back are its volume.
    rates["offer_taken"] = _rate(totals.get("offer_taken", 0), totals.get("offer_taken", 0) + totals.get("offer_passed", 0))
    rates["offer_made"] = _rate(totals.get("offer_made", 0), turns)
    # How coding work ends (backend/utils/code_outcomes.py): runs that hit the step cap, edits that were also tested, and next messages that said it did not work.
    rates["code_cap_hit"] = _rate(totals.get("code_cap_hit", 0), totals.get("code_turns", 0))
    rates["code_verified"] = _rate(totals.get("code_verified", 0), totals.get("code_edited", 0))
    rates["code_redo"] = _rate(totals.get("code_redo", 0), totals.get("code_followed", 0))
    # Plan mode (backend/utils/code_plan.py): runs that ended in a plan, the share the person approved, and how execution turns end against coding turns overall (code_cap_hit above).
    rates["code_plan_approved"] = _rate(totals.get("code_plan_approved", 0), totals.get("code_plan_submitted", 0))
    rates["code_plan_exec_cap_hit"] = _rate(totals.get("code_plan_exec_cap_hit", 0), totals.get("code_plan_exec_turns", 0))
    rates["code_plan_turn_cap_hit"] = _rate(totals.get("code_plan_turn_cap_hit", 0), totals.get("code_plan_turns", 0))
    # How tool turns end (backend/utils/loop_progress.py): the share that ran out of steps while still finding things, and the share that ran out going in circles, of all turns that ended.
    turn_ends = sum(totals.get(f"turn_end_{k}", 0) for k in ("answered", "ran_out_progress", "ran_out_lost", "looped"))
    rates["turn_ran_out_progress"] = _rate(totals.get("turn_end_ran_out_progress", 0), turn_ends)
    rates["turn_ran_out_lost"] = _rate(totals.get("turn_end_ran_out_lost", 0), turn_ends)
    # The last step of a turn that ran out: still progressing, or stalled (backend/utils/loop_progress.py), against all turns that ended.
    rates["last_step_progressing"] = _rate(totals.get("last_step_progressing", 0), turn_ends)
    rates["last_step_stalled"] = _rate(totals.get("last_step_stalled", 0), turn_ends)
    # How often Sonic put a choice card to the person (backend/services/choice_cards.py): asks per turn, and the share of asks answered with a pick.
    rates["choice_asked"] = _rate(totals.get("choice_asked", 0), turns)
    rates["choice_picked"] = _rate(totals.get("choice_picked", 0), totals.get("choice_asked", 0))
    # The stall guard and the claim check (backend/utils/code_plan.py after_turn, backend/utils/claim_check.py): plan turns that finished no step against turns that carried out a plan, and replies that
    # claimed a passing check no run backed (and answers sent back once to run it) against coding turns.
    rates["code_plan_stalled"] = _rate(totals.get("code_plan_stalled", 0), totals.get("code_plan_exec_turns", 0))
    rates["claim_unproven"] = _rate(totals.get("claim_unproven", 0), totals.get("code_turns", 0))
    rates["claim_sent_back"] = _rate(totals.get("claim_sent_back", 0), totals.get("code_turns", 0))
    # Working notes for coding conversations (backend/utils/working_state.py): how often the notes were updated, how often a coding turn was given them, and the share of what the
    # model proposed that the checks threw out (a quote that was not word for word, a detail nobody said).
    rates["working_notes_updated"] = _rate(totals.get("working_notes_updated", 0), turns)
    rates["working_notes_injected"] = _rate(totals.get("working_notes_injected", 0), totals.get("code_turns", 0))
    rates["working_notes_chat_read"] = _rate(totals.get("working_notes_chat_read", 0), turns)
    rates["working_notes_dropped"] = _rate(totals.get("working_notes_item_dropped", 0), totals.get("working_notes_item_added", 0) + totals.get("working_notes_item_dropped", 0))
    # The conversation summary (backend/utils/conversation_summary.py): how often a message said Sonic should already know something, in conversations without a summary and with one (the before and
    # after of the feature), how many turns had one, and the share of what the model proposed that the checks threw out.
    summarized = totals.get("convsum_summarized_turns", 0)
    rates["convsum_forgot_without"] = _rate(totals.get("convsum_forgot", 0) - totals.get("convsum_forgot_summarized", 0), turns - summarized)
    rates["convsum_forgot_with"] = _rate(totals.get("convsum_forgot_summarized", 0), summarized)
    rates["convsum_summarized_turns"] = _rate(summarized, turns)
    rates["convsum_dropped"] = _rate(totals.get("convsum_item_dropped", 0), totals.get("convsum_item_added", 0) + totals.get("convsum_item_dropped", 0))
    # Questions about its own feelings: how many turns asked each kind, and the share of them whose reply the identity check sent back.
    for kind in FEELING_KINDS:
        rates[f"feeling_asked_{kind}"] = _rate(totals.get(f"feeling_asked_{kind}", 0), turns)
        rates[f"feeling_revised_{kind}"] = _rate(totals.get(f"feeling_revised_{kind}", 0), totals.get(f"feeling_asked_{kind}", 0))
    rates["feeling_revised_other"] = _rate(totals.get("feeling_revised_other", 0), turns)
    rates["self_history_offered"] = _rate(totals.get("self_history_offered", 0), turns)
    for route in ROUTES:
        rates[f"route_{route}"] = _rate(totals.get(f"route_{route}", 0), turns)
    return rates


# The counters the Sonic Health charts draw per day (local/src/components/counterCharts.ts): the coding loop's opening move, when it first edits, how the "where to look" block did, how big its prompts got, and
# how often a coding turn ran out of steps. Counts only, like everything here; the page is sent just these, not every key of every day.
CHART_PREFIXES = ("loop_open_", "orient_", "code_first_edit_", "code_ctx_")
CHART_EXACT = ("code_turns", "code_cap_hit")


def _daily(docs: Iterable[Dict[str, Any]], start: str, end: str) -> list:
    """The chart counters of each day in [start, end), oldest first: [{"day": "2026-10-30", "counts": {...}}]. Days with none of them are left out. Pure."""
    rows = []
    for doc in docs:
        day = str(doc.get("day") or "")
        if not (start <= day < end):
            continue
        counts = {key: int(value) for key, value in (doc.get("counts") or {}).items()
                  if (key in CHART_EXACT or key.startswith(CHART_PREFIXES)) and isinstance(value, (int, float)) and not isinstance(value, bool) and value}
        if counts:
            rows.append({"day": day, "counts": counts})
    return sorted(rows, key=lambda row: row["day"])


def summarize_counters(
    docs: Iterable[Dict[str, Any]], now: Optional[datetime.datetime] = None, days: int = 7
) -> Dict[str, Any]:
    """This period's totals and rates, the previous period's, and the change in each rate: the 'trend' that makes
    a number worth saying (4% means little; 4%, up from 2%, does)."""
    now = now or datetime.datetime.now(timezone.utc)
    docs = list(docs)
    end = (now + datetime.timedelta(days=1)).strftime("%Y-%m-%d")
    mid = (now - datetime.timedelta(days=days - 1)).strftime("%Y-%m-%d")
    start = (now - datetime.timedelta(days=2 * days - 1)).strftime("%Y-%m-%d")
    current, previous = _totals(docs, mid, end), _totals(docs, start, mid)
    current_rates, previous_rates = _rates(current), _rates(previous)
    change = {
        key: (round(current_rates[key] - previous_rates[key], 4)
              if current_rates[key] is not None and previous_rates[key] is not None else None)
        for key in current_rates
    }
    return {
        "days": days,
        "totals": current,
        "previous_totals": previous,
        "rates": current_rates,
        "previous_rates": previous_rates,
        "change": change,
        "daily": _daily(docs, mid, end),
    }


def fetch_counter_docs(db: Any, days: int, now: Optional[datetime.datetime] = None) -> list:
    """The daily documents covering this period and the one before it."""
    now = now or datetime.datetime.now(timezone.utc)
    start = (now - datetime.timedelta(days=2 * days)).strftime("%Y-%m-%d")
    return list(db[COUNTERS_COLLECTION].find({"day": {"$gte": start}}, {"_id": 0, "day": 1, "counts": 1}))


def _pct(value: Optional[float]) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def _delta(value: Optional[float]) -> str:
    if value is None:
        return ""
    return f"{'+' if value >= 0 else ''}{value * 100:.1f} pts"


def format_summary(summary: Dict[str, Any]) -> str:
    totals, rates, previous, change = summary["totals"], summary["rates"], summary["previous_rates"], summary["change"]
    lines = [
        f"Sonic's own behavior, last {summary['days']} days (against the {summary['days']} before)",
        f"  Turns: {totals.get('turns_total', 0)}  (before: {summary['previous_totals'].get('turns_total', 0)})",
        f"  Replies checked for fit: {totals.get('reply_fit_checked', 0)}",
        "  Share of checked replies that needed a rewrite:",
    ]
    for kind in REVISION_KINDS:
        key = f"revised_{kind}"
        lines.append(f"    {kind:<10}{_pct(rates[key]):>8}   was {_pct(previous[key])}   {_delta(change[key])}")
    lines.append(
        f"  Answers the reward check failed: {_pct(rates['reward_failed'])}   was {_pct(previous['reward_failed'])}   {_delta(change['reward_failed'])}"
    )
    lines.append(
        f"  Turns that failed outright: {_pct(rates['turn_failed'])}   was {_pct(previous['turn_failed'])}   {_delta(change['turn_failed'])}"
    )
    lines.append(
        f"  Turns where a relatable line was offered: {_pct(rates['relatable_offered'])}   "
        f"replies that mentioned a leaning of its own: {_pct(rates['self_mention'])}"
    )
    lines.append("  Where turns were routed: " + ", ".join(f"{r} {_pct(rates[f'route_{r}'])}" for r in ROUTES))
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Aggregate counters about Sonic's own behavior.")
    parser.add_argument("--days", type=int, default=7)
    args = parser.parse_args()
    from dotenv import load_dotenv
    load_dotenv()
    from backend.utils.db_utils import get_db

    db = get_db()
    if db is None:
        raise SystemExit("No database is configured, so there are no counters to read.")
    print(format_summary(summarize_counters(fetch_counter_docs(db, args.days), days=args.days)))


if __name__ == "__main__":
    main()
