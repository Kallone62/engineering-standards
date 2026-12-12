#!/usr/bin/env python3
"""Optional native Harbor evaluator for an authorized improvement campaign.

No Harbor reimplementation. The native CLI executes frozen local tasks in
Docker, with an exact tracked source export mounted read-only. Only numerical
and structural result metadata leaves the temporary job directory.
"""
import argparse
from datetime import datetime
import hashlib
import io
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import tarfile
import tempfile
import time

from suite_paths import suite_path

MAX_BYTES = 64 * 1024 * 1024
MAX_SUITE_BYTES = 128 * 1024
MAX_FILES = 10000
SOURCE_TARGET = "/engineering-under-test"
USAGE = ("n_input_tokens", "n_cache_tokens", "n_output_tokens", "cost_usd")


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read_json(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise ValueError("Missing, linked or oversized Harbor evidence")
    raw = path.read_bytes()
    if len(raw) > MAX_BYTES:
        raise ValueError("Oversized evidence")
    return json.loads(raw.decode("utf-8-sig"))


def finite(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def dataset_identity(path):
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError("Linked dataset")
    if not path.is_dir():
        raise ValueError("Missing dataset")
    rows, total = [], 0
    for p in sorted(path.rglob("*")):
        if p.is_symlink() or not (p.is_file() or p.is_dir()):
            raise ValueError("Linked or special dataset object")
        if p.is_file():
            size = p.stat().st_size
            total += size
            if total > MAX_BYTES or len(rows) >= MAX_FILES:
                raise ValueError("Dataset exceeds local evaluation bound")
            rows.append([p.relative_to(path).as_posix(), digest(p.read_bytes())])
    tasks = sorted(p.name for p in path.iterdir() if p.is_dir())
    if not tasks or any(not (path / name / "task.toml").is_file() for name in tasks):
        raise ValueError("Dataset must contain only explicitly designed Harbor task directories")
    if any(not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", name) for name in tasks):
        raise ValueError("Invalid task name")
    return digest(canonical(rows)), tasks


def pin(path, sha256):
    p = Path(path)
    if not p.is_absolute() or any(x.is_symlink() for x in (p, *p.parents)):
        raise ValueError("Expected absolute unlinked Harbor executable")
    if not p.is_file() or p.stat().st_size > MAX_BYTES or digest(p.read_bytes()) != sha256:
        raise ValueError("Harbor executable changed")
    return p


def suite(entry):
    if (not isinstance(entry, dict) or not isinstance(entry.get("path"), str)
            or not isinstance(entry.get("sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", entry["sha256"])):
        raise ValueError("Invalid Harbor suite entry")
    path = Path(entry["path"])
    # Harbor manifests are owner-named; their identity is pinned by the digest.
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("Harbor suite path must be absolute and contain no '..' components")
    # Walk from the root so lstat does not traverse a known linked parent.
    for component in (*reversed(path.parents), path):
        expected_file = component.lstat()
        if (stat.S_ISLNK(expected_file.st_mode)
                or getattr(expected_file, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError("Harbor suite path must not contain links or reparse points")
    if not stat.S_ISREG(expected_file.st_mode) or expected_file.st_size > MAX_SUITE_BYTES:
        raise ValueError("Harbor suite must be a small regular file")
    real = suite_path(path)
    flags = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
             | getattr(os, "O_BINARY", 0))
    with os.fdopen(os.open(real, flags), "rb") as stream:
        actual_file = os.fstat(stream.fileno())
        if not stat.S_ISREG(actual_file.st_mode) or not os.path.samestat(expected_file, actual_file):
            raise ValueError("Harbor suite file changed while opening")
        raw = stream.read(MAX_SUITE_BYTES + 1)
    if len(raw) > MAX_SUITE_BYTES:
        raise ValueError("Harbor suite too large")
    if digest(raw) != entry["sha256"]:
        raise ValueError("Frozen suite changed")
    s = json.loads(raw)
    if not isinstance(s, dict) or set(s) != {"schema", "harbor", "dataset", "agent", "model", "harbor_version"} or s["schema"] != 1:
        raise ValueError("Invalid Harbor suite schema")
    exe = pin(s["harbor"]["path"], s["harbor"]["sha256"])
    dataset = Path(s["dataset"]["path"])
    if not dataset.is_absolute():
        raise ValueError("Dataset must be absolute")
    identity, tasks = dataset_identity(dataset)
    if identity != s["dataset"]["sha256"]:
        raise ValueError("Frozen tasks changed")
    for key in ("agent", "model", "harbor_version"):
        if not isinstance(s[key], str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,127}", s[key]):
            raise ValueError("Explicit agent/model/Harbor version required")
    return s, exe, dataset, tasks


def remaining(deadline):
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError("Harbor evaluation budget exhausted")
    return left


def export_source(workspace, revision, dest, deadline):
    # Use exact committed bytes, not ignored files, .git, or live client credentials.
    workspace = Path(workspace).resolve(strict=True)
    if not re.fullmatch(r"[0-9a-f]{40,64}", revision):
        raise ValueError("Invalid source revision")
    result = subprocess.run(["git", "-C", str(workspace), "rev-parse", "HEAD"],
                            capture_output=True, timeout=remaining(deadline), check=True)
    if result.stdout.decode().strip() != revision:
        raise ValueError("Workspace revision mismatch")
    with tempfile.TemporaryFile() as f:
        subprocess.run(["git", "-C", str(workspace), "archive", "--format=tar", revision],
                       stdout=f, stderr=subprocess.DEVNULL, timeout=remaining(deadline), check=True)
        if f.tell() > MAX_BYTES:
            raise ValueError("Source export too large")
        f.seek(0)
        dest.mkdir()
        with tarfile.open(fileobj=f, mode="r:") as tar:
            members = tar.getmembers()
            if len(members) > MAX_FILES:
                raise ValueError("Source export too many files")
            for member in members:
                name = PurePosixPath(member.name)
                if (name.is_absolute() or ".." in name.parts or "\\" in member.name
                        or ":" in member.name or any(x == ".git" for x in name.parts)
                        or not (member.isfile() or member.isdir())):
                    raise ValueError("Unsafe source archive object")
                target = dest.joinpath(*name.parts)
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with tar.extractfile(member) as src, target.open("xb") as out:
                        out.write(src.read())
    return dest


def config(s, dataset, export, jobs, k):
    return {"schema_version": 2, "job_name": "evaluation", "jobs_dir": str(jobs),
            "n_samples": k, "n_concurrent_trials": 1, "retry": {"max_retries": 0},
            "environment": {"type": "docker", "delete": True, "mounts": [
                {"type": "bind", "source": str(export), "target": SOURCE_TARGET, "read_only": True}]},
            "verifier": {"disable": False}, "agents": [{"name": s["agent"], "model_name": s["model"]}],
            "datasets": [{"path": str(dataset)}]}


def normalized_lock(lock, s, export, tasks, k):
    if (lock.get("schema_version") != 3 or lock.get("harbor", {}).get("version") != s["harbor_version"]
            or lock.get("n_concurrent_trials") != 1 or lock.get("retry", {}).get("max_retries") != 0):
        raise ValueError("Unmatched native Harbor lock conditions")
    entries = lock.get("trials")
    if not isinstance(entries, list) or len(entries) != len(tasks) * k:
        raise ValueError("Incomplete Harbor lock")
    hashes, task_digests, counts = [], {}, dict.fromkeys(tasks, 0)
    for row in entries:
        # Roundtrip copy; remove exactly the intentionally changed source mount.
        r = json.loads(canonical(row))
        task = r["task"]
        name, checksum = task["name"], task["digest"]
        if name not in tasks or not isinstance(checksum, str) or not checksum:
            raise ValueError("Unexpected locked task")
        if name in task_digests and task_digests[name] != checksum:
            raise ValueError("Inconsistent task content")
        task_digests[name] = checksum
        counts[name] += 1
        if r.get("agent", {}).get("name") != s["agent"] or r.get("agent", {}).get("model_name") != s["model"]:
            raise ValueError("Locked agent/model mismatch")
        env, verifier = r["environment"], r["verifier"]
        if (env.get("type") != "docker" or verifier.get("disable") is not False
                or verifier.get("environment_mode") != "separate"
                or r.get("install_only") or r.get("override_error_policy")):
            raise ValueError("Harbor requires a separate active verifier and no policy overrides")
        mounts = env.get("mounts")
        if not isinstance(mounts, list) or len(mounts) != 1:
            raise ValueError("Unexpected environment mounts")
        m = mounts[0]
        if (m.get("type") != "bind" or m.get("target") != SOURCE_TARGET
                or m.get("read_only") is not True or Path(m["source"]).resolve() != export.resolve()):
            raise ValueError("Source mount not bound to exact export")
        m["source"] = "<controlled-source-revision>"
        hashes.append(digest(canonical(r)))
    if set(task_digests) != set(tasks) or any(count != k for count in counts.values()):
        raise ValueError("Locked task set or repetition mismatch")
    return digest(canonical([lock["harbor"], lock["retry"], sorted(hashes)])), task_digests


def duration(r):
    try:
        a, b = (datetime.fromisoformat(r[key].replace("Z", "+00:00")) for key in ("started_at", "finished_at"))
        value = (b-a).total_seconds()
        return value if a.tzinfo is not None and b.tzinfo is not None and finite(value) else None
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


# Native exception types identify observed fault domains, not root causes.
# Keep unknown types unknown. See Harbor's pinned error_policy.py.
FAULT_DOMAINS = {
    "environment": {"EnvironmentStartTimeoutError", "SandboxBuildFailedError", "HealthcheckError",
                    "SandboxLikelyOutOfMemoryError", "MemoryLimitExceededError", "SSHAccessError",
                    "GKEExecStreamClosedError", "GKEPodNotFoundError", "RuntimeRequestError"},
    "agent_execution": {"AgentSetupTimeoutError", "NonZeroAgentExitCodeError", "AgentTimeoutError",
                        "ContextWindowExceededError", "OutputTokenExceededError", "ContextLengthExceededError",
                        "OutputLengthExceededError", "AgentSafetyRefusalError", "ContentPolicyViolationError"},
    "provider": {"ApiError", "ApiRateLimitError", "ApiInternalServerError", "ApiOverloadedError",
                 "ApiConnectionClosedError", "ApiResponseStalledError", "UnknownApiError", "NetworkConnectionError",
                 "ApiConnectionError", "ApiUsageLimitError", "RateLimitError", "InternalServerError",
                 "ServiceUnavailableError", "APIConnectionError", "APIError", "Timeout",
                 "AgentAuthenticationError", "ModelNotFoundError", "AuthenticationError"},
    "verifier": {"AddTestsDirError", "DownloadVerifierDirError", "VerifierTimeoutError",
                 "RewardFileNotFoundError", "RewardFileEmptyError", "VerifierOutputParseError"},
    "budget": {"BudgetExceededError"},
    "interrupted": {"CancelledError"},
}


def fault_domain(error):
    return next((name for name, types in FAULT_DOMAINS.items() if error in types), "unknown")


def trial(r):
    # Conservative: even a Harbor-valid reward with an exception is not a
    # clean experiment. Keep outcome and execution fault as separate axes.
    if r.get("schema_version", 1) != 1:
        raise ValueError("Unknown Harbor result schema")
    exceptions = [r.get("exception_info")]
    steps = r.get("step_results") or []
    if not isinstance(steps, list):
        raise ValueError("Invalid step results")
    exceptions += [x.get("exception_info") for x in steps]
    error_types = []
    for e in exceptions:
        if e is None:
            continue
        name = e.get("exception_type")
        error_types.append(name if isinstance(name, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,100}", name)
                           else "unknown")
    v = r.get("verifier_result")
    reward = (v.get("rewards") or {}).get("reward") if isinstance(v, dict) else None
    # Only explicitly binary verifier rewards are used by the existing gate.
    valid = r.get("reward_valid") is True and type(reward) in (int, float) and reward in (0, 1)
    seconds = duration(r)
    execution = "error" if error_types else "complete" if seconds is not None else "unknown"
    clean = execution == "complete" and valid and r.get("verifier_environment_mode") == "separate" and not steps
    domains = sorted({fault_domain(error) for error in error_types})
    outcome = ("pass" if reward == 1 else "task_fail") if clean else (
        "infra_error" if set(domains) & {"environment", "provider", "verifier"} else "not_checked")
    ctx = r.get("agent_result") or {}
    if not isinstance(ctx, dict):
        raise ValueError("Invalid native usage")
    usage = {k: ctx.get(k) if finite(ctx.get(k)) and
             (k == "cost_usd" or type(ctx.get(k)) is int) else None for k in USAGE}
    if (usage["n_input_tokens"] is not None and usage["n_cache_tokens"] is not None
            and usage["n_cache_tokens"] > usage["n_input_tokens"]):
        usage["n_cache_tokens"] = None
    return {"outcome": outcome, "assert_passed": bool(reward) if clean else None,
            "duration_seconds": seconds if seconds is not None else 0,
            "duration_known": seconds is not None, "execution": execution,
            "error_types": sorted(set(error_types)), "fault_domains": domains,
            "reward_valid": valid, "native_reward": reward if valid else None, "usage": usage}


def collect(job, s, export, tasks, k):
    result = read_json(job / "result.json")
    stats = result.get("stats") or {}
    if (result.get("schema_version", 1) != 1 or not result.get("finished_at")
            or result.get("n_total_trials") != len(tasks) * k
            or stats.get("n_completed_trials") != len(tasks) * k
            or stats.get("n_retries", 0) != 0):
        raise ValueError("Incomplete native Harbor job")
    lock = read_json(job / "lock.json")
    lock_hash, task_digests = normalized_lock(lock, s, export, tasks, k)
    records, ids, agent_info = {name: [] for name in tasks}, set(), None
    for p in sorted(job.glob("*/result.json")):
        if p.parent.is_symlink():
            raise ValueError("Linked trial directory")
        r = read_json(p)
        name, rid = r.get("task_name"), r.get("id")
        if name not in records or not isinstance(rid, str) or not rid or rid in ids:
            raise ValueError("Unexpected or duplicate trial")
        ids.add(rid)
        info = r.get("agent_info") or {}
        model = info.get("model_info") or {}
        identity = [info.get("name"), info.get("version"), model.get("name"), model.get("provider")]
        if not all(isinstance(x, str) and x for x in identity[:3]):
            raise ValueError("Unknown actual agent version/model")
        if agent_info is None:
            agent_info = identity
        if agent_info != identity:
            raise ValueError("Agent or model changed within run")
        checksum = r.get("task_checksum")
        if not isinstance(checksum, str) or not checksum:
            raise ValueError("Missing native task checksum")
        row = trial(r)
        row["task_checksum"] = checksum
        row["trial_id_sha256"] = digest(rid.encode())
        records[name].append(row)
    if any(len(rows) != k for rows in records.values()):
        raise ValueError("Missing or extra native trials")
    return {"schema": 1, "kind": "harbor", "k": k, "lock_sha256": lock_hash,
            "agent": agent_info, "harbor_version": s["harbor_version"],
            "task_digests": task_digests, "tasks": records}


def run_one(entry, workspace, revision, k, deadline, scratch, label):
    s, exe, dataset, tasks = suite(entry)
    folder = scratch / label
    folder.mkdir()
    export = export_source(workspace, revision, folder / "source", deadline)
    jobs = folder / "jobs"
    conf = folder / "config.json"
    conf.write_bytes(canonical(config(s, dataset, export, jobs, k)))
    # Native Harbor owns its environments, task verifiers, and result artifacts.
    # No shell; no raw output in the campaign ledger.
    with tempfile.TemporaryFile() as out:
        proc = subprocess.run([str(exe), "run", "-c", str(conf)], cwd=folder,
                              stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                              timeout=remaining(deadline), check=False)
    if proc.returncode:
        raise ValueError("Native Harbor job failed")
    suite(entry)
    result = collect(jobs / "evaluation", s, export, tasks, k)
    result["source_revision"] = revision
    result["suite_sha256"] = entry["sha256"]
    return result


def evaluate(request):
    deadline = time.monotonic() + request["max_seconds"]
    k = request["minimum_repeats"]
    if type(k) is not int or not 3 <= k <= 100:
        raise ValueError("Invalid Harbor repeat budget")
    a, b = suite(request["development_suite"]), suite(request["holdout_suite"])
    if set(a[3]) & set(b[3]) or any(a[0][key] != b[0][key] for key in ("harbor", "agent", "model", "harbor_version")):
        raise ValueError("Development and holdout are not separate comparable suites")
    with tempfile.TemporaryDirectory(prefix="engineering-harbor-") as tmp:
        scratch = Path(tmp).resolve()
        return {label: run_one(request[split], request[work], request[rev], k, deadline, scratch, label)
                for label, split, work, rev in (
                    ("dev_before", "development_suite", "baseline_workspace", "baseline"),
                    ("dev_after", "development_suite", "candidate_workspace", "candidate"),
                    ("hold_before", "holdout_suite", "baseline_workspace", "baseline"),
                    ("hold_after", "holdout_suite", "candidate_workspace", "candidate"))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-digest", type=Path)
    args = parser.parse_args()
    if args.dataset_digest:
        identity, tasks = dataset_identity(args.dataset_digest.resolve())
        print(json.dumps({"sha256": identity, "task_count": len(tasks)}))
        return
    raw = sys.stdin.buffer.read(131073)
    if len(raw) > 131072:
        raise ValueError("Oversized evaluator request")
    print(json.dumps({"request_sha256": digest(raw), "results": evaluate(json.loads(raw))}, ensure_ascii=True))


if __name__ == "__main__":
    main()
