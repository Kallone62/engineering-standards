import unittest

from lifecycle.diagnostics import diagnostic_lenses


class DiagnosticLensTests(unittest.TestCase):
    def test_partial_evidence_does_not_turn_repetition_into_waste_or_proof(self):
        observed = {"coverage": "incomplete", "failure_sequence": {"windows": [{
            "failure_call": "failed", "neighbors": [
                {"call": "failed", "same_observed_input": True, "relation": "failure_anchor"},
                {"call": "retry", "same_observed_input": True, "relation": "overlapping_or_same_timestamp"},
                {"call": "other", "same_observed_input": None, "relation": "timing_unknown"}]}]}}
        value = {"task_scope": {"check_id": "expected"}, "mechanical_evidence": {"version": "current",
                 "executed_checks": [{"check_id": "expected", "version": "current"},
                                     {"check_id": "stale", "version": "old"}]},
                 "failures": ["Check-only task changed the project"]}
        lenses = diagnostic_lenses(value, observed)
        self.assertEqual(lenses.get("plan_deviation"), {"status": "observed_check_match", "approved_check_id": "expected",
                                                   "observed_check_ids": ["expected"]})
        self.assertEqual(lenses.get("repeated_work", {}).get("call_pairs"), [["failed", "retry", "overlapping_or_same_timestamp"]])
        self.assertEqual(lenses.get("repeated_work", {}).get("necessity"), "unknown")
        self.assertEqual(lenses.get("quality_evidence", {}).get("current_check_ids"), ["expected"])
        self.assertEqual(lenses.get("quality_evidence", {}).get("semantic_conclusion"), "unknown")
        self.assertEqual(lenses.get("request_conflict"), {"status": "observed_scope_mismatch", "cause": "unknown"})
        value["mechanical_evidence"]["executed_checks"][0]["check_id"] = "different"
        self.assertEqual(diagnostic_lenses(value, observed).get("plan_deviation", {}).get("status"),
                         "observed_check_mismatch")
        self.assertTrue(all(lenses.get("status") == "unknown" for name, lenses in diagnostic_lenses({}, {}).items()
                            if name != "quality_evidence"))
