"""How long a source file may be is no rule of the engine; whether the next agent finds its way in it is the reviewer's question."""
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

import assurance
import goal
import goal_roles
import project_workers
from goal_roles import COMPARE_QUESTION, JOB, PRODUCT_QUESTION, REVIEWER, REVIEWER_ONLY, REVIEWER_VIEW, SCREEN_QUESTION, WORKER, asked
from project_inputs import setup_definition
from project_plan import queue_rows
from project_repairs import definition, reconcile
from review_findings import open_findings, refuse_answers
from test_project import LOCATIONS, PRODUCT, ProjectRun as Base
from test_project_roles import only_own_tests
import test_project_workers

KEY, QUESTION = next(iter(asked(REVIEWER).items()))


class ReviewerAnswers(unittest.TestCase):
    """The native reviewer's answer, without a model."""
    def request(self, open_ids=()):
        return {"required": ["independent"], "project": "/urun", "version": "v", "process_evaluation": True, "goal_review": {
            "finding_protocol": 1, "objective": "Özet", "constraints": [], "acceptance_criteria": {"ozet": "Özet görünüyor", KEY: QUESTION},
            "open_findings": [{"id": name, "criterion": KEY} for name in open_ids]}}

    def answer(self, status, evidence="panel.js:40", **changed):
        quality = {name: {"status": "adequate", "evidence": "x"} for name in assurance.PROCESS_DIMENSIONS}
        return {"verdict": "pass", "evidence": {"independent": "kaynak"}, "findings": "", "blocking_reason": "", "process_quality": quality,
                "goal_results": {"ozet": {"status": "pass", "evidence": "test"}, KEY: {"status": status, "evidence": evidence}},
                "finding_review": {"new": [], "prior": {}}, **changed}

    def review(self, answer, open_ids=()):
        with patch.object(assurance, "claude_call", return_value=answer) as self.call:
            return assurance.codex_review("claude", self.request(open_ids), "a" * 64, kind="claude")

    def refused(self, answer, open_ids=()):
        with self.assertRaises(assurance.ReviewRejected) as raised:
            self.review(answer, open_ids)
        return raised.exception

    def test_the_reviewer_is_asked_and_must_answer(self):
        self.review(self.answer("pass"))
        prompt, schema = self.call.call_args.args[1:3]
        self.assertIn(QUESTION, json.loads(prompt.split("\nReview scope: ")[1].split("\nRequest data: ")[0])["goal_review"]["acceptance_criteria"][KEY])
        self.assertIn("passes when its answer is yes and fails when it is no", prompt)
        self.assertIn(KEY, schema["properties"]["goal_results"]["required"])
        for answer in (self.answer("pass", evidence=" "), self.answer("fail", evidence="")):
            with self.assertRaisesRegex(ValueError, "Invalid acceptance criterion evidence: " + KEY):
                self.review(answer)

    def test_a_no_is_a_finding_and_refuses_the_work_even_under_a_passing_verdict(self):
        exc = self.refused(self.answer("fail"))
        self.assertEqual(exc.verdict, "fail")
        self.assertIn(f"Cevap hayır: {QUESTION} panel.js:40", str(exc))
        self.assertEqual(exc.finding_review["new"], [{"criterion": KEY, "lens": "quality", "kind": "finding",
                                                      "description": "Cevap hayır: " + QUESTION, "evidence": "panel.js:40"}])
        row = {"status": "unverified", "version": "v", "results": {}, "review_feedback": {**exc.diagnostic(), "version": "v"}}
        self.assertEqual([item["criterion"] for item in open_findings([row])], [KEY])

    def test_an_answer_the_reviewer_already_reported_is_not_told_twice(self):
        own = {"criterion": KEY, "lens": "quality", "kind": "finding", "description": "panel.js üç iş yapıyor", "evidence": "panel.js"}
        self.assertEqual(self.refused(self.answer("fail", finding_review={"new": [own], "prior": {}})).finding_review["new"], [own])
        for status, new in (("not_addressed", 0), ("addressed", 1)):
            prior = {"b" * 64: {"status": status, "evidence": "panel.js"}}
            exc = self.refused(self.answer("fail", finding_review={"new": [], "prior": prior}), ["b" * 64])
            self.assertEqual(len(exc.finding_review["new"]), new)
        exc = self.refused(self.answer("fail", verdict="insufficient", blocking_reason="Test yok."))
        self.assertEqual((exc.verdict, exc.blocking_reason.startswith("Test yok. Cevap hayır")), ("insufficient", True))

    def test_a_question_to_the_orchestrator_is_not_the_finding(self):
        question = {"criterion": KEY, "lens": "quality", "kind": "question", "description": "Böyle mi istemiştik?", "evidence": "kayıt"}
        exc = self.refused(self.answer("fail", finding_review={"new": [question], "prior": {}}))
        self.assertEqual([item["kind"] for item in exc.finding_review["new"]], ["question", "finding"])

    def test_an_answer_that_could_not_be_established_is_no_refusal(self):
        result = self.review(self.answer("insufficient"))
        self.assertEqual((result["goal_results"][KEY]["status"], result["finding_review"]["new"]), ("insufficient", []))

    def test_only_a_question_the_goal_asked_can_refuse(self):
        request, answer = self.request(), self.answer("fail", finding_review={"new": [], "prior": []})
        del request["goal_review"]["acceptance_criteria"][KEY]  # A goal approved before the question existed.
        before = json.dumps(answer)
        refuse_answers(answer, request, asked(REVIEWER))
        self.assertEqual(json.dumps(answer), before)

    def external(self, **changed):
        """The approved Python reviewer says no under a passing verdict."""
        request = self.request()
        key = assurance.digest(json.dumps(request, sort_keys=True, ensure_ascii=True).encode())
        reply = {"request_sha256": key, **self.answer("fail", finding_review={"new": [], "prior": []}), **changed}
        done = subprocess.CompletedProcess([], 0, json.dumps(reply).encode(), b"")
        with patch.object(assurance, "reviewer_path", return_value=Path("reviewer.py")), \
                patch.object(assurance.subprocess, "run", return_value=done), self.assertRaises(ValueError) as raised:
            assurance.review(Path("/urun"), {"reviewer": {"path": "reviewer.py"}}, request)
        return raised.exception

    def test_a_no_from_an_external_reviewer_refuses_too_but_only_for_this_request(self):
        exc = self.external()
        self.assertIsInstance(exc, assurance.ReviewRejected)
        self.assertEqual([item["criterion"] for item in exc.finding_review["new"]], [KEY])
        # An answer to another request is not even read.
        exc = self.external(request_sha256="b" * 64, finding_review="bozuk")
        self.assertEqual(str(exc), "Independent reviewer did not pass this exact request")

    def test_an_ordinary_criterion_still_leaves_an_increment(self):
        answer = self.answer("pass")
        answer["goal_results"]["ozet"]["status"] = "fail"
        self.assertEqual(self.review(answer)["goal_results"]["ozet"]["status"], "fail")

    def test_a_no_that_survives_three_reviews_stops_the_job(self):
        state, turns = {"history": []}, []
        for number in range(4):
            known = [item["id"] for item in open_findings(state["history"])]
            prior = {name: {"status": "not_addressed", "evidence": "panel.js"} for name in known}
            exc = self.refused(self.answer("fail", finding_review={"new": [], "prior": prior}), known)
            version = f"{number}"
            turns.append(goal.record(state, {"status": "unverified", "version": version, "results": {}, "review_context_sha256": version,
                                             "review_feedback": {**exc.diagnostic(), "version": version}}))
        self.assertEqual(turns, ["running", "running", "running", "stalled"])
        self.assertEqual(len({item["id"] for item in open_findings(state["history"])}), 1)


class Planner(unittest.TestCase):
    def test_the_planner_names_the_files_and_counts_nothing(self):
        planner = setup_definition("init", None)["constraints"][0]
        for gone in ("500 satır", "karakter", "$"):
            self.assertNotIn(gone, planner)
        self.assertIn("çıkacak dosyaları Yazar listesine yaz", planner)
        self.assertIn("HTML, CSS ve betiği baştan ayrı dosyalar", planner)
        self.assertIn("- `public/index.html`\n- `public/stil.css`\n- `public/uygulama.js`\n", planner)


@only_own_tests
class JobBeginning(Base):
    def test_maker_and_reviewer_know_the_question_of_a_job_and_its_repair(self):
        self.install_plan()
        rows, final = queue_rows(self.repo)
        found = self.finding()
        queued, _, _ = reconcile(self.repo, rows, final, {}, {found["id"]: found}, {}, {PRODUCT}, LOCATIONS)
        repair = next(row for row in queued if row.get("tur") == "duzeltme")
        for row in (rows[PRODUCT], repair):
            spec = definition(self.repo, row, LOCATIONS)
            self.assertEqual(spec["acceptance_criteria"][KEY], QUESTION)
            self.assertNotIn("dosya_bolme", spec["acceptance_criteria"])
            self.assertIn(REVIEWER_ONLY + " iş kaydının uzunluğu ret nedeni değildir.", spec["constraints"])
            self.assertIn(QUESTION, goal.prompt_for({"spec": spec, "history": [], "attempt": "a", "prompt_format": 4, "role": JOB}))
            request = {"required": ["independent"], "project": "/urun", "goal_review": {"finding_protocol": 1, "open_findings": [], **spec}}
            with patch.object(assurance, "claude_call", side_effect=KeyboardInterrupt) as call, self.assertRaises(KeyboardInterrupt):
                assurance.codex_review("claude", request, "a" * 64, kind="claude")
            prompt = json.dumps(json.loads(call.call_args.args[1].split("\nReview scope: ")[1].split("\nRequest data: ")[0]), ensure_ascii=False)
            self.assertEqual({key for key, _, text in goal_roles.QUESTIONS if text in prompt},
                             asked(REVIEWER, (SCREEN_QUESTION, COMPARE_QUESTION)).keys() | asked(REVIEWER_VIEW, (PRODUCT_QUESTION,)).keys())


@only_own_tests
class Draft(test_project_workers.WorkerDrafts):
    def test_a_free_model_knows_the_questions_before_it_writes(self):
        self.assertEqual(self.run_queue(self.plan())["status"], "ready")
        for question in (*asked(REVIEWER, (SCREEN_QUESTION, COMPARE_QUESTION)).values(), *asked(WORKER).values()):
            self.assertIn(question, self.tasks[0])
        self.assertNotIn(asked(REVIEWER)[SCREEN_QUESTION], self.tasks[0])  # It never makes a screen.
        self.assertNotIn(asked(REVIEWER)[COMPARE_QUESTION], self.tasks[0])  # Nor the two results of an update.

    def test_a_free_model_is_not_told_what_speaks_to_the_reviewer(self):
        self.plan()
        row = queue_rows(self.repo)[0][PRODUCT]
        target = {"objective": "x", "constraints": [REVIEWER_ONLY + " gizli", "Açık sınır"], "acceptance_criteria": {"a": "b"}}
        with patch.object(project_workers, "read_json", return_value=target):
            text = project_workers.task_text(self.repo, row, "kayit.md")
        self.assertIn("- Açık sınır", text)
        self.assertNotIn("gizli", text)


del Base


if __name__ == "__main__":
    unittest.main()
