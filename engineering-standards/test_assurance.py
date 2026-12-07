import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import assurance as a
import lifecycle as life
import install_memory


class KnowledgeTests(unittest.TestCase):
    def test_status_origin_and_rejected_recall(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp).resolve()
            (vault / ".engineering-memory.json").write_text('{"schema":1,"repository":"test/engineering-memory"}')
            (vault / ".beyin-exclusions.json").write_text('{"excluded_components":["agents_block"]}')
            (vault / "beyin.py").write_text("# test double")
            folder = vault / "knowledge/concepts"
            folder.mkdir(parents=True)
            for status in ("verified", "hypothesis", "rejected", "legacy"):
                p = folder / (status + ".md")
                p.write_text("old note" if status == "legacy" else
                             f"Status: {status}\nOrigin: both\nEvidence: fixture\nScope: fixture\nLimits: fixture\n")
            records = [{"source": "knowledge/concepts/" + name + ".md", "text": name}
                       for name in ("verified", "hypothesis", "rejected", "legacy")]
            with patch.object(life, "memory", return_value={"records": records}):
                self.assertEqual([r["status"] for r in life.recall(vault, "fixture")],
                                 ["verified-claim", "hypothesis", "unclassified"])
            with self.assertRaises(ValueError):
                a.knowledge(folder / "legacy.md")
            with (folder / "verified.md").open("a") as f:
                f.write("Status: hypothesis\n")
            with self.assertRaises(ValueError):
                a.knowledge(folder / "verified.md")

    def test_reviewer_rejects_self_asserted_or_stale_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            repo = root / "repo"
            repo.mkdir()
            script = root / "judge.py"
            script.write_text('print(\'{"request_sha256":"old","verdict":"pass","evidence":{"independent":"yes"}}\')')
            cfg = {"reviewer": {"path": str(script), "sha256": a.digest(script.read_bytes())}}
            with self.assertRaisesRegex(ValueError, "exact request"):
                a.review(repo, cfg, {"required": ["independent"], "version": "new"})
            script.write_text("print('changed')")
            with self.assertRaisesRegex(ValueError, "changed"):
                a.review(repo, cfg, {"required": ["independent"]})


class SyncTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.remote = self.base / "remote.git"
        self.one = self.base / "one"
        self.two = self.base / "two"
        self.one.mkdir()
        self.git(self.one, "init", "-b", "main")
        self.configure(self.one)
        (self.one / ".gitignore").write_text(install_memory.IGNORE)
        (self.one / ".engineering-memory.json").write_text('{"schema":1,"repository":"test/engineering-memory"}')
        (self.one / "README.md").write_text("test vault")
        self.git(self.one, "add", ".gitignore", ".engineering-memory.json", "README.md")
        self.git(self.one, "commit", "-m", "base")
        subprocess.run(["git", "clone", "--bare", str(self.one), str(self.remote)],
                       check=True, capture_output=True)
        self.git(self.one, "remote", "add", "origin", str(self.remote))
        subprocess.run(["git", "clone", str(self.remote), str(self.two)], check=True, capture_output=True)
        self.configure(self.two)
        for v in (self.one, self.two):
            (v / "beyin.py").write_text("# test double")
            (v / ".beyin-exclusions.json").write_text('{"excluded_components":["agents_block"]}')
        # The only mocks are the GitHub remote identity/visibility checks.
        # Git commit, fetch, fast-forward, push and outbox are real.
        for name, val in (("identity", "test/engineering-memory"), ("private_remote", None)):
            p = patch.object(a, name, return_value=val)
            p.start()
            self.addCleanup(p.stop)

    def configure(self, repo):
        self.git(repo, "config", "user.name", "Synthetic")
        self.git(repo, "config", "user.email", "test@example.invalid")
        self.git(repo, "config", "commit.gpgsign", "false")

    def git(self, repo, *args):
        return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True).stdout

    def note(self, repo, name, text):
        path = repo / "knowledge/concepts" / (name + ".md")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("Status: hypothesis\nOrigin: both\nEvidence: fixture\nScope: test\nLimits: unverified\n" + text)
        return {path.relative_to(repo).as_posix(): a.digest(path.read_bytes())}

    def test_offline_commit_and_retry_cross_clone(self):
        notes = self.note(self.one, "first", "new information")
        before = a.head(self.one)
        with patch.object(a, "private_remote", side_effect=ValueError("offline")):
            result = a.synchronize(self.one, notes)
        self.assertEqual(result["status"], "pending")
        self.assertNotEqual(before, a.head(self.one))
        self.assertEqual(a.head(self.remote), before)
        self.assertEqual(a.outbox(self.one)[1], [a.head(self.one)])
        result = a.synchronize(self.one)
        self.assertEqual(result["status"], "synced", result)
        self.assertEqual(a.head(self.remote), a.head(self.one))
        self.assertEqual(a.outbox(self.one)[1], [])
        result = a.synchronize(self.two)
        self.assertEqual(result["status"], "synced", result)
        self.assertEqual(a.head(self.two), a.head(self.one))
        self.assertIn("new information", (self.two / next(iter(notes))).read_text())

    def test_unreviewed_note_not_in_commit(self):
        notes = self.note(self.one, "allowed", "approved candidate")
        other = self.note(self.one, "unreviewed", "do not publish")
        result = a.synchronize(self.one, notes)
        self.assertEqual(result["status"], "pending")
        self.assertIn("Unreviewed local memory changes", result["reason"])
        remote_paths = self.git(self.remote, "ls-tree", "-r", "--name-only", "HEAD").decode()
        self.assertIn(next(iter(notes)), remote_paths)
        self.assertNotIn(next(iter(other)), remote_paths)
        self.assertTrue((self.one / next(iter(other))).is_file())

    def test_divergence_preserves_both_commits(self):
        first = self.note(self.one, "first", "local")
        with patch.object(a, "private_remote", side_effect=ValueError("offline")):
            self.assertEqual(a.synchronize(self.one, first)["status"], "pending")
        local = a.head(self.one)
        second = self.note(self.two, "second", "remote")
        self.assertEqual(a.synchronize(self.two, second)["status"], "synced")
        remote = a.head(self.remote)
        result = a.synchronize(self.one)
        self.assertIn("diverged", result["reason"])
        self.assertEqual(a.head(self.one), local)
        self.assertEqual(a.head(self.remote), remote)

    def test_unreviewed_commit_and_stale_note_never_pushed(self):
        notes = self.note(self.one, "bad", "before")
        self.note(self.one, "bad", "after")
        self.assertIn("changed since review", a.synchronize(self.one, notes)["reason"])
        self.git(self.one, "add", "--", next(iter(notes)))
        self.git(self.one, "commit", "-m", "not reviewed by outbox")
        result = a.synchronize(self.one)
        self.assertIn("Unreviewed local commits", result["reason"])
        self.assertNotEqual(a.head(self.one), a.head(self.remote))


if __name__ == "__main__":
    unittest.main()
