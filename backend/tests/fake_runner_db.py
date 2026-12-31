"""A small in-memory stand-in for the database, with just the operations the runner's job queue uses (backend/utils/runner_jobs.py): equality and a few comparison filters, $set and $unset, upsert,
and an atomic find-one-and-update with a sort. Shared by the queue's tests and the end-to-end test.
One lock for each collection makes every operation one step, as in Mongo: some tests press and report from a second thread."""
import copy
import functools
import threading
from typing import Any, Dict, List, Optional


def _matches(doc: Dict[str, Any], flt: Optional[Dict[str, Any]]) -> bool:
    for key, want in (flt or {}).items():
        have = doc.get(key)
        if isinstance(want, dict) and any(str(k).startswith("$") for k in want):
            for op, arg in want.items():
                if op == "$in" and have not in arg:
                    return False
                if op == "$gt" and not (have is not None and have > arg):
                    return False
                if op == "$gte" and not (have is not None and have >= arg):
                    return False
                if op == "$lt" and not (have is not None and have < arg):
                    return False
                if op == "$lte" and not (have is not None and have <= arg):
                    return False
                if op == "$ne" and have == arg:
                    return False
                if op == "$exists" and (key in doc) != bool(arg):
                    return False
        elif have != want:
            return False
    return True


def _apply(doc: Dict[str, Any], update: Dict[str, Any]) -> None:
    for key, value in (update.get("$set") or {}).items():
        doc[key] = copy.deepcopy(value)
    for key, value in (update.get("$inc") or {}).items():
        doc[key] = (doc.get(key) or 0) + value
    for key in (update.get("$unset") or {}):
        doc.pop(key, None)
    for key, value in (update.get("$addToSet") or {}).items():
        items = value["$each"] if isinstance(value, dict) and "$each" in value else [value]
        have = list(doc.get(key) or [])
        doc[key] = [*have, *(copy.deepcopy(item) for item in dict.fromkeys(items) if item not in have)]
    for key, value in (update.get("$push") or {}).items():
        items = value["$each"] if isinstance(value, dict) and "$each" in value else [value]
        doc[key] = [*(doc.get(key) or []), *copy.deepcopy(items)]
        if isinstance(value, dict) and isinstance(value.get("$slice"), int) and value["$slice"] < 0:
            doc[key] = doc[key][value["$slice"]:]


class FakeCursor(list):
    """A list that also answers the cursor calls the job queue makes: sort(field, direction) and limit(n)."""

    def sort(self, key: Any, direction: int = 1) -> "FakeCursor":
        pairs = [(key, direction)] if isinstance(key, str) else list(key)
        for field, way in reversed(pairs):
            list.sort(self, key=lambda d: (d.get(field) is None, d.get(field)), reverse=way < 0)
        return self

    def limit(self, n: int) -> "FakeCursor":
        return FakeCursor(self[:n])


def _one_step(method):
    @functools.wraps(method)
    def held(self, *args: Any, **kwargs: Any) -> Any:
        with self._lock:
            return method(self, *args, **kwargs)
    return held


class FakeCollection:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.docs: Dict[Any, Dict[str, Any]] = {}
        self._inserted = 0

    @_one_step
    def insert_one(self, doc: Dict[str, Any]) -> None:
        doc = copy.deepcopy(doc)
        self._inserted += 1
        doc.setdefault("_id", f"inserted-{self._inserted}")             # as Mongo does when none is given: never an id that a deleted document had or that is held now
        if doc["_id"] in self.docs:
            from pymongo.errors import DuplicateKeyError

            raise DuplicateKeyError("duplicate _id")
        self.docs[doc["_id"]] = doc

    @_one_step
    def find(self, flt: Optional[Dict[str, Any]] = None, projection: Any = None) -> List[Dict[str, Any]]:
        return FakeCursor(copy.deepcopy(d) for d in list(self.docs.values()) if _matches(d, flt))

    def find_one(self, flt: Optional[Dict[str, Any]] = None, projection: Any = None) -> Optional[Dict[str, Any]]:
        found = self.find(flt)
        return found[0] if found else None

    def count_documents(self, flt: Optional[Dict[str, Any]] = None) -> int:
        return len(self.find(flt))

    def _first(self, flt: Dict[str, Any], sort: Any) -> Optional[Dict[str, Any]]:
        live = [d for d in list(self.docs.values()) if _matches(d, flt)]
        for field, direction in reversed(sort or []):
            live.sort(key=lambda d: (d.get(field) is None, d.get(field)), reverse=direction < 0)
        return live[0] if live else None

    @_one_step
    def update_one(self, flt: Dict[str, Any], update: Dict[str, Any], upsert: bool = False) -> Any:
        doc = self._first(flt, None)
        inserted = False
        if doc is None and upsert:
            # As Mongo does: the new document starts with the filter's plain equality fields, and gets an _id when the filter has none.
            doc = {key: copy.deepcopy(value) for key, value in flt.items() if not key.startswith("$") and not isinstance(value, dict)}
            self._inserted += 1
            doc.setdefault("_id", f"upserted-{self._inserted}")             # a counter, not len(docs): a deleted document's id must never be handed out again
            self.docs[doc["_id"]] = doc
            inserted = True
        if doc is None:
            return type("R", (), {"matched_count": 0, "modified_count": 0})()
        if inserted:
            for key, value in (update.get("$setOnInsert") or {}).items():
                doc[key] = copy.deepcopy(value)
        _apply(doc, update)
        return type("R", (), {"matched_count": 1, "modified_count": 1})()

    @_one_step
    def replace_one(self, flt: Dict[str, Any], replacement: Dict[str, Any]) -> Any:
        doc = self._first(flt, None)
        if doc is None:
            return type("R", (), {"matched_count": 0, "modified_count": 0})()
        kept = doc["_id"]
        doc.clear()
        doc.update(copy.deepcopy(replacement))
        doc["_id"] = kept
        return type("R", (), {"matched_count": 1, "modified_count": 1})()

    @_one_step
    def update_many(self, flt: Dict[str, Any], update: Dict[str, Any]) -> Any:
        found = [d for d in list(self.docs.values()) if _matches(d, flt)]
        for doc in found:
            _apply(doc, update)
        return type("R", (), {"matched_count": len(found), "modified_count": len(found)})()

    def insert_many(self, docs: List[Dict[str, Any]]) -> None:
        for doc in docs:
            self.insert_one(doc)

    @_one_step
    def find_one_and_update(self, flt: Dict[str, Any], update: Dict[str, Any], sort: Any = None, return_document: Any = False) -> Optional[Dict[str, Any]]:
        doc = self._first(flt, sort)
        if doc is None:
            return None
        before = copy.deepcopy(doc)
        _apply(doc, update)
        return copy.deepcopy(doc) if return_document else before

    @_one_step
    def delete_one(self, flt: Optional[Dict[str, Any]] = None) -> Any:
        for key in [k for k, d in self.docs.items() if _matches(d, flt)][:1]:
            del self.docs[key]
            return type("R", (), {"deleted_count": 1})()
        return type("R", (), {"deleted_count": 0})()

    @_one_step
    def delete_many(self, flt: Optional[Dict[str, Any]] = None) -> None:
        for key in [k for k, d in self.docs.items() if _matches(d, flt)]:
            del self.docs[key]

    def create_index(self, *args: Any, **kwargs: Any) -> None:
        return None


class FakeDB:
    def __init__(self) -> None:
        self.collections: Dict[str, FakeCollection] = {}

    def __getitem__(self, name: str) -> FakeCollection:
        return self.collections.setdefault(name, FakeCollection())
