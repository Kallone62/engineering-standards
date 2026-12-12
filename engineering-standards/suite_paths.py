"""Filesystem boundary for evaluation suite manifests."""
import os
from pathlib import Path
import tempfile


def _windows_volume(drive):
    """Compare DOS and extended-length spellings of the same Windows volume."""
    drive = os.path.normcase(drive).removeprefix("\\\\?\\")
    if drive.startswith("unc\\"):
        return "\\\\" + drive.removeprefix("unc\\")
    return drive


def suite_path(path):
    """Return the canonical file path only if it is below a local suite root."""
    real = os.path.realpath(path, strict=True)
    for directory in (Path.home(), tempfile.gettempdir()):
        root = os.path.realpath(directory)
        if os.name == "nt":
            drive, _ = os.path.splitdrive(real)
            root_drive, root_tail = os.path.splitdrive(root)
            # Align volume spelling only. Directory names can be case-sensitive.
            if _windows_volume(drive) == _windows_volume(root_drive):
                root = drive + root_tail
        if real == root:
            continue
        root = root.rstrip(os.sep)
        if real.startswith(root + os.sep):
            return real
    raise ValueError("Suite path must be under the home or temporary directory")
