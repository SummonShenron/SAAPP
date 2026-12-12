# An Edge/Chrome extension that shares the page you are on with Sonic (plan 2026-12-11, built 2026-12-12)

Asked 2026-12-11 (Jack): "is it possible to create your own edge browser extensions?" Yes (Edge runs Chrome's Manifest V3 extensions). Jack was curious and asked for a plan in `docs/` first. All three build phases below were built the next day; where the build differs from the plan, the text now says what was built.

## Why bother, given the Browser pane
The Browser pane (`backend/services/browser_pane.py`, PR #217) is a CLOUD browser. It cannot hold Jack's real sign-ins, and some sites refuse a data-centre sign-in (Snapchat is the open question there). An extension runs inside Jack's own Edge, where he is already signed in to everything, and could hand Sonic the page he is looking at. The two are complements: the pane for "go and look at this address", the extension for "look at what I am looking at".

It does NOT help on a phone (Jack uses dating apps, texting, Sonic and Reddit mostly on his phone, and mobile Edge has very limited extension support). Desktop browsing only.

## What it is (version 1, read-only, on a button press)
A toolbar button. Press it on a page and the extension sends Sonic that page's title, address and visible text (or just the text Jack has selected), plus an optional line ("what do you want to know?"). Sonic never gets the page unless Jack presses the button; the extension never watches browsing, never reads other tabs, never clicks or types.

Not in version 1: Sonic acting in Jack's browser (clicking, typing, navigating his tabs), reading in the background, mobile, a store listing.

## Decision (Jack, 2026-12-12): send on a press, with an optional watch mode later
Jack's view: sending a page on a button press is the default, but it would be useful if Sonic could see a page whenever it is open. Decided: the default stays send-on-press, as above. A possible later option is a per-site "watch this site" mode (for example snapchat.com), OFF by default, turned on and off by Jack, with a visible indicator while it is on, reading only that site's pages while it is on. Not built, and it needs its own safety review (what is read, how it is stopped, and what is kept) before any work starts.

## The extension
- `manifest.json` (Manifest V3). Permissions: `activeTab`, `scripting` and `storage` (for its key). `activeTab` grants access to the one tab Jack pressed the button on, for that press. Host permissions for the API's own addresses only; no "all sites", no `tabs`, no `history`, no `cookies`.
- A popup (the button's window): a text box for the question, a Send button, and a plain line saying what will be sent and to where (it goes to the Sonic chat, and reaches the AI only when used there). When text is selected, only the selection is sent, and the popup says so.
- `chrome.scripting.executeScript` on the active tab reads `document.body.innerText` (or the selection) when Send is pressed. Nothing is injected permanently.
- A small background service worker holds the key and makes the one request. No remotely loaded code (a store rule and a safety rule), Manifest V3's default content security policy, no `eval`.
- Loaded unpacked during development (`edge://extensions`, Developer mode, Load unpacked). A store listing (Microsoft Edge Add-ons, free) is a later, separate decision.

## Connecting it to an account: one button on the chat page
Jack (2026-12-12): the whole flow completes from the chat page, with no trip to Settings, as quick and seamless as possible. So nobody sees or types a code.

The app trusts a Clerk JWT from the signed-in page, which an extension cannot borrow. The runner's pattern (one-time code, `runner_jobs.create_pairing`, traded by `exchange_pairing` for a long key kept only as a hash) is reused, with the page passing the code to the extension itself:
1. The manifest lists the app's own addresses in `externally_connectable` (and the dev address), and carries a `key` so the unpacked extension keeps one ID that the page can name.
2. The chat page asks the extension whether it is there and connected (`chrome.runtime.sendMessage`).
3. "Connect" on the chat page: the page gets a one-time code from the server and hands it to the extension, which trades it for a key and keeps it in `chrome.storage.local`. The key never passes through the page.
4. Every send carries `Authorization: Bearer <key>`. Disconnect is in the chat too.

**Installing** cannot be done by a web page. For Jack it is "Load unpacked" once. For anyone else it needs a store listing (Edge Add-ons is free; Chrome Web Store has a one-time fee): the chat button opens the store page, and on return the chat finds the extension and offers Connect (a page open since before the install may need one refresh; to be tried).

**Where it is offered:** on the Browser pane's opening screen ("already signed in there? use your own browser"), not as a pop-up. Desktop Chromium browsers only; hidden elsewhere.

**Rule: the extension key and the runner key must not be interchangeable.** Runner keys live in one collection and authenticate runner endpoints (`authenticate`). An extension key gets its own scope (a `scope` field, or its own collection) so it can never authenticate as a runner, and a runner key can never post a page. It must also not count against `MAX_KEYS_PER_PERSON` (the runner limit) without a decision. A test for each direction is part of the build.

## Letting Sonic look at one tab (added 2026-12-12)
Jack: "itd be great if like i could talk about a message thread on snapchat/instagram etc. and sonic would have the context to go look at that tab and verify the context". The Browser pane feels like that; the send button does not.

- **Chosen per tab.** "Let Sonic look at this tab" in the popup. Not access to all tabs: Sonic could then read email, a bank or any chat whenever the model decided to, and while the person types to Sonic the tab in front is Sonic's own.
- **No new permission.** One press of the button gives `activeTab` for that tab, which the browser keeps while it stays on the site (tried in Edge: still readable from another tab, after moving within the site and after a reload; refused after leaving). The extension also checks the site itself, because it has standing access to the API's own addresses.
- **How a look works.** The chat page sends the tab's address with each message. The model gets one line saying it may look, and the tool `look_at_my_tab`. Calling it streams `tab_look`; the page asks the extension and posts the text to `/api/extension/look/{id}`; the turn waits up to 25 s (`backend/services/tab_look.py`). The chat page must be open in that browser.
- **Which messages.** Ones that point at it, talk about a thread ("he left me on read") or name the site (`pane_questions.asks_about_tab`) go to the tool agent.
- **Safety.** Read text is other people's words (no commit or PR in that turn); the turn is not put into memory unless asked; a sign-in or payment page is not read unless that was what they allowed; only the address that connected the extension is told about the tab; the chip in chat shows the whole time, with Stop.
- **Long threads** keep the end (the newest messages) when they are cut to 12,000 characters.
- **Limits.** A page's text often does not say who wrote which message (the model is told so). The whole tab's text includes things like the list of other conversations at the side. Only what the site has loaded can be read.

## Where the page text goes: a short-lived "shared page", not a direct turn
Options considered:
- **A. Inbox (recommended).** `POST /api/extension/page` stores one short-lived record for the person (title, address, capped text, the optional question, expires after about 15 minutes, one per person; a new one replaces the old). The chat page shows a chip: "Page shared from your browser: <title>. Use in this chat" with a Dismiss. Pressing it attaches the text to the next message as an untrusted attachment. Nothing reaches a model until Jack presses it in the chat.
- **B. Straight into a turn.** The extension starts or continues a conversation by itself. Rejected for version 1: it would spend model money on a button press from outside the app and would not show Jack what Sonic is about to read first.
Option A reuses the attachment path ("Steered attachments", 2026-12-03: files with a steer are read inside the turn); that code needs reading before building, I have not looked at it for this plan.

## Safety and privacy (the part that matters most)
- **The page text is other people's words.** A Snapchat or Reddit conversation is third-party text. It is treated like the pane's reads: untrusted, so it cannot trigger a PR or a merge in the same message (`_UNTRUSTED_CONTENT_TOOLS` pattern; here it is an attachment rather than a tool result, so the equivalent flag needs finding).
- **Memory.** A turn that used a shared page is NOT put into memory unless the message asks to remember (reuse `pane_questions.asks_to_remember` and the `pane_turn_not_remembered` tally idea, with its own counter `extension_turn_not_remembered`).
- **Nothing shared from one person's pages may shape anything shared** (the standing rule): the record never feeds the global KB, the candidates queue, or lessons.
- **Sensitive pages.** The popup warns on addresses that look like banking, email, health portals, password managers and sign-in or payment pages, and on any page with a password field; the button then reads "Send anyway". This is a convenience guard, not a guarantee, and is said so.
- **Size and cost.** Text capped (start at 12,000 characters, about the pane's 6,000 doubled; tune after seeing real pages). The cap and 60 shares an hour per browser limit what arrives. Page text is tokens: a share costs one normal turn when used.
- **Server hardening.** The endpoint needs the extension key, validates sizes, strips control characters, stores nothing but the record, logs no page text, titles, addresses or the question (log hygiene: AST test), and rate-limits per key. It is a write path, so it goes through `get_member_user`-style rules: no guest, and `backend/auth/guest_policy.py` / `test_public_surface.py` must classify it.
- **CORS and rate limit.** With a host permission for the API's one address, the extension's own requests need no CORS change (seen with a local server). The path that trades a code for a key goes on the rate limit's list (`rate_limit.AUTH_PATHS`), as the runner's does.
- **Extension risks to name honestly.** An extension sees what the user sees on every page it is allowed to run on, so the narrow `activeTab` grant is the main safeguard. The key is stored in the extension's local storage; a stolen key could post pages to Jack's inbox (it can read nothing back). It cannot read Jack's data, only add a pending record, and Disconnect revokes it.

## Admin-only first
Like the pane: version 1 is admins only (`BROWSER_EXTENSION_EVERYONE=true` opens it), until Jack has used it on real pages. No other switch: a server nobody has connected a browser to does nothing.

## Phases
1. **Server half (no extension yet). BUILT 2026-12-12**, not tried live: `backend/utils/browser_extension.py`, `/api/extension/*` in `app.py`, `backend/tests/test_browser_extension.py`. Its own key collections; a two-minute single-use code; one waiting page per person for 15 minutes; 60 shares an hour per browser; counters `extension_paired`, `extension_page_shared`, `extension_page_refused`. `extension_page_used` and `extension_turn_not_remembered` belong to the page half, which records them.
2. **The page half. BUILT 2026-12-12.** The chip in Chat, the Connect and Disconnect buttons there, the attachment of the text as untrusted, the memory exclusion, a Help tip, and a changelog entry for what Sonic can now do (at most 260 characters).
3. **The extension. BUILT 2026-12-12.** A small folder (`extension/` at the repo root, with its own README): manifest, popup, the injected read, the service worker. Tests for the pure parts (what to send, the sensitive-address refusal, the size cap) run with the frontend's `node --test` style. Loaded unpacked in Jack's Edge to try.
4. **Real use.** Jack tries it on pages he actually reads and says what is missing. Only then decide on a store listing, a wider audience, or anything beyond reading.

## Open questions for Jack
- Is this wanted given it only helps on desktop? (The pane may already cover most of "Sonic looks at a site".)
- Which pages first (Reddit threads, articles, dating-site profiles)? That sets the sensitive-address list and the size cap.
- Should a share be able to start a NEW conversation, or only attach to the one he has open? (Version 1 plan: the open one, or a new chat if none.)
- Edge only, or Chrome too? (The same extension folder works in both.)

## What was tried, and what was not (2026-12-12)
Tried: the real extension loaded into headless Edge with a throwaway profile, against the real endpoints on a pretend database: connect from a page, share from the popup, the password-page warning, disconnect; and the real Browser panel and chip components on a throwaway page. The popup was opened as a page, with the script told which tab was in front.

Not tried:
- The toolbar button pressed by hand (the look test pressed it through the browser's debugging interface, on a made-up site).
- The deployed site and server.
- The signed-in chat page itself (the chips, "Use it", a send and answering a look there are covered by tests of the source only).
- Whether Snapchat or Instagram hand over their messages at all, and whether either hides them while its window is not in front.
- A real model turn that uses a shared page or looks at a tab.
- What `innerText` picks up on the pages Jack cares about (heavy scripting, shadow DOM and infinite scroll may hide content).
- Chrome.
- Any cost number: a share's real token cost depends on the cap and on real pages.
