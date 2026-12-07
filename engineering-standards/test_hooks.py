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
            self.assertEqual(dispatch(harness, "Stop", {}, self.root)["decision"], "block")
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
        self.assertEqual(result["decision"], "block")
        self.assertIn("exit 3", result["reason"])
        path.write_text(json.dumps({"checks": [{"name": "pass", "argv": [sys.executable, "-c", "pass"]}]}))
        self.assertIn("not approved", dispatch("codex", "Stop", {}, self.root, manifest["checks_sha256"])["reason"])
        run("update", self.root, self.source, approve_checks=True)
        manifest = json.loads((self.root / "engineering" / "manifest.json").read_text())
        self.assertEqual(dispatch("codex", "Stop", {}, self.root, manifest["checks_sha256"]), {})

    def test_hook_config_missing_detected(self):
        self.install()
        (self.root / CONFIGS["codex"]).unlink()
        with self.assertRaises(ValueError):
            run("verify", self.root, self.source)
        run("update", self.root, self.source)
        run("verify", self.root, self.source)


if __name__ == "__main__":
    unittest.main()
