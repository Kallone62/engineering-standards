"""Owner-only preparation of this repository's existing lifecycle acceptance contract."""
import argparse
import json
import os
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parent.parent
RECORDS = (".github/architecture-review.json", "docs/repository-policy.md")


def prepare(config, criteria):
    if not isinstance(config, dict) or not config.get("checks"):
        raise ValueError("Configure existing approved technical checks first")
    # Copy JSON data so preview cannot mutate the caller's configuration.
    result = json.loads(json.dumps(config))
    assurance = result.get("assurance")
    if not isinstance(assurance, dict) or not assurance.get("reviewer"):
        raise ValueError("Configure the existing independent reviewer first")
    records = assurance.get("decision_records")
    if not isinstance(records, list) or not records:
        raise ValueError("Configure existing project decision records first")
    existing = assurance.setdefault("acceptance_criteria", {})
    if not isinstance(existing, dict):
        raise ValueError("Invalid existing acceptance criteria")
    for key, value in criteria.items():
        if key in existing and existing[key] != value:
            raise ValueError("Existing criterion conflicts; owner must reconcile: " + key)
        existing[key] = value
    for name in RECORDS:
        if name not in records:
            records.append(name)
    if len(existing) > 24 or len(records) > 32:
        raise ValueError("Existing lifecycle contract capacity exceeded")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Owner explicitly prepares local checks.json")
    args = parser.parse_args()
    path = ROOT / "engineering" / "checks.json"
    if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
        raise ValueError("Expected existing local engineering/checks.json")
    raw = path.read_bytes()
    current = json.loads(raw.decode("utf-8"))
    criteria = json.loads((ROOT / RECORDS[0]).read_text(encoding="utf-8"))
    desired = prepare(current, criteria)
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
