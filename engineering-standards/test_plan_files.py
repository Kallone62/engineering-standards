from contextlib import redirect_stderr
from io import StringIO
import json
from pathlib import Path
import subprocess
import tempfile
from hashlib import sha256
import unittest
from unittest.mock import patch

import clean_session
import plan_files
import project_inputs
import project_repairs
import project_workers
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
EXCERPT = """## Kaynak
`https://github.com/ornek/kasa/blob/main/src/toplam.js` (MIT)
```js
# Yazar notu
toplam += Math.round(tutar * 100)
```
- neden: kuruş yuvarlaması kaymasın
"""
SECOND_EXCERPT = "## Kaynak\n- `https://www.github.com/Baska/defter` (MIT)\n> Gün sonunda toplam yazılır.\nneden: aynı özet isteniyor\n"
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
""" + EXCERPT + """## Bitti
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
MAP = """# Kaynak haritası
## https://github.com/ornek/kasa
- `proje/.kaynaklar/kasa/src/toplam.js:2` | kuruş toplama | Tutarı kuruşa çevirip tam sayı olarak toplar.
## https://github.com/baska/defter
- `proje/.kaynaklar/defter/README.md:1` | gün sonu özeti | Günün kayıtlarını sunucuda toplayıp yazar.
## İşe yaramayanlar
- `https://site.org/belge`: yalnız ekran görüntüsü var
"""
DOWNLOADED = {"proje/.kaynaklar/kasa/src/toplam.js": "// kasa\ntoplam += 1\n", "proje/.kaynaklar/defter/README.md": "Defter\n"}
PLANNING = {"harita": sha256(MAP.encode()).hexdigest(), "research": True, "setup": {"action": "init", "definition": {"acceptance_criteria": {"arastirma": "x"}}}}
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
        for name, text in DOWNLOADED.items():
            self.write(name, text)
        (self.repo / "proje/HARITA.md").write_bytes(MAP.encode())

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

    def test_a_job_gets_its_own_words_and_only_the_place_of_the_decisions(self):
        self.write("proje/isler/02_rapor.md", SECOND.replace("Oku: `kasa.js`.", 'Onun sözü: "Tek dükkân."'))
        plan_files.compile_plan(self.repo)
        rows, *_ = check(self.repo, setup=True)
        locations = registry(self.repo)["kayitlar"]
        for name, own, others in (("01_prototip", WORDS, ("Tek dükkân.", "Hesap açılmaz.")), ("02_rapor", "Tek dükkân.", (WORDS, "Hesap açılmaz."))):
            for text in ("\n".join(project_repairs.definition(self.repo, rows[name], locations)["constraints"]),
                         *([project_workers.task_text(self.repo, rows[name], "kayit.md")] if name == "02_rapor" else [])):
                with self.subTest(name=name):
                    self.assertIn(own, text)
                    self.assertIn("Kullanıcının kararları: kararlar/urun.md. Bu işe düşen kısmı bu mesajda; gerekirse oku.", text)
                    self.assertFalse([word for word in others if word in text])

    def test_a_job_planned_before_without_the_owners_words_loses_nothing(self):
        """Its file names a whole document: a screen still gets the text, another job still reads it where its file says."""
        self.write("proje/isler/01_prototip.md", FIRST.replace("`kararlar/urun.md`: Görünüş", "`kararlar/urun.md`"))
        self.write("proje/isler/02_rapor.md", SECOND.replace("Oku: `kasa.js`.", "Oku: `kararlar/urun.md`."))
        plan_files.compile_plan(self.repo)
        rows, *_ = check(self.repo, state={"done": {}, "setup": None, "sistem_kararlari": []})
        screen, plain = ("\n".join(project_repairs.definition(self.repo, rows[name], registry(self.repo)["kayitlar"])["constraints"])
                         for name in ("01_prototip", "02_rapor"))
        self.assertIn(DECISIONS.strip(), screen)
        self.assertIn("Oku: `kararlar/urun.md`.", plain)
        self.assertNotIn("Tek dükkân.", plain)
        self.assertIn("Kullanıcının kararları: kararlar/urun.md.", plain)  # Named even when the job cites no decision itself.

    def test_no_job_may_own_a_decision_or_its_archive(self):
        for name in ("Kararlar/urun.md", "proje/karar-arsivi/x-urun.md"):
            self.write("proje/isler/02_rapor.md", SECOND.replace("- `rapor.js`", f"- `rapor.js`\n- `{name}`"))
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "Yazar listesinde olamaz: " + name):
                plan_files.compile_plan(self.repo)
        self.write("proje/isler/02_rapor.md", SECOND)
        plan_files.compile_plan(self.repo)
        record = registry(self.repo)
        next(row for row in record["sira"] if row["id"] == "02_rapor")["durum"] = "tamamlandi"
        (self.repo / QUEUE).write_text(json.dumps(record), encoding="utf-8")
        self.write("proje/isler/02_rapor.md", SECOND.replace("- `rapor.js`", "- `rapor.js`\n- `kararlar/urun.md`"))
        plan_files.compile_plan(self.repo)  # A finished job of an older plan writes nothing any more.

    def own(self, label="katki: evet\n", section="## Katkılar\n- 02_rapor: haftanın en iyi günü\n", state=None):
        """The second job as the planner's own addition, and what PLAN.md tells the owner about it."""
        self.write("proje/isler/02_rapor.md", SECOND.replace("zorluk: kolay\n", "zorluk: kolay\n" + label))
        self.write("proje/PLAN.md", PLAN + section)
        return plan_files.compile_plan(self.repo, state)

    def test_what_the_planner_adds_itself_is_marked_and_told_or_the_plan_is_refused(self):
        self.own()
        check(self.repo, setup=True)
        rows = queue_rows(self.repo)[0]
        self.assertEqual((rows["02_rapor"]["katki"], "katki" in rows["01_prototip"]), (True, False))
        self.assertIn("02_rapor", plan_files.contributions(self.repo))
        for label, section, said in (("katki: evet\n", "", "'## Katkılar' bölümünde anılmayan katkı: 02_rapor"),
                                     ("katki: evet\n", "## Katkılar\n- 02_rapor-ek: x\n", "anılmayan katkı: 02_rapor"),
                                     ("", "## Katkılar\n- 02_rapor: x\n", "işaretlenmemiş iş: 02_rapor"),
                                     ("katki: evet\n", "## Katkılar\n- 01_prototip ve 02_rapor: x\n", "işaretlenmemiş iş: 01_prototip"),
                                     ("katki: hayir\n", "## Katkılar\n- küçük bir teşekkür\n", "hiçbir iş `katki: evet` taşımıyor"),
                                     ("katki: belki\n", "", "'katki: evet' veya 'katki: hayir'")):
            with self.subTest(said), self.assertRaisesRegex(ValueError, said):
                self.own(label, section)

    def test_a_plan_without_an_addition_needs_neither_label_nor_section(self):
        for label in ("", "katki: hayir\n"):
            self.own(label, "")
            check(self.repo, setup=True)
            self.assertNotIn("katki", queue_rows(self.repo)[0]["02_rapor"])

    def test_only_the_first_plan_may_add_something_of_its_own(self):
        for action in ("revise", "stuck_job"):
            with self.subTest(action), self.assertRaisesRegex(ValueError, "02_rapor.md: .*yalnız ilk planda"):
                self.own(state={"setup": {"action": action}})
        self.own("", "")
        for state in (None, {}, {"setup": None}, {"setup": {"action": "revise"}}):  # Once there is a plan, no open turn is no first one.
            with self.subTest(state), self.assertRaisesRegex(ValueError, "02_rapor.md: .*yalnız ilk planda"):
                self.own(state=state)
            with self.subTest(state), self.assertRaisesRegex(ValueError, "işaretlenmemiş iş: 02_rapor. Bölümden çıkar.$"):
                self.own("", state=state)  # The only way out, said at once.
        self.own(state={"setup": {"action": "init"}})  # A first setup that broke off and goes on.
        for state in (None, {"setup": {"action": "revise"}}):
            self.own(state=state)  # What the first plan added stays.

    def test_a_label_changed_only_in_the_registry_stops_the_project(self):
        self.write("proje/isler/01_prototip.md", FIRST.replace("zorluk: zor", "hassas: evet\nzorluk: zor"))
        plan_files.compile_plan(self.repo)
        check(self.repo, setup=True)
        good = registry(self.repo)
        for change in ({"hassas": False}, {"ekran": False}, {"sozler": [["kararlar/urun.md", "Sınırlar"]]}, {"ornekler": []}, {"katki": True}):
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
        missing, few, unread = "bölümü bulunamadı; başlık satırı tam olarak '## Araştırma'", "okunan hiçbir kaynak yok", "okunamayan satır"
        for text, said in (
                ("", missing), ("## araştırma\n" + repo + other, missing), ("### Araştırma\n" + repo + other, missing),
                ("## Araştırma:\n" + repo + other, missing), (example, unread),
                ("## Araştırma\nAraştırdım, uygun bir şey yok.\n", few),
                ("## Araştırma\n" + (repo + other).replace("- `", "1. `"), few + ".*Her kaynak ayrı satırda: '- `https"),
                ("## Araştırma\n- Araştırdım, uygun bir şey yok.\n", unread),
                ("## Araştırma\n- hiçbiri: uygun bir şey yok\n", few),
                ("## Araştırma\n" + repo + other.replace("`README`", "` `"), unread),
                ("## Araştırma\n" + repo + other.replace(": y", ":"), unread),
                ("## Araştırma\n" + repo.replace("alındı", "alınmadı") + other, "'- hiçbiri: neden"),
                ("## Araştırma\n" + repo + other + "- hiçbiri: z\n", "ikisi birlikte olmaz")):
            self.write("proje/PLAN.md", PLAN + text)
            with self.subTest(text), self.assertRaisesRegex(ValueError, said):
                plan_files.compile_plan(self.repo, PLANNING)
        self.assertFalse((self.repo / "proje/uretilen").exists())

    def test_how_many_sources_were_read_is_no_rule(self):
        one = MAP.split("## https://github.com/baska")[0]
        (self.repo / "proje/HARITA.md").write_bytes(one.encode())
        self.assertEqual(plan_files.read_map(self.repo), {"github.com/ornek/kasa": True})
        self.write("proje/PLAN.md", PLAN + SOURCES.split("- `https://github.com/baska")[0])
        state = {**PLANNING, "harita": sha256(one.encode()).hexdigest()}
        plan_files.compile_plan(self.repo, state)
        check(self.repo, state=state, setup=True)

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

    def test_the_part_that_was_taken_travels_inside_the_job_to_whoever_builds_it(self):
        self.write("proje/PLAN.md", PLAN + SOURCES)
        plan_files.compile_plan(self.repo, PLANNING)
        check(self.repo, state=PLANNING, setup=True)
        rows, locations = queue_rows(self.repo)[0], registry(self.repo)["kayitlar"]
        self.assertEqual([name for name, row in rows.items() if "kaynak" in row], ["01_prototip"])
        for told in ("\n".join(project_repairs.definition(self.repo, rows["01_prototip"], locations)["constraints"]),
                     project_workers.task_text(self.repo, rows["01_prototip"], "kayit.md")):  # The free lane sees only this text.
            for expected in ("toplam += Math.round(tutar * 100)", "neden: kuruş yuvarlaması kaymasın", "ornek/kasa", "Web'e çıkamazsın",
                             "Kaynağın dosya düzenini taşıma: iş sözleşmesindeki dosyalar ve düzen geçerlidir"):
                self.assertIn(expected, told)
        self.assertNotIn("açık kaynak kısmı", project_workers.task_text(self.repo, rows["02_rapor"], "kayit.md"))
        before = contracts(self.repo, rows)
        for state in ({"research": False, "setup": None}, {"research": True, "setup": None}, {**PLANNING, "research": False}):
            plan_files.compile_plan(self.repo, state)  # The owner's answer or a changed switch takes nothing back.
            self.assertEqual(contracts(self.repo, queue_rows(self.repo)[0]), before)
        self.write("proje/isler/01_prototip.md", FIRST.replace("tutar * 100", "tutar * 10"))
        plan_files.compile_plan(self.repo, {"research": True, "setup": None})
        self.assertNotEqual(contracts(self.repo, queue_rows(self.repo)[0]), before)  # It is part of what the job is held to.

    def test_a_job_that_names_a_source_without_the_part_itself_is_refused(self):
        self.write("proje/PLAN.md", PLAN + SOURCES)
        code = EXCERPT[EXCERPT.index("```js"):EXCERPT.index("- neden")]
        for text, said in (
                (FIRST.replace(EXCERPT, ""), "hiçbir işe verilmemiş: https://github.com/ornek/kasa\\."),
                (FIRST.replace("ornek/kasa", "ornek/kasalar"), "hiçbir işe verilmemiş"),
                (FIRST.replace(EXCERPT, "").replace("Oku: ", "Oku: https://github.com/ornek/kasa, "), "01_prototip.md: '## Kaynak' bölümü eksik"),
                (FIRST.replace("`https://github.com/ornek/kasa/blob/main/src/toplam.js`", "kasa").replace("Oku: ", "Oku: https://github.com/ornek/kasa, "),
                 "bölümünde eksik: kaynağın adresi \\(https://github.com/ornek/kasa\\)\\.$"),
                (FIRST.replace(code, ""), "bölümünde eksik: alınan kısım[^;]*$"), (FIRST.replace(code, "```js\n\n```\n"), "eksik: alınan kısım"),
                (FIRST.replace("- neden: kuruş yuvarlaması kaymasın", "- neden:"), "bölümünde eksik: neden alındığı"),
                (FIRST.replace("- neden: kuruş yuvarlaması kaymasın\n", ""), "bölümünde eksik: neden alındığı"),
                (FIRST.replace("- neden: kuruş yuvarlaması kaymasın", "### Kuruş yuvarlaması kaymasın"), "bölümünde eksik: neden alındığı"),
                (FIRST.replace("- neden: kuruş yuvarlaması kaymasın", "> Kuruş yuvarlaması kaymasın."), "bölümünde eksik: neden alındığı"),
                (FIRST.replace(code, "- dosya: `proje/.kaynaklar/kasa/src/toplam.js`\n").replace("- neden: kuruş yuvarlaması kaymasın\n", ""),
                 "bölümünde eksik: neden alındığı"),
                (FIRST.replace(code, "dosya: `proje/.kaynaklar/yok.js`\n"), "altında bulunamadı: proje/.kaynaklar/yok.js"),
                (FIRST.replace(code, "dosya: proje/kaynaklar/toplam.js\n"), "altında bulunamadı: proje/kaynaklar/toplam.js"),
                (FIRST.replace(code, "dosya: kararlar/urun.md\n"), "altında bulunamadı: kararlar/urun.md"),
                (FIRST.replace(code, "dosya: proje/.kaynaklar/\n"), "altında bulunamadı: proje/.kaynaklar\\."),
                (FIRST.replace(code, "dosya: Proje/.Kaynaklar/kasa/src/toplam.js\n"), "altında bulunamadı: Proje/.Kaynaklar"),
                (FIRST.replace(code, "dosya: proje/.kaynaklar/Kasa/src/toplam.js\n"), "altında bulunamadı: proje/.kaynaklar/Kasa"),
                (FIRST.replace(code, "dosya: ../toplam.js\n"), "Geçersiz proje yolu: '../toplam.js'"),
                (FIRST.replace(code, "dosya: C:/toplam.js\n"), "Geçersiz proje yolu: 'C:/toplam.js'")):
            self.write("proje/isler/01_prototip.md", text)
            with self.subTest(said), self.assertRaisesRegex(ValueError, said):
                plan_files.compile_plan(self.repo, PLANNING)
        self.assertFalse((self.repo / "proje/uretilen").exists())
        self.write("proje/isler/01_prototip.md", FIRST)
        self.write("proje/PLAN.md", PLAN + SOURCES.replace("alınmadı: sürekli açık sunucu istiyor", "alındı: gün sonu özeti"))
        self.write("proje/isler/01_prototip.md", FIRST.replace("(MIT)", "(MIT), https://github.com/baska/defter"))
        with self.assertRaisesRegex(ValueError, "bölümünde eksik: alınan kısım"):  # Two sources, one excerpt.
            plan_files.compile_plan(self.repo, PLANNING)

    def test_why_a_part_was_taken_may_be_said_in_any_words(self):
        self.write("proje/PLAN.md", PLAN + SOURCES)
        self.write("proje/isler/01_prototip.md", FIRST.replace("- neden: kuruş yuvarlaması kaymasın", "Kuruş yuvarlaması kaymasın diye alındı."))
        plan_files.compile_plan(self.repo, PLANNING)
        self.assertIn("kaymasın diye alındı.", check(self.repo, state=PLANNING, setup=True)[0]["01_prototip"]["kaynak"])

    def test_a_label_an_address_or_a_heading_says_no_reason(self):
        for line in ("**neden:**", "1. neden:", "- **Neden alındığı:**", "Adres:", "Alınan kısım:", "Adres: https://github.com/a/b (MIT)",
                     "[kasa](https://github.com/a/b)", "https://github.com/a/b dosya: `proje/.kaynaklar/a.js`", "dosya: proje/.kaynaklar/a b.js",
                     "Lisans: Apache-2.0", "### Kuruş yuvarlaması için", "> Kuruş yuvarlaması için", ""):
            self.assertFalse(plan_files.says_why(line), line)
        for line in ("https://github.com/a/b kuruş yuvarlaması kaymasın diye alındı", "**neden:** kuruş yuvarlaması", "1. neden: yuvarlama",
                     "`https://github.com/a/b` (MIT): yuvarlama hatasını önlüyor", "MIT lisanslı ve yuvarlamayı doğru yapıyor"):
            self.assertTrue(plan_files.says_why(line), line)

    def test_a_whole_file_may_be_taken_in_the_job_or_saved_in_the_project(self):
        self.write("proje/PLAN.md", PLAN + SOURCES)
        code = EXCERPT[EXCERPT.index("```js"):EXCERPT.index("- neden")]
        self.write("proje/kaynaklar/kasa/toplam.js", "x")  # Where nothing the engine brought in is kept.
        for text in (FIRST.replace("toplam +=", "x\n" * 2000 + "toplam +="), FIRST.replace(code, "- dosya: `proje/.kaynaklar/kasa/src/toplam.js`\n"),
                     FIRST.replace(code, "dosya: proje/.kaynaklar/kasa/\n"), FIRST.replace(code, "dosya: proje/.kaynaklar/kasa/src/toplam.js\n")):
            self.write("proje/isler/01_prototip.md", text)
            plan_files.compile_plan(self.repo, PLANNING)
            row = check(self.repo, state=PLANNING, setup=True)[0]["01_prototip"]
            self.assertIn(row["kaynak"], project_workers.task_text(self.repo, row, "kayit.md"))
            tree = project_workers.capture_tree(self.repo, project_workers.sources_of(row))
            names = subprocess.run(["git", "-C", str(self.repo), "ls-tree", "-r", "--name-only", tree], capture_output=True, text=True).stdout
            self.assertIn("proje/.kaynaklar/kasa/src/toplam.js", names)  # What is accepted is also what the free model gets.

    def test_only_what_was_taken_is_asked_for_however_its_address_is_written(self):
        self.write("proje/PLAN.md", PLAN + SOURCES)
        self.write("proje/isler/02_rapor.md", SECOND.replace("Oku: ", "Kullanma: https://github.com/baska/defter. Oku: "))
        plan_files.compile_plan(self.repo, PLANNING)
        self.assertNotIn("kaynak", queue_rows(self.repo)[0]["02_rapor"])
        address = "https://github.com/ornek/kasa"
        for written in (f"[{address}]({address})", f"[kasa]({address}).", f'"{address}"', f"“{address}”", f"*{address}*", f"_{address}_", f"**{address}**"):
            self.write("proje/isler/01_prototip.md", FIRST.replace("`https://github.com/ornek/kasa/blob/main/src/toplam.js`", written))
            with self.subTest(written):
                plan_files.compile_plan(self.repo, PLANNING)
        page = "https://site.org/Kasa_(program)"
        self.assertIn(plan_files.origin(page), plan_files.addresses(f"`{page}`"))

    def test_records_made_without_the_check_are_still_refused_in_a_planning_turn(self):
        self.write("proje/PLAN.md", PLAN + SOURCES)
        self.write("proje/isler/01_prototip.md", FIRST.replace(EXCERPT, ""))
        plan_files.compile_plan(self.repo)
        with self.assertRaisesRegex(ValueError, "hiçbir işe verilmemiş"):
            check(self.repo, state=PLANNING)

    def test_a_planning_turn_needs_the_map_as_its_research_left_it(self):
        self.write("proje/PLAN.md", PLAN + SOURCES)
        plan_files.compile_plan(self.repo, PLANNING)
        path = self.repo / "proje/HARITA.md"
        for spoil in (path.unlink, lambda: path.write_text(MAP + "- `https://github.com/yeni/kasa`: ek\n", encoding="utf-8")):
            spoil()
            for refused in (lambda: plan_files.compile_plan(self.repo, PLANNING), lambda: check(self.repo, state=PLANNING, setup=True)):
                with self.assertRaisesRegex(ValueError, "proje/HARITA.md yok ya da sonradan değişti"):
                    refused()
            plan_files.compile_plan(self.repo, {**PLANNING, "research": False})
        path.write_bytes(MAP.encode())
        with self.assertRaisesRegex(ValueError, "sonradan değişti"):  # A map no research session wrote.
            plan_files.compile_plan(self.repo, {key: value for key, value in PLANNING.items() if key != "harita"})

    def test_the_planner_cannot_name_a_source_the_map_does_not_show(self):
        self.write("proje/PLAN.md", PLAN + SOURCES.replace("baska/defter", "baska/uydurma"))
        with self.assertRaisesRegex(ValueError, "HARITA.md içinde yok: github.com/baska/uydurma"):
            plan_files.compile_plan(self.repo, PLANNING)
        plan_files.compile_plan(self.repo)
        with self.assertRaisesRegex(ValueError, "içinde yok: github.com/baska/uydurma"):
            check(self.repo, state=PLANNING, setup=True)

    def test_code_is_not_taken_from_a_source_that_was_not_downloaded(self):
        self.write("proje/PLAN.md", PLAN + SOURCES.replace("github.com/baska/defter", "site.org/belge").replace("alınmadı: sürekli", "alındı: sürekli"))
        with self.assertRaisesRegex(ValueError, "indirilmiş dosya göstermiyor.*site.org/belge"):
            plan_files.compile_plan(self.repo, PLANNING)

    def test_a_map_shows_only_what_is_there_and_tells_every_mistake_at_once(self):
        path, entry = self.repo / "proje/HARITA.md", "`proje/.kaynaklar/kasa/src/toplam.js:2`"
        self.write("disarida.js", "x")
        for text, said in (
                (MAP.replace("toplam.js:2", "yok.js:2"), "dosya yok: proje/.kaynaklar/kasa/src/yok.js"),
                (MAP.replace("toplam.js:2", "toplam.js:9"), "böyle bir satır yok: .*toplam.js:9"),
                (MAP.replace("toplam.js:2", "toplam.js:0"), "böyle bir satır yok: .*toplam.js:0"),
                (MAP.replace("kasa/src", "Kasa/src"), "dosya yok: proje/.kaynaklar/Kasa/src/toplam.js"),
                ("## İşe yaramayanlar\n- `https://github.com/a/bir`: yok\n- `https://github.com/a/iki`: yok\n", "indirilen hiçbir kaynak gösterilmiyor"),
                (MAP.replace(entry, "`disarida.js:1`"), "proje/.kaynaklar/ dışında yol: disarida.js"),
                (MAP.replace(entry, "`proje/.kaynaklar/../../disarida.js`"), "Geçersiz proje yolu"),
                (MAP.replace("- " + entry, "Bunu al: " + entry), "okunamayan satır: Bunu al.*eksik yerel dosya gösteren madde"),
                (MAP.replace("https://github.com/ornek/kasa", "ornek/kasa"), "kaynak adresi değil")):
            path.write_text(text, encoding="utf-8")
            with self.subTest(said), self.assertRaisesRegex(ValueError, said):
                plan_files.read_map(self.repo)
        path.write_text(MAP.replace("toplam.js:2", "toplam.js:1-2"), encoding="utf-8")
        self.assertEqual(plan_files.read_map(self.repo), {"github.com/ornek/kasa": True, "github.com/baska/defter": True, "site.org/belge": False})
        path.write_text(MAP.replace("yalnız ekran", "x" * 200_000), encoding="utf-8")  # How long it is is no mistake.
        self.assertEqual(len(plan_files.read_map(self.repo)), 3)
        path.write_text(MAP + "## https://site.org/belge\n", encoding="utf-8")  # A heading with no file under it downloads nothing.
        self.assertIs(plan_files.read_map(self.repo)["site.org/belge"], False)

    def test_a_job_may_not_keep_pointing_at_a_source_that_new_research_removed(self):
        self.write("proje/PLAN.md", PLAN + SOURCES)  # Names nothing the second job points at.
        self.write("proje/isler/02_rapor.md", SECOND + "## Kaynak\nhttps://github.com/eski/kaynak (MIT)\ndosya: proje/.kaynaklar/eski/a.js\nneden: x\n")
        for refused in (lambda: plan_files.compile_plan(self.repo, PLANNING), lambda: check(self.repo, state=PLANNING, setup=True)):
            with self.assertRaisesRegex(ValueError, "02_rapor.md.*altında bulunamadı: proje/.kaynaklar/eski/a.js.*bölümü sil"):
                refused()
            plan_files.compile_plan(self.repo)
        record = registry(self.repo)
        record["sira"][1]["durum"] = "tamamlandi"  # What is built stays built.
        (self.repo / QUEUE).write_text(json.dumps(record), encoding="utf-8")
        plan_files.compile_plan(self.repo, PLANNING)

    def test_a_finished_job_is_not_asked_for_what_it_was_built_without(self):
        self.write("proje/PLAN.md", PLAN + SOURCES)
        self.write("proje/isler/01_prototip.md", FIRST.replace(EXCERPT, "").replace("Oku: ", "Oku: https://github.com/ornek/kasa, "))
        plan_files.compile_plan(self.repo)
        record = registry(self.repo)
        record["sira"][0]["durum"] = "tamamlandi"
        (self.repo / QUEUE).write_text(json.dumps(record), encoding="utf-8")
        plan_files.compile_plan(self.repo, PLANNING)
        check(self.repo, state=PLANNING)

    def test_a_source_section_reaches_its_job_even_when_research_was_switched_off_meanwhile(self):
        self.write("proje/PLAN.md", PLAN + SOURCES)
        self.write("proje/isler/01_prototip.md", FIRST.replace(EXCERPT, ""))
        given = lambda: [name for name, row in queue_rows(self.repo)[0].items() if "kaynak" in row]
        off = {**PLANNING, "research": False, "setup": {**PLANNING["setup"], "arastirma_kapandi": True}}
        plan_files.compile_plan(self.repo, off)
        self.assertEqual(given(), [])
        self.write("proje/isler/01_prototip.md", FIRST)
        plan_files.compile_plan(self.repo)  # An accepted contract does not change outside a planning turn.
        self.assertEqual(given(), [])
        record = registry(self.repo)
        for status, expected in (("tamamlandi", []), ("bekliyor", ["01_prototip"])):  # A finished job is not opened again for it.
            record["sira"][0]["durum"] = status
            (self.repo / QUEUE).write_text(json.dumps(record), encoding="utf-8")
            plan_files.compile_plan(self.repo, off)
            self.assertEqual(given(), expected)
        (self.repo / QUEUE).write_text(json.dumps({"kararlar": record["kararlar"]}), encoding="utf-8")
        plan_files.compile_plan(self.repo)  # A new job has it from the start.
        self.assertEqual(given(), ["01_prototip"])

    def test_a_new_plan_cannot_give_a_job_the_web_and_an_older_one_keeps_running_without_it(self):
        plan_files.compile_plan(self.repo)
        web = SECOND.replace("zorluk: kolay", "zorluk: kolay\naraclar: context7, web")
        self.write("proje/isler/02_rapor.md", web)
        with self.assertRaisesRegex(ValueError, "02_rapor.md: işi yapana web verilmez.*iş dosyasına yaz"):
            plan_files.compile_plan(self.repo)
        record = registry(self.repo)
        record["sira"][1]["araclar"] = ["context7", "web"]
        (self.repo / QUEUE).write_text(json.dumps(record), encoding="utf-8")
        plan_files.compile_plan(self.repo)
        rows = check(self.repo, setup=True)[0]
        self.assertEqual(rows["02_rapor"]["araclar"], ["context7", "web"])
        self.assertEqual(clean_session.tools_of(self.repo, rows["02_rapor"], rows), ["context7"])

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
        self.write("proje/isler/02_rapor.md", SECOND + SECOND_EXCERPT)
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
        with self.assertRaisesRegex(ValueError, "okunan hiçbir kaynak yok"):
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
            desks = [project_repairs.job_desk(self.repo, state, "@kurulum", {}) for state in (PLANNING, {}, {**PLANNING, "research": False})]
            self.assertEqual([(desk["araclar"], desk.get("websiz", False)) for desk in desks], [([], True), ([], False), ([], False)])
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
        self.assertIn("proje/isler/01_prototip.md başındaki iki `---` satırının arasına `yanit: <seçenek>`", shown)
        self.assertEqual(len(self.calls), 1)
        self.write("proje/isler/01_prototip.md", FIRST.replace("zorluk: zor", "yanit: devam\nzorluk: zor"))
        plan_files.compile_plan(self.repo)
        self.assertEqual(self.run_queue(load(self.root, self.repo))["status"], "ready")
        self.assertEqual([name for name, _ in self.calls][1:], ["günün raporu",
                         "Bitmiş ürünü aç, kullan ve kullanıcının kararlarıyla karşılaştır."])


if __name__ == "__main__":
    unittest.main()
