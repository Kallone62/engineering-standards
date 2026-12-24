"""A free model's job passes the same turn, checks and reviewer without a native session."""
import json
import os
import subprocess
import sys
from unittest.mock import patch

import goal
import goal_worker
import lifecycle as life
from project_modules import LIMIT, measure
from tests.lifecycle.fixture import LifecycleFixture

RECORD = "is-kayitlari/is.md"


class WorkerJob(LifecycleFixture):
    def prepare(self, content):
        reviewer = self.root / "reviewer.py"
        reviewer.write_text(
            "import sys,json,hashlib,pathlib\n"
            "raw=sys.stdin.buffer.read(); req=json.loads(raw)\n"
            "assert 'Dosyayi v2 yaptim' in req['experience'] and 'serbest' in req['experience']\n"
            "ok=(pathlib.Path(req['project'])/'app.txt').read_text()!='bozuk'\n"
            "print(json.dumps({'request_sha256':hashlib.sha256(raw).hexdigest(),'verdict':'pass',"
            "'evidence':{name:'fixture' for name in req['required']},"
            "'goal_results':{'whole':{'status':'pass' if ok else 'fail','evidence':'app.txt'}}}))\n", encoding="utf-8")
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
        state = goal.create(self.root, self.repo, {"objective": "v2 yaz", "constraints": ["Alanı koru"],
                            "acceptance_criteria": {"whole": "app.txt v2"}}, 5, "codex", sys.executable)
        self.file.write_text(content, encoding="utf-8")
        (self.repo / RECORD).parent.mkdir()
        (self.repo / RECORD).write_text("Dosyayi v2 yaptim.", encoding="utf-8")
        state["worker_job"] = {"model": "serbest", "dosyalar": ["app.txt", RECORD], "kayit": RECORD}
        return state

    def run_goal(self, state, native):
        """Run the free turn in this process; anything else is the paid agent."""
        real = subprocess.run

        def launch(argv, **kwargs):
            if argv[:2] == [sys.executable, "exec"]:
                native.append(argv)
                raise PermissionError("paid agent")
            if str(goal_worker.__file__) not in argv:
                return real(argv, **kwargs)
            with patch.dict(os.environ, kwargs["env"]), patch.object(life, "memory", return_value={"records": []}), \
                    patch.object(life, "vault_path", return_value=self.vault):
                goal_worker.close(self.root, argv[-2], json.loads(argv[-1]), kwargs["input"].decode("utf-8"), self.repo)
            return subprocess.CompletedProcess(argv, 0)

        with patch.object(goal.session_watch, "run", side_effect=launch), patch.object(goal.time, "sleep"), \
                patch.object(goal, "native_path", return_value=sys.executable):
            return goal.run(self.root, self.repo, state)

    def test_good_job_completes_without_a_paid_session(self):
        native = []
        state = self.run_goal(self.prepare("v2"), native)
        self.assertEqual((state["status"], native), ("completed", []), state.get("reason"))
        self.assertEqual([row["worker"] for row in state["history"]], ["serbest"])

    def test_a_long_record_does_not_open_a_paid_session(self):
        state, native = self.prepare("v2"), []
        state["desk"] = {"kayit": RECORD}
        (self.repo / RECORD).write_text("Dosyayi v2 yaptim." + "x" * 9000, encoding="utf-8")
        state = self.run_goal(state, native)
        self.assertEqual((state["status"], native), ("completed", []), state.get("reason"))

    def test_a_free_models_long_file_brings_in_the_paid_agent(self):
        state, native = self.prepare("v2"), []
        state.update(measure(self.repo))
        (self.repo / "uzun.py").write_text("x\n" * (LIMIT + 1), encoding="utf-8")
        state = self.run_goal(state, native)
        self.assertEqual((len(native), [row["status"] for row in state["history"]]), (1, ["unverified"]))
        self.assertIn(f"uzun.py {LIMIT + 1} satır", str(state["history"][0]["failures"]))

    def oversized(self, sizes):
        """The paid agent leaves the long file at these sizes, and rewrites its own record every time."""
        state, turns, real = self.prepare("v2"), [], subprocess.run
        job = state.pop("worker_job")
        state.update(measure(self.repo), desk={"yazabilir": ["app.txt", "uzun.py", RECORD]})

        def launch(argv, **kwargs):
            if argv[:2] != [sys.executable, "exec"]:
                return real(argv, **kwargs)
            (self.repo / "uzun.py").write_text("x\n" * sizes[len(turns)], encoding="utf-8")
            turns.append(argv)
            (self.repo / RECORD).write_text(f"Dosyayi v2 yaptim. Tur {len(turns)}", encoding="utf-8")
            with patch.dict(os.environ, kwargs["env"]), patch.object(life, "memory", return_value={"records": []}), \
                    patch.object(life, "vault_path", return_value=self.vault):
                goal_worker.close(self.root, "codex", job, kwargs["input"].decode("utf-8"), self.repo)
            return subprocess.CompletedProcess(argv, 0)

        with patch.object(goal.session_watch, "run", side_effect=launch), patch.object(goal.time, "sleep"), \
                patch.object(goal, "native_path", return_value=sys.executable):
            return goal.run(self.root, self.repo, state), len(turns)

    def test_the_same_long_file_three_turns_in_a_row_is_a_stall(self):
        state, turns = self.oversized([900] * 5)
        self.assertEqual((state["status"], turns), ("stalled", 3))
        self.assertIn("uzun.py 900 satır, sınırı 500", state["reason"])  # What the next planner reads.

    def test_a_long_file_that_only_moves_by_a_line_is_a_stall(self):
        state, turns = self.oversized([900, 901, 900, 901, 900])
        self.assertEqual((state["status"], turns), ("stalled", 3))

    def test_a_long_file_that_keeps_shrinking_is_no_stall(self):
        state, turns = self.oversized([900, 900, 800, 700, 701, 699, LIMIT])
        self.assertEqual((state["status"], turns), ("completed", 7), state.get("reason"))

    def test_older_unreviewed_notes_do_not_hold_a_finished_job(self):
        """Another session's leftover note is preserved; one that appears during the turn still counts."""
        for during, expected in ((False, "completed"), (True, "unverified")):
            with self.subTest(during=during):
                self.setUp()
                state, native, calls = self.prepare("v2"), [], []

                def synchronize(vault, approved=None):
                    calls.append(approved)
                    if during and approved is not None:
                        self.note.with_name("new.md").write_text("new", encoding="utf-8")
                    return {"status": "pending", "head": "x", "untracked_notes_only": True, "reason": "left"}

                with patch.object(life.assurance, "synchronize", side_effect=synchronize):
                    state = self.run_goal(state, native)
                self.assertEqual(calls, [None, {}])
                self.assertEqual(([row["status"] for row in state["history"]], len(native)), ([expected], int(during)))

    def test_failed_check_and_rejected_review_bring_in_the_paid_agent(self):
        for content in ("kirmizi", "bozuk"):
            with self.subTest(content):
                self.setUp()
                native = []
                state = self.run_goal(self.prepare(content), native)
                self.assertEqual((len(native), len(state["history"])), (1, 1), state.get("reason"))
                self.assertNotIn("completed", [row["status"] for row in state["history"]])

    def test_a_finished_background_command_does_not_replace_the_managed_turn(self):
        state = self.prepare("v2")
        state.update(status="running", attempt="a" * 64)
        goal.store(self.root, self.repo, state)
        session = {**self.payload, "session_id": "managed"}
        with patch.dict(os.environ, {goal.ENV: goal.GOAL_SESSION_SCOPE + state["attempt"]}), \
                patch.object(life, "memory", return_value={"records": []}):
            life.dispatch(self.root, "codex", "UserPromptSubmit",
                          {**session, "prompt": goal.prompt_for(state)}, self.vault)
            path, = (p for p in life.state_dir(self.root).glob("turn-*.json"))
            before = life.load(path)
            self.assertIn("goal_binding", before)
            answer = life.dispatch(self.root, "codex", "UserPromptSubmit", {
                **session, "prompt": "<task-notification>\n<status>completed</status>\n</task-notification>"}, self.vault)
        self.assertEqual((answer, life.load(path)), ({}, before))

    def test_missing_record_closes_the_gate_instead_of_interrupting(self):
        state = self.prepare("v2")
        (self.repo / RECORD).unlink()
        native = []
        state = self.run_goal(state, native)
        self.assertEqual((len(native), [row["status"] for row in state["history"]]), (1, ["unverified"]))


del LifecycleFixture
