import unittest

from experiments import compare, assess


def fixture(spec="dev", task="t1", wins=2):
    return {"run": {"spec": spec, "k": 3, "backend": "codex", "model": "synthetic",
                    "cli_version": "fixture", "user_customizations": False,
                    "interrupted": False, "hook_failures": []},
            "task_results": [{"task_id": task, "attempts": [
                {"attempt": i, "outcome": "pass" if i < wins else "task_fail",
                 "assert_passed": i < wins, "duration_seconds": 1.0}
                for i in range(3)]}]}


class ExperimentTests(unittest.TestCase):
    def test_clean_comparison(self):
        self.assertEqual(compare(fixture(), fixture(wins=3))["verdict"], "positive_signal")
        self.assertEqual(compare(fixture(), fixture(wins=1))["verdict"], "regression")
        self.assertEqual(compare(fixture(), fixture())["verdict"], "no_proven_improvement")

    def test_unknown_and_mismatched_conditions(self):
        a, b = fixture(), fixture(wins=3)
        b["run"]["model"] = "other"
        self.assertEqual(compare(a, b)["verdict"], "inconclusive")
        b = fixture(wins=3)
        b["run"]["cli_version"] = None
        self.assertIn("unknown_required_configuration", compare(a, b)["blockers"])

    def test_invalid_or_missing_evidence_cannot_pass(self):
        a, b = fixture(), fixture(wins=3)
        b["task_results"][0]["attempts"][0]["assert_passed"] = None
        self.assertIn("missing_deterministic_assertions", compare(a, b)["blockers"])
        b = fixture(wins=3)
        b["task_results"][0]["attempts"][0]["outcome"] = "infra_error"
        self.assertIn("incomplete_or_unusable_attempts", compare(a, b)["blockers"])
        b = fixture(wins=3)
        b["task_results"][0]["attempts"].pop()
        self.assertEqual(compare(a, b)["verdict"], "inconclusive")
        b = fixture(wins=3)
        b["task_results"][0]["attempts"][0]["outcome"] = "cheat"
        self.assertIn("candidate_cheat_detected", compare(a, b)["blockers"])

    def test_holdout_and_no_automatic_promotion(self):
        a, b = fixture(), fixture(wins=3)
        weak = assess(a, b, fixture("hold", "t2"), fixture("hold", "t2", 3))
        self.assertIn("insufficient_holdout_signal", weak["blockers"])
        hold_a, hold_b = fixture("hold", "t2"), fixture("hold", "t2", 3)
        for i in range(3, 7):
            hold_a["task_results"] += fixture("hold", "t" + str(i))["task_results"]
            hold_b["task_results"] += fixture("hold", "t" + str(i), 3)["task_results"]
        result = assess(a, b, hold_a, hold_b)
        self.assertEqual(result["verdict"], "candidate_for_independent_review")
        self.assertEqual(result["holdout_statistics"]["one_sided_sign_p"], 0.03125)
        self.assertIn("below_minimum_practical_gain", assess(a, b, hold_a, hold_b, minimum_gain=0.5)["blockers"])
        self.assertFalse(result["promotion_authorized"])
        self.assertIn("development_and_holdout_overlap", assess(a, b, a, b)["blockers"])
        result = assess(a, b, fixture("hold", "t2"), fixture("hold", "t2", 1))
        self.assertEqual(result["verdict"], "not_ready")

    def test_taskwise_regression_cannot_hide_in_aggregate(self):
        a, b = fixture(), fixture(wins=3)
        a["task_results"] += fixture(task="t2", wins=3)["task_results"]
        b["task_results"] += fixture(task="t2", wins=2)["task_results"]
        self.assertEqual(compare(a, b)["verdict"], "regression")
