"""Which jobs go to the independent reviewer, and what counts as finished for those that do not.

The user chooses the mode with project.py; it is kept outside the project, where a job or
planning agent has no command to change it.
"""
import struct

from project_escalation import SETUP
from project_inputs import existing_files
from project_plan import DIGEST, matches, path_in

MODES = ("kapali", "orta", "max")
UNREVIEWED = "denetlenmedi"
WIDTHS = (("telefon (390)", 320, 480), ("bilgisayar (1440)", 1024, 3840))
# What the user sees whatever the label says. A script may be either, so only the label speaks for it.
SCREEN_FILES = (".html", ".htm", ".css", ".scss", ".sass", ".less", ".jsx", ".tsx", ".vue", ".svelte", ".astro")


def mode(state):
    return state.get("review_mode") or "orta"


def needed(state, key, row):
    """A label nobody wrote counts as sensitive, so an older plan or a forgotten label is still reviewed."""
    # The plan approves the commands the engine itself will run; that is no job and keeps its reviewer.
    if key == SETUP or mode(state) == "max":
        return True
    if mode(state) == "kapali":
        return False
    free = any(entry["is"] == key and (entry["durum"] == "alindi" or entry["durum"] == "olmadi" and entry.get("dosyalar"))
               for entry in state.get("worker_drafts", {}).values())
    screen = any(name.lower().endswith(SCREEN_FILES) for name in row.get("sahiplik", []))
    return bool(free or screen or row.get("tur") in ("son-denetim", "duzeltme") or row.get("ekran") or row.get("hassas", True))


def png_size(path):
    """Width and height from a complete PNG file; anything else is no picture of the screen."""
    if path.is_symlink() or path.stat().st_size < 45:  # The smallest possible PNG is larger.
        return 0, 0
    with path.open("rb") as source:
        head = source.read(24)
        source.seek(-8, 2)
        end = source.read(4)
    return struct.unpack(">II", head[16:]) if head[:16] == b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" and end == b"IEND" else (0, 0)


def missing_looks(repo, native):
    """What the engine can see for itself, in every mode: was the finished screen really pictured at both widths?"""
    screen = (native.get("desk") or {}).get("ekran")
    if not screen:
        return ""
    folder = path_in(repo, screen["klasor"].rstrip("/"))
    changed = max((path.stat().st_mtime_ns for path in (path_in(repo, name) for name in screen["dosyalar"]) if path.is_file()),
                  default=0)
    pictures = [(path.stat().st_mtime_ns, *png_size(path)) for path in folder.glob("*.png")] if folder.is_dir() else []
    gaps = []
    for name, low, high in WIDTHS:
        times = [taken for taken, width, height in pictures if low <= width <= high and height >= 300]
        if not times:
            gaps.append(f"{name} genişliğinde görüntü yok")
        elif max(times) < changed:
            gaps.append(f"{name} görüntüsü işin dosyalarındaki son değişiklikten eski")
    return (f"Ekran görüntüsü eksik ({screen['klasor']}): {'; '.join(gaps)}. Ekranı playwright ile yeniden aç, PNG olarak "
            "kaydet ve bak" if gaps else "")


def strayed(repo, native):
    """Files an unreviewed job changed although they are not its own; such a job goes to the reviewer after all."""
    earlier = [name for row in native["history"] for name in row.get("strayed", [])]
    if "onceki" not in native or "yazabilir" not in (native.get("desk") or {}):
        return ["(işin başındaki dosya listesi yok)"]
    before, after = native["onceki"], existing_files(repo)
    own = {name.casefold() for name in native["desk"]["yazabilir"]}
    changed = [name for name in {**before, **after} if list(before.get(name, [])) != list(after.get(name, []))
               and name.casefold() not in own and not name.startswith(".engineering")
               and not any(name.casefold().startswith(item) for item in own if item.endswith("/"))]
    return sorted({*earlier, *changed})


def verify_completion(native, job):
    if native["status"] != "completed":
        return False
    last = native["history"][-1] if native["history"] else {}
    identity = last.get("receipt_identity", {})
    results = last.get("results", {})
    unreviewed = native.get("review") is False and last.get("unreviewed") is True
    if (last.get("status") != "completed" or native["goal_id"] != job["goal_id"]
            or native["spec_sha256"] != job["spec_sha256"]
            or identity.get("goal_id") != job["goal_id"]
            or identity.get("spec_sha256") != job["spec_sha256"]
            or identity.get("attempt") != native.get("attempt")
            or not matches(DIGEST, identity.get("nonce")) or not (unreviewed or matches(DIGEST, last.get("review_sha256")))
            or results != dict.fromkeys(native["spec"]["acceptance_criteria"], UNREVIEWED if unreviewed else "pass")):
        raise ValueError("Goal Engine tamamlanma makbuzu hedef veya kabul ölçütleriyle eşleşmiyor")
    return True


def mark(history):
    """How a finished job is recorded when no reviewer saw it."""
    return {"denetim": UNREVIEWED} if history and history[-1].get("unreviewed") else {}


def unreviewed_jobs(state):
    return [name for name, proof in state["done"].items() if proof.get("denetim") == UNREVIEWED]
