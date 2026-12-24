"""The Claude review session: read-only, confined to the project, and never a partial answer."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import assurance
import review_session

SCHEMA = assurance.string_schema(["fixture"])


def reply(value, code=0):
    return subprocess.CompletedProcess(["claude"], code, json.dumps(value).encode(), b"")


class ClaudeSession(unittest.TestCase):
    def call(self, answer, **options):
        with patch.object(review_session.subprocess, "run", side_effect=[answer]) as run:
            try:
                return review_session.claude_call(Path("claude"), "İnceleme isteği", SCHEMA, **options)
            finally:
                self.run_call = run.call_args

    def test_reads_only_the_project_and_the_web_without_commands_or_hooks(self):
        self.assertEqual(self.call(reply({"structured_output": {"fixture": "pass"}}), project="/proje", timeout=9),
                         {"fixture": "pass"})
        argv = self.run_call.args[0]
        self.assertEqual(argv[argv.index("--tools") + 1], "Read,Grep,Glob,WebSearch,WebFetch")
        self.assertEqual(argv[argv.index("--allowedTools") + 1], "WebSearch,WebFetch")
        self.assertEqual(argv[argv.index("--add-dir") + 1], "/proje")
        self.assertIn("--restricted", argv)
        self.assertIn("--strict-mcp-config", argv)
        self.assertEqual(json.loads(argv[argv.index("--settings") + 1]), {"disableAllHooks": True})
        self.assertFalse([item for item in argv if "bypass" in item or "acceptEdits" in item])
        self.assertNotIn("İnceleme isteği", argv)
        self.assertEqual(self.run_call.kwargs["input"], "İnceleme isteği".encode())
        self.assertEqual(self.run_call.kwargs["timeout"], 9)
        self.assertNotEqual(self.run_call.kwargs["cwd"], Path("/proje"))

    def test_tools_given_with_a_project_leave_the_web_out(self):
        self.call(reply({"structured_output": {"fixture": "pass"}}), project="/proje", tools="Read,Grep,Glob")
        argv = self.run_call.args[0]
        self.assertEqual(argv[argv.index("--tools") + 1], "Read,Grep,Glob")
        self.assertEqual(argv[argv.index("--add-dir") + 1], "/proje")
        self.assertNotIn("--allowedTools", argv)

    def test_no_project_means_no_tools(self):
        self.call(reply({"structured_output": {"fixture": "pass"}}))
        argv = self.run_call.args[0]
        self.assertEqual(argv[argv.index("--tools") + 1], "")
        self.assertNotIn("--add-dir", argv)
        self.assertNotIn("--allowedTools", argv)

    def test_failure_timeout_or_free_text_is_not_evidence(self):
        for answer in (reply({"structured_output": {"fixture": "pass"}}, 1), reply({"result": "pass"}),
                       subprocess.TimeoutExpired(["claude"], 1)):
            with self.subTest(answer=answer), self.assertRaises(ValueError) as caught:
                self.call(answer)
            self.assertEqual(isinstance(caught.exception, review_session.TimedOut), isinstance(answer, subprocess.TimeoutExpired))


class CodexSession(unittest.TestCase):
    def test_only_a_call_without_tools_closes_the_commands_and_only_the_approved_one_keeps_the_web(self):
        def answer(argv, **_):
            Path(argv[argv.index("--output-last-message") + 1]).write_text('{"fixture": "pass"}', encoding="utf-8")
            return subprocess.CompletedProcess(argv, 0, b"", b"")
        for tools in (True, "read", False):
            with patch.object(review_session.subprocess, "run", side_effect=answer) as run:
                review_session.codex_call(Path("codex"), "İnceleme isteği", SCHEMA, tools=tools)
            for closed in ('web_search="disabled"', *(f"features.{name}=false" for name in review_session.CODEX_TOOLS)):
                expected = tools != "read" if closed == "features.shell_tool=false" else True
                self.assertEqual(closed in run.call_args.args[0], tools is not True and expected)
            # The user's own "allow" rules would run a command outside the sandbox, and it needs no secret variables.
            for kept_out in ("--ignore-rules", "shell_environment_policy.ignore_default_excludes=false",
                             'shell_environment_policy.exclude=["*PASSWORD*"]'):
                self.assertEqual(kept_out in run.call_args.args[0], tools == "read")
            self.assertIn("read-only", run.call_args.args[0])
        self.assertLessEqual({"shell_tool", "apps", "browser_use", "computer_use", "multi_agent"}, set(review_session.CODEX_TOOLS))


    def test_a_session_cut_off_by_its_time_limit_is_told_from_one_that_failed(self):
        for answer, cut in ((subprocess.TimeoutExpired(["codex"], 1), True), (subprocess.CompletedProcess(["codex"], 1, b"", b""), False)):
            with patch.object(review_session.subprocess, "run", side_effect=[answer]), self.assertRaises(ValueError) as caught:
                review_session.codex_call(Path("codex"), "İnceleme isteği", SCHEMA)
            self.assertEqual(isinstance(caught.exception, review_session.TimedOut), cut)


class ClaudeReviewer(unittest.TestCase):
    def test_review_uses_the_approved_kind_and_keeps_its_verdict(self):
        request = {"required": ["independent"], "project": "/proje"}
        answer = {"verdict": "pass", "evidence": {"independent": "fixture"}, "findings": ""}
        with patch.object(assurance, "claude_call", return_value=answer) as claude, \
                patch.object(assurance, "codex_call") as codex:
            self.assertEqual(assurance.codex_review(Path("claude"), request, "bound", kind="claude")["verdict"], "pass")
            self.assertEqual(claude.call_args.kwargs["project"], "/proje")
            claude.return_value = {**answer, "verdict": "fail"}
            with self.assertRaises(ValueError):
                assurance.codex_review(Path("claude"), request, "bound", kind="claude")
            codex.assert_not_called()

    def test_confined_reviewer_gets_exactly_the_submitted_notes(self):
        vault = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        folder = vault / "knowledge" / "concepts"
        folder.mkdir(parents=True)
        (folder / "yeni.md").write_text("Öğrenim metni", encoding="utf-8")
        (folder / "baska.md").write_text("İlgisiz proje notu", encoding="utf-8")
        source = "knowledge/concepts/yeni.md"
        request = {"required": ["learning"], "project": "/proje", "vault": str(vault),
                   "notes": {source: hashlib.sha256((folder / "yeni.md").read_bytes()).hexdigest()}}
        answer = {"verdict": "pass", "evidence": {"learning": "fixture"}, "findings": ""}
        with patch.object(assurance, "claude_call", return_value=answer) as claude, \
                patch.object(assurance, "codex_call", return_value=answer) as codex:
            assurance.codex_review(Path("claude"), request, "bound", kind="claude")
            prompt = claude.call_args.args[1]
            self.assertIn("Öğrenim metni", prompt)
            self.assertNotIn("İlgisiz proje notu", prompt)
            assurance.codex_review(Path("codex"), request, "bound")
            self.assertNotIn("Öğrenim metni", codex.call_args.args[1])
            (folder / "yeni.md").write_text("Değişti", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "changed before review"):
                assurance.codex_review(Path("claude"), request, "bound", kind="claude")
            claude.assert_called_once()


if __name__ == "__main__":
    unittest.main()
