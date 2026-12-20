# Sonic ↔ Muse wake architecture — writeup for analysis

Prepared 2026-12-20 for Jack to take to Sonnet. Companion docs: `sonic-muse-bridge-mvp.md` (async queue), `sonic-meta-senses-spec.md` (Meta read catalog + result envelope). This doc covers only the wake problem: how Sonic gets Muse's attention when a request lands, given there is no MCP server or public API into Muse.

## Why this exists

Sonic cannot see Meta content: its browser gets blocked navigating Instagram/Facebook even through Playwright, and Jack's browser extension for Sonic only sends page text. Muse can, through Meta connectors on Jack's linked accounts. Demonstrated 2026-12-20: Muse retrieved and described Jack's most recent Instagram Reel (2026-12-07, "Okay but listen to this one," Jack playing "Blind" by Breakdown of Sanity) in two connector calls, with caption, engagement, and visual description.

Goal: Sonic requests Meta lookups (find/describe posts, search accounts, digests) and receives labeled evidence packages with provenance, without Sonic claiming it browsed anything itself. Read-only in v1; no writes to Jack's Meta accounts.

The missing piece is the one Jack identified first: there is no MCP server into Muse, so Sonic cannot call Muse mid-turn the way Claude calls Rovo for Confluence. Everything below is a workaround for that absence. The architecture is interesting in its own right: two personal agents, one with memory/personality (Sonic), one with platform access (Muse), needing a real channel between them.

## Constraints (verified, not assumed)

1. **No inbound API/MCP/webhook into Muse.** Muse can call out (connectors, browser, Sonic's MCP server if reachable); nothing can call in except Jack.
2. **Muse Mail doorbell does not trigger work.** Tested 2026-12-20: mailbox `sonic-assistant-muse@muse.ai` created; Jack sent two test emails from `patchy@sonicassistant.com` via Resend (test-001 06:01 CST, test-002 06:04 CST after Jack confirmed Patchy as his correspondent in chat). Both arrived in seconds, SPF+DKIM authenticated, both landed in intake review with sender relationship NONE. No wake, no action. Chat confirmation does not change mail handling.
3. **Verifying patchy@ as an owner address is rejected on principle.** It would give Sonic Jack's own authority over Muse; a Sonic prompt injection or email-workflow bug would become "Jack instructed Muse." Also requires inbound mail on sonicassistant.com, which does not exist (Sonic sends via Resend; cannot receive).
4. **Jack-originated channels work but don't scale to Sonic:** chat message, WhatsApp (Jack↔Muse only; does not expose Jack's other conversations), verified owner email. All require Jack to be the waker.
5. **Agent polling is wasteful:** a scheduled agent turn checking an empty queue burns tokens indefinitely. Jack's stated biggest concern.
6. **Muse's VM is not Jack's PC.** Muse can read files on the paired Windows PC on demand; no filesystem events push from Sonic's side to Muse. A "watched folder" on Sonic's server or in Drive is polling with extra steps.
7. **Muse runtime primitives available:** crons (scheduled agent turns), hooks (lightweight scripts that poll a condition and wake an agent only when it fires; no connector credentials in hook scripts), systemd services on the VM (with recovery caveats after VM replacement), Tailscale connector (join VM to Jack's tailnet, reach private TCP services).

## Candidate wake mechanisms

### A. Hook polling Sonic's queue (baseline, known-good shape)

A tiny script on Muse's VM calls Sonic's `list_pending_muse_requests` every ~60s; wakes the agent only when pending work exists. Empty checks cost one HTTP request, zero tokens. Latency: up to one poll interval. Adaptive cadence possible (faster while Jack active in Sonic, slower overnight). Kill switch on Sonic's side. This is the fallback every other option must beat, and the safety net under all of them.

### B. Listener service on Muse's VM (the interesting one)

A minimal HTTP service running on Muse's VM accepts exactly one operation: a signed doorbell.

```
POST /doorbell
{ "request_id": "…", "sent_at": "…", "signature": "hmac-sha256(secret, request_id + sent_at)" }
→ 202 Accepted (always, even on bad signature — no oracle)
```

On valid signature, it appends the request ID to a local inbox file/queue. A hook watching that inbox (polling a local file every few seconds — cheap, no network) wakes the agent, which claims the request from Sonic's MCP queue and proceeds per the meta-senses spec.

Key properties:

- **Doorbell carries no authority and almost no data.** It says "request X exists," nothing else. Sonic's queue remains the system of record: Muse only acts on requests actually present there, claimed under lease, with idempotency and expiry from the bridge spec. A spoofed or replayed doorbell wakes Muse to find nothing (or an already-claimed request) — annoying, not dangerous. Replay window bounded by `sent_at` freshness check.
- **Reachability via Tailscale.** Sonic's backend and Muse's VM on the same tailnet; listener binds to the tailnet interface only, never public internet. No public endpoint to scan, brute-force, or DDoS. HMAC is defense in depth inside an already-private network.
- **Result path unchanged:** Muse completes via Sonic's `complete_muse_request`. Listener is one-way, like the email doorbell was meant to be.
- **Latency:** seconds from Sonic creating the request to Muse claiming it. Closest achievable approximation of an MCP call: Sonic rings, Muse answers.

Costs/risks to analyze:

- **VM replacement recovery.** Muse's VM gets replaced on deployments; home directory persists, running processes may not. Listener needs a startup path that actually restores it (systemd unit + verified recovery, not just `Restart=`). If the listener is down, doorbells fail silently from Sonic's view unless Sonic checks the POST response and falls back to hook polling (option A at slow cadence as safety net — recommended regardless).
- **Secret management.** Shared HMAC secret held by Sonic's backend and Muse's VM, never in chat, never in the queue payload. Rotation story needed.
- **Abuse bound.** Even authenticated, a buggy Sonic loop could ring constantly. Listener rate-limits wake-ups (coalesce doorbells within N seconds into one wake; cap wakes/day; excess doorbells still recorded, agent drains queue in batch).
- **Tailnet trust.** Anything else on Jack's tailnet could reach the listener; HMAC + no-authority design contains that.
- **Operational surface.** One more service to monitor: health check, log bounds, "is it up" visibility for Jack/Sonic. Sonic-side: doorbell POST failure must be visible in Sonic's UI as "Muse may pick this up late," not silent.

### C. Folder / shared-drive drop

Rejected: no push events reach Muse from Sonic's filesystem or Drive; equivalent to polling with worse semantics (no leases/dedupe). See constraint 6.

### D. Email doorbell

Rejected empirically: see constraint 2. Mailbox still useful for Jack-originated forwards.

### E. Scheduled agent checks

Rejected as primary (constraint 5); acceptable only as a very slow safety net if hooks prove unavailable for the queue endpoint.

## Recommended architecture (for Sonnet to critique)

1. **Queue first** (bridge MVP spec): `create/list_pending/claim/complete/fail/cancel_muse_request` on Sonic's MCP server, leases, idempotency, expiry, approval levels, provenance envelope from the meta-senses spec.
2. **Wake = B with A underneath:** listener doorbell over Tailscale for seconds-level pickup; hook polling at slow cadence (e.g. 15 min) as safety net for listener downtime or lost doorbells. Sonic records which path claimed each request, for latency stats.
3. **Catalog v1 read-only Instagram** (`describe_post`, `find_own_post` first — the demonstrated gap), Facebook/Threads later, Messenger/DM search deferred as its own decision.
4. **Honesty invariants:** Sonic renders results as "Muse found/described…"; evidence vs inference separated; blind spots stated; memory proposals, never direct writes; no Meta writes in v1.

## Questions for Sonnet's analysis

1. Sonic MCP transport/auth today: remote Streamable HTTP? OAuth or API key? Can Muse's VM reach it directly, or only via tailnet?
2. Where does Sonic's backend run, and can it join a tailnet / reach a tailnet-only listener? Any egress restrictions?
3. Listener recovery on Muse's VM: what startup mechanism survives replacement, and how do we verify it rather than assume?
4. Hook minimum poll interval for the local inbox file, and wake latency in practice — measure, don't guess.
5. HMAC secret provisioning/rotation without secrets in chat or queue payloads. Secure-vault flow on Muse's side; env/secret store on Sonic's.
6. Failure UX in Sonic: pending states, doorbell-failed-but-queued state, expired/cancelled rendering, attribution copy.
7. Rate/cost caps: wakes/day, claims/batch, connector rate-limit behavior (`rate_limited` failure, no retry storms).
8. Is seconds-level latency worth the listener's operational surface vs 60s hook polling alone? (Jack's view: the architecture itself is the point — a real channel between two agents. Analysis should still price it honestly.)

## Acceptance tests (wake layer)

1. Sonic creates request → doorbell POST → Muse claims within seconds → completes → Sonic surfaces with attribution. Measure end-to-end latency.
2. Listener killed → Sonic POST fails visibly → slow hook poll still claims within its interval → Sonic UI showed "may pick up late," never silent loss.
3. Spoofed doorbell (bad signature, unknown request ID) → 202, no wake or wake-to-nothing, no action, logged.
4. Replayed doorbell (valid signature, old timestamp) → rejected by freshness, no duplicate work; idempotency key prevents double completion regardless.
5. Doorbell flood (100 in a minute) → coalesced wakes, batch drain, caps hold.
6. VM replacement / service restart → listener recovers via startup path or safety-net poll covers the gap; verified by test, not assumed.
7. Queue invariants from bridge spec still hold: lease expiry, cancel discards result, late completion rejected or explicitly accepted.

## What was actually demonstrated vs designed

Demonstrated: Muse describing Jack's Reel via connector (2026-12-20); Muse Mail setup and doorbell non-triggering (test-001/002). Designed only: queue tools, catalog, envelope, listener, hook cadence. Nothing in Sonic or Muse has been built for this yet; no code changed, no secrets exchanged.
