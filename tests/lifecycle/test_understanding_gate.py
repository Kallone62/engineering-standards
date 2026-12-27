from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from hook_runtime import dispatch
import owner_words
import project
from project_inputs import decisions_digest, write_json
from project_plan import registry
from project_runtime import load, snapshot
from test_project_support import angle_reader, angles_section, own_codex


class UnderstandingGate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root, self.repo = self.base / "installed", self.base / "Örnek Proje"
        self.root.mkdir()
        self.repo.mkdir()
        subprocess.run(["git", "-C", str(self.repo), "init", "-q"], check=True, capture_output=True)
        self.decision = self.repo / "kararlar" / "ürün.md"
        self.decision.parent.mkdir()
        self.decide("Özet göstersin.")
        # The fixture itself lives in the temporary directory that real sessions never use.
        (self.base / "tmp").mkdir()
        for change in (patch.object(owner_words.tempfile, "gettempdir", return_value=str(self.base / "tmp")),
                       patch.object(project.goal, "check_controller_entry"),
                       patch.object(project.life.assurance, "synchronize", return_value={"status": "synced"}),
                       patch.object(project.life, "vault_path")):
            change.start()
            self.addCleanup(change.stop)
        self.enterContext(own_codex(self.base / ".codex"))
        self.reader = self.enterContext(angle_reader())
        self.say("özet gösteren bir şey yapalım")  # The message that brings the agent here.

    def decide(self, text, **lines):
        """The decisions with every angle described; a named line replaces that angle's own."""
        self.decision.write_text(text + "\n" + angles_section("özet gösteren", "kararlar/ürün.md", **lines), encoding="utf-8")

    def say(self, text, cwd=None, session="abcdef123456"):
        dispatch("claude", "UserPromptSubmit", {"cwd": str(cwd or self.repo), "session_id": session, "prompt": text},
                 self.root, global_lifecycle=True)

    def run_command(self, *argv):
        with redirect_stdout(StringIO()) as output:
            project.execute(self.root, self.repo, project.parser().parse_args([str(a) for a in argv]), 0)
        return output.getvalue()

    def begin(self, step, *extra):
        return self.run_command("understand", "begin", "--step", step, "--decisions", self.decision, *extra)

    def close(self, step, answer):
        return self.run_command("understand", "close", "--step", step, "--answer", answer)

    def files(self, *files):
        return self.run_command("understand", "close", "--step", "ornek", "--files", *files)

    def init(self, *extra, research=("--no-research",)):
        """Whether the installation was reached; the engine itself does not run here."""
        with patch.object(project, "drive", return_value={"status": "paused"}) as drive:
            self.run_command("init", "--decisions", self.decision, "--minutes", "5", *research, *extra)
        return drive.called

    def status_note(self):
        with redirect_stderr(StringIO()) as note:
            self.run_command("status")
        return note.getvalue()

    def tell(self):
        self.begin("anlatim")
        self.say("evet aynen böyle")
        self.close("anlatim", "evet aynen böyle")

    def guess(self):
        self.begin("tahmin")
        self.say("hepsi doğru")
        self.close("tahmin", "hepsi doğru")

    def no_example(self):
        self.run_command("understand", "begin", "--step", "ornek")
        self.say("örneğe gerek yok")
        self.close("ornek", "örneğe gerek yok")

    def level(self, message, answer=None):
        self.begin("anlatim")
        self.say(message)
        shown = self.close("anlatim", answer or message)
        level = json.loads(next((self.root / "owner-words").glob("*.anlama.json")).read_text(encoding="utf-8"))["anlatim"]["duzey"]
        self.assertIn({"kesin": "kesin onayla", "yarim": "yalnız prototipe kadar"}[level], shown)
        self.assertEqual("tam olarak bu" in shown, level == "yarim")  # A half approval says what would complete it.
        return level

    def install(self, telling, guesses):
        for step, words in (("anlatim", telling), ("tahmin", guesses)):
            self.begin(step)
            self.say(words)
            self.close(step, words)
        self.no_example()
        self.assertTrue(self.init())
        return load(self.root, self.repo)

    def plan(self, *jobs, show=(), answer="", chain=False):
        """The orchestrator's own files, compiled by the engine; returns why the plan was refused."""
        for number, name in enumerate(jobs):
            body = ("---\n" + answer + "kararlar: kararlar/ürün.md\nekran: hayir\n"
                    + ("once: " + jobs[number - 1 if chain else 0] + "\n" if number else "")
                    + f"---\n# {name} - özeti göster\n## Neden\nGörsün.\n## İş\nÖzeti yaz.\n## Yazar\n- `{name}.py`\n"
                    "## Bitti\n- özet görünüyor\n")
            if name in show:
                body += "## Göster\nAç ve bak. Yön doğru mu?\n- devam: sürer\n- duzelt: yenilenir\n"
            path = self.repo / "proje" / "isler" / f"{name}.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding="utf-8")
        (self.repo / "proje" / "PLAN.md").write_text(
            "# Özet\nÖzet.\n## Aç\nAç.\n## Düzen\nTek dosya.\n## Bölme\nKüçük.\n", encoding="utf-8")
        with redirect_stderr(StringIO()) as errors:
            self.run_command("plan")
        return errors.getvalue()

    def test_a_new_project_is_planned_with_research_until_the_user_switches_it_off(self):
        shown = lambda: snapshot(self.repo, load(self.root, self.repo))["arastirma"]
        self.assertEqual(shown(), "kapali")  # Nothing chosen: a project installed before the option.
        self.tell()
        self.guess()
        self.no_example()
        self.assertTrue(self.init(research=()))
        self.assertEqual(shown(), "acik")
        self.assertIn("arastirma", load(self.root, self.repo)["setup"]["definition"]["acceptance_criteria"])
        with self.assertRaisesRegex(ValueError, "planlamada araştırma açık"):
            self.plan("01_ozet")
        self.assertTrue(self.init())  # The interrupted setup goes on although the choice changed.
        self.assertEqual(shown(), "kapali")
        self.assertEqual(self.plan("01_ozet", show=("01_ozet",)), "")
        self.assertTrue(self.init(research=()))
        self.assertEqual(shown(), "kapali")

    def test_a_setup_begun_before_the_option_is_never_switched_on_by_itself(self):
        self.tell()
        self.guess()
        self.no_example()
        self.assertTrue(self.init())
        state = load(self.root, self.repo)
        del state["research"]  # As an older engine left it.
        project.store(self.root, self.repo, state)
        self.assertTrue(self.init(research=()))
        with patch.object(project, "drive", return_value={"status": "paused"}):
            self.run_command("run", "--minutes", "5")
        self.assertNotIn("research", load(self.root, self.repo))
        self.assertEqual(self.plan("01_ozet", show=("01_ozet",)), "")

    def test_an_early_stop_keeps_the_choice_and_a_managed_agent_cannot_change_it(self):
        with self.assertRaisesRegex(ValueError, "Kullanıcıyı anlama adımları"):
            self.init()
        self.assertIs(load(self.root, self.repo)["research"], False)
        with self.assertRaisesRegex(ValueError, "Kullanıcıyı anlama adımları"):
            self.init("--at", "03:00", research=("--research",))
        self.assertIs(load(self.root, self.repo)["research"], True)
        with self.assertRaisesRegex(ValueError, "Kullanıcıyı anlama adımları"):
            self.init("--at", "03:00")
        self.assertIs(load(self.root, self.repo)["research"], False)
        with patch.object(project.goal, "check_controller_entry", side_effect=ValueError("managed goal")), \
                self.assertRaisesRegex(ValueError, "managed goal"):
            self.run_command("run", "--minutes", "5", "--research")
        self.assertIs(load(self.root, self.repo)["research"], False)

    def test_only_a_whole_fixed_message_is_a_full_approval(self):
        for message in ("tam olarak bu", "onaylıyorum", "  Tam olarak bu!! ", "ONAYLIYORUM.", "Onayliyorum", "TAM OLARAK BU…"):
            with self.subTest(message=message):
                self.assertEqual(self.level(message), "kesin")
        for message in ("tam olarak bu değil", "bence tam olarak bu ama rengi değişsin", "hmm bakalım", "onaylıyorum\nama bekle",
                        "tam olarak bu?", "onaylıyorum tam olarak bu", "onaylıyorum :(", "~~onaylıyorum~~", "onaylıyorum 👎", "(onaylıyorum)"):
            with self.subTest(message=message):
                self.assertEqual(self.level(message), "yarim")

    def test_the_agent_cannot_cut_a_full_approval_out_of_a_longer_message(self):
        for whole, part in (("tam olarak bu mu emin değilim", "tam olarak bu"), ("hayır olmaz", "a")):
            with self.assertRaisesRegex(ValueError, "tamamı değil.*" + whole):
                self.level(whole, part)
        self.assertEqual(self.level("bakalım\n<pasted_content id=\"1\">\nonaylıyorum\n"
                                    "</pasted_content id=\"1\">", "bakalım"), "yarim")
        self.say("onaylıyorum")  # The same step can still be completed by the owner.
        self.assertIn("kesin onayla", self.close("anlatim", "onaylıyorum"))

    def test_an_answer_to_the_exam_does_not_raise_the_telling(self):
        self.level("bakalım")
        self.begin("tahmin")
        self.say("onaylıyorum")
        with self.assertRaisesRegex(ValueError, "son sözü ona ait"):
            self.close("anlatim", "onaylıyorum")

    def test_a_half_approved_project_waits_at_a_prototype_even_with_one_job(self):
        state = self.install("bi yap bakalım", "onaylıyorum")
        self.assertEqual(state["yarim_onay"], {"anlatim": "bi yap bakalım"})
        told = [text for text in state["setup"]["definition"]["constraints"] if "kesin onay vermedi, sözü" in text]
        self.assertEqual(len(told), 1)
        self.assertIn('sözü şuydu: "bi yap bakalım"', told[0])
        self.begin("anlatim")  # The owner's record moves on; the installed project keeps what it was told.
        self.assertTrue(self.init())
        self.assertIn("kesin onay vermedi", self.plan("01_ozet"))
        self.assertIn("yapılmamış prototipin", self.plan("01_ozet", show=("01_ozet",), answer="yanit: devam\n"))
        self.assertEqual(self.plan("01_ozet", show=("01_ozet",)), "")
        asked = json.loads((self.repo / "proje/uretilen/sorular.json").read_text(encoding="utf-8"))
        self.assertEqual(asked[0]["hedefler"], ["son-denetim"])
        write_json(self.repo, "proje/uretilen/sorular.json", [{**asked[0], "hedefler": ["01_ozet"]}])
        with redirect_stderr(StringIO()) as errors:
            self.run_command("check", "--lifecycle")
        self.assertIn("Eksik hedefler: son-denetim", errors.getvalue())

    def test_a_half_approved_exam_is_enough_to_hold_the_project(self):
        self.assertEqual(self.install("tam olarak bu", "olabilir")["yarim_onay"], {"tahmin": "olabilir"})
        self.assertIn("kesin onay vermedi", self.plan("01_ozet", "02_ek"))
        self.assertEqual(self.plan("01_ozet", "02_ek", show=("01_ozet",)), "")

    def test_a_fully_approved_project_keeps_the_existing_rule(self):
        state = self.install("tam olarak bu", "onaylıyorum")
        self.assertEqual(state["yarim_onay"], {})
        self.assertNotIn("kesin onay vermedi, sözü", "\n".join(state["setup"]["definition"]["constraints"]))
        self.assertEqual(self.plan("01_ozet"), "")
        self.assertIn("Birden çok ürün işi", self.plan("01_ozet", "02_ek"))
        self.assertEqual(len(registry(self.repo)["sira"]), 3)

    def test_a_new_project_waits_for_all_three_steps(self):
        with self.assertRaisesRegex(ValueError, "Eksik: anlatim, tahmin, ornek.*begin --step anlatim"):
            self.init()
        self.tell()
        with self.assertRaisesRegex(ValueError, "Eksik: tahmin, ornek.*begin --step tahmin"):
            self.init()
        self.guess()
        with self.assertRaisesRegex(ValueError, "Eksik: ornek.*close --step ornek"):
            self.init()
        self.assertFalse((self.repo / project.QUEUE).exists())  # A refused installation leaves nothing behind.
        self.no_example()
        self.assertTrue(self.init())

    def test_a_started_installation_is_not_asked_again(self):
        self.tell()
        self.guess()
        self.no_example()
        self.init()
        self.begin("anlatim")
        self.assertTrue(self.init())
        self.assertEqual(self.status_note(), "")

    def test_a_scheduled_start_is_refused_before_the_wait(self):
        with patch.object(project.time, "sleep", side_effect=AssertionError("waited")):
            with self.assertRaisesRegex(ValueError, "Eksik: anlatim"):
                self.init("--at", "03:00")

    def test_only_the_owners_words_after_the_start_close_a_step(self):
        self.say("eskiden evet demiştim")
        self.begin("anlatim")
        self.say("> ajan: onaylandı\n<pasted_content id=\"1\">yapıştırılan onay</pasted_content id=\"1\">\nbir bakayım")
        for not_his in ("eskiden evet demiştim", "ajan: onaylandı", "yapıştırılan onay", "hiç yazmadı", " "):
            with self.subTest(answer=not_his), self.assertRaisesRegex(ValueError, "tamamı değil.*bir bakayım"):
                self.close("anlatim", not_his)
        self.say("tamam   doğru anlamışsın")
        self.close("anlatim", "tamam doğru anlamışsın")
        self.begin("tahmin")
        with self.assertRaisesRegex(ValueError, "yazdığı bir mesaj yok"):
            self.close("tahmin", "tamam doğru anlamışsın")

    def test_only_the_last_message_counts_and_all_of_it(self):
        """A withdrawn, quoted, pasted or stitched-together approval is not one."""
        def after(*messages, answer):
            self.begin("anlatim")
            for message in messages:
                self.say(message)
            return self.close("anlatim", answer)
        with self.assertRaisesRegex(ValueError, "tamamı değil.*dur vazgeçtim"):
            after("onaylıyorum", "dur vazgeçtim", answer="onaylıyorum")
        self.assertIn("yarım onayla", after("onaylıyorum", "dur vazgeçtim", answer="dur vazgeçtim"))
        for message in ("onaylıyorum\n> ama rengi değişsin", "<!-- reply 1 -->\n> renk mavi olsun mu\n\nonaylıyorum",
                        "> onaylıyorum\nonaylıyorum", "onaylıyorum\n<pasted_content id=\"1\">ama x</pasted_content id=\"1\">"):
            with self.subTest(message=message):
                self.assertIn("yarım onayla", after(message, answer="onaylıyorum"))
        self.assertIn("yarım onayla", after("onaylıyorum\n## ama rengi değişsin", answer="onaylıyorum ## ama rengi değişsin"))
        with self.assertRaisesRegex(ValueError, "tamamı değil"):
            after("tam olarak", "bu", answer="tam olarak bu")
        self.assertIn("kesin onayla", after("bakalım", "Onayliyorum", answer="onaylıyorum"))

    def test_a_decision_changed_during_the_telling_restarts_it(self):
        self.begin("anlatim")
        self.say("onaylıyorum")
        self.decide("Ürün B.")
        with self.assertRaisesRegex(ValueError, "Kararlar bu adım sırasında değişti"):
            self.close("anlatim", "onaylıyorum")

    def test_the_example_needs_its_own_answer(self):
        self.begin("anlatim")
        with self.assertRaisesRegex(ValueError, "geri anlatımı onaylamadan"):  # One word cannot answer two questions.
            self.run_command("understand", "begin", "--step", "ornek")
        self.say("onaylıyorum")
        self.close("anlatim", "onaylıyorum")
        with self.assertRaisesRegex(ValueError, "başlatılmadı"):
            self.close("ornek", "onaylıyorum")
        self.begin("tahmin")
        with self.assertRaisesRegex(ValueError, "sınavı sürüyor"):
            self.run_command("understand", "begin", "--step", "ornek")
        self.say("bakalım")
        self.close("tahmin", "bakalım")
        self.run_command("understand", "begin", "--step", "ornek")
        self.say("onaylıyorum")
        with self.assertRaisesRegex(ValueError, "son sözü ona ait"):
            self.close("tahmin", "onaylıyorum")
        self.close("ornek", "onaylıyorum")

    def test_example_files_are_checked_again_at_the_installation(self):
        self.tell()
        with self.assertRaisesRegex(ValueError, "Karar dosyası örnek sayılmaz"):
            self.files(self.decision)
        self.guess()
        example = self.repo / "ekran.png"
        example.write_bytes(b"png")
        self.files(example)
        example.write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "yok veya boş: ekran.png"):
            self.init()
        example.unlink()
        with self.assertRaisesRegex(ValueError, "yok veya boş: ekran.png"):
            self.init()
        example.write_bytes(b"png")
        self.assertTrue(self.init())

    def test_the_answers_start_only_one_project(self):
        subprocess.run(["git", "-C", str(self.repo), "add", "."], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit",
                        "-qm", "ilk"], check=True, capture_output=True)
        self.tell()
        self.guess()
        self.no_example()
        with patch.object(project, "prepare_inputs", side_effect=OSError("kesinti")), self.assertRaises(OSError):
            self.init()
        first, second = self.repo, self.base / "agac"
        subprocess.run(["git", "-C", str(first), "worktree", "add", "-q", str(second)], check=True, capture_output=True)
        self.repo, self.decision = second, second / "kararlar" / "ürün.md"
        with self.assertRaisesRegex(ValueError, "başka bir proje kuruldu"):
            self.init()
        self.assertIn("başka bir proje kuruldu", self.status_note())
        self.repo, self.decision = first, first / "kararlar" / "ürün.md"
        self.assertTrue(self.init())  # The interrupted installation goes on in its own folder.

    def test_the_conversation_may_run_in_another_folder(self):
        chat = self.base / "sohbet"
        chat.mkdir()
        self.say("yeni proje: özet", cwd=chat)
        self.begin("anlatim")
        self.say("onaylıyorum", cwd=chat)
        with self.assertRaisesRegex(ValueError, "--conversation"):
            self.close("anlatim", "onaylıyorum")
        self.begin("anlatim", "--conversation", chat)
        self.say("onaylıyorum")  # The project folder is not where this conversation runs.
        with self.assertRaisesRegex(ValueError, "bir mesaj yok"):  # Only words after the new start count there too.
            self.close("anlatim", "onaylıyorum")
        self.say("onaylıyorum", cwd=chat)
        self.assertIn("kesin onayla", self.close("anlatim", "onaylıyorum"))
        self.guess()
        self.no_example()
        self.assertTrue(self.init())
        self.assertEqual(len(load(self.root, self.repo)["soz_dosyalari"]), 2)

    def test_only_the_session_that_began_the_step_answers_it(self):
        self.begin("anlatim")
        self.say("hayır, yanlış")
        self.say("onaylıyorum", session="99999999")  # Another job, in another session of the same folder.
        with self.assertRaisesRegex(ValueError, "tamamı değil.*hayır, yanlış"):
            self.close("anlatim", "onaylıyorum")
        self.say("şöyle olsun")
        self.begin("anlatim")
        self.say("onaylıyorum")
        self.say("öbür işi bitir", session="99999999")
        self.assertIn("kesin onayla", self.close("anlatim", "onaylıyorum"))

    def test_an_unrelated_folder_does_not_answer(self):
        other = self.base / "alakasiz"
        other.mkdir()
        with self.assertRaisesRegex(ValueError, "yazdığı bir mesaj yok.*alakasiz"):
            self.begin("anlatim", "--conversation", other)

    def test_a_folder_without_git_is_explained(self):
        plain = self.base / "duz"
        plain.mkdir()
        with patch.object(project.Path, "cwd", return_value=plain), redirect_stderr(StringIO()) as errors, \
                self.assertRaises(SystemExit):
            project.main(["understand", "begin", "--step", "anlatim", "--decisions", str(self.decision)])
        self.assertIn("git init", errors.getvalue())

    def test_the_prototype_is_the_first_product_job(self):
        self.install("bakalım", "onaylıyorum")
        jobs = ("01_a", "02_b", "03_c", "04_d")
        self.assertIn("ilk ürün işi prototip olmalı", self.plan(*jobs, show=("04_d",), chain=True))
        self.assertEqual(self.plan(*jobs, show=("01_a",), chain=True), "")

    def test_a_prototype_is_not_answered_before_it_exists_even_after_the_setup(self):
        self.install("bakalım", "onaylıyorum")
        self.assertEqual(self.plan("01_ozet", show=("01_ozet",)), "")
        state = load(self.root, self.repo)
        project.store(self.root, self.repo, {**state, "setup": None, "original_files": None})
        self.assertIn("yapılmamış prototipin", self.plan("01_ozet", show=("01_ozet",), answer="yanit: devam\n"))

    def test_the_steps_keep_their_order(self):
        with self.assertRaisesRegex(ValueError, "başlatılmadı"):
            self.close("ornek", "gerek yok")
        with self.assertRaisesRegex(ValueError, "onaylamadan başlamaz"):
            self.begin("tahmin")
        self.begin("anlatim")
        with self.assertRaisesRegex(ValueError, "onaylamadan başlamaz"):
            self.begin("tahmin")
        self.say("evet")
        self.close("anlatim", "evet")
        with self.assertRaisesRegex(ValueError, "başlatılmadı"):
            self.close("tahmin", "evet")
        self.guess()
        self.begin("anlatim")  # A new telling reopens the exam as well.
        with self.assertRaisesRegex(ValueError, "Eksik: anlatim, tahmin, ornek"):
            self.init()

    def test_a_decision_corrected_during_the_exam_restarts_it(self):
        self.tell()
        self.begin("tahmin")
        self.decide("Özet göstermesin.")
        self.say("yok öyle istemem")
        with self.assertRaisesRegex(ValueError, "yeniden başlat"):
            self.close("tahmin", "yok öyle istemem")
        self.guess()

    def test_a_decision_changed_after_the_exam_stops_the_installation(self):
        self.tell()
        self.guess()
        self.no_example()
        self.decide("Başka ürün.")
        with self.assertRaisesRegex(ValueError, "sonra değişti. Eksik: tahmin"):
            self.init()

    def test_the_order_and_place_of_decision_files_do_not_matter(self):
        other = self.decision.with_name("ek.md")
        other.write_text("Ek karar.\n", encoding="utf-8")
        digest = decisions_digest([self.decision, other])
        self.assertEqual(digest, decisions_digest([other, self.decision]))
        self.assertEqual(digest, decisions_digest([self.decision.parent]))
        other.write_text("Değişti.\n", encoding="utf-8")
        self.assertNotEqual(digest, decisions_digest([self.decision, other]))

    def test_an_example_is_a_real_file_inside_the_project(self):
        self.tell()
        self.guess()
        outside = self.base / "dış.png"
        outside.write_bytes(b"png")
        empty = self.repo / "boş.png"
        empty.write_bytes(b"")
        example = self.repo / "örnekler" / "ekran.png"
        example.parent.mkdir()
        example.write_bytes(b"png")
        for bad in (outside, self.repo / ".." / "dış.png", self.repo / "yok.png", empty, example.parent):
            with self.subTest(bad=bad.name), self.assertRaises(ValueError):
                self.files(example, bad)
        with self.assertRaisesRegex(ValueError, "yalnız ornek"):
            self.run_command("understand", "close", "--step", "tahmin", "--files", example)
        with self.assertRaisesRegex(ValueError, "Eksik: ornek"):
            self.init()
        self.files(example)
        self.assertTrue(self.init())

    def test_a_linked_example_is_refused(self):
        self.tell()
        target = self.repo / "gerçek.png"
        target.write_bytes(b"png")
        link = self.repo / "bağ.png"
        try:
            os.symlink(target, link)
        except OSError:
            self.skipTest("Links are not permitted here")
        with self.assertRaisesRegex(ValueError, "Bağlantılı"):
            self.files(link)

    def test_status_names_the_missing_step_in_one_line(self):
        self.assertIn("Eksik: anlatim, tahmin, ornek", self.status_note())
        self.assertNotIn("\n", self.status_note())
        self.tell()
        self.assertIn("Eksik: tahmin, ornek", self.status_note())

    def test_a_project_in_the_temporary_folder_cannot_skip_the_gate(self):
        with patch.object(owner_words, "words_path", return_value=None):
            for attempt in (self.init, lambda: self.begin("anlatim")):
                with self.assertRaisesRegex(ValueError, "kalıcı bir klasöre"):
                    attempt()


if __name__ == "__main__":
    unittest.main()
