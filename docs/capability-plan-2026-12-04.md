# Capability plan (2026-12-04)

Status (checked against the code on 2026-12-11; "built" means the code exists, not that it was tried live): **built:** message storage (`backend/utils/message_store.py`; whether the move of the existing database was run is not checked here), A1 edit a sent message (`rewindConversation` in `local/src/api.ts`, `editMessageLogic.ts`), A2 search past conversations (`/api/conversations/search`, `backend/utils/conversation_search.py`), A3 the page panel (`local/src/components/PagePanel.tsx`). **Not built:** A4 email through Resend (nothing in the code uses Resend), A5 Home Screen app (no web app manifest and no service worker), A6 mood and timeline view, A7 dictation. **Not checked:** Part B (the cost fixes). It comes from the capability audit of 2026-12-04 and Jack's answers to it.

## The constraint

The budget is roughly $30 a month. The last 30 days cost about $28: about $18 real use and about $10 evals and probes. So every step below either has no model cost or says what it costs. Paid steps wait until Part B has freed room.

Rules that apply to every step: no user content in logs; nothing from one person's conversations shapes anything shared; a changelog entry in the same change as any feature a person can see; no eval or live model call without Jack's yes.

## Update (2026-12-04, after checking the plan against the code)

Where this section and the text below disagree, this section is right.

**New first step: message storage.** The largest conversation is 7.2 MB of MongoDB's 16 MB per-document limit, about 100 days from full. Design: [message-storage-plan.md](message-storage-plan.md).

**Order:** B1, then message storage, A3, A2, A1, A5, A4, then B2, B4, B5. A6 in January. A7 is skipped.

**A3 is to be the full feature** (Jack, 2026-12-04): "load html and stuff" the way a coding assistant's browser tab does.

- Interactive pages with scripts, a result and source toggle, download, kept with the conversation, asking for changes, light and dark, phone layout.
- To settle in its design: whether it also opens HTML files from the connected folder, and whether Sonic looks at its own rendered page (a screenshot and its errors, using the hosted browser it already has).
- Safety to prove in a browser first: a frame with scripts and no same-origin access, inside a second frame meant to stop the page navigating away with data. A page written on a turn that read outside text waits for a press to run. WebRTC stays an open route.
- Revising a page needs its full source handed back: long earlier replies are shortened for the tool agent (4,000 characters).
- "Chart my spend" needs a way for Sonic to read those figures; not checked.

**Other corrections**

- A1: only the last 200 messages are in memory, so saving a shortened list the ordinary way would replace the whole conversation. It needs its own database update, and must also clear the checkpoint and the older-messages summary.
- A2: a plain word search over the largest conversation took under 0.1s; no text index is needed.
- A4: there are no reminders today (tasks are research, PR review and code audit). Send task results only at first, to the address the sign-in provider has verified.
- A5: an iPhone Home Screen app will likely need signing in once inside it (not tried on a device).
- A6: a mood word is already saved on each message, since 2026-12-02.
- B3 is dropped: the Flash Lite reasoner calls were before the Haiku reasoner (2026-11-11) and during the expired-key outage (2026-11-18 and 19).
- B4: recount without the outage days before paying for a comparison.

## Part A: features, in build order

Each step is its own change, with its own tests and changelog entry.

### A1. Edit a sent message

- **What**: an Edit control on the person's own last messages. Saving the edit drops that message and everything after it, then sends the new text as a normal turn.
- **Where**: `local/src/pages/Chat.tsx` (the control and the resend), a new endpoint in `app.py` beside `/api/chat/clear` (line 2761) that truncates a conversation at a message, with the helper in `backend/utils/app_utils.py` beside `save_conversation_turn` (line 374).
- **Decide first**: later messages are dropped, not kept as a branch (my recommendation). Whether memory already saved from the dropped turns is left alone (my recommendation: leave it; the Memory page can remove it).
- **Watch for**: a turn still running, a waiting approval card, and a waiting choice card in the dropped part; each must be ended, not orphaned.
- **Model cost**: none beyond the new turn.
- **Done when**: editing the third of five messages leaves two messages plus the new one, after a refresh as well.

### A2. Search past conversations

- **What**: a search box in the conversations list that finds conversations by words in their messages and shows the matching line.
- **Where**: `local/src/components/ConversationsBlade.tsx`, a new `GET /api/conversations/search` beside line 3062 of `app.py`, the query helper in `backend/utils/app_utils.py` near `list_user_conversation_summaries` (line 181).
- **Decide first**: how conversations are stored decides the method. If each is one document with a message list, a text index may not reach the messages and a scan capped by count is the fallback. Read `load_user_conversation_page` before choosing.
- **Watch for**: the 2026-10-14 slowdown was large reads on the event loop. The search must be capped, per person only, and run off the event loop.
- **Model cost**: none.
- **Done when**: a word used once, weeks ago, finds its conversation in under a second on Jack's account.

### A3. Side panel that renders HTML and charts

- **What**: when Sonic writes a page or a chart, it opens in a panel beside the chat, with a toggle between the result and its source.
- **Where**: a new panel component next to `SessionColumn.tsx`; detection of a renderable block in `MessageMarkdown.tsx`; a short rule in `backend/components/constraints.py` on when to write one.
- **Safety (not optional)**: a sandboxed frame with scripts allowed but no same-origin access, and a content policy that blocks all network requests, so a model-written page cannot read the session or call out. No external scripts in the first version: charts are drawn as inline SVG, so no chart library is loaded.
- **Decide first**: whether a page is kept with the conversation (my recommendation: yes, it is already in the message text) and whether it can be downloaded as a file.
- **Model cost**: about 1,000 to 3,000 output tokens a page, roughly 0.1c on Haiku. A longer page on the Flash voice costs about 1c, so pages should be written by the Haiku path.
- **Done when**: "chart my last week of spend" style requests render in the panel in light and dark, and a page that tries to fetch a URL is blocked.

### A4. Email through Resend

- **What**: Sonic can email the person. First version sends only two things: the result of a scheduled task, and a reminder the person asked for.
- **Where**: a new `backend/services/email_out.py`; the send hook at the end of `run_task` in `backend/services/user_task_runner.py` (line 171); the on/off setting beside the reach dial (`backend/utils/reach.py`); the key as `RESEND_API_KEY` in the environment, never in the repo.
- **Decide first**: the sender address on the sonicassistant domain; that email is off until the person turns it on; a daily cap per person (my recommendation: 3).
- **Never**: a mood check-in by email, another person's address, or anything when the reach dial is "none". An unsubscribe link in every message.
- **Model cost**: none; Resend's free tier covers this volume.
- **Done when**: a task run on Jack's account arrives as one email, and a test proves nothing is sent with the setting off.

### A5. Home Screen app with notifications

- **What**: the site can be added to an iPhone Home Screen and opens full-screen. Notifications follow as a second step.
- **Where**: a manifest and icons in `local/public/`, tags in `local/index.html`, a small service worker; for notifications, a subscription endpoint and a sender in `backend/services/`.
- **Cost**: no App Store and no fee. On iPhone, notifications work only after the person adds the site to the Home Screen (iOS 16.4 and later).
- **Decide first**: build the Home Screen part now and hold notifications until A4 shows whether email is enough.
- **Model cost**: none.
- **Done when**: Jack adds it on his own phone and it opens signed in, full-screen. This one cannot be verified from the desktop.

### A6. Mood and timeline view

- **What**: a private view of what the person was carrying and when it eased, from records Sonic already keeps.
- **Where**: a section on `local/src/pages/Memory.tsx`; a read endpoint over the state kept by `backend/utils/emotion_utils.py`.
- **Decide first**: what is stored today. If only the current state is kept and not its history, this needs a small per-day record first, counts and labels only, no message text.
- **Rules**: each person sees only their own; no score and no streak; a way to clear it.
- **Model cost**: none.
- **Done when**: Jack can see the last 30 days and delete them.

### A7. Dictation (last)

- **What**: a microphone button in the composer on desktop, using the browser's own speech recognition.
- **Why last**: the iPhone keyboard already dictates into any text box, and Safari's support for the browser feature is unreliable.
- **Model cost**: none.

## Part B: cost fixes

In order; each needs a before and after figure from `llm_usage_daily`.

1. **Label every probe.** About $4 of scripts ran without `llm_usage.mark_as_eval()` and counted as app spend. Agree a monthly figure for evals and probes (they were about $10).
2. **Reply scorer.** `backend/services/reward_evaluator.py` sends about 10,300 tokens to get 35 back, with nothing cached. Send only what the verdict needs. Worth up to about $1 a month. Needs a check that verdicts do not change on saved cases.
3. **Reasoner on Flash Lite.** 964 of 2,487 calls ran there and cost more per call than Haiku. Find out why; if it is a fallback, fix the route. About $0.60.
4. **Flash replies on low turns.** 727 replies cost $4.48, over four times the Haiku rate. This is item 3 of the low-moments plan: about $0.40 to compare, then Jack's blind picks. Saves about $3.50 if Haiku wins.
5. **Reply prompt order.** Haiku replies cache 21% of input against 73% in the coding loop. Moving the fixed parts first should raise that. It changes what the model weighs, so it needs a full `character_eval` before and after (about $1 in total) and Jack's read of the replies before it goes live. Do it last.

## Not doing

- Live voice conversation: priced per minute, too dear for this budget.
- A person adding their own MCP server: untrusted tool output is a real risk.
- Batch pricing for background jobs: saves under $1.50 a month.
- More connectors, until Jack names one he needs.
- A long research report mode, until Part B has freed the room.

## Open questions for Jack

1. A1: drop later messages, or keep them as a branch?
2. A4: which address sends, and is a cap of 3 emails a day right?
3. A5: Home Screen only for now, or notifications too?
4. A6: do you want history kept from now on if it is not kept today?
5. Part B, step 1: what monthly figure for evals and probes?

## What this plan does not know

- How conversations are stored, which decides A2's method.
- Whether mood history exists, which decides A6's size.
- Why the reasoner ran on Flash Lite.
- The saving from prompt order; cached-token prices were not in the audit's figures.
- Whether an edit, regenerate or pin control already exists in part: the audit searched by name and did not read every hit.
