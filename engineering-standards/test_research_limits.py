"""Research while a subscription is full, and a map of any length."""
from pathlib import Path
import subprocess
import time
import unittest
from unittest.mock import patch

import project_research as research
from project_plan import MAP, SOURCES
import review_session
from test_plan_files import MAP as TEXT
from test_project_research import CODE, Desk


# Written out here on purpose: leaving one out of the engine's own list must break a test.
CLOSED = ("features.apps=false", "features.plugins=false", "features.browser_use=false", "features.computer_use=false",
          "shell_environment_policy.ignore_default_excludes=false", "sandbox_workspace_write.exclude_tmpdir_env_var=true",
          "sandbox_workspace_write.exclude_slash_tmp=true")


class Limits(Desk):
    def test_codex_writes_only_in_its_folder_and_leaves_a_record_for_the_limit_reader(self):
        calls = []

        def run(argv, **options):
            calls.append((argv, options["cwd"], options["input"].decode()))
            Path(argv[argv.index("--output-last-message") + 1]).write_text('{"not": ""}', encoding="utf-8")
            return subprocess.CompletedProcess(argv, 0, b"", b"")
        with patch.object(review_session.subprocess, "run", side_effect=run):
            research.session(("codex", "gpt-6.2-sol"), "cli", "yönerge", "istek", self.repo, 9, "indir")
        for argv, place, said in calls:
            self.assertEqual((place, said, argv[argv.index("--model") + 1]), (self.repo, "yönerge\n\nistek", "gpt-6.2-sol"))
            self.assertEqual(argv[argv.index("--sandbox") + 1], "workspace-write")
            for option in ('approval_policy="never"', 'web_search="cached"', "sandbox_workspace_write.network_access=true", *CLOSED):
                self.assertIn(option, [value for before, value in zip(argv, argv[1:]) if before == "-c"])
            self.assertLessEqual({"--ignore-user-config", "--ignore-rules"}, set(argv))
            self.assertNotIn("--ephemeral", argv)
            # What the session itself is given and answers lies outside the folder it is judged by.
            self.assertFalse(Path(argv[argv.index("--output-last-message") + 1]).is_relative_to(self.repo))

    def test_a_reviewer_on_codex_gets_none_of_the_working_options(self):
        calls = []

        def run(argv, **options):
            calls.append(argv)
            Path(argv[argv.index("--output-last-message") + 1]).write_text('{"not": ""}', encoding="utf-8")
            return subprocess.CompletedProcess(argv, 0, b"", b"")
        with patch.object(review_session.subprocess, "run", side_effect=run):
            review_session.codex_call("cli", "istek", research.SCHEMA)
        self.assertEqual(calls[0][calls[0].index("--sandbox") + 1], "read-only")
        self.assertIn("--ephemeral", calls[0])
        self.assertFalse({"--ignore-rules", "--model", *CLOSED} & set(calls[0]))
        self.assertNotIn("sandbox_workspace_write", " ".join(calls[0]))

    def full(self, **hours):
        self.state.update(orchestrator="opus", limitler={name: time.time() + 3600 * value for name, value in hours.items()})

    def test_the_equal_takes_over_only_while_claude_is_full(self):
        for hours, chosen in (({}, "claude"), ({"codex": 1}, "claude"), ({"claude": 1}, "codex"), ({"claude": 1, "codex": 2}, "claude"),
                              ({"claude": 2, "codex": 1}, "codex"), ({"claude": -1}, "claude")):
            with self.subTest(hours):
                self.full(**hours)
                self.assertEqual(research.researcher(self.repo, self.state)[0], chosen)
        for hours in ({"claude": 1}, {"claude": 2, "codex": 1}):
            self.full(**hours)
            del self.state["orchestrator"]  # The user kept the project on Claude alone.
            with patch.object(research, "note_limit") as noted:
                self.assertEqual(research.researcher(self.repo, self.state)[0], "claude")
            noted.assert_not_called()

        def note(state, harness, repo, since):
            state["limitler"][harness] = time.time() + 7200
            return True
        self.full(claude=3)
        with patch.object(research, "note_limit", side_effect=note):  # Codex turns out to be full as well.
            self.assertEqual(research.researcher(self.repo, self.state)[0], "codex")
        self.assertIn("codex", self.state["limitler"])

    def test_on_codex_the_result_passes_the_same_checks(self):
        self.full(claude=1)

        def elsewhere(folder):
            self.work(folder)
            self.write("AGENTS.md", "x", folder)
        with self.assertRaisesRegex(ValueError, "dışına yazdı.*AGENTS.md"):
            self.gather(elsewhere)
        self.nothing_came()
        wrong = lambda folder: self.work(folder, TEXT.replace("toplam.js:2", "toplam.js:9"))
        with self.assertRaisesRegex(ValueError, "geçerli bir harita vermedi.*böyle bir satır yok"):
            self.gather(wrong, wrong)
        self.nothing_came()
        with patch("builtins.print") as said:
            self.gather(wrong, lambda folder: (self.work(folder), self.write(SOURCES + "/kasa/AGENTS.md", "talimat", folder)))
        self.assertIn("Araştırma Codex'te sürüyor: Claude aboneliği dolu.", [call.args[0] for call in said.call_args_list])
        self.assertEqual({name for name, _ in self.agents}, {"codex"})
        self.assertTrue((self.repo / SOURCES / "kasa/AGENTS.md.kaynak").is_file())
        self.assertIn("harita", self.state)

    def test_a_long_map_is_taken_as_it_is_in_one_session(self):
        text = TEXT.replace("yalnız ekran", "x" * 200_000)
        self.gather(lambda folder: self.work(folder, text))
        self.assertEqual(self.agents, [("claude", True)])
        self.assertEqual((self.repo / MAP).read_bytes(), text.encode())
        self.assertFalse(research.due(self.repo, self.state))

    def test_a_codex_that_does_not_work_tells_when_claude_opens(self):
        def broken(folder):
            raise ValueError("oturum kapalı")
        self.full(claude=1)
        opens = time.strftime("%d.%m %H:%M", time.localtime(self.state["limitler"]["claude"]))
        empty = lambda folder: None
        for steps in ((broken,), (empty, empty)):
            with self.assertRaisesRegex(ValueError, f"Claude {opens} açılıyor.*yine Codex'i dener.*run --no-research"):
                self.gather(*steps)
        self.full()
        with self.assertRaisesRegex(ValueError, "yeniden dener. Araştırmasız") as plain:
            self.gather(broken)
        self.assertNotIn("açılıyor", str(plain.exception))

    def test_a_map_that_is_a_link_is_not_followed(self):
        outside = self.repo / "disarida.md"
        outside.write_bytes(TEXT.encode())

        def step(folder):
            self.work(folder)
            (folder / MAP).unlink()
            try:
                (folder / MAP).symlink_to(outside)
            except OSError:
                self.skipTest("Bu Windows hesabı dosya bağlantısı kuramıyor.")
        with self.assertRaisesRegex(ValueError, "geçerli bir harita vermedi. Bağlantılı proje yolu"):
            self.gather(step, step)
        self.nothing_came()


if __name__ == "__main__":
    unittest.main()
