# Review checklist

Use this when reviewing a pull request, especially one that touches auth or another critical system. Read the diff first, then go through each section. Say what you checked and what you did not.

## 1. Scope
- Does the diff do only what the PR title and description say? Note any unrelated edits.
- Are the files touched the ones the task needed? Check every changed file in the list, including new test files.
- Is the diff size reasonable for one review? If it is large, say so and suggest splitting it.

## 2. Auth and critical paths
- Who can call the changed endpoint or function, and is that check still enforced after the change?
- Are permissions, tokens, sessions and secrets handled the same way as before? No secret, token or user content in code, logs or test fixtures.
- Does any new error path fail closed (deny), not open?
- Is any user-supplied value checked before it reaches a query, a file path, a shell command or a model prompt?
- Does the change touch data that belongs to another user? Look for missing ownership checks.

## 3. Project rules (from .sonic/AGENTS.md)
- `app.py` holds endpoints and request classes only; helpers live in `backend/utils/` or `backend/services/`.
- Modules that log use `logging.getLogger("SASS Logger")`, and logs carry no user content.
- A user-visible Sonic feature has a matching entry in `backend/components/sonic_changelog.py` (true, at most 260 characters).
- A new or changed counter is recorded somewhere and tested.
- A field or kind sent across a boundary (backend to frontend, server to runner) is handled on the receiving end too.

## 4. Tests
- Is there a test for each changed guard, limit, permission, default or error path?
- Does the test stub `get_db` or use `FakeDB`, and avoid the real database, embeddings and models?
- Would the test fail without the change? Undo the change in your head, or run the mutation check, and confirm.
- No fixed dates in tests where the code reads the clock.

## 5. Risk and behaviour
- What happens on the failure path: timeout, empty result, missing field, exception?
- Does any change add a model call, a paid API call or a loop that could run up cost? Flag it.
- Does a migration or data change have a way back?

## 6. Verdict
Write one of these at the top of the review:
- **Approve**: no blocking issue; list the minor notes.
- **Request changes**: name each blocking issue with the file and line.
- **Needs a human**: the change touches auth or a critical system and the review could not settle a point. Say which point.

## 7. What to report back
- **Checked:** the files read, the tests run and their counts.
- **Not checked:** anything not run (live services, real model turns, the signed-in page, a full suite that did not finish).
- Do not write "this works" for what only offline reading or offline tests showed.
