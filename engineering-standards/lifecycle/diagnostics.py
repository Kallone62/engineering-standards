"""Local diagnostic evidence and limited observations about a turn."""
import os

import observations
from . import storage as _storage


def diagnostic_lenses(value, observed):
    """Expose evidence references while leaving causal attribution unresolved."""
    mechanical = value.get("mechanical_evidence") or {}
    version = mechanical.get("version")
    checks = [row["check_id"] for row in mechanical.get("executed_checks", [])
              if version and row.get("version") == version and row.get("check_id")]
    repeated = [[window["failure_call"], row["call"], row.get("relation")]
                for window in (observed.get("failure_sequence") or {}).get("windows", [])
                for row in window["neighbors"]
                if row.get("same_observed_input") is True and row["call"] != window["failure_call"]]
    scope = value.get("task_scope") or {}
    approved_check = scope.get("check_id")
    deviation = "unknown"
    if approved_check and checks:
        deviation = "observed_check_match" if checks == [approved_check] else "observed_check_mismatch"
    review = value.get("independent_evidence") or value.get("rejected_review") or {}
    failures = value.get("failures", [])
    return {
        "plan_deviation": {"status": deviation, "approved_check_id": approved_check,
                           "observed_check_ids": checks},
        "repeated_work": {"status": "observed_input_recurrence" if repeated else "unknown",
                          "call_pairs": repeated, "necessity": "unknown"},
        "quality_evidence": {"version": version, "current_check_ids": checks,
                             "review_request_sha256": review.get("request_sha256"),
                             "semantic_conclusion": "unknown"},
        "request_conflict": {"status": "observed_scope_mismatch" if any(reason.startswith((
            "Check-only task approval changed", "Check-only task changed the project"))
            for reason in failures) else "unknown", "cause": "unknown"},
    }


def diagnostic_record(root, repo, value, sample):
    """Keep detailed but projected evidence separately from aggregate telemetry."""
    folder = observations.area(root, value["nonce"], "diagnostics")
    observed = value.get("observations") or {}
    data = {"schema": 1, "turn_id": value["nonce"],
            "project_id": _storage.sha(os.fsencode(str(repo))), "revision": sample["revision"],
            "policy": sample["policy"], "harness": sample["harness"], "status": sample["status"],
            "checks": value.get("check_diagnostics", [])[-64:],
            "check_attempt_count": value.get("check_attempt_count", 0),
            "tool_failures": observed.get("failure_details", []),
            "source_read_coverage": observed.get("source_read_coverage"),
            "failure_sequence": observed.get("failure_sequence"),
            "native_failure_evidence": observed.get("native_failure_evidence"),
            "mechanical_evidence": value.get("mechanical_evidence"),
            "task_scope": value.get("task_scope"),
            "review_scope": value.get("review_scope"),
            "diagnostic_lenses": diagnostic_lenses(value, observed),
            "review_findings": (value.get("independent_evidence") or {}).get("findings"),
            "rejected_review": value.get("rejected_review"),
            "process_reviews": value.get("process_review_history", [])[-16:],
            "process_review_count": value.get("process_review_count",0),
            "observation_coverage": observed.get("coverage", "unknown"),
            "limits": ["Structural error evidence and reviewer assessments, not root-cause proof.",
                       "Reviewer reasons are bounded local project data, not shared memory.",
                       "Only supported output formats and bounded excerpts were inspected.",
                       "Project-relative file/test identifiers are local diagnostic data, not shared memory."]}
    path = folder / "record.json"
    _storage.save(path,data)
    return _storage.sha(path.read_bytes())
