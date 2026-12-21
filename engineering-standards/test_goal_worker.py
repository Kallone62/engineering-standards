"""Discovery entry for the free job gate tests; kept apart so the lifecycle suite stays short."""
from pathlib import Path
import sys
import unittest

_root = str(Path(__file__).resolve().parent.parent)
if _root not in sys.path:
    sys.path.insert(0, _root)

from tests.lifecycle.test_worker_job import WorkerJob


if __name__ == "__main__":
    unittest.main()
