"""The worker's own copy of the product, and the only way from it back into the product.

The copy is a clone outside the product's folder. It holds what Git follows and nothing else: no data, no secrets, and no
way to push. Only the difference of its files is looked at; whatever else a worker does in there goes away with it.
"""
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile

import goal
import lifecycle as life
from project_loop_git import commit, dirty, git, head, listed, packed, parts, stop
from project_plan import path_in, sha_file
from project_policy import CHECKS
from project_runtime import journal_path, store
from write_guard import private

NAME = re.compile(r"urun-\d+")
OWN_STATE = ("dongu", "donguler", "kopyalar", "publish", "approval_pending")  # The product's, not the copy's.


def area(root, repo):
    folder = life.state_dir(root) / "hazirlama" / life.sha(os.fsencode(str(repo)))[:12]
    folder.mkdir(parents=True, exist_ok=True)
    return folder.resolve()


def discard(root, repo, place):
    """Delete a copy this engine made, with the engine's records about it. False when a program still holds it."""
    place = Path(place)
    if place.parent != area(root, repo) or not NAME.fullmatch(place.name) or place.is_symlink():
        raise ValueError(f"Motorun kurduğu kopya olmayan klasör silinmez: {place}")

    def writable(function, path, _):  # Git writes its own files read-only.
        os.chmod(path, stat.S_IWRITE)
        function(path)
    try:
        if place.exists():
            shutil.rmtree(place, onerror=writable)
    except OSError:
        return False
    active = goal.state_path(root, place)
    for path in (life.policy_path(root, place), journal_path(root, place), active, active.with_suffix(".pause")):
        path.unlink(missing_ok=True)
    return True


def clone(root, repo, place):
    """A copy of the last commit that shares nothing with the product and does not know where it is."""
    ends = git(repo, "config", "--get", "core.autocrlf", accept=(0, 1)).strip()
    git(place.parent, "clone", "--quiet", "--no-hardlinks", "-c", "core.longpaths=true", *(("-c", "core.autocrlf=" + ends) if ends else ()),
        str(repo), str(place))
    git(place, "remote", "remove", "origin")
    rules = (repo / git(repo, "rev-parse", "--git-path", "info/exclude").strip())
    if rules.is_file():
        (place / ".git/info").mkdir(exist_ok=True)
        shutil.copyfile(rules, place / ".git/info/exclude")


def approved(repo):
    return json.loads(path_in(repo, CHECKS).read_text(encoding="utf-8-sig"))["checks"]


def approve(root, repo, place, state, checks=None):
    """Make the copy a project the engine can work in, with the product's approved checks or only the named ones."""
    text = path_in(repo, CHECKS).read_text(encoding="utf-8-sig")
    if checks is not None:
        config = json.loads(text)
        kept = [check for check in config["checks"] if check["name"] in checks]
        # A goal needs a check; this one says no more than that the copy is there.
        text = json.dumps({**config, "checks": kept or [{"name": "Kopya hazır", "argv": [sys.executable, "-c", "pass"]}]}) + "\n"
    path = path_in(place, CHECKS)
    path.parent.mkdir(exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    if git(place, "status", "--porcelain", "--ignored", "--", CHECKS).strip():
        commit(place, "Kopya hazırlandı", [CHECKS])
    life.enable(root, place, approve=True)
    own = {**{key: value for key, value in state.items() if key not in OWN_STATE}, "project": str(place), "jobs": {}, "approvals": [],
           "publish": None, "approval_pending": None, "managed_policy": life.policy(root, place)["checks_sha256"]}
    store(root, place, own)
    return own


def difference(repo, base, place):
    """What the files of the copy say otherwise than this commit of the product: rows of (name, new mode, old content).

    Git compares them with the product's settings and an index of its own, so commits, branches and stashes of the copy do
    not count, and what it writes for that is thrown away again."""
    with tempfile.TemporaryDirectory(dir=place.parent, prefix="fark-") as folder:
        objects = Path(folder) / "objects"
        objects.mkdir()
        env = {"GIT_DIR": git(repo, "rev-parse", "--absolute-git-dir").strip(), "GIT_WORK_TREE": str(place),
               "GIT_INDEX_FILE": str(Path(folder) / "index"), "GIT_OBJECT_DIRECTORY": str(objects),
               "GIT_ALTERNATE_OBJECT_DIRECTORIES": str((repo / git(repo, "rev-parse", "--git-path", "objects").strip()).resolve())}
        git(place, "read-tree", base, env=env)
        git(place, "add", "-A", env=env)
        tree = git(place, "write-tree", env=env).strip()
        raw = parts(git(place, "diff-tree", "-r", "-z", "--no-renames", "--raw", base, tree, env=env))
    rows = []
    for told, name in zip(raw[::2], raw[1::2]):
        _, mode, old, _, _ = told.split(" ")
        if not name.startswith(".engineering-submissions/") and name != CHECKS:  # The engine's own.
            rows.append((name, mode, old if old.strip("0") else ""))
    return rows


def sort(repo, rows):
    """Which rows may enter the product, and why the others may not."""
    refused = {}
    for name, mode, _ in rows:
        if any(part.casefold() == ".git" for part in name.split("/")):
            refused[name] = "sürüm kaydının iç dosyası"
        elif private(name):
            refused[name] = "gizli dosya"
        elif mode not in ("100644", "100755", "000000"):
            refused[name] = "bağ ya da iç içe proje"
        elif not (repo / name).parent.resolve().is_relative_to(repo.resolve()):
            refused[name] = "proje klasörünün dışı"
    if new := [name for name, _, old in rows if not old and name not in refused]:
        for name in parts(git(repo, "check-ignore", "--no-index", "--stdin", "-z", given=packed(new), accept=(0, 1))):
            refused[name] = "projende sürüm kaydına alınmayan bir yer"
    return [row for row in rows if row[0] not in refused], refused


def changed_by_user(repo, base, rows):
    """The files of these rows that the product no longer holds as the copy began with them."""
    names = {name for name, _, _ in rows}
    found = {name for name, _, old in rows if not old and os.path.lexists(repo / name)}
    found |= {name for name, _, old in rows if old and not (repo / name).is_file()}
    there = [(name, old) for name, _, old in rows if old and name not in found]
    # The same content may lie there with other line ends, or be kept in Git with them.
    for options in ((), ("--no-filters",)):
        there = [(name, old) for name, old in there if git(repo, "hash-object", *options, "--", name).strip() != old]
    found |= {name for name, _ in there}
    found |= names & {*parts(git(repo, "diff", "--cached", "--name-only", "--no-renames", "-z", base))}
    # Git was told not to look at these, so a commit would leave the correction out.
    found |= names & {row[2:] for row in parts(git(repo, "ls-files", "-v", "-z")) if row[0].islower() or row[0] == "S"}
    return sorted(found)


def digest(path):
    return sha_file(path) if path.is_file() else None


def plan(repo, place, rows):
    """What is about to be written, noted before the first file changes: old and new content, and the folders that come with it."""
    folders = {folder.relative_to(repo).as_posix() for name, _, _ in rows for folder in (repo / name).parents
               if folder.is_relative_to(repo) and not folder.exists()}
    return {"uc": head(repo), "yedek": str(place.parent / "yedek"), "klasorler": sorted(folders, reverse=True),
            "dosyalar": {name: [digest(repo / name), None if mode == "000000" else digest(place / name)] for name, mode, _ in rows}}


def write(repo, place, told):
    kept = Path(told["yedek"])
    shutil.rmtree(kept, ignore_errors=True)
    for name, (old, _) in told["dosyalar"].items():
        if old:
            (kept / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(repo / name, kept / name)
    for name, (_, new) in told["dosyalar"].items():
        if new is None:
            (repo / name).unlink()
    for name, (_, new) in told["dosyalar"].items():
        if new is not None:
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(place / name, repo / name)


def restore(repo, told):
    """Put back what `write` changed. Returns the files somebody else has changed since; those stay as they are."""
    kept, left = Path(told["yedek"]), []
    now = {name: digest(repo / name) for name in told["dosyalar"]}
    for name, (old, new) in told["dosyalar"].items():
        if now[name] not in (old, new):
            left.append(name)
        elif now[name] != old and old is None:
            (repo / name).unlink()
    for name, (old, _) in told["dosyalar"].items():
        if old and name not in left and now[name] != old:
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(kept / name, repo / name)
    git(repo, "reset", "--quiet", accept=(0, 1, 128), names=[*told["dosyalar"]])
    for folder in told["klasorler"]:
        try:
            (repo / folder).rmdir()
        except OSError:
            pass  # Not empty, or never made.
    forget(told)
    return left


def forget(told):
    shutil.rmtree(told["yedek"], ignore_errors=True)


def committed(repo, told):
    """Whether these files are in the product's history already: the engine was cut off right after its commit."""
    return head(repo) != told["uc"] and all(digest(repo / name) == new for name, (_, new) in told["dosyalar"].items()) and not (
        {*told["dosyalar"]} & {*dirty(repo)})


def require_untouched(repo, base, rows):
    if touched := changed_by_user(repo, base, rows):
        error = stop(f"Düzeltme şu dosyaları değiştirecekti ama sen de değiştirmişsin: {listed(touched)}. Dosyalarına dokunulmadı. Kendi "
                     "değişikliğini kaydet (commit et); düzeltme senin son hâlinin üstünde yeniden yapılır.")
        error.touched = touched
        raise error
