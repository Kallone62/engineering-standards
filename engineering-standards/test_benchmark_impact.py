import copy
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import benchmark_impact as b


class ImpactTests(unittest.TestCase):
    def test_frozen_runtime_installs_and_supports_pre_goal_revisions(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            repo = base / "repo"
            engine = repo / "engineering-standards"
            shutil.copytree(b.HERE, engine, ignore=shutil.ignore_patterns("test_*", "__pycache__"))
            shutil.copytree(b.HERE.parent / "docs", repo / "docs")
            def git(*args):
                return subprocess.check_output(["git", "-C", str(repo), *args]).decode().strip()
            git("init", "-q")
            git("add", ".")
            candidate = git("write-tree")
            git("rm", "--cached", "-q", "engineering-standards/goal_cli.py",
                *(f"engineering-standards/{name}" for name in b.PROJECT_RUNTIME))
            pre_cli = base / "before-goal-cli"
            b.export_runtime(repo, git("write-tree"), pre_cli)
            self.assertTrue((pre_cli / "engineering-standards" / "goal.py").exists())
            self.assertFalse((pre_cli / "engineering-standards" / "goal_cli.py").exists())
            git("rm", "--cached", "-q", "engineering-standards/goal.py")
            git("rm", "--cached", "-r", "-q", "docs/rules")
            baseline = git("write-tree")
            b.export_runtime(repo, baseline, base / "old")
            self.assertFalse((base / "old" / "engineering-standards" / "goal.py").exists())
            self.assertFalse((base / "old" / "docs" / "rules").exists())
            git("rm", "--cached", "-q", "engineering-standards/methods.py",
                "engineering-standards/method_admission.py", "engineering-standards/lifecycle/release.py")
            before_methods = base / "before-methods"
            b.export_runtime(repo, git("write-tree"), before_methods)
            self.assertFalse((before_methods / "engineering-standards" / "methods.py").exists())
            self.assertFalse((before_methods / "engineering-standards" / "lifecycle" / "release.py").exists())
            git("rm", "--cached", "-q", "engineering-standards/review_findings.py")
            with self.assertRaisesRegex(ValueError, "Frozen review runtime missing files"):
                b.export_runtime(repo, git("write-tree"), base / "partial-review")
            git("rm", "--cached", "-q", "engineering-standards/lifecycle/review_evidence.py",
                "engineering-standards/lifecycle/diagnostics.py")
            before_review = base / "before-review"
            b.export_runtime(repo, git("write-tree"), before_review)
            self.assertFalse((before_review / "engineering-standards" / "review_findings.py").exists())
            exported = base / "new"
            b.export_runtime(repo, candidate, exported)
            installer = exported / "engineering-standards" / "install.py"
            project = base / "project"
            project.mkdir()
            # Redirected Windows output may use an ANSI encoding that lacks Turkish letters.
            env = {**os.environ, "PYTHONIOENCODING": "cp1252:strict"}
            for action in ("install", "verify"):
                child = subprocess.run([sys.executable, "-B", str(installer), action, str(project)],
                                       env=env, capture_output=True, encoding="cp1252", errors="replace")
                self.assertEqual(child.returncode, 0, child.stderr)
                self.assertIn("Belgeler", child.stdout)
            self.assertEqual((project / "engineering" / "goal.py").read_text(encoding="utf-8"),
                             (engine / "goal.py").read_text(encoding="utf-8"))
            for name in ("goal_cli.py", *b.PROJECT_RUNTIME):
                self.assertEqual((project / "engineering" / name).read_text(encoding="utf-8"),
                                 (exported / "engineering-standards" / name).read_text(encoding="utf-8"))
            self.assertEqual((project / "engineering" / "project-engine.md").read_text(encoding="utf-8"),
                             (exported / "docs" / "project-engine.md").read_text(encoding="utf-8"))
            self.assertTrue((project / "engineering" / "methods.py").is_file())
            self.assertTrue((project / "engineering" / "method_admission.py").is_file())
            self.assertEqual((project / "engineering" / "review_findings.py").read_text(encoding="utf-8"),
                             (engine / "review_findings.py").read_text(encoding="utf-8"))
            from hook_runtime import LIFECYCLE_PACKAGE_FILES
            for name in LIFECYCLE_PACKAGE_FILES:
                self.assertEqual((project / "engineering" / "lifecycle" / name).read_text(encoding="utf-8"),
                                 (engine / "lifecycle" / name).read_text(encoding="utf-8"))
            # Both the old script entry point and the new module entry point use
            # the exact installed implementation, not the source tree.
            folder = project / "engineering"
            direct = subprocess.check_output([sys.executable, "-B", str(folder / "lifecycle.py"), "guidance"],
                                             cwd=folder, env=env)
            module = subprocess.check_output([sys.executable, "-B", "-m", "lifecycle", "guidance"],
                                             cwd=folder, env=env)
            self.assertEqual(direct, module)
            self.assertIn("Gereksiz tekrar kayıt üretme".encode("utf-8"), direct)

    def test_intervention_is_the_only_lock_difference(self):
        plan={"repeats":2,"harbor_version":"fixture","model":"model","codex_version":"cli","effort":"high"}
        def fixture(arm):
            cfg=b.configuration(arm,Path("dataset"),Path("source"),Path("jobs"),"model","cli","high",2)
            row={"task":{"name":"one","digest":"fixed"},"agent":cfg["agents"][0],
                 "environment":cfg["environment"],"verifier":{"environment_mode":"separate","disable":False}}
            return {"schema_version":3,"harbor":{"version":"fixture"},"n_concurrent_trials":1,
                    "retry":{"max_retries":0},"trials":[copy.deepcopy(row),copy.deepcopy(row)]}
        n,e=fixture("native"),fixture("engineering")
        self.assertEqual(b.normalized_lock(n,"native",Path("source"),["one"],plan),
                         b.normalized_lock(e,"engineering",Path("source"),["one"],plan))
        e["trials"][0]["agent"]["kwargs"]["reasoning_effort"]="low"
        with self.assertRaises(ValueError):
            b.normalized_lock(e,"engineering",Path("source"),["one"],plan)

    def test_missing_rewards_do_not_disappear_and_regressions_are_reported(self):
        def row(i,status):
            return {"outcome":status,"reward_valid":status!="not_checked",
                    "native_reward":int(status=="pass") if status!="not_checked" else None,
                    "task_checksum":"same","trial_id_sha256":str(i),"duration_known":True,
                    "duration_seconds":1,"fault_domains":[],
                    "usage":dict.fromkeys(b.harbor.USAGE)}
        n={"arm":"native","lock_sha256":"same","agent":["codex","cli","model","provider"],
           "tasks":{"one":[row(1,"pass"),row(2,"pass")]}}
        e={"arm":"engineering","lock_sha256":"same","agent":n["agent"],
           "tasks":{"one":[row(3,"pass"),row(4,"not_checked")]}}
        result=b.report(n,e,{"repeats":2})
        self.assertEqual(result["mean_task_clean_success_delta"],-0.5)
        self.assertEqual(result["tasks"][0]["engineering"]["unusable"],1)
        self.assertIsNone(result["tasks"][0]["engineering"]["observed_usage"]["cost_usd"]["total"])
        self.assertEqual(result["coverage"],"public_single_step_pilot")
        e["tasks"]["one"][1]["trial_id_sha256"]="1"
        with self.assertRaises(ValueError):
            b.report(n,e,{"repeats":2})
