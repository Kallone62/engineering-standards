"""Repository-only file-size ratchet. Inspect committed Git objects, never run candidate code."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

PY_LINES = 500
PY_BYTES = 40 * 1024
MD_BYTES = 25 * 1024


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], timeout=30)


def tree(repo, revision):
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", revision):
        raise ValueError("Expected an exact commit SHA")
    if git(repo, "rev-parse", "--verify", revision + "^{commit}").decode().strip() != revision:
        raise ValueError("Not the exact commit")
    result = {}
    for entry in git(repo, "ls-tree", "-r", "-z", "--full-tree", revision).split(b"\0"):
        if not entry:
            continue
        meta, name = entry.split(b"\t", 1)
        path = name.decode("utf-8")
        if not path.lower().endswith((".py", ".md")):
            continue
        mode, kind, oid = meta.decode("ascii").split()
        if kind != "blob" or mode not in ("100644", "100755"):
            raise ValueError("Nonregular source/document: " + repr(path))
        result[path] = oid
    return result


def measure(repo, oid):
    raw = git(repo, "cat-file", "blob", oid)
    return len(raw.decode("utf-8").splitlines()), len(raw)


def check(repo, base, candidate):
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", base) or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", candidate):
        raise ValueError("Expected exact commit SHAs")
    before, after = tree(repo, base), tree(repo, candidate)
    if subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", "--", base, candidate],
                      timeout=30, check=False).returncode != 0:
        raise ValueError("Candidate must descend from the trusted baseline")
    violations = []
    for path, oid in sorted(after.items()):
        previous = before.get(path)
        if previous == oid:
            continue
        current_lines, current_bytes = measure(repo, oid)
        old_lines, old_bytes = measure(repo, previous) if previous else (0, 0)
        python = path.lower().endswith(".py")
        line_limit = max(PY_LINES, old_lines)
        byte_limit = max(PY_BYTES if python else MD_BYTES, old_bytes)
        if python and current_lines > line_limit:
            violations.append((path, "lines", current_lines, line_limit))
        if current_bytes > byte_limit:
            violations.append((path, "bytes", current_bytes, byte_limit))
    return violations


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--base", required=True)
    parser.add_argument("--candidate", required=True)
    args = parser.parse_args()
    try:
        violations = check(args.repo.resolve(), args.base, args.candidate)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print("Size policy could not be verified: " + str(exc), file=sys.stderr)
        return 1
    for path, metric, actual, limit in violations:
        print(f"{json.dumps(path, ensure_ascii=True)}: {metric} {actual} exceeds {limit}", file=sys.stderr)
    print(f"Size policy: {len(violations)} violation(s)")
    return int(bool(violations))


if __name__ == "__main__":
    sys.exit(main())
