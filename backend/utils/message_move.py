"""Moves saved conversations to one document per message, checks them, and can move them back (docs/message-storage-plan.md; the storage itself is backend/utils/message_store.py).

Run from the project folder. Without a choice it only reports what it would do and writes nothing:

    python -m backend.utils.message_move                                  what would move
    python -m backend.utils.message_move --apply --backup <file>          back up, then move
    python -m backend.utils.message_move --check                          are the moved threads whole, and is anything still writing the old arrays
    python -m backend.utils.message_move --back                           put the messages back in the arrays

EVERY SERVER THAT SHARES THE DATABASE MUST RUN THE NEW CODE BEFORE --apply: an older one would keep adding to the old array. Run it while nobody is chatting: a reply being saved at the instant its thread switches would go to the old array (--check reports it). The backup holds message text, so it may not be written inside the project folder.

It prints counts only: no message, name or conversation id. The old arrays are left in place; removing them is a later, separate step.
"""
import argparse
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.utils import message_store

PROJECT = Path(__file__).resolve().parents[2]


def fingerprint(message: Dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(message, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def _key(header: Dict[str, Any]) -> Dict[str, str]:
    return {"username": header["username"], "session_id": header["session_id"]}


def threads(db: Any) -> List[Dict[str, Any]]:
    """Every thread's header with how long its array is. No message is read."""
    return list(db["conversations"].aggregate([
        {"$project": {"_id": 0, "username": 1, "session_id": 1, "split": 1, "moved_count": 1, "n": {"$size": {"$ifNull": ["$messages", []]}}}},
    ]))


def copy_thread(db: Any, header: Dict[str, Any]) -> str:
    """Copies one thread and switches it over. "moved", "already" (split before), or why it was left as it was: "changed" (a message arrived meanwhile: run again) or "mismatch" (the copy did not read back the same)."""
    key = _key(header)
    saved = db["conversations"].find_one(key, {"_id": 0, "split": 1, "messages": 1})
    if saved is None:
        return "changed"
    if saved.get(message_store.SPLIT):
        return "already"
    messages = list(saved.get("messages") or [])
    message_store.replace(db, header["username"], header["session_id"], messages)      # starts clean, so a run that stopped halfway can simply be run again
    copied = message_store.read(db, header["username"], header["session_id"])
    if [fingerprint(m) for m in copied] != [fingerprint(m) for m in messages]:
        message_store.delete(db, header["username"], header["session_id"])
        return "mismatch"
    # Switched only if the array is still the length that was copied.
    unchanged = {"$size": len(messages)} if "messages" in saved else {"$exists": False}
    result = db["conversations"].update_one(
        {**key, message_store.SPLIT: {"$ne": True}, "messages": unchanged},
        {"$set": {message_store.SPLIT: True, "moved_count": len(messages)}},
    )
    if not result.matched_count:
        message_store.delete(db, header["username"], header["session_id"])
        return "changed"
    return "moved"


def check(db: Any) -> Dict[str, int]:
    """Counts for the moved threads: how many, their messages, how many array entries an older server added after the move, and how many threads have a gap or a repeat in their positions."""
    result = {"split": 0, "not_split": 0, "messages": 0, "written_to_old_array": 0, "broken_positions": 0}
    for header in threads(db):
        if not header.get(message_store.SPLIT):
            result["not_split"] += 1
            continue
        result["split"] += 1
        rows = list(db[message_store.COLLECTION].find(_key(header), {"_id": 0, "seq": 1}).sort("seq", 1))
        result["messages"] += len(rows)
        result["broken_positions"] += [row["seq"] for row in rows] != list(range(len(rows)))
        result["written_to_old_array"] += max(header["n"] - int(header.get("moved_count") or 0), 0)
    return result


def move_back(db: Any, header: Dict[str, Any]) -> int:
    """Appends the messages written since the move to the array, switches the thread back, and removes its separate documents. Returns how many were appended. A thread that was never split is left alone."""
    key = _key(header)
    saved = db["conversations"].find_one(key, {"_id": 0, "split": 1, "moved_count": 1})
    if not saved or not saved.get(message_store.SPLIT):
        return 0
    newer = message_store.read(db, header["username"], header["session_id"], int(saved.get("moved_count") or 0))
    update: Dict[str, Any] = {"$unset": {message_store.SPLIT: "", "moved_count": ""}}
    if newer:
        update["$push"] = {"messages": {"$each": newer}}
    db["conversations"].update_one({**key, message_store.SPLIT: True}, update)
    message_store.delete(db, header["username"], header["session_id"])
    return len(newer)


def backup(db: Any, path: str) -> int:
    """Every conversation document, one per line, to a new file outside the project folder. Returns how many."""
    from bson import json_util

    target = Path(path).resolve()
    if target == PROJECT or PROJECT in target.parents:
        raise SystemExit("The backup holds message text: choose a file outside the project folder.")
    written = 0
    with open(target, "x", encoding="utf-8") as handle:      # "x": an earlier backup is never written over
        for doc in db["conversations"].find({}):
            handle.write(json_util.dumps(doc) + "\n")
            written += 1
    return written


def main(argv: Optional[List[str]] = None, db: Any = None) -> int:
    parser = argparse.ArgumentParser(description="Move conversations to one document per message.")
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--apply", action="store_true", help="back up, then move every thread not moved yet")
    choice.add_argument("--check", action="store_true", help="check the moved threads")
    choice.add_argument("--back", action="store_true", help="put the messages back in the arrays")
    parser.add_argument("--backup", help="file to write the backup to (outside the project); required with --apply")
    args = parser.parse_args(argv)
    if args.apply and not args.backup:
        parser.error("--apply needs --backup <file>")

    if db is None:
        from backend.utils.db_utils import get_db

        db = get_db()
    if db is None:
        print("No database (check MONGO_URI and USE_DB in .env).")
        return 1

    if args.check:
        found = check(db)
        print("  ".join(f"{name}: {value}" for name, value in found.items()))
        return 1 if found["broken_positions"] or found["written_to_old_array"] else 0

    headers = threads(db)
    if args.back:
        returned = [move_back(db, header) for header in headers if header.get(message_store.SPLIT)]
        print(f"Moved back {len(returned)} threads; {sum(returned)} messages written since the move were appended to their arrays. Restart the servers.")
        return 0

    waiting = [header for header in headers if not header.get(message_store.SPLIT)]
    if not args.apply:
        print(f"Dry run, nothing written. Threads: {len(headers)}; already moved: {len(headers) - len(waiting)}; to move: {len(waiting)} ({sum(h['n'] for h in waiting)} messages).")
        return 0

    print(f"Backed up {backup(db, args.backup)} conversations.")
    outcomes: Dict[str, int] = {}
    for number, header in enumerate(waiting, 1):
        outcome = copy_thread(db, header)
        outcomes[outcome] = outcomes.get(outcome, 0) + 1
        print(f"Thread {number} of {len(waiting)}: {header['n']} messages: {outcome}")
    print("  ".join(f"{name}: {value}" for name, value in sorted(outcomes.items())) or "Nothing to move.")
    return 0 if set(outcomes) <= {"moved", "already"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
