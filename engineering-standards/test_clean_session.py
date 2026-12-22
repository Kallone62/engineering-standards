import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import clean_session
from project_inputs import setup_definition


class CleanSession(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.home, self.root = self.base / ".claude", self.base / "kurulum"
        for folder in (self.home, self.root / "engineering-state", self.root / "skills" / "yazim"):
            folder.mkdir(parents=True)
        (self.root / "skills" / "yazim" / "SKILL.md").write_text("Kısa yaz.", encoding="utf-8")
        (self.home / "settings.json").write_text(json.dumps({
            "permissions": {"deny": ["Read(//c/gizli/**)"], "allow": ["Bash(git *)"]}, "modelSettings": {"m": 1},
            "enabledPlugins": {"kisisel": True},
            "hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": "kisisel"}]}]}}), encoding="utf-8")
        (self.base / ".claude.json").write_text(json.dumps({"mcpServers": {
            "context7": {"type": "http", "url": "https://x", "headers": {"KEY": "cok-gizli"}},
            "playwright": {"command": "npx", "args": ["p"]}}}), encoding="utf-8")
        for name, value in (("claude_home", lambda: self.home), ("SHELF", self.root / "skills")):
            change = patch.object(clean_session, name, value)
            change.start()
            self.addCleanup(change.stop)

    def options(self, row):
        argv, env = clean_session.session_options(
            self.root, {"harness": "claude", "desk": clean_session.desk(row)})
        settings, servers = (json.loads(Path(argv[argv.index(name) + 1]).read_text(encoding="utf-8"))
                             for name in ("--settings", "--mcp-config"))
        return argv, env, settings, servers["mcpServers"]

    def test_a_plain_job_gets_an_empty_desk_and_keeps_the_users_prohibitions(self):
        argv, env, settings, servers = self.options({"id": "a"})
        self.assertEqual((env, servers), ({}, {}))
        self.assertEqual(settings["permissions"], {"deny": ["Read(//c/gizli/**)"], "allow": ["Bash(git *)"]})
        self.assertEqual(settings["modelSettings"], {"m": 1})
        self.assertNotIn("enabledPlugins", settings)
        self.assertNotIn("kisisel", json.dumps(settings))
        self.assertIn("--engineering-standards", json.dumps(settings["hooks"]["Stop"]))
        self.assertIn(self.home.as_posix() + "/CLAUDE.md", settings["claudeMdExcludes"])
        for option in ("--strict-mcp-config", "--disable-slash-commands"):
            self.assertIn(option, argv)
        self.assertNotIn("--add-dir", argv)

    def test_only_the_chosen_skill_and_tool_are_opened_and_no_key_is_written(self):
        row = {"id": "a", "skiller": ["yazim"], "araclar": ["context7"]}
        argv, env, settings, servers = self.options(row)
        self.assertEqual(list(servers), ["context7"])
        self.assertEqual(list(env.values()), ["cok-gizli"])
        self.assertEqual(servers["context7"]["headers"], {"KEY": "${" + next(iter(env)) + "}"})
        for path in (self.root / "engineering-state").iterdir():
            self.assertNotIn("cok-gizli", path.read_text(encoding="utf-8"))
        self.assertIn("mcp__context7", settings["permissions"]["allow"])
        self.assertEqual(argv[argv.index("--add-dir") + 1], str(self.root / "skills" / "yazim"))
        told = " ".join(clean_session.with_choices({"constraints": []}, row)["constraints"])
        self.assertIn("yazim/SKILL.md", told)
        self.assertIn("context7", told)

    def test_unknown_names_are_refused_and_other_sessions_stay_as_they_are(self):
        for field in ("skiller", "araclar"):
            with self.assertRaisesRegex(ValueError, f"{field} alanında bulunmayan ad"):
                clean_session.chosen({"id": "a", field: ["uydurma"]})
        self.assertEqual(clean_session.session_options(self.root, {"harness": "claude"}), ((), {}))
        self.assertEqual(clean_session.session_options(self.root, {"harness": "codex", "desk": {}}), ((), {}))

    def test_the_orchestrator_knows_what_it_can_choose(self):
        text = setup_definition("init", None)["constraints"][0]
        for expected in ("yazim", "context7, playwright", "Çoğu iş hiçbirini istemez"):
            self.assertIn(expected, text)
        self.assertEqual(clean_session.desk(None)["araclar"], ["context7"])


if __name__ == "__main__":
    unittest.main()
