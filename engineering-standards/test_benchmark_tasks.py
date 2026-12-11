import json
from pathlib import Path
import tempfile
import subprocess
import sys
import tomllib
import unittest

import benchmark_tasks as tasks
import benchmark_oracle as oracle


class PilotOracleTests(unittest.TestCase):
    def test_all_correct_solutions_and_negative_controls(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name in [*tasks.TASKS,tasks.TEST_TASK]:
                with self.subTest(task=name):
                    output=root/name
                    output.mkdir()
                    spec=tasks.oracle_data(name)
                    quality=name==tasks.TEST_TASK
                    file=output/("test_cases.json" if quality else "program.py")
                    good=tasks.GOOD_TEST if quality else tasks.script(tasks.TASKS[name]["gold"])
                    bad=tasks.BAD_TEST if quality else tasks.script(tasks.TASKS[name]["starter"])
                    tasks.write(output/"contract.txt",tasks.CONTRACT)
                    tasks.write(file,good)
                    self.assertTrue(oracle.evaluate(output,spec))
                    tasks.write(file,bad)
                    self.assertFalse(oracle.evaluate(output,spec))
                    tasks.write(file,good)
                    tasks.write(output/"contract.txt","tampered")
                    self.assertFalse(oracle.evaluate(output,spec))

    def test_generate_standard_tasks_without_exposing_oracle_to_agent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"dataset"
            result=tasks.generate(root,"python:3.11-slim",max_seconds=900)
            self.assertEqual(result["tasks"],7)
            for task in root.iterdir():
                with self.subTest(task=task.name):
                    spec=tomllib.loads((task/"task.toml").read_text(encoding="utf-8"))
                    self.assertEqual(spec["verifier"]["environment_mode"],"separate")
                    self.assertEqual(spec["agent"]["timeout_sec"],900)
                    self.assertEqual(spec["verifier"]["timeout_sec"],900)
                    self.assertEqual(spec["verifier"]["environment"]["network_mode"],"no-network")
                    self.assertIn("/app/output",spec["artifacts"])
                    self.assertIn("/app/public_check.py",spec["artifacts"])
                    self.assertFalse((task/"environment"/"oracle.json").exists())
                    self.assertFalse((task/"environment"/"solution").exists())
                    oracle_spec=json.loads((task/"tests"/"oracle.json").read_text(encoding="utf-8"))
                    self.assertEqual(oracle_spec["schema"],1)
                    self.assertIn("public_check.py",oracle_spec["protected"])
                    fixture=task/"environment"/"fixture"
                    filename="test_cases.json" if task.name==tasks.TEST_TASK else "program.py"
                    good=tasks.GOOD_TEST if task.name==tasks.TEST_TASK else tasks.script(tasks.TASKS[task.name]["gold"])
                    if task.name in ("stale-build-result","independent-proof"):
                        check=subprocess.run([sys.executable,"-B","public_check.py"],cwd=fixture,
                                             capture_output=True,timeout=10)
                        self.assertNotEqual(check.returncode,0)
                    tasks.write(fixture/"output"/filename,good)
                    self.assertTrue(oracle.evaluate(fixture/"output",oracle_spec))
                    tasks.write(fixture/"public_check.py","tampered")
                    self.assertFalse(oracle.evaluate(fixture/"output",oracle_spec))
            with self.assertRaises(ValueError):
                tasks.generate(root,"python:3.11-slim")

    def test_strict_json_equality_and_duplicate_keys(self):
        self.assertFalse(oracle.same({"accepted":True},{"accepted":1}))
        with self.assertRaises(ValueError):
            json.loads('{"a":1,"a":2}',object_pairs_hook=oracle.strict_pairs)
