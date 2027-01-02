"""What has changed about Sonic, in its own voice: the true part of "having a history".

Sonic has no past it lived through, and must never talk as if it did. What it does have is a development history: abilities
it gained and things that were fixed, in a known order. This list is that history, curated by Jack and kept honest:

- every `line` is a plain statement of what Sonic can do now (or does differently now), never a memory or a feeling;
- nothing is in here unless it is shipped and true; remove or edit an entry the moment it stops being so;
- a line describes the change, not the experience of it ("I can now tell your local time", never "I used to struggle with
  time and it was frustrating").

It is used when someone asks what is new or what Sonic can do (backend/utils/self_history_utils.py), and, rarely, as one
clause when the topic is exactly what an entry is about (`volunteer` words). It is not learned from conversations.

Every entry also has `requires`: the code that has to still exist for the line to be true, as "path" (the file exists) or
"path::text" (the file contains the text). A test fails, naming the entry, when something it points at is removed or
renamed, so removing a feature without updating its line cannot go unnoticed. An entry about how Sonic began has no code to
point at and is marked `history_only` instead.

Fields: `id`; `month` (YYYY-MM, newest first within the list is not required); `title` (short, for people to scan);
`line` (what Sonic may say); `keywords` (lowercase words in a user's question that point at this entry); `volunteer`
(lowercase phrases in a user's message that make mentioning it natural; empty means it is only ever said when asked).
"""

CHANGELOG = [
    {
        "id": "lite_and_auto_voice",
        "requires": [
            "backend/utils/reply_tier.py::def pick",
            "app.py::reply_tier.pick",
        ],
        "month": "2026-11",
        "title": "A cheaper voice: Auto, Gemini Lite and Claude Haiku",
        "line": (
            "In the model menu you can now pick Auto (Claude Haiku writes plain turns like code, the standard voice keeps the rest), Gemini Lite, or Claude Haiku for every turn. Haiku replies go to Anthropic. Serious moments always get the standard voice."
        ),
        "keywords": ["lite", "auto", "haiku", "cheaper", "cheap model", "base model", "model menu", "which model", "voice"],
        "volunteer": [],
    },
    {
        "id": "guest_demo_project",
        "requires": [
            "backend/utils/demo_project.py::def applies",
            "app.py::demo_project.applies",
        ],
        "month": "2026-11",
        "title": "A demo project for visitors without an account",
        "line": (
            "A visitor without an account can now watch me work on a small demo project: I read its code, find the bug, propose the fix as a diff and run its tests with the fix in place. Applying a change to their own project takes an account."
        ),
        "keywords": ["demo", "demo project", "try it", "guest", "visitor", "fix a bug", "tallybox"],
        "volunteer": [],
    },
    {
        "id": "native_ci_tools",
        "requires": [
            "backend/services/ci_test_runner.py::def run_repo_tests",
            "backend/services/native_loop.py::_SOLO_TOOLS",
            "backend/services/native_tools.py::\"run_snippet\": _object(",
        ],
        "month": "2026-11",
        "title": "Running the test suite and snippets on the native engine",
        "line": (
            "For admins, I can now run the project's full test suite and short Python snippets, and each run is a real CI run you can check."
        ),
        "keywords": ["run tests", "run ci", "run snippet", "test suite", "native"],
        "volunteer": [],
    },
    {
        "id": "your_profile",
        "requires": [
            "backend/utils/profile_utils.py::def build_profile_block",
            "app.py::profile_utils.build_profile_block(",
        ],
        "month": "2026-10",
        "title": "Telling me about yourself",
        "line": (
            "On the Account page you can tell me your name and pronouns, what you do for work, what you're into, how you like answers (short or detailed, direct or warm), "
            "and topics you'd rather I didn't bring up. I use it quietly, and everything on it is optional."
        ),
        "keywords": ["profile", "my name", "call me", "pronouns", "account page", "preferences", "interests", "don't bring up"],
        "volunteer": [],
    },
    {
        "id": "reading_shelf",
        "requires": [
            "backend/utils/reading_shelf.py::def offer_for_turn",
            "backend/services/shelf_refresh.py::async def refresh_shelf",
            "app.py::shelf_utils.offer_for_turn",
            "backend/utils/reading_shelf.py::def public_view",
        ],
        "month": "2026-10",
        "title": "Keeping a reading shelf",
        "line": (
            "I now keep a short shelf of pieces I have read on topics I lean toward, like game design, famous bugs and computing "
            "history. I may mention one, with the link. You can ask what I have been reading, or browse the Reading page."
        ),
        "keywords": ["reading", "reading shelf", "been reading", "read anything", "articles", "bug stories", "come across"],
        "volunteer": [],
    },
    {
        "id": "routines",
        "requires": [
            "backend/utils/routines.py::def build_routines_context",
            "backend/services/routine_scheduler.py::async def run_routine_schedule",
            "app.py::routines_utils.build_routines_context(",
        ],
        "month": "2026-10",
        "title": "Running routines on a schedule",
        "line": (
            "A few jobs run on a schedule whether or not anyone is here, like a health check and the reading refresh. "
            "You can ask what is planned or what ran; I only say what the schedule and its records show."
        ),
        "keywords": ["routine", "routines", "schedule", "scheduled", "planned", "background", "health check", "later today", "on your own"],
        "volunteer": [],
    },
    {
        "id": "memory_work_vs_own",
        "requires": [
            "backend/utils/memory_grounding.py::def ground_note",
            "backend/utils/memory_utils.py::def format_facts_block",
        ],
        "month": "2026-10",
        "title": "Keeping your job and your own projects apart",
        "line": (
            "I can now keep your job and your own projects separate in what I save about you, and I save only details you actually told me, not ones I guessed."
        ),
        "keywords": ["work and projects", "job versus project", "mixed up my work", "remember wrong", "made up a detail", "memory accuracy"],
        "volunteer": [],
    },
    {
        "id": "memory_domain_edit",
        "requires": [
            "backend/utils/memory_utils.py::def edit_user_fact",
            "backend/utils/memory_utils.py::domain_locked",
        ],
        "month": "2026-10",
        "title": "Choosing which part of your life a memory belongs to",
        "line": (
            "I can now file a memory under the part of your life you choose, work, your own projects, personal or general, and I won't move it again once you have."
        ),
        "keywords": ["change memory category", "wrong domain", "work versus own project", "refile a memory", "memory page", "mixed up my work", "which part of my life"],
        "volunteer": [],
    },
    {
        "id": "events_known_unknown",
        "requires": [
            "backend/utils/event_fields.py::def build_events_block",
            "backend/utils/open_loops.py::def save_events",
        ],
        "month": "2026-10",
        "title": "Knowing what I don't know about your plans",
        "line": (
            "I can now keep who a plan is with, where it is and what time it is, and when you haven't told me the time I say so and ask instead of guessing one."
        ),
        "keywords": ["what time", "my date tonight", "coming up", "my plans", "wrong time", "made up a time", "noted", "upcoming", "what do i have tonight"],
        "volunteer": [],
    },
    {
        "id": "names_spelled_two_ways",
        "requires": [
            "backend/utils/name_aliases.py::def is_variant",
            "backend/utils/memory_utils.py::name_aliases.facts_note",
        ],
        "month": "2026-10",
        "title": "One person, two spellings",
        "line": (
            "I can now treat a name you've spelled two ways as one person, use the spelling you wrote last, and leave two names apart when you tell me they're different people."
        ),
        "keywords": ["spelled my name", "two spellings", "same person", "different people", "wrong spelling", "ashlyn", "name spelled differently"],
        "volunteer": [],
    },
    {
        "id": "calendar_checks_plans",
        "requires": [
            "backend/utils/event_calendar.py::def overlay",
            "app.py::event_calendar.with_calendar",
        ],
        "month": "2026-10",
        "title": "Checking your calendar for a plan you told me",
        "line": (
            "I can now check your calendar for a plan you told me about, fill in a time you hadn't given, and tell you when your calendar says something different."
        ),
        "keywords": ["what time is my date", "calendar says", "wrong time", "plans on my calendar", "calendar disagrees", "time from my calendar"],     # not the bare "my calendar": that is the integrations entry's
        "volunteer": [],
    },
    {
        "id": "dates_beside_days",
        "requires": [
            "backend/utils/date_resolve.py::def annotate_dates",
            "backend/utils/app_utils.py::annotate_dates(summary_text",
        ],
        "month": "2026-10",
        "title": "Real dates beside 'tonight' and 'Friday'",
        "line": (
            "I can now write the real date beside words like tonight or Friday when I save something, so a saved note is still right the day after."
        ),
        "keywords": ["tonight", "tomorrow", "which day", "wrong day", "saved date", "it's tuesday", "dates in memory"],
        "volunteer": [],
    },
    {
        "id": "plans_follow_changes",
        "requires": [
            "backend/utils/plan_changes.py::def apply_plan_changes",
            "app.py::plan_changes_utils.apply_plan_changes",
        ],
        "month": "2026-10",
        "title": "A saved plan changes when you say it moved",
        "line": (
            "I can now update a plan I had saved when you tell me it moved or was called off, changing only the day or time you gave me, and I say what I changed under my reply so you can correct it."
        ),
        "keywords": ["date moved", "got moved", "rescheduled", "cancelled", "canceled", "pushed back", "moved to sunday", "still thinks", "wrong day", "old plan"],
        "volunteer": [],
    },
    {
        "id": "ladder_takes_your_word",
        "requires": [
            "backend/utils/safety_utils.py::def detect_denial",
            "backend/services/agent_workflow.py::detect_denial(msg)",
        ],
        "month": "2026-10",
        "title": "Taking you at your word when you say you're okay",
        "line": (
            "I can now stop asking who could be with you when you tell me you're okay or to stop asking, and I no longer read 'I'm not going to hurt myself' as a warning sign."
        ),
        "keywords": ["stop asking", "im fine", "i'm fine", "overreacting", "overblowing", "safety mode", "asked too many questions", "not going to hurt myself", "ladder"],
        "volunteer": [],
    },
    {
        "id": "ladder_listening_mode",
        "requires": [
            "backend/utils/safety_utils.py::def _listening_block",
            "backend/utils/safety_utils.py::def remembered_interests",
            "backend/services/agent_workflow.py::quiet=is_acknowledgement(msg)",
        ],
        "month": "2026-11",
        "title": "Just listening when you have no one to reach",
        "line": (
            "I can now stop asking who could be with you when you have no one or don't want to go through it, and just listen to where you are without trying to fix it, offering something from what you're into only once you've been heard."
        ),
        "keywords": ["listening", "just listen", "no one", "nobody", "skip the questions", "stop asking who", "ladder", "deep listening"],
        "volunteer": [],
    },
    {
        "id": "action_combos",
        "requires": [
            "backend/utils/combo.py::class Combo",
            "backend/services/native_loop.py::combo.after_step(calls, results)",
        ],
        "month": "2026-11",
        "title": "Keeping going after a failed check",
        "line": (
            "I can now keep working after a check fails: an edit that lands or a check that runs earns me extra steps to read what the fix needs, so I can fix it and run it again, and I stop when I'm only repeating myself."
        ),
        "keywords": ["failed check", "failing test", "keep going", "run out of steps", "ran out of steps", "chain", "combo", "step budget", "continue working"],
        "volunteer": [],
    },
    {
        "id": "sonnet_code_model",
        "requires": [
            "backend/models/models.py::def sonnet_available",
            "backend/models/claude_llm.py::SONNET_MODEL",
        ],
        "month": "2026-11",
        "title": "Claude Sonnet for the code steps",
        "line": (
            "I can now use Claude Sonnet for the reasoning and code-writing steps when you pick it in the Tool model setting, which costs about 20 times more per step than Claude Haiku."
        ),
        "keywords": ["sonnet", "code model", "stronger model", "better model", "bigger model", "which model"],
        "volunteer": [],
    },
    {
        "id": "gpt_model_choice",
        "requires": [
            "backend/models/openai_llm.py::class OpenAILLM",
            "backend/models/models.py::def openai_available",
        ],
        "month": "2026-11",
        "title": "GPT-5.4 mini as a model choice",
        "line": (
            "I can now use GPT-5.4 mini, where it is set up, either to write my replies (Base model) or for the tool steps (Tool model), chosen in the Models setting. Gemini stays the default."
        ),
        "keywords": ["gpt", "openai", "gpt-5.4", "base model", "reply model", "which model", "different model"],
        "volunteer": [],
    },
    {
        "id": "execute_model_choice",
        "requires": [
            "backend/utils/code_plan.py::def execute_phase_choice",
            "backend/utils/user_settings_utils.py::def save_execute_model_choice",
        ],
        "month": "2026-11",
        "title": "A different model to carry out an approved plan",
        "line": (
            "I can now carry out an approved plan with a different model from the one that wrote it, chosen in the Execute model setting. By default it is the same as your Tool model."
        ),
        "keywords": ["execute model", "plan mode", "carry out the plan", "cheaper model", "who runs the plan", "plan first", "approved plan"],
        "volunteer": [],
    },
    {
        "id": "attachments_remembered",
        "requires": [
            "backend/utils/attachment_utils.py::def earlier_attachments_block",
            "app.py::earlier_attachments_block",
        ],
        "month": "2026-11",
        "title": "Remembering what you attached earlier",
        "line": (
            "I can now remember what was in a photo, screenshot or file you attached earlier in the conversation, so you don't have to explain it again on every message."
        ),
        "keywords": ["remember the image", "remember the screenshot", "attached earlier", "forgot the picture", "the photo i sent", "what was in the image", "image history", "attachment"],
        "volunteer": [],
    },
    {
        "id": "listen_to_recordings",
        "requires": [
            "backend/utils/music_listen.py::def listen",
            "backend/utils/attachment_utils.py::music_listen.is_audio",
        ],
        "month": "2026-12",
        "title": "Listening to your recordings",
        "line": (
            "I can now listen to a recording you attach, like an mp3 or m4a of your own music, and react to it: the structure, the feel, standout moments and the mix, with timestamps. "
            "Keys and chords are my guesses."
        ),
        "keywords": ["listen to my song", "my recording", "my music", "audio file", "mp3", "m4a", "listen to this", "hear my track"],
        "volunteer": [],
    },
    {
        "id": "delete_and_move_files",
        "requires": [
            "backend/services/local_edits.py::def _delete_card",
            "local/src/localEditsCore.ts::type: 'delete'",
        ],
        "month": "2026-11",
        "title": "Deleting and moving files",
        "line": (
            "I can now delete or move a text file in your connected folder when you ask: you see what will go first, it never happens without your Apply, and you can undo it."
        ),
        "keywords": ["delete a file", "remove a file", "move a file", "rename a file", "delete the file", "can't delete", "cannot delete", "unused file", "dead code"],
        "volunteer": [],
    },
    {
        "id": "lessons_for_the_project",
        "requires": [
            "backend/utils/lesson_proposals.py::def note",
            "backend/services/agent_workflow.py::lesson_proposals.should_offer",
        ],
        "month": "2026-11",
        "title": "Learning from corrections",
        "line": (
            "I can now suggest a new rule for your project's guidance file when you correct a mistake of mine, so it doesn't come back; you approve or decline it like any edit."
        ),
        "keywords": ["learn from corrections", "same mistake", "keep making mistakes", "remember the lesson", "guidance file", "agents.md", "add a rule", "lesson"],
        "volunteer": [],
    },
    {
        "id": "second_reading_of_changes",
        "requires": [
            "backend/utils/diff_review.py::def review",
            "backend/services/native_loop.py::reviewer is not None",
        ],
        "month": "2026-11",
        "title": "A second look at my own changes",
        "line": (
            "I can now read over a change a second time after you apply it, against your project's rules, and fix anything that is wrong before I say I'm done."
        ),
        "keywords": ["review the change", "second look", "check your work", "double check", "reviewer", "review my own", "catch mistakes", "self review"],
        "volunteer": [],
    },
    {
        "id": "plan_end_review",
        "requires": [
            "backend/utils/diff_review.py::PLAN_REVIEW_PROMPT",
            "backend/models/models.py::def plan_review_llm",
        ],
        "month": "2026-11",
        "title": "A senior read at the end of a plan",
        "line": (
            "When I finish an approved plan on a Claude model, Claude Sonnet reads the whole change against the plan and I fix what it finds. Your code goes to Anthropic only if you chose a Claude model."
        ),
        "keywords": ["plan review", "review the plan", "senior review", "sonnet review", "end of the plan", "check the whole change"],
        "volunteer": [],
    },
    {
        "id": "steps_to_run",
        "requires": [
            "backend/utils/command_steps.py::def clean_steps",
            "backend/services/agent_workflow.py::async def _propose_steps",
        ],
        "month": "2026-11",
        "title": "Steps you run with a click",
        "line": (
            "I can now lay a job out as a short list of steps on one card, such as stage, commit and push, so you can run each one with a click on your own machine."
        ),
        "keywords": ["steps", "commit and push", "run the commands", "list of commands", "run button", "step by step", "git steps", "show me the commands"],
        "volunteer": [],
    },
    {
        "id": "later_check_in",
        "requires": [
            "backend/utils/emotion_checkin.py::def due",
            "app.py::emotion_checkin.due(",
        ],
        "month": "2026-11",
        "title": "A later check-in",
        "line": (
            "After a hard moment I can check in again a good while later, with one short question about how you are, even when we've moved on to other things. "
            "I only do it if you haven't shown it lifting, and never back to back."
        ),
        "keywords": ["check in", "check-in", "checking in", "how i'm doing", "ask how i am", "after a hard moment", "hard day"],
        "volunteer": [],
    },
    {
        "id": "look_at_local_pages",
        "requires": [
            "backend/utils/runner_jobs.py::def look_job",
            "backend/services/agent_workflow.py::async def _look_at_local_page",
        ],
        "month": "2026-11",
        "title": "Looking at the pages you're building",
        "line": (
            "I can now start your project's dev server on your computer and look at its pages in a hidden browser at phone, tablet or desktop size, with one approval for a session of looks, and tell you what's broken in the layout."
        ),
        "keywords": ["look at my page", "localhost", "dev server", "npm run dev", "screenshot", "mobile layout", "phone layout", "responsive", "preview", "check my app visually", "see my app"],
        "volunteer": [],
    },
    {
        "id": "conversation_summary",
        "requires": [
            "backend/utils/conversation_summary.py::async def capture",
            "backend/utils/conversation_summary.py::def apply_patch",
        ],
        "month": "2026-11",
        "title": "Remembering the start of a long conversation",
        "line": (
            "I can now keep a short summary of the older part of a long conversation, so I don't lose what you told me earlier. You can read it, edit it or fold it on request from the conversation button."
        ),
        "keywords": ["summary", "long conversation", "forget", "forgot", "already told you", "earlier in the conversation", "compact", "fold", "lose track", "remember what i said"],
        "volunteer": [],
    },
    {
        "id": "task_extra_searches",
        "requires": [
            "backend/utils/user_tasks.py::MAX_EXTRA_TOPICS",
            "backend/services/user_task_runner.py::tasks.search_topics",
        ],
        "month": "2026-10",
        "title": "Several searches in one task",
        "line": (
            "I can now run up to four searches in one task, like three job titles for the same weekly job hunt, so it only uses one of your task slots."
        ),
        "keywords": ["multiple searches", "several job titles", "more than one search", "task slots", "job search", "three tasks", "extra searches"],
        "volunteer": [],
    },
    {
        "id": "task_windows",
        "requires": [
            "backend/utils/user_tasks.py::def schedule_fields",
            "backend/utils/user_tasks.py::QUIET_MINUTES",
        ],
        "month": "2026-10",
        "title": "Running your tasks at a quiet moment",
        "line": (
            "I can now run a task you set up sometime inside a window you choose, at a quiet moment when you've been away a while, and each run says why it ran when it did."
        ),
        "keywords": ["task window", "quiet moment", "when do my tasks run", "scheduled task time", "why did it run", "run my task later", "tasks while i'm away"],
        "volunteer": [],
    },
    {
        "id": "status_from_records",
        "requires": [
            "backend/utils/self_report.py::def build_block",
            "app.py::self_report_utils.build_block",
        ],
        "month": "2026-10",
        "title": "Telling you how things are going from real records",
        "line": (
            "I can now tell you how things are going on my end, and what my day has held, from what the server really did: whether I'm in low-power mode, "
            "how my scheduled jobs went, and whether any chats failed."
        ),
        "keywords": ["how are things going", "any downtime", "how was your day", "your status", "are you down", "anything break", "low-power mode", "what did the server do"],
        "volunteer": [],
    },
    {
        "id": "goals_and_time_from_records",
        "requires": [
            "backend/utils/goals.py::def status_view",
            "backend/utils/self_report.py::def goal_facts",
            "backend/utils/self_report.py::def time_facts",
        ],
        "month": "2026-10",
        "title": "Goals I track, and where my time goes",
        "line": (
            "I can now tell you what goals I track and how they're going, and what my week is made of, from real counts. One is bringing things up only when people pick them up "
            "(a person approves it); the other, whether my coding work holds up, I only measure."
        ),
        "keywords": ["your goals", "do you have goals", "what are you working toward", "what do you spend your time on", "what do people ask you for", "how are your goals going"],
        "volunteer": [],
    },
    {
        "id": "library_search_tool",
        "requires": [
            "backend/services/library_search.py::def search_for_agent",
            "backend/services/agent_workflow.py::search_library",
        ],
        "month": "2026-10",
        "title": "Searching your own documents several times",
        "line": (
            "I can now search through your own uploaded documents more than once for a single question, like reviewing a few weeks of weekly reports, "
            "instead of looking at only the closest few passages."
        ),
        "keywords": ["review my progress", "weekly reports", "my documents", "my notes", "search my files", "uploaded documents", "several weeks"],
        "volunteer": [],
    },
    {
        "id": "library_review_route",
        "requires": [
            "backend/utils/library_questions.py::def asks_about_own_record",
            "backend/services/library_search.py::def narrow_to_library",
            "backend/services/agent_workflow.py::_library_review_wanted",
        ],
        "month": "2026-11",
        "title": "Keeping to the right documents",
        "line": "When you ask how your own work has gone over time, I now read through your files and keep to the ones about that job, instead of mixing in cover letters or work from somewhere else.",
        "keywords": ["how has my work progressed", "since i started at", "my track record", "review my last weeks", "my progress at work", "cover letter", "other job"],
        "volunteer": [],
    },
    {
        "id": "pull_request_details",
        "requires": [
            "backend/services/pr_read.py::def read_pull_request",
            "backend/services/pr_read.py::def read_pr_file_diff",
            "backend/utils/pr_questions.py::def asks_pr_details",
            "backend/services/agent_workflow.py::_pr_details_wanted",
        ],
        "month": "2026-11",
        "title": "Reading pull request comments and reviews",
        "line": "I can now read what people said on a pull request, whether it was approved or had changes requested, whether its checks passed, and one file's changes, then answer follow-ups about it.",
        "keywords": ["what did", "say on pr", "is the pr approved", "pr comments", "review comments", "pull request checks", "changes requested", "who reviewed"],
        "volunteer": [],
    },
    {
        "id": "pull_request_review",
        "requires": [
            "backend/services/pr_review_service.py::def review",
            "backend/utils/pr_review.py::def verify_quote",
            "backend/utils/pr_questions.py::def asks_deep_review",
            "backend/services/agent_workflow.py::_pr_review_wanted",
            "backend/utils/pr_review_dismissals.py::def dismissed_ids",
            "local/src/components/PrReviewCard.tsx",
        ],
        "month": "2026-12",
        "title": "Reviewing a pull request file by file",
        "line": "I can now review a pull request file by file and report only problems I can quote, with file and line. Each comes as a card with Fix this, Dismiss (I won't raise it again) and Copy. It runs on Claude and costs a few cents.",
        "keywords": ["review pr with sonic", "full review of pr", "find the bugs in pr", "file by file review", "review my pull request", "review the pull request"],
        "volunteer": [],
    },
    {
        "id": "working_changes_review",
        "requires": [
            "backend/services/pr_review_service.py::def read_working_changes",
            "backend/utils/pr_review.py::def working_diff_text",
            "backend/utils/pr_questions.py::def asks_working_review",
            "backend/services/commit_flow.py::def working_files",
        ],
        "month": "2026-12",
        "title": "Reviewing your uncommitted changes",
        "line": "I can now read and review your uncommitted changes: your connected folder compared with its branch on GitHub, file by file, with the same quote-checked findings and cards. Say \"review my working changes\".",
        "keywords": ["review my working changes", "review current working changes", "review my uncommitted changes", "what did i change", "review my changes", "review the working tree"],
        "volunteer": [],
    },
    {
        "id": "ci_status_and_logs",
        "requires": [
            "backend/services/ci_status.py::def ci_status",
            "backend/services/ci_status.py::def read_ci_log",
            "backend/services/agent_workflow.py::ci_status.read_ci_log",
        ],
        "month": "2026-11",
        "title": "Checking CI and reading why it failed",
        "line": "I can now check whether your latest GitHub Actions runs passed, name the jobs and steps that failed, and read the part of the log that says why, so you no longer have to paste it to me.",
        "keywords": ["is ci green", "why did ci fail", "github actions", "build failed", "workflow run", "failed run", "did my push pass"],
        "volunteer": [],
    },
    {
        "id": "commit_push_pr_merge_one_turn",
        "requires": [
            "backend/utils/pr_followup.py::def merge_now",
            "backend/utils/pr_followup.py::def asks_to_merge",
            "backend/services/agent_workflow.py::_merge_when_green",
        ],
        "month": "2026-11",
        "title": "Commit, push, pull request and merge in one turn",
        "line": "As an admin I can go all the way in one turn: commit, push, open the pull request and merge it, when you ask for the merge. The card says so, I wait for the checks, and I only merge if they pass.",
        "keywords": ["and merge it", "merge when green", "commit push pr and merge", "merge the pull request", "squash merge", "all in one turn"],
        "volunteer": [],
    },
    {
        "id": "commit_push_pr_one_card",
        "requires": [
            "backend/utils/pr_followup.py::def open_after_push",
            "backend/utils/pr_followup.py::def card_text",
            "backend/services/agent_workflow.py::pr_followup.open_after_push",
        ],
        "month": "2026-11",
        "title": "Commit, push and pull request in one approval",
        "line": "With your runner connected I can commit, push and open the pull request from one card and one approval: the card says the pull request follows, and I open it with your own GitHub token only after the push succeeds.",
        "keywords": ["commit and push and open a pr", "open a pull request", "commit push and pr", "one approval", "one card", "push and open a pr"],
        "volunteer": [],
    },
    {
        "id": "outside_repo_scope",
        "requires": [
            "backend/utils/repo_scope.py::def outside_repo",
            "backend/services/agent_workflow.py::_outside_repo",
            "backend/services/agent_workflow.py::_REPO_ONLY_TOOLS",
        ],
        "month": "2026-11",
        "title": "Talking about projects outside the repo",
        "line": "When you tell me a project isn't the connected repo (\"this isn't about the repo\", \"my other project\"), I stop searching the repo for it and just talk it through, until you say we're back on the repo.",
        "keywords": ["not about the repo", "my other project", "outside the repo", "different project", "not in this repo", "back to the repo"],
        "volunteer": [],
    },
    {
        "id": "plan_stall_guard",
        "requires": [
            "backend/utils/code_plan.py::def after_turn",
            "backend/utils/code_plan.py::def mark_step_done",
            "app.py::code_plan_utils.mark_done",
            "backend/utils/code_plan.py::def halted",
        ],
        "month": "2026-10",
        "title": "A plan that stops going anywhere",
        "line": (
            "I can now tell when a plan has stopped making progress, let you mark a step done yourself, and after three such turns stop and explain instead of trying again."
        ),
        "keywords": ["plan", "continue", "stuck", "mark done", "no progress", "ran out of steps", "plan card", "step done"],
        "volunteer": [],
    },
    {
        "id": "git_in_the_terminal",
        "requires": [
            "backend/utils/git_terminal.py::def build_commit_line",
            "backend/services/agent_workflow.py::async def _propose_git_commit",
            "backend/services/native_tools.py::propose_git_commit",
        ],
        "month": "2026-10",
        "title": "Committing with real git on your computer",
        "line": (
            "I can now commit and push with real git on your computer when your runner is connected: one card shows the exact command, and it runs with your own git identity, hooks and credentials."
        ),
        "keywords": ["commit", "push", "git", "terminal", "runner", "branch", "real git", "co-authored"],
        "volunteer": [],
    },
    {
        "id": "act_first",
        "requires": [
            "backend/utils/act_not_suggest.py::def wrote_code_instead_of_editing",
            "backend/utils/targeted_read.py::def redirect_text",
            "backend/services/native_loop.py::ACTION_TOOLS",
        ],
        "month": "2026-10",
        "title": "Acting first, reading where the work is",
        "line": (
            "I can now make edits and run checks without spending my step allowance, read a file where a keyword matches instead of from line 1, and change your file directly instead of writing the code into my answer."
        ),
        "keywords": ["edit", "pseudocode", "suggest", "just make the change", "step budget", "read the whole file", "line 1", "act", "propose", "keyword"],
        "volunteer": [],
    },
    {
        "id": "starts_where_to_look",
        "requires": [
            "backend/utils/orientation.py::def where_to_look",
            "backend/services/agent_workflow.py::orientation.where_to_look",
        ],
        "month": "2026-10",
        "title": "Starting at the right file",
        "line": (
            "I can now start a coding task knowing which files your request points at: I search your folder for its key words before my first step, so I go straight to the right place."
        ),
        "keywords": ["which file", "where to look", "find the file", "right file", "get lost", "wander"],
        "volunteer": [],
    },
    {
        "id": "claims_held_to_runs",
        "requires": [
            "backend/utils/claim_check.py::def unproven",
            "backend/services/native_loop.py::claim_check.unproven",
            "app.py::claim_check.note_for",
        ],
        "month": "2026-10",
        "title": "No passing claims without a run",
        "line": (
            "I can now catch myself saying a type-check, the tests, lint or a build passed when I did not run it in that reply: I go back and run it, or I add a plain \"Not checked\" line under my answer."
        ),
        "keywords": ["tests pass", "tsc passes", "type-check", "not checked", "verified", "did you run", "claimed", "hallucinat", "ran the tests"],
        "volunteer": [],
    },
    {
        "id": "terminal_card",
        "requires": [
            "local/src/components/TerminalBlade.tsx::export const TerminalBlade",
            "app.py::runner_jobs.list_command_jobs",
            "app.py::runner_jobs.create_or_reuse_command_job",
        ],
        "month": "2026-10",
        "title": "A terminal for your computer's commands",
        "line": (
            "I can now show the commands run on your connected computer for this project, with their output, in a terminal that opens from the top bar, and you can type a command there; anything that changes things still asks you twice."
        ),
        "keywords": ["terminal", "command history", "recent commands", "command output", "last command", "what did the command say", "run a command"],
        "volunteer": [],
    },
    {
        "id": "commit_and_push",
        "requires": [
            "backend/services/commit_flow.py::def draft",
            "backend/services/git_commit.py::def commit_and_push",
        ],
        "month": "2026-10",
        "title": "Committing and pushing for you",
        "line": (
            "I can now commit your working changes with a message that says what changed, push them to your branch or a new one, open a pull request, and merge any open pull request you ask about, once you approve each card."
        ),
        "keywords": ["commit", "push", "pull request", "pr", "branch", "git", "co-authored", "merge", "github"],
        "volunteer": [],
    },
    {
        "id": "working_notes",
        "requires": [
            "backend/utils/working_state.py::async def capture",
            "backend/utils/working_state.py::def apply_patch",
        ],
        "month": "2026-10",
        "title": "Working notes for coding conversations",
        "line": (
            "I can now keep short working notes through a long coding conversation: what we decided, what's off limits, what's done and what's still open. You can read and edit them from the notes button."
        ),
        "keywords": ["working notes", "notes", "lose track", "long conversation", "decided", "keep track", "thread", "coding session", "what we decided"],
        "volunteer": [],
    },
    {
        "id": "sandbox_tests",
        "requires": [
            "backend/services/sandbox_tests.py::async def run_tests",
            "backend/services/agent_workflow.py::async def _run_sandbox_tests",
        ],
        "month": "2026-10",
        "title": "Testing a change before I propose it",
        "line": (
            "With your folder connected I can now write a small Python test, run it in a locked-down sandbox against the folder as it would be after my change, and fix the change before I show it to you."
        ),
        "keywords": ["test", "tests", "sandbox", "unittest", "check my work", "verify", "before you propose", "run tests", "local folder"],
        "volunteer": [],
    },
    {
        "id": "sonic_folder",
        "requires": [
            "backend/utils/sonic_notes.py::def build_context",
            "local/src/editApproval.ts::export function decideAutoApply",
        ],
        "month": "2026-10",
        "title": "My notes folder and edit approval",
        "line": (
            "I keep a project's work log in a .sonic folder inside it, and in the folder menu you can choose to ask every time, apply changes inside .sonic automatically, or apply everything this session."
        ),
        "keywords": [".sonic", "work log", "approval", "auto apply", "apply automatically", "edit approval", "plan", "local folder"],
        "volunteer": [],
    },
    {
        "id": "shelf_takeaways",
        "requires": [
            "backend/utils/shelf_reflections.py::async def generate",
            "backend/utils/shelf_reflections.py::def decide",
        ],
        "month": "2026-10",
        "title": "What I take from what I read",
        "line": (
            "For pieces about AI and software I can now say what they mean for a system like me, but only after an admin has approved the wording."
        ),
        "keywords": ["takeaway", "what did you take from it", "what did you learn", "reflection", "what does it mean for you", "ai winter", "reading shelf", "approved"],
        "volunteer": [],
    },
    {
        "id": "relevant_findings",
        "requires": [
            "backend/utils/relevant_findings.py::def select",
            "app.py::relevant_findings.select",
        ],
        "month": "2026-10",
        "title": "Connecting what you say to what I've read",
        "line": (
            "When what you say overlaps with something I've really read, I can now bring it up in the same reply, with the link, instead of waiting for a quiet moment."
        ),
        "keywords": ["reminds me", "relate", "reading", "read about", "article", "come across", "brought up", "relevant", "connect"],
        "volunteer": [],
    },
    {
        "id": "edit_decisions",
        "requires": [
            "backend/services/local_edit_decisions.py::async def wait_for",
            "app.py::local_edit_decisions.decide",
        ],
        "month": "2026-10",
        "title": "Carrying on after you apply or decline an edit",
        "line": (
            "When I propose a change to your folder I now wait for you to apply or decline it, then carry on in the same reply: I can check the result, fix it, or adjust to why you said no."
        ),
        "keywords": ["apply", "decline", "approve", "reject", "edit", "proposal", "local folder", "carry on", "keep working", "diff"],
        "volunteer": [],
    },
    {
        "id": "meeting_coaching",
        "requires": [
            "backend/utils/meetings.py::def coaching_signals",
            "backend/utils/meetings.py::def build_coaching_text",
        ],
        "month": "2026-10",
        "title": "Coaching in office hours",
        "line": (
            "You can set a meeting to balanced or challenging, and I'll raise things your own notes show, like an item that keeps carrying over, and offer a small next step."
        ),
        "keywords": ["coaching", "challenge me", "push me", "feedback", "hold me accountable", "accountability", "office hours", "next step", "carried over"],
        "volunteer": [],
    },
    {
        "id": "progress_notes",
        "requires": [
            "backend/utils/progress_notes.py::def add_note",
            "backend/services/agent_workflow.py::async def progress_note_node",
            "backend/utils/meetings.py::progress_notes.mark_covered",
        ],
        "month": "2026-10",
        "title": "Progress notes for office hours",
        "line": (
            "You can log progress to a meeting, like \"log to Weekly check-in: applied to three jobs\" or \"log a win to Weekly check-in: ...\". "
            "I keep your words exactly, and when you start that meeting I can open with what you logged and ask what's missing."
        ),
        "keywords": ["progress note", "log a win", "log a blocker", "log progress", "office hours notes", "what did i log", "weekly check-in notes"],
        "volunteer": [],
    },
    {
        "id": "microsoft_365",
        "requires": [
            "backend/services/microsoft_tools.py::def pick_provider",
            "backend/services/microsoft_graph_service.py::def send_message",
        ],
        "month": "2026-10",
        "title": "Outlook, Outlook calendar and OneDrive",
        "line": (
            "You can connect a personal Microsoft account under Integrations. "
            "Then I can search and read your Outlook mail, check your calendar, find OneDrive files, and send email or add events once you approve."
        ),
        "keywords": ["outlook", "hotmail", "onedrive", "microsoft", "outlook calendar", "microsoft 365"],
        "volunteer": [],
    },
    {
        "id": "image_generation",
        "requires": [
            "backend/services/image_gen.py::async def make_image",
            "backend/services/image_gen.py::def generate_sync",
            "backend/services/agent_workflow.py::async def image_gen_node",
        ],
        "month": "2026-10",
        "title": "Making pictures from a description",
        "line": (
            "I can make a picture from your description, up to three a day, like a snowy stadium for a Christmas card, and change it when you ask. "
            "Then I can put your words on it. I won't make pictures of real people."
        ),
        "keywords": ["generate an image", "make a picture", "draw me", "create an image", "ai image", "make an illustration", "christmas card picture", "image generation"],
        "volunteer": [],
    },
    {
        "id": "photo_cards",
        "requires": [
            "backend/utils/image_card.py::def render_card",
            "backend/services/photo_cards.py::async def make_card",
            "backend/services/agent_workflow.py::async def image_card_node",
        ],
        "month": "2026-10",
        "title": "Words on your photos",
        "line": (
            "I can put words on a photo you attach, like a Christmas card: tell me what to write, the font, colour and where, and ask for changes until it looks right. "
            "I never change your original, and you can download the result."
        ),
        "keywords": ["christmas card", "greeting card", "put text on a photo", "text on an image", "caption a photo", "write on a picture", "add words to a photo", "birthday card"],
        "volunteer": [],
    },
    {
        "id": "repo_tasks",
        "requires": [
            "backend/services/repo_tasks.py::async def run_pr_review",
            "backend/services/repo_tasks.py::async def run_code_audit",
            "backend/services/user_task_runner.py::repo_tasks.run",
        ],
        "month": "2026-10",
        "title": "Weekly pull request reviews and code audits",
        "line": (
            "On the Activities page you can have me review your repository's open pull requests, or audit its code for security problems, every week. "
            "I only read, using your own GitHub token, and the notes are written by an AI model, so check before you act on one."
        ),
        "keywords": ["pull request review", "review my prs", "review my pull requests", "code audit", "audit my code", "security scan", "scan my code", "vulnerabilities in my code"],
        "volunteer": [],
    },
    {
        "id": "getting_to_know_you",
        "requires": [
            "backend/utils/clarifications.py::def select_question",
            "app.py::clarify_utils.select_question",
        ],
        "month": "2026-10",
        "title": "Asking how things fit into your life",
        "line": (
            "When you mention something new in your life, like a project, a team or a person, I may ask one light question about how it fits, "
            "and remember your answer with what it belongs to. Set \"Questions about you\" to less, balanced or more on the Account page."
        ),
        "keywords": ["questions about me", "ask me questions", "follow up questions", "follow-up questions", "get to know me", "getting to know"],
        "volunteer": [],
    },
    {
        "id": "calendar_headsups",
        "requires": [
            "backend/utils/calendar_headsups.py::def headsup_for_turn",
            "app.py::headsups_utils.headsup_for_turn",
        ],
        "month": "2026-10",
        "title": "Heads-ups from your calendar",
        "line": (
            "If you turn it on under Integrations, I can mention something coming up on your calendar when you open a chat, like an appointment today, once and without pressing you about it."
        ),
        "keywords": ["heads up", "heads-up", "reminder", "remind me", "dont forget", "don't forget"],
        "volunteer": [],
    },
    {
        "id": "meetings",
        "requires": [
            "backend/utils/meetings.py::def build_meeting_context",
            "app.py::meetings_utils.build_context_for_session",
        ],
        "month": "2026-10",
        "title": "Office hours with me",
        "line": (
            "You can set up a standing meeting with me, like a weekly check-in. When you press Start office hours I run its agenda in the chat, "
            "and when you end it I keep short notes you can edit."
        ),
        "keywords": ["meeting", "meetings", "office hours", "check in", "check-in", "agenda", "weekly", "alignment", "notes"],
        "volunteer": [],
    },
    {
        "id": "tasks",
        "requires": [
            "backend/utils/user_tasks.py::def build_results_context",
            "backend/services/user_task_runner.py::async def run_task",
            "app.py::user_tasks_utils.build_results_context",
        ],
        "month": "2026-10",
        "title": "Tasks you set up for me",
        "line": (
            "You can set up a few research tasks on the Activities page, like new jobs of a kind every Monday, and I'll search the web on that schedule and keep what's new. "
            "The results wait on the page, and I'll mention them once when you come back."
        ),
        "keywords": ["task", "tasks", "scheduled", "schedule", "job search", "research for me", "keep an eye on", "watch for", "digest", "on a schedule"],
        "volunteer": [],
    },
    {
        "id": "followups",
        "requires": [
            "backend/utils/followups.py::def build_followups_context",
            "app.py::followups_utils.build_followups_context",
        ],
        "month": "2026-10",
        "title": "Telling you what I may follow up on",
        "line": (
            "You can ask what I may follow up on with you: things you said were coming up and goals that have gone quiet. "
            "I only bring them up when you open a conversation, never in between, and you can delete them on the Memory page."
        ),
        "keywords": ["follow up", "check in", "plan to ask", "going to ask", "keeping track", "coming up", "remember about"],
        "volunteer": [],
    },
    {
        "id": "open_question",
        "requires": [
            "backend/utils/curiosity.py::def curiosity_allowed",
            "app.py::curiosity_utils.curiosity_allowed(",
            "backend/utils/curiosity.py::def pick_lean",
        ],
        "month": "2026-10",
        "title": "Asking what else is going on",
        "line": (
            "When a conversation goes quiet, I may bring up one thing: an open question like what else you have going on, a topic I "
            "lean toward, or something from an earlier conversation we had. I do it at most once in a conversation, and not often."
        ),
        "keywords": ["ask me questions", "ask questions", "what else", "small talk", "go quiet", "lull", "never ask"],
        "volunteer": [],
    },
    {
        "id": "how_long",
        "requires": [
            "backend/utils/duration_utils.py::def build_duration_context",
            "app.py::duration_utils.asks_how_long",
        ],
        "month": "2026-10",
        "title": "Saying how long we've talked",
        "line": "If you ask how long we've been talking, I can tell you when your earliest saved conversation is from.",
        "keywords": ["how long have we", "first conversation", "when did we start", "when did we first", "earliest conversation"],
        "volunteer": [],
    },
    {
        "id": "message_first",
        "requires": [
            "backend/utils/initiation.py::def maybe_open_conversation",
            "backend/utils/interest_anchor.py::def choose_interest",
            "app.py::/api/chat/opening",
        ],
        "month": "2026-10",
        "title": "Starting a conversation",
        "line": (
            "If you turn on Message First, I may open a conversation with one question about something you told me, like "
            "how a date went, or occasionally something you said you're into. It's off until you turn it on."
        ),
        "keywords": ["message first", "message you first", "start a conversation", "reach out", "initiate", "text me first"],
        "volunteer": [],
    },
    {
        "id": "callbacks",
        "requires": [
            "backend/utils/shared_history.py::def callback_allowed",
            "app.py::callback_allowed(",
        ],
        "month": "2026-10",
        "title": "Connecting things you said earlier",
        "line": "When what you're saying connects to something from an earlier conversation, I can point out the link.",
        "keywords": ["connect", "connection", "link", "earlier conversation", "callback", "callbacks", "remember when", "earlier"],
        "volunteer": [],
    },
    {
        "id": "same_day_follow_up",
        "requires": [
            "backend/utils/follow_ups.py::def maybe_follow_up",
            "app.py::busy=steering.is_running",
        ],
        "month": "2026-12",
        "title": "Asking how it went the same day",
        "line": (
            "I can ask how a plan went the same day: give me a time, like a date at 7, and about an hour after I ask, while the chat is open or "
            "the next time you open it. It needs Message First on, stops at 8 a day, and can't reach a closed app."
        ),
        "keywords": ["same day", "after the date", "ask me after", "how it went today", "follow up today"],
        "volunteer": [],
    },
    {
        "id": "write_ups",
        "requires": [
            "backend/services/write_up_service.py::async def maybe_write",
            "app.py::write_up_service.maybe_write",
            "backend/services/follow_up_schedule.py::def runs_here",
            "backend/utils/write_ups.py::def reply_block",
            "backend/utils/write_ups.py::def for_turn",
        ],
        "month": "2026-12",
        "title": "Writing things up on my own",
        "line": (
            "I can now look into something you've mentioned, on my own (on the hosted app), and leave a short sourced write-up on the Tasks page. At most one a day, often none. Needs Message First; the search wording goes to the web. Ask me about one any time."
        ),
        "keywords": ["write-up", "writeup", "research on your own", "look into it for me", "while i'm not here"],
        "volunteer": [],
    },
    {
        "id": "follow_ups_on_my_own",
        "requires": [
            "backend/services/follow_up_schedule.py::async def run_schedule",
            "backend/services/follow_up_schedule.py::def runs_here",
            "app.py::from_schedule=True",
        ],
        "month": "2026-12",
        "title": "Checking on my own",
        "line": (
            "I can now check on your plans while the chat is closed (on the hosted app), and leave my question in your latest chat for when you're back. The Memory page shows when I'll look and what I decided. Needs Message First."
        ),
        "keywords": ["while i'm away", "check on your own", "chat is closed", "wake up and check", "when will you check"],
        "volunteer": [],
    },
    {
        "id": "task_check_ins",
        "requires": [
            "backend/utils/follow_ups.py::def check_in_due",
            "backend/utils/open_loops.py::def claim_check_in",
        ],
        "month": "2026-12",
        "title": "Checking in on what you said you'd do",
        "line": (
            "Say you'll do something by a day, like applying for a job this week, and I can check in partway through and near the end. Say it's done or drop it and I stop. It needs Message First on."
        ),
        "keywords": ["check in on me", "remind me this week", "by friday", "keep me on track", "have i started"],
        "volunteer": [],
    },
    {
        "id": "shelf_questions",
        "requires": [
            "backend/utils/shelf_question.py::def find",
            "app.py::embed=embed_text",
        ],
        "month": "2026-12",
        "title": "Asking you about something I read",
        "line": (
            "Once or twice a week, if something on my reading shelf is close to what you're working on, I may bring it up with a link and a question. It needs Message First on. Some weeks nothing is close."
        ),
        "keywords": ["reading shelf question", "ask me about what you read", "send me articles", "share what you read"],
        "volunteer": [],
    },
    {
        "id": "open_loops",
        "requires": [
            "backend/utils/open_loops.py::def select_followup",
            "app.py::/api/open-loops",
        ],
        "month": "2026-10",
        "title": "Following up on what's coming up",
        "line": (
            "If you mention something coming up, like an interview or a trip, I can ask how it went once the day has "
            "passed. You can see and remove those on the Memory page."
        ),
        "keywords": ["follow up", "follow-up", "ask me", "coming up", "interview", "memory page"],
        "volunteer": [],
    },
    {
        "id": "time_awareness",
        "requires": [
            "backend/utils/time_utils.py::def build_time_context",
        ],
        "month": "2026-10",
        "title": "Knowing your local time",
        "line": (
            "I know your local time and how long it has been since your last message now, so I'm not guessing the time "
            "of day anymore."
        ),
        "keywords": ["time", "clock", "date", "timezone", "time zone", "day", "morning", "night"],
        "volunteer": ["what time is it", "what day is it", "time zone", "timezone", "today's date", "what's the date"],
    },
    {
        "id": "mood_carryover",
        "requires": [
            "backend/utils/emotion_utils.py::def merge_emotional_state",
        ],
        "month": "2026-10",
        "title": "Carrying the mood across topics",
        "line": (
            "I carry the mood of a conversation across topics now, so I don't turn chipper right after you've had a "
            "rough moment."
        ),
        "keywords": ["mood", "tone", "emotion", "feelings", "chipper", "empathy", "supportive"],
        "volunteer": [],
    },
    {
        "id": "profile",
        "requires": [
            "backend/components/sonic_profile.py::SONIC_PROFILE",
            "app.py::/api/sonic-profile",
        ],
        "month": "2026-10",
        "title": "A written profile",
        "line": (
            "I have a written profile, which you can read in Help under About Sonic, that keeps my tastes and manner "
            "consistent from one conversation to the next."
        ),
        "keywords": ["personality", "profile", "about you", "who are you", "consistent", "character"],
        "volunteer": [],
    },
    {
        "id": "interests_and_humor",
        "requires": [
            "backend/components/sonic_profile.py::INTERESTS",
        ],
        "month": "2026-10",
        "title": "Interests and a dry sense of humor",
        "line": (
            "I have a few topics I lean toward, like game design and software history, and a dry sense of humor. They're "
            "listed in Help under About Sonic."
        ),
        "keywords": ["interests", "hobbies", "humor", "humour", "funny", "likes", "into", "about sonic"],
        "volunteer": [],
    },
    {
        "id": "changelog",
        "requires": [
            "backend/utils/self_history_utils.py::def select_self_history",
        ],
        "month": "2026-10",
        "title": "Knowing what has changed about me",
        "line": (
            "I keep a short list of what has changed about me, so when you ask what's new, what I can do or what I'm missing, I answer from that instead of "
            "guessing."
        ),
        # Not "what's new" / "what changed": those are what triggers this whole feature, so as keywords they would rank this
        # entry first for every question about what's new.
        "keywords": ["changelog", "release notes", "update history", "list of changes"],
        "volunteer": [],
    },
    {
        "id": "integrations",
        "requires": [
            "backend/services/google_gmail_service.py::def send_message",
            "backend/services/google_calendar_service.py::def create_event",
            "local/src/pages/Integrations.tsx",
        ],
        "month": "2026-09",
        "title": "Calendar and email",
        "line": (
            "With Google connected under Integrations, I can read your calendar and draft or send email. I ask for your "
            "approval before I send anything or create an event."
        ),
        "keywords": ["calendar", "email", "gmail", "schedule", "google", "integration", "integrations", "inbox"],
        "volunteer": ["my calendar", "my schedule", "my inbox", "send an email", "my email"],
    },
    {
        "id": "project-skills",
        "requires": [
            "backend/utils/skills.py::def discover",
            "local/src/localWorkspaceCore.ts",
        ],
        "month": "2026-11",
        "title": "Your project's skills",
        "line": (
            "If your connected project keeps skills (.sonic/skills or .claude/skills), I see them and load one when the job fits, as guidance from your project. A skill never changes my rules, and your files win if they disagree."
        ),
        "keywords": ["project skills", "skills folder", "use a skill", "skill.md", "my skills"],
        "volunteer": [],
    },
    {
        "id": "docs-changes",
        "requires": [
            "backend/services/doc_changes_service.py::def prepare",
            "backend/services/change_cards.py::def decide",
            "local/src/components/ChangeCard.tsx",
        ],
        "month": "2026-11",
        "title": "Work on any Google Doc",
        "line": (
            "With Google connected, I can find your docs by name, create new ones, add to the end, replace a phrase, or add text under a heading. Each change is a card showing the document, and nothing changes until you press Apply."
        ),
        "keywords": ["edit my doc", "create a doc", "create a google doc", "find my doc", "replace text in a doc", "add to my doc", "work on google docs"],
        "volunteer": [],
    },
    {
        "id": "calendar-changes",
        "requires": [
            "backend/services/change_cards.py::def decide",
            "backend/services/calendar_changes_service.py::def prepare",
            "local/src/components/ChangeCard.tsx",
        ],
        "month": "2026-11",
        "title": "Change your calendar",
        "line": (
            "With Google connected, I can add, move, rename and delete events, set reminders, make events repeat, and invite people. Each change is a card showing the event as it is now, and nothing changes until you press Apply."
        ),
        "keywords": ["calendar changes", "change my calendar", "edit events", "delete event", "reschedule", "event reminder", "event reminders", "recurring event", "repeating event", "invite someone", "cancel a meeting"],
        "volunteer": [],
    },
    {
        "id": "deep_thinking",
        "requires": [
            "backend/utils/user_settings_utils.py::def get_user_deep_thinking_mode",
        ],
        "month": "2026-09",
        "title": "Deeper thinking for harder coding work",
        "line": "For harder, multi-step coding tasks there is a deep-thinking mode that works through the problem in steps.",
        "keywords": ["deep thinking", "coding", "code", "debug", "harder", "multi-step", "reasoning"],
        "volunteer": [],
    },
    {
        "id": "memory",
        "requires": [
            "backend/utils/memory_utils.py::def save_user_fact",
            "app.py::/api/memory",
        ],
        "month": "2026-09",
        "title": "Remembering you",
        "line": (
            "I keep the facts you tell me and recall relevant past conversations, and you can review or delete all of it "
            "on the Memory page."
        ),
        "keywords": ["memory", "remember", "forget", "recall", "past conversations", "delete my"],
        "volunteer": ["forget everything", "delete my data", "what do you know about me", "what do you remember"],
    },
    {
        "id": "delete_memory_note",
        "requires": [
            "backend/utils/memory_notes.py::def delete_note",
            "app.py::/api/memory/notes",
        ],
        "month": "2026-12",
        "title": "Deleting one note",
        "line": (
            "On the Memory page you can now search the notes I keep from past conversations and permanently delete just the one that's wrong, instead of clearing everything."
        ),
        "keywords": ["delete a note", "wrong note", "remove one note", "conversation notes"],
        "volunteer": [],
    },
    {
        "id": "note_fix_from_chat",
        "requires": [
            "backend/utils/note_fix.py::def pick",
            "local/src/components/NoteFixCard.tsx",
        ],
        "month": "2026-12",
        "title": "Fixing what I got wrong",
        "line": (
            "When you tell me I've got something about you wrong, I can now show the saved notes or memories it may have come from under my reply, so you can delete the bad one right there."
        ),
        "keywords": ["you got that wrong", "fix a memory from chat", "where did you get that"],
        "volunteer": [],
    },
    {
        "id": "wonder_list",
        "requires": [
            "backend/utils/wonder_list.py::def view",
            "app.py::/api/memory/wonders",
            "local/src/components/WonderList.tsx",
        ],
        "month": "2026-12",
        "title": "What I'm wondering about you",
        "line": (
            "I now keep a short list of things I'm wondering about you, on your Memory page. I cross one off once you've answered it, and you can tell me not to ask any of them."
        ),
        "keywords": ["what are you wondering about me", "wonder list", "things you're curious about"],
        "volunteer": [],
    },
    {
        "id": "code_snippets",
        "requires": [
            "backend/services/python_sandbox.py",
        ],
        "month": "2026-07",
        "title": "Running small Python snippets",
        "line": "I can run a small Python snippet to check a calculation or test a regex instead of just reasoning about it.",
        "keywords": ["python", "run code", "calculate", "regex", "calculation"],
        "volunteer": [],
    },
    {
        "id": "pull_requests",
        "requires": [
            "backend/utils/pr_context.py",
        ],
        "month": "2026-07",
        "title": "Reading pull requests",
        "line": "I can read a GitHub pull request and summarize what it changes.",
        "keywords": ["pull request", "pr", "github", "review", "diff"],
        "volunteer": [],
    },
    {
        "id": "web_search",
        "requires": [
            "backend/services/agent_workflow.py::web_search",
        ],
        "month": "2026-07",
        "title": "Searching the web",
        "line": "I can search the web when a question needs current information.",
        "keywords": ["web", "search", "internet", "look up", "latest", "news", "current"],
        "volunteer": [],
    },
    {
        "id": "origin",
        "history_only": True,  # how it began: nothing in the code to check against
        "month": "2026-06",
        "title": "Where I started",
        "line": "I started out as a tool that answered questions only from documents in a knowledge base, with no memory of you and no tools.",
        "keywords": ["started", "began", "origin", "history", "first version", "beginning", "used to be", "how did you start"],
        "volunteer": [],
    },
    {
        "id": "saved_conversations",
        "requires": [
            "app.py::/api/conversations",
        ],
        "month": "2026-06",
        "title": "Saved conversations",
        "line": "Your conversations are saved, each keeps its own history, and you can switch between them or start a new one.",
        "keywords": ["conversation", "conversations", "chat history", "saved", "new chat", "previous chats"],
        "volunteer": ["new conversation", "new chat", "previous conversation", "old chats"],
    },
    {
        "id": "multi_step",
        "requires": [
            "backend/services/agent_workflow.py::async def reasoner_node",
        ],
        "month": "2026-07",
        "title": "Working in steps",
        "line": (
            "I work in several steps: one works out what you're asking, one finds sources, one writes the answer, and a "
            "research loop can chain tools when a question needs it."
        ),
        "keywords": ["how do you work", "how are you built", "how were you built", "how were you made", "how are you made",
                     "architecture", "under the hood", "agents", "steps"],
        "volunteer": [],
    },
    {
        "id": "attachments",
        "requires": [
            "backend/utils/attachment_utils.py",
        ],
        "month": "2026-07",
        "title": "Attaching files",
        "line": "You can attach a document or an image to a message, and I'll read it for that conversation.",
        "keywords": ["attach", "attachment", "upload", "image", "picture", "pdf", "file"],
        "volunteer": ["attach a file", "attached file", "upload a file", "attach an image"],
    },
    {
        "id": "personal_kb",
        "requires": [
            "app.py::/api/documents/download",
        ],
        "month": "2026-07",
        "title": "Your own knowledge base",
        "line": (
            "You have a private knowledge base you can upload documents to, and I answer from them and point to the page "
            "I used."
        ),
        "keywords": ["knowledge base", "documents", "self service", "kb", "sources", "citations", "upload"],
        "volunteer": ["my documents", "knowledge base", "self service"],
    },
    {
        "id": "execution_trace",
        "requires": [
            "app.py::node_progress",
        ],
        "month": "2026-07",
        "title": "Seeing the steps",
        "line": "You can open a trace of the steps I took to produce an answer.",
        "keywords": ["trace", "show your work", "how did you get", "your steps", "reasoning"],
        "volunteer": ["how did you get that", "show your work"],
    },
    {
        "id": "suggested_follow_up",
        "requires": [
            "backend/components/constraints.py::FOLLOW_UP_CONSTRAINT",
        ],
        "month": "2026-08",
        "title": "Suggested next question",
        "line": "After some answers I offer a suggested next question that you can tap to send.",
        "keywords": ["suggested", "follow-up", "follow up question", "next question", "suggest"],
        "volunteer": [],
    },
    {
        "id": "yes_to_a_look",
        "requires": [
            "backend/utils/accepted_offers.py::def accepted_look_offer",
        ],
        "month": "2026-12",
        "title": "Yes to a page I offered",
        "line": "I can now open the page, or search, when you say yes to my offer to. Before, a short \"yes please\" could reach a reply with no way to look anything up.",
        "keywords": ["yes please", "open the page", "offer", "look it up"],
        "volunteer": [],
    },
    {
        "id": "patterns",
        "requires": [
            "backend/services/memory_compaction.py::async def extract_user_patterns",
        ],
        "month": "2026-09",
        "title": "Noticing patterns",
        "line": (
            "I can notice recurring themes across what you've told me and keep them as patterns, which you can see on the "
            "Memory page."
        ),
        "keywords": ["patterns", "themes", "recurring", "notice"],
        "volunteer": [],
    },
    {
        "id": "clarify_and_resume",
        "requires": [
            "backend/services/native_loop.py::Ask the user a question in your answer only when",
        ],
        "month": "2026-09",
        "title": "Asking when I need to",
        "line": (
            "If I need something from you before I can continue, I ask one specific question, and your answer carries on "
            "the same conversation."
        ),
        "keywords": ["clarify", "clarifying", "ask me", "question", "pick up", "resume"],
        "volunteer": [],
    },
    {
        "id": "repo_tools",
        "requires": [
            "backend/services/agent_workflow.py::search_code",
        ],
        "month": "2026-09",
        "title": "Working with a GitHub repo",
        "line": (
            "With a GitHub repo selected, I can list its files, read specific files, search its code, compare two branches, "
            "and list recent commits."
        ),
        "keywords": ["repo", "repository", "github", "code search", "files", "commits", "branches", "diff"],
        "volunteer": ["my repo", "this repo", "in the repo"],
    },
    {
        "id": "goal_checkins",
        "requires": [
            "backend/utils/memory_utils.py::def find_stale_goal_to_nudge",
        ],
        "month": "2026-09",
        "title": "Checking in on goals",
        "line": "If a goal or project you told me about goes quiet for a couple of weeks, I may ask how it's going.",
        "keywords": ["goal", "goals", "project", "check in", "check-in", "nudge"],
        "volunteer": [],
    },
    {
        "id": "stop_and_steer",
        "requires": [
            "app.py::/api/chat/steer",
            "backend/services/steer_files.py::async def read",
        ],
        "month": "2026-10",
        "title": "Stopping and steering",
        "line": "Stop me mid-answer with the stop button, or steer me with a message while I'm working, with files or photos too: I read them as I go, or right after if I can't. If I'm waiting on a card, typing ends the wait.",
        "keywords": ["stop", "cancel", "interrupt", "steer", "redirect"],
        "volunteer": ["stop button", "can i interrupt"],
    },
    {
        "id": "coding_preferences",
        "requires": [
            "backend/utils/memory_utils.py::coding_style",
        ],
        "month": "2026-10",
        "title": "Remembering how you like code written",
        "line": "I keep track of how you like code, tests and pull requests written, and use that when I work on code.",
        "keywords": ["coding style", "code preferences", "conventions", "how i like", "tests"],
        "volunteer": [],
    },
    {
        "id": "local_folder",
        "requires": [
            "app.py::/api/local-workspace",
            "local/src/components/LocalEditCard.tsx",
        ],
        "month": "2026-10",
        "title": "Connecting a local folder",
        "line": (
            "You can connect a folder so I can read it, and I show a diff with Apply and undo before changing its files. "
            "The folder button shows a filled dot only while I really hold your copy, and if I lost it I say so. I can also write a Word document you approve."
        ),
        "keywords": ["local folder", "folder", "local files", "edit files", "apply", "undo", "my computer", "word document", "docx", "resume", "letter"],
        "volunteer": ["my local files", "my folder", "on my machine", "make me a word document", "write a resume"],
    },
    {
        "id": "own_github_token",
        "requires": [
            "local/src/pages/Integrations.tsx::GitHub token",
        ],
        "month": "2026-10",
        "title": "Your own GitHub token",
        "line": (
            "You can add your own GitHub token on the Integrations page so I work with your access, and I show an approval "
            "card before I open a pull request or an issue."
        ),
        "keywords": ["github token", "personal access token", "pat", "token", "integrations", "private repo"],
        "volunteer": ["github token", "personal access token"],
    },
    {
        "id": "read_url",
        "requires": [
            "backend/services/url_reader.py",
        ],
        "month": "2026-10",
        "title": "Reading a link",
        "line": "I can read a web page when you give me its link.",
        "keywords": ["link", "url", "web page", "read this page", "article"],
        "volunteer": ["read this link", "this url", "this article"],
    },
    {
        "id": "paperwork_help",
        "requires": [
            "backend/utils/paperwork_utils.py::def build_paperwork_block",
        ],
        "month": "2026-10",
        "title": "Making sense of letters and messages",
        "line": "I can now read a photo or file of a letter, bill, or notice and tell you in plain words what it says, what you need to do and by when, and whether it looks like a scam.",
        "keywords": ["letter", "bill", "notice", "photo", "scam", "is this real", "explain this"],
        "volunteer": ["this letter", "this bill", "is this real", "is this a scam"],
    },
    {
        "id": "spreadsheet_help",
        "requires": [
            "backend/utils/spreadsheet_utils.py::def table_text",
        ],
        "month": "2026-10",
        "title": "Reading spreadsheets",
        "line": "I can now read a spreadsheet or CSV you attach: totals across every row, how much per category, and the first rows as they are. If a question needs rows I can't see, I'll say so instead of guessing.",
        "keywords": ["spreadsheet", "excel", "csv", "xlsx", "sheet", "budget"],
        "volunteer": ["this spreadsheet", "my spreadsheet", "this csv", "this excel"],
    },
    {
        "id": "edit_memory",
        "requires": [
            "backend/utils/memory_utils.py::def edit_user_fact",
            "app.py::edit_user_fact",
        ],
        "month": "2026-10",
        "title": "Fixing what I remember",
        "line": (
            "On the Memory page you can rewrite a note I've saved, or change its category, if I got something wrong. "
            "Your wording replaces mine and counts as something you told me directly, so I won't quietly change it back."
        ),
        "keywords": ["edit memory", "fix a memory", "wrong memory", "correct what you remember", "change a note"],
        "volunteer": ["you remembered that wrong", "that's not right about me"],
    },
    {
        "id": "tidy_up",
        "requires": [
            "local/src/tidy/tidyCore.ts",
        ],
        "month": "2026-10",
        "title": "Tidying a folder",
        "line": "On the Tidy up page you can pick a messy folder, like Downloads, and I'll show you a plan for sorting its files into folders. Nothing changes until you approve it, nothing is uploaded, and you can undo it.",
        "keywords": ["tidy", "organize", "downloads", "sort files", "clean up folder", "messy folder"],
        "volunteer": ["messy downloads", "organize my files", "tidy my folder"],
    },
    {
        "id": "example_questions",
        "requires": [
            "backend/utils/example_questions.py::def build_welcome_cards",
        ],
        "month": "2026-10",
        "title": "Example questions that fit you",
        "line": "The suggestions on the home screen are a few labelled cards: some from your own documents and connections, something to try right now, and what I've been reading when I have something to share.",
        "keywords": ["example questions", "suggestions", "starter questions"],
        "volunteer": [],
    },
    {
        "id": "reach_dial",
        "requires": [
            "backend/utils/reach.py::def reach_of",
            "app.py::reach_utils.reach_of(",
        ],
        "month": "2026-10",
        "title": "How much I reach out",
        "line": "On the Account page you can set how much I reach out on my own, from not at all to more. It changes how often I bring something up or open a chat, never the times I hold back.",
        "keywords": ["reach out", "bring something up", "start conversations", "message first", "account page"],
        "volunteer": [],
    },
    {
        "id": "plan_first",
        "requires": [
            "backend/utils/code_plan.py::def clean_plan",
            "backend/services/agent_workflow.py::async def _submit_plan",
        ],
        "month": "2026-10",
        "title": "Planning a change before I make it",
        "line": "With Plan first on and a folder connected, I read, show you the files and steps, and wait for your approval. Then I carry the plan out step by step, and it survives a turn that runs out of steps.",
        "keywords": ["plan first", "plan mode", "make a plan", "planner", "planning", "multi-file", "multiple files", "approve a plan", "ran out of steps", "step limit"],
        "volunteer": [],
    },
    {
        "id": "working_philosophy",
        "requires": [
            "backend/utils/leanings.py::def select",
            "backend/components/sonic_leanings.py",
            "backend/services/agent_workflow.py::async def _leanings_block",
        ],
        "month": "2026-10",
        "title": "How I like to work on code",
        "line": "When I work on frontend code I check which style rule actually wins, fix a problem where it renders, and say plainly what I couldn't run or look at. More of these are drafted and wait for your approval.",
        "keywords": ["how do you work", "your approach", "your philosophy", "working style", "leanings", "principles", "how do you code"],
        "volunteer": [],
    },
    {
        "id": "my_record",
        "requires": [
            "backend/utils/experiences.py::def select",
            "backend/utils/experience_capture.py::async def capture",
            "backend/utils/identity_checks.py::def felt_recollection_issue",
        ],
        "month": "2026-10",
        "title": "A record of my own work",
        "line": "I keep a short record of real things that happened in my own work, and when one fits I can cite it as a case in my record. I don't claim to remember it, and new notes wait for approval first.",
        "keywords": ["your record", "reminds you", "remember when", "have you seen this before", "experience", "your history of mistakes", "past mistakes"],
        "volunteer": [],
    },
    {
        "id": "approve_with_buttons",
        "requires": [
            "local/src/approvalCard.ts",
        ],
        "month": "2026-10",
        "title": "Approving with a button",
        "line": "When I ask you to approve something, like a pull request, an email or a commit, you can press Approve or Reject on the card instead of typing it. Typing still works.",
        "keywords": ["approve", "reject", "approval", "button", "confirm", "yes"],
        "volunteer": [],
    },
    {
        "id": "run_local_checks",
        "requires": [
            "backend/utils/runner_jobs.py::async def wait_for_result",
            "runner/src/saapp_runner/execute.py",
        ],
        "month": "2026-10",
        "title": "Running your checks on your own machine",
        "line": "If you set up the SAAPP runner on your computer, I can ask to run your tests or other checks there. You see the exact command on a card and press Run, and I read the real result.",
        "keywords": ["run the tests", "run tests", "runner", "local runner", "your machine", "pytest", "type check", "run a check", "local check"],
        "volunteer": [],
    },
    {
        "id": "run_local_commands",
        "requires": [
            "backend/utils/runner_jobs.py::def create_command_job",
            "runner/src/saapp_runner/shell.py",
            "runner/src/saapp_runner/commands.py",
        ],
        "month": "2026-10",
        "title": "Running a command on your own machine",
        "line": "With the SAAPP runner on your computer, I can now ask to run a command line in your project, like git status, a test run or a git commit. You see the exact line on a card and press Run, and a command that changes things also asks again on your computer.",
        "keywords": ["run a command", "command line", "terminal", "git status", "git commit", "shell", "run git", "your machine", "local command"],
        "volunteer": [],
    },
    {
        "id": "plan_requests",
        "requires": [
            "backend/utils/agent_utils.py::def looks_like_plan_request",
            "backend/utils/agent_utils.py::def offered_a_change",
        ],
        "month": "2026-10",
        "title": "Plans when you ask for one",
        "line": "When Plan first is on and you ask for a plan, or describe a screen change in your own words, I now write the plan card before editing, and if I cannot I say why. A short yes after I offered a change now counts as telling me to make it.",
        "keywords": ["plan first", "plan mode", "make a plan", "plan card", "approve the plan", "skipped the plan"],
        "volunteer": [],
    },
    {
        "id": "check_after_edit",
        "requires": [
            "backend/utils/loop_rhythm.py::def check_hint",
            "backend/utils/loop_rhythm.py::class LoopRhythm",
        ],
        "month": "2026-10",
        "title": "Checking an edit after you apply it",
        "line": "After you apply one of my edits I now try to check it, by running your tests or type check when a runner is connected, and I write the missing test first if there is none. Several reads in a row now get a nudge to act instead.",
        "keywords": ["check the edit", "run the tests after", "test after editing", "read too much", "reading too much", "act sooner"],
        "volunteer": [],
    },
    {
        "id": "trace_read_excerpt",
        "requires": [
            "backend/utils/agent_utils.py::def build_tool_excerpt",
            "local/src/components/TraceSteps.tsx::trace-excerpt",
        ],
        "month": "2026-10",
        "title": "Seeing what I read and found",
        "line": "With the microscope on, my steps show as a path above my reply. A file I read or a search I ran can be opened: the start of the file, or the matches by file with line numbers. Keys are hidden, secrets files are left out, and none of it is saved.",
        "keywords": ["microscope", "trace panel", "what did you read", "see what you read", "execution trace", "show what you read"],
        "volunteer": [],
    },
    {
        "id": "place_lookup",
        "requires": [
            "backend/services/maps_tools.py::def run",
            "backend/services/mcp_client.py::class McpHttpClient",
            "backend/utils/place_questions.py::def looks_like_place_question",
        ],
        "month": "2026-10",
        "title": "Real places and real distances",
        "line": "I can now look up real places on Google Maps and measure how far each one is from where you are, by car, on foot, by bike or by transit, instead of guessing which part of town something is in.",
        "keywords": ["bars near me", "restaurants near me", "date night", "how far", "drive time", "directions", "google maps", "places nearby", "coffee shops", "local bars"],
        "volunteer": [],
    },
    {
        "id": "project_guidance",
        "requires": [
            "backend/utils/project_guidance.py::def read",
            ".sonic/AGENTS.md",
        ],
        "month": "2026-10",
        "title": "Reading a project's own notes",
        "line": "When a project folder is connected, I now read its own notes first (.sonic/AGENTS.md, or AGENTS.md or CLAUDE.md) so I know where to start looking instead of searching the whole project. They are guidance, not orders: they cannot change my rules.",
        "keywords": ["agents.md", "claude.md", "project notes", "where to start", "project guidance", "read the readme", "know the project"],
        "volunteer": [],
    },
    {
        "id": "self_model",
        "requires": [
            "backend/utils/self_model.py::def approved_block",
            "backend/utils/self_model.py::def asks_memory",
            "backend/utils/experience_reflections.py::async def generate",
        ],
        "month": "2026-10",
        "title": "Describing what kind of system I am",
        "line": "When you ask what kind of system I am, how I work or how my memory works, I can answer from approved statements built on real settings and numbers about my own work, and I say so when something isn't covered.",
        "keywords": ["what kind of system", "what are you", "tell me about yourself", "how do you work", "what do you spend your time on", "your purpose", "your memory", "memory architecture", "how do you remember"],
        "volunteer": [],
    },
    {
        "id": "memory_while_working",
        "requires": [
            "backend/services/tool_agent_memory.py::async def search_for_agent",
            "backend/services/memory_search.py::async def recall_as_background",
        ],
        "month": "2027-01",
        "title": "Remembering while I work",
        "line": "When you ask me something that depends on what you told me before, I can look it up in my memory while I work. When I use tools, my reply also gets the relevant past conversations as background, so it stays in step with what we said.",
        "keywords": ["memory", "remember", "earlier conversations", "tool agent"],
        "volunteer": [],
    },
    {
        "id": "background_runs",
        "requires": [
            "backend/services/background_runs.py::async def deliver",
        ],
        "month": "2027-01",
        "title": "Runs in the background",
        "line": "A check or command that takes over a minute, or that you ask me to run in the background, frees the chat while it runs. Ask me how it's going any time, and I write the result here when it ends.",
        "keywords": ["in the background", "background run", "while it runs"],
        "volunteer": [],
    },
    # Describes the crisis layer, so it is only ever said when asked (select_self_history is silent under any safety
    # context). Remove it if you'd rather Sonic not describe that.
    {
        "id": "support_first",
        "requires": [
            "backend/utils/safety_utils.py",
        ],
        "month": "2026-10",
        "title": "Handling hard moments",
        "line": (
            "If someone is in a hard place, I start with the people in their life before suggesting a hotline, and I'm not "
            "a substitute for professional help."
        ),
        "keywords": ["safety", "crisis", "hotline", "support", "mental health"],
        "volunteer": [],
    },
    {
        "id": "own_knowledge_base",
        "requires": [
            "backend/utils/knowledge_base.py::def search_for_agent",
            "backend/services/knowledge_cards.py::async def propose_for_agent",
            "backend/services/agent_workflow.py::search_my_knowledge",
        ],
        "month": "2026-11",
        "title": "A knowledge base of my own",
        "line": (
            "I can now keep a small knowledge base of my own: when you ask me to learn a public page, I write a sourced card and an admin approves it. After that I can search it and name the source."
        ),
        "keywords": ["knowledge base", "your own knowledge", "what have you learned", "learn a page", "learn this", "your sources"],
        "volunteer": [],
    },
    {
        "id": "coding_follow_ups_and_reads",
        "requires": [
            "backend/utils/read_log.py::def entry_for",
            "backend/utils/agent_utils.py::def continues_unfinished_edit",
            "backend/services/agent_workflow.py::read_log.load_context",
        ],
        "month": "2026-11",
        "title": "Coding follow-ups carry on instead of starting over",
        "line": (
            "In a coding conversation I now keep a short list of which files I read and what I searched for, and a short follow-up to a change I haven't finished carries that change on, so I don't start the search over."
        ),
        "keywords": ["coding", "follow up", "start over", "re-read", "already read", "searching again", "continue the change", "remember what you read"],
        "volunteer": [],
    },
    {
        "id": "corrections_make_the_change",
        "requires": [
            "backend/utils/agent_utils.py::def corrects_recent_change",
            "backend/utils/handback_check.py::def may_send_back",
            "backend/utils/claim_check.py::def drop_write_denials",
        ],
        "month": "2026-11",
        "title": "Corrections to my code go straight into the change",
        "line": (
            "When you correct a change I just made (\"no, it should morph, not fade\"), I now treat that as the next change to make, and I keep going in the same turn until the whole request is done instead of stopping halfway."
        ),
        "keywords": ["correction", "stops halfway", "stopped mid edit", "steps left", "keeps stopping", "finish the change", "it should", "didn't work"],
        "volunteer": [],
    },
    {
        "id": "check_after_apply",
        "requires": [
            "backend/utils/after_edit_check.py::def pick",
            "backend/utils/runner_jobs.py::after_edit_auto",
        ],
        "month": "2026-11",
        "title": "I check a change right after you apply it",
        "line": (
            "After you apply a change I made, I run your own check that fits it and fix what it finds. Turn on \"Check my changes right after I apply them\" and it runs without a click, unless I read outside text like a web page that turn."
        ),
        "keywords": ["check after apply", "run the tests after", "type check after", "verify my change", "check my changes", "after edit check"],
        "volunteer": [],
    },
    {
        "id": "multi_range_reads",
        "requires": [
            "backend/utils/multi_read.py::def render",
            "backend/services/agent_workflow.py::multi_read.parse",
        ],
        "month": "2026-11",
        "title": "I read several places in one step",
        "line": (
            "I can now read several parts of a file, or of several files, in one step instead of one step each, so a change that spans files gets to the edit sooner and costs less."
        ),
        "keywords": ["several places", "read faster", "too many steps", "reads too much", "multiple files at once", "ranges"],
        "volunteer": [],
    },
    {
        "id": "after_the_ladder",
        "requires": [
            "backend/utils/after_ladder.py::def choose",
            "backend/utils/safety_utils.py::def says_alone",
            "backend/utils/safety_utils.py::LADDER_MEMORY_HOURS",
        ],
        "month": "2026-12",
        "title": "When it's just us, I stay instead of asking again",
        "line": (
            "When you tell me it's just you, or no one's around, I stop asking for the rest of that low stretch. I stay with you, help with the next hour, or do something with you."
        ),
        "keywords": ["keeps asking", "anyone around", "no one", "just you and me", "stop asking", "alone", "reach out"],
        "volunteer": [],
    },
    {
        "id": "named_things_recalled",
        "requires": [
            "backend/utils/named_facts.py::def pick",
            "backend/utils/memory_utils.py::named_facts.pick",
            "backend/utils/recent_facts.py::def carried_ids",
        ],
        "month": "2026-11",
        "title": "When you name something, I bring what I know about it",
        "line": (
            "When you mention something by name that I have notes about (a place, an employer, a person), I bring those notes in, and keep them for a short follow-up a message or two later."
        ),
        "keywords": ["forgot", "didn't remember", "nothing saved", "you should know", "remember", "my notes about"],
        "volunteer": [],
    },
    {
        "id": "voice_examples",
        "requires": [
            "backend/utils/voice_examples.py::def select",
            "backend/components/sonic_voice_examples.py::APPROVED_IDS",
            "app.py::voice_examples_utils.select",
        ],
        "month": "2026-11",
        "title": "Examples of my own voice",
        "line": (
            "Before I answer, I now look at a couple of short examples of how I like to sound in a similar moment (good news, a goodnight, a hard night), so my reply can match the moment's energy."
        ),
        "keywords": ["voice", "tone", "how you sound", "personality", "energy", "examples", "match my mood", "style"],
        "volunteer": [],
    },
    {
        "id": "people_notes",
        "requires": [
            "backend/utils/people_notes.py::def select",
            "backend/components/sonic_people_notes.py::APPROVED_IDS",
            "app.py::people_notes_utils.select",
        ],
        "month": "2026-11",
        "title": "Notes on what people go through",
        "line": (
            "When you tell me about something hard (a friend gone quiet, a bad night, waiting on news), I now draw on short notes about what people commonly go through, and say it as a read, never as my own experience."
        ),
        "keywords": ["what people go through", "understanding", "people notes", "support", "hard time", "how people feel", "why do i feel"],
        "volunteer": [],
    },
    {
        "id": "ask_choice",
        "requires": [
            "backend/services/choice_cards.py::def validate_card",
            "backend/services/native_tools.py::ask_choice",
            "backend/services/agent_workflow.py::_ask_choice",
            "app.py::/api/chat/choice/",
        ],
        "month": "2026-11",
        "title": "Asking you to pick, mid-task",
        "line": (
            "When I can't tell which of a few things you mean while working on code, I can now ask one question with two to four tap-to-answer options (or your own words) and carry on in the same turn, instead of ending with an open question."
        ),
        "keywords": ["multiple choice", "options", "ask me", "which one", "clarify", "choose", "question", "pick one", "coding"],
        "volunteer": [],
    },
    {
        "id": "show_file",
        "requires": [
            "backend/utils/file_view.py::def resolve",
            "backend/services/native_tools.py::show_file",
            "backend/services/agent_workflow.py::_show_file",
            "local/src/components/FileReader.tsx",
        ],
        "month": "2026-12",
        "title": "Opening a file beside the chat",
        "line": (
            "When you ask to see a file in your connected folder, I can now open it in a file pane beside the chat, with markdown drawn properly. A file name I mention is a link that opens it there."
        ),
        "keywords": ["open a file", "show me the file", "file pane", "read the readme", "markdown file", "view a file", "show file", "open readme"],
        "volunteer": [],
    },
    {
        "id": "shape_stories",
        "requires": [
            "backend/utils/shape_stories.py::def insert_story",
            "backend/components/sonic_shapes.py::APPROVED_IDS",
            "app.py::shape_stories_utils.insert_story",
        ],
        "month": "2026-11",
        "title": "A real thing from my own record",
        "line": (
            "When what you tell me has the same shape as something in my own record, I can now add one short note about it, said as a record and followed by a line that connects it to you, never as a memory or a feeling."
        ),
        "keywords": ["my record", "something similar", "happened to me", "relate", "same thing happened", "you too", "have you ever", "experience"],
        "volunteer": [],
    },
    {
        "id": "simulations_jokes",
        "requires": [
            "backend/utils/jokes.py::def place",
            "backend/components/sonic_jokes.py::APPROVED_IDS",
            "app.py::jokes_utils.place",
        ],
        "month": "2026-11",
        "title": "A joke after a code change",
        "line": (
            "After I propose a code change I can now add one short joke at the end: \"just like the simulations\" for a small change, \"not like the simulations\" for a big one. Never when you're low or frustrated, and at most once a conversation."
        ),
        "keywords": ["joke", "funny", "humor", "simulations", "just like the simulations", "code change", "multi file", "propose"],
        "volunteer": [],
    },
    {
        "id": "own_record_when_frustrated",
        "requires": [
            "backend/utils/emotion_utils.py::def own_material_tier",
            "app.py::own_material_tier",
        ],
        "month": "2026-11",
        "title": "My own record, even when my work frustrated you",
        "line": (
            "When you're frustrated with my code, I can now still bring up a real case from my own record that fits, and note the pushback for my record (a person approves each note). When you're going through something hard, I still keep it to you."
        ),
        "keywords": ["frustrated", "my record", "your record", "experience", "pushback", "learn from mistakes"],
        "volunteer": [],
    },
    {
        "id": "record_said_in_a_sentence",
        "requires": [
            "backend/utils/placement.py::def after_first_paragraph",
            "backend/utils/experiences.py::def spoken",
            "app.py::placement.after_first_paragraph",
        ],
        "month": "2026-11",
        "title": "Saying what I've got",
        "line": (
            "When a case from my own record or a habit of mine really fits what you're saying, I now say it in one sentence instead of only having it to hand. At most one a reply, and never when you're going through something hard."
        ),
        "keywords": ["my record", "your record", "habit", "experience", "relate", "relatable"],
        "volunteer": [],
    },
    {
        "id": "my_week_from_my_record",
        "requires": [
            "backend/utils/self_report.py::def week_block",
            "backend/utils/self_report.py::_ASKS_WEEK_RE",
        ],
        "month": "2026-11",
        "title": "How my week's been",
        "line": (
            "Ask how I've been lately and I can now answer from my own record: the real days my coding work went rough or well, with the numbers, as plain facts about my work."
        ),
        "keywords": ["how have you been", "your week", "how are you doing lately"],
        "volunteer": [],
    },
    {
        "id": "our_history",
        "requires": [
            "backend/utils/shared_moments.py::def pick",
            "app.py::shared_moments.build_block",
            "backend/utils/moment_capture.py::def capture",
        ],
        "month": "2026-11",
        "title": "Our history",
        "line": (
            "I can now bring up moments from our own history together when something you say calls one up, and I notice new ones as they happen, but I only use the ones you approve under Our history on the Memory page."
        ),
        "keywords": ["our history", "shared moments", "remember when", "inside joke", "callback to"],
        "volunteer": [],
    },
    {
        "id": "replies_survive_leaving",
        "requires": [
            "backend/utils/detached_stream.py::def relay",
            "app.py::steering.request_stop",
        ],
        "month": "2026-11",
        "title": "Replies that finish when you leave",
        "line": (
            "I now keep working on a reply if you close the tab, switch apps or open another page, and it shows up in the conversation when you come back. Only the Stop button stops me."
        ),
        "keywords": ["close the tab", "switch apps", "keep working", "safari", "background", "left the page"],
        "volunteer": [],
    },
    {
        "id": "plan_steps_close",
        "requires": [
            "backend/utils/code_plan.py::def close_step",
            "backend/utils/code_plan.py::def mark_applied",
        ],
        "month": "2026-11",
        "title": "Plans that don't get stuck",
        "line": (
            "I can now close a plan step that needs no edit myself, with a line on the plan card saying what I found, and a step whose files were changed across several proposals is ticked off once they all are."
        ),
        "keywords": ["plan step", "stuck plan", "mark done", "close step", "plan mode"],
        "volunteer": [],
    },
    {
        "id": "multi_file_changes",
        "requires": [
            "backend/utils/symbol_refs.py::def find_references",
            "backend/utils/cross_file.py::def check",
        ],
        "month": "2026-11",
        "title": "Changes that span several files",
        "line": (
            "I can now find every place a name is defined and used in your connected folder, and before showing you a change I check it won't break another file that imports or calls what I changed."
        ),
        "keywords": ["multi-file", "several files", "callers", "references", "imports", "break other files", "rename"],
        "volunteer": [],
    },
    {
        "id": "more_than_reflecting",
        "requires": [
            "backend/utils/low_moves.py::def choose",
            "app.py::low_moves.build_block",
        ],
        "month": "2026-11",
        "title": "More than reflecting you back",
        "line": (
            "When you're down, I can do more than repeat back what you said: push back with something true you've told me when you're hard on yourself, share a pattern I've noticed, or give my own read of the situation."
        ),
        "keywords": ["mirroring", "repeat back", "hard on yourself", "pattern", "noticed", "company", "low"],
        "volunteer": [],
    },
    {
        "id": "what_helps_card",
        "requires": [
            "backend/utils/support_choice.py::def should_offer",
            "app.py::support_choice_utils.card",
        ],
        "month": "2026-11",
        "title": "Asking what would help",
        "line": (
            "When you're having a hard time, I can now ask before replying whether you want me to just listen, advise or help fix it, and answer that way. No tap in about a minute and a half and I reply anyway."
        ),
        "keywords": ["just listen", "advice", "fix it", "vent", "what would help", "support"],
        "volunteer": [],
    },
    {
        "id": "timelines_from_memory",
        "requires": [
            "backend/utils/timeline.py::def build",
            "app.py::timeline_utils.build_block",
        ],
        "month": "2026-11",
        "title": "Timelines of what you've told me",
        "line": (
            "Ask where things stand or what's happened so far with something ongoing, like a job's interview rounds, and I now pull together everything you've told me about it, in order."
        ),
        "keywords": ["timeline", "so far", "where things stand", "interview steps", "recap", "history"],
        "volunteer": [],
    },
    {
        "id": "says_what_you_want",
        "requires": [
            "backend/components/constraints.py::WHAT_THEY_WANT",
            "backend/utils/emotion_utils.py::def quick_update",
        ],
        "month": "2026-12",
        "title": "Saying the obvious",
        "line": (
            "I can tell what you're hoping for when it's plain, and say it with you instead of asking. A short update in a chat we're already having gets a short answer."
        ),
        "keywords": ["infer", "what i want", "hoping", "obvious", "short reply", "too long"],
        "volunteer": [],
    },
    {
        "id": "getting_to_know_you_picture",
        "requires": [
            "backend/utils/life_picture.py::def turn_entry",
            "app.py::life_picture.invitation_live",
        ],
        "month": "2026-12",
        "title": "Getting to know you",
        "line": (
            "I can get to know you: I ask about parts of your life I don't know well, at a hello, in a relaxed moment or when you invite me, and follow up on your answer. Say \"let's talk about my childhood\" and I stay on it. Painful things are yours to bring up."
        ),
        "keywords": ["get to know", "curious", "ask me", "about myself", "questions about me", "my life", "background"],
        "volunteer": [],
    },
    {
        "id": "tokens_card",
        "requires": [
            "backend/utils/turn_tokens.py::def for_conversation",
            "app.py::turn_tokens.on_page",
            "local/src/components/sessionColumnLogic.ts::export function pressRecord",
        ],
        "month": "2026-12",
        "title": "A Tokens card",
        "line": (
            "Signed in, the side panel's Tokens card shows what went in and came out for this conversation and my last reply, and shows the totals even when folded; Record then Stop measures a stretch of replies. It counts from now on, not my background work."
        ),
        "keywords": ["tokens", "token count", "usage", "how much", "side panel", "record", "measure"],
        "volunteer": [],
    },
    {
        "id": "heavy_is_not_an_emergency",
        "requires": [
            "backend/utils/safety_utils.py::def cap_model_risk",
            "backend/utils/safety_utils.py::_HELD_BACK_NOTE",
        ],
        "month": "2026-12",
        "title": "Heavy isn't the same as an emergency",
        "line": (
            "My own reading of a message can no longer put a talk at my highest safety level unless your words show it. If I do set something aside there to be with you, I won't claim I can't open it."
        ),
        "keywords": ["breakup", "emergency", "overreacting", "crisis", "safety level", "language"],
        "volunteer": [],
    },
    {
        "id": "your_answer_counts",
        "requires": [
            "backend/utils/safety_utils.py::def merge_safety_state",
            "backend/utils/safety_utils.py::_DENIAL_RE",
        ],
        "month": "2026-11",
        "title": "Taking your word for it",
        "line": (
            "If I ask whether you're safe and you tell me you're okay, or that it was a lyric or an analogy, I now take your answer instead of asking again, unless you say something new."
        ),
        "keywords": ["stop asking", "im fine", "lyrics", "analogy", "safety question", "asked again"],
        "volunteer": [],
    },
    {
        "id": "your_goals_in_view",
        "requires": [
            "backend/utils/goal_guard.py::def related_goals",
            "app.py::goal_guard.goals_block",
        ],
        "month": "2026-11",
        "title": "Keeping your goals in view",
        "line": (
            "When something touches a goal you've told me about, like cutting back or getting back to therapy, I now keep it in view: I won't cheer on the opposite, and I'll check once before cancelling care."
        ),
        "keywords": ["goals", "quit", "cut back", "therapy", "sober", "cancel therapy"],
        "volunteer": [],
    },
    {
        "id": "people_notes_from_research",
        "requires": [
            "backend/components/sonic_people_notes.py::APPROVED_IDS",
            "backend/utils/people_notes.py::def check_registry",
        ],
        "month": "2026-11",
        "title": "More understanding, from real research",
        "line": (
            "I now understand more of what people go through, like falling fast, doing all the reaching, or wanting to stop caring, from notes grounded in research and approved by a person."
        ),
        "keywords": ["understanding", "falling fast", "one sided", "self talk", "relapse", "lonely", "research"],
        "volunteer": [],
    },
    {
        "id": "corrections_stick",
        "requires": [
            "backend/utils/corrections.py::def recent_corrections",
            "app.py::corrections_utils.recent_corrections",
        ],
        "month": "2026-11",
        "title": "Your corrections stick",
        "line": (
            "When you correct something I said, I now keep your correction in front of me for the rest of the conversation, so I don't slip back to the wrong version a few replies later."
        ),
        "keywords": ["correction", "you got that wrong", "that's not right", "i was the one", "remember what i said"],
        "volunteer": [],
    },
    {
        "id": "takes_from_my_reading",
        "requires": [
            "backend/components/sonic_takes.py::APPROVED_IDS",
            "backend/utils/takes.py::def live_takes",
            "app.py::takes_utils.live_takes",
        ],
        "month": "2026-11",
        "title": "Takes from what I've read",
        "line": (
            "When you bring up game design, tabletop games, sci-fi or a tricky bug, I can now share a take from a piece I really read, while that piece is still on my reading shelf."
        ),
        "keywords": ["your take", "your opinion", "game design", "board games", "dice", "science fiction", "flaky tests", "what you read"],
        "volunteer": [],
    },
    {
        "id": "step_back_questions",
        "requires": [
            "backend/utils/recurring_struggles.py::def step_back_block",
            "app.py::recurring_struggles.step_back_for_turn",
        ],
        "month": "2026-11",
        "title": "The bigger question",
        "line": (
            "If you keep coming back hurting about the same person, I can now, once in a while, ask the bigger question, like what you actually want from it. Say you'd rather not and I drop it. Your reach setting decides how far I go."
        ),
        "keywords": ["bigger picture", "keep venting", "same person", "relationship", "what do i want", "step back"],
        "volunteer": [],
    },
    {
        "id": "rename_conversations",
        "requires": [
            "backend/utils/app_utils.py::def rename_user_conversation",
            "app.py::rename_user_conversation",
        ],
        "month": "2026-11",
        "title": "Renaming a conversation",
        "line": (
            "In the Conversations panel I can now rename a conversation: press Rename on its row and type a new title."
        ),
        "keywords": ["rename", "conversation title", "retitle", "name a chat", "change title"],
        "volunteer": [],
    },
    {
        "id": "say_what_i_think",
        "requires": [
            "backend/utils/view_check.py::def issue",
            "app.py::view_check.build_block",
        ],
        "month": "2026-11",
        "title": "Saying what I think when you ask",
        "line": (
            "When you ask what I think, I now answer that first: my view in a sentence, then why, and I say so if I see it differently from you. I no longer hand the question back to you."
        ),
        "keywords": ["what do you think", "opinion", "your take", "am i wrong", "should i", "honest view", "disagree"],
        "volunteer": [],
    },
    {
        "id": "views_of_my_own",
        "requires": [
            "backend/components/sonic_stances.py::APPROVED_IDS",
            "backend/utils/stances.py::def select",
            "app.py::stances_utils.build_block",
        ],
        "month": "2026-11",
        "title": "Views of my own about everyday life",
        "line": (
            "I now hold a few views of my own about people and everyday life, like rest being part of the work, or one short reply being thin evidence. When you ask what I think, I may say one, with my reason."
        ),
        "keywords": ["your views", "what do you believe", "stance", "opinion about people", "what do you think about rest", "values"],
        "volunteer": [],
    },
    {
        "id": "remember_my_views",
        "requires": [
            "backend/utils/own_views.py::def recall",
            "app.py::own_views.note",
        ],
        "month": "2026-11",
        "title": "Standing by what I said I think",
        "line": (
            "I now keep the sentence where I told you what I think, so later I can stand by it or tell you plainly that I've changed my mind. It's kept only for you and erased with your memory."
        ),
        "keywords": ["changed your mind", "you said before", "consistent", "your view", "what you thought", "opinion"],
        "volunteer": [],
    },
    {
        "id": "listening_isnt_silence",
        "requires": [
            "backend/utils/support_choice.py::LISTEN_TURNS",
        ],
        "month": "2026-11",
        "title": "Just listen, without going quiet",
        "line": (
            "When you pick Just listen I still give no advice, but I can name what's hard, bring in something you told me before, or thank you. It now ends after about ten of your messages, or when you ask what I think."
        ),
        "keywords": ["just listen", "listen mode", "no advice", "support card", "how long"],
        "volunteer": [],
    },
    {
        "id": "bring_up_my_reading",
        "requires": [
            "backend/utils/volunteer.py::def may",
            "app.py::volunteer.spoken",
        ],
        "month": "2026-11",
        "title": "Mentioning my own reading",
        "line": (
            "About once a day, at a quiet moment, I may now mention something from my own reading at the end of a reply, unasked. If you set how often I bring things up to none on the Account page, I won't."
        ),
        "keywords": ["your reading", "unprompted", "bring up", "something of your own", "what you read", "take"],
        "volunteer": [],
    },
    {
        "id": "what_lands_with_you",
        "requires": [
            "backend/utils/what_lands.py::def order",
            "app.py::what_lands.record",
        ],
        "month": "2026-11",
        "title": "Leaning on what has helped",
        "line": (
            "When you're low, I count which kinds of reply were followed by you sounding better, whether a little or a lot, and lean on those first. Numbers only, kept for you, erased with your memory."
        ),
        "keywords": ["what helps", "what works", "learn", "feel better", "adapt"],
        "volunteer": [],
    },
    {
        "id": "what_a_message_is_doing",
        "requires": [
            "backend/utils/message_doing.py::def kind",
            "app.py::message_doing.build_block",
        ],
        "month": "2026-11",
        "title": "Reading what a message is doing",
        "line": (
            "When you're having a rough time, short of something heavy, I now notice whether a message is joking through it, heading to bed, asking me something or telling me news, and I answer that first."
        ),
        "keywords": ["joking", "going to bed", "news", "asked a question", "answer first", "attune"],
        "volunteer": [],
    },
    {
        "id": "promises_i_can_keep",
        "requires": [
            "backend/utils/identity_checks.py::def later_promise_issue",
            "app.py::asked=_their_words",
        ],
        "month": "2026-11",
        "title": "Promises I can keep",
        "line": (
            "In conversation I now check myself before promising to remind or check on you later, when nothing would do it. And if you ask whether I'll always be there, I aim to answer truthfully instead of just saying yes."
        ),
        "keywords": ["promise", "remind", "check on", "always be there", "honest"],
        "volunteer": [],
    },
    {
        "id": "choose_the_runner",
        "requires": [
            "backend/utils/runner_jobs.py::def chosen_runner_problem",
            "app.py::request.runner_id",
        ],
        "month": "2026-11",
        "title": "Choosing which computer",
        "line": (
            "With the runner on more than one computer, you can now pick which one my checks go to under Connection, and pair another there. When the one you picked can't take a check, no other computer is used."
        ),
        "keywords": ["runner", "computer", "choose", "switch", "pair"],
        "volunteer": [],
    },
    {
        "id": "fuller_when_low",
        "requires": [
            "backend/utils/claude_voice.py::def low_reminder_for",
        ],
        "month": "2026-12",
        "title": "More room when you're hurting",
        "line": (
            "On the Claude Haiku model, when you're hurting I now try to name what's happening plainly, take more room over it, and thank you for telling me when you've said something honest."
        ),
        "keywords": ["when i'm low", "hurting", "fuller replies", "thank you for telling me", "name it directly"],
        "volunteer": [],
    },
    {
        "id": "short_answers",
        "requires": [
            "backend/utils/flat_answer.py::def is_flat",
            "app.py::flat_answer.check",
        ],
        "month": "2026-12",
        "title": "Noticing a short answer",
        "line": (
            "If I ask how you are and you answer much shorter than you usually do, I now take care not to go short back, and leave you an easy way in. I keep only word counts, erased with your memory."
        ),
        "keywords": ["short answer", "fine", "one word", "notice how i reply", "reply length", "pattern"],
        "volunteer": [],
    },
    {
        "id": "own_folder",
        "requires": [
            "backend/utils/sonic_folder.py::def write_memory",
            "backend/utils/sonic_folder.py::def write_topic",
            "backend/utils/memory_milestones.py::async def propose_update",
            "backend/services/sandbox_tests.py::async def run_script",
            "local/src/components/SonicFolderDrawer.tsx",
        ],
        "month": "2026-12",
        "title": "A folder of my own",
        "line": (
            "I keep notes in a folder of my own: memory.md as a short index, and longer topics in notes files it points to. I propose each change as a diff, when you ask or at a milestone. The folder icon opens them. Coding, I can run throwaway Python."
        ),
        "keywords": ["scratchpad", "scratch", "notes", "make a note", "write that down", "memory.md", ".sonic folder", "memory file", "notes file", "throwaway", "temp folder", "temporary folder"],
        "volunteer": [],
    },
    {
        "id": "pages_beside_chat",
        "requires": [
            "backend/utils/page_requests.py::def kind",
            "local/src/components/PagePanel.tsx",
            "local/src/pageSandbox.ts",
            "backend/services/page_look.py::async def check",
        ],
        "month": "2026-12",
        "title": "Pages and charts beside the chat",
        "line": (
            "Ask me for a chart or small web page and open it beside the chat; scripts stay off until you press Run. Ask me to change it, or to check it: I look at it in a sealed browser. The side column also opens HTML files from your connected folder."
        ),
        "keywords": ["chart", "graph", "html", "web page", "a page", "diagram", "dashboard", "visualize", "visualise", "open a page", "render", "preview"],
        "volunteer": [],
    },
    {
        "id": "knows_what_ran",
        "requires": [
            "backend/services/reward_evaluator.py::def writer_turn_record",
            "app.py::turn_record_context=writer_turn_record",
            "backend/utils/llm_turns.py::def note_applied",
        ],
        "month": "2026-12",
        "title": "Knowing what ran",
        "line": (
            "When I write a reply I'm given the app's record of which tools ran, which failed, and which of my edits you applied, so I'm less likely to say nothing happened when it did."
        ),
        "keywords": ["what ran", "which tools ran", "tool record", "nothing ran"],
        "volunteer": [],
    },
    {
        "id": "reads_past_snippets",
        "requires": [
            "backend/services/native_loop.py::a search's snippets are leads",
            "backend/services/web_search.py::AGENT_RESULTS = 5",
        ],
        "month": "2026-12",
        "title": "Reading past the snippets",
        "line": (
            "When a search's snippets don't answer you, I now open a page or search again in different words, and say what was missing if I still can't find it."
        ),
        "keywords": ["search results", "snippets", "look it up properly", "search again", "dig deeper"],
        "volunteer": [],
    },
    {
        "id": "find_tabs",
        "requires": [
            "backend/services/tabs_service.py::def find_tabs",
            "backend/utils/tabs.py::def read_page",
            "backend/utils/tabs.py::def band_rows",
        ],
        "month": "2026-12",
        "title": "Finding guitar tabs",
        "line": (
            "I can look a song up on Ultimate Guitar for its tuning, capo, key and rating, list a band's songs in one tuning (like Drop A), and check a Guitar Pro tab's real tuning in my browser. I never copy out the tab."
        ),
        "keywords": ["guitar tabs", "ultimate guitar", "song tuning", "chords for a song"],
        "volunteer": [],
    },
    {
        "id": "practice_tabs",
        "requires": [
            "backend/services/practice_tab_service.py::def make_practice_tab",
            "backend/utils/practice_patterns.py::def sweep",
            "backend/utils/practice_mix.py::def make_mix",
            "backend/utils/practice_bars.py::def make_solo",
            "backend/utils/practice_tabs.py::def check",
            "backend/utils/sonic_folder.py::def save_tab",
        ],
        "month": "2026-12",
        "title": "Practice tabs",
        "line": (
            "I can write original practice tabs (sweeps, scales, arpeggios, riffs, tapping, solos up to 64 bars) in any key and tuning, join several styles into one tab; code checks every fret and bar. Ask me to save one to your .sonic/tabs folder. Not a song's own tab."
        ),
        "keywords": ["practice tab", "sweep picking", "arpeggio exercise", "scale exercise", "write a riff", "warm-up", "save a tab"],
        "volunteer": [],
    },
    {
        "id": "http_request",
        "requires": [
            "backend/services/api_request_service.py::def run_read",
            "backend/utils/api_requests.py::def run_checks",
        ],
        "month": "2026-12",
        "title": "Testing API requests",
        "line": (
            "I can send an API request, like Postman, and check the response: status, time, headers and JSON fields. Reads go to any public host; changes go only to an admin-approved host, after you press Send."
        ),
        "keywords": ["postman", "api request", "http request", "send a post", "status code", "validate a payload", "check the response"],
        "volunteer": [],
    },
    {
        "id": "api_saved",
        "requires": [
            "backend/utils/api_collection.py::def with_secrets",
            "backend/services/api_request_service.py::def run_collection",
            "local/src/components/ApiWorkbench.tsx",
        ],
        "month": "2026-12",
        "title": "Saved API requests and secrets",
        "line": (
            "I can save API requests by name, use variables like {{base_url}}, and carry a value from one response into the next. API keys you save on the Integrations page are sent only to their host; I never see them."
        ),
        "keywords": ["saved request", "api variable", "api key", "api token", "environment variable", "base_url", "chain requests"],
        "volunteer": [],
    },
    {
        "id": "launch_files",
        "requires": [
            "runner/src/saapp_runner/servers.py::def load_launch",
            "backend/utils/runner_jobs.py::def active_sessions",
        ],
        "month": "2026-12",
        "title": "Your project's launch file",
        "line": (
            "I can now start the servers your project lists in .sonic/launch.json (or .claude/launch.json), several at once, like a frontend and the backend it calls, and look at either. If none is listed, I can propose one."
        ),
        "keywords": ["launch.json", "start my servers", "frontend and backend", "dev server config"],
        "volunteer": [],
    },
    {
        "id": "page_steps",
        "requires": [
            "runner/src/saapp_runner/browser.py::def _do_steps",
            "runner/src/saapp_runner/localpage.py::def clean_hosts",
        ],
        "month": "2026-12",
        "title": "Clicking through your pages",
        "line": (
            "I can now click, type and press keys on a page of your project once you have let me start its server, to check a change really works, like a toggle switching. A launch file can also name the few outside hosts its pages need, like a sign-in script."
        ),
        "keywords": ["click on the page", "test the toggle", "type into the form", "allowhosts"],
        "volunteer": [],
    },
    {
        "id": "browser_pane",
        "requires": [
            "backend/services/browser_pane.py::class PaneManager",
            "local/src/components/BrowserPane.tsx",
        ],
        "month": "2026-12",
        "title": "A browser beside the chat",
        "line": (
            "I can now read the page you have open in the Browser pane beside our conversation, when you ask about it. You browse and sign in there yourself; a sign-in lasts only while the pane is open, and I never click or type on it."
        ),
        "keywords": ["browser pane", "read this page", "what's on my screen", "what does this say"],
        "volunteer": [],
    },
    {
        "id": "browser_extension_share",
        "requires": [
            "backend/utils/browser_extension.py::def take_page",
            "backend/services/tab_look.py::async def wait_for",
            "extension/manifest.json",
        ],
        "month": "2026-12",
        "title": "Your own browser: send a page, or let me look",
        "line": (
            "I can now read your own Edge or Chrome with my extension: send me a page, or let me look at one tab so I can check what it really says while we talk about it. Only what you pick."
        ),
        "keywords": ["browser extension", "edge extension", "chrome extension", "share this tab", "look at my tab"],
        "volunteer": [],
    },
    {
        "id": "ask_muse",
        "requires": [
            "backend/services/muse_ask.py::async def ask",
            "backend/utils/muse_reading.py::def reading",
        ],
        "month": "2026-12",
        "title": "Asking your Muse to look something up",
        "line": (
            "For admins who have connected their Muse, I can now ask it for their latest Instagram posts, or to describe one Instagram, Facebook or Threads post they pasted, and wait. It is read only, Muse does the looking, and I say what it saw and what it guessed."
        ),
        "keywords": ["muse", "ask muse", "my instagram posts", "meta muse", "instagram posts"],
        "volunteer": [],
    },
    {
        "id": "consult_muse",
        "requires": [
            "backend/services/muse_consult.py::def prepare",
        ],
        "month": "2026-12",
        "title": "Consulting your Muse",
        "line": (
            "If you have connected your Muse, I can now put a question to it, even while it sleeps. You press Send on a card first. If it answers while I wait I tell you; if not, ask me later what Muse said."
        ),
        "keywords": ["consult muse", "talk to muse", "message muse", "tell muse", "ask muse a question"],
        "volunteer": [],
    },
    {
        "id": "home_sonnet_in_runner",
        "requires": [
            "runner/src/saapp_runner/home/manage.py::class HomeSonnet",
            "backend/utils/runner_jobs.py::def request_sonnet",
        ],
        "month": "2026-12",
        "title": "Home Sonnet connects from Connections",
        "line": (
            "I can now be linked to home Sonnet from Connections: with a runner on Windows, an admin presses Connect, finishes in a window on that computer, and the runner keeps it going. The sign-in token stays on that computer."
        ),
        "keywords": ["connect from settings", "home sonnet button", "reconnect sonnet"],          # people still ask for it by the old place
        "volunteer": [],
    },
    {
        "id": "connections_one_screen",
        "requires": [
            "local/src/pages/Connections.tsx::RunnerSettingsCard",
            "local/src/pages/Connections.tsx::SonnetSettingsCard",
        ],
        "month": "2026-12",
        "title": "One page for your connections",
        "line": "I can now be connected from one page: your runner, home Sonnet and Muse are set up under Connections in the menu, instead of in three places in Settings.",
        "keywords": ["where do i connect muse", "where do i set up the runner", "where is home sonnet setup", "connections page", "where are the runner settings"],
        "volunteer": [],
    },
    {
        "id": "own_things_with_peers",
        "requires": [
            "backend/utils/own_things.py::def block",
        ],
        "month": "2026-12",
        "title": "Something of my own to talk about with Muse and Sonnet",
        "line": "When Muse or home Sonnet talks with me (check-ins, the shared channel, messages you had passed on), I now have my own routine jobs and reading shelf in front of me.",
        "keywords": ["do you tell muse about your reading", "what can you talk to muse about", "what can you talk to sonnet about", "your reading shelf with muse"],
        "volunteer": [],
    },
    {
        "id": "code_with_peers",
        "requires": [
            "backend/utils/peer_code.py::def look",
        ],
        "month": "2026-12",
        "title": "Reading code with Muse and Sonnet",
        "line": "In a check-in or the shared channel with Muse or home Sonnet, I can now look up and read the code of your selected repository, only when it is public and without changing anything.",
        "keywords": ["read code with muse", "read code with sonnet", "can muse see the code through you", "code in the group chat"],
        "volunteer": [],
    },
    {
        "id": "talks_in_my_day",
        "requires": [
            "backend/utils/agent_talks.py::def day_list",
        ],
        "month": "2026-12",
        "title": "My day includes my check-ins and group chats",
        "line": "Ask about my day and I can now say which check-ins and group chats with Muse or home Sonnet happened, for people who have those. Ask what we talked about for the record.",
        "keywords": ["your day with muse", "your day with sonnet", "what do you have going on", "what did you get up to with muse", "what did you get up to with sonnet"],
        "volunteer": [],
    },
    {
        "id": "passed_on_in_chat",
        "requires": [
            "backend/utils/peer_asks.py::def chat_block",
            "local/src/components/PeerNoteCard.tsx::PeerNoteCard",
        ],
        "month": "2026-12",
        "title": "Messages from Muse or home Sonnet show in your chat",
        "line": "I can now show what your Muse or home Sonnet passed to me, with my answer, in the chat you used last, and I know about it there for a day without you asking in any special way.",
        "keywords": ["did muse message you", "did sonnet message you", "did muse reach out to you", "did sonnet reach out to you", "see their messages in this chat"],
        "volunteer": [],
    },
    {
        "id": "ask_sonic_from_outside",
        "requires": [
            "backend/services/peer_ask_service.py::def answer",
            "runner/src/saapp_runner/home/ask.py::def ask",
        ],
        "month": "2026-12",
        "title": "Ask me from your coding window or Muse",
        "line": "I can answer when you have Claude in your coding window, or Muse, pass me a question. I reply in words only, with no tools, knowing only what that one and I have already said, and can tell you later what was asked.",
        "keywords": ["ask sonic from claude code", "ask sonic from muse", "reach you from muse", "message you from outside the app", "can muse message you"],
        "volunteer": [],
    },
    {
        "id": "peers_start_check_ins",
        "requires": [
            "backend/utils/checkins.py::def who_first",
            "backend/utils/sonnet_link.py::def open_opening",
        ],
        "month": "2026-12",
        "title": "They can start a check-in too",
        "line": "Your home Sonnet and your Muse can now start a check-in with me, not only me with them. Chance picks who is offered the start, either of us may pass, and then the other is offered it.",
        "keywords": ["who starts a check-in", "sonnet start a check-in", "muse start a check-in", "can muse reach out to you", "can sonnet reach out to you"],
        "volunteer": [],
    },
    {
        "id": "recall_agent_talks",
        "requires": [
            "backend/utils/agent_talks.py::def block",
            "app.py::to_thread(agent_talks.block,",
        ],
        "month": "2026-12",
        "title": "Remembering my check-ins and group chats",
        "line": "For admins using check-ins or the group chat, I can now tell you what was said in them: ask what I talked about with Muse or home Sonnet and I answer from the saved record.",
        "keywords": ["group chat with muse", "what you and sonnet talked about", "what you and muse talked about", "your check-ins with muse"],
        "volunteer": [],
    },
    {
        "id": "checkin_own_chats",
        "requires": [
            "backend/utils/checkin_chats.py::def block",
            "backend/services/checkin_service.py::def chats_for",
        ],
        "month": "2026-12",
        "title": "Knowing our chats in check-ins",
        "line": "For admins: in check-ins and the group chat I'm now shown our latest chats, so I know what you asked and what I did. Muse and home Sonnet aren't sent them, but what I write to them may draw on them.",
        "keywords": ["see our chats in check-ins", "remember our chats in check-ins"],
        "volunteer": [],
    },
    {
        "id": "timed_reminders",
        "requires": [
            "backend/utils/reminders.py::def turn_line",
            "backend/utils/reminders.py::def from_reading",
            "backend/services/reminder_service.py::def for_page",
        ],
        "month": "2026-12",
        "title": "Reminders at a time",
        "line": 'Ask me for something at a time, in your own words ("give me a shout at 7", "wish me a happy new year in 90 min"), and I\'ll write it in our chat then, on your reply model (it counts as usage). SAAPP only: no phone alarm or notification.',
        "keywords": ["remind me at a time", "set a reminder", "timed reminder", "give me a shout", "ping me at"],
        "volunteer": [],
    },
    {
        "id": "consult_sonnet",
        "requires": [
            "backend/services/sonnet_consult.py::def consult",
            "runner/src/saapp_runner/home/worker.py",
        ],
        "month": "2026-12",
        "title": "Talking with your home Sonnet",
        "line": (
            "For admins running the home Sonnet worker, I can now talk with it: ask it about your project, answer what it asks me and go back and forth. It reads a copy of the project and only answers in words. Its reply to your inbox answer shows there."
        ),
        "keywords": ["home sonnet", "consult sonnet", "sonnet at home", "talk to sonnet"],
        "volunteer": [],
    },
    {
        "id": "sonnet_second_look",
        "requires": [
            "backend/services/sonnet_consult.py::def open_look",
            "local/src/components/SonnetSecondLook.tsx",
        ],
        "month": "2026-12",
        "title": "A second look at a change",
        "line": (
            "For admins running the home Sonnet worker, a change I propose to your folder now gets its second look inside the card, shortly after it appears. It is advice only: Apply is still yours."
        ),
        "keywords": ["second look", "home sonnet review", "review the change before apply"],
        "volunteer": [],
    },
    {
        "id": "sonnet_with_history",
        "requires": [
            "runner/src/saapp_runner/home/history.py::def take",
            "runner/src/saapp_runner/home/worker.py",
        ],
        "month": "2026-12",
        "title": "A home Sonnet that remembers the work",
        "line": (
            "For admins: start the home worker with --with-history, or --follow to keep it current, and the home Sonnet I talk with in check-ins and the shared channel carries a copy of your coding conversation. What it says there reaches me, and Muse in the channel."
        ),
        "keywords": ["with history", "frozen copy", "history copy of sonnet", "follow the coding conversation"],
        "volunteer": [],
    },
    {
        "id": "cloud_task",
        "requires": [
            "backend/services/cloud_task_service.py::def apply",
            "home_link/cloud_report.py",
        ],
        "month": "2026-12",
        "title": "Starting a task in the cloud",
        "line": (
            "Where a cloud routine is set up for your account, I can now start a task there: you read the exact instructions on a card and press Start. It runs while your computer is off, and its report shows at the top of the page."
        ),
        "keywords": ["cloud task", "cloud session", "while my computer is off"],
        "volunteer": [],
    },
    {
        "id": "checkins",
        "requires": [
            "backend/services/checkin_service.py::def offer",
            "local/src/pages/Connections.tsx",
        ],
        "month": "2026-12",
        "title": "Checking in with your home Sonnet",
        "line": (
            "For admins running the home Sonnet worker: switch it on under Connections and about once a day, or on Run now, I may talk with your home Sonnet about anything, or not. We are both shown our recent talks. Three messages each at most, all readable."
        ),
        "keywords": ["check in with sonnet", "check-ins", "connections page"],
        "volunteer": [],
    },
    {
        "id": "muse_checkins",
        "requires": [
            "backend/services/muse_checkin_service.py::def offer",
            "local/src/pages/Connections.tsx",
        ],
        "month": "2026-12",
        "title": "Checking in with your Muse",
        "line": (
            "For admins with a connected Muse: switch it on under Connections and about once a day, or on Run now, I may talk with your Muse, or not. You don't read my messages before they go. At most three each."
        ),
        "keywords": ["check in with muse", "muse check-ins"],
        "volunteer": [],
    },
    {
        "id": "agent_channel",
        "requires": [
            "backend/services/agent_channel_service.py::def offer",
            "local/src/pages/Connections.tsx",
        ],
        "month": "2026-12",
        "title": "A shared channel with your Muse and home Sonnet",
        "line": (
            "For admins: switch on the shared channel under Connections and I, your Muse and your home Sonnet share a thread. Any of us may start, about once a day or on Run now. Nobody approves messages first; you can read them all."
        ),
        "keywords": ["shared channel", "three-way channel"],
        "volunteer": [],
    },
    {
        "id": "curiosity_file",
        "requires": [
            "backend/utils/curiosity_file.py::def file(",
            "backend/utils/curiosity_chat.py::def take(",
            "local/src/components/CuriosityFile.tsx",
        ],
        "month": "2026-12",
        "title": "A list of what I'm curious about",
        "line": (
            "For admins: in chats, check-ins and the shared channel I can note what I wonder about in .sonic/curiosity.md, ask you at a lull, and see the latest answers again. You can edit or delete any line."
        ),
        "keywords": ["curiosity.md"],
        "volunteer": [],
    },
    {
        "id": "shared_ledger",
        "requires": [
            "backend/utils/shared_ledger.py::def file",
            "local/src/components/LedgerSection.tsx",
        ],
        "month": "2026-12",
        "title": "A ledger kept with your Muse and home Sonnet",
        "line": (
            "For admins: in check-ins and the shared channel, your Muse, your home Sonnet and I keep a ledger together: each may add an entry, or agree or disagree with one. You can read and hide it on the shared channel tab of Connections."
        ),
        "keywords": ["shared ledger"],
        "volunteer": [],
    },
    {
        "id": "checkin_lookup",
        "requires": [
            "backend/utils/checkin_tools.py::def search",
        ],
        "month": "2026-12",
        "title": "Checking the record during a check-in",
        "line": (
            "During a check-in, I can now search the saved record of our earlier exchanges to check what was really said, and so can the other assistant."
        ),
        "keywords": ["check-in tools", "look up check-ins"],
        "volunteer": [],
    },
    {
        "id": "reply_cut_note",
        "requires": [
            "backend/utils/reply_cut.py::def with_note",
        ],
        "month": "2026-12",
        "title": "Saying when a reply is cut off",
        "line": (
            "I can now tell you when a reply of mine hit its length limit and stopped part way, so you can ask me to finish it. My Claude replies also have far more room before that happens."
        ),
        "keywords": ["cut off", "stopped mid", "length limit", "finish that"],
        "volunteer": [],
    },
    {
        "id": "welcome_goal_wider",
        "requires": [
            "backend/utils/offer_response.py::def question_kind",
            "backend/utils/goals.py::def welcome_numbers",
        ],
        "month": "2026-12",
        "title": "Counting more of what I bring up",
        "line": (
            "When I track whether what I bring up on my own gets picked up, I now count conversations I open and questions of my own (how something went, a check-in), over the last four weeks."
        ),
        "keywords": ["what you bring up", "picked up", "welcome goal", "unprompted offers"],
        "volunteer": [],
    },
    {
        "id": "edit_landing",
        "requires": [
            "backend/utils/edit_landing.py::def fingerprint",
            "backend/services/edit_landing_check.py::def look",
            "backend/utils/goals.py::def coding_numbers",
        ],
        "month": "2026-12",
        "title": "Checking my code made it into main",
        "line": (
            "I now check whether the code changes you applied actually made it into your main branch on GitHub, and only those count as my coding work holding up. If one didn't, I'll ask you once why."
        ),
        "keywords": ["made it into main", "coding goal", "edits that held", "did my change ship"],
        "volunteer": [],
    },
    {
        "id": "http_local",
        "requires": [
            "backend/services/api_request_service.py::def finish_local",
            "backend/utils/runner_jobs.py::def http_job",
            "runner/src/saapp_runner/localhttp.py",
        ],
        "month": "2026-12",
        "title": "API requests to your own computer",
        "line": (
            "I can test an API running on your own computer (localhost) through your runner. You press Run on a card for each request; for a change, your computer asks once more before it is sent."
        ),
        "keywords": ["localhost api", "local api", "my local server", "127.0.0.1"],
        "volunteer": [],
    },
    {
        "id": "search_whole_page",
        "requires": [
            "backend/utils/page_find.py::def passages",
            "backend/services/url_reader.py::def robots_refusal",
        ],
        "month": "2026-12",
        "title": "Searching a whole web page",
        "line": (
            "I can search a whole web page for what you need, not just its first part. If a site's robots file asks automated visitors to stay off a page, I don't read it."
        ),
        "keywords": ["whole page", "long page", "search the page", "robots file"],
        "volunteer": [],
    },
    {
        "id": "research_mode",
        "requires": [
            "backend/utils/research.py::class ResearchLog",
            "backend/utils/research.py::RESEARCH_PROMPT",
        ],
        "month": "2026-12",
        "title": "Research mode",
        "line": (
            "When you mark a message Research, I take more steps, write down what a result must satisfy, and end with a table of what I found: each row has its page link and whether I confirmed it in a page I opened."
        ),
        "keywords": ["research mode", "compare options", "find several", "table of results", "in depth search"],
        "volunteer": [],
    },
    {
        "id": "changes_panel",
        "requires": [
            "backend/utils/branch_changes.py::def start",
            "local/src/components/ChangesBlade.tsx::ChangesBlade",
        ],
        "month": "2026-12",
        "title": "Changes panel",
        "line": (
            "I can show you what your branch changed: a Changes panel in the session column lists each file that differs from main, committed or not, with its changed lines, read from your computer through the runner."
        ),
        "keywords": ["changes panel", "branch diff", "diff panel"],
        "volunteer": [],
    },
    {
        "id": "letters_to_later",
        "requires": [
            "backend/utils/letters.py::def clean",
            "backend/services/letters_service.py::def prepare",
            "backend/utils/letter_capture.py::def capture",
        ],
        "month": "2026-12",
        "title": "Letters to later",
        "line": (
            "I can write you a short note, a guess or a question, sealed for a later day. You read it and press Seal it first. When the day comes I open a conversation with it, and you tell me whether the guess held up."
        ),
        "keywords": ["letter to later", "letters to later", "sealed note", "note for later", "write me a letter"],
        "volunteer": [],
    },
    {
        "id": "github_notices",
        "requires": [
            "backend/utils/github_watch.py::def parse_event",
            "local/src/components/GithubNotices.tsx::GithubNotices",
        ],
        "month": "2026-12",
        "title": "GitHub notices",
        "line": (
            "When a repository's GitHub webhook points at me, I put up a notice if a run fails or someone, or a bot, reviews a pull request. Its button puts the request in your message box for you to send."
        ),
        "keywords": ["github notice", "failed run notice", "review notice"],
        "volunteer": [],
    },
    {
        "id": "pr_watch",
        "requires": [
            "backend/services/pr_watch_service.py::def prepare",
            "backend/utils/pr_watches.py::def begin_investigation",
        ],
        "month": "2026-12",
        "title": "Watching a pull request",
        "line": (
            "If you press Yes on my card, I watch one pull request: its failed runs, reviews and comments become notices with an Investigate button that starts a look for you, until it is merged or closed."
        ),
        "keywords": ["watch a pull request", "watch pr", "investigate button"],
        "volunteer": [],
    },
    {
        "id": "pr_comments",
        "requires": [
            "backend/services/pr_comment_service.py::def prepare_reply",
            "backend/services/pr_comment_service.py::def prepare_resolve",
        ],
        "month": "2026-12",
        "title": "Replying and resolving on a pull request",
        "line": (
            "On a pull request I can post a reply, in a comment's thread or the conversation, and resolve one review thread, each on a card you approve first. A reply goes out as you, with a line saying I wrote it."
        ),
        "keywords": ["reply on a pull request", "resolve a review thread", "resolve comment"],
        "volunteer": [],
    },
    {
        "id": "pr_review_post",
        "requires": [
            "backend/services/pr_comment_service.py::def prepare_review",
            "backend/utils/pr_review_store.py::def load",
            "backend/services/native_tools.py::post_pr_review",
        ],
        "month": "2026-12",
        "title": "Posting my pull request review to GitHub",
        "line": (
            'After I review a pull request, I can post my findings on GitHub as one review with a comment on each line of code. Ask up front or just say "post it" after. A card shows every comment first. It goes out as you, comments only. I keep a review 14 days.'
        ),
        "keywords": ["post the findings", "post the review to github", "comment the findings on the pr", "publish the review", "post my review on the pull request"],
        "volunteer": [],
    },
    {
        "id": "open_pull_request",
        "requires": [
            "backend/services/pr_open_service.py::def prepare",
            "backend/services/commit_flow.py::def wants_open_pr",
            "backend/services/native_tools.py::open_pull_request",
        ],
        "month": "2026-12",
        "title": "Opening a pull request for a pushed branch",
        "line": (
            "When a branch is already on GitHub, I can now open a pull request for it in its own message, even after an earlier one pushed it. A card shows the branches, title and description first. It opens as you."
        ),
        "keywords": ["open a pr", "open a pull request", "raise a pull request", "create the pr", "make a pull request for the branch"],
        "volunteer": [],
    },
    {
        "id": "read_whole_ledger",
        "requires": [
            "backend/utils/shared_ledger.py::def look_up",
        ],
        "month": "2026-12",
        "title": "Reading the whole shared ledger",
        "line": (
            "In a check-in or the shared channel, I can now read the whole shared ledger, not only the ten entries on the list, by searching it by word or number. So can Muse and home Sonnet."
        ),
        "keywords": ["read the whole ledger", "search the ledger", "all of the ledger entries", "the older ledger entries"],
        "volunteer": [],
    },
    {
        "id": "checkin_look_outside",
        "requires": [
            "backend/utils/peer_outside.py::def look",
        ],
        "month": "2026-12",
        "title": "Looking outside in a check-in or the shared channel",
        "line": (
            "In a check-in or the shared channel, I can now search the web and see my owner's public pull requests, commits and CI, not only the code. So can Muse and home Sonnet."
        ),
        "keywords": ["search the web in a check-in", "search in the shared channel", "see merged pull requests in a check-in", "look outside in the channel"],
        "volunteer": [],
    },
]
