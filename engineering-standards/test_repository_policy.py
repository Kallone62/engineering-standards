"""Repo-specific ratchet and existing review-contract regressions."""
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import assurance

ROOT = Path(__file__).resolve().parent.parent


def load_tool(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / ".github" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


guard = load_tool("size_guard")
review = load_tool("configure_architecture_review")


class SizePolicyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name)
        self.git("init", "-q")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.base = self.commit({"a.py": b"# initial\n"})

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args], stderr=subprocess.PIPE)

    def commit(self, files):
        for name, raw in files.items():
            path = self.repo / name
            if raw is None:
                path.unlink()
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(raw)
        self.git("add", "-A")
        self.git("commit", "-qm", "fixture")
        return self.git("rev-parse", "HEAD").decode().strip()

    def test_new_limits_and_renamed_debt(self):
        old = self.commit({"large.py": b"#\n" * 700})
        new = self.commit({"large.py": None, "renamed.py": b"#\n" * 700,
                           "test_new.py": b"#\n" * 500,
                           "too_long.PY": b"x" * (guard.PY_BYTES + 1),
                           "doc.MD": b"a" * (guard.MD_BYTES + 1),
                           "exact.md": b"a" * guard.MD_BYTES})
        self.assertEqual(guard.check(self.repo, old, new), [
            ("doc.MD", "bytes", guard.MD_BYTES + 1, guard.MD_BYTES),
            ("renamed.py", "lines", 700, 500),
            ("too_long.PY", "bytes", guard.PY_BYTES + 1, guard.PY_BYTES),
        ])

    def test_ratchet_uses_each_dimension_and_each_path(self):
        old = self.commit({"large.py": b"#\n" * 700, "long.py": b"x" * 45000})
        smaller = self.commit({"large.py": b"#\n" * 600, "long.py": b"x" * 44000})
        self.assertEqual(guard.check(self.repo, old, smaller), [])
        grown = self.commit({"large.py": b"#\n" * 601, "long.py": b"x" * 43999})
        self.assertEqual(guard.check(self.repo, smaller, grown), [("large.py", "lines", 601, 600)])
        bigger_bytes = self.commit({"large.py": b"#\n" * 550, "long.py": b"x" * 44001})
        self.assertEqual(guard.check(self.repo, grown, bigger_bytes),
                         [("long.py", "bytes", 44001, 43999)])

    def test_reaching_default_releases_only_normal_budget(self):
        old = self.commit({"a.py": b"#\n" * 501})
        reduced = self.commit({"a.py": b"#\n" * 499})
        self.assertEqual(guard.check(self.repo, old, reduced), [])
        at_limit = self.commit({"a.py": b"#\n" * 500})
        self.assertEqual(guard.check(self.repo, reduced, at_limit), [])
        over = self.commit({"a.py": b"#\n" * 501})
        self.assertEqual(guard.check(self.repo, at_limit, over), [("a.py", "lines", 501, 500)])

    def test_utf8_bytes_and_committed_candidate_not_worktree(self):
        raw = "\u0131".encode("utf-8") * (guard.MD_BYTES // 2 + 1)
        sha = self.commit({"new.md": raw})
        (self.repo / "new.md").write_text("small", encoding="utf-8")
        self.assertEqual(guard.check(self.repo, self.base, sha),
                         [("new.md", "bytes", guard.MD_BYTES + 2, guard.MD_BYTES)])

    def test_wrong_baseline_fails_closed(self):
        newer = self.commit({"a.py": b"# newer\n"})
        with self.assertRaises(ValueError):
            guard.check(self.repo, newer, self.base)
        with self.assertRaises(ValueError):
            guard.check(self.repo, "main", newer)
        with self.assertRaises(subprocess.CalledProcessError):
            guard.check(self.repo, "a" * 40, newer)

    def test_candidate_code_never_executed(self):
        sha = self.commit({"explosive_name.py": b"raise RuntimeError('not a verifier')\n"})
        self.assertEqual(guard.check(self.repo, self.base, sha), [])


class ArchitecturePolicyTests(unittest.TestCase):
    def setUp(self):
        self.criteria = json.loads((ROOT / ".github/architecture-review.json").read_text(encoding="utf-8"))
        self.config = {"checks": [{"name": "existing", "argv": ["python", "-V"]}],
                       "assurance": {"reviewer": {"path": "fixture", "sha256": "a" * 64},
                                     "decision_records": ["decisions.md"],
                                     "acceptance_criteria": {"existing": "Preserve this criterion"}}}

    def test_preserves_existing_policy_and_is_idempotent(self):
        configured = review.prepare(self.config, self.criteria)
        self.assertEqual(configured["checks"], self.config["checks"])
        self.assertEqual(configured["assurance"]["reviewer"], self.config["assurance"]["reviewer"])
        self.assertEqual(configured["assurance"]["acceptance_criteria"], {
            "existing": "Preserve this criterion", **self.criteria})
        self.assertEqual(configured["assurance"]["decision_records"],
                         ["decisions.md", *review.RECORDS])
        self.assertEqual(review.prepare(configured, self.criteria), configured)
        self.assertEqual(set(self.config["assurance"]["acceptance_criteria"]), {"existing"})

    def test_rejects_conflict_and_missing_reviewer(self):
        first = next(iter(self.criteria))
        self.config["assurance"]["acceptance_criteria"][first] = "different approved criterion"
        with self.assertRaises(ValueError):
            review.prepare(self.config, self.criteria)
        self.config["assurance"]["reviewer"] = None
        with self.assertRaises(ValueError):
            review.prepare(self.config, self.criteria)

    def test_existing_independent_gate_requires_all_architecture_results(self):
        configured = review.prepare(self.config, self.criteria)["assurance"]
        criteria = configured["acceptance_criteria"]
        self.assertEqual(len(self.criteria), 5)
        request = assurance.bind_acceptance({"required": ["independent"]}, configured)
        self.assertEqual(request["acceptance_criteria"], criteria)
        good = {key: {"status": "pass", "evidence": "fixture evidence"} for key in criteria}
        self.assertEqual(assurance.require_acceptance_pass(criteria, good), good)
        for key in self.criteria:
            with self.subTest(key=key):
                for status in ("fail", "insufficient"):
                    with self.assertRaises(ValueError):
                        assurance.require_acceptance_pass(criteria, {
                            **good, key: {"status": status, "evidence": "fixture finding"}})
                missing = {name: row for name, row in good.items() if name != key}
                with self.assertRaises(ValueError):
                    assurance.require_acceptance_pass(criteria, missing)
