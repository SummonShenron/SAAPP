# Letters to later: design

Written 2026-12-09. Idea 3 of `SAAPP_autonomous_activity_ideas.md`.

**Status (2026-12-09, later the same day): phases 1 and 2 built, uncommitted, not tried live.** Jack approved all three decisions (show the text before sealing; letters only for people with openings on; person-asked first),
and asked for Sonic-proposed letters in the same pass. Differences from the design below, so it is not read as more than it is:

- A Sonic-proposed letter is approved on the **Memory page** (Letters), not on a chat card: the proposal is made after the reply, off the response path, where a card cannot wait for a press. A short "noted" line under the reply (if the
  lite call finishes within 3 seconds) points to it. Its day counts from the approval, while the text still says when it was written.
- **A letter does not suppress an open loop** about the same thing. Both can exist; the letter is picked first when both are due.
- A letter text is also refused when it makes a forward-looking claim about the gap ("I will be waiting", "I'll be thinking about you"), which the shared identity check does not catch.
- The tool is offered only when the person's message asks for a letter (`letters.looks_like_request`), and the call is refused again in the dispatcher if it was not offered, or if text written by someone else was read in the same message.
- Phase 3 (Sonic speaking to its own record) is not built; the counters it would use (`letter_held`, `letter_missed`, `letter_unsure`) are.

## What it is, in one paragraph

A person and Sonic seal a short note now, for a date later. When the date comes, Sonic opens the conversation with the real stored text, says when it wrote it, and says how it held up, using only what the person has told it since. The person says whether it held up, and that answer (not Sonic's own opinion) is the record. The weight comes from real elapsed time: the letter and the reaction cannot be generated in one sitting.

It is retrieval, like `memory.md` and shared moments: store real text, surface it later, gated on a date. It does not mean Sonic remembers writing it, and nothing in the wording may say so.

## The privacy rule decides the shape

`feedback_conversations_never_feed_shared`: nothing from a person's chats may shape anything shared. So:

- **A letter is per-person and private**, like shared moments. Only that person sees it, it is listed on their Memory page, deletable one by one, wiped by "Clear all". It is never put in the record, takes, leanings, the shelf, the knowledge base or any prompt for another person.
- **Only counts leave a letter**: `letter_*` counters (sealed, delivered, held, missed, not sure). No text, no topic, no person.
- Guests never get letters.

## The letter itself

One document per letter in a `letters` collection (own store, not another array on the facts document, as open loops do):

| field | meaning |
|---|---|
| `text` | what Sonic wrote, at most 300 characters, in Sonic's words |
| `kind` | `prediction` (Sonic's guess about how something goes), or `question` (something to ask once the time has passed) |
| `written_at` | real timestamp, set by code |
| `due` | the delivery day, set by code from what the person agreed |
| `status` | `proposed` (not yet approved), `sealed`, `delivered`, `declined`, `expired` |
| `outcome` | `held`, `missed`, `unsure`, or empty; set only by the person's tap |
| `anchor` | a short fact the person actually gave Sonic, which the letter is about |

Two kinds only. A third, "has my view changed", is left out on purpose: nothing checkable can ground it, so any answer would be invented.

## How a letter gets written

Two routes, the second later:

1. **The person asks** ("tell me in a month what you think of how this went", "write me a letter for after the interview"). The tool agent proposes the letter as an Apply/Decline card, the same pattern as the calendar and doc cards (`change_cards.py`). Cheapest to build and no sensitivity problem, since they asked.
2. **Sonic proposes**, rarely, after a real exchange where the person said something with an uncertain outcome and Sonic has a view. Same card; it is never sealed without Apply. A cheap keyword gate first, then one lite-model call off the reply path, as open loops do. Sensitive topics (health, legal, money, loss, therapy) are never proposed, by the prompt and again by the keyword filter open loops already uses.

**The person sees the full text before it is sealed.** Nothing is hidden from them; the surprise is only that Sonic does not see it again until the day. (The model cannot see it in between, because it is not in any prompt.)

Limits: at most 3 sealed letters per person; due between 3 and 60 days out; one proposal per conversation; none while a safety context is active or the mood is held down.

## Delivery

It rides the opening path that already exists (`initiation.py`: decided when the person opens a conversation, so no scheduler, no push, nothing written while nobody was there). `pick_anchor` gains one kind, `letter`, ahead of open loops and quiet goals, because it is rarer and carries a date. Every existing gate stays on top: the person's "start conversations" opt-in, the reach dial, minimum hours between openers, unanswered cap, safety quiet period, real pause since the last message.

Consequences to accept:

- **A letter can only be proposed or sealed for someone who has openings on and a reach dial above "none".** Otherwise it would never be delivered. Sonic says so when asked ("that needs you to let me start conversations").
- A letter more than 14 days past its day is marked `expired` and never delivered. Stale delivery is worse than none.
- If a loop and a letter are about the same thing, the letter wins and the loop is suppressed.

## What Sonic says on the day

Code builds the prompt from three facts only: the stored text, the real date it was written, and the days between. The model writes one short message (the opener's existing cap of 40 words, perhaps 60 here):

- says when it wrote this and quotes the gist;
- says whether it held up **only if the person has said something since** (from their own memory facts after `written_at`); otherwise says plainly that it cannot tell and asks;
- ends on one question, "did it?", and the card shows three quick replies: **Held up / Didn't / Not sure**.

Checks, all by code, with the fallback template the opener already has if the model cannot pass them:

- the message must share content words with the stored text and contain the written date (so it cannot be a vague "I'm sure I'd still agree");
- the existing opener checks (no "I was thinking about you", "I've been wondering", "while you were away");
- one new `identity_checks` rule: no claim to remember writing it, to have waited for the day, or to have felt anything about the gap. "I wrote this on 3 November" is a record; "I remember writing this" is not allowed;
- no prediction is judged right or wrong by Sonic's own say-so: the tap does that.

## Why the tap matters

Sonic's own verdict would be the vibes-based self-assessment the ideas doc warned about. The person's tap gives a real, checkable record of how Sonic's guesses fare, as counts: `letter_held`, `letter_missed`, `letter_unsure`. After enough letters that is a real number Sonic can speak to ("a few of my guesses about how things go turned out right, most did not"), under the existing rule that it may describe its record but not want or hope about it. No text goes into those counters.

## Where the code goes

- `backend/utils/letters.py`: pure rules (clean, limits, due, expiry, the delivery prompt and its checks) plus storage that takes the database. No logging of content.
- `backend/utils/letter_capture.py`: Sonic-proposed route (phase 2), modelled on `moment_capture.py`.
- `app.py`: request classes and endpoints only (list, approve, decline, delete, outcome tap).
- `initiation.py`: the `letter` anchor kind in `pick_anchor`, its task line in `_task`, and the marker on the stored opening so the card can show the three replies.
- `agent_workflow.py`, `native_tools.py`, `change_cards.py`: the person-asked tool and its card (phase 1).
- `self_counters.py`: `LETTER_KEYS`, with every key recorded and tested.
- Frontend: a Letters section on the Memory page (sealed list, due dates, delete), the three-reply chips under an opening, and a Sonic Health row.
- `sonic_changelog.py`: one entry, "I can now write a note for you to be opened on a day, and reread it with you then" (true only once built).
- Tests: the store against `FakeDB`, due and expiry with `datetime.now() +/- timedelta` (no fixed dates), the delivery checks, the opt-in dependency, and that a letter never appears in any shared store or another person's prompt.

## Build order

1. **Store, rules, delivery, tap, counters, Memory list**, with letters created by the person's request. This is the whole feature in its smallest honest form.
2. **Sonic proposes** (capture, gate, sensitivity filter).
3. **Speaking to its own record** (held / missed totals), only once there are enough outcomes to say anything.

Cost: phase 1 adds nothing per turn (the opener is already one model call). Phase 2 adds at most one lite call on keyword-gated turns.

## Not covered by this design

- **Sonic's own letters** (a prediction about its own development, graded by real counters, e.g. "I expect the web-first line to cut no-tool turns"). It would be well grounded because the counters are the judge, and it feeds nothing from chats. It is a different feature (it is shared, visible to everyone, and needs an owner to seal it), so it is left for a separate design.
- **Letters from the person to themselves**, which Sonic merely holds. Easy to add later; not the point here.
- Whether delivery should ever happen inside a reply instead of an opening (for people who have openings off). Left out so nobody is surprised.

## Decisions needed from Jack

1. Show the person the full text before sealing (recommended), or seal it unseen?
2. Letters only for people who have openings on (recommended), or also delivered inside the next reply for everyone?
3. Start with person-asked only (recommended, phase 1), or build Sonic-proposed in the same pass?
