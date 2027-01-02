"""Trial of 1 January 2027: a repair's reviewer refused the fix in the product file, because the text named only the evidence file."""
from unittest.mock import patch

import goal
import project_repairs
import project_runtime
import test_project
from project_inputs import write_json
from project_orchestrator import record_path
from project_plan import queue_rows, read, registry
from project_repairs import definition, job_desk, reconcile, repair_files, repair_row
from project_runtime import load
from test_project import FINAL, INTAKE, LOCATIONS, MIDDLE, PRODUCT
from test_project_roles import only_own_tests

FILE = "src/İş 0.py"
OPENING = "Yazacağın dosyalar: "


def told_files(spec):
    line, = [text for text in spec["constraints"] if text.startswith(OPENING)]
    return line


def earlier_engine():
    """The engine that named only the repair's own file."""
    return patch.object(project_repairs, "mended", return_value=[], create=True)


@only_own_tests
class RepairScope(test_project.ProjectRun):
    def opened(self, key, spec):
        """The plan with a new repair of this finished job in it."""
        rows, final = queue_rows(self.repo)
        found = {**self.finding(key), "spec": spec}
        queued, _, _ = reconcile(self.repo, rows, final, {}, {key: found}, {}, {spec}, LOCATIONS)
        self.set_rows(queued)
        rows = {row["id"]: row for row in queued}
        return repair_row(found, LOCATIONS, rows[spec]), rows

    def repairs(self):
        """A repair and a repair of that repair, each with the files the engine lets it change."""
        self.install_plan()
        first, _ = self.opened("one", PRODUCT)
        second, rows = self.opened("two", first["id"])  # A repair of a repair reaches the same product file.
        for row in (first, second):
            allowed = job_desk(self.repo, {"paths": LOCATIONS}, row["id"], rows)["yazabilir"]
            files = [name for name in allowed if name not in (record_path(LOCATIONS, row["id"]), INTAKE)]
            self.assertIn(FILE, files)
            yield row, files

    def test_the_text_of_a_repair_names_every_file_the_engine_lets_it_change(self):
        for row, files in self.repairs():
            with self.subTest(row["id"]):
                line = told_files(definition(self.repo, row, LOCATIONS))
                self.assertTrue(line.startswith(OPENING + ", ".join(files) + ". "), line)
                self.assertIn("İlk dosya bu düzeltmenin kanıt dosyasıdır", line)  # Not the job's record, which the next line names.
                self.assertIn("'Sahip Olunan Dosyalar' bölümü", line)  # Contracts written earlier name only the evidence there.

    def test_a_new_repair_contract_names_the_same_files(self):
        for row, files in self.repairs():
            with self.subTest(row["id"]):
                contract = read(self.repo, row["spec"]).split("## Sahip Olunan Dosyalar")[1].split("\n## ")[0]
                self.assertEqual([text[3:-1] for text in contract.splitlines() if text.startswith("- ")], files)

    def test_a_product_job_and_a_repair_without_product_files_are_told_as_before(self):
        self.install_plan()
        audit, rows = self.opened("one", MIDDLE)
        self.assertEqual(told_files(definition(self.repo, rows[PRODUCT], LOCATIONS)), f"{OPENING}{FILE}.")
        self.assertEqual(told_files(definition(self.repo, audit, LOCATIONS)), f"{OPENING}{audit['sahiplik'][0]}.")

    def test_a_project_with_a_started_and_a_waiting_repair_goes_on_after_the_update(self):
        state, told = self.install_plan(), []

        def before(root, repo, native, deadline):
            objective = native["spec"]["objective"]
            if objective.startswith("one "):
                raise goal.TurnInterrupted("Bilgisayar kapandı")
            if objective == FINAL:
                write_json(repo, INTAKE, [self.finding("one"), self.finding("two")])
                return self.receipt(native, completed=False)
            return self.receipt(native)

        def after(root, repo, native, deadline):
            told.append((native["spec"]["objective"].split(" ")[0], FILE in str(native["spec"]["constraints"])))
            return self.receipt(native)

        with patch.object(project_runtime, "approve_product"):
            with earlier_engine():
                self.assertEqual(self.run_queue(state, before)["status"], "interrupted")
            native = goal.load(self.root, self.repo)
            native.update(status="paused", started_at=None)
            goal.store(self.root, self.repo, native)
            contracts = {row["spec"]: read(self.repo, row["spec"]) for row in registry(self.repo)["sira"] if row.get("tur") == "duzeltme"}
            self.assertEqual((len(contracts), FILE in str(contracts)), (2, False))
            result = self.run_queue(load(self.root, self.repo), after)
        self.assertEqual(result["status"], "ready", result)
        # The started one finishes with the text it was approved with.
        self.assertEqual(told, [("one", False), ("two", True), (FINAL.split(" ")[0], False)])
        self.assertEqual({name: read(self.repo, name) for name in contracts}, contracts)

    def test_a_contract_written_just_before_the_update_is_kept_and_a_changed_one_refused(self):
        self.install_plan()
        rows, _ = queue_rows(self.repo)
        row = repair_row(self.finding(), LOCATIONS, rows[PRODUCT])
        given = (self.repo, row, self.finding(), rows[PRODUCT], LOCATIONS)
        with earlier_engine():
            repair_files(*given)
        text = read(self.repo, row["spec"])
        repair_files(*given)
        self.assertEqual(read(self.repo, row["spec"]), text)
        self.write(row["spec"], text + "\nBaşka kural.\n")
        with self.assertRaisesRegex(ValueError, "yönetilmeyen değişiklik"):
            repair_files(*given)
