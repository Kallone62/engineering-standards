import json
import shutil
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from install import BEGIN, END, NAMES, MANIFEST, block, run, startup
from test_scoped_rules import write_rule_fixture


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
        write_rule_fixture(self.source)
        return run(action, self.target, self.source)

    def snapshot(self):
        return {p.relative_to(self.target).as_posix(): p.read_bytes()
                for p in self.target.rglob("*") if p.is_file()}

    def test_update_warns_only_for_changed_hook_definitions(self):
        self.act("install")
        path = self.target / ".codex/hooks.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["hooks"]["Stop"][0]["hooks"][0]["timeout"] += 1
        path.write_text(json.dumps(data), encoding="utf-8")
        message = self.act("update")
        self.assertIn("codex", message)
        self.assertIn("/hooks", message)
        self.assertNotIn("claude", message)
        self.assertNotIn("antigravity", message)
        self.assertNotIn("/hooks", self.act("update"))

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
        for name in ("experiments", "improvement", "independent_eval", "autonomy", "harbor_eval", "goal", "goal_cli",
                     "methods", "method_admission", "review_findings", "suite_paths", "project",
                     "project_plan", "project_inputs", "project_runtime", "project_repairs", "project_policy",
                     "project_workers", "project_escalation", "project_orchestrator", "project_research", "project_review", "project_modules", "project_angles", "project_shape", "project_angle_review", "project_words_review", "project_versions", "project_map", "project_day", "project_loop_git", "project_loop_copy", "project_loop_audit", "project_loop_work", "project_loops", "goal_roles", "goal_worker", "workers", "reminders"):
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

    def test_project_templates_are_installed_and_checked(self):
        self.act("install")
        files = self.snapshot()
        manifest = json.loads(files[MANIFEST])
        for name in ("project-bootstrap.md", "project-context.md", "project-spec.md", "project-handoff.md",
                     "project-questions.md", "project-repair.md", "project-icm-license.txt", "project-engine.md",
                     "worker_lanes.json", "loop-profiles.json", "workers.md", "model-astra.md", "model-opus.md", "model-sol.md",
                     "model-sonnet.md", "model-ucretsiz.md", "project-understanding.md", "project-research.md"):
            self.assertIn("engineering/" + name, files)
            self.assertIn(name + "_sha256", manifest)
        (self.target / "engineering/project-spec.md").write_text("edited", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "changed or missing: project-spec.md"):
            self.act("verify")

    def test_upgrade_lifecycle_package_before_release_module(self):
        self.act("install")
        folder = self.target / "engineering"
        manifest = folder / "manifest.json"
        previous = json.loads(manifest.read_text(encoding="utf-8"))
        previous["lifecycle_package_sha256"].pop("release.py")
        (folder / "lifecycle" / "release.py").unlink()
        manifest.write_text(json.dumps(previous), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "run update"):
            self.act("verify")
        self.act("update")
        self.act("verify")
        self.assertTrue((folder / "lifecycle" / "release.py").is_file())

    def test_upgrade_review_modules_and_reject_an_unmanaged_replacement(self):
        self.act("install")
        folder = self.target / "engineering"
        manifest = folder / "manifest.json"
        previous = json.loads(manifest.read_text(encoding="utf-8"))
        for name in ("review_evidence.py", "diagnostics.py"):
            previous["lifecycle_package_sha256"].pop(name)
            (folder / "lifecycle" / name).unlink()
        manifest.write_text(json.dumps(previous), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "run update"):
            self.act("verify")
        self.act("update")
        self.act("verify")
        (folder / "lifecycle" / "review_evidence.py").write_text("# tampered", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "package changed"):
            self.act("update")

    def test_method_manifest_is_enforced_by_campaign_runtime(self):
        from lifecycle import campaign_engine
        self.act("install")
        campaign_engine(self.target)
        (self.target / "engineering" / "methods.py").write_text("# changed", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "missing or changed: methods"):
            campaign_engine(self.target)
        with self.assertRaisesRegex(ValueError, "changed or missing: methods"):
            self.act("verify")

    def test_legacy_monolith_migrates_without_losing_state_or_user_rules(self):
        import install
        import shutil
        self.act("install")
        folder = self.target / "engineering"
        manifest = folder / "manifest.json"
        previous = json.loads(manifest.read_text(encoding="utf-8"))
        previous.pop("lifecycle_package_sha256")
        shutil.rmtree(folder / "lifecycle")
        legacy = "# Previous single-file lifecycle runtime\n"
        (folder / "lifecycle.py").write_text(legacy, encoding="utf-8")
        previous["lifecycle_sha256"] = install.digest(legacy)
        manifest.write_text(json.dumps(previous), encoding="utf-8")
        entry = self.target / "AGENTS.md"
        entry.write_text(entry.read_text(encoding="utf-8") + "\nUser project rules\n", encoding="utf-8")
        state = self.target / "engineering-state"
        state.mkdir()
        (state / "fixture.json").write_text('{"status":"pending"}', encoding="utf-8")
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "run update"):
            self.act("verify")
        self.assertEqual(self.snapshot(), before)
        self.act("update")
        self.act("verify")
        self.assertTrue((folder / "lifecycle" / "__init__.py").is_file())
        self.assertIn("User project rules", entry.read_text(encoding="utf-8"))
        self.assertEqual((state / "fixture.json").read_text(encoding="utf-8"), '{"status":"pending"}')

    def test_lifecycle_package_integrity_and_unmanaged_files(self):
        from hook_runtime import LIFECYCLE_PACKAGE_FILES
        self.act("install")
        package = self.target / "engineering" / "lifecycle"
        manifest = json.loads((self.target / MANIFEST).read_text(encoding="utf-8"))
        self.assertEqual(set(manifest["lifecycle_package_sha256"]), set(LIFECYCLE_PACKAGE_FILES))
        for name in LIFECYCLE_PACKAGE_FILES:
            with self.subTest(name=name):
                path = package / name
                raw = path.read_bytes()
                try:
                    path.write_bytes(raw + b"\n# modified\n")
                    for action in ("verify", "update"):
                        with self.assertRaises(ValueError):
                            self.act(action)
                    path.unlink()
                    with self.assertRaises(ValueError):
                        self.act("verify")
                finally:
                    path.write_bytes(raw)
        extra = package / "unmanaged.py"
        extra.write_text("# preserve", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.act("update")
        self.assertTrue(extra.is_file())
        extra.unlink()
        self.act("verify")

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

    def test_legacy_document_change_protected_before_scoped_rule_migration(self):
        self.act("install")
        folder = self.target / "engineering"
        manifest_path = folder / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        del manifest["scoped_rules_sha256"]
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        shutil.rmtree(folder / "rules")
        (folder / NAMES[0]).write_text("local legacy change", encoding="utf-8")
        before = self.snapshot()
        with self.assertRaises(ValueError):
            self.act("update")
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
