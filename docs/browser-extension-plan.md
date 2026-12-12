# An Edge/Chrome extension that shares the page you are on with Sonic (plan, 2026-12-11, nothing built)

Asked 2026-12-11 (Jack): "is it possible to create your own edge browser extensions?" Yes (Edge runs Chrome's Manifest V3 extensions). Jack was curious and asked for a plan in `docs/` first, so this is a plan only: no code, no decisions taken beyond "write it up". Nothing here has been tried.

## Why bother, given the Browser pane
The Browser pane (`backend/services/browser_pane.py`, PR #217) is a CLOUD browser. It cannot hold Jack's real sign-ins, and some sites refuse a data-centre sign-in (Snapchat is the open question there). An extension runs inside Jack's own Edge, where he is already signed in to everything, and could hand Sonic the page he is looking at. The two are complements: the pane for "go and look at this address", the extension for "look at what I am looking at".

It does NOT help on a phone (Jack uses dating apps, texting, Sonic and Reddit mostly on his phone, and mobile Edge has very limited extension support). Desktop browsing only.

## What it is (version 1, read-only, on a button press)
A toolbar button. Press it on a page and the extension sends Sonic that page's title, address and visible text (or just the text Jack has selected), plus an optional line ("what do you want to know?"). Sonic never gets the page unless Jack presses the button; the extension never watches browsing, never reads other tabs, never clicks or types.

Not in version 1: Sonic acting in Jack's browser (clicking, typing, navigating his tabs), reading in the background, mobile, a store listing.

## The extension
- `manifest.json` (Manifest V3). Permissions: `activeTab` and `scripting` only. `activeTab` grants access to the one tab Jack pressed the button on, for that press. No "all sites" host permission, no `tabs`, no `history`, no `cookies`.
- A popup (the button's window): a text box for the question, a Send button, and a plain line saying what will be sent and to where ("the text of this page goes to SAAPP and the AI provider"). A "send selection only" choice when text is selected.
- `chrome.scripting.executeScript` on the active tab reads `document.body.innerText` (or the selection) when Send is pressed. Nothing is injected permanently.
- A small background service worker holds the key and makes the one request. No remotely loaded code (a store rule and a safety rule), a strict content security policy, no `eval`.
- Loaded unpacked during development (`edge://extensions`, Developer mode, Load unpacked). A store listing (Microsoft Edge Add-ons, free) is a later, separate decision.

## Connecting it to Jack's account: a pairing code, like the runner
The app trusts a Clerk JWT from the signed-in page. An extension cannot borrow that session. The runner already solved the same problem: a one-time code made in Settings (`runner_jobs.create_pairing`, 10 minutes, shown once) is traded for a long key (`exchange_pairing`), kept only as a hash, revocable (`revoke_key`). The extension reuses the pattern:
1. Jack makes a code in Settings ("Connect the browser extension").
2. He pastes it into the extension once; it trades it for a key and stores it in `chrome.storage.local`.
3. Every send carries `Authorization: Bearer <key>`. Settings lists the connected extension and can revoke it.

**Rule: the extension key and the runner key must not be interchangeable.** Runner keys live in one collection and authenticate runner endpoints (`authenticate`). An extension key gets its own scope (a `scope` field, or its own collection) so it can never authenticate as a runner, and a runner key can never post a page. It must also not count against `MAX_KEYS_PER_PERSON` (the runner limit) without a decision. A test for each direction is part of the build.

## Where the page text goes: a short-lived "shared page", not a direct turn
Options considered:
- **A. Inbox (recommended).** `POST /api/extension/page` stores one short-lived record for the person (title, address, capped text, the optional question, expires after about 15 minutes, one per person; a new one replaces the old). The chat page shows a chip: "Page shared from your browser: <title>. Use in this chat" with a Dismiss. Pressing it attaches the text to the next message as an untrusted attachment. Nothing reaches a model until Jack presses it in the chat.
- **B. Straight into a turn.** The extension starts or continues a conversation by itself. Rejected for version 1: it would spend model money on a button press from outside the app and would not show Jack what Sonic is about to read first.
Option A reuses the attachment path ("Steered attachments", 2026-12-03: files with a steer are read inside the turn); that code needs reading before building, I have not looked at it for this plan.

## Safety and privacy (the part that matters most)
- **The page text is other people's words.** A Snapchat or Reddit conversation is third-party text. It is treated like the pane's reads: untrusted, so it cannot trigger a PR or a merge in the same message (`_UNTRUSTED_CONTENT_TOOLS` pattern; here it is an attachment rather than a tool result, so the equivalent flag needs finding).
- **Memory.** A turn that used a shared page is NOT put into memory unless the message asks to remember (reuse `pane_questions.asks_to_remember` and the `pane_turn_not_remembered` tally idea, with its own counter `extension_turn_not_remembered`).
- **Nothing shared from one person's pages may shape anything shared** (the standing rule): the record never feeds the global KB, the candidates queue, or lessons.
- **Sensitive pages.** The popup warns (and the extension refuses by default) on addresses that look like banking, email, health portals and password managers, and any page with a password field. Jack can override per press. This is a convenience guard, not a guarantee, and is said so.
- **Size and cost.** Text capped (start at 12,000 characters, about the pane's 6,000 doubled; tune after seeing real pages). The cap and a per-day count of shares limit spend. Page text is tokens: a share costs one normal turn when used.
- **Server hardening.** The endpoint needs the extension key, validates sizes, strips control characters, stores nothing but the record, logs no page text, titles, addresses or the question (log hygiene: AST test), and rate-limits per key. It is a write path, so it goes through `get_member_user`-style rules: no guest, and `backend/auth/guest_policy.py` / `test_public_surface.py` must classify it.
- **CORS.** The app only allows its Vercel origins today (`app.py` `CORSMiddleware`). An extension's origin (`chrome-extension://<id>` / `extension://`) would be allowed for this one route only, not app-wide.
- **Extension risks to name honestly.** An extension sees what the user sees on every page it is allowed to run on, so the narrow `activeTab` grant is the main safeguard. The key is stored in the extension's local storage; a stolen key could post pages to Jack's inbox (it can read nothing back). It cannot read Jack's data, only add a pending record, and Settings can revoke it.

## Admin-only first
Like the pane: version 1 is admins only (`EXTENSION_EVERYONE=true` opens it), until Jack has used it on real pages. Off entirely unless the setting is on, so deploying does nothing by itself.

## Phases
1. **Server half (no extension yet).** Pairing for a new `extension` scope; the key store and revoke; `POST /api/extension/page`; the shared-page record with expiry; `GET` and dismiss for the page's chip; counters (`extension_paired`, `extension_page_shared`, `extension_page_used`, `extension_page_refused`, `extension_turn_not_remembered`), each recorded and tested; tests that an extension key cannot act as a runner and a runner key cannot post a page; no-log test.
2. **The page half.** The chip in Chat, the Settings card to pair and revoke, the attachment of the text as untrusted, the memory exclusion, a Help tip, and a changelog entry for what Sonic can now do (at most 260 characters).
3. **The extension.** A small folder (suggest `extension/` at the repo root, with its own README): manifest, popup, the injected read, the service worker. Tests for the pure parts (what to send, the sensitive-address refusal, the size cap) run with the frontend's `node --test` style. Loaded unpacked in Jack's Edge to try.
4. **Real use.** Jack tries it on pages he actually reads and says what is missing. Only then decide on a store listing, a wider audience, or anything beyond reading.

## Open questions for Jack
- Is this wanted given it only helps on desktop? (The pane may already cover most of "Sonic looks at a site".)
- Which pages first (Reddit threads, articles, dating-site profiles)? That sets the sensitive-address list and the size cap.
- Should a share be able to start a NEW conversation, or only attach to the one he has open? (Version 1 plan: the open one, or a new chat if none.)
- Edge only, or Chrome too? (The same extension folder works in both.)

## What I have not checked
- That Edge's `activeTab` + `scripting` behaves as described on the pages Jack cares about (Snapchat, Reddit and dating sites use heavy scripting, shadow DOM and infinite scroll, so `innerText` may miss content).
- How the attachment path would take a "shared page" (not read for this plan).
- Whether the extension origin works with the app's CORS setup as simply as described.
- Any cost number: a share's real token cost depends on the cap and on real pages.
