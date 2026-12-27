"""The shape of the product and the owner's own words reach the maker and the reviewer of every job, and the final audit."""
import json
from pathlib import Path
import unittest

import clean_session
import goal_roles
import owner_words
import plan_files
import project_day
import project_inputs
import project_loop_work
import project_repairs
from project_orchestrator import with_notes
import project_workers
from project_plan import QUEUE, check, queue_rows, registry, sha_file
import test_plan_files as plain
from test_project_roles import only_own_tests

SHAPE = "Akşam açılır, gün tek ekranda görünür.\n\n- defter gibi sade. Sözü: \"defter gibi olsun\""
POINTS = plain.SECOND.replace("## Yazar", "## Kullanıcının sözleri\n- `kararlar/urun.md`: Kapsam\n## Yazar")


@only_own_tests
class ShapeInJobs(plain.PlainPlan):
    def decide(self, text):
        self.write("kararlar/urun.md", text)
        record = registry(self.repo)
        record["kararlar"][0]["sha256"] = sha_file(self.repo / "kararlar/urun.md")
        (self.repo / QUEUE).write_text(json.dumps(record), encoding="utf-8")

    def compiled(self):
        plan_files.compile_plan(self.repo)
        check(self.repo, setup=True)
        return queue_rows(self.repo)[0], registry(self.repo)["kayitlar"]

    def sides(self, row, locations):
        """What the agent of this row and its reviewer are given."""
        spec = project_repairs.definition(self.repo, row, locations)
        state = {"spec": spec, "role": goal_roles.JOB if row.get("tur", "urun") in project_repairs.JOB_KINDS else None, "desk": {},
                 "history": [], "prompt_format": 4, "attempt": "a"}
        return "\n".join(goal_roles.constraints_for(state, reviewer=False)), "\n".join(goal_roles.constraints_for(state, reviewer=True)), spec

    def test_every_job_its_repair_and_the_final_audit_see_the_whole_shape(self):
        self.decide(plain.DECISIONS + f"## Şekil\n<!-- not -->{SHAPE}\n")
        rows, locations = self.compiled()
        repair = project_repairs.repair_row({"id": "x", "spec": "02_rapor"}, locations, rows["02_rapor"])
        project_repairs.repair_files(self.repo, repair, {"id": "x", "kusur": "k", "kanit": "k"}, rows["02_rapor"], locations)
        for row in (rows["01_prototip"], rows["02_rapor"], repair, rows["son-denetim"]):
            maker, reviewer, _ = self.sides(row, locations)
            with self.subTest(row["id"]):
                for text in (maker, reviewer):
                    self.assertEqual(text.count(SHAPE), 1)
                    self.assertNotIn("Hesap açılmaz.", text)  # The other decisions are still not read out.
                fair = "başka işlere düşen kısmının bu işte bulunmaması kusur değildir"
                self.assertEqual((fair in reviewer, fair in maker), (row["id"] != "son-denetim", False))
                # What the user did not think of is left to the maker, and its reviewer knows that.
                touch, allowed = "şekle uyanı seçmekte serbestsin", "kendi katkısı olarak yazılan ayrıntı kusur değildir"
                makes = row.get("tur", "urun") == "urun"  # A repair is told to choose nothing new.
                self.assertEqual((touch in maker, allowed in reviewer, allowed in maker), (makes, makes, False))
                self.assertEqual("sözleşmendeki kadardır" in maker, row["id"].startswith("duzeltme-"))  # It would take the freedom back.
                # A new feature is the planner's to add: it sees all jobs. A job only suggests one.
                self.assertEqual(("aklına geleni kaydına öneri olarak yaz" in maker, "sözleşmede olmayan yeni özellik" in reviewer), (makes, makes))
                self.assertNotIn("özellik de olabilir", maker + reviewer)
                for told in ("şekle uyan ayrıntı uyumsuzluk değildir", "planı yazanın kendi katkısı", "`katki: evet`", "hiçbir sözleşmede olmayan yeni özelliği yaz"):
                    self.assertEqual(told in maker, row["id"] == "son-denetim")
        self.assertIn("projenin kalanını ve diğer işleri okuma", goal_roles.JOB_INSTRUCTIONS)
        free = project_workers.task_text(self.repo, rows["02_rapor"], "kayit.md")
        self.assertEqual((free.count(SHAPE), free.count("seçmekte serbestsin")), (1, 1))

    def test_a_project_without_the_section_is_told_nothing_about_it(self):
        rows, locations = self.compiled()
        for row in rows.values():
            for text in self.sides(row, locations)[:2]:
                self.assertNotIn("Ürünün bütünü", text)
                self.assertNotIn("dokunuş", text)
                self.assertNotIn("serbestsin", text)
                self.assertNotIn("zihnindeki şekl", text)
        self.assertNotIn("Ürünün bütünü", project_workers.task_text(self.repo, rows["02_rapor"], "kayit.md"))

    def test_a_shape_grown_too_long_is_given_back_in_the_turn_that_may_write_it(self):
        self.decide(plain.DECISIONS + "## Şekil\n" + "x" * 3001 + "\n")
        self.compiled()  # Any other turn may not touch the decisions, so it is not stopped by them.
        state = {"setup": {"kararlar": project_inputs.remember(self.repo, {}, registry(self.repo)["kararlar"])}}
        with self.assertRaisesRegex(ValueError, "3001 harf; en çok 3000 harfle yeniden yaz"):
            plan_files.compile_plan(self.repo, state)

    def test_a_shape_rewritten_in_a_feedback_turn_quotes_only_the_owner(self):
        start = "## Şekil\nBir bakışta günün özeti.\n\n- sade. Sözü: \"eski klasördeki söz\"\n"
        feedback, words = "alinan-geri-bildirim/a.md", self.repo.parent / (self.repo.name + "-sozler.md")
        self.addCleanup(words.unlink)
        words.write_text(owner_words.HEADER + "\n## 2026-01-01 10:00 · claude · abcdef12\n\ndefter gibi olsun\n", encoding="utf-8")
        self.decide(plain.DECISIONS + start)
        self.write(feedback, "> ajan: lüks dursun\nyazılar büyüsün\n")
        record = registry(self.repo)
        record["kararlar"].append({"path": feedback, "sha256": sha_file(self.repo / feedback), "source": None})
        (self.repo / QUEUE).write_text(json.dumps(record), encoding="utf-8")
        self.write("proje/PLAN.md", plain.PLAN + f"## Kapsam dışı\n- `{feedback}`: karara işlendi\n")
        state = {"setup": {"kararlar": project_inputs.remember(self.repo, {}, record["kararlar"]), "soz_dosyalari": [str(words)]}}
        plan_files.compile_plan(self.repo, state)  # What the turn began with was accepted before it.
        for quote, fault in (("lüks dursun", "bu söz kullanıcının mesajlarında yok"), ("defter gibi olsun", ""), ("yazılar büyüsün", "")):
            self.write("kararlar/urun.md", plain.DECISIONS + start.replace("eski klasördeki söz", quote))
            with self.subTest(quote):
                if fault:
                    with self.assertRaisesRegex(ValueError, fault):
                        plan_files.compile_plan(self.repo, state)
                else:
                    plan_files.compile_plan(self.repo, state)
        self.write("kararlar/urun.md", plain.DECISIONS)
        for files in ([str(words)], []):  # Whether or not the owner's words can be reached.
            state["setup"]["soz_dosyalari"] = files
            with self.assertRaisesRegex(ValueError, "'## Şekil' bölümü silinmiş"):
                plan_files.compile_plan(self.repo, state)
        for before in ("", "## Şekil\nKare.\n"):  # A project that had none, or an old section that only shares the name.
            self.decide(plain.DECISIONS + before)
            state["setup"]["kararlar"] = project_inputs.remember(self.repo, {}, registry(self.repo)["kararlar"])
            self.write("kararlar/urun.md", plain.DECISIONS)
            plan_files.compile_plan(self.repo, state)

    def test_a_finishing_loop_and_a_lived_day_see_the_shape_too(self):
        self.decide(plain.DECISIONS + f"## Şekil\n{SHAPE}\n")
        rows, locations = self.compiled()
        found = {"id": "guvenlik-1-1", "kusur": "Kötü", "yer": "kasa.js:1", "kanit": "x", "neden": "", "degisen": ""}
        day = project_day.definition(self.repo, {"paths": locations, "done": {}}, rows, "02_rapor", {"soru": "Yaşa."}, {"kayit": "gun.md"})
        for spec in (project_loop_work.definition(self.repo, "dongu.md", [found], None), day):
            for reviewer in (False, True):
                told = goal_roles.constraints_for({"spec": spec, "role": goal_roles.JOB}, reviewer=reviewer)
                self.assertEqual("\n".join(told).count(SHAPE), 1)
                self.assertNotIn("serbestsin", "\n".join(told))  # A loop keeps the product as it is; whoever lives a day makes nothing.
                self.assertEqual("Yaptığın parça" in "\n".join(told), spec is not day)

    def test_a_job_without_a_screen_gets_the_words_it_points_at_and_no_screen_rules(self):
        self.write("proje/isler/02_rapor.md", POINTS)
        rows, locations = self.compiled()
        self.assertEqual(rows["02_rapor"]["sozler"], [["kararlar/urun.md", "Kapsam"]])
        self.assertNotIn("playwright", rows["02_rapor"].get("araclar", []))
        maker, reviewer, spec = self.sides(rows["02_rapor"], locations)
        for text in (maker, reviewer, project_workers.task_text(self.repo, rows["02_rapor"], "kayit.md")):
            self.assertIn("[kararlar/urun.md — Kapsam]\nTek dükkân.", text)
            self.assertNotIn("Hesap açılmaz.", text)
            self.assertNotIn("playwright", text)
        self.assertNotIn("ekran_goruldu", spec["acceptance_criteria"])
        self.assertIn("kullanıcının bu işe verilen sözleriyle", spec["acceptance_criteria"]["project_lifecycle"])
        self.assertNotIn("ekran", project_repairs.job_desk(self.repo, {"paths": locations}, "02_rapor", rows))
        repair = project_repairs.repair_row({"id": "x", "spec": "02_rapor"}, locations, rows["02_rapor"])
        self.assertEqual(repair["sozler"], rows["02_rapor"]["sozler"])

    def test_a_job_begins_with_why_and_what_and_ends_with_the_users_words(self):
        self.decide(plain.DECISIONS + f"## Şekil\n{SHAPE}\n")
        self.write("proje/isler/02_rapor.md", POINTS)
        rows, locations = self.compiled()
        words = "Kullanıcının kendi sözleri, karar dosyasından aynen."
        office = ("Kullanıcının kararları: ", "Yazacağın dosyalar: ", "Kendi kaydını ", "Dayandığın önceki işte",
                  "Orkestratörün önceki işlerden notu", clean_session.SERVERS)
        repair = project_repairs.repair_row({"id": "x", "spec": "02_rapor"}, locations, rows["02_rapor"])
        project_repairs.repair_files(self.repo, repair, {"id": "x", "kusur": "k", "kanit": "k"}, rows["02_rapor"], locations)
        for row in (rows["01_prototip"], rows["02_rapor"], repair):
            note = {"orkestrator_kararlari": [{"notlar": [{"is": row["id"], "not": "Saatler dakika."}]}]}
            spec = project_repairs.definition(self.repo, row, locations)
            whole = clean_session.with_choices(self.repo, with_notes(spec, note, row["id"]), row, {**rows, repair["id"]: repair})
            self.assertLessEqual(set(spec["constraints"]), set(whole["constraints"]))
            for reviewer in (False, True):
                lines = goal_roles.constraints_for({"spec": whole, "role": goal_roles.JOB, "desk": {}}, reviewer=reviewer)

                def at(opening):
                    place, = [number for number, line in enumerate(lines) if line.startswith(opening)]  # There, and only once.
                    return place
                with self.subTest(row["id"], reviewer=reviewer):
                    self.assertLess(at("Ürünün bütünü"), at("İş sözleşmesi ("))
                    if row is not repair:
                        self.assertEqual(at("Neden: "), 0)
                    self.assertLess(max(map(at, (*office, *([project_inputs.REVIEW] if reviewer else [])))), at(words))
                    self.assertEqual(lines[at(words):] == lines[-1:], not row.get("ekran"))  # A screen is looked at right after them.
            prompt = goal_roles.prompt_for({"spec": whole, "role": goal_roles.JOB, "history": [], "prompt_format": 4, "attempt": "a"}, "")
            self.assertLess(prompt.index(words), prompt.index('"acceptance_criteria"'))
        free = project_workers.task_text(self.repo, rows["02_rapor"], "kayit.md")
        order = [free.index(part) for part in ("Neden: ", "Ürünün bütünü", "Sözleşme:", "Kullanıcının kararları: ", "Yalnız şu dosyaları",
                                               "Son olarak kayit.md", words, "Kabul ölçütleri:")]
        self.assertEqual(order, sorted(order))
        loop = project_loop_work.definition(self.repo, "dongu.md", [{"id": "g-1", "kusur": "Kötü", "yer": "a:1", "kanit": "x", "neden": "",
                                                                     "degisen": ""}], project_loop_work.screens(self.repo))
        lines = goal_roles.constraints_for({"spec": loop, "role": goal_roles.JOB}, reviewer=False)
        self.assertLess([line.startswith("Kendi kaydını ") for line in lines].index(True), [line.startswith(words) for line in lines].index(True))

    def test_a_wrong_place_is_named_and_the_registry_cannot_point_elsewhere(self):
        for text, said in ((POINTS.replace(": Kapsam", ": Yok"), "bölümü bulunamadı"), (POINTS.replace("kararlar/urun.md", "notlar.md"), "kayıtlı karar dosyasını"),
                           (POINTS.replace("- `kararlar/urun.md`: Kapsam", "Sade olsun."), "'## Kullanıcının sözleri' bölümüne")):
            self.write("proje/isler/02_rapor.md", text)
            with self.subTest(said), self.assertRaisesRegex(ValueError, "02_rapor.md: .*" + said if "bulunamadı" not in said else said):
                plan_files.compile_plan(self.repo)
        self.write("proje/isler/02_rapor.md", POINTS)
        self.compiled()
        record = registry(self.repo)
        next(row for row in record["sira"] if row["id"] == "02_rapor")["sozler"] = [["kararlar/urun.md", "Sınırlar"]]
        (self.repo / QUEUE).write_text(json.dumps(record), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "02_rapor.md dosyasındaki etiketlerden farklı"):
            check(self.repo, setup=True)
        row = next(row for row in record["sira"] if row["id"] == "02_rapor")
        row["sozler"] = [["yok.md", None]]
        (self.repo / QUEUE).write_text(json.dumps(record), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "02_rapor: sozler alanı(?!.*ekran)"):
            check(self.repo, setup=True)
        del row["sozler"]
        (self.repo / QUEUE).write_text(json.dumps(record), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "02_rapor.md dosyasındaki etiketlerden farklı"):
            check(self.repo, state={"setup": {"action": "init"}, "done": {}}, setup=True)

    def test_a_job_accepted_when_the_section_meant_nothing_keeps_its_contract(self):
        self.compiled()
        record = registry(self.repo)
        self.write("proje/isler/02_rapor.md", POINTS)
        for status, setup, points in (("bekliyor", None, False), ("tamamlandi", {"action": "revise"}, False), ("bekliyor", {"action": "revise"}, True)):
            next(row for row in record["sira"] if row["id"] == "02_rapor")["durum"] = status
            (self.repo / QUEUE).write_text(json.dumps(record), encoding="utf-8")
            plan_files.compile_plan(self.repo, {"setup": setup})
            with self.subTest(status=status, setup=setup):
                self.assertEqual("sozler" in queue_rows(self.repo)[0]["02_rapor"], points)
                check(self.repo, setup=True)

    def test_the_planner_is_told_why_to_point_at_the_words(self):
        guide = Path(plan_files.__file__).with_name("project-bootstrap.md").read_text(encoding="utf-8")
        self.assertIn("tercih edilen yoldur", guide)
        self.assertNotIn("Bu bölüm yalnız ekran işinde bulunur", guide)

    def test_only_a_feature_the_user_would_see_needs_a_decision_or_the_mark(self):
        said = project_inputs.setup_definition("init", None)["acceptance_criteria"]["traceability"]
        for part in ("kullanıcının göreceği yeni bir özellik", "teknik", "bir soruya verdiği cevap", "bu turdan önce biten iş"):
            self.assertIn(part, said)

    def test_the_reviewer_of_a_marked_job_knows_whose_feature_it_is(self):
        self.write("proje/isler/02_rapor.md", plain.SECOND.replace("zorluk: kolay\n", "zorluk: kolay\nkatki: evet\n"))
        self.write("proje/PLAN.md", plain.PLAN + "## Katkılar\n- 02_rapor: haftanın en iyi günü\n")
        rows, locations = self.compiled()
        for name in ("01_prototip", "02_rapor"):
            maker, reviewer, _ = self.sides(rows[name], locations)
            self.assertEqual(("planı yazanın kendi katkısını taşıyor" in reviewer, "planı yazanın" in maker), (name == "02_rapor", False))

    def test_the_planner_may_add_a_feature_and_says_that_it_is_its_own(self):
        for action in ("init", "revise"):
            told = project_inputs.setup_definition(action, "geri.md")["constraints"][0]
            self.assertIn("istemeyi akıl etmediği bir özelliği plana katabilirsin", told)
            self.assertIn("senin katkın olduğunu söyle", told)
            self.assertIn("Revizyonda ve düzeltmede katma", told)
            self.assertIn(f"`## {plan_files.OWN}`", told)
            self.assertIn("`katki: evet`", told)
            criteria = project_inputs.setup_definition(action, "geri.md")["acceptance_criteria"]
            for name in ("product_checks", "traceability"):  # Its reviewer reads the same permission.
                self.assertRegex(criteria[name], "`katki: evet`.*planı yazanın kendi katkısı olarak yazılmış")


if __name__ == "__main__":
    unittest.main()
