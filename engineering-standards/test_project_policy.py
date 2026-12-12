"""Project approvals using real lifecycle policy state and fake Goal Engine turns."""
from contextlib import ExitStack, redirect_stdout
from io import StringIO
import json
import os
import sys
import time
from unittest.mock import patch

import goal
from hook_runtime import configured_checks
import lifecycle as life
import project
from project_inputs import write_json
from project_plan import QUEUE, registry, sha_file
from project_policy import CHECKS, config_hash
from project_runtime import contract_hash
import test_project as fixtures


class ProjectApprovals(fixtures.ProjectFixture):
    def setUp(self):
        super().setUp()
        self.calls = []
        self.reviewer = self.root / "reviewer.py"
        self.reviewer.write_text("# Fake reviewer path; no harness is run.", encoding="utf-8")
        self.decision = self.write(fixtures.DECISION, "Ürün özet göstersin.\n")
        self.decisions = [self.decision]
        stack = self.enterContext(ExitStack())
        stack.enter_context(patch.object(goal, "native_path", return_value=self.reviewer))
        stack.enter_context(patch.object(goal, "goal_base", return_value="b" * 40))
        stack.enter_context(patch.object(goal, "approval", side_effect=self.approved_policy))
        stack.enter_context(patch.object(life, "project", return_value=self.repo))
        stack.enter_context(patch.object(life, "git", return_value=QUEUE.encode() + b"\0"))
        stack.enter_context(patch.object(life, "prepare_submissions"))
        stack.enter_context(patch.object(life, "fingerprint", side_effect=self.version))

    def approved_policy(self, root, repo):
        approved = life.policy(root, repo)["checks_sha256"]
        configured_checks(repo, approved)
        return approved

    def args(self, action="init", harness="codex"):
        argv = [action, "--harness", harness, "--minutes", "2"]
        if action == "init":
            argv.extend(["--decisions", *map(str, self.decisions)])
            if harness == "codex":
                argv.extend(["--reviewer", str(self.reviewer)])
        elif action == "revise":
            if isinstance(self.feedback, str):
                argv.extend(["--feedback-text", self.feedback])
            else:
                argv.extend(["--feedback", str(self.feedback)])
        return project.parser().parse_args(argv)

    def invoke(self, attempt, action="init", harness="codex"):
        output = StringIO()
        with patch.object(goal, "run_attempt", side_effect=attempt), redirect_stdout(output):
            code = project.execute(self.root, self.repo, self.args(action, harness), time.monotonic())
        return code, output.getvalue()

    def attempt(self, root, repo, native, deadline):
        objective = native["spec"]["objective"]
        self.calls.append(objective)
        if objective.startswith("Kararları oku"):
            self.make_plan()
        return self.receipt(native)

    def checks(self):
        return configured_checks(self.repo, self.approved_policy(self.root, self.repo))

    def test_owner_init_continues_and_status_records_receipt(self):
        code, output = self.invoke(self.attempt)
        self.assertEqual(code, 0, output)
        self.assertEqual(self.calls[1:], [fixtures.PRODUCT, fixtures.MIDDLE, fixtures.FINAL])
        self.assertIn("Ürün hazır", output)
        self.assertEqual(self.checks()[1:], registry(self.repo)["urun_kontrolleri"])
        status = StringIO()
        with redirect_stdout(status):
            project.execute(self.root, self.repo, project.parser().parse_args(["status"]), time.monotonic())
        bootstrap, product = json.loads(status.getvalue())["onaylar"]
        self.assertEqual(bootstrap["kind"], "bootstrap")
        self.assertIsNone(bootstrap["receipt"])
        self.assertEqual(product["kind"], "product")
        self.assertEqual(bootstrap["owner_call"], product["owner_call"])
        self.assertEqual(product["owner_call"]["action"], "init")
        self.assertEqual(product["receipt"]["nonce"], "f" * 64)
        self.assertEqual(product["receipt"]["review_sha256"], "e" * 64)
        self.assertEqual(product["policy_sha256"], config_hash(self.repo))

    def test_completion_claim_without_receipt_does_not_approve_product_checks(self):
        def forged(root, repo, native, deadline):
            row = self.attempt(root, repo, native, deadline)
            row.pop("receipt_identity")
            return row
        code, output = self.invoke(forged)
        report = self.status_report(output)
        self.assertEqual(code, 1, output)
        self.assertEqual(report["status"], "blocked")
        self.assertIn("tamamlanma makbuzu", report["reason"])
        self.assertEqual(len(self.checks()), 1)
        self.assertEqual(len(self.calls), 1)

    def test_post_receipt_control_change_cannot_be_approved(self):
        def tamper(root, repo, native, deadline):
            row = self.attempt(root, repo, native, deadline)
            if native["spec"]["objective"].startswith("Kararları oku"):
                record = registry(repo)
                record["urun_kontrolleri"][0]["argv"].append("-v")
                write_json(repo, QUEUE, record)
            return row
        code, output = self.invoke(tamper)
        report = self.status_report(output)
        self.assertEqual(report["status"], "blocked", output)
        self.assertEqual(code, 1, output)
        self.assertIn("makbuzundan sonra değişti", report["reason"])
        self.assertEqual(len(self.checks()), 1)
        self.assertEqual(len(self.calls), 1)

    def test_changed_list_after_release_requires_revision(self):
        code, output = self.invoke(self.attempt)
        self.assertEqual(code, 0, output)
        previous = config_hash(self.repo)
        record = registry(self.repo)
        record["urun_kontrolleri"][0]["argv"].append("-v")
        write_json(self.repo, QUEUE, record)
        code, output = self.invoke(self.attempt, action="run")
        report = self.status_report(output)
        self.assertEqual(report["status"], "blocked", output)
        self.assertEqual(code, 1, output)
        self.assertIn("revise ile yeniden doğrula", report["reason"])
        self.assertEqual(config_hash(self.repo), previous)

    def test_existing_approved_policy_is_preserved(self):
        write_json(self.repo, CHECKS, {
            "checks": [{"name": "existing", "argv": [sys.executable, "-m", "unittest"]}],
            "assurance": {"decision_records": [fixtures.DECISION],
                          "reviewer": {"path": str(self.reviewer), "sha256": sha_file(self.reviewer)}},
        })
        life.enable(self.root, self.repo, approve=True)
        before = (self.repo / CHECKS).read_bytes()
        code, output = self.invoke(self.attempt)
        self.assertEqual(code, 0, output)
        self.assertEqual((self.repo / CHECKS).read_bytes(), before)
        self.assertEqual([check["name"] for check in self.checks()], ["existing"])

    def test_verified_revision_can_approve_changed_controls(self):
        code, output = self.invoke(self.attempt)
        self.assertEqual(code, 0, output)
        before = config_hash(self.repo)
        self.feedback = self.write("geri.md", "Özet testini ayrıntılı çalıştır.\n")

        def revise(root, repo, native, deadline):
            if native["spec"]["objective"].startswith("Sahibin"):
                record = registry(repo)
                record["sira"][0]["karar_atiflari"].append("geri.md")
                record["urun_kontrolleri"][0]["argv"].append("-v")
                write_json(repo, QUEUE, record)
                self.assertEqual(config_hash(repo), before)
            return self.attempt(root, repo, native, deadline)

        code, output = self.invoke(revise, action="revise")
        self.assertEqual(code, 0, output)
        self.assertEqual(self.checks()[1]["argv"][-1], "-v")
        state = project.load(self.root, self.repo)
        self.assertEqual(state["approvals"][-1]["owner_call"]["action"], "revise")
        self.assertEqual(state["approvals"][-1]["previous_policy"], before)

    def test_ignored_registry_cannot_authorize_checks(self):
        with patch.object(life, "git", return_value=b""):
            code, output = self.invoke(self.attempt)
        report = self.status_report(output)
        self.assertEqual(report["status"], "blocked", output)
        self.assertEqual(code, 1, output)
        self.assertIn("makbuzunun Git kapsamına girmiyor", report["reason"])
        self.assertEqual(len(self.checks()), 1)

    def test_missing_independent_reviewer_blocks_without_starting_harness(self):
        code, output = self.invoke(self.attempt, harness="claude")
        report = self.status_report(output)
        self.assertEqual(report["status"], "blocked", output)
        self.assertEqual(code, 1, output)
        self.assertIn("Bağımsız inceleyici gerekli", report["reason"])
        self.assertEqual(self.calls, [])
        self.assertIsNone(life.policy(self.root, self.repo))

    def final_decision_attempt(self, mark):
        extra = "ikinci karar.md"
        excluded = "gelecek sürüm.md"
        self.decisions.extend([
            self.write(extra, "Boş girdide de sonuç göster."),
            self.write(excluded, "Gelecek sürümde dışa aktar."),
        ])
        first_key, extra_key, excluded_key = (
            "karar_" + goal.json_hash(path)[:58] for path in (fixtures.DECISION, extra, excluded)
        )
        criteria_seen = {}

        def audit(root, repo, native, deadline):
            if self.is_setup_attempt(native):
                rows = self.make_plan()
                rows[0]["karar_atiflari"].append(extra)
                self.set_rows(rows, kapsam_disi={excluded: "Gelecek sürüme ait"})
            if native["spec"]["objective"] == fixtures.FINAL:
                criteria_seen.update(native["spec"]["acceptance_criteria"])
                return self.receipt(native, omitted=(extra_key,) if mark == "missing" else (),
                                    outcomes={extra_key: "fail"} if mark == "fail" else {})
            return self.receipt(native)

        code, output = self.invoke(audit)
        report = self.status_report(output)
        self.assertEqual(report["status"], {"missing": "blocked", "fail": "stalled", "pass": "ready"}[mark], output)
        self.assertEqual(code, 0 if mark == "pass" else 1, output)
        self.assertIn(fixtures.DECISION, criteria_seen.get(first_key, ""))
        self.assertIn(extra, criteria_seen.get(extra_key, ""))
        self.assertNotIn(excluded_key, criteria_seen)
        self.assertIn("Ürünü açma", criteria_seen.get("urun_denetime_devir", ""))
        if mark != "pass":
            self.assertNotIn("Ürün hazır", output)
            self.assertNotIn(fixtures.FINAL, project.load(self.root, self.repo)["done"])
        return report

    def test_final_audit_requires_every_in_scope_decision(self):
        self.final_decision_attempt("fail")

    def test_final_audit_cannot_omit_a_decision_receipt_result(self):
        report = self.final_decision_attempt("missing")
        self.assertIn("Incomplete acceptance criterion coverage", report["reason"])

    def test_final_audit_passes_with_in_scope_decisions_covered(self):
        self.final_decision_attempt("pass")

    def test_previous_delivery_is_reaudited_under_new_decision_criteria(self):
        code, output = self.invoke(self.attempt)
        self.assertEqual(code, 0, output)
        state = project.load(self.root, self.repo)
        final = next(row for row in registry(self.repo)["sira"] if row["id"] == fixtures.FINAL)
        previous = contract_hash(self.repo, final, state["paths"], include_decisions=False)
        state["plan"][fixtures.FINAL] = previous
        state["done"][fixtures.FINAL]["contract"] = previous
        project.store(self.root, self.repo, state)
        self.calls.clear()
        code, output = self.invoke(self.attempt, action="run")
        self.assertEqual(code, 0, output)
        self.assertEqual(self.status_report(output)["status"], "ready")
        self.assertEqual(self.calls, [fixtures.FINAL])

    def test_revision_accepts_text_and_records_it_once(self):
        code, output = self.invoke(self.attempt)
        self.assertEqual(code, 0, output)
        self.feedback = "Özetin ilk satırını daha açık göster.\nÖrnek: boş veri."

        def revise(root, repo, native, deadline):
            if self.is_setup_attempt(native):
                record = registry(repo)
                feedback = record["kararlar"][-1]["path"]
                self.assertIn(feedback, native["spec"]["objective"])
                record["sira"][0]["karar_atiflari"].append(feedback)
                write_json(repo, QUEUE, record)
            return self.attempt(root, repo, native, deadline)

        code, output = self.invoke(revise, action="revise")
        self.assertEqual(code, 0, output)
        self.assertEqual(self.status_report(output)["status"], "ready")
        record = registry(self.repo)["kararlar"][-1]
        path = self.repo / record["path"]
        self.assertRegex(path.name, r"^\d{4}-\d{2}-\d{2}-[0-9a-f]+\.md$")
        self.assertEqual(path.read_text(encoding="utf-8"), self.feedback + "\n")
        self.assertEqual(record["sha256"], sha_file(path))
        self.assertEqual(list(path.parent.iterdir()), [path])

    def test_revision_rejects_blank_feedback_before_writing_a_record(self):
        code, output = self.invoke(self.attempt)
        self.assertEqual(code, 0, output)
        self.feedback = " \t\n "
        before = registry(self.repo)
        with self.assertRaisesRegex(ValueError, "Geri bildirim metni boş olamaz"):
            self.invoke(self.attempt, action="revise")
        self.assertEqual(registry(self.repo), before)
        self.assertFalse((self.repo / "alinan-geri-bildirim").exists())

    def test_managed_attempt_cannot_start_project_controller_or_write_inputs(self):
        with patch.dict(os.environ, {goal.ENV: goal.GOAL_SESSION_SCOPE + "a" * 64}), \
             self.assertRaisesRegex(ValueError, "active managed goal"):
            self.invoke(self.attempt)
        self.assertFalse((self.repo / QUEUE).exists())
        self.assertEqual(self.calls, [])
