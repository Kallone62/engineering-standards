"""An update of a finished product waits until the owner has compared the old and the new result; a real Git repository."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import subprocess
import time
import unittest
from unittest.mock import patch

import goal
from goal_roles import REVIEWER, asked
import lifecycle as life
from lifecycle import review_evidence, storage
import plan_files
import project
import project_inputs
from project_plan import registry
from project_policy import config_hash, policy_hash
from project_repairs import definition, job_desk
from project_runtime import load
import project_versions
from project_versions import KEEP, PAGE, missing_sides
import project_workers
import test_plan_files as plain
import test_project_policy as policy
from test_project_roles import only_own_tests

# Before the shared fixtures replace them.
REAL = ((life, "git", storage.git), (life, "fingerprint", storage.fingerprint), (goal, "goal_base", review_evidence.goal_base),
        (project, "open_update", project.open_update))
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
                self.decision.write_text(f"# Özet\n\"Söz {number}.\"\n", encoding="utf-8")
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
        return self.receipt(native)

    def run_command(self, *argv):
        """The user's command; says how it ended and what it printed."""
        output = StringIO()
        with patch.object(goal, "run_attempt", side_effect=self.attempt), redirect_stdout(output), redirect_stderr(output):
            self.code = project.execute(self.root, self.repo, project.parser().parse_args([*map(str, argv)]), time.monotonic())
        return output.getvalue()

    def finished(self):
        self.run_command("init", "--harness", "claude", "--minutes", "5", "--no-research", "--decisions", self.decision,
                         "--reviewer", self.reviewer)
        self.assertEqual(self.state()["last"]["status"], "ready", self.state()["last"])

    def state(self):
        return load(self.root, self.repo)

    def revise(self, text="Daha kısa olsun."):
        return self.run_command("revise", "--minutes", "5", "--feedback-text", text)

    def says(self, text):
        with (self.root / "owner-words" / "proje.md").open("a", encoding="utf-8") as handle:
            handle.write(f"\n## 2026-01-02 10:00 · claude · abcdef12\n\n{text}\n")

    def files(self):
        return {path.relative_to(self.repo).as_posix(): path.read_bytes() for path in self.repo.rglob("*")
                if path.is_file() and ".git" not in path.relative_to(self.repo).parts}

    def test_a_new_product_and_its_prototype_are_compared_with_nothing(self):
        self.finished()
        self.assertNotIn("guncelleme", self.state())
        self.assertNotIn("Sürüm karşılaştırması", json.dumps(self.definition, ensure_ascii=False))
        self.assertFalse((self.repo / PAGE).exists())
        # A reaction to a product that was never finished opens no update either.
        state = {"release_version": None, "setup": None}
        project_versions.open_update(self.repo, state)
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
        page = (self.repo / PAGE).read_text(encoding="utf-8")
        for text in (f"{OLD} 2", f"{NEW} 2", "kış kampanyası &lt;1&gt;", "<figcaption>Eski", "<figcaption>Yeni"):
            self.assertIn(text, page)
        # Nothing is done again while it waits, and only the owner's own later words answer.
        rounds, seen = self.rounds, len(self.seen)
        self.run_command("run", "--minutes", "5")
        self.assertEqual((self.state()["last"]["status"], self.rounds, len(self.seen)), ("owner_question", rounds, seen))
        with self.assertRaisesRegex(ValueError, "kullanıcının yazdıkları arasında yok"):
            self.run_command("accept", "--answer", "tamam")
        self.assertIn("guncelleme", self.state())
        self.says("tamam, güzel olmuş")
        self.assertIn("Ürün hazır", self.run_command("accept", "--answer", "tamam, güzel olmuş"))
        self.assertEqual((self.state()["last"]["status"], "guncelleme" in self.state()), ("ready", False))
        self.run_command("run", "--minutes", "5")
        self.assertEqual((self.state()["last"]["status"], len(self.seen)), ("ready", seen))
        with self.assertRaisesRegex(ValueError, "bekleyen bir güncelleme yok"):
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
        with self.assertRaisesRegex(ValueError, "kaydedilmemiş değişiklik var.*notum.md"):
            self.run_command("rollback", "--answer", "eskiye dön")
        note.unlink()
        updated = self.files()
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "kullanıcının commit'i")
        with self.assertRaisesRegex(ValueError, "motorun yapmadığı bir commit"):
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
        with self.assertRaisesRegex(ValueError, "kullanıcının yazdıkları arasında yok"):
            self.run_command("rollback", "--answer", "eskiye dön")
        self.assertEqual(self.files(), updated)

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
                project_versions.open_update(self.repo, state)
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
        first, second = (definition(self.repo, rows[name], record["kayitlar"]) for name in ("01_is", "02_is"))
        self.assertNotIn("surum_farki", first["acceptance_criteria"])
        self.assertEqual(second["acceptance_criteria"]["surum_farki"], asked(REVIEWER)["surum_farki"])
        self.assertIn(f"eski: {OLD}, yeni: {NEW}, aynı girdi: {GIVEN}", "\n".join(second["constraints"]))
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
        page = project_versions.page(self.repo, [["a b.png", "ses.bin", "g"], ["sayfa.html", "ses.bin", "h"]], "")
        self.assertIn('<img src="../../a%20b.png" alt="Eski">', page)
        self.assertIn('<a href="../../ses.bin">Aç: ses.bin</a>', page)
        self.assertNotIn("<b>x</b>", page)


if __name__ == "__main__":
    unittest.main()
