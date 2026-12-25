"""Finishing loops with real repositories, real checks, and stand-ins for the auditor and the worker."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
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
        patch("usage_limits.full_until", return_value=0).start()  # The real one reads the logs of this computer.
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
        return [path for path in (self.root / "engineering-state/hazirlama").glob("*/*")]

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
        self.assertIn("bağlantı koptu", json.loads(self.output.getvalue().splitlines()[-1])["reason"])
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
        reason = json.loads(self.output.getvalue().splitlines()[-1])["reason"]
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
        return json.loads(self.output.getvalue().splitlines()[-1])["reason"]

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
        for needy, said in ((False, "ürüne yalnız tutan düzeltme yazılır"), (True, "Şu kontroller kopyada çalışmıyor: ürün testi")):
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
        rows = [("a/.GIT/config", "100644", ""), ("bag", "120000", ""), ("ic", "160000", ""), ("src/iyi.py", "100644", "")]
        why = {"a/.GIT/config": "sürüm kaydının iç dosyası", "bag": "bağ ya da iç içe proje", "ic": "bağ ya da iç içe proje"}
        outside = self.root / "disari"
        outside.mkdir()
        try:
            os.symlink(outside, self.repo / "bagli", target_is_directory=True)
            rows.append(("bagli/x.py", "100644", ""))
            why["bagli/x.py"] = "proje klasörünün dışı"
        except OSError:
            pass  # This computer may not make links.
        self.assertEqual(project_loop_copy.sort(self.repo, rows), ([("src/iyi.py", "100644", "")], why))

    def test_a_file_the_user_deleted_meanwhile_stops_the_delivery(self):
        self.product()

        def work(names, turn):
            (self.repo / SOURCE).unlink()
            self.fix("yeni\n")
        self.finds_one(work)
        self.assertEqual(self.loop(), 1)
        self.assertIn("sen de değiştirmişsin: " + SOURCE, self.reason())
        self.assertFalse((self.repo / SOURCE).exists())

    def test_a_rule_the_worker_dropped_brings_nothing_ignored_in_and_opens_no_data(self):
        self.product()
        self.ignored("veri/kasa.db", "müşteri kaydı")

        def work(names, turn):
            self.fix("yeni\n")
            self.put(IGNORE, "")
            self.put("veri/yeni.db", "x")
        self.finds_one(work)
        before = self.git("rev-parse", "HEAD")
        self.assertEqual(self.loop(), 1)
        self.assertIn("kayda açıyordu: veri/kasa.db", self.output.getvalue())
        self.assertIn("- veri/yeni.db (projende sürüm kaydına alınmayan bir yer)", self.output.getvalue())
        self.assertEqual((self.git("rev-parse", "HEAD"), dirty(self.repo), self.said("veri/kasa.db")), (before, [], "müşteri kaydı"))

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
        for case in ("gizlenen", "yeni", "hazırlanan"):
            with self.subTest(case):
                self.again()

                def work(names, turn, case=case):
                    self.fix("işçinin\n")
                    self.put("src/ek.py", "işçinin\n")
                    if case == "gizlenen":
                        self.git("update-index", "--assume-unchanged", SOURCE)
                    elif case == "yeni":
                        self.write("src/ek.py", "kullanıcının\n")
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

    def test_the_engine_cut_off_while_it_writes_puts_the_product_back_or_finds_its_commit(self):
        whole = project_loops.commit
        for committed in (False, True):
            for closing in (False, True):
                with self.subTest(committed=committed, closing=closing):
                    self.again()
                    before = self.files()
                    self.finds_one(lambda names, turn: (self.fix("yeni\n"), self.put("yeni/a.py", "x\n")))

                    def cut(*args, committed=committed):
                        if committed:
                            whole(*args)
                        raise KeyboardInterrupt
                    with patch.object(project_loops, "commit", side_effect=cut), patch.object(project_loops.Loop, "take_out"), \
                            self.assertRaises(KeyboardInterrupt):
                        self.loop()
                    self.assertEqual(self.said(SOURCE), "yeni\n")
                    if closing:
                        self.assertEqual(self.close(), 0)
                    else:
                        self.assertEqual(self.loop(), 0, self.output.getvalue())
                    self.assertEqual(dirty(self.repo), [])
                    if closing and not committed:
                        self.assertEqual(self.files(), before)
                    else:
                        self.assertEqual(self.said("yeni/a.py"), "x\n")
                        self.assertEqual(len(self.git("log", "--format=%s").splitlines()), 2)
                    self.assertEqual(self.copies(), [])

    def test_a_file_the_user_changed_while_it_was_tried_is_not_put_back_and_is_named(self):
        self.needy()

        def work(names, turn):
            self.fix("BOZUK\n")
        self.finds_one(work)
        whole = project_loops.failing

        def tries(root, repo):
            found = whole(root, repo)
            if repo == self.repo and found:
                self.write(SOURCE, "kullanıcının\n")
            return found
        with patch.object(project_loops, "failing", side_effect=tries):
            self.assertEqual(self.loop(), 1)
        self.assertEqual(self.said(SOURCE), "kullanıcının\n")
        self.close()
        self.assertIn("eski hâline döndürülmeyen dosyalar; bakıp düzelt\n- " + SOURCE, self.output.getvalue())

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
        self.assertIn("Projeye tam bakılamadı", self.output.getvalue())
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
        self.assertIn("Silinemeyen kopya klasörü", self.output.getvalue())
        self.assertTrue(self.copies())
        self.answers = {}
        self.assertEqual(self.loop(), 0)
        self.assertEqual([path for path in self.copies() if path.name.startswith("urun")], [])

    def test_only_a_folder_the_engine_made_is_ever_deleted(self):
        self.product()
        area = project_loop_copy.area(self.root, self.repo)
        for place in (self.repo, area, area / "baska", self.root / "urun-1", area / "urun-1/ic"):
            with self.assertRaisesRegex(ValueError, "silinmez"):
                project_loop_copy.discard(self.root, self.repo, place)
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
        self.assertIn("Şu kontroller kopyada çalışmıyor: ürün testi", self.output.getvalue())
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
        run.state["dongu"] = {"bulgular": {row["id"]: row}, "dal": branch(self.repo), "aktarim": None, "aktarilmayan": {}, "elde_kalan": [],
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
