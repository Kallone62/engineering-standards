"""The research session: its own folder, a checked map, and the subscription limits every session obeys."""
import io
import json
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

import clean_session
import lifecycle as life
from lifecycle.review_evidence import capture
import project_escalation
import project_research as research
from project_inputs import existing_files
from project_plan import MAP, QUEUE, SOURCES, sha_file
from project_workers import capture_tree
import review_session
from test_plan_files import MAP as TEXT, PLANNING

CODE = SOURCES + "/kasa/src/toplam.js"


class Research(unittest.TestCase):
    def setUp(self):
        self.repo = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.git("init", "-q")
        self.write("karar.md", "Kasa tutsun.\n")
        self.write("urun.py", "x = 1\n")
        self.write(QUEUE, json.dumps({"kararlar": [{"path": "karar.md", "sha256": sha_file(self.repo / "karar.md"), "source": None}]}))
        self.state = {key: value for key, value in PLANNING.items() if key != "harita"}
        self.stored, self.prompts = [], []
        self.enterContext(patch.object(research, "note_limit", return_value=False))

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True, text=True, encoding="utf-8").stdout

    def write(self, name, text, base=None):
        path = (base or self.repo) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())

    def work(self, folder, text=TEXT):
        self.assertTrue(folder.name.startswith("engineering-review-"))  # Where usage_limits looks for a refused session.
        self.assertEqual((folder / "karar.md").read_text(encoding="utf-8"), "Kasa tutsun.\n")
        self.write(CODE, "// kasa\ntoplam += 1\n", folder)
        self.write(MAP, text, folder)

    def gather(self, *steps):
        """Each step is what one session does in its folder."""
        steps = list(steps)

        def session(agent, executable, system, prompt, folder, timeout):
            self.prompts.append(prompt)
            steps.pop(0)(folder)
            return {"not": "kısa not"}
        with patch.object(research, "session", side_effect=session):
            research.gather(self.repo, self.repo, self.state, ("claude", "sonnet"), "claude", time.monotonic() + 60,
                            lambda *args: self.stored.append(dict(args[2])))
        self.assertEqual(steps, [])

    def nothing_came(self):
        self.assertFalse((self.repo / "proje").exists())
        self.assertNotIn("harita", self.state)

    def test_the_map_and_the_sources_arrive_and_the_product_never_sees_the_code(self):
        self.assertTrue(research.due(self.repo, self.state))
        self.gather(self.work)
        self.assertFalse(research.due(self.repo, self.state))
        self.assertEqual(self.stored[-1]["harita"], PLANNING["harita"])
        self.assertTrue((self.repo / CODE).is_file())
        self.assertIn(MAP, self.git("status", "--porcelain", "-uall"))
        self.assertNotIn(".kaynaklar", self.git("status", "--porcelain", "-uall"))
        self.assertNotIn(CODE, existing_files(self.repo))  # What ownership is compared with.
        version = life.fingerprint(self.repo)
        package = capture(self.repo, "unborn", version)
        self.assertEqual(package["status"], "complete")
        self.assertEqual({row["path"] for row in package["untracked"]}, {QUEUE, "karar.md", "urun.py", MAP})
        self.write(CODE, "baska\n")
        self.assertEqual(life.fingerprint(self.repo), version)
        self.git("add", "-A")
        self.assertNotIn(".kaynaklar", self.git("ls-files"))

    def test_a_free_model_gets_the_sources_its_job_was_given_and_no_other(self):
        self.gather(self.work)
        other = SOURCES + "/kasa/[id].js"
        self.write(other, "x\n")
        names = lambda *given: self.git("ls-tree", "-r", "--name-only", "-z", capture_tree(self.repo, given)).split("\0")
        self.assertFalse([name for name in names() if name.startswith(SOURCES)])
        self.assertEqual([name for name in names(CODE) if name.startswith(SOURCES)], [CODE])
        self.assertEqual([name for name in names(other) if name.startswith(SOURCES)], [other])
        self.assertEqual(self.git("ls-files"), "")

    def test_research_is_repeated_only_when_the_map_is_no_longer_whole(self):
        self.gather(self.work)
        for off in ({**self.state, "research": False}, {**self.state, "setup": None}):
            self.assertFalse(research.due(self.repo, off))
        for name in (MAP, CODE):
            data = (self.repo / name).read_bytes()
            (self.repo / name).unlink()
            self.assertTrue(research.due(self.repo, self.state))
            (self.repo / name).write_bytes(data)
        self.write(MAP, TEXT + "\n")
        self.assertTrue(research.due(self.repo, self.state))

    def test_a_session_that_touched_anything_else_is_refused(self):
        def product(folder):
            self.work(folder)
            self.write("urun.py", "x = 2\n")

        def elsewhere(folder):
            self.work(folder)
            self.write("proje/PLAN.md", "plan", folder)
        for step, said in ((product, "urun.py"), (elsewhere, "proje/PLAN.md")):
            with self.subTest(said), self.assertRaisesRegex(ValueError, f"dışında dosya değişti.*{said}.*--no-research"):
                self.gather(step)
            self.nothing_came()

    def test_a_wrong_map_is_corrected_once_and_then_the_turn_stops(self):
        wrong = lambda folder: self.work(folder, TEXT.replace("lisans: MIT\n", ""))
        self.gather(wrong, self.work)
        self.assertIn("eksik lisans satırı", self.prompts[1])
        self.assertIn("harita", self.state)
        del self.state["harita"]
        (self.repo / MAP).unlink()
        for empty in (wrong, lambda folder: None):
            with self.assertRaisesRegex(ValueError, "geçerli bir harita vermedi.*kısa not.*--no-research"):
                self.gather(empty, empty)
            self.assertFalse((self.repo / MAP).exists())
            self.assertNotIn("harita", self.state)

    def test_a_session_cut_off_by_its_limit_is_neither_a_failure_nor_a_half_map(self):
        def cut(folder):
            self.work(folder)
            raise ValueError("Independent Claude session failed")
        with self.assertRaisesRegex(ValueError, "tamamlanmadı"):
            self.gather(cut)
        half = lambda folder: self.work(folder, TEXT[:60])
        with patch.object(research, "note_limit", return_value=True) as noted:
            self.gather(cut)
            self.gather(half)
        self.assertEqual([call.args[1] for call in noted.call_args_list], ["claude", "claude"])
        self.nothing_came()
        self.assertEqual(len(self.stored), 2)  # The time the subscription opens is kept.

    def test_the_researcher_is_chosen_like_every_other_agent(self):
        full = {"claude": time.time() + 3600}
        for state, harness, agent in (
                ({"orchestrator": "opus"}, "claude", ("claude", "sonnet")),
                ({"orchestrator": "opus", "limitler": full}, "claude", ("codex", "gpt-6.2-sol")),
                ({"orchestrator": "opus", "limitler": {**full, "codex": time.time() + 3600}}, "claude", ("claude", "sonnet")),
                ({"orchestrator": None, "limitler": full}, "claude", ("claude", "sonnet")),  # The user's one tool: the engine waits.
                ({"orchestrator": None}, "codex", ("codex", "gpt-6.2-sol"))):
            with self.subTest(state=state), patch.object(project_escalation, "note_limit"):
                self.assertEqual(research.researcher(self.repo, {"jobs": {}, **state}, harness), agent)
        with self.assertRaisesRegex(ValueError, "antigravity.*--no-research"):
            research.researcher(self.repo, {"jobs": {}}, "antigravity")

    def test_only_this_session_gets_the_web_and_a_folder_to_write_in(self):
        folder, calls = self.repo / "masa", []
        folder.mkdir()

        def run(argv, **options):
            calls.append((argv, options["cwd"]))
            if "exec" in argv:
                Path(argv[argv.index("--output-last-message") + 1]).write_text('{"not": ""}', encoding="utf-8")
            return subprocess.CompletedProcess(argv, 0, b'{"structured_output": {"not": ""}}', b"")
        with patch.object(review_session.subprocess, "run", side_effect=run):
            for agent in (("claude", "sonnet"), ("codex", "gpt-6.2-sol")):
                research.session(agent, "cli", "yönerge", "istek", folder, 9)
            review_session.codex_call("cli", "denetle", research.SCHEMA)
        (claude, place), (codex, codex_place), (review, _) = calls
        self.assertEqual((place, Path(codex_place)), (folder, folder))
        self.assertEqual(claude[claude.index("--tools") + 1], "Read,Write,Edit,Grep,Glob,Bash," + clean_session.WEB_TOOLS)
        rules = claude[claude.index("--allowedTools") + 1:]
        self.assertEqual((rules[:2], len(rules)), (["WebSearch", "WebFetch"], 4))
        self.assertTrue(rules[2].startswith("Edit(//") and rules[2].endswith("/masa/proje/HARITA.md)"), rules[2])
        self.assertEqual(rules[3], f"Bash({research.FETCH} *)")
        self.assertIn('web_search="live"', codex)
        self.assertIn("sandbox_workspace_write.network_access=true", codex)
        self.assertEqual((codex[codex.index("--sandbox") + 1], codex[codex.index("--model") + 1]), ("workspace-write", "gpt-6.2-sol"))
        self.assertNotIn("--ephemeral", codex)  # A refused session must leave the record its limit is read from.
        self.assertEqual(review[review.index("--sandbox") + 1], "read-only")
        self.assertIn("--ephemeral", review)
        self.assertNotIn("web_search", " ".join(review))

    def test_a_download_stays_among_the_sources_and_loses_its_instructions(self):
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as made:
            for name in ("depo-HEAD/src/a.py", "depo-HEAD/AGENTS.md", "depo-HEAD/.claude/settings.json", "depo-HEAD/.git/config",
                         "depo-HEAD/../../../../kacak.py"):
                made.writestr(name, "x")
        folder = self.repo / "masa"
        folder.mkdir()
        with patch.object(research.Path, "cwd", return_value=folder), patch("builtins.print"), \
                patch.object(research, "urlopen", side_effect=lambda *args, **kwargs: io.BytesIO(archive.getvalue())):
            research.download("https://github.com/a/depo/archive/HEAD.zip", "depo")
            for address, name in (("http://site.org/a", "a"), ("https://site.org/a", "../a"), ("file:///c:/a", "a")):
                with self.subTest(address), self.assertRaises(ValueError):
                    research.download(address, name)
        found = {path.relative_to(folder / SOURCES).as_posix() for path in folder.rglob("*") if path.is_file()}
        self.assertEqual(found, {"depo/src/a.py", "depo/AGENTS.md.kaynak", "depo/.claude.kaynak/settings.json"})
        self.assertFalse(list(self.repo.rglob("kacak.py")))


if __name__ == "__main__":
    unittest.main()
