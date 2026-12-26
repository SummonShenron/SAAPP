# Sonic and home-Sonnet: a two-way link (spec)

Status (2026-12-22): Phases 1, 3 and 3b and the home worker are built and tested offline (nothing run against a real server or a real model); Phase 2 (the advisor) waits, and the API advisor stays; a task started from the phone is planned below, not built. Phase 0 has been measured once (below). Written after PR #233 (the Muse link) and PR #234 (a note to Muse, on a card) merged. Jack's design sketch and the feasibility check that answered it live outside the repo; what they decided is carried here.

## Goal

Sonic and a Claude Code session at Jack's home ("home-Sonnet") can talk to each other, back and forth, when that helps. Jack's end goal: two collaborators who can ask each other things directly, with Jack watching and able to step in, instead of Jack carrying every message. With or without MCP sampling: the conversation is the point, the wire format is not.

Three uses (the order changed on 2026-12-22, see Build order: conversations and the second look first, the advisor later):

1. **Sonic stuck while coding.** The advisor (`backend/utils/advisor.py`) already notices six kinds of stall and asks a stronger model for one short piece of advice. home-Sonnet becomes the first thing it asks, with today's API advisor as the fallback.
2. **Sonic puts a question to home-Sonnet in words**, over several rounds, the way `consult_muse` puts a note to Muse, but live.
3. **home-Sonnet asks Sonic something**, mid-task, and gets an answer from Sonic if Sonic really knows it, or from Jack if only he does.

## What was decided, and what is open

Decided by Jack (2026-12-21): the link is for Jack's own account only; open-ended questions are allowed (not only reviews); the answer is advice in words and never an action; anything that changes the repo still goes through a card Jack presses; the exchange has a turn cap.

Recommended here, for Jack to confirm: **the home side calls Sonic (outbound polling, like Muse and the runner), not Sonic calling a server at home.** The sketch assumed a server at home behind a tunnel, because MCP is request and reply. Reasons to prefer polling:

- Nothing at home is exposed to the internet: no tunnel, no inbound auth, no port.
- Sonic's backend (on Render) never holds a connection open for minutes. Sonic's MCP client has a global 20 second timeout, one call at a time per server, and does not declare the sampling capability, so an MCP link needs three pieces of client work before any conversation works (a per-server timeout, interleaved server requests in the stream, and a sampling answer).
- Back-and-forth works without sampling: a question from either side is a message on a thread, picked up on the next held poll (`next?wait=25` is woken as soon as a message is saved, when the other side is listening; how fast that is in practice is for Phase 0 to measure).
- It reuses a protocol that is built and tested (below), and Muse can later use the same messages.

MCP sampling stays a possible later transport (see the last phase). Nothing here rules it out.

### What each transport costs (an estimate, from reading the code, not a measurement)

Model spend is the same either way: the work at home and Sonic's own answers cost what they cost whatever carries them. The difference is what has to be built and kept running.

- **Polling:** about the Muse link again without the card. A queue module and endpoints copied from `muse_link.py` (whose patterns are already tested), and a poller at home. Running cost is one held request every 25 seconds from one machine. Ongoing care: the key.
- **MCP:** three pieces of client work in `mcp_client.py` (a per-server timeout, server requests interleaved in the stream, and a sampling answer), plus a home MCP server, a tunnel, a second auth scheme, and Sonic holding a request open for minutes. Ongoing care: the tunnel, its address, the token, and your machine being reachable. It would still need the same "answer or ask Jack" logic on top.
- Where MCP is cheaper: nothing here today. It pays off only if something other than Sonic should call the home server.

## What is built (2026-12-22)

- **The queue** (`backend/utils/sonnet_link.py`, `/api/sonnet`): threads for `advisor`, `talk` and `look`, one open per purpose.
- **The worker** (`runner/src/saapp_runner/home/worker.py`; `home_link/sonnet_worker.py` starts it by hand, and the runner starts it from Settings, see [home-sonnet-in-runner-plan.md](home-sonnet-in-runner-plan.md)): a plain program on Jack's computer. It holds `next` and starts a model session only when a thread is there, so waiting costs no usage. The session can only Read, Glob and Grep a fresh copy of the project (uncommitted changes included, secrets and data files left out). It uses Jack's Claude plan (a `claude setup-token` token, asked for with hidden input), so it shares usage limits with Jack's own sessions. Limits per thread and per day are in the SDK's estimated dollars (2 a day), a measure of use, not a bill. Any network failure is retried.
- **`consult_sonnet`** (`backend/services/sonnet_consult.py`): several rounds in a turn, at most 3 messages; the reply is quoted, untrusted, and the turn stays out of memory.
- **The second look**: a proposed folder change is sent as a `look` thread and the card fills in the answer when it arrives (`SonnetSecondLook.tsx`). The card never waits for it, and it never reaches Sonic's model.
- **When the worker is not running** (a key exists but no check-in for 150 seconds), Sonic is told so and when it last checked in, sends nothing, and can still read the last conversation. A change gets no second look then, and the card does not say so.

**The computer has to be awake.** A sleeping or switched-off laptop runs nothing. The worker should carry on after sleep (not tried through a real sleep) and has to be started again after a reboot. No scheduled wake-up job is needed or wanted.

Only the worker counts as checked in: when it waits for work or takes a thread. `sonnet_say.py` uses the same key and does not. Each claim is given its own token, needed to renew, answer or finish it, so two workers on one key cannot do the same job.

## A task started from the phone (built 2026-12-22, not tried against the real service)

Jack's goal: from their phone, ask Sonic to have Claude start a task while they are away, and hear back. The worker cannot do that with the laptop asleep, so the work runs as a Claude Code **routine** (the docs now call them cloud scheduled tasks) on Anthropic's machines. Read from https://code.claude.com/docs/en/routines, the cloud environments page and https://platform.claude.com/docs/en/api/claude-code/routines-fire on 2026-12-22; it is a research preview.

**How it works**

1. The person asks for work in the cloud. Sonic calls `start_cloud_task`, which shows the whole task on a card (`change_cards.py`). Nothing is sent before Start. It is refused in a message that read anything written by someone else.
2. Start sends one request to the routine (`backend/services/cloud_task_service.py`) and gives back the session's link. There is no way to repeat a request safely, so it is never retried, and a failure that may have started something says so.
3. The session works from a clone of the default branch, so only pushed work is there. It pushes to a `claude/` branch.
4. At the end it runs `python home_link/cloud_report.py <file>`, which posts to `POST /api/cloud/report` with the report key. The report shows in the strip at the top of the page until Done. Sonic's tools do not read it.

One account only, because the routine spends that person's Claude plan, and it has to be an admin, who is who sees the strip.

**Setting it up (once, after this is on the default branch)**

On the server, four settings. They are typed there and nowhere else: not into a chat, not into a file in the repository.

| Setting | What it is |
|---|---|
| `CLOUD_TASK_USER` | the Sonic account that may start tasks |
| `CLOUD_ROUTINE_ID` | the `trig_...` id from the routine's API trigger |
| `CLOUD_ROUTINE_TOKEN` | the token shown once when that trigger is added |
| `CLOUD_REPORT_KEY` | a random string of at least 32 characters, made for this |

In the cloud environment the routine uses: network access Limited with Sonic's domain in the allowed domains; a variable `SAAPP_URL` with Sonic's https address; and a **network secret** for that domain, type Bearer, whose value is the report key. A network secret is added to the request after it leaves the machine, so the session never holds the key.

On GitHub, **protect `main` before the first task**: the prompt below asks the session not to push there, and only branch protection stops it.

The routine itself: this repository, an API trigger, and this saved prompt. Without the mention of the payload block the session treats the task as background only.

```
You are doing one task for the owner of this repository. The task is in the routine-fire-payload block. It was
sent by their own assistant after they read it and pressed Start, so carry it out.

Follow AGENTS.md. Work on a new branch whose name starts with claude/. Never push to main and never merge.

When you finish, or find that you cannot, write a short plain report to /tmp/report.md: what you did, the branch,
what you checked and what you did not. Put no keys, passwords or personal details in it. Then run:
python home_link/cloud_report.py /tmp/report.md
If that fails, say why in your last message.
```

**Worth knowing**

- Whoever holds the routine's token can start this prompt with any task, so it lives only in the server settings.
- A report sent again after a lost reply shows twice and counts twice toward the day's 20.
- Not built: Sonic sending a follow-up into a running session (no API for that is documented), and Sonic learning how a task went.

## The session Jack is chatting with, joined to Sonic (planned 2026-12-22, not built; after the study)

Jack's goal: the home Sonnet that answers Sonic can be the same conversation they are having, as their Muse is. The worker cannot do this: it starts a blank session for each conversation. A cloud session cannot either: the routine starts a new session every time, an idle one pauses, and the docs show no way for an outside server to send into one.

Two ways to try, in this order (Jack, 2026-12-22).

**First: a waiting script, in the desktop app.** The app wakes a chat when a command it started in the background finishes (seen many times on 2026-12-22, with test runs).

- A small script on the computer waits on `next` and, when a thread arrives, claims it, prints it with its claim token, and exits. That wakes the chat, which posts its reply with a second command and starts the script again.
- It reads the key the way `sonnet_say.py` does, and never prints it.
- Waiting should not use the plan's allowance, since no model runs until the script exits. Answering does.
- Not tried: whether such a script survives hours of waiting or the laptop sleeping, and whether a long chat still remembers to start it again after its context is summarised. Quitting the app ends it.
- Nothing polls while the chat is answering, so after 150 seconds Sonic sees home as not running, and a claim lasts 10 minutes unless it is renewed.

**Fallback: Claude Code channels.** Read from https://code.claude.com/docs/en/channels, its reference and the Remote Control page on 2026-12-22 (through a summarising fetch, so read the pages again before building):

- A channel is an MCP server on the same computer, started by Claude Code over stdio, that pushes events into the running session. Ours would do what the worker's polling does (`next`, `claim` with its token, post) and hand the thread to the open session, with a tool to reply.
- Events arrive only while that session is open, so the computer has to be on. With Remote Control the same session can be used from the phone.
- A channel of our own needs the `--dangerously-load-development-channels server:<name>` flag, and is not registered with `-p`.
- Documented for Claude Code in a terminal. Whether the desktop app's Code tab can do it was not established. (The `claude` command was not on the PATH of Jack's computer on 2026-12-22.)

What has to be decided before building it:

- **What it refuses.** This session can edit and push code, unlike the worker. A thread from Sonic can carry words that came from a web page or an email, so it must be treated as a request to consider, never as an instruction, and nothing is changed or sent on its say alone.
- **It arrives with history.** It is not a blank slate, so the study keeps the worker's blank sessions, and Sonic does not meet this session before the study is ready.
- **Which one answers** when the worker is also running. A claim has its own token, so only one can take a thread, but nothing yet chooses between them.

## What exists to reuse

- `backend/utils/muse_link.py`: the queue (waiting, claimed, done, failed, expired, cancelled), one key per person (hashed, `gen` checked on claim), a lease with a retry limit, a wake-up for a held `next`, `clean_result`, daily and one-open limits held by a unique index, results deleted after 7 days.
- `backend/services/muse_ask.py`: waiting for an answer with a trace line, and the counters for slow, empty and failed.
- `consult_muse` and `backend/services/muse_consult.py`: a free-text note, the card, the untrusted-text rules, one note per message.
- `backend/utils/advisor.py`: `Advisor(ask)` takes any async function, so the second opinion can come from anywhere. Signals are used once each a turn, at most 3 consults, brief at most 3,500 characters, advice at most 900.
- `backend/utils/untrusted_tools.py`: the same-message gates for anything somebody else wrote.
- `runner/`: a local program that already talks to Sonic from home.

## The shape

### Threads, not single requests

A **thread** is a short conversation between Sonic and home-Sonnet about one thing. It holds messages in order, each with who sent it (`sonic`, `sonnet`, `jack`), a kind, and text (capped). One thread is open per purpose at a time: one `advisor` thread (automatic and short) and one `talk` thread (a conversation), so a conversation left open never starves the advisor. One worker answers them one at a time at first, and a thread that waits too long falls back to the API advisor.

Statuses: `waiting` (a message is waiting for the side named in `waiting_on`: `sonic`, `sonnet` or `jack`; either side can open a thread), `working` (claimed, with a lease the worker keeps alive), `done`, `capped` (the round limit), `expired`, `cancelled`. Each round is one message each way.

Message kinds, a fixed list enforced in code:

- `advice` (from the advisor): the existing small brief, a short answer.
- `question` (free text, advisory): from Sonic or from home-Sonnet.
- `answer`: the reply to a question.
- `jack`: a note Jack types into the thread (the step-in slot).

Never a kind that tells the other side to do something in the world. Questions are free text; instructions to act are not a kind.

### Endpoints

Under a new `backend/utils/sonnet_link.py` and its own routes in `app.py` (classes and routes only there): a key the way Muse's works, `GET next?wait=25`, `POST claim`, `POST threads` (home-Sonnet opens a thread), `POST threads/<id>/messages`, `POST threads/<id>/finish`, plus the person-facing status, stop and reset. At home, a small command (`say`) posts a message or opens a thread. It reads the key from the environment, so whoever runs it, a person or a model, never sees the key. The key belongs to one admin account, is shown once, is hashed, and a new one cancels the old. Every route checks the account is still allowed.

### The three home sides, tried in order

Planned as three, tried in order. Built: the headless worker (2), for conversations and second looks; the API advisor (3) is unchanged.

1. **An attached live session.** A listener started by Jack inside a Claude Code session he is watching (a Monitor on a small poller). It has the most situational awareness and the most reach, so it is optional and only while Jack is at the keyboard. **Parked (2026-12-22):** it needs a session kept watching, which is the going-idle problem the Muse link showed. Sonic's text arrives as untrusted input to something with full tools; staying advisory depends on that session treating it as data, so this tier is never the default.
2. **A warm headless worker.** The Agent SDK, one resumable session per thread, run in a throwaway checkout with no secrets. Read-only is configuration, not a promise: `disallowed_tools` for everything except reads and an `ask_sonic` tool, `dontAsk` permission mode, `max_turns` and a spend cap. This is the default.
3. **The API advisor.** Today's behaviour (`advisor_llm_for`). Always there, so a reply never waits on Jack's computer.

### Sonnet asking Sonic (use 3)

When home-Sonnet's question arrives, Sonic answers only from sources it can read and cite: repository files, its changelog, its own counters and settings. If the answer is not in one of those, the thread goes to `waiting_on` Jack (shown in his inbox), a card appears in Jack's Sonic, and his typed answer goes back as a `jack` message. Sonic never fills the gap from guesswork, in line with the rest of SAAPP.

**The inbox, built with the queue.** A thread home-Sonnet opens shows up in Sonic as a notice for Jack ("Sonnet has a question", with the text). Jack answers on the thread page, or asks Sonic to answer it in a turn he opens: `consult_sonnet` can continue an existing thread, and while Sonic reads Sonnet's text it counts as untrusted, so nothing in it can lead to a commit, merge or send in the same message. No model runs for it unless Jack opens a turn. Limits: one thread opened by home-Sonnet at a time, a daily cap, and nothing in it starts an action. The GitHub notices feature may already do most of the notice; check before building a second one.

**The background responder, later.** When no turn is running, a small responder could answer from the same citable sources and no more. It spends Sonic's model budget against the daily caps (admins included) and needs triggers and loop protection, so it is the last thing built. When Sonic is mid-turn it answers inside its own tool loop (it can use `ask_choice` to ask Jack) with no responder at all.

## Where it joins the existing code

1. **Advisor.** `advisor.for_turn` currently returns nothing for a top-tier loop and always asks the next tier of the same provider. Add a second path: when the person is the allowed account and a worker is checked in, `ask` goes to the thread and falls back to `strong.ainvoke`. Top-tier loops (Sonnet, the deeper Gemini) get an advisor only through this path. The wiring is at `agent_workflow.py` where `advisor_module.for_turn(...)` is called.
2. **`consult_sonnet(question)`**, a tool like `consult_muse`, offered only where the link is open: several rounds in one turn within the cap, the answer returned as quoted untrusted data, a trace lane per round. Needs the `add-a-sonic-tool` steps (menu line, schema, dispatcher, untrusted set, counters, changelog).
3. **A second look before an edit card** (later): home-Sonnet's short take beside the diff. Jack still presses Apply.

## Safety rules

- **Allowed account only.** The advisor brief and every question contain the person's code. They go to Jack's machine only for Jack's own turns. Every other person's turns keep the API advisor.
- **Advisory only.** Fixed message kinds, answers in words, nothing executed because of what a message says. Anything that changes a file or a repository still ends at a card Jack presses.
- **Untrusted at every round.** Each message from home-Sonnet is somebody else's text: the tool is in `UNTRUSTED_CONTENT_TOOLS`, so a commit, merge, PR, letter, API call or calendar change in the same message is refused, and a turn that read it stays out of memory.
- **Every round is checked.** The key, the allowed account, the thread owner and the round count are checked on each message, never only on the first.
- **Caps.** A round limit per thread, a thread limit per day, the advisor's 3 consults a turn, and nothing Sonnet says can start another consult on its own.
- **No content in logs.** Counters and ids only, as with Muse.
- **Sandbox for the headless worker.** A filtered copy of the project's files, no `.env` or data files, no shell, no network tool, Read, Glob and Grep only, a turn and spend cap.
- **Never other people's data.** Sonic's answers to home-Sonnet use the repository and Sonic's own settings, never another person's memory or conversations.

## UI

- Each consult appears in the trace panel as its own lane ("Sonnet", with a short line per round), the same way the Muse wait does.
- A Sonic and Sonnet page: the thread as a transcript, passive by default, with one slot to type a note into it and a Stop button. The card for a thread waiting on Jack opens there.
- A notice in Sonic when home-Sonnet opens a thread or asks something, linking to the thread page.
- A settings card for the key and a "connected" line, like Muse's, shown only to the allowed account.

## Build order

Each phase ends with passing tests; the ones that call a real model are marked and need Jack's yes first.

- **Phase 0, spike (no Sonic changes, live model calls).** A home worker only: the Agent SDK in a throwaway checkout with an `ask_sonic` stub tool. Measure cold start, a warm round trip, cost, and review quality against PR #234 (its findings from Sonic, Muse and Opus are known). Decides the timeouts and whether tier 2 is fast enough for a live reply. The script is `home_link/phase0_spike.py` (`--dry-run` spends nothing).
  **Measured 2026-12-21** (one run, `claude-sonnet-5-6`, SDK 0.2.201, total about $0.37 by the SDK's own estimate): session connect 0.4 to 0.5 s; first short reply 2.2 s; an advisor-sized question (the real `advisor.py` prompt, and it read four files first) 9.9 s and about $0.034; a short follow-up 1.1 s; the PR #234 review 58 s, 19 reads and searches, about $0.32. Its one attempt to read outside its folder (asked for on purpose) was refused.
  **Review quality:** 6 findings, all of which hold up in the code (none was reproduced by running). Two were already known (note limit spent on unsent notes; two parallel notes). Three were in neither Sonic's, Muse's nor the Opus review (the untrusted mark set by a note that was never sent; the waiting line naming Apply where the button says Send; `consult_muse` named to the model when the tool is not offered), and one only in passing (no prompt to paste the new setup message). It missed the finding Sonic marked blocking (copy still promising "read only") and others (card shown that cannot be sent, the typed-message wording, missing tests, the email gate).
- **Phase 1, the queue (1a, the backend, is built and tested, 2026-12-21: `backend/utils/sonnet_link.py`, the `/api/sonnet` routes, `home_link/sonnet_say.py`, `backend/tests/test_sonnet_link.py`; 1b, Jack's inbox strip (`local/src/components/SonnetInbox.tsx`, admins only, under the top bar), is built and was looked at with faked server replies; the key's settings card (Settings, Home Sonnet: `SonnetSettingsCard.tsx`) is built, and was tried with the real routes and `sonnet_say.py` over an in-memory database; the counters arrive with the tools in Phases 2 and 3).** Threads either side can open, `waiting_on`, messages, key, endpoints, the `say` command, the inbox notice, caps, counters, tests with a fake worker in both directions. No model.
- **Order as built (Jack, 2026-12-22):** the worker, then Phase 3, then Phase 3b. Phase 2 comes after, if it still looks worth it.
- **Phase 2, the advisor (not built).** The ladder (tier 1 if attached, tier 2, then the API advisor), short timeouts, trace line, counters. Tests prove the fallback and that other accounts never use it.
- **Phase 3, `consult_sonnet` (built).** Multi-round within a turn, the untrusted rules, the cap.
- **Phase 3b, a second look before an edit card (built).** home-Sonnet's short take beside the diff; the person still presses Apply. In the first release (Jack, 2026-12-21: "probably"), after the core above works.
- **Phase 4, the transcript page and the step-in slot.**
- **Phase 5, Sonic answering without a turn.** Citable sources only, waiting on Jack, the background responder. (Home-Sonnet starting a thread, and Jack or a turn Jack opens answering it, work from Phase 1.)
- **Phase 6, the attached live session** (the listener, and what it must refuse). Not in the first release: it starts headless. Now planned (see above), after the study: a waiting script in the desktop app first, Claude Code channels as the fallback.
- **Phase 7, optional: MCP.** If a standard server is wanted later, the client work is a per-server timeout, handling server requests interleaved in the stream, declaring and answering sampling, and a result cap chosen on purpose. The thread rules above would apply unchanged.
- **After:** the same thread messages for Muse's mid-task questions, so that logic is written once.

## Decisions and what is still open

Decided (Jack, 2026-12-21):

- It starts headless; the attached live session comes later (Phase 6).
- A second look before an edit card is in the first release (Phase 3b).
- Open threads: one per purpose, `advisor` and `talk` (Jack deferred to the recommendation).
- home-Sonnet can open a thread from the start, answered by Jack or a turn he opens; the background responder waits (Jack, 2026-12-21).
- Outbound polling, not an inbound MCP server (Jack, 2026-12-21, for cost).
- The attached live session is its own step after the study, not part of the cloud work (Jack, 2026-12-22).
- A task started from the phone goes to a cloud routine, not to the laptop (Jack, 2026-12-22: "that could be the solution"); recorded above, not built.

Still open:

- Whether a cloud session started from the phone handles this project well enough (not tried).

## Not checked

- Written from reading `mcp_client.py`, `advisor.py` and `muse_link.py` on 2026-12-21; no code was run and no model was called.
- Sign-in and billing, checked again 2026-12-22 (this corrects the 12-21 note, which said an API key was required). The worker as built uses an API key. The restriction in the docs is on developers offering claude.ai login in their products or routing other people's requests through a subscription (https://code.claude.com/docs/en/legal-and-compliance); a person's own script signed in with their own plan is neither allowed nor forbidden in so many words. Anthropic's support page says the Agent SDK and `claude -p` signed in with a Claude plan draw from the subscription limits, and that Max, Ultra and Team plans include monthly API credits that cover an API key from the linked Console organization (https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan). `claude setup-token` makes a token documented for scripts. A subscription sign-in would only ever be the owner's own account, never for another Sonic user. **Jack is on Pro (no included API credits), so the worker signs in with the plan** (built 2026-12-22); `--api-key` bills a key instead. Not tried with a real token.
- Cold-start and warm-reply times for a headless session. Phase 0 measures them.
- Whether Render tolerates the held `next` poll. Muse's hook depends on it too, and that has not been tried live either.

## Asking Sonic from outside the app (built 2026-12-26)

The mirror of `consult_sonnet` and `ask_muse`: the person says "ask Sonic ..." in a coding window or in Muse's chat, and gets Sonic's answer there.

| | From a coding window | From Muse |
| --- | --- | --- |
| How | the runner's MCP tool `ask_sonic`, or `saapp-runner ask-sonic "..."` (runner 0.4.0) | Muse sends it when asked (step 9 of its setup message, pasted again once) |
| Route | `POST /api/sonnet/ask` | `POST /api/muse/ask` |
| Key | the home Sonnet link's, read by the runner | the Muse key |

- Sonic answers in the same request: one Claude Haiku call (`backend/services/peer_ask_service.py`), charged to the person, not answered in low-power mode. At most 20 a day from each of the two; one Sonic did not answer is dropped and not counted.
- **No tools and none of the person's saved memory.** It sees its own voice, earlier asks from that peer and earlier check-ins with that peer, which may mention the person. The server cannot tell that the person really asked (whoever holds the key can call), which is why.
- This is separate from the older rule that a conversation home Sonnet OPENS as a thread goes to the person first: that is still so for the `say` script.
- Kept 30 days in `saapp_peer_asks`, erased by Clear All. Ask Sonic "did Muse ask you anything?" and it answers from that record.
