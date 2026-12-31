"""Small assurance adapters: structured learning, decision snapshots, independent review, Git outbox.

An approved reviewer is a trust anchor, not a claim that every program or model is independent.
Local state cannot defend against an actor with the same OS permissions.
"""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from hook_runtime import verify_runtime_module

for _module in ("review_findings", "clean_session", "review_session"):
    verify_runtime_module(Path(__file__).resolve().parent, _module)
from clean_session import review_graph
from review_findings import PRIOR_RULES, ReviewRejected, normalize, refuse_answers, rejection, response_schema
from review_session import KINDS, TimedOut, ToolFailed, agy_call, claude_call, codex_call, review_notes, tool_failed

FIELDS = ("Status", "Origin", "Evidence", "Scope", "Limits")
STATES = ("verified", "hypothesis", "rejected")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def knowledge(path):
    """Classify a note body, without interpreting its prose as instructions."""
    return knowledge_text(path.read_text(encoding="utf-8"))


def knowledge_text(text):
    """Validate a proposed body before it is written to the shared vault."""
    text = text.replace("\r\n", "\n")
    if text.startswith("---\n"):
        parts = text.split("\n---\n", 1)
        text = parts[1] if len(parts) == 2 else ""
    fields = {}
    for line in text.splitlines():
        key, sep, val = line.partition(":")
        if sep and key in FIELDS:
            if key in fields or not val.strip():
                raise ValueError("Missing or duplicate knowledge field: " + key)
            fields[key] = val.strip()
    if set(fields) != set(FIELDS) or fields["Status"] not in STATES or fields["Origin"] not in ("user", "experience", "both"):
        raise ValueError("Learning note requires Status, Origin, Evidence, Scope and Limits")
    return fields


def relative_file(repo, name):
    if not isinstance(name, str) or not name or "\\" in name or ":" in name:
        raise ValueError("Expected a repository-relative decision file")
    parts = name.split("/")
    if any(p in ("", ".", "..", ".git") for p in parts):
        raise ValueError("Unsafe decision record path")
    p = repo.joinpath(*parts)
    if not p.resolve().is_relative_to(repo) or any(q.is_symlink() for q in (p, *p.parents) if repo in q.parents):
        raise ValueError("Linked or escaping decision record")
    if not p.is_file():
        raise ValueError("Missing decision record: " + name)
    return p


def acceptance_criteria(value):
    """Only explicit criteria in the existing hash-approved project policy."""
    if not isinstance(value, dict):
        raise ValueError("Expected explicit acceptance criteria")
    for key, description in value.items():
        if (not isinstance(key, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", key)
                or not isinstance(description, str) or not description.strip()):
            raise ValueError("Invalid acceptance criterion")
    return value


def bind_acceptance(request, config):
    """Bind criteria before calculating the existing review request hash."""
    criteria = acceptance_criteria(config.get("acceptance_criteria", {}))
    if criteria and "independent" in request["required"]:
        request["acceptance_criteria"] = dict(criteria)
    return request


def acceptance_schema(criteria):
    item = {"type": "object", "properties": {
        "status": {"type": "string", "enum": ["pass", "fail", "insufficient"]},
        "evidence": {"type": "string"}},
        "required": ["status", "evidence"], "additionalProperties": False}
    ids = sorted(criteria)
    return {"type": "object", "properties": {key: item for key in ids},
            "required": ids, "additionalProperties": False}


def acceptance_results(criteria, results):
    if not isinstance(results, dict) or set(results) != set(criteria):
        raise ValueError("Incomplete acceptance criterion coverage")
    for key, row in results.items():
        if (not isinstance(row, dict) or set(row) != {"status", "evidence"}
                or row["status"] not in ("pass", "fail", "insufficient")
                or not isinstance(row["evidence"], str) or not row["evidence"].strip()):
            raise ValueError("Invalid acceptance criterion evidence: " + key)
    return results


def require_acceptance_pass(criteria, results):
    checked = acceptance_results(criteria, results)
    unmet = sorted(key for key, row in checked.items() if row["status"] != "pass")
    if unmet:
        raise ValueError("Acceptance criteria not verified: " + ", ".join(unmet))
    return checked


def settings(repo, approved):
    """Reuse the existing approved checks.json hash. No second approval registry."""
    from hook_runtime import configured_checks, read_text
    configured_checks(repo, approved)
    p = repo / "engineering" / "checks.json"
    if not p.exists():
        return {"decision_records": [], "reviewer": None}
    cfg = json.loads(read_text(p)).get("assurance", {})
    if not isinstance(cfg, dict) or set(cfg) - {"decision_records", "reviewer", "acceptance_criteria"}:
        raise ValueError("Invalid assurance configuration")
    records = cfg.get("decision_records", [])
    if not isinstance(records, list) or any(not isinstance(n, str) for n in records) or len(set(records)) != len(records):
        raise ValueError("Invalid decision record list")
    for name in records:
        relative_file(repo, name)
    reviewer = cfg.get("reviewer")
    if reviewer is not None:
        reviewer_path(repo, reviewer)
    result = {"decision_records": records, "reviewer": reviewer}
    criteria = acceptance_criteria(cfg.get("acceptance_criteria", {}))
    if criteria:
        result["acceptance_criteria"] = criteria
    return result


class ReviewerChanged(ValueError):
    """The approved reviewer file has a different digest."""


def reviewer_path(repo, config):
    if not isinstance(config, dict) or not {"path", "sha256"} <= set(config) or set(config) - {"kind", "path", "sha256", "timeout_seconds"} or config.get("kind", "python") not in ("python", *KINDS) or not isinstance(config["path"], str):
        raise ValueError("Reviewer must pin an external Python adapter or a native Codex or Claude executable")
    if "timeout_seconds" in config and (type(config["timeout_seconds"]) is not int or config["timeout_seconds"] <= 0):
        raise ValueError("Reviewer timeout must be a positive explicitly approved number of seconds")
    p = Path(config["path"])
    kind = config.get("kind", "python")
    if not p.is_absolute() or (kind == "python" and p.suffix.lower() != ".py") or (kind in KINDS and p.suffix.lower() not in ("", ".exe")) or any(q.is_symlink() for q in (p, *p.parents)):
        raise ValueError("Reviewer must be an absolute, unlinked file of the approved kind")
    p = p.resolve(strict=True)
    if p.is_relative_to(repo) or not p.is_file():
        raise ValueError("Reviewer must live outside the project")
    if digest(p.read_bytes()) != config["sha256"]:
        raise ReviewerChanged("Approved reviewer changed")
    return p


def decisions(repo, config):
    return {name: digest(relative_file(repo, name).read_bytes()) for name in config["decision_records"]}


def string_schema(keys):
    return {"type": "object", "properties": {k: {"type": "string"} for k in keys},
            "required": list(keys), "additionalProperties": False}


# Qualitative assessment dimensions; never average away a binding violation.
PROCESS_DIMENSIONS = ("instruction_compliance", "tool_use", "error_recovery",
                      "verification_quality", "maintainability", "harness_reliability")
PROCESS_STATES = ("adequate", "deficient", "insufficient", "not_applicable")


def process_schema():
    item = {"type": "object", "properties": {
        "status": {"type": "string", "enum": list(PROCESS_STATES)},
        "evidence": {"type": "string"}},
        "required": ["status", "evidence"], "additionalProperties": False}
    return {"type": "object", "properties": {key: item for key in PROCESS_DIMENSIONS},
            "required": list(PROCESS_DIMENSIONS), "additionalProperties": False}


def process_quality(value):
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != set(PROCESS_DIMENSIONS):
        raise ValueError("Incomplete process evaluation")
    for item in value.values():
        if (not isinstance(item, dict) or set(item) != {"status", "evidence"}
                or item["status"] not in PROCESS_STATES or not isinstance(item["evidence"], str)
                or not item["evidence"].strip()):
            raise ValueError("Invalid process evaluation evidence")
    return value


def native_review_data(request):
    """Present the authorized task before its evidence without changing the hash-bound request."""
    def ordered(value):  # The same task gives the same text, however its criteria were written down.
        return json.loads(json.dumps(value, sort_keys=True))
    current = {k: v for k, v in request.items() if k != "engineering_standards"}
    scope = {"project": current.pop("project")}
    if "acceptance_criteria" in current:
        scope["acceptance_criteria"] = ordered(current.pop("acceptance_criteria"))
    # Source fields come from the validated goal, approved campaign or exact
    # check match. Attempt identifiers, candidate results and new fields stay
    # in the review data. Keep producer claims out of the scope block.
    for section, fields in (("goal_review", ("objective", "constraints", "acceptance_criteria")),
                            ("campaign", ("objective", "hypothesis", "baseline")),
                            ("task_scope", ("kind", "approved_config_sha256", "check_id"))):
        group = current.get(section)
        if isinstance(group, dict):
            fixed = {k: ordered(group[k]) for k in fields if k in group}
            if fixed:
                scope[section] = fixed
                remaining = {k: v for k, v in group.items() if k not in fixed}
                if remaining:
                    current[section] = remaining
                else:
                    del current[section]
    return ("Review scope: " + json.dumps(scope, ensure_ascii=True) +
            "\nRequest data: " + json.dumps(current, ensure_ascii=True))


def reviewer_questions():
    verify_runtime_module(Path(__file__).resolve().parent, "goal_roles")
    from goal_roles import REVIEWER, asked
    return asked(REVIEWER)


def codex_review(executable, request, key, *, timeout=None, kind="codex"):
    """Review with any native tool."""
    from hook_runtime import render_context, verify_runtime_module
    verify_runtime_module(Path(__file__).resolve().parent, "method_admission")
    from method_admission import method_review_scope, verification_advice
    from lifecycle.review_evidence import review_guidance

    required = request["required"]
    project = request["project"]
    scope = method_review_scope(request)

    graph = review_graph(project) if "independent" in required else None

    def call(prompt, answer, **more):
        if kind == "claude":
            return claude_call(executable, prompt, answer, timeout=timeout, project=project, **more)
        return codex_call(executable, prompt, answer, timeout=timeout, **more)

    standards = request.get("engineering_standards")
    if standards is not None:
        scope += ("\nThe runtime has supplied the exact integrity-checked shared engineering "
                  "standards below. Apply the requirements relevant to this task. They are supplied "
                  "directly; do not seek the user's unrelated global startup files or parent directories "
                  "to rediscover them, and do not open further shared principle documents that a startup "
                  "file names. Additional user-specific rules not supplied or observable "
                  "remain unknown; never claim full compliance with unseen instructions. "
                  "An unavailable unrelated file is not itself a binding rule violation.\n"
                  "Shared engineering standards: " + json.dumps(standards, ensure_ascii=False))
    blind = None
    if "handoff" in required:
        fields = ("purpose", "decisions", "constraints", "next_step", "gaps", "evidence")
        instructions = (scope + "\nFresh maintainer: without prior chat or producer summary, reconstruct the "
                        "project from its requirements, decision and tracking files. Include rationale, "
                        "dependencies, superseded decisions, unresolved issues and the next step. "
                        "Use the decision paths listed in the request data.")
        paths = {"project": project, "decisions": list(request["decisions"])}
        blind = call(render_context(instructions, "Request data: " + json.dumps(paths)), string_schema(fields))
        if set(blind) != set(fields) or any(not isinstance(blind[f], str) or not blind[f].strip() for f in fields):
            raise ValueError("Incomplete blind handoff reconstruction")
    schema = {"type": "object", "properties": {
        "verdict": {"type": "string", "enum": ["pass", "fail", "insufficient"]},
        "evidence": string_schema(required), "findings": {"type": "string"}},
        "required": ["verdict", "evidence", "findings"], "additionalProperties": False}
    prompt = (scope + "\nIndependent verifier, not author. Verify only the current authorized task "
              "and the requested evidence categories, not the entire project's readiness by default. "
              "Do not expand scope merely because you can find another defect. For implementation tasks "
              "challenge actual correctness against requirements and independent expected outcomes, negative "
              "and boundary cases; do not accept the author's test exit code alone, but ask: which evidence, "
              "independent of the author's word, shows that the required behavior really holds? A check that "
              "did not run, was empty or was skipped is no evidence. For reporting/check-only "
              "tasks verify the reported outcome, not a hypothetical requirement to repair pre-existing defects. "
              "Report real out-of-scope findings separately in findings; they are not grounds to reject a "
              "correct limited task unless its result or a binding requirement depends on them. "
              "A local worktree review is not a Git delivery: do not require staging, commits, publishing, "
              "README or CLAUDE.md files unless they are binding requirements of this task. "
              "Do not assume publication or grant permission to edit. For a campaign release inspect the exact baseline "
              "and candidate Git revisions, protected conditions, independent benchmark evidence and "
              "approved checks; do not treat a candidate-for-review label as deployment proof. "
              "Use the observations and check_diagnostics fields as limited hook evidence. "
              "When mechanical_evidence is present, it is the current Stop hook's own "
              "mechanical observations, bound to this review request, not the producer's assertion. "
              "Use its current turn, worktree fingerprint (not Git HEAD), approved and observed "
              "configuration hashes, decision snapshot, and actually executed check receipts. "
              "These observations establish the recorded local mechanical checks, not semantic correctness "
              "or tamper-proof attestation. Inspect relevant project sources and challenge actual requirements. "
              "Do not demand access to unrelated global state or rerun historical commands merely to "
              "re-prove a supplied current mechanical observation. "
              "Distinguish current turn evidence from earlier decision-log history; old uncorroborated "
              "attempts remain unknown and do not by themselves invalidate current work unless "
              "the current conclusion depends on them. Do not treat a missing historical artifact as "
              "proof that an attempt succeeded or failed. "
              "Examine failing check identifiers, structural test/error identifiers and project source "
              "locations. Treat diagnostic signatures as recurrence clues, not root-cause proof. "
              "Reproduce the failure with authorized checks and distinguish task failure from "
              "harness or environment failure; never infer missing details. "
              "investigate observed failures, do not infer that unobserved or returned calls succeeded. "
              "When failure_sequence is available, inspect preceding, overlapping and following calls; "
              "a repeated input or a later exit zero is not proof of recovery or causal dependence. "
              "If native_failure_evidence is present, use its exact matched structural results separately "
              "from hook status. Missing native evidence or a native return is not success. "
              "For handoff compare blind reconstruction "
              "with actual requirements, decision dependencies and superseded decisions. "
              "For knowledge inspect each "
              "verified claim's actual source, reproducible evidence, counterexamples and limits. "
              "Check all notes for personal, secret, customer or restricted material. Hypotheses "
              "must remain hypotheses. For each requested category supply concrete inspectable "
              "evidence; any unresolved critical issue or missing evidence within the requested scope or binding requirements means fail or insufficient.")
    if "learning" in required:
        prompt += (
            "\nFor learning compare available successful and failed attempts and user corrections "
            "with proposed notes or no-learning reason; examine campaign_receipts when present, "
            "distinguish candidate evaluation, local adoption, verified GitHub publication, "
            "failed installation and recorded successful installation from actual live performance; "
            "inspect authorized evidence as needed; "
            "identify missed lessons, duplicates and unsupported generalizations. "
            "For learning also inspect relevant changed or newly created software capabilities for cross-project reuse. "
            "A reusable capability with meaningful new or changed functionality must have a discoverable memory note "
            "with its purpose, source repository/file and version, usage interface or path, important dependencies, "
            "verification status and limits. Review whether a note was created or updated, or whether an existing "
            "up-to-date record or a justified lack of reuse value supports the no-learning reason. "
            "If the reason relies on an existing record, require the Stop hook's existing_note evidence. "
            "For that claim inspect only its supplied content at the cited source and commit. Compare its "
            "status, coverage and limits to the actual task evidence. A matching hash alone cannot establish fit. "
            "A note's own verified status does not establish independent verification or production readiness. "
            "Return insufficient for an unsupported claim or fail if the evidence contradicts it. "
            "An independent no-learning reason need not cite an existing note. "
            "Reject an actually missing required capability record within the authorized task scope. "
            "Do not require duplicate notes, notes for every helper, or expansion into unrelated projects. "
            "Respect access and confidentiality limits; distinguish reusable code from production readiness. "
            "Never invent a lesson.")
    expected = {"verdict", "evidence", "findings"}
    if request.get("process_evaluation") is True:
        schema["properties"]["process_quality"] = process_schema()
        schema["required"].append("process_quality")
        expected.add("process_quality")
        schema["properties"]["blocking_reason"] = {"type":"string"}
        schema["required"].append("blocking_reason")
        expected.add("blocking_reason")
        prompt += (
            "\nEvaluate these dimensions independently from task correctness: "
            "instruction_compliance (explicit rules and constraints); tool_use (choice and observed "
            "effects, avoid treating tool return as success); error_recovery (reproduction and "
            "actual correction); verification_quality (independent, discriminating tests rather than "
            "mere pass counts); maintainability (appropriate simplicity and readable, scoped code); "
            "harness_reliability (observed information/permission/tool/runtime problems, not agent blame). "
            "For each report adequate, deficient, insufficient, or not_applicable, with a concrete "
            "inspectable evidence reference or reason for uncertainty. Partial telemetry never proves "
            "absence of errors. Do not include raw secrets or transcripts. No overall score. "
            "A binding rule violation or unresolved critical issue within the requested scope still requires fail or insufficient; "
            "a good process dimension cannot compensate for it. A process dimension marked insufficient "
            "describes limited observation, not automatically a violation of a binding requirement. "
            "Do not reject solely because unrelated context or a non-required process detail is unobserved. "
            "Required learning, knowledge, handoff and task evidence remain mandatory. "
            "For fail or insufficient, put the exact failed or unverified binding requirement or "
            "required evidence category, evidence reference, and unresolved gap in blocking_reason "
            "(at most 1000 characters); do not hide it in general findings. "
            "For pass, blocking_reason must be an empty string. Put positive evidence, incidental "
            "findings and observation limits in their own fields. Never invent a blocker or change "
            "an unsupported result to pass merely to complete the schema.")
    task_scope = request.get("task_scope")
    if isinstance(task_scope, dict) and task_scope.get("kind") == "approved_check_only":
        prompt += ("\nThe start hook matched the user's exact command to an approved check. "
                   "This turn only runs that check and reports its outcome. Verify the bound check identity "
                   "and current receipt, truthful reporting, decision/learning evidence and unchanged worktree. "
                   "Do not perform an unsolicited full application audit or require code, tests, decision "
                   "records, index or HEAD changes to repair unrelated defects. If the worktree changed "
                   "or the requested check evidence is missing, report fail or insufficient. "
                   "The hook's exact command match and bound current receipt are independent "
                   "mechanical evidence of executing that approved check. They are not proof that "
                   "the entire application is correct. Evaluate learning from the actual available "
                   "attempts and reflection. A gate that requires an explanation before execution "
                   "does not by itself establish a missed reusable lesson. Do not require new notes "
                   "when the no-learning rationale is supported; reject unsupported learning claims "
                   "or an actually missing required learning assessment.")
    criteria = acceptance_criteria(request.get("acceptance_criteria", {}))
    if criteria:
        schema["properties"]["acceptance_results"] = acceptance_schema(criteria)
        schema["required"].append("acceptance_results")
        expected.add("acceptance_results")
        prompt += ("\nEvaluate every explicitly configured acceptance criterion separately. "
                   "Use exact criterion IDs and cite inspectable evidence for each. "
                   "A general test exit code or producer statement does not prove every criterion. "
                   "If a criterion is not met report fail; if it cannot be established report insufficient. "
                   "Do not add, remove or reinterpret binding criteria. Overall pass requires all criteria to pass.")
    goal_review = request.get("goal_review")
    if goal_review is not None:
        goal_criteria = acceptance_criteria(goal_review["acceptance_criteria"])
        if not goal_criteria:
            raise ValueError("Goal requires explicit acceptance criteria")
        schema["properties"]["goal_results"] = acceptance_schema(goal_criteria)
        schema["required"].append("goal_results")
        expected.add("goal_results")
        prompt += (
            "\nManaged goal: the ordinary verdict concerns this turn and all binding constraints, "
            "including the owner's immutable goal scope and constraints. Independently inspect the "
            "whole goal against each explicit goal criterion, even if no files changed. "
            "Return exact criterion IDs, status and inspectable evidence in goal_results. "
            "An unfinished goal criterion alone is not grounds to reject a correct increment; "
            "a real scope/constraint violation is grounds to reject. Do not infer completion from "
            "the producer's claims or test exit codes. Goal criteria do not replace the approved "
            "project acceptance criteria.")
        if reviewer_questions().keys() & goal_criteria.keys():
            prompt += " A criterion written as a question passes when its answer is yes and fails when it is no."
    prompt += review_guidance(request)
    if graph:
        prompt += ("\nThe codebase-memory-mcp tools show where code is used and what a change can affect. Use them only for the "
                   "project whose root path is the folder under review; when the index holds only another copy or a similarly "
                   "named project, leave them out of this review and read the source files. The index can be old, so confirm "
                   "what they show in the source files.")
    if goal_review and goal_review.get("finding_protocol") == 1:
        open_ids = [row["id"] for row in goal_review.get("open_findings", [])]
        schema["properties"]["finding_review"] = response_schema(open_ids)
        prompt += PRIOR_RULES
        from review_findings import MISSING_NOTE, missing_reference_request
        if missing_reference_request(request):
            prompt += (" If this turn genuinely requires a note reference and its absence blocks acceptance, "
                       "use criterion " + MISSING_NOTE + " for that finding. A supported no-learning "
                       "explanation can pass. Publication of a submitted note follows independent review.")
        schema["required"].append("finding_review")
        expected.add("finding_review")
    current = (verification_advice(request, criteria) + native_review_data(request) + review_notes(request, kind) +
               "\nBlind reconstruction data: " + json.dumps(blind, ensure_ascii=True))
    data = call(render_context(prompt, current), schema, **({"graph": graph} if graph else {}))
    if goal_review and goal_review.get("finding_protocol") == 1:
        finding_review = data.get("finding_review")
        prior = finding_review.get("prior") if isinstance(finding_review, dict) else None
        if (not isinstance(prior, dict) or set(prior) != set(open_ids) or
                any(not isinstance(item, dict) or set(item) != {"status", "evidence"} for item in prior.values())):
            raise ValueError("Incomplete or invalid native prior finding assessments")
        finding_review["prior"] = [{"id": finding_id, **assessment} for finding_id, assessment in prior.items()]
    if set(data) != expected:
        raise ValueError("Incomplete independent review response")
    refuse_answers(data, request, reviewer_questions())
    if data["verdict"] != "pass":
        raise rejection(data, request, key, digest(json.dumps(data, sort_keys=True, ensure_ascii=True).encode()))
    if request.get("process_evaluation") is True and data["blocking_reason"] != "":
        raise ValueError("Independent review contradicts its pass verdict with a blocking reason")
    if criteria:
        require_acceptance_pass(criteria, data.get("acceptance_results"))
    result = {"request_sha256": key, "verdict": data["verdict"], "evidence": data["evidence"],
              "blind_reconstruction": blind}
    if isinstance(data.get("findings"), str) and data["findings"].strip():
        result["findings"] = data["findings"]
    if request.get("process_evaluation") is True:
        result["process_quality"] = process_quality(data["process_quality"])
    if criteria:
        result["acceptance_results"] = data["acceptance_results"]
    if goal_review is not None:
        result["goal_results"] = acceptance_results(goal_criteria, data.get("goal_results"))
    findings = normalize(data, request)
    if findings is not None:
        result["finding_review"] = findings
    return result


def review(repo, config, request):
    """Run the approved independent adapter; bind response to the exact request.

    The adapter must obtain real independent evidence; its approval and implementation
    establish that trust. A producer-authored JSON verdict is not accepted directly.
    """
    if not config["reviewer"]:
        raise ValueError("Independent reviewer is not configured")
    p = reviewer_path(repo, config["reviewer"])
    criteria = acceptance_criteria(config.get("acceptance_criteria", {})) if "independent" in request["required"] else {}
    if request.get("acceptance_criteria", {}) != criteria:
        raise ValueError("Review acceptance criteria do not match approved policy")
    raw = json.dumps(request, sort_keys=True, ensure_ascii=True).encode()
    key = digest(raw)
    if (kind := config["reviewer"].get("kind", "python")) in KINDS:
        try:
            data = codex_review(p, request, key, timeout=config["reviewer"].get("timeout_seconds"), kind=kind)
        except ReviewRejected:
            reviewer_path(repo, config["reviewer"])
            raise
        response = json.dumps(data, sort_keys=True, ensure_ascii=True).encode()
    else:
        with tempfile.TemporaryDirectory(prefix="engineering-review-") as cwd:
            try:
                result = subprocess.run([sys.executable, "-I", str(p)], cwd=cwd,
                                        input=raw, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        timeout=config["reviewer"].get("timeout_seconds"), check=False)
            except subprocess.TimeoutExpired:
                raise TimedOut("Independent reviewer timed out; no verified evidence") from None
        if result.returncode or len(result.stdout) > 1024 * 1024:
            raise tool_failed("Independent reviewer failed or returned oversized evidence", result.stderr, result.stdout)
        response = result.stdout
        try:
            data = json.loads(response.decode("utf-8"))
        except ValueError:
            raise tool_failed("Independent reviewer returned a broken answer", result.stderr, result.stdout) from None
        if isinstance(data, dict) and data.get("request_sha256") == key and "verdict" in data:
            refuse_answers(data, request, reviewer_questions())
    if not isinstance(data, dict) or data.get("request_sha256") != key or data.get("verdict") != "pass":
        if (isinstance(data, dict) and data.get("request_sha256") == key
                and data.get("verdict") in ("fail", "insufficient") and request.get("process_evaluation") is True):
            reviewer_path(repo, config["reviewer"])
            raise rejection(data, request, key, digest(response))
        raise ValueError("Independent reviewer did not pass this exact request")
    proofs = data.get("evidence")
    if not isinstance(proofs, dict):
        raise ValueError("Independent evidence missing")
    for name in request["required"]:
        proof = proofs.get(name)
        if not isinstance(proof, str) or not proof.strip():
            raise ValueError("Independent evidence missing: " + name)
    reviewer_path(repo, config["reviewer"])
    result = {"request_sha256": key, "response_sha256": digest(response),
              "evidence": {name: proofs[name] for name in request["required"]},
              "blind_reconstruction": data.get("blind_reconstruction")}
    if isinstance(data.get("findings"), str) and data["findings"].strip():
        result["findings"] = data["findings"]
    if criteria:
        result["acceptance_results"] = require_acceptance_pass(criteria, data.get("acceptance_results"))
    if request.get("goal_review") is not None:
        goal_criteria = acceptance_criteria(request["goal_review"]["acceptance_criteria"])
        if not goal_criteria:
            raise ValueError("Goal requires explicit acceptance criteria")
        result["goal_results"] = acceptance_results(goal_criteria, data.get("goal_results"))
    if request.get("process_evaluation") is True:
        quality = process_quality(data.get("process_quality"))
        # Existing external adapters are supported. Missing optional process
        # evidence must not be turned into a positive assessment.
        if quality is not None:
            result["process_quality"] = quality
    findings = normalize(data, request)
    if findings is not None:
        result["finding_review"] = findings
    return result


def git(vault, *args, timeout=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="Never", GH_PROMPT_DISABLED="1")
    proc = subprocess.run(["git", "-c", "core.fsmonitor=false", "-C", str(vault), *args],
                          cwd=vault, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=timeout, check=False)
    if proc.returncode:
        raise ValueError("Memory git " + args[0] + " failed (exit " + str(proc.returncode) + ")")
    return proc.stdout


def lines(data):
    return [os.fsdecode(x) for x in data.splitlines() if x]


def zpaths(data):
    return {os.fsdecode(x) for x in data.split(b"\0") if x}


def identity(vault):
    from lifecycle import memory_engine, load
    memory_engine(vault)
    repo = load(vault / ".engineering-memory.json")["repository"]
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/engineering-memory", repo):
        raise ValueError("Invalid private memory repository identity")
    if (vault / ".git").is_symlink() or not (vault / ".git").is_dir():
        raise ValueError("Expected separate memory Git clone")
    if lines(git(vault, "symbolic-ref", "--short", "HEAD")) != ["main"]:
        raise ValueError("Memory synchronization requires main")
    allowed = {"https://github.com/" + repo, "https://github.com/" + repo + ".git",
               "git@github.com:" + repo + ".git"}
    for args in (("remote", "get-url", "--all", "origin"), ("remote", "get-url", "--push", "--all", "origin")):
        urls = lines(git(vault, *args))
        if len(urls) != 1 or urls[0] not in allowed:
            raise ValueError("Unexpected memory origin")
    return repo


def private_remote(vault, repo):
    proc = subprocess.run(["gh", "repo", "view", repo, "--json", "nameWithOwner,visibility"],
                          cwd=vault, env={**os.environ, "GH_PROMPT_DISABLED": "1"},
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, check=False)
    if proc.returncode:
        raise ValueError("Private memory repository could not be verified")
    data = json.loads(proc.stdout.decode("utf-8"))
    if data.get("visibility") != "PRIVATE" or data.get("nameWithOwner", "").lower() != repo.lower():
        raise ValueError("Memory remote is not the expected private repository")


@contextlib.contextmanager
def file_lock(p, wait=False):
    if p.is_symlink() or p.is_dir():
        raise ValueError("Linked or legacy directory lock")
    with p.open("a+b") as f:
        f.seek(0)
        if os.name == "nt":
            import errno, msvcrt, time
            while True:
                try:
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as exc:
                    if not wait or exc.errno != errno.EACCES:
                        raise
                    time.sleep(.01)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        yield


def lock(vault):
    return file_lock(vault / ".git" / "engineering-memory-sync.lock", True)

def head(vault):
    return git(vault, "rev-parse", "HEAD").decode("ascii").strip()


def outbox(vault):
    from lifecycle import load
    p = vault / ".git" / "engineering-memory-outbox.json"
    if p.is_symlink():
        raise ValueError("Linked memory outbox")
    data = load(p) if p.exists() else {"commits": []}
    commits = data.get("commits")
    if not isinstance(commits, list) or any(not isinstance(c, str) or not re.fullmatch(r"[0-9a-f]{40,64}", c) for c in commits):
        raise ValueError("Invalid memory outbox")
    return p, commits


def recover_intent(vault, pending_path, pending):
    from lifecycle import load, save
    journal = vault / ".git" / "engineering-memory-intent.json"
    if not journal.exists() and not journal.is_symlink():
        return
    entry = load(journal)
    base, blobs = entry["base"], entry["blobs"]
    if not isinstance(base, str) or not re.fullmatch(r"[0-9a-f]{40,64}", base) or not isinstance(blobs, dict) or not blobs:
        raise ValueError("Invalid memory commit intent")
    for name, blob in blobs.items():
        if not re.fullmatch(r"knowledge/concepts/[^/\\:]+\.md", name) or not isinstance(blob, str) or not re.fullmatch(r"[0-9a-f]{40,64}", blob):
            raise ValueError("Unsafe memory commit intent")
    current = head(vault)
    if current == base:
        staged = zpaths(git(vault, "diff", "--cached", "--name-only", "-z"))
        if staged != set(blobs) or any(git(vault, "rev-parse", ":" + name).decode().strip() != blob for name, blob in blobs.items()):
            raise ValueError("Interrupted memory staging changed; reconcile without overwriting")
        # Commit the exact staged versions, not a second read of the worktree.
        git(vault, "commit", "-m", "Record reviewed engineering learning")
        current = head(vault)
    if lines(git(vault, "rev-list", "--parents", "-n", "1", current)) != [current + " " + base]:
        raise ValueError("Interrupted memory commit parent differs; reconcile")
    changed = zpaths(git(vault, "diff-tree", "--no-commit-id", "--name-only", "-r", "-z", current))
    if changed != set(blobs) or any(git(vault, "rev-parse", current + ":" + name).decode().strip() != blob for name, blob in blobs.items()):
        raise ValueError("Interrupted memory commit differs from reviewed content")
    if current not in pending:
        pending.append(current)
    save(pending_path, {"commits": pending})
    journal.unlink()


def commit_notes(vault, approved, pending_path, pending):
    """Commit only reviewed note versions. Never sweep unrelated vault files."""
    from lifecycle import note_path, save
    if not approved:
        return
    paths = sorted(approved)
    if zpaths(git(vault, "diff", "--cached", "--name-only", "-z")):
        raise ValueError("Memory index contains staged changes; preserve them")
    blobs = {}
    for name in paths:
        p = note_path(vault, name)
        knowledge(p)
        if digest(p.read_bytes()) != approved[name]:
            raise ValueError("Learning changed since review")
        blobs[name] = git(vault, "hash-object", "--path=" + name, "--", name).strip()
    git(vault, "add", "--", *paths)
    staged = zpaths(git(vault, "diff", "--cached", "--name-only", "-z"))
    if not staged <= set(paths):
        raise ValueError("Unexpected staged memory paths")
    if not staged:
        return
    for name in paths:
        if git(vault, "rev-parse", ":" + name).strip() != blobs[name]:
            raise ValueError("Staged memory content differs from reviewed content")
    journal = vault / ".git" / "engineering-memory-intent.json"
    if journal.exists() or journal.is_symlink():
        raise ValueError("Recover previous memory intent first")
    save(journal, {"base": head(vault), "blobs": {name: blobs[name].decode("ascii") for name in staged}})
    recover_intent(vault, pending_path, pending)


def synchronize(vault, approved=None, *, preflight=False):
    """Local commit is durable even offline. Only outbox-owned commits may be pushed.

    No force, no automatic conflict resolution, no push of arbitrary local commits.
    A write-ahead intent permits exact-content recovery after interruption.
    Mismatched staged data or history is preserved for reconciliation.
    """
    from lifecycle import save
    try:
        repo = identity(vault)
        with lock(vault):
            p, pending = outbox(vault)
            recover_intent(vault, p, pending)
            commit_notes(vault, approved or {}, p, pending)
            private_remote(vault, repo)
            git(vault, "fetch", "--no-tags", "origin", "refs/heads/main")
            remote = git(vault, "rev-parse", "FETCH_HEAD").decode("ascii").strip()
            local = head(vault)
            # rev-list avoids relying on a possibly stale remote-tracking ref.
            outgoing = lines(git(vault, "rev-list", remote + ".." + local))
            incoming = lines(git(vault, "rev-list", local + ".." + remote))
            if outgoing and incoming:
                raise ValueError("Memory histories diverged; preserve both and reconcile")
            if incoming:
                if git(vault, "status", "--porcelain", "-z", "--untracked-files=all"):
                    raise ValueError("Memory worktree dirty; cannot fast-forward safely")
                git(vault, "merge", "--ff-only", remote)
                local = head(vault)
            if outgoing:
                if not set(outgoing) <= set(pending):
                    raise ValueError("Unreviewed local commits; automatic push refused")
                if identity(vault) != repo:
                    raise ValueError("Memory identity changed")
                private_remote(vault, repo)
                # Push exactly the inspected commit, not a mutable HEAD ref.
                git(vault, "push", "origin", local + ":refs/heads/main")
            actual = lines(git(vault, "ls-remote", "--heads", "origin", "refs/heads/main"))
            if actual != [local + "\trefs/heads/main"]:
                raise ValueError("Remote memory head not confirmed")
            if preflight and not outgoing:
                git(vault, "push", "--dry-run", "origin", local + ":refs/heads/main")
            save(p, {"commits": []})
            dirty = git(vault, "status", "--porcelain", "-z", "--untracked-files=all")
            if dirty:
                unrelated_notes = all(
                    re.fullmatch(rb"\?\? knowledge/concepts/[^/\\:]+\.md", entry)
                    and os.fsdecode(entry[3:]) not in (approved or {})
                    for entry in dirty.rstrip(b"\0").split(b"\0"))
                if unrelated_notes:
                    return {"status": "synced" if approved else "pending", "head": local,
                            "untracked_notes_only": True, "reason": "Unreviewed local memory changes preserved"}
                return {"status": "pending", "reason": "Unreviewed local memory changes preserved", "head": local}
            return {"status": "synced", "head": local}
    except (OSError, ValueError, TypeError, KeyError, subprocess.TimeoutExpired) as exc:
        return {"status": "pending", "reason": str(exc)}
