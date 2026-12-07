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
from pathlib import Path
import sys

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
