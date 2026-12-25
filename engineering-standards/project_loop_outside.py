"""What Git does not keep of a project: ignored files and Git's own settings.

A correction that changes one of them cannot be taken back, so the loop compares them around every correction."""
import os
from pathlib import Path
import re

from project_loop_git import git
from project_plan import sha_file

# Tools write these again by themselves; without this every product with a test cache would lose its corrections.
REMADE = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox", ".venv", "venv", "node_modules", ".next", ".nuxt",
          ".svelte-kit", ".turbo", ".parcel-cache", ".vite", ".cache", ".gradle", ".nyc_output", "htmlcov", "coverage", "dist", "build",
          "out", "target"}
REMADE_FILES = re.compile(r"(\.pyc|\.tsbuildinfo|^\.coverage|^\.eslintcache)$")
HASHED = 16 * 1024 * 1024  # A larger file is known by its size and its time.
SETTINGS = ".git/"


def kept(name):
    parts = Path(name).parts
    return not (REMADE.intersection(parts[:-1]) or REMADE_FILES.search(parts[-1]) or parts[0].startswith(".engineering"))


def under(folder):
    for place, folders, names in os.walk(folder):
        folders[:] = [name for name in folders if name not in REMADE]
        yield from (Path(place) / name for name in names)


def look(path):
    info = path.lstat()
    if path.is_symlink():
        return ["link", os.readlink(path)]
    return [info.st_size, sha_file(path) if info.st_size <= HASHED else info.st_mtime_ns]


def outside(repo):
    """Every such file with what tells whether it is still the same."""
    found = {}
    for name in git(repo, "ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z").split("\0"):
        if name:
            paths = under(repo / name) if name.endswith("/") and Path(name).name not in REMADE else [] if name.endswith("/") else [repo / name]
            found.update({path.relative_to(repo).as_posix(): path for path in paths})
    found = {name: path for name, path in found.items() if kept(name)}
    for place in {(repo / git(repo, "rev-parse", option).strip()).resolve() for option in ("--git-dir", "--git-common-dir")}:
        for path in (place / "config", place / "config.worktree", *under(place / "hooks"), *under(place / "info")):
            found[SETTINGS + path.relative_to(place).as_posix()] = path
    return {name: look(path) for name, path in sorted(found.items()) if path.is_file() or path.is_symlink()}


def damage(repo, before, now):
    """The files that no longer hold what they held; a new file took nothing away, except among Git's own settings."""
    def grown(name):
        size, digest = before[name]
        return (name.endswith(".log") and isinstance(digest, str) and isinstance(size, int) and isinstance(now[name][0], int)
                and now[name][0] > size and sha_file(repo / name, prefix=size) == digest)
    return ([f"{name} ({'silindi' if name not in now else 'değişti'})" for name in before
             if now.get(name) != before[name] and not (name in now and grown(name))]
            + [f"{name} (eklendi)" for name in now if name.startswith(SETTINGS) and name not in before])
