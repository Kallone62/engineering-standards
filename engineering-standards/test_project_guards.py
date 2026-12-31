"""Regression tests for Project Engine and Goal Engine audit guards."""
import json
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

import goal
import lifecycle as life
import project
import project_runtime
from project_inputs import existing_files, verify_existing
from project_plan import QUEUE, registry
from project_policy import CHECKS, approve_product, config_hash
from project_repairs import independent
from project_runtime import load, store
import test_project as fixtures


def git_init(repo):
    for args in (("init",), ("config", "user.name", "Test"),
                 ("config", "user.email", "test@example.invalid")):
        subprocess.run(["git", "-C", str(repo), *args], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class ProjectGuardTests(unittest.TestCase):
    def test_approve_product_runs_real_git_ls_files_through_lifecycle_whitelist(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "root"
            repo = Path(tmp).resolve() / "repo"
            root.mkdir()
            repo.mkdir()
            git_init(repo)
            (repo / QUEUE).write_text(
                json.dumps({"urun_kontrolleri": [{"name": "Test", "argv": ["python", "-V"]}]}),
                encoding="utf-8",
            )
            reviewer = root / "reviewer.py"
            reviewer.write_text("# reviewer\n", encoding="utf-8")
            (repo / "engineering").mkdir()
            checks_path = repo / CHECKS
            checks_path.write_text(
                json.dumps({
                    "checks": [{"name": "Sözleşme", "argv": ["python", "-V"]}],
                    "assurance": {"decision_records": [QUEUE],
                                  "reviewer": {"kind": "python", "path": str(reviewer),
                                               "sha256": life.sha(reviewer.read_bytes())}},
                }),
                encoding="utf-8",
            )
            life.enable(root, repo, approve=True)
            approved = config_hash(repo)
            version = life.fingerprint(repo)
            state = load(root, repo)
            state.update(
                managed_policy=approved,
                setup={"action": "init", "owner_call": {"id": "call-1", "action": "init"}},
            )
            store(root, repo, state)
            native = {
                "approved_sha256": approved,
                "history": [{
                    "receipt_identity": {"goal_id": "a" * 64, "attempt": "b" * 64,
                                         "nonce": "c" * 64, "spec_sha256": "d" * 64},
                    "review_sha256": "e" * 64,
                    "version": version,
                }],
            }
            approve_product(root, repo, state, native, store, time.monotonic() + 30)
            self.assertEqual(len(state["approvals"]), 1)
            self.assertEqual(state["approvals"][0]["kind"], "product")
            self.assertNotEqual(config_hash(repo), approved)

            # Negative control: ignored queue file must still be rejected by real git ls-files.
            (repo / ".gitignore").write_text(QUEUE + "\n", encoding="utf-8")
            state["approvals"] = []
            native["history"][0]["version"] = life.fingerprint(repo)
            with self.assertRaisesRegex(ValueError, "Git kapsamına girmiyor"):
                approve_product(root, repo, state, native, store, time.monotonic() + 30)

    def test_goal_record_catches_alternating_failed_checks_and_review_oscillations(self):
        state = {"history": []}
        check_a = [{"check_id": "a" * 64, "output_sha256": "1" * 64, "message": "A"}]
        check_b = [{"check_id": "b" * 64, "output_sha256": "2" * 64, "message": "B"}]
        outcomes = [
            goal.record(state, {"status": "unverified", "version": "v1",
                                "failures": ["check failed"], "failed_checks": checks})
            for checks in (check_a, check_b, check_a, check_b, check_a)
        ]
        self.assertEqual(outcomes, ["running", "running", "running", "running", "stalled"])

        review_state = {"history": []}
        review_a = {"status": "unverified", "version": "v1", "failures": ["review failed"],
                    "review_context_sha256": "ctx-a",
                    "review_feedback": {"verdict": "fail", "blocking_reason": "Issue A"}}
        review_b = {"status": "unverified", "version": "v1", "failures": ["review failed"],
                    "review_context_sha256": "ctx-b",
                    "review_feedback": {"verdict": "fail", "blocking_reason": "Issue B"}}
        review_outcomes = [
            goal.record(review_state, dict(item))
            for item in (review_a, review_b, review_a, review_b, review_a)
        ]
        self.assertEqual(review_outcomes, ["running", "running", "running", "running", "stalled"])

    def test_existing_files_ignores_gitignored_caches_but_protects_tracked_and_unignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve() / "repo"
            repo.mkdir()
            git_init(repo)
            (repo / ".gitignore").write_text("__pycache__/\n*.pyc\n.pytest_cache/\n", encoding="utf-8")
            (repo / "src").mkdir()
            tracked = repo / "src" / "app.py"
            tracked.write_text("VALUE = 1\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", ".gitignore", "src/app.py"], check=True)
            untracked = repo / "notes.txt"
            untracked.write_text("keep me\n", encoding="utf-8")
            cache_dir = repo / "__pycache__"
            cache_dir.mkdir()
            pyc = cache_dir / "app.cpython-313.pyc"
            pyc.write_bytes(b"old-bytecode")
            pytest_dir = repo / ".pytest_cache"
            pytest_dir.mkdir()
            pytest_state = pytest_dir / "state"
            pytest_state.write_text("old", encoding="utf-8")

            baseline = existing_files(repo)
            self.assertIn("src/app.py", baseline)
            self.assertIn("notes.txt", baseline)
            self.assertNotIn("__pycache__/app.cpython-313.pyc", baseline)
            self.assertNotIn(".pytest_cache/state", baseline)

            pyc.write_bytes(b"regenerated-bytecode")
            pytest_state.unlink()
            verify_existing(repo, baseline)

            untracked.write_text("corrupted\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "mevcut dosyayı değiştirdi"):
                verify_existing(repo, baseline)

    def test_independent_ignores_invalid_spec_tag_without_poisoning_history(self):
        identity = {"goal_id": "a" * 64, "attempt": "b" * 64, "nonce": "c" * 64, "spec_sha256": "d" * 64}
        proof_base = {"version": "v1", "request_sha256": "e" * 64, "response_sha256": "f" * 64}
        history = [
            {
                "version": "v1",
                "receipt_identity": identity,
                "stop_rejections": [{
                    "version": "v1",
                    "receipt_identity": identity,
                    "review_feedback": {
                        **proof_base,
                        "finding_review": {
                            "new": [
                                {"criterion": "scope", "lens": "spec",
                                 "description": "[spec:yok] Yanlış kimlik", "evidence": "e1", "kind": "finding"},
                                {"criterion": "scope", "lens": "spec",
                                 "description": "[spec:kabuk]   ", "evidence": "e2", "kind": "finding"},
                            ],
                            "prior": [],
                        },
                    },
                }],
                "review_feedback": {
                    **proof_base,
                    "finding_review": {
                        "new": [
                            {"criterion": "scope", "lens": "quality",
                             "description": "[spec:aktif] Henüz bitmemiş spec", "evidence": "e3", "kind": "finding"},
                            {"criterion": "scope", "lens": "quality",
                             "description": "[spec:kabuk] Gerçek kusur", "evidence": "e4", "kind": "finding"},
                        ],
                        "prior": [],
                    },
                },
            }
        ]
        found = independent(history, {"kabuk"})
        self.assertEqual(len(found), 1)
        row = next(iter(found.values()))
        self.assertEqual((row["spec"], row["kusur"], row["kanit"]), ("kabuk", "Gerçek kusur", "e4"))


class ProjectQueuePauseConsistency(fixtures.ProjectFixture):
    def test_completed_job_blocked_by_question_clears_queue_status_on_pause(self):
        self.addCleanup(patch.stopall)
        patch.object(goal, "native_path", return_value=self.native_executable).start()
        patch.object(goal, "approval", return_value="a" * 64).start()
        patch.object(goal, "goal_base", return_value="b" * 40).start()
        for change in fixtures.without_snapshots():
            change.start()
        patch.object(life, "project", return_value=self.repo).start()
        patch.object(life, "git", return_value=b"").start()
        patch.object(life, "fingerprint", side_effect=self.version).start()
        patch.object(project_runtime, "configured_checks",
                     return_value=[{"name": "t", "argv": ["python", "-V"]}]).start()
        self.make_plan()
        state = load(self.root, self.repo)
        state["inputs"] = goal.json_hash(project.decision_rows(self.repo))
        state["jobs"][fixtures.SETUP] = {"goal_id": "c" * 64}
        fixtures.sync_plan(self.root, self.repo, state, finished=fixtures.SETUP, setup=True)

        def complete_and_pause(root, repo, native, deadline):
            self.question(target=fixtures.PRODUCT)
            life.save(goal.pause_path(root, repo), {"goal_id": native["goal_id"]})
            return self.receipt(native)

        with patch.object(goal, "run_attempt", side_effect=complete_and_pause):
            result = fixtures.drive(self.root, self.repo, state, "codex", time.monotonic() + 60)
        self.assertEqual(result["status"], "paused", result)
        saved = load(self.root, self.repo)
        self.assertNotIn(fixtures.PRODUCT, saved["jobs"])
        persisted = {row["id"]: row for row in registry(self.repo)["sira"]}
        self.assertEqual(persisted[fixtures.PRODUCT]["durum"], "bekliyor")


if __name__ == "__main__":
    unittest.main()
