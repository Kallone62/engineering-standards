"""The finishing loop's own commits in the project's repository, and nothing else in it.

The engine notes every commit it makes. Only those are ever taken back, always with a new commit: nothing is
reset, stashed or removed from the history.
"""
import os
import subprocess

from project_plan import sha_file
from project_workers import IDENTITY

MARK, UNDONE = "Hazirlama-dongusu: ", "Geri-alinan: "


def git(repo, *args, names=None):
    """Names are given apart, each as it is spelled, so that any number of them fits."""
    given = [] if names is None else ["--pathspec-from-file=-", "--pathspec-file-nul"]
    done = subprocess.run(["git", "-C", str(repo), "-c", "core.longpaths=true", "-c", "core.fsmonitor=false",
                           *(["--literal-pathspecs"] if given else []), *args, *given], env={**os.environ, **IDENTITY},
                          input="\0".join(names or ()).encode("utf-8", "surrogateescape"), capture_output=True, check=False)
    if done.returncode:
        said = (done.stderr or done.stdout).decode("utf-8", "replace").strip()[:500]
        raise ValueError(f"Git istenen adımı yapamadı (git {args[0]}). Aşağıdaki nedeni gider, sonra aynı komutu yeniden ver ya da "
                         f"project.py loop --close ile kapat. Git'in iletisi: {said}")
    return done.stdout.decode("utf-8", "surrogateescape")


def setting(repo, name):
    done = subprocess.run(["git", "-C", str(repo), "config", "--get", name], stdin=subprocess.DEVNULL, capture_output=True, check=False)
    return done.stdout.decode("utf-8", "replace").strip()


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


def commit(repo, message, names):
    """Commit these files as they are now and nothing else; returns the commit, or nothing when nothing is new."""
    rows = git(repo, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames").split("\0")
    # What the index holds already, such as a file taken out of Git, is no path that could be added.
    if loose := [row[3:] for row in rows if row and row[1] != " " and row[3:] in names]:
        git(repo, "add", "-A", names=loose)
    staged = {name for name in git(repo, "diff", "--cached", "--name-only", "--no-renames", "-z").split("\0") if name}
    if strange := staged - {*names}:
        raise ValueError(f"Commit'e hazırlanmış başka dosya var: {', '.join(sorted(strange)[:20])}. Motor commit atmadan durdu. Dosyayı hazırlıktan "
                         "çıkar (git restore --staged), sonra aynı komutla sürdür ya da project.py loop --close ile kapat.")
    if not staged:
        return ""
    git(repo, "commit", "--quiet", "-m", message)
    return head(repo)


def commits(repo, base, made, key):
    """The job's own commits since its beginning, newest first, and those the engine did not make.

    The engine knows its commits by the record it keeps, not by what a message says."""
    since = git(repo, "rev-list", f"{base}..HEAD").split()
    undone = {made[sha][1] for sha in since if sha in made}
    return [sha for sha in since if sha in made and made[sha] == [key, ""] and sha not in undone], [sha for sha in since if sha not in made]


def signed(repo, base, token):
    """The commit with this one-time sign, and what its last lines say; the engine was cut off before it could note it."""
    for entry in git(repo, "log", "--format=%H%n%B%x00", f"{base}..HEAD").split("\0"):
        sha, _, body = entry.strip().partition("\n")
        for line in body.splitlines():
            if line.startswith(MARK) and line.endswith(" " + token):
                taken = [row.removeprefix(UNDONE) for row in body.splitlines() if row.startswith(UNDONE)]
                return sha, [line.removeprefix(MARK).removesuffix(" " + token), *(taken or [""])]
    return None


def holds(repo, sha):
    """Whether this commit is still in the history of what is checked out."""
    done = subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", sha, "HEAD"], stdin=subprocess.DEVNULL,
                          capture_output=True, check=False)
    return done.returncode == 0


def made_since(repo, base):
    """The commits after this one, each with the files it wrote; one it took out of Git is none."""
    return {sha: [name for name in git(repo, "show", "--format=", "--name-only", "--no-renames", "--diff-filter=d", "-m", "-z", sha).split("\0") if name.strip()]
            for sha in git(repo, "rev-list", f"{base}..HEAD").split()}


def take_back(repo, shas, keep):
    """Undo these commits, newest first, each with a new one that `keep` makes and notes. Returns the files they touched,
    each with the commit that still holds it."""
    touched = {}
    for sha in shas:
        if changed := dirty(repo):  # Nothing of the owner's may lie in the way of a revert or of its abort.
            raise ValueError(f"{sha[:12]} geri alınmadı; commit edilmemiş değişiklik var: {', '.join(sorted(changed)[:20])}. "
                             "Commit et ya da eski hâline getir, sonra aynı komutla sürdür ya da project.py loop --close ile kapat.")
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
        keep(sha)
    return touched
