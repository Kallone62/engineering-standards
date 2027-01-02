"""Trial 9 (22 December 2026): what wasted turns or stopped a running project."""
import copy
import time
from unittest.mock import patch

import goal
import project_orchestrator
import project_plan
import project_repairs
import project_runtime
import project_workers
from project_escalation import choose_agent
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

    def test_a_job_recorded_just_before_an_update_starts_with_the_new_text(self):
        state, create = self.install_plan(), goal.create

        def stop(root, repo, spec, *args, **options):
            if spec["objective"] == MIDDLE:
                raise OSError("Bilgisayar kapandı")
            return create(root, repo, spec, *args, **options)

        with patch.object(goal, "create", side_effect=stop):
            self.assertEqual(self.run_queue(state)["status"], "blocked")
        job = load(self.root, self.repo)["jobs"][MIDDLE]
        self.assertEqual(job["status"], "pending")
        told = []

        def finish(root, repo, native, deadline):
            told.append((native["spec"]["objective"], native["goal_id"] == job["goal_id"], "Yeni motor cümlesi." in native["spec"]["constraints"]))
            return self.receipt(native)

        with patch.object(project_repairs, "REVIEW", "Yeni motor cümlesi."):
            result = self.run_queue(load(self.root, self.repo), finish)
        self.assertEqual(result["status"], "ready", result)
        self.assertEqual(told, [(MIDDLE, True, True), (FINAL, False, True)])

    def test_a_goal_that_exists_keeps_its_text_although_its_job_is_still_recorded_as_pending(self):
        for parked in (False, True):
            with self.subTest(parked=parked):
                self.setUp()
                state = self.install_plan()

                def interrupt(root, repo, native, deadline):
                    if native["spec"]["objective"] == MIDDLE:
                        raise goal.TurnInterrupted("Bilgisayar kapandı")
                    return self.receipt(native)

                self.assertEqual(self.run_queue(state, interrupt)["status"], "interrupted")
                state, native = load(self.root, self.repo), goal.load(self.root, self.repo)
                state["jobs"][MIDDLE]["status"] = "pending"  # The engine stopped before it wrote how the turn ended.
                project_runtime.store(self.root, self.repo, state)
                native.update(status="paused", started_at=None)
                goal.store(self.root, self.repo, native)
                if parked:
                    project_runtime.park_goal(self.root, self.repo, state["jobs"][MIDDLE])
                told = []

                def finish(root, repo, native, deadline):
                    told.append((native["spec"]["objective"], "Yeni motor cümlesi." in native["spec"]["constraints"]))
                    return self.receipt(native)

                with patch.object(project_repairs, "REVIEW", "Yeni motor cümlesi."):
                    result = self.run_queue(state, finish)
                self.assertEqual(result["status"], "ready", result)
                self.assertEqual(told, [(MIDDLE, False), (FINAL, True)])

    def test_a_small_remark_reaches_the_waiting_job_without_a_planning_turn(self):
        state = self.install_plan()
        told, note = {}, "1024 genişliği de ölç. " + "ayrıntı " * 200 + "Sonu da duyulur."
        self.wake.side_effect = lambda agent, executable, text, timeout, **_: {
            "plan": "surdur", "siradaki": [], "neden": "Not yeter.",
            "notlar": [{"is": MIDDLE, "not": note}, {"is": PRODUCT, "not": "Bitmiş işe not."},
                       {"is": "uydurma", "not": "Yok."}] if f"Biten iş: {PRODUCT}" in text else []}

        def attempt(root, repo, native, deadline):
            told[native["spec"]["objective"]] = " ".join(native["spec"]["constraints"])
            return self.receipt(native)

        with patch.object(project_runtime, "approve_product"):
            self.assertEqual(self.run_queue(state, attempt)["status"], "ready")
        self.assertEqual(list(told), [PRODUCT, MIDDLE, FINAL])
        self.assertIn(note, told[MIDDLE])
        self.assertNotIn("1024", told[PRODUCT] + told[FINAL])
        self.assertNotIn("Bitmiş işe not.", " ".join(told.values()))
        first = load(self.root, self.repo)["orkestrator_kararlari"][0]
        self.assertEqual(first["notlar"], [{"is": MIDDLE, "not": note}])

    def test_the_new_plan_hears_the_whole_reason_why_the_wake_up_had_no_answer(self):
        said = "yanıt " * 200 + "sonu"
        state = {"uyanis": {"is": "a", "sorular": ["Hangisi?"]}, "done": {}, "jobs": {}}
        with patch.object(project_orchestrator, "message", return_value=""), \
                patch.object(project_orchestrator, "ask", side_effect=ValueError(said)):
            answer = project_orchestrator.consult(self.repo, {}, state, ("claude", "opus"), None, time.monotonic() + 60)
        self.assertEqual(answer["plan"], "duzelt")
        self.assertIn(said, answer["neden"])

    def test_a_repair_starts_light_and_is_raised_only_when_it_stalls(self):
        for harness, models in (("claude", ["sonnet", "opus"]), ("codex", ["gpt-6.2-sol", "gpt-6.3-astra"])):
            state = {"orchestrator": None, "jobs": {"d": {"goal_id": "g"}}, "raised": []}
            row = {"tur": "duzeltme"}
            chosen = [choose_agent(state, "d", row, harness)[1]]
            state["raised"].append("g")
            chosen.append(choose_agent(state, "d", row, harness)[1])
            self.assertEqual(chosen, models)
        self.assertEqual(choose_agent({"orchestrator": "opus", "jobs": {}}, "d", row, "claude")[1], "gpt-6.2-sol")

    def test_every_agent_hears_the_reason_and_each_limit_once(self):
        state = self.install_plan()
        messages = []

        def attempt(root, repo, native, deadline):
            messages.append((native["spec"]["objective"], native["spec"]["constraints"]))
            return self.receipt(native)

        with patch.object(project_runtime, "approve_product"):
            self.run_queue(state, attempt)
        self.assertEqual(messages[0][1][0], "Neden: Kullanıcı bir bakışta görsün.")
        row = registry(self.repo)["sira"][0]
        task = project_workers.task_text(self.repo, row, "is-kayitlari/x.md")
        self.assertEqual(task.splitlines()[:2], [PRODUCT, "Neden: Kullanıcı bir bakışta görsün."])
        said = " ".join(messages[0][1])
        self.assertIn("Yazacağın dosyalar: " + row["sahiplik"][0], said)
        self.assertIn("- is-kayitlari/x.md", task)  # The record is one of the files it may write.
        for text in (said, task):
            self.assertIn("kullanıcının yerine neyi seçtin", text)
        self.assertNotIn("Sınırlar:", task)  # They are in the contract, not a second time here.

    def test_a_new_plan_without_a_reason_or_with_repeated_limits_is_refused(self):
        self.make_plan()
        rows = registry(self.repo)["sira"]
        for change, message in ((lambda row: row.pop("neden"), "neden alanına"),
                                (lambda row: row.update(neden="  "), "neden alanına"),
                                (lambda row: row.pop("sahiplik"), "sahiplik listesine")):
            changed = copy.deepcopy(rows)
            change(changed[0])
            self.set_rows(changed)
            with self.assertRaisesRegex(ValueError, message):
                project_plan.check(self.repo, setup=True)
        self.set_rows(rows)
        value = project_runtime.read_json(self.repo, rows[0]["hedef"])
        write_json(self.repo, rows[0]["hedef"], {**value, "constraints": ["Alanı koru"]})
        with self.assertRaisesRegex(ValueError, "sınırları yalnız sözleşmede yaz"):
            project_plan.check(self.repo, setup=True)
        project_plan.check(self.repo)  # A plan accepted before this rule keeps running.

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
