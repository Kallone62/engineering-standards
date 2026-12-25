"""The user's review mode decides which jobs reach the independent reviewer, and only the user sets it."""
from contextlib import redirect_stdout
from io import StringIO
import os
import time
from unittest.mock import patch

import goal
import project
from project_orchestrator import SYSTEM, UNREVIEWED_SYSTEM, instructions
from project_inputs import write_json
from project_plan import queue_rows, read_json, registry, round_summary
from project_repairs import repair_row, writable
from project_review import MODES, needed, strayed
from project_runtime import SETUP, contracts, load, ready_summary, snapshot, store, sync_plan
import test_project
from test_project import FINAL, LOCATIONS, MIDDLE, PRODUCT, QUESTIONS, SECOND
from test_project_roles import only_own_tests

PLAIN = {"ekran": False, "hassas": False}


@only_own_tests
class ReviewModes(test_project.ProjectRun):
    def label(self, state, **labels):
        """Write the labels as an approved plan would have carried them."""
        rows = registry(self.repo)["sira"]
        for row in rows:
            row.update(labels.get(row["id"], {}))
        self.set_rows(rows)
        state["plan"] = contracts(self.repo, queue_rows(self.repo)[0])
        store(self.root, self.repo, state)

    def reviewed(self, state):
        """Run the queue and say which jobs went to the reviewer."""
        seen = {}

        def attempt(root, repo, native, deadline):
            seen[native["spec"]["objective"]] = native["review"]
            return self.attempt(root, repo, native, deadline)
        self.assertEqual(self.run_queue(state, attempt)["status"], "ready")
        return seen

    def test_each_mode_sends_exactly_its_own_jobs(self):
        drafted = {"worker_drafts": {"x": {"is": "serbest", "durum": "alindi"}, "y": {"is": "düz", "durum": "bos"}}}
        rows = {"düz": PLAIN, "ekran": {**PLAIN, "ekran": True}, "hassas": {**PLAIN, "hassas": True}, "serbest": PLAIN,
                "etiketsiz": {}, "tam": {**PLAIN, "denetim": "tam", "sahiplik": ["sunucu.py"]},
                "yanlış": {**PLAIN, "sahiplik": ["sunucu.py", "public/Sayfa.HTML"]}, "son": {"tur": "son-denetim", "denetim": "tam"}, SETUP: {}}
        sent = {name: [key for key, row in rows.items() if needed({**drafted, "review_mode": name}, key, row)] for name in MODES}
        self.assertEqual(sent, {"kapali": [SETUP], "orta": ["ekran", "hassas", "serbest", "etiketsiz", "yanlış", "son", SETUP],
                                "max": list(rows)})
        self.assertEqual([needed(drafted, key, row) for key, row in rows.items()], [key in sent["orta"] for key in rows])
        repair = repair_row({"id": "b", "spec": "hassas"}, LOCATIONS, rows["hassas"])
        self.assertTrue(needed({}, repair["id"], repair))
        repair = repair_row({"id": "b", "spec": "düz"}, LOCATIONS, PLAIN)
        self.assertEqual([needed({"review_mode": name}, "b", repair) for name in MODES], [False, True, True])

    def test_a_job_starts_with_the_files_it_may_change_and_how_they_all_were(self):
        state, seen = self.install_plan(), []
        self.label(state, **{PRODUCT: PLAIN})
        self.write("baskasi.py", "1")

        def attempt(root, repo, native, deadline):
            if native["spec"]["objective"] == PRODUCT:
                seen.append(strayed(repo, native))
                for name in native["desk"]["yazabilir"]:
                    if name != LOCATIONS["bulgu_girdileri"]:
                        self.write(name, "yeni")
                seen.append(strayed(repo, native))
                self.write("baskasi.py", "2")
                self.write("fazladan.py", "1")
                seen.append(strayed(repo, native))
            return self.attempt(root, repo, native, deadline)
        self.assertEqual(self.run_queue(state, attempt)["status"], "ready")
        self.assertEqual(seen, [[], [], ["baskasi.py", "fazladan.py"]])
        rows = {"a": {"id": "a", "sahiplik": ["a.py"]}, "d": {"id": "d", "tur": "duzeltme", "depends_on": ["a"], "sahiplik": ["k.md"]}}
        self.assertIn("a.py", writable(LOCATIONS, "d", rows))

    def test_an_unreviewed_job_is_never_recorded_or_shown_as_reviewed(self):
        state = self.install_plan(second=True)
        self.label(state, **{PRODUCT: PLAIN, SECOND: {**PLAIN, "hassas": True}})
        self.assertEqual(self.reviewed(state), {PRODUCT: False, SECOND: True, MIDDLE: True, FINAL: True})
        state = load(self.root, self.repo)
        shown = snapshot(self.repo, state)
        self.assertEqual((shown["denetim_modu"], shown["denetlenmeyen_isler"]), ("orta", [PRODUCT]))
        marked = [line for line in ready_summary(self.repo, state).splitlines() if "bağımsız denetimden geçmedi" in line]
        self.assertEqual([line.split(" | ")[0] for line in marked], ["- " + PRODUCT])
        # The orchestrator is not told that somebody approved this job.
        told = [call.kwargs.get("system") for call in self.wake.call_args_list]
        self.assertEqual(told, [UNREVIEWED_SYSTEM, SYSTEM, instructions(direction=True)])
        self.assertNotIn("inceledi ve onayladı", UNREVIEWED_SYSTEM)

    def test_the_prototype_is_shown_with_the_same_warning(self):
        state = self.install_plan(second=True)
        self.label(state, **{PRODUCT: PLAIN})
        write_json(self.repo, QUESTIONS, [{**read_json(self.repo, QUESTIONS)[0], "yanit": None}])
        for mode, warned in (("orta", True), ("max", False)):
            state = {**state, "done": {}, "review_mode": mode}
            self.assertEqual(self.run_queue(state)["status"], "owner_question")
            self.assertEqual("Bağımsız denetimden geçmedi: " + PRODUCT in round_summary(self.repo, load(self.root, self.repo)), warned)

    def test_only_adding_the_sensitivity_label_leaves_a_finished_job_finished(self):
        state = self.install_plan()
        contract = state["plan"][PRODUCT]

        def replan(before, after):
            rows = registry(self.repo)["sira"]
            rows[0] = {**{k: v for k, v in rows[0].items() if k not in PLAIN}, **before}
            self.set_rows(rows)
            finished = contracts(self.repo, queue_rows(self.repo)[0])[PRODUCT]
            self.set_rows([{**rows[0], **after}, *rows[1:]])
            state.update(done={PRODUCT: {"contract": finished, "goal_id": "a"}}, jobs={SETUP: {"goal_id": "c" * 64}})
            sync_plan(self.root, self.repo, state, finished=SETUP, setup=True)
            return PRODUCT in state["done"] and state["done"][PRODUCT]["contract"] == state["plan"][PRODUCT] != contract
        self.assertTrue(replan({}, {"hassas": True}))
        self.assertTrue(replan({}, {"hassas": False}))
        for before, after in (({"hassas": True}, {"hassas": False}), ({}, {"ekran": False}), ({}, {"hassas": True, "zorluk": "orta"})):
            self.assertFalse(replan(before, after), after)

    def test_a_plan_without_labels_is_reviewed_as_before(self):
        self.assertEqual(set(self.reviewed(self.install_plan()).values()), {True})

    def command(self, *argv):
        with redirect_stdout(StringIO()), patch.object(project, "drive", return_value={"status": "paused", "reason": ""}):
            project.execute(self.root, self.repo, project.parser().parse_args(["run", "--minutes", "1", *argv]), time.monotonic())
        return load(self.root, self.repo).get("review_mode")

    def test_only_the_users_own_command_changes_the_mode_and_it_is_kept(self):
        self.install_plan()
        self.assertIsNone(self.command())
        self.assertEqual(self.command("--review-mode", "max"), "max")
        self.assertEqual(self.command(), "max")
        with patch.dict(os.environ, {goal.ENV: "a" * 64}), self.assertRaisesRegex(ValueError, "managed goal"):
            self.command("--review-mode", "kapali")
        with goal.lock(self.root, self.repo), self.assertRaises(OSError):  # The engine holds it while an agent works.
            self.command("--review-mode", "kapali")
        self.set_rows(registry(self.repo)["sira"], review_mode="kapali", denetim_modu="kapali")
        self.assertEqual(self.command(), "max")

    def test_switched_off_no_job_is_reviewed(self):
        state = self.install_plan()
        state["review_mode"] = "kapali"
        self.assertEqual(set(self.reviewed(state).values()), {False})
        self.assertEqual(snapshot(self.repo, load(self.root, self.repo))["denetlenmeyen_isler"], [PRODUCT, MIDDLE, FINAL])
