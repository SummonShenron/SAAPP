# Home Sonnet inside the runner

Agreed 2026-12-25. Connecting home Sonnet becomes a button in Settings, run by the runner already paired with the computer, with no repository checkout, terminal or key to copy. A second part, built 2026-12-26 (the Connections page, Set up tab; Settings keeps a pointer to it), puts the runner, home Sonnet and Muse on one Connections screen.

## Decisions

- **Part of the runner**, not a separate installer: pairing, start at login and updates already exist.
- **The Claude sign-in token is saved on the computer**, encrypted to the Windows account (DPAPI), so the worker can start by itself. It is never sent to the server. It is not plain text on disk, but a program running as that person could still recover it. Windows only for now.
- **No prompt or protocol changes**, so study records before and after stay comparable.

## How it works

1. **Settings, Home Sonnet:** "Connect" on a paired computer asks for it (`POST /api/runner/runners/{id}/sonnet`).
2. **The runner** installs the pinned `claude-agent-sdk` into its own environment the first time, then opens a window on the computer: token (or the saved one), which of the runner's projects code questions may read, and whether to carry one of that project's saved conversations.
3. **Only after the person presses Connect there**, the runner fetches a link key (`POST /api/runner/sonnet-key`), which the server gives only against that open request. The server keeps a hash of it.
4. **The runner runs the worker** as a child process, passes the key and token on its standard input, restarts it if it falls over, and tells SAAPP its state in `hello` (codes only, never text).
5. **Stop and Start** need no window. **Disconnect** revokes the key, and the runner deletes what it saved.

The worker's code lives in `runner/src/saapp_runner/home/`. `home_link/sonnet_worker.py` and `sonnet_say.py` stay as short launchers, so the by-hand commands still work.

## Limits

- A computer that is off or whose runner is stopped when Disconnect is pressed keeps the encrypted file; its key is already dead. The request to delete stays open for 40 minutes.
- Connecting from Settings replaces the link key, so a worker started by hand (or on another computer) stops being accepted. One computer at a time.
- What was spent today by a worker started by hand is not counted by one the runner starts: the day's budget begins again once.
- A conversation is carried as `--follow`: it is remade before each new check-in, and you do not see it first.

## Release

The runner goes to 0.3.0. Push the tag `runner-v0.3.0` right after merging: until then the setup file and Update button point at an archive that does not exist.
