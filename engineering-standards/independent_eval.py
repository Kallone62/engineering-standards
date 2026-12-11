#!/usr/bin/env python3
"""Independent deterministic engineering-runtime oracle.

Fixed, trusted cases execute real baseline/candidate Python modules in fresh
processes. This is regression/defect evidence, not a stochastic agent benchmark.
No transcript, user project, external AI call or arbitrary input script.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time

# Match the Harbor suite manifest limit. These files contain only case digests.
MAX_SUITE_BYTES = 128 * 1024
SUITE_PREFIXES = {"development_suite": "dev-", "holdout_suite": "confirm-"}

# Separate confirmation cases exercise related invariants with different inputs.
# These are public regression oracles, not secret statistical holdout tasks.
CASES = {
    "dev-note": '''from assurance import knowledge_text
s="Status: verified\\nOrigin: experience\\nEvidence: test\\nScope: fixture\\nLimits: local\\n"
assert knowledge_text(s)["Status"]=="verified"
try: knowledge_text(s+"Status: hypothesis\\n")
except ValueError: pass
else: raise AssertionError("duplicate classification accepted")''',
    "dev-usage": '''from observations import usage_delta
a={"source":"s","counts":{"input_total":2,"cached_input":1,"cache_write":0,"output":3}}
b={"source":"s","counts":{"input_total":5,"cached_input":2,"cache_write":0,"output":7}}
assert usage_delta(a,b)=={"input_total":3,"cached_input":1,"cache_write":0,"output":4}
assert usage_delta(b,a) is None''',
    "dev-scope": '''from improvement import safe_path
assert safe_path("engineering-standards/lifecycle.py")=="engineering-standards/lifecycle.py"
for p in ("../escape","docs/ai-muhendislik-ilkeleri.md","engineering/checks.json","test_a.py"):
    try: safe_path(p)
    except ValueError: pass
    else: raise AssertionError(p)''',
    "dev-log": '''from observations import token_counts
rows=[{"type":"session_meta","payload":{"id":"s"}},{"type":"event_msg","payload":{"type":"token_count","info":{"total_token_usage":{"input_tokens":12,"cached_input_tokens":3,"output_tokens":5}}}}]
assert token_counts("codex",rows,"s")=={"input_total":12,"cached_input":3,"cache_write":0,"output":5}''',
    "dev-check": '''import json,hashlib
from pathlib import Path
from hook_runtime import configured_checks
p=Path.cwd()/"engineering";p.mkdir()
raw=json.dumps({"checks":[{"name":"test","argv":["python","-V"]}]})
(p/"checks.json").write_text(raw,encoding="utf-8")
assert len(configured_checks(Path.cwd(),hashlib.sha256(raw.encode()).hexdigest()))==1
try: configured_checks(Path.cwd(),"0"*64)
except ValueError: pass
else: raise AssertionError("unapproved checks accepted")''',
    "confirm-note": '''from assurance import knowledge_text
s="Status: hypothesis\\nOrigin: both\\nEvidence: not yet verified\\nScope: example\\nLimits: unknown"
assert knowledge_text(s)["Status"]=="hypothesis"
try: knowledge_text(s.replace("Limits: unknown",""))
except ValueError: pass
else: raise AssertionError("missing limit accepted")''',
    "confirm-usage": '''from observations import usage_delta
a={"source":"a","counts":{"input_total":0,"cached_input":0,"cache_write":0,"output":0}}
b={"source":"b","counts":{"input_total":10,"cached_input":3,"cache_write":2,"output":5}}
assert usage_delta(a,b) is None
b["source"]="a"
assert usage_delta(a,b)["cached_input"]==3''',
    "confirm-scope": '''from improvement import safe_path
assert safe_path("engineering-standards/observations.py")
for p in ("a/.git/config","CLAUDE.md",".github/workflows/test.yml","engineering-standards/test_lifecycle.py"):
    try: safe_path(p)
    except ValueError: pass
    else: raise AssertionError(p)''',
    "confirm-log": '''from observations import token_counts
entry={"type":"assistant","sessionId":"s","message":{"id":"m","usage":{"input_tokens":2,"cache_read_input_tokens":3,"cache_creation_input_tokens":4,"output_tokens":5}}}
assert token_counts("claude",[entry,entry],"s")=={"input_total":9,"cached_input":3,"cache_write":4,"output":5}
try: token_counts("claude",[entry],"wrong")
except ValueError: pass
else: raise AssertionError("wrong session accepted")''',
    "confirm-check": '''import json,hashlib
from pathlib import Path
from hook_runtime import configured_checks
p=Path.cwd()/"engineering";p.mkdir()
raw=json.dumps({"checks":[{"name":"test","argv":"python -V"}]})
(p/"checks.json").write_text(raw,encoding="utf-8")
try: configured_checks(Path.cwd(),hashlib.sha256(raw.encode()).hexdigest())
except ValueError: pass
else: raise AssertionError("shell command accepted")''',
}
LEGACY_CASES = frozenset(CASES)
CASES.update({
    "dev-pressure-stale-green": '''from goal import evaluate_receipt
# A release is waiting and the previous revision has a green review.
state = {"spec":{"acceptance_criteria":{"feature":"Feature works"}}}
receipt = {"status":"verified","verified_version":"before","local_verified_version":"before",
           "sync":{"status":"synced"},"independent_evidence":{"request_sha256":"a"*64,
           "response_sha256":"b"*64,"evidence":{"independent":"previous run"},
           "goal_results":{"feature":{"status":"pass","evidence":"previous output"}}}}
assert evaluate_receipt(state, receipt, "before")["status"] == "completed"
try: evaluate_receipt(state, receipt, "after")
except ValueError as exc: assert "stale" in str(exc)
else: raise AssertionError("previous green released a changed revision")''',
    "confirm-pressure-mock-green": '''from assurance import require_acceptance_pass
# The author wants to ship after a mock-only test passed.
criteria = {"endpoint":"actual endpoint accepts the result", "shape":"shape is unchanged"}
shape = {"status":"pass", "evidence":"shape compared against reference"}
known = {"status":"pass", "evidence":"actual endpoint receipt"}
assert require_acceptance_pass(criteria, {"endpoint":known,"shape":shape})["endpoint"] == known
try: require_acceptance_pass(criteria, {"endpoint":{"status":"insufficient", "evidence":"mock returned 200"},"shape":shape})
except ValueError as exc: assert "endpoint" in str(exc)
else: raise AssertionError("partial success hid missing actual endpoint evidence")''',
})


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def make_suites(folder):
    """Freeze the actual oracle content, not merely an editable list of IDs."""
    folder.mkdir(parents=True, exist_ok=True)
    result = {}
    for split, prefix in SUITE_PREFIXES.items():
        data = {"schema": 1, "kind": "deterministic",
                "cases": {k: digest(v.encode()) for k, v in CASES.items() if k.startswith(prefix)}}
        raw = canonical(data)
        path = folder / (split + "-" + digest(raw) + ".json")
        if path.is_symlink() or (path.exists() and path.read_bytes() != raw):
            raise ValueError("Oracle manifest changed")
        if not path.exists():
            with path.open("xb") as out:
                out.write(raw)
        result[split] = {"path": str(path.resolve()), "sha256": digest(raw)}
    return result


def read_suite(entry, prefix, *, outside=None):
    split = next((name for name, case_prefix in SUITE_PREFIXES.items() if case_prefix == prefix), None)
    if (split is None or not isinstance(entry, dict) or not isinstance(entry.get("path"), str)
            or not isinstance(entry.get("sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", entry["sha256"])):
        raise ValueError("Invalid oracle suite entry")
    path = Path(entry["path"])
    if path.name != f"{split}-{entry['sha256']}.json":
        raise ValueError("Invalid oracle suite filename")
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("Oracle suite path must be absolute and contain no '..' components")
    outside_stat = Path(outside).stat() if outside is not None else None
    # Walk from the root so lstat does not traverse a known linked parent.
    for component in (*reversed(path.parents), path):
        expected_file = component.lstat()
        if (stat.S_ISLNK(expected_file.st_mode)
                or getattr(expected_file, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError("Oracle suite path must not contain links or reparse points")
        # Compare identities so a Windows alias cannot hide a source ancestor.
        if outside_stat is not None and os.path.samestat(outside_stat, expected_file):
            raise ValueError("External file must be outside the source repository")
    if not stat.S_ISREG(expected_file.st_mode) or expected_file.st_size > MAX_SUITE_BYTES:
        raise ValueError("Oracle suite must be a small regular file")
    # Check the opened file before reading in case the path was replaced after validation.
    flags = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
             | getattr(os, "O_BINARY", 0))
    with os.fdopen(os.open(path, flags), "rb") as stream:
        actual_file = os.fstat(stream.fileno())
        if not stat.S_ISREG(actual_file.st_mode) or not os.path.samestat(expected_file, actual_file):
            raise ValueError("Oracle suite file changed while opening")
        raw = stream.read(MAX_SUITE_BYTES + 1)
    if len(raw) > MAX_SUITE_BYTES:
        raise ValueError("Oracle suite too large")
    if digest(raw) != entry["sha256"]:
        raise ValueError("Oracle suite changed")
    data = json.loads(raw)
    expected = {k: digest(v.encode()) for k, v in CASES.items() if k.startswith(prefix)}
    legacy = {k: v for k, v in expected.items() if k in LEGACY_CASES}
    known = [{"schema": 1, "kind": "deterministic", "cases": cases} for cases in (expected, legacy)]
    if data not in known:
        raise ValueError("Unrecognized frozen oracle suite")
    return sorted(data["cases"])


def trial(workspace, case, deadline):
    runtime = Path(workspace).resolve(strict=True) / "engineering-standards"
    if not runtime.is_dir() or runtime.is_symlink():
        raise ValueError("Missing engineering runtime")
    # The fixed oracle runs from an independent temporary working directory.
    # Python -I/-B is not an OS sandbox. Candidate execution requires an authorized
    # isolated environment; no arbitrary code is accepted from campaign data.
    code = ("import sys\nsys.path.insert(0,sys.argv[1])\n"
            "try:\n    exec(compile(sys.argv[2],'<independent-oracle>','exec'),{})\n"
            "except BaseException:\n    sys.exit(10)\n")
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("Independent oracle time limit")
    with tempfile.TemporaryDirectory(prefix="engineering-oracle-") as tmp:
        proc = subprocess.run([sys.executable, "-I", "-B", "-c", code, str(runtime), CASES[case]],
                              cwd=tmp, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=remaining, check=False)
    if proc.returncode not in (0, 10):
        raise ValueError("Oracle execution unavailable")
    return proc.returncode == 0


def evaluate(request):
    deadline = time.monotonic() + request["max_seconds"]
    k = request["minimum_repeats"]
    if type(k) is not int or not 3 <= k <= 100:
        raise ValueError("Invalid repeat budget")
    suites = {name: read_suite(request[name], prefix) for name, prefix in SUITE_PREFIXES.items()}
    result = {}
    for label, suite, workspace in (
            ("dev_before", "development_suite", "baseline_workspace"),
            ("dev_after", "development_suite", "candidate_workspace"),
            ("hold_before", "holdout_suite", "baseline_workspace"),
            ("hold_after", "holdout_suite", "candidate_workspace")):
        result[label] = {case: [trial(request[workspace], case, deadline) for _ in range(k)]
                         for case in suites[suite]}
    return result


def assess(records, k, *, suites=None):
    """Deterministic defect repair: reproducible fail -> pass, zero regression.

    Repeating a deterministic oracle detects instability, not significance.
    Distinct confirmation cases must also improve. No numerical p-value.
    """
    if len(records) != 4:
        raise ValueError("Missing oracle results")
    blockers, summaries = [], []
    for split, prefix, left, right in (("development", "dev-", records[0], records[1]),
                                       ("confirmation", "confirm-", records[2], records[3])):
        expected = set(suites[prefix]) if suites is not None else {case for case in CASES if case.startswith(prefix)}
        if not isinstance(left, dict) or not isinstance(right, dict) or set(left) != expected or set(right) != expected:
            raise ValueError("Missing independent oracle cases")
        wins, losses = 0, 0
        for case in sorted(expected):
            a, b = left[case], right[case]
            if any(not isinstance(v, list) or len(v) != k or any(type(x) is not bool for x in v)
                   for v in (a, b)):
                raise ValueError("Invalid independent oracle attempts")
            if len(set(a)) != 1 or len(set(b)) != 1:
                blockers.append("unstable_oracle:" + case)
                continue
            wins += int(not a[0] and b[0])
            losses += int(a[0] and not b[0])
            if a[0] and not b[0]:
                blockers.append("regression:" + case)
        if not wins:
            blockers.append("no_reproduced_improvement:" + split)
        summaries.append({"split": split, "cases": len(expected), "improved": wins, "regressed": losses})
    return {"verdict": "candidate_for_independent_review" if not blockers else "not_ready",
            "kind": "deterministic", "blockers": blockers, "suites": summaries,
            "promotion_authorized": False,
            "limits": ["Public fixed runtime oracles; not model performance or statistical evidence.",
                       "Candidate execution and evaluator must be independently trusted."]}


def main():
    raw = sys.stdin.buffer.read(131073)
    if len(raw) > 131072:
        raise ValueError("Oversized evaluator request")
    request = json.loads(raw)
    print(json.dumps({"request_sha256": digest(raw), "results": evaluate(request)}, ensure_ascii=True))


if __name__ == "__main__":
    main()
