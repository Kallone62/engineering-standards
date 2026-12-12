import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import experiments
import harbor_eval as harbor
import independent_eval as oracle


def native(reward=1):
    return {"schema_version":1,"id":"fixture","task_name":"task",
            "started_at":"2026-01-01T00:00:00Z","finished_at":"2026-01-01T00:00:01Z",
            "verifier_result":{"rewards":{"reward":reward}},"reward_valid":True,
            "verifier_environment_mode":"separate","exception_info":None,
            "agent_info":{"name":"codex","version":"fixture","model_info":{"name":"model","provider":"provider"}},
            "agent_result":{"n_input_tokens":10,"n_cache_tokens":2,"n_output_tokens":5}}


def fixture(split, revision, wins):
    tasks = {}
    for i in range(5):
        name = split+str(i)
        tasks[name]=[]
        for j in range(3):
            row=harbor.trial(native(int(j<wins)))
            row.update(task_checksum="checksum-"+name,
                       trial_id_sha256=hashlib.sha256((name+revision+str(j)).encode()).hexdigest())
            tasks[name].append(row)
    return {"schema":1,"kind":"harbor","k":3,"lock_sha256":("a" if split=="dev" else "b")*64,
            "suite_sha256":("d" if split=="dev" else "e")*64,"source_revision":revision,
            "agent":["codex","fixture","model","provider"],"harbor_version":"fixture",
            "task_digests":{name:"digest-"+name for name in tasks},"tasks":tasks}


@unittest.skipUnless(sys.platform == "win32", "Windows path aliases require Windows")
class WindowsSuitePathTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve() / "long evaluation suite directory"
        self.oracle_entry = oracle.make_suites(self.folder)["development_suite"]

        exe = self.folder / "harbor"
        exe.write_bytes(b"fixture executable")
        dataset = self.folder / "dataset"
        task = dataset / "task"
        task.mkdir(parents=True)
        (task / "task.toml").write_text("fixture", encoding="utf-8")
        identity, _ = harbor.dataset_identity(dataset)
        raw = harbor.canonical({
            "schema": 1, "harbor": {"path": str(exe), "sha256": harbor.digest(exe.read_bytes())},
            "dataset": {"path": str(dataset), "sha256": identity},
            "agent": "codex", "model": "fixture", "harbor_version": "fixture",
        })
        manifest = self.folder / "owner-named.json"
        manifest.write_bytes(raw)
        self.harbor_entry = {"path": str(manifest), "sha256": harbor.digest(raw)}

    def assert_suite_folder_alias(self, alias):
        oracle_path = alias / Path(self.oracle_entry["path"]).name
        oracle_entry = {**self.oracle_entry, "path": str(oracle_path)}
        self.assertTrue(oracle_path.samefile(self.oracle_entry["path"]))
        self.assertEqual(oracle.read_suite(oracle_entry, "dev-"), oracle.read_suite(self.oracle_entry, "dev-"))
        with self.assertRaisesRegex(ValueError, "outside the source repository"):
            oracle.read_suite(oracle_entry, "dev-", outside=self.folder)

        harbor_path = alias / Path(self.harbor_entry["path"]).name
        self.assertTrue(harbor_path.samefile(self.harbor_entry["path"]))
        harbor_entry = {**self.harbor_entry, "path": str(harbor_path)}
        self.assertEqual(harbor.suite(harbor_entry), harbor.suite(self.harbor_entry))

    def test_manifest_accepts_real_short_directory_name(self):
        import ctypes
        from ctypes import wintypes

        short_name = ctypes.WinDLL("kernel32", use_last_error=True).GetShortPathNameW
        short_name.argtypes = (wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD)
        short_name.restype = wintypes.DWORD
        size = short_name(str(self.folder), None, 0)
        if not size:
            self.skipTest(f"GetShortPathNameW could not query the suite directory (WinError {ctypes.get_last_error()})")
        buffer = ctypes.create_unicode_buffer(size)
        written = short_name(str(self.folder), buffer, size)
        if not written:
            self.skipTest(f"GetShortPathNameW could not obtain the suite directory alias (WinError {ctypes.get_last_error()})")
        self.assertLess(written, size, "GetShortPathNameW reported a larger buffer after the size query")
        alias = Path(buffer.value)
        if alias == self.folder:
            self.skipTest("GetShortPathNameW returned the long path because no distinct 8.3 name is available")
        self.assert_suite_folder_alias(alias)

    def test_manifest_accepts_different_drive_letter_case(self):
        drive = self.folder.drive
        if len(drive) != 2 or drive[1] != ":":
            self.skipTest("The temporary directory does not have a drive letter")
        alias = Path(drive.swapcase() + str(self.folder)[len(drive):])
        self.assertNotEqual(str(alias), str(self.folder))
        self.assert_suite_folder_alias(alias)

    def test_manifest_accepts_extended_length_prefix(self):
        if len(self.folder.drive) != 2 or self.folder.drive[1] != ":":
            self.skipTest("The temporary directory does not have a drive letter")
        self.assert_suite_folder_alias(Path("\\\\?\\" + str(self.folder)))


class HarborTests(unittest.TestCase):
    def test_suite_outside_home_and_temp_is_rejected_before_open(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            home, temp = folder / "home", folder / "temp"
            home.mkdir()
            temp.mkdir()
            exe = folder / "harbor"
            exe.write_bytes(b"fixture executable")
            dataset = folder / "dataset"
            task = dataset / "task"
            task.mkdir(parents=True)
            (task / "task.toml").write_text("fixture", encoding="utf-8")
            identity, _ = harbor.dataset_identity(dataset)
            raw = harbor.canonical({
                "schema": 1, "harbor": {"path": str(exe), "sha256": harbor.digest(exe.read_bytes())},
                "dataset": {"path": str(dataset), "sha256": identity},
                "agent": "codex", "model": "fixture", "harbor_version": "fixture",
            })
            manifest = folder / "home-other" / "owner-named.json"
            manifest.parent.mkdir()
            manifest.write_bytes(raw)
            entry = {"path": str(manifest), "sha256": harbor.digest(raw)}
            with (patch.object(Path, "home", return_value=home),
                  patch.object(tempfile, "gettempdir", return_value=str(temp)),
                  patch.object(harbor.os, "open", wraps=harbor.os.open) as open_file):
                with self.assertRaisesRegex(ValueError, "home or temporary directory"):
                    harbor.suite(entry)
                open_file.assert_not_called()

    def test_suite_path_must_be_absolute_regular_and_bounded(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            manifest = folder / "owner-named.json"
            manifest.write_bytes(b"{}")
            directory = folder / "directory"
            directory.mkdir()
            large = folder / "large.json"
            large.write_bytes(b" " * (harbor.MAX_SUITE_BYTES + 1))
            for path, error in (
                    (Path(manifest.name), "must be absolute"),
                    (directory / ".." / manifest.name, "contain no '..' components"),
                    (directory, "small regular file"), (large, "small regular file")):
                entry = {"path": str(path), "sha256": "a" * 64}
                with self.subTest(path=path), patch.object(harbor.os, "open") as open_file:
                    with self.assertRaisesRegex(ValueError, error):
                        harbor.suite(entry)
                    open_file.assert_not_called()

    def test_reward_execution_and_usage_are_independent(self):
        row=harbor.trial(native(0))
        self.assertEqual(row["outcome"],"task_fail")
        self.assertEqual(row["execution"],"complete")
        self.assertIsNone(row["usage"]["cost_usd"])
        errored=native(1)
        errored["exception_info"]={"exception_type":"ApiError","exception_message":"SECRET"}
        row=harbor.trial(errored)
        self.assertEqual(row["outcome"],"infra_error")
        self.assertTrue(row["reward_valid"])
        self.assertEqual(row["native_reward"],1)
        self.assertEqual(row["fault_domains"],["provider"])
        self.assertEqual(harbor.trial({**native(),"exception_info":{"exception_type":"AgentTimeoutError"}})["fault_domains"],["agent_execution"])
        self.assertEqual(harbor.trial({**native(),"exception_info":{"exception_type":"UnexpectedError"}})["outcome"],"not_checked")
        self.assertNotIn("SECRET",json.dumps(row))
        self.assertIsNone(row["assert_passed"])
        for invalid in ({**native(),"reward_valid":False},
                        {**native(),"verifier_environment_mode":"shared"},
                        {**native(),"finished_at":None},
                        {**native(),"verifier_result":{"rewards":{"reward":0.5}}}):
            self.assertEqual(harbor.trial(invalid)["outcome"],"not_checked")

    def test_comparison_and_nonregression(self):
        records=[fixture("dev","1"*40,2),fixture("dev","2"*40,3),
                 fixture("hold","1"*40,2),fixture("hold","2"*40,3)]
        def assess(rows):
            return experiments.assess_harbor(rows,"1"*40,"2"*40,"d"*64,"e"*64)
        result=assess(records)
        self.assertEqual(result["verdict"],"candidate_for_independent_review")
        self.assertFalse(result["promotion_authorized"])
        self.assertIsNone(result["native_metrics"]["hold_after"]["observed_usage"]["cost_usd"]["total"])
        bad=copy.deepcopy(records)
        bad[3]["tasks"]["hold0"][0]["error_types"]=["ApiError"]
        self.assertEqual(assess(bad)["verdict"],"not_ready")
        bad=copy.deepcopy(records)
        bad[3]["lock_sha256"]="c"*64
        self.assertEqual(assess(bad)["verdict"],"not_ready")
        bad=copy.deepcopy(records)
        bad[3]["source_revision"]="3"*40
        with self.assertRaises(ValueError):
            assess(bad)
        bad=copy.deepcopy(records)
        bad[3]["tasks"]["hold0"][0]["trial_id_sha256"]=bad[2]["tasks"]["hold0"][0]["trial_id_sha256"]
        with self.assertRaises(ValueError):
            assess(bad)

    def test_quality_preserving_time_optimization_is_explicit_and_conservative(self):
        records=[fixture("dev","1"*40,3),fixture("dev","2"*40,3),
                 fixture("hold","1"*40,3),fixture("hold","2"*40,3)]
        for idx in (0,2):
            for rows in records[idx]["tasks"].values():
                for row in rows:
                    row["duration_seconds"]=2.0
        def assess(rows,metric="wall_seconds",gain=0.1):
            return experiments.assess_harbor(rows,"1"*40,"2"*40,"d"*64,"e"*64,
                                             minimum_gain=gain,optimization_metric=metric)
        self.assertEqual(assess(records,"success_rate")["verdict"],"not_ready")
        result=assess(records)
        self.assertEqual(result["verdict"],"candidate_for_independent_review")
        self.assertEqual(result["resource_efficiency"]["holdout"]["mean_relative_reduction"],0.5)
        self.assertFalse(result["promotion_authorized"])
        self.assertEqual(assess(records,gain=0.6)["verdict"],"not_ready")
        bad=copy.deepcopy(records)
        bad[3]["tasks"]["hold0"][0].update(outcome="task_fail",assert_passed=False,native_reward=0)
        self.assertIn("efficiency_quality_not_all_pass:holdout",assess(bad)["blockers"])
        bad=copy.deepcopy(records)
        bad[3]["tasks"]["hold0"][0]["duration_known"]=False
        self.assertEqual(assess(bad)["verdict"],"not_ready")
        bad=copy.deepcopy(records)
        for row in bad[3]["tasks"]["hold0"]:
            row["duration_seconds"]=3.0
        self.assertIn("efficiency_task_time_regression:holdout",assess(bad)["blockers"])
        bad=copy.deepcopy(records)
        for row in bad[3]["tasks"]["hold0"]:
            row["duration_seconds"]=2.0
        self.assertIn("insufficient_efficiency_holdout_signal",assess(bad)["blockers"])
        bad=copy.deepcopy(records)
        bad[3]["lock_sha256"]="c"*64
        self.assertEqual(assess(bad)["verdict"],"not_ready")

    def test_native_lock_normalizes_only_source_mount(self):
        with tempfile.TemporaryDirectory() as tmp:
            one, two=Path(tmp)/"a",Path(tmp)/"b"
            s={"agent":"codex","model":"model","harbor_version":"fixture"}
            def lock(path):
                row={"task":{"name":"task","digest":"digest"},"agent":{"name":"codex","model_name":"model"},
                     "environment":{"type":"docker","mounts":[{"type":"bind","source":str(path),
                         "target":harbor.SOURCE_TARGET,"read_only":True}]},
                     "verifier":{"disable":False,"environment_mode":"separate"}}
                return {"schema_version":3,"harbor":{"version":"fixture"},"n_concurrent_trials":1,
                        "retry":{"max_retries":0},"trials":[copy.deepcopy(row) for _ in range(3)]}
            a=lock(one)
            b=lock(two)
            self.assertEqual(harbor.normalized_lock(a,s,one,["task"],3),
                             harbor.normalized_lock(b,s,two,["task"],3))
            b["trials"][0]["environment"]["mounts"][0]["read_only"]=False
            with self.assertRaises(ValueError):
                harbor.normalized_lock(b,s,two,["task"],3)

    def test_native_job_directory_parsing(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            export=folder/"source"
            export.mkdir()
            s={"agent":"codex","model":"model","harbor_version":"fixture"}
            row={"task":{"name":"task","digest":"digest"},"agent":{"name":"codex","model_name":"model"},
                 "environment":{"type":"docker","mounts":[{"type":"bind","source":str(export),
                     "target":harbor.SOURCE_TARGET,"read_only":True}]},
                 "verifier":{"disable":False,"environment_mode":"separate"}}
            (folder/"lock.json").write_text(json.dumps({"schema_version":3,"harbor":{"version":"fixture"},
                  "n_concurrent_trials":1,"retry":{"max_retries":0},"trials":[row]*3}),encoding="utf-8")
            (folder/"result.json").write_text(json.dumps({"schema_version":1,"finished_at":"2026-01-01T00:00:00Z",
                  "n_total_trials":3,"stats":{"n_completed_trials":3}}),encoding="utf-8")
            for i in range(3):
                trial=folder/("trial-"+str(i))
                trial.mkdir()
                (trial/"result.json").write_text(json.dumps({**native(),"id":str(i),"task_checksum":"checksum"}),encoding="utf-8")
            self.assertEqual(len(harbor.collect(folder,s,export,["task"],3)["tasks"]["task"]),3)
            (folder/"trial-0"/"result.json").unlink()
            with self.assertRaises(ValueError):
                harbor.collect(folder,s,export,["task"],3)
