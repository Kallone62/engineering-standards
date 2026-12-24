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

import goal_roles
import project_escalation as escalation
import project_repairs
import session_watch
import usage_limits
import write_guard

HOUR = 3600


class Limits(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base, self.now = Path(tmp.name).resolve(), time.time()
        self.repo = self.base / "proje"
        self.homes = {"claude": self.base / "claude", "codex": self.base / "codex"}
        for patched in (patch.object(usage_limits.hook_config, "global_dirs", return_value=self.homes), patch("builtins.print")):
            patched.start()
            self.addCleanup(patched.stop)

    def claude(self, reset, status="rejected", age=0):
        folder = self.homes["claude"] / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(self.repo))
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{reset}.jsonl"
        path.write_text('{"cut off "error":"rate_limit"\n' + json.dumps(
            {"error": "rate_limit", "quotaLimits": {"status": status, "resetsAt": reset}}, separators=(",", ":")) + "\n")
        os.utime(path, (self.now - age, self.now - age))

    def codex(self, percent, reset, stamp):
        folder = self.homes["codex"] / "sessions/2026/12/22"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{stamp}.jsonl").write_text(json.dumps({"timestamp": stamp, "payload": {"rate_limits": {
            "primary": {"used_percent": percent, "resets_at": reset}, "secondary": None}}}) + "\n")

    def test_only_a_refusal_from_this_run_that_is_still_ahead_counts(self):
        self.assertEqual(usage_limits.full_until("claude", self.repo, self.now - 5), 0)
        self.claude(self.now + HOUR, age=50)
        self.claude(self.now - 1)
        self.claude(self.now + 2 * HOUR, status="allowed")
        self.assertEqual(usage_limits.full_until("claude", self.repo, self.now - 5), 0)
        self.claude(self.now + 3 * HOUR)
        self.assertEqual(usage_limits.full_until("claude", self.repo, self.now - 5), self.now + 3 * HOUR)

    def test_a_refused_review_does_not_count_against_the_free_models_work(self):
        def review(reset):
            folder = self.homes["claude"] / "projects/C--Temp-engineering-review-ab12"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "r.jsonl").write_text(json.dumps({"error": "rate_limit", "quotaLimits": {
                "status": "rejected", "resetsAt": reset}}, separators=(",", ":")) + "\n")
        run = lambda watch: session_watch.run([sys.executable, "-c", ""], cwd=self.base, input=b"", env=dict(os.environ),
                                              timeout=30, harness="claude", watch=watch)
        review(self.now - 5)
        self.assertEqual(run(False).returncode, 0)
        review(self.now + HOUR)
        os.utime(self.homes["claude"] / "projects/C--Temp-engineering-review-ab12/r.jsonl", (self.now + 60, self.now + 60))
        with self.assertRaises(session_watch.ReviewRefused):
            run(False)
        self.assertEqual(run(True).returncode, 0)

    def test_the_newest_codex_measurement_decides(self):
        self.codex(99, self.now + HOUR, "2026-12-22T10")
        self.assertEqual(usage_limits.full_until("codex", self.repo, 0), self.now + HOUR)
        self.codex(81, self.now + HOUR, "2026-12-22T11")
        self.assertEqual(usage_limits.full_until("codex", self.repo, 0), 0)

    def test_antigravity_is_asked_and_only_a_full_gemini_window_counts(self):
        def answer(*buckets):
            rows = [{"id": name, "remaining_fraction": left, "reset_time": "2099-01-01T00:00:00Z"} for name, left in buckets]
            return json.dumps({"command": {"data": {"groups": [{"buckets": rows}]}}}).encode()
        opens = datetime(2099, 1, 1, tzinfo=timezone.utc).timestamp()
        with patch.object(usage_limits.shutil, "which", return_value="agy"), patch.object(usage_limits.subprocess, "run") as run:
            for said, expected in ((answer(("gemini-weekly", 1), ("gemini-5h", .4)), 0), (answer(("gemini-weekly", 1), ("gemini-5h", 0)), opens),
                                   (answer(("gemini-5h", 1), ("3p-5h", 0)), 0), (b"", 0), (b'{"command": null}', 0)):
                run.return_value = subprocess.CompletedProcess([], 0, said, b"")
                self.assertEqual(usage_limits.full_until("antigravity", self.repo, 0), expected)
            self.assertNotEqual(run.call_args.kwargs["env"]["USERPROFILE"], str(Path.home()))
            run.side_effect = subprocess.TimeoutExpired("agy", 1)
            self.assertEqual(usage_limits.full_until("antigravity", self.repo, 0), 0)
        with patch.object(usage_limits.shutil, "which", return_value=None):
            self.assertEqual(usage_limits.full_until("antigravity", self.repo, 0), 0)

    def test_a_full_tool_hands_the_job_to_its_equal_but_a_chosen_single_tool_is_kept(self):
        row = {"zorluk": "kolay", "yapan": "sonnet"}
        for full, expected in (({}, "sonnet"), ({"claude": self.now + HOUR}, "gpt-6.2-sol"),
                               ({"claude": self.now + HOUR, "codex": self.now + HOUR}, "sonnet"),
                               ({"claude": self.now - 1}, "sonnet")):
            state = {"orchestrator": "opus", "jobs": {}, "limitler": full}
            self.assertEqual(escalation.choose_agent(state, "is", row, "claude")[1], expected)
        state = {"jobs": {}, "limitler": {"claude": self.now + HOUR}}
        self.assertEqual(escalation.choose_agent(state, "is", row, "claude")[1], "sonnet")

    def test_a_refused_session_frees_its_job_and_the_engine_waits_or_says_when(self):
        self.claude(self.now + HOUR)
        native = {"status": "interrupted", "harness": "claude", "reason": "x", "attempt": "a", "started_at": None}
        state, saved = {"jobs": {}}, []
        with patch.object(escalation.goal, "store"):
            self.assertTrue(escalation.out_of_limit(None, self.repo, state, native, time.monotonic() - 5, lambda *a: saved.append(1)))
            self.assertEqual((native["status"], native["attempt"]), ("paused", None))
            self.assertFalse(escalation.out_of_limit(None, self.repo, {}, {**native, "status": "stalled"}, time.monotonic() - 5, None))
        wait = lambda: escalation.wait_for_limit(None, self.repo, state, "claude", lambda *a: None)
        clock = [self.now]
        with patch.object(escalation.goal, "pause_path", return_value=self.base / "yok"), \
                patch.object(escalation.time, "sleep", side_effect=lambda s: clock.__setitem__(0, clock[0] + s)), \
                patch.object(escalation.time, "time", side_effect=lambda: clock[0]):
            waited, reason = wait()
            self.assertEqual(reason, "")
            self.assertAlmostEqual(waited, HOUR + 60, delta=5)
            self.assertEqual(wait(), (0, ""))
            state["limitler"]["claude"] = clock[0] + 13 * HOUR
            self.assertIn("run ile sürdür", wait()[1])


class Ownership(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name).resolve()
        for name in ("benim.py", "onun.py", "eski.py"):
            (self.repo / name).write_text("x")
        rows = {"a": {"sahiplik": ["benim.py", "ortak.py"]}, "b": {"sahiplik": ["onun.py", "yeni/onun2.py", "ortak.py"]},
                "d": {"tur": "duzeltme", "sahiplik": ["k.md"]}}
        state = {"paths": {"bulgu_girdileri": "proje/bulgu.json", "devir": "proje/URUN.md"}}
        with patch.object(project_repairs, "desk", side_effect=lambda *a: {}):
            self.desk = project_repairs.job_desk(self.repo, state, "a", rows)
            self.assertNotIn("dosyalar", project_repairs.job_desk(self.repo, state, "d", rows))
            self.assertNotIn("dosyalar", project_repairs.job_desk(self.repo, state, "@kurulum", {}))
        env = patch.dict(os.environ, goal_roles.environment({"role": "is", "desk": self.desk}))
        env.start()
        self.addCleanup(env.stop)

    def ask(self, name, tool="Write", event="PreToolUse", **args):
        payload = {"tool_name": tool, "cwd": str(self.repo), "tool_input": args or {"file_path": str(self.repo / name)}}
        return write_guard.decide(event, payload, self.repo).get("hookSpecificOutput", {}).get("permissionDecisionReason", "")

    def test_only_other_jobs_files_and_existing_unplanned_files_are_denied(self):
        for name in ("benim.py", "ortak.py", "yeni_yardimci.py", "proje/bulgu.json", "proje/is-kayitlari/a.md",
                     ".engineering-submissions/x.json", str(self.repo.parent / "disari.txt")):
            self.assertEqual(self.ask(name), "", name)
        self.assertIn("b işine ait", self.ask("onun.py"))
        self.assertIn("b işine ait", self.ask("yeni/onun2.py", tool="Edit"))
        self.assertIn("proje/bulgu.json", self.ask("sub/../eski.py"))
        self.assertEqual(self.ask("onun.py", tool="Read"), "")
        self.assertEqual(self.ask("onun.py", event="PostToolUse"), "")

    def test_a_codex_patch_is_read_and_a_session_without_a_job_is_free(self):
        patch_text = "*** Begin Patch\n*** Update File: benim.py\n@@\n*** Update File: onun.py\n@@\n*** End Patch"
        self.assertIn("b işine ait", self.ask("", tool="apply_patch", command=patch_text))
        with patch.dict(os.environ, goal_roles.environment({"role": None, "desk": None})):
            self.assertEqual(self.ask("onun.py"), "")


if __name__ == "__main__":
    unittest.main()
