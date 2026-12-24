"""Each role gets its own context, and the orchestrator is asked after every job."""
import json
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

import goal
import goal_roles
from goal_roles import JOB, ROLE_ENV
from hook_runtime import NAMES, dispatch
from project_inputs import setup_definition
import project_orchestrator
import project_research
import project_runtime
from project_orchestrator import record_path
from project_plan import queue_rows, registry
from project_runtime import load, snapshot
from review_findings import open_findings
import test_hooks
import test_project
from test_project import DECISION, FINAL, LOCATIONS, MIDDLE, PRODUCT, SECOND

ASK = "Bunu böyle düşünmüş, ama şöyle mi yapmak istiyorduk?"
QUESTION = {"criterion": "scope", "lens": "spec", "description": ASK, "evidence": "kayıt", "kind": "question"}


def only_own_tests(cls):
    """Reuse the fixtures of another suite without repeating its tests."""
    for name in dir(cls):
        if name.startswith("test_") and name not in vars(cls):
            setattr(cls, name, None)
    return cls


@only_own_tests
class RoleContext(test_hooks.HookTests):
    def test_session_start_depends_on_the_role(self):
        self.install()
        full = {}
        for role in ("", JOB):
            for harness in ("claude", "codex", "antigravity"):
                with self.subTest(role=role, harness=harness), patch.dict(os.environ, {ROLE_ENV: role}):
                    text = json.dumps(dispatch(harness, "SessionStart", {}, self.root), ensure_ascii=False)
                    self.assertIn("# " + NAMES[-1], text)
                    if role == JOB:
                        self.assertFalse(any(name in text for name in NAMES[:2]))
                        self.assertNotIn("--scoped-rules", text)
                    elif harness != "antigravity":
                        self.assertTrue(all("# " + name in text for name in NAMES))

    def test_antigravity_follows_the_role(self):
        self.install()
        with patch.dict(os.environ, {ROLE_ENV: ""}):
            self.assertIn("# " + NAMES[0], goal_roles.antigravity_context(self.root))
        with patch.dict(os.environ, {ROLE_ENV: JOB}):
            self.assertEqual(goal_roles.antigravity_context(self.root), "")

    def test_every_project_engine_reviewer_gets_only_the_short_rules(self):
        standards = {name: "metin " + name for name in NAMES}
        short = {NAMES[-1]: standards[NAMES[-1]]}
        for native in ({"role": JOB, "desk": {"kayit": "is.md"}}, {"role": None, "desk": {}}):  # A job; setup or an audit.
            self.assertEqual(goal_roles.review_standards(standards, native), short)
        for native in (None, {"role": None}):  # The user's own conversation; a goal the user started alone.
            self.assertEqual(goal_roles.review_standards(standards, native), standards)


class RoleQuestions(unittest.TestCase):
    def test_every_question_has_an_identity_of_its_own_and_known_roles(self):
        names = [key for key, _, _ in goal_roles.QUESTIONS]
        self.assertEqual(len(names), len(set(names)))
        for key, roles, text in goal_roles.QUESTIONS:
            self.assertRegex(key, r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")  # The reviewer's become acceptance criteria.
            self.assertTrue(roles and set(roles) <= goal_roles.TOLD.keys() | {goal_roles.REVIEWER}, key)
            self.assertTrue(text.endswith("?"))

    def test_the_planner_is_asked_about_the_map_only_when_there_is_one(self):
        own = goal_roles.asked(goal_roles.PLANNER)
        for research in (True, False):
            said = setup_definition("init", None, research=research)["constraints"][0]
            self.assertEqual({key for key, _, text in goal_roles.QUESTIONS if text in said},
                             own.keys() if research else own.keys() - {"harita_yeter"})


@only_own_tests
class Orchestrated(test_project.ProjectRun):
    def collect(self, state, attempt=None):
        """Run the queue and keep what each agent was given."""
        given = {}

        def record(root, repo, native, deadline):
            native.setdefault("prompt_format", 4)
            given.setdefault(native["spec"]["objective"], []).append(
                (native.get("role"), goal.prompt_for({**native, "attempt": "a"})))
            return (attempt or self.attempt)(root, repo, native, deadline)

        with patch.object(project_runtime, "approve_product"):
            result = self.run_queue(state, record)
        return result, given

    def test_job_agent_sees_its_contract_and_audits_keep_the_whole_view(self):
        result, given = self.collect(self.install_plan())
        self.assertEqual(result["status"], "ready")
        role, prompt = given[PRODUCT][0]
        self.assertEqual(role, JOB)
        self.assertIn("İlgili davranışı gözle.", prompt)
        self.assertIn(record_path(LOCATIONS, PRODUCT), prompt)
        self.assertEqual(prompt.count(project_orchestrator.RECORD), 1)
        for text in ("Bağımsız inceleme:", "inspect project decision", LOCATIONS["devir_bolumu"]):
            self.assertNotIn(text, prompt)
        for audit in (MIDDLE, FINAL):
            role, prompt = given[audit][0]
            self.assertIsNone(role)
            self.assertIn("inspect project decision", prompt)

    def test_role_reaches_the_agents_hooks_and_the_receipt_accepts_its_prompt(self):
        state = {"status": "running", "attempt": "a" * 64, "harness": "codex", "approved_sha256": "b" * 64,
                 "goal_id": "c" * 64, "spec_sha256": "d" * 64, "prompt_format": 4, "history": [], "role": JOB,
                 "spec": {"objective": "is", "constraints": ["x"], "acceptance_criteria": {"a": "b"}}}
        with patch.object(goal, "load", return_value=state), patch.object(
                goal, "approval", return_value="b" * 64), patch.dict(os.environ, {goal.ENV: "a" * 64}):
            self.assertIsNotNone(goal.binding(self.root, self.repo, "codex", goal.prompt_for(state)))
            self.assertIsNone(goal.binding(self.root, self.repo, "codex", goal.prompt_for({**state, "role": None})))
        for role, expected in ((JOB, JOB), (None, "")):
            with patch.object(goal.session_watch, "run", side_effect=PermissionError) as run, patch.object(
                    goal, "native_path", return_value=Path("codex")), patch.object(
                    goal, "approval", return_value="b" * 64), self.assertRaises(PermissionError):
                goal.run_attempt(self.root, self.repo, {**state, "role": role, "executable": "codex"},
                                 goal.time.monotonic() + 9)
            self.assertEqual(run.call_args.kwargs["env"][ROLE_ENV], expected)

    def test_orchestrator_reads_the_record_and_chooses_the_next_job(self):
        state = self.install_plan(second=True)
        rows = registry(self.repo)["sira"]
        self.assertEqual([row["id"] for row in rows][:2], [PRODUCT, SECOND])
        self.wake.side_effect = lambda agent, path, text, timeout: {
            "plan": "surdur", "siradaki": ["uydurma", MIDDLE, SECOND], "neden": "Sıra belli."}

        def attempt(root, repo, native, deadline):
            if native["spec"]["objective"] == PRODUCT:
                self.write(record_path(LOCATIONS, PRODUCT), "Boş özet için ayrı ileti seçtim." + "x" * 9000)
            return self.attempt(root, repo, native, deadline)

        result, given = self.collect(state, attempt)
        self.assertEqual((result["status"], list(given)), ("ready", [PRODUCT, SECOND, MIDDLE, FINAL]))
        texts = [call.args[2] for call in self.wake.call_args_list]
        self.assertIn("x" * 9000, texts[0])  # A long record travels whole.
        self.assertEqual(len(texts), 3)  # Nothing is left to decide after the final audit.
        self.assertIn("Boş özet için ayrı ileti seçtim.", texts[0])
        self.assertNotIn("Ürün özet göstersin.", texts[0])
        self.assertEqual(self.wake.call_args.args[0], ("codex", "gpt-6.3-astra"))
        answers = snapshot(self.repo, load(self.root, self.repo))["orkestrator_kararlari"]
        self.assertEqual([(row["is"], row["siradaki"]) for row in answers][0], (PRODUCT, [MIDDLE, SECOND]))

    def test_chosen_order_wins_over_the_written_order(self):
        rows = {"a": {}, "b": {}, "c": {}}
        state = {"findings": [], "siradaki": ["c", "yok"]}
        self.assertEqual(list(project_orchestrator.preferred(rows, state)), ["c", "a", "b"])
        state["findings"] = [{"durum": "acik"}]
        self.assertEqual(list(project_orchestrator.preferred(rows, state)), ["a", "b", "c"])

    def test_reviewer_question_goes_to_the_orchestrator_and_not_to_the_worker(self):
        state, plans = self.install_plan(), []
        self.wake.side_effect = lambda agent, path, text, timeout: {
            "plan": "duzelt" if ASK in text else "surdur", "siradaki": [], "neden": "Karar başka."}

        def attempt(root, repo, native, deadline):
            objective = native["spec"]["objective"]
            if self.is_setup_attempt(native):
                plans.append(objective)
            return self.receipt(native, finding=QUESTION if objective == PRODUCT and not plans else None)

        result, given = self.collect(state, attempt)
        self.assertEqual((result["status"], len(plans)), ("ready", 1))
        self.assertIn(ASK, plans[0])
        self.assertIn(record_path(LOCATIONS, PRODUCT), plans[0])
        first = self.wake.call_args_list[0].args[2]
        self.assertIn(ASK, first)
        self.assertIn(f"[{DECISION}]\nÜrün özet göstersin.", first)
        self.assertEqual(load(self.root, self.repo)["findings"], [])

        row = {"status": "unverified", "version": "v", "results": {}, "review_feedback": {
            "version": "v", "verdict": "fail", "findings": "Test eksik", "finding_review": {"new": [QUESTION], "prior": []}}}
        self.assertEqual([item["description"] for item in open_findings([row])], ["Test eksik"])
        self.assertEqual(goal.review_obstacle(row, []), [("scope", "spec", "Test eksik")])
        prompt = goal.prompt_for({"history": [row], "prompt_format": 4, "attempt": "a", "role": JOB, "spec": {
            "objective": "is", "constraints": [], "acceptance_criteria": {}}})
        self.assertIn("Test eksik", prompt)
        self.assertNotIn(ASK, prompt)

    def test_interrupted_wake_up_is_asked_again_and_a_silent_one_never_loses_a_question(self):
        state = self.install_plan()
        self.wake.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.run_queue(state)
        state = load(self.root, self.repo)
        self.assertEqual(state["uyanis"], {"is": PRODUCT, "sorular": [], "deneme": 1})
        self.wake.side_effect = ValueError("yanıt yok")
        self.assertEqual(self.run_queue(state)["status"], "ready")
        rows = queue_rows(self.repo)[0]
        for questions, plan in (([], "surdur"), ([ASK], "duzelt")):
            state["uyanis"] = {"is": PRODUCT, "sorular": questions}
            answer = project_orchestrator.consult(self.repo, rows, state, ("claude", "opus"), "x",
                                                  goal.time.monotonic() + 9)
            self.assertEqual(answer["plan"], plan)

    def test_wake_up_runs_without_tools_hooks_or_project_files(self):
        self.doCleanups()  # Use the real call instead of the shared stand-in.
        answer = {"plan": "surdur", "siradaki": [], "neden": "x"}
        done = subprocess.CompletedProcess([], 0, json.dumps({"structured_output": answer}).encode(), b"")
        with patch.object(project_orchestrator.subprocess, "run", return_value=done) as run:
            self.assertEqual(project_orchestrator.ask(("claude", "opus"), "claude", "Plan", 5), answer)
        argv = run.call_args.args[0]
        self.assertEqual(argv[argv.index("--tools") + 1], "")
        self.assertEqual(json.loads(argv[argv.index("--settings") + 1]), {"disableAllHooks": True})
        self.assertNotIn("Plan", argv)
        self.assertFalse(Path(run.call_args.kwargs["cwd"]).is_relative_to(self.repo))
        with patch.object(project_orchestrator.assurance, "codex_call", return_value=answer) as call:
            self.assertEqual(project_orchestrator.ask(("codex", "m"), "codex", "Plan", 5), answer)
        self.assertTrue(call.call_args.args[1].endswith("Plan"))
