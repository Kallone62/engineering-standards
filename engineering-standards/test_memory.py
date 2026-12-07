import tempfile
import io
import json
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

    def test_existing_engine_requires_companion_exclusion(self):
        with tempfile.TemporaryDirectory() as temp:
            vault = Path(temp)
            (vault / "beyin.py").write_text("# existing engine", encoding="utf-8")
            for value in ([], ["adapters"], "agents_block"):
                with self.subTest(exclusions=value):
                    (vault / ".beyin-exclusions.json").write_text(
                        json.dumps({"excluded_components": value}), encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "companion instructions enabled"):
                        memory.install_engine(vault)

    def test_wrong_package_hash_rejected_before_extraction_or_execution(self):
        with tempfile.TemporaryDirectory() as temp:
            vault = Path(temp)
            with patch.object(memory.urllib.request, "urlopen", return_value=io.BytesIO(b"wrong package")), \
                 patch.object(memory, "extract_package", side_effect=ValueError("extraction must not run")) as extract, \
                 patch.object(memory, "run") as run:
                with self.assertRaisesRegex(ValueError, "checksum mismatch"):
                    memory.install_engine(vault)
                extract.assert_not_called()
                run.assert_not_called()
            self.assertFalse((vault / "beyin.py").exists())

    def test_scope_is_separate(self):
        self.assertIn("Kişisel hafızamdan ayrıdır", memory.README)
        self.assertIn("!/knowledge/concepts/*.md", memory.IGNORE)
        self.assertNotIn("!/.claude/", memory.IGNORE)


if __name__ == "__main__":
    unittest.main()
