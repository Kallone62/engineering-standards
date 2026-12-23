import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "engineering-standards"))
import decisions
import owner_words

OLD, OTHER = "- Denetçi mutlaka farklı bir model olur (3 Mart)", "- Zemin koyu (4 Mart)"
NEW = "Denetçinin farklı model olması şart değil: \"farklı açı yeter\" (9 Mart)"
START = f"# Geçerli kararlar\n\n## Denetim\n{OLD}\n\n## Görünüş\n{OTHER}\n"


def says(section="", **named):
    """An archivist that names decisions by their text."""
    def ask(items, text):
        return {key: [item for item in items if str(item) in named.get(key, ())] for key in decisions.KEYS}, section
    return ask


class DecisionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve() / "root"
        words = self.root / owner_words.FOLDER / "proje-12345678.md"
        words.parent.mkdir(parents=True)
        self.listed, self.archive = owner_words.decisions_path(words), owner_words.archive_path(words)
        self.fill(START)

    def fill(self, text):
        self.listed.write_text(text, encoding="utf-8")

    def text(self, path=None):
        path = path or self.listed
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def add(self, text, ask=says()):
        return "\n".join(decisions.add(self.root, self.listed, text, ask))

    def key(self, line):
        return next(item.id for item in decisions.parse(self.text()) if str(item) == line)

    def test_a_replaced_decision_moves_to_the_archive_with_what_replaced_it(self):
        told = self.add(NEW, says(yerine=[OLD]))
        self.assertEqual(self.text(), START.replace(OLD, "- " + NEW))
        self.assertRegex(self.text(self.archive), r"(?s)Denetçi mutlaka.*\n  - 2\d{3}-\d\d-\d\d \d\d:\d\d · Denetim: yerine geçti: Denetçinin farklı")
        self.assertIn(OLD, told)

    def test_a_new_decision_joins_its_section_and_archives_nothing(self):
        self.add("Simgeler tek kalınlıkta", says("Denetim"))
        self.assertIn(OLD + "\n- Simgeler tek kalınlıkta\n\n## Görünüş", self.text())
        self.add("Başlıksız karar", says("Olmayan başlık"))
        self.assertTrue(self.text().endswith("- Başlıksız karar\n"))
        self.assertFalse(self.archive.exists())

    def test_doubt_and_partial_change_stay_in_the_list_and_are_reported(self):
        told = self.add(NEW, says(kismen=[OTHER], belirsiz=[OLD]))
        self.assertIn(OLD, self.text())
        self.assertIn(f"kullanıcıya hangisini kastettiğini sor: [{self.key(OLD)}] {OLD}", told)
        self.assertIn(f"`degistir` ile yeniden yaz: [{self.key(OTHER)}] {OTHER}", told)

    def test_indented_lines_belong_to_their_decision(self):
        self.fill("- Ödeme kartla\n  - taksit yok\n- Başka\n")
        self.add("Ödeme havaleyle", says(yerine=["- Ödeme kartla\n  - taksit yok"]))
        self.assertEqual(self.text(), "- Ödeme havaleyle\n- Başka\n")
        self.assertIn("- Ödeme kartla\n  - taksit yok\n  - 2", self.text(self.archive))
        self.fill("- Kargo\n  - ücretsiz\n")
        self.add("Bir")
        self.fill(self.text().replace("  - ücretsiz\n", ""))
        self.add("İki")
        self.assertIn("- Kargo\n  - ücretsiz\n", self.text(self.archive))

    def test_what_is_changed_by_hand_is_archived_once(self):
        self.fill("* Yıldızlı\n1. Numaralı\n- Üçüncü\n")
        self.add("Bir")
        self.fill("- Üçüncü\n- Bir\n")
        for _ in range(3):
            self.assertEqual(self.add("Bir"), "Bu karar listede zaten var.")
        archived = self.text(self.archive)
        self.assertEqual([archived.count(item) for item in ("* Yıldızlı", "1. Numaralı", "- Üçüncü")], [1, 1, 0])

    def test_a_decision_moved_to_another_section_by_hand_is_not_archived(self):
        self.add("Bir")
        self.fill(f"# Geçerli kararlar\n\n## Görünüş\n{OTHER}\n{OLD}\n- Bir\n")
        self.add("İki")
        self.assertFalse(self.archive.exists())

    def test_the_decision_is_written_before_the_archivist_is_asked(self):
        def killed(items, text):
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.add(NEW, killed)
        self.assertIn("- " + NEW, self.text())

        def broken(items, text):
            raise ValueError("zaman aşımı")
        self.assertIn("Arşivci çalışmadı (zaman aşımı)", self.add("Başka karar", broken))
        self.assertIn("- Başka karar", self.text())
        self.assertIn(OLD, self.text())

    def test_the_list_may_change_while_the_archivist_reads(self):
        def slow(items, text):
            self.fill(self.text().replace(OTHER, "- Elle eklendi"))
            return says(yerine=[OLD, OTHER])(items, text)
        self.add(NEW, slow)
        self.assertEqual(self.text(), START.replace(OLD, "- " + NEW).replace(OTHER, "- Elle eklendi"))
        self.assertEqual([self.text(self.archive).count(item) for item in (OLD, OTHER)], [1, 1])

    def test_parallel_writers_lose_nothing(self):
        threads = [threading.Thread(target=self.add, args=(f"Karar {number}",)) for number in range(6)]
        [thread.start() for thread in threads]
        [thread.join() for thread in threads]
        self.assertTrue(all(f"- Karar {number}\n" in self.text() for number in range(6)))

    def test_the_same_words_under_two_headings_are_two_decisions(self):
        self.fill("## Web\n- Zemin koyu\n\n## Mobil\n- Zemin koyu\n")
        web = decisions.parse(self.text())[1]
        self.add("Web zemini açık", lambda items, text: ({"yerine": [web], "kismen": [], "belirsiz": []}, ""))
        self.assertEqual(self.text(), "## Web\n- Web zemini açık\n\n## Mobil\n- Zemin koyu\n")
        self.assertIn("· Web: yerine", self.text(self.archive))

    def test_the_agent_can_settle_a_decision_itself(self):
        decisions.change(self.root, self.listed, self.key(OLD), NEW)
        self.assertEqual(self.text(), START.replace(OLD, "- " + NEW))
        self.assertEqual(decisions.change(self.root, self.listed, self.key(OTHER), OTHER), ["Karar zaten böyle."])
        decisions.change(self.root, self.listed, self.key(OTHER))
        self.assertNotIn(OTHER, self.text())
        self.assertIn("iptal edildi", self.text(self.archive))
        with self.assertRaisesRegex(ValueError, "Bu kimlikte karar yok"):
            decisions.change(self.root, self.listed, "00000000", NEW)

    def test_a_first_decision_needs_no_archivist(self):
        self.listed.unlink()
        self.add("İlk karar", lambda items, text: self.fail("Boş listede arşivciye sorulmaz"))
        self.assertTrue(self.text().startswith("# Geçerli kararlar\n"))
        self.assertTrue(self.text().endswith("\n\n- İlk karar\n"))

    def test_words_are_kept_except_real_secrets(self):
        self.assertEqual(decisions.clean("- Fiyat $50 `sabit`,\n  \"ayda $9\""), "- Fiyat $50 `sabit`, \"ayda $9\"")
        self.assertEqual(decisions.clean("Design token: renkler koyu"), "- Design token: renkler koyu")
        self.assertEqual(decisions.clean("sifre: abc123XYZ, anahtar sk-abcdefghijklmnop"), "- sifre: [gizli], anahtar [gizli]")
        for text in ("  \n", "x" * 2000):
            with self.assertRaisesRegex(ValueError, "Karar"):
                decisions.clean(text)

    def test_lists_saved_by_windows_editors_are_read(self):
        for raw in (START.replace("\n", "\r\n").encode("utf-8-sig"), START.encode("utf-16"), START.encode("cp1254")):
            self.listed.write_bytes(raw)
            self.add("Yeni karar")
            self.assertIn(OLD, self.text())

    def test_a_briefly_locked_file_is_waited_for(self):
        real, calls = os.replace, []

        def busy(source, target):
            calls.append(target)
            if len(calls) < 3:
                raise PermissionError("açık")
            return real(source, target)
        with patch.object(decisions.os, "replace", busy), patch.object(decisions.time, "sleep"):
            self.add("Bir")
        self.assertIn("- Bir", self.text())

    def answer(self, **named):
        items = decisions.parse(self.text())
        reply = {"yerine": [], "kismen": [], "belirsiz": [], "bolum": "", **named}
        with (patch.object(decisions.goal, "native_path", return_value="claude"),
              patch.object(decisions.assurance, "claude_call", return_value=reply) as call):
            found, section = decisions.archivist(items, NEW)
        self.assertIn("4. " + OLD, call.call_args.args[1])
        return {key: list(map(str, value)) for key, value in found.items()}, section

    def test_an_odd_answer_moves_no_more_than_it_clearly_names(self):
        found, section = self.answer(yerine=[1, 4, 4, 99, -1], bolum="## Denetim")
        self.assertEqual((found["yerine"], section), ([OLD], "Denetim"))
        found, section = self.answer(yerine=[4, 7], kismen=[4], belirsiz=[7], bolum=None)
        self.assertEqual((found, section), ({"yerine": [], "kismen": [OLD], "belirsiz": [OTHER]}, ""))
        self.fill(START + "".join(f"- Karar {number}\n" for number in range(8)))
        found, _ = self.answer(yerine=list(range(4, 17)))
        self.assertEqual((found["yerine"], len(found["belirsiz"])), ([], 10))

    def test_only_a_decision_list_of_the_engine_is_written(self):
        for name in (self.root / "baska-kararlar.md", self.listed.with_name("proje-12345678.md")):
            with self.assertRaisesRegex(ValueError, "--liste"):
                decisions.add(self.root, name, NEW, says())

    def test_a_job_agent_cannot_write_the_users_decisions(self):
        words = self.root / "karar.txt"
        words.write_text("x", encoding="utf-8")
        result = subprocess.run([sys.executable, "-B", decisions.__file__, "--liste", str(self.listed), "ekle", str(words)], text=True,
                                capture_output=True, encoding="utf-8", env={**os.environ, decisions.goal.GOAL_ATTEMPT_ENV: "a"})
        self.assertEqual(result.returncode, 1)
        self.assertIn("yalnız kullanıcıyla konuşan ajan", result.stderr)


if __name__ == "__main__":
    unittest.main()
