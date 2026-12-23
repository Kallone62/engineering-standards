"""Keep the source files of a product small, so the owner's words keep their place in a job's window.

A file that is already too long may stay as it is but not grow, and what a job made smaller
is the next job's limit. The engine can count lines; whether a split made the code easier to
read is the reviewer's question.
"""
import os
from pathlib import PurePosixPath
import re

import lifecycle as life
from clean_session import CODE

LIMIT, CHARACTERS = 500, 30_000
# Where a job keeps each size of its own beginning, its limit and its name for people.
MEASURES = (("satirlar", LIMIT, "satır"), ("karakterler", CHARACTERS, "karakter"))
# What the user sees whatever the label says. A script may be either, so only the label speaks for it.
SCREEN_FILES = (".html", ".htm", ".css", ".scss", ".sass", ".less", ".jsx", ".tsx", ".vue", ".svelte", ".astro")
# The same languages under their other names, so that a renamed file does not escape.
SOURCE = (*CODE, *SCREEN_FILES, ".mjs", ".cjs", ".mts", ".cts", ".h", ".hpp", ".dart", ".sh", ".ps1")
# The engine's own folders, other people's code, what a build wrote and what is long by nature.
OUTSIDE = re.compile(r"^(proje|engineering-state)/|(^|/)(node_modules|vendor|third_party|dist|build|migrations)/|\.min\.[a-z]+$|\.d\.ts$", re.I)
# A generator says so in a comment at the top; the same words on a screen are the product's own text.
GENERATED = re.compile(rb"\s*(//|#|/?\*|<!--|--).*(@generated|do not edit)", re.I)
NUMBERED = re.compile(r"(.+?)[._ -](?:part|par[cç]a)[._ -]?\d+", re.I)


def spoken(number):
    return f"{number:,}".replace(",", ".")


LIMITS = f"{LIMIT} satır ve {spoken(CHARACTERS)} karakter"
RULE = (f"Kaynak kod dosyası en çok {LIMITS} olur; bundan uzun olan eski dosya küçülebilir ama büyüyemez. Motor iş "
        "kapanırken sayar. Sınırı tutturmak için bölme, sorumluluğa göre ayır.")
SPLIT = ("Bu iş bir kaynak dosyayı böldüyse bölme okuma yükünü gerçekten azalttı: bir özelliği değiştirmek için okunması gereken "
         "dosya ve satır, bölmeden öncekinden az; hangi özellik için hangi dosyalar olduğu kanıtta yazılı. Yalnız satır taşıyan "
         "bölme ve sınıra sığmak için satırları birleştirme bu ölçütü karşılamaz. İş dosya bölmediyse ölçüt karşılanmıştır.")


def measure(repo, known=()):
    """The size of every source file people read and change; a known file stays counted even if it was hidden since."""
    listed = life.git(repo, "ls-files", "--cached", "--others", "--exclude-standard", "-z").split(b"\0")
    known = {name.casefold(): name for name in known}
    names = {**known, **{name.casefold(): name for name in map(os.fsdecode, listed)
                         if name.lower().endswith(SOURCE) and not OUTSIDE.search(name)}}
    result = {key: {} for key, _, _ in MEASURES}
    for key, name in names.items():
        path = repo / name
        if path.is_file() and not path.is_symlink():
            data = path.read_bytes()
            if key in known or not any(map(GENERATED.match, data.splitlines()[:5])):
                result["satirlar"][name] = len(data.splitlines())
                result["karakterler"][name] = len(data.decode("utf-8", "replace").replace("\r\n", "\n"))
    return result


def outgrown(repo, native):
    """What keeps the job open: files past a limit, and long files continued under a part number."""
    if "satirlar" not in native:  # Not a product job, or a session that began before this rule.
        return ""
    began = {name.casefold(): name for name in native["satirlar"]}
    lost = [name for name in began.values() if not (repo / name).exists()]
    planned = (native.get("desk") or {}).get("yazabilir")
    own = None if planned is None else {name.casefold() for name in planned}
    after, gaps = measure(repo, began.values()), []
    # A session that began before characters were counted is held to its lines only.
    measures = [(key, most, unit, native[key], after[key]) for key, most, unit in MEASURES if key in native]
    for name in after["satirlar"]:
        old = began.get(name.casefold())
        if old and own is not None and name.casefold() not in own:
            continue  # The job may not touch this file, so it cannot repair it either.
        for _, most, unit, before, now in measures:
            # A new file may be an old one under another name or in another folder.
            limit = max(most, before[old]) if old else max(most, *(before[gone] for gone in lost), 0)
            if now[name] > limit:
                gaps.append(f"{name} {spoken(now[name])} {unit}, sınırı {spoken(limit)}")
        path = PurePosixPath(name)
        numbered = NUMBERED.fullmatch(path.stem)
        if numbered and not old and name.casefold() not in (own or ()) and path.name not in map(os.path.basename, lost):
            first = path.with_name(numbered[1] + path.suffix).as_posix()
            if any(max(before.get(first, 0), now.get(first, 0)) >= most * 0.8 for _, most, _, before, now in measures):
                gaps.append(f"{name}, {first} dosyasının numaralı devamı; sorumluluğunu söyleyen bir ad ve içerik ver")
    return "Dosya boyu: " + "; ".join(gaps) + ". Sınırı tutturmak için bölme, sorumluluğa göre ayır." if gaps else ""
