"""Trial of 25-26 December 2026: what stopped the engine until somebody opened it by hand."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import time
from unittest.mock import patch

import clean_session
import project
from project_runtime import load
import test_project
from test_project_roles import only_own_tests


@only_own_tests
class Frictions(test_project.ProjectRun):
    def command(self, *args):
        """What the command printed and its exit code; an error it raised is its message."""
        output = StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            try:
                code = project.execute(self.root, self.repo, project.parser().parse_args(args), time.monotonic())
            except ValueError as exc:
                code = 1
                print(exc)
        return code, output.getvalue()

    def trust(self, accepted, allow=("Bash(python *)",)):
        home = self.root / ".claude"
        self.enterContext(patch.object(clean_session, "claude_home", return_value=home))
        self.write(".claude/settings.json", json.dumps({"permissions": {"allow": list(allow)}}))
        config = self.root / ".claude.json"
        config.write_text(json.dumps({"projects": {self.repo.as_posix(): {"hasTrustDialogAccepted": accepted}}}), encoding="utf-8")
        return config

    def test_an_untrusted_folder_stops_before_any_session_and_says_what_the_owner_does(self):
        self.install_plan()
        config = self.trust(False)
        before = config.read_bytes()
        with patch.object(project.goal, "run_attempt", side_effect=AssertionError("session started")):
            code, printed = self.command("run", "--harness", "claude", "--minutes", "5")
        self.assertEqual(code, 1)
        report = self.status_report(printed)
        self.assertEqual(report["status"], "blocked")
        for part in ("güven", self.repo.as_posix(), "`claude`", "aynı komutu"):
            self.assertIn(part, report["reason"])
        self.assertIn("\n" + report["reason"], printed)  # Readable, not only escaped in the record.
        self.assertEqual(config.read_bytes(), before)  # Trusting a folder is the owner's own step.
        with patch.object(project.time, "sleep", side_effect=AssertionError("waited for the start time")):
            self.assertIn("güven", self.command("run", "--harness", "claude", "--minutes", "5", "--at", "03:00")[1])

    def test_only_a_missing_trust_that_matters_stops_a_run(self):
        self.trust(True)
        clean_session.require_trust(self.repo)
        self.trust(False, allow=())  # Without rules of its own the folder loses nothing.
        clean_session.require_trust(self.repo)
        self.trust(False).unlink()  # Nothing to read: it cannot be told.
        clean_session.require_trust(self.repo)
        self.trust(False)
        self.install_plan()
        with patch.object(project.goal, "run_attempt", side_effect=self.attempt):  # Codex does not read this list.
            self.assertEqual(self.command("run", "--harness", "codex", "--minutes", "5")[0], 0)

    def test_a_worktree_is_trusted_through_its_main_checkout(self):
        self.trust(False)
        main = self.root / "asıl"
        (self.root / ".claude.json").write_text(json.dumps({"projects": {main.as_posix(): {"hasTrustDialogAccepted": True}}}), encoding="utf-8")
        with patch.object(clean_session, "main_checkout", return_value=main):
            clean_session.require_trust(self.repo)


if __name__ == "__main__":
    import unittest
    unittest.main()
