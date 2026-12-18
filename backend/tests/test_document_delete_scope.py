"""Deleting a library document must stay inside the library it belongs to (backend/utils/document_purge.py; DELETE /api/documents/{doc_id} in app.py).

The hole (found by a read-only architecture audit, 2026-12-17): the endpoint checked that the caller manages the library NAMED in the request, then loaded the file by id alone and
swept the vector chunks and older files by name with no library in the query. An ingester of library A could delete library B's file by sending its id with affiliate=A.
No database, no model: the real endpoint function runs against a small in-memory stand-in for the database and the file store.
"""
import asyncio
import re
from types import SimpleNamespace

import pytest
from bson import ObjectId
from fastapi import HTTPException

from backend.tests.import_app import import_app
from backend.utils import document_purge as dp
from backend.utils import isolation_kb_utils

app_module = import_app()

DIRECTORY = {
    "alice": {"groups": ["A", "A Ingesters"]},
    "bea": {"groups": ["B", "B Ingesters"]},
    "reader": {"groups": ["A"]},                         # reads A, does not manage it
    "root": {"groups": ["Global_Admins"]},
}


def _get(doc, dotted):
    value = doc
    for part in dotted.split("."):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


def _matches(doc, flt):
    for key, want in flt.items():
        if key == "$and":
            if not all(_matches(doc, part) for part in want):
                return False
        elif key == "$or":
            if not any(_matches(doc, part) for part in want):
                return False
        elif isinstance(want, dict) and "$regex" in want:
            flags = re.IGNORECASE if "i" in want.get("$options", "") else 0
            have = _get(doc, key)
            if not isinstance(have, str) or not re.search(want["$regex"], have, flags):
                return False
        elif _get(doc, key) != want:
            return False
    return True


class Collection:
    def __init__(self, rows):
        self.rows = rows

    def find(self, flt=None):
        return [dict(r) for r in self.rows if _matches(r, flt or {})]

    def delete_many(self, flt):
        gone = [r for r in self.rows if _matches(r, flt)]
        self.rows[:] = [r for r in self.rows if r not in gone]
        return SimpleNamespace(deleted_count=len(gone))


class Store:
    """The file store (GridFS) and the two collections the endpoint sweeps."""

    def __init__(self):
        self.files, self.chunks, self.edges = [], [], []

    def add_file(self, filename, affiliate, **meta):
        oid = ObjectId()
        self.files.append({"_id": oid, "filename": filename, "metadata": ({"affiliate": affiliate} if affiliate else {}) | meta})
        return oid

    def add_chunk(self, source, affiliate, nested=False):
        self.chunks.append({"metadata": {"source": source, "affiliate": affiliate}} if nested else {"source": source, "affiliate": affiliate, "text": "x"})

    def db(self):
        return {"documents": Collection(self.chunks), "fs.files": Collection(self.files)}

    def gridfs(self, _db):
        store = self

        class FS:
            def get(self, oid):
                for row in store.files:
                    if row["_id"] == oid:
                        return SimpleNamespace(filename=row["filename"], metadata=row.get("metadata"), _id=oid)
                raise KeyError(oid)

            def delete(self, oid):
                store.files[:] = [r for r in store.files if r["_id"] != oid]

        return FS()

    def names(self):
        return sorted((r["filename"], (r.get("metadata") or {}).get("affiliate")) for r in self.files)

    def sources(self):
        return sorted(((c.get("source") or c["metadata"]["source"]), (c.get("affiliate") or c["metadata"]["affiliate"])) for c in self.chunks)


@pytest.fixture
def store(monkeypatch):
    s = Store()
    monkeypatch.setattr(app_module, "get_db", s.db)
    monkeypatch.setattr(app_module, "GridFS", s.gridfs)
    monkeypatch.setattr(app_module, "load_directory", lambda: DIRECTORY)
    monkeypatch.setattr(isolation_kb_utils, "load_directory", lambda: DIRECTORY)
    s.edge_calls = []
    monkeypatch.setattr(app_module.graph_db, "delete_source_edges", lambda db, source, affiliate=None: s.edge_calls.append((source, affiliate)) or 0)
    return s


def delete(doc_id, affiliate, who):
    return asyncio.run(app_module.delete_document(str(doc_id), affiliate, {"sub": who}))


def refused(doc_id, affiliate, who):
    with pytest.raises(HTTPException) as caught:
        delete(doc_id, affiliate, who)
    return caught.value.status_code


def two_libraries(store):
    """The same file name in both libraries, with chunks, an older copy and a knowledge-graph edge set in each."""
    mine = store.add_file("handbook.pdf", "A", status="pages")
    theirs = store.add_file("handbook.pdf", "B", status="pages")
    store.add_file("handbook.pdf", "A", status="raw")
    store.add_file("handbook.pdf", "B", status="raw")
    store.add_chunk("handbook.pdf", "A")
    store.add_chunk("handbook.pdf", "B")
    store.add_chunk("handbook.pdf", "B", nested=True)
    return mine, theirs


# ---- a legitimate delete still works, and only touches its own library ----------------------------------------------------------------------------------------------------

def test_a_library_manager_deletes_their_own_document_its_chunks_and_older_copies_and_the_other_librarys_same_name_survives(store):
    mine, theirs = two_libraries(store)
    result = delete(mine, "A", "alice")
    assert result["status"] == "success" and "1 vector fragments" in result["detail"]
    assert store.names() == [("handbook.pdf", "B"), ("handbook.pdf", "B")], "A's file and A's older copy are gone; B's two files are untouched"
    assert store.sources() == [("handbook.pdf", "B"), ("handbook.pdf", "B")], "only A's chunk went, including B's chunk of the same name"
    assert {a for _, a in store.edge_calls} == {"A"}, "the knowledge-graph edges are cleared for A only"


def test_chunks_stored_with_the_library_under_metadata_are_swept_too(store):
    mine = store.add_file("notes.pdf", "A")
    store.add_chunk("notes.pdf", "A", nested=True)
    delete(mine, "A", "alice")
    assert store.sources() == [] and store.names() == []


def test_a_browser_copy_suffix_still_sweeps_the_base_name_inside_the_library(store):
    copy = store.add_file("jack facts (1).pdf", "A")
    store.add_file("jack facts.pdf", "A")
    store.add_chunk("jack facts.pdf", "A")
    store.add_chunk("jack facts.pdf", "B")
    delete(copy, "A", "alice")
    assert store.names() == [] and store.sources() == [("jack facts.pdf", "B")]


# ---- the hole: a file id from another library ------------------------------------------------------------------------------------------------------------------------------

def test_an_ingester_of_one_library_cannot_delete_another_librarys_file_by_its_id(store):
    mine, theirs = two_libraries(store)
    before = (store.names(), store.sources())
    assert refused(theirs, "A", "alice") == 404, "the same answer as for an id that does not exist"
    assert (store.names(), store.sources()) == before, "nothing was deleted: not the file, not a chunk, not an older copy"
    assert store.edge_calls == []


def test_naming_the_other_library_does_not_help_without_managing_it(store):
    _, theirs = two_libraries(store)
    before = (store.names(), store.sources())
    assert refused(theirs, "B", "alice") == 403 and (store.names(), store.sources()) == before
    assert refused(theirs, "B", "reader") == 403, "reading a library is not managing it"


def test_a_global_admin_must_name_the_files_own_library_too(store):
    mine, theirs = two_libraries(store)
    before = (store.names(), store.sources())
    assert refused(theirs, "A", "root") == 404 and (store.names(), store.sources()) == before
    delete(theirs, "B", "root")
    assert store.names() == [("handbook.pdf", "A"), ("handbook.pdf", "A")], "named correctly, the admin's delete removes B's file and B's older copy and leaves A's"


def test_an_id_that_does_not_exist_is_the_same_404(store):
    two_libraries(store)
    assert refused(ObjectId(), "A", "alice") == 404 and refused("not-an-id", "A", "alice") == 404


# ---- documents with no ownership metadata -----------------------------------------------------------------------------------------------------------------------------------

def test_a_file_that_names_no_library_can_be_deleted_only_by_a_global_admin_and_only_within_the_named_library(store):
    old = store.add_file("old-upload.pdf", None)
    store.add_chunk("old-upload.pdf", "A")
    store.add_chunk("old-upload.pdf", "B")
    assert refused(old, "A", "alice") == 404 and len(store.files) == 1 and len(store.chunks) == 2, "a manager cannot claim it"
    delete(old, "A", "root")
    assert store.files == [] and store.sources() == [("old-upload.pdf", "B")], "the admin's delete is still scoped to the library they named"


def test_a_file_with_an_empty_or_odd_library_field_is_treated_as_unowned(store):
    for odd in ("", None, 0):
        oid = ObjectId()
        store.files.append({"_id": oid, "filename": "odd.pdf", "metadata": {"affiliate": odd}})
        assert refused(oid, "A", "alice") == 404
    store.files.append({"_id": (nometa := ObjectId()), "filename": "bare.pdf"})
    assert refused(nometa, "A", "alice") == 404


# ---- the rule and the queries on their own -----------------------------------------------------------------------------------------------------------------------------------

def test_the_ownership_rule():
    assert dp.owns({"affiliate": "A"}, "A") and not dp.owns({"affiliate": "B"}, "A") and not dp.owns({"affiliate": "B"}, "A", is_admin=True)
    assert not dp.owns({}, "A") and not dp.owns(None, "A") and dp.owns({}, "A", is_admin=True) and dp.owns(None, "A", is_admin=True)
    assert not dp.owns({"affiliate": "A"}, "") and not dp.owns({"affiliate": "A"}, "A2")


def test_every_query_the_delete_runs_names_the_library_and_a_file_name_cannot_widen_it():
    query = dp.vector_query("a.pdf", "a.pdf", "A")
    assert query["$and"][0] == {"$or": [{"affiliate": "A"}, {"metadata.affiliate": "A"}]}
    assert dp.orphan_query("a.pdf", "A") == {"filename": "a.pdf", "metadata.affiliate": "A"}
    nasty = dp.vector_query(".*", ".*", "A")                 # a name made of regex symbols is escaped, never a wildcard
    patterns = [c[key]["$regex"] for c in nasty["$and"][1]["$or"] for key in c if isinstance(c[key], dict)]
    assert patterns and all(pattern == "(^|[\\\\/])" + re.escape(".*") + "$" for pattern in patterns)
    assert dp.base_name("jack facts (1).pdf") == "jack facts.pdf" and dp.base_name("report - Copy.pdf") == "report.pdf" and dp.base_name(None) == ""


# ---- review findings on PR 227: names that only look alike, and chat photos ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name, base", [
    ("jack facts (1).pdf", "jack facts.pdf"), ("jack facts - Copy.pdf", "jack facts.pdf"), ("report - Copy (2).pdf", "report.pdf"), ("a_copy.txt", "a.txt"), ("x(1).pdf", "x.pdf"), ("noext - copy", "noext"),
    ("copyright.pdf", "copyright.pdf"), ("photocopy.pdf", "photocopy.pdf"), ("my copy of notes.pdf", "my copy of notes.pdf"), ("copy.pdf", "copy.pdf"), ("", ""),
    ("(1).pdf", "(1).pdf"), (" - Copy.pdf", " - Copy.pdf"),          # nothing would be left of the name, so it is kept as it is
])
def test_only_a_copy_marker_at_the_end_of_the_name_is_taken_off(name, base):
    assert dp.base_name(name) == base


def test_deleting_copyright_does_not_touch_right_pdf_and_its_chunks(store):
    mine = store.add_file("copyright.pdf", "A", status="pages")
    store.add_file("right.pdf", "A", status="pages")
    store.add_chunk("copyright.pdf", "A")
    store.add_chunk("right.pdf", "A")
    delete(mine, "A", "alice")
    assert store.names() == [("right.pdf", "A")] and store.sources() == [("right.pdf", "A")] and ("right.pdf", "A") not in store.edge_calls
    assert [source for source, _ in store.edge_calls] == ["copyright.pdf"], "only the knowledge-graph edges of the file itself went"


def test_deleting_notes_pdf_does_not_sweep_meeting_notes_or_classnotes(store):
    mine = store.add_file("notes.pdf", "A", status="pages")
    for source in ("notes.pdf", "uploads/notes.pdf", "C:\\uploads\\notes.pdf", "meeting-notes.pdf", "classnotes.pdf", "notes.pdf.bak"):
        store.add_chunk(source, "A")
        store.add_chunk(source, "A", nested=True)
    delete(mine, "A", "alice")
    assert sorted(set(source for source, _ in store.sources())) == ["classnotes.pdf", "meeting-notes.pdf", "notes.pdf.bak"], "the file's own chunks, with or without a folder in front, went; look-alikes stayed"
    assert len(store.chunks) == 6


def test_a_chat_photo_is_not_a_library_document_even_for_a_global_admin(store):
    photo = store.add_file("holiday.jpg", None, kind="chat_attachment", username="alice")
    store.add_chunk("holiday.jpg", "A")
    assert refused(photo, "A", "root") == 404 and refused(photo, "A", "alice") == 404
    assert len(store.files) == 1 and len(store.chunks) == 1, "nothing was deleted"
    assert not dp.owns({"kind": "chat_attachment"}, "A", is_admin=True) and not dp.owns({"kind": "chat_attachment", "affiliate": "A"}, "A")
