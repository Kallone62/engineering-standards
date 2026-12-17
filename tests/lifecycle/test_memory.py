import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import lifecycle as life
from assurance import synchronize as synchronize_memory
from install import run, NAMES
from hook_runtime import configured_checks
from . import fixture


class MemoryTests(fixture.LifecycleFixture):
    def test_crlf_engine_front_matter_is_ignored(self):
        body = "Status: verified\nOrigin: both\nEvidence: fixture\nScope: fixture\nLimits: fixture\n"
        note = "---\nStatus: metadata\nScope: metadata\n---\n" + body
        self.assertEqual(life.assurance.knowledge_text(note.replace("\n", "\r\n")), life.assurance.knowledge_text(body))

    def test_turn_recall_resolves_selected_revision_without_reranking_or_exposing_stale_content(self):
        # start() searches the index for "prior result". The actual match is well past
        # the body preview; CRLF bytes and Unicode exercise the normalized offsets.
        self.note.write_bytes(("---\r\nheader: local\r\n---\r\n" + "Örnek 🧪\r\n" * 100
                               + "prior result: more details").encode("utf-8"))
        token = self.start()
        with patch.object(life, "memory", side_effect=AssertionError("Should never rerank")):
            records = life.turn_notes(self.root, token, self.repo, self.vault)
        self.assertEqual(records[0]["availability"], "available")
        self.assertEqual(records[0]["text"], "prior result")
        self.assertEqual(records[0]["source_id"], life.sha(records[0]["source"].encode()))
        self.assertNotIn("prior result", self.p.read_text(encoding="utf-8"))
        self.assertGreater(life.load(self.p)["recall_sources"][0]["excerpt_span"][0], 300)
        # A disposable home selects this vault through the same lookup as the installed CLI.
        import shutil
        isolated_home = self.repo.parent / "recall-home"
        isolated_home.mkdir()
        shutil.copytree(self.vault, isolated_home / "engineering-memory")
        cli_env = {**os.environ, "HOME": str(isolated_home), "USERPROFILE": str(isolated_home)}
        command = [sys.executable, "-B", str(self.root / "engineering" / "lifecycle.py"), "memory-recall", "--turn", token]
        result = subprocess.run(command, cwd=self.repo, env=cli_env, capture_output=True, check=True)
        self.assertEqual(json.loads(result.stdout), records)
        with patch.object(life, "memory", return_value={"records": [{"source": records[0]["source"],
                                                                     "text": "stale index text"}]}):
            hit = life.recall(self.vault, "fixture", self.root)[0]
        self.assertTrue(hit["text"].startswith("Örnek"))
        self.assertNotIn("stale index text", hit["text"])
        self.assertNotIn("header: local", hit["text"])
        self.note.write_text("Later private revision", encoding="utf-8")
        stale = life.turn_notes(self.root, token, self.repo, self.vault)
        self.assertEqual(stale[0]["availability"], "missing_or_changed")
        self.assertNotIn("text", stale[0])
        self.assertNotIn("Later private revision", json.dumps(stale))
        self.start()
        with self.assertRaisesRegex(ValueError, "Stale"):
            life.turn_notes(self.root, token, self.repo, self.vault)

    def test_invalid_utf8_selected_note_does_not_hide_other_notes(self):
        token = self.start()
        state = life.load(self.p)
        good = state["recall_sources"][0]
        source = "knowledge/concepts/unreadable.md"
        raw = b"\xff\xfe"
        (self.vault / source).write_bytes(raw)
        state["recall_sources"].insert(0, dict(source=source, note_sha256=life.sha(raw)))
        life.save(self.p, state)
        rows = life.turn_notes(self.root, token, self.repo, self.vault)
        self.assertEqual(rows[0]["availability"], "missing_or_changed")
        self.assertNotIn("text", rows[0])
        self.assertEqual(rows[1]["source"], good["source"])
        self.assertEqual(rows[1]["availability"], "available")

    def test_unregistered_project_does_not_read_memory(self):
        with patch.object(life, "memory") as m:
            self.assertIsNone(self.event("UserPromptSubmit"))
            m.assert_not_called()

    def test_recall_and_reflection_required(self):
        token = self.start()
        self.assertEqual(self.event("Stop")["decision"], "block")
        life.reflect(self.root, token, none="routine check", vault=self.vault, cwd=self.repo, decision_review="reviewed project decisions")
        self.assertEqual(self.event("Stop"), {})
        self.assertEqual(life.load(self.p)["status"], "verified")

    def test_changed_note_and_version(self):
        token = self.start()
        source = "knowledge/concepts/lesson.md"
        with self.assertRaises(ValueError):
            life.reflect(self.root, token, sources=[source], vault=self.vault, cwd=self.repo, decision_review="reviewed project decisions", experience="fixture attempt evidence")
        self.note.write_text("Status: hypothesis\nOrigin: both\nEvidence: synthetic experiment\nScope: test fixture\nLimits: not verified\n")
        with patch.object(life, "memory", return_value={"source": source}):
            life.reflect(self.root, token, sources=[source], vault=self.vault, cwd=self.repo, decision_review="reviewed project decisions", experience="fixture attempt evidence")
        self.assertIn("Independent reviewer is not configured", self.event("Stop")["reason"])
        with patch.object(life.assurance, "review", return_value={"evidence": {"learning": "fixture oracle"}}):
            self.assertEqual(self.event("Stop"), {})
        self.file.write_text("v2")
        self.assertEqual(self.event("Stop")["decision"], "block")
        self.assertEqual(life.load(self.p)["status"], "unverified")

    def test_knowledge_claim_needs_matching_independent_review_receipt(self):
        source="knowledge/concepts/lesson.md"
        reviewer=self.root/"knowledge_reviewer.py"
        reviewer.write_text(
            "import sys,json,hashlib,pathlib\n"
            "raw=sys.stdin.buffer.read(); req=json.loads(raw)\n"
            "assert 'knowledge' in req['required']\n"
            "assert all(hashlib.sha256((pathlib.Path(req['vault'])/p).read_bytes()).hexdigest()==h for p,h in req['notes'].items())\n"
            "print(json.dumps({'request_sha256':hashlib.sha256(raw).hexdigest(),'verdict':'pass','evidence':{k:'independent fixture evidence' for k in req['required']}}))\n",
            encoding="utf-8")
        cfg=self.repo/"engineering"/"checks.json"
        cfg.parent.mkdir()
        cfg.write_text(json.dumps({"checks":[{"name":"fixture","argv":[sys.executable,"-c","pass"]}],
                                  "assurance":{"reviewer":{"path":str(reviewer),"sha256":life.sha(reviewer.read_bytes())}}}))
        self.git("add",".")
        self.git("commit","-m","knowledge fixture")
        life.enable(self.root,self.repo,approve=True)
        token=self.start()
        self.note.write_text("Status: verified\nOrigin: experience\nEvidence: fixture evidence\nScope: fixture\nLimits: fixture\n",encoding="utf-8")
        search={"records":[{"source":source,"title":"fixture","text":"STALE_INDEX_TEXT"}]}
        with patch.object(life,"memory",return_value=search):
            hit=life.recall(self.vault,"fixture",self.root)[0]
            self.assertEqual(hit["status"],"verified-claim")
            self.assertEqual(hit["verification"]["status"],"no_matching_receipt")
            self.assertNotIn("STALE_INDEX_TEXT",hit["text"])
        with patch.object(life,"memory",return_value={"source":source}):
            life.reflect(self.root,token,sources=[source],vault=self.vault,cwd=self.repo,
                         decision_review="reviewed",experience="fixture verified")
        self.assertEqual(self.event("Stop"),{})
        with patch.object(life,"memory",return_value=search):
            hit=life.recall(self.vault,"fixture",self.root)[0]
            self.assertEqual(hit["verification"]["status"],"independently_reviewed")
            self.assertEqual(hit["verification"]["note_sha256"],life.sha(self.note.read_bytes()))
            self.note.write_text(self.note.read_text()+"changed\n",encoding="utf-8")
            self.assertEqual(life.recall(self.vault,"fixture",self.root)[0]["verification"]["status"],"no_matching_receipt")

    def test_removed_engine_cannot_verify(self):
        token = self.start()
        life.reflect(self.root, token, none="routine", vault=self.vault, cwd=self.repo, decision_review="reviewed project decisions")
        (self.vault / "beyin.py").unlink()
        self.assertEqual(self.event("Stop")["decision"], "block")

    def test_recall_failure_never_certified(self):
        life.enable(self.root, self.repo)
        with patch.object(life, "memory", side_effect=ValueError("engine failure")):
            self.assertIn("engine failure", json.dumps(self.event("UserPromptSubmit")))
        value = life.load(self.p)
        token = self.p.stem.removeprefix("turn-") + "." + value["nonce"]
        with self.assertRaises(ValueError):
            life.reflect(self.root, token, none="routine", vault=self.vault, cwd=self.repo, decision_review="reviewed project decisions")
        self.assertEqual(self.event("Stop")["decision"], "block")

    def test_resubmission_rejects_committed_note(self):
        ref = self.commit_existing_note(
            "Status: hypothesis\nOrigin: both\nEvidence: fixture\nScope: test\nLimits: fixture\n")
        token = self.start()
        proposal = {"decision_review": "checked", "experience": "prior work",
                    "notes": [{"source": ref["source"], "expected_sha256": life.sha(self.note.read_bytes())}]}
        life.submit(self.root, token, proposal, self.repo)
        with patch.object(life.assurance, "review") as review:
            self.assertIn("requires an untracked", self.event("Stop")["reason"])
            review.assert_not_called()

    def test_resubmit_untracked_note_for_current_review(self):
        self.commit_existing_note()
        self.fixture_git(self.vault, "branch", "-M", "main")
        self.fixture_git(self.vault, "add", ".")
        self.fixture_git(self.vault, "commit", "-m", "fixture engine")
        remote = self.vault.parent / "memory.git"
        self.fixture_git(self.vault, "clone", "--bare", ".", str(remote))
        self.fixture_git(self.vault, "remote", "add", "origin", str(remote))
        source = "knowledge/concepts/pending.md"
        note = self.vault / source
        note.write_bytes(b"Status: hypothesis\nOrigin: both\nEvidence: fixture\nScope: test\nLimits: fixture\n")
        other = note.with_name("unreviewed.md")
        other.write_bytes(b"private draft")
        token = self.start()
        proposal = {"decision_review": "checked", "experience": "previous experiment",
                    "notes": [{"source": source, "expected_sha256": "0" * 64}]}
        life.submit(self.root, token, proposal, self.repo)
        self.assertIn("version conflict", self.event("Stop")["reason"])
        digest = life.sha(note.read_bytes())
        proposal["notes"][0]["expected_sha256"] = digest
        life.submit(self.root, token, proposal, self.repo)
        with patch.object(life.assurance, "synchronize", synchronize_memory), patch.object(
                life.assurance, "identity", return_value="fixture/engineering-memory"), patch.object(
                life.assurance, "private_remote"), patch.object(life, "memory", return_value={"source": source}), patch.object(
                life.assurance, "review", return_value={"evidence": {"learning": "checked"}}) as reviewed:
            self.assertEqual(self.event("Stop"), {})
        self.assertEqual(reviewed.call_args.args[2]["notes"], {source: digest})
        self.assertEqual(life.load(self.p)["status"], "verified")
        self.assertEqual(life.load(self.p)["sync"]["head"], life.assurance.head(remote))
        self.assertEqual(self.fixture_git(remote, "show", "HEAD:" + source), note.read_bytes())
        self.assertEqual(other.read_bytes(), b"private draft")
        self.assertFalse(self.fixture_git(remote, "ls-tree", "HEAD", "--", "knowledge/concepts/unreviewed.md"))

    def test_workspace_submission_no_external_writes_until_stop(self):
        token = self.start()
        before = self.p.read_bytes()
        proposal = {"decision_review": "reviewed", "none": "no new lesson"}
        result = life.submit(self.root, token, proposal, self.repo)
        self.assertEqual(result["status"], "submitted")
        self.assertEqual(self.p.read_bytes(), before)
        self.assertEqual(result["version"], life.fingerprint(self.repo))
        self.assertEqual(self.event("Stop"), {})
        self.assertTrue(life.load(self.p)["submission_sha256"])
        self.assertEqual(life.load(self.p)["status"], "verified")

    def test_submit_existing_note_delivers_only_pinned_content_without_writing(self):
        content = "Reusable fixture\n"
        ref = self.commit_existing_note(content)
        (self.vault / "another.md").write_text("UNRELATED_FIXTURE")
        self.fixture_git(self.vault, "add", "another.md")
        self.fixture_git(self.vault, "commit", "-m", "unrelated update")
        head = life.assurance.head(self.vault)
        status = self.fixture_git(self.vault, "status", "--porcelain")
        config = self.repo / "engineering/checks.json"
        config.parent.mkdir()
        reviewer = self.root / "existing_note_reviewer.py"
        reviewer.write_text(
            "import hashlib,json,sys\n"
            "raw=sys.stdin.buffer.read()\n"
            "req=json.loads(raw)\n"
            f"assert req['existing_note'] == {dict(ref, sha256=life.sha(content.encode()), content=content)!r}\n"
            "assert req['required'] == ['learning'] and req['notes'] == {}\n"
            "assert b'UNRELATED_FIXTURE' not in raw\n"
            "print(json.dumps({'request_sha256':hashlib.sha256(raw).hexdigest(),'verdict':'pass',"
            "'evidence':{'learning':'Pinned fixture matches'}}))\n", encoding="utf-8")
        config.write_text(json.dumps({"checks": [{"name": "fixture", "argv": [sys.executable, "-c", "pass"]}], "assurance": {
            "reviewer": {"path": str(reviewer), "sha256": life.sha(reviewer.read_bytes())}}}))
        life.enable(self.root, self.repo, approve=True)
        token = self.start()
        life.submit(self.root, token, {"decision_review": "unchanged", "none": "already documented",
                                      "existing_note": ref}, self.repo)
        with patch.object(life, "memory") as motor:
            self.assertEqual(self.event("Stop"), {})
            self.assertEqual(self.event("Stop"), {})
            motor.assert_not_called()
        self.assertEqual(life.assurance.synchronize.call_args.args, (self.vault, {}))
        self.assertEqual(life.assurance.head(self.vault), head)
        self.assertEqual(self.fixture_git(self.vault, "status", "--porcelain"), status)
        self.assertEqual(life.load(self.p)["reflection"]["existing_note"], ref)

    def test_existing_note_rejects_invalid_source_or_commit_and_mixed_writes(self):
        ref = self.commit_existing_note()
        token = self.start()
        for invalid in ({**ref, "source": "../outside.md"}, {**ref, "source": "knowledge/concepts/CON.md"},
                        {**ref, "commit": "HEAD"}, {**ref, "content": "forged"}, None):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                life.submit(self.root, token, {"decision_review": "unchanged", "none": "existing",
                                              "existing_note": invalid}, self.repo)
        op = {"source": "knowledge/concepts/new.md", "text": "new"}
        with self.assertRaisesRegex(ValueError, "only support"):
            life.submit(self.root, token, {"decision_review": "unchanged", "notes": [op],
                                          "existing_note": ref}, self.repo)
        for bad in ({**ref, "commit": "0" * 40}, {**ref, "source": "knowledge/concepts/missing.md"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                life.reflect(self.root, token, none="existing", existing_note=bad, vault=self.vault,
                             cwd=self.repo, decision_review="unchanged")

    def test_existing_note_checks_current_snapshot_head_index_and_regular_git_type(self):
        ref = self.commit_existing_note()
        work = self.note.read_bytes()
        before = {ref["source"]: life.sha(work)}
        self.note.write_bytes(b"staged\n")
        self.fixture_git(self.vault, "add", ref["source"])
        self.note.write_bytes(work)
        with self.assertRaisesRegex(ValueError, "staged"):
            life.existing_note_evidence(self.vault, ref, before)
        self.fixture_git(self.vault, "commit", "-m", "new note version")
        with self.assertRaisesRegex(ValueError, "stale"):
            life.existing_note_evidence(self.vault, ref, before)
        new_ref = dict(ref, commit=life.assurance.head(self.vault))
        with self.assertRaisesRegex(ValueError, "worktree"):
            life.existing_note_evidence(self.vault, new_ref, before)
        for mode, obj in (("120000", "HEAD:" + ref["source"]), ("160000", "HEAD")):
            oid = self.fixture_git(self.vault, "rev-parse", obj).decode().strip()
            self.fixture_git(self.vault, "update-index", "--cacheinfo", ",".join((mode, oid, ref["source"])))
            self.fixture_git(self.vault, "commit", "-m", "non-file note entry")
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, "regular"):
                life.existing_note_evidence(self.vault, dict(ref, commit=life.assurance.head(self.vault)), before)

    def test_existing_note_accepts_literal_legacy_name_without_running_git_filters(self):
        self.commit_existing_note()
        source = "knowledge/concepts/örnek modül[1].md"
        near = "knowledge/concepts/örnek modül1.md"
        note = self.vault / source
        note.write_bytes(b"current\r\n")
        (self.vault / near).write_bytes(b"other\n")
        self.fixture_git(self.vault, "add", "--", "knowledge")
        self.fixture_git(self.vault, "commit", "-m", "legacy names")
        ref = {"source": source, "commit": life.assurance.head(self.vault)}
        before = {source: life.sha(note.read_bytes())}
        # An active required filter that fails if invoked; stage another path
        # before installing it, to exercise Git's literal pathspec handling.
        (self.vault / near).write_bytes(b"unrelated staged change\n")
        self.fixture_git(self.vault, "add", "--", near)
        (self.vault / ".gitattributes").write_text("*.md text filter=forbidden\n", encoding="utf-8")
        self.fixture_git(self.vault, "config", "filter.forbidden.clean", "exit 1")
        self.fixture_git(self.vault, "config", "filter.forbidden.required", "true")
        evidence = life.existing_note_evidence(self.vault, ref, before)
        self.assertEqual(evidence["content"], "current\n")
        self.assertEqual(evidence["sha256"], life.sha(b"current\n"))
        # Without text conversion, a divergent line-ending version is dirty.
        (self.vault / ".gitattributes").write_text("*.md -text\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "worktree"):
            life.existing_note_evidence(self.vault, ref, before)

    def test_existing_note_cannot_be_rejected_or_change_during_review_or_sync(self):
        rejected = "Status: rejected\nEvidence: incomplete legacy note\n"
        ref = self.commit_existing_note(rejected)
        with self.assertRaisesRegex(ValueError, "Rejected engineering note"):
            life.existing_note_evidence(self.vault, ref, {ref["source"]: life.sha(self.note.read_bytes())})
        ref = self.commit_existing_note("Current fixture\n")
        token = self.start()
        life.reflect(self.root, token, none="existing", existing_note=ref, vault=self.vault,
                     cwd=self.repo, decision_review="unchanged")
        original = self.note.read_bytes()
        def alter_note(*args):
            self.note.write_bytes(b"changed during close")
            return {"status": "synced"}
        for stage in ("review", "synchronize"):
            self.note.write_bytes(original)
            with self.subTest(stage=stage), patch.object(life.assurance, "review", return_value={}), \
                    patch.object(life.assurance, stage, side_effect=alter_note):
                result = self.event("Stop")
                self.assertEqual(result["decision"], "block")
                self.assertIn("changed since turn start", result["reason"])
                self.assertIsNone(life.load(self.p)["verified_version"])
        with patch.object(life.assurance, "review") as review:
            self.assertEqual(self.event("Stop")["decision"], "block")
            review.assert_not_called()

    def test_submission_rejects_stale_version_before_memory_write(self):
        token = self.start()
        proposal = {"decision_review": "reviewed", "experience": "fixture evidence",
                    "notes": [{"source": "knowledge/concepts/stale.md",
                               "text": "Status: hypothesis\nOrigin: both\nEvidence: fixture\nScope: fixture\nLimits: unverified\n"}]}
        life.submit(self.root, token, proposal, self.repo)
        self.file.write_text("new version")
        with patch.object(life, "memory", return_value={}) as motor:
            result = self.event("Stop")
            self.assertEqual(result.get("decision"), "block", result)
            self.assertIn("Stale or invalid learning submission", result.get("reason", ""))
            motor.assert_not_called()
        self.assertFalse((self.vault / "knowledge/concepts/stale.md").exists())
        self.assertIsNone(life.load(self.p)["verified_version"])

    def test_submission_rejects_stale_note_edit_before_motor_writes(self):
        token = self.start()
        source = "knowledge/concepts/lesson.md"
        content = "Status: hypothesis\nOrigin: both\nEvidence: fixture\nScope: fixture\nLimits: unverified\n"
        self.note.write_text(content, encoding="utf-8")
        current = life.sha(self.note.read_bytes())
        proposal = {"decision_review": "reviewed", "experience": "fixture edit",
                    "notes": [{"source": source, "expected_sha256": "0" * 64,
                               "edits": [{"old": "Evidence: fixture", "new": "Evidence: revised"}]}]}
        life.submit(self.root, token, proposal, self.repo)
        before = self.note.read_bytes()
        with patch.object(life, "memory", return_value={"source": source, "sha256": current, "content": content}) as motor:
            result = self.event("Stop")
            self.assertEqual(result.get("decision"), "block", result)
            self.assertIn("Learning note version conflict", result.get("reason", ""))
            motor.assert_called_once_with(self.vault, "note-read", source, "--must-exist")
        self.assertEqual(self.note.read_bytes(), before)
        self.assertIsNone(life.load(self.p)["verified_version"])

    def test_submission_rejects_traversal_and_invalid_note(self):
        token = self.start()
        for entry in ({"source": "knowledge/concepts/../bad.md", "text": "bad"},
                      {"source": "knowledge/concepts/bad.md", "text": "no status"},
                      {"source": "knowledge/concepts/CON.md", "text": "bad"},
                      {"source": "knowledge/concepts/bad.md", "command": "arbitrary"}):
            with self.assertRaises(ValueError):
                life.submit(self.root, token, {"decision_review": "reviewed", "experience": "fixture",
                                               "notes": [entry]}, self.repo)
        self.assertFalse(life.submission_path(self.repo, token.split(".")[1]).exists())

    def test_submission_uses_motor_and_retries_without_duplicate_note(self):
        token = self.start()
        source = "knowledge/concepts/new-lesson.md"
        text = "Status: hypothesis\nOrigin: both\nEvidence: fixture\nScope: fixture\nLimits: unverified\n"
        proposal = {"decision_review": "reviewed", "experience": "observed fixture",
                    "notes": [{"source": source, "text": text}]}
        life.submit(self.root, token, proposal, self.repo)
        calls = []
        def motor(vault, action, *args):
            calls.append(action)
            if action == "note-create":
                request = json.loads(Path(args[1]).read_text())
                (vault / request["source"]).write_text(request["text"], encoding="utf-8")
            return {"source": source}
        with patch.object(life, "memory", side_effect=motor):
            self.assertIn("Independent reviewer is not configured", self.event("Stop")["reason"])
            self.assertEqual(calls.count("note-create"), 1)
            with patch.object(life.assurance, "review", return_value={"evidence": {"learning": "fixture"}}):
                self.assertEqual(self.event("Stop"), {})
            self.assertEqual(calls.count("note-create"), 1)
        self.assertIn(source, life.load(self.p)["reflection"]["notes"])


if __name__ == "__main__":
    unittest.main()
