import tempfile
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import autonomy


class AutonomyTests(unittest.TestCase):
    def test_ci_requires_exact_sha_and_both_platforms(self):
        sha = "a"*40
        p={"github_repository":"owner/repo"}
        row={"id":1,"head_sha":sha,"head_branch":"validation","event":"push",
             "status":"completed","conclusion":"success"}
        jobs={"jobs":[{"name":name,"status":"completed","conclusion":"success"}
                      for name in autonomy.REQUIRED_JOBS]}
        with patch.object(autonomy,"gh_json",side_effect=[{"workflow_runs":[row]},jobs]):
            self.assertEqual(autonomy.check_ci(Path.cwd(),p,sha,"validation")["head_sha"],sha)
        with patch.object(autonomy,"gh_json",return_value={"workflow_runs":[{**row,"head_sha":"b"*40}]}):
            self.assertIsNone(autonomy.check_ci(Path.cwd(),p,sha,"validation"))
        with patch.object(autonomy,"gh_json",side_effect=[{"workflow_runs":[row]},{"jobs":jobs["jobs"][:1]}]):
            with self.assertRaises(ValueError):
                autonomy.check_ci(Path.cwd(),p,sha,"validation")
        with patch.object(autonomy,"gh_json",return_value={"workflow_runs":[{**row,"conclusion":"failure"}]}):
            with self.assertRaises(ValueError):
                autonomy.check_ci(Path.cwd(),p,sha,"validation")

    def test_budget_is_exclusive_and_finite(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            e={"policy":{"max_campaigns":2}}
            with patch.object(autonomy,"budget_folder",return_value=folder):
                autonomy.reserve(None,None,e,"one")
                autonomy.reserve(None,None,e,"two")
                with self.assertRaises(ValueError):
                    autonomy.reserve(None,None,e,"three")
            self.assertEqual({p.read_text() for p in folder.iterdir()},{"one","two"})

    def test_protected_scope_is_not_standing_authority(self):
        self.assertNotIn("engineering-standards/lifecycle.py",autonomy.AUTONOMOUS_PATHS)
        self.assertNotIn("engineering-standards/independent_eval.py",autonomy.AUTONOMOUS_PATHS)

    def test_campaign_lock_rejects_concurrent_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            with patch.object(autonomy.life,"campaign_area",return_value=folder):
                with autonomy.release_lock(None,None):
                    with self.assertRaises(ValueError):
                        with autonomy.release_lock(None,None):
                            self.fail("Concurrent execution was allowed")
                self.assertFalse((folder/"standing-run.lock").exists())


    def test_standing_harbor_selection_is_explicit_and_does_not_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"hold"
            pair={"development_suite":{"path":"dev","sha256":"a"*64},
                  "holdout_suite":{"path":"hold","sha256":"b"*64}}
            envelope={"policy":{"allowed_paths":["engineering-standards/observations.py"],
                                "proposer":{},"max_seconds":60,"harbor_suites":[pair]},
                      "oracle":{"kind":"python","path":"deterministic"},
                      "harbor_evaluator":{"kind":"python","path":"harbor"},"suites":pair}
            req={"origin":"research","objective":"fixture","hypothesis":"fixture",
                 "evidence":["fixture"],"signal":None}
            with patch.object(autonomy.improvement,"head",return_value="f"*40), \
                 patch.object(autonomy.improvement,"validate"), \
                 patch.object(autonomy,"harbor_holdout",return_value=path):
                self.assertEqual(autonomy.plan_for(None,None,envelope,req)["evaluation_kind"],"deterministic")
                plan=autonomy.plan_for(None,None,envelope,{**req,"evaluation_kind":"harbor"})
                self.assertEqual(plan["evaluation_kind"],"harbor")
                self.assertEqual(plan["evaluator"],envelope["harbor_evaluator"])
                path.mkdir()
                with self.assertRaisesRegex(ValueError,"No authorized unused Harbor holdout"):
                    autonomy.plan_for(None,None,envelope,{**req,"evaluation_kind":"harbor"})
                with self.assertRaisesRegex(ValueError,"Signal scope is not authorized"):
                    autonomy.plan_for(None,None,envelope,{**req,"origin":"reactive","signal_scope":"cross_project"})

    def test_history_includes_learned_failures_and_matches_normalized_objective(self):
        with tempfile.TemporaryDirectory() as tmp:
            area = Path(tmp)
            (area / "runs").mkdir()
            def record(objective, status):
                plan = {"objective": objective, "hypothesis": "test a different mechanism",
                        "baseline": "a"*40, "evaluation_kind": "deterministic",
                        "evidence": ["never expose this raw evidence"]}
                cid = autonomy.life.sha(autonomy.improvement.canonical(plan))
                (area / (cid + ".json")).write_text(json.dumps({"schema":1,"plan":plan}),encoding="utf-8")
                folder = area / "runs" / cid
                folder.mkdir()
                (folder / "result.json").write_text(json.dumps({
                    "campaign_id":cid,"plan_sha256":cid,"baseline":plan["baseline"],
                    "status":status,"failure_type":"ValueError"}),encoding="utf-8")
                receipt = autonomy.life.campaign_receipt(area,cid)
                (area / ("learned-" + cid + ".json")).write_text(json.dumps(receipt),encoding="utf-8")
                return cid
            first = record("Improve  Diagnostics", "blocked")
            second = record("Improve unrelated code", "no_candidate")
            with patch.object(autonomy.life, "campaign_area", return_value=area):
                result = autonomy.campaign_history(None,None)
                self.assertEqual({r["campaign_id"] for r in result["records"]},{first,second})
                matched = autonomy.campaign_history(None,None,"  IMPROVE diagnostics ")
                self.assertEqual([r["campaign_id"] for r in matched["records"]],[first])
                self.assertEqual(matched["records"][0]["status"],"blocked")
                self.assertEqual(matched["records"][0]["objective"], "Improve  Diagnostics")
                self.assertEqual(matched["records"][0]["hypothesis"], "test a different mechanism")
                self.assertNotIn("never expose",json.dumps(result))
                self.assertEqual(len(autonomy.campaign_history(None,None,limit=1)["records"]),1)
                with self.assertRaises(ValueError):
                    autonomy.campaign_history(None,None,limit=0)
                # A corrupted result must not become reusable history.
                (area / "runs" / first / "result.json").write_text("{}",encoding="utf-8")
                self.assertEqual(autonomy.campaign_history(None,None,"Improve diagnostics")["records"],[])

    def test_standing_hook_exposes_only_campaign_ids_and_outcomes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            policy = root / "standing-policy.json"
            policy.touch()
            folder = root / "budget"
            folder.mkdir()
            envelope = {"policy":{"max_campaigns":2,"publish":False}}
            cid = "a" * 64
            history = {"records":[{"campaign_id":cid, "status":"blocked", "objective":"old objective",
                                   "hypothesis":"old hypothesis", "future_field":"old observation"}]}
            with patch.object(autonomy,"state_path",return_value=policy), \
                 patch.object(autonomy,"current",return_value=envelope), \
                 patch.object(autonomy,"budget_folder",return_value=folder), \
                 patch.object(autonomy,"campaign_history",return_value=history):
                context = autonomy.context(root,root)
                records = next(line for line in context.splitlines() if line.startswith("Recent campaign IDs"))
                self.assertEqual(json.loads(records.split(": ", 1)[1]), [{"campaign_id":cid, "status":"blocked"}])
                for field in ("old objective", "old hypothesis", "old observation"):
                    self.assertNotIn(field, context)
                self.assertIn(f'python -B "{(root / "engineering/lifecycle.py").as_posix()}" improvement-history --limit 6',
                              context.splitlines())
                self.assertIn("2 campaigns remain",context)
                self.assertNotIn("Pending approved release candidates",context)
