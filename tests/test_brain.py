"""Tests for tools/brain.py. Run from the repo root: python -m unittest discover -s tests

Every fake secret below is assembled at runtime from pieces, so no file in this
repository contains anything that looks like a real credential.
"""
import contextlib
import importlib.util
import io
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("brain", ROOT / "tools" / "brain.py")
brain = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(brain)

DOT = " \u00b7 "
TODAY = date.today().isoformat()


def run(*argv):
    """Run the CLI in-process. Returns (exit code, stdout + stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = brain.main([str(a) for a in argv])
    return code, out.getvalue() + err.getvalue()


def summary(output):
    """(files, errors, warnings) from the last line of `check`."""
    match = re.search(r"(\d+) files, (\d+) errors, (\d+) warnings", output)
    return tuple(int(n) for n in match.groups())


def entry(day, text, by="claude"):
    return f"- {day}{DOT}{text}{DOT}source: test{DOT}by: {by}{DOT}next: me"


def fake_secrets():
    """One sample per pattern, built from fragments."""
    return {
        "AWS access key ID": "AKIA" + "IOSFODNN7" + "EXAMPLE",
        "Google API key": "AIza" + "Sy" + "Dummy" * 6 + "Key",
        "OpenAI API key": "sk-" + "proj-" + "abc123" * 8,
        "Anthropic API key": "sk-" + "ant-" + "api03-" + "x1y2z3" * 6,
        "GitHub token": "ghp" + "_" + "A1b2C3d4E5" * 3 + "F6g7H8",
        "GitHub fine-grained token": "github" + "_pat_" + "11ABCDEFG" + "0" * 20 + "_" + "x" * 30,
        "Slack token": "xox" + "b-" + "1234567890-" + "abcdefghijkl",
        "Stripe live key": "sk" + "_live_" + "abcDEF123456ghiJKL789",
        "private key block": "-----BEGIN " + "RSA PRIVATE KEY" + "-----",
        "JSON Web Token": "eyJ" + "hbGciOiJIUzI1NiJ9" + "." + "eyJ" + "zdWIiOiIxMjM0NTY3ODkwIn0" + "." + "abcdefghijklmnop",
        "password or key assignment": "pass" + "word = " + "correct-horse-battery",
    }


class VaultTestCase(unittest.TestCase):
    """Each test gets a fresh vault created by `init`."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="one-brain-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.vault = self.tmp / "brain"
        code, out = run("init", self.vault)
        self.assertEqual(code, 0, out)
        self.project = self.vault / "Projects" / "Example Project.md"
        self.person = self.vault / "People" / "Example Person.md"

    def read(self, path):
        return path.read_text(encoding="utf-8")

    def write(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def brain(self, *argv):
        return run(*argv, "--vault", self.vault)

    def section_lines(self, path, heading):
        lines = self.read(path).splitlines()
        start = lines.index(f"## {heading}")
        body = []
        for line in lines[start + 1:]:
            if line.startswith("## "):
                break
            if line.startswith("- "):
                body.append(line)
        return body


class InitTests(VaultTestCase):
    def test_init_copies_template_and_tools(self):
        for rel in ("AGENTS.md", "CLAUDE.md", "GEMINI.md", ".cursor/rules/one-brain.mdc",
                    ".github/copilot-instructions.md", "Notes/Context Map.md", "_system/write-contract.md",
                    "_system/handoffs/.gitkeep", "Templates/Project.md", "tools/brain.py", "tools/hooks/pre-commit"):
            self.assertTrue((self.vault / rel).is_file(), rel)

    def test_init_never_overwrites_without_force(self):
        agents = self.vault / "AGENTS.md"
        self.write(agents, "my own rules")
        code, out = run("init", self.vault)
        self.assertEqual(code, 0)
        self.assertIn("skipped", out)
        self.assertEqual(self.read(agents), "my own rules")
        run("init", self.vault, "--force")
        self.assertIn("## About me", self.read(agents))


class CheckTests(VaultTestCase):
    def check(self):
        code, out = self.brain("check")
        return code, out, summary(out)

    def test_fresh_template_has_no_errors(self):
        code, out, (files, errors, _) = self.check()
        self.assertEqual(code, 0, out)
        self.assertEqual(errors, 0, out)
        self.assertGreater(files, 10)

    def test_malformed_log_line_is_an_error(self):
        text = self.read(self.project).replace("## Work Log\n", "## Work Log\n- yesterday I did some stuff\n")
        self.write(self.project, text)
        code, out, (_, errors, _) = self.check()
        self.assertEqual(code, 1)
        self.assertEqual(errors, 1, out)
        self.assertIn("not in entry format", out)

    def test_dates_out_of_order_is_an_error(self):
        text = self.read(self.project).replace("## Work Log\n", "## Work Log\n" + entry("2026-01-01", "old") + "\n")
        self.write(self.project, text)
        code, out, _ = self.check()
        self.assertEqual(code, 1)
        self.assertIn("keep newest first", out)

    def test_missing_state_block_is_an_error(self):
        text = self.read(self.project).replace(brain.STATE_START, "").replace(brain.STATE_END, "")
        self.write(self.project, text)
        code, out, _ = self.check()
        self.assertEqual(code, 1)
        self.assertIn("no Current State block", out)

    def test_missing_state_field_is_an_error(self):
        text = re.sub(r"Owner: .*\n", "", self.read(self.project))
        self.write(self.project, text)
        code, out, _ = self.check()
        self.assertEqual(code, 1)
        self.assertIn("missing: Owner", out)

    def test_oversized_context_map_is_a_warning(self):
        path = self.vault / "Notes" / "Context Map.md"
        _, _, (_, _, before) = self.check()
        self.write(path, self.read(path) + "".join(f"- filler {i}\n" for i in range(200)))
        code, out, (_, errors, after) = self.check()
        self.assertEqual((code, errors), (0, 0))
        self.assertEqual(after, before + 1)
        self.assertIn("keep it under 150", out)

    def test_adapter_that_does_not_point_is_an_error(self):
        self.write(self.vault / "GEMINI.md", "# Gemini\nDo whatever you like.\n")
        code, out, _ = self.check()
        self.assertEqual(code, 1)
        self.assertIn("does not mention AGENTS.md", out)

    def test_missing_adapter_is_a_warning_and_adapters_write_restores_it(self):
        (self.vault / "CLAUDE.md").unlink()
        code, out, (_, errors, warnings) = self.check()
        self.assertEqual((code, errors), (0, 0))
        self.assertGreaterEqual(warnings, 1)
        code, out = self.brain("adapters", "--write")
        self.assertEqual(code, 0, out)
        self.assertIn("AGENTS.md", self.read(self.vault / "CLAUDE.md"))

    def test_secret_in_a_note_is_an_error(self):
        self.write(self.vault / "Inbox" / "keys.md", "aws " + fake_secrets()["AWS access key ID"] + "\n")
        code, out, _ = self.check()
        self.assertEqual(code, 1)
        self.assertIn("AWS access key ID", out)

    def test_quiet_prints_only_problems(self):
        code, out = self.brain("check", "--quiet")
        self.assertEqual(code, 0)
        self.assertEqual(out.strip().splitlines(), [out.strip().splitlines()[-1]])


class LogTests(VaultTestCase):
    def test_log_inserts_newest_first(self):
        code, out = self.brain("log", "example project", "Sent the invite", "--source", "Gmail draft", "--by", "claude")
        self.assertEqual(code, 0, out)
        first = self.section_lines(self.project, "Work Log")[0]
        self.assertEqual(first, f"- {TODAY}{DOT}Sent the invite{DOT}source: Gmail draft{DOT}by: claude{DOT}next: unowned")
        code, out = self.brain("log", "Example Project", "Backfill", "--source", "notes", "--by", "codex",
                               "--date", "2020-01-01")
        self.assertEqual(code, 0, out)
        self.assertIn("2020-01-01", self.section_lines(self.project, "Work Log")[-1])
        self.assertEqual(summary(self.brain("check")[1])[1], 0)

    def test_log_refuses_duplicates(self):
        args = ("log", "Example Project", "Same thing", "--source", "s", "--by", "claude")
        self.assertEqual(self.brain(*args)[0], 0)
        before = self.read(self.project)
        code, out = self.brain(*args)
        self.assertEqual(code, 1)
        self.assertIn("already logged", out)
        self.assertEqual(self.read(self.project), before)

    def test_log_refuses_human_folders(self):
        daily = self.vault / "Daily" / "2026-12-12.md"
        self.write(daily, "# 2026-12-12\n\n## Work Log\n")
        code, out = self.brain("log", "Daily/2026-12-12.md", "x", "--source", "s", "--by", "claude", "--section", "Work Log")
        self.assertEqual(code, 1)
        self.assertIn("belongs to the human", out)
        self.assertEqual(self.read(daily), "# 2026-12-12\n\n## Work Log\n")

    def test_log_people_default_section(self):
        code, out = self.brain("log", "Example Person", "Coffee chat", "--source", "calendar", "--by", "gemini")
        self.assertEqual(code, 0, out)
        self.assertIn("Coffee chat", self.section_lines(self.person, "Interaction History")[0])

    def test_log_creates_missing_section(self):
        code, out = self.brain("log", "Example Project", "Pricing settled", "--section", "Pricing Notes",
                               "--source", "call", "--by", "claude")
        self.assertEqual(code, 0, out)
        self.assertIn("Pricing settled", self.section_lines(self.project, "Pricing Notes")[0])

    def test_log_rejects_newlines_and_secrets(self):
        before = self.read(self.project)
        self.assertEqual(self.brain("log", "Example Project", "two\nlines", "--source", "s", "--by", "c")[0], 1)
        code, out = self.brain("log", "Example Project", "key is " + fake_secrets()["OpenAI API key"],
                               "--source", "s", "--by", "c")
        self.assertEqual(code, 1)
        self.assertIn("refusing", out)
        self.assertEqual(self.read(self.project), before)

    def test_log_preserves_crlf_newlines(self):
        self.project.write_bytes(b"# P\r\n\r\n## Work Log\r\n" + entry("2026-12-01", "old").encode("utf-8") + b"\r\n")
        self.assertEqual(self.brain("log", str(self.project), "new", "--source", "s", "--by", "c")[0], 0)
        data = self.project.read_bytes()
        self.assertNotIn(b"\n", data.replace(b"\r\n", b""))
        self.assertLess(data.index(b"new"), data.index(b"old"))


class StateTests(VaultTestCase):
    def test_state_updates_only_given_fields_and_bumps_date(self):
        self.write(self.project, self.read(self.project).replace("Last verified: 2026-12-12", "Last verified: 2020-01-01"))
        code, out = self.brain("state", "Example Project", "--status", "beta live")
        self.assertEqual(code, 0, out)
        text = self.read(self.project)
        self.assertIn("Status: beta live\n", text)
        self.assertIn("Blockers: none\n", text)
        self.assertIn("Next action: send the TestFlight invite to the first five testers\n", text)
        self.assertIn(f"Last verified: {TODAY}\n", text)
        self.assertIn("Owner: me\n", text)

    def test_state_creates_block_when_missing(self):
        self.write(self.project, "---\ncreated: 2026-12-12\ntags: [project]\n---\n\n# New\n\nSome prose.\n")
        code, out = self.brain("state", "Example Project", "--owner", "me")
        self.assertEqual(code, 0, out)
        text = self.read(self.project)
        self.assertLess(text.index("# New"), text.index(brain.STATE_START))
        self.assertLess(text.index(brain.STATE_END), text.index("Some prose."))
        self.assertIn("Owner: me", text)
        self.assertEqual(summary(self.brain("check")[1])[1], 0)


class ScanTests(VaultTestCase):
    def test_scan_catches_every_pattern_and_masks_it(self):
        for name, secret in fake_secrets().items():
            with self.subTest(pattern=name):
                path = self.tmp / "leak.md"
                self.write(path, f"note\n{secret}\n")
                code, out = run("scan", path)
                self.assertEqual(code, 1, out)
                self.assertIn(name, out)
                self.assertNotIn(secret, out)

    def test_scan_clean_file_and_brain_allow(self):
        path = self.tmp / "ok.md"
        self.write(path, "nothing to see here\n")
        self.assertEqual(run("scan", path)[0], 0)
        self.write(path, fake_secrets()["AWS access key ID"] + "  <!-- brain:allow -->\n")
        self.assertEqual(run("scan", path)[0], 0)

    def test_fresh_vault_scans_clean(self):
        code, out = self.brain("scan")
        self.assertEqual(code, 0, out)


class HandoffTests(VaultTestCase):
    def test_handoff_without_git(self):
        with mock.patch.object(brain, "git", return_value=None):
            code, out = self.brain("handoff", "--from", "claude", "--to", "codex", "--note", "Invite drafted")
        self.assertEqual(code, 0, out)
        path = self.vault / out.strip().splitlines()[-1]
        text = self.read(path)
        self.assertTrue(path.name.endswith("-claude-to-codex.md"))
        for expected in ("## Read first", "[[Notes/Context Map]]", "## What changed", "no git",
                         "## Open threads", "Waiting on [[Example Person]]", "Invite drafted"):
            self.assertIn(expected, text)


@unittest.skipUnless(shutil.which("git"), "git not installed")
class GitTests(VaultTestCase):
    """Uses a throwaway git config so the machine's global settings and hooks stay out of the way."""

    def setUp(self):
        super().setUp()
        config = self.tmp / "gitconfig"
        config.write_text("[user]\n\tname = one-brain tests\n\temail = tests@example.invalid\n", encoding="utf-8")
        patcher = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": str(config), "GIT_CONFIG_NOSYSTEM": "1"})
        patcher.start()
        self.addCleanup(patcher.stop)
        code, out = run("init", self.vault, "--git")
        self.assertEqual(code, 0, out)

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.vault), *args], capture_output=True, text=True)

    def commit(self, message):
        self.git("add", "-A")
        return self.git("commit", "-m", message)

    def test_hook_allows_clean_commit_and_blocks_secrets(self):
        self.assertTrue((self.vault / ".git" / "hooks" / "pre-commit").is_file())
        clean = self.commit("setup: one-brain")
        self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)
        self.write(self.vault / "Inbox" / "oops.md", "token for later " + fake_secrets()["GitHub token"] + "\n")
        blocked = self.commit("claude: oops")
        self.assertNotEqual(blocked.returncode, 0)
        self.assertIn("doorman", blocked.stdout + blocked.stderr)

    def test_handoff_lists_changes_since_previous_handoff(self):
        self.assertEqual(self.commit("setup").returncode, 0)
        self.assertEqual(self.brain("handoff", "--from", "claude", "--to", "codex")[0], 0)
        self.assertEqual(self.commit("claude: handoff").returncode, 0)
        self.brain("log", "Example Project", "Fixed the login bug", "--source", "PR 12", "--by", "codex")
        code, out = self.brain("handoff", "--from", "codex", "--to", "gemini", "--note", "Login fixed")
        self.assertEqual(code, 0, out)
        text = self.read(self.vault / out.strip().splitlines()[-1])
        self.assertIn("since the previous handoff", text)
        self.assertIn("[[Projects/Example Project]]", text)
        self.assertIn("Fixed the login bug", text)
        self.assertNotIn("Beta build uploaded", text)  # older entry, already committed

    def test_hook_install_refuses_to_replace_a_different_hook(self):
        hook = self.vault / ".git" / "hooks" / "pre-commit"
        hook.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        code, out = self.brain("hook", "install")
        self.assertEqual(code, 1)
        self.assertIn("--force", out)
        self.assertEqual(self.brain("hook", "install", "--force")[0], 0)


if __name__ == "__main__":
    unittest.main()
