import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import clean_session
import plan_files
import project_inputs
import project_repairs
import goal_roles
from project_plan import QUEUE, check, queue_rows, registry, round_summary, sha_file
from project_runtime import load
import test_project
from test_project_roles import only_own_tests

PLAN = """# Kasa
Dükkân için günlük kasa.
## Aç
index.html dosyasına çift tıkla.
## Düzen
Tek sayfa, çünkü sunucu gerekmiyor.
## Bölme
Önce yön görülür, sonra rapor eklenir.
## Kontroller
- Sayfa açılıyor: `python kontrol/ac.py --hizli` (60 sn)
"""
FIRST = """---
ekran: evet
zorluk: zor
once:
kararlar: kararlar/urun.md
---
# 01_prototip - kasaya kayıt girilen ilk sayfa
## Neden
Dükkâncı günü bir bakışta görsün.
## İş
Oku: `kararlar/urun.md`.
Kayıt girme ve toplam. Giriş ekranı istenmiyor.
## Kullanıcının sözleri
- `kararlar/urun.md`: Görünüş
- `kararlar/ornekler/kasa.PNG`
## Yazar
- `index.html`
- `kasa.js` ve hesap
## Bitti
- Girilen tutar toplama
  hemen eklenir.
- Sayfa yenilenince kayıt durur.
## Göster
index.html dosyasını aç, bir tutar gir.
Yön doğru mu?
- devam: rapor eklenir
- duzelt: önce istediğin değişir
"""
SECOND = """---
ekran: hayir
hassas: hayır
zorluk: kolay
once: 01_prototip
---
# 02_rapor - günün raporu
## Neden
Akşam kasayı kapatırken bakılır.
## İş
Oku: `kasa.js`.
## Yazar
- `rapor.js`
## Bitti
- Günün toplamı yazılır.
"""
WORDS = "- [K] Koyu ve sakin dursun: \"benim yargılama biçimim...\"\n- Emoji yok."
DECISIONS = f"# Kasa\n## Kapsam\nTek dükkân.\n## Görünüş\n{WORDS}\n## Sınırlar\nHesap açılmaz.\n"
SOURCES = """## Araştırma
Kasa tutan iki proje okundu.
- `https://github.com/ornek/kasa` | `src/toplam.js` | alındı: tutarı kuruş olarak
  tam sayı tutma
- `baska/defter` | `README, Kurulum` | alınmadı: sürekli açık sunucu istiyor
"""
REJECTED = {"baska/defter (README, Kurulum)": "sürekli açık sunucu istiyor"}
PLANNING = {"research": True, "setup": {"action": "init"}}
BROWSER = {name: {"command": "npx", "args": []} for name in ("context7", "playwright")}


class PlainPlan(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name).resolve()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.enterContext(patch.object(clean_session, "connectors", return_value=BROWSER))
        self.enterContext(patch.object(plan_files, "connectors", return_value=BROWSER))
        self.write("kararlar/urun.md", DECISIONS)
        self.write("kararlar/ornekler/kasa.PNG", "görsel")
        (self.repo / QUEUE).write_text(json.dumps({"kararlar": [
            {"path": "kararlar/urun.md", "sha256": sha_file(self.repo / "kararlar/urun.md"), "source": None}]}), encoding="utf-8")
        self.write("proje/PLAN.md", PLAN)
        self.write("proje/isler/01_prototip.md", FIRST)
        self.write("proje/isler/02_rapor.md", SECOND)

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def made(self, name):
        return json.loads((self.repo / "proje/uretilen" / name).read_text(encoding="utf-8"))

    def test_two_plain_files_become_a_plan_the_engine_accepts(self):
        self.assertEqual(plan_files.compile_plan(self.repo), ["01_prototip", "02_rapor", "son-denetim"])
        rows, final, opened, *_ = check(self.repo, setup=True)
        self.assertEqual(final, "son-denetim")
        self.assertEqual(rows["01_prototip"]["sahiplik"], ["index.html", "kasa.js"])
        self.assertEqual(rows["02_rapor"]["depends_on"], ["01_prototip"])
        self.assertEqual(opened["bakis-01_prototip"]["hedefler"], ["02_rapor", "son-denetim"])
        self.assertIn("Yön doğru mu?", opened["bakis-01_prototip"]["soru"])
        self.assertEqual(self.made("01_prototip.json")["acceptance_criteria"],
                         {"bitti_1": "Girilen tutar toplama hemen eklenir.", "bitti_2": "Sayfa yenilenince kayıt durur."})
        found = registry(self.repo)["urun_kontrolleri"][0]
        self.assertEqual((found["name"], found["argv"][1:], found["timeout_seconds"]), ("Sayfa açılıyor", ["kontrol/ac.py", "--hizli"], 60))

    def test_the_same_plan_gives_the_same_records_and_keeps_what_the_engine_added(self):
        plan_files.compile_plan(self.repo)
        first = registry(self.repo)
        plan_files.compile_plan(self.repo)
        self.assertEqual(registry(self.repo), first)
        repair = {"id": "duzeltme-x", "spec": "a.md", "hedef": "a.json", "tur": "duzeltme", "depends_on": ["01_prototip"], "durum": "bekliyor"}
        first["sira"][0]["durum"] = "tamamlandi"
        first["sira"][1]["depends_on"].append("duzeltme-x")
        first["sira"].insert(0, repair)
        (self.repo / QUEUE).write_text(json.dumps(first), encoding="utf-8")
        self.write("proje/isler/01_prototip.md", FIRST.replace("zorluk: zor", "zorluk: zor\nyanit: devam"))
        self.write("proje/PLAN.md", PLAN.replace("sonra rapor", "ardından rapor"))
        plan_files.compile_plan(self.repo)
        rows, _ = queue_rows(self.repo)
        self.assertEqual(rows["duzeltme-x"], repair)
        self.assertEqual(rows["02_rapor"]["depends_on"], ["01_prototip", "duzeltme-x"])
        self.assertEqual(rows["01_prototip"]["durum"], "tamamlandi")
        self.assertEqual(self.made("sorular.json")[0]["yanit"], "devam")
        self.assertEqual([(row["id"], row.get("gecersiz_kildigi")) for row in self.made("sistem-kararlari.json")],
                         [("proje_duzeni-1", None), ("is_bolumu-1", None), ("is_bolumu-2", ["is_bolumu-1"])])

    def test_a_mistake_names_its_file_and_writes_nothing(self):
        for name, text, said in (
                ("proje/isler/02_rapor.md", SECOND.replace("## Neden", "## Niye"), "02_rapor.md: '## Neden'"),
                ("proje/isler/02_rapor.md", SECOND.replace("- `rapor.js`", "- rapor.js"), "Yazar bölümünde"),
                ("proje/isler/02_rapor.md", SECOND.replace("zorluk", "zorlk"), "bilinmeyen alan: zorlk"),
                ("proje/isler/01_prototip.md", FIRST.replace("kararlar: kararlar/urun.md\n", ""), "Hiçbir işin göstermediği"),
                ("proje/isler/02_rapor.md", SECOND.replace("ekran: hayir\n", ""), "02_rapor.md: .*'ekran: evet' veya 'ekran: hayir' yaz"),
                ("proje/isler/02_rapor.md", SECOND.replace("ekran: hayir", "ekran: belki"), "'ekran: evet' veya"),
                ("proje/isler/02_rapor.md", SECOND.replace("hassas: hayır", "hassas: az"), "'hassas: evet' veya"),
                ("proje/isler/02_rapor.md", SECOND.replace("ekran: hayir", "ekran: evet"), "'## Kullanıcının sözleri' bölümüne"),
                ("proje/isler/01_prototip.md", FIRST.replace(": Görünüş", ": Görünüm"), "bölümü bulunamadı: kararlar/urun.md — Görünüm"),
                ("proje/isler/01_prototip.md", FIRST.replace("- `kararlar/urun.md`: Görünüş", "- `notlar.md`"), "kayıtlı karar dosyasını"),
                ("proje/isler/01_prototip.md", FIRST.replace("kasa.PNG", "yok.png"), "örnek görsel bulunamadı"),
                ("proje/PLAN.md", PLAN.replace("`python kontrol/ac.py --hizli`", "python"), "Kontroller satırı")):
            before = (self.repo / name).read_text(encoding="utf-8")
            self.write(name, text)
            with self.assertRaisesRegex(ValueError, said):
                plan_files.compile_plan(self.repo)
            self.write(name, before)
        self.assertFalse((self.repo / "proje/uretilen").exists())

    def test_an_edited_plan_is_refused_but_a_long_record_and_the_status_section_are_free(self):
        plan_files.compile_plan(self.repo)
        self.write("proje/PLAN.md", PLAN + "## Durum\nHazır.\n")
        check(self.repo, setup=True)
        self.write("proje/is-kayitlari/01_prototip.md", "x" * 9000)
        check(self.repo, state={"done": {}, "setup": None, "sistem_kararlari": []})
        self.write("proje/isler/02_rapor.md", SECOND + "- Bir madde daha.\n")
        with self.assertRaisesRegex(ValueError, "project.py plan"):
            check(self.repo, state={"done": {"01_prototip": {}}, "setup": None, "sistem_kararlari": []})

    def test_a_screen_job_carries_the_users_own_words_to_its_maker_and_its_reviewer(self):
        plan_files.compile_plan(self.repo)
        rows, *_ = check(self.repo, setup=True)
        locations = registry(self.repo)["kayitlar"]
        screen, plain = (project_repairs.definition(self.repo, rows[name], locations) for name in ("01_prototip", "02_rapor"))
        maker, reviewer = (goal_roles.prompt_for({"spec": screen, "role": role, "history": [], "prompt_format": 4, "attempt": "a"}, "")
                           for role in (goal_roles.JOB, None))
        for text in (maker, reviewer):
            self.assertIn(json.dumps(WORDS, ensure_ascii=False)[1:-1], text)
            self.assertIn("kararlar/ornekler/kasa.PNG", text)
            self.assertNotIn("Hesap açılmaz.", text)
        self.assertIn("ekran kullanıcının istediği gibi mi", reviewer)
        self.assertIn("neyi göremediğini findings", reviewer)
        self.assertNotIn("ekran kullanıcının istediği gibi mi", maker)
        for expected in ("390", "1440", "her dilinde", "proje/ekran-goruntuleri/01_prototip/"):
            self.assertIn(expected, screen["acceptance_criteria"]["ekran_goruldu"])
        self.assertEqual(clean_session.tools_of(self.repo, rows["01_prototip"], rows), ["context7", "playwright"])
        self.assertEqual(clean_session.tools_of(self.repo, rows["son-denetim"], rows), ["playwright"])
        self.assertNotIn("ekran_goruldu", plain["acceptance_criteria"])
        self.assertNotIn("sozler", rows["02_rapor"])
        self.assertNotIn("hassas", rows["01_prototip"])
        self.assertIs(rows["02_rapor"]["hassas"], False)
        repair = project_repairs.repair_row({"id": "x", "spec": "01_prototip"}, locations, rows["01_prototip"])
        rows[repair["id"]] = repair
        rows["01_prototip"]["sahiplik"] += ["test/a.js", "a.test.js", "kontrol/ac.py", "notlar.md", "latest/b.js"]
        looks = {name: project_repairs.job_desk(self.repo, {"paths": locations}, name, rows).get("ekran") for name in rows}
        self.assertEqual(looks["01_prototip"], {"klasor": "proje/ekran-goruntuleri/01_prototip/",
                                                "dosyalar": ["index.html", "kasa.js", "latest/b.js"]})
        self.assertEqual(looks[repair["id"]]["dosyalar"], looks["01_prototip"]["dosyalar"])
        self.assertEqual((looks["02_rapor"], looks["son-denetim"]), (None, None))
        rows["son-denetim"]["ekran"] = True  # An older registry may say so; an audit still makes no screen of its own.
        self.assertNotIn("ekran", project_repairs.job_desk(self.repo, {"paths": locations}, "son-denetim", rows))
        self.assertEqual((repair["ekran"], repair["sozler"]), (True, [["kararlar/urun.md", "Görünüş"]]))

    def test_a_label_changed_only_in_the_registry_stops_the_project(self):
        self.write("proje/isler/01_prototip.md", FIRST.replace("zorluk: zor", "hassas: evet\nzorluk: zor"))
        plan_files.compile_plan(self.repo)
        check(self.repo, setup=True)
        good = registry(self.repo)
        for change in ({"hassas": False}, {"ekran": False}, {"sozler": [["kararlar/urun.md", "Sınırlar"]]}, {"ornekler": []}):
            first, *others = good["sira"]
            (self.repo / QUEUE).write_text(json.dumps({**good, "sira": [{**first, **change}, *others]}), encoding="utf-8")
            with self.subTest(change), self.assertRaisesRegex(ValueError, "01_prototip.md dosyasındaki etiketlerden farklı.*project.py plan"):
                check(self.repo, setup=True)

    def test_a_screen_is_not_planned_without_a_browser_to_open_it(self):
        with patch.object(plan_files, "connectors", return_value={}), self.assertRaisesRegex(ValueError, "playwright bağlantısı yok"):
            plan_files.compile_plan(self.repo)

    def test_a_job_planned_before_the_screen_label_keeps_running(self):
        plan_files.compile_plan(self.repo)
        record = registry(self.repo)
        for row in record["sira"]:
            row.pop("ekran", None)
        (self.repo / QUEUE).write_text(json.dumps(record), encoding="utf-8")
        self.write("proje/isler/02_rapor.md", SECOND.replace("ekran: hayir\n", ""))
        plan_files.compile_plan(self.repo)
        self.assertNotIn("ekran", queue_rows(self.repo)[0]["02_rapor"])
        self.write("proje/isler/03_yeni.md", SECOND.replace("ekran: hayir\n", "").replace("02_rapor", "03_yeni").replace("rapor.js", "yeni.js"))
        with self.assertRaisesRegex(ValueError, "03_yeni.md: .*'ekran: evet'"):
            plan_files.compile_plan(self.repo)

    def test_planning_without_real_sources_is_refused_and_writes_nothing(self):
        repo, other = "- `ornek/kasa` | `src/a.js` | alındı: x\n", "- `baska/defter` | `README` | alınmadı: y\n"
        for text, said in (
                ("", "en az iki ayrı kaynak gerekli, 0 var"),
                ("## Araştırma\nAraştırdım, uygun bir şey yok.\n", "en az iki ayrı kaynak gerekli, 0 var"),
                ("## Araştırma\n- Araştırdım, uygun bir şey yok.\n", "Araştırma satırı"),
                ("## Araştırma\n- hiçbiri: uygun bir şey yok\n", "en az iki ayrı kaynak gerekli, 0 var"),
                ("## Araştırma\n" + repo, "en az iki ayrı kaynak gerekli, 1 var"),
                ("## Araştırma\n" + repo + "- `https://github.com/Ornek/kasa/blob/main/b.js` | `b.js` | alınmadı: y\n", "1 var"),
                ("## Araştırma\n" + repo + "- `internet` | `README` | alınmadı: y\n", "Araştırma satırı.*internet"),
                ("## Araştırma\n" + repo + other.replace("`README`", "` `"), "Araştırma satırı"),
                ("## Araştırma\n" + repo + other.replace(": y", ":"), "Araştırma satırı"),
                ("## Araştırma\n" + repo.replace("alındı", "alınmadı") + other, "'- hiçbiri: neden"),
                ("## Araştırma\n" + repo + other + "- hiçbiri: z\n", "ikisi birlikte olmaz")):
            self.write("proje/PLAN.md", PLAN + text)
            with self.subTest(text), self.assertRaisesRegex(ValueError, said):
                plan_files.compile_plan(self.repo, PLANNING)
        self.assertFalse((self.repo / "proje/uretilen").exists())

    def test_what_was_not_taken_becomes_the_rejected_options_of_the_decisions(self):
        self.write("proje/PLAN.md", PLAN + SOURCES)
        plan_files.compile_plan(self.repo, PLANNING)
        check(self.repo, state=PLANNING, setup=True)
        entries = self.made("sistem-kararlari.json")
        for entry in entries:
            self.assertEqual(entry["elenen_secenekler"], REJECTED)
            self.assertNotIn("secenek_yok_gerekcesi", entry)
        plan_files.compile_plan(self.repo, PLANNING)
        self.assertEqual(self.made("sistem-kararlari.json"), entries)
        self.write("proje/PLAN.md", PLAN + SOURCES.replace("alınmadı: sürekli açık sunucu istiyor", "alındı: gün sonu özeti"))
        plan_files.compile_plan(self.repo, PLANNING)
        check(self.repo, state=PLANNING, setup=True)
        last = self.made("sistem-kararlari.json")[-1]
        self.assertEqual((last["elenen_secenekler"], last["gecersiz_kildigi"]), ({}, ["is_bolumu-1"]))
        self.assertIn("tutarı kuruş olarak tam sayı tutma", last["secenek_yok_gerekcesi"])
        self.write("proje/PLAN.md", PLAN + SOURCES.replace("alındı:", "alınmadı:") + "- hiçbiri: ihtiyaç tek sayfa\n")
        plan_files.compile_plan(self.repo, PLANNING)
        self.assertEqual(len(self.made("sistem-kararlari.json")[-1]["elenen_secenekler"]), 2)

    def test_switched_off_or_never_chosen_the_plan_is_what_it_was(self):
        plan_files.compile_plan(self.repo)
        before = registry(self.repo), self.made("sistem-kararlari.json")
        self.assertEqual({entry["secenek_yok_gerekcesi"] for entry in before[1]},
                         {"Sade planda yalnız seçilen yol ve nedeni yazılır."})
        for state in ({"setup": {"action": "revise"}}, {**PLANNING, "research": False}):
            plan_files.compile_plan(self.repo, state)
            check(self.repo, state=state, setup=True)
            self.assertEqual((registry(self.repo), self.made("sistem-kararlari.json")), before)

    def test_switched_on_later_it_waits_for_the_next_planning(self):
        plan_files.compile_plan(self.repo)
        between = {"research": True, "setup": None, "done": {}}
        check(self.repo, state=between)
        self.write("proje/isler/01_prototip.md", FIRST.replace("zorluk: zor", "zorluk: zor\nyanit: devam"))
        plan_files.compile_plan(self.repo, between)  # The owner's answer is no planning turn.
        with self.assertRaisesRegex(ValueError, "Araştırma"):
            check(self.repo, state=PLANNING)
        record = registry(self.repo)
        del record["plan_ozeti"]  # Records written by hand do not go around it.
        (self.repo / QUEUE).write_text(json.dumps(record), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "--no-research"):
            check(self.repo, state=PLANNING)
        check(self.repo, state={**PLANNING, "research": False})

    def test_the_orchestrator_and_the_reviewer_hear_of_research_only_when_it_is_on(self):
        plain, asked = (project_inputs.setup_definition("init", None, research=on) for on in (False, True))
        self.assertNotIn("Araştırma", json.dumps(plain, ensure_ascii=False))
        self.assertNotIn("$research", plain["constraints"][0])
        self.assertEqual(asked["acceptance_criteria"].keys() - plain["acceptance_criteria"].keys(), {"arastirma"})
        example = asked["constraints"][0].split("```\n")[3]
        self.assertTrue(example.startswith("## Araştırma"))
        self.write("proje/PLAN.md", PLAN + example)
        plan_files.compile_plan(self.repo, PLANNING)
        with patch.object(clean_session, "large_code", return_value=False):
            self.assertEqual([project_repairs.job_desk(self.repo, state, "@kurulum", {})["araclar"] for state in (PLANNING, {})],
                             [["web"], []])

    def test_the_setup_text_shows_exactly_the_accepted_form(self):
        text = project_inputs.setup_definition("init", None)["constraints"][0]
        plan, first = text.split("```\n")[1], text.split("```\n")[3]
        self.write("proje/PLAN.md", plan.replace("kararlar/x.md", "kararlar/urun.md").split("## Kapsam dışı")[0])
        self.write("proje/isler/01_prototip.md", first)
        (self.repo / "proje/isler/02_rapor.md").unlink()
        plan_files.compile_plan(self.repo)
        check(self.repo, setup=True)


@only_own_tests
class PlainRound(test_project.ProjectRun):
    def test_saying_go_on_continues_without_building_the_approved_prototype_again(self):
        self.enterContext(patch.object(clean_session, "connectors", return_value=BROWSER))
        self.enterContext(patch.object(plan_files, "connectors", return_value=BROWSER))
        self.write("kararlar/urun.md", DECISIONS)
        self.write("kararlar/ornekler/kasa.PNG", "görsel")
        for name, text in (("PLAN.md", PLAN), ("isler/01_prototip.md", FIRST), ("isler/02_rapor.md", SECOND)):
            self.write(f"proje/{name}", text)
        (self.repo / QUEUE).write_text(json.dumps({"kararlar": [
            {"path": "kararlar/urun.md", "sha256": sha_file(self.repo / "kararlar/urun.md"), "source": None}]}), encoding="utf-8")
        plan_files.compile_plan(self.repo)
        with patch.object(self, "make_plan"):
            self.assertEqual(self.run_queue(self.install_plan())["status"], "owner_question")
        shown = round_summary(self.repo, load(self.root, self.repo))
        self.assertIn("proje/isler/01_prototip.md dosyasının başına 'yanit: <seçenek>'", shown)
        self.assertEqual(len(self.calls), 1)
        self.write("proje/isler/01_prototip.md", FIRST.replace("zorluk: zor", "yanit: devam\nzorluk: zor"))
        plan_files.compile_plan(self.repo)
        self.assertEqual(self.run_queue(load(self.root, self.repo))["status"], "ready")
        self.assertEqual([name for name, _ in self.calls][1:], ["günün raporu",
                         "Bitmiş ürünü aç, kullan ve kullanıcının kararlarıyla karşılaştır."])


if __name__ == "__main__":
    unittest.main()
