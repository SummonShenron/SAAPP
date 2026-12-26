"""The window on the person's own computer where home Sonnet is connected: their Claude sign-in token, which project code questions may read, and whether to carry a saved conversation.

SAAPP can only ASK for this window. Nothing is connected until the person presses Connect in it. The token is typed or pasted here, sealed to their Windows account (store.py) and never sent anywhere
by the runner. It runs in its own short-lived process (`python -m saapp_runner sonnet-setup`) and answers with one line, {"result": "connected" | "declined" | "no_window" | "error"}, which holds
nothing typed.
"""
import json
import os
import subprocess
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from ..execute import no_window
from . import history, store

TITLE = "SAAPP runner: connect home Sonnet"
NO_HISTORY = "No history: it starts fresh each time"
EXPLAIN = ("Sonic, in SAAPP, will be able to talk with Claude on this computer. It uses your Claude plan's limits, the same ones your own sessions use. It can read a copy of the project you choose "
           "(never .env or key files) and only answers in words.")
HISTORY_NOTE = "With a conversation chosen, it brings that conversation into check-ins and the group chat. What it writes there goes to Sonic and Muse, and you do not see it first."
TOKEN_NOTE = "Your Claude sign-in token (from \"claude setup-token\"). It is kept on this computer only, encrypted to your Windows account."
SAVED_NOTE = "A token is already saved. Leave this empty to keep it."


def git_can_list(root: str) -> bool:
    """Whether the worker could copy this folder (worker.snapshot lists it with git): a folder that is not a git project, or a computer without git, would connect and then answer nothing."""
    try:
        subprocess.run(["git", "-C", root, "ls-files", "-z"], check=True, capture_output=True, timeout=60, **no_window())
    except (OSError, subprocess.SubprocessError):
        return False
    return True


def session_label(one: Dict[str, Any]) -> str:
    return f"{one.get('title') or '(no name)'}   [{one.get('when', '')}]   {one['id'][:8]}"


def settings_from(values: Dict[str, Any], projects: List[Dict[str, str]], sessions: List[Dict[str, Any]], has_token: bool, readable: Callable[[str], bool] = git_can_list) -> Dict[str, Any]:
    """What to keep from what the person chose. ValueError, with words for them, when it cannot be used. `values`: token, project (an id), follow (a conversation id or ""), delay (hours)."""
    token = str(values.get("token") or "").strip()
    if token and (any(not 33 <= ord(letter) <= 126 for letter in token) or len(token) > 500):
        raise ValueError("That does not look like a token: it holds a space, a line break or an odd character. Copy it again.")
    if not token and not has_token:
        raise ValueError("Paste your Claude sign-in token first.")
    project = next((one for one in projects if one["id"] == values.get("project")), None)
    if project is None:
        raise ValueError("Choose a project. If there is none, add one under Run checks on your machine first.")
    if not readable(project["root"]):
        raise ValueError("Git cannot list that folder, so its code could not be read. Choose a project that is a git repository, and check that git is installed.")
    follow = str(values.get("follow") or "")
    if follow and not any(one["id"] == follow for one in sessions):
        raise ValueError("That conversation is not one of this project's.")
    try:
        delay = float(str(values.get("delay") or "0").strip() or 0)
    except ValueError:
        raise ValueError("The hours to leave out must be a number.") from None
    if not 0 <= delay <= 24 * 365:
        raise ValueError("The hours to leave out must be 0 or more.")
    return {"project": project["id"], "follow": follow, "delay_hours": delay if follow else 0.0, **({"token": token} if token else {})}


def run_window(projects: List[Dict[str, str]], ui: Optional[Callable[..., Optional[Dict[str, Any]]]] = None, recent: Callable[[Path], List[Dict[str, Any]]] = history.recent,
               readable: Callable[[str], bool] = git_can_list) -> Dict[str, str]:
    """Shows the window, keeps what was chosen and says how it ended. `ui` stands in for tkinter in tests."""
    kept = store.load()
    has_token = store.secret("token") is not None
    try:
        values = (ui or _tk_window)(projects=projects, has_token=has_token, kept=kept, recent=recent)
    except Exception:
        return {"result": "no_window"}
    if values is None:
        return {"result": "declined"}
    project = next((one for one in projects if one["id"] == values.get("project")), None)
    try:
        store.hold(settings_from(values, projects, recent(Path(project["root"])) if project else [], has_token, readable))
    except (ValueError, OSError, store.StoreError):
        return {"result": "error"}
    return {"result": "connected"}


def token_command(windows: Optional[bool] = None) -> Optional[List[str]]:
    """The command that makes a sign-in token, from the copy of Claude Code that came with the SDK; None when it is not there."""
    windows = os.name == "nt" if windows is None else windows
    try:
        import claude_agent_sdk
    except ImportError:
        return None
    program = Path(claude_agent_sdk.__file__).parent / "_bundled" / ("claude.exe" if windows else "claude")
    if not program.is_file():
        return None
    return ["cmd", "/k", str(program), "setup-token"] if windows else [str(program), "setup-token"]


def _tk_window(projects: List[Dict[str, str]], has_token: bool, kept: Dict[str, Any], recent: Callable[[Path], List[Dict[str, Any]]]) -> Optional[Dict[str, Any]]:
    import tkinter
    from tkinter import messagebox, ttk

    root = tkinter.Tk()
    root.title(TITLE)
    root.resizable(False, False)
    try:
        root.attributes("-topmost", True)
    except Exception:
        pass
    frame = ttk.Frame(root, padding=16)
    frame.grid()
    chosen: Dict[str, Any] = {}
    sessions: List[Dict[str, Any]] = []

    def say(row: int, words: str) -> None:
        ttk.Label(frame, text=words, wraplength=520, justify="left").grid(row=row, column=0, columnspan=2, sticky="w", pady=(10, 2))

    say(0, EXPLAIN)
    say(1, TOKEN_NOTE + (" " + SAVED_NOTE if has_token else ""))
    token = ttk.Entry(frame, width=62, show="•")
    token.grid(row=2, column=0, sticky="we")

    def get_token() -> None:
        command = token_command()
        if command is None:
            messagebox.showinfo(TITLE, "The program that makes a token was not found. In a terminal, run:  claude setup-token", parent=root)
            return
        subprocess.Popen(command, **({"creationflags": getattr(subprocess, "CREATE_NEW_CONSOLE", 0x10)} if os.name == "nt" else {}))

    ttk.Button(frame, text="Get a token", command=get_token).grid(row=2, column=1, padx=(8, 0))
    say(3, "Project that code questions may read:")
    project_box = ttk.Combobox(frame, state="readonly", width=60, values=[one["name"] for one in projects])
    project_box.grid(row=4, column=0, columnspan=2, sticky="we")
    say(5, "Conversation to carry. " + HISTORY_NOTE)
    history_box = ttk.Combobox(frame, state="readonly", width=60)
    history_box.grid(row=6, column=0, columnspan=2, sticky="we")
    say(7, "Leave out the last this many hours of it (0 for none):")
    delay = ttk.Entry(frame, width=8)
    delay.insert(0, f"{float(kept.get('delay_hours') or 0):g}")
    delay.grid(row=8, column=0, sticky="w")

    def show_sessions(_event: Any = None) -> None:
        sessions.clear()
        if project_box.current() >= 0:
            sessions.extend(recent(Path(projects[project_box.current()]["root"])))
        history_box["values"] = [NO_HISTORY] + [session_label(one) for one in sessions]
        history_box.current(next((at + 1 for at, one in enumerate(sessions) if one["id"] == kept.get("follow")), 0))

    project_box.bind("<<ComboboxSelected>>", show_sessions)
    if projects:
        project_box.current(next((at for at, one in enumerate(projects) if one["id"] == kept.get("project")), 0))
    show_sessions()

    def edit_list() -> None:
        history.LEAVE_OUT.parent.mkdir(parents=True, exist_ok=True)
        if not history.LEAVE_OUT.exists():
            history.LEAVE_OUT.write_text("", encoding="utf-8")
        if os.name == "nt":
            subprocess.Popen(["notepad", str(history.LEAVE_OUT)])
        else:
            messagebox.showinfo(TITLE, f"One word or phrase to a line, in:\n{history.LEAVE_OUT}", parent=root)

    def connect() -> None:
        values = {"token": token.get(), "project": projects[project_box.current()]["id"] if project_box.current() >= 0 else "",
                  "follow": sessions[history_box.current() - 1]["id"] if history_box.current() > 0 else "", "delay": delay.get()}
        try:
            settings_from(values, projects, sessions, has_token)
        except ValueError as problem:
            messagebox.showwarning(TITLE, str(problem), parent=root)
            return
        chosen.update(values)
        root.destroy()

    buttons = ttk.Frame(frame)
    buttons.grid(row=9, column=0, columnspan=2, sticky="we", pady=(16, 0))
    ttk.Button(buttons, text="Words to leave out…", command=edit_list).pack(side="left")
    ttk.Button(buttons, text="Connect", command=connect).pack(side="right")
    ttk.Button(buttons, text="Cancel", command=root.destroy).pack(side="right", padx=(0, 8))
    token.focus_set()
    root.mainloop()
    return chosen or None


def answer_line(result: Dict[str, str]) -> str:
    return json.dumps(result)
