"""Turn product defects into ordinary Goal Engine work and reopen the final audit."""
from string import Template
from pathlib import PurePosixPath
import re

import goal
import project_map
import project_shape
from goal_roles import COMPARE_QUESTION, PRODUCT_QUESTION, REVIEWER, REVIEWER_ONLY, REVIEWER_VIEW, SCREEN_QUESTION, as_constraint, asked
from project_inputs import REVIEW, RISK, researching, template, write_json, write_once
from clean_session import OWN_WORDS, desk
from plan_files import comparison
from project_modules import belongs
from project_orchestrator import RECORD, record_path
from project_plan import QUEUE, decision_rows, decisions_at, document, given_source, path_in, read, read_json, registry

# These agents know only their own job. Audits compare the whole product with the decisions.
JOB_KINDS = ("urun", "duzeltme")
# A repair is held to the same words and the same review as the job it repairs.
SHARED = ("ekran", "hassas", "sozler", "ornekler")
FULL_ASSURANCE = "Spec ve hedefte tarif edilen ağır doğrulamaların ayrı kanıtları geçerli."


def decision_audit(repo, locations):
    record = registry(repo)
    criteria = {}
    handoff = locations["devir"]
    if locations.get("devir_bolumu"):
        handoff += f" — bölüm: {locations['devir_bolumu']}"
    for decision in decision_rows(repo, record=record):
        path = decision["path"]
        if path in record.get("kapsam_disi", {}):
            continue
        key = "karar_" + goal.json_hash(path)[:58]
        if key in criteria:
            raise ValueError(f"Son denetim karar ölçütü çakışıyor: {path}")
        criteria[key] = (
            f"{path} içindeki tüm geçerli ürün kararları, gerçek ürün çalıştırılarak veya kullanılacağı "
            "biçimde gözlenerek karşılaştırıldı. Her kararın karşılığı gözlenen kanıtla gösterildi. "
            f"Uyumsuz veya eksik her sonuç {locations['bulgu_girdileri']} kaydına ilgili tamamlanmış iş "
            f"kimliği, kusur ve kanıtıyla yazıldı. Açık uyumsuzlukta fail, yetersiz kanıtta insufficient. "
            f"Sonuç ve ürünü açma yolu {handoff} kaydında özetlendi.")
    criteria["urun_denetime_devir"] = (
        f"{handoff} kaydı, karar karşılaştırmasının sonucunu, açık sınırları ve kullanıcının gerçek ürünü "
        "nerede, nasıl açıp görebileceğini özetliyor.")
    return criteria


def shots_folder(record):
    record = PurePosixPath(record)
    return (record.parent.parent / "ekran-goruntuleri" / record.stem).as_posix() + "/"


def owned(row, rows):
    """A repair also works on the files of the job it repairs."""
    names = [*row.get("sahiplik", [])]
    while row.get("tur") == "duzeltme" and row.get("depends_on"):
        row = rows[row["depends_on"][0]]
        names += row.get("sahiplik", [])
    return names


def mended(repo, row):
    """The files a repair may change besides its own: those of the job it repairs. Other jobs have none."""
    return owned(row, {item["id"]: item for item in registry(repo)["sira"]})[len(row.get("sahiplik", [])):]


def produced(name, row, rows, locations):
    """Whether a job writes this file or keeps it among its pictures; a repair works on what the repaired job made."""
    own = [*row.get("sahiplik", []), *([shots_folder(record_path(locations, row["id"]))] if row.get("ekran") else [])]
    return belongs(name, {item.casefold() for item in own}) or (
        row.get("tur") == "duzeltme" and produced(name, rows[row["depends_on"][0]], rows, locations))


def pairs_of(repo, row, locations):
    """The comparisons of an update whose new side this job makes."""
    if row.get("tur", "urun") not in JOB_KINDS or not (pairs := comparison(repo)[0]):
        return []
    rows = {item["id"]: item for item in registry(repo)["sira"]}
    return [pair for pair in pairs if produced(pair[1], row, rows, locations)]


def shown(name):
    """Tests and notes may still be written after the last look at the screen; every other file can change it."""
    path = PurePosixPath(name.lower())
    return path.suffix != ".md" and not re.search(r"(^|/)(tests?|kontrol|__tests__)/|(^|/)test_|[._](test|spec)\.", path.as_posix())


def writable(paths, key, rows):
    """What a job may change without a reviewer."""
    row, record = rows[key], record_path(paths, key)
    names = [record, paths["bulgu_girdileri"], *([shots_folder(record)] if row.get("ekran") else [])]
    if row.get("tur", "urun") not in JOB_KINDS:
        names += [paths[key] for key in ("devir", "sistem_kararlari") if key in paths]
    return names + owned(row, rows)


def job_desk(repo, state, key, rows):
    """The chosen tools, and for a product job which files are its own and which belong to another job."""
    row = rows.get(key)
    result = desk(repo, row, rows if row else {})
    if row is None and researching(state):  # The research session looked at the web for this planner.
        result["websiz"] = True
    if row and row.get("tur", "urun") in JOB_KINDS:
        result["kayit"] = record_path(state["paths"], key)
    if row:
        result["yazabilir"] = writable(state["paths"], key, rows)
    if row and state.get("guncelleme") and (pairs := pairs_of(repo, row, state["paths"])):
        result["karsilastirma"] = {"ciftler": pairs, **{name: state["guncelleme"][name] for name in ("eski", "zaman")}}
        result["yazabilir"] += [name for old, new, _ in pairs for name in (old, new)]
    if "kayit" in result and row.get("ekran"):
        result["ekran"] = {"klasor": shots_folder(result["kayit"]), "dosyalar": [name for name in owned(row, rows) if shown(name)]}
    if row and row.get("tur", "urun") == "urun" and row.get("sahiplik"):
        findings = state["paths"]["bulgu_girdileri"]
        result["dosyalar"] = {
            "benim": [*row["sahiplik"], record_path(state["paths"], key), findings], "bulgular": findings,
            "baskasinin": {name: other for other, item in rows.items() if other != key
                           for name in item.get("sahiplik", []) if name not in row["sahiplik"]}}
    return result


PART = ("Yaptığın parça bu bütüne uysun ve kararlarda yazmayan ayrıntıyı ona göre seçebilesin diye verilir. Yapacağın iş "
        "sözleşmendeki kadardır")
# A user can say what the product must have, but seldom what would delight them. A feature of that kind is the planner's to add,
# who sees every job and decision; how the part looks and behaves is known best by whoever makes it.
TOUCH = ("Yaptığın parça bu bütüne uysun diye verilir. Ayrıntıyı en iyi onu yapan bilir: sözleşmenin yaptırdığı şeyin nasıl göründüğünde ve "
         "davrandığında, kararların sustuğu yerde şekle uyanı seçmekte serbestsin. İyi bir dokunuş kat ve kaydına kendi katkın olarak yaz ki "
         "kullanıcı görsün. Yeni özelliği planı yazan katar, çünkü bütün işleri ve kararları o görür; aklına geleni kaydına öneri olarak yaz, "
         "yapma. Kullanıcının verdiği karar olduğu gibi kalır")


def shape_terms(repo, why=PART):
    """What the whole product is in the user's mind, word for word; a project without that section says nothing."""
    text = project_shape.shown(repo)
    return [f"Ürünün bütünü: kullanıcının zihnindeki şekil, karar dosyasından aynen. {why}:\n{text}"] if text else []


def told_words(repo, row):
    """The user's own words the job points at, word for word, for its maker and its reviewer alike."""
    if not row.get("sozler"):
        return []
    words = "\n\n".join(f"[{path}{' — ' + section if section else ''}]\n{document(repo, path, section).strip()}"
                        for path, section in row["sozler"])
    return [
        f"{OWN_WORDS} {'Ekran' if row.get('ekran') else 'İş'} bunlara göre yapılır; "
        "sözleşmedeki kısa tarif bunların yerine geçmez:\n" + words,
        *(["Kullanıcının örnek görselleri; başlamadan aç ve bak: " + ", ".join(row["ornekler"]) + "."] if row.get("ornekler") else [])]


def screen_terms(repo, row, record):
    """The words of the job, and for a screen how it is looked at."""
    if not row.get("ekran"):
        return told_words(repo, row), {}
    shots = shots_folder(record).rstrip("/")
    return [
        *told_words(repo, row),
        f"Ekranı playwright ile aç. Görüntüleri filename vererek PNG olarak {shots}/ altına kaydet (ör. {shots}/390-tr.png, "
        f"{shots}/1440-tr.png), sonra her dosyayı açıp gözünle bak. Sözlere uymayan, sıkışık veya boş duran yeri düzelt; "
        "uyana kadar tekrarla. Dosyalarını son kez değiştirdikten sonra iki genişliği de yeniden çek: motor görüntülerin "
        "genişliğini ve saatini kapanışta kendisi denetler.",
        REVIEWER_ONLY + " ekran_goruldu ölçütünde 'ekran kullanıcının istediği gibi mi' sorusunu yukarıdaki sözlere göre "
        f"yanıtla. {shots}/ altındaki görüntüleri ve örnek görselleri aç, kendi gözünle bak. Ürünü tarayıcıda açamazsın; neyi "
        "göremediğini findings alanına açıkça yaz. Görüntü dosyaları var ama araçların onları göstermiyorsa 'Görüntülere "
        "bakamadım' diye yaz ve koddan değerlendir; bu tek başına ret veya insufficient nedeni değildir. Görüntü hiç yoksa "
        f"ölçüt karşılanmamıştır. {SCREEN_QUESTION} ölçütünde de aynısı geçerlidir.",
    ], {"ekran_goruldu": (
        "Ekran telefon (390) ve bilgisayar (1440) genişliğinde, ürünün her dilinde tarayıcıda gerçekten açıldı, görüntüsüne "
        f"bakıldı ve kullanıcının kendi sözleriyle karşılaştırıldı; ekran bu sözlere uyuyor. Görüntüler {shots}/ altında.")}


def job_definition(repo, row, locations, spec, contract, compare):
    """Everything one job agent needs, once: why and what the product is, then its contract and the rules of the work, and the
    user's own words last."""
    record = record_path(locations, row["id"])
    words, seen = screen_terms(repo, row, record)
    pairs = pairs_of(repo, row, locations) if compare else []
    makes = row.get("tur", "urun") == "urun"  # A repair mends what was found and chooses nothing new.
    others = mended(repo, row)
    shape = shape_terms(repo, TOUCH if makes else PART)
    return goal.spec({
        "objective": spec["objective"],
        "constraints": [
            *(["Neden: " + row["neden"].strip()] if row.get("neden") else []),
            *shape,
            *([REVIEWER_ONLY + " işin kendi parçası ürünün bütününe, kullanıcının zihnindeki şekle uymuyorsa bulgu olarak yaz. Şeklin "
               "başka işlere düşen kısmının bu işte bulunmaması kusur değildir."
               + (" İşi yapan, görünüş ve davranış ayrıntısını seçmekte serbesttir: şekle uyan ve kayıtta işin kendi katkısı olarak "
                  "yazılan ayrıntı kusur değildir. Şekle uymayan ya da kullanıcının bir kararını çiğneyen katkı ile sözleşmede olmayan yeni özellik "
                  "bulgudur." if makes else "")] if shape else []),
            *([REVIEWER_ONLY + " bu iş planı yazanın kendi katkısını taşıyor (`katki: evet`); sözleşmesindeki, kullanıcının istemediği özellik "
               "bu yüzden kusur değildir."] if row.get("katki") else []),
            *spec["constraints"],
            f"İş sözleşmesi ({contract}):\n{document(repo, row['spec'], row.get('bolum')).strip()}",
            *given_source(row),
            *(["Sürüm karşılaştırması: kullanıcı bu güncellemede aynı girdinin eski ve yeni sonucunu yan yana görecek. İkisi de şu "
               "dosyalarda dursun; motor ikisinin varlığını ve yeninin bu turda üretildiğini kapanışta denetler:\n"
               + "\n".join(f"- eski: {old}, yeni: {new}, aynı girdi: {given}" for old, new, given in pairs)] if pairs else []),
            decisions_at(repo, row),
            project_map.TOLD,
            *(["Yazacağın dosyalar: " + ", ".join([*row["sahiplik"], *others]) + "."
               # The contract of a repair opened by an earlier engine names only its evidence file.
               + (" İlk dosya bu düzeltmenin kanıt dosyasıdır, ötekiler düzeltilen işin dosyalarıdır; bulgunun gerektirdiği değişiklik onlarda da "
                  "kapsam içidir. Sözleşmedeki 'Sahip Olunan Dosyalar' bölümü yalnız kanıt dosyasını sayıyorsa da bu satır geçerlidir." if others else "")]
              if row.get("sahiplik") else []),
            f"Kendi kaydını {record} dosyasına yaz: {RECORD} Ölçüm çıktısını, "
            "değişiklik listesini ve sözleşmeyi kopyalama.",
            REVIEWER_ONLY + " iş kaydının uzunluğu ret nedeni değildir.",
            f"Dayandığın önceki işte kusur görürsen {locations['bulgu_girdileri']} listesine id, spec (işin kimliği), kusur, kanit "
            "alanlarıyla ve benzersiz kimlikle ekle. İşinin geçmesi başka bir işin dosyasını gerektiriyorsa da böyle "
            "bildir; sözleşmen yazacağın dosyaları sınırlasa bile bu kayda ekleyebilirsin. Motor önce o düzeltmeyi "
            "yaptırır, sonra senin işini sürdürür. Sırayı ve bulgu sicilini değiştirme.",
            REVIEW,
            *as_constraint(REVIEWER_VIEW, (PRODUCT_QUESTION,)),
            *words,
        ],
        "acceptance_criteria": {
            **spec["acceptance_criteria"], **seen,
            "project_lifecycle": "İş sözleşmesi, kullanıcının bu işe verilen sözleriyle birlikte, güncel kanıtlarla tamamlandı ve davranış ilgili bir teknik kontrolle "
                                 f"sınandı. {record} yapılanı, gerekçesini ve sonraki işleri etkileyen notları anlatıyor.",
            **asked(REVIEWER, [key for key, on in ((SCREEN_QUESTION, row.get("ekran")), (COMPARE_QUESTION, pairs)) if not on]),
            **({"full_assurance": FULL_ASSURANCE} if row.get("denetim") == "tam" else {})}})


def definition(repo, row, locations, *, compare=False):
    """compare says that an update is open; its comparison stays in the plan long after the owner has accepted it."""
    spec = goal.spec(read_json(repo, row["hedef"]))
    contract = row["spec"] + (f" — bölüm: {row['bolum']}" if row.get("bolum") else "")
    if row.get("tur", "urun") in JOB_KINDS:
        return job_definition(repo, row, locations, spec, contract, compare)
    criteria = dict(spec["acceptance_criteria"])
    criteria["project_lifecycle"] = (
        f"İş sözleşmesi {contract} ve kabul ölçütleri güncel kanıtlarla tamamlandı. "
        "Geçerli davranış, ilgili bir teknik kontrolle sınandı. Devir kaydı güncel.")
    if row.get("denetim") == "tam":
        criteria["full_assurance"] = FULL_ASSURANCE
    if row.get("tur") == "son-denetim":
        audit = decision_audit(repo, locations)
        if criteria.keys() & audit.keys():
            raise ValueError("Son denetim için ayrılmış ölçüt adı hedef dosyasında yeniden kullanılmış")
        criteria.update(audit)
    final = (["Kayıtlı ürün kontrollerini motor her turda çalıştırır; onları yineleme ve yeni bir denetim aracı kurma. "
              "Emeğini kontrollerin göremeyeceğine ver: ürünü aç, kullan, ekran görüntülerine gözünle bak ve "
              "kararlarla karşılaştır. Kaydı kısa tut.",
              *(["Ürünün bütünü: kullanıcının zihnindeki şekil, karar dosyasından aynen. Tek tek kararlar karşılansa da ürün bu bütüne "
                 "uymuyorsa bunu da uyumsuzluk olarak yaz. İş kayıtlarında işin kendi katkısı olarak yazılmış, şekle uyan ayrıntı uyumsuzluk değildir; "
                 "başında `katki: evet` yazan iş dosyasında planı yazanın kendi katkısı olarak yazılmış özellik de değildir. Şekle uymayanı, bir "
                 "kararı çiğneyeni ve hiçbir sözleşmede olmayan yeni özelliği yaz:\n" + shape] if (shape := project_shape.shown(repo)) else [])] if row.get("tur") == "son-denetim" else [])
    return goal.spec({
        "objective": spec["objective"],
        "constraints": [
            *spec["constraints"],
            f"İş sözleşmesi {contract}. Devir {locations['devir']}. "
            f"Kullanıcı soruları {locations['sorular']}. Kayıt {QUEUE}.",
            project_map.TOLD,
            RISK, REVIEW, *as_constraint(REVIEWER_VIEW, () if row.get("tur") == "son-denetim" else (PRODUCT_QUESTION,)), *final,
            (f"Ürün sonucunu veya sonraki işleri etkileyen teknik seçimlerini gerekçeleriyle "
             f"{locations['sistem_kararlari']} kaydına ekleyebilirsin."
             if "sistem_kararlari" in locations else
             "Ürün sonucunu değiştiren soru dışında teknik kararları kendin ver ve devir kaydına yaz."),
            f"Önceki bir spec'te kusur görürsen {locations['bulgu_girdileri']} listesine id, spec (işin kimliği), kusur, kanit "
            "alanlarıyla ekle. Yeni veya tekrar eden bir kusur için benzersiz kimlik kullan. "
            "Sırayı ve bulgu sicilini değiştirme.",
        ],
        "acceptance_criteria": criteria,
    })


def independent(history, completed):
    """Read existing bound evidence, including earlier rejections of the same turn."""
    records = {}
    for attempt in history:
        for row in (*attempt.get("stop_rejections", []), attempt):
            proof = row.get("independent_findings") or row.get("review_feedback") or {}
            identity = row.get("receipt_identity") or {}
            if (proof.get("version") != row.get("version")
                    or not all(re.fullmatch(r"[0-9a-f]{64}", identity.get(key) or "")
                               for key in ("goal_id", "attempt", "nonce", "spec_sha256"))
                    or not all(re.fullmatch(r"[0-9a-f]{64}", proof.get(key) or "")
                               for key in ("request_sha256", "response_sha256"))):
                continue
            for finding in (proof.get("finding_review") or {}).get("new", []):
                description = finding["description"]
                if not description.startswith("[spec:") or finding.get("kind") == "question":
                    continue
                targets = [key for key in completed if description.startswith(f"[spec:{key}]")]
                key = max(targets, key=len, default=None)
                if key is None:
                    continue
                defect = description[len(f"[spec:{key}]"):].strip()
                if not defect:
                    continue
                name = "review-" + goal.json_hash([identity["goal_id"], key, " ".join(defect.split())])
                records.setdefault(name, {"id": name, "spec": key, "kusur": defect,
                                          "kanit": finding["evidence"],
                                          "kaynak": "review:" + proof["response_sha256"]})
    return records


def repair_row(finding, locations, original):
    name = "duzeltme-" + goal.json_hash(finding["id"])
    folder = PurePosixPath(locations.get("duzeltmeler", PurePosixPath(locations["bulgular"]).parent))
    return {
        "id": name, "spec": (folder / f"{name}.md").as_posix(),
        "hedef": (folder / f"{name}.json").as_posix(), "depends_on": [finding["spec"]],
        "sahiplik": [(folder / f"{name}-kanit.md").as_posix()],
        "durum": "bekliyor", "denetim": "standart", "tur": "duzeltme",
        **{key: original[key] for key in SHARED if key in original},
    }


def repair_files(repo, row, finding, original, locations):
    evidence = row["sahiplik"][0]
    contract = original["spec"] + (f" — bölüm: {original['bolum']}" if original.get("bolum") else "")
    others = mended(repo, row)
    listed = ("\n\nDüzeltilen işin dosyaları; bulgunun gerektirdiği kadar değiştirilebilir:\n\n"
              + "\n".join(f"- `{name}`" for name in others)) if others else ""
    # An earlier engine, stopped before it stored the repair, left the contract without that list.
    body, earlier = (Template(template("project-repair.md")).substitute(
        finding=finding["id"], spec=contract, evidence=evidence, findings=locations["bulgular"], mended=text) for text in (listed, ""))
    spec = goal.spec({
        "objective": f"{finding['id']} bulgusunu gider: {finding['kusur']}",
        "constraints": [
            RISK,
            f"İlgili iş sözleşmesi {contract}. Bulgunun kanıtı: {finding['kanit']}",
            "İlgili spec'in sorumlu olduğu kodu bu bulgu kapsamında düzelt. Yeni ürün tercihi yapma.",
            f"Başarısız ve başarılı çalıştırmaların komutunu ve gözlenen sonucu {evidence} dosyasına yaz.",
        ],
        "acceptance_criteria": {
            "red_green": ("Aynı yeniden üretim testi düzeltmeden önce kusur nedeniyle kırmızı, "
                          "düzeltmeden sonra yeşil. Her iki çalışma bağımsız kanıtla değerlendirildi."),
            "regression": "İlgili sözleşme ve onaylı kontroller geçiyor.",
        },
    })
    for name, value, known in ((row["spec"], body, (body, earlier)), (row["hedef"], spec, (spec,))):
        if not path_in(repo, name).exists():
            if isinstance(value, str):
                write_once(repo, name, value)
            else:
                write_json(repo, name, value)
        elif (read(repo, name) if isinstance(value, str) else read_json(repo, name)) not in known:
            raise ValueError(f"Düzeltme dosyasında yönetilmeyen değişiklik: {name}")


def reconcile(repo, rows, final, found, intake, reviewed, completed, locations):
    merged = {key: dict(value) for key, value in found.items()}
    entries = {key: dict(value) for key, value in rows.items()}
    fresh = False
    if reviewed.keys() & intake.keys():
        raise ValueError("Ajan ve bağımsız inceleme bulgularının kimliği çakışıyor")
    for key, finding in {**intake, **reviewed}.items():
        if key in merged:
            if any(merged[key][field] != finding[field] for field in ("spec", "kusur", "kanit")):
                raise ValueError(f"Mevcut bulgu kimliğinin içeriği değiştirildi: {key}")
            continue
        if finding["spec"] not in completed:
            continue  # A repair builds on a finished job; until then the finding waits in the list its author wrote it to.
        row = repair_row(finding, locations, rows[finding["spec"]])
        if row["id"] in entries:
            raise ValueError(f"Düzeltme hedefi kimliği çakışıyor: {row['id']}")
        repair_files(repo, row, finding, rows[finding["spec"]], locations)
        entries[row["id"]] = row
        merged[key] = {**finding, "durum": "acik", "duzeltme": row["id"],
                       "kaynak": finding.get("kaynak", "proje denetimi")}
        fresh = True
    for finding in merged.values():
        finding["durum"] = "kapali" if finding["duzeltme"] in completed else "acik"
    # The first eligible row is a repair when a previous spec has an open defect.
    ordered = [row for row in entries.values() if row.get("tur") == "duzeltme"]
    ordered.extend(row for key, row in entries.items() if key != final and row.get("tur") != "duzeltme")
    ordered.append(entries[final])
    return ordered, list(merged.values()), fresh
