"""The few things a finishing loop asks of Git, with failures told in plain words."""
import os
import subprocess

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
                   f"denetimi varsa onun istediğini gider. Ayrıntı: {said.strip()[:500]}.")
    return done.stdout.decode("utf-8", "surrogateescape")


def packed(names):
    return "\0".join(names).encode("utf-8", "surrogateescape")


def parts(text):
    return [part for part in text.split("\0") if part]


def head(repo):
    return git(repo, "rev-parse", "--verify", "HEAD").strip()


def branch(repo):
    """The name of the branch; empty when none is checked out."""
    name = git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
    return "" if name == "HEAD" else name


def submodules(repo):
    return [row.partition("\t")[2] for row in parts(git(repo, "ls-files", "--stage", "-z")) if row.startswith("160000 ")]


def dirty(repo):
    """The files that differ from the last commit, and new ones Git does not ignore."""
    return sorted(entry[3:] for entry in parts(git(repo, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames")))


def unfinished(repo):
    """Whether a merge or the like is half done in the project; a commit now would become part of it."""
    place = repo / git(repo, "rev-parse", "--git-dir").strip()
    return any((place / name).exists() for name in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply"))


def commit(repo, message, names):
    """Commit exactly these files; whatever else the user has prepared stays as it is."""
    git(repo, "add", "-A", "-f", names=names)
    if {*names} & {*parts(git(repo, "diff", "--cached", "--name-only", "--no-renames", "-z"))}:  # Line ends alone are no change.
        git(repo, "commit", "--quiet", "--only", "-m", message, names=names)
