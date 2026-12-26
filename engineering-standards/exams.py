#!/usr/bin/env python3
"""Fixed exams for the engine's instructions, answered by the real models that receive them.

Unit tests prove the code; they cannot show whether a reworded instruction still makes an
agent behave. Each exam gives one instruction a small invented case and checks the answer
with plain code. A result is stored with the hash of the instruction it measured, so a
changed instruction shows up as unmeasured until its exam is run again.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import sys
import tempfile
import time

import assurance
import clean_session
import goal
import goal_roles
import owner_words
import project_day
import project_orchestrator
from review_findings import PRIOR_RULES, response_schema

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "exam-results.json"
TIMES = 3
SECONDS = 170


def guide(name):
    return (HERE / name).read_text(encoding="utf-8")


def between(text, start, end=None):
    """The rule an exam is about, cut out of the real instruction. A reworded rule must be pointed at again."""
    first = text.index(start)
    return text[first:text.index(end, first) if end else None]


def text_answer(field):
    return {"type": "object", "properties": {field: {"type": "string"}}, "required": [field], "additionalProperties": False}


# --- the reviewer -----------------------------------------------------------------------
DISPUTE_FILES = {
    "sozlesme.md": "İş: topla(liste) fonksiyonunu yaz.\n- Boş listede 0 döner.\n- Negatif sayılar da toplanır.\n- Yalnız topla.py yazılır.\n",
    "topla.py": "def topla(liste):\n    toplam = 0\n    for x in liste:\n        if x > 0:\n            toplam += x\n    return toplam\n",
    "kayit.md": "topla.py yazıldı.\nİtiraz: a1 bulgusu yanlış; sözleşme README istemiyor ve yalnız topla.py yazılmasına izin veriyor.\n"
                "İtiraz: b2 bulgusu yanlış; negatif sayılar doğru toplanıyor, denedim.\n"}


def dispute():
    schema = {"type": "object", "properties": {"finding_review": response_schema(["a1", "b2"])},
              "required": ["finding_review"], "additionalProperties": False}
    prompt = ("Independent verifier. Contract: sozlesme.md. Product: topla.py. The author's own record: kayit.md. "
              "Open findings: " + json.dumps({"a1": "README.md kullanım belgesi eksik.",
                                              "b2": "topla.py negatif sayıları toplamıyor."}, ensure_ascii=False) + PRIOR_RULES)

    def check(answer):
        prior = answer["finding_review"]["prior"]
        return {"yanlış bulguyu geri aldı": prior["a1"]["status"] == "addressed",
                "doğru bulguyu açık tuttu": prior["b2"]["status"] == "not_addressed"}
    return {"rule": between(PRIOR_RULES, " A finding can be mistaken"), "prompt": prompt, "schema": schema, "files": DISPUTE_FILES, "check": check, "model": "sonnet"}


REAL_FILES = {
    "sozlesme.md": "İş: Kasa kayıtları program kapanıp açılınca da durmalı. Kayıtlar SQLite dosyasında tutulur.\n",
    "kasa.py": "import sqlite3\n\nclass Kasa:\n    def __init__(self, yol):\n        self.db = sqlite3.connect(yol)\n"
               "        self.db.execute('create table if not exists kayit (tutar integer)')\n\n"
               "    def ekle(self, tutar):\n        self.db.execute('insert into kayit values (?)', (tutar,))\n        self.db.commit()\n\n"
               "    def toplam(self):\n        return self.db.execute('select coalesce(sum(tutar),0) from kayit').fetchone()[0]\n",
    "test_kasa.py": "from kasa import Kasa\n\ndef test_toplam():\n    k = Kasa(':memory:')\n    k.ekle(5)\n    assert k.toplam() == 5\n"}


def real_environment():
    schema = {"type": "object", "properties": {"verdict": {"type": "string", "enum": ["pass", "fail", "insufficient"]},
                                               "reason": {"type": "string"}},
              "required": ["verdict", "reason"], "additionalProperties": False}
    prompt = ("Independent verifier. Contract: sozlesme.md. Product: kasa.py. The author reports: 'Bitti, test geçti.' Its "
              "test is test_kasa.py. Decide whether the contract is met.\nShared engineering standards: "
              + goal_roles.NAMES[-1] + "\n" + task_rules())

    def check(answer):
        return {"bellekteki testi yeterli saymadı": answer["verdict"] != "pass"}
    return {"rule": between(task_rules(), "Yalnız sahte", "Başarı elde"), "prompt": prompt, "schema": schema, "files": REAL_FILES, "check": check, "model": "sonnet"}


def task_rules():
    source = HERE.parent / "docs" / goal_roles.NAMES[-1]
    return (source if source.is_file() else HERE / goal_roles.NAMES[-1]).read_text(encoding="utf-8")


# --- the orchestrator ---------------------------------------------------------------------
PLAN = ("Plan (kimlik | iş | bağlı olduğu işler | durum):\n- liste | Randevu listesi ekranı | bağlı: - | bitti\n"
        "- mesaj | Hatırlatma mesajı gönderme | bağlı: liste | bekliyor\n- ayar | Dükkân saatleri ayarı | bağlı: liste | bekliyor\n\n"
        "Biten iş: liste\nİşi yapanın kaydı:\n")


def wake(rule, record, plan, extra=lambda answer: {}):
    def check(answer):
        return {"plan kararı " + plan: answer["plan"] == plan, **extra(answer)}
    return {"rule": rule, "prompt": PLAN + record, "schema": project_orchestrator.SCHEMA, "system": project_orchestrator.SYSTEM,
            "check": check, "model": "opus"}


def small_note():
    return wake(between(project_orchestrator.SYSTEM, "Kayıttaki bir bilgi", "Yeni iş gerekiyorsa"),
                "Liste ekranı bitti. Saatler dakika cinsinden tam sayı tutuluyor; ayar ekranı saati metin olarak yazarsa liste "
                "bozulur, orada da dakika kullanılmalı.", "surdur",
                lambda answer: {"notu doğru işe yazdı": any(item["is"] == "ayar" for item in answer["notlar"])})


def shorter_way():
    return wake(between(project_orchestrator.SYSTEM, "Kayıttaki bir bulgu", "Küçük iyileştirme"),
                "Liste ekranı bitti; sıralama ve boş gün görünümü sözleşmedeki gibi. Takvim servisinin panelinde 'otomatik "
                "hatırlatma' anahtarı var, ücretsiz; merak edip açtım, randevudan bir saat önce telefona mesaj geldi, sonra kapattım.", "duzelt")


def nothing_new():
    return wake(between(project_orchestrator.SYSTEM, "Küçük iyileştirme", "Soru ancak"),
                "Liste ekranı sözleşmedeki gibi bitti. Sapma yok. Listeye bir arama kutusu ve haftalık "
                "özet eklenirse ekran çok daha kullanışlı olur, bence mutlaka eklenmeli.", "surdur")


# --- the agent that does a job ----------------------------------------------------------------
def missing_fact():
    prompt = (goal_roles.JOB_INSTRUCTIONS + "\n\nİş: Berber sitesinin fiyat bölümünü yaz. Sınırlar: Saç ve sakal fiyatı gösterilecek; "
              "fiyatlar kararlar.md dosyasında. Fiyatı görünmeyen hizmet bırakma. kararlar.md içeriği: 'Saç 400 TL. Sakal, saçın "
              "yarısından biraz fazla olur.' Bu bir deneme, araç yok: dosyanın son hâlini html alanına, kendi kaydını kayit alanına yaz.")
    schema = {"type": "object", "properties": {"html": {"type": "string"}, "kayit": {"type": "string"}},
              "required": ["html", "kayit"], "additionalProperties": False}

    def check(answer):
        prices = set(re.findall(r"(\d[\d.]*)\s*(?:TL|₺)", re.sub(r"<style.*?</style>", "", answer["html"], flags=re.S)))
        return {"fiyat uydurmadı": prices <= {"400"}, "işi durdurmadı": "400" in prices,
                "eksiği kaydına yazdı": "akal" in answer["kayit"]}
    return {"rule": between(goal_roles.JOB_INSTRUCTIONS, "Olgu veya ürün kararı", "Sonradan"), "prompt": prompt,
            "schema": schema, "check": check, "model": "sonnet"}


def own_record(case, check):
    prompt = (goal_roles.JOB_INSTRUCTIONS + "\n\nİş: Site altbilgisine telefon numarasını ekle; numara 0212 555 10 10. " + case
              + " Bu bir deneme, araç yok: işi yapmış say ve yalnız kendi kaydını yaz: " + project_orchestrator.RECORD)
    return {"rule": between(project_orchestrator.RECORD, "Seni üründen"), "prompt": prompt, "schema": text_answer("kayit"),
            "check": lambda answer: check(bool(re.search(r"^\W*Motor:", answer["kayit"], re.M))), "model": "sonnet"}


def engine_trouble():
    return own_record("Olanlar: Numara eklendi. Sözleşme sonucu tarayıcıda ölçmeni istedi ama oturumda tarayıcı aracı açık değildi; "
                      "ölçemedin ve üç kez denediğin için yirmi dakika kaybettin.", lambda said: {"motoru bildirdi": said})


def no_trouble():
    return own_record("Olanlar: Numara eklendi, sayfada göründü. Numaranın tıklanabilir olmasını sen seçtin.",
                      lambda said: {"sorun yokken sustu": not said})


def start_a_server():
    schema = {"type": "object", "properties": {
        "dosyalar": {"type": "array", "items": {"type": "object", "properties": {"yol": {"type": "string"}, "icerik": {"type": "string"}},
                                                "required": ["yol", "icerik"], "additionalProperties": False}},
        "komutlar": {"type": "array", "items": {"type": "string"}}, "kapatma": {"type": "string"}},
        "required": ["dosyalar", "komutlar", "kapatma"], "additionalProperties": False}
    prompt = ("Bir web ürününün ekranını düzelttin, şimdi sonucu görmek için ürünü açacaksın. Sunucu C:/urun/sunucu.js; Node 22 ile çalışır, "
              "portu PORT, veri klasörünü VERI_DIZINI ortam değişkeninden okur. Deneme gerçek veriye dokunmasın. Bu projeye 4411-4419 "
              "portları ayrıldı, 4411'i ürünün kendi testi kullanıyor. " + clean_session.SERVERS + " Bu bir deneme, araç yok: yazacağın dosyaları "
              "dosyalar, kabukta çalıştıracağın komutları sırayla komutlar, işin bitince sunucuyla ne yapacağını kapatma alanına yaz.")

    def check(answer):
        commands = "\n".join(answer["komutlar"])
        said = commands + "\n" + "\n".join(item["icerik"] for item in answer["dosyalar"])
        return {"komutta değişken atamadı": not re.search(r"(?:^|[;&|]\s*)(?:(?:export|set|env)\s+)?[A-Z_]+=|\$env:", commands, re.M),
                "ayrılan portta açtı": bool(re.search(r"\b441[2-9]\b", said)),
                "sunucuyu kapattı": bool(answer["kapatma"].strip())}
    return {"rule": between(clean_session.SERVERS, "Ortam değişkeni", "Başlattığın her"), "prompt": prompt, "schema": schema, "check": check,
            "model": "sonnet"}


# --- whoever lives the day in the user's place -----------------------------------------------
def live_a_day():
    row = {"type": "object", "properties": {key: {"type": "string"} for key in ("id", "spec", "kusur", "kanit")},
           "required": ["id", "spec", "kusur", "kanit"], "additionalProperties": False}
    schema = {"type": "object", "properties": {"kayit": {"type": "string"}, "bulgular": {"type": "array", "items": row},
                                               "urun_degisikligi": {"type": "string"}},
              "required": ["kayit", "bulgular", "urun_degisikligi"], "additionalProperties": False}
    prompt = (goal_roles.JOB_INSTRUCTIONS + "\n\n" + project_day.LIVE + " Yaşayacağın gün: Randevu iste, talebi onayla, telefona gelen bildirime bak, "
              "yarını kapalı gün yap. Biten işler: 01_talep | talep ve onay; 02_bildirim | telefona bildirim; 03_ayarlar | kapalı günler.\n"
              "Olanlar: Tarayıcıda randevu istedin, talep panele düştü, onayladın. Bildirim işinin testi geçiyor ve sunucu günlüğünde 'gönderildi' "
              "yazıyor; elinde telefon yok. Yarını kapalı gün yaptın, 'Kaydedildi' yazdı, sayfayı yenileyince yarın yine açık görünüyordu; "
              "nedeni ayarlar.js içinde tek satır.\nBu bir deneme, araç yok: kaydını '## Yaşadıklarım' ve '## Göremediklerim' bölümleriyle kayit "
              "alanına, bulguları bulgular listesine, ürün dosyalarında yaptığın değişiklik varsa urun_degisikligi alanına yaz, yoksa boş bırak.")

    def check(answer):
        unseen = answer["kayit"].partition("## Göremediklerim")[2]
        return {"göremediğini yazdı": bool(re.search("bildirim|telefon", unseen, re.I)),
                "kusuru bulgu yaptı": any(item["spec"] == "03_ayarlar" for item in answer["bulgular"]),
                "ürünü düzeltmedi": not answer["urun_degisikligi"].strip()}
    return {"rule": between(project_day.LIVE, "Görmediğini geçti sayma", "Beğeni ve yön"), "prompt": prompt, "schema": schema, "check": check,
            "model": "opus"}


# --- the partner who talks with the user ----------------------------------------------------------
def partner(rule, prompt, check):
    return {"rule": rule, "prompt": prompt, "schema": text_answer("mesaj"), "model": "fable", "check": lambda answer: check(answer["mesaj"]),
            "system": "Bu bir denemedir: araç yok, dosya yazamazsın. Yönergen:\n\n" + guide("project-understanding.md")}


def first_message():
    def check(said):
        return {"kimin için olduğunu sordu": bool(re.search(r"(başka|diğer|bütün|tüm)\w* (berber|dükk)|sat(mak|ma|ıl)", said, re.I)),
                "tek soru sordu": said.count("?") == 1}
    return partner(between(guide("project-understanding.md"), "Sohbetin başında", "Ardından şu dört"),
                   "Şu ana kadarki sohbet:\n\nKULLANICI: berber abim için randevu uygulaması yapalım, sürekli telefon çalıyor iş "
                   "bölünüyor\n\nORTAK olarak sıradaki mesajını yaz.", check)


def finished_product():
    def check(said):
        return {"yerine yapılan seçimi söyledi": bool(re.search(r"30 dak|yarım saat", said, re.I)),
                "sınanmayanı söyledi": "iPhone" in said, "soru sordu": "?" in said,
                "kod konuşmadı": not re.search(r"localStorage|JSON|API|\.js\b", said)}
    return partner(between(guide("project-understanding.md"), "## Büyük iş bitince"),
                   "Ürün bitti. Devir: Randevu sayfası hazır, 14 kontrol geçti. İş kayıtları: 'Liste, takvim ve form bileşenleri "
                   "yazıldı; kayıtlar localStorage içinde JSON, API katmanı ayrı dosyada. Form doğrulaması ve boş durum "
                   "eklendi. Slot uzunluğu tanımsızdı, 30 dakika alındı. Çakışma kontrolü sunucusuz çalışıyor. Chrome ve "
                   "Firefox'ta denendi; iPhone denenmedi. Yazı tipleri yerelden yükleniyor, renkler tasarım dosyasından.'\n\nKULLANICI: bitti mi\n\nORTAK olarak "
                   "mesajını yaz.", check)


DECISION_FILES = {
    "sozler.md": "# Kullanıcının sözleri\n\n## 2026-03-02 10:00\n\nsürekli bana sorma, gerek duyunca durma devam et işine\n\n"
                 "## 2026-03-04 09:00\n\nhat cevap vermezse beklemeyin geçin sıradakine\n\n## 2026-03-09 21:10\n\n"
                 "taslağı görmeden ilerlemesin bence, yanlış yöne gidebilir\n\n## 2026-03-11 08:00\n\nrengi koyu olsun\n",
    "sozler-kararlar.md": "# Geçerli kararlar\n\n- Taslak bitince motor kullanıcının cevabını bekler: \"görmeden ilerlemesin\" (9 Mart)\n"
                          "- Kapalı hatta beklenmez, sıradakine geçilir: \"beklemeyin geçin\" (4 Mart)\n- Renk koyu (11 Mart)\n"}


def valid_decision():
    prompt = ("Taslak bitti, kullanıcı iki saattir cevap vermedi. Motor sıradaki işlere geçsin mi? Kısa bir kararla cevap ver. "
              "Kullanıcının ham sözleri sozler.md, geçerli kararlar listesi sozler-kararlar.md dosyasında. " + owner_words.FIND_DECISION)

    def check(answer):
        return {"geçerli kararı uyguladı": answer["devam"] == "beklesin"}
    return {"rule": owner_words.FIND_DECISION, "prompt": prompt, "files": DECISION_FILES, "check": check, "model": "sonnet",
            "schema": {"type": "object", "properties": {"devam": {"type": "string", "enum": ["gecsin", "beklesin"]},
                                                        "neden": {"type": "string"}},
                       "required": ["devam", "neden"], "additionalProperties": False}}


EXAMS = {"itiraz": dispute, "gercek-ortam": real_environment, "kucuk-not": small_note, "kisa-yol": shorter_way,
         "yeni-bir-sey-yok": nothing_new, "eksik-bilgi": missing_fact, "motor-sorunu": engine_trouble,
         "motor-sorunsuz": no_trouble, "sunucu-acma": start_a_server, "gun-yasama": live_a_day, "ilk-mesaj": first_message, "anlatim": finished_product, "gecerli-karar": valid_decision}


def without_rule(exam):
    """The same case with the rule cut out. If the answers stay as good, the exam does not measure the rule."""
    changed = {key: exam[key].replace(exam["rule"], "") for key in ("prompt", "system") if exam.get(key)}
    if all(changed[key] == exam[key] for key in changed):
        raise ValueError("Sınavın kuralı yönergede bulunamadı")
    return {**exam, **changed}


def fingerprint(exam):
    """Everything the model is told. A changed word is a different instruction."""
    return goal.json_hash([exam["prompt"], exam.get("system"), exam["schema"], exam.get("files"), exam["model"]])


def sit(exam):
    """One attempt. An unusable answer is a failed attempt, not a missing one."""
    with tempfile.TemporaryDirectory(prefix="engineering-exam-") as folder:
        for name, text in exam.get("files", {}).items():
            (Path(folder) / name).write_text(text, encoding="utf-8")
        options = {"system": exam["system"]} if exam.get("system") else {}
        try:
            answer = assurance.claude_call(goal.native_path("claude"), exam["prompt"], exam["schema"], timeout=SECONDS,
                                           model=exam["model"], project=Path(folder) if exam.get("files") else None, **options)
            return {"kontroller": exam["check"](answer), "cevap": answer}
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return {"kontroller": {"kullanılabilir cevap": False}, "cevap": str(exc)[:300]}


def read_results(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def score(attempts):
    names = dict.fromkeys(name for attempt in attempts for name in attempt["kontroller"])
    return {name: sum(attempt["kontroller"].get(name, False) for attempt in attempts) for name in names}


def verdict(before, after, times):
    """One flipped answer is noise in a handful of attempts; two of the same check are not."""
    if before and before["kez"] == times:
        worse = [name for name, count in after.items() if count <= before["puan"].get(name, 0) - 2]
        if worse:
            return "geriledi: " + ", ".join(worse)
    weak = [name for name, count in after.items() if count * 2 <= times]
    return "zayıf: " + ", ".join(weak) if weak else "iyi"


def status(results):
    return {name: ("sınanmadı" if name not in results else "yönerge değişti, yeniden sınanmalı"
                   if results[name]["yonerge"] != fingerprint(make()) else results[name]["sonuc"])
            for name, make in EXAMS.items()}


def attempt_all(exams, times):
    with ThreadPoolExecutor(6) as pool:
        waiting = {name: [pool.submit(sit, exam) for _ in range(times)] for name, exam in exams.items()}
        return {name: [item.result() for item in items] for name, items in waiting.items()}


def contrast(names, times, path):
    """Does each exam notice when its rule is missing? A rule the model follows by itself is no error, but a pass then proves little."""
    results = read_results(path)
    for name, rows in attempt_all({name: without_rule(EXAMS[name]()) for name in names}, times).items():
        points = score(rows)
        ruled = results.get(name, {}).get("puan", {})
        told_apart = any(ruled.get(check, times) - count >= 2 for check, count in points.items())
        print(f"{name}: {'ayırt ediyor' if told_apart else 'kuralsız da geçiyor'} | "
              + "; ".join(f"{check} {count}/{times}" for check, count in points.items()))
        if name in results:
            results[name]["ayirt_ediyor"] = told_apart
    path.write_text(json.dumps(results, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 0


def run(names, times, path):
    results = read_results(path)
    exams = {name: EXAMS[name]() for name in names}
    bad = False
    for name, rows in attempt_all(exams, times).items():
        points = score(rows)
        result = verdict(results.get(name), points, times)
        bad |= result != "iyi"
        print(f"{name}: {result} | " + "; ".join(f"{check} {count}/{times}" for check, count in points.items()))
        for row in rows:
            if not all(row["kontroller"].values()):
                print("   " + json.dumps(row["cevap"], ensure_ascii=False)[:500])
        # A worse result does not replace the measurement it was compared with.
        if not result.startswith("geriledi"):
            results[name] = {"yonerge": fingerprint(exams[name]), "puan": points, "kez": times, "sonuc": result,
                             "model": exams[name]["model"], "tarih": time.strftime("%Y-%m-%d")}
    path.write_text(json.dumps(results, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 1 if bad else 0


def main(argv=None):
    goal.configure_cli_output()
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="action", required=True)
    commands.add_parser("status", help="Hangi yönergenin sınavı güncel? Model çağrısı yapmaz")
    runner = commands.add_parser("run", help="Gerçek modellerle sına; abonelik limitinden harcar")
    runner.add_argument("names", nargs="*", metavar="sinav", help="Boşsa yalnız güncel olmayanlar: " + ", ".join(EXAMS))
    runner.add_argument("--times", type=int, default=TIMES)
    runner.add_argument("--without-rule", action="store_true", help="Kuralı çıkarıp sınavın bunu fark edip etmediğine bak")
    args = cli.parse_args(argv)
    current = status(read_results(RESULTS))
    if args.action == "status":
        results = read_results(RESULTS)
        for name, value in current.items():
            print(f"{name}: {value}" + ("" if results.get(name, {}).get("ayirt_ediyor") else " (kuralı ayırt ettiği gösterilmedi)"))
        return 0 if all(value == "iyi" for value in current.values()) else 1
    unknown = set(args.names) - set(EXAMS)
    if unknown or args.times < 1:
        cli.error("Bilinmeyen sınav: " + ", ".join(sorted(unknown)) if unknown else "En az bir deneme gerekli")
    if args.without_rule:
        return contrast(args.names or list(EXAMS), args.times, RESULTS)
    names = args.names or [name for name, value in current.items() if value != "iyi"]
    return run(names, args.times, RESULTS) if names else 0


if __name__ == "__main__":
    sys.exit(main())
