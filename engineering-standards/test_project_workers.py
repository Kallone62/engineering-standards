"""Free lanes do ordinary Project Engine jobs; the main agent opens only after a rejection."""
from contextlib import redirect_stderr
from hashlib import sha256
from io import StringIO
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from unittest.mock import patch

import assurance
import goal
import goal_worker
import project
import project_runtime
import project_workers
from project_escalation import SETUP, choose_agent
from project_orchestrator import RECORD
from project_plan import SOURCES, decision_rows, queue_rows, registry
from project_review import needed
from project_runtime import load, snapshot
from test_project import PRODUCT, ProjectRun as Base
import workers

OWNED = "src/İş 0.py"
SECRET = (".env.production", "Prod.ENV", ".git-credentials", ".aws/credentials", "gcp-Credentials-2.json", "ayar/SECRETS.yaml",
          "token.json", "service_account_x.json", "service-account.json", "client_secret_1.json", "x-firebase-adminsdk-y.json",
          "ID_RSA", "id_ed25519", "ssl/site.pem", "site.KEY", "a.jks", "a.p12", "a.pfx", ".npmrc", ".pypirc", ".netrc",
          "worker/.dev.vars", "Ayarlar.yerel.json", "serviceAccountKey.json", "AuthKey.p8", "app/release.keystore", "a.ppk", "id_dsa",
          "id_ecdsa", "id_rsa_is", "id_ed25519.old", "terraform.tfstate", "terraform.tfstate.backup", "prod.tfvars", ".secrets",
          "k/secrets", "secret.json", "secret.YAML", "secret.yml", ".htpasswd", ".pgpass", "kubeconfig", ".yarnrc.yml",
          "credentials.yaml", "credentials.yml", "credentials.csv", "credentials.yml.enc", "secrets.toml", "secrets.prod.ini",
          ".secrets.toml", "deploy/Secrets/db.ts", "secrets.d/secrets/a.example.json", ".envs/yerel/django", ".env.d/a", ".kube/config",
          "ev/.docker/config.json", ".env.example.local", "www.example.com.key", "a.sample.pem",
          "secrets.properties", "secrets.xml", "secrets.sh", "secrets.conf", "secrets.plist", "secrets.yaml.bak", "secrets.json.old",
          "secrets.yaml~", "secret.txt", "credentials.xml", ".secrets.baseline", ".secret", "gcp-key-1.json", "is-key.json", "keys.json",
          "app-secrets.yaml", "my.secrets.json", "app_secrets.toml", "local.settings.json", "appsettings.json",
          "Web/appsettings.Development.json", "local.properties", "env.production", "env.local", "env.prod", "env.staging",
          ".env-files/web", "src/secrets/index.ts")
OPEN = (".env.example", "api/.env.sample", ".env.template", ".env.dist", "credentials/index.ts", "tokens.json", "keyboard.py",
        "src/environment.py", "secrets.py", "lib/secrets.ts", "docs/secrets.md", "credentials.py", "secrets.example.json",
        "secrets.sample.yaml", "credentials.template.json", "id_rsa.pub", "id_ed25519_is.pub", "docker/config.json", "secretary.json",
        " bosluk/a.txt", "secrets.test.tsx", "secret.go", "credentials.html", "env.d.ts", "gradle.properties", "monkey.json",
        "settings.json", "app-secrets.md")
MODEL = r'''
import json, pathlib, sys
def say(**event): print(json.dumps(event), flush=True)
if sys.argv[1] == "limit":
    say(type="error", error={"message": "HTTP 429"}); sys.exit()
say(type="step_start", part={})
assert not pathlib.Path(".env").exists() and pathlib.Path("ürün tercihleri.md").exists()
pathlib.Path("src").mkdir(exist_ok=True)
pathlib.Path("src/İş 0.py").write_text("taslak = 1\n", encoding="utf-8")
pathlib.Path("AGENTS.md").write_text("ele gecir", encoding="utf-8")
if sys.argv[1] == "secrets":
    for name in ("Secrets.json", "id_rsa"): pathlib.Path(name).write_text("modelin", encoding="utf-8")
record = pathlib.Path("is-kayitlari/Ürün özeti.md")
if sys.argv[1] == "good":
    record.parent.mkdir(exist_ok=True); record.write_text("Boş özeti ayrı ele aldım.", encoding="utf-8")
if sys.argv[1] != "silent":
    say(type="text", part={"text": "Son sözüm: test çalıştırmadım."})
say(type="step_finish", part={"reason": "stop"})
'''


class WorkerDrafts(Base):
    def setUp(self):
        super().setUp()
        self.git("init", "-q")
        self.script = self.root / "model.py"
        self.script.write_text(MODEL, encoding="utf-8")
        self.mode, self.tasks = "good", []
        patch.object(workers, "launch", self.launch).start()
        patch.object(workers, "read_lanes", return_value=(
            {"first_step_seconds": 20, "silent_seconds": 20, "idle_seconds": 60, "rest_seconds": 900,
             "longest_rest_seconds": 900}, [{"id": "hat", "adapter": "fcc", "model": "serbest"}])).start()

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True,
                              text=True, encoding="utf-8").stdout

    def launch(self, lane, prompt, scratch):
        self.tasks.append(prompt)
        return [sys.executable, str(self.script), self.mode], {**os.environ, "PYTHONUTF8": "1"}

    def plan(self, difficulty="orta", enabled=True, second=False):
        state = self.install_plan(second=second)
        rows = registry(self.repo)["sira"]
        rows[0]["zorluk"] = difficulty
        self.set_rows(rows)
        state["workers"] = enabled
        # The queue contract is fixed at setup; repeat it for the edited row.
        from project_runtime import contracts, store
        state["plan"] = contracts(self.repo, queue_rows(self.repo)[0])
        store(self.root, self.repo, state)
        (self.repo / ".env").write_text("GIZLI=1", encoding="utf-8")
        return state

    def seen(self, state, **kwargs):
        """Run the queue and record what the main agent was given for the first job."""
        found = []

        def attempt(root, repo, native, deadline):
            if native["spec"]["objective"] == PRODUCT:
                path = repo / OWNED
                native.setdefault("prompt_format", 4)
                found.append((path.read_text(encoding="utf-8") if path.exists() else None,
                              "The free model" in goal.prompt_for({**native, "attempt": "a"})))
            return self.attempt(root, repo, native, deadline)

        self.assertEqual(self.run_queue(state, attempt, **kwargs)["status"], "ready")
        return found

    def test_ordinary_job_is_drafted_then_finished_by_the_main_agent(self):
        state = self.plan(second=True)
        self.assertEqual(self.seen(state), [("taslak = 1\n", True)])
        self.assertEqual(len(self.tasks), 1)
        self.assertIn(OWNED, self.tasks[0])
        self.assertFalse((self.repo / "AGENTS.md").exists())
        drafts = list(snapshot(self.repo, load(self.root, self.repo))["isci_taslaklari"].values())
        self.assertEqual([(d["is"], d["durum"], d["alinmayan"]) for d in drafts], [(PRODUCT, "alindi", ["AGENTS.md"])])
        self.assertEqual(self.git("branch", "--list", "worker/*") + self.git("status", "--porcelain", "-uno"), "")
        self.assertEqual(len(self.git("worktree", "list").splitlines()), 1)

    def test_free_job_goes_to_the_gate_first_and_to_the_main_agent_after_a_rejection(self):
        state = self.plan()
        record = "is-kayitlari/Ürün özeti.md"
        turns = []

        def attempt(root, repo, native, deadline):
            if native["spec"]["objective"] != PRODUCT:
                return self.attempt(root, repo, native, deadline)
            free = goal_worker.first_turn(native)
            turns.append((free, native["model"]))
            if free:
                self.assertEqual(native["worker_job"], {"model": "serbest", "dosyalar": [OWNED, record], "kayit": record})
            return self.receipt(native, completed=not free)

        self.assertEqual(self.run_queue(state, attempt)["status"], "ready")
        self.assertEqual(turns, [(True, "gpt-6.2-sol"), (False, "gpt-6.2-sol")])
        self.assertIn(record, self.tasks[0])
        self.assertIn(RECORD, self.tasks[0])
        self.assertIn("Boş özeti ayrı ele aldım.", self.wake.call_args_list[0].args[2])

    def test_the_free_model_works_while_the_subscription_is_full_and_only_once(self):
        state = self.plan()
        with patch("project_runtime.wait_for_limit", return_value=(0, "limit dolu")):
            stopped = self.run_queue(state, self.attempt)
        self.assertEqual((stopped["status"], stopped["reason"]), ("paused", "limit dolu"))
        self.assertEqual((self.repo / OWNED).read_text(encoding="utf-8"), "taslak = 1\n")
        turns = []

        def attempt(root, repo, native, deadline):
            turns.append(goal_worker.first_turn(native))
            return self.attempt(root, repo, native, deadline)
        self.assertEqual(self.run_queue(load(self.root, self.repo), attempt)["status"], "ready")
        self.assertTrue(turns[0])
        self.assertEqual(len(self.tasks), 1)

    def test_the_record_is_always_the_free_models_own_words(self):
        for mode, words in (("report", "Son sözüm: test çalıştırmadım."), ("silent", None)):
            with self.subTest(mode):
                self.setUp()
                self.mode = mode
                state = self.plan()
                native = {"goal_id": "a" * 64, "history": []}
                project_workers.draft(self.root, self.repo, state, queue_rows(self.repo)[0][PRODUCT], native,
                                      time.monotonic() + 60, lambda *args: None)
                path = self.repo / "is-kayitlari/Ürün özeti.md"
                self.assertEqual(path.read_text(encoding="utf-8").strip() if path.exists() else None, words)
                self.assertEqual(goal_worker.first_turn(native), words is not None)
                self.assertIn(OWNED, native["worker_draft"])

    def test_hard_disabled_and_failed_drafts_go_straight_to_the_main_agent(self):
        for difficulty, enabled, mode, tried in (("zor", True, "good", 0), ("kolay", False, "good", 0),
                                                 ("kolay", True, "limit", 1)):
            with self.subTest(difficulty=difficulty, enabled=enabled, mode=mode):
                self.setUp()
                self.mode = mode
                self.assertEqual(self.seen(self.plan(difficulty, enabled)), [(None, False)])
                self.assertEqual(len(self.tasks), tried)

    def test_free_lanes_are_the_default_except_for_customers(self):
        listed = self.root / project_workers.CUSTOMERS
        cases = (("no list", None, None, 0), ("no customer", "", None, 1), ("other customer", "# not\nBaşka Firma\n", None, 1),
                 ("folder", self.repo.name.upper(), None, 0), ("decision", "ACME LTD", None, 0),
                 ("remote", "gizli-musteri", None, 0), ("owner said yes", "ACME LTD", True, 1),
                 ("owner said no", "", False, 0))
        state = self.plan()
        row = queue_rows(self.repo)[0][PRODUCT]
        path = self.repo / decision_rows(self.repo)[0]["path"]
        for name, text, choice, tried in cases:
            with self.subTest(name):
                state["workers"] = choice
                self.tasks.clear()
                listed.unlink(missing_ok=True)
                if text is not None:
                    listed.write_text(text + "\n", encoding="utf-8")
                path.write_text("Acme Ltd için site" if text == "ACME LTD" else "Kendi sitem", encoding="utf-8")
                if name == "remote":
                    self.git("remote", "add", "origin", "https://example.com/Gizli-Musteri/site.git")
                native = {"goal_id": sha256(name.encode()).hexdigest(), "history": []}
                project_workers.draft(self.root, self.repo, state, row, native, time.monotonic() + 60, lambda *args: None)
                self.assertEqual(len(self.tasks), tried)
                if name == "remote":
                    self.git("remote", "remove", "origin")

    def test_private_files_stay_out_of_the_copy_a_free_model_gets(self):
        for name in (*SECRET, *OPEN):
            self.write(name, "x")
        self.git("add", "-f", "ssl/site.pem", ".env.example", ".kube/config")  # Being tracked already does not let a private file through.
        copied = set(self.git("ls-tree", "-r", "-z", "--name-only", project_workers.capture_tree(self.repo)).split("\0"))
        self.assertEqual((copied & set(SECRET), set(OPEN) - copied), (set(), set()))
        # What is left out of the copy and what is not taken back are the same files.
        self.assertEqual([name for name in (*SECRET, *OPEN) if project_workers.is_private(name) == (name in copied)], [])

    def test_a_job_that_owns_a_private_file_is_left_whole_to_the_main_agent(self):
        self.mode, state = "secrets", self.plan()
        self.write("Secrets.json", "kullanıcının")
        row = {**queue_rows(self.repo)[0][PRODUCT], "sahiplik": [OWNED, "Secrets.json"]}
        native = {"goal_id": "a" * 64, "history": []}
        call = (self.root, self.repo, state, row, native, time.monotonic() + 60, lambda *args: None)
        project_workers.draft(*call)
        self.assertEqual((self.tasks, state["worker_drafts"]), ([], {}))
        # A draft that an older version had already begun is not taken either, not even its other files.
        state["worker_drafts"] = {"a" * 64: {"is": PRODUCT, "durum": "basladi", "onceki": {
            name: project_workers.digest(self.repo / name) for name in row["sahiplik"]}}}
        project_workers.draft(*call)
        self.assertEqual((state["worker_drafts"]["a" * 64]["durum"], native["worker_draft"], native["worker_job"]), ("olmadi", "", None))
        self.assertEqual((self.repo / "Secrets.json").read_text(encoding="utf-8"), "kullanıcının")
        self.assertFalse((self.repo / OWNED).exists())

    def test_a_private_file_outside_the_job_is_dropped(self):
        self.mode, state = "secrets", self.plan()
        project_workers.draft(self.root, self.repo, state, queue_rows(self.repo)[0][PRODUCT], {"goal_id": "a" * 64, "history": []},
                              time.monotonic() + 60, lambda *args: None)
        entry, = state["worker_drafts"].values()
        self.assertEqual((entry["durum"], entry["alinmayan"]), ("alindi", ["AGENTS.md", "Secrets.json", "id_rsa"]))
        self.assertFalse((self.repo / "id_rsa").exists())

    def test_a_screen_is_never_drafted_by_a_free_model(self):
        state, row = self.plan(), queue_rows(self.repo)[0][PRODUCT]
        for screen, tried in ((True, 0), (False, 1)):
            native = {"goal_id": str(tried) * 64, "history": []}
            project_workers.draft(self.root, self.repo, state, {**row, "ekran": screen}, native, time.monotonic() + 60,
                                  lambda *args: None)
            self.assertEqual((len(self.tasks), native["goal_id"] in state["worker_drafts"]), (tried, bool(tried)))

    def test_a_job_with_an_open_source_part_goes_to_a_free_model_that_sees_the_part(self):
        state = self.plan()
        row = {**queue_rows(self.repo)[0][PRODUCT], "ekran": False, "sahiplik": [OWNED], "kaynak": "https://github.com/a/b\n> toplam\nneden: x"}
        downloaded = SOURCES + "/b/toplam.js"
        (self.repo / downloaded).parent.mkdir(parents=True)
        (self.repo / downloaded).write_text("x", encoding="utf-8")
        row["kaynak"] += f"\ndosya: {downloaded}\ndosya: gizli.txt"  # Only what research brought in passes Git's ignore list.
        with patch.object(project_workers, "capture_tree", wraps=project_workers.capture_tree) as captured:
            project_workers.draft(self.root, self.repo, state, row, {"goal_id": "a" * 64, "history": []}, time.monotonic() + 60,
                                  lambda *args: None)
        self.assertEqual(captured.call_args.args[1], [downloaded])
        self.assertEqual(len(self.tasks), 1)
        self.assertIn("https://github.com/a/b\n> toplam\nneden: x", self.tasks[0])

    def test_a_draft_that_broke_off_halfway_still_counts_as_free_work(self):
        state, row = self.plan(), {**queue_rows(self.repo)[0][PRODUCT], "ekran": False, "hassas": False}
        row["sahiplik"] = [OWNED]
        copy, broken = shutil.copyfile, []

        def second_fails(source, target):
            if broken:
                raise PermissionError("kilitli")
            broken.append(target)
            return copy(source, target)
        for name, patched, reviewed in (("a", second_fails, True), ("b", PermissionError("kilitli"), False)):
            if name == "b":
                (self.repo / OWNED).unlink()
                state["worker_drafts"] = {}
            native = {"goal_id": name * 64, "history": []}
            with patch.object(project_workers.shutil, "copyfile", side_effect=patched):
                project_workers.draft(self.root, self.repo, state, row, native, time.monotonic() + 60, lambda *args: None)
            self.assertEqual(state["worker_drafts"][name * 64]["durum"], "olmadi")
            self.assertEqual((self.repo / OWNED).exists(), reviewed)
            self.assertIs(needed(state, PRODUCT, row), reviewed)

    def test_no_lane_works_past_the_main_agents_half(self):
        state = self.plan()
        native = {"goal_id": "a" * 64, "history": []}
        project_workers.draft(self.root, self.repo, state, queue_rows(self.repo)[0][PRODUCT], native,
                              time.monotonic() - 1, lambda *args: None)
        self.assertEqual((self.tasks, native["worker_draft"]), ([], ""))

    def test_a_file_changed_meanwhile_is_never_overwritten(self):
        state = self.plan()
        native = {"goal_id": "a" * 64, "history": []}
        row = queue_rows(self.repo)[0][PRODUCT]
        original = workers.start

        def start(*args, **kwargs):
            record = original(*args, **kwargs)
            self.write(OWNED, "kullanıcının")
            return record

        with patch.object(workers, "start", start):
            project_workers.draft(self.root, self.repo, state, row, native, time.monotonic() + 60, lambda *args: None)
        self.assertEqual((self.repo / OWNED).read_text(encoding="utf-8"), "kullanıcının")
        self.assertEqual(native["worker_draft"], "")

    def test_interrupted_draft_continues_the_same_run(self):
        state = self.plan()
        native = {"goal_id": "a" * 64, "history": []}
        row = queue_rows(self.repo)[0][PRODUCT]
        call = (self.root, self.repo, state, row, native, time.monotonic() + 60, lambda *args: None)
        with patch.object(workers, "attempt", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            project_workers.draft(*call)
        project_workers.draft(*call)
        entry, = state["worker_drafts"].values()
        self.assertEqual([item["outcome"] for item in entry["denemeler"]], ["interrupted", "done"])
        self.assertEqual(entry["durum"], "alindi")

    def test_stuck_job_goes_to_the_strong_model_then_to_a_new_plan_then_to_the_owner(self):
        state = self.plan(enabled=False)
        seen = []

        def attempt(root, repo, native, deadline):
            setup = "Takılan işi yeniden planla" in native["spec"]["objective"]
            seen.append(("plan" if setup else native["spec"]["objective"], native["model"]))
            return self.receipt(native, completed=setup)

        with patch.object(project_runtime, "approve_product"):
            result = self.run_queue(state, attempt)
        self.assertEqual(result["status"], "stalled")
        order = [item for index, item in enumerate(seen) if index == 0 or item != seen[index - 1]]
        weak, strong = (PRODUCT, "gpt-6.2-sol"), (PRODUCT, "gpt-6.3-astra")
        self.assertEqual(order, [weak, strong, ("plan", "gpt-6.3-astra"), weak, strong])

    def test_a_new_plan_that_works_finishes_the_product(self):
        state = self.plan("zor", enabled=False)
        plans, said = [], "ürün testi: exit 1 " + "ayrıntı " * 200 + "sonu"

        def attempt(root, repo, native, deadline):
            objective = native["spec"]["objective"]
            if "Takılan işi yeniden planla" in objective:
                plans.append(objective)
            if objective == PRODUCT and not plans:
                return {**self.receipt(native, completed=False), "status": "unverified", "failures": [said],
                        "failed_checks": [{"check_id": "a", "output_sha256": "b", "message": said}]}
            return self.receipt(native)

        with patch.object(project_runtime, "approve_product"):
            self.assertEqual(self.run_queue(state, attempt)["status"], "ready")
        self.assertEqual(len(plans), 1)
        self.assertIn(PRODUCT, plans[0])
        self.assertIn(said, plans[0])

    def test_one_orchestrator_gives_jobs_to_agents_of_any_tool(self):
        opus, fable, astra = ("claude", "opus"), ("claude", "fable"), ("codex", "gpt-6.3-astra")
        sol, sonnet = ("codex", "gpt-6.2-sol"), ("claude", "sonnet")
        cases = (("opus", {"zorluk": "zor"}, opus, astra), ("fable", {"zorluk": "zor", "yapan": "opus"}, fable, opus),
                 ("astra", {"zorluk": "orta"}, astra, sol), ("opus", {"zorluk": "kolay", "yapan": "sonnet"}, opus, sonnet))
        for name, row, planner, worker in cases:
            with self.subTest(orchestrator=name, row=row):
                state = {"orchestrator": name, "jobs": {}}
                self.assertEqual(choose_agent(state, SETUP, {}, planner[0]), planner)
                self.assertEqual(choose_agent(state, "is", row, planner[0]), worker)
        for harness, expected in (("codex", sol), ("claude", sonnet), ("antigravity", ("antigravity", None))):
            self.assertEqual(choose_agent({"jobs": {}}, "is", {"zorluk": "orta", "yapan": "opus"}, harness), expected)

    def test_mixed_project_runs_each_job_with_its_own_tool(self):
        state = self.plan("orta", enabled=False, second=True)
        state["orchestrator"] = "opus"
        seen = {}

        def attempt(root, repo, native, deadline):
            objective = native["spec"]["objective"]
            planning = "Takılan işi yeniden planla" in objective
            seen.setdefault("plan" if planning else objective, []).append((native["harness"], native["model"]))
            return self.receipt(native, completed=objective != PRODUCT or "plan" in seen)

        with patch.object(project_runtime, "approve_product"):
            self.assertEqual(self.run_queue(state, attempt)["status"], "ready")
        self.assertEqual(set(seen["plan"]), {("claude", "opus")})
        self.assertEqual(list(dict.fromkeys(seen[PRODUCT])), [("codex", "gpt-6.2-sol"), ("codex", "gpt-6.3-astra")])

    def test_hard_job_needs_a_strong_agent(self):
        self.plan("zor")
        rows = registry(self.repo)["sira"]
        for name in ("sol", "bilinmeyen"):
            rows[0]["yapan"] = name
            self.set_rows(rows)
            with self.subTest(name=name), self.assertRaises(ValueError):
                queue_rows(self.repo)

    def test_owner_chooses_the_orchestrator_or_one_tool(self):
        parse = project.parser().parse_args
        self.assertEqual(parse(["run", "--minutes", "1", "--orchestrator", "fable"]).orchestrator, "fable")
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            parse(["run", "--minutes", "1", "--orchestrator", "opus", "--harness", "codex"])

    def test_chosen_model_reaches_every_harness(self):
        for harness in goal.HARNESSES:
            with self.subTest(harness=harness):
                argv = goal.native_argv(harness, "native", "secilen")
                self.assertEqual(argv[argv.index("--model") + 1], "secilen")
                self.assertNotIn("--model", goal.native_argv(harness, "native"))

    def test_second_project_waits_for_the_shared_memory(self):
        code = ("import sys, time\nfrom pathlib import Path\nimport assurance\n"
                "with assurance.lock(Path(sys.argv[1])):\n    print('held', flush=True)\n    time.sleep(1)\n"
                "    Path(sys.argv[2]).touch()")
        finished = self.root / "ilk proje bitti"
        with subprocess.Popen([sys.executable, "-B", "-c", code, str(self.repo), str(finished)],
                              stdout=subprocess.PIPE, cwd=Path(assurance.__file__).parent) as first:
            self.assertEqual(first.stdout.readline().strip(), b"held")
            with assurance.lock(self.repo):
                self.assertTrue(finished.exists())

    def test_unknown_difficulty_is_rejected(self):
        self.plan()
        rows = registry(self.repo)["sira"]
        rows[0]["zorluk"] = "basit"
        self.set_rows(rows)
        with self.assertRaisesRegex(ValueError, "zorluk"):
            queue_rows(self.repo)


# The inherited queue tests already run in test_project.
for name in dir(Base):
    if name.startswith("test_"):
        setattr(WorkerDrafts, name, None)
del Base
