"""Owner-only preparation of this repository's existing lifecycle acceptance contract."""
import argparse
import json
import os
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parent.parent
# The owner runs this from a trusted source checkout; reuse the installed
# hook's project-contract logic rather than maintain a parallel policy.
import sys
sys.path.insert(0, str(ROOT / "engineering-standards"))
from hook_runtime import prepare_project_acceptance


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Owner explicitly prepares local checks.json")
    args = parser.parse_args()
    path = ROOT / "engineering" / "checks.json"
    if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
        raise ValueError("Expected existing local engineering/checks.json")
    raw = path.read_bytes()
    current = json.loads(raw.decode("utf-8"))
    desired = prepare_project_acceptance(ROOT, current)
    if desired == current:
        print("Architecture criteria present. Verify existing lifecycle approval.")
        return 0
    if not args.apply:
        print("Architecture criteria missing. Owner: review and run with --apply, then approve checks.")
        return 1
    # Preserve unrelated checks/reviewer/criteria and do not approve new policy.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        tmp = Path(handle.name)
        handle.write((json.dumps(desired, ensure_ascii=True, indent=2) + "\n").encode("utf-8"))
    try:
        if path.read_bytes() != raw:
            raise ValueError("Concurrent configuration change")
        tmp.chmod(path.stat().st_mode)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    print("Prepared only. Owner must run lifecycle.py enable --approve-checks.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
