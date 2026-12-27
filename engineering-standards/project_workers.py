"""Let a free worker lane do an ordinary job; the main agent opens only if the gate rejects it."""
from fnmatch import fnmatchcase
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

import goal
from clean_session import DOCS, chosen
from goal_roles import COMPARE_QUESTION, JOB, REVIEWER, SCREEN_QUESTION, WORKER, asked, constraints_for, heard
from project_orchestrator import RECORD, record_path
from project_repairs import TOUCH, pairs_of, shape_terms, told_words
from project_plan import SOURCES, decision_rows, decisions_at, document, given_source, path_in, read_json, saved_paths, sha_file
import workers

ORDINARY = ("kolay", "orta")
# One customer name per line. It lives beside the engine, outside every repository and every update.
CUSTOMERS = "customer-projects.txt"
# These never reach an outside provider, even when the project forgot to ignore them.
# These are file names in any folder, and letter case does not count.
DATA = ("json", "yaml", "yml", "toml", "env", "ini", "txt", "csv", "enc")
CODE = ("py", "pyi", "ts", "tsx", "js", "jsx", "mjs", "cjs", "go", "rs", "java", "kt", "cs", "rb", "php", "swift", "dart", "vue",
        "svelte", "md", "mdx", "rst", "html", "css")
SECRET_NAMES = ("secrets", "secret", "credentials", ".secrets")  # Private with any ending except source code and documents.
PRIVATE = (".env*", "*.env", ".dev.vars", "ayarlar.yerel.json", ".git-credentials", "credentials", "*credentials*.json",
           "secrets", "secret", ".secrets", ".secret", *(name + ".*" for name in SECRET_NAMES),
           *("*secrets*." + end for end in ("json", "yaml", "yml", "toml", "env")), "gcp-key*.json", "*-key.json", "keys.json",
           "local.settings.json", "appsettings.json", "appsettings.*.json", "local.properties",
           *("env." + end for end in ("production", "prod", "staging", "local")), "token.json", "service_account*.json", "service-account*.json",
           "serviceaccount*.json", "client_secret*.json", "*adminsdk*.json", "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*",
           "*.pem", "*.key", "*.p8", "*.jks", "*.keystore", "*.p12", "*.pfx", "*.ppk", "*.tfstate*", "*.tfvars", "kubeconfig",
           ".npmrc", ".yarnrc.yml", ".pypirc", ".netrc", ".pgpass", ".htpasswd")
# A template only of a data file: "www.example.com.key" is a real key.
NOT_PRIVATE = (".env.example", ".env.sample", ".env.template", ".env.dist", "id_*.pub",
               *(f"*.{kind}.{end}" for kind in ("example", "sample", "template") for end in DATA),
               *(f"{name}.{part}{end}" for name in SECRET_NAMES for part in ("", "*.") for end in CODE))
PRIVATE_FOLDERS = {"secrets", ".envs", ".env.d", ".env-files", ".kube"}
IDENTITY = {"GIT_AUTHOR_NAME": "Project Engine", "GIT_AUTHOR_EMAIL": "project-engine@localhost",
            "GIT_COMMITTER_NAME": "Project Engine", "GIT_COMMITTER_EMAIL": "project-engine@localhost"}


def kept_private(root, repo, state, *, files=None, sent=""):
    """Say why this project stays off the free lanes; empty means they may draft.

    files: the decisions where the project has no record of them yet. sent: more of what would go out."""
    if state.get("workers") is not None:
        return "" if state["workers"] else "--no-workers seçili"
    path = root / CUSTOMERS
    if not path.is_file():
        return f"müşteri listesi yok: {path}"
    names = [line.strip().casefold() for line in path.read_text(encoding="utf-8-sig").splitlines()
             if line.strip() and not line.lstrip().startswith("#")]
    remotes = subprocess.run(["git", "-C", str(repo), "remote", "-v"], capture_output=True, check=False).stdout
    text = [str(repo).encode(), remotes, sent.encode("utf-8", "replace")]
    for path in files or ():
        text += [str(path).encode("utf-8", "replace"), Path(path).read_bytes()]
    for row in decision_rows(repo, verify=False) if files is None else ():
        text += [row["path"].encode(), (row.get("source") or "").encode(), path_in(repo, row["path"]).read_bytes()]
    text = b"\n".join(text).decode("utf-8", "replace").casefold()
    return "müşteri projesi" if any(name in text for name in names) else ""


def is_private(name):
    *folders, name = name.lower().split("/")
    if PRIVATE_FOLDERS & set(folders) or [*folders[-1:], name] == [".docker", "config.json"]:
        return True
    return (any(fnmatchcase(name, pattern) for pattern in PRIVATE)
            and not any(fnmatchcase(name, pattern) for pattern in NOT_PRIVATE))


def sources_of(row):
    """The downloaded files this job was given."""
    return [name for name in saved_paths(row.get("kaynak", "")) if name.startswith(SOURCES + "/")]


def capture_tree(repo, sources=()):
    """Commit the current files on no branch; the owner's index and history stay as they are.

    Git ignores downloaded sources, so the ones this job was given are named."""
    with tempfile.TemporaryDirectory() as folder:
        env = {**os.environ, **IDENTITY, "GIT_INDEX_FILE": str(Path(folder) / "index")}

        def git(*args, check=True, given=None):
            return subprocess.run(["git", "-C", str(repo), "-c", "core.autocrlf=false", "-c", "core.longpaths=true", *args], env=env, check=check, input=given,
                                  capture_output=True, text=True, encoding="utf-8", errors="surrogateescape").stdout.rstrip("\n")

        head = git("rev-parse", "--verify", "--quiet", "HEAD", check=False)
        if head:
            git("read-tree", head)
        git("add", "-A")
        git("update-index", "-z", "--force-remove", "--stdin",
            given="".join(name + "\0" for name in git("ls-files", "-z").split("\0") if name and is_private(name)))
        if sources:
            git("add", "-f", "--", *(":(literal)" + name for name in sources))
        return git("commit-tree", git("write-tree"), "-m", "Project Engine worker input", *(["-p", head] if head else []))


def task_text(repo, row, record):
    target = read_json(repo, row["hedef"])
    lines = [target["objective"], *(["Neden: " + row["neden"].strip()] if row.get("neden") else []), *shape_terms(repo, TOUCH), "", "Sözleşme:", document(repo, row["spec"], row.get("bolum")).strip(), *given_source(row),
             decisions_at(repo, row)]
    if limits := constraints_for({"role": JOB, "spec": target}, reviewer=False):
        lines += ["", "Sınırlar:", *("- " + item for item in limits)]
    for name, path in chosen(row)[0].items():  # A free model sees only its own copy of the project.
        lines += ["", f"Bu iş için seçilen skill, {name}. İşine yarayan kısmını kullan; kararlarla çelişirse kararlar "
                  "geçerlidir:", path.read_text(encoding="utf-8", errors="replace").strip()]
    lines += ["", "Yalnız şu dosyaları oluştur veya değiştir (testler dahil):", *("- " + item for item in [*row["sahiplik"], record]),
              "", f"Son olarak {record} dosyasına kendi kaydını yaz: {RECORD} "
              "Testleri çalıştırmadığını açıkça belirt." + heard(WORKER), "", *told_words(repo, row)]
    # A screen or a comparison never goes to a free model.
    lines += ["", "Kabul ölçütleri:", *("- " + item for item in {**target["acceptance_criteria"], **asked(REVIEWER, (SCREEN_QUESTION, COMPARE_QUESTION))}.values())]
    return "\n".join(lines)


def digest(path):
    return sha_file(path) if path.is_file() and not path.is_symlink() else None


def take(repo, before, record):
    """Bring in only the files this job owns, unless someone changed them meanwhile."""
    tree = Path(record["worktree"])
    names = [name for name in before if name in record["changed"]]
    if any(map(is_private, names)):  # The lane never saw the real file.
        raise ValueError("Taslak alınamadı, gizli adlı dosya içeriyor")
    after = {name: digest(tree / name) for name in names}
    for name in names:
        if (after[name] is None and (tree / name).exists()) or digest(path_in(repo, name)) not in (before[name], after[name]):
            raise ValueError(f"Taslak alınamadı, dosya değişmiş: {name}")
    for name in names:
        path = path_in(repo, name)
        if after[name] is None:
            path.unlink(missing_ok=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(tree / name, path)
    return names


def note(entry):
    if entry["durum"] != "alindi":
        return ""
    text = (f"\nThe free model {entry['model']} already wrote these files for this goal: " + ", ".join(entry["dosyalar"])
            + ". They have not been accepted; any check or review evidence is above. Keep what is correct, "
            "repair what is not, run the checks and finish the remaining criteria yourself.")
    if entry["alinmayan"]:
        text += " Its changes outside the job's own files were dropped: " + ", ".join(entry["alinmayan"]) + "."
    return text


def draft(root, repo, state, row, native, deadline, store):
    """Try the free lanes once per goal. Any failure leaves the job to the main agent."""
    record_name = record_path(state["paths"], row["id"])
    entries = state.setdefault("worker_drafts", {})
    entry = entries.get(native["goal_id"])
    if entry is None:
        # The user rejected a free model's screen and liked the same words done by Opus.
        if (row.get("ekran") or row.get("zorluk") not in ORDINARY or row.get("tur", "urun") != "urun"
                or not row.get("sahiplik") or set(row.get("araclar", [])) - {DOCS} or native["history"]
                or state.get("guncelleme") and pairs_of(repo, row, state["paths"])):  # It runs nothing, so it cannot make the two results.
            return
        reason = "gizli adlı dosya yazacak" if any(map(is_private, row["sahiplik"])) else kept_private(root, repo, state)
        if reason:
            print("Ücretsiz taslak kapalı:", row["id"], "-", reason, flush=True)
            return
        entry = {"is": row["id"], "durum": "basladi",
                 "onceki": {name: digest(path_in(repo, name)) for name in (*row["sahiplik"], record_name)}}
        entries[native["goal_id"]] = entry
        store(root, repo, state)
    if entry["durum"] == "basladi":
        run = "project-" + native["goal_id"][:16]  # Short enough for Windows paths.
        try:
            limits, lanes = workers.read_lanes(workers.LANES)
            # At least half of the remaining time stays for the review and a possible repair.
            limits = {**limits, "stop_at": time.time() + goal.time_left(deadline) / 2}
            record = workers.start(root, repo, task_text(repo, row, record_name), [], limits, lanes, step=workers.work,
                                   base=capture_tree(repo, sources_of(row)), run=run)
            entry["denemeler"] = [{key: item.get(key) for key in ("lane", "outcome", "seconds")}
                                  for item in record["attempts"]]
            if record["status"] == "review":
                names = take(repo, entry["onceki"], record)
                if names and record_name not in names and record.get("report", "").strip():
                    # Its closing message is also its own account; keep it word for word.
                    path = path_in(repo, record_name)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(record["report"].strip() + "\n", encoding="utf-8")
                    names.append(record_name)
                done = set(names) - {record_name}
                entry.update(durum="alindi" if done else "bos", model=record["model"], dosyalar=names,
                             alinmayan=sorted(set(record["changed"]) - set(names)))
            else:
                entry["durum"] = record["status"]
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            # A copy that broke off halfway leaves the free model's files behind.
            left = [name for name, old in entry["onceki"].items() if digest(path_in(repo, name)) != old]
            entry.update(durum="olmadi", neden=str(exc)[:500], dosyalar=left)
        store(root, repo, state)
        print("Ücretsiz taslak:", row["id"], "-", entry["durum"], entry.get("model", entry.get("neden", "")), flush=True)
        try:
            if (workers.state_dir(root) / run / "run.json").exists():
                workers.close(root, run)
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            print("İşçi kopyası kaldırılamadı:", exc, flush=True)
    native["worker_draft"] = note(entry)
    native["worker_job"] = {"model": entry["model"], "dosyalar": entry["dosyalar"],
                            "kayit": record_name} if entry["durum"] == "alindi" and record_name in entry["dosyalar"] else None
