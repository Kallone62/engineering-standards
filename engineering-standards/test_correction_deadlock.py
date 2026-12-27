"""Trial of 26 December 2026: a repair took 31 turns on a red test that only another job's repair could mend."""
import unittest
from unittest.mock import patch

import goal
import project_escalation
import project_runtime
from project_inputs import write_json
from project_plan import read_json
from project_runtime import load
from test_project import FINAL, FINDINGS, INTAKE, PRODUCT, SECOND, ProjectRun as Base

LIGHT, STRONG = "gpt-6.2-sol", "gpt-6.3-astra"


def red(turn, signature="s" * 64):
    """The same error at the same line; only the printed duration makes the raw output differ."""
    return [{"check_id": "c" * 64, "output_sha256": f"{turn:064d}", "signature": signature,
             "message": "ürün testi: exit 1 (AssertionError, test_clock)"}]


class SameFailure(unittest.TestCase):
    def outcomes(self, signatures):
        state = {"history": []}
        return [goal.record(state, {"status": "unverified", "version": str(turn), "failures": ["ürün testi: exit 1"],
                                    "failed_checks": red(turn, signature)}) for turn, signature in enumerate(signatures)]

    def test_the_same_error_stalls_although_the_output_differs(self):
        self.assertEqual(self.outcomes(["a", "a", "a"]), ["running", "running", "stalled"])

    def test_a_moving_or_unreadable_error_is_still_progress(self):
        self.assertEqual(set(self.outcomes(["a", "a", "b", "a", "a"])), {"running"})
        self.assertEqual(set(self.outcomes([None] * 5)), {"running"})


class CorrectionDeadlock(Base):
    def drive(self, found, is_red, reported=()):
        """Both jobs are done and `found` is open. The repair 'one' reports more defects during its first turn."""
        state = self.install_plan(second=True)
        self.turns, passed = [], []

        def attempt(root, repo, native, deadline):
            name = native["spec"]["objective"].split(" ")[0]
            if name not in ("one", "two", "three"):
                if native["spec"]["objective"] == SECOND:
                    write_json(repo, INTAKE, found)
                return self.receipt(native)
            self.turns.append((name, native["model"]))
            self.assertLess(len(self.turns), 25, "The repairs lock each other")
            if name == "one" and reported:
                write_json(repo, INTAKE, [*found, *reported])
            if is_red(name, native["model"], passed):
                row = self.receipt(native, completed=False)
                return {**row, "status": "unverified", "results": {}, "failures": ["ürün testi: exit 1"],
                        "failed_checks": red(len(self.turns))}
            passed.append(name)
            return self.receipt(native)

        with patch.object(project_runtime, "approve_product"), patch.object(goal.time, "sleep"):
            result = self.run_queue(state, attempt)
        return result

    def defect(self, key, spec):
        return {**self.finding(key), "spec": spec}

    def test_a_repair_yields_to_the_defect_it_reported_in_another_job(self):
        result = self.drive([self.defect("one", PRODUCT), self.defect("three", PRODUCT)],
                            lambda name, model, passed: name != "two" and "two" not in passed,
                            reported=[self.defect("two", SECOND)])
        self.assertEqual(result["status"], "ready", (result, self.turns))
        self.assertEqual(self.turns, [("one", LIGHT)] * 3 + [("two", LIGHT), ("one", LIGHT), ("three", LIGHT)])
        self.assertEqual({row["durum"] for row in read_json(self.repo, FINDINGS)}, {"kapali"})

    def test_a_repair_with_its_own_hard_defect_is_raised_and_not_postponed(self):
        result = self.drive([self.defect("one", PRODUCT), self.defect("two", SECOND)],
                            lambda name, model, passed: name == "one" and model == LIGHT)
        self.assertEqual(result["status"], "ready", (result, self.turns))
        self.assertEqual(self.turns, [("one", LIGHT)] * 3 + [("one", STRONG), ("two", LIGHT)])

    def test_a_known_defect_of_another_job_goes_first_once_the_stronger_model_is_stuck_too(self):
        result = self.drive([self.defect("one", PRODUCT), self.defect("two", SECOND)],
                            lambda name, model, passed: name == "one" and "two" not in passed)
        self.assertEqual(result["status"], "ready", (result, self.turns))
        self.assertEqual([name for name, _ in self.turns], ["one"] * 4 + ["two", "one"])

    def blocked(self, reported):
        with patch.object(project_escalation, "replan", side_effect=ValueError("yeniden plan")):
            result = self.drive([self.defect("one", PRODUCT)], lambda name, model, passed: True, reported)
        self.assertEqual((result["status"], result["reason"]), ("blocked", "yeniden plan"), self.turns)
        self.assertNotIn(FINAL, load(self.root, self.repo)["done"])
        self.assertEqual({row["durum"] for row in read_json(self.repo, FINDINGS)}, {"acik"})

    def test_a_red_check_without_a_finding_still_blocks(self):
        self.blocked(())
        self.assertEqual(self.turns, [("one", LIGHT)] * 3 + [("one", STRONG)])

    def test_two_repairs_that_stay_red_do_not_wait_for_each_other(self):
        self.blocked([self.defect("two", SECOND)])
        self.assertEqual(self.turns, [("one", LIGHT)] * 3 + [("two", LIGHT)] * 3 + [("two", STRONG)])


# The fixture's own tests run in test_project.
for name in dir(Base):
    if name.startswith("test_"):
        setattr(CorrectionDeadlock, name, None)
del Base
