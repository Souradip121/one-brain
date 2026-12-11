# Write contract

The exact rules every agent follows when it writes to this vault. `python tools/brain.py check` enforces them, and `brain.py log` and `brain.py state` follow them for you.

## 1. The Current State block (project pages)

Each page in `Projects/` has one block like this:

```markdown
## Current State
<!-- brain:state:start -->
Status: beta build ready, recruiting testers
Blockers: none
Next action: send the tester invite
Owner: me
Last verified: 2026-12-12
<!-- brain:state:end -->
```

- It must hold all five fields: `Status:`, `Blockers:`, `Next action:`, `Owner:`, `Last verified:`.
- `Last verified` is a `YYYY-MM-DD` date. Any agent that touches the block sets it to today, even if nothing else changed ("I checked, still true").
- This block is the **only** region of a page that an agent may replace. Rewrite the lines inside the markers; never the markers themselves.
- Shortcut: `python tools/brain.py state "Example Project" --status "..." --next-action "..."` changes only the fields you pass and bumps the date.
- `check` reports a missing block or field as an error and a block older than 14 days as a warning (`--stale-days N` to change it).

## 2. Append-only sections

| Page type | Append-only sections |
|---|---|
| `Projects/` | `## Work Log`, `## Key Decisions` |
| `People/` | `## Interaction History` |

Every entry is exactly one line, in this format:

```text
- YYYY-MM-DD · <what happened> · source: <where it came from> · by: <agent> · next: <owner or "unowned">
```

- The separator is a space, a middle dot (`·`), and a space.
- `source` says where the fact came from: an email subject, a calendar event, `[[Meetings/2026-12-11 Kickoff]]`, a URL, "chat with me".
- `by` is the agent's name (`claude`, `codex`, `gemini`, `cursor`, `copilot`, `grok`) or `me` for the human.
- `next` names who owns the follow-up, or `unowned`.
- Newest first. The newest entry sits directly under the heading.
- Older entries are never edited, reordered or deleted. If an entry was wrong, add a new one that corrects it.
- Shortcut: `python tools/brain.py log "Example Project" "Beta build uploaded" --source "build log" --by codex --next me`. It puts the line in the right place, refuses duplicates, refuses anything that looks like a secret, and reads the note back.
- `check` reports a malformed line or dates out of order as errors, and a date in the future as a warning.

## 3. Everything else is human prose

Headings, paragraphs, quotes, lists and frontmatter outside the two areas above belong to the human. Do not rewrite, reformat, "tidy" or summarize them. If you think something there is out of date, say so in chat or log it.

## 4. Things that need the human's OK

- Creating a new project or person page.
- Moving a page to `Archive/`.
- Renaming or deleting any file or folder.
- Writing anywhere in `Daily/`, `Inbox/`, `Meetings/` or `Templates/` (agents read these; `brain.py log` refuses to write there).

New pages start from `Templates/` and need frontmatter with `created` and `tags`.

## 5. How to write

1. Read the whole note first, not just the section you plan to change.
2. Check for duplicates: is this fact already logged, maybe in other words?
3. Write the smallest change that records the fact.
4. Read the note back and confirm it says what you meant.
5. At the end of the session, run `python tools/brain.py check`, then commit with your name as the prefix (`claude: ...`).
