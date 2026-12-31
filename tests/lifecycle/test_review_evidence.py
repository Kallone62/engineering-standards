import hashlib
import json
import os
import random
import subprocess
import sys
from unittest.mock import patch

import lifecycle as life
import project_versions
from lifecycle import storage
from lifecycle import review_evidence as evidence
from .fixture import LifecycleFixture


class ReviewEvidenceTests(LifecycleFixture):
    def capture(self, base, snapshot=None):
        return evidence.capture(self.repo, base, storage.fingerprint(self.repo), snapshot)

    def begin(self):
        """What a goal keeps when it starts."""
        return evidence.goal_base(self.repo), project_versions.now(self.repo)

    def work(self, base, snapshot):
        package = self.capture(base, snapshot)
        self.assertIn(package["status"], ("complete", "complete_with_omissions"), package)
        return {row["path"]: row for row in package["changes"]}, package

    def write(self, name, data):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def test_only_the_files_this_work_added_changed_or_deleted_are_in_the_package(self):
        for number in range(40):
            self.write(f"earlier/{number}.py", b"earlier work\n" * 30)
        self.write("earlier/touched.py", b"".join(b"line %d\n" % number for number in range(60)))
        self.write("earlier/gone.py", b"gone one\ngone two\n")
        self.file.write_bytes(b"left uncommitted by an earlier job\n")
        base, snapshot = self.begin()
        self.assertEqual(self.work(base, snapshot)[1]["changes"], [])
        text = (self.repo / "earlier/touched.py").read_bytes()
        self.write("earlier/touched.py", text.replace(b"line 41\n", b"line forty-one\n"))
        (self.repo / "earlier/gone.py").unlink()
        self.write("new.py", "yeni satır\n".encode())
        rows, package = self.work(base, snapshot)
        self.assertEqual({name: row["status"] for name, row in rows.items()},
                         {"earlier/touched.py": "modified", "earlier/gone.py": "deleted", "new.py": "added"})
        self.assertEqual(package["status"], "complete")
        patch_text = rows["earlier/touched.py"]["patch"]
        self.assertIn("@@ -39,7 +39,7 @@", patch_text)
        self.assertIn("-line 41\n+line forty-one\n", patch_text)
        self.assertNotIn("line 20", patch_text)
        self.assertIn("-gone one\n-gone two\n", rows["earlier/gone.py"]["patch"])
        self.assertIn("+yeni satır\n", rows["new.py"]["patch"])
        self.assertNotIn("earlier work", str(package))
        self.assertEqual(package["not_on_disk"], [])

    def test_the_snapshot_leaves_branch_index_and_status_alone(self):
        self.write("staged.txt", b"staged")
        self.git("add", "staged.txt")
        self.file.write_bytes(b"changed")
        self.write("untracked.txt", b"untracked")

        def seen():
            return [self.fixture_git(self.repo, *args) for args in (
                ("status", "--porcelain", "-uall"), ("ls-files", "--stage"), ("symbolic-ref", "HEAD"), ("log", "--all", "--oneline", "HEAD"),
                ("branch", "--list"))] + [(self.repo / ".git/index").read_bytes(), storage.fingerprint(self.repo)]
        before = seen()
        project_versions.now(self.repo)
        self.assertEqual(seen(), before)
        base, snapshot = self.begin()
        self.assertEqual(self.work(base, snapshot)[1]["changes"], [])

    def test_commits_made_during_the_work_are_its_changes(self):
        base, snapshot = self.begin()
        self.write("made.py", b"committed line\n")
        self.file.write_bytes(b"committed too\n")
        self.git("add", ".")
        self.git("commit", "-m", "during the work")
        rows, package = self.work(base, snapshot)
        self.assertNotEqual(package["head_commit"], base)
        self.assertEqual(rows.keys(), {"made.py", "app.txt"})
        self.assertIn("+committed line", rows["made.py"]["patch"])
        self.assertEqual(package["not_on_disk"], [])
        # Taken back on disk only: the commit still delivers it.
        (self.repo / "made.py").unlink()
        rows, package = self.work(base, snapshot)
        self.assertNotIn("made.py", rows)
        self.assertEqual([(row["path"], row["in"]) for row in package["not_on_disk"]], [("made.py", "commit")])
        self.assertEqual(storage.git(self.repo, "cat-file", "blob", package["not_on_disk"][0]["object"]), b"committed line\n")

    def test_a_file_without_its_lines_says_why_in_a_short_row(self):
        self.write("old.bin", b"\0old")
        base, snapshot = self.begin()
        self.write("old.bin", b"\0new!")
        self.write("shot.png", b"\x89PNG\0" + b"x" * 50)
        self.write("lock.json", b"a line of a lock file\n" * 20000)
        self.write("data.txt", b"x\n" * (evidence.MAX_COMPARED // 2 + 1))
        with patch.object(evidence.difflib, "unified_diff", side_effect=AssertionError("compared")):  # Their size says it already.
            rows, package = self.work(base, snapshot)
        self.assertEqual(package["status"], "complete_with_omissions")
        self.assertEqual(rows["shot.png"], {"path": "shot.png", "status": "added", "not_inline": "Binary or non-UTF-8 content", "size": 55})
        self.assertEqual((rows["old.bin"]["status"], rows["old.bin"]["size"]), ("modified", 5))
        self.assertEqual(storage.git(self.repo, "cat-file", "blob", rows["old.bin"]["before_object"]), b"\0old")
        self.assertEqual(rows["lock.json"], {"path": "lock.json", "status": "added", "not_inline": "changes too long to carry",
                                             "size": 440000, "lines": 20000})
        self.assertEqual((rows["data.txt"]["not_inline"], rows["data.txt"]["lines"]), ("large file", evidence.MAX_COMPARED // 2 + 1))
        self.assertLess(len(json.dumps(package["changes"])), 800)

    def test_small_changes_of_a_long_file_are_shown_and_a_slow_comparison_is_not_begun(self):
        unique = [b'  "k%d": 1,\n' % number for number in range(6000)]
        repeated = [b"%d\n" % (number % 150) for number in range(19000)]
        self.write("unique.json", b"".join(unique))
        self.write("repeated.txt", b"".join(repeated))
        base, snapshot = self.begin()
        unique[10], unique[5000] = b'  "k10": 2,\n', b'  "k5000": 2,\n'
        repeated[9000] = b"changed\n"
        self.write("unique.json", b"".join(unique))
        self.write("repeated.txt", b"".join(repeated))
        rows, _ = self.work(base, snapshot)
        self.assertIn("@@ -8,7 +8,7 @@", rows["unique.json"]["patch"])
        self.assertIn("@@ -4998,7 +4998,7 @@", rows["unique.json"]["patch"])
        self.assertIn('-  "k5000": 1,\n+  "k5000": 2,\n', rows["unique.json"]["patch"])
        self.assertEqual(rows["repeated.txt"]["patch"], "--- before\n+++ after\n@@ -8998,7 +8998,7 @@\n 147\n 148\n 149\n-0\n+changed\n 1\n 2\n 3\n")
        self.write("repeated.txt", b"".join(b"%d\n" % (number * 7 % 150) for number in range(19000)))
        self.write("unique.json", storage.git(self.repo, "cat-file", "blob", evidence.entries(self.repo, snapshot)["unique.json"][1]))
        with patch.object(evidence.difflib, "unified_diff", side_effect=AssertionError("compared")):
            row = self.work(base, snapshot)[0]["repeated.txt"]
        self.assertEqual((row["not_inline"], row["lines"]), ("large change", 19000))

    def test_only_a_change_that_cannot_fit_is_refused_before_comparing(self):
        choice = random.Random(7)
        words = ["a\n", "b\n", "ğ\n", '"tırnak"\t\n', "\\\n", "uzun satır " * 3 + "\n", "\n", "😀\n"]
        refused = 0
        for _ in range(400):
            before, after = ([choice.choice(words) for _ in range(choice.randrange(1, 40))] for _ in range(2))
            if choice.random() < 0.3:
                after[-1] = after[-1].rstrip("\n") or "x"
            old, new = "".join(before).encode(), "".join(after).encode()
            size = len(json.dumps(evidence.patch(old, new)))
            with patch.object(evidence, "MAX_PATCH", size):  # It just fits.
                self.assertFalse(evidence.certainly_too_long(evidence.text_lines(old), evidence.text_lines(new)))
                self.assertTrue(evidence.patch(old, new) or old == new)
            with patch.object(evidence, "MAX_PATCH", size // 3):
                refused += evidence.certainly_too_long(evidence.text_lines(old), evidence.text_lines(new))
        self.assertGreater(refused, 100)

    def test_changes_all_over_a_long_file_are_refused_without_comparing(self):
        old, new = ("".join(f'{{\n"id": {number},\n"price": {number * 7 + step}\n}},\n' for number in range(10000)).encode() for step in (0, 1))
        with patch.object(evidence.difflib, "unified_diff", side_effect=AssertionError("compared")):
            with self.assertRaisesRegex(evidence.ContentOmitted, "too long to carry"):
                evidence.patch(old, new)

    def test_the_lines_of_a_patch_are_those_of_the_whole_file(self):
        """Applying what is shown gives the new file, whatever both sides share."""
        for old, new in (("a b c d e f g h i", "a b c d X f g h i"), ("a a a a a a", "a a a a a a a a"), ("a a a a a a a a", "a a a"),
                         ("a b c", "b c"), ("a b c", "a b c d"), ("a", "b"), ("x a b c d e f", "a b c d e f y"), ("1 2 3 4 5 6 7 8 9", "1 2 3 4 6 7 8 9")):
            before, after = ("".join(word + "\n" for word in text.split()) for text in (old, new))
            with self.subTest(old=old, new=new):
                expected = "".join(evidence.difflib.unified_diff(before.splitlines(True), after.splitlines(True), "before", "after", n=3))
                shown = evidence.patch(before.encode(), after.encode())
                folder = self.root / "patch"
                folder.mkdir(exist_ok=True)
                (folder / "f").write_bytes(before.encode())
                subprocess.run(["git", "-c", "core.autocrlf=false", "apply", "--unidiff-zero", "-p0", "-"], cwd=folder, check=True, capture_output=True,
                               input=shown.replace("--- before\n+++ after\n", "--- f\n+++ f\n").encode())
                self.assertEqual((folder / "f").read_bytes(), after.encode())
                self.assertEqual(shown.count("@@"), expected.count("@@"))

    def test_there_is_no_limit_on_all_changes_together(self):
        base, snapshot = self.begin()
        for number in range(8):
            self.write(f"part{number}.txt", b"y" * 100_000)
        rows, package = self.work(base, snapshot)
        self.assertEqual((package["status"], len(rows)), ("complete", 8))
        self.assertTrue(all("y" * 100_000 in row["patch"] for row in rows.values()))

    def test_secret_and_ignored_files_are_never_carried(self):
        self.write(".gitignore", b"ignored.txt\n")
        self.write("known.pem", b"KEY-ONE")
        self.git("add", ".")
        self.git("commit", "-m", "base with a key")
        self.write("later.txt", b"plain")
        base, snapshot = self.begin()
        self.assertEqual(self.work(base, snapshot)[1]["changes"], [])
        self.write("known.pem", b"KEY-TWO")
        self.write(".env", b"KEY-THREE")
        self.write("ignored.txt", b"KEY-FOUR")
        self.write(".gitignore", b"ignored.txt\nlater.txt\n")
        self.write("later.txt", b"KEY-FIVE")
        rows, package = self.work(base, snapshot)
        self.assertEqual({name: (row["status"], row.get("not_inline")) for name, row in rows.items()}, {
            ".env": ("added", "secret name"), "known.pem": ("modified", "secret name"), ".gitignore": ("modified", None),
            "later.txt": ("modified", "ignored by Git")})
        self.assertNotIn("KEY-", str(package))
        (self.repo / "known.pem").unlink()
        self.assertEqual(self.work(base, snapshot)[0]["known.pem"]["status"], "deleted")

    def test_an_untracked_secret_is_named_also_when_it_is_deleted(self):
        self.write(".env", b"A=1")
        base, snapshot = self.begin()
        self.assertEqual(self.work(base, snapshot)[0][".env"]["status"], "unknown")  # Its content is not kept to compare with.
        (self.repo / ".env").unlink()
        rows, package = self.work(base, snapshot)
        self.assertEqual(rows, {".env": {"path": ".env", "status": "deleted", "not_inline": "secret name"}})
        self.assertEqual(package["status"], "complete_with_omissions")
        # Also when the work rested after it, and others began to use a key of their own.
        left = project_versions.now(self.repo)
        self.write("other.pem", b"B")
        rows, _ = self.work(base, project_versions.own_start(self.repo, [(snapshot, left)]))
        self.assertEqual({name: row["status"] for name, row in rows.items()}, {".env": "deleted", "other.pem": "unknown"})

    def test_the_form_of_a_secret_file_is_shown(self):
        base, snapshot = self.begin()
        self.write(".env.example", b"API_KEY=\n")
        self.assertIn("+API_KEY=", self.work(base, snapshot)[0][".env.example"]["patch"])

    def test_what_others_changed_while_work_rested_is_not_its_change(self):
        for name in ("mine.txt", "both.txt", "theirs.txt", "gone.txt"):
            self.write(name, b"start\n")
        base, start = self.begin()
        self.write("mine.txt", b"mine\n")
        self.write("both.txt", b"mine\n")
        left = project_versions.now(self.repo)
        self.write("both.txt", b"theirs\n")
        self.write("theirs.txt", b"theirs\n")
        self.write("other.txt", b"theirs\n")
        (self.repo / "gone.txt").unlink()
        rows, _ = self.work(base, project_versions.own_start(self.repo, [(start, left)]))
        self.assertEqual(rows.keys(), {"mine.txt", "both.txt"})
        self.assertIn("-start\n+theirs", rows["both.txt"]["patch"])

    def test_a_change_during_the_capture_of_a_goal_is_refused(self):
        base, snapshot = self.begin()
        self.file.write_bytes(b"work")
        version, original = storage.fingerprint(self.repo), evidence.with_content

        def late(*args):
            row = original(*args)
            self.write("late.txt", b"late")
            return row
        with patch.object(evidence, "with_content", side_effect=late):
            package = evidence.capture(self.repo, base, version, snapshot)
        self.assertEqual(package["status"], "insufficient")
        self.assertIn("stale during", package["reason"])
        self.assertNotIn("changes", package)

    def test_without_a_snapshot_the_disk_is_compared_with_the_base_commit(self):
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
        self.assertEqual(package.get("status"), "complete_with_omissions", package)
        self.assertEqual((package.get("base_commit"), package.get("head_commit")), (base, head))
        rows = {row["path"]: row for row in package["changes"]}
        self.assertEqual(rows.keys(), {"app.txt", "new.txt"})
        self.assertIn("-v1\n\\ No newline at end of file\n+working version\n", rows["app.txt"]["patch"])
        self.assertNotIn("second commit", str(rows))
        # Nobody can tell when it was made, so it is named and not taken for this work's.
        self.assertEqual(rows["new.txt"], {"path": "new.txt", "status": "unknown", "size": 18,
                                           "not_inline": "not in the base commit; may be older than this work"})
        self.assertEqual([(row["path"], row["in"], storage.git(self.repo, "cat-file", "blob", row["object"]))
                          for row in package["not_on_disk"]],
                         [("app.txt", "commit", b"second commit\n"), ("app.txt", "index", b"index version\n")])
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
        self.assertNotIn("changes", package)
        self.assertIn("stale before", evidence.capture(self.repo, base, version).get("reason", ""))

    def test_mode_changes_and_index_only_links_are_inventoried(self):
        _, base = evidence.start_snapshot(self.repo)
        self.git("update-index", "--chmod=+x", "app.txt")
        package = self.capture(base)
        self.assertEqual(package.get("status"), "complete", package)
        self.assertEqual(package["changes"], [])
        self.assertEqual([(row["path"], row["in"], row["mode"]) for row in package["not_on_disk"]], [("app.txt", "index", "100755")])
        # Index-only link works on Windows without OS symlink privileges.
        link_blob = subprocess.run(["git", "-C", str(self.repo), "hash-object", "-w", "--stdin"],
                                   capture_output=True, input=b"app.txt", check=True).stdout.strip().decode()
        self.git("update-index", "--add", "--cacheinfo", "120000," + link_blob + ",linked.txt")
        package = self.capture(base)
        link = {"path": "linked.txt", "in": "index", "mode": "120000", "object": link_blob}
        self.assertIn(link, package["not_on_disk"])
        guidance = evidence.review_guidance({"review_evidence": package})
        self.assertIn("existing read permissions", guidance)
        self.assertIn("Return insufficient", guidance)
        self.git("config", "core.symlinks", "false")
        (self.repo / "linked.txt").write_bytes(b"app.txt")
        package = self.capture(base)
        self.assertIn(link, package["not_on_disk"])
        self.assertEqual([row["path"] for row in package["changes"]], ["linked.txt"])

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
        self.assertEqual([(row["path"], row["status"], row["not_inline"]) for row in package["changes"]],
                         [("nested", "unknown", "repository inside this one")])
        self.assertEqual(package["not_on_disk"], [])
        self.git("commit", "-m", "pointer")
        base, snapshot = self.begin()
        for start in (None, snapshot):  # A snapshot holds no such repository.
            with self.subTest(snapshot=start):
                self.assertEqual(self.capture(base, start)["changes"], [])
                before = storage.fingerprint(self.repo)
                nested_file.write_bytes(b"nested work")
                self.assertNotEqual(storage.fingerprint(self.repo), before)
                self.assertEqual(self.capture(base, start)["changes"], [
                    {"path": "nested", "status": "modified", "not_inline": "repository inside this one", "before_object": oid}])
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
        self.assertEqual([row["path"] for row in package["changes"]], ["linked-only.txt"], package)
        self.assertEqual(package["not_on_disk"], [])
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
        self.assertEqual((package["changes"], package["not_on_disk"]), ([], []))
        self.file.write_bytes(b"changed\r\nlines\r\n")
        row, = self.capture(base)["changes"]
        self.assertIn("-clean\n+changed\n lines\n", row["patch"])  # Git's own line ends are no change.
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
            "row, = [r for r in package['changes'] if r['path'] == 'changed.data']\n"
            "raw_file = (Path(request['project']) / row['path']).read_bytes()\n"
            "assert row['size'] == len(raw_file) and 'patch' not in row and row['not_inline']\n")
        token = self.start()
        (self.repo / "changed.data").write_bytes(b"binary\0data")
        self.git("add", "changed.data")
        self.reflect_for_stop(token)
        self.event("Stop")
        record = life.load(self.p)
        self.assertEqual(record.get("status"), "verified", record.get("failures"))
        self.assertEqual(record.get("review_scope", {}).get("status"), "complete_with_omissions")
        self.assertEqual(record.get("verified_version"), storage.fingerprint(self.repo))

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
            "assert package.get('base_commit') == package.get('head_commit') == 'unborn'\n"
            "assert request.get('mechanical_evidence', {}).get('git_head') == 'unborn'\n"
            "assert {r['path'] for r in package['changes']} >= {'app.txt', 'new.txt'}\n"
            "assert [(r['path'], r['in']) for r in package['not_on_disk']] == [('app.txt', 'index')]\n")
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
        rows, package = self.work(state["review_base_commit"], state["review_snapshot"])
        self.assertEqual(rows.keys(), {"app.txt", "new.txt"})
        self.assertIn("-initial content", rows["app.txt"]["patch"])
        self.assertIn("+working content", rows["app.txt"]["patch"])
        self.assertEqual(package["not_on_disk"], [])

    def test_directory_without_git_is_not_an_unborn_repository(self):
        folder = self.repo.parent / "without-git"
        folder.mkdir()
        with self.assertRaises(ValueError):
            evidence.start_snapshot(folder)
        self.assertIsNone(self.event("UserPromptSubmit", cwd=str(folder)))
