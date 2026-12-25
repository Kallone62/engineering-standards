"""Finishing loops: prepare a product the owner already likes for real use, one subject at a time.

Separate audits look at the whole product, each with one question. One worker corrects what they find, the audits look
again, and the loop ends by itself when they find nothing. A finding whose correction would change what the owner sees or
does goes to the owner. The loop lives in the project's own state, so the same command goes on where it stopped.
"""
import secrets

import goal
from owner_words import plain
from plan_files import QUESTIONS, compile_plan
from project_escalation import native_paths, pick_agent
from project_inputs import write_json, write_once
from project_loop_audit import FIXED, HARD, STILL, Halt, all_questions, audit, profile
from project_loop_git import MARK, UNDONE, branch, changed_since, commit, commits, dirty, git, head, holds, signed, submodules, take_back
from project_loop_guard import AGAIN, LOCKED, listed, lost, own_data, require_fit, require_history, require_readable, require_settings, stop
from project_loop_outside import SETTINGS, damage, equal, ignored, outside, unread
from project_loop_work import failing, protected, screens, tools, work
from project_orchestrator import record_path
from project_plan import check, decision_rows, path_in, read_json, registry
from project_policy import CHECKS, refresh_reviewer
from project_runtime import approved_product_checks, load, ready_summary, store
from review_session import KINDS

OPEN, ASKED, UNFIXED = "acik", "soruldu", "duzeltilemedi"
YES, NO = "Yapılsın", "Kalsın"
WARNING = ("Döngü sürerken bu klasöre yazma: motor o sırada kaydettiğini işçininkinden ayıramaz ve düzeltme tutmazsa klasörden "
           "kaldırır; hâli commit geçmişinde kalır.")
OWN = "@dongu"  # Commits of the loop itself; those of a correction carry the key of that correction.


def refuse_open(state):
    """Nothing else may change the product while a loop is open."""
    if loop := state.get("dongu"):
        raise ValueError(f"{loop['profil']} hazırlama döngüsü açık. Önce onu bitir: project.py loop {loop['profil']} --minutes <N>, "
                         "ya da olduğu yerde kapat: project.py loop --close")


def require_ready(root, repo, state):
    try:
        if state["last"]["status"] != "ready" or state["setup"] or state["jobs"]:
            raise ValueError("açık tur ya da bitmemiş iş var")
        ready_summary(repo, state)
        active = goal.state_path(root, repo)
        if active.exists() and goal.load(root, repo)["status"] not in goal.TERMINAL:
            raise ValueError("başka bir Goal Engine hedefi açık")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"Hazırlama döngüsü yalnız bitmiş üründe başlar: {exc}. Önce project.py run ile ürünü bitir.") from exc


class Loop:
    def __init__(self, root, repo, state, deadline, confirm_idle):
        self.root, self.repo, self.state, self.deadline, self.confirm_idle = root, repo, state, deadline, confirm_idle
        self.harness, self.key, self.store = state["harness"], OWN, store
        self.paths, self.failed = {}, ""

    @property
    def loop(self):
        return self.state["dongu"]

    def save(self):
        store(self.root, self.repo, self.state)

    def open(self, name):
        require_ready(self.root, self.repo, self.state)
        if changed := dirty(self.repo):
            raise ValueError("Döngü başlamadan ürünün bugünkü hâli commit edilmiş olmalı. Commit edilmemiş: " + ", ".join(sorted(changed)[:20]))
        head(self.repo)
        if inner := submodules(self.repo):
            raise ValueError("Projede git submodule var; döngü onların içindeki değişikliği geri alamadığı için başlamaz: " + ", ".join(inner))
        if (tool := pick_agent(self.repo, self.state, OWN, HARD, self.harness)[0]) not in KINDS:
            raise ValueError(f"Hazırlama döngüsünün denetçisi {' veya '.join(KINDS)} ile çalışır; proje {tool} ile yürüyor.")
        self.renew_reviewer()
        approved_product_checks(self.root, self.repo)
        tools(screens(self.repo))  # A screen nobody can open is found out now, not after the first correction.
        before = outside(self.repo)
        broken, after = failing(self.root, self.repo), outside(self.repo)
        # The checks run again after every correction; what they write by themselves is no damage of the worker's.
        output = [name for name in sorted({**before, **after}) if not name.startswith(SETTINGS) and not equal(before.get(name), after.get(name))]
        if broken:
            raise ValueError("Ürün döngü başlamadan da kontrollerden geçmiyor: " + "; ".join(broken))
        if output:
            print("DİKKAT: kontroller git'in tutmadığı şu dosyalara yazıyor; bu dosyalardaki kayıp fark edilmez: " + ", ".join(output), flush=True)
        self.state["dongu"] = {
            "profil": name, "no": len(self.state.get("donguler", [])) + 1, "baslangic": head(self.repo), "tur": 1, "asama": "denetim",
            "sorular": None, "cevaplar": {}, "bulgular": {}, "gruplar": [], "sayac": 0, "tutulan": False, "is": None,
            "birakilan": None, "yabanci": [], "dal": branch(self.repo), "geri_alinan": {}, "geri_gelmeyen": {},
            "kontrol_ciktisi": output, "kilitli": unread(after), "attigi": {}, "imza": ""}
        self.save()

    def check_tree(self):
        """What changed since the loop stopped is not the worker's, and must not be taken for it."""
        self.require_branch()
        self.find_cut_commit()
        now, left = dirty(self.repo), self.loop["birakilan"]
        require_readable(now)
        if not self.loop["is"]:
            left = {}
        elif left is None:  # The engine itself was cut off, so it cannot tell.
            if now and not self.confirm_idle:
                raise ValueError("Döngü yarıda kesildi. Şu dosyalardaki değişiklik işçinin sayılacak ve düzeltme tutmazsa geri "
                                 f"alınacak: {listed(sorted(now))}. Seninki varsa önce onu commit et; sonra önceki süreçlerin "
                                 "durduğunu doğrulayıp --confirm-idle ile sürdür ya da project.py loop --close ile kapat.")
            return
        if strange := sorted(name for name in now if left.get(name) != LOCKED and now[name] != left.get(name, "")):
            raise stop(f"Döngü durduktan sonra döngü dışında değişen dosya var: {listed(strange)}. Commit et ya da eski hâline getir.")

    def renew_reviewer(self):
        """An updated tool changes the approved reviewer; that is no part of any correction."""
        refresh_reviewer(self.root, self.repo, self.state, {"action": "loop", "harness": self.harness, "id": secrets.token_hex(16)},
                         store, self.confirm_idle)
        if CHECKS in dirty(self.repo):
            self.commit(OWN, "Bağımsız inceleyici yenilendi", [CHECKS])
            if job := (self.state.get("dongu") or {}).get("is"):  # The engine changed it, not the worker.
                job["korunan"][CHECKS] = protected(self.repo)[CHECKS]

    def require_branch(self):
        begun, now = self.loop["dal"], branch(self.repo)
        if now != begun:
            raise stop(f"Döngü {begun or 'dalsız bir commit'} üzerinde başladı, proje şimdi {now or 'dalsız bir commit'} üzerinde. "
                       "Döngünün dalına dön.")

    def pause_outside(self):
        """Remember what the worker damaged so far; what the owner changes until the loop goes on is theirs."""
        job = self.loop["is"]
        if job and job["disarida"] is not None:
            job.update(kayip={**job["kayip"], **self.fresh_damage(job, self.see())}, disarida=None)
            self.note_commits(job)

    def see(self):
        """What Git does not keep, as it is now; a file another program holds is remembered by name."""
        now = outside(self.repo)
        self.loop["kilitli"] = [*dict.fromkeys([*self.loop["kilitli"], *unread(now)])]
        return now

    def fresh_damage(self, job, now):
        return damage(self.repo, job["disarida"], now, self.loop["kontrol_ciktisi"])

    def note_commits(self, job):
        """A commit made while the worker worked is not the engine's, and nobody else should have made it."""
        if head(self.repo) != job["uc"]:
            job["isci_commit"] = [*dict.fromkeys([*job["isci_commit"], *commits(self.repo, job["uc"], self.loop["attigi"], "")[1]])]

    def note(self, **fields):
        """Write these fields into the durable record at once, without anything half-made that is only in memory."""
        if self.state.get("dongu"):
            durable = load(self.root, self.repo)
            for state in (durable, self.state):
                state["dongu"].update(fields)
            store(self.root, self.repo, durable)

    def commit(self, key, message, names, undoes=""):
        """Make a commit and note that it is the engine's. The one-time sign tells it after a cut between the two."""
        token = secrets.token_hex(16)
        self.note(imza=token)
        message += "\n\n" + (f"{UNDONE}{undoes}\n" if undoes else "") + f"{MARK}{key} {token}"
        if undoes:
            git(self.repo, "commit", "--quiet", "--allow-empty", "-m", message)
        sha = head(self.repo) if undoes else commit(self.repo, message, names)
        if self.state.get("dongu"):
            self.note(imza="", attigi={**self.loop["attigi"], **({sha: [key, undoes]} if sha else {})})

    def find_cut_commit(self):
        if self.loop["imza"]:
            found = signed(self.repo, self.loop["baslangic"], self.loop["imza"])
            self.note(imza="", attigi={**self.loop["attigi"], **({found[0]: found[1]} if found else {})})

    def require_clean(self):
        self.require_branch()
        if changed := dirty(self.repo):
            require_readable(changed)
            raise stop(f"Döngü sürerken döngü dışında değişen dosya var: {listed(sorted(changed))}. Commit et ya da eski hâline getir.")

    def go(self, chosen):
        """Audit, correct, audit again; returns how it ended."""
        loop = self.loop
        while True:
            if loop["asama"] == "denetim":
                self.look_at_all(chosen)
                rows = self.settle()
                if not rows:
                    return "temiz"
                if any(row["gorulme"] >= goal.STALL_LIMIT for row in rows):
                    return "takildi"
                loop.update(asama="duzeltme", gruplar=[[row["id"] for row in rows]], cevaplar={}, tutulan=False)
                self.save()
            while loop["gruplar"]:
                self.correct()
            if not loop["tutulan"]:
                return "kalan"  # Nothing changed, so the audits would see the same product again.
            loop.update(asama="denetim", tur=loop["tur"] + 1)
            self.save()

    def look_at_all(self, chosen):
        loop, found = self.loop, self.loop["bulgular"].values()
        if loop["sorular"] is None:
            print("Bu ürüne özel sorular çıkarılıyor.", flush=True)
            loop["sorular"] = all_questions(self, chosen)
            self.save()
        known = [{"kusur": row["kusur"], "durum": row["durum"]} for row in self.asked_before()]
        known += [{"kusur": row["kusur"], "durum": row["durum"]} for row in found if row["durum"] in (ASKED, UNFIXED)]
        papers = [*(row["path"] for row in decision_rows(self.repo)), self.state["paths"]["sorular"]]
        for number, question in enumerate(loop["sorular"], 1):
            if question not in loop["cevaplar"]:
                print(f"Tur {loop['tur']}, denetim {number}/{len(loop['sorular'])}: {question}", flush=True)
                fixed = [{key: row[key] for key in ("id", "kusur", "yer", "kayit")} for row in found
                         if row["soru"] == question and row["durum"] == FIXED]
                loop["cevaplar"][question] = audit(self, question, fixed, known, papers)
                self.save()

    def asked_before(self):
        """What earlier loops asked the owner, who has not said yes."""
        said = {entry["id"]: entry.get("yanit") for entry in read_json(self.repo, self.state["paths"]["sorular"])}
        return [row for past in self.state.get("donguler", []) for row in past["bulgular"].values()
                if row["durum"] == ASKED and said.get(row["id"]) != YES]

    def settle(self):
        """Take the answers of a round; what would change the product goes to the owner, the rest is returned."""
        if asked := self.take_answers():
            self.ask_owner(asked)
        return [row for row in self.loop["bulgular"].values() if row["durum"] == OPEN]

    def take_answers(self):
        """Put the answers there are into the list of findings; returns those the owner has to be asked."""
        loop, asked = self.loop, []
        waiting = {plain(row["kusur"]) for row in self.asked_before()}

        def found(row, said):
            if row["durum"] != FIXED and not (row["durum"] == OPEN and said["degisen"]):
                return  # Known already. But one auditor who says that it changes the product outweighs the others.
            row.update(durum=ASKED if said["degisen"] else OPEN, degisen=said["degisen"], kanit=said["kanit"])
            if row["tur"] != loop["tur"]:
                row.update(tur=loop["tur"], gorulme=row["gorulme"] + 1)
            if said["degisen"]:
                asked.append(row)

        for question, answer in loop["cevaplar"].items():
            for said in answer["onceki"]:
                if said["durum"] == STILL:
                    found(loop["bulgular"][said["id"]], said)
            for said in answer["bulgular"]:
                if plain(said["kusur"]) in waiting:
                    continue  # The owner has that question already, or said no to it.
                row = next((row for row in loop["bulgular"].values() if plain(row["kusur"]) == plain(said["kusur"])), None)
                if row is None:
                    name = f"{loop['profil']}-{loop['no']}-{len(loop['bulgular']) + 1}"
                    row = loop["bulgular"][name] = {"id": name, "soru": question, "kusur": said["kusur"], "yer": said["yer"],
                                                    "neden": "", "kayit": "", "tur": loop["tur"], "gorulme": 1, "durum": FIXED}
                found(row, said)
        return asked

    def ask_owner(self, rows):
        """Put the questions where the project keeps the owner's questions; they hold up no job."""
        self.require_clean()
        record, place = registry(self.repo), self.state["paths"]["sorular"]
        filed = record.get("plan_ozeti") is not None  # A plan written as files keeps its questions as files too.
        entries = read_json(self.repo, place)
        for row in rows:
            text = (f"{row['kusur']} Düzeltmek ürünü ya da git'in tutmadığı bir dosyanı değiştirir, bu yüzden hazırlama döngüsü dokunmadı. Yapılsın dersen isteğini "
                    "project.py revise --feedback-text ile yaz.")
            options = {YES: row["degisen"], NO: "Ürün bugünkü gibi kalır, kusur sürer."}
            if filed and not path_in(self.repo, f"{QUESTIONS}/{row['id']}.md").exists():
                write_once(self.repo, f"{QUESTIONS}/{row['id']}.md", "---\nengelleyici: hayir\n---\n" + text.lstrip("-* ") + "\n\n"
                           + "".join(f"- {name}: {result}\n" for name, result in options.items()))
            elif not filed and row["id"] not in [entry["id"] for entry in entries]:
                entries.append({"id": row["id"], "hedefler": [], "engelleyici": False, "soru": text, "secenekler": options, "yanit": None})
        if filed:
            compile_plan(self.repo, self.state)
        else:
            write_json(self.repo, place, entries)
        check(self.repo, state=self.state)
        self.commit(OWN, "Hazırlama döngüsünün kullanıcıya soruları: " + ", ".join(row["id"] for row in rows), dirty(self.repo))

    def correct(self):
        """One group of findings through the worker. What breaks the product is taken back, then tried one by one."""
        loop = self.loop
        if not loop["is"]:
            self.require_clean()
            loop["sayac"] += 1
            loop.update(birakilan=None, **{"is": {
                "anahtar": f"{OWN}-{loop['profil']}-{loop['no']}-{loop['sayac']}", "bulgular": loop["gruplar"][0], "bas": head(self.repo),
                "korunan": protected(self.repo), "disarida": None, "kayip": {},
                "yoksayilan": ignored(self.repo), "uc": head(self.repo), "isci_commit": []}})
            job = loop["is"]
            job["disarida"] = job["ilk"] = self.see()
            self.save()
        job = loop["is"]
        key, rows = job["anahtar"], [loop["bulgular"][name] for name in job["bulgular"]]
        names = ", ".join(job["bulgular"])
        print("Düzeltiliyor:", names, flush=True)
        require_history(self.repo, job, loop["attigi"])
        job["uc"] = head(self.repo)
        self.save()
        native, reason = work(self, key, rows, [*self.asked_before(), *(row for row in loop["bulgular"].values() if row["durum"] == ASKED)])
        self.require_branch()
        seen = self.see()
        require_settings(self.repo, job, seen)
        self.note_commits(job)
        require_history(self.repo, job, loop["attigi"])
        changed = dirty(self.repo)
        gone = lost(self.repo, job, seen, self.fresh_damage(job, seen))
        require_fit(self.repo, job, seen, gone, changed)
        told = listed(f"{name} ({how})" for name, how in gone.items())
        now = protected(self.repo)
        if touched := [name for name in {**job["korunan"], **now} if job["korunan"].get(name) != now.get(name)]:
            reason = "Düzeltme projenin kendi kayıtlarını değiştirdi: " + ", ".join(touched)
        if gone:
            reason = "Git'in tutmadığı dosyalar değişti, git geri getiremez: " + told + (f"; {reason}" if reason else "")
        if reason:
            self.commit(key, f"Hazırlama döngüsü denemesi, geri alınacak: {names}", changed)
            own, others = commits(self.repo, job["bas"], loop["attigi"], key)
            for name, sha in take_back(self.repo, own, lambda sha: self.commit(key, f"Geri al: {sha[:12]} ürünü bozuyordu", (), sha)).items():
                loop["geri_alinan"].setdefault(name, sha)
            if rest := [name for name in changed_since(self.repo, job["bas"]) if name != CHECKS] if not others else []:
                raise stop(f"{names} geri alındı ama şu dosyalar eski hâline gelmedi: {listed(rest)}. Bak ve düzelt.")
            loop["geri_gelmeyen"].update(gone)
            if broken := failing(self.root, self.repo):
                raise stop(f"{names} geri alındı ama ürün hâlâ kontrollerden geçmiyor: {'; '.join(broken)}. "
                           + (f"{reason}. " if gone else "") + "Ürünü kontrollerden geçer hâle getir.")
            for row in rows:
                row.update(neden=reason, **({"durum": UNFIXED} if len(rows) == 1 else {}))
            loop["gruplar"][:1] = [[name] for name in job["bulgular"]] if len(rows) > 1 else []
            print("Yalnız git'teki dosyalar geri alındı:" if gone else "Geri alındı:", names, "-", reason, flush=True)
        else:
            self.commit(key, f"Hazırlama döngüsü: {names} giderildi", changed)
            others = commits(self.repo, job["bas"], loop["attigi"], key)[1]
            for row in rows:
                row.update(durum=FIXED, neden="", kayit=record_path(self.state["paths"], key.lstrip("@")))
            loop["tutulan"] = True
            loop["gruplar"].pop(0)
        loop["yabanci"] += others
        if native["status"] not in goal.TERMINAL:
            native["status"] = "abandoned"
            goal.store(self.root, self.repo, native)
        self.state["jobs"].pop(key)
        loop["is"] = None
        self.save()

    def close(self, result):
        loop = {key: value for key, value in self.loop.items() if key not in ("cevaplar", "gruplar", "is", "birakilan", "attigi", "imza")}
        end = {"sonuc": result, "bitis": self.told(lambda: head(self.repo), ""), "bekleyen": self.told(self.waiting, [])}
        self.state["donguler"] = [*self.state.get("donguler", []), {**loop, **end}]
        self.state["dongu"] = None
        self.save()
        return self.state["donguler"][-1]

    def told(self, ask, otherwise):
        """What a closing loop would like to say; closing works in a project where nothing else does."""
        try:
            return ask()
        except (OSError, ValueError, TypeError, KeyError) as exc:
            self.failed = str(exc)
            return otherwise

    def waiting(self):
        """Questions of earlier loops that are in the project's record and still have no answer."""
        said = {entry["id"]: entry.get("yanit") for entry in read_json(self.repo, self.state["paths"]["sorular"])}
        return [{"id": row["id"], "kusur": row["kusur"]} for row in self.asked_before() if row["id"] in said and said[row["id"]] is None]

    def unseen(self):
        """The questions whose audit the product, as it stands now, has not been through."""
        loop = self.loop
        if loop["asama"] == "denetim":
            return [text for text in loop["sorular"] or [] if text not in loop["cevaplar"]]
        return loop["sorular"] if loop["tutulan"] else []

    def abandon(self):
        """The owner ends the loop where it stands: nothing is taken back, committed or deleted."""
        loop, job, active = self.loop, self.loop["is"], goal.state_path(self.root, self.repo)
        self.told(self.find_cut_commit, None)
        changed = self.told(lambda: dirty(self.repo), {})
        left = {"dosyalar": sorted(changed), "verin": [], "bulgular": [], "commitler": []}
        if job:
            left.update(bulgular=job["bulgular"], verin=self.told(lambda: own_data(self.repo, job, changed), []),
                        commitler=self.told(lambda: commits(self.repo, job["bas"], loop["attigi"], job["anahtar"])[0], []))
            left["dosyalar"] = [name for name in left["dosyalar"] if name not in left["verin"]]
            started = self.state["jobs"].pop(job["anahtar"], None)
            native = goal.load(self.root, self.repo) if started and active.exists() else None
            if native and native["goal_id"] == started["goal_id"] and native["status"] not in goal.TERMINAL:
                if native["status"] in ("running", "interrupted") and not self.confirm_idle:
                    raise ValueError("Yarıda kesilen işçi oturumu hâlâ yazıyor olabilir. Önceki süreçlerin durduğunu doğrulayıp aynı "
                                     "komuta --confirm-idle ekle.")
                goal.recover(native, self.confirm_idle)
                native["status"] = "abandoned"
                goal.store(self.root, self.repo, native)
            self.told(self.pause_outside, None)
            loop["geri_gelmeyen"].update(job["kayip"])
            left["isci_commit"] = [sha for sha in job["isci_commit"] if holds(self.repo, sha)]
        loop.update(bakilmayan=self.unseen(), kalan=left)
        for row in self.take_answers():
            row["durum"] = OPEN  # The question was never written down, so nobody may take it as asked.
        loop["sorular"] = loop["sorular"] or []
        left["bakilamadi"] = self.failed
        return self.close("kapatildi")


def folder_of(place):
    """The project's folder found without Git, so that a loop can be closed where Git itself no longer works."""
    place = place.resolve()
    return next((folder for folder in (place, *place.parents) if (folder / ".git").exists()), None)


def close(root, repo, state, confirm_idle=False):
    if not state.get("dongu"):
        raise ValueError("Açık hazırlama döngüsü yok; kapatılacak bir şey yok.")
    return Loop(root, repo, state, 0, confirm_idle).abandon()


ENDS = {"temiz": "Denetimlerde düzeltilecek bulgu kalmadı.",
        "kalan": "Kalan bulgular ürünü bozmadan düzeltilemediği için döngü bitti.",
        "takildi": f"Aynı bulgu {goal.STALL_LIMIT} denetimde de çıktığı için döngü durdu; aynı düzeltmeyi yinelemenin yararı yok.",
        "kapatildi": "Döngü kullanıcı tarafından kapatıldı; tutan düzeltmeler yerinde, hiçbir şey geri alınmadı."}


def unmended(loop):
    return bool(loop["geri_gelmeyen"]) or any(row["durum"] in (UNFIXED, OPEN) for row in loop["bulgular"].values())


def left_over(loop):
    """What a loop closed by its owner did not look at, and what it leaves in the project."""
    lines, left = [], loop["kalan"]
    if not loop["sorular"]:
        lines += ["", "Bakılamayan", "- Sorular çıkarılmadan kapandı; hiçbir denetim yapılmadı."]
    elif loop["bakilmayan"]:
        again = loop["tur"] > 1 or loop["asama"] != "denetim"
        lines += ["", "Bakılamayan" + (" (son düzeltmelerden sonra yeniden)" if again else ""), *("- " + text for text in loop["bakilmayan"])]
    if left["dosyalar"]:
        lines += ["", "Commit edilmemiş dosyalar olduğu gibi duruyor" + (
            f"; {', '.join(left['bulgular'])} için yarım kalan düzeltme olabilir" if left["bulgular"] else "") + ". Bakıp kendin commit et ya da at:",
            *("- " + name for name in left["dosyalar"])]
    if left["verin"]:
        lines += ["", "DİKKAT: git'in başlangıçta izlemediği dosyalar şimdi git'e girecek durumda. Bunlar senin verin: atma, commit etme. "
                  "Yerinden oynadıysa geri koy, .gitignore kuralını geri yaz", *("- " + name for name in left["verin"])]
    if left.get("isci_commit"):
        lines += ["", "İşçinin kendi attığı commit'ler duruyor: " + ", ".join(sha[:12] for sha in left["isci_commit"]) + ". Bakıp tut ya da kaldır."]
    if left.get("bakilamadi"):
        lines += ["", "Döngü kapatıldı ama projeye tam bakılamadı, bu özet eksik olabilir. " + left["bakilamadi"]]
    if left["commitler"]:
        lines += ["", f"{', '.join(left['bulgular'])} için kabulü kayda geçmemiş commit duruyor: "
                  + ", ".join(sha[:12] for sha in left["commitler"]) + ". İstemezsen git revert ile geri al."]
    return lines


def summary(state, loop):
    rows = [*loop["bulgular"].values()]
    lines = [f"Hazırlama döngüsü bitti: {loop['profil']}. {ENDS[loop['sonuc']]}",
             f"{len(loop['sorular'])} ayrı soru, {loop['tur']} tur, {len(rows)} bulgu."]
    for status, title in ((FIXED, "Düzeltilen"), (ASKED, "Sana sorulan"), (UNFIXED, "Ürünü bozmadan düzeltemediğim"),
                          (OPEN, "Açık kalan")):
        part = [row for row in rows if row["durum"] == status]
        if part:
            extra = {ASKED: "degisen", UNFIXED: "neden", OPEN: "degisen"}.get(status)
            lines += ["", title, *(f"- {row['id']}: {row['kusur']}" + (f" ({row[extra]})" if extra and row[extra] else "") for row in part)]
    if loop["sonuc"] == "kapatildi":
        lines += left_over(loop)
    if any(row["durum"] == ASKED for row in rows):
        lines += ["", f"Sorular {state['paths']['sorular']} kaydında. Yapılmasını istediğini project.py revise --feedback-text ile yaz."]
    if loop["bekleyen"]:
        lines += ["", f"Şu sorular önceki bir döngüden beri cevabını bekliyor ({state['paths']['sorular']}); cevaplanana dek işçiye verilmez",
                  *(f"- {row['id']}: {row['kusur']}" for row in loop["bekleyen"])]
    if loop["geri_gelmeyen"]:
        lines += ["", "Geri getiremediğim: git bu dosyaları tutmuyor, işçi çalışırken değişti ya da silindi; kendi yedeğinden bak",
                  *(f"- {name} ({how})" for name, how in loop["geri_gelmeyen"].items())]
    if loop["kilitli"]:
        lines += ["", "İçine bakılamadı, başka bir program kilitliyor olabilir; yalnız boyutu ve saati karşılaştırıldı: " + ", ".join(loop["kilitli"])]
    if loop["geri_alinan"]:
        lines += ["", "Geri alınan denemelerin dosyaları; o sırada sen de kaydettiysen hâlin yanındaki commit'te",
                  *(f"- {name} ({sha[:12]})" for name, sha in loop["geri_alinan"].items())]
    if loop["yabanci"]:
        lines += ["", "Döngü sürerken başkasının yaptığı commit'lere dokunulmadı: " + ", ".join(sha[:12] for sha in loop["yabanci"])]
    lines += ["", f"Döngüden önceki hâl: {loop['baslangic'][:12]}, şimdiki hâl: {loop['bitis'][:12] or 'okunamadı'}."]
    return "\n".join(lines)


def start(root, repo, state, name, deadline, confirm_idle=False):
    """Open the loop of a profile or go on with it. Returns the status, the reason, and the closed loop once it has ended."""
    chosen = profile(name)
    if state.get("dongu") and state["dongu"]["profil"] != name:
        refuse_open(state)
    if not state["harness"]:
        require_ready(root, repo, state)
    run = Loop(root, repo, state, deadline, confirm_idle)
    run.paths = native_paths(state, run.harness)
    opened = bool(state.get("dongu"))
    if opened:
        run.check_tree()
    else:
        run.open(name)
    print(WARNING, flush=True)
    try:
        if opened:
            if job := run.loop["is"]:
                now = run.see()
                require_settings(repo, job, now)
                if job["disarida"] is None:
                    job["disarida"] = now
            run.renew_reviewer()
        run.loop["birakilan"] = None
        run.save()
        return "bitti", "", run.close(run.go(chosen))
    except Halt as exc:
        status, reason = exc.status, str(exc)
    except goal.BudgetExhausted as exc:
        status, reason = "budget_exhausted", str(exc)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        run.state = load(root, repo)  # The durable record, without a half-made change.
        status, reason = "blocked", str(exc)
        if isinstance(exc, OSError):
            reason = f"Bir dosyaya ulaşılamadı: {exc.filename or 'adı bilinmiyor'}. Dosyayı kullanan programı kapat ya da iznine bak. Ayrıntı: {exc}."
    try:
        run.pause_outside()
        run.loop["birakilan"] = dirty(repo) if run.loop["is"] else None
    except (OSError, ValueError) as exc:  # The next start then asks whose the changes are.
        reason = reason or str(exc)
    run.save()
    return status, reason if "loop --close" in reason else (reason.rstrip(". ") + "." + AGAIN).lstrip(". "), None
