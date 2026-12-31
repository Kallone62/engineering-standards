import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import lifecycle as life
from install import run, NAMES
from hook_runtime import configured_checks
from . import fixture


class GatesTests(fixture.LifecycleFixture):
    def test_registered_stop_scope_cannot_fall_back_to_static_gate(self):
        from hook_runtime import dispatch
        self.start()
        payload=dict(self.payload)
        payload.pop("session_id")
        result=dispatch("claude","Stop",payload,self.root,global_lifecycle=True)
        self.assertEqual(result.get("decision"),"block")
        with patch.object(life,"project",side_effect=OSError("fixture scope failure")):
            result=dispatch("claude","Stop",self.payload,self.root,global_lifecycle=True)
        self.assertEqual(result.get("decision"),"block")

    def test_changed_project_requires_approved_checks(self):
        token = self.start()
        self.file.write_text("changed without checks")
        life.reflect(self.root, token, none="no new lesson", vault=self.vault,
                     cwd=self.repo, decision_review="reviewed", experience="changed fixture")
        result = self.event("Stop")
        self.assertEqual(result.get("decision"), "block", result)
        self.assertIn("Project changed but no approved technical checks", result.get("reason", ""))
        state = life.load(self.p)
        self.assertEqual(state.get("status"), "unverified")
        self.assertIn("verified_version", state)
        self.assertIsNone(state["verified_version"])

    def test_stale_reflection_rejected_even_with_valid_checks_and_review(self):
        record = self.repo / "decisions.md"
        record.write_text("unchanged decision")
        cfg = self.repo / "engineering" / "checks.json"
        cfg.parent.mkdir()
        cfg.write_text(json.dumps({"checks": [{"name": "fixture", "argv": [sys.executable, "-c", "pass"]}],
                                   "assurance": {"decision_records": ["decisions.md"]}}))
        life.enable(self.root, self.repo, approve=True)
        token = self.start()
        self.file.write_text("v2")
        life.reflect(self.root, token, none="no new lesson", vault=self.vault, cwd=self.repo,
                     decision_review="unchanged", experience="fixture change")
        with patch.object(life.assurance, "review", return_value={"evidence": {"independent": "fixture", "learning": "fixture"}}) as review:
            self.assertEqual(self.event("Stop"), {})
            self.file.write_text("v3")
            review.reset_mock()
            result = self.event("Stop")
            self.assertEqual(result.get("decision"), "block", result)
            self.assertIn("older version", result.get("reason", ""))
            review.assert_not_called()
        state = life.load(self.p)
        self.assertIn("verified_version", state)
        self.assertIsNone(state["verified_version"])

    def test_verified_learning_requires_independent_evidence(self):
        token = self.start()
        source = "knowledge/concepts/lesson.md"
        self.note.write_text("Status: verified\nOrigin: user\nEvidence: claim\nScope: fixture\nLimits: unknown\n")
        with patch.object(life, "memory", return_value={"source": source}):
            life.reflect(self.root, token, sources=[source], vault=self.vault, cwd=self.repo,
                         decision_review="no change", experience="user fixture claim")
        self.assertIn("Independent reviewer is not configured", self.event("Stop").get("reason", ""))

    def test_a_tool_error_stays_in_the_turn_until_the_reviewer_is_asked_again(self):
        token = self.start()
        def reflect():
            life.reflect(self.root, token, none="fixture", vault=self.vault, cwd=self.repo,
                         decision_review="reviewed", experience="fixture")
        reflect()
        error = life.assurance.ToolFailed("Independent Codex session failed: input_too_large")
        with patch.object(life.assurance, "review", side_effect=error):
            self.assertIn("input_too_large", self.event("Stop").get("reason", ""))
        kept = {"message": str(error), "same": error.same}
        self.assertEqual(life.load(self.p).get("tool_error"), kept)
        self.assertFalse(life.load(self.p)["reviewer_answered"])
        self.file.write_text("v2")  # The next close fails before the reviewer is asked.
        self.assertIn("older version", self.event("Stop").get("reason", ""))
        self.assertEqual(life.load(self.p).get("tool_error"), kept)
        self.file.write_text("v1")
        reflect()
        with patch.object(life.assurance, "review", side_effect=life.assurance.ReviewRejected("Independent reviewer did not pass")):
            self.event("Stop")
        self.assertNotIn("tool_error", life.load(self.p))
        with patch.object(life.assurance, "review", side_effect=error):
            self.event("Stop")
        self.assertTrue(life.load(self.p)["reviewer_answered"])  # Before this error, in the same turn.

    def test_decision_and_independent_review_bound_to_version(self):
        record = self.repo / "decisions.md"
        record.write_text("Decision: initial")
        cfg = self.repo / "engineering" / "checks.json"
        cfg.parent.mkdir()
        reviewer = self.root / "reviewer.py"
        reviewer.write_text(
            "import sys,json,hashlib,pathlib\n"
            "raw=sys.stdin.buffer.read(); req=json.loads(raw)\n"
            "assert {'project','required','decisions'} <= req.keys()\n"
            "project=pathlib.Path(req['project'])\n"
            "assert (project/'app.txt').read_text() == 'v2'\n"
            "assert (project/'decisions.md').read_text() == 'Decision: updated'\n"
            "assert set(req['required']) == {'independent','handoff','learning'}\n"
            "assert hashlib.sha256((project/'decisions.md').read_bytes()).hexdigest() == req['decisions'].get('decisions.md')\n"
            "print(json.dumps({'request_sha256':hashlib.sha256(raw).hexdigest(),'verdict':'pass',"
            "'evidence':{'independent':'external fixture oracle','handoff':'external fixture decision check','learning':'external fixture learning check'}}))\n",
            encoding="utf-8")
        cfg.write_text(json.dumps({"checks": [{"name": "fixture", "argv": [sys.executable, "-c", "pass"]}],
                                   "assurance": {"decision_records": ["decisions.md"], "reviewer": {
                                       "path": str(reviewer), "sha256": life.sha(reviewer.read_bytes())}}}))
        life.enable(self.root, self.repo, approve=True)
        token = self.start()
        self.file.write_text("v2")
        record.write_text("Decision: updated")
        life.reflect(self.root, token, none="no new learning", vault=self.vault, cwd=self.repo,
                     decision_review="updated decision record", experience="fixture outcome v2")
        self.assertEqual(self.event("Stop"), {})
        evidence = life.load(self.p).get("independent_evidence", {})
        self.assertIn("handoff", evidence.get("evidence", {}))
        reviewer.write_text("print('tampered')")
        self.assertEqual(self.event("Stop").get("decision"), "block")
        state = life.load(self.p)
        self.assertIn("verified_version", state)
        self.assertIsNone(state["verified_version"])


    def test_acceptance_contract_visible_and_enforced_through_lifecycle(self):
        record = self.repo / "decisions.md"
        record.write_text("Explicit requirements", encoding="utf-8")
        cfg = self.repo / "engineering" / "checks.json"
        cfg.parent.mkdir()
        reviewer = self.root / "reviewer.py"
        reviewer.write_text(
            "import sys,json,hashlib,pathlib\n"
            "raw=sys.stdin.buffer.read(); req=json.loads(raw)\n"
            "assert req.get('acceptance_criteria')=={'deliverable':'app.txt must contain v2'}\n"
            "assert {'project','mechanical_evidence','version','nonce','required'} <= req.keys()\n"
            "project=pathlib.Path(req['project']); mech=req['mechanical_evidence']\n"
            "assert mech.get('source')=='local_stop_hook' and mech.get('scope')=='current_turn'\n"
            "assert mech.get('project_enabled') and mech.get('assurance_settings_validated')\n"
            "assert mech.get('approved_config_sha256')==mech.get('observed_config_sha256')==hashlib.sha256((project/'engineering/checks.json').read_text(encoding='utf-8').encode()).hexdigest()\n"
            "assert mech.get('version')==req['version']==mech.get('reflection_version')\n"
            "assert mech.get('turn_id')==req['nonce'] and mech.get('decision_snapshot_matches')\n"
            "checks=mech.get('executed_checks', [])\n"
            "assert mech.get('configured_check_count')==len(checks)==1\n"
            "assert checks[0].get('returncode')==0 and checks[0].get('version')==req['version']\n"
            "passed=(project/'app.txt').read_text()=='v2'\n"
            "print(json.dumps({'request_sha256':hashlib.sha256(raw).hexdigest(),'verdict':'pass',"
            "'evidence':{name:'fixture inspection' for name in req['required']},"
            "'acceptance_results':{'deliverable':{'status':'pass' if passed else 'fail',"
            "'evidence':'actual app.txt content checked'}}}))\n",
            encoding="utf-8")
        cfg.write_text(json.dumps({"checks":[{"name":"smoke","argv":[sys.executable,"-c","pass"]}],
            "assurance":{"decision_records":["decisions.md"],
                         "reviewer":{"path":str(reviewer),"sha256":life.sha(reviewer.read_bytes())},
                         "acceptance_criteria":{"deliverable":"app.txt must contain v2"}}}),encoding="utf-8")
        self.git("add",".")
        self.git("commit","-m","acceptance fixture")
        life.enable(self.root,self.repo,approve=True)
        with patch.object(life,"memory",return_value={"records":[]}):
            out = self.event("UserPromptSubmit")
        self.assertIn("app.txt must contain v2",json.dumps(out))
        state = life.load(self.p)
        self.assertIn("nonce", state)
        token = self.p.stem.removeprefix("turn-") + "." + state["nonce"]
        restored = life.resume_context(self.root,"claude",self.payload)
        self.assertIn("app.txt must contain v2",restored)
        self.assertIn(token,restored)
        self.file.write_text("incorrect",encoding="utf-8")
        life.reflect(self.root,token,none="fixture",vault=self.vault,cwd=self.repo,
                     decision_review="criteria checked",
                     experience="First attempt wrote incorrect content to app.txt; smoke check passes but deliverable criterion must fail.")
        stop = self.event("Stop")
        self.assertEqual(stop.get("decision"),"block")
        self.assertIn("Acceptance criteria not verified: deliverable",stop.get("reason", ""))
        state = life.load(self.p)
        self.assertIn("verified_version", state)
        self.assertIsNone(state["verified_version"])
        self.file.write_text("v2",encoding="utf-8")
        life.reflect(self.root,token,none="fixture corrected",vault=self.vault,cwd=self.repo,
                     decision_review="criteria checked again",
                     experience="Previous attempt failed deliverable criterion; corrected app.txt to v2 and reran review.")
        self.assertEqual(self.event("Stop"),{})
        verified = life.load(self.p)
        self.assertIsNotNone(verified.get("verified_version"))
        acceptance = verified.get("independent_evidence", {}).get("acceptance_results", {})
        self.assertEqual(acceptance.get("deliverable", {}).get("status"),"pass")
        evidence = verified.get("mechanical_evidence", {})
        executed = evidence.get("executed_checks")
        self.assertTrue(executed, "Expected an executed check")
        self.assertEqual(executed[0].get("attempt"),2)
        self.assertEqual(len(verified.get("check_diagnostics", [])),2)
        self.assertIn("nonce", verified)
        records = life.diagnostic_report(self.root,self.repo,verified["nonce"]).get("records")
        self.assertTrue(records, "Expected a diagnostic record for the verified turn")
        self.assertEqual(records[0].get("mechanical_evidence"),evidence)
        # No stale or revoked project approval can inherit the last review.
        def revoke_during_review(*args):
            life.policy_path(self.root,self.repo).unlink()
            return {"evidence":{"independent":"fixture","learning":"fixture"}}
        with patch.object(life.assurance,"review",side_effect=revoke_during_review):
            stop = self.event("Stop")
        self.assertEqual(stop.get("decision"),"block")
        self.assertIn("Project approval changed during independent review",stop.get("reason", ""))
        state = life.load(self.p)
        self.assertIn("verified_version", state)
        self.assertIsNone(state["verified_version"])

    def test_exact_check_request_stays_within_scope(self):
        cfg = self.repo / "engineering" / "checks.json"
        cfg.parent.mkdir()
        reviewer = self.root / "reviewer.py"
        reviewer.write_text(
            "import json,sys,hashlib\n"
            "raw=sys.stdin.buffer.read(); r=json.loads(raw)\n"
            "assert {'mechanical_evidence','task_scope'} <= r.keys()\n"
            "m=r['mechanical_evidence']; s=r['task_scope']\n"
            "checks=m.get('executed_checks')\n"
            "assert checks and 'check_id' in checks[0] and 'check_id' in s\n"
            "assert s.get('kind')=='approved_check_only' and s['check_id']==checks[0]['check_id']\n"
            "assert 'approved_config_sha256' in s and 'approved_config_sha256' in m\n"
            "assert s['approved_config_sha256']==m['approved_config_sha256']\n"
            "assert {'before_version','version'} <= m.keys()\n"
            "assert m['before_version']==m['version'] and r.get('required')==['learning']\n"
            "standards=r.get('engineering_standards', {})\n"
            "assert len(standards)==3\n"
            "assert all('text' in d and hashlib.sha256(d['text'].encode()).hexdigest()==d.get('sha256') for d in standards.values())\n"
            "print(json.dumps({'request_sha256':hashlib.sha256(raw).hexdigest(),'verdict':'pass',"
            "'evidence':{'learning':'checked current command and no changes'},"
            "'findings':'Existing unrelated defect; report only'}))\n", encoding="utf-8")
        check = {"name":"unit tests","argv":["python","-m","unittest","discover","-v"]}
        cfg.write_text(json.dumps({"checks":[check],"assurance":{"reviewer":{
            "path":str(reviewer),"sha256":life.sha(reviewer.read_bytes())}}}), encoding="utf-8")
        (self.repo/".gitignore").write_text("__pycache__/\n",encoding="utf-8")
        (self.repo/"test_scope.py").write_text(
            "import unittest\nclass Smoke(unittest.TestCase):\n def test_run(self): self.assertEqual(1,1)\n",
            encoding="utf-8")
        life.enable(self.root,self.repo,approve=True)
        self.payload["prompt"]="python -m unittest discover -v"
        token=self.start()
        state=life.load(self.p)
        scope = state.get("task_scope", {})
        self.assertEqual(scope.get("kind"),"approved_check_only")
        self.assertIn("approved_config_sha256", scope)
        self.assertIsNone(life.approved_check_only(self.payload["prompt"]+"; git add .",[check],scope["approved_config_sha256"]))
        self.assertIn("Bu tur yalnızca",life.resume_context(self.root,"claude",self.payload))
        life.reflect(self.root,token,none="no new learning",vault=self.vault,cwd=self.repo,
                     decision_review="unchanged",experience="Ran requested unit test.")
        self.assertEqual(self.event("Stop"),{})
        verified=life.load(self.p)
        self.assertEqual(verified.get("status"),"verified")
        self.assertEqual(verified.get("independent_evidence", {}).get("findings"),"Existing unrelated defect; report only")
        # A new edit is outside the exact command's authority, even if tests pass.
        self.file.write_text("unrequested change",encoding="utf-8")
        life.reflect(self.root,token,none="no lesson",vault=self.vault,cwd=self.repo,
                     decision_review="changed",experience="Unrequested edit.")
        with patch.object(life.assurance,"review") as review:
            result=self.event("Stop")
            review.assert_not_called()
        self.assertEqual(result.get("decision"),"block")
        self.assertIn("Check-only task changed the project",result.get("reason", ""))
        self.assertIn("Bu tur yalnız onaylı kontrolün",result.get("reason", ""))
        state = life.load(self.p)
        self.assertIn("verified_version", state)
        self.assertIsNone(state["verified_version"])
        self.assertEqual(self.file.read_text(encoding="utf-8"),"unrequested change")

    def test_check_only_reports_nonzero_exit_without_running_other_checks(self):
        cfg = self.repo / "engineering" / "checks.json"
        cfg.parent.mkdir()
        requested = {"name": "requested", "argv": ["python", "-B", "-m", "unittest", "discover", "-v"]}
        unrelated = {"name": "unrelated", "argv": [sys.executable, "-c", "raise SystemExit(9)"]}
        cfg.write_text(json.dumps({"checks": [unrelated, requested]}), encoding="utf-8")
        (self.repo / "test_scope.py").write_text(
            "import unittest\nclass Broken(unittest.TestCase):\n def test_run(self): self.fail('fixture')\n",
            encoding="utf-8")
        life.enable(self.root, self.repo, approve=True)
        self.payload["prompt"] = " ".join(requested["argv"])
        token = self.start()
        life.reflect(self.root, token, none="existing failure", vault=self.vault, cwd=self.repo,
                     decision_review="unchanged", experience="Requested test returned exit 1.")
        with patch.object(life.assurance, "review", return_value={"evidence":{"learning":"fixture"}}) as review:
            result = self.event("Stop")
            self.assertEqual(result, {}, result)
            review.assert_called()
            self.assertGreaterEqual(len(review.call_args.args), 3)
            req = review.call_args.args[2]
        evidence = req.get("mechanical_evidence", {})
        self.assertEqual(evidence.get("configured_check_count"), 2)
        executed = evidence.get("executed_checks", [])
        self.assertEqual(len(executed), 1)
        row = executed[0]
        self.assertEqual((row.get("config_index"), row.get("status"), row.get("returncode")), (1, "failed", 1))
        scope = req.get("task_scope", {})
        self.assertIn("check_id", scope)
        self.assertIn("check_id", row)
        self.assertEqual(row["check_id"], scope["check_id"])
        self.assertEqual(len(req.get("check_diagnostics", [])), 1)
        self.assertEqual(life.load(self.p).get("status"), "verified")
        self.assertEqual(life.load(self.p).get("verified_version"), life.fingerprint(self.repo))
        run = subprocess.run
        for code in (-15, 0xC000013A):
            with self.subTest(interrupted_exit=code):
                token = self.start()
                life.reflect(self.root, token, none="fixture", vault=self.vault, cwd=self.repo,
                             decision_review="unchanged", experience="Requested process was interrupted.")

                def exit_interrupted(argv, *args, **kwargs):
                    if argv == requested["argv"]:
                        return subprocess.CompletedProcess(argv, code)
                    return run(argv, *args, **kwargs)

                with patch.object(subprocess, "run", side_effect=exit_interrupted), \
                     patch.object(life.assurance, "review", return_value={"evidence": {"learning": "fixture"}}):
                    blocked = self.event("Stop")
                self.assertEqual(blocked.get("decision"), "block",
                                 f"Interrupted check-only exit {code} must block Stop: {blocked!r}")
                state = life.load(self.p)
                self.assertEqual(state.get("status"), "unverified")
                self.assertIn("verified_version", state)
                self.assertIsNone(state["verified_version"])
                diagnostics = state.get("check_diagnostics")
                self.assertTrue(diagnostics, "Interrupted check must produce a diagnostic")
                self.assertEqual(diagnostics[-1].get("returncode"), code)
        # An ordinary task must still reject failed checks.
        self.payload["prompt"] = "ordinary task"
        token = self.start()
        life.reflect(self.root, token, none="fixture", vault=self.vault, cwd=self.repo,
                     decision_review="unchanged", experience="fixture")
        with patch.object(life.assurance, "review") as review:
            blocked = self.event("Stop")
            self.assertEqual(blocked.get("decision"), "block", blocked)
            review.assert_not_called()

    def test_late_close_cannot_revive_cancelled_or_superseded_turn(self):
        for action in ("cancel", "supersede"):
            with self.subTest(action=action):
                token = self.start()
                started = life.load(self.p)
                self.assertIn("nonce", started)
                nonce = started["nonce"]
                life.reflect(self.root, token, none="fixture", vault=self.vault, cwd=self.repo,
                             decision_review="unchanged", experience="fixture")
                def review(*args):
                    if action == "cancel":
                        self.event("Stop", cancelled=True)
                    else:
                        self.start()
                    return {"evidence":{"learning":"fixture"}}
                with patch.object(life.assurance, "review", side_effect=review):
                    self.assertEqual(self.event("Stop"), {})
                row = life.load(self.p)
                if action == "cancel":
                    self.assertEqual((row.get("nonce"), row.get("status")), (nonce, "interrupted"))
                    self.assertIn("verified_version", row)
                    self.assertIsNone(row["verified_version"])
                    self.assertNotIn("independent_evidence", row)
                    self.assertEqual(self.event("Stop"), {})
                    self.assertEqual(life.load(self.p).get("status"), "interrupted")
                else:
                    self.assertIn("nonce", row)
                    self.assertNotEqual(row["nonce"], nonce)
                    self.assertEqual(row.get("status"), "pending")
                    folder = life.evaluation_folder(self.root, self.repo)
                    self.assertEqual(life.load(folder / (row["nonce"] + ".json")).get("status"), "pending")
                sample = life.load(life.evaluation_folder(self.root, self.repo) / (nonce + ".json"))
                self.assertEqual(sample.get("status"), "interrupted")

    def test_native_log_failure_preserves_hook_observations(self):
        token = self.start()
        tool = dict(self.payload, tool_name="Bash", tool_use_id="fixture-call",
                    tool_input={"command":"fixture"})
        self.event("PreToolUse", **tool)
        self.event("PostToolUseFailure", **dict(tool, error="fixture"))
        life.reflect(self.root, token, none="fixture", vault=self.vault, cwd=self.repo,
                     decision_review="unchanged", experience="fixture")
        with patch.object(life.observations, "native_failure_evidence", side_effect=OSError("log unavailable")), \
             patch.object(life.assurance, "review", return_value={"evidence":{"learning":"fixture"}}) as review:
            self.assertEqual(self.event("Stop"), {})
        review.assert_called()
        self.assertGreaterEqual(len(review.call_args.args), 3)
        observed = review.call_args.args[2].get("observations", {})
        self.assertEqual((observed.get("calls"), observed.get("paired"), observed.get("observed_failures")), (1, 1, 1))
        self.assertIn("source_read_coverage", observed)
        self.assertTrue(observed.get("native_failure_evidence_unavailable"))
        self.assertEqual(life.load(self.p).get("observations"), observed)

    def test_pending_sync_does_not_claim_distributed_success(self):
        token = self.start()
        life.reflect(self.root, token, none="routine", vault=self.vault, cwd=self.repo,
                     decision_review="no change")
        with patch.object(life.assurance, "synchronize", return_value={"status": "pending", "reason": "offline"}):
            result = self.event("Stop")
            self.assertEqual(result.get("decision"), "block", result)
            self.assertIn("synchronization pending", result.get("reason", ""))
        value = life.load(self.p)
        self.assertIsNotNone(value.get("local_verified_version"))
        self.assertIn("verified_version", value)
        self.assertIsNone(value["verified_version"])

    def test_checks_that_change_project_invalidate_evidence_before_review(self):
        (self.repo / "decisions.md").write_text("fixture decision")
        cfg = self.repo / "engineering" / "checks.json"
        cfg.parent.mkdir()
        cfg.write_text(json.dumps({"checks": [{"name": "mutating test", "argv": [
            sys.executable, "-c", "from pathlib import Path; Path('app.txt').write_text('modified during test')"]}],
            "assurance": {"decision_records": ["decisions.md"]}}))
        life.enable(self.root, self.repo, approve=True)
        token = self.start()
        self.file.write_text("intended change")
        life.reflect(self.root, token, none="no lesson", vault=self.vault, cwd=self.repo,
                     decision_review="reviewed", experience="fixture change")
        with patch.object(life.assurance, "review", return_value={"evidence": {"independent": "fixture", "learning": "fixture"}}) as review:
            result = self.event("Stop")
            self.assertEqual(result.get("decision"), "block", result)
            self.assertIn("Project changed during checks; evidence is stale", result.get("reason", ""))
            review.assert_not_called()
        self.assertEqual(self.file.read_text(), "modified during test")
        state = life.load(self.p)
        self.assertIn("verified_version", state)
        self.assertIsNone(state["verified_version"])


if __name__ == "__main__":
    unittest.main()
