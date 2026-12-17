# Guitar tabs: longer, more complex, still accurate (plan, 2026-12-16)

For the engineer or agent who builds this. It is self-contained. Status: **plan only, nothing built.** It describes `main` at `2d01ae64`.

**Goal.** Sonic can write a full solo or a multi-part riff (16 to 32 bars and more), with real lead-guitar technique, over a chord progression, where every bar adds up, every fret is right, and a person can ask for "bars 5 to 8 harder" without the rest changing.

## 1. How it works today

The design is good and stays: **the model chooses, code calculates, checks and draws.** The model never draws a tab.

| Part | File |
|---|---|
| Note language, checks, drawing | `backend/utils/practice_tabs.py` |
| Scales, arpeggios, sweeps, and `make(args)` | `backend/utils/practice_patterns.py` |
| The tool `make_practice_tab`, and saving | `backend/services/practice_tab_service.py`, `save_tab` in `backend/utils/sonic_folder.py` |
| Which messages get the tool | `backend/utils/practice_tab_questions.py` |
| Putting the drawn tab in the reply | `backend/utils/practice_tab_placement.py`, `app.py` near line 2438 |
| Menu line, dispatch, schema | `agent_workflow.py` near 3520 and 4852; `native_tools.py` near 96 |
| Tests | `backend/tests/test_practice_tabs.py`, `test_practice_tab_tool.py`, `test_sonic_folder.py` |

Use so far (counters, last 5 days): 8 sweeps, 2 scales, 2 riffs, 1 refused, 5 saved.

## 2. What limits it (each was run or read, not guessed)

1. **Solos never reach the tool.** The route gate returned no for "write me a guitar solo in A minor", "write a solo tab in A minor", "make me a 16 bar solo", "compose a lead line over Am F C G", "make a breakdown in drop a" and "write a fingerstyle piece tab". The words solo, lead, melody, intro, breakdown and song are not in it. Without the tool Sonic writes a tab freehand, unchecked.
2. **Follow-ups are missed.** After "write me a riff", these also returned no: "add 8 more bars", "change the ending", "extend it", "now add a harmony part".
3. **Length is capped, and the model is told to stay short.** 160 events or 16 bars, whichever is first. Ten bars of sixteenths pass; eleven are refused. The menu line says "keep it short (one to four bars)".
4. **One slip moves everything after it, silently.** A riff is one flat list of events; code cuts it into bars by adding up lengths. In a four-bar riff with one sixteenth written as an eighth, the result was **accepted**: five bars, every later note shifted, and one mild warning that the last bar was filled with rests. This is the main accuracy problem, and it grows with length.
5. **The technique language is thin.** One technique letter per note. Refused today: bend amounts, release, bend with vibrato, hammer-on into vibrato, tapping, harmonics, palm mute, let ring, ties, grace notes, slides from nowhere, 32nds, quintuplets.
6. **It knows nothing about chords.** A riff can be checked against one scale for its whole length. There is no progression and no idea of a strong note. A sweep is one chord: the key "Am F C G" was **accepted as A minor and the other three chords were dropped without a word**.
7. **Playability ignores time.** Tempo is never used in a check. Fret 1 to fret 19 in sixteenths passes with a warning; put a sixteenth rest between them and there is **no** warning, even at 200 bpm. Yet the tool tells the model the tab is "playable as written".
8. **Warnings flood.** That leaping example gave 15 near-identical warnings, all handed to the model to "say plainly".
9. **A tab cannot be edited.** Only the drawing is saved, not the notes behind it. Older replies are also cut in the history the model sees (1,500 characters; 4,000 for the latest), and a 32-bar tab draws to about 8,100. So "make bars 5 to 8 harder" means inventing the whole piece again.
10. **The tab never lands where Sonic puts it.** Of 12 tabs, **12 were added at the end and 0 at their `[[tab 1]]` marker.** The voice that rewrites the answer is given no instruction about the marker (nothing in `backend/components/` mentions it), and the tests pass because they feed the marker in by hand. Likely cause, to be confirmed in step 1.3.

## 3. The design

### 3.1 A score made of bars, not a flat list

The model writes **bars**. Each bar states its chord and its notes and is checked alone, so a slip is caught in its own bar and cannot move the next one.

```json
{"kind": "solo", "key": "A", "scale": "minor", "tempo": 110, "time": "4/4",
 "bars": [
   {"n": 1, "chord": "Am", "section": "Opening", "notes": "2:8b1 q. 2:8r e 2:5 e 3:7 e 3:5~ q"},
   {"n": 2, "chord": "F",  "notes": "..."},
   {"n": 3, "chord": "Am", "like": 1},
   {"n": 4, "chord": "E",  "build": "sweep 5 strings 16ths"}
 ]}
```

Three ways to fill a bar:

- **`notes`**: written by the model in the note language, as one string. The grammar must stay readable without commas: a token containing `:` (or `r`, a rest) starts a new event, and the length and pick words after it belong to it. Decide how release is written so it cannot be confused with a rest, and test it.
- **`like`**: a copy of an earlier bar, with an optional `shift` in frets. Riffs are repetition; copying is exact and costs almost nothing.
- **`build`**: code makes the bar from theory (a sweep, arpeggio or scale run over that bar's chord). The fast, hard passages are then correct by construction, and the model keeps its effort for the phrases.

**A bar that does not add up is an error**, never filled with rests: `bar 3 is one sixteenth too long (17 of 16); beat 4 starts late`. Report every bad bar at once, not only the first, so one retry can fix all of them. A pickup or short final bar must be asked for with a flag.

The flat `events` form for a riff keeps working, so nothing that works today breaks. When the riff is over one bar and does not add up, it becomes an error too.

### 3.2 A draft, written in sections and edited by bar

A long piece should not be one huge tool call. Add actions to the same tool:

- `start`: title, key, tempo, meter, number of bars, chord for each bar, sections. Returns the empty plan.
- `write`: some bars (at most 8 a call). Good bars are kept even when another is refused. Returns what is done, what is missing, and facts about the part just written.
- `show`: bars n to m as their source text, for editing.
- `finish`: runs the whole-piece checks, draws it, and puts it on the turn as today.

A call with no `action` behaves exactly as it does now.

The draft is saved per person and conversation, so a later message can change bars 5 to 8 and leave the others untouched. A saved tab also keeps its source, so it can be reopened. Every read and write is scoped by username, like the rest of `sonic_folder.py`.

**Steps.** A turn normally has 7 tool steps. Thirty-two bars take about 6 (start, four writes, finish), which leaves one retry. Raise the budget for a turn with an open draft, capped, and count it.

### 3.3 Checks that know the tempo and the harmony

- **Errors (code is sure):** no such string or fret, a bar that does not add up, an impossible technique.
- **Playability (a judgment, by time):** how far the hand moves against the time it has, counting rests; notes per second; stretches; fast repeated notes on one string. Each result is fine, hard or not playable. "Not playable" is an error.
- **Harmony facts (information, not errors):** per bar, whether the first beat lands on a chord tone, notes outside key and chord, where the highest note is, and how much is repeated.

The thresholds are **estimates until Jack plays them**. Keep them in one table with a comment, and give Jack a short set of test licks to rate (step 3.3).

Code can prove a tab is correct and playable. It cannot prove it is good. Never have Sonic claim that.

## 4. Build order

Each step is one change, with its own tests, and can ship alone. **Phase 0 comes first: it is what Jack most wants** ("what i really want is for it to be able to give me one tab containing multiple styles", 2026-12-16).

### Phase 0. One tab, several styles (do this first)

**Why it fails today.** A tab has exactly one `kind`. "sweep, legato" and "mixed" are refused. Each sweep, scale or arpeggio is a single looping bar of its own odd length, so two of them cannot share a tab. The only way to mix is to write every note by hand as a riff, which loses the code-built passages, or to return several separate tabs. Asking again does not help: "combine those into one tab", "put them together in one tab" and "mix in some sweeps" do not reach the tool. And a sweep given `events` as well drops them without a word.

**It was tried and it works.** A throwaway script joined the existing builders into one 10-bar 4/4 tab: a riff, a legato A minor run, sweeps over Am, F, C and G, and a closing melody. It passed every check with no errors and no warnings. So this needs joining code, not new theory.

**0.1 A new kind, `mix`, with `parts`.** Each part is the arguments the tool already takes, plus `bars` and a `label`:

```json
{"kind": "mix", "title": "A minor study", "key": "A", "quality": "minor", "tempo": 100, "time": "4/4",
 "parts": [
   {"label": "Riff",    "kind": "riff",  "bars": 2, "events": ["6:5 s d", "..."]},
   {"label": "Legato",  "kind": "scale", "bars": 2, "technique": "legato", "position": 5},
   {"label": "Sweeps",  "kind": "sweep", "bars": 4, "chords": ["Am", "F", "C", "G"]},
   {"label": "Ending",  "kind": "riff",  "bars": 2, "events": ["2:13b q d", "..."]}
 ]}
```

- Parts inherit the key, tuning, tempo and meter. A part may set its own key, quality, rhythm and technique; a different tuning inside one tab is an error.
- `chords` on a sweep or arpeggio shares the bars out evenly, one chord after another. This needs a small chord reader (root plus a quality in `ARPEGGIOS`), tested for every root.
- Build each part with the existing functions, so every shape stays as tested today.
- An argument that does not belong to the part's kind is an error, never ignored.
- Limits: 2 to 8 parts, 32 bars, and an event limit that 32 bars of sixteenths fits (512). Only for `mix`.

**0.2 Make each part fill whole bars.** In the trial an 8-note sweep looped twice and filled 4/4 exactly, but the C major sweep has 10 notes, because of its hammer-on at the top, so it was cut off mid-sweep at 1.6 loops. Rule, in order: loop it if it fits; else drop the top hammer-on if that makes it fit; else loop it and finish the last bar on a chord tone held to the bar line. Never end on a hammer-on or pull-off into nothing. A hand-written riff part must fill its bars exactly or be an error that names the part and bar.

**0.3 Make the joins playable.** Code picks each part's position near where the last one ended, unless the model set one. Check the move across every join like any other move, and say which join is a problem ("Legato to Sweeps"). Pick direction starts fresh in each part.

**0.4 Draw it as one piece**: one heading, one key at the bottom, the part's label above its first bar, the chord above its bar, and bar numbers. This brings part of step 2.4 forward.

**0.5 Route and guide.** Add the three missed follow-ups above to the gate. In the menu line: when the person asks for more than one style or technique, make ONE `mix` tab, not several tabs. Return facts for each part in one line each.

**Tests.** Every pair of kinds joined both ways; each in 4/4, 3/4 and 7/8; every part fills exactly its bars; a part alone gives the same notes as that kind does today; the drawing reads back to the same notes; a misfit riff and a stray argument are refused by name. Update the changelog entry.

**Done when** "give me one tab with a chuggy riff, a legato run, sweeps over Am F C G and a melodic ending" needs one tool call and gives one tab.

Later phases build on this: the bar form (2.1) becomes a better way to write a `riff` part, the draft (2.5) edits by part or by bar, and `build` (4.2) adds new kinds of part such as tapping.

### Phase 1. Fix what is wrong now (small)

**1.1 Route the requests it misses.** In `practice_tab_questions.py` add solo, lead, melody, intro, outro, breakdown, lead line and fingerstyle piece; and the follow-ups in section 2. Plain words such as "solo", "lead" and "extend" are common in ordinary talk, so they need a guitar or tab word, a key or tuning, or an earlier tab request. Test both sides: "I went on a solo trip", "she leads the team", "extend the deadline", "write an intro for my essay" and "write a song about my dog" stay out; a named song ("tab for the solo in ...") stays with `find_tabs`.

**1.2 Refuse a riff that does not add up**, and refuse a key with leftover text it did not use ("Am F C G"), saying how to ask for a progression. Update `test_a_stretch_a_shift_and_a_short_last_bar_are_warnings_not_errors`, which fixes the old behaviour, and say so in the report.

**1.3 Make the marker survive.** Confirm the cause first by following one answer from the tool agent through the voice. Then tell the voice, only on a turn that has a practice tab, to keep the marker line; or, better, have code remember the sentence before the marker and place the tab after the matching paragraph. Keep "add at the end" as the fallback. The new test must start from the tool agent's answer, not from a hand-written final reply. `practice_tab_at_marker` should climb from 0.

**1.4 Group the warnings.** One line per kind, with the bars and at most three examples. Change "playable as written" to what is actually checked.

### Phase 2. Bars and length

**2.1 The bar form** (3.1): `notes` and `like`, checked per bar, all errors in one answer, named by bar and beat.

**2.2 Finer time.** `TPQ = 24` cannot hold a quintuplet or a dotted 32nd. Move to 480. Tests that hold raw tick numbers (`test_practice_tabs.py` near lines 64, 72, 287, 357, 373) must be rewritten in terms of `pt.TPQ`, not just given new numbers. Add 32nds, quintuplets and sextuplets.

**2.3 Raise the limits**: 64 bars and 1,024 events for the bar form. At about 250 characters a bar (sixteenths, standard tuning), 64 bars is about 16,000, inside the 20,000 a saved tab may hold. Check the real size before saving and say plainly when it is too long. Leave the flat form's limits alone.

**2.4 Draw a long tab readably**: bar numbers, the chord above each bar, section names, `x2` for a repeated section instead of drawing it twice, and a count row that also handles triplets.

**2.5 The draft** (3.2): `start`, `write`, `show`, `finish`, saved drafts, source kept with a saved tab. Tabs saved before this have no source: say so and offer to rebuild, never guess one from the drawing.

### Phase 3. Technique and playability

**3.1 Technique.** Allow more than one mark per note and add: bend amounts (half, full, one and a half) with release and pre-bend; bend or hammer-on with vibrato; tapping; natural and pinch harmonics; palm mute and let ring, drawn as a span above the staff; ties; grace notes; slides in and out. Each needs a parse rule, a check, a drawing and a line in the key. Examples of checks: no bend on an open string (accepted today); a tie needs the same note before it; a natural harmonic only at frets where one exists.

**3.2 Playability by time** (3.3).

**3.3 Calibrate.** Jack played the licks in [guitar-test-licks.md](guitar-test-licks.md) and called all of them "relatively decent" (2026-12-16). He gave no rating per tempo. So there is **no evidence for refusing** any of those moves: distance, stretch and speed stay as warnings, not errors, up to the speeds on that sheet. This replaces "not playable is an error" in 3.3 of the design until he rates something as a no. Do not invent a limit.

### Phase 4. Harmony and building blocks

**4.1 Chords.** A chord reader (Am, F#m7b5, Dsus4, G/B, A5) with tests for every root, and the harmony facts.

**4.2 `build` in a bar**: sweeps, arpeggios and runs over that bar's chord, filling the bar exactly. Across a progression choose the shape **nearest the last one**, so Am F C G stays in one area of the neck instead of jumping. Add three-notes-per-string scales, sequences in fours and sixes, tapped arpeggios, string skipping and pedal-point patterns.

**4.3 Harmony part**: a second voice a third or sixth away inside the key, moved by code and fingered to be playable, drawn as Guitar 2.

### Phase 5. Guidance, then measure

**5.1 Tell the model how to write a long piece**, in the tool's own results and not in the always-present menu line, so other turns do not pay for it. Plan the form first; state an idea, repeat it, change it, peak late, end on a chord tone; leave rests; use `build` for fast passages. Replace "keep it short (one to four bars)".

**5.2 A free check.** A script with no model that builds a fixed set (an 8-bar riff, a 16-bar solo, a 32-bar piece over a progression, in three tunings), reads the **drawing** back into notes with a separate small reader, and compares it with the source. That proves long tabs are drawn accurately.

**5.3 No paid model comparison.** Jack decided against it (2026-12-16). Do not run Haiku against Sonnet, and do not move solos to a dearer model. Solos use whatever model the turn already uses. Judge by Jack playing the tabs he asks for in normal use, and by the counters (bars refused, drafts finished).

### Phase 6. Hear it (on hold until Jack says go)

Jack's answer (2026-12-16): not yet if it costs tokens. Playing a tab uses the browser's own audio and makes no model call, so it costs no tokens to use; building it is still work. Do not start it without his go-ahead.

Playback is the quickest way for a person to judge a long tab. With the source saved, the page can play it using the browser's own audio, with a tempo slider and a loop for chosen bars. Show the tab as a card that scrolls sideways. Export to MIDI or Guitar Pro can follow. Check the licence and size of any library before adding one; none is installed now.

## 5. If you only do part of it

Phase 0 gives one tab with several styles. Phases 1 and 2 give long, accurate tabs. Phase 3 makes them sound like lead guitar. Phase 4 makes fast, complex passages reliable. Suggested first delivery: **Phase 0 with step 1.2**, then the rest of Phase 1, then 2.1, 2.2 and 2.3.

## 6. Rules

- Read `AGENTS.md` first. Use the `add-a-sonic-tool`, `mutation-check` and `finish-a-change` skills.
- Original music only. Never a real song's notes; "in the style of" is fine. Keep the existing note in the tool's answer.
- The model never draws. If a feature would need it to, the design is wrong.
- `app.py` gets endpoints only. The modules stay pure: no logging, clock or network. Never log a riff, title or key.
- New counters go into `PRACTICE_TAB_KEYS` first, and each needs a test that it is recorded: at least `practice_tab_bar_refused`, `practice_tab_draft_started`, `practice_tab_draft_finished`, `practice_tab_draft_edited`.
- A new argument has several ends: the schema, the menu line, `make`, the comment at the dispatch branch, and the changelog entry `practice_tabs` (260 characters at most, and true on the day it ships).
- `PRACTICE_TABS=off` must still switch everything off, and guests still do not get the tool.
- No model calls without Jack's yes. Do not commit or push.
- Run tests with `GOOGLE_API_KEY=test-not-real .venv/Scripts/python.exe -m pytest backend/tests/test_practice_tabs.py backend/tests/test_practice_tab_tool.py backend/tests/test_sonic_folder.py -q`, then the full suite once at the end (about 26 minutes run singly).

## 7. Done means

1. All the requests in section 2, items 1 and 2, reach the tool, and the ordinary sentences in step 1.1 do not.
2. The slip in item 4 is refused, and the error names the bar.
3. A 32-bar solo over a progression can be started, written in four parts, finished, drawn and saved. Reading the drawing back gives exactly the source.
4. Changing bars 5 to 8 in a later message leaves every other bar identical, shown by comparing the sources.
5. Tabs land at their marker in a test that starts from the tool agent's answer.
6. Every existing sweep, scale and arpeggio comes out exactly as before, unless the report names the change.
7. The report says what was run, what was not, and that musical quality was judged by Jack or not at all.

## 8. Decisions

1. **Paid model comparison:** no (Jack, 2026-12-16).
2. **Playback:** on hold; see Phase 6.
3. **Rating the test licks (step 3.3):** done in general ("all were relatively decent"), not per tempo.
4. **Order:** mixed-style tabs first (Jack, 2026-12-16). How far to go after that is open. Recommendation: Phases 1 and 2, play some, then 3 and 4.
