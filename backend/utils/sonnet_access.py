"""Who may use the home Sonnet link over HTTP (backend/utils/sonnet_link.py): a signed-in admin for the Settings and inbox routes, and the link's own key for the calls from home. app.py holds the routes
and hands in where the database, the admin check and the guest check come from. No logger: a request here carries a key."""
import asyncio
from typing import Any, Callable, Dict

from fastapi import HTTPException, Request

from backend.utils import runner_jobs, sonnet_link

NOT_AVAILABLE = "The home Sonnet link is not available on this account."


def key_for_runner(db: Any, runner_key: Dict[str, Any], request_id: Any) -> str:
    """A link key for a runner that was asked to connect home Sonnet and whose person said yes on that computer. Only against that open request, and once; it replaces any key before it. Raises
    runner_jobs.RunnerError. Blocking."""
    runner_jobs.take_sonnet_request(db, runner_key, request_id)
    return sonnet_link.create_key(db, runner_key["username"])["key"]


def http_error(refused: "sonnet_link.Refused") -> HTTPException:
    headers = {"Retry-After": str(sonnet_link.RETRY_SECONDS)} if refused.code == "too_many_held" else None
    return HTTPException(status_code=sonnet_link.STATUS_FOR.get(refused.code, 400), detail=refused.message, headers=headers)


class Gate:
    """The checks every route of the link makes. The three questions are functions, asked when a request comes in."""

    def __init__(self, get_db: Callable[[], Any], is_admin: Callable[[str], bool], is_guest: Callable[[str], bool]) -> None:
        self._get_db, self._is_admin, self._is_guest = get_db, is_admin, is_guest

    def db_or_503(self) -> Any:
        db = self._get_db()
        if db is None:
            raise HTTPException(status_code=503, detail="The home Sonnet link is not available right now.")
        return db

    def allowed(self, username: str) -> bool:
        """May this person use the link: an admin. The answer is remembered for a minute: the home worker calls every 30 seconds and the check reads the user directory."""
        return sonnet_link.allowed_remembered(username, lambda: self._is_admin(username))

    async def _may(self, username: str) -> bool:
        return not self._is_guest(username) and await asyncio.to_thread(self.allowed, username)       # off the event loop: a cache miss reads the whole user directory

    async def person(self, current_user: Dict[str, Any]) -> str:
        """The signed-in person's name, or 403."""
        username = current_user.get("sub")
        if not await self._may(username):
            raise HTTPException(status_code=403, detail=NOT_AVAILABLE)
        return username

    async def key(self, request: Request) -> Dict[str, Any]:
        """Dependency for the home side's own calls: the key Settings made, sent as a Bearer token. A runner, extension or Muse key is not one. Returns the key's record."""
        db = self.db_or_503()
        presented = (request.headers.get("Authorization") or "").removeprefix("Bearer ").strip()
        record = await asyncio.to_thread(sonnet_link.authenticate, db, presented)
        if record is None:
            raise HTTPException(status_code=401, detail="That key is not valid (it may have been replaced or removed). Make a new one on the Connections page.")
        if not await self._may(record["username"]):
            raise HTTPException(status_code=403, detail=NOT_AVAILABLE)      # no longer an admin: the key stops with it
        return record
