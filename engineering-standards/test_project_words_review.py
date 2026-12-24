"""Before a plan is accepted, an independent reader looks for the owner's words that reached no job."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import time
import unittest
from unittest.mock import patch

import goal
import project
import project_angle_review
from project_plan import QUEUE, queue_rows, registry, sha_file
import project_repairs
from project_runtime import load
import project_words_review as review
import project_workers
import test_plan_files as plain
import test_project_policy as policy
from test_project_roles import only_own_tests

LOST = {"soz": "Hesap açılmaz.", "belge": "kararlar/urun.md", "dayanak": "Hiçbir iş dosyası hesaptan söz etmiyor.", "tasiyan": review.NONE}
CARRIED = {"soz": "Tek dükkân.", "belge": "kararlar/urun.md", "dayanak": "Tek sayfa, çünkü sunucu gerekmiyor.", "tasiyan": "proje/PLAN.md"}


def reader(*lost):
    return patch.object(project_angle_review, "ask", return_value={"sozler": [CARRIED, *lost]})


@only_own_tests
class WordsReview(plain.PlainPlan):
    def setUp(self):
        super().setUp()
        self.root = self.repo / "motor"
        self.root.mkdir()
        self.reading()

    def reading(self, *lost):
        self.reader = self.enterContext(reader(*lost))

    def plan(self):
        """The command as the orchestrator gives it; returns what it printed."""
        output = StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            code = project.execute(self.root, self.repo, project.parser().parse_args(["plan"]), time.monotonic())
        self.assertIn(code, (0, project.OWNER_QUESTION), output.getvalue())
        return output.getvalue()

    def refused(self, message):
        with self.assertRaisesRegex(ValueError, message) as caught:
            self.plan()
        return str(caught.exception)

    def sent(self):
        return json.loads(self.reader.call_args.args[1])

    def test_a_plan_that_carries_every_word_is_accepted_after_one_reading(self):
        self.assertIn("Plan kayıtları üretildi: 01_prototip, 02_rapor, son-denetim", self.plan())
        first = registry(self.repo)
        self.plan()
        self.assertEqual(registry(self.repo), first)
        self.reader.assert_called_once()
        self.assertEqual(self.reader.call_args.args[3], review.SYSTEM)
        rows = self.reader.call_args.args[2]["properties"]["sozler"]["items"]["properties"]
        self.assertEqual(rows["tasiyan"]["enum"], ["proje/isler/01_prototip.md", "proje/isler/02_rapor.md", "proje/PLAN.md", review.NONE])

    def test_the_reader_sees_the_whole_decisions_the_plan_the_jobs_and_the_questions(self):
        self.write("proje/PLAN.md", plain.PLAN + "## Durum\nHazır.\n")
        self.write("proje/sorular/renk.md", "---\nisler: 02_rapor\n---\nHangi renk? Panel şifre: Gizli123\n- mavi: sakin\n- kara: koyu\n")
        self.plan()
        sent = self.sent()
        self.assertEqual(sent["karar_belgeleri"], [{"belge": "kararlar/urun.md", "metin": plain.DECISIONS}])
        self.assertEqual((sent["PLAN.md"]["Bölme"], "Durum" in sent["PLAN.md"]), ("Önce yön görülür, sonra rapor eklenir.", False))
        self.assertEqual([row["dosya"] for row in sent["isler"]], ["proje/isler/01_prototip.md", "proje/isler/02_rapor.md"])
        self.assertIn("Giriş ekranı istenmiyor.", sent["isler"][0]["metin"])
        self.assertEqual(sent["isler"][0]["alanlar"]["kararlar"], "kararlar/urun.md")
        self.assertIn("Hangi renk?", sent["sorular"][0]["metin"])
        self.assertNotIn("Gizli123", self.reader.call_args.args[1])

    def test_a_lost_word_refuses_the_plan_with_its_quote_and_the_remedy(self):
        self.reading(LOST)
        before = (self.repo / QUEUE).read_bytes()
        said = self.refused('- "Hesap açılmaz." \\(kararlar/urun.md\\): Hiçbir iş dosyası hesaptan söz etmiyor')
        self.assertRegex(said, "ilgili işin İş bölümüne onun sözleriyle yaz ya da neden dışarıda kaldığını proje/PLAN.md")
        self.assertNotIn("revise", said)  # A planning turn changes the jobs itself.
        self.assertEqual((self.repo / QUEUE).read_bytes(), before)
        self.assertFalse((self.repo / "proje/uretilen").exists())
        self.refused("Hesap açılmaz")
        self.reader.assert_called_once()  # The same plan is not read again.

    def test_either_remedy_is_read_again_and_opens_the_plan(self):
        told = "## Kapsam dışı\nTek kişi kullanıyor.\n- \"Hesap açılmaz.\" sözü bir iş istemiyor, çünkü hesap hiç yapılmıyor.\n- `Hesap`: açılmaz\n"
        for name, text in (("proje/PLAN.md", plain.PLAN + told),
                           ("proje/isler/02_rapor.md", plain.SECOND.replace("Oku:", "\"Hesap açılmaz.\" Oku:"))):
            with self.subTest(name):
                old = (self.repo / name).read_text(encoding="utf-8")
                self.reading(LOST)
                self.write("proje/isler/01_prototip.md", plain.FIRST + f"\n<!-- {name} -->\n")
                self.refused("Hesap açılmaz")
                self.reading()
                self.write(name, text)
                self.plan()
                self.reader.assert_called_once()
                self.assertEqual(registry(self.repo)["kapsam_disi"], {})  # A word left out does not take its document along.
                self.write(name, old)

    def test_a_quote_that_is_in_no_decision_is_no_finding(self):
        self.reading({**LOST, "soz": "Yazdırma düğmesi olsun."}, {**LOST, "soz": "Hesap açıl"}, {**LOST, "soz": "**…**"})
        self.assertIn("bulunmayan alıntısı sayılmadı: Yazdırma düğmesi olsun.", self.plan())
        self.reading({**LOST, "soz": "Yazdırma düğmesi olsun."}, LOST)
        self.write("proje/PLAN.md", plain.PLAN.replace("sonra rapor", "ardından rapor"))
        self.assertNotIn("Yazdırma", self.refused("Hesap açılmaz"))

    def test_line_ends_spacing_and_marks_do_not_make_a_quote_false(self):
        self.write("kararlar/urun.md", plain.DECISIONS + "> Akşam **kasayı**\r\n>  kapatırken\n> özet İSTİYORUM, tek satır.\n")
        record = registry(self.repo)
        record["kararlar"][0]["sha256"] = sha_file(self.repo / "kararlar/urun.md")
        (self.repo / QUEUE).write_text(json.dumps(record), encoding="utf-8")
        self.reading({**LOST, "soz": "akşam kasayı kapatırken\nözet istiyorum,  tek satır", "belge": "yanlış.md"})
        self.refused(r'"akşam kasayı kapatırken özet istiyorum, tek satır" \(kararlar/urun.md\)')

    def test_only_what_the_reader_is_shown_earns_a_new_reading(self):
        self.plan()
        self.write("proje/isler/01_prototip.md", plain.FIRST.replace("zorluk: zor", "zorluk: zor\nyanit: devam"))
        self.write("proje/PLAN.md", plain.PLAN + "## Durum\nHazır.\n")
        self.plan()
        self.reader.assert_called_once()
        self.write("proje/isler/02_rapor.md", plain.SECOND + "- Bir madde daha.\n")
        self.plan()
        self.assertEqual(self.reader.call_count, 2)
        self.write("kararlar/urun.md", plain.DECISIONS + "Rapor yazdırılsın.\n")
        record = registry(self.repo)
        record["kararlar"][0]["sha256"] = sha_file(self.repo / "kararlar/urun.md")
        (self.repo / QUEUE).write_text(json.dumps(record), encoding="utf-8")
        self.plan()
        self.assertEqual(self.reader.call_count, 3)

    def test_a_reader_that_fails_or_answers_badly_refuses_the_plan_and_may_be_asked_again(self):
        for answer in (ValueError("açık abonelik yok: claude limiti 24.12 18:00 açılıyor"), OSError("yok"), {}, {"sozler": "x"}, {"sozler": []},
                       {"sozler": ["x"]}, {"sozler": [{"soz": "Hesap açılmaz."}]}, {"sozler": [CARRIED, {**LOST, "dayanak": " "}]}):
            with self.subTest(answer=answer), patch.object(project_angle_review, "ask", side_effect=[answer]):
                self.refused("denetçi sonuç vermedi.*Plan kayıtları değişmedi.*Aynı komutu yeniden çalıştır")
                self.assertFalse((self.repo / "proje/uretilen").exists())
        self.plan()

    def test_whose_word_it_is_reaches_every_maker_as_the_orchestrator_wrote_it(self):
        said = "Kullanıcı: \"tek satır olsun, uzatma\".\nAjanın çıkarımı, onun sözü değil: tutarlar sağa yaslı."
        self.write("proje/isler/02_rapor.md", plain.SECOND.replace("Oku: `kasa.js`.", said))
        self.plan()
        row = queue_rows(self.repo)[0]["02_rapor"]
        told = project_repairs.definition(self.repo, row, registry(self.repo)["kayitlar"])["constraints"]
        contract = next(text for text in told if text.startswith("İş sözleşmesi"))
        self.assertEqual(contract.partition(":\n")[2], said)
        self.assertIn("Sözleşme:\n" + said + "\n", project_workers.task_text(self.repo, row, "kayit.md").replace("Sözleşme:\n\n", "Sözleşme:\n"))

    def test_a_mistake_in_the_plan_is_told_before_any_reading(self):
        self.write("proje/isler/02_rapor.md", plain.SECOND.replace("## Neden", "## Niye"))
        self.refused("'## Neden'")
        self.reader.assert_not_called()


@only_own_tests
class RunningProject(policy.ProjectApprovals):
    """A project planned before this reading: its next plan is read, and nothing it finished is done again."""

    def halfway(self):
        """The first job is finished and the budget ends at the final audit."""
        def attempt(root, repo, native, deadline):
            self.calls.append(native["spec"]["objective"])
            if len(self.calls) == 3:
                raise goal.BudgetExhausted("süre bitti")
            return self.planned(root, repo, native, deadline)
        self.assertEqual(self.init_command(attempt=attempt)[0], "budget_exhausted")
        self.assertEqual(list(load(self.root, self.repo)["done"]), ["01_ozet"])
        self.calls.clear()

    def plan(self):
        with redirect_stdout(StringIO()):
            return project.execute(self.root, self.repo, project.parser().parse_args(["plan"]), time.monotonic())

    def finish(self, *command):
        def attempt(root, repo, native, deadline):
            self.calls.append(native["spec"]["objective"])
            return self.receipt(native) if not self.is_setup_attempt(native) else self.replanned(root, repo, native)
        return self.command(*command, attempt=attempt)[0]

    def replanned(self, root, repo, native):
        """The planning turn is refused once, says why the word needs no job and is accepted."""
        path = repo / "proje/PLAN.md"
        path.write_text(path.read_text(encoding="utf-8") + "## Kapsam dışı\n- `geri.md`: yalnız teşekkür\n", encoding="utf-8")
        with reader(self.lost()), self.assertRaisesRegex(ValueError, "yeni iş aç\\. Kararlar"):
            self.plan()
        self.explain("")
        with reader():
            self.assertEqual(self.plan(), 0)
        return self.receipt(native)

    def explain(self, title="## Kapsam dışı\n"):
        path = self.repo / "proje/PLAN.md"
        path.write_text(path.read_text(encoding="utf-8") + title
                        + "- \"Ürün özet göstersin.\" biten işte zaten var.\n", encoding="utf-8")

    def lost(self):
        return {"soz": "Ürün özet göstersin.", "belge": policy.fixtures.DECISION, "dayanak": "Özet hiçbir işte yok.", "tasiyan": review.NONE}

    def test_a_refused_plan_leaves_the_running_project_as_it_was(self):
        self.halfway()
        with reader(self.lost()), self.assertRaisesRegex(ValueError, "Ürün özet göstersin.*(?s:.*)project.py revise"):
            self.plan()
        self.assertEqual(self.finish("run"), "ready")
        self.assertEqual(len(self.calls), 1, self.calls)  # Only the final audit was left.

    def test_the_reason_in_the_plan_lets_it_go_on_without_repeating_a_job(self):
        self.halfway()
        self.explain()
        with reader() as asked:
            self.assertEqual(self.plan(), 0)
        asked.assert_called_once()
        self.assertEqual(self.finish("run"), "ready")
        self.assertEqual(len(self.calls), 1, self.calls)

    def test_a_revision_passes_the_reader_and_keeps_the_finished_job(self):
        self.assertEqual(self.init_command()[0], "ready")
        self.assertEqual(self.finish("revise", "--no-research", "--feedback", self.write("geri.md", "Teşekkürler.\n")), "ready")
        self.assertEqual(len(self.calls), 2, self.calls)  # The planning turn and the final audit.
        self.assertEqual(registry(self.repo)["kapsam_disi"], {"geri.md": "yalnız teşekkür"})


if __name__ == "__main__":
    unittest.main()
