"""Research while a subscription is full, and a map of any length."""
import os
from pathlib import Path
import shutil
import subprocess
import time
import unittest
from unittest.mock import patch

import project_research as research
from project_plan import MAP, SOURCES
import review_session
from test_plan_files import MAP as TEXT
from test_project_research import Desk


# Written out here on purpose: leaving one out of the engine's own list must break a test.
CLOSED = ("features.apps=false", "features.plugins=false", "features.browser_use=false", "features.computer_use=false",
          "shell_environment_policy.ignore_default_excludes=false", "sandbox_workspace_write.exclude_tmpdir_env_var=true",
          "sandbox_workspace_write.exclude_slash_tmp=true")


PATHS = {"claude": "claude.exe", "codex": "codex.exe"}


class Limits(Desk):
    def broken(self, folder):
        raise ValueError("oturum kapalı")

    def test_research_asks_neon_and_the_readers_keep_helium(self):
        self.assertEqual(research.LANES["antigravity"], ("antigravity", "gemini-4-neon-high"))
        self.assertEqual(review_session.AGY_MODEL, "gemini-helium-high")

    def test_antigravity_goes_first_and_one_that_is_full_missing_or_broken_gives_way(self):
        three = {**PATHS, "antigravity": "antigravity.exe"}
        for hours, paths, steps, asked in (
                ({}, three, [self.work], ["antigravity"]),
                ({}, PATHS, [self.work], ["claude"]),
                ({"antigravity": 1}, three, [self.work], ["claude"]),
                ({"antigravity": 1, "claude": 1}, three, [self.work], ["codex"]),
                ({}, three, [self.broken, self.work], ["antigravity", "claude"]),
                ({}, three, [self.broken, self.broken, self.work], ["antigravity", "claude", "codex"]),
                ({"claude": 1}, three, [self.broken, self.work], ["antigravity", "codex"]),
                # A tool that cannot write an acceptable map is no use either, and leaves nothing to the next.
                ({}, three, [lambda folder: None, lambda folder: None, self.work], ["antigravity", "antigravity", "claude"]),
                ({}, three, [lambda folder: self.write("AGENTS.md", "x", folder), self.work], ["antigravity", "claude"])):
            with self.subTest(hours=hours, asked=asked):
                self.agents.clear()
                self.state.pop("harita", None)
                self.full(**hours)
                self.gather(*steps, paths=paths)
                self.assertEqual([name for name, _ in self.agents], asked)
                self.assertIn("harita", self.state)

    def test_when_every_tool_fails_the_reason_is_said_and_nothing_comes(self):
        self.full()
        with self.assertRaisesRegex(ValueError, "Araştırma oturumu tamamlanmadı: oturum kapalı"):
            self.gather(self.broken, self.broken, self.broken, paths={**PATHS, "antigravity": "antigravity.exe"})
        self.nothing_came()

    def test_antigravity_may_run_the_engine_commands_and_nothing_else(self):
        fetch = '& "C:/Program Files (x86)/py/python.exe" -B "m.py" "C:/gecici"'
        with patch.object(research.assurance, "agy_call", return_value={"not": ""}) as call:
            research.session(("antigravity", "gemini"), "agy", "yönerge", "istek", self.repo, 9, fetch)
        given = call.call_args.kwargs
        self.assertEqual((given["system"], given["folder"], given["writes"], given["timeout"]), ("yönerge", self.repo, MAP, 9))
        allowed = lambda line: not review_session.agy_refusal({"name": "run_command", "args": {"CommandLine": line}}, self.repo, MAP, given["commands"])
        for rest in (" https://github.com/a/b/archive/HEAD.zip b", ' "https://example.com/a.html" "b/a.html"', " --bak b", " --bak b/src toplam"):
            self.assertTrue(allowed(fetch + rest), rest)
        for line in ("whoami", fetch, *(fetch + rest for rest in (
                " http://a.com b", " https://a.com b; whoami", " https://a.com b | x", " https://a.com/$(whoami) b", " https://a.com `b",
                " https://a.com (whoami)", " https://a.com b\nwhoami", " --bak b (whoami)", " --bak b & whoami"))):
            self.assertFalse(allowed(line), line)

    def test_the_sources_can_be_listed_and_searched_with_line_numbers(self):
        self.write(SOURCES + "/kasa/a.js", "bir\nToplam iki\n")
        self.write(SOURCES + "/kasa/alt/b.js", "yok\n")
        with patch("builtins.print") as said:
            research.look(self.repo, "--bak", "kasa")
            research.look(self.repo, "--bak", "kasa", "toplam")
        self.assertEqual([call.args[0] for call in said.call_args_list],
                         [SOURCES + "/kasa/a.js", SOURCES + "/kasa/alt/b.js", SOURCES + "/kasa/a.js:2: Toplam iki"])
        for name in ("../../..", "yokboyle"):
            with self.assertRaises(ValueError):
                research.look(self.repo, "--bak", name)

    def test_the_search_does_not_follow_a_link_out_of_the_folder(self):
        folder, outside = self.repo / "is", self.repo / "disari"
        self.write(SOURCES + "/kasa/a.js", "gizli değil\n", folder)
        self.write("gizli.txt", "gizli\n", outside)
        if os.name == "nt":
            subprocess.run(["cmd", "/c", "mklink", "/J", str(folder / SOURCES / "kasa/jun"), str(outside)], check=True, capture_output=True)
        else:
            (folder / SOURCES / "kasa/jun").symlink_to(outside)
        with patch("builtins.print") as said:
            research.look(folder, "--bak", "kasa")
            research.look(folder, "--bak", "kasa", "gizli")
        self.assertEqual([call.args[0] for call in said.call_args_list], [SOURCES + "/kasa/a.js", SOURCES + "/kasa/a.js:1: gizli değil"])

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
                self.assertEqual(research.researcher(self.repo, self.state, PATHS)[0], chosen)
        for hours in ({"claude": 1}, {"claude": 2, "codex": 1}):
            self.full(**hours)
            del self.state["orchestrator"]  # The user kept the project on Claude alone.
            with patch.object(research, "note_limit") as noted:
                self.assertEqual(research.researcher(self.repo, self.state, {**PATHS, "antigravity": "agy.exe"})[0], "claude")
                self.assertIsNone(research.researcher(self.repo, self.state, PATHS, ["claude"]))
            noted.assert_not_called()

        def note(state, harness, repo, since):
            state["limitler"][harness] = time.time() + 7200
            return True
        self.full(claude=3)
        with patch.object(research, "note_limit", side_effect=note):  # Codex turns out to be full as well.
            self.assertEqual(research.researcher(self.repo, self.state, PATHS)[0], "codex")
        self.assertIn("codex", self.state["limitler"])

    def test_on_codex_the_result_passes_the_same_checks(self):
        self.full(claude=1)

        def elsewhere(folder):
            self.work(folder)
            self.write("AGENTS.md", "x", folder)
        with self.assertRaisesRegex(ValueError, "dışına yazdı.*AGENTS.md"):
            self.gather(elsewhere, paths={"codex": "codex.exe"})
        self.nothing_came()
        wrong = lambda folder: self.work(folder, TEXT.replace("toplam.js:2", "toplam.js:9"))
        with self.assertRaisesRegex(ValueError, "geçerli bir harita vermedi.*böyle bir satır yok"):
            self.gather(wrong, wrong, paths={"codex": "codex.exe"})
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

    def test_a_tool_that_does_not_work_leaves_the_research_waiting_for_a_full_one(self):
        three = {**PATHS, "antigravity": "antigravity.exe"}
        empty = lambda folder: None
        for hours, steps, failed, waited in (({"claude": 1}, (self.broken,), ["codex"], "claude"), ({"claude": 1}, (empty, empty), ["codex"], "claude"),
                                             ({"claude": 2, "codex": 1}, (self.broken,), ["antigravity"], "codex")):
            with self.subTest(hours=hours, steps=len(steps)):
                self.stored.clear()
                self.full(**hours)
                paths = three if "antigravity" in failed else PATHS
                self.gather(*steps, paths=paths)
                self.nothing_came()
                self.assertEqual((self.failed, len(self.stored)), (failed, 1))
                self.assertEqual(research.researcher(self.repo, self.state, paths, self.failed)[0], waited)
                self.state["limitler"].clear()  # After the wait the broken tool is not opened again.
                self.agents.clear()
                self.gather(self.work, paths=paths, failed=self.failed)
                self.assertEqual([name for name, _ in self.agents], ["claude"])
                del self.state["harita"]
                shutil.rmtree(self.repo / "proje")
        self.full()
        with self.assertRaisesRegex(ValueError, "yeniden dener. Araştırmasız"):
            self.gather(self.broken, self.broken)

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
