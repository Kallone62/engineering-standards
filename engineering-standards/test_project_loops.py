"""Finishing loops with a real repository, real checks, and stand-ins for the auditor and the worker."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

import goal
import goal_roles
import project
import project_loop_audit
import project_loop_guard
import project_loop_work
import project_loops
import project_orchestrator
import plan_files
import write_guard
from project_loop_audit import AUDIT, AUDIT_SCHEMA, SCOUT, profile
from project_loop_git import branch, commit, commits, dirty, head, take_back
from project_loop_outside import among, damage, equal, kept, look, outside
import project_loop_outside
from project_inputs import write_json
from project_plan import QUEUE, check, questions, queue_rows, read_json, record_paths, registry
from project_runtime import contracts, load, store
import test_plan_files
import test_project
from test_project import DECISION, FINAL, QUESTIONS
from test_project_roles import only_own_tests

FIXED_QUESTIONS = ("Açık var mı?", "Sızıntı var mı?")
OWN_QUESTION = "Özet başkasına görünür mü?"
SOURCE, IGNORE = "src/İş 0.py", ".gitignore"
CHECK = "import pathlib, sys; sys.exit('BOZUK' in pathlib.Path('src/İş 0.py').read_text(encoding='utf-8') or pathlib.Path('dist/bozuk').exists())"


def finding(text, changes=""):
    return {"kusur": text, "yer": SOURCE + ":1", "kanit": "satırda duruyor", "degisen": changes}


@only_own_tests
class Loops(test_project.ProjectRun):
    def setUp(self):
        super().setUp()
        patch.object(goal.time, "sleep").start()
        patch("usage_limits.full_until", return_value=0).start()  # The real one reads the logs of this computer.
        patch.object(project_loop_work, "configured_checks", return_value=[
            {"name": "ürün testi", "argv": [sys.executable, "-X", "utf8", "-c", CHECK]}]).start()
        patch.object(project_loops, "profile", return_value={
            "konu": "güvenlik", "sorular": list(FIXED_QUESTIONS), "urune_ozel": "Neresi?"}).start()
        self.answers, self.audits, self.jobs = {}, [], []
        self.work = lambda native, turn: self.fix("temiz\n")
        self.wake.side_effect = self.audit

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=K", "-c", "user.email=k@localhost", "-c", "core.quotepath=false",
                               *args], check=True, capture_output=True, text=True, encoding="utf-8").stdout.strip()

    def product(self):
        """A finished product, committed by its owner."""
        state = self.install_plan()
        self.write(SOURCE, "ilk\n")
        self.assertEqual(self.run_queue(state)["status"], "ready")
        self.git("init", "--quiet")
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

    def fix(self, text):
        self.write(SOURCE, text)

    def audit(self, agent, executable, text, timeout, system, *, project, schema):
        """The auditor's stand-in: each question answers its rounds one after the other, then finds nothing."""
        sent = json.loads(text)
        self.assertEqual(project, self.repo)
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
        names = [key for key in native["spec"]["acceptance_criteria"] if key.startswith("guvenlik-")]
        self.jobs.append(names)
        self.native = native
        if isinstance(row := self.work(names, len(native["history"]) + 1), dict):
            return row
        if broken := project_loop_work.failing(root, repo):
            return {"status": "unverified", "version": self.version(repo), "failures": broken, "results": {},
                    "failed_checks": [{"check_id": "a", "output_sha256": "b", "message": broken[0]}]}
        return self.receipt(native)

    def loop(self, name="guvenlik", *more):
        args = project.parser().parse_args(["loop", name, "--minutes", "5", *more])
        self.output = StringIO()
        with patch.object(goal, "run_attempt", side_effect=self.attempt), redirect_stdout(self.output):
            return project.execute(self.root, self.repo, args, time.monotonic())

    def past(self):
        return load(self.root, self.repo)["donguler"][-1]

    def states(self):
        return {name: row["durum"] for name, row in self.past()["bulgular"].items()}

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
        self.assertEqual(dirty(self.repo), {})
        self.assertIn("Hazirlama-dongusu:", self.git("log", "-1", "--format=%B"))
        state = load(self.root, self.repo)
        self.assertEqual((state["dongu"], state["jobs"], state["last"]["status"]), (None, {}, "ready"))
        self.audits.clear()
        self.assertEqual(self.loop(), 0)  # Another loop may follow.

    def test_the_worker_is_a_job_without_web_that_keeps_off_the_projects_records(self):
        self.product()
        self.ignored("veri/kasa.db", "kayıt")
        self.ignored(".env", "GIZLI=1")
        self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Anahtar açıkta")]}]}
        self.loop()
        self.assertEqual(self.native["role"], goal_roles.JOB)
        self.assertTrue(self.native["review"])
        self.assertNotIn("web", self.native["desk"]["araclar"])
        self.assertIn("kayit", self.native["desk"])  # It also closes the web of Codex.
        files = self.native["desk"]["dosyalar"]
        self.assertLessEqual({QUEUE, DECISION, QUESTIONS}, set(files["baskasinin"]))
        self.assertNotIn(SOURCE, files["baskasinin"])
        with patch.dict(os.environ, goal_roles.environment(self.native)):
            for name, refused in ((SOURCE, False), ("yeni.py", False), (DECISION, True), (QUEUE, True), (".git/config", True),
                                  (".git/hooks/yeni", True), (".env", True), (".env.example", False), (".env.sample", False), (".env.template", False), ("ayarlar.yerel.json", True), ("alt/.env.local", True), ("veri/kasa.db", True), (IGNORE, False)):
                payload = {"tool_name": "Write", "cwd": str(self.repo), "tool_input": {"file_path": str(self.repo / name)}}
                self.assertEqual(bool(write_guard.decide("PreToolUse", payload, self.repo)), refused, name)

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
        self.assertEqual(dirty(self.repo), {})
        self.loop()  # The question holds up no other loop, which hears that it was asked.
        self.assertIn({"kusur": "Giriş yok", "durum": "soruldu"}, self.sent["bilinen"])

    def test_two_attempts_then_only_the_finding_that_breaks_the_product_is_taken_back(self):
        self.product()
        self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Kötü"), finding("İyi")]}]}

        def work(names, turn):
            if "guvenlik-1-1" in names:
                self.fix("BOZUK\n")
            else:
                self.write("src/iyi.py", "iyi\n")
        self.work = work
        self.assertEqual(self.loop(), 1, self.output.getvalue())
        both, bad, good = ["guvenlik-1-1", "guvenlik-1-2"], ["guvenlik-1-1"], ["guvenlik-1-2"]
        self.assertEqual(self.jobs, [*[both] * 3, *[bad] * 3, good])  # The correction and two attempts to mend it.
        self.assertEqual(self.states(), {"guvenlik-1-1": "duzeltilemedi", "guvenlik-1-2": "giderildi"})
        self.assertEqual((self.repo / SOURCE).read_text(encoding="utf-8"), "ilk\n")
        self.assertTrue((self.repo / "src/iyi.py").is_file())
        self.assertIn("Ürünü bozmadan düzeltemediğim", self.output.getvalue())
        self.assertIn("ürün testi: exit 1", self.output.getvalue())
        self.assertEqual(dirty(self.repo), {})

    def test_a_product_mended_in_the_second_attempt_is_kept(self):
        self.product()
        self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Kötü")]}]}
        self.work = lambda names, turn: self.fix("BOZUK\n" if turn < 3 else "düzgün\n")
        self.assertEqual(self.loop(), 0, self.output.getvalue())
        self.assertEqual((len(self.jobs), self.states()), (3, {"guvenlik-1-1": "giderildi"}))

    def test_a_correction_that_touches_the_projects_records_is_taken_back(self):
        self.product()
        before = (self.repo / DECISION).read_bytes()
        self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Kötü")]}]}
        self.work = lambda names, turn: self.write(DECISION, "Başka karar\n")
        self.loop()
        self.assertEqual(self.past()["sonuc"], "kalan")
        self.assertIn(DECISION, self.past()["bulgular"]["guvenlik-1-1"]["neden"])
        self.assertEqual((self.repo / DECISION).read_text(encoding="utf-8").split(), before.decode("utf-8").split())

    def test_the_same_finding_a_third_time_stops_the_loop(self):
        self.product()
        self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("İnatçı")]}, {"onceki": "suruyor"}, {"bulgular": [finding(" inatçı ")]}]}
        self.work = lambda names, turn: self.fix(f"deneme {len(self.jobs)}\n")
        self.assertEqual(self.loop(), 1)
        self.assertEqual((self.past()["sonuc"], len(self.jobs)), ("takildi", 2))
        self.assertEqual(self.states(), {"guvenlik-1-1": "acik"})
        self.assertIn("Açık kalan", self.output.getvalue())

    def test_it_starts_only_on_a_finished_committed_product_that_passes_its_checks(self):
        self.install_plan()
        with self.assertRaisesRegex(ValueError, "yalnız bitmiş üründe"):
            self.loop()
        self.product()
        self.write("kullanıcının.txt", "benim\n")
        with self.assertRaisesRegex(ValueError, "Commit edilmemiş: kullanıcının.txt"):
            self.loop()
        self.fix("BOZUK\n")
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

    def cut_off(self, ready=False):
        if not ready:
            self.product()
        self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Kötü")]}]}

        def work(names, turn):
            self.fix("yarım\n")
            raise goal.TurnInterrupted("kesildi")
        self.work = work
        self.assertEqual(self.loop(), 1)
        self.work = lambda names, turn: self.fix("tamam\n")

    def test_a_cut_off_correction_goes_on_with_the_workers_half_done_files(self):
        self.cut_off()
        self.assertEqual(self.loop("guvenlik", "--confirm-idle"), 0, self.output.getvalue())
        self.assertEqual(self.states(), {"guvenlik-1-1": "giderildi"})
        self.assertEqual(self.past()["yabanci"], [])

    def test_the_owners_own_change_is_never_taken_for_the_workers(self):
        self.cut_off()
        self.write("not.txt", "kullanıcının\n")
        with self.assertRaisesRegex(ValueError, "döngü dışında değişen dosya var.*not.txt"):
            self.loop("guvenlik", "--confirm-idle")
        self.git("add", "not.txt")
        self.git("commit", "--quiet", "-m", "Kullanıcının notu", "--", "not.txt")
        self.work = lambda names, turn: self.fix("BOZUK\n")
        self.assertEqual(self.loop("guvenlik", "--confirm-idle"), 1, self.output.getvalue())
        self.assertEqual(self.states(), {"guvenlik-1-1": "duzeltilemedi"})
        self.assertEqual((self.repo / "not.txt").read_text(encoding="utf-8"), "kullanıcının\n")  # Its commit stays.
        self.assertEqual(len(self.past()["yabanci"]), 1)
        self.assertEqual((self.repo / SOURCE).read_text(encoding="utf-8"), "ilk\n")

    def test_a_loop_cut_off_by_a_crash_asks_before_it_takes_the_files_as_the_workers(self):
        self.cut_off()
        state = load(self.root, self.repo)
        state["dongu"]["birakilan"] = None
        store(self.root, self.repo, state)
        with self.assertRaisesRegex(ValueError, "işçinin sayılacak"):
            self.loop()
        self.assertEqual(self.loop("guvenlik", "--confirm-idle"), 0, self.output.getvalue())

    def test_a_file_git_does_not_keep_is_never_called_taken_back(self):
        self.product()
        data, note, cache = self.ignored("veri/kasa.db", "kayıt"), self.ignored("notlar.txt", "not"), self.ignored("__pycache__/a.pyc", "x")
        self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Kötü")]}]}

        def work(names, turn):
            self.fix("yeni\n")
            data.write_text("bozuldu", encoding="utf-8")
            note.write_text("x", encoding="utf-8")
            cache.write_text("y", encoding="utf-8")  # A tool writes this one again by itself.
        self.work = work
        self.assertEqual(self.loop(), 1)
        self.assertEqual(self.states(), {"guvenlik-1-1": "duzeltilemedi"})
        self.assertEqual(self.past()["geri_gelmeyen"], {"notlar.txt": "değişti", "veri/kasa.db": "değişti"})
        said = self.output.getvalue()
        for text in ("Geri getiremediğim", "- veri/kasa.db (değişti)", "Yalnız git'teki dosyalar geri alındı: guvenlik-1-1"):
            self.assertIn(text, said)
        self.assertNotIn("\nGeri alındı:", said)
        self.assertEqual((self.repo / SOURCE).read_text(encoding="utf-8"), "ilk\n")

    def test_a_cache_alone_costs_no_correction(self):
        self.product()
        cache = self.ignored("__pycache__/a.pyc", "x")
        self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Kötü")]}]}
        self.work = lambda names, turn: (self.fix("yeni\n"), cache.write_text("y", encoding="utf-8"))
        self.assertEqual(self.loop(), 0, self.output.getvalue())

    def test_changed_git_settings_or_a_new_secret_stop_the_loop_before_a_commit(self):
        for name in (".git/config", ".git/hooks/pre-commit", ".env"):
            with self.subTest(name):
                self.setUp()
                self.product()
                before = self.git("rev-parse", "HEAD")
                self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Kötü")]}]}

                def work(names, turn, name=name):
                    self.fix("yeni\n")
                    with (self.repo / name).open("a", encoding="utf-8") as handle:
                        handle.write("[core]\n\teditor = x\n" if name.endswith("config") else "# x\n")
                self.work = work
                self.assertEqual(self.loop(), 1)
                self.assertIn(name, self.reason())
                self.assertIn("commit atmadan durdu", self.reason())
                self.assertEqual(self.git("rev-parse", "HEAD"), before)

    def test_the_owners_ignored_file_changed_while_the_loop_rests_is_not_the_workers(self):
        self.product()
        data = self.ignored("veri/kasa.db", "kayıt")
        self.cut_off(ready=True)
        data.write_text("kullanıcının yeni kaydı", encoding="utf-8")
        self.assertEqual(self.loop("guvenlik", "--confirm-idle"), 0, self.output.getvalue())
        self.assertEqual(self.past()["geri_gelmeyen"], {})

    def finds_one(self, work):
        self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Kötü")]}]}
        self.work = work

    def test_what_git_ignored_never_enters_its_history(self):
        def unignore(names, turn):
            self.fix("yeni\n")
            self.write(IGNORE, "")

        def force(names, turn):
            self.fix("yeni\n")
            self.git("add", "-f", "veri/kasa.db")
        for name in ("veri/kasa.db", "node_modules/x.js"):
            for work in (unignore, force) if name.startswith("veri") else (unignore,):
                with self.subTest(name, work=work.__name__):
                    self.setUp()
                    self.product()
                    data, rules = self.ignored(name, "kayıt"), (self.repo / IGNORE).read_text(encoding="utf-8")
                    before = self.git("rev-parse", "HEAD")
                    self.finds_one(work)
                    for _ in range(2):  # The same command again, with nothing put right, gets no further.
                        self.assertEqual(self.loop(), 1)
                        self.assertIn("yok saydığı dosyalar artık", self.reason())
                        self.assertIn(name, self.reason())
                        self.assertEqual((self.git("rev-parse", "HEAD"), data.read_text(encoding="utf-8")), (before, "kayıt"))
                    self.write(IGNORE, rules)
                    self.git("reset", "--quiet")
                    self.assertEqual(self.loop(), 0, self.output.getvalue())
                    self.assertNotIn(name, self.git("log", "--format=", "--name-only"))

    def test_the_worker_may_use_git_to_move_remove_and_untrack_files(self):
        def move(names, turn):
            self.git("mv", "src/eski.py", "src/yeni ad ğ.py")

        def remove(names, turn):
            self.git("rm", "--quiet", "src/eski.py")

        def untrack(names, turn):
            self.write(IGNORE, "/src/eski.py\n")
            self.git("rm", "--quiet", "--cached", "src/eski.py")

        def only_untrack(names, turn):
            self.git("rm", "--quiet", "--cached", "src/eski.py")
        for work, there in ((move, False), (remove, False), (untrack, True), (only_untrack, True)):
            for broken in (False, True):
                with self.subTest(work.__name__, broken=broken):
                    self.setUp()
                    self.product()
                    self.write("src/eski.py", "x = 1\n")
                    self.git("add", "-A")
                    self.git("commit", "--quiet", "-m", "İki dosya")

                    def whole(names, turn, work=work, broken=broken):
                        if turn == 1:
                            work(names, turn)
                        if broken:
                            self.fix("BOZUK\n")
                    self.finds_one(whole)
                    self.assertEqual(self.loop(), int(broken), self.output.getvalue())
                    self.assertEqual((dirty(self.repo), (self.repo / "src/eski.py").exists()), ({}, there or broken))

    def moved(self, how):
        """The user's ignored data on its way into Git under another name."""
        data = self.repo / "veri/kasa.db"
        if how == "taşındı":
            (self.repo / "veri").rename(self.repo / "kayitlar")
        elif how == "yok sayılana taşındı":
            (self.repo / "dist").mkdir()
            data.rename(self.repo / "dist/kasa.db")
        elif how == "harfi değişti":
            (self.repo / "veri").rename(self.repo / "x")
            (self.repo / "x").rename(self.repo / "Veri")
            self.write(IGNORE, "")
        elif how == "zorla eklendi":
            self.git("add", "-f", "VERI/kasa.db")
        elif how == "kopyalandı":
            self.write("yedek/kasa.db", data.read_text(encoding="utf-8"))
        elif how == "silindi":
            data.unlink()

    def test_the_users_data_enters_git_under_no_other_name(self):
        for how, said in (("taşındı", "veri/kasa.db (şimdi burada: kayitlar/kasa.db)"), ("yok sayılana taşındı", "yerinde değil: veri/kasa.db"),
                          ("harfi değişti", "Veri/kasa.db"), ("zorla eklendi", "VERI/kasa.db"),
                          ("kopyalandı", "yedek/kasa.db (veri/kasa.db ile aynı)"), ("silindi", "yerinde değil: veri/kasa.db")):
            for broken in (False, True):  # The commit that is to be taken back keeps it in the history just the same.
                with self.subTest(how, broken=broken):
                    self.setUp()
                    self.product()
                    self.git("config", "core.ignorecase", "true")
                    self.ignored("veri/kasa.db", "müşteri kaydı")
                    before = self.git("rev-parse", "HEAD")

                    def work(names, turn, how=how, broken=broken):
                        self.fix("BOZUK\n" if broken else "yeni\n")
                        if turn == 1:
                            self.moved(how)
                    self.finds_one(work)
                    if os.name != "nt" and how in ("harfi değişti", "zorla eklendi"):
                        continue
                    self.assertEqual(self.loop(), 1)
                    self.assertIn(said, self.reason())
                    self.assertIn("loop --close", self.reason())
                    self.assertEqual(self.git("rev-parse", "HEAD"), before)

    def test_what_git_had_already_is_no_copy_of_the_users_data(self):
        self.product()
        self.write("a.txt", "aynı içerik\n")
        self.git("add", "-A")
        self.git("commit", "--quiet", "-m", "a")
        self.ignored("veri/a.txt", "aynı içerik\n")
        self.finds_one(lambda names, turn: self.git("mv", "a.txt", "b.txt"))
        self.assertEqual(self.loop(), 0, self.output.getvalue())

    def test_closing_tells_the_user_to_keep_the_data_that_git_now_sees(self):
        for how in ("kopyalandı", "kural"):
            with self.subTest(how):
                self.setUp()
                self.product()
                self.ignored("veri/kasa.db", "müşteri kaydı")

                def work(names, turn, how=how):
                    self.fix("yeni\n")
                    self.write(IGNORE, "") if how == "kural" else self.moved(how)
                self.finds_one(work)
                self.assertEqual(self.loop(), 1)
                self.close("--confirm-idle")
                own, _, rest = self.output.getvalue().partition("Bunlar senin verin: atma, commit etme")[2].partition("\n\n")
                self.assertIn("- " + ("veri/kasa.db" if how == "kural" else "yedek/kasa.db"), own)
                self.assertNotIn("kasa.db", rest)
                self.assertNotIn("silindi", self.output.getvalue())

    def test_a_hook_kept_among_the_products_files_is_a_setting_of_git_too(self):
        self.product()
        self.write(".husky/pre-commit", "exit 0\n")
        self.write(".husky/_/h", "x\n")
        self.git("add", "-A")
        self.git("commit", "--quiet", "-m", "Kanca")
        self.git("config", "core.hooksPath", ".husky/_")
        before = self.git("rev-parse", "HEAD")
        self.finds_one(lambda names, turn: self.write(".husky/pre-commit", "touch kanca-calisti\n"))
        self.assertEqual(self.loop(), 1)
        self.assertIn("hooksPath: .husky/pre-commit (değişti)", self.reason())
        self.assertEqual(self.git("rev-parse", "HEAD"), before)

    def test_the_users_everyday_git_does_not_stop_the_loop_but_another_setting_does_and_is_named(self):
        self.cut_off()
        self.write(".git/info/refs", "x")
        self.write(".git/gc.log", "x")
        self.git("config", "branch.main.remote", "origin")
        self.git("config", "remote.origin.url", "https://ornek")
        self.git("config", "core.editor", "gizli-deger")
        self.assertEqual(self.loop("guvenlik", "--confirm-idle"), 1)
        self.assertIn(".git/config (core.editor)", self.reason())
        self.assertNotIn("gizli-deger", self.reason())
        self.git("config", "--unset", "core.editor")
        self.assertEqual(self.loop("guvenlik", "--confirm-idle"), 0, self.output.getvalue())

    def test_a_link_to_a_folder_is_watched(self):
        self.product()
        place = self.root / "gercek"
        place.mkdir()
        try:
            os.symlink(place, self.repo / "veri", target_is_directory=True)
        except OSError:
            self.skipTest("Bu bilgisayarda sembolik bağ açılamıyor")
        self.write(IGNORE, "/veri\n")
        self.git("add", IGNORE)
        self.git("commit", "--quiet", "-m", "Yok say")
        self.assertIn("veri", outside(self.repo))
        self.finds_one(lambda names, turn: os.unlink(self.repo / "veri"))
        self.assertEqual(self.loop(), 1)
        self.assertIn("yerinde değil: veri", self.reason())

    def test_the_user_may_take_a_secret_out_of_git_while_the_loop_rests(self):
        self.product()
        self.write(".env.production", "X=1")
        self.git("add", "-A")
        self.git("commit", "--quiet", "-m", "Gizli izleniyor")
        self.cut_off(ready=True)
        self.git("rm", "--quiet", "--cached", ".env.production")
        self.write(IGNORE, ".env.production\n")
        self.git("add", IGNORE)
        self.git("commit", "--quiet", "-m", "Gizli çıktı")
        self.assertEqual(self.loop("guvenlik", "--confirm-idle"), 0, self.output.getvalue())

    def test_a_message_does_not_make_a_commit_the_engines(self):
        self.product()

        def work(names, turn):
            self.fix("yeni\n")
            self.git("commit", "--quiet", "-am", "Hazırlama döngüsü\n\nHazirlama-dongusu: @dongu-guvenlik-1-1 0123")
        self.finds_one(work)
        self.assertEqual(self.loop(), 1)
        self.assertIn("motorun atmadığı bir commit", self.reason())

    def test_a_commit_the_engine_was_cut_off_after_is_still_known_as_its_own(self):
        self.product()
        self.finds_one(lambda names, turn: self.fix("yeni\n"))
        whole = project_loops.commit

        def cut(*args):
            whole(*args)
            raise ValueError("kesildi")
        with patch.object(project_loops, "commit", side_effect=cut):
            self.assertEqual(self.loop(), 1)
        self.assertEqual(self.loop(), 0, self.output.getvalue())
        self.assertEqual((self.states(), self.past()["yabanci"]), ({"guvenlik-1-1": "giderildi"}, []))

    def test_a_secret_or_ignored_file_in_any_commit_stops_the_loop_after_a_crash(self):
        for name in (".env.production", "veri/kasa.db"):
            with self.subTest(name):
                self.setUp()
                self.product()
                self.ignored("veri/kasa.db", "kayıt")
                self.cut_off(ready=True)
                state = load(self.root, self.repo)
                self.assertIsNone(state["dongu"]["is"]["disarida"])
                state["dongu"].update(birakilan=None)
                store(self.root, self.repo, state)
                self.write(name, "X=1")
                self.git("add", "-f", name)
                self.git("commit", "--quiet", "-m", "Kimin belli değil", "--", name)
                self.assertEqual(self.loop("guvenlik", "--confirm-idle"), 1)
                self.assertIn(name, self.reason())

    def test_damage_done_before_a_crash_is_still_the_workers(self):
        self.product()
        data = self.ignored("veri/kasa.db", "kayıt")
        self.cut_off(ready=True)
        state = load(self.root, self.repo)
        job = state["dongu"]["is"]
        state["dongu"]["birakilan"] = None  # A crash leaves what was seen before the worker began.
        job.update(disarida=job["ilk"], kayip={})
        store(self.root, self.repo, state)
        data.write_text("bozuldu", encoding="utf-8")
        self.assertEqual(self.loop("guvenlik", "--confirm-idle"), 1)
        self.assertEqual(self.past()["geri_gelmeyen"], {"veri/kasa.db": "değişti"})

    def test_a_renewed_reviewer_is_committed_alone(self):
        self.cut_off()
        with patch.object(project_loops, "refresh_reviewer", side_effect=lambda *args: self.write(project_loops.CHECKS, "{}\n")):
            self.assertEqual(self.loop("guvenlik", "--confirm-idle"), 0, self.output.getvalue())
        sha = self.git("log", "-1", "--format=%H", "--", project_loops.CHECKS)
        self.assertEqual(self.git("show", "--format=", "--name-only", sha), project_loops.CHECKS)

    def test_the_worker_may_not_drop_what_the_user_committed_while_the_loop_rested(self):
        self.cut_off()
        self.write("not.txt", "kullanıcının\n")
        self.git("add", "not.txt")
        self.git("commit", "--quiet", "-m", "Not", "--", "not.txt")
        self.work = lambda names, turn: self.git("reset", "--quiet", "--soft", "HEAD~1")
        self.assertEqual(self.loop("guvenlik", "--confirm-idle"), 1)
        self.assertIn("artık dalda değil", self.reason())

    def test_letter_case_hides_no_ignored_path_where_file_names_have_none(self):
        self.product()
        job, names = {"yoksayilan": ["node_modules/", "veri/Kasa.db"]}, ["Node_Modules/x.js", "VERI/kasa.db", "src/x.js"]
        self.git("config", "core.ignorecase", "true")
        self.assertEqual(project_loop_guard.not_followed(self.repo, job, names), names[:2])
        self.git("config", "core.ignorecase", "false")
        self.assertEqual(project_loop_guard.not_followed(self.repo, job, names), [])

    def test_history_dropped_while_the_loop_rests_stops_it(self):
        self.product()
        self.git("commit", "--quiet", "--allow-empty", "-m", "Kullanıcının")
        self.cut_off(ready=True)
        self.git("reset", "--quiet", "--soft", "HEAD~1")
        jobs = len(self.jobs)
        self.assertEqual(self.loop("guvenlik", "--confirm-idle"), 1)
        self.assertIn("artık dalda değil", self.reason())
        self.assertEqual(len(self.jobs), jobs)  # Before another session is opened.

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

    def test_a_locked_file_of_the_product_is_named_and_not_called_changed(self):
        self.cut_off()
        with patch.object(project_loops, "dirty", return_value={SOURCE: "bakilamadi"}), \
                self.assertRaisesRegex(ValueError, "başka bir program kullanıyor, okunamadı: " + SOURCE):
            self.loop("guvenlik", "--confirm-idle")
        state = load(self.root, self.repo)
        state["dongu"]["birakilan"] = {SOURCE: "bakilamadi"}  # It was locked when the loop stopped, and is free again.
        store(self.root, self.repo, state)
        self.assertEqual(self.loop("guvenlik", "--confirm-idle"), 0, self.output.getvalue())

    def test_a_loop_closes_where_git_itself_no_longer_works(self):
        self.cut_off()
        with (self.repo / ".git/config").open("a", encoding="utf-8") as handle:
            handle.write("[bozuk\n")
        self.output = StringIO()
        with redirect_stdout(self.output), patch.object(project.life, "ROOT", self.root), patch.object(project.Path, "cwd", return_value=self.repo / "src"), \
                patch.object(project.life, "project", side_effect=ValueError("git çalışmadı")):
            self.assertEqual(project.main(["loop", "--close", "--confirm-idle"]), 0)
        self.assertIn("Döngü kapatıldı ama projeye tam bakılamadı", self.output.getvalue())
        self.assertIsNone(load(self.root, self.repo)["dongu"])

    def test_content_and_not_time_tells_a_change(self):
        self.product()
        data = self.ignored("veri.txt", "aaaa")
        first = look(data)
        os.utime(data, ns=(1, 1))
        self.assertTrue(equal(first, look(data)))
        data.write_text("bbbb", encoding="utf-8")
        os.utime(data, ns=(first[1], first[1]))
        self.assertFalse(equal(first, look(data)))

    def hook(self):
        (self.repo / ".git/hooks").mkdir(exist_ok=True)
        path = self.repo / ".git/hooks/pre-commit"
        path.write_text("#!/bin/sh\ntouch kanca-calisti\n", encoding="utf-8", newline="\n")
        path.chmod(0o755)
        return path

    def test_a_planted_hook_never_runs_however_the_loop_goes_on(self):
        for cut in (True, False):
            with self.subTest(cut=cut):
                self.setUp()
                self.product()
                before = self.git("rev-parse", "HEAD")

                def work(names, turn, cut=cut):
                    self.fix("yeni\n")
                    self.hook()
                    if cut:
                        raise goal.TurnInterrupted("kesildi")
                self.finds_one(work)
                self.assertEqual(self.loop(), 1)
                self.work = lambda names, turn: self.fix("yeni\n")
                for _ in range(2):
                    with patch.object(project_loops, "refresh_reviewer") as renewed:
                        self.assertEqual(self.loop("guvenlik", "--confirm-idle"), 1)
                    renewed.assert_not_called()  # A renewed reviewer is a commit too.
                    self.assertIn(".git/hooks/pre-commit (eklendi)", self.reason())
                    self.assertEqual((self.git("rev-parse", "HEAD"), (self.repo / "kanca-calisti").exists()), (before, False))
                (self.repo / ".git/hooks/pre-commit").unlink()
                self.assertEqual(self.loop("guvenlik", "--confirm-idle"), 0, self.output.getvalue())

    def test_a_commit_or_a_rewritten_history_of_the_worker_stops_the_loop(self):
        def commits_it(names, turn):
            self.fix("yeni\n")
            self.git("add", "-f", SOURCE, "veri/kasa.db")
            self.git("commit", "--quiet", "-m", "İşçinin")

        def amends(names, turn):
            self.fix("yeni\n")
            self.git("commit", "--quiet", "--amend", "-am", "Değişti")
        for work, said in ((commits_it, "git'e girmemesi gereken dosya var: veri/kasa.db"), (amends, "artık dalda değil")):
            with self.subTest(work.__name__):
                self.setUp()
                self.product()
                self.ignored("veri/kasa.db", "kayıt")
                before = self.git("rev-parse", "HEAD")
                self.finds_one(work)
                self.assertEqual(self.loop(), 1)
                self.assertIn(said, self.reason())
                self.assertEqual(self.loop(), 1)
                self.assertIn(said, self.reason())
                self.git("reset", "--quiet", "--soft", before)
                self.git("reset", "--quiet")
                self.git("checkout", "--", SOURCE)
                self.assertEqual(self.loop(), 0, self.output.getvalue())

    def test_closing_names_the_workers_commit_and_the_files_it_lost(self):
        self.product()
        data = self.ignored("veri/kasa.db", "kayıt")

        def work(names, turn):
            self.fix("yeni\n")
            data.write_text("bozuldu", encoding="utf-8")
            self.git("commit", "--quiet", "-am", "İşçinin")
        self.finds_one(work)
        self.assertEqual(self.loop(), 1)
        made = self.git("rev-parse", "HEAD")
        self.close("--confirm-idle")
        self.assertIn("- veri/kasa.db (değişti)", self.output.getvalue())
        self.assertIn("İşçinin kendi attığı commit'ler duruyor: " + made[:12], self.output.getvalue())

    def test_closing_names_a_correction_that_was_committed_but_not_recorded(self):
        self.product()
        self.finds_one(lambda names, turn: self.fix("yeni\n"))
        whole = project_loops.commits
        with patch.object(project_loops, "commits", side_effect=[ValueError("kesildi"), *[([], [])] * 9]):
            self.assertEqual(self.loop(), 1)
        self.assertIs(project_loops.commits, whole)
        made = self.git("rev-parse", "HEAD")
        self.close("--confirm-idle")
        self.assertIn("kabulü kayda geçmemiş commit duruyor: " + made[:12], self.output.getvalue())

    def test_damage_before_a_rest_is_remembered_until_the_file_is_put_back(self):
        for restored, state in ((False, "duzeltilemedi"), (True, "giderildi")):
            with self.subTest(restored=restored):
                self.setUp()
                self.product()
                data = self.ignored("veri/kasa.db", "kayıt")

                def work(names, turn, data=data):
                    self.fix("yarım\n")
                    data.write_text("bozuldu", encoding="utf-8")
                    raise goal.TurnInterrupted("kesildi")
                self.finds_one(work)
                self.assertEqual(self.loop(), 1)
                if restored:
                    data.write_text("kayıt", encoding="utf-8")
                self.work = lambda names, turn: self.fix("tamam\n")
                self.loop("guvenlik", "--confirm-idle")
                self.assertEqual(self.states(), {"guvenlik-1-1": state}, self.output.getvalue())
                self.assertEqual(self.past()["geri_gelmeyen"], {} if restored else {"veri/kasa.db": "değişti"})

    def test_the_worker_may_not_leave_the_branch(self):
        self.product()
        before = self.git("rev-parse", "HEAD")

        def work(names, turn):
            self.fix("yeni\n")
            self.git("switch", "--quiet", "-c", "isci")
        self.finds_one(work)
        self.assertEqual(self.loop(), 1)
        self.assertIn("proje şimdi isci üzerinde", self.reason())
        self.assertEqual(self.git("rev-parse", "HEAD"), before)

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

    def test_a_locked_file_is_named_and_stops_neither_the_loop_nor_its_closing(self):
        self.cut_off()
        data = self.ignored("veri/kasa.db", "kayıt")
        whole = project_loop_outside.sha_file

        def locked(path, **options):
            if path == data:
                raise PermissionError(13, "kilitli")
            return whole(path, **options)
        with patch.object(project_loop_outside, "sha_file", side_effect=locked):
            self.assertEqual(self.close("--confirm-idle"), 0)
            self.git("commit", "--quiet", "-am", "Aldım")
            self.assertEqual(self.loop(), 0, self.output.getvalue())
        self.assertIn("İçine bakılamadı", self.output.getvalue())
        self.assertIn("veri/kasa.db", self.output.getvalue())

    def test_what_the_checks_write_by_themselves_is_told_and_costs_no_correction(self):
        self.product()
        self.ignored("rapor/son.txt", "0")
        writes = CHECK.replace("sys.exit", "import time; pathlib.Path('rapor/son.txt').write_text(str(time.time_ns())); sys.exit")
        project_loop_work.configured_checks.return_value = [{"name": "ürün testi", "argv": [sys.executable, "-X", "utf8", "-c", writes]}]
        self.finds_one(lambda names, turn: self.fix("yeni\n"))
        self.assertEqual(self.loop(), 0, self.output.getvalue())
        self.assertIn("bu dosyalardaki kayıp fark edilmez: rapor/son.txt", self.output.getvalue())

    def test_every_setting_of_git_is_watched_also_in_a_worktree(self):
        self.product()
        place = self.root / "ikinci"
        self.git("worktree", "add", "--quiet", str(place))
        own = self.repo / ".git/worktrees/ikinci"
        before = outside(place)
        for path in (own / "config.worktree", self.repo / ".git/hooks/post-commit", self.repo / ".git/info/attributes"):
            path.parent.mkdir(exist_ok=True)
            path.write_text("x", encoding="utf-8")
        self.assertEqual(damage(place, before, outside(place)), dict.fromkeys(
            (".git/worktrees/ikinci/config.worktree", ".git/hooks/post-commit", ".git/info/attributes"), "eklendi"))

    def test_a_large_file_is_known_by_its_size_and_time(self):
        self.product()
        data = self.ignored("veri.bin", "aaaa")
        with patch.object(project_loop_outside, "HASHED", 2):
            before = outside(self.repo)
            self.assertEqual(damage(self.repo, before, outside(self.repo)), {})
            data.write_text("bbbb", encoding="utf-8")
            os.utime(data, ns=(1, 1))
            self.assertEqual(damage(self.repo, before, outside(self.repo)), {"veri.bin": "değişti"})
        self.assertTrue(among("veri/a/b", ["veri/"]) and among("a", ["a"]))
        self.assertFalse(among("veri2/a", ["veri/"]) or among("a/b", ["a"]))

    def reason(self):
        return json.loads(self.output.getvalue().splitlines()[-1])["reason"]

    def test_one_auditor_who_says_it_changes_the_product_is_enough(self):
        for first, second in (("", "Şifre sorulur."), ("Şifre sorulur.", "")):
            with self.subTest(first=first):
                self.setUp()
                self.product()
                self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Giriş yok", first)]}],
                                FIXED_QUESTIONS[1]: [{"bulgular": [finding("Giriş yok", second)]}]}
                self.assertEqual(self.loop(), 2, self.output.getvalue())
                self.assertEqual((self.jobs, self.states()), ([], {"guvenlik-1-1": "soruldu"}))
                self.assertEqual(self.past()["bulgular"]["guvenlik-1-1"]["degisen"], "Şifre sorulur.")

    def rejected(self, names, turn):
        self.fix("sözde düzeltme\n")
        version = self.version(self.repo)
        return {"status": "unverified", "version": version, "failures": ["ret"], "results": {}, "review_context_sha256": "c",
                "review_feedback": {"blocking_reason": "Kusur duruyor", "findings": "", "evidence": {}, "verdict": "fail", "version": version}}

    def unmet(self, names, turn):
        self.fix("sözde düzeltme\n")
        return self.receipt(self.native, outcomes={names[0]: "insufficient"})

    def test_a_correction_the_reviewer_keeps_refusing_is_never_accepted(self):
        for work in (self.rejected, self.unmet):
            with self.subTest(work.__name__):
                self.setUp()
                self.product()
                self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Kötü")]}]}
                self.work = work
                self.assertEqual(self.loop(), 1)
                self.assertEqual((self.states(), self.past()["sonuc"]), ({"guvenlik-1-1": "duzeltilemedi"}, "kalan"))
                self.assertEqual((self.repo / SOURCE).read_text(encoding="utf-8"), "ilk\n")

    def test_a_product_still_broken_after_the_taking_back_stops_the_loop(self):
        self.product()
        self.ignored("dist/a.js", "x")
        self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Kötü")]}]}

        def work(names, turn):
            self.write("dist/bozuk", "x")  # Git ignores it, so no revert removes it.
        self.work = work
        self.assertEqual(self.loop(), 1)
        self.assertIn("hâlâ kontrollerden geçmiyor", self.reason())
        (self.repo / "dist/bozuk").unlink()  # The engine's own commits so far are no reason to stop again.
        self.assertEqual(self.loop(), 1)
        self.assertEqual(self.past()["sonuc"], "kalan")

    def test_a_file_the_owner_saves_during_the_audits_stops_the_correction(self):
        self.product()
        self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Kötü")]}]}
        whole = self.audit

        def audit(*args, **options):
            self.write("not.txt", "kullanıcının\n")
            return whole(*args, **options)
        self.wake.side_effect = audit
        self.assertEqual(self.loop(), 1)
        self.assertIn("döngü dışında değişen dosya var", self.reason())
        self.assertEqual((self.jobs, set(dirty(self.repo))), ([], {"not.txt"}))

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

    def test_the_loop_stays_on_its_branch(self):
        self.cut_off()
        self.git("commit", "--quiet", "-am", "Yarımı aldım")
        begun = self.git("branch", "--show-current")
        self.git("switch", "--quiet", "-c", "baska")
        with self.assertRaisesRegex(ValueError, f"{begun} üzerinde başladı, proje şimdi baska"):
            self.loop("guvenlik", "--confirm-idle")
        self.git("switch", "--quiet", begun)
        self.assertEqual(self.loop("guvenlik", "--confirm-idle"), 0, self.output.getvalue())

    def test_the_owner_may_put_the_half_done_file_back_or_take_it(self):
        for answer in (["checkout", "--", SOURCE], ["commit", "--quiet", "-am", "Aldım"]):
            with self.subTest(answer[0]):
                self.setUp()
                self.cut_off()
                self.git(*answer)
                self.assertEqual(self.loop("guvenlik", "--confirm-idle"), 0, self.output.getvalue())

    def test_a_file_saved_while_the_worker_works_is_named_with_the_commit_that_holds_it(self):
        self.product()
        self.answers = {FIXED_QUESTIONS[0]: [{"bulgular": [finding("Kötü")]}]}
        self.work = lambda names, turn: (self.write("not.txt", "kullanıcının\n"), self.fix("BOZUK\n"))
        self.assertEqual(self.loop(), 1)
        self.assertIn("Döngü sürerken bu klasöre yazma", self.output.getvalue())
        sha = self.past()["geri_alinan"]["not.txt"]
        self.assertIn(f"- not.txt ({sha[:12]})", self.output.getvalue())
        self.assertEqual(self.git("show", sha + ":not.txt"), "kullanıcının")

    def test_a_reverted_commit_is_not_reverted_again_and_a_conflict_leaves_the_project_as_it_was(self):
        self.product()
        base, made = head(self.repo), {}

        def tries(text):
            self.fix(text)
            made[sha := commit(self.repo, "Deneme", [SOURCE])] = ["k", ""]
            return sha

        def keep(sha):
            self.git("commit", "--quiet", "--allow-empty", "-m", "Geri")
            made[head(self.repo)] = ["k", sha]
        first = tries("deneme\n")
        self.assertEqual(commits(self.repo, base, made, "k"), ([first], []))
        self.assertEqual(take_back(self.repo, [first], keep), {SOURCE: first})
        self.assertEqual(commits(self.repo, base, made, "k"), ([], []))
        self.assertEqual(commits(self.repo, base, {}, "k")[0], [])
        second = tries("ikinci\n")
        self.assertEqual(commits(self.repo, base, made, "k")[0], [second])
        self.write("not.txt", "x\n")
        self.git("add", "not.txt")
        with self.assertRaisesRegex(ValueError, "commit edilmemiş değişiklik var: not.txt"):
            take_back(self.repo, [second], keep)
        self.assertEqual(set(dirty(self.repo)), {"not.txt"})  # What the owner staged is still there.
        self.fix("kullanıcının\n")
        self.git("commit", "--quiet", "-am", "Kullanıcı")
        with self.assertRaisesRegex(ValueError, "çakışıyor. Proje olduğu gibi bırakıldı"):
            take_back(self.repo, [second], keep)
        self.assertEqual((dirty(self.repo), (self.repo / SOURCE).read_text(encoding="utf-8")), ({}, "kullanıcının\n"))

    def test_a_commit_holds_only_the_files_it_was_given(self):
        self.product()
        for name in ("a.txt", "b.txt"):
            self.write(name, name)
        sha = commit(self.repo, "Yalnız a", ["a.txt"])
        self.assertEqual((self.git("show", "--format=", "--name-only", sha), set(dirty(self.repo))), ("a.txt", {"b.txt"}))
        self.assertEqual(commit(self.repo, "Yeni bir şey yok", ["a.txt"]), "")
        self.write("a.txt", "yeni")
        self.git("add", "b.txt")
        with self.assertRaisesRegex(ValueError, "Commit'e hazırlanmış başka dosya var: b.txt"):
            commit(self.repo, "Yalnız a", ["a.txt"])
        self.assertEqual(self.git("rev-parse", "HEAD"), sha)

    def test_only_a_log_may_grow_outside_git(self):
        self.product()
        log, data = self.ignored("uygulama.log", "a\n"), self.ignored("veri.txt", "a\n")
        before = outside(self.repo)
        for path in (log, data):
            with path.open("a", encoding="utf-8") as handle:
                handle.write("b\n")
        self.assertEqual(damage(self.repo, before, outside(self.repo)), {"veri.txt": "değişti"})
        log.write_text("başka ve daha uzun bir metin\n", encoding="utf-8")
        self.assertIn("uygulama.log", damage(self.repo, before, outside(self.repo)))
        # A cache may also lie among tracked files, or have a file of its own.
        self.assertEqual([name for name in ("src/__pycache__/a.pyc", "a.pyc", "paket/node_modules/x.js", ".coverage", "veri/a.db") if kept(name)],
                         ["veri/a.db"])

    def test_closing_in_the_middle_of_a_merge_and_revising_afterwards(self):
        self.product()
        begun = self.git("branch", "--show-current")
        self.git("switch", "--quiet", "-c", "yan")
        self.fix("yan\n")
        self.git("commit", "--quiet", "-am", "Yan")
        self.git("switch", "--quiet", begun)
        self.fix("ana\n")
        self.git("commit", "--quiet", "-am", "Ana")
        self.cut_off(ready=True)
        self.git("commit", "--quiet", "-am", "Yarım")
        with self.assertRaises(subprocess.CalledProcessError):
            self.git("merge", "--quiet", "yan")
        self.assertEqual(self.close("--confirm-idle"), 0)
        self.assertIn("- " + SOURCE, self.output.getvalue())
        self.assertTrue((self.repo / ".git/MERGE_HEAD").is_file())  # The owner's merge is still theirs to finish.
        args = project.parser().parse_args(["revise", "--feedback-text", "Koyu olsun.", "--minutes", "1"])
        with patch.object(project, "drive", return_value={"status": "ready", "reason": ""}) as drive, redirect_stdout(StringIO()), \
                patch.object(project, "ready_summary", return_value=""), patch.object(project.owner_words, "owe_round"):
            self.assertEqual(project.execute(self.root, self.repo, args, time.monotonic()), 0)
        self.assertEqual(drive.call_args.kwargs["owner_action"], "revise")
        self.assertEqual(load(self.root, self.repo)["setup"]["action"], "revise")

    def close(self, *more):
        self.output = StringIO()
        with redirect_stdout(self.output):
            return project.execute(self.root, self.repo, project.parser().parse_args(["loop", "--close", *more]), time.monotonic())

    def test_closing_leaves_a_half_done_correction_as_it_lies_and_frees_the_project(self):
        self.cut_off()
        before = self.git("rev-parse", "HEAD")
        with self.assertRaisesRegex(ValueError, "--confirm-idle"):
            self.close()
        self.assertIsNotNone(load(self.root, self.repo)["dongu"])
        with patch.object(goal, "native_path", side_effect=ValueError("araç yok")), \
                patch("assurance.synchronize", side_effect=ValueError("hafıza yok")):  # What blocks the loop may not block this.
            self.assertEqual(self.close("--confirm-idle"), 0)
        said = self.output.getvalue()
        for text in ("kullanıcı tarafından kapatıldı", "Açık kalan\n- guvenlik-1-1: Kötü", "guvenlik-1-1 için yarım kalan", "- " + SOURCE):
            self.assertIn(text, said)
        self.assertEqual((self.repo / SOURCE).read_text(encoding="utf-8"), "yarım\n")
        self.assertEqual((self.git("rev-parse", "HEAD"), set(dirty(self.repo))), (before, {SOURCE}))
        state = load(self.root, self.repo)
        self.assertEqual((state["dongu"], state["jobs"], goal.load(self.root, self.repo)["status"]), (None, {}, "abandoned"))
        self.git("commit", "--quiet", "-am", "Kullanıcı aldı")
        self.assertEqual(self.loop(), 0, self.output.getvalue())  # Another loop starts,
        self.assertEqual(self.run_queue(load(self.root, self.repo))["status"], "ready")  # and so does the engine itself.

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
        self.assertEqual(dirty(self.repo), {})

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
        row = {"id": "guvenlik-1-1", "kusur": "- Giriş: yok", "degisen": "Açılışta şifre sorulur: evet."}
        run.state["dongu"] = {"bulgular": {row["id"]: row}, "dal": branch(self.repo), "attigi": {}, "imza": ""}
        run.ask_owner([row])
        opened = check(self.repo)[2]["guvenlik-1-1"]
        self.assertEqual((opened["engelleyici"], opened["hedefler"]), (False, []))
        self.assertEqual(opened["secenekler"]["Yapılsın"], "Açılışta şifre sorulur: evet.")
        self.assertIn("Giriş: yok", opened["soru"])
        self.assertEqual(contracts(self.repo, queue_rows(self.repo)[0]), self.state["plan"])
        self.assertEqual(dirty(self.repo), {})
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
        spec = project_loop_work.definition(self.repo, self.state, "@dongu-guvenlik-1-1", [row], screen)
        self.assertLessEqual({"guvenlik-1-1", "urun_ayni", "ekran_goruldu", "ekran_son_haliyle"}, set(spec["acceptance_criteria"]))
        self.assertIn("proje/ekran-goruntuleri/01_prototip/", "\n".join(spec["constraints"]))
        told = project_loop_work.definition(self.repo, self.state, "@dongu-guvenlik-1-1", [row], screen, [{**row, "kusur": "Giriş yok"}])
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
