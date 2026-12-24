"""Research while a subscription is full."""
from pathlib import Path
import subprocess
import time
import unittest
from unittest.mock import patch

import project_research as research
from project_plan import SOURCES
import review_session
from test_plan_files import MAP as TEXT
from test_project_research import CODE, Desk


class Limits(Desk):
    def test_codex_writes_only_in_its_folder_and_leaves_a_record_for_the_limit_reader(self):
        calls = []

        def run(argv, **options):
            calls.append((argv, options["cwd"], options["input"].decode()))
            Path(argv[argv.index("--output-last-message") + 1]).write_text('{"not": ""}', encoding="utf-8")
            return subprocess.CompletedProcess(argv, 0, b"", b"")
        with patch.object(review_session.subprocess, "run", side_effect=run):
            for fetch in ("indir", ""):
                research.session(("codex", "gpt-6.2-sol"), "cli", "yönerge", "istek", self.repo, 9, fetch)
        for (argv, place, said), web, network in zip(calls, ("cached", "disabled"), ("true", "false")):
            self.assertEqual((place, said, argv[argv.index("--model") + 1]), (self.repo, "yönerge\n\nistek", "gpt-6.2-sol"))
            self.assertEqual(argv[argv.index("--sandbox") + 1], "workspace-write")
            for option in ('approval_policy="never"', f'web_search="{web}"', f"sandbox_workspace_write.network_access={network}",
                           "sandbox_workspace_write.exclude_tmpdir_env_var=true", "features.apps=false", "--ignore-user-config", "--ignore-rules"):
                self.assertIn(option, argv)
            self.assertNotIn("--ephemeral", argv)
            # What the session itself is given and answers lies outside the folder it is judged by.
            self.assertFalse(Path(argv[argv.index("--output-last-message") + 1]).is_relative_to(self.repo))

    def full(self, **hours):
        self.state.update(orchestrator="opus", limitler={name: time.time() + 3600 * value for name, value in hours.items()})

    def test_the_equal_takes_over_only_while_claude_is_full(self):
        for hours, chosen in (({}, "claude"), ({"codex": 1}, "claude"), ({"claude": 1}, "codex"), ({"claude": 1, "codex": 2}, "claude"),
                              ({"claude": 2, "codex": 1}, "codex"), ({"claude": -1}, "claude")):
            with self.subTest(hours):
                self.full(**hours)
                self.assertEqual(research.researcher(self.repo, self.state)[0], chosen)
        self.state = {"limitler": {"claude": time.time() + 3600}}  # The user kept the project on Claude alone.
        self.assertEqual(research.researcher(self.repo, self.state)[0], "claude")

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


if __name__ == "__main__":
    unittest.main()
