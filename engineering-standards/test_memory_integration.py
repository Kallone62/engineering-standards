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


if __name__ == "__main__":
    unittest.main()
