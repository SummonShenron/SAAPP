# Training data, phase 2: live A/B picks and the other sources (design)

Refined 2026-12-15 from Jack's sketch `SAAPP_live_ab_training_pairs_design.md`. Phase 1 is PR #221 (`backend/utils/training_pairs.py`): a pair is saved when a check refuses a draft and a rewrite replaces it, for ONE named account, off unless `SAVE_TRAINING_PAIRS_FOR` names it. **Built 2026-12-15/16 (uncommitted): the eval pool tag (3A), the live A/B picks (section 2) and thumbs capture (3B). Nothing else here is built yet.** The notes marked *as built* say where the build differs from the plan below.

The goal is unchanged: material to fine-tune an open-weight model into something distinctly Jack's. Everything below serves that, and the order of work follows from what each source costs and teaches.

## 1. What the sketch got wrong, checked against the code

| The sketch says | The code says | What follows |
|---|---|---|
| `record()` already refuses `safety_plan.active` or `risk_level != RISK_NONE`, so reuse it | `record()` only takes a `sensitive` flag. The CALLER works it out (`app.py` ~2345: `sensitive=safety_plan.active or risk_level != RISK_NONE`) | The A/B path must compute the same flag itself, and it must also decide BEFORE generating a second reply, not after. Reuse the expression, not the "already handled" assumption |
| Thumbs up/down is free preference data, "tag and store it the same way" | `save_correction` (`backend/utils/app_utils.py`) keeps the reply cut to **400 characters**, the last user message only, no history, no memories, and it is one-sided (a rating on one reply) | Thumbs data as stored cannot be trained on. It needs a new capture (section 3, B) |
| Mining chat history yields a batch "today" | The messages are there (`conversation_messages`), but the prompt each reply was written from (system rules, memories, history window) is NOT stored for past turns | A mined pair has to be given a rebuilt prompt, which differs from the real one (section 3, C) |
| Distilling from Sonnet is "well established" and has "a one-time cost" | It contradicts the sketch's own section on keeping model identity out of the preference signal, and the provider's terms may forbid it (section 3, D) | Decide the teacher and read the terms before spending anything |
| 1 in 100 is "non-trivial over time" | 15-30 pairs a month is far below what preference tuning usually needs (a rule of thumb, not measured here: hundreds to a few thousand pairs) | For one user the default rate should be much higher (section 2) |

What the sketch got right and stays: store in the same collection with a different `check` tag, so erasure (`memory_erase`), the guest exclusion and the "revised differs from rejected" rule come free; one rater is a feature here; keep style resampling apart from model comparisons; a held-out eval pool is a separate need.

## 2. Live A/B picks (same model, same prompt, resampled)

**Rate.** A setting, not a constant: `AB_PICK_RATE` (default for the one account: 1 in 15, because the only person interrupted is the person who wants the data; `0` or `off` switches it off), and a daily cap of 5 (`ab_picks.DAILY_CAP`). *As built:* the switch is the environment variable only; there is no settings-page switch yet. At 1 in 15 and 50-100 messages a day that is about 3-6 a day, 100-180 a month, still modest, which is why section 3 matters.

**Which turns.** Only an ordinary conversational reply that:
- the account is named in `SAVE_TRAINING_PAIRS_FOR` and is not a guest (`training_pairs.enabled_for`);
- has no safety context (`safety_plan.active` false and `risk_level == RISK_NONE`), checked first, so no second reply is ever generated on a sensitive turn;
- did not use tools that act (edits, commits, cards, plans) and is not a coding turn: a reply to compare is prose, not a tool result;
- is not a reply the checks refused. **Both** candidates must be clean or the sample is dropped. Otherwise the person is offered a reply with an invented feeling and may pick it, and the data teaches the opposite of the guardrails. *As built:* the first reply must have come out of every reply check unrevised and with nothing placed in it by code. The second must pass the checks that need only its text (identity, run on the stricter setting, and emotional fit). The turns that other checks depend on (a shelf item, an event, a status, a routine, an encouragement, a goal, a view asked for, a record case or a story offered) are not sampled at all, rather than re-running those checks on the second reply. Conversational replies have no answer check, so there is none to run.

**Making two candidates.** The second candidate is another call of the final writing step with the same prompt (`turn_llm.astream(prompt)` in `app.py`). *As built:* a plain resample at the same settings, not a hotter one: Haiku and Sonnet reject a temperature (fixed sampling), so only Gemini could take one, and a different setting would make the pair a comparison of settings, not of two draws. If they are too alike (a similarity floor, say 0.9 on a plain text ratio) the sample is dropped and the person sees one reply as usual: near-identical pairs teach nothing and cost an interruption.

**Presenting.** One card in the thread, not a modal: "Which reads better?" with both replies, "Neither" and "Skip". **Which reply is on the left is randomised and recorded** (position bias is the commonest flaw in A/B picks; the sketch omitted it). The reply the person picks becomes the assistant message in the history, so the conversation continues from it. "Neither" and "Skip" store nothing and keep the reply already read.

*As built, and a trade-off to know about:* the first reply still streams as usual, so by the time the card appears you have already read it. The second reply is written after it (a few seconds, with a "Writing a second version" line in the trace), then the card goes up and the turn WAITS for the tap, at no model cost, for up to two minutes (`AB_PICK_WAIT_SECONDS`). Nothing is saved until the tap, so the pick is the reply that is stored, remembered and read by everything after it. No answer, Stop, or typing something instead keeps the first reply and takes the card away. Because the first reply was read live, which of the two that was is stored with every pair (`chose`, `shown_first`), and `ab_pick_chose_live` against `ab_pick_chose_resample` is counted: a split far from half says the reply read first is being favoured, and the pairs can be balanced before training. A blind version (write both, show neither until the card) would remove that bias but means not streaming on a sampled turn, and the checks and rewrites would have to run on both before anything is shown; it is the next step if the counts show a lean.

**Storing.** `training_pairs.record(... check="ab_preference_style", revised=chosen, rejected=other, context={"message", "chose": "read_live"|"resample", "shown_first": "read_live"|"resample", "similarity"})`, with the pair's `pool` as for every pair. A comparison of different models or settings, if ever added, uses `check="ab_preference_variant"` and a separate pool. `record()` already refuses empty and identical replies.

**Cost.** One extra writing call (plus the checks on it) on the sampled turns, counted with `llm_usage` like everything else. A script that calls a model must call `llm_usage.mark_as_eval()` first.

## 3. The other sources, in the order I would build them

**A. Held-out eval pool (first, costs nothing).** Decided before any training so it can never leak:
- split by **conversation**, not by pair, or a pair from the training side and one from the eval side will share a prompt and flatter the result;
- freeze it by a rule and never tune prompts or thresholds on it. *As built:* a SHA-256 of the conversation's id; one conversation in ten (`EVAL_ONE_IN`) is `eval`, the rest `train` (`training_pairs.pool_of`). A rule on the id alone is the same for ever and also works for pairs saved before the tag existed. The sketch's "plus the most recent two weeks" was dropped: a window that moves is not frozen, and a conversation could change pools as it aged;
- tag at save time: `pool` is a top-level field on every pair (schema version 3), so the split exists from the first pair. A test pins the real hashes of four ids, so changing the rule fails loudly.

**B. Thumbs up/down, captured properly. (Built 2026-12-16.)** What it needs: when the person rates a reply and the account is the named one, keep the full prompt that reply answered, the reply in full, the rating and the voice stamp, in `training_pairs` with `check="thumb"`. The full prompt is not available at rating time today, so the turn must leave a snapshot (only for the named account, kept a short while). Storage matters here: a prompt with history and memories is tens of kilobytes, so a day of messages is on the order of a megabyte or two. Check your Atlas tier before turning it on.

*As built* (`backend/utils/training_ratings.py`): when a reply is finished, the named account's whole prompt and the reply are kept as a **snapshot** in `training_snapshots`; a database TTL index removes it after 3 days (`SNAPSHOT_DAYS`), because most thumbs come within minutes. When that account rates a reply, the page already sends the conversation id, and the snapshot with the same conversation and the same first words of the reply (newest wins) becomes a **rating** in `training_ratings`: prompt and reply in full, `up`/`down`, the voice stamp, the model, the pool, and the reason and tag from the dislike form. Rating the same reply again replaces the thumb. A thumb with no snapshot (an older reply, or past 3 days) is counted (`thumb_unmatched`) and not kept. It is a separate collection from `training_pairs` on purpose: a thumb has no `rejected`/`revised` pair, and anything that reads pairs would otherwise trip on it. Safety turns are never snapshotted. Both collections leave with the conversation, with Clear All, and are listed in `memory_erase`. Storage: a snapshot is the size of one prompt (history and memories), so at 3 days the cost is a few days of prompts, not a growing archive; the kept thumbs are the same size each but only as many as you rate. Reading it: a thumbs-up is a supervised example, a thumbs-down is only the rejected side, and a pair exists only when there is a better reply to put against it. The rated reply and a regenerated one, or the reply after a correction (C), supply that.

**C. Corrections mined from history. (Built 2026-12-16, script only.)** The natural pair is: the reply before the person said "no, I meant X" (rejected) and Sonic's next reply (chosen), under the history up to the first reply. Steps: find candidates by cheap rules (the person's next message starts with a negation or a restatement), keep only those whose NEXT reply was accepted (no further correction), and put them in a review list for Jack to approve or drop, never straight into the pool. Limits: the prompt is rebuilt from the saved messages with today's prompt builder, so it is the current rules and memories applied to an old history, a mismatch to be aware of; and it is one account's data only.

*As built* (`backend/utils/correction_mining.py`, `backend/evals/mine_corrections.py`; no model call, nothing is logged). Three steps, run from the project folder with `.env` reading the real database:
1. `python -m backend.evals.mine_corrections find --username <you>` reads the account's conversations (read only) and adds candidates to `training_review/mined_corrections.jsonl` (ignored by git: it holds your words). It prints only counts, and how many were left out by reason.
2. `... review` shows each pending candidate in your terminal (the earlier turns, the rejected reply, what you said, the next reply) and takes `a` approve, `d` drop, `s` skip, `q` quit; the file is saved after each answer. **Approve only when the next reply would have been a fine answer to your first message alone**: it was written after your correction and may lean on it.
3. `... import --username <you>` (with `SAVE_TRAINING_PAIRS_FOR` set to that account) saves the approved ones through `training_pairs.record` as `check="mined_correction"`, once each.

What a candidate is: your message starts like a correction ("no, I meant", "that's not what I asked", "wrong", "try again"; "no thanks" and "no worries" are excluded), it follows a reply, and Sonic's next reply exists. Left out and counted: pairs with files or pictures, short or alike replies, a long "correction" (a new request), a correction that was part of a chain, and anything near a low moment (a message read as low, distressed or frustrated, or a risk word; a conversation with a distressed message gives nothing). The prompt stored is the saved conversation up to the first reply as plain text, marked `prompt_kind: "history_only"` in the pair's context: it is NOT the prompt the model saw (rules and memories were not kept), so do not mix these into a training set without that in mind. The `pool` is the same rule as every other pair.

**D. Distillation, decided deliberately.**
- *Terms first.* Anthropic's and Google's terms, as I understand them, restrict using their models' outputs to build competing models. I am not a lawyer and the wording changes: read the current terms for whichever provider writes the targets, and the licence of the base model you will tune. This also touches phase 1 and the A/B picks, because the replies Sonic writes today come from Haiku or Gemini. Decide this once, for the whole pipeline.
- *Which teacher.* The sketch's own warning applies: a Sonnet-written target teaches "sound like Sonnet". Sonic's voice is a prompted system (rules in `constraints.py`, `sonic_profile`, memories). The consistent teacher is **Sonic's own pipeline output that passed every check**, plus Jack's picks and approved corrections. Use an outside model only to fill a named gap, after the terms are settled.
- *Cost.* A bounded batch (messages times price per call), run with `mark_as_eval()` and a ceiling, after a ten-message trial that Jack reads.

## 4. Privacy and what the weights become

Everything is one account's, erasable by "Clear All", and off for guests. A prompt snapshot contains saved memories, including notes about other people. Fine-tuned weights can memorise what they were trained on, so the weights are as private as the data: never shared, never used for guests or any other account. Note it in the roadmap before the first training run.

## 5. Build order

1. Eval pool tag and the `pool` field (small, decide the split rule). **Built.**
2. A/B picks behind the switch: gate, two candidates, similarity floor, randomised card, storage, counters, tests (the largest piece, the only new UI). **Built; not yet tried against a real model or in the page.**
3. Thumbs capture with the prompt snapshot (after checking storage). **Built 2026-12-16; not yet tried against a real thumb.**
4. History mining with a review list (a script first, a page later if it earns it). **Built 2026-12-16 (script); not yet run against the real conversations.**
5. Distillation, only after the terms decision and a trial read.

## 6. Decisions for Jack

1. Default rate and cap for the A/B card (proposed 1 in 15, five a day).
2. Whether two replies side by side is acceptable on a turn he is in a hurry on (proposed: never on a coding turn, and the card can always be skipped).
3. The terms question in 3D: who may write training targets.
4. The eval split rule in 3A.
5. Whether the thumbs snapshot is worth the storage.
