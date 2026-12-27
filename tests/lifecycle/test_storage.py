from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import lifecycle as life
from install import run, NAMES
from hook_runtime import configured_checks
from . import fixture


class StorageTests(fixture.LifecycleFixture):
    def test_status_retains_valid_turns_when_other_records_are_unreadable(self):
        import contextlib
        import io

        self.start()
        state = life.load(self.p)
        folder = life.state_dir(self.root)
        (folder / "turn-broken.json").write_text("{", encoding="utf-8")
        (folder / "turn-not-object.json").write_text("[]", encoding="utf-8")
        life.save(folder / "turn-invalid-fields.json",
                  dict(state, check_diagnostics=None))
        life.save(folder / "turn-other.json",
                  dict(state, project=str(self.repo.parent / "other"), status="other-project"))
        stdout = io.StringIO()
        with patch.object(life, "ROOT", self.root), \
             patch.object(sys, "argv", ["lifecycle.py", "status", str(self.repo)]), \
             contextlib.redirect_stdout(stdout):
            life.main()
        report = json.loads(stdout.getvalue())
        self.assertTrue(report["enabled"])
        self.assertEqual(report["unreadable_turn_records"], 3)
        self.assertEqual(len(report["recent"]), 1)
        self.assertEqual(report["recent"][0]["status"], state["status"])

    def test_approved_checks_and_deleted_config(self):
        cfg = self.repo / "engineering" / "checks.json"
        cfg.parent.mkdir()
        cfg.write_text(json.dumps({"checks": [{"name": "test", "argv": [sys.executable, "-c", "raise SystemExit(7)"]}]}), encoding="utf-8")
        life.enable(self.root, self.repo, approve=True)
        token = self.start()
        self.file.write_text("v2")
        life.reflect(self.root, token, none="no reusable learning", vault=self.vault, cwd=self.repo, decision_review="reviewed project decisions", experience="fixture check failed")
        self.assertIn("exit 7", self.event("Stop")["reason"])
        cfg.unlink()
        with self.assertRaises(ValueError):
            configured_checks(self.repo, life.policy(self.root, self.repo)["checks_sha256"])

    @unittest.skipUnless(os.name == "posix", "requires POSIX executable permissions")
    def test_fingerprint_tracks_worktree_executable_mode_when_git_does(self):
        self.git("config", "core.filemode", "true")
        self.file.chmod(0o755)
        self.git("add", "app.txt")
        self.git("commit", "-m", "executable fixture")
        reviewed = life.fingerprint(self.repo)
        self.file.chmod(0o644)
        changed = life.fingerprint(self.repo)
        self.assertNotEqual(reviewed, changed)
        self.file.chmod(0o755)
        self.assertEqual(reviewed, life.fingerprint(self.repo))
        self.git("config", "core.filemode", "false")
        unchanged = life.fingerprint(self.repo)
        self.file.chmod(0o644)
        self.assertEqual(unchanged, life.fingerprint(self.repo))

    def test_tracked_submission_directory_is_rejected(self):
        self.start()
        path = self.repo / life.SUBMISSIONS / "tracked.txt"
        path.parent.mkdir(exist_ok=True)
        path.write_text("source")
        self.git("add", "-f", str(path))
        with self.assertRaises(ValueError):
            life.enable(self.root, self.repo)

    def test_memory_identity_rejected(self):
        (self.vault / ".engineering-memory.json").unlink()
        with self.assertRaises(ValueError):
            life.memory_engine(self.vault)


    def test_fixed_command_rejects_unapproved_executable_and_git_options(self):
        from lifecycle import storage
        prefix = ["git", "-c", "core.fsmonitor=false", "-C", str(self.repo)]
        invalid = [
            [sys.executable, "-c", "print('unexpected')"],
            prefix + ["config", "--global", "user.name", "unexpected"],
            prefix + ["-c", "alias.bad=!echo unexpected", "bad"],
            prefix + ["cat-file", "blob", "--filters"],
            prefix + ["ls-files", "--", "../outside"],
            ["git", "-C", str(self.repo), "rev-parse", "HEAD"],
        ]
        for args in invalid:
            with self.subTest(args=args), patch.object(storage.subprocess, "run") as process:
                with self.assertRaises(ValueError):
                    storage.command(args, self.repo)
                process.assert_not_called()
        self.assertEqual(storage.command(prefix + ["rev-parse", "HEAD"], self.repo),
                         storage.git(self.repo, "rev-parse", "HEAD"))

    def test_memory_command_only_allows_fixed_engine_and_operations(self):
        from lifecycle import storage
        engine = str(self.vault / "beyin.py")
        invalid = [
            [sys.executable, "-c", "print('unexpected')"],
            [sys.executable, engine, "unexpected-command"],
            [sys.executable, engine, "note-read", "../secret.md", "--must-exist"],
            [sys.executable, engine, "context", "--limit", "999999"],
        ]
        for args in invalid:
            with self.subTest(args=args), patch.object(storage.subprocess, "run") as process:
                with self.assertRaises(ValueError):
                    storage.command(args, self.vault)
                process.assert_not_called()
        query = "--looks-like-an-option"
        allowed = [sys.executable, engine, "context", "--list", "--limit", "5",
                   "--compact-json", "--", query]
        self.assertEqual(storage._checked_command(allowed, self.vault), allowed)

    def refusing_engine(self, *, also_read_only=False):
        """The memory engine where its index cannot be written, as in the sandbox of Codex."""
        from lifecycle import storage
        real, self.asked = storage.subprocess.run, []

        def run(argv, **options):
            if argv[0] != sys.executable:
                return real(argv, **options)
            self.asked.append(argv[2:])
            if "--no-sync" in argv and not also_read_only:
                return subprocess.CompletedProcess(argv, 0, b'{"records": []}', b"")
            return subprocess.CompletedProcess(argv, 1, b"", ("x" * 900 + ' {"error": "OperationalError", "message": "attempt to write a readonly '
                                                              'database token=abcdef123456", "hint": "State klasoru yazilamiyor"}\r\n').encode())
        return patch.object(storage.subprocess, "run", side_effect=run)

    def recalled(self):
        from lifecycle import cli, storage
        said, warned = StringIO(), StringIO()
        with patch.object(sys, "argv", ["lifecycle.py", "memory-recall", "sqlite"]), patch.object(storage, "vault_path", return_value=self.vault), \
                patch.object(storage, "project", return_value=self.repo), patch.object(storage, "policy", return_value={}), \
                redirect_stdout(said), redirect_stderr(warned):
            try:
                cli.main()
                code = 0
            except SystemExit as ended:
                code = ended.code
        return code, said.getvalue(), warned.getvalue()

    def test_a_search_goes_on_read_only_where_the_index_cannot_be_written(self):
        with self.refusing_engine():
            code, said, warned = self.recalled()
        self.assertEqual((code, json.loads(said or "null")), (0, []), warned)
        self.assertIn("readonly database", warned)
        self.assertEqual(["--no-sync" in call for call in self.asked], [False, True])

    def test_a_failed_search_says_why_without_a_secret_and_the_start_of_a_turn_stays_strict(self):
        from lifecycle import storage
        with self.refusing_engine(also_read_only=True):
            code, _, warned = self.recalled()
        self.assertTrue(code)
        for part in ("exit 1", "attempt to write a readonly database", "State klasoru"):
            self.assertIn(part, warned)
        self.assertNotIn("abcdef123456", warned)
        self.assertLess(len(warned), 1200)
        with self.refusing_engine(), self.assertRaisesRegex(ValueError, "readonly database"):
            storage.recall(self.vault, "sqlite", self.root)

    def test_cli_file_inputs_preserve_owner_and_agent_scope_and_byte_bound(self):
        from lifecycle import storage
        inside = self.repo / "request.json"
        outside = self.repo.parent / "owner.json"
        for path in (inside, outside):
            path.write_bytes(b"{}")
        self.assertEqual(storage.read_cli_input(inside, self.repo, external=False), b"{}")
        self.assertEqual(storage.read_cli_input(outside, self.repo, external=True), b"{}")
        for path, external in ((inside, True), (outside, False),
                               (self.repo / ".." / "owner.json", False)):
            with self.subTest(path=path, external=external):
                with self.assertRaises(ValueError):
                    storage.read_cli_input(path, self.repo, external=external)
        with self.assertRaises(ValueError):
            storage.read_cli_input(self.repo, self.repo, external=False)
        inside.write_bytes(b"x" * (life.MAX_SUBMISSION_BYTES + 1))
        with self.assertRaises(ValueError):
            storage.read_cli_input(inside, self.repo, external=False)
        inside.write_bytes(b"{}")
        link = self.repo / "link.json"
        try:
            link.symlink_to(outside)
        except (OSError, NotImplementedError):
            pass
        else:
            for external in (False, True):
                with self.assertRaises(ValueError):
                    storage.read_cli_input(link, self.repo, external=external)


if __name__ == "__main__":
    unittest.main()
