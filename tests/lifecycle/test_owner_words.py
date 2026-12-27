import json
import os
from pathlib import Path
import random
import re
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

import decisions
from hook_runtime import dispatch
from lifecycle.models import GOAL_ATTEMPT_ENV
import owner_words
import project
from project_runtime import load, snapshot


class OwnerWords(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root, self.repo = self.base / "installed", self.base / "Örnek Proje"
        self.root.mkdir()
        self.repo.mkdir()
        self.git("init", "-q")
        # The fixture itself lives in the temporary directory that real sessions never use.
        other = patch.object(owner_words.tempfile, "gettempdir", return_value=str(self.base / "tmp"))
        other.start()
        self.addCleanup(other.stop)

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True)

    def say(self, text, harness="claude", session="abcdef123456", cwd=None, **extra):
        cwd = str(cwd or self.repo)
        if harness == "antigravity":
            event = "PreInvocation"
            payload = {"workspacePaths": [cwd], "conversationId": session, "lastUserInput": text, "invocationNum": 0}
        else:
            event, payload = "UserPromptSubmit", {"cwd": cwd, "session_id": session, "prompt": text}
        return dispatch(harness, event, {**payload, **extra}, self.root, global_lifecycle=True)

    def files(self):
        return sorted((self.root / "owner-words").glob("*.md"))

    def words(self):
        return self.files()[0].read_text(encoding="utf-8")

    def test_every_harness_keeps_the_exact_words_without_registration(self):
        text = "kanka şunu\n\n> alıntı\nböyle istiyom   amk 👍"
        for harness in ("claude", "codex", "antigravity"):
            self.say(text, harness)
        self.assertEqual(len(self.files()), 1)
        self.assertEqual(self.words().count(text), 3)
        self.assertEqual(self.words().count("# Kullanıcının sözleri\n"), 1)
        for harness in ("claude", "codex", "antigravity"):
            self.assertRegex(self.words(), rf"## \d{{4}}-\d\d-\d\d \d\d:\d\d · {harness} · abcdef12\n")

    def test_nothing_is_written_into_the_project(self):
        self.say("söz")
        self.assertEqual([p.name for p in self.repo.iterdir()], [".git"])

    def test_messages_that_are_not_the_owners_are_left_out(self):
        self.say("<task-notification>bitti</task-notification>")
        self.say('<agent-message from="a1">rapor</agent-message>')
        self.say('<cross-session-message from="local_1" from-name="öteki sohbet">aktarım</cross-session-message>')
        self.say("Below is a conversation log from a Claude Code coding session. Create a summary")
        self.say("This is an app-generated request for a suggested next user message", "codex")
        self.say("[SYSTEM NOTIFICATION - NOT USER INPUT]")
        self.say("alt ajana verilen iş", agent_id="1")
        self.say("araç turu", "antigravity", invocationNum=1)
        with patch.dict(os.environ, {GOAL_ATTEMPT_ENV: "x"}):
            self.say("motorun yazdığı hedef")
        review = self.base / "tmp" / "review"
        review.mkdir(parents=True)
        self.say("denetim isteği", cwd=review)
        self.assertEqual(self.files(), [])

    def test_a_repeated_word_is_kept_but_a_redelivered_codex_turn_is_not(self):
        self.say("devam")
        self.say("devam")
        self.say("evet", "codex", turn_id="t1")
        self.say("evet", "codex", turn_id="t1")
        self.assertEqual((self.words().count("devam"), self.words().count("evet")), (2, 1))

    def test_secrets_are_masked_and_ordinary_words_are_not(self):
        secrets = ("sk-" + "a1B2" * 6, "ghp_" + "x9" * 12, "AIza" + "Q" * 24, "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0." + "s" * 43, "Gizli123")
        self.say(f"key {secrets[0]} {secrets[1]} {secrets[2]} {secrets[3]} şifre: {secrets[4]}\ntoken harcaması çok, şifre lazım mı")
        for secret in secrets:
            self.assertNotIn(secret, self.words())
        self.assertIn("token harcaması çok, şifre lazım mı", self.words())
        self.say("-----BEGIN RSA PRIVATE KEY-----\nabc123\n-----END RSA PRIVATE KEY-----\nsonra")
        self.assertNotIn("abc123", self.words())
        self.assertIn("sonra", self.words())

    def test_every_common_kind_of_secret_is_masked(self):
        value = "a1B2" * 9
        for said, kept in ((f"sk-ant-api03-{value}", "[gizli]"), (f"gho_{value}", "[gizli]"), (f"github_pat_{value}", "[gizli]"),
                           ("AKIAIOSFODNN7EXAMPLE", "[gizli]"), (f"xoxb-1234-{value}", "[gizli]"), (f"Bearer {value}", "Bearer [gizli]"),
                           (f"Authorization: Bearer ab+/{value}==", "Authorization: Bearer [gizli]"),
                           (f"Bearer {value}+/zz=", "Bearer [gizli]"),
                           ("Bearer abc+def/ghi==JKLmnop123", "Bearer [gizli]"), ("Bearer abc+def/123=", "Bearer [gizli]"), ("bearer dGhpcyBpcyBh+HRva2Vu/123==", "bearer [gizli]"),
                           ("Bearer dGhpcyBpcyBh/HRva2Vu123", "Bearer [gizli]"), ("Bearer 0123abcd4567ef89", "Bearer [gizli]"),
                           ("ŞİFRE: Gizli123", "ŞİFRE: [gizli]"), ("sifre:Gizli123", "sifre:[gizli]"), ("password=Gizli123", "password=[gizli]"),
                           ("parola: Gizli123", "parola: [gizli]"), ("postgres://ali:Gizli123@db.example:5432/x", "postgres://[gizli]@db.example:5432/x"),
                           ("redis://:Giz@li@db", "redis://[gizli]@db"),
                           ("postgresql://ali@sunucu:Gizli123@h/db", "postgresql://[gizli]@h/db"),
                           ("smtp://ben@gmail.com:Gizli123@smtp.gmail.com", "smtp://[gizli]@smtp.gmail.com"),
                           ("mongodb+srv://u:p%40ss@host/db", "mongodb+srv://[gizli]@host/db"),
                           ("https://user:tok_abc123XYZ@github.com/a/b.git", "https://[gizli]@github.com/a/b.git"),
                           ("postgres://u:Pa,ss1234@h/db", "postgres://[gizli]@h/db"), ("x://u:p'a\"s#s?1@h", "x://[gizli]@h"),
                           ("x://ali@sunucu:Gizli123@h", "x://[gizli]@h"), ("x://u:123456@h", "x://[gizli]@h"),
                           ("ftp://ali:12345@h", "ftp://[gizli]@h"), ("ftp://ali:80abc@h", "ftp://[gizli]@h")):
            with self.subTest(said):
                self.assertEqual(owner_words.without_secrets(f"şu {said} olsun"), f"şu {kept} olsun")
                self.assertEqual(owner_words.without_secrets(f"şu {kept} olsun"), f"şu {kept} olsun")

    def test_every_bearer_token_of_the_simple_rule_stays_masked(self):
        simple = re.compile(r"(?i)(?<=bearer )[A-Za-z0-9._\-]{12,}")
        for token in ("abcdefghijklmnopqrstuvwxyz", "mysupersecrettoken", "test_token_secret_key", "abcd-efgh-ijkl-mnop",
                      "correct-horse-battery-staple", "ABCDEFGHIJKL", "abcdefghijkl", "authentication", "0123456789ab", "a.b.c.d.e.f.g",
                      "abcdefgh1234/ijklmnop456", "abcdefghijkl+x", "abcdefghijklmn."):
            for word in ("Bearer", "bearer", "BEARER"):
                with self.subTest(token):
                    self.assertRegex(f"{word} {token}", simple)
                    self.assertEqual(owner_words.without_secrets(f"{word} {token} olsun"), f"{word} [gizli] olsun")

    def test_a_named_value_after_bearer_is_masked_whole(self):
        for said, kept in (("Authorization: Bearer token=Abc123xyz!Def456", "Authorization: Bearer token=[gizli]"),
                           ("Bearer password=Gizli+Parola!2026", "Bearer password=[gizli]"),
                           ("bearer api_key=AbCd1234EfGh@Zz99", "bearer api_key=[gizli]"),
                           ("Bearer secret=ab/Cd12+x==!son", "Bearer secret=[gizli]"), ("Bearer a/token=Abc123xyz!Def456", "Bearer a/token=[gizli]"),
                           ("Bearer a1+b/Token: Abc123xyz!Def456", "Bearer a1+b/Token: [gizli]"),
                           ("Bearer abcdefghijkl/token=Abc123xyz!Def456", "Bearer [gizli]/token=[gizli]")):
            with self.subTest(said):
                self.assertEqual(owner_words.without_secrets(said), kept)

    def test_nothing_the_first_rules_masked_is_ever_shown(self):
        # A fixed copy of the rules from before the second pass.
        first = (r"-----BEGIN [A-Z ]*PRIVATE KEY-----(?s:.*?)(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)",
                 r"\b(?:sk-|ghp_|gho_|ghs_|github_pat_|glpat-|xox[abprs]-|nvapi-|AIza|AKIA|hf_)[A-Za-z0-9_\-]{12,}",
                 r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]+", r"(?i)(?<=bearer )[A-Za-z0-9._\-]{12,}",
                 r"(?i)((?:api[_ -]?key|secret|token|password|passwd|parola|şifre|sifre)[\"']?\s*[:=]\s*[\"']?)([^\s\"',;]{6,})")
        parts = ("http://", "postgres://", "u:x", "ali:", "h:80", "localhost:3000", "/", "?", "&", "@", "ali@ornek.com", "bearer ", "Bearer ",
                 "token=", "password: ", "api_key=", "şifre:", "secret = ", "=", "+", "!", ",", '"', " ", " ", "abcdefghijkl", "Abc123xyz",
                 "Gizli", "sk-abcdefghijklmnop", "eyJhbGciOiJI.eyJzdWIiOiIx.abc", "olsun", "çalışma", "[gizli]")
        chance = random.Random(1)
        for _ in range(20000):
            text = "".join(chance.choices(parts, k=chance.randint(2, 9)))
            before = text
            for rule in first[:-1]:
                before = re.sub(rule, "[gizli]", before)
            before = re.sub(first[-1], r"\1[gizli]", before).replace("[gizli]", "")
            left = iter(before)  # What is shown now must be found, in order, in what was shown before.
            self.assertTrue(all(sign in left for sign in owner_words.without_secrets(text).replace("[gizli]", "")), text)
        said = "http://u:x?token=ab@cdefgh"
        self.assertEqual(owner_words.without_secrets(said), "http://u:x?token=[gizli]")
        self.assertEqual(decisions.clean("postgres://u:Gizli1@h/db").text, "- postgres://[gizli]@h/db")

    def test_ordinary_text_is_not_masked(self):
        for text in ("Şifre lazım mı, parola ne olsun?", "şifre: yok", "Bearer kullanalım mı", "Bearer token gönder", "Bearer auth", "Bearer abcdefghijk", "Bearer abc+def/12=",
                     "Bearer src/lib/auth2/very/long/path/to/the/token/reader", "bearer src/lib/auth/token_reader_v2.py",
                     "C:/Users/ali/proje/dosya.py", "commit " + "0123abcd" * 5, "550e8400-e29b-41d4-a716-446655440000",
                     '{"url":"http://host:80","mail":"ali@ornek.com"}', "http://example.com:8080?to=ali@ornek.com",
                     "http://localhost:3000,admin@ornek.com", "http://localhost:3000;admin@ornek.com", "bkz http://h:80#bolum@2",
                     "[site](http://localhost:3000)ali@ornek.com", "<http://h:80>ali@ornek.com",
                     "http://localhost:3000(admin@ornek.com)", "http://localhost:3000-ali@x.com", "http://localhost:3000.ali@x.com",
                     "http://localhost:3000’de:ali@x.com", "http://localhost:3000→ali@x.com", "http://localhost:3000&cc=ali@x.com",
                     "**http://localhost:3000**ali@x.com", "http://ali@h:80;b@c", "http://localhost:3000",
                     '{"url":"http://host","mail":"ali@ornek.com"}', "[site](http://host):ali@ornek.com", "<http://host>:ali@x.com",
                     "'http://host':ali@x.com", "http://a,b:ali@x.com", "{http://host}:ali@x.com", "[http://host]:ali@x.com", "http://h/a:b@c", "http://h/ali@b:c@d",
                     "https://github.com/a/b/issues/3", "http://localhost:3000/a@b", "ssh://git@github.com:22/a", "ali@example.com"):
            with self.subTest(text):
                self.assertEqual(owner_words.without_secrets(text), text)

    def test_a_long_message_is_masked_quickly(self):
        for text in ("a:" * 50000, "://" + "a:" * 20000, "://a:" * 20000, "bearer " + "a/" * 50000, "bearer " * 20000):
            started = time.monotonic()
            owner_words.without_secrets(text)
            self.assertLess(time.monotonic() - started, .5, text[:12])

    def test_worktrees_share_a_file_and_other_folders_do_not(self):
        self.git("-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-q", "--allow-empty", "-m", "ilk")
        self.git("worktree", "add", "-q", str(self.base / "agac"))
        plain = self.base / "duz"
        plain.mkdir()
        self.say("ana")
        self.say("ağaç", cwd=self.base / "agac")
        self.assertEqual(len(self.files()), 1)
        self.say("düz klasör", cwd=plain)
        self.assertEqual(len(self.files()), 2)

    def test_a_write_failure_never_blocks_the_owner(self):
        (self.root / "owner-words").write_text("dosya", encoding="utf-8")
        self.say("söz")

    def test_the_lead_is_told_where_the_words_are(self):
        payload = {"cwd": str(self.repo), "session_id": "abcdef123456"}
        first = owner_words.session_guidance(self.root, "claude", payload)
        self.assertIn("engineering/project-understanding.md", first)
        self.assertNotIn("owner-words", first)  # Nothing has been written yet.
        self.say("söz")
        start = owner_words.session_guidance(self.root, "claude", payload)
        self.assertIn(self.files()[0].as_posix(), start)
        self.assertNotIn("Örnek", start)  # Names chosen by a project never reach developer authority.
        self.assertIn('decisions.py" --liste "' + owner_words.decisions_path(self.files()[0]).as_posix(), start)
        self.assertNotIn("karar-arsivi", start)  # Named only once it exists, and never as something to read for today's work.
        archive = owner_words.archive_path(self.files()[0])
        archive.write_text("eski", encoding="utf-8")
        self.assertIn("Bugünkü iş için açma", owner_words.session_guidance(self.root, "claude", payload))
        archive.unlink()
        resumed = owner_words.session_guidance(self.root, "claude", {**payload, "source": "compact"})
        self.assertIn("Sürdürmeden önce", resumed)
        for text in (start, resumed):
            self.assertIn("çelişiyorsa kullanıcının sözü geçerlidir", text)
        with patch.dict(os.environ, {GOAL_ATTEMPT_ENV: "x"}):
            self.assertEqual(owner_words.session_guidance(self.root, "claude", payload), "")

    def test_a_finished_product_is_owed_until_the_owner_answers_after_it(self):
        self.say("tamam güzel")
        owner_words.owe_round(self.root, self.repo, "v1")
        guide = lambda: owner_words.session_guidance(self.root, "claude", {"cwd": str(self.repo)}) or ""
        self.assertIn("henüz anlatılmadı", guide())
        with self.assertRaisesRegex(ValueError, "yazdıkları arasında yok"):
            owner_words.close_round(self.root, self.repo, "tamam güzel")
        self.say("> ajan: bence bitti\nikonlar   olmamış")
        for not_his in ("ajan: bence bitti", "claude", " "):
            with self.assertRaises(ValueError):
                owner_words.close_round(self.root, self.repo, not_his)
        self.assertIn("henüz anlatılmadı", guide())
        owner_words.close_round(self.root, self.repo, "ikonlar olmamış")
        self.assertNotIn("henüz anlatılmadı", guide())
        owner_words.owe_round(self.root, self.repo, "v1")
        self.assertNotIn("henüz anlatılmadı", guide())
        owner_words.owe_round(self.root, self.repo, "v2")
        self.assertIn("henüz anlatılmadı", guide())

    def test_the_engine_owes_the_round_when_the_product_is_ready(self):
        state = {"harness": "claude", "setup": None, "plan": {"son": 1}, "original_files": None,
                 "remaining_seconds": 0, "release_version": "v1"}
        args = project.parser().parse_args(["run", "--minutes", "5"])
        (self.repo / "k.md").write_text("Karar.\n", encoding="utf-8")
        (self.repo / project.QUEUE).write_text(json.dumps({"kararlar": [{"path": "k.md", "sha256": "0" * 64}]}), encoding="utf-8")
        with patch.multiple(project, load=lambda *a: state, restore_publish=lambda *a: None,
                            drive=lambda *a, **k: {"status": "ready"}, ready_summary=lambda *a: "hazır"), \
                patch.object(project.goal, "check_controller_entry"), patch.object(project.goal, "lock"), \
                patch.object(project.life.assurance, "synchronize", return_value={"status": "synced"}), \
                patch.object(project.life, "vault_path"), patch("builtins.print"):
            self.assertEqual(project.execute(self.root, self.repo, args, 0), 0)
            self.assertIn("henüz anlatılmadı", owner_words.round_note(self.root, self.repo))
            self.say("gerek yok")
            told = project.parser().parse_args(["told", "--answer", "gerek yok"])
            self.assertEqual(project.execute(self.root, self.repo, told, 0), 0)
        self.assertEqual(owner_words.round_note(self.root, self.repo), "")

    def told(self, *argv):
        args = project.parser().parse_args(["told", *argv])
        with patch.object(project.goal, "check_controller_entry"), patch("builtins.print"):
            return project.execute(self.root, self.repo, args, 0)

    def fit(self):
        return snapshot(self.repo, load(self.root, self.repo))["uyum"]

    def test_the_owners_labels_are_counted_from_their_own_words(self):
        self.say("liste kafamdaki bu")
        owner_words.owe_round(self.root, self.repo, "v1")
        self.say("rapor tam kafamdaki, giriş benim değil")
        self.told("--answer", "rapor tam kafamdaki", "--label", "Kafamdaki bu", "Rapor", "rapor tam kafamdaki",
                  "--label", "bu benim değil", "Giriş", "giriş benim değil")
        row, = self.fit()
        self.assertEqual((row["surum"], row["sayilar"]), ("v1", {"kafamdaki bu": 1, "yeni fikir": 0, "bu benim değil": 1}))
        self.assertEqual(row["ekranlar"][1], {"ekran": "Giriş", "etiket": "bu benim değil", "soz": "giriş benim değil"})
        self.assertEqual(owner_words.round_note(self.root, self.repo), "")
        self.told("--answer", "rapor tam kafamdaki", "--label", "yeni fikir", "Rapor", "rapor tam kafamdaki")
        self.assertEqual([row["sayilar"]["yeni fikir"] for row in self.fit()], [1])  # The same product is counted once.
        owner_words.owe_round(self.root, self.repo, "v2")
        self.say("hepsi tamam")
        self.told("--answer", "hepsi tamam", "--label", "kafamdaki bu", "Rapor", "hepsi tamam")
        self.assertEqual([row["surum"] for row in self.fit()], ["v1", "v2"])

    def test_a_label_the_owner_did_not_give_is_refused_and_the_round_stays_open(self):
        self.say("eski söz")
        owner_words.owe_round(self.root, self.repo, "v1")
        self.say("> ajan: rapor kafandaki gibi\ngüzel")
        good = ("kafamdaki bu", "Rapor", "güzel")
        for labels, said in (([("kafamdaki bu", "Rapor", "rapor kafandaki gibi")], "Rapor: bu söz.*ona sor"), ([("kafamdaki bu", "Rapor", "eski söz")], "Rapor: bu söz"),
                             ([("kafamdaki bu", "Rapor", " ")], "Rapor: bu söz"), ([("kafamdaki bu", "Rapor", "e")], "Rapor: bu söz"),
                             ([("kafamdaki bu", "Rapor", "üz")], "Rapor: bu söz"), ([("kafamdaki bu", "Rapor", "...")], "Rapor: bu söz"), ([("harika", "Rapor", "güzel")], "Etiket şunlardan biri"),
                             ([("kafamdaki bu", " ", "güzel")], "her ekran adıyla"), ([good, ("yeni fikir", "rapor", "güzel")], "bir kez yazılır")):
            with self.subTest(labels), self.assertRaisesRegex(ValueError, said):
                self.told("--answer", "güzel", *(part for label in labels for part in ("--label", *label)))
        self.assertIn("henüz anlatılmadı", owner_words.round_note(self.root, self.repo))
        self.assertEqual(self.fit(), [])

    def test_one_sentence_may_label_several_screens(self):
        owner_words.owe_round(self.root, self.repo, "v1")
        self.say("Rapor ve giriş, ikisi de kafamdaki gibi!")
        self.told("--answer", "ikisi de", *(part for screen in ("Rapor", "Giriş") for part in ("--label", "kafamdaki bu", screen, "ikisi de kafamdaki gibi.")))
        self.assertEqual(self.fit()[0]["sayilar"]["kafamdaki bu"], 2)

    def round(self):
        return json.loads(owner_words.round_path(self.root, self.repo).read_text(encoding="utf-8"))

    def test_a_shape_changed_since_the_owner_heard_it_is_told_in_the_round(self):
        note = lambda: owner_words.round_note(self.root, self.repo)
        owner_words.owe_round(self.root, self.repo, "v1", "Kısa\nözet.", "Kısa özet.")
        self.assertNotIn("Şekil", note())
        self.say("tamam")
        self.told("--answer", "tamam")
        self.assertNotIn("anlatilan", self.round())
        owner_words.owe_round(self.root, self.repo, "v2", "Uzun özet.", "Kısa özet.")
        owner_words.owe_round(self.root, self.repo, "v3", "Uzun özet.", "Kısa özet.")  # Nobody answered the second one.
        self.assertIn("Şekil değişti, yeni hâlini anlat", note())
        self.say("böyle iyi")
        self.told("--answer", "böyle iyi")
        self.assertEqual((note(), self.round()["anlatilan"]), ("", {"metin": "Uzun özet.", "cevap": "böyle iyi", "surum": "v3"}))
        owner_words.owe_round(self.root, self.repo, "v4", "Uzun özet.", "Kısa özet.")
        self.assertNotIn("Şekil", note())
        owner_words.owe_round(self.root, self.repo, "v5", "", None)  # A project that has none.
        self.assertNotIn("Şekil", note())

    def test_the_round_closes_without_labels(self):
        owner_words.owe_round(self.root, self.repo, "v1")
        self.say("gerek yok")
        self.told("--answer", "gerek yok")
        self.assertEqual((owner_words.round_note(self.root, self.repo), self.fit()), ("", []))

    def test_the_lead_is_sent_to_the_valid_decisions_first(self):
        self.say("prototipte beklesin")
        guide = lambda: owner_words.session_guidance(self.root, "claude", {"cwd": str(self.repo)})
        listed = owner_words.decisions_path(self.files()[0])
        self.assertIn(listed.as_posix() + " (henüz yok", guide())
        listed.write_text("- Beklesin", encoding="utf-8")
        self.assertIn(listed.as_posix() + ". " + owner_words.FIND_DECISION, guide())


if __name__ == "__main__":
    unittest.main()
