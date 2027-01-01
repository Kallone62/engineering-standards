import json
import os
from pathlib import Path
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from io import StringIO
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import assurance
import goal
import lifecycle as life
import project_versions
from test_project_support import own_codex


class GoalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.repo = self.root / "project"
        self.repo.mkdir()
        # The real one lists the processes of this computer.
        self.enterContext(patch.object(goal.session_watch, "leftovers", return_value=None))
        self.codex_home = self.enterContext(own_codex(self.root / ".codex"))()
        self.spec = {"objective": "Implement the requested behavior", "constraints": ["No unrelated edits"],
                     "acceptance_criteria": {"feature": "Feature works", "regression": "Existing behavior works"}}
        self.state = {"schema": 1, "project": str(self.repo), "goal_id": "a" * 64,
                      "spec": self.spec, "spec_sha256": goal.json_hash(self.spec),
                      "approved_sha256": "b" * 64, "harness": "codex",
                      "executable": sys.executable, "remaining_seconds": 300,
                      "status": "running", "attempt": "c" * 64,
                      "started_at": None, "history": []}
        self.version = "d" * 64

    def receipt(self, status="verified", complete=False):
        return {"project": str(self.repo), "status": status,
                "goal_binding": {"goal_id": self.state["goal_id"], "attempt": self.state["attempt"],
                                 "spec_sha256": self.state["spec_sha256"]},
                "verified_version": self.version, "local_verified_version": self.version,
                "sync": {"status": "synced"}, "failures": [] if status == "verified" else ["test failed"],
                "independent_evidence": {"request_sha256": "e" * 64, "response_sha256": "f" * 64,
                                         "evidence": {"independent": "fixture test", "learning": "fixture learning"},
                                         "goal_results": {
                                             "feature": {"status": "pass" if complete else "fail",
                                                         "evidence": "feature inspection"},
                                             "regression": {"status": "pass", "evidence": "regression inspection"}}}}

    def test_goal_requires_explicit_criteria_and_scope(self):
        self.assertEqual(goal.spec(self.spec), self.spec)
        for invalid in ({**self.spec, "acceptance_criteria": {}},
                        {**self.spec, "constraints": "unstructured"},
                        {**self.spec, "objective": " "},
                        {**self.spec, "extra": True}):
            with self.assertRaises(ValueError):
                goal.spec(invalid)

    def test_native_adapters_do_not_change_permissions(self):
        prompt = goal.marker(self.state["attempt"]) + 'line 1\n"quoted" \u0131 \n--continue'
        for harness in goal.HARNESSES:
            argv = goal.native_argv(harness, Path("native"))
            data = goal.native_input(harness, prompt)
            self.assertNotIn(prompt, argv)
            if harness == "antigravity":
                self.assertEqual(argv, ["native", "--input-format", "stream-json", "--output-format", "stream-json"])
                self.assertEqual(len(data.splitlines()), 1)
                self.assertEqual(json.loads(data), {"event": "user", "message": {"content": prompt}})
            else:
                self.assertEqual(argv, ["native", "exec", "-"] if harness == "codex" else ["native", "-p"])
                self.assertEqual(data, prompt.encode())

    def test_windows_codex_fallback_selects_newest_installed_version(self):
        base = self.root / "OpenAI" / "Codex" / "bin"
        for version in ("1.9", "1.10"):
            path = base / version / "codex.exe"
            path.parent.mkdir(parents=True)
            path.touch()
        with patch.object(goal, "os", wraps=os) as windows, patch.object(goal.shutil, "which", return_value=None):
            windows.name = "nt"
            windows.environ = {"LOCALAPPDATA": str(self.root)}
            self.assertEqual(goal.native_path("codex"), base / "1.10/codex.exe")
            with self.assertRaisesRegex(ValueError, "missing.exe"):
                goal.native_path("codex", "missing.exe")

    def test_binding_requires_exact_owner_attempt_project_and_harness(self):
        prompt = goal.prompt_for(self.state)
        goal.store(self.root, self.repo, self.state)
        with patch.dict(os.environ, {goal.ENV: self.state["attempt"]}), \
             patch.object(goal, "approval", return_value=self.state["approved_sha256"]):
            self.assertIsNone(goal.binding(self.root, self.repo, "codex", "ordinary prompt"))
            with self.assertRaises(ValueError):
                goal.binding(self.root, self.repo, "claude", prompt)
            binding = goal.binding(self.root, self.repo, "codex", prompt)
            self.assertEqual(binding, self.receipt()["goal_binding"])
            request = goal.review_request(self.root, self.repo, binding)
            self.assertEqual(request.get("acceptance_criteria"),
                             self.spec["acceptance_criteria"])
            # The reviewer and the session itself, also after its context was compacted, each read their own side.
            self.state.update(desk={}, spec={**self.spec, "constraints": ["Bağımsız inceleme: a", "Planlayana: b", "c"]})
            self.state["spec_sha256"] = binding["spec_sha256"] = goal.json_hash(self.state["spec"])
            goal.store(self.root, self.repo, self.state)
            self.assertEqual(goal.review_request(self.root, self.repo, binding, turn={})["constraints"], ["Bağımsız inceleme: a", "c"])
            self.assertEqual(goal.review_request(self.root, self.repo, binding)["constraints"], ["Planlayana: b", "c"])
            self.state["spec"]["objective"] = "unauthorized change"
            goal.store(self.root, self.repo, self.state)
            with self.assertRaises(ValueError):
                goal.review_request(self.root, self.repo, binding)

    def test_goal_prefix_stays_identical_across_attempts_and_native_adapters(self):
        prior = goal.prompt_for(self.state)
        prior_prefix = prior.split(goal.marker(self.state["attempt"]))[0]
        self.assertIn(self.spec["objective"], prior_prefix)
        self.assertIn(self.spec["acceptance_criteria"]["feature"], prior_prefix)
        self.assertIn("Do not alter gates", prior_prefix)
        self.state.update(attempt="1" * 64, history=[{"status": "unverified", "failures": ["last check failed"]}])
        for harness in goal.HARNESSES:
            with self.subTest(harness=harness):
                self.state["harness"] = harness
                wire = goal.native_input(harness, goal.prompt_for(self.state)).decode()
                if harness == "antigravity":
                    prompt = json.loads(wire).get("message", {}).get("content")
                    self.assertIsInstance(prompt, str)
                else:
                    prompt = wire
                parts = prompt.split(goal.marker(self.state["attempt"]))
                self.assertEqual(len(parts), 2, "Expected one attempt marker in the native prompt")
                prefix, evidence = parts
                self.assertEqual(prefix, prior_prefix)
                self.assertIn("last check failed", evidence)
                self.assertNotIn("last check failed", prefix)
                self.assertNotIn(goal.GOAL_INSTRUCTIONS, goal.recall_query(self.state))
                self.assertIn(self.spec["objective"], goal.recall_query(self.state)[:250])

    def test_scoped_goal_marker_keeps_exact_attempt_and_rejects_nested_controller(self):
        goal.store(self.root, self.repo, self.state)
        prompt = goal.prompt_for(self.state)
        with patch.dict(os.environ, {goal.ENV: goal.GOAL_SESSION_SCOPE + self.state["attempt"]}), \
             patch.object(goal, "approval", return_value=self.state["approved_sha256"]):
            self.assertEqual(goal.binding(self.root, self.repo, "codex", prompt),
                             self.receipt()["goal_binding"])
            self.assertIsNone(goal.binding(self.root, self.repo, "codex", prompt + "\nchanged"))
            with self.assertRaisesRegex(ValueError, "active managed goal"):
                goal.check_controller_entry()

    def test_bound_recall_reserves_space_for_current_evidence_in_long_goals(self):
        objective = "GOAL_START" + "ç" * 3960 + "GOAL_END"
        self.state["spec"].update(objective=objective, constraints=["x" * 500] * 4)
        latest = {"status": "unverified", "results": {"feature": "fail"},
                  "goal_evidence": {"feature": "UNCOVERED_CASE"},
                  "failures": ["x" * 400 + "CSV_READ_ERROR"],
                  "review_feedback": {"blocking_reason": "REVIEW_GAP"}}
        self.state["history"] = [{"status": "unverified", "failures": ["OLD_DETAIL"]}, latest]
        self.state["spec_sha256"] = goal.json_hash(self.state["spec"])
        goal.store(self.root, self.repo, self.state)
        with patch.dict(os.environ, {goal.ENV: self.state["attempt"]}), \
             patch.object(goal, "approval", return_value=self.state["approved_sha256"]):
            for legacy in (False, True):
                bound = goal.bound_turn(self.root, self.repo, "codex",
                                        goal.prompt_for(self.state, legacy=legacy))
                self.assertIsNotNone(bound, "Expected the current goal prompt to bind")
                identity, query = bound
                self.assertEqual(identity.get("spec_sha256"), self.state["spec_sha256"])
                self.assertLessEqual(len(query), life.RECALL_CHARS)
                for term in ("GOAL_START", "GOAL_END", "CSV_READ_ERROR", "UNCOVERED_CASE", "REVIEW_GAP"):
                    self.assertIn(term, query)
                self.assertNotIn("OLD_DETAIL", query)
                self.assertNotIn(self.state["attempt"], query)

    def test_recall_query_handles_tiny_remaining_budget(self):
        self.state["spec"] = {"objective": "x"*500, "constraints": [], "acceptance_criteria": {"a": "y"*200}}
        for size in range(0, 8):
            with self.subTest(size=size), patch.object(life, "RECALL_CHARS", size):
                self.assertLessEqual(len(goal.recall_query(self.state)), size)

    def test_only_exact_current_prompt_binds_and_legacy_only_while_in_flight(self):
        current = goal.prompt_for(self.state)
        legacy = goal.prompt_for(self.state, legacy=True)
        # The published schema-1 controller emitted these bytes for this fixture.
        self.assertEqual(life.sha(legacy.encode()), "f0368279ee8ee73210f0b81822c423f0a5aedf71c9e81822a18c8c49d0ec8636")
        stale = goal.prompt_for({**self.state, "attempt": "1" * 64})
        with patch.dict(os.environ, {goal.ENV: self.state["attempt"]}), \
             patch.object(goal, "approval", return_value=self.state["approved_sha256"]):
            goal.store(self.root, self.repo, self.state)
            self.assertEqual(goal.binding(self.root, self.repo, "codex", legacy), self.receipt()["goal_binding"])
            self.state["prompt_format"] = 2
            goal.store(self.root, self.repo, self.state)
            for altered in (legacy, stale, "prefix\n" + current, current + "\nmore",
                            current.replace(self.spec["objective"], "different objective"),
                            current.replace("[]", json.dumps([goal.marker(self.state["attempt"])]))):
                with self.subTest(prompt=altered[:70]):
                    self.assertIsNone(goal.binding(self.root, self.repo, "codex", altered))
            for wire in (current, current + "\n", current.replace("\n", "\r\n") + "\r\n"):
                self.assertEqual(goal.binding(self.root, self.repo, "codex", wire), self.receipt()["goal_binding"])

    def save_receipt(self, row, session):
        path = life.session_path(self.root, self.repo, session)
        row["nonce"] = life.sha(session.encode())
        goal.register_receipt(self.root, self.repo, row["goal_binding"], path, row["nonce"])
        life.save(path, row)
        return path

    def test_only_current_exact_receipt_counts(self):
        stale = self.receipt(complete=True)
        stale["goal_binding"]["attempt"] = "0" * 64
        self.save_receipt(stale, "stale")
        with self.assertRaises((ValueError, OSError)):
            goal.matching_receipt(self.root, self.repo, self.state)
        self.save_receipt(self.receipt(), "current")
        (life.state_dir(self.root) / "turn-unrelated.json").write_text("{", encoding="utf-8")
        receipt = goal.matching_receipt(self.root, self.repo, self.state)
        self.assertIsNotNone(receipt, "Expected a matching receipt")
        self.assertEqual(receipt.get("status"), "verified")
        self.save_receipt(self.receipt(), "duplicate")
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            goal.matching_receipt(self.root, self.repo, self.state)

    def test_verified_increment_not_completed_and_unverified_never_completed(self):
        self.assertEqual(goal.evaluate_receipt(self.state, self.receipt(), self.version).get("status"),
                         "verified_increment")
        self.assertEqual(goal.evaluate_receipt(self.state, self.receipt("unverified", True),
                                               self.version).get("status"), "unverified")
        self.assertEqual(goal.evaluate_receipt(self.state, self.receipt(complete=True),
                                               self.version).get("status"), "completed")
        for change in ("version", "sync", "missing", "evidence"):
            receipt = self.receipt(complete=True)
            if change == "version":
                receipt["verified_version"] = "old"
            elif change == "sync":
                receipt["sync"]["status"] = "pending"
            elif change == "missing":
                receipt["independent_evidence"]["goal_results"].pop("feature")
            else:
                receipt["independent_evidence"]["goal_results"]["feature"]["evidence"] = ""
            with self.subTest(change=change), self.assertRaises(ValueError):
                goal.evaluate_receipt(self.state, receipt, self.version)

    def test_complete_receipt_requires_valid_learning_when_goal_bound(self):
        for learning in (None, "", " \t", True):
            with self.subTest(learning=learning):
                receipt = self.receipt(complete=True)
                evidence = receipt["independent_evidence"]["evidence"]
                evidence.pop("learning")
                if learning is not None:
                    evidence["learning"] = learning
                with self.assertRaisesRegex(ValueError, "independent learning evidence"):
                    goal.evaluate_receipt(self.state, receipt, self.version)
                receipt.pop("goal_binding")
                self.assertEqual(goal.evaluate_receipt(self.state, receipt, self.version).get("status"), "completed")

    def test_stall_is_recurrence_not_total_attempt_count(self):
        for i in range(10):
            row = {"status": "verified_increment", "version": str(i), "results": {"feature": "fail"}}
            self.assertEqual(goal.record(self.state, row), "running")
        repeated = {"status": "verified_increment", "version": "same", "results": {"feature": "fail"}}
        for expected in ("running", "running", "stalled"):
            self.assertEqual(goal.record(self.state, dict(repeated)), expected)

    def execute(self, complete_sequence, missing_hook=False):
        # Only the provider process is simulated; state, receipt binding and
        # completion/stall decisions use the actual controller.
        count = 0
        def launch(argv, **kwargs):
            nonlocal count
            count += 1
            self.assertEqual(kwargs.get("env", {}).get(goal.ENV), goal.GOAL_SESSION_SCOPE + self.state["attempt"])
            self.assertEqual(goal.load(self.root, self.repo).get("prompt_format"), 4)
            relay = kwargs["env"][goal.recall_relay.RELAY_ENV]  # While the session runs, its memory searches are answered.
            self.assertTrue((goal.life.state_dir(self.root) / ("recall-" + relay)).is_dir())
            if not missing_hook:
                row = self.receipt(complete=complete_sequence[min(count-1, len(complete_sequence)-1)])
                self.save_receipt(row, str(count))
            return subprocess.CompletedProcess(argv, 0)
        self.state["status"] = "paused"
        with patch.object(goal, "approval", return_value=self.state["approved_sha256"]), \
             patch.object(goal, "native_path", return_value=Path(sys.executable)), \
             patch.object(goal.life, "fingerprint", return_value=self.version), \
             patch.object(goal.session_watch, "run", side_effect=launch):
            result = goal.run(self.root, self.repo, self.state)
        return result, count

    def test_loop_automatically_starts_next_turn_until_complete(self):
        result, count = self.execute([False, False, True])
        self.assertEqual(count, 3)
        self.assertEqual(result.get("status"), "completed")
        self.assertEqual(goal.load(self.root, self.repo).get("status"), "completed")
        self.assertEqual([r.get("status") for r in result.get("history", [])],
                         ["verified_increment", "verified_increment", "completed"])

    def test_rejected_turn_retries_automatically_without_counting_exit_zero_as_proof(self):
        calls = []
        def launch(argv, **kwargs):
            calls.append(self.state["attempt"])
            first = len(calls) == 1
            self.save_receipt(self.receipt("unverified" if first else "verified", complete=not first), str(len(calls)))
            return subprocess.CompletedProcess(argv, 1 if first else 0)
        with patch.object(goal, "approval", return_value=self.state["approved_sha256"]), \
             patch.object(goal, "native_path", return_value=Path(sys.executable)), \
             patch.object(goal.life, "fingerprint", return_value=self.version), \
             patch.object(goal.time, "sleep"), \
             patch.object(goal.session_watch, "run", side_effect=launch):
            result = goal.run(self.root, self.repo, self.state)
        self.assertEqual(len(set(calls)), 2)
        self.assertEqual(result.get("status"), "completed")
        self.assertEqual([row.get("status") for row in result.get("history", [])], ["unverified", "completed"])

    def test_zero_exit_without_hook_receipt_requires_idle_confirmation(self):
        result, count = self.execute([True], missing_hook=True)
        self.assertEqual(count, 1)
        self.assertEqual(result.get("status"), "interrupted")
        self.assertIn("Codex'te /hooks ile hook güvenini yenileyin", goal.load(self.root, self.repo)["reason"])

    def test_review_stalls_only_on_repeated_obstacle_and_evidence(self):
        def attempt(root, repo, state, deadline):
            index = len(state["history"])
            reason, evidence = [("ilk", "A"), ("başka", "A"), ("başka", "B"), ("başka", "B")][index]
            receipt = self.receipt("unverified")
            receipt.update(rejected_review={"verdict": "insufficient", "blocking_reason": reason},
                           mechanical_evidence={"project_setup": evidence})
            return goal.evaluate_receipt(state, receipt, str(index))
        with patch.object(goal, "run_attempt", side_effect=attempt) as launch, patch.object(goal.time, "sleep"):
            goal.run(self.root, self.repo, self.state)
        self.assertEqual(launch.call_count, 4)
        saved = goal.load(self.root, self.repo)
        self.assertEqual(saved["status"], "stalled")
        self.assertIn("başka", saved["reason"])
        self.assertIn("Kullanıcı", saved["reason"])

    def test_unresolved_prior_with_reworded_new_finding_stalls(self):
        state = {"history": []}
        finding = {"criterion": "scope", "lens": "spec", "description": "missing receipt",
                   "evidence": "Stop request", "kind": "finding"}
        def record(description, prior):
            feedback = {"verdict": "fail", "finding_review": {
                "new": [{**finding, "description": description}], "prior": prior}}
            return goal.record(state, {"status": "unverified", "version": "v",
                                       "review_feedback": feedback, "review_context_sha256": "same"})
        self.assertEqual(record("missing receipt", []), "running")
        identity = goal.open_findings(state["history"])[0]["id"]
        self.assertEqual(record("publication unconfirmed", [
            {"id": identity, "status": "not_addressed", "evidence": "same gap"}]), "stalled")

    def test_changed_learning_evidence_allows_another_review(self):
        state = self.state
        for digest, expected in (("one", "running"), ("two", "running"), ("two", "stalled")):
            receipt = self.receipt("unverified")
            receipt.update(rejected_review={"verdict": "fail", "blocking_reason": "missing proof"},
                           reflection={"notes": {"knowledge/concepts/lesson.md": digest}})
            row = goal.evaluate_receipt(state, receipt, self.version)
            self.assertEqual(row["status"], "unverified")
            self.assertEqual(goal.record(state, row), expected)

    def test_structured_review_tracks_unresolved_finding_identity(self):
        state = {"history": []}
        finding = {"criterion": "scope", "lens": "spec", "description": "missing baseline",
                   "evidence": "initial inspection", "kind": "finding"}
        def record(verdict, new, prior):
            feedback = {"verdict": verdict, "finding_review": {"new": new, "prior": prior}}
            return goal.record(state, {"version": str(len(state["history"])), "status": "unverified",
                                       "review_feedback": feedback, "review_context_sha256": "same"})
        self.assertEqual(record("insufficient", [finding], []), "running")
        first = goal.open_findings(state["history"])[0]["id"]
        self.assertEqual(record("insufficient", [], [{"id": first, "status": "insufficient",
                                                       "evidence": "still missing"}]), "stalled")
        self.assertEqual(record("fail", [{**finding, "description": "another defect"}],
                                [{"id": first, "status": "addressed", "evidence": "now verified"}]), "running")

    def test_only_consecutive_equal_failed_check_outputs_stall(self):
        checks = [("a", "1"), ("a", "2"), ("b", "2"), ("a", "1"), ("a", "1")]
        def attempt(root, repo, state, deadline):
            index = len(state["history"])
            if index == len(checks):
                raise ValueError("Unexpected extra attempt")
            identity, output = checks[index]
            receipt = self.receipt("unverified")
            receipt["failed_checks"] = [{"check_id": identity * 64, "output_sha256": output * 64,
                                         "message": "Ürün testi: exit 1"}]
            return goal.evaluate_receipt(state, receipt, "updated" if index == len(checks) - 1 else "initial")
        with patch.object(goal, "run_attempt", side_effect=attempt) as launch, patch.object(goal.time, "sleep"):
            goal.run(self.root, self.repo, self.state)
        saved = goal.load(self.root, self.repo)
        self.assertEqual(launch.call_count, len(checks))
        self.assertEqual(saved["status"], "stalled")
        self.assertIn("Ürün testi: exit 1", saved["reason"])
        self.assertIn("Kullanıcı", saved["reason"])

    def tool_failures(self, turns):
        """Each turn: its tool error, None for a review that was answered, or RED for a check that kept the reviewer from being asked.

        An error after + follows an answered review of the same turn."""
        def attempt(root, repo, state, deadline):
            index = len(state["history"])
            if index == len(turns):
                raise KeyboardInterrupt
            text, receipt = turns[index], self.receipt("unverified")
            if text == "RED":
                receipt["failed_checks"] = [{"check_id": "a", "output_sha256": str(index), "message": "Testler: exit 1"}]
            elif text:
                error = assurance.ToolFailed("Independent Codex session failed: " + text.strip("+"))
                receipt.update(failures=[str(error)], tool_error={"message": str(error), "same": error.same},
                               reviewer_answered=text.startswith("+"))
            else:
                receipt["reviewer_answered"] = True
            return goal.evaluate_receipt(state, receipt, f"sürüm {index}")  # The agent changes files in every turn.
        output = StringIO()
        with patch.object(goal, "run_attempt", side_effect=attempt) as launch, patch.object(goal.time, "sleep"), redirect_stdout(output):
            goal.run(self.root, self.repo, self.state)
        return goal.load(self.root, self.repo), launch.call_count, output.getvalue()

    def test_the_same_tool_error_three_times_waits_for_the_user_and_says_it(self):
        saved, count, output = self.tool_failures([f"input_too_large, pid {number}" for number in range(5)])
        self.assertEqual((saved["status"], count, saved["attempt"]), ("blocked", 3, None))
        self.assertIn("input_too_large, pid 2", saved["reason"])
        self.assertIn("3 denemede aynı hatayı", saved["reason"])
        self.assertEqual(output.count("Denetçi oturumu hata verdi: Independent Codex session failed: input_too_large"), 3)
        # Started again by the user, it asks once more; the same error stops it at once.
        goal.recover(self.state, False)
        self.state["status"] = "paused"
        saved, count, _ = self.tool_failures([f"input_too_large, pid {number}" for number in range(5)])
        self.assertEqual((saved["status"], count), ("blocked", 1))

    def test_another_error_or_an_answer_in_between_starts_the_count_again(self):
        for between in ("model is overloaded", None, "+input_too_large"):
            with self.subTest(between=between):
                self.state.update(history=[], status="running", remaining_seconds=300)
                turns = ["input_too_large"] * 2 + [between, "input_too_large"]
                saved, count, _ = self.tool_failures(turns)
                self.assertEqual((saved["status"], count), ("interrupted", 5))
        self.state.update(history=[], status="running", remaining_seconds=300)
        self.assertEqual(self.tool_failures(["a", "b", "b", "b", "b"])[1], 4)

    def test_a_turn_that_never_asked_the_reviewer_neither_counts_nor_starts_again(self):
        saved, count, _ = self.tool_failures(["input_too_large", "RED"] * 6)
        self.assertEqual((saved["status"], count), ("blocked", 5))
        self.assertIn("3 denemede", saved["reason"])

    def test_without_trust_in_the_folder_neither_start_nor_resume_opens_a_session(self):
        definition = self.root / "definition.json"
        definition.write_text(json.dumps(self.spec), encoding="utf-8")
        for change in (patch.object(life, "ROOT", self.root), patch.object(life, "project", return_value=self.repo),
                       patch.object(goal, "approval", return_value="b" * 64), patch.object(goal, "goal_base", return_value="b" * 40)):
            self.enterContext(change)
        self.enterContext(patch.object(goal, "run_attempt", side_effect=AssertionError("session started")))
        said = self.enterContext(redirect_stderr(StringIO()))
        (self.codex_home / "config.toml").write_text("", encoding="utf-8")

        def refused(*args):
            said.truncate(0)
            with patch.object(sys, "argv", ["goal.py", *args]), self.assertRaises(SystemExit) as ended:
                goal.main()
            self.assertEqual(ended.exception.code, 1)
            self.assertIn("güven", said.getvalue())
        refused("start", "--goal-file", str(definition), "--minutes", "1", "--harness", "codex", "--executable", sys.executable)
        self.assertFalse(goal.state_path(self.root, self.repo).exists())  # The same command starts it once the folder is trusted.
        self.state["status"] = "paused"
        for options in ((), ("--harness", "codex")):
            self.state["harness"] = "claude" if options else "codex"
            goal.store(self.root, self.repo, self.state)
            refused("resume", *options)
            self.assertEqual(goal.load(self.root, self.repo), self.state)

    def test_the_worker_hears_only_the_last_attempt_but_every_open_finding(self):
        finding = {"criterion": "feature", "lens": "spec", "description": "OPEN_SINCE_THE_FIRST", "evidence": "app.txt", "kind": "finding"}
        rejected = {"request_sha256": "1" * 64, "response_sha256": "2" * 64, "version": self.version,
                    "finding_review": {"new": [finding], "prior": []}}
        self.state.update(prompt_format=4, history=[
            {"status": "unverified", "version": self.version, "failures": ["FIRST_FAILURE"], "review_feedback": rejected},
            {"status": "unverified", "version": self.version, "failures": ["SECOND_FAILURE"]},
            {"status": "unverified", "version": self.version, "failures": ["LAST_FAILURE"]}])
        prompt = goal.prompt_for(self.state)
        self.assertIn("LAST_FAILURE", prompt)
        self.assertNotIn("SECOND_FAILURE", prompt)
        self.assertNotIn("FIRST_FAILURE", prompt)
        self.assertIn("OPEN_SINCE_THE_FIRST", prompt.split("Open independent findings")[1])
        self.assertIn("SECOND_FAILURE", goal.prompt_for(self.state, legacy=True))  # An older controller's prompt is matched as it was.

    def test_uncertain_or_cancelled_start_cannot_relaunch_without_confirming_idle(self):
        definition = self.root / "definition.json"
        definition.write_text(json.dumps(self.spec), encoding="utf-8")
        for i, (status, code) in enumerate((("pending", 0), ("interrupted", 0), ("unverified", 130),
                                            ("unverified", -15), ("unverified", 0xC000013A))):
            with self.subTest(status=status, exit=code), ExitStack() as stack:
                stack.enter_context(patch.object(life, "ROOT", self.root))
                stack.enter_context(patch.object(life, "project", return_value=self.repo))
                stack.enter_context(patch.object(goal, "approval", return_value="b" * 64))
                stack.enter_context(patch.object(project_versions, "begin_work", return_value="d" * 40))
                stack.enter_context(patch.object(project_versions, "release"))
                stack.enter_context(patch.object(life, "git", return_value=("b" * 40).encode()))
                stack.enter_context(patch.object(life, "fingerprint", return_value=self.version))
                stack.enter_context(redirect_stderr(StringIO()))
                stack.enter_context(redirect_stdout(StringIO()))
                def launch(argv, **kwargs):
                    self.state = goal.load(self.root, self.repo)
                    first = child.call_count == 1
                    self.save_receipt(self.receipt(status if first else "verified", complete=not first),
                                      "session-%s-%s" % (i, child.call_count))
                    return subprocess.CompletedProcess(argv, code if first else 0)
                child = stack.enter_context(patch.object(goal.session_watch, "run", side_effect=launch))
                def cli(*args):
                    with patch.object(sys, "argv", ["goal.py", *args]):
                        goal.main()
                with self.assertRaises(SystemExit):
                    cli("start", "--goal-file", str(definition), "--minutes", "1",
                        "--harness", "codex", "--executable", sys.executable)
                self.assertEqual(goal.load(self.root, self.repo).get("status"), "interrupted")
                for command in ("resume", "abandon"):
                    with self.assertRaises(SystemExit):
                        cli(command)
                child.assert_called_once()
                cli("resume", "--confirm-idle", "--harness", "claude", "--executable", sys.executable)
                self.assertEqual(child.call_count, 2)
                resumed = goal.load(self.root, self.repo)
                self.assertEqual((resumed.get("harness"), resumed.get("status")), ("claude", "completed"))

    def test_late_interruption_or_duplicate_during_final_check_requires_idle_confirmation(self):
        for event, failed_check in (("interrupted", False), ("duplicate", False), ("interrupted", True)):
            with self.subTest(event=event, failed_check=failed_check), ExitStack() as stack:
                self.state.update(status="paused", history=[], remaining_seconds=60)
                stack.enter_context(patch.object(goal, "approval", return_value=self.state["approved_sha256"]))
                def launch(argv, **kwargs):
                    self.save_receipt(self.receipt(complete=True), "first")
                    return subprocess.CompletedProcess(argv, 0)
                def fingerprint(*args):
                    if event == "interrupted":
                        bound = self.receipt()["goal_binding"]
                        goal.receipt_locator(self.root, self.repo, bound).with_suffix(".interrupted").touch()
                    else:
                        self.save_receipt(self.receipt(complete=True), "late")
                    if failed_check:
                        raise ValueError("Version unavailable")
                    return self.version
                child = stack.enter_context(patch.object(goal.session_watch, "run", side_effect=launch))
                stack.enter_context(patch.object(life, "fingerprint", side_effect=fingerprint))
                result = goal.run(self.root, self.repo, self.state)
                child.assert_called_once()
                self.assertEqual((result.get("status"), result.get("history")), ("interrupted", []))
                with self.assertRaisesRegex(ValueError, "confirm-idle"):
                    goal.recover(result, False)

    def test_expired_budget_during_preflight_or_final_check_never_completes(self):
        for phase in ("preflight", "verification"):
            with self.subTest(phase=phase), ExitStack() as stack:
                now = [0]
                self.state.update(remaining_seconds=1, history=[], status="paused")
                stack.enter_context(patch.object(goal.time, "monotonic", side_effect=lambda: now[0]))
                def approval(*args):
                    if phase == "preflight":
                        now[0] = 2
                    return self.state["approved_sha256"]
                def fingerprint(*args):
                    now[0] = 2
                    return self.version
                def launch(argv, **kwargs):
                    self.save_receipt(self.receipt(complete=True), "budget-" + phase)
                    return subprocess.CompletedProcess(argv, 0)
                stack.enter_context(patch.object(goal, "approval", side_effect=approval))
                stack.enter_context(patch.object(life, "fingerprint", side_effect=fingerprint))
                child = stack.enter_context(patch.object(goal.session_watch, "run", side_effect=launch))
                state = goal.run(self.root, self.repo, self.state)
                self.assertEqual(child.call_count, int(phase == "verification"))
                self.assertEqual((state.get("status"), state.get("remaining_seconds"), state.get("history")),
                                 ("budget_exhausted", 0, []))

    def test_owner_goal_file_is_regular_without_arbitrary_scope_caps(self):
        file = self.root / "owner.json"
        file.write_text(json.dumps(self.spec), encoding="utf-8-sig")
        self.assertEqual(goal.read_definition(file, self.repo), self.spec)
        large = {"objective": "x" * 5001, "constraints": ["rule " + str(i) + "x" * 501 for i in range(13)],
                 "acceptance_criteria": {f"criterion{i}": "e" * 1001 for i in range(25)}}
        file.write_text(json.dumps(large), encoding="utf-8")
        self.assertEqual(goal.read_definition(file, self.repo), large)
        invalid = self.repo / "owner.json"
        invalid.write_text(json.dumps(self.spec), encoding="utf-8")
        with self.assertRaises(ValueError):
            goal.read_definition(invalid, self.repo)
        with self.assertRaises(ValueError):
            goal.read_definition(self.root, self.repo)
        if hasattr(os, "mkfifo"):
            fifo = self.root / "pipe"
            os.mkfifo(fifo)
            with self.assertRaises(ValueError):
                goal.read_definition(fifo, self.repo)

    def test_unchanged_goal_stalls(self):
        result, count = self.execute([False])
        self.assertEqual(count, goal.STALL_LIMIT)
        self.assertEqual(result.get("status"), "stalled")

    def test_pause_and_recovery_do_not_launch_another_process(self):
        goal.store(self.root, self.repo, self.state)
        life.save(goal.pause_path(self.root, self.repo), {"goal_id": self.state["goal_id"]})
        with patch.object(goal.session_watch, "run") as child:
            self.assertEqual(goal.run(self.root, self.repo, self.state).get("status"), "paused")
            child.assert_not_called()
        for status in ("interrupted", "blocked"):
            self.state["status"] = status
            with self.assertRaises(ValueError):
                goal.recover(self.state, False)
            goal.recover(self.state, True)
            self.assertEqual(self.state["status"], "paused")


class ReviewBudgetTests(unittest.TestCase):
    def test_review_budget_is_explicit_not_prompt_size_dependent(self):
        def launch(argv, **kwargs):
            self.assertIn("--output-last-message", argv)
            output_index = argv.index("--output-last-message") + 1
            self.assertGreater(len(argv), output_index)
            result = Path(argv[output_index])
            result.write_text('{"new":"evidence"}', encoding="utf-8")
            return subprocess.CompletedProcess(argv, 0, b"", b"")
        with patch.object(assurance.subprocess, "run", side_effect=launch) as child:
            for prompt, budget in (("x", None), ("x" * 17000, None), ("x", 9000)):
                self.assertEqual(assurance.codex_call(Path("codex"), prompt,
                                 assurance.string_schema(["new"]), timeout=budget), {"new": "evidence"})
                child.assert_called()
                self.assertIn("timeout", child.call_args.kwargs)
                self.assertEqual(child.call_args.kwargs["timeout"], budget)
                self.assertTrue(child.call_args.args, "Expected a subprocess command")
                self.assertIn("read-only", child.call_args.args[0])
            self.assertEqual(child.call_count, 3)

    def test_explicit_timeout_cannot_accept_partial_evidence_or_retry(self):
        def launch(argv, **kwargs):
            self.assertIn("--output-last-message", argv)
            output_index = argv.index("--output-last-message") + 1
            self.assertGreater(len(argv), output_index)
            self.assertIn("timeout", kwargs)
            Path(argv[output_index]).write_text('{"new":"partial"}')
            raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
        with patch.object(assurance.subprocess, "run", side_effect=launch) as child:
            with self.assertRaisesRegex(ValueError, "timed out"):
                assurance.codex_call(Path("codex"), "x" * 17000, assurance.string_schema(["new"]), timeout=9000)
            child.assert_called_once()
            self.assertEqual(child.call_args.kwargs.get("timeout"), 9000)

    def test_nonzero_exit_does_not_retry(self):
        with patch.object(assurance.subprocess, "run",
                          return_value=subprocess.CompletedProcess(["codex"], 1, b"", b"")) as child:
            with self.assertRaises(ValueError):
                assurance.codex_call(Path("codex"), "x", assurance.string_schema(["new"]))
            child.assert_called_once()

    def test_independent_goal_results_separate_from_project_acceptance(self):
        goal_criteria = {"whole": "The whole goal is complete"}
        project_criteria = {"scope": "No unrelated changes"}
        request = assurance.bind_acceptance({"required": ["independent"], "project": "/fixture",
                    "goal_review": {"acceptance_criteria": goal_criteria}}, {"acceptance_criteria": project_criteria})
        result = {"verdict": "pass", "evidence": {"independent": "fixture"}, "findings": "",
                  "acceptance_results": {"scope": {"status": "pass", "evidence": "diff"}},
                  "goal_results": {"whole": {"status": "fail", "evidence": "missing work"}}}
        with patch.object(assurance, "codex_call", return_value=result) as call:
            actual = assurance.codex_review(Path("codex"), request, "bound")
            self.assertEqual(actual.get("goal_results"), result["goal_results"])
            call.assert_called()
            self.assertGreaterEqual(len(call.call_args.args), 3)
            self.assertIn("goal_results", call.call_args.args[2].get("required", []))
        missing = {key: value for key, value in result.items() if key != "goal_results"}
        with patch.object(assurance, "codex_call", return_value=missing), self.assertRaises(ValueError):
            assurance.codex_review(Path("codex"), request, "bound")


if __name__ == "__main__":
    unittest.main()
