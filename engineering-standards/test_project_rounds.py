"""The product grows in rounds: the owner sees a prototype first and the queue waits for that look."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import time
from unittest.mock import patch

import goal
import project
import project_runtime
from project_inputs import write_json
from project_plan import registry, round_summary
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
        for text in (PRODUCT, "Özeti aç ve yerine bak.", "Kalan turlar bu yönde sürer", "--feedback-text"):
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


if __name__ == "__main__":
    import unittest
    unittest.main()
