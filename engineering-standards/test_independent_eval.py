import shutil
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import independent_eval as oracle


class IndependentOracleTests(unittest.TestCase):
    def test_manifest_outside_home_and_temp_is_rejected_before_open(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            home, temp = folder / "home", folder / "temp"
            home.mkdir()
            temp.mkdir()
            entry = oracle.make_suites(folder / "temp-other")["development_suite"]
            with (patch.object(Path, "home", return_value=home),
                  patch.object(tempfile, "gettempdir", return_value=str(temp)),
                  patch.object(oracle.os, "open", wraps=oracle.os.open) as open_file):
                with self.assertRaisesRegex(ValueError, "home or temporary directory"):
                    oracle.read_suite(entry, "dev-")
                open_file.assert_not_called()

    def test_manifest_path_must_be_absolute_named_regular_and_bounded(self):
        with tempfile.TemporaryDirectory() as tmp:
            entry = oracle.make_suites(Path(tmp))["development_suite"]
            path = Path(entry["path"])
            renamed = path.with_name("renamed.json")
            wrong_split = path.with_name(f"holdout_suite-{entry['sha256']}.json")
            for alias in (renamed, wrong_split):
                shutil.copyfile(path, alias)
            directory = path.parent / "directory"
            directory.mkdir()
            (directory / path.name).mkdir()
            large = directory / "large" / path.name
            large.parent.mkdir()
            large.write_bytes(b" " * (oracle.MAX_SUITE_BYTES + 1))
            for candidate, error in (
                    (renamed, "suite filename"), (wrong_split, "suite filename"),
                    (Path(path.name), "must be absolute"),
                    (directory / ".." / path.name, "contain no '..' components"),
                    (directory / path.name, "small regular file"), (large, "small regular file")):
                with self.subTest(path=candidate), patch.object(oracle.os, "open") as open_file:
                    with self.assertRaisesRegex(ValueError, error):
                        oracle.read_suite({**entry, "path": str(candidate)}, "dev-")
                    open_file.assert_not_called()

    def test_linked_manifest_and_parent_are_rejected_before_open(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            entry = oracle.make_suites(folder / "suites")["development_suite"]
            path = Path(entry["path"])
            linked_file = folder / path.name
            linked_parent = folder / "linked-suites"
            try:
                linked_file.symlink_to(path)
                linked_parent.symlink_to(path.parent, target_is_directory=True)
            except (NotImplementedError, OSError) as exc:
                self.skipTest(f"Symlinks unavailable: {exc}")
            for candidate in (linked_file, linked_parent / path.name):
                with self.subTest(path=candidate), patch.object(oracle.os, "open") as open_file:
                    with self.assertRaisesRegex(ValueError, "links or reparse points"):
                        oracle.read_suite({**entry, "path": str(candidate)}, "dev-")
                    open_file.assert_not_called()

    def test_invalid_entry_is_rejected_before_open(self):
        with tempfile.TemporaryDirectory() as tmp:
            entry = oracle.make_suites(Path(tmp))["development_suite"]
            for invalid in ([], {}, {**entry, "path": 1}, {**entry, "sha256": 1},
                            {**entry, "sha256": "a" * 63}, {**entry, "sha256": "g" * 64}):
                with self.subTest(entry=invalid), patch.object(oracle.os, "open") as open_file:
                    with self.assertRaisesRegex(ValueError, "Invalid oracle suite entry"):
                        oracle.read_suite(invalid, "dev-")
                    open_file.assert_not_called()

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
            raw = path.read_bytes()
            changed_hash = oracle.digest(raw)
            changed = path.with_name(f"development_suite-{changed_hash}.json")
            changed.write_bytes(raw)
            with self.assertRaisesRegex(ValueError, "Unrecognized frozen oracle suite"):
                oracle.read_suite({"path": str(changed), "sha256": changed_hash}, "dev-")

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
