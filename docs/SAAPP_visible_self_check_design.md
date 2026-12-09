# Visible self-check — design sketch

Written 2026-12-07, for implementation at home. One of two live feature candidates from
the 2026-12-07 "design a companion agent today" brainstorm (the other being a periodic
honest retrospective — bigger lift, not scoped here).

## The idea

Sonic already runs silent verification passes (`claim_check.py`, `identity_checks.py`)
that catch and rewrite things it shouldn't have said — a claimed action it didn't take, a
claimed feeling it can't have. Right now the person never sees that a near-miss happened;
they just get the cleaned-up final reply. This feature exposes that verification instead
of hiding it — turning invisible honesty plumbing into something the user actually
experiences, which should read as more trustworthy than a reply that's suspiciously always
polished.

## Scope for v1: narrower than the full identity-checks taxonomy, on purpose

Start with `claim_check.py`'s write-denial/action-claim detection specifically — the "I
did/didn't change X" category — not every identity-check category at once. Two reasons:

1. It has the clearest ground truth. PR #208 already gave the answer-checker a real record
   of which tools actually ran this turn, so a claim can be checked against fact, not just
   vibes.
2. It's the exact code path with the known empty-reply bug, flagged in two prior reviews:
   `_WRITE_DENIAL_RE` (`backend/utils/claim_check.py:145-150`) can match a true scoped
   statement and delete it from a reply with no check on whether the result becomes empty
   (`app.py:2231` has no guard). **Building the visible version forces fixing this bug
   anyway** — a visible "checking..." aside followed by an empty reply would be far more
   jarring than the current silent failure, so this is a natural, motivated moment to fix
   it rather than a separate task.

## Both tiers, confirmed in scope (Jack, 2026-12-07: wants tier 2 developed as well)

**Tier 1 — quiet confirmation.** Claim checks out against the real tool record → nothing
shown, or at most a light affirming aside. Status quo plus visibility, not a new behavior.

**Tier 2 — visible correction.** Claim doesn't check out → instead of silently rewriting or
dropping it, show the correction using the real record: something like "— actually,
checking the tool record, I didn't run that, here's what I did do instead." This is the
more interesting product bet: a model that occasionally visibly corrects itself using real
evidence should read as *more* trustworthy than one that's suspiciously always right, the
same insight behind why the shape-stories feature had to avoid reading as too polished.

Both tiers draw from the same underlying check — the only difference is what gets
surfaced depending on the check's outcome.

## Mechanism: code-places the result, never lets the model narrate the check itself

This follows the same lesson learned twice already in this codebase: prompting alone
doesn't reliably produce the right behavior here.

- Shape-stories: asking the model to say an approved line itself worked 1/20 times in
  blind testing — the voice prompt's own "never claim this as your own experience"
  reminder beat the instruction. Fixed by inserting the line by code after the model's
  reply, not asking the model to say it.
- Restating check: disabled live because regeneration had nothing new to reach for —
  asking the model to "try again" without new material just produced a differently-worded
  generic reply.

Same risk here: if the model is free to say "let me check that..." as a stylistic
flourish, it will do so whether or not a real check actually ran — that's *performing*
scrutiny, the opposite of the honesty goal this feature exists for. **The aside must only
ever be inserted by code, only when a real check actually ran and produced a real
categorical result** (confirmed / corrected / dropped) — never generated freely by the
model as narration.

## Guardrails before trusting it live

- **Tone discipline:** the correction must stay matter-of-fact, not self-flagellating
  ("oops, my bad!") — performed humility would undercut the honesty goal just as much as
  performed scrutiny would.
- **Frequency:** claim_check already fires rarely by construction, so this likely doesn't
  need a separate throttle — but worth confirming the real fire rate isn't so low it's
  never actually seen in practice, or so high it becomes noise. Check real logs before
  assuming either way.
- **Blind test before shipping, same discipline as every other feature in this thread**
  (restating, attunement, shape-stories): pull real past turns where claim_check fired,
  generate both the silent-correction version (current behavior) and the visible version,
  have a blind judge rate trustworthy-vs-annoying. Don't assume "sounds good as a design"
  survives contact — the restating check didn't.

## Two decisions to make live, not pre-decided here

1. **Presentation:** an inline parenthetical aside within the same reply, or a visually
   distinct element (e.g. a small collapsed UI element, separate from the main reply
   bubble)? Inline is cheaper to ship and matches the existing placement.py pattern
   exactly; a distinct UI element is a bigger lift but could read as more deliberately
   "this is Sonic checking itself," not blended into the reply's voice.
2. **Real fire-rate check:** before committing to UI work, pull how often claim_check
   currently fires in practice (logs/`revision_reasons.py` categorization) to gauge whether
   this will be a rare, meaningful moment or either too rare to matter or too frequent to
   avoid becoming noise.

## Suggested build order

1. Fix the `_WRITE_DENIAL_RE` empty-reply bug first (add a guard in `app.py` around line
   2231, or in `claim_check.py` itself, so a drop never results in an empty reply) — this
   was already going to need fixing and becomes urgent once the check is user-visible.
2. Wire in the code-placed aside for both tiers, reusing the existing tool-record data
   PR #208 already added to the answer-checker.
3. Pull real fire-rate data before deciding how much UI investment the presentation
   question deserves.
4. Blind-test both the silent and visible versions on real past flagged turns before
   flipping it on for everyone.
