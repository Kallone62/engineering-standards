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

    def test_independent_codex_launch_keeps_read_only_windows_backend(self):
        def completed(argv, **kwargs):
            dest = Path(argv[argv.index("--output-last-message")+1])
            dest.write_text(json.dumps({"fixture":"pass"}),encoding="utf-8")
            return subprocess.CompletedProcess(argv,0,b"",b"")
        for platform in ("win32","linux"):
            with self.subTest(platform=platform), \
                 patch.object(a.sys,"platform",platform), \
                 patch.object(a.subprocess,"run",side_effect=completed) as run:
                result = a.codex_call(Path("codex"),"fixture",a.string_schema(["fixture"]))
                self.assertEqual(result,{"fixture":"pass"})
                argv=run.call_args.args[0]
                self.assertIn("--ignore-user-config",argv)
                self.assertIn("--ephemeral",argv)
                self.assertIn('approval_policy="never"',argv)
                self.assertEqual(argv[argv.index("--sandbox")+1],"read-only")
                self.assertIn("features.hooks=false",argv)
                self.assertNotIn("--dangerously-bypass-approvals-and-sandbox",argv)
                self.assertEqual('windows.sandbox="elevated"' in argv,platform=="win32")
                self.assertEqual(run.call_count,1)

    def test_codex_handoff_is_blind_then_reviewed(self):
        note = {"source": "knowledge/concepts/export.md", "commit": "a" * 40,
                "content": "The verified export accepts CSV only."}
        note["sha256"] = a.digest(note["content"].encode())
        req = {"required": ["handoff", "learning"], "project": "/fixture",
               "decisions": {"decisions.md": "hash"}, "experience": "PRODUCER_SECRET_MARKER",
               "existing_note": note}
        reconstruction = {k: "fixture " + k for k in
                          ("purpose", "decisions", "constraints", "next_step", "gaps", "evidence")}
        with patch.object(a, "codex_call", side_effect=[reconstruction,
                {"verdict": "pass", "evidence": {"handoff": "source", "learning": "source"}, "findings": ""}]) as cli:
            result = a.codex_review(Path("codex"), req, "bound")
        self.assertEqual(result["request_sha256"], "bound")
        self.assertNotIn("PRODUCER_SECRET_MARKER", cli.call_args_list[0].args[1])
        self.assertIn("PRODUCER_SECRET_MARKER", cli.call_args_list[1].args[1])
        self.assertIn("fixture decisions", cli.call_args_list[1].args[1])
        self.assertNotIn(note["content"], cli.call_args_list[0].args[1])
        learning_prompt = cli.call_args_list[1].args[1]
        request_data = learning_prompt.split("\nRequest data: ")[1].split("\nBlind reconstruction data:")[0]
        self.assertEqual(json.loads(request_data)["existing_note"], note)
        self.assertIn("inspect only its supplied content", learning_prompt)
        self.assertIn("does not establish independent verification or production readiness", learning_prompt)
        self.assertIn("Return insufficient for an unsupported claim", learning_prompt)
        with patch.object(a, "codex_call", return_value={"verdict": "insufficient", "evidence": {}, "findings": "missing source"}):
            with self.assertRaisesRegex(ValueError, "did not pass"):
                a.codex_review(Path("codex"), {"required": ["learning"], "project": "/fixture"}, "bound")

    def test_review_prefix_stays_identical_across_projects_and_evidence(self):
        standards = {"rule.md": {"text": "Shared stable contents", "sha256": "fixture"}}
        prefixes = []
        for suffix in ("first", "second"):
            project, path = "/project-" + suffix, "decisions-" + suffix + ".md"
            request = {"project": project, "required": ["handoff", "learning"],
                       "decisions": {path: "hash-" + suffix}, "experience": "evidence-" + suffix,
                       "engineering_standards": standards}
            blind = dict.fromkeys(("purpose", "decisions", "constraints", "next_step", "gaps", "evidence"),
                                  "blind-" + suffix)
            accepted = {"verdict": "pass", "evidence": {"handoff": "source", "learning": "source"},
                        "findings": ""}
            with patch.object(a, "codex_call", side_effect=[blind, accepted]) as cli:
                a.codex_review(Path("codex"), request, "bound")
            blind_prompt, review_prompt = (call.args[1] for call in cli.call_args_list)
            blind_rules, blind_data = blind_prompt.split("\nRequest data: ")
            review_rules, task = review_prompt.split("\nReview scope: ")
            scope_json, review_data = task.split("\nRequest data: ")
            request_json, reconstruction_json = review_data.split("\nBlind reconstruction data: ")
            self.assertEqual(json.loads(blind_data), {"project": project, "decisions": [path]})
            self.assertEqual(json.loads(scope_json), {"project": project})
            self.assertEqual(json.loads(request_json), {k: v for k, v in request.items()
                                                       if k not in ("engineering_standards", "project")})
            self.assertEqual(json.loads(reconstruction_json), blind)
            for prompt in (blind_prompt, review_prompt):
                self.assertEqual(prompt.count(project), 1)
                self.assertEqual(prompt.count("Shared stable contents"), 1)
            self.assertIn("Fresh maintainer", blind_rules)
            self.assertIn("For learning compare", review_rules)
            prefixes.append((blind_rules, review_rules))
        self.assertEqual(prefixes[0], prefixes[1])

    def test_authorized_goal_precedes_changing_review_data_and_keeps_receipt(self):
        goal_scope = {"objective": "Export the ledger", "constraints": ["Read only"],
                      "acceptance_criteria": {"export": "Exact CSV output"}}
        verified = {"status": "pass", "evidence": "fixture reference"}
        reply = {"verdict": "pass", "evidence": {"independent": "source"}, "findings": "",
                 "acceptance_results": {"rows": verified, "order": verified}, "goal_results": {"export": verified}}
        prefixes = []
        schemas = []
        for suffix, project_criteria in (("one", {"rows": "Preserve all rows", "order": "Keep row order"}),
                                        ("two", {"order": "Keep row order", "rows": "Preserve all rows"})):
            config = {"reviewer": {"kind": "codex"}, "acceptance_criteria": project_criteria}
            request = {"nonce": "nonce-" + suffix, "project": "/ledger", "required": ["independent"],
                       "observations": {"result": "observation-" + suffix},
                       "goal_review": {"attempt": "attempt-" + suffix, "goal_id": "ledger-goal",
                                       "unknown": suffix, **goal_scope},
                       "acceptance_criteria": project_criteria}
            original = json.dumps(request, sort_keys=True).encode()
            with patch.object(a, "reviewer_path", return_value=Path("codex")), \
                 patch.object(a, "codex_call", return_value=reply) as call:
                receipt = a.review(Path("/ledger"), config, request)
            prefix, data = call.call_args.args[1].split("\nRequest data: ")
            scope = json.loads(prefix.split("\nReview scope: ")[1])
            self.assertEqual(scope, {"project": "/ledger", "acceptance_criteria": project_criteria,
                                     "goal_review": goal_scope})
            current = json.loads(data.split("\nBlind reconstruction data: ")[0])
            self.assertEqual(current, {"nonce": request["nonce"], "required": ["independent"],
                "observations": request["observations"], "goal_review": {
                    "attempt": "attempt-" + suffix, "goal_id": "ledger-goal", "unknown": suffix}})
            self.assertEqual(receipt["request_sha256"], a.digest(original))
            self.assertEqual(json.dumps(request, sort_keys=True).encode(), original)
            prefixes.append(prefix)
            schemas.append(json.dumps(call.call_args.args[2]))
        self.assertEqual(prefixes[0], prefixes[1])
        self.assertEqual(schemas[0], schemas[1])

    def test_campaign_hypothesis_precedes_candidate_and_evaluation(self):
        plan = {"objective": "Reduce setup time", "hypothesis": "Reuse an invariant input",
                "baseline": "approved baseline"}
        evidence = {"candidate": "candidate revision", "evaluation": {"observations": ["result"]}}
        request = {"nonce": "trial", "project": "/release", "campaign": {**evidence, **plan}}
        scoped, current = a.native_review_data(request).split("\nRequest data: ")
        self.assertEqual(json.loads(scoped.removeprefix("Review scope: ")),
                         {"project": "/release", "campaign": plan})
        self.assertEqual(json.loads(current), {"nonce": "trial", "campaign": evidence})

    def test_lifecycle_guidance_includes_reusable_capabilities(self):
        prompt = life.LIFECYCLE_GUIDANCE
        self.assertIn("yeniden kullanılabilir yazılım kabiliyetlerini de değerlendir", prompt)
        self.assertIn("kullanıcı istemeden", prompt)
        self.assertIn("kaynak depo/dosya ve sürüm", prompt)
        self.assertRegex(prompt, "[İi]lgili kabiliyetleri ortak hafızada ara")
        self.assertIn("gereksinimler, test sonuçları ve bilinen sınırlarıyla karşılaştır", prompt)
        self.assertIn("hedefli testle gider", prompt)
        self.assertIn("dış araştırmayı açık kalan ihtiyaç veya değişen koşulla sınırla", prompt)
        self.assertIn('"existing_note"', prompt)
        self.assertIn("gereksiz tekrar kayıt üretme", prompt.lower())

    def test_learning_reviewer_checks_capability_records_without_forcing_duplicates(self):
        req = {"required": ["learning"], "project": "/fixture"}
        reply = {"verdict": "fail", "evidence": {"learning": "missing reusable module note"},
                 "findings": "Missing capability record"}
        with patch.object(a, "codex_call", return_value=reply) as call:
            with self.assertRaisesRegex(ValueError, "did not pass"):
                a.codex_review(Path("codex"), req, "bound")
        prompt = call.call_args.args[1]
        self.assertIn("newly created software capabilities for cross-project reuse", prompt)
        self.assertIn("source repository/file and version", prompt)
        self.assertIn("Reject an actually missing required capability record", prompt)
        self.assertIn("Do not require duplicate notes, notes for every helper", prompt)
        self.assertIn("distinguish reusable code from production readiness", prompt)

        reply = {"verdict": "pass", "evidence": {"independent": "checked"}, "findings": ""}
        with patch.object(a, "codex_call", return_value=reply) as call:
            a.codex_review(Path("codex"), {"required": ["independent"], "project": "/fixture"}, "bound")
        self.assertNotIn("newly created software capabilities for cross-project reuse", call.call_args.args[1])
        self.assertNotIn("require the Stop hook's existing_note evidence", call.call_args.args[1])

    def test_current_mechanical_evidence_is_separate_from_historical_claims(self):
        request = {"required":["learning"],"project":"/fixture",
                   "mechanical_evidence":{"source":"local_stop_hook","scope":"current_turn"}}
        reply = {"verdict":"pass","evidence":{"learning":"fixture"},"findings":""}
        with patch.object(a,"codex_call",return_value=reply) as call:
            a.codex_review(Path("codex"),request,"fixture")
        prompt = call.call_args.args[1]
        self.assertIn("not the producer's assertion",prompt)
        self.assertIn("unless the current conclusion depends on them",prompt)
        self.assertIn("not semantic correctness",prompt)
        self.assertIn("report insufficient evidence",prompt)

    def test_check_only_review_does_not_expand_to_project_release(self):
        req={"required":["learning"],"project":"/fixture",
             "task_scope":{"kind":"approved_check_only"}}
        reply={"verdict":"pass","evidence":{"learning":"verified command"},
               "findings":"Unrelated pre-existing defect"}
        with patch.object(a,"codex_call",return_value=reply) as call:
            result=a.codex_review(Path("codex"),req,"bound")
        prompt=call.call_args.args[1]
        self.assertIn("start hook matched the user's exact command",prompt)
        self.assertIn("not a Git delivery",prompt)
        self.assertIn("do not require staging",prompt)
        self.assertIn("If the worktree changed",prompt)
        self.assertEqual(result["findings"],reply["findings"])

    def test_native_review_receives_standards_and_concrete_rejection(self):
        quality = {name:{"status":"insufficient","evidence":"No observation"}
                   for name in a.PROCESS_DIMENSIONS}
        request = {"required":["learning"],"project":"/fixture","process_evaluation":True,
                   "task_scope":{"kind":"approved_check_only"},
                   "engineering_standards":{"rule.md":{"sha256":"fixture","text":"Exact shared rule"}}}
        base = {"verdict":"pass","evidence":{"learning":"reviewed no-learning rationale"},
                "findings":"Check succeeded; unrelated files not observed",
                "process_quality":quality,"blocking_reason":""}
        with patch.object(a,"codex_call",return_value=base) as call:
            result=a.codex_review(Path("codex"),request,"bound")
        self.assertEqual(result["verdict"],"pass")
        prompt=call.call_args.args[1]
        self.assertEqual(prompt.count("Exact shared rule"),1)
        self.assertIn("unavailable unrelated file",prompt)
        self.assertIn("not automatically a violation",prompt)
        self.assertIn("Required learning, knowledge, handoff and task evidence remain mandatory",prompt)
        self.assertIn("blocking_reason",call.call_args.args[2]["required"])
        rejected={**base,"verdict":"insufficient",
                  "blocking_reason":"learning: required evidence for claimed recovery unavailable",
                  "findings":"All checks passed. " + "x"*1800}
        with patch.object(a,"codex_call",return_value=rejected):
            with self.assertRaises(ValueError) as ctx:
                a.codex_review(Path("codex"),request,"bound")
        # The mutation audit distinguishes failed assertions from test crashes.
        # Require the same concrete rejection type, with an explicit assertion.
        self.assertIsInstance(ctx.exception, a.ReviewRejected)
        self.assertIn("learning: required evidence",str(ctx.exception))
        receipt=ctx.exception.diagnostic()
        self.assertEqual(receipt["verdict"],"insufficient")
        self.assertEqual(receipt["blocking_reason"],rejected["blocking_reason"])
        self.assertEqual(receipt["evidence"],rejected["evidence"])
        self.assertEqual(receipt["findings"],rejected["findings"])
        for bad in ({**rejected,"blocking_reason":""},{**base,"blocking_reason":"unresolved requirement"}):
            with patch.object(a,"codex_call",return_value=bad):
                with self.assertRaises(ValueError):
                    a.codex_review(Path("codex"),request,"bound")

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

    def test_external_rejection_reaches_next_goal_turn_without_accepting_it(self):
        import goal
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            repo = root / "repo"
            repo.mkdir()
            reviewer = root / "reviewer.py"
            reviewer.write_text(
                "import hashlib, json, sys\n"
                "key = hashlib.sha256(sys.stdin.buffer.read()).hexdigest()\n"
                "print(json.dumps({'request_sha256': key, 'verdict': 'fail',\n"
                "  'blocking_reason': 'CSV export omits the final row',\n"
                "  'findings': 'See export.csv',\n"
                "  'evidence': {'independent': 'Expected 10 rows, found 9',\n"
                "               'unrequested': 'irrelevant evidence'}}))\n", encoding="utf-8")
            config = {"reviewer": {"path": str(reviewer), "sha256": a.digest(reviewer.read_bytes())}}
            request = {"required": ["independent"], "process_evaluation": True}
            with self.assertRaises(a.ReviewRejected) as rejected:
                a.review(repo, config, request)
            diagnostic = rejected.exception.diagnostic()
            self.assertEqual(diagnostic["blocking_reason"], "CSV export omits the final row")
            self.assertEqual(diagnostic["evidence"], {"independent": "Expected 10 rows, found 9"})
            state = {"spec": {}, "attempt": "fixture", "history": []}
            receipt = {"status": "unverified", "rejected_review": diagnostic,
                       "failures": [str(rejected.exception)]}
            row = goal.evaluate_receipt(state, receipt, "version")
            self.assertEqual(row["status"], "unverified")
            self.assertEqual(row["results"], {})
            goal.record(state, row)
            prompt = goal.prompt_for(state)
            for text in ("CSV export omits the final row", "Expected 10 rows, found 9", "See export.csv"):
                self.assertIn(text, prompt)
            self.assertNotIn("irrelevant evidence", prompt)


    def test_independent_review_requires_nonempty_proof(self):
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
                    if isinstance(proof, str) and proof.strip():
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

    def test_second_project_waits_for_the_shared_memory(self):
        notes = self.note(self.one, "waiting", "from the second project")
        code = ("import sys, time\nfrom pathlib import Path\nimport assurance\n"
                "with assurance.lock(Path(sys.argv[1])):\n    print('held', flush=True)\n    time.sleep(1)")
        with subprocess.Popen([sys.executable, "-B", "-c", code, str(self.one)], stdout=subprocess.PIPE,
                              cwd=Path(a.__file__).parent) as first:
            self.assertEqual(first.stdout.readline().strip(), b"held")
            result = a.synchronize(self.one, notes)
        self.assertEqual(result["status"], "synced", result)

    def test_unreviewed_note_not_in_commit(self):
        notes = self.note(self.one, "allowed", "approved candidate")
        other = self.note(self.one, "unreviewed", "do not publish")
        preflight = a.synchronize(self.one, preflight=True)
        self.assertTrue(preflight.get("untracked_notes_only"), preflight)
        self.assertEqual(preflight["status"], "pending")
        result = a.synchronize(self.one, notes)
        self.assertEqual(result["status"], "synced", result)
        self.assertEqual(result["head"], a.head(self.remote))
        remote_paths = self.git(self.remote, "ls-tree", "-r", "--name-only", "HEAD").decode()
        self.assertIn(next(iter(notes)), remote_paths)
        self.assertNotIn(next(iter(other)), remote_paths)
        self.assertTrue((self.one / next(iter(other))).is_file())
        (self.one / "README.md").write_text("unreviewed tracked edit")
        pending = a.synchronize(self.one, notes)
        self.assertEqual(pending["status"], "pending")
        self.assertFalse(pending.get("untracked_notes_only"))

    def test_preflight_checks_push_access_even_when_heads_match(self):
        original = a.git
        def read_only(vault, *args, **kwargs):
            if args[:2] == ("push", "--dry-run"):
                raise ValueError("fixture write access refused")
            return original(vault, *args, **kwargs)
        with patch.object(a, "git", side_effect=read_only):
            result = a.synchronize(self.one, preflight=True)
        self.assertEqual(result.get("status"), "pending")
        self.assertIn("write access refused", result.get("reason", ""))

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


if __name__ == "__main__":
    unittest.main()
