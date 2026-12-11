import unittest
from unittest.mock import patch

import assurance as a


class MethodReviewTests(unittest.TestCase):
    def test_task_strategy_preserves_all_evidence(self):
        import experiments
        request = {"required":["independent"],"project":"/fixture",
                   "decisions":{},"observations":{},"check_diagnostics":[
                       {"status":"passed"},{"status":"failed"}]}
        valid = {"verdict":"pass","evidence":{"independent":"fixture"},"findings":""}
        with patch.object(a,"codex_call",return_value=valid) as call:
            result = a.codex_review(None,request,"key")
            self.assertEqual(result.get("verdict"),"pass")
            call.assert_called()
            self.assertGreaterEqual(len(call.call_args.args), 2)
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
            self.assertEqual(result.get("evidence", {}).get("method_independence"),
                             answer["evidence"]["method_independence"])
            call.assert_called()
            self.assertGreaterEqual(len(call.call_args.args), 2)
            self.assertIn("no acceptance rule, authority, or evidence was weakened",call.call_args.args[1])
            self.assertIn("frozen task verifiers",call.call_args.args[1])
        with patch.object(experiments, "call_method", side_effect=AssertionError("mutable strategy called")), \
             patch.object(a, "codex_call", return_value={"verdict": "pass", "evidence": {"independent": "fixture"},
                                                        "findings": ""}):
            ordinary_release = {**request, "required": ["independent"], "campaign": {}}
            self.assertEqual(a.codex_review(None, ordinary_release, "key").get("verdict"), "pass")
        request["campaign"].pop("method_suites")
        with patch.object(a,"codex_call") as call:
            with self.assertRaisesRegex(ValueError,"lacks frozen benchmark evidence"):
                a.codex_review(None,request,"key")
            call.assert_not_called()
