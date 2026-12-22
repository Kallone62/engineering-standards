"""Opt-in smoke test against the exact pinned upstream engine, not a mock."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import install_memory
import lifecycle


@unittest.skipUnless(os.environ.get("ENGINEERING_MEMORY_INTEGRATION") == "1",
                     "requires download of pinned upstream release")
class RealMemoryTests(unittest.TestCase):
    def test_create_recall_update(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            vault = base / "engineering-memory"
            vault.mkdir()
            (vault / ".engineering-memory.json").write_text(
                '{"schema":1,"repository":"synthetic/engineering-memory"}', encoding="utf-8")
            install_memory.install_engine(vault)
            source = "knowledge/concepts/synthetic-regression.md"
            request = base / "request.json"
            request.write_text(json.dumps({
                "source": source,
                "text": "Synthetic invariant: zebrastack regression requires a failing negative control.",
                "metadata": {"kind": "fact", "visibility": "internal"}
            }), encoding="utf-8")
            result = subprocess.run([sys.executable, str(vault / "beyin.py"), "note-create",
                                     "--file", str(request)], cwd=vault, capture_output=True,
                                    encoding="utf-8", timeout=60,
                                    env={**os.environ, "BEYIN_UPDATES_OFF": "1"})
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(source, lifecycle.notes(vault))
            hits = lifecycle.recall(vault, "zebrastack regression negative control")
            self.assertTrue(any(hit["source"] == source for hit in hits), hits)
            note = lifecycle.memory(vault, "note-read", source, "--must-exist")
            self.assertEqual(note["source"], source)
            self.assertIn("zebrastack", note["content"])
            request.write_text(json.dumps({"source": source, "expected_sha256": note["sha256"],
                "edits": [{"old": "failing negative control", "new": "independent negative control"}]}),
                encoding="utf-8")
            updated = lifecycle.memory(vault, "note-edit", "--file", str(request))
            reread = lifecycle.memory(vault, "note-read", source, "--must-exist")
            self.assertIn("independent negative control", reread["content"])
            self.assertNotEqual(note["sha256"], reread["sha256"])

            # Real installed motor through the workspace submission path.
            # Synthetic local policy/reviewer/sync are test doubles, not live AI or GitHub.
            root = base / "standards"
            root.mkdir()
            project = base / "project"
            project.mkdir()
            def git(*args):
                subprocess.run(["git", "-C", str(project), *args], check=True, capture_output=True)
            git("init")
            git("config", "user.name", "Fixture")
            git("config", "user.email", "test@example.invalid")
            git("config", "commit.gpgsign", "false")
            (project / "app.txt").write_text("fixture")
            git("add", "app.txt")
            git("commit", "-m", "base")
            project = project.resolve()
            lifecycle.enable(root, project)
            p = lifecycle.state_dir(root) / ("turn-" + "a" * 64 + ".json")
            def begin(nonce):
                state = {"project": str(project), "nonce": nonce, "status": "pending",
                         "recall_ok": True, "before": lifecycle.fingerprint(project),
                         "notes_before": lifecycle.notes(vault), "reflection": None}
                lifecycle.save(p, state)
                return "a" * 64 + "." + nonce
            token = begin("b" * 64)
            new_source = "knowledge/concepts/synthetic-submission.md"
            content = ("# Synthetic learning\n\nStatus: hypothesis\nOrigin: experience\n"
                       "Evidence: synthetic submission fixture\nScope: synthetic test\n"
                       "Limits: not a production finding\n")
            proposal = {"decision_review": "fixture", "experience": "synthetic test",
                        "notes": [{"source": new_source, "text": content}]}
            lifecycle.submit(root, token, proposal, project)
            self.assertFalse((vault / new_source).exists())
            state = lifecycle.apply_submission(root, project, p, lifecycle.load(p), vault,
                                               lifecycle.fingerprint(project))
            self.assertIn(new_source, state["reflection"]["notes"])
            new_note = lifecycle.memory(vault, "note-read", new_source, "--must-exist")
            self.assertIn("synthetic submission fixture", new_note["content"])
            # A retry cannot duplicate the creation.
            again = lifecycle.apply_submission(root, project, p, lifecycle.load(p), vault,
                                               lifecycle.fingerprint(project))
            self.assertEqual(state["submission_sha256"], again["submission_sha256"])
            # After a rejected review the same turn resubmits its own note as a whole new text.
            proposal["notes"][0]["text"] = content.replace("submission fixture", "corrected ığüşöç fixture")
            lifecycle.submit(root, token, proposal, project)
            state = lifecycle.apply_submission(root, project, p, lifecycle.load(p), vault,
                                               lifecycle.fingerprint(project))
            new_note = lifecycle.memory(vault, "note-read", new_source, "--must-exist")
            self.assertIn("corrected ığüşöç fixture", new_note["content"])
            self.assertNotIn("submission fixture", new_note["content"])
            self.assertEqual(new_note["content"].count("# Synthetic learning"), 1)
            self.assertEqual(state["reflection"]["notes"][new_source], new_note["sha256"])
            # A later turn does not own the note and must edit it by version.
            token = begin("d" * 64)
            lifecycle.submit(root, token, dict(proposal, notes=[{"source": new_source, "text": content}]), project)
            with self.assertRaisesRegex(ValueError, "already exists"):
                lifecycle.apply_submission(root, project, p, lifecycle.load(p), vault, lifecycle.fingerprint(project))
            token = begin("c" * 64)
            proposal = {"decision_review": "fixture", "experience": "synthetic test edit",
                        "notes": [{"source": new_source, "expected_sha256": new_note["sha256"],
                                   "edits": [{"old": "synthetic corrected ığüşöç fixture", "new": "synthetic revised fixture"}]}]}
            lifecycle.submit(root, token, proposal, project)
            state = lifecycle.apply_submission(root, project, p, lifecycle.load(p), vault,
                                               lifecycle.fingerprint(project))
            self.assertIn(new_source, state["reflection"]["notes"])
            self.assertIn("synthetic revised fixture",
                          lifecycle.memory(vault, "note-read", new_source, "--must-exist")["content"])


if __name__ == "__main__":
    unittest.main()
