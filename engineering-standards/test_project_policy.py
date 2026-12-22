"""Project approvals using real lifecycle policy state and fake Goal Engine turns."""
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from io import BytesIO, StringIO, TextIOWrapper
import json
import os
import sys
import time
from unittest.mock import patch

import goal
import goal_cli
import install
from hook_runtime import configured_checks
import lifecycle as life
import project
from project_inputs import write_json
from project_plan import QUEUE, document, registry, sha_file
from project_policy import CHECKS, config_hash
from project_runtime import contract_hash
import test_project as fixtures
from test_project_guards import git_init

REAL_NATIVE_PATH = goal.native_path


class ProjectApprovals(fixtures.ProjectFixture):
    def setUp(self):
        super().setUp()
        self.calls = []
        self.decision = self.write(fixtures.DECISION, "Ürün özet göstersin.\n")
        self.decisions = [self.decision]
        stack = self.enterContext(ExitStack())
        stack.enter_context(patch.object(goal, "native_path", return_value=self.native_executable))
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

    def test_empty_system_decisions_block_setup_before_product_approval(self):
        def empty_log(root, repo, native, deadline):
            self.make_plan()
            write_json(repo, fixtures.SYSTEM, [])
            return self.receipt(native)
        code, output = self.invoke(empty_log)
        self.assertEqual(code, 1, output)
        self.assertIn("proje düzeni ve iş bölümü", self.status_report(output)["reason"])
        self.assertEqual(len(self.checks()), 1)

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
        code, output = self.invoke(self.attempt, harness="antigravity")
        report = self.status_report(output)
        self.assertEqual(report["status"], "blocked", output)
        self.assertEqual(code, 1, output)
        self.assertIn("Bağımsız inceleyici gerekli", report["reason"])
        self.assertEqual(self.calls, [])
        self.assertIsNone(life.policy(self.root, self.repo))

    def test_claude_project_reviews_with_claude(self):
        claude = self.native_executable.with_name("claude.exe")
        claude.write_bytes(b"claude")
        with patch.object(goal, "native_path", return_value=claude) as native:
            code, output = self.invoke(self.attempt, harness="claude")
        self.assertEqual(code, 0, output)
        self.assertEqual({call.args[0] for call in native.call_args_list}, {"claude"})
        reviewer = life.load(self.repo / CHECKS)["assurance"]["reviewer"]
        self.assertEqual(reviewer, {"kind": "claude", "path": str(claude), "sha256": sha_file(claude)})
        self.assertIs(project.load(self.root, self.repo)["approvals"][0]["automatic_codex"], True)
        claude.write_bytes(b"updated")
        with patch.object(goal, "native_path", return_value=claude):
            code, output = self.invoke(self.attempt, action="run", harness="claude")
        self.assertEqual(code, 0, output)
        self.assertEqual(life.load(self.repo / CHECKS)["assurance"]["reviewer"]["sha256"], sha_file(claude))

    def test_missing_worker_executable_blocks_before_bootstrap(self):
        with patch.object(goal, "native_path", side_effect=ValueError("Native CLI not found")):
            code, output = self.invoke(self.attempt)
        self.assertEqual(code, 1)
        self.assertEqual(self.status_report(output)["status"], "blocked")
        self.assertIn("Native CLI not found", self.status_report(output)["reason"])
        self.assertIsNone(life.policy(self.root, self.repo))
        self.assertEqual(self.calls, [])

    def test_explicit_executable_reaches_worker(self):
        args = project.parser().parse_args(["init", "--decisions", str(self.decision), "--minutes", "2",
                                            "--harness", "codex", "--executable", str(self.native_executable),
                                            "--reviewer", str(self.reviewer)])
        self.native_executable.chmod(0o755)
        def attempt(root, repo, native, deadline):
            self.assertEqual(native["executable"], str(self.native_executable))
            return self.attempt(root, repo, native, deadline)
        with patch.object(goal, "native_path", wraps=REAL_NATIVE_PATH), \
             patch.object(goal, "run_attempt", side_effect=attempt), redirect_stdout(StringIO()):
            self.assertEqual(project.execute(self.root, self.repo, args, time.monotonic()), 0)
        self.assertTrue(self.calls)

    def check_protected_file_preflight(self, action):
        path = self.write(".codex/config.toml", "# İlk ayar\n")
        with patch.object(goal, "native_path", side_effect=ValueError("offline")):
            self.assertEqual(self.invoke(self.attempt)[0], 1)
        path.write_text("# Yeni ayar\n", encoding="utf-8")
        code, output = self.invoke(self.attempt, action=action)
        self.assertEqual(code, 1)
        result = self.status_report(output)
        report = StringIO()
        with redirect_stdout(report):
            project.execute(self.root, self.repo, project.parser().parse_args(["status"]), time.monotonic())
        self.assertEqual(json.loads(report.getvalue())["son_durum"], result)
        self.assertEqual(result["status"], "blocked")
        for detail in (".codex/config.toml", "kurulumdan önce vardı", "eski haline getirin", "yeniden kurun"):
            self.assertIn(detail, result["reason"])
        self.assertEqual(self.calls, [])

    def test_resumed_init_checks_existing_files_before_launch(self):
        self.check_protected_file_preflight("init")

    def test_run_checks_existing_files_before_launch(self):
        self.check_protected_file_preflight("run")

    def test_protected_file_changed_in_unverified_turn_stops_first_attempt(self):
        path = self.write(".codex/config.toml", "# İlk ayar\n")
        def attempt(root, repo, native, deadline):
            self.calls.append(native["goal_id"])
            path.write_text("# Değişti\n", encoding="utf-8")
            return {"status": "unverified", "version": "current", "results": {}, "failures": ["check"]}
        with patch.object(goal.time, "sleep"):
            code, output = self.invoke(attempt)
        result = self.status_report(output)
        self.assertEqual(code, 1)
        self.assertEqual(result["status"], "blocked")
        self.assertIn(".codex/config.toml", result["reason"])
        self.assertEqual(len(self.calls), 1)

    def test_missing_native_codex_for_default_reviewer_explains_the_option(self):
        args = project.parser().parse_args(["init", "--decisions", str(self.decision),
                                           "--harness", "codex", "--minutes", "2"])
        output = StringIO()
        with patch.object(goal, "native_path", side_effect=ValueError("Native CLI not found: codex")), \
             patch.object(goal, "run_attempt") as attempt, redirect_stdout(output):
            code = project.execute(self.root, self.repo, args, time.monotonic())
        report = self.status_report(output.getvalue())
        self.assertEqual(code, 1, output.getvalue())
        self.assertEqual(report["status"], "blocked")
        self.assertIn("Bağımsız inceleyici için native Codex", report["reason"])
        self.assertIn("--reviewer", report["reason"])
        self.assertIsNone(life.policy(self.root, self.repo))
        attempt.assert_not_called()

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


class ReviewerRenewal(fixtures.ProjectFixture):
    def setUp(self):
        super().setUp()
        git_init(self.repo)
        install.run("install", self.root)
        self.decision = self.write(fixtures.DECISION, "Ürün özet göstersin.\n")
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
            args.extend(["--decisions", str(self.decision)])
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


class ProjectPortability(fixtures.ProjectFixture):
    def test_project_cli_preserves_turkish_output_on_cp1252_streams(self):
        rows = self.make_plan()
        self.question()
        stdout, stderr = BytesIO(), BytesIO()
        with TextIOWrapper(stdout, encoding="cp1252", errors="strict") as out, \
             TextIOWrapper(stderr, encoding="cp1252", errors="strict") as err, \
             patch.object(life, "ROOT", self.root), patch.object(life, "project", return_value=self.repo), \
             redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(project.main(["check"]), 2)
            self.set_rows([{**rows[0], "spec": "eksik-çağrı-şablonu.md"}, *rows[1:]])
            self.assertEqual(project.main(["check"]), 1)
            out.flush()
            err.flush()
            self.assertIn("Sahibe soru var. sahip/Sorularım.data", stdout.getvalue().decode("utf-8"))
            self.assertIn("Eksik proje dosyası: eksik-çağrı-şablonu.md", stderr.getvalue().decode("utf-8"))

    def test_goal_cli_preserves_turkish_errors_on_cp1252_stream(self):
        stderr = BytesIO()
        with TextIOWrapper(stderr, encoding="cp1252", errors="strict") as err, \
             patch.object(life, "project", return_value=self.repo), \
             patch.object(goal, "load", side_effect=ValueError("Bağımsız doğrulama başarısız.")), \
             patch.object(sys, "argv", ["goal.py", "status"]), redirect_stderr(err):
            with self.assertRaises(SystemExit) as result:
                goal_cli.main(goal)
            self.assertEqual(result.exception.code, 1)
            err.flush()
            self.assertIn("Bağımsız doğrulama başarısız.", stderr.getvalue().decode("utf-8"))

    def test_section_lookup_ignores_fenced_headings_and_keeps_literal_hash(self):
        name = "başlık.md"
        fence = chr(96) * 4
        self.write(name, f"{fence}markdown\n## C#\nGizli\n~~~\n{fence[:-1]}\n## C#\n"
                   f"{fence}\n   ## C#" + " " * 3000 + "###  \nGörünen içerik.\n## Sonraki\n")
        self.assertEqual(document(self.repo, name, "C#"), "Görünen içerik.")
