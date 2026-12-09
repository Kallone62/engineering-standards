import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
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
        ordered = "\n\n".join((self.source / name).read_text(encoding="utf-8") for name in NAMES)
        marker = "<!-- engineering-standards:context-complete -->"
        leaders = []
        for harness in ("claude", "codex", "antigravity"):
            for global_lifecycle in (False, True):
                for task in ("first user input", "second user input"):
                    with self.subTest(harness=harness, global_lifecycle=global_lifecycle, task=task):
                        payload = {"lastUserInput": task, "prompt": task, "model": task, "session_id": task}
                        result = dispatch(harness, "SessionStart", payload, self.root,
                                          global_lifecycle=global_lifecycle)
                        main = (result["injectSteps"][0]["ephemeralMessage"] if harness == "antigravity"
                                else result["hookSpecificOutput"]["additionalContext"])
                        self.assertTrue(main.endswith(ordered + "\n\n" + marker))
                        self.assertTrue(all(main.count(name) == 1 for name in NAMES))
                        self.assertNotIn(task, main)
                        leaders.append(main)
            worker = dispatch(harness, "SessionStart" if harness == "antigravity" else "SubagentStart",
                              {}, self.root)
            child = (worker["injectSteps"][0]["ephemeralMessage"] if harness == "antigravity"
                     else worker["hookSpecificOutput"]["additionalContext"])
            self.assertTrue(child.endswith("# " + NAMES[-1] + "\n\n\n" + marker))
            self.assertFalse(any(name in child for name in NAMES[:2]))
        self.assertEqual(len(set(leaders)), 1)

    def test_compaction_appends_current_data_only_to_the_lead_context(self):
        self.install()
        with patch("lifecycle.resume_context", return_value="current turn evidence") as resume:
            for harness in ("claude", "codex"):
                for event in ("SessionStart", "SubagentStart"):
                    normal = dispatch(harness, event, {}, self.root, global_lifecycle=True)
                    compact = dispatch(harness, event, {"source": "compact"}, self.root, global_lifecycle=True)
                    additional = normal["hookSpecificOutput"]["additionalContext"]
                    suffix = "\n\ncurrent turn evidence" if event == "SessionStart" else ""
                    self.assertEqual(compact["hookSpecificOutput"]["additionalContext"], additional + suffix)
            # The Antigravity protocol has no compact event, including for uncertain roles.
            for payload in ({}, {"lastUserInput": "work"}):
                normal = dispatch("antigravity", "SessionStart", payload, self.root, global_lifecycle=True)
                compact = dispatch("antigravity", "SessionStart", dict(payload, source="compact"),
                                   self.root, global_lifecycle=True)
                self.assertEqual(compact, normal)
            self.assertEqual(resume.call_count, 2)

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

    def test_exceptional_stop_fails_closed_without_continuation_loop(self):
        from unittest.mock import patch
        import lifecycle
        self.install()
        with patch.object(lifecycle,"dispatch",side_effect=RuntimeError("private error")):
            for harness,payload,decision in (
                    ("claude",{},"block"),("codex",{},"block"),
                    ("antigravity",{"fullyIdle":True,"lastUserInput":"work"},"continue")):
                result=dispatch(harness,"Stop",payload,self.root,global_lifecycle=True)
                self.assertEqual(result.get("decision"),decision)
                self.assertIn("unverified",result["reason"])
                self.assertNotIn("private error",json.dumps(result))
            repeat=dispatch("claude","Stop",{"stop_hook_active":True},self.root,global_lifecycle=True)
            self.assertIn("unverified",repeat["systemMessage"])
            repeat=dispatch("antigravity","Stop",{"fullyIdle":True,"executionNum":1},self.root,global_lifecycle=True)
            self.assertEqual(repeat["decision"],"stop")
            cancelled=dispatch("antigravity","Stop",{"terminationReason":"USER_CANCELED"},self.root,global_lifecycle=True)
            self.assertEqual(cancelled["decision"],"stop")

    def test_malformed_stop_payload_is_not_success(self):
        import subprocess,sys
        self.install()
        script=self.root/"engineering"/"hook_runtime.py"
        for harness,decision in (("claude","block"),("codex","block"),("antigravity","continue")):
            result=subprocess.run([sys.executable,str(script),"--engineering-standards",harness,"Stop"],
                                  input="{malformed",text=True,capture_output=True,timeout=10)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(json.loads(result.stdout)["decision"],decision)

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

    def test_windows_claude_hook_migrates_legacy_shell_command(self):
        import hook_config
        from pathlib import PureWindowsPath
        from unittest.mock import patch
        root = PureWindowsPath(r"C:\Users\Demo User\O'Neil\.engineering-standards")
        executable = r"C:\Program Files\Python\python.exe"
        legacy = {"type":"command","command":r"C:\Python\python.exe C:\old\engineering\hook_runtime.py --engineering-standards claude Stop"}
        unrelated = {"type":"command","command":"node unrelated.js"}
        existing = json.dumps({"hooks":{"Stop":[{"hooks":[legacy,unrelated]}]}})
        with patch.object(hook_config.os,"name","nt"), patch.object(hook_config.sys,"executable",executable):
            result = json.loads(hook_config.render(root,"claude",existing,global_lifecycle=True))
            for harness in ("codex","antigravity"):
                data=json.loads(hook_config.render(root,harness,None,global_lifecycle=True))
                group=data["engineering-standards" if harness=="antigravity" else "hooks"]
                entry=group["Stop"][0]
                handler=entry if harness=="antigravity" else entry["hooks"][0]
                self.assertNotIn("shell",handler)
                self.assertFalse(handler["command"].startswith("& "))
        self.assertEqual(result["hooks"]["Stop"][0]["hooks"],[unrelated])
        for event, entries in result["hooks"].items():
            managed=entries[-1]["hooks"][0]
            self.assertEqual(managed["shell"],"powershell")
            self.assertTrue(managed["command"].startswith("& '"+executable+"' "))
            self.assertIn("O''Neil",managed["command"])
            self.assertIn(" --engineering-standards ",managed["command"])
            self.assertIn("'"+event+"'",managed["command"])
            self.assertTrue(hook_config.owned(managed))

    def test_windows_claude_generated_command_runs_real_hook(self):
        import os, shutil, subprocess
        if os.name != "nt":
            self.skipTest("Native Windows PowerShell execution")
        powershell=shutil.which("pwsh") or shutil.which("powershell")
        self.assertIsNotNone(powershell, "Windows PowerShell required for native hook test")
        root=self.root/"path with spaces O'Neil"
        root.mkdir()
        run("install",root,self.source)
        handler=json.loads((root/CONFIGS["claude"]).read_text(encoding="utf-8"))["hooks"]["SessionStart"][0]["hooks"][0]
        self.assertEqual(handler["shell"],"powershell")
        proc=subprocess.run([powershell,"-NoProfile","-NonInteractive","-Command",handler["command"]],
                            input=b"{}",stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=30)
        self.assertEqual(proc.returncode,0,proc.stderr)
        output=json.loads(proc.stdout)
        self.assertTrue(all(name in json.dumps(output) for name in NAMES))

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
        outside = self.source / "ambient profiles"
        self.enterContext(patch.dict("os.environ", {"CODEX_HOME": str(outside / "codex"),
                                                     "CLAUDE_CONFIG_DIR": str(outside / "claude")}))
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
        self.assertFalse(outside.exists())

    def test_custom_profile_paths_install_verify_and_update(self):
        home = self.root
        root = home / ".engineering-standards"
        root.mkdir()
        codex = home.parent / "external codex"
        claude = home.parent / "external claude"
        codex.mkdir()
        (codex / "AGENTS.override.md").write_text("Personal rules", encoding="utf-8")
        claude.mkdir()
        settings = claude / "settings.json"
        settings.write_text('{"model":"sonnet"}', encoding="utf-8")
        with patch.object(Path, "home", return_value=home), patch.dict(
                "os.environ", {"CODEX_HOME": str(codex), "CLAUDE_CONFIG_DIR": str(claude)}):
            run("install", root, self.source, global_home=home)
            self.assertFalse((home / ".codex").exists())
            self.assertFalse((home / ".claude").exists())
            for directory, name in ((codex, "AGENTS.md"), (claude, "CLAUDE.md"),
                                    (codex, "AGENTS.override.md")):
                self.assertIn("Ortak mühendislik standardı", (directory / name).read_text(encoding="utf-8"))
            self.assertIn("Personal rules", (codex / "AGENTS.override.md").read_text(encoding="utf-8"))
            self.assertEqual(json.loads(settings.read_text(encoding="utf-8"))["model"], "sonnet")
            (codex / "hooks.json").unlink()
            with self.assertRaisesRegex(ValueError, "Missing or outdated hook"):
                run("verify", root, self.source, global_home=home)
            run("update", root, self.source, global_home=home)
            self.assertIn("Stop", json.loads((codex / "hooks.json").read_text(encoding="utf-8"))["hooks"])
            run("verify", root, self.source, global_home=home)

    def test_hook_config_missing_detected(self):
        self.install()
        (self.root / CONFIGS["codex"]).unlink()
        with self.assertRaises(ValueError):
            run("verify", self.root, self.source)
        run("update", self.root, self.source)
        run("verify", self.root, self.source)


if __name__ == "__main__":
    unittest.main()
