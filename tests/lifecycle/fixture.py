import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import lifecycle as life
from install import run, NAMES
from hook_runtime import configured_checks
from test_scoped_rules import write_rule_fixture


class LifecycleFixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.root = base / "installed"
        self.root.mkdir()
        docs = base / "source" / "docs"
        docs.mkdir(parents=True)
        for name in NAMES:
            (docs / name).write_text("# " + name, encoding="utf-8")
        write_rule_fixture(docs)
        run("install", self.root, docs)
        self.repo = base / "project"
        self.repo.mkdir()
        for args in (("init",), ("config", "user.email", "test@example.invalid"),
                     ("config", "user.name", "Test")):
            self.git(*args)
        self.file = self.repo / "app.txt"
        self.file.write_text("v1")
        self.git("add", "app.txt")
        self.git("commit", "-m", "base")
        self.repo = self.repo.resolve()
        self.vault = base / "engineering-memory"
        self.vault.mkdir()
        (self.vault / ".engineering-memory.json").write_text('{"schema":1,"repository":"owner/engineering-memory"}')
        (self.vault / ".beyin-exclusions.json").write_text('{"excluded_components":["agents_block"]}')
        (self.vault / "beyin.py").write_text("# test double")
        self.note = self.vault / "knowledge/concepts/lesson.md"
        self.note.parent.mkdir(parents=True)
        self.note.write_text("initial")
        sync = patch.object(life.assurance, "synchronize", return_value={"status": "synced", "head": "synthetic"})
        sync.start()
        self.addCleanup(sync.stop)
        self.payload = {"cwd": str(self.repo), "session_id": "session", "prompt": "test"}
        self.p = life.session_path(self.root, self.repo, life.sha(b"claude\0session"))

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True)

    def event(self, event, **extra):
        return life.dispatch(self.root, "claude", event, dict(self.payload, **extra), self.vault)

    def start(self):
        life.enable(self.root, self.repo)
        with patch.object(life, "memory", return_value={"records": [{"source": "knowledge/concepts/lesson.md", "title": "lesson", "text": "prior result"}]}):
            out = self.event("UserPromptSubmit")
        self.assertIn(life.sha(b"knowledge/concepts/lesson.md"), json.dumps(out))
        self.assertNotIn("prior result", json.dumps(out))
        value = life.load(self.p)
        return self.p.stem.removeprefix("turn-") + "." + value["nonce"]

    def publication_fixture(self):
        from improvement import canonical
        plan = {"baseline":"b"*40}
        cid = life.sha(canonical(plan))
        area = life.campaign_area(self.root, self.repo)
        life.save(area / (cid + ".json"), {"schema":1,"plan":plan})
        folder = area / "runs" / cid
        folder.mkdir(parents=True)
        path = folder / "result.json"
        candidate = "c"*40
        life.save(path, {"campaign_id":cid,"plan_sha256":cid,
                         "status":"ready_for_independent_review","baseline":"b"*40,
                         "candidate":candidate,"evaluation":{"verdict":"candidate_for_independent_review"}})
        adopted = area / ("adopted-" + cid + ".json")
        life.save(adopted, {"campaign_id":cid,"baseline":"b"*40,"candidate":candidate,
                           "status":"adopted_locally","result_sha256":life.sha(path.read_bytes())})
        publication = {"schema":1,"campaign_id":cid,"baseline":"b"*40,"candidate":candidate,
                       "result_sha256":life.sha(path.read_bytes()),
                       "adoption_sha256":life.sha(adopted.read_bytes()),
                       "status":"published","published":True,"installed":False,
                       "ci":{"head_sha":candidate,"branch":"engineering-validation-"+candidate[:16],
                             "run_id":123,"jobs":["tests (ubuntu-latest)","tests (windows-latest)"]}}
        return cid, area / ("published-" + cid + ".json"), publication

    def fixture_git(self, repo, *args):
        """Prepare synthetic Git state without using production read-only operations."""
        return subprocess.run(["git", "-c", "core.fsmonitor=false", "-C", str(repo), *args],
                              cwd=repo, stdin=subprocess.DEVNULL, capture_output=True,
                              check=True, timeout=10).stdout

    def commit_existing_note(self, txt="Reusable fixture\n"):
        source = "knowledge/concepts/lesson.md"
        for keys in (("init",), ("config", "user.email", "test@example.invalid"),
                     ("config", "user.name", "Test"), ("config", "core.autocrlf", "true")):
            self.fixture_git(self.vault, *keys)
        self.note.write_bytes(txt.replace("\n", "\r\n").encode())
        self.fixture_git(self.vault, "add", "--", source)
        self.fixture_git(self.vault, "commit", "-m", "existing note")
        return {"source": source, "commit": life.assurance.head(self.vault)}
