"""Independent adoption and exact-revision local release of evaluated campaigns."""
import json
import os
from pathlib import Path
import re
import secrets
import tempfile

import assurance
import observations
from . import campaigns as _campaigns
from . import storage as _storage


def adopt_campaign(root, repo, campaign_id, before_merge=None):
    """Explicit local release, never push or update installed runtime."""
    from hook_runtime import configured_checks, documents
    area, approved, engine = _campaigns.campaign_approval(root, repo, campaign_id)
    from method_admission import bind_method_review

    plan = approved["plan"]
    result_path = _campaigns.campaign_result_path(area, campaign_id)
    if any(p.is_symlink() for p in (result_path.parent.parent, result_path.parent, result_path)):
        raise ValueError("Linked campaign result")
    result = _storage.load(result_path)
    result_hash = _storage.sha(result_path.read_bytes())
    candidate = result.get("candidate")
    baseline = plan["baseline"]
    if (result.get("campaign_id") != campaign_id or result.get("baseline") != baseline
            or result.get("status") != "ready_for_independent_review"
            or result.get("source_unchanged") is not True
            or result.get("promotion_authorized") is not False
            or (result.get("evaluation") or {}).get("verdict") != "candidate_for_independent_review"
            or not isinstance(candidate, str) or not re.fullmatch(r"[0-9a-f]{40,64}", candidate)):
        raise ValueError("Campaign is not ready for independent release review")
    active = _storage.policy(root, repo)
    checks = configured_checks(repo, active["checks_sha256"])
    cfg = assurance.settings(repo, active["checks_sha256"])
    if not checks or not cfg["reviewer"] or not cfg["decision_records"]:
        raise ValueError("Adoption requires approved checks, decision records and independent reviewer")
    if cfg["reviewer"]["sha256"] == plan["evaluator"]["sha256"]:
        raise ValueError("Release reviewer must be separate from the experiment evaluator")
    engine.validate(plan, repo)
    engine.clean(repo, baseline)
    branch = engine.git(repo, "symbolic-ref", "HEAD").decode().strip()
    if engine.git(repo, "rev-list", "--parents", "-n", "1", candidate).decode().split() != [candidate, baseline]:
        raise ValueError("Candidate parent does not match approved baseline")
    changed = {os.fsdecode(p) for p in engine.git(
        repo, "diff", "--no-renames", "--name-only", "-z", baseline, candidate).split(b"\0") if p}
    if not changed or not changed <= set(plan["allowed_paths"]):
        raise ValueError("Candidate escaped approved scope")
    if {p.casefold() for p in changed} & {p.casefold() for p in cfg["decision_records"]}:
        raise ValueError("Candidate changed protected decision records")
    for name in changed:
        engine.safe_path(name)
    engine.verify_method_scope(repo, plan, candidate, changed)
    patch_path = result_path.parent / "candidate.patch"
    if patch_path.is_symlink() or not patch_path.is_file() or patch_path.stat().st_size > 8 * 1024 * 1024:
        raise ValueError("Missing or linked candidate patch")
    patch = engine.git(repo, "diff", "--binary", baseline, candidate)
    if _storage.sha(patch) != result.get("patch_sha256") or _storage.sha(patch_path.read_bytes()) != _storage.sha(patch):
        raise ValueError("Candidate patch no longer matches evaluation evidence")
    decisions = assurance.decisions(repo, cfg)
    method_suites = engine.method_suite_evidence(plan, repo) if "method_target" in plan else None
    with tempfile.TemporaryDirectory(prefix="engineering-adoption-") as tmp:
        work = Path(tmp).resolve() / "candidate"
        hooks = Path(tmp).resolve() / "empty-hooks"
        hooks.mkdir()
        engine.git(repo, "-c", "core.hooksPath=" + str(hooks), "worktree", "add", "--detach", str(work), candidate)
        try:
            for check in checks:
                proc, evidence = observations.run_check(check, work, active["checks_sha256"])
                if evidence.get("output_file"):  # The worktree goes; the project keeps what the check said there.
                    with (work / evidence["output_file"]).open("rb") as output:
                        evidence["output_file"] = observations.keep_output(check, repo, output)
                if (failure := observations.check_failure(check, proc, evidence)):
                    raise ValueError("Approved adoption check failed: " + failure + "; " + json.dumps(observations.diagnostic_hint(evidence)))
            engine.clean(work, candidate)
            if assurance.decisions(work, cfg) != decisions:
                raise ValueError("Decision records changed in candidate")
            request = {"schema": 1, "nonce": secrets.token_hex(32), "project": str(work),
                       "version": candidate, "decisions": decisions, "notes": {},
                       "required": ["independent"], "campaign": {
                           "id": campaign_id, "baseline": baseline, "candidate": candidate,
                           "result_sha256": result_hash, "patch_sha256": _storage.sha(patch),
                           "evaluation": result["evaluation"],
                           "objective": plan["objective"], "hypothesis": plan["hypothesis"]},
                       "engineering_standards": {name: {"sha256": _storage.sha(text.encode("utf-8")), "text": text} for name, text in documents(root).items()},
                       "observations": {}, "experience": "Independent release review of exact candidate"}
            bind_method_review(request, plan, method_suites)
            assurance.bind_acceptance(request, cfg)
            proof = assurance.review(work, cfg, request)
            engine.clean(work, candidate)
            if assurance.decisions(work, cfg) != decisions:
                raise ValueError("Decision evidence changed during review")
        finally:
            engine.git(repo, "worktree", "remove", "--force", str(work))
    # Only the trusted caller can supply the optional publication CI gate.
    if before_merge is not None and not before_merge(baseline, candidate):
        return {"campaign_id": campaign_id, "status": "validation_pending",
                "baseline": baseline, "candidate": candidate, "pushed": False, "installed": False}
    # Recheck every version/approval after the independent process, before touching HEAD.
    _campaigns.campaign_approval(root, repo, campaign_id)
    engine.validate(plan, repo)
    if method_suites is not None and engine.method_suite_evidence(plan, repo) != method_suites:
        raise ValueError("Method benchmark evidence changed during review")
    if (_storage.sha(result_path.read_bytes()) != result_hash
            or assurance.settings(repo, active["checks_sha256"]) != cfg
            or assurance.decisions(repo, cfg) != decisions
            or engine.git(repo, "symbolic-ref", "HEAD").decode().strip() != branch):
        raise ValueError("Release evidence or target branch changed")
    engine.clean(repo, baseline)
    receipt = {"schema": 1, "campaign_id": campaign_id, "status": "release_pending",
               "baseline": baseline, "candidate": candidate, "result_sha256": result_hash,
               "independent_review": proof, "pushed": False, "installed": False}
    release_path = area / ("adopted-" + campaign_id + ".json")
    _storage.save(release_path, receipt)
    engine.git(repo, "merge", "--ff-only", candidate)
    engine.clean(repo, candidate)
    receipt["status"] = "adopted_locally"
    _storage.save(release_path, receipt)
    return receipt
