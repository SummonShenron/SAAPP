# curiosity.md

Sonic's own list of questions to come back to, so that wondering about something has somewhere to go. It sits in the `.sonic` folder beside `memory.md`. Admins only for now, like check-ins.

Code: `backend/utils/curiosity_file.py` (the list) and `backend/utils/curiosity_chat.py` (chat). Tests: `backend/tests/test_curiosity_file.py`, `test_curiosity_chat.py`.

## How Sonic writes in it

In check-ins and the shared channel, a line in an ordinary message with the word in capitals at its start:

| Line | What it does |
| --- | --- |
| `CURIOUS: one question` | Notes it. One new line a turn. |
| `CURIOUS 3 ANSWERED: what was learned, and from whom` | Closes line 3 with the answer. |
| `CURIOUS 3 DROP` | Lets line 3 go. |

The lines are taken out before the message is read or sent. Where a line came from and when is stamped by the code. No approval is asked.

## In ordinary chat

The same three things, written as a hidden tag at the end of a reply (`<<<CURIOUS: one question>>>`, `<<<CURIOUS 3 ANSWERED: ...>>>`, `<<<CURIOUS 3 DROP>>>`). It is held back while the reply streams and is not saved with it. No extra model call is made.

- Chat replies told how to note one are counted (`curiosity_file_told`), so that few notes can be told from few replies asked.
- Only an ordinary reply to an admin is told about the list: never in a safety context, a low mood, a goodbye, a page being written, or for a guest. A reply that was not told is left exactly as written.
- A reply that already brings something of Sonic's own (a shelf link, a leaning, a question at a lull) is not told how to note one: with the instruction, the shelf link was dropped.
- A reply that was nothing but its tag says "Got it." instead of nothing.
- A chat cleared or deleted while its reply is still being written gets nothing noted from that reply.
- With ten of the chat's lines open, no more are noted until some close or go stale (two weeks untouched). A question on a subject the person asked to have left alone is not kept, and one noted in an exchange, or before they asked, is not offered at a lull or listed when they ask.
- At a lull, the longest-waiting open line is offered ahead of a leaning or the plain question, under the same limits (once in two hours, not after a question). It counts as asked only when one of the reply's questions shares its words; passed over three times, it is not offered again. Once asked, only their very next message closes it. If that one is a goodbye or in a low mood, or the answer comes later, the line stays open and is not offered again, since asking twice could feel like nagging. It can still be closed when they ask what Sonic is curious about.
- Asked what it is curious about, Sonic is shown the ten most lately touched open lines, private ones too: it is the person's own chat.
- A getting-to-know-you question or a life-picture question still takes the turn first.

A leaning that Sonic is invited to say and passes over three times is treated as said. Before this, one that was always passed over kept the plain open question, which waits for every leaning to be said, from ever being asked.

## What Sonic is shown

At most five open lines, the most lately touched, and only where they may be raised. A line nobody touches for two weeks is no longer shown.

With them, the three latest answered lines of the last thirty days, each with what was learned, so that an answer can lead to a better question instead of being written down and left. In a check-in or the channel this holds only lines that may be raised there, and never an answer that was given in one of the person's chats. In chat it is shown only when they ask what Sonic is curious about. Only Sonic is shown the list: nothing of it is sent to Muse or home Sonnet except what Sonic itself writes. Where they are, an answer given in a chat is never shown there, so what was learned in a chat does not travel. An answer from one exchange can be read back in another, including one with a different peer.

## Who a line may be asked of

- A line from a check-in or the channel may be raised in any of them, including one with another peer than it came from.
- A line from one of the person's chats may not be raised there until they switch it on, or turn on the one setting for all of them. A line's own switch wins over the setting. In their own chat any open line may be asked.

## What the person can do

Read, edit, delete and download; switch each line; set the one setting. An answered line's words cannot be changed, since the answer belongs to them. Deleting a line removes its words and keeps its number. Deleting a check-in, thread or chat, or clearing all chats, removes the lines noted in it and the answers given in it. A saved prompt names a line by number and keeps none of its words. Nothing here is written to a log or into memory by the list itself; a question Sonic says aloud is part of that chat like any other words. Switching a line off cannot take back what was already said from it.
