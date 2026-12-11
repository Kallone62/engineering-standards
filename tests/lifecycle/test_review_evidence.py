import hashlib
import json
import os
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
        self.assertIn("Missing or invalid pinned review base", self.capture(None)["reason"])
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

    def test_mode_changes_and_index_only_links_are_inventoried(self):
        _, base = evidence.start_snapshot(self.repo)
        self.git("update-index", "--chmod=+x", "app.txt")
        package = self.capture(base)
        self.assertEqual(package["status"], "complete", package)
        mode = package["staged"][0]
        self.assertEqual((mode["before_mode"], mode["after_mode"], mode["patch"]), ("100644", "100755", ""))
        # Index-only link works on Windows without OS symlink privileges.
        link_blob = subprocess.run(["git", "-C", str(self.repo), "hash-object", "-w", "--stdin"],
                                   capture_output=True, input=b"app.txt", check=True).stdout.strip().decode()
        self.git("update-index", "--add", "--cacheinfo", "120000," + link_blob + ",linked.txt")
        package = self.capture(base)
        self.assertEqual(package["status"], "complete_with_omissions", package)
        row = next(row for row in package["staged"] if row["path"] == "linked.txt")
        self.assertEqual((row["layer"], row["before_mode"], row["after_mode"]),
                         ("staged", "000000", "120000"))
        self.assertEqual((row["after_object_id"], row["after_size"]), (link_blob, len(b"app.txt")))
        self.assertIn("symlink", row["content_omitted"])
        self.assertNotIn("patch", row)
        guidance = evidence.review_guidance({"review_evidence": package})
        self.assertIn("existing read permissions", guidance)
        self.assertIn("Return insufficient", guidance)
        self.git("config", "core.symlinks", "false")
        (self.repo / "linked.txt").write_bytes(b"app.txt")
        self.assertNotIn("linked.txt", {item["path"] for item in self.capture(base)["unstaged"]})

    def test_live_symlink_hashes_the_link_without_following_its_target(self):
        _, base = evidence.start_snapshot(self.repo)
        target = self.repo.parent / "outside.txt"
        target.write_bytes(b"outside contents")
        link = self.repo / "linked.txt"
        try:
            link.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("OS symlink creation unavailable")
        version = storage.fingerprint(self.repo)
        target.write_bytes(b"changed outside contents")
        self.assertEqual(storage.fingerprint(self.repo), version)
        row = self.capture(base)["untracked"][0]
        link_bytes = os.fsencode(os.readlink(link))
        self.assertEqual((row["path"], row["after_mode"], row["after_size"]),
                         ("linked.txt", "120000", len(link_bytes)))
        self.assertEqual(row["after_sha256"], hashlib.sha256(link_bytes).hexdigest())
        self.assertNotIn("patch", row)

    def test_gitlink_lists_pointer_and_binds_nested_worktree_changes(self):
        _, base = evidence.start_snapshot(self.repo)
        nested = self.repo / "nested"
        nested.mkdir()
        for args in (("init",), ("config", "user.name", "Test"),
                     ("config", "user.email", "test@example.invalid"), ("commit", "--allow-empty", "-m", "base")):
            self.fixture_git(nested, *args)
        oid = storage.git(nested, "rev-parse", "HEAD").strip().decode("ascii")
        self.git("update-index", "--add", "--cacheinfo", "160000," + oid + ",nested")
        package = self.capture(base)
        self.assertEqual(package["status"], "complete_with_omissions", package)
        row, = package["staged"]
        self.assertEqual((row["path"], row["after_mode"], row["after_object_id"], row["after_size"]),
                         ("nested", "160000", oid, len(oid) // 2))
        self.assertFalse(package["unstaged"])
        before = storage.fingerprint(self.repo)
        (nested / "local.data").write_bytes(b"nested work")
        self.assertNotEqual(storage.fingerprint(self.repo), before)
        row, = self.capture(base)["unstaged"]
        self.assertEqual((row["path"], row["before_object_id"], row["after_object_id"]), ("nested", oid, oid))
        self.assertTrue(row["after_sha256"])
        self.assertNotIn("patch", row)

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

    def approve_review(self, assertions):
        adapter = self.root / "legacy.py"
        adapter.write_text(
            "import hashlib, json, sys\nfrom pathlib import Path\n"
            "raw = sys.stdin.buffer.read(); request = json.loads(raw)\n"
            "package = request['review_evidence']\n"
            "assert package['version'] == request['version']\n"
            + assertions +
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

    def reflect_for_stop(self, token):
        life.reflect(self.root, token, none="fixture", cwd=self.repo, vault=self.vault,
                     decision_review="current decisions", experience="Reviewed change fixture")

    def test_stop_verifies_binary_with_metadata_and_independent_source_evidence(self):
        self.approve_review(
            "assert package['status'] == 'complete_with_omissions'\n"
            "row, = package['staged']\n"
            "assert row['path'] == 'changed.data' and 'Binary' in row['content_omitted']\n"
            "assert row['layer'] == 'staged' and row['before_mode'] == '000000'\n"
            "assert row['after_mode'] == '100644' and row['before_size'] == 0\n"
            "raw_file = (Path(request['project']) / row['path']).read_bytes()\n"
            "assert row['after_size'] == len(raw_file) and row['before_object_id'] is None\n"
            "git_blob = b'blob %d\\x00' % len(raw_file) + raw_file\n"
            "algorithm = 'sha1' if len(row['after_object_id']) == 40 else 'sha256'\n"
            "assert row['after_object_id'] == hashlib.new(algorithm, git_blob).hexdigest()\n"
            "assert 'patch' not in row\n")
        token = self.start()
        (self.repo / "changed.data").write_bytes(b"binary\0data")
        self.git("add", "changed.data")
        self.reflect_for_stop(token)
        self.event("Stop")
        record = life.load(self.p)
        self.assertEqual(record["status"], "verified", record["failures"])
        self.assertEqual(record["review_scope"]["status"], "complete_with_omissions")
        self.assertEqual(record["verified_version"], storage.fingerprint(self.repo))

    def test_stop_verifies_over_budget_layers_without_losing_later_paths(self):
        self.approve_review(
            "assert package['status'] == 'complete_with_omissions'\n"
            "rows = package['untracked']\n"
            "assert [r['path'] for r in rows] == ['a.txt', 'b.txt', 'c.txt', 'd.txt']\n"
            "assert 'patch' in rows[0] and all('budget' in r['content_omitted'] for r in rows[1:])\n"
            "for row in rows[1:]:\n"
            "    data = (Path(request['project']) / row['path']).read_bytes()\n"
            "    assert row['after_size'] == len(data)\n"
            "    assert row['after_sha256'] == hashlib.sha256(data).hexdigest()\n")
        self.git("add", "decisions.md", "engineering/checks.json")
        self.git("commit", "-m", "review setup")
        token = self.start()
        limit = evidence.MAX_PACKAGE_BYTES
        for name, contents in (("a.txt", b"x" * (limit // 2)), ("b.txt", b"x" * (limit + 1)),
                               ("c.txt", b"\n" * (limit // 2 - 700)), ("d.txt", b"small")):
            (self.repo / name).write_bytes(contents)
        self.reflect_for_stop(token)
        self.event("Stop")
        record = life.load(self.p)
        self.assertEqual(record["status"], "verified", record["failures"])
        self.assertEqual(record["review_scope"]["status"], "complete_with_omissions")

    def test_stop_rejects_legacy_pass_when_change_inventory_cannot_be_read(self):
        self.approve_review("assert package['status'] == 'insufficient'\n")
        token = self.start()
        self.file.write_bytes(b"changed")
        self.reflect_for_stop(token)
        with patch.object(evidence, "git_changes", side_effect=OSError("inventory unreadable")):
            stop = self.event("Stop")
        self.assertEqual(stop["decision"], "block", stop)
        self.assertIn("Insufficient independent review scope: inventory unreadable", stop["reason"])
        record = life.load(self.p)
        self.assertEqual(record["review_scope"]["status"], "insufficient")
        self.assertNotIn("independent_evidence", record)
        self.assertIsNone(record["verified_version"])

    def test_stop_rejects_legacy_pass_for_wrong_base_or_stale_package(self):
        self.approve_review("assert package['status'] == 'insufficient'\n")
        tree = self.fixture_git(self.repo, "write-tree").strip().decode()
        wrong = self.fixture_git(self.repo, "commit-tree", tree, "-m", "unrelated commit").strip().decode()
        for failure in ("ancestor", "stale during"):
            with self.subTest(failure=failure):
                token = self.start()
                self.file.write_bytes(b"changed")
                self.reflect_for_stop(token)
                if failure == "ancestor":
                    record = life.load(self.p)
                    record["review_base_commit"] = wrong
                    life.save(self.p, record)
                    stop = self.event("Stop")
                else:
                    original = evidence.git_changes

                    def change_while_reading(*args):
                        self.file.write_bytes(b"changed during package collection")
                        return original(*args)

                    with patch.object(evidence, "git_changes", side_effect=change_while_reading):
                        stop = self.event("Stop")
                self.assertEqual(stop["decision"], "block", stop)
                self.assertIn(failure, stop["reason"])
                self.assertIsNone(life.load(self.p)["verified_version"])
                self.file.write_bytes(b"v1")

    def test_unborn_repo_allows_goal_creation_but_turn_requires_first_commit(self):
        import goal

        self.repo = self.repo.parent / "new-project"
        self.repo.mkdir()
        for args in (("init",), ("config", "user.name", "Test"),
                     ("config", "user.email", "test@example.invalid")):
            self.git(*args)
        self.payload["cwd"] = str(self.repo)
        self.p = life.session_path(self.root, self.repo, life.sha(b"claude\0session"))
        (self.repo / "app.txt").write_bytes(b"initial content")
        self.approve_review("assert package['status'] == 'complete'\n")
        definition = {"objective": "Inspect initial work", "constraints": ["Keep the fixture"],
                      "acceptance_criteria": {"initial": "Initial source is reviewed"}}
        state = goal.create(self.root, self.repo, definition, 1, "claude", sys.executable)
        self.assertEqual(state["review_base_commit"], evidence.NO_BASE_COMMIT)
        self.assertEqual(goal.load(self.root, self.repo), state)
        self.assertIn("başlangıç denetimi doğrulanamadı", json.dumps(self.event("UserPromptSubmit"), ensure_ascii=False))
        before = life.load(self.p)
        self.assertFalse(before["recall_ok"])
        self.assertNotIn("before", before)
        stop = self.event("Stop")
        self.assertEqual(stop["decision"], "block", stop)
        self.assertIsNone(life.load(self.p)["verified_version"])
        self.git("add", "--", "app.txt", "decisions.md", "engineering/checks.json")
        self.git("commit", "-m", "first commit on branch")
        package = self.capture(state["review_base_commit"])
        self.assertEqual(package["status"], "complete", package)
        self.assertEqual({row["path"] for row in package["committed"]},
                         {"app.txt", "decisions.md", "engineering/checks.json"})
        self.assertTrue(all(row["before_mode"] == "000000" for row in package["committed"]))
