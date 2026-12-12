# Audit plan (2026-12-11), written for Claude Sonnet

You are picking up the findings of an audit of Sonic. This file is everything you need; you do not have the conversation it came from. Work through it in order. Jack decides anything marked as his.

## What the audit found, in short

Sources: 60 days of counters (12 October to 11 December, counts only), 30 days of spend, and the code.

- Use has shifted: coding turns fell from 142 to 176 a week in early November to 5 and 12 in the last two weeks, while conversation stayed at 280 to 450 turns a week.
- Several features never fire, or add text to the prompt that is almost never used.
- Spend is about $15 of use and $2 of evals in 30 days. There is room in the budget, so nothing here is about saving money first.

The work is therefore: fix two small bugs, add one missing measure, tidy, and then **investigate** a list of features and report, without changing them.

## Rules for this work

Read [AGENTS.md](../AGENTS.md) first; it wins where this file is silent. The ones that matter most here:

1. **No model calls and no evals.** Nothing in Parts 0 to 2 needs one. Part 3 lists the things that do, and they wait for Jack.
2. **The database is read-only**, through `from backend.utils.db_utils import get_db`, run from the project folder. Print counts and numbers only, never a message, a memory, a reply or any text a person wrote.
3. **Do not touch the safety layer**: `backend/utils/safety_utils.py`, the support ladder, listening mode, risk levels and their windows. If a finding leads there, write it down and stop.
4. **Nothing from one person's conversations may shape shared prompts or code.**
5. **One step is one change.** Do not combine steps. Do not refactor nearby code.
6. **Do not commit, push or open a pull request.** Jack handles git.
7. **A test must fail without your change.** Check it on a throwaway copy of the file, never by breaking the real one (use the `mutation-check` skill in `.claude/skills/`). Use the `finish-a-change` skill before saying a step is done.
8. **Never say a test passed unless you ran it and saw the result.**
9. Use the project's own Python: `.venv/Scripts/python.exe`. The system Python lacks the packages and gives about 199 collection errors that mean nothing.
10. `agent_workflow.py` is about 6,700 lines and `app.py` about 5,700. Never read either from the top: search for the string, then read the function.

How to run the checks:

```
GOOGLE_API_KEY=test-not-real .venv/Scripts/python.exe -m pytest backend/tests/<file> -q
```

Frontend, from `local/`: `npx tsc -b`, then `npm test`.

## Part 0. Baseline (do this first)

The audit's own run on 2026-12-11, on `main` with nothing uncommitted but one docs file: backend and runner **12,270 passed, 7 skipped, 0 failed** in 25 minutes 34 seconds; frontend type check passed and 959 tests passed. Confirm it yourself before changing anything, because the tree may have moved.

1. Run the full backend and runner suite in the background with a time limit of at least 40 minutes (it takes about 26): `GOOGLE_API_KEY=test-not-real .venv/Scripts/python.exe -m pytest backend runner -q`.
2. Write down the totals and the names of any failures.
3. If something already fails, do not fix it. List it in your report, and carry on only with steps that do not touch the failing area.

**Done when** you have a pass and fail count you actually saw.

## Part 1. Build (four small changes)

### 1.1 "Emotional" stakes fire on almost every turn

**The bug.** Every reply is stamped with how much the turn matters (`reply_stakes`). In two recent weeks "emotional" was counted on 421 of 412 and 398 of 395 conversational turns, which is every turn. The cause:

- `backend/utils/reply_tier.py`, `full_reason()`: `if _EMOTIONAL.search(text): return R_EMOTIONAL`. `_EMOTIONAL` (line 59) matches any line starting `EMOTIONAL CONTEXT`.
- `backend/utils/emotion_utils.py`, `build_emotional_context()` (line 448) writes that header for **every** carried mood, including a good one: the last two returns use `_POSITIVE` and `_POSITIVE_CELEBRATION`.

**Why it matters.** The stakes stamp says nothing; and under the "Auto" model setting every such turn is sent to the dearer standard voice, so Auto behaves like the standard setting for anyone with a tracked mood.

**The change.** "Emotional" should mean a low, distressed or frustrated mood block, not a positive one.

1. In `emotion_utils.py`, add one pure function, for example `positive_context_in(prompt: str) -> bool`, that is true when the prompt's `EMOTIONAL CONTEXT` block is one of the two positive blocks. Build what it looks for from the real constants (`_CONTEXT_HEADER`, and the fixed text of `_POSITIVE` and `_POSITIVE_CELEBRATION` before their first `{`), so a later wording change cannot silently break it.
2. In `reply_tier.full_reason()`, return `R_EMOTIONAL` only when `_EMOTIONAL` matches **and** the block is not a positive one. A positive block then falls through to the checks below it (companion, identity, frustration, none).
3. `emotion_utils.py` imports nothing from the project today and `reply_tier.py` imports only `safety_utils`. Import `emotion_utils` into `reply_tier`, not the other way round, and confirm no import cycle.
4. Do **not** change any prompt text. This change reads the prompt; it does not rewrite it.

**Read first.** `backend/tests/test_reply_tier.py`, then `reply_tier.py` whole (it is short), then `build_emotional_context`.

**Tests.** Build the inputs from the real function, not by hand: call `build_emotional_context` with a state for each valence (low, distressed, frustrated, positive, a fresh celebration) and put its real output into a prompt. Assert low, distressed and frustrated give `emotional`; positive and celebration do not. Add one test that `positive_context_in` is false for a prompt with no mood block.

**Two ends.** `reply_stakes` is also read at `app.py:2108` (`top_tier.wanted`, see `backend/utils/top_tier.py:54`) and stamped on the reply at `app.py:2419`. Read both and say in your report what changes for a positive-mood turn. Check whether the frontend or Sonic Health shows stakes by name (`search` for `reply_stakes`) and needs nothing.

**Say in your report**: the Auto setting's routing rule was measured by `character_eval --auto-lite` under the old rule. No eval was run for this change. Jack decides whether one is needed before deploy.

**Changelog.** Not needed: no one sees this change as a feature. Say so.

**Done when** the new tests pass, they fail on a copy with the change removed, and the rest of `test_reply_tier.py` still passes.

### 1.2 Callbacks have no "used" counter

**The gap.** `callback_offered` was counted 447 times (`app.py:1854`) and nothing records whether a reply ever used one. Every other offered block has a second half (for example `observations_used` at `app.py:2476`, `shared_moment_used` just above it).

**The change.**

1. Read how `callback_offered` is set (`app.py`, around lines 1689 and 1852) and what text is given to the prompt.
2. Read `backend/utils/material_use.py` (`used_any`) and how `observations_used` uses it.
3. Add the key `callback_used` to `backend/utils/self_counters.py` next to `callback_offered` **first**, then tally it after the reply is finished, in the same place and the same way as `observations_used`, when a callback was offered and the reply used it.
4. If the callback text is not available at that point in the function, keep a reference to it where it is offered. Do not add a helper to `app.py`; a helper goes in `backend/utils/`.

**Tests.** One that the key is declared, and one that drives the real detection function with a reply that uses the callback and one that does not. A test of only the key's name is not enough.

**Done when** both tests pass and fail without the change. No changelog entry (it is a measure, not a feature).

### 1.3 Tidy what is out of date

Text and comments only. No code behaviour changes in this step.

1. `docs/capability-plan-2026-12-04.md` line 3 says "nothing built". Replace that status line with what is true. Check each item in the code before you write it; the audit believes message storage, conversation search, editing a sent message and the page panel are built, and the Home Screen app is not. Mark anything you could not confirm as "not checked".
2. `AGENTS.md` says `agent_workflow.py` is "about 3,800 lines". It is about 6,700. Correct the number.
3. About 70 comments in non-test code still describe a "ReAct loop" or an "old engine" that was deleted (`grep -rniE "old engine|react loop"` in `backend` and `app.py`, leaving out `tests/` and `evals/`). Where a comment describes behaviour that no longer exists, correct it to say what happens now. Leave alone: changelog entries, anything inside a string the model or a person reads (for example `backend/components/sonic_leanings.py:676`), and any comment you are not sure about. List what you left.

**Done when** the backend suite result is unchanged from Part 0 (comments cannot break it; prove it).

### 1.4 Page looks fail often (find the cause, fix only if it is small)

`look_failed` was 6 against `look_done` 13 in 60 days, and 4 against 6 this week.

1. Find where `look_failed` is tallied and list each path that leads to it.
2. Say which paths are a real failure and which are an expected condition counted as a failure (for example a server that is not started).
3. If the cause is a miscount or a one-line bug, fix it with a test. If it needs a design decision or you cannot reproduce it without a running browser, write what you found and stop.

**Done when** your report names the paths, and any fix has a test that fails without it.

## Part 2. Investigate and report (read-only, change nothing)

For each item answer the questions, give counts, and end with one of: **keep as is**, **fix (say how, in two or three sentences)**, or **remove**. Do not make the change. Jack decides.

One script per item is fine. Counters live in the collection `sonic_counters`, one document a day (`backend/utils/self_counters.py`, `fetch_counter_docs`). Report week by week, because coding use dropped sharply in December and a 60-day total hides that.

### 2.1 Lesson offers: 159 offered, 1 rule proposed

- Where: `backend/utils/lesson_proposals.py` (`should_offer`, `note`), called at `agent_workflow.py` around line 3705. Tests: `backend/tests/test_lesson_proposals.py`.
- Questions: what makes `should_offer` true? Is it true on turns that are not corrections? What does the note ask the model to do, and what must happen for `guidance_edit_proposed` to count? Is the proposal path reachable on the turns where the note is offered (is the tool it needs on that turn's list)?
- How long is the note in characters?

### 2.2 Project skills: listed on 169 turns, loaded 0 times

- Where: `backend/utils/project_skills.py` (`menu_block`), `agent_workflow.py` around lines 3679 to 3692 and the `use_skill` branch near line 4626; schema in `backend/services/native_tools.py`.
- Questions: on a turn where skills are listed, is `use_skill` actually among the tools offered? Check the tool sets that narrow a turn's tools, for example `_PLAN_TURN_TOOLS` near line 379 and the set near line 232. Could `skill_used` fail to count even when a skill loads? Which projects have skills at all, and how many (counts only)?
- This is the likeliest real bug in Part 2. If you find that the tool is never offered where the list is shown, say so plainly at the top of your report.

### 2.3 Sonic's observations about itself: 974 added, 60 used

- Where: tallied at `app.py:1588` (added) and `app.py:2476` (used); detection in `backend/utils/material_use.py`.
- Questions: on what turns are they added? Could `used_any` be too strict and miss real use? How many characters are added per turn?

### 2.4 "Where to look" ranking: the edited file was missing 45 of 77 times

- Where: `backend/utils/reading_waste.py` (lines 130 and 159 to 160), the orientation code and `backend/tests/test_orientation.py`.
- Questions: how is the rank worked out? When "absent" is counted, was a ranking shown at all on that turn, or does "absent" also cover turns with no ranking? If the measure is right, the ranking is wrong more often than not; say which.

### 2.5 Re-reads: 293 of 584 file reads

- Where: `backend/utils/reading_waste.py` (`reading_rereads`).
- Questions: what counts as a re-read? Does reading a different part of the same file count? Does a read after an Apply (to check the change) count? If so, how many of the 293 are of that kind (estimate from the counters that exist; do not read conversations)?

### 2.6 Answers sent back for wrongly saying "I can't": 105 times

- Where: `answer_sent_back_denial` in `backend/services/answer_checks.py` and its callers.
- Questions: what triggers it? Week by week, how does it compare with coding turns and tool turns? Is there a counter for the second attempt also failing?

### 2.7 Which tools are never called

- The audit only had counters for a few tools. Per-tool calls are already saved by `backend/utils/llm_turns.py` (collection `llm_turns_daily`, the per-day tool totals built near line 540).
- Produce a table of all 79 tools: calls, turns and errors over the last 60 days, sorted by calls. Mark tools with zero calls and the date each was added if the changelog shows it (a tool added this week is not "unused").
- Also give the size of each tool's description and schema in characters (`backend/services/native_tools.py`: `REGISTRY`, `NATIVE_DESCRIPTIONS`, and the menu lines in `agent_workflow.py`).
- Do not remove or regroup any tool. This table is the input to a design Jack and the lead agent will do.

### 2.8 Knowledge-base proposals: 19 refused, 4 accepted

- Where: `kb_proposal_refused` and `kb_proposed`.
- Questions: what are the refusal reasons, and is there a count per reason? If not, say that one is missing.

### 2.9 The "what lands" measure

- Where: `backend/utils/what_lands.py` (`outcome`, `order`, `MIN_TRIES`, `MEASURE`), used at `app.py` around lines 1436 to 1448.
- Background: an earlier check found lifts were almost never recorded. The file now has `MEASURE = 2`, so the counting was changed since. In 60 days: 213 recorded, 11 lifts, and the order of moves was changed by it 257 times.
- Questions: under the current measure, what is the lift rate week by week? What does `order` sort by, and how many tries and lifts does one person need before it changes the order? Is 11 lifts enough for the ordering to mean anything, by its own rule?

## Part 3. Waiting for Jack (do not start)

List these in your report as open. Each has the lead agent's recommendation.

1. **Run the check after an Apply by default.** It has never run by itself (0 in 60 days, 192 applies); it is off unless a person ticks it per runner (`backend/utils/runner_jobs.py:412`, `after_edit_auto ... is True`; the tick box is in `local/src/components/RunnerSettingsCard.tsx:311`). Recommendation: Jack ticks it for his own runner today, which needs no code. Making it the default for everyone means a command runs on a person's machine without them having asked, so that is his decision, not ours.
2. **Stop the "what lands" ordering until 2.9 is answered.** Recommendation: decide after reading 2.9.
3. **Slim the reply scorer** (`backend/services/reward_evaluator.py`): about 11,500 tokens in for 34 out, uncached, about $1.08 a month, and it fails 9 to 14% of scored replies. Needs model calls on saved cases to prove verdicts do not change. Recommendation: do it, after Jack agrees a cost.
4. **Shorter image descriptions** (`backend/utils/attachment_utils.py:78`): about 2,400 tokens written per image, about 1c each. Needs a before and after on a few images. Recommendation: low priority.
5. **Tool groups**: load rarely used tools only when a turn needs them. A design, not a patch; it follows 2.7.
6. **The later check-in fired 4 times in 60 days**, all four still low. Recommendation: fold into the low-moments plan, not here.
7. **Flag only, not to be changed**: in the first week of December 118 of 447 conversational turns ran in a safety context, and risk blocked 377 conversation openers. This is the safety layer.

## Out of scope

- New features (email, the Home Screen app, a mood view, anything else).
- Splitting `agent_workflow.py`, `app.py` or `Chat.tsx`.
- Dropping empty database collections, or any write to the database.
- Prompt or voice wording.

## Your report

Write it to `docs/audit-report-2026-12-11.md`. Lead with what Jack most needs to know. Then:

1. **Part 0**: the baseline numbers you saw.
2. **Part 1**: for each step, what changed (files), the tests added, the result of running them, the result on the copy without the change, and anything you did not do.
3. **Part 2**: for each item, the answers, the counts week by week, and your one-word verdict with its reason.
4. **Part 3**: the list, unchanged, plus anything Part 2 adds to it.
5. **Checked and not checked**: two plain lists.

If a step cannot be done as written because the code is not what this file says, do not improvise. Write what you found and move to the next step.
