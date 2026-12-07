import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import observations as obs
import lifecycle as life


class ObservationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "installed"
        self.root.mkdir()
        self.state = {"nonce": "a" * 64, "status": "pending"}

    def test_three_protocols_no_raw_payload_and_unknown_is_not_success(self):
        for harness, payload in (
                ("claude", {"tool_name": "Bash", "tool_use_id": "c", "tool_input": {"command": "RAW_SECRET"}}),
                ("codex", {"tool_name": "apply_patch", "tool_use_id": "d", "tool_input": "RAW_SECRET"}),
                ("antigravity", {"toolCall": {"id": "a", "name": "run_command", "args": {"CommandLine": "RAW_SECRET"}}})):
            obs.observe(self.root, self.state, harness, "PreToolUse", payload)
            if harness == "antigravity":
                obs.observe(self.root, self.state, harness, "PostToolUse", dict(payload, error="RAW_SECRET"))
            else:
                obs.observe(self.root, self.state, harness, "PostToolUse", dict(payload, tool_response={"output": "RAW_SECRET"}))
        result = obs.summary(self.root, self.state)
        self.assertEqual(result["paired"], 3)
        self.assertEqual(result["observed_failures"], 1)
        for path in (self.root / "engineering-state").rglob("*.json"):
            text = path.read_text()
            self.assertNotIn("RAW_SECRET", text)
            self.assertNotIn('"status": "success"', text)

    def test_duplicate_observation_cannot_overwrite_original(self):
        payload = {"tool_use_id": "same-call", "tool_name": "Read", "tool_input": {"path": "first"}}
        obs.observe(self.root, self.state, "claude", "PreToolUse", payload)
        folder = obs.area(self.root, self.state["nonce"], "observations")
        before = {p.name: p.read_bytes() for p in folder.glob("*.json")}
        with self.assertRaisesRegex(ValueError, "Duplicate observation"):
            obs.observe(self.root, self.state, "claude", "PreToolUse", dict(payload, tool_input={"path": "changed"}))
        self.assertEqual(before, {p.name: p.read_bytes() for p in folder.glob("*.json")})

    def test_incomplete_pairs_and_coverage_marker(self):
        obs.observe(self.root, self.state, "claude", "PreToolUse",
                    {"tool_use_id": "only-pre", "tool_name": "Read", "tool_input": {}})
        result = obs.summary(self.root, self.state)
        self.assertEqual(result["pending"], 1)
        self.assertEqual(result["coverage"], "incomplete")
        folder = obs.area(self.root, self.state["nonce"], "observations")
        life.save(folder / "coverage-error.json", {"error": "fixture"})
        self.assertEqual(obs.summary(self.root, self.state)["events"], 1)


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "installed"
        self.root.mkdir()
        self.repo = self.base / "project"
        self.repo.mkdir()
        self.git("init")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "core.autocrlf", "false")
        self.git("config", "commit.gpgsign", "false")
        (self.repo / "app.txt").write_bytes(b"original\r\n")
        (self.repo / "gone.txt").write_bytes(b"gone")
        (self.repo / ".gitignore").write_text("secret.txt\n")
        self.git("add", ".")
        self.git("commit", "-m", "base")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], capture_output=True, check=True).stdout

    def test_recover_exact_bytes_without_touching_project_or_index(self):
        (self.repo / "app.txt").write_bytes(b"staged\r\n")
        self.git("add", "app.txt")
        (self.repo / "app.txt").write_bytes(b"dirty\r\n\x00")
        (self.repo / "gone.txt").unlink()
        (self.repo / "secret.txt").write_text("secret")
        (self.repo / "untracked.txt").write_text("not captured")
        before = self.git("status", "--porcelain", "-z")
        index = (self.repo / ".git/index").read_bytes()
        snap = obs.checkpoint(self.root, self.repo, "b" * 64)
        self.assertEqual(snap["status"], "available")
        self.assertEqual(before, self.git("status", "--porcelain", "-z"))
        self.assertEqual(index, (self.repo / ".git/index").read_bytes())
        (self.repo / "app.txt").write_bytes(b"new")
        target = self.base / "restored"
        result = obs.recover(self.root, self.repo, snap["id"], target)
        self.assertEqual(result["missing_at_checkpoint"], ["gone.txt"])
        self.assertEqual((target / "app.txt").read_bytes(), b"dirty\r\n\x00")
        self.assertFalse((target / "secret.txt").exists())
        self.assertFalse((target / "untracked.txt").exists())
        self.assertEqual((self.repo / "app.txt").read_bytes(), b"new")
        with self.assertRaises(ValueError):
            obs.recover(self.root, self.repo, snap["id"], target)
        with self.assertRaises(ValueError):
            obs.recover(self.root, self.repo, snap["id"], self.repo / "nested")

    def test_checkpoints_reuse_same_git_objects(self):
        first = obs.checkpoint(self.root, self.repo, "d" * 64)
        second = obs.checkpoint(self.root, self.repo, "e" * 64)
        one = life.load(obs.area(self.root, first["id"], "checkpoints") / "manifest.json")
        two = life.load(obs.area(self.root, second["id"], "checkpoints") / "manifest.json")
        self.assertEqual(one["tree"], two["tree"])
        stores = list((self.root / "engineering-state" / "checkpoint-objects").glob("*.git"))
        self.assertEqual(len(stores), 1)
        refs = obs.git(self.root, "for-each-ref", "--format=%(refname)", "refs/checkpoints/",
                       gitdir=stores[0]).decode().splitlines()
        self.assertEqual(len(refs), 2)
        obs.recover(self.root, self.repo, first["id"], self.base / "first")
        obs.recover(self.root, self.repo, second["id"], self.base / "second")

    def test_missing_manifest_entry_cannot_export_partial_tree(self):
        snap = obs.checkpoint(self.root, self.repo, "f" * 64)
        folder = obs.area(self.root, snap["id"], "checkpoints")
        manifest = life.load(folder / "manifest.json")
        del manifest["files"]["app.txt"]
        life.save(folder / "manifest.json", manifest)
        target = self.base / "incomplete"
        with self.assertRaisesRegex(ValueError, "manifest differs from stored tree"):
            obs.recover(self.root, self.repo, snap["id"], target)
        self.assertFalse(target.exists())

    def test_tampered_blob_manifest_never_published(self):
        snap = obs.checkpoint(self.root, self.repo, "c" * 64)
        folder = obs.area(self.root, snap["id"], "checkpoints")
        manifest = life.load(folder / "manifest.json")
        manifest["files"]["app.txt"]["sha256"] = "0" * 64
        life.save(folder / "manifest.json", manifest)
        target = self.base / "bad"
        with self.assertRaisesRegex(ValueError, "integrity"):
            obs.recover(self.root, self.repo, snap["id"], target)
        self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()
