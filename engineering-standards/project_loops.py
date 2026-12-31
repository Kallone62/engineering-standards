"""Finishing loops: prepare a product the owner already likes for real use, one subject at a time.

Separate audits look at the whole product, each with one question. One worker corrects what they find, the audits look
again, and the loop ends by itself when they find nothing. A finding whose correction would change what the owner sees or
does goes to the owner. Everybody works in a copy of the product; the engine alone writes into the product, and only a
correction that holds. The loop lives in the project's own state, so the same command goes on where it stopped.
"""
from collections import Counter
from pathlib import Path
import secrets

import goal
from clean_session import require_trusts
from observations import OUTPUT_NOTE
from owner_words import plain
from plan_files import QUESTIONS, compile_plan
from project_escalation import native_paths, pick_agent
from project_inputs import write_json, write_once
from project_loop_audit import FIXED, HARD, STILL, Halt, all_questions, audit, profile
import project_loop_copy as copies
from project_loop_git import AGAIN, branch, busy, commit, dirty, follows, head, listed, stop, submodules, sync
from project_loop_work import ATTEMPTS, failing, protected, screens, tools, work
from project_orchestrator import record_path
from project_plan import check, decision_rows, path_in, read_json, registry
from project_policy import CHECKS, refresh_reviewer
from project_runtime import approved_product_checks, load, ready_summary, store
from project_workers import is_private
from review_session import KINDS

OPEN, ASKED, UNFIXED, BY_HAND = "acik", "soruldu", "duzeltilemedi", "elle"
YES, NO = "Yapılsın", "Kalsın"
OWN = "@dongu"
HAND = "Bunu kendin yapmalısın: "


FIELDS = {"profil", "no", "baslangic", "tur", "asama", "sorular", "cevaplar", "bulgular", "gruplar", "sayac", "tutulan", "is", "dal", "kopya",
          "kopya_kontrolleri", "aktarim", "aktarilmayan", "saklanan", "yerinde", "kayitta", "farkli", "degisik"}
JOB = {"anahtar", "bulgular", "deneme", "teslim", "elle", "cakisan"}
DELIVERY = {"uc", "ileti", "isaret", "yedek", "agac", "kaydedildi", "klasorler", "bit", "dosyalar", "denenen", "anahtar", "elle", "kayitta"}
ROW = {"id", "soru", "kusur", "yer", "neden", "kayit", "tur", "gorulme", "durum", "degisen", "kanit"}


def readable(record, fields):
    return isinstance(record, dict) and fields <= record.keys()


def sound_rows(loop):
    rows = loop.get("bulgular") if isinstance(loop, dict) else None
    return {name: row for name, row in rows.items() if readable(row, ROW)} if isinstance(rows, dict) else {}


def known(loop):
    """Whether this engine can go on with the record: an older one wrote other fields."""
    return (readable(loop, FIELDS) and isinstance(loop["bulgular"], dict) and len(sound_rows(loop)) == len(loop["bulgular"])
            and (loop["is"] is None or readable(loop["is"], JOB)) and (loop["aktarim"] is None or readable(loop["aktarim"], DELIVERY)))


def require_known(state):
    if state.get("dongu") and not known(state["dongu"]):
        raise ValueError("Açık hazırlama döngüsünün kaydını okuyamıyorum: motorun başka bir sürümünden kalmış ya da bozulmuş. Döngü sürdürülemez. "
                         "Kapat: project.py loop --close; sonra yeniden başlat.")


def refuse_open(state):
    """Nothing else may change the product while a loop is open."""
    require_known(state)
    if loop := state.get("dongu"):
        raise ValueError(f"{loop['profil']} hazırlama döngüsü açık. Önce onu bitir: project.py loop {loop['profil']} --minutes <N>, "
                         "ya da olduğu yerde kapat: project.py loop --close")


def require_ready(root, repo, state):
    if state.get("guncelleme"):
        raise ValueError("Bu üründe kapanmamış bir güncelleme açık. Önce onu bitir: project.py run ile tamamla, sonra kullanıcının cevabına "
                         "göre project.py accept ya da project.py rollback çalıştır.")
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
    def __init__(self, root, repo, state, deadline):
        self.root, self.repo, self.state, self.deadline = root, repo, state, deadline
        self.harness, self.key, self.store = state["harness"], OWN, store
        self.paths, self.failed, self.copy, self.copy_state = {}, "", None, None
        self.by_hand = False  # The last correction needs something only the user may do.
        self.settled = False  # Nobody can tell who changed its files, so all of the attempt is kept for the user.
        self.running = False  # A check or a hook of the project has run over the correction that is being brought in.
        self.kept = ""

    @property
    def loop(self):
        return self.state["dongu"]

    def save(self):
        store(self.root, self.repo, self.state)

    def note(self, **fields):
        """Write these fields into the durable record at once, without anything half-made that is only in memory."""
        durable = load(self.root, self.repo)
        for state in (durable, self.state):
            state["dongu"].update(fields)
        store(self.root, self.repo, durable)

    def open(self, name):
        require_ready(self.root, self.repo, self.state)
        late = self.state.get("esitlenecek")  # A lock kept the last loop from it; it is done only when this loop does open.
        if late and not readable(late, {"uc", "dosyalar"}):
            raise ValueError("Önceki döngüden kalan kaydı okuyamıyorum. Önce project.py loop --close çalıştır; ne yapacağını o söyler.")
        if late and (reason := busy(self.repo)):
            raise ValueError(reason)
        if changed := copies.dirty_after(self.repo, late["uc"], late["dosyalar"]) if late else dirty(self.repo):
            raise ValueError("Döngü başlamadan ürünün bugünkü hâli kaydedilmiş (commit edilmiş) olmalı. Kaydedilmemiş: " + listed(changed))
        if inner := submodules(self.repo):
            raise ValueError("Projenin içinde ayrı sürüm kaydı olan projeler (submodule) var; kopyada onlar eksik kalacağı için döngü "
                             "başlamaz: " + listed(inner))
        if (tool := pick_agent(self.repo, self.state, OWN, HARD, self.harness)[0]) not in KINDS:
            raise ValueError(f"Hazırlama döngüsünün denetçisi {' veya '.join(KINDS)} ile çalışır; proje {tool} ile yürüyor.")
        self.renew_reviewer()
        approved_product_checks(self.root, self.repo)
        tools(screens(self.repo))  # A screen nobody can open is found out now, not after the first correction.
        try:
            place = self.make_copy()
            checks = self.checks_of_copy(place)
            if late:
                self.follow_late()
        except BaseException:
            self.sweep()
            raise
        self.state["dongu"] = {
            "profil": name, "no": len(self.state.get("donguler", [])) + 1, "baslangic": head(self.repo), "tur": 1, "asama": "denetim",
            "sorular": None, "cevaplar": {}, "bulgular": {}, "gruplar": [], "sayac": 0, "tutulan": False, "is": None,
            "dal": branch(self.repo), "kopya": None, "kopya_kontrolleri": checks, "aktarim": None, "aktarilmayan": {}, "saklanan": {}, "yerinde": [], "kayitta": [],
            "farkli": [], "degisik": []}
        self.save()

    def follow_late(self):
        late = self.state["esitlenecek"]
        copies.follow(self.repo, late["uc"], late["dosyalar"])
        self.state["esitlenecek"] = None
        self.save()

    def checks_of_copy(self, place):
        """The names of the checks that work in the copy. They sift there; every correction is tried in the product before its commit."""
        copies.approve(self.root, self.repo, place, self.state)
        with copies.unseen(self.repo):  # As the worker's session will run them.
            broken = failing(self.root, place)
        # A check that names the product's folder would try the product, wherever it runs.
        away = [check["name"] for check in copies.approved(self.repo) if check["name"] in broken or any(
            folder in arg.casefold() for arg in check["argv"] for folder in (str(self.repo).casefold(), self.repo.as_posix().casefold()))]
        if failed := failing(self.root, self.repo):
            raise ValueError("Ürün döngü başlamadan da kontrollerden geçmiyor: " + "; ".join(failed.values()))
        if away:
            print(f"Şu kontroller ürünün kopyasında çalışmıyor, yalnız üründe denenecek: {', '.join(away)}.", flush=True)
        return [check["name"] for check in copies.approved(self.repo) if check["name"] not in away]

    def make_copy(self):
        """A new clone, written down before it exists, so that nothing of the engine's is ever left unknown."""
        found = (self.state.get("dongu") or {"bulgular": {}})["bulgular"].values()
        held = copies.outputs(self.state.get("kopyalar", []), [row["neden"] for row in found])
        self.sweep()
        place, number = copies.area(self.root, self.repo), 1
        while (place / f"urun-{number}").exists():
            number += 1
        place /= f"urun-{number}"
        self.state["kopyalar"] = [*self.state.get("kopyalar", []), str(place)]
        durable = {**load(self.root, self.repo), "kopyalar": self.state["kopyalar"]}
        store(self.root, self.repo, durable)
        copies.clone(self.root, self.repo, place)
        copies.hand_on(place, held)
        return place

    def sweep(self, keep=None):
        """Delete the copies that are no longer needed; one a program still holds is tried again later."""
        copies.clean(self.root, self.repo)
        left = [name for name in self.state.get("kopyalar", []) if name == keep or not copies.discard(self.root, self.repo, name)]
        self.state["kopyalar"] = left
        store(self.root, self.repo, {**load(self.root, self.repo), "kopyalar": left})
        return [name for name in left if name != keep]

    def drop_copy(self):
        self.copy = self.copy_state = None
        self.note(kopya=None)

    def enter_copy(self):
        """The copy to work in: the one at hand while it still fits, or a new one of the product's last commit."""
        now = self.loop["kopya"]
        if now and (not Path(now["yol"]).is_dir() or not self.loop["is"] and now["bas"] != head(self.repo)
                    or not follows(self.repo, now["bas"]) or self.cut_off(Path(now["yol"]))):
            now = None
        if now is None:
            base = head(self.repo)
            self.drop_copy()
            place = self.make_copy()
            own = copies.approve(self.root, self.repo, place, self.state, self.loop["kopya_kontrolleri"])
            self.note(kopya={"yol": str(place), "bas": base, "korunan": protected(place)})
            self.copy, self.copy_state = place, own
        elif self.copy is None:
            self.copy = Path(now["yol"])
            self.copy_state = load(self.root, self.copy)
        try:
            require_trusts(self.copy, self.paths)
        except ValueError as exc:
            raise stop(f"Düzeltmeler ürünün kopyasında yapılır; ürüne verilen güven kopyada geçmez. {exc} Sonraki kopyalar da aynı yere "
                       "kurulur, bir kez yeter; güveni verdikten sonra o klasörde açık terminal bırakma.") from exc
        self.copy_state["limitler"] = self.state.setdefault("limitler", {})
        return self.loop["kopya"]["bas"]

    def cut_off(self, place):
        """Whether a session may still be writing there. Nobody has to find out: the work starts again in a new copy."""
        return goal.state_path(self.root, place).exists() and goal.load(self.root, place)["status"] in ("running", "interrupted")

    def renew_reviewer(self):
        """An updated tool changes the approved reviewer; that is no part of any correction."""
        refresh_reviewer(self.root, self.repo, self.state, {"action": "loop", "harness": self.harness, "id": secrets.token_hex(16)},
                         store, False)
        if CHECKS in dirty(self.repo):
            commit(self.repo, "Bağımsız inceleyici yenilendi", [CHECKS])
            sync(self.repo, [CHECKS])
            if self.state.get("dongu"):
                self.drop_copy()

    def require_place(self):
        """The product is where the loop left it, as far as a commit is concerned."""
        begun, now = self.loop["dal"], branch(self.repo)
        if now != begun:
            raise stop(f"Döngü projenin {begun or 'adsız'} dalında başladı, proje şimdi {now or 'adsız'} dalında. Döngünün dalına dön.")
        if reason := busy(self.repo):
            raise stop(reason)

    def require_sound(self):
        """Over a product that does not hold by itself no correction would, and the worker would work for nothing."""
        if broken := failing(self.root, self.repo):
            raise stop(f"Ürünün kontrolleri şu an geçmiyor: {'; '.join(broken.values())}. Döngü bu hâlde işçi çalıştırmaz; önce onu düzelt ve "
                       "kaydet (commit et).")

    def deliver(self, message, *, key=""):
        """Bring the difference of the copy into the product as one commit. Returns why it did not hold, if so.

        A correction (it has a key) is tried in the product itself before the commit, as it is there: without the files that
        could not be brought in, and with everything the copy does not have."""
        base = self.loop["kopya"]["bas"]
        every, followed = copies.difference(self.repo, base, self.copy)
        rows, refused = copies.sort(self.repo, self.copy, every)
        known = {name for name, _, old in every if old}
        secret = [f"{name} sürüm kaydından çıkarılmalı (gizli dosya)" for name in followed if is_private(name)]
        if refused and (not rows or known & refused.keys()) or secret and self.loop["is"] and len(self.loop["is"]["bulgular"]) > 1:
            self.by_hand = True
            return HAND + "; ".join(secret + [
                f"{name} " + ("sürüm kaydından çıkarılmalı" if mode == "000000" else "değişmeli ya da eklenmeli") + f" ({refused[name]})"
                for name, mode, _ in every if name in refused])
        if rules := copies.loosened(self.repo, self.copy, rows):
            return f"Düzeltme sürüm kaydına alınmayanların kuralını gevşetiyordu: {listed(rules)}; kural eklenebilir, silinemez ya da daraltılamaz"
        if refused:
            self.note(aktarilmayan={**self.loop["aktarilmayan"], **refused})
        if not rows:
            return ""
        self.require_place()
        if not follows(self.repo, base):
            raise stop("Düzeltme hazırlanırken projenin geçmişini değiştirdin; düzeltme artık orada olmayan bir hâlin üstüne kurulmuştu. Ürüne "
                       "yazılmadı, yeni hâlin üstünde yeniden denenecek.")
        copies.require_untouched(self.repo, base, rows)
        told = {**copies.plan(self.root, self.repo, self.copy, rows, message), "anahtar": key, "elle": HAND + "; ".join(secret) if secret else "",
                "kayitta": followed}
        if secret:
            told["ileti"] = message = message.replace("giderildi", "için yapılabilen kısım; gizli dosya kullanıcıya kaldı")
        self.note(aktarim=told)
        self.running = False
        try:
            copies.write(self.root, self.repo, self.copy, told)
            if reason := (self.try_in_product(told) if key else "") or self.moved(told):
                self.take_out(whole=self.settled)
                return reason
            self.running = True
            commit(self.repo, message, [name for name, (_, new) in told["dosyalar"].items() if new],
                   gone=[name for name, (_, new) in told["dosyalar"].items() if not new], modes=told["bit"],
                   about=lambda tree: self.seal(told, tree))
        except BaseException:
            if self.loop["aktarim"]:  # Otherwise the files are back already.
                self.take_out()
            raise
        self.finish_delivery(copies.made(self.repo, told) or head(self.repo), hook=True)
        return ""

    def seal(self, told, tree):
        """The last look before the commit: what goes in is what was tried, where it was tried."""
        self.require_tip(told)
        if touched := copies.strange(self.repo, told):
            raise stop(f"Şu dosyalar commit'ten hemen önce değişti: {listed(touched)}. Hiçbir şey commit edilmedi, dosyalar eski hâline döndü.")
        self.note(aktarim={**told, "agac": tree})

    def try_in_product(self, told):
        """Run the product's checks over the written correction. Returns why it does not hold, if so.

        A check may put a file right by itself. Then it does the same in the copy, where nobody else writes; a change the
        copy does not repeat may be the user's, and is never committed: `moved` finds it."""
        self.running = True
        if broken := failing(self.root, self.repo, keep=self.copy):
            copies.unnamed(self.repo, self.copy)
            return "; ".join(broken.values())
        if touched := copies.strange(self.repo, told):
            said = {name: copies.digest(self.repo / name) for name in touched}
            with copies.unseen(self.repo):
                failing(self.root, self.copy)
            if all(text and copies.digest(self.copy / name) == text for name, text in said.items()):
                for name, text in said.items():
                    told["dosyalar"][name][1] = text
                    told["denenen"][name] += copies.blobs(self.repo, name, self.repo / name)
                self.note(aktarim=told)
        return ""

    def require_tip(self, told):
        """The commit is made on the commit and the branch it was tried on, or not at all."""
        if not follows(self.repo, told["uc"]):
            raise stop("Düzeltme denenirken projenin geçmişini değiştirdin (geri aldın ya da yeniden yazdın). Motor kendi commit'ini atmadı; "
                       "düzeltme yeni hâlin üstünde yeniden denenecek.")
        if head(self.repo) != told["uc"]:
            raise stop("Düzeltme denenirken projede commit atılmış. Motor kendi commit'ini atmadı.")
        if branch(self.repo) != self.loop["dal"]:
            raise stop(f"Düzeltme denenirken proje başka bir dala geçmiş. Motor commit atmadı. {self.loop['dal']} dalına dön.")

    def moved(self, told):
        """Returns why the files are not what was tried, if so; another worker's turn would not change that."""
        self.require_tip(told)
        if not (touched := copies.strange(self.repo, told)):
            return ""
        self.by_hand = self.settled = True
        return (f"Bu düzeltmeyi kaydedemedim: kontrol sırasında dosyalar değişti ve değişikliği kimin yaptığını ayıramadım: "
                f"{listed(touched)}. Ürün eski hâlinde. Denenen hâl şurada: {copies.aside(self.root, self.repo, told)}")

    def finish_delivery(self, sha, hook=False):
        """The commit is made; what is left can be done again after a cut. Files are touched only right after a hook ran."""
        told = {**self.loop["aktarim"], "kaydedildi": sha}
        other = copies.otherwise(self.repo, told)
        text = (f"Commit'e giren hâl denediğimden farklı: {listed(other)}. Kanca ya da sen değiştirdin; bak ve gerekiyorsa düzelt") if other else ""
        job = {"is": {**self.loop["is"], "teslim": True, "elle": ". ".join(filter(None, (told["elle"], text)))}} if told["anahtar"] else {}
        told["kayitli"] = sorted({*told["dosyalar"], *other})  # Otherwise the user's next commit would take the hook's file out again.
        self.note(aktarim=told, kayitta=sorted({*self.loop["kayitta"], *told["kayitta"]}), **job)
        if not copies.delete(self.root, self.repo, copies.backup(self.root, self.repo, told)):
            self.state["kopyalar"] = [*self.state.get("kopyalar", []), told["yedek"]]  # Swept with the copies.
        copies.follow(self.repo, told["uc"], told["kayitli"])
        if hook:
            self.keep(copies.follow_hook(self.root, self.repo, told))
        if other and {*other} <= told["dosyalar"].keys():
            reason = self.fails_as_committed(told)
            if hook:  # The check may have written too.
                self.keep(copies.follow_hook(self.root, self.repo, told))
            if not reason:
                print(f"{ALTERED}: {listed(other)}; {STILL_GOOD}. {LOOK}.", flush=True)
                self.note(degisik=sorted({*self.loop["degisik"], *other}), **({"is": {**self.loop["is"], "elle": told["elle"]}} if job else {}))
                other = []
            text += f" ({reason})"
            if job and other:  # The finding says it too, whenever the loop ends.
                self.note(**{"is": {**self.loop["is"], "elle": ". ".join(filter(None, (told["elle"], text)))}})
        self.note(aktarim=None)
        if other:
            raise copies.Altered(text + "." + AGAIN)

    def fails_as_committed(self, told):
        """Why the product's checks do not vouch for what the commit holds; empty when they pass over exactly that."""
        def unlike():
            return {*told["dosyalar"]} & {*dirty(self.repo)}
        if unlike():
            return "dosyaların klasördeki hâli commit'ten farklı, kontroller koşulmadı"
        try:
            if not copies.approved(self.repo):
                return "projede onu deneyecek kontrol yok"
            if broken := failing(self.root, self.repo):
                return "kontroller bu hâlde geçmiyor: " + "; ".join(broken.values())
        except (OSError, ValueError) as exc:
            return f"kontroller koşulamadı: {str(exc).removesuffix(AGAIN)}"
        return "kontrol koşarken dosyalar yine değişti" if unlike() else ""

    def keep(self, kept):
        """Say at once where the content is that a file had while a check or a hook ran."""
        if kept:
            self.note(saklanan={**self.loop["saklanan"], **kept})
            self.kept += (" Deneme sırasında değişen içerik silinmedi; seninse burada: "
                          + listed(f"{name} → {place}" for name, place in kept.items()) + ".")
            print(self.kept.strip(), flush=True)

    def take_out(self, whole=False):
        """Give the files of an unfinished delivery back their old content.

        While a check or a hook ran, a changed file is most likely theirs: its content is kept elsewhere, or the whole attempt
        is. At any other time it is the user's, and stays where it is. So does always what the user has committed meanwhile."""
        told, unread = self.loop["aktarim"], None
        try:
            along, mine = copies.committed(self.repo, told)
        except ValueError as exc:
            along, mine, unread = [], [], exc  # The files go back also where Git no longer works.
        theirs = [name for name in mine if copies.digest(self.repo / name) != told["dosyalar"][name][1]]
        others = [name for name in copies.strange(self.repo, told) if name not in theirs]
        saved = [*others]
        if self.running:
            self.keep(copies.set_aside(self.root, self.repo, told, [name for name in told["dosyalar"] if name not in theirs] if whole else others))
            others = []
        back = {name: old for name, (old, _) in told["dosyalar"].items() if name not in (*others, *theirs) and copies.digest(self.repo / name) != old}
        # What the user made of the other files may need these.
        kept = copies.set_aside(self.root, self.repo, told, [name for name in back if name not in saved]) if (theirs or others) and not whole else {}
        self.note(saklanan={**self.loop["saklanan"], **kept})
        if failed := copies.restore(self.root, self.repo, told, [*others, *theirs]):
            raise stop("Denenen düzeltme üründen tam geri alınamadı: " + listed(f"{name} ({why})" for name, why in failed.items())
                       + f". Dosyaların eski hâlleri burada duruyor: {told['yedek']}. Engeli gider.")
        self.note(aktarim=None, yerinde=sorted({*self.loop["yerinde"], *others, *theirs}),
                  farkli=sorted({*self.loop["farkli"], *along, *mine} - {*others, *theirs}))
        if unread:
            raise unread
        again = (" Denemenin öteki dosyaları eski hâline döndü. Ürün şu an çalışmıyor olabilir. Seninkiler onlara dayanıyorsa önce denenen hâllerini "
                 "buradan geri koy: " + listed(f"{name}{'' if back[name] else ' (yeni dosyaydı)'} → {place}" for name, place in kept.items())
                 + "; sonra hepsine bak ve doğru hâlleriyle kaydet (commit et)." if kept else "")
        if others:
            raise copies.Touched(others, f"Şu dosyalar motorun yazdığından sonra değişmiş: {listed(others)}. Olduğu gibi bırakıldılar; içlerinde "
                                         "denenen düzeltmeden parçalar olabilir."
                                 + (again or " Dosyalara bak, istediğin hâliyle kaydet (commit et)."))
        added = follows(self.repo, told["uc"]) if along or theirs else True
        mixed = (f" Şu dosyalarda senin değişikliğinle birlikte denenen düzeltmeden parçalar olabilir; dokunmadım: {listed(theirs)}." if theirs else "")
        if along:
            raise copies.Touched([*along, *theirs], ("Düzeltme denenirken attığın commit" if added else "Düzeltme denenirken projenin geçmişini "
                                        "değiştirdin; son commit") + f" denemeyi de içine almış: {listed(along)}. Klasördeki dosyalar denemeden "
                                        "önceki hâline döndürüldü, ama commit'in içinde deneme duruyor." + mixed
                                 + (again or " Dosyalara bak ve doğru hâlleriyle yeniden kaydet (commit et)."))
        if theirs:
            raise copies.Touched(theirs, "Düzeltme denenirken " + ("commit attın." if added else "projenin geçmişini değiştirdin.") + mixed + again
                                 + " Düzeltme senin yeni hâlinin üstünde yeniden denenecek.")

    def recover(self):
        """The engine was cut off while it wrote into the product: the commit is there and is finished, or nothing of it stays."""
        if told := self.loop["aktarim"]:
            if sha := told["kaydedildi"] or told["agac"] and copies.made(self.repo, told):
                self.finish_delivery(sha)
                self.note(kopya=None)
            else:
                try:
                    self.take_out()
                except copies.Touched as exc:
                    self.remember(exc)
                    raise

    def remember(self, exc):
        """The correction waits until the user has saved these files, and is then made again from them."""
        if self.loop["is"]:
            self.note(**{"is": {**self.loop["is"], "cakisan": exc.names}})

    def go(self, chosen):
        """Audit, correct, audit again; returns how it ended."""
        loop = self.loop
        while True:
            if loop["asama"] == "denetim":
                self.enter_copy()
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
        known += [{"kusur": row["kusur"], "durum": row["durum"]} for row in found if row["durum"] in (ASKED, UNFIXED, BY_HAND)]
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
        self.enter_copy()
        place, asked = self.copy, self.state["paths"]["sorular"]
        filed = registry(place).get("plan_ozeti") is not None  # A plan written as files keeps its questions as files too.
        entries = read_json(place, asked)
        for row in rows:
            text = (f"{row['kusur']} Düzeltmek ürünü ya da sürüm kaydına alınmayan bir dosyanı değiştirir, bu yüzden hazırlama döngüsü "
                    "dokunmadı. Yapılsın dersen isteğini project.py revise --feedback-text ile yaz.")
            options = {YES: row["degisen"], NO: "Ürün bugünkü gibi kalır, kusur sürer."}
            if filed and not path_in(place, f"{QUESTIONS}/{row['id']}.md").exists():
                write_once(place, f"{QUESTIONS}/{row['id']}.md", "---\nengelleyici: hayir\n---\n" + text.lstrip("-* ") + "\n\n"
                           + "".join(f"- {name}: {result}\n" for name, result in options.items()))
            elif not filed and row["id"] not in [entry["id"] for entry in entries]:
                entries.append({"id": row["id"], "hedefler": [], "engelleyici": False, "soru": text, "secenekler": options, "yanit": None})
        if filed:
            compile_plan(place, self.state)
        else:
            write_json(place, asked, entries)
        check(place, state=self.state)
        if reason := self.deliver("Hazırlama döngüsünün kullanıcıya soruları: " + ", ".join(row["id"] for row in rows)):
            raise stop(f"Sorular projeye yazılamadı: {reason}.")

    def correct(self):
        """One group of findings through the worker. A correction that does not hold never enters the product's history; of
        several that were tried together, each is then tried alone."""
        loop = self.loop
        if not loop["is"]:
            if loop["kopya"] and loop["kopya"]["bas"] != head(self.repo):
                self.drop_copy()  # Questions were written down, or the user has gone on; the correction builds on that.
            loop["sayac"] += 1
            loop["is"] = {"anahtar": f"{OWN}-{loop['profil']}-{loop['no']}-{loop['sayac']}", "bulgular": loop["gruplar"][0], "deneme": 0,
                          "teslim": False, "elle": "", "cakisan": []}
            self.save()
        job = loop["is"]
        rows, names = [loop["bulgular"][name] for name in job["bulgular"]], ", ".join(job["bulgular"])
        record = record_path(self.state["paths"], job["anahtar"].lstrip("@"))
        self.by_hand = self.settled = False
        reason = "" if job["teslim"] else self.attempt(job, rows, names, record)
        if reason:
            alone = len(rows) == 1
            # The copy goes; only a worker who tries again gets a new one with the outputs in it.
            reason = OUTPUT_NOTE.sub("", reason) if alone else copies.set_apart(self.copy, reason, job["anahtar"])
            for row in rows:  # What only the user can use is no advice to the worker who tries them one by one.
                row.update(neden=reason if alone or not self.settled else "", **({"durum": BY_HAND if self.by_hand else UNFIXED} if alone else {}))
            loop["gruplar"][:1] = [] if alone else [[name] for name in job["bulgular"]]
            print("Ürüne alınmadı:", names, "-", reason, flush=True)
        else:
            self.mark_delivered()
            loop["gruplar"].pop(0)
        self.copy = None
        loop.update(kopya=None, **{"is": None})
        self.save()

    def mark_delivered(self):
        job = self.loop["is"]
        for name in job["bulgular"]:
            self.loop["bulgular"][name].update(durum=BY_HAND if job["elle"] else FIXED, neden=job["elle"],
                                               kayit=record_path(self.state["paths"], job["anahtar"].lstrip("@")))
        self.loop["tutulan"] = True
        self.loop["yerinde"] = []  # The correction that holds was made from what the user made of them.

    def attempt(self, job, rows, names, record):
        """The worker's correction with its two attempts to mend it. Returns why it did not hold, if so."""
        if job["cakisan"]:
            if waiting := sorted({*job["cakisan"]} & {*dirty(self.repo)}):
                raise stop(f"Şu dosyalardaki değişikliğin hâlâ kaydedilmemiş (commit edilmemiş): {listed(waiting)}. Önce onu kaydet.")
            job["cakisan"] = []
            self.save()
            self.drop_copy()  # The correction starts again from what the user made of these files.
        while True:
            print("Düzeltiliyor:", names, flush=True)
            self.enter_copy()
            asked = [*self.asked_before(), *(row for row in self.loop["bulgular"].values() if row["durum"] == ASKED)]
            if reason := work(self, job["anahtar"] + (f"-{job['deneme']}" if job["deneme"] else ""), record, rows, asked):
                return reason
            now, begun = protected(self.copy), self.loop["kopya"]["korunan"]
            if touched := [name for name in {**begun, **now} if begun.get(name) != now.get(name)]:
                return "Düzeltme projenin kendi kayıtlarını değiştirdi: " + ", ".join(touched)
            try:
                reason = self.deliver(f"Hazırlama döngüsü: {names} giderildi", key=job["anahtar"])
            except copies.Touched as exc:
                self.remember(exc)
                raise
            if not reason or self.by_hand or job["deneme"] >= ATTEMPTS:
                return reason
            job["deneme"] += 1
            reason = copies.set_apart(self.copy, reason, f"{job['anahtar']}-{job['deneme']}")
            for row in rows:
                row["neden"] = reason
            self.save()

    def told(self, ask, otherwise):
        """What a closing loop would like to say; closing works in a project where nothing else does."""
        try:
            return ask()
        except (OSError, ValueError, TypeError, KeyError) as exc:
            if not isinstance(exc, (copies.Altered, copies.Touched)):  # Those files have a line of their own.
                self.failed = str(exc).removesuffix(AGAIN)
            return otherwise

    def waiting(self):
        """Questions of earlier loops that are in the project's record and still have no answer."""
        said = {entry["id"]: entry.get("yanit") for entry in read_json(self.repo, self.state["paths"]["sorular"])}
        return [{"id": row["id"], "kusur": row["kusur"]} for row in self.asked_before() if row["id"] in said and said[row["id"]] is None]

    def close(self, result):
        loop = {key: value for key, value in self.loop.items() if key not in ("cevaplar", "gruplar", "is", "kopya", "kopya_kontrolleri", "aktarim")}
        told = self.loop["aktarim"]
        if told and told["kaydedildi"]:
            self.state["esitlenecek"] = {"uc": told["uc"], "dosyalar": told["kayitli"]}
        half = {"dosyalar": copies.half_done(self.repo, told), "yedek": told["yedek"], "belirsiz": bool(told["agac"])} if told and not told["kaydedildi"] else None
        if half and not half["dosyalar"]:
            self.state["kopyalar"] = [*self.state.get("kopyalar", []), told["yedek"]]  # Nobody needs it; swept with the copies.
        end = {"yarim": half if half and half["dosyalar"] else None, "sonuc": result, "bitis": self.told(lambda: head(self.repo), ""), "bekleyen": self.told(self.waiting, []),
               "silinemeyen": self.told(self.sweep, []), "bakilamadi": self.failed, "esitlenmedi": bool(told and told["kaydedildi"])}
        end["farkli"] = self.told(lambda: sorted({*loop["farkli"]} & {*dirty(self.repo)}), loop["farkli"])  # The user may have seen to them.
        end["bakilamadi"] = self.failed
        self.state["donguler"] = [*self.state.get("donguler", []), {**loop, **end}]
        self.state["dongu"] = None
        self.save()
        return self.state["donguler"][-1]

    def unseen(self):
        """The questions whose audit the product, as it stands now, has not been through."""
        loop = self.loop
        if loop["asama"] == "denetim":
            return [text for text in loop["sorular"] or [] if text not in loop["cevaplar"]]
        return loop["sorular"] if loop["tutulan"] else []

    def abandon(self):
        """The owner ends the loop where it stands. What held stays in the product; the rest was only in the copy."""
        self.told(self.recover, None)
        delivered = bool(self.loop["is"] and self.loop["is"]["teslim"])
        if delivered:
            self.mark_delivered()
        self.loop.update(bakilmayan=self.unseen(), teslim=delivered)
        for row in self.told(self.take_answers, []):
            row["durum"] = OPEN  # The question was never written down, so nobody may take it as asked.
        self.loop["sorular"] = self.loop["sorular"] or []
        return self.close("kapatildi")


def folder_of(place):
    """The project's folder found without Git, so that a loop can be closed where Git itself no longer works."""
    place = place.resolve()
    return next((folder for folder in (place, *place.parents) if (folder / ".git").exists()), None)


def close(root, repo, state):
    """Close the open loop, or finish what a lock kept the last one from. Returns what the user is told."""
    late = state.get("esitlenecek")
    if state.get("dongu"):
        try:
            if known(state["dongu"]):
                return summary(state, Loop(root, repo, state, 0).abandon())
        except (KeyError, TypeError, AttributeError):
            state = load(root, repo)  # What the record says cannot be used after all.
        return drop(root, repo, state)
    if not late:
        raise ValueError("Açık hazırlama döngüsü yok; kapatılacak bir şey yok.")
    if readable(late, {"uc", "dosyalar"}):
        Loop(root, repo, state, 0).follow_late()
        return "Sürüm kaydının hazırlık alanı düzeltildi; artık commit atabilirsin."
    store(root, repo, {**state, "esitlenecek": None})
    names = [str(name) for name in late] if isinstance(late, list) else []
    return ("Önceki döngüden kalan kaydı okuyamadım, sildim; hiçbir dosyaya dokunmadım. Sürüm kaydının hazırlık alanı şu dosyalarda eski kalmış "
            f"olabilir: {listed(names) or 'bilinmiyor'}. Commit atmadan önce `git diff --cached` ile bak; orada senin hazırlamadığın bir değişiklik "
            "varsa `git reset -- <dosya>` onu kaldırır, dosyaların kendisi değişmez.")


def drop(root, repo, state):
    """Close a loop whose record this engine cannot read, without touching the product."""
    loop, past = state["dongu"], state.get("donguler", [])
    told = loop.get("aktarim") if isinstance(loop, dict) else None
    names = [*told["dosyalar"]] if isinstance(told, dict) and isinstance(told.get("dosyalar"), dict) else []
    store(root, repo, {**state, "dongu": None, "donguler": [*past, {
        "profil": str(loop.get("profil", "")) if isinstance(loop, dict) else "", "no": len(past) + 1, "sonuc": "okunamadi", "bulgular": sound_rows(loop)}]})
    lines = ["Hazırlama döngüsünün kaydını okuyamadım; döngüyü ürüne dokunmadan kapattım.",
             "Bilmediğim: hangi düzeltmelerin tuttuğu ve denenen bir düzeltmenin üründe yarım kalıp kalmadığı. `git log` tutan düzeltmeleri, "
             "`git status` commit edilmemiş değişiklikleri gösterir."]
    if names:
        lines.append(f"Kayda göre son denenen düzeltme şu dosyalara yazıyordu: {listed(names)}. Klasör duruyorsa eski hâlleri burada: {told.get('yedek', 'bilinmiyor')}.")
    return "\n".join(lines)


ENDS = {"temiz": "Denetimlerde düzeltilecek bulgu kalmadı.",
        "kalan": "Kalan bulgular ürünü bozmadan düzeltilemediği için döngü bitti.",
        "takildi": f"Aynı bulgu {goal.STALL_LIMIT} denetimde de çıktığı için döngü durdu; aynı düzeltmeyi yinelemenin yararı yok.",
        "kapatildi": "Döngü kullanıcı tarafından kapatıldı. Tutan düzeltmeler üründe kalır."}
HALTS = {"interrupted": "İşçi oturumu yarıda kesildi", "budget_exhausted": "Verilen süre bitti", "stalled": "İşçi ilerleyemiyor"}


ALTERED = "Commit'e giren hâl denediğimden farklıydı (bir kanca ya da sen değiştirdin)"
STILL_GOOD = "kontroller bu hâlde de geçti"
LOOK = "Commit'e senin yarım kaydın girmiş olabilir; bak"


def unmended(loop):
    return bool(loop["yarim"] or loop["yerinde"]) or any(row["durum"] in (UNFIXED, BY_HAND, OPEN) for row in loop["bulgular"].values())


def gathered(names, most=10):
    """The names, or when they are many how many lie in each folder."""
    if len(names) <= most:
        return names
    folders = Counter(name.rpartition("/")[0].split("/")[0] or name for name in names)
    return [f"{folder}/ ({count} dosya)" if any(name.startswith(folder + "/") for name in names) else folder for folder, count in folders.items()]


def summary(state, loop):
    rows = [*loop["bulgular"].values()]
    lines = [f"Hazırlama döngüsü bitti: {loop['profil']}. {ENDS[loop['sonuc']]}",
             f"{len(loop['sorular'])} ayrı soru, {loop['tur']} tur, {len(rows)} bulgu."]

    def add(title, items):
        if items := [*items]:
            lines.extend(["", title, *("- " + item for item in items)])
    for status, title in ((FIXED, "Düzeltilen"), (ASKED, "Sana sorulan"), (UNFIXED, "Ürünü bozmadan düzeltemediğim"), (BY_HAND, "Senin yapman gereken"),
                          (OPEN, "Açık kalan")):
        extra = {ASKED: "degisen", UNFIXED: "neden", BY_HAND: "neden", OPEN: "degisen"}.get(status)
        add(title, (f"{row['id']}: {row['kusur']}" + (f" ({row[extra]})" if extra and row[extra] else "") for row in rows if row["durum"] == status))
    if half := loop["yarim"]:
        lines += ["", "DİKKAT: Denenen bir düzeltme üründen geri alınamadı; şu dosyalar yarım kaldı" + (
            " ya da commit edildi (sürüm kaydı okunamadığı için bilinmiyor)" if half["belirsiz"] else ""), *("- " + name for name in half["dosyalar"]),
            f"Eski hâlleri burada duruyor, silinmedi: {half['yedek']}. Dosyaları oradan ürüne geri kopyala. O klasörde adı olmayan dosya "
            "düzeltmeyle gelmiştir; sil."]
    if loop["esitlenmedi"]:
        lines += ["", "DİKKAT: Son düzeltme ürüne kaydedildi (commit edildi) ve dosyaların doğru, ama sürüm kaydı kilitli olduğu için hazırlık "
                  "alanı eski kaldı. Kilidi kaldırıp yeni bir döngü açana ya da yeniden project.py loop --close verene dek bu projede commit atma; "
                  "yoksa commit'in düzeltmeyi geri alabilir."]
    add("Ürün şu an çalışmıyor olabilir. Motorun yazdığından sonra değişen dosyalar; olduğu gibi duruyorlar, içlerinde denenen düzeltmeden parçalar olabilir", loop["yerinde"])
    add("Düzeltme denenirken commit attın ya da projenin geçmişini değiştirdin. Şu dosyaların klasördeki hâli denemeden önceki hâl ve son commit'le aynı değil; "
        "bak ve doğru hâlini kaydet (commit et)", loop["farkli"])
    add(f"{ALTERED}; {STILL_GOOD}. {LOOK}", loop["degisik"])
    if loop["sonuc"] == "kapatildi" and not (half or loop["yerinde"] or loop["farkli"] or loop["teslim"]):
        lines += ["", "Yarım kalan iş yalnız kopyadaydı; ürün klasöründe ondan bir şey yok."]
    if loop["sonuc"] == "kapatildi":
        again = loop["tur"] > 1 or loop["asama"] != "denetim"
        add("Bakılamayan" + (" (son düzeltmelerden sonra yeniden)" if again else ""),
            loop["bakilmayan"] if loop["sorular"] else ["Sorular çıkarılmadan kapandı; hiçbir denetim yapılmadı."])
    if any(row["durum"] == ASKED for row in rows):
        lines += ["", f"Sorular {state['paths']['sorular']} kaydında. Yapılmasını istediğini project.py revise --feedback-text ile yaz."]
    add(f"Şu sorular önceki bir döngüden beri cevabını bekliyor ({state['paths']['sorular']}); cevaplanana dek işçiye verilmez",
        (f"{row['id']}: {row['kusur']}" for row in loop["bekleyen"]))
    add("İşçinin yazdığı ama ürüne aktarılamayan dosyalar; bu yüzden düzeltme eksik olabilir", (f"{name} ({why})" for name, why in loop["aktarilmayan"].items()))
    add("Bu dosyalar hâlâ git'te; yeni yok sayma kuralı onları çıkarmaz, çıkarmak istersen kendin yapmalısın", gathered(loop["kayitta"]))
    add("Deneme sırasında saklanan içerik: senin değişikliğin ya da denenen hâl; gerekiyorsa buradan al, motor silmez", (f"{name}: {place}" for name, place in loop["saklanan"].items()))
    add("Silinemeyen kopya ya da yedek klasörü; bir program kullanıyor olabilir, sonraki döngü yeniden dener", loop["silinemeyen"])
    if loop["bakilamadi"]:
        lines += ["", "Döngü kapandı ama projeye tam bakılamadı; bu özet eksik olabilir. " + loop["bakilamadi"]]
    lines += ["", f"Döngüden önceki hâl: {loop['baslangic'][:12]}, şimdiki hâl: {loop['bitis'][:12] or 'okunamadı'}."]
    return "\n".join(lines)


def start(root, repo, state, name, deadline):
    """Open the loop of a profile or go on with it. Returns the status, the reason, and the closed loop once it has ended."""
    chosen = profile(name)
    require_known(state)
    if state.get("dongu") and state["dongu"]["profil"] != name:
        refuse_open(state)
    if not state["harness"]:
        require_ready(root, repo, state)
    run = Loop(root, repo, state, deadline)
    run.paths = native_paths(state, run.harness)
    opened = bool(state.get("dongu"))
    if not opened:
        run.open(name)
    print("Düzeltmeler ürünün ayrı bir kopyasında yapılır; kopyada elenmeyen kısa süre ürüne yazılıp denenir, tutmazsa geri alınır. Düzeltme "
          "denenirken bu projede commit atma, aynı dosyaları kaydetme.", flush=True)
    try:
        if opened:
            run.recover()
            run.require_place()
            run.renew_reviewer()
            run.require_sound()
        return "bitti", "", run.close(run.go(chosen))
    except Halt as exc:
        status, reason = exc.status, str(exc)
        if status in HALTS:
            reason = HALTS[status] + (f". Ayrıntı: {reason}" if reason else "")
    except goal.BudgetExhausted:
        status, reason = "budget_exhausted", HALTS["budget_exhausted"]
    except (OSError, ValueError, TypeError, KeyError) as exc:
        status, reason = "blocked", str(exc)
        if isinstance(exc, OSError):
            reason = f"Şu dosya yazılamadı ya da okunamadı ({copies.why(exc)}): {exc.filename2 or exc.filename or 'adı bilinmiyor'}. Engeli gider."
    reason += run.kept if run.kept not in reason else ""
    return status, reason if "loop --close" in reason else (reason.rstrip(". ") + "." + AGAIN).lstrip(". "), None
