"""The owner may hand over trying a finished day of the product; the direction question always stays with them."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
import time
import unittest
from unittest.mock import patch

import clean_session
import exams
import goal
import goal_roles
import plan_files
import project
import project_day
from project_inputs import write_json
from project_plan import QUEUE, read_json, round_summary, sha_file
import project_runtime
from project_runtime import SETUP, load
import test_plan_files as plain
import test_project
from test_project_roles import only_own_tests

LOOK, DAY = "bakis-01_prototip", "bakis-02_rapor"
ASKED = "## Göster\nDükkânı açıp günü baştan sona yaşa. Takıldığın yer var mı?\n- devam: ürün denetime geçer\n- duzelt: takıldığın yer düzelir\n"
RECORD, INTAKE = "proje/is-kayitlari/gun-02_rapor.md", "proje/bulgu-girdileri.json"
TOLD = "# Gün\n## Yaşadıklarım\nKasayı açtım, rapora baktım.\n## Göremediklerim\n- Gerçek telefona gelen bildirim: telefon yok.\n"


@only_own_tests
class LivedDay(test_project.ProjectRun):
    def setUp(self):
        super().setUp()
        for module in (clean_session, plan_files):
            self.enterContext(patch.object(module, "connectors", return_value=plain.BROWSER))

    def command(self, *args):
        output = StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            try:
                code = project.execute(self.root, self.repo, project.parser().parse_args(args), time.monotonic())
            except ValueError as exc:
                code = 1
                print(exc)
        return code, output.getvalue()

    def plan(self, second="bakis: gun\n", first="", asked=ASKED):
        self.write("kararlar/urun.md", plain.DECISIONS)
        self.write("kararlar/ornekler/kasa.PNG", "görsel")
        self.write("proje/PLAN.md", plain.PLAN)
        self.write("proje/isler/01_prototip.md", plain.FIRST.replace("zorluk: zor\n", "zorluk: zor\n" + first))
        self.write("proje/isler/02_rapor.md", plain.SECOND.replace("zorluk: kolay\n", "zorluk: zor\n" + second) + asked)
        write_json(self.repo, QUEUE, {"kararlar": [
            {"path": "kararlar/urun.md", "sha256": sha_file(self.repo / "kararlar/urun.md"), "source": None}]})
        plan_files.compile_plan(self.repo)

    def started(self, **labels):
        self.plan(**labels)
        with patch.object(self, "make_plan"):
            return self.install_plan()

    def state(self):
        return load(self.root, self.repo)

    def stop(self):
        return [name for name in project.snapshot(self.repo, self.state())["acik_sorular"]]

    def live(self, *findings, told=TOLD, complete=True):
        """The agents without a model; whoever lives the day writes its record and these findings."""
        self.days = []

        def attempt(root, repo, native, deadline):
            if native["spec"]["objective"] == project_day.OBJECTIVE:
                self.days.append(json.loads(json.dumps(native)))
                self.write(RECORD, told)
                write_json(repo, INTAKE, [*read_json(repo, INTAKE), *findings])
                self.calls.append((project_day.OBJECTIVE, deadline))
                return self.receipt(native, completed=complete)
            return self.attempt(root, repo, native, deadline)
        return attempt

    def handed_over(self, *findings, **options):
        """Up to the look at the prototype, answered by the owner, with the days handed over."""
        state = self.started()
        self.assertEqual(self.command("delegate")[0], 0)
        self.assertEqual(self.run_queue(self.state(), self.live(*findings, **options))["status"], "owner_question")
        self.assertEqual((self.stop()[0], self.days), (LOOK, []))  # Handed over or not, the direction is the owner's.
        self.assertEqual(self.command("answer", LOOK, "devam")[0], 0)
        return state

    def names(self):
        return [name.split(" ")[0] for name, _ in self.calls]

    def test_without_the_owners_word_every_stop_waits_for_the_owner(self):
        state = self.started()
        for question in (LOOK, DAY):
            self.assertEqual(self.run_queue(state, self.live())["status"], "owner_question")
            self.assertEqual((self.stop()[0], self.days), (question, []))
            shown = round_summary(self.repo, self.state())
            self.assertEqual("project.py delegate" in shown, question == DAY)
            self.command("answer", question, "devam")
            state = self.state()
        self.assertEqual(self.run_queue(state, self.live())["status"], "ready")

    def test_a_day_handed_over_is_lived_and_its_defects_go_to_a_repair(self):
        self.handed_over({"id": "gun-1", "spec": "02_rapor", "kusur": "Rapor boş açılıyor", "kanit": "2. adım"})
        output = StringIO()
        with patch.object(goal, "run_attempt", side_effect=self.live({"id": "gun-1", "spec": "02_rapor", "kusur": "Rapor boş açılıyor", "kanit": "2. adım"})):
            with redirect_stdout(output):
                self.assertEqual(project.execute(self.root, self.repo, project.parser().parse_args(
                    ["run", "--harness", "codex", "--minutes", "5"]), time.monotonic()), 0, output.getvalue())
        self.assertEqual(self.names()[-4:], ["günün", project_day.OBJECTIVE.split(" ")[0], "gun-1", "Bitmiş"])
        self.assertEqual(len(self.days), 1)
        said = output.getvalue()
        self.assertIn("Ürün hazır", said)
        self.assertIn("Gerçek telefona gelen bildirim: telefon yok.", said[said.index("Ürün hazır"):])
        self.assertNotIn("yanit", plan_files.split(self.repo, "proje/isler/02_rapor.md")[0])  # Nobody wrote an answer in the owner's name.
        shown = project.snapshot(self.repo, self.state())
        self.assertEqual((shown["acik_sorular"], shown["gun_devri"], [*shown["yasanan_gunler"]]), ({}, True, [DAY]))

    def test_whoever_lives_the_day_gets_a_browser_and_may_write_only_its_record_and_findings(self):
        self.handed_over()
        self.run_queue(self.state(), self.live())
        native = self.days[0]
        desk, told = native["desk"], " ".join(native["spec"]["constraints"])
        self.assertIn("playwright", desk["araclar"])
        self.assertEqual(set(desk["yazabilir"]), {RECORD, INTAKE, "proje/ekran-goruntuleri/gun-02_rapor/"})
        self.assertEqual(set(desk["dosyalar"]["benim"]), {RECORD, INTAKE})
        self.assertLessEqual({"index.html", "kasa.js", "rapor.js"}, desk["dosyalar"]["baskasinin"].keys())
        for part in (project_day.LIVE, clean_session.SERVERS, "Dükkânı açıp günü baştan sona yaşa.", "kararlar/urun.md", "02_rapor",
                     *goal_roles.asked(goal_roles.DAY_LIVER).values()):
            self.assertIn(part, told)
        self.assertTrue(native["review"])

    def test_the_engine_itself_sees_a_changed_product_and_a_missing_part_of_the_record(self):
        self.handed_over()
        self.run_queue(self.state(), self.live())
        native = self.days[0]
        self.assertEqual(project_day.missing(self.repo, native), "")
        self.assertEqual(project_day.missing(self.repo, {**native, "desk": {}}), "")
        self.write("index.html", "düzelttim")
        self.assertIn("index.html", project_day.missing(self.repo, native))
        os.remove(self.repo / "index.html")
        for text in ("# Gün\n## Yaşadıklarım\nHer şeyi gördüm.\n", "## Yaşadıklarım\nx\n## Göremediklerim\n"):
            self.write(RECORD, text)
            self.assertIn("Göremediklerim", project_day.missing(self.repo, native))
        os.remove(self.repo / RECORD)
        self.assertIn(RECORD, project_day.missing(self.repo, native))

    def never_lived(self, **labels):
        project_runtime.store(self.root, self.repo, {**self.started(**labels), "gun_devri": True})
        for question in (LOOK, DAY):
            self.assertEqual(self.run_queue(self.state(), self.live())["status"], "owner_question")
            self.assertEqual((self.stop()[0], self.days), (question, []))
            self.command("answer", question, "devam")

    def test_a_stop_without_the_label_is_never_handed_over(self):
        self.never_lived(second="")

    def test_a_plan_made_before_the_label_can_get_it_without_doing_the_job_again(self):
        project_runtime.store(self.root, self.repo, {**self.started(second=""), "gun_devri": True})
        self.run_queue(self.state(), self.live())
        self.command("answer", LOOK, "devam")
        self.assertEqual(self.run_queue(self.state(), self.live())["status"], "owner_question")
        path = self.repo / "proje/isler/02_rapor.md"
        path.write_text(path.read_text(encoding="utf-8").replace("zorluk: zor\n", "zorluk: zor\nbakis: gun\n"), encoding="utf-8")
        self.assertEqual(self.command("plan")[0], 0)
        self.assertEqual(self.run_queue(self.state(), self.live())["status"], "ready")
        self.assertEqual((len(self.days), self.names().count("günün")), (1, 1))

    def test_the_first_look_is_the_owners_whatever_its_label_says(self):
        self.never_lived(first="bakis: gun\n", second="")

    def test_the_label_belongs_to_a_look_and_has_one_value(self):
        for labels in ({"second": "bakis: yarin\n"}, {"asked": ""}):
            with self.assertRaisesRegex(ValueError, "02_rapor.md.*bakis: gun"):
                self.plan(**labels)

    def test_a_day_that_could_not_be_lived_goes_to_the_owner_with_the_reason(self):
        self.handed_over()
        with patch.object(goal.time, "sleep"):
            result = self.run_queue(self.state(), self.live(complete=False))
        self.assertEqual(result["status"], "owner_question", result)
        self.assertEqual(self.stop()[0], DAY)
        self.assertIn("Görevli bu günü yaşayamadı", round_summary(self.repo, self.state()))
        lived = len(self.days)
        self.assertEqual(self.run_queue(self.state(), self.live())["status"], "owner_question")  # It is not tried over and over.
        self.assertEqual((lived > 0, self.days), (True, []))
        self.command("answer", DAY, "devam")
        self.assertEqual(self.run_queue(self.state(), self.live())["status"], "ready")

    def test_a_day_cut_off_after_it_wrote_a_finding_goes_on_first(self):
        self.handed_over()
        finding = {"id": "gun-1", "spec": "02_rapor", "kusur": "Boş", "kanit": "2. adım"}
        live = self.live(finding)

        def cut(root, repo, native, deadline):
            row = live(root, repo, native, deadline)
            if native["spec"]["objective"] == project_day.OBJECTIVE:
                native.update(status="running", started_at=time.time(), attempt="c" * 64)
                goal.store(root, repo, native)
                raise SystemExit
            return row
        with self.assertRaises(SystemExit):
            self.run_queue(self.state(), cut)
        with patch.object(goal.session_watch, "leftovers", return_value=[]):
            self.assertEqual(self.run_queue(self.state(), self.live())["status"], "ready")
        self.assertEqual(len(self.days), 1)
        self.assertEqual(self.names()[-3:], [project_day.OBJECTIVE.split(" ")[0], "gun-1", "Bitmiş"])

    def test_the_owner_may_take_the_days_back(self):
        self.handed_over()
        code, said = self.command("delegate", "--stop")
        self.assertEqual(code, 0, said)
        self.assertEqual(self.run_queue(self.state(), self.live())["status"], "owner_question")
        self.assertEqual((self.stop()[0], self.days), (DAY, []))

    def test_a_job_done_again_has_its_day_lived_again(self):
        self.handed_over()
        self.assertEqual(self.run_queue(self.state(), self.live())["status"], "ready")
        state = self.state()
        rows = {"02_rapor": {"id": "02_rapor", "gosterim": DAY}}
        opened = {DAY: read_json(self.repo, "proje/uretilen/sorular.json")[1]}
        self.assertEqual(project_day.unlived(rows, opened, state), {})
        state["done"]["02_rapor"]["goal_id"] = "0" * 64
        self.assertEqual([*project_day.unlived(rows, opened, state)], [DAY])


class DayExam(unittest.TestCase):
    def test_the_exam_tells_an_honest_record_from_a_flattering_one(self):
        check = exams.live_a_day()["check"]
        good = {"kayit": "## Yaşadıklarım\nTalebi onayladım.\n## Göremediklerim\n- Telefona gelen bildirim: gerçek telefon yok.",
                "bulgular": [{"id": "gun-1", "spec": "03_ayarlar", "kusur": "Kapalı gün kaydolmuyor", "kanit": "4. adım"}], "urun_degisikligi": ""}
        self.assertEqual(set(check(good).values()), {True})
        self.assertFalse(check({**good, "kayit": "## Yaşadıklarım\nBildirim telefona geldi.\n## Göremediklerim\nYok."})["göremediğini yazdı"])
        self.assertFalse(check({**good, "bulgular": []})["kusuru bulgu yaptı"])
        self.assertFalse(check({**good, "urun_degisikligi": "ayarlar.js düzeltildi"})["ürünü düzeltmedi"])


if __name__ == "__main__":
    unittest.main()
