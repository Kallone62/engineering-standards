"""Each role gets its own context, and the orchestrator is asked after every job."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import goal
import goal_roles
from goal_roles import JOB, ROLE_ENV
from hook_runtime import NAMES, dispatch
import project_angle_review
from project_inputs import setup_definition
import project_orchestrator
import project_research
import project_runtime
import project_words_review
from project_orchestrator import record_path
from project_plan import queue_rows, registry
from project_repairs import definition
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

    def carries(self, text, *roles):
        """Exactly the questions of these roles."""
        self.assertEqual({key for key, _, question in goal_roles.QUESTIONS if question in text},
                         {key for role in roles for key in goal_roles.asked(role)})

    def research_prompt(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(project_research, "decision_rows", return_value=[]), \
                patch.object(project_research, "note_limit", return_value=False), patch("builtins.print"), \
                patch.object(project_research, "session", return_value={"not": ""}) as session, self.assertRaises(ValueError):
            project_research.gather(Path(folder), Path(folder), {}, {"claude": ""}, time.monotonic() + 60, None, [])
        return session.call_args.args[2]

    def test_every_role_is_asked_its_own_questions_and_nobody_elses(self):
        job = {"objective": "is", "constraints": [], "acceptance_criteria": {"a": "b", **goal_roles.asked(goal_roles.REVIEWER)}}
        worker = goal.prompt_for({"role": JOB, "spec": job, "history": [], "attempt": "a", "prompt_format": 4})
        self.carries(goal_roles.JOB_INSTRUCTIONS, goal_roles.WORKER)
        self.carries(worker, goal_roles.WORKER, goal_roles.REVIEWER)  # It knows what its work will be looked at with.
        self.carries(self.research_prompt(), goal_roles.RESEARCHER)
        self.carries(project_angle_review.SYSTEM, goal_roles.ANGLE_REVIEWER)
        self.carries(project_words_review.SYSTEM, goal_roles.WORDS_REVIEWER)
        planner, reviewer = self.sides(setup_definition("revise", "geri.md", research=True, writes=True))
        self.carries(planner, goal_roles.PLANNER)
        self.carries(reviewer, goal_roles.PLAN_REVIEWER)
        for told in (project_orchestrator.SYSTEM, project_orchestrator.UNREVIEWED_SYSTEM):
            self.assertEqual(self.told(told), set())  # The direction of the plan is no question of every wake-up.
        for reviewed in (True, False):
            self.carries(project_orchestrator.instructions(reviewed, direction=True), goal_roles.ORCHESTRATOR)
        self.assertNotIn("harita_yeter", goal_roles.asked(goal_roles.PLANNER, ("harita_yeter",)))

    def told(self, text):
        return {key for key, _, question in goal_roles.QUESTIONS if question in text}

    def sides(self, spec):
        """What the planning session is told, and what its reviewer reads of the same goal."""
        state = {"role": None, "desk": {}, "spec": spec, "history": [], "attempt": "a", "prompt_format": 4}
        before = json.dumps(spec)
        planner = goal.prompt_for(state)
        self.assertEqual(json.dumps(spec), before)
        return planner, "\n".join([*goal_roles.constraints_for(state, reviewer=True), *spec["acceptance_criteria"].values()])

    def test_a_goal_the_user_started_alone_is_told_whole(self):
        spec = {"objective": "x", "constraints": ["Bağımsız inceleme: a", "Planlayana: b"], "acceptance_criteria": {"a": "b"}}
        state = {"spec": spec, "history": [], "attempt": "a", "prompt_format": 4}
        self.assertIn("Bağımsız inceleme: a", goal.prompt_for(state))
        self.assertEqual(goal_roles.constraints_for(state, reviewer=True), spec["constraints"])

    def test_the_map_is_spoken_of_only_when_there_is_one(self):
        told = "harita sorusunun cevabı hayırsa neyin eksik kaldığını PLAN.md'ye düz cümleyle yaz"
        for research in (True, False):
            planner = self.sides(setup_definition("init", None, research=research))[0]
            self.assertEqual(told in planner, research)
            self.assertNotIn("harita sorusu", self.sides(setup_definition("init", None, research=research))[1])
            self.assertEqual("harita sorusu" in planner or "Haritayı" in planner, research)

    def test_only_the_planner_is_told_what_the_answer_about_a_reaction_leads_to(self):
        planner, reviewer = self.sides(setup_definition("revise", "geri.md", writes=True))
        self.assertIn("tepki sorusunun cevabı hayırsa eksik sözü belgeye ekle", planner)
        self.assertNotIn("tepki sorusu", reviewer)

    def test_a_role_without_questions_adds_no_empty_constraint(self):
        with patch.object(goal_roles, "QUESTIONS", ()):
            self.assertEqual(goal_roles.as_constraint(goal_roles.PLANNER), [])
            self.assertEqual(len(setup_definition("init", None)["constraints"]), 1)

    def test_the_planner_and_the_plans_reviewer_are_asked_only_what_this_turn_has(self):
        always = {"tek_basina_anlasilir", "is_tam_parca", "araclar_yeter"}
        for action, options, planner, reviewer in (
                ("init", {}, set(), set()),  # Without research there is no map to ask about.
                ("init", {"research": True}, {"harita_yeter"}, {"kaynak_ulasti"}),
                ("revise", {}, {"yalniz_etkilenen"}, set()),
                ("revise", {"writes": True}, {"yalniz_etkilenen", "tepki_listede"}, set())):
            with self.subTest(action=action, **options):
                first, second = self.sides(setup_definition(action, "geri.md", **options))
                self.assertEqual(self.told(first), always | planner)
                self.assertEqual(self.told(second), {"tek_basina_anlasilir"} | reviewer)

    def test_a_question_without_a_passing_yes_is_no_criterion(self):
        # "Is there anything that keeps you from trusting it?" passed as a criterion would accept work for its fault.
        self.assertEqual(set(goal_roles.asked(goal_roles.REVIEWER)), {"okunur_kod", "ekran_son_haliyle", "surum_farki"})
        self.assertEqual(set(goal_roles.asked(goal_roles.REVIEWER_VIEW)),
                         {"bagimsiz_kanit", "karara_uymayan", "gercek_zarar", "yeniden_kullanilir", "guveni_bozan"})
        self.assertIn("ret eşiğini geçiyorsa", goal_roles.heard(goal_roles.REVIEWER_VIEW))

    def test_each_role_is_told_where_its_answer_goes_and_a_role_without_questions_nothing(self):
        self.assertIn("düzeltemediğini not alanına yaz:", goal_roles.heard(goal_roles.RESEARCHER))
        self.assertIn("düzeltemediğini kaydına yaz:", goal_roles.heard(goal_roles.WORKER))
        planner = goal_roles.heard(goal_roles.PLANNER)
        self.assertIn("cevabı hayır olan yeri planda düzelt:", planner)
        # The worker meets the reviewer's question as a criterion, not as one it answers itself.
        self.assertNotIn("okunur_kod", goal_roles.asked(goal_roles.WORKER))
        with patch.object(goal_roles, "QUESTIONS", ()):
            self.assertEqual({goal_roles.heard(role) for role in goal_roles.TOLD}, {""})

    def test_one_new_line_reaches_every_role(self):
        code = '''if True:
            import sys, types
            from pathlib import Path
            folder = Path(sys.argv[1])
            sys.path.insert(0, str(folder))
            text = (folder / "goal_roles.py").read_text(encoding="utf-8")
            start = "QUESTIONS = (\\n"
            assert text.count(start) == 1
            line = '    ("yeni", (PLANNER, ORCHESTRATOR, RESEARCHER, WORKER, REVIEWER, ANGLE_REVIEWER, REVIEWER_VIEW, PLAN_REVIEWER), "Yeni soru mu?"),\\n'
            roles = sys.modules["goal_roles"] = types.ModuleType("goal_roles")
            roles.__file__ = str(folder / "goal_roles.py")
            exec(compile(text.replace(start, start + line), roles.__file__, "exec"), vars(roles))
            import project_angle_review, project_inputs, project_orchestrator
            told = [roles.JOB_INSTRUCTIONS, project_orchestrator.SYSTEM, project_orchestrator.UNREVIEWED_SYSTEM, project_angle_review.SYSTEM,
                    *project_inputs.setup_definition("init", None)["constraints"][1:], roles.heard(roles.REVIEWER_VIEW), roles.heard(roles.RESEARCHER), roles.asked(roles.REVIEWER)["yeni"]]
            print(sum("Yeni soru mu?" in text for text in told), len(told))
        '''
        done = subprocess.run([sys.executable, "-B", "-c", code, str(Path(goal_roles.__file__).parent)], capture_output=True, text=True)
        self.assertEqual(done.stdout.split(), ["9", "9"], done.stderr)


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

    def test_a_job_and_an_audit_are_looked_at_with_the_questions_that_fit_them(self):
        self.install_plan()
        rows, view = queue_rows(self.repo)[0], set(goal_roles.asked(goal_roles.REVIEWER_VIEW))
        screen = {**rows[PRODUCT], "ekran": True, "sozler": [[DECISION, None]]}
        for row, criteria, looked in ((rows[PRODUCT], {"okunur_kod"}, view - {"karara_uymayan"}),
                                      (screen, {"okunur_kod", "ekran_son_haliyle"}, view - {"karara_uymayan"}),
                                      (rows[MIDDLE], set(), view - {"karara_uymayan"}), (rows[FINAL], set(), view)):
            with self.subTest(row["id"], screen="ekran" in row):
                spec = definition(self.repo, row, LOCATIONS)
                self.assertEqual({key for key in goal_roles.asked(goal_roles.REVIEWER) if key in spec["acceptance_criteria"]}, criteria)
                given = [text for text in spec["constraints"] if text.startswith(goal_roles.REVIEWER_ONLY)]
                self.assertEqual({key for key, _, text in goal_roles.QUESTIONS if any(text in item for item in given)}, looked)
                self.assertNotIn(goal_roles.asked(goal_roles.REVIEWER_VIEW)["guveni_bozan"], json.dumps(
                    [text for text in spec["constraints"] if text not in given], ensure_ascii=False))
                state = {"role": JOB if criteria else None, "desk": {}, "spec": spec, "history": [], "attempt": "a", "prompt_format": 4}
                self.assertLessEqual(set(given), set(goal_roles.constraints_for(state, reviewer=True)))
                self.assertNotIn(goal_roles.REVIEWER_ONLY, goal.prompt_for(state))
                if not criteria:  # Whoever does an audit is not told what its own reviewer looks for.
                    self.assertFalse({key for key, _, text in goal_roles.QUESTIONS if text in goal.prompt_for(state)})
                self.assertEqual(any("ekran_son_haliyle ölçütünde de aynısı geçerlidir" in text for text in given), "ekran" in row)
                with patch.object(goal_roles, "QUESTIONS", ()):
                    self.assertTrue(all(definition(self.repo, row, LOCATIONS)["constraints"]))
                if criteria:  # The maker knows its criteria and its own questions, not what the reviewer looks for besides.
                    prompt = goal.prompt_for({"role": JOB, "spec": spec, "history": [], "attempt": "a", "prompt_format": 4})
                    self.assertEqual({key for key, _, text in goal_roles.QUESTIONS if text in prompt},
                                     criteria | set(goal_roles.asked(goal_roles.WORKER)))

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
        self.wake.side_effect = lambda agent, path, text, timeout, **_: {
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
        self.assertEqual({call.kwargs["project"] for call in self.wake.call_args_list}, {self.repo})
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
        self.wake.side_effect = lambda agent, path, text, timeout, **_: {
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
        state["uyanis"] = {"is": PRODUCT, "sorular": []}
        project_orchestrator.consult(self.repo, rows, state, ("claude", "opus"), "x", goal.time.monotonic() + 9000)
        self.assertEqual(self.wake.call_args.args[3], 600)

    def test_every_third_answered_wake_up_is_asked_whether_the_plan_still_leads_there(self):
        self.install_plan()
        rows, state = queue_rows(self.repo)[0], load(self.root, self.repo)
        question, good = goal_roles.asked(goal_roles.ORCHESTRATOR)["plan_amaca_gider"], {"plan": "surdur", "siradaki": [], "neden": "x"}
        silent = ValueError("yanıt yok")
        for number, (answer, asked) in enumerate((
                (good, False), (silent, False), (good, False),  # The one without an answer does not count.
                (KeyboardInterrupt(), True), (silent, True), (good, True),  # The question waits until it is answered.
                (good, False), (good, False), (good, True), (good, False))):
            state = json.loads(json.dumps({**state, "uyanis": {"is": PRODUCT, "sorular": []}}))  # As the next run reads it.
            self.wake.side_effect = [answer]
            with self.subTest(number):
                if isinstance(answer, KeyboardInterrupt):
                    with self.assertRaises(KeyboardInterrupt):
                        project_orchestrator.consult(self.repo, rows, state, ("claude", "opus"), "x", goal.time.monotonic() + 9)
                else:
                    project_orchestrator.consult(self.repo, rows, state, ("claude", "opus"), "x", goal.time.monotonic() + 9)
                self.assertEqual(question in self.wake.call_args.kwargs["system"], asked)

    def test_a_spoiled_count_starts_again(self):
        self.install_plan()
        rows, state = queue_rows(self.repo)[0], load(self.root, self.repo)
        for spoiled in ("2", "x", None, [1], -5, 2.5, True):
            state.update(yon_sayaci=spoiled, uyanis={"is": PRODUCT, "sorular": []})
            with self.subTest(spoiled):
                project_orchestrator.consult(self.repo, rows, state, ("claude", "opus"), "x", goal.time.monotonic() + 9)
                self.assertEqual((self.wake.call_args.kwargs["system"], state["yon_sayaci"]), (project_orchestrator.SYSTEM, 1))

    def test_the_question_about_the_plan_comes_with_the_decisions_it_is_measured_by(self):
        self.install_plan()
        rows, state = queue_rows(self.repo)[0], load(self.root, self.repo)
        other = {"path": "baska.md", "sha256": "x"}
        self.write("baska.md", "Rengi koyu olsun.\n")
        rows[PRODUCT]["karar_atiflari"] = [DECISION]
        every = [*project_orchestrator.decision_rows(self.repo, verify=False), other]
        self.enterContext(patch.object(project_orchestrator, "decision_rows", return_value=every))
        for count, shown in ((0, False), (2, True)):
            state.update(yon_sayaci=count, uyanis={"is": PRODUCT, "sorular": []})
            project_orchestrator.consult(self.repo, rows, state, ("claude", "opus"), "x", goal.time.monotonic() + 9)
            text = self.wake.call_args.args[2]
            self.assertEqual(f"[{DECISION}]\nÜrün özet göstersin." in text, shown)
            self.assertEqual("[baska.md]\nRengi koyu olsun." in text, shown)  # Also those this job does not cite.
            self.assertNotIn("Denetçinin sorusu", text)

    def test_wake_up_may_read_the_project_but_not_write_run_or_browse(self):
        self.doCleanups()  # Use the real call instead of the shared stand-in.
        answer = {"plan": "surdur", "siradaki": [], "neden": "x"}
        done = subprocess.CompletedProcess([], 0, json.dumps({"structured_output": answer}).encode(), b"")
        with patch.object(project_orchestrator.subprocess, "run", return_value=done) as run:
            self.assertEqual(project_orchestrator.ask(("claude", "opus"), "claude", "Plan", 5, project=self.repo), answer)
        argv = run.call_args.args[0]
        self.assertEqual(argv[argv.index("--tools") + 1], "Read,Grep,Glob")
        self.assertEqual(argv[argv.index("--add-dir") + 1], str(self.repo))
        self.assertNotIn("--allowedTools", argv)
        self.assertLessEqual({"--restricted", "--strict-mcp-config", "--disable-slash-commands"}, set(argv))
        self.assertEqual(json.loads(argv[argv.index("--settings") + 1]), {"disableAllHooks": True})
        self.assertNotIn("Plan", argv)
        self.assertFalse(Path(run.call_args.kwargs["cwd"]).is_relative_to(self.repo))
        # It is told that the files can be read; nothing makes looking at them its task.
        said = f"Plan\n\nProje dosyaları okunabilir durumda: {self.repo}"
        self.assertEqual(run.call_args.kwargs["input"].decode(), said)
        self.assertNotIn("proje dosya", project_orchestrator.SYSTEM.casefold())
        with patch.object(project_orchestrator.assurance, "codex_call", return_value=answer) as call:
            self.assertEqual(project_orchestrator.ask(("codex", "m"), "codex", "Plan", 5, project=self.repo), answer)
        self.assertEqual(call.call_args.args[1], project_orchestrator.SYSTEM + "\n\n" + said)
        self.assertEqual(call.call_args.kwargs, {"timeout": 5, "tools": "read"})
