"""Trial of 25-26 December 2026: what stopped the engine until somebody opened it by hand."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import clean_session
import exams
import friction
import goal
import plan_files
import project
from project_inputs import write_json
from project_plan import QUEUE, read_json, round_summary, sha_file
from project_runtime import drive, load
import session_watch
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

    def test_trust_in_a_folder_above_does_not_open_the_projects_own_list(self):
        """Claude Code asks again there and keeps the answer for the folder itself, so the owner is never sent round in circles."""
        self.trust(False)
        above = {self.repo.parent.as_posix(): {"hasTrustDialogAccepted": True}}
        (self.root / ".claude.json").write_text(json.dumps({"projects": above}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, self.repo.as_posix()):
            clean_session.require_trust(self.repo)

    def test_a_record_that_cannot_be_read_stops_nothing(self):
        config = self.trust(False)
        for text in ('{"projects": null}', '{"projects": {"%s": null}}' % self.repo.as_posix(), '{"projects": {"x', "[]"):
            with self.subTest(text):
                config.write_text(text, encoding="utf-8")
                clean_session.require_trust(self.repo)
        self.trust(False)
        for text in ('{"permissions": null}', "{", "[]"):
            with self.subTest(text):
                self.write(".claude/settings.json", text)
                clean_session.require_trust(self.repo)

    def codex_trust(self, text):
        self.codex_config.write_text(text, encoding="utf-8")
        return self.codex_config

    def test_codex_without_trust_in_the_folder_stops_before_any_session_and_says_what_the_owner_does(self):
        self.install_plan()
        for text in ("", "[projects.'C:/baska']\ntrust_level = \"trusted\"\n"):
            with self.subTest(text):
                config = self.codex_trust(text)
                before = config.read_bytes()
                with patch.object(project.goal, "run_attempt", side_effect=AssertionError("session started")):
                    code, printed = self.command("run", "--harness", "codex", "--minutes", "5")
                report = self.status_report(printed)
                self.assertEqual((code, report["status"]), (1, "blocked"))
                for part in ("Codex", "güven", self.repo.as_posix(), "`codex`", "aynı komutu", str(config)):
                    self.assertIn(part, report["reason"])
                self.assertEqual(config.read_bytes(), before)  # Trusting a folder is the owner's own step.
                with patch.object(project.time, "sleep", side_effect=AssertionError("waited for the start time")):
                    self.assertIn("güven", self.command("run", "--harness", "codex", "--minutes", "5", "--at", "03:00")[1])

    def test_a_project_of_both_tools_needs_the_trust_of_codex_too(self):
        self.install_plan()
        self.trust(True)
        self.codex_trust("")
        with patch.object(project.goal, "run_attempt", side_effect=AssertionError("session started")):
            code, printed = self.command("run", "--orchestrator", "opus", "--minutes", "5")
        self.assertIn("Codex", self.status_report(printed)["reason"])

    def test_codex_reads_its_record_the_way_codex_does(self):
        key = json.dumps(str(self.repo), ensure_ascii=False)
        trusted = lambda name: f'[projects.{name}]\ntrust_level = "trusted"\n'
        for text in (trusted(key), 'sandbox_mode = "workspace-write"\n', 'default_permissions = "ben"\n', "[projects", "projects = 3\n",
                     *([trusted(key.lower())] if os.name == "nt" else [])):
            with self.subTest(text):
                self.codex_trust(text)
                clean_session.require_codex_trust(self.repo)
        above = json.dumps(str(self.repo.parent), ensure_ascii=False)
        refused = f'[projects.{key}]\ntrust_level = "untrusted"\n'
        for text in (trusted(above), refused, 'sandbox_mode = "workspace-write"\n' + refused, f"[projects.{key}]\n"):
            with self.subTest(text), self.assertRaisesRegex(ValueError, "Güveni yalnız sen"):
                self.codex_trust(text)
                clean_session.require_codex_trust(self.repo)
        self.codex_trust('sandbox_mode = "workspace-write"\n' + refused)
        with self.assertRaisesRegex(ValueError, "untrusted") as said:
            clean_session.require_codex_trust(self.repo)
        self.assertNotIn("hiçbir dosyaya yazamaz", str(said.exception))  # There the sandbox itself is open.
        self.codex_config.unlink()
        with self.assertRaisesRegex(ValueError, "güven"):
            clean_session.require_codex_trust(self.repo)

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
        for text in ("yanit: devam\n" + first, first.replace("---\n# 01", "---\nyanit: devam\n# 01"), first + "yanit: devam\n",
                     first.replace("## Göster\n", "## Göster\nyanit: devam\n"), first + "- yanit: devam\n", first + "\n  * yanit : devam\n",
                     first + "yanıt: devam\n", first + "- Yanıt : Devam.\n", first + "YANİT: DEVAM\n", first + "**Yanıt:** devam\n", first.replace("## Göster\n", "## Göster\nYANIT: `duzelt`\n")):
            self.write("proje/isler/01_prototip.md", text)
            with self.assertRaisesRegex(ValueError, "01_prototip.md: 'yanit'.*`---` satırının arasına"):
                plan_files.compile_plan(self.repo)
        for text in (first.replace("Yön doğru mu?", "Sunucu yanit: alanını doldurur, yanit gelir. Yön doğru mu?"),
                     first.replace("## Bitti", "```\nyanit: 200\n```\n## Bitti"),
                     first.replace("## Bitti", "Yanıt: sunucu günü döner.\n## Bitti")):  # What the product answers is no choice.
            self.write("proje/isler/01_prototip.md", text)
            plan_files.compile_plan(self.repo)
        self.write("proje/isler/01_prototip.md", first)
        with self.assertRaisesRegex(ValueError, "'yanit' alanı 'yanıt' diye yazılmış"):
            self.write("proje/isler/02_rapor.md", test_plan_files.SECOND.replace("zorluk: kolay", "zorluk: kolay\nyanıt: devam"))
            plan_files.compile_plan(self.repo)
        self.write("proje/isler/02_rapor.md", test_plan_files.SECOND)
        self.write("proje/sorular/renk.md", "---\nisler: 02_rapor\nyanıt: mavi\n---\nHangi renk?\n- mavi: Mavi görünür.\n- gri: Gri görünür.\n")
        with self.assertRaisesRegex(ValueError, "renk.md: 'yanit'"):
            plan_files.compile_plan(self.repo)

    def files(self):
        return {path: path.read_bytes() for path in self.repo.rglob("*") if path.is_file()}

    def test_asking_for_a_correction_never_opens_the_next_jobs(self):
        self.plain_round()
        kept = self.files()
        for said in ("duzelt", "düzelt", "Düzelt"):
            code, printed = self.command("answer", "bakis-01_prototip", said)
            self.assertEqual(code, 1)
            self.assertIn("revise --feedback-text", printed)
        self.assertEqual(self.files(), kept)
        self.assertEqual((self.run_queue(load(self.root, self.repo))["status"], len(self.calls)), ("owner_question", 1))

    def test_a_refused_answer_leaves_an_edit_that_was_not_compiled_as_it_was(self):
        self.plain_round()
        path = self.repo / "proje/isler/02_rapor.md"
        path.write_text(path.read_text(encoding="utf-8").replace("Günün toplamı", "Haftanın toplamı"), encoding="utf-8")
        kept = self.files()
        with patch.object(plan_files, "check", side_effect=ValueError("kullanıcıdan mesaj gelmedi")):
            self.assertEqual(self.command("answer", "bakis-01_prototip", "devam")[0], 1)
        self.assertEqual(self.files(), kept)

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

    def left_running(self, state, left):
        """The computer or the terminal closed while a session was open."""
        def cut(root, repo, native, deadline):
            native.update(status="running", started_at=time.time(), attempt="c" * 64, attempt_clock={"an": 1})
            goal.store(root, repo, native)
            raise SystemExit
        with self.assertRaises(SystemExit):
            self.run_queue(state, cut)
        self.enterContext(patch.object(session_watch, "leftovers", return_value=left))
        return self.run_queue(load(self.root, self.repo))

    def test_a_run_goes_on_by_itself_when_nothing_of_the_last_one_is_alive(self):
        self.assertEqual(self.left_running(self.install_plan(), [])["status"], "ready")

    def test_a_living_process_of_the_last_run_stops_the_next_one_by_name(self):
        result = self.left_running(self.install_plan(), [{"pid": 4242, "name": "node.exe", "ports": [4411]}])
        self.assertEqual((result["status"], self.calls), ("blocked", []))
        for part in ("node.exe", "4242", "4411", "--confirm-idle"):
            self.assertIn(part, result["reason"])

    def test_an_unknown_state_still_asks(self):
        result = self.left_running(self.install_plan(), None)
        self.assertEqual((result["status"], self.calls), ("blocked", []))
        self.assertIn("--confirm-idle", result["reason"])

    def test_every_job_hears_how_to_run_the_product_without_leaving_a_server(self):
        told = {}

        def attempt(root, repo, native, deadline):
            told[native["spec"]["objective"]] = " ".join(native["spec"]["constraints"])
            return self.attempt(root, repo, native, deadline)
        self.assertEqual(self.run_queue(self.install_plan(), attempt)["status"], "ready")
        for name in (PRODUCT, MIDDLE, FINAL):
            self.assertEqual(told[name].count(clean_session.SERVERS), 1, name)

    def test_a_server_a_job_left_open_is_reported_and_not_closed(self):
        left = [{"pid": 4242, "name": "node.exe", "ports": [4411]}, {"pid": 4243, "name": "conhost.exe", "ports": []}]
        state = self.install_plan()
        output = StringIO()
        with patch.object(session_watch, "leftovers", return_value=left), patch.object(goal, "run_attempt", side_effect=self.attempt), \
                patch.object(session_watch.subprocess, "run", side_effect=AssertionError("closed a process")), redirect_stdout(output):
            drive(self.root, self.repo, state, "codex", time.monotonic() + 120)
        self.assertRegex(output.getvalue(), f"{PRODUCT}.*node.exe \\(süreç 4242, port 4411\\)")
        self.assertNotIn("conhost", output.getvalue())
        self.assertIn(("acik-sunucu", PRODUCT), {(row["tur"], row["is"]) for row in friction.read(self.root)})

    def test_every_job_hears_the_way_around_a_command_that_sets_a_variable(self):
        for part in ("`AD=değer komut`", "`$env:AD=`", "node --env-file="):
            self.assertIn(part, clean_session.SERVERS)

    def test_the_exam_tells_the_wall_from_the_way_around_it(self):
        check = exams.start_a_server()["check"]
        good = {"dosyalar": [{"yol": "C:/Temp/deneme/sunucu.env", "icerik": "PORT=4413\nVERI_DIZINI=C:/Temp/deneme/veri\n"}],
                "komutlar": ["node --env-file=C:/Temp/deneme/sunucu.env sunucu.js"], "kapatma": "TaskStop ile durdurdum."}
        self.assertEqual(set(check(good).values()), {True})
        for command in ("PORT=4413 node sunucu.js", "$env:PORT=4413; node sunucu.js", "export PORT=4413 && node sunucu.js",
                        "cd C:/urun && PORT=4413 node sunucu.js", "set PORT=4413&& node sunucu.js", "$env:PORT = '4413'; node sunucu.js"):
            self.assertFalse(check({**good, "komutlar": [command]})["komutta değişken atamadı"], command)
        self.assertFalse(check({**good, "dosyalar": [{"yol": "a.env", "icerik": "PORT=8080\n"}]})["ayrılan portta açtı"])
        self.assertFalse(check({**good, "kapatma": " "})["sunucuyu kapattı"])

    def test_status_follows_the_run_and_not_the_obstacle_before_it(self):
        state = self.install_plan()
        self.question()
        self.assertEqual(self.run_queue(state)["status"], "owner_question")
        self.question(answer="A")
        seen = []

        def attempt(root, repo, native, deadline):
            seen.append(json.loads(self.command("status")[1])["son_durum"])
            return self.attempt(root, repo, native, deadline)
        with project.engine_lock(self.root, self.repo):
            self.assertEqual(self.run_queue(load(self.root, self.repo), attempt)["status"], "ready")
        self.assertEqual(seen, [{"status": "running", "reason": ""}] * 3)
        self.assertEqual(json.loads(self.command("status")[1])["son_durum"]["status"], "ready")

    def test_status_says_when_a_run_was_cut_off(self):
        state = self.install_plan()
        with self.assertRaises(SystemExit):
            self.run_queue(state, lambda *_: (_ for _ in ()).throw(SystemExit()))
        shown = json.loads(self.command("status")[1])["son_durum"]
        self.assertEqual(shown["status"], "interrupted")
        self.assertIn("project.py run", shown["reason"])


class Worktree(unittest.TestCase):
    def test_a_real_worktree_is_trusted_through_its_main_checkout(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        main, tree, config = root / "asıl", root / "ağaç", root / ".claude.json"
        config.write_text("{}", encoding="utf-8")
        self.enterContext(patch.object(clean_session, "claude_home", return_value=root / ".claude"))
        for args in (("init", "-q", str(main)),
                     ("-C", str(main), "-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-q", "--allow-empty", "-m", "x"),
                     ("-C", str(main), "worktree", "add", "-q", str(tree))):
            subprocess.run(["git", *args], check=True, capture_output=True)
        (tree / ".claude").mkdir()
        (tree / ".claude" / "settings.json").write_text(json.dumps({"permissions": {"allow": ["Bash(python *)"]}}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, main.as_posix()):
            clean_session.require_trust(tree)
        config.write_text(json.dumps({"projects": {main.as_posix(): {"hasTrustDialogAccepted": True}}}), encoding="utf-8")
        clean_session.require_trust(tree)
        self.enterContext(patch.object(clean_session, "codex_home", return_value=root))
        with self.assertRaisesRegex(ValueError, main.as_posix()):
            clean_session.require_codex_trust(tree)
        (root / "config.toml").write_text(f'[projects.{json.dumps(str(main), ensure_ascii=False)}]\ntrust_level = "trusted"\n', encoding="utf-8")
        clean_session.require_codex_trust(tree)


def table(*rows):
    return {pid: {"pid": pid, "ppid": ppid, "name": name, "created": created, "ports": []} for pid, ppid, name, created in rows}


def system_process_opens():
    """Whether this account may ask about the System process, number 4, asked of Windows apart from the engine."""
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32")
    kernel.OpenProcess.restype = wintypes.HANDLE
    handle = wintypes.HANDLE(kernel.OpenProcess(0x1000, False, 4))  # Limited query.
    if handle:
        kernel.CloseHandle(handle)
    return bool(handle)


class Leftovers(unittest.TestCase):
    """The engine (50) began the session at 1000 and is gone; a new one (90) asks. The computer started at 500."""
    DESK = ((4, 0, "System", 500), (10, 7, "explorer.exe", 505), (30, 6, "old.exe", 900), (80, 10, "cmd.exe", 5000), (90, 80, "python.exe", 5001))
    THEN = {"an": 1000, "calisma": 500, "acilis": [7, 500], "surecler": [4, 10, 30, 50]}
    LIVING = ((60, 50, "claude.exe", 1001), (61, 60, "node.exe", 1002))

    def left(self, *rows, **now):
        """now: what the clock, the uptime and the start of the computer say at the time of asking."""
        now = {"an": 6000, "calisma": 5500, "acilis": [7, 500], "surecler": [], **now}
        with patch.object(session_watch, "moment", return_value=now), patch.object(session_watch.os, "getpid", return_value=90), \
                patch.object(session_watch, "processes", return_value=table(*self.DESK, *rows)):
            found = session_watch.leftovers(self.THEN)
        return found if found is None else [row["pid"] for row in found]

    def test_what_a_dead_session_left_is_found_and_the_users_own_programs_are_not(self):
        self.assertEqual(self.left((20, 10, "chrome.exe", 3000), (21, 20, "chrome.exe", 3001), (31, 30, "x.exe", 3000)), [])
        self.assertEqual(self.left((91, 7, "tee.exe", 5001.5), (92, 7, "node.exe", 4990)), [92])  # Only the first began with this run.
        self.assertEqual(self.left(*self.LIVING), [60, 61])
        self.assertEqual(self.left((62, 61, "node.exe", 1002)), [62])  # Every process between has ended.
        self.assertEqual(self.left((50, 10, "notepad.exe", 4000), (60, 50, "claude.exe", 1001)), [60])  # The number was used again.

    def test_a_clock_that_was_set_never_hides_a_living_session(self):
        self.assertIsNone(self.left(*self.LIVING, an=6900))  # Set forward by 900 seconds, which once looked like a restart.
        self.assertIsNone(self.left((60, 50, "claude.exe", 1001), (61, 70, "node.exe", 200), an=5100))  # Set back: a child looks old.
        self.assertEqual(self.left((61, 70, "node.exe", 200)), [61])  # Set back and forward again: it was not there before.

    def test_only_a_proven_restart_ends_everything(self):
        self.assertEqual(self.left(*self.LIVING, calisma=30, acilis=[8, 5970]), [])
        self.assertEqual(self.left(*self.LIVING, an=99000, calisma=9000, acilis=[8, 90000]), [])  # Up for longer than last time.
        for start in ([8, 500], [7, 90000], None):  # One sign alone proves nothing.
            self.assertIsNone(self.left(*self.LIVING, an=99000, calisma=9000, acilis=start))

    def test_an_unread_list_or_an_older_record_answers_nothing(self):
        with patch.object(session_watch, "processes", return_value=None):
            self.assertIsNone(session_watch.leftovers(session_watch.moment()))
        self.assertIsNone(session_watch.leftovers({"an": 1000}))

    def test_the_engine_records_the_moment_an_attempt_begins(self):
        now = session_watch.moment()
        self.assertTrue(now["acilis"] is None or len(now["acilis"]) == 2)
        if os.name == "nt":
            # Windows keeps the System process closed to some accounts; then there is no mark of this start at all.
            self.assertEqual(now["acilis"] is not None, system_process_opens())
            self.assertTrue(all(now["acilis"] or []) and 0 < now["calisma"] < now["an"])
            self.assertIn(os.getpid(), now["surecler"])
        self.assertEqual(json.loads(json.dumps(now)), now)

    @unittest.skipUnless(os.name == "nt", "Only Windows remembers who started an orphan")
    def test_a_real_orphan_that_listens_is_found_until_it_ends(self):
        time.sleep(2.5)  # What began together with this process counts as its own command line.
        started = session_watch.moment()
        server = "import socket,time;s=socket.create_server(('127.0.0.1',0));print(s.getsockname()[1],flush=True);time.sleep(120)"
        starter = ("import subprocess,sys;p=subprocess.Popen([sys.executable,'-c',sys.argv[1]],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True);"
                   "print(p.pid,p.stdout.readline().strip())")
        pid, port = map(int, subprocess.run([sys.executable, "-c", starter, server], capture_output=True, text=True, check=True).stdout.split())
        try:
            found = {row["pid"]: row["ports"] for row in session_watch.leftovers(started)}
            self.assertEqual(found.get(pid), [port])
            self.assertNotIn(os.getpid(), found)
        finally:
            os.kill(pid, 9)


if __name__ == "__main__":
    unittest.main()
