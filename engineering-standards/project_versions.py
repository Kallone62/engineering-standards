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
from hook_runtime import configured_checks
import owner_words
from plan_files import COMPARISON, IMAGES, MADE, PLAN, comparison
from project_inputs import RUNTIME
from project_plan import path_in, registry
from project_policy import CHECKS, policy_hash
from project_repairs import pairs_of, produced
from project_review import unreviewed_jobs
from project_workers import capture_tree

PAGE = f"{MADE}/karsilastirma.html"
KEEP = "refs/project-engine/"
# What the owner chose, or what was used up, during the update does not go back with it.
KEPT = ("harness", "orchestrator", "workers", "review_mode", "research", "executables", "limitler", "remaining_seconds")
TEXT_LIMIT = 200_000


def git(repo, *args, **env):
    """The same settings as the snapshots, so that a file has one identity whatever its line ends."""
    done = subprocess.run(["git", "-C", str(repo), "-c", "core.autocrlf=false", "-c", "core.longpaths=true", *args],
                          env={**os.environ, **env}, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if done.returncode:
        raise ValueError(f"git {args[0]}: {done.stderr.strip() or done.stdout.strip()}")
    return done.stdout.strip()


def now(repo):
    """The files as they are at this moment, as a commit on no branch."""
    try:
        return capture_tree(repo)
    except subprocess.CalledProcessError as exc:
        raise ValueError(f"Projenin şu anki hâli Git ile okunamadı: {exc.stderr.strip()}") from exc


def keep(repo, commit):
    """Git throws away a commit that nothing names."""
    git(repo, "update-ref", KEEP + commit, commit)
    return commit


def tree(repo, commit):
    return git(repo, "rev-parse", commit + "^{tree}")


def blob(repo, commit, name):
    """The identity of a file in a commit; empty when the commit does not have it."""
    fields = git(repo, "--literal-pathspecs", "ls-tree", commit, "--", name).split()
    return fields[2] if fields else ""


def open_update(repo, state):
    """A reaction to a finished product opens an update; a reaction to the comparison goes on with the same one."""
    mark = state.get("guncelleme")
    if mark:
        if mark.pop("yeni", None):
            mark["zaman"] = time.time()  # What the owner has already seen is no longer the new side.
    elif (state.get("teslim_edildi") or state["release_version"] is not None) and not state["setup"]:
        state["guncelleme"] = {"eski": keep(repo, now(repo)), "dal_ucu": goal.goal_base(repo), "zaman": time.time(),
                               "durum": json.loads(json.dumps(state))}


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
            elif side == "eski" and (before := blob(repo, mark["eski"], name)) and before != git(repo, "hash-object", "--", name):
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


def page(repo, pairs, reason):
    body = "".join(f"<section><h2>Aynı girdi: {escape(given)}</h2><div>{side(repo, 'Eski', old)}{side(repo, 'Yeni', new)}</div></section>\n"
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
    path, text = path_in(repo, PAGE), page(repo, pairs, reason).encode("utf-8")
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
    unseen, engine = unreviewed_jobs(state), f'python "{(RUNTIME / "project.py").as_posix()}"'
    return "\n".join([
        "Güncelleme bitti, kullanıcının cevabını bekliyor. Cevap vermeden ürün hazır sayılmaz.",
        f"Eski ve yeni yan yana: {path_in(repo, PAGE)}", *shown,
        *([f"Bağımsız denetimden geçmedi: {', '.join(unseen)}."] if unseen else []), "",
        "Kullanıcıya sayfayı aç, neyin değiştiğini anlat ve tek soru sor: Bu güncellemenin tamamı tamam mı, olmadı mı, yoksa "
        "eskiye mi dönelim?",
        f'- tamam: {engine} accept --answer "<sözü, aynen>"',
        f"- olmadı: neyi beğenmediğini kendi sözüyle bir .md dosyasına yaz, {engine} revise --feedback <dosya>",
        f'- eskiye dön: {engine} rollback --answer "<sözü, aynen>"',
        "Cevabı onun yerine verme; o söylemeden eskiye dönme."])


def awaited(state):
    if not waiting(state):
        raise ValueError("Kullanıcının cevabını bekleyen bir güncelleme yok.")
    return state["guncelleme"]


def accept(root, repo, state, answer, store):
    mark = awaited(state)
    if tree(repo, now(repo)) != tree(repo, mark["yeni"]):
        raise ValueError("Karşılaştırma gösterildikten sonra proje dosyaları değişti. run ile sürdür; kullanıcı güncel hâline baksın.")
    owner_words.close_round(root, repo, answer)
    del state["guncelleme"]
    state["last"] = {"status": "ready", "reason": ""}
    store(root, repo, state)


def switch(repo, new, old):
    """Git itself changes the files from one commit to the other, and refuses if one of them is not as it expects.

    A temporary index is used, so the owner's own index, branch and history stay as they are."""
    with tempfile.TemporaryDirectory() as folder:
        try:
            for command in (("read-tree", new), ("update-index", "-q", "--refresh"), ("read-tree", "-m", "-u", new, old)):
                git(repo, *command, GIT_INDEX_FILE=str(Path(folder) / "index"))
        except ValueError as exc:
            raise ValueError(f"Eski hâle dönülemedi. {exc}. Güncellenmiş hâl {KEEP}{new} altında duruyor.") from exc
    if tree(repo, now(repo)) != tree(repo, old):
        raise ValueError(f"Dosyalar eski hâliyle eşleşmiyor. Eski hâl {KEEP}{old}, güncellenmiş hâl {KEEP}{new} altında duruyor.")


def roll_back(root, repo, state, answer, store):
    """Undo the whole update: the files, the owner's decisions with their archive, and the engine's record of them."""
    mark = awaited(state)
    old, new, before = mark["eski"], mark["yeni"], mark["durum"]
    if goal.goal_base(repo) != mark["dal_ucu"]:
        raise ValueError("Güncelleme başladıktan sonra dala motorun yapmadığı bir commit girmiş; geri alma başlamadı. Dosyaların "
                         f"eski hâli {KEEP}{old} altında duruyor.")
    current = now(repo)
    # Files that are back already belong to a rollback that broke off before its record was written.
    if tree(repo, current) not in (tree(repo, new), tree(repo, old)):
        raise ValueError("Karşılaştırmadan sonra kaydedilmemiş değişiklik var; geri alma başlamadı. Değişen: "
                         + ", ".join(filter(None, git(repo, "diff", "--name-only", "-z", new, current).split("\0"))))
    checks = blob(repo, old, CHECKS) != blob(repo, new, CHECKS)
    if checks != (before["managed_policy"] != state["managed_policy"]) or checks and not before["managed_policy"]:
        raise ValueError(f"Güncelleme sırasında {CHECKS} motorun dışında değişmiş; onaylı kontroller geri alınamaz, geri alma başlamadı.")
    owner_words.close_round(root, repo, answer)
    if tree(repo, current) != tree(repo, old):
        switch(repo, new, old)
    if checks and policy_hash(root, repo) != before["managed_policy"]:
        # These very checks were approved before the update. Their reviewer may have been updated since; run renews it.
        configured_checks(repo, before["managed_policy"])
        life.save(life.policy_path(root, repo), {"project": str(repo), "checks_sha256": before["managed_policy"]})
    store(root, repo, {**before, **{key: state[key] for key in KEPT if key in state}})
    return KEEP + new
