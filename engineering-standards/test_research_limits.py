"""Research while a subscription is full, and a map that is only too long."""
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
            for fetch in ("indir", ""):
                research.session(("codex", "gpt-6.2-sol"), "cli", "yönerge", "istek", self.repo, 9, fetch)
        for (argv, place, said), web, network in zip(calls, ("cached", "disabled"), ("true", "false")):
            self.assertEqual((place, said, argv[argv.index("--model") + 1]), (self.repo, "yönerge\n\nistek", "gpt-6.2-sol"))
            self.assertEqual(argv[argv.index("--sandbox") + 1], "workspace-write")
            for option in ('approval_policy="never"', f'web_search="{web}"', f"sandbox_workspace_write.network_access={network}", *CLOSED):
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

    def long(self, folder):
        self.work(folder, TEXT.replace("yalnız ekran", "x" * research.plan_files.MAP_CHARS))

    def rewrite(self, text):
        def step(folder):
            self.assertTrue(folder.name.startswith("engineering-review-"))
            self.assertEqual([path.name for path in folder.rglob("*") if path.is_file()], ["HARITA.md"])  # No source, no decision.
            self.write(MAP, text, folder)
        return step

    def test_a_map_that_is_only_too_long_is_shortened_and_the_sources_stay(self):
        self.gather(self.long, self.long, self.rewrite(TEXT))
        self.assertEqual(self.agents, [("claude", True), ("claude", True), ("claude", False)])
        self.assertEqual((self.repo / MAP).read_bytes(), TEXT.encode())
        self.assertTrue((self.repo / CODE).is_file())
        self.assertFalse(research.due(self.repo, self.state))

    def test_shortening_gets_one_correction_and_then_the_turn_stops(self):
        still = lambda folder: self.write(MAP, TEXT.replace("yalnız ekran", "y" * research.plan_files.MAP_CHARS), folder)
        broken = self.rewrite(TEXT.replace("toplam.js:2", "toplam.js:9"))
        for step, reason in ((still, "en çok 20000"), (broken, "böyle bir satır yok")):
            with self.assertRaisesRegex(ValueError, f"kısaltma da yetmedi.*{reason}.*--no-research"):
                self.gather(self.long, self.long, step, still if step is still else broken)
            self.nothing_came()
        self.gather(self.long, self.long, broken, self.rewrite(TEXT))
        self.assertIn("böyle bir satır yok", self.prompts[-1])

    def test_a_short_map_shows_the_very_sources_of_the_long_one(self):
        unfit = TEXT.index("## İşe yaramayanlar")
        kasa, defter = TEXT.index("## https://github.com/ornek/kasa"), TEXT.index("## https://github.com/baska/defter")
        for text, said in ((TEXT[:unfit], "düşen kaynak: site.org/belge"),
                           (TEXT[:kasa] + TEXT[defter:], "düşen kaynak: github.com/ornek/kasa"),
                           (TEXT.rstrip("\n") + "\n- `https://github.com/uydurma/depo`: yok\n", "haritada olmayan kaynak: github.com/uydurma/depo"),
                           (TEXT[:kasa] + TEXT[defter:].rstrip("\n") + "\n- `https://github.com/ornek/kasa`: yok\n",
                            "artık farklı görünen kaynak: github.com/ornek/kasa")):
            with self.subTest(said):
                with self.assertRaisesRegex(ValueError, f"kısaltma da yetmedi.*{said}.*--no-research"):
                    self.gather(self.long, self.long, self.rewrite(text), self.rewrite(text))
                self.assertIn(said, self.prompts[-1])
                self.nothing_came()

    def test_every_shortening_starts_from_the_whole_map(self):
        seen = []

        def step(after):
            def run(folder):
                seen.append((folder / MAP).read_text(encoding="utf-8"))
                after(folder)
            return run
        for spoil in (lambda folder: (folder / MAP).unlink(), self.rewrite("# yarım\n")):
            seen.clear()
            self.gather(self.long, self.long, step(spoil), step(self.rewrite(TEXT)))
            self.assertEqual(seen[0], seen[1])
            self.assertGreater(len(seen[1]), research.plan_files.MAP_CHARS)
        self.assertIn("harita", self.state)

    def test_codex_is_told_its_limits_when_it_shortens_too(self):
        self.gather(self.long, self.long, self.rewrite(TEXT))
        self.assertNotIn(research.CODEX_SHORTEN_RULE, self.systems[-1])
        (self.repo / MAP).unlink()
        self.full(claude=1)
        self.gather(self.long, self.long, self.rewrite(TEXT))
        self.assertEqual(self.agents[-1], ("codex", False))
        self.assertIn(research.CODEX_SHORTEN_RULE, self.systems[-1])

    def test_a_shortening_that_fails_for_another_reason_is_not_repeated(self):
        def broken(folder):
            raise ValueError("oturum kapalı")
        with self.assertRaisesRegex(ValueError, "kısaltan oturum tamamlanmadı: oturum kapalı.*--no-research"):
            self.gather(self.long, self.long, broken)
        self.assertEqual(len(self.agents), 3)
        self.nothing_came()

    def test_a_codex_that_does_not_work_tells_when_claude_opens(self):
        def broken(folder):
            raise ValueError("oturum kapalı")
        self.full(claude=1)
        opens = time.strftime("%d.%m %H:%M", time.localtime(self.state["limitler"]["claude"]))
        empty = lambda folder: None
        for steps in ((broken,), (self.long, self.long, broken), (empty, empty)):
            with self.assertRaisesRegex(ValueError, f"Claude {opens} açılıyor.*yine Codex'i dener.*run --no-research"):
                self.gather(*steps)
        self.full()
        with self.assertRaisesRegex(ValueError, "yeniden dener. Araştırmasız") as plain:
            self.gather(broken)
        self.assertNotIn("açılıyor", str(plain.exception))

    def test_a_short_map_that_is_a_link_is_not_followed(self):
        outside = self.repo / "disarida.md"
        outside.write_bytes(TEXT.encode())

        def step(folder):
            (folder / MAP).unlink()
            try:
                (folder / MAP).symlink_to(outside)
            except OSError:
                self.skipTest("Bu Windows hesabı dosya bağlantısı kuramıyor.")
        with self.assertRaisesRegex(ValueError, "kısaltma da yetmedi. Bağlantılı proje yolu"):
            self.gather(self.long, self.long, step, step)
        self.nothing_came()

    def test_decisions_changed_during_the_shortening_refuse_the_map(self):
        with self.assertRaisesRegex(ValueError, "kayıttan farklı: karar.md"):
            self.gather(self.long, self.long, lambda folder: (self.rewrite(TEXT)(folder), self.write("karar.md", "yeni\n")))
        self.nothing_came()

    def test_a_map_wrong_in_another_way_is_not_shortened(self):
        def both(folder):
            self.long(folder)
            (folder / CODE).unlink()
        with self.assertRaisesRegex(ValueError, "geçerli bir harita vermedi. .*dosya yok"):
            self.gather(both, both)
        self.nothing_came()

    def test_a_shortening_that_wrote_anything_else_is_refused(self):
        def step(folder):
            self.rewrite(TEXT)(folder)
            self.write(SOURCES + "/yeni.js", "x", folder)
        with self.assertRaisesRegex(ValueError, "dışına yazdı.*yeni.js"):
            self.gather(self.long, self.long, step)
        self.nothing_came()

    def test_a_shortening_cut_off_by_its_limit_goes_to_the_equal_or_waits(self):
        refused = []

        def cut(folder):
            refused.append(True)
            raise ValueError("limit")

        def note(state, harness, repo, since):
            full = bool(refused and refused.pop())
            if full:
                state["limitler"][harness] = time.time() + 600
            return full
        self.full()
        with patch.object(research, "note_limit", side_effect=note):
            self.gather(self.long, self.long, cut, cut)
            self.assertEqual(self.agents[2:], [("claude", False), ("codex", False)])
            self.nothing_came()
            self.assertEqual(set(self.stored[-1]["limitler"]), {"claude", "codex"})
            self.full()
            self.gather(self.long, self.long, cut, self.rewrite(TEXT))
        self.assertIn("harita", self.state)


if __name__ == "__main__":
    unittest.main()
