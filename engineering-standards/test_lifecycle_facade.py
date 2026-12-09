"""Compatibility contract for imports, direct submodules and focused tests."""
import os
from pathlib import Path
import unittest
from unittest.mock import patch

import lifecycle
from lifecycle import storage, models, state_machine, gates, runner, cli, evaluation, campaigns


class FacadeTests(unittest.TestCase):
    def test_legacy_exports_resolve_to_defining_module(self):
        for name, owner in lifecycle._OWNERS.items():
            with self.subTest(name=name):
                self.assertIs(getattr(lifecycle, name), getattr(owner, name))
        self.assertEqual(lifecycle.ROOT, Path(__file__).resolve().parent.parent)
        self.assertIs(lifecycle.dispatch, runner.dispatch)
        self.assertIs(lifecycle.main, cli.main)

    def test_legacy_and_direct_patches_share_the_binding(self):
        original = storage.memory
        with patch.object(lifecycle, "memory", return_value={"records": []}) as mock:
            self.assertIs(storage.memory, mock)
            self.assertEqual(storage.memory(None), {"records": []})
            with patch.object(storage, "memory", return_value={"records": [1]}) as nested:
                self.assertIs(lifecycle.memory, nested)
            self.assertIs(lifecycle.memory, mock)
        self.assertIs(lifecycle.memory, original)
        self.assertIs(storage.memory, original)
        with patch.object(lifecycle, "ROOT", Path("fixture")):
            self.assertEqual(models.ROOT, Path("fixture"))

    def test_focused_suite_and_legacy_inventory_match(self):
        import test_lifecycle
        from tests.lifecycle import test_storage, test_state_machine, test_memory, test_gates, test_evaluation, test_campaigns
        loader = unittest.TestLoader()
        legacy = loader.getTestCaseNames(test_lifecycle.LifecycleTests)
        focused = [name for cls in (test_storage.StorageTests, test_state_machine.StateMachineTests,
                                    test_memory.MemoryTests, test_gates.GatesTests,
                                    test_evaluation.EvaluationTests, test_campaigns.CampaignsTests)
                   for name in loader.getTestCaseNames(cls)]
        self.assertEqual(len(focused), len(set(focused)))
        self.assertEqual(sorted(focused), sorted(legacy))
        # POSIX mode is the only platform-specific lifecycle case. A misplaced
        # decorator must not skip a real independent-review test on Windows.
        modes = test_storage.StorageTests.test_fingerprint_tracks_worktree_executable_mode_when_git_does
        review = test_gates.GatesTests.test_decision_and_independent_review_bound_to_version
        self.assertEqual(getattr(modes, "__unittest_skip__", False), os.name != "posix")
        self.assertFalse(getattr(review, "__unittest_skip__", False))
