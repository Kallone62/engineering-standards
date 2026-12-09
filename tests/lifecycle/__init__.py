"""Focused lifecycle tests, runnable from the repository root."""
from pathlib import Path
import sys

_engine = str(Path(__file__).resolve().parents[2] / "engineering-standards")
if _engine not in sys.path:
    sys.path.insert(0, _engine)
