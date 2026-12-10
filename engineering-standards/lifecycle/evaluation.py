"""Local observation, diagnosis and evaluation reports."""
import heapq
import json
import os
from pathlib import Path
import re
import stat
import sys
import time
import assurance
import observations
from . import storage as _storage


def evaluation_folder(root, repo):
    return observations.area(root, _storage.sha(os.fsencode(str(repo))), "evaluation")


def evaluation_start(root, repo, harness, active, value, started_at, payload):
    """Persist a sanitized sample independently of the reused session state."""
    try:
        path = evaluation_folder(root, repo) / (value["nonce"] + ".json")
        from hook_runtime import read_text
        revision = _storage.sha(read_text(root / "engineering" / "manifest.json").encode())
        if path.exists() or path.is_symlink():
            raise ValueError("Evaluation sample already exists")
        _storage.save(path, {"schema": 1, "harness": harness, "revision": revision,
                    "policy": active["checks_sha256"], "started_at": started_at,
                    "status": "pending", "first_close": None, "close_attempts": 0,
                    "recall_ok": value.get("recall_ok"), "changed": None,
                    "model_start": observations.model_name(payload, harness),
                    "usage_start": observations.usage_snapshot(harness, payload, value["nonce"])})
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print("Engineering evaluation unavailable: " + type(exc).__name__, file=sys.stderr)


# Fixed, non-sensitive diagnostic categories; not a root-cause diagnosis.
EVALUATION_FAILURES = {
    "recall": ("Memory retrieval was not verified",),
    "reflection": ("Learning reflection missing", "Learning note changed"),
    "decision": ("Decision review missing", "Changed project has no approved decision record paths"),
    "checks": ("Project changed but no approved technical checks",),
    "stale_evidence": ("Project changed during", "Learning changed during"),
    "independent_review": ("Independent reviewer", "Independent evidence"),
    "memory_sync": ("Memory synchronization pending",),
    "improvement_learning": ("Improvement outcome requires learning reflection",),
    "hook_execution": ("Engineering hook execution failed",),
}


def evaluation_failure_categories(failures):
    result = set()
    for reason in failures:
        category = next((key for key, prefixes in EVALUATION_FAILURES.items()
                         if isinstance(reason, str) and reason.startswith(prefixes)), None)
        if category is None and isinstance(reason, str) and re.search(r": (?:exit -?\d+|TimeoutExpired|OSError)$", reason):
            category = "checks"
        result.add(category or "other")
    return sorted(result)


def retain_process_review(value, quality, verdict, version, request_hash=None, response_hash=None):
    quality = assurance.process_quality(quality)
    if quality is None:
        return
    history = value.setdefault("process_review_history", [])
    entry = {"verdict":verdict,"version":version,"quality":quality,
             "attempt":value.get("process_review_count",0)+1}
    value["process_review_count"] = entry["attempt"]
    for key, val in (("request_sha256",request_hash),("response_sha256",response_hash)):
        if isinstance(val,str) and re.fullmatch(r"[0-9a-f]{64}",val):
            entry[key] = val
    history.append(entry)
    del history[:-16]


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


def recent_paths(folder, limit):
    def dated():
        for path in folder.glob("*.json"):
            try:
                info = path.stat(follow_symlinks=False)
                if stat.S_ISREG(info.st_mode):
                    yield info.st_mtime, path
            except OSError:
                continue
    return [path for _, path in heapq.nlargest(limit, dated())]


def diagnostic_report(root, repo, turn=None):
    """Read only this project's diagnostic records, never raw transcripts."""
    folder = evaluation_folder(root, repo)
    if turn is not None and not re.fullmatch(r"[0-9a-f]{64}", turn):
        raise ValueError("Invalid diagnostic turn id")
    records, unavailable = [], 0
    for p in ([folder / (turn + ".json")] if turn is not None else recent_paths(folder, 20)):
        try:
            sample = _storage.load(p)
            if not re.fullmatch(r"[0-9a-f]{64}", p.stem) or sample.get("schema") != 1:
                raise ValueError("Invalid diagnostic sample")
            target = root / "engineering-state" / "diagnostics" / p.stem / "record.json"
            if any(x.is_symlink() for x in (target, target.parent, target.parent.parent)):
                raise ValueError("Linked diagnostic evidence")
            if sample.get("diagnostic_recorded") is False:
                raise ValueError("Diagnostic recording failed")
            record, record_hash = _storage.receipt_snapshot(target)
            if sample.get("diagnostic_sha256") is not None and sample["diagnostic_sha256"] != record_hash:
                raise ValueError("Diagnostic evidence hash mismatch")
            if (record.get("schema") != 1 or record.get("turn_id") != p.stem
                    or record.get("project_id") != _storage.sha(os.fsencode(str(repo)))
                    or record.get("revision") != sample.get("revision")
                    or record.get("policy") != sample.get("policy")
                    or record.get("harness") != sample.get("harness")):
                raise ValueError("Diagnostic identity mismatch")
            records.append(record)
        except (OSError, ValueError, TypeError, KeyError):
            unavailable += 1
    return {"schema": 1, "records": records, "unavailable": unavailable,
            "limits": ["Legacy, missing and interrupted samples may have no detailed diagnostics.",
                       "Read-only; no command or model call is started."]}


def evaluation_finish(root, repo, value, current=None, interrupted=False, active=None, payload=None):
    """Measure closure evidence, not the semantic correctness of the task."""
    try:
        if not re.fullmatch(r"[0-9a-f]{64}", value["nonce"]):
            raise ValueError("Invalid evaluation identity")
        path = evaluation_folder(root, repo) / (value["nonce"] + ".json")
        if not path.exists():
            return  # Old sessions predate evaluation; do not reconstruct invented samples.
        sample = _storage.load(path)
        if sample.get("schema") != 1:
            raise ValueError("Unsupported evaluation schema")
        if interrupted:
            if sample["status"] in ("pending", "unverified"):
                sample["status"] = "interrupted"
                sample["elapsed_seconds"] = max(0, time.time() - sample["started_at"])
                _storage.save(path, sample)
            return
        if sample["status"] == "interrupted":
            return
        if value["status"] not in ("verified", "unverified"):
            return
        categories = evaluation_failure_categories(value.get("failures", []))
        if sample["first_close"] is None:
            sample["first_close"] = value["status"]
            sample["first_failure_categories"] = categories
        sample["failure_categories"] = categories
        sample["status"] = value["status"]
        sample["close_attempts"] += 1
        sample["elapsed_seconds"] = max(0, time.time() - sample["started_at"])
        if payload is not None:
            sample["model_end"] = observations.model_name(payload, sample["harness"])
            sample["usage"] = observations.usage_delta(
                sample.get("usage_start"), observations.usage_snapshot(
                    sample["harness"], payload, value["nonce"]))
        sample["changed"] = (current != value["before"]
                             if current is not None and "before" in value else None)
        from hook_runtime import read_text
        try:
            end_revision = _storage.sha(read_text(root / "engineering" / "manifest.json").encode())
            sample["configuration_changed"] = (sample["revision"] != end_revision or
                                                 active is None or sample["policy"] != active["checks_sha256"])
        except (OSError, ValueError, TypeError, KeyError):
            sample["configuration_changed"] = None
        sample["local_verified"] = bool(value.get("local_verified_version"))
        sample["recall_ok"] = value.get("recall_ok")
        observed = value.get("observations") or {}
        sample["observations"] = {k: observed[k] for k in
                                  ("coverage", "calls", "paired", "observed_failures", "duration_samples", "observed_call_duration_ms")
                                  if k in observed}
        signatures = {e.get("signature") for e in value.get("check_diagnostics", [])}
        signatures.update(e.get("signature") for e in observed.get("failure_details", []))
        sample["diagnostic_signatures"] = sorted(s for s in signatures if isinstance(s, str)
                                                  and re.fullmatch(r"[0-9a-f]{64}", s))[:64]
        sample["check_attempts_retained"] = len(value.get("check_diagnostics", []))
        sample["check_failures_retained"] = sum(e["status"] != "passed" for e in value.get("check_diagnostics", []))
        review = value.get("independent_evidence") or {}
        rejected = value.get("rejected_process_review") or {}
        quality = assurance.process_quality(review.get("process_quality") or rejected.get("quality"))
        sample["process_quality"] = ({name: item["status"] for name, item in quality.items()}
                                     if quality is not None else None)
        sample["process_review_verdict"] = ("pass" if review.get("process_quality") else rejected.get("verdict")
                                            if quality is not None else None)
        # A later successful retry must not erase a previously observed deficiency.
        deficient = set(sample.get("process_deficiencies", [])) & set(assurance.PROCESS_DIMENSIONS)
        if quality is not None:
            deficient.update(name for name, item in quality.items() if item["status"] == "deficient")
        sample["process_deficiencies"] = sorted(deficient)
        evidence = review.get("evidence", {})
        sample["accepted_evidence"] = [k for k in ("independent", "handoff", "knowledge", "learning")
                                       if sample["local_verified"] and k in evidence]
        try:
            sample["diagnostic_sha256"] = diagnostic_record(root, repo, value, sample)
            sample["diagnostic_recorded"] = True
        except (OSError, ValueError, TypeError, KeyError):
            sample.pop("diagnostic_sha256",None)
            sample["diagnostic_recorded"] = False
            print("Engineering diagnostic evidence unavailable", file=sys.stderr)
        _storage.save(path, sample)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print("Engineering evaluation unavailable: " + type(exc).__name__, file=sys.stderr)


def evaluation_interrupt(root, repo, path, payload):
    try:
        with assurance.file_lock(path.with_suffix(".lock"), wait=True):
            value = _storage.load(path)
            if value.get("host_turn") and value["host_turn"] != payload.get("turn_id"):
                return
            if bound := value.get("goal_binding"):
                import goal
                goal.receipt_locator(root, repo, bound).with_suffix(".interrupted").touch()
            if bound or value.get("status") in ("pending", "unverified"):
                value.update(status="interrupted", verified_version=None, local_verified_version=None)
                value.pop("independent_evidence", None)
                _storage.save(path, value)
            evaluation_finish(root, repo, value, interrupted=True)
    except (OSError, ValueError, TypeError, KeyError):
        print("Engineering interruption measurement unavailable", file=sys.stderr)

def evaluation_report(root, repo, folder=None):
    """Group observed turns by harness, installed revision and approved policy."""
    groups = {}
    unreadable = 0
    folder = evaluation_folder(root, repo) if folder is None else folder
    for path in sorted(folder.glob("*.json")):
        try:
            s = _storage.load(path)
            status = s.get("status")
            first = s["first_close"]
            start_model, end_model = s.get("model_start"), s.get("model_end")
            model = (None if start_model and end_model and start_model != end_model
                     else end_model or start_model)
            key = (s["harness"], s["revision"], s["policy"], model)
            elapsed = s.get("elapsed_seconds")
            evidence = s.get("accepted_evidence", [])
            first_categories = s.get("first_failure_categories", [])
            final_categories = s.get("failure_categories", [])
            allowed_categories = set(EVALUATION_FAILURES) | {"other"}
            obs = s.get("observations", {})
            usage = s.get("usage")
            if (s.get("schema") != 1 or status not in
                    ("pending", "interrupted", "verified", "unverified")
                    or first not in (None, "verified", "unverified")
                    or key[0] not in ("claude", "codex", "antigravity")
                    or not re.fullmatch(r"[0-9a-f]{64}", key[1])
                    or (key[2] is not None and not re.fullmatch(r"[0-9a-f]{64}", key[2]))
                    or (elapsed is not None and (type(elapsed) not in (int, float)
                                                or not 0 <= elapsed < float("inf")))
                    or (model is not None and observations.model_name({"model": model}, "codex") != model)
                    or (usage is not None and (not isinstance(usage, dict)
                        or set(usage) != set(observations.USAGE_KEYS)
                        or any(type(v) is not int or v < 0 for v in usage.values())
                        or usage["cached_input"] > usage["input_total"]))
                    or not isinstance(evidence, list) or not isinstance(obs, dict)
                    or not isinstance(first_categories, list) or not isinstance(final_categories, list)
                    or any(not isinstance(k, str) or k not in allowed_categories
                           for k in first_categories + final_categories)
                    or any(type(obs[k]) is not int or obs[k] < 0 for k in
                           ("calls", "paired", "observed_failures") if k in obs)):
                raise ValueError("Invalid sample")
            group = groups.setdefault(key, {"harness": key[0], "revision": key[1],
                "policy": key[2], "model": key[3], "samples": 0, "pending": 0, "interrupted": 0,
                "verified": 0, "unverified": 0, "first_close_verified": 0,
                "recovered_after_unverified": 0, "changed_samples": 0,
                "configuration_changed": 0, "configuration_unknown": 0,
                "accepted_independent": 0, "accepted_handoff": 0,
                "accepted_learning": 0, "accepted_knowledge": 0,
                "recall_verified": 0, "recall_unverified": 0, "local_verified": 0,
                "first_failure_categories": {}, "final_failure_categories": {},
                "observed_samples": 0, "incomplete_observations": 0,
                "observed_calls": 0, "observed_failures": 0, "zero_event_samples": 0,
                "diagnostic_samples": 0, "check_attempts_retained": 0, "check_failures_retained": 0,
                "process_review_samples": 0, "process_review_verdicts": dict.fromkeys(("pass", "fail", "insufficient"), 0),
                "process_quality": {name: dict.fromkeys(assurance.PROCESS_STATES, 0)
                                    for name in assurance.PROCESS_DIMENSIONS},
                "observed_call_duration_samples": 0, "observed_call_duration_ms": 0,
                "usage_samples": 0, "observed_token_totals": dict.fromkeys(observations.USAGE_KEYS, 0),
                "verified_duration_samples": 0, "verified_duration_seconds": 0})
            group["samples"] += 1
            group[status] += 1
            group["first_close_verified"] += int(first == "verified")
            group["recovered_after_unverified"] += int(first == "unverified" and status == "verified")
            group["changed_samples"] += int(s.get("changed") is True)
            group["configuration_changed"] += int(s.get("configuration_changed") is True)
            group["configuration_unknown"] += int(s.get("configuration_changed") is None)
            group["accepted_independent"] += int(status != "interrupted" and "independent" in evidence)
            group["accepted_handoff"] += int(status != "interrupted" and "handoff" in evidence)
            group["accepted_learning"] += int(status != "interrupted" and "learning" in evidence)
            group["accepted_knowledge"] += int(status != "interrupted" and "knowledge" in evidence)
            group["recall_verified"] += int(s.get("recall_ok") is True)
            group["recall_unverified"] += int(s.get("recall_ok") is False)
            group["local_verified"] += int(status != "interrupted" and s.get("local_verified") is True)
            for metric, categories in (("first_failure_categories", first_categories),
                                       ("final_failure_categories", final_categories)):
                for category in set(categories):
                    group[metric][category] = group[metric].get(category, 0) + 1
            group["incomplete_observations"] += int(obs.get("coverage") == "incomplete")
            if type(obs.get("calls")) is int and type(obs.get("observed_failures")) is int:
                group["observed_samples"] += 1
                group["observed_calls"] += obs["calls"]
                group["observed_failures"] += obs["observed_failures"]
            if obs.get("calls") == 0:
                group["zero_event_samples"] += 1
            quality = s.get("process_quality")
            if (isinstance(quality, dict) and set(quality) == set(assurance.PROCESS_DIMENSIONS)
                    and all(v in assurance.PROCESS_STATES for v in quality.values())):
                group["process_review_samples"] += 1
                review_verdict = s.get("process_review_verdict")
                if review_verdict in group["process_review_verdicts"]:
                    group["process_review_verdicts"][review_verdict] += 1
                for name, quality_status in quality.items():
                    group["process_quality"][name][quality_status] += 1
            if s.get("diagnostic_recorded") is True:
                group["diagnostic_samples"] += 1
                for key in ("check_attempts_retained", "check_failures_retained"):
                    if type(s.get(key)) is int and s[key] >= 0:
                        group[key] += s[key]
            for source, target in (("duration_samples", "observed_call_duration_samples"),
                                   ("observed_call_duration_ms", "observed_call_duration_ms")):
                if type(obs.get(source)) is int and obs[source] >= 0:
                    group[target] += obs[source]
            if usage is not None and status != "interrupted":
                group["usage_samples"] += 1
                for k, v in usage.items():
                    group["observed_token_totals"][k] += v
            if status == "verified" and elapsed is not None:
                group["verified_duration_samples"] += 1
                group["verified_duration_seconds"] += elapsed
        except (OSError, ValueError, TypeError, KeyError):
            unreadable += 1
    for group in groups.values():
        if not group["usage_samples"]:
            group["observed_token_totals"] = None
        n = group["verified_duration_samples"]
        group["mean_verified_wall_seconds"] = (round(group["verified_duration_seconds"] / n, 2)
                                               if n else None)
    return {"schema": 1, "unit": "observed_harness_turn", "groups": list(groups.values()),
            "unreadable_samples": unreadable,
            "limits": ["Closure is not task correctness.", "Observation coverage is partial.",
                       "Model labels may be absent or change; token deltas are partial native session observations.",
                       "Actual cost and human intervention are not measured.",
                       "Wall-clock sample duration includes waiting and checks.",
                       "Observational groups are not causal comparisons."]}


def evaluation_all(root):
    projects = []
    folder = _storage.state_dir(root) / "evaluation"
    if folder.is_symlink():
        raise ValueError("Linked evaluation directory")
    if folder.exists():
        for p in sorted(folder.iterdir()):
            if p.is_dir() and not p.is_symlink() and re.fullmatch(r"[0-9a-f]{64}", p.name):
                projects.append({"project_id": p.name, **evaluation_report(root, None, folder=p)})
    return {"schema": 1, "projects": projects, "limits": ["Projects remain separate; no pooled causal ranking."]}


def process_deficiencies(item):
    # The historical union is written by evaluation_finish. Older samples
    # may contain only their final independently reviewed quality.
    raw = item.get("process_deficiencies", [])
    result = {x for x in raw if isinstance(x, str) and x in assurance.PROCESS_DIMENSIONS} if isinstance(raw, list) else set()
    quality = item.get("process_quality")
    if (isinstance(quality, dict) and set(quality) == set(assurance.PROCESS_DIMENSIONS)
            and item.get("process_review_verdict") in ("pass", "fail", "insufficient")
            and all(v in assurance.PROCESS_STATES for v in quality.values())):
        result.update(k for k, v in quality.items() if v == "deficient")
    return result


def project_samples(root, limit=60):
    """Read bounded samples for currently enabled projects, without exposing paths."""
    state = _storage.state_dir(root)
    folder = state / "evaluation"
    if folder.is_symlink():
        raise ValueError("Linked evaluation directory")
    for p in sorted(state.glob("project-*.json")):
        pid = p.stem.removeprefix("project-")
        if not re.fullmatch(r"[0-9a-f]{64}", pid):
            continue
        try:
            active = _storage.load(p)
            if (set(active) != {"project", "checks_sha256"} or not isinstance(active["project"], str)
                    or _storage.sha(os.fsencode(active["project"])) != pid):
                continue
            if (folder / pid).is_symlink():
                continue
            for f in recent_paths(folder / pid, limit):
                try:
                    item = _storage.load(f)
                    if (re.fullmatch(r"[0-9a-f]{64}", f.stem) and item.get("schema") == 1
                            and item.get("policy") == active["checks_sha256"]
                            and item.get("harness") in ("claude", "codex", "antigravity")
                            and item.get("status") in ("verified", "unverified")
                            and item.get("configuration_changed") is False):
                        yield pid, f.stem, item
                except (OSError, ValueError, TypeError, KeyError):
                    continue
        except (OSError, ValueError, TypeError, KeyError):
            continue


def cross_project_signals(root, include_evidence=False):
    """Shared symptoms, not pooled task success or permission to edit globally."""
    from hook_runtime import read_text
    revision = _storage.sha(read_text(root / "engineering" / "manifest.json").encode())
    buckets = {}
    for pid, tid, item in project_samples(root):
        if item.get("revision") != revision:
            continue
        # A common category is only a hypothesis; do not conflate arbitrary
        # project-local test or requirement errors with a shared harness defect.
        symptoms = {("process_deficiency", d) for d in process_deficiencies(item)}
        for field in ("first_failure_categories", "failure_categories"):
            categories = item.get(field, [])
            if isinstance(categories, list):
                symptoms.update(("closure_category", c) for c in categories
                                if c in ("recall", "memory_sync", "independent_review"))
        signatures = item.get("diagnostic_signatures", [])
        if isinstance(signatures, list):
            symptoms.update(("diagnostic_pattern", v) for v in signatures
                            if isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v))
        for category, detail in symptoms:
            buckets.setdefault((item["harness"], category, detail), {}).setdefault(pid, set()).add(tid)
    signals = []
    for (harness, category, detail), projects in sorted(buckets.items()):
        if len(projects) < 2:
            continue
        evidence = [[pid, sorted(ids)] for pid, ids in sorted(projects.items())]
        signals.append({"signal_id": _storage.sha(json.dumps([revision, harness, category, detail, evidence],
                                                    ensure_ascii=True).encode()),
                        "scope": "cross_project", "harness": harness, "category": category,
                        "detail": detail, "projects": len(projects),
                        "samples": sum(len(ids) for ids in projects.values()),
                        "status": "diagnosis_needed"})
        if include_evidence:
            signals[-1]["evidence_ids"] = evidence
    return {"schema": 1, "revision": revision, "signals": signals,
            "limits": ["Same installed revision and harness, current project policies; task/model mixes may differ.",
                       "Distinct enabled projects, not retries. No project paths, raw evidence or global edit authority.",
                       "A shared symptom does not prove a shared root cause."]}


def cross_project_evidence(root, repo, signal_id):
    """Read only the current signal's contributors under standing source authority.

    Default projection contains structural error types/statuses, not file names,
    messages or paths. Detailed project-local diagnosis requires explicit owner
    allowlisting of the contributing project id in the standing policy.
    """
    import autonomy
    standing = autonomy.current(root,repo)["policy"]
    if standing.get("cross_project") is not True:
        raise ValueError("Cross-project evidence access is not authorized")
    if not isinstance(signal_id,str) or not re.fullmatch(r"[0-9a-f]{64}",signal_id):
        raise ValueError("Invalid cross-project signal id")
    matches = [s for s in cross_project_signals(root,include_evidence=True)["signals"] if s["signal_id"] == signal_id]
    if len(matches) != 1:
        raise ValueError("Signal no longer current; refresh cross-project signals")
    signal = matches[0]
    allowed = set(standing.get("cross_project_detail_projects", []))
    records, unavailable = [], 0
    # Round-robin among projects so the first project cannot consume the limit.
    refs = [(pid, tids[n]) for n in range(max(len(tids) for _,tids in signal["evidence_ids"]))
            for pid,tids in signal["evidence_ids"] if n < len(tids)]
    for pid,tid in refs[:20]:
        try:
            state = _storage.state_dir(root)
            active = _storage.load(state / ("project-"+pid+".json"))
            if _storage.sha(os.fsencode(active["project"])) != pid:
                raise ValueError("Project identity mismatch")
            sample = _storage.load(state / "evaluation" / pid / (tid+".json"))
            if sample.get("policy") != active["checks_sha256"]:
                raise ValueError("Changed project policy")
            record = diagnostic_report(root,Path(active["project"]),tid)["records"]
            if not record:
                raise ValueError("Diagnostic evidence unavailable")
            record = record[0]
            if pid in allowed:
                # Only the requested signal's diagnostic record; never source,
                # raw tool output, conversations or arbitrary file access.
                records.append({"project_id":pid,"sample_id":tid,"detail":"authorized_local_record",
                                "record":record})
            else:
                checks = []
                for item in record.get("checks",[]):
                    if item.get("status") == "passed":
                        continue
                    if signal["category"] == "diagnostic_pattern" and item.get("signature") != signal["detail"]:
                        continue
                    diag = item.get("diagnostic") or {}
                    checks.append({"status":item.get("status"),"returncode":item.get("returncode"),
                                   "error_types":[x for x in diag.get("error_types",[]) if x in observations.ERROR_TYPES],
                                   "patterns":[x for x in diag.get("patterns",[]) if x in dict(observations.ERROR_PATTERNS)],
                                   "signature":item.get("signature")})
                tool_failures = []
                for item in record.get("tool_failures",[]):
                    if signal["category"] == "diagnostic_pattern" and item.get("signature") != signal["detail"]:
                        continue
                    diag = item.get("diagnostic") or {}
                    tool_failures.append({"group":item.get("group"),"exit_code":item.get("exit_code"),
                                          "error_types":[x for x in diag.get("error_types",[]) if x in observations.ERROR_TYPES],
                                          "patterns":[x for x in diag.get("patterns",[]) if x in dict(observations.ERROR_PATTERNS)],
                                          "signature":item.get("signature")})
                records.append({"project_id":pid,"sample_id":tid,"detail":"structural_projection",
                                "status":record["status"],"observation_coverage":record.get("observation_coverage"),
                                "checks":checks[-8:],"tool_failures":tool_failures[-8:],
                                "process_deficiencies":sorted(process_deficiencies(sample)),
                                "closure_categories":[x for x in sample.get("failure_categories",[]) if x in EVALUATION_FAILURES],
                                "reasoning":"project detail not authorized"})
        except (OSError,ValueError,TypeError,KeyError,AttributeError):
            unavailable += 1
    total = len(refs)
    return {"schema":1,"signal":{k:v for k,v in signal.items() if k!="evidence_ids"},
            "records":records,"unavailable":unavailable,"not_selected":max(0,total-20),
            "limits":["Read-only bounded diagnostic evidence. No shared memory upload or edit authority.",
                      "Project detail can contain project-specific identifiers; use only for authorized diagnosis.",
                      "Shared symptoms are not proven shared causes."]}
