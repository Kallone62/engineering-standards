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

    def run_external_project(self, project_modules, runtime_modules, imports, assertion):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            tests = root / "tests"
            tests.mkdir(parents=True)
            runtime = Path(tmp) / "runtime"
            runtime.mkdir()
            script = runtime / SCRIPT.name
            script.write_bytes(SCRIPT.read_bytes())
            for folder, modules in ((root, project_modules), (runtime, runtime_modules)):
                for name, content in modules.items():
                    (folder / (name + ".py")).write_text(content, encoding="utf-8")
            (tests / "test_fixture.py").write_text(
                "import unittest\n" + imports + "\nclass Fixture(unittest.TestCase):\n"
                "    def test_project(self):\n" + assertion + "\n", encoding="utf-8")
            for command in (["-m", "unittest", "discover"], [str(script), "--verify-unittest"]):
                with self.subTest(command=command):
                    result = subprocess.run([sys.executable, "-B", "-E", *command, "-s", "tests"],
                                            cwd=root, capture_output=True, text=True, timeout=20)
                    self.assertEqual(result.returncode, 0, result.stderr)

    def test_external_project_root_import(self):
        self.run_external_project({"myapp": "VALUE = 42\n"}, {}, "import importlib.util",
                                  "        self.assertIsNotNone(importlib.util.find_spec('myapp'))\n"
                                  "        import myapp\n"
                                  "        self.assertEqual(myapp.VALUE, 42)")

    def test_external_project_module_is_not_shadowed(self):
        self.run_external_project({"goal": "OWNER = 123\n"}, {"goal": "OWNER = -1\n"}, "import goal",
                                  "        self.assertEqual(goal.OWNER, 123)")

    def test_runtime_directory_is_not_exposed_to_project_tests(self):
        self.run_external_project({}, {"es_private_gate_fixture": "VALUE = 1\n"}, "import importlib.util",
                                  "        self.assertIsNone(importlib.util.find_spec('es_private_gate_fixture'))")

    def test_legacy_flags_and_safe_import_paths(self):
        launcher = """import runpy, sys
from pathlib import Path
flags = sys.flags
class LegacyFlags:
    def __getattr__(self, name):
        if name == 'safe_path':
            raise AttributeError(name)
        return getattr(flags, name)
sys.flags = LegacyFlags()
sys.argv = sys.argv[1:]
if not flags.isolated:
    sys.path[0] = str(Path(sys.argv[0]).parent)
runpy.run_path(sys.argv[0], run_name='__main__')
"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tests = root / "tests"
            tests.mkdir()
            (root / "es_project_import_fixture.py").write_text("VALUE = 42\n", encoding="utf-8")
            modes = [([], True), (["-I"], True), ([], False), (["-I"], False)]
            if hasattr(sys.flags, "safe_path"):
                modes.append((["-P"], False))
            for flags, legacy in modes:
                with self.subTest(flags=flags, legacy=legacy):
                    assertion = "assertIsNone" if flags else "assertIsNotNone"
                    (tests / "test_fixture.py").write_text(
                        "import unittest, importlib.util\nclass Fixture(unittest.TestCase):\n"
                        "    def test_project(self):\n"
                        f"        self.{assertion}(importlib.util.find_spec('es_project_import_fixture'))\n",
                        encoding="utf-8")
                    command = ["-c", launcher, str(SCRIPT)] if legacy else [str(SCRIPT)]
                    result = subprocess.run([sys.executable, "-B", "-E", *flags, *command,
                                             "--verify-unittest", "-s", "tests"], cwd=root,
                                            capture_output=True, text=True, timeout=20)
                    self.assertEqual(result.returncode, 0, result.stderr)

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
