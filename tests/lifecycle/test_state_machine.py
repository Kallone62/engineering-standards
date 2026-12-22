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
from . import fixture


class StateMachineTests(fixture.LifecycleFixture):
    def test_codex_duplicate_start_and_missing_tool_identity_keep_owned_turn(self):
        life.enable(self.root, self.repo)
        payload = dict(self.payload, turn_id="native-turn-1")
        path = life.session_path(self.root, self.repo, life.sha(b"codex\0session"))
        with patch.object(life, "recall", return_value=[]) as recall:
            opened = life.dispatch(self.root, "codex", "UserPromptSubmit", payload, self.vault)
            self.assertIn("hookSpecificOutput", opened)
            first = path.read_bytes()
            self.assertEqual(life.dispatch(self.root, "codex", "UserPromptSubmit", payload, self.vault), {})
            self.assertEqual(path.read_bytes(), first)
            recall.assert_called_once()
        missing = dict(payload)
        missing.pop("turn_id")
        life.dispatch(self.root, "codex", "PostToolUse", missing, self.vault)
        self.assertEqual(path.read_bytes(), first)
        self.assertEqual(life.observations.summary(self.root, life.load(path))["coverage"], "incomplete")

    def test_ordinary_turns_keep_instructions_before_changing_memory_and_turn_commands(self):
        self.assertEqual(life.session_guidance(self.root, "claude", self.payload), "")
        life.enable(self.root, self.repo)
        self.assertEqual(life.session_guidance(self.root, "claude", self.payload), life.LIFECYCLE_GUIDANCE)
        fallback = subprocess.run([sys.executable, "-B", str(self.root / "engineering" / "lifecycle.py"), "guidance"],
                                  stdout=subprocess.PIPE, check=True, encoding="utf-8",
                                  env={**os.environ, "PYTHONIOENCODING": "cp1252"})
        self.assertEqual(fallback.stdout.rstrip(), life.LIFECYCLE_GUIDANCE)
        prefixes = []
        for harness in ("claude", "codex", "antigravity"):
            for sid in ("first", "second"):
                with self.subTest(harness=harness, session=sid):
                    if harness == "antigravity":
                        event = "PreInvocation"
                        payload = {"workspacePaths": [str(self.repo)], "conversationId": sid,
                                   "lastUserInput": sid, "invocationNum": 0}
                    else:
                        event = "UserPromptSubmit"
                        payload = {"cwd": str(self.repo), "session_id": sid, "prompt": sid}
                    evidence = f"evidence-{harness}-{sid}"
                    reference = {"source_id": life.sha(evidence.encode()), "status": "hypothesis",
                                 "verification": {"status": "not_verified_claim"}}
                    record = {**reference, "source": "knowledge/concepts/" + evidence + ".md",
                              "note_sha256": "c" * 64, "excerpt_span": [0, len(evidence)], "title": evidence, "text": evidence}
                    with patch.object(life, "recall", return_value=[record]) as recall:
                        result = life.dispatch(self.root, harness, event, payload, self.vault)
                    recall.assert_called_once_with(self.vault, sid, self.root)
                    text = (result["injectSteps"][0]["ephemeralMessage"] if harness == "antigravity"
                            else result["hookSpecificOutput"]["additionalContext"])
                    prefix, command, current = text.partition('\n\npython -B "')
                    self.assertTrue(command)
                    self.assertIn(" guidance", prefix)
                    self.assertNotIn("Gereksiz tekrar kayıt üretme", text)
                    self.assertNotIn(evidence, text)
                    metadata = current.split("Hafıza adayları (metadata): ")[1].splitlines()[0]
                    self.assertEqual(json.loads(metadata), [reference])
                    self.assertIn("memory-recall --turn ", current)
                    self.assertIn(" submit ", current)
                    prefixes.append(prefix)
        self.assertEqual(len(set(prefixes)), 1)

    def test_stale_token(self):
        old = self.start()
        self.start()
        with self.assertRaises(ValueError):
            life.reflect(self.root, old, none="old", vault=self.vault, cwd=self.repo, decision_review="reviewed project decisions")

    def test_turn_may_rewrite_only_the_note_it_created(self):
        token = self.start()
        source = "knowledge/concepts/yeni.md"
        note = self.vault / source
        text = "# Baslik\n\nStatus: hypothesis\nOrigin: both\nEvidence: {}\nScope: s\nLimits: l"

        def memory(vault, action, *args):
            if action == "note-read":
                return {"source": source, "sha256": life.sha(note.read_bytes()),
                        "content": note.read_bytes().decode("utf-8")}
            request = json.loads(Path(args[1]).read_text(encoding="utf-8"))
            content = "---\n{}\n---\n" + request["text"] + "\n" if action == "note-create" else note.read_bytes().decode("utf-8")
            for edit in request.get("edits", []):
                self.assertEqual(content.count(edit["old"]), 1)
                content = content.replace(edit["old"], edit["new"])
            note.write_bytes(content.encode("utf-8"))
            return {"status": "ok"}

        def apply(evidence):
            life.submit(self.root, token, {"decision_review": "d", "experience": "e", "notes": [
                {"source": source, "text": text.format(evidence)}]}, self.repo)
            return life.apply_submission(self.root, self.repo, self.p, life.load(self.p), self.vault,
                                         life.fingerprint(self.repo))

        with patch.object(life, "memory", side_effect=memory):
            for evidence in ("ilk", "duzeltilmis", "ilk"):
                apply(evidence)
                self.assertEqual(note.read_bytes().decode("utf-8"), "---\n{}\n---\n" + text.format(evidence) + "\n")
            changed = note.read_bytes() + b"baska oturum\n"
            note.write_bytes(changed)
            for evidence, error in (("yeni", "already exists"), ("duzeltilmis", "changed")):
                with self.assertRaisesRegex(ValueError, error):
                    apply(evidence)
            self.assertEqual(note.read_bytes(), changed)

    def test_managed_receipt_lookup_is_local_and_checks_exact_nonce(self):
        import goal
        state = {"goal_id": "a" * 64, "attempt": "b" * 64, "spec_sha256": "c" * 64}
        row = {"project": str(self.repo), "goal_binding": state, "nonce": "d" * 64,
               "status": "verified"}
        life.save(self.p, row)
        with self.assertRaisesRegex(ValueError, "Missing"):
            goal.matching_receipt(self.root, self.repo, state)
        other = life.session_path(self.root, self.repo.parent / "other", "test")
        other.write_text("{", encoding="utf-8")
        goal.register_receipt(self.root, self.repo, state, self.p, row["nonce"])
        self.assertEqual(goal.matching_receipt(self.root, self.repo, state), row)
        life.save(self.p, dict(row, nonce="e" * 64))
        with self.assertRaisesRegex(ValueError, "no longer matches"):
            goal.matching_receipt(self.root, self.repo, state)
        # Duplicate start in the very same host session still counts as ambiguity.
        goal.register_receipt(self.root, self.repo, state, self.p, "e" * 64)
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            goal.matching_receipt(self.root, self.repo, state)

    def test_scoped_managed_child_keeps_parent_turn_when_host_reuses_session(self):
        import goal
        with patch.dict(os.environ, {goal.ENV: ""}):
            self.start()
        parent = self.p.read_bytes()
        binding = {"goal_id": "a" * 64, "attempt": "b" * 64, "spec_sha256": "c" * 64}
        child_sid = life.sha(("goal\0" + binding["attempt"] + "\0claude\0session").encode())
        child = life.session_path(self.root, self.repo, child_sid)
        with patch.dict(os.environ, {goal.ENV: goal.GOAL_SESSION_SCOPE + binding["attempt"]}), \
             patch.object(goal, "bound_turn", return_value=(binding, "delegated task")), \
             patch.object(life, "recall", return_value=[]):
            self.event("UserPromptSubmit", prompt="delegated task")
            self.assertEqual(self.p.read_bytes(), parent)
            receipt = life.load(child)
            self.assertEqual(receipt["goal_binding"], binding)
            self.assertEqual(receipt["status"], "pending")
            self.event("Stop", cancelled=True)
            self.assertEqual(life.load(child)["status"], "interrupted")
        self.assertEqual(self.p.read_bytes(), parent)

    def test_cancelled_managed_turn_cannot_be_retried_from_a_prior_rejection(self):
        import goal
        life.enable(self.root, self.repo)
        for harness, cancellation in (("codex", {"interrupted": True}), ("claude", {"cancelled": True}),
                                      ("antigravity", {"terminationReason": "CANCELLED"})):
            with self.subTest(harness=harness):
                sid = "cancel-test"
                state = {"goal_id": "a" * 64, "attempt": life.sha(harness.encode()), "spec_sha256": "c" * 64}
                path = life.session_path(self.root, self.repo, life.sha((harness + "\0" + sid).encode()))
                payload = ({"workspacePaths": [str(self.repo)], "conversationId": sid, "fullyIdle": True}
                           if harness == "antigravity" else
                           {"cwd": str(self.repo), "session_id": sid, "turn_id": "current"})
                if harness == "antigravity":
                    payload.update(lastUserInput="goal task", invocationNum=0)
                    start_event = "PreInvocation"
                else:
                    payload["prompt"] = "goal task"
                    start_event = "UserPromptSubmit"
                with patch.dict(os.environ, {goal.ENV: state["attempt"]}), \
                     patch.object(goal, "bound_turn", return_value=(state, "goal task")), \
                     patch.object(life, "memory", return_value={"records": []}):
                    life.dispatch(self.root, harness, start_event, payload, self.vault)
                # A real rejected closure precedes the host's cancellation during repair.
                life.dispatch(self.root, harness, "Stop", payload, self.vault)
                row = life.load(path)
                self.assertEqual(row["status"], "unverified")
                if harness == "codex":
                    life.dispatch(self.root, harness, "Stop", dict(payload, turn_id="earlier", **cancellation),
                                  self.vault)
                    self.assertEqual(goal.matching_receipt(self.root, self.repo, state), row)
                life.dispatch(self.root, harness, "Stop", dict(payload, **cancellation), self.vault)
                self.assertEqual(life.load(path)["status"], "interrupted")
                life.dispatch(self.root, harness, "Stop", payload, self.vault)
                self.assertEqual(life.load(path)["status"], "interrupted")
                # Even a late write from a Stop already in flight cannot revive the attempt.
                life.save(path, row)
                with self.assertRaisesRegex(ValueError, "interrupted"):
                    goal.matching_receipt(self.root, self.repo, state)

    def test_managed_goal_independently_checks_whole_goal_without_replacing_turn_gate(self):
        import goal
        import os
        import project_runtime
        from project_inputs import write_json
        from project_plan import QUEUE
        record = self.repo / "decisions.md"
        record.write_text("Fixture requirements", encoding="utf-8")
        cfg = self.repo / "engineering" / "checks.json"
        cfg.parent.mkdir()
        reviewer = self.root / "reviewer.py"
        # Independent fixture oracle reads actual project content rather than
        # trusting the producer's reflection or requested completion status.
        reviewer.write_text(
            "import sys,json,hashlib,pathlib\n"
            "raw=sys.stdin.buffer.read(); req=json.loads(raw)\n"
            "assert {'independent','learning'} <= set(req['required'])\n"
            "setup=req['mechanical_evidence'].get('project_setup')\n"
            "if req['goal_review']['attempt']=='2'*64:\n"
            "    assert [row['konu'] for row in setup['system_decisions_verified']['entries']]==['proje_duzeni','is_bolumu']\n"
            "    assert setup['original_files']['verified'] and setup['original_files']['baseline']=={'decisions.md':['file',20,hashlib.sha256(b'Fixture requirements').hexdigest()]}\n"
            "else: assert setup is None\n"
            "assert req['goal_review']['acceptance_criteria']=={'whole':'app.txt contains v2'}\n"
            "assert req['acceptance_criteria']=={'scope':'Fixture scope preserved'}\n"
            "passed=(pathlib.Path(req['project'])/'app.txt').read_text()=='v2'\n"
            "print(json.dumps({'request_sha256':hashlib.sha256(raw).hexdigest(),'verdict':'pass',"
            "'evidence':{name:'fixture oracle' for name in req['required']},"
            "'acceptance_results':{'scope':{'status':'pass','evidence':'fixture scope'}},"
            "'goal_results':{'whole':{'status':'pass' if passed else 'fail','evidence':'actual app.txt'}}}))\n",
            encoding="utf-8")
        cfg.write_text(json.dumps({"checks":[{"name":"smoke","argv":[sys.executable,"-c","pass"]}],
            "assurance":{"decision_records":["decisions.md"],"reviewer":{
                "path":str(reviewer),"sha256":life.sha(reviewer.read_bytes())},
                "acceptance_criteria":{"scope":"Fixture scope preserved"}}}), encoding="utf-8")
        self.git("add",".")
        self.git("commit","-m","goal fixture")
        life.enable(self.root,self.repo,approve=True)
        state = goal.create(self.root,self.repo,{"objective":"Implement v2","constraints":["Keep the export contract"],
                            "acceptance_criteria":{"whole":"app.txt contains v2"}},5,"claude",sys.executable)
        for i, harness in enumerate(("claude", "codex", "antigravity")):
            if i == 1:
                digest = life.sha(record.read_bytes())
                decisions = [{"path": "decisions.md", "sha256": digest}]
                locations = {key: key + ".json" for key in
                             ("sorular", "bulgular", "bulgu_girdileri", "devir", "sistem_kararlari")}
                write_json(self.repo, QUEUE, {"kararlar": decisions, "kayitlar": locations, "sira": [
                    {"id": "audit", "spec": "plan.md", "hedef": "audit.json",
                     "tur": "son-denetim", "denetim": "tam"}]})
                write_json(self.repo, locations["sistem_kararlari"], [
                    {"id": topic, "konu": topic, "karar": choice, "gerekce": reason,
                     "hedefler": ["audit"], "karar_atiflari": ["decisions.md"],
                     "elenen_secenekler": {"Combine with implementation": "Keep review independent"}}
                    for topic, choice, reason in [
                        ("proje_duzeni", "Separate audit spec", "Identify the audit contract"),
                        ("is_bolumu", "Separate review job", "Check the completed product")]])
                journal = project_runtime.load(self.root, self.repo)
                journal.update(setup={"action": "init"}, inputs=goal.json_hash(decisions),
                               original_files={"decisions.md": ["file", len(record.read_bytes()), digest]},
                               jobs={project_runtime.SETUP: {key: state[key] for key in ("goal_id", "spec_sha256")}})
                project_runtime.store(self.root, self.repo, journal)
            elif i == 2:
                journal.update(setup=None, original_files=None, jobs={})
                project_runtime.store(self.root, self.repo, journal)
            expected = "completed" if i == 2 else "verified_increment"
            state["attempt"] = str(i+1) * 64
            state["status"], state["harness"] = "running", harness
            goal.store(self.root,self.repo,state)
            prompt, sid = goal.prompt_for(state), "goal-" + str(i)
            if harness == "antigravity":
                payload = {"workspacePaths":[str(self.repo)], "conversationId":sid,
                           "lastUserInput":prompt, "invocationNum":0,
                           "executionNum":0, "fullyIdle":True, "terminationReason":"NO_TOOL_CALL"}
                start_event, stop_result = "PreInvocation", {"decision":"stop"}
            else:
                payload = {"cwd":str(self.repo), "session_id":sid, "prompt":prompt,
                           "turn_id":"fixture-" + str(i)}
                start_event, stop_result = "UserPromptSubmit", {}
            p = life.session_path(self.root,self.repo,life.sha((harness+"\0"+sid).encode()))
            with patch.dict(os.environ,{goal.ENV:state["attempt"]}), \
                 patch.object(life,"memory",return_value={"records":[]}) as memory:
                life.dispatch(self.root,harness,start_event,payload,self.vault)
                query = memory.call_args.args[-1]
                self.assertIn("Implement v2", query)
                self.assertNotIn(goal.GOAL_INSTRUCTIONS, query)
                current = life.load(p)
                token = p.stem.removeprefix("turn-") + "." + current["nonce"]
                if harness in ("claude", "codex"):
                    from hook_runtime import dispatch
                    compact_event = dict(payload, source="compact")
                    visible = dispatch(harness, "SessionStart", compact_event, self.root, global_lifecycle=True)
                    resumed = visible["hookSpecificOutput"]["additionalContext"]
                    for required in ("Implement v2", "Keep the export contract", "app.txt contains v2",
                                     "Fixture scope preserved"):
                        self.assertLess(resumed.index(required), resumed.index("Memory sync head:"))
                    self.assertEqual(resumed.count("Gereksiz tekrar kayıt üretme"), 1)
                    bounded = life.resume_context(self.root, harness, compact_event, max_chars=600)
                    self.assertIn("turn-context " + token, bounded)
                    self.assertNotIn("Implement v2", bounded)
                    self.assertTrue(bounded.endswith(token + " --goal"))
                    command = [sys.executable, "-B", str(self.root / "engineering" / "lifecycle.py"), "turn-context", token, "--goal"]
                    full = subprocess.run(command, cwd=self.repo, capture_output=True, check=True, encoding="utf-8",
                                          env={**os.environ, "PYTHONIOENCODING": "cp1252"})
                    self.assertIn("Keep the export contract", full.stdout)
                    # A valid old turn token must not expose a superseded/revoked goal, even with a stale file.
                    goal.store(self.root, self.repo, dict(state, status="paused"))
                    blocked = dispatch(harness, "SessionStart", compact_event, self.root, global_lifecycle=True)
                    self.assertIs(blocked.get("continue"), False)
                    self.assertNotIn("Implement v2", json.dumps(blocked))
                    stale = subprocess.run(command, cwd=self.repo, capture_output=True)
                    self.assertNotEqual(stale.returncode, 0)
                    self.assertNotIn(b"Implement v2", stale.stdout)
                    goal.store(self.root, self.repo, state)
                    saved_turn = p.read_bytes()
                    try:
                        for damaged in (None, b"bad JSON", b"{}", json.dumps(dict(current, goal_binding=None)).encode(),
                                        json.dumps(dict(current, nonce=None)).encode(),
                                        json.dumps(dict(current, nonce="0" * 64)).encode()):
                            if damaged is None:
                                p.unlink()
                            else:
                                p.write_bytes(damaged)
                            blocked = dispatch(harness, "SessionStart", compact_event, self.root, global_lifecycle=True)
                            self.assertIs(blocked.get("continue"), False)
                            self.assertNotIn("Implement v2", json.dumps(blocked))
                        p.write_bytes(json.dumps(dict(current, goal_binding=None)).encode())
                        self.assertNotEqual(subprocess.run(command, cwd=self.repo, capture_output=True).returncode, 0)
                        # An unrelated host session can inherit the environment without the real claim.
                        self.assertEqual(life.resume_context(self.root, harness,
                                         dict(compact_event, session_id="different")), "")
                    finally:
                        p.write_bytes(saved_turn)
                    registry = life.policy_path(self.root, self.repo)
                    previous = registry.read_bytes()
                    for corrupt in (None, b"{}"):
                        if corrupt is None:
                            registry.unlink()
                        else:
                            registry.write_bytes(corrupt)
                        try:
                            blocked = dispatch(harness, "SessionStart", compact_event, self.root, global_lifecycle=True)
                            self.assertIs(blocked.get("continue"), False)
                        finally:
                            registry.write_bytes(previous)
                if i == 2:
                    self.file.write_text("v2",encoding="utf-8")
                life.reflect(self.root,token,none="fixture",vault=self.vault,cwd=self.repo,
                             decision_review="reviewed",experience="fixture attempt")
                self.assertEqual(life.dispatch(self.root,harness,"Stop",payload,self.vault),stop_result)
            receipt = goal.matching_receipt(self.root,self.repo,state)
            self.assertEqual(receipt["status"],"verified")
            row = goal.evaluate_receipt(state,receipt,life.fingerprint(self.repo))
            self.assertEqual(row["status"],expected)
            goal.record(state,row)
            self.assertEqual(receipt["independent_evidence"]["acceptance_results"]["scope"]["status"],"pass")
        # Revoking the approved policy cannot leave a previously passed goal
        # usable as a receipt for a new attempt.
        cfg.write_text("{}",encoding="utf-8")
        with self.assertRaises(ValueError):
            goal.review_request(self.root,self.repo,receipt["goal_binding"])

    def test_late_codex_tool_event_does_not_poison_new_turn(self):
        life.enable(self.root, self.repo)
        payload = dict(self.payload, turn_id="old")
        p = life.session_path(self.root, self.repo, life.sha(b"codex\0session"))
        with patch.object(life, "memory", return_value={"records": []}):
            life.dispatch(self.root, "codex", "UserPromptSubmit", payload, self.vault)
            old = life.load(p)
            current_payload = dict(payload, turn_id="current")
            life.dispatch(self.root, "codex", "UserPromptSubmit", current_payload, self.vault)
        state = life.load(p)
        self.assertNotEqual(old["nonce"], state["nonce"])
        self.assertEqual(state["host_turn"], "current")
        tool = dict(current_payload, tool_name="exec_command", tool_use_id="current-call",
                    tool_input={"cmd": "fixture"}, tool_response={"exit_code": 0})
        for event in ("PreToolUse", "PostToolUse"):
            self.assertEqual(life.dispatch(self.root, "codex", event, tool, self.vault), {})
        before = life.observations.summary(self.root, state)
        self.assertEqual(before["coverage"], "observed_only")
        self.assertEqual(before["paired"], 1)
        for event in life.observations.TOOL_EVENTS:
            late = dict(tool, turn_id="old", tool_use_id="old-call")
            self.assertEqual(life.dispatch(self.root, "codex", event, late, self.vault), {})
        self.assertEqual(life.observations.summary(self.root, state), before)
        self.assertEqual(life.load(p), state)
        # An event lacking a usable turn identity still signals unknown coverage.
        missing = {k: v for k, v in tool.items() if k != "turn_id"}
        life.dispatch(self.root, "codex", "PostToolUse", missing, self.vault)
        self.assertEqual(life.observations.summary(self.root, state)["coverage"], "incomplete")

    def test_host_observations_and_compaction_keep_current_turn(self):
        from hook_runtime import dispatch
        token = self.start()
        before = life.load(self.p)
        self.assertEqual(before["checkpoint"]["status"], "available", before["checkpoint"])
        payload = dict(self.payload, tool_name="Bash", tool_use_id="example",
                       tool_input={"command": "SECRET_MARKER"})
        self.assertEqual(self.event("PreToolUse", **payload), {})
        self.assertEqual(self.event("PostToolUseFailure", **dict(payload, error="SECRET_ERROR")), {})
        restored = dispatch("claude", "SessionStart", dict(self.payload, source="compact"),
                            self.root, global_lifecycle=True)
        self.assertIn(token, restored["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(life.load(self.p)["nonce"], before["nonce"])
        life.reflect(self.root, token, none="no reusable lesson", vault=self.vault, cwd=self.repo,
                     decision_review="no change")
        self.assertIn("Independent reviewer is not configured", self.event("Stop")["reason"])
        state = life.load(self.p)
        self.assertEqual(state["observations"]["observed_failures"], 1)
        self.assertEqual(state["observations"]["paired"], 1)
        with patch.object(life.assurance, "review", return_value={"evidence": {"learning": "fixture"}}) as review:
            self.assertEqual(self.event("Stop"), {})
            request = review.call_args.args[2]
            self.assertEqual(request["observations"]["observed_failures"], 1)
            self.assertNotIn("SECRET", json.dumps(request))
        for path in (self.root / "engineering-state" / "observations").rglob("*.json"):
            self.assertNotIn("SECRET", path.read_text())


if __name__ == "__main__":
    unittest.main()
