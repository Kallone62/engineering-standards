import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import exams
import friction
import owner_words


class Exams(unittest.TestCase):
    def test_every_instruction_was_examined_as_it_stands_now(self):
        """Changed an instruction? Run `python exams.py run` and commit the new results."""
        self.assertEqual({name: "iyi" for name in exams.EXAMS}, exams.status(exams.read_results(exams.RESULTS)))

    def test_a_changed_word_a_drop_and_a_weak_result_are_noticed(self):
        exam = exams.missing_fact()
        self.assertNotEqual(exams.fingerprint(exam), exams.fingerprint({**exam, "prompt": exam["prompt"] + " "}))
        before = {"kez": 3, "puan": {"a": 3, "b": 3}}
        self.assertEqual(exams.verdict(before, {"a": 3, "b": 2}, 3), "iyi")
        self.assertEqual(exams.verdict({"kez": 6, "puan": {"a": 6}}, {"a": 4}, 6), "geriledi: a")
        self.assertEqual(exams.verdict(None, {"a": 1}, 3), "zayıf: a")

    def test_every_exam_points_at_a_rule_that_is_really_in_its_instruction(self):
        for name, make in exams.EXAMS.items():
            self.assertNotEqual(exams.fingerprint(exams.without_rule(make())), exams.fingerprint(make()), name)

    def test_a_worse_result_keeps_the_earlier_measurement_and_an_error_is_a_failed_attempt(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
            path = Path(folder) / "sonuc.json"
            good = {"html": "Saç 400 TL, sakal sorunuz", "kayit": "sakal yok"}
            with patch.object(exams.assurance, "claude_call", return_value=good), patch.object(exams.goal, "native_path"):
                self.assertEqual(exams.run(["eksik-bilgi"], 3, path), 0)
            kept = path.read_text(encoding="utf-8")
            with patch.object(exams.assurance, "claude_call", return_value={**good, "html": "400 TL 220 TL"}), \
                    patch.object(exams.goal, "native_path"):
                self.assertEqual(exams.run(["eksik-bilgi"], 3, path), 1)
            self.assertEqual(json.loads(kept)["eksik-bilgi"], json.loads(path.read_text(encoding="utf-8"))["eksik-bilgi"])
            with patch.object(exams.assurance, "claude_call", side_effect=ValueError("x")), patch.object(exams.goal, "native_path"):
                self.assertEqual(exams.sit(exams.missing_fact())["kontroller"], {"kullanılabilir cevap": False})


class Friction(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / friction.FOLDER).mkdir()

    def test_a_remark_must_return_in_another_job_and_different_problems_stay_apart(self):
        say = lambda job, text: friction.from_record(self.root, "proje", job, "Yaptım.\n- **Motor:** " + text + "\nBitti.")
        say("a", "Tarayıcı aracı açılmadı, izin eksikti.")
        say("a", "Tarayıcı aracının izni eksik, açılmadı.")
        say("a", "Tarayıcı aracı yine açılmadı.")
        say("b", "Sözleşmede iki farklı renk yazıyordu.")
        self.assertEqual(friction.session_note(self.root), "")
        say("b", "Tarayıcı aracı izin yüzünden açılmadı.")
        found = friction.ripe(friction.read(self.root))
        self.assertEqual([len(group["satirlar"]) for group in found], [4])
        self.assertIn("tekrar eden 1 sorun", friction.session_note(self.root))

    def test_solved_counts_from_zero_and_refused_stays_closed(self):
        notes = lambda: [friction.note(self.root, "p", job, "yeniden-plan", "neden") for job in ("a", "b", "c")]
        notes()
        name = friction.ripe(friction.read(self.root))[0]["kimlik"]
        with patch.object(friction.life, "ROOT", self.root), contextlib.redirect_stdout(io.StringIO()) as out:
            friction.main(["list"])
            self.assertIn("3 kez, 3 işte", out.getvalue())
            friction.main(["close", name, "cozuldu"])
            self.assertEqual(friction.ripe(friction.read(self.root)), [])
            notes()
            self.assertEqual(len(friction.ripe(friction.read(self.root))), 1)
            friction.main(["close", name, "istemiyor"])
            notes()
            self.assertEqual(friction.ripe(friction.read(self.root)), [])

    def test_a_broken_line_or_a_missing_folder_never_stops_a_session(self):
        friction.note(self.root, "p", "a", "yeniden-plan")
        with friction.path_of(self.root).open("a", encoding="utf-8") as handle:
            handle.write('{"zaman": 1, "tu')
        self.assertEqual(len(friction.read(self.root)), 1)
        friction.note(self.root / "yok", "p", "a", "yeniden-plan")
        self.assertEqual(friction.session_note(self.root / "yok"), "")

    def test_the_partner_hears_about_it_at_session_start(self):
        for job in "abc":
            friction.note(self.root, "p", job, "yeniden-plan")
        with patch.object(owner_words, "words_path", return_value=self.root / "soz.md"), \
                patch.object(owner_words._state_machine, "session_guidance", return_value=""):
            self.assertIn("Onayı olmadan motoru değiştirme",
                          owner_words.session_guidance(self.root, "claude", {"cwd": str(self.root)}))


if __name__ == "__main__":
    unittest.main()
