"""An update of a finished product ends when the owner has seen the old and the new result side by side.

The product before the update is kept as a commit on no branch, together with the engine's own record of it. When the
update's jobs are done the engine only checks that both sides of the comparison exist, shows them on one page and waits
for one answer to the whole update. It goes back only when the owner says so, and never touches a branch or the index.
"""
from fnmatch import fnmatch
from html import escape
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import tempfile
import time
from urllib.parse import quote

import goal
from hook_runtime import configured_checks
import lifecycle as life
from lifecycle.review_evidence import NO_BASE_COMMIT, checked_path
import owner_words
from plan_files import COMPARISON, IMAGES, JOBS, MADE, PLAN, QUESTIONS, comparison, sections
from project_inputs import ARCHIVE, FEEDBACK_FOLDER, IMPORTED_DECISIONS, RUNTIME
from project_modules import belongs
from project_plan import MAP, QUEUE, path_in, read, registry, sha_file
from project_policy import CHECKS, policy_hash
from project_repairs import pairs_of, produced, writable
from project_review import unreviewed_jobs
from project_workers import IDENTITY

PAGE = f"{MADE}/karsilastirma.html"
KEEP = "refs/project-engine/"
# What the owner chose, or what was used up, during the update does not go back with it.
KEPT = ("harness", "orchestrator", "workers", "review_mode", "research", "executables", "limitler", "remaining_seconds")
TEXT_LIMIT = 200_000
SHOWN = 30
SECRET = (".env*", "*.env", "ayarlar.yerel.json", "*credentials*.json", "*service-account*.json", "*.pem", "*.key", "*.p12", "*.pfx",
          "id_rsa*", "id_ed25519*", ".npmrc", ".pypirc", ".netrc")
# Tools write these again by themselves; their files would only hide the ones that matter.
REMADE = {".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".venv", "venv", "node_modules", ".next", ".cache", ".vite"}
HASHED = 16 * 1024 * 1024  # A larger file is known by its size and its time.


def run(repo, *args, data=None, **env):
    done = subprocess.run(["git", "-C", str(repo), "-c", "core.longpaths=true", "-c", "core.fsmonitor=false", *args],
                          env={**os.environ, **IDENTITY, **env}, input=data or b"", capture_output=True)
    if done.returncode:
        raise ValueError(f"git {args[0]}: {(done.stderr or done.stdout).decode('utf-8', 'replace').strip()[:500]}")
    return done.stdout


def git(repo, *args, **options):
    return run(repo, *args, **options).decode("utf-8", "replace").strip()


def listed(repo, *options):
    return [os.fsdecode(name) for name in run(repo, "ls-files", "-z", *options).split(b"\0") if name]


def secret(name):
    """Names that usually hold a key or a password; what they say never enters a commit of the engine."""
    return any(fnmatch(PurePosixPath(name).name.casefold(), form) for form in SECRET)


def on_disk(repo, names, keep_bytes=False):
    """What each of these files says now, as Git's mode and identity of its exact bytes; an absent one is left out."""
    found, plain = {}, []
    for name in names:
        path = checked_path(repo, name)
        if path.is_symlink():
            found[name] = ("120000", git(repo, "hash-object", *(["-w"] if keep_bytes else []), "--stdin", data=os.fsencode(os.readlink(path))))
        elif path.is_file():
            if "\n" in name:
                raise ValueError(f"Adında satır sonu olan dosya saklanamaz: {name!r}")
            plain.append(name)
            found[name] = "100755" if os.name != "nt" and path.stat().st_mode & 0o100 else "100644"
    # Without Git's filters, so that line ends come back as they were.
    hashes = git(repo, "hash-object", *(["-w"] if keep_bytes else []), "--no-filters", "--stdin-paths",
                 data=b"".join(os.fsencode(name) + b"\n" for name in plain)).split() if plain else []
    return {**found, **{name: (found[name], digest) for name, digest in zip(plain, hashes, strict=True)}}


def now(repo):
    """The files as they are at this moment, byte for byte, as a commit on no branch; secrets and ignored files stay out."""
    names = {name for name in listed(repo, "--cached", "--others", "--exclude-standard") if not secret(name)}
    rows = b"".join(f"{mode} {digest}\t".encode() + os.fsencode(name) + b"\0"
                    for name, (mode, digest) in sorted(on_disk(repo, names, keep_bytes=True).items()))
    with tempfile.TemporaryDirectory() as folder:
        index = {"GIT_INDEX_FILE": str(Path(folder) / "index")}
        git(repo, "read-tree", "--empty", **index)
        git(repo, "update-index", "-z", "--index-info", data=rows, **index)
        tip = goal.goal_base(repo)
        return git(repo, "commit-tree", git(repo, "write-tree", **index), "-m", "Project Engine: files around an update",
                   *([] if tip == NO_BASE_COMMIT else ["-p", tip]))


def keep(repo, commit):
    """Git throws away a commit that nothing names."""
    git(repo, "update-ref", KEEP + commit, commit)
    return commit


def tree(repo, commit):
    return git(repo, "rev-parse", commit + "^{tree}")


def entries(repo, commit):
    """Every file of a commit with its mode and identity."""
    rows = (row.partition(b"\t") for row in run(repo, "ls-tree", "-r", "-z", commit).split(b"\0") if row)
    return {os.fsdecode(name): (head.split()[0].decode(), head.split()[2].decode()) for head, _, name in rows}


def under(folder):
    for place, folders, names in os.walk(folder):
        folders[:] = [name for name in folders if name not in REMADE]
        yield from (Path(place) / name for name in names)


def look(path):
    if not path.is_file():
        return None
    info = path.stat()
    return [info.st_size, sha_file(path) if info.st_size <= HASHED else info.st_mtime_ns]


def unsaved(repo):
    """The files the snapshots leave out (ignored, secret, or of a repository inside this one), with what they say now.

    The finishing loop looks at such files too (project_loop_outside.py); when both are on one branch, one look is enough."""
    names = [*listed(repo, "--others", "--ignored", "--exclude-standard", "--directory"),
             *(name for name in listed(repo, "--cached", "--others", "--exclude-standard") if secret(name) or (repo / name).is_dir())]
    paths = (path for name in names if Path(name).name not in REMADE
             for path in (under(repo / name) if (repo / name).is_dir() else [repo / name]))
    return {path.relative_to(repo).as_posix(): look(path) for path in paths if path.is_file()}


def not_restored(repo, mark):
    """The files that changed since the update began and that going back cannot bring back."""
    before, saved, found = mark["disarida"], entries(repo, mark["eski"]), []
    for name in sorted({*before, *unsaved(repo)}):
        if name not in saved and (current := look(repo / name)) != before.get(name):
            found.append(f"{name} ({'silindi' if current is None else 'değişti' if name in before else 'eklendi'})")
    return found


def unowned(repo, mark):
    """Files that changed during the update although they belong to no job and are not the engine's: perhaps the owner's work."""
    record, old, new = registry(repo), entries(repo, mark["eski"]), entries(repo, mark["yeni"])
    rows = {row["id"]: row for row in record["sira"]}
    own = {name.casefold() for name in (
        QUEUE, CHECKS, PLAN, MAP, *(folder + "/" for folder in (JOBS, QUESTIONS, MADE, ARCHIVE, FEEDBACK_FOLDER, IMPORTED_DECISIONS)),
        *(row["path"] for row in record["kararlar"]), *(name for pair in comparison(repo)[0] for name in pair[:2]),
        *(name for key in rows for name in writable(record["kayitlar"], key, rows)))}
    return sorted(name for name in {*old, *new} if old.get(name) != new.get(name) and not belongs(name, own))


def names_in(found):
    return ", ".join(found[:SHOWN]) + (f" ve {len(found) - SHOWN} dosya daha" if len(found) > SHOWN else "")


def section(repo):
    return sections(read(repo, PLAN)).get(COMPARISON, "") if path_in(repo, PLAN).is_file() else ""


def open_update(repo, state):
    """A reaction to a finished product opens an update; a reaction to the comparison goes on with the same one."""
    mark = state.get("guncelleme")
    if mark:
        if mark.pop("yeni", None):  # What the owner has already seen is no longer the new side.
            mark.update(zaman=time.time(), bolum=section(repo))
    elif (state.get("teslim_edildi") or state["release_version"] is not None) and not state["setup"]:
        state["guncelleme"] = {"eski": keep(repo, now(repo)), "dal_ucu": goal.goal_base(repo), "zaman": time.time(),
                               "bolum": section(repo), "disarida": unsaved(repo), "durum": json.loads(json.dumps(state))}


def gaps(repo, pairs, mark):
    """What the engine can see for itself: both sides are there, the old one untouched and the new one from this turn."""
    found = []
    for old, new, _ in pairs:
        for side, name in (("eski", old), ("yeni", new)):
            path = path_in(repo, name)
            if not path.is_file() or not path.stat().st_size:
                found.append(f"{side} taraf yok veya boş: {name}")
            elif side == "yeni" and path.stat().st_mtime <= mark["zaman"]:
                found.append(f"yeni taraf bu turdan önce üretilmiş: {name}")
            elif side == "eski" and (before := entries(repo, mark["eski"]).get(name)) and before != on_disk(repo, [name])[name]:
                found.append(f"eski taraf güncellemeden önce de vardı ama değişmiş: {name}")
    return found


def missing_sides(repo, native):
    """For the job that makes the comparison, said at its end check while it can still correct it."""
    given = (native.get("desk") or {}).get("karsilastirma")
    found = gaps(repo, given["ciftler"], given) if given else []
    return f"Sürüm karşılaştırması eksik: {'; '.join(found)}" if found else ""


def check_plan(repo, record, state):
    """The plan of an update says what the owner will compare and which job of this turn makes it."""
    from project_runtime import contract_hash  # It builds on this module.
    pairs, _, wrong = comparison(repo)
    if wrong:
        raise ValueError(wrong)
    if section(repo) == state["guncelleme"]["bolum"]:
        raise ValueError(f"{PLAN}: {COMPARISON} bölümü önceki turdan aynen kalmış. Onu bu tur için yeniden yaz.")
    rows = [row for row in record["sira"] if row.get("tur", "urun") == "urun"]
    for pair in pairs:
        old, new, _ = pair
        path_in(repo, new)
        if old.casefold() == new.casefold():
            raise ValueError(f"{PLAN}: {COMPARISON} bölümünde eski ve yeni taraf aynı dosya olamaz: {old}")
        maker = next((row for row in rows if pair in pairs_of(repo, row, record["kayitlar"])), None)
        if maker is None:
            raise ValueError(f"{PLAN}: {COMPARISON} bölümündeki yeni tarafı üreten iş yok: {new}. Onu üretecek işin Yazar "
                             "listesine ekle.")
        proof = state["done"].get(maker["id"])
        if proof and proof["contract"] == contract_hash(repo, maker) and gaps(repo, [pair], state["guncelleme"]):
            raise ValueError(f"{PLAN}: {COMPARISON} bölümündeki yeni taraf biten bir işin dosyası: {new}. Onu bu turda "
                             "çalışacak bir iş üretsin.")
        if not path_in(repo, old).is_file() and not produced(old, maker, {}, record["kayitlar"]):
            raise ValueError(f"{PLAN}: {COMPARISON} bölümündeki eski taraf yok: {old}. Önceden var olan bir dosyayı göster ya "
                             f"da {maker['id']} işinin Yazar listesine ekle.")


def side(repo, title, name):
    link, path = "../../" + quote(name), path_in(repo, name)
    if name.lower().endswith((*IMAGES, ".svg")):
        shown = f'<a href="{link}"><img src="{link}" alt="{title}"></a>'
    else:
        data = path.read_bytes()
        try:
            text = None if len(data) > TEXT_LIMIT or b"\0" in data or name.lower().endswith((".html", ".htm")) else data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = None
        shown = f'<a href="{link}">Aç: {escape(name)}</a>' if text is None else f"<pre>{escape(text)}</pre>"
    return f"<figure><figcaption>{title}</figcaption>{shown}</figure>"


def page(repo, pairs, reason, before):
    """before names the files that were there before the update; any other old side was made in this turn, and the page says so."""
    body = "".join(f"<section><h2>Aynı girdi: {escape(given)}</h2><div>{side(repo, 'Eski' if old in before else 'Eski (bu turda üretildi)', old)}{side(repo, 'Yeni', new)}</div></section>\n"
                   for old, new, given in pairs) or f"<p>Yan yana gösterilecek bir sonuç yok. Nedeni: {escape(reason)}</p>\n"
    return ('<!DOCTYPE html>\n<html lang="tr"><head><meta charset="utf-8"><title>Eski ve yeni</title><style>\n'
            "body{font-family:sans-serif;margin:24px}section>div{display:grid;grid-template-columns:1fr 1fr;gap:24px}"
            "figure{margin:0;min-width:0}figcaption{font-weight:bold;margin-bottom:8px}img{max-width:100%;border:1px solid #ccc}"
            "pre{white-space:pre-wrap;overflow-wrap:anywhere;border:1px solid #ccc;padding:12px}\n"
            f"</style></head><body>\n<h1>Güncellemeden önce ve sonra</h1>\n{body}</body></html>\n")


def compared(repo):
    """The pairs to show, or why there are none."""
    if registry(repo).get("plan_ozeti") is None:
        return [], "Proje eski plan biçiminde; planı karşılaştırılacak sonucu gösteremiyor."
    pairs, reason, wrong = comparison(repo)
    if wrong:
        raise ValueError(wrong)
    return pairs, reason


def present(repo, state):
    """Every job of the update is done: put the two results on one page and wait for the owner."""
    mark, (pairs, reason) = state["guncelleme"], compared(repo)
    if found := gaps(repo, pairs, mark):
        raise ValueError(f"Güncelleme kapanmadı, sürüm karşılaştırması eksik: {'; '.join(found)}. Dosya yanlışlıkla "
                         "silindiyse geri koyup run ile sürdür; yoksa revise --feedback-text ile yeniden ürettir.")
    path, text = path_in(repo, PAGE), page(repo, pairs, reason, entries(repo, mark["eski"])).encode("utf-8")
    if not path.is_file() or path.read_bytes() != text:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text)
        state["release_version"] = life.fingerprint(repo)  # The engine's own page is no change of the audited product.
    current = now(repo)
    if not mark.get("yeni") or tree(repo, mark["yeni"]) != tree(repo, current):
        mark["yeni"] = keep(repo, current)
    return PAGE


def waiting(state):
    return bool((state.get("guncelleme") or {}).get("yeni")) and not state["setup"] and state["release_version"] is not None


def summary(repo, state):
    """What the owner looks at, the one question and the command of each answer; empty when no update waits."""
    if not waiting(state):
        return ""
    pairs, reason = compared(repo)
    shown = [f"- {given}: {old} | {new}" for old, new, given in pairs] or [f"Karşılaştırma yok, nedeni: {reason}"]
    lost, others = not_restored(repo, state["guncelleme"]), unowned(repo, state["guncelleme"])
    unseen, engine = unreviewed_jobs(state), f'python "{(RUNTIME / "project.py").as_posix()}"'
    return "\n".join([
        "Güncelleme bitti, kullanıcının cevabını bekliyor. Cevap vermeden ürün hazır sayılmaz.",
        f"Eski ve yeni yan yana: {path_in(repo, PAGE)}", *shown,
        *([f"Bağımsız denetimden geçmedi: {', '.join(unseen)}."] if unseen else []),
        *([f"Bu turda değişti ama eskiye dönülürse geri gelmez, motor bunları saklamaz: {names_in(lost)}."] if lost else []),
        *([f"Hiçbir işin dosyası değil ama bu turda değişti, eskiye dönülürse bunlar da geri alınır: {names_in(others)}."] if others else []), "",
        "Kullanıcıya sayfayı aç, neyin değiştiğini anlat ve tek soru sor: Bu güncellemenin tamamı tamam mı, olmadı mı, yoksa "
        "eskiye mi dönelim?",
        f'- tamam: {engine} accept --answer "<son mesajının tamamı, aynen>"',
        f"- olmadı: neyi beğenmediğini kendi sözüyle bir .md dosyasına yaz, {engine} revise --feedback <dosya>",
        f'- eskiye dön: {engine} rollback --answer "<son mesajının tamamı, aynen>"',
        "Cevabı onun yerine verme; o söylemeden eskiye dönme."])


def awaited(state):
    if not waiting(state):
        raise ValueError("Kullanıcının cevabını bekleyen bir güncelleme yok.")
    return state["guncelleme"]


def accept(root, repo, state, answer, store):
    mark = awaited(state)
    refuse_half_way(state)
    if tree(repo, now(repo)) != tree(repo, mark["yeni"]):
        raise ValueError("Karşılaştırma gösterildikten sonra proje dosyaları değişti. run ile sürdür; kullanıcı güncel hâline baksın.")
    owner_words.close_round(root, repo, answer, whole=True)
    del state["guncelleme"]
    state["last"] = {"status": "ready", "reason": ""}
    store(root, repo, state)


def refuse_half_way(state):
    if (state.get("guncelleme") or {}).get("geri_aliniyor"):
        raise ValueError("Eskiye dönüş yarım kaldı. Önce onu bitir: aynı rollback komutunu yeniden çalıştır.")


def to_restore(repo, mark):
    """The files that still have to go back, and what they said; refuses before anything is touched.

    A file is deleted or written over only if its very bytes are kept in the new snapshot, and only if it was not already
    lying there, unsaved, when the update began."""
    old, new = entries(repo, mark["eski"]), entries(repo, mark["yeni"])
    if os.name == "nt":  # Two spellings of one file.
        spelled = {name.casefold() for name in old}
        new = {name: row for name, row in new.items() if name in old or name.casefold() not in spelled}
    current = on_disk(repo, {*old, *new})
    todo = {name: old.get(name) for name in {*old, *new} if current.get(name) != old.get(name)}
    foreign = {name for name in todo if current.get(name) != new.get(name)}
    unkept = {name for name in todo if name in mark["disarida"] and name in current}
    if not mark.get("geri_aliniyor"):  # Halfway back, the old .gitignore may show files the update had hidden; they stay.
        known = {name.casefold() for name in (*old, *new)}
        foreign |= {name for name in listed(repo, "--cached", "--others", "--exclude-standard")
                    if name.casefold() not in known and not secret(name) and (repo / name).is_file()}
    if foreign:
        raise ValueError("Geri alma başlamadı; karşılaştırmadan sonra değişen ve hiçbir yerde saklanmayan dosya var: "
                         f"{names_in(sorted(foreign))}. Kullanıcının verisi olabilir: proje klasörünün dışına taşı, sonra aynı komutu yinele.")
    if unkept:
        raise ValueError("Geri alma başlamadı; güncellemeden önce Git'in yok saydığı, güncellemeyle izlenmeye başlanan dosya silinecekti: "
                         f"{names_in(sorted(unkept))}. Proje klasörünün dışına taşı, aynı komutu yinele, sonra geri koy.")
    return todo


def put_back(repo, todo):
    """Every file that can go back does; one that is open elsewhere is named, and the same command goes on with it."""
    failed = []
    for name, row in sorted(todo.items(), key=lambda item: item[1] is not None):  # Deletions make room first.
        path = checked_path(repo, name)
        try:
            if row is None:
                path.unlink(missing_ok=True)
                for folder in path.parents:
                    if folder == repo or any(folder.iterdir()):
                        break
                    folder.rmdir()
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            data = run(repo, "cat-file", "blob", row[1])
            with tempfile.TemporaryDirectory(dir=git(repo, "rev-parse", "--absolute-git-dir")) as place:
                whole = Path(place) / "dosya"
                if row[0] == "120000":
                    whole.symlink_to(os.fsdecode(data))
                else:
                    whole.write_bytes(data)
                    whole.chmod(0o755 if row[0] == "100755" else 0o644)
                os.replace(whole, path)
        except OSError as exc:
            failed.append(f"{name} ({exc.strerror or exc})")
    if failed:
        raise ValueError(f"Eskiye dönüş yarım kaldı. Şu dosyalar değiştirilemedi, başka bir programda açık olabilir: {names_in(failed)}. "
                         "Kapatıp aynı rollback komutunu yeniden çalıştır; kaldığı yerden sürer.")


def roll_back(root, repo, state, answer, store):
    """Undo the whole update: the files, the owner's decisions with their archive, and the engine's record of them.

    Returns what the owner is told."""
    mark = awaited(state)
    old, new, before = mark["eski"], mark["yeni"], mark["durum"]
    if goal.goal_base(repo) != mark["dal_ucu"]:
        born = mark["dal_ucu"] != NO_BASE_COMMIT
        added = git(repo, "log", "--oneline", "-20", f"{mark['dal_ucu']}..HEAD" if born else "HEAD").replace("\n", "; ")
        raise ValueError(f"Güncelleme başladıktan sonra dal değişmiş; geri alma başlamadı. Dala giren commit'ler: {added or 'yok, dal ucu geriye alınmış'}. "
                         "Bunlar yayınlanmadıysa ve kullanıcı isterse `git " + (f"reset --soft {mark['dal_ucu']}" if born else "update-ref -d HEAD")
                         + "` dal ucunu dosyalara dokunmadan geri alır; sonra aynı rollback komutunu yinele. Yayınlandıysa bunu yapma, "
                         f"kullanıcıya sor. Eski dosyalar {KEEP}{old}, yeniler {KEEP}{new} altında duruyor.")
    checks = entries(repo, old).get(CHECKS) != entries(repo, new).get(CHECKS)
    if checks != (before["managed_policy"] != state["managed_policy"]) or checks and not before["managed_policy"]:
        raise ValueError(f"Güncelleme sırasında {CHECKS} motorun dışında değişmiş; onaylı kontroller geri alınamaz, geri alma başlamadı.")
    todo = to_restore(repo, mark)
    if not mark.get("geri_aliniyor"):  # The owner has already decided about one that broke off.
        owner_words.close_round(root, repo, answer, whole=True)
        # Said while the plan of the update is still there to tell whose files they are.
        mark.update(geri_aliniyor=True, geri_gelmeyen=not_restored(repo, mark), sahipsiz=unowned(repo, mark))
        store(root, repo, state)
    put_back(repo, todo)
    if left := to_restore(repo, mark):
        raise ValueError(f"Dosyalar eski hâliyle eşleşmiyor: {names_in(sorted(left))}. Eski hâl {KEEP}{old} altında duruyor; aynı komutu yinele.")
    if checks and policy_hash(root, repo) != before["managed_policy"]:
        # These very checks were approved before the update. Their reviewer may have been updated since; run renews it.
        configured_checks(repo, before["managed_policy"])
        life.save(life.policy_path(root, repo), {"project": str(repo), "checks_sha256": before["managed_policy"]})
    owner_words.answered(root, repo, before["release_version"])
    store(root, repo, {**before, **{key: state[key] for key in KEPT if key in state}})
    lost, others = mark["geri_gelmeyen"], mark["sahipsiz"]
    return "\n".join([
        "Motorun sakladığı dosyalar ve kayıtlar güncellemeden önceki hâline döndü" + (", ama her şey değil." if lost else "."),
        *([f"Şunlar geri alınmadı; motor bunları saklamaz, bugünkü hâlleriyle duruyor: {names_in(lost)}."] if lost else []),
        *([f"Hiçbir işin dosyası olmayan şu değişiklikler de geri alındı, kullanıcının kendi değişikliği olabilir: {names_in(others)}. "
           "Yeni hâlleri aşağıdaki ref'te."] if others else []),
        f"Geri alınan hâl silinmedi: {KEEP}{new}"])
