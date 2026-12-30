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
4. On the connector page, under **Tool permissions**, choose **Always allow**, so Claude does not ask you at every step. Not every account has this option.

The address and key change every time you open it, and Claude does not let you change them on an existing connector: delete the old one and add it again. It turns itself off after 2 hours without use.

## What the chat knows about you

With whole-Mac access on, every conversation starts out knowing who you are. On your Mac, Ponte gathers the rules in `~/.claude/CLAUDE.md`, Claude Code's memories, the conversations you already had with it and your Obsidian notes, and sends only what relates to your request: between 4,000 and 5,500 tokens at the start and 30 to 900 with each later message. The rest is one search away.

- **Works from any account.** The knowledge lives on the Mac, not in the account: just add the connector to the other account. Jobs too: write "continua" there and it picks up where this one stopped.
- **Two conversations at once don't mix**, even from different accounts: each has its own folder and its own job.
- **Passwords.** From past conversations only your messages and the final replies are kept, without command output. Anything shaped like a password or key is masked, but one written in an unusual way may slip through. These copies are deleted when Ponte closes (or, if it crashes, the next time it opens).
- **Notes describe how things were that day.** The chat is told to say where each fact came from, to check before stating how things are now, and to say "I couldn't find it" instead of making things up.

## Turning the questions off

With whole-Mac access on, the panel has a "Tirar todas as perguntas" button. From then on nothing opens a window and there is no barrier: deleting for good, publishing, sending messages, reading passwords and keys. Only commands that wipe the disk or your whole home folder stay blocked. If the chat makes a mistake, or a page tricks it, the damage happens without you seeing it. The button exists only in the panel on this Mac and asks for confirmation; nobody can turn it on over the internet. "Voltar a perguntar" restores everything.

## Is it the same as Claude Code?

For the work on the Mac, it does the same. `igualdade.py` runs 31 everyday tasks (heredocs, git, venv, large outputs, PDFs, notebooks, long commands, project rules) and checks that the result is the one Claude Code gives. Version 3.3.0 passes all of them.

The rest does not depend on Ponte and will never be the same:

- The model and the base instructions are claude.ai's. You pick the model in the chat.
- claude.ai decides how long it works in each reply and when you reach your usage limit.
- There are no subagents, hooks or plan mode.
- Files you attach in the chat do not reach the Mac. Put them in a folder.
- A single call can take up to three and a half minutes, or 80 seconds with the temporary address. Longer commands carry on in the background and the chat is told when they finish.
- The Mac must be on. Ponte stops it from falling asleep on its own while the chat works, and for up to 15 minutes after.

If you want Claude Code itself in the browser or on your phone, use [Remote Control](https://code.claude.com/docs/en/remote-control): run `claude remote-control` in a folder on this Mac. It needs a paid plan.

## How you know it is Claude

The panel shows where the last request came from, and the log keeps that next to every command. Once Claude has connected for the first time, Ponte only accepts requests from [Anthropic's servers](https://platform.claude.com/docs/en/api/ip-addresses) or from devices in your own Tailscale network. If someone tries your key from anywhere else, it refuses and tells you in the panel. If it was you, there is a button there to allow it.

Two things this does not do: those servers are shared by every Claude customer, so anyone with the address and the key can still add them to their own Claude; and Ponte knows the request comes from Claude, not which model sent it. You see that in the chat.

## What it asks before doing

| Access | Asks? | Can |
|---|---|---|
| `ler` (read) | No | Read the chosen folders and run commands that change nothing. No internet. |
| `projeto` (project) | Yes, can be allowed for 1 hour | Write in the chosen folders, install packages, run tests. Deleting always asks. |
| `mac` | Yes, always | Anything your terminal can do. Read the command before you allow it. |

**Whole Mac:** a button in the panel lets the chat read, change and run anything without asking. It still asks before deleting, publishing, touching passwords or keys, sending messages, setting programs to start by themselves or using administrator powers. Only in this mode can it click and type inside apps. It also follows what you already have for Claude Code: `~/.claude/CLAUDE.md`, skills, commands and memories. The risk: those questions recognise a command by its text, so they catch mistakes, not attacks. If a page or a file tricks the chat, or someone gets the address and the key, they can copy or damage things without you seeing it.

macOS itself (`sandbox-exec`) enforces the first two levels. In the permission window, **Autorizar** means allow and **Recusar** means refuse. Closing it, pressing Enter or not answering in time counts as **no**: you have 40 seconds, or 2 minutes with a fixed address.

Passwords, keys and `.env` files stay closed, unless you allow a `mac` command that opens them.

## If the conversation ends halfway

Ponte saves the work at every step: what you asked, what you decided, what is done, what is left, the files changed and the last commands. It does not save the conversation itself, because it cannot see it. In a new chat with Ponte connected, just write `continue`. In a chat without it, copy or download the file from the panel. Use one chat at a time.

## Before you use it

- Anyone with the address **and** the key can use this Mac from a Claude of their own. Do not share them. If in doubt, turn it off: both stop working at once.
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
