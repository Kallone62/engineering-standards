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
            self.assertEqual(result.get("decision"),"block")
            self.assertIn("AssertionError",result.get("reason", ""))
            self.assertNotIn("PRIVATE_SENTINEL",result.get("reason", ""))
            state = life.load(self.p)
            self.assertIn("nonce", state)
            blocker, = state["failed_checks"]
            self.assertEqual(blocker["check_id"], state["check_diagnostics"][-1]["check_id"])
            self.assertRegex(blocker["output_sha256"], r"^[0-9a-f]{64}$")
            self.assertIn("repeat_sha256", blocker)
            self.assertIn("fixture: exit 1", blocker["message"])
            self.assertIn("AssertionError", blocker["message"])
            self.assertNotIn("PRIVATE_SENTINEL", blocker["message"])
            kept = state["check_diagnostics"][-1]["output_file"]  # The reviewer is given these rows as they are.
            self.assertIn("PRIVATE_SENTINEL", (self.repo / kept).read_text(encoding="utf-8"))
            for told in (result["reason"], blocker["message"], state["failures"][0]):
                self.assertIn(kept, told)
            turns.append(state["nonce"])
        report=life.diagnostic_report(self.root,self.repo,turns[0])
        self.assertEqual(report.get("unavailable"),0)
        records = report.get("records")
        self.assertTrue(records, "Expected a record for the failed check")
        checks = records[0].get("checks")
        self.assertTrue(checks, "Expected failed check diagnostics")
        self.assertEqual(checks[0].get("status"),"failed")
        self.assertNotIn("PRIVATE_SENTINEL",json.dumps(report))
        active=life.policy(self.root,self.repo)
        signals=life.improvement_signals(self.root,self.repo,active).get("signals", [])
        specific=[s for s in signals if s.get("category")=="diagnostic_pattern"]
        self.assertEqual(len(specific),1)
        self.assertEqual(set(specific[0].get("sample_ids", [])),set(turns))
        # A turn id from this project is not visible through another project.
        other=self.repo.parent/"other"
        other.mkdir()
        self.assertEqual(life.diagnostic_report(self.root,other,turns[0]).get("records"),[])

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
            review.assert_called()
            self.assertGreaterEqual(len(review.call_args.args), 3)
            self.assertTrue(review.call_args.args[2].get("process_evaluation"))
        groups = life.evaluation_report(self.root,self.repo).get("groups")
        self.assertTrue(groups, "Expected an evaluation group")
        group = groups[0]
        self.assertEqual(group.get("process_review_samples"),1)
        quality_counts = group.get("process_quality", {})
        self.assertEqual(quality_counts.get("tool_use", {}).get("deficient"),1)
        self.assertEqual(quality_counts.get("harness_reliability", {}).get("insufficient"),1)
        self.assertEqual(group.get("verified_duration_samples"),1)
        self.assertEqual(group.get("process_review_verdicts", {}).get("pass"),1)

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
            self.assertEqual(self.event("Stop").get("decision"),"block")
        state=life.load(self.p)
        rejected = state.get("rejected_review", {})
        self.assertEqual(rejected.get("blocking_reason"),"learning evidence missing")
        self.assertEqual(rejected.get("findings"),"Tests passed")
        self.assertNotIn("independent_evidence",state)
        self.assertIn("verified_version", state)
        self.assertIsNone(state["verified_version"])
        self.assertIn("nonce", state)
        records = life.diagnostic_report(self.root,self.repo,state["nonce"]).get("records")
        self.assertTrue(records, "Expected a diagnostic record for the rejected review")
        self.assertEqual(records[0].get("rejected_review"),rejected)
        groups = life.evaluation_report(self.root,self.repo).get("groups")
        self.assertTrue(groups, "Expected an evaluation group")
        group = groups[0]
        self.assertEqual(group.get("unverified"),1)
        self.assertEqual(group.get("accepted_learning"),0)
        self.assertEqual(group.get("process_review_verdicts", {}).get("fail"),1)
        quality_counts = group.get("process_quality", {})
        self.assertEqual(quality_counts.get("verification_quality", {}).get("deficient"),1)

    def test_evaluation_retains_turns_and_first_close(self):
        token = self.start()
        self.assertEqual(self.event("Stop").get("decision"), "block")
        life.reflect(self.root, token, none="routine check", vault=self.vault,
                     cwd=self.repo, decision_review="reviewed project decisions")
        self.assertEqual(self.event("Stop"), {})
        self.start()
        report = life.evaluation_report(self.root, self.repo)
        groups = report.get("groups", [])
        self.assertEqual(len(groups), 1)
        group = groups[0]
        self.assertEqual(group.get("samples"), 2)
        self.assertEqual(group.get("verified"), 1)
        self.assertEqual(group.get("pending"), 1)
        self.assertEqual(group.get("first_close_verified"), 0)
        self.assertEqual(group.get("recovered_after_unverified"), 1)
        self.assertEqual(group.get("verified_duration_samples"), 1)
        self.assertIn("mean_verified_wall_seconds", group)
        self.assertGreaterEqual(group["mean_verified_wall_seconds"], 0)
        self.assertEqual(group.get("configuration_changed"), 0)
        self.assertEqual(group.get("recall_verified"), 2)
        self.assertEqual(group.get("local_verified"), 1)
        self.assertEqual(group.get("first_failure_categories"), {"reflection": 1, "decision": 1})
        self.assertEqual(group.get("final_failure_categories"), {})
        folder = life.evaluation_folder(self.root, self.repo)
        self.assertEqual(len(list(folder.glob("*.json"))), 2)
        for p in folder.glob("*.json"):
            text = p.read_text(encoding="utf-8")
            self.assertNotIn("reviewed project decisions", text)
            self.assertNotIn("prior result", text)
            self.assertNotIn("routine check", text)
            self.assertNotIn(str(self.repo), text)

    def test_checks_that_look_through_the_project_do_not_keep_each_other_red(self):
        code = ("import pathlib, sys; word = 'FORB' + 'IDDEN'; bad = [p for p in pathlib.Path('.').rglob('*') if p.is_file() "
                "and '.git' not in p.parts and word in p.read_text(errors='replace')]; print(word, bad); sys.exit(bool(bad))")
        cfg = self.repo / "engineering" / "checks.json"
        cfg.parent.mkdir()
        cfg.write_text(json.dumps({"checks": [{"name": name, "argv": [sys.executable, "-c", code]} for name in ("one", "two")]}), encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-m", "check fixture")
        life.enable(self.root, self.repo, approve=True)
        token = self.start()
        outputs = self.repo / life.SUBMISSIONS

        def stop(text):
            (self.repo / "a.txt").write_text(text, encoding="utf-8")
            life.reflect(self.root, token, none="fixture", vault=self.vault, cwd=self.repo, decision_review="reviewed", experience="fixture")
            self.event("Stop")
            return [row["status"] for row in life.load(self.p)["check_diagnostics"][-2:]], len(list(outputs.glob("kontrol-*.txt")))
        self.assertEqual(stop("FORBIDDEN"), (["failed", "failed"], 2))  # The second one leaves the output of the first.
        (outputs / "kontrol-0123456789abcdef.txt").write_text("FORBIDDEN", encoding="utf-8")  # Of a check that has another name now.
        (self.repo / "a.txt").write_text("FORBIDDEN too", encoding="utf-8")
        self.event("Stop")  # Without a new reflection no check runs, and what they said stays.
        self.assertEqual(len(list(outputs.glob("kontrol-*.txt"))), 3)
        self.assertEqual(stop("clean"), (["passed", "passed"], 0))

    def test_check_launch_and_timeout_categories(self):
        for failure in ("fixture: exit 1", "fixture: exit -1", "fixture: TimeoutExpired", "fixture: OSError",
                        "fixture: exit 1 [tam çıktı: .engineering-submissions/kontrol-0123456789abcdef.txt]"):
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
            records = life.diagnostic_report(self.root, self.repo).get("records", [])
            self.assertEqual(len(records), 1)
            active = life.policy(self.root, self.repo)
            self.assertIsInstance(life.improvement_signals(self.root, self.repo, active).get("signals"), list)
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
        groups = life.evaluation_report(self.root, self.repo).get("groups")
        self.assertTrue(groups, "Expected an evaluation group for the interruption")
        group = groups[0]
        self.assertEqual(group.get("interrupted"), 1)
        self.assertEqual(group.get("verified"), 0)
        self.assertEqual(group.get("observed_samples"), 0)
        self.assertEqual(group.get("observed_calls"), 0)
        self.assertIn("observed_token_totals", group)
        self.assertIsNone(group["observed_token_totals"])
        self.assertIn("mean_verified_wall_seconds", group)
        self.assertIsNone(group["mean_verified_wall_seconds"])
        folder = life.evaluation_folder(self.root, self.repo)
        (folder / "invalid.json").write_text('{"schema":1}', encoding="utf-8")
        report = life.evaluation_report(self.root, self.repo)
        self.assertEqual(report.get("unreadable_samples"), 1)
        groups = report.get("groups")
        self.assertTrue(groups, "Expected an evaluation group despite the unreadable sample")
        self.assertEqual(groups[0].get("samples"), 1)
        projects = life.evaluation_all(self.root).get("projects")
        self.assertTrue(projects, "Expected a project in the evaluation summary")
        groups = projects[0].get("groups")
        self.assertTrue(groups, "Expected a project evaluation group")
        self.assertEqual(groups[0].get("interrupted"), 1)

    def test_evaluation_records_document_integrity_failure(self):
        self.start()
        (self.root / "engineering" / NAMES[0]).write_text("# changed", encoding="utf-8")
        self.assertEqual(self.event("Stop").get("decision"), "block")
        groups = life.evaluation_report(self.root, self.repo).get("groups")
        self.assertTrue(groups, "Expected an evaluation group")
        group = groups[0]
        self.assertEqual(group.get("unverified"), 1)
        self.assertEqual(group.get("verified"), 0)

    def test_process_review_history_retains_rejected_and_successful_reasons(self):
        token=self.start()
        life.reflect(self.root,token,none="fixture",vault=self.vault,cwd=self.repo,
                     decision_review="reviewed",experience="fixture")
        first={name:{"status":"insufficient","evidence":"unknown"} for name in life.assurance.PROCESS_DIMENSIONS}
        first["tool_use"]={"status":"deficient","evidence":"first diagnostic reason"}
        with patch.object(life.assurance,"review",side_effect=life.assurance.ReviewRejected(
                          "Independent reviewer did not pass",first,"fail","1"*64,"2"*64)):
            self.assertEqual(self.event("Stop").get("decision"),"block")
        second={**first,"tool_use":{"status":"adequate","evidence":"later correction"}}
        with patch.object(life.assurance,"review",return_value={"evidence":{"learning":"fixture"},
                         "process_quality":second,"request_sha256":"3"*64,"response_sha256":"4"*64}):
            self.assertEqual(self.event("Stop"),{})
        state = life.load(self.p)
        self.assertIn("nonce", state)
        turn = state["nonce"]
        records = life.diagnostic_report(self.root,self.repo,turn).get("records")
        self.assertTrue(records, "Expected a diagnostic record for the review history")
        record = records[0]
        reviews = record.get("process_reviews", [])
        self.assertEqual([p.get("verdict") for p in reviews],["fail","pass"])
        first_tool = reviews[0].get("quality", {}).get("tool_use", {})
        self.assertEqual(first_tool.get("evidence"),"first diagnostic reason")
        self.assertEqual(reviews[1].get("quality", {}).get("tool_use", {}).get("evidence"),"later correction")
        self.assertEqual(reviews[0].get("request_sha256"),"1"*64)
        path=self.root/"engineering-state"/"diagnostics"/turn/"record.json"
        first_tool["evidence"]="changed"
        life.save(path,record)
        self.assertEqual(life.diagnostic_report(self.root,self.repo,turn).get("unavailable"),1)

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
            self.assertGreaterEqual(len(review.call_args.args), 3)
            req = review.call_args.args[2]
        self.assertEqual(req.get("required"),["learning"])
        observed = req.get("observations", {})
        self.assertEqual(observed.get("coverage"),"incomplete")
        self.assertEqual(observed.get("observed_failures"),0)
        self.assertEqual(observed.get("pending"),1)
        native_records = observed.get("native_failure_evidence", {}).get("records")
        self.assertTrue(native_records, "Expected native failure evidence for the missing hook post")
        row = native_records[0]
        self.assertEqual(row.get("status"),"native_error")
        self.assertEqual(row.get("diagnostic", {}).get("error_types"),["PermissionError"])
        self.assertNotIn("PRIVATE_NATIVE",json.dumps(req))
        value = life.load(self.p)
        self.assertIn("nonce", value)
        records = life.diagnostic_report(self.root,self.repo,value["nonce"]).get("records")
        self.assertTrue(records, "Expected a diagnostic record for the native failure")
        native_records = records[0].get("native_failure_evidence", {}).get("records")
        self.assertTrue(native_records, "Expected the diagnostic record to retain native failure evidence")
        self.assertEqual(native_records[0],row)


if __name__ == "__main__":
    unittest.main()
