# SETUP.md: instructions for the AI agent doing the setup

You are setting up **one-brain** for a human: one folder of Markdown that every AI agent they use will share as long-term memory. Follow the steps in order. Keep your messages short and friendly; the human should be done in about ten minutes.

**Ask before you:** create a git repository, add a remote, publish or push anything, send anything, delete anything, or overwrite an existing file. Everything else in this script you may simply do.

## Step 0. Check what you can do

- If you can read and write files and run shell commands, follow Steps 1 to 8.
- If you can only chat (no file access), skip to [Chat-only fallback](#chat-only-fallback).

Check for Python 3.9+ (`python --version`, `python3 --version` or `py --version`) and Git (`git --version`). If Python is missing, you can still do everything by copying files by hand; just skip the `brain.py` commands and follow `vault/_system/write-contract.md` yourself.

## Step 1. Get the template and create the vault

1. If the one-brain repo is not on this machine yet, clone it somewhere temporary, for example: `git clone https://github.com/Souradip121/one-brain`
2. Ask the human where the vault should live. Suggest `~/brain`. If the folder already exists and is not empty, say so; `init` never overwrites files, but they should know.
3. Create the vault **without** git for now (Step 6 asks about git):

   ```bash
   python one-brain/tools/brain.py init ~/brain
   ```

4. Work inside the vault from now on (`cd ~/brain`). It contains its own copy of `tools/brain.py`.

## Step 2. Ask four questions

Ask these together, in one message:

1. What should I call you?
2. What time zone are you in?
3. What is your role, in one line?
4. What are your top three projects right now? For each, is there one person who matters most to it?

Write the answers into the **About me** section of `AGENTS.md`. Change nothing else in that file. Use [[wikilinks]] for the projects, for example `[[Website Relaunch]]`.

## Step 3. Create the first project and person pages

Show the human the list of pages you plan to create (one per project, one per person) and get a yes. Then, for each:

1. Copy `Templates/Project.md` to `Projects/<Project Name>.md` (or `Templates/Person.md` to `People/<Full Name>.md`).
2. Replace `{{title}}` with the page name and `{{date}}` with today's date (`YYYY-MM-DD`).
3. Write one or two sentences of prose under the title from what the human told you, then ask if it reads right. That prose is theirs from now on.
4. Fill the Current State block for projects:

   ```bash
   python tools/brain.py state "<Project Name>" --status "<one line>" --next-action "<one concrete step>" --owner me
   ```

5. Add a first log line:

   ```bash
   python tools/brain.py log "<Project Name>" "Page created during one-brain setup" --source "setup conversation" --by <your-agent-name> --next me
   ```

Then ask whether to delete `Projects/Example Project.md` and `People/Example Person.md` or move them to `Archive/`. Do what they choose; if they do not answer, leave the examples alone.

## Step 4. Write the first Context Map

Rewrite `Notes/Context Map.md` from what you now know:

- **Priorities**: up to three, in the human's words.
- **Active projects**: one line each, `[[Project Name]]: status. Next: next action.`
- **Key people**: one line each, with a wikilink.
- **Open threads**: anything waiting on someone. Empty is fine.
- **Recently decided**: leave empty or note decisions the human mentioned.

Keep the comment at the top, keep it under 150 lines, and set `Last refreshed: <today> by <your-agent-name>`.

## Step 5. Run the housekeeper

```bash
python tools/brain.py check
```

Fix every error (`✗` or `[err]`). Warnings (`⚠` or `[warn]`) are fine to explain instead of fix. Run it again until it reports `0 errors`.

## Step 6. Git: the undo button (ask first)

Ask: *"Can I make this folder a Git repository? Every change then has an undo, and a check blocks secrets before they are saved."*

If yes:

```bash
git init
python tools/brain.py hook install
git add -A
git commit -m "<your-agent-name>: set up one-brain"
```

If the doorman blocks the commit, remove the secret it found; never use `--no-verify`.

**Remotes.** Do not add one unless the human asks. If they want a backup, recommend a **private** repository on GitHub, GitLab or similar, explain that anything pushed lives on that service, and let them create it or confirm each command. Never make it public.

## Step 7. Connect the other agents

Tell the human how each of their tools finds the rulebook:

- **Claude Code** reads `CLAUDE.md`. **Gemini CLI / Antigravity** read `GEMINI.md`. **Cursor** reads `.cursor/rules/one-brain.mdc`. **GitHub Copilot** reads `.github/copilot-instructions.md`. All of them point at `AGENTS.md`.
- **Codex** reads `AGENTS.md` natively.
- **ChatGPT, Grok and other chat apps**: start a session with "Read AGENTS.md first", then attach or connect the vault files.
- Run `python tools/brain.py adapters` to show which adapters exist.
- Optional for Obsidian users with Claude Code: `claude plugin marketplace add obsidianmd/obsidian-skills`, then `claude plugin install obsidian@obsidian-skills`.

## Step 8. Hand over

Write a relay baton for whichever agent comes next:

```bash
python tools/brain.py handoff --from <your-agent-name> --to any --note "one-brain set up today. Start with the Context Map."
```

Then send the human a short message along these lines:

> Your brain is ready at `~/brain`.
> - Open it in Obsidian with *Open folder as vault*.
> - Every agent reads `AGENTS.md` first; edit **About me** there whenever things change.
> - Each morning, ask any agent: "Run the daily refresh in `_system/daily-refresh.md`."
> - Before switching agents, run `python tools/brain.py handoff --from <me> --to <next>`.
> - `python tools/brain.py check` tells you if anything needs tidying.

## Chat-only fallback

If you cannot touch files, help the human do it by hand:

1. Ask the four questions from Step 2.
2. Tell them to download the repository as a ZIP from https://github.com/Souradip121/one-brain (*Code → Download ZIP*), unzip it, and rename the `vault` folder to `brain` somewhere they like.
3. Give them three complete files to paste, each in its own code block:
   - `AGENTS.md` with **About me** filled in (copy the rest of the file unchanged from the template they downloaded, or ask them to paste it to you).
   - `Notes/Context Map.md` written as in Step 4.
   - One project page per project, built from `Templates/Project.md`, with a filled Current State block and one Work Log line in the exact format: `- YYYY-MM-DD · Page created during one-brain setup · source: setup conversation · by: <your-agent-name> · next: me`
4. Suggest they install Python and Git later so agents with file access can run `brain.py check` and keep things tidy.
5. End with the hand-over message from Step 8.
