from contextlib import redirect_stderr
from io import StringIO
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
from project_runtime import contracts, load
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
Yararlan: `https://github.com/ornek/kasa/blob/main/src/toplam.js` (MIT).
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
- `https://github.com/baska/defter` | `README, Kurulum` | alınmadı: sürekli açık sunucu istiyor
"""
REJECTED = {"https://github.com/baska/defter (README, Kurulum)": "sürekli açık sunucu istiyor"}
PLANNING = {"research": True, "setup": {"action": "init", "definition": {"acceptance_criteria": {"arastirma": "x"}}}}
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
        repo = "- `https://github.com/ornek/kasa` | `src/a.js` | alındı: x\n"
        other = "- `https://gitlab.com/baska/defter` | `README` | alınmadı: y\n"
        example = project_inputs.RESEARCH.split("```\n")[1]
        missing, few, unread = "bölümü bulunamadı; başlık satırı tam olarak '## Araştırma'", "en az iki ayrı kaynak gerekli, ", "okunamayan satır"
        for text, said in (
                ("", missing), ("## araştırma\n" + repo + other, missing), ("### Araştırma\n" + repo + other, missing),
                ("## Araştırma:\n" + repo + other, missing), (example, unread),
                ("## Araştırma\nAraştırdım, uygun bir şey yok.\n", few + "0 var"),
                ("## Araştırma\n" + (repo + other).replace("- `", "1. `"), few + "0 var.*Her kaynak ayrı satırda: '- `https"),
                ("## Araştırma\n- Araştırdım, uygun bir şey yok.\n", unread),
                ("## Araştırma\n- hiçbiri: uygun bir şey yok\n", few + "0 var"),
                ("## Araştırma\n" + repo, few + "1 var"),
                ("## Araştırma\n" + repo + other.replace("`README`", "` `"), unread),
                ("## Araştırma\n" + repo + other.replace(": y", ":"), unread),
                ("## Araştırma\n" + repo.replace("alındı", "alınmadı") + other, "'- hiçbiri: neden"),
                ("## Araştırma\n" + repo + other + "- hiçbiri: z\n", "ikisi birlikte olmaz")):
            self.write("proje/PLAN.md", PLAN + text)
            with self.subTest(text), self.assertRaisesRegex(ValueError, said):
                plan_files.compile_plan(self.repo, PLANNING)
        self.assertFalse((self.repo / "proje/uretilen").exists())

    def test_one_source_is_counted_once_and_two_repositories_are_two(self):
        same = (("https://github.com/ornek/kasa", "http://www.GitHub.com/Ornek/KASA/", "https://github.com/ornek/kasa.git",
                 "https://github.com/ornek/kasa/blob/main/b.js#L3", "https://raw.githubusercontent.com/ornek/kasa/main/b.js"),
                ("https://gitlab.com/a/b", "https://gitlab.com/a/b.git", "https://gitlab.com/a/b/-/blob/m/x.py"),
                ("https://site.org/belge", "http://www.site.org/belge/", "https://site.org/belge#a", "https://site.org/belge?b=1"),
                ("https://github.com/ornek/baska",), ("https://codeberg.org/ornek/kasa",), ("https://site.org/diger",))
        names = [{plan_files.origin(address) for address in group} for group in same]
        self.assertEqual([len(group) for group in names], [1] * len(same))
        self.assertEqual(len(set.union(*names)), len(same))
        for address in ("ornek/kasa", "github.com/google/re2", "kararlar/urun.md", "n/a", "yok/yok", "../..", "https://github.com/ornek",
                        "https://github.com/<sahip>/<depo>", "https://github.com/topics/kasa", "https://192.168.1.1/a", "https://...", "https://localhost/a"):
            self.assertEqual(plan_files.origin(address), "", address)

    def test_no_reason_is_lost_from_the_record(self):
        line = "- `https://github.com/a/b` | `x` | alınmadı: "
        found, sources = plan_files.research({"Araştırma": line + "birinci\n" + line + "ikinci\n- `https://github.com/c/d` | `y` | alınmadı: üçüncü\n"
                                                  "- hiçbiri: ihtiyaç tek sayfa"})
        self.assertEqual(found, {"elenen_secenekler": {
            "https://github.com/a/b (x)": "birinci; ikinci", "https://github.com/c/d (y)": "üçüncü",
            "İncelenen kaynaklardan parça almak": "ihtiyaç tek sayfa"}})
        self.assertEqual(sources, {"github.com/a/b": "", "github.com/c/d": ""})

    def test_a_source_reaches_the_job_that_builds_it_and_only_its_site_is_opened_there(self):
        self.write("proje/PLAN.md", PLAN + SOURCES)
        github = ["github.com", "raw.githubusercontent.com"]

        def sites():
            rows = queue_rows(self.repo)[0]
            desks = [project_repairs.job_desk(self.repo, {**PLANNING, "paths": registry(self.repo)["kayitlar"]}, name, rows) for name in rows]
            self.assertFalse([desk for desk in desks if "web" in desk["araclar"]])
            return [desk["siteler"] for desk in desks]
        plan_files.compile_plan(self.repo, PLANNING)
        self.assertEqual(sites(), [github, [], []])
        rows = queue_rows(self.repo)[0]
        told = clean_session.with_choices(self.repo, {"constraints": []}, rows["01_prototip"], rows)["constraints"][-1]
        self.assertIn("(github.com, raw.githubusercontent.com)", told)
        self.assertIn("Web'de arama yapma", told)
        repair = project_repairs.repair_row({"id": "x", "spec": "01_prototip"}, registry(self.repo)["kayitlar"], rows["01_prototip"])
        self.assertEqual(clean_session.sites_of(repair, rows), github)
        before = contracts(self.repo, rows)
        bare = {name: {key: value for key, value in row.items() if key != "kaynaklar"} for name, row in rows.items()}
        self.assertEqual(contracts(self.repo, bare), before)  # Finished work is not redone because its sources changed.
        for state in ({"research": False, "setup": None}, {"research": True, "setup": None}, {**PLANNING, "research": False}):
            plan_files.compile_plan(self.repo, state)  # The owner's answer or a changed switch takes nothing back.
            self.assertEqual((sites()[0], contracts(self.repo, queue_rows(self.repo)[0])), (github, before))
        self.write("proje/isler/02_rapor.md", SECOND.replace("Oku: `kasa.js`.", "Oku: `kasa.js`, [defter](https://www.github.com/Baska/defter)."))
        plan_files.compile_plan(self.repo, PLANNING)
        self.assertEqual(sites()[1], github)
        for text in (FIRST.replace("ornek/kasa", "ornek/kasalar"), FIRST.replace("https://github.com/ornek", "ornek")):
            self.write("proje/isler/01_prototip.md", text)
            with self.assertRaisesRegex(ValueError, "hiçbir işe verilmemiş: https://github.com/ornek/kasa\\."):
                plan_files.compile_plan(self.repo, PLANNING)

    def test_without_research_an_address_in_a_job_changes_nothing(self):
        self.write("proje/PLAN.md", PLAN + SOURCES)
        for state in (None, {**PLANNING, "research": False}, {"research": True, "setup": None}):
            plan_files.compile_plan(self.repo, state)
            rows = queue_rows(self.repo)[0]
            self.assertFalse([row for row in rows.values() if "kaynaklar" in row])
            self.assertEqual(clean_session.desk(self.repo, rows["01_prototip"], rows)["siteler"], [])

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
        self.write("proje/isler/02_rapor.md", SECOND.replace("Oku: `kasa.js`.", "Oku: `kasa.js`, `https://github.com/baska/defter`."))
        plan_files.compile_plan(self.repo, PLANNING)
        check(self.repo, state=PLANNING, setup=True)
        last = self.made("sistem-kararlari.json")[-1]
        self.assertEqual((last["elenen_secenekler"], last["gecersiz_kildigi"]), ({}, ["is_bolumu-1"]))
        self.assertIn("tutarı kuruş olarak tam sayı tutma", last["secenek_yok_gerekcesi"])
        self.write("proje/PLAN.md", PLAN + SOURCES.replace("alındı:", "alınmadı:") + "- hiçbiri: ihtiyaç tek sayfa\n")
        plan_files.compile_plan(self.repo, PLANNING)
        self.assertEqual(len(self.made("sistem-kararlari.json")[-1]["elenen_secenekler"]), 3)

    def test_switched_off_or_never_chosen_the_plan_is_what_it_was(self):
        plan_files.compile_plan(self.repo)
        before = registry(self.repo), self.made("sistem-kararlari.json")
        self.assertEqual({entry["secenek_yok_gerekcesi"] for entry in before[1]},
                         {"Sade planda yalnız seçilen yol ve nedeni yazılır."})
        # The last turn began before research was switched on.
        for state in ({"setup": {"action": "revise"}}, {**PLANNING, "research": False}, {"research": True, "setup": {"action": "init"}}):
            plan_files.compile_plan(self.repo, state)
            check(self.repo, state=state, setup=True)
            self.assertEqual((registry(self.repo), self.made("sistem-kararlari.json")), before)

    def test_switched_on_later_it_waits_for_the_next_planning(self):
        plan_files.compile_plan(self.repo)
        between = {"research": True, "setup": None, "done": {}}
        check(self.repo, state=between)
        self.write("proje/isler/01_prototip.md", FIRST.replace("zorluk: zor", "zorluk: zor\nyanit: devam"))
        plan_files.compile_plan(self.repo, between)  # The owner's answer is no planning turn.
        entries = self.made("sistem-kararlari.json")
        self.write("proje/PLAN.md", PLAN + "## Araştırma\nKullanıcıyla konuşuldu.\n")
        with redirect_stderr(StringIO()) as said:  # A note under that heading is no reason to stop a finished plan.
            plan_files.compile_plan(self.repo, between)
        self.assertIn("Uyarı: Araştırma bölümü okunamadığı için kararlara işlenmedi.", said.getvalue())
        check(self.repo, state=between)
        self.assertEqual(self.made("sistem-kararlari.json"), entries)
        with self.assertRaisesRegex(ValueError, "0 var"):
            check(self.repo, state=PLANNING)
        self.write("proje/PLAN.md", PLAN + SOURCES)
        plan_files.compile_plan(self.repo, between)
        self.assertEqual(self.made("sistem-kararlari.json")[-1]["elenen_secenekler"], REJECTED)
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
        for blank, filled in (("<sahip>/<depo>", "ornek/kasa"), ("<başka kaynak>", "site.org/belge")):
            example = example.replace(blank, filled)
        self.write("proje/PLAN.md", PLAN + example)
        plan_files.compile_plan(self.repo, PLANNING)
        with patch.object(clean_session, "large_code", return_value=False):
            self.assertEqual([project_repairs.job_desk(self.repo, state, "@kurulum", {})["araclar"] for state in (PLANNING, {}, {**PLANNING, "research": False})],
                             [["web"], [], []])
            plan_files.compile_plan(self.repo, PLANNING)
            rows, state = queue_rows(self.repo)[0], {**PLANNING, "paths": registry(self.repo)["kayitlar"]}
            for name in rows:  # Those who do the jobs and the audit get no web from this choice.
                self.assertNotIn("web", project_repairs.job_desk(self.repo, state, name, rows)["araclar"])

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
