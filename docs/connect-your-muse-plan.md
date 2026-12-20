# Connect your Muse: plan

Written 2026-12-20. Nothing here is built. It follows on from `sonic-muse-listener-architecture.md` and replaces that document's listener (option B).

## Goal

Any signed-in Sonic user who also has Muse can connect the two. Sonic can then ask that person's Muse to look something up on their Meta accounts and use the answer in its reply. It must work with ordinary personal Instagram accounts. It is optional: without Muse, nothing changes.

Version 1 is read only. Sonic never asks Muse to post, message, buy or change anything.

## The idea

Nothing can call Muse, so Muse calls Sonic. This is how the local runner already works: it never accepts calls, it asks the server for work and posts the result back.

1. Sonic saves a request for that person.
2. A small script in their Muse asks Sonic "anything for me?". Sonic holds the question open for up to 25 seconds and answers as soon as there is something.
3. When there is, the script wakes Muse. Muse looks it up and posts the result.

Only ordinary HTTPS calls are needed. There is no MCP server, Tailscale, public address on Muse's side or doorbell secret.

## Step 0: test this first

These decide whether the design works. We have only Muse's own word for hooks, and Meta says a separate "Sentinel" approves what Muse sends to the internet. Use a throwaway endpoint that returns made-up work and holds no real data.

| Question | If the answer is no |
|---|---|
| Can a hook call a Sonic address again and again without asking the person each time? | Stop: nothing can run unattended. Fall back to the manual version below. |
| Can a hook hold a request open for 25 seconds? | Use short checks every 60 seconds. |
| Can the woken agent post a result without an approval each time? | Same as the first row. |
| Will Muse store a key safely and let the script use it? | Find its supported way to keep a secret before going on. |
| Will Muse set all this up from one pasted message? | Write step-by-step instructions instead. |
| Does it still run the next day, and after the VM is replaced? | Show "not connected" clearly and make reconnecting one paste. |

Also measure, over at least ten tries: request saved to picked up, picked up to result, and how much of the Muse usage meter each lookup takes.

**Manual fallback:** Sonic writes the request as a message to copy into Muse, and the person pastes the answer back. It needs no connection at all.

## What the person does

1. Settings, "Connect your Muse", press Connect.
2. Sonic shows a message to copy. It holds the address, a single-use code and the setup instructions.
3. They paste it into Muse. Muse trades the code for a key and sets up its script.
4. The Sonic page changes to "Connected".

The code passes through the Muse chat, so it must be single use and short lived. Ten minutes matches the runner; the extension's two minutes is too short for copying and pasting. The key itself never appears in either chat unless Muse prints it, so the instructions tell Muse not to.

The page also shows when Muse last checked in and what it was asked, and has a Disconnect button.

## Server

New `backend/utils/muse_link.py`, modelled on `browser_extension.py` (code, key, revoke) and `runner_jobs.py` (requests and their states). It gets its own collections, so a Muse key can never act as a runner or extension key.

| Endpoint | Who calls it | What it does |
|---|---|---|
| `POST /api/muse/pairing` | signed-in member | makes the single-use code |
| `POST /api/muse/pair` | Muse, with the code | returns the key, once |
| `GET /api/muse/next?wait=25` | Muse, with the key | returns a waiting request's id, or nothing |
| `POST /api/muse/requests/{id}/claim` | Muse | takes it under a lease and returns the details |
| `POST /api/muse/requests/{id}/result` | Muse | stores the result, or why it failed |
| `GET /api/muse`, `POST /api/muse/disconnect` | signed-in member | status, and revoke |

`next` does not claim. The script only learns that work exists; the agent claims it once awake, so a failed wake loses nothing.

States: `waiting`, `claimed`, `done`, `failed`, `expired`, `cancelled`. A claim whose lease runs out goes back to `waiting`, once. An unclaimed request expires after an hour. A repeated or late result changes nothing.

**Server load.** The runner's version of this call reads the database every second for each connection, which is fine for a few runners but not for every user. Here, check the database once when the call arrives, then wait on an in-memory signal that is set when a request is saved. This relies on there being one server process, as the approval cards already do. Set a limit on open connections, and answer "try again in 60 seconds" above it. Measure memory with 100 held connections before opening it to everyone: the server has 512 MB.

## What Sonic may ask

One tool, `ask_muse(kind, target)`, offered only when the person's Muse has checked in recently.

| Kind | Target |
|---|---|
| `my_latest_posts` | how many, up to 5 |
| `describe_post` | an Instagram post or Reel address |

Start with these two. Facebook, Threads and account search can follow. Direct messages are a separate decision, because they hold other people's private words.

Muse can send email and make purchases, so a request is never a free-text instruction. Sonic picks a kind from the list, the target is checked by code, and the wording Muse reads is fixed text written by us. Nothing from Sonic's memory or the conversation goes into a request.

## How Sonic gets the answer

Muse posts a fixed shape:

```json
{
  "status": "found",
  "items": [{
    "url": "...", "posted_at": "...", "author": "...", "caption": "...",
    "counts": {"likes": 0, "comments": 0},
    "seen": "what is visible or audible",
    "inferred": "what Muse is guessing",
    "not_checked": "what it could not see"
  }]
}
```

`status` is `found`, `not_found`, `no_access`, `rate_limited` or `failed`. Every field is capped and cleaned on arrival, and unknown fields are dropped.

**Quick answer.** The turn waits at no model cost, showing "Waiting for your Muse", as it does for a runner job (`wait_for_result`). Start with a 90-second limit and set the real one from Step 0. The result comes back as the tool's result, so Sonic answers in the same reply.

**Slow answer.** Sonic says Muse has not answered yet, and the request stays open. When the result arrives it is saved and a notice appears, like a GitHub notice. Pressing "Ask Sonic" attaches the saved result to a new message. Sonic does not start a reply by itself.

**Stop** cancels a request nobody has claimed. If Muse has already claimed it, the result is discarded.

## Safety rules

- **Captions and comments are other people's words.** Add `ask_muse` to `UNTRUSTED_CONTENT_TOOLS`. A saved result used in a later message must also mark that turn untrusted, the way `shared_page` does. Without this, a caption could lead to a commit or an email.
- **Not remembered unless asked.** Follow the rule already used for shared pages and the person's own tab.
- **Say who looked.** "Muse found...", never "I looked". Keep what Muse saw apart from what it guessed.
- **A key reaches only its owner's requests**, can only claim and answer, is stored as a hash, and can be revoked.
- **No content in logs**: no addresses, captions, names or results.
- **Deletion.** Results are deleted after 7 days, and "Clear all" removes them (`memory_erase.py`).
- **Limits.** A daily cap per person, and one open request at a time, so a loop cannot use up someone's Muse allowance.
- **Not for the guest account.**

## Build order

1. Step 0, on one Muse account. Decide from the results.
2. Pairing, the queue and the endpoints, tested with a fake Muse.
3. The `ask_muse` tool with the quick answer, behind an admin switch.
4. Slow answers and the notice.
5. The Settings card and the paste-in message. Try it with a second person who has never seen it.
6. The load check, then open it to everyone.

When adding the tool, follow the `add-a-sonic-tool` skill. These places are easy to miss: the pairing path in `rate_limit.py` and `guest_policy.py`, the new key check in `test_public_surface.py`, counters, and the changelog.

## Tests that must pass

- One person's key cannot see, claim or answer another person's request.
- A code works once and not after it expires; a revoked key stops at once.
- A lease that runs out returns the request once, and a second result changes nothing.
- A caption containing instructions, read now or in a later message, leaves the commit, merge and email gates closed.
- A request never contains text from the conversation or memory.
- With Muse not answering, the turn ends on time and says so.
- Held connections make no repeated database reads.

## Open questions

- Does Meta allow another assistant to use Muse this way for many users? Check Muse's terms before opening it to everyone.
- Could Muse add Sonic as a connector of its own? If so, Sonic could offer a real MCP server later, over the same queue. It is not needed for version 1.
