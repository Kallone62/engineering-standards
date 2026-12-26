"""Trial of 25-26 December 2026: what stopped the engine until somebody opened it by hand."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import time
from unittest.mock import patch

import clean_session
import plan_files
import project
from project_inputs import write_json
from project_plan import QUEUE, read_json, round_summary, sha_file
from project_runtime import load
import test_plan_files
import test_project
from test_project import FINAL, FINDINGS, INTAKE, MIDDLE, PRODUCT, SECOND, SPEC
from test_project_roles import only_own_tests


@only_own_tests
class Frictions(test_project.ProjectRun):
    def command(self, *args):
        """What the command printed and its exit code; an error it raised is its message."""
        output = StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            try:
                code = project.execute(self.root, self.repo, project.parser().parse_args(args), time.monotonic())
            except ValueError as exc:
                code = 1
                print(exc)
        return code, output.getvalue()

    def trust(self, accepted, allow=("Bash(python *)",)):
        home = self.root / ".claude"
        self.enterContext(patch.object(clean_session, "claude_home", return_value=home))
        self.write(".claude/settings.json", json.dumps({"permissions": {"allow": list(allow)}}))
        config = self.root / ".claude.json"
        config.write_text(json.dumps({"projects": {self.repo.as_posix(): {"hasTrustDialogAccepted": accepted}}}), encoding="utf-8")
        return config

    def test_an_untrusted_folder_stops_before_any_session_and_says_what_the_owner_does(self):
        self.install_plan()
        config = self.trust(False)
        before = config.read_bytes()
        with patch.object(project.goal, "run_attempt", side_effect=AssertionError("session started")):
            code, printed = self.command("run", "--harness", "claude", "--minutes", "5")
        self.assertEqual(code, 1)
        report = self.status_report(printed)
        self.assertEqual(report["status"], "blocked")
        for part in ("güven", self.repo.as_posix(), "`claude`", "aynı komutu"):
            self.assertIn(part, report["reason"])
        self.assertIn("\n" + report["reason"], printed)  # Readable, not only escaped in the record.
        self.assertEqual(config.read_bytes(), before)  # Trusting a folder is the owner's own step.
        with patch.object(project.time, "sleep", side_effect=AssertionError("waited for the start time")):
            self.assertIn("güven", self.command("run", "--harness", "claude", "--minutes", "5", "--at", "03:00")[1])

    def test_only_a_missing_trust_that_matters_stops_a_run(self):
        self.trust(True)
        clean_session.require_trust(self.repo)
        self.trust(False, allow=())  # Without rules of its own the folder loses nothing.
        clean_session.require_trust(self.repo)
        self.trust(False).unlink()  # Nothing to read: it cannot be told.
        clean_session.require_trust(self.repo)
        self.trust(False)
        self.install_plan()
        with patch.object(project.goal, "run_attempt", side_effect=self.attempt):  # Codex does not read this list.
            self.assertEqual(self.command("run", "--harness", "codex", "--minutes", "5")[0], 0)

    def test_a_worktree_is_trusted_through_its_main_checkout(self):
        self.trust(False)
        main = self.root / "asıl"
        (self.root / ".claude.json").write_text(json.dumps({"projects": {main.as_posix(): {"hasTrustDialogAccepted": True}}}), encoding="utf-8")
        with patch.object(clean_session, "main_checkout", return_value=main):
            clean_session.require_trust(self.repo)

    def plain_round(self, *questions):
        """A real plan written in files; the prototype is finished and waits for the owner's look."""
        for module in (clean_session, plan_files):
            self.enterContext(patch.object(module, "connectors", return_value=test_plan_files.BROWSER))
        self.write("kararlar/urun.md", test_plan_files.DECISIONS)
        self.write("kararlar/ornekler/kasa.PNG", "görsel")
        for name, text in (("PLAN.md", test_plan_files.PLAN), ("isler/01_prototip.md", test_plan_files.FIRST),
                           ("isler/02_rapor.md", test_plan_files.SECOND), *questions):
            self.write(f"proje/{name}", text)
        write_json(self.repo, QUEUE, {"kararlar": [
            {"path": "kararlar/urun.md", "sha256": sha_file(self.repo / "kararlar/urun.md"), "source": None}]})
        plan_files.compile_plan(self.repo)
        with patch.object(self, "make_plan"):
            state = self.install_plan()
        self.assertEqual(self.run_queue(state)["status"], "owner_question")

    def test_one_command_writes_the_answer_where_the_engine_reads_it(self):
        self.plain_round()
        path = self.repo / "proje/isler/01_prototip.md"
        shown = round_summary(self.repo, load(self.root, self.repo))
        self.assertIn('project.py answer "bakis-01_prototip" "<seçenek>"', shown)
        self.assertRegex(shown, "iki `---` satırının arasına `yanit: <seçenek>`.*project.py plan")
        before = path.read_bytes()
        for wrong, said in ((("bakis-01_prototip", "tamam"), "devam, duzelt"), (("yok", "devam"), "bakis-01_prototip")):
            code, printed = self.command("answer", *wrong)
            self.assertEqual((code, path.read_bytes()), (1, before))
            self.assertIn(said, printed)
        code, printed = self.command("answer", "bakis-01_prototip", "devam")
        self.assertEqual(code, 0, printed)
        self.assertIn("project.py run", printed)
        self.assertEqual(plan_files.split(self.repo, "proje/isler/01_prototip.md")[0]["yanit"], "devam")
        self.assertEqual(load(self.root, self.repo)["last"]["status"], "pending")
        self.assertEqual(self.run_queue(load(self.root, self.repo))["status"], "ready")  # No separate plan command.
        self.assertEqual(len(self.calls), 3)  # The approved prototype was not built again.

    def test_a_product_question_is_shown_and_answered_the_same_way(self):
        self.plain_round(("sorular/renk.md", "---\nisler: 02_rapor\n---\nRapor hangi renkte olsun?\n- mavi: Mavi görünür.\n- gri: Gri görünür.\n"))
        self.assertEqual(self.command("answer", "bakis-01_prototip", "devam")[0], 0)
        self.assertEqual(self.run_queue(load(self.root, self.repo))["status"], "owner_question")
        shown = round_summary(self.repo, load(self.root, self.repo))
        for part in ("Rapor hangi renkte olsun?", "- mavi: Mavi görünür.", 'project.py answer "renk" "<seçenek>"'):
            self.assertIn(part, shown)
        self.assertEqual(self.command("answer", "renk", "mavi")[0], 0)
        self.assertEqual(round_summary(self.repo, load(self.root, self.repo)), "")
        self.assertEqual(self.run_queue(load(self.root, self.repo))["status"], "ready")

    def test_an_answer_the_plan_refuses_leaves_everything_as_it_was(self):
        self.plain_round()
        kept = {path: path.read_bytes() for path in self.repo.rglob("*") if path.is_file()}
        with patch.object(plan_files, "check", side_effect=ValueError("kullanıcıdan mesaj gelmedi")):
            code, printed = self.command("answer", "bakis-01_prototip", "devam")
        self.assertEqual(code, 1)
        self.assertIn("mesaj gelmedi", printed)
        self.assertEqual({path: path.read_bytes() for path in self.repo.rglob("*") if path.is_file()}, kept)

    def test_an_answer_outside_the_header_is_named_instead_of_overlooked(self):
        self.plain_round()
        first = test_plan_files.FIRST
        for text in ("yanit: devam\n" + first, first.replace("---\n# 01", "---\nyanit: devam\n# 01")):
            self.write("proje/isler/01_prototip.md", text)
            with self.assertRaisesRegex(ValueError, "01_prototip.md: 'yanit'.*`---` satırının arasına"):
                plan_files.compile_plan(self.repo)

    def test_records_written_by_hand_are_answered_by_the_same_command(self):
        state = self.install_plan()
        self.question()
        self.assertEqual(self.run_queue(state)["status"], "owner_question")
        self.assertIn('answer "Özetin yeri"', round_summary(self.repo, load(self.root, self.repo)))
        self.assertEqual(self.command("answer", "Özetin yeri", "B")[0], 0)
        self.assertEqual(self.run_queue(load(self.root, self.repo))["status"], "ready")

    def test_a_finding_on_an_unfinished_job_waits_until_that_job_is_done(self):
        state = self.install_plan(second=True)

        def attempt(root, repo, native, deadline):
            if native["spec"]["objective"] == PRODUCT:  # The other job has not even started.
                write_json(repo, INTAKE, [{**self.finding(), "spec": SECOND}])
            return self.attempt(root, repo, native, deadline)
        result = self.run_queue(state, attempt)
        self.assertEqual(result["status"], "ready", result)
        self.assertEqual([name.split(" ")[0] for name, _ in self.calls],
                         [name.split(" ")[0] for name in (PRODUCT, SECOND, "bulgu-1", MIDDLE, FINAL)])
        self.assertEqual([(row["id"], row["spec"], row["durum"]) for row in read_json(self.repo, FINDINGS)],
                         [("bulgu-1", SECOND, "kapali")])

    def test_a_finding_that_names_no_job_is_sent_back_to_its_author_with_the_rule(self):
        self.install_plan()
        for spec in (FINAL, SPEC):  # The final audit finishes last, and a file is no job.
            write_json(self.repo, INTAKE, [{**self.finding(), "spec": spec}])
            code, printed = self.command("check", "--lifecycle")
            self.assertEqual(code, 1)
            self.assertRegex(printed, f"{INTAKE}: bulgu-1.*işin kimliği.*{PRODUCT}")


if __name__ == "__main__":
    import unittest
    unittest.main()
