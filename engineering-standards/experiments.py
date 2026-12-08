#!/usr/bin/env python3
"""Offline comparison of native Caliper runs; no model calls or automatic promotion.

The result files can contain confidential material. Read locally; emit only
numeric outcomes and evidence hashes. A comparison is not proof that the
claimed software revision or independent task suite was actually executed.
"""
import argparse
import hashlib
import json
import math
import re
from pathlib import Path
import sys
import subprocess
import tempfile
import os

METHOD_NAMES = {"verification_strategy", "improvement_strategy", "development_directions"}
METHOD_LIMIT = 256 * 1024


def call_method(name, payload):
    """Execute technical methods outside the protected controller's process.

    This is not an OS sandbox. Campaign scope checks and independent evidence
    govern trusted candidate code; never pass secrets or holdout data here.
    """
    if name not in METHOD_NAMES:
        raise ValueError("Unknown technical method")
    path = Path(__file__).resolve().parent / "methods.py"
    if path.is_symlink() or not path.is_file() or path.stat().st_size > METHOD_LIMIT:
        raise ValueError("Technical methods unavailable")
    manifest_path = path.parent / "manifest.json"
    if manifest_path.exists() or manifest_path.is_symlink():
        from hook_runtime import read_text
        manifest = json.loads(read_text(manifest_path))
        if hashlib.sha256(read_text(path).encode()).hexdigest() != manifest.get("methods_sha256"):
            raise ValueError("Installed technical method integrity failure")
    raw = json.dumps(payload, ensure_ascii=True, allow_nan=False).encode()
    if len(raw) > METHOD_LIMIT:
        raise ValueError("Technical method input too large")
    code = ("import json,runpy,sys\n"
            "methods=runpy.run_path(sys.argv[1]); data=json.load(sys.stdin)\n"
            "print(json.dumps(methods[sys.argv[2]](data),allow_nan=False))\n")
    env = {k:v for k,v in os.environ.items() if k.upper() in ("SYSTEMROOT","WINDIR")}
    with tempfile.TemporaryDirectory(prefix="engineering-method-") as tmp, tempfile.TemporaryFile() as out:
        proc = subprocess.run([sys.executable,"-I","-B","-c",code,str(path),name],
                              cwd=tmp,input=raw,stdout=out,stderr=subprocess.DEVNULL,
                              timeout=10,check=False,env=env)
        if proc.returncode or out.tell() > METHOD_LIMIT:
            raise ValueError("Technical method returned invalid output")
        out.seek(0)
        return json.loads(out.read(METHOD_LIMIT+1))


def method_guidance(value):
    if not isinstance(value,str) or not value.strip() or len(value)>2000:
        raise ValueError("Invalid technical guidance")
    return value


MAX_BYTES = 64 * 1024 * 1024
USABLE = {"pass", "task_fail", "cheat"}
OUTCOMES = USABLE | {"judge_error", "infra_error", "timeout", "not_checked"}
# These fields describe conditions, not the intentional candidate change.
MATCH = ("spec", "k", "backend", "model", "effort", "era", "judge_backend",
         "judge_model", "judge_effort", "judge_prompt_version", "cli_version",
         "judge_cli_version", "user_customizations")


def read_result(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise ValueError("Missing, linked or oversized result file")
    with path.open("rb") as f:
        raw = f.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Oversized result file")
    return json.loads(raw.decode("utf-8-sig")), hashlib.sha256(raw).hexdigest()


def parse(data):
    if not isinstance(data, dict) or not isinstance(data.get("run"), dict):
        raise ValueError("Invalid Caliper result")
    meta = data["run"]
    k = meta.get("k")
    if type(k) is not int or not 1 <= k <= 10000:
        raise ValueError("Invalid repeat count")
    tasks = data.get("task_results")
    if not isinstance(tasks, list) or not tasks:
        raise ValueError("No Caliper task results")
    result = {}
    for task in tasks:
        tid = task.get("task_id")
        attempts = task.get("attempts")
        if (not isinstance(tid, str) or not tid or tid in result
                or not isinstance(attempts, list) or len(attempts) > k):
            raise ValueError("Invalid or duplicate task")
        rows = {}
        for a in attempts:
            n, outcome = a.get("attempt"), a.get("outcome")
            secs = a.get("duration_seconds")
            if (type(n) is not int or n < 0 or n in rows or outcome not in OUTCOMES
                    or type(secs) not in (int, float) or not math.isfinite(secs) or secs < 0):
                raise ValueError("Invalid or duplicate attempt")
            assertion = a.get("assert_passed")
            if assertion is not None and type(assertion) is not bool:
                raise ValueError("Invalid independent assertion")
            rows[n] = {"outcome": outcome, "assertion": assertion, "seconds": secs}
        result[tid] = rows
    return meta, result


def counts(attempts):
    outcomes = [a["outcome"] for a in attempts.values()]
    usable = sum(o in USABLE for o in outcomes)
    passed = outcomes.count("pass")
    return {"attempts": len(outcomes), "usable": usable, "passed": passed,
            "task_fail": outcomes.count("task_fail"), "cheat": outcomes.count("cheat"),
            "unusable": len(outcomes) - usable,
            "asserted": sum(type(a["assertion"]) is bool for a in attempts.values()),
            "success_rate": passed / usable if usable else None,
            "wall_seconds": sum(a["seconds"] for a in attempts.values())}


def compare(before, after, minimum_repeats=3):
    if type(minimum_repeats) is not int or minimum_repeats < 2:
        raise ValueError("At least two repetitions are required for a candidate signal")
    a, left = parse(before)
    b, right = parse(after)
    blockers = []
    differences = [k for k in MATCH if a.get(k) != b.get(k)]
    if differences:
        blockers.append("mismatched_configuration:" + ",".join(differences))
    if any(not isinstance(m.get(k), str) or not m[k] for m in (a, b)
           for k in ("spec", "backend", "model", "cli_version")):
        blockers.append("unknown_required_configuration")
    if any(m.get("user_customizations") is not False for m in (a, b)):
        blockers.append("user_customizations_not_isolated")
    if any(m.get("interrupted") is not False or m.get("hook_failures") for m in (a, b)):
        blockers.append("interrupted_or_hook_failure")
    if a["k"] < minimum_repeats or b["k"] < minimum_repeats:
        blockers.append("insufficient_repetitions")
    if left.keys() != right.keys():
        blockers.append("different_task_sets")

    rows = []
    regressions = improvements = 0
    for task in sorted(left.keys() & right.keys()):
        x, y = left[task], right[task]
        ac, bc = counts(x), counts(y)
        if (len(x) != a["k"] or len(y) != b["k"] or x.keys() != y.keys()
                or ac["unusable"] or bc["unusable"]):
            blockers.append("incomplete_or_unusable_attempts")
        if any(row["assertion"] is None for row in list(x.values()) + list(y.values())):
            blockers.append("missing_deterministic_assertions")
        if any(row["outcome"] == "pass" and row["assertion"] is not True
               for row in list(x.values()) + list(y.values())):
            blockers.append("pass_without_assertion")
        if bc["cheat"]:
            blockers.append("candidate_cheat_detected")
        if bc["passed"] < ac["passed"]:
            regressions += 1
        elif bc["passed"] > ac["passed"]:
            improvements += 1
        # Do not output task names, prompts, file paths or source contents.
        rows.append({"task_id_sha256": hashlib.sha256(task.encode()).hexdigest(),
                     "baseline": ac, "candidate": bc})
    if not rows:
        blockers.append("no_matched_tasks")
    verdict = ("inconclusive" if blockers else "regression" if regressions else
               "positive_signal" if improvements else "no_proven_improvement")
    return {"verdict": verdict, "blockers": sorted(set(blockers)),
            "matched_tasks": len(rows), "regressed_tasks": regressions,
            "improved_tasks": improvements, "rows": rows,
            "limits": ["Descriptive comparison, not statistical significance.",
                       "Task ids/configuration do not prove immutable task contents or code revisions.",
                       "Assertion results must originate in a genuinely independent oracle."]}


def prediction_spec(value):
    """Predeclared directions for known development task identities only."""
    if (not isinstance(value, dict) or len(value) > 24
            or any(not isinstance(k, str) or not re.fullmatch(r"[0-9a-f]{64}", k)
                   or not isinstance(v, str) or v not in ("improve", "unchanged", "regress")
                   for k, v in value.items())):
        raise ValueError("Invalid development predictions")
    return value


def development_feedback(predictions, evaluation, deterministic_records=None):
    """Compare predictions with observed development outcomes, never holdout.

    Descriptive feedback only. Does not infer causal attribution to individual
    changes or modify any acceptance threshold.
    """
    prediction_spec(predictions)
    measured = []
    if deterministic_records is not None:
        left, right = deterministic_records
        for case in sorted(left.keys() & right.keys()):
            a, b = left[case], right[case]
            if len(set(a)) == len(set(b)) == 1:
                measured.append({"id":hashlib.sha256(case.encode()).hexdigest(),
                                 "before":int(a[0]),"after":int(b[0])})
    else:
        dev = evaluation.get("development", {})
        if dev.get("verdict") in ("positive_signal", "no_proven_improvement", "regression"):
            for row in dev["rows"]:
                measured.append({"id":row["task_id_sha256"],"before":row["baseline"]["passed"],
                                 "after":row["candidate"]["passed"]})
    # Feedback is optional/advisory, never an input to the acceptance gate.
    # Do not expose the holdout, source workspaces or mutable evaluation object.
    observed = call_method("development_directions", measured)
    expected = {r["id"]: ("improve" if r["after"]>r["before"] else
                         "regress" if r["after"]<r["before"] else "unchanged") for r in measured}
    if (not isinstance(observed,dict) or any(k not in expected or v != expected[k]
                                             for k,v in observed.items())):
        raise ValueError("Technical feedback contradicted measured evidence")
    rows = []
    for key, expected in sorted(predictions.items()):
        actual = observed.get(key)
        rows.append({"task_id_sha256": key, "expected": expected, "observed": actual,
                     "assessment": "unknown" if actual is None else "matched" if actual == expected else "contradicted"})
    return {"schema": 1, "scope": "development_only", "rows": rows,
            "matched": sum(r["assessment"] == "matched" for r in rows),
            "contradicted": sum(r["assessment"] == "contradicted" for r in rows),
            "unknown": sum(r["assessment"] == "unknown" for r in rows),
            "unpredicted_improvements": sum(v == "improve" for k,v in observed.items() if k not in predictions),
            "unpredicted_regressions": sum(v == "regress" for k,v in observed.items() if k not in predictions),
            "limits": ["Descriptive prediction feedback; not causal attribution or acceptance authority.",
                       "Missing or incomparable development observations remain unknown.",
                       "No holdout task identities or predictions are used."]}


def holdout_statistics(comparison):
    """One-sided exact sign test over task-level gains, not arbitrary rollout pairs.

    The acceptance rule already rejects any task regression. Only compute the
    probability for a non-regressing candidate; distinct tasks are assumed
    independent under the symmetric null, which the data alone cannot establish.
    """
    rows = comparison["rows"]
    gains = [r["candidate"]["success_rate"] - r["baseline"]["success_rate"]
             for r in rows if r["candidate"]["success_rate"] is not None
             and r["baseline"]["success_rate"] is not None]
    wins, losses = comparison["improved_tasks"], comparison["regressed_tasks"]
    return {"tasks": len(rows), "improved": wins, "regressed": losses,
            "mean_task_gain": math.fsum(gains) / len(gains) if len(gains) == len(rows) and gains else None,
            "one_sided_sign_p": 2.0 ** (-wins) if wins and not losses else None,
            "method": "exact sign test conditional on non-tied independent tasks; descriptive if assumptions fail"}


def assess(dev_before, dev_after, hold_before, hold_after, minimum_repeats=3,
           minimum_gain=0.01, alpha=0.05):
    if (type(minimum_gain) not in (int, float) or not 0 < minimum_gain <= 1
            or type(alpha) not in (int, float) or not 0 < alpha <= 0.05):
        raise ValueError("Invalid predeclared improvement thresholds")
    dev = compare(dev_before, dev_after, minimum_repeats)
    hold = compare(hold_before, hold_after, minimum_repeats)
    d = {r["task_id_sha256"] for r in dev["rows"]}
    h = {r["task_id_sha256"] for r in hold["rows"]}
    blockers = []
    if d & h:
        blockers.append("development_and_holdout_overlap")
    if dev["verdict"] not in ("positive_signal", "no_proven_improvement"):
        blockers.append("development_not_clean")
    if hold["verdict"] != "positive_signal":
        blockers.append("no_clean_holdout_improvement")
    stats = holdout_statistics(hold)
    if stats["one_sided_sign_p"] is None or stats["one_sided_sign_p"] > alpha:
        blockers.append("insufficient_holdout_signal")
    if stats["mean_task_gain"] is None or stats["mean_task_gain"] < minimum_gain:
        blockers.append("below_minimum_practical_gain")
    # Keep the same evaluated model/backend and judge in both suites.
    metas = [parse(r)[0] for r in (dev_before, dev_after, hold_before, hold_after)]
    same = [k for k in MATCH if k != "spec" and
            any(m.get(k) != metas[0].get(k) for m in metas[1:])]
    if same:
        blockers.append("different_development_holdout_conditions:" + ",".join(same))
    return {"verdict": "candidate_for_independent_review" if not blockers else "not_ready",
            "blockers": blockers, "development": dev, "holdout": hold,
            "holdout_statistics": stats, "thresholds": {"alpha": alpha, "minimum_gain": minimum_gain},
            "promotion_authorized": False,
            "limits": ["The holdout must be independently frozen and hidden from candidate generation.",
                       "The sign test assumes independent tasks and one predeclared candidate per holdout; it is not a guarantee.",
                       "Bind source revisions, suite digests, budget, protections and CI evidence before release.",
                       "This command never edits code, acceptance criteria or Git refs."]}



def harbor_view(run):
    """Normalize native Harbor evidence for the existing conservative acceptance gate."""
    if (not isinstance(run, dict) or run.get("schema") != 1 or run.get("kind") != "harbor"
            or not isinstance(run.get("tasks"), dict) or not run["tasks"]
            or not isinstance(run.get("task_digests"), dict)
            or set(run["tasks"]) != set(run["task_digests"])):
        raise ValueError("Invalid Harbor evidence")
    for key in ("lock_sha256", "suite_sha256"):
        if not isinstance(run.get(key), str) or not re.fullmatch(r"[0-9a-f]{64}", run[key]):
            raise ValueError("Missing Harbor evidence hash")
    agent = run.get("agent")
    if not isinstance(agent, list) or len(agent) != 4 or not all(isinstance(x, str) and x for x in agent[:3]):
        raise ValueError("Missing actual agent identity")
    if not isinstance(run.get("harbor_version"), str) or not run["harbor_version"]:
        raise ValueError("Missing Harbor version")
    k = run["k"]
    from harbor_eval import fault_domain
    tasks, resource, faults, domains, seen = [], {}, {}, {}, set()
    reward_samples, reward_successes = 0, 0
    for name, rows in sorted(run["tasks"].items()):
        if not isinstance(name, str) or not isinstance(rows, list) or len(rows) != k:
            raise ValueError("Incomplete Harbor trials")
        locked = run["task_digests"][name]
        if not isinstance(locked, str) or not locked:
            raise ValueError("Missing locked task digest")
        checksums = {r["task_checksum"] for r in rows}
        if len(checksums) != 1 or not all(isinstance(x, str) and x for x in checksums):
            raise ValueError("Inconsistent native task content")
        # Include content hashes in the comparison identity; a changed task
        # cannot silently match by name alone.
        tid = hashlib.sha256(json.dumps([name, locked, next(iter(checksums))], ensure_ascii=True).encode()).hexdigest()
        attempts = []
        for i, row in enumerate(rows):
            trial_id = row.get("trial_id_sha256")
            if not isinstance(trial_id, str) or not re.fullmatch(r"[0-9a-f]{64}", trial_id) or trial_id in seen:
                raise ValueError("Duplicate or missing Harbor trial")
            seen.add(trial_id)
            outcome = row["outcome"]
            if (row.get("execution") != "complete" or row.get("reward_valid") is not True
                    or row.get("duration_known") is not True or row.get("error_types")):
                known_domains = {fault_domain(typ) for typ in row.get("error_types", [])}
                outcome = "infra_error" if known_domains & {"environment", "provider", "verifier"} else "not_checked"
            if outcome in ("pass", "task_fail") and row.get("assert_passed") is not (outcome == "pass"):
                raise ValueError("Inconsistent native verifier outcome")
            attempts.append({"attempt": i, "outcome": outcome,
                             "assert_passed": row["assert_passed"] if outcome in ("pass", "task_fail") else None,
                             "duration_seconds": row["duration_seconds"]})
            types = set(row.get("error_types", []))
            for typ in types:
                if isinstance(typ, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,100}", typ):
                    faults[typ] = faults.get(typ, 0) + 1
            for domain in {fault_domain(typ) for typ in types}:
                domains[domain] = domains.get(domain, 0) + 1
            if row.get("reward_valid") is True and type(row.get("native_reward")) in (int, float) and row["native_reward"] in (0, 1):
                reward_samples += 1
                reward_successes += int(row["native_reward"] == 1)
            for key in ("n_input_tokens", "n_cache_tokens", "n_output_tokens", "cost_usd"):
                val = row.get("usage", {}).get(key)
                if type(val) in (int, float) and math.isfinite(val) and val >= 0:
                    r = resource.setdefault(key, {"samples": 0, "total": 0})
                    r["samples"] += 1
                    r["total"] += val
        tasks.append({"task_id": tid, "attempts": attempts})
    view = {"run": {"spec": run["suite_sha256"] + ":" + run["lock_sha256"], "k": k,
                    "backend": "harbor:" + agent[0], "model": json.dumps(agent[2:]),
                    "cli_version": run["harbor_version"] + ":" + agent[1],
                    "user_customizations": False, "interrupted": False}, "task_results": tasks}
    return view, {"trials": len(seen), "execution_errors": faults, "fault_domains": domains,
                  "native_valid_reward_samples": reward_samples, "native_positive_rewards": reward_successes,
                  "observed_usage": {k: resource.get(k, {"samples": 0, "total": None})
                                     for k in ("n_input_tokens", "n_cache_tokens", "n_output_tokens", "cost_usd")}}


def wall_efficiency(comparison):
    """Task-level time savings with a strict all-pass quality prerequisite.

    Existing compare() establishes matched conditions, complete independent
    rewards and repetitions. Time totals are comparable only for equal counts.
    """
    rows = comparison["rows"]
    clean = comparison["verdict"] == "no_proven_improvement" and bool(rows)
    all_pass = clean and all(
        r["baseline"]["attempts"] == r["candidate"]["attempts"] > 0
        and all(r[arm]["passed"] == r[arm]["attempts"] for arm in ("baseline","candidate"))
        for r in rows)
    measured = []
    if all_pass:
        for row in rows:
            a, b = (row[arm]["wall_seconds"] for arm in ("baseline","candidate"))
            if not all(type(x) in (int,float) and math.isfinite(x) and x > 0 for x in (a,b)):
                continue
            measured.append({"task_id_sha256":row["task_id_sha256"],
                             "baseline_seconds":a,"candidate_seconds":b,
                             "relative_reduction":(a-b)/a})
    complete = all_pass and len(measured) == len(rows)
    gains = [r["relative_reduction"] for r in measured]
    wins, losses = sum(g>0 for g in gains), sum(g<0 for g in gains)
    return {"quality_all_pass":all_pass,"complete":complete,
            "rows":measured,"improved_tasks":wins,"regressed_tasks":losses,
            "mean_relative_reduction":math.fsum(gains)/len(gains) if complete else None,
            "one_sided_sign_p":2.0**(-wins) if complete and wins and not losses else None}


def assess_wall_efficiency(result, minimum_gain, alpha):
    """Replace only success-gain requirements for this explicitly chosen goal."""
    # Preserve every other blocker from the existing assessment. Independently
    # require clean, entirely successful runs on BOTH suites before timing.
    replaced = {"no_clean_holdout_improvement","insufficient_holdout_signal","below_minimum_practical_gain"}
    blockers = [b for b in result["blockers"] if b not in replaced]
    dev, hold = (wall_efficiency(result[split]) for split in ("development","holdout"))
    for name, report in (("development",dev),("holdout",hold)):
        if not report["quality_all_pass"]:
            blockers.append("efficiency_quality_not_all_pass:"+name)
        elif not report["complete"]:
            blockers.append("efficiency_timing_incomplete:"+name)
        if report["regressed_tasks"]:
            blockers.append("efficiency_task_time_regression:"+name)
    if hold["one_sided_sign_p"] is None or hold["one_sided_sign_p"] > alpha:
        blockers.append("insufficient_efficiency_holdout_signal")
    if hold["mean_relative_reduction"] is None or hold["mean_relative_reduction"] < minimum_gain:
        blockers.append("below_minimum_efficiency_gain")
    result["optimization_metric"] = "wall_seconds"
    result["resource_efficiency"] = {"development":dev,"holdout":hold}
    result["blockers"] = blockers
    result["verdict"] = "candidate_for_independent_review" if not blockers else "not_ready"
    result["limits"].extend([
        "Explicit time-optimization experiment: all assigned trials in both arms must pass independent binary verification.",
        "No task mean-time increase allowed; minimum_gain is mean relative task-level time reduction.",
        "Sign test on distinct independent task directions is conditional on its assumptions; native scheduling and setup noise may affect duration.",
        "Success statistics are descriptive in this mode. Reported token/cost counters may omit nested work; no total-cost or semantic-quality guarantee."
    ])
    return result


def assess_harbor(records, baseline, candidate, dev_hash, hold_hash, minimum_repeats=3,
                  minimum_gain=0.01, alpha=0.05, optimization_metric="success_rate"):
    if len(records) != 4:
        raise ValueError("Four native Harbor results required")
    views, metrics, seen = [], [], set()
    for r, rev, suite in zip(records, (baseline, candidate, baseline, candidate),
                             (dev_hash, dev_hash, hold_hash, hold_hash)):
        if r.get("source_revision") != rev or r.get("suite_sha256") != suite:
            raise ValueError("Harbor source or suite mismatch")
        view, info = harbor_view(r)
        ids = {row["trial_id_sha256"] for rows in r["tasks"].values() for row in rows}
        if seen & ids:
            raise ValueError("Reused native trial evidence")
        seen.update(ids)
        views.append(view)
        metrics.append(info)
    if set(records[0]["tasks"]) & set(records[2]["tasks"]):
        raise ValueError("Development and holdout overlap")
    if set(records[0]["task_digests"].values()) & set(records[2]["task_digests"].values()):
        raise ValueError("Development and holdout task content overlap")
    # The lock digest equality is enforced within each pair by the existing
    # comparison. Across splits, common backend/model/version must also match.
    result = assess(*views, minimum_repeats, minimum_gain, alpha)
    if optimization_metric not in ("success_rate","wall_seconds"):
        raise ValueError("Unknown Harbor optimization metric")
    if optimization_metric == "wall_seconds":
        assess_wall_efficiency(result,minimum_gain,alpha)
    result["kind"] = "harbor"
    result["native_metrics"] = dict(zip(("dev_before", "dev_after", "hold_before", "hold_after"), metrics))
    result["limits"].append("Native binary rewards and separate verifiers required; the approved task suite must actually exercise the mounted source.")
    result["limits"].append("Execution faults are reported independently of task rewards; unknown costs are not zero.")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for name, n in (("compare", 2), ("assess", 4)):
        p = sub.add_parser(name)
        p.add_argument("results", nargs=n, type=Path)
        p.add_argument("--minimum-repeats", type=int, default=3)
        if name == "assess":
            p.add_argument("--minimum-gain", type=float, default=0.01)
            p.add_argument("--alpha", type=float, default=0.05)
    args = parser.parse_args()
    try:
        files = [read_result(p) for p in args.results]
        hashes = [h for _, h in files]
        if len(set(hashes)) != len(hashes):
            raise ValueError("Use distinct result artifacts")
        data = [r for r, _ in files]
        result = (compare(*data, args.minimum_repeats) if args.action == "compare"
                  else assess(*data, args.minimum_repeats, args.minimum_gain, args.alpha))
        print(json.dumps({"schema": 1, "artifact_sha256": hashes, **result}, ensure_ascii=True))
        # An inconclusive result or regression cannot silently pass CI.
        if result["verdict"] not in ("positive_signal", "candidate_for_independent_review"):
            raise SystemExit(1)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
        parser.exit(2, "ERROR: " + type(exc).__name__ + "\n")


if __name__ == "__main__":
    main()
