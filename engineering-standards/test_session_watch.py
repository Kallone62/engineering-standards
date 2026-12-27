import contextlib
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import clean_session
import goal
import project_escalation
import review_findings
import session_watch

WRITER = "import sys,time,pathlib\np=pathlib.Path(sys.argv[1])\nfor i in range(int(sys.argv[2])):\n p.write_text(str(i)); time.sleep(.2)\ntime.sleep(float(sys.argv[3]))"

CODEX_WRITER = '''
import datetime, json, os, sys, time
path, cwd, steps, rest = sys.argv[1], sys.argv[2], int(sys.argv[3]), float(sys.argv[4])
began = time.time()
for number in range(steps):
    with open(path, "a", encoding="utf-8") as handle:
        now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        handle.write(json.dumps({"timestamp": now, "payload": {"cwd": cwd}}, ensure_ascii=False, separators=(",", ":")) + "\\n")
    os.utime(path, (began, began))
    time.sleep(.2)
time.sleep(rest)
'''


class SilentSessions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.repo = self.base / "Örnek proje.v2"
        self.repo.mkdir()
        homes = {"claude": self.base / "claude", "codex": self.base / "codex"}
        self.talks = homes["claude"] / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(self.repo))
        for patched in (patch.object(session_watch.hook_config, "global_dirs", return_value=homes),
                        patch.multiple(session_watch, SILENT_SECONDS=1.5, FINISHED_SECONDS=.6, LOOK_SECONDS=.1)):
            patched.start()
            self.addCleanup(patched.stop)

    def session(self, steps, rest, timeout=30, **extra):
        return session_watch.run([sys.executable, "-c", WRITER, str(self.talks / "a.jsonl"), str(steps), str(rest)],
                                 cwd=self.repo, input=b"x" * 300000, env=dict(os.environ), timeout=timeout, **extra)

    def test_a_session_that_stops_writing_is_closed_long_before_the_budget(self):
        self.talks.mkdir(parents=True)
        started = time.monotonic()
        with self.assertRaises(session_watch.SessionSilent):
            self.session(2, 60)
        self.assertLess(time.monotonic() - started, 15)

    def test_a_finished_session_held_open_by_its_own_server_is_not_done_again(self):
        self.talks.mkdir(parents=True)
        self.assertEqual(self.session(2, 60, finished=lambda: 1).returncode, 0)
        for finished in (lambda: None, lambda: time.time()):  # Not passed, or passed only this moment.
            with self.assertRaises(session_watch.SessionSilent):
                self.session(2, 60, finished=finished)
        with patch.object(session_watch, "last_step", return_value=1):  # Another session's old transcript.
            self.assertEqual(self.session(1, 1, finished=lambda: 1).returncode, 0)
            with self.assertRaises(session_watch.SessionSilent):
                self.session(1, 60, finished=lambda: 1)

    def test_a_working_a_free_and_an_unreadable_session_are_left_alone(self):
        self.talks.mkdir(parents=True)
        self.assertEqual(self.session(12, 0).returncode, 0)
        self.assertEqual(self.session(1, 2.5, watch=False).returncode, 0)
        with patch.object(session_watch, "last_step", return_value=None):
            self.assertEqual(self.session(1, 2.5).returncode, 0)

    def test_the_budget_still_ends_a_session(self):
        self.talks.mkdir(parents=True)
        with self.assertRaises(subprocess.TimeoutExpired) as caught:
            self.session(50, 0, timeout=1)
        self.assertNotIsInstance(caught.exception, session_watch.SessionSilent)

    def test_only_this_projects_codex_transcript_counts(self):
        now = time.time()
        day = self.base / "codex/sessions" / time.strftime("%Y/%m/%d", time.localtime(now))
        day.mkdir(parents=True)
        (day / "other.jsonl").write_text(json.dumps({"payload": {"cwd": str(self.base)}}) + "\n", encoding="utf-8")
        self.assertIsNone(session_watch.last_step(self.repo, now))
        self.codex(day / "own.jsonl", now)
        self.assertAlmostEqual(session_watch.last_step(self.repo, now), now, delta=1)

    def codex(self, path, *moments, end=b""):
        """A transcript as Codex keeps it: every line opens with its moment, and the file's own time stays at the first one."""
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = [{"timestamp": datetime.fromtimestamp(moment, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                 "payload": {"cwd": str(self.repo)} if not number else {"said": 'x\n{"timestamp":"2099-01-01T00:00:00.000Z"' * 9}}
                for number, moment in enumerate(moments)]
        path.write_bytes("".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows).encode() + end)
        os.utime(path, (moments[0], moments[0]))

    def test_a_codex_session_is_judged_by_what_it_wrote_and_not_by_the_time_of_its_file(self):
        now = time.time()
        path = self.base / "codex/sessions" / time.strftime("%Y/%m/%d", time.localtime(now)) / "own.jsonl"
        for moments, end, last in (((now - 9, now), b"", now), ((now - 9, now - 5), b"", now - 5), ((now - 9, now - 5), b'{"times', now - 5),
                                   ((now - 9, now - 5), b"y" * 5_000_000, now - 5)):
            with self.subTest(end=end[:9], last=now - last):
                self.codex(path, *moments, end=end)
                self.assertAlmostEqual(session_watch.last_step(self.repo, now), last, delta=.1)
        path.write_text(json.dumps({"payload": {"cwd": str(self.repo)}}, ensure_ascii=False) + "\n", encoding="utf-8")
        self.assertIsNone(session_watch.last_step(self.repo, now))  # Without a moment nothing is judged.
        with patch.object(Path, "open", side_effect=PermissionError("kilitli")):
            self.assertIsNone(session_watch.last_step(self.repo, now))

    def test_one_unreadable_codex_file_hides_no_other_session(self):
        now = time.time()
        day = self.base / "codex/sessions" / time.strftime("%Y/%m/%d", time.localtime(now))
        self.talks.mkdir(parents=True)
        (self.talks / "a.jsonl").write_text("x", encoding="utf-8")
        os.utime(self.talks / "a.jsonl", (now - 3000, now - 3000))
        bad, real = day / "bad.jsonl", Path.open

        def locked(path, *args, **options):
            if path == bad:
                raise PermissionError("kilitli")
            return real(path, *args, **options)
        for name, wrong in (("no moment", None), ("locked", patch.object(Path, "open", locked))):
            with self.subTest(name), wrong or contextlib.nullcontext():
                day.mkdir(parents=True, exist_ok=True)
                with real(bad, "w", encoding="utf-8") as handle:
                    handle.write(json.dumps({"payload": {"cwd": str(self.repo)}}, ensure_ascii=False) + "\n")
                step = lambda started, harness: session_watch.last_step(self.repo, started, harness)
                self.assertAlmostEqual(step(now - 3600, "claude"), now - 3000, delta=1)
                self.assertIsNone(step(now - 3600, "codex"))  # It may be the very session that runs, so nothing is closed.
                os.utime(bad, (now - 7200, now - 7200))  # Begun before this session, it is another one.
                self.assertAlmostEqual(step(now - 3600, "codex"), now - 3000, delta=1)
                self.codex(day / "own.jsonl", now - 3500, now - 40)
                self.assertAlmostEqual(step(now - 3600, "codex"), now - 40, delta=1)
                (day / "own.jsonl").unlink()

    def test_a_silent_claude_session_is_closed_beside_an_unreadable_codex_file(self):
        self.talks.mkdir(parents=True)
        bad = self.base / "codex/sessions" / time.strftime("%Y/%m/%d") / "bad.jsonl"
        bad.parent.mkdir(parents=True)
        bad.write_text(json.dumps({"payload": {"cwd": str(self.repo)}}, ensure_ascii=False) + "\n", encoding="utf-8")
        with self.assertRaises(session_watch.SessionSilent):
            self.session(2, 60, timeout=8, harness="claude")

    def test_a_working_codex_session_is_left_alone_and_a_silent_one_is_closed(self):
        path = self.base / "codex/sessions" / time.strftime("%Y/%m/%d") / "own.jsonl"

        def run(steps, rest):
            return session_watch.run([sys.executable, "-c", CODEX_WRITER, str(path), str(self.repo), str(steps), str(rest)],
                                     cwd=self.repo, input=b"", env=dict(os.environ), timeout=30)
        path.parent.mkdir(parents=True)
        self.assertEqual(run(16, 0).returncode, 0)  # Longer than the silence that closes one.
        path.unlink()
        with self.assertRaises(session_watch.SessionSilent) as closed:
            run(2, 60)
        self.assertAlmostEqual(closed.exception.step, time.time() - 1.5, delta=3)

    def test_the_friction_record_names_the_tool_the_model_and_the_last_step(self):
        silent = session_watch.SessionSilent("x", 1, step=time.time() - 1860)
        with patch.object(goal, "run_attempt", side_effect=silent), patch.object(goal, "store"), patch("builtins.print"), \
                patch.object(goal, "pause_requested", return_value=False), patch.object(goal.friction, "note") as noted:
            goal.run(self.base, self.repo, {"goal_id": "a" * 64, "harness": "codex", "model": "gpt-6.2-sol", "remaining_seconds": 60, "history": []})
        self.assertEqual(noted.call_count, 3)
        self.assertRegex(noted.call_args.args[4], r"codex gpt-6\.2-sol: son adım \d\d:\d\d:\d\d, 31 dk önce")

    def test_a_list_of_silent_sessions_shows_the_last_one_that_says_something(self):
        rows = [{"tur": "sessiz-oturum", "metin": text, "proje": "p", "is": "i", "zaman": 1} for text in ("", "codex: son adım", "")]
        self.assertEqual([group["metin"] for group in goal.friction.groups(rows)], ["codex: son adım"])

    def test_a_silent_session_restarts_and_a_third_silence_stops(self):
        silent = session_watch.SessionSilent("x", 1)
        with patch("builtins.print"):
            answers = iter([silent, "bitti"])

            def attempt():
                value = next(answers)
                if value is silent:
                    raise silent
                return value
            self.assertEqual(session_watch.persist(attempt), "bitti")
            answers = iter([silent] * 3)
            with self.assertRaises(session_watch.SessionSilent):
                session_watch.persist(attempt)
        self.assertIsNone(next(answers, None))


class Disputes(unittest.TestCase):
    def review(self, **status):
        return {"status": "unverified", "version": "v", "signature": secrets(), "review_feedback": {
            "version": "v", "verdict": "fail", "blocking_reason": "b", "finding_review": {
                "new": [], "prior": [{"id": key, "status": value, "evidence": "e"} for key, value in status.items()]}}}

    def test_a_finding_open_in_three_reviews_stalls_despite_other_changes_and_empty_turns(self):
        empty = {"status": "unverified", "version": "v"}
        history = [self.review(a="not_addressed", b="addressed"), empty, self.review(a="insufficient", b="not_addressed"),
                   empty]
        self.assertFalse(review_findings.persistent(history, 3))
        last = self.review(a="not_addressed", b="addressed")
        self.assertTrue(review_findings.persistent([*history, last], 3))
        self.assertFalse(review_findings.persistent([*history, last, self.review(a="not_addressed")], 3))
        self.assertFalse(review_findings.persistent([*history, self.review(a="addressed")], 3))
        self.assertEqual(goal.record({"history": history}, last), "stalled")

    def test_a_disputed_job_goes_to_the_orchestrator_before_a_stronger_model(self):
        for record, expected in (("İtiraz: ölçüt kararla çelişiyor.", "abandoned"), ("Yaptım.", "paused")):
            native = {"status": "stalled", "harness": "claude", "model": "sonnet", "goal_id": "g", "reason": "engel", "history": []}
            state = {"done": {"x": 1}, "paths": {}}
            with patch.object(project_escalation, "own_record", return_value=record), \
                    patch.object(project_escalation, "record_path", return_value="kayit.md"), \
                    patch.object(project_escalation.goal, "store"), patch("builtins.print"), \
                    patch.object(project_escalation.friction, "note"), \
                    patch.object(project_escalation, "replan") as replan:
                self.assertTrue(project_escalation.escalate(None, None, state, "is", native, "claude", lambda *a: None))
            self.assertEqual(native["status"], expected)
            self.assertEqual(replan.called, expected == "abandoned")
            if replan.called:
                self.assertIn("kayit.md", replan.call_args.args[5])
                self.assertIn("Denetimi yeniden yapma", replan.call_args.args[5])


class Effort(unittest.TestCase):
    def test_light_models_think_on_medium_and_the_orchestrator_can_change_it(self):
        with patch.object(clean_session, "claude_options", return_value=(["x"], {})):
            for harness, model, chosen, expected in (
                    ("claude", "sonnet", None, ["x", "--effort", "medium"]), ("claude", "opus", None, ["x"]),
                    ("claude", "opus", "xhigh", ["x", "--effort", "xhigh"]),
                    ("codex", "gpt-6.2-sol", None, ["-c", "model_reasoning_effort=medium"]), ("codex", "gpt-6.3-astra", None, [])):
                options, _ = clean_session.session_options(None, {"harness": harness, "model": model,
                                                                  "desk": {"dusunme": chosen}})
                self.assertEqual(list(options), expected)
        self.assertEqual(goal.native_argv("codex", "codex", "m", ["-c", "e"])[1:], ["exec", "--model", "m", "-c", "e", "-"])


def secrets():
    return os.urandom(8).hex()


if __name__ == "__main__":
    unittest.main()
