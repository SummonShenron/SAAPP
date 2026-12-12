# Sonic in your own browser (Edge and Chrome extension)

Press the button on a page and choose:
- **Send to Sonic**: the page's title, address and text wait in your chat for 15 minutes, to use once.
- **Let Sonic look at this tab**: nothing is sent. While you talk about it in the chat, Sonic reads that one tab as it is at that moment (your chat page fetches it from the extension). It lasts until you press Stop, close the tab or leave the site.

It never watches browsing, reads a tab you did not choose, clicks or types. Plan and safety notes: `docs/browser-extension-plan.md`.

## Load it (while it is not in a store)
1. Edge: open `edge://extensions` (Chrome: `chrome://extensions`).
2. Turn on **Developer mode**.
3. **Load unpacked**, and choose this `extension` folder.
4. Pin it to the toolbar (the puzzle-piece button), so Patchy is one press away.
5. Refresh your Sonic chat tab, open the Browser panel (globe button) and press **Connect**.

After changing a file here, press the reload arrow on the extension's card.

## Files
- `manifest.json`: what it may do. The `key` keeps its ID the same on every computer, which is how the chat page finds it (`EXTENSION_IDS` in `local/src/components/extensionLink.ts`).
- `background.js`: answers the chat page (status, connect, disconnect, and reading or stopping the tab you chose). Only the address that connected it is told about the tab.
- `popup.*`: the button's window; reads the tab and sends it.
- `lib.js`: the decisions, tested by `local/src/components/extensionLink.test.mjs`.
- `make_icons.py`: draws `icons/`.

## Before putting it in a store
- Remove `localhost` and `127.0.0.1` from `externally_connectable` and `host_permissions`: any page served on your own computer can otherwise connect it.
- The store gives it a new ID: add it to `EXTENSION_IDS`.
