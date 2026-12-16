"""Listening to an attached recording: someone's own music (Jack, 2026-12-16: "so i can show sonic my music recordings"), or any other audio.

HOW. An audio attachment goes to the same Gemini Flash model that reads pictures (backend/models/models.py `llm`), which takes audio as input, with
AUDIO_LISTEN_PROMPT (backend/components/constraints.py). What comes back is written notes: structure with timestamps, feel, standout moments, the mix,
lyrics, what works and what could be stronger. The notes stand in for the audio from then on, exactly like a picture's description: the reply is
written from them in Sonic's own voice, and they are kept with the conversation's attachments (attachment_utils.ingest_doc_to_session), so a later
message in the same conversation can ask about the track again without it being sent twice.

LIMITS. A chat request is capped at 15 MB (backend/utils/body_limit.py) and base64 adds a third, so a file past MAX_AUDIO_BYTES is not sent: the
reply is told to ask for a smaller mp3 or m4a. Key, chords and exact notes are guesses and the prompt says so. Video files are accepted only for the
types listed below and only within the size cap (an .mp4 is usually too big).

Nothing here logs a file name, a note or anything else from the recording.
"""
import base64
import binascii
import logging
from typing import Any, Callable, Dict, Optional

from langchain_core.messages import HumanMessage

from backend.components.constraints import AUDIO_LISTEN_PROMPT
from backend.utils import self_counters

logger = logging.getLogger("SASS Logger")

AUDIO_MIME_TYPES: Dict[str, str] = {
    "mp3": "audio/mpeg",
    "m4a": "audio/mp4",
    "aac": "audio/aac",
    "wav": "audio/wav",
    "ogg": "audio/ogg",
    "oga": "audio/ogg",
    "opus": "audio/ogg",
    "flac": "audio/flac",
    "aiff": "audio/aiff",
    "aif": "audio/aiff",
    "mp4": "video/mp4",            # usually over the cap; a short clip works, and only its sound is described
}
MAX_AUDIO_BYTES = 11_000_000        # decoded: 15 MB request cap less base64's third


def _extension(filename: Any) -> str:
    name = str(filename or "")
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def is_audio(filename: Any) -> bool:
    return _extension(filename) in AUDIO_MIME_TYPES


def mime_for(filename: Any) -> str:
    return AUDIO_MIME_TYPES.get(_extension(filename), "application/octet-stream")


def _size(content: str) -> Optional[int]:
    """Decoded byte count of base64 content, or None when it is not base64."""
    try:
        return len(base64.b64decode(content or "", validate=True))
    except (binascii.Error, ValueError):
        return None


def _text_of(response: Any) -> str:
    content = response.content if hasattr(response, "content") else response
    if isinstance(content, list):
        content = "".join(c.get("text", "") if isinstance(c, dict) else str(c) for c in content)
    return str(content or "").strip()


def _count(key: str) -> None:
    self_counters.record_turn_counts({key: 1})


def too_big_note(filename: str) -> str:
    return (f'[The attached recording "{filename}" is too large to listen to (the limit is about {MAX_AUDIO_BYTES // 1_000_000} MB). Tell the person plainly, '
            "and suggest they export it as an mp3 or m4a, or send a shorter part.]")


def failed_note(filename: str) -> str:
    return (f'[The attached recording "{filename}" could not be listened to this time. Tell the person plainly that you could not hear it, '
            "and do not describe or guess what is in it.]")


def notes_block(filename: str, notes: str) -> str:
    return (f'LISTENING NOTES for the attached recording "{filename}" (what you heard when you listened to it; react to the recording itself from '
            f"these, be specific and honest, and say plainly where the notes are unsure):\n{notes}")


def listen(attachment: Any, invoke: Optional[Callable[[Any], Any]] = None) -> str:
    """The text an audio attachment stands for: listening notes, or a note saying why it could not be heard. Blocking (a model call). Never raises."""
    filename = str(getattr(attachment, "filename", "") or "recording")
    content = str(getattr(attachment, "content", "") or "")
    size = _size(content)
    if size is None or size == 0:
        _count("music_listen_failed")
        return failed_note(filename)
    if size > MAX_AUDIO_BYTES:
        _count("music_listen_too_big")
        return too_big_note(filename)
    if invoke is None:
        from backend.models.models import llm

        invoke = llm.invoke
    message = HumanMessage(content=[
        {"type": "text", "text": AUDIO_LISTEN_PROMPT},
        {"type": "media", "mime_type": mime_for(filename), "data": content},
    ])
    try:
        notes = _text_of(invoke([message]))
    except Exception:
        logger.warning("[music_listen] the listening call failed.", exc_info=True)
        notes = ""
    if not notes or notes.startswith("[System Note:") or notes.startswith("[DEV_MODE]"):
        _count("music_listen_failed")
        return failed_note(filename)
    _count("music_listened")
    return notes_block(filename, notes)
