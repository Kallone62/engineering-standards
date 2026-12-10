"""Tests and synthetic fixtures for worker-scoped rule delivery."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import hook_runtime as h
from install import SOURCE, run


def write_rule_fixture(source):
    if not all((source / name).is_file() for name in h.NAMES):
        return
    docs = {name: h.read_text(source / name) for name in h.NAMES}
    folder = source / "rules"
    folder.mkdir(exist_ok=True)
    (folder / "sources.json").write_text(json.dumps(
        {"schema": 1, "documents": h.rule_hashes(docs)}), encoding="utf-8")
    (folder / "index.md").write_text("# Fixture\n\n" + "\n".join(h.RULE_CARDS[1:]),
                                     encoding="utf-8")
    for name in h.RULE_CARDS[1:]:
        text = (f"# Fixture {name}\n\nTetikleyici: fixture\n\n"
                f"<!-- excerpt: {h.NAMES[-1]} -->\n{docs[h.NAMES[-1]].rstrip(chr(10))}\n"
                "<!-- end excerpt -->\n")
        (folder / name).write_text(text, encoding="utf-8")


class ScopedRuleTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "target"
        self.root.mkdir()
        self.source = Path(temp.name) / "docs"
        shutil.copytree(SOURCE, self.source)

    def test_real_pack_exact_sources_and_card_sizes(self):
        docs = {name: h.read_text(self.source / name) for name in h.NAMES}
        pack = h.read_rule_pack(self.source, docs)
        self.assertEqual(set(pack), set(h.RULE_FILES))
        for name in h.RULE_CARDS[1:]:
            self.assertGreaterEqual(len(pack[name].encode()), 1024)
            self.assertLessEqual(len(pack[name].encode()), 3072)
        with self.assertRaises(ValueError):
            h.read_rule_pack(self.source, {**docs, h.NAMES[0]: docs[h.NAMES[0]] + "\nchanged"})

    def test_selected_output_integrity_and_role_isolation(self):
        run("install", self.root, self.source)
        folder = self.root / "engineering" / "rules"
        wanted = (folder / "testing.md").read_text(encoding="utf-8")
        self.assertEqual(h.selected_rules(self.root, ["testing.md", "testing.md"]), wanted)
        script = self.root / "engineering" / "hook_runtime.py"
        proc = subprocess.run([sys.executable, "-B", str(script), "--scoped-rules", "testing.md"],
                              capture_output=True, check=True)
        self.assertEqual(proc.stdout.decode("utf-8"), wanted)
        with self.assertRaises(ValueError):
            h.selected_rules(self.root, ["../manifest.json"])
        worker, _ = h.startup_documents(self.root, True, False)
        lead, _ = h.startup_documents(self.root, False, False)
        self.assertIn("--scoped-rules index.md", worker)
        self.assertNotIn("--scoped-rules", lead)
        for name in h.NAMES[:2]:
            self.assertNotIn(h.read_text(self.root / "engineering" / name), worker)
            self.assertIn(h.read_text(self.root / "engineering" / name), lead)
        for name in h.RULE_CARDS:
            self.assertNotIn((folder / name).read_text(encoding="utf-8"), worker)
        (folder / "testing.md").write_text(wanted.replace("Tetikleyici: ", "Tetikleyici: changed "),
                                          encoding="utf-8")
        with self.assertRaises(ValueError):
            h.selected_rules(self.root, ["testing.md"])
        for action in ("verify", "update"):
            with self.assertRaises(ValueError):
                run(action, self.root, self.source)

    def test_legacy_upgrade_and_unmanaged_file_preservation(self):
        run("install", self.root, self.source)
        folder = self.root / "engineering"
        manifest_path = folder / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        del manifest["scoped_rules_sha256"]
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        shutil.rmtree(folder / "rules")
        with self.assertRaises(ValueError):
            run("verify", self.root, self.source)
        (folder / "rules").mkdir()
        foreign = folder / "rules" / "private.md"
        foreign.write_text("unmanaged", encoding="utf-8")
        with self.assertRaises(ValueError):
            run("update", self.root, self.source)
        self.assertEqual(foreign.read_text(), "unmanaged")
        foreign.unlink()
        run("update", self.root, self.source)
        run("verify", self.root, self.source)
        self.assertTrue(h.selected_rules(self.root, ["index.md"]))

    def test_card_cannot_invent_a_rule_even_with_unchanged_source_hashes(self):
        path = self.source / "rules" / "testing.md"
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace("<!-- end excerpt -->", "Invented rule.\n<!-- end excerpt -->", 1),
                        encoding="utf-8")
        with self.assertRaises(ValueError):
            run("install", self.root, self.source)
