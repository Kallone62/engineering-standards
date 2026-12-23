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

LIMIT = 500
# What the user sees whatever the label says. A script may be either, so only the label speaks for it.
SCREEN_FILES = (".html", ".htm", ".css", ".scss", ".sass", ".less", ".jsx", ".tsx", ".vue", ".svelte", ".astro")
# The same languages under their other names, so that a renamed file does not escape.
SOURCE = (*CODE, *SCREEN_FILES, ".mjs", ".cjs", ".mts", ".cts", ".h", ".hpp", ".dart", ".sh", ".ps1")
# The engine's own folders, other people's code and what a build wrote.
OUTSIDE = re.compile(r"^(proje|engineering-state)/|(^|/)(node_modules|vendor|third_party|dist|build)/|\.min\.[a-z]+$", re.I)
GENERATED = re.compile(rb"@generated|do not edit", re.I)
NUMBERED = re.compile(r"(.+?)[._ -]?(?:part|par[cç]a)?[._ -]?\d+", re.I)

RULE = (f"Kaynak kod dosyası en çok {LIMIT} satır olur; bundan uzun olan eski dosya küçülebilir ama büyüyemez. Motor iş "
        "kapanırken sayar. Sınırı tutturmak için bölme, sorumluluğa göre ayır.")
SPLIT = ("Bu iş bir kaynak dosyayı böldüyse bölme okuma yükünü gerçekten azalttı: bir özelliği değiştirmek için okunması gereken "
         "dosya ve satır, bölmeden öncekinden az; hangi özellik için hangi dosyalar olduğu kanıtta yazılı. Yalnız satır taşıyan "
         "bölme ve sınıra sığmak için satırları birleştirme bu ölçütü karşılamaz. İş dosya bölmediyse ölçüt karşılanmıştır.")


def measure(repo):
    """The lines of every source file people read and change."""
    result = {}
    for name in map(os.fsdecode, life.git(repo, "ls-files", "--cached", "--others", "--exclude-standard", "-z").split(b"\0")):
        path = repo / name
        if name.lower().endswith(SOURCE) and not OUTSIDE.search(name) and path.is_file() and not path.is_symlink():
            data = path.read_bytes()
            if not GENERATED.search(data[:1000]):
                result[name] = len(data.splitlines())
    return result


def outgrown(repo, native):
    """What keeps the job open: files past their limit, and long files continued under a number."""
    before = native.get("satirlar")
    if before is None:  # Not a product job, or a session that began before this rule.
        return ""
    after, gaps = measure(repo), []
    planned = (native.get("desk") or {}).get("yazabilir", [])
    for name, lines in after.items():
        limit = max(LIMIT, before.get(name, 0))
        if lines > limit:
            gaps.append(f"{name} {lines} satır, sınırı {limit}")
        path = PurePosixPath(name)
        numbered = NUMBERED.fullmatch(path.stem)
        if numbered and name not in before and name not in planned:
            first = path.with_name(numbered[1] + path.suffix).as_posix()
            if max(before.get(first, 0), after.get(first, 0)) >= LIMIT * 0.8:
                gaps.append(f"{name}, {first} dosyasının numaralı devamı; sorumluluğunu söyleyen bir ad ve içerik ver")
    return ("Dosya boyu: " + "; ".join(gaps) + ". Sınırı tutturmak için bölme, sorumluluğa göre ayır; gerekiyorsa yeni dosya aç."
            if gaps else "")
