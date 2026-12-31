"""Live the user's day with the product in their place, once they have said that such stops are the engine's.

The plan marks a stop that tries how the product works with 'bakis: gun'. The first new stop of every planning turn asks
for the direction and an unmarked one may ask for taste, so both stay with the user. Whoever lives the day only looks: it
writes its own record and findings, and the ordinary repairs do the rest.
"""
from functools import partial
import hashlib
import os
import stat
import time

import friction
import goal
import session_watch
from clean_session import BROWSER, connectors, desk, with_choices
from goal_roles import DAY_LIVER, JOB, PRODUCT_QUESTION, REVIEWER_ONLY, REVIEWER_VIEW, as_constraint, heard
from plan_files import before, sections
from project_escalation import out_of_limit, pick_agent, red_checks, wait_for_limit
from project_inputs import existing_files
from project_modules import belongs
from project_orchestrator import record_path
from project_plan import decision_rows, path_in, question_hash, questions, queue_rows, read_json, record_paths, showings
from project_repairs import owned, shape_terms, shots_folder, shown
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
    "hakkında hüküm verme. Günü ürünün gerçek verisiyle değil, proje dışındaki geçici bir kopyasıyla yaşa; ürün veri yerini "
    "değiştirmeye izin vermiyorsa gerçek veriyi değiştirecek adımı atma, nedeniyle Göremediklerim bölümüne yaz.")
# Git does not follow these, but the product may live on them; what tools make for themselves is not compared.
TOOLS_OWN = {"node_modules", ".venv", "venv", "__pycache__", ".cache", ".next", ".turbo", ".pytest_cache", "coverage", "test-results",
             "playwright-report", ".playwright-mcp", "target", "vendor"}
MANY, TOTAL = 5000, 500_000_000  # Files of one folder; bytes of all together.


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


def looks(rows, asked, state):
    """The stops of an accepted plan, each with whether its direction is the user's, whatever the plan calls it.

    The first stop shows the user what a planning turn is after. In a turn of the engine's own only stops that are new or ask
    something else count; after the user's own words every stop still to come does, though it asks the same as before."""
    known, setup = state.get("bakislar", {}), state.get("setup") or {}
    fresh = {name for name, question in asked.items() if known.get(question["id"], {}).get("soru") != question_hash(question)}
    own = setup.get("owner_call", {}).get("action") in ("stuck_job", "orchestrator") and not setup.get("kullanici_sozu")
    ahead = fresh if own else fresh | {name for name in asked if name not in state["done"]}
    result = {}
    for name, question in asked.items():
        first = name in ahead and not (before(rows, name) - {name}) & ahead
        result[question["id"]] = {"soru": question_hash(question), "yon": first or name not in fresh and known[question["id"]]["yon"]}
    return result


def may_be_lived(state, key, question):
    """Only a marked stop that a planning turn accepted and that is not its first; whatever is unsure is asked of the user."""
    look = state.get("bakislar", {}).get(key)
    return bool(look) and question.get("bakis") == DAY and look["soru"] == question_hash(question) and not look["yon"]


def hand_over(repo, state):
    """Give an older plan the record of its looks, where it is certain, and say why no stop can be lived when none can.

    An engine before that record wrote down each planning turn; when there was one, every look came with it."""
    if not state["plan"]:
        return ""
    rows, _ = queue_rows(repo)
    turns = {event["owner_call"]["action"] for event in state["approvals"] if event["kind"] == "product"}
    if "bakislar" not in state and not state["setup"] and turns == {"init"}:
        state["bakislar"] = looks(rows, showings(repo, rows, record_paths(repo)), {"done": {}})
    if any(may_be_lived(state, key, question) for key, question in questions(repo, rows).items()):
        return ""
    return "Şu an devredilebilecek durak yok: " + (
        "bu plan eski sürümde kabul edilmiş ve hangi bakışının yön sorusu olduğu bilinmiyor; devir sonraki planlama turundan sonra işler."
        if "bakislar" not in state else
        "yalnız iş dosyasının başında `bakis: gun` yazan ve bir planlama turunun ilk yeni bakışı olmayan durak devredilir.")


def due(state, rows, opened):
    """The first stop that the user handed over and nobody has tried yet."""
    if not state.get("gun_devri"):
        return None
    return next((key for key, question in opened.items() if job_of(rows, key) in state["done"]
                 and may_be_lived(state, key, question) and not record_of(state, rows, key, question)), None)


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
        *shape_terms(repo, "Günü, ürünün ne olduğunu bilerek yaşayasın diye verilir"),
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


def ignored_files(repo):
    """The product's files that Git passes over, with their content, and what could not be compared: a folder ends with '/'."""
    if not (repo / ".git").exists():
        return {}, []
    from project_versions import listed  # It builds on this module.
    files, sizes, skipped, left = {}, {}, [], TOTAL

    def named(path):
        return os.path.relpath(path, repo).replace(os.sep, "/")
    for entry in sorted(listed(repo, "--others", "--ignored", "--exclude-standard", "--directory")):
        if TOOLS_OWN & set(entry.split("/")):
            continue
        top, found, unread = repo / entry, [], []
        if entry.endswith("/"):
            for folder, inner, names in os.walk(top, onerror=lambda exc: unread.append(named(exc.filename) + "/")):
                linked = [name for name in inner if os.path.islink(os.path.join(folder, name))]
                inner[:] = sorted(name for name in inner if name not in TOOLS_OWN | {".git", *linked})
                found += [os.path.join(folder, name) for name in sorted([*names, *linked]) if not name.endswith((".log", ".tsbuildinfo"))]
                if len(found) > MANY:
                    break
        elif not entry.endswith((".log", ".tsbuildinfo")):
            found = [top]
        if entry.endswith("/") and len(found) > MANY:
            skipped.append(entry)
            continue
        for path in found:
            try:
                about = os.lstat(path)
                if stat.S_ISREG(about.st_mode):  # A link, a pipe or a device is never opened.
                    sizes[path] = about.st_size
                    continue
            except OSError:
                pass  # It has gone since it was listed.
            unread.append(named(path))
        skipped += unread
    for path, size in sorted(sizes.items(), key=lambda item: item[1]):  # What is too much is the largest of all folders.
        if size > left:
            skipped.append(named(path))
            continue
        left -= size
        try:
            with open(path, "rb") as handle:
                files[named(path)] = [size, hashlib.file_digest(handle, "sha256").hexdigest()]
        except OSError:  # Another program holds it.
            skipped.append(named(path))
    return files, skipped


def changes(repo, native):
    """The product's files that are not as they were when the day began, and what could not be compared."""
    changed = strayed(repo, {**native, "history": []})  # What was put back no longer counts.
    earlier, skipped = native.get("yoksayilan"), [*native.get("bakilmayan", [])]
    if earlier is not None:  # New ones are not counted: a running product leaves such files.
        now, unread = ignored_files(repo)
        own = {name.casefold() for name in native["desk"]["yazabilir"]}
        unseen = lambda name: any(name == item or item.endswith("/") and name.startswith(item) for item in unread)
        changed += [name for name, sign in earlier.items() if now.get(name) != sign and not unseen(name)
                    and not belongs(name, own) and not name.startswith(".engineering")]
        skipped += unread
    return changed, sorted({*skipped})


def missing(repo, native):
    """What the engine can see for itself when such a session ends."""
    record = (native.get("desk") or {}).get(DAY)
    if not record:
        return ""
    told = parts(repo, record)
    gaps = [f"{record} içinde '## {title}' bölümü eksik veya boş" for title in (SEEN, UNSEEN) if not told.get(title)]
    if changed := changes(repo, native)[0]:
        gaps.append("ürünü yalnız dene; şu dosyalar gün başladığından beri değişti: " + few(changed)
                    + ". Sen değiştirdiysen eski hâline getir; sen değiştirmediysen dokunma ve kaydına yaz")
    return "Gün kaydı kabul edilmedi: " + "; ".join(gaps) if gaps else ""


def few(names):
    return ", ".join(names[:20]) + (f" ve {len(names) - 20} tane daha" if len(names) > 20 else "")


def beyond_help(repo, native):
    """Stop before another session when the last two were refused for the same files or the same words, or the last few for any
    file or one red check: whoever lives the day cannot mend that, and a difference each time would look like progress for ever."""
    turns = len(native["history"])
    before_now = native.get("gun_reddi") or {"tur": 0, "dosyalar": [], "neden": ""}
    if turns <= before_now["tur"]:
        return False
    refused = {"tur": turns, "neden": missing(repo, native), "dosyalar": changes(repo, native)[0]}
    refused["degisen"] = before_now.get("degisen", 0) + 1 if refused["dosyalar"] else 0
    native["gun_reddi"] = refused
    if same := [name for name in refused["dosyalar"] if name in before_now["dosyalar"]]:
        native["birakildi"] = "ürünün şu dosyaları gün sürerken değişti ve eski hâline dönmedi: " + few(same)
    elif refused["neden"] and refused["neden"] == before_now["neden"]:
        native["birakildi"] = refused["neden"]
    elif refused["degisen"] >= goal.STALL_LIMIT:
        native["birakildi"] = f"art arda {refused['degisen']} oturumda ürünün dosyaları değişmiş bulundu; sonuncusu: {few(refused['dosyalar'])}"
    elif said := red_checks(native["history"], goal.STALL_LIMIT):
        native["birakildi"] = f"ürünün kontrolü art arda {goal.STALL_LIMIT} oturumda geçmedi ve görevli ürünü düzeltemez: {', '.join(said)}"
    return "birakildi" in native


def drop(root, repo, state, key, confirm_idle, store):
    """Close a day nobody may live any more, such as one the user took back."""
    job = state["jobs"][KEY + key]
    native = goal.load(root, repo) if goal.state_path(root, repo).exists() else None
    if native and native["goal_id"] == job["goal_id"] and native["status"] not in goal.TERMINAL:
        goal.recover(native, confirm_idle)
        native["status"] = "abandoned"
        goal.store(root, repo, native)
    if native and native["goal_id"] == job["goal_id"] and native["status"] != "completed":
        from project_versions import leave_work  # It builds on this module.
        leave_work(repo, state, KEY + key, native)  # It should have changed nothing of the product, but nobody has checked that.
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
        if "onceki" not in native:
            files, skipped = ignored_files(repo)
            native.update(onceki=existing_files(repo), yoksayilan=files, bakilmayan=skipped)
        goal.store(root, repo, native)
        native = goal.run(root, repo, native, started=started, stop=partial(beyond_help, repo))
        report_open_servers(root, repo, own, opened)
        if out_of_limit(root, repo, state, native, started, store):
            continue
        job.update(status=native["status"], reason=native.get("reason", ""))
        store(root, repo, state)
        if native["status"] == "stalled" or native["status"] == "paused" and "birakildi" in native:
            drop(root, repo, state, key, confirm_idle, store)
            return to_the_user(native.get("birakildi") or "; ".join((native["history"] or [{}])[-1].get("failures", [])) or native.get("reason", ""))
        if native["status"] != "completed":
            return deadline, (native["status"], job["reason"])
    told, last, skipped = parts(repo, given["kayit"]), native["history"][-1], changes(repo, native)[1]
    friction.from_record(root, repo, own, path_in(repo, given["kayit"]).read_text(encoding="utf-8-sig"))
    state.setdefault("yasanan", {})[key] = {**entry, "kayit": given["kayit"], "goremedikleri": told[UNSEEN],
                                            **({"bakilmayan": skipped} if skipped else {}),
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
                      "  Göremedikleri:", *("  " + line for line in entry["goremedikleri"].splitlines() if line.strip()),
                      *(["  Motor şunların değişip değişmediğine bakamadı (toplamı çok büyük ya da okunamıyor): " + few(entry["bakilmayan"])]
                        if entry.get("bakilmayan") else [])]
    return ["", "Senin yerine motorun yaşadığı günler", *lines] if lines else []
