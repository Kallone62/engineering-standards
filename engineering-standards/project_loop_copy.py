"""The worker's own copy of the product, and the only way from it back into the product.

The copy is a clone outside the product's folder. It holds what Git follows and nothing else: no data, no secrets, and no
way to push. Only the difference of its files is looked at; whatever else a worker does in there goes away with it.
"""
from contextlib import contextmanager
import errno
import json
import locale
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import shutil
import stat
import sys
import tempfile
from urllib.parse import unquote

import goal
import lifecycle as life
import observations
from project_loop_git import commit, dirty, git, head, listed, packed, parts, stop, sync
from project_plan import path_in, sha_file
from project_policy import CHECKS
from project_runtime import journal_path, store
from project_workers import is_private

NAME = re.compile(r"(urun-\d+|yedek-[0-9a-f]+|fark-\w+)")
OWN_STATE = ("dongu", "donguler", "kopyalar", "publish", "approval_pending")  # The product's, not the copy's.

JUNCTION = 0xA0000003  # IO_REPARSE_TAG_MOUNT_POINT; the stat module names it on Windows only.


def linked(path):
    """A symbolic link or a Windows junction: what lies behind it is somewhere else."""
    if os.path.islink(path):
        return True
    try:  # os.path.isjunction came with Python 3.12; the tag itself is older.
        return getattr(os.lstat(path), "st_reparse_tag", 0) == JUNCTION
    except (OSError, ValueError):
        return False


def area(root, repo):
    folder = life.state_dir(root) / "hazirlama" / life.sha(os.fsencode(str(repo)))[:12]
    folder.mkdir(parents=True, exist_ok=True)
    return folder.resolve()


def delete(root, repo, place):
    """Delete a folder this engine made in its own area; anything else is refused."""
    place = Path(place)
    if place.parent != area(root, repo) or not NAME.fullmatch(place.name) or linked(place):
        raise ValueError(f"Motorun kurduğu klasör olmayan bir yer silinmez: {place}")

    def writable(function, path, _):  # Git writes its own files read-only.
        os.chmod(path, stat.S_IWRITE)
        function(path)
    try:
        if place.exists():
            shutil.rmtree(place, onerror=writable)
    except OSError:
        return False
    return True


def discard(root, repo, place):
    """Delete a copy, with the engine's records about it. False when a program still holds it."""
    place = Path(place)
    if not delete(root, repo, place):
        return False
    active = goal.state_path(root, place)
    for path in (life.policy_path(root, place), journal_path(root, place), active, active.with_suffix(".pause")):
        path.unlink(missing_ok=True)
    return True


def clean(root, repo):
    """Working folders left by an engine that was killed, and places of kept content the user has emptied."""
    for place in area(root, repo).glob("fark-*"):
        delete(root, repo, place)
    for folder, _, _ in os.walk(area(root, repo) / "saklanan", topdown=False):
        if not os.listdir(folder):
            os.rmdir(folder)


def clone(root, repo, place):
    """A copy of the last commit and what led to it. It shares nothing with the product, holds nothing the user has set
    aside, and does not know where it came from."""
    ends = git(repo, "config", "--get", "core.autocrlf", accept=(0, 1)).strip()
    git(place.parent, "clone", "--quiet", "--no-local", "--single-branch", "--no-tags", "-c", "core.longpaths=true",
        *(("-c", "core.autocrlf=" + ends) if ends else ()), str(repo), str(place))
    git(place, "remote", "remove", "origin")
    shutil.rmtree(place / ".git/logs", ignore_errors=True)
    (place / ".git/FETCH_HEAD").unlink(missing_ok=True)
    rules = (repo / git(repo, "rev-parse", "--git-path", "info/exclude").strip())
    if rules.is_file():
        (place / ".git/info").mkdir(exist_ok=True)
        shutil.copyfile(rules, place / ".git/info/exclude")


def unnamed(repo, place):
    """Let what the product's checks said in the copy name the copy wherever it named the product."""
    drive, *folders = repo.as_posix().split("/")
    drive = f"(?:{drive}|/{drive[0]})" if drive.endswith(":") else re.escape(drive)
    form = r"[\\/]+".join([drive, *map(re.escape, folders)])
    for path in (place / ".engineering-submissions").glob("kontrol-*.txt"):
        text = path.read_bytes()
        for code in {"utf-8", locale.getpreferredencoding(False)}:
            text = re.sub(form.encode(code, "replace"), lambda _: place.as_posix().encode(code, "replace"), text, flags=re.IGNORECASE)
        path.write_bytes(text)


def set_apart(place, reason, label):
    """Keep the outputs a reason names from the next run of the same check, which would replace them."""
    def own(found):
        name = f"{found[0][:-4]}-{life.sha(label.encode())[:8]}.txt"
        if not (place / found[0]).is_file():
            return found[0]
        shutil.copyfile(place / found[0], place / name)
        return name
    return observations.OUTPUT.sub(own, reason)


def outputs(places, reasons):
    """The outputs these reasons name, from the copies that are about to go."""
    names = {name for reason in reasons for name in observations.OUTPUT.findall(reason)}
    return {name: (Path(place) / name).read_bytes() for place in places for name in names if (Path(place) / name).is_file()}


def hand_on(place, held):
    for name, text in held.items():
        (place / name).parent.mkdir(exist_ok=True)
        (place / name).write_bytes(text)


@contextmanager
def unseen(repo):
    """The surroundings of a session that is not to be told where the product is."""
    posix = repo.as_posix().casefold()
    forms = {posix, *(["/" + posix[0] + posix[2:]] if posix[1:2] == ":" else [])}

    def tells(text):
        text = re.sub("/+", "/", unquote(text).replace("\\", "/")).casefold()
        return any(form in text for form in forms)
    before = dict(os.environ)
    for name, value in before.items():
        kept = [part for part in value.split(os.pathsep) if not tells(part)]
        if name.upper() in ("PWD", "OLDPWD") or not kept:
            del os.environ[name]
        elif len(kept) < len(value.split(os.pathsep)):
            os.environ[name] = os.pathsep.join(kept)
    try:
        yield
    finally:
        for name, value in before.items():
            os.environ[name] = value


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
        sync(place, [CHECKS])
    life.enable(root, place, approve=True)
    own = {**{key: value for key, value in state.items() if key not in OWN_STATE}, "project": str(place), "jobs": {}, "approvals": [],
           "publish": None, "approval_pending": None, "managed_policy": life.policy(root, place)["checks_sha256"]}
    store(root, place, own)
    return own


def tree(repo, commit_):
    """The files of a commit: name to mode and content."""
    rows = (row.partition("\t") for row in parts(git(repo, "ls-tree", "-r", "-z", commit_)))
    return {name: (told.split()[0], told.split()[2]) for told, _, name in rows}


def difference(repo, base, place):
    """What the files of the copy say otherwise than this commit of the product: rows of (name, new mode, old content), and
    the followed files that a new rule of the correction ignores. Git goes on following those.

    Git compares them with the product's settings and an index of its own, so commits, branches and stashes of the copy do
    not count, and what it writes for that is thrown away again."""
    ignored = ("ls-files", "--cached", "--ignored", "--exclude-standard", "-z")
    with tempfile.TemporaryDirectory(dir=place.parent, prefix="fark-") as folder:
        objects = Path(folder) / "objects"
        objects.mkdir()
        env = {"GIT_DIR": git(repo, "rev-parse", "--absolute-git-dir").strip(), "GIT_WORK_TREE": str(place),
               "GIT_INDEX_FILE": str(Path(folder) / "index"), "GIT_OBJECT_DIRECTORY": str(objects),
               "GIT_ALTERNATE_OBJECT_DIRECTORIES": str((repo / git(repo, "rev-parse", "--git-path", "objects").strip()).resolve())}
        git(place, "read-tree", base, env=env)
        git(place, "add", "-A", env=env)
        raw = parts(git(place, "diff-index", "--cached", "-z", "--no-renames", "--raw", base, env=env))
        followed = {*parts(git(place, *ignored, env=env))} - {*parts(git(repo, *ignored))}
    held = tree(repo, base)
    rows = {name: (name, told.split(" ")[1], held[name][1] if name in held else "") for told, name in zip(raw[::2], raw[1::2])}
    for name, mode in marks(repo, place).items():
        if name in rows and rows[name][1].startswith("100"):
            rows[name] = (name, mode, rows[name][2])
        elif name in held and name not in rows and held[name][0] != mode:
            rows[name] = (name, mode, held[name][1])
    # The engine's own files are no part of a correction.
    return [row for name, row in sorted(rows.items()) if not name.startswith(".engineering-submissions/") and name != CHECKS], sorted(followed & held.keys())


def marks(repo, place):
    """Which files the worker marked as programs, where the file system itself has no such mark."""
    if git(repo, "config", "--get", "core.fileMode", accept=(0, 1)).strip() != "false":
        return {}
    try:
        rows = parts(git(place, "ls-files", "--stage", "-z"))
    except ValueError:
        return {}  # The worker's own Git may be in any state.
    return {row.partition("\t")[2]: row.split()[0] for row in rows if row.startswith("100")}


def above(name):
    return [folder.as_posix() for folder in PurePosixPath(name).parents][:-1]


def sort(repo, place, rows):
    """Which rows may enter the product, and why the others may not."""
    refused, gone = {}, {name for name, mode, _ in rows if mode == "000000"}
    for name, mode, old in rows:
        if any(part.casefold() == ".git" for part in name.split("/")):
            refused[name] = "sürüm kaydının iç dosyası"
        elif is_private(name):
            refused[name] = "gizli dosya"
        elif mode not in ("100644", "100755", "000000") or linked(place / name):
            refused[name] = "bağ ya da iç içe proje"
        elif any(linked(base / folder) for base in (repo, place) for folder in above(name)):
            refused[name] = "başka bir yere bağlı klasörün içinde"
        elif not old and (repo / name).is_dir() and any(
                (Path(folder) / file).relative_to(repo).as_posix() not in gone for folder, _, files in os.walk(repo / name) for file in files):
            refused[name] = "aynı adlı klasörde başka dosyaların var"
    if new := [name for name, _, old in rows if not old and name not in refused]:
        for name in parts(git(repo, "check-ignore", "--stdin", "-z", given=packed(new), accept=(0, 1))):
            refused[name] = "projende sürüm kaydına alınmayan bir yer"
    return [row for row in rows if row[0] not in refused], refused


def loosened(repo, place, rows):
    """The ignore rules a correction takes away or turns round. New ones may be added; the old ones keep their order."""
    def rules(text):
        return [line.strip() for line in text.splitlines() if line.strip() and not line.startswith("#")]
    found = []
    for name, mode, old in rows:
        if PurePosixPath(name).name == ".gitignore":
            before = rules(git(repo, "cat-file", "blob", old)) if old else []
            after = rules((place / name).read_text(encoding="utf-8", errors="surrogateescape")) if mode != "000000" else []
            left = iter(after)
            if not all(rule in left for rule in before) or sum(rule.startswith("!") for rule in after) > sum(rule.startswith("!") for rule in before):
                found.append(name)
    return found


def changed_by_user(repo, base, rows):
    """The files of these rows that the product no longer holds as the copy began with them."""
    gone = {name for name, mode, _ in rows if mode == "000000"}
    found = {name for name, _, old in rows if not old and os.path.lexists(repo / name) and not (repo / name).is_dir()}
    found |= {folder for name, _, _ in rows for folder in above(name) if (repo / folder).is_file() and folder not in gone}
    found |= {name for name, _, old in rows if old and not (repo / name).is_file()}
    there = [(name, old) for name, _, old in rows if old and name not in found]
    # The same content may lie there with other line ends, or be kept in Git with them.
    for options in ((), ("--no-filters",)):
        there = [(name, old) for name, old in there if git(repo, "hash-object", *options, "--", name).strip() != old]
    found |= {name for name, _ in there}
    found |= {name for name, _, _ in rows} & {*parts(git(repo, "diff", "--cached", "--name-only", "--no-renames", "-z", base))}
    return sorted(found)


def digest(path):
    return sha_file(path) if path.is_file() else None


def blobs(repo, name, path):
    """What Git would call this content as the file of this name: with the project's line ends, and byte for byte."""
    return [git(repo, "hash-object", option, "--", str(path)).strip() for option in ("--path=" + name, "--no-filters")]


def plan(root, repo, place, rows, message):
    """What is about to be written, noted before the first file changes: old and new content, and the folders that come with it."""
    token = secrets.token_hex(6)
    folders = {folder for name, mode, _ in rows if mode != "000000" for folder in above(name) if not (repo / folder).is_dir()}
    return {"uc": head(repo), "ileti": message, "isaret": token, "yedek": str(area(root, repo) / f"yedek-{token}"), "agac": "",
            "kaydedildi": "", "klasorler": sorted(folders, reverse=True),
            "bit": {name: mode for name, mode, _ in rows if mode.startswith("100")},
            "dosyalar": {name: [digest(repo / name), None if mode == "000000" else digest(place / name)]
                         for name, mode, _ in rows},
            "denenen": {name: [None] if mode == "000000" else blobs(repo, name, place / name) for name, mode, _ in rows}}


def backup(root, repo, told):
    kept = Path(told["yedek"])
    if kept.parent != area(root, repo) or not NAME.fullmatch(kept.name) or linked(kept):
        raise ValueError(f"Motorun kurduğu klasör olmayan bir yer yedek sayılmaz: {kept}")
    return kept


def put(source, target, told):
    """Bring a file to its place whole or not at all."""
    target.parent.mkdir(parents=True, exist_ok=True)
    passing = target.with_name("." + told["isaret"])
    try:
        shutil.copy2(source, passing)
        os.replace(passing, target)
    finally:
        passing.unlink(missing_ok=True)


def write(root, repo, place, told):
    """Put the correction into the product: first what goes, with the folders it leaves empty, then what comes."""
    kept = backup(root, repo, told)
    for name, (old, _) in told["dosyalar"].items():
        if old:
            (kept / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(repo / name, kept / name)
    for name, (old, new) in told["dosyalar"].items():
        if new is None:
            (repo / name).unlink(missing_ok=True)
            for folder in above(name):
                try:
                    (repo / folder).rmdir()
                except OSError:
                    break  # Something else is in it.
    for name, (_, new) in told["dosyalar"].items():
        if new is not None:
            put(place / name, repo / name, told)
            if os.name != "nt":
                (repo / name).chmod(0o755 if told["bit"].get(name) == "100755" else 0o644)


def aside(root, repo, told):
    return area(root, repo) / "saklanan" / told["isaret"]


def set_aside(root, repo, told, names):
    """Keep what these files say now where nobody deletes it: it may be the user's."""
    kept, names = aside(root, repo, told), [name for name in names if (repo / name).is_file()]
    while any((kept / name).exists() for name in names):
        kept = kept.with_name(kept.name + "-")  # What was kept before stays.
    for name in names:
        (kept / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(repo / name, kept / name)
    return {name: str(kept / name) for name in names}


def strange(repo, told):
    """The files that say something neither the product nor the correction said: somebody wrote them meanwhile."""
    return [name for name, known in told["dosyalar"].items() if digest(repo / name) not in known]


def why(exc):
    """What the operating system refused, in plain words."""
    if isinstance(exc, PermissionError):
        return "başka bir programda açık ya da yazmaya kapalı"
    return "diskte yer yok" if exc.errno == errno.ENOSPC else str(exc)


def restore(root, repo, told, leave=()):
    """Put back what `write` changed, without Git. Returns why a file could not be put back, by name.

    The backup stays as long as one file is missing."""
    kept, failed = backup(root, repo, told), {}
    files = {name: old for name, (old, _) in told["dosyalar"].items() if name not in leave}

    def tried(name, step):
        try:
            step()
        except OSError as exc:
            failed[name] = why(exc)
    for folder in {(repo / name).parent for name in files}:
        tried(folder.name, lambda folder=folder: (folder / ("." + told["isaret"])).unlink(missing_ok=True) if folder.is_dir() else None)
    for name, old in files.items():
        if old is None and (repo / name).is_file():
            tried(name, (repo / name).unlink)
    for folder in told["klasorler"]:
        try:
            (repo / folder).rmdir()
        except OSError:
            pass  # Not empty, or never made.
    for name, old in files.items():
        if old and digest(repo / name) != old:
            tried(name, lambda name=name: put(kept / name, repo / name, told))
    if not failed:
        delete(root, repo, kept)
    return failed


def half_done(repo, told):
    """The files of an unfinished delivery that do not say what they said before."""
    return [name for name, (old, _) in told["dosyalar"].items() if digest(repo / name) != old]


def made(repo, told):
    """The engine's commit of this delivery, found again after a cut: its message on the commit it was to follow."""
    for row in parts(git(repo, "log", "-z", "--format=%H%n%P%n%s", f"{told['uc']}..HEAD")):
        sha, parent, subject = row.split("\n", 2)
        if parent == told["uc"] and subject == told["ileti"]:
            return sha
    return ""


def committed(repo, told):
    """The files of the attempt that commits of the user have changed since: those they hold as they were tried, and those
    they hold as the user made them."""
    if head(repo) == told["uc"]:
        return [], []
    old, now = tree(repo, told["uc"]), tree(repo, "HEAD")
    changed = sorted(name for name in told["dosyalar"] if old.get(name) != now.get(name))
    along = [name for name in changed if now.get(name, ("", None))[1] in told["denenen"][name]]
    return along, [name for name in changed if name not in along]


def follow(repo, uc, names, env=None):
    """Let the user's index follow the commit in these files, where it still says what it said before. What the user has
    prepared since stays."""
    old, now = tree(repo, uc), {row.partition("\t")[2]: row.split()[1] for row in parts(git(repo, "ls-files", "--stage", "-z", env=env))}
    if stale := [name for name in names if now.get(name) == old.get(name, ("", None))[1]]:
        sync(repo, stale, env)


def dirty_after(repo, uc, names):
    """The files that would still differ from the last commit after `follow`; the user's index stays as it is."""
    with tempfile.TemporaryDirectory(prefix="fark-") as folder:
        env = {"GIT_INDEX_FILE": str(Path(folder) / "index")}
        shutil.copyfile(repo / git(repo, "rev-parse", "--git-path", "index").strip(), env["GIT_INDEX_FILE"])
        follow(repo, uc, names, env)
        return dirty(repo, env)


def otherwise(repo, told):
    """The files the commit holds otherwise than they were tried: a hook, or the user while it ran, put that in."""
    return parts(git(repo, "diff-tree", "-r", "--name-only", "--no-renames", "-z", told["agac"], told["kaydedildi"])) if told["agac"] else []


def follow_hook(root, repo, told):
    """What a hook left otherwise in the files than in the commit it let pass is set aside."""
    left = [name for name in parts(git(repo, "diff", "--name-only", "--no-renames", "-z")) if name in told["dosyalar"] and (repo / name).is_file()]
    kept = set_aside(root, repo, told, left)
    if left:
        git(repo, "checkout", "--quiet", "HEAD", names=left)
    return kept


def require_untouched(repo, base, rows):
    if touched := changed_by_user(repo, base, rows):
        raise Touched(touched, f"Düzeltme şu dosyalara yazacaktı ama bu arada sen de değiştirmişsin: {listed(touched)}. Dosyalarına dokunulmadı. "
                               "Kendi değişikliğini kaydet (commit et); düzeltme senin son hâlinin üstünde yeniden yapılır.")


class Touched(ValueError):
    """The user has changed files a correction needs; it starts again from what they made of them."""

    def __init__(self, names, text):
        super().__init__(str(stop(text)))
        self.names = names


class Altered(ValueError):
    """The commit holds something else than was tried; its findings say so themselves."""
