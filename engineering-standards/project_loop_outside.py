"""What Git does not keep of a project: ignored files and Git's own settings.

A correction that changes one of them cannot be taken back, so the loop compares them around every correction."""
import hashlib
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
HOOKS = SETTINGS + "hooksPath: "
CONFIGS = ("config", "config.worktree")
RULES = ("exclude", "attributes", "sparse-checkout", "grafts")  # Git writes the other files there by itself.


def kept(name):
    parts = Path(name).parts
    return not (REMADE.intersection(parts[:-1]) or REMADE_FILES.search(parts[-1]) or parts[0].startswith(".engineering"))


def linked(path):
    """A link to a folder is a thing of its own: whoever removes it takes the folder away from the product."""
    return os.path.islink(path) or getattr(os.path, "isjunction", os.path.islink)(path)


def under(folder):
    for place, folders, names in os.walk(folder):
        folders[:] = [name for name in folders if name not in REMADE]
        yield from (Path(place) / name for name in folders if linked(Path(place) / name))
        yield from (Path(place) / name for name in names)


def look(path):
    """Size, time and digest; without a digest the size and the time tell."""
    try:
        info = path.lstat()
        if linked(path):
            return [0, 0, "link " + os.readlink(path)]
    except OSError:
        return [-1, -1, None]
    try:
        return [info.st_size, info.st_mtime_ns, sha_file(path) if info.st_size <= HASHED else None]
    except OSError:  # Another program holds it.
        return [info.st_size, info.st_mtime_ns, None]


def look_at_config(repo, path):
    """What Git's settings say, but for branches and remotes, which its everyday commands write. Values may be secret."""
    try:
        rows = [row.partition("\n") for row in git(repo, "config", "--file", str(path), "--list", "-z").split("\0") if row]
    except ValueError:
        return look(path)
    said = {}
    for name, _, value in rows:
        if not name.startswith(("branch.", "remote.")):
            said[name] = hashlib.sha256((said.get(name, "") + "\0" + value).encode("utf-8", "surrogateescape")).hexdigest()
    return [0, 0, hashlib.sha256(repr(sorted(said.items())).encode()).hexdigest(), said]


def keys_changed(one, other):
    """Which settings differ between two looks at the same file; empty when that is not known."""
    one, other = ((entry[3] if entry and len(entry) > 3 else {}) for entry in (one, other))
    return sorted(name for name in {**one, **other} if one.get(name) != other.get(name))


def hook_folders(repo):
    """Where Git takes its hooks from. Husky keeps the hooks themselves beside a folder of its own."""
    place = (repo / git(repo, "rev-parse", "--git-path", "hooks").strip()).resolve()
    return [*under(place), *((path for path in place.parent.iterdir() if path.is_file()) if place.name == "_" else ())]


def unread(seen):
    return [name for name, (size, _, digest, *_) in seen.items() if digest is None and size <= HASHED]


def ignored(repo):
    """What Git ignores, a wholly ignored folder as one entry that ends in a slash."""
    return [name for name in git(repo, "ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z").split("\0") if name]


def among(name, entries):
    """Whether a file is one of these, or lies in one of these folders."""
    folders = name.split("/")
    return name in entries or any("/".join(folders[:end]) + "/" in entries for end in range(1, len(folders)))


def outside(repo):
    """Every file Git does not keep, with what tells whether it is still the same."""
    found = {}
    for name in ignored(repo):
        paths = [repo / name] if not name.endswith("/") else under(repo / name) if Path(name).name not in REMADE else []
        found.update({path.relative_to(repo).as_posix(): path for path in paths})
    found = {name: path for name, path in found.items() if kept(name)}
    own, shared = ((repo / git(repo, "rev-parse", option).strip()).resolve() for option in ("--git-dir", "--git-common-dir"))
    for place in {own, shared}:  # A worktree has a folder of its own inside the shared one.
        for path in (place / "config", place / "config.worktree", *under(place / "hooks"), *(place / "info" / name for name in RULES)):
            found[SETTINGS + path.relative_to(shared).as_posix()] = path
    for path in hook_folders(repo):  # They may also be files of the product.
        if not path.is_relative_to(shared):
            found[HOOKS + (path.relative_to(repo) if path.is_relative_to(repo) else path).as_posix()] = path
    return {name: look_at_config(repo, path) if name.startswith(SETTINGS) and path.name in CONFIGS else look(path)
            for name, path in sorted(found.items()) if os.path.lexists(path) and (linked(path) or not path.is_dir())}


def current(repo, seen, name):
    """The file as it is now, also when Git no longer ignores it."""
    if name in seen or name.startswith(SETTINGS) or not os.path.lexists(repo / name):
        return seen.get(name)
    return look(repo / name)


def equal(one, other):
    if one is None or other is None:
        return one is other
    if one[2] is not None and other[2] is not None:
        return one[0] == other[0] and one[2] == other[2]
    return one[:2] == other[:2]


def damage(repo, before, now, free=()):
    """The files that no longer hold what they held, and how; a new file took nothing away, except among Git's own settings.

    What the product's own checks write by themselves is free."""
    now = {**now, **{name: entry for name in before if name not in now and (entry := current(repo, now, name))}}

    def grown(name):
        size, digest = before[name][0], before[name][2]
        try:
            return (name.endswith(".log") and digest is not None and now[name][0] > size
                    and sha_file(repo / name, prefix=size) == digest)
        except OSError:
            return False
    found = {name: "silindi" if name not in now else "değişti" for name in before
             if name not in free and not equal(before[name], now.get(name)) and not (name in now and grown(name))}
    return {**found, **{name: "eklendi" for name in now if name.startswith(SETTINGS) and name not in before}}
