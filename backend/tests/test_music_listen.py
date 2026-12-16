"""Listening to an attached recording (backend/utils/music_listen.py, 2026-12-16): an audio attachment goes to the audio-capable Gemini model and comes back
as listening notes that stand in for it, like a picture's description. No real model, no database: the model and the counter write are stubbed."""
import base64
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from langchain_core.messages import HumanMessage

from backend.models.attachment import Attachment
from backend.utils import attachment_utils, music_listen as ml, self_counters

SOUND = base64.b64encode(b"ID3fake-mp3-bytes").decode()


@pytest.fixture
def counted(monkeypatch):
    seen = []
    monkeypatch.setattr(self_counters, "record_turn_counts", lambda counts, now=None: seen.extend(k for k, v in counts.items() if v))
    return seen


def _song(name="demo take 3.mp3", content=SOUND):
    return Attachment(filename=name, content=content)


def test_audio_types_are_recognised_and_others_are_not():
    for name in ("a.mp3", "a.M4A", "a.wav", "a.flac", "a.ogg", "a.opus", "a.aac", "a.aiff", "clip.mp4"):
        assert ml.is_audio(name), name
    for name in ("a.png", "a.pdf", "a.docx", "mp3", "", None, "a.mp3.txt"):
        assert not ml.is_audio(name), name
    assert ml.mime_for("x.m4a") == "audio/mp4" and ml.mime_for("x.mp3") == "audio/mpeg"


def test_a_recording_is_sent_as_audio_and_comes_back_as_notes(counted):
    invoke = Mock(return_value=SimpleNamespace(content="Indie rock, about 120 BPM. 0:42 the chorus lands hard."))
    out = ml.listen(_song(), invoke=invoke)
    message = invoke.call_args[0][0][0]
    assert isinstance(message, HumanMessage)
    assert message.content[0] == {"type": "text", "text": ml.AUDIO_LISTEN_PROMPT}
    assert message.content[1] == {"type": "media", "mime_type": "audio/mpeg", "data": SOUND}
    assert out.startswith('LISTENING NOTES for the attached recording "demo take 3.mp3"') and "0:42 the chorus lands hard." in out
    assert counted == ["music_listened"]


def test_the_part_is_one_the_gemini_library_accepts():
    from langchain_google_genai.chat_models import _convert_to_parts

    parts = _convert_to_parts([{"type": "media", "mime_type": "audio/mpeg", "data": SOUND}])
    assert parts[0].inline_data.mime_type == "audio/mpeg" and parts[0].inline_data.data == base64.b64decode(SOUND)


def test_each_type_is_sent_with_its_own_audio_type(counted):
    invoke = Mock(return_value=SimpleNamespace(content="Notes."))
    ml.listen(_song("voice memo.m4a"), invoke=invoke)
    assert invoke.call_args[0][0][0].content[1]["mime_type"] == "audio/mp4"


def test_list_content_is_joined(counted):
    invoke = Mock(return_value=SimpleNamespace(content=[{"type": "text", "text": "Slow piano piece."}, {"type": "text", "text": " Ends at 2:10."}]))
    assert "Slow piano piece. Ends at 2:10." in ml.listen(_song(), invoke=invoke)


def test_a_file_over_the_cap_is_not_sent(counted):
    invoke = Mock()
    big = base64.b64encode(b"x" * (ml.MAX_AUDIO_BYTES + 1)).decode()
    out = ml.listen(_song(content=big), invoke=invoke)
    assert not invoke.called and "too large to listen to" in out and "mp3 or m4a" in out
    assert counted == ["music_listen_too_big"]


def test_a_file_at_the_cap_is_sent(counted):
    invoke = Mock(return_value=SimpleNamespace(content="Notes."))
    ml.listen(_song(content=base64.b64encode(b"x" * ml.MAX_AUDIO_BYTES).decode()), invoke=invoke)
    assert invoke.called and counted == ["music_listened"]


@pytest.mark.parametrize("content", ["", "not base64 at all!!", "@@@@ZGVtbw=="])
def test_empty_or_broken_content_is_not_sent(counted, content):
    invoke = Mock()
    out = ml.listen(_song(content=content), invoke=invoke)
    assert not invoke.called and "could not be listened to" in out and counted == ["music_listen_failed"]


@pytest.mark.parametrize("reply", [
    Exception("boom"),
    SimpleNamespace(content=""),
    SimpleNamespace(content="[System Note: AI model is experiencing high traffic. Please try again.]"),
    SimpleNamespace(content="[DEV_MODE] Mock LLM Response."),
])
def test_a_failed_listen_says_so_and_never_invents_notes(counted, reply):
    invoke = Mock(side_effect=reply) if isinstance(reply, Exception) else Mock(return_value=reply)
    out = ml.listen(_song(), invoke=invoke)
    assert "could not be listened to" in out and "do not describe or guess" in out and "LISTENING NOTES" not in out
    assert counted == ["music_listen_failed"]


def test_the_prompt_asks_for_timestamps_and_marks_keys_as_guesses():
    assert "m:ss" in ml.AUDIO_LISTEN_PROMPT and "only as a guess" in ml.AUDIO_LISTEN_PROMPT and "Never invent what you cannot hear" in ml.AUDIO_LISTEN_PROMPT


# ---- wiring into the attachment path -----------------------------------------------------------------------------------------------------------------

def test_an_audio_attachment_is_listened_to_not_read_as_a_document(monkeypatch):
    monkeypatch.setattr(ml, "listen", lambda att: f"NOTES:{att.filename}")
    monkeypatch.setattr(attachment_utils, "describe_image_attachment", Mock(side_effect=AssertionError("not a picture")))
    assert attachment_utils.extract_text_from_attachment(_song("riff.m4a")) == "NOTES:riff.m4a"


def test_long_notes_are_kept_whole_not_summarised(monkeypatch):
    invoke = Mock(side_effect=AssertionError("no summary call"))
    monkeypatch.setattr(attachment_utils.llm, "invoke", invoke)
    notes = "0:01 intro. " * 1000           # well past SHORT_DOCUMENT_CHARS
    assert len(notes) > attachment_utils.SHORT_DOCUMENT_CHARS
    assert attachment_utils.process_user_attachment(_song(), raw_text=notes) == notes.strip()


def test_a_chat_turn_keeps_the_notes_with_the_conversation_and_stores_no_picture(monkeypatch):
    monkeypatch.setattr(ml, "listen", lambda att: "LISTENING NOTES: a demo.")
    stored = []
    monkeypatch.setattr(attachment_utils, "ingest_doc_to_session", lambda user, sid, att, raw_text=None: stored.append(raw_text))
    monkeypatch.setattr(attachment_utils, "store_image_in_gridfs", Mock(side_effect=AssertionError("not a picture")))
    monkeypatch.setattr(attachment_utils, "get_db", lambda: None)
    summaries, refs = attachment_utils.process_chat_attachments("someone", "s1", [_song()])
    assert stored == ["LISTENING NOTES: a demo."] and summaries == ["LISTENING NOTES: a demo."] and refs == []


def test_a_recording_in_an_email_is_not_listened_to(monkeypatch):
    from backend.services import microsoft_graph_service as graph

    monkeypatch.setattr(attachment_utils, "extract_text_from_attachment", Mock(side_effect=AssertionError("not sent anywhere")))
    assert graph._text_from_bytes("voicemail.mp3", b"abc").startswith("ERROR:") and "recording" in graph._text_from_bytes("voicemail.mp3", b"abc")


def test_counters_are_registered():
    assert {"music_listened", "music_listen_too_big", "music_listen_failed"} <= self_counters.KEYS
