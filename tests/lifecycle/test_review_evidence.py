import json
import subprocess
import sys
from unittest.mock import patch

import lifecycle as life
from lifecycle import storage
from lifecycle import review_evidence as evidence
from .fixture import LifecycleFixture


class ReviewEvidenceTests(LifecycleFixture):
    def capture(self, base):
        return evidence.capture(self.repo, base, storage.fingerprint(self.repo))

    def test_pinned_range_index_worktree_and_untracked_are_separate(self):
        (self.repo / ".gitignore").write_text("ignored.txt\n", encoding="utf-8")
        self.git("add", ".gitignore")
        self.git("commit", "-m", "ignore fixture")
        initial, base = evidence.start_snapshot(self.repo)
        self.assertEqual(initial, storage.fingerprint(self.repo))
        for label in (b"first commit\n", b"second commit\n"):
            self.file.write_bytes(label)
            self.git("add", "app.txt")
            self.git("commit", "-m", label.decode().strip())
        head = storage.git(self.repo, "rev-parse", "HEAD").strip().decode()
        self.git("branch", "moving-base", base)
        self.git("branch", "-f", "moving-base", head)
        self.file.write_bytes(b"index version\n")
        self.git("add", "app.txt")
        self.file.write_bytes(b"working version\n")
        (self.repo / "new.txt").write_bytes(b"untracked contents")
        (self.repo / "ignored.txt").write_bytes(b"never send this")
        package = self.capture(base)
        self.assertEqual(package["status"], "complete", package)
        self.assertEqual((package["base_commit"], package["head_commit"]), (base, head))
        self.assertEqual(package["committed"][0]["path"], "app.txt")
        for layer, lines in {"committed": ("-v1", "+second commit"),
                             "staged": ("-second commit", "+index version"),
                             "unstaged": ("-index version", "+working version"),
                             "untracked": ("+untracked contents", "No newline at end of file")}.items():
            self.assertEqual(len(package[layer]), 1, layer)
            self.assertTrue(all(line in package[layer][0]["patch"] for line in lines), package)
        self.assertNotIn("never send this", str(package))
        self.assertEqual(self.capture("moving-base")["status"], "insufficient")

    def test_nonancestor_and_stale_collection_are_insufficient(self):
        version, base = evidence.start_snapshot(self.repo)
        tree = self.fixture_git(self.repo, "write-tree").strip().decode()
        other = self.fixture_git(self.repo, "commit-tree", tree, "-m", "unrelated commit").strip().decode()
        self.assertIn("ancestor", self.capture(other)["reason"])
        original = evidence.git_changes

        def dirty_during_capture(*args):
            self.file.write_bytes(b"concurrent edit")
            return original(*args)

        with patch.object(evidence, "git_changes", side_effect=dirty_during_capture):
            package = evidence.capture(self.repo, base, version)
        self.assertEqual(package["status"], "insufficient")
        self.assertIn("stale during", package["reason"])
        self.assertNotIn("unstaged", package)
        self.assertIn("stale before", evidence.capture(self.repo, base, version)["reason"])

    def test_binary_budget_mode_and_symlink_are_distinguished(self):
        _, base = evidence.start_snapshot(self.repo)
        self.git("update-index", "--chmod=+x", "app.txt")
        package = self.capture(base)
        self.assertEqual(package["status"], "complete", package)
        mode = package["staged"][0]
        self.assertEqual((mode["before_mode"], mode["after_mode"], mode["patch"]), ("100644", "100755", ""))
        item = self.repo / "candidate.data"
        item.write_bytes(b"a\0b")
        package = self.capture(base)
        self.assertEqual(package["status"], "insufficient")
        self.assertIn("Binary", package["reason"])
        item.write_bytes(b"x" * (evidence.MAX_PACKAGE_BYTES + 1))
        self.assertIn("budget", self.capture(base)["reason"])
        item.unlink()

        # Index-only link works on Windows without OS symlink privileges.
        link_blob = subprocess.run(["git", "-C", str(self.repo), "hash-object", "-w", "--stdin"],
                                   capture_output=True, input=b"app.txt", check=True).stdout.strip().decode()
        self.git("update-index", "--add", "--cacheinfo", "120000," + link_blob + ",linked.txt")
        self.assertIn("unsupported Git mode", self.capture(base)["reason"])

    def test_linked_worktree_has_its_own_layers_and_preserves_main_index(self):
        _, base = evidence.start_snapshot(self.repo)
        linked = self.repo.parent / "linked"
        self.git("worktree", "add", "--detach", str(linked), base)
        (self.repo / "main-only.txt").write_bytes(b"main index bytes")
        self.git("add", "main-only.txt")
        index = storage.git(self.repo, "ls-files", "--stage", "-z")
        (linked / "linked-only.txt").write_bytes(b"linked worktree bytes")
        package = evidence.capture(linked, base, storage.fingerprint(linked))
        self.assertEqual(package["status"], "complete", package)
        self.assertFalse(package["staged"])
        self.assertEqual([row["path"] for row in package["untracked"]], ["linked-only.txt"])
        self.assertEqual(storage.git(self.repo, "ls-files", "--stage", "-z"), index)

    def test_git_checkout_crlf_and_sparse_paths(self):
        self.git("config", "core.autocrlf", "true")
        self.file.write_bytes(b"clean\nlines\n")
        self.git("add", "app.txt")
        self.git("commit", "-m", "text fixture")
        _, base = evidence.start_snapshot(self.repo)
        self.file.write_bytes(b"clean\r\nlines\r\n")
        package = self.capture(base)
        self.assertEqual(package["status"], "complete", package)
        self.assertFalse(package["unstaged"])
        self.file.write_bytes(b"changed\r\nlines\r\n")
        self.assertEqual(len(self.capture(base)["unstaged"]), 1)
        self.git("update-index", "--skip-worktree", "app.txt")
        self.assertIn("Skip-worktree", self.capture(base)["reason"])

    def test_rejects_external_diff_textconv_flags_and_revision_expressions(self):
        _, base = evidence.start_snapshot(self.repo)
        for args in ((*evidence.DIFF, base, "HEAD~1", "--"),
                     (*evidence.DIFF, "--ext-diff", base, base, "--"),
                     (*evidence.DIFF, "--textconv", base, base, "--")):
            with self.subTest(args=args), self.assertRaisesRegex(ValueError, "Unsupported lifecycle command"):
                storage.git(self.repo, *args)

    def test_stop_rejects_legacy_pass_when_the_change_package_is_insufficient(self):
        adapter = self.root / "legacy.py"
        adapter.write_text(
            "import hashlib, json, sys\n"
            "raw = sys.stdin.buffer.read(); request = json.loads(raw)\n"
            "assert request['review_evidence']['status'] == 'insufficient'\n"
            "assert request['review_evidence']['version'] == request['version']\n"
            "print(json.dumps({'request_sha256': hashlib.sha256(raw).hexdigest(), 'verdict': 'pass',\n"
            " 'evidence': {name: 'legacy evidence' for name in request['required']}}))\n", encoding="utf-8")
        (self.repo / "decisions.md").write_text("existing decision\n", encoding="utf-8")
        cfg = self.repo / "engineering" / "checks.json"
        cfg.parent.mkdir()
        cfg.write_text(json.dumps({"checks": [{"name": "fixture", "argv": [sys.executable, "-c", "pass"]}],
                                   "assurance": {"decision_records": ["decisions.md"], "reviewer": {
                                       "path": str(adapter), "sha256": life.sha(adapter.read_bytes())}}}),
                       encoding="utf-8")
        life.enable(self.root, self.repo, approve=True)
        token = self.start()
        (self.repo / "changed.data").write_bytes(b"binary\0data")
        life.reflect(self.root, token, none="fixture", cwd=self.repo, vault=self.vault,
                     decision_review="current decisions", experience="Reviewed binary fixture")
        stop = self.event("Stop")
        self.assertEqual(stop["decision"], "block", stop)
        self.assertIn("Insufficient independent review scope", stop["reason"])
        record = life.load(self.p)
        self.assertEqual(record["review_scope"]["status"], "insufficient")
        self.assertNotIn("independent_evidence", record)
        self.assertIsNone(record["verified_version"])
