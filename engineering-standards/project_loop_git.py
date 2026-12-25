"""The finishing loop's own commits in the project's repository, and nothing else in it.

A commit of the loop is known by its last line. Only such commits are ever taken back, always with a new commit:
nothing is reset, stashed or removed from the history.
"""
import os
import subprocess

from project_plan import sha_file
from project_workers import IDENTITY

MARK, UNDONE = "Hazirlama-dongusu: ", "Geri-alinan: "


def git(repo, *args, names=None):
    """Names are given apart, each as it is spelled, so that any number of them fits."""
    given = [] if names is None else ["--pathspec-from-file=-", "--pathspec-file-nul"]
    done = subprocess.run(["git", "-C", str(repo), "-c", "core.longpaths=true", "-c", "core.fsmonitor=false", *(["--literal-pathspecs"] if given else []), *args, *given], env={**os.environ, **IDENTITY},
                          input="\0".join(names or ()).encode("utf-8", "surrogateescape"), capture_output=True, check=False)
    if done.returncode:
        raise ValueError(f"git {args[0]} başarısız: " + (done.stderr or done.stdout).decode("utf-8", "replace").strip()[:500])
    return done.stdout.decode("utf-8", "surrogateescape")


def head(repo):
    try:
        return git(repo, "rev-parse", "--verify", "HEAD").strip()
    except ValueError as exc:
        raise ValueError("Projede henüz commit yok; önce ürünü commit et.") from exc


def branch(repo):
    """The name of the branch; empty when none is checked out."""
    name = git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
    return "" if name == "HEAD" else name


def submodules(repo):
    return [row.partition("\t")[2] for row in git(repo, "ls-files", "--stage", "-z").split("\0") if row.startswith("160000 ")]


def dirty(repo):
    """Every file that differs from the last commit, with what it says now."""
    found = {}
    for entry in git(repo, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames").split("\0"):
        if entry:
            path = repo / entry[3:]
            try:
                found[entry[3:]] = sha_file(path) if path.is_file() and not path.is_symlink() else None
            except OSError:
                found[entry[3:]] = "bakilamadi"  # Another program holds it.
    return found


def changed_since(repo, base):
    return [name for name in git(repo, "diff", "--name-only", "--no-renames", "-z", base, "HEAD").split("\0") if name]


def commit(repo, key, message, only=()):
    """Keep what the tree holds now, or only the named files, as a commit of this job; nothing when nothing is new."""
    if names := only or [*dirty(repo)]:
        git(repo, "add", "-A", names=names)
        git(repo, "commit", "--quiet", "-m", f"{message}\n\n{MARK}{key}", names=only or None)


def commits(repo, key, base):
    """The job's own commits since its beginning, newest first, and those nobody in the loop made.

    A commit that was taken back already is no longer the job's."""
    own, others, undone = [], [], set()
    for entry in git(repo, "log", "--format=%H%n%B%x00", f"{base}..HEAD").split("\0"):
        sha, _, body = entry.strip().partition("\n")
        lines = body.splitlines()
        if not sha:
            continue
        if MARK + key not in lines:
            others += [] if any(line.startswith(MARK) for line in lines) else [sha]
        elif taken := [line.removeprefix(UNDONE) for line in lines if line.startswith(UNDONE)]:
            undone.update(taken)
        else:
            own.append(sha)
    return [sha for sha in own if sha not in undone], others


def holds(repo, sha):
    """Whether this commit is still in the history of what is checked out."""
    done = subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", sha, "HEAD"], stdin=subprocess.DEVNULL,
                          capture_output=True, check=False)
    return done.returncode == 0


def made_since(repo, base):
    """The commits after this one, each with the files it touched."""
    return {sha: [name for name in git(repo, "show", "--format=", "--name-only", "--no-renames", "-m", "-z", sha).split("\0") if name.strip()]
            for sha in git(repo, "rev-list", f"{base}..HEAD").split()}


def take_back(repo, key, base):
    """Undo the job's commits with new ones. Returns the files they touched, each with the commit that still holds it."""
    touched = {}
    for sha in commits(repo, key, base)[0]:
        if changed := dirty(repo):  # Nothing of the owner's may lie in the way of a revert or of its abort.
            raise ValueError(f"{sha[:12]} geri alınmadı; commit edilmemiş değişiklik var: {', '.join(sorted(changed)[:20])}. "
                             "Commit et ya da eski hâline getir, sonra sürdür.")
        try:
            git(repo, "revert", "--no-commit", sha)
        except ValueError as exc:
            told = f"{sha[:12]} geri alınamadı, sonraki bir değişiklikle çakışıyor. "
            try:
                git(repo, "revert", "--abort")
                told += "Proje olduğu gibi bırakıldı. "
            except ValueError as failed:
                told += f"Yarım kalan geri alma da kapatılamadı ({failed}); git status ile bak. "
            raise ValueError(told + str(exc)) from exc
        for name in git(repo, "show", "--format=", "--name-only", "--no-renames", "-z", sha).split("\0"):
            if name.strip():
                touched.setdefault(name.strip(), sha)
        git(repo, "commit", "--quiet", "--allow-empty", "-m",
            f"Geri al: {sha[:12]} ürünü bozuyordu\n\n{UNDONE}{sha}\n{MARK}{key}")
    return touched
