import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import lifecycle as life
from install import run, NAMES
from hook_runtime import configured_checks


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.root = base / "installed"
        self.root.mkdir()
        docs = base / "source" / "docs"
        docs.mkdir(parents=True)
        for name in NAMES:
            (docs / name).write_text("# " + name, encoding="utf-8")
        run("install", self.root, docs)
        self.repo = base / "project"
        self.repo.mkdir()
        for args in (("init",), ("config", "user.email", "test@example.invalid"),
                     ("config", "user.name", "Test")):
            self.git(*args)
        self.file = self.repo / "app.txt"
        self.file.write_text("v1")
        self.git("add", "app.txt")
        self.git("commit", "-m", "base")
        self.repo = self.repo.resolve()
        self.vault = base / "engineering-memory"
        self.vault.mkdir()
        (self.vault / ".engineering-memory.json").write_text('{"schema":1,"repository":"owner/engineering-memory"}')
        (self.vault / ".beyin-exclusions.json").write_text('{"excluded_components":["agents_block"]}')
        (self.vault / "beyin.py").write_text("# test double")
        self.note = self.vault / "knowledge/concepts/lesson.md"
        self.note.parent.mkdir(parents=True)
        self.note.write_text("initial")
        sync = patch.object(life.assurance, "synchronize", return_value={"status": "synced", "head": "synthetic"})
        sync.start()
        self.addCleanup(sync.stop)
        self.payload = {"cwd": str(self.repo), "session_id": "session", "prompt": "test"}
        self.p = life.session_path(self.root, self.repo, life.sha(b"claude\0session"))

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True)

    def event(self, event, **extra):
        return life.dispatch(self.root, "claude", event, dict(self.payload, **extra), self.vault)

    def start(self):
        life.enable(self.root, self.repo)
        with patch.object(life, "memory", return_value={"records": [{"source": "knowledge/concepts/lesson.md", "title": "lesson", "text": "prior result"}]}):
            out = self.event("UserPromptSubmit")
        self.assertIn(life.sha(b"knowledge/concepts/lesson.md"), json.dumps(out))
        self.assertNotIn("prior result", json.dumps(out))
        value = life.load(self.p)
        return self.p.stem.removeprefix("turn-") + "." + value["nonce"]

    def test_failed_check_diagnostics_survive_and_trigger_specific_recurrence(self):
        cfg = self.repo / "engineering" / "checks.json"
        cfg.parent.mkdir()
        cfg.write_text(json.dumps({"checks":[{"name":"fixture","argv":[sys.executable,"-c",
                       "raise AssertionError('PRIVATE_SENTINEL')"]}]}), encoding="utf-8")
        self.git("add",".")
        self.git("commit","-m","check fixture")
        life.enable(self.root,self.repo,approve=True)
        turns=[]
        for i in range(2):
            token=self.start()
            life.reflect(self.root,token,none="fixture",vault=self.vault,cwd=self.repo,
                         decision_review="reviewed")
            result=self.event("Stop")
            self.assertEqual(result["decision"],"block")
            self.assertIn("AssertionError",result["reason"])
            self.assertNotIn("PRIVATE_SENTINEL",result["reason"])
            turns.append(life.load(self.p)["nonce"])
        report=life.diagnostic_report(self.root,self.repo,turns[0])
        self.assertEqual(report["unavailable"],0)
        self.assertEqual(report["records"][0]["checks"][0]["status"],"failed")
        self.assertNotIn("PRIVATE_SENTINEL",json.dumps(report))
        active=life.policy(self.root,self.repo)
        signals=life.improvement_signals(self.root,self.repo,active)["signals"]
        specific=[s for s in signals if s["category"]=="diagnostic_pattern"]
        self.assertEqual(len(specific),1)
        self.assertEqual(set(specific[0]["sample_ids"]),set(turns))
        # A turn id from this project is not visible through another project.
        other=self.repo.parent/"other"
        other.mkdir()
        self.assertEqual(life.diagnostic_report(self.root,other,turns[0])["records"],[])

    def test_ordinary_turns_keep_instructions_before_changing_memory_and_turn_commands(self):
        self.assertEqual(life.session_guidance(self.root, "claude", self.payload), "")
        life.enable(self.root, self.repo)
        self.assertEqual(life.session_guidance(self.root, "claude", self.payload), life.LIFECYCLE_GUIDANCE)
        fallback = subprocess.run([sys.executable, "-B", str(self.root / "engineering" / "lifecycle.py"), "guidance"],
                                  stdout=subprocess.PIPE, check=True, encoding="utf-8",
                                  env={**os.environ, "PYTHONIOENCODING": "cp1252"})
        self.assertEqual(fallback.stdout.rstrip(), life.LIFECYCLE_GUIDANCE)
        prefixes = []
        for harness in ("claude", "codex", "antigravity"):
            for sid in ("first", "second"):
                with self.subTest(harness=harness, session=sid):
                    if harness == "antigravity":
                        event = "PreInvocation"
                        payload = {"workspacePaths": [str(self.repo)], "conversationId": sid,
                                   "lastUserInput": sid, "invocationNum": 0}
                    else:
                        event = "UserPromptSubmit"
                        payload = {"cwd": str(self.repo), "session_id": sid, "prompt": sid}
                    evidence = f"evidence-{harness}-{sid}"
                    reference = {"source_id": life.sha(evidence.encode()), "status": "hypothesis",
                                 "verification": {"status": "not_verified_claim"}}
                    record = {**reference, "source": "knowledge/concepts/" + evidence + ".md",
                              "note_sha256": "c" * 64, "excerpt_span": [0, len(evidence)], "title": evidence, "text": evidence}
                    with patch.object(life, "recall", return_value=[record]) as recall:
                        result = life.dispatch(self.root, harness, event, payload, self.vault)
                    recall.assert_called_once_with(self.vault, sid, self.root)
                    text = (result["injectSteps"][0]["ephemeralMessage"] if harness == "antigravity"
                            else result["hookSpecificOutput"]["additionalContext"])
                    prefix, command, current = text.partition('\n\npython -B "')
                    self.assertTrue(command)
                    self.assertIn(" guidance", prefix)
                    self.assertNotIn("Gereksiz tekrar kayıt üretme", text)
                    self.assertNotIn(evidence, text)
                    metadata = current.split("Hafıza adayları (metadata): ")[1].splitlines()[0]
                    self.assertEqual(json.loads(metadata), [reference])
                    self.assertIn("memory-recall --turn ", current)
                    self.assertIn(" submit ", current)
                    prefixes.append(prefix)
        self.assertEqual(len(set(prefixes)), 1)

    def test_turn_recall_resolves_selected_revision_without_reranking_or_exposing_stale_content(self):
        # start() searches the index for "prior result". The actual match is well past
        # the body preview; CRLF bytes and Unicode exercise the normalized offsets.
        self.note.write_bytes(("---\r\nheader: local\r\n---\r\n" + "Örnek 🧪\r\n" * 100
                               + "prior result: more details").encode("utf-8"))
        token = self.start()
        with patch.object(life, "memory", side_effect=AssertionError("Should never rerank")):
            records = life.turn_notes(self.root, token, self.repo, self.vault)
        self.assertEqual(records[0]["availability"], "available")
        self.assertEqual(records[0]["text"], "prior result")
        self.assertEqual(records[0]["source_id"], life.sha(records[0]["source"].encode()))
        self.assertNotIn("prior result", self.p.read_text(encoding="utf-8"))
        self.assertGreater(life.load(self.p)["recall_sources"][0]["excerpt_span"][0], 300)
        # A disposable home selects this vault through the same lookup as the installed CLI.
        import shutil
        isolated_home = self.repo.parent / "recall-home"
        isolated_home.mkdir()
        shutil.copytree(self.vault, isolated_home / "engineering-memory")
        cli_env = {**os.environ, "HOME": str(isolated_home), "USERPROFILE": str(isolated_home)}
        command = [sys.executable, "-B", str(self.root / "engineering" / "lifecycle.py"), "memory-recall", "--turn", token]
        result = subprocess.run(command, cwd=self.repo, env=cli_env, capture_output=True, check=True)
        self.assertEqual(json.loads(result.stdout), records)
        with patch.object(life, "memory", return_value={"records": [{"source": records[0]["source"],
                                                                     "text": "stale index text"}]}):
            hit = life.recall(self.vault, "fixture", self.root)[0]
        self.assertTrue(hit["text"].startswith("Örnek"))
        self.assertNotIn("stale index text", hit["text"])
        self.assertNotIn("header: local", hit["text"])
        self.note.write_text("Later private revision", encoding="utf-8")
        stale = life.turn_notes(self.root, token, self.repo, self.vault)
        self.assertEqual(stale[0]["availability"], "missing_or_changed")
        self.assertNotIn("text", stale[0])
        self.assertNotIn("Later private revision", json.dumps(stale))
        self.start()
        with self.assertRaisesRegex(ValueError, "Stale"):
            life.turn_notes(self.root, token, self.repo, self.vault)

    def test_improvement_signals_require_distinct_turns_current_configuration(self):
        self.start()
        self.assertEqual(self.event("Stop")["decision"], "block")
        active = life.policy(self.root, self.repo)
        self.assertEqual(life.improvement_signals(self.root, self.repo, active)["signals"], [])
        self.assertEqual(self.event("Stop")["decision"], "block")
        self.assertEqual(life.improvement_signals(self.root, self.repo, active)["signals"], [])
        self.start()
        self.assertEqual(self.event("Stop")["decision"], "block")
        signals = life.improvement_signals(self.root, self.repo, active)["signals"]
        self.assertEqual({s["category"] for s in signals}, {"reflection", "decision"})
        self.assertTrue(all(s["samples"] == 2 for s in signals))
        self.assertEqual(life.improvement_signals(self.root, self.repo, active, "codex")["signals"], [])
        changed = dict(active, checks_sha256="0" * 64)
        self.assertEqual(life.improvement_signals(self.root, self.repo, changed)["signals"], [])

    def test_campaign_receipt_joins_existing_learning_gate(self):
        token = self.start()
        from improvement import canonical
        plan = {"baseline":"b"*40}
        cid = life.sha(canonical(plan))
        area = life.campaign_area(self.root, self.repo)
        life.save(area / (cid + ".json"), {"schema":1,"plan":plan})
        folder = area / "runs" / cid
        folder.mkdir(parents=True)
        life.save(folder / "result.json", {"campaign_id":cid,"plan_sha256":cid,
                                          "status":"rejected_or_inconclusive","baseline":"b"*40})
        life.reflect(self.root, token, none="routine", vault=self.vault, cwd=self.repo,
                     decision_review="reviewed")
        self.assertIn("Improvement outcome requires learning reflection", self.event("Stop")["reason"])
        life.reflect(self.root, token, none="fixture has no reusable lesson", vault=self.vault,
                     cwd=self.repo, decision_review="reviewed", experience="Campaign "+cid+" failed")
        with patch.object(life.assurance, "review", return_value={"evidence":{"learning":"fixture"}}) as review:
            self.assertEqual(self.event("Stop"), {})
            self.assertEqual(review.call_args.args[2]["campaign_receipts"][0]["campaign_id"], cid)
        self.assertEqual(life.campaign_receipts(self.root, self.repo), [])

    def publication_fixture(self):
        from improvement import canonical
        plan = {"baseline":"b"*40}
        cid = life.sha(canonical(plan))
        area = life.campaign_area(self.root, self.repo)
        life.save(area / (cid + ".json"), {"schema":1,"plan":plan})
        folder = area / "runs" / cid
        folder.mkdir(parents=True)
        path = folder / "result.json"
        candidate = "c"*40
        life.save(path, {"campaign_id":cid,"plan_sha256":cid,
                         "status":"ready_for_independent_review","baseline":"b"*40,
                         "candidate":candidate,"evaluation":{"verdict":"candidate_for_independent_review"}})
        adopted = area / ("adopted-" + cid + ".json")
        life.save(adopted, {"campaign_id":cid,"baseline":"b"*40,"candidate":candidate,
                           "status":"adopted_locally","result_sha256":life.sha(path.read_bytes())})
        publication = {"schema":1,"campaign_id":cid,"baseline":"b"*40,"candidate":candidate,
                       "result_sha256":life.sha(path.read_bytes()),
                       "adoption_sha256":life.sha(adopted.read_bytes()),
                       "status":"published","published":True,"installed":False,
                       "ci":{"head_sha":candidate,"branch":"engineering-validation-"+candidate[:16],
                             "run_id":123,"jobs":["tests (ubuntu-latest)","tests (windows-latest)"]}}
        return cid, area / ("published-" + cid + ".json"), publication

    def test_publication_and_installation_reopen_learning_receipt(self):
        token = self.start()
        cid, path, publication = self.publication_fixture()
        local = life.campaign_receipts(self.root, self.repo)[0]
        self.assertEqual(local["status"], "adopted_locally")
        life.acknowledge_campaigns(self.root, self.repo, [local])
        self.assertEqual(life.campaign_receipts(self.root, self.repo), [])
        life.save(path, publication)
        published = life.campaign_receipts(self.root, self.repo)[0]
        self.assertEqual(published["status"], "published")
        self.assertTrue(published["published"])
        self.assertFalse(published["installed"])
        self.assertEqual(published["ci_run_id"], 123)
        life.acknowledge_campaigns(self.root, self.repo, [published])
        self.assertEqual(life.campaign_receipts(self.root, self.repo), [])
        life.save(path, {**publication,"status":"published_install_failed"})
        failed = life.campaign_receipts(self.root, self.repo)[0]
        self.assertEqual(failed["status"], "published_install_failed")
        self.assertFalse(failed["installed"])
        life.acknowledge_campaigns(self.root, self.repo, [failed])
        life.save(path, {**publication,"status":"published_and_installed","installed":True,
                         "installed_manifest_sha256":"d"*64})
        installed = life.campaign_receipts(self.root, self.repo)[0]
        self.assertEqual(installed["status"], "published_and_installed")
        self.assertTrue(installed["installed"])
        self.assertEqual(installed["installed_manifest_sha256"], "d"*64)
        # A previously reviewed publication cannot acknowledge the later installation.
        life.acknowledge_campaigns(self.root, self.repo, [published])
        self.assertEqual(life.campaign_receipts(self.root, self.repo), [installed])
        life.reflect(self.root, token, none="fixture no new reusable lesson", vault=self.vault,
                     cwd=self.repo, decision_review="reviewed", experience="Campaign "+cid+" installed")
        with patch.object(life.assurance, "review", return_value={"evidence":{"learning":"fixture"}}) as review:
            self.assertEqual(self.event("Stop"), {})
            self.assertEqual(review.call_args.args[2]["campaign_receipts"], [installed])
        self.assertEqual(life.campaign_receipts(self.root, self.repo), [])

    def test_invalid_publication_cannot_claim_installation(self):
        self.start()
        _, path, publication = self.publication_fixture()
        for invalid in (
            {**publication,"candidate":"f"*40},
            {**publication,"result_sha256":"f"*64},
            {**publication,"ci":{**publication["ci"],"head_sha":"f"*40}},
            {**publication,"ci":{**publication["ci"],"jobs":["tests (ubuntu-latest)"]}},
            {**publication,"status":"published_and_installed","installed":True},
        ):
            with self.subTest(invalid=invalid):
                life.save(path, invalid)
                receipt = life.campaign_receipts(self.root, self.repo)[0]
                self.assertEqual(receipt["status"], "adopted_locally")
                self.assertNotIn("installed", receipt)
        # Older releases lack the two new evidence hashes, but still bind to the
        # campaign, adoption, candidate and CI identities.
        legacy = {k:v for k,v in publication.items() if k not in ("result_sha256","adoption_sha256")}
        life.save(path, legacy)
        self.assertEqual(life.campaign_receipts(self.root, self.repo)[0]["status"],"published")

    def test_process_evidence_reaches_evaluation_without_averaging(self):
        token=self.start()
        life.reflect(self.root,token,none="fixture",vault=self.vault,cwd=self.repo,
                     decision_review="reviewed",experience="fixture process")
        quality={name:{"status":"insufficient","evidence":"fixture unknown"}
                 for name in life.assurance.PROCESS_DIMENSIONS}
        quality["tool_use"]={"status":"deficient","evidence":"fixture observed failure"}
        with patch.object(life.assurance,"review",return_value={"evidence":{"learning":"fixture"},
                         "process_quality":quality}) as review:
            self.assertEqual(self.event("Stop"),{})
            self.assertTrue(review.call_args.args[2]["process_evaluation"])
        group=life.evaluation_report(self.root,self.repo)["groups"][0]
        self.assertEqual(group["process_review_samples"],1)
        self.assertEqual(group["process_quality"]["tool_use"]["deficient"],1)
        self.assertEqual(group["process_quality"]["harness_reliability"]["insufficient"],1)
        self.assertEqual(group["verified_duration_samples"],1)
        self.assertEqual(group["process_review_verdicts"]["pass"],1)

    def test_rejected_process_review_remains_evidence_not_acceptance(self):
        token=self.start()
        life.reflect(self.root,token,none="fixture",vault=self.vault,cwd=self.repo,
                     decision_review="reviewed",experience="fixture process")
        quality={name:{"status":"insufficient","evidence":"fixture unknown"}
                 for name in life.assurance.PROCESS_DIMENSIONS}
        quality["verification_quality"]={"status":"deficient","evidence":"fixture failed review"}
        with patch.object(life.assurance,"review",side_effect=life.assurance.ReviewRejected(
                         "Independent reviewer did not pass",quality,"fail",
                         blocking_reason="learning evidence missing",findings="Tests passed",
                         evidence={"learning":"Not established"})):
            self.assertEqual(self.event("Stop")["decision"],"block")
        state=life.load(self.p)
        self.assertEqual(state["rejected_review"]["blocking_reason"],"learning evidence missing")
        self.assertEqual(state["rejected_review"]["findings"],"Tests passed")
        self.assertNotIn("independent_evidence",state)
        self.assertIsNone(state["verified_version"])
        record=life.diagnostic_report(self.root,self.repo,state["nonce"])["records"][0]
        self.assertEqual(record["rejected_review"],state["rejected_review"])
        group=life.evaluation_report(self.root,self.repo)["groups"][0]
        self.assertEqual(group["unverified"],1)
        self.assertEqual(group["accepted_learning"],0)
        self.assertEqual(group["process_review_verdicts"]["fail"],1)
        self.assertEqual(group["process_quality"]["verification_quality"]["deficient"],1)

    def test_process_deficiencies_trigger_signals_after_distinct_turns(self):
        quality={name:{"status":"insufficient","evidence":"unknown"} for name in life.assurance.PROCESS_DIMENSIONS}
        quality["tool_use"]={"status":"deficient","evidence":"fixture"}
        for _ in range(2):
            token=self.start()
            life.reflect(self.root,token,none="fixture",vault=self.vault,cwd=self.repo,
                         decision_review="reviewed",experience="fixture process")
            with patch.object(life.assurance,"review",return_value={"evidence":{"learning":"fixture"},
                             "process_quality":quality}):
                self.assertEqual(self.event("Stop"),{})
        active=life.policy(self.root,self.repo)
        signals=life.improvement_signals(self.root,self.repo,active)["signals"]
        dimensions={s["process_dimension"] for s in signals if s["category"]=="process_deficiency"}
        self.assertEqual(dimensions,{"tool_use"})

    def test_cross_project_signal_requires_two_enabled_projects(self):
        from hook_runtime import read_text
        revision=life.sha(read_text(self.root/"engineering/manifest.json").encode())
        self.start()
        other=self.repo.parent/"other"
        other.mkdir()
        subprocess.run(["git","-C",str(other),"init"],check=True,capture_output=True)
        # Enable uses Git exclude; an initialized repo is enough for this fixture.
        life.enable(self.root,other)
        sample={"schema":1,"revision":revision,"policy":None,"harness":"claude",
                "status":"unverified","configuration_changed":False,
                "first_failure_categories":["memory_sync"],"failure_categories":["memory_sync"],
                "process_deficiencies":["harness_reliability"]}
        for i in range(2):
            life.save(life.evaluation_folder(self.root,self.repo)/((str(i+1)*64)+".json"),sample)
        self.assertEqual(life.cross_project_signals(self.root)["signals"],[])
        life.save(life.evaluation_folder(self.root,other)/("3"*64+".json"),sample)
        signals=life.cross_project_signals(self.root)["signals"]
        self.assertEqual({s["detail"] for s in signals},{"memory_sync","harness_reliability"})
        self.assertTrue(all(s["projects"]==2 and s["samples"]==3 for s in signals))
        self.assertNotIn(str(self.repo),json.dumps(signals))
        self.assertNotIn(str(other),json.dumps(signals))
        life.policy_path(self.root,other).unlink()
        self.assertEqual(life.cross_project_signals(self.root)["signals"],[])

    def test_deployment_observation_matches_groups_and_reopens_learning(self):
        from hook_runtime import read_text
        self.start()
        revision=life.sha(read_text(self.root/"engineering/manifest.json").encode())
        cid,path,pub=self.publication_fixture()
        cut=10000000.0
        pub.update(status="published_and_installed",installed=True,
                   previous_manifest_sha256="d"*64,installed_manifest_sha256=revision,
                   install_started_at=cut,installed_at=cut+2)
        life.save(path,pub)
        initial=life.campaign_receipts(self.root,self.repo)[0]
        life.acknowledge_campaigns(self.root,self.repo,[initial])
        folder=life.evaluation_folder(self.root,self.repo)
        for i in range(5):
            for side in ("before","after"):
                sample={"schema":1,"revision":"d"*64 if side=="before" else revision,
                        "policy":None,"harness":"claude","status":"verified" if side=="before" else "unverified",
                        "first_close":"verified" if side=="before" else "unverified",
                        "configuration_changed":False,"changed":True,
                        "started_at":cut-100+i if side=="before" else cut+100+i,
                        "elapsed_seconds":1,"model_start":"fixture-model","model_end":"fixture-model"}
                tid=life.sha((side+str(i)).encode())
                life.save(folder/(tid+".json"),sample)
        # Unknown model must not increase a matched group's denominator.
        bad=dict(sample,model_end=None)
        life.save(folder/("e"*64+".json"),bad)
        early=life.deployment_observations(self.root,self.repo,now=cut+1000)["reports"][0]
        self.assertEqual(early["status"],"descriptive_comparison")
        self.assertFalse(early["window_complete"])
        self.assertEqual(len(early["groups"]),1)
        group=early["groups"][0]
        self.assertEqual(group["before"]["turns"],5)
        self.assertEqual(group["after"]["turns"],5)
        self.assertEqual(group["deltas"]["verified_rate"],-1)
        self.assertIsNone(group["after"]["process_deficiency_rates"]["tool_use"])
        self.assertEqual(life.campaign_receipts(self.root,self.repo),[])
        final=life.deployment_observations(self.root,self.repo,now=cut+life.DEPLOYMENT_WINDOW+10,
                                           finalize=True)["reports"][0]
        self.assertTrue(final["window_complete"])
        receipt=life.campaign_receipts(self.root,self.repo)[0]
        self.assertEqual(receipt["deployment_observation"],"descriptive_comparison")
        self.assertEqual(receipt["deployment_comparable_groups"],1)
        self.assertEqual(len(life.deployment_signals(self.root,self.repo,revision)),1)
        life.acknowledge_campaigns(self.root,self.repo,[receipt])
        self.assertEqual(life.campaign_receipts(self.root,self.repo),[])

    def test_evaluation_retains_turns_and_first_close(self):
        token = self.start()
        self.assertEqual(self.event("Stop")["decision"], "block")
        life.reflect(self.root, token, none="routine check", vault=self.vault,
                     cwd=self.repo, decision_review="reviewed project decisions")
        self.assertEqual(self.event("Stop"), {})
        self.start()
        report = life.evaluation_report(self.root, self.repo)
        self.assertEqual(len(report["groups"]), 1)
        group = report["groups"][0]
        self.assertEqual(group["samples"], 2)
        self.assertEqual(group["verified"], 1)
        self.assertEqual(group["pending"], 1)
        self.assertEqual(group["first_close_verified"], 0)
        self.assertEqual(group["recovered_after_unverified"], 1)
        self.assertEqual(group["verified_duration_samples"], 1)
        self.assertGreaterEqual(group["mean_verified_wall_seconds"], 0)
        self.assertEqual(group["configuration_changed"], 0)
        self.assertEqual(group["recall_verified"], 2)
        self.assertEqual(group["local_verified"], 1)
        self.assertEqual(group["first_failure_categories"], {"reflection": 1, "decision": 1})
        self.assertEqual(group["final_failure_categories"], {})
        folder = life.evaluation_folder(self.root, self.repo)
        self.assertEqual(len(list(folder.glob("*.json"))), 2)
        for p in folder.glob("*.json"):
            text = p.read_text(encoding="utf-8")
            self.assertNotIn("reviewed project decisions", text)
            self.assertNotIn("prior result", text)
            self.assertNotIn("routine check", text)
            self.assertNotIn(str(self.repo), text)

    def test_evaluation_interrupted_and_unknown_observations(self):
        self.start()
        self.event("Stop", cancelled=True)
        group = life.evaluation_report(self.root, self.repo)["groups"][0]
        self.assertEqual(group["interrupted"], 1)
        self.assertEqual(group["verified"], 0)
        self.assertEqual(group["observed_samples"], 0)
        self.assertEqual(group["observed_calls"], 0)
        self.assertIsNone(group["observed_token_totals"])
        self.assertIsNone(group["mean_verified_wall_seconds"])
        folder = life.evaluation_folder(self.root, self.repo)
        (folder / "invalid.json").write_text('{"schema":1}', encoding="utf-8")
        report = life.evaluation_report(self.root, self.repo)
        self.assertEqual(report["unreadable_samples"], 1)
        self.assertEqual(report["groups"][0]["samples"], 1)
        self.assertEqual(life.evaluation_all(self.root)["projects"][0]["groups"][0]["interrupted"], 1)

    def test_evaluation_records_document_integrity_failure(self):
        self.start()
        (self.root / "engineering" / NAMES[0]).write_text("# changed", encoding="utf-8")
        self.assertEqual(self.event("Stop")["decision"], "block")
        group = life.evaluation_report(self.root, self.repo)["groups"][0]
        self.assertEqual(group["unverified"], 1)
        self.assertEqual(group["verified"], 0)

    def test_unregistered_project_does_not_read_memory(self):
        with patch.object(life, "memory") as m:
            self.assertIsNone(self.event("UserPromptSubmit"))
            m.assert_not_called()

    def test_recall_and_reflection_required(self):
        token = self.start()
        self.assertEqual(self.event("Stop")["decision"], "block")
        life.reflect(self.root, token, none="routine check", vault=self.vault, cwd=self.repo, decision_review="reviewed project decisions")
        self.assertEqual(self.event("Stop"), {})
        self.assertEqual(life.load(self.p)["status"], "verified")

    def test_changed_note_and_version(self):
        token = self.start()
        source = "knowledge/concepts/lesson.md"
        with self.assertRaises(ValueError):
            life.reflect(self.root, token, sources=[source], vault=self.vault, cwd=self.repo, decision_review="reviewed project decisions", experience="fixture attempt evidence")
        self.note.write_text("Status: hypothesis\nOrigin: both\nEvidence: synthetic experiment\nScope: test fixture\nLimits: not verified\n")
        with patch.object(life, "memory", return_value={"source": source}):
            life.reflect(self.root, token, sources=[source], vault=self.vault, cwd=self.repo, decision_review="reviewed project decisions", experience="fixture attempt evidence")
        self.assertIn("Independent reviewer is not configured", self.event("Stop")["reason"])
        with patch.object(life.assurance, "review", return_value={"evidence": {"learning": "fixture oracle"}}):
            self.assertEqual(self.event("Stop"), {})
        self.file.write_text("v2")
        self.assertEqual(self.event("Stop")["decision"], "block")
        self.assertEqual(life.load(self.p)["status"], "unverified")


    def test_knowledge_claim_needs_matching_independent_review_receipt(self):
        source="knowledge/concepts/lesson.md"
        reviewer=self.root/"knowledge_reviewer.py"
        reviewer.write_text(
            "import sys,json,hashlib,pathlib\n"
            "raw=sys.stdin.buffer.read(); req=json.loads(raw)\n"
            "assert 'knowledge' in req['required']\n"
            "assert all(hashlib.sha256((pathlib.Path(req['vault'])/p).read_bytes()).hexdigest()==h for p,h in req['notes'].items())\n"
            "print(json.dumps({'request_sha256':hashlib.sha256(raw).hexdigest(),'verdict':'pass','evidence':{k:'independent fixture evidence' for k in req['required']}}))\n",
            encoding="utf-8")
        cfg=self.repo/"engineering"/"checks.json"
        cfg.parent.mkdir()
        cfg.write_text(json.dumps({"checks":[{"name":"fixture","argv":[sys.executable,"-c","pass"]}],
                                  "assurance":{"reviewer":{"path":str(reviewer),"sha256":life.sha(reviewer.read_bytes())}}}))
        self.git("add",".")
        self.git("commit","-m","knowledge fixture")
        life.enable(self.root,self.repo,approve=True)
        token=self.start()
        self.note.write_text("Status: verified\nOrigin: experience\nEvidence: fixture evidence\nScope: fixture\nLimits: fixture\n",encoding="utf-8")
        search={"records":[{"source":source,"title":"fixture","text":"STALE_INDEX_TEXT"}]}
        with patch.object(life,"memory",return_value=search):
            hit=life.recall(self.vault,"fixture",self.root)[0]
            self.assertEqual(hit["status"],"verified-claim")
            self.assertEqual(hit["verification"]["status"],"no_matching_receipt")
            self.assertNotIn("STALE_INDEX_TEXT",hit["text"])
        with patch.object(life,"memory",return_value={"source":source}):
            life.reflect(self.root,token,sources=[source],vault=self.vault,cwd=self.repo,
                         decision_review="reviewed",experience="fixture verified")
        self.assertEqual(self.event("Stop"),{})
        with patch.object(life,"memory",return_value=search):
            hit=life.recall(self.vault,"fixture",self.root)[0]
            self.assertEqual(hit["verification"]["status"],"independently_reviewed")
            self.assertEqual(hit["verification"]["note_sha256"],life.sha(self.note.read_bytes()))
            self.note.write_text(self.note.read_text()+"changed\n",encoding="utf-8")
            self.assertEqual(life.recall(self.vault,"fixture",self.root)[0]["verification"]["status"],"no_matching_receipt")

    def test_process_review_history_retains_rejected_and_successful_reasons(self):
        token=self.start()
        life.reflect(self.root,token,none="fixture",vault=self.vault,cwd=self.repo,
                     decision_review="reviewed",experience="fixture")
        first={name:{"status":"insufficient","evidence":"unknown"} for name in life.assurance.PROCESS_DIMENSIONS}
        first["tool_use"]={"status":"deficient","evidence":"first diagnostic reason"}
        with patch.object(life.assurance,"review",side_effect=life.assurance.ReviewRejected(
                          "Independent reviewer did not pass",first,"fail","1"*64,"2"*64)):
            self.assertEqual(self.event("Stop")["decision"],"block")
        second={**first,"tool_use":{"status":"adequate","evidence":"later correction"}}
        with patch.object(life.assurance,"review",return_value={"evidence":{"learning":"fixture"},
                         "process_quality":second,"request_sha256":"3"*64,"response_sha256":"4"*64}):
            self.assertEqual(self.event("Stop"),{})
        turn=life.load(self.p)["nonce"]
        record=life.diagnostic_report(self.root,self.repo,turn)["records"][0]
        self.assertEqual([p["verdict"] for p in record["process_reviews"]],["fail","pass"])
        self.assertEqual(record["process_reviews"][0]["quality"]["tool_use"]["evidence"],"first diagnostic reason")
        self.assertEqual(record["process_reviews"][1]["quality"]["tool_use"]["evidence"],"later correction")
        self.assertEqual(record["process_reviews"][0]["request_sha256"],"1"*64)
        path=self.root/"engineering-state"/"diagnostics"/turn/"record.json"
        record["process_reviews"][0]["quality"]["tool_use"]["evidence"]="changed"
        life.save(path,record)
        self.assertEqual(life.diagnostic_report(self.root,self.repo,turn)["unavailable"],1)

    def test_cross_project_evidence_is_signal_scoped_and_detail_authorized(self):
        import autonomy
        from hook_runtime import read_text
        revision=life.sha(read_text(self.root/"engineering/manifest.json").encode())
        self.start()
        other=self.repo.parent/"other"
        other.mkdir()
        subprocess.run(["git","-C",str(other),"init"],check=True,capture_output=True)
        life.enable(self.root,other)
        ids=[]
        for index,project in enumerate((self.repo,other),1):
            tid=str(index)*64
            pid=life.sha(__import__("os").fsencode(str(project.resolve())))
            ids.append(pid)
            sample={"schema":1,"revision":revision,"policy":None,"harness":"claude",
                    "status":"unverified","configuration_changed":False,"process_deficiencies":["tool_use"]}
            folder=life.evaluation_folder(self.root,project.resolve())
            life.save(folder/(tid+".json"),sample)
            quality={name:{"status":"insufficient","evidence":"unknown"} for name in life.assurance.PROCESS_DIMENSIONS}
            quality["tool_use"]={"status":"deficient","evidence":"private-reason-"+str(index)}
            value={"nonce":tid,"observations":{},"process_review_history":[{"verdict":"fail","quality":quality}]}
            sample["diagnostic_sha256"]=life.diagnostic_record(self.root,project.resolve(),value,sample)
            life.save(folder/(tid+".json"),sample)
        signal=life.cross_project_signals(self.root)["signals"][0]["signal_id"]
        with patch.object(autonomy,"current",return_value={"policy":{"cross_project":False}}):
            with self.assertRaises(ValueError):
                life.cross_project_evidence(self.root,self.repo,signal)
        with patch.object(autonomy,"current",return_value={"policy":{"cross_project":True}}):
            data=life.cross_project_evidence(self.root,self.repo,signal)
            self.assertEqual(len(data["records"]),2)
            self.assertNotIn("private-reason",json.dumps(data))
            with self.assertRaises(ValueError):
                life.cross_project_evidence(self.root,self.repo,"f"*64)
        with patch.object(autonomy,"current",return_value={"policy":{
                    "cross_project":True,"cross_project_detail_projects":[ids[0]]}}):
            data=life.cross_project_evidence(self.root,self.repo,signal)
            self.assertIn("private-reason-1",json.dumps(data))
            self.assertNotIn("private-reason-2",json.dumps(data))
            life.policy_path(self.root,other.resolve()).unlink()
            with self.assertRaises(ValueError):
                life.cross_project_evidence(self.root,self.repo,signal)

    def test_registered_stop_scope_cannot_fall_back_to_static_gate(self):
        from hook_runtime import dispatch
        self.start()
        payload=dict(self.payload)
        payload.pop("session_id")
        result=dispatch("claude","Stop",payload,self.root,global_lifecycle=True)
        self.assertEqual(result.get("decision"),"block")
        with patch.object(life,"project",side_effect=OSError("fixture scope failure")):
            result=dispatch("claude","Stop",self.payload,self.root,global_lifecycle=True)
        self.assertEqual(result.get("decision"),"block")

    def test_stale_token(self):
        old = self.start()
        self.start()
        with self.assertRaises(ValueError):
            life.reflect(self.root, old, none="old", vault=self.vault, cwd=self.repo, decision_review="reviewed project decisions")

    def test_approved_checks_and_deleted_config(self):
        cfg = self.repo / "engineering" / "checks.json"
        cfg.parent.mkdir()
        cfg.write_text(json.dumps({"checks": [{"name": "test", "argv": [sys.executable, "-c", "raise SystemExit(7)"]}]}), encoding="utf-8")
        life.enable(self.root, self.repo, approve=True)
        token = self.start()
        self.file.write_text("v2")
        life.reflect(self.root, token, none="no reusable learning", vault=self.vault, cwd=self.repo, decision_review="reviewed project decisions", experience="fixture check failed")
        self.assertIn("exit 7", self.event("Stop")["reason"])
        cfg.unlink()
        with self.assertRaises(ValueError):
            configured_checks(self.repo, life.policy(self.root, self.repo)["checks_sha256"])

    def test_changed_project_requires_approved_checks(self):
        token = self.start()
        self.file.write_text("changed without checks")
        life.reflect(self.root, token, none="no new lesson", vault=self.vault,
                     cwd=self.repo, decision_review="reviewed", experience="changed fixture")
        result = self.event("Stop")
        self.assertEqual(result.get("decision"), "block", result)
        self.assertIn("Project changed but no approved technical checks", result.get("reason", ""))
        state = life.load(self.p)
        self.assertEqual(state["status"], "unverified")
        self.assertIsNone(state["verified_version"])

    def test_stale_reflection_rejected_even_with_valid_checks_and_review(self):
        record = self.repo / "decisions.md"
        record.write_text("unchanged decision")
        cfg = self.repo / "engineering" / "checks.json"
        cfg.parent.mkdir()
        cfg.write_text(json.dumps({"checks": [{"name": "fixture", "argv": [sys.executable, "-c", "pass"]}],
                                   "assurance": {"decision_records": ["decisions.md"]}}))
        life.enable(self.root, self.repo, approve=True)
        token = self.start()
        self.file.write_text("v2")
        life.reflect(self.root, token, none="no new lesson", vault=self.vault, cwd=self.repo,
                     decision_review="unchanged", experience="fixture change")
        with patch.object(life.assurance, "review", return_value={"evidence": {"independent": "fixture", "learning": "fixture"}}) as review:
            self.assertEqual(self.event("Stop"), {})
            self.file.write_text("v3")
            review.reset_mock()
            result = self.event("Stop")
            self.assertEqual(result.get("decision"), "block", result)
            self.assertIn("older version", result.get("reason", ""))
            review.assert_not_called()
        self.assertIsNone(life.load(self.p)["verified_version"])

    def test_removed_engine_cannot_verify(self):
        token = self.start()
        life.reflect(self.root, token, none="routine", vault=self.vault, cwd=self.repo, decision_review="reviewed project decisions")
        (self.vault / "beyin.py").unlink()
        self.assertEqual(self.event("Stop")["decision"], "block")

    def test_recall_failure_never_certified(self):
        life.enable(self.root, self.repo)
        with patch.object(life, "memory", side_effect=ValueError("engine failure")):
            self.assertIn("engine failure", json.dumps(self.event("UserPromptSubmit")))
        value = life.load(self.p)
        token = self.p.stem.removeprefix("turn-") + "." + value["nonce"]
        with self.assertRaises(ValueError):
            life.reflect(self.root, token, none="routine", vault=self.vault, cwd=self.repo, decision_review="reviewed project decisions")
        self.assertEqual(self.event("Stop")["decision"], "block")

    def test_verified_learning_requires_independent_evidence(self):
        token = self.start()
        source = "knowledge/concepts/lesson.md"
        self.note.write_text("Status: verified\nOrigin: user\nEvidence: claim\nScope: fixture\nLimits: unknown\n")
        with patch.object(life, "memory", return_value={"source": source}):
            life.reflect(self.root, token, sources=[source], vault=self.vault, cwd=self.repo,
                         decision_review="no change", experience="user fixture claim")
        self.assertIn("Independent reviewer is not configured", self.event("Stop")["reason"])

    def test_decision_and_independent_review_bound_to_version(self):
        record = self.repo / "decisions.md"
        record.write_text("Decision: initial")
        cfg = self.repo / "engineering" / "checks.json"
        cfg.parent.mkdir()
        reviewer = self.root / "reviewer.py"
        reviewer.write_text(
            "import sys,json,hashlib,pathlib\n"
            "raw=sys.stdin.buffer.read(); req=json.loads(raw)\n"
            "project=pathlib.Path(req['project'])\n"
            "assert (project/'app.txt').read_text() == 'v2'\n"
            "assert (project/'decisions.md').read_text() == 'Decision: updated'\n"
            "assert set(req['required']) == {'independent','handoff','learning'}\n"
            "assert hashlib.sha256((project/'decisions.md').read_bytes()).hexdigest() == req['decisions']['decisions.md']\n"
            "print(json.dumps({'request_sha256':hashlib.sha256(raw).hexdigest(),'verdict':'pass',"
            "'evidence':{'independent':'external fixture oracle','handoff':'external fixture decision check','learning':'external fixture learning check'}}))\n",
            encoding="utf-8")
        cfg.write_text(json.dumps({"checks": [{"name": "fixture", "argv": [sys.executable, "-c", "pass"]}],
                                   "assurance": {"decision_records": ["decisions.md"], "reviewer": {
                                       "path": str(reviewer), "sha256": life.sha(reviewer.read_bytes())}}}))
        life.enable(self.root, self.repo, approve=True)
        token = self.start()
        self.file.write_text("v2")
        record.write_text("Decision: updated")
        life.reflect(self.root, token, none="no new learning", vault=self.vault, cwd=self.repo,
                     decision_review="updated decision record", experience="fixture outcome v2")
        self.assertEqual(self.event("Stop"), {})
        self.assertIn("handoff", life.load(self.p)["independent_evidence"]["evidence"])
        reviewer.write_text("print('tampered')")
        self.assertEqual(self.event("Stop")["decision"], "block")
        self.assertIsNone(life.load(self.p)["verified_version"])

    @unittest.skipUnless(os.name == "posix", "requires POSIX executable permissions")
    def test_fingerprint_tracks_worktree_executable_mode_when_git_does(self):
        self.git("config", "core.filemode", "true")
        self.file.chmod(0o755)
        self.git("add", "app.txt")
        self.git("commit", "-m", "executable fixture")
        reviewed = life.fingerprint(self.repo)
        self.file.chmod(0o644)
        changed = life.fingerprint(self.repo)
        self.assertNotEqual(reviewed, changed)
        self.file.chmod(0o755)
        self.assertEqual(reviewed, life.fingerprint(self.repo))
        self.git("config", "core.filemode", "false")
        unchanged = life.fingerprint(self.repo)
        self.file.chmod(0o644)
        self.assertEqual(unchanged, life.fingerprint(self.repo))

    def test_managed_receipt_lookup_is_local_and_checks_exact_nonce(self):
        import goal
        state = {"goal_id": "a" * 64, "attempt": "b" * 64, "spec_sha256": "c" * 64}
        row = {"project": str(self.repo), "goal_binding": state, "nonce": "d" * 64,
               "status": "verified"}
        life.save(self.p, row)
        with self.assertRaisesRegex(ValueError, "Missing"):
            goal.matching_receipt(self.root, self.repo, state)
        other = life.session_path(self.root, self.repo.parent / "other", "test")
        other.write_text("{", encoding="utf-8")
        goal.register_receipt(self.root, self.repo, state, self.p, row["nonce"])
        self.assertEqual(goal.matching_receipt(self.root, self.repo, state), row)
        life.save(self.p, dict(row, nonce="e" * 64))
        with self.assertRaisesRegex(ValueError, "no longer matches"):
            goal.matching_receipt(self.root, self.repo, state)
        # Duplicate start in the very same host session still counts as ambiguity.
        goal.register_receipt(self.root, self.repo, state, self.p, "e" * 64)
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            goal.matching_receipt(self.root, self.repo, state)

    def test_cancelled_managed_turn_cannot_be_retried_from_a_prior_rejection(self):
        import goal
        life.enable(self.root, self.repo)
        for harness, cancellation in (("codex", {"interrupted": True}), ("claude", {"cancelled": True}),
                                      ("antigravity", {"terminationReason": "CANCELLED"})):
            with self.subTest(harness=harness):
                sid = "cancel-test"
                state = {"goal_id": "a" * 64, "attempt": life.sha(harness.encode()), "spec_sha256": "c" * 64}
                path = life.session_path(self.root, self.repo, life.sha((harness + "\0" + sid).encode()))
                payload = ({"workspacePaths": [str(self.repo)], "conversationId": sid, "fullyIdle": True}
                           if harness == "antigravity" else
                           {"cwd": str(self.repo), "session_id": sid, "turn_id": "current"})
                if harness == "antigravity":
                    payload.update(lastUserInput="goal task", invocationNum=0)
                    start_event = "PreInvocation"
                else:
                    payload["prompt"] = "goal task"
                    start_event = "UserPromptSubmit"
                with patch.dict(os.environ, {goal.ENV: state["attempt"]}), \
                     patch.object(goal, "bound_turn", return_value=(state, "goal task")), \
                     patch.object(life, "memory", return_value={"records": []}):
                    life.dispatch(self.root, harness, start_event, payload, self.vault)
                # A real rejected closure precedes the host's cancellation during repair.
                life.dispatch(self.root, harness, "Stop", payload, self.vault)
                row = life.load(path)
                self.assertEqual(row["status"], "unverified")
                if harness == "codex":
                    life.dispatch(self.root, harness, "Stop", dict(payload, turn_id="earlier", **cancellation),
                                  self.vault)
                    self.assertEqual(goal.matching_receipt(self.root, self.repo, state), row)
                life.dispatch(self.root, harness, "Stop", dict(payload, **cancellation), self.vault)
                self.assertEqual(life.load(path)["status"], "interrupted")
                life.dispatch(self.root, harness, "Stop", payload, self.vault)
                self.assertEqual(life.load(path)["status"], "interrupted")
                # Even a late write from a Stop already in flight cannot revive the attempt.
                life.save(path, row)
                with self.assertRaisesRegex(ValueError, "interrupted"):
                    goal.matching_receipt(self.root, self.repo, state)

    def test_managed_goal_independently_checks_whole_goal_without_replacing_turn_gate(self):
        import goal
        import os
        record = self.repo / "decisions.md"
        record.write_text("Fixture requirements", encoding="utf-8")
        cfg = self.repo / "engineering" / "checks.json"
        cfg.parent.mkdir()
        reviewer = self.root / "reviewer.py"
        # Independent fixture oracle reads actual project content rather than
        # trusting the producer's reflection or requested completion status.
        reviewer.write_text(
            "import sys,json,hashlib,pathlib\n"
            "raw=sys.stdin.buffer.read(); req=json.loads(raw)\n"
            "assert {'independent','learning'} <= set(req['required'])\n"
            "assert req['goal_review']['acceptance_criteria']=={'whole':'app.txt contains v2'}\n"
            "assert req['acceptance_criteria']=={'scope':'Fixture scope preserved'}\n"
            "passed=(pathlib.Path(req['project'])/'app.txt').read_text()=='v2'\n"
            "print(json.dumps({'request_sha256':hashlib.sha256(raw).hexdigest(),'verdict':'pass',"
            "'evidence':{name:'fixture oracle' for name in req['required']},"
            "'acceptance_results':{'scope':{'status':'pass','evidence':'fixture scope'}},"
            "'goal_results':{'whole':{'status':'pass' if passed else 'fail','evidence':'actual app.txt'}}}))\n",
            encoding="utf-8")
        cfg.write_text(json.dumps({"checks":[{"name":"smoke","argv":[sys.executable,"-c","pass"]}],
            "assurance":{"decision_records":["decisions.md"],"reviewer":{
                "path":str(reviewer),"sha256":life.sha(reviewer.read_bytes())},
                "acceptance_criteria":{"scope":"Fixture scope preserved"}}}), encoding="utf-8")
        self.git("add",".")
        self.git("commit","-m","goal fixture")
        life.enable(self.root,self.repo,approve=True)
        state = goal.create(self.root,self.repo,{"objective":"Implement v2","constraints":["Keep the export contract"],
                            "acceptance_criteria":{"whole":"app.txt contains v2"}},5,"claude",sys.executable)
        for i, harness in enumerate(("claude", "codex", "antigravity")):
            expected = "completed" if i == 2 else "verified_increment"
            state["attempt"] = str(i+1) * 64
            state["status"], state["harness"] = "running", harness
            goal.store(self.root,self.repo,state)
            prompt, sid = goal.prompt_for(state), "goal-" + str(i)
            if harness == "antigravity":
                payload = {"workspacePaths":[str(self.repo)], "conversationId":sid,
                           "lastUserInput":prompt, "invocationNum":0,
                           "executionNum":0, "fullyIdle":True, "terminationReason":"NO_TOOL_CALL"}
                start_event, stop_result = "PreInvocation", {"decision":"stop"}
            else:
                payload = {"cwd":str(self.repo), "session_id":sid, "prompt":prompt,
                           "turn_id":"fixture-" + str(i)}
                start_event, stop_result = "UserPromptSubmit", {}
            p = life.session_path(self.root,self.repo,life.sha((harness+"\0"+sid).encode()))
            with patch.dict(os.environ,{goal.ENV:state["attempt"]}), \
                 patch.object(life,"memory",return_value={"records":[]}) as memory:
                life.dispatch(self.root,harness,start_event,payload,self.vault)
                query = memory.call_args.args[-1]
                self.assertIn("Implement v2", query)
                self.assertNotIn(goal.GOAL_INSTRUCTIONS, query)
                current = life.load(p)
                token = p.stem.removeprefix("turn-") + "." + current["nonce"]
                if harness in ("claude", "codex"):
                    from hook_runtime import dispatch
                    compact_event = dict(payload, source="compact")
                    visible = dispatch(harness, "SessionStart", compact_event, self.root, global_lifecycle=True)
                    resumed = visible["hookSpecificOutput"]["additionalContext"]
                    for required in ("Implement v2", "Keep the export contract", "app.txt contains v2",
                                     "Fixture scope preserved"):
                        self.assertLess(resumed.index(required), resumed.index("Memory sync head:"))
                    self.assertEqual(resumed.count("Gereksiz tekrar kayıt üretme"), 1)
                    bounded = life.resume_context(self.root, harness, compact_event, max_chars=600)
                    self.assertIn("turn-context " + token, bounded)
                    self.assertNotIn("Implement v2", bounded)
                    self.assertTrue(bounded.endswith(token + " --goal"))
                    command = [sys.executable, "-B", str(self.root / "engineering" / "lifecycle.py"), "turn-context", token, "--goal"]
                    full = subprocess.run(command, cwd=self.repo, capture_output=True, check=True, encoding="utf-8",
                                          env={**os.environ, "PYTHONIOENCODING": "cp1252"})
                    self.assertIn("Keep the export contract", full.stdout)
                    # A valid old turn token must not expose a superseded/revoked goal, even with a stale file.
                    goal.store(self.root, self.repo, dict(state, status="paused"))
                    blocked = dispatch(harness, "SessionStart", compact_event, self.root, global_lifecycle=True)
                    self.assertIs(blocked.get("continue"), False)
                    self.assertNotIn("Implement v2", json.dumps(blocked))
                    stale = subprocess.run(command, cwd=self.repo, capture_output=True)
                    self.assertNotEqual(stale.returncode, 0)
                    self.assertNotIn(b"Implement v2", stale.stdout)
                    goal.store(self.root, self.repo, state)
                    saved_turn = p.read_bytes()
                    try:
                        for damaged in (None, b"bad JSON", b"{}", json.dumps(dict(current, goal_binding=None)).encode(),
                                        json.dumps(dict(current, nonce=None)).encode(),
                                        json.dumps(dict(current, nonce="0" * 64)).encode()):
                            if damaged is None:
                                p.unlink()
                            else:
                                p.write_bytes(damaged)
                            blocked = dispatch(harness, "SessionStart", compact_event, self.root, global_lifecycle=True)
                            self.assertIs(blocked.get("continue"), False)
                            self.assertNotIn("Implement v2", json.dumps(blocked))
                        p.write_bytes(json.dumps(dict(current, goal_binding=None)).encode())
                        self.assertNotEqual(subprocess.run(command, cwd=self.repo, capture_output=True).returncode, 0)
                        # An unrelated host session can inherit the environment without the real claim.
                        self.assertEqual(life.resume_context(self.root, harness,
                                         dict(compact_event, session_id="different")), "")
                    finally:
                        p.write_bytes(saved_turn)
                    registry = life.policy_path(self.root, self.repo)
                    previous = registry.read_bytes()
                    for corrupt in (None, b"{}"):
                        if corrupt is None:
                            registry.unlink()
                        else:
                            registry.write_bytes(corrupt)
                        try:
                            blocked = dispatch(harness, "SessionStart", compact_event, self.root, global_lifecycle=True)
                            self.assertIs(blocked.get("continue"), False)
                        finally:
                            registry.write_bytes(previous)
                if i == 2:
                    self.file.write_text("v2",encoding="utf-8")
                life.reflect(self.root,token,none="fixture",vault=self.vault,cwd=self.repo,
                             decision_review="reviewed",experience="fixture attempt")
                self.assertEqual(life.dispatch(self.root,harness,"Stop",payload,self.vault),stop_result)
            receipt = goal.matching_receipt(self.root,self.repo,state)
            self.assertEqual(receipt["status"],"verified")
            row = goal.evaluate_receipt(state,receipt,life.fingerprint(self.repo))
            self.assertEqual(row["status"],expected)
            goal.record(state,row)
            self.assertEqual(receipt["independent_evidence"]["acceptance_results"]["scope"]["status"],"pass")
        # Revoking the approved policy cannot leave a previously passed goal
        # usable as a receipt for a new attempt.
        cfg.write_text("{}",encoding="utf-8")
        with self.assertRaises(ValueError):
            goal.review_request(self.root,self.repo,receipt["goal_binding"])

    def test_acceptance_contract_visible_and_enforced_through_lifecycle(self):
        record = self.repo / "decisions.md"
        record.write_text("Explicit requirements", encoding="utf-8")
        cfg = self.repo / "engineering" / "checks.json"
        cfg.parent.mkdir()
        reviewer = self.root / "reviewer.py"
        reviewer.write_text(
            "import sys,json,hashlib,pathlib\n"
            "raw=sys.stdin.buffer.read(); req=json.loads(raw)\n"
            "assert req['acceptance_criteria']=={'deliverable':'app.txt must contain v2'}\n"
            "project=pathlib.Path(req['project']); mech=req['mechanical_evidence']\n"
            "assert mech['source']=='local_stop_hook' and mech['scope']=='current_turn'\n"
            "assert mech['project_enabled'] and mech['assurance_settings_validated']\n"
            "assert mech['approved_config_sha256']==mech['observed_config_sha256']==hashlib.sha256((project/'engineering/checks.json').read_text(encoding='utf-8').encode()).hexdigest()\n"
            "assert mech['version']==req['version']==mech['reflection_version']\n"
            "assert mech['turn_id']==req['nonce'] and mech['decision_snapshot_matches']\n"
            "assert mech['configured_check_count']==len(mech['executed_checks'])==1\n"
            "assert mech['executed_checks'][0]['returncode']==0 and mech['executed_checks'][0]['version']==req['version']\n"
            "passed=(project/'app.txt').read_text()=='v2'\n"
            "print(json.dumps({'request_sha256':hashlib.sha256(raw).hexdigest(),'verdict':'pass',"
            "'evidence':{name:'fixture inspection' for name in req['required']},"
            "'acceptance_results':{'deliverable':{'status':'pass' if passed else 'fail',"
            "'evidence':'actual app.txt content checked'}}}))\n",
            encoding="utf-8")
        cfg.write_text(json.dumps({"checks":[{"name":"smoke","argv":[sys.executable,"-c","pass"]}],
            "assurance":{"decision_records":["decisions.md"],
                         "reviewer":{"path":str(reviewer),"sha256":life.sha(reviewer.read_bytes())},
                         "acceptance_criteria":{"deliverable":"app.txt must contain v2"}}}),encoding="utf-8")
        self.git("add",".")
        self.git("commit","-m","acceptance fixture")
        life.enable(self.root,self.repo,approve=True)
        with patch.object(life,"memory",return_value={"records":[]}):
            out = self.event("UserPromptSubmit")
        self.assertIn("app.txt must contain v2",json.dumps(out))
        state = life.load(self.p)
        token = self.p.stem.removeprefix("turn-") + "." + state["nonce"]
        restored = life.resume_context(self.root,"claude",self.payload)
        self.assertIn("app.txt must contain v2",restored)
        self.assertIn(token,restored)
        self.file.write_text("incorrect",encoding="utf-8")
        life.reflect(self.root,token,none="fixture",vault=self.vault,cwd=self.repo,
                     decision_review="criteria checked",
                     experience="First attempt wrote incorrect content to app.txt; smoke check passes but deliverable criterion must fail.")
        stop = self.event("Stop")
        self.assertEqual(stop["decision"],"block")
        self.assertIn("Acceptance criteria not verified: deliverable",stop["reason"])
        self.assertIsNone(life.load(self.p)["verified_version"])
        self.file.write_text("v2",encoding="utf-8")
        life.reflect(self.root,token,none="fixture corrected",vault=self.vault,cwd=self.repo,
                     decision_review="criteria checked again",
                     experience="Previous attempt failed deliverable criterion; corrected app.txt to v2 and reran review.")
        self.assertEqual(self.event("Stop"),{})
        verified = life.load(self.p)
        self.assertIsNotNone(verified["verified_version"])
        self.assertEqual(verified["independent_evidence"]["acceptance_results"]["deliverable"]["status"],"pass")
        evidence = verified["mechanical_evidence"]
        self.assertEqual(evidence["executed_checks"][0]["attempt"],2)
        self.assertEqual(len(verified["check_diagnostics"]),2)
        record = life.diagnostic_report(self.root,self.repo,verified["nonce"])["records"][0]
        self.assertEqual(record["mechanical_evidence"],evidence)
        # No stale or revoked project approval can inherit the last review.
        def revoke_during_review(*args):
            life.policy_path(self.root,self.repo).unlink()
            return {"evidence":{"independent":"fixture","learning":"fixture"}}
        with patch.object(life.assurance,"review",side_effect=revoke_during_review):
            stop = self.event("Stop")
        self.assertEqual(stop["decision"],"block")
        self.assertIn("Project approval changed during independent review",stop["reason"])
        self.assertIsNone(life.load(self.p)["verified_version"])

    def test_exact_check_request_stays_within_scope(self):
        cfg = self.repo / "engineering" / "checks.json"
        cfg.parent.mkdir()
        reviewer = self.root / "reviewer.py"
        reviewer.write_text(
            "import json,sys,hashlib\n"
            "raw=sys.stdin.buffer.read(); r=json.loads(raw); m=r['mechanical_evidence']; s=r['task_scope']\n"
            "assert s['kind']=='approved_check_only' and s['check_id']==m['executed_checks'][0]['check_id']\n"
            "assert s['approved_config_sha256']==m['approved_config_sha256']\n"
            "assert m['before_version']==m['version'] and r['required']==['learning']\n"
            "assert len(r['engineering_standards'])==3\n"
            "assert all(hashlib.sha256(d['text'].encode()).hexdigest()==d['sha256'] for d in r['engineering_standards'].values())\n"
            "print(json.dumps({'request_sha256':hashlib.sha256(raw).hexdigest(),'verdict':'pass',"
            "'evidence':{'learning':'checked current command and no changes'},"
            "'findings':'Existing unrelated defect; report only'}))\n", encoding="utf-8")
        check = {"name":"unit tests","argv":["python","-m","unittest","discover","-v"]}
        cfg.write_text(json.dumps({"checks":[check],"assurance":{"reviewer":{
            "path":str(reviewer),"sha256":life.sha(reviewer.read_bytes())}}}), encoding="utf-8")
        (self.repo/".gitignore").write_text("__pycache__/\n",encoding="utf-8")
        (self.repo/"test_scope.py").write_text(
            "import unittest\nclass Smoke(unittest.TestCase):\n def test_run(self): self.assertEqual(1,1)\n",
            encoding="utf-8")
        life.enable(self.root,self.repo,approve=True)
        self.payload["prompt"]="python -m unittest discover -v"
        token=self.start()
        state=life.load(self.p)
        self.assertEqual(state["task_scope"]["kind"],"approved_check_only")
        self.assertIsNone(life.approved_check_only(self.payload["prompt"]+"; git add .",[check],state["task_scope"]["approved_config_sha256"]))
        self.assertIn("Bu tur yalnızca",life.resume_context(self.root,"claude",self.payload))
        life.reflect(self.root,token,none="no new learning",vault=self.vault,cwd=self.repo,
                     decision_review="unchanged",experience="Ran requested unit test.")
        self.assertEqual(self.event("Stop"),{})
        verified=life.load(self.p)
        self.assertEqual(verified["status"],"verified")
        self.assertEqual(verified["independent_evidence"]["findings"],"Existing unrelated defect; report only")
        # A new edit is outside the exact command's authority, even if tests pass.
        self.file.write_text("unrequested change",encoding="utf-8")
        life.reflect(self.root,token,none="no lesson",vault=self.vault,cwd=self.repo,
                     decision_review="changed",experience="Unrequested edit.")
        with patch.object(life.assurance,"review") as review:
            result=self.event("Stop")
            review.assert_not_called()
        self.assertEqual(result["decision"],"block")
        self.assertIn("Check-only task changed the project",result["reason"])
        self.assertIn("Bu tur yalnız onaylı kontrolün",result["reason"])
        self.assertIsNone(life.load(self.p)["verified_version"])
        self.assertEqual(self.file.read_text(encoding="utf-8"),"unrequested change")

    def test_pending_sync_does_not_claim_distributed_success(self):
        token = self.start()
        life.reflect(self.root, token, none="routine", vault=self.vault, cwd=self.repo,
                     decision_review="no change")
        with patch.object(life.assurance, "synchronize", return_value={"status": "pending", "reason": "offline"}):
            result = self.event("Stop")
            self.assertEqual(result.get("decision"), "block", result)
            self.assertIn("synchronization pending", result.get("reason", ""))
        value = life.load(self.p)
        self.assertIsNotNone(value["local_verified_version"])
        self.assertIsNone(value["verified_version"])

    def test_host_observations_and_compaction_keep_current_turn(self):
        from hook_runtime import dispatch
        token = self.start()
        before = life.load(self.p)
        self.assertEqual(before["checkpoint"]["status"], "available", before["checkpoint"])
        payload = dict(self.payload, tool_name="Bash", tool_use_id="example",
                       tool_input={"command": "SECRET_MARKER"})
        self.assertEqual(self.event("PreToolUse", **payload), {})
        self.assertEqual(self.event("PostToolUseFailure", **dict(payload, error="SECRET_ERROR")), {})
        restored = dispatch("claude", "SessionStart", dict(self.payload, source="compact"),
                            self.root, global_lifecycle=True)
        self.assertIn(token, restored["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(life.load(self.p)["nonce"], before["nonce"])
        life.reflect(self.root, token, none="no reusable lesson", vault=self.vault, cwd=self.repo,
                     decision_review="no change")
        self.assertIn("Independent reviewer is not configured", self.event("Stop")["reason"])
        state = life.load(self.p)
        self.assertEqual(state["observations"]["observed_failures"], 1)
        self.assertEqual(state["observations"]["paired"], 1)
        with patch.object(life.assurance, "review", return_value={"evidence": {"learning": "fixture"}}) as review:
            self.assertEqual(self.event("Stop"), {})
            request = review.call_args.args[2]
            self.assertEqual(request["observations"]["observed_failures"], 1)
            self.assertNotIn("SECRET", json.dumps(request))
        for path in (self.root / "engineering-state" / "observations").rglob("*.json"):
            self.assertNotIn("SECRET", path.read_text())

    def test_native_error_with_missing_hook_post_reaches_learning_review(self):
        # Run the real native reader on a disposable, session-bound fixture.
        token = self.start()
        tool = {"tool_name":"Bash","tool_use_id":"missing-native-post",
                "tool_input":{"command":"PRIVATE_NATIVE_COMMAND"}}
        self.assertEqual(self.event("PreToolUse",**tool),{})
        home = self.root.parent/"native-fixture"
        log = home/".claude"/"projects"/"fixture"/"session.jsonl"
        log.parent.mkdir(parents=True)
        messages = [
            {"type":"assistant","sessionId":"session","cwd":str(self.repo),
             "message":{"content":[{"type":"tool_use","id":"missing-native-post",
                                   "name":"Bash","input":tool["tool_input"]}]}},
            {"type":"user","sessionId":"session","cwd":str(self.repo),
             "message":{"content":[{"type":"tool_result","tool_use_id":"missing-native-post",
                                   "is_error":True,"content":"PermissionError: PRIVATE_NATIVE_ERROR"}]}}
        ]
        log.write_text("".join(json.dumps(row)+"\n" for row in messages),encoding="utf-8")
        life.reflect(self.root,token,none="fixture no reusable lesson",vault=self.vault,cwd=self.repo,
                     decision_review="no change")
        native_reader = life.observations.native_failure_evidence
        def read_fixture(root,state,harness,payload):
            return native_reader(root,state,harness,payload,home=home)
        with patch.object(life.observations,"native_failure_evidence",side_effect=read_fixture), \
             patch.object(life.assurance,"review",return_value={"evidence":{"learning":"fixture matched native error"}}) as review:
            self.assertEqual(self.event("Stop",transcript_path=str(log)),{})
            review.assert_called_once()
            req = review.call_args.args[2]
        self.assertEqual(req["required"],["learning"])
        observed = req["observations"]
        self.assertEqual(observed["coverage"],"incomplete")
        self.assertEqual(observed["observed_failures"],0)
        self.assertEqual(observed["pending"],1)
        row = observed["native_failure_evidence"]["records"][0]
        self.assertEqual(row["status"],"native_error")
        self.assertEqual(row["diagnostic"]["error_types"],["PermissionError"])
        self.assertNotIn("PRIVATE_NATIVE",json.dumps(req))
        value = life.load(self.p)
        record = life.diagnostic_report(self.root,self.repo,value["nonce"])["records"][0]
        self.assertEqual(record["native_failure_evidence"]["records"][0],row)

    def test_workspace_submission_no_external_writes_until_stop(self):
        token = self.start()
        before = self.p.read_bytes()
        proposal = {"decision_review": "reviewed", "none": "no new lesson"}
        result = life.submit(self.root, token, proposal, self.repo)
        self.assertEqual(result["status"], "submitted")
        self.assertEqual(self.p.read_bytes(), before)
        self.assertEqual(result["version"], life.fingerprint(self.repo))
        self.assertEqual(self.event("Stop"), {})
        self.assertTrue(life.load(self.p)["submission_sha256"])
        self.assertEqual(life.load(self.p)["status"], "verified")

    def commit_existing_note(self, txt="Reusable fixture\n"):
        source = "knowledge/concepts/lesson.md"
        for keys in (("init",), ("config", "user.email", "test@example.invalid"),
                     ("config", "user.name", "Test"), ("config", "core.autocrlf", "true")):
            life.git(self.vault, *keys)
        self.note.write_bytes(txt.replace("\n", "\r\n").encode())
        life.git(self.vault, "add", "--", source)
        life.git(self.vault, "commit", "-m", "existing note")
        return {"source": source, "commit": life.assurance.head(self.vault)}

    def test_submit_existing_note_delivers_only_pinned_content_without_writing(self):
        content = "Reusable fixture\n"
        ref = self.commit_existing_note(content)
        (self.vault / "another.md").write_text("UNRELATED_FIXTURE")
        life.git(self.vault, "add", "another.md")
        life.git(self.vault, "commit", "-m", "unrelated update")
        head = life.assurance.head(self.vault)
        status = life.git(self.vault, "status", "--porcelain")
        config = self.repo / "engineering/checks.json"
        config.parent.mkdir()
        reviewer = self.root / "existing_note_reviewer.py"
        reviewer.write_text(
            "import hashlib,json,sys\n"
            "raw=sys.stdin.buffer.read()\n"
            "req=json.loads(raw)\n"
            f"assert req['existing_note'] == {dict(ref, sha256=life.sha(content.encode()), content=content)!r}\n"
            "assert req['required'] == ['learning'] and req['notes'] == {}\n"
            "assert b'UNRELATED_FIXTURE' not in raw\n"
            "print(json.dumps({'request_sha256':hashlib.sha256(raw).hexdigest(),'verdict':'pass',"
            "'evidence':{'learning':'Pinned fixture matches'}}))\n", encoding="utf-8")
        config.write_text(json.dumps({"checks": [{"name": "fixture", "argv": [sys.executable, "-c", "pass"]}], "assurance": {
            "reviewer": {"path": str(reviewer), "sha256": life.sha(reviewer.read_bytes())}}}))
        life.enable(self.root, self.repo, approve=True)
        token = self.start()
        life.submit(self.root, token, {"decision_review": "unchanged", "none": "already documented",
                                      "existing_note": ref}, self.repo)
        with patch.object(life, "memory") as motor:
            self.assertEqual(self.event("Stop"), {})
            self.assertEqual(self.event("Stop"), {})
            motor.assert_not_called()
        self.assertEqual(life.assurance.synchronize.call_args.args, (self.vault, {}))
        self.assertEqual(life.assurance.head(self.vault), head)
        self.assertEqual(life.git(self.vault, "status", "--porcelain"), status)
        self.assertEqual(life.load(self.p)["reflection"]["existing_note"], ref)

    def test_existing_note_rejects_invalid_source_or_commit_and_mixed_writes(self):
        ref = self.commit_existing_note()
        token = self.start()
        for invalid in ({**ref, "source": "../outside.md"}, {**ref, "source": "knowledge/concepts/CON.md"},
                        {**ref, "commit": "HEAD"}, {**ref, "content": "forged"}, None):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                life.submit(self.root, token, {"decision_review": "unchanged", "none": "existing",
                                              "existing_note": invalid}, self.repo)
        op = {"source": "knowledge/concepts/new.md", "text": "new"}
        with self.assertRaisesRegex(ValueError, "only support"):
            life.submit(self.root, token, {"decision_review": "unchanged", "notes": [op],
                                          "existing_note": ref}, self.repo)
        for bad in ({**ref, "commit": "0" * 40}, {**ref, "source": "knowledge/concepts/missing.md"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                life.reflect(self.root, token, none="existing", existing_note=bad, vault=self.vault,
                             cwd=self.repo, decision_review="unchanged")

    def test_existing_note_checks_current_snapshot_head_index_and_regular_git_type(self):
        ref = self.commit_existing_note()
        work = self.note.read_bytes()
        before = {ref["source"]: life.sha(work)}
        self.note.write_bytes(b"staged\n")
        life.git(self.vault, "add", ref["source"])
        self.note.write_bytes(work)
        with self.assertRaisesRegex(ValueError, "staged"):
            life.existing_note_evidence(self.vault, ref, before)
        life.git(self.vault, "commit", "-m", "new note version")
        with self.assertRaisesRegex(ValueError, "stale"):
            life.existing_note_evidence(self.vault, ref, before)
        new_ref = dict(ref, commit=life.assurance.head(self.vault))
        with self.assertRaisesRegex(ValueError, "worktree"):
            life.existing_note_evidence(self.vault, new_ref, before)
        for mode, obj in (("120000", "HEAD:" + ref["source"]), ("160000", "HEAD")):
            oid = life.git(self.vault, "rev-parse", obj).decode().strip()
            life.git(self.vault, "update-index", "--cacheinfo", ",".join((mode, oid, ref["source"])))
            life.git(self.vault, "commit", "-m", "non-file note entry")
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, "regular"):
                life.existing_note_evidence(self.vault, dict(ref, commit=life.assurance.head(self.vault)), before)

    def test_existing_note_accepts_literal_legacy_name_without_running_git_filters(self):
        self.commit_existing_note()
        source = "knowledge/concepts/örnek modül[1].md"
        near = "knowledge/concepts/örnek modül1.md"
        note = self.vault / source
        note.write_bytes(b"current\r\n")
        (self.vault / near).write_bytes(b"other\n")
        life.git(self.vault, "add", "--", "knowledge")
        life.git(self.vault, "commit", "-m", "legacy names")
        ref = {"source": source, "commit": life.assurance.head(self.vault)}
        before = {source: life.sha(note.read_bytes())}
        # An active required filter that fails if invoked; stage another path
        # before installing it, to exercise Git's literal pathspec handling.
        (self.vault / near).write_bytes(b"unrelated staged change\n")
        life.git(self.vault, "add", "--", near)
        (self.vault / ".gitattributes").write_text("*.md text filter=forbidden\n", encoding="utf-8")
        life.git(self.vault, "config", "filter.forbidden.clean", "exit 1")
        life.git(self.vault, "config", "filter.forbidden.required", "true")
        evidence = life.existing_note_evidence(self.vault, ref, before)
        self.assertEqual(evidence["content"], "current\n")
        self.assertEqual(evidence["sha256"], life.sha(b"current\n"))
        # Without text conversion, a divergent line-ending version is dirty.
        (self.vault / ".gitattributes").write_text("*.md -text\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "worktree"):
            life.existing_note_evidence(self.vault, ref, before)

    def test_existing_note_cannot_be_rejected_or_change_during_review_or_sync(self):
        rejected = "Status: rejected\nEvidence: incomplete legacy note\n"
        ref = self.commit_existing_note(rejected)
        with self.assertRaisesRegex(ValueError, "Rejected engineering note"):
            life.existing_note_evidence(self.vault, ref, {ref["source"]: life.sha(self.note.read_bytes())})
        ref = self.commit_existing_note("Current fixture\n")
        token = self.start()
        life.reflect(self.root, token, none="existing", existing_note=ref, vault=self.vault,
                     cwd=self.repo, decision_review="unchanged")
        original = self.note.read_bytes()
        def alter_note(*args):
            self.note.write_bytes(b"changed during close")
            return {"status": "synced"}
        for stage in ("review", "synchronize"):
            self.note.write_bytes(original)
            with self.subTest(stage=stage), patch.object(life.assurance, "review", return_value={}), \
                    patch.object(life.assurance, stage, side_effect=alter_note):
                result = self.event("Stop")
                self.assertEqual(result["decision"], "block")
                self.assertIn("changed since turn start", result["reason"])
                self.assertIsNone(life.load(self.p)["verified_version"])
        with patch.object(life.assurance, "review") as review:
            self.assertEqual(self.event("Stop")["decision"], "block")
            review.assert_not_called()

    def test_submission_rejects_stale_version_before_memory_write(self):
        token = self.start()
        proposal = {"decision_review": "reviewed", "experience": "fixture evidence",
                    "notes": [{"source": "knowledge/concepts/stale.md",
                               "text": "Status: hypothesis\nOrigin: both\nEvidence: fixture\nScope: fixture\nLimits: unverified\n"}]}
        life.submit(self.root, token, proposal, self.repo)
        self.file.write_text("new version")
        with patch.object(life, "memory", return_value={}) as motor:
            result = self.event("Stop")
            self.assertEqual(result.get("decision"), "block", result)
            self.assertIn("Stale or invalid learning submission", result.get("reason", ""))
            motor.assert_not_called()
        self.assertFalse((self.vault / "knowledge/concepts/stale.md").exists())
        self.assertIsNone(life.load(self.p)["verified_version"])

    def test_submission_rejects_stale_note_edit_before_motor_writes(self):
        token = self.start()
        source = "knowledge/concepts/lesson.md"
        content = "Status: hypothesis\nOrigin: both\nEvidence: fixture\nScope: fixture\nLimits: unverified\n"
        self.note.write_text(content, encoding="utf-8")
        current = life.sha(self.note.read_bytes())
        proposal = {"decision_review": "reviewed", "experience": "fixture edit",
                    "notes": [{"source": source, "expected_sha256": "0" * 64,
                               "edits": [{"old": "Evidence: fixture", "new": "Evidence: revised"}]}]}
        life.submit(self.root, token, proposal, self.repo)
        before = self.note.read_bytes()
        with patch.object(life, "memory", return_value={"source": source, "sha256": current, "content": content}) as motor:
            result = self.event("Stop")
            self.assertEqual(result.get("decision"), "block", result)
            self.assertIn("Learning note version conflict", result.get("reason", ""))
            motor.assert_called_once_with(self.vault, "note-read", source, "--must-exist")
        self.assertEqual(self.note.read_bytes(), before)
        self.assertIsNone(life.load(self.p)["verified_version"])

    def test_checks_that_change_project_invalidate_evidence_before_review(self):
        (self.repo / "decisions.md").write_text("fixture decision")
        cfg = self.repo / "engineering" / "checks.json"
        cfg.parent.mkdir()
        cfg.write_text(json.dumps({"checks": [{"name": "mutating test", "argv": [
            sys.executable, "-c", "from pathlib import Path; Path('app.txt').write_text('modified during test')"]}],
            "assurance": {"decision_records": ["decisions.md"]}}))
        life.enable(self.root, self.repo, approve=True)
        token = self.start()
        self.file.write_text("intended change")
        life.reflect(self.root, token, none="no lesson", vault=self.vault, cwd=self.repo,
                     decision_review="reviewed", experience="fixture change")
        with patch.object(life.assurance, "review", return_value={"evidence": {"independent": "fixture", "learning": "fixture"}}) as review:
            result = self.event("Stop")
            self.assertEqual(result.get("decision"), "block", result)
            self.assertIn("Project changed during checks; evidence is stale", result.get("reason", ""))
            review.assert_not_called()
        self.assertEqual(self.file.read_text(), "modified during test")
        self.assertIsNone(life.load(self.p)["verified_version"])

    def test_submission_rejects_traversal_and_invalid_note(self):
        token = self.start()
        for entry in ({"source": "knowledge/concepts/../bad.md", "text": "bad"},
                      {"source": "knowledge/concepts/bad.md", "text": "no status"},
                      {"source": "knowledge/concepts/CON.md", "text": "bad"},
                      {"source": "knowledge/concepts/bad.md", "command": "arbitrary"}):
            with self.assertRaises(ValueError):
                life.submit(self.root, token, {"decision_review": "reviewed", "experience": "fixture",
                                               "notes": [entry]}, self.repo)
        self.assertFalse(life.submission_path(self.repo, token.split(".")[1]).exists())

    def test_submission_uses_motor_and_retries_without_duplicate_note(self):
        token = self.start()
        source = "knowledge/concepts/new-lesson.md"
        text = "Status: hypothesis\nOrigin: both\nEvidence: fixture\nScope: fixture\nLimits: unverified\n"
        proposal = {"decision_review": "reviewed", "experience": "observed fixture",
                    "notes": [{"source": source, "text": text}]}
        life.submit(self.root, token, proposal, self.repo)
        calls = []
        def motor(vault, action, *args):
            calls.append(action)
            if action == "note-create":
                request = json.loads(Path(args[1]).read_text())
                (vault / request["source"]).write_text(request["text"], encoding="utf-8")
            return {"source": source}
        with patch.object(life, "memory", side_effect=motor):
            self.assertIn("Independent reviewer is not configured", self.event("Stop")["reason"])
            self.assertEqual(calls.count("note-create"), 1)
            with patch.object(life.assurance, "review", return_value={"evidence": {"learning": "fixture"}}):
                self.assertEqual(self.event("Stop"), {})
            self.assertEqual(calls.count("note-create"), 1)
        self.assertIn(source, life.load(self.p)["reflection"]["notes"])

    def test_tracked_submission_directory_is_rejected(self):
        self.start()
        path = self.repo / life.SUBMISSIONS / "tracked.txt"
        path.parent.mkdir(exist_ok=True)
        path.write_text("source")
        self.git("add", "-f", str(path))
        with self.assertRaises(ValueError):
            life.enable(self.root, self.repo)

    def test_memory_identity_rejected(self):
        (self.vault / ".engineering-memory.json").unlink()
        with self.assertRaises(ValueError):
            life.memory_engine(self.vault)


if __name__ == "__main__":
    unittest.main()
