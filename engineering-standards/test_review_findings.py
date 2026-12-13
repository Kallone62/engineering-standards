import unittest
from pathlib import Path
from unittest.mock import patch

import assurance
import goal
from review_findings import normalize, open_findings, turn_history


def finding(description, kind="finding"):
    return {"criterion": "feature", "lens": "spec", "description": description,
            "evidence": "fixture:7", "kind": kind}


def rejected(version, new=(), prior=(), verdict="fail", **extra):
    state = {"spec": {"acceptance_criteria": {"feature": "Feature works"}}}
    return goal.evaluate_receipt(state, {"status": "unverified", "rejected_review": {
        "version": version, "verdict": verdict, "request_sha256": "a" * 64, "response_sha256": "b" * 64,
        "finding_review": {"new": list(new), "prior": list(prior)}, **extra}}, version)


class FindingTests(unittest.TestCase):
    def test_missing_learning_reference_recurrence_uses_current_request(self):
        request = {"notes": {}, "reflection": {"none": True}, "required": ["learning"],
                   "goal_review": {"finding_protocol": 1}}
        state = {"history": []}
        for description, expected in (("no note in request", "running"), ("missing publication proof", "stalled")):
            item = {**finding(description), "criterion": "learning.missing_note_reference"}
            review = normalize({"finding_review": {"new": [item], "prior": []}}, request)
            row = rejected("v", review["new"])
            self.assertEqual(goal.record(state, row), expected)
        with self.assertRaisesRegex(ValueError, "Unknown finding criterion"):
            normalize({"finding_review": review}, {**request, "notes": {"note.md": "digest"}})

    def test_finding_id_binds_exact_source_receipt(self):
        first = rejected("1" * 64, [finding("same defect")])
        second = rejected("1" * 64, [finding("same defect")])
        first["receipt_identity"] = {"nonce": "a" * 64}
        second["receipt_identity"] = {"nonce": "b" * 64}
        first_findings = open_findings([first])
        second_findings = open_findings([second])
        self.assertTrue(first_findings, "Expected an open finding for the first receipt")
        self.assertTrue(second_findings, "Expected an open finding for the second receipt")
        self.assertIn("id", first_findings[0])
        self.assertIn("id", second_findings[0])
        self.assertNotEqual(first_findings[0]["id"], second_findings[0]["id"])
        self.assertEqual(open_findings([first, second]), open_findings([first]))

    def test_all_open_findings_keep_first_source_beyond_recent_attempts(self):
        version = "c" * 64
        history = [rejected(version, [finding("first defect")])]
        history[0]["receipt_identity"] = {"nonce": "d" * 64, "attempt": "e" * 64}
        history += [rejected("f" * 64, [finding("second defect")]),
                    rejected("0" * 64, [finding("third defect")])]
        findings = open_findings(history)
        self.assertTrue(findings, "Expected open findings before the later attempt")
        original = findings[0]
        history.append(rejected("1" * 64, [finding("first   defect")]))
        findings = open_findings(history)
        self.assertEqual(len(findings), 3)
        self.assertEqual(findings[0], original)
        self.assertEqual(original.get("source_receipt"), {"version": version, "nonce": "d" * 64,
                         "attempt": "e" * 64, "request_sha256": "a" * 64, "response_sha256": "b" * 64})
        state = {"spec": {"objective": "work", "constraints": ["keep existing contract"],
                          "acceptance_criteria": {"feature": "Feature works"}},
                 "prompt_format": 4, "attempt": "x", "history": history[:3]}
        prompt = goal.prompt_for(state)
        self.assertIn("id", original)
        for expected in (original["id"], "first defect", "keep existing contract", "Feature works"):
            self.assertIn(expected, prompt)

    def test_only_current_independent_evidence_closes_and_regression_opens(self):
        history = [rejected("a" * 64, [finding("old defect")])]
        findings = open_findings(history)
        self.assertTrue(findings, "Expected the original finding to be open")
        first = findings[0]
        self.assertIn("id", first)
        assessment = {"id": first["id"], "status": "addressed", "evidence": "Current actual check: 12 rows"}
        history.append({"status": "unverified", "version": "b" * 64,
                        "failures": ["Producer says addressed"], "finding_review": {"prior": [assessment]}})
        history.append(rejected("c" * 64, prior=[assessment], verdict="insufficient"))
        history.append(rejected("d" * 64, prior=[{**assessment, "status": "not_addressed"}]))
        self.assertEqual(open_findings(history), [first])
        current = rejected("e" * 64, [finding("new regression", "regression")], [assessment])
        stale = {**current, "version": "f" * 64}
        self.assertEqual(open_findings([*history, stale]), [first])
        self.assertEqual([item.get("kind") for item in open_findings([*history, current])], ["regression"])

    def test_legacy_rejection_preserves_hashes_and_legacy_pass_does_not_clear(self):
        state = {"spec": {"acceptance_criteria": {"feature": "Feature works"}}}
        digest = "a" * 64
        row = goal.evaluate_receipt(state, {"status": "unverified", "rejected_review": {
            "request_sha256": digest, "response_sha256": digest, "blocking_reason": "Missing data",
            "findings": "Old adapter proves one row missing"}}, digest)
        findings = open_findings([row])
        self.assertTrue(findings, "Expected an open finding from the legacy rejection")
        old = findings[0]
        source = old.get("source_receipt", {})
        self.assertEqual(source.get("request_sha256"), digest)
        self.assertEqual(source.get("response_sha256"), digest)
        proof = {"request_sha256": digest, "response_sha256": digest,
                 "evidence": {"independent": "verified current result"},
                 "goal_results": {"feature": {"status": "pass", "evidence": "current proof"}}}
        receipt = {"status": "verified", "verified_version": digest, "local_verified_version": digest,
                   "sync": {"status": "synced"}, "independent_evidence": proof}
        current = goal.evaluate_receipt(state, receipt, digest)
        self.assertEqual(current.get("status"), "completed")
        self.assertEqual(open_findings([row, current]), [old])
        self.assertIn("id", old)
        proof["finding_review"] = {"new": [], "prior": [
            {"id": old["id"], "status": "addressed", "evidence": "actual fixture has all rows"}]}
        self.assertEqual(open_findings([row, goal.evaluate_receipt(state, receipt, digest)]), [])
        proof["goal_results"]["feature"]["status"] = "insufficient"
        self.assertEqual(goal.evaluate_receipt(state, receipt, digest).get("status"), "verified_increment")

    def test_same_turn_rejection_is_retained_after_stop_retry(self):
        initial = rejected("1" * 64, [finding("earlier Stop rejection")]).get("review_feedback")
        self.assertIsNotNone(initial, "Expected retained feedback from the first Stop")
        receipt = {"status": "verified", "verified_version": "2" * 64, "local_verified_version": "2" * 64,
                   "nonce": "n", "sync": {"status": "synced"}, "review_feedback_history": [initial],
                   "independent_evidence": {"request_sha256": "a" * 64, "response_sha256": "b" * 64,
                                            "evidence": {"independent": "fixture"}, "goal_results": {
                                               "feature": {"status": "pass", "evidence": "current check"}}}}
        state = {"spec": {"acceptance_criteria": {"feature": "feature works"}}}
        findings = open_findings(turn_history(receipt))
        self.assertTrue(findings, "Expected the rejection to remain open during the turn")
        during_turn = findings[0]
        closed = goal.evaluate_receipt(state, receipt, "2" * 64)
        self.assertEqual(open_findings([closed]), [during_turn])
        self.assertEqual(during_turn.get("source_receipt", {}).get("nonce"), receipt["nonce"])
        self.assertIn("id", during_turn)
        receipt["independent_evidence"]["finding_review"] = {"new": [], "prior": [
            {"id": during_turn["id"], "status": "addressed", "evidence": "current actual result"}]}
        self.assertEqual(open_findings([goal.evaluate_receipt(state, receipt, "2" * 64)]), [])

    def test_adapter_extension_rejects_unknown_identity_and_empty_evidence(self):
        request = {"goal_review": {"acceptance_criteria": {"feature": "Feature works"},
                                   "open_findings": [{"id": "known"}]}}
        good = {"id": "known", "status": "addressed", "evidence": "current output"}
        self.assertIsNone(normalize({"findings": "legacy string"}, request))
        for prior in ([], [{**good, "id": "forged"}], [{**good, "evidence": " "}], [good, good]):
            with self.subTest(prior=prior), self.assertRaises(ValueError):
                normalize({"finding_review": {"new": [], "prior": prior}}, request)
        data = {"finding_review": {"new": [], "prior": [good]}}
        self.assertEqual(normalize(data, request), data["finding_review"])
        self.assertIsNone(normalize(data, {**request, "review_evidence": {"status": "insufficient"}}))

    def test_native_reviewer_receives_current_source_lenses_and_prior_finding(self):
        findings = open_findings([rejected("1" * 64, [finding("missing dependency")])])
        self.assertTrue(findings, "Expected an open finding to send to the reviewer")
        entry = findings[0]
        self.assertIn("id", entry)
        request = {"project": "fixture", "required": ["independent"], "version": "2" * 64,
                   "review_evidence": {"status": "complete", "committed": [], "staged": [],
                                       "unstaged": [], "untracked": []},
                   "goal_review": {"finding_protocol": 1, "open_findings": [entry],
                                   "acceptance_criteria": {"feature": "feature works"}}}
        assessment = {"id": entry["id"], "status": "addressed", "evidence": "actual fixture check at line 7"}
        response = {"verdict": "pass", "evidence": {"independent": "current check"}, "findings": "",
                    "goal_results": {"feature": {"status": "pass", "evidence": "observed output"}},
                    "finding_review": {"new": [], "prior": {entry["id"]: {
                        "status": assessment["status"], "evidence": assessment["evidence"]}}}}
        with patch.object(assurance, "codex_call", return_value=response) as call:
            result = assurance.codex_review(Path("codex"), request, "request hash")
        call.assert_called()
        self.assertEqual(len(call.call_args.args), 3)
        _, prompt, schema = call.call_args.args
        prior_schema = schema["properties"]["finding_review"]["properties"]["prior"]
        self.assertEqual(prior_schema.get("required"), [entry["id"]])
        self.assertIn(entry["id"], prompt)
        self.assertIn("inspectable evidence from the current revision", prompt)
        self.assertIn("specification compliance and engineering quality separately", prompt)
        self.assertIn("buildability gap", prompt)
        self.assertIn("finding_review", schema.get("required", []))
        self.assertEqual(result.get("finding_review", {}).get("prior"), [assessment])
