"""Deleting a library document, scoped to the library it belongs to (2026-12-17).

The delete endpoint checked that the caller manages the library they NAMED in the request, then fetched the stored file by id alone. An ingester of library A could therefore delete library
B's file by sending B's file id with `affiliate=A`: the file itself, every vector chunk whose source name matched (the sweep had no affiliate in it), and every GridFS file with the same base
name. A file name is easy to guess and an id is not secret, so the library in the request cannot be trusted to be the library of the file.

The rule, the same as for reading a stored file (stored_file_access.py):
- the file's own metadata names its library; it must equal the library in the request, else the caller gets the same "not found" as for an id that does not exist;
- a file that names no library (old uploads) may be deleted only by a global admin, never by a guess;
- every query that follows is scoped to that library as well: the vector sweep, and the cleanup of older files with the same base name.
Pure (queries and one rule); nothing is logged.
"""
import os
import re
from typing import Any, Dict, Mapping, Optional

# A browser's copy suffix at the END of the name (before the extension): " (1)", " - Copy", "_copy", " - Copy (2)". Only there: "copyright.pdf" and "photocopy.pdf" are not copies of anything.
_COPY_TAIL = re.compile(r"(?:[\s\-_]*\(\d+\)|[\s\-_]+copy)+$", re.IGNORECASE)


def base_name(filename: str) -> str:
    """The file name without a browser's copy suffix: "jack facts (1).pdf" and "jack facts - Copy.pdf" are "jack facts.pdf"; a name that merely contains "copy" is left alone."""
    name = str(filename or "")
    stem, extension = os.path.splitext(name)
    trimmed = _COPY_TAIL.sub("", stem)
    return trimmed + extension if trimmed.strip() else name


def owns(file_metadata: Optional[Mapping[str, Any]], affiliate: str, is_admin: bool = False) -> bool:
    """Whether the library named in the request is the file's own library (a file that names none: only a global admin)."""
    if (file_metadata or {}).get("kind") == "chat_attachment":
        return False          # a photo someone attached in a chat has no library either, and is theirs alone (stored_file_access.py): not a library document, not even for a global admin
    owner = (file_metadata or {}).get("affiliate")
    if not owner:
        return bool(is_admin)
    return str(owner) == str(affiliate)


def vector_query(raw_filename: str, base_filename: str, affiliate: str) -> Dict[str, Any]:
    """The chunks of this file in this library, and only this library: the source-name sweep (exact, or ending in the name after a path separator, at the top level or under metadata) AND the library.
    "notes.pdf" never sweeps "meeting-notes.pdf": the name must be the whole source or the last part of a path."""
    safe_raw, safe_base = f"(^|[\\\\/]){re.escape(raw_filename)}$", f"(^|[\\\\/]){re.escape(base_filename)}$"
    return {"$and": [
        {"$or": [{"affiliate": affiliate}, {"metadata.affiliate": affiliate}]},
        {"$or": [
            {"source": raw_filename}, {"source": base_filename},
            {"source": {"$regex": safe_raw, "$options": "i"}}, {"source": {"$regex": safe_base, "$options": "i"}},
            {"metadata.source": raw_filename}, {"metadata.source": base_filename},
            {"metadata.source": {"$regex": safe_raw, "$options": "i"}}, {"metadata.source": {"$regex": safe_base, "$options": "i"}},
        ]},
    ]}


def orphan_query(base_filename: str, affiliate: str) -> Dict[str, Any]:
    """Older stored files with the same base name, in this library only."""
    return {"filename": base_filename, "metadata.affiliate": affiliate}
