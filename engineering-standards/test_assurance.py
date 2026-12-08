import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import assurance as a
import lifecycle as life
import install_memory


class KnowledgeTests(unittest.TestCase):
    def test_status_origin_and_rejected_recall(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp).resolve()
            (vault / ".engineering-memory.json").write_text('{"schema":1,"repository":"test/engineering-memory"}')
            (vault / ".beyin-exclusions.json").write_text('{"excluded_components":["agents_block"]}')
            (vault / "beyin.py").write_text("# test double")
            folder = vault / "knowledge/concepts"
            folder.mkdir(parents=True)
            for status in ("verified", "hypothesis", "rejected", "legacy"):
                p = folder / (status + ".md")
                p.write_text("old note" if status == "legacy" else
                             f"Status: {status}\nOrigin: both\nEvidence: fixture\nScope: fixture\nLimits: fixture\n")
            records = [{"source": "knowledge/concepts/" + name + ".md", "text": name}
                       for name in ("verified", "hypothesis", "rejected", "legacy")]
            with patch.object(life, "memory", return_value={"records": records}):
                self.assertEqual([r["status"] for r in life.recall(vault, "fixture")],
                                 ["verified-claim", "hypothesis", "unclassified"])
            with self.assertRaises(ValueError):
                a.knowledge(folder / "legacy.md")
            with (folder / "verified.md").open("a") as f:
                f.write("Status: hypothesis\n")
            with self.assertRaises(ValueError):
                a.knowledge(folder / "verified.md")

    def test_codex_handoff_is_blind_then_reviewed(self):
        req = {"required": ["handoff", "learning"], "project": "/fixture",
               "decisions": {"decisions.md": "hash"}, "experience": "PRODUCER_SECRET_MARKER"}
        reconstruction = {k: "fixture " + k for k in
                          ("purpose", "decisions", "constraints", "next_step", "gaps", "evidence")}
        with patch.object(a, "codex_call", side_effect=[reconstruction,
                {"verdict": "pass", "evidence": {"handoff": "source", "learning": "source"}, "findings": ""}]) as cli:
            result = a.codex_review(Path("codex"), req, "bound")
        self.assertEqual(result["request_sha256"], "bound")
        self.assertNotIn("PRODUCER_SECRET_MARKER", cli.call_args_list[0].args[1])
        self.assertIn("PRODUCER_SECRET_MARKER", cli.call_args_list[1].args[1])
        self.assertIn("fixture decisions", cli.call_args_list[1].args[1])
        with patch.object(a, "codex_call", return_value={"verdict": "insufficient", "evidence": {}, "findings": "missing source"}):
            with self.assertRaisesRegex(ValueError, "did not pass"):
                a.codex_review(Path("codex"), {"required": ["learning"], "project": "/fixture"}, "bound")

    def test_reviewer_rejects_self_asserted_or_stale_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            repo = root / "repo"
            repo.mkdir()
            script = root / "judge.py"
            script.write_text('print(\'{"request_sha256":"old","verdict":"pass","evidence":{"independent":"yes"}}\')')
            cfg = {"reviewer": {"path": str(script), "sha256": a.digest(script.read_bytes())}}
            with self.assertRaisesRegex(ValueError, "exact request"):
                a.review(repo, cfg, {"required": ["independent"], "version": "new"})
            script.write_text("print('changed')")
            with self.assertRaisesRegex(ValueError, "changed"):
                a.review(repo, cfg, {"required": ["independent"]})


    def test_independent_review_requires_nonempty_bounded_proof(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            repo = root / "repo"
            repo.mkdir()
            script = root / "judge.py"
            request = {"required": ["independent", "learning"], "version": "fixture"}
            for proof in ("source", "", "   ", 1, "x" * 4001):
                with self.subTest(proof=repr(proof)[:40]):
                    evidence = {"independent": "actual fixture reference", "learning": proof}
                    script.write_text(
                        "import sys,json,hashlib\n"
                        "raw=sys.stdin.buffer.read()\n"
                        "print(json.dumps({'request_sha256':hashlib.sha256(raw).hexdigest(),"
                        "'verdict':'pass','evidence':" + repr(evidence) + "}))\n", encoding="utf-8")
                    cfg = {"reviewer": {"path": str(script), "sha256": a.digest(script.read_bytes())}}
                    if proof == "source":
                        self.assertEqual(a.review(repo, cfg, request)["evidence"], evidence)
                    else:
                        with self.assertRaisesRegex(ValueError, "Independent evidence missing: learning"):
                            a.review(repo, cfg, request)


    def test_explicit_acceptance_coverage_blocks_incomplete_and_false_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            repo = root / "repo"
            repo.mkdir()
            script = root / "judge.py"
            criteria = {"scope":"Unrelated files remain unchanged",
                        "boundary":"Empty input is handled correctly"}
            request = a.bind_acceptance({"required":["independent"],"version":"fixture"},
                                        {"acceptance_criteria":criteria})
            good = {key:{"status":"pass","evidence":"fixture test reference"} for key in criteria}
            variants = [good, {"scope":good["scope"]},
                        {**good,"boundary":{"status":"fail","evidence":"failed test"}},
                        {**good,"boundary":{"status":"insufficient","evidence":"not observed"}},
                        {**good,"boundary":{"status":"pass","evidence":""}},
                        {**good,"invented":good["scope"]}]
            for index, results in enumerate(variants):
                script.write_text("import sys,json,hashlib\n"
                    "raw=sys.stdin.buffer.read()\n"
                    "print(json.dumps({'request_sha256':hashlib.sha256(raw).hexdigest(),"
                    "'verdict':'pass','evidence':{'independent':'general proof'},"
                    "'acceptance_results':" + repr(results) + "}))\n",encoding="utf-8")
                cfg = {"reviewer":{"path":str(script),"sha256":a.digest(script.read_bytes())},
                       "acceptance_criteria":criteria}
                if index == 0:
                    self.assertEqual(a.review(repo,cfg,request)["acceptance_results"],good)
                else:
                    with self.assertRaises(ValueError):
                        a.review(repo,cfg,request)
            with self.assertRaisesRegex(ValueError,"do not match"):
                a.review(repo,cfg,{"required":["independent"],"version":"fixture"})
            with self.assertRaises(ValueError):
                a.acceptance_criteria({"invalid key":"criterion"})
            self.assertNotIn("acceptance_criteria",a.bind_acceptance({"required":["learning"]},cfg))

    def test_codex_acceptance_uses_existing_call_and_exact_ids(self):
        criteria = {"scope":"Preserve unrelated files"}
        request = a.bind_acceptance({"required":["independent"],"project":"/fixture"},
                                    {"acceptance_criteria":criteria})
        result = {"verdict":"pass","evidence":{"independent":"test"},"findings":"",
                  "acceptance_results":{"scope":{"status":"pass","evidence":"diff reference"}}}
        with patch.object(a,"codex_call",return_value=result) as call:
            actual = a.codex_review(Path("codex"),request,"bound")
        self.assertEqual(call.call_count,1)
        self.assertEqual(actual["acceptance_results"],result["acceptance_results"])
        self.assertEqual(call.call_args.args[2]["properties"]["acceptance_results"]["required"],["scope"])


class SyncTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.remote = self.base / "remote.git"
        self.one = self.base / "one"
        self.two = self.base / "two"
        self.one.mkdir()
        self.git(self.one, "init", "-b", "main")
        self.configure(self.one)
        (self.one / ".gitignore").write_text(install_memory.IGNORE)
        (self.one / ".engineering-memory.json").write_text('{"schema":1,"repository":"test/engineering-memory"}')
        (self.one / "README.md").write_text("test vault")
        self.git(self.one, "add", ".gitignore", ".engineering-memory.json", "README.md")
        self.git(self.one, "commit", "-m", "base")
        subprocess.run(["git", "clone", "--bare", str(self.one), str(self.remote)],
                       check=True, capture_output=True)
        self.git(self.one, "remote", "add", "origin", str(self.remote))
        subprocess.run(["git", "clone", str(self.remote), str(self.two)], check=True, capture_output=True)
        self.configure(self.two)
        for v in (self.one, self.two):
            (v / "beyin.py").write_text("# test double")
            (v / ".beyin-exclusions.json").write_text('{"excluded_components":["agents_block"]}')
        # The only mocks are the GitHub remote identity/visibility checks.
        # Git commit, fetch, fast-forward, push and outbox are real.
        for name, val in (("identity", "test/engineering-memory"), ("private_remote", None)):
            p = patch.object(a, name, return_value=val)
            p.start()
            self.addCleanup(p.stop)

    def configure(self, repo):
        self.git(repo, "config", "user.name", "Synthetic")
        self.git(repo, "config", "user.email", "test@example.invalid")
        self.git(repo, "config", "commit.gpgsign", "false")

    def git(self, repo, *args):
        return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True).stdout

    def note(self, repo, name, text):
        path = repo / "knowledge/concepts" / (name + ".md")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("Status: hypothesis\nOrigin: both\nEvidence: fixture\nScope: test\nLimits: unverified\n" + text)
        return {path.relative_to(repo).as_posix(): a.digest(path.read_bytes())}

    def test_offline_commit_and_retry_cross_clone(self):
        notes = self.note(self.one, "first", "new information")
        before = a.head(self.one)
        with patch.object(a, "private_remote", side_effect=ValueError("offline")):
            result = a.synchronize(self.one, notes)
        self.assertEqual(result["status"], "pending")
        self.assertNotEqual(before, a.head(self.one))
        self.assertEqual(a.head(self.remote), before)
        self.assertEqual(a.outbox(self.one)[1], [a.head(self.one)])
        result = a.synchronize(self.one)
        self.assertEqual(result["status"], "synced", result)
        self.assertEqual(a.head(self.remote), a.head(self.one))
        self.assertEqual(a.outbox(self.one)[1], [])
        result = a.synchronize(self.two)
        self.assertEqual(result["status"], "synced", result)
        self.assertEqual(a.head(self.two), a.head(self.one))
        self.assertIn("new information", (self.two / next(iter(notes))).read_text())

    def test_unreviewed_note_not_in_commit(self):
        notes = self.note(self.one, "allowed", "approved candidate")
        other = self.note(self.one, "unreviewed", "do not publish")
        result = a.synchronize(self.one, notes)
        self.assertEqual(result["status"], "pending")
        self.assertIn("Unreviewed local memory changes", result["reason"])
        remote_paths = self.git(self.remote, "ls-tree", "-r", "--name-only", "HEAD").decode()
        self.assertIn(next(iter(notes)), remote_paths)
        self.assertNotIn(next(iter(other)), remote_paths)
        self.assertTrue((self.one / next(iter(other))).is_file())

    def test_divergence_preserves_both_commits(self):
        first = self.note(self.one, "first", "local")
        with patch.object(a, "private_remote", side_effect=ValueError("offline")):
            self.assertEqual(a.synchronize(self.one, first)["status"], "pending")
        local = a.head(self.one)
        second = self.note(self.two, "second", "remote")
        self.assertEqual(a.synchronize(self.two, second)["status"], "synced")
        remote = a.head(self.remote)
        result = a.synchronize(self.one)
        self.assertIn("diverged", result["reason"])
        self.assertEqual(a.head(self.one), local)
        self.assertEqual(a.head(self.remote), remote)

    def test_interrupted_commit_recovers_exact_intent(self):
        notes = self.note(self.one, "interrupted", "recoverable")
        original = a.recover_intent
        def interrupt(vault, path, pending):
            if (vault / ".git/engineering-memory-intent.json").exists():
                a.git(vault, "commit", "-m", "Record reviewed engineering learning")
                raise OSError("simulated interruption after commit")
            return original(vault, path, pending)
        with patch.object(a, "recover_intent", side_effect=interrupt):
            self.assertEqual(a.synchronize(self.one, notes)["status"], "pending")
        self.assertTrue((self.one / ".git/engineering-memory-intent.json").is_file())
        self.assertEqual(a.outbox(self.one)[1], [])
        result = a.synchronize(self.one)
        self.assertEqual(result["status"], "synced", result)
        self.assertFalse((self.one / ".git/engineering-memory-intent.json").exists())
        self.assertEqual(a.head(self.one), a.head(self.remote))

    def test_unreviewed_commit_and_stale_note_never_pushed(self):
        notes = self.note(self.one, "bad", "before")
        self.note(self.one, "bad", "after")
        before = a.head(self.remote)
        result = a.synchronize(self.one, notes)
        self.assertEqual(result.get("status"), "pending", result)
        self.assertIn("changed since review", result.get("reason", ""))
        self.assertEqual(a.head(self.remote), before)
        self.git(self.one, "add", "--", next(iter(notes)))
        self.git(self.one, "commit", "-m", "not reviewed by outbox")
        result = a.synchronize(self.one)
        self.assertEqual(result["status"], "pending", result)
        self.assertIn("Unreviewed local commits", result["reason"])
        self.assertNotEqual(a.head(self.one), a.head(self.remote))



class ProcessQualityTests(unittest.TestCase):
    def test_process_dimensions_are_separate_and_missing_is_unknown(self):
        import assurance as a
        quality = {name: {"status":"insufficient","evidence":"No relevant observed evidence"}
                   for name in a.PROCESS_DIMENSIONS}
        quality["tool_use"] = {"status":"deficient","evidence":"Observed failed call id"}
        self.assertEqual(a.process_quality(quality), quality)
        self.assertIsNone(a.process_quality(None))
        with self.assertRaises(ValueError):
            a.process_quality({"tool_use": quality["tool_use"]})
        with self.assertRaises(ValueError):
            a.process_quality({**quality,"harness_reliability":{"status":"adequate","evidence":""}})

class MethodReviewTests(unittest.TestCase):
    def test_task_strategy_preserves_all_evidence(self):
        import experiments
        request = {"required":["independent"],"project":"/fixture",
                   "decisions":{},"observations":{},"check_diagnostics":[
                       {"status":"passed"},{"status":"failed"}]}
        valid = {"verdict":"pass","evidence":{"independent":"fixture"},"findings":""}
        with patch.object(a,"codex_call",return_value=valid) as call:
            result = a.codex_review(None,request,"key")
            self.assertEqual(result["verdict"],"pass")
            self.assertIn("indices in suggested order: [1, 0]",call.call_args.args[1])
            self.assertIn('"status": "passed"',call.call_args.args[1])
            self.assertIn('"status": "failed"',call.call_args.args[1])
        with patch.object(experiments,"call_method",return_value={"guidance":"fixture","check_order":[1]}), \
             patch.object(a,"codex_call") as call:
            with self.assertRaisesRegex(ValueError,"omitted or invented"):
                a.codex_review(None,request,"key")
            call.assert_not_called()

    def test_campaign_review_does_not_execute_evolvable_verification(self):
        import experiments
        request = {"required":["independent","method_independence"],"project":"/fixture",
                   "decisions":{},"observations":{},
                   "campaign":{"method_target":"verification",
                       "evaluation_artifacts":[str(i)*64 for i in range(4)],
                       "method_suites":{name:{"manifest":"/fixture/"+name+".json",
                           "manifest_sha256":"a"*64,"dataset":"/fixture/"+name,
                           "dataset_sha256":"b"*64,"task_count":1}
                           for name in ("development","holdout")}}}
        answer = {"verdict":"pass","evidence":{"independent":"independent tests",
                  "method_independence":"frozen coverage and protected controller checked"},"findings":""}
        with patch.object(experiments,"call_method",side_effect=AssertionError("mutable strategy called")), \
             patch.object(a,"codex_call",return_value=answer) as call:
            result = a.codex_review(None,request,"key")
            self.assertEqual(result["evidence"]["method_independence"],answer["evidence"]["method_independence"])
            self.assertIn("no acceptance rule, authority, or evidence was weakened",call.call_args.args[1])
            self.assertIn("frozen task verifiers",call.call_args.args[1])
        request["campaign"].pop("method_suites")
        with patch.object(a,"codex_call") as call:
            with self.assertRaisesRegex(ValueError,"lacks frozen benchmark evidence"):
                a.codex_review(None,request,"key")
            call.assert_not_called()


if __name__ == "__main__":
    unittest.main()
