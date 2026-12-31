"""An update of a finished product ends when the owner has seen the old and the new result side by side.

The product before the update is kept as a commit on no branch, together with the engine's own record of it. When the
update's jobs are done the engine only checks that both sides of the comparison exist, shows them on one page and waits
for one answer to the whole update. It goes back only when the owner says so, and never touches a branch or the index.
"""
from html import escape
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from urllib.parse import quote

import goal
import lifecycle as life
from lifecycle.review_evidence import LOST, NO_BASE_COMMIT, checked_path, entries, secret, snapshot_files
import owner_words
import project_map
from plan_files import COMPARISON, IMAGES, JOBS, MADE, PLAN, QUESTIONS, comparison, sections
from project_escalation import SETUP
from project_inputs import ARCHIVE, FEEDBACK_FOLDER, IMPORTED_DECISIONS, RUNTIME
from project_modules import belongs
from project_plan import MAP, QUEUE, path_in, read, registry, sha_file
from project_policy import CHECKS, config_hash, policy_hash
from project_repairs import pairs_of, produced, writable
from project_review import unreviewed_jobs
from project_workers import IDENTITY

PAGE = f"{MADE}/karsilastirma.html"
KEEP = "refs/project-engine/"
# What the owner chose, or what was used up, during the update does not go back with it.
KEPT = ("gun_devri", "harness", "orchestrator", "workers", "review_mode", "research", "executables", "limitler", "remaining_seconds", "uyum")
TEXT_LIMIT = 200_000
FEW = 5  # So many changed files of one folder are named one by one; more are told as the folder and their number.
# Tools write these again by themselves; their files would only hide the ones that matter.
REMADE = {".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".venv", "venv", "node_modules", ".next", ".cache", ".vite"}
HASHED = 16 * 1024 * 1024  # A larger file is known by its size and its time.


def run(repo, *args, data=None, **env):
    done = subprocess.run(["git", "-C", str(repo), "-c", "core.longpaths=true", "-c", "core.fsmonitor=false",
                           "-c", "core.hooksPath=/dev/null", *args],  # The user's own hooks are not for the engine's records.
                          env={**os.environ, **IDENTITY, **env}, input=data or b"", capture_output=True)
    if done.returncode:
        raise ValueError(f"git {args[0]}: {(done.stderr or done.stdout).decode('utf-8', 'replace').strip()[:500]}")
    return done.stdout


def git(repo, *args, **options):
    return run(repo, *args, **options).decode("utf-8", "replace").strip()


def listed(repo, *options):
    return [os.fsdecode(name) for name in run(repo, "ls-files", "-z", *options).split(b"\0") if name]


def file_in(repo, name):
    try:
        return checked_path(repo, name)
    except ValueError as exc:
        raise ValueError(f"{name}: bu yol bağlantılı (symlink veya junction) bir klasörden geçiyor; motor böyle bir dosyaya dokunmaz. "
                         "Bağlantıyı kaldırıp yinele.") from exc


def on_disk(repo, names, keep_bytes=False):
    """What each of these files says now, as Git's mode and identity of its exact bytes; an absent one is left out."""
    found, plain = {}, []
    for name in names:
        path = file_in(repo, name)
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
    names = {name for name in listed(repo, "--cached", "--others", "--exclude-standard")}
    secrets = {name for name in names if secret(name)}
    names -= secrets
    names.add(CHECKS)  # Its approval goes back with it, so it has to go back even where Git ignores it.
    return commit(repo, on_disk(repo, names, keep_bytes=True), {name for name in secrets if file_in(repo, name).is_file()})


def commit(repo, files, secrets=()):
    """These files, each with its mode and identity, as a commit on no branch. Its message names the secret ones left out."""
    said = "Project Engine: files around an update" + (f"\n\n{json.dumps(sorted(secrets))}" if secrets else "")
    rows = b"".join(f"{mode} {digest}\t".encode() + os.fsencode(name) + b"\0" for name, (mode, digest) in sorted(files.items()))
    with tempfile.TemporaryDirectory() as folder:
        index = {"GIT_INDEX_FILE": str(Path(folder) / "index")}
        git(repo, "read-tree", "--empty", **index)
        git(repo, "update-index", "-z", "--index-info", data=rows, **index)
        tip = goal.goal_base(repo)
        return git(repo, "commit-tree", git(repo, "write-tree", **index),
                   *([] if tip == NO_BASE_COMMIT else ["-p", tip]), data=said.encode())


def keep(repo, commit, name=None):
    """Git throws away a commit that nothing names."""
    git(repo, "update-ref", KEEP + (name or commit), commit)
    return commit


def goals_of(repo):
    """Where the snapshots of this folder's goals are named: the worktrees of a repository share their references."""
    return f"goal/{life.sha(os.fsencode(str(repo)))[:16]}/"


def begin_work(repo, goal_id, start=None):
    """The files as they are when a goal begins; its reviewer sees what changed since. start: an earlier beginning it takes over."""
    try:
        if start:
            snapshot_files(repo, start)
    except ValueError:
        return LOST  # The work goes on; its reviewer is told and sees every file the base commit does not have so.
    return keep(repo, start or now(repo), f"{goals_of(repo)}{goal_id}/start")


def common_base(repo, commits):
    """The newest commit older than each of these and in the branch: what the dropped work of others has committed is no part of
    it. Without one the work is compared with nothing, so that every file is named."""
    commits = [goal.goal_base(repo), *commits]
    if NO_BASE_COMMIT in commits:
        return NO_BASE_COMMIT
    try:
        return git(repo, "merge-base", "--octopus", *commits)
    except ValueError:
        return NO_BASE_COMMIT


def rest(repo, native):
    """The files as an unfinished goal leaves them, while others work or for whoever takes its work over."""
    return keep(repo, now(repo), f"{goals_of(repo)}{native['goal_id']}/rest")


def own_start(repo, pieces):
    """The beginning of work that rested, or of dropped work that somebody takes over: what others changed meanwhile was already
    there, so its reviewer is not shown it. A file the work itself had touched stays as it was at the start.

    pieces: the snapshots at the start and at the end of each, the oldest first."""
    files, secrets = snapshot_files(repo, now(repo))
    try:
        ends = [(snapshot_files(repo, start), snapshot_files(repo, left)) for start, left, *_ in pieces]
    except ValueError:
        return LOST
    for (old, hidden), (rested, kept) in reversed(ends):
        for name in {*old, *rested}:
            if old.get(name) != rested.get(name):
                files.pop(name, None)
                files.update({name: old[name]} if name in old else {})
        secrets |= hidden - kept
    return commit(repo, files, secrets)


def release(repo, goal_id):
    """The snapshots of a goal that nobody needs any more."""
    for name in git(repo, "for-each-ref", "--format=%(refname)", f"{KEEP}{goals_of(repo)}{goal_id}/").splitlines():
        git(repo, "update-ref", "-d", name)


def sweep(root, repo, state):
    """Release the snapshots of every goal of this folder that is finished, or dropped with its changes seen by a reviewer."""
    try:
        needed = {job["goal_id"] for job in state["jobs"].values()}
        for record in (state, (state.get("guncelleme") or {}).get("durum") or {}):  # The second comes back with a rollback.
            needed |= {row[2] for row in record.get("onaysiz", {}).values()}
        if goal.state_path(root, repo).exists() and (active := goal.load(root, repo))["status"] != "completed":
            needed.add(active["goal_id"])
        kept = {name.split("/")[4] for name in git(repo, "for-each-ref", "--format=%(refname)", KEEP + goals_of(repo)).splitlines()}
        for goal_id in kept - needed:
            release(repo, goal_id)
    except (OSError, ValueError):
        pass  # They only take room; the next run looks again.


def is_day(key):
    """A session that lives the user's day (project_day): it is no job of the plan and changes nothing of the product."""
    return key.startswith("@") and key != SETUP


def leave_work(repo, state, key, native):
    """Remember what a dropped goal has changed: nobody approved it, so it stays on record until a reviewer has seen it."""
    if native.get("review_snapshot"):  # A goal of an older engine has none.
        state.setdefault("onaysiz", {})[native["goal_id"] if is_day(key) else key] = [
            native["review_snapshot"], native.get("rest_snapshot") or rest(repo, native), native["goal_id"],
            native["review_base_commit"]]


def left_work(state, key):
    """The dropped work a new goal takes over: its own, and for a job of the plan also what no job still to come will take."""
    plan, done = state["plan"], state["done"]
    return [] if is_day(key) else [name for name in state.get("onaysiz", {}) if name == key or key in plan and name != SETUP
                                   and (name not in plan or name in done)]


def seen(state, job):
    """A reviewer has accepted this goal, and with it the dropped work it had taken over."""
    for name in job.get("devraldi", []):
        state["onaysiz"].pop(name, None)


def tree(repo, commit):
    return git(repo, "rev-parse", commit + "^{tree}")


def look(path):
    if not path.is_file():
        return None
    info = path.stat()
    return [info.st_size, sha_file(path) if info.st_size <= HASHED else info.st_mtime_ns]


def unsaved(repo):
    """The files the snapshots leave out (ignored, secret, or of a repository inside this one), with what they say now, and
    the folders of tools, whose files are not looked at."""
    names = [*listed(repo, "--others", "--ignored", "--exclude-standard", "--directory"),
             *(name for name in listed(repo, "--cached", "--others", "--exclude-standard") if secret(name) or (repo / name).is_dir())]
    files, remade = {}, set()
    for name in names:
        top = repo / name
        if name.startswith(".engineering-submissions/"):
            continue  # The engine's own notes, not the owner's work.
        if REMADE.intersection(Path(name).parts):
            remade.add(name)
        elif top.is_file():
            files[name] = look(top)
        for place, folders, inside in os.walk(top) if top.is_dir() and name not in remade else ():
            remade |= {(Path(place) / folder).relative_to(repo).as_posix() + "/" for folder in folders if folder in REMADE}
            folders[:] = [folder for folder in folders if folder not in REMADE]
            files.update({path.relative_to(repo).as_posix(): look(path) for path in (Path(place) / file for file in inside) if path.is_file()})
    files.pop(CHECKS, None)
    files.pop(project_map.PATH, None)  # The engine makes it anew for every session.
    return files, sorted(remade)


def not_restored(repo, mark):
    """The files that changed since the update began and that going back cannot bring back, by what happened to them."""
    before, saved, found = mark["disarida"], entries(repo, mark["eski"]), {}
    for name in sorted({*before, *unsaved(repo)[0]}):
        if name not in saved and (current := look(repo / name)) != before.get(name):
            found.setdefault("silindi" if current is None else "değişti" if name in before else "eklendi", []).append(name)
    return found


def unowned(repo, mark, new):
    """Files that changed during the update although they belong to no job and are not the engine's: perhaps the owner's work."""
    old, new = entries(repo, mark["eski"]), entries(repo, new)
    own = [QUEUE, CHECKS, PLAN, MAP, *(folder + "/" for folder in (JOBS, QUESTIONS, MADE, ARCHIVE, FEEDBACK_FOLDER, IMPORTED_DECISIONS))]
    try:
        record = registry(repo)
        rows = {row["id"]: row for row in record["sira"]}
        own += [name.casefold() for name in (
            *(row["path"] for row in record["kararlar"]), *(name for pair in comparison(repo)[0] for name in pair[:2]),
            *(name for key in rows for name in writable(record["kayitlar"], key, rows)))]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass  # A plan left half written names no owner; then every file is told, and none is passed over.
    own = {name.casefold() for name in own}
    return sorted(name for name in {*old, *new} if old.get(name) != new.get(name) and not belongs(name, own))


def told(names, kind="", folder=""):
    """The files by name; a crowded folder as one, so that it does not hide the single files beside it."""
    inside, lines = {}, []
    for name in names:
        first, slash, _ = name[len(folder):].partition("/")
        inside.setdefault(folder + first + slash, []).append(name)
    if folder and len(inside) > FEW:
        return [f"{folder} ({len(names)} dosya{', ' + kind if kind else ''})"]
    for name, group in sorted(inside.items()):
        lines += (told(group, kind, name) if len(group) > FEW else [item + (f" ({kind})" if kind else "") for item in sorted(group)])
    return lines


def names_in(names):
    return ", ".join(told(names) if not isinstance(names, dict) else [line for kind, group in names.items() for line in told(group, kind)])


def section(repo):
    return sections(read(repo, PLAN)).get(COMPARISON, "") if path_in(repo, PLAN).is_file() else ""


def open_update(root, repo, state):
    """A reaction to a finished product opens an update; a reaction to the comparison goes on with the same one."""
    mark = state.get("guncelleme")
    if mark:
        mark["basla"] = owner_words.written(root, repo)  # What opened this turn asks for a change; it is no answer to it.
        if mark.pop("yeni", None):  # What the owner has already seen is no longer the new side.
            mark["zaman"] = time.time()
    elif (state.get("teslim_edildi") or state["release_version"] is not None) and not state["setup"]:
        files, remade = unsaved(repo)
        state["guncelleme"] = {"eski": keep(repo, now(repo)), "dal_ucu": goal.goal_base(repo), "zaman": time.time(),
                               "bolum": section(repo), "disarida": files, "bakilmayan": remade, "basla": owner_words.written(root, repo),
                               "onay": policy_hash(root, repo), "anlatilan": owner_words.heard(root, repo), "durum": json.loads(json.dumps(state))}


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
        raise ValueError(f"{PLAN}: {COMPARISON} bölümü önceki güncellemeden aynen kalmış. Onu bu güncelleme için yeniden yaz.")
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


def present(root, repo, state):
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
        mark.update(yeni=keep(repo, current), gosterildi=owner_words.written(root, repo))
    return PAGE


def waiting(state):
    return bool((state.get("guncelleme") or {}).get("yeni")) and not state["setup"] and state["release_version"] is not None


def checks_gap(root, repo, state, new):
    """Why the approval of the checks could not go back with their file, and what to do; empty when it can.

    The engine takes back only an approval it gave itself, and only to the one it had given before."""
    mark, managed = state["guncelleme"], state["guncelleme"]["durum"]["managed_policy"]
    old, approved = entries(repo, mark["eski"]).get(CHECKS), policy_hash(root, repo)
    if old == entries(repo, new).get(CHECKS) and managed == state["managed_policy"]:
        return ""
    digest = life.sha(run(repo, "cat-file", "blob", old[1]).replace(b"\r\n", b"\n")) if old else None
    if old and approved == digest:
        return ""
    if managed and approved and approved in (managed, state["managed_policy"], (state["approval_pending"] or {}).get("policy_sha256")):
        return ""
    why = ("kontroller güncelleme sırasında motorun dışında onaylanmış" if managed else
           f"{CHECKS} güncellemede değişmiş ve bu projede onayını motor yönetmiyor")
    return (f"{why}. Önce kullanıcıya sor, kendin onaylama. Eski dosya güncellemeden önce "
            + ("onaylıydı" if digest and digest == mark["onay"] else "de onaysızdı, bunu ona söyle")
            + f"; isterse onu geri koy (içeriği: `git show {KEEP}{mark['eski']}:{CHECKS}`), "
            f'`python "{(RUNTIME / "lifecycle.py").as_posix()}" enable --approve-checks` ile onayla, sonra rollback komutunu çalıştır.')


def summary(root, repo, state):
    """What the owner looks at, the one question and the command of each answer; empty when no update waits."""
    if not waiting(state):
        return ""
    pairs, reason = compared(repo)
    shown = [f"- {given}: {old} | {new}" for old, new, given in pairs] or [f"Karşılaştırma yok, nedeni: {reason}"]
    lost, others = not_restored(repo, state["guncelleme"]), unowned(repo, state["guncelleme"], state["guncelleme"]["yeni"])
    gap = checks_gap(root, repo, state, state["guncelleme"]["yeni"])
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
        f"- eskiye dön: şimdi çalışmaz; {gap}" if gap else f'- eskiye dön: {engine} rollback --answer "<son mesajının tamamı, aynen>"',
        "Cevabı onun yerine verme; o söylemeden eskiye dönme. Son mesajı kararı açıkça söylemiyorsa komutu çalıştırma, yeniden sor."])


def way_back(root, repo, state):
    """An update that is not finished can be taken back too, and what of the owner's own would go with it; empty when none is open."""
    if not state.get("guncelleme") or waiting(state):
        return ""
    try:
        current = now(repo)
        gap, others = checks_gap(root, repo, state, current), unowned(repo, state["guncelleme"], current)
        lost = not_restored(repo, state["guncelleme"])
    except (OSError, ValueError) as exc:  # The state of the run is told all the same.
        return f"Güncelleme bitmeden de geri alınabilir, ama proje dosyaları şu an okunamadı: {exc}"
    if gap:
        return f"Güncelleme bitmeden de geri alınabilir, ama şimdi çalışmaz; {gap}"
    return "\n".join([
        "Kullanıcı isterse güncelleme bitmeden de tamamı geri alınır; yalnız o söylerse: "
        f'python "{(RUNTIME / "project.py").as_posix()}" rollback --answer "<son mesajının tamamı, aynen>". '
        "Yarım kalan oturumun kapandığından eminsen --confirm-idle ekle.",
        *([f"Önce ona söyle, hiçbir işin dosyası olmayan şu değişiklikler de geri alınır: {names_in(others)}."] if others else []),
        *([f"Şunlar ise geri gelmez, motor bunları saklamaz: {names_in(lost)}."] if lost else [])])


def awaited(state):
    if not waiting(state):
        raise ValueError("Kullanıcının cevabını bekleyen bir güncelleme yok.")
    return state["guncelleme"]


def accept(root, repo, state, answer, store):
    mark = awaited(state)
    refuse_half_way(state)
    if tree(repo, now(repo)) != tree(repo, mark["yeni"]):
        raise ValueError("Karşılaştırma gösterildikten sonra proje dosyaları değişti. run ile sürdür; kullanıcı güncel hâline baksın.")
    said = owner_words.decided(root, repo, answer, mark["gosterildi"], shown=True)
    owner_words.owe_round(root, repo, state["release_version"])  # Missing when the engine died right after the page.
    owner_words.close(root, repo, said)
    del state["guncelleme"]
    state["last"] = {"status": "ready", "reason": ""}
    store(root, repo, state)


def refuse_half_way(state):
    if (state.get("guncelleme") or {}).get("geri_aliniyor"):
        raise ValueError("Eskiye dönüş yarım kaldı. Önce onu bitir: aynı rollback komutunu yeniden çalıştır.")


def one_spelling(old, new):
    """Windows knows a file in any letters: the new state in the names of the old one, and which names those stand for."""
    if os.name != "nt":
        return new, {}
    spelled = {name.casefold(): name for name in old}
    respelled = {spelled[name.casefold()]: name for name in new if name not in old and name.casefold() in spelled}
    return {**{name: row for name, row in new.items() if name not in respelled.values()},
            **{name: new[other] for name, other in respelled.items()}}, respelled


def to_restore(repo, mark):
    """The files that still have to go back, and what they said; refuses before anything is touched.

    A file is deleted or written over only if its very bytes are kept in the new snapshot, and only if it was not already
    lying there, unsaved, when the update began."""
    old = entries(repo, mark["eski"])
    new, _ = one_spelling(old, entries(repo, mark["yeni"]))
    current = on_disk(repo, {*old, *new})
    todo = {name: old.get(name) for name in {*old, *new} if current.get(name) != old.get(name)}
    foreign = {name for name in todo if name in current and current[name] != new.get(name)}
    unkept = {name for name in todo if name in current and (name in mark["disarida"] or any(
        name.startswith(folder) for folder in mark["bakilmayan"]))}
    half = mark.get("geri_aliniyor")
    if not half:  # Halfway back, the old .gitignore may show files the update had hidden; they stay.
        known = {name.casefold() for name in (*old, *new)}
        foreign |= {name for name in listed(repo, "--cached", "--others", "--exclude-standard")
                    if name.casefold() not in known and not secret(name) and (repo / name).is_file()}
    stopped = "Eskiye dönüş yarım kaldı" if half else "Geri alma başlamadı"
    if foreign:
        raise ValueError(f"{stopped}; sonradan değişen ve hiçbir yerde saklanmayan dosya var: "
                         f"{names_in(foreign)}. Kullanıcının verisi olabilir: proje klasörünün dışına taşı, sonra aynı komutu yinele.")
    if unkept:
        raise ValueError(f"{stopped}; güncellemeden önce Git'in yok saydığı, güncellemeyle izlenmeye başlanan dosya silinecekti: "
                         f"{names_in(unkept)}. Proje klasörünün dışına taşı, aynı komutu yinele, sonra geri koy.")
    return todo


def reason(path, exc):
    if path.is_dir():
        return "yerinde boş olmayan bir klasör var"
    if isinstance(exc, (FileExistsError, NotADirectoryError)):
        return "klasörünün yerinde bir dosya var"
    if path.exists() and not os.access(path, os.W_OK):
        return "salt okunur"
    return "başka bir programda açık olabilir" if isinstance(exc, PermissionError) else exc.strerror or str(exc)


def put_back(repo, todo, respelled):
    """Every file that can go back does; one that cannot is named with the reason, and the same command goes on with it."""
    failed = []
    for name, row in sorted(todo.items(), key=lambda item: item[1] is not None):  # Deletions make room first.
        path = file_in(repo, name)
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
                if path.is_dir() and not any(path.iterdir()):
                    path.rmdir()
                os.replace(whole, path)
        except OSError as exc:
            failed.append(f"{name} ({reason(path, exc)})")
    for name, other in respelled.items():
        try:
            if (repo / other).is_file():
                os.rename(repo / other, repo / name)
        except OSError as exc:
            failed.append(f"{name} ({reason(repo / name, exc)})")
    if failed:
        raise ValueError(f"Eskiye dönüş yarım kaldı. Şu dosyalar değiştirilemedi: {', '.join(failed)}. "
                         "Nedenini giderip aynı rollback komutunu yeniden çalıştır; kaldığı yerden sürer.")


def left_session(root, repo, state, confirm_idle):
    """The job or planning goal an unfinished update leaves behind, closed for good; refuses while it may still be writing."""
    if not goal.state_path(root, repo).exists():
        return None
    native = goal.load(root, repo)
    if native["status"] in goal.TERMINAL:
        return None
    if native["goal_id"] not in [job["goal_id"] for job in state["jobs"].values()]:
        raise ValueError("Başka bir Goal Engine hedefi çalışıyor. Önce onu güvenli biçimde kapat; geri alma başlamadı.")
    try:
        goal.recover(native, confirm_idle)
    except ValueError as exc:
        raise ValueError("Yarım kalan oturum hâlâ dosya yazıyor olabilir; geri alma başlamadı. Kapandığından emin olunca aynı komutu "
                         "--confirm-idle ekleyerek yinele.") from exc
    native["status"] = "abandoned"
    return native


def roll_back(root, repo, state, answer, store, confirm_idle=False):
    """Undo the whole update, finished or not: the files, the owner's decisions with their archive, and the engine's record.

    Returns what the owner is told."""
    mark = state.get("guncelleme")
    if not mark:
        raise ValueError("Geri alınacak bir güncelleme yok.")
    if goal.goal_base(repo) != mark["dal_ucu"]:
        born = mark["dal_ucu"] != NO_BASE_COMMIT
        added = git(repo, "log", "--oneline", "-20", f"{mark['dal_ucu']}..HEAD" if born else "HEAD").replace("\n", "; ")
        raise ValueError(f"Güncelleme başladıktan sonra dal değişmiş; geri alma başlamadı. Dala giren commit'ler: {added or 'yok, dal ucu geriye alınmış'}. "
                         "Bunlar yayınlanmadıysa ve kullanıcı isterse `git " + (f"reset --soft {mark['dal_ucu']}" if born else "update-ref -d HEAD")
                         + "` dal ucunu dosyalara dokunmadan geri alır; sonra aynı rollback komutunu yinele. Yayınlandıysa bunu yapma, "
                         f"kullanıcıya sor. Eski dosyalar {KEEP}{mark['eski']} altında duruyor.")
    session = left_session(root, repo, state, confirm_idle)
    if not mark.get("geri_aliniyor"):  # The owner has already decided about one that broke off.
        shown = waiting(state)
        mark["soz"] = owner_words.decided(root, repo, answer, mark["gosterildi" if shown else "basla"], shown=shown)
        if not shown:
            mark["yeni"] = now(repo)  # Nobody was shown this state, so all of it is kept as it was left.
    old, new, before = mark["eski"], mark["yeni"], mark["durum"]
    if gap := checks_gap(root, repo, state, new):
        raise ValueError(f"Geri alma başlamadı; {gap}")
    todo = to_restore(repo, mark)
    if not mark.get("geri_aliniyor"):
        keep(repo, new)
        # Said while the plan of the update is still there to tell whose files they are.
        mark.update(geri_aliniyor=True, geri_gelmeyen=not_restored(repo, mark), sahipsiz=unowned(repo, mark, new))
        store(root, repo, state)
    if session:
        goal.store(root, repo, session)
    put_back(repo, todo, one_spelling(entries(repo, old), entries(repo, new))[1])
    if left := to_restore(repo, mark):
        raise ValueError(f"Dosyalar eski hâliyle eşleşmiyor: {names_in([*left])}. Eski hâl {KEEP}{old} altında duruyor; aynı komutu yinele.")
    managed = before["managed_policy"]
    given = (state["managed_policy"], (state["approval_pending"] or {}).get("policy_sha256"))
    if managed and (approved := policy_hash(root, repo)) and approved in given:  # One that was taken away stays away.
        # What the engine approved during the update ends with it, even if the old file happens to say the same; an approval
        # the owner gave by hand stays. A file that was already wrong before is not approved by this: run refuses it.
        life.save(life.policy_path(root, repo), {"project": str(repo), "checks_sha256": managed})
    unapproved = bool(managed) and config_hash(repo) != policy_hash(root, repo)
    owner_words.answered(root, repo, before["release_version"], mark["soz"], mark.get("anlatilan"))
    store(root, repo, {**before, **{key: state[key] for key in KEPT if key in state}})
    lost, others = mark["geri_gelmeyen"], mark["sahipsiz"]
    secrets = sorted(name for group in lost.values() for name in group if secret(name))
    return "\n".join([
        "Motorun sakladığı dosyalar ve kayıtlar güncellemeden önceki hâline döndü" + (", ama her şey değil." if lost else "."),
        *([f"Şunlar geri alınmadı; motor bunları saklamaz, bugünkü hâlleriyle duruyor: {names_in(lost)}."] if lost else []),
        *(["Gizli sayılan dosyalar geri gelmediği için ürün yarı eski yarı yeni kalmış olabilir; bu dosyaları kendin kontrol et: "
           + ", ".join(secrets) + "."] if secrets else []),
        *([f"{CHECKS} güncellemeden önce de onaysızdı; run onu reddeder. Onaylı içeriğini geri koy ya da değişikliği kullanıcıya sor."]
          if unapproved else []),
        *([f"Hiçbir işin dosyası olmayan şu değişiklikler de geri alındı, kullanıcının kendi değişikliği olabilir: {names_in(others)}. "
           "Yeni hâlleri silinmedi, yeri aşağıda."] if others else []),
        f"Geri alınan hâl silinmedi: {KEEP}{new}"])
