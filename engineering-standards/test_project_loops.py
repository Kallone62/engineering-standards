"""Finishing loops with real repositories, real checks, and stand-ins for the auditor and the worker."""
from contextlib import nullcontext, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from unittest.mock import patch

import goal
import goal_roles
import lifecycle as life
import plan_files
import project
import project_loop_audit
import project_loop_copy
import project_loop_work
import project_loops
import project_orchestrator
import write_guard
from observations import OUTPUT
from project_inputs import write_json
from project_loop_audit import AUDIT, AUDIT_SCHEMA, SCOUT, profile
from project_loop_git import branch, dirty, head
from project_plan import QUEUE, check, questions, queue_rows, read_json, record_paths, sha_file
from project_runtime import contracts, load, store
import test_plan_files
import test_project
from test_project import DECISION, QUESTIONS
from test_project_roles import only_own_tests

FIXED_QUESTIONS = ("Açık var mı?", "Sızıntı var mı?")
OWN_QUESTION = "Özet başkasına görünür mü?"
SOURCE, IGNORE, CHECKS = "src/İş 0.py", ".gitignore", "engineering/checks.json"
CHECK = "import pathlib, sys; sys.exit('BOZUK' in pathlib.Path('src/İş 0.py').read_text(encoding='utf-8'))"
NEEDS_DATA = CHECK.replace("sys.exit(", "sys.exit(not pathlib.Path('veri/kasa.db').exists() or ")


def finding(text, changes=""):
    return {"kusur": text, "yer": SOURCE + ":1", "kanit": "satırda duruyor", "degisen": changes}


@only_own_tests
class Loops(test_project.ProjectRun):
    def setUp(self):
        real_git, real_project = life.git, life.project
        super().setUp()
        patch.object(life, "git", side_effect=real_git).start()
        patch.object(life, "project", side_effect=real_project).start()
        patch.object(goal.time, "sleep").start()
        patch.object(project_loops, "profile", return_value={
            "konu": "güvenlik", "sorular": list(FIXED_QUESTIONS), "urune_ozel": "Neresi?"}).start()
        self.answers, self.audits, self.jobs = {}, [], []
        self.work = lambda names, turn: self.fix("temiz\n")
        self.wake.side_effect = self.audit

    def again(self):
        """A fixture of its own for the next case of a test."""
        patch.stopall()
        self.setUp()
        self.product()

    def git(self, *args, place=None):
        return subprocess.run(["git", "-C", str(place or self.repo), "-c", "user.name=K", "-c", "user.email=k@localhost", "-c", "core.quotepath=false",
                               *args], check=True, capture_output=True, text=True, encoding="utf-8").stdout.strip()

    def product(self, code=CHECK):
        """A finished product, committed by its owner."""
        self.git("init", "--quiet")
        self.write(CHECKS, json.dumps({"checks": [{"name": "ürün testi", "argv": [sys.executable, "-X", "utf8", "-c", code]}], "assurance": {
            "decision_records": [], "reviewer": {"kind": "python", "path": str(self.reviewer), "sha256": sha_file(self.reviewer)}}}))
        life.enable(self.root, self.repo, approve=True)
        state = self.install_plan()
        self.write(SOURCE, "ilk\n")
        self.assertEqual(self.run_queue(state)["status"], "ready")
        self.git("add", "-A")
        self.git("commit", "--quiet", "-m", "Ürün")
        self.calls.clear()

    def ignored(self, name, text):
        """A file of the owner that Git does not keep."""
        path = self.write(name, text)
        with (self.repo / IGNORE).open("a", encoding="utf-8") as handle:
            handle.write("/" + name.split("/")[0] + "\n")
        self.git("add", IGNORE)
        self.git("commit", "--quiet", "-m", "Yok say")
        return path

    def needy(self):
        """A product whose check needs data that is not in the copy, so that corrections are tried in the product."""
        self.write("veri/kasa.db", "müşteri kaydı")
        self.write(IGNORE, "/veri\n")
        self.product(NEEDS_DATA)

    def put(self, name, text):
        """What the worker writes, in its copy."""
        path = self.place / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        return path

    def fix(self, text):
        self.put(SOURCE, text)

    def said(self, name):
        return (self.repo / name).read_text(encoding="utf-8")

    def copies(self):
        return [path for path in (self.root / "engineering-state/hazirlama").glob("*/*") if path.name != "saklanan"]

    def files(self):
        """Every file of the product with its content, but for Git's own."""
        return {path.relative_to(self.repo).as_posix(): path.read_bytes() for path in self.repo.rglob("*")
                if path.is_file() and ".git" not in path.relative_to(self.repo).parts}

    def history(self):
        """Every content that is anywhere in the product's repository."""
        names = [line.split()[0] for line in self.git("cat-file", "--batch-all-objects", "--batch-check").splitlines() if " blob " in line]
        return b"\n".join(subprocess.run(["git", "-C", str(self.repo), "cat-file", "blob", name], capture_output=True, check=True).stdout
                          for name in names)

    def audit(self, agent, executable, text, timeout, system, *, project, schema):
        """The auditor's stand-in: each question answers its rounds one after the other, then finds nothing."""
        sent = json.loads(text)
        self.assertNotEqual(project, self.repo)
        self.assertNotIn(self.repo.name, str(project) + text + system)
        self.seen = {path.relative_to(project).as_posix() for path in Path(project).rglob("*") if ".git" not in path.relative_to(project).parts}
        if system == SCOUT:
            self.audits.append("kâşif")
            return {"sorular": [OWN_QUESTION, FIXED_QUESTIONS[0].upper()]}  # The second one is asked already.
        self.assertEqual((system, schema), (AUDIT, AUDIT_SCHEMA))
        self.audits.append(sent["soru"])
        self.sent = sent
        rounds = self.answers.get(sent["soru"], [])
        said = rounds.pop(0) if rounds else {}
        if isinstance(said, Exception):
            raise said
        return {"bulgular": said.get("bulgular", []), "onceki": [
            {"id": row["id"], "durum": said.get("onceki", "giderildi"), "kanit": "baktım", "degisen": ""}
            for row in sent["giderildi_denen"]]}

    def attempt(self, root, repo, native, deadline):
        if native.get("role") != goal_roles.JOB or "urun_ayni" not in native["spec"]["acceptance_criteria"]:
            return super().attempt(root, repo, native, deadline)
        self.assertNotEqual(repo, self.repo)
        names = [key for key in native["spec"]["acceptance_criteria"] if key.startswith("guvenlik-")]
        self.jobs.append(names)
        self.native, self.place = native, repo
        if isinstance(row := self.work(names, len(native["history"]) + 1), dict):
            return row
        if broken := [*project_loop_work.failing(root, repo).values()]:
            return {"status": "unverified", "version": self.version(repo), "failures": broken, "results": {},
                    "failed_checks": [{"check_id": "a", "output_sha256": "b", "message": broken[0]}]}
        return self.receipt(native)

    def loop(self, name="guvenlik"):
        args = project.parser().parse_args(["loop", name, "--minutes", "5"])
        self.output = StringIO()
        with patch.object(goal, "run_attempt", side_effect=self.attempt), redirect_stdout(self.output):
            return project.execute(self.root, self.repo, args, time.monotonic())

    def close(self):
        self.output = StringIO()
        with redirect_stdout(self.output):
            return project.execute(self.root, self.repo, project.parser().parse_args(["loop", "--close"]), time.monotonic())

    def past(self):
        return load(self.root, self.repo)["donguler"][-1]

    def states(self):
        return {name: row["durum"] for name, row in self.past()["bulgular"].items()}

    def cut_off(self, text="yarım\n"):
        def work(names, turn):
            self.fix(text)
            raise goal.TurnInterrupted("kesildi")
        self.finds_one(work)
        self.assertEqual(self.loop(), 1)
        self.work = lambda names, turn: self.fix("tamam\n")

    def test_separate_audits_one_worker_and_an_end_when_they_find_nothing(self):
        self.product()
        self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Anahtar açıkta")]}], OWN_QUESTION: [{"bulgular": [finding("Kapı açık")]}]}
        self.assertEqual(self.loop(), 0, self.output.getvalue())
        every = [*FIXED_QUESTIONS, OWN_QUESTION]
        self.assertEqual(self.audits, ["kâşif", *every, *every])
        self.assertEqual(self.jobs, [["guvenlik-1-1", "guvenlik-1-2"]])
        self.assertEqual((self.past()["sonuc"], self.past()["tur"]), ("temiz", 2))
        self.assertEqual(set(self.states().values()), {"giderildi"})
        for text in ("Hazırlama döngüsü bitti: guvenlik", "Düzeltilen", "Anahtar açıkta", "Kapı açık"):
            self.assertIn(text, self.output.getvalue())
        self.assertEqual(dirty(self.repo), [])
        self.assertEqual(self.git("log", "-2", "--format=%s").splitlines(), ["Hazırlama döngüsü: guvenlik-1-1, guvenlik-1-2 giderildi", "Ürün"])
        state = load(self.root, self.repo)
        self.assertEqual((state["dongu"], state["jobs"], state["last"]["status"]), (None, {}, "ready"))
        self.audits.clear()
        self.assertEqual(self.loop(), 0)  # Another loop may follow.

    def test_what_changes_the_product_is_asked_and_the_rest_goes_on(self):
        self.product()
        self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Giriş yok", "Açılışta şifre sorulur."), finding("Anahtar açıkta")]}]}
        self.assertEqual(self.loop(), 2, self.output.getvalue())
        self.assertEqual(self.jobs, [["guvenlik-1-2"]])
        self.assertEqual(self.states(), {"guvenlik-1-1": "soruldu", "guvenlik-1-2": "giderildi"})
        opened = questions(self.repo, queue_rows(self.repo)[0], record_paths(self.repo))
        self.assertEqual(opened["guvenlik-1-1"]["secenekler"]["Yapılsın"], "Açılışta şifre sorulur.")
        self.assertFalse(opened["guvenlik-1-1"]["engelleyici"])
        self.assertIn("Sana sorulan", self.output.getvalue())
        self.assertIn({"kusur": "Giriş yok", "durum": "soruldu"}, self.sent["bilinen"])
        self.assertEqual(dirty(self.repo), [])
        self.loop()  # The question holds up no other loop, which hears that it was asked.
        self.assertIn({"kusur": "Giriş yok", "durum": "soruldu"}, self.sent["bilinen"])

    def test_the_same_finding_a_third_time_stops_the_loop(self):
        self.product()
        self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("İnatçı")]}, {"onceki": "suruyor"}, {"bulgular": [finding(" inatçı ")]}]}
        self.work = lambda names, turn: self.fix(f"deneme {len(self.jobs)}\n")
        self.assertEqual(self.loop(), 1)
        self.assertEqual((self.past()["sonuc"], len(self.jobs)), ("takildi", 2))
        self.assertEqual(self.states(), {"guvenlik-1-1": "acik"})
        self.assertIn("Açık kalan", self.output.getvalue())

    def test_a_cut_off_audit_goes_on_where_it_stopped_and_nothing_else_runs_meanwhile(self):
        self.product()
        self.answers = {FIXED_QUESTIONS[1]: [ValueError("bağlantı koptu")]}
        self.assertEqual(self.loop(), 1)
        self.assertIn("bağlantı koptu", self.reason())
        with self.assertRaisesRegex(ValueError, "guvenlik hazırlama döngüsü açık"):
            self.loop("temiz-kod")
        for command in (["run", "--minutes", "1"], ["revise", "--feedback-text", "Başka."]):
            with self.assertRaisesRegex(ValueError, "guvenlik hazırlama döngüsü açık"):
                project.execute(self.root, self.repo, project.parser().parse_args(command), time.monotonic())
        self.audits.clear()
        self.assertEqual(self.loop(), 0, self.output.getvalue())
        self.assertEqual(self.audits, [FIXED_QUESTIONS[1], OWN_QUESTION])

    def test_what_an_earlier_loop_asked_goes_to_no_worker_until_the_owner_says_yes(self):
        self.product()
        self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Giriş yok", "Şifre sorulur.")]}]}
        self.assertEqual(self.loop(), 2)
        rows = [row for row in read_json(self.repo, QUESTIONS)]
        for answer, jobs in ((None, []), ("Kalsın", []), ("Yapılsın", [["guvenlik-4-1"]])):
            with self.subTest(answer):
                write_json(self.repo, QUESTIONS, [{**row, "yanit": answer} if row["id"] == "guvenlik-1-1" else row for row in rows])
                if dirty(self.repo):
                    self.git("commit", "--quiet", "-am", "Cevap")
                self.jobs.clear()
                self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("giriş  YOK")]}]}
                self.assertEqual(self.loop(), 0, self.output.getvalue())
                self.assertEqual(self.jobs, jobs)

    def test_the_worker_hears_what_was_asked_now_and_before(self):
        self.product()
        self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Giriş yok", "Şifre sorulur.")]}]}
        self.loop()
        self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Süre yok", "Oturum kapanır."), finding("Kötü")]}]}
        self.loop()
        told = next(text for text in self.native["spec"]["constraints"] if "bunlara dokunma" in text)
        self.assertIn("Giriş yok", told)
        self.assertIn("Süre yok", told)

    def test_an_unanswered_question_is_told_again_until_it_is_answered(self):
        self.product()
        self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Giriş yok", "Şifre sorulur.")]}]}
        self.loop()
        self.assertEqual(self.loop(), 0)
        self.assertIn("cevabını bekliyor", self.output.getvalue())
        self.assertIn("- guvenlik-1-1: Giriş yok", self.output.getvalue())
        write_json(self.repo, QUESTIONS, [{**row, "yanit": "Kalsın"} if row["id"] == "guvenlik-1-1" else row for row in read_json(self.repo, QUESTIONS)])
        self.git("commit", "--quiet", "-am", "Cevap")
        self.loop()
        self.assertNotIn("cevabını bekliyor", self.output.getvalue())

    def test_one_auditor_who_says_it_changes_the_product_is_enough(self):
        for first, second in (("", "Şifre sorulur."), ("Şifre sorulur.", "")):
            with self.subTest(first=first):
                self.again()
                self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Giriş yok", first)]}],
                                FIXED_QUESTIONS[1]: [{"bulgular": [finding("Giriş yok", second)]}]}
                self.assertEqual(self.loop(), 2, self.output.getvalue())
                self.assertEqual((self.jobs, self.states()), ([], {"guvenlik-1-1": "soruldu"}))
                self.assertEqual(self.past()["bulgular"]["guvenlik-1-1"]["degisen"], "Şifre sorulur.")

    def rejected(self, names, turn):
        self.fix("sözde düzeltme\n")
        version = self.version(self.place)
        return {"status": "unverified", "version": version, "failures": ["ret"], "results": {}, "review_context_sha256": "c",
                "review_feedback": {"blocking_reason": "Kusur duruyor", "findings": "", "evidence": {}, "verdict": "fail", "version": version}}

    def unmet(self, names, turn):
        self.fix("sözde düzeltme\n")
        return self.receipt(self.native, outcomes={names[0]: "insufficient"})

    def test_a_correction_the_reviewer_keeps_refusing_is_never_accepted(self):
        for work in (self.rejected, self.unmet):
            with self.subTest(work.__name__):
                self.again()
                self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Kötü")]}]}
                self.work = work
                self.assertEqual(self.loop(), 1)
                self.assertEqual((self.states(), self.past()["sonuc"]), ({"guvenlik-1-1": "duzeltilemedi"}, "kalan"))
                self.assertEqual((self.repo / SOURCE).read_text(encoding="utf-8"), "ilk\n")

    def test_another_open_goal_or_a_submodule_keeps_the_loop_from_starting(self):
        self.product()
        spec = {"objective": "x", "constraints": [], "acceptance_criteria": {"a": "b"}}
        native = goal.create(self.root, self.repo, spec, 5, "codex", self.native_executable)
        with self.assertRaisesRegex(ValueError, "başka bir Goal Engine hedefi açık"):
            self.loop()
        goal.store(self.root, self.repo, {**native, "status": "abandoned"})
        self.git("update-index", "--add", "--cacheinfo", "160000," + self.git("rev-parse", "HEAD") + ",alt")
        self.git("commit", "--quiet", "-m", "Alt proje")
        (self.repo / "alt").mkdir()
        with self.assertRaisesRegex(ValueError, "submodule.*alt"):
            self.loop()

    def test_closing_keeps_what_was_corrected_and_tells_what_was_not_looked_at(self):
        self.product()
        self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Anahtar açıkta")]}, {"bulgular": [finding("Giriş yok", "Şifre sorulur.")]}],
                        FIXED_QUESTIONS[1]: [{}, ValueError("koptu")]}
        self.assertEqual(self.loop(), 1)
        self.assertEqual(self.close(), 0)
        said = self.output.getvalue()
        for text in ("Düzeltilen\n- guvenlik-1-1: Anahtar açıkta", "Açık kalan\n- guvenlik-1-2: Giriş yok (Şifre sorulur.)",
                     "yeniden)\n- " + FIXED_QUESTIONS[1] + "\n- " + OWN_QUESTION):
            self.assertIn(text, said)
        self.assertNotIn("Sana sorulan", said)  # It never reached the record of questions.
        self.assertNotIn("Commit edilmemiş", said)
        self.assertEqual((self.repo / SOURCE).read_text(encoding="utf-8"), "temiz\n")
        self.assertEqual(dirty(self.repo), [])

    def test_closing_before_the_first_audit_and_without_an_open_loop(self):
        self.product()
        with self.assertRaisesRegex(ValueError, "Açık hazırlama döngüsü yok"):
            self.close()
        self.wake.side_effect = ValueError("koptu")
        self.assertEqual(self.loop(), 1)
        with patch.dict(os.environ, {goal.ENV: "x"}), self.assertRaisesRegex(ValueError, "managed goal"):
            self.close()  # A worker cannot close the loop it works for.
        self.assertEqual(self.close(), 0)
        self.assertIn("hiçbir denetim yapılmadı", self.output.getvalue())

    def test_a_loop_needs_its_profile_and_time_and_closing_takes_neither(self):
        for command in (["loop"], ["loop", "guvenlik"], ["loop", "--minutes", "5"], ["loop", "guvenlik", "--close"]):
            with self.subTest(command), self.assertRaisesRegex(ValueError, "Kapatmak için yalnız"):
                project.execute(self.root, self.repo, project.parser().parse_args(command), time.monotonic())

    def test_an_answer_that_skips_an_earlier_finding_is_no_clean_audit(self):
        self.product()
        self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Kötü")]}]}
        whole = self.audit
        self.wake.side_effect = lambda *args, **options: {**whole(*args, **options), "onceki": []}
        self.assertEqual(self.loop(), 1)
        reason = self.reason()
        self.assertIn("önceki bulguların hepsine cevap verilmedi", reason)
        self.assertIsNotNone(load(self.root, self.repo)["dongu"])

    def test_it_starts_only_on_a_finished_committed_product_that_passes_its_checks(self):
        self.install_plan()
        with self.assertRaisesRegex(ValueError, "yalnız bitmiş üründe"):
            self.loop()
        self.git("add", "-A") if (self.repo / ".git").exists() else None
        self.product()
        self.write("kullanıcının.txt", "benim\n")
        with self.assertRaisesRegex(ValueError, "Kaydedilmemiş: kullanıcının.txt"):
            self.loop()
        self.write(SOURCE, "BOZUK\n")
        self.git("add", "-A")
        self.git("commit", "--quiet", "-m", "Bozuk")
        with self.assertRaisesRegex(ValueError, "döngü başlamadan da"):
            self.loop()
        state = load(self.root, self.repo)
        state["setup"] = {"action": "revise"}
        store(self.root, self.repo, state)
        with self.assertRaisesRegex(ValueError, "açık tur"):
            self.loop()
        self.assertIsNone(load(self.root, self.repo).get("dongu"))
        self.assertEqual(self.audits, [])

    def reason(self):
        return self.output.getvalue().splitlines()[-1].partition(": ")[2]

    def finds_one(self, work):
        self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Kötü")]}]}
        self.work = work

    def test_the_copy_holds_what_git_follows_and_nothing_else_and_cannot_push(self):
        self.product()
        self.ignored("veri/kasa.db", "müşteri kaydı")
        self.ignored(".env", "GIZLI=1")
        looked = {}

        def work(names, turn):
            looked.update(files={path.relative_to(self.place).as_posix() for path in self.place.rglob("*") if path.is_file()},
                          remotes=self.git("remote", place=self.place), told=goal.prompt_for({**self.native, "attempt": "a", "prompt_format": 4}),
                          config=(self.place / ".git/config").read_text(encoding="utf-8"))
            self.fix("yeni\n")
        self.finds_one(work)
        self.assertEqual(self.loop(), 0, self.output.getvalue())
        self.assertIn(SOURCE, looked["files"])
        self.assertFalse([name for name in looked["files"] | self.seen if "kasa.db" in name or name.endswith(".env")])
        self.assertEqual(looked["remotes"], "")
        self.assertNotIn(self.repo.name, looked["config"] + looked["told"])
        self.assertFalse(self.place.is_relative_to(self.repo))

    def test_the_worker_is_a_job_without_web_that_keeps_off_the_projects_records(self):
        self.product()
        self.finds_one(lambda names, turn: self.fix("yeni\n"))
        self.loop()
        self.assertEqual(self.native["role"], goal_roles.JOB)
        self.assertTrue(self.native["review"])
        self.assertNotIn("web", self.native["desk"]["araclar"])
        self.assertIn("kayit", self.native["desk"])  # It also closes the web of Codex.
        with patch.dict(os.environ, goal_roles.environment(self.native)):
            for name, refused in ((SOURCE, False), ("yeni.py", False), (IGNORE, False), (DECISION, True), (QUEUE, True), (QUESTIONS, True)):
                payload = {"tool_name": "Write", "cwd": str(self.place), "tool_input": {"file_path": str(self.place / name)}}
                self.assertEqual(bool(write_guard.decide("PreToolUse", payload, self.place)), refused, name)

    def test_nothing_the_worker_does_with_files_reaches_the_products_data_or_history(self):
        def packs(names, turn):
            with tarfile.open(self.place / "yedek.tar", "w") as handle:
                handle.add(self.place / "src", "src")

        def copies(names, turn):
            shutil.copytree(self.place / "src", self.place / "kopya")

        def moves(names, turn):
            (self.place / "src").rename(self.place / "kaynak")

        def removes(names, turn):
            shutil.rmtree(self.place / "src")
        for work, there in ((packs, "yedek.tar"), (copies, "kopya/İş 0.py"), (moves, "kaynak/İş 0.py"), (removes, None)):
            with self.subTest(work.__name__):
                self.again()
                patch.object(project_loop_work, "configured_checks", return_value=[]).start()
                data = {name: self.ignored(name, "müşteri kaydı " + name) for name in ("veri/kasa.db", "dist/tek.db", "out/tek.db")}
                self.finds_one(work)
                self.assertEqual(self.loop(), 0, self.output.getvalue())
                for name, path in data.items():
                    self.assertEqual(path.read_text(encoding="utf-8"), "müşteri kaydı " + name)
                self.assertNotIn("müşteri kaydı".encode(), self.history())
                self.assertEqual((self.repo / SOURCE).exists(), work in (packs, copies))
                self.assertTrue(there is None or (self.repo / there).is_file())
                self.assertEqual(dirty(self.repo), [])

    def test_a_correction_that_does_not_hold_leaves_no_trace_in_either_place_of_checks(self):
        for needy in (False, True):
            with self.subTest(needy=needy):
                patch.stopall()
                self.setUp()
                self.needy() if needy else self.product()
                before, files = self.git("rev-parse", "HEAD"), self.files()

                def work(names, turn):
                    self.fix("BOZUK deneme\n")
                    self.put("yeni/ad.py", "BOZUK yeni dosya\n")
                self.finds_one(work)
                self.assertEqual(self.loop(), 1)
                self.assertEqual(self.states(), {"guvenlik-1-1": "duzeltilemedi"})
                self.assertEqual(len(self.jobs), 3)  # The correction and two attempts to mend it.
                self.assertEqual((self.git("rev-parse", "HEAD"), self.files(), dirty(self.repo)), (before, files, []))
                self.assertFalse((self.repo / "yeni").exists())
                self.assertNotIn(b"BOZUK deneme", self.history())
                self.assertIn("Ürünü bozmadan düzeltemediğim", self.output.getvalue())
                self.assertIn("ürün testi: exit 1", self.output.getvalue())
                self.assertEqual(self.copies(), [])

    def test_a_correction_that_holds_is_one_commit_in_either_place_of_checks(self):
        for needy, said in ((False, "commit atma, aynı dosyaları kaydetme"), (True, "yalnız üründe denenecek: ürün testi")):
            with self.subTest(needy=needy):
                patch.stopall()
                self.setUp()
                self.needy() if needy else self.product()
                self.finds_one(lambda names, turn: self.fix("BOZUK\n" if len(self.jobs) < 3 else "düzgün\n"))
                self.assertEqual(self.loop(), 0, self.output.getvalue())
                self.assertIn(said, self.output.getvalue())
                self.assertEqual((len(self.jobs), self.states()), (3, {"guvenlik-1-1": "giderildi"}))
                self.assertEqual(self.said(SOURCE), "düzgün\n")
                self.assertEqual(self.git("log", "--format=%s").splitlines()[0], "Hazırlama döngüsü: guvenlik-1-1 giderildi")
                self.assertEqual(len(self.git("log", "--format=%s", "--grep=Hazırlama").splitlines()), 1)
                self.assertEqual((dirty(self.repo), self.copies()), ([], []))

    def test_the_worker_hears_what_the_products_check_said(self):
        self.needy()
        self.finds_one(lambda names, turn: self.fix("BOZUK\n"))
        self.loop()
        self.assertIn("Önceki deneme tutmadı: ürün testi: exit 1", "\n".join(self.native["spec"]["constraints"]))

    def test_the_worker_is_shown_the_output_of_its_own_copy_and_never_that_of_the_product(self):
        says = "data = pathlib.Path('veri/kasa.db'); print('x' * 99999, data.exists() and data.read_text(encoding='utf-8')); "
        for code in (CHECK, NEEDS_DATA):  # Tried in the copy, and tried in the product.
            with self.subTest(code=code):
                patch.stopall()
                self.setUp()
                self.write("veri/kasa.db", "müşteri kaydı")
                self.write(IGNORE, "/veri\n")
                self.product(code.replace("sys.exit(", says + "sys.exit(", 1))
                self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Bir"), finding("İki")]}]}
                heard, shown = [], []

                def work(names, turn):
                    heard.append("\n".join(self.native["spec"]["constraints"]))
                    for row in self.native["history"]:
                        shown.extend(OUTPUT.findall(" ".join(row["failures"])))
                        self.assertGreater((self.place / shown[-1]).stat().st_size, 99999)
                    for path in (self.place / ".engineering-submissions").glob("*.txt"):
                        self.assertNotIn("müşteri", path.read_text(encoding="utf-8"))
                    self.fix("BOZUK\n")
                self.work = work
                self.assertEqual(self.loop(), 1)
                self.assertEqual(bool(shown), code == CHECK)
                self.assertIn("Önceki deneme tutmadı: ürün testi: exit 1", heard[-1])
                self.assertFalse(OUTPUT.search("\n".join(heard)))  # Nobody is sent to a file they cannot open.
                self.assertFalse(OUTPUT.search(self.output.getvalue().rpartition("Ürüne alınmadı")[2]))

    def test_checks_of_the_product_do_not_meet_what_an_earlier_round_said(self):
        self.product(CHECK.replace("sys.exit(", "print('neden'); sys.exit(", 1))
        self.write(SOURCE, "BOZUK\n")
        self.assertEqual(list(project_loop_work.failing(self.root, self.repo)), ["ürün testi"])
        old = self.write(".engineering-submissions/kontrol-0123456789abcdef.txt", "eski")
        project_loop_work.failing(self.root, self.repo)
        self.assertFalse(old.exists())

    def test_the_whole_reason_of_a_refused_correction_reaches_the_next_worker(self):
        self.product()
        self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Bir"), finding("İki")]}]}
        reason, told = "gerekçe " * 200 + "sonu", []

        def work(names, turn):
            told.append("\n".join(self.native["spec"]["constraints"]))
            return None if len(names) == 1 else {
                "status": "unverified", "version": "v", "failures": [reason], "results": {}, "failed_checks": [{"check_id": "a", "message": "x"}]}
        self.work = work
        self.loop()
        self.assertIn("Önceki deneme tutmadı: " + reason, told[-1])

    def test_only_the_finding_that_breaks_the_product_is_left_out(self):
        self.product()
        self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Kötü"), finding("İyi")]}]}

        def work(names, turn):
            if "guvenlik-1-1" in names:
                self.fix("BOZUK\n")
            else:
                self.put("src/iyi.py", "iyi\n")
        self.work = work
        self.assertEqual(self.loop(), 1, self.output.getvalue())
        both, bad, good = ["guvenlik-1-1", "guvenlik-1-2"], ["guvenlik-1-1"], ["guvenlik-1-2"]
        self.assertEqual(self.jobs, [*[both] * 3, *[bad] * 3, good])
        self.assertEqual(self.states(), {"guvenlik-1-1": "duzeltilemedi", "guvenlik-1-2": "giderildi"})
        self.assertEqual((self.said(SOURCE), self.said("src/iyi.py")), ("ilk\n", "iyi\n"))

    def test_a_correction_that_touches_the_projects_records_is_not_taken(self):
        self.product()
        before = self.files()
        self.finds_one(lambda names, turn: self.put(DECISION, "Başka karar\n"))
        self.loop()
        self.assertEqual(self.past()["sonuc"], "kalan")
        self.assertIn(DECISION, self.past()["bulgular"]["guvenlik-1-1"]["neden"])
        self.assertEqual(self.files(), before)

    def test_what_the_worker_does_with_git_in_the_copy_changes_nothing(self):
        def commits(names, turn):
            self.git("commit", "--quiet", "-am", "İşçinin", place=self.place)

        def leaves(names, turn):
            self.git("switch", "--quiet", "-c", "isci", place=self.place)
            self.git("commit", "--quiet", "-am", "İşçinin", place=self.place)

        def stashes(names, turn):
            self.git("stash", "--quiet", place=self.place)
            self.fix("yeni\n")

        def rewrites(names, turn):
            self.git("commit", "--quiet", "--amend", "-am", "Başka", place=self.place)

        def hides(names, turn):
            self.git("update-index", "--assume-unchanged", SOURCE, place=self.place)
            (self.place / ".git/hooks").mkdir(exist_ok=True)
            (self.place / ".git/hooks/pre-commit").write_text("exit 1\n", encoding="utf-8")
            (self.place / ".git/config").write_text("[bozuk\n", encoding="utf-8")
        for act in (commits, leaves, stashes, rewrites, hides):
            with self.subTest(act.__name__):
                self.again()

                def work(names, turn, act=act):
                    self.fix("yeni\n")
                    act(names, turn)
                self.finds_one(work)
                self.assertEqual(self.loop(), 0, self.output.getvalue())
                self.assertEqual(self.said(SOURCE), "yeni\n")
                self.assertEqual(len(self.git("log", "--format=%s").splitlines()), 2)
                self.assertEqual(self.git("branch", "--format=%(refname:short)").count("\n"), 0)

    def test_a_secret_or_a_path_the_project_ignores_is_named_and_not_brought_in(self):
        self.product()
        self.ignored("veri/kasa.db", "müşteri kaydı")

        def work(names, turn):
            self.fix("yeni\n")
            self.put(".env.yerel", "A=1\n")
            self.put(".env.example", "A=\n")
            self.git("add", "-f", self.put("veri/uydurma.db", "x").relative_to(self.place).as_posix(), place=self.place)
            self.put("node/ic/.git/config", "x")
        self.finds_one(work)
        self.assertEqual(self.loop(), 0, self.output.getvalue())
        self.assertEqual(self.past()["aktarilmayan"], {".env.yerel": "gizli dosya"})
        self.assertIn("- .env.yerel (gizli dosya)", self.output.getvalue())
        self.assertEqual(self.said(".env.example"), "A=\n")
        self.assertEqual([(self.repo / name).exists() for name in (".env.yerel", "veri/uydurma.db", "node")], [False] * 3)

    def test_no_git_file_link_inner_project_or_path_outside_is_brought_in(self):
        self.product()
        self.assertEqual(project_loop_copy.sort(self.repo, self.root / "yok", [("a/b.py", "100644", "")])[1], {})
        rows = [("a/.GIT/config", "100644", ""), ("bag", "120000", ""), ("ic", "160000", ""), ("src/iyi.py", "100644", "")]
        why = {"a/.GIT/config": "sürüm kaydının iç dosyası", "bag": "bağ ya da iç içe proje", "ic": "bağ ya da iç içe proje"}
        outside = self.root / "disari"
        outside.mkdir()
        try:
            os.symlink(outside, self.repo / "bagli", target_is_directory=True)
            rows.append(("bagli/x.py", "100644", ""))
            why["bagli/x.py"] = "başka bir yere bağlı klasörün içinde"
        except OSError:
            pass  # This computer may not make links.
        self.assertEqual(project_loop_copy.sort(self.repo, self.root / "yok", rows), ([("src/iyi.py", "100644", "")], why))

    def test_a_file_the_user_deleted_meanwhile_stops_the_delivery(self):
        self.product()

        def work(names, turn):
            (self.repo / SOURCE).unlink()
            self.fix("yeni\n")
        self.finds_one(work)
        self.assertEqual(self.loop(), 1)
        self.assertIn("sen de değiştirmişsin: " + SOURCE, self.reason())
        self.assertFalse((self.repo / SOURCE).exists())

    def test_a_rule_may_be_added_and_never_taken_away_or_turned_round(self):
        for text, taken in (("/yeni\n/veri\n/ek\n", True), ("/ek\n", False), ("", False), ("/veri\n!/veri/a\n", False), ("# not\n\n/veri\n", True)):
            with self.subTest(text):
                self.again()
                self.ignored("veri/kasa.db", "müşteri kaydı")
                self.finds_one(lambda names, turn, text=text: self.put(IGNORE, text))
                before = self.git("rev-parse", "HEAD")
                self.assertEqual(self.loop(), int(not taken), self.output.getvalue())
                self.assertEqual("kuralını gevşetiyordu" in self.output.getvalue(), not taken)
                self.assertEqual((self.git("rev-parse", "HEAD") != before, dirty(self.repo)), (taken, []))

    def test_the_users_own_change_of_the_same_file_stops_the_delivery_and_is_built_on(self):
        self.product()

        def work(names, turn):
            self.write(SOURCE, "kullanıcının\n")  # The user writes into the product meanwhile.
            self.fix("işçinin\n")
        self.finds_one(work)
        self.assertEqual(self.loop(), 1)
        self.assertIn("sen de değiştirmişsin: " + SOURCE, self.reason())
        self.assertEqual(self.said(SOURCE), "kullanıcının\n")
        jobs = len(self.jobs)
        self.assertEqual(self.loop(), 1)
        self.assertIn("hâlâ kaydedilmemiş", self.reason())
        self.assertEqual(len(self.jobs), jobs)  # No session is spent on it before.
        self.git("commit", "--quiet", "-am", "Kullanıcının")
        self.work = lambda names, turn: self.fix((self.place / SOURCE).read_text(encoding="utf-8") + "işçinin\n")
        self.assertEqual(self.loop(), 0, self.output.getvalue())
        self.assertEqual(self.said(SOURCE).split(), ["kullanıcının", "işçinin"])

    def test_a_change_git_was_told_not_to_see_and_a_new_file_in_the_way_stop_the_delivery_too(self):
        for case in ("gizlenen", "yeni", "hazırlanan", "klasör yerinde"):
            with self.subTest(case):
                self.again()

                def work(names, turn, case=case):
                    self.fix("işçinin\n")
                    self.put("src/ek.py", "işçinin\n")
                    if case == "gizlenen":
                        self.git("update-index", "--skip-worktree", SOURCE)
                        self.write(SOURCE, "kullanıcının\n")
                    elif case == "yeni":
                        self.write("src/ek.py", "kullanıcının\n")
                    elif case == "klasör yerinde":
                        self.write("yeni", "kullanıcının\n")
                        self.put("yeni/a.py", "işçinin\n")
                    else:
                        self.write(SOURCE, "kullanıcının\n")
                        self.git("add", SOURCE)
                        self.write(SOURCE, "ilk\n")
                self.finds_one(work)
                self.assertEqual(self.loop(), 1)
                self.assertIn("sen de değiştirmişsin", self.reason())

    def test_the_user_may_work_on_other_files_while_the_loop_runs(self):
        self.product()

        def work(names, turn):
            self.write("not.txt", "kullanıcının\n")
            self.write(DECISION, self.said(DECISION))
            self.write("hazir.txt", "kullanıcının\n")
            self.git("add", "hazir.txt")
            self.fix("yeni\n")
        self.finds_one(work)
        self.assertEqual(self.loop(), 0, self.output.getvalue())
        self.assertEqual(self.git("show", "--format=", "--name-only", "HEAD"), SOURCE)
        self.assertEqual(self.git("status", "--porcelain").splitlines(), ["A  hazir.txt", "?? not.txt"])

    def test_a_half_done_merge_or_another_branch_stops_the_delivery(self):
        for case, said in (("birleştirme", "yarım kalmış bir birleştirme"), ("dal", "Döngünün dalına dön")):
            with self.subTest(case):
                self.again()

                def work(names, turn, case=case):
                    self.fix("yeni\n")
                    self.git("switch", "--quiet", "-c", "baska") if case == "dal" else self.write(".git/MERGE_HEAD", self.git("rev-parse", "HEAD"))
                self.finds_one(work)
                self.assertEqual(self.loop(), 1)
                self.assertIn(said, self.reason())
                self.assertEqual(self.said(SOURCE), "ilk\n")

    def test_a_commit_the_projects_own_rule_refuses_leaves_the_files_as_they_were(self):
        self.product()
        before = self.files()
        hook = self.write(".git/hooks/pre-commit", "#!/bin/sh\necho kural >&2\nexit 1\n")
        hook.chmod(0o755)
        self.finds_one(lambda names, turn: (self.fix("yeni\n"), self.put("yeni/a.py", "x")))
        self.assertEqual(self.loop(), 1)
        self.assertIn("kural", self.reason())
        self.assertEqual((self.files(), self.git("status", "--porcelain")), (before, ""))
        hook.unlink()
        jobs = len(self.jobs)
        self.assertEqual(self.loop(), 0, self.output.getvalue())
        self.assertEqual(len(self.jobs), jobs)  # The accepted correction is brought in without another session.

    def test_a_copy_without_the_trust_of_codex_stops_before_any_session_and_the_owners_step_counts(self):
        self.product()
        self.finds_one(lambda names, turn: self.fix("tamam\n"))
        self.codex_config.write_text(f"[projects.{json.dumps(str(self.repo), ensure_ascii=False)}]\ntrust_level = \"trusted\"\n", encoding="utf-8")
        self.assertEqual(self.loop(), 1)
        place = Path(load(self.root, self.repo)["dongu"]["kopya"]["yol"])
        self.assertEqual((self.audits, self.jobs), ([], []))
        for part in ("güven", place.as_posix(), "kopya", "loop --close"):
            self.assertIn(part, self.reason())
        self.assertTrue(place.is_dir())  # The owner opens Codex there.
        with self.codex_config.open("a", encoding="utf-8") as handle:
            handle.write(f"[projects.{json.dumps(str(place), ensure_ascii=False)}]\ntrust_level = \"trusted\"\n")
        self.assertEqual(self.loop(), 0, self.output.getvalue())  # Later copies stand in the same place.
        self.assertEqual((self.said(SOURCE), len(self.jobs)), ("tamam\n", 1))
        self.finds_one(lambda names, turn: self.fix("yine\n"))
        self.assertEqual(self.loop(), 0, self.output.getvalue())

    def test_a_cut_off_session_starts_again_in_a_new_copy(self):
        self.product()
        self.cut_off()
        first, before = self.place, self.files()
        self.assertEqual(before[SOURCE].split(), [b"ilk"])
        seen = []
        self.work = lambda names, turn: (seen.append((self.place / SOURCE).read_text(encoding="utf-8")), self.fix("tamam\n"))
        self.assertEqual(self.loop(), 0, self.output.getvalue())
        self.assertEqual((seen, self.said(SOURCE)), (["ilk\n"], "tamam\n"))
        self.assertFalse(first.exists())

    def test_a_missing_copy_is_made_again_from_the_product(self):
        self.product()
        self.answers = {FIXED_QUESTIONS[1]: [ValueError("koptu")]}
        self.assertEqual(self.loop(), 1)
        place = Path(load(self.root, self.repo)["dongu"]["kopya"]["yol"])
        self.assertTrue(place.is_dir())
        self.assertTrue(project_loop_copy.discard(self.root, self.repo, place))
        self.assertEqual(self.loop(), 0, self.output.getvalue())

    def test_a_copy_goes_on_with_what_it_holds_when_only_the_time_ran_out(self):
        self.product()

        def work(names, turn):
            self.fix("yarım\n")
            raise goal.BudgetExhausted("süre")
        self.finds_one(work)
        self.assertEqual(self.loop(), 1)
        self.assertIn("Verilen süre bitti", self.reason())
        seen = []
        self.work = lambda names, turn: (seen.append((self.place / SOURCE).read_text(encoding="utf-8")), self.fix("tamam\n"))
        self.assertEqual(self.loop(), 0, self.output.getvalue())
        self.assertEqual(seen, ["yarım\n"])

    def killed(self, at, after=False):
        """The engine's process ends in this step of a delivery; nothing of it runs any more."""
        class Killed(BaseException):
            pass
        module = project_loops if at == "commit" else project_loop_copy
        whole = getattr(module, at)

        def step(*args, **options):
            if not self.jobs:
                return whole(*args, **options)  # The engine is still preparing the copy.
            if after:
                whole(*args, **options)
            raise Killed
        with patch.object(module, at, side_effect=step), \
                patch.object(project_loops.Loop, "take_out"), self.assertRaises(Killed):
            self.loop()

    def test_an_engine_killed_in_any_step_puts_the_product_back_or_finds_its_commit(self):
        for at, after, there in (("write", True, False), ("commit", False, False), ("commit", True, True), ("follow", False, True), ("follow_hook", False, True)):
            for closing in (False, True):
                with self.subTest(at, after=after, closing=closing):
                    self.again()
                    before = self.files()
                    self.finds_one(lambda names, turn: (self.fix("yeni\n"), self.put("yeni/a.py", "x\n")))
                    self.killed(at, after)
                    if closing:
                        self.assertEqual(self.close(), 0)
                    else:
                        self.assertEqual(self.loop(), 0, self.output.getvalue())
                    self.assertEqual(self.git("status", "--porcelain"), "")
                    if closing and not there:
                        self.assertEqual(self.files(), before)
                    else:
                        self.assertEqual((self.said(SOURCE), self.said("yeni/a.py")), ("yeni\n", "x\n"))
                        self.assertEqual(len(self.git("log", "--format=%s").splitlines()), 2)
                    self.assertEqual(self.copies(), [])

    def test_only_the_engines_own_commit_right_after_its_start_counts_as_the_delivery(self):
        self.product()
        told = {"uc": head(self.repo), "ileti": "Hazırlama döngüsü: x giderildi"}
        self.assertEqual(project_loop_copy.made(self.repo, told), "")
        self.git("commit", "--quiet", "--allow-empty", "-m", "Kullanıcının")  # Right place, other message.
        self.assertEqual(project_loop_copy.made(self.repo, told), "")
        self.git("commit", "--quiet", "--allow-empty", "-m", told["ileti"])  # Right message, other place.
        self.assertEqual(project_loop_copy.made(self.repo, told), "")
        self.assertEqual(project_loop_copy.made(self.repo, {**told, "uc": self.git("rev-parse", "HEAD~1")}), self.git("rev-parse", "HEAD"))
        self.git("commit", "--quiet", "--allow-empty", "-m", "Sonraki")
        self.assertEqual(project_loop_copy.made(self.repo, {**told, "uc": self.git("rev-parse", "HEAD~2")}), self.git("rev-parse", "HEAD~1"))

    def test_a_full_disk_leaves_every_file_whole(self):
        self.product()
        before = self.files()
        self.finds_one(lambda names, turn: (self.fix("yeni\n"), self.put("yeni/a.py", "x\n")))
        whole = shutil.copy2

        def full(source, target, **options):
            if Path(target).is_relative_to(self.repo) and Path(source).name == "a.py":
                Path(target).write_text("yar", encoding="utf-8")
                raise OSError(28, "No space left on device", str(target))
            return whole(source, target, **options)
        with patch.object(project_loop_copy.shutil, "copy2", side_effect=full):
            self.assertEqual(self.loop(), 1)
        self.assertIn("diskte yer yok", self.reason())
        self.assertNotIn("değiştirmişsin", self.reason())
        self.assertEqual((self.files(), dirty(self.repo)), (before, []))
        self.assertEqual(self.loop(), 0, self.output.getvalue())

    def test_what_the_user_wrote_after_the_engine_died_stays_where_it_is(self):
        for at, after in (("write", True), ("commit", True), ("follow", False)):
            for closing in (False, True):
                with self.subTest(at, closing=closing):
                    self.again()
                    self.finds_one(lambda names, turn: (self.fix("yeni\n"), self.put("src/ek.py", "x\n")))
                    self.killed(at, after)
                    self.write(SOURCE, "yeni\nkullanıcının emeği\n")
                    code = self.close() if closing else self.loop()
                    self.assertEqual(self.said(SOURCE), "yeni\nkullanıcının emeği\n")
                    kept = [path for path in (project_loop_copy.area(self.root, self.repo) / "saklanan").rglob("*") if path.is_file()]
                    self.assertEqual([path.name for path in kept], ["ek.py"] if at == "write" else [])  # Theirs is where it was.
                    if at == "write":
                        self.assertEqual(kept[0].read_text(encoding="utf-8"), "x\n")
                        self.assertIn(f"- src/ek.py: {kept[0]}" if closing else f"src/ek.py (yeni dosyaydı) → {kept[0]}",
                                      self.output.getvalue() if closing else self.reason())
                        self.assertIn("Ürün şu an çalışmıyor olabilir", self.output.getvalue())
                        self.assertIn(SOURCE, self.output.getvalue() if closing else self.reason())
                        self.assertNotIn("ondan bir şey yok", self.output.getvalue())
                        self.assertFalse((self.repo / "src/ek.py").exists())
                        if not closing:
                            self.assertEqual(code, 1)
                            jobs = len(self.jobs)
                            self.assertEqual(self.loop(), 1)
                            self.assertIn("hâlâ kaydedilmemiş", self.reason())
                            self.assertEqual(len(self.jobs), jobs)

    def test_a_file_the_user_deleted_after_the_engine_died_is_not_brought_back(self):
        self.product()
        self.finds_one(lambda names, turn: self.fix("yeni\n"))
        self.killed("write", True)
        (self.repo / SOURCE).unlink()
        self.assertEqual(self.loop(), 1)
        self.assertIn("yazdığından sonra değişmiş: " + SOURCE, self.reason())
        self.assertFalse((self.repo / SOURCE).exists())

    def closed_under_a_lock(self):
        self.product()
        self.finds_one(lambda names, turn: self.fix("yeni\n"))
        self.killed("commit", True)
        lock = self.write(".git/index.lock", "")
        self.assertEqual(self.close(), 0)
        lock.unlink()

    def test_closing_after_the_commit_under_a_lock_says_that_it_is_done(self):
        for closing in (False, True):
            with self.subTest(closing=closing):
                patch.stopall()
                self.setUp()
                self.closed_under_a_lock()
                said = self.output.getvalue()
                self.assertIn("Son düzeltme ürüne kaydedildi", said)
                self.assertIn("bu projede commit atma", said)
                self.assertIn("Düzeltilen\n- guvenlik-1-1", said)
                for wrong in ("bilinmiyor", "geri kopyala", "Açık kalan"):
                    self.assertNotIn(wrong, said)
                self.assertEqual(self.copies(), [])  # Nor a backup nobody needs any more.
                self.answers = {}
                if closing:  # The user need not open another loop for it.
                    self.assertEqual(self.close(), 0)
                    self.assertIn("artık commit atabilirsin", self.output.getvalue())
                    self.assertEqual(self.git("status", "--porcelain"), "")
                    with self.assertRaisesRegex(ValueError, "Açık hazırlama döngüsü yok"):
                        self.close()
                else:
                    self.assertEqual(self.loop(), 0, self.output.getvalue())
                self.assertEqual((self.git("status", "--porcelain"), self.said(SOURCE)), ("", "yeni\n"))

    def test_what_the_user_prepared_since_is_not_dropped_for_the_record(self):
        self.closed_under_a_lock()
        self.write(SOURCE, "ara hâl\n")
        self.git("add", SOURCE)
        self.write(SOURCE, "yeni\n")
        self.close()
        self.assertEqual(self.git("show", ":" + SOURCE), "ara hâl")

    def test_a_loop_that_does_not_open_leaves_the_record_as_it_is(self):
        self.closed_under_a_lock()
        self.write("not.txt", "x\n")
        before = self.git("status", "--porcelain")
        with self.assertRaisesRegex(ValueError, "Kaydedilmemiş"):
            self.loop()
        self.assertEqual(self.git("status", "--porcelain"), before)

    def test_nor_does_one_that_is_refused_for_another_reason(self):
        self.closed_under_a_lock()
        before = self.git("status", "--porcelain")
        self.assertTrue(before)
        with patch.object(project_loops, "failing", return_value={"a": "geçmedi"}), self.assertRaisesRegex(ValueError, "kontrollerden geçmiyor"):
            self.loop()
        self.assertEqual(self.git("status", "--porcelain"), before)
        self.write(SOURCE, "kullanıcının\n")  # Not saved, though it is one of the files that wait.
        before = self.git("status", "--porcelain")
        with self.assertRaisesRegex(ValueError, "Kaydedilmemiş: " + SOURCE):
            self.loop()
        self.assertEqual(self.git("status", "--porcelain"), before)

    def test_a_backup_a_program_holds_is_named_and_deleted_later(self):
        self.product()
        self.finds_one(lambda names, turn: self.fix("yeni\n"))
        self.killed("commit", True)
        whole = project_loop_copy.delete
        with patch.object(project_loop_copy, "delete", side_effect=lambda root, repo, place: "yedek-" not in str(place) and whole(root, repo, place)):
            self.assertEqual(self.close(), 0)
        kept = self.copies()
        self.assertEqual(len(kept), 1)
        self.assertIn(f"- {kept[0]}", self.output.getvalue())
        self.answers = {}
        self.assertEqual(self.loop(), 0, self.output.getvalue())
        self.assertEqual(self.copies(), [])

    def test_a_virtual_environment_of_the_product_costs_no_correction(self):
        self.write("araclar/ozel_paket.py", "")
        self.product("import ozel_paket, pathlib; " + CHECK)
        self.finds_one(lambda names, turn: self.fix("yeni\n"))
        with patch.dict(os.environ, {"PYTHONPATH": str(self.repo / "araclar")}):
            self.assertEqual(self.loop(), 0, self.output.getvalue())
        self.assertIn("yalnız üründe denenecek: ürün testi", self.output.getvalue())

    def test_a_branch_the_user_opens_during_the_trial_gets_no_commit(self):
        self.product()
        before = self.git("rev-parse", "HEAD")
        self.finds_one(lambda names, turn: self.fix("yeni\n"))
        with self.during(lambda: self.git("switch", "--quiet", "-c", "yan")):
            self.assertEqual(self.loop(), 1)
        self.assertIn("başka bir dala geçmiş", self.reason())
        self.assertEqual((self.git("rev-parse", "HEAD"), self.said(SOURCE), dirty(self.repo)), (before, "ilk\n", []))

    def test_a_file_changed_or_deleted_right_before_the_commit_stops_it(self):
        for deleted in (False, True):
            with self.subTest(deleted=deleted):
                self.again()
                before = self.git("rev-parse", "HEAD")
                self.finds_one(lambda names, turn: self.fix("yeni\n"))

                def last(run, told, deleted=deleted):
                    run.running = True  # As the real one says, for the checks have run.
                    (self.repo / SOURCE).unlink() if deleted else self.write(SOURCE, "kullanıcının\n")
                    return ""
                with patch.object(project_loops.Loop, "try_in_product", autospec=True, side_effect=last):
                    self.assertEqual(self.loop(), 1)
                self.assertIn("ayıramadım: " + SOURCE, self.output.getvalue())
                self.assertEqual((self.git("rev-parse", "HEAD"), self.said(SOURCE)), (before, "ilk\n"))

    def test_a_file_that_goes_at_every_run_is_no_correction_of_a_program(self):
        """Also where the copy does the same: nobody asked for that file to go."""
        self.product()
        before = self.git("rev-parse", "HEAD")
        self.finds_one(lambda names, turn: self.fix("yeni\n"))
        whole = project_loops.failing

        def tries(root, repo):
            found = whole(root, repo)
            if self.jobs:
                (repo / SOURCE).unlink(missing_ok=True)
            return found
        with patch.object(project_loops, "failing", side_effect=tries):
            self.assertEqual(self.loop(), 1)
        self.assertIn("ayıramadım: " + SOURCE, self.output.getvalue())
        self.assertEqual((self.git("rev-parse", "HEAD"), self.said(SOURCE)), (before, "ilk\n"))

    def test_a_commit_is_known_after_a_cut_though_a_hook_changed_its_message(self):
        for closing in (False, True):
            with self.subTest(closing=closing):
                self.again()
                self.write(".git/hooks/commit-msg", "#!/bin/sh\nprintf 'IS-1: %s\\n' \"$(cat \"$1\")\" > \"$1\"\n").chmod(0o755)
                self.finds_one(lambda names, turn: self.fix("yeni\n"))
                self.killed("follow")
                self.assertTrue(self.git("log", "-1", "--format=%s").startswith("IS-1: "))
                self.assertEqual(self.close() if closing else self.loop(), 0, self.output.getvalue())
                self.assertIn("Düzeltilen\n- guvenlik-1-1", self.output.getvalue())
                self.assertEqual((len(self.jobs), self.said(SOURCE), self.git("status", "--porcelain")), (1, "yeni\n", ""))

    def test_what_a_refusing_hook_writes_into_a_question_is_taken_back(self):
        """No check runs over a question, but the hook of its commit does."""
        self.product()
        asked = record_paths(self.repo)["sorular"]
        self.write(".git/hooks/pre-commit", f"#!/bin/sh\necho x >> '{asked}'\nexit 1\n").chmod(0o755)
        before = self.files()
        self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Kötü", "Düğme değişir.")]}]}
        self.assertEqual(self.loop(), 1)
        self.assertEqual((self.files(), dirty(self.repo)), (before, []))
        self.assertIn("seninse burada: " + asked, self.reason())

    def test_an_open_file_is_told_in_plain_words(self):
        self.product()
        self.finds_one(lambda names, turn: self.fix("yeni\n"))
        whole = os.replace

        def opened(source, target):
            if Path(target).is_relative_to(self.repo):
                raise PermissionError(13, "Permission denied", str(source), 5, str(target))
            return whole(source, target)
        with patch.object(project_loop_copy.os, "replace", side_effect=opened):
            self.assertEqual(self.loop(), 1)
        self.assertIn("başka bir programda açık ya da yazmaya kapalı", self.reason())
        self.assertIn("İş 0.py", self.reason())
        self.assertNotIn("Permission", self.reason())
        self.assertEqual([path.name for path in (self.repo / "src").iterdir()], ["İş 0.py"])  # No passing file is left.

    def test_a_passing_file_of_a_killed_engine_is_removed(self):
        self.product()
        self.finds_one(lambda names, turn: self.put("src/ek.py", "x\n"))
        self.killed("write", True)
        left = self.repo / "src" / ("." + load(self.root, self.repo)["dongu"]["aktarim"]["isaret"])
        left.write_text("yar", encoding="utf-8")
        self.close()
        self.assertFalse(left.exists())
        with patch.object(project_loop_copy.os, "replace", side_effect=PermissionError), self.assertRaises(PermissionError):
            project_loop_copy.put(self.repo / SOURCE, self.repo / "src/b.py", {"isaret": "x"})
        self.assertFalse((self.repo / "src/.x").exists())
        self.assertEqual(self.git("status", "--porcelain"), "")

    def cannot_put_back(self):
        """A delivery whose taking back fails: the old file cannot be written."""
        self.finds_one(lambda names, turn: self.fix("BOZUK\n"))
        whole = os.replace

        def refuse(source, target):
            if Path(target) == self.repo / SOURCE and Path(source).read_text(encoding="utf-8").startswith("ilk"):
                raise PermissionError(13, "Permission denied", str(target))
            return whole(source, target)
        return patch.object(project_loop_copy.os, "replace", side_effect=refuse)

    def test_a_backup_stays_until_every_file_is_back(self):
        self.needy()
        with self.cannot_put_back():
            self.assertEqual(self.loop(), 1)
            self.assertIn("tam geri alınamadı: " + SOURCE, self.reason())
            kept = Path(load(self.root, self.repo)["dongu"]["aktarim"]["yedek"])
            self.assertIn(str(kept), self.reason())
            self.assertEqual((kept / SOURCE).read_text(encoding="utf-8"), "ilk\n")
            self.assertEqual(self.loop(), 1)  # The same command goes no further while it is so.
        jobs = len(self.jobs)
        self.work = lambda names, turn: self.fix("tamam\n")
        self.assertEqual(self.loop(), 0, self.output.getvalue())
        self.assertGreater(len(self.jobs), jobs)
        self.assertFalse(kept.exists())

    def test_closing_tells_the_truth_about_what_it_could_not_put_back(self):
        self.needy()
        with self.cannot_put_back():
            self.assertEqual(self.loop(), 1)
            kept = Path(load(self.root, self.repo)["dongu"]["aktarim"]["yedek"])
            self.assertEqual(self.close(), 0)
        said = self.output.getvalue()
        self.assertIn("şu dosyalar yarım kaldı\n- " + SOURCE, said)
        self.assertIn(str(kept), said)
        self.assertNotIn("ondan bir şey yok", said)
        self.assertEqual((kept / SOURCE).read_text(encoding="utf-8"), "ilk\n")
        self.assertIsNone(load(self.root, self.repo)["dongu"])

    def test_closing_puts_the_files_back_where_git_no_longer_works(self):
        self.product()
        before = self.files()
        self.finds_one(lambda names, turn: self.fix("yeni\n"))
        self.killed("write", after=True)
        self.assertEqual(self.said(SOURCE), "yeni\n")
        with (self.repo / ".git/config").open("a", encoding="utf-8") as handle:
            handle.write("[bozuk\n")
        self.assertEqual(self.close(), 0)
        self.assertEqual(self.files(), before)

    def test_a_check_or_a_hook_that_writes_files_leaves_nothing_of_a_refused_correction(self):
        writes = "p = pathlib.Path('src/İş 0.py'); t = p.read_text(encoding='utf-8'); p.write_text(t.replace('=', ' = '), encoding='utf-8') if '=' in t and ' = ' not in t else None; "
        for case in ("kontrol", "kanca"):
            with self.subTest(case):
                patch.stopall()
                self.setUp()
                self.write("veri/kasa.db", "x")
                self.write(IGNORE, "/veri\n")
                self.product(NEEDS_DATA.replace("sys.exit(", writes + "sys.exit(") if case == "kontrol" else CHECK)
                if case == "kanca":
                    hook = self.write(".git/hooks/pre-commit", "#!/bin/sh\necho 'a = 1' > 'src/İş 0.py'\nexit 1\n")
                    hook.chmod(0o755)
                before = self.files()
                self.finds_one(lambda names, turn: self.fix("a=BOZUK\n" if case == "kontrol" else "a=1\n"))
                self.assertEqual(self.loop(), 1)
                self.assertEqual((self.files(), self.git("status", "--porcelain")), (before, ""))
                self.assertNotIn("ayıramadım", self.output.getvalue())
                self.assertIn("seninse burada: " + SOURCE, self.output.getvalue() if case == "kontrol" else self.reason())

    def rewriting(self, needy):
        """A product whose check also formats: it puts spaces round an equals sign."""
        writes = "p = pathlib.Path('src/İş 0.py'); t = p.read_text(encoding='utf-8'); p.write_text(t.replace('=', ' = '), encoding='utf-8', newline='') if '=' in t and ' = ' not in t else None; "
        self.write("veri/kasa.db", "x")
        self.write(IGNORE, "/veri\n")
        self.product((NEEDS_DATA if needy else CHECK).replace("sys.exit(", writes + "sys.exit("))

    def test_a_program_is_known_by_what_it_does_in_the_copy(self):
        for needy in (False, True):  # Without the data the check does not get there in the copy, so nobody can tell.
            with self.subTest(needy=needy):
                patch.stopall()
                self.setUp()
                self.rewriting(needy)
                if needy:  # It stops before it writes, as a check that lacks something does.
                    config = json.loads(self.said(CHECKS))
                    code = config["checks"][0]["argv"][-1].replace("p = pathlib", "pathlib.Path('veri/kasa.db').read_text(); p = pathlib", 1)
                    config["checks"][0]["argv"][-1] = code
                    self.write(CHECKS, json.dumps(config))
                    life.enable(self.root, self.repo, approve=True)
                    self.git("commit", "--quiet", "-am", "Kontrol")
                before = self.git("rev-parse", "HEAD")
                files = self.files()
                self.finds_one(lambda names, turn: (self.fix("a=1\n"), self.put("src/ek.py", "x\n")))
                whole = self.attempt

                def attempt(*args):
                    row = whole(*args)
                    self.fix("a=1\n")  # The gate's own run is not what is looked at here.
                    return row
                with patch.object(self, "attempt", side_effect=attempt):
                    self.assertEqual(self.loop(), int(needy), self.output.getvalue())
                self.assertEqual((self.said(SOURCE), dirty(self.repo)), ("ilk\n" if needy else "a = 1\n", []))
                if needy:  # The product is whole again, no second turn is spent, and the whole attempt can be found.
                    self.assertEqual((self.git("rev-parse", "HEAD"), self.files()), (before, files))
                    self.assertEqual((self.states(), len(self.jobs)), ({"guvenlik-1-1": "elle"}, 1))
                    self.assertIn("Bu düzeltmeyi kaydedemedim: kontrol sırasında dosyalar değişti", self.output.getvalue())
                    place = Path(self.past()["saklanan"][SOURCE])
                    self.assertEqual(place.read_text(encoding="utf-8"), "a = 1\n")
                    self.assertTrue((place.parent / "ek.py").is_file())
                    self.assertIn(str(place.parent.parent), self.past()["bulgular"]["guvenlik-1-1"]["neden"])

    def test_of_several_findings_only_the_one_whose_trial_cannot_be_judged_is_left_to_the_user(self):
        self.product()
        self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Bir"), finding("İki"), finding("Üç")]}]}
        texts = {"guvenlik-1-1": (SOURCE, "işçinin\n"), "guvenlik-1-2": ("not.txt", "not\n"), "guvenlik-1-3": ("src/uc.py", "uc\n")}
        told = []
        self.work = lambda names, turn: (told.append("\n".join(self.native["spec"]["constraints"])), [self.put(*texts[name]) for name in names])
        whole = project_loops.failing

        def tries(root, repo):
            found = whole(root, repo)
            if self.jobs and repo == self.repo and self.said(SOURCE) != "ilk\n":
                self.write(SOURCE, "biçimli\n")  # Whenever the product holds the first correction.
            return found
        with patch.object(project_loops, "failing", side_effect=tries):
            self.assertEqual(self.loop(), 1)
        self.assertEqual(self.states(), {"guvenlik-1-1": "elle", "guvenlik-1-2": "giderildi", "guvenlik-1-3": "giderildi"})
        self.assertEqual((len(self.jobs), self.said(SOURCE), self.said("not.txt"), dirty(self.repo)), (4, "ilk\n", "not\n", []))
        self.assertNotIn("kaydedemedim", "".join(told))  # Nothing the worker could use.

    def test_the_same_text_saved_by_the_user_at_every_run_is_not_taken_for_a_programs(self):
        self.product()
        before = self.git("rev-parse", "HEAD")
        self.finds_one(lambda names, turn: self.fix("işçinin\n"))
        whole = project_loops.failing

        def tries(root, repo):
            found = whole(root, repo)
            if self.jobs and repo == self.repo:
                self.write(SOURCE, "kullanıcının\n")
            return found
        with patch.object(project_loops, "failing", side_effect=tries):
            self.assertEqual(self.loop(), 1)
        self.assertEqual((self.git("rev-parse", "HEAD"), self.said(SOURCE)), (before, "ilk\n"))
        self.assertEqual(Path(self.past()["saklanan"][SOURCE]).read_text(encoding="utf-8"), "kullanıcının\n")

    def test_a_hook_that_only_changes_the_file_leaves_file_and_record_the_same(self):
        self.product()
        self.write(".git/hooks/pre-commit", "#!/bin/sh\nprintf 'a = 1\\n' > 'src/İş 0.py'\n").chmod(0o755)
        self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Bir")]}, {"bulgular": [finding("İki")]}]}
        self.work = lambda names, turn: self.fix(f"a={len(self.jobs)}\n")
        self.assertEqual(self.loop(), 0, self.output.getvalue())  # Also the second delivery of the same file.
        self.assertEqual((len(self.jobs), self.git("status", "--porcelain"), self.said(SOURCE)), (2, "", "a=2\n"))
        self.assertIn(SOURCE, self.past()["saklanan"])

    def hook(self, text):
        self.write(".git/hooks/pre-commit", "#!/bin/sh\n" + text).chmod(0o755)

    def test_what_a_hook_or_the_user_put_into_the_commit_is_checked_once_more_and_told(self):
        """The hook adds to the commit what lies in the file; it formats it, or the user has saved it meanwhile."""
        for text, there in (("sed -i 's/ *= */ = /' 'src/İş 0.py'\n", "a = 1\n"), ("cp .git/kullanici 'src/İş 0.py'\n", "kullanıcının\n")):
            for cut in (False, True):
                with self.subTest(there, cut=cut):
                    self.again()
                    self.hook(text + "echo x >> .git/kosu\ngit add 'src/İş 0.py'\n")
                    self.write(".git/kullanici", "kullanıcının\n")
                    self.finds_one(lambda names, turn: (self.fix("a=1\n"), self.put("src/ek.py", "b=1\n")))
                    if cut:  # The engine dies before it can look at its commit.
                        self.killed("commit", True)
                    self.assertEqual(self.loop(), 0, self.output.getvalue())
                    self.assertEqual((self.states(), len(self.jobs), self.said(SOURCE)), ({"guvenlik-1-1": "giderildi"}, 1, there))
                    self.assertEqual((self.git("status", "--porcelain"), self.said(".git/kosu")), ("", "x\n"))  # The hook ran once.
                    said = self.output.getvalue()
                    self.assertIn(f"Commit'e giren hâl denediğimden farklıydı (bir kanca ya da sen değiştirdin): {SOURCE}; kontroller bu hâlde de geçti", said)
                    self.assertEqual(said.count("Commit'e senin yarım kaydın girmiş olabilir; bak"), 2)  # At once and at the end.

    def test_a_commit_that_does_not_hold_or_holds_a_foreign_file_is_told_and_not_called_corrected(self):
        for text, names in (("cp .git/kullanici 'src/İş 0.py' && git add 'src/İş 0.py'\n", SOURCE),
                            ("echo x > baska.txt\ngit add baska.txt\n", "baska.txt")):
            for cut in (False, True):
                with self.subTest(names, cut=cut):
                    self.again()
                    self.hook(text)
                    self.write(".git/kullanici", "BOZUK\n")
                    self.finds_one(lambda names, turn: self.fix("yeni\n"))
                    if cut:
                        self.killed("commit", True)
                    self.assertEqual(self.loop(), 1)
                    self.assertIn("Commit'e giren hâl denediğimden farklı: " + names, self.reason())
                    self.assertEqual("kontroller bu hâlde geçmiyor" in self.reason(), names == SOURCE)
                    self.assertEqual(len(self.git("log", "--format=%s").splitlines()), 2)  # The commit stays.
                    jobs = len(self.jobs)
                    (self.repo / ".git/hooks/pre-commit").unlink()
                    self.assertEqual(self.close(), 0)
                    self.assertEqual((self.states(), len(self.jobs)), ({"guvenlik-1-1": "elle"}, jobs))
                    self.assertEqual(self.git("status", "--porcelain"), "")

    def test_no_worker_runs_while_the_product_itself_does_not_hold(self):
        self.product()
        self.hook("cp .git/kullanici 'src/İş 0.py' && git add 'src/İş 0.py'\n")
        self.write(".git/kullanici", "BOZUK\n")
        self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Bir")]}, {"bulgular": [finding("İki")]}]}
        self.work = lambda names, turn: self.put("src/ek.py", "x\n") if self.jobs[1:] else self.fix("yeni\n")
        self.assertEqual(self.loop(), 1)
        (self.repo / ".git/hooks/pre-commit").unlink()
        audits = len(self.audits)
        self.assertEqual(self.loop(), 1)
        self.assertIn("Ürünün kontrolleri şu an geçmiyor: ürün testi", self.reason())
        self.assertIn("loop --close", self.reason())
        self.assertEqual((len(self.jobs), len(self.audits)), (1, audits))
        self.write(SOURCE, "düzelttim\n")
        self.git("commit", "--quiet", "-am", "Düzelttim")
        self.assertEqual(self.loop(), 1, self.output.getvalue())
        self.assertEqual(self.states(), {"guvenlik-1-1": "elle", "guvenlik-1-2": "giderildi"})
        self.assertIn("kontroller bu hâlde geçmiyor", self.output.getvalue())  # The summary still says why.

    def test_closing_says_that_the_checks_did_not_pass_over_the_commit(self):
        self.product()
        self.hook("cp .git/kullanici 'src/İş 0.py' && git add 'src/İş 0.py'\n")
        self.write(".git/kullanici", "BOZUK\n")
        self.finds_one(lambda names, turn: self.fix("yeni\n"))
        self.assertEqual((self.loop(), self.close()), (1, 0))
        self.assertIn("kontroller bu hâlde geçmiyor", self.output.getvalue())

    def test_checks_do_not_run_over_files_that_are_not_what_the_commit_holds(self):
        self.product()
        self.hook("sed -i 's/ *= */ = /' 'src/İş 0.py'\ngit add 'src/İş 0.py'\n")
        self.finds_one(lambda names, turn: self.fix("a=1\n"))
        self.killed("commit", True)
        self.write(SOURCE, "kullanıcının\n")
        self.assertEqual(self.loop(), 1)
        self.assertIn("klasördeki hâli commit'ten farklı, kontroller koşulmadı", self.reason())
        self.assertEqual(self.said(SOURCE), "kullanıcının\n")

    def test_what_was_kept_is_neither_written_over_nor_kept_twice(self):
        self.product()
        told = {"isaret": "abc"}
        first = project_loop_copy.set_aside(self.root, self.repo, told, [SOURCE])
        self.write(SOURCE, "sonra\n")
        second = project_loop_copy.set_aside(self.root, self.repo, told, [SOURCE])
        self.assertEqual([Path(place[SOURCE]).read_text(encoding="utf-8") for place in (first, second)], ["ilk\n", "sonra\n"])
        self.again()

        def theirs():
            self.write(SOURCE, "kullanıcının\n")
            self.git("commit", "--quiet", "-am", "Kullanıcının")
            self.write("src/ek.py", "kaydedilmemiş\n")
        self.finds_one(lambda names, turn: (self.fix("işçinin\n"), self.put("src/ek.py", "x\n"), self.put("src/uc.py", "x\n")))
        with self.during(theirs):
            self.assertEqual(self.loop(), 1)
        kept = [path for path in (project_loop_copy.area(self.root, self.repo) / "saklanan").rglob("*") if path.is_file()]
        self.assertEqual(sorted(path.name for path in kept), ["ek.py", "uc.py"])

    def test_a_commit_nobody_can_check_is_not_called_corrected(self):
        def breaks(root, repo):
            raise ValueError("kontrol açılamadı")

        def formats(root, repo):
            self.write(SOURCE, "kontrolün\n")
            return {}
        whole = project_loops.failing
        for step in (breaks, formats, None):
            with self.subTest(step and step.__name__):
                self.again()
                self.hook("sed -i 's/ *= */ = /' 'src/İş 0.py'\ngit add 'src/İş 0.py'\n")
                self.finds_one(lambda names, turn: self.fix("a=1\n"))

                def tries(root, repo, step=step):
                    late = repo == self.repo and self.git("log", "-1", "--format=%s") != "Ürün"
                    return step(root, repo) if late and step else whole(root, repo)
                checks = project_loop_copy.approved
                with patch.object(project_loops, "failing", side_effect=tries), patch.object(
                        project_loop_copy, "approved", side_effect=lambda repo: checks(repo) if step or not self.jobs else []):
                    self.assertEqual(self.loop(), 1)
                self.assertIn("denediğimden farklı: " + SOURCE, self.reason())
                self.assertEqual(self.said(SOURCE), "a = 1\n")  # As the commit has it; what the check wrote is kept.

    def test_a_file_a_hook_adds_does_not_leave_the_users_index_behind_the_commit(self):
        """Otherwise the user's next commit would delete it again; also when a lock was in the way at first."""
        for locked in (False, True):
            with self.subTest(locked=locked):
                self.again()
                self.write(".git/hooks/pre-commit", "#!/bin/sh\necho x > baska.txt\ngit add baska.txt\n").chmod(0o755)
                self.finds_one(lambda names, turn: self.fix("yeni\n"))
                if locked:
                    self.killed("commit", True)
                    lock = self.write(".git/index.lock", "")
                    self.close()
                    lock.unlink()
                    self.close()
                else:
                    self.assertEqual(self.loop(), 1)
                self.assertEqual(self.git("status", "--porcelain"), "")

    def test_closing_after_such_a_commit_says_what_is_in_the_product(self):
        self.product()
        self.write(".git/hooks/pre-commit", "#!/bin/sh\necho x > baska.txt\ngit add baska.txt\n").chmod(0o755)
        self.finds_one(lambda names, turn: self.fix("yeni\n"))
        self.killed("commit", True)
        self.assertEqual(self.close(), 0)
        said = self.output.getvalue()
        self.assertIn("Senin yapman gereken\n- guvenlik-1-1", said)
        self.assertIn("Commit'e giren hâl denediğimden farklı: baska.txt", said)
        for wrong in ("tam bakılamadı", "ondan bir şey yok", "Açık kalan", "Düzeltilen\n"):
            self.assertNotIn(wrong, said)

    def test_what_is_saved_between_the_last_look_and_the_commit_is_not_committed(self):
        self.product()
        before = self.git("rev-parse", "HEAD")
        self.finds_one(lambda names, turn: self.fix("yeni\n"))
        whole = project_loops.Loop.moved

        def moved(run, told):
            found = whole(run, told)
            self.write(SOURCE, "kullanıcının\n")
            return found
        with patch.object(project_loops.Loop, "moved", autospec=True, side_effect=moved):
            self.assertEqual(self.loop(), 1)
        self.assertIn("commit'ten hemen önce değişti: " + SOURCE, self.reason())
        self.assertEqual((self.git("rev-parse", "HEAD"), self.said(SOURCE)), (before, "ilk\n"))
        self.assertIn("seninse burada: " + SOURCE, self.reason())
        self.assertEqual(self.loop(), 0, self.output.getvalue())

    def during(self, step):
        """Something the user does while the correction is tried in the product."""
        whole, seen = project_loops.failing, []

        def tries(root, repo):
            found = whole(root, repo)
            if repo == self.repo and self.jobs and not seen:
                seen.append(1)
                step()
            return found
        return patch.object(project_loops, "failing", side_effect=tries)

    def test_what_the_user_saves_during_the_trial_is_never_committed_by_the_engine(self):
        self.product()
        before = self.git("rev-parse", "HEAD")
        self.finds_one(lambda names, turn: (self.fix("işçinin\n"), self.put("src/ek.py", "x\n")))
        with self.during(lambda: self.write(SOURCE, "işçinin ve kullanıcının\n")):
            self.assertEqual(self.loop(), 1)
        self.assertIn("ayıramadım: " + SOURCE, self.output.getvalue())
        self.assertEqual((self.git("rev-parse", "HEAD"), self.said(SOURCE)), (before, "ilk\n"))
        self.assertEqual(Path(self.past()["saklanan"][SOURCE]).read_text(encoding="utf-8"), "işçinin ve kullanıcının\n")
        self.assertFalse((self.repo / "src/ek.py").exists())

    def test_what_the_user_saves_during_a_failing_trial_is_kept_and_its_place_told(self):
        self.needy()
        self.finds_one(lambda names, turn: self.fix("BOZUK\n"))
        with self.during(lambda: self.write(SOURCE, "kullanıcının\n")):
            self.assertEqual(self.loop(), 1)
        self.assertEqual(self.said(SOURCE), "ilk\n")
        kept = Path(self.past()["saklanan"][SOURCE])
        self.assertEqual(kept.read_text(encoding="utf-8"), "kullanıcının\n")
        self.assertIn(f"- {SOURCE}: {kept}", self.output.getvalue())
        self.assertIn(f"seninse burada: {SOURCE} → {kept}", self.output.getvalue().split("Ürüne alınmadı")[0])  # At once, not only at the end.
        self.assertTrue(kept.is_file())
        kept.unlink()
        self.answers = {}
        self.loop()
        self.assertFalse((project_loop_copy.area(self.root, self.repo) / "saklanan").exists())

    def test_a_commit_of_the_user_during_the_trial_stops_the_engines(self):
        def everything():
            self.git("add", "-A")
            self.git("commit", "--quiet", "-m", "Kullanıcının")

        def other():
            self.write("not.txt", "x\n")
            self.git("add", "not.txt")
            self.git("commit", "--quiet", "-m", "Kullanıcının", "--", "not.txt")
        for step in (everything, other):
            for text in ("işçinin\n", "BOZUK\n"):
                with self.subTest(step.__name__, text=text):
                    patch.stopall()
                    self.setUp()
                    self.needy()
                    self.finds_one(lambda names, turn, text=text: self.fix(text))
                    with self.during(step):
                        self.loop()
                    self.assertNotIn("giderildi", self.git("log", "-1", "--format=%s") if text == "BOZUK\n" or load(self.root, self.repo)["dongu"] else "")
                    self.assertEqual(self.said(SOURCE), "ilk\n")
                    if step is everything:
                        self.assertIn("denemeyi de içine almış: " + SOURCE, self.reason())
                        self.git("commit", "--quiet", "-am", "Geri aldım")
                    elif text == "işçinin\n":
                        self.assertIn("projede commit atılmış", self.reason())
                        jobs = len(self.jobs)
                        self.assertEqual(self.loop(), 0, self.output.getvalue())
                        self.assertEqual((len(self.jobs), self.said(SOURCE)), (jobs, text))

    def test_what_the_user_commits_during_the_trial_stays_as_they_committed_it(self):
        """Their commit holds nothing of the attempt; their files need each other."""
        for text in ("işçinin\n", "BOZUK\n"):
            for closing in (False, True):
                with self.subTest(text=text, closing=closing):
                    patch.stopall()
                    self.setUp()
                    self.write("src/kul.py", "eski\n")
                    self.needy()

                    def theirs():
                        self.write(SOURCE, "kullanıcının\n")
                        self.write("src/kul.py", "yenisini ister\n")
                        self.write("src/ek.py", "kullanıcının eki\n")
                        self.git("add", "-A")
                        self.git("commit", "--quiet", "-m", "Kullanıcının")
                    self.finds_one(lambda names, turn, text=text: (self.fix(text), self.put("src/ek.py", "x\n"), self.put("src/uc.py", "x\n")))
                    with self.during(lambda: (self.git("reset", "--quiet"), (self.repo / "src/uc.py").unlink(), theirs())):
                        self.assertEqual(self.loop(), 1)
                    for name, said in ((SOURCE, "kullanıcının\n"), ("src/ek.py", "kullanıcının eki\n"), ("src/kul.py", "yenisini ister\n")):
                        self.assertEqual(self.said(name), said)
                    self.assertEqual((dirty(self.repo), self.git("log", "-1", "--format=%s")), ([], "Kullanıcının"))
                    self.assertIn("parçalar olabilir; dokunmadım: src/ek.py, " + SOURCE, self.reason())
                    self.assertNotIn("içine almış", self.output.getvalue())
                    self.assertFalse({SOURCE, "src/ek.py"} & load(self.root, self.repo)["dongu"]["saklanan"].keys())  # They are where they were.
                    if closing:
                        self.assertEqual(self.close(), 0)
                        for wrong in ("aynı değil", "ondan bir şey yok"):
                            self.assertNotIn(wrong, self.output.getvalue())
                        self.assertIn("parçalar olabilir\n- src/ek.py\n- " + SOURCE, self.output.getvalue())
                        self.assertEqual(dirty(self.repo), [])
                    else:  # The correction is made again, from what they made of the files.
                        seen = []
                        self.work = lambda names, turn: (seen.append((self.place / SOURCE).read_text(encoding="utf-8")), self.fix("ikisi\n"))
                        self.assertEqual(self.loop(), 0, self.output.getvalue())
                        self.assertEqual((seen, self.said(SOURCE)), (["kullanıcının\n"], "ikisi\n"))

    def test_what_the_user_built_on_the_attempt_and_committed_can_be_completed(self):
        for every in (False, True):
            with self.subTest(every=every):
                self.again()
                self.finds_one(lambda names, turn: (self.fix("import ek\n"), self.put("src/ek.py", "x = 1\n")))

                def theirs(every=every):
                    self.write(SOURCE, "import ek\nbenim = 7\n")
                    if every:
                        self.git("add", "-A")
                    self.git("commit", "--quiet", "-am", "Kullanıcının")
                with self.during(theirs):
                    self.assertEqual(self.loop(), 1)
                said = self.reason()
                self.assertEqual((self.said(SOURCE), (self.repo / "src/ek.py").exists()), ("import ek\nbenim = 7\n", False))
                self.assertIn("parçalar olabilir; dokunmadım: " + SOURCE, said)
                self.assertNotIn("Senin dosyalarına", said)
                self.assertEqual("denemeyi de içine almış: src/ek.py" in said, every)
                kept = Path(load(self.root, self.repo)["dongu"]["saklanan"]["src/ek.py"])
                self.assertEqual(kept.read_text(encoding="utf-8"), "x = 1\n")
                self.assertIn(f"önce denenen hâllerini buradan geri koy: src/ek.py (yeni dosyaydı) → {kept}; sonra", said)
                self.assertIn("Ürün şu an çalışmıyor olabilir", said)
                self.assertEqual(said.count("kaydet (commit et)"), 1)  # One order, not two that contradict each other.
                self.assertEqual(self.close(), 0)
                self.assertNotIn("ondan bir şey yok", self.output.getvalue())
                self.assertIn("parçalar olabilir\n- " + SOURCE, self.output.getvalue())
                self.assertIn(f"- src/ek.py: {kept}", self.output.getvalue())

    def test_a_history_the_user_changes_during_the_trial_is_told_as_that(self):
        for how in ("--soft", "--hard"):
            with self.subTest(how):
                self.again()
                self.write("not.txt", "geri alınacak\n")
                self.write(SOURCE, "ikinci\n")
                self.git("add", "-A")
                self.git("commit", "--quiet", "-m", "İkinci")
                self.finds_one(lambda names, turn: (self.fix("işçinin\n"), self.put("src/ek.py", "x\n")))
                with self.during(lambda how=how: self.git("reset", "--quiet", how, "HEAD~1")):
                    self.assertEqual(self.loop(), 1)
                self.assertIn("geçmişini değiştirdin", self.reason())
                for wrong in ("commit attın", "commit atılmış", "içine almış"):
                    self.assertNotIn(wrong, self.output.getvalue())
                self.assertEqual((self.said(SOURCE), (self.repo / "src/ek.py").exists()), ("ikinci\n" if how == "--soft" else "ilk\n", False))

    def test_a_correction_made_from_what_the_user_took_back_is_made_again(self):
        """The change that was taken back is in no file of the correction."""
        for early in (False, True):
            with self.subTest(early=early):
                self.again()
                self.write("not.txt", "geri alınacak\n")
                self.git("add", "-A")
                self.git("commit", "--quiet", "-m", "İkinci")
                back, seen = (lambda: self.git("reset", "--quiet", "--hard", "HEAD~1")), []

                def work(names, turn, early=early):
                    seen.append((self.place / "not.txt").exists())
                    self.fix("işçinin\n")
                    if early and len(seen) == 1:
                        back()
                self.finds_one(work)
                with nullcontext() if early else self.during(back):
                    self.assertEqual(self.loop(), 1)
                self.assertIn("geçmişini değiştirdin", self.reason())
                self.assertEqual(self.said(SOURCE), "ilk\n")
                self.assertEqual(self.loop(), 0, self.output.getvalue())
                self.assertEqual((seen, self.said(SOURCE), dirty(self.repo)), ([True, False], "işçinin\n", []))

    def test_what_git_does_not_tell_about_the_users_commits_is_said_after_the_files_are_back(self):
        self.product()
        self.finds_one(lambda names, turn: self.fix("yeni\n"))
        self.killed("write", True)
        with patch.object(project_loop_copy, "committed", side_effect=ValueError("geçmiş okunamadı")):
            self.assertEqual(self.loop(), 1)
        self.assertIn("geçmiş okunamadı", self.reason())
        self.assertEqual(self.said(SOURCE), "ilk\n")

    def test_what_the_user_changed_again_after_their_commit_stays_too(self):
        self.product()

        def theirs():
            self.write(SOURCE, "kullanıcının\n")
            self.git("commit", "--quiet", "-am", "Kullanıcının")
            self.write(SOURCE, "kullanıcının, sonra\n")
        self.finds_one(lambda names, turn: self.fix("işçinin\n"))
        with self.during(theirs):
            self.assertEqual(self.loop(), 1)
        self.assertEqual(self.said(SOURCE), "kullanıcının, sonra\n")
        self.assertEqual(self.loop(), 1)
        self.assertIn("hâlâ kaydedilmemiş", self.reason())

    def test_closing_names_the_files_a_commit_of_the_user_holds_as_they_were_tried(self):
        self.product()
        self.finds_one(lambda names, turn: self.fix("işçinin\n"))
        with self.during(lambda: self.git("commit", "--quiet", "-am", "Kullanıcının")):
            self.assertEqual(self.loop(), 1)
        self.assertIn("denemeyi de içine almış: " + SOURCE, self.reason())
        self.assertEqual((self.close(), self.said(SOURCE), dirty(self.repo)), (0, "ilk\n", [SOURCE]))
        self.assertIn("son commit'le aynı değil", self.output.getvalue())
        self.assertIn("\n- " + SOURCE, self.output.getvalue())
        self.assertNotIn("ondan bir şey yok", self.output.getvalue())

    def test_closing_does_not_name_what_the_user_has_seen_to(self):
        self.product()
        self.finds_one(lambda names, turn: self.fix("işçinin\n"))
        with self.during(lambda: self.git("commit", "--quiet", "-am", "Kullanıcının")):
            self.assertEqual(self.loop(), 1)
        self.git("commit", "--quiet", "-am", "Doğru hâli")
        self.assertEqual(self.close(), 0)
        self.assertNotIn("aynı değil", self.output.getvalue())

    def test_a_commit_of_the_user_right_before_the_engines_stops_it(self):
        self.product()
        self.finds_one(lambda names, turn: self.fix("işçinin\n"))
        whole = project_loops.Loop.moved

        def moved(run, told):
            found = whole(run, told)
            self.write("not.txt", "x\n")
            self.git("add", "not.txt")
            self.git("commit", "--quiet", "-m", "Kullanıcının", "--", "not.txt")
            return found
        with patch.object(project_loops.Loop, "moved", autospec=True, side_effect=moved):
            self.assertEqual(self.loop(), 1)
        self.assertEqual((self.git("log", "-1", "--format=%s"), self.said("not.txt"), self.said(SOURCE), dirty(self.repo)),
                         ("Kullanıcının", "x\n", "ilk\n", []))

    def old_record(self, change):
        self.product()
        self.finds_one(lambda names, turn: self.fix("yeni\n"))
        self.killed("write", True)
        state = load(self.root, self.repo)
        change(state)
        store(self.root, self.repo, state)

    def test_a_record_of_an_older_engine_is_told_and_can_always_be_closed(self):
        def delivery(state):
            told = state["dongu"]["aktarim"]
            del told["agac"], told["denenen"]
            told.update(hazir=True, kaydedildi=False)

        def field(state):
            del state["dongu"]["saklanan"]

        def nothing(state):
            state["dongu"] = {"profil": "guvenlik"}

        def list_(state):
            state["dongu"] = ["bozuk"]

        def rows(state):
            state["dongu"]["bulgular"]["guvenlik-1-1"] = "bozuk"

        def job(state):
            state["dongu"]["is"] = {"anahtar": "@dongu-x"}
        for change in (delivery, field, nothing, list_, rows, job):
            with self.subTest(change.__name__):
                patch.stopall()
                self.setUp()
                self.old_record(change)
                before = self.files()
                for command in ("loop", "run"):
                    with self.assertRaisesRegex(ValueError, "kaydını okuyamıyorum.*loop --close"):
                        self.loop() if command == "loop" else project.execute(
                            self.root, self.repo, project.parser().parse_args(["run", "--minutes", "5"]), time.monotonic())
                self.assertEqual(self.close(), 0)
                said = self.output.getvalue()
                self.assertIn("ürüne dokunmadan kapattım", said)
                if change is delivery:
                    self.assertIn(SOURCE, said)
                    self.assertIn("yedek-", said)
                self.assertEqual((self.files(), load(self.root, self.repo)["dongu"]), (before, None))
                self.write(SOURCE, "ilk\n")
                self.answers = {}
                self.assertEqual(self.loop(), 0, self.output.getvalue())

    def test_an_old_note_of_an_index_left_behind_is_told_and_can_be_closed(self):
        self.closed_under_a_lock()
        state = load(self.root, self.repo)
        store(self.root, self.repo, {**state, "esitlenecek": [SOURCE]})
        with self.assertRaisesRegex(ValueError, "loop --close"):
            self.loop()
        self.assertEqual(self.close(), 0)
        self.assertIn("git reset -- <dosya>", self.output.getvalue())
        self.assertIn(SOURCE, self.output.getvalue())
        self.assertIsNone(load(self.root, self.repo)["esitlenecek"])

    def test_a_loop_waits_for_the_lock_before_it_looks_at_anything(self):
        self.closed_under_a_lock()
        lock = self.write(".git/index.lock", "")
        with patch.object(project_loops, "failing", side_effect=AssertionError("önce kilit")), self.assertRaisesRegex(ValueError, "index.lock dosyasını sil"):
            self.loop()
        lock.unlink()

    def test_a_backup_of_files_that_are_all_back_is_swept(self):
        self.product()
        self.finds_one(lambda names, turn: self.fix("yeni\n"))
        self.killed("put")
        self.assertEqual(len([path for path in self.copies() if path.name.startswith("yedek-")]), 1)
        with patch.object(project_loop_copy, "restore", return_value={"src": "yazmaya kapalı"}):
            self.assertEqual(self.close(), 0)
        self.assertEqual((self.said(SOURCE), self.copies()), ("ilk\n", []))

    def test_the_plan_is_not_written_while_a_loop_is_open(self):
        self.product()
        self.cut_off()
        with patch.object(plan_files, "compile_plan", side_effect=AssertionError("yazılmamalı")), \
                self.assertRaisesRegex(ValueError, "hazırlama döngüsü açık. Önce onu bitir"):
            project.execute(self.root, self.repo, project.parser().parse_args(["plan"]), time.monotonic())

    def test_a_file_may_become_a_folder_and_a_folder_a_file(self):
        def to_folder(names, turn):
            (self.place / "ayar").unlink()
            self.put("ayar/genel.txt", "yeni\n")

        def to_file(names, turn):
            shutil.rmtree(self.place / "klasor")
            self.put("klasor", "yeni\n")
        for work, there, gone in ((to_folder, "ayar/genel.txt", "klasor_yok"), (to_file, "klasor", "klasor/ic")):
            for broken in (False, True):
                with self.subTest(work.__name__, broken=broken):
                    patch.stopall()
                    self.setUp()
                    self.write("ayar", "eski\n")
                    self.write("klasor/ic/a.txt", "eski\n")
                    self.needy()
                    before = self.files()
                    self.finds_one(lambda names, turn: (work(names, turn) if turn == 1 and not (self.place / there).is_file() else None,
                                                        self.fix("BOZUK\n") if broken else None))
                    self.assertEqual(self.loop(), int(broken), self.output.getvalue())
                    self.assertEqual(self.git("status", "--porcelain"), "")
                    if broken:
                        self.assertEqual(self.files(), before)
                    else:
                        self.assertEqual(self.said(there), "yeni\n")
                        self.assertFalse((self.repo / gone).exists())

    def test_a_folder_with_other_files_of_the_user_is_not_replaced(self):
        self.write("klasor/a.txt", "eski\n")
        self.product()
        self.write(IGNORE, "*.db\n")
        self.git("add", "-A")
        self.git("commit", "--quiet", "-m", "Kural")
        data = self.write("klasor/kasa.db", "müşteri kaydı")

        def work(names, turn):
            shutil.rmtree(self.place / "klasor")
            self.put("klasor", "yeni\n")
        self.finds_one(work)
        self.loop()
        self.assertEqual(data.read_text(encoding="utf-8"), "müşteri kaydı")
        self.assertIn("klasor (aynı adlı klasörde başka dosyaların var)", self.output.getvalue())

    def test_a_correction_is_tried_in_the_product_as_it_arrives_there(self):
        self.write("src/kod.py", "")
        self.product("import pathlib, runpy, sys; sys.path.insert(0, 'src'); runpy.run_path('src/kod.py')")
        self.write(IGNORE, "lib/\n")
        self.git("add", "-A")
        self.git("commit", "--quiet", "-m", "Kural")
        before = self.git("rev-parse", "HEAD")

        def work(names, turn):
            self.put("src/lib/__init__.py", "")
            self.put("src/lib/yardim.py", "")
            self.put("src/kod.py", "import lib.yardim\n")
        self.finds_one(work)
        self.assertEqual(self.loop(), 1)  # The copy's own check has the file; the product never gets it.
        self.assertEqual(self.states(), {"guvenlik-1-1": "duzeltilemedi"})
        self.assertEqual((self.git("rev-parse", "HEAD"), dirty(self.repo), self.said("src/kod.py")), (before, [], ""))

    def test_what_only_the_user_may_do_is_said_and_never_called_corrected(self):
        def forgets(names, turn):
            self.put(IGNORE, "/.env\n")

        def deletes(names, turn):
            (self.place / ".env").unlink()

        def changes(names, turn):
            self.put(".env", "A=2\n")

        def adds(names, turn):
            self.put(".env.yerel", "A=2\n")
        for work, said in ((forgets, ".env sürüm kaydından çıkarılmalı (gizli dosya)"), (deletes, ".env sürüm kaydından çıkarılmalı"),
                           (changes, ".env değişmeli"), (adds, ".env.yerel değişmeli ya da eklenmeli")):
            with self.subTest(work.__name__):
                patch.stopall()
                self.setUp()
                self.write(".env", "A=1\n")
                self.product()
                before = self.git("rev-parse", "HEAD")
                self.finds_one(work)
                self.assertEqual(self.loop(), 1)
                self.assertEqual((self.states(), len(self.jobs)), ({"guvenlik-1-1": "elle"}, 1))
                self.assertIn("Bunu kendin yapmalısın: " + said, self.output.getvalue())
                self.assertEqual((self.git("rev-parse", "HEAD") == before, self.said(".env")), (work is not forgets, "A=1\n"))
                self.assertEqual((self.git("ls-files", ".env"), dirty(self.repo)), (".env", []))
                self.assertNotIn("giderildi", self.git("log", "-1", "--format=%s"))

    def test_a_part_that_was_committed_before_a_cut_is_known_and_the_rest_left_to_the_user(self):
        self.write(".env", "A=1\n")
        self.product()
        self.finds_one(lambda names, turn: self.put(IGNORE, "/.env\n"))
        self.killed("commit", True)
        self.assertEqual(self.loop(), 1, self.output.getvalue())
        self.assertEqual((self.states(), len(self.jobs), self.said(IGNORE)), ({"guvenlik-1-1": "elle"}, 1, "/.env\n"))

    def test_the_loop_knows_every_private_name_the_engine_knows(self):
        rows = [(name, "100644", "") for name in ("anahtar.pem", "ayarlar.yerel.json", ".env.yerel", "secrets/a.txt", "kimlik/credentials.json",
                                                  ".env.example", "src/a.py")]
        self.product()
        kept, refused = project_loop_copy.sort(self.repo, self.repo, rows)
        self.assertEqual([row[0] for row in kept], [".env.example", "src/a.py"])
        self.assertEqual({*refused.values()}, {"gizli dosya"})

    def test_of_several_findings_only_the_one_about_a_secret_is_left_to_the_user(self):
        self.write(".env", "A=1\n")
        self.product()
        self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Gizli git'te"), finding("Öteki")]}]}
        self.work = lambda names, turn: [self.put(IGNORE, "/.env\n") if "guvenlik-1-1" in names else None,
                                         self.put("src/iyi.py", "iyi\n") if "guvenlik-1-2" in names else None]
        self.assertEqual(self.loop(), 1)
        self.assertEqual(self.jobs, [["guvenlik-1-1", "guvenlik-1-2"], ["guvenlik-1-1"], ["guvenlik-1-2"]])
        self.assertEqual(self.states(), {"guvenlik-1-1": "elle", "guvenlik-1-2": "giderildi"})

    def test_a_loop_that_left_a_file_as_the_user_made_it_is_not_clean(self):
        clean = {"yarim": None, "yerinde": [], "bulgular": {"a": {"durum": "giderildi"}}}
        self.assertFalse(project_loops.unmended(clean))
        self.assertTrue(project_loops.unmended({**clean, "yerinde": [SOURCE]}))

    def test_a_file_that_cannot_be_written_is_no_change_of_a_program(self):
        """No check has run over this delivery, though one ran over the delivery before it."""
        self.needy()
        self.finds_one(lambda names, turn: self.fix("BOZUK\n" if len(self.jobs) == 1 else "yeni\n"))
        whole = project_loop_copy.write

        def breaks(*args):
            if len(self.jobs) == 2:
                self.write(SOURCE, "kullanıcının\n")
                raise OSError(28, "No space left on device", SOURCE)
            return whole(*args)
        with patch.object(project_loop_copy, "write", side_effect=breaks):
            self.assertEqual(self.loop(), 1)
        self.assertEqual(self.said(SOURCE), "kullanıcının\n")
        self.assertIn("yazdığından sonra değişmiş: " + SOURCE, self.reason())

    def test_a_new_rule_takes_no_followed_file_out_of_git(self):
        for rule, names in (("dist/\ndata/\n", ["data/fiyatlar.csv", "dist/sitem.js"]), ("*.py\n", [SOURCE]), ("*.json\n", None), ("/cok\n", None)):
            with self.subTest(rule):
                patch.stopall()
                self.setUp()
                for name in ("dist/sitem.js", "data/fiyatlar.csv", "package.json", *(f"cok/{number}.txt" for number in range(12))):
                    self.write(name, "x\n")
                self.product()
                followed = self.git("ls-files")
                self.finds_one(lambda names, turn, rule=rule: (self.put(IGNORE, rule), self.fix("yeni\n")))
                self.assertEqual(self.loop(), 0, self.output.getvalue())
                self.assertEqual(set(self.git("ls-files").splitlines()) - set(followed.splitlines()) - {'"' + SOURCE + '"'}, {IGNORE})
                self.assertFalse(set(followed.splitlines()) - set(self.git("ls-files").splitlines()))
                self.assertEqual((self.said(SOURCE), dirty(self.repo)), ("yeni\n", []))  # Also a file that is now ignored is corrected.
                self.assertIn("hâlâ git'te", self.output.getvalue())
                self.assertIn("- cok/ (12 dosya)" if names is None and "cok" in rule else "", self.output.getvalue())
                if names:
                    self.assertEqual(self.past()["kayitta"], names)

    def test_a_program_mark_is_brought_in(self):
        self.write("calistir.sh", "#!/bin/sh\n")
        self.product()

        def work(names, turn):
            self.put("yeni.sh", "#!/bin/sh\n")
            for name in ("calistir.sh", "yeni.sh"):
                (self.place / name).chmod(0o755)
                self.git("add", "--chmod=+x", name, place=self.place)
        self.finds_one(work)
        self.assertEqual(self.loop(), 0, self.output.getvalue())
        self.assertEqual([row.split()[0] for row in self.git("ls-files", "--stage", "calistir.sh", "yeni.sh").splitlines()], ["100755"] * 2)
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_the_copy_does_not_tell_where_the_product_is_and_holds_nothing_set_aside(self):
        self.product()
        self.write(SOURCE, "kenara konan gizli metin\n")
        self.git("stash", "--quiet")
        self.git("tag", "etiket")
        begun = self.git("branch", "--show-current")
        self.git("switch", "--quiet", "-c", "yan")
        self.write("yan.txt", "yan daldaki metin\n")
        self.git("add", "yan.txt")
        self.git("commit", "--quiet", "-m", "Yan")
        self.git("switch", "--quiet", begun)
        (self.repo / ".git/info").mkdir(exist_ok=True)
        (self.repo / ".git/info/exclude").write_text("/gizlice\n", encoding="utf-8")
        self.git("config", "core.autocrlf", "input")
        seen = {}

        def work(names, turn):
            self.fix("yeni\n")
            self.put("gizlice/a.txt", "x")
            self.put(".engineering-submissions/a.json", "{}")
            names = [row.split()[0] for row in self.git("cat-file", "--batch-all-objects", "--batch-check", place=self.place).splitlines() if " blob " in row]
            seen.update(blobs="".join(self.git("cat-file", "blob", name, place=self.place) for name in names),
                        log=self.git("reflog", "--all", place=self.place), env=dict(os.environ),
                        text="".join(path.read_text(encoding="utf-8", errors="replace") for path in (self.place / ".git").rglob("*")
                                     if path.is_file() and "objects" not in path.parts),
                        exclude=(self.place / ".git/info/exclude").read_text(encoding="utf-8"),
                        ends=self.git("config", "--local", "core.autocrlf", place=self.place), refs=self.git("for-each-ref", place=self.place))
        self.finds_one(work)
        with patch.dict(os.environ, {"PWD": str(self.repo), "OLDPWD": "C:/baska", "URUN": self.repo.as_posix() + "/src",
                                     "YOLLAR": os.pathsep.join(["C:/a", str(self.repo / "bin")]), "CIFT": str(self.repo).replace("\\", "\\\\"),
                                     "ADRES": "file:///" + self.repo.as_posix().replace(":", "%3A")}):
            self.assertEqual(self.loop(), 0, self.output.getvalue())
            self.assertEqual(os.environ["PWD"], str(self.repo))
        self.assertIn("ilk", seen["blobs"])
        self.assertNotIn("kenara konan", seen["blobs"])
        self.assertNotIn("yan daldaki", seen["blobs"])
        self.assertNotIn("clone", seen["log"])
        self.assertNotIn(self.repo.name, seen["text"])
        self.assertFalse([name for name, value in seen["env"].items() if self.repo.name in value])
        self.assertFalse({"PWD", "OLDPWD", "URUN"} & seen["env"].keys())
        self.assertEqual(seen["env"]["YOLLAR"], "C:/a")
        self.assertIn("/gizlice", seen["exclude"])
        self.assertEqual(seen["ends"], "input")
        self.assertNotIn("etiket", seen["refs"])
        self.assertEqual(self.past()["aktarilmayan"], {})
        self.assertFalse((self.repo / "gizlice").exists() or (self.repo / ".engineering-submissions").exists())

    def test_nothing_behind_a_link_of_the_copy_is_brought_in(self):
        self.product()
        outside = self.root / "disari"
        outside.mkdir()
        (outside / "a.txt").write_text("dışarıdaki", encoding="utf-8")

        def work(names, turn):
            self.fix("yeni\n")
            if os.name == "nt":
                subprocess.run(["cmd", "/c", "mklink", "/J", str(self.place / "bagli"), str(outside)], check=True, capture_output=True)
            else:
                os.symlink(outside, self.place / "bagli", target_is_directory=True)
        self.finds_one(work)
        self.assertEqual(self.loop(), 0, self.output.getvalue())
        self.assertTrue(all("bağ" in why for why in self.past()["aktarilmayan"].values()) and self.past()["aktarilmayan"])
        self.assertFalse((self.repo / "bagli").exists())
        self.assertTrue((outside / "a.txt").is_file())  # Deleting the copy does not follow the link.

    def test_working_folders_of_a_killed_engine_are_cleared(self):
        self.product()
        area = project_loop_copy.area(self.root, self.repo)
        (area / "fark-abc123/objects").mkdir(parents=True)
        self.assertEqual(self.loop(), 0)
        self.assertEqual(self.copies(), [])

    def test_an_index_lock_left_behind_stops_before_anything_is_written(self):
        self.product()
        before = self.files()
        self.finds_one(lambda names, turn: self.fix("yeni\n"))
        lock = self.repo / ".git/index.lock"
        whole = project_loops.busy

        def locked(repo):
            lock.write_text("", encoding="utf-8")
            return whole(repo)
        with patch.object(project_loops, "busy", side_effect=locked):
            self.assertEqual(self.loop(), 1)
        self.assertIn("index.lock dosyasını sil", self.reason())
        self.assertEqual(self.files(), before)
        lock.unlink()
        self.assertEqual(self.loop(), 0, self.output.getvalue())

    def test_closing_ends_every_stop_and_deletes_the_copy(self):
        def conflicts(names, turn):
            self.write(SOURCE, "kullanıcının\n")
            self.fix("işçinin\n")

        def cut(names, turn):
            self.fix("yarım\n")
            raise goal.TurnInterrupted("kesildi")

        def runs_out(names, turn):
            raise goal.BudgetExhausted("süre")
        for work in (conflicts, cut, runs_out):
            with self.subTest(work.__name__):
                self.again()
                self.finds_one(work)
                self.assertEqual(self.loop(), 1)
                self.assertIn("loop --close", self.reason())
                self.assertTrue(self.copies())
                with patch.object(goal, "native_path", side_effect=ValueError("araç yok")), \
                        patch("assurance.synchronize", side_effect=ValueError("hafıza yok")):  # What blocks the loop may not block this.
                    self.assertEqual(self.close(), 0)
                self.assertIn("kullanıcı tarafından kapatıldı", self.output.getvalue())
                self.assertIn("Açık kalan\n- guvenlik-1-1: Kötü", self.output.getvalue())
                self.assertEqual(self.copies(), [])
                state = load(self.root, self.repo)
                self.assertEqual((state["dongu"], state["kopyalar"], state["jobs"]), (None, [], {}))
                if work is conflicts:
                    self.assertEqual(self.said(SOURCE), "kullanıcının\n")
                    self.git("commit", "--quiet", "-am", "Kullanıcının")
                self.assertEqual(dirty(self.repo), [])
                self.work = lambda names, turn: self.fix("tamam\n")
                self.answers = {}
                self.assertEqual(self.loop(), 0, self.output.getvalue())  # Another loop starts,
                self.assertEqual(self.run_queue(load(self.root, self.repo))["status"], "ready")  # and so does the engine itself.

    def test_revising_is_possible_after_closing(self):
        self.product()
        self.cut_off()
        self.close()
        args = project.parser().parse_args(["revise", "--feedback-text", "Koyu olsun.", "--minutes", "1"])
        with patch.object(project, "drive", return_value={"status": "ready", "reason": ""}), redirect_stdout(StringIO()), \
                patch.object(project, "ready_summary", return_value=""), patch.object(project.owner_words, "owe_round"):
            self.assertEqual(project.execute(self.root, self.repo, args, time.monotonic()), 0)
        self.assertEqual(load(self.root, self.repo)["setup"]["action"], "revise")

    def test_a_loop_closes_where_git_itself_no_longer_works(self):
        self.product()
        self.cut_off()
        with (self.repo / ".git/config").open("a", encoding="utf-8") as handle:
            handle.write("[bozuk\n")
        self.output = StringIO()
        with redirect_stdout(self.output), patch.object(project.life, "ROOT", self.root), patch.object(project.Path, "cwd", return_value=self.repo / "src"):
            self.assertEqual(project.main(["loop", "--close"]), 0)
        self.assertIn("Döngü kapandı ama projeye tam bakılamadı", self.output.getvalue())
        self.assertIn("Git'in kendi iletisi (İngilizce):", self.output.getvalue())
        self.assertNotIn("Sonra aynı komutla", self.output.getvalue())
        self.assertIsNone(load(self.root, self.repo)["dongu"])

    def test_a_copy_a_program_still_holds_is_named_and_deleted_later(self):
        self.product()
        self.finds_one(lambda names, turn: self.fix("yeni\n"))
        whole = shutil.rmtree

        def held(path, *args, **options):
            if Path(path).name.startswith("urun-"):
                raise PermissionError(13, "kullanılıyor")
            whole(path, *args, **options)
        with patch.object(project_loop_copy.shutil, "rmtree", side_effect=held):
            self.assertEqual(self.loop(), 0, self.output.getvalue())
        self.assertIn("Silinemeyen kopya ya da yedek klasörü", self.output.getvalue())
        self.assertTrue(self.copies())
        self.answers = {}
        self.assertEqual(self.loop(), 0)
        self.assertEqual([path for path in self.copies() if path.name.startswith("urun")], [])

    def test_only_a_folder_the_engine_made_is_ever_deleted(self):
        self.product()
        area = project_loop_copy.area(self.root, self.repo)
        outside = self.root / "disari"
        outside.mkdir()
        if os.name == "nt":
            subprocess.run(["cmd", "/c", "mklink", "/J", str(area / "urun-9"), str(outside)], check=True, capture_output=True)
        else:
            os.symlink(outside, area / "urun-9", target_is_directory=True)
        for place in (self.repo, area, area / "baska", self.root / "urun-1", area / "urun-1/ic", area / "urun-9"):
            with self.assertRaisesRegex(ValueError, "silinmez"):
                project_loop_copy.discard(self.root, self.repo, place)
            with self.assertRaisesRegex(ValueError, "yedek sayılmaz"):
                project_loop_copy.backup(self.root, self.repo, {"yedek": str(place)})
        self.assertTrue(outside.is_dir())
        self.assertTrue(self.repo.is_dir())

    def test_a_loop_that_cannot_open_leaves_no_copy(self):
        self.product()
        with patch.object(project_loops.copies, "approve", side_effect=ValueError("onaylanamadı")), self.assertRaisesRegex(ValueError, "onaylanamadı"):
            self.loop()
        self.assertEqual((self.copies(), load(self.root, self.repo).get("dongu")), ([], None))

    def test_a_check_that_names_the_products_folder_runs_in_the_product(self):
        self.product(CHECK + f"  # {self.repo.as_posix()}")
        self.finds_one(lambda names, turn: self.fix("BOZUK\n"))
        self.assertEqual(self.loop(), 1)
        self.assertIn("yalnız üründe denenecek: ürün testi", self.output.getvalue())
        self.assertEqual(self.said(SOURCE), "ilk\n")

    def test_line_ends_alone_are_no_change_of_the_user(self):
        self.product()
        self.git("config", "core.autocrlf", "true")
        (self.repo / SOURCE).write_bytes(b"ilk\r\n")
        self.git("add", SOURCE)
        self.finds_one(lambda names, turn: self.fix("yeni\n"))
        self.assertEqual(self.loop(), 0, self.output.getvalue())
        self.assertEqual(self.said(SOURCE).split(), ["yeni"])

    def test_a_renewed_reviewer_is_committed_alone(self):
        self.product()
        self.cut_off()
        config = json.loads(self.said(CHECKS))

        def renew(*args):
            self.write(CHECKS, json.dumps(config, indent=1))
            life.enable(self.root, self.repo, approve=True)
        with patch.object(project_loops, "refresh_reviewer", side_effect=renew):
            self.assertEqual(self.loop(), 0, self.output.getvalue())
        self.assertEqual(self.git("log", "-1", "--format=%s", "--", CHECKS), "Bağımsız inceleyici yenilendi")
        self.assertEqual(self.git("show", "--format=", "--name-only", "HEAD"), SOURCE)


@only_own_tests
class PlainPlanLoops(test_plan_files.PlainPlan):
    def setUp(self):
        super().setUp()
        plan_files.compile_plan(self.repo)
        self.rows = queue_rows(self.repo)[0]
        self.state = {"paths": record_paths(self.repo), "done": {}, "plan": contracts(self.repo, self.rows), "sistem_kararlari": []}
        subprocess.run(["git", "-C", str(self.repo), "add", "-A"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=K", "-c", "user.email=k@localhost", "commit", "-qm", "Ürün"], check=True)

    def test_the_question_is_a_file_of_the_plan_that_holds_up_no_job(self):
        run = project_loops.Loop.__new__(project_loops.Loop)
        run.root, run.repo, run.state = self.repo.parent, self.repo, self.state
        self.enterContext(patch.object(project_loops, "load", return_value=self.state))
        self.enterContext(patch.object(project_loops, "store"))
        run.copy = self.enterContext(tempfile.TemporaryDirectory()) + "/urun-1"
        run.copy = Path(run.copy).resolve()
        project_loop_copy.clone(run.root, self.repo, run.copy)
        self.enterContext(patch.object(project_loops.Loop, "enter_copy"))
        row = {"id": "guvenlik-1-1", "kusur": "- Giriş: yok", "degisen": "Açılışta şifre sorulur: evet."}
        run.state["dongu"] = {"bulgular": {row["id"]: row}, "dal": branch(self.repo), "aktarim": None, "aktarilmayan": {}, "saklanan": {}, "kayitta": [], "yerinde": [], "degisik": [],
                              "kopya": {"yol": str(run.copy), "bas": head(self.repo)}}
        run.ask_owner([row])
        opened = check(self.repo)[2]["guvenlik-1-1"]
        self.assertEqual((opened["engelleyici"], opened["hedefler"]), (False, []))
        self.assertEqual(opened["secenekler"]["Yapılsın"], "Açılışta şifre sorulur: evet.")
        self.assertIn("Giriş: yok", opened["soru"])
        self.assertEqual(contracts(self.repo, queue_rows(self.repo)[0]), self.state["plan"])
        self.assertEqual(dirty(self.repo), [])
        # A planner that writes the same label into its own question still holds up the jobs.
        self.write("proje/sorular/kendi.md", "---\nengelleyici: hayir\nisler: 02_rapor\n---\nHangisi?\n- A: a\n- B: b\n")
        plan_files.compile_plan(self.repo, self.state)
        opened = check(self.repo)[2]
        self.assertEqual((opened["kendi"]["engelleyici"], opened["guvenlik-1-1"]["engelleyici"]), (True, False))

    def test_a_product_with_a_screen_is_looked_at_again_after_every_correction(self):
        screen = project_loop_work.screens(self.repo)
        self.assertEqual(screen["dosyalar"], ["index.html", "kasa.js"])
        self.assertIn("playwright", project_loop_work.tools(screen))
        row = {"id": "guvenlik-1-1", "kusur": "Kötü", "yer": "kasa.js:1", "kanit": "x", "neden": "", "degisen": "Şifre"}
        spec = project_loop_work.definition(self.repo, "proje/is-kayitlari/dongu.md", [row], screen)
        self.assertLessEqual({"guvenlik-1-1", "urun_ayni", "ekran_goruldu", "ekran_son_haliyle"}, set(spec["acceptance_criteria"]))
        self.assertIn("proje/ekran-goruntuleri/01_prototip/", "\n".join(spec["constraints"]))
        told = project_loop_work.definition(self.repo, "proje/is-kayitlari/dongu.md", [row], screen, [{**row, "kusur": "Giriş yok"}])
        self.assertIn("bunlara dokunma", "\n".join(told["constraints"]))
        self.assertNotIn("bunlara dokunma", "\n".join(spec["constraints"]))
        self.assertIn("Koyu ve sakin dursun", "\n".join(spec["constraints"]))
        unseen = {"history": [{"failures": [project_loop_work.NO_PICTURE + " (x)"]}] * 3}
        self.assertTrue(project_loop_work.given_up(unseen))


class Profiles(unittest.TestCase):
    def test_the_first_two_profiles_are_definitions(self):
        for name in ("guvenlik", "temiz-kod"):
            chosen = profile(name)
            self.assertGreaterEqual(len(chosen["sorular"]), 4)
            self.assertTrue(all(text.endswith("?") and "sahip" not in text.casefold() for text in chosen["sorular"]))
        with self.assertRaisesRegex(ValueError, "Olanlar: guvenlik, temiz-kod"):
            profile("hiz")

    def test_a_broken_definition_is_refused(self):
        good = {"konu": "hız", "sorular": ["Yavaş mı?"], "urune_ozel": "Neresi?"}
        with patch.object(project_loop_audit, "template", return_value=json.dumps({"hiz": good})):
            self.assertEqual(profile("hiz"), good)  # A new profile is a definition, not code.
        for bad in ({"hiz": {**good, "sorular": []}}, {"hiz": {**good, "sorular": ["a?", "a?"]}}, {"hiz": {**good, "urune_ozel": " "}},
                    {"hiz": {"konu": "hız"}}, {"hiz": {**good, "kural": "x"}}, {"Hız": good}, {}, []):
            with self.subTest(bad), patch.object(project_loop_audit, "template", return_value=json.dumps(bad)), \
                    self.assertRaises(ValueError):
                profile("hiz")

    def test_each_role_carries_its_own_question(self):
        for text, role in ((SCOUT, goal_roles.LOOP_SCOUT), (AUDIT, goal_roles.LOOP_AUDITOR)):
            self.assertEqual({key for key, _, question in goal_roles.QUESTIONS if question in text}, set(goal_roles.asked(role)))

    def test_the_audit_session_reads_the_product_and_nothing_more(self):
        with patch.object(project_orchestrator.assurance, "claude_call", return_value={}) as claude:
            project_orchestrator.ask(("claude", "opus"), "claude", "x", 5, AUDIT, project="ürün", schema=AUDIT_SCHEMA)
        self.assertEqual((claude.call_args.args[2], claude.call_args.kwargs["tools"]), (AUDIT_SCHEMA, "Read,Grep,Glob"))
        with patch.object(project_orchestrator.assurance, "codex_call", return_value={}) as codex:
            project_orchestrator.ask(("codex", None), "codex", "x", 5, AUDIT, project="ürün", schema=AUDIT_SCHEMA)
        self.assertEqual((codex.call_args.args[2], codex.call_args.kwargs["tools"]), (AUDIT_SCHEMA, "read"))


if __name__ == "__main__":
    unittest.main()
