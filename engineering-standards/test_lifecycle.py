"""Legacy discovery and dotted test names; implementations live in tests/lifecycle."""
from pathlib import Path
import sys
import unittest

_root = str(Path(__file__).resolve().parent.parent)
if _root not in sys.path:
    sys.path.insert(0, _root)

from tests.lifecycle import test_storage, test_state_machine, test_memory, test_gates, test_evaluation, test_campaigns
from tests.lifecycle.test_review_evidence import ReviewEvidenceTests
from tests.lifecycle.test_understanding_gate import UnderstandingGate
from tests.lifecycle.test_angles_gate import AnglesGate


class LifecycleTests(test_storage.StorageTests, test_state_machine.StateMachineTests, test_memory.MemoryTests, test_gates.GatesTests, test_evaluation.EvaluationTests, test_campaigns.CampaignsTests):
    """Run the same lifecycle suite once under its original test IDs."""


if __name__ == "__main__":
    unittest.main()
