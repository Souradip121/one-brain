![Momo the red panda holds up a glowing brain/ folder while four robot agents plug into it](docs/images/hero.jpg)

# one-brain

**One folder of Markdown. Every AI agent. Same memory.**

Models leapfrog each other every few weeks. If your memory lives in one app's chat history, every switch is a house move where the boxes stay behind. Keep the memory in a folder you own instead, and treat every agent as a guest who follows the same house rules.

one-brain is a small starter kit for that folder:

- **A vault template.** Plain Markdown folders that also open as an [Obsidian](https://obsidian.md) vault.
- **One shared rulebook,** `AGENTS.md`, plus tiny adapter files so Claude, Gemini, Cursor and Copilot all find it.
- **`brain.py`,** a single-file Python CLI with zero dependencies. It checks the vault's hygiene, appends log lines safely, writes handoff notes between agents, and scans for secrets before every commit.

It accompanies the Medium post *"Stop Marrying One AI. Give Them All the Same Brain."* by Souradip Pal.

## How it fits together

```mermaid
flowchart LR
    subgraph guests["Guests: any agent"]
        claude["Claude Code"]
        codex["ChatGPT / Codex"]
        gemini["Gemini / Antigravity"]
        cursor["Cursor"]
        copilot["GitHub Copilot"]
        grok["Grok and others"]
    end
    claude --> a1["CLAUDE.md"]
    gemini --> a2["GEMINI.md"]
    cursor --> a3[".cursor/rules/one-brain.mdc"]
    copilot --> a4[".github/copilot-instructions.md"]
    a1 & a2 & a3 & a4 --> rules["AGENTS.md<br/>the shared rulebook"]
    codex -- "reads it natively" --> rules
    grok -- "'Read AGENTS.md first'" --> rules
    rules --> vault["The vault<br/>Notes/Context Map.md · Projects/ · People/<br/>Daily/ · Inbox/ · Meetings/ · _system/"]
    vault --> git[("Git history<br/>the undo button")]
```

Every guest gets a key (an adapter of three to six lines) to the same door: `AGENTS.md`. Everything durable lives in the vault. Git remembers every change, so any bad write is one `git revert` away.

## Quickstart (10 minutes)

### Option A: let your agent do it

Paste this into Claude Code, Codex, Gemini CLI, Cursor, or any agent that can read files and run commands:

```text
Set up a shared Markdown brain for my AI agents using https://github.com/Souradip121/one-brain. Read SETUP.md and follow it step by step. Ask me before you create a git repo, publish, send, delete or overwrite anything.
```

The agent asks you four questions (name, time zone, role, top three projects), creates your first pages, writes the first Context Map and runs the checks. [SETUP.md](SETUP.md) is the script it follows, including a fallback for chat-only assistants.

### Option B: do it by hand

You need Python 3.9+ and Git.

```bash
git clone https://github.com/Souradip121/one-brain
python one-brain/tools/brain.py init ~/brain --git
```

Then:

1. Open `~/brain` in Obsidian (*Open folder as vault*). Any editor works too.
2. Fill in **About me** at the top of `AGENTS.md`.
3. Check the house: `cd ~/brain && python tools/brain.py check`

`init` never overwrites an existing file (unless you pass `--force`). It copies `tools/` into the vault so the vault is self-contained, and `--git` creates the repository and installs the pre-commit doorman. On Windows, use `python` or `py` from PowerShell or Git Bash; paths like `~/brain` work in both.

Optional alias, so the examples below read nicely:

```bash
alias brain='python ~/brain/tools/brain.py'                  # bash / zsh
function brain { python "$HOME\brain\tools\brain.py" @args }  # PowerShell
```

## What's in the box

```text
one-brain/
├── vault/                          the template that becomes your brain
│   ├── AGENTS.md                   the shared rulebook every agent reads first
│   ├── CLAUDE.md  GEMINI.md        adapters: "Read AGENTS.md. It wins."
│   ├── .cursor/rules/one-brain.mdc
│   ├── .github/copilot-instructions.md
│   ├── Notes/Context Map.md        the map of right now, under 150 lines
│   ├── Projects/  People/          agents append here
│   ├── Daily/  Inbox/  Meetings/   yours: agents only read
│   ├── Templates/  Archive/
│   └── _system/                    write contract, daily refresh, handoffs/
├── tools/
│   ├── brain.py                    the CLI (standard library only)
│   └── hooks/pre-commit            runs the doorman before every commit
├── tests/test_brain.py
├── SETUP.md                        step-by-step script written for an agent
└── README.md
```

## Command cheat sheet

Run commands from inside the vault, or pass `--vault PATH` from anywhere.

| Command | What it does | Example |
|---|---|---|
| `init` | Copy the template into a new vault. Never overwrites. | `python one-brain/tools/brain.py init ~/brain --git` |
| `check` | The housekeeper: rulebook, adapters, map size and age, state blocks, log format and order, frontmatter, secrets. Exit code 1 on errors. | `brain check --quiet` |
| `log` | Append one sourced line, newest first. Refuses duplicates, secrets and human-owned folders. | `brain log "Example Project" "Beta build shipped" --source "release notes" --by codex --next me` |
| `state` | Update only the fields you pass in a project's Current State block and bump `Last verified`. | `brain state "Example Project" --status "beta live" --next-action "collect feedback"` |
| `handoff` | The relay baton: what changed, what to read first, open threads, your note. | `brain handoff --from claude --to codex --note "Pricing page half done"` |
| `scan` | The doorman: look for API keys, tokens, private keys and passwords. Exit code 1 on hits. | `brain scan Notes/ Projects/` |
| `hook install` | Run the doorman before every commit. | `brain hook install` |
| `adapters` | Show which agents are wired up; `--write` adds the missing adapters. | `brain adapters --write` |

## The five house rules

![A dollhouse with rooms for Daily, Projects, People, Meetings and Notes; Momo hands keys to four robot guests](docs/images/03-house.jpg)

1. **Boring rooms.** Plain folders with obvious names: `Projects/`, `People/`, `Daily/`, `Meetings/`. Any agent, and any human, can find anything without a tour.
2. **One map on the fridge.** `Notes/Context Map.md` says what matters right now in under 150 lines. Every session starts there, then opens the real note before claiming anything.
3. **One rulebook, tiny keys.** All the rules live in `AGENTS.md`. Each agent's own file is a three-line pointer, so the rules never drift apart.
4. **Sticky notes, not paint.** Agents append dated, sourced, one-line entries to logs. They never repaint your prose. The only thing they may rewrite is a small, marked Current State block.
5. **Git is the time machine.** One commit per session, prefixed with the agent's name (`claude: ...`, `gemini: ...`). If an agent makes a mess, you roll it back.

## Three helpers

![The doorman, the housekeeper and the relay baton](docs/images/07-three-guards.jpg)

- **The doorman** (`brain scan`, installed as a pre-commit hook) checks everything you are about to commit for API keys, tokens, private keys and password assignments. A hit blocks the commit and shows only the first four characters. A genuine false alarm can carry `brain:allow` on that line.
- **The housekeeper** (`brain check`) walks the house and reports, file by file, what is fine, what is getting stale and what is broken. Run it before every commit; agents are told to.
- **The relay baton** (`brain handoff`) is how one agent passes work to the next. It writes `_system/handoffs/YYYY-MM-DD-HHMM-from-to-to.md` with the pages to read first, the files and log lines that changed since the last handoff (from Git, or from file times without Git), the open threads, and a free-text note.

## What a page looks like

```markdown
## Current State
<!-- brain:state:start -->
Status: beta build ready, recruiting testers
Blockers: none
Next action: send the TestFlight invite to the first five testers
Owner: me
Last verified: 2026-12-12
<!-- brain:state:end -->

## Work Log
- 2026-12-12 · Beta build uploaded to TestFlight · source: build log · by: codex · next: me
- 2026-12-11 · Drafted the tester invite email (not sent) · source: chat with me · by: claude · next: me
```

The full rules are in [vault/_system/write-contract.md](vault/_system/write-contract.md). The morning routine any agent can run is [vault/_system/daily-refresh.md](vault/_system/daily-refresh.md).

## Agent compatibility

Many tools now read `AGENTS.md` on their own; the adapters cover the ones that look somewhere else first. If your tool reads a different file, add a three-line adapter that points at `AGENTS.md` and `brain adapters` will show it.

| Agent | File it reads | Status |
|---|---|---|
| Claude Code | `CLAUDE.md` → `AGENTS.md` | adapter included |
| OpenAI Codex (CLI, IDE, cloud) | `AGENTS.md` | native |
| Gemini CLI | `GEMINI.md` → `AGENTS.md` | adapter included |
| Google Antigravity | `GEMINI.md` / `AGENTS.md` | if your version doesn't pick them up, add a workspace rule: "Read AGENTS.md first" |
| Cursor | `.cursor/rules/one-brain.mdc` → `AGENTS.md` | adapter included |
| GitHub Copilot | `.github/copilot-instructions.md` → `AGENTS.md` | adapter included |
| ChatGPT, Grok, other chat apps | whatever you give them | paste "Read AGENTS.md first" and attach or connect the vault |

### Obsidian's own agent tools

Obsidian publishes [official connectors](https://obsidian.md/help/connectors) and [agent skills](https://github.com/obsidianmd/obsidian-skills) that teach agents Obsidian-flavoured Markdown, bases and canvas files. They pair well with one-brain. For Claude Code:

```bash
claude plugin marketplace add obsidianmd/obsidian-skills
claude plugin install obsidian@obsidian-skills
```

## Privacy

- Whatever an agent reads is sent to that model's provider. Point agents at the vault, not at your whole disk, and keep anything you would not paste into a chat out of it.
- Secrets never belong in the vault. The doorman catches the obvious ones; it is a seatbelt, not a vault door.
- If you push the vault anywhere, make it a **private** remote. Your memory is not open source.

## Running the tests

```bash
python -m unittest discover -s tests
python tools/brain.py check --vault vault
```

Fake secrets in the tests are assembled at runtime, so scanning this repository finds nothing.

## Credits

- **Timour Kosters** for the post and template that started this: [obsidian-agent-backend](https://github.com/timkosters/obsidian-agent-backend), the idea of an Obsidian vault as the backend for your agents. one-brain is written from scratch and adds adapters for Gemini, Cursor and Copilot, the `brain.py` CLI (housekeeper, safe log appends, relay-baton handoffs) and the pre-commit doorman.
- **Illustrations:** Momo the red panda and friends, made with Nano Banana 3 in Google AI Studio. More in [docs/images](docs/images).
- **Obsidian** for the [connectors](https://obsidian.md/help/connectors) and [obsidian-skills](https://github.com/obsidianmd/obsidian-skills).

## License

[MIT](LICENSE) © 2026 Souradip Pal
