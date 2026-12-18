"""The names the shared guest signs in as, and the one question "is this the guest?" (2026-12-17).

Every visitor to the public demo is the SAME identity: the guest sign-in token and the `X-Principal: guest` header both give `guest-recruiter@example.com` (the embedded widget gives `guest_bty`). Anything saved
under that name is therefore saved for every visitor and readable by the next one. An architecture audit found the memory layer still did this: a guest's conversation turns were summarised into notes under the
shared name, a "remember this" saved a fact under it, and the next guest's replies recalled both (and `/api/memory/notes` listed them).

The memory layer now asks this question itself (facts, semantic notes, corrections), so a caller that forgets to check cannot bring the leak back. The guest demo keeps nothing between visits; a signed-in account does.

Kept free of imports so any layer can use it. backend/services/local_workspace.py takes its list from here (one definition); backend/auth/isolation_auth.py's GUEST_SUBJECTS (what the token layer produces) must stay inside it,
which a test checks.
"""
from typing import Optional

GUEST_USERNAMES = frozenset({"guest-recruiter@example.com", "guest_bty@bty.local", "guest_bty", "guest"})


def is_guest(username: Optional[str]) -> bool:
    return str(username or "").strip().lower() in GUEST_USERNAMES
