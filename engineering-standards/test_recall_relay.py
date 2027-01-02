"""The memory search of a sandboxed session, with real processes on both sides."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import lifecycle as life
from lifecycle import cli, storage
import recall_relay

HERE = Path(__file__).resolve().parent
# Stands for the engine and its index: a session with DENIED set sees what Codex's sandbox shows it.
ENGINE = '''
import json, os, pathlib, sys, time
if os.environ.get("DENIED"):
    sys.exit("PermissionError: [WinError 5] memory.sqlite3")
here, query = pathlib.Path(__file__).parent, sys.argv[-1]
(here / f"asked-{time.time_ns()}-{os.getpid()}.json").write_text(json.dumps(sys.argv[1:]), encoding="utf-8")  # Two may ask at once.
if query == "broken":
    sys.exit("index is broken")
names = [p for p in sorted((here / "knowledge/concepts").glob("*.md")) if query in p.read_text(encoding="utf-8")]
print(json.dumps({"records": [{"source": "knowledge/concepts/" + p.name, "title": p.stem, "text": ""} for p in names]}))
'''


class RecallRelayTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root, self.repo, self.vault = self.home / "installed", self.home / "project", self.home / "engineering-memory"
        shutil.copytree(HERE, self.root / "engineering", ignore=shutil.ignore_patterns("test_*", "__pycache__"))
        concepts = self.vault / "knowledge" / "concepts"
        concepts.mkdir(parents=True)
        (self.vault / ".engineering-memory.json").write_text('{"schema":1,"repository":"owner/engineering-memory"}')
        (self.vault / ".beyin-exclusions.json").write_text('{"excluded_components":["agents_block"]}')
        (self.vault / "beyin.py").write_text(ENGINE, encoding="utf-8")
        for name in ("elma", "armut"):
            (concepts / (name + ".md")).write_text(f"{name} notu", encoding="utf-8")
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.repo = life.enable(self.root, self.repo)
        self.enterContext(patch.object(storage, "vault_path", return_value=self.vault))

    def start(self, query, relay, denied=True):
        env = {**os.environ, "HOME": str(self.home), "USERPROFILE": str(self.home), **relay, **({"DENIED": "1"} if denied else {})}
        return subprocess.Popen([sys.executable, "-B", str(self.root / "engineering" / "lifecycle.py"), "memory-recall", "--", query],
                                cwd=self.repo, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")

    def search(self, query, relay, denied=True):
        process = self.start(query, relay, denied)
        said, warned = process.communicate(timeout=90)
        return process.returncode, said, warned

    def sources(self, said):
        return [Path(row["source"]).stem for row in json.loads(said)]

    def assertNotSearched(self, result, reason):
        code, said, warned = result
        self.assertEqual((code, said), (1, ""), warned)
        for part in ("not an empty result", reason, "WinError 5"):
            self.assertIn(part, warned)

    def asked(self):
        return [json.loads(path.read_text(encoding="utf-8")) for path in sorted(self.vault.glob("asked-*.json"))]

    def test_a_match_and_no_match_come_back_as_in_a_search_without_a_sandbox(self):
        with recall_relay.serving(self.root, self.repo) as relay:
            found, nothing = self.search("elma", relay), self.search("kiraz", relay)
            self.assertEqual(found[:2], self.search("elma", {}, denied=False)[:2])
        self.assertEqual((found[0], self.sources(found[1])), (0, ["elma"]), found[2])
        self.assertEqual((nothing[0], json.loads(nothing[1])), (0, []), nothing[2])
        self.assertTrue(all("--no-sync" in argv for argv in self.asked()[:2]))  # The engine outside never writes the index.

    def test_without_an_orchestrator_the_search_fails_and_is_never_empty(self):
        self.assertNotSearched(self.search("elma", {recall_relay.RELAY_ENV: ""}), "no orchestrator")
        with recall_relay.serving(self.root, self.repo) as relay:
            self.assertEqual(self.search("elma", relay)[0], 0)  # The same session, while it is served.
        self.assertNotSearched(self.search("elma", relay), "has ended")

    def test_an_answer_that_does_not_come_or_a_search_that_fails_outside_is_an_error(self):
        with patch.dict(os.environ, {recall_relay.RELAY_ENV: "a" * 32}), patch.object(recall_relay, "WAIT_SECONDS", 0.5):
            (storage.state_dir(self.root) / ("recall-" + "a" * 32)).mkdir()
            with self.assertRaisesRegex(ValueError, "did not answer"):
                recall_relay.ask(self.root, self.repo, "elma")
        self.assertEqual(list((self.repo / ".engineering-submissions").glob("recall-*")), [])
        with recall_relay.serving(self.root, self.repo) as relay:
            self.assertNotSearched(self.search("broken", relay), "index is broken")

    def test_where_nothing_may_be_written_the_search_fails_at_once(self):
        with recall_relay.serving(self.root, self.repo) as relay, patch.dict(os.environ, relay), \
                patch.object(Path, "write_text", side_effect=PermissionError("read-only sandbox")), self.assertRaises(PermissionError):
            recall_relay.ask(self.root, self.repo, "elma")

    def test_parallel_sessions_and_an_old_request_do_not_mix(self):
        folder = self.repo / ".engineering-submissions"
        folder.mkdir(exist_ok=True)
        old = folder / f"recall-{'b' * 32}-{'c' * 32}.json"
        old.write_text('{"query": "elma"}')
        with recall_relay.serving(self.root, self.repo) as one, recall_relay.serving(self.root, self.repo) as two:
            self.assertNotEqual(one, two)
            waiting = [(name, self.start(name, relay)) for name, relay in (("elma", one), ("armut", two), ("armut", one), ("elma", two))]
            for name, process in waiting:
                said, warned = process.communicate(timeout=90)
                self.assertEqual((process.returncode, self.sources(said)), (0, [name]), warned)
        self.assertEqual(len(self.asked()), 4)
        self.assertEqual(list(folder.glob("recall-*")), [old])
        self.assertEqual(list(storage.state_dir(self.root).glob("recall-*")), [])

    def test_a_request_is_only_the_text_of_a_query(self):
        folder = self.repo / ".engineering-submissions"
        folder.mkdir(exist_ok=True)
        request = folder / "request.json"
        for text in ('{"query": ["note-read"]}', '{"command": "x"}', "[]", "{", json.dumps({"query": "x" * (life.MAX_SUBMISSION_BYTES + 1)})):
            request.write_text(text)
            self.assertEqual(list(recall_relay.answer(self.root, self.repo, request)), ["error"], text[:40])
        outside = self.home / "outside.json"
        outside.write_text('{"query": "elma"}')
        self.assertEqual(list(recall_relay.answer(self.root, self.repo, outside)), ["error"])
        self.assertEqual(self.asked(), [])
        request.write_text('{"query": "--state ../elma"}')
        self.assertEqual(recall_relay.answer(self.root, self.repo, request), {"query": "--state ../elma", "hits": []})
        self.assertEqual(self.asked()[0][-2:], ["--", "--state ../elma"])

    def test_a_waiting_request_is_no_change_of_the_project(self):
        before = life.fingerprint(self.repo)
        with patch.dict(os.environ, {recall_relay.RELAY_ENV: "a" * 32}), patch.object(recall_relay, "WAIT_SECONDS", 0.5):
            (storage.state_dir(self.root) / ("recall-" + "a" * 32)).mkdir()
            seen = []

            def look(seconds):
                seen.append((len(list((self.repo / ".engineering-submissions").glob("recall-*"))),
                             subprocess.run(["git", "-C", str(self.repo), "status", "--porcelain"], capture_output=True, check=True).stdout,
                             life.fingerprint(self.repo)))
            with patch.object(recall_relay.time, "sleep", side_effect=look), self.assertRaises(ValueError):
                recall_relay.ask(self.root, self.repo, "elma")
        self.assertEqual(seen[0], (1, b"", before))

    def test_an_answer_to_another_query_is_no_answer(self):
        real = recall_relay.answer

        def changed(root, repo, request):
            request.write_text('{"query": "armut"}')  # Before the engine reads it.
            return real(root, repo, request)
        with patch.object(recall_relay, "answer", side_effect=changed), recall_relay.serving(self.root, self.repo) as relay:
            self.assertNotSearched(self.search("elma", relay), "another query")

    def test_a_linked_folder_is_neither_searched_nor_cleaned(self):
        folder, outside = self.repo / ".engineering-submissions", self.home / "outside"
        outside.mkdir()
        with patch.object(recall_relay, "answer", return_value={"error": "x"}) as asked, recall_relay.serving(self.root, self.repo) as relay:
            kept = outside / f"recall-{relay[recall_relay.RELAY_ENV]}-{'c' * 32}.json"
            kept.write_text('{"query": "elma"}')
            if os.name == "nt":
                import _winapi
                _winapi.CreateJunction(str(outside), str(folder))
            else:
                folder.symlink_to(outside, target_is_directory=True)
            time.sleep(5 * recall_relay.LOOK_SECONDS)
        self.assertTrue(kept.exists())
        asked.assert_not_called()

    def test_closing_removes_only_the_exact_names_of_its_session(self):
        folder = self.repo / ".engineering-submissions"
        folder.mkdir(exist_ok=True)
        with patch.object(recall_relay, "answer", return_value={"error": "x"}), recall_relay.serving(self.root, self.repo) as relay:
            start = f"recall-{relay[recall_relay.RELAY_ENV]}-"
            for name in ("c" * 32 + ".json", "d" * 32 + ".part", "notlar.json", "c" * 32 + ".json.bak"):
                (folder / (start + name)).write_text("{}")
        self.assertEqual(sorted(path.name for path in folder.glob("recall-*")), [start + "c" * 32 + ".json.bak", start + "notlar.json"])

    def test_closing_starts_no_further_search(self):
        folder, begun = self.repo / ".engineering-submissions", threading.Event()
        folder.mkdir(exist_ok=True)

        def slow(*_):
            begun.set()
            time.sleep(1)
            return {"error": "x"}
        with patch.object(recall_relay, "answer", side_effect=slow) as asked:
            with recall_relay.serving(self.root, self.repo) as relay:
                for letter in "cd":
                    part = folder / (letter + ".part")
                    part.write_text('{"query": "elma"}')
                    part.replace(folder / f"recall-{relay[recall_relay.RELAY_ENV]}-{letter * 32}.json")
                self.assertTrue(begun.wait(30))
                time.sleep(0.1)
            self.assertEqual(asked.call_count, 1)

    def test_a_refused_file_goes_to_the_orchestrator_like_a_refused_index(self):
        said, warned = StringIO(), StringIO()
        with patch.object(sys, "argv", ["lifecycle.py", "memory-recall", "elma"]), patch.object(storage, "project", return_value=self.repo), \
                patch.object(storage, "policy", return_value={}), patch.object(storage, "load", side_effect=PermissionError("identity refused")), \
                patch.object(recall_relay, "ask", side_effect=[["found"], ValueError("nobody")]) as ask, redirect_stdout(said), redirect_stderr(warned):
            cli.main()
            self.assertEqual(json.loads(said.getvalue()), ["found"])
            with self.assertRaises(SystemExit) as ended:
                cli.main()
        self.assertEqual((ended.exception.code, ask.call_count), (1, 2))
        self.assertIn("identity refused", warned.getvalue())


if __name__ == "__main__":
    unittest.main()
