"""The Claude review session: read-only, confined to the project, and never a partial answer."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import tomllib
import unittest
from unittest.mock import patch

import assurance
import clean_session
import lifecycle as life
import review_session

SCHEMA = assurance.string_schema(["fixture"])
REAL_RUN = subprocess.run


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

    def test_the_command_line_holds_nothing_a_caller_did_not_ask_for(self):
        head = ["claude", "-p", "--model", "sonnet", "--restricted", "--strict-mcp-config", "--disable-slash-commands", "--tools"]
        tail = ["--settings", '{"disableAllHooks":true}', "--system-prompt", "s", "--output-format", "json",
                "--json-schema", json.dumps(SCHEMA)]
        web = "WebSearch,WebFetch"
        for options, tools, more in (({}, "", []), ({"tools": "Read", "allowed": ["Read", "Edit"]}, "Read", ["--allowedTools", "Read", "Edit"]),
                                     ({"project": "/p"}, "Read,Grep,Glob," + web, ["--allowedTools", web, "--add-dir", "/p"])):
            with self.subTest(options=options):
                self.call(reply({"structured_output": {"fixture": "pass"}}), system="s", **options)
                self.assertEqual(self.run_call.args[0], [*head, tools, *tail, *more])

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


class AntigravitySession(unittest.TestCase):
    """The user's own rules, hooks, skills and connectors all lie in the home folder; the session gets another one."""

    def call(self, stdout=b'{"event":"result","result":{"status":"SUCCESS","structured_output":{"fixture":"pass"}}}\n', code=0, **options):
        def run(argv, **given):
            self.argv, self.given, home = argv, given, Path(given["env"]["USERPROFILE"])
            self.files = {path.relative_to(home).as_posix(): path.read_text(encoding="utf-8") for path in home.rglob("*") if path.is_file()}
            self.settings = json.loads(self.files[".gemini/antigravity-cli/settings.json"])
            self.check(home)
            if isinstance(stdout, Exception):
                raise stdout
            return subprocess.CompletedProcess(argv, code, stdout, b"")
        with patch.dict(os.environ, {"ANTIGRAVITY_LS_ADDRESS": "x", "GEMINI_HOME": "x", "JETSKI_APP_DATA_DIR": "x", "OPENAI_API_KEY": "x",
                                     "Github_Token": "x", "DB_PASSWORD": "x", "CLIENT_SECRET_ID": "x", "ZARARSIZ": "x"}), \
                patch.object(review_session.subprocess, "run", side_effect=run):
            return review_session.agy_call(Path("agy"), "İnceleme isteği", SCHEMA, system="Yönerge", **options)

    def check(self, home):
        pass

    def option(self, name):
        return self.argv[self.argv.index(name) + 1]

    def test_the_command_carries_the_isolation(self):
        self.assertEqual(self.call(timeout=9, model="m"), {"fixture": "pass"})
        self.assertLessEqual({"--no-server", "--disable-slash-commands"}, set(self.argv))
        self.assertEqual([self.option(name) for name in ("--agent", "--mode", "--model")], ["engineering", "accept-edits", "m"])
        self.assertFalse({"--dangerously-skip-permissions", "--continue", "--add-dir"} & set(self.argv))
        env = self.given["env"]
        self.assertEqual((env["HOME"], env["AGY_CLI_DISABLE_AUTO_UPDATE"]), (env["USERPROFILE"], "true"))
        self.assertNotEqual(Path(env["HOME"]), Path.home())
        self.assertFalse([name for name in env if name.upper().startswith(("ANTIGRAVITY_", "JETSKI_", "GEMINI_"))])
        self.assertFalse([name for name in env if any(word in name.upper() for word in ("KEY", "SECRET", "TOKEN", "PASSWORD"))])
        self.assertEqual({name.upper(): value for name, value in env.items()}["ZARARSIZ"], "x")
        self.assertEqual((self.settings["toolPermission"], self.settings["allowNonWorkspaceAccess"]), ("request-review", False))
        self.assertNotIn("İnceleme isteği", self.argv)
        self.assertEqual(json.loads(self.given["input"])["message"]["content"], "İnceleme isteği")
        self.assertEqual((self.given["timeout"], json.loads(self.files["schema.json"])), (9, SCHEMA))
        self.assertFalse(Path(env["HOME"]).exists())  # Nothing of the session stays behind.

    def gate(self, home, sent):
        hook, = json.loads((home / ".gemini/config/hooks.json").read_text(encoding="utf-8"))["engineering"]["PreToolUse"]
        self.assertEqual((hook["matcher"], hook["hooks"][0]["timeout"]), ("*", 30))
        done = REAL_RUN(hook["hooks"][0]["command"], shell=True, cwd=home / ".gemini/config", capture_output=True, input=sent)
        self.assertEqual(done.returncode, 0)
        return json.loads(done.stdout)["decision"]

    def test_without_a_folder_there_are_no_tools(self):
        said = {}

        def check(home):
            for name in ("finish", "search_web", "manage_task", "read_file", "run_command"):
                said[name] = self.gate(home, json.dumps({"toolCall": {"name": name, "args": {}}}).encode())
        self.check = check
        self.call()
        self.assertEqual(said.pop("finish"), "allow")
        self.assertEqual(set(said.values()), {"deny"})
        agent = self.files[".gemini/config/agents/engineering.md"]
        self.assertIn('excludeDefaultComponents: true\nsubagent: false\ntools: ["finish"]\n---\n\nYönerge', agent)
        self.assertEqual(set(self.settings["permissions"]["deny"]), {name + "(*)" for name in (
            "read_file", "write_file", "command", "read_url", "execute_url", "mcp")})
        self.assertNotIn("allow", self.settings["permissions"])
        self.assertEqual(list(Path(self.given["cwd"]).parts)[-1], "work")

    def test_with_a_folder_every_tool_call_passes_the_gate(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        said = {}

        def check(home):
            for name, args in (("read_file", {"Path": str(folder / "a.md")}), ("read_file", {"Path": str(folder.parent / "a.md")}),
                               ("run_command", {"CommandLine": "indir a"}), ("run_command", {"CommandLine": "indir a; whoami"})):
                said[name, *args.values()] = self.gate(home, json.dumps({"toolCall": {"name": name, "args": args}}).encode())
            # Antigravity runs the call of a hook that breaks, so whatever the gate cannot judge must be a refusal.
            for sent in (b"{}", b"metin", b"", b"\xff", b"\xef\xbb\xbf" + json.dumps({"toolCall": {"name": "finish"}}).encode(), b'{"toolCall":null}',
                         b'{"toolCall":{"name":"read_file","args":{"Path":1}}}', b'{"toolCall":{"name":"run_command","args":{"CommandLine":null}}}'):
                self.assertEqual(self.gate(home, sent), "deny", sent)
            gate = home / ".gemini/config/gate.py"
            gate.write_text(gate.read_text(encoding="utf-8").replace("import review_session", "import yokboyle"), encoding="utf-8")
            self.assertEqual(self.gate(home, b'{"toolCall":{"name":"finish"}}'), "deny")
        self.check = check
        self.call(folder=folder, writes="harita.md", commands=["indir [a-z]"])
        self.assertEqual(list(said.values()), ["allow", "deny", "allow", "deny"])
        self.assertEqual(self.settings["permissions"], {"allow": ["command(regex:indir [a-z])"]})
        self.assertEqual((self.settings["trustedWorkspaces"], self.settings["allowNonWorkspaceAccess"], self.settings["toolPermission"]),
                         ([str(folder)], False, "request-review"))
        self.assertIn('tools: ["finish", "search_web", "read_file", "write_file", "edit_file", "run_command"]\n',
                      self.files[".gemini/config/agents/engineering.md"])
        self.assertEqual(self.given["cwd"], folder)

    def test_the_gate_keeps_the_files_to_the_folder_and_writes_to_the_one_file(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        refused = lambda name, path: bool(review_session.agy_refusal({"name": name, "args": {"Path": path}}, folder, "h/m.md", []))
        inside, outside = (folder / "x/a.py").as_posix(), (folder / "../a.py").as_posix()
        for name, path, expected in (("read_file", inside, False), ("read_file", outside, True), ("read_file", "~/a", True),
                                     ("read_file", "file:///" + inside, True), ("read_file", "a.py", True), ("read_file", "", True),
                                     ("write_file", (folder / "h/m.md").as_posix(), False), ("edit_file", (folder / "h/m.md").as_posix(), False),
                                     ("write_file", inside, True), ("edit_file", outside, True), ("invoke_subagent", inside, True),
                                     ("read_url_content", inside, True), ("search_web", "", False), ("finish", "", False)):
            with self.subTest(name=name, path=path):
                self.assertEqual(refused(name, path), expected)

    def test_a_path_elsewhere_is_refused_without_touching_the_disk_or_the_network(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        inside = str(folder / "a.py")
        with patch.object(Path, "resolve", side_effect=AssertionError("yola bakıldı")):
            for path in ("//192.0.2.9/p/a", r"\\192.0.2.9\p\a", r"\\?\UNC\192.0.2.9\p\a", r"\\.\UNC\192.0.2.9\p\a", "//?/UNC/192.0.2.9/p/a",
                         r"\\.\PhysicalDrive0", "\\\\?\\" + inside, r"\\localhost\C$\a", str(folder.parent / "a")):
                for name in ("read_file", "write_file", "edit_file"):
                    self.assertTrue(review_session.agy_refusal({"name": name, "args": {"Path": path}}, folder, "a.py", []), path)

    def test_a_map_that_is_a_link_is_not_written(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        call = {"name": "write_file", "args": {"Path": str(folder / "h.md")}}
        self.assertFalse(review_session.agy_refusal(call, folder, "h.md", []))
        real = Path.resolve
        with patch.object(Path, "resolve", lambda path, *rest: folder.parent / "disari.md" if path.name == "h.md" else real(path, *rest)):
            self.assertTrue(review_session.agy_refusal(call, folder, "h.md", []))

    def test_a_failure_a_cut_or_an_empty_success_is_not_evidence(self):
        for stdout, code in ((b'{"event":"result","result":{"status":"SUCCESS","response":""}}\n', 0), (b"", 0),
                             (b'{"event":"result"}\n', 0), (b'{"event":"result","result":null}\n', 0), (b'{"event":"result","result":"x"}\n', 0), (b"{\n", 0),
                             (b'{"event":"result","result":{"status":"SUCCESS","structured_output":{}}}\n', 0),
                             (b'{"event":"result","result":{"status":"ERROR","structured_output":{"fixture":"pass"}}}\n', 0),
                             (b'{"event":"result","result":{"status":"SUCCESS","structured_output":{"fixture":"pass"}}}\n', 1),
                             (subprocess.TimeoutExpired(["agy"], 1), 0)):
            with self.subTest(stdout=stdout, code=code), self.assertRaises(ValueError) as caught:
                self.call(stdout, code)
            self.assertEqual(isinstance(caught.exception, review_session.TimedOut), isinstance(stdout, Exception))


class ToolErrors(unittest.TestCase):
    """What the tool itself said is part of the error, and nothing of it is lost."""
    TOO_LARGE = 'ERROR: {"error": {"message": "Input exceeds the maximum length of 1048576 characters.", "code": "input_too_large"}}'

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(life, "ROOT", self.root))

    def failure(self, call, stdout="", stderr="", code=1, result=None):
        def run(argv, **_):
            if result is not None:
                Path(argv[argv.index("--output-last-message") + 1]).write_text(result, encoding="utf-8")
            return subprocess.CompletedProcess(argv, code, stdout.encode(), stderr.encode())
        with patch.object(review_session.subprocess, "run", side_effect=run), self.assertRaises(review_session.ToolFailed) as caught:
            call(Path("x"), "İnceleme isteği", SCHEMA)
        return caught.exception

    def test_every_tool_tells_its_own_error(self):
        for call in (review_session.codex_call, review_session.claude_call, review_session.agy_call):
            for place in ("stderr", "stdout"):
                with self.subTest(call=call.__name__, place=place):
                    self.assertIn(self.TOO_LARGE, str(self.failure(call, **{place: self.TOO_LARGE})))
        self.assertFalse((self.root / "engineering-state").exists())

    def test_claude_says_its_error_inside_its_json_answer(self):
        for code in (0, 1):
            answer = json.dumps({"is_error": True, "result": "Prompt is too long", "usage": {"note": "u" * 2000}})
            self.assertIn(": Prompt is too long (", str(self.failure(review_session.claude_call, answer, code=code)))

    def test_claude_that_only_talks_is_shown_with_its_words(self):
        answer = json.dumps({"is_error": False, "result": "Bunu yapamam", "usage": {"note": "u" * 2000}})
        self.assertIn(": Bunu yapamam (", str(self.failure(review_session.claude_call, answer, code=0)))

    def test_a_long_output_is_whole_in_a_file_that_the_message_names(self):
        output = "user\nERROR: old\n" + "satır ığüş\n" * 5000 + self.TOO_LARGE + "\ntokens used\n12"
        said = str(self.failure(review_session.codex_call, stderr=output))
        self.assertIn(self.TOO_LARGE, said)
        self.assertNotIn("ERROR: old", said)
        self.assertLess(len(said), 1500)
        path = next((self.root / "engineering-state").iterdir())
        self.assertIn(path.as_posix(), said)
        self.assertEqual(path.read_text(encoding="utf-8"), output)

    def test_without_a_file_the_message_stays_short_and_says_so(self):
        with patch.object(life, "state_dir", side_effect=OSError("disk dolu")):
            said = str(self.failure(review_session.codex_call, stderr="ş" * 100000 + "SON"))
        self.assertLess(len(said), 1500)
        self.assertIn("SON", said)
        self.assertIn("yazılamadı: disk dolu", said)

    def test_only_the_newest_outputs_are_kept(self):
        for number in range(review_session.KEPT_OUTPUTS + 3):
            said = str(self.failure(review_session.codex_call, stderr=f"{number} " * 2000))
        kept = list((self.root / "engineering-state").iterdir())
        self.assertEqual(len(kept), review_session.KEPT_OUTPUTS)
        self.assertTrue(any(path.as_posix() in said for path in kept))

    def test_a_session_without_a_usable_answer_failed_too(self):
        for result in ("", "{", "[]"):
            said = self.failure(review_session.codex_call, stderr="ERROR: gerçek hata\nWarning: no last agent message", code=0, result=result)
            self.assertIn("ERROR: gerçek hata", str(said))
        self.assertIn("Credit balance is too low", str(self.failure(review_session.claude_call, "Credit balance is too low", code=0)))
        self.assertIn('{"event": bozuk', str(self.failure(review_session.agy_call, '{"event": bozuk', code=0)))
        for call in (review_session.codex_call, review_session.claude_call, review_session.agy_call):
            with self.assertRaises(review_session.ToolFailed):
                call(self.root / "yok.exe", "İnceleme isteği", SCHEMA)

    def test_an_old_error_line_is_not_taken_for_the_one_that_ended_the_session(self):
        def ended(old, last):
            return self.failure(review_session.codex_call, stderr=f"error: {old}\n" + "çıktı satırı\n" * 300 + last)
        real = ended("test_x", "stream disconnected before completion")
        self.assertIn("stream disconnected", str(real))
        self.assertNotIn("test_x", str(real))
        self.assertEqual(real.same, ended("test_y", "stream disconnected before completion").same)
        self.assertNotEqual(real.same, ended("test_x", "thread panicked").same)

    def test_an_error_in_an_unknown_form_is_shown_and_told_from_another(self):
        def node(error):
            return error + "\n    at a (file.js:1:2)\n    at b (file.js:3:4)\n\nNode.js v22.1.0"

        def body(code, text):
            return "unexpected response:\n" + json.dumps({"error": {"code": code, "message": text}}, indent=2)
        for before in ("", "çıktı satırı\n" * 300):
            for one, two, seen in ((node("TypeError: fetch failed"), node("SyntaxError: Unexpected token"), "TypeError: fetch failed"),
                                   (body(401, "bad key"), body(429, "quota"), "bad key"),
                                   ("2026-12-31 10:00:00 ERROR kota\nek satır", "2026-12-31 10:00:09 ERROR yetki\nek satır", "ERROR kota"),
                                   ("Warning: quota full", "Warning: login expired", "quota full")):
                with self.subTest(one=one, long=bool(before)):
                    first = self.failure(review_session.codex_call, stderr=before + one)
                    self.assertIn(seen, str(first))
                    if before:  # What the tool wrote long before its error does not count.
                        self.assertEqual(first.same, self.failure(review_session.codex_call, stderr="başka\n" + before + one).same)
                    self.assertNotEqual(first.same, self.failure(review_session.codex_call, stderr=before + two).same)

    def test_a_megabyte_without_a_space_does_not_hold_the_engine(self):
        for text in ("x" * 10 ** 6, "1" * 10 ** 6, "\\" * 10 ** 6, "ERROR: " + "1x" * 500000):
            started = time.perf_counter()
            self.failure(review_session.codex_call, stderr=text)
            self.assertLess(time.perf_counter() - started, 5)

    def test_places_times_and_identities_do_not_make_another_error(self):
        def same(stderr, code=1):
            return self.failure(review_session.codex_call, stderr=stderr, code=code).same
        text = ("2026-12-31T10:0{0}:00Z ERROR request req_a{0}b failed for 0198c0de-aaaa-bbbb-cccc-00000000000{0} pid 4{0}: "
                "wrote C:\\Users\\x\\Temp\\engineering-review-{1}\\result.json and /tmp/{1}/result.json after 1,04{0} characters")
        self.assertEqual(same(text.format(1, "abcd")), same(text.format(2, "wxyz")))
        self.assertEqual(same("günlük bir\n" * 500 + self.TOO_LARGE), same("başka günlük\n" * 700 + self.TOO_LARGE))
        self.assertNotEqual(same(self.TOO_LARGE), same("ERROR: model is overloaded"))
        for one, two in (("ERROR: 401", "ERROR: 500"), ("API Error: 500 Internal", "API Error: 503 Internal"),
                         *[["ERROR: " + json.dumps({"message": json.dumps({"code": code})}) for code in ("input_too_large", "invalid_api_key")]],
                         ('ERROR: {"status":400}', 'ERROR: {"status":500}')):
            self.assertNotEqual(same(one), same(two), one)
        for one, two in (("Reading prompt\n" + self.TOO_LARGE, "Reconnecting\nReconnecting\n" + self.TOO_LARGE + "\ntokens used\n1,234"),
                         ("ERROR: try again in 1 hour 2 minutes", "ERROR: try again in 58 minutes"),
                         ("ERROR: gave up after 431 ms, pid 412", "ERROR: gave up after 28 ms, pid 97"),
                         ('ERROR: {"duration_ms": 503}', 'ERROR: {"duration_ms": 12}'),
                         ("ERROR: request req_abcdef failed", "ERROR: request req_ghijkl failed"),
                         *[[f"ERROR: cannot read /tmp/{'a' * size} " + "çünkü " * 400 for size in (1, 90)]]):
            self.assertEqual(same(one), same(two), one[:80])
        self.assertNotEqual(same("", 1), same("", 2))


class PythonReviewer(unittest.TestCase):
    def test_every_way_it_gives_no_answer_is_a_failure_of_the_tool(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        reviewer = root / "reviewer.py"
        for body, seen in (("import sys; sys.exit('ERROR: patladı')", "patlad"), ("print('ERROR: kota')", "ERROR: kota"),
                           ("import time; time.sleep(60)", "timed out")):
            reviewer.write_text(body, encoding="utf-8")
            config = {"reviewer": {"path": str(reviewer), "sha256": assurance.digest(reviewer.read_bytes()), "timeout_seconds": 5}}
            with self.subTest(body=body), self.assertRaisesRegex(assurance.ToolFailed, seen):
                assurance.review(root / "proje", config, {"required": []})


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


class LargeProject(unittest.TestCase):
    """Only the reviewer of a large project may ask the map of its code, and only by reading."""
    ANSWER = {"verdict": "pass", "evidence": {"independent": "fixture"}, "findings": ""}
    MAP = {"codebase-memory-mcp": {"command": "C:\\harita\\cbm.exe", "env": {"KEY": "cok-gizli"}}}
    READS = ["list_projects", "search_graph", "trace_path", "check_index_coverage"]
    CLAUDE = ["denetci", "-p", "--model", "sonnet", "--restricted", "--strict-mcp-config", "--disable-slash-commands", "--tools",
              "Read,Grep,Glob,WebSearch,WebFetch", "--settings", '{"disableAllHooks":true}', "--system-prompt",
              review_session.CLAUDE_SYSTEM, "--output-format", "json", "--json-schema", "<sema>"]
    CODEX = ["denetci", "exec", "--ephemeral", "--ignore-user-config", "-c", "features.hooks=false", "-c", 'approval_policy="never"']
    CODEX_END = ["--sandbox", "read-only", "--skip-git-repo-check", "--output-schema", "<sema>", "--output-last-message", "<sonuc>", "-"]

    def setUp(self):
        self.repo = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        REAL_RUN(["git", "init", "-q", str(self.repo)], check=True)
        self.enterContext(patch.object(review_session.sys, "platform", "linux"))

    def files(self, count, ending=".dart"):
        for number in range(count):
            (self.repo / f"d{number}{ending}").write_text("x", encoding="utf-8")

    def review(self, kind, connectors=None, required=("independent",)):
        """The command line, the text and the environment of the session that gives the verdict."""
        def run(argv, **given):
            if argv[0] != "denetci":
                return REAL_RUN(argv, **given)
            self.argv, self.text, self.env = list(argv), given["input"].decode("utf-8"), given.get("env")
            for option, name in (("--json-schema", "<sema>"), ("--output-schema", "<sema>"), ("--output-last-message", "<sonuc>")):
                if option in argv:
                    self.argv[argv.index(option) + 1] = name
            if kind == "codex":
                Path(argv[argv.index("--output-last-message") + 1]).write_text(json.dumps(answer), encoding="utf-8")
            return reply({"structured_output": answer})
        answer = {**self.ANSWER, "evidence": {name: "fixture" for name in required}}
        request = {"required": list(required), "project": str(self.repo)}
        with patch.object(clean_session, "connectors", return_value=self.MAP if connectors is None else connectors), \
                patch.object(review_session.subprocess, "run", side_effect=run):
            assurance.codex_review(Path("denetci"), request, "bound", kind=kind)
        return self.argv, self.text, self.env

    def plain(self, kind):
        return ([*self.CLAUDE, "--allowedTools", "WebSearch,WebFetch", "--add-dir", str(self.repo)] if kind == "claude"
                else [*self.CODEX, *self.CODEX_END])

    def test_mobile_and_component_files_count_as_code(self):
        for ending in (".dart", ".vue", ".svelte"):
            with self.subTest(ending=ending):
                self.files(49, ending)
                self.assertFalse(clean_session.large_code(self.repo))
                (self.repo / ("son" + ending)).write_text("x", encoding="utf-8")
                self.assertTrue(clean_session.large_code(self.repo))
            for path in self.repo.glob("*" + ending):
                path.unlink()

    def test_a_small_project_is_reviewed_exactly_as_before(self):
        self.files(49)
        for kind in ("claude", "codex"):
            with self.subTest(kind=kind):
                argv, text, env = self.review(kind)
                self.assertEqual((argv, env), (self.plain(kind), None))
                self.assertNotIn("codebase-memory", text)

    def test_without_the_tool_or_without_a_code_change_a_large_project_is_too(self):
        self.files(50)
        for kind in ("claude", "codex"):
            for options in ({"connectors": {}}, {"required": ("learning",)}):
                with self.subTest(kind=kind, options=options):
                    argv, text, env = self.review(kind, **options)
                    self.assertEqual((argv, env), (self.plain(kind), None))
                    self.assertNotIn("codebase-memory", text)

    def test_an_unreadable_connector_list_does_not_stop_the_review(self):
        self.files(50)
        with patch.object(clean_session, "connectors", side_effect=ValueError("bozuk")):
            self.assertIsNone(clean_session.review_graph(self.repo))
        with patch.object(clean_session, "connectors", return_value=self.MAP):
            self.assertIsNone(clean_session.review_graph(self.repo / "yok"))

    def test_claude_gets_the_reading_tools_of_the_map_and_nothing_else(self):
        self.files(50)
        argv, text, env = self.review("claude")
        place = argv.index("--mcp-config")
        given = json.loads(argv[place + 1])["mcpServers"]
        variable = "ENGINEERING_CODEBASE_MEMORY_MCP_ENV_0"
        self.assertEqual(given, {"codebase-memory-mcp": {"command": "C:\\harita\\cbm.exe", "env": {"KEY": "${" + variable + "}"}}})
        self.assertEqual(env, {**os.environ, variable: "cok-gizli"})
        self.assertNotIn("cok-gizli", " ".join(argv) + text)
        self.assertEqual([*argv[:place], *argv[place + 2:]],
                         [*self.CLAUDE, "--allowedTools", "WebSearch,WebFetch", *("mcp__codebase-memory-mcp__" + name for name in self.READS),
                          "--add-dir", str(self.repo)])
        self.assertEqual(text.count("codebase-memory-mcp tools"), 1)

    def test_codex_gets_the_reading_tools_of_the_map_and_stays_read_only(self):
        self.files(50)
        argv, text, env = self.review("codex")
        self.assertEqual((argv[:len(self.CODEX)], argv[-len(self.CODEX_END):], env), (self.CODEX, self.CODEX_END, None))
        added = argv[len(self.CODEX):-len(self.CODEX_END)]
        self.assertEqual(set(added[::2]), {"-c"})
        self.assertEqual(tomllib.loads("\n".join(added[1::2])), {"mcp_servers": {"codebase-memory-mcp": {
            "command": "C:\\harita\\cbm.exe", "args": [], "enabled_tools": self.READS, "env_vars": ["CBM_CACHE_DIR", "CBM_RUNTIME_DIR"],
            "default_tools_approval_mode": "approve"}}})
        self.assertNotIn("cok-gizli", " ".join(argv) + text)
        self.assertEqual(text.count("codebase-memory-mcp tools"), 1)

    def test_codex_finds_a_map_whose_folder_only_the_connector_names(self):
        self.files(50)
        server = {"command": "cbm", "env": {"CBM_CACHE_DIR": "D:/ozel-harita", "CBM_EK": "ek-deger", "PATH": "baska", "API_KEY": "cok-gizli"}}
        with patch.dict(os.environ, {"CBM_CACHE_DIR": "C:/eski"}):
            argv, text, env = self.review("codex", {"codebase-memory-mcp": server})
            self.assertEqual(env, {**os.environ, "CBM_CACHE_DIR": "D:/ozel-harita", "CBM_EK": "ek-deger"})
        self.assertIn('mcp_servers.codebase-memory-mcp.env_vars=["CBM_CACHE_DIR", "CBM_RUNTIME_DIR", "CBM_EK"]', argv)
        for value in ("ozel-harita", "ek-deger", "cok-gizli"):
            self.assertNotIn(value, " ".join(argv) + text)

    def test_the_reviewer_leaves_the_map_of_another_folder_alone(self):
        self.files(50)
        for kind in ("claude", "codex"):
            with self.subTest(kind=kind):
                text = self.review(kind)[1]
                self.assertRegex(text, "only for the project whose root path is the folder under review")
                self.assertRegex(text, "another copy or a similarly named project, leave them out of this review and read the source files")

    def test_the_request_is_the_same_with_and_without_the_map(self):
        self.files(50)
        config = {"reviewer": {"kind": "claude", "path": "x", "sha256": "x"}}
        request = {"required": ["independent"], "project": str(self.repo)}
        bound = []
        for connectors in (self.MAP, self.MAP, {}):
            with patch.object(clean_session, "connectors", return_value=connectors), \
                    patch.object(assurance, "reviewer_path", return_value=Path("denetci")), \
                    patch.object(assurance, "claude_call", return_value=dict(self.ANSWER)):
                result = assurance.review(self.repo, config, request)
                bound.append((result["request_sha256"], result["response_sha256"]))
        self.assertEqual(len(set(bound)), 1)


if __name__ == "__main__":
    unittest.main()
