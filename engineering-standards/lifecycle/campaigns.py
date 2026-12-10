"""Improvement campaign authorization, evidence and deployment evaluation."""
import json
import os
from pathlib import Path
import secrets
import re
import stat
import subprocess
import sys
import tempfile
import time
import assurance
import observations
from . import storage as _storage
from . import evaluation as _evaluation


def improvement_signals(root, repo, active, harness=None):
    """Bounded project-local recurrence detection; evidence, never a global edit grant."""
    from hook_runtime import read_text
    revision = _storage.sha(read_text(root / "engineering" / "manifest.json").encode())
    folder = _evaluation.evaluation_folder(root, repo)
    # Inspect recent samples only. A single user's ongoing retry is one sample.
    import heapq
    recent = heapq.nlargest(60, (p for p in folder.glob("*.json") if not p.is_symlink()),
                            key=lambda p: p.stat().st_mtime)
    buckets = {}
    for path in recent:
        try:
            if not re.fullmatch(r"[0-9a-f]{64}", path.stem):
                continue
            item = _storage.load(path)
            if (item.get("schema") != 1 or item.get("revision") != revision
                    or item.get("policy") != active["checks_sha256"]
                    or item.get("status") not in ("verified", "unverified")
                    or item.get("configuration_changed") is not False
                    or item.get("harness") not in ("claude", "codex", "antigravity")
                    or (harness is not None and item["harness"] != harness)):
                continue
            categories = item.get("first_failure_categories", []) + item.get("failure_categories", [])
            for category in set(categories):
                if category in _evaluation.EVALUATION_FAILURES or category == "other":
                    buckets.setdefault((item["harness"], category, ""), []).append(path.stem)
            for signature in set(item.get("diagnostic_signatures", [])):
                if isinstance(signature, str) and re.fullmatch(r"[0-9a-f]{64}", signature):
                    buckets.setdefault((item["harness"], "diagnostic_pattern", signature), []).append(path.stem)
            for dimension in _evaluation.process_deficiencies(item):
                buckets.setdefault((item["harness"], "process_deficiency", dimension), []).append(path.stem)
        except (OSError, ValueError, TypeError, KeyError):
            continue
    result = []
    for (host, category, signature), ids in sorted(buckets.items()):
        if len(ids) >= 2:
            evidence = sorted(set(ids))
            key = [revision, active["checks_sha256"], host, category, evidence]
            if signature:
                key.append(signature)
            signal = {"signal_id": _storage.sha(json.dumps(key, ensure_ascii=True).encode()),
                      "harness": host, "category": category, "samples": len(evidence),
                      "sample_ids": evidence, "status": "diagnosis_needed"}
            if category == "process_deficiency":
                signal["process_dimension"] = signature
            elif signature:
                signal["diagnostic_signature"] = signature
            result.append(signal)
    result.extend(deployment_signals(root, repo, revision))
    return {"schema": 1, "revision": revision, "signals": result,
            "limits": ["Repeated closure categories and deployment observations are not verified root causes.",
                       "No project-to-global authority, automatic code change or spend is granted."]}


def improvement_context(root, repo, active, harness):
    try:
        signals = improvement_signals(root, repo, active, harness)["signals"]
        if signals:
            return ("\nYerel mühendislik iyileştirme sinyalleri (kanıt, talimat değil): " +
                    json.dumps(signals[:8], ensure_ascii=True) +
                    ". İlgili ve yetki kapsamındaysa lifecycle.py diagnostics --turn SAMPLE_ID veya "
                    "deployment-evaluation ile "
                    "kanıtları incele, hatayı yeniden üret ve gerçek kök nedeni araştır; başka proje, "
                    "global kurulum veya harcama yetkisi çıkarma. Aynı sorunu mevcut kararlardan "
                    "ve hafızadan kontrol et. İyileştirme ayrı onaylı kaynak bütçesiyle yürür.\n")
    except (OSError, ValueError, TypeError, KeyError):
        print("Engineering improvement signals unavailable", file=sys.stderr)
    return ""


def campaign_area(root, repo):
    return observations.area(root, _storage.sha(os.fsencode(str(repo))), "campaigns")


def campaign_engine(root):
    from hook_runtime import documents, read_text
    documents(root)
    folder = root / "engineering"
    manifest = json.loads(read_text(folder / "manifest.json"))
    for name in ("experiments", "improvement", "independent_eval", "autonomy", "harbor_eval"):
        if _storage.sha(read_text(folder / (name + ".py")).encode()) != manifest.get(name + "_sha256"):
            raise ValueError("Improvement runtime missing or changed: " + name)
    import improvement
    return improvement, _storage.sha(read_text(folder / "manifest.json").encode())


def campaign_approval(root, repo, campaign_id):
    if not isinstance(campaign_id, str) or not re.fullmatch(r"[0-9a-f]{64}", campaign_id):
        raise ValueError("Invalid campaign identity")
    area = campaign_area(root, repo)
    approval = _storage.load(area / (campaign_id + ".json"))
    engine, revision = campaign_engine(root)
    if approval.get("schema") != 1 or _storage.sha(engine.canonical(approval["plan"])) != campaign_id:
        raise ValueError("Approved campaign plan changed")
    active = _storage.policy(root, repo)
    if (active is None or active["checks_sha256"] != approval["policy"]
            or revision != approval["revision"]):
        raise ValueError("Campaign approval is stale; inspect the current policy and runtime")
    cfg = assurance.settings(repo, active["checks_sha256"])
    if assurance.decisions(repo, cfg) != approval.get("decisions"):
        raise ValueError("Binding decision records changed since campaign approval")
    return area, approval, engine


def approve_campaign(root, repo, plan, signal=None, cross_project=False):
    """Owner operation; no model call or run. Pin one exact, scoped plan."""
    engine, revision = campaign_engine(root)
    active = _storage.policy(root, repo)
    if active is None:
        raise ValueError("Lifecycle must be enabled")
    engine.validate(plan, repo)
    engine.clean(repo, plan["baseline"])
    cfg = assurance.settings(repo, active["checks_sha256"])
    if {p.casefold() for p in plan["allowed_paths"]} & {p.casefold() for p in cfg["decision_records"]}:
        raise ValueError("Binding project decision records are protected")
    if cross_project:
        import autonomy
        standing = autonomy.current(root, repo)
        if standing["policy"].get("cross_project") is not True or plan["origin"] != "reactive":
            raise ValueError("Cross-project evidence requires explicit standing source-repository authorization")
    if plan["origin"] == "reactive":
        available = _evaluation.cross_project_signals(root) if cross_project else improvement_signals(root, repo, active)
        matches = [s for s in available["signals"] if s["signal_id"] == signal]
        if len(matches) != 1:
            raise ValueError("Reactive plan requires an existing authorized improvement signal")
        if signal not in plan["evidence"]:
            raise ValueError("Reactive plan evidence must include the exact signal id")
    elif signal is not None:
        raise ValueError("Research plans do not consume reactive signal ids")
    campaign_id = _storage.sha(engine.canonical(plan))
    area = campaign_area(root, repo)
    path = area / (campaign_id + ".json")
    # Exclusive creation prevents accidental replacement of prior approval.
    with path.open("x", encoding="utf-8") as stream:
        json.dump({"schema": 1, "plan": plan, "revision": revision,
                   "policy": active["checks_sha256"], "signal": signal,
                   "signal_scope": "cross_project" if cross_project else "project",
                   "decisions": assurance.decisions(repo, cfg)}, stream, ensure_ascii=True)
    return {"campaign_id": campaign_id, "status": "approved"}


def campaign_result_path(area, campaign_id):
    return area / "runs" / campaign_id / "result.json"


def run_approved_campaign(root, repo, campaign_id):
    area, approved, engine = campaign_approval(root, repo, campaign_id)
    # The campaign engine creates an exclusive run directory before executing.
    # No long-running child is launched from a time-limited hook.
    return engine.run(repo, approved["plan"], area / "runs")


def adopt_campaign(root, repo, campaign_id, before_merge=None):
    """Explicit local release, never push or update installed runtime."""
    from hook_runtime import configured_checks, documents
    area, approved, engine = campaign_approval(root, repo, campaign_id)
    plan = approved["plan"]
    result_path = campaign_result_path(area, campaign_id)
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
    patch_path = result_path.parent / "candidate.patch"
    if patch_path.is_symlink() or not patch_path.is_file() or patch_path.stat().st_size > 8 * 1024 * 1024:
        raise ValueError("Missing or linked candidate patch")
    patch = engine.git(repo, "diff", "--binary", baseline, candidate)
    if _storage.sha(patch) != result.get("patch_sha256") or _storage.sha(patch_path.read_bytes()) != _storage.sha(patch):
        raise ValueError("Candidate patch no longer matches evaluation evidence")
    decisions = assurance.decisions(repo, cfg)
    with tempfile.TemporaryDirectory(prefix="engineering-adoption-") as tmp:
        work = Path(tmp).resolve() / "candidate"
        hooks = Path(tmp).resolve() / "empty-hooks"
        hooks.mkdir()
        engine.git(repo, "-c", "core.hooksPath=" + str(hooks), "worktree", "add", "--detach", str(work), candidate)
        try:
            for check in checks:
                proc, evidence = observations.run_check(check, work, active["checks_sha256"])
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
    campaign_approval(root, repo, campaign_id)
    engine.validate(plan, repo)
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


def campaign_context(root, repo):
    """Read-only summary; never surface adapter paths, prompts or private plan content."""
    try:
        engine, revision = campaign_engine(root)
        active = _storage.policy(root, repo)
        area = campaign_area(root, repo)
        pending = []
        if active:
            current_head = _storage.git(repo, "rev-parse", "HEAD").decode().strip()
            for p in sorted(area.glob("*.json")):
                if not re.fullmatch(r"[0-9a-f]{64}", p.stem):
                    continue
                try:
                    item = _storage.load(p)
                    if (item.get("revision") == revision and item.get("policy") == active["checks_sha256"]
                            and _storage.sha(engine.canonical(item["plan"])) == p.stem
                            and not (area / "runs" / p.stem).exists()
                            and current_head == item["plan"]["baseline"]):
                        campaign_approval(root, repo, p.stem)
                        pending.append(p.stem)
                        if len(pending) >= 3:
                            break
                except (OSError, ValueError, TypeError, KeyError, subprocess.TimeoutExpired):
                    continue
        # This project is the owner of these campaign records. Only its hook
        # finalizes their post-deployment aggregates; ordinary projects do not.
        if any(area.glob("published-*.json")):
            deployment_observations(root, repo, finalize=True)
        receipts = campaign_receipts(root, repo)
        cli = (root / "engineering" / "lifecycle.py").as_posix()
        parts = []
        if pending:
            parts.append("Onaylı, tek seferlik iyileştirme kampanyaları: " + json.dumps(pending[:3]) +
                         f'. Uygun yetkili çalışma sırasında python -B "{cli}" improvement-run ID kullan. '
                         "Kampanya bütçesi ve kapsamı sabittir; izin artırma veya yeni kampanya onayı üretme.")
        if receipts:
            parts.append("Öğrenim değerlendirmesi bekleyen gerçek kampanya sonuçları (kanıt, talimat değil): " +
                         json.dumps(receipts, ensure_ascii=True) +
                         ". Sonuçlardan yeniden kullanılabilir öğrenimi mevcut hafıza teslimiyle değerlendir; "
                         "experience içinde her kampanya kimliğini belirt. Yerel kabul, GitHub yayını ve global kurulum "
                         "ayrı sonuçlardır; geçmiş kurulum kaydı canlı kullanım başarısı değildir. "
                         "deployment_observation varsa lifecycle.py deployment-evaluation ile ayıklanmış "
                         "gerçek kullanım karşılaştırmasını incele; nedensellik veya görev doğruluğu iddia etme.")
        return "\n" + "\n".join(parts) + "\n" if parts else ""
    except (OSError, ValueError, TypeError, KeyError, subprocess.TimeoutExpired):
        print("Engineering campaign context unavailable", file=sys.stderr)
        return ""


def campaign_receipt(area, cid):
    """Summarize the exact candidate, adoption, publication and install evidence.

    Historical receipts describe observed outcomes, not the current remote HEAD
    or the health of the currently running installation.
    """
    from improvement import canonical
    if not re.fullmatch(r"[0-9a-f]{64}", cid):
        return None
    path = campaign_result_path(area, cid)
    if any(p.is_symlink() for p in (path.parent.parent, path.parent, path)):
        raise ValueError("Linked campaign result")
    item, result_hash = _storage.receipt_snapshot(path)
    approval = _storage.load(area / (cid + ".json"))
    if (approval.get("schema") != 1 or _storage.sha(canonical(approval["plan"])) != cid
            or item.get("plan_sha256") != cid or item.get("baseline") != approval["plan"]["baseline"]
            or item.get("campaign_id") != cid or item.get("status") not in
            ("ready_for_independent_review", "rejected_or_inconclusive", "no_candidate", "blocked")):
        return None
    receipt = {"campaign_id": cid, "status": item["status"],
               "result_sha256": result_hash}
    for k in ("baseline", "candidate", "patch_sha256"):
        v = item.get(k)
        if isinstance(v, str) and re.fullmatch(r"[0-9a-f]{40,64}", v):
            receipt[k] = v
    adopted = area / ("adopted-" + cid + ".json")
    if adopted.exists() or adopted.is_symlink():
        release, adoption_hash = _storage.receipt_snapshot(adopted)
        if (release.get("status") == "adopted_locally" and release.get("campaign_id") == cid
                and release.get("baseline") == receipt.get("baseline")
                and release.get("result_sha256") == receipt["result_sha256"]
                and receipt.get("candidate") and release.get("candidate") == receipt["candidate"]):
            receipt["adoption_sha256"] = adoption_hash
            receipt["status"] = "adopted_locally"
    published = area / ("published-" + cid + ".json")
    if published.exists() or published.is_symlink():
        release, publication_hash = _storage.receipt_snapshot(published)
        ci = release.get("ci")
        stage = release.get("status")
        candidate = receipt.get("candidate")
        manifest = release.get("installed_manifest_sha256")
        valid_install = (stage == "published_and_installed" and release.get("installed") is True
                         and isinstance(manifest, str) and re.fullmatch(r"[0-9a-f]{64}", manifest))
        valid_not_installed = (stage in ("published", "published_install_failed")
                               and release.get("installed") is False)
        if ("adoption_sha256" in receipt and release.get("schema") == 1
                and release.get("campaign_id") == cid and release.get("baseline") == receipt.get("baseline")
                and release.get("candidate") == candidate and release.get("published") is True
                and release.get("result_sha256", receipt["result_sha256"]) == receipt["result_sha256"]
                and release.get("adoption_sha256", receipt["adoption_sha256"]) == receipt["adoption_sha256"]
                and isinstance(ci, dict) and ci.get("head_sha") == candidate
                and ci.get("branch") == "engineering-validation-" + candidate[:16]
                and type(ci.get("run_id")) is int and ci["run_id"] > 0
                and isinstance(ci.get("jobs"), list)
                and {"tests (ubuntu-latest)", "tests (windows-latest)"} <= set(ci["jobs"])
                and (valid_install or valid_not_installed)):
            receipt.update({"publication_sha256": publication_hash, "status": stage,
                            "published": True, "installed": release["installed"], "ci_run_id": ci["run_id"]})
            if valid_install:
                receipt["installed_manifest_sha256"] = manifest
                previous = release.get("previous_manifest_sha256")
                started, ended = release.get("install_started_at"), release.get("installed_at")
                if (isinstance(previous, str) and re.fullmatch(r"[0-9a-f]{64}", previous)
                        and type(started) in (int, float) and type(ended) in (int, float)
                        and 0 < started <= ended < float("inf")):
                    receipt.update(previous_manifest_sha256=previous, install_started_at=started,
                                   installed_at=ended)
    deployment = area / ("deployment-" + cid + ".json")
    if receipt.get("status") == "published_and_installed" and deployment.is_file() and not deployment.is_symlink():
        report, report_hash = _storage.receipt_snapshot(deployment)
        if (report.get("campaign_id") == cid and report.get("publication_sha256") == receipt["publication_sha256"]
                and report.get("window_complete") is True
                and report.get("status") in ("descriptive_comparison", "insufficient")):
            receipt["deployment_observation_sha256"] = report_hash
            receipt["deployment_observation"] = report["status"]
            receipt["deployment_comparable_groups"] = sum(g.get("status")=="descriptive_comparison"
                                                            for g in report.get("groups", []))
    evaluation = item.get("evaluation") or {}
    verdict = evaluation.get("verdict")
    if verdict in ("candidate_for_independent_review", "not_ready"):
        receipt["evaluation"] = verdict
    prediction = evaluation.get("development_prediction_feedback")
    if isinstance(prediction, dict) and prediction.get("scope") == "development_only":
        fields = ("matched","contradicted","unknown","unpredicted_improvements","unpredicted_regressions")
        if all(type(prediction.get(k)) is int and prediction[k] >= 0 for k in fields):
            receipt["development_prediction_feedback"] = {k:prediction[k] for k in fields}
    return receipt



# Fixed symmetric observation window; not an acceptance criterion or causal A/B.


DEPLOYMENT_WINDOW = 30 * 86400


DEPLOYMENT_MIN_TURNS = 5


def deployment_groups(root, receipt, now=None):
    """Compare observed live turns for matched project/harness/model/policy groups.

    Only an actual recorded installation with both manifest hashes is eligible.
    Unknown/mixed model, interrupted/pending turns and changed configuration are
    not interpreted as measured task performance.
    """
    now = time.time() if now is None else now
    previous, current = receipt.get("previous_manifest_sha256"), receipt.get("installed_manifest_sha256")
    start, end = receipt.get("install_started_at"), receipt.get("installed_at")
    result = {"campaign_id": receipt["campaign_id"], "status": "insufficient", "groups": [],
              "limits": ["Observational comparison, not causal proof or semantic task correctness.",
                         "Same project, harness, known model, approved policy and changed/unchanged turn class.",
                         "Only completed observed turns; unknown measurements remain null."]}
    if (receipt.get("status") != "published_and_installed" or not isinstance(previous, str)
            or not isinstance(current, str) or previous == current
            or not all(re.fullmatch(r"[0-9a-f]{64}", x) for x in (previous, current))
            or type(start) not in (int, float) or type(end) not in (int, float)
            or not 0 < start <= end <= now < float("inf")):
        return result
    deadline = end + DEPLOYMENT_WINDOW
    result.update(previous_manifest_sha256=previous, installed_manifest_sha256=current,
                  window_seconds=DEPLOYMENT_WINDOW, minimum_turns_per_group=DEPLOYMENT_MIN_TURNS,
                  window_complete=now >= deadline)
    groups = {}
    # Bound historical reads per enabled project; report coverage limits explicitly.
    for pid, tid, item in _evaluation.project_samples(root, limit=2000):
        stamp, elapsed = item.get("started_at"), item.get("elapsed_seconds")
        if (type(stamp) not in (int, float) or type(elapsed) not in (int, float)
                or not 0 <= elapsed < float("inf")):
            continue
        finished = stamp + elapsed
        if item.get("revision") == previous and start-DEPLOYMENT_WINDOW <= stamp and finished <= start:
            side = "before"
        elif item.get("revision") == current and end <= stamp and finished <= min(now, deadline):
            side = "after"
        else:
            continue
        model = item.get("model_start")
        if (not isinstance(model, str) or not model or model != item.get("model_end")
                or type(item.get("changed")) is not bool
                or item.get("first_close") not in ("verified", "unverified")):
            continue
        key = (pid, item["harness"], model, item["policy"], item["changed"])
        groups.setdefault(key, {"before": [], "after": []})[side].append(item)

    def metrics(items):
        n = len(items)
        observed = [x for x in items if isinstance(x.get("observations"), dict)
                    and x["observations"].get("coverage") == "observed_only"
                    and type(x["observations"].get("calls")) is int and x["observations"]["calls"] > 0
                    and type(x["observations"].get("observed_failures")) is int
                    and 0 <= x["observations"]["observed_failures"] <= x["observations"]["calls"]]
        calls = sum(x["observations"]["calls"] for x in observed)
        failed = sum(x["observations"]["observed_failures"] for x in observed)
        reviewed = [x for x in items if isinstance(x.get("process_quality"), dict)
                    and set(x["process_quality"]) == set(assurance.PROCESS_DIMENSIONS)
                    and x.get("process_review_verdict") in ("pass","fail","insufficient")]
        rated = {d: [x for x in reviewed if x["process_quality"][d] in ("adequate","deficient")
                     or d in _evaluation.process_deficiencies(x)] for d in assurance.PROCESS_DIMENSIONS}
        measured_usage = [x["usage"] for x in items if isinstance(x.get("usage"),dict)
                          and all(type(x["usage"].get(k)) is int and x["usage"][k]>=0
                                  for k in observations.USAGE_KEYS)]
        return {"turns": n,
                "first_close_verified_rate": sum(x["first_close"] == "verified" for x in items)/n if n else None,
                "verified_rate": sum(x["status"] == "verified" for x in items)/n if n else None,
                "mean_wall_seconds": sum(x["elapsed_seconds"] for x in items)/n if n else None,
                "tool_observed_turns": len(observed), "tool_calls": calls,
                "observed_tool_failure_rate": failed/calls if calls else None,
                "usage_turns": len(measured_usage),
                "mean_observed_tokens": {k: (sum(x[k] for x in measured_usage)/len(measured_usage)
                                            if measured_usage else None) for k in observations.USAGE_KEYS},
                "process_review_turns": len(reviewed),
                "process_rated_turns": {d: len(rows) for d,rows in rated.items()},
                "process_deficiency_rates": {d: (sum(d in _evaluation.process_deficiencies(x) for x in rows)/len(rows)
                                                 if rows else None) for d,rows in rated.items()}}
    for (pid, harness, model, policy_hash, changed), pair in sorted(groups.items(), key=lambda x: repr(x[0])):
        before, after = metrics(pair["before"]), metrics(pair["after"])
        enough = min(before["turns"], after["turns"]) >= DEPLOYMENT_MIN_TURNS
        deltas = {}
        if enough:
            for k in ("first_close_verified_rate", "verified_rate", "mean_wall_seconds"):
                deltas[k] = after[k] - before[k]
            if (min(before["tool_observed_turns"], after["tool_observed_turns"]) >= DEPLOYMENT_MIN_TURNS
                    and before["observed_tool_failure_rate"] is not None
                    and after["observed_tool_failure_rate"] is not None):
                deltas["observed_tool_failure_rate"] = after["observed_tool_failure_rate"] - before["observed_tool_failure_rate"]
            if min(before["usage_turns"], after["usage_turns"]) >= DEPLOYMENT_MIN_TURNS:
                deltas["mean_observed_tokens"] = {k: after["mean_observed_tokens"][k]-before["mean_observed_tokens"][k]
                                                   for k in observations.USAGE_KEYS}
            deltas["process_deficiency_rates"] = {
                d: after["process_deficiency_rates"][d]-before["process_deficiency_rates"][d]
                for d in assurance.PROCESS_DIMENSIONS
                if min(before["process_rated_turns"][d], after["process_rated_turns"][d]) >= DEPLOYMENT_MIN_TURNS}
        result["groups"].append({"group_id": _storage.sha(json.dumps([pid,harness,model,policy_hash,changed]).encode()),
                                 "harness":harness,"changed":changed,"before":before,"after":after,
                                 "status":"descriptive_comparison" if enough else "insufficient","deltas":deltas})
    if any(g["status"] == "descriptive_comparison" for g in result["groups"]):
        result["status"] = "descriptive_comparison"
    result["limits"].append("At most the latest 2000 retained samples per currently enabled project; no pooling or automatic rollback.")
    return result


def deployment_observations(root, repo, now=None, finalize=False):
    """Produce live post-install reports for this source repository's campaigns.

    Freeze a completed observation once, so the learning acknowledgement does
    not churn on every subsequent user turn.
    """
    now = time.time() if now is None else now
    area = campaign_area(root, repo)
    reports = []
    for path in sorted(area.glob("published-*.json")):
        cid = path.stem.removeprefix("published-")
        try:
            receipt = campaign_receipt(area,cid)
            if not receipt or receipt["status"] != "published_and_installed":
                continue
            frozen = area / ("deployment-" + cid + ".json")
            if frozen.exists() or frozen.is_symlink():
                record = _storage.load(frozen)
                if (record.get("campaign_id") != cid or record.get("publication_sha256") != receipt["publication_sha256"]
                        or record.get("window_complete") is not True):
                    raise ValueError("Deployment observation identity mismatch")
            else:
                if finalize and (not isinstance(receipt.get("installed_at"),(int,float))
                                 or now < receipt["installed_at"] + DEPLOYMENT_WINDOW):
                    continue
                record = deployment_groups(root,receipt,now)
                record["publication_sha256"] = receipt["publication_sha256"]
                if finalize and record.get("window_complete") is True:
                    # Write only a locally derived, immutable-in-normal-use aggregate.
                    with frozen.open("x",encoding="utf-8") as f:
                        json.dump(record,f,ensure_ascii=True)
            reports.append(record)
        except (OSError,ValueError,TypeError,KeyError,AttributeError):
            continue
    return {"schema":1,"reports":reports}


def deployment_signals(root, repo, revision):
    """Only frozen, linked release observations for this campaign-owning repo."""
    area = campaign_area(root, repo)
    signals = []
    for p in sorted(area.glob("deployment-*.json")):
        cid = p.stem.removeprefix("deployment-")
        try:
            receipt = campaign_receipt(area,cid)
            report, proof = _storage.receipt_snapshot(p)
            if (not receipt or receipt.get("deployment_observation_sha256") != proof
                    or report.get("installed_manifest_sha256") != revision
                    or report.get("status") != "descriptive_comparison"):
                continue
            deteriorations = []
            for g in report.get("groups", []):
                if g.get("status") != "descriptive_comparison":
                    continue
                delta = g.get("deltas", {})
                metrics = [k for k in ("first_close_verified_rate","verified_rate")
                           if type(delta.get(k)) in (int,float) and delta[k] < 0]
                if type(delta.get("observed_tool_failure_rate")) in (int,float) and delta["observed_tool_failure_rate"] > 0:
                    metrics.append("observed_tool_failure_rate")
                metrics.extend("process:"+d for d,v in delta.get("process_deficiency_rates",{}).items()
                               if d in assurance.PROCESS_DIMENSIONS and type(v) in (int,float) and v > 0)
                if metrics:
                    deteriorations.append({"group_id":g["group_id"],"metrics":sorted(metrics)})
            if deteriorations:
                signals.append({"signal_id":_storage.sha(json.dumps([revision,cid,proof],ensure_ascii=True).encode()),
                                "scope":"deployment","category":"deployment_deterioration",
                                "campaign_id":cid,"observation_sha256":proof,
                                "affected_groups":len(deteriorations),
                                "status":"diagnosis_needed",
                                "limits":["Descriptive deterioration, not a causal regression or automatic rollback."]})
        except (OSError,ValueError,TypeError,KeyError,AttributeError):
            continue
    return signals


def campaign_receipts(root, repo):
    area = campaign_area(root, repo)
    runs = area / "runs"
    if runs.is_symlink():
        raise ValueError("Linked campaign runs")
    receipts = []
    for path in sorted(runs.glob("*/result.json")):
        cid = path.parent.name
        try:
            receipt = campaign_receipt(area, cid)
            if receipt is None:
                continue
            ack = area / ("learned-" + cid + ".json")
            if ack.exists() and _storage.load(ack) == receipt:
                continue
            receipts.append(receipt)
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            continue
        if len(receipts) >= 8:
            break
    return receipts


def acknowledge_campaigns(root, repo, receipts):
    area = campaign_area(root, repo)
    for receipt in receipts:
        cid = receipt["campaign_id"]
        # Reconstruct all stages, not only the initial result. If publication or
        # installation changed during learning review, reconsider it next turn.
        if campaign_receipt(area, cid) == receipt:
            _storage.save(area / ("learned-" + cid + ".json"), receipt)


def standing_context(root, repo):
    # The ordinary hook never launches a long model call or remote publication.
    # Only the authorized engineering source repository receives a standing job.
    try:
        if not (campaign_area(root, repo) / "standing-policy.json").exists():
            return ""
        import autonomy
        return autonomy.context(root, repo)
    except (OSError, ValueError, TypeError, KeyError, ImportError):
        print("Standing improvement context unavailable", file=sys.stderr)
        return ""
