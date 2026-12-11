#!/usr/bin/env python3
"""brain.py - the one-brain command line. Keeps a shared Markdown vault tidy for every AI agent.

Standard library only. Python 3.9+. Works on Windows, macOS and Linux.

Usage:
  python tools/brain.py init DEST [--git] [--force]        copy the vault template into DEST
  python tools/brain.py check [--stale-days N] [--quiet]   the housekeeper: lint the vault
  python tools/brain.py log PAGE TEXT --source S --by AGENT [--next OWNER]
                            [--section NAME] [--date YYYY-MM-DD]
                                                           append one sourced line, newest first
  python tools/brain.py state PAGE [--status S] [--blockers B] [--next-action N] [--owner O]
                                                           update a project's Current State block
  python tools/brain.py handoff --from A --to B [--since REF] [--note TEXT]
                                                           the relay baton: a note for the next agent
  python tools/brain.py scan [PATHS...] [--staged]        the doorman: look for secrets
  python tools/brain.py hook install [--force]            run the doorman before every git commit
  python tools/brain.py adapters [--write]                list (or create) the agent adapter files

Every command takes --vault PATH. Default: the nearest folder at or above the current
directory that contains AGENTS.md, otherwise the current directory.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import date, datetime
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Sequence, Tuple

TOOLS_DIR = Path(__file__).resolve().parent
TEMPLATE_DIR = TOOLS_DIR.parent / "vault"

CONTEXT_MAP = "Notes/Context Map.md"
CONTEXT_MAP_MAX_LINES = 150
CONTEXT_MAP_STALE_DAYS = 7
HANDOFF_DIR = "_system/handoffs"
READ_ONLY_FOLDERS = ("Daily", "Inbox", "Meetings", "Templates", "Archive")
DEFAULT_SECTION = {"Projects": "Work Log", "People": "Interaction History"}
APPEND_ONLY = {"Projects": ("Work Log", "Key Decisions"), "People": ("Interaction History",)}
ADAPTERS = (
    ("CLAUDE.md", "Claude Code"),
    ("GEMINI.md", "Gemini CLI / Antigravity"),
    (".cursor/rules/one-brain.mdc", "Cursor"),
    (".github/copilot-instructions.md", "GitHub Copilot"),
)
FALLBACK_ADAPTER = (
    "Read and follow AGENTS.md at the root of this vault before doing anything else. "
    "It wins over this file.\n"
)
CURSOR_FRONTMATTER = "---\ndescription: one-brain shared memory. Read AGENTS.md first.\nalwaysApply: true\n---\n\n"
STATE_START = "<!-- brain:state:start -->"
STATE_END = "<!-- brain:state:end -->"
STATE_FIELDS = ("Status", "Blockers", "Next action", "Owner", "Last verified")
SEP = " \u00b7 "  # the middle dot that separates log-entry fields
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"  # git's built-in empty tree
SKIP_DIRS = {".git", ".trash", "node_modules", "__pycache__", ".venv", "venv"}
NOTE_SUFFIXES = (".md", ".mdc")
MAX_SCAN_BYTES = 2_000_000

ENTRY_RE = re.compile(
    r"^[-*] (\d{4}-\d{2}-\d{2}) \u00b7 (.+?) \u00b7 source: (.+?) \u00b7 by: (.+?) \u00b7 next: (.+?)\s*$"
)
BULLET_RE = re.compile(r"^\s*[-*+]\s")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
FIELD_RE = re.compile(r"^(\s*(?:[-*]\s+)?)(status|blockers|next action|owner|last verified)\s*:[ \t]*(.*?)\s*$", re.I)
FM_KEY_RE = re.compile(r"^([A-Za-z_][\w-]*)\s*:")
REFRESHED_RE = re.compile(r"Last refreshed:\s*(\S+)", re.I)

# (name, pattern, strong). Strong hits are errors; the generic one is a warning in `check`.
# Every hit blocks `scan` (and so the pre-commit hook) unless its line contains "brain:allow".
SECRET_PATTERNS = (
    ("AWS access key ID", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), True),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}"), True),
    ("Anthropic API key", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{20,}"), True),
    ("OpenAI API key", re.compile(r"\bsk-(?!ant-)(?:proj-)?[A-Za-z0-9_\-]{20,}"), True),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36}\b"), True),
    ("GitHub fine-grained token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,}"), True),
    ("Slack token", re.compile(r"\bxox[abpors]-[A-Za-z0-9-]{10,}"), True),
    ("Stripe live key", re.compile(r"\b[rs]k_live_[A-Za-z0-9]{16,}"), True),
    ("private key block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), True),
    ("JSON Web Token", re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"), True),
    ("password or key assignment", re.compile(
        r"(?i)\b(?:password|passwd|secret|api[_-]?key|token)\b[\"']?\s*[:=]\s*[\"']?([^\s\"'`]{12,})"), False),
)


class BrainError(Exception):
    """A problem the user can fix; printed without a traceback."""


# ----------------------------------------------------------------------------- helpers

def parse_day(text: str) -> Optional[date]:
    """Parse a strict YYYY-MM-DD date, or return None."""
    text = text.strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def read_note(path: Path) -> Tuple[str, str]:
    """Read UTF-8 text exactly as stored. Returns (text, newline style)."""
    with open(path, encoding="utf-8", newline="") as handle:
        text = handle.read()
    return text, ("\r\n" if "\r\n" in text else "\n")


def write_note(path: Path, text: str) -> None:
    """Write UTF-8 text atomically, without translating newlines."""
    tmp = path.with_name(path.name + ".brain-tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)
    os.replace(tmp, path)


def rel(vault: Path, path: Path) -> str:
    """Path relative to the vault, with forward slashes."""
    for a, b in ((path, vault), (path.resolve(), vault.resolve())):
        try:
            return a.relative_to(b).as_posix()
        except ValueError:
            continue
    return path.as_posix()


def shown(path: Path) -> str:
    """Path relative to the current directory when possible (for scan output)."""
    try:
        return Path(os.path.relpath(path)).as_posix()
    except ValueError:  # different drive on Windows
        return path.as_posix()


def iter_files(root: Path) -> Iterator[Path]:
    """Yield files under root (or root itself), skipping VCS, caches and trash."""
    if root.is_file():
        yield root
        return
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            yield Path(dirpath) / name


def note_files(vault: Path, folder: str) -> List[Path]:
    """Markdown notes in a folder, skipping any Templates/ or Archive/ inside it."""
    base = vault / folder
    if not base.is_dir():
        return []
    return [p for p in iter_files(base) if p.suffix == ".md"
            and not {part.lower() for part in p.relative_to(base).parts[:-1]} & {"templates", "archive"}]


def is_log_page(name: str) -> bool:
    return name.endswith(".md") and name.split("/")[0] in DEFAULT_SECTION


def find_vault(explicit: Optional[str]) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    here = Path.cwd().resolve()
    for folder in (here, *here.parents):
        if (folder / "AGENTS.md").is_file():
            return folder
    return here


def require_vault(args: argparse.Namespace) -> Path:
    if not args.vault_path.is_dir():
        raise BrainError(f"vault folder not found: {args.vault_path}")
    return args.vault_path


def status_marks() -> Dict[str, str]:
    """Unicode marks when the terminal can print them, ASCII otherwise (e.g. cp1252)."""
    fancy = {"ok": "\u2713", "warn": "\u26a0", "err": "\u2717"}
    try:
        "".join(fancy.values()).encode(getattr(sys.stdout, "encoding", None) or "utf-8")
    except (UnicodeEncodeError, LookupError):
        return {"ok": "[ok]", "warn": "[warn]", "err": "[err]"}
    return fancy


def git(cwd: Path, *args: str) -> Optional[str]:
    """Run git in cwd. Returns stdout, or None if git is missing or the command fails."""
    try:
        res = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True)
    except OSError:  # git is not installed
        return None
    return res.stdout.decode("utf-8", errors="replace") if res.returncode == 0 else None


def git_toplevel(path: Path) -> Optional[Path]:
    out = git(path, "rev-parse", "--show-toplevel")
    return Path(out.strip()) if out and out.strip() else None


# ----------------------------------------------------------------------------- markdown structure

def find_section(lines: Sequence[str], name: str) -> Optional[Tuple[int, int]]:
    """(heading index, end index) of the first heading called `name`, ignoring code fences."""
    target, start, level, in_fence = name.strip().lower(), None, 0, False
    for i, raw in enumerate(lines):
        line = raw.rstrip("\r\n")
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        match = None if in_fence else HEADING_RE.match(line)
        if not match:
            continue
        if start is None:
            if match.group(2).strip().lower() == target:
                start, level = i, len(match.group(1))
        elif len(match.group(1)) <= level:
            return start, i
    return (start, len(lines)) if start is not None else None


def section_bullets(lines: Sequence[str], start: int, end: int) -> List[Tuple[int, str]]:
    """(index, line) for every bullet between a heading and the section end, skipping HTML comments."""
    found, in_comment = [], False
    for i in range(start + 1, end):
        line = lines[i].rstrip("\r\n")
        stripped = line.strip()
        if in_comment:
            in_comment = "-->" not in stripped
            continue
        if stripped.startswith("<!--"):
            in_comment = "-->" not in stripped[4:]
            continue
        if BULLET_RE.match(line):
            found.append((i, line))
    return found


def frontmatter_end(lines: Sequence[str]) -> int:
    """Index just after the closing '---' of YAML frontmatter, or 0 if there is none."""
    if lines and lines[0].lstrip("\ufeff").strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() in ("---", "..."):
                return i + 1
    return 0


def frontmatter_keys(lines: Sequence[str]) -> Optional[set]:
    end = frontmatter_end(lines)
    if not end:
        return None
    return {m.group(1).lower() for m in (FM_KEY_RE.match(line) for line in lines[1:end - 1]) if m}


def find_state_block(lines: Sequence[str]) -> Optional[Tuple[int, int]]:
    start = None
    for i, raw in enumerate(lines):
        if raw.strip() == STATE_START and start is None:
            start = i
        elif raw.strip() == STATE_END and start is not None:
            return start, i
    return None


def read_state(lines: Sequence[str], block: Tuple[int, int]) -> Dict[str, Tuple[int, str]]:
    """Field name -> (line index, value) inside the state block."""
    names = {name.lower(): name for name in STATE_FIELDS}
    fields = {}
    for i in range(block[0] + 1, block[1]):
        match = FIELD_RE.match(lines[i].rstrip("\r\n"))
        if match:
            fields[names[match.group(2).lower()]] = (i, match.group(3))
    return fields


def resolve_page(vault: Path, page: str) -> Path:
    """A path (relative to the vault or cwd) or a note name looked up in Projects/ then People/."""
    if not page.strip():
        raise BrainError("PAGE is empty")
    raw = Path(page).expanduser()
    for base in ([raw] if raw.is_absolute() else [vault / raw, Path.cwd() / raw]):
        for candidate in (base, base.with_name(base.name + ".md")):
            if candidate.is_file():
                return candidate.resolve()
    wanted = raw.name.lower().removesuffix(".md")
    for folder in DEFAULT_SECTION:
        for path in note_files(vault, folder):
            if path.stem.lower() == wanted:
                return path.resolve()
    raise BrainError(f"no note called {page!r} in Projects/ or People/ (new pages need the human's OK)")


def writable_folder(vault: Path, page: Path) -> str:
    """The page's top folder, refusing folders that belong to the human."""
    try:
        parts = page.relative_to(vault.resolve()).parts
    except ValueError:
        raise BrainError(f"{page} is outside the vault ({vault})") from None
    top = parts[0] if len(parts) > 1 else ""
    for folder in READ_ONLY_FOLDERS:
        if top.lower() == folder.lower():
            raise BrainError(f"{folder}/ belongs to the human: agents read it but never write to it")
    return next((name for name in DEFAULT_SECTION if name.lower() == top.lower()), top)


def one_line(value: str, flag: str) -> str:
    if "\n" in value or "\r" in value:
        raise BrainError(f"{flag} must be a single line")
    if not value.strip():
        raise BrainError(f"{flag} is empty")
    return value.strip()


def refuse_secrets(*values: str) -> None:
    for _, name, masked, _ in scan_text("\n".join(values)):
        raise BrainError(f"refusing to write: that looks like a {name} ({masked}). Secrets never go in the vault.")


# ----------------------------------------------------------------------------- the doorman

def mask(value: str) -> str:
    return value[:4] + "****"


def scan_text(text: str) -> List[Tuple[int, str, str, bool]]:
    """(line number, pattern name, masked match, strong) for every likely secret."""
    hits = []
    for number, line in enumerate(text.splitlines(), 1):
        if "brain:allow" in line:
            continue
        line_hits = []
        for name, pattern, strong in SECRET_PATTERNS:
            if not strong and line_hits:
                continue  # already flagged by a specific pattern
            for match in pattern.finditer(line):
                value = match.group(1) if pattern.groups else match.group(0)
                line_hits.append((number, name, mask(value), strong))
        hits.extend(line_hits)
    return hits


def read_text_file(path: Path) -> Optional[str]:
    """File content as text, or None for unreadable, huge or binary files."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if len(data) > MAX_SCAN_BYTES or b"\0" in data[:8192]:
        return None
    return data.decode("utf-8", errors="replace")


def staged_files(vault: Path) -> List[Tuple[str, str]]:
    """(path, staged content) for every added, copied or modified file in the git index."""
    top = git_toplevel(vault)
    if top is None:
        raise BrainError("--staged needs a git repository")
    names = [n for n in (git(top, "diff", "--cached", "--name-only", "--diff-filter=ACM", "-z") or "").split("\0")
             if n and "\n" not in n]
    if not names:
        return []
    # One `git cat-file --batch` call reads every staged blob (":path" means "the version in the index").
    proc = subprocess.run(["git", "-C", str(top), "cat-file", "--batch"], capture_output=True,
                          input="".join(f":{name}\n" for name in names).encode("utf-8"))
    if proc.returncode != 0:
        raise BrainError("could not read the staged files from git")
    data, pos, staged = proc.stdout, 0, []
    for name in names:
        end = data.index(b"\n", pos)
        header, pos = data[pos:end].split(), end + 1
        if not header or header[-1] == b"missing":
            continue
        size = int(header[-1])
        blob, pos = data[pos:pos + size], pos + size + 1
        if header[1] == b"blob" and size <= MAX_SCAN_BYTES and b"\0" not in blob[:8192]:
            staged.append((name, blob.decode("utf-8", errors="replace")))
    return staged


def cmd_scan(args: argparse.Namespace) -> int:
    if args.staged:
        targets = staged_files(args.vault_path)
    else:
        targets = []
        for root in [Path(p) for p in args.paths] or [require_vault(args)]:
            if not root.exists():
                raise BrainError(f"no such file or folder: {root}")
            for path in iter_files(root):
                if ".obsidian" in path.parts and path.suffix in (".js", ".css"):
                    continue  # plugin code, not notes
                text = read_text_file(path)
                if text is not None:
                    targets.append((shown(path), text))
    hits, files_hit = 0, 0
    for label, text in targets:
        found = scan_text(text)
        files_hit += bool(found)
        for number, name, masked, _ in found:
            hits += 1
            print(f"{label}:{number}: {name}: {masked}")
    if hits:
        verdict = "Commit blocked. " if args.staged else ""
        print(f"doorman: {hits} possible secret(s) in {files_hit} file(s). {verdict}Remove them, "
              "or add 'brain:allow' to a line that is a false alarm.", file=sys.stderr)
        return 1
    print(f"doorman: clean ({len(targets)} file(s) scanned)")
    return 0


# ----------------------------------------------------------------------------- the housekeeper

class Report:
    """Check results grouped by file, printed in the order they were found."""

    def __init__(self) -> None:
        self.groups: Dict[str, List[Tuple[str, str]]] = {}

    def add(self, group: str, level: str, message: str) -> None:
        self.groups.setdefault(group, []).append((level, message))

    def count(self, level: str) -> int:
        return sum(1 for items in self.groups.values() for lvl, _ in items if lvl == level)

    def render(self, quiet: bool) -> str:
        marks, out = status_marks(), []
        for group, items in self.groups.items():
            shown_items = [(lvl, msg) for lvl, msg in items if not quiet or lvl != "ok"]
            if shown_items:
                out.append(group)
                out.extend(f"  {marks[lvl]} {msg}" for lvl, msg in shown_items)
        return "\n".join(out)


def adapter_status(vault: Path) -> List[Tuple[str, str, str]]:
    """(path, agent, state) per adapter; state is ok, stray (no AGENTS.md mention) or missing."""
    result = []
    for path, agent in ADAPTERS:
        if path.endswith(".mdc"):
            candidates = sorted((vault / ".cursor" / "rules").glob("*.mdc"))
        else:
            candidates = [vault / path] if (vault / path).is_file() else []
        if not candidates:
            result.append((path, agent, "missing"))
            continue
        pointing = [c for c in candidates if "AGENTS.md" in (read_text_file(c) or "")]
        result.append((rel(vault, (pointing or candidates)[0]), agent, "ok" if pointing else "stray"))
    return result


def check_rulebook(vault: Path, report: Report) -> None:
    if (vault / "AGENTS.md").is_file():
        report.add("AGENTS.md", "ok", "shared rulebook present")
    else:
        report.add("AGENTS.md", "err", "missing: this is the rulebook every adapter points to")
    for path, agent, state in adapter_status(vault):
        if state == "ok":
            report.add(path, "ok", f"{agent} adapter points at AGENTS.md")
        elif state == "stray":
            report.add(path, "err", f"{agent} adapter does not mention AGENTS.md")
        else:
            report.add(path, "warn", f"no {agent} adapter (fix: brain.py adapters --write)")


def check_context_map(vault: Path, report: Report, today: date) -> None:
    path = vault / CONTEXT_MAP
    if not path.is_file():
        report.add(CONTEXT_MAP, "err", "missing: agents read this first every session")
        return
    text = read_note(path)[0]
    count = len(text.splitlines())
    if count > CONTEXT_MAP_MAX_LINES:
        report.add(CONTEXT_MAP, "warn", f"{count} lines; keep it under {CONTEXT_MAP_MAX_LINES} by linking out")
    else:
        report.add(CONTEXT_MAP, "ok", f"{count} lines (limit {CONTEXT_MAP_MAX_LINES})")
    match = REFRESHED_RE.search(text)
    day = parse_day(match.group(1)) if match else None
    if day is None:
        report.add(CONTEXT_MAP, "warn", "no 'Last refreshed: YYYY-MM-DD by <agent>' line")
    elif day > today:
        report.add(CONTEXT_MAP, "warn", f"Last refreshed {day} is in the future")
    elif (today - day).days > CONTEXT_MAP_STALE_DAYS:
        report.add(CONTEXT_MAP, "warn", f"last refreshed {day}, {(today - day).days} days ago: run the daily refresh")
    else:
        report.add(CONTEXT_MAP, "ok", f"last refreshed {day}")


def check_state(lines: List[str], group: str, report: Report, today: date, stale_days: int) -> None:
    block = find_state_block(lines)
    if block is None:
        name = group.rsplit("/", 1)[-1][:-3]
        report.add(group, "err", f'no Current State block (fix: brain.py state "{name}" --status ...)')
        return
    fields = read_state(lines, block)
    missing = [name for name in STATE_FIELDS if name not in fields]
    if missing:
        report.add(group, "err", "Current State is missing: " + ", ".join(missing))
    if "Last verified" not in fields:
        return
    raw = fields["Last verified"][1]
    day = parse_day(raw)
    if day is None:
        report.add(group, "err", f"Last verified {raw!r} is not a YYYY-MM-DD date")
    elif day > today:
        report.add(group, "warn", f"Last verified {day} is in the future")
    elif (today - day).days > stale_days:
        report.add(group, "warn", f"Last verified {day} is {(today - day).days} days old (limit {stale_days})")
    elif not missing:
        report.add(group, "ok", f"Current State complete, verified {day}")


def check_log_section(lines: List[str], name: str, group: str, report: Report, today: date) -> None:
    section = find_section(lines, name)
    if section is None:
        return
    problems, count, previous = 0, 0, None
    for index, line in section_bullets(lines, *section):
        match = ENTRY_RE.match(line)
        day = parse_day(match.group(1)) if match else None
        if day is None:
            report.add(group, "err", f"{name}, line {index + 1}: not in entry format: {line.strip()[:60]}")
            problems += 1
            continue
        count += 1
        if day > today:
            report.add(group, "warn", f"{name}, line {index + 1}: date {day} is in the future")
        if previous is not None and day > previous:
            report.add(group, "err", f"{name}, line {index + 1}: {day} is newer than the entry above it; "
                                     "keep newest first")
            problems += 1
        previous = day
    if not problems:
        report.add(group, "ok", f"{name}: {count} entries, newest first")


def check_page(vault: Path, page: Path, kind: str, report: Report, today: date, stale_days: int) -> None:
    group = rel(vault, page)
    lines = read_note(page)[0].splitlines()
    keys = frontmatter_keys(lines)
    missing = [key for key in ("created", "tags") if keys is None or key not in keys]
    if missing:
        report.add(group, "warn", "frontmatter is missing " + " and ".join(missing))
    if kind == "Projects":
        check_state(lines, group, report, today, stale_days)
    for section in APPEND_ONLY[kind]:
        check_log_section(lines, section, group, report, today)


def check_secrets(vault: Path, report: Report) -> int:
    files = [p for p in iter_files(vault) if p.suffix in NOTE_SUFFIXES and ".obsidian" not in p.parts]
    clean = True
    for path in files:
        for number, name, masked, strong in scan_text(read_text_file(path) or ""):
            clean = False
            report.add(rel(vault, path), "err" if strong else "warn", f"line {number}: possible {name} ({masked})")
    if clean:
        report.add("Secrets", "ok", f"doorman found nothing in {len(files)} notes")
    return len(files)


def cmd_check(args: argparse.Namespace) -> int:
    vault, today, report = require_vault(args), date.today(), Report()
    check_rulebook(vault, report)
    check_context_map(vault, report, today)
    for kind in APPEND_ONLY:
        for page in note_files(vault, kind):
            check_page(vault, page, kind, report, today, args.stale_days)
    total = check_secrets(vault, report)
    errors, warnings = report.count("err"), report.count("warn")
    if not args.quiet:
        print(f"one-brain check: {vault}\n")
    body = report.render(args.quiet)
    if body:
        print(body + "\n")
    print(f"{total} files, {errors} errors, {warnings} warnings")
    return 1 if errors else 0


# ----------------------------------------------------------------------------- writing

def insert_position(lines: List[str], section: Tuple[int, int], bullets: List[Tuple[int, str]], day: date) -> int:
    """Index that keeps the section newest first: before the first entry not newer than `day`."""
    for index, line in bullets:
        match = ENTRY_RE.match(line)
        if match and (parse_day(match.group(1)) or date.max) <= day:
            return index
    if bullets:
        return bullets[-1][0] + 1
    position = section[0] + 1
    for i in range(section[0] + 1, section[1]):
        if lines[i].strip():
            position = i + 1
    return position


def cmd_log(args: argparse.Namespace) -> int:
    vault = require_vault(args)
    page = resolve_page(vault, args.page)
    folder = writable_folder(vault, page)  # refuses Daily/, Inbox/, Meetings/ ...
    section = args.section or DEFAULT_SECTION.get(folder)
    if not section:
        raise BrainError("only Projects/ and People/ pages have a default section; pass --section")
    day = parse_day(args.date) if args.date else date.today()
    if day is None:
        raise BrainError(f"--date must be YYYY-MM-DD, got {args.date!r}")
    text, source, by, owner = (one_line(value, flag) for value, flag in (
        (args.text, "TEXT"), (args.source, "--source"), (args.by, "--by"), (args.next, "--next")))
    if any(SEP.strip() in value for value in (text, source, by, owner)):
        raise BrainError("leave out the \u00b7 character: it separates the fields of an entry")
    refuse_secrets(text, source, by, owner)
    entry = f"- {day.isoformat()}{SEP}{text}{SEP}source: {source}{SEP}by: {by}{SEP}next: {owner}"
    if not ENTRY_RE.match(entry):
        raise BrainError("could not build a valid entry from those values")
    body, nl = read_note(page)
    lines = body.splitlines(keepends=True)
    found = find_section(lines, section)
    if found is None:
        if body and not body.endswith(("\n", "\r")):
            body += nl
        if body and not body.endswith(nl * 2):
            body += nl
        body += f"## {section}{nl}{nl}{entry}{nl}"
    else:
        bullets = section_bullets(lines, *found)
        for _, line in bullets:
            match = ENTRY_RE.match(line)
            if match and match.group(1) == day.isoformat() and match.group(2).strip().casefold() == text.casefold():
                raise BrainError(f"already logged on {day}: {text}")
        position = insert_position(lines, found, bullets, day)
        if position > 0 and not lines[position - 1].endswith(("\n", "\r")):
            lines[position - 1] += nl
        new = [entry + nl]
        if position < len(lines) and HEADING_RE.match(lines[position].rstrip("\r\n")):
            new.append(nl)
        lines[position:position] = new
        body = "".join(lines)
    write_note(page, body)
    if entry not in read_note(page)[0]:
        raise BrainError("write failed: the entry was not there when the note was read back")
    print(f"{rel(vault, page)} > {section}\n{entry}")
    return 0


def cmd_state(args: argparse.Namespace) -> int:
    vault = require_vault(args)
    page = resolve_page(vault, args.page)
    if writable_folder(vault, page) != "Projects":
        raise BrainError("Current State blocks live on Projects/ pages only")
    given =(("Status", args.status, "--status"), ("Blockers", args.blockers, "--blockers"),
             ("Next action", args.next_action, "--next-action"), ("Owner", args.owner, "--owner"))
    updates = {name: one_line(value, flag) for name, value, flag in given if value is not None}
    refuse_secrets(*updates.values())
    updates["Last verified"] = date.today().isoformat()
    body, nl = read_note(page)
    lines = body.splitlines(keepends=True)
    block = find_state_block(lines)
    if block is None:
        new = [f"## Current State{nl}", STATE_START + nl]
        new += [f"{name}: {updates.get(name, 'unknown')}{nl}" for name in STATE_FIELDS]
        new.append(STATE_END + nl)
        position = frontmatter_end(lines)
        heading = position
        while heading < len(lines) and not lines[heading].strip():
            heading += 1
        if heading < len(lines) and lines[heading].startswith("# "):
            position = heading + 1
        if position > 0:
            if not lines[position - 1].endswith(("\n", "\r")):
                lines[position - 1] += nl
            if lines[position - 1].strip():
                new.insert(0, nl)
        if position < len(lines) and lines[position].strip():
            new.append(nl)
        lines[position:position] = new
    else:
        fields = read_state(lines, block)
        for name, value in updates.items():
            if name in fields:
                index = fields[name][0]
                prefix = FIELD_RE.match(lines[index].rstrip("\r\n")).group(1)
                lines[index] = f"{prefix}{name}: {value}{nl}"
        lines[block[1]:block[1]] = [f"{name}: {updates.get(name, 'unknown')}{nl}"
                                    for name in STATE_FIELDS if name not in fields]
    write_note(page, "".join(lines))
    reread = read_note(page)[0].splitlines()
    check = find_state_block(reread)
    final = read_state(reread, check) if check else {}
    if final.get("Last verified", (0, ""))[1] != updates["Last verified"]:
        raise BrainError("write failed: Current State did not read back as expected")
    print(f"{rel(vault, page)} > Current State")
    for name in STATE_FIELDS:
        print(f"  {name}: {final[name][1]}" + ("  (updated)" if name in updates else ""))
    return 0


# ----------------------------------------------------------------------------- the relay baton

def git_base(vault: Path, since: Optional[str], previous: Optional[Path]) -> Tuple[str, str]:
    """The commit to diff against, and a human description of the window."""
    if since:
        sha = git(vault, "rev-parse", "--verify", "--quiet", f"{since}^{{commit}}")
        if not sha:
            raise BrainError(f"--since {since!r} is not a commit this repository knows")
        return sha.strip(), f"since {since}"
    if previous is not None:
        sha = (git(vault, "log", "-1", "--format=%H", "--", rel(vault, previous)) or "").strip()
        if sha:
            return sha, f"since the previous handoff ({previous.name})"
    recent = (git(vault, "log", "--since=24 hours ago", "--format=%H") or "").split()
    if recent:
        parent = git(vault, "rev-parse", "--verify", "--quiet", recent[-1] + "^")
        return (parent.strip() if parent else EMPTY_TREE), "in the last 24 hours"
    head = git(vault, "rev-parse", "--verify", "--quiet", "HEAD")
    if head:
        return head.strip(), "since the last commit"
    return EMPTY_TREE, "since the vault was created"


Changes = Tuple[str, List[str], List[Tuple[str, str]]]


def changes_from_git(vault: Path, since: Optional[str], previous: Optional[Path]) -> Changes:
    """(window, changed files, new log entries) using git, uncommitted work included."""
    base, window = git_base(vault, since, previous)
    tracked = set(filter(None, (git(vault, "diff", "--name-only", "--relative", "-z", base, "--") or "").split("\0")))
    untracked = set(filter(None, (git(vault, "ls-files", "--others", "--exclude-standard", "-z") or "").split("\0")))
    files = sorted(f for f in tracked | untracked if not f.startswith(HANDOFF_DIR + "/"))
    entries = []
    for name in filter(is_log_page, files):
        if name in untracked:
            added = read_note(vault / name)[0].splitlines()
        else:
            diff = git(vault, "diff", "-U0", "--relative", base, "--", name) or ""
            added = [line[1:] for line in diff.splitlines() if line.startswith("+") and not line.startswith("+++")]
        entries += [(name, line.strip()) for line in added if ENTRY_RE.match(line.strip())]
    return window + " (from git)", files, entries


def changes_from_mtime(vault: Path, previous: Optional[Path]) -> Changes:
    """(window, changed files, new log entries) from file times, for vaults without git."""
    if previous is not None:
        cutoff, window = previous.stat().st_mtime, f"since the previous handoff ({previous.name})"
    else:
        cutoff, window = time.time() - 86400, "in the last 24 hours"
    cutoff_day, files, entries = date.fromtimestamp(cutoff), [], []
    for path in iter_files(vault):
        name = rel(vault, path)
        if path.suffix != ".md" or name.startswith(HANDOFF_DIR + "/") or path.stat().st_mtime <= cutoff:
            continue
        files.append(name)
        if is_log_page(name):
            for line in read_note(path)[0].splitlines():
                match = ENTRY_RE.match(line.strip())
                if match and (parse_day(match.group(1)) or date.min) >= cutoff_day:
                    entries.append((name, line.strip()))
    return window + " (from file times; no git)", sorted(files), entries


def open_threads(vault: Path) -> List[str]:
    path = vault / CONTEXT_MAP
    if not path.is_file():
        return ["_No Context Map found._"]
    lines = read_note(path)[0].splitlines()
    section = find_section(lines, "Open threads")
    if section is None:
        return ["_The Context Map has no Open threads section._"]
    body = lines[section[0] + 1:section[1]]
    while body and not body[0].strip():
        body.pop(0)
    while body and not body[-1].strip():
        body.pop()
    return body or ["_None listed._"]


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "agent"


def cmd_handoff(args: argparse.Namespace) -> int:
    vault = require_vault(args)
    sender, receiver = one_line(args.from_agent, "--from"), one_line(args.to_agent, "--to")
    note = (args.note or "").strip()
    refuse_secrets(sender, receiver, note)
    folder = vault / HANDOFF_DIR
    previous = max(folder.glob("*.md"), key=lambda p: p.name, default=None) if folder.is_dir() else None
    if git_toplevel(vault) is not None:
        window, files, entries = changes_from_git(vault, args.since, previous)
    else:
        if args.since:
            print("note: --since needs git; using file times instead", file=sys.stderr)
        window, files, entries = changes_from_mtime(vault, previous)
    now = datetime.now()
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{now:%Y-%m-%d-%H%M}-{slug(sender)}-to-{slug(receiver)}"
    path, n = folder / f"{stem}.md", 2
    while path.exists():
        path, n = folder / f"{stem}-{n}.md", n + 1
    projects = [f for f in files if f.startswith("Projects/") and f.endswith(".md")]
    out = ["---", "type: handoff", f"from: {sender}", f"to: {receiver}", f"created: {now:%Y-%m-%d %H:%M}",
           "tags: [handoff]", "---", "", f"# Handoff: {sender} -> {receiver}", "", "## Read first",
           f"- [[{CONTEXT_MAP[:-3]}]]", *[f"- [[{f[:-3]}]]" for f in projects], "",
           "## What changed", f"Window: {window}.", ""]
    out += (["Files:", *[f"- {f}" for f in files]] if files else ["No files changed in this window."]) + [""]
    if entries:
        out += ["New log lines:", *[f"- [[{name[:-3]}]]: {line[2:]}" for name, line in entries], ""]
    out += ["## Open threads", *open_threads(vault), "", "## Note", note or "_No note._", ""]
    write_note(path, "\n".join(out))
    print(rel(vault, path))
    return 0


# ----------------------------------------------------------------------------- setup

def install_hook(vault: Path, force: bool) -> None:
    src = TOOLS_DIR / "hooks" / "pre-commit"
    if not src.is_file():
        raise BrainError(f"hook source not found: {src}")
    top = git_toplevel(vault)
    if top is not None and top.resolve() == vault.resolve():
        git_dir = Path((git(vault, "rev-parse", "--git-dir") or ".git").strip())
        hooks = (git_dir if git_dir.is_absolute() else vault / git_dir) / "hooks"
    elif (vault / ".git").is_dir():
        hooks = vault / ".git" / "hooks"
    else:
        raise BrainError(f"{vault} is not the root of a git repository. Ask the human, then run: git init")
    dest = hooks / "pre-commit"
    content = src.read_bytes().replace(b"\r\n", b"\n")
    if dest.is_file() and dest.read_bytes().replace(b"\r\n", b"\n") == content:
        print(f"doorman already on duty: {dest}")
    elif dest.exists() and not force:
        raise BrainError(f"{dest} already exists and is a different hook; re-run with --force to replace it")
    else:
        hooks.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(content)
        dest.chmod(dest.stat().st_mode | 0o755)
        print(f"doorman installed: {dest}")
    hooks_path = (git(vault, "config", "--get", "core.hooksPath") or "").strip()
    if hooks_path:
        print(f"note: git runs hooks from core.hooksPath ({hooks_path}), not .git/hooks. "
              "The doorman only runs if those hooks chain to .git/hooks/pre-commit.", file=sys.stderr)
    if not (vault / "tools" / "brain.py").is_file():
        print("note: the hook runs tools/brain.py from the repo root; copy tools/ there "
              "or set ONE_BRAIN_PY to the path of brain.py", file=sys.stderr)


def cmd_hook(args: argparse.Namespace) -> int:
    install_hook(require_vault(args), args.force)
    return 0


def write_adapter(vault: Path, path: str) -> None:
    dest, src = vault / path, TEMPLATE_DIR / path
    dest.parent.mkdir(parents=True, exist_ok=True)
    if src.is_file() and src.resolve() != dest.resolve():
        shutil.copyfile(src, dest)
    else:
        write_note(dest, (CURSOR_FRONTMATTER if path.endswith(".mdc") else "") + FALLBACK_ADAPTER)


def cmd_adapters(args: argparse.Namespace) -> int:
    vault, marks, problems = require_vault(args), status_marks(), 0
    native = "ok" if (vault / "AGENTS.md").is_file() else "err"
    rows = [("Codex / ChatGPT / others", "AGENTS.md", native,
             "read natively" if native == "ok" else "AGENTS.md is missing")]
    problems += native != "ok"
    for path, agent, state in adapter_status(vault):
        if state == "missing" and args.write:
            write_adapter(vault, path)
            rows.append((agent, path, "ok", "created"))
        elif state == "missing":
            rows.append((agent, path, "warn", "missing (add it with --write)"))
            problems += 1
        else:
            rows.append((agent, path, "ok" if state == "ok" else "err",
                         "points at AGENTS.md" if state == "ok" else "does not mention AGENTS.md"))
            problems += state != "ok"
    for agent, path, level, message in rows:
        print(f"  {marks[level]} {agent:<26} {path:<34} {message}")
    return 1 if problems else 0


def copy_file(src: Path, dest: Path, force: bool) -> str:
    if dest.exists() and not force:
        return "skipped"
    status = "replaced" if dest.exists() else "created"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest)
    return status


def cmd_init(args: argparse.Namespace) -> int:
    if not TEMPLATE_DIR.is_dir():
        raise BrainError(f"template folder not found at {TEMPLATE_DIR}; run init from a clone of the one-brain repo")
    dest = Path(args.dest).expanduser().resolve()
    if dest == TEMPLATE_DIR or TEMPLATE_DIR in dest.parents:
        raise BrainError("DEST must be outside the template folder")
    print(f"one-brain init -> {dest}")
    pairs = [(p, dest / p.relative_to(TEMPLATE_DIR)) for p in iter_files(TEMPLATE_DIR)]
    pairs += [(p, dest / "tools" / p.relative_to(TOOLS_DIR)) for p in iter_files(TOOLS_DIR) if p.suffix != ".pyc"]
    counts: Dict[str, int] = {}
    for src, target in pairs:
        if target.exists() and target.resolve() == src.resolve():
            continue
        status = copy_file(src, target, args.force)
        counts[status] = counts.get(status, 0) + 1
        print(f"  {status:<8} {rel(dest, target)}")
    print("  " + ", ".join(f"{n} {status}" for status, n in sorted(counts.items())))
    if args.git:
        if shutil.which("git") is None:
            raise BrainError("git is not installed. Install it, then run: git init && python tools/brain.py hook install")
        if not (dest / ".git").exists():
            if subprocess.run(["git", "init", "-b", "main"], cwd=dest, capture_output=True).returncode != 0:
                subprocess.run(["git", "init"], cwd=dest, capture_output=True, check=True)
            print("  git repository created")
        try:
            install_hook(dest, force=False)
        except BrainError as exc:
            print(f"  hook not installed: {exc}", file=sys.stderr)
    print(f"\nNext steps:\n  1. Open {dest} in Obsidian (Open folder as vault).\n"
          "  2. Fill in 'About me' in AGENTS.md, or ask your agent to follow SETUP.md.\n"
          f'  3. cd "{dest}" and run: python tools/brain.py check')
    if not args.git:
        print("  4. When you are ready for undo: git init, then python tools/brain.py hook install")
    return 0


# ----------------------------------------------------------------------------- command line

def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--vault", metavar="PATH", default=argparse.SUPPRESS,
                        help="vault folder (default: nearest folder upward with AGENTS.md, else cwd)")
    parser = argparse.ArgumentParser(prog="brain", parents=[common],
                                     description="one-brain: one folder of Markdown, every AI agent, same memory.")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    p = sub.add_parser("init", parents=[common], help="copy the vault template into DEST (never overwrites)")
    p.add_argument("dest")
    p.add_argument("--git", action="store_true", help="also git init and install the pre-commit hook")
    p.add_argument("--force", action="store_true", help="overwrite files that already exist")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("check", parents=[common], help="the housekeeper: lint the vault")
    p.add_argument("--stale-days", type=int, default=14, metavar="N", help="warn when Last verified is older (14)")
    p.add_argument("--quiet", action="store_true", help="print only problems")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("log", parents=[common], help="append one sourced line to a page, newest first")
    p.add_argument("page", help="note name (looked up in Projects/ then People/) or path")
    p.add_argument("text", help="what happened, one line")
    p.add_argument("--source", required=True, help="where it came from")
    p.add_argument("--by", required=True, help="the agent (or human) writing it")
    p.add_argument("--next", default="unowned", help='who owns the next step (default "unowned")')
    p.add_argument("--section", help="default: Work Log (Projects), Interaction History (People)")
    p.add_argument("--date", help="YYYY-MM-DD (default today)")
    p.set_defaults(func=cmd_log)

    p = sub.add_parser("state", parents=[common], help="update a project's Current State block")
    p.add_argument("page")
    p.add_argument("--status")
    p.add_argument("--blockers")
    p.add_argument("--next-action", dest="next_action")
    p.add_argument("--owner")
    p.set_defaults(func=cmd_state)

    p = sub.add_parser("handoff", parents=[common], help="the relay baton: write a note for the next agent")
    p.add_argument("--from", dest="from_agent", required=True)
    p.add_argument("--to", dest="to_agent", required=True)
    p.add_argument("--since", help="git ref to diff from (default: the previous handoff, else 24 hours)")
    p.add_argument("--note", help="free text for the next agent")
    p.set_defaults(func=cmd_handoff)

    p = sub.add_parser("scan", parents=[common], help="the doorman: look for secrets")
    p.add_argument("paths", nargs="*", help="files or folders (default: the vault)")
    p.add_argument("--staged", action="store_true", help="scan what is staged for the next git commit")
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser("hook", parents=[common], help="install the pre-commit secret scan")
    p.add_argument("action", choices=["install"])
    p.add_argument("--force", action="store_true", help="replace a different existing pre-commit hook")
    p.set_defaults(func=cmd_hook)

    p = sub.add_parser("adapters", parents=[common], help="list which agent adapters exist")
    p.add_argument("--write", action="store_true", help="create the missing ones")
    p.set_defaults(func=cmd_adapters)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            if os.name == "nt" and os.environ.get("MSYSTEM") and not stream.isatty():
                stream.reconfigure(encoding="utf-8", errors="replace")  # Git Bash reads UTF-8 from pipes
            else:
                stream.reconfigure(errors="replace")  # never crash on a narrow Windows code page
        except (AttributeError, ValueError, OSError):
            pass
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    try:
        args.vault_path = find_vault(getattr(args, "vault", None))
        return args.func(args)
    except BrainError as exc:
        print(f"brain: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
