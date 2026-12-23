import json
from pathlib import Path
import tempfile
import tomllib
import unittest
from unittest.mock import patch

import clean_session
from project_inputs import setup_definition
import project_repairs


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
            self.root, {"harness": "claude", "desk": clean_session.desk(self.base, row, {})})
        settings, servers = (json.loads(Path(argv[argv.index(name) + 1]).read_text(encoding="utf-8"))
                             for name in ("--settings", "--mcp-config"))
        return argv, env, settings, servers["mcpServers"]

    def test_a_plain_job_gets_an_empty_desk_and_keeps_the_users_prohibitions(self):
        argv, env, settings, servers = self.options({"id": "a", "araclar": []})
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
        told = " ".join(clean_session.with_choices(self.base, {"constraints": []}, row, {})["constraints"])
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
        for expected in ("yazim", "Verilebilecek araçlar: context7, playwright.", "web'e çıkamaz", "Varsayılan yeterse araclar alanını yazma"):
            self.assertIn(expected, text)

    def test_every_role_has_its_own_usual_desk(self):
        servers = {name: {"command": name} for name in ("context7", "playwright", "codebase-memory-mcp")}
        rows = {"metin": {"id": "metin"}, "ekran": {"id": "ekran", "araclar": ["context7", "playwright"]},
                "onarim": {"id": "onarim", "tur": "duzeltme", "depends_on": ["ekran"]},
                "eski": {"id": "eski", "araclar": ["context7", "web"]},
                "denetim": {"id": "denetim", "tur": "ara-denetim", "araclar": ["web"]}, "bos": {"id": "bos", "araclar": []},
                "son": {"id": "son", "tur": "son-denetim"}}
        with patch.object(clean_session, "connectors", return_value=servers), \
                patch.object(clean_session, "large_code", return_value=False) as large:
            tools = {name: clean_session.tools_of(self.base, row, rows) for name, row in rows.items()}
            self.assertEqual(tools, {"metin": ["context7"], "ekran": ["context7", "playwright"], "bos": [],
                                     "onarim": ["context7", "playwright"], "eski": ["context7"], "denetim": ["web"], "son": ["playwright"]})
            del rows["ekran"], rows["onarim"]
            self.assertEqual(clean_session.tools_of(self.base, rows["son"], rows), [])
            self.assertEqual(clean_session.tools_of(self.base, None, {}), [])
            large.return_value = True
            self.assertEqual(clean_session.tools_of(self.base, None, {}), ["codebase-memory-mcp"])
        with patch.object(clean_session, "connectors", return_value={}):
            self.assertEqual(clean_session.tools_of(self.base, {"id": "metin"}, rows), [])  # Nothing connected, nothing promised.

    def test_the_browser_starts_empty_and_leaves_nothing_in_the_project(self):
        servers = self.options({"id": "a", "araclar": ["playwright"]})[3]
        self.assertEqual(servers["playwright"]["args"],
                         ["p", "--isolated", "--output-dir", str(self.root / "engineering-state" / "browser")])

    def test_codex_is_lent_the_same_browser_for_its_session_only(self):
        row = {"id": "a", "araclar": ["context7", "playwright"]}
        argv, env = clean_session.session_options(
            self.root, {"harness": "codex", "desk": clean_session.desk(self.base, row, {})})
        self.assertEqual((env, argv[::2]), ({}, ("-c",) * 4))
        given = tomllib.loads("\n".join(argv[1::2]))["mcp_servers"]
        self.assertEqual(list(given), ["playwright"])
        self.assertEqual((given["playwright"]["command"], given["playwright"]["default_tools_approval_mode"]), ("npx", "approve"))
        self.assertEqual(given["playwright"]["args"],
                         ["p", "--isolated", "--output-dir", str(self.root / "engineering-state" / "browser")])

    def test_web_is_opened_for_the_planner_who_does_research_and_never_for_a_job(self):
        with patch.object(clean_session, "large_code", return_value=False):
            planner = project_repairs.job_desk(self.base, {"research": True, "setup": {
                "definition": {"acceptance_criteria": {"arastirma": "x"}}}}, "@kurulum", {})
        argv, _ = clean_session.session_options(self.root, {"harness": "claude", "desk": planner})
        settings, servers = (json.loads(Path(argv[argv.index(name) + 1]).read_text(encoding="utf-8")) for name in ("--settings", "--mcp-config"))
        self.assertTrue(argv[argv.index("--tools") + 1].endswith(",WebSearch,WebFetch"))
        self.assertIn("WebFetch", settings["permissions"]["allow"])
        self.assertEqual(servers, {"mcpServers": {}})
        argv, _, settings, _ = self.options({"id": "a", "araclar": ["web"]})  # A job from an older plan.
        self.assertNotIn("Web", argv[argv.index("--tools") + 1])
        self.assertNotIn("Web", json.dumps(settings["permissions"]))
        for desk, closed in ((planner, False), ({"araclar": [], "kayit": "x.md"}, True), ({"araclar": []}, False)):
            argv, _ = clean_session.session_options(self.root, {"harness": "codex", "desk": desk})
            self.assertEqual('web_search="disabled"' in argv, closed)


if __name__ == "__main__":
    unittest.main()
