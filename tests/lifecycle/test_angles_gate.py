"""A project is described from every angle, on the owner's own words, before the telling can begin."""
import json
from pathlib import Path
import re
import unittest

import project
from project_runtime import load
from project_angles import ANGLES, CORE, CURRENT
from project_inputs import UNDERSTAND
from test_project_roles import only_own_tests
from tests.lifecycle import test_understanding_gate


@only_own_tests
class AnglesGate(test_understanding_gate.UnderstandingGate):
    def refused(self, message, **lines):
        """The telling does not start, and the refusal says what to do."""
        self.decide("Özet göstersin.", **lines)
        with self.assertRaisesRegex(ValueError, message):
            self.begin("anlatim")

    def understood(self):
        self.tell()
        self.guess()
        self.no_example()

    def record(self):
        return next((self.root / "owner-words").glob("*.anlama.json"))

    def test_the_guide_describes_the_same_angles(self):
        guide = Path(project.__file__).with_name("project-understanding.md").read_text(encoding="utf-8")
        listed = re.search(r"^## Açılar\n(.*?)^## ", guide, re.S | re.M)[1]
        self.assertEqual(re.findall(r"^- \*\*(.+?):\*\* (.+)$", listed, re.M), list(ANGLES.items()))
        self.assertEqual(len(ANGLES), 15)
        self.assertEqual(re.search(r"Atlanamayan açılar: (.+?)\.", listed)[1].split(", "), [*CORE, CURRENT])
        self.assertLessEqual(set(CORE), set(ANGLES))

    def test_the_section_must_be_there_once(self):
        self.decision.write_text("Özet göstersin.\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "'## Açılar' bölümü karar belgelerinin hiçbirinde yok.*sebep, örnek"):
            self.begin("anlatim")
        self.decide("Özet göstersin.")
        self.decision.write_text("<!--" + self.decision.read_text(encoding="utf-8") + "-->\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "hiçbirinde yok"):
            self.begin("anlatim")
        self.decide("Özet göstersin.")
        other = self.decision.with_name("ek.md")
        other.write_text(self.decision.read_text(encoding="utf-8"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "yalnız birinde ve bir kez olmalı"):
            self.begin("anlatim", other)
        self.decision.write_text(self.decision.read_text(encoding="utf-8") * 2, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "bir kez olmalı"):
            self.begin("anlatim")

    def test_only_its_own_list_item_describes_an_angle(self):
        written = lambda: self.decision.read_text(encoding="utf-8")
        for after in ("\nBu bölüm sohbetten çıktı.\n", "Bitişik not.\n", "\n---\n", "\n### Notlar\nmetin\n", "\n```\n- renk: koyu\n```\n",
                      "  ```\n  - kod\n  ```\n", "\n    Girintili not.\n", "\n# Diğer\n- madde\n"):
            with self.subTest(after=after):
                self.decide("Özet göstersin.")
                self.decision.write_text(written() + after, encoding="utf-8")
                self.begin("anlatim")
        self.decide("Özet göstersin.", ses="bu işte yok:")
        self.decision.write_text(written() + "  ```\n  kod neden değil\n  ```\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "ses: bu işte neden olmadığını yaz"):
            self.begin("anlatim")
        self.decide("Özet göstersin.", ses="bu işte yok:")
        self.decision.write_text(written() + "\nBu paragraf neden değil.\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "ses: bu işte neden olmadığını yaz"):
            self.begin("anlatim")
        self.decide("Özet göstersin.", **{CURRENT: None})
        self.decision.write_text(written() + "- güncel durum: `kararlar/ürün.md`\n\nNot: `npm run dev` ile çalışır.\n", encoding="utf-8")
        self.begin("anlatim")
        self.decide("Özet göstersin.")
        self.decision.write_text(written().replace("## Açılar\n", "## Açılar\n```\n") + "```\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Eksik açılar: sebep, .*, ses\\."):
            self.begin("anlatim")

    def test_easy_ways_to_write_a_line_are_accepted(self):
        for line in ('Sade. Sözü: "özet gösteren".', 'Sade ve\n  kısa. Sözü:\n  "özet\n\tgösteren"', "Sade. Sözü: “özet gösteren”"):
            with self.subTest(line=line):
                self.decide("Özet göstersin.", ses=line)
                self.begin("anlatim")
        self.decide("Özet göstersin.")
        plain = self.decision.read_text(encoding="utf-8")
        for changed in (plain.replace("\n- ", "\n* "), plain.replace("- uç:", "### Kalanlar\n- uç:")):
            self.decision.write_text(changed, encoding="utf-8")
            self.begin("anlatim")
        for marker in ("+ ", "1. ", "  - "):
            self.decision.write_text(plain.replace("\n- ", "\n" + marker), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Eksik açılar: sebep.*girintisiz '- ' ile başlar"):
                self.begin("anlatim")
        for label in ("**ses:**", "**ses**:"):
            self.decide("Özet göstersin.", ses="bu işte yok: metin yok")
            self.decision.write_text(self.decision.read_text(encoding="utf-8").replace("- ses:", "- " + label), encoding="utf-8")
            self.assertIn("denen açılar: ses.", self.begin("anlatim"))

    def test_missing_unknown_and_repeated_angles_are_named(self):
        self.refused("Eksik açılar: sebep, ses\\.", sebep=None, ses=None)
        self.refused("renk: tanınmayan açı", renk='Koyu. Sözü: "özet gösteren"')
        self.refused("Ses: birden fazla satır", Ses='Sade. Sözü: "özet gösteren"')

    def test_a_description_is_the_agents_own_sentence_about_this_project(self):
        self.refused("ses: projeyi bu açıdan tanımlayan kendi cümleni yaz", ses='Sözü: "özet gösteren"')
        self.refused("ses: projeyi bu açıdan tanımlayan kendi cümleni yaz", ses='... Sözü: "özet gösteren"')
        self.refused("ses: satırın biçimi tanınmadı", ses="Sade bir dil.")

    def test_a_short_quote_and_a_copied_description_are_left_to_the_reader(self):
        for line in ('Sade. Sözü: "özet"', 'özet gösteren Sözü: "özet gösteren"'):
            self.decide("Özet göstersin.", ses=line)
            self.assertIn("anlatim adımı başladı", self.begin("anlatim"))

    def test_a_quote_is_something_the_owner_wrote(self):
        for empty in ("", " ... "):
            self.refused("ses: tanımın dayandığı kullanıcı sözünü yaz", ses=f'Sade. Sözü: "{empty}"')
        self.refused("ses: bu söz kullanıcının mesajlarında yok.*ona sor", ses='Sade. Sözü: "resmi bir dil"')
        self.refused("ses: bu söz", ses='Sade. Sözü: "zet göster"')  # Whole words only.
        self.say("> ajan: samimi olsun\n<pasted_content id=\"1\">\nresmi bir dil\n</pasted_content id=\"1\">\nbakalım")
        for not_his in ("samimi olsun", "resmi bir dil"):
            self.refused("ses: bu söz", ses=f'Sade. Sözü: "{not_his}"')

    def test_an_old_word_from_any_session_counts(self):
        self.say('abi gibi konuşsun, "bey" demesin', session="99999999")
        for number in range(3):
            self.say(f"başka konu {number}")
        self.decide("Özet göstersin.", ses='Samimi, senli benli. Sözü: "Abi gibi konuşsun, "bey" demesin."')
        self.understood()
        self.assertTrue(self.init())

    def test_a_quote_with_a_masked_secret_is_still_found(self):
        self.say("panel şifre: Gizli123 olsun")
        self.decide("Özet göstersin.", olgu='Paneli o açar. Sözü: "panel şifre: Gizli123 olsun"')
        self.begin("anlatim")

    def test_the_projects_own_words_count_when_the_conversation_is_elsewhere(self):
        chat = self.base / "sohbet"
        chat.mkdir()
        self.say("yeni proje konuşalım", cwd=chat)
        self.begin("anlatim", "--conversation", chat)  # Every quote was written in the project folder.

    def test_a_folder_named_in_a_refused_start_cannot_answer_the_prototype(self):
        other = self.base / "ilgisiz"
        other.mkdir()
        self.say("başka bir iş", cwd=other)
        self.decide("Özet göstersin.", ses=None)
        with self.assertRaisesRegex(ValueError, "Eksik açılar: ses"):
            self.begin("anlatim", "--conversation", other)
        self.decide("Özet göstersin.")
        self.understood()
        self.assertTrue(self.init())
        self.assertEqual(list(load(self.root, self.repo)["soz_dosyalari"].values()), [str(self.repo)])

    def test_a_record_without_named_conversations_still_works(self):
        self.understood()
        record = json.loads(self.record().read_text(encoding="utf-8"))
        record.pop("konusmalar")
        self.record().write_text(json.dumps(record), encoding="utf-8")
        self.assertEqual(self.status_note(), "")
        self.assertTrue(self.init())
        for step in ("anlatim", "tahmin"):  # Each start works without the field too.
            self.record().write_text(json.dumps({key: row for key, row in record.items() if key != "ornek"}), encoding="utf-8")
            self.begin(step)

    def test_words_from_every_named_conversation_count_together(self):
        first, second = self.base / "sohbet", self.base / "öbür"
        for folder, text in ((first, "abi gibi konuşsun"), (second, "yalnız telefondan bakıyorlar")):
            folder.mkdir()
            self.say(text, cwd=folder)
        lines = {"ses": 'Samimi. Sözü: "abi gibi konuşsun"', "kullanan": 'Ayaktaki usta. Sözü: "yalnız telefondan bakıyorlar"'}
        self.refused("kullanan: bu söz.*ses: bu söz.*--conversation", **lines)
        with self.assertRaisesRegex(ValueError, "kullanan: bu söz"):
            self.begin("anlatim", "--conversation", first)
        self.begin("anlatim", "--conversation", second)
        self.begin("anlatim")  # A folder named once stays known when the telling starts again.

    def test_an_angle_that_does_not_apply_needs_a_reason_and_is_said_aloud(self):
        for empty in ("bu işte yok", "bu işte yok: ", "Bu işte yok: ..."):
            self.refused("ses: bu işte neden olmadığını yaz", ses=empty)
        self.refused("ses: hem 'bu işte yok' hem", ses='bu işte yok: metin yok. Sözü: "uydurma bir söz"')
        self.refused("ses: bu söz", ses='Bu işte yok edilecek veri olmayacak. Sözü: "uydurma bir söz"')
        self.decide("Özet göstersin.", ses="bu işte yok: gösterilen metin yok", uç="bu işte yok: iç araç")
        shown = self.begin("anlatim")
        self.assertIn("Bu işte yok denen açılar: uç, ses.", shown)
        self.assertIn("kullanıcıya söyle", shown)
        self.say("evet")
        self.close("anlatim", "evet")
        self.assertNotIn("Bu işte yok", self.begin("tahmin"))
        self.decide("Özet göstersin.")
        self.assertNotIn("Bu işte yok", self.begin("anlatim"))

    def test_the_core_angles_cannot_be_left_out(self):
        for name in CORE:
            with self.subTest(name=name):
                self.refused(name + ": bu açı atlanamaz.*kullanıcı sözünü yaz.*ona sor", **{name: "bu işte yok: gerek görmedim"})
        everything = {name: "bu işte yok: x" for name in ANGLES if name != CURRENT}
        self.refused(".*".join(name + ": bu açı atlanamaz" for name in ANGLES if name in CORE), **everything)
        self.decide("Özet göstersin.", **{name: line for name, line in everything.items() if name not in CORE})
        self.assertIn("Bu işte yok denen açılar: örnek, sınır, uç,", self.begin("anlatim"))

    def test_the_current_state_is_looked_up_and_never_asked(self):
        for instead in ("bu işte yok: yeni iş", "bu işte yok: `kararlar/ürün.md`", "bu işte yok `kararlar/ürün.md`", 'Yeni iş. Sözü: "özet gösteren"', "baktım"):
            self.refused("güncel durum: kullanıcıya sorulmaz", **{CURRENT: instead})
        (self.repo / "boş.md").write_text(" ", encoding="utf-8")
        for bad in ("yok.md", "boş.md", "kararlar"):
            self.refused("güncel durum: .*dosya yok veya boş: " + bad, **{CURRENT: f"`kararlar/ürün.md`, `{bad}`"})
        self.refused("güncel durum: Geçersiz proje yolu", **{CURRENT: "`../dış.md`"})

    def test_the_installation_checks_the_angles_again(self):
        seen = self.repo / "eski.md"
        seen.write_text("Eski karar.\n", encoding="utf-8")
        self.decide("Özet göstersin.", **{CURRENT: "`eski.md`"})
        self.understood()
        seen.unlink()
        with self.assertRaisesRegex(ValueError, "yok veya boş: eski.md"):
            self.init()
        self.decision.write_text("Özet göstersin.\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "hiçbirinde yok"):
            self.init()

    def test_a_changed_angle_needs_a_new_telling(self):
        changed = {"ses": 'Resmi. Sözü: "özet gösteren"'}
        self.tell()
        self.decide("Özet göstersin.", **changed)
        with self.assertRaisesRegex(ValueError, "Açılar bölümü geri anlatım onayından sonra değişti.*begin --step anlatim"):
            self.begin("tahmin")
        self.decide("Özet göstersin.")
        self.guess()
        self.no_example()
        self.decide("Özet göstersin.", **changed)
        with self.assertRaisesRegex(ValueError, "Açılar bölümü.*Eksik: anlatim.*" + re.escape(UNDERSTAND["anlatim"])):
            self.init()
        self.understood()
        self.assertTrue(self.init())

    def test_a_telling_approved_before_the_angles_existed_is_told_again(self):
        self.understood()
        record = json.loads(self.record().read_text(encoding="utf-8"))
        record["anlatim"].pop("acilar")
        self.record().write_text(json.dumps(record), encoding="utf-8")
        self.assertIn("Eksik: anlatim.", self.status_note())
        with self.assertRaisesRegex(ValueError, "Eksik: anlatim"):
            self.init()


if __name__ == "__main__":
    unittest.main()
