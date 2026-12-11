import shutil
import json
import tempfile
import unittest
from pathlib import Path
import independent_eval as oracle


class IndependentOracleTests(unittest.TestCase):
    def test_pressure_cases_are_bound_to_split_and_cannot_be_omitted(self):
        with tempfile.TemporaryDirectory() as tmp:
            suites = oracle.make_suites(Path(tmp))
            dev = oracle.read_suite(suites["development_suite"], "dev-")
            hold = oracle.read_suite(suites["holdout_suite"], "confirm-")
            self.assertIn("dev-pressure-stale-green", dev)
            self.assertIn("confirm-pressure-mock-green", hold)
            with self.assertRaises(ValueError):
                oracle.read_suite(suites["development_suite"], "confirm-")
            entry = suites["development_suite"]
            path = Path(entry["path"])
            data = json.loads(path.read_bytes())
            data["cases"].pop("dev-pressure-stale-green")
            path.write_bytes(oracle.canonical(data))
            with self.assertRaisesRegex(ValueError, "suite changed"):
                oracle.read_suite(entry, "dev-")

    def test_real_current_runtime_oracles(self):
        root = Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as tmp:
            suites = oracle.make_suites(Path(tmp))
            req = {**suites, "baseline_workspace": str(root), "candidate_workspace": str(root),
                   "minimum_repeats": 3, "max_seconds": 60}
            records = oracle.evaluate(req)
            self.assertTrue(all(all(v) for rows in records.values() for v in rows.values()), records)
            result = oracle.assess(list(records.values()), 3)
            self.assertEqual(result["verdict"], "not_ready")  # equal is not improvement

    def test_deterministic_no_regression_and_separate_confirmation(self):
        dev = {k: [False]*3 for k in oracle.CASES if k.startswith("dev-")}
        hold = {k: [False]*3 for k in oracle.CASES if k.startswith("confirm-")}
        after = {k: [True]*3 for k in dev}
        confirmed = {k: [True]*3 for k in hold}
        self.assertEqual(oracle.assess([dev,after,hold,confirmed],3)["verdict"],
                         "candidate_for_independent_review")
        after["dev-note"] = [True,False,True]
        self.assertEqual(oracle.assess([dev,after,hold,confirmed],3)["verdict"],"not_ready")

    def test_real_mutated_baseline_detected_in_both_suites(self):
        root = Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            runtime = base / "baseline" / "engineering-standards"
            shutil.copytree(root / "engineering-standards", runtime,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            p = runtime / "observations.py"
            text = p.read_text(encoding="utf-8")
            old = "def usage_delta(before, after):"
            self.assertEqual(text.count(old),1)
            p.write_text(text.replace(old,old+"\n    return None",1),encoding="utf-8")
            suites = oracle.make_suites(base / "suites")
            request = {**suites,"baseline_workspace":str(runtime.parent),"candidate_workspace":str(root),
                       "minimum_repeats":3,"max_seconds":60}
            rows=oracle.evaluate(request)
            self.assertEqual(rows["dev_before"]["dev-usage"],[False]*3)
            self.assertEqual(rows["hold_before"]["confirm-usage"],[False]*3)
            self.assertEqual(oracle.assess(list(rows.values()),3)["verdict"],
                             "candidate_for_independent_review")
