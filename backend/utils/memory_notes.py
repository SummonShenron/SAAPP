"""The notes from past conversations, one at a time, for the Memory page: list them (searchable, newest first) and permanently delete one.

WHY (2026-12-13). Recall searches these notes on every message, and a wrong one ("is writing a story", about a film they were watching) could only be removed with Clear All, which forgets everything else too.

A note that tidying made out of several (backend/services/memory_compaction.py) has the originals kept in the archive so the merge can be undone. Deleting it deletes those originals as well, all the way down
(a merge of merges), so what was deleted cannot be brought back by an undo. Saved facts and the chats themselves are separate and are not touched. No note text is ever logged."""
import logging
import re
from typing import Any, Dict, List, Optional

from backend.services.memory_search import CHUNK_ARCHIVE_COLLECTION, USER_MEMORY_COLLECTION, mongo_ids
from backend.utils.guest_names import is_guest

logger = logging.getLogger("SASS Logger")

PAGE_SIZE = 30
MAX_PAGE = 100
SEARCH_MAX_CHARS = 100
# How a merged note's source_ref ends: the cluster its originals were archived under.
_CLUSTER_RE = re.compile(r"#([0-9a-f]{12})$")
_SHOWN_FIELDS = {"text": 1, "created_at": 1, "latest_at": 1, "source_type": 1, "stale": 1}          # never the embedding
_MERGED_TYPES = ("compacted_summary", "compacted_meta_summary")


def list_notes(db: Any, username: str, search: str = "", offset: int = 0, limit: int = PAGE_SIZE) -> Dict[str, Any]:
    """{"notes": [{id, text, created_at, latest_at, merged, set_aside}], "total": how many match}, newest first. Blocking. Empty without a database."""
    if db is None or not username or is_guest(username):
        return {"notes": [], "total": 0}
    query: Dict[str, Any] = {"username": username}
    words = str(search or "").strip()[:SEARCH_MAX_CHARS]
    if words:
        query["text"] = {"$regex": re.escape(words), "$options": "i"}
    collection = db[USER_MEMORY_COLLECTION]
    cursor = collection.find(query, _SHOWN_FIELDS).sort([("created_at", -1), ("_id", -1)]).skip(max(0, int(offset))).limit(max(1, min(int(limit), MAX_PAGE)))
    notes: List[Dict[str, Any]] = [
        {
            "id": str(doc.get("_id")),
            "text": str(doc.get("text") or ""),
            "created_at": str(doc.get("created_at") or ""),
            "latest_at": str(doc.get("latest_at") or ""),
            "merged": doc.get("source_type") in _MERGED_TYPES,
            "set_aside": bool(doc.get("stale")),          # flagged as out of date: kept, never recalled
        }
        for doc in cursor
    ]
    return {"notes": notes, "total": int(collection.count_documents(query))}


def _cluster_of(doc: Dict[str, Any]) -> Optional[str]:
    found = _CLUSTER_RE.search(str(doc.get("source_ref") or ""))
    return found.group(1) if found else None


def forget_chunks_of_fact(db: Any, username: str, fact_id: str, fact_text: str) -> int:
    """Removes the searchable copy a saved fact leaves behind ("remember that..." stores the sentence as a note as well as a fact), from the notes and from the archive so an undo cannot bring it back.
    Matches the note tagged with the fact's id, and older ones (saved before notes carried an id) by their exact text. Raises when the database fails: the caller then leaves the fact in place so
    forgetting can be tried again. Returns how many notes went. Blocking. A summary that tidying made from several notes is not touched: it is a different, merged note."""
    if db is None or not username or is_guest(username):
        return 0
    clauses: List[Dict[str, Any]] = []
    if fact_id:
        clauses.append({"fact_id": str(fact_id)})
    text = str(fact_text or "").strip()
    if text:
        # Older notes carry no fact id: matched by their exact text, and only if nothing says they belong to ANOTHER fact. Tidying relabels a note it could not merge as a summary without changing its text,
        # so those count too; a real merge (its source_ref starts "compacted:") is a different note and is left alone.
        clauses.append({
            "text": text, "fact_id": {"$exists": False},
            "$or": [{"source_type": "manual"}, {"source_type": {"$in": list(_MERGED_TYPES)}, "source_ref": {"$not": {"$regex": "^compacted:"}}}],
        })
    if not clauses:
        return 0
    query = {"username": username, "$or": clauses}
    gone = db[USER_MEMORY_COLLECTION].delete_many(query).deleted_count
    db[CHUNK_ARCHIVE_COLLECTION].delete_many(query)
    return int(gone or 0)


def delete_note(db: Any, username: str, note_id: str) -> bool:
    """Permanently deletes one of this person's notes, with every archived copy it was made from. False when they have no such note. Raises when the database fails: the note then stays listed, to try again.
    Blocking."""
    if db is None or not username or not note_id:
        return False
    chunks, archive = db[USER_MEMORY_COLLECTION], db[CHUNK_ARCHIVE_COLLECTION]
    ids = mongo_ids([str(note_id)])
    note = chunks.find_one({"_id": {"$in": ids}, "username": username}, {"source_ref": 1})
    if note is None:
        return False
    # The archived copies go first: if this stops half way, the note is still on the page and deleting it again finishes the job.
    pending, seen = [_cluster_of(note)], set()
    while pending:
        cluster = pending.pop()
        if not cluster or cluster in seen:
            continue
        seen.add(cluster)
        pending.extend(_cluster_of(doc) for doc in archive.find({"username": username, "cluster_id": cluster}, {"source_ref": 1}))
        archive.delete_many({"username": username, "cluster_id": cluster})
    archive.delete_many({"_id": {"$in": ids}, "username": username})          # its own copy, if an undo once brought it back
    chunks.delete_one({"_id": note["_id"], "username": username})
    return True
