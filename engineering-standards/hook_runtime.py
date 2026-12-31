#!/usr/bin/env python3
"""Project-local, dependency-free engineering hooks."""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
NAMES = ("ai-muhendislik-ilkeleri.md", "kod-muhendisligi-ilkeleri.md",
         "gorev-ajani-ilkeleri.md")
LIFECYCLE_PACKAGE_FILES = ("__init__.py", "__main__.py", "models.py", "storage.py", "state_machine.py", "gates.py", "runner.py", "cli.py", "evaluation.py", "campaigns.py", "release.py", "review_evidence.py", "diagnostics.py")
CLAUDE_CONTEXT_LIMIT = 10000
CONTEXT_END = "<!-- engineering-standards:context-complete -->"
WORKER_BASE_END = "<!-- engineering-standards:worker-base-complete -->"


def harness_config_dir(harness, home=None):
    """An explicit alternate home is isolated from the current user's profiles."""
    base = Path.home() if home is None else Path(home)
    if harness == "antigravity":
        return base / ".gemini" / "config"
    variable = {"codex": "CODEX_HOME", "claude": "CLAUDE_CONFIG_DIR"}[harness]
    configured = os.environ.get(variable) if home is None else None
    return Path(configured).absolute() if configured else base / ("." + harness)


def read_text(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Missing or linked file: {path.name}")
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n")


def lifecycle_package_hashes(folder, *, before_release_module=False, before_review_modules=False):
    """Hash the complete owned package; missing, linked and extra source files are invalid."""
    package = folder / "lifecycle"
    if folder.is_symlink() or package.is_symlink() or not package.is_dir():
        raise ValueError("Missing or linked lifecycle package")
    expected = set(LIFECYCLE_PACKAGE_FILES)
    if before_release_module:
        expected.remove("release.py")
    if before_review_modules:
        expected.difference_update(("review_evidence.py", "diagnostics.py"))
    if {p.name for p in package.iterdir() if p.name != "__pycache__"} != expected:
        raise ValueError("Unexpected or missing lifecycle package files")
    return {name: hashlib.sha256(read_text(package / name).encode("utf-8")).hexdigest()
            for name in sorted(expected)}


def verify_runtime_module(folder, name, manifest=None):
    if manifest is None:
        path = folder / "manifest.json"
        if not path.exists() and not path.is_symlink():
            return  # Source checkout, without an installed manifest.
        manifest = json.loads(read_text(path))
    digest = hashlib.sha256(read_text(folder / (name + ".py")).encode("utf-8")).hexdigest()
    if digest != manifest.get(name + "_sha256"):
        raise ValueError("Improvement runtime missing or changed: " + name)


def documents(root):
    folder = root / "engineering"
    if folder.is_symlink():
        raise ValueError("Linked engineering folder")
    manifest = json.loads(read_text(folder / "manifest.json"))
    if manifest.get("schema") != 1 or set(manifest.get("documents", {})) != set(NAMES):
        raise ValueError("Invalid standards manifest")
    result = {}
    for name in NAMES:
        text = read_text(folder / name)
        if hashlib.sha256(text.encode("utf-8")).hexdigest() != manifest["documents"][name]:
            raise ValueError(f"Standard integrity failure: {name}")
        result[name] = text
    return result


def rule_hashes(pack):
    return {name: hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()
            for name, text in pack.items()}


def rule_name(name):
    return isinstance(name, str) and re.fullmatch(r"[a-z][a-z0-9-]{0,63}\.md", name)


def rule_catalog(meta):
    if not isinstance(meta, dict) or set(meta) != {"schema", "documents", "cards", "profiles"} or meta["schema"] != 2:
        raise ValueError("Invalid scoped rule catalog")
    cards, covered = {}, set()
    if not isinstance(meta["cards"], list) or not isinstance(meta["profiles"], dict):
        raise ValueError("Invalid scoped rule layout")
    for row in meta["cards"]:
        if not isinstance(row, list) or len(row) != 3:
            raise ValueError("Invalid card row")
        name, source, title = row
        if (not rule_name(name) or name == "index.md" or name in cards or source not in NAMES[:2]
                or not isinstance(title, str) or not re.fullmatch(r"[^\r\n|\[\]]{1,80}", title)):
            raise ValueError("Invalid card identity")
        cards[name] = (source, title)
    profiles = meta["profiles"]
    for key, row in profiles.items():
        if (not re.fullmatch(r"@[a-z][a-z0-9-]{0,31}", key) or key == "@full"
                or not isinstance(row, list) or len(row) != 2 or not isinstance(row[0], str)
                or not re.fullmatch(r"[^\r\n|]{1,120}", row[0]) or not isinstance(row[1], list)
                or not row[1] or any(not isinstance(n, str) or n not in cards for n in row[1])
                or len(set(row[1])) != len(row[1])):
            raise ValueError("Invalid scoped rule profile")
        covered.update(row[1])
    if not cards or covered != set(cards):
        raise ValueError("Cards missing from task profiles")
    return cards, profiles


def rule_index(cards, profiles):
    return ("# Alt ajan kural kapsamı\n\n"
            "Ana ajan üç ortak belgenin tamamını kullanır. Görev Ajanı İlkeleri her alt görevde geçerlidir. "
            "Orkestratör işe özel gereken kuralı kısa ve açık aktarır; "
            "işin doğruluğu ayrıntılı kurala bağlıysa ilgili profili verir veya yolunu gösterir. Kapsam değişince yeniden seç. "
            "Hangi kuralın gerektiği belirsizse ilgili ana hükümlere bak; `@full` iki ana belgenin tamamını verir. "
            "Aktarılmış hükümleri gereksiz yere tekrarlama.\n\n"
            "Kurulu pakette `python -B <engineering>/hook_runtime.py --scoped-rules '@research'` gibi doğrulanmış "
            "profilleri kullan. `index.md` listeyi, `@full` kayıpsız ana kaynakları verir. "
            "Doğrulama hatasında eski kartları kullanma. Kaynak repoda profil eşlemesi `sources.json` içindedir.\n\n"
            "| Tetikleyici | Profil |\n|---|---|\n"
            + "\n".join(f"| {row[0]} | `{key}` |" for key, row in profiles.items())
            + "\n\nKartlar: " + ", ".join(f"[{title}]({name})" for name, (_, title) in cards.items())
            + "\n")


def read_rule_files(folder, names):
    directory = folder / "rules"
    if folder.is_symlink() or directory.is_symlink() or not directory.is_dir():
        raise ValueError("Missing or linked scoped rule directory")
    if any(name != "sources.json" and not rule_name(name) for name in names):
        raise ValueError("Invalid scoped rule filename")
    if {p.name for p in directory.iterdir()} != set(names):
        raise ValueError("Unexpected or missing scoped rule files")
    return {name: read_text(directory / name) for name in names}


def read_rule_pack(folder, docs):
    """Validate the index and reconstruct both canonical sources without losing a byte."""
    directory = folder / "rules"
    if folder.is_symlink() or directory.is_symlink() or not directory.is_dir():
        raise ValueError("Missing or linked scoped rule directory")
    raw = read_text(directory / "sources.json")
    meta = json.loads(raw)
    cards, profiles = rule_catalog(meta)
    pack = read_rule_files(folder, ["sources.json", "index.md", *cards])
    canonical = {name: docs[name].replace("\r\n", "\n") for name in NAMES}
    if pack["sources.json"] != raw or meta["documents"] != rule_hashes(canonical):
        raise ValueError("Scoped rules do not match canonical source versions")
    if pack["index.md"] != rule_index(cards, profiles):
        raise ValueError("Scoped rule index differs from catalog")
    reconstructed = {name: [] for name in NAMES[:2]}
    for name, (source, title) in cards.items():
        card = pack[name]
        prefix, suffix = f"# {title}\n\n<!-- excerpt: {source} -->\n", "\n<!-- end excerpt -->\n"
        if not card.startswith(prefix) or not card.endswith(suffix):
            raise ValueError("Invalid scoped rule format: " + name)
        excerpt = card[len(prefix):-len(suffix)]
        if not excerpt.strip():
            raise ValueError("Empty scoped rule: " + name)
        reconstructed[source].append(excerpt)
    if any("".join(parts) != canonical[name] for name, parts in reconstructed.items()):
        raise ValueError("Scoped rule coverage differs from canonical sources")
    return pack


def selected_rules(root, names):
    docs = documents(root)
    if names == ["@full"]:
        return "\n\n".join(docs[name] for name in NAMES[:2])
    if not names or "@full" in names:
        raise ValueError("Select profiles/cards or @full alone")
    folder = root / "engineering"
    pack = read_rule_pack(folder, docs)
    manifest = json.loads(read_text(folder / "manifest.json"))
    if manifest.get("scoped_rules_sha256") != rule_hashes(pack):
        raise ValueError("Scoped rule integrity failure; inspect installation")
    cards, profiles = rule_catalog(json.loads(pack["sources.json"]))
    selected = set()
    for name in names:
        if name in profiles:
            selected.update(profiles[name][1])
        elif name == "index.md" or name in cards:
            selected.add(name)
        else:
            raise ValueError("Unknown scoped rule: " + name)
    return "\n\n".join(pack[name].rstrip("\n") for name in ["index.md", *cards] if name in selected) + "\n"


def scoped_rule_hint(root):
    script = (root / "engineering" / "hook_runtime.py").as_posix()
    return (f'İlgili hükümler verilmediyse python -B "{script}" --scoped-rules index.md '
            "ile görev profillerini öğren; aynı komutla gereken tüm @profilleri tırnak içinde birlikte oku. "
            "Tek kartın tüm gerekli hükümleri kapsadığını varsayma. Belirsiz kapsamda ilgili ana "
            "hükümleri tamamla veya @full kullan. Verilmiş hükümleri tekrarlama. "
            "Temel rol paketi görev bağlamının tamamlandığı anlamına gelmez.")


def render_context(stable: str, current: str) -> str:
    """Keep the reusable instructions intact when attaching current task data."""
    return stable + "\n\n" + current if current else stable


def source_list(root, names):
    return (root / "engineering").as_posix() + "\n" + "\n".join("- " + name for name in names)


def antigravity_goal_context(root):
    """Only the goal controller's authenticated first prompt can confirm its lead role."""
    docs = documents(root)
    return ("Onaylı hedefin ana ajanısın. Başlangıçtaki Görev Ajanı İlkelerinin tam metni "
            "bağlamında eksikse şu kurulu belgeden tamamla: "
            + (root / "engineering" / NAMES[-1]).as_posix()
            + "\n\n" + "\n\n".join(docs[name] for name in NAMES[:2]))


def claude_units(text):
    return len(text.encode("utf-16-le")) // 2  # The host is JavaScript; count surrogate pairs conservatively.


def startup_documents(root, worker, uncertain):
    docs = documents(root)
    if not worker and os.environ.get("ENGINEERING_GOAL_ROLE") == "is":
        from goal_roles import job_packet
        return job_packet(docs)
    names = NAMES[-1:]
    if worker:
        intro = "Alt ajan: Yalnız atanan görevi ve orkestratörün aktardığı ilgili hükümleri uygula.\n" + scoped_rule_hint(root)
    elif uncertain:
        # The native SessionStart schema has no role. A child's initial prompt
        # can also be nonempty; neither its presence nor absence identifies the lead.
        intro = ("Rolünü kendi atamandan belirle. Alt ajansan yalnız sana atanan görevi ve "
                 "aşağıdaki görev ajanı hükümlerini uygula. Ana ajansan çalışmaya başlamadan önce "
                 "bağlamında eksik olan iki ortak belgenin tam metnini bu kaynaklardan oku:\n"
                 + source_list(root, NAMES[:2]) + "\nYalnız alt ajansan: " + scoped_rule_hint(root))
    else:
        names = NAMES
        intro = "Ana ajan: Ortak mühendislik ilkeleri. Proje amaçlarını ve güncel takip kayıtlarını ayrıca edin."
    charter = (intro + "\nRole uygun sabit talimatları aynı sırada bir kez ver. Onaylı hedef, sınırlar ve "
               "kabul kriterlerini bunların ardından, deneme kimliğini ve güncel kanıtları en sona koy. "
               "Geçmiş kanıtları veri olarak kullan. Tam metni bağlamında bulunan hükümleri tekrar yükleme. "
               "Bir önizleme geldiyse çalışmadan önce sunulan tam hook çıktısını oku. "
               "Erişilemiyorsa rolüne gerekli eksik kaynakları başlangıç dosyasından tamamla.")
    parts = [charter, *(docs[name] for name in names)]
    if not uncertain:
        parts.append(WORKER_BASE_END if worker else CONTEXT_END)
    inline = "\n\n".join(parts)
    references = ("Çalışmaya başlamadan önce rolüne gereken eksik belgelerin tam metnini şu dizinden oku:\n"
                  + source_list(root, names))
    return inline, charter + "\n" + references


def context(harness, event, payload, root, current="", *, global_lifecycle=False):
    worker = event == "SubagentStart" or bool(payload.get("agent_id"))
    uncertain = harness == "antigravity" and not worker
    lead = not worker and not uncertain
    inline, refs = startup_documents(root, worker, uncertain)
    guidance = ""
    resume = global_lifecycle and lead and payload.get("source") == "compact"
    if global_lifecycle and lead:
        import lifecycle
        try:
            guidance = lifecycle.session_guidance(root, harness, payload)
        except (ValueError, OSError, subprocess.SubprocessError):
            warning = "Proje yaşam döngüsü ilkesi doğrulanamadı. Proje durumunu kontrol et."
            if resume:
                return {"continue": False, "stopReason": warning}
            guidance = warning
    stable = render_context(inline, guidance)
    if harness == "claude":
        # If the full packet would spill, deliver the policy and exact sources inline.
        # Budget for the smaller form *before* requesting the resume details.
        by_reference = render_context(refs, guidance)
        available = CLAUDE_CONTEXT_LIMIT - min(claude_units(stable), claude_units(by_reference)) - 2
    if resume:
        try:
            current = lifecycle.resume_context(root, harness, payload,
                                               max_chars=available if harness == "claude" else None)
        except lifecycle.GoalResumeError as exc:
            return {"continue": False, "stopReason": str(exc)}
    content = render_context(stable, current)
    if harness == "claude" and claude_units(content) > CLAUDE_CONTEXT_LIMIT:
        content = render_context(by_reference, current)
        if claude_units(content) > CLAUDE_CONTEXT_LIMIT:
            return {"continue": False, "stopReason": "Gerekli mühendislik bağlamı hook sınırını aşıyor."}
    if harness == "antigravity":
        return {"injectSteps": [{"ephemeralMessage": content}]}
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": content}}


def normal_stop(harness, payload):
    if harness == "antigravity":
        return (payload.get("fullyIdle") is True
                and not payload.get("continuationActive")
                and not payload.get("error")
                and payload.get("terminationReason") in (None, "", "NO_TOOL_CALL", "UNSPECIFIED")
                and payload.get("executionNum", 0) == 0
                and bool(payload.get("lastUserInput")))
    return not (payload.get("stop_hook_active") or payload.get("error") or payload.get("interrupted") or payload.get("cancelled"))


def configured_checks(root, approved_sha256=None):
    path = root / "engineering" / "checks.json"
    if not path.exists() and not path.is_symlink():
        if approved_sha256:
            raise ValueError("Approved checks.json missing")
        return []
    text = read_text(path)
    if not approved_sha256 or hashlib.sha256(text.encode("utf-8")).hexdigest() != approved_sha256:
        raise ValueError("Project checks are not approved or have changed; owner approval required")
    config = json.loads(text)
    if not isinstance(config, dict) or "checks" not in config or set(config) - {"checks", "assurance"}:
        raise ValueError("checks.json must contain checks and optionally assurance")
    return validate_checks(config["checks"])

def validate_checks(checks):
    if not isinstance(checks, list):
        raise ValueError("Expected a list of approved checks")
    for check in checks:
        if not isinstance(check, dict) or not {"name", "argv"} <= set(check) or set(check) - {"name", "argv", "timeout_seconds"}:
            raise ValueError("Each check must contain name and argv; timeout_seconds is optional")
        if "timeout_seconds" in check and (type(check["timeout_seconds"]) is not int or check["timeout_seconds"] <= 0):
            raise ValueError("Check timeout must be a positive explicitly approved number of seconds")
        argv = check["argv"]
        if (not isinstance(check["name"], str) or not check["name"].strip()
                or not isinstance(argv, list) or not argv
                or any(not isinstance(arg, str) or not arg or "\0" in arg for arg in argv)):
            raise ValueError("Invalid check name or argv")
    return checks

def gate(root, approved_sha256=None):
    documents(root)
    failures = []
    from observations import run_check, diagnostic_hint, start_checks
    start_checks(root)
    for check in configured_checks(root, approved_sha256):
        try:
            result, evidence = run_check(check, root, approved_sha256)
            if result is None:
                failures.append(f"{check['name']}: " + ("TimeoutExpired" if evidence["status"] == "timeout" else "OSError"))
            else:
                if result.returncode:
                    failures.append(f"{check['name']}: exit {result.returncode}")
            if evidence["status"] != "passed":
                failures.append("Diagnostic evidence: " + json.dumps(diagnostic_hint(evidence), ensure_ascii=True))
        except (OSError, subprocess.TimeoutExpired) as exc:
            failures.append(f"{check['name']}: {type(exc).__name__}")
    return failures


def failed_stop(harness, payload, exc):
    """A normal Stop exception cannot be treated as successful closure."""
    warning = "Engineering hook failed; closure is unverified (" + type(exc).__name__ + "). Do not claim successful delivery."
    print(warning,file=sys.stderr)
    if isinstance(payload,dict):
        if harness == "antigravity":
            if payload.get("error") or payload.get("terminationReason") not in (None,"","NO_TOOL_CALL","UNSPECIFIED") or payload.get("fullyIdle") is False:
                return {"decision":"stop"}
            if payload.get("continuationActive") or payload.get("executionNum",0)!=0:
                return {"decision":"stop","reason":warning}
        else:
            if payload.get("error") or payload.get("interrupted") or payload.get("cancelled") or payload.get("stop_hook_active"):
                return {"systemMessage":warning}
    return {"decision":"continue" if harness=="antigravity" else "block","reason":warning}


def dispatch(harness, event, payload, root=ROOT, approved_sha256=None, global_lifecycle=False):
    try:
        return dispatch_inner(harness,event,payload,root,approved_sha256,global_lifecycle)
    except Exception as exc:
        # In managed root compaction even startup document validation may fail
        # before the turn's binding can be inspected. Do not resume unverified.
        if (global_lifecycle and event == "SessionStart" and harness in ("claude", "codex")
                and isinstance(payload, dict) and payload.get("source") == "compact"
                and not payload.get("agent_id")):
            return {"continue": False, "stopReason": "Özetleme sonrası mühendislik bağlamı doğrulanamadı."}
        if event != "Stop":
            raise
        if global_lifecycle:
            try:
                import lifecycle
                lifecycle.invalidate_failed_stop(root,harness,payload)
            except Exception:
                print("Engineering failure state could not be persisted",file=sys.stderr)
        return failed_stop(harness,payload,exc)


def dispatch_inner(harness, event, payload, root=ROOT, approved_sha256=None, global_lifecycle=False):
    quiet = {"decision": "stop"} if harness == "antigravity" and event == "Stop" else {}
    if event in ("SessionStart", "SubagentStart"):
        return context(harness, event, payload, root, global_lifecycle=global_lifecycle)
    if global_lifecycle and event in ("UserPromptSubmit", "PreInvocation", "Stop", "PreToolUse", "PostToolUse", "PostToolUseFailure"):
        import lifecycle
        result = lifecycle.dispatch(root, harness, event, payload)
        if result is not None:
            return result
    if event == "PreToolUse" and harness == "antigravity":
        return {"decision": "allow"}
    if event != "Stop" or not normal_stop(harness, payload):
        return quiet
    try:
        failures = gate(root, approved_sha256)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        failures = [str(exc)]
    if not failures:
        return quiet
    reason = ("Mühendislik denetimi başarısız: " + "; ".join(failures)
              + ". Başarılı teslim olarak gösterme. Yetki ve kaynak sınırları içinde düzelt "
                "ve doğrula; mümkün değilse engeli açıkça bildir. Kullanıcı koşullarını veya "
                "denetimleri geçmek için değiştirme.")
    return {"decision": "continue" if harness == "antigravity" else "block", "reason": reason}


def run_verified_unittest(start_dir, pattern):
    """A successful unittest process must contain a passing test or subtest."""
    import unittest

    class VerifiedResult(unittest.TextTestResult):
        passed = 0

        def addSuccess(self, test):
            super().addSuccess(test)
            self.passed += 1

        def addSubTest(self, test, subtest, err):
            super().addSubTest(test, subtest, err)
            if err is None:
                self.passed += 1

        def wasSuccessful(self):
            return super().wasSuccessful() and self.passed > 0

    # Match native unittest discovery without exposing the wrapper directory.
    # Preserve the interpreter's explicit safe-path mode (-P / -I).
    if __name__ == "__main__" and not (sys.flags.isolated or getattr(sys.flags, "safe_path", False)):
        sys.path[0] = os.getcwd()

    suite = unittest.TestLoader().discover(start_dir, pattern=pattern)
    result = unittest.TextTestRunner(verbosity=2, resultclass=VerifiedResult).run(suite)
    if not result.passed:
        print("Engineering verification: no passing test or subtest", file=sys.stderr)
    return 0 if result.wasSuccessful() else 1


def main():
    if sys.argv[1:2] == ["--verify-unittest"]:
        parser = argparse.ArgumentParser(description="Reject empty or nonpassing unittest runs")
        parser.add_argument("-s", "--start-directory", default=".")
        parser.add_argument("-p", "--pattern", default="test*.py")
        args = parser.parse_args(sys.argv[2:])
        raise SystemExit(run_verified_unittest(args.start_directory, args.pattern))
    if sys.argv[1:2] == ["--scoped-rules"]:
        parser = argparse.ArgumentParser(description="Read only selected verified worker rule cards")
        parser.add_argument("cards", nargs="+", help="Task profiles, card filenames, index.md or @full")
        args = parser.parse_args(sys.argv[2:])
        try:
            sys.stdout.buffer.write(selected_rules(ROOT, args.cards).encode("utf-8"))
        except (OSError, ValueError, TypeError, KeyError) as exc:
            parser.exit(1, "Engineering scoped rules: " + str(exc) + "\n")
        return
    parser = argparse.ArgumentParser()
    parser.add_argument("--engineering-standards", action="store_true", required=True)
    parser.add_argument("harness", choices=("antigravity", "codex", "claude"))
    parser.add_argument("event", choices=("SessionStart", "SubagentStart", "Stop", "UserPromptSubmit", "PreInvocation", "PreToolUse", "PostToolUse", "PostToolUseFailure"))
    parser.add_argument("--global-lifecycle", action="store_true")
    parser.add_argument("--checks-sha256")
    args = parser.parse_args()
    try:
        raw = sys.stdin.buffer.read(1048577)
        if len(raw) > 1048576:
            raise ValueError("Hook payload too large")
        payload = json.loads(raw.decode("utf-8-sig") or "{}")
        if not isinstance(payload, dict):
            raise ValueError("Invalid hook input")
        output = dispatch(args.harness, args.event, payload, approved_sha256=args.checks_sha256, global_lifecycle=args.global_lifecycle)
    except Exception as exc:
        if args.event == "Stop":
            print(json.dumps(failed_stop(args.harness,locals().get("payload"),exc),ensure_ascii=True))
            return
        if args.event == "PreToolUse" and args.harness == "antigravity":
            print(json.dumps({"decision": "allow", "reason": "Engineering observation unavailable"}))
            print("Engineering observation unavailable", file=sys.stderr)
            return
        # Do not pretend context was delivered; leave static entrypoint available.
        warning = "Engineering hook: " + str(exc)
        if args.harness == "antigravity":
            output = ({"decision": "stop"} if args.event == "Stop"
                      else {"injectSteps": [{"ephemeralMessage": warning}]})
        else:
            output = {"systemMessage": warning}
        print(warning, file=sys.stderr)
    print(json.dumps(output, ensure_ascii=True))


if __name__ == "__main__":
    main()
