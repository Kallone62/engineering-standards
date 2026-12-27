"""Before the telling, an independent reader looks at each angle, the quoted word and the message around it."""
import json
from pathlib import Path
import re
import tempfile
import time
import unittest
from unittest.mock import patch

import project_angle_review as review
from project_angles import ANGLES, CURRENT
from project_runtime import load, store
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
                     ".*daha ilgili birebir sözünü bul ve tanımı o sözün söylediğiyle sınırla; böyle bir sözü yoksa ona sor")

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
        shape = [rows.pop(name) for name in ("Şekil, paragraf", "Şekil, madde 1")]  # Read along with the angles.
        self.assertIn(shape[1]["soz"], texts[shape[1]["mesaj"]])
        self.assertEqual(list(rows), [name for name in ANGLES if name != CURRENT])
        self.assertNotIn(CURRENT, self.reader.call_args.args[1])
        for name, row in rows.items():
            self.assertEqual(row["acinin_anlami"], ANGLES[name])
            if name != "uç":
                self.assertTrue(row["tanim"])
                self.assertIn(row["soz"].lower(), texts[row["mesaj"]].lower())
        self.assertEqual(rows["uç"], {"aci": "uç", "acinin_anlami": ANGLES["uç"], "yok_nedeni": "İç araç"})
        self.assertEqual(texts[rows["ses"]["mesaj"]], "> Ajan: nasıl konuşsun?\nAbi gibi konuşsun.\nRengi sonra bakarız.")
        # Said not to apply: everything the owner wrote goes along, in the order of time, each message once.
        self.assertEqual(list(texts.values()), ["abi gibi konuşsun dedim ya", "özet gösteren bir şey yapalım", texts[rows["ses"]["mesaj"]]])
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
        self.decide("Özet göstersin.")
        self.begin("anlatim")  # Both readings are remembered.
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
        self.assertEqual(verdicts, {"uygun": [record["anlatim"]["denetim"]], "ret": {}})
        self.record_path().write_text(json.dumps(record), encoding="utf-8")
        self.assertIn("denetçi kabul etmiş değil", self.status_note())
        for attempt in (self.init, lambda: self.begin("tahmin")):
            with self.assertRaisesRegex(ValueError, "denetçi kabul etmiş değil; geri anlatım yeniden yapılır.*begin --step anlatim"):
                attempt()
        self.record_path().write_text(json.dumps({**record, "acilar_denetim": {"uygun": [], "ret": {"x": "y"}}}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "denetçi kabul etmiş değil"):
            self.init()
        self.record_path().write_text(json.dumps({**record, "acilar_denetim": verdicts}), encoding="utf-8")
        self.assertTrue(self.init())
        self.reader.assert_not_called()

    def test_a_reader_that_fails_or_answers_badly_stops_the_step_and_may_be_asked_again(self):
        whole = [{"aci": name, "hukum": "uygun", "gerekce": ""} for name in ANGLES if name != CURRENT]
        first = lambda **changed: {"hukumler": [{**whole[0], **changed}, *whole[1:]]}
        bad = (ValueError("timed out"), OSError("yok"), {}, ANSWER, {"hukumler": whole[1:]}, {"hukumler": [*whole, whole[0]]},
               {"hukumler": ["x"]}, first(hukum="gecersiz_neden", gerekce="x"), first(hukum="belki", gerekce="x"))
        for answer in bad:
            with self.subTest(answer=answer), patch.object(review, "ask", side_effect=[answer]):
                self.refused("denetçi sonuç vermedi.*Adım başlamadı.*Aynı komutu yeniden çalıştır")
                self.assertNotIn("acilar_denetim", self.record())
        self.begin("anlatim")

    def test_a_refusal_without_a_reason_is_kept_like_any_other(self):
        self.reading(uç=("ilgisiz", " "), ses=("dayanaksiz", "İçi boş."))
        for _ in range(2):
            self.refused(r"uç: söz bu açı hakkında değil \(gerekçe verilmedi\)\. ses: .*İçi boş")
        self.reader.assert_called_once()

    def test_what_the_reader_never_sees_or_would_read_alike_earns_no_new_reading(self):
        other = self.repo / "eski.md"
        other.write_text("Eski.\n", encoding="utf-8")
        same = ({CURRENT: "`kararlar/ürün.md`, `eski.md`"}, {"ses": 'Sade  bir dil... Sözü: "Özet  gösteren."'})
        self.decide("Özet göstersin.", ses='Sade bir dil. Sözü: "özet gösteren"')
        self.begin("anlatim")
        for lines in same:
            self.decide("Özet göstersin.", **{"ses": 'Sade bir dil. Sözü: "özet gösteren"', **lines})
            self.begin("anlatim")
        self.reader.assert_called_once()
        self.reading(uç=("ilgisiz", "Başka konu."))
        self.say("özet gösteren ama uzun")  # The message around the quotes changed, so they are read again.
        for lines in ({}, *same, {"ses": 'Bambaşka bir dil. Sözü: "özet gösteren"'}):  # The refused row itself is the same.
            self.decide("Özet göstersin.", **{"ses": 'Sade bir dil. Sözü: "özet gösteren"', **lines})
            with self.assertRaisesRegex(ValueError, "uç: söz bu açı.*tanımı ve sözü aynı kaldıkça hüküm değişmez"):
                self.begin("anlatim")
        self.reader.assert_called_once()

    def test_a_telling_does_not_outlive_a_later_refusal_of_its_rows(self):
        self.understood()
        self.reading(ses=("dayanaksiz", "Kullanıcı sonra vazgeçmiş."))
        self.say("özet gösteren dedim ama vazgeçtim")
        with self.assertRaisesRegex(ValueError, "ses: tanım bu sözden"):
            self.begin("anlatim")
        with self.assertRaisesRegex(ValueError, "denetçi kabul etmiş değil"):
            self.init()

    def test_an_accepted_section_does_not_make_an_earlier_refusal_forgotten(self):
        self.reading(ses=("ilgisiz", "Başka konu."))
        first = {"ses": 'Sade. Sözü: "özet gösteren"'}
        self.refused("ses: söz bu açı", **first)
        self.reading()
        self.decide("Özet göstersin.", ses='Resmi. Sözü: "özet gösteren"')
        self.begin("anlatim")
        self.decide("Özet göstersin.", **first)
        with self.assertRaisesRegex(ValueError, "ses: söz bu açı.*Başka konu"):
            self.begin("anlatim")
        self.reader.assert_called_once()

    def test_every_word_of_the_owner_is_there_only_when_an_angle_is_said_not_to_apply(self):
        self.say("> Ajan: tonu ne olsun\nresmi konuşsun <pasted_content id=\"1\">yapıştırma</pasted_content id=\"1\">")
        self.say("<pasted_content id=\"2\">yalnız yapıştırma</pasted_content id=\"2\">")
        self.begin("anlatim")
        self.assertEqual([row["metin"] for row in self.sent()["mesajlar"]], ["özet gösteren bir şey yapalım"])
        self.decide("Özet göstersin.", ses="bu işte yok: ton belirsiz")
        self.begin("anlatim")
        self.assertEqual([row["metin"] for row in self.sent()["mesajlar"]], ["özet gösteren bir şey yapalım", "resmi konuşsun"])

    def test_no_raw_key_reaches_the_reader(self):
        self.say("panel şifre: Gizli123 olsun")
        self.decide("Özet göstersin.", olgu='Paneli parola: Gizli456 ile açar. Sözü: "panel şifre: Gizli123 olsun"',
                    ses="bu işte yok: şifre: Gizli789 yeter")
        self.begin("anlatim")
        self.assertNotIn("Gizli", self.reader.call_args.args[1])
        rows = {row["aci"]: row for row in self.sent()["satirlar"]}
        self.assertEqual((rows["olgu"]["soz"], rows["ses"]["yok_nedeni"]), ("panel şifre: [gizli] olsun", "şifre: [gizli] yeter"))

    def test_what_another_start_wrote_during_the_reading_is_kept(self):
        def meanwhile(answer):
            def reading(*args, **options):
                record = self.record()
                verdicts = record.get("acilar_denetim", {"uygun": [], "ret": {}})
                self.record_path().write_text(json.dumps({**record, "konusmalar": [*record["konusmalar"], "başka.md"],
                                              "acilar_denetim": {**verdicts, "ret": {**verdicts["ret"], "başka": "x"}}}), encoding="utf-8")
                return answer(*args, **options)
            return reading
        self.reader.side_effect = meanwhile(self.reader.side_effect)
        self.begin("anlatim")
        record = self.record()
        self.assertIn("başka.md", record["konusmalar"])
        self.assertEqual(record["acilar_denetim"], {"uygun": [record["anlatim"]["denetim"]], "ret": {"başka": "x"}})
        self.reading(ses=("ilgisiz", "Başka konu."))
        self.reader.side_effect = meanwhile(self.reader.side_effect)
        self.refused_again('Resmi. Sözü: "özet gösteren"')
        self.assertEqual((len(self.record()["acilar_denetim"]["ret"]), len(self.record()["acilar_denetim"]["uygun"])), (2, 1))

    def refused_again(self, line):
        self.decide("Özet göstersin.", ses=line)
        with self.assertRaisesRegex(ValueError, "ses: söz bu açı"):
            self.begin("anlatim")

    def test_words_written_while_the_angles_are_read_do_not_answer_the_telling(self):
        accept = self.reader.side_effect

        def slow(*args, **options):
            self.say("onaylıyorum")
            return accept(*args, **options)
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
        self.record_path().write_text(json.dumps({**record, "acilar_denetim": {"uygun": [], "ret": {}}}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "denetçi kabul etmiş değil"):
            self.init("--review-mode", "kapali")
        self.record_path().write_text(json.dumps(record), encoding="utf-8")
        self.assertTrue(self.init("--review-mode", "kapali"))


class ReaderSession(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.repo = self.root / "proje"
        self.repo.mkdir()
        self.enterContext(patch.object(review.life, "ROOT", self.root))
        self.paper = self.repo / "karar.md"
        self.paper.write_text("Acme için site\n", encoding="utf-8")
        self.customers("başka firma")

    def customers(self, text):
        (self.root / "customer-projects.txt").write_text(text, encoding="utf-8")

    def test_a_private_projects_words_never_reach_antigravity(self):
        def closed(reason, **options):
            with self.assertRaisesRegex(review.AllClosed, "antigravity kullanılmadı: " + reason):
                self.ask(None, None, missing={"claude": OSError("yok"), "codex": OSError("yok")}, agy=ANSWER, **options)
            self.agy.assert_not_called()
        for name in ("acme", "proje", "veri"):  # In a decision, in the folder's name, in what would be sent.
            with self.subTest(name):
                self.customers("başka firma\n" + name)
                closed("müşteri projesi")
        self.customers("başka firma")
        store(self.root, self.repo, {**load(self.root, self.repo), "workers": False})
        closed("--no-workers")
        store(self.root, self.repo, {**load(self.root, self.repo), "workers": None})
        closed("karar kaydı okunamadı", files=None)  # Who the project is for cannot be told.
        (self.root / "customer-projects.txt").unlink()
        closed("müşteri listesi yok")
        with self.assertRaisesRegex(ValueError, "son hata"):  # Nor when the others only failed.
            self.ask(ValueError("ilk"), ValueError("son hata"), agy=ANSWER)
        self.agy.assert_not_called()

    def ask(self, claude, codex, limits=None, missing=None, agy=None, **options):
        """What was asked of whom; `limits` says until when a tool is full once it is looked at."""
        def native(harness):
            if harness in (missing or {}) or (harness == "antigravity" and agy is None):
                raise (missing or {}).get(harness) or ValueError("yok")
            return Path(harness)
        def full(tool, repo, since):
            reset, seen = (limits or {}).get(tool, (0, 0))
            return reset if seen >= since else 0  # Like the real one: an older refusal is no evidence.
        with patch.object(review.goal, "native_path", side_effect=native), \
                patch.object(review.usage_limits, "full_until", side_effect=full), \
                patch.object(review.assurance, "claude_call", side_effect=[claude]) as self.claude, \
                patch.object(review.assurance, "agy_call", side_effect=[agy]) as self.agy, \
                patch.object(review.assurance, "codex_call", side_effect=[codex]) as self.codex:
            return review.ask(self.repo, "VERİ", {"type": "object"}, **{"files": [self.paper], **options})

    def test_claude_reads_without_any_tool(self):
        self.assertEqual(self.ask(ANSWER, None), ANSWER)
        self.codex.assert_not_called()
        self.assertEqual(self.claude.call_args.kwargs, {"timeout": review.SECONDS, "system": review.SYSTEM})  # No project, no tools.

    def test_codex_reads_while_claude_is_full_or_missing(self):
        now = time.time() + 1
        for options in ({"claude": ValueError("exit 1"), "limits": {"claude": (now + 3600, now)}},
                        {"claude": OSError("exit 1"), "limits": {"claude": (now + 3600, now)}},
                        {"claude": None, "missing": {"claude": ValueError("yok")}}, {"claude": None, "missing": {"claude": OSError("yok")}}):
            with self.subTest(options=options):
                self.assertEqual(self.ask(codex=ANSWER, **options), ANSWER)
                self.assertIs(self.codex.call_args.kwargs["tools"], False)
                self.assertEqual(self.codex.call_args.args[1], review.SYSTEM + "\n\nVERİ")

    def test_another_question_reaches_either_tool_in_place_of_this_one(self):
        self.ask(ANSWER, None, system="BAŞKA SORU")
        self.assertEqual(self.claude.call_args.kwargs["system"], "BAŞKA SORU")
        self.ask(None, ANSWER, missing={"claude": OSError("yok")}, system="BAŞKA SORU")
        self.assertEqual(self.codex.call_args.args[1], "BAŞKA SORU\n\nVERİ")

    def test_a_refusal_names_the_tool_that_opens_first(self):
        now = time.time() + 1
        for limits, missing, opens in (({"claude": (now + 3600, now), "codex": (now + 60, now)}, None, (now + 60, "codex")),
                                       ({"claude": (now + 3600, now)}, {"codex": OSError("yok")}, (now + 3600, "claude")),
                                       (None, {"claude": OSError("yok"), "codex": OSError("yok")}, None)):
            with self.subTest(opens=opens), self.assertRaises(review.AllClosed) as caught:
                self.ask(ValueError("exit 1"), None, limits, missing)
            self.assertEqual(caught.exception.opens, opens)

    def test_two_full_subscriptions_are_a_refusal_that_says_when(self):
        now = time.time() + 1
        with self.assertRaisesRegex(ValueError, r"claude limiti \d\d\.\d\d \d\d:\d\d açılıyor, codex limiti .* açılıyor"):
            self.ask(ValueError("exit 1"), None, {"claude": (now + 3600, now), "codex": (now + 3600, now)})
        self.codex.assert_not_called()

    def test_a_session_that_failed_for_another_reason_gives_way_to_the_next(self):
        earlier = {"claude": (time.time() + 3600, time.time() - 60)}  # Refused before this session, not in it.
        for error, limits in ((ValueError("exit 1"), None), (OSError("exit 1"), None), (review.TimedOut("timed out"), None),
                              (ValueError("exit 1"), earlier)):
            with self.subTest(error=error, limits=limits):
                self.assertEqual(self.ask(error, ANSWER, limits), ANSWER)
                self.agy.assert_not_called()

    def test_antigravity_reads_last_without_a_folder_and_not_while_it_is_full(self):
        now = time.time() + 1
        for options in ({"claude": ValueError("x"), "codex": ValueError("x")}, {"claude": ValueError("x"), "codex": None, "missing": {"codex": OSError("yok")}},
                        {"claude": ValueError("x"), "codex": None, "limits": {"claude": (now + 9, now), "codex": (now + 9, now)}}):
            with self.subTest(options=options):
                self.assertEqual(self.ask(agy=ANSWER, **options), ANSWER)
                self.assertEqual(self.agy.call_args.kwargs, {"timeout": review.SECONDS, "system": review.SYSTEM})
        with self.assertRaisesRegex(review.AllClosed, "antigravity limiti"):
            self.ask(None, None, {"antigravity": (now + 9, now)}, {"claude": OSError("yok"), "codex": OSError("yok")}, agy=ANSWER)
        self.agy.assert_not_called()

    def test_a_broken_tool_does_not_end_the_wait_for_a_full_one(self):
        now = time.time() + 1
        limits = {"claude": (now + 3600, now), "codex": (now + 60, now)}
        with self.assertRaisesRegex(review.AllClosed, "antigravity sonuç vermedi .giriş yok") as caught:
            self.ask(ValueError("x"), None, limits, agy=ValueError("giriş yok"))
        self.assertEqual(caught.exception.opens, (now + 60, "codex"))
        with self.assertRaises(review.TimedOut):
            self.ask(ValueError("x"), None, limits, agy=review.TimedOut("kesildi"))

    def test_when_every_tool_fails_the_failure_is_said_and_a_cut_reading_first(self):
        with self.assertRaisesRegex(ValueError, "son"):
            self.ask(ValueError("ilk"), ValueError("orta"), agy=ValueError("son"))
        with self.assertRaises(review.TimedOut):
            self.ask(review.TimedOut("kesildi"), ValueError("orta"), agy=ValueError("son"))


if __name__ == "__main__":
    unittest.main()
