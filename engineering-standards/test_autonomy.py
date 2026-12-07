import tempfile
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
