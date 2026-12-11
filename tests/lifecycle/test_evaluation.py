import json
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from unittest.mock import patch

import lifecycle as life
from install import run, NAMES
from hook_runtime import configured_checks
from . import fixture


class EvaluationTests(fixture.LifecycleFixture):
    def test_failed_check_diagnostics_survive_and_trigger_specific_recurrence(self):
        cfg = self.repo / "engineering" / "checks.json"
        cfg.parent.mkdir()
        cfg.write_text(json.dumps({"checks":[{"name":"fixture","argv":[sys.executable,"-c",
                       "raise AssertionError('PRIVATE_SENTINEL')"]}]}), encoding="utf-8")
        self.git("add",".")
        self.git("commit","-m","check fixture")
        life.enable(self.root,self.repo,approve=True)
        turns=[]
        for i in range(2):
            token=self.start()
            life.reflect(self.root,token,none="fixture",vault=self.vault,cwd=self.repo,
                         decision_review="reviewed")
            result=self.event("Stop")
            self.assertEqual(result["decision"],"block")
            self.assertIn("AssertionError",result["reason"])
            self.assertNotIn("PRIVATE_SENTINEL",result["reason"])
            turns.append(life.load(self.p)["nonce"])
        report=life.diagnostic_report(self.root,self.repo,turns[0])
        self.assertEqual(report["unavailable"],0)
        self.assertEqual(report["records"][0]["checks"][0]["status"],"failed")
        self.assertNotIn("PRIVATE_SENTINEL",json.dumps(report))
        active=life.policy(self.root,self.repo)
        signals=life.improvement_signals(self.root,self.repo,active)["signals"]
        specific=[s for s in signals if s["category"]=="diagnostic_pattern"]
        self.assertEqual(len(specific),1)
        self.assertEqual(set(specific[0]["sample_ids"]),set(turns))
        # A turn id from this project is not visible through another project.
        other=self.repo.parent/"other"
        other.mkdir()
        self.assertEqual(life.diagnostic_report(self.root,other,turns[0])["records"],[])

    def test_process_evidence_reaches_evaluation_without_averaging(self):
        token=self.start()
        life.reflect(self.root,token,none="fixture",vault=self.vault,cwd=self.repo,
                     decision_review="reviewed",experience="fixture process")
        quality={name:{"status":"insufficient","evidence":"fixture unknown"}
                 for name in life.assurance.PROCESS_DIMENSIONS}
        quality["tool_use"]={"status":"deficient","evidence":"fixture observed failure"}
        with patch.object(life.assurance,"review",return_value={"evidence":{"learning":"fixture"},
                         "process_quality":quality}) as review:
            self.assertEqual(self.event("Stop"),{})
            self.assertTrue(review.call_args.args[2]["process_evaluation"])
        group=life.evaluation_report(self.root,self.repo)["groups"][0]
        self.assertEqual(group["process_review_samples"],1)
        self.assertEqual(group["process_quality"]["tool_use"]["deficient"],1)
        self.assertEqual(group["process_quality"]["harness_reliability"]["insufficient"],1)
        self.assertEqual(group["verified_duration_samples"],1)
        self.assertEqual(group["process_review_verdicts"]["pass"],1)

    def test_rejected_process_review_remains_evidence_not_acceptance(self):
        token=self.start()
        life.reflect(self.root,token,none="fixture",vault=self.vault,cwd=self.repo,
                     decision_review="reviewed",experience="fixture process")
        quality={name:{"status":"insufficient","evidence":"fixture unknown"}
                 for name in life.assurance.PROCESS_DIMENSIONS}
        quality["verification_quality"]={"status":"deficient","evidence":"fixture failed review"}
        with patch.object(life.assurance,"review",side_effect=life.assurance.ReviewRejected(
                         "Independent reviewer did not pass",quality,"fail",
                         blocking_reason="learning evidence missing",findings="Tests passed",
                         evidence={"learning":"Not established"})):
            self.assertEqual(self.event("Stop")["decision"],"block")
        state=life.load(self.p)
        self.assertEqual(state["rejected_review"]["blocking_reason"],"learning evidence missing")
        self.assertEqual(state["rejected_review"]["findings"],"Tests passed")
        self.assertNotIn("independent_evidence",state)
        self.assertIsNone(state["verified_version"])
        record=life.diagnostic_report(self.root,self.repo,state["nonce"])["records"][0]
        self.assertEqual(record["rejected_review"],state["rejected_review"])
        group=life.evaluation_report(self.root,self.repo)["groups"][0]
        self.assertEqual(group["unverified"],1)
        self.assertEqual(group["accepted_learning"],0)
        self.assertEqual(group["process_review_verdicts"]["fail"],1)
        self.assertEqual(group["process_quality"]["verification_quality"]["deficient"],1)

    def test_evaluation_retains_turns_and_first_close(self):
        token = self.start()
        self.assertEqual(self.event("Stop")["decision"], "block")
        life.reflect(self.root, token, none="routine check", vault=self.vault,
                     cwd=self.repo, decision_review="reviewed project decisions")
        self.assertEqual(self.event("Stop"), {})
        self.start()
        report = life.evaluation_report(self.root, self.repo)
        self.assertEqual(len(report["groups"]), 1)
        group = report["groups"][0]
        self.assertEqual(group["samples"], 2)
        self.assertEqual(group["verified"], 1)
        self.assertEqual(group["pending"], 1)
        self.assertEqual(group["first_close_verified"], 0)
        self.assertEqual(group["recovered_after_unverified"], 1)
        self.assertEqual(group["verified_duration_samples"], 1)
        self.assertGreaterEqual(group["mean_verified_wall_seconds"], 0)
        self.assertEqual(group["configuration_changed"], 0)
        self.assertEqual(group["recall_verified"], 2)
        self.assertEqual(group["local_verified"], 1)
        self.assertEqual(group["first_failure_categories"], {"reflection": 1, "decision": 1})
        self.assertEqual(group["final_failure_categories"], {})
        folder = life.evaluation_folder(self.root, self.repo)
        self.assertEqual(len(list(folder.glob("*.json"))), 2)
        for p in folder.glob("*.json"):
            text = p.read_text(encoding="utf-8")
            self.assertNotIn("reviewed project decisions", text)
            self.assertNotIn("prior result", text)
            self.assertNotIn("routine check", text)
            self.assertNotIn(str(self.repo), text)

    def test_check_launch_and_timeout_categories(self):
        for failure in ("fixture: exit 1", "fixture: exit -1", "fixture: TimeoutExpired", "fixture: OSError"):
            with self.subTest(failure=failure):
                self.assertEqual(life.evaluation_failure_categories([failure]), ["checks"])

    def test_disappearing_sample_does_not_hide_valid_evidence(self):
        token = self.start()
        life.reflect(self.root, token, none="fixture", vault=self.vault, cwd=self.repo,
                     decision_review="unchanged")
        self.assertEqual(self.event("Stop"), {})
        folder = life.evaluation_folder(self.root, self.repo)
        gone = folder / ("f"*64+".json")
        gone.write_text("{}", encoding="utf-8")
        original_stat = Path.stat
        def stat(path, *args, **kwargs):
            if path == gone:
                raise FileNotFoundError("fixture disappeared")
            return original_stat(path, *args, **kwargs)
        with patch.object(Path, "stat", stat):
            records = life.diagnostic_report(self.root, self.repo)["records"]
            self.assertEqual(len(records), 1)
            active = life.policy(self.root, self.repo)
            self.assertIsInstance(life.improvement_signals(self.root, self.repo, active)["signals"], list)
            self.assertEqual(len(list(life.project_samples(self.root))), 1)

    def test_interruption_without_turn_leaves_no_record_or_lock(self):
        life.enable(self.root, self.repo)
        before = set(self.p.parent.iterdir())
        with redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(self.event("Stop", cancelled=True), {})
        self.assertEqual(errors.getvalue(), "")
        self.assertEqual(set(self.p.parent.iterdir()), before)

    def test_evaluation_interrupted_and_unknown_observations(self):
        self.start()
        self.event("Stop", cancelled=True)
        group = life.evaluation_report(self.root, self.repo)["groups"][0]
        self.assertEqual(group["interrupted"], 1)
        self.assertEqual(group["verified"], 0)
        self.assertEqual(group["observed_samples"], 0)
        self.assertEqual(group["observed_calls"], 0)
        self.assertIsNone(group["observed_token_totals"])
        self.assertIsNone(group["mean_verified_wall_seconds"])
        folder = life.evaluation_folder(self.root, self.repo)
        (folder / "invalid.json").write_text('{"schema":1}', encoding="utf-8")
        report = life.evaluation_report(self.root, self.repo)
        self.assertEqual(report["unreadable_samples"], 1)
        self.assertEqual(report["groups"][0]["samples"], 1)
        self.assertEqual(life.evaluation_all(self.root)["projects"][0]["groups"][0]["interrupted"], 1)

    def test_evaluation_records_document_integrity_failure(self):
        self.start()
        (self.root / "engineering" / NAMES[0]).write_text("# changed", encoding="utf-8")
        self.assertEqual(self.event("Stop")["decision"], "block")
        group = life.evaluation_report(self.root, self.repo)["groups"][0]
        self.assertEqual(group["unverified"], 1)
        self.assertEqual(group["verified"], 0)

    def test_process_review_history_retains_rejected_and_successful_reasons(self):
        token=self.start()
        life.reflect(self.root,token,none="fixture",vault=self.vault,cwd=self.repo,
                     decision_review="reviewed",experience="fixture")
        first={name:{"status":"insufficient","evidence":"unknown"} for name in life.assurance.PROCESS_DIMENSIONS}
        first["tool_use"]={"status":"deficient","evidence":"first diagnostic reason"}
        with patch.object(life.assurance,"review",side_effect=life.assurance.ReviewRejected(
                          "Independent reviewer did not pass",first,"fail","1"*64,"2"*64)):
            self.assertEqual(self.event("Stop")["decision"],"block")
        second={**first,"tool_use":{"status":"adequate","evidence":"later correction"}}
        with patch.object(life.assurance,"review",return_value={"evidence":{"learning":"fixture"},
                         "process_quality":second,"request_sha256":"3"*64,"response_sha256":"4"*64}):
            self.assertEqual(self.event("Stop"),{})
        turn=life.load(self.p)["nonce"]
        record=life.diagnostic_report(self.root,self.repo,turn)["records"][0]
        self.assertEqual([p["verdict"] for p in record["process_reviews"]],["fail","pass"])
        self.assertEqual(record["process_reviews"][0]["quality"]["tool_use"]["evidence"],"first diagnostic reason")
        self.assertEqual(record["process_reviews"][1]["quality"]["tool_use"]["evidence"],"later correction")
        self.assertEqual(record["process_reviews"][0]["request_sha256"],"1"*64)
        path=self.root/"engineering-state"/"diagnostics"/turn/"record.json"
        record["process_reviews"][0]["quality"]["tool_use"]["evidence"]="changed"
        life.save(path,record)
        self.assertEqual(life.diagnostic_report(self.root,self.repo,turn)["unavailable"],1)

    def test_native_error_with_missing_hook_post_reaches_learning_review(self):
        # Run the real native reader on a disposable, session-bound fixture.
        token = self.start()
        tool = {"tool_name":"Bash","tool_use_id":"missing-native-post",
                "tool_input":{"command":"PRIVATE_NATIVE_COMMAND"}}
        self.assertEqual(self.event("PreToolUse",**tool),{})
        home = self.root.parent/"native-fixture"
        log = home/".claude"/"projects"/"fixture"/"session.jsonl"
        log.parent.mkdir(parents=True)
        messages = [
            {"type":"assistant","sessionId":"session","cwd":str(self.repo),
             "message":{"content":[{"type":"tool_use","id":"missing-native-post",
                                   "name":"Bash","input":tool["tool_input"]}]}},
            {"type":"user","sessionId":"session","cwd":str(self.repo),
             "message":{"content":[{"type":"tool_result","tool_use_id":"missing-native-post",
                                   "is_error":True,"content":"PermissionError: PRIVATE_NATIVE_ERROR"}]}}
        ]
        log.write_text("".join(json.dumps(row)+"\n" for row in messages),encoding="utf-8")
        life.reflect(self.root,token,none="fixture no reusable lesson",vault=self.vault,cwd=self.repo,
                     decision_review="no change")
        native_reader = life.observations.native_failure_evidence
        def read_fixture(root,state,harness,payload):
            return native_reader(root,state,harness,payload,home=home)
        with patch.object(life.observations,"native_failure_evidence",side_effect=read_fixture), \
             patch.object(life.assurance,"review",return_value={"evidence":{"learning":"fixture matched native error"}}) as review:
            self.assertEqual(self.event("Stop",transcript_path=str(log)),{})
            review.assert_called_once()
            req = review.call_args.args[2]
        self.assertEqual(req["required"],["learning"])
        observed = req["observations"]
        self.assertEqual(observed["coverage"],"incomplete")
        self.assertEqual(observed["observed_failures"],0)
        self.assertEqual(observed["pending"],1)
        row = observed["native_failure_evidence"]["records"][0]
        self.assertEqual(row["status"],"native_error")
        self.assertEqual(row["diagnostic"]["error_types"],["PermissionError"])
        self.assertNotIn("PRIVATE_NATIVE",json.dumps(req))
        value = life.load(self.p)
        record = life.diagnostic_report(self.root,self.repo,value["nonce"])["records"][0]
        self.assertEqual(record["native_failure_evidence"]["records"][0],row)


if __name__ == "__main__":
    unittest.main()
