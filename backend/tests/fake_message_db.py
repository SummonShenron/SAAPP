"""An in-memory stand-in for the two collections conversations live in, with the parts of MongoDB the storage code relies on: array slices and sizes in reads and pipelines, conditional updates, and a unique index that refuses a position.

Operators it does not know raise, so a new query cannot pass by being ignored.
"""
import copy
from typing import Any, Dict, List, Optional

from pymongo.errors import BulkWriteError

_MISSING = object()


def _get(doc: Dict[str, Any], dotted: str) -> Any:
    value: Any = doc
    for part in dotted.split("."):
        if not isinstance(value, dict) or part not in value:
            return _MISSING
        value = value[part]
    return value


def _matches(doc: Dict[str, Any], query: Dict[str, Any]) -> bool:
    for field, wanted in query.items():
        value = _get(doc, field)
        if isinstance(wanted, dict) and wanted and all(str(k).startswith("$") for k in wanted):
            for op, operand in wanted.items():
                if op == "$ne":
                    ok = value is _MISSING or value != operand
                elif op == "$exists":
                    ok = (value is not _MISSING) == operand
                elif op == "$size":
                    ok = isinstance(value, list) and len(value) == operand
                elif op == "$gte":
                    ok = value is not _MISSING and value >= operand
                elif op == "$lt":
                    ok = value is not _MISSING and value < operand
                else:
                    raise NotImplementedError(op)
                if not ok:
                    return False
        elif value is _MISSING or value != wanted:
            return False
    return True


def _evaluate(doc: Dict[str, Any], expression: Any) -> Any:
    if isinstance(expression, str) and expression.startswith("$"):
        value = _get(doc, expression[1:])
        return None if value is _MISSING else value
    if isinstance(expression, list):
        return [_evaluate(doc, item) for item in expression]
    if not isinstance(expression, dict):
        return expression
    (op, args), = expression.items()
    if op == "$ifNull":
        first = _evaluate(doc, args[0])
        return _evaluate(doc, args[1]) if first is None else first
    if op == "$size":
        return len(_evaluate(doc, args))
    if op == "$slice":
        array, count = _evaluate(doc, args[0]), args[1]
        return array[count:] if count < 0 else array[:count]
    if op == "$eq":
        return _evaluate(doc, args[0]) == _evaluate(doc, args[1])
    if op == "$cond":
        return _evaluate(doc, args[1]) if _evaluate(doc, args[0]) else _evaluate(doc, args[2])
    raise NotImplementedError(op)


def _project(doc: Dict[str, Any], projection: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not projection:
        return copy.deepcopy(doc)
    included = {k: v for k, v in projection.items() if k != "_id"}
    slices = {k: v["$slice"] for k, v in included.items() if isinstance(v, dict)}
    names = [k for k, v in included.items() if v == 1]
    if not names and not slices:
        out = {k: v for k, v in doc.items()} if projection.get("_id") != 1 else {"_id": doc.get("_id", 1)}
    elif slices and not names:      # a $slice alone keeps the other fields
        out = dict(doc)
    else:
        out = {}
        for name in names:
            head, _, rest = name.partition(".")
            if head not in doc:
                continue
            if not rest:
                out[head] = doc[head]
            elif isinstance(doc[head], list):      # two fields of the same array (messages.type and messages.content) are merged, as MongoDB does
                merged = out.get(head) or [{} for _ in doc[head]]
                out[head] = [{**kept, **({rest: item[rest]} if rest in item else {})} for kept, item in zip(merged, doc[head])]
            elif rest in doc[head]:
                out.setdefault(head, {})[rest] = doc[head][rest]
    for name, spec in slices.items():
        if name in doc:
            out[name] = doc[name][spec:] if isinstance(spec, int) else doc[name][spec[0]:spec[0] + spec[1]]
    if projection.get("_id") == 0:
        out.pop("_id", None)
    return copy.deepcopy(out)


class _Cursor:
    def __init__(self, rows: List[Dict[str, Any]], projection):
        self.rows, self.projection = rows, projection

    def sort(self, key, direction):
        self.rows.sort(key=lambda d: d.get(key, 0), reverse=direction < 0)
        return self

    def skip(self, n):
        del self.rows[:n]
        return self

    def limit(self, n):
        del self.rows[n:]
        return self

    def __iter__(self):
        return iter([_project(row, self.projection) for row in self.rows])


class _Result:
    def __init__(self, matched=0, deleted=0):
        self.matched_count, self.deleted_count = matched, deleted


class Collection:
    def __init__(self):
        self.docs: List[Dict[str, Any]] = []
        self.unique: List[List[str]] = []
        self.reads: List[tuple] = []        # (what, the query or pipeline, the projection)
        self.before_insert = None           # a test's hook: runs once, as another server would, just before the next insert

    def create_index(self, keys, unique=False, **_):
        if unique:
            self.unique.append([name for name, _direction in keys])

    def find(self, query=None, projection=None):
        self.reads.append(("find", query, projection))
        return _Cursor([d for d in self.docs if _matches(d, query or {})], projection)

    def find_one(self, query, projection=None, sort=None):
        self.reads.append(("find_one", query, projection))
        matching = [d for d in self.docs if _matches(d, query)]
        for key, direction in reversed(sort or []):
            matching.sort(key=lambda d: d.get(key, 0), reverse=direction < 0)
        return None if not matching else _project(matching[0], projection)

    def aggregate(self, pipeline):
        self.reads.append(("aggregate", pipeline, None))
        rows = list(self.docs)
        for stage in pipeline:
            (name, spec), = stage.items()
            if name == "$match":
                rows = [d for d in rows if _matches(d, spec)]
            elif name == "$project":
                shaped = []
                for doc in rows:
                    out = {}
                    for field, how in spec.items():
                        if field == "_id":
                            continue
                        if how == 1:
                            if field in doc:
                                out[field] = doc[field]
                        else:
                            out[field] = _evaluate(doc, how)
                    shaped.append(copy.deepcopy(out))
                rows = shaped
            else:
                raise NotImplementedError(name)
        return iter(rows)

    def count_documents(self, query):
        return sum(1 for d in self.docs if _matches(d, query))

    def insert_many(self, documents, ordered=True):
        if self.before_insert is not None:
            hook, self.before_insert = self.before_insert, None
            hook()
        for done, document in enumerate(documents):
            for fields in self.unique:
                if any(all(d.get(f) == document.get(f) for f in fields) for d in self.docs):
                    raise BulkWriteError({"writeErrors": [{"code": 11000, "index": done}], "nInserted": done})
            self.docs.append(copy.deepcopy(document))

    def update_one(self, query, update, upsert=False):
        unknown = set(update) - {"$set", "$setOnInsert", "$push", "$unset"}
        if unknown:
            raise NotImplementedError(unknown)
        target = next((d for d in self.docs if _matches(d, query)), None)
        matched = 0 if target is None else 1
        if target is None:
            if not upsert:
                return _Result()
            target = {k: v for k, v in query.items() if not isinstance(v, dict)}
            target.update(copy.deepcopy(update.get("$setOnInsert", {})))
            self.docs.append(target)
        target.update(copy.deepcopy(update.get("$set", {})))
        for field in update.get("$unset", {}):
            target.pop(field, None)
        for field, spec in update.get("$push", {}).items():
            target.setdefault(field, []).extend(copy.deepcopy(spec["$each"]))
            if "$slice" in spec:      # keeps the first n (or the last n when negative), after the new items are added
                keep = spec["$slice"]
                target[field] = target[field][:keep] if keep >= 0 else target[field][keep:]
        return _Result(matched=matched)

    def delete_one(self, query):
        found = next((d for d in self.docs if _matches(d, query)), None)
        if found is not None:
            self.docs.remove(found)
        return _Result(deleted=0 if found is None else 1)

    def delete_many(self, query):
        kept = [d for d in self.docs if not _matches(d, query)]
        removed = len(self.docs) - len(kept)
        self.docs[:] = kept
        return _Result(deleted=removed)


class FakeMessageDB:
    def __init__(self):
        self.collections: Dict[str, Collection] = {}

    def __getitem__(self, name):
        return self.collections.setdefault(name, Collection())
