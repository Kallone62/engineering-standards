"""The product grows in rounds: the owner sees a prototype first and the queue waits for that look."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import time
import unittest
from unittest.mock import patch

import goal
import goal_roles
import project
import workers
import project_runtime
from project_inputs import RUNTIME, setup_definition, write_json
from project_plan import LIGHT_AGENTS, STRONG_AGENTS, registry, round_summary
from project_runtime import load
import test_project
from test_project import FINAL, MIDDLE, PRODUCT, QUESTIONS, SECOND
from test_project_roles import only_own_tests

ASK = "Yön doğru mu"


@only_own_tests
class Rounds(test_project.ProjectRun):
    def rounds(self, targets=(SECOND, MIDDLE, FINAL), blocking=True, answer=None, marked=(PRODUCT,)):
        rows = self.make_plan(second=True)
        for row in rows:
            row.pop("gosterim", None)
            if row["id"] in marked:
                row["gosterim"] = ASK
        self.set_rows(rows)
        write_json(self.repo, QUESTIONS, [{"id": ASK, "engelleyici": blocking, "hedefler": list(targets),
                                                 "soru": "Özeti aç ve yerine bak.", "secenekler": {
            "Devam": "Kalan turlar bu yönde sürer.", "Değişsin": "Plan geri bildirime göre yenilenir."}, "yanit": answer}])

    def start(self):
        with patch.object(self, "make_plan"):  # Keep the plan written by rounds().
            return self.install_plan()

    def rejected(self, message):
        with self.assertRaisesRegex(ValueError, message):
            self.start()

    def test_plan_without_a_prototype_or_its_waiting_question_is_rejected(self):
        self.rounds(marked=())
        self.rejected("ilk tur prototiple bitmeli")
        self.rounds(marked=(FINAL,))
        self.rejected("engelleyici bir sorunun kimliği")
        self.rounds(blocking=False)
        self.rejected("engelleyici bir sorunun kimliği")
        self.rounds(targets=(SECOND, FINAL))
        self.rejected("Eksik hedefler: " + MIDDLE)

    def test_question_must_tell_the_owner_how_to_look(self):
        self.rounds()
        rows = test_project.read_json(self.repo, QUESTIONS)
        write_json(self.repo, QUESTIONS, [{**rows[0], "soru": " "}])
        self.rejected("nasıl açacağını")

    def test_agent_sees_the_rule_during_setup_and_older_plans_keep_running(self):
        self.rounds(marked=())
        state = load(self.root, self.repo)
        errors = StringIO()
        with redirect_stderr(errors), redirect_stdout(StringIO()):
            self.assertEqual(project.check_command(self.repo, True, {**state, "setup": {"action": "init"}}), 1)
            self.assertIn("ilk tur prototiple bitmeli", errors.getvalue())
            self.assertEqual(project.check_command(self.repo, True, state), 0)

    def test_queue_shows_the_prototype_and_waits_for_the_owner(self):
        self.rounds()
        result = self.run_queue(self.start())
        self.assertEqual(result["status"], "owner_question")
        self.assertEqual([name for name, _ in self.calls], [PRODUCT])
        shown = round_summary(self.repo, load(self.root, self.repo))
        for text in (PRODUCT, "Özeti aç ve yerine bak.", "Kalan turlar bu yönde sürer", QUESTIONS, "project.py run", "--feedback-text"):
            self.assertIn(text, shown)
        self.assertEqual(self.run_queue(load(self.root, self.repo))["status"], "owner_question")
        self.assertEqual(len(self.calls), 1)
        self.rounds_answer("Devam")
        self.assertEqual(round_summary(self.repo, load(self.root, self.repo)), "")
        self.assertEqual(self.run_queue(load(self.root, self.repo))["status"], "ready")
        self.assertEqual([name for name, _ in self.calls], [PRODUCT, SECOND, MIDDLE, FINAL])

    def rounds_answer(self, answer):
        rows = test_project.read_json(self.repo, QUESTIONS)
        write_json(self.repo, QUESTIONS, [{**rows[0], "yanit": answer}])

    def test_owner_feedback_after_the_look_opens_a_new_plan(self):
        self.rounds()
        self.run_queue(self.start())
        self.calls.clear()

        def attempt(root, repo, native, deadline):
            if self.is_setup_attempt(native):
                self.assertIn("geri bildirimini uygula", native["spec"]["objective"])
                rows = registry(repo)["sira"]
                rows[1]["karar_atiflari"].append(next(
                    row["path"] for row in registry(repo)["kararlar"] if row["path"] != test_project.DECISION))
                self.set_rows(rows)
                self.rounds_answer("Değişsin")
            return self.attempt(root, repo, native, deadline)

        args = project.parser().parse_args(["revise", "--feedback-text", "Koyu olsun.", "--minutes", "1"])
        output = StringIO()
        with patch.object(goal, "run_attempt", side_effect=attempt), redirect_stdout(output), \
                patch.object(project_runtime, "approve_product"):
            self.assertEqual(project.execute(self.root, self.repo, args, time.monotonic()), 0, output.getvalue())
        self.assertNotIn(PRODUCT, [name for name, _ in self.calls])  # The approved prototype is not rebuilt.
        self.assertEqual([name for name, _ in self.calls][1:], [SECOND, MIDDLE, FINAL])

    def half_approved(self):
        self.rounds()
        self.words = self.root / "sozler.md"
        state = self.start()
        state.update(yarim_onay={"anlatim": "bakalım"}, soz_dosyalari={str(self.words): "Sohbet klasörü"})
        project_runtime.store(self.root, self.repo, state)
        self.assertEqual(self.run_queue(state)["status"], "owner_question")
        self.assertEqual([name for name, _ in self.calls], [PRODUCT])

    def write_message(self, text):
        with self.words.open("a", encoding="utf-8") as handle:
            handle.write(f"\n## 2026-01-01 10:00 · claude · abcdef12\n\n{text}\n")

    def test_a_half_approved_prototype_is_answered_only_after_the_owner_writes(self):
        self.half_approved()
        self.rounds_answer("Devam")
        result = self.run_queue(load(self.root, self.repo))
        self.assertEqual(result["status"], "blocked")
        self.assertIn("kullanıcıdan mesaj gelmedi", result["reason"])
        self.assertIn("Sohbet klasörü", result["reason"])
        self.assertNotIn(".md", result["reason"])
        self.write_message("güzel olmuş devam et")
        self.assertEqual(self.run_queue(load(self.root, self.repo))["status"], "ready")

    def test_a_changed_question_needs_its_own_answer(self):
        self.half_approved()
        self.write_message("güzel")
        rows = test_project.read_json(self.repo, QUESTIONS)
        write_json(self.repo, QUESTIONS, [{**rows[0], "soru": "Kaydı sil ve bak.", "yanit": "Devam"}])
        self.assertIn("eski yanıt geçersiz", self.run_queue(load(self.root, self.repo))["reason"])
        self.rounds_answer(None)  # Asked again, the changed question waits for a message of its own.
        self.assertEqual(self.run_queue(load(self.root, self.repo))["status"], "owner_question")
        self.rounds_answer("Devam")
        self.assertIn("mesaj gelmedi", self.run_queue(load(self.root, self.repo))["reason"])
        self.write_message("sildim, iyi")
        self.assertEqual(self.run_queue(load(self.root, self.repo))["status"], "ready")

    def test_the_waiting_jobs_cannot_be_freed_after_the_setup(self):
        self.half_approved()
        rows = test_project.read_json(self.repo, QUESTIONS)
        write_json(self.repo, QUESTIONS, [{**rows[0], "hedefler": [FINAL]}])
        result = self.run_queue(load(self.root, self.repo))
        self.assertEqual(result["status"], "blocked")
        self.assertIn("Eksik hedefler", result["reason"])
        self.assertEqual([name for name, _ in self.calls], [PRODUCT])

    def test_a_repair_does_not_wait_for_the_look(self):
        self.half_approved()
        write_json(self.repo, test_project.INTAKE, [self.finding()])
        self.assertEqual(self.run_queue(load(self.root, self.repo))["status"], "owner_question")
        self.assertEqual(len(self.calls), 2)

    def test_a_prototype_made_anew_needs_a_new_look(self):
        self.half_approved()
        self.write_message("güzel")
        self.rounds_answer("Devam")
        project.check(self.repo, state=load(self.root, self.repo))
        rows = registry(self.repo)["sira"]
        write_json(self.repo, rows[0]["hedef"], {"objective": "Bambaşka ürün", "constraints": [],
                                                 "acceptance_criteria": {"contract": "Yeni davranış"}})
        with self.assertRaisesRegex(ValueError, "yapılmamış prototipin"):
            project.check(self.repo, state=load(self.root, self.repo), setup=True)


class ModelNotes(unittest.TestCase):
    def test_every_agent_that_does_jobs_has_a_short_sourced_note(self):
        setup = setup_definition("init", None)["constraints"][0]
        for name in (*STRONG_AGENTS, *LIGHT_AGENTS, "ucretsiz"):
            note = RUNTIME / f"model-{name}.md"
            with self.subTest(name=name):
                self.assertIn(note.name, setup)
                text = note.read_text(encoding="utf-8")
                self.assertRegex(text, r"Kaynak(lar)? \(.*20\d\d.*\).*https://")
                self.assertLess(len(text), 1200)  # The orchestrator picks a line or two; it is not a manual.

    def test_a_job_sees_the_intent_and_only_the_decisions_that_affect_it(self):
        guide = (RUNTIME / "project-understanding.md").read_text(encoding="utf-8")
        for expected in ("**Kullanıcı böyle seçer:**", "## Büyük iş bitince"):
            self.assertIn(expected, guide)
        self.assertIn("yalnız bu işi etkileyenleri, nedenleriyle birlikte kat",
                      setup_definition("init", None)["constraints"][0])
        self.assertIn("nedenini anla, sonra kararları içinde buna en iyi hizmet eden yolu seç", goal_roles.JOB_INSTRUCTIONS)
        self.assertIn("kararı uygula, önerini yaz", workers.RULES)

    def test_unattended_agents_know_that_nobody_can_answer(self):
        self.assertIn("Nobody can answer you during this session", goal_roles.GOAL_INSTRUCTIONS)
        self.assertIn("sana cevap verecek kimse yok: başka talimatlardaki durup sorma", goal_roles.JOB_INSTRUCTIONS)

    def test_a_job_agent_continues_on_details_but_never_invents_decisions(self):
        # The model notes ask for reasonable assumptions; the fixed instructions must not forbid them.
        self.assertIn("Olgu veya ürün kararı uydurma", goal_roles.JOB_INSTRUCTIONS)
        self.assertIn("temkinli seçeneği al, kaydına yaz ve sürdür", goal_roles.JOB_INSTRUCTIONS)


if __name__ == "__main__":
    unittest.main()
