"""When a planning turn is finished, an independent reader looks for the owner's words that reached no job."""
import contextlib
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
import shlex
import subprocess
import time
import unittest
from unittest.mock import patch

import goal
import lifecycle as life
import project
import project_angle_review
import project_day
import project_escalation
import project_inputs
from project_plan import QUEUE, digest_as, queue_rows, registry, sha_file
import project_policy
import project_repairs
import project_shape
import project_runtime
from project_runtime import load
import project_words_review as review
import project_workers
from review_session import TimedOut
import test_plan_files as plain
import test_project_policy as policy
from test_project_roles import only_own_tests

CARRIED = {"soz": "Tek dükkân.", "belge": "kararlar/urun.md", "dayanak": "Tek sayfa, çünkü sunucu gerekmiyor.", "tasiyan": "proje/PLAN.md"}
LOST = {"soz": "Hesap açılmaz.", "belge": "kararlar/urun.md", "dayanak": "Hiçbir iş dosyası hesaptan söz etmiyor.", "tasiyan": review.NONE}


def answer(*rows):
    return {"sozler": [CARRIED, *rows]}


@only_own_tests
class Reading(plain.PlainPlan):
    def setUp(self):
        super().setUp()
        self.state = {}
        self.reading(answer())

    def reading(self, *answers):
        self.reader = self.enterContext(patch.object(project_angle_review, "ask", side_effect=[*answers]))

    def lost(self):
        with redirect_stdout(StringIO()):
            return review.lost_words(self.repo, self.state)

    def decide(self, text):
        self.write("kararlar/urun.md", text)
        record = registry(self.repo)
        record["kararlar"][0]["sha256"] = sha_file(self.repo / "kararlar/urun.md")
        (self.repo / QUEUE).write_text(json.dumps(record), encoding="utf-8")

    def sent(self):
        return json.loads(self.reader.call_args.args[1])

    def test_every_word_that_some_place_carries_is_accepted_after_one_reading(self):
        self.write("proje/sorular/renk.md", "---\nisler: 02_rapor\n---\nHangi renk?\n- mavi: sakin\n- kara: koyu\n")
        places = ["proje/isler/01_prototip.md", "proje/isler/02_rapor.md", "proje/sorular/renk.md", "proje/PLAN.md"]
        self.reading(answer(*({**LOST, "tasiyan": name} for name in places)))
        self.assertEqual(self.lost(), [])
        self.assertEqual(self.lost(), [])
        self.reader.assert_called_once()
        repo, _, schema, system = self.reader.call_args.args
        row = schema["properties"]["sozler"]["items"]
        self.assertEqual((repo, system), (self.repo, review.SYSTEM))
        self.assertEqual(row["properties"]["tasiyan"]["enum"], [*places, review.NONE])
        self.assertEqual(row["required"], ["soz", "belge", "dayanak", "tasiyan"])

    def test_the_reader_sees_the_whole_decisions_the_plan_the_jobs_and_the_questions(self):
        self.write("proje/PLAN.md", "İlk söz.\n" + plain.PLAN + "## Durum\nHazır.\n## Bölme\nİkinci neden.\n### Durum\nalt başlık\n")
        self.write("proje/sorular/renk.md", "---\nisler: 02_rapor\n---\nHangi renk?\n- mavi: sakin\n- kara: koyu\n")
        self.lost()
        sent = self.sent()
        self.assertEqual(sent["karar_belgeleri"], [{"belge": "kararlar/urun.md", "metin": plain.DECISIONS}])
        self.assertEqual(sent["PLAN.md"], "İlk söz.\n" + plain.PLAN + "## Bölme\nİkinci neden.\n### Durum\nalt başlık")
        self.assertEqual([row["dosya"] for row in sent["isler"]], ["proje/isler/01_prototip.md", "proje/isler/02_rapor.md"])
        self.assertIn("Giriş ekranı istenmiyor.", sent["isler"][0]["metin"])
        self.assertEqual(sent["isler"][0]["alanlar"]["kararlar"], "kararlar/urun.md")
        self.assertIn("Hangi renk?", sent["sorular"][0]["metin"])

    def test_no_raw_key_reaches_the_reader_from_any_paper(self):
        self.decide(plain.DECISIONS + "Panel şifre: Gizli1 olsun.\n")
        self.write("proje/PLAN.md", plain.PLAN.replace("Tek sayfa", "şifre: Gizli2 Tek sayfa") + "## şifre: Gizli3\nx\n")
        self.write("proje/isler/02_rapor.md", plain.SECOND.replace("zorluk: kolay", "zorluk: kolay\nşifre: Gizli4") + "- şifre: Gizli5\n")
        self.write("proje/sorular/renk.md", "---\nisler: 02_rapor\nnot: token=Gizli6\ntoken: Gizli8\n---\nşifre: Gizli7\n- mavi: sakin\n- kara: koyu\n")
        self.lost()
        self.assertNotIn("Gizli", self.reader.call_args.args[1])
        self.assertEqual(self.reader.call_args.args[1].count("[gizli]"), 8)

    def test_a_lost_word_is_told_with_its_document_and_the_reason(self):
        self.reading(answer(LOST, {**LOST, "soz": "Tek\ndükkân", "belge": "yanlış.md"}))
        found = [{"soz": "Hesap açılmaz.", "belge": "kararlar/urun.md", "neden": LOST["dayanak"]},
                 {"soz": "Tek dükkân", "belge": "kararlar/urun.md", "neden": LOST["dayanak"]}]
        self.assertEqual(self.lost(), found)
        self.assertEqual(self.lost(), found)
        self.reader.assert_called_once()  # The same plan is not read again.

    def test_what_the_reader_cannot_tell_apart_is_told_and_refuses_nothing(self):
        self.reading({**answer(), review.UNCLEAR: ["Koyu ve sakin dursun"]})
        said = StringIO()
        with redirect_stdout(said):
            self.assertEqual(review.lost_words(self.repo, self.state), [])
        self.assertIn("- Koyu ve sakin dursun", said.getvalue())
        self.assertEqual(self.state["soz_denetimi"][review.UNCLEAR], ["Koyu ve sakin dursun"])
        self.assertIn(review.UNCLEAR, self.reader.call_args.args[2]["required"])
        with patch.object(project_runtime, "path_in", return_value=self.repo / "yok"):
            shown = project_runtime.snapshot(self.repo, {**load(self.repo / "kok", self.repo), "soz_denetimi": self.state["soz_denetimi"]})
        self.assertEqual(shown["ayirt_edilemeyen_sozler"], ["Koyu ve sakin dursun"])
        for bad in (None, "metin", 7, [1, None], {"a": 1}):  # It only informs: a bad one stops nothing.
            self.state.clear()
            self.reading({**answer(), review.UNCLEAR: bad})
            self.assertEqual((self.lost(), self.state["soz_denetimi"][review.UNCLEAR]), ([], []))
        self.two_papers()  # Read one by one, what every reading could not tell apart is kept.
        self.reading(TimedOut("timed out"), {**answer(), review.UNCLEAR: ["a"]}, {"sozler": [], review.UNCLEAR: ["b"]})
        self.assertEqual(self.lost(), [])
        self.assertEqual(self.state["soz_denetimi"][review.UNCLEAR], ["a", "b"])

    def test_line_ends_spacing_and_marks_do_not_make_a_quote_false(self):
        self.decide(plain.DECISIONS + "> Akşam **kasayı**\r\n>  kapatırken\n> özet İSTİYORUM, tek satır.\n")
        self.reading(answer({**LOST, "soz": "akşam kasayı kapatırken\nözet istiyorum,  tek satır"}))
        self.assertEqual(self.lost()[0]["soz"], "akşam kasayı kapatırken özet istiyorum, tek satır")
        self.reader.assert_called_once()

    def test_a_lost_word_that_was_not_quoted_exactly_is_asked_for_once_more(self):
        loose = [{**LOST, "soz": "Hesap açılmasın."}, {**LOST, "soz": "Emoji olmasın"}]
        self.reading(answer(loose[0], LOST, loose[1]), {"alintilar": [{"no": 2, "soz": "Emoji yok."}, {"no": 1, "soz": "Hesap açılmaz."}]})
        self.assertEqual([row["soz"] for row in self.lost()], ["Hesap açılmaz.", "Hesap açılmaz.", "Emoji yok."])
        _, prompt, schema, system = self.reader.call_args.args
        self.assertEqual((schema, system), (review.COPIES, review.COPY))
        self.assertEqual([(row["no"], row["soz"]) for row in json.loads(prompt)["alintilar"]], [(1, "Hesap açılmasın."), (2, "Emoji olmasın")])

    def test_a_word_that_is_in_no_decision_even_then_accepts_nothing_and_keeps_no_verdict(self):
        for quote, copies in (("Yazdırma düğmesi olsun.", [{"no": 1, "soz": "Yazdırma düğmesi  olsun."}]), ("Yazdırma düğmesi olsun.", []),
                              ("Hesap açıl", [{"no": 1, "soz": "**…**"}]), ("Hesap açıl", [{"no": 0, "soz": "Hesap açılmaz."}, {"no": 2, "soz": "x"}])):
            with self.subTest(quote=quote, copies=copies):
                self.reading(answer(LOST, {**LOST, "soz": quote}), {"alintilar": copies})
                said = " ".join((copies[0]["soz"] if copies and copies[0]["no"] == 1 else quote).split())
                with self.assertRaises(ValueError) as caught:
                    self.lost()
                self.assertIn(f'karar belgelerinde birebir bulunamadı: "{said}"', str(caught.exception))
                self.assertEqual((self.state, self.reader.call_count), ({}, 2))

    def two_papers(self):
        self.write("kararlar/ek.md", "# Ek\nEmoji yok.\n")
        record = registry(self.repo)
        record["kararlar"].append({"path": "kararlar/ek.md", "sha256": sha_file(self.repo / "kararlar/ek.md"), "source": None})
        (self.repo / QUEUE).write_text(json.dumps(record), encoding="utf-8")

    def test_what_takes_too_long_together_is_read_one_document_at_a_time(self):
        self.two_papers()
        self.reading(TimedOut("timed out"), {"sozler": [LOST]}, {"sozler": []})  # A document alone may hold no word of the owner.
        self.assertEqual([row["soz"] for row in self.lost()], ["Hesap açılmaz."])
        whole, *parts = [json.loads(call.args[1]) for call in self.reader.call_args_list]
        self.assertEqual([[paper["belge"] for paper in part["karar_belgeleri"]] for part in parts], [["kararlar/urun.md"], ["kararlar/ek.md"]])
        for part in parts:
            self.assertEqual({**part, "karar_belgeleri": 0}, {**whole, "karar_belgeleri": 0})
        self.lost()
        self.assertEqual(self.reader.call_count, 3)
        self.state.clear()
        self.reading(TimedOut("timed out"), answer(LOST), {"sozler": [{**LOST, "soz": "Emoji yok.", "belge": "kararlar/ek.md"}]})
        self.assertEqual([(row["soz"], row["belge"]) for row in self.lost()],
                         [("Hesap açılmaz.", "kararlar/urun.md"), ("Emoji yok.", "kararlar/ek.md")])
        self.state.clear()
        self.reading(TimedOut("timed out"), {"sozler": []}, {"sozler": []})
        with self.assertRaisesRegex(ValueError, "tek bir sözünü göstermiyor"):
            self.lost()

    def test_a_document_that_takes_too_long_alone_is_named(self):
        self.two_papers()
        self.reading(TimedOut("timed out"), answer(LOST), TimedOut("timed out"))
        with self.assertRaisesRegex(ValueError, "kararlar/ek.md tek başına da 300 saniyede okunamadı"):
            self.lost()
        self.assertEqual(self.state, {})

    def test_a_bad_answer_is_no_verdict(self):
        for bad in ({}, {"sozler": "x"}, {"sozler": []}, {"sozler": ["x"]}, {"sozler": [{"soz": "Hesap açılmaz."}]},
                    answer({**LOST, "dayanak": " "}), answer({**LOST, "tasiyan": "proje/isler/99.md"})):
            with self.subTest(bad=bad):
                self.reading(bad)
                with self.assertRaises((ValueError, TypeError, KeyError)):
                    self.lost()
                self.assertEqual(self.state, {})

    def test_only_what_the_reader_is_shown_or_asked_earns_a_new_reading(self):
        self.reading(*[answer()] * 4)
        self.lost()
        self.write("proje/isler/01_prototip.md", plain.FIRST.replace("zorluk: zor", "zorluk: zor\nyanit: devam"))
        self.write("proje/PLAN.md", plain.PLAN + "## Durum\nHazır.\n")
        self.lost()
        self.reader.assert_called_once()
        self.write("proje/isler/02_rapor.md", plain.SECOND + "- Bir madde daha.\n")
        self.lost()
        self.assertEqual(self.reader.call_count, 2)
        self.decide(plain.DECISIONS + "Rapor yazdırılsın.\n")
        self.lost()
        self.assertEqual(self.reader.call_count, 3)
        with patch.object(review, "SYSTEM", "Yeni soru."):
            self.lost()
        self.assertEqual(self.reader.call_count, 4)

    def test_records_written_by_hand_are_not_read(self):
        plan = self.repo / "proje/PLAN.md"
        plan.unlink()  # Job files alone are no plan of this format.
        self.assertEqual(review.words_reached(self.repo, self.repo, self.state, {}, None), (True, 0))
        plan.write_text(plain.PLAN, encoding="utf-8")
        for name in ("01_prototip", "02_rapor"):
            (self.repo / f"proje/isler/{name}.md").unlink()
        self.assertEqual(review.words_reached(self.repo, self.repo, self.state, {}, None), (True, 0))
        self.reader.assert_not_called()
        self.state["soz_denetimi"] = {"girdi": "x", "ulasmayan": []}  # A project that was read once cannot leave by losing its files.
        (self.repo / "proje/PLAN.md").unlink()
        with self.assertRaisesRegex(ValueError, "sonuç vermedi: Eksik proje dosyası: proje/PLAN.md"):
            review.words_reached(self.repo, self.repo, self.state, {}, None)

    def test_a_word_left_out_in_free_text_does_not_take_its_document_along(self):
        self.write("proje/PLAN.md", plain.PLAN + "## Kapsam dışı\nTek kişi kullanıyor.\n- \"Hesap açılmaz.\" bir iş istemiyor.\n- `Hesap`: açılmaz\n")
        plain.plan_files.compile_plan(self.repo)
        self.assertEqual(registry(self.repo)["kapsam_disi"], {})

    def test_whose_word_it_is_reaches_every_maker_as_the_orchestrator_wrote_it(self):
        said = "Kullanıcı: \"tek satır olsun, uzatma\".\nAjanın çıkarımı, onun sözü değil: tutarlar sağa yaslı."
        self.write("proje/isler/02_rapor.md", plain.SECOND.replace("Oku: `kasa.js`.", said))
        plain.plan_files.compile_plan(self.repo)
        row = queue_rows(self.repo)[0]["02_rapor"]
        told = project_repairs.definition(self.repo, row, registry(self.repo)["kayitlar"])["constraints"]
        contract = next(text for text in told if text.startswith("İş sözleşmesi"))
        self.assertEqual(contract.partition(":\n")[2], said)
        self.assertIn("Sözleşme:\n" + said + "\n", project_workers.task_text(self.repo, row, "kayit.md"))


@only_own_tests
class PlanningTurn(policy.ProjectApprovals):
    """The engine reads the plan after the planner's session is closed, and gives a lost word back to the planner."""

    def setUp(self):
        super().setUp()
        self.turns = []
        # These planners write whole documents to see what happens to their texts; the shape has its tests in test_project_versions.
        self.enterContext(patch.object(project_shape, "rewritten", return_value=None))

    def lost(self):
        return {"sozler": [{"soz": "Ürün özet göstersin.", "belge": policy.fixtures.DECISION, "dayanak": "Özet hiçbir işte yok.",
                            "tasiyan": review.NONE}]}

    def answers(self, *answers):
        self.words.side_effect = [*answers]

    def attempt(self, root, repo, native, deadline):
        """The planner rewrites its plan in every turn; its own command opens no reader."""
        self.turns.append("plan" if self.is_setup_attempt(native) else "iş")
        if not self.is_setup_attempt(native):
            return self.receipt(native)
        self.told = json.dumps(native["history"], ensure_ascii=False)
        self.last = native["history"][-1] if native["history"] else None
        before = self.words.call_count
        self.planned(root, repo, native, deadline)
        path = repo / "proje/PLAN.md"
        path.write_text(path.read_text(encoding="utf-8").replace("Tek sayfa", f"{len(self.turns)}. deneme: tek sayfa"), encoding="utf-8")
        with redirect_stdout(StringIO()):
            self.assertEqual(project.execute(root, repo, project.parser().parse_args(["plan"]), time.monotonic()), 0)
        self.assertEqual(self.words.call_count, before)
        return self.receipt(native)

    def start(self, *command):
        return (self.command(*command, attempt=self.attempt) if command else self.init_command(attempt=self.attempt))[0]

    def reason(self):
        return load(self.root, self.repo)["last"]["reason"]

    def test_a_lost_word_goes_back_to_the_planner_as_evidence_before_any_job(self):
        self.answers(self.lost(), self.words.return_value)
        self.assertEqual(self.start(), "ready")
        self.assertEqual(self.turns, ["plan", "plan", "iş", "iş"])
        self.assertIn('\\"Ürün özet göstersin.\\" (' + policy.fixtures.DECISION + "): Özet hiçbir işte yok.", self.told)
        self.assertIn("'Kapsam dışı' bölümünde söyle", self.told)
        said = self.last["failures"][-1]
        self.assertEqual((self.last["status"], self.last["results"]["traceability"], self.last["goal_evidence"]["traceability"]),
                         ("unverified", "fail", said))

    def test_a_plan_that_keeps_losing_words_stops_for_the_owner_and_can_go_on(self):
        self.words.side_effect = lambda *args: self.lost()
        self.assertEqual(self.start(), "blocked")
        self.assertEqual(self.turns, ["plan"] * 3)
        self.assertRegex(self.reason(), "Plan 3 turda düzelmedi.*(?s:.*)Ürün özet göstersin")
        job = load(self.root, self.repo)["jobs"]["@kurulum"]
        self.assertEqual(job["status"], "stalled")
        self.assertIn("Ürün özet göstersin", job["reason"])
        self.answers(self.words.return_value)
        self.assertEqual(self.start("run"), "ready")
        self.assertEqual(self.turns[3:], ["plan", "iş", "iş"])

    def test_a_reader_that_fails_keeps_the_finished_plan_and_only_the_reading_is_repeated(self):
        for number, bad in enumerate((ValueError("timed out"), OSError("yok"), {}, project_angle_review.AllClosed(["claude kurulu değil"], None))):
            self.answers(bad)
            self.assertEqual(self.start() if not number else self.start("run"), "blocked")
            self.assertRegex(self.reason(), "bağımsız denetçi (sonuç vermedi|açılamadı)")
            self.assertEqual(self.turns, ["plan"])
        self.answers(self.words.return_value)
        self.assertEqual(self.start("run"), "ready")
        self.assertEqual(self.turns, ["plan", "iş", "iş"])

    def unread(self, *command):
        """A reader that never comes back; the owner speaks up instead of waiting for it."""
        self.answers(*[TimedOut("timed out")] * 2)
        self.assertEqual(self.start(*command), "blocked")
        self.assertRegex(self.reason(), "tek başına da.*project.py revise --feedback-text")

    def test_the_owner_changes_a_first_plan_that_nobody_could_read(self):
        self.unread()
        self.assertEqual(self.start("run"), "blocked")  # The answers ran out: only the reading was tried again.
        self.assertEqual(self.turns, ["plan"])
        self.answers(self.words.return_value)
        heard, real = [], project_day.looks

        def looks(rows, asked, state):
            heard.append(state["setup"].get("kullanici_sozu"))
            return real(rows, asked, state)
        with patch.object(project_day, "looks", side_effect=looks):
            self.assertEqual(self.start("revise", "--feedback-text", "Kısa olsun."), "ready")
        self.assertEqual(heard, [True])  # From now on the turn follows their words.
        self.assertEqual(self.turns, ["plan", "plan", "iş", "iş"])
        feedback = registry(self.repo)["kararlar"][-1]["path"]
        self.assertIn(f"kullanıcı yeni söz ekledi: {feedback} dosyasını oku", self.told)
        self.assertIn("Kısa olsun.", str(self.words.call_args.args[1]["karar_belgeleri"]))  # The changed plan is read all the same.

    def test_the_owner_changes_a_revision_that_nobody_could_read_and_a_plan_that_keeps_losing_words(self):
        self.assertEqual(self.start(), "ready")
        self.unread("revise", "--feedback-text", "Kısa olsun.")
        self.turns.clear()
        self.words.side_effect = lambda *args: self.lost()
        self.assertEqual(self.start("revise", "--feedback", self.write("geri.md", "Uzun olsun.\n")), "blocked")
        self.assertEqual(self.turns, ["plan"] * 3)
        self.answers(self.lost(), self.lost(), self.words.return_value)  # The owner's words give the planner all its turns again.
        self.assertEqual(self.start("revise", "--feedback", self.write("geri.md", "Tek satır olsun.\n")), "ready")
        self.assertEqual(self.turns[3:], ["plan"] * 3 + ["iş"] * 2)

    def reacted(self, *command, text="# Özet\r\n\"Kısa olsun.\"\r\n", feedback="Kısa olsun.", also=lambda: None, after=lambda: None):
        """A revision whose planner writes the owner's reaction into the decision, as its instructions say.

        also is what it does besides, before its plan command; after is what happens before the reviewer looks."""
        self.evidence = []

        def attempt(root, repo, native, deadline):
            if self.is_setup_attempt(native):
                self.definition = native["spec"]
                if text is not None:
                    self.decision.write_bytes(text.encode())
                also()
            result = self.attempt(root, repo, native, deadline)
            if self.is_setup_attempt(native):
                after()
                self.evidence.append(project.setup_review_evidence(root, repo, native))
            return result
        return self.command(*(command or ("revise", "--feedback-text", feedback)), attempt=attempt)[0]

    def test_a_reaction_enters_the_decisions_and_what_they_said_before_stays_in_the_archive(self):
        self.assertEqual(self.start(), "ready")
        before, name = self.decision.read_bytes(), policy.fixtures.DECISION
        self.turns.clear()
        self.assertEqual(self.reacted(), "ready")
        self.assertEqual(self.turns[0], "plan")
        [kept] = (self.repo / project_inputs.ARCHIVE).iterdir()
        self.assertRegex(kept.name, r"^\d{4}-\d\d-\d\d-[0-9a-f]{8}-" + self.decision.name + "$")
        self.assertEqual(kept.read_bytes(), before)
        self.assertEqual(self.evidence[0]["previous_decisions"], {name: [{"arsiv": kept.relative_to(self.repo).as_posix(), "zaman": "tur başında"}]})
        self.assertIn("ham geri bildirim dosyasının kendisi ve aynı turda sonraki bir geri bildirimin geçersiz kıldığı söz sayılmadan, bir karar belgesine onun sözleriyle girdi mi?", self.definition["constraints"][1])
        criterion = self.definition["acceptance_criteria"][project_inputs.FEEDBACK_CRITERION]
        for part in ("project_setup.feedback bu turda gelen bütün", "dosyasının kendisi sayılmaz", "önceki hâllerinin", "'kullanıcı verdi' hâl", "kendi başlığı altında", "belgenin tamamını gösteren"):
            self.assertIn(part, criterion)
        rows = {row["path"]: row["sha256"] for row in registry(self.repo)["kararlar"]}
        self.assertEqual((len(rows), rows[name]), (2, sha_file(self.decision)))  # The raw feedback stays a decision of its own.
        self.assertIn('\\"Kısa olsun.\\"', json.dumps(self.words.call_args.args[1]["karar_belgeleri"], ensure_ascii=False))
        self.assertEqual(self.start("run"), "ready")  # The new text is what later runs are compared with.
        second = self.decision.read_bytes()
        self.assertEqual(self.reacted(text="# Özet\n\"Uzun olsun.\"\n", feedback="Uzun olsun."), "ready")
        self.assertEqual({path.read_bytes() for path in (self.repo / project_inputs.ARCHIVE).iterdir()}, {before, second})

    def test_only_a_reaction_opens_the_decisions_to_the_planner(self):
        self.assertEqual(self.start(), "ready")
        self.decision.write_text("Elle değişti.\n", encoding="utf-8")
        self.assertEqual(self.start("run"), "blocked")
        self.assertRegex(self.reason(), "revise gerekir")
        # The owner corrected the decision in place: there is nothing to copy, and the planner may not write.
        self.assertNotEqual(self.reacted("revise", "--feedback", self.decision), "ready")
        self.assertNotIn(project_inputs.FEEDBACK_CRITERION, self.definition["acceptance_criteria"])
        self.assertFalse((self.repo / project_inputs.ARCHIVE).exists())

    def test_a_second_reaction_before_the_plan_is_read_keeps_the_text_the_turn_began_with(self):
        self.assertEqual(self.start(), "ready")
        before = self.decision.read_bytes()
        self.answers(*[TimedOut("timed out")] * 3)
        self.assertEqual(self.reacted(), "blocked")
        self.answers(self.words.return_value)
        self.assertEqual(self.reacted(text="# Özet\n\"Tek satır olsun.\"\n", feedback="Tek satır olsun."), "ready")
        self.assertIn("yeni sözleri karar belgesine de ekle", self.told)
        self.assertEqual(self.archive(), {before, "# Özet\r\n\"Kısa olsun.\"\r\n".encode()})
        # Its criterion was written with the first reaction; the evidence names both.
        self.assertEqual(self.evidence[-1]["feedback"], [row["path"] for row in registry(self.repo)["kararlar"][1:]])
        self.assertEqual(len(self.evidence[-1]["feedback"]), 2)

    def archive(self):
        folder = self.repo / project_inputs.ARCHIVE
        return {path.read_bytes() for path in folder.iterdir()} if folder.is_dir() else set()

    def raw(self, number=-1):
        return self.repo / registry(self.repo)["kararlar"][number]["path"]

    def test_the_planner_cannot_change_the_owners_raw_feedback(self):
        self.assertEqual(self.start(), "ready")
        outside = self.write("geri.md", "Mavi olmasın.\n")
        self.assertEqual(self.reacted("revise", "--feedback", outside), "ready")
        for number in (-1, 1):  # The feedback of this turn, and that of an earlier one in a folder of the owner's own.
            with self.subTest(number=number):
                said = []

                def forge():
                    said.append((self.raw(number), self.raw(number).read_bytes()))
                    self.raw(number).write_text("Uzun olsun.\n", encoding="utf-8")
                self.assertEqual(self.reacted(*(("run",) if number == 1 else ("revise", "--feedback-text", "Kısa olsun.")), also=forge), "blocked")
                self.assertRegex(self.reason(), "Kararlar değişti: .* kullanıcının ham sözüdür")
                path, original = said.pop()
                self.assertIn(original, self.archive())
                path.write_bytes(original)

                def forge_the_registry_too():
                    """After the plan, with the digest renewed by hand."""
                    forge()
                    record = registry(self.repo)
                    for row in record["kararlar"]:
                        row["sha256"] = sha_file(self.repo / row["path"])
                    (self.repo / QUEUE).write_text(json.dumps(record), encoding="utf-8")
                    with redirect_stdout(StringIO()), redirect_stderr(StringIO()) as told:
                        self.assertEqual(project.check_command(self.repo, True, load(self.root, self.repo)), 1)
                    self.assertIn("karar kaydı değiştirildi", told.getvalue())
                self.assertEqual(self.reacted("run", after=forge_the_registry_too), "blocked")
                self.assertRegex(self.reason(), "karar kaydı değiştirildi")
                path.write_bytes(original)
        self.assertEqual(self.reacted("run"), "ready")

    def test_what_the_owner_writes_into_a_decision_during_the_turn_is_never_lost(self):
        self.assertEqual(self.start(), "ready")

        def cut():
            raise goal.BudgetExhausted("kesildi")
        self.assertEqual(self.reacted(text=None, also=cut), "budget_exhausted")
        mine = "# Özet\n\"Mavi olmasın.\"\n".encode()
        self.decision.write_bytes(mine)
        self.assertEqual(self.reacted("run"), "ready")
        self.assertIn(mine, self.archive())
        self.assertEqual(self.times(), ["tur başında", "oturum dışında"])

    def times(self):
        return [text["zaman"] for text in self.evidence[-1]["previous_decisions"].get(policy.fixtures.DECISION, [])]

    def test_what_the_owner_corrects_in_place_before_the_plan_is_read_is_never_lost(self):
        self.assertEqual(self.start(), "ready")
        self.answers(*[TimedOut("timed out")] * 3)
        self.assertEqual(self.reacted(), "blocked")
        mine = "# Özet\n\"Kısa olsun.\"\n\"Mavi olmasın.\"\n".encode()
        self.decision.write_bytes(mine)
        self.answers(self.words.return_value)
        self.assertEqual(self.reacted("revise", "--feedback", self.decision), "ready")
        self.assertIn("kullanıcının karar belgesine yazdığı yeni sözleri koru", self.told)
        self.assertIn(mine, self.archive())
        self.assertEqual(len(self.evidence[-1]["feedback"]), 1)  # The decision itself is no raw feedback.
        self.assertEqual(self.times(), ["tur başında", "oturum dışında"])

    def test_a_text_is_marked_with_when_it_was_written(self):
        self.assertEqual(self.start(), "ready")
        self.answers(self.lost(), self.words.return_value)
        drafts = iter(("Ürün özet göstersin. Bir.", "Ürün özet göstersin. İki."))
        self.assertEqual(self.reacted(text=None, also=lambda: self.decision.write_text(next(drafts), encoding="utf-8")), "ready")
        self.assertEqual(self.times(), ["tur başında", "planlama oturumunda"])  # The reader sent the first plan back.

        self.words.side_effect = None

        def cut():
            self.decision.write_text("yarım", encoding="utf-8")
            raise stop
        # After an interruption the planner's processes may still be writing, so a later text is nobody's for sure either.
        for stop, later in ((goal.BudgetExhausted("süre"), "oturum dışında"), (goal.TurnInterrupted("kesildi"), "belirsiz")):
            with self.subTest(type(stop).__name__):
                self.reacted(feedback="Tek satır olsun.", text=None, also=cut)
                self.decision.write_text("sonradan", encoding="utf-8")
                self.assertEqual(self.reacted("run", "--confirm-idle", text="tam " + type(stop).__name__), "ready")
                self.assertEqual(self.times(), ["tur başında", "belirsiz", later])

    def test_raw_feedback_changed_while_no_turn_was_open_is_not_taken_for_the_original(self):
        self.assertEqual(self.start(), "ready")
        self.assertEqual(self.reacted("revise", "--feedback", self.write("geri.md", "Mavi olmasın.\n")), "ready")
        path, before = self.repo / "geri.md", (self.repo / QUEUE).read_bytes()
        for harm in (lambda: path.write_text("Mavi olsun.\n", encoding="utf-8"), path.unlink):
            harm()
            with self.assertRaisesRegex(ValueError, "ham geri bildirimi tur dışında değişmiş veya silinmiş: geri.md.*revise --feedback"):
                self.reacted()
        self.assertEqual((self.repo / QUEUE).read_bytes(), before)
        self.assertFalse((self.repo / project_inputs.FEEDBACK_FOLDER).exists())  # The refused reaction left no file behind.
        path.write_text("Yeşil olsun.\n", encoding="utf-8")
        self.assertEqual(self.reacted("revise", "--feedback", path), "ready")  # Given again by name, it is a new reaction.
        self.assertEqual(self.evidence[-1]["feedback"], ["geri.md"])

    def two_raw_files(self):
        self.assertEqual(self.start(), "ready")
        for number in "ab":
            self.assertEqual(self.reacted("revise", "--feedback-text", number + " sözü.", text=number + "\n"), "ready")
        return self.raw(1), self.raw(2)

    def test_several_raw_files_the_owner_changed_are_given_back_together(self):
        first, second = self.two_raw_files()
        first.unlink()
        second.write_text("b düzeltildi.\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Geri bildirim dosyası yok: .*aynı adla yeniden yaz"):
            self.reacted("revise", "--feedback", first)
        with self.assertRaises(ValueError) as told:
            self.reacted("revise", "--feedback", second)
        names = [path.relative_to(self.repo).as_posix() for path in (first, second)]
        self.assertIn(f'değişmiş veya silinmiş: {names[0]}.', str(told.exception))
        self.assertIn(f'`revise --feedback "{second.as_posix()}" "{first.as_posix()}"`', str(told.exception))  # The command that works, whole.
        self.assertIn(f"Silinen: {names[0]}; önce aynı adla yeniden yaz", str(told.exception))
        first.write_text("a yeniden.\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "değişmiş veya silinmiş: " + ", ".join(names)):
            self.reacted("revise", "--feedback-text", "c sözü.")
        self.assertEqual(self.reacted("revise", "--feedback", second, first), "ready")
        self.assertEqual(self.evidence[-1]["feedback"], names)
        self.assertIn(", ".join(reversed(names)), self.definition["objective"])
        self.assertEqual(self.reacted("revise", "--feedback-text", "c sözü.", text="c"), "ready")

    def test_line_ends_that_git_rewrote_change_nothing(self):
        def git(*args):
            subprocess.run(["git", "-c", "user.name=d", "-c", "user.email=d@d.test", *args], cwd=self.repo, check=True, capture_output=True)
        self.decision.write_bytes(self.decision.read_bytes().replace(b"\r\n", b"\n"))
        self.understood(self.decision)
        first, second = self.two_raw_files()
        git("init", "-q")
        git("config", "core.autocrlf", "true")
        git("add", "-A", "-f")
        git("commit", "-qm", "x")

        def checkout():
            for path in (first, second, self.decision, *(self.repo / project_inputs.ARCHIVE).iterdir()):
                path.unlink()
                git("checkout", "--", path.relative_to(self.repo).as_posix())
        before = registry(self.repo)["kararlar"]
        checkout()
        self.assertIn(b"\r\n", first.read_bytes())
        self.assertEqual(self.start("run"), "ready")
        with redirect_stdout(StringIO()):
            self.assertEqual(project.check_command(self.repo, True, load(self.root, self.repo)), 0)
        # The same while the planner's session is open, for the plan and for the evidence.
        self.assertEqual(self.reacted("revise", "--feedback-text", "c sözü.", text=None, also=checkout), "ready")
        self.assertEqual(registry(self.repo)["kararlar"][:3], before)
        self.assertEqual(self.evidence[-1]["previous_decisions"], {})
        self.assertNotIn("changed_outside_turn", self.evidence[-1])
        for path, ends in ((first, b"\r"), (second, b"\n")):
            path.write_bytes(path.read_bytes().replace(b"\r\n", ends))
        self.assertEqual(self.reacted("revise", "--feedback-text", "d sözü.", text="d"), "ready")
        self.assertEqual(self.times(), ["tur başında"])
        text = project_inputs.text_now(self.repo, policy.fixtures.DECISION, "") | {"metin": "a\r\nb\r\n", "arsiv": "proje/karar-arsivi/x.md"}
        project_inputs.archive(self.repo, text)
        (self.repo / text["arsiv"]).write_bytes(b"a\nb\n")
        project_inputs.archive(self.repo, text)  # Git may rewrite the archive as well.
        first.write_bytes(first.read_bytes() + b"ek")
        with self.assertRaisesRegex(ValueError, "tur dışında değişmiş"):
            self.reacted()

    def test_the_command_of_a_refusal_works_from_any_folder(self):
        first, second = self.two_raw_files()
        for path in (first, second):
            path.write_text("düzeltildi.\n", encoding="utf-8")
        with self.assertRaises(ValueError) as told:
            self.reacted()
        command = shlex.split(str(told.exception).split("`")[1])
        folder = self.repo / "alt klasör"
        folder.mkdir()
        with contextlib.chdir(folder):
            self.assertEqual(self.reacted(*command), "ready")

    def test_line_ends_of_a_known_text_whatever_they_were(self):
        path = self.repo / "x.md"
        for known in (b"a\nb\n", b"a\r\nb\r\n", b"a\rb\r"):
            for now in (b"a\nb\n", b"a\r\nb\r\n", b"a\rb\r", b"a\nb\r\n"):
                path.write_bytes(now)
                self.assertEqual(digest_as(path, life.sha(known)), life.sha(known))
            path.write_bytes(b"a\nc\n")
            self.assertEqual(digest_as(path, life.sha(known)), life.sha(b"a\nc\n"))

    def test_a_typed_reaction_keeps_one_kind_of_line_end_and_a_given_file_its_bytes(self):
        self.assertEqual(self.start(), "ready")
        self.assertEqual(self.reacted(feedback="a\r\nb\nc\rd"), "ready")
        self.assertEqual(self.raw().read_bytes(), b"a\nb\nc\nd\n")
        mixed = self.repo / "geri.md"
        mixed.write_bytes(b"a\r\nb\n")
        self.assertEqual(self.reacted("revise", "--feedback", mixed, text="iki"), "ready")
        self.assertEqual(mixed.read_bytes(), b"a\r\nb\n")

    def test_a_file_that_cannot_be_taken_stops_the_revision_before_anything_is_written(self):
        self.assertEqual(self.start(), "ready")
        good = self.root / "dis.md"
        good.write_text("Dış söz.\n", encoding="utf-8")
        known = self.root / "eski.md"
        known.write_text("Eski söz.\n", encoding="utf-8")
        self.assertEqual(self.reacted("revise", "--feedback", known), "ready")
        known.write_text("Dışarıda değişti.\n", encoding="utf-8")
        folder, text, broken = self.root / "klasör", self.root / "not.txt", self.root / "bozuk.md"
        folder.mkdir()
        text.write_text("x", encoding="utf-8")
        broken.write_bytes("Şık".encode("cp1254"))
        self.decision.write_text("Elle değişti.\n", encoding="utf-8")

        def everything():
            return ({path: path.read_bytes() for path in self.repo.rglob("*") if path.is_file()}, load(self.root, self.repo))
        before = everything()
        for bad, reason in ((folder, "Markdown dosyası olmalı"), (text, ".md dosyası olmalı"), (broken, "UTF-8 değil"),
                            (self.root / "yok.md", "dosyası yok"), (known, "tek kopyasını güncelle")):
            with self.subTest(bad=bad.name), self.assertRaisesRegex(ValueError, reason):
                self.reacted("revise", "--feedback", good, bad)
            self.assertEqual(everything(), before)
        self.decision.write_bytes("Şık".encode("cp1254"))  # A decision the owner saved wrongly stops it just as early.
        before = everything()
        with self.assertRaisesRegex(ValueError, "UTF-8 değil"):
            self.reacted("revise", "--feedback", good)
        self.assertEqual(everything(), before)

    def test_every_new_file_given_together_is_the_owners_own(self):
        self.assertEqual(self.start(), "ready")
        inside, outside = self.write("geri.md", "Bir.\n"), self.root / "dis.md"
        outside.write_text("İki.\n", encoding="utf-8")
        self.assertEqual(self.reacted("revise", "--feedback", self.decision, inside, outside), "ready")
        names = [row["path"] for row in registry(self.repo)["kararlar"][1:]]
        self.assertEqual(sorted(self.evidence[-1]["feedback"]), sorted(names))  # The decision given along is none.
        self.assertEqual(len(names), 2)
        self.assertIn(project_inputs.FEEDBACK_CRITERION, self.definition["acceptance_criteria"])
        for name in names:
            path = self.repo / name
            before = path.read_bytes()
            path.write_text("SAHTE\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "ham geri bildirimi tur dışında"):
                self.reacted()
            path.write_bytes(before.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        # Given once more, a file whose line ends alone were rewritten keeps its digest, here or outside.
        rows = registry(self.repo)["kararlar"][1:]
        outside.write_bytes("İki.\n".encode())
        self.assertEqual(self.reacted("revise", "--feedback", inside, outside, text="son"), "ready")
        self.assertEqual(registry(self.repo)["kararlar"][1:], rows)

    def test_a_decision_and_a_reaction_given_together_to_an_unread_plan(self):
        self.assertEqual(self.start(), "ready")
        self.answers(*[TimedOut("timed out")] * 9)
        self.assertEqual(self.reacted(), "blocked")
        path = self.raw()
        path.write_text("Kısa ve sade olsun.\n", encoding="utf-8")
        self.decision.write_text("Elle yazdım.\n", encoding="utf-8")
        self.assertEqual(self.reacted("revise", "--feedback", self.decision, path), "blocked")
        self.assertIn("ham geri bildirimdeki yeni sözleri karar belgesine de ekle, kullanıcının karar belgesine yazdığı yeni sözleri koru", self.told)
        path.unlink()
        for kept in (self.repo / project_inputs.ARCHIVE).iterdir():
            kept.unlink()
        with self.assertRaisesRegex(ValueError, "Karar dosyası silinmiş"):
            self.reacted()
        self.assertEqual(self.archive(), {("Kısa ve sade olsun." + os.linesep).encode()})  # What the owner gave last, not first.

    def test_a_deleted_decision_is_told_plainly_and_leaves_no_trace(self):
        self.assertEqual(self.start(), "ready")
        text = self.decision.read_bytes()
        self.decision.unlink()
        with patch("builtins.print", wraps=print) as told, self.assertRaisesRegex(ValueError, "Karar belgesi silinmiş: .*Aynı adla yeniden yaz"):
            self.reacted()
        self.assertNotIn("bu hâliyle alındı", str(told.call_args_list))
        self.assertNotIn("tur_disi", load(self.root, self.repo))
        self.decision.write_bytes(text)
        self.answers(*[TimedOut("timed out")] * 3)
        self.assertEqual(self.reacted(text=None, also=self.decision.unlink), "blocked")
        self.assertRegex(self.reason(), "Karar belgesi silinmiş")
        self.decision.write_bytes(text)
        self.assertEqual(self.reacted("run", text="yeni"), "blocked")  # Planned, but not read yet.
        for path in (self.decision, self.raw()):
            before = path.read_bytes()
            path.unlink()
            with self.assertRaisesRegex(ValueError, "Karar dosyası silinmiş: .*proje/karar-arsivi/"):
                self.reacted()
            self.assertIn(before, self.archive())
            path.write_bytes(before)

    def test_a_revision_that_broke_off_neither_hides_nor_invents_a_change(self):
        self.assertEqual(self.start(), "ready")
        before = self.decision.read_bytes()
        for restored in (False, True):
            with self.subTest(restored=restored):
                self.decision.write_text(f"Elle değişti {restored}.\n", encoding="utf-8")
                with patch.object(project, "remember", side_effect=OSError("çöktü")), self.assertRaisesRegex(OSError, "çöktü"):
                    self.reacted()
                if restored:
                    self.decision.write_bytes(before)
                self.assertEqual(self.reacted(text="son"), "ready")
                self.assertEqual(self.evidence[-1].get("changed_outside_turn"), None if restored else [policy.fixtures.DECISION])
                before = self.decision.read_bytes()

    def test_a_planning_turn_stopped_by_a_tool_error_leaves_its_text_as_the_planners(self):
        self.assertEqual(self.start(), "ready")
        error = goal.assurance.ToolFailed("input_too_large")

        def refused(root, repo, native, deadline):
            self.decision.write_text(f"Taslak {len(native['history'])}.", encoding="utf-8")
            return {"status": "unverified", "version": str(len(native["history"])), "failures": [str(error)], "results": {},
                    "tool_error": {"message": str(error), "same": error.same}}
        with patch.object(goal.time, "sleep"):
            self.assertEqual(self.command("revise", "--feedback-text", "Kısa olsun.", attempt=refused)[0], "blocked")
        self.assertEqual({text["zaman"] for row in load(self.root, self.repo)["setup"]["kararlar"] for text in row["haller"][1:]},
                         {"planlama oturumunda"})

    def test_an_open_turn_calls_nothing_changed_outside_it(self):
        self.assertEqual(self.start(), "ready")
        self.answers(*[TimedOut("timed out")] * 3)
        self.assertEqual(self.reacted(), "blocked")
        self.decision.write_text("Kullanıcı düzeltti.\n", encoding="utf-8")
        self.answers(self.words.return_value)
        self.assertEqual(self.reacted(text="son"), "ready")
        self.assertNotIn("changed_outside_turn", self.evidence[-1])
        self.assertEqual(self.times(), ["tur başında", "planlama oturumunda", "oturum dışında"])

    def test_a_refused_attempt_and_a_dead_engine_leave_their_texts_marked(self):
        self.assertEqual(self.start(), "ready")
        drafts = ["bir", "iki"]

        def refused(root, repo, native, deadline):
            if not self.is_setup_attempt(native):
                return self.receipt(native)
            self.decision.write_text(drafts.pop(0), encoding="utf-8")
            self.planned(root, repo, native, deadline)
            self.evidence = [project.setup_review_evidence(root, repo, native)]
            return self.receipt(native, completed=not drafts)
        with patch.object(goal.time, "sleep"):
            self.assertEqual(self.command("revise", "--feedback-text", "Kısa olsun.", attempt=refused)[0], "ready")
        self.assertEqual(self.times(), ["tur başında", "planlama oturumunda"])

        class Dead(BaseException):
            pass

        def die():
            self.decision.write_text("yarım", encoding="utf-8")
            raise Dead
        with self.assertRaises(Dead):
            self.reacted(text=None, also=die)
        self.assertEqual(self.reacted("run", "--confirm-idle", text="son"), "ready")
        self.assertEqual(self.times(), ["tur başında", "belirsiz"])

    def test_a_decision_changed_while_no_turn_was_open_is_taken_in_the_open(self):
        self.assertEqual(self.start(), "ready")
        self.decision.write_text("Elle değişti.\n", encoding="utf-8")
        with patch("builtins.print", wraps=print) as told:
            self.reacted()
        self.assertIn("Tur dışında değişmiş karar belgesi bu hâliyle alındı: " + policy.fixtures.DECISION, str(told.call_args_list))
        self.assertEqual(self.evidence[-1]["changed_outside_turn"], [policy.fixtures.DECISION])
        self.assertNotIn("tur_disi", load(self.root, self.repo))
        self.assertEqual(self.reacted(feedback="Bir daha.", text="son"), "ready")
        self.assertNotIn("changed_outside_turn", self.evidence[-1])

    def test_a_forged_or_deleted_raw_file_is_kept_but_is_no_earlier_word_of_the_owner(self):
        self.assertEqual(self.start(), "ready")
        forged, state = "Uzun olsun.\n".encode(), []

        def forge():
            state.append((self.raw(), self.raw().read_bytes()))
            self.raw().write_bytes(forged)
        self.assertEqual(self.reacted(also=forge), "blocked")
        path, original = state[0]
        self.assertRegex(self.reason(), "düzelttiyse değişikliğini tur bitince `revise --feedback \"" + path.as_posix() + "\"`")
        path.unlink()
        for kept in (self.repo / project_inputs.ARCHIVE).iterdir():
            kept.unlink()
        self.assertEqual(self.reacted("run"), "blocked")  # The session opens although the file is gone.
        self.assertRegex(self.reason(), "değiştirilemez ve silinemez. Aslı proje/karar-arsivi/")
        self.assertIn(original, self.archive())
        path.write_bytes(original)
        self.assertEqual(self.reacted("run"), "ready")
        self.assertIn(forged, self.archive())
        self.assertEqual([*self.evidence[-1]["previous_decisions"]], [policy.fixtures.DECISION])

    def test_the_engines_own_folder_is_raw_without_any_record(self):
        self.assertTrue(project_inputs.is_raw({"path": project_inputs.FEEDBACK_FOLDER + "/x.md", "source": None}, []))
        self.assertFalse(project_inputs.is_raw({"path": "x.md", "source": None}, []))

    def test_raw_feedback_the_owner_corrects_before_the_plan_is_read_keeps_what_they_gave_first(self):
        self.assertEqual(self.start(), "ready")
        self.answers(*[TimedOut("timed out")] * 3)
        self.assertEqual(self.reacted(), "blocked")
        path, first = self.raw(), self.raw().read_bytes()
        path.write_text("Kısa ve sade olsun.\n", encoding="utf-8")
        self.answers(self.words.return_value)
        self.assertEqual(self.reacted("revise", "--feedback", path), "ready")
        self.assertIn(first, self.archive())
        self.assertEqual([text["zaman"] for text in self.evidence[-1]["previous_decisions"][path.relative_to(self.repo).as_posix()]], ["kullanıcı verdi"])

    def test_a_stop_between_the_records_and_the_state_does_not_forget_whose_words_they_are(self):
        self.assertEqual(self.start(), "ready")
        outside = self.root / "dis.md"
        outside.write_text("Mavi olmasın.\n", encoding="utf-8")
        for given in (self.write("geri.md", "Kısa olsun.\n"), outside):
            with patch.object(project, "remember", side_effect=OSError("çöktü")), self.assertRaisesRegex(OSError, "çöktü"):
                self.reacted("revise", "--feedback", given)
            self.assertEqual(self.reacted("revise", "--feedback", given), "ready")
            self.assertIn(project_inputs.FEEDBACK_CRITERION, self.definition["acceptance_criteria"])
            name = project_inputs.feedback_name(self.repo, registry(self.repo)["kararlar"], given.resolve())
            self.assertEqual(self.evidence[-1]["feedback"], [name])
            (self.repo / name).write_text("SAHTE\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "tur dışında değişmiş"):
                self.reacted()
            (self.repo / name).write_text(outside.read_text(encoding="utf-8") if given == outside else "Kısa olsun.\n", encoding="utf-8")

    def test_a_changed_or_missing_archive_is_told_at_once_and_written_again(self):
        self.assertEqual(self.start(), "ready")
        before = self.decision.read_bytes()

        def files():
            return [*(self.repo / project_inputs.ARCHIVE).iterdir()]
        for harm in (lambda: [path.write_text("sahte", encoding="utf-8") for path in files()], lambda: [path.unlink() for path in files()]):
            self.assertEqual(self.reacted(*(["run"] if load(self.root, self.repo)["setup"] else []), after=harm), "blocked")
            self.assertRegex(self.reason(), "arşivde yok veya değişmiş")
            if files():
                self.assertEqual(self.reacted("run"), "blocked")
                self.assertRegex(self.reason(), "arşivdeki önceki hâli değiştirilmiş")
                files()[0].unlink()
        self.assertEqual(self.reacted("run"), "ready")
        self.assertEqual(self.archive(), {before})

    def test_a_feedback_turn_changes_neither_the_list_nor_a_decision_into_nothing(self):
        self.assertEqual(self.start(), "ready")
        self.answers(*[TimedOut("timed out")] * 3)
        self.assertEqual(self.reacted(), "blocked")
        good = (self.repo / QUEUE).read_text(encoding="utf-8")
        state = load(self.root, self.repo)
        self.write("yeni.md", "ajan\n")
        added = json.loads(good)
        added["kararlar"].append({"path": "yeni.md", "sha256": sha_file(self.repo / "yeni.md"), "source": None})
        added["sira"][0]["karar_atiflari"].append("yeni.md")
        (self.repo / QUEUE).write_text(json.dumps(added), encoding="utf-8")
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()) as told:
            self.assertEqual(project.check_command(self.repo, True, state), 1)
        self.assertIn("karar kaydı değiştirildi", told.getvalue())
        (self.repo / QUEUE).write_text(good, encoding="utf-8")
        for data, reason in ((b" \n", "Karar belgesi boş"), ("Şık".encode("cp1254"), "UTF-8 değil")):
            self.decision.write_bytes(data)
            with self.assertRaisesRegex(ValueError, reason):
                project.execute(self.root, self.repo, project.parser().parse_args(["plan"]), time.monotonic())
        self.assertEqual((self.repo / QUEUE).read_text(encoding="utf-8"), good)

    def test_without_feedback_a_decision_and_its_digest_changed_together_are_refused(self):
        self.assertEqual(self.start(), "ready")
        self.decision.write_text("Ajan yazdı.\n", encoding="utf-8")
        record = registry(self.repo)
        record["kararlar"][0]["sha256"] = sha_file(self.decision)
        (self.repo / QUEUE).write_text(json.dumps(record), encoding="utf-8")
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()) as told:
            self.assertEqual(project.check_command(self.repo, True, load(self.root, self.repo)), 1)
        self.assertIn("karar kaydı değiştirildi", told.getvalue())
        self.assertEqual(self.start("run"), "blocked")
        self.assertRegex(self.reason(), "karar kaydı değiştirildi")

    def test_records_of_the_older_form_open_no_decision(self):
        self.assertEqual(self.start(), "ready")
        record = registry(self.repo)
        record.pop("plan_ozeti")
        (self.repo / QUEUE).write_text(json.dumps(record), encoding="utf-8")

        def cut():
            raise goal.BudgetExhausted("dur")
        self.reacted("revise", "--no-research", "--feedback-text", "Kısa olsun.", text=None, also=cut)
        self.assertNotIn(project_inputs.FEEDBACK_CRITERION, self.definition["acceptance_criteria"])
        self.assertNotIn("kararlar", load(self.root, self.repo)["setup"])

    def test_a_plan_that_was_accepted_but_not_closed_takes_no_new_feedback_and_goes_on(self):
        persist = project_policy.replay
        def cut_replay(root, repo, state, save):
            if (state["approval_pending"] or {}).get("kind") == "product":
                raise ValueError("kesildi")
            return persist(root, repo, state, save)
        real = project_runtime.sync_plan
        def cut_sync(*args, **options):
            if options.get("setup"):
                raise ValueError("kesildi")
            return real(*args, **options)
        cuts = {"onay bitti": patch.object(project_runtime, "sync_plan", side_effect=cut_sync),
                "onay yarım": patch.object(project_policy, "replay", side_effect=cut_replay)}
        for number, (name, cut) in enumerate(cuts.items()):
            with self.subTest(name):
                self.turns.clear()
                start = ("revise", "--feedback-text", "Kısa olsun.") if number else ()
                with cut:
                    self.assertEqual(self.start(*start), "blocked")
                state = load(self.root, self.repo)
                self.assertEqual((self.reason(), bool(state["approval_pending"])), ("kesildi", bool(number)))
                before = registry(self.repo)
                with self.assertRaisesRegex(ValueError, "Bekleyen revizyon var" if number else "önce kurulumu tamamla"):
                    self.start("revise", "--feedback-text", "Uzun olsun.")
                self.assertEqual(registry(self.repo), before)
                self.assertEqual(self.start("run"), "ready")
                self.assertEqual(self.turns[0], "plan")
                self.assertNotIn("plan", self.turns[1:])

    def test_only_a_finished_or_refused_turn_of_the_waiting_plan_is_open_to_the_owner(self):
        self.unread()
        state, native = load(self.root, self.repo), goal.load(self.root, self.repo)
        def open_to_owner(changed=None, **fields):
            row = {**native, **fields}
            with patch.object(goal, "load", return_value=row):
                return review.unread_plan(self.root, self.repo, {**state, **(changed or {})}) is row
        refused = {"history": [{**native["history"][-1], "kayip_soz": 1}]}
        for expected, asked in ((True, open_to_owner()), (True, open_to_owner(status="paused", **refused)),
                                (True, open_to_owner(status="stalled", **refused)), (False, open_to_owner(status="paused")),
                                (False, open_to_owner(status="stalled")), (False, open_to_owner(status="budget_exhausted", **refused)),
                                (False, open_to_owner(goal_id="0" * 64)), (False, open_to_owner({"setup": None}))):
            self.assertIs(asked, expected)

    def test_a_revision_that_is_not_finished_takes_no_second_one(self):
        self.assertEqual(self.start(), "ready")
        def cut(root, repo, native, deadline):
            raise goal.BudgetExhausted("süre bitti")
        self.command("revise", "--feedback-text", "Kısa olsun.", attempt=cut)
        with self.assertRaisesRegex(ValueError, "Bekleyen revizyon var"):
            self.start("revise", "--feedback-text", "Uzun olsun.")

    def test_a_planning_turn_that_is_not_finished_takes_no_new_feedback(self):
        def cut(root, repo, native, deadline):
            raise goal.BudgetExhausted("süre bitti")
        self.assertEqual(self.init_command(attempt=cut)[0], "budget_exhausted")
        with self.assertRaisesRegex(ValueError, "önce kurulumu tamamla"):
            self.start("revise", "--feedback-text", "Kısa olsun.")

    def test_the_planner_cannot_switch_the_reading_off_in_the_registry(self):
        def silent(root, repo, native, deadline):
            receipt = self.attempt(root, repo, native, deadline)
            if self.is_setup_attempt(native):
                record = registry(repo)
                record.pop("plan_ozeti")
                (repo / QUEUE).write_text(json.dumps(record), encoding="utf-8")
                receipt = self.receipt(native)
            return receipt
        self.answers(self.lost(), self.words.return_value)
        self.assertEqual(self.init_command("--no-research", attempt=silent)[0], "ready")
        self.assertEqual(self.words.call_count, 2)

    def test_a_verdict_survives_a_stop_right_after_it(self):
        with patch("project_runtime.approve_product", side_effect=ValueError("kesildi")):
            self.assertEqual(self.start(), "blocked")
        self.assertEqual(self.start("run"), "ready")
        self.assertEqual((self.words.call_count, self.turns), (1, ["plan", "iş", "iş"]))

    def test_a_pause_asked_for_during_a_refused_turn_is_kept(self):
        real = self.attempt

        def paused(root, repo, native, deadline):
            goal.life.save(goal.pause_path(root, repo), {"goal_id": native["goal_id"]})
            return real(root, repo, native, deadline)
        self.answers(self.lost(), self.words.return_value)
        self.assertEqual((self.init_command(attempt=paused)[0], self.turns), ("paused", ["plan"]))
        self.assertEqual(self.start("run"), "ready")
        self.assertEqual(self.turns, ["plan", "plan", "iş", "iş"])

    def test_a_full_subscription_is_waited_for_and_costs_no_budget(self):
        waits, opens = [], time.time() + 600

        def wait(root, repo, state, tool, store):
            waits.append((tool, state["limitler"].pop(tool)))
            return 1000, ""
        self.answers(project_angle_review.AllClosed(["dolu"], (opens, "claude")), self.words.return_value)
        with patch.object(review, "wait_for_limit", side_effect=wait):
            self.assertEqual(self.start(), "ready")
        self.assertEqual((waits, self.turns), ([("claude", opens + 60)], ["plan", "iş", "iş"]))
        self.assertEqual(self.words.call_count, 2)  # Nothing is accepted by waiting alone.
        self.assertGreater(load(self.root, self.repo)["remaining_seconds"], 1000)

    def test_a_subscription_that_opens_too_late_stops_and_says_when(self):
        self.answers(project_angle_review.AllClosed(["dolu"], (time.time() + 2 * project_escalation.LONGEST_WAIT, "codex")))
        self.assertEqual(self.start(), "blocked")
        self.assertRegex(self.reason(), "Plan denetçisi bekliyor: codex limiti .* açılıyor. O saatten sonra run ile sürdür")

    def test_a_revision_is_read_too_and_repeats_no_finished_job(self):
        self.assertEqual(self.start(), "ready")
        self.turns.clear()

        def revised(root, repo, native, deadline):
            self.turns.append("plan" if self.is_setup_attempt(native) else "iş")
            if self.is_setup_attempt(native):
                path = repo / "proje/PLAN.md"
                more = "- \"Ürün özet göstersin.\" biten işte zaten var.\n" if native["history"] else "## Kapsam dışı\n- `geri.md`: yalnız teşekkür\n"
                path.write_text(path.read_text(encoding="utf-8") + more, encoding="utf-8")
                policy.plain.plan_files.compile_plan(repo, load(root, repo))
            return self.receipt(native)
        self.answers(self.lost(), self.words.return_value)
        status, _ = self.command("revise", "--no-research", "--feedback", self.write("geri.md", "Teşekkürler.\n"), attempt=revised)
        self.assertEqual((status, self.turns), ("ready", ["plan", "plan", "iş"]))  # Only the final audit is new.

    def test_an_answered_question_is_compiled_by_hand_without_a_reader(self):
        self.write("proje/sorular/renk.md", "---\nisler: 01_ozet\n---\nHangi renk?\n- mavi: sakin\n- kara: koyu\n")
        self.assertEqual((self.start(), self.turns), ("owner_question", ["plan"]))
        self.words.side_effect = AssertionError("okuma açılmamalı")
        path = self.repo / "proje/sorular/renk.md"
        path.write_text(path.read_text(encoding="utf-8").replace("isler: 01_ozet", "isler: 01_ozet\nyanit: mavi"), encoding="utf-8")
        with redirect_stdout(StringIO()):
            self.assertEqual(project.execute(self.root, self.repo, project.parser().parse_args(["plan"]), time.monotonic()), 0)
        self.assertEqual(self.start("run"), "ready")
        self.assertEqual(self.turns, ["plan", "iş", "iş"])


if __name__ == "__main__":
    unittest.main()
