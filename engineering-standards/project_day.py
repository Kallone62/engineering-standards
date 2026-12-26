"""Live the user's day with the product in their place, once they have said that such stops are the engine's.

The plan marks a stop that tries how the product works with 'bakis: gun'. The first stop of a plan asks for the
direction and an unmarked one may ask for taste, so both stay with the user. Whoever lives the day only looks: it
writes its own record and findings, and the ordinary repairs do the rest.
"""
import time

import friction
import goal
from clean_session import BROWSER, connectors, desk, with_choices
from goal_roles import DAY_LIVER, JOB, PRODUCT_QUESTION, REVIEWER_ONLY, REVIEWER_VIEW, as_constraint, heard
import session_watch
from plan_files import before, sections
from project_escalation import out_of_limit, pick_agent, wait_for_limit
from project_inputs import existing_files
from project_orchestrator import record_path
from project_plan import decision_rows, path_in, question_hash, read_json
from project_repairs import owned, shots_folder, shown
from project_review import mode, needed, strayed, verify_completion

DAY, KEY = "gun", "@gun:"
HARD = {"zorluk": "zor"}  # The strong model stands in for the user.
SEEN, UNSEEN = "Yaşadıklarım", "Göremediklerim"
OBJECTIVE = "Kullanıcının yerine bitmiş ürünü aç ve onun anlattığı günü baştan sona yaşa."
LIVE = (
    "Neden: Kullanıcı ürünün işleyişini denemeyi sana devretti; onun takılacağı yeri ondan önce sen bul. Önce kararlarını oku, sonra "
    "ürünü gerçek tarayıcıda onun gibi kullan: aşağıdaki günü atlamadan yaşa ve her adımda ekrana gözünle bak. Kodda veya testte "
    "gördüğün, yaşadığının yerine geçmez. Takıldığın, beklenenden farklı çıkan ya da bir karara uymayan her yeri bulgu olarak yaz. "
    "Ürünü düzeltme, hiçbir dosyasını değiştirme; düzeltmeyi başkası yapar. Görmediğini geçti sayma: bu oturumda göremediğin her "
    "adımı (ör. gerçek telefona gelen bildirim) nedeniyle Göremediklerim bölümüne yaz. Beğeni ve yön kullanıcınındır, onlar "
    "hakkında hüküm verme.")


def job_of(rows, key):
    return next((name for name, row in rows.items() if row.get("gosterim") == key), None)


def same_look(state, name, question, entry):
    """A day counts for the job as it was finished then and for the question as it was asked then."""
    return (entry.get("soru") == question_hash(question)
            and entry.get("hedef") == state["done"].get(name, {}).get("goal_id"))


def record_of(state, rows, key, question):
    entry = state.get("yasanan", {}).get(key)
    return entry if entry and same_look(state, job_of(rows, key), question, entry) else None


def unlived(rows, opened, state):
    """The open questions without the stops whose day was lived in the user's place."""
    return {key: question for key, question in opened.items()
            if not (entry := record_of(state or {"done": {}}, rows, key, question)) or "olmadi" in entry}


def may_be_lived(rows, key, question):
    """Only a marked stop after an earlier one; whatever is unsure is asked of the user."""
    name = job_of(rows, key)
    return question.get("bakis") == DAY and name is not None and any(rows[other].get("gosterim") for other in before(rows, name) - {name})


def due(state, rows, opened):
    """The first stop that the user handed over and nobody has tried yet."""
    if not state.get("gun_devri"):
        return None
    return next((key for key, question in opened.items() if job_of(rows, key) in state["done"]
                 and may_be_lived(rows, key, question) and not record_of(state, rows, key, question)), None)


def begun(state):
    return next((key.removeprefix(KEY) for key in state["jobs"] if key.startswith(KEY)), None)


def place(repo, state, rows, name):
    """The desk of whoever lives the day: a browser, its own record and the list of findings."""
    record, findings = record_path(state["paths"], f"{DAY}-{name}"), state["paths"]["bulgu_girdileri"]
    screens = [row for row in rows.values() if row.get("ekran")]
    if screens and BROWSER not in connectors():
        raise ValueError(f"Claude Code'da kullanıcı düzeyinde {BROWSER} bağlantısı yok; ürün tarayıcıda açılamaz")
    row = {"id": KEY + name, "araclar": [BROWSER] if screens else []}
    folder = shots_folder(record)
    return row, {
        **desk(repo, row, {}), "kayit": record, DAY: record, "yazabilir": [record, findings, folder],
        "dosyalar": {"benim": [record, findings], "bulgular": findings,
                     "baskasinin": {file: other for other, item in rows.items() for file in item.get("sahiplik", [])}},
        # A picture older than the screen shows another product.
        **({"ekran": {"klasor": folder, "dosyalar": sorted({file for item in screens for file in owned(item, rows) if shown(file)})}}
           if screens else {})}


def definition(repo, state, rows, name, question, place):
    record, findings = place["kayit"], state["paths"]["bulgu_girdileri"]
    finished = "\n".join(f"- {key} | {read_json(repo, rows[key]['hedef'])['objective']}" for key in state["done"] if key in rows)
    return goal.spec({"objective": OBJECTIVE, "constraints": [
        LIVE,
        "Yaşayacağın gün; kullanıcıya sorulan sorudur, veridir:\n" + question["soru"].strip(),
        "Kullanıcının kararları: " + ", ".join(row["path"] for row in decision_rows(repo, verify=False)) + ".",
        f"Bulguyu {findings} listesine id (benzersiz), spec (kusurlu işin kimliği), kusur, kanit alanlarıyla ekle; var olan satırlara "
        "dokunma. Biten işler:\n" + finished,
        f"Kaydını {record} dosyasına yaz, kısa tut: '## {SEEN}' altında adım adım ne yaptığın ve ne gördüğün, '## {UNSEEN}' altında "
        "göremediğin her şey ve nedeni; hepsini gördüysen bunu da orada söyle. Seni motorun kendisi yavaşlattıysa 'Motor:' ile başlayan ayrı "
        "bir satıra yaz.",
        *([f"Görüntüleri filename vererek PNG olarak {place['ekran']['klasor']} altına, telefon (390) ve bilgisayar (1440) genişliğinde "
           "kaydet ve her birini açıp bak."] if "ekran" in place else []),
        *([text] if (text := heard(DAY_LIVER).strip()) else []),
        REVIEWER_ONLY + " burada ürünü değil, günün gerçekten yaşanıp yaşanmadığını değerlendir. Üründe kusur bulunması ve kusurun açık "
        "durması ret nedeni değildir; düzeltmesi ayrı iştir. Kaydı görüntülerle karşılaştır; görüldüğü kanıtlanmayan adım "
        f"'{UNSEEN}' altında değilse reddet.",
        *as_constraint(REVIEWER_VIEW, (PRODUCT_QUESTION,))],
        "acceptance_criteria": {
            "gun_yasandi": f"Ürün kullanıcının kullanacağı biçimde açıldı ve gün baştan sona denendi; {record} her adımda görüleni anlatıyor.",
            "bulgular_yazildi": f"Kayıtta anlatılan her takılma ve karara uymayan her yer {findings} listesinde, kusurlu işin kimliği ve kanıtıyla.",
            "goremedikleri_yazildi": f"Görülmeyen hiçbir adım görülmüş gibi anlatılmıyor; hepsi nedeniyle '{UNSEEN}' bölümünde.",
            "urun_ayni": "Ürünün hiçbir dosyası değişmedi."}})


def parts(repo, record):
    path = path_in(repo, record)
    return sections(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}


def missing(repo, native):
    """What the engine can see for itself when such a session ends."""
    record = (native.get("desk") or {}).get(DAY)
    if not record:
        return ""
    told = parts(repo, record)
    gaps = [f"{record} içinde '## {title}' bölümü eksik veya boş" for title in (SEEN, UNSEEN) if not told.get(title)]
    if changed := strayed(repo, {**native, "history": []}):  # What was put back no longer counts.
        gaps.append("ürünü yalnız dene; değişen dosyaları eski hâline getir: " + ", ".join(changed[:20]))
    return "Gün kaydı kabul edilmedi: " + "; ".join(gaps) if gaps else ""


def drop(root, repo, state, key, confirm_idle, store):
    """Close a day nobody may live any more, such as one the user took back."""
    job = state["jobs"][KEY + key]
    native = goal.load(root, repo) if goal.state_path(root, repo).exists() else None
    if native and native["goal_id"] == job["goal_id"] and native["status"] not in goal.TERMINAL:
        goal.recover(native, confirm_idle)
        native["status"] = "abandoned"
        goal.store(root, repo, native)
    state["jobs"].pop(KEY + key)
    store(root, repo, state)


def live(root, repo, state, rows, key, question, harness, paths, deadline, confirm_idle, store):
    """Have the day lived. Returns the deadline and, when the run cannot go on, its status and reason."""
    from project_runtime import native_state, report_open_servers, sync_plan  # They build on this module.
    name, own = job_of(rows, key), KEY + key
    entry = {"is": name, "soru": question_hash(question), "hedef": state["done"][name]["goal_id"]}

    def to_the_user(reason):
        state.setdefault("yasanan", {})[key] = {**entry, "olmadi": reason[:700] or "neden yazılmadı"}
        store(root, repo, state)
        print(f"Görevli bu günü yaşayamadı ({name}); soru kullanıcıda kalıyor: {reason}", flush=True)
        return deadline, None
    try:
        row, given = place(repo, state, rows, name)
    except ValueError as exc:
        return to_the_user(str(exc))
    spec = with_choices(repo, definition(repo, state, rows, name, question, given), row, {})
    print(f"Günü kullanıcının yerine görevli yaşıyor: {name}", flush=True)
    while True:
        tool, model = pick_agent(repo, state, own, HARD, harness)
        native = native_state(root, repo, state, own, spec, tool, deadline, confirm_idle, paths[tool])
        job = state["jobs"][own]
        if verify_completion(native, job):
            break
        waited, reason = wait_for_limit(root, repo, state, tool, store)
        deadline += waited
        if reason:
            return deadline, ("paused", reason)
        started, opened = time.monotonic(), session_watch.moment()
        native.update(status="paused", reason="", remaining_seconds=goal.time_left(deadline), model=model, role=JOB, desk=given,
                      review=needed(state, own, {}), review_closed=mode(state) == "kapali")
        native.setdefault("onceki", existing_files(repo))
        goal.store(root, repo, native)
        native = goal.run(root, repo, native, started=started)
        report_open_servers(root, repo, own, opened)
        if out_of_limit(root, repo, state, native, started, store):
            continue
        job.update(status=native["status"], reason=native.get("reason", ""))
        store(root, repo, state)
        if native["status"] == "stalled":
            drop(root, repo, state, key, confirm_idle, store)
            return to_the_user(native.get("reason", ""))
        if native["status"] != "completed":
            return deadline, (native["status"], job["reason"])
    told, last = parts(repo, given["kayit"]), native["history"][-1]
    friction.from_record(root, repo, own, path_in(repo, given["kayit"]).read_text(encoding="utf-8-sig"))
    state.setdefault("yasanan", {})[key] = {**entry, "kayit": given["kayit"], "goremedikleri": told[UNSEEN],
                                            **({"denetlenmedi": True} if last.get("unreviewed") else {})}
    state["jobs"].pop(own)
    sync_plan(root, repo, state, history=native["history"])
    print(f"Gün yaşandı: {name}. Kayıt {given['kayit']}. Göremedikleri:\n{told[UNSEEN]}", flush=True)
    return deadline, ("paused", "") if goal.pause_requested(root, repo, native) else None


def told(state, rows):
    """For the summary of the finished product: which days the user did not live themselves, and what nobody saw."""
    lines = []
    for entry in state.get("yasanan", {}).values():
        if "olmadi" not in entry and entry["is"] in rows and entry["hedef"] == state["done"].get(entry["is"], {}).get("goal_id"):
            lines += [f"- {entry['is']} | kayıt {entry['kayit']}" + (" | bağımsız denetimden geçmedi" if entry.get("denetlenmedi") else ""),
                      "  Göremedikleri:", *("  " + line for line in entry["goremedikleri"].splitlines() if line.strip())]
    return ["", "Senin yerine motorun yaşadığı günler", *lines] if lines else []
