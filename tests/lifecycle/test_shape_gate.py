"""The telling begins only with the shape of the product written down, and the owner's approval holds for that text."""
import json
from pathlib import Path
import unittest

import project
from project_angles import QUOTED, items
from project_inputs import decisions_digest
from project_shape import LIMIT
from test_project_roles import only_own_tests
from test_project_support import angle_reader
from tests.lifecycle import test_understanding_gate


@only_own_tests
class ShapeGate(test_understanding_gate.UnderstandingGate):
    def shape(self, body):
        """The decisions with this section in the place of the fixture's own; None leaves it out."""
        self.decide("Özet göstersin.")
        before, _, rest = self.decision.read_text(encoding="utf-8").partition("\n## Şekil\n")
        after = rest[rest.index("\n## Açılar\n"):]
        self.decision.write_text(before + ("" if body is None else f"\n## Şekil\n{body}\n") + after, encoding="utf-8")

    def refused(self, message, body):
        self.shape(body)
        with self.assertRaisesRegex(ValueError, message):
            self.begin("anlatim")
        self.assertNotIn("anlatim", self.record())
        self.reader.assert_not_called()  # What code can see costs no reading.

    def record_path(self):
        return next((self.root / "owner-words").glob("*.anlama.json"))

    def record(self):
        return json.loads(self.record_path().read_text(encoding="utf-8"))

    def understood(self):
        self.tell()
        self.guess()
        self.no_example()

    def test_the_telling_does_not_begin_without_the_section(self):
        self.refused("'## Şekil' bölümü karar belgelerinin hiçbirinde yok", None)
        self.refused("yalnız birinde ve bir kez olmalı", 'Özet.\n- kısa. Sözü: "özet gösteren"\n\n## Şekil\nÖzet.')

    def test_it_holds_the_whole_and_the_owners_own_words(self):
        self.refused("baştan sona anlatan paragraf eksik", '- kısa. Sözü: "özet gösteren"')
        self.refused("baştan sona anlatan paragraf eksik", 'Özet.\n- kısa. Sözü: "özet gösteren"')
        self.refused("anlatan sözleri eksik", "Bir bakışta özet.")
        self.refused("kısa ve sade: satırın biçimi tanınmadı", "Bir bakışta özet.\n- kısa ve sade")
        self.refused("tanımın dayandığı kullanıcı sözünü yaz", 'Bir bakışta özet.\n- kısa. Sözü: ""')

    def test_an_invented_word_is_refused(self):
        self.refused("bu söz kullanıcının mesajlarında yok.*ona sor", 'Özet.\n- lüks. Sözü: "lüks dursun"')
        self.say("> ajan: lüks dursun\nbakalım")
        self.refused("bu söz kullanıcının mesajlarında yok", 'Özet.\n- lüks. Sözü: "lüks dursun"')
        self.say("lüks dursun")
        self.shape('Bir bakışta özet.\n- lüks. Sözü: "Lüks dursun"')
        self.assertIn("Şekil bölümünü anlat", self.begin("anlatim"))

    def test_nothing_in_the_section_escapes_the_check(self):
        whole, good, bad = "Bir bakışta özet.\n\n", '- kısa. Sözü: "özet gösteren"', 'lüks. Sözü: "lüks dursun"'
        for name, body in {"number": f"{whole}{good}\n1. {bad}", "plus": f"{whole}{good}\n+ {bad}", "flat": f"{whole}{good}\n{bad}",
                           "flat after a gap": f"{whole}{good}\n\n{bad}", "indented after a gap": f"{whole}{good}\n\n  - {bad}",
                           "indented": f"{whole}{good}\n  - {bad}", "code": f"{whole}{good}\n```\n- {bad}\n```",
                           "code in the whole": f"{whole}```\n- {bad}\n```\n{good}", "in the whole": f"{whole}{bad}\n\n{good}",
                           "in the whole, wrapped": f"{whole}lüks. **Sözü**\n: \"lüks dursun\"\n\n{good}",
                           "other letters": f"{whole}{bad.replace('Sözü', 'SÖZÜ')}\n\n{good}", "heading after": f"{whole}{good}\n\n### Lüks dursun",
                           "a second word": f"{whole}- lüks, sözü: \"lüks dursun\". Sözü: \"özet gösteren\"",
                           "only a heading": f"### Bir bakışta özet\n\n{good}", "no words of its own": f"### Bir bakışta özet\n> alıntı metin\n{good}"}.items():
            with self.subTest(name):
                self.refused("'## Şekil' bölümü tamam değil", body)
        self.shape(f"{whole}İkinci paragraf da olur.\n\n{good}\n\n* sade ve\n  sakin. Sözü:\n  \"özet gösteren\"")
        self.begin("anlatim")

    def test_a_long_section_is_given_back_and_never_cut(self):
        words = '\n- kısa. Sözü: "özet gösteren"'
        self.refused(f"en çok {LIMIT} harfle yeniden yaz", "x " * LIMIT + words)
        self.shape("x " + "x" * (LIMIT - len(words) - 2) + words)
        self.begin("anlatim")

    def test_the_reader_of_the_angles_reads_the_shape_in_the_same_call(self):
        self.say("akşam bi bakışta görücem")
        self.shape('Akşam açılır, özet durur.\n\n- kısa. Sözü: "özet gösteren"\n- tek bakışta. Sözü: "bi bakışta görücem"\n- Sözü: "akşam"\n- 💎✨. Sözü: "özet"')
        self.begin("anlatim")
        self.reader.assert_called_once()
        sent = json.loads(self.reader.call_args.args[1])
        rows = {row["aci"]: row for row in sent["satirlar"] if row["aci"].startswith("Şekil")}
        self.assertEqual(rows["Şekil, paragraf"]["paragraf"], "Akşam açılır, özet durur.")
        self.assertEqual([rows["Şekil, madde 2"][part] for part in ("tanim", "soz")], ["tek bakışta.", "bi bakışta görücem"])
        self.assertIn("akşam bi bakışta görücem", {row["no"]: row["metin"] for row in sent["mesajlar"]}[rows["Şekil, madde 2"]["mesaj"]])
        self.assertEqual(rows["Şekil, madde 4"]["tanim"], "💎✨.")  # Signs claim something too.
        self.assertEqual(len(rows), 4)  # A quote without a description claims nothing.
        self.begin("anlatim")
        self.reader.assert_called_once()  # The same request is read once.
        self.shape('Akşam açılır, özet hemen durur.\n\n- kısa. Sözü: "özet gösteren"')
        self.begin("anlatim")
        self.assertEqual(self.reader.call_count, 2)

    def test_a_refused_line_of_the_shape_stops_the_telling_until_it_changes(self):
        good, bad = '- kısa. Sözü: "özet gösteren"', '- lüks, altın varaklı. Sözü: "özet"'
        self.reader = self.enterContext(angle_reader(**{"Şekil, madde 1": ("dayanaksiz", "Lüksten söz etmemiş.")}))
        for body in (f"Bir bakışta özet.\n\n{bad}\n{good}", f"Bir bakışta özet olur.\n\n{good}\n{bad}"):  # Its place is no new line.
            self.shape(body)
            with self.assertRaisesRegex(ValueError, r"Şekil, madde \d: tanım bu sözden çıkmıyor \(Lüksten söz etmemiş\)"):
                self.begin("anlatim")
            self.assertNotIn("anlatim", self.record())
        self.reader.assert_called_once()
        self.reader = self.enterContext(angle_reader(**{"Şekil, paragraf": ("dayanaksiz", "Altın demedi.")}))
        self.shape(f'Kullanıcı "altın olsun" dedi.\n\n{good}')
        with self.assertRaisesRegex(ValueError, r"Şekil, paragraf: kullanıcıya söylemediği bir şey atfediliyor \(Altın demedi\)"):
            self.begin("anlatim")
        self.shape(f"Bir bakışta özet.\n\n{good}")
        self.reader = self.enterContext(angle_reader())
        self.begin("anlatim")

    def test_a_telling_does_not_outlive_a_later_refusal_of_its_shape(self):
        self.understood()
        self.reader = self.enterContext(angle_reader(**{"Şekil, madde 1": ("dayanaksiz", "Vazgeçmiş.")}))
        self.say("özet gösteren dedim ama vazgeçtim")
        with self.assertRaisesRegex(ValueError, "Şekil, madde 1: tanım bu sözden"):
            self.begin("anlatim")
        with self.assertRaisesRegex(ValueError, "denetçi kabul etmiş değil"):
            self.init()

    def test_a_telling_the_reader_accepted_before_it_read_the_shape_still_holds(self):
        self.understood()
        record = self.record()
        record["anlatim"]["denetim"] = "eski"
        record["acilar_denetim"]["uygun"] = ["eski"]
        self.record_path().write_text(json.dumps(record), encoding="utf-8")
        self.reader.reset_mock()
        self.assertTrue(self.init())
        self.reader.assert_not_called()

    def test_the_approved_text_is_kept_and_a_changed_one_is_told_again(self):
        body = 'Açınca özet durur.\n\n- kısa. Sözü: "özet gösteren"'
        self.shape(body)
        self.understood()
        self.assertEqual(self.record()["anlatim"]["sekil"], body)
        self.shape(body.replace("durur", "çıkar"))
        with self.assertRaisesRegex(ValueError, "Şekil bölümü geri anlatım onayından sonra değişti.*begin --step anlatim"):
            self.begin("tahmin")
        with self.assertRaisesRegex(ValueError, "Şekil bölümü.*Eksik: anlatim"):
            self.init()
        self.shape(None)
        with self.assertRaisesRegex(ValueError, "hiçbirinde yok"):
            self.init()
        self.shape(body.replace("Açınca özet", "Açınca\nözet"))
        self.begin("tahmin")  # Another line break is the same text.

    def test_a_shape_changed_during_the_telling_restarts_it(self):
        self.begin("anlatim")
        self.shape('Başka bir özet.\n- kısa. Sözü: "özet gösteren"')
        self.say("onaylıyorum")
        with self.assertRaisesRegex(ValueError, "Kararlar bu adım sırasında değişti"):
            self.close("anlatim", "onaylıyorum")

    def test_a_telling_approved_before_the_section_existed_still_installs(self):
        self.understood()
        record = self.record()
        del record["anlatim"]["sekil"]
        self.shape(None)
        for step in ("anlatim", "tahmin"):
            record[step]["ozet"] = decisions_digest([self.decision])
        self.record_path().write_text(json.dumps(record), encoding="utf-8")
        self.assertTrue(self.init())

    def test_a_section_added_to_an_older_telling_is_told_before_it_is_used(self):
        self.understood()
        record = self.record()
        del record["anlatim"]["sekil"]
        self.record_path().write_text(json.dumps(record), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Şekil bölümü.*Eksik: anlatim"):
            self.init()

    def test_the_guide_shows_the_form_the_engine_reads(self):
        guide = Path(project.__file__).with_name("project-understanding.md").read_text(encoding="utf-8")
        example = guide[guide.index("```\n## Şekil\n") + 4:].partition("\n```")[0]
        lines = items(example, "Şekil")[0]
        self.assertEqual(len(lines), 2)
        self.assertTrue(all(QUOTED.fullmatch(line) for line in lines))
        self.assertIn(f"{LIMIT} harfi aşan", guide)


if __name__ == "__main__":
    unittest.main()
