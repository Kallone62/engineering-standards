import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from install import BEGIN, END, NAMES, MANIFEST, block, run, startup


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.source = base / "source" / "docs"
        self.source.mkdir(parents=True)
        self.target = base / "target"
        self.target.mkdir()
        for name in NAMES:
            (self.source / name).write_text(f"# {name}\n\nv1\n", encoding="utf-8")

    def act(self, action):
        return run(action, self.target, self.source)

    def snapshot(self):
        return {p.relative_to(self.target).as_posix(): p.read_bytes()
                for p in self.target.rglob("*") if p.is_file()}

    def test_install_and_idempotence(self):
        self.act("install")
        before = self.snapshot()
        self.act("install")
        self.act("verify")
        self.assertEqual(before, self.snapshot())
        for name in NAMES:
            self.assertEqual((self.source / name).read_bytes(), before[f"engineering/{name}"])

    def test_improvement_install_update_and_integrity(self):
        self.act("install")
        manifest = self.target / MANIFEST
        old = json.loads(manifest.read_text(encoding="utf-8"))
        for name in ("experiments", "improvement", "independent_eval", "autonomy", "harbor_eval", "goal"):
            self.assertIn(name + "_sha256", old)
            p = self.target / "engineering" / (name + ".py")
            self.assertTrue(p.is_file())
            p.unlink()
            old.pop(name + "_sha256")
        manifest.write_text(json.dumps(old), encoding="utf-8")
        with self.assertRaises(ValueError):
            self.act("verify")
        self.act("update")
        self.act("verify")
        (self.target / "engineering" / "experiments.py").write_text("tampered", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.act("verify")
        with self.assertRaises(ValueError):
            self.act("update")

    def test_failed_install_restores_written_files(self):
        import install
        self.act("install")
        before=self.snapshot()
        (self.source / NAMES[0]).write_text("# changed\n",encoding="utf-8")
        (self.source / NAMES[1]).write_text("# changed too\n",encoding="utf-8")
        original=install.atomic_write
        def write(path,text):
            if path.name==NAMES[1] and text.replace("\r\n", "\n")=="# changed too\n":
                raise OSError("fixture failed write")
            return original(path,text)
        with patch.object(install,"atomic_write",side_effect=write):
            with self.assertRaises(OSError):
                self.act("update")
        self.assertEqual(self.snapshot(),before)

    def test_preserve_existing_instructions(self):
        for name in ("AGENTS.md", "CLAUDE.md", "AGENTS.override.md", "GEMINI.md"):
            (self.target / name).write_bytes(b"existing\r\n")
        self.act("install")
        for name in ("AGENTS.md", "CLAUDE.md", "AGENTS.override.md"):
            self.assertTrue((self.target / name).read_bytes().startswith(b"existing\r\n"))
        self.assertEqual((self.target / "GEMINI.md").read_bytes(), b"existing\r\n")

    def test_update_requires_explicit_action(self):
        self.act("install")
        (self.source / NAMES[0]).write_text("# Updated\n", encoding="utf-8")
        before = self.snapshot()
        with self.assertRaises(ValueError):
            self.act("install")
        self.assertEqual(before, self.snapshot())
        self.act("update")
        self.assertEqual((self.target / "engineering" / NAMES[0]).read_text(), "# Updated\n")
        self.act("verify")

    def test_old_managed_startup_requires_update_and_preserves_project_rules(self):
        entrypoint = self.target / "AGENTS.md"
        entrypoint.write_text("Project rules\n", encoding="utf-8")
        legacy = BEGIN + "\nPrevious managed startup instructions\n" + END
        with patch("install.startup", return_value=legacy):
            self.act("install")
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "run update"):
            self.act("verify")
        self.assertEqual(before, self.snapshot())
        self.act("update")
        self.act("verify")
        self.assertEqual(entrypoint.read_text(encoding="utf-8"), "Project rules\n\n" + startup() + "\n")

    def test_repository_entrypoints_match_installed_context_policy(self):
        repo = Path(__file__).resolve().parent.parent
        for name in ("AGENTS.md", "CLAUDE.md"):
            with self.subTest(name=name):
                text = (repo / name).read_text(encoding="utf-8")
                self.assertEqual(block(text), startup("docs"))

    def test_local_document_change_protected(self):
        self.act("install")
        (self.target / "engineering" / NAMES[0]).write_text("local change")
        before = self.snapshot()
        for action in ("update", "verify"):
            with self.assertRaises(ValueError):
                self.act(action)
        self.assertEqual(before, self.snapshot())

    def test_existing_unmanaged_document_protected(self):
        (self.target / "engineering").mkdir()
        (self.target / "engineering" / NAMES[-1]).write_text("local")
        before = self.snapshot()
        with self.assertRaises(ValueError):
            self.act("install")
        self.assertEqual(before, self.snapshot())

    def test_modified_startup_block_protected(self):
        self.act("install")
        p = self.target / "CLAUDE.md"
        p.write_text(p.read_text(encoding="utf-8").replace("Ortak mühendislik", "Değişik"), encoding="utf-8")
        before = self.snapshot()
        with self.assertRaises(ValueError):
            self.act("update")
        self.assertEqual(before, self.snapshot())

    def test_verify_missing_startup_and_new_override(self):
        self.act("install")
        (self.target / "AGENTS.override.md").write_text("local override")
        with self.assertRaises(ValueError):
            self.act("verify")
        self.act("update")
        self.act("verify")
        (self.target / "CLAUDE.md").unlink()
        with self.assertRaises(ValueError):
            self.act("verify")

    def test_missing_source_no_writes(self):
        (self.source / NAMES[0]).unlink()
        with self.assertRaises(ValueError):
            self.act("install")
        self.assertEqual({}, self.snapshot())

    def test_malformed_marker_no_writes(self):
        (self.target / "AGENTS.md").write_text("<!-- engineering-standards:begin -->")
        before = self.snapshot()
        with self.assertRaises(ValueError):
            self.act("install")
        self.assertEqual(before, self.snapshot())

    def test_no_uninstalled_update(self):
        for action in ("verify", "update"):
            with self.assertRaises(ValueError):
                self.act(action)
        self.assertFalse((self.target / MANIFEST).exists())


if __name__ == "__main__":
    unittest.main()
