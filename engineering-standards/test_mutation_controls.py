"""Targeted mutation tests of critical gates; not a full mutation score."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
MUTANTS = [
    ("assurance.py", "if unrelated_notes:", "if True:",
     "test_assurance.SyncTests.test_unreviewed_note_not_in_commit"),
    ("lifecycle/state_machine.py", "if (_storage.project(vault) != vault.resolve() or",
     "if False and (_storage.project(vault) != vault.resolve() or",
     "test_lifecycle.LifecycleTests.test_resubmission_rejects_committed_note"),
    ("assurance.py", "if preflight and not outgoing:", "if False:",
     "test_assurance.SyncTests.test_preflight_checks_push_access_even_when_heads_match"),
    ("lifecycle/state_machine.py", "if resubmitted[source] != digest:", "if False:",
     "test_lifecycle.LifecycleTests.test_resubmit_untracked_note_for_current_review"),
    ("project.py", 'if sync["status"] != "synced" and not sync.get("untracked_notes_only"):',
     "if False:", "test_project.ProjectRun.test_init_and_run_require_memory_sync_before_harness"),
    ("project_plan.py", 'if [goal.json_hash(entry) for entry in entries[:len(previous)]] != previous:',
     'if False:', "test_project.ProjectRun.test_verified_system_decisions_only_grow"),
    ("goal.py", 'and previous.get("review_context_sha256") == row.get("review_context_sha256")',
     'and True', "test_goal.GoalTests.test_review_stalls_only_on_repeated_obstacle_and_evidence"),
    ("goal.py", 'and previous.get("failed_checks") == row["failed_checks"]', 'and False',
     "test_goal.GoalTests.test_only_consecutive_equal_failed_check_outputs_stall"),
    ("hook_runtime.py", 'return stable + "\\n\\n" + current if current else stable',
     'return current + "\\n\\n" + stable if current else stable',
     "test_lifecycle.LifecycleTests.test_ordinary_turns_keep_instructions_before_changing_memory_and_turn_commands"),
    ("lifecycle/storage.py", 'if status == "rejected":', 'if False:',
     "test_assurance.KnowledgeTests.test_status_origin_and_rejected_recall"),
    ("assurance.py", 'data.get("request_sha256") != key or ', '',
     "test_assurance.KnowledgeTests.test_reviewer_rejects_self_asserted_or_stale_result"),
    ("lifecycle/state_machine.py", 'if value.get("nonce") != nonce or ', 'if ',
     "test_lifecycle.LifecycleTests.test_stale_token"),
    ("assurance.py", 'if not set(outgoing) <= set(pending):', 'if False:',
     "test_assurance.SyncTests.test_unreviewed_commit_and_stale_note_never_pushed"),
    ("project_runtime.py", 'or identity.get("goal_id") != job["goal_id"]', 'or False',
     "test_project.ProjectRun.test_forged_receipt_identity_never_advances"),
    ("project_plan.py", 'if key in owners:', 'if False:',
     "test_project.ProjectChecks.test_duplicate_ownership_including_windows_case"),
    ("project_inputs.py", 'if not unchanged:', 'if False:',
     "test_project.ProjectRun.test_init_rejects_moved_or_rewritten_existing_files"),
    ("project_policy.py", 'if life.fingerprint(repo) != receipt["version"]:', 'if False:',
     "test_project_policy.ProjectApprovals.test_post_receipt_control_change_cannot_be_approved"),
    ("project_policy.py", 'or bootstrap.get("automatic_codex") is not True', 'or False',
     "test_reviewer_renewal.ReviewerRenewal.test_explicit_native_is_not_replaced"),
    ("project_runtime.py", 'if goal.json_hash(proposals(record)) != state["reviewed_checks"]:', 'if False:',
     "test_project_policy.ProjectApprovals.test_changed_list_after_release_requires_revision"),
    ("project_repairs.py", 'if row.get("tur") == "son-denetim":', 'if False:',
     "test_project_policy.ProjectApprovals.test_final_audit_requires_every_in_scope_decision"),
]


class MutationControls(unittest.TestCase):
    def test_critical_guards_are_detected(self):
        for name, old, new, test in MUTANTS:
            with self.subTest(mutant=name, test=test), tempfile.TemporaryDirectory() as tmp:
                checkout = Path(tmp) / "repo"
                shutil.copytree(HERE.parent, checkout,
                                ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc"))
                root = checkout / "engineering-standards"
                # Preserve the runtime package and focused test tree in the isolated mutant.
                target = root / name
                original = target.read_text(encoding="utf-8")
                self.assertEqual(original.count(old), 1)
                target.write_text(original.replace(old, new), encoding="utf-8")
                run = subprocess.run([sys.executable, "-m", "unittest", test],
                                     cwd=root, capture_output=True, encoding="utf-8", timeout=45,
                                     env={**os.environ, "PYTHONIOENCODING": "utf-8:backslashreplace"})
                self.assertIsNotNone(run.stdout, f"Missing UTF-8 stdout from mutation target: {test}")
                self.assertIsNotNone(run.stderr, f"Missing UTF-8 stderr from mutation target: {test}")
                output = run.stdout + run.stderr
                self.assertNotEqual(run.returncode, 0, "Surviving mutation: " + test)
                self.assertIn("FAIL:", output, "Mutation must fail a test assertion, not crash: " + output)
                self.assertNotIn("ERROR:", output, output)


if __name__ == "__main__":
    unittest.main()
