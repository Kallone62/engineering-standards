"""Real subprocess regressions for the deterministic unittest gate."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().with_name("hook_runtime.py")


class VerifiedUnittestTests(unittest.TestCase):
    def run_suite(self, body=None, pattern="test*.py"):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            if body is not None:
                (root / "test_fixture.py").write_text(
                    "import unittest\n\nclass Fixture(unittest.TestCase):\n" + body,
                    encoding="utf-8")
            return subprocess.run([sys.executable, "-B", str(SCRIPT), "--verify-unittest",
                                   "-s", str(root), "-p", pattern], cwd=root,
                                  capture_output=True, text=True, timeout=20)

    def test_empty_and_wrong_pattern_fail(self):
        for result in (self.run_suite(),
                       self.run_suite("    def test_ok(self): pass\n", "absent*.py")):
            self.assertNotEqual(result.returncode, 0, result.stderr)
            self.assertIn("no passing test or subtest", result.stderr)

    def test_only_skipped_or_expected_failure_is_not_evidence(self):
        for body in ('    @unittest.skip("fixture")\n    def test_skip(self): pass\n',
                     '    @unittest.expectedFailure\n    def test_fail(self): self.fail()\n',
                     '    def test_sub(self):\n        with self.subTest(i=1): self.skipTest("fixture")\n'):
            with self.subTest(body=body):
                result = self.run_suite(body)
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertIn("no passing test or subtest", result.stderr)

    def test_success_with_optional_skips_passes(self):
        result = self.run_suite('    def test_ok(self): self.assertEqual(1, 1)\n'
                                '    @unittest.skip("fixture")\n    def test_skip(self): pass\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self.run_suite('    def test_sub(self):\n'
                                '        with self.subTest(i=1): self.skipTest("fixture")\n'
                                '        with self.subTest(i=2): self.assertTrue(True)\n')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_failure_error_and_loader_error_are_not_masked(self):
        for body in ('    def test_bad(self): self.fail()\n',
                     '    def test_bad(self): raise RuntimeError("fixture")\n',
                     '    def test_bad(self)\n        pass\n'):
            with self.subTest(body=body):
                result = self.run_suite('    def test_ok(self): pass\n' + body)
                self.assertNotEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
