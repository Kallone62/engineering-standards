import io
import json
import os
from contextlib import redirect_stderr
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

import assurance
import hook_runtime
import owner_words
import reminders
import review_session

SOURCE = Path(__file__).resolve().parent
MARKS = [f"k00000{number}" for number in range(7)]
LIST = "# Geçerli kararlar\n\n" + "".join(f"- Karar {number}: \"kendi sözü\" (3 Mart) <!-- {mark} -->\n" for number, mark in enumerate(MARKS))
MESSAGE = "zemin rengini açık yapalım"
HOOK = """
import json, sys
sys.path.insert(0, sys.argv[1])
import hook_runtime, reminders
from pathlib import Path
reminders.__file__ = sys.argv[3]
print(json.dumps(hook_runtime.dispatch("claude", "UserPromptSubmit", json.load(sys.stdin), Path(sys.argv[2]), global_lifecycle=True)))
"""
WORKER = """
import ctypes, os, sys, time
sys.path.insert(0, {source!r})
import reminders
def ask(texts, message):
    end = time.monotonic() + 20  # A host that waits for the worker must fail the test, not hang it.
    while not os.path.exists("go") and time.monotonic() < end:
        time.sleep(.05)
    if os.name == "nt" and ctypes.windll.user32.IsWindowVisible(ctypes.windll.kernel32.GetConsoleWindow()):
        raise ValueError("visible window")
    return [2]
reminders.observe.__defaults__ = (ask,)
reminders.main()
"""


class Reminders(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.remove, folder)
        self.base = Path(folder.name).resolve()
        self.root, self.repo, self.temporary = self.base / "installed", self.base / "proje", self.base / "tmp"
        for path in (self.root, self.repo, self.temporary):
            path.mkdir()
        # The fixture itself lives in the temporary directory that real sessions never use.
        other = patch.object(tempfile, "gettempdir", return_value=str(self.temporary))
        other.start()
        self.addCleanup(other.stop)
        self.words = owner_words.words_path(self.root, "claude", {"cwd": str(self.repo)})
        self.words.parent.mkdir()
        owner_words.decisions_path(self.words).write_text(LIST, encoding="utf-8")
        self.popen = Mock()
        flags = {name: getattr(subprocess, name) for name in ("DEVNULL", "CREATE_NO_WINDOW", "CREATE_NEW_PROCESS_GROUP") if hasattr(subprocess, name)}
        double = patch.object(reminders, "subprocess", Mock(Popen=self.popen, **flags))
        double.start()
        self.addCleanup(double.stop)

    def remove(self, folder):
        """Windows keeps a folder while a worker that is just ending still stands in it."""
        for attempt in range(100):
            try:
                return folder.cleanup()
            except PermissionError:
                if attempt == 99:
                    raise
                time.sleep(.05)

    def switch_on(self):
        reminders.switch_path(self.words).touch()

    def say(self, text, harness="claude", cwd=None, **extra):
        cwd = str(cwd or self.repo)
        if harness == "antigravity":
            event, payload = "PreInvocation", {"workspacePaths": [cwd], "conversationId": "abcdef123456", "lastUserInput": text, "invocationNum": 0}
        else:
            event, payload = "UserPromptSubmit", {"cwd": cwd, "session_id": "abcdef123456", "prompt": text}
        return hook_runtime.dispatch(harness, event, {**payload, **extra}, self.root, global_lifecycle=True)

    def files(self):
        return {path.name: path.read_bytes() for path in self.words.parent.iterdir()}

    def rows(self):
        return reminders.read(reminders.log_path(self.words))

    def observe(self, numbers, session="abcdef12", text=MESSAGE):
        reminders.observe(self.words, session, "2026-03-03 10:00", text, ask=lambda texts, message: numbers)
        return self.rows()[-1]

    def test_off_by_default_and_then_nothing_differs_from_a_recorder_alone(self):
        before = self.files()
        with patch.object(owner_words.time, "strftime", return_value="2026-03-03 10:00"):
            output, left = self.say(MESSAGE), self.files()
            self.words.unlink()
            with patch.object(reminders, "start"):
                self.assertEqual(self.say(MESSAGE), output)
        self.assertEqual(self.files(), left)
        self.assertEqual(set(left) - set(before), {self.words.name, self.words.with_suffix(".lock").name})
        self.popen.assert_not_called()

    def test_switched_on_it_starts_one_hidden_process_and_the_agent_is_told_nothing(self):
        silent = self.say(MESSAGE)
        self.switch_on()
        for number, harness in enumerate(("claude", "codex", "antigravity"), 1):
            given = []
            self.popen.side_effect = lambda argv, stdin, **options: given.append(json.loads(stdin.read()))
            output = self.say("> alıntı\n" + MESSAGE + " şifre: Gizli123", harness)
            self.assertEqual(self.popen.call_count, number)
            self.assertEqual((given[0]["text"], given[0]["session"]), (MESSAGE + " şifre: [gizli]", "abcdef12"))
            if harness == "claude":
                self.assertEqual(output, silent)
        options = self.popen.call_args.kwargs
        self.assertEqual((options["stdout"], options["stderr"]), (subprocess.DEVNULL, subprocess.DEVNULL))
        if os.name == "nt":
            self.assertEqual(options["creationflags"], subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
        else:
            self.assertTrue(options["start_new_session"])

    def test_it_stays_silent_without_the_owners_own_words_or_a_list(self):
        told = io.StringIO()  # The guard around the module would hide a crash as a mere line on the error output.
        self.addCleanup(lambda: self.assertEqual(told.getvalue(), ""))
        quiet = redirect_stderr(told)
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        self.switch_on()
        self.say("zemini açık yap")  # Three words; the measurement began at four.
        for foreign in ("<system-reminder>\nbaşka bir sistem metni\n</system-reminder>\nbunu yap bakalım şimdi",
                        "\nAnother Claude session sent a message:\nöteki oturumun uzun sözü",
                        "önce bunu bir oku\n<pasted_content id=\"a\">\nkapanmamış uzun bir metin"):
            self.say(foreign)
        self.say("> uzun bir alıntı satırı burada\nevet")
        for start in owner_words.AUTOMATED:
            self.say(start + " bir iki üç dört")
        self.say(MESSAGE, agent_id="1")
        self.say(MESSAGE, "antigravity", invocationNum=1)
        self.say(MESSAGE, cwd=self.temporary)
        owner_words.decisions_path(self.words).unlink()
        self.say(MESSAGE)
        self.popen.assert_not_called()

    def test_four_words_are_enough_and_a_closed_pasted_text_is_left_out(self):
        self.switch_on()
        given = []
        self.popen.side_effect = lambda argv, stdin, **options: given.append(json.loads(stdin.read())["text"])
        self.say("<pasted_content id=\"a\">\nyapıştırılan\n</pasted_content id=\"a\">\nbunu özetle bana lütfen")
        self.assertEqual(given, ["bunu özetle bana lütfen"])

    def test_a_list_without_decisions_asks_nobody(self):
        owner_words.decisions_path(self.words).write_text("# Geçerli kararlar\n", encoding="utf-8")
        ask = Mock()
        reminders.observe(self.words, "abcdef12", "2026-03-03 10:00", MESSAGE, ask=ask)
        ask.assert_not_called()
        self.assertEqual(self.rows(), [])

    def test_a_choice_is_recorded_as_it_would_be_shown(self):
        row = self.observe([3, 1], text="x" * 300)
        self.assertEqual(row["kararlar"], [MARKS[2], MARKS[0]])
        self.assertEqual(row["metin"], '- Karar 2: "kendi sözü" (3 Mart)\n- Karar 0: "kendi sözü" (3 Mart)')
        self.assertEqual((row["zaman"], row["oturum"], row["mesaj"], row["model"], row["hata"]),
                         ("2026-03-03 10:00", "abcdef12", "x" * 200, reminders.MODEL, None))
        self.assertIsInstance(row["sure"], float)

    def test_at_most_five_real_decisions_and_silence_is_recorded_too(self):
        self.assertEqual(self.observe([0, 99, -1, 1, 1, 2, 3, 4, 5, 6])["kararlar"], MARKS[:5])
        self.assertEqual(self.observe([])["kararlar"], [])
        self.assertEqual(len(self.rows()), 2)

    def test_a_decision_is_chosen_once_in_a_session(self):
        self.observe([1, 2])
        row = self.observe([2, 3])
        self.assertEqual((row["kararlar"], row["tekrar"]), ([MARKS[2]], [MARKS[1]]))
        self.assertNotIn("Karar 1", row["metin"])
        self.assertEqual(self.observe([2], session="99999999")["kararlar"], [MARKS[1]])

    def test_a_damaged_record_neither_stops_nor_swallows_the_next_line(self):
        log = reminders.log_path(self.words)
        for damage in ('{"oturum": "abc', '{"oturum": "abc\n', "123\n", "null", "[1]\n", '{"a": 1}\n', '"söz"\n',
                       '{"oturum": "abcdef12", "kararlar": 5}\n', '{"oturum": "abcdef12", "kararlar": [[1]]}\n', "\n"):
            with self.subTest(damage=damage):
                log.unlink(missing_ok=True)
                self.observe([1])
                with log.open("a", encoding="utf-8", newline="\n") as handle:
                    handle.write(damage)
                self.observe([1, 2])
                last = json.loads(log.read_bytes().splitlines()[-1])
                self.assertEqual((last["kararlar"], last["tekrar"]), ([MARKS[1]], [MARKS[0]]))

    def test_two_that_finish_together_write_one_after_the_other(self):
        log = reminders.log_path(self.words)
        with assurance.file_lock(log.with_suffix(".lock")):
            late = threading.Thread(target=self.observe, args=([1],))
            late.start()
            time.sleep(.3)
            self.assertFalse(log.exists())
        late.join(timeout=20)
        self.assertEqual([row["kararlar"] for row in self.rows()], [[MARKS[0]]])

    def test_a_decision_without_its_mark_is_not_offered(self):
        listed = owner_words.decisions_path(self.words)
        listed.write_text("- Elle eklendi (3 Mart)\n" + LIST, encoding="utf-8")
        offered = []
        reminders.observe(self.words, "abcdef12", "2026-03-03 10:00", MESSAGE, ask=lambda texts, message: offered.extend(texts) or [1])
        self.assertEqual((len(offered), self.rows()[0]["kararlar"]), (len(MARKS), [MARKS[0]]))

    def test_an_answer_of_the_wrong_shape_is_recorded_as_an_error(self):
        for ask, name in ((lambda *_: ["bir"], "TypeError"), (lambda *_: {}["ilgili"], "KeyError")):
            reminders.observe(self.words, "abcdef12", "2026-03-03 10:00", MESSAGE, ask=ask)
            self.assertEqual((self.rows()[-1]["kararlar"], self.rows()[-1]["hata"].split(":")[0]), ([], name))

    def test_a_codex_turn_delivered_again_is_not_asked_again(self):
        self.switch_on()
        self.say(MESSAGE, "codex", turn_id="t1")
        self.say(MESSAGE, "codex", turn_id="t1")
        self.assertEqual(self.popen.call_count, 1)

    def test_a_failed_call_is_recorded_and_a_failed_start_does_not_stop_the_turn(self):
        def fail(texts, message):
            raise review_session.TimedOut("süre doldu")
        reminders.observe(self.words, "abcdef12", "2026-03-03 10:00", MESSAGE, ask=fail)
        self.assertEqual((self.rows()[0]["kararlar"], self.rows()[0]["hata"]), ([], "TimedOut: süre doldu"))
        output = self.say(MESSAGE)
        self.switch_on()
        self.popen.side_effect = OSError("yok")
        with redirect_stderr(io.StringIO()) as told:
            self.assertEqual(self.say(MESSAGE), output)
        self.assertIn("Reminder selection not started: OSError", told.getvalue())

    def test_the_call_has_no_hooks_or_tools_and_would_not_start_another_even_with_hooks(self):
        self.switch_on()
        session = Mock(**{"wait.return_value": 0, "poll.return_value": 0})

        def popen(argv, cwd, stdin, stdout, **options):
            self.say(stdin.read().decode("utf-8"), cwd=cwd)  # As a host whose hooks were not switched off.
            stdout.write(b'{"structured_output": {"ilgili": [2]}}')
            return session
        self.popen.side_effect = popen
        reminders.subprocess.CompletedProcess = subprocess.CompletedProcess
        import goal
        before = self.files()
        with patch.object(goal, "native_path", return_value="claude-double"):
            self.assertEqual(reminders.choose(["bir", "iki"], MESSAGE), [2])
        self.popen.assert_called_once()
        self.assertEqual(session.wait.call_args_list[0].kwargs, {"timeout": 60})
        argv = self.popen.call_args.args[0]
        self.assertIn("--no-session-persistence", argv)
        self.assertEqual(argv[argv.index("--settings") + 1], '{"disableAllHooks":true}')
        self.assertEqual(argv[argv.index("--tools") + 1], "")
        self.assertEqual(argv[argv.index("--model") + 1], reminders.MODEL)
        self.assertEqual(self.files(), before)

    def session(self, body, timeout=2):
        """What run_and_stop makes of a real process; the script stands where the native tool would."""
        script = "import os, subprocess, sys, time\n" + body
        with patch.object(reminders, "subprocess", subprocess):
            return reminders.run_and_stop([sys.executable, "-c", script], cwd=self.base, input="soru ş".encode(), timeout=timeout,
                                          capture_output=True, check=False)

    def test_the_session_reads_its_input_and_gives_its_answer(self):
        done = self.session("sys.stdout.buffer.write(sys.stdin.buffer.read()); sys.exit(3)", timeout=30)
        self.assertEqual((done.returncode, done.stdout), (3, "soru ş".encode()))

    def test_at_the_time_limit_the_children_of_the_session_end_too(self):
        child = "import time; time.sleep(5); open('late', 'w').close()"
        began = time.monotonic()
        with self.assertRaises(subprocess.TimeoutExpired):
            self.session(f"subprocess.Popen([sys.executable, '-c', {child!r}]); open('ready', 'w').close(); time.sleep(30)")
        self.assertLess(time.monotonic() - began, 15)
        self.assertTrue((self.base / "ready").exists())
        time.sleep(5)
        self.assertFalse((self.base / "late").exists())

    def test_a_child_left_behind_does_not_hold_the_answer_back(self):
        child = "import time; time.sleep(3); open('late', 'w').close()"
        done = self.session(f"print('tamam', flush=True); subprocess.Popen([sys.executable, '-c', {child!r}])", timeout=20)
        self.assertEqual(done.stdout.strip(), b"tamam")
        self.assertFalse((self.base / "late").exists())

    def test_only_two_choose_at_once_and_a_message_left_out_is_told_apart_from_silence(self):
        self.switch_on()
        locks = [self.words.parent / f"hatirlatma-golge-{number}.lock" for number in range(2)]
        with assurance.file_lock(locks[0]):
            self.say(MESSAGE)
            self.assertEqual((self.popen.call_count, self.rows()), (1, []))
            with assurance.file_lock(locks[1]):
                self.say(MESSAGE)
                self.assertEqual(self.popen.call_count, 1)
                # The place can be taken between the hook's look and the new process.
                given = {"words": str(self.words), "session": "abcdef12", "stamp": "2026-03-03 10:00", "text": MESSAGE}
                with patch.object(sys, "stdin", Mock(buffer=io.BytesIO(json.dumps(given).encode()))), patch.object(reminders, "observe") as observe:
                    reminders.main()
                observe.assert_not_called()
        self.assertEqual([(row["hata"], row["kararlar"], row["mesaj"]) for row in self.rows()], [(reminders.BUSY, [], MESSAGE)] * 2)
        self.say(MESSAGE)
        self.assertEqual(self.popen.call_count, 2)

    def test_a_dead_process_leaves_its_place_free(self):
        holder = ("import sys, time; sys.path.insert(0, sys.argv[1]); import reminders\nfrom pathlib import Path\n"
                  "with reminders.place(Path(sys.argv[2])) as free:\n    print(free, flush=True); time.sleep(60)")
        argv = [sys.executable, "-B", "-c", holder, str(SOURCE), str(self.words.parent)]
        with subprocess.Popen(argv, stdout=subprocess.PIPE) as one, subprocess.Popen(argv, stdout=subprocess.PIPE) as two:
            try:
                self.assertEqual((one.stdout.readline().strip(), two.stdout.readline().strip()), (b"True", b"True"))
                with reminders.place(self.words.parent) as free:
                    self.assertFalse(free)
            finally:
                one.kill()
                two.kill()
        with reminders.place(self.words.parent) as free:
            self.assertTrue(free)

    def hook(self, worker):
        """A hook in a process of its own, as a host starts it; the worker is real, only the model's answer is not."""
        double = self.base / "worker.py"
        double.write_text(worker, encoding="utf-8")
        env = {**os.environ, "TMP": str(self.temporary), "TEMP": str(self.temporary), "TMPDIR": str(self.temporary)}
        payload = {"cwd": str(self.repo), "session_id": "abcdef123456", "prompt": MESSAGE}
        done = subprocess.run([sys.executable, "-B", "-c", HOOK, str(SOURCE), str(self.root), str(double)], cwd=self.repo, env=env,
                              input=json.dumps(payload).encode(), capture_output=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def test_the_host_does_not_wait_and_the_choice_outlives_the_hook(self):
        silent = self.hook("")
        self.switch_on()
        self.assertEqual(self.hook(WORKER.format(source=str(SOURCE))), silent)
        self.assertEqual(self.rows(), [])  # The hook is gone and its output is closed; the worker still waits for its answer.
        (self.words.parent / "go").touch()
        deadline = time.monotonic() + 30
        while not self.rows() and time.monotonic() < deadline:
            time.sleep(.05)
        self.assertEqual([(row["kararlar"], row["hata"]) for row in self.rows()], [([MARKS[1]], None)])
        while list(self.temporary.iterdir()) and time.monotonic() < deadline:  # The worker clears its folder after it wrote the row.
            time.sleep(.05)
        self.assertEqual(list(self.temporary.iterdir()), [])

    def test_without_a_working_module_the_words_are_kept_and_the_turn_goes_on(self):
        """The whole hook of an installed copy, in a process of its own, as when an update leaves the module out or broken."""
        import install
        target = self.base / "target"
        target.mkdir()
        install.run("install", target)
        module, sound = target / "engineering" / "reminders.py", None
        env = {**os.environ, "TMP": str(self.temporary), "TEMP": str(self.temporary), "TMPDIR": str(self.temporary)}
        payload = json.dumps({"cwd": str(self.repo), "session_id": "abcdef123456", "prompt": MESSAGE}).encode()
        for content in (module.read_bytes(), None, b"def (\n", b"import no_such_module\n", b"raise RuntimeError\n"):
            module.unlink() if content is None else module.write_bytes(content)
            told = []
            for event in ("UserPromptSubmit", "Stop"):
                done = subprocess.run([sys.executable, "-B", str(target / "engineering" / "hook_runtime.py"), "--engineering-standards",
                                       "claude", event, "--global-lifecycle"], cwd=self.repo, env=env, input=payload,
                                      capture_output=True, timeout=60)
                told.append((done.returncode, done.stdout))
            sound = sound or told
            self.assertEqual(told, sound)
            self.assertNotIn(b"block", told[1][1])
        kept = next((target / owner_words.FOLDER).glob("*.md")).read_text(encoding="utf-8")
        self.assertEqual(kept.count(MESSAGE), 5)

    def test_a_worker_that_breaks_leaves_the_turn_as_it_was(self):
        silent = self.hook("")
        self.switch_on()
        self.assertEqual(self.hook("raise SystemExit(3)"), silent)


if __name__ == "__main__":
    unittest.main()
