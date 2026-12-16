"""Finds the corrections in one account's saved conversations, lets the person approve them, and saves the approved ones as training pairs (docs/SAAPP_training_data_phase_2_design.md, 3C).

    python -m backend.evals.mine_corrections find   --username U [--out DIR]     read the conversations (read only) and add new candidates to DIR/mined_corrections.jsonl
    python -m backend.evals.mine_corrections review [--out DIR]                  read each pending candidate in this terminal and approve (a), drop (d), skip (s) or stop (q)
    python -m backend.evals.mine_corrections import --username U [--out DIR]     save the approved ones as training pairs (check "mined_correction"); needs SAVE_TRAINING_PAIRS_FOR set to that account

No model is called. `find` only reads the database; `import` is the only step that writes, and only for the account SAVE_TRAINING_PAIRS_FOR names (training_pairs refuses any other). The review file holds the person's own
words, so DIR (default training_review/, ignored by git) stays on this computer and is never committed. The only thing these steps print is counts, except `review`, which shows the candidate on the screen of the person
reviewing it. Nothing is logged. See backend/utils/correction_mining.py for what a candidate is and what it cannot be."""
import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.utils import correction_mining as cm
from backend.utils import message_store, training_pairs

REPO = Path(__file__).resolve().parents[2]
DEFAULT_DIR = REPO / "training_review"
FILE_NAME = "mined_corrections.jsonl"
CHECK = "mined_correction"
PENDING, APPROVED, DROPPED = "pending", "approved", "dropped"


def read_items(path: Path) -> List[Dict[str, Any]]:
    """The review file's items, in order; an empty list when there is none. Lines that are not JSON are skipped."""
    items: List[Dict[str, Any]] = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict) and item.get("id"):
                items.append(item)
    return items


def write_items(path: Path, items: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in items), encoding="utf-8")
    temp.replace(path)


def find(db: Any, username: str, path: Path) -> Dict[str, Any]:
    """Reads the account's conversations and adds candidates the file does not have yet (an item already there keeps its decision). Returns counts only. Read only on the database."""
    items = read_items(path)
    have = {item["id"] for item in items}
    drops: Dict[str, int] = {}
    conversations = added = 0
    for header in db["conversations"].find({"username": username}):
        conversations += 1
        session_id = header.get("session_id")
        found, dropped = cm.mine(session_id, message_store.messages_of(db, header))
        for reason, count in dropped.items():
            drops[reason] = drops.get(reason, 0) + count
        for item in found:
            if item["id"] not in have:
                items.append({**item, "decision": PENDING})
                have.add(item["id"])
                added += 1
    write_items(path, items)
    return {"conversations": conversations, "added": added, "total": len(items), "pending": sum(1 for i in items if i.get("decision") == PENDING), "left_out": drops}


def show(item: Dict[str, Any], out=sys.stdout) -> None:
    """Writes one candidate where the person reviewing can read it."""
    for turn in item.get("history", [])[-4:]:
        print(f"  {'You' if turn['role'] == 'user' else 'Sonic'}: {turn['text'][:300]}", file=out)
    print(f"\n  FIRST REPLY (rejected): {item['rejected']}\n\n  YOU SAID: {item['correction']}\n\n  NEXT REPLY (chosen): {item['revised']}\n", file=out)
    print("  Approve only if the NEXT reply would have been a fine answer to your first message alone.", file=out)


def review(path: Path, ask=input, out=sys.stdout) -> Dict[str, int]:
    """Goes through the pending candidates one at a time; the file is saved after each answer. Returns how many were approved, dropped and left."""
    items = read_items(path)
    done = {APPROVED: 0, DROPPED: 0}
    pending = [item for item in items if item.get("decision") == PENDING]
    for number, item in enumerate(pending, 1):
        print(f"\n--- {number} of {len(pending)} ---", file=out)
        show(item, out)
        answer = ""
        while answer not in ("a", "d", "s", "q"):
            answer = str(ask("  [a]pprove  [d]rop  [s]kip  [q]uit > ")).strip().lower()[:1]
        if answer == "q":
            break
        if answer in ("a", "d"):
            item["decision"] = APPROVED if answer == "a" else DROPPED
            done[item["decision"]] += 1
            write_items(path, items)
    return {**done, "left": sum(1 for i in items if i.get("decision") == PENDING)}


def import_approved(db: Any, username: str, path: Path) -> Dict[str, int]:
    """Saves each approved, not yet imported candidate as a training pair and marks it imported. Needs the account to be the one SAVE_TRAINING_PAIRS_FOR names (record refuses others). Returns counts."""
    items = read_items(path)
    saved = refused = already = 0
    stored = {(doc.get("session_id"), (doc.get("context") or {}).get("mine_id")) for doc in db[training_pairs.COLLECTION].find({"username": username, "check": CHECK})}
    for item in items:
        if item.get("decision") != APPROVED or item.get("imported"):
            continue
        if (item["session_id"], item["id"]) in stored:
            item["imported"] = True
            already += 1
            continue
        context = {"mine_id": item["id"], "prompt_kind": cm.KIND, "source": "history", "after": item.get("after"), "voice": item.get("voice")}
        ok = training_pairs.record(db, username, item["session_id"], check=CHECK, prompt=cm.render_history(item.get("history", [])), asked=item["correction"], rejected=item["rejected"],
                                   revised=item["revised"], model="", context=context)
        if ok:
            item["imported"] = True
            saved += 1
        else:
            refused += 1
    write_items(path, items)
    return {"saved": saved, "refused": refused, "already_saved": already, "approved_total": sum(1 for i in items if i.get("decision") == APPROVED)}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("step", choices=("find", "review", "import"))
    parser.add_argument("--username", default="")
    parser.add_argument("--out", default=str(DEFAULT_DIR))
    args = parser.parse_args(argv)
    path = Path(args.out) / FILE_NAME
    if args.step == "review":
        print(json.dumps(review(path)))
        return 0
    if not args.username:
        print("--username is needed for this step.", file=sys.stderr)
        return 2
    from backend.utils.db_utils import get_db

    db = get_db()
    if db is None:
        print("No database (is USE_DB=true set?).", file=sys.stderr)
        return 2
    if args.step == "import" and not training_pairs.enabled_for(args.username):
        print(f"Set {training_pairs.ACCOUNT_ENV} to this account first: only that account's pairs are ever kept.", file=sys.stderr)
        return 2
    print(json.dumps(find(db, args.username, path) if args.step == "find" else import_approved(db, args.username, path)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
