"""Targeted mutation tests of critical gates; not a full mutation score."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
MUTANTS = [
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
                                     cwd=root, capture_output=True, encoding="utf-8", timeout=45)
                output = run.stdout + run.stderr
                self.assertNotEqual(run.returncode, 0, "Surviving mutation: " + test)
                self.assertIn("FAIL:", output, "Mutation must fail a test assertion, not crash: " + output)
                self.assertNotIn("ERROR:", output, output)


if __name__ == "__main__":
    unittest.main()
