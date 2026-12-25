"""The few things a finishing loop asks of Git, with failures told in plain words."""
import os
from pathlib import Path
import subprocess
import tempfile

from project_workers import IDENTITY

AGAIN = " Sonra aynı komutla sürdür ya da project.py loop --close ile kapat."


def stop(text):
    return ValueError(text + AGAIN)


def listed(names, most=20):
    names = [*names]
    return ", ".join(names[:most]) + (f" ve {len(names) - most} dosya daha" if len(names) > most else "")


def git(folder, *args, names=None, env=None, given=b"", accept=(0,)):
    """Names are given apart, each as it is spelled, so that any number of them fits."""
    paths = [] if names is None else ["--pathspec-from-file=-", "--pathspec-file-nul"]
    done = subprocess.run(["git", "-C", str(folder), "-c", "core.longpaths=true", "-c", "core.fsmonitor=false",
                           *(["--literal-pathspecs"] if paths else []), *args, *paths], env={**os.environ, **IDENTITY, **(env or {})},
                          input=given if names is None else packed(names), capture_output=True, check=False)
    if done.returncode not in accept:
        said = "\n".join(line for line in (done.stderr + b"\n" + done.stdout).decode("utf-8", "replace").splitlines()
                         if line.strip() and not line.startswith(("hint:", "warning:")))
        raise stop("Projenin sürüm kaydı okunamadı ya da yazılamadı. Projeyi kullanan başka bir program varsa kapat; projenin kendi kayıt "
                   f"denetimi varsa onun istediğini gider. Git'in kendi iletisi (İngilizce): {said.strip()[:500]}.")
    return done.stdout.decode("utf-8", "surrogateescape")


def packed(names):
    return "\0".join(names).encode("utf-8", "surrogateescape")


def parts(text):
    return [part for part in text.split("\0") if part]


def head(repo):
    return git(repo, "rev-parse", "--verify", "HEAD").strip()


def follows(repo, commit_):
    """Whether the last commit still builds on this one; not so when the user has taken it back or written it anew."""
    return git(repo, "merge-base", commit_, "HEAD", accept=(0, 1)).strip() == commit_


def branch(repo):
    """The name of the branch; empty when none is checked out."""
    name = git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
    return "" if name == "HEAD" else name


def submodules(repo):
    return [row.partition("\t")[2] for row in parts(git(repo, "ls-files", "--stage", "-z")) if row.startswith("160000 ")]


def dirty(repo, env=None):
    """The files that differ from the last commit, and new ones Git does not ignore."""
    return sorted(entry[3:] for entry in parts(git(repo, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames", env=env)))


def busy(repo):
    """Why no commit can be made in the project now; empty when one can."""
    place = repo / git(repo, "rev-parse", "--git-dir").strip()
    if any((place / name).exists() for name in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply")):
        return "Projede yarım kalmış bir birleştirme var. Önce onu bitir ya da iptal et."
    if (place / "index.lock").exists():
        return (f"Projenin sürüm kaydını başka bir program kullanıyor ya da yarım bırakmış. O programı kapat; hiçbiri açık değilse "
                f"{(place / 'index.lock').as_posix()} dosyasını sil.")
    return ""


def commit(repo, message, names, *, gone=(), modes=None, about=lambda tree: None):
    """Commit exactly these files, and take the gone ones out, through an index of its own. `about` hears before the commit what
    it is to hold; a hook may still put something else in.

    So nothing is left prepared when the commit is refused, and what the user has prepared stays theirs. `sync` follows."""
    with tempfile.TemporaryDirectory(prefix="fark-") as folder:
        env = {"GIT_INDEX_FILE": str(Path(folder) / "index")}
        git(repo, "read-tree", "HEAD", env=env)
        if gone:
            git(repo, "rm", "--cached", "--quiet", "--ignore-unmatch", names=gone, env=env)
        if names:
            git(repo, "add", "-f", names=names, env=env)
        for name, mode in (modes or {}).items():
            git(repo, "update-index", "--chmod=" + ("+x" if mode == "100755" else "-x"), "--", name, env=env)
        if git(repo, "diff", "--cached", "--name-only", "-z", "HEAD", env=env):  # Line ends alone are no change.
            about(git(repo, "write-tree", env=env).strip())
            git(repo, "commit", "--quiet", "-m", message, env=env)


def sync(repo, names, env=None):
    """Let the user's own index follow the last commit in these files."""
    git(repo, "reset", "--quiet", names=names, env=env)
