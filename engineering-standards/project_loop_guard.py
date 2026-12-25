"""What must hold before a finishing loop commits anything over a worker's correction.

Git's history keeps for good what enters it, and a revert removes from the disk what a commit brought in. So the user's
own data, a secret, a changed hook or a history the engine does not know stops the loop first, with every file left alone."""
import os

from project_loop_git import git, holds, made_since, setting
from project_loop_outside import SETTINGS, among, current, damage, equal, keys_changed
from write_guard import private

LOCKED = "bakilamadi"
AGAIN = " Sonra aynı komutla sürdür ya da project.py loop --close ile kapat."


def stop(text):
    return ValueError(text + AGAIN)


def listed(names, most=20):
    names = [*names]
    return ", ".join(names[:most]) + (f" ve {len(names) - most} dosya daha" if len(names) > most else "")


def not_followed(repo, job, names):
    """Which of these Git ignored when the correction began. Where file names have no letter case, neither has this."""
    fold = str.casefold if setting(repo, "core.ignorecase") == "true" else str
    known = {fold(name) for name in job["yoksayilan"]}
    return [name for name in names if among(fold(name), known)]


def copies(repo, job, changed):
    """Files on their way into Git that hold what an ignored file held, each with the name of that file.

    What Git had already when the correction began tells nothing new."""
    held = {entry[2]: name for name, entry in job["ilk"].items() if entry[0] > 0 and entry[2] and not name.startswith(SETTINGS)}
    found = {name: held[digest] for name, digest in changed.items() if digest in held}
    if found:
        known = {row.partition("\t")[0].split()[-1] for row in git(repo, "ls-tree", "-r", "-z", job["bas"]).split("\0") if row}
        found = {name: source for name, source in found.items() if git(repo, "hash-object", "--", name).strip() not in known}
    return found


def own_data(repo, job, changed):
    """The names among the uncommitted ones that are the user's data, not the worker's correction."""
    return sorted({*not_followed(repo, job, changed), *copies(repo, job, changed)})


def require_readable(changed):
    if locked := sorted(name for name, digest in changed.items() if digest == LOCKED):
        raise stop(f"Şu dosyayı başka bir program kullanıyor, okunamadı: {listed(locked)}. O programı kapat.")


def require_settings(repo, job, now):
    """A changed hook or setting may run a program with the next commit."""
    if changed := {name: how for name, how in damage(repo, job["ilk"], now).items() if name.startswith(SETTINGS)}:
        told = [f"{name} ({', '.join(keys_changed(job['ilk'].get(name), now.get(name))) or how})" for name, how in changed.items()]
        raise stop(f"Düzeltme sürerken git'in ayarı ya da kancası değişti: {listed(told)}. Motor commit atmadan durdu. Eski hâline getir.")


def require_history(repo, job, made_by_engine):
    """The engine builds only on its own commits and those the user made while the loop rested."""
    if not holds(repo, job["uc"]):  # It comes after the commit the correction began at, so that one is held too.
        raise stop(f"Projenin geçmişi döngü sürerken değişti: {job['uc'][:12]} artık dalda değil. Motor commit atmadan durdu. O commit'e dön.")
    # After a crash nobody can tell whose a commit is; one that brings in what may not be in Git stops the loop anyway.
    unfit = {sha: [name for name in names if private(name) or name.endswith("/") or name in not_followed(repo, job, names)]
             for sha, names in made_since(repo, job["bas"]).items() if sha not in made_by_engine}
    if made := [sha for sha in unfit if sha in job["isci_commit"] or unfit[sha]]:
        names = [name for sha in made for name in unfit[sha]]
        raise stop("Düzeltme sürerken motorun atmadığı bir commit atılmış: " + listed(sha[:12] for sha in made)
                   + (f". İçinde git'e girmemesi gereken dosya var: {listed(names)}" if names else "")
                   + ". Motor üstüne commit atmadan durdu. Commit'i kaldır.")


def require_fit(repo, job, seen, gone, changed):
    """Nothing of the user's data and no secret may be on its way into Git, and none of that data may be missing."""
    require_readable(changed)
    if loose := [*not_followed(repo, job, changed), *(name for name in changed if name.endswith("/"))]:
        raise stop(f"Git'in yok saydığı dosyalar artık git'e girecek durumda: {listed(loose)}. Motor commit atmadan durdu, dosyalar yerinde. "
                   "Yok sayma kuralını (.gitignore) geri koy ya da dosyayı git'ten çıkar (git rm --cached).")
    copied = copies(repo, job, changed)
    absent = [name for name in gone if not name.startswith(SETTINGS) and not os.path.lexists(repo / name)]
    if absent:
        places = {**{source: name for name, source in copied.items()}}
        for name in absent:
            size, _, digest = job["ilk"][name][:3]
            twin = next((other for other, entry in seen.items() if size > 0 and digest and entry[2] == digest and other not in job["ilk"]), None)
            if twin:
                places.setdefault(name, twin)
        told = [name + (f" (şimdi burada: {places[name]})" if name in places else "") for name in absent]
        raise stop(f"Git'in tutmadığı dosyalar yerinde değil: {listed(told)}. Motor commit atmadan durdu ve hiçbir dosyaya dokunmadı. "
                   "Yerine geri koy; bulamıyorsan kendi yedeğinden al.")
    if copied:
        raise stop("Git'in tutmadığı verinin kopyası git'e girecek durumda: " + listed(f"{name} ({source} ile aynı)" for name, source in copied.items())
                   + ". Motor commit atmadan durdu. Kopyayı kaldır.")
    if secret := [name for name in changed if private(name)]:
        raise stop(f"Düzeltme gizli dosyaya dokundu: {listed(secret)}. Motor commit atmadan durdu. Eski hâline getir.")


def lost(repo, job, seen, fresh):
    """What the worker damaged and nobody put back as it was."""
    return {name: how for name, how in {**job["kayip"], **fresh}.items()
            if not equal(job["ilk"].get(name), current(repo, seen, name))}
