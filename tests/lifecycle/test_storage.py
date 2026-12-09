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


if __name__ == "__main__":
    unittest.main()
