"""Project independent finding evidence through the existing review receipts."""
import hashlib
import json
import re


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True).encode()).hexdigest()


def _digest(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


MISSING_NOTE = "learning.missing_note_reference"


def missing_reference_request(request):
    return ("learning" in request.get("required", []) and request.get("notes") == {}
            and (request.get("reflection") or {}).get("none") is True and "existing_note" not in request)


def _key(criterion, lens, description):
    return _hash(obstacle_key(criterion, lens, description))


def obstacle_key(criterion, lens, description):
    return (criterion, lens, "" if criterion == MISSING_NOTE else " ".join(description.split()))


PRIOR_RULES = (
    "\nReturn prior as an object keyed by each supplied open finding ID exactly once. A finding can be mistaken, also "
    "one from an earlier review. The author may dispute it in its own record under 'İtiraz:'. That is a claim, not proof: "
    "check it against the sources yourself. If the finding was wrong or demands something no binding requirement asks "
    "for, mark it addressed and begin its evidence with 'Withdrawn:' and the reason. If it is right but cannot be resolved "
    "within this job, keep it open and add a question that names the part of the job or criterion the orchestrator must fix.")


def response_schema(open_ids=None):
    def item(fields):
        return {"type": "object", "properties": {
            key: {"type": "string", **({"enum": values} if values else {})}
            for key, values in fields.items()}, "required": list(fields), "additionalProperties": False}

    new = item({"criterion": (), "lens": ("spec", "quality"), "description": (), "evidence": (),
                "kind": ("finding", "regression", "question")})
    prior = item({"id": (), "status": ("addressed", "not_addressed", "insufficient"), "evidence": ()})
    assessments = {"type": "array", "items": prior}
    if open_ids is not None:
        assessment = item({"status": ("addressed", "not_addressed", "insufficient"), "evidence": ()})
        assessments = {"type": "object", "properties": dict.fromkeys(open_ids, assessment),
                       "required": list(open_ids), "additionalProperties": False}
    return {"type": "object", "properties": {
        "new": {"type": "array", "items": new}, "prior": assessments},
        "required": ["new", "prior"], "additionalProperties": False}


def normalize(data, request):
    """Validate opt-in data from the approved adapter, never a producer assertion."""
    if "finding_review" not in data:
        return None
    value = data["finding_review"]
    goal = request.get("goal_review", {})
    criteria = {"scope", *goal.get("acceptance_criteria", {}), *request.get("acceptance_criteria", {})}
    if missing_reference_request(request):
        criteria.add(MISSING_NOTE)
    known = {row["id"] for row in goal.get("open_findings", [])}
    if not isinstance(value, dict) or set(value) != {"new", "prior"}:
        raise ValueError("Invalid independent finding review")
    schema = response_schema()["properties"]
    seen = set()
    for group, rows in value.items():
        if not isinstance(rows, list):
            raise ValueError("Invalid independent finding list")
        fields = schema[group]["items"]["properties"]
        for row in rows:
            if not isinstance(row, dict) or set(row) != set(fields) or any(
                    not isinstance(row[key], str) or not row[key].strip()
                    or ("enum" in rule and row[key] not in rule["enum"]) for key, rule in fields.items()):
                raise ValueError("Invalid independent finding evidence")
            if group == "prior":
                if row["id"] not in known or row["id"] in seen:
                    raise ValueError("Unknown or duplicate prior finding identity")
                seen.add(row["id"])
            elif row["criterion"] not in criteria:
                raise ValueError("Unknown finding criterion")
    if request.get("review_evidence", {}).get("status") == "insufficient":
        return None
    if seen != known:
        raise ValueError("Incomplete coverage of open independent findings")
    return value


def refuse_answers(data, request, questions):
    """A question the reviewer answers with "no" is a finding and refuses the work, whatever its verdict says."""
    asked = (request.get("goal_review") or {}).get("acceptance_criteria", {})
    answers = data.get("goal_results")
    refused = {key: row["evidence"].strip() for key, row in (answers if isinstance(answers, dict) else {}).items()
               if key in questions and key in asked and isinstance(row, dict) and row.get("status") == "fail"
               and isinstance(row.get("evidence"), str) and row["evidence"].strip()}
    if not refused:
        return
    review = normalize(data, request)
    if review is not None:
        left = {row["id"] for row in review["prior"] if row["status"] != "addressed"}
        told = {row["criterion"] for row in review["new"] if row["kind"] != "question"} | {
            row["criterion"] for row in request["goal_review"].get("open_findings", []) if row["id"] in left}
        review["new"] += [{"criterion": key, "lens": "quality", "description": "Cevap hayır: " + asked[key],
                           "evidence": proof, "kind": "finding"} for key, proof in refused.items() if key not in told]
    said = [f"Cevap hayır: {asked[key]} {proof}" for key, proof in refused.items()]
    data["blocking_reason"] = " ".join(filter(None, (data.get("blocking_reason"), *said)))
    if data["verdict"] == "pass":
        data["verdict"] = "fail"


def feedback(rejected, version):
    result = {"blocking_reason": rejected.get("blocking_reason") or "",
              "findings": rejected.get("findings") or "", "evidence": rejected.get("evidence") or {}}
    for field in ("verdict", "request_sha256", "response_sha256", "finding_review"):
        if rejected.get(field) is not None:
            result[field] = rejected[field]
    result["version"] = version
    return result


def turn_history(receipt):
    """Use the same turn identity for earlier Stop rejections in this receipt."""
    source = {**(receipt.get("goal_binding") or {}), "nonce": receipt.get("nonce")}
    return [{"status": "unverified", "version": entry["version"], "receipt_identity": source,
             "review_feedback": entry} for entry in receipt.get("review_feedback_history", [])]


def open_findings(history):
    """Reconstruct open findings from receipts in order, retaining first-source identity."""
    active = {}
    by_id = {}
    for row in (entry for attempt in history for entry in (*attempt.get("stop_rejections", []), attempt)):
        rejected = row.get("review_feedback") or {}
        current = row.get("independent_findings") or rejected
        version = current.get("version", row.get("version"))
        if version != row.get("version"):
            continue
        review = current.get("finding_review") or {}
        # A fresh rejection can confirm the old fix while identifying a different
        # defect. Insufficient and legacy responses do not clear findings.
        if current.get("verdict") in ("pass", "fail"):
            for assessment in review.get("prior", []):
                finding_id = assessment["id"]
                if assessment["status"] == "addressed" and finding_id in by_id:
                    active.pop(by_id.pop(finding_id))
        # A question asks the orchestrator about intent; it is not a defect.
        new = [item for item in review.get("new", []) if item.get("kind") != "question"]
        if rejected and not new:
            description = "\n".join(dict.fromkeys(
                text for text in (rejected.get("blocking_reason"), rejected.get("findings")) if text))
            unresolved = any(item["status"] != "addressed" for item in review.get("prior", []))
            if description and not unresolved:
                new = [{"criterion": "scope", "lens": "spec", "description": description,
                        "evidence": (rejected.get("evidence") or {}).get("independent") or description,
                        "kind": "finding"}]
        for finding in new:
            key = _key(finding["criterion"], finding["lens"], finding["description"])
            if key in active:
                continue
            hashes = {field: current[field] for field in ("request_sha256", "response_sha256")
                      if _digest(current.get(field))}
            source = {**row.get("receipt_identity", {}), **hashes, "version": version}
            identity = _hash([key, source])
            active[key] = {**finding, "id": identity, "source_receipt": source}
            by_id[identity] = key
    return list(active.values())


def persistent(history, limit):
    """The newest review left open a finding that has now survived `limit` reviews, or a multiple of it.

    Other findings may come and go, and short turns without a review may lie between."""
    def left_open(row):
        review = (row.get("review_feedback") or {}).get("finding_review") or {}
        return {item["id"] for item in review.get("prior", []) if item["status"] != "addressed"}
    return any(sum(name in left_open(row) for row in history) % limit == 0 for name in left_open(history[-1]))


class ReviewRejected(ValueError):
    """Rejected review can still supply independently produced process observations."""
    def __init__(self, message, quality=None, verdict=None, request_sha256=None, response_sha256=None,
                 blocking_reason=None, findings=None, evidence=None, finding_review=None, version=None):
        super().__init__(message)
        self.quality = quality
        self.verdict = verdict
        self.request_sha256 = request_sha256
        self.response_sha256 = response_sha256
        self.blocking_reason = blocking_reason
        self.findings = findings
        self.evidence = evidence
        self.finding_review = finding_review
        self.version = version

    def diagnostic(self):
        """Bounded local evidence only; a rejected response never becomes an accepted receipt."""
        result = {"verdict": self.verdict, "request_sha256": self.request_sha256,
                  "response_sha256": self.response_sha256, "blocking_reason": self.blocking_reason,
                  "findings": self.findings, "evidence": self.evidence,
                  "process_quality": self.quality}
        if self.finding_review is not None:
            result["finding_review"] = self.finding_review
        if self.version is not None:
            result["version"] = self.version
        return result


def rejection(data, request, key, response_hash):
    """Keep the exact review's diagnostics available for a later repair."""
    from assurance import process_quality

    findings = data.get("findings")
    findings = findings if isinstance(findings, str) else ""
    blocker = data.get("blocking_reason")
    if not isinstance(blocker, str) or not blocker.strip():
        blocker = ("Reviewer did not identify a concrete blocking requirement; review remains unverified"
                   if request.get("process_evaluation") else findings)
    proofs = data.get("evidence")
    evidence = ({name: proofs[name] for name in request["required"]
                 if isinstance(proofs.get(name), str)} if isinstance(proofs, dict) else {})
    return ReviewRejected("Independent reviewer did not pass (" + data["verdict"] + "): " + blocker,
                          process_quality(data.get("process_quality")), data["verdict"], key,
                          response_hash, blocking_reason=blocker, findings=findings, evidence=evidence,
                          finding_review=normalize(data, request), version=request.get("version"))


def evaluate_receipt(state, receipt, version):
    """The goal is finished only on current, independently verified evidence."""
    from assurance import acceptance_results

    result = {"status": receipt["status"], "version": version,
              "failures": receipt.get("failures", []), "results": {}}
    previous = turn_history(receipt)
    if previous:
        result["stop_rejections"] = previous
    if receipt.get("strayed"):
        result["strayed"] = receipt["strayed"]
    if receipt["status"] != "verified":
        if receipt.get("failed_checks"):
            result["failed_checks"] = receipt["failed_checks"]
        for key in ("tool_error", "reviewer_answered"):
            if receipt.get(key):
                result[key] = receipt[key]
        rejected = receipt.get("rejected_review")
        if rejected and rejected.get("version", version) == version:
            result["review_feedback"] = feedback(rejected, version)
            mechanical = receipt.get("mechanical_evidence", {})
            reflection = receipt.get("reflection") or {}
            result["review_context_sha256"] = _hash([
                mechanical.get("project_setup"), mechanical.get("approved_config_sha256"),
                reflection.get("notes"), reflection.get("existing_note"), (receipt.get("sync") or {}).get("head"),
                # The setup journal already binds all owner inputs. The lifecycle
                # decision record may also contain unrelated mutable queue data.
                None if mechanical.get("project_setup") else receipt.get("decision_snapshot"),
                [(item["check_id"], item["status"], item["returncode"], item.get("output_sha256")) for item in mechanical.get("executed_checks", [])]])
        return result
    if (receipt.get("verified_version") != version
            or receipt.get("local_verified_version") != version
            or receipt.get("sync", {}).get("status") != "synced"):
        raise ValueError("Lifecycle receipt is stale or sharing is not verified")
    if receipt.get("unreviewed"):
        if state.get("review") is not False:
            raise ValueError("Goal has no independent task evidence")
        # The user's mode kept this job from the reviewer; its criteria are never reported as passed.
        return {**result, "status": "completed", "unreviewed": True,
                "results": dict.fromkeys(state["spec"]["acceptance_criteria"], "denetlenmedi")}
    proof = receipt.get("independent_evidence") or {}
    for key in ("request_sha256", "response_sha256"):
        if not re.fullmatch(r"[0-9a-f]{64}", proof.get(key, "")):
            raise ValueError("Missing independently bound goal proof")
    evidence = proof.get("evidence", {})
    if not evidence.get("independent"):
        raise ValueError("Goal has no independent task evidence")
    if receipt.get("goal_binding") is not None:
        learning = evidence.get("learning")
        if not isinstance(learning, str) or not learning.strip():
            raise ValueError("Goal has no independent learning evidence")
    criteria = state["spec"]["acceptance_criteria"]
    results = acceptance_results(criteria, proof.get("goal_results"))
    result["results"] = {k: v["status"] for k, v in results.items()}
    result["goal_evidence"] = {k: v["evidence"] for k, v in results.items()}
    result["review_sha256"] = proof["response_sha256"]
    if proof.get("finding_review") is not None:
        result["independent_findings"] = feedback({**proof, "verdict": "pass"}, version)
    result["status"] = ("completed" if all(v == "pass" for v in result["results"].values())
                        else "verified_increment")
    return result
