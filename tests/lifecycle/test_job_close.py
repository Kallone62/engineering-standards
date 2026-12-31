"""How the closing hook treats a product job: its own record, and work nobody reviews."""
import json
import os
import struct
import sys
from unittest.mock import patch
import zlib

import goal
from goal_roles import COMPARE_QUESTION, REVIEWER, SCREEN_QUESTION, asked
from install import NAMES
import lifecycle as life
import project_map
from project_inputs import existing_files
from project_review import strayed
from review_findings import PRIOR_RULES, open_findings
from tests.lifecycle.fixture import LifecycleFixture

RECORD = "is-kayitlari/is.md"
SHOTS = "ekran-goruntuleri/is/"


class JobClose(LifecycleFixture):
    def prepare(self, criteria=None, constraints=("Alanı koru",), **fields):
        """A running job of a project whose reviewer leaves a mark every time it is asked."""
        self.asked = self.root / "asked.txt"
        reviewer = self.root / "reviewer.py"
        reviewer.write_text(
            "import sys,json,hashlib\n"
            "raw=sys.stdin.buffer.read(); req=json.loads(raw)\n"
            f"open({str(self.asked)!r},'a').write(','.join(req['required'])+'\\n')\n"
            "print(json.dumps({'request_sha256':hashlib.sha256(raw).hexdigest(),'verdict':'pass',"
            "'evidence':{name:'fixture' for name in req['required']},"
            "'goal_results':{name:{'status':'pass','evidence':'app.txt'} for name in req['goal_review']['acceptance_criteria']}"
            " if req.get('goal_review') else {}}))\n", encoding="utf-8")
        check = "import pathlib,sys; sys.exit(pathlib.Path('app.txt').read_text() == 'kirmizi')"
        config = self.repo / "engineering" / "checks.json"
        config.parent.mkdir()
        (self.repo / "decisions.md").write_text("Karar", encoding="utf-8")
        config.write_text(json.dumps({"checks": [{"name": "test", "argv": [sys.executable, "-c", check]}], "assurance": {
            "decision_records": ["decisions.md"],
            "reviewer": {"path": str(reviewer), "sha256": life.sha(reviewer.read_bytes())}}}), encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-m", "fixture")
        life.enable(self.root, self.repo, approve=True)
        self.goal = goal.create(self.root, self.repo, {"objective": "v2 yaz", "constraints": [*constraints],
                                "acceptance_criteria": {"whole": "app.txt v2", **(criteria or {})}}, 5, "claude", sys.executable)
        self.goal.update(status="running", attempt="1" * 64, prompt_format=4, onceki=existing_files(self.repo),
                         **{"desk": {"kayit": RECORD, "yazabilir": ["app.txt", RECORD]}, **fields})
        goal.store(self.root, self.repo, self.goal)
        self.enterContext(patch.dict(os.environ, {goal.ENV: goal.GOAL_SESSION_SCOPE + self.goal["attempt"]}))
        self.payload["prompt"] = goal.prompt_for(self.goal)
        with patch.object(life, "memory", return_value={"records": []}):
            self.event("UserPromptSubmit")
        self.path, = (path for path in life.state_dir(self.root).glob("turn-*.json"))

    def work(self, text="v2", record="Yaptım."):
        """What the agent does before it stops: its files, its record and the learning hand-in."""
        self.file.write_text(text, encoding="utf-8")
        path = self.repo / RECORD
        path.parent.mkdir(exist_ok=True)
        path.write_text(record, encoding="utf-8")
        self.hand_in()

    def hand_in(self):
        turn = life.load(self.path)
        life.submit(self.root, self.path.stem.removeprefix("turn-") + "." + turn["nonce"], {
            "decision_review": "Karar korunuyor.", "experience": "app.txt yazıldı.", "none": "Yeni bilgi yok."}, self.repo)

    def reviewer_prompt(self, **fields):
        """What a native reviewer would read for the request that the closing hook really built."""
        self.prepare(**fields)
        self.work()
        with patch.object(life.assurance, "review", wraps=life.assurance.review) as review:
            self.assertEqual(self.event("Stop"), {})
        request = review.call_args.args[2]
        with patch.object(life.assurance, "claude_call", side_effect=KeyboardInterrupt) as call, \
                self.assertRaises(KeyboardInterrupt):
            life.assurance.codex_review("claude", request, "key", kind="claude")
        return call.call_args.args[1]

    def assert_short(self, prompt):
        self.assertIn("# " + NAMES[-1], prompt)
        for text in (*NAMES[:2], "@testing", "<!-- excerpt:"):
            self.assertNotIn(text, prompt)
        # Its own instructions, the contract and the decisions are still its measure.
        for text in ("Independent verifier, not author", "Managed goal:", PRIOR_RULES, "v2 yaz", "app.txt v2", "decisions.md"):
            self.assertIn(text, prompt)
        self.assertIn("Alan\\u0131 koru", prompt)
        # Codex loads a startup file that names the long documents.
        self.assertIn("do not open further shared principle documents that a startup file names", prompt)
        self.assertIn("which evidence, independent of the author's word, shows that the required behavior really holds? "
                      "A check that did not run, was empty or was skipped is no evidence.", prompt)

    def test_the_reviewer_of_a_job_reads_no_long_principles(self):
        self.assert_short(self.reviewer_prompt(role="is"))

    def test_the_reviewer_of_an_audit_or_the_setup_reads_no_long_principles(self):
        self.assert_short(self.reviewer_prompt(role=None))

    def test_the_reviewer_of_a_goal_outside_the_project_engine_keeps_them_all(self):
        prompt = self.reviewer_prompt(desk=None)
        self.assertTrue(all("# " + name in prompt for name in NAMES))

    def test_the_reviewer_gets_this_jobs_change_and_only_the_current_checks(self):
        (self.repo / "onceki-is.py").write_text("baska isin satiri", encoding="utf-8")
        self.prepare()
        self.git("rm", "-q", "--cached", "onceki-is.py")  # The jobs of a project leave their files uncommitted.
        self.git("commit", "-m", "uncommitted again")
        self.goal.update(review_base_commit=goal.goal_base(self.repo))
        goal.store(self.root, self.repo, self.goal)
        self.work(text="kirmizi")
        self.assertEqual(self.event("Stop")["decision"], "block")
        self.work()
        with patch.object(life.assurance, "review", wraps=life.assurance.review) as review:
            self.assertEqual(self.event("Stop", stop_hook_active=True), {})
        request = review.call_args.args[2]
        self.assertEqual([row["status"] for row in life.load(self.path)["check_diagnostics"]], ["failed", "passed"])
        self.assertEqual([row["status"] for row in request["check_diagnostics"]], ["passed"])
        package = request["review_evidence"]
        self.assertEqual({row["path"]: row["status"] for row in package["changes"]}, {"app.txt": "modified", RECORD: "added"})
        self.assertNotIn("baska isin satiri", json.dumps(request))
        scope = life.load(self.path)["review_scope"]
        self.assertEqual((scope["status"], "changes" in scope), ("complete", False))

    def test_unreviewed_work_still_passes_the_checks_and_never_looks_reviewed(self):
        self.prepare(review=False)
        self.work(text="kirmizi")
        self.assertEqual(self.event("Stop")["decision"], "block")
        self.assertEqual(self.closed()["status"], "unverified")
        self.assertIsNone(goal.verified_at(self.root, self.repo, self.goal))  # The agent is still repairing it.
        self.work()
        self.assertEqual(self.event("Stop", stop_hook_active=True), {})
        row = self.closed()
        self.assertEqual(goal.verified_at(self.root, self.repo, self.goal), self.path.stat().st_mtime)
        self.assertIsNone(goal.verified_at(self.root, self.repo, {**self.goal, "attempt": "2" * 64}))
        self.assertFalse(self.asked.exists())
        self.assertEqual((row["status"], row["results"], row["unreviewed"]), ("completed", {"whole": "denetlenmedi"}, True))
        self.assertNotIn("review_sha256", row)
        self.goal["review"] = True  # A receipt without a review cannot finish a job that needs one.
        with self.assertRaisesRegex(ValueError, "no independent task evidence"):
            self.closed()

    def test_an_unreviewed_job_that_changed_another_jobs_file_goes_to_the_reviewer(self):
        self.prepare(review=False)
        (self.repo / "decisions.md").write_text("Karar", encoding="utf-8")  # Written again, not changed.
        (self.repo / "odeme.py").write_text("baska is", encoding="utf-8")
        self.work()
        self.assertEqual(self.event("Stop"), {})
        self.assertTrue(self.asked.exists())
        row = self.closed()
        self.assertEqual((row["results"], row["strayed"]), ({"whole": "pass"}, ["odeme.py"]))
        self.assertNotIn("unreviewed", row)
        # Taking the change back later does not hide that it happened.
        self.assertEqual(strayed(self.repo, {**self.goal, "onceki": existing_files(self.repo), "history": [row]}), ["odeme.py"])

    def test_closed_review_stays_closed_but_records_the_other_files(self):
        self.prepare(review=False, review_closed=True)
        (self.repo / "odeme.py").write_text("baska is", encoding="utf-8")
        self.work()
        self.assertEqual(self.event("Stop"), {})
        self.assertFalse(self.asked.exists())
        row = self.closed()
        self.assertEqual((row["unreviewed"], row["strayed"]), (True, ["odeme.py"]))

    def test_an_unreviewed_job_cannot_share_a_note_without_a_reviewer(self):
        self.prepare(review=False)
        turn = life.load(self.path)
        turn["reflection"] = {"notes": {"knowledge/concepts/lesson.md": life.sha(self.note.read_bytes())}}
        self.work()
        with patch.object(life, "apply_submission", side_effect=lambda root, repo, p, value, vault, current: {
                **value, **turn, "reflection_version": current, "decision_review_sha256": "a" * 64, "policy_sha256":
                life.policy(self.root, self.repo)["checks_sha256"], "experience": "Not yazıldı.",
                "decision_snapshot": life.assurance.decisions(self.repo, life.assurance.settings(
                    self.repo, life.policy(self.root, self.repo)["checks_sha256"]))}), \
                patch.object(life.assurance, "knowledge", return_value={"Status": "hypothesis"}):
            self.assertEqual(self.event("Stop"), {})
        self.assertEqual(self.asked.read_text().split(), ["learning"])
        self.assertEqual(self.closed()["results"], {"whole": "denetlenmedi"})

    def closed(self):
        receipt = life.load(self.path)
        return goal.evaluate_receipt(self.goal, receipt, life.fingerprint(self.repo))

    def picture(self, name, width, height=844, whole=True, age=0):
        """A plain but real PNG, as if taken this many seconds before the screen was last changed."""
        chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        data = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress((b"\0" + b"\xff" * width) * height)) + chunk(b"IEND", b""))
        path = self.repo / SHOTS / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if whole else data[:-20])
        moment = self.file.stat().st_mtime_ns - age * 10**9
        os.utime(path, ns=(moment, moment))

    def test_a_screen_nobody_pictured_is_not_finished_in_any_mode(self):
        for review in (True, False):
            with self.subTest(review=review):
                self.setUp()
                self.prepare(review=review)
                self.goal["desk"].update(yazabilir=["app.txt", RECORD, SHOTS], ekran={"klasor": SHOTS, "dosyalar": ["app.txt", "yok.js"]})
                goal.store(self.root, self.repo, self.goal)
                phone, computer = "telefon (390) genişliğinde görüntü yok", "bilgisayar (1440) genişliğinde görüntü yok"
                stale = "bilgisayar (1440) görüntüsü işin dosyalarındaki son değişiklikten eski"
                steps = ((lambda: None, [phone, computer], []),
                         (lambda: (self.picture("390.png", 1440), self.picture("1440.png", 390, whole=False)), [phone], [computer]),
                         (lambda: (self.picture("390.png", 390), self.picture("1440.png", 1440, age=5)), [stale], [phone]),
                         (lambda: self.picture("1440.png", 1440), [], []))
                self.work()
                for take, said, unsaid in steps:
                    take()
                    self.hand_in()
                    answer = self.event("Stop")
                    if not said:
                        self.assertEqual(answer, {})
                        break
                    for text in said:
                        self.assertIn(text, answer["reason"])
                    for text in unsaid:
                        self.assertNotIn(text, answer["reason"])
                    self.assertEqual((self.closed()["status"], self.asked.exists()), ("unverified", False))
                self.assertEqual((self.closed()["status"], self.asked.exists()), ("completed", review))

    def test_a_comparison_with_one_side_is_not_finished_in_any_mode(self):
        for review in (True, False):
            with self.subTest(review=review):
                self.setUp()
                self.prepare(review=review)
                self.goal["desk"].update(yazabilir=["app.txt", RECORD, "eski.txt", "yeni.txt"], karsilastirma={
                    "ciftler": [["eski.txt", "yeni.txt", "aynı girdi"]], "eski": self.goal["review_base_commit"], "zaman": 0})
                goal.store(self.root, self.repo, self.goal)
                (self.repo / "eski.txt").write_text("v1", encoding="utf-8")
                self.work()
                reason = self.event("Stop")["reason"]
                self.assertIn("yeni taraf yok veya boş: yeni.txt", reason)
                self.assertNotIn("eski taraf", reason)
                (self.repo / "yeni.txt").write_text("v2", encoding="utf-8")
                self.hand_in()
                self.assertEqual(self.event("Stop"), {})
                self.assertEqual((self.closed()["status"], self.asked.exists()), ("completed", review))

    def test_a_lived_day_closes_only_over_an_untouched_product_and_a_whole_record(self):
        for review in (True, False):
            with self.subTest(review=review):
                self.setUp()
                self.prepare(review=review)
                self.goal["desk"].update(yazabilir=[RECORD], gun=RECORD)
                goal.store(self.root, self.repo, self.goal)
                product = self.file.read_text(encoding="utf-8")
                whole = "## Yaşadıklarım\nAçtım.\n## Göremediklerim\n- Telefon bildirimi: telefon yok.\n"
                for text, record, said in (("düzeltildi", whole, "app.txt"), (product, "## Yaşadıklarım\nHepsi tamam.\n", "'## Göremediklerim'")):
                    self.work(text=text, record=record)
                    self.assertIn(said, self.event("Stop")["reason"])
                    self.assertEqual((self.closed()["status"], self.asked.exists()), ("unverified", False))
                self.work(text=product, record=whole)
                self.assertEqual(self.event("Stop"), {})
                self.assertEqual((self.closed()["status"], self.asked.exists()), ("completed", review))

    def test_a_long_file_closes_in_any_mode(self):
        for review in (True, False):
            with self.subTest(review=review):
                self.setUp()
                self.prepare(review=review)
                (self.repo / "app_part2.txt").write_text("x\n", encoding="utf-8")
                self.goal["desk"]["yazabilir"] += ["yeni.py", "app_part2.txt"]
                goal.store(self.root, self.repo, self.goal)
                (self.repo / "yeni.py").write_text("x = 1\n" * 9000, encoding="utf-8")
                self.work()
                self.assertEqual(self.event("Stop"), {})
                self.assertEqual((self.closed()["status"], self.asked.exists()), ("completed", review))

    def test_the_reviewer_finds_a_map_of_the_files_as_they_are_each_time_it_is_asked(self):
        self.prepare(constraints=("Alanı koru", project_map.TOLD))
        path, real, seen = self.repo / project_map.PATH, life.assurance.review, []
        project_map.write(self.repo)  # The one its maker opened with.

        def review(repo, config, request):
            seen.append([row for row in path.read_text(encoding="utf-8").splitlines() if row.startswith("yeni.md")])
            self.assertEqual(request["version"], life.fingerprint(self.repo))
            self.assertNotIn(project_map.PATH, [row["path"] for row in request["review_evidence"]["changes"]])
            if len(seen) == 1:
                raise ValueError("ret")
            return real(repo, config, request)
        with patch.object(life.assurance, "review", side_effect=review):
            for text in ("# Bir\n", "\n\n# Bir\n"):
                (self.repo / "yeni.md").write_text(text, encoding="utf-8")
                self.work()
                last = self.event("Stop", stop_hook_active=len(seen) == 1)
        self.assertEqual(last, {})
        self.assertEqual(seen, [["yeni.md | 1 satır", "yeni.md:1-1 | # Bir"], ["yeni.md | 3 satır", "yeni.md:3-3 | # Bir"]])
        self.assertEqual(life.load(self.path)["verified_version"], life.fingerprint(self.repo))

    def test_a_reviewer_who_is_not_told_of_the_map_gets_none(self):
        self.prepare()
        self.work()
        self.assertEqual(self.event("Stop"), {})
        self.assertFalse((self.repo / project_map.PATH).exists())

    def test_a_question_answered_no_sends_the_job_back_until_the_answer_is_yes(self):
        questions = asked(REVIEWER, (SCREEN_QUESTION, COMPARE_QUESTION))
        (key, question), = questions.items()
        self.prepare(questions)
        self.assertIn(question, self.payload["prompt"])  # The worker knows it from the start.
        reviewer = self.root / "reviewer.py"
        real = life.assurance.review

        def review(status, proof):
            def answer(repo, config, request):
                known = [row["id"] for row in request["goal_review"]["open_findings"]]
                results = {name: {"status": "pass", "evidence": "app.txt"} for name in request["goal_review"]["acceptance_criteria"]}
                quality = {name: {"status": "adequate", "evidence": "x"} for name in life.assurance.PROCESS_DIMENSIONS}
                reply = {"verdict": "pass", "evidence": dict.fromkeys(request["required"], "kaynak"), "findings": "", "blocking_reason": "",
                         "process_quality": quality, "goal_results": {**results, key: {"status": status, "evidence": proof}},
                         "finding_review": {"new": [], "prior": {name: {"status": "addressed", "evidence": "app.txt"} for name in known}}}
                native = {**config, "reviewer": {**config["reviewer"], "kind": "claude"}}
                with patch.object(life.assurance, "reviewer_path", return_value=reviewer), \
                        patch.object(life.assurance, "claude_call", return_value=reply):
                    return real(repo, native, request)
            return patch.object(life.assurance, "review", side_effect=answer)
        self.work()
        with review("pass", " "):
            self.assertIn("Invalid acceptance criterion evidence: " + key, self.event("Stop")["reason"])
        with review("fail", "app.txt içinde aranan yer bulunamıyor"):
            told = self.event("Stop")
        self.assertEqual(told["decision"], "block")
        self.assertIn(f"Cevap hayır: {question} app.txt içinde aranan yer bulunamıyor", told["reason"])
        row = self.closed()
        self.assertEqual(row["status"], "unverified")
        self.assertEqual([item["criterion"] for item in open_findings([row])], [key])
        self.assertIn("Cevap hayır: " + question, goal.prompt_for({**self.goal, "history": [row]}))
        self.work(record="Böldüm.")
        with review("pass", "app.txt:1"):
            self.assertEqual(self.event("Stop", stop_hook_active=True), {})
        self.assertEqual((self.closed()["status"], open_findings([self.closed()])), ("completed", []))

    def test_a_long_record_closes_at_once_and_stays_whole(self):
        self.prepare()
        self.work(record="x" * 60_000)
        self.assertEqual(self.event("Stop"), {})
        self.assertEqual(self.closed()["status"], "completed")
        self.assertEqual(len((self.repo / RECORD).read_text(encoding="utf-8")), 60_000)


del LifecycleFixture
