#!/usr/bin/env python3
"""Install, update or verify the shared engineering standards in a project."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import hook_config
from hook_runtime import read_rule_files, read_rule_pack, rule_hashes

SOURCE = Path(__file__).resolve().parent.parent / "docs"
NAMES = ("ai-muhendislik-ilkeleri.md", "kod-muhendisligi-ilkeleri.md",
         "gorev-ajani-ilkeleri.md")
BEGIN = "<!-- engineering-standards:begin -->"
END = "<!-- engineering-standards:end -->"
MANIFEST = "engineering/manifest.json"


def startup(folder="engineering"):
    paths = "\n".join(f"- `{folder}/{name}`" for name in NAMES)
    return f"""{BEGIN}
## Ortak mühendislik standardı

Ana ajan/orkestratör: Her yeni oturumda aşağıdaki üç belgenin tamamını kullan. Hook tam metni zaten verdiyse yeniden yükleme. Kısa bir ilke özeti veya kaynak listesi geldiyse eksik belgelerin tam metnini belirtilen dosyalardan oku. Hook çıktısı önizlemeyse tam çıktıyı edin ve gerekli eksikleri tamamla:
{paths}

Projenin geçerli gereksinimlerini, bağlayıcı kararlarını, güncel takip kayıtlarını ve gerçek sistem durumunu da edin. Bu belgeler ortak çalışma ilkeleridir; proje özelinde açıkça belirlenmiş gereksinimleri ve kullanıcı sınırlarını koru. Çelişkili bağlayıcı koşulları sessizce geçersiz kılma.

Alt görev için atanmış ajan: Görev Ajanı İlkelerini ve sana atanan görevle ilgili hükümleri kullan. Bunların tam metni bağlamında eksikse yalnızca ilgili kaynaktan tamamla. İşe özel gereken kod mühendisliği hükümlerini orkestratör belirler ve kısa, açık biçimde aktarır; Görev Ajanı İlkelerinin karşıladığı genel ilkeleri tekrarlamaz. Ayrıntılı kural gerekiyorsa ilgili profil `{folder}/rules/index.md` içindedir.

Her model ve harness için role uygun sabit talimatları aynı sırada bir kez ver. Ardından onaylı hedefi, sınırları ve kabul kriterlerini ver. Deneme kimliği ve güncel kanıtları en sona koy. Ajanların başlangıç bağlamının doğru yüklendiğini orkestratör doğrular. Projenin güncel takip kayıtları, önceki sohbete ihtiyaç olmadan devralınabilmesini sağlamalıdır.
{END}"""


def digest(text):
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def read(path):
    if path.is_symlink():
        raise ValueError(f"Sembolik bağlantı kullanılmaz: {path}")
    return path.read_bytes().decode("utf-8") if path.exists() else None


def block(text):
    if text is None:
        return None
    if BEGIN not in text and END not in text:
        return None
    if text.count(BEGIN) != 1 or text.count(END) != 1 or text.index(BEGIN) > text.index(END):
        raise ValueError("Başlangıç dosyasında bozuk standart bloğu var.")
    return text[text.index(BEGIN):text.index(END) + len(END)]


def merged(text, replacement):
    old = block(text)
    newline = "\r\n" if text and "\r\n" in text else "\n"
    replacement = replacement.replace("\n", newline)
    if old is not None:
        return text.replace(old, replacement, 1)
    if not text:
        return replacement + newline
    separator = newline if text.endswith(newline) else newline * 2
    return text + separator + replacement + newline


def entrypoints(root, global_home=None):
    if global_home is None:
        paths = [root / "AGENTS.md", root / "CLAUDE.md"]
        override = root / "AGENTS.override.md"
    else:
        dirs = hook_config.global_dirs(global_home)
        gemini = dirs["antigravity"].parent
        # Use the existing AGENTS.md when present; otherwise use GEMINI.md.
        antigravity = gemini / "AGENTS.md"
        if not antigravity.exists() and not antigravity.is_symlink():
            antigravity = gemini / "GEMINI.md"
        paths = [dirs["claude"] / "CLAUDE.md", dirs["codex"] / "AGENTS.md", antigravity]
        override = dirs["codex"] / "AGENTS.override.md"
    if override.exists() or override.is_symlink():
        paths.append(override)
    return [hook_config.checked_path(path, global_home or root) for path in paths]


def atomic_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        f.write(text.encode("utf-8"))
    try:
        if path.exists():
            temp.chmod(path.stat().st_mode & 0o777)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def run(action, root, source=SOURCE, approve_checks=False, global_home=None, hook_timeout=None):
    root = Path(root).absolute()
    if root.is_symlink():
        raise ValueError("Linked installation directory")
    root = root.resolve(strict=True)
    source = Path(source).resolve(strict=True)
    if global_home is not None:
        global_home = Path(global_home).resolve(strict=True)
        if approve_checks:
            raise ValueError("Project command approvals are not supported globally")
    if not root.is_dir() or (root / "engineering").is_symlink():
        raise ValueError("Geçerli proje dizini veya engineering klasörü gerekli.")
    manifest_path = root / MANIFEST
    raw = read(manifest_path)
    previous = json.loads(raw) if raw is not None else None
    if hook_timeout is not None and action == "verify":
        raise ValueError("Set the host timeout through install or update, not verify")
    if hook_timeout is None and previous:
        hook_timeout = previous.get("hook_timeout")
    if hook_timeout is not None and (type(hook_timeout) is not int or hook_timeout <= 0):
        raise ValueError("Host hook timeout must be a positive number of seconds")
    if previous is not None:
        if (previous.get("schema") != 1 or set(previous.get("documents", {})) != set(NAMES)
                or not isinstance(previous.get("startup_sha256"), str)):
            raise ValueError("Geçersiz standart manifesti.")
        for name in NAMES:
            content = read(root / "engineering" / name)
            if content is None or digest(content) != previous["documents"][name]:
                raise ValueError(f"Yerel değişiklik/eksik dosya: engineering/{name}; önce incele.")
        if "scoped_rules_sha256" in previous:
            recorded = previous["scoped_rules_sha256"]
            if not isinstance(recorded, dict) or not {"index.md", "sources.json"} <= set(recorded):
                raise ValueError("Invalid scoped rules manifest")
            installed_rules = read_rule_files(root / "engineering", recorded)
            if rule_hashes(installed_rules) != recorded:
                raise ValueError("Local scoped rules changed or missing")
            # Update may migrate the old draft layout, but verification requires
            # lossless coverage of the installed canonical documents.
            if action == "verify":
                installed_docs = {name: read(root / "engineering" / name) for name in NAMES}
                read_rule_pack(root / "engineering", installed_docs)
        for name in entrypoints(root, global_home):
            existing = block(read(root / name))
            if existing is not None and digest(existing) != previous["startup_sha256"]:
                raise ValueError(f"Standart bloğu değiştirilmiş: {name}; önce incele.")
    runtime_path = root / hook_config.RUNTIME
    runtime = read(Path(__file__).resolve().parent / "hook_runtime.py")
    if not runtime:
        raise ValueError("Hook runtime missing from source")
    runtime_hash = digest(runtime)
    installed_runtime = read(runtime_path)
    if previous is not None and "hook_sha256" in previous:
        if installed_runtime is None or digest(installed_runtime) != previous["hook_sha256"]:
            raise ValueError("Local hook runtime changed or missing; inspect before updating")
    elif installed_runtime is not None and digest(installed_runtime) != runtime_hash:
        raise ValueError("Unmanaged hook runtime preserved")
    lifecycle_path = root / "engineering" / "lifecycle.py"
    lifecycle = read(Path(__file__).resolve().parent / "lifecycle.py")
    if not lifecycle:
        raise ValueError("Lifecycle runtime missing from source")
    lifecycle_hash = digest(lifecycle)
    installed_lifecycle = read(lifecycle_path)
    if previous is not None and "lifecycle_sha256" in previous:
        if installed_lifecycle is None or digest(installed_lifecycle) != previous["lifecycle_sha256"]:
            raise ValueError("Local lifecycle runtime changed or missing")
    elif installed_lifecycle is not None and digest(installed_lifecycle) != lifecycle_hash:
        raise ValueError("Unmanaged lifecycle runtime preserved")
    # The legacy script remains a CLI launcher. Its imported package must be
    # installed and verified as part of the same managed transaction.
    from hook_runtime import lifecycle_package_hashes
    runtime_source = Path(__file__).resolve().parent
    package_hashes = lifecycle_package_hashes(runtime_source)
    package = root / "engineering" / "lifecycle"
    package_files = {package / name: read(runtime_source / "lifecycle" / name)
                     for name in package_hashes}
    if previous is not None and "lifecycle_package_sha256" in previous:
        installed_hashes = previous["lifecycle_package_sha256"]
        before_release = "release.py" not in installed_hashes
        before_review = "review_evidence.py" not in installed_hashes
        if lifecycle_package_hashes(root / "engineering", before_release_module=before_release,
                                    before_review_modules=before_review) != installed_hashes:
            raise ValueError("Local lifecycle package changed or missing")
    elif package.exists() or package.is_symlink():
        # Old single-file installations did not manage this directory. Preserve
        # unknown files and refuse collisions; an empty rollback directory is OK.
        if package.is_symlink() or not package.is_dir():
            raise ValueError("Unmanaged lifecycle package preserved")
        for child in package.iterdir():
            if child not in package_files or read(child) != package_files[child]:
                raise ValueError("Unmanaged lifecycle package preserved: " + child.name)
    assurance_path = root / "engineering" / "assurance.py"
    assurance = read(Path(__file__).resolve().parent / "assurance.py")
    if not assurance:
        raise ValueError("Assurance runtime missing from source")
    assurance_hash = digest(assurance)
    installed_assurance = read(assurance_path)
    if previous is not None and "assurance_sha256" in previous:
        if installed_assurance is None or digest(installed_assurance) != previous["assurance_sha256"]:
            raise ValueError("Local assurance runtime changed or missing")
    elif installed_assurance is not None and digest(installed_assurance) != assurance_hash:
        raise ValueError("Unmanaged assurance runtime preserved")
    observation_path = root / "engineering" / "observations.py"
    observation = read(Path(__file__).resolve().parent / "observations.py")
    if not observation:
        raise ValueError("Observation runtime missing from source")
    observation_hash = digest(observation)
    installed_observation = read(observation_path)
    if previous is not None and "observation_sha256" in previous:
        if installed_observation is None or digest(installed_observation) != previous["observation_sha256"]:
            raise ValueError("Local observation runtime changed or missing")
    elif installed_observation is not None and digest(installed_observation) != observation_hash:
        raise ValueError("Unmanaged observation runtime preserved")
    improvement_modules = {}
    modules = ("experiments", "improvement", "independent_eval", "autonomy", "harbor_eval", "goal", "goal_cli",
               "methods", "method_admission", "review_findings", "review_session", "owner_words", "hook_config", "clean_session", "session_watch", "recall_relay", "usage_limits", "write_guard", "friction", "decisions", "reminders", "plan_files", "suite_paths", "project",
               "project_plan", "project_inputs", "project_runtime", "project_repairs", "project_policy",
               "project_workers", "project_escalation", "project_orchestrator", "project_research", "project_review", "project_modules", "project_angles", "project_shape", "project_angle_review", "project_words_review", "project_versions", "project_map", "project_day", "project_loop_git", "project_loop_copy", "project_loop_audit", "project_loop_work", "project_loops", "goal_roles", "goal_worker", "workers")
    assets = ("project-bootstrap.md", "project-context.md", "project-spec.md", "project-handoff.md",
              "project-questions.md", "project-repair.md", "project-research.md", "project-understanding.md", "project-icm-license.txt", "worker_lanes.json", "loop-profiles.json",
              "model-astra.md", "model-opus.md", "model-sol.md", "model-sonnet.md", "model-ucretsiz.md")
    files = [(runtime_source / (name + ".py"), name + "_sha256") for name in modules]
    files.extend((runtime_source / name, name + "_sha256") for name in assets)
    files.extend((runtime_source.parent / "docs" / name, name + "_sha256") for name in ("project-engine.md", "workers.md"))
    for source_file, key in files:
        filename = source_file.name
        dest = root / "engineering" / filename
        content = read(source_file)
        if not content:
            raise ValueError("Missing improvement runtime: " + filename)
        current = read(dest)
        if previous is not None and key in previous:
            if current is None or digest(current) != previous[key]:
                raise ValueError("Local improvement runtime changed or missing: " + filename)
        elif current is not None and digest(current) != digest(content):
            raise ValueError("Unmanaged improvement runtime preserved: " + filename)
        improvement_modules[key] = (dest, content, digest(content))
    approved = previous.get("checks_sha256") if previous else None
    if approve_checks:
        if action == "verify":
            raise ValueError("Approval is only available during install or update")
        check_text = read(root / "engineering" / "checks.json")
        if check_text is None:
            raise ValueError("No checks.json to approve")
        approved = digest(check_text)
        from hook_runtime import configured_checks
        configured_checks(root, approved)
    replacement = startup((root / 'engineering').as_posix() if global_home is not None else 'engineering')
    if action == "verify":
        if previous is None:
            raise ValueError("Standart henüz kurulu değil.")
        for name in entrypoints(root, global_home):
            existing = block(read(root / name))
            if existing is None or digest(existing) != previous["startup_sha256"]:
                raise ValueError(f"Başlangıç bloğu eksik veya farklı: {name}")
        if "scoped_rules_sha256" not in previous:
            raise ValueError("Legacy installation; run update to install scoped rules")
        if "hook_sha256" not in previous:
            raise ValueError("Legacy installation; run update to install hooks")
        if "lifecycle_sha256" not in previous:
            raise ValueError("Legacy installation; run update to install lifecycle runtime")
        if "lifecycle_package_sha256" not in previous or before_release or before_review:
            raise ValueError("Legacy installation; run update to install lifecycle package")
        if "assurance_sha256" not in previous:
            raise ValueError("Legacy installation; run update to install assurance runtime")
        if "observation_sha256" not in previous:
            raise ValueError("Legacy installation; run update for observations")
        if any(key not in previous for key in improvement_modules):
            raise ValueError("Legacy installation; run update for improvement")
        if previous["startup_sha256"] != digest(replacement):
            raise ValueError("Outdated context policy in startup files; run update")
        hook_config.verify(root, approved, global_home, hook_timeout)
        from hook_runtime import configured_checks
        configured_checks(root, approved)
        return "Belgeler, başlangıç blokları ve hook ayarları doğrulandı."
    if root == source.parent:
        raise ValueError("Ana kaynak reposunda kopya oluşturma; başka bir proje seç.")
    if action == "update" and previous is None:
        raise ValueError("Önce install çalıştır.")
    docs = {name: read(source / name) for name in NAMES}
    if any(not text or not text.startswith("# ") for text in docs.values()):
        raise ValueError("Kaynak belgeler eksik veya geçersiz.")
    rules = read_rule_pack(source, docs)
    if previous and set(previous.get("scoped_rules_sha256", {})) - set(rules):
        raise ValueError("Scoped rule removal requires an explicit managed migration")
    rule_dir = root / "engineering" / "rules"
    if rule_dir.is_symlink() or (rule_dir.exists() and not rule_dir.is_dir()):
        raise ValueError("Unmanaged scoped rule directory preserved")
    if rule_dir.exists() and (previous is None or "scoped_rules_sha256" not in previous):
        for child in rule_dir.iterdir():
            if child.name not in rules or digest(read(child) or "") != digest(rules[child.name]):
                raise ValueError("Unmanaged scoped rule preserved: " + child.name)
    hashes = {name: digest(text) for name, text in docs.items()}
    desired = {"schema": 1, "documents": hashes, "startup_sha256": digest(replacement),
               "hook_sha256": runtime_hash, "lifecycle_sha256": lifecycle_hash, "assurance_sha256": assurance_hash, "observation_sha256": observation_hash, "checks_sha256": approved}
    desired["lifecycle_package_sha256"] = package_hashes
    desired["scoped_rules_sha256"] = rule_hashes(rules)
    if hook_timeout is not None:
        desired["hook_timeout"] = hook_timeout
    desired.update({key: value[2] for key, value in improvement_modules.items()})
    if action == "install" and previous is not None and previous != desired:
        raise ValueError("Farklı sürüm kurulu; bilinçli yükseltme için update kullan.")
    from hook_runtime import configured_checks
    configured_checks(root, approved)
    changes = hook_config.plan(root, approved, global_home, hook_timeout)
    hook_targets = dict(zip(changes, hook_config.CONFIGS))
    changes[runtime_path] = runtime
    changes.update(package_files)
    changes[lifecycle_path] = lifecycle
    changes[assurance_path] = assurance
    changes[observation_path] = observation
    changes.update({value[0]: value[1] for value in improvement_modules.values()})
    changes.update({rule_dir / name: content for name, content in rules.items()})
    for name, content in docs.items():
        dest = root / "engineering" / name
        existing = read(dest)
        if previous is None and existing is not None and digest(existing) != hashes[name]:
            raise ValueError(f"Sahipsiz mevcut dosya korunuyor: {dest}")
        changes[dest] = content
    for name in entrypoints(root, global_home):
        dest = root / name
        existing = read(dest)
        old_block = block(existing)
        if previous is None and old_block is not None and digest(old_block) != desired["startup_sha256"]:
            raise ValueError(f"Sahipsiz mevcut standart bloğu korunuyor: {dest}")
        changes[dest] = merged(existing, replacement)
    changes[manifest_path] = json.dumps(desired, indent=2, ensure_ascii=False) + "\n"
    # Restore only files this transaction changed and which still contain the
    # attempted update. Never overwrite concurrent edits during rollback.
    before = {path: read(path) for path in changes}
    applied = []
    try:
        for path, content in changes.items():
            if read(path) != before[path]:
                raise ValueError("Installation target changed concurrently")
            if before[path] != content:
                atomic_write(path, content)
                applied.append(path)
        message = run("verify", root, source, global_home=global_home)
        if action == "update":
            changed = [hook_targets[path] for path in applied if path in hook_targets
                       and json.loads((before[path] or "{}").lstrip("\ufeff")) != json.loads(changes[path])]
            if changed:
                message += "\nHook tanımı değişti: " + ", ".join(changed) + "."
                if "codex" in changed:
                    message += " Codex'te /hooks ile hook güvenini yenileyin."
        return message
    except BaseException:
        conflicts = []
        for path in reversed(applied):
            try:
                if read(path) != changes[path]:
                    conflicts.append(str(path))
                elif before[path] is None:
                    path.unlink()
                else:
                    atomic_write(path, before[path])
            except (OSError, ValueError):
                conflicts.append(str(path))
        if conflicts:
            raise ValueError("Installation rollback incomplete: inspect " + ", ".join(conflicts))
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "update", "verify"))
    parser.add_argument("project", type=Path, nargs="?", help="Mevcut proje kök dizini")
    parser.add_argument("--global", dest="global_install", action="store_true", help="Install in the current user profile for all projects")
    parser.add_argument("--approve-checks", action="store_true", help="Explicitly approve the current checks.json; review its commands first")
    parser.add_argument("--hook-timeout", type=int, help="Owner-selected native hook watchdog in seconds; not a check/review limit")
    args = parser.parse_args()
    try:
        if args.global_install:
            if args.project is not None or args.approve_checks:
                raise ValueError("--global does not take a project or --approve-checks")
            home = Path.home().resolve(strict=True)
            root = home / ".engineering-standards"
            if root.is_symlink():
                raise ValueError("Linked global installation directory")
            if args.action == "install":
                root.mkdir(exist_ok=True)
            print(run(args.action, root, global_home=home, hook_timeout=args.hook_timeout))
            print("Global kurulum ortak belgeleri ve hook ayarlarını kapsar; proje yaşam döngüsü ayrı etkinleştirilir.")
            print("Her yazılım projesinin kökünde, README'deki önkoşulları sağladıktan sonra:")
            print(f'  python "{root / "engineering" / "lifecycle.py"}" enable --approve-checks')
            print(f'  python "{root / "engineering" / "lifecycle.py"}" status')
        else:
            if args.project is None:
                raise ValueError("Specify a project path or --global")
            print(run(args.action, args.project, approve_checks=args.approve_checks, hook_timeout=args.hook_timeout))
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        parser.exit(1, f"HATA: {exc}\n")


if __name__ == "__main__":
    # A legacy output encoding must not invalidate an already verified install.
    sys.stdout.reconfigure(errors="backslashreplace")
    main()
