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
from . import fixture


class CampaignsTests(fixture.LifecycleFixture):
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

    def test_unchanged_installation_freezes_without_comparison(self):
        cid, path, publication = self.publication_fixture()
        publication.update(status="published_and_installed", installed=True,
                           previous_manifest_sha256="d"*64, installed_manifest_sha256="d"*64,
                           install_started_at=100, installed_at=101)
        life.save(path, publication)
        now = 101+life.DEPLOYMENT_WINDOW
        report = life.deployment_observations(self.root, self.repo, now=now, finalize=True)["reports"][0]
        self.assertTrue(report["window_complete"])
        self.assertEqual((report["status"], report["groups"]), ("insufficient", []))
        frozen = life.campaign_area(self.root, self.repo)/("deployment-"+cid+".json")
        self.assertTrue(frozen.is_file())
        self.assertEqual(life.deployment_observations(self.root, self.repo, now=now+1, finalize=True)["reports"][0], report)
        self.assertEqual(life.deployment_signals(self.root, self.repo, "d"*64), [])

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


if __name__ == "__main__":
    unittest.main()
