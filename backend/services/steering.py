"""Mid-run steering: lets a user send a message while Sonic is still working and have it change what
the work does next, the way you can redirect a coding agent partway through a task.

One in-memory "run" per active conversation turn. The chat endpoint opens it, POST /api/chat/steer
queues messages into it, and the tool loop (native_loop.py) drains the queue at the start of every step (and right
after each model decision), folding the messages into the prompt. A queued message can only take
effect at a step boundary: an LLM call or tool already in flight is never cancelled.

State is process-local on purpose. If the steer request lands on a different backend instance than
the running turn (or no turn is running), submit() says so and the browser sends the message as a
normal follow-up instead, so a steer is never silently lost.
"""
import asyncio
import contextvars
import logging
import threading
from dataclasses import dataclass, field
from typing import Optional

from langchain_core.messages import HumanMessage

from backend.utils.time_utils import stamp

logger = logging.getLogger("SASS Logger")

MAX_PENDING_STEERS = 5
MAX_STEER_CHARS = 2000
MAX_STEER_FILES = 5          # files one turn takes in through steering, across all its messages (each photo is a model call)


class Steer(str):
    """One queued message: its words, and the files the person added with it (backend/services/steer_files.py reads them once the turn takes the message in)."""
    files: tuple = ()
    record = None            # its copy in the transcript, once drained
    file_block: str = ""     # what the files showed, once read

    def __new__(cls, text: str, files=()):
        steer = super().__new__(cls, text)
        steer.files = tuple(files or ())
        return steer


@dataclass
class _Run:
    # The conversation's in-memory transcript. Applied steers are appended to it as they are
    # consumed, so the saved order is: the original message, each steer, then Sonic's reply.
    transcript: list
    pending: list = field(default_factory=list)
    applied: int = 0
    accepting: bool = True
    stop: bool = False          # the person pressed Stop (POST /api/chat/stop): the only thing that ends a turn early now that a lost connection does not
    interrupt: Optional["asyncio.Event"] = None     # set with `stop`, so a turn blocked on a person's answer (wait_event) wakes at once instead of at its next check
    waiting: int = 0            # how many waits for a person's answer this turn is inside right now
    sent: int = 0               # messages taken from the person so far this turn, so a wait can tell one arrived after its card went up
    typed: Optional["asyncio.Event"] = None         # set by each of them, to wake a wait at once
    moved_on: bool = False      # a new message arrived as a new request while this turn waited (abandon_wait): it ends quietly, unlike Stop
    files_taken: int = 0        # files accepted with steering messages this turn (MAX_STEER_FILES)
    files_read: list = field(default_factory=list)      # (name, what it showed) for each one read, for the reply writer


_runs: dict = {}
_lock = threading.Lock()


_turn_key: "contextvars.ContextVar[Optional[str]]" = contextvars.ContextVar("steering_turn_key", default=None)


def open_run(key: str, transcript: list) -> _Run:
    """Registers the turn. It also remembers the key for everything this turn runs (the context is copied into the tasks and threads it starts), so a wait for a person's
    answer can find its own turn without being handed the key (wait_event)."""
    run = _Run(transcript=transcript)
    with _lock:
        _runs[key] = run
    _turn_key.set(key)
    return run


def close_run(key: str, run: _Run) -> list:
    """Ends a run and returns whatever was queued but never consumed (the browser re-sends those as
    a normal message). Only removes the entry if it is still this run, so a newer turn that replaced
    it isn't torn down."""
    with _lock:
        if _runs.get(key) is run:
            del _runs[key]
        leftover = list(run.pending)
        run.pending.clear()
        run.accepting = False
    return leftover


# ---- Stop, and whether a turn is still running (2026-11-24) -----------------------------------------------------------------------------
# A turn used to end whenever the browser's connection dropped, because Stop was only the browser cancelling its request and the server could
# not tell the two apart. So closing Safari, or the phone suspending the page, stopped the turn and saved "[Stopped by user]". Now the turn runs
# to the end whatever happens to the connection (backend/utils/detached_stream.py), and Stop is its own request that sets this flag.

def request_stop(key: str) -> str:
    """Asks the running turn of this conversation to stop at its next check. "stopping", or "no_active_run" (none here: it finished, or it runs
    on another server instance)."""
    with _lock:
        run = _runs.get(key)
        if run is None:
            return "no_active_run"
        run.stop = True
        run.accepting = False
        if run.interrupt is not None:
            run.interrupt.set()
    return "stopping"


def abandon_wait(key: str) -> bool:
    """The person sent a new message while the last turn is blocked on a card or a check waiting for THEIR answer: they have moved on, so that wait ends the way Stop would end it
    (nothing is applied, the turn finishes). True only when the turn really is in such a wait; a turn that is working is left alone (the caller answers 409)."""
    with _lock:
        run = _runs.get(key)
        if run is None or run.waiting <= 0:
            return False
        run.moved_on = True
    return request_stop(key) == "stopping"


def moved_on(key: Optional[str] = None) -> bool:
    """Whether the turn this code runs in was ended because a new message arrived as a new request, not because the person pressed Stop."""
    with _lock:
        run = _runs.get(key or _turn_key.get() or "")
        return bool(run and run.moved_on)


# A MESSAGE TYPED WHILE A CARD IS UP (2026-11-29). The page sends it here (POST /api/chat/steer), not as a new request, so it used to sit in the queue until the card was pressed or the wait ran out,
# up to ten minutes. A wait now takes a mark when its card goes up (typed_mark) and ends as soon as a later message arrives; the message stays queued for whoever picks it up.
def typed_mark() -> int:
    """How many messages the turn this code runs in has taken so far. Call when a card goes up, and give it to wait_event or typed_since."""
    with _lock:
        run = _runs.get(_turn_key.get() or "")
        return run.sent if run else 0


def typed_since(mark: int) -> bool:
    """Whether the person has sent a message to this turn since `mark` was taken."""
    with _lock:
        run = _runs.get(_turn_key.get() or "")
        return bool(run and run.sent > mark)


def has_pending(key: str) -> bool:
    """Whether a message is queued for this conversation's running turn and not yet taken in."""
    with _lock:
        run = _runs.get(key)
        return bool(run and run.pending)


class person_wait:
    """`with steering.person_wait():` marks the turn as blocked on a person for as long as the block runs (for a wait that polls instead of using one event), so a new message can end it (abandon_wait)."""
    def __enter__(self):
        key = _turn_key.get()
        with _lock:
            self._run = _runs.get(key) if key else None
            if self._run is not None:
                self._run.waiting += 1
        return self

    def __exit__(self, *exc):
        if self._run is not None:
            with _lock:
                self._run.waiting -= 1
        return False


def wait_stopped(key: Optional[str] = None) -> bool:
    """Whether the turn this code runs in has been told to stop (Stop, or a new message instead of an answer)."""
    return stop_requested(key or _turn_key.get() or "")


async def wait_event(event: "asyncio.Event", timeout: float, mark: Optional[int] = None) -> str:
    """Waits up to `timeout` seconds for `event` (the person's press or answer) and says how it ended: "set", "timeout", "stopped" (the person pressed Stop, or sent a new message as a new
    request, while this turn was waiting) or, when `mark` is given (typed_mark), "typed" (they typed a message into this turn after the mark). A press that arrived at the same moment wins.
    A browser that merely went away does NOT end it: the turn is meant to carry on (a locked phone). Outside a registered turn it is a plain timed wait."""
    key = _turn_key.get()
    with _lock:
        run = _runs.get(key) if key else None
        if run is not None:
            if run.stop and not event.is_set():
                return "stopped"
            if mark is not None and run.sent > mark and not event.is_set():
                return "typed"
            if run.interrupt is None:
                run.interrupt = asyncio.Event()
            run.waiting += 1
            interrupt = run.interrupt
            typing = None
            if mark is not None:
                if run.typed is None or run.typed.is_set():
                    run.typed = asyncio.Event()
                typing = run.typed
    if run is None:
        try:
            await asyncio.wait_for(event.wait(), timeout=timeout)
            return "set"
        except asyncio.TimeoutError:
            return "timeout"
    pressed = asyncio.ensure_future(event.wait())
    interrupted = asyncio.ensure_future(interrupt.wait())
    wrote = asyncio.ensure_future(typing.wait()) if typing is not None else None
    tasks = [task for task in (pressed, interrupted, wrote) if task is not None]
    try:
        await asyncio.wait(set(tasks), timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
    finally:
        with _lock:
            run.waiting -= 1
        for task in tasks:
            if not task.done():
                task.cancel()
    if pressed.done() and not pressed.cancelled():
        return "set"
    if interrupted.done() and not interrupted.cancelled():
        return "stopped"
    if wrote is not None and wrote.done() and not wrote.cancelled():
        return "typed"
    return "timeout"


def stop_requested(key: str) -> bool:
    """Whether the person asked the running turn of this conversation to stop."""
    with _lock:
        run = _runs.get(key)
        return bool(run and run.stop)


def is_running(key: str) -> bool:
    """Whether a turn of this conversation is still running here (it may be finishing after the browser went away)."""
    with _lock:
        return key in _runs


async def settle(key: str, polls: int = 50, interval: float = 0.1) -> bool:
    """Gets a conversation to a stop before something rewrites its saved messages: a turn blocked on a card or check waiting for the person's answer is ended (they moved on, nothing is applied), and
    a turn that is finishing is given a moment to save. True when no turn is running afterwards; False means one is still working and the caller should say so."""
    if is_running(key) and abandon_wait(key):
        for _ in range(polls):
            if not is_running(key):
                break
            await asyncio.sleep(interval)
    return not is_running(key)


async def wait_after_stop(key: str, timeout: float = 30.0, interval: float = 0.1) -> bool:
    """A turn the person has stopped is still ending (an LLM call or tool already in flight is never cancelled, and it saves its "[Stopped by user]" note last). A message sent right after the Stop
    ("Send now" on a queued steering message) would meet it and be refused, so wait for it here. A turn that was NOT stopped is never waited for: it is still working, and the caller refuses as before.
    True when no turn is running afterwards."""
    if not (is_running(key) and stop_requested(key)):
        return not is_running(key)
    for _ in range(max(int(timeout / interval), 1)):
        if not is_running(key):
            break
        await asyncio.sleep(interval)
    return not is_running(key)


def stop_accepting(key: str) -> None:
    """Called when the part of the turn that can act on a steer (the tool-agent loop) is over."""
    with _lock:
        run = _runs.get(key)
        if run:
            run.accepting = False


def submit(key: str, text: str, files=None, files_allowed: bool = True) -> str:
    """Queues a steering message. Returns "queued", or why it wasn't: "empty", "no_active_run",
    "too_late" (the work phase already finished), "too_many", "too_many_files", or "files_later" (this person's files are only taken with an ordinary message).
    A message that is not queued is queued as a whole or not at all: the browser then sends it, files included, as the next ordinary message."""
    text = (text or "").strip()
    if not text:
        return "empty"
    files = list(files or [])
    if files and not files_allowed:
        return "files_later"
    with _lock:
        run = _runs.get(key)
        if run is None:
            return "no_active_run"
        if not run.accepting:
            return "too_late"
        if len(run.pending) >= MAX_PENDING_STEERS:
            return "too_many"
        if run.files_taken + len(files) > MAX_STEER_FILES:
            return "too_many_files"
        run.files_taken += len(files)
        run.pending.append(Steer(text[:MAX_STEER_CHARS], files))
        run.sent += 1
        if run.typed is not None:
            run.typed.set()
    return "queued"


def drain(key: str) -> list:
    """Takes every queued message (oldest first), records them in the transcript, and returns them."""
    with _lock:
        run = _runs.get(key)
        if run is None or not run.pending:
            return []
        messages = list(run.pending)
        run.pending.clear()
        for message in messages:
            record = stamp(HumanMessage(content=str(message)))
            if message.files:
                record.additional_kwargs["attachment_names"] = [sent.filename for sent in message.files][:10]      # as an ordinary message's are, so a later turn looks the text up
            run.transcript.append(record)
            message.record = record
        run.applied += len(messages)
    logger.info("[steering] %s: applying %d steering message(s).", key, len(messages))
    return messages


def keep_file(key: str, name: str, text: str) -> None:
    """Notes a file the running turn has read through steering."""
    with _lock:
        run = _runs.get(key)
        if run:
            run.files_read.append((name, text))


def files_read(key: str) -> list:
    """[(name, what it showed)] for the files this conversation's running turn has read through steering."""
    with _lock:
        run = _runs.get(key)
        return list(run.files_read) if run else []
