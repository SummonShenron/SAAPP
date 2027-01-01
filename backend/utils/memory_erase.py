"""Forgetting everything Sonic remembers about a user: what "Clear All" on the Memory page does.

The page promises that clearing "permanently deletes every saved memory". Sonic keeps memory in more places than the page lists, so
this is the one place that knows all of them, and a test pins the list:

- the saved facts (and the inactive ones the page hides)
- the notes from past conversations (`user_memory_chunks`), which recall searches on every message, including the merged summaries
- the archived copies compaction keeps so a merge can be undone (`user_memory_chunk_archive`), and the copies of facts pruned to stay
  under the cap (`user_memory_fact_archive`); an archive nothing ever purged would make "forget" a lie
- the compaction log (`memory_compaction_events`: counts and timestamps for this user)
- the backups of facts that sorting them by part of life (memory_domains.py) kept so it can be undone (`user_memory_domain_backups`)
- the dates of the times they came to Sonic upset about one of their people (`user_recurring_struggles`, backend/utils/recurring_struggles.py)
- the moments from their history with Sonic it may bring up (`shared_moments`, backend/utils/shared_moments.py)
- the reminders they asked for (`user_reminders`, backend/utils/reminders.py)
- the letters to later written for them, sealed or opened (`letters`, backend/utils/letters.py)
- the views Sonic told them it holds (`sonic_said_views`, backend/utils/own_views.py) and the numbers on what tends to land with them (`what_lands`, backend/utils/what_lands.py)
- their memory.md and Sonic's scratch files (`sonic_folder`, backend/utils/sonic_folder.py)
- how long their answers to questions about them usually are (`answer_lengths`: numbers only, backend/utils/flat_answer.py)
- refused and rewritten replies kept for training a model, whose saved prompts hold memories (`training_pairs`, backend/utils/training_pairs.py)
- the open notices about their repositories' runs and reviews (`github_notices`, backend/utils/github_watch.py), the pull requests they asked Sonic to watch (`github_watches`) and their daily investigation count (`github_investigations`, backend/utils/pr_watches.py)
- the lookups Sonic asked their Muse for and what came back (`saapp_muse_requests`, backend/utils/muse_link.py); their Muse key is not one of these, so Clear All does not disconnect it
- the threads between Sonic and their home Sonnet (`saapp_sonnet_threads`, backend/utils/sonnet_link.py); that key is not one of these either
- the record of Sonic's check-ins with home Sonnet and whether they are switched on (`assistant_interactions`, backend/utils/checkins.py), and the same for check-ins with their Muse (`muse_checkin_interactions`, backend/utils/muse_checkins.py)
- the shared channel of Sonic, their Muse and home Sonnet, and whether it is switched on (`agent_channel`, backend/utils/agent_channel.py)
- the ledger the three keep together (`agent_ledger`, backend/utils/shared_ledger.py)
- Sonic's curiosity.md (`agent_curiosity`, backend/utils/curiosity_file.py)
- what they had home Sonnet or Muse pass on to Sonic, and what Sonic answered (`saapp_peer_asks`, backend/utils/peer_asks.py)

Upcoming-item reminders (open loops) are forgotten by their own module, called next to this by the endpoint. Not touched, on purpose: the
user's conversations (deleted from the chat list) and the feedback they rated.

Every step is attempted even if one fails, and the failures are returned, so a partial wipe is reported as one instead of as success."""
import logging
from typing import Any, Dict, List

from backend.services.memory_search import CHUNK_ARCHIVE_COLLECTION, USER_MEMORY_COLLECTION
from backend.utils.memory_domains import BACKUP_COLLECTION as DOMAIN_BACKUP_COLLECTION
from backend.utils.memory_utils import FACT_ARCHIVE_COLLECTION, delete_all_user_facts, load_user_facts
from backend.utils.recurring_struggles import COLLECTION as STRUGGLES_COLLECTION
from backend.utils.shared_moments import COLLECTION as MOMENTS_COLLECTION
from backend.utils.letters import COLLECTION as LETTERS_COLLECTION
from backend.utils.own_views import COLLECTION as OWN_VIEWS_COLLECTION
from backend.utils.what_lands import COLLECTION as WHAT_LANDS_COLLECTION
from backend.utils.sonic_folder import COLLECTION as SONIC_FOLDER_COLLECTION
from backend.utils.flat_answer import COLLECTION as ANSWER_LENGTHS_COLLECTION
from backend.utils.edit_landing import COLLECTION as EDIT_LANDING_COLLECTION
from backend.utils.training_pairs import COLLECTION as TRAINING_PAIRS_COLLECTION, SNAPSHOTS as TRAINING_SNAPSHOTS_COLLECTION, RATINGS as TRAINING_RATINGS_COLLECTION
from backend.utils.ab_picks import USAGE as AB_PICK_USAGE_COLLECTION
from backend.utils.guest_names import is_guest
from backend.utils.github_watch import COLLECTION as GITHUB_NOTICES_COLLECTION
from backend.utils.pr_watches import COLLECTION as GITHUB_WATCHES_COLLECTION, USAGE as GITHUB_INVESTIGATIONS_COLLECTION
from backend.utils.pr_review_store import COLLECTION as PR_REVIEWS_COLLECTION
from backend.utils.muse_link import REQUESTS as MUSE_REQUESTS_COLLECTION
from backend.utils.sonnet_link import THREADS as SONNET_THREADS_COLLECTION
from backend.utils.checkins import COLLECTION as CHECKINS_COLLECTION
from backend.utils.reminders import COLLECTION as REMINDERS_COLLECTION
from backend.utils.muse_checkins import COLLECTION as MUSE_CHECKINS_COLLECTION
from backend.utils.agent_channel import COLLECTION as CHANNEL_COLLECTION
from backend.utils.shared_ledger import COLLECTION as LEDGER_COLLECTION
from backend.utils.curiosity_file import COLLECTION as CURIOSITY_COLLECTION
from backend.utils.peer_asks import COLLECTION as PEER_ASKS_COLLECTION

logger = logging.getLogger("SASS Logger")

COMPACTION_EVENTS_COLLECTION = "memory_compaction_events"
# Every collection erased by username, in the order they are emptied: the live notes first, then the copies kept of them.
ERASED_COLLECTIONS = (USER_MEMORY_COLLECTION, CHUNK_ARCHIVE_COLLECTION, FACT_ARCHIVE_COLLECTION, COMPACTION_EVENTS_COLLECTION, DOMAIN_BACKUP_COLLECTION, STRUGGLES_COLLECTION, MOMENTS_COLLECTION, LETTERS_COLLECTION, OWN_VIEWS_COLLECTION, WHAT_LANDS_COLLECTION,
                      SONIC_FOLDER_COLLECTION, ANSWER_LENGTHS_COLLECTION, EDIT_LANDING_COLLECTION, TRAINING_PAIRS_COLLECTION,
                      GITHUB_NOTICES_COLLECTION, GITHUB_WATCHES_COLLECTION, GITHUB_INVESTIGATIONS_COLLECTION, PR_REVIEWS_COLLECTION, MUSE_REQUESTS_COLLECTION, SONNET_THREADS_COLLECTION, CHECKINS_COLLECTION, MUSE_CHECKINS_COLLECTION, CHANNEL_COLLECTION, LEDGER_COLLECTION, CURIOSITY_COLLECTION, PEER_ASKS_COLLECTION, AB_PICK_USAGE_COLLECTION, TRAINING_SNAPSHOTS_COLLECTION, TRAINING_RATINGS_COLLECTION, REMINDERS_COLLECTION)


def stored_counts(db: Any, username: str) -> Dict[str, int]:
    """What exists besides the facts the page lists: {"notes": notes from past conversations, "archived": archived copies of notes and
    facts, "reminders": reminders set, waiting or posted}. Zeros when there is no database. Never raises."""
    if db is None or is_guest(username):
        return {"notes": 0, "archived": 0, "reminders": 0}
    try:
        notes = db[USER_MEMORY_COLLECTION].count_documents({"username": username})
        archived = sum(db[name].count_documents({"username": username}) for name in (CHUNK_ARCHIVE_COLLECTION, FACT_ARCHIVE_COLLECTION, DOMAIN_BACKUP_COLLECTION))
        return {"notes": int(notes), "archived": int(archived), "reminders": int(db["user_reminders"].count_documents({"username": username}))}
    except Exception:
        logger.exception("[MemoryErase] Could not count stored memory for %s", username)
        return {"notes": 0, "archived": 0, "reminders": 0}


def erase_user_memory(db: Any, username: str) -> Dict[str, Any]:
    """Deletes everything listed in the module docstring for `username` and nobody else. Returns {"deleted": {collection: count},
    "facts": how many facts were saved, "failed": [steps that did not complete]}; "failed" empty means everything is gone."""
    result: Dict[str, Any] = {"deleted": {}, "facts": 0, "failed": []}
    try:
        result["facts"] = len(load_user_facts(username))
        delete_all_user_facts(username)
    except Exception:
        logger.exception("[MemoryErase] Could not clear the saved facts for %s", username)
        result["failed"].append("facts")
    if db is None:
        return result
    for name in ERASED_COLLECTIONS:
        try:
            result["deleted"][name] = int(db[name].delete_many({"username": username}).deleted_count)
        except Exception:
            logger.exception("[MemoryErase] Could not clear %s for %s", name, username)
            result["failed"].append(name)
    return result
