import tempfile
import json
import os
import subprocess
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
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
            evidence = autonomy.check_ci(Path.cwd(),p,sha,"validation")
            self.assertIsNotNone(evidence, "Expected successful CI evidence")
            self.assertEqual(evidence.get("head_sha"),sha)
        with patch.object(autonomy,"gh_json",return_value={"workflow_runs":[{**row,"head_sha":"b"*40}]}):
            self.assertIsNone(autonomy.check_ci(Path.cwd(),p,sha,"validation"))
        with patch.object(autonomy,"gh_json",side_effect=[{"workflow_runs":[row]},{"jobs":jobs["jobs"][:1]}]):
            with self.assertRaises(ValueError):
                autonomy.check_ci(Path.cwd(),p,sha,"validation")
        with patch.object(autonomy,"gh_json",return_value={"workflow_runs":[{**row,"conclusion":"failure"}]}):
            with self.assertRaises(ValueError):
                autonomy.check_ci(Path.cwd(),p,sha,"validation")
        with patch.object(autonomy,"gh_json",return_value={"workflow_runs":[{**row,"id":True}]}):
            with self.assertRaisesRegex(ValueError, "Invalid workflow identity"):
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

    def test_file_lock_released_on_crash_without_appending(self):
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "lock"
            script = ("import os,sys; from pathlib import Path; import assurance; "
                      "lock=assurance.file_lock(Path(sys.argv[1])); lock.__enter__(); os._exit(0)")
            proc = subprocess.run([sys.executable, "-B", "-c", script, str(path)],
                                  cwd=Path(autonomy.__file__).parent, capture_output=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            size = path.stat().st_size
            for _ in range(3):
                with autonomy.life.assurance.file_lock(path):
                    with self.assertRaises((OSError, ValueError)):
                        with autonomy.life.assurance.file_lock(path):
                            self.fail("Lock allowed concurrent access")
            self.assertEqual(path.stat().st_size, size)

    def test_rejected_approval_does_not_consume_budget(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            area = Path(tmp)
            budget = area / "budget"
            budget.mkdir()
            envelope = {"policy": {"branch": "main", "max_campaigns": 1}}
            plan = {"fixture": True}
            for owner, name, value in (
                    (autonomy, "current", envelope), (autonomy, "plan_for", plan),
                    (autonomy, "budget_folder", budget), (autonomy.life, "campaign_area", area),
                    (autonomy.improvement, "git", b"main\n")):
                stack.enter_context(patch.object(owner, name, return_value=value))
            request = {"signal": None}
            with patch.object(autonomy.life, "approve_campaign", side_effect=ValueError("rejected")):
                with self.assertRaisesRegex(ValueError, "rejected"):
                    autonomy.run(None, None, request)
            self.assertEqual(list(budget.iterdir()), [])
            def approved(*args, **kwargs):
                self.assertIn("before_approval", kwargs)
                kwargs["before_approval"]()
            with patch.object(autonomy.life, "approve_campaign", side_effect=approved), \
                 patch.object(autonomy.life, "run_approved_campaign", return_value={"status": "blocked"}):
                self.assertEqual(autonomy.run(None, None, request).get("status"), "blocked")
            self.assertEqual(len(list(budget.iterdir())), 1)

    def test_failed_ci_cleans_only_exact_validation_ref(self):
        baseline, candidate = "a"*40, "b"*40
        ref = "refs/heads/" + autonomy.BRANCH_PREFIX + candidate[:16]
        p = {"branch": "main", "remote_url": "fixture", "ci_seconds": 60, "github_repository": "owner/repo",
             "expires_at": 60}
        run = {"id": 1, "head_sha": candidate, "head_branch": ref.removeprefix("refs/heads/"),
               "event": "push", "status": "completed", "conclusion": "failure"}
        for replacement in (candidate, "c"*40):
            now = [0]
            clock = SimpleNamespace(monotonic=lambda: now[0], time=lambda: now[0],
                                    sleep=lambda seconds: now.__setitem__(0, now[0] + seconds))
            with self.subTest(replacement=replacement), \
                 patch.object(autonomy, "time", clock), \
                 patch.object(autonomy, "remote_head", side_effect=[baseline, candidate, candidate, replacement]), \
                 patch.object(autonomy, "gh_json", return_value={"workflow_runs": [run]}), \
                 patch.object(autonomy.improvement, "git") as git:
                with self.assertRaisesRegex(autonomy.CIRejected, "did not pass"):
                    autonomy.stage_ci(None, p, baseline, candidate)
                if replacement == candidate:
                    git.assert_called_once_with(None, "push", "--force-with-lease="+ref+":"+candidate, "fixture", ":"+ref)
                else:
                    git.assert_not_called()

    def test_unavailable_ci_preserves_validation_ref_and_retries(self):
        baseline, candidate = "a"*40, "b"*40
        branch = autonomy.BRANCH_PREFIX + candidate[:16]
        ref = "refs/heads/" + branch
        p = {"branch": "main", "remote_url": "fixture", "github_repository": "owner/repo",
             "gh": {}, "ci_seconds": 20, "expires_at": 100}
        run = {"id": 1, "head_sha": candidate, "head_branch": branch, "event": "push",
               "status": "completed", "conclusion": "success"}
        jobs = {"jobs": [{"name": name, "status": "completed", "conclusion": "success"}
                         for name in autonomy.REQUIRED_JOBS]}

        def response(data, code=0):
            return subprocess.CompletedProcess([], code, data)

        run_response = response(json.dumps({"workflow_runs": [run]}).encode())
        jobs_response = response(json.dumps(jobs).encode())
        for outage in ([response(b"", 1)], [subprocess.TimeoutExpired("gh", 1)],
                       [response(b"{")], [response(b"{}")],
                       [run_response, response(b'{"jobs":[{"status":"completed"}]}')]):
            for recovers in (False, True):
                with self.subTest(outage=outage, recovers=recovers):
                    refs = {"refs/heads/main": baseline, ref: candidate}
                    now = [0]
                    clock = SimpleNamespace(monotonic=lambda: now[0], time=lambda: now[0],
                                            sleep=lambda seconds: now.__setitem__(0, now[0] + seconds))
                    def push(_repo, _push, _lease, _remote, refspec):
                        source, target = refspec.split(":")
                        refs[target] = source or None

                    reads = outage + ([run_response, jobs_response] if recovers else outage)
                    with patch.object(autonomy, "time", clock), \
                         patch.object(autonomy, "remote_head", side_effect=lambda _r, _p, key: refs.get(key)), \
                         patch.object(autonomy.improvement, "git", side_effect=push), \
                         patch.object(autonomy.improvement, "pinned", return_value="gh"), \
                         patch.object(autonomy.subprocess, "run", side_effect=reads):
                        evidence = autonomy.stage_ci(Path.cwd(), p, baseline, candidate)
                    self.assertEqual(refs.get(ref), candidate)
                    if recovers:
                        self.assertEqual(evidence, {"run_id": 1, "head_sha": candidate, "branch": branch,
                                                    "jobs": sorted(autonomy.REQUIRED_JOBS)})
                    else:
                        self.assertIsNone(evidence)
                        self.assertEqual(now[0], p["ci_seconds"])

    def test_bootstrap_runtime_syntax_checks_nested_modules(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            repo = Path(tmp).resolve()
            runtime = repo / "engineering-standards"
            (runtime / "lifecycle").mkdir(parents=True)
            (runtime / "install.py").write_text("pass\n", encoding="utf-8")
            nested = runtime / "lifecycle" / "broken.py"
            nested.write_text("def broken(:\n", encoding="utf-8")
            workflow = repo / ".github/workflows/test.yml"
            workflow.parent.mkdir(parents=True)
            workflow.touch()
            common = repo / ".git"
            common.mkdir()
            for owner, name, value in (
                    (autonomy, "installed", None), (autonomy, "state_path", repo / "missing"),
                    (autonomy, "executable_pin", {}), (autonomy, "validate_policy", None),
                    (autonomy, "authorize", None), (autonomy.improvement, "head", "base"),
                    (autonomy.improvement, "clean", None), (autonomy.life, "policy", None),
                    (autonomy.life, "enable", None), (autonomy.life.assurance, "relative_file", None)):
                stack.enter_context(patch.object(owner, name, return_value=value))
            stack.enter_context(patch.object(autonomy.improvement, "git",
                                            side_effect=[b"https://github.com/owner/repo.git\n", b"main\n"]))
            stack.enter_context(patch.object(autonomy.life, "git",
                                            side_effect=[b"", os.fsencode(common),
                                                         os.fsencode(common / "info/exclude"), b"ignored"]))
            autonomy.bootstrap(repo, repo, 1, 1, 60, 60, False, False)
            config = json.loads((repo / "engineering/checks.json").read_text(encoding="utf-8"))
            checks = config.get("checks")
            self.assertTrue(checks, "Bootstrap must configure a syntax check")
            argv = checks[0].get("argv")
            self.assertTrue(argv, "Bootstrap syntax check must have a command")
            failed = subprocess.run(argv, cwd=repo, capture_output=True)
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn(b"broken.py", failed.stderr)
            self.assertIn(b"SyntaxError", failed.stderr)
            nested.write_text("pass\n", encoding="utf-8")
            passed = subprocess.run(argv, cwd=repo, capture_output=True)
            self.assertEqual(passed.returncode, 0, passed.stderr)

    def test_protected_scope_is_not_standing_authority(self):
        self.assertNotIn("engineering-standards/lifecycle.py",autonomy.AUTONOMOUS_PATHS)
        self.assertNotIn("engineering-standards/independent_eval.py",autonomy.AUTONOMOUS_PATHS)

    def test_campaign_lock_rejects_concurrent_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            with patch.object(autonomy.life,"campaign_area",return_value=folder):
                with autonomy.release_lock(None,None):
                    with self.assertRaises((OSError, ValueError)):
                        with autonomy.release_lock(None,None):
                            self.fail("Concurrent execution was allowed")
                with autonomy.release_lock(None,None):
                    self.assertTrue((folder/"standing-run.lock").is_file())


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
                self.assertEqual(autonomy.plan_for(None,None,envelope,req).get("evaluation_kind"),"deterministic")
                plan=autonomy.plan_for(None,None,envelope,{**req,"evaluation_kind":"harbor"})
                self.assertEqual(plan.get("evaluation_kind"),"harbor")
                self.assertEqual(plan.get("evaluator"),envelope["harbor_evaluator"])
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
                self.assertEqual({r.get("campaign_id") for r in result.get("records", [])},{first,second})
                matched = autonomy.campaign_history(None,None,"  IMPROVE diagnostics ")
                records = matched.get("records", [])
                self.assertEqual([r.get("campaign_id") for r in records],[first])
                self.assertEqual(records[0].get("status"),"blocked")
                self.assertEqual(records[0].get("objective"), "Improve  Diagnostics")
                self.assertEqual(records[0].get("hypothesis"), "test a different mechanism")
                self.assertNotIn("never expose",json.dumps(result))
                self.assertEqual(len(autonomy.campaign_history(None,None,limit=1).get("records", [])),1)
                with self.assertRaises(ValueError):
                    autonomy.campaign_history(None,None,limit=0)
                # A corrupted result must not become reusable history.
                (area / "runs" / first / "result.json").write_text("{}",encoding="utf-8")
                self.assertEqual(autonomy.campaign_history(None,None,"Improve diagnostics").get("records"),[])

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
                records = next((line for line in context.splitlines() if line.startswith("Recent campaign IDs")), None)
                self.assertIsNotNone(records, "Standing context must expose recent campaign IDs")
                _, separator, payload = records.partition(": ")
                self.assertEqual(separator, ": ", records)
                self.assertEqual(json.loads(payload), [{"campaign_id":cid, "status":"blocked"}])
                for field in ("old objective", "old hypothesis", "old observation"):
                    self.assertNotIn(field, context)
                self.assertIn(f'python -B "{(root / "engineering/lifecycle.py").as_posix()}" improvement-history --limit 6',
                              context.splitlines())
                self.assertIn("2 campaigns remain",context)
                self.assertNotIn("Pending approved release candidates",context)

    def test_method_authority_is_explicit_and_never_uses_deterministic_fallback(self):
        from improvement import METHOD_PATH
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"hold"
            pair={"development_suite":{"path":"dev","sha256":"a"*64},
                  "holdout_suite":{"path":"hold","sha256":"b"*64}}
            envelope={"policy":{"allowed_paths":["engineering-standards/observations.py"],
                                "proposer":{},"max_seconds":60,"harbor_suites":[pair]},
                      "oracle":{},"harbor_evaluator":{"kind":"python","path":"harbor"},
                      "suites":pair}
            req={"origin":"research","objective":"fixture","hypothesis":"fixture",
                 "evidence":["fixture"],"signal":None,"evaluation_kind":"harbor",
                 "method_target":"verification"}
            with patch.object(autonomy.improvement,"head",return_value="f"*40), \
                 patch.object(autonomy.improvement,"validate"), \
                 patch.object(autonomy,"harbor_holdout",return_value=path):
                with self.assertRaisesRegex(ValueError,"not authorized"):
                    autonomy.plan_for(None,None,envelope,req)
                envelope["policy"]["allowed_paths"].append(METHOD_PATH)
                plan=autonomy.plan_for(None,None,envelope,req)
                self.assertEqual(plan.get("allowed_paths"),[METHOD_PATH])
                self.assertEqual(plan.get("method_target"),"verification")
                with self.assertRaises(ValueError):
                    autonomy.plan_for(None,None,envelope,{**req,"evaluation_kind":"deterministic"})
                ordinary={k:v for k,v in req.items() if k not in ("method_target","evaluation_kind")}
                self.assertEqual(autonomy.plan_for(None,None,envelope,ordinary).get("allowed_paths"),
                                 ["engineering-standards/observations.py"])
