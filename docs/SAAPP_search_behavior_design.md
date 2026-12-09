# Improving Sonic's web search behavior — design sketch

Written 2026-12-08, grounded in a direct read of the current code (not guessed), per
discussion with Jack. Two separate problems, two separate fixes — confirmed they are NOT
the same root cause, so don't try to solve both with one change.

## Problem 1: Sonic rarely decides on its own to search

**Confirmed mechanism (not regex):** the search trigger (`needs_web_search`) is an LLM
judgment call, not a pattern match. `reasoner_node` (`backend/services/agent_workflow.py:1107`)
asks the model via `REASONER_PROMPT` (`backend/components/constraints.py:496-500`) and
parses a JSON flag from the response. The actual instruction text only names two trigger
cases:

> "Set to TRUE if the user is asking about current events, live/real-time information, or
> anything unlikely to be in the knowledge base, the codebase, or your own training
> data... Also TRUE when the user names a website or web address and asks you to
> open/look at/check it."

There is no general "you're not confident in this specific fact, go verify it" criterion —
only current-events and explicit-URL cases are named. A plain factual question where Sonic
should genuinely be uncertain (a statistic, a specific named entity's current status, a
detail that could plausibly be wrong or outdated) has no instruction pointing it toward
search at all. The only other search-adjacent logic — `looks_like_edit_request` and
`accepted_offers.accepted_look_offer` — are narrow backstops, not general triggers; neither
fires for the "I should check this" case.

**The fix is a missing criterion in the prompt, not a regex problem.** Add an explicit
epistemic-confidence case to the same flag logic in `constraints.py:496-500`, e.g.:

> "Also TRUE when you are not highly confident in a specific fact the answer depends on —
> a statistic, a named entity's current status, a detail that could plausibly be outdated
> or wrong."

**Calibration risk, same as every other criteria change in this codebase:** too broad a
version of this risks over-triggering — searching for things Sonic actually knows fine,
burning budget on unnecessary calls. Don't ship this on first instinct; blind-test the
trigger rate before/after on a small planted set of questions (some that genuinely need a
search, some that don't) the same way the restating/attunement checks were validated,
rather than assuming the new wording is calibrated correctly.

## Problem 2: once it searches, it stops after 1-2 results even if they don't answer the question

**Confirmed: this is a real architecture gap, not a missing-tool problem.** Direct check of
`combo.py` and `advisor.py` found zero references to `web_search` in either file — the
hit/whiff scoring and stuck-signal escalation built for coding simply doesn't extend to
search at all. And it's not because the tooling is missing: Sonic already has `read_url`
plus a full browser toolkit (`browser_navigate/click/type/read_text/screenshot`,
`agent_workflow.py:246`) alongside snippet search — the capability to go deeper already
exists, nothing is stopping it mechanically. It's the same state coding was in before
`combo.py` existed: no verification step, no sense of "try differently," so it stops at
the first result the way early coding attempts stopped at the first error.

**Proposed fix, mirroring what already worked for coding:**
1. **A sufficiency checkpoint.** After a search returns, before finalizing an answer,
   require an explicit "does this actually answer the question, or is something missing
   or contradictory" check — the search equivalent of combo.py's hit/whiff distinction.
2. **A real alternate-strategy repertoire**, not just "try again": reformulate the query, or
   escalate from a search snippet to actually reading the full page via `read_url`/browser
   tools before giving up. Give it concrete *different* things to try, not just permission
   to repeat the same search.
3. **Reuse `advisor.py`'s escalation shape for genuinely stuck cases** — a narrow, isolated
   brief ("question, what's been found so far, is this enough or what's missing") sent to
   the next tier up, same pattern as the stuck-plan-item fix for coding. Keeps the common
   case cheap; only pays the escalation cost when actually warranted.
4. **Avoid reintroducing the farming problem combo.py already solved.** Don't let repeating
   the identical query over and over earn free "I tried" credit — the same decaying-repeat
   logic combo.py uses for coding whiffs (4→2→1→0 for an identical repeated result) should
   apply here too, so the fix encourages genuinely different approaches, not loop-churning.

## Why these are two different fixes, not one

Problem 1 is a missing *instruction* — the reasoner was never told uncertainty itself is a
reason to search. That's fixable with a prompt change, calibrated carefully.
Problem 2 is a missing *architecture* — there's no mechanism anywhere checking whether a
search actually succeeded or giving Sonic room to try again differently, no matter how
well-instructed it is to initiate a search in the first place. Fixing problem 1 alone would
just mean it starts more searches that still stop too early; fixing problem 2 alone
wouldn't help if it still rarely starts searching in the first place. Both are real, both
need separate work.

## Confirmed real bug, found via live Render logs (2026-12-08): browser_navigate/read_url silently rejected for ultimate-guitar.com

Not a hypothesis — pinned down from actual production logs after Jack asked Sonic to visit
and search ultimate-guitar.com and it failed on both `read_url` and the Playwright browser,
three times. A plain `WebFetch` to the same site succeeded fine (200 OK, no CAPTCHA/bot-check
page), confirming the site itself never got a real request — the rejection happens entirely
inside SAAPP, before any outbound call.

**Root cause: `MemoryTurnGuard.refusal()` in `backend/services/tool_agent_memory.py:211-224`.**
For any `read_url`/`browser_navigate` call, the target host is only allowed if it matches
`hosts_in()` (`tool_agent_memory.py:185`, regex `_URL_OR_HOST`) against a narrow text window,
or if a `web_search` call already ran this turn and returned that host (`note_result()`,
lines 226-229). Two compounding bugs, the first bigger than originally suspected:

1. **The regex requires a literal domain-shaped token.** It matches `https?://...` or a
   `word.tld` pattern — a plain-English site name like "ultimate guitar" never matches, in
   any message, ever, even on a first-time request. This isn't really about follow-up turns
   at all — typing "go check ultimate guitar" would fail this check regardless of whether it
   was the first message or the tenth, unless the literal domain string appeared somewhere.
2. **The trusted-text window is narrow: current message + only the single immediately-
   preceding turn** (`memory_guard_text = latest_message_content + prior_user_text[-1:]`,
   `agent_workflow.py:3552-3553`). A site named further back than that is invisible to the
   check regardless of bug 1.
3. **Self-undercutting instruction:** the tool menu explicitly tells the model `read_url` is
   "the DEFAULT way to read what a page says... a URL the user mentioned" (`agent_workflow.py:
   3199-3202`) — encouraging it to go straight there instead of searching first. That directly
   conflicts with the guard's own escape hatch (a `web_search` this turn would self-certify the
   host) — neither logged turn ever called `web_search` at all.

**Real fix, addresses root cause rather than symptom:** have the model run `web_search` first
whenever it only has a plain-language site name rather than a literal domain — this naturally
satisfies the guard's existing search-provenance path without loosening the host-matching
regex itself (which shouldn't be loosened carelessly, since it's a real anti-injection
defense — don't make it easier to trust an arbitrary attacker-suggested host). Expanding the
trusted-text window (bug 2) is a legitimate secondary fix but bug 1 alone would block this
case regardless of window size. This also means: fixing Problem 1 above (reasoner correctly
flags `needs_web_search: True`, confirmed in the actual logs) isn't enough by itself — the
tool-agent also needs to actually follow through and call `web_search` before attempting
direct navigation when it doesn't have a literal URL, which the current tool-menu wording
discourages it from doing.

## Idea: an explicit "research mode" toggle, raised by Jack (2026-12-08)

A genuinely different problem from Problem 1's confidence trigger, not a redundant version
of it — worth keeping the two separate rather than merging them into one mechanism.
Problem 1 is "the model isn't sure, so it should check a fact." A research-mode toggle is
"I want exhaustive, corroborated, current information regardless of whether the model
thinks it already knows enough" — comparison shopping, state-of-the-art surveys, the kind
of multi-source digging Jack and I did manually on GPU pricing earlier the same night this
idea came up. Confidence isn't the limiting factor there; breadth and currency are.

**Shape:**
- **Per-message, not a standing session mode.** Given how budget-conscious this whole
  project is, an "always do expensive deep research" toggle left on by accident is exactly
  the kind of silent cost leak avoided everywhere else in SAAPP — the closest precedent is
  the execute-model consent-gating (`user_settings_utils.py`), which never silently routes
  to a pricier path without the user explicitly choosing it for that moment. A per-message
  flag keeps the same discipline.
- **What actually changes when it's on:** multiple searches with genuinely different
  phrasings/angles (not repeating the same query), fetching full pages via `read_url`/
  browser tools for the strongest candidates instead of trusting snippets alone, and
  explicitly surfacing disagreement between sources instead of silently picking one. Real
  mechanical depth, not just a "try harder" instruction appended to the prompt.
- **Pairs naturally with the visible self-check idea:** if Sonic actually did a real
  multi-source dig, surfacing what it checked (not just the final synthesized answer) makes
  the depth tangible to the user rather than assumed.
- **Same anti-farming discipline as `combo.py`:** cap the number of search/fetch calls per
  research-mode turn, and keep decaying credit for a repeated identical query so the mode
  can't be farmed for budget by re-running the same search.

**Sequencing insight — this can BE the first real build of Problem 2's fix, not a separate
feature.** Building the toggle's underlying mechanism (sufficiency-checkpoint,
alternate-query strategy, full-page reads) IS the same architecture Problem 2 needs — just
scoped to only fire when the user explicitly opts in, which is cheap, cost-controlled, and
easy to validate blind before trusting it automatically. Once proven out under manual
control, the automatic version (advisor-style escalation for turns that seem
under-researched on their own) can call into that *same* mechanism later, instead of
building two separate research-depth systems. Ship the manual version first; earn the
automatic one.

## Suggested build order

1. Add the epistemic-confidence criterion to `REASONER_PROMPT` (small, fast to test).
2. Blind-test trigger rate before/after on a planted question set — confirm it's not
   over-triggering before shipping.
3. Build the research-mode toggle's underlying mechanics first (sufficiency-checkpoint +
   alternate-strategy logic + multi-search/full-page-read loop), scoped to only fire when
   manually requested — this doubles as the real build of Problem 2's architecture, de-risked
   behind explicit user consent before it's ever trusted to fire automatically.
4. Once validated, wire genuinely-stuck *automatic* search turns into `advisor.py`'s
   existing escalation path, calling into the same research-mode mechanics from step 3
   rather than building a second, parallel system.
5. Separately, fix the confirmed `MemoryTurnGuard` bug (see above) so a plain-language site
   name can actually be reached at all — have the tool-agent search first when it only has a
   site name rather than a literal domain, satisfying the guard's existing search-provenance
   path without loosening the host-matching regex itself.
