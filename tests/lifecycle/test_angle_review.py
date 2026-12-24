"""Before the telling, an independent reader looks at each angle, the quoted word and the message around it."""
import json
from pathlib import Path
import re
import time
import unittest
from unittest.mock import patch

import project_angle_review as review
from project_angles import ANGLES, CURRENT
from project_runtime import load
from test_project_roles import only_own_tests
from test_project_support import angle_reader
from tests.lifecycle import test_understanding_gate

ANSWER = {"hukumler": []}


@only_own_tests
class AngleReview(test_understanding_gate.UnderstandingGate):
    def reading(self, **refused):
        self.reader = self.enterContext(angle_reader(**refused))

    def refused(self, message, **lines):
        self.decide("Özet göstersin.", **lines)
        with self.assertRaisesRegex(ValueError, message):
            self.begin("anlatim")
        self.assertNotIn("anlatim", self.record())

    def record(self):
        return json.loads(self.record_path().read_text(encoding="utf-8"))

    def record_path(self):
        return next((self.root / "owner-words").glob("*.anlama.json"))

    def sent(self):
        return json.loads(self.reader.call_args.args[1])

    def understood(self):
        self.tell()
        self.guess()
        self.no_example()

    def choose_mode(self, mode):
        """The only way there is before the installation: the refused run keeps the user's choice."""
        with self.assertRaisesRegex(ValueError, "Önce init"):
            self.run_command("run", "--minutes", "5", "--review-mode", mode)
        self.assertEqual(load(self.root, self.repo)["review_mode"], mode)

    def test_the_step_begins_when_every_angle_is_accepted(self):
        self.assertIn("anlatim adımı başladı", self.begin("anlatim"))
        self.reader.assert_called_once()

    def test_an_unrelated_word_or_an_unfounded_description_is_named_with_its_reason(self):
        self.reading(ses=("ilgisiz", "Söz özetten söz ediyor."), uç=("dayanaksiz", "Tanım içi boş."))
        self.refused(r"uç: tanım bu sözden çıkmıyor \(Tanım içi boş\)\. ses: söz bu açı hakkında değil \(Söz özetten söz ediyor\)\."
                     ".*daha ilgili birebir sözünü yaz, yoksa ona sor; tanımı sözün söylediğiyle sınırla")

    def test_a_reason_that_does_not_hold_is_refused(self):
        self.reading(ses=("gecersiz_neden", "Kullanıcı tonu söylemiş."))
        self.refused(r"ses: 'bu işte yok' nedeni bu projede geçersiz \(Kullanıcı tonu söylemiş\)", ses="bu işte yok: metin yok")

    def test_the_reader_sees_each_angle_with_its_word_and_the_whole_newest_message(self):
        chat = self.base / "sohbet"
        chat.mkdir()
        self.say("> Ajan: nasıl konuşsun?\nAbi gibi konuşsun.\nRengi sonra bakarız.")
        self.say("abi gibi konuşsun dedim ya", cwd=chat)
        words = {path.read_text(encoding="utf-8").count("\n## "): path for path in (self.root / "owner-words").glob("*.md")}
        words[1].write_text(re.sub(r"## \d{4}", "## 2020", words[1].read_text(encoding="utf-8")), encoding="utf-8")
        self.decide("Özet göstersin.", ses='Samimi. Sözü: "abi gibi konuşsun"', uç="bu işte yok: İç araç",
                    olgu='Şifre: Gizli123 onda. Sözü: "özet gösteren"')
        self.begin("anlatim", "--conversation", chat)
        sent = self.sent()
        rows = {row["aci"]: row for row in sent["satirlar"]}
        texts = {row["no"]: row["metin"] for row in sent["mesajlar"]}
        self.assertEqual(list(rows), [name for name in ANGLES if name != CURRENT])
        self.assertNotIn(CURRENT, self.reader.call_args.args[1])
        for name, row in rows.items():
            self.assertEqual(row["acinin_anlami"], ANGLES[name])
            if name != "uç":
                self.assertTrue(row["tanim"])
                self.assertIn(row["soz"].lower(), texts[row["mesaj"]].lower())
        self.assertEqual(rows["uç"], {"aci": "uç", "acinin_anlami": ANGLES["uç"], "yok_nedeni": "İç araç"})
        self.assertEqual(texts[rows["ses"]["mesaj"]], "> Ajan: nasıl konuşsun?\nAbi gibi konuşsun.\nRengi sonra bakarız.")
        self.assertEqual(len(texts), 2)  # A message that supports several angles is not repeated.
        self.assertNotIn("Gizli123", self.reader.call_args.args[1])

    def test_the_newest_of_several_messages_in_one_conversation_is_sent(self):
        self.say("özet gösteren ama kısa bir şey")
        self.begin("anlatim")
        self.assertEqual([row["metin"] for row in self.sent()["mesajlar"]], ["özet gösteren ama kısa bir şey"])

    def test_the_same_section_is_read_once_and_a_changed_one_again(self):
        self.understood()
        self.begin("anlatim")
        self.reader.assert_called_once()
        self.decide("Özet göstersin.", ses='Resmi. Sözü: "özet gösteren"')
        self.begin("anlatim")
        self.assertEqual(self.reader.call_count, 2)

    def test_a_refused_section_is_not_read_again_until_it_changes(self):
        self.reading(ses=("ilgisiz", "Başka konu."))
        self.refused("ses: söz bu açı hakkında değil")
        self.refused("ses: söz bu açı hakkında değil")
        self.reader.assert_called_once()
        self.reading()
        self.decide("Özet göstersin.", ses='Resmi. Sözü: "özet gösteren"')
        self.begin("anlatim")
        self.reader.assert_called_once()

    def test_the_installation_opens_no_session_and_asks_for_a_new_telling_without_a_verdict(self):
        self.understood()
        self.reader.reset_mock()
        record = self.record()
        verdicts = record.pop("acilar_denetim")
        self.record_path().write_text(json.dumps(record), encoding="utf-8")
        self.assertIn("denetçi kabul etmiş değil", self.status_note())
        for attempt in (self.init, lambda: self.begin("tahmin")):
            with self.assertRaisesRegex(ValueError, "denetçi kabul etmiş değil; geri anlatım yeniden yapılır.*begin --step anlatim"):
                attempt()
        self.record_path().write_text(json.dumps({**record, "acilar_denetim": dict.fromkeys(verdicts, {"ses": "x"})}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "denetçi kabul etmiş değil"):
            self.init()
        self.record_path().write_text(json.dumps({**record, "acilar_denetim": verdicts}), encoding="utf-8")
        self.assertTrue(self.init())
        self.reader.assert_not_called()

    def test_a_reader_that_fails_or_answers_badly_stops_the_step_and_may_be_asked_again(self):
        whole = [{"aci": name, "hukum": "uygun", "gerekce": ""} for name in ANGLES if name != CURRENT]
        first = lambda **changed: {"hukumler": [{**whole[0], **changed}, *whole[1:]]}
        bad = (ValueError("timed out"), OSError("yok"), {}, ANSWER, {"hukumler": whole[1:]}, {"hukumler": [*whole, whole[0]]},
               {"hukumler": ["x"]}, first(hukum="ilgisiz"), first(hukum="gecersiz_neden", gerekce="x"), first(hukum="belki", gerekce="x"))
        for answer in bad:
            with self.subTest(answer=answer), patch.object(review, "ask", side_effect=[answer]):
                self.refused("denetçi sonuç vermedi.*Adım başlamadı.*Aynı komutu yeniden çalıştır")
                self.assertNotIn("acilar_denetim", self.record())
        self.begin("anlatim")

    def test_words_written_while_the_angles_are_read_do_not_answer_the_telling(self):
        accept = self.reader.side_effect

        def slow(*args):
            self.say("onaylıyorum")
            return accept(*args)
        self.reader.side_effect = slow
        self.begin("anlatim")
        with self.assertRaisesRegex(ValueError, "yazdığı bir mesaj yok"):
            self.close("anlatim", "onaylıyorum")

    def test_the_closed_mode_does_not_skip_the_reader(self):
        self.choose_mode("kapali")
        self.reading(ses=("ilgisiz", "Başka konu."))
        self.refused("ses: söz bu açı hakkında değil")
        self.reader.assert_called_once()
        self.reading()
        self.decide("Özet göstersin.", ses='Resmi. Sözü: "özet gösteren"')
        self.understood()
        self.reader.assert_called_once()
        record = self.record()
        self.record_path().write_text(json.dumps({**record, "acilar_denetim": {}}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "denetçi kabul etmiş değil"):
            self.init("--review-mode", "kapali")
        self.record_path().write_text(json.dumps(record), encoding="utf-8")
        self.assertTrue(self.init("--review-mode", "kapali"))


class ReaderSession(unittest.TestCase):
    def ask(self, claude, codex, limits=None, missing=()):
        """What was asked of whom; `limits` says until when a tool is full once it is looked at."""
        def native(harness):
            if harness in missing:
                raise ValueError("yok")
            return Path(harness)
        with patch.object(review.goal, "native_path", side_effect=native), \
                patch.object(review.usage_limits, "full_until", side_effect=lambda tool, *_: (limits or {}).get(tool, 0)), \
                patch.object(review.assurance, "claude_call", side_effect=[claude]) as self.claude, \
                patch.object(review.assurance, "codex_call", side_effect=[codex]) as self.codex:
            return review.ask(Path("proje"), "VERİ", {"type": "object"})

    def test_claude_reads_without_any_tool(self):
        self.assertEqual(self.ask(ANSWER, None), ANSWER)
        self.codex.assert_not_called()
        self.assertEqual(self.claude.call_args.kwargs, {"timeout": review.SECONDS, "system": review.SYSTEM})  # No project, no tools.

    def test_codex_reads_while_claude_is_full_or_missing(self):
        later = time.time() + 3600
        for options in ({"claude": ValueError("exit 1"), "limits": {"claude": later}}, {"claude": None, "missing": ("claude",)}):
            with self.subTest(options=options):
                self.assertEqual(self.ask(codex=ANSWER, **options), ANSWER)
                self.assertIs(self.codex.call_args.kwargs["tools"], False)
                self.assertEqual(self.codex.call_args.args[1], review.SYSTEM + "\n\nVERİ")

    def test_two_full_subscriptions_are_a_refusal_that_says_when(self):
        later = time.time() + 3600
        with self.assertRaisesRegex(ValueError, r"claude limiti \d\d\.\d\d \d\d:\d\d açılıyor, codex limiti .* açılıyor"):
            self.ask(ValueError("exit 1"), None, {"claude": later, "codex": later})
        self.codex.assert_not_called()

    def test_a_session_that_failed_for_another_reason_is_not_replaced(self):
        with self.assertRaisesRegex(ValueError, "timed out"):
            self.ask(ValueError("timed out"), ANSWER)
        self.codex.assert_not_called()


if __name__ == "__main__":
    unittest.main()
