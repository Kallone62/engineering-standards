"""Project Engine relationship and sequencing tests with fake Goal Engine attempts."""
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import goal
import lifecycle as life
import project
import project_runtime
import project_versions
from project_inputs import capture, existing_files, portable_decision_name, write_json
from project_plan import QUEUE, decision_rows, read_json, registry, sha_file
from project_runtime import SETUP, drive, load, ready_summary, sync_plan
from test_project_support import ProjectTestSupport


PRODUCT, SECOND, MIDDLE, FINAL = "Ürün özeti", "İkinci iş", "Ara kontrol", "Son kabul"
DECISION = "ürün tercihleri.md"
SPEC = "Ürün planı.txt"
QUESTIONS = "kullanıcı/Sorularım.data"
FINDINGS = "kanıtlar/Gözlemler.json"
INTAKE = "bildirimler.data"
REPAIRS = "kanıtlar/İyileştirmeler"
SYSTEM = "tasarım/Tercihler.data"
LOCATIONS = {"sorular": QUESTIONS, "bulgular": FINDINGS, "bulgu_girdileri": INTAKE,
             "devir": SPEC, "devir_bolumu": "Ürünü açma", "duzeltmeler": REPAIRS, "sistem_kararlari": SYSTEM}


class ProjectFixture(ProjectTestSupport, unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.repo = self.root / "sandbox"
        self.repo.mkdir()
        self.isolate_harness_fixture()
        # The real one reads the logs of this computer: a full subscription here would pause every test.
        self.enterContext(patch("usage_limits.full_until", return_value=0))

    def write(self, name, body):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
        return path

    def set_rows(self, rows, **fields):
        write_json(self.repo, QUEUE, {**registry(self.repo), **fields, "sira": rows})

    def make_plan(self, second=False, middle=True):
        for path in (QUESTIONS, FINDINGS, INTAKE):
            if not (self.repo / path).exists():
                write_json(self.repo, path, [])
        if not (self.repo / DECISION).exists():
            self.write(DECISION, "Ürün özet göstersin.\n")
        if not (self.repo / QUEUE).exists():
            write_json(self.repo, QUEUE, {"kararlar": [
                {"path": DECISION, "sha256": sha_file(self.repo / DECISION)}]})
        candidates = [(PRODUCT, [], "urun")]
        if second:
            candidates.append((SECOND, [], "urun"))
        if middle:
            candidates.append((MIDDLE, [name for name, _, _ in candidates], "ara-denetim"))
        candidates.append((FINAL, [], "son-denetim"))
        rows = []
        for index, (key, deps, kind) in enumerate(candidates):
            row = {"id": key, "spec": SPEC, "bolum": key,
                   "hedef": f"görev girişi {index}.json", "depends_on": deps}
            if kind != "urun":
                row.update(tur=kind, denetim="tam")
            else:  # Defaults stay unwritten, as in a real plan.
                row.update(sahiplik=[f"src/İş {index}.py"], karar_atiflari=[DECISION], neden="Kullanıcı bir bakışta görsün.")
            rows.append(row)
            write_json(self.repo, row["hedef"], {"objective": key, "constraints": [],
                       "acceptance_criteria": {"contract": "Davranış gözlendi"}})
        if not (self.repo / SPEC).exists():
            self.write(SPEC, "\n\n".join(f"## {row['id']}\nİlgili davranışı gözle." for row in rows)
                       + "\n\n## Ürünü açma\nUygulamayı yerelde aç. Açık sınır: yerel veri.\n")
        if not (self.repo / SYSTEM).exists():
            write_json(self.repo, SYSTEM, [
                {"id": "K1", "konu": "proje_duzeni", "karar": "Ortak ürün belgesi kullan.",
                 "gerekce": "Aynı gereksinim tek yerde güncellenir.", "hedefler": [PRODUCT],
                 "karar_atiflari": [DECISION], "elenen_secenekler": {"Ayrı belgeler": "Tekrar oluşturur."}},
                {"id": "K2", "konu": "is_bolumu", "karar": "Teslim denetimini ayır.",
                 "gerekce": "Ürün tamamlanınca bağımsız gözlem gerekir.", "hedefler": [FINAL],
                 "ilkeler": ["Bağımsız doğrulama"], "dayandigi_kararlar": ["K1"],
                 "elenen_secenekler": {}, "secenek_yok_gerekcesi": "Son denetim zorunlu."}])
        self.set_rows(self.seen_prototype(rows, QUESTIONS), kayitlar=dict(LOCATIONS), urun_kontrolleri=[
            {"name": "ürün testi", "argv": ["python", "-m", "unittest"]}])
        return rows

    def question(self, target=PRODUCT, answer=None):
        write_json(self.repo, QUESTIONS, [{"id": "Özetin yeri", "engelleyici": True, "hedefler": [target],
                   "secenekler": {"A": "Özet başlangıçta görünür.", "B": "Özet menü açılınca görünür."},
                   "yanit": answer}])

    def finding(self, key="bulgu-1"):
        return {"id": key, "spec": PRODUCT, "kusur": "Boş özette hata", "kanit": "Boş veri adımında gözlendi"}


class ProjectChecks(ProjectFixture):
    def test_setup_review_verifies_external_baseline_and_decisions(self):
        self.write("AGENTS.md", "original")
        baseline = existing_files(self.repo)
        self.make_plan()
        self.write("AGENTS.md", "original\nplan")
        binding = {"goal_id": "setup", "spec_sha256": "spec"}
        state = load(self.root, self.repo)
        state.update(setup={"action": "init"}, original_files=baseline, jobs={SETUP: binding},
                     inputs=goal.json_hash(decision_rows(self.repo)))
        project_runtime.store(self.root, self.repo, state)
        evidence = project.setup_review_evidence(self.root, self.repo, binding)
        self.assertEqual(evidence["original_files"]["baseline"], baseline)
        self.assertTrue(evidence["original_files"]["verified"])
        self.assertEqual(evidence["current_agents_md_sha256"], sha_file(self.repo / "AGENTS.md"))
        self.assertEqual(evidence["decision_records_verified"], decision_rows(self.repo))
        self.assertEqual(evidence["system_decisions_verified"], {"path": SYSTEM, "entries": read_json(self.repo, SYSTEM)})
        self.assertIsNone(project.setup_review_evidence(self.root, self.repo, {**binding, "goal_id": "other"}))
        self.write("AGENTS.md", "changed")
        with self.assertRaisesRegex(ValueError, "AGENTS.md"):
            project.setup_review_evidence(self.root, self.repo, binding)

    def test_revision_review_binds_findings_and_prior_contracts(self):
        self.make_plan()
        binding = {"goal_id": "revision", "spec_sha256": "spec"}
        state = load(self.root, self.repo)
        state.update(setup={"action": "revise"}, plan={PRODUCT: "old-contract"}, jobs={SETUP: binding},
                     inputs=goal.json_hash(decision_rows(self.repo)))
        project_runtime.store(self.root, self.repo, state)
        evidence = project.setup_review_evidence(self.root, self.repo, binding)
        self.assertNotIn("original_files", evidence)
        self.assertEqual(evidence["previous_contracts"], state["plan"])
        self.assertEqual(set(evidence["current_contracts"]), {PRODUCT, MIDDLE, FINAL})
        self.assertEqual(evidence["verified_findings"], [])
        write_json(self.repo, FINDINGS, [{"id": "forged"}])
        with self.assertRaisesRegex(ValueError, "Bulgu sicili"):
            project.setup_review_evidence(self.root, self.repo, binding)


    def setUp(self):
        super().setUp()
        self.rows = self.make_plan()

    def cli_check(self, lifecycle=False):
        captured = StringIO()
        with redirect_stdout(captured), redirect_stderr(captured):
            exit_code = project.check_command(self.repo, lifecycle)
        return exit_code, captured.getvalue()

    def reject(self, message, code=1):
        actual, output = self.cli_check()
        self.assertEqual(actual, code, output)
        self.assertIn(message, output)

    def test_arbitrary_paths_shared_spec_and_no_intermediate_audit(self):
        self.rows = self.make_plan(middle=False)
        self.assertEqual(self.cli_check()[0], 0)
        self.assertEqual({row["spec"] for row in self.rows}, {SPEC})
        self.assertFalse((self.repo / "proje").exists())

    def test_system_decision_relationships(self):
        first, second = read_json(self.repo, SYSTEM)
        for change, error in [
                ({"gerekce": " "}, "gerekçesi eksik"), ({"hedefler": ["?"]}, "hedefi"),
                ({"karar_atiflari": ["yok.md"]}, "dayanağı"), ({"karar_atiflari": []}, "dayanağı"),
                ({"dayandigi_kararlar": ["?"]}, "Bilinmeyen"), ({"id": "K2"}, "Yinelenen"),
                ({"gecersiz_kildigi": ["K2"]}, "döngü"), ({"elenen_secenekler": {}}, "seçenek")]:
            with self.subTest(change=change):
                write_json(self.repo, SYSTEM, [{**first, **change}, second])
                self.reject(error)

    def test_setup_requires_both_decision_topics(self):
        entries = read_json(self.repo, SYSTEM)
        for action in ("init", "revise"):
            for incomplete in ([], entries[:1]):
                with self.subTest(action=action, incomplete=incomplete):
                    write_json(self.repo, SYSTEM, incomplete)
                    with self.assertRaisesRegex(ValueError, "proje düzeni ve iş bölümü"):
                        project.check(self.repo, state={"setup": {"action": action}})
        locations = dict(LOCATIONS)
        del locations["sistem_kararlari"]
        self.set_rows(self.rows, kayitlar=locations)
        with self.assertRaisesRegex(ValueError, "Sistem kararları kaydı eksik"):
            project.check(self.repo, setup=True)

    def test_whole_document_without_headings_is_a_valid_spec(self):
        whole = "sözleşmeler/tek görev"
        self.write(whole, "Özet, boş veri geldiğinde de görüntülenir.")
        self.rows[0].pop("bolum")
        self.rows[0]["spec"] = whole
        self.set_rows(self.rows)
        self.assertEqual(self.cli_check()[0], 0)

    def test_decision_attribution_or_out_of_scope_reason(self):
        self.rows[0].pop("karar_atiflari")
        self.set_rows(self.rows)
        self.reject("Atıfsız karar dosyası")
        self.set_rows(self.rows, kapsam_disi={DECISION: ""})
        self.reject("gerekçesi eksik")
        self.set_rows(self.rows, kapsam_disi={DECISION: "İkinci sürüme ait."})
        self.assertEqual(self.cli_check()[0], 0)

    def test_registry_schema_and_path_escape(self):
        self.set_rows({"rows": self.rows})
        self.reject("Geçersiz sıra")
        self.set_rows([*self.rows, self.rows[0]])
        self.reject("Yinelenen sıra kimliği")
        for spec in ("../../escape.md", "sözleşmeler/CON.md"):
            with self.subTest(spec=spec):
                self.set_rows([{**self.rows[0], "spec": spec}, *self.rows[1:]])
                self.reject("Geçersiz proje yolu")

    def test_goal_requires_real_goal_engine_spec(self):
        write_json(self.repo, self.rows[0]["hedef"], {
            "objective": "Özet", "constraints": [], "acceptance_criteria": {}})
        self.reject(f"Geçersiz Goal Engine hedefi: {PRODUCT}")

    def test_missing_spec_and_section(self):
        self.rows[0]["spec"] = "yok.txt"
        self.set_rows(self.rows)
        self.reject("Eksik proje dosyası: yok.txt")
        self.rows[0].update(spec=SPEC, bolum="Böyle bir bölüm yok")
        self.set_rows(self.rows)
        self.reject("Belge bölümü bulunamadı")

    def test_placeholder_or_empty_section_cannot_pass(self):
        body = (self.repo / SPEC).read_text(encoding="utf-8")
        self.write(SPEC, body.replace(f"## {PRODUCT}\nİlgili davranışı gözle.", f"## {PRODUCT}\n{{{{örnek}}}}"))
        self.reject("Şablon yer tutucusu")
        self.write(SPEC, body.replace(f"## {PRODUCT}\nİlgili davranışı gözle.", f"## {PRODUCT}\n<!-- boş -->"))
        self.reject("Boş belge veya bölüm")

    def test_duplicate_ownership_including_windows_case(self):
        self.rows[1]["sahiplik"] = [self.rows[0]["sahiplik"][0].upper()]
        self.set_rows(self.rows)
        self.reject("Dosya sahipliği çakışıyor")

    def test_unknown_dependencies_and_cycle_are_distinct(self):
        self.rows[0]["depends_on"] = ["olmayan iş"]
        self.set_rows(self.rows)
        self.reject("Bilinmeyen bağımlılık")
        self.rows[0]["depends_on"] = [FINAL]
        self.set_rows(self.rows)
        self.reject("Hedef bağımlılıklarında döngü")

    def test_invalid_assurance_is_rejected(self):
        self.rows[0]["denetim"] = "hafif"
        self.set_rows(self.rows)
        self.reject("Geçersiz denetim alanı")

    def test_a_hand_written_screen_needs_the_users_words(self):
        for fields in ({}, {"sozler": []}, {"sozler": "Görünüş"}, {"sozler": [["yok.md", None]]}, {"sozler": [[["x"], None]]},
                       {"ekran": "evet", "sozler": [[DECISION, None]]}):
            with self.subTest(fields):
                self.set_rows([{**self.rows[0], "ekran": True, **fields}, *self.rows[1:]])
                self.reject(f"{PRODUCT}: ekran işinde (ekran: true) sozler alanına")
        self.set_rows([{**self.rows[0], "ekran": True, "sozler": [[DECISION, "Yok"]]}, *self.rows[1:]])
        self.reject("Belge bölümü bulunamadı")
        self.set_rows([{**self.rows[0], "ekran": True, "sozler": [[DECISION, None]]}, *self.rows[1:]])
        self.assertEqual(self.cli_check()[0], 0)

    def test_changed_decision_warns_with_distinct_exit(self):
        self.write(DECISION, "Başka davranış\n")
        self.reject(f"Kararlar değişti, revise gerekir: {DECISION}", 3)

    def test_blocking_question_has_product_choices_and_distinct_exit(self):
        self.question()
        self.reject(f"Kullanıcıya soru var. {QUESTIONS}", 2)
        self.assertEqual(self.cli_check(lifecycle=True)[0], 0)
        self.question(answer="A")
        self.assertEqual(self.cli_check()[0], 0)
        self.question(answer="yazım hatası")
        self.reject("Soru yanıtı kayıtlı seçenekle eşleşmiyor")
        self.question(target="olmayan iş")
        self.reject("Soru için geçersiz hedef bağı")

    def test_invalid_finding_and_unlinked_open_finding(self):
        write_json(self.repo, FINDINGS, [{"id": "bos"}])
        self.reject("Geçersiz bulgu kaydı")
        write_json(self.repo, FINDINGS, [{**self.finding(), "durum": "acik", "duzeltme": "yok"}])
        self.reject("Bulgunun geçerli düzeltme hedefi yok: bulgu-1")
        write_json(self.repo, FINDINGS, [])
        write_json(self.repo, INTAKE, [self.finding()])
        self.reject("Bağlı düzeltme hedefi bekleyen bulgu")
        self.assertEqual(self.cli_check(lifecycle=True)[0], 0)


def without_snapshots():
    """For a project folder that is no Git repository."""
    return [patch.object(project_versions, "now", return_value="d" * 40), patch.object(project_versions, "commit", return_value="d" * 40),
            patch.object(project_versions, "keep", side_effect=lambda repo, commit, name=None: commit),
            patch.object(project_versions, "snapshot_files", side_effect=lambda repo, commit: ({}, set())),
            patch.object(project_versions, "release"), patch.object(project_runtime, "sweep")]


class ProjectRun(ProjectFixture):
    def setUp(self):
        super().setUp()
        goal.configure_cli_output()  # The commands do this before any Turkish progress line.
        self.calls = []
        self.addCleanup(patch.stopall)
        patch.object(goal, "native_path", return_value=self.native_executable).start()
        patch.object(goal, "approval", side_effect=lambda root, repo:
                     (life.policy(root, repo) or {"checks_sha256": "a" * 64})["checks_sha256"]).start()
        patch.object(goal, "goal_base", return_value="b" * 40).start()
        for change in without_snapshots():
            change.start()
        patch.object(life, "project", return_value=self.repo).start()
        patch.object(life, "git", return_value=QUEUE.encode() + b"\0").start()
        patch.object(life, "prepare_submissions").start()
        patch.object(life, "fingerprint", side_effect=self.version).start()
        self.checks = patch.object(project_runtime, "configured_checks", return_value=[
            {"name": "ürün testi", "argv": ["python", "-m", "unittest"]}]).start()

    def test_init_and_run_require_memory_sync_before_harness(self):
        source = self.root / "owner.md"
        source.write_text("Owner decision")
        for action in ("init", "run"):
            if action == "run":
                self.install_plan()
            args = project.parser().parse_args([action, "--harness", "codex", "--minutes", "1"]
                                               + (["--decisions", str(source)] if action == "init" else []))
            with patch.object(life.assurance, "synchronize", return_value={
                    "status": "pending", "reason": "Unexpected memory origin"}), patch.object(
                        project, "drive", side_effect=AssertionError("harness started")) as drive:
                with self.assertRaisesRegex(ValueError, "origin", msg=action):
                    project.execute(self.root, self.repo, args, time.monotonic())
                drive.assert_not_called()

    def install_plan(self, second=False):
        self.make_plan(second=second)
        state = load(self.root, self.repo)
        state["inputs"] = goal.json_hash(decision_rows(self.repo))
        state["jobs"][SETUP] = {"goal_id": "c" * 64}
        sync_plan(self.root, self.repo, state, finished=SETUP, setup=True)
        return state

    def test_work_dropped_after_the_final_audit_began_opens_the_audit_again(self):
        for chosen, audits in ((None, 2), ("kapali", 1)):
            with self.subTest(mode=chosen):
                self.calls.clear()
                state = {**self.install_plan(), "review_mode": chosen}
                self.assertEqual(self.run_queue(state)["status"], "ready")
                state = load(self.root, self.repo)
                state["onaysiz"] = {"f" * 64: ["a", "b", "f" * 64, "unborn"]}
                self.assertEqual(self.run_queue(state)["status"], "ready")
                self.assertEqual([call[0] for call in self.calls].count(FINAL), audits)
                state = load(self.root, self.repo)
                self.assertEqual(bool(state["onaysiz"]), chosen == "kapali")
                self.assertEqual("1 oturumun değişikliklerini hiçbir denetçi görmedi" in ready_summary(self.repo, state), chosen == "kapali")
                project_runtime.journal_path(self.root, self.repo).unlink()
                goal.state_path(self.root, self.repo).unlink()

    def test_dropped_work_stays_on_record_until_its_taker_was_reviewed(self):
        for history, left in (([{"unreviewed": True}], {"eski": ["a", "b", "c"]}), ([{}], {})):
            with self.subTest(left=left):
                state = self.install_plan()
                state["onaysiz"] = {"eski": ["a", "b", "c"]}
                state["jobs"][PRODUCT] = {"goal_id": "e" * 64, "devraldi": ["eski"]}
                sync_plan(self.root, self.repo, state, finished=PRODUCT, history=history)
                self.assertEqual(state["onaysiz"], left)
                life.state_dir(self.root).joinpath(project_runtime.journal_path(self.root, self.repo).name).unlink()

    def attempt(self, root, repo, native, deadline):
        self.calls.append((native["spec"]["objective"], deadline))
        return self.receipt(native)

    def test_verified_system_decisions_only_grow(self):
        self.install_plan()
        state = load(self.root, self.repo)
        first, second = read_json(self.repo, SYSTEM)
        updated = {**first, "id": "K3", "karar": "Belgeleri ayır.", "gecersiz_kildigi": ["K1"]}
        write_json(self.repo, SYSTEM, [first, second, updated])
        with redirect_stdout(StringIO()):
            self.assertEqual(project.check_command(self.repo, state=state), 0)
        sync_plan(self.root, self.repo, state)
        for entries in ([{**first, "gerekce": "Başka neden"}, second, updated], [first, second],
                        [second, first, updated]):
            write_json(self.repo, SYSTEM, entries)
            with self.assertRaisesRegex(ValueError, "içeriği veya sırası değiştirildi"):
                project.check(self.repo, state=load(self.root, self.repo))

    def test_legacy_plan_without_system_decisions(self):
        rows = self.make_plan()
        locations = dict(LOCATIONS)
        del locations["sistem_kararlari"]
        self.set_rows(rows, kayitlar=locations)
        state = load(self.root, self.repo)
        state.update(inputs=goal.json_hash(decision_rows(self.repo)), paths=locations,
                     plan=project_runtime.contracts(self.repo, {row["id"]: row for row in rows}))
        with redirect_stdout(StringIO()):
            self.assertEqual(project.check_command(self.repo, state=state), 0)
        self.assertEqual(len(project.snapshot(self.repo, state)["sira"]), len(rows))
        self.assertEqual(self.run_queue(state)["status"], "ready")

    def run_queue(self, state, attempt=None, deadline=None):
        with patch.object(goal, "run_attempt", side_effect=attempt or self.attempt), redirect_stdout(StringIO()):
            return drive(self.root, self.repo, state, "codex",
                         deadline if deadline is not None else time.monotonic() + 120)

    def test_init_and_revise_use_same_setup_and_owner_budget(self):
        decision = self.write(DECISION, "# Tasarım\nÜrün özet göstersin.\n")
        self.understood(decision)
        args = project.parser().parse_args(["init", "--no-research", "--decisions", str(decision),
                                           "--harness", "codex", "--minutes", "2"])
        def setup(root, repo, native, deadline):
            if self.is_setup_attempt(native):
                self.make_plan()
            return self.attempt(root, repo, native, deadline)
        output = StringIO()
        started = time.monotonic()
        with patch.object(goal, "run_attempt", side_effect=setup), redirect_stdout(output):
            self.assertEqual(project.execute(self.root, self.repo, args, started), 0, output.getvalue())
        self.assertEqual(self.status_report(output.getvalue())["status"], "ready")
        self.assertEqual([objective for objective, _ in self.calls[1:]], [PRODUCT, MIDDLE, FINAL])
        for _, deadline in self.calls:
            self.assertAlmostEqual(deadline, started + 120, delta=0.1)
        previous = load(self.root, self.repo)
        self.calls.clear()
        feedback = self.write("geri.md", "Bir satır daha göster.\n")
        args = project.parser().parse_args(["revise", "--feedback", str(feedback), "--minutes", "1"])
        def revise(root, repo, native, deadline):
            if self.is_setup_attempt(native):
                rows = registry(repo)["sira"]
                rows[0]["karar_atiflari"].append("geri.md")
                self.set_rows(rows)
            return self.attempt(root, repo, native, deadline)
        output = StringIO()
        started = time.monotonic()
        with patch.object(goal, "run_attempt", side_effect=revise), redirect_stdout(output):
            self.assertEqual(project.execute(self.root, self.repo, args, started), 0, output.getvalue())
        self.assertEqual(self.status_report(output.getvalue())["status"], "ready")
        self.assertIn("geri.md", self.calls[0][0])
        self.assertEqual([objective for objective, _ in self.calls[1:]], [PRODUCT, MIDDLE, FINAL])
        for _, deadline in self.calls:
            self.assertAlmostEqual(deadline, started + 60, delta=0.1)
        self.assertNotEqual(previous["plan"][PRODUCT], load(self.root, self.repo)["plan"][PRODUCT])

    def test_init_preserves_existing_layout_and_appends_to_agents(self):
        decision = self.write(DECISION, "Ürün özet göstersin.\n")
        self.understood(decision)
        source = self.write("mevcut düzen/eski.py", "DATA = 1\n")
        agents = self.write("AGENTS.md", "# Mevcut proje\n\nBu düzeni koru.\n")
        original = agents.read_bytes()
        args = project.parser().parse_args(["init", "--no-research", "--decisions", str(decision),
                                            "--harness", "codex", "--minutes", "2"])
        def setup(root, repo, native, deadline):
            if self.is_setup_attempt(native):
                self.make_plan()
                with agents.open("ab") as handle:
                    handle.write(b"\nSee .engineering-project.json.\n")
            return self.attempt(root, repo, native, deadline)
        output = StringIO()
        with patch.object(goal, "run_attempt", side_effect=setup), redirect_stdout(output):
            self.assertEqual(project.execute(self.root, self.repo, args, time.monotonic()), 0, output.getvalue())
        self.assertEqual(self.status_report(output.getvalue())["status"], "ready")
        self.assertEqual(agents.read_bytes(), original + b"\nSee .engineering-project.json.\n")
        self.assertEqual(source.read_text(encoding="utf-8"), "DATA = 1\n")
        self.assertEqual(list(self.repo.rglob("eski.py")), [source])

    def test_init_rejects_moved_or_rewritten_existing_files(self):
        self.make_plan()
        source = self.write("var olan/ürün.txt", "Özgün ürün.\n")
        agents = self.write("AGENTS.md", "Özgün talimat.\n")
        state = {"original_files": existing_files(self.repo), "inputs": None}
        for path, action in ((source, "move"), (source, "rewrite"), (agents, "rewrite")):
            with self.subTest(path=path.name, action=action), ExitStack() as restore:
                original = path.read_bytes()
                moved = path.with_suffix(".moved")
                if action == "move":
                    path.rename(moved)
                    restore.callback(moved.rename, path)
                else:
                    restore.callback(path.write_bytes, original)
                    path.write_bytes(b"replacement\n")
                output = StringIO()
                with redirect_stderr(output):
                    code = project.check_command(self.repo, True, state)
                self.assertEqual(code, 1, output.getvalue())
                self.assertIn(path.relative_to(self.repo).as_posix(), output.getvalue())
                self.assertIn("mevcut dosyayı değiştirdi veya taşıdı", output.getvalue())

    def test_setup_cannot_claim_success_after_overwriting_existing_file(self):
        decision = self.write(DECISION, "Ürün özeti göster.\n")
        self.understood(decision)
        existing = self.write("mevcut/ürün.py", "DATA = 1\n")
        args = project.parser().parse_args(["init", "--no-research", "--decisions", str(decision),
                                            "--harness", "codex", "--minutes", "2"])
        def unsafe_setup(root, repo, native, deadline):
            if self.is_setup_attempt(native):
                self.make_plan()
                existing.write_text("DATA = 2\n", encoding="utf-8")
            return self.attempt(root, repo, native, deadline)
        output = StringIO()
        with patch.object(goal, "run_attempt", side_effect=unsafe_setup), redirect_stdout(output):
            self.assertEqual(project.execute(self.root, self.repo, args, time.monotonic()), 1)
        report = self.status_report(output.getvalue())
        self.assertEqual(report["status"], "blocked")
        self.assertIn("mevcut dosyayı değiştirdi veya taşıdı: mevcut/ürün.py", report["reason"])
        self.assertEqual(load(self.root, self.repo)["plan"], {})

    def test_capture_uses_one_copy(self):
        local = self.write("kararlar/yerel.md", "Yerel karar")
        external = self.root / "Ürün Tasarımı.MD"
        external.write_text("Dış karar", encoding="utf-8")
        records = capture(self.repo, [local, external, local.parent])
        self.assertEqual(len(records), 2)
        self.assertEqual(next(row["path"] for row in records if row["source"] is None), "kararlar/yerel.md")
        copied = next(row for row in records if row["source"])
        self.assertEqual(copied["path"], "alinan-kararlar/Ürün Tasarımı.MD")
        self.assertEqual(copied["source"], str(external))
        self.assertEqual(copied["sha256"], sha_file(external))
        self.assertEqual(sha_file(self.repo / copied["path"]), sha_file(external))

    def test_external_decision_case_collision_keeps_both_original_contents(self):
        first = self.root / "Özet.md"
        first.write_text("İlk karar", encoding="utf-8")
        other = self.root / "other"
        other.mkdir()
        second = other / "ÖZET.MD"
        second.write_text("İkinci karar", encoding="utf-8")
        initial = capture(self.repo, [first])
        records = capture(self.repo, [second], existing=initial)
        original, renamed = records
        self.assertEqual(original["path"], "alinan-kararlar/Özet.md")
        self.assertRegex(renamed["path"], r"^alinan-kararlar/ÖZET-[0-9a-f]{8}\.MD$")
        self.assertEqual((self.repo / original["path"]).read_bytes(), first.read_bytes())
        self.assertEqual((self.repo / renamed["path"]).read_bytes(), second.read_bytes())
        self.assertEqual(renamed["source"], str(second))
        self.assertEqual(renamed["sha256"], sha_file(second))
        self.assertEqual(capture(self.repo, [first, second], existing=records), records)

    def test_external_decision_name_sanitizes_for_windows(self):
        self.assertEqual(portable_decision_name("Ürün: plan?.md"), "Ürün- plan-.md")
        self.assertEqual(portable_decision_name("CON.MD"), "_CON.MD")

    def test_fake_completion_without_receipt_never_advances(self):
        state = self.install_plan()
        def forged(root, repo, native, deadline):
            row = self.attempt(root, repo, native, deadline)
            row.pop("receipt_identity")
            return row
        result = self.run_queue(state, forged)
        self.assertEqual(result["status"], "blocked")
        self.assertIn("tamamlanma makbuzu", result["reason"])
        self.assertEqual([call[0] for call in self.calls], [PRODUCT])
        self.assertEqual(load(self.root, self.repo)["done"], {})

    def test_product_goal_requires_approved_product_check(self):
        state = self.install_plan()
        self.checks.return_value = [{"name": "yapı", "argv": [
            sys.executable, "project.py", "check", "--lifecycle"]}]
        result = self.run_queue(state)
        self.assertEqual(result["status"], "blocked")
        self.assertIn("onaylı bir ürün testi", result["reason"])
        self.assertEqual(self.calls, [])
        self.assertEqual(load(self.root, self.repo)["done"], {})

    def test_forged_receipt_identity_never_advances(self):
        state = self.install_plan()
        def forged(root, repo, native, deadline):
            row = self.attempt(root, repo, native, deadline)
            row["receipt_identity"]["goal_id"] = "0" * 64
            return row
        result = self.run_queue(state, forged)
        self.assertEqual(result["status"], "blocked")
        self.assertIn("tamamlanma makbuzu", result["reason"])
        self.assertEqual([call[0] for call in self.calls], [PRODUCT])
        self.assertEqual(load(self.root, self.repo)["done"], {})

    def test_owner_question_yields_active_slot_and_independent_goals_run(self):
        state = self.install_plan(second=True)
        def ask(root, repo, native, deadline):
            if native["spec"]["objective"] == PRODUCT:
                self.calls.append((PRODUCT, deadline))
                self.question()
                return self.receipt(native, completed=False)
            return self.attempt(root, repo, native, deadline)
        self.assertEqual(self.run_queue(state, ask)["status"], "owner_question")
        self.assertEqual([x[0] for x in self.calls], [PRODUCT, SECOND])
        self.assertEqual(set(load(self.root, self.repo)["done"]), {SECOND})
        self.question(answer="B")
        self.assertEqual(self.run_queue(load(self.root, self.repo))["status"], "ready")
        self.assertEqual([x[0] for x in self.calls], [PRODUCT, SECOND, PRODUCT, MIDDLE, FINAL])

    def test_final_findings_correct_recheck_and_share_one_deadline(self):
        state = self.install_plan()
        cutoff = time.monotonic() + 120
        def audit(root, repo, native, deadline):
            objective = native["spec"]["objective"]
            if objective == FINAL and not any(call[0] == FINAL for call in self.calls):
                self.calls.append((objective, deadline))
                write_json(repo, INTAKE, [self.finding()])
                return self.receipt(native, finding={"criterion": "scope", "lens": "quality",
                    "description": f"[spec:{PRODUCT}] Sayı yanlış", "evidence": "Gösterilen sayı",
                    "kind": "finding"})
            if objective.startswith(("bulgu-", "review-")):
                self.assertEqual(sum(call[0] == FINAL for call in self.calls), 1)
                self.assertTrue(any(row["durum"] == "acik" for row in read_json(repo, FINDINGS)))
            return self.attempt(root, repo, native, deadline)
        result = self.run_queue(state, audit, cutoff)
        self.assertEqual(result["status"], "ready", result)
        objectives = [value for value, _ in self.calls]
        self.assertEqual(objectives[:3], [PRODUCT, MIDDLE, FINAL])
        self.assertEqual(len(objectives), 6)
        self.assertEqual(objectives[-1], FINAL)
        self.assertTrue(any(value.startswith("bulgu-1") for value in objectives[3:-1]))
        self.assertTrue(any(value.startswith("review-") for value in objectives[3:-1]))
        for _, deadline in self.calls:
            self.assertAlmostEqual(deadline, cutoff, delta=0.1)
        self.assertEqual({row["durum"] for row in read_json(self.repo, FINDINGS)}, {"kapali"})
        repairs = [row for row in registry(self.repo)["sira"] if row.get("tur") == "duzeltme"]
        self.assertEqual(len(repairs), 2)
        self.assertTrue(all(row["spec"].startswith(REPAIRS + "/") for row in repairs))
        summary = ready_summary(self.repo, load(self.root, self.repo))
        for expected in ("geri bildirim bekleniyor", "Uygulamayı yerelde aç.", "'Büyük iş bitince' bölümünü izle."):
            self.assertIn(expected, summary)

    def test_incomplete_final_yields_to_repairs_and_stalled_repair_stays_open(self):
        state = self.install_plan()
        def audit(root, repo, native, deadline):
            objective = native["spec"]["objective"]
            if objective == FINAL or objective.startswith("bulgu-"):
                self.calls.append((objective, deadline))
                if objective == FINAL:
                    write_json(repo, INTAKE, [self.finding()])
                return self.receipt(native, completed=False)
            return self.attempt(root, repo, native, deadline)
        patch.object(project_runtime, "approve_product").start()
        self.assertEqual((result := self.run_queue(state, audit))["status"], "stalled", result)
        self.assertEqual([x[0] for x in self.calls[:3]], [PRODUCT, MIDDLE, FINAL])
        self.assertTrue(any(x[0].startswith("bulgu-1") for x in self.calls[3:]))
        self.assertEqual(read_json(self.repo, FINDINGS)[0]["durum"], "acik")
        pending = load(self.root, self.repo)
        self.assertNotIn(FINAL, pending["done"])
        with self.assertRaisesRegex(ValueError, "Ürün özeti için"):
            ready_summary(self.repo, pending)
        self.assertEqual(self.run_queue(pending)["status"], "ready")
        self.assertEqual(self.calls[-1][0], FINAL)
        self.assertEqual(read_json(self.repo, FINDINGS)[0]["durum"], "kapali")

    def test_a_tool_error_that_repeats_waits_for_the_user_without_another_model_or_plan(self):
        state = self.install_plan()
        error = goal.assurance.ToolFailed("Independent Codex session failed: input_too_large")
        def refused(root, repo, native, deadline):
            self.calls.append((native["spec"]["objective"], deadline))
            return {"status": "unverified", "version": str(len(self.calls)), "failures": [str(error)], "results": {},
                    "tool_error": {"message": str(error), "same": error.same}}
        with patch.object(goal.time, "sleep"):
            for count in (3, 4):  # The user's next run tries once and finds the same error.
                result = self.run_queue(state, refused)
                self.assertEqual((result["status"], len(self.calls)), ("blocked", count), result)
                self.assertIn("input_too_large", result["reason"])
                state = load(self.root, self.repo)
                self.assertFalse(state.get("raised") or state["setup"])
        self.assertEqual(self.run_queue(state)["status"], "ready")

    def test_budget_and_pause_do_not_start_next_goal(self):
        state = self.install_plan()
        result = self.run_queue(state, deadline=time.monotonic() - 1)
        self.assertEqual(result["status"], "budget_exhausted")
        self.assertEqual(self.calls, [])
        def pause(root, repo, native, deadline):
            life.save(goal.pause_path(root, repo), {"goal_id": native["goal_id"]})
            return self.attempt(root, repo, native, deadline)
        result = self.run_queue(load(self.root, self.repo), pause)
        self.assertEqual(result["status"], "paused")
        self.assertEqual([call[0] for call in self.calls], [PRODUCT])
        self.assertEqual(set(load(self.root, self.repo)["done"]), {PRODUCT})

    def test_product_edit_after_ready_requires_new_final_audit(self):
        state = self.install_plan()
        self.assertEqual(self.run_queue(state)["status"], "ready")
        self.write("src/yeni.py", "DATA = 1\n")
        self.assertEqual(self.run_queue(load(self.root, self.repo))["status"], "ready")
        self.assertEqual([call[0] for call in self.calls], [PRODUCT, MIDDLE, FINAL, FINAL])


if __name__ == "__main__":
    unittest.main()
