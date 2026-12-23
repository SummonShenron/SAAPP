"""The card for starting a cloud task and the one call that starts it (backend/utils/cloud_tasks.py has the rules). `prepare` builds the card and sends nothing; `apply` runs only after the person presses
Start (backend/services/change_cards.py runs both).

ONE TRY. The service has no way to say "this is the same request again", so a failed or unanswered call is never repeated by code, and the person is told when it may have started. Nothing is logged: the
request carries the token and the task's words."""
import uuid
from typing import Any, Callable, Dict

import requests

from backend.utils import cloud_tasks
from backend.utils.change_error import ChangeError

TIMEOUT_SECONDS = 30
NOTICE = ("It runs on Anthropic's machines, on the repository set up in your routine, so it works while your computer is off. Work you have not pushed is not there. "
          "It can change and push code without asking you, and it uses your Claude plan.")


def prepare(username: str, args: Dict[str, Any]) -> Dict[str, Any]:
    """The proposal for this task ({proposal_id, username, title, subject, card, request, apply}); raises ChangeError with the reason when there can be none. Sends nothing."""
    if not cloud_tasks.can_start(username):
        raise ChangeError("cloud tasks are not set up for this account.")
    task = cloud_tasks.clean_task(args.get("task"))
    if not task:
        raise ChangeError("say what the task is, in words the cloud session can follow on its own.")
    if len(task) > cloud_tasks.TASK_CHARS:
        raise ChangeError(f"the task is over {cloud_tasks.TASK_CHARS} characters. Shorten it, or point it at a file in the repository.")
    card = {"action": "start_cloud_task", "heading": "Cloud task", "apply_label": "Start", "title": "Start this task in the cloud",
            "rows": [{"label": "Task", "value": task}], "notice": NOTICE, "destructive": False}
    return {"proposal_id": uuid.uuid4().hex, "username": username, "title": card["title"], "subject": "cloud task", "card": card, "request": {"task": task}, "apply": apply}


def apply(proposal: Dict[str, Any], post: Callable[..., Any] = None) -> str:
    """Starts the stored task and returns one plain sentence with the session's link; raises ChangeError with the reason. Only called after Start. Blocking."""
    if not cloud_tasks.can_start(proposal["username"]):
        raise ChangeError("cloud tasks are not set up for this account any more. Nothing was sent.")
    request = cloud_tasks.fire_request(proposal["request"]["task"])
    # Anything unexpected from here on leaves it unknown whether a session started: it is never left to the card's general "nothing was changed".
    try:
        response = (post or requests.post)(request["url"], headers=request["headers"], json=request["json"], timeout=TIMEOUT_SECONDS, allow_redirects=False)
        status = response.status_code
        if status != 200:
            raise ChangeError(cloud_tasks.failure_reason(status))
        try:
            link = cloud_tasks.session_link(response.json())
        except ValueError:
            link = ""
    except ChangeError:
        raise
    except Exception:
        raise ChangeError(cloud_tasks.failure_reason(None))
    where = f"Watch it here: {link}" if link else "Find it at claude.ai/code."
    report = "Its report will show in the strip at the top of the page." if cloud_tasks.can_report() else "Reports are not set up, so follow it there."
    return f"The cloud task has started. {where} {report}"
