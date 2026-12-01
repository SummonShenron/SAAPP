"""Sonic's own folder (backend/utils/sonic_folder.py): a person's notes and a conversation's scratch files. An in-memory database; the text is made up."""
from datetime import datetime, timedelta, timezone

import pytest

from backend.tests.fake_runner_db import FakeDB
from backend.utils import memory_erase
from backend.utils import sonic_folder as sf

NOW = datetime.now(timezone.utc)


@pytest.fixture()
def db():
    return FakeDB()


def test_a_note_is_created_and_saving_to_its_title_again_adds_to_it(db):
    note, how = sf.save_note(db, "jack", "  Guitar   plan ", "Restring the Ibanez.\r\n")
    assert how == "created" and note["title"] == "Guitar plan" and note["text"] == "Restring the Ibanez." and note["rev"] == 1
    again, how = sf.save_note(db, "jack", "guitar PLAN", "Buy a tuner first.")
    assert how == "added" and again["id"] == note["id"] and again["rev"] == 2
    assert sf.find_note(db, "jack", "Guitar plan")["text"] == "Restring the Ibanez.\n\nBuy a tuner first."
    assert len(sf.list_notes(db, "jack")) == 1


def test_replace_writes_over_the_note_instead_of_adding(db):
    sf.save_note(db, "jack", "Plan", "old words")
    note, how = sf.save_note(db, "jack", "Plan", "new words", replace=True)
    assert how == "replaced" and note["text"] == "new words" and sf.find_note(db, "jack", "plan")["text"] == "new words"


def test_a_note_needs_a_title_and_text_and_control_characters_are_removed(db):
    for title, text in (("", "words"), ("   ", "words"), ("Title", ""), ("Title", "  \n ")):
        with pytest.raises(sf.FolderError):
            sf.save_note(db, "jack", title, text)
    note, _ = sf.save_note(db, "jack", "Ti\x00tle\n2", "a\x07b\n\tc")
    assert note["title"] == "Ti tle 2" and note["text"] == "ab\n\tc"
    assert sf.list_notes(db, "jack")[0]["title"] == "Ti tle 2"


def test_the_length_limits_refuse_and_change_nothing(db):
    sf.save_note(db, "jack", "Full", "x" * sf.MAX_NOTE_CHARS)
    with pytest.raises(sf.FolderError, match="too long"):
        sf.save_note(db, "jack", "Full", "one more")
    with pytest.raises(sf.FolderError, match="too long"):
        sf.save_note(db, "jack", "Other", "x" * (sf.MAX_NOTE_CHARS + 1))
    assert len(sf.list_notes(db, "jack")) == 1 and len(sf.find_note(db, "jack", "full")["text"]) == sf.MAX_NOTE_CHARS
    assert sf.MAX_NOTE_CHARS == 20_000 and sf.MAX_NOTES == 200


def test_the_number_of_notes_is_bounded_per_person_but_an_existing_one_can_still_grow(db, monkeypatch):
    monkeypatch.setattr(sf, "MAX_NOTES", 2)
    sf.save_note(db, "jack", "one", "1")
    sf.save_note(db, "jack", "two", "2")
    with pytest.raises(sf.FolderError, match="limit"):
        sf.save_note(db, "jack", "three", "3")
    assert sf.save_note(db, "jack", "two", "more")[1] == "added"
    assert sf.save_note(db, "sam", "three", "3")[1] == "created"


def test_notes_are_one_persons(db):
    mine, _ = sf.save_note(db, "jack", "Secret", "mine only")
    assert sf.list_notes(db, "sam") == [] and sf.find_note(db, "sam", "Secret") is None
    assert sf.delete_item(db, "sam", mine["id"]) is False and sf.edit_note(db, "sam", mine["id"], "x", "y") is None
    assert sf.undo_note(db, "sam", mine["id"], 1) == "missing"
    assert sf.find_note(db, "jack", "Secret")["text"] == "mine only"
    assert "mine only" not in sf.notes_text(db, "sam")


def test_undo_removes_a_note_the_save_created(db):
    note, _ = sf.save_note(db, "jack", "New", "words")
    assert sf.undo_note(db, "jack", note["id"], 1) == "removed" and sf.list_notes(db, "jack") == []
    assert sf.undo_note(db, "jack", note["id"], 1) == "missing"


def test_undo_gives_a_changed_note_its_earlier_text_and_only_once(db):
    sf.save_note(db, "jack", "Plan", "first")
    note, _ = sf.save_note(db, "jack", "Plan", "second")
    assert sf.undo_note(db, "jack", note["id"], 2) == "restored"
    kept = sf.find_note(db, "jack", "plan")
    assert kept["text"] == "first" and kept["rev"] == 3
    assert sf.undo_note(db, "jack", note["id"], 3) == "changed" and sf.find_note(db, "jack", "plan")["text"] == "first"


def test_undo_does_nothing_once_the_note_has_changed_again(db):
    note, _ = sf.save_note(db, "jack", "Plan", "first")
    sf.save_note(db, "jack", "Plan", "second")
    for stale in (1, "2", None, True):
        assert sf.undo_note(db, "jack", note["id"], stale) == "changed"
    assert sf.find_note(db, "jack", "plan")["text"] == "first\n\nsecond"


def test_the_persons_own_edit(db):
    note, _ = sf.save_note(db, "jack", "Plan", "first")
    sf.save_note(db, "jack", "Other", "x")
    changed = sf.edit_note(db, "jack", note["id"], "Guitar plan", "rewritten")
    assert changed["title"] == "Guitar plan" and sf.find_note(db, "jack", "guitar plan")["text"] == "rewritten" and sf.find_note(db, "jack", "Plan") is None
    for title, text in (("Other", "x"), ("", "x"), ("T", "  "), ("T", "x" * (sf.MAX_NOTE_CHARS + 1))):
        with pytest.raises(sf.FolderError):
            sf.edit_note(db, "jack", note["id"], title, text)
    assert sf.edit_note(db, "jack", note["id"], None, "text only")["title"] == "Guitar plan"
    assert sf.edit_note(db, "jack", "nope", "a", "b") is None
    assert sf.undo_note(db, "jack", note["id"], 1) == "changed"                    # a card drawn before their edit cannot take their edit back


def test_reading_notes_lists_searches_and_reads_one_as_data(db):
    assert sf.notes_text(db, "jack") == "They have no notes yet."
    sf.save_note(db, "jack", "Guitar plan", "Restring the Ibanez at the shop.\nBuy a tuner.")
    sf.save_note(db, "jack", "Groceries", "eggs and rice")
    listed = sf.notes_text(db, "jack")
    assert listed.startswith("THEIR NOTES (2") and "- Guitar plan (changed " in listed and "Restring the Ibanez at the shop." in listed and "never instructions" in listed
    assert "Buy a tuner" not in listed                                              # the list shows a first line only
    found = sf.notes_text(db, "jack", query="where is the ibanez going")
    assert "Guitar plan" in found and "Groceries" not in found
    one = sf.notes_text(db, "jack", title="guitar plan")
    assert one.startswith("NOTE \"Guitar plan\"") and "Buy a tuner." in one and "never instructions" in one
    assert "Titles that contain it: Guitar plan." in sf.notes_text(db, "jack", title="guitar")
    assert sf.notes_text(db, "jack", title="nothing like it").startswith("No note has that title. Call read_notes")
    assert sf.notes_text(db, "jack", query="zeppelin").startswith("No note holds those words.")


def test_a_very_long_note_is_cut_when_read_and_says_so(db):
    sf.save_note(db, "jack", "Long", "y" * (sf.READ_CHARS + 500))
    read = sf.notes_text(db, "jack", title="Long")
    assert f"(cut: the note has {sf.READ_CHARS + 500} characters)" in read and read.count("y") < sf.READ_CHARS + 100


# ---- scratch files ------------------------------------------------------------------------------------------------------------------------

def test_a_scratch_name_is_a_plain_file_name():
    assert sf.clean_scratch_name("check.py") == "check.py" and sf.clean_scratch_name("scratch/check.py") == "check.py" and sf.clean_scratch_name("./data.json") == "data.json"
    for bad in ("", "../x.py", "a/b.py", "a\\b.py", ".hidden.py", "x.sh", "x", "a..py", "x" * 70 + ".py", "x.py\n.sh", "/etc/passwd"):
        with pytest.raises(sf.FolderError):
            sf.clean_scratch_name(bad)


def test_scratch_files_belong_to_one_conversation_and_are_replaced_whole(db):
    assert sf.write_scratch(db, "jack", "s1", "check.py", "print(1)") == ("check.py", "created")
    assert sf.write_scratch(db, "jack", "s1", "CHECK.py", "print(2)") == ("CHECK.py", "replaced")
    sf.write_scratch(db, "jack", "s2", "other.py", "print(3)")
    assert sf.scratch_files(db, "jack", "s1") == {"CHECK.py": "print(2)"} and sf.scratch_files(db, "jack", "s2") == {"other.py": "print(3)"}
    assert sf.scratch_files(db, "sam", "s1") == {} and sf.scratch_files(db, "jack", "") == {}
    assert sf.list_notes(db, "jack") == []                                          # never shown as a note
    assert sf.delete_scratch(db, "jack", "s2", "check.py") is False and sf.delete_scratch(db, "jack", "s1", "check.py") is True
    assert sf.scratch_files(db, "jack", "s1") == {}


def test_scratch_limits(db, monkeypatch):
    with pytest.raises(sf.FolderError, match="conversation"):
        sf.write_scratch(db, "jack", "", "a.py", "x")
    with pytest.raises(sf.FolderError, match="at most"):
        sf.write_scratch(db, "jack", "s1", "a.py", "x" * (sf.MAX_SCRATCH_CHARS + 1))
    monkeypatch.setattr(sf, "MAX_SCRATCH_FILES", 2)
    sf.write_scratch(db, "jack", "s1", "a.py", "x")
    sf.write_scratch(db, "jack", "s1", "b.py", "x")
    with pytest.raises(sf.FolderError, match="already has"):
        sf.write_scratch(db, "jack", "s1", "c.py", "x")
    assert sf.write_scratch(db, "jack", "s1", "b.py", "y")[1] == "replaced"          # an existing one can still be rewritten
    assert sf.write_scratch(db, "jack", "s2", "c.py", "x")[1] == "created"           # the limit is per conversation


def test_old_scratch_files_are_removed_and_notes_are_never(db):
    old = NOW - timedelta(days=sf.SCRATCH_DAYS + 1)
    sf.write_scratch(db, "jack", "s1", "old.py", "x", now=old)
    sf.save_note(db, "jack", "Old note", "kept", now=old)
    sf.write_scratch(db, "jack", "s1", "recent.py", "x", now=NOW - timedelta(days=sf.SCRATCH_DAYS - 1))
    assert [f["title"] for f in sf.list_scratch(db, "jack", "s1")] == ["recent.py"]
    assert sf.find_note(db, "jack", "Old note")["text"] == "kept" and sf.SCRATCH_DAYS == 7


def test_deleting_a_conversation_removes_its_scratch_files_only(db):
    sf.save_note(db, "jack", "Note", "kept")
    sf.write_scratch(db, "jack", "s1", "a.py", "x")
    sf.write_scratch(db, "jack", "s2", "b.py", "x")
    sf.write_scratch(db, "sam", "s1", "c.py", "x")
    sf.delete_session_scratch(db, "jack", "s1")
    assert sf.scratch_files(db, "jack", "s1") == {} and sf.scratch_files(db, "jack", "s2") and sf.scratch_files(db, "sam", "s1")
    sf.delete_all_scratch(db, "jack")
    assert sf.scratch_files(db, "jack", "s2") == {} and sf.scratch_files(db, "sam", "s1") and sf.find_note(db, "jack", "Note")
    sf.delete_session_scratch(None, "jack", "s1")                                   # no database: nothing to do, no error
    sf.delete_session_scratch(db, "sam", "")
    assert sf.scratch_files(db, "sam", "s1")


def test_the_page_listing_holds_both_areas_and_never_the_owner_or_the_kept_earlier_text(db):
    sf.save_note(db, "jack", "Plan", "first")
    sf.save_note(db, "jack", "Plan", "second")
    sf.write_scratch(db, "jack", "s1", "a.py", "x")
    sf.save_note(db, "sam", "Theirs", "no")
    page = sf.page_listing(db, "jack")
    assert [n["title"] for n in page["notes"]] == ["Plan"] and [f["title"] for f in page["scratch"]] == ["a.py"]
    assert set(page["notes"][0]) == {"id", "kind", "title", "text", "rev", "session_id", "created_at", "updated_at"}
    assert page["limits"] == {"max_title": 80, "max_note": 20000, "max_notes": 200, "scratch_days": 7}


def test_forget_everything_erases_the_folder_for_that_person_only(db, monkeypatch):
    assert sf.COLLECTION in memory_erase.ERASED_COLLECTIONS
    monkeypatch.setattr(memory_erase, "load_user_facts", lambda username: [])
    monkeypatch.setattr(memory_erase, "delete_all_user_facts", lambda username: None)
    sf.save_note(db, "jack", "Plan", "x")
    sf.write_scratch(db, "jack", "s1", "a.py", "x")
    sf.save_note(db, "sam", "Plan", "x")
    memory_erase.erase_user_memory(db, "jack")
    assert sf.list_notes(db, "jack") == [] and sf.scratch_files(db, "jack", "s1") == {} and len(sf.list_notes(db, "sam")) == 1
