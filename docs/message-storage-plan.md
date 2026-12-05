# Message storage: one record per message (2026-12-04)

Status: the code and the move script are built (2026-12-04). Your database has not been touched: nothing is moved until the steps under "Running the move".

## Why

Each conversation is one MongoDB document with every message in an array. MongoDB refuses a document over 16 MB. Measured read-only on 2026-12-04:

- the largest conversation is 7.2 MB with 12,360 messages;
- it grows about 0.09 MB a day (measured over 7, 14 and 30 days);
- that gives roughly 100 days, to about mid-March 2027. Saved HTML pages (capability plan, A3) would bring it sooner.

Not checked: what the app does when a save is refused. No handling for it was found.

## Shape

`conversations` stays as the header, one per thread: `username`, `session_id`, `title`, `created_at`, `updated_at`, and once moved `split: true` and `moved_count` (how long the array was when it was copied).

`conversation_messages`, new, one document per message: `username`, `session_id`, `seq`, and `message`, which holds the same fields an array entry has today (`type`, `content`, `sent_at` and the marks).

- `seq` is the message's absolute position, 0, 1, 2 with no gaps. Positions are what the page (`start`, `total`), `TranscriptMessages.base` and the conversation summary already use, so those keep their meaning.
- One unique index on (`username`, `session_id`, `seq`), made on the first write.
- A new conversation starts split once any thread has been moved. Before that, nothing changes.

The code is `backend/utils/message_store.py`.

## Writing

A save inserts only the new messages, in order, starting at the stored count. If another server saved first, the unique index refuses the position, and what is left is written after theirs. This does the job of today's `$push`: a stale copy cannot overwrite what another server wrote.

Clearing a conversation deletes its messages and empties the old array, so cleared words are in neither place. Deleting one removes both.

## What changed

| Where | Before | For a split thread |
|---|---|---|
| `backend/utils/app_utils.py`: load, page, tail, sync, save, delete | slices of one array | queries by `seq` |
| `backend/utils/conversation_summary.py` `stored_total` | array size | count of messages |
| `backend/utils/reply_stamp.py` `find_saved` | last 80 of each array | last 80 messages per thread |
| `backend/utils/turn_tokens.py` | one field across the array | same field across messages |
| `backend/evals/mirroring_replay.py` | reads the arrays | reads messages |

`backend/utils/duration_utils.py` needed nothing: with a database it reads dates and counts only. The JSON file store used without a database stays as it is.

Tests: `backend/tests/test_message_store.py`, with a stand-in database in `backend/tests/fake_message_db.py`.

## Running the move

Run from the project folder, with `backend/utils/message_move.py`. It prints counts, never text.

1. **Put the new code on every server that shares the database**, a local one included. A thread not yet moved works exactly as before. An older server would keep adding to the old array.
2. **Dry run** (writes nothing): `python -m backend.utils.message_move`
3. **Back up and move**, while nobody is chatting: `python -m backend.utils.message_move --apply --backup <file outside the project>`. Each thread is copied, read back, compared message by message, and switched only if its array did not grow meanwhile. A thread reported as `changed` is moved by running the command again.
4. **Check**, then and again after a day of use: `python -m backend.utils.message_move --check`. It reports gaps, and anything an older server wrote to an old array.
5. **Remove the old arrays**, a separate step that is not built, once you ask. This frees the space.

**Going back,** before step 5: `python -m backend.utils.message_move --back` appends the messages written since the move to the old arrays and removes the split. Do it before returning the servers to the old code.

## Done when

- Every thread has `split: true`, with counts and fingerprints matching.
- Scrolling back to the first message works, and the summary meter reads the same as before.
- A new turn adds documents and leaves the header small.

## Cost

No model calls. Storage and indexes grow by a few MB.
