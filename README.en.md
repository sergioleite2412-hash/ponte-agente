# Ponte Agente

[Português](README.md)

Lets the Claude chat, in your browser, work on your Mac: it runs commands, sees the errors, fixes them and edits your projects. No screenshots to send.

**Install:** open https://sergioleite2412-hash.github.io/ponte-agente/ on a Mac and follow the steps.

You need a Mac and a claude.ai account. The free plan works, but only allows one custom connector. The app's windows and pages are in Portuguese for now; the chat answers in your language.

> **First public version.** The installer, the tunnel and the tools were tested over the internet. It still needs real use inside claude.ai: if something fails, open an [issue](https://github.com/sergioleite2412-hash/ponte-agente/issues). Start with a test folder.

## How it works

1. The command on the page installs it for your user only, with no administrator password, and creates the "Ponte Agente" app.
2. When you open the app, you pick a work folder. It creates a temporary internet address and a key.
3. You paste both into claude.ai, under Connectors. From then on, the chat can use this Mac.

The address and key change every time you open it, and Claude does not let you change them on an existing connector: delete the old one and add it again. It turns itself off after 2 hours without use.

## What it asks before doing

| Access | Asks? | Can |
|---|---|---|
| `ler` (read) | No | Read the chosen folders and run commands that change nothing. No internet. |
| `projeto` (project) | Yes, can be allowed for 1 hour | Write in the chosen folders, install packages, run tests. Deleting always asks. |
| `mac` | Yes, always | Anything your terminal can do. Read the command before you allow it. |

macOS itself (`sandbox-exec`) enforces the first two levels. In the permission window, **Autorizar** means allow and **Recusar** means refuse. Closing it, pressing Enter or not answering within 40 seconds counts as **no**.

Passwords, keys and `.env` files stay closed, unless you allow a `mac` command that opens them.

## Before you use it

- Anyone with the address **and** the key can use this Mac the way the chat does. Do not share them. If in doubt, turn it off: both stop working at once.
- What the chat reads goes through Cloudflare, which runs the tunnel, and stays in your Claude conversation.
- A file or page the chat reads may contain text written to trick it. If a request has nothing to do with what you wanted, refuse it.
- At the `projeto` level the chat has internet access and can write in the folder. Do not keep anything there that must not leave your Mac.
- What it writes in a project (scripts, `package.json`, git or editor settings) is only confined while Ponte runs it. If you run it yourself, it runs with your permissions. Review changes first.
- The temporary address is a [Cloudflare Quick Tunnel](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/), meant for testing and with no guarantees.

## Other ways to use it

- **Claude app for Mac:** download `ponte-agente.mcpb`, double-click it and pick the folder. Same tools, no tunnel.
- **Other chats (Gemini, ChatGPT):** by copying and pasting text, with `python3 ponte.py chat ~/Documents/Test`.

## Remove

Press **Desligar** in the panel. Then delete the "Ponte Agente" app from your user's Applications folder, the folder `~/Library/Application Support/PonteAgente` (it also holds the backups of changed files) and the connector in claude.ai.

Independent project, not affiliated with Anthropic or Cloudflare. MIT license.
