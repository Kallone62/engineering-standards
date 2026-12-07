import json
import tempfile
import unittest
from pathlib import Path
from install import NAMES, run
from hook_runtime import dispatch
from hook_config import CONFIGS


class HookTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.source = base / "source" / "docs"
        self.source.mkdir(parents=True)
        self.root = base / "target"
        self.root.mkdir()
        for name in NAMES:
            (self.source / name).write_text("# " + name + "\n", encoding="utf-8")

    def install(self):
        run("install", self.root, self.source)

    def test_context_by_role(self):
        self.install()
        for harness in ("claude", "codex"):
            main = json.dumps(dispatch(harness, "SessionStart", {}, self.root))
            child = json.dumps(dispatch(harness, "SubagentStart", {}, self.root))
            self.assertTrue(all(name in main for name in NAMES))
            self.assertIn(NAMES[-1], child)
            self.assertNotIn(NAMES[0], child)
        main = json.dumps(dispatch("antigravity", "SessionStart", {"lastUserInput": "work"}, self.root))
        self.assertTrue(all(name in main for name in NAMES))
        unknown = json.dumps(dispatch("antigravity", "SessionStart", {}, self.root))
        self.assertNotIn(NAMES[0], unknown)

    def test_gate_failure_and_loop_guard(self):
        self.install()
        (self.root / "engineering" / NAMES[0]).write_text("tampered", encoding="utf-8")
        for harness in ("claude", "codex"):
            result = dispatch(harness, "Stop", {}, self.root)
            self.assertEqual(result.get("decision"), "block", result)
            self.assertEqual(dispatch(harness, "Stop", {"stop_hook_active": True}, self.root), {})
        payload = {"fullyIdle": True, "lastUserInput": "work", "executionNum": 0}
        self.assertEqual(dispatch("antigravity", "Stop", payload, self.root)["decision"], "continue")
        for change in ({"executionNum": 1}, {"terminationReason": "USER_CANCELED"}):
            self.assertEqual(dispatch("antigravity", "Stop", dict(payload, **change), self.root)["decision"], "stop")

    def test_preserves_other_hooks(self):
        config = self.root / CONFIGS["claude"]
        config.parent.mkdir()
        other = {"hooks": [{"type": "command", "command": "echo user"}]}
        config.write_text(json.dumps({"hooks": {"Stop": [other]}, "other": True}))
        self.install()
        run("update", self.root, self.source)
        result = json.loads(config.read_text())
        self.assertTrue(result["other"])
        self.assertEqual(result["hooks"]["Stop"][0], other)
        self.assertEqual(len(result["hooks"]["Stop"]), 2)

    def test_configured_checks(self):
        import sys
        self.install()
        path = self.root / "engineering" / "checks.json"
        path.write_text(json.dumps({"checks": [{"name": "fail", "argv": [sys.executable, "-c", "raise SystemExit(3)"]}]}))
        unapproved = dispatch("codex", "Stop", {}, self.root)
        self.assertIn("not approved", unapproved["reason"])
        run("update", self.root, self.source, approve_checks=True)
        manifest = json.loads((self.root / "engineering" / "manifest.json").read_text())
        result = dispatch("codex", "Stop", {}, self.root, manifest["checks_sha256"])
        self.assertEqual(result.get("decision"), "block", result)
        self.assertIn("exit 3", result["reason"])
        path.write_text(json.dumps({"checks": [{"name": "pass", "argv": [sys.executable, "-c", "pass"]}]}))
        self.assertIn("not approved", dispatch("codex", "Stop", {}, self.root, manifest["checks_sha256"])["reason"])
        run("update", self.root, self.source, approve_checks=True)
        manifest = json.loads((self.root / "engineering" / "manifest.json").read_text())
        self.assertEqual(dispatch("codex", "Stop", {}, self.root, manifest["checks_sha256"]), {})

    def test_global_install(self):
        home = self.root
        root = home / ".engineering-standards"
        root.mkdir()
        existing = home / ".claude" / "CLAUDE.md"
        existing.parent.mkdir()
        existing.write_text("Existing user rules\n", encoding="utf-8")
        run("install", root, self.source, global_home=home)
        run("verify", root, self.source, global_home=home)
        self.assertIn("Existing user rules", existing.read_text(encoding="utf-8"))
        for relative in (".claude/settings.json", ".codex/hooks.json", ".gemini/config/hooks.json"):
            self.assertTrue((home / relative).is_file())
        for relative in (".claude/CLAUDE.md", ".codex/AGENTS.md", ".gemini/GEMINI.md"):
            self.assertIn((root.resolve() / "engineering").as_posix(), (home / relative).read_text(encoding="utf-8"))
        self.assertFalse((root / "AGENTS.md").exists())
        ag = json.loads((home / ".gemini/config/hooks.json").read_text())["engineering-standards"]
        self.assertEqual(ag["PreToolUse"][0]["matcher"], "*")
        self.assertIn("PreToolUse", ag["PreToolUse"][0]["hooks"][0]["command"])
        for relative in (".claude/settings.json", ".codex/hooks.json"):
            hooks = json.loads((home / relative).read_text())["hooks"]
            self.assertIn("PreToolUse", hooks)
            self.assertIn("PostToolUse", hooks)
        before = {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}
        run("install", root, self.source, global_home=home)
        self.assertEqual(before, {p: p.read_bytes() for p in home.rglob("*") if p.is_file()})

    def test_hook_config_missing_detected(self):
        self.install()
        (self.root / CONFIGS["codex"]).unlink()
        with self.assertRaises(ValueError):
            run("verify", self.root, self.source)
        run("update", self.root, self.source)
        run("verify", self.root, self.source)


if __name__ == "__main__":
    unittest.main()
