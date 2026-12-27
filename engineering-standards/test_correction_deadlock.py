"""Trial of 26 December 2026: a repair took 31 turns on a red test that only another job's repair could mend."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import goal
import observations
import project_escalation
import project_runtime
from project_inputs import write_json
from project_plan import read_json, registry
from project_runtime import load
from test_project import FINAL, FINDINGS, INTAKE, MIDDLE, PRODUCT, QUESTIONS, SECOND, ProjectRun as Base

LIGHT, STRONG = "gpt-6.2-sol", "gpt-6.3-astra"


def red(turn):
    """The same failure again; only the printed duration makes the raw output differ."""
    return [{"check_id": "c" * 64, "output_sha256": f"{turn:064d}", "repeat_sha256": "s" * 64,
             "message": "ürün testi: exit 1 (AssertionError, test_clock)"}]


def noisy(turn, name="c"):
    """A check that prints something else each time, such as a clock or a temporary name."""
    return [{"check_id": name * 64, "output_sha256": f"{turn:064d}", "repeat_sha256": None, "message": f"ürün testi {name}: exit 1"}]


def unittest_says(names, seconds, said="True is not false"):
    return "".join(f"FAIL: {name} (test_clock.Clock.{name})\nTraceback (most recent call last):\n"
                   f'  File "test_clock.py", line 1, in {name}\nAssertionError: {said}\n\n' for name in names) + (
        f"Ran 50 tests in {seconds}s\n\nFAILED (failures={len(names)})\n")


class SameFailure(unittest.TestCase):
    """From what a check really prints to the engine's judgement."""

    def outcomes(self, outputs):
        repo = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (repo / "test_clock.py").write_text("pass\n", encoding="utf-8")
        check = {"name": "test", "argv": [sys.executable, "-c", "import sys; print(open('said.txt').read()); sys.exit(1)"]}
        state, found = {"history": []}, []
        for turn, said in enumerate(outputs):
            (repo / "said.txt").write_text(said, encoding="utf-8")
            result, evidence = observations.run_check(check, repo, "a" * 64)
            failed = {key: evidence.get(key) for key in ("check_id", "output_sha256", "repeat_sha256")}
            found.append(goal.record(state, {"status": "unverified", "version": str(turn), "failures": ["test: exit 1"],
                                             "failed_checks": [{**failed, "message": "test: exit 1"}]}))
        return found

    def test_the_same_failure_stalls_although_its_duration_differs(self):
        for outputs in ([unittest_says(["test_a"], seconds) for seconds in ("8.446", "10.24", "9.981")],
                        [f"E   AssertionError\nFAILED test_clock.py::test_a - assert 3 == 5\n==== 1 failed, 2 passed in {seconds} ====\n"
                         for seconds in ("0.12s", "0.31s", "62.10s (0:01:02)")]):
            with self.subTest(outputs[0]):
                self.assertEqual(self.outcomes(outputs), ["running", "running", "stalled"])

    def test_a_failure_that_shrinks_or_moves_is_progress(self):
        many = [f"test_{number:02d}" for number in range(40)]
        cases = {
            "fewer tests than the diagnostic keeps": [unittest_says(many[:count], "1.0") for count in (40, 25, 13)],
            "fewer subtests of one test": [unittest_says(["test_a"] * count, "1.0") for count in (3, 2, 1)],
            "another value": [unittest_says(["test_a"], "1.0", f"{value} != 5") for value in (2, 3, 4)],
            "another line": [unittest_says(["test_a"], "1.0") + f"step {step}\n" for step in (1, 2, 3)],
            "vitest": ["".join(f" FAIL  src/a.test.ts > case {case}\nAssertionError: expected 1 to be 2\n" for case in range(count))
                       + f" Tests  {count} failed\n" for count in (3, 2, 1)]}
        for name, outputs in cases.items():
            with self.subTest(name):
                self.assertEqual(self.outcomes(outputs), ["running"] * 3)

    def test_an_output_that_names_no_place_or_was_cut_proves_no_repetition(self):
        summary = "Ran 50 tests in {}s\n"
        for said in ("AssertionError: x\n", unittest_says(["test_a"], "1.0") + "x" * observations.DIAGNOSTIC_BYTES):
            with self.subTest(said[:20]):
                self.assertEqual(self.outcomes([said + summary.format(turn + 0.5) for turn in range(5)]), ["running"] * 5)


class CorrectionDeadlock(Base):
    def drive(self, found, is_red, reported=(), during=lambda: None, failing=red):
        """The jobs before the final audit are done and `found` is open. A repair reports more defects during its first turn."""
        state = self.install_plan(second=True)
        self.turns, passed = [], []
        reported = dict(reported)

        def attempt(root, repo, native, deadline):
            name = native["spec"]["objective"].split(" ")[0]
            if name not in ("one", "two", "three"):
                if native["spec"]["objective"] == MIDDLE:
                    write_json(repo, INTAKE, found)
                return self.receipt(native)
            self.turns.append((name, native["model"]))
            self.assertLess(len(self.turns), 25, "The repairs lock each other")
            if name in reported:
                write_json(repo, INTAKE, [*read_json(repo, INTAKE), *reported.pop(name)])
            during()
            if is_red(name, native["model"], passed):
                row = self.receipt(native, completed=False)
                return {**row, "status": "unverified", "results": {}, "failures": ["ürün testi: exit 1"],
                        "failed_checks": failing(len(self.turns))}
            passed.append(name)
            return self.receipt(native)

        self.go_on = lambda state: self.run_queue(state, attempt)
        with patch.object(project_runtime, "approve_product"), patch.object(goal.time, "sleep"):
            return self.go_on(state)

    def defect(self, key, spec):
        return {**self.finding(key), "spec": spec}

    def test_a_repair_yields_to_the_defect_it_reported_in_another_job(self):
        result = self.drive([self.defect("one", PRODUCT), self.defect("three", PRODUCT)],
                            lambda name, model, passed: name != "two" and "two" not in passed,
                            reported={"one": [self.defect("two", SECOND)]})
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

    def test_a_check_red_for_long_goes_to_the_stronger_model_although_it_says_something_else_each_time(self):
        result = self.drive([self.defect("one", PRODUCT)], lambda name, model, passed: model == LIGHT, failing=noisy)
        self.assertEqual(result["status"], "ready", (result, self.turns))
        self.assertEqual(self.turns, [("one", LIGHT)] * project_escalation.RED_TURNS + [("one", STRONG)])

    def test_a_long_red_job_is_never_taken_from_the_stronger_model_for_a_new_plan(self):
        """40, 25 and 13 failed tests give the same message: it names twelve of them. So a message that stays the same is no proof."""
        says = [observations.diagnostic_projection(unittest_says([f"test_{number:02d}" for number in range(count)], "1.0")) for count in (40, 25, 13)]
        self.assertEqual([said["tests"] for said in says], [says[0]["tests"]] * 3)
        with patch.object(project_escalation, "replan", side_effect=AssertionError("abandoned")):
            for disputed in ("", "İtiraz: ölçüt yanlış."):
                self.setUp()
                with patch.object(project_escalation, "own_record", return_value=disputed):
                    result = self.drive([self.defect("one", PRODUCT)], lambda name, model, passed: len(self.turns) <= 20, failing=noisy)
                self.assertEqual(result["status"], "ready", (result, self.turns))
                self.assertEqual(self.turns, [("one", LIGHT)] * project_escalation.RED_TURNS + [("one", STRONG)] * (21 - project_escalation.RED_TURNS))

    def test_a_job_that_gets_on_is_left_alone_and_a_long_one_is_never_stopped(self):
        few = project_escalation.RED_TURNS - 1
        result = self.drive([self.defect("one", PRODUCT)], lambda name, model, passed: len(self.turns) <= few, failing=noisy)
        self.assertEqual((result["status"], self.turns), ("ready", [("one", LIGHT)] * (few + 1)))
        self.setUp()  # Each turn mends one check and finds the next.
        result = self.drive([self.defect("one", PRODUCT)], lambda name, model, passed: len(self.turns) <= 15,
                            failing=lambda turn: noisy(turn, "abcdef"[turn // 3]))
        self.assertEqual((result["status"], self.turns), ("ready", [("one", LIGHT)] * 16))

    def test_the_pause_the_user_asked_for_comes_before_the_stronger_model(self):
        def pause():
            if len(self.turns) == project_escalation.RED_TURNS:
                native = goal.load(self.root, self.repo)
                project_runtime.life.save(goal.pause_path(self.root, self.repo), {"goal_id": native["goal_id"]})
        result = self.drive([self.defect("one", PRODUCT)], lambda name, model, passed: model == LIGHT, during=pause, failing=noisy)
        self.assertEqual((result["status"], self.turns), ("paused", [("one", LIGHT)] * project_escalation.RED_TURNS))
        with patch.object(project_runtime, "approve_product"), patch.object(goal.time, "sleep"):
            self.assertEqual(self.go_on(load(self.root, self.repo))["status"], "ready")
        self.assertEqual(self.turns[project_escalation.RED_TURNS:], [("one", STRONG)])

    def test_a_long_red_repair_lets_the_repair_it_waits_for_go_first(self):
        result = self.drive([self.defect("one", PRODUCT)], lambda name, model, passed: name == "one" and "two" not in passed,
                            {"one": [self.defect("two", SECOND)]}, failing=noisy)
        self.assertEqual(result["status"], "ready", (result, self.turns))
        self.assertEqual([name for name, _ in self.turns], ["one"] * project_escalation.RED_TURNS + ["two", "one"])

    def test_a_long_red_repair_does_not_wait_for_one_that_waits_for_the_owner(self):
        for asked_at in (2, project_escalation.RED_TURNS + 1):  # Before it is postponed, and in the other one's own turn.
            with self.subTest(asked_at=asked_at):
                self.setUp()
                red_for = lambda name, model, passed: name == "one" and self.names().count("one") <= 14 or name == "two" and len(self.turns) == asked_at
                result = self.drive([self.defect("one", PRODUCT)], red_for, {"one": [self.defect("two", SECOND)]},
                                    lambda: len(self.turns) == asked_at and self.ask_owner(), failing=noisy)
                self.assertEqual(result["status"], "owner_question", (result, self.turns))
                self.assertEqual(self.names().count("one"), 15)  # It was finished; only then is the owner waited for.

    def names(self):
        return [name for name, _ in self.turns]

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
        self.blocked({"one": [self.defect("two", SECOND)]})
        self.assertEqual(self.turns, [("one", LIGHT)] * 3 + [("two", LIGHT)] * 3 + [("two", STRONG)])

    def test_in_a_chain_the_repair_postponed_last_goes_on_first(self):
        waits = {"one": "two", "two": "three"}
        result = self.drive([self.defect("one", PRODUCT)], lambda name, model, passed: name in waits and waits[name] not in passed,
                            {"one": [self.defect("two", SECOND)], "two": [self.defect("three", MIDDLE)]})
        self.assertEqual(result["status"], "ready", (result, self.turns))
        self.assertEqual([name for name, _ in self.turns], ["one"] * 3 + ["two"] * 3 + ["three", "two", "one"])

    def ask_owner(self, answer=None):
        """The repair of 'two' needs the owner's choice."""
        rows = [row for row in read_json(self.repo, QUESTIONS) if row["id"] != "Saat"]
        repair, = [row["duzeltme"] for row in read_json(self.repo, FINDINGS) if row["id"] == "two"]
        write_json(self.repo, QUESTIONS, [*rows, {"id": "Saat", "engelleyici": True, "hedefler": [repair], "yanit": answer,
                                                 "secenekler": {"A": "İlk saat.", "B": "İkinci saat."}}])

    def test_a_postponed_repair_rests_while_the_other_one_waits_for_the_owner(self):
        result = self.drive([self.defect("one", PRODUCT)], lambda name, model, passed: name == "one" and "two" not in passed,
                            {"one": [self.defect("two", SECOND)]}, lambda: len(self.turns) == 2 and self.ask_owner())
        self.assertEqual(result["status"], "owner_question", (result, self.turns))
        self.assertEqual(self.turns, [("one", LIGHT)] * 3)
        self.ask_owner("A")
        with patch.object(project_runtime, "approve_product"), patch.object(goal.time, "sleep"):
            self.assertEqual(self.go_on(load(self.root, self.repo))["status"], "ready", self.turns)
        self.assertEqual([name for name, _ in self.turns[3:]], ["two", "one"])

    def test_a_postponed_repair_rests_although_the_other_one_asked_the_owner_in_its_own_turn(self):
        waiting = lambda name, model, passed: "two" not in passed and (name == "one" or len(self.turns) == 4)
        result = self.drive([self.defect("one", PRODUCT)], waiting, {"one": [self.defect("two", SECOND)]},
                            lambda: len(self.turns) == 4 and self.ask_owner())
        self.assertEqual(result["status"], "owner_question", (result, self.turns))
        self.assertEqual(self.turns, [("one", LIGHT)] * 3 + [("two", LIGHT)])
        self.ask_owner("A")
        with patch.object(project_runtime, "approve_product"), patch.object(goal.time, "sleep"):
            self.assertEqual(self.go_on(load(self.root, self.repo))["status"], "ready", self.turns)
        self.assertEqual(self.turns[4:], [("two", LIGHT), ("one", LIGHT)])

    def test_a_repair_never_waits_for_one_that_the_plan_binds_to_it(self):
        for through in (False, True):
            with self.subTest(through_another_repair=through):
                self.setUp()
                self.bound(through)

    def test_two_postponed_repairs_never_wait_for_each_other(self):
        rows = {name: {"tur": "duzeltme", "depends_on": [spec]} for name, spec in (("a", "x"), ("b", "y"))}
        state = {"done": {"x": 1, "y": 1}, "bekletilen": {"ga": 2, "gb": 2},
                 "jobs": {name: {"goal_id": "g" + name, "status": "paused"} for name in rows},
                 "findings": [{"durum": "acik", "spec": row["depends_on"][0], "duzeltme": name} for name, row in rows.items()]}
        self.assertFalse([name for name in rows if project_runtime.waiting_for_repairs(state, name, rows, set())])

    def bound(self, through):
        def stop():
            if len(self.turns) == 2:
                raise goal.TurnInterrupted("Bilgisayar kapandı")
        reported = [self.defect("two", SECOND), *([self.defect("three", PRODUCT)] if through else [])]
        self.drive([self.defect("one", PRODUCT)], lambda name, model, passed: name == "one" and model == LIGHT,
                   {"one": reported}, stop)
        state, native = load(self.root, self.repo), goal.load(self.root, self.repo)
        names = {row["id"]: row["duzeltme"] for row in read_json(self.repo, FINDINGS)}
        needs = {names["two"]: names["three"], names["three"]: names["one"]} if through else {names["two"]: names["one"]}
        rows = registry(self.repo)["sira"]
        for row in rows:
            if row["id"] in needs:
                row["depends_on"].append(needs[row["id"]])
        self.set_rows(rows)
        state["plan"] = project_runtime.contracts(self.repo, {row["id"]: row for row in rows})
        native.update(status="paused", started_at=None)
        goal.store(self.root, self.repo, native)
        with patch.object(project_runtime, "approve_product"), patch.object(goal.time, "sleep"):
            result = self.go_on(state)
        self.assertEqual(result["status"], "ready", (result, self.turns))
        self.assertEqual([name for name, model in self.turns if model == STRONG], ["one"])
        self.assertEqual([name for name, _ in self.turns if name != "one"], ["three", "two"] if through else ["two"])

    def test_a_postponed_repair_tries_again_after_any_other_repair_although_one_waits_for_the_owner(self):
        result = self.drive([self.defect("one", PRODUCT)], lambda name, model, passed: name == "one" and "three" not in passed,
                            {"one": [self.defect("two", SECOND), self.defect("three", MIDDLE)]},
                            lambda: len(self.turns) == 2 and self.ask_owner())
        self.assertEqual(result["status"], "owner_question", (result, self.turns))
        self.assertEqual([name for name, _ in self.turns], ["one"] * 3 + ["three", "one"])

    def test_a_repair_started_by_the_former_engine_goes_on(self):
        def stop():
            if len(self.turns) == 2:
                raise goal.TurnInterrupted("Bilgisayar kapandı")
        result = self.drive([self.defect("one", PRODUCT)], lambda name, model, passed: name == "one" and "two" not in passed,
                            {"one": [self.defect("two", SECOND)]}, stop)
        self.assertEqual(result["status"], "interrupted", result)
        state, native = load(self.root, self.repo), goal.load(self.root, self.repo)
        self.assertNotIn("bekletilen", state)
        for job in state["jobs"].values():
            job.pop("bulgu_sayisi", None)
        for check in native["history"][0]["failed_checks"]:
            check.pop("repeat_sha256")
        native.update(status="paused", started_at=None)
        goal.store(self.root, self.repo, native)
        with patch.object(project_runtime, "approve_product"), patch.object(goal.time, "sleep"):
            self.assertEqual(self.go_on(state)["status"], "ready", self.turns)
        # Who reported the defect was not recorded then, so the stronger model has its try first.
        self.assertEqual(self.turns[2:], [("one", LIGHT)] * 3 + [("one", STRONG), ("two", LIGHT), ("one", STRONG)])


# The fixture's own tests run in test_project.
for name in dir(Base):
    if name.startswith("test_"):
        setattr(CorrectionDeadlock, name, None)
del Base
