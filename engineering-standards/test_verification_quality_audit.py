"""One-shot verification quality audit; mutations only touch temporary copies.

Baseline and each mutant run existing, unchanged tests; a failure must be
an assertion, not a crash. Scope is targeted modules, not a global score.
"""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
CASES = json.loads("[[\"L01\",\"lifecycle/storage.py\",\"if status == \\\"rejected\\\":\",\"if False:\",\"test_assurance\",\"Reddedilen bilginin geri çağrılması\"],[\"L02\",\"lifecycle/state_machine.py\",\"if value.get(\\\"nonce\\\") != nonce or \",\"if \",\"test_lifecycle\",\"Eski turn token kabulü\"],[\"L05\",\"lifecycle/gates.py\",\"if current != value[\\\"before\\\"] and not checks:\",\"if False:\",\"test_lifecycle\",\"Değişen proje için kontrol zorunluluğunun kaldırılması\"],[\"L06\",\"lifecycle/gates.py\",\"if not value.get(\\\"reflection\\\") or value.get(\\\"reflection_version\\\") != current:\",\"if not value.get(\\\"reflection\\\"):\",\"test_lifecycle\",\"Eski reflection sürümünün kabulü\"],[\"L07\",\"lifecycle/gates.py\",\"if value[\\\"sync\\\"][\\\"status\\\"] != \\\"synced\\\":\",\"if False:\",\"test_lifecycle\",\"Senkronize edilmemiş hafızanın başarılı sayılması\"],[\"A01\",\"assurance.py\",\"data.get(\\\"request_sha256\\\") != key or \",\"\",\"test_assurance\",\"Eski bağımsız inceleme sonucunun kabulü\"],[\"A02\",\"assurance.py\",\"if digest(p.read_bytes()) != config[\\\"sha256\\\"]:\",\"if False:\",\"test_assurance\",\"Değiştirilmiş reviewer kabulü\"],[\"A03\",\"assurance.py\",\"if data[\\\"verdict\\\"] != \\\"pass\\\":\",\"if False:\",\"test_assurance\",\"Olumsuz Codex kararının kabulü\"],[\"A04\",\"assurance.py\",\"if not isinstance(proof, str) or not proof.strip():\",\"if False:\",\"test_assurance\",\"Eksik bağımsız kanıt kabulü\"],[\"A05\",\"assurance.py\",\"if not set(outgoing) <= set(pending):\",\"if False:\",\"test_assurance\",\"Onaysız commit push\"],[\"A06\",\"assurance.py\",\"if digest(p.read_bytes()) != approved[name]:\",\"if False:\",\"test_assurance\",\"İnceleme sonrası değiştirilen notun kabulü\"],[\"A07\",\"assurance.py\",\"if outgoing and incoming:\",\"if False:\",\"test_assurance\",\"Ayrışmış geçmiş kontrolünün kaldırılması\"],[\"H01\",\"hook_runtime.py\",\"if hashlib.sha256(text.encode(\\\"utf-8\\\")).hexdigest() != manifest[\\\"documents\\\"][name]:\",\"if False:\",\"test_hooks\",\"Değiştirilmiş standart metni\"],[\"H02\",\"hook_runtime.py\",\"if not approved_sha256 or hashlib.sha256(text.encode(\\\"utf-8\\\")).hexdigest() != approved_sha256:\",\"if False:\",\"test_hooks test_lifecycle\",\"Onaysız/değişmiş kontrol komutu\"],[\"H03\",\"hook_runtime.py\",\"if result.returncode:\",\"if False:\",\"test_hooks\",\"Başarısız hook kontrolünün kabulü\"],[\"O01\",\"observations.py\",\"if dest.exists() or dest.is_symlink():\",\"if False:\",\"test_observations\",\"Tekrarlı gözlem kaydı\"],[\"O02\",\"observations.py\",\"if tree_files != {name: (info[\\\"mode\\\"], info[\\\"oid\\\"]) for name, info in data[\\\"files\\\"].items()}:\",\"if False:\",\"test_observations\",\"Checkpoint manifest uyuşmazlığı\"],[\"O03\",\"observations.py\",\"if len(raw) != info[\\\"size\\\"] or digest(raw) != info[\\\"sha256\\\"]:\",\"if False:\",\"test_observations\",\"Checkpoint içerik bütünlüğü kontrolü\"],[\"I01\",\"install.py\",\"if content is None or digest(content) != previous[\\\"documents\\\"][name]:\",\"if False:\",\"test_install\",\"Yerel doküman değişikliği yok sayılır\"],[\"I02\",\"install.py\",\"if existing is not None and digest(existing) != previous[\\\"startup_sha256\\\"]:\",\"if False:\",\"test_install\",\"Değiştirilmiş startup bloğu\"],[\"I03\",\"install.py\",\"if previous is None and existing is not None and digest(existing) != hashes[name]:\",\"if False:\",\"test_install\",\"Yönetilmeyen dosyanın üzerine yazma\"],[\"M01\",\"install_memory.py\",\"if meta.get(\\\"visibility\\\") != \\\"PRIVATE\\\" or meta.get(\\\"nameWithOwner\\\", \\\"\\\").lower() != repo.lower():\",\"if False:\",\"test_memory\",\"Public hafıza reposunun kabulü\"],[\"M02\",\"install_memory.py\",\"if not target.is_relative_to(destination.resolve()):\",\"if False:\",\"test_memory\",\"Arşiv path traversal\"],[\"M03\",\"install_memory.py\",\"if not isinstance(excluded, list) or \\\"agents_block\\\" not in excluded:\",\"if False:\",\"test_memory\",\"Companion modunun kabulü\"],[\"M04\",\"install_memory.py\",\"if digest != SHA256:\",\"if False:\",\"test_memory\",\"Paket hash uyuşmazlığı\"],[\"C01\",\"hook_config.py\",\"if not path.is_file() or json.loads(path.read_text(encoding=\\\"utf-8-sig\\\")) != json.loads(expected):\",\"if False:\",\"test_hooks\",\"Eksik/yanlış hook konfigürasyonunun kabulü\"]]")

# Additional current guards; not reconstructions of the three undocumented original candidates.
CASES.extend([
    [
        "S01",
        "lifecycle/state_machine.py",
        "or envelope[\"schema\"] != 1 or envelope[\"token\"] != token or envelope[\"version\"] != current):",
        "or envelope[\"schema\"] != 1 or envelope[\"token\"] != token):",
        "test_lifecycle",
        "Eski proje sürümüne ait öğrenim teklifinin kabulü"
    ],
    [
        "S02",
        "lifecycle/state_machine.py",
        "if actual.get(\"source\") != source or actual.get(\"sha256\") != item[\"expected_sha256\"]:",
        "if actual.get(\"source\") != source:",
        "test_lifecycle",
        "Eski hafıza notu sürümüyle düzenleme"
    ],
    [
        "L08",
        "lifecycle/gates.py",
        "if _storage.fingerprint(repo) != current:\n                failures.append(\"Project changed during checks; evidence is stale\")",
        "if False:\n                failures.append(\"Project changed during checks; evidence is stale\")",
        "test_lifecycle",
        "Kontroller sırasında değişen proje için kanıtın kabulü"
    ]
])

# Context coverage controls: a source hash alone must not accept incomplete cards.
CASES.extend([
    ("R01", "hook_runtime.py", 'if any("".join(parts) != canonical[name] for name, parts in reconstructed.items()):',
     "if False:", "test_scoped_rules", "Eksik veya tekrar eden kural kartlarının kabulü"),
    ("R02", "hook_runtime.py", 'if pack["index.md"] != rule_index(cards, profiles):',
     "if False:", "test_scoped_rules", "Katalogla uyumsuz yönlendirme indeksinin kabulü"),
])

# Goal-specific negative controls: prove the new completion and receipt gates
# are discriminating, not merely exercised on their happy path.
CASES.extend([
    ["G01", "review_findings.py",
     'if (receipt.get("verified_version") != version',
     'if (False',
     "test_goal", "Eski goal doğrulama sürümünün kabulü"],
    ["G02", "review_findings.py",
     'if all(v == "pass" for v in result["results"].values())',
     'if any(v == "pass" for v in result["results"].values())',
     "test_goal", "Kısmi hedefin tamamlanmış sayılması"],
    ["G03", "goal.py",
     'if locator.with_suffix(".ambiguous").exists():',
     'if False:',
     "test_goal", "Belirsiz goal receipt kabulü"],
    ["G04", "review_findings.py",
     'if receipt["status"] != "verified":',
     'if False:',
     "test_goal", "Doğrulanmamış goal kapanışının kabulü"],
    ["R03", "lifecycle/review_evidence.py",
     'common = storage.git(repo, "merge-base", base, head).strip().decode("ascii")', 'common = base',
     "test_lifecycle.ReviewEvidenceTests.test_nonancestor_and_stale_collection_are_insufficient",
     "İlişkisiz tabanın kabulü"],
    ["R04", "lifecycle/review_evidence.py",
     'if storage.fingerprint(repo) != expected_version or goal_base(repo) != head:',
     'if goal_base(repo) != head:',
     "test_lifecycle.ReviewEvidenceTests.test_nonancestor_and_stale_collection_are_insufficient",
     "Toplama sırasında bayatlayan çalışma ağacı kanıtının kabulü"],
    ["F01", "review_findings.py", 'identity = _hash([key, source])', 'identity = _hash(key)',
     "test_review_findings.FindingTests.test_finding_id_binds_exact_source_receipt",
     "Bulgu kimliğinin kaynak makbuzuna bağlı olmaması"],
    ["G05", "review_findings.py", 'if not isinstance(learning, str) or not learning.strip():', 'if False:',
     "test_goal.GoalTests.test_complete_receipt_requires_valid_learning_when_goal_bound",
     "Bağlı hedefte öğrenim kanıtı olmadan tamamlama"],
    ["L09", "lifecycle/gates.py", '0 < code != 0xC000013A', 'code != 0',
     "test_lifecycle.LifecycleTests.test_check_only_reports_nonzero_exit_without_running_other_checks",
     "Kesilen check-only sürecinin tamamlanmış sayılması"],
    ["C02", "autonomy.py", 'raise CIRejected("Candidate CI did not pass")',
     'raise ValueError("Candidate CI did not pass")',
     "test_autonomy.AutonomyTests.test_failed_ci_cleans_only_exact_validation_ref",
     "Kesin CI reddinin geçici kanıt kaybı sayılması"],
])

# External project discovery must use the project, not the installed runtime directory.
CASES.append(("U01", "hook_runtime.py", "sys.path[0] = os.getcwd()",
              "pass", "test_unittest_gate", "Harici proje import yolunun ve modül izolasyonunun bozulması"))

def run(root, modules):
    try:
        p = subprocess.run([sys.executable, "-B", "-m", "unittest", *modules.split()],
                           cwd=root / "engineering-standards", capture_output=True,
                           text=True, encoding="utf-8", errors="replace",
                           # Windows lifecycle fixtures perform many real Git subprocesses;
                           # a slow hosted runner needs well over the usual 140 seconds.
                           timeout=420 if sys.platform == "win32" else 90)
    except subprocess.TimeoutExpired:
        return "TIMEOUT", ""
    output = p.stdout + p.stderr
    if p.returncode == 0:
        return "PASS", output
    if "ERROR:" in output or "FAIL:" not in output:
        return "ERROR", output
    return "ASSERTION_FAILURE", output

class VerificationQualityAudit(unittest.TestCase):
    def test_audit(self):
        counts = {}
        results = []
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            shutil.copytree(HERE.parent, root, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc"))
            baselines = {}
            for case_id, file, old, new, modules, purpose in CASES:
                if modules not in baselines:
                    status, output = run(root, modules)
                    baselines[modules] = status
                    print("BASELINE", modules, status, flush=True)
                    if status != "PASS":
                        print(output[-3000:], flush=True)
                if baselines[modules] != "PASS":
                    outcome = "BASELINE_FAILED"
                else:
                    target = root / "engineering-standards" / file
                    original = target.read_bytes()
                    # Match logical source lines on both CRLF and LF checkouts.
                    text = original.decode("utf-8").replace("\r\n", "\n")
                    if text.count(old) != 1:
                        outcome = "INVALID_MUTANT"
                    else:
                        try:
                            target.write_bytes(text.replace(old, new, 1).encode("utf-8"))
                            try:
                                compile(target.read_bytes(), str(target), "exec")
                            except SyntaxError:
                                outcome = "INVALID_MUTANT"
                            else:
                                status, output = run(root, modules)
                                outcome = {"PASS": "SURVIVED", "ASSERTION_FAILURE": "KILLED"}.get(status, status)
                                if outcome == "KILLED":
                                    print("FAILURES", case_id, [line for line in output.splitlines() if line.startswith("FAIL:")], flush=True)
                                elif outcome != "SURVIVED":
                                    print(output[-3000:], flush=True)
                        finally:
                            target.write_bytes(original)
                counts[outcome] = counts.get(outcome, 0) + 1
                results.append({"id": case_id, "file": file, "purpose": purpose, "tests": modules, "result": outcome})
                print("AUDIT", json.dumps(results[-1], ensure_ascii=True), flush=True)
        valid = counts.get("KILLED", 0) + counts.get("SURVIVED", 0)
        print("AUDIT_SUMMARY", json.dumps({"counts": counts, "total": len(CASES),
              "mutation_score": counts.get("KILLED", 0) / valid if valid else None}), flush=True)
        self.assertEqual(counts.get("KILLED", 0), len(CASES), "Audit contains survivors or inconclusive cases; see AUDIT lines")

if __name__ == "__main__":
    unittest.main()
