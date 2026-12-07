import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import zipfile
import install_memory as memory


class MemoryTests(unittest.TestCase):
    def test_private_repo_rejects_public(self):
        with patch.object(memory, "run") as run:
            run.return_value.stdout = '{"nameWithOwner":"owner/engineering-memory","visibility":"PUBLIC"}'
            with self.assertRaises(ValueError):
                memory.private_repo("owner/engineering-memory")

    def test_private_repo_accepts_exact_private_repo(self):
        with patch.object(memory, "run") as run:
            run.return_value.stdout = '{"nameWithOwner":"owner/engineering-memory","visibility":"PRIVATE"}'
            memory.private_repo("owner/engineering-memory")

    def test_archive_traversal_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = root / "bad.zip"
            target = root / "extract"
            target.mkdir()
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("../outside.txt", "bad")
            with self.assertRaises(ValueError):
                memory.extract_package(archive, target)
            self.assertFalse((root / "outside.txt").exists())

    def test_existing_companion_engine_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            vault = Path(temp)
            (vault / "beyin.py").write_text("# existing engine", encoding="utf-8")
            with self.assertRaises(ValueError):
                memory.install_engine(vault)
            (vault / ".beyin-exclusions.json").write_text(
                '{"excluded_components":["agents_block"]}', encoding="utf-8")
            memory.install_engine(vault)

    def test_scope_is_separate(self):
        self.assertIn("Kişisel hafızamdan ayrıdır", memory.README)
        self.assertIn("!/knowledge/concepts/*.md", memory.IGNORE)
        self.assertNotIn("!/.claude/", memory.IGNORE)


if __name__ == "__main__":
    unittest.main()
