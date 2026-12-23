from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from hook_runtime import dispatch
import owner_words
import project
from project_inputs import decisions_digest


class UnderstandingGate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root, self.repo = self.base / "installed", self.base / "Örnek Proje"
        self.root.mkdir()
        self.repo.mkdir()
        subprocess.run(["git", "-C", str(self.repo), "init", "-q"], check=True, capture_output=True)
        self.decision = self.repo / "kararlar" / "ürün.md"
        self.decision.parent.mkdir()
        self.decision.write_text("Özet göstersin.\n", encoding="utf-8")
        # The fixture itself lives in the temporary directory that real sessions never use.
        (self.base / "tmp").mkdir()
        for change in (patch.object(owner_words.tempfile, "gettempdir", return_value=str(self.base / "tmp")),
                       patch.object(project.goal, "check_controller_entry"),
                       patch.object(project.life.assurance, "synchronize", return_value={"status": "synced"}),
                       patch.object(project.life, "vault_path")):
            change.start()
            self.addCleanup(change.stop)

    def say(self, text):
        dispatch("claude", "UserPromptSubmit", {"cwd": str(self.repo), "session_id": "abcdef123456", "prompt": text},
                 self.root, global_lifecycle=True)

    def run_command(self, *argv):
        with redirect_stdout(StringIO()):
            return project.execute(self.root, self.repo, project.parser().parse_args([str(a) for a in argv]), 0)

    def begin(self, step):
        return self.run_command("understand", "begin", "--step", step, "--decisions", self.decision)

    def close(self, step, answer):
        return self.run_command("understand", "close", "--step", step, "--answer", answer)

    def files(self, *files):
        return self.run_command("understand", "close", "--step", "ornek", "--files", *files)

    def init(self, *extra):
        """Whether the installation was reached; the engine itself does not run here."""
        with patch.object(project, "drive", return_value={"status": "paused"}) as drive:
            self.run_command("init", "--decisions", self.decision, "--minutes", "5", *extra)
        return drive.called

    def status_note(self):
        with redirect_stderr(StringIO()) as note:
            self.run_command("status")
        return note.getvalue()

    def tell(self):
        self.begin("anlatim")
        self.say("evet aynen böyle")
        self.close("anlatim", "evet aynen böyle")

    def guess(self):
        self.begin("tahmin")
        self.say("hepsi doğru")
        self.close("tahmin", "hepsi doğru")

    def test_a_new_project_waits_for_all_three_steps(self):
        with self.assertRaisesRegex(ValueError, "Eksik: anlatim, tahmin, ornek.*begin --step anlatim"):
            self.init()
        self.tell()
        with self.assertRaisesRegex(ValueError, "Eksik: tahmin, ornek.*begin --step tahmin"):
            self.init()
        self.guess()
        with self.assertRaisesRegex(ValueError, "Eksik: ornek.*close --step ornek"):
            self.init()
        self.assertFalse((self.repo / project.QUEUE).exists())  # A refused installation leaves nothing behind.
        self.say("örneğe gerek yok")
        self.close("ornek", "örneğe gerek yok")
        self.assertTrue(self.init())

    def test_a_started_installation_is_not_asked_again(self):
        self.tell()
        self.guess()
        self.say("örnek istemem")
        self.close("ornek", "örnek istemem")
        self.init()
        self.begin("anlatim")
        self.assertTrue(self.init())
        self.assertEqual(self.status_note(), "")

    def test_a_scheduled_start_is_refused_before_the_wait(self):
        with patch.object(project.time, "sleep", side_effect=AssertionError("waited")):
            with self.assertRaisesRegex(ValueError, "Eksik: anlatim"):
                self.init("--at", "03:00")

    def test_only_the_owners_words_after_the_start_close_a_step(self):
        self.say("eskiden evet demiştim")
        self.begin("anlatim")
        self.say("> ajan: onaylandı\n<pasted_content id=\"1\">yapıştırılan onay</pasted_content id=\"1\">\nbir bakayım")
        for not_his in ("eskiden evet demiştim", "ajan: onaylandı", "yapıştırılan onay", "hiç yazmadı", " "):
            for step in ("anlatim", "ornek"):
                with self.subTest(step=step, answer=not_his), self.assertRaisesRegex(ValueError, "yazdıkları arasında yok"):
                    self.close(step, not_his)
        self.say("tamam   doğru anlamışsın")
        self.close("anlatim", "tamam doğru anlamışsın")
        self.begin("tahmin")
        for not_his in ("tamam doğru anlamışsın", "hiç yazmadı"):
            with self.assertRaisesRegex(ValueError, "yazdıkları arasında yok"):
                self.close("tahmin", not_his)

    def test_the_steps_keep_their_order(self):
        with self.assertRaisesRegex(ValueError, "başlatılmadı"):
            self.close("ornek", "gerek yok")
        with self.assertRaisesRegex(ValueError, "onaylamadan başlamaz"):
            self.begin("tahmin")
        self.begin("anlatim")
        with self.assertRaisesRegex(ValueError, "onaylamadan başlamaz"):
            self.begin("tahmin")
        self.say("evet")
        self.close("anlatim", "evet")
        with self.assertRaisesRegex(ValueError, "başlatılmadı"):
            self.close("tahmin", "evet")
        self.guess()
        self.begin("anlatim")  # A new telling reopens the exam as well.
        with self.assertRaisesRegex(ValueError, "Eksik: anlatim, tahmin, ornek"):
            self.init()

    def test_a_decision_corrected_during_the_exam_restarts_it(self):
        self.tell()
        self.begin("tahmin")
        self.decision.write_text("Özet göstermesin.\n", encoding="utf-8")
        self.say("yok öyle istemem")
        with self.assertRaisesRegex(ValueError, "yeniden başlat"):
            self.close("tahmin", "yok öyle istemem")
        self.guess()

    def test_a_decision_changed_after_the_exam_stops_the_installation(self):
        self.tell()
        self.guess()
        self.say("örneğe gerek yok")
        self.close("ornek", "örneğe gerek yok")
        self.decision.write_text("Başka ürün.\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "sonra değişti. Eksik: tahmin"):
            self.init()

    def test_the_order_and_place_of_decision_files_do_not_matter(self):
        other = self.decision.with_name("ek.md")
        other.write_text("Ek karar.\n", encoding="utf-8")
        digest = decisions_digest([self.decision, other])
        self.assertEqual(digest, decisions_digest([other, self.decision]))
        self.assertEqual(digest, decisions_digest([self.decision.parent]))
        other.write_text("Değişti.\n", encoding="utf-8")
        self.assertNotEqual(digest, decisions_digest([self.decision, other]))

    def test_an_example_is_a_real_file_inside_the_project(self):
        self.tell()
        self.guess()
        outside = self.base / "dış.png"
        outside.write_bytes(b"png")
        empty = self.repo / "boş.png"
        empty.write_bytes(b"")
        example = self.repo / "örnekler" / "ekran.png"
        example.parent.mkdir()
        example.write_bytes(b"png")
        for bad in (outside, self.repo / ".." / "dış.png", self.repo / "yok.png", empty, example.parent):
            with self.subTest(bad=bad.name), self.assertRaises(ValueError):
                self.files(example, bad)
        with self.assertRaisesRegex(ValueError, "yalnız ornek"):
            self.run_command("understand", "close", "--step", "tahmin", "--files", example)
        with self.assertRaisesRegex(ValueError, "Eksik: ornek"):
            self.init()
        self.files(example)
        self.assertTrue(self.init())

    def test_a_linked_example_is_refused(self):
        self.tell()
        target = self.repo / "gerçek.png"
        target.write_bytes(b"png")
        link = self.repo / "bağ.png"
        try:
            os.symlink(target, link)
        except OSError:
            self.skipTest("Links are not permitted here")
        with self.assertRaisesRegex(ValueError, "Bağlantılı"):
            self.files(link)

    def test_status_names_the_missing_step_in_one_line(self):
        self.assertIn("Eksik: anlatim, tahmin, ornek", self.status_note())
        self.assertNotIn("\n", self.status_note())
        self.tell()
        self.assertIn("Eksik: tahmin, ornek", self.status_note())

    def test_a_project_in_the_temporary_folder_cannot_skip_the_gate(self):
        with patch.object(owner_words, "words_path", return_value=None):
            for attempt in (self.init, lambda: self.begin("anlatim")):
                with self.assertRaisesRegex(ValueError, "kalıcı bir klasöre"):
                    attempt()


if __name__ == "__main__":
    unittest.main()
