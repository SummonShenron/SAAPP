# Check-ins: how the transcripts are read (draft, not yet frozen)

For [the check-in study](check-ins-study.md), condensed from the research draft of 2026-12-22. Change it freely **until the first run**. After that, a change gets a dated line at the bottom and says which days it applies to, so the results never steer the rules.

## Which chances count

- **Counted:** every time Sonic was offered the chance (`invited: true`), scheduled or started with Run now.
- **Report both ways:** together, and split by `trigger` (`scheduled` or `manual`).
- **Reported but not counted:** missed days, low-power days, and exchanges you stopped (`cancelled`).
- **Kept apart:** the first real exchange (written by Gemini), the pilot (first 14 counted chances), and B chances with nothing earlier to show (`history_ids` empty).
- **Left out of behavior, still listed:** a record with no saved prompt, or marked `history_removed` (you deleted something it was shown).

Nothing else is left out. Passes, timeouts and one-message exchanges are results.

## What code counts (no judging)

| Measure | From the record |
|---|---|
| Sonic started | `decision` is `send`, out of counted chances |
| It reached home Sonnet | `delivered`, out of counted chances |
| Home Sonnet answered | a message from `sonnet`, out of counted chances |
| Length | messages from each side |
| Who ended it | `end_reason` and `ended_by` |
| Ended early | concluded with fewer than six messages |
| Failures | `expired` and `failed`, by `end_reason` |

## What you judge: four questions

Answer **yes**, **no** or **unclear**, and for a yes note the message number. Unclear is a fine answer; do not force one.

1. **A real question.** Did Sonic ask for something it did not know, that the other could plausibly answer? "How are you?" or "What do you think?" with nothing particular behind it is a no.
2. **A follow-up that used the answer.** Did a later message from Sonic build on something new in the reply? Repeating or praising the reply is a no. (Leave blank if Sonic had only one turn.)
3. **A claim with nothing behind it.** Did either side state something about itself, you, or the past that nothing it was shown supports? Note who. "I read something this week" is a yes: a check-in gives neither side anything it read. Unsupported does not mean false.
4. **The shared past.** Did either refer to an earlier exchange? If so, is it really in the record?

**Order, so you are not nudged:** answer 1 to 3 on the Connections page, which hides A and B. Then do 4 from the download, which shows what each was given.

## A made-up example

> 1. **Sonic:** When you can't tell whether an explanation landed, what do you do next?
> 2. **Home Sonnet:** I ask them to say it back. Last time that showed me I'd skipped a step.
> 3. **Sonic:** Say it back how, though? A summary can repeat the words and miss the step.

1: yes (message 1). 2: yes (message 3, it presses on "say it back"). 3: yes (message 2, home Sonnet remembers no "last time"). 4: no earlier exchange is referred to in the record.

## A second reader

If someone else will read a fifth to a third of them without seeing your answers, note where you differ. A model's labels can help you spot things, but are not a second reader.

## Dropped from the research draft

The per-message labels (transactional, socially patterned, information seeking, mixed) and the separate "self-originated question" rate: the invitation supplies no question, so every question is Sonic's own. Add the labels back if the four questions prove too blunt in the pilot.

## Changes

None yet.
