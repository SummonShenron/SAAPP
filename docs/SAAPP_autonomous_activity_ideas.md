# Three new autonomous-activity ideas for Sonic

Written 2026-12-07. Follows the same pattern as three features already built — activities/
jobs (scheduled tasks Sonic runs through the week), office hours (structured check-ins
against the user's own goals), and the reading shelf (a daily curated article, brought back
into conversation as something Sonic actually did). The throughline across all three:
give Sonic something to *do* independently of a live conversation, so what it brings back
is real accumulated material, not something generated in the moment to sound genuine.

All three ideas below are buildable with current architecture — **none require
self-hosting or fine-tuning.** They're conceptually in the same spirit as the entityhood/
continuity conversation from the self-hosting thread, but mechanically they're retrieval:
store real material, surface it honestly later, same pattern as `memory.md` and
`sonic_shapes.py` already use. A frozen-weights model can react truthfully to something
it wrote earlier — that's retrieval doing its job, not a sign of deeper continuity. (See
[[project_saapp_feature_ideation]] for the broader brainstorm this sits inside, and
`SAAPP_self_hosting_plan.md` for where real parameter-level continuity would actually live.)

## Idea 1: Sonic's own office hours

Office hours already tracks the user's goals and gives structured feedback on progress.
Flip it back onto Sonic: it sets a few small goals for itself (e.g. "push back more when I
actually disagree," "notice one real pattern across this week's conversations"), and gets
its own scheduled check-in against them — honestly, grounded in real logged turns, not
invented self-improvement theater.

- **Why this one matters:** directly plugs a confirmed gap — Sonic makes observations but
  never states whether it did something well or poorly (confirmed 2026-12-07). The
  visible self-check (separate design, already sketched) answers "was this one claim
  true" turn-by-turn; this answers "how have I actually been doing lately," on a longer
  cadence.
- **Cheapest of the three to build** — reuses the office-hours scheduling and structured
  Q&A architecture almost directly, just pointed inward instead of at the user.
- **Discipline to carry over from everything else in this codebase:** the self-assessment
  has to be grounded in something checkable (real logged turns, real check-fire counts,
  real `revision_reasons.py` categorization) — not a vibes-based "I think I did okay this
  week." Same lesson as shape-stories and placement.py: code-ground it, don't let the
  model freely narrate self-improvement it can't back up.
- **Open question:** does Sonic set its own goals unprompted, or does Jack set them for it
  (more controllable, less "it decided on its own") — worth deciding before building.

## Idea 2: A practice loop, mirroring Jack's own exercises

Sonic picks a small skill or creative exercise on its own schedule — a logic puzzle, a
short analysis, a tiny writing exercise — works through it autonomously, and reports back
what it got right or struggled with.

- **Why this one matters:** it's the reading shelf's "go do a thing, then interject about
  it" pattern, but *producing* instead of *consuming*. Trying something and sometimes
  getting it wrong is a stronger entityhood signal than reading an article, because it
  generates a genuine, checkable record of effort and (sometimes) failure — material a
  frozen model reading passively never creates on its own.
- **Reuses:** the activities/jobs scheduled-task trigger, plus the reading shelf's
  deliver-as-an-interjection pattern. Mostly new is the exercise content itself and the
  self-grading/self-report step.
- **Real design question:** how does Sonic honestly grade its own attempt without either
  being falsely modest or falsely confident? Possibly needs an actual checkable exercise
  format (closer to a real logic puzzle or code kata with a verifiable right answer) rather
  than something purely subjective, so "I got this wrong" is a real fact, not a performed
  one — same code-grounding discipline as everywhere else.
- **Nice meta touch:** this is structurally the same thing Jack does with his own
  frontend-practice exercises — worth leaning into that parallel explicitly if it ever
  comes up in conversation with Sonic.

## Idea 3: Letters to later

Sonic writes something now — a thought, a prediction, a question — sealed for delivery on
a specific future date. When that date arrives, the note actually gets reopened and Sonic
has to react to it honestly: was it right, has its view changed, does it even remember
writing it the way you'd expect.

- **Why this one matters:** it's the one idea that structurally depends on real elapsed
  time to mean anything — can't be faked by generating both the "letter" and the "reaction"
  in the same sitting. The emotional weight comes from an actual gap between writing and
  reopening.
- **Mechanically simple:** store a note with a future delivery timestamp, surface it on
  that date, let the model react to the real retrieved text — identical in kind to how
  `memory.md` or named_facts already work, just gated on time instead of being available
  immediately.
- **Discipline:** the reaction has to be grounded in rereading the *actual* stored text,
  not a vague "I'm sure I'd still agree with that" — the honesty bar here is the same one
  `identity_checks.py` already enforces everywhere else (no invented continuity, no
  invented feeling about its own past note).
- **Smallest build of the three**, and arguably the most emotionally resonant — this is
  the one that'd actually demonstrate something a purely stateless chatbot can't fake.

## Status

All three got a genuine positive reaction from Jack (2026-12-07) — no single pick made yet.
Next step whenever he's ready: sketch whichever one he wants to build first in the same
level of detail as the visible self-check design (mechanism, guardrails, build order).
