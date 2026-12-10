"""Sonic's goals, as approved by a person: the one place a goal is defined (backend/utils/goals.py reads it).

A goal here is NOT a wish. It is a control loop, and every part of it is something the server can check:

- a SIGNAL that already exists (counters or per-person counts, never text),
- a BEHAVIOUR it changes (a bounded, expiring lever, or nothing at all while it is only being measured),
- an EFFECT CHECK (does the signal move once the lever is applied),
- a GUARDRAIL (a second number that must not get worse: a lever that improves one number by silencing Sonic is switched off),
- a HUMAN APPROVAL. A lever only acts while an admin has approved this exact revision of the goal; changing a bound here bumps `revision`, which withdraws the approval
  until it is given again. Measuring needs no approval; changing behaviour does.

What Sonic may say about a goal is limited to what the loop does ("I track how often... and I bring things up less when..."): no wanting, hoping or caring, because nothing
here is a state of anyone's. The words below are what every user can be shown and what Sonic says them from, so they pass the identity check like any other self-description.
"""

# A goal with "lever": None is only measured: it has nothing to approve and nothing it can change. A goal with a lever also needs "guardrail", "guardrail_share" and "guardrail_min_events".
GOALS = [
    {
        "id": "welcome",
        "revision": 2,
        "title": "Bring things up only when people pick them up",
        # Said to everyone, and shown on the status page. First person, about what Sonic does.
        "statement": "I keep track of how often the things I bring up on my own get picked up, and I bring things up less often for people who mostly pass on them.",
        "signal": "Of the things Sonic brought up unprompted over the last 28 days, the share whose next message picked it up (said something of substance, not a bare 'ok'): an open question "
                  "at a lull, a reading-shelf item, a callback or a leaning of its own; a conversation it opened; and a question of its own that the reply really asked (how something went, "
                  "a getting-to-know-you question, a later check-in, a step-back question, why an edit never reached main). Lines placed inside an answer are not counted.",
        "lever": "The wait before the next unprompted offer is lengthened for a person whose recent offers were mostly passed on: 2x, then 4x the usual 2 hours at most. It never goes silent, "
                 "never makes Sonic pushier, and fades after 21 days without evidence. The person's own 'no offers' switch always wins.",
        "guardrail": "If the lever has held back more than 60% of the offers that were otherwise due in the last 28 days, it switches itself off until that falls.",
        "target_rate": 0.4,        # picked up at least this often is on track
        "drop_alarm": 0.15,        # a fall of this many points against the week before is drift whatever the level
        "min_sample": 20,          # offers answered in the window before any rate is said
        # Revision 2 (2026-12-10, Jack: "it never fires"): 3 offers counted in 7 weeks, because only lull offers were. Now openers and its own questions count too, and the window is
        # 28 rolling days, not a calendar week (one main user makes a week too thin).
        "window_days": 28,
        "window_label": "Last 28 days",
        "previous_window_label": "the 28 days before",
        "window_phrase": "Over the last four weeks,",
        "guardrail_share": 0.6,
        "guardrail_min_events": 20,
        # How the headline number is said and shown.
        "rate_label": "picked up",
        "sample_label": "answered offers",
        "rate_phrase": "of the things I brought up on my own got picked up",
        "people_gated": True,      # a number about other people: only said with enough people behind it
    },
    {
        "id": "coding",
        "revision": 3,
        "title": "Coding work that holds up",
        "statement": "I keep track of whether my coding work holds up where it counts: whether the lines of an edit you applied actually made it into your main branch on GitHub. Applying an edit "
                     "is not proof it was right, so I count an edit as holding up only when most of its lines are there. For now I only measure this.",
        "signal": "Of my last 30 applied edits that could be judged, the share whose added lines were at least 80% on the repository's default branch on GitHub (checked with the person's own token, "
                  "within 14 days of the apply). The rest were reworked, dropped, or never reached it. Also: coding turns that ran out of steps, proposed edits that were also tested, and messages that pushed back.",
        # MEASURE ONLY: no lever and no guardrail, so there is nothing to approve. A lever is chosen after a few weeks of numbers (docs/goals-plan.md).
        "lever": None,
        "guardrail": None,
        "target_rate": 0.6,        # a guess to be tuned once real verdicts exist (2026-12-10: no edit had been judged yet)
        "drop_alarm": 0.15,
        "min_sample": 10,          # judged edits before any rate is said (the window is the last 30, not a week: backend/utils/edit_landing.py)
        # Revision 3 (2026-12-10, Jack): the headline is objective now (the code that was kept), so the old "unproven" rules about a silent pushback detector no longer apply.
        "unproven_when": {},
        "rate_label": "made it into main",
        "sample_label": "judged edits",
        "rate_phrase": "of my recent applied edits made it into the main branch",
        "window_label": "Last 30 judged edits",
        "previous_window_label": "the 30 before",
        "window_phrase": "Lately,",
        "people_gated": False,     # the counters hold no person, so the sample floor is the only gate; the shares are rounded
    },
]


def goal(goal_id: str):
    return next((g for g in GOALS if g["id"] == goal_id), None)
