"""An automatically chosen reviewer follows its tool's updates; an owner's choice does not."""
from contextlib import redirect_stdout
from io import StringIO
import os
import time
import unittest
from unittest.mock import patch

import goal
import install
import lifecycle as life
import project
from project_plan import sha_file
from project_policy import CHECKS, config_hash
import test_project as fixtures
from test_project_guards import git_init


class ReviewerRenewal(fixtures.ProjectFixture):
    def setUp(self):
        super().setUp()
        git_init(self.repo)
        install.run("install", self.root)
        self.decision = self.write(fixtures.DECISION, "Ürün özet göstersin.\n")
        self.understood(self.decision)
        os.environ["LOCALAPPDATA"] = str(self.root)
        self.binary = self.codex("79f2a96ec42073e9")
        self.enterContext(patch("shutil.which", side_effect=lambda name: (
            str(self.binary) if os.name != "nt" and self.binary.exists() else None)))
        self.turns = []

    def codex(self, version):
        path = self.root / "OpenAI" / "Codex" / "bin" / version / "codex.exe"
        path.parent.mkdir(parents=True)
        path.write_bytes(version.encode())
        return path

    def version(self, repo):
        return life.fingerprint(repo)

    def invoke(self, action, reviewer=None, stop=None):
        args = [action, "--harness", "codex", "--minutes", "2"]
        if action == "init":
            args.extend(["--no-research", "--decisions", str(self.decision)])
            if reviewer:
                args.extend(["--reviewer", str(reviewer)])

        def attempt(root, repo, native, deadline):
            self.assertEqual(native["approved_sha256"], goal.approval(root, repo))
            self.turns.append(native["goal_id"])
            if stop == ("setup" if self.is_setup_attempt(native) else "product"):
                raise goal.BudgetExhausted("fixture pause")
            if self.is_setup_attempt(native):
                self.make_plan()
            return self.receipt(native)

        output = StringIO()
        with patch.object(goal, "run_attempt", side_effect=attempt), redirect_stdout(output):
            project.execute(self.root, self.repo, project.parser().parse_args(args), time.monotonic())
        return self.status_report(output.getvalue())

    def pause(self, reviewer=None, stop="setup"):
        result = self.invoke("init", reviewer, stop)
        self.assertEqual(result["status"], "budget_exhausted", result)
        self.previous = self.turns[-1]
        self.turns.clear()
        self.before = life.load(self.repo / CHECKS)
        self.policy = life.policy(self.root, self.repo)
        self.events = project.load(self.root, self.repo)["approvals"]

    def blocked(self, reason):
        contents = (self.repo / CHECKS).read_bytes()
        result = self.invoke("run")
        self.assertEqual(result["status"], "blocked", result)
        self.assertIn(reason, result["reason"])
        self.assertNotIn("WinError", result["reason"])
        self.assertEqual(self.turns, [])
        self.assertEqual((self.repo / CHECKS).read_bytes(), contents)
        self.assertEqual(life.policy(self.root, self.repo), self.policy)
        self.assertEqual(project.load(self.root, self.repo)["approvals"], self.events)

    def test_deleted_version_resumes_product(self):
        self.pause(stop="product")
        self.binary.unlink()
        self.binary = self.codex("f97869c762977708")
        result = self.invoke("run")
        self.assertEqual(result["status"], "ready", result)
        self.assertEqual(self.turns[0], self.previous)
        event = project.load(self.root, self.repo)["approvals"][-1]
        self.assertEqual(event["kind"], "reviewer_repin")
        self.assertEqual(event["owner_call"]["action"], "run")
        self.assertEqual(event["previous_policy"], self.policy["checks_sha256"])
        self.assertEqual(event["policy_sha256"], goal.approval(self.root, self.repo))
        self.assertEqual(event["old_reviewer"], self.before["assurance"]["reviewer"])
        new = {"kind": "codex", "path": str(self.binary), "sha256": sha_file(self.binary)}
        self.assertEqual(event["new_reviewer"], new)
        self.before["assurance"]["reviewer"] = new
        self.assertEqual(life.load(self.repo / CHECKS), self.before)

    def test_in_place_update_resumes_init_and_approves_product(self):
        self.pause()
        self.binary.write_bytes(b"updated")
        result = self.invoke("init")
        self.assertEqual(result["status"], "ready", result)
        self.assertEqual(self.turns[0], self.previous)
        events = project.load(self.root, self.repo)["approvals"]
        self.assertEqual([e["kind"] for e in events], ["bootstrap", "reviewer_repin", "product"])
        self.assertEqual(events[1]["new_reviewer"]["sha256"], sha_file(self.binary))
        self.assertEqual(events[2]["previous_policy"], events[1]["policy_sha256"])

    def test_explicit_native_is_not_replaced(self):
        self.pause(self.binary)
        self.binary.write_bytes(b"changed")
        self.blocked("aynı konuma geri yükleyin")

    def test_completed_setup_reverified_before_product_approval(self):
        self.pause()
        native = goal.load(self.root, self.repo)
        self.make_plan()
        native["status"] = goal.record(native, self.receipt(native))
        goal.store(self.root, self.repo, native)
        self.binary.write_bytes(b"updated")
        result = self.invoke("run")
        self.assertEqual(result["status"], "ready", result)
        self.assertEqual(self.turns[0], self.previous)
        self.assertEqual(project.load(self.root, self.repo)["approvals"][-1]["kind"], "product")

    def test_renewal_cannot_adopt_unrelated_goal_policy(self):
        self.pause()
        native = goal.load(self.root, self.repo)
        native["approved_sha256"] = "a" * 64
        goal.store(self.root, self.repo, native)
        self.binary.write_bytes(b"updated")
        result = self.invoke("run")
        self.assertEqual(result["status"], "blocked", result)
        self.assertIn("Onaylı lifecycle politikası değişti", result["reason"])
        self.assertEqual(self.turns, [])

    def test_explicit_adapter_is_not_replaced(self):
        self.pause(self.reviewer)
        self.reviewer.unlink()
        self.blocked("aynı konuma geri yükleyin")

    def test_unknown_origin_is_not_replaced(self):
        self.pause()
        state = project.load(self.root, self.repo)
        state["approvals"][0].pop("automatic_codex")
        project.store(self.root, self.repo, state)
        self.events = state["approvals"]
        self.binary.write_bytes(b"changed")
        self.blocked("aynı konuma geri yükleyin")

    def test_unapproved_checks_block_renewal(self):
        self.pause()
        self.binary.write_bytes(b"changed")
        self.before["checks"][0]["argv"].append("changed")
        life.save(self.repo / CHECKS, self.before)
        self.blocked("checks.json")

    def test_missing_codex_blocks_before_launch(self):
        self.pause()
        self.binary.unlink()
        self.blocked("güncel Codex bulunamadı")

    def test_managed_turn_cannot_refresh(self):
        self.pause()
        self.binary.write_bytes(b"changed")
        with patch.dict(os.environ, {goal.ENV: goal.GOAL_SESSION_SCOPE + "a" * 64}), \
             self.assertRaisesRegex(ValueError, "active managed goal"):
            self.invoke("run")
        self.assertEqual(life.load(self.repo / CHECKS), self.before)
        self.assertEqual(project.load(self.root, self.repo)["approvals"], self.events)

    def test_replay_after_checks_write_resumes_original_goal(self):
        self.pause()
        self.binary.write_bytes(b"updated")
        state = project.load(self.root, self.repo)
        old = self.before["assurance"]["reviewer"]
        new = {**old, "sha256": sha_file(self.binary)}
        self.before["assurance"]["reviewer"] = new
        life.save(self.repo / CHECKS, self.before)
        state["approval_pending"] = {
            "kind": "reviewer_repin", "owner_call": {"action": "run", "id": "interrupted"},
            "old_reviewer": old, "new_reviewer": new, "receipt": None, "registry_sha256": None,
            "previous_policy": self.policy["checks_sha256"], "policy_sha256": config_hash(self.repo),
            "config": (self.repo / CHECKS).read_text(encoding="utf-8"),
        }
        project.store(self.root, self.repo, state)
        result = self.invoke("run")
        self.assertEqual(result["status"], "ready", result)
        self.assertEqual(self.turns[0], self.previous)
        state = project.load(self.root, self.repo)
        self.assertIsNone(state["approval_pending"])
        self.assertEqual([e["kind"] for e in state["approvals"]], ["bootstrap", "reviewer_repin", "product"])


if __name__ == "__main__":
    unittest.main()
