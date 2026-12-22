import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from hook_runtime import dispatch
from lifecycle.models import GOAL_ATTEMPT_ENV
import owner_words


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
        resumed = owner_words.session_guidance(self.root, "claude", {**payload, "source": "compact"})
        self.assertIn("Sürdürmeden önce", resumed)
        for text in (start, resumed):
            self.assertIn("çelişiyorsa kullanıcının sözü geçerlidir", text)
        with patch.dict(os.environ, {GOAL_ATTEMPT_ENV: "x"}):
            self.assertEqual(owner_words.session_guidance(self.root, "claude", payload), "")


if __name__ == "__main__":
    unittest.main()
