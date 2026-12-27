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
        (day / "own.jsonl").write_text(json.dumps({"payload": {"cwd": str(self.repo)}}, ensure_ascii=False) + "\n",
                                       encoding="utf-8")
        self.assertIsNotNone(session_watch.last_step(self.repo, now))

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
