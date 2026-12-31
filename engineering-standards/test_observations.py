import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import observations as obs
import lifecycle as life


class ObservationTests(unittest.TestCase):
    def test_failed_check_hash_covers_unretained_middle_of_output(self):
        check = {"name": "fixture", "argv": ["fixture"]}
        def evidence(middle):
            raw = b"x" * obs.DIAGNOSTIC_BYTES + middle + b"x" * obs.DIAGNOSTIC_BYTES
            def launch(argv, **kwargs):
                kwargs["stdout"].write(raw)
                return subprocess.CompletedProcess(argv, 1)
            with patch.object(obs.subprocess, "run", side_effect=launch):
                return obs.run_check(check, self.root, "policy")[1]
        first, second = evidence(b"a"), evidence(b"b")
        self.assertEqual(first["check_id"], second["check_id"])
        self.assertEqual(first["diagnostic"], second["diagnostic"])
        self.assertNotEqual(first["output_sha256"], second["output_sha256"])
        self.assertEqual(first["output_sha256"], evidence(b"a")["output_sha256"])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "installed"
        self.root.mkdir()
        self.state = {"nonce": "a" * 64, "status": "pending"}

    def test_three_protocols_no_raw_payload_and_unknown_is_not_success(self):
        for harness, payload in (
                ("claude", {"tool_name": "Bash", "tool_use_id": "c", "tool_input": {"command": "RAW_SECRET"}}),
                ("codex", {"tool_name": "apply_patch", "tool_use_id": "d", "tool_input": "RAW_SECRET"}),
                ("antigravity", {"toolCall": {"id": "a", "name": "run_command", "args": {"CommandLine": "RAW_SECRET"}}})):
            obs.observe(self.root, self.state, harness, "PreToolUse", payload)
            if harness == "antigravity":
                obs.observe(self.root, self.state, harness, "PostToolUse", dict(payload, error="RAW_SECRET"))
            else:
                obs.observe(self.root, self.state, harness, "PostToolUse", dict(payload, tool_response={"output": "RAW_SECRET"}))
        result = obs.summary(self.root, self.state)
        self.assertEqual(result["paired"], 3)
        self.assertEqual(result["observed_failures"], 1)
        for path in (self.root / "engineering-state").rglob("*.json"):
            text = path.read_text()
            self.assertNotIn("RAW_SECRET", text)
            self.assertNotIn('"status": "success"', text)

    def test_read_coverage_exact_ranges_versions_and_unknown(self):
        self.state["project"] = str(self.base)
        source = self.base / "source.py"
        source.write_text("PRIVATE_SENTINEL\nsecond\nthird\nfourth",encoding="utf-8")
        def read(call, start, content, total=4, **extra):
            payload = {"tool_name":"Read","tool_use_id":call,"tool_input":{"file_path":str(source)}}
            obs.observe(self.root,self.state,"claude","PreToolUse",payload)
            response = {"type":"text","file":{"filePath":str(source),"content":content,
                        "startLine":start,"numLines":len(content.split("\n")),"totalLines":total,**extra}}
            obs.observe(self.root,self.state,"claude","PostToolUse",dict(payload,tool_response=response))
        read("a",1,"PRIVATE_SENTINEL\nsecond")
        first = obs.summary(self.root,self.state)["source_read_coverage"]["records"]
        self.assertEqual(first[0]["covered_lines"],2)
        self.assertEqual(first[0]["status"],"partial_observed")
        read("b",2,"second\nthird")
        read("c",4,"fourth")
        read("bad",1,"wrong")
        read("truncated",1,"PRIVATE_SENTINEL",truncatedByTokenCap=True)
        full = obs.summary(self.root,self.state)["source_read_coverage"]["records"]
        self.assertEqual(len(full),1)
        self.assertEqual(full[0]["covered_lines"],4)
        self.assertEqual(full[0]["status"],"full_observed")
        source.write_text("changed\nsecond\nthird\nfourth",encoding="utf-8")
        read("changed",1,"changed")
        rows = obs.summary(self.root,self.state)["source_read_coverage"]["records"]
        self.assertEqual(sorted(r["covered_lines"] for r in rows),[1,4])
        for path in (self.root / "engineering-state").rglob("*.json"):
            self.assertNotIn("PRIVATE_SENTINEL",path.read_text())
            self.assertNotIn(str(source),path.read_text())

    def test_read_coverage_rejects_unmatched_and_unsupported_results(self):
        self.state["project"] = str(self.base)
        source = self.base / "source.py"
        source.write_text("content",encoding="utf-8")
        p = {"tool_name":"Read","tool_use_id":"unpaired","tool_input":{"file_path":str(source)},
             "tool_response":{"type":"text","file":{"filePath":str(source),"content":"content",
                               "startLine":1,"numLines":1,"totalLines":1}}}
        obs.observe(self.root,self.state,"claude","PostToolUse",p)
        q = dict(p,tool_use_id="codex")
        obs.observe(self.root,self.state,"codex","PreToolUse",q)
        obs.observe(self.root,self.state,"codex","PostToolUse",q)
        self.assertEqual(obs.summary(self.root,self.state)["source_read_coverage"]["records"],[])

    def test_real_check_captures_structural_error_without_raw_output(self):
        script = self.base / "test_sample.py"
        script.write_text("raise AssertionError('PRIVATE_SENTINEL')\n", encoding="utf-8")
        check = {"name": "test", "argv": [sys.executable, str(script)]}
        result, evidence = obs.run_check(check, self.base, "p")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(evidence["status"], "failed")
        self.assertIn("AssertionError", evidence["diagnostic"]["error_types"])
        self.assertIn({"file":"test_sample.py","line":1}, evidence["diagnostic"]["frames"])
        self.assertNotIn("PRIVATE_SENTINEL", json.dumps(evidence))
        self.assertNotIn(str(self.base), json.dumps(evidence))
        self.assertIsNotNone(evidence["signature"])
        _, again = obs.run_check(check, self.base, "p")
        self.assertEqual(evidence["signature"], again["signature"])
        script.write_text("raise ValueError('PRIVATE_SENTINEL')\n", encoding="utf-8")
        _, different = obs.run_check(check, self.base, "p")
        self.assertNotEqual(evidence["signature"], different["signature"])

    def test_bounded_output_and_timeout(self):
        check = {"name":"large","argv":[sys.executable,"-c",
                 "print('x'*100000); raise AssertionError('PRIVATE_SENTINEL')"]}
        result, evidence = obs.run_check(check, self.base, "p")
        self.assertTrue(evidence["output_truncated"])
        self.assertIn("AssertionError", evidence["diagnostic"]["error_types"])
        self.assertNotIn("PRIVATE_SENTINEL", json.dumps(evidence))
        result, evidence = obs.run_check({"name":"timeout","argv":[sys.executable,"-c",
                         "import time; time.sleep(5)"]},self.base,"p",timeout=0.1)
        self.assertIsNone(result)
        self.assertEqual(evidence["status"],"timeout")
        self.assertIsNotNone(evidence["signature"])

    def test_the_whole_output_of_a_failed_check_stays_where_the_agent_can_read_it(self):
        subprocess.run(["git", "init", "--quiet", str(self.base)], check=True)
        (self.base / ".engineering-submissions").mkdir()  # There already, and Git has no rule for it.
        said = self.base / "said.txt"
        check = {"name": "ürün testi", "argv": [sys.executable, "-c",
                 "import pathlib, sys; print(pathlib.Path('said.txt').read_text()); sys.exit(1)"]}
        names = set()
        for text in ("x" * obs.DIAGNOSTIC_BYTES + "MIDDLE" + "y" * obs.DIAGNOSTIC_BYTES, "second"):
            said.write_text(text)
            result, evidence = obs.run_check(check, self.base, "p")
            names.add(evidence["output_file"])
            self.assertEqual((self.base / evidence["output_file"]).read_text().strip(), text)
            self.assertIn(evidence["output_file"], obs.check_failure(check, result, evidence))
            self.assertEqual(obs.diagnostic_hint(evidence)["output_file"], evidence["output_file"])
        self.assertEqual(len(names), 1)  # The new output takes the place of the old one.
        self.assertEqual(len(list((self.base / ".engineering-submissions").glob("*.txt"))), 1)
        status = subprocess.run(["git", "-C", str(self.base), "status", "--porcelain"], check=True, capture_output=True, text=True)
        self.assertEqual(status.stdout.split(), ["??", "said.txt"])

    def test_a_check_never_meets_what_it_said_the_last_time(self):
        code = ("import pathlib, sys; bad = [p for p in pathlib.Path('.').rglob('*') if p.is_file() and 'FORBIDDEN' in p.read_text()]; "
                "print('FORBIDDEN', bad); sys.exit(bool(bad))")
        check, source = {"name": "scan", "argv": [sys.executable, "-c", code]}, self.root / "a.txt"
        source.write_text("FORBIDDEN")
        kept = self.root / obs.run_check(check, self.root, "p")[1]["output_file"]
        self.assertTrue(kept.is_file())
        source.write_text("clean")
        self.assertEqual(obs.run_check(check, self.root, "p")[1]["status"], "passed")
        self.assertFalse(kept.exists())

    def test_failed_tool_carries_only_structural_diagnostics(self):
        payload={"tool_use_id":"call","tool_name":"Bash","tool_input":{"command":"SECRET_COMMAND"}}
        obs.observe(self.root,self.state,"claude","PreToolUse",payload)
        obs.observe(self.root,self.state,"claude","PostToolUseFailure",
                    dict(payload,error="PermissionError: PRIVATE_SENTINEL"))
        result=obs.summary(self.root,self.state)
        self.assertEqual(result["duration_samples"],1)
        self.assertEqual(result["failure_details"][0]["diagnostic"]["error_types"],["PermissionError"])
        self.assertIsNotNone(result["failure_details"][0]["signature"])
        self.assertNotIn("PRIVATE_SENTINEL",json.dumps(result))
        self.assertNotIn("SECRET_COMMAND",json.dumps(result))

    def test_failure_sequence_reconstructs_order_overlap_and_retry_without_raw_input(self):
        def event(call, kind, tick, command, exit_code=None):
            p = {"tool_name":"Bash","tool_use_id":call,"tool_input":{"command":command}}
            if kind != "PreToolUse":
                p["tool_response"] = {"exit_code":exit_code,"output":"PRIVATE_OUTPUT"}
            with patch.object(obs.time,"time_ns",return_value=tick):
                obs.observe(self.root,self.state,"claude",kind,p)
        event("before","PreToolUse",1,"before")
        event("before","PostToolUse",2,"before",0)
        event("failed","PreToolUse",3,"PRIVATE_COMMAND")
        event("parallel","PreToolUse",4,"parallel")
        event("failed","PostToolUse",5,"PRIVATE_COMMAND",1)
        event("parallel","PostToolUse",6,"parallel",0)
        event("retry","PreToolUse",7,"PRIVATE_COMMAND")
        event("retry","PostToolUse",8,"PRIVATE_COMMAND",0)
        event("missing","PreToolUse",9,"missing")
        result = obs.summary(self.root,self.state)
        rows = result["failure_sequence"]["windows"][0]["neighbors"]
        self.assertEqual([r["relation"] for r in rows],
                         ["completed_before","failure_anchor","overlapping_or_same_timestamp",
                          "started_after","timing_unknown"])
        self.assertTrue(rows[3]["same_observed_input"])
        self.assertEqual(rows[3]["status"],"exit_zero")
        self.assertEqual(rows[4]["status"],"unknown")
        self.assertEqual(result["coverage"],"incomplete")
        self.assertNotIn("PRIVATE_COMMAND",json.dumps(result))
        self.assertNotIn("PRIVATE_OUTPUT",json.dumps(result))

    def test_failure_sequence_is_bounded_and_legacy_identity_unknown(self):
        calls = {}
        for i in range(20):
            calls[str(i)] = [{"event":"PreToolUse","group":"shell","status":"started",
                             "time_ns":i*3,"input_sha256":"same"},
                            {"event":"PostToolUse","group":"shell","status":"failed",
                             "time_ns":i*3+1,"input_sha256":"same"}]
        result = obs.failure_windows(calls)
        self.assertEqual(len(result["windows"]),6)
        self.assertEqual(result["failure_calls_omitted"],14)
        self.assertTrue(all(len(w["neighbors"]) <= 9 for w in result["windows"]))
        self.assertTrue(all(row["same_observed_input"] is None for w in result["windows"]
                            for row in w["neighbors"]))

    def test_native_failure_evidence_correlates_missing_post_without_raw_data(self):
        self.state["project"] = str(self.base)
        p = {"tool_name":"Bash","tool_use_id":"known-call","tool_input":{"command":"SECRET_CMD"}}
        obs.observe(self.root,self.state,"claude","PreToolUse",p)
        log = self.base / ".claude" / "projects" / "project" / "session.jsonl"
        log.parent.mkdir(parents=True)
        def event(kind, blocks, session="session", cwd=None):
            return {"type":kind,"sessionId":session,"cwd":cwd or str(self.base),
                    "message":{"content":blocks}}
        begin = event("assistant",[{"type":"tool_use","id":"known-call","name":"Bash",
                                  "input":{"command":"SECRET_CMD"}}])
        end = event("user",[{"type":"tool_result","tool_use_id":"known-call","is_error":True,
                             "content":"PermissionError: SECRET_ERROR"},
                            {"type":"tool_result","tool_use_id":"foreign","is_error":True,
                             "content":"ValueError: FOREIGN_SECRET"}])
        def write(*events):
            log.write_text("".join(json.dumps(e)+"\n" for e in events),encoding="utf-8")
        payload={"transcript_path":str(log),"session_id":"session"}
        write(begin,end)
        report=obs.native_failure_evidence(self.root,self.state,"claude",payload,self.base)
        with patch.dict("os.environ", {"CLAUDE_CONFIG_DIR": str(log.parents[2])}):
            self.assertEqual(obs.native_failure_evidence(self.root,self.state,"claude",payload), report)
        self.assertEqual(report["matched"],1)
        self.assertEqual(report["records"][0]["status"],"native_error")
        self.assertEqual(report["records"][0]["diagnostic"]["error_types"],["PermissionError"])
        self.assertNotIn("SECRET",json.dumps(report))
        self.assertNotIn("known-call",json.dumps(report))
        self.assertEqual(obs.summary(self.root,self.state)["pending"],1)
        # Same ID with different input or a duplicate result is not proof.
        changed=event("assistant",[{"type":"tool_use","id":"known-call","name":"Bash",
                                   "input":{"command":"different"}}])
        write(changed,end)
        self.assertEqual(obs.native_failure_evidence(self.root,self.state,"claude",payload,self.base)["matched"],0)
        write(begin,end,end)
        self.assertEqual(obs.native_failure_evidence(self.root,self.state,"claude",payload,self.base)["matched"],0)
        write(begin,{**end,"sessionId":"foreign-session"})
        self.assertIsNone(obs.native_failure_evidence(self.root,self.state,"claude",payload,self.base))
        self.assertIsNone(obs.native_failure_evidence(self.root,self.state,"codex",payload,self.base))

    def test_duplicate_observation_cannot_overwrite_original(self):
        payload = {"tool_use_id": "same-call", "tool_name": "Read", "tool_input": {"path": "first"}}
        obs.observe(self.root, self.state, "claude", "PreToolUse", payload)
        folder = obs.area(self.root, self.state["nonce"], "observations")
        before = {p.name: p.read_bytes() for p in folder.glob("*.json")}
        with self.assertRaisesRegex(ValueError, "Duplicate observation"):
            obs.observe(self.root, self.state, "claude", "PreToolUse", dict(payload, tool_input={"path": "changed"}))
        self.assertEqual(before, {p.name: p.read_bytes() for p in folder.glob("*.json")})

    def test_incomplete_pairs_and_coverage_marker(self):
        obs.observe(self.root, self.state, "claude", "PreToolUse",
                    {"tool_use_id": "only-pre", "tool_name": "Read", "tool_input": {}})
        result = obs.summary(self.root, self.state)
        self.assertEqual(result["pending"], 1)
        self.assertEqual(result["coverage"], "incomplete")
        folder = obs.area(self.root, self.state["nonce"], "observations")
        life.save(folder / "coverage-error.json", {"error": "fixture"})
        self.assertEqual(obs.summary(self.root, self.state)["events"], 1)


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "installed"
        self.root.mkdir()
        self.repo = self.base / "project"
        self.repo.mkdir()
        self.git("init")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "core.autocrlf", "false")
        self.git("config", "commit.gpgsign", "false")
        (self.repo / "app.txt").write_bytes(b"original\r\n")
        (self.repo / "gone.txt").write_bytes(b"gone")
        (self.repo / ".gitignore").write_text("secret.txt\n")
        self.git("add", ".")
        self.git("commit", "-m", "base")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], capture_output=True, check=True).stdout

    def test_recover_exact_bytes_without_touching_project_or_index(self):
        (self.repo / "app.txt").write_bytes(b"staged\r\n")
        self.git("add", "app.txt")
        (self.repo / "app.txt").write_bytes(b"dirty\r\n\x00")
        (self.repo / "gone.txt").unlink()
        (self.repo / "secret.txt").write_text("secret")
        (self.repo / "untracked.txt").write_text("not captured")
        before = self.git("status", "--porcelain", "-z")
        index = (self.repo / ".git/index").read_bytes()
        snap = obs.checkpoint(self.root, self.repo, "b" * 64)
        self.assertEqual(snap["status"], "available")
        self.assertEqual(before, self.git("status", "--porcelain", "-z"))
        self.assertEqual(index, (self.repo / ".git/index").read_bytes())
        (self.repo / "app.txt").write_bytes(b"new")
        target = self.base / "restored"
        result = obs.recover(self.root, self.repo, snap["id"], target)
        self.assertEqual(result["missing_at_checkpoint"], ["gone.txt"])
        self.assertEqual((target / "app.txt").read_bytes(), b"dirty\r\n\x00")
        self.assertFalse((target / "secret.txt").exists())
        self.assertFalse((target / "untracked.txt").exists())
        self.assertEqual((self.repo / "app.txt").read_bytes(), b"new")
        with self.assertRaises(ValueError):
            obs.recover(self.root, self.repo, snap["id"], target)
        with self.assertRaises(ValueError):
            obs.recover(self.root, self.repo, snap["id"], self.repo / "nested")

    def test_checkpoints_reuse_same_git_objects(self):
        first = obs.checkpoint(self.root, self.repo, "d" * 64)
        second = obs.checkpoint(self.root, self.repo, "e" * 64)
        one = life.load(obs.area(self.root, first["id"], "checkpoints") / "manifest.json")
        two = life.load(obs.area(self.root, second["id"], "checkpoints") / "manifest.json")
        self.assertEqual(one["tree"], two["tree"])
        stores = list((self.root / "engineering-state" / "checkpoint-objects").glob("*.git"))
        self.assertEqual(len(stores), 1)
        refs = obs.git(self.root, "for-each-ref", "--format=%(refname)", "refs/checkpoints/",
                       gitdir=stores[0]).decode().splitlines()
        self.assertEqual(len(refs), 2)
        obs.recover(self.root, self.repo, first["id"], self.base / "first")
        obs.recover(self.root, self.repo, second["id"], self.base / "second")

    def test_missing_manifest_entry_cannot_export_partial_tree(self):
        snap = obs.checkpoint(self.root, self.repo, "f" * 64)
        folder = obs.area(self.root, snap["id"], "checkpoints")
        manifest = life.load(folder / "manifest.json")
        del manifest["files"]["app.txt"]
        life.save(folder / "manifest.json", manifest)
        target = self.base / "incomplete"
        with self.assertRaisesRegex(ValueError, "manifest differs from stored tree"):
            obs.recover(self.root, self.repo, snap["id"], target)
        self.assertFalse(target.exists())

    def test_tampered_blob_manifest_never_published(self):
        snap = obs.checkpoint(self.root, self.repo, "c" * 64)
        folder = obs.area(self.root, snap["id"], "checkpoints")
        manifest = life.load(folder / "manifest.json")
        manifest["files"]["app.txt"]["sha256"] = "0" * 64
        life.save(folder / "manifest.json", manifest)
        target = self.base / "bad"
        with self.assertRaisesRegex(ValueError, "integrity"):
            obs.recover(self.root, self.repo, snap["id"], target)
        self.assertFalse(target.exists())


class NativeUsageTests(unittest.TestCase):
    def test_codex_cumulative_and_identity(self):
        events = [{"type":"session_meta","payload":{"id":"s"}},
                  {"type":"event_msg","payload":{"type":"token_count","info":{"total_token_usage":{"input_tokens":12,"cached_input_tokens":3,"output_tokens":5}}}}]
        self.assertEqual(obs.token_counts("codex", events, "s"),
                         {"input_total":12,"cached_input":3,"cache_write":0,"output":5})
        with self.assertRaises(ValueError):
            obs.token_counts("codex", events, "other")

    def test_claude_dedup_and_delta(self):
        entry = {"type":"assistant","sessionId":"s","message":{"id":"m","usage":{"input_tokens":2,"cache_read_input_tokens":3,"cache_creation_input_tokens":4,"output_tokens":5}}}
        total = obs.token_counts("claude", [entry, entry], "s")
        self.assertEqual(total, {"input_total":9,"cached_input":3,"cache_write":4,"output":5})
        start = {"source":"same","counts":dict.fromkeys(obs.USAGE_KEYS,0)}
        end = {"source":"same","counts":total}
        self.assertEqual(obs.usage_delta(start,end),total)
        self.assertIsNone(obs.usage_delta(end,start))
        self.assertIsNone(obs.usage_delta(start,{**end,"source":"different"}))
        self.assertIsNone(obs.usage_snapshot("antigravity",{},"nonce"))

    def test_usage_snapshot_requires_native_scoped_file(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp).resolve()
            native = home / ".codex" / "sessions"
            native.mkdir(parents=True)
            path = native / "rollout.jsonl"
            rows = [{"type":"session_meta","payload":{"id":"s"}},
                    {"type":"event_msg","payload":{"type":"token_count","info":{
                        "total_token_usage":{"input_tokens":12,"output_tokens":5}}}}]
            raw = "".join(json.dumps(row) + "\n" for row in rows)
            path.write_text(raw, encoding="utf-8")
            payload = {"transcript_path":str(path),"session_id":"s"}
            measured = obs.usage_snapshot("codex",payload,"nonce",home)
            with patch.dict("os.environ", {"CODEX_HOME": str(native.parent)}):
                self.assertEqual(obs.usage_snapshot("codex",payload,"nonce"), measured)
            self.assertEqual(measured["counts"]["input_total"],12)
            self.assertNotIn(str(path),json.dumps(measured))
            self.assertIsNone(obs.usage_snapshot("codex",{**payload,"session_id":"other"},"nonce",home))
            outside = home / "other.jsonl"
            outside.write_text(raw,encoding="utf-8")
            self.assertIsNone(obs.usage_snapshot("codex",{**payload,"transcript_path":str(outside)},"nonce",home))
            path.write_text(raw + '{"partial":',encoding="utf-8")
            self.assertIsNone(obs.usage_snapshot("codex",payload,"nonce",home))


if __name__ == "__main__":
    unittest.main()
