"""One note from past conversations at a time on the Memory page (backend/utils/memory_notes.py): listed newest first and searchable, and deleted for good, with every archived original it was merged from.
The merged notes here are made by the real tidying code; only the database, the embedding store and the summarizing model are stand-ins."""
import asyncio
import pathlib
import re
from types import SimpleNamespace

import pytest
from bson import ObjectId
from fastapi import HTTPException

from backend.services import memory_compaction as mc
from backend.services import memory_search as ms
from backend.tests.import_app import import_app
from backend.utils import memory_maintenance as mm
from backend.utils import memory_notes as mn

app_module = import_app()
ME, OTHER = "me@example.com", "other@example.com"
ROOT = pathlib.Path(__file__).resolve().parents[2]


def _matches(doc, query):
    for key, want in query.items():
        have = doc.get(key)
        if isinstance(want, dict):
            for op, arg in want.items():
                if op == "$in" and have not in arg:
                    return False
                if op == "$nin" and have in arg:
                    return False
                if op == "$ne" and have == arg:
                    return False
                if op == "$exists" and (key in doc) != arg:
                    return False
                if op == "$regex" and not re.search(arg, str(have or ""), re.IGNORECASE if want.get("$options") == "i" else 0):
                    return False
        elif have != want:
            return False
    return True


class Cursor(list):
    def sort(self, keys):
        for key, direction in reversed(keys):
            super().sort(key=lambda d: str(d.get(key) or ""), reverse=direction < 0)
        return self

    def skip(self, n):
        return Cursor(self[n:])

    def limit(self, n):
        return Cursor(self[:n])


class Collection:
    def __init__(self):
        self.docs = []
        self.projections = []

    def insert_one(self, doc):
        self.docs.append({"_id": ObjectId(), **doc})

    def find(self, query=None, projection=None):
        self.projections.append(projection)
        return Cursor(dict(d) for d in self.docs if _matches(d, query or {}))

    def find_one(self, query, projection=None):
        return next(iter(self.find(query, projection)), None)

    def count_documents(self, query):
        return len(self.find(query))

    def update_one(self, query, update, upsert=False):
        found = next((d for d in self.docs if _matches(d, query)), None)          # as MongoDB does: $set applies to a found row and to a new one, $setOnInsert only to a new one
        if found is not None:
            found.update(update.get("$set", {}))
        elif upsert:
            self.docs.append({**{k: v for k, v in query.items()}, **update.get("$setOnInsert", {}), **update.get("$set", {})})

    def update_many(self, query, update):
        for doc in self.docs:
            if _matches(doc, query):
                doc.update(update.get("$set", {}))

    def delete_one(self, query):
        gone = next((d for d in self.docs if _matches(d, query)), None)
        if gone is not None:
            self.docs.remove(gone)

    def delete_many(self, query):
        before = len(self.docs)
        self.docs = [d for d in self.docs if not _matches(d, query)]
        return SimpleNamespace(deleted_count=before - len(self.docs))


class DB:
    def __init__(self):
        self.collections = {}

    def __getitem__(self, name):
        return self.collections.setdefault(name, Collection())


class Store:
    """The embedding store: keeps what it is given the way the Atlas one does (text, embedding and the metadata, side by side)."""

    def __init__(self, db):
        self.db = db

    def add_texts(self, texts, metadatas):
        for text, metadata in zip(texts, metadatas):
            self.db[ms.USER_MEMORY_COLLECTION].insert_one({"text": text, "embedding": [1.0, 0.0], **metadata})


def _note(db, who, text, day, **more):
    Store(db).add_texts([text], [{"username": who, "source_type": "conversation_turn", "source_ref": None, "created_at": f"2026-10-{day:02d}T10:00:00+00:00", **more}])
    return str(db[ms.USER_MEMORY_COLLECTION].docs[-1]["_id"])


def _texts(db, name=ms.USER_MEMORY_COLLECTION):
    return sorted(d["text"] for d in db[name].docs)


def test_their_own_notes_newest_first_a_page_at_a_time_and_searchable():
    db = DB()
    for day in range(1, 36):
        _note(db, ME, f"note {day:02d}", (day % 28) + 1 if day > 28 else day)
    _note(db, OTHER, "someone else's note about writing", 28)
    writing = _note(db, ME, "Is writing a story (draft).", 30, stale=True)

    first = mn.list_notes(db, ME)
    assert first["total"] == 36 and len(first["notes"]) == mn.PAGE_SIZE and first["notes"][0]["id"] == writing
    assert [n["created_at"] for n in first["notes"]] == sorted((n["created_at"] for n in first["notes"]), reverse=True)
    assert set(first["notes"][0]) == {"id", "text", "created_at", "latest_at", "merged", "set_aside"} and first["notes"][0]["set_aside"] is True
    rest = mn.list_notes(db, ME, offset=mn.PAGE_SIZE)
    assert len(rest["notes"]) == 6 and not {n["id"] for n in rest["notes"]} & {n["id"] for n in first["notes"]}

    found = mn.list_notes(db, ME, search="  WRITING ")
    assert found["total"] == 1 and found["notes"][0]["id"] == writing          # never the other person's
    assert mn.list_notes(db, ME, search="(draft).")["total"] == 1 and mn.list_notes(db, ME, search=".*")["total"] == 0          # words, not a pattern
    assert len(mn.list_notes(db, ME, limit=10_000)["notes"]) == 36 and len(mn.list_notes(db, ME, limit=0)["notes"]) == 1
    assert all(p is None or "embedding" not in p for p in db[ms.USER_MEMORY_COLLECTION].projections)
    assert mn.list_notes(None, ME) == {"notes": [], "total": 0} == mn.list_notes(db, "")


def test_one_note_is_deleted_and_only_by_its_owner():
    db = DB()
    mine, keep, theirs = _note(db, ME, "wrong", 1), _note(db, ME, "right", 2), _note(db, OTHER, "theirs", 3)
    assert mn.delete_note(db, ME, theirs) is False and mn.delete_note(db, ME, str(ObjectId())) is False and mn.delete_note(db, ME, "") is False
    assert _texts(db) == ["right", "theirs", "wrong"]
    assert mn.delete_note(db, ME, mine) is True and _texts(db) == ["right", "theirs"]
    assert mn.delete_note(db, ME, mine) is False and keep


@pytest.fixture()
def tidied(monkeypatch):
    """Four notes merged in pairs, then the two summaries merged again, by the real tidying code."""
    db = DB()
    groups = {"alpha": ["alpha one", "alpha two"], "beta": ["beta one", "beta two"]}

    async def summarize(cluster):
        return {"summary": " + ".join(c["text"] for c in cluster), "facts": []}

    monkeypatch.setattr(mc, "_summarize_cluster", summarize)
    monkeypatch.setattr(mc, "log_compaction_event", lambda *a, **k: None)
    monkeypatch.setattr(mc, "_cluster_chunks", lambda chunks, threshold: [[c for c in chunks if c["text"].startswith(name)] for name in groups if any(c["text"].startswith(name) for c in chunks)])
    day = 1
    for texts in groups.values():
        for text in texts:
            _note(db, ME, text, day)
            day += 1
    _note(db, OTHER, "theirs", 9)
    assert asyncio.run(mc.compact_user_memory(db, Store(db), ME))["status"] == "completed"
    tier_one = _texts(db)
    monkeypatch.setattr(mc, "_cluster_chunks", lambda chunks, threshold: [list(chunks)])
    assert asyncio.run(mc.compact_meta_memory(db, Store(db), ME))["status"] == "completed"
    return db, tier_one


def test_deleting_a_merged_note_leaves_nothing_an_undo_could_bring_back(tidied):
    db, tier_one = tidied
    assert tier_one == ["alpha one + alpha two", "beta one + beta two", "theirs"]
    top = mn.list_notes(db, ME)["notes"]
    assert len(top) == 1 and top[0]["merged"] is True
    assert len(db[ms.CHUNK_ARCHIVE_COLLECTION].docs) == 6          # four originals and the two summaries they became
    runs = [doc["run_id"] for doc in db[ms.CHUNK_ARCHIVE_COLLECTION].docs]

    assert mn.delete_note(db, ME, top[0]["id"]) is True
    assert _texts(db) == ["theirs"] and db[ms.CHUNK_ARCHIVE_COLLECTION].docs == []
    for run in dict.fromkeys(runs):
        mm.restore_run(db, run, "2026-12-13T00:00:00+00:00")
    assert _texts(db) == ["theirs"]


def test_deleting_one_merged_note_leaves_the_other_merges_originals(tidied):
    db, _ = tidied
    chunks, archive = db[ms.USER_MEMORY_COLLECTION], db[ms.CHUNK_ARCHIVE_COLLECTION]
    alpha = next(d for d in archive.docs if d["text"] == "alpha one + alpha two")
    mm.restore_run(db, alpha["run_id"], "2026-12-13T00:00:00+00:00")          # undo the second merge: both first summaries are live again
    assert _texts(db) == ["alpha one + alpha two", "beta one + beta two", "theirs"]
    assert mn.delete_note(db, ME, str(next(d["_id"] for d in chunks.docs if d["text"] == "alpha one + alpha two"))) is True
    assert _texts(db) == ["beta one + beta two", "theirs"]
    assert _texts(db, ms.CHUNK_ARCHIVE_COLLECTION) == ["beta one", "beta one + beta two", "beta two"]          # its originals and its own restored copy went; beta's stay


def test_a_delete_that_fails_half_way_leaves_the_note_to_try_again(tidied, monkeypatch):
    db, _ = tidied
    note = mn.list_notes(db, ME)["notes"][0]["id"]

    def down(query):
        raise RuntimeError("database down")

    monkeypatch.setattr(db[ms.CHUNK_ARCHIVE_COLLECTION], "delete_many", down)
    with pytest.raises(RuntimeError):
        mn.delete_note(db, ME, note)
    assert mn.list_notes(db, ME)["total"] == 1


def test_the_routes_serve_the_persons_own_notes_and_say_when_there_is_no_such_note(monkeypatch):
    db = DB()
    mine, theirs = _note(db, ME, "wrong", 1), _note(db, OTHER, "theirs", 2)
    monkeypatch.setattr(app_module, "get_db", lambda: db)
    user = {"sub": ME}
    assert [n["id"] for n in asyncio.run(app_module.list_memory_notes(search="", offset=0, current_user=user))["notes"]] == [mine]
    with pytest.raises(HTTPException) as refused:
        asyncio.run(app_module.delete_memory_note(theirs, current_user=user))
    assert refused.value.status_code == 404 and _texts(db) == ["theirs", "wrong"]
    assert asyncio.run(app_module.delete_memory_note(mine, current_user=user)) == {"status": "deleted", "id": mine}


def test_deleting_is_for_members_and_the_page_calls_the_routes_the_server_serves():
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    route = app[app.index('@app.delete("/api/memory/notes/{note_id}")'):].split("\n", 2)[1]
    assert "Depends(get_member_user)" in route
    api = (ROOT / "local/src/api.ts").read_text(encoding="utf-8")
    assert "fetch(`${BASE_URL}/api/memory/notes?${query}`" in api and "fetch(`${BASE_URL}/api/memory/notes/${encodeURIComponent(noteId)}`" in api
    assert "<MemoryNotes onDeleted=" in (ROOT / "local/src/pages/Memory.tsx").read_text(encoding="utf-8")


def test_a_page_has_a_ceiling_and_the_route_passes_on_where_to_start(monkeypatch):
    db = DB()
    for number in range(mn.MAX_PAGE + 5):
        _note(db, ME, f"note {number:03d}", (number % 28) + 1)
    assert len(mn.list_notes(db, ME, limit=10_000)["notes"]) == mn.MAX_PAGE
    monkeypatch.setattr(app_module, "get_db", lambda: db)
    second = asyncio.run(app_module.list_memory_notes(search="", offset=mn.PAGE_SIZE, current_user={"sub": ME}))
    assert [n["id"] for n in second["notes"]] == [n["id"] for n in mn.list_notes(db, ME, offset=mn.PAGE_SIZE)["notes"]]
    assert second["notes"][0]["id"] != mn.list_notes(db, ME)["notes"][0]["id"]
