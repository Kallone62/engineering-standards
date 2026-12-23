import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "engineering-standards"))
import decisions
import owner_words

OLD, OTHER = "- Denetçi mutlaka farklı bir model olur (3 Mart)", "- Zemin koyu (4 Mart)"
NEW = "Denetçinin farklı model olması şart değil: \"farklı açı yeter\" (9 Mart)"


def says(yerine=(), kismen=(), belirsiz=(), bolum=""):
    return lambda lines, text: ({"yerine": list(yerine), "kismen": list(kismen), "belirsiz": list(belirsiz)}, bolum)


class DecisionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name).resolve()
        self.root = base / "root"
        words = self.root / owner_words.FOLDER / "proje-12345678.md"
        words.parent.mkdir(parents=True)
        self.listed, self.archive = owner_words.decisions_path(words), owner_words.archive_path(words)
        self.listed.write_text(f"# Geçerli kararlar\n\n## Denetim\n{OLD}\n\n## Görünüş\n{OTHER}\n", encoding="utf-8")

    def lines(self, path):
        return path.read_text(encoding="utf-8").splitlines()

    def test_a_replaced_decision_moves_to_the_archive_with_what_replaced_it(self):
        told = decisions.add(self.root, self.listed, NEW, says(yerine=[OLD]))
        self.assertEqual(self.lines(self.listed), ["# Geçerli kararlar", "", "## Denetim", "- " + NEW, "", "## Görünüş", OTHER])
        archived = self.archive.read_text(encoding="utf-8")
        self.assertIn(OLD + "\n  - ", archived)
        self.assertIn("yerine geçti: " + NEW, archived)
        self.assertIn("Arşive taşındı: " + OLD[2:], told)

    def test_a_new_decision_joins_its_section_and_archives_nothing(self):
        decisions.add(self.root, self.listed, "Simgeler tek kalınlıkta", says(bolum="Denetim"))
        self.assertEqual(self.lines(self.listed)[3:5], [OLD, "- Simgeler tek kalınlıkta"])
        self.assertFalse(self.archive.exists())
        decisions.add(self.root, self.listed, "Başlıksız karar", says())
        self.assertEqual(self.lines(self.listed)[-1], "- Başlıksız karar")

    def test_doubt_and_partial_change_stay_in_the_list_and_are_reported(self):
        told = "\n".join(decisions.add(self.root, self.listed, NEW, says(kismen=[OTHER], belirsiz=[OLD])))
        self.assertIn(OLD, self.lines(self.listed))
        self.assertIn("kullanıcıya hangisini kastettiğini sor: " + OLD[2:], told)
        self.assertIn("kalanını `degistir` ile yeniden yaz: " + OTHER[2:], told)

    def test_a_line_removed_or_edited_by_hand_is_archived(self):
        decisions.add(self.root, self.listed, "İlk karar", says())
        self.listed.write_text(self.listed.read_text(encoding="utf-8").replace(OLD + "\n", ""), encoding="utf-8")
        decisions.add(self.root, self.listed, "İkinci karar", says())
        self.assertIn(OLD + "\n", self.archive.read_text(encoding="utf-8"))
        self.assertNotIn(OLD, self.lines(self.listed))

    def test_the_decision_is_kept_when_the_archivist_fails(self):
        def broken(lines, text):
            raise ValueError("zaman aşımı")
        told = "\n".join(decisions.add(self.root, self.listed, NEW, broken))
        self.assertIn("- " + NEW, self.lines(self.listed))
        self.assertIn(OLD, self.lines(self.listed))
        self.assertIn("Arşivci çalışmadı (zaman aşımı)", told)

    def test_the_agent_can_settle_a_line_itself(self):
        decisions.change(self.root, self.listed, OLD[2:], NEW)
        self.assertEqual(self.lines(self.listed)[3], "- " + NEW)
        decisions.change(self.root, self.listed, OTHER, "")
        self.assertNotIn(OTHER, self.lines(self.listed))
        self.assertIn("kaldırıldı", self.archive.read_text(encoding="utf-8"))
        with self.assertRaisesRegex(ValueError, "listede yok"):
            decisions.change(self.root, self.listed, "olmayan", NEW)

    def test_first_decision_secrets_and_repeats(self):
        self.listed.unlink()
        never = lambda lines, text: self.fail("Boş listede arşivciye sorulmaz")
        decisions.add(self.root, self.listed, "anahtar\n sk-abcdefghijklmnop kullan", never)
        self.assertEqual(self.lines(self.listed)[-1], "- anahtar [gizli] kullan")
        self.assertEqual(decisions.add(self.root, self.listed, "anahtar [gizli] kullan", never), ["Bu karar listede zaten var."])
        with self.assertRaisesRegex(ValueError, "boş"):
            decisions.add(self.root, self.listed, "  ", never)

    def test_only_a_decision_list_of_the_engine_is_written(self):
        for name in (self.root / "baska-kararlar.md", self.listed.with_name("proje-12345678.md")):
            with self.assertRaisesRegex(ValueError, "--liste"):
                decisions.add(self.root, name, NEW, says())

    def test_only_real_lines_of_the_list_can_be_archived(self):
        lines = self.lines(self.listed)
        answer = {"yerine": [1, 4, 4, 99, -1], "kismen": [], "belirsiz": [], "bolum": "## Denetim"}
        with (patch.object(decisions.goal, "native_path", return_value="claude"),
              patch.object(decisions.assurance, "claude_call", return_value=answer) as call):
            found, section = decisions.archivist(lines, NEW)
        self.assertEqual((found["yerine"], section), ([OLD], "Denetim"))
        self.assertIn("4. " + OLD[2:], call.call_args.args[1])

    def test_a_job_agent_cannot_write_the_users_decisions(self):
        result = subprocess.run([sys.executable, "-B", decisions.__file__, "--liste", str(self.listed), "ekle", "x"], text=True,
                                capture_output=True, encoding="utf-8", env={**os.environ, decisions.goal.GOAL_ATTEMPT_ENV: "a"})
        self.assertEqual(result.returncode, 1)
        self.assertIn("yalnız kullanıcıyla konuşan ajan", result.stderr)


if __name__ == "__main__":
    unittest.main()
