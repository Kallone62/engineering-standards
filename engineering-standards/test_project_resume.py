"""Trial 9 (22 December 2026): what wasted turns or stopped a running project."""
import copy
from unittest.mock import patch

import goal
import project_repairs
import project_runtime
from project_inputs import write_json
from project_plan import registry
from project_runtime import load
from test_project import FINAL, INTAKE, MIDDLE, PRODUCT, ProjectRun as Base


class ResumeAndRepairs(Base):
    def test_a_defect_in_another_job_is_repaired_before_any_stronger_model(self):
        state = self.install_plan()
        rows = registry(self.repo)["sira"]
        turns, reported = [], []

        def attempt(root, repo, native, deadline):
            objective = native["spec"]["objective"]
            turns.append((objective, native["model"]))
            if objective != MIDDLE or "repaired" in reported:
                if objective.startswith("bulgu-"):
                    reported.append("repaired")
                return self.receipt(native)
            row = self.receipt(native, completed=False)
            # The agent understands the cause only in the turn that also counts as stalled.
            if goal.record(copy.deepcopy(native), copy.deepcopy(row)) == "stalled":
                reported.append("finding")
                write_json(repo, INTAKE, [self.finding()])
            return row

        with patch.object(project_runtime, "approve_product"), patch.object(goal.time, "sleep"):
            result = self.run_queue(state, attempt)
        self.assertEqual((result["status"], reported), ("ready", ["finding", "repaired"]), turns)
        self.assertEqual(rows[0]["id"], PRODUCT)
        self.assertFalse([turn for turn in turns if "yeniden planla" in turn[0]])
        self.assertEqual(load(self.root, self.repo).get("raised", []), [])
        after = [objective for objective, _ in turns if objective.startswith("bulgu-") or objective in (MIDDLE, FINAL)]
        self.assertEqual(after[-3:], [after[-3], MIDDLE, FINAL])
        self.assertTrue(after[-3].startswith("bulgu-"))

    def test_an_engine_update_does_not_stop_a_project_or_its_started_job(self):
        state = self.install_plan()

        def interrupt(root, repo, native, deadline):
            if native["spec"]["objective"] == MIDDLE:
                raise goal.TurnInterrupted("Bilgisayar kapandı")
            return self.receipt(native)

        self.assertEqual(self.run_queue(state, interrupt)["status"], "interrupted")
        native = goal.load(self.root, self.repo)
        native.update(status="paused", started_at=None)
        goal.store(self.root, self.repo, native)
        told = []

        def finish(root, repo, native, deadline):
            told.append((native["spec"]["objective"], "Yeni motor cümlesi." in native["spec"]["constraints"]))
            return self.receipt(native)

        with patch.object(project_repairs, "REVIEW", "Yeni motor cümlesi."):
            self.assertEqual(self.run_queue(load(self.root, self.repo), finish)["status"], "ready")
        self.assertEqual(told, [(MIDDLE, False), (FINAL, True)])

    def test_a_changed_project_contract_is_still_refused(self):
        state = self.install_plan()
        row = registry(self.repo)["sira"][1]
        value = project_runtime.read_json(self.repo, row["hedef"])
        value["constraints"] = [*value["constraints"], "Sonradan eklenen koşul"]
        write_json(self.repo, row["hedef"], value)
        result = self.run_queue(state)
        self.assertEqual(result["status"], "blocked")
        self.assertIn("revise gerekir", result["reason"])


del Base
if __name__ == "__main__":
    import unittest
    unittest.main()
