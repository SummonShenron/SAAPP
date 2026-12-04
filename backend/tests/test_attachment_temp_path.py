"""The working copy of a chat attachment is written under a name of the server's own, never the sender's (backend/utils/attachment_utils.py).

The sender chooses the file name, so one like "../app.py" or a full path was written over and then removed. Everything here happens inside a throwaway folder."""
import base64
import os

import pytest

from backend.models.attachment import Attachment
from backend.utils import attachment_utils


def sent(name, body=b"theirs"):
    return Attachment(filename=name, content=base64.b64encode(body).decode())


@pytest.fixture()
def folder(tmp_path, monkeypatch):
    work = tmp_path / "server"
    work.mkdir()
    monkeypatch.chdir(work)
    return tmp_path


@pytest.mark.parametrize("kind", ["txt", "pdf", "docx"])
@pytest.mark.parametrize("name", ["../../victim.{}", "..\\..\\victim.{}", "FULL"])
def test_a_file_name_that_points_elsewhere_leaves_that_file_alone(folder, name, kind):
    victim = folder / f"victim.{kind}"
    victim.write_bytes(b"the server's own file")
    if "\\" in name and os.sep != "\\":
        pytest.skip("a backslash is part of the name here")
    attachment_utils.extract_text_from_attachment(sent(str(victim) if name == "FULL" else name.format(kind)))
    assert victim.read_bytes() == b"the server's own file"


def test_a_text_file_is_still_read_and_no_working_copy_is_left(folder):
    assert attachment_utils.extract_text_from_attachment(sent("notes.txt", b"call at 3")) == "call at 3"
    assert os.listdir("temp") == []


@pytest.mark.parametrize("name, ending", [("Letter From Bank.DOCX", ".DOCX"), ("a.b.pdf", ".pdf"), ("odd.ta:r", ""), ("noending", ""), ("x." + "y" * 40, "")])
def test_the_working_name_is_random_and_keeps_only_a_plain_ending(name, ending):
    path = attachment_utils.working_copy_path("temp", name)
    stem = os.path.basename(path)[: len(os.path.basename(path)) - len(ending)]
    assert os.path.dirname(path) == "temp" and path.endswith(ending) and len(stem) == 32 and int(stem, 16) >= 0
    assert path != attachment_utils.working_copy_path("temp", name)
