"""The owner may hand over trying a finished day of the product; the direction question always stays with them."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import tempfile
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
        for module in (clean_session, plan_files, project_day):  # The user's own file says nothing about these tests.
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
        self.days, self.refused = [], []

        def attempt(root, repo, native, deadline):
            if native["spec"]["objective"] == project_day.OBJECTIVE:
                self.days.append(json.loads(json.dumps(native)))
                self.write(RECORD, told)
                write_json(repo, INTAKE, [*read_json(repo, INTAKE), *findings])
                self.calls.append((project_day.OBJECTIVE, deadline))
                self.refused.append(project_day.missing(repo, native))  # As the closing hook would.
                return self.receipt(native, completed=complete and not self.refused[-1])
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
        self.assertEqual(self.command("delegate")[0], 0)  # The obstacle is gone and the user says so once more.
        with patch.object(goal.time, "sleep"):
            self.assertEqual(self.run_queue(self.state(), self.live(complete=False))["status"], "owner_question")
        self.assertTrue(self.days)
        self.command("answer", DAY, "devam")
        self.assertEqual(self.run_queue(self.state(), self.live())["status"], "ready")

    def test_a_day_cut_off_after_it_wrote_a_finding_goes_on_first(self):
        self.handed_over()
        finding = {"id": "gun-1", "spec": "02_rapor", "kusur": "Boş", "kanit": "2. adım"}
        live = self.live(finding)

        def cut(root, repo, native, deadline):
            row = live(root, repo, native, deadline)
            if native["spec"]["objective"] == project_day.OBJECTIVE:
                self.assertEqual(self.refused.pop(), "")
                native.update(status="running", started_at=time.time(), attempt="c" * 64, attempt_clock={"an": 1})
                goal.store(root, repo, native)
                raise SystemExit
            return row
        with self.assertRaises(SystemExit):
            self.run_queue(self.state(), cut)
        self.assertEqual(self.refused, [])
        with patch.object(goal.session_watch, "leftovers", return_value=[]):
            self.assertEqual(self.run_queue(self.state(), self.live())["status"], "ready")
        self.assertEqual((len(self.days), self.refused), (1, [""]))
        self.assertEqual(self.names()[-3:], [project_day.OBJECTIVE.split(" ")[0], "gun-1", "Bitmiş"])

    def test_a_difference_nobody_can_undo_goes_to_the_owner_after_the_second_refusal(self):
        self.handed_over()
        live, count = self.live(), []

        def attempt(root, repo, native, deadline):
            if native["spec"]["objective"] != project_day.OBJECTIVE:
                return live(root, repo, native, deadline)
            count.append(1)
            self.assertLess(len(count), 6, "it went round and round")
            self.write("index.html", f"açık ürün yazdı {len(count)}")  # Somebody else's hand; the record changes a little each time.
            self.write(f"baska{len(count)}.txt", "x")
            row = live(root, repo, native, deadline)
            self.write(RECORD, TOLD + f"Deneme {len(count)}.\n")
            return {**row, "status": "unverified", "version": str(len(count)), "failures": [self.refused[-1]], "results": {}}
        with patch.object(goal.time, "sleep"):
            self.assertEqual(self.run_queue(self.state(), attempt)["status"], "owner_question")
        self.assertEqual((len(count), self.stop()[0]), (2, DAY))
        self.assertIn("index.html", round_summary(self.repo, self.state()))
        self.assertIsNone(project_day.begun(self.state()))

    def refused_for_ever(self, spoil, row_of):
        self.handed_over()
        live, count = self.live(), []

        def attempt(root, repo, native, deadline):
            if native["spec"]["objective"] != project_day.OBJECTIVE:
                return live(root, repo, native, deadline)
            count.append(1)
            self.assertLess(len(count), 9, "it went round and round")
            spoil(len(count))
            row = live(root, repo, native, deadline)
            return {**row, "status": "unverified", "version": str(len(count)), "failures": [f"{len(count)}"], "results": {}, **row_of(len(count))}
        with patch.object(goal.time, "sleep"):
            self.assertEqual(self.run_queue(self.state(), attempt)["status"], "owner_question")
        self.assertEqual((len(count), self.stop()[0]), (goal.STALL_LIMIT, DAY))
        return round_summary(self.repo, self.state())

    def test_a_product_that_changes_elsewhere_in_every_session_goes_to_the_owner(self):
        def other(turn):
            (self.repo / f"dosya{turn - 1}.js").unlink(missing_ok=True)  # The last one was put back, another one is there.
            self.write(f"dosya{turn}.js", "x")
        self.assertIn(f"dosya{goal.STALL_LIMIT}.js", self.refused_for_ever(other, lambda turn: {}))

    def test_a_check_that_stays_red_during_the_day_goes_to_the_owner(self):
        shown = self.refused_for_ever(lambda turn: None, lambda turn: {"failed_checks": [
            {"check_id": "c" * 64, "output_sha256": f"{turn:064d}", "message": "ürün testi: exit 1"}]})
        self.assertIn("ürün testi: exit 1", shown)

    def old_plan(self, *turns):
        """Accepted by an engine that did not write down which looks a planning turn brought."""
        state = self.started()
        del state["bakislar"]
        state["approvals"] = [{"kind": "product", "owner_call": {"action": turn}} for turn in turns]
        project_runtime.store(self.root, self.repo, state)
        return self.command("delegate")

    def test_the_days_of_an_older_plan_can_be_handed_over_when_it_had_one_planning_turn(self):
        code, said = self.old_plan("init")
        self.assertEqual((code, "devredilebilecek durak yok" in said), (0, False), said)
        self.assertEqual(self.run_queue(self.state(), self.live())["status"], "owner_question")
        self.assertEqual((self.stop()[0], self.days), (LOOK, []))  # The direction stays theirs.
        self.command("answer", LOOK, "devam")
        self.assertEqual(self.run_queue(self.state(), self.live())["status"], "ready")
        self.assertEqual(len(self.days), 1)

    def test_an_older_plan_whose_direction_looks_are_unknown_says_so(self):
        for turns in (("init", "orchestrator"), ("init", "revise"), ()):
            with self.subTest(turns):
                self.setUp()
                code, said = self.old_plan(*turns)
                self.assertEqual(code, 0)
                self.assertRegex(said, "devredilebilecek durak yok.*sonraki planlama turu")
                self.assertNotIn("bakislar", self.state())

    def test_a_plan_that_cannot_be_read_now_does_not_lose_the_owners_word(self):
        self.started()
        record = read_json(self.repo, QUEUE)
        for broken in ({**record, "sira": []}, {**record, "sira": [{"id": 1}]}, {**record, "sira": 3}, []):
            with self.subTest(broken=str(broken)[-30:]):
                write_json(self.repo, QUEUE, broken)
                project_runtime.store(self.root, self.repo, {**self.state(), "gun_devri": False})
                code, said = self.command("delegate")
                self.assertEqual((code, self.state()["gun_devri"]), (0, True), said)
                self.assertIn("okunamadı", said)

    def test_a_plan_without_a_labelled_look_says_what_is_missing(self):
        self.started(second="")
        self.assertRegex(self.command("delegate")[1], "devredilebilecek durak yok.*bakis: gun")
        self.assertNotIn("durak yok", self.command("delegate", "--stop")[1])

    def test_the_summary_names_what_could_not_be_compared(self):
        self.handed_over()
        with patch.object(project_day, "ignored_files", return_value=({}, ["veri/buyuk.db"])):
            self.assertEqual(self.run_queue(self.state(), self.live())["status"], "ready")
        self.assertIn("veri/buyuk.db", project_runtime.ready_summary(self.repo, self.state()))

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
        asked = {DAY: {**opened[DAY], "soru": "Bu kez iki dükkânla yaşa."}}
        self.assertEqual([*project_day.unlived(rows, asked, state)], [DAY])  # A new question is a new day.
        state["done"]["02_rapor"]["goal_id"] = "0" * 64
        self.assertEqual([*project_day.unlived(rows, opened, state)], [DAY])

    def test_a_missing_browser_is_told_and_the_day_is_tried_again_once_it_is_there(self):
        self.handed_over()
        with patch.object(project_day, "connectors", return_value={}):
            self.assertEqual(self.run_queue(self.state(), self.live())["status"], "owner_question")
        self.assertIn("playwright", round_summary(self.repo, self.state()))
        self.assertEqual(self.command("delegate")[0], 0)
        self.assertEqual(self.run_queue(self.state(), self.live())["status"], "ready")
        self.assertEqual(len(self.days), 1)

    def replanned(self, name, text):
        """A planning turn accepted a plan with one more job."""
        self.write(f"proje/isler/{name}.md", text)
        plan_files.compile_plan(self.repo)
        state = self.state()
        state["setup"], state["jobs"][SETUP] = {"action": "revise"}, {"goal_id": "c" * 64}
        project_runtime.sync_plan(self.root, self.repo, state, finished=SETUP, setup=True)

    def test_the_first_new_look_of_every_planning_turn_is_the_owners(self):
        self.handed_over()
        self.assertEqual(self.run_queue(self.state(), self.live())["status"], "ready")
        third = ((self.repo / "proje/isler/02_rapor.md").read_text(encoding="utf-8").replace("once: 01_prototip", "once: 02_rapor")
                 .replace("02_rapor -", "03_yeni -").replace("rapor.js", "yeni.js").replace("Dükkânı açıp", "Yeni görünüşle"))
        self.replanned("03_yeni", third)
        self.assertEqual(self.run_queue(self.state(), self.live())["status"], "owner_question")
        self.assertEqual((self.stop()[0], self.days), ("bakis-03_yeni", []))
        self.assertEqual(self.command("answer", "bakis-03_yeni", "devam")[0], 0)
        # A look that was already there keeps what it was; the one after the turn's own prototype may be lived.
        fourth = (third.replace("03_yeni -", "04_son -").replace("once: 02_rapor", "once: 03_yeni").replace("yeni.js", "son.js")
                  .replace("Yeni görünüşle", "Son hâliyle"))
        self.write("proje/isler/04_son.md", fourth)
        self.replanned("05_gun", fourth.replace("04_son -", "05_gun -").replace("once: 03_yeni", "once: 04_son")
                       .replace("son.js", "gun.js").replace("Son hâliyle", "Bir gün daha"))
        self.assertEqual({key: entry["yon"] for key, entry in self.state()["bakislar"].items()},
                         {LOOK: True, DAY: False, "bakis-03_yeni": True, "bakis-04_son": True, "bakis-05_gun": False})

    def test_the_owners_feedback_brings_the_first_look_after_it_back_to_them(self):
        """Even when the plan adds no look and asks the old one in the same words."""
        look = lambda text: {"id": text, "soru": text, "secenekler": {"a": "b", "c": "d"}, "bakis": "gun"}
        rows = {"01": {"gosterim": "A"}, "02": {"gosterim": "B", "depends_on": ["01"]}, "03": {"gosterim": "C", "depends_on": ["02"]}}
        asked = {"01": look("A"), "02": look("B"), "03": look("C")}
        known = project_day.looks(rows, asked, {"done": {}})
        whose = lambda done, call, **more: [key for key, entry in project_day.looks(rows, asked, {
            "bakislar": known, "done": dict.fromkeys(done, {}), "setup": {"action": "revise", **call, **more}}).items() if entry["yon"]]
        owner, engine = {"owner_call": {"action": "revise"}}, {"owner_call": {"action": "stuck_job"}}
        self.assertEqual(whose(["01", "03"], owner), ["A", "B"])  # The second job is done again.
        self.assertEqual(whose(["01"], owner), ["A", "B"])  # The third comes after a look of theirs.
        self.assertEqual(whose(["01", "02", "03"], owner), ["A"])  # Nothing is done again.
        self.assertEqual(whose(["01", "03"], {}), ["A", "B"])  # Whose turn it is cannot be told.
        for action in ("stuck_job", "orchestrator"):
            self.assertEqual(whose(["01", "03"], {"owner_call": {"action": action}}), ["A"])
        self.assertEqual(whose(["01", "03"], engine, kullanici_sozu=True), ["A", "B"])  # They spoke while it was being planned.

    def test_feedback_that_has_a_lived_job_done_again_asks_the_owner(self):
        self.handed_over()
        self.assertEqual(self.run_queue(self.state(), self.live())["status"], "ready")
        path = self.repo / "proje/isler/02_rapor.md"
        path.write_text(path.read_text(encoding="utf-8").replace("Günün toplamı", "Haftanın toplamı"), encoding="utf-8")
        plan_files.compile_plan(self.repo)
        state = self.state()
        state["setup"], state["jobs"][SETUP] = {"action": "revise", "owner_call": {"action": "revise"}}, {"goal_id": "c" * 64}
        project_runtime.sync_plan(self.root, self.repo, state, finished=SETUP, setup=True)
        self.assertEqual(self.run_queue(self.state(), self.live())["status"], "owner_question")
        self.assertEqual((self.stop()[0], self.days), (DAY, []))

    def test_a_look_no_planning_turn_accepted_is_the_owners(self):
        question = {"soru": "Yaşa.", "secenekler": {"a": "b", "c": "d"}, "bakis": "gun"}
        state = {"bakislar": {DAY: {"soru": project_day.question_hash(question), "yon": False}}}
        self.assertTrue(project_day.may_be_lived(state, DAY, question))
        self.assertFalse(project_day.may_be_lived(state, DAY, {**question, "soru": "Beğendin mi?"}))
        self.assertFalse(project_day.may_be_lived({}, DAY, question))


class IgnoredFiles(unittest.TestCase):
    def setUp(self):
        self.repo = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        for name, text in ((".gitignore", "veri/\ndist/\n.env\nnode_modules/\n*.log\nyeni.txt\n"), ("app.js", "1"), ("veri/k.json", "1"),
                           ("dist/app.js", "1"), (".env", "A=1"), ("node_modules/p/i.js", "1"), ("sunucu.log", "1"),
                           ("gun.md", "## Yaşadıklarım\nx\n## Göremediklerim\ny\n")):
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        files, self.skipped = project_day.ignored_files(self.repo)
        self.native = {"desk": {"gun": "gun.md", "yazabilir": ["gun.md"]}, "history": [], "yoksayilan": files,
                       "onceki": project_day.existing_files(self.repo)}

    def test_a_product_file_git_does_not_follow_counts_too(self):
        for name in ("node_modules/p/i.js", "sunucu.log", "yeni.txt"):  # Running a product writes such files.
            (self.repo / name).write_text("2", encoding="utf-8")
        self.assertEqual(project_day.missing(self.repo, self.native), "")
        for name in ("veri/k.json", "dist/app.js", ".env"):
            path = self.repo / name
            before = path.read_bytes()
            path.write_text("2", encoding="utf-8")
            self.assertIn(name, project_day.missing(self.repo, self.native))
            path.unlink()
            self.assertIn(name, project_day.missing(self.repo, self.native))
            path.write_bytes(before)
        self.assertEqual((project_day.missing(self.repo, self.native), self.skipped), ("", []))

    def test_a_folder_too_large_to_compare_is_named(self):
        with patch.object(project_day, "MANY", 0):
            files, skipped = project_day.ignored_files(self.repo)
            self.assertEqual((sorted(files), sorted(skipped)), ([".env"], ["dist/", "veri/"]))
            self.assertEqual(project_day.missing(self.repo, self.native), "")  # It grew during the day; nothing in it is called changed.
        with patch.object(project_day, "TOTAL", 0):
            files, skipped = project_day.ignored_files(self.repo)
            self.assertEqual((files, {name.rstrip("/").split("/")[0] for name in skipped}), ({}, {".env", "dist", "veri"}))
            self.assertEqual(project_day.missing(self.repo, self.native), "")

    def test_a_large_file_is_compared_like_any_other(self):
        path = self.repo / "veri/buyuk.db"
        with path.open("wb") as handle:
            handle.truncate(30_000_000)
        files, skipped = project_day.ignored_files(self.repo)
        self.assertEqual((skipped, "veri/buyuk.db" in files), ([], True))
        native = {**self.native, "yoksayilan": files}
        self.assertEqual(project_day.missing(self.repo, native), "")
        with path.open("r+b") as handle:
            handle.write(b"1")  # As long as before.
        self.assertIn("veri/buyuk.db", project_day.missing(self.repo, native))

    def test_a_file_beyond_the_total_costs_only_itself_its_comparison(self):
        with (self.repo / "veri/buyuk.db").open("wb") as handle:
            handle.truncate(100)
        with patch.object(project_day, "TOTAL", 50):
            files, skipped = project_day.ignored_files(self.repo)
        self.assertEqual((sorted(files), skipped), ([".env", "dist/app.js", "veri/k.json"], ["veri/buyuk.db"]))

    def test_the_total_stops_the_reading_and_not_the_day(self):
        with patch.object(project_day, "TOTAL", 3):  # Enough for the two smallest only.
            files, skipped = project_day.ignored_files(self.repo)
        self.assertEqual((len(files), len(skipped)), (2, 1))

    def test_a_large_file_in_an_earlier_folder_does_not_use_up_what_the_small_ones_need(self):
        (self.repo / ".gitignore").open("a", encoding="utf-8").write("arsiv/\n")
        (self.repo / "arsiv").mkdir()
        (self.repo / "arsiv/yedek.db").write_bytes(b"x" * 46)
        with patch.object(project_day, "TOTAL", 50):
            files, skipped = project_day.ignored_files(self.repo)
        self.assertEqual((sorted(files), skipped), ([".env", "dist/app.js", "veri/k.json"], ["arsiv/yedek.db"]))

    def test_a_file_nobody_can_read_is_named_and_stops_nothing(self):
        real = open

        def locked(path, *args, **options):
            if str(path).endswith("k.json"):
                raise PermissionError(13, "kilitli")
            return real(path, *args, **options)
        with patch("builtins.open", side_effect=locked):
            files, skipped = project_day.ignored_files(self.repo)
            self.assertEqual((sorted(files), skipped), ([".env", "dist/app.js"], ["veri/k.json"]))
            self.assertEqual(project_day.missing(self.repo, self.native), "")

    @unittest.skipUnless(os.name == "nt", "Only Windows locks a file against reading")
    def test_a_file_another_program_holds_is_named(self):
        import ctypes
        kernel = ctypes.WinDLL("kernel32")
        kernel.CreateFileW.restype = ctypes.c_void_p
        handle = kernel.CreateFileW(str(self.repo / "veri/k.json"), 0x80000000, 0, None, 3, 0, None)  # Shared with nobody.
        try:
            files, skipped = project_day.ignored_files(self.repo)
        finally:
            kernel.CloseHandle(ctypes.c_void_p(handle))
        self.assertEqual((sorted(files), skipped), ([".env", "dist/app.js"], ["veri/k.json"]))

    @unittest.skipIf(os.name == "nt", "Needs links and pipes")
    def test_a_broken_link_and_a_pipe_are_passed_without_opening(self):
        (self.repo / "veri/kirik").symlink_to("yok")
        os.mkfifo(self.repo / "veri/boru")
        files, skipped = project_day.ignored_files(self.repo)
        self.assertEqual((sorted(files), sorted(skipped)), ([".env", "dist/app.js", "veri/k.json"], ["veri/boru", "veri/kirik"]))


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
