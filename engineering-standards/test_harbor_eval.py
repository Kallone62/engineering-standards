import copy
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import experiments
import harbor_eval as harbor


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


class HarborTests(unittest.TestCase):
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
