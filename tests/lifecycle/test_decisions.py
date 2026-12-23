import os
from pathlib import Path
import re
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
        return {key: [item for item in items if isinstance(item, decisions.Decision) and item.text in named.get(key, ())]
                for key in decisions.KEYS}, section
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

    def raw(self):
        return self.listed.read_text(encoding="utf-8")

    def text(self, path=None):
        """What a reader sees; the marks are checked where they matter."""
        path = path or self.listed
        return re.sub(r" <!-- k[0-9a-f]{6} -->", "", path.read_text(encoding="utf-8")) if path.exists() else ""

    def add(self, text, ask=says()):
        return "\n".join(decisions.add(self.root, self.listed, text, ask))

    def key(self, line):
        return next(item.mark for item in decisions.parse(self.raw()) if isinstance(item, decisions.Decision) and item.text == line)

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
            self.assertIn("listede zaten var", self.add("Bir"))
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
        self.assertIn("Arşivci çalışmadı", self.add("Eksik cevap", lambda items, text: ({}, "")))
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
        self.fill("## Web\n### Görünüş\n- Zemin koyu\n\n## Mobil\n### Görünüş\n- Zemin koyu\n")
        self.add("Web zemini açık", lambda items, text: ({"yerine": [items[2]], "kismen": [], "belirsiz": []}, ""))
        self.assertEqual(self.text(), "## Web\n### Görünüş\n- Web zemini açık\n\n## Mobil\n### Görünüş\n- Zemin koyu\n")
        self.assertIn("· Görünüş: yerine", self.text(self.archive))
        self.fill(self.raw() + "- Zemin koyu\n")
        self.add("Bir")
        self.fill(self.raw().replace("- Zemin koyu", "- X", 1).replace("- X", "", 1))
        self.add("İki")
        self.assertEqual(self.text(self.archive).count("- Zemin koyu\n"), 2)

    def test_a_line_rewritten_or_copied_by_hand(self):
        self.add("Bir")
        self.fill(self.raw().replace("Zemin koyu", "Zemin açık"))
        self.add("İki")
        self.assertIn(OTHER + "\n  - 2", self.text(self.archive))
        self.assertIn("elle değiştirildi; yeni hâli: - Zemin açık", self.text(self.archive))
        self.fill(self.text())  # Saved by a tool that dropped the marks: still the same decisions.
        line = next(line for line in self.raw().splitlines() if "Bir" in line)
        self.fill(self.raw() + line + "\n")
        self.add("Üç")
        marks = re.findall(r"<!-- (\w+) -->", self.raw())
        self.assertEqual((len(marks), len(set(marks))), (6, 6))
        self.assertEqual(self.text(self.archive).count("\n  - 2"), 1)

    def test_a_list_that_changed_meanwhile_is_judged_again(self):
        self.fill("## Ödeme\n- Kartla ödenir\n\n## Son\n- Başka\n")
        asked = []

        def rewritten(items, text):  # The old decision is rewritten while the archivist reads it.
            asked.append(text)
            if len(asked) == 1:
                decisions.change(self.root, self.listed, self.key("- Kartla ödenir"), "Kartla ve nakit ödenir")
            return says("Ödeme", yerine=["- Kartla ödenir", "- Kartla ve nakit ödenir"])(items, text)
        self.add("Havaleyle ödenir", rewritten)
        self.assertEqual((len(asked), self.text()), (2, "## Ödeme\n- Havaleyle ödenir\n\n## Son\n- Başka\n"))

        def other(items, text):  # A line turned by hand into something else is not archived on the old answer.
            asked.append(text)
            if len(asked) == 3:
                self.fill(self.raw().replace("Havaleyle ödenir", "İade 14 gün"))
            return says(yerine=["- Havaleyle ödenir"])(items, text)
        self.add("Nakit ödenir", other)
        self.assertIn("- İade 14 gün", self.text())
        self.assertIn("sürekli değişti", self.add("Hep değişen", lambda items, text: (
            self.fill(self.raw() + f"- Elle {len(items)}\n"), says()(items, text))[1]))

    def test_a_new_decision_that_was_itself_changed_moves_nothing_and_says_so(self):
        for meanwhile in (lambda key: decisions.change(self.root, self.listed, key),
                          lambda key: decisions.change(self.root, self.listed, key, "Bambaşka"),
                          lambda key: self.add("Daha yeni", says(yerine=["- " + NEW]))):
            self.fill(START)

            def ask(items, text):
                meanwhile(self.key("- " + NEW))
                return says(yerine=[OLD])(items, text)
            self.assertIn("bu karar da değişti veya kalktı", self.add(NEW, ask))
            self.assertIn(OLD, self.text())

    def test_repeating_an_old_decision_does_not_beat_a_newer_one(self):
        told = self.add(OTHER, says(yerine=[OLD]))
        self.assertIn("hangisini kastettiğini sor", told)
        self.assertEqual(self.text(), START)

    def test_the_same_command_again_finishes_an_interrupted_one(self):
        def killed(items, text):
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.add(NEW, killed)
        self.assertIn(f"kullanıcıya hangisini kastettiğini sor: [{self.key(OLD)}]", self.add(NEW, says(yerine=[OLD])))

    def test_a_failed_write_reports_and_archives_nothing_false(self):
        with patch.object(decisions.os, "replace", side_effect=PermissionError("açık")), patch.object(decisions.time, "sleep"):
            with self.assertRaises(PermissionError):
                self.add("Yazılamayan")
        self.add("Bir")
        self.assertFalse(self.archive.exists())

    def test_code_and_loose_lines(self):
        code = "## Kurulum\n```sh\n# Kurulum\n- seçenek\n```\n"
        self.fill(code + "- Ödeme kartla\n\n  - taksit yok\nyalnız TL ile\n- Başka\n")
        self.add("Ödeme havaleyle", says(yerine=["- Ödeme kartla\n\n  - taksit yok\nyalnız TL ile"]))
        self.assertEqual(self.text(), code + "- Ödeme havaleyle\n- Başka\n")
        self.add("Kurulum tek adım", says("Kurulum"))
        self.assertTrue(self.text().endswith("- Başka\n- Kurulum tek adım\n"))
        self.fill("```\n- Kartla ödenir\n")  # Never closed: the decision after it still counts.
        self.add("Nakit ödenir", says(yerine=["- Kartla ödenir"]))
        self.assertEqual(self.text(), "```\n- Nakit ödenir\n")

    def test_the_agent_can_settle_a_decision_itself(self):
        with self.assertRaisesRegex(ValueError, "yeniden oku"):  # A list from before the marks gets them now.
            decisions.change(self.root, self.listed, "", NEW)
        decisions.change(self.root, self.listed, self.key(OLD), NEW)
        self.assertEqual(self.text(), START.replace(OLD, "- " + NEW))
        self.assertEqual(decisions.change(self.root, self.listed, self.key(OTHER), OTHER), ["Karar zaten böyle."])
        decisions.change(self.root, self.listed, self.key(OTHER))
        self.assertNotIn(OTHER, self.text())
        self.assertIn("iptal edildi", self.text(self.archive))
        with self.assertRaisesRegex(ValueError, "Bu kimlikte karar yok"):
            decisions.change(self.root, self.listed, "k000000", NEW)

    def test_a_first_decision_needs_no_archivist(self):
        self.listed.unlink()
        self.add("İlk karar", lambda items, text: self.fail("Boş listede arşivciye sorulmaz"))
        self.assertTrue(self.text().startswith("# Geçerli kararlar\n"))
        self.assertTrue(self.text().endswith("\n\n- İlk karar\n"))

    def test_words_are_kept_except_real_secrets(self):
        for said, kept in (("- Fiyat $50 `sabit`,\n  \"ayda $9\"", "Fiyat $50 `sabit`, \"ayda $9\""),
                           ("3. aşamaya geçmeden onay al", "3. aşamaya geçmeden onay al"),
                           ("Design token: spacing8 olsun", "Design token: spacing8 olsun"), ("token: abc123XYZ99", "token: [gizli]"),
                           ("parola: gizliparola, anahtar sk-abcdefghijklmnop", "parola: [gizli], anahtar [gizli]")):
            self.assertEqual(decisions.clean(said).text, "- " + kept)
        for text in ("  \n", "x" * 2000):
            with self.assertRaisesRegex(ValueError, "Karar"):
                decisions.clean(text)

    def test_lists_saved_by_windows_editors_are_read(self):
        for raw in (START.replace("\n", "\r\n").encode("utf-8-sig"), START.encode("utf-16"), START.encode("cp1254"),
                    START.encode() + "- Ölçü\r\n".encode("cp1254")):
            self.listed.write_bytes(raw)
            self.add("Yeni karar")
            self.assertIn(OLD, self.text())
        self.assertIn("- Ölçü\n", self.text())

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
        return {key: [item.text for item in value] for key, value in found.items()}, section

    def test_an_odd_answer_moves_no_more_than_it_clearly_names(self):
        found, section = self.answer(yerine=[1, 4, 4, 99, -1], bolum="## Denetim")
        self.assertEqual((found["yerine"], section), ([OLD], "Denetim"))
        found, section = self.answer(yerine=[4, 7], kismen=[4], belirsiz=[7], bolum=None)
        self.assertEqual((found, section), ({"yerine": [], "kismen": [OLD], "belirsiz": [OTHER]}, ""))
        self.fill(START + "".join(f"- Karar {number}\n" for number in range(8)))
        found, _ = self.answer(yerine=list(range(4, 17)))
        self.assertEqual((found["yerine"], len(found["belirsiz"])), ([], 10))

    def test_only_the_engines_list_and_temporary_words_are_used(self):
        for name in (self.root / "baska-kararlar.md", self.listed.with_name("proje-12345678.md")):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "--liste"):
                decisions.add(self.root, name, NEW, says())
        with self.assertRaisesRegex(ValueError, "geçici klasörde"):
            decisions.words_of(decisions.__file__)
        with self.assertRaisesRegex(ValueError, "Metin dosyası yok"):
            decisions.words_of(Path(tempfile.gettempdir()) / "olmayan-karar.txt")

    def test_a_job_agent_cannot_write_the_users_decisions(self):
        words = self.root / "karar.txt"
        words.write_text("x", encoding="utf-8")
        result = subprocess.run([sys.executable, "-B", decisions.__file__, "--liste", str(self.listed), "ekle", str(words)], text=True,
                                capture_output=True, encoding="utf-8", env={**os.environ, decisions.goal.GOAL_ATTEMPT_ENV: "a"})
        self.assertEqual(result.returncode, 1)
        self.assertIn("yalnız kullanıcıyla konuşan ajan", result.stderr)


if __name__ == "__main__":
    unittest.main()
