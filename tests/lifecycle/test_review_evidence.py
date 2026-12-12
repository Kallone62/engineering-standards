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
        self.assertEqual(package.get("status"), "complete", package)
        self.assertEqual((package.get("base_commit"), package.get("head_commit")), (base, head))
        committed = package.get("committed")
        self.assertTrue(committed, "Expected a committed change in the pinned range")
        self.assertEqual(committed[0].get("path"), "app.txt")
        for layer, lines in {"committed": ("-v1", "+second commit"),
                             "staged": ("-second commit", "+index version"),
                             "unstaged": ("-index version", "+working version"),
                             "untracked": ("+untracked contents", "No newline at end of file")}.items():
            rows = package.get(layer, [])
            self.assertEqual(len(rows), 1, layer)
            self.assertTrue(all(line in rows[0].get("patch", "") for line in lines), package)
        self.assertNotIn("never send this", str(package))
        self.assertEqual(self.capture("moving-base").get("status"), "insufficient")

    def test_nonancestor_and_stale_collection_are_insufficient(self):
        version, base = evidence.start_snapshot(self.repo)
        tree = self.fixture_git(self.repo, "write-tree").strip().decode()
        other = self.fixture_git(self.repo, "commit-tree", tree, "-m", "unrelated commit").strip().decode()
        unrelated = self.capture(other)
        self.assertEqual(unrelated.get("status"), "insufficient", unrelated)
        self.assertIn("ancestor", unrelated.get("reason", ""))
        self.assertIn("Missing or invalid pinned review base", self.capture(None).get("reason", ""))
        original = evidence.git_changes

        def dirty_during_capture(*args):
            self.file.write_bytes(b"concurrent edit")
            return original(*args)

        with patch.object(evidence, "git_changes", side_effect=dirty_during_capture):
            package = evidence.capture(self.repo, base, version)
        self.assertEqual(package.get("status"), "insufficient")
        self.assertIn("stale during", package.get("reason", ""))
        self.assertNotIn("unstaged", package)
        self.assertIn("stale before", evidence.capture(self.repo, base, version).get("reason", ""))

    def test_mode_changes_and_index_only_links_are_inventoried(self):
        _, base = evidence.start_snapshot(self.repo)
        self.git("update-index", "--chmod=+x", "app.txt")
        package = self.capture(base)
        self.assertEqual(package.get("status"), "complete", package)
        staged = package.get("staged")
        self.assertTrue(staged, "Expected a staged mode change")
        mode = staged[0]
        self.assertEqual((mode.get("before_mode"), mode.get("after_mode"), mode.get("patch")), ("100644", "100755", ""))
        # Index-only link works on Windows without OS symlink privileges.
        link_blob = subprocess.run(["git", "-C", str(self.repo), "hash-object", "-w", "--stdin"],
                                   capture_output=True, input=b"app.txt", check=True).stdout.strip().decode()
        self.git("update-index", "--add", "--cacheinfo", "120000," + link_blob + ",linked.txt")
        package = self.capture(base)
        self.assertEqual(package.get("status"), "complete_with_omissions", package)
        row = next((row for row in package.get("staged", []) if row.get("path") == "linked.txt"), None)
        self.assertIsNotNone(row, "Expected the staged symlink in the review inventory")
        self.assertEqual((row.get("layer"), row.get("before_mode"), row.get("after_mode")),
                         ("staged", "000000", "120000"))
        self.assertEqual((row.get("after_object_id"), row.get("after_size")), (link_blob, len(b"app.txt")))
        self.assertIn("symlink", row.get("content_omitted", ""))
        self.assertNotIn("patch", row)
        guidance = evidence.review_guidance({"review_evidence": package})
        self.assertIn("existing read permissions", guidance)
        self.assertIn("Return insufficient", guidance)
        self.git("config", "core.symlinks", "false")
        (self.repo / "linked.txt").write_bytes(b"app.txt")
        unstaged = self.capture(base).get("unstaged")
        self.assertIsInstance(unstaged, list)
        self.assertTrue(all("path" in item for item in unstaged), unstaged)
        self.assertNotIn("linked.txt", {item["path"] for item in unstaged})

    def test_live_symlink_target_changes_remain_unverifiable(self):
        version, base = evidence.start_snapshot(self.repo)
        link = self.repo / "linked.txt"
        try:
            link.symlink_to("app.txt")
        except (OSError, NotImplementedError):
            self.skipTest("OS symlink creation unavailable")
        for target in ("app.txt", "different.txt"):
            with self.subTest(target=target):
                self.assertEqual(os.readlink(link), target)
                with self.assertRaisesRegex(ValueError, "Linked or escaping"):
                    storage.fingerprint(self.repo)
                self.assertEqual(evidence.capture(self.repo, base, version).get("status"), "insufficient")
                if target == "app.txt":
                    link.unlink()
                    link.symlink_to("different.txt")

    def test_fingerprint_rejects_escaping_inventory_path(self):
        git = storage.git

        def inventory(repo, *args):
            if args == ("ls-files", "--cached", "--others", "--exclude-standard", "-z"):
                return git(repo, *args) + b"../outside.txt\0"
            return git(repo, *args)

        with patch.object(storage, "git", side_effect=inventory):
            with self.assertRaisesRegex(ValueError, "Unsupported Git path"):
                storage.fingerprint(self.repo)

    def test_fingerprint_rejects_tracked_path_under_escaping_link(self):
        tracked = self.repo / "tracked"
        tracked.mkdir()
        (tracked / "file.txt").write_bytes(b"original")
        self.git("add", "tracked/file.txt")
        outside = self.repo.parent / "outside"
        tracked.rename(outside)
        try:
            tracked.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("OS symlink creation unavailable")
        with self.assertRaisesRegex(ValueError, "Linked or escaping project file ancestor"):
            evidence.checked_path(self.repo, "tracked/file.txt")
        with self.assertRaisesRegex(ValueError, "Linked or escaping project file"):
            storage.fingerprint(self.repo)

    def test_gitlink_lists_pointer_and_binds_nested_worktree_changes(self):
        _, base = evidence.start_snapshot(self.repo)
        nested = self.repo / "nested"
        nested.mkdir()
        for args in (("init",), ("config", "user.name", "Test"),
                     ("config", "user.email", "test@example.invalid")):
            self.fixture_git(nested, *args)
        nested_file = nested / "local.data"
        nested_file.write_bytes(b"base contents")
        self.fixture_git(nested, "add", "local.data")
        self.fixture_git(nested, "commit", "-m", "base")
        oid = storage.git(nested, "rev-parse", "HEAD").strip().decode("ascii")
        self.git("update-index", "--add", "--cacheinfo", "160000," + oid + ",nested")
        package = self.capture(base)
        self.assertEqual(package.get("status"), "complete_with_omissions", package)
        staged = package.get("staged", [])
        self.assertEqual(len(staged), 1)
        row = staged[0]
        self.assertEqual((row.get("path"), row.get("after_mode"), row.get("after_object_id"), row.get("after_size")),
                         ("nested", "160000", oid, len(oid) // 2))
        self.assertIn("unstaged", package)
        self.assertFalse(package["unstaged"])
        before = storage.fingerprint(self.repo)
        nested_file.write_bytes(b"nested work")
        self.assertNotEqual(storage.fingerprint(self.repo), before)
        unstaged = self.capture(base).get("unstaged", [])
        self.assertEqual(len(unstaged), 1)
        row = unstaged[0]
        self.assertEqual((row.get("path"), row.get("before_object_id"), row.get("after_object_id")), ("nested", oid, oid))
        self.assertTrue(row.get("after_sha256"))
        self.assertNotIn("patch", row)
        nested_file.write_bytes(b"base contents")
        self.assertEqual(storage.fingerprint(self.repo), before)

    def test_gitlink_without_populated_worktree_is_unverifiable(self):
        _, base = evidence.start_snapshot(self.repo)
        self.git("update-index", "--add", "--cacheinfo", "160000," + base + ",nested")
        with self.assertRaisesRegex(ValueError, "Submodule contents require separate verification"):
            storage.fingerprint(self.repo)
        (self.repo / "nested").mkdir()
        with self.assertRaisesRegex(ValueError, "Submodule contents require separate verification"):
            storage.fingerprint(self.repo)

    def test_linked_worktree_has_its_own_layers_and_preserves_main_index(self):
        _, base = evidence.start_snapshot(self.repo)
        linked = self.repo.parent / "linked"
        self.git("worktree", "add", "--detach", str(linked), base)
        (self.repo / "main-only.txt").write_bytes(b"main index bytes")
        self.git("add", "main-only.txt")
        index = storage.git(self.repo, "ls-files", "--stage", "-z")
        (linked / "linked-only.txt").write_bytes(b"linked worktree bytes")
        package = evidence.capture(linked, base, storage.fingerprint(linked))
        self.assertEqual(package.get("status"), "complete", package)
        self.assertIn("staged", package)
        self.assertFalse(package["staged"])
        self.assertEqual([row.get("path") for row in package.get("untracked", [])], ["linked-only.txt"])
        self.assertEqual(storage.git(self.repo, "ls-files", "--stage", "-z"), index)

    def test_git_checkout_crlf_and_sparse_paths(self):
        self.git("config", "core.autocrlf", "true")
        self.file.write_bytes(b"clean\nlines\n")
        self.git("add", "app.txt")
        self.git("commit", "-m", "text fixture")
        _, base = evidence.start_snapshot(self.repo)
        self.file.write_bytes(b"clean\r\nlines\r\n")
        package = self.capture(base)
        self.assertEqual(package.get("status"), "complete", package)
        self.assertIn("unstaged", package)
        self.assertFalse(package["unstaged"])
        self.file.write_bytes(b"changed\r\nlines\r\n")
        self.assertEqual(len(self.capture(base).get("unstaged", [])), 1)
        self.git("update-index", "--skip-worktree", "app.txt")
        self.assertIn("Skip-worktree", self.capture(base).get("reason", ""))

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
            "assert {'review_evidence', 'version', 'required'} <= request.keys()\n"
            "package = request['review_evidence']\n"
            "assert 'version' in package and package['version'] == request['version']\n"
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
            "assert package.get('status') == 'complete_with_omissions'\n"
            "staged = package.get('staged', [])\n"
            "assert len(staged) == 1\n"
            "row = staged[0]\n"
            "assert row.get('path') == 'changed.data' and 'Binary' in row.get('content_omitted', '')\n"
            "assert row.get('layer') == 'staged' and row.get('before_mode') == '000000'\n"
            "assert row.get('after_mode') == '100644' and row.get('before_size') == 0\n"
            "assert 'project' in request\n"
            "raw_file = (Path(request['project']) / row['path']).read_bytes()\n"
            "assert row.get('after_size') == len(raw_file) and 'before_object_id' in row and row['before_object_id'] is None\n"
            "git_blob = b'blob %d\\x00' % len(raw_file) + raw_file\n"
            "assert 'after_object_id' in row\n"
            "algorithm = 'sha1' if len(row['after_object_id']) == 40 else 'sha256'\n"
            "assert row['after_object_id'] == hashlib.new(algorithm, git_blob).hexdigest()\n"
            "assert 'patch' not in row\n")
        token = self.start()
        (self.repo / "changed.data").write_bytes(b"binary\0data")
        self.git("add", "changed.data")
        self.reflect_for_stop(token)
        self.event("Stop")
        record = life.load(self.p)
        self.assertEqual(record.get("status"), "verified", record.get("failures"))
        self.assertEqual(record.get("review_scope", {}).get("status"), "complete_with_omissions")
        self.assertEqual(record.get("verified_version"), storage.fingerprint(self.repo))

    def test_stop_verifies_over_budget_layers_without_losing_later_paths(self):
        self.approve_review(
            "assert package.get('status') == 'complete_with_omissions'\n"
            "rows = package.get('untracked', [])\n"
            "assert [r.get('path') for r in rows] == ['a.txt', 'b.txt', 'c.txt', 'd.txt']\n"
            "assert 'patch' in rows[0] and all('budget' in r.get('content_omitted', '') for r in rows[1:])\n"
            "assert 'project' in request\n"
            "for row in rows[1:]:\n"
            "    data = (Path(request['project']) / row['path']).read_bytes()\n"
            "    assert row.get('after_size') == len(data)\n"
            "    assert row.get('after_sha256') == hashlib.sha256(data).hexdigest()\n")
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
        self.assertEqual(record.get("status"), "verified", record.get("failures"))
        self.assertEqual(record.get("review_scope", {}).get("status"), "complete_with_omissions")

    def test_stop_rejects_legacy_pass_when_change_inventory_cannot_be_read(self):
        self.approve_review("assert package.get('status') == 'insufficient'\n")
        token = self.start()
        self.file.write_bytes(b"changed")
        self.reflect_for_stop(token)
        with patch.object(evidence, "git_changes", side_effect=OSError("inventory unreadable")):
            stop = self.event("Stop")
        self.assertEqual(stop.get("decision"), "block", stop)
        self.assertIn("Insufficient independent review scope: inventory unreadable", stop.get("reason", ""))
        record = life.load(self.p)
        self.assertEqual(record.get("review_scope", {}).get("status"), "insufficient")
        self.assertNotIn("independent_evidence", record)
        self.assertIn("verified_version", record)
        self.assertIsNone(record["verified_version"])

    def test_stop_rejects_legacy_pass_for_wrong_base_or_stale_package(self):
        self.approve_review("assert package.get('status') == 'insufficient'\n")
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
                self.assertEqual(stop.get("decision"), "block", stop)
                self.assertIn(failure, stop.get("reason", ""))
                state = life.load(self.p)
                self.assertIn("verified_version", state)
                self.assertIsNone(state["verified_version"])
                self.file.write_bytes(b"v1")

    def test_unborn_repo_allows_goal_creation_and_verified_turn(self):
        import goal

        self.repo = self.repo.parent / "new-project"
        self.repo.mkdir()
        for args in (("init",), ("config", "user.name", "Test"),
                     ("config", "user.email", "test@example.invalid")):
            self.git(*args)
        self.payload["cwd"] = str(self.repo)
        self.p = life.session_path(self.root, self.repo, life.sha(b"claude\0session"))
        self.file = self.repo / "app.txt"
        self.file.write_bytes(b"initial content")
        self.approve_review(
            "assert package.get('status') == 'complete'\n"
            "assert package.get('base_commit') == package.get('head_commit') == 'unborn'\n"
            "assert request.get('mechanical_evidence', {}).get('git_head') == 'unborn'\n"
            "assert 'committed' in package and not package['committed']\n"
            "staged = package.get('staged', [])\n"
            "unstaged = package.get('unstaged', [])\n"
            "assert len(staged) == len(unstaged) == 1\n"
            "assert staged[0].get('path') == unstaged[0].get('path') == 'app.txt'\n"
            "assert '+initial content' in staged[0].get('patch', '')\n"
            "assert '+working content' in unstaged[0].get('patch', '')\n"
            "untracked = package.get('untracked', [])\n"
            "assert all('path' in r for r in untracked)\n"
            "assert {r['path'] for r in untracked} >= {'new.txt'}\n")
        definition = {"objective": "Inspect initial work", "constraints": ["Keep the fixture"],
                      "acceptance_criteria": {"initial": "Initial source is reviewed"}}
        state = goal.create(self.root, self.repo, definition, 1, "claude", sys.executable)
        self.assertEqual(state.get("review_base_commit"), evidence.NO_BASE_COMMIT)
        self.assertEqual(goal.load(self.root, self.repo), state)
        token = self.start()
        before = life.load(self.p)
        self.assertTrue(before.get("recall_ok"))
        self.assertEqual(before.get("review_base_commit"), evidence.NO_BASE_COMMIT)
        self.assertEqual(before.get("before"), storage.fingerprint(self.repo))
        self.git("add", "--", "app.txt")
        self.file.write_bytes(b"working content")
        (self.repo / "new.txt").write_bytes(b"untracked content")
        self.reflect_for_stop(token)
        self.event("Stop")
        result = life.load(self.p)
        self.assertEqual(result.get("status"), "verified", result)
        self.assertEqual(result.get("verified_version"), storage.fingerprint(self.repo))
        self.git("add", "--", "app.txt", "decisions.md", "engineering/checks.json")
        self.git("commit", "-m", "first commit on branch")
        package = self.capture(state["review_base_commit"])
        self.assertEqual(package.get("status"), "complete", package)
        committed = package.get("committed", [])
        self.assertEqual({row.get("path") for row in committed},
                         {"app.txt", "decisions.md", "engineering/checks.json"})
        self.assertTrue(all(row.get("before_mode") == "000000" for row in committed))

    def test_directory_without_git_is_not_an_unborn_repository(self):
        folder = self.repo.parent / "without-git"
        folder.mkdir()
        with self.assertRaises(ValueError):
            evidence.start_snapshot(folder)
        self.assertIsNone(self.event("UserPromptSubmit", cwd=str(folder)))
