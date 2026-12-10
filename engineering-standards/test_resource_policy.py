"""Owner-selected resources: regression coverage of removed arbitrary ceilings."""
import json
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import assurance as a
import autonomy
import goal
import hook_runtime as h
import lifecycle as life
import observations as obs
from hook_config import CONFIGS
from install import SOURCE, run
from test_scoped_rules import write_rule_fixture


class ResourcePolicyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()

    def test_approved_check_duration_is_not_inferred(self):
        check = {"name": "long", "argv": [sys.executable, "-c", "pass"]}
        with patch.object(obs.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as child:
            _, evidence = obs.run_check(check, self.root, "approved")
            self.assertEqual(evidence["status"], "passed")
            self.assertIsNone(child.call_args.kwargs["timeout"])
            check["timeout_seconds"] = 9000
            obs.run_check(check, self.root, "approved")
            self.assertEqual(child.call_args.kwargs["timeout"], 9000)

    def test_many_approved_checks_and_persistent_native_timeout(self):
        source, target = self.root / "source", self.root / "target"
        source.mkdir()
        target.mkdir()
        for name in h.NAMES:
            (source / name).write_text("# " + name + "\n", encoding="utf-8")
        write_rule_fixture(source)
        run("install", target, source)
        checks = [{"name": f"check{i}", "argv": [sys.executable, "-c", "pass"]} for i in range(9)]
        checks[-1]["timeout_seconds"] = 9000
        cfg = target / "engineering" / "checks.json"
        cfg.write_text(json.dumps({"checks": checks}), encoding="utf-8")
        run("update", target, source, approve_checks=True, hook_timeout=18000)
        manifest = json.loads((target / "engineering" / "manifest.json").read_text())
        self.assertEqual(h.configured_checks(target, manifest["checks_sha256"]), checks)
        self.assertEqual(manifest["hook_timeout"], 18000)
        run("verify", target, source)
        run("update", target, source)
        codex = json.loads((target / CONFIGS["codex"]).read_text())["hooks"]
        self.assertEqual(codex["SessionStart"][0]["hooks"][0]["additionalContextLimit"], 0)
        self.assertEqual(codex["Stop"][0]["hooks"][0]["timeout"], 18000)
        self.assertEqual(h.dispatch("codex", "Stop", {}, target, manifest["checks_sha256"]), {})
        for invalid in (0, -1, True, "9000"):
            checks[-1]["timeout_seconds"] = invalid
            cfg.write_text(json.dumps({"checks": checks}), encoding="utf-8")
            with self.assertRaises(ValueError):
                run("update", target, source, approve_checks=True)

    def test_large_source_and_card_are_not_rejected_or_truncated(self):
        source, target = self.root / "docs", self.root / "target"
        shutil.copytree(SOURCE, source)
        target.mkdir()
        path, card = source / h.NAMES[1], source / "rules/source-comparison.md"
        needle = "### C — İşlev ve gerçekleştirme düzeyinde karşılaştır"
        extra = "Valid extended requirement. " * 3000 + "\n\n"
        for item in (path, card):
            content = h.read_text(item)
            self.assertEqual(content.count(needle), 1)
            item.write_text(content.replace(needle, extra + needle), encoding="utf-8")
        meta_path = source / "rules/sources.json"
        meta = json.loads(h.read_text(meta_path))
        docs = {name: h.read_text(source / name) for name in h.NAMES}
        meta["documents"] = h.rule_hashes(docs)
        meta_path.write_text(json.dumps(meta), encoding="utf-8")
        run("install", target, source)
        self.assertIn(extra, h.selected_rules(target, ["@research"]))
        self.assertIn(extra, h.selected_rules(target, ["@full"]))
        content = h.context("codex", "SessionStart", {}, target)["hookSpecificOutput"]["additionalContext"]
        self.assertIn(extra, content)
        self.assertTrue(content.endswith(h.CONTEXT_END))

    def test_python_reviewer_budget_and_large_criteria(self):
        repo = self.root / "repo"
        repo.mkdir()
        script = self.root / "judge.py"
        script.write_text("# pinned adapter", encoding="utf-8")
        criteria = {f"criterion{i}": "criterion " + "x" * 1001 for i in range(25)}
        request = a.bind_acceptance({"required": ["independent"]}, {"acceptance_criteria": criteria})
        results = {key: {"status": "pass", "evidence": "x" * 2001} for key in criteria}

        def launch(argv, **kwargs):
            data = {"request_sha256": a.digest(kwargs["input"]), "verdict": "pass",
                    "evidence": {"independent": "x" * 4001}, "acceptance_results": results}
            return subprocess.CompletedProcess(argv, 0, json.dumps(data).encode(), b"")

        cfg = {"reviewer": {"path": str(script), "sha256": a.digest(script.read_bytes())},
               "acceptance_criteria": criteria}
        with patch.object(a.subprocess, "run", side_effect=launch) as child:
            self.assertEqual(a.review(repo, cfg, request)["acceptance_results"], results)
            self.assertIsNone(child.call_args.kwargs["timeout"])
            cfg["reviewer"]["timeout_seconds"] = 9000
            self.assertEqual(a.review(repo, cfg, request)["acceptance_results"], results)
            self.assertEqual(child.call_args.kwargs["timeout"], 9000)
        for bad in (0, -1, True, "9000"):
            cfg["reviewer"]["timeout_seconds"] = bad
            with self.assertRaises(ValueError):
                a.reviewer_path(repo, cfg["reviewer"])

    def test_fingerprint_streams_without_legacy_caps(self):
        repo = self.root / "repo"
        repo.mkdir()
        for args in (("init",), ("config", "user.name", "Test"), ("config", "user.email", "test@example.invalid")):
            subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
        path = repo / "app.bin"
        data = b"x" * (2 * 1024 * 1024 + 17)
        path.write_bytes(data)
        for args in (("add", "."), ("commit", "-m", "fixture")):
            subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
        before = life.fingerprint(repo)
        with patch.object(life, "MAX_FILES", 0), patch.object(life, "MAX_BYTES", 1):
            self.assertEqual(life.fingerprint(repo), before)
            path.write_bytes(data[:-1] + b"y")
            self.assertNotEqual(life.fingerprint(repo), before)

    def test_learning_can_cover_more_than_eight_notes_and_sixteen_edits(self):
        body = "# Learning\nStatus: hypothesis\nOrigin: experience\nEvidence: fixture\nScope: fixture\nLimits: fixture\n"
        notes = [{"source": f"knowledge/concepts/test{i}.md", "text": body} for i in range(9)]
        notes[0]["text"] += "detail " * 2500
        notes.append({"source": "knowledge/concepts/edit.md", "expected_sha256": "a" * 64,
                      "edits": [{"old": f"old{i}", "new": f"new{i}"} for i in range(17)]})
        proposal = {"decision_review": "decision " * 40, "experience": "experience " * 400, "notes": notes}
        self.assertEqual(life.proposal_fields(proposal)[3], notes)
        with self.assertRaises(ValueError):
            life.proposal_fields({**proposal, "notes": notes + [notes[0]]})

    def test_standing_owner_budget_is_finite_without_arbitrary_maximum(self):
        policy = {"schema": 1, "expires_at": int(time.time()) + 400 * 86400,
                  "max_campaigns": 101, "max_seconds": 9000, "ci_seconds": 9000,
                  "allowed_paths": sorted(autonomy.AUTONOMOUS_PATHS), "proposer": {"kind": "codex"},
                  "gh": {}, "github_repository": "owner/repo", "remote_url": "https://github.com/owner/repo",
                  "branch": "main", "publish": False, "install": False}
        with patch.object(autonomy.improvement, "pinned"), patch.object(autonomy.improvement, "git",
                         return_value=policy["remote_url"].encode()):
            autonomy.validate_policy(policy, self.root)
            with self.assertRaises(ValueError):
                autonomy.validate_policy(dict(policy, max_campaigns=0), self.root)

    def test_new_goal_format_keeps_all_recent_unmet_evidence(self):
        criteria = {f"criterion{i}": "x" * 600 for i in range(6)}
        state = {"spec": {"objective": "Implement", "constraints": [], "acceptance_criteria": criteria},
                 "attempt": "a" * 64, "prompt_format": 3,
                 "history": [{"status": "verified_increment", "results": dict.fromkeys(criteria, "fail"),
                              "goal_evidence": {key: value + "END" + key for key, value in criteria.items()},
                              "failures": ["x" * 501 + str(i) + "END_FAILURE" for i in range(6)]}]}
        new = goal.prompt_for(state)
        self.assertIn("ENDcriterion5", new)
        self.assertIn("5END_FAILURE", new)
        old = goal.prompt_for(dict(state, prompt_format=2))
        self.assertNotIn("ENDcriterion5", old)
        self.assertNotIn("5END_FAILURE", old)


if __name__ == "__main__":
    unittest.main()
