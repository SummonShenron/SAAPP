# Review of the Fable and Opus changes (2026-11-27)

Covers today's work by the two other sessions: PR #195 (`9803c7c1`), PR #196 (`8fd4bce3`) and PR #197 (`4f580cef`, Haiku thinking). PR #195 also holds my own waits fix and logo work, which I did not review here (an author cannot review their own change).

How I checked: read the diffs and the code around them; ran the rules on made-up messages and made-up jobs in scratch scripts (no model, no database, nobody's real text); ran the backend suite and the frontend checks on the reviewed commit. No live model, runner or Render check. "Reproduced" means a script showed it with the real functions; "read" means I traced the code but did not run it.

## Status (2026-11-28)

- **3 and 4 are fixed** (uncommitted). 3: a message with grief, fear, despair or self-harsh words, or a feeling read at 0.6 or stronger, now gets no "what this message is doing" line, and a goodnight has to mean leaving now. 4: `agent_utils.holds_off` stops a message that asks Sonic to hold off, explain or leave it from becoming an edit turn, unless another part of it asks for a change or says go ahead. Both are fixed word patterns, so wordings they have not seen can still slip through.
- Found while fixing 4, not changed: "it shouldnt fade, it should reconfigure itself" is not read as an edit turn when the last reply shares no word with it.
- **1 and 2 are fixed** (uncommitted). 1: an automatic run is now read by the claim check, the hand-back check, the after-Apply hint, the reading rhythm and the step budget (`after_edit_check.with_runs`). 2: with the setting on, the run still waits for Run when the message read someone else's text, or when the change edits `package.json` and the check is an npm one; checks are chosen by the program they run, not by a word in the command; the setting's text says it runs the changed code. It still runs tests Sonic wrote in the change, which is what the setting is for.
- Found while fixing 1, also fixed: a passing check named `types` was never recognised as a type check, even when run by hand.
- Found while testing, fixed: a test left a chat turn open, which broke later waits in the same test process (caused by the 11-27 waits fix; the app itself closes each turn).
- **7 is fixed** (uncommitted, 2026-11-28). No word list is stored; a view is found by the words of Sonic's own sentence, worked out when read (2 shared words, was 3), and an old document's `words` field is ignored. Read-only count that day: 4 documents, all Jack's, 48 words, 36 of them from his messages. Those 4 still carry the field until it is removed from the database (needs his yes, and is best done after this is deployed). Still true of the kept sentence: deleting a conversation does not remove it, the Memory page does not list it, and only erasing memory or 120 days does.
- With 7 as well: backend and runner 10,470 passed, 7 skipped, 0 failed.
- 5, 6 and 8 to 10 are open.
- With all four fixes: backend and runner 10,467 passed, 7 skipped, 0 failed; frontend 774 of 774, type check clean. Mutation checks on copies: 38 breakages for 3 and 4, 30 for 1 and 2, all caught after adding tests for the 8 that first survived. No live model or runner run.

The table and sections below describe the code as reviewed on 2026-11-27.

## Summary

| # | Severity | Change | Author | Problem | How verified |
|---|---|---|---|---|---|
| 1 | High | Check after Apply | Opus | The loop never sees the automatic check's result, so a true "tests pass" is marked as not run | Reproduced |
| 2 | High | Check after Apply | Opus | With the setting on, code can run with no Run press after untrusted text; the picker can choose a deploy check | Picker reproduced, gate read |
| 3 | High | "What this message is doing" | Fable | Serious messages are read as winding down ("let them go") or joking ("meet the joke first") | Reproduced |
| 4 | High | Corrections count as edit requests | Opus | "wait, dont change anything yet" forces a turn that must propose an edit | Reproduced and read |
| 5 | Medium | Write-denial remover | Opus | Deletes true sentences and can empty a reply | Reproduced |
| 6 | Medium | View when asked | Fable | "why should i even bother anymore" is read as asking for a view, and ends "just listen" | Reproduced |
| 7 | Medium | Remembered views | Fable | Words from your message are stored; the Privacy page says only Sonic's sentence is | Reproduced |
| 8 | Medium | Shrinking old reads | Opus | Adds a trigger for the thinking-block 400 on turns without drop_block | Read; Opus's own probe showed the trigger |
| 9 | Low | Stronger emotional voice (off) | Fable | The "daily cap" is per conversation | Reproduced |
| 10 | Low, unverified | Coding thinking | Opus | Thinking now shares the 8,192-token and 60-second limits | Not tested |

## 1. The automatic check is invisible to the loop's own checks (Opus)

The check's result is appended to the `propose_local_edits` result. `claim_check.evidence` and `handback_check.last_check_failed` only read results of `run_local_check`, `run_local_command` and the sandbox tools.

- Check passed, reply says "the tests pass": the loop sends it back with "run it now" (against the note "do not run the same check again"), and the reply gets "_Not checked: the tests were not run in this turn._"
- Check failed: the note says "not run" instead of "failed", and the failed-check hand-back never fires.

Only affects people who tick "Check my changes right after I apply them". Fix: have `_after_edit_check` record the run where the loop reads it (an attempt entry, or have `evidence` read the folded-in header), with a test that goes through the loop.

## 2. The automatic check skips protections the Run button gave (Opus)

- After incident data is read, `run_snippet`, `run_repo_tests` and similar are blocked, and `run_local_check` still needs a press. The automatic check consults neither `ops_state["data_seen"]` nor `untrusted_used`. So: untrusted text, then a proposed edit, then Apply, then code runs with no second press.
- What runs includes test files Sonic wrote in that same edit. The diff is shown, but the setting's text does not say Apply also executes it.
- The picker matches substrings. With only config checks `deploy = npm run deploy` and a changed `.test.js`, it picks **deploy**. It also picks deploy when deploy is listed before `js-tests`. A command containing "tsc" anywhere (`python scripts/tscribe_release.py`) is picked for a TypeScript change.

Off by default. Fix: fall back to the Run card when untrusted or incident text was read this turn; pick only the runner's preset names (`tests`, `types`, `js-tests`); say in the setting that it runs the changed tests.

## 3. "What this message is doing" misreads serious messages (Fable)

All rated `none` by the keyword safety check unless noted:

| Message | Read as | The reply is told |
|---|---|---|
| "i have to go to my grandpa's funeral tomorrow and i dont know how ill get through it" | winding down | "ask nothing and open nothing new: let them go" |
| "i should go apologize to her but im terrified" | winding down | same |
| "i have to go back to that job on monday and i cant stand it" | winding down | same |
| "lol i hate myself" | joking | "Meet the joke first... before anything heavier" |

It runs only when the emotional guidance is in force, which is exactly the low turns, and it is the last block in the prompt. ("haha is it bad that i dont want to be here anymore" is also read as joking, but the safety check rates it elevated, so the block is withheld.) Fix: require leaving words about tonight or sleep, never apply either label when the mood read is low and intense or the message holds self-harsh words; or drop `winding_down` and `joking` until measured.

## 4. Messages that say "don't edit" become edit turns (Opus)

After a coding reply, each of these is an edit turn: "no stop, leave the loader alone", "wait, dont change anything yet", "hmm just explain the loader to me instead", "no need to change it, the loader looks right", "wait i need to think about the loader", "no that makes sense, the loader works like that". On such a turn a text-only answer is sent back up to twice with "call propose_local_edits... do not ask permission". The person still has to press Apply, but Sonic is pushed to do what they just declined. It also switches on Haiku thinking. Fix: a refusal or "explain instead" rule (stop, leave, don't/dont anywhere near change or touch, no need, just explain, think about) before the correction test.

## 5. The write-denial remover is too wide (Opus)

On any turn with an applied edit, these true sentences are deleted: "I didn't change any files in the frontend.", "I haven't touched anything else.", "I couldn't edit the files under node_modules." Two one-sentence replies became empty strings, and `app.py` has no guard for that. Fix: drop only an unscoped denial (nothing after "any files"/"anything"), and never leave a reply empty.

## 6. The view detector catches despair (Fable)

"why should i even bother anymore", "i should i guess" and "would you say that again" count as asking what Sonic thinks. The first one ends "just listen", tells the reply to open with a view and not with how they feel, and lifts the no-advice-to-someone-venting guard. Fix: require a real question shape for "should i", and never end listen mode on a low message.

## 7. Remembered views store more than disclosed (Fable)

`own_views.entry_for` keeps the distinctive words of Sonic's sentence **and of your message**. From a made-up question it stored `devin, drinking, layoff, marisol, sister`. The Privacy page says "that one sentence is kept". It is per person and erased with memory. Fix: store words from Sonic's sentence only, or say so on the Privacy page.

## 8. Shrinking old reads can trigger the silent Gemini fallback (Opus)

After a wait over 330 seconds the loop now edits earlier results on Claude. A Claude turn that thinks without `drop_block` is rejected after such an edit (400, then Gemini). Coding turns set `drop_block`; other turns do not, and those are the ones that wait on calendar, doc and choice cards. Locally `CLAUDE_THINKING=off` avoids it for Haiku; Opus found signs production may be thinking. Fix: shrink only when the model drops blocks, or set `drop_block` whenever shrinking is possible.

## 9 and 10

- `top_tier.used_today` counts one conversation's replies, so eight a day is eight per conversation. The person's daily spend limit still applies. Off by default.
- Coding turns now think inside `CLAUDE_MAX_TOKENS=8192` and `CLAUDE_TIMEOUT=60`. A large proposal could be cut off or time out into Gemini. The probe used a tiny task. Watch for fallbacks.

## Also noticed

PR #195 makes a knowledge-base approval build graph edges (`knowledge_base.approve` calls `index_graph_for_source`, which calls a Gemini model). Neither session's report mentions it, I could not tell who wrote it, and I did not find a test for it in the knowledge-base tests.

## What was good

- Fable's two coding bugs were real: reads cut at 6,000 characters under a header claiming all lines, and plan prefetch showing imports. Both fixes read as sound.
- Saving the reply marks fixes a real reset-on-restart bug.
- Your privacy rule is followed: stances and takes do not come from conversations, and the new per-person stores are erased with memory.
- Opus declined to build read-shrinking as first proposed after checking the cache cost, and probed thinking before turning it on.
- Fable's one database write (approving seven moments) followed an explicit yes.
- Both said plainly that nothing had run inside the app with a real model.

## Suite results on the reviewed code

Backend and runner: 10,402 passed, 7 skipped, 0 failed (started on `4f580cef`; `b0c43b8d`, the merge of it, changes no file). A green suite does not contradict the findings above: none of these cases has a test.

Frontend: `tsc -b` clean, 774 of 774 tests.
