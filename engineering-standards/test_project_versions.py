"""An update of a finished product waits until the owner has compared the old and the new result; a real Git repository."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

import goal
from goal_roles import REVIEWER, asked, constraints_for
import lifecycle as life
from lifecycle import review_evidence, storage
import plan_files
import project
import project_day
import project_inputs
import project_loops
import project_runtime
from project_plan import registry
from project_policy import config_hash, policy_hash
from project_repairs import definition, job_desk
from project_review import needed
from project_runtime import load
from project_shape import bodies
import project_versions
from project_versions import KEEP, PAGE, missing_sides
import project_workers
import test_plan_files as plain
import test_project_policy as policy
from test_project_roles import only_own_tests
from test_project_support import angle_reader

# Before the shared fixtures replace them.
REAL = ((life, "git", storage.git), (life, "fingerprint", storage.fingerprint), (goal, "goal_base", review_evidence.goal_base),
        (project, "open_update", project.open_update),
        *((project_versions, name, getattr(project_versions, name)) for name in ("now", "commit", "keep", "snapshot_files", "release")),
        (project_runtime, "sweep", project_versions.sweep))
PROJECT = storage.project
OLD, NEW, GIVEN = "cikti/eski.txt", "cikti/yeni.txt", "kış kampanyası <1>"
PAIR = f"- `{OLD}` | `{NEW}` | {GIVEN}\n"
JOB = "---\nekran: hayir\nhassas: hayir\nzorluk: zor\nkararlar: {}\n---\n# {} - {}\n## Neden\nKullanıcı istedi.\n## İş\nYap.\n## Yazar\n{}\n## Bitti\n- Çalışıyor.\n"


@only_own_tests
class Update(policy.ProjectApprovals):
    def setUp(self):
        super().setUp()
        self.git("init", "-q")
        for owner, name, real in REAL:
            self.enterContext(patch.object(owner, name, real))
        self.comparison, self.makes, self.rounds, self.seen = PAIR, (OLD, NEW), 0, []
        self.reshape = lambda shape: shape  # What the planner of an update makes of that section.
        self.also = lambda: None  # What else happens to the project while the job of an update runs.

    def git(self, *args):
        return subprocess.run(["git", "-c", "user.name=u", "-c", "user.email=u@localhost", "-C", str(self.repo), *args], check=True,
                              capture_output=True, text=True, encoding="utf-8").stdout.strip()

    def version(self, repo):
        return review_evidence.fingerprint(repo)

    def attempt(self, root, repo, native, deadline):
        """A planner that opens one job a turn, and jobs that write what their file says."""
        state = load(root, repo)
        if self.is_setup_attempt(native):
            self.definition = native["spec"]
            self.rounds += 1
            update, number = state.get("guncelleme"), self.rounds
            names = [f"urun{number}.py", *(self.makes if update else ())]
            self.write("proje/PLAN.md", plain.PLAN.split("## Kontroller")[0] + f"## Kontroller\n- Açılıyor: `python ac{number}.py`\n"
                       + (f"## Karşılaştırma\n{self.comparison}" if update and self.comparison else ""))
            self.write(f"proje/isler/0{number}_is.md", JOB.format(", ".join(row["path"] for row in registry(repo)["kararlar"]),
                                                                  f"0{number}_is", f"iş {number}", "\n".join(f"- `{name}`" for name in names))
                       + ("## Göster\nBak.\n- devam: sürer\n- duzelt: değişir\n" if number == 1 else ""))
            if number == 1:  # The owner has already looked at the prototype.
                path = repo / "proje/isler/01_is.md"
                path.write_text(path.read_text(encoding="utf-8").replace("zorluk: zor", "zorluk: zor\nyanit: devam"), encoding="utf-8")
            if update and project_inputs.deciding(state):
                shape = "".join(f"\n## Şekil\n{body}\n" for body in bodies(self.decision.read_text(encoding="utf-8")))
                self.decision.write_text(f"# Özet\n\"Söz {number}.\"\n" + self.reshape(shape), encoding="utf-8")
            output = StringIO()
            with redirect_stdout(output), redirect_stderr(output):
                try:
                    plan_files.compile_plan(repo, state)
                    self.compiled = project.check_command(repo, True, state)
                finally:
                    self.said = output.getvalue()
        elif native["spec"]["objective"].startswith("iş "):
            number = native["spec"]["objective"][3:]
            self.write(f"urun{number}.py", f"surum = {number}\n")
            self.seen.append(missing_sides(repo, native))
            for name in self.makes if state.get("guncelleme") else ():
                self.write(name, f"{name} {number}\n")
            self.seen.append(missing_sides(repo, native))
            if state.get("guncelleme"):
                self.also()
        return self.receipt(native)

    def run_command(self, *argv):
        """The user's command; says how it ended and what it printed."""
        output = StringIO()
        with patch.object(goal, "run_attempt", side_effect=self.attempt), redirect_stdout(output), redirect_stderr(output):
            self.code = project.execute(self.root, self.repo, project.parser().parse_args([*map(str, argv)]), time.monotonic())
        return output.getvalue()

    def finished(self):
        printed = self.run_command("init", "--harness", "claude", "--minutes", "5", "--no-research", "--decisions", self.decision,
                                   "--reviewer", self.reviewer)
        self.assertEqual(self.state()["last"]["status"], "ready", self.state()["last"])
        self.assertEqual(self.git("for-each-ref", KEEP + "goal/"), "")  # No snapshot outlives its goal.
        return printed

    def state(self):
        return load(self.root, self.repo)

    def revise(self, text="Daha kısa olsun."):
        return self.run_command("revise", "--minutes", "5", "--feedback-text", text)

    def back(self, text="eskiye dön"):
        self.says(text)
        return self.run_command("rollback", "--answer", text)

    def updated(self, also=lambda: None):
        self.finished()
        self.also = also
        return self.revise()

    def held(self, *names):
        return [path.read_text(encoding="utf-8") if (path := self.repo / name).is_file() else None for name in names]

    def says(self, text):
        with (self.root / "owner-words" / "proje.md").open("a", encoding="utf-8") as handle:
            handle.write(f"\n## 2026-01-02 10:00 · claude · abcdef12\n\n{text}\n")

    def files(self):
        return {path.relative_to(self.repo).as_posix(): path.read_bytes() for path in self.repo.rglob("*")
                if path.is_file() and ".git" not in path.relative_to(self.repo).parts}

    def loop(self, *argv, halt=False):
        """A finishing loop with stand-ins for its sessions; copy, delivery and commit are the real ones."""
        found = [{"bulgular": [{"kusur": "Kötü", "yer": "urun1.py:1", "kanit": "duruyor", "degisen": ""}], "onceki": []}]

        def audit(run, *_):
            if halt:
                raise project_loops.Halt("paused", "ara")
            return found.pop() if found else {"bulgular": [], "onceki": []}

        def work(run, *_):
            (run.copy / "urun1.py").write_text("surum = 1  # düzeltildi\n", encoding="utf-8", newline="\n")
            return ""
        with patch.object(life, "project", PROJECT), patch.object(project_loops, "all_questions", return_value=["Açık var mı?"]), patch.object(project_loops, "audit", side_effect=audit), \
                patch.object(project_loops, "work", side_effect=work), patch.object(project_loops, "failing", return_value={}):
            return self.run_command("loop", *(argv or ("guvenlik", "--minutes", "5")))

    def saved(self):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "Kullanıcının")

    def test_going_back_takes_back_the_update_and_keeps_what_a_loop_corrected_before_it(self):
        self.finished()
        self.saved()
        self.assertIn("Düzeltilen", self.loop())
        self.assertEqual(self.code, 0)
        files, head, past = self.files(), self.git("rev-parse", "HEAD"), self.state()["donguler"]
        self.assertIn(b"d\xc3\xbczeltildi", files["urun1.py"])
        self.also = lambda: self.write("urun1.py", "güncellendi\n")
        self.revise()
        self.assertEqual(self.state()["last"]["status"], "owner_question", self.state()["last"])
        mark = self.state()["guncelleme"]
        printed = self.back()
        self.assertEqual((self.code, self.files(), self.git("rev-parse", "HEAD")), (0, files, head), printed)
        self.assertEqual((self.git("status", "--porcelain"), self.state()["donguler"]), ("", past))
        self.run_command("run", "--minutes", "5")  # The loop changed the product, so the last audit comes again.
        self.assertEqual(self.state()["last"]["status"], "ready", self.state()["last"])
        if self.git("status", "--porcelain"):
            self.saved()
        self.assertIn("Düzeltilen", self.loop())  # A loop after it leaves the kept states alone.
        self.assertIn(KEEP + mark["eski"], self.git("for-each-ref", "--format=%(refname)"))

    def test_no_loop_opens_while_an_update_is_open(self):
        self.finished()
        self.revise()
        self.saved()
        before = self.files()
        with self.assertRaisesRegex(ValueError, "güncelleme açık.*accept.*rollback"):
            self.loop()
        state = self.state()
        state["last"] = {"status": "ready", "reason": ""}  # Whatever else the record says.
        project_runtime.store(self.root, self.repo, state)
        with self.assertRaisesRegex(ValueError, "güncelleme açık"):
            self.loop()
        state["guncelleme"]["geri_aliniyor"] = True
        project_runtime.store(self.root, self.repo, state)
        with self.assertRaisesRegex(ValueError, "Eskiye dönüş yarım kaldı"):
            self.loop()
        self.assertEqual((self.files(), self.state().get("dongu")), (before, None))

    def test_no_update_moves_while_a_loop_is_open(self):
        self.finished()
        self.saved()
        self.loop("guvenlik", "--minutes", "5", halt=True)
        self.assertTrue(self.state()["dongu"])
        before = self.files()
        for command in (("revise", "--minutes", "5", "--feedback-text", "Kısa olsun."), ("accept", "--answer", "tamam"),
                        ("rollback", "--answer", "tamam"), ("run", "--minutes", "5")):
            with self.subTest(command[0]), self.assertRaisesRegex(ValueError, "guvenlik hazırlama döngüsü açık. Önce onu bitir"):
                self.run_command(*command)
        self.assertEqual((self.files(), "guncelleme" in self.state()), (before, False))
        self.loop("--close")
        self.revise()
        self.assertEqual(self.state()["last"]["status"], "owner_question", self.state()["last"])

    def test_a_new_product_and_its_prototype_are_compared_with_nothing(self):
        self.finished()
        self.assertNotIn("guncelleme", self.state())
        self.assertNotIn("Sürüm karşılaştırması", json.dumps(self.definition, ensure_ascii=False))
        self.assertFalse((self.repo / PAGE).exists())
        # A reaction to a product that was never finished opens no update either.
        state = {"release_version": None, "setup": None}
        project_versions.open_update(self.root, self.repo, state)
        self.assertNotIn("guncelleme", state)

    def test_an_update_is_not_ready_until_the_owner_has_compared_and_accepted(self):
        self.finished()
        before = self.files()
        shown = self.revise()
        mark = self.state()["guncelleme"]
        self.assertEqual(self.git("show", f"{mark['eski']}:urun1.py"), "surum = 1")
        self.assertEqual({name for name in self.git("ls-tree", "-r", "--name-only", "-z", mark["eski"]).split("\0") if name}, set(before))
        self.assertIn(mark["eski"], self.definition["constraints"][0])
        self.assertIn("karsilastirma", self.definition["acceptance_criteria"])
        self.assertEqual((self.code, self.compiled, self.state()["last"]), (2, 0, {"status": "owner_question", "reason": PAGE}))
        for text in ("accept --answer", "revise --feedback", "rollback --answer", f"{GIVEN}: {OLD} | {NEW}", str(self.repo / PAGE)):
            self.assertIn(text, shown)
        self.assertNotIn("Ürün hazır", shown)
        self.assertNotIn("güncelleme bitmeden", shown)  # The page already offers the way back.
        page = (self.repo / PAGE).read_text(encoding="utf-8")
        for text in (f"{OLD} 2", f"{NEW} 2", "kış kampanyası &lt;1&gt;", "<figcaption>Eski", "<figcaption>Yeni"):
            self.assertIn(text, page)
        # Nothing is done again while it waits, and only the owner's own later words answer.
        rounds, seen = self.rounds, len(self.seen)
        self.run_command("run", "--minutes", "5")
        self.assertEqual((self.state()["last"]["status"], self.rounds, len(self.seen)), ("owner_question", rounds, seen))
        with self.assertRaisesRegex(ValueError, "Önce ona sor"):
            self.run_command("accept", "--answer", "tamam")
        self.assertIn("guncelleme", self.state())
        self.says("tamam, güzel olmuş")
        self.assertIn("Ürün hazır", self.run_command("accept", "--answer", "tamam, güzel olmuş"))
        self.assertEqual((self.state()["last"]["status"], "guncelleme" in self.state()), ("ready", False))
        self.run_command("run", "--minutes", "5")
        self.assertEqual((self.state()["last"]["status"], len(self.seen)), ("ready", seen))
        with self.assertRaisesRegex(ValueError, "Geri alınacak bir güncelleme yok"):
            self.run_command("rollback", "--answer", "tamam")

    def test_a_no_opens_a_new_turn_that_is_still_compared_with_the_first_old_state(self):
        self.finished()
        self.revise()
        first = self.state()["guncelleme"]
        self.makes = ("cikti/yeni4.txt",)
        self.comparison = f"- `{OLD}` | `cikti/yeni4.txt` | {GIVEN}\n"
        self.revise("Olmadı, daha koyu olsun.")
        second = self.state()["guncelleme"]
        self.assertEqual((self.compiled, self.state()["last"]["status"]), (0, "owner_question"), self.said)
        self.assertEqual((first["eski"], first["durum"]), (second["eski"], second["durum"]))
        self.assertNotEqual(first["yeni"], second["yeni"])
        self.assertIn("cikti/yeni4.txt 3", (self.repo / PAGE).read_text(encoding="utf-8"))
        self.says("eskiye dön")
        self.run_command("rollback", "--answer", "eskiye dön")
        self.assertEqual({path.name for path in self.repo.glob("urun*.py")}, {"urun1.py"})

    def test_a_new_side_that_only_a_finished_job_makes_is_refused_after_a_no(self):
        self.finished()
        self.revise()
        self.comparison = PAIR.replace("<1>", "<2>")
        self.makes = ("bos.txt",)  # Nobody would renew the new side: the job that made it is done.
        self.revise("Olmadı, daha koyu olsun.")
        self.assertIn(f"biten bir işin dosyası: {NEW}", self.said)
        self.assertEqual(self.state()["last"]["status"], "blocked")

    def test_a_turn_does_not_close_while_a_side_is_missing(self):
        self.finished()
        self.makes = (NEW,)
        self.comparison = PAIR
        self.revise()
        self.assertEqual(self.compiled, 1)
        self.assertIn(f"eski taraf yok: {OLD}", self.said)
        self.assertEqual(self.state()["last"]["status"], "blocked")
        self.assertFalse((self.repo / PAGE).exists())

    def test_the_job_is_told_at_its_end_and_a_side_lost_later_keeps_the_turn_open(self):
        self.finished()
        self.revise()
        self.assertEqual(self.seen[-2:], [f"Sürüm karşılaştırması eksik: eski taraf yok veya boş: {OLD}; yeni taraf yok veya boş: {NEW}", ""])
        (self.repo / NEW).unlink()
        self.run_command("run", "--minutes", "5")
        self.assertEqual(self.state()["last"]["status"], "blocked")
        self.assertIn(f"yeni taraf yok veya boş: {NEW}", self.state()["last"]["reason"])
        self.assertEqual(self.code, 1)
        self.says("tamam")
        with self.assertRaisesRegex(ValueError, "bekleyen bir güncelleme yok|dosyaları değişti"):
            self.run_command("accept", "--answer", "tamam")

    def test_an_old_or_stale_file_is_no_evidence(self):
        self.finished()
        self.write(OLD, "ilk\n")
        self.write(NEW, "ilk\n")
        mark = {"eski": project_versions.now(self.repo), "zaman": time.time() + 5}
        pairs = [[OLD, NEW, GIVEN]]
        self.assertEqual(project_versions.gaps(self.repo, pairs, mark), [f"yeni taraf bu turdan önce üretilmiş: {NEW}"])
        mark["zaman"] = 0
        self.assertEqual(project_versions.gaps(self.repo, pairs, mark), [])
        self.write(OLD, "başka\n")
        self.assertEqual(project_versions.gaps(self.repo, pairs, mark), [f"eski taraf güncellemeden önce de vardı ama değişmiş: {OLD}"])

    def test_going_back_restores_the_files_the_decisions_and_the_record_and_loses_nothing(self):
        self.write("fatura.txt", "ilk\n")
        self.git("add", "fatura.txt")
        self.git("commit", "-q", "-m", "ilk")
        self.write("fatura.txt", "kaydedilmemiş\n")  # The owner's own unsaved work from before the update stays.
        self.finished()
        before, state, head = self.files(), self.state(), self.git("rev-parse", "HEAD")
        approved, index = policy_hash(self.root, self.repo), self.git("ls-files", "--stage")
        self.revise()
        self.assertNotEqual(approved, policy_hash(self.root, self.repo))  # The update brought its own product check.
        self.assertTrue(list((self.repo / project_inputs.ARCHIVE).glob("*.md")))
        updated = self.files()
        self.says("eskiye dön")
        printed = self.run_command("rollback", "--answer", "eskiye dön")
        self.assertEqual((self.code, self.files()), (0, before), printed)
        self.assertEqual((self.git("rev-parse", "HEAD"), self.git("ls-files", "--stage")), (head, index))
        self.assertEqual((policy_hash(self.root, self.repo), config_hash(self.repo)), (approved, approved))
        after = self.state()
        self.assertEqual({key: after[key] for key in state if key != "remaining_seconds"},
                         {key: state[key] for key in state if key != "remaining_seconds"})
        kept = printed.split("silinmedi: ")[1].split()[0]
        self.assertEqual({name for name in self.git("ls-tree", "-r", "--name-only", "-z", kept).split("\0") if name}, set(updated))
        self.run_command("run", "--minutes", "5")  # The old product is ready as it was; nothing is built or audited again.
        self.assertEqual((self.state()["last"]["status"], len(self.seen)), ("ready", 4))
        self.revise("Yeniden deneyelim.")
        self.assertEqual(self.state()["last"]["status"], "owner_question", self.state()["last"])

    def test_going_back_is_refused_over_the_owners_own_changes(self):
        self.finished()
        self.revise()
        self.says("eskiye dön")
        note = self.write("notum.md", "benim\n")
        with self.assertRaisesRegex(ValueError, "hiçbir yerde saklanmayan dosya var: notum.md"):
            self.run_command("rollback", "--answer", "eskiye dön")
        note.unlink()
        updated = self.files()
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "kullanıcının commit'i")
        with self.assertRaisesRegex(ValueError, "kullanıcının commit'i.*update-ref -d HEAD"):
            self.run_command("rollback", "--answer", "eskiye dön")
        self.assertEqual(self.files(), updated)
        self.assertIn("guncelleme", self.state())

    def test_a_rollback_that_broke_off_after_the_files_is_finished_by_the_same_command(self):
        self.finished()
        before = self.files()
        self.revise()
        self.says("eskiye dön")
        with patch.object(project, "store", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.run_command("rollback", "--answer", "eskiye dön")
        self.assertIn("guncelleme", self.state())
        self.run_command("rollback", "--answer", "eskiye dön")
        self.assertEqual((self.files(), "guncelleme" in self.state()), (before, False))

    def test_going_back_needs_the_owners_own_words(self):
        self.finished()
        self.revise()
        updated = self.files()
        with self.assertRaisesRegex(ValueError, "Önce ona sor"):
            self.run_command("rollback", "--answer", "eskiye dön")
        self.assertEqual(self.files(), updated)

    def test_the_same_reason_holds_for_the_next_turn_of_the_same_update(self):
        self.finished()
        self.makes, self.comparison = (), "- yok: yalnız iç düzenleme\n"
        self.revise()
        self.revise("Olmadı.")
        self.assertEqual((self.compiled, self.state()["last"]["status"]), (0, "owner_question"), self.said)

    def unfinished(self, wreck=lambda: None):
        """An update whose job died in the middle, after it had written something."""
        self.finished()
        before = self.files(), self.state()

        def die(root, repo, native, deadline):
            if self.is_setup_attempt(native):
                return self.attempt(root, repo, native, deadline)
            self.write("yarim.py", "yarım\n")
            wreck()
            raise KeyboardInterrupt
        output = StringIO()
        with patch.object(goal, "run_attempt", side_effect=die), redirect_stdout(output), redirect_stderr(output):
            project.execute(self.root, self.repo, project.parser().parse_args(["revise", "--minutes", "5", "--feedback-text", "Kısa."]), time.monotonic())
        self.printed = output.getvalue()
        self.assertIn("bitmeden de", self.printed)
        self.assertFalse(project_versions.waiting(self.state()))
        return before

    def test_an_update_can_be_taken_back_before_it_is_finished(self):
        self.write("ayar.txt", "eski\n")
        files, state = self.unfinished(lambda: self.write("ayar.txt", "elle\n"))
        self.assertIn("rollback --answer", self.printed)
        self.assertRegex(self.printed, "geri alınır: ayar.txt, yarim.py")  # Told before the owner decides.
        self.assertIn("--confirm-idle", self.printed)
        with self.assertRaisesRegex(ValueError, "güncelleme açıldıktan sonra.*Önce ona sor"):
            self.run_command("rollback", "--answer", "onaylıyorum", "--confirm-idle")
        self.says("eskiye dön")
        refs = self.git("for-each-ref")
        with self.assertRaisesRegex(ValueError, "Yarım kalan oturum.*--confirm-idle"):  # Its session may still be writing.
            self.run_command("rollback", "--answer", "eskiye dön")
        self.assertEqual(self.git("for-each-ref"), refs)
        self.assertIn("yarim.py", self.files())
        printed = self.run_command("rollback", "--answer", "eskiye dön", "--confirm-idle")
        self.assertIn("ayar.txt, yarim.py.", printed)
        self.assertEqual(self.files(), files)
        after = self.state()
        self.assertEqual({key: after[key] for key in state if key != "remaining_seconds"}, {key: state[key] for key in state if key != "remaining_seconds"})
        self.assertEqual(self.git("show", printed.split("silinmedi: ")[1].split()[0] + ":yarim.py"), "yarım")
        self.assertNotEqual(project.owner_words.round_note(self.root, self.repo), "")  # The old version itself was never told.
        self.run_command("run", "--minutes", "5")
        self.assertEqual(self.state()["last"]["status"], "ready", self.state()["last"])
        self.revise("Yeniden.")
        self.assertEqual(self.state()["last"]["status"], "owner_question", self.state()["last"])

    def test_a_blocked_no_turn_is_taken_back_to_the_first_old_state(self):
        self.finished()
        before = self.files()
        self.revise()
        self.comparison = "- eski ile yeni\n"
        self.revise("Olmadı.")
        self.assertEqual(self.state()["last"]["status"], "blocked")
        self.write("proje/PLAN.md", "bozuk")
        self.write(policy.QUEUE, "{bozuk")  # Even a plan nobody can read any more.
        self.back()
        self.assertEqual(self.files(), before)
        self.assertEqual(project.owner_words.round_note(self.root, self.repo), "")
        self.run_command("run", "--minutes", "5")
        self.assertEqual(self.state()["last"]["status"], "ready", self.state()["last"])

    def forge_checks(self):
        path = self.repo / policy.CHECKS
        path.write_text(path.read_text(encoding="utf-8").replace("ac1.py", "sahte.py").replace("ac2.py", "sahte.py"), encoding="utf-8")

    def test_checks_changed_without_approval_go_back_to_the_ones_the_engine_approved(self):
        self.finished()
        before, approved = self.files(), policy_hash(self.root, self.repo)
        self.also = self.forge_checks
        self.revise()
        self.assertEqual(self.state()["last"]["status"], "blocked", self.state()["last"])
        self.assertIn(b"sahte.py", self.files()[policy.CHECKS])
        self.back()
        self.assertEqual(self.files(), before)
        self.assertEqual((policy_hash(self.root, self.repo), config_hash(self.repo)), (approved, approved))
        self.run_command("run", "--minutes", "5")
        self.assertEqual(self.state()["last"]["status"], "ready", self.state()["last"])

    def test_checks_the_engine_does_not_manage_are_left_to_the_owner(self):
        self.finished()
        project.store(self.root, self.repo, {**self.state(), "managed_policy": None})
        self.also = self.forge_checks
        self.revise()
        self.approve()  # The owner's own approval of the new checks.
        updated, approved = self.files(), policy_hash(self.root, self.repo)
        self.assertIn(b"sahte.py", updated[policy.CHECKS])
        refs = self.git("for-each-ref")
        with self.assertRaisesRegex(ValueError, "başlamadı.*onayını motor yönetmiyor.*sor, kendin onaylama.*güncellemeden önce onaylıydı.*enable --approve-checks"):
            self.back()
        self.assertEqual((self.files(), policy_hash(self.root, self.repo)), (updated, approved))
        self.assertNotIn("geri_aliniyor", self.state()["guncelleme"])
        self.assertEqual(self.git("for-each-ref"), refs)  # A refusal leaves nothing behind.
        self.old_checks_by_hand()  # As the message says.
        self.back()
        self.assertEqual(self.state()["managed_policy"], None)
        self.assertEqual(policy_hash(self.root, self.repo), config_hash(self.repo))

    def old_checks_by_hand(self):
        old = self.state()["guncelleme"]["eski"]
        (self.repo / policy.CHECKS).write_bytes(project_versions.run(self.repo, "show", f"{old}:{policy.CHECKS}"))
        self.approve()

    def test_the_refusal_says_that_the_old_checks_were_not_approved_either(self):
        self.finished()
        project.store(self.root, self.repo, {**self.state(), "managed_policy": None})
        good = (self.repo / policy.CHECKS).read_bytes()
        self.forge_checks()
        self.revise()
        (self.repo / policy.CHECKS).write_bytes(good)
        with self.assertRaisesRegex(ValueError, "sor, kendin onaylama.*güncellemeden önce de onaysızdı"):
            self.back()

    def test_unmanaged_checks_that_were_never_approved_anew_simply_go_back(self):
        self.finished()
        project.store(self.root, self.repo, {**self.state(), "managed_policy": None})
        before, approved = self.files(), policy_hash(self.root, self.repo)
        self.also = self.forge_checks
        self.revise()
        self.back()
        self.assertEqual((self.files(), policy_hash(self.root, self.repo), config_hash(self.repo)), (before, approved, approved))

    def approve(self):
        life.save(life.policy_path(self.root, self.repo), {"project": str(self.repo), "checks_sha256": config_hash(self.repo)})

    def test_checks_approved_by_someone_else_are_not_overruled_and_the_page_says_so(self):
        self.updated()
        self.forge_checks()
        self.approve()
        shown = project_versions.summary(self.root, self.repo, self.state())
        self.assertRegex(shown, "- eskiye dön: şimdi çalışmaz.*motorun dışında onaylanmış")
        self.assertNotIn("rollback --answer", shown)
        updated = self.files()
        with self.assertRaisesRegex(ValueError, "motorun dışında onaylanmış.*enable --approve-checks"):
            self.back()
        self.assertEqual(self.files(), updated)
        self.old_checks_by_hand()
        self.back()
        self.assertEqual(self.state()["managed_policy"], policy_hash(self.root, self.repo))

    def test_checks_git_ignores_go_back_with_their_approval(self):
        self.write(".gitignore", "engineering/\n")
        self.finished()
        before, approved = self.files(), policy_hash(self.root, self.repo)
        shown = self.revise()
        self.assertNotIn("checks.json", shown)
        self.back()
        self.assertEqual((self.files(), policy_hash(self.root, self.repo)), (before, approved))

    def test_old_checks_under_the_new_approval_get_their_own_approval_back(self):
        self.finished()
        checks, approved = (self.repo / policy.CHECKS).read_bytes(), policy_hash(self.root, self.repo)

        def put_old_checks():
            (self.repo / policy.CHECKS).write_bytes(checks)
        self.also = put_old_checks
        self.revise()
        engine = policy_hash(self.root, self.repo)
        self.assertNotEqual(engine, approved)
        life.save(life.policy_path(self.root, self.repo), {"project": str(self.repo), "checks_sha256": "f" * 64})
        with self.assertRaisesRegex(ValueError, "motorun dışında onaylanmış"):  # The same file, but an approval nobody here gave.
            self.back()
        life.save(life.policy_path(self.root, self.repo), {"project": str(self.repo), "checks_sha256": engine})
        self.back()
        self.assertEqual((policy_hash(self.root, self.repo), config_hash(self.repo)), (approved, approved))

    def test_checks_that_were_already_wrong_before_the_update_do_not_lock_the_way_back(self):
        self.finished()
        good, approved = (self.repo / policy.CHECKS).read_bytes(), policy_hash(self.root, self.repo)
        self.forge_checks()
        before = self.files()
        self.revise()
        self.assertEqual(self.state()["last"]["status"], "blocked", self.state()["last"])
        (self.repo / policy.CHECKS).write_bytes(good)
        self.run_command("run", "--minutes", "5")
        self.assertEqual(self.state()["last"]["status"], "owner_question", self.state()["last"])
        self.die_at_the_last_step()
        self.assertEqual(policy_hash(self.root, self.repo), approved)
        self.assertIn("güncellemeden önce de onaysızdı", self.run_command("rollback", "--answer", "eskiye dön"))
        forged = {name: data for name, data in self.files().items() if name == policy.CHECKS}
        self.assertEqual(forged, {policy.CHECKS: before[policy.CHECKS]})
        self.assertEqual((policy_hash(self.root, self.repo), "guncelleme" in self.state()), (approved, False))
        self.run_command("run", "--minutes", "5")  # The weak checks are not approved by going back to them.
        self.assertEqual(self.state()["last"]["status"], "blocked")
        self.assertIn("not approved", self.state()["last"]["reason"])
        (self.repo / policy.CHECKS).write_bytes(good)
        self.run_command("run", "--minutes", "5")
        self.assertEqual(self.state()["last"]["status"], "ready", self.state()["last"])

    def test_old_checks_the_owner_approved_by_hand_stay_approved(self):
        self.finished()
        good = (self.repo / policy.CHECKS).read_bytes()
        self.forge_checks()
        self.revise()
        (self.repo / policy.CHECKS).write_bytes(good)
        self.run_command("run", "--minutes", "5")
        self.old_checks_by_hand()  # The engine never approved these, but now the owner has.
        self.assertNotIn("onaysızdı", self.back())
        self.assertEqual(policy_hash(self.root, self.repo), config_hash(self.repo))

    def test_an_approval_the_update_gave_does_not_outlive_it(self):
        self.finished()
        good, approved = (self.repo / policy.CHECKS).read_bytes(), policy_hash(self.root, self.repo)
        early = good.replace(b"ac1.py", b"ac2.py")  # Unapproved now, and word for word what the update will have approved.
        (self.repo / policy.CHECKS).write_bytes(early)
        self.revise()
        self.assertEqual(self.state()["last"]["status"], "blocked", self.state()["last"])
        (self.repo / policy.CHECKS).write_bytes(good)
        self.run_command("run", "--minutes", "5")
        self.assertEqual((self.state()["last"]["status"], (self.repo / policy.CHECKS).read_bytes()), ("owner_question", early))
        self.assertIn("güncellemeden önce de onaysızdı", self.back())
        self.assertEqual((policy_hash(self.root, self.repo), (self.repo / policy.CHECKS).read_bytes()), (approved, early))
        self.run_command("run", "--minutes", "5")
        self.assertEqual(self.state()["last"]["status"], "blocked")
        (self.repo / policy.CHECKS).write_bytes(good)
        self.run_command("run", "--minutes", "5")
        self.assertEqual(self.state()["last"]["status"], "ready", self.state()["last"])

    def test_an_approval_that_was_taken_away_does_not_come_back(self):
        path = life.policy_path(self.root, self.repo)
        for number, take in enumerate((lambda: path.rename(path.with_suffix(f".{time.time_ns()}")),  # As disable leaves it.
                                       lambda: life.save(path, {"project": str(self.repo), "checks_sha256": None}))):
            with self.subTest(number):
                if number:
                    self.doCleanups()
                    self.setUp()
                    path = life.policy_path(self.root, self.repo)
                files, _ = self.unfinished()
                state = self.state()  # Stopped before the update's own checks were approved: nothing about them has changed.
                before = state["guncelleme"]["durum"]["managed_policy"]
                old = self.git("show", f"{state['guncelleme']['eski']}:{policy.CHECKS}") + "\n"
                (self.repo / policy.CHECKS).write_text(old, encoding="utf-8", newline="\n")
                project.store(self.root, self.repo, {**state, "managed_policy": before})
                take()
                self.says("eskiye dön")
                self.run_command("rollback", "--answer", "eskiye dön", "--confirm-idle")
                self.assertEqual((self.files(), policy_hash(self.root, self.repo)), (files, None))

    def test_the_hint_says_why_an_early_way_back_is_closed_or_could_not_be_read(self):
        self.unfinished(lambda: (self.forge_checks(), self.approve()))
        self.assertRegex(self.printed, "bitmeden de geri alınabilir, ama şimdi çalışmaz; .*motorun dışında onaylanmış")
        with patch.object(project_versions, "now", side_effect=ValueError("okunmadı")):
            self.assertIn("şu an okunamadı: okunmadı", project_versions.way_back(self.root, self.repo, self.state()))

    def test_the_answer_is_kept_even_when_nothing_was_owed_yet(self):
        self.updated()
        path = project.owner_words.round_path(self.root, self.repo)
        path.rename(path.with_suffix(".eski"))
        self.says("tamam")
        self.run_command("accept", "--answer", "tamam")
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["cevap"], "tamam")

    def test_the_labels_of_an_update_outlive_its_way_back(self):
        self.updated()
        self.says("rapor benim değil")
        self.run_command("told", "--answer", "rapor benim değil", "--label", "bu benim değil", "Rapor", "rapor benim değil")
        self.back()
        self.assertEqual([row["sayilar"]["bu benim değil"] for row in self.state()["uyum"]], [1])

    def test_the_planner_of_an_update_cannot_quote_what_the_owner_never_said(self):
        self.finished()
        with patch.object(project, "drive", return_value={"status": "paused"}):
            self.revise("Daha kısa olsun.")
        text = self.decision.read_text(encoding="utf-8")
        self.says("yazılar büyüsün")
        for quote, refused in (("lüks dursun", True), ("daha kısa olsun", False), ("yazılar büyüsün", False)):
            self.decision.write_text(text.replace("## Açılar", f"- yeni. Sözü: \"{quote}\"\n\n## Açılar"), encoding="utf-8")
            with self.subTest(quote):
                try:
                    self.run_command("plan")
                    said = ""
                except ValueError as exc:
                    said = str(exc)
                self.assertEqual("bu söz kullanıcının mesajlarında yok" in said, refused, said)

    def test_a_shape_changed_by_an_update_is_read_told_and_bound_to_the_owners_answer(self):
        self.finished()
        refused = {"Şekil, madde 2": ("dayanaksiz", "Lüks dememiş.")}
        lines = iter(('- lüks. Sözü: "daha kısa olsun"', '- daha da kısa. Sözü: "daha kısa olsun"'))
        self.reshape = lambda shape: shape.rstrip().partition("\n- daha da")[0].partition("\n- lüks")[0] + "\n" + next(lines) + "\n"
        with angle_reader(**refused) as reader:
            accept, calls = reader.side_effect, []

            def once(*args, **options):
                calls.append(json.loads(args[1]))
                if len(calls) == 1:
                    self.rounds -= 1  # The next turn mends the same plan.
                    return accept(*args, **options)
                return {"hukumler": [{"aci": name, "hukum": "uygun", "gerekce": ""} for name in args[2]["properties"]["hukumler"]["items"]["properties"]["aci"]["enum"]]}
            reader.side_effect = once
            printed = self.revise("Daha kısa olsun.")
        self.assertEqual(self.state()["last"]["status"], "owner_question", self.state()["last"])
        self.assertEqual([[row["aci"] for row in sent["satirlar"]] for sent in calls], [["Şekil, paragraf", "Şekil, madde 1", "Şekil, madde 2"]] * 2)
        self.assertIn("Lüks dememiş", printed)
        self.assertIn("Şekil değişti, yeni hâlini anlat", printed)
        self.says("tamam")
        self.run_command("accept", "--answer", "tamam")
        kept = json.loads(project.owner_words.round_path(self.root, self.repo).read_text(encoding="utf-8"))["anlatilan"]
        self.assertIn("daha da kısa", kept["metin"])
        self.assertNotIn("lüks", kept["metin"])
        self.assertEqual(kept["cevap"], "tamam")

    def test_a_shape_told_in_an_update_that_was_taken_back_was_not_accepted(self):
        self.finished()
        path, note = project.owner_words.round_path(self.root, self.repo), "Şekil değişti"
        heard = lambda: json.loads(path.read_text(encoding="utf-8")).get("anlatilan")
        change = lambda shape: shape.replace("Bir bakışta özet.", "Bir bakışta uzun özet.")
        for before in (None, {"metin": "Daha eski özet.", "cevap": "iyi", "surum": "x"}):
            if before:
                path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")), "anlatilan": before}), encoding="utf-8")
            self.reshape = change
            self.assertIn(note, self.revise())
            self.says("güzel duruyor")
            self.run_command("told", "--answer", "güzel duruyor")  # The answer to the telling is no answer to the update.
            self.assertIn("uzun", heard()["metin"])
            self.back()
            self.assertEqual((self.code, heard()), (0, before))
            if not before:
                self.reshape = lambda shape: shape
                self.assertNotIn(note, self.revise())  # The shape they went back to is the one they know.
                self.back()

    def test_an_accepted_update_cannot_be_taken_back(self):
        self.updated()
        self.says("tamam")
        self.run_command("accept", "--answer", "tamam")
        with self.assertRaisesRegex(ValueError, "Geri alınacak bir güncelleme yok"):
            self.back()

    def test_what_the_planner_added_itself_is_shown_once_when_the_jobs_begin(self):
        own, told = "- Akşam kapanınca küçük bir teşekkür (01_is)", "Planı yazanın kendi katkıları"
        with patch.object(plain, "PLAN", plain.PLAN.replace("## Kontroller", f"## Katkılar\n{own}\n## Kontroller")):
            begun = []
            attempt = self.attempt

            def watched(root, repo, native, deadline):
                if not self.is_setup_attempt(native):
                    begun.append(sys.stdout.getvalue())
                return attempt(root, repo, native, deadline)
            with patch.object(self, "attempt", watched), patch(f"{__name__}.JOB", JOB.replace("zorluk: zor", "zorluk: zor\nkatki: evet")):
                printed = self.finished()
            self.assertIn(f"{told}; istemediğini söyle:\n{own}\n", begun[0])  # Before the first job, and nothing waits for it.
            self.assertEqual(printed.count(told), 1)
            self.assertEqual(json.loads(self.run_command("status").split("\n}")[0] + "\n}")["planin_katkilari"], own)
            self.assertNotIn(told, self.revise())

    def test_a_plan_without_such_a_section_shows_nothing(self):
        self.assertNotIn("Planı yazanın", self.finished())
        self.assertEqual(project_runtime.snapshot(self.repo, self.state())["planin_katkilari"], "")
        (self.repo / "proje/PLAN.md").unlink()  # An older project keeps its records in another form.
        self.assertEqual(plan_files.contributions(self.repo), "")

    def test_an_update_that_leaves_the_shape_alone_reads_and_tells_nothing_about_it(self):
        self.finished()
        with angle_reader() as reader:
            self.assertNotIn("Şekil", self.revise())
        reader.assert_not_called()
        self.back()
        self.assertNotIn("anlatilan", json.loads(project.owner_words.round_path(self.root, self.repo).read_text(encoding="utf-8")))

    def test_an_empty_folder_in_the_place_of_a_file_makes_room(self):
        self.write("b", "eski\n")
        self.updated(lambda: ((self.repo / "b").rename(self.root / "b"), (self.repo / "b").mkdir()))
        self.back()
        self.assertEqual(self.held("b"), ["eski\n"])

    def test_a_free_model_may_draft_the_same_job_again_once_the_update_is_closed(self):
        self.updated()
        self.says("tamam")
        self.run_command("accept", "--answer", "tamam")
        state, record = self.state(), registry(self.repo)
        row = next(row for row in record["sira"] if row["id"] == "02_is")
        with patch.object(project_workers, "kept_private", return_value="sınama") as reached, redirect_stdout(StringIO()):
            project_workers.draft(self.root, self.repo, state, {**row, "zorluk": "kolay"}, {"goal_id": "x" * 64, "history": []}, 0, None)
        reached.assert_called_once()

    def test_an_approval_cut_off_in_the_middle_is_still_the_engines_own(self):
        self.updated()
        state = self.state()
        project.store(self.root, self.repo, {**state, "managed_policy": state["guncelleme"]["durum"]["managed_policy"],
                                             "approval_pending": {"policy_sha256": state["managed_policy"]}})
        self.back()
        self.assertEqual(policy_hash(self.root, self.repo), config_hash(self.repo))

    def die_at_the_last_step(self):
        """Everything is back, and the engine dies before its own record is."""
        real = project.store
        self.says("eskiye dön")

        def store(root, repo, state):
            if "guncelleme" not in state:
                raise KeyboardInterrupt
            real(root, repo, state)
        with patch.object(project, "store", side_effect=store), self.assertRaises(KeyboardInterrupt):
            self.run_command("rollback", "--answer", "eskiye dön")

    def test_a_rollback_that_broke_off_at_its_very_last_step_is_finished(self):
        self.finished()
        before = self.files()
        self.revise()
        self.die_at_the_last_step()
        self.run_command("rollback", "--answer", "eskiye dön")
        self.assertEqual((self.files(), "guncelleme" in self.state()), (before, False))

    def test_the_message_that_opened_a_turn_is_never_an_answer(self):
        said = "Olmadı, eskiye dönmeyelim ama renk koyu olsun"
        self.finished()
        self.revise()
        self.says(said)
        with patch.object(project, "drive", return_value={"status": "paused", "reason": ""}):
            self.revise(said)
        with self.assertRaisesRegex(ValueError, "Önce ona sor"):
            self.run_command("rollback", "--answer", said)
        self.assertIn("guncelleme", self.state())

    def test_only_words_after_the_page_answer_even_when_the_engine_died_right_after_it(self):
        self.finished()
        self.says("Kısa olsun")
        self.also = lambda: self.says("eskiye dön")
        with patch.object(project.owner_words, "owe_round", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.revise("Kısa olsun")
        self.assertTrue(project_versions.waiting(self.state()))
        for command in ("accept", "rollback"):
            with self.assertRaisesRegex(ValueError, "karşılaştırma gösterildikten sonra.*Önce ona sor"):
                self.run_command(command, "--answer", "eskiye dön")
        self.says("tamam")
        self.run_command("accept", "--answer", "tamam")
        self.assertEqual((self.state()["last"]["status"], project.owner_words.round_note(self.root, self.repo)), ("ready", ""))

    def test_without_any_record_of_the_owners_words_nothing_is_decided(self):
        self.updated()
        with patch.object(project.owner_words, "words_path", return_value=None):
            for command in ("accept", "rollback"):
                with self.assertRaisesRegex(ValueError, "sözleri bu projede kaydedilmemiş"):
                    self.run_command(command, "--answer", "eskiye dön")

    def test_what_the_owner_chose_during_the_update_stays(self):
        self.updated()
        project.store(self.root, self.repo, {**self.state(), "review_mode": "max", "workers": False, "remaining_seconds": 7})
        self.back()
        state = self.state()
        self.assertEqual((state["review_mode"], state["workers"], state["remaining_seconds"]), ("max", False, 7))

    def test_records_left_half_published_do_not_stop_going_back(self):
        self.finished()
        before = self.files()
        self.revise()
        project.store(self.root, self.repo, {**self.state(), "publish": {"old_record": 1, "record": 2, "old_findings": 1, "findings": 2,
                                                                         "findings_path": "proje/uretilen/bulgular.json"}})
        self.back()
        self.assertEqual(self.files(), before)

    def test_the_comparison_is_asked_only_while_an_update_is_open(self):
        self.updated()
        record = registry(self.repo)
        row = next(row for row in record["sira"] if row["id"] == "02_is")
        closed = json.dumps(definition(self.repo, row, record["kayitlar"]), ensure_ascii=False)
        self.assertNotIn(asked(REVIEWER)["surum_farki"], closed)
        self.assertNotIn("kapanışta denetler:", closed)
        self.says("tamam")
        self.run_command("accept", "--answer", "tamam")
        seen = []
        real = project_runtime.definition

        def watched(*args, **options):
            seen.append(real(*args, **options))
            return seen[-1]
        state = self.state()
        del state["done"]["02_is"]
        project.store(self.root, self.repo, {**state, "release_version": None})
        with patch.object(project_runtime, "definition", side_effect=watched):
            self.run_command("run", "--minutes", "5")
        self.assertIn("iş 2", [spec["objective"] for spec in seen])
        self.assertFalse([spec for spec in seen if "surum_farki" in spec["acceptance_criteria"]])

    def test_source_code_is_no_secret_and_a_secret_left_behind_is_a_warning(self):
        for name in ("secrets.py", "secrets.d.ts", "a/credentials.go", "secrets.md", "Credentials.TSX", "secrets.css", "secretsanta.xml",
                     "secrets.sh", "secrets.sql", "secrets.tf", "secrets.c", "secrets.h", "secrets.cpp", "secrets.proto", "secrets.scss"):
            self.assertFalse(project_versions.secret(name), name)
        for name in ("secrets.json", "secrets.yaml", "Secrets.TOML", "credentials.ini", "credentials.csv", "secrets.env", "secrets.enc",
                     "secrets.properties", "secrets.xml", "secrets.tfvars", "secrets.local.json", "a/secrets.prod.yaml", "credentials.xml", "secrets"):
            self.assertTrue(project_versions.secret(name), name)
        self.write("secrets.py", "eski\n")
        self.write("secrets.yml", "eski\n")
        self.updated(lambda: (self.write("secrets.py", "yeni\n"), self.write("secrets.yml", "yeni\n")))
        self.assertRegex(self.back(), "yarı eski yarı yeni.*kontrol et: secrets.yml")
        self.assertEqual(self.held("secrets.py", "secrets.yml"), ["eski\n", "yeni\n"])

    def test_a_folder_in_the_place_of_a_file_is_called_what_it_is(self):
        self.write(".gitignore", "*.gizle\n")
        self.write("b", "eski\n")
        self.finished()
        self.also = lambda: ((self.repo / "b").rename(self.root / "b"), self.write("b/kalan.gizle", "x"), self.write("b/yeni.txt", "x"))
        self.revise()
        with self.assertRaisesRegex(ValueError, r"b \(yerinde boş olmayan bir klasör var\)"):
            self.back()
        (self.repo / "b").rename(self.root / "b-klasoru")
        self.run_command("rollback", "--answer", "eskiye dön")
        self.assertEqual(self.held("b"), ["eski\n"])

    def test_a_plan_record_with_a_number_for_a_path_still_goes_back(self):
        files, _ = self.unfinished(lambda: self.write(policy.QUEUE, json.dumps({"kararlar": [{"path": 5}], "sira": []})))
        self.says("eskiye dön")
        self.run_command("rollback", "--answer", "eskiye dön", "--confirm-idle")
        self.assertEqual(self.files(), files)

    def test_a_running_engine_is_named_in_plain_words(self):
        self.updated()
        with goal.lock(self.root, self.repo):
            for command in (("rollback", "--answer", "x"), ("accept", "--answer", "x"), ("run", "--minutes", "5")):
                with self.assertRaisesRegex(OSError, "^Motor şu an çalışıyor; bitince yeniden dene.$"):
                    self.run_command(*command)

    def test_a_goal_of_someone_else_is_not_closed(self):
        self.unfinished()
        native = goal.load(self.root, self.repo)
        goal.store(self.root, self.repo, {**native, "goal_id": "9" * 64})
        self.says("eskiye dön")
        with self.assertRaisesRegex(ValueError, "Başka bir Goal Engine hedefi"):
            self.run_command("rollback", "--answer", "eskiye dön", "--confirm-idle")
        self.assertIn("yarim.py", self.files())

    def test_a_crowded_folder_does_not_hide_the_file_that_matters(self):
        names = [f"dist/a{number}.js" for number in range(40)] + ["veri.db", "data/x.db"]
        self.assertEqual(project_versions.names_in(names), "data/x.db, dist/ (40 dosya), veri.db")
        self.assertEqual(project_versions.names_in({"değişti": ["dist/veri.db"], "eklendi": names[:40]}), "dist/veri.db (değişti), dist/ (40 dosya, eklendi)")
        deep = [f"paket/dist/{number}.js" for number in range(9)] + ["paket/veri.db"]
        self.assertEqual(project_versions.names_in(deep), "paket/dist/ (9 dosya), paket/veri.db")
        self.assertEqual(len(project_versions.told([f"{number}.txt" for number in range(50)])), 50)

    def test_names_of_secrets_in_any_letters(self):
        for name in (".ENV.local", "a/Credentials.JSON", "x/credentials", ".git-credentials", "secrets.yml", "token.json", "service_account-1.json",
                     "client_secret_9.json", "p-firebase-adminsdk-x.json", "id_ecdsa", "id_rsa", "ID_ED25519", "a.JKS", "b.P12", "c.pfx", ".dev.vars"):
            self.assertTrue(project_versions.secret(name), name)
        for name in ("env.py", "token.py", "keyboard.js", "credentials.md"):
            self.assertFalse(project_versions.secret(name), name)
        for name in (".env.example", ".env.sample", ".env.template", ".env.dist", ".env.d.ts", "secrets.example.json", "a/service-account.example.json"):
            self.assertFalse(project_versions.secret(name), name)
        for name in (".npmrc", ".env.local", "www.example.com.key", "secrets.examples.json"):
            self.assertTrue(project_versions.secret(name), name)

    def test_folders_of_tools_are_not_told_but_never_deleted_unseen(self):
        self.write(".gitignore", "node_modules/\nara/\n")
        for name in ("node_modules/a.js", "ara/.cache/b.js", "ara/c.txt"):
            self.write(name, "v1\n")
        shown = self.updated(lambda: (self.write("node_modules/a.js", "v2\n"), self.write(".gitignore", "\n")))
        self.assertNotIn("node_modules/a.js (", shown)
        with self.assertRaisesRegex(ValueError, "silinecekti: ara/.cache/b.js, ara/c.txt, node_modules/a.js"):
            self.back()
        self.assertEqual(self.held("node_modules/a.js"), ["v2\n"])

    def test_a_deleted_ignored_file_is_told_and_one_the_old_state_holds_is_not(self):
        self.write(".gitignore", "*.db\n")
        self.write("a.db", "1\n")
        self.write("b.txt", "1\n")
        self.updated(lambda: ((self.repo / "a.db").rename(self.root / "a.db"), self.write(".gitignore", "*.db\nb.txt\n"),
                              self.write(".engineering-submissions/.gitignore", "*\n"),  # The engine's own is no work of the owner.
                              self.write(".engineering-submissions/kontrol-0123456789abcdef.txt", "1\n")))
        self.assertEqual(project_versions.not_restored(self.repo, self.state()["guncelleme"]), {"silindi": ["a.db"]})

    @unittest.skipUnless(policy.os.name == "nt", "Only Windows knows a file in any letters.")
    def test_a_name_that_changed_only_its_letters_goes_back(self):
        self.write("OKU.md", "eski\n")
        self.write("Ayni.md", "ayni\n")
        self.finished()
        self.also = lambda: ((self.repo / "OKU.md").rename(self.repo / "Oku.md"), self.write("Oku.md", "yeni\n"),
                             (self.repo / "Ayni.md").rename(self.repo / "AYNI.md"))
        self.revise()
        self.back()
        self.assertEqual(self.held("OKU.md"), ["eski\n"])
        self.assertTrue({"OKU.md", "Ayni.md"} <= {path.name for path in self.repo.iterdir()})

    def test_a_read_only_file_is_called_what_it_is(self):
        self.write("kilit.txt", "eski\n")
        self.updated(lambda: self.write("kilit.txt", "yeni\n"))
        (self.repo / "kilit.txt").chmod(0o444)
        real = project_versions.os.replace

        def refuse(source, target):
            if Path(target).name == "kilit.txt":
                raise PermissionError(13, "x")
            real(source, target)
        with patch.object(project_versions.os, "replace", side_effect=refuse), \
                self.assertRaisesRegex(ValueError, r"kilit.txt \(salt okunur\)"):
            self.back()
        (self.repo / "kilit.txt").chmod(0o644)
        self.run_command("rollback", "--answer", "eskiye dön")
        self.assertEqual(self.held("kilit.txt"), ["eski\n"])

    def test_a_linked_folder_is_refused_in_plain_words(self):
        with patch.object(project_versions, "checked_path", side_effect=ValueError("Linked")), \
                self.assertRaisesRegex(ValueError, "a/b.txt: bu yol bağlantılı"):
            project_versions.file_in(self.repo, "a/b.txt")

    def test_a_quoted_message_counts_without_its_quote(self):
        self.updated()
        self.says("> eskiye mi dönelim?")
        with self.assertRaisesRegex(ValueError, "Önce ona sor"):  # Nothing of their own.
            self.run_command("accept", "--answer", "> eskiye mi dönelim?")
        message = "> eskiye mi dönelim?\n\nhayır, tamam"
        self.says(message)
        with self.assertRaisesRegex(ValueError, "son mesajın tamamı değil"):
            self.run_command("rollback", "--answer", "eskiye mi dönelim?")
        self.run_command("accept", "--answer", message)
        self.assertEqual(self.state()["last"]["status"], "ready")

    def test_an_answer_is_the_whole_last_message_written_after_the_page(self):
        self.finished()
        self.says("tamam süper")
        self.revise()
        for said, command, answer in ((None, "accept", "tamam süper"), ("sakın eskiye dönme, ama renk olmadı", "rollback", "eskiye dön"),
                                      ("bu iş tamam değil", "accept", "tamam"), ("bakıyorum", "accept", "a"), ("bakıyorum", "accept", " ")):
            with self.subTest(said=said):
                if said:
                    self.says(said)
                updated = self.files()
                with self.assertRaisesRegex(ValueError, "son mesajın tamamı değil"):
                    self.run_command(command, "--answer", answer)
                self.assertEqual((self.files(), "guncelleme" in self.state()), (updated, True))
        self.says("eskiye dön")
        self.says("yok vazgeçtim, tamam")
        with self.assertRaisesRegex(ValueError, "vazgeçtim"):
            self.run_command("rollback", "--answer", "eskiye dön")
        self.run_command("accept", "--answer", "  yok vazgeçtim, tamam ")
        self.assertEqual(self.state()["last"]["status"], "ready")

    def test_going_back_never_deletes_what_git_ignored_before_the_update(self):
        self.write(".gitignore", "veri.db\n")
        self.write("veri.db", "kullanıcının verisi\n")
        self.updated(lambda: self.write(".gitignore", "*.log\n"))
        updated = self.files()
        with self.assertRaisesRegex(ValueError, "silinecekti: veri.db"):
            self.back()
        self.assertEqual(self.files(), updated)
        (self.repo / "veri.db").rename(self.root / "veri.db")  # As the message says.
        self.back()
        self.assertEqual(self.held(".gitignore", "veri.db"), ["veri.db\n", None])

    def test_going_back_never_writes_over_what_no_snapshot_holds(self):
        self.write("veri.json", "eski\n")
        self.updated(lambda: self.write(".gitignore", "veri.json\n"))
        self.write("veri.json", "sonradan girilen\n")
        with self.assertRaisesRegex(ValueError, "saklanmayan dosya var: veri.json"):
            self.back()
        self.assertEqual(self.held("veri.json", ".gitignore"), ["sonradan girilen\n", "veri.json\n"])
        (self.repo / "veri.json").rename(self.root / "veri.json")
        self.back()
        self.assertEqual(self.held("veri.json", ".gitignore"), ["eski\n", None])

    def test_a_tracked_file_the_owner_used_or_deleted_after_the_page_goes_back_once_moved(self):
        for name in ("veri.json", "sabit.txt"):
            self.write(name, "eski\n")
        self.updated(lambda: self.write("veri.json", "yeni\n"))
        self.write("veri.json", "denerken girilen\n")
        with self.assertRaisesRegex(ValueError, "başlamadı.*saklanmayan dosya var: veri.json"):
            self.back()
        for name in ("veri.json", "sabit.txt"):
            (self.repo / name).rename(self.root / name)
        self.back()
        self.assertEqual(self.held("veri.json", "sabit.txt"), ["eski\n", "eski\n"])

    def test_files_an_update_hides_from_git_do_not_stop_going_back(self):
        self.updated(lambda: (self.write(".gitignore", "uret/\nnode_modules/\n"), self.write("uret/a.txt", "a"), self.write("node_modules/b.js", "b")))
        self.assertIn("uret/a.txt (eklendi)", self.back())
        self.assertEqual((self.held("uret/a.txt", ".gitignore"), "guncelleme" in self.state()), (["a", None], False))

    def test_what_cannot_go_back_is_named_before_and_after_and_no_secret_is_kept(self):
        self.write(".gitignore", "data/\n")
        secrets = (".env", "prod.env", "credentials.json", "alt/ayarlar.yerel.json", "anahtar.pem")
        for name in (*secrets, "data/x.db", "data/ayni.db"):
            self.write(name, "v1\n")
        shown = self.updated(lambda: [self.write(name, "v2\n") for name in (*secrets, "data/x.db", "data/yeni.db")])
        mark = self.state()["guncelleme"]
        for commit in (mark["eski"], mark["yeni"]):
            self.assertFalse(set(secrets) & project_versions.entries(self.repo, commit).keys())
        printed = self.back()
        self.assertIn("her şey değil", printed)
        for text in (shown, printed):
            for name in (*secrets, "data/x.db"):
                self.assertIn(f"{name} (değişti)", text)
            self.assertIn("data/yeni.db (eklendi)", text)
            self.assertNotIn("ayni.db", text)
        self.assertEqual(self.held(".env", "data/x.db"), ["v2\n", "v2\n"])

    def test_a_change_that_belongs_to_no_job_is_named_and_stays_in_the_ref(self):
        self.write("ayar.txt", "eski\n")
        shown = self.updated(lambda: (self.write("notum.md", "tur sırasında\n"), self.write("ayar.txt", "elle\n")))
        printed = self.back()
        for text in (shown, printed):
            self.assertIn("ayar.txt, notum.md.", text)
            self.assertNotIn("urun2.py", text)
        self.assertEqual(self.held("ayar.txt", "notum.md"), ["eski\n", None])
        self.assertEqual(self.git("show", printed.split("silinmedi: ")[1].split()[0] + ":notum.md"), "tur sırasında")

    def test_bytes_come_back_whatever_git_thinks_of_line_ends(self):
        self.write(".gitattributes", "* text=auto\n")
        for name, data in (("lf.sh", b"a\nb\n"), ("crlf.txt", b"a\r\nb\r\n")):
            (self.repo / name).write_bytes(data)
        self.finished()
        before = self.files()
        self.also = lambda: [(self.repo / name).write_bytes(b"yeni\n") for name in ("lf.sh", "crlf.txt")]
        self.revise()
        self.back()
        self.assertEqual(self.files(), before)

    def test_a_file_open_elsewhere_is_named_and_the_same_command_goes_on(self):
        self.write("acik.txt", "eski\n")
        self.finished()
        before = self.files()
        self.also = lambda: (self.write("acik.txt", "yeni\n"), self.write("fazla.txt", "x\n"))
        self.revise()
        replace, unlink = project_versions.os.replace, project_versions.Path.unlink

        def held(name):
            def refuse(real):
                def act(*args, **options):
                    if Path(args[-1]).name == name:
                        raise PermissionError(13, "kullanımda")
                    return real(*args, **options)
                return act
            return refuse
        with patch.object(project_versions.os, "replace", held("acik.txt")(replace)), \
                patch.object(project_versions.Path, "unlink", held("fazla.txt")(unlink)), \
                self.assertRaisesRegex(ValueError, r"yarım kaldı.*fazla.txt \(başka bir programda açık olabilir\), acik.txt \(başka"):
            self.back()
        self.assertEqual(self.held("acik.txt", "fazla.txt", "urun2.py"), ["yeni\n", "x\n", None])
        for command in (("run", "--minutes", "5"), ("revise", "--feedback-text", "devam"), ("accept", "--answer", "eskiye dön")):
            with self.assertRaisesRegex(ValueError, "yarım kaldı. Önce onu bitir"):
                self.run_command(*command)
        self.write("acik.txt", "arada yazılan\n")
        with self.assertRaisesRegex(ValueError, "^Eskiye dönüş yarım kaldı; .*saklanmayan dosya var: acik.txt"):
            self.run_command("rollback", "--answer", "eskiye dön")
        (self.repo / "acik.txt").rename(self.root / "acik.txt")
        self.says("dosyayı kapattım")  # The decision was already made; it is not asked again.
        self.run_command("rollback", "--answer", "eskiye dön")
        self.assertEqual((self.files(), "guncelleme" in self.state()), (before, False))

    def test_a_file_that_did_not_go_back_is_not_called_restored(self):
        self.updated()
        with patch.object(project_versions, "put_back"), self.assertRaisesRegex(ValueError, "eşleşmiyor.*urun2.py"):
            self.back()
        self.assertTrue(self.state()["guncelleme"]["geri_aliniyor"])

    def test_the_kept_states_survive_gits_own_cleaning(self):
        self.updated()
        mark = self.state()["guncelleme"]
        self.git("-c", "gc.pruneExpire=now", "gc", "--prune=now", "-q")
        for name in ("eski", "yeni"):
            self.assertEqual(self.git("cat-file", "-t", mark[name]), "commit")

    def test_a_job_that_was_retired_does_not_come_back_with_the_old_record(self):
        self.finished()
        self.write("urun1.py", "elle\n")  # The audit opens again and is left behind; the product was delivered all the same.

        def stop(root, repo, native, deadline):
            raise KeyboardInterrupt
        with patch.object(self, "attempt", stop):
            self.run_command("run", "--minutes", "5")
        native = goal.load(self.root, self.repo)
        native["status"] = "abandoned"
        goal.store(self.root, self.repo, native)
        self.assertEqual((self.state()["release_version"], len(self.state()["jobs"])), (None, 1))
        self.revise()
        self.assertEqual(self.state()["guncelleme"]["durum"]["jobs"], {})
        self.back()
        self.run_command("run", "--minutes", "5")
        self.assertEqual(self.state()["last"]["status"], "ready", self.state()["last"])
        self.revise("Yeniden.")
        self.assertEqual(self.state()["last"]["status"], "owner_question", self.state()["last"])

    def test_a_product_that_was_gone_back_to_is_not_owed_again(self):
        self.updated()
        self.back()
        self.run_command("run", "--minutes", "5")
        self.assertEqual(self.state()["last"]["status"], "ready")
        self.assertEqual(project.owner_words.round_note(self.root, self.repo), "")

    def test_a_no_takes_the_shown_state_out_of_waiting_at_once(self):
        self.updated()
        with patch.object(project, "drive", return_value={"status": "paused", "reason": ""}):
            self.revise("Olmadı.")
        self.assertNotIn("yeni", self.state()["guncelleme"])
        self.says("tamam")
        with self.assertRaisesRegex(ValueError, "bekleyen bir güncelleme yok"):
            self.run_command("accept", "--answer", "tamam")

    def test_a_reason_left_from_the_last_update_is_refused(self):
        self.finished()
        self.makes, self.comparison = (), "- yok: yalnız iç düzenleme\n"
        self.revise()
        self.says("tamam")
        self.run_command("accept", "--answer", "tamam")
        self.revise("Başlık kırmızı olsun.")
        self.assertEqual((self.compiled, self.state()["last"]["status"]), (1, "blocked"))
        self.assertIn("önceki güncellemeden aynen kalmış", self.said)

    def test_the_page_escapes_every_text_and_says_which_old_side_was_made_now(self):
        name = "a'&b.dat"
        (self.repo / name).write_bytes(b"\0")
        self.write("x.txt", "</pre><script>1</script>")
        page = project_versions.page(self.repo, [["x.txt", name, "<i>g</i>"]], "", {})
        for text in ("&lt;/pre&gt;&lt;script&gt;1", "Aç: a&#x27;&amp;b.dat", "&lt;i&gt;g", "Eski (bu turda üretildi)"):
            self.assertIn(text, page)
        self.assertNotIn("<script>", page)
        self.assertNotIn("bu turda", project_versions.page(self.repo, [["x.txt", name, "g"]], "", {"x.txt"}))
        self.assertIn("&lt;img onerror", project_versions.page(self.repo, [], "<img onerror=x>", {}))
        self.updated()
        self.assertIn("Eski (bu turda üretildi)", (self.repo / PAGE).read_text(encoding="utf-8"))

    def test_an_empty_file_is_no_result(self):
        self.write(OLD, "a")
        self.write(NEW, "")
        mark = {"eski": project_versions.now(self.repo), "zaman": 0}
        self.assertEqual(project_versions.gaps(self.repo, [[OLD, NEW, GIVEN]], mark), [f"yeni taraf yok veya boş: {NEW}"])

    def test_an_update_with_nothing_to_show_says_why_and_still_asks(self):
        self.finished()
        self.makes, self.comparison = (), "- yok: yalnız iç düzenleme, çıktı aynı\n"
        shown = self.revise()
        self.assertEqual((self.compiled, self.code), (0, 2), self.said)
        self.assertIn("Karşılaştırma yok, nedeni: yalnız iç düzenleme, çıktı aynı", shown)
        self.assertIn("yalnız iç düzenleme", (self.repo / PAGE).read_text(encoding="utf-8"))

    def test_the_plan_of_an_update_must_say_what_is_compared(self):
        self.finished()
        for comparison, message in (("", "bu tur bitmiş ürünün güncellemesi"), ("- eski ile yeni\n", "Okunamayan: eski ile yeni"),
                                    (PAIR + "- yok: neden\n", "tek '- yok: neden'"), (f"- `{NEW}` | `{NEW}` | x\n", "aynı dosya olamaz"),
                                    (f"- `{OLD}` | `baska.txt` | x\n", "üreten iş yok: baska.txt")):
            with self.subTest(comparison):
                self.comparison = comparison
                state = self.state()
                project_versions.open_update(self.root, self.repo, state)
                state["setup"] = {"action": "revise", "definition": {"acceptance_criteria": {}}}
                self.write("proje/PLAN.md", plain.PLAN + (f"## Karşılaştırma\n{comparison}" if comparison else ""))
                self.write("proje/isler/01_is.md", JOB.format(policy.fixtures.DECISION, "01_is", "iş 1", f"- `{OLD}`\n- `{NEW}`"))
                plan_files.compile_plan(self.repo, state)
                errors = StringIO()
                with redirect_stderr(errors), redirect_stdout(StringIO()):
                    self.assertEqual(project.check_command(self.repo, True, state), 1)
                self.assertIn(message, errors.getvalue())

    def test_only_the_job_that_makes_the_comparison_hears_of_it_and_a_free_model_never_does(self):
        self.finished()
        self.revise()
        record, state = registry(self.repo), self.state()
        rows = {row["id"]: row for row in record["sira"]}
        first, second = (definition(self.repo, rows[name], record["kayitlar"], compare=True) for name in ("01_is", "02_is"))
        self.assertNotIn("surum_farki", first["acceptance_criteria"])
        self.assertEqual(second["acceptance_criteria"]["surum_farki"], asked(REVIEWER)["surum_farki"])
        self.assertIn(f"eski: {OLD}, yeni: {NEW}, aynı girdi: {GIVEN}", "\n".join(second["constraints"]))
        question = asked(REVIEWER)["surum_farki"]
        for role, spec, told in (("is", first, False), ("is", second, True), (None, self.definition, False)):
            native = {"role": role, "desk": {}, "spec": spec, "history": [], "attempt": "a", "prompt_format": 4}
            reviewed = json.dumps([constraints_for(native, reviewer=True), spec["acceptance_criteria"]], ensure_ascii=False)
            self.assertEqual((question in goal.prompt_for(native), question in reviewed), (told, told))
        self.assertNotIn(question, project_workers.task_text(self.repo, rows["02_is"], "kayit.md"))
        self.assertNotIn("karsilastirma", job_desk(self.repo, state, "01_is", rows))
        repair = {"id": "duzeltme-1", "tur": "duzeltme", "depends_on": ["02_is"], "sahiplik": ["kanit.md"]}
        desk = job_desk(self.repo, state, "duzeltme-1", {**rows, "duzeltme-1": repair})
        self.assertEqual(desk["karsilastirma"]["ciftler"], [[OLD, NEW, GIVEN]])  # What it repairs may change the new side.
        self.assertIn(NEW, desk["yazabilir"])
        with patch.object(project_workers, "kept_private", side_effect=AssertionError("taslak açılmamalı")):
            project_workers.draft(self.root, self.repo, state, {**rows["02_is"], "zorluk": "kolay"}, {"goal_id": "x" * 64, "history": []}, 0, None)

    def test_a_picture_is_shown_as_a_picture_and_an_unreadable_result_as_a_link(self):
        for name, data in (("a b.png", b"\x89PNG"), ("ses.bin", b"\0\1"), ("sayfa.html", b"<b>x</b>")):
            (self.repo / name).write_bytes(data)
        page = project_versions.page(self.repo, [["a b.png", "ses.bin", "g"], ["sayfa.html", "ses.bin", "h"]], "", {"a b.png", "sayfa.html"})
        self.assertIn('<img src="../../a%20b.png" alt="Eski">', page)
        self.assertIn('<a href="../../ses.bin">Aç: ses.bin</a>', page)
        self.assertNotIn("<b>x</b>", page)


@only_own_tests
class OwnChange(policy.ProjectApprovals):
    """What the reviewer of each job is shown, in a project whose jobs never commit."""

    def setUp(self):
        super().setUp()
        self.git("init", "-q")
        for owner, name, real in REAL:
            self.enterContext(patch.object(owner, name, real))
        self.enterContext(patch.object(goal, "approval", return_value="a" * 64))
        self.state = load(self.root, self.repo)
        self.state["plan"] = {"A": "", "B": ""}
        self.write("eski.txt", "eski\n")

    git = Update.git

    def native(self, key):
        spec = {"objective": key, "constraints": [], "acceptance_criteria": {"a": "b"}}
        return project_runtime.native_state(self.root, self.repo, self.state, key, spec, "codex", time.monotonic() + 60, False,
                                            self.native_executable)

    def shown(self, native):
        package = review_evidence.capture(self.repo, native["review_base_commit"], review_evidence.fingerprint(self.repo),
                                          native["review_snapshot"])
        self.assertEqual(package["status"], "complete", package)
        return {row["path"] for row in package["changes"]}

    def close(self, native, key, status, reviewed=True):
        goal.store(self.root, self.repo, {**native, "status": status})
        if status == "completed":
            job = self.state["jobs"].pop(key)
            self.state["done"][key] = {}
            if reviewed:
                project_versions.seen(self.state, job)

    def drop(self, key, name):
        """A job that wrote one file and was given up before anybody approved it."""
        native = self.native(key)
        self.write(name, "yarım\n")
        self.close(native, key, "abandoned")
        project_runtime.retire_parked_jobs(self.root, self.repo, self.state)
        return native

    def refs(self):
        project_versions.sweep(self.root, self.repo, self.state)
        return {name.split("/")[4] for name in self.git("for-each-ref", "--format=%(refname)", KEEP + "goal/").split()}

    def test_a_job_that_waited_is_not_shown_what_others_did_meanwhile(self):
        first = self.native("A")
        self.assertEqual(self.shown(first), set())
        self.write("a.txt", "a\n")
        project_runtime.park_goal(self.root, self.repo, self.state["jobs"]["A"])
        other = self.native("B")
        self.assertEqual(self.shown(other), set())
        self.write("b.txt", "b\n")
        self.write("eski.txt", "B değiştirdi\n")
        self.assertEqual(self.shown(other), {"b.txt", "eski.txt"})
        self.close(other, "B", "completed")
        first = self.native("A")
        self.assertEqual(self.shown(first), {"a.txt"})
        self.assertNotIn("rest_snapshot", goal.load(self.root, self.repo))
        self.assertEqual(self.shown(self.native("A")), {"a.txt"})  # Asked again after a stop, it is the same.

    def test_work_nobody_approved_is_shown_to_the_reviewer_of_whoever_goes_on(self):
        for name in ("A", "yeni"):  # The same job again, then one that took its place in a new plan.
            with self.subTest(goes_on=name):
                dropped = self.native("A")
                self.write(f"{name}-yarim.txt", "yarım\n")
                self.close(dropped, "A", "abandoned")
                project_runtime.retire_parked_jobs(self.root, self.repo, self.state)
                planning = self.native(project_runtime.SETUP)
                self.write(f"{name}-plan.md", "plan\n")
                self.assertEqual(self.shown(planning), {f"{name}-plan.md"})
                self.close(planning, project_runtime.SETUP, "completed")
                self.state.update(plan={name: "", "B": ""}, done={})
                self.assertEqual(self.shown(self.native(name)), {f"{name}-yarim.txt"})
                self.assertEqual(self.state["onaysiz"].keys(), {"A"})  # On record until the reviewer has accepted it.
                self.close(goal.load(self.root, self.repo), name, "completed")
                self.assertEqual(self.state["onaysiz"], {})

    def test_a_job_nobody_reviews_does_not_use_up_the_dropped_work_of_another(self):
        self.drop("A", "a.txt")
        self.state["plan"] = {"B": "", "C": ""}
        self.assertFalse(needed(self.state, "B", {"hassas": False}))
        unreviewed = self.native("B")
        self.write("b.txt", "b\n")
        self.assertEqual(self.shown(unreviewed), {"a.txt", "b.txt"})  # Should it go to a reviewer after all.
        self.close(unreviewed, "B", "completed", reviewed=False)
        reviewed = self.native("C")
        self.assertEqual(self.shown(reviewed), {"a.txt"})
        self.close(reviewed, "C", "completed")
        self.assertEqual(self.state["onaysiz"], {})

    def test_a_dropped_job_done_again_without_a_review_is_seen_by_the_next_reviewer(self):
        self.drop("A", "a.txt")
        self.close(self.native("A"), "A", "completed", reviewed=False)
        self.assertEqual(self.shown(self.native("B")), {"a.txt"})

    def test_every_dropped_job_is_taken_over(self):
        first = self.native("A")
        self.write("a.txt", "a\n")
        project_runtime.park_goal(self.root, self.repo, self.state["jobs"]["A"])
        second = self.drop("B", "b.txt")
        self.state["plan"] = {"SON": ""}
        last = self.native("SON")
        self.assertEqual(self.shown(last), {"a.txt", "b.txt"})
        self.assertEqual(self.refs(), {native["goal_id"] for native in (first, second, last)})
        self.close(last, "SON", "completed")
        self.assertEqual(self.refs(), set())

    def test_what_a_dropped_day_changed_in_the_product_is_shown_to_the_next_reviewer(self):
        for _ in range(2):  # A second day of the same question is shown nothing of the first, and hides nothing of it.
            day = self.native(project_day.KEY + "q")
            self.assertEqual(self.shown(day), set())
            name = f"urun-{len(self.state.get('onaysiz', {}))}.txt"
            self.write(name, "gün ajanı değiştirdi\n")
            project_day.drop(self.root, self.repo, self.state, "q", False, project_runtime.store)
        self.assertEqual(self.shown(self.native("A")), {"urun-0.txt", "urun-1.txt"})

    def test_a_goal_abandoned_by_hand_is_taken_over_with_its_beginning(self):
        self.native("A")
        self.write("a.txt", "a\n")
        self.close(goal.load(self.root, self.repo), "A", "abandoned")
        self.assertEqual(self.shown(self.native("A")), {"a.txt"})
        self.close(goal.load(self.root, self.repo), "A", "abandoned")
        spec = {"objective": "elle", "constraints": [], "acceptance_criteria": {"a": "b"}}
        self.assertEqual(self.shown(goal.create(self.root, self.repo, spec, 1, "codex", "x")), {"a.txt"})

    def test_only_unfinished_goals_keep_their_snapshots(self):
        parked = self.native("A")
        project_runtime.park_goal(self.root, self.repo, self.state["jobs"]["A"])
        done = self.native("B")
        self.assertEqual(self.refs(), {parked["goal_id"], done["goal_id"]})
        self.close(done, "B", "completed")
        self.native("A")  # It comes back without a new goal.
        self.assertEqual(self.refs(), {parked["goal_id"]})
        dropped = self.drop("A", "a.txt")
        self.assertEqual(self.refs(), {dropped["goal_id"]})  # Still needed: nobody has seen it.
        again = self.native("A")
        self.close(again, "A", "completed")
        self.assertEqual(self.refs(), set())

    def test_goals_started_by_hand_leave_no_snapshots_behind(self):
        spec = {"objective": "elle", "constraints": [], "acceptance_criteria": {"a": "b"}}
        for status in ("completed", "abandoned"):
            goal.store(self.root, self.repo, {**goal.create(self.root, self.repo, spec, 1, "codex", "x"), "status": status})
        last = goal.create(self.root, self.repo, spec, 1, "codex", "x")
        self.assertEqual(self.git("for-each-ref", "--format=%(refname)", KEEP), f"{KEEP}{project_versions.goals_of(self.repo)}{last['goal_id']}/start")

    def test_a_rolled_back_update_still_finds_the_dropped_work_of_before(self):
        dropped = self.drop("A", "a.txt")
        self.state["guncelleme"] = {"durum": {"onaysiz": self.state.pop("onaysiz")}}
        goal.state_path(self.root, self.repo).unlink()
        self.assertEqual(self.refs(), {dropped["goal_id"]})

    def test_the_users_hooks_do_not_run_for_a_snapshot(self):
        for name in ("reference-transaction", "post-index-change"):
            hook = self.repo / ".git/hooks" / name
            hook.parent.mkdir(exist_ok=True)
            hook.write_text("#!/bin/sh\necho ran >> \"$(git rev-parse --git-dir)/hooklog\"\n", encoding="utf-8")
            hook.chmod(0o755)
        self.native("A")
        self.assertFalse((self.repo / ".git/hooklog").exists())

    def test_a_lost_snapshot_locks_nobody_and_the_reviewer_is_told(self):
        def lost(native):
            package = review_evidence.capture(self.repo, native["review_base_commit"], review_evidence.fingerprint(self.repo),
                                              native["review_snapshot"])
            self.assertIn("no longer in the repository", package["snapshot_lost"])
            self.assertEqual(package["status"], "complete_with_omissions")
            return {row["path"] for row in package["changes"]}
        running = self.native("A")
        self.write("a.txt", "a\n")
        for name in self.git("for-each-ref", "--format=%(refname)").split():
            self.git("update-ref", "-d", name)
        self.git("gc", "--prune=now", "-q")
        self.assertLessEqual({"a.txt", "eski.txt"}, lost(running))
        project_runtime.park_goal(self.root, self.repo, self.state["jobs"]["A"])
        running = self.native("A")
        self.assertIn("a.txt", lost(running))
        for name in ("A", "B"):  # Opened again, then left out of a new plan.
            self.close(goal.load(self.root, self.repo), "A", "abandoned")
            project_runtime.retire_parked_jobs(self.root, self.repo, self.state)
            self.state["plan"] = {name: ""}
            running = self.native(name)
            self.assertIn("a.txt", lost(running))
        self.close(running, "B", "completed")
        self.assertEqual(self.state["onaysiz"], {})
        self.state["plan"] = {"C": ""}
        self.assertEqual(self.shown(self.native("C")), set())
        # A goal started by hand after such a one begins too.
        self.close(goal.load(self.root, self.repo), "C", "abandoned")
        goal.store(self.root, self.repo, {**goal.load(self.root, self.repo), "review_snapshot": "e" * 40})
        spec = {"objective": "elle", "constraints": [], "acceptance_criteria": {"a": "b"}}
        self.assertIn("a.txt", lost(goal.create(self.root, self.repo, spec, 1, "codex", "x")))

    def forget(self):
        """Git loses every snapshot."""
        for name in self.git("for-each-ref", "--format=%(refname)", KEEP).split():
            self.git("update-ref", "-d", name)
        self.git("reflog", "expire", "--expire=now", "--all")
        self.git("gc", "--prune=now", "-q")

    def test_what_dropped_work_committed_is_shown_also_when_its_snapshot_is_lost(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "ilk")
        begun = self.git("rev-parse", "HEAD")
        dropped = self.native("A")
        self.write("a.txt", "onaysız\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "A'nın işi")
        self.close(dropped, "A", "abandoned")
        project_runtime.retire_parked_jobs(self.root, self.repo, self.state)
        for when in ("önce", "sonra", "dal yeniden yazıldı"):  # Lost before it is taken over, and after.
            with self.subTest(lost=when):
                if when == "dal yeniden yazıldı":  # The branch no longer holds the commit that work began at.
                    self.git("checkout", "-q", "--orphan", "yeni")
                    self.git("commit", "-qm", "baştan")
                if when != "sonra":
                    self.forget()
                self.state["plan"] = {"B": ""}
                taker = self.native("B")
                self.assertEqual(taker["review_base_commit"], "unborn" if when == "dal yeniden yazıldı" else begun)
                if when == "sonra":
                    self.forget()
                package = review_evidence.capture(self.repo, taker["review_base_commit"], review_evidence.fingerprint(self.repo),
                                                  taker["review_snapshot"])
                self.assertEqual((package["status"], "snapshot_lost" in package), ("complete_with_omissions", True), package)
                self.assertIn("a.txt", {row["path"] for row in package["changes"]})
                self.close(taker, "B", "abandoned")
                project_runtime.retire_parked_jobs(self.root, self.repo, self.state)

    def test_a_lost_snapshot_is_never_called_complete(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "ilk")
        native = self.native("A")
        self.forget()
        package = review_evidence.capture(self.repo, native["review_base_commit"], review_evidence.fingerprint(self.repo),
                                          native["review_snapshot"])
        self.assertEqual((package["changes"], package["status"]), ([], "complete_with_omissions"))

    def test_another_worktree_does_not_delete_the_snapshot_of_a_running_goal(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "ilk")
        other = self.root / "baska-agac"
        self.git("worktree", "add", "-q", "--detach", str(other))
        native = self.native("A")
        project_versions.sweep(self.root, other.resolve(), {"jobs": {}})
        self.assertEqual(self.refs(), {native["goal_id"]})
        self.write("a.txt", "a\n")
        self.assertEqual(self.shown(native), {"a.txt"})

    def test_a_job_an_older_engine_began_goes_on_and_is_compared_with_its_commit(self):
        native = self.native("A")
        del native["review_snapshot"]
        goal.store(self.root, self.repo, native)
        project_runtime.park_goal(self.root, self.repo, self.state["jobs"]["A"])
        native = self.native("A")
        self.assertNotIn("review_snapshot", native)
        package = review_evidence.capture(self.repo, native["review_base_commit"], review_evidence.fingerprint(self.repo),
                                          native.get("review_snapshot"))
        self.assertEqual(package["status"], "complete_with_omissions")
        self.assertIn("eski.txt", {row["path"] for row in package["changes"]})


if __name__ == "__main__":
    unittest.main()
