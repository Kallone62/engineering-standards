"""Turn initialization, learning submissions and verified continuation."""
import json
import os
from pathlib import Path
import secrets
import re
import stat
import subprocess
import tempfile
import time
import assurance
import observations
from hook_runtime import render_context
from . import models as _models
from . import storage as _storage
from . import evaluation as _evaluation
from . import campaigns as _campaigns


def scope(harness, payload):
    if harness == "antigravity":
        paths = payload.get("workspacePaths")
        if not isinstance(paths, list) or len(paths) != 1 or not isinstance(paths[0], str):
            return None
        cwd, sid = paths[0], payload.get("conversationId")
    else:
        cwd, sid = payload.get("cwd"), payload.get("session_id")
    if not isinstance(cwd, str) or not isinstance(sid, str) or not sid or sid == "unknown":
        return None
    session_key = harness + "\0" + sid
    attempt = os.environ.get(_models.GOAL_ATTEMPT_ENV, "")
    if attempt.startswith(_models.GOAL_SESSION_SCOPE):
        token = attempt.removeprefix(_models.GOAL_SESSION_SCOPE)
        if not re.fullmatch(r"[0-9a-f]{64}", token):
            return None
        # Keep managed children separate even if the host reuses a chat session ID.
        session_key = "goal\0" + token + "\0" + session_key
    try:
        return _storage.project(Path(cwd)), _storage.sha(session_key.encode())
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def current_turn(path, value):
    latest = _storage.load(path)
    return latest.get("nonce") == value.get("nonce") and latest.get("status") != "interrupted"


def save_current_turn(path, value):
    with assurance.file_lock(path.with_suffix(".lock"), wait=True):
        if not current_turn(path, value):
            raise ValueError("Turn interrupted or superseded")
        _storage.save(path, value)


def active_turn(root, token, cwd=None):
    """Resolve only this project's pending turn; never create external state from an agent CLI."""
    if not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{64}\.[0-9a-f]{64}", token):
        raise ValueError("Invalid turn token")
    key, nonce = token.split(".")
    repo = _storage.project(cwd or Path.cwd())
    # Do not create external directories or write any installed runtime/state.
    value = _storage.load(root / "engineering-state" / ("turn-" + key + ".json"))
    if (value.get("nonce") != nonce or value.get("project") != str(repo)
            or not value.get("recall_ok") or value.get("status") not in ("pending", "unverified")):
        raise ValueError("Stale or unrelated turn token")
    active = _storage.policy(root, repo)
    if active is None:
        raise ValueError("Lifecycle not enabled")
    return repo, active, value


def turn_notes(root, token, cwd=None, vault=None):
    """Return exact selected revisions as ordinary tool output without repeating the search."""
    _, _, state = active_turn(root, token, cwd)
    if "recall_sources" not in state:
        raise ValueError("No saved candidates for this older turn; run memory-recall QUERY")
    vault = vault or _storage.vault_path()
    _storage.memory_engine(vault)
    results = []
    for entry in state["recall_sources"]:
        source, revision = entry["source"], entry["note_sha256"]
        item = {"source": source, "source_id": _storage.sha(source.encode("utf-8")), "note_sha256": revision}
        try:
            raw = _storage.note_path(vault, source).read_bytes()
            text = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
        except (OSError, ValueError):
            raw = None
        if raw is None or _storage.sha(raw) != revision:
            item["availability"] = "missing_or_changed"
        else:
            span = entry.get("excerpt_span")
            start, length = _storage.excerpt_span(text) if span is None else span
            if (type(start) is not int or type(length) is not int or start < 0
                    or length < 0 or length > 300 or start + length > len(text)):
                raise ValueError("Invalid stored note excerpt range")
            item.update(availability="available", text=text[start:start + length])
        results.append(item)
    return results


def submit(root, token, proposal, cwd=None):
    """Agent-side: read policy/state, write ONLY an ignored file in the active project."""
    repo, _, value = active_turn(root, token, cwd)
    nonce = value["nonce"]
    _, experience, _, entries = _models.proposal_fields(proposal)
    version = _storage.fingerprint(repo)
    if (entries or version != value["before"]) and not experience:
        raise ValueError("Experience evidence required for changes or learning")
    path = _storage.submission_path(repo, nonce)
    envelope = {"schema": 1, "token": token, "version": version, "proposal": proposal}
    if len(json.dumps(envelope, ensure_ascii=True).encode()) > _models.MAX_SUBMISSION_BYTES:
        raise ValueError("Learning submission too large")
    path.parent.mkdir(exist_ok=True)
    _storage.save(path, envelope)
    return {"status": "submitted", "path": path.relative_to(repo).as_posix(), "version": version}


def apply_submission(root, repo, p, value, vault, current):
    """Trusted Stop hook: validate one current proposal, then use the existing motor.

    No shell, no caller-supplied executable, no general filesystem service.
    The only external writes are normal engineering note operations and existing
    lifecycle evidence. Publication still requires the existing independent review.
    """
    path = _storage.submission_path(repo, value["nonce"])
    if not path.exists():
        return value
    if not path.is_file() or path.stat().st_size > _models.MAX_SUBMISSION_BYTES:
        raise ValueError("Invalid or oversized learning submission")
    raw = path.read_bytes()
    if len(raw) > _models.MAX_SUBMISSION_BYTES:
        raise ValueError("Learning submission too large")
    key = _storage.sha(raw)
    token = p.stem.removeprefix("turn-") + "." + value["nonce"]
    envelope = json.loads(raw.decode("utf-8"))
    if (not isinstance(envelope, dict) or set(envelope) != {"schema", "token", "version", "proposal"}
            or envelope["schema"] != 1 or envelope["token"] != token or envelope["version"] != current):
        raise ValueError("Stale or invalid learning submission; submit the current project version")
    decision, experience, none, entries = _models.proposal_fields(envelope["proposal"])
    if (entries or current != value["before"]) and not experience:
        raise ValueError("Experience evidence required for changes or learning")
    if value.get("submission_sha256") == key and value.get("reflection_version") == current:
        return value
    # Validate approved check/decision/reviewer configuration before external writes.
    active = _storage.policy(root, repo)
    assurance.settings(repo, active["checks_sha256"])
    _storage.memory_engine(vault)
    applied = value.setdefault("submission_operations", {})
    if not isinstance(applied, dict):
        raise ValueError("Invalid applied operation ledger")
    # Notes this turn created, by last written version; only these may be replaced whole.
    created = value.setdefault("submission_created", {})
    # Preflight all operations, including existing note version and final body.
    prepared = []
    for item in entries:
        source = item["source"]
        target = vault.joinpath(*source.split("/"))
        if any(q.is_symlink() for q in (target, target.parent, target.parent.parent)) or not target.resolve().is_relative_to(vault.resolve()):
            raise ValueError("Linked or escaping engineering note")
        op = _storage.sha(json.dumps(item, sort_keys=True, ensure_ascii=True).encode())
        if set(item) == {"source", "expected_sha256"}:
            continue  # Read-only references are checked when binding the reflection.
        own = target.is_file() and created.get(source) == _storage.sha(target.read_bytes())
        if op in applied:
            if _storage.sha(_storage.note_path(vault, source).read_bytes()) == applied[op]:
                continue
            if not own:
                raise ValueError("Previously submitted note changed; inspect conflict")
        if "text" in item:
            if own:
                actual = _storage.memory(vault, "note-read", source, "--must-exist")
                body = str(actual.get("content")).partition("\n---\n")[2].strip()
                if actual.get("sha256") != created[source] or not body:
                    raise ValueError("Learning note version conflict; read the current note")
                prepared.append((item, op, "note-edit", {"source": source, "expected_sha256": created[source],
                                                         "edits": [{"old": body, "new": item["text"].strip()}]}))
                continue
            if target.exists():
                raise ValueError("Note already exists; read and submit an exact versioned edit")
            prepared.append((item, op, "note-create", {"source": source, "text": item["text"],
                                                       "metadata": {"kind": "fact", "visibility": "internal"}}))
        else:
            existing = _storage.note_path(vault, source)
            actual = _storage.memory(vault, "note-read", source, "--must-exist")
            if actual.get("source") != source or actual.get("sha256") != item["expected_sha256"]:
                raise ValueError("Learning note version conflict; read the current note")
            content = actual.get("content")
            if not isinstance(content, str):
                raise ValueError("Memory engine did not return current note content")
            for change in item["edits"]:
                if content.count(change["old"]) != 1:
                    raise ValueError("Note edit does not identify exactly one occurrence")
                content = content.replace(change["old"], change["new"], 1)
            assurance.knowledge_text(content)
            prepared.append((item, op, "note-edit", item))
    if _storage.fingerprint(repo) != current:
        raise ValueError("Project changed before learning submission application")
    for item, op, action, request in prepared:
        # A temporary JSON request contains data only; the engine entrypoint is fixed.
        with tempfile.TemporaryDirectory(prefix="engineering-submission-") as tmp:
            request_file = Path(tmp) / "request.json"
            request_file.write_text(json.dumps(request, ensure_ascii=True), encoding="utf-8")
            _storage.memory(vault, action, "--file", str(request_file))
        note = _storage.note_path(vault, item["source"])
        assurance.knowledge(note)
        applied[op] = _storage.sha(note.read_bytes())
        if action == "note-create" or item["source"] in created:
            created[item["source"]] = applied[op]
        save_current_turn(p, value)  # retain successful operations for a Stop retry
    if _storage.fingerprint(repo) != current or _storage.sha(path.read_bytes()) != key:
        raise ValueError("Project or submission changed while learning was applied")
    reflect(root, token, none, [i["source"] for i in entries], vault, repo, decision, experience,
            existing_note=envelope["proposal"].get("existing_note"),
            resubmitted={i["source"]: i["expected_sha256"] for i in entries if set(i) == {"source", "expected_sha256"}})
    updated = _storage.load(p)
    if updated.get("nonce") != value["nonce"] or updated.get("status") == "interrupted":
        raise ValueError("Turn interrupted or superseded")
    value = updated
    value["submission_sha256"] = key
    save_current_turn(p, value)
    return value


def session_guidance(root, harness, payload):
    """Called only for a lead session. Unregistered projects keep their normal startup."""
    selected = scope(harness, payload)
    if selected is None or _storage.policy(root, selected[0]) is None:
        return ""
    return _models.LIFECYCLE_GUIDANCE


def reflect(root, token, none=None, sources=(), vault=None, cwd=None, decision_review=None, experience=None,
            existing_note=None, resubmitted=None):
    if len(token) != 129 or token[64] != "." or any(c not in "0123456789abcdef." for c in token):
        raise ValueError("Invalid turn token")
    key, nonce = token.split(".")
    p = _storage.state_dir(root) / ("turn-" + key + ".json")
    value = _storage.load(p)
    repo = _storage.project(cwd or Path.cwd())
    if value.get("nonce") != nonce or value.get("project") != str(repo) or _storage.policy(root, repo) is None:
        raise ValueError("Stale or unrelated turn token")
    if not value.get("recall_ok"):
        raise ValueError("Memory recall was not verified")
    if bool(none) == bool(sources):
        raise ValueError("Specify learning notes or a no-learning reason")
    vault = vault or _storage.vault_path()
    _storage.memory_engine(vault)
    if not isinstance(decision_review, str) or not decision_review.strip():
        raise ValueError("Decision review reason required")
    active = _storage.policy(root, repo)
    cfg = assurance.settings(repo, active["checks_sha256"])
    value["decision_snapshot"] = assurance.decisions(repo, cfg)
    value["decision_review_sha256"] = _storage.sha(decision_review.encode())
    value["decision_review"] = decision_review
    if experience is not None and (not isinstance(experience, str) or not experience.strip()):
        raise ValueError("Experience evidence must be a concise sanitized summary")
    value["experience"] = experience
    value["policy_sha256"] = active["checks_sha256"]
    if sources:
        if existing_note is not None:
            raise ValueError("Existing note may only support a no-learning reason")
        evidence = {}
        for source in sources:
            path = _storage.note_path(vault, source)
            assurance.knowledge(path)
            digest = _storage.sha(path.read_bytes())
            if source in (resubmitted or {}):
                if resubmitted[source] != digest:
                    raise ValueError("Learning note version conflict; read the current note")
                if (_storage.project(vault) != vault.resolve() or
                        _storage.git(vault, "--literal-pathspecs", "ls-files", "--others", "--exclude-standard", "-z", "--", source)
                        != source.encode() + b"\0" or
                        _storage.git(vault, "--literal-pathspecs", "ls-tree", "-l", "HEAD", "--", source)):
                    raise ValueError("Resubmission requires an untracked memory note")
            elif value["notes_before"].get(source) == digest:
                raise ValueError("Learning note was not created or updated in this turn")
            actual = _storage.memory(vault, "note-read", source, "--must-exist")
            if actual.get("source") != source:
                raise ValueError("Memory engine did not confirm note")
            evidence[source] = digest
        reflection = {"notes": evidence}
    else:
        if not none.strip():
            raise ValueError("A short no-learning reason is required")
        reflection = {"none": True, "reason_sha256": _storage.sha(none.encode()), "reason": none}
        if existing_note is not None:
            _storage.existing_note_evidence(vault, existing_note, value["notes_before"])
            reflection["existing_note"] = existing_note
    value["reflection"] = reflection
    value["reflection_version"] = _storage.fingerprint(repo)
    if (sources or value["reflection_version"] != value["before"]) and not experience:
        raise ValueError("Summarize actual attempts, outcomes and user corrections with evidence references")
    save_current_turn(p, value)


def resume_context(root, harness, payload, *, max_chars=None):
    """Rebind current turn after host compaction without resetting it or reading transcripts."""
    selected = scope(harness, payload)
    inherited = os.environ.get(_models.GOAL_ATTEMPT_ENV, "").removeprefix(_models.GOAL_SESSION_SCOPE)
    attempt = inherited if re.fullmatch(r"[0-9a-f]{64}", inherited) else None
    if selected is None:
        if attempt:
            raise _models.GoalResumeError("Cannot resolve the project and session of this goal continuation.")
        return ""
    repo, sid = selected
    p = _storage.session_path(root, repo, sid)
    try:
        state = _storage.load(p) if p.exists() or p.is_symlink() else {}
        bound_goal = state.get("goal_binding") is not None
        if attempt and not bound_goal:
            import goal
            # Child turns can inherit the same environment. Only the claimed host
            # session is required to carry this goal's binding.
            goal_file = goal.state_path(root, repo)
            if goal_file.exists() or goal_file.is_symlink():
                running = goal.load(root, repo)
                if running.get("harness") == harness and running.get("attempt") == attempt:
                    locator = goal.receipt_locator(root, repo, {"goal_id": running["goal_id"], "attempt": attempt})
                    if _storage.load(locator)["turn"] == p.name:
                        raise _models.GoalResumeError("The claimed goal turn lost its saved state or binding.")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        if attempt:
            raise _models.GoalResumeError("Cannot verify saved state for this goal continuation.") from exc
        raise
    if state.get("status") not in ("pending", "unverified"):
        if bound_goal:
            raise _models.GoalResumeError("This goal turn is no longer active.")
        return ""
    try:
        active = _storage.policy(root, repo)
    except (OSError, TypeError, ValueError) as exc:
        if bound_goal:
            raise _models.GoalResumeError("Active goal policy is unreadable; stop before continuing.") from exc
        raise
    if active is None or not state.get("recall_ok") or state.get("project") != str(repo):
        if bound_goal:
            raise _models.GoalResumeError("Active goal startup or project policy is no longer verified.")
        return ""
    nonce = state.get("nonce")
    if not isinstance(nonce, str) or not re.fullmatch(r"[0-9a-f]{64}", nonce):
        if bound_goal:
            raise _models.GoalResumeError("The saved goal turn has an invalid token.")
        return ""
    token = p.stem.removeprefix("turn-") + "." + nonce
    text = restored_turn(root, repo, active, state, token)
    if max_chars is None or len(text.encode("utf-16-le")) // 2 <= max_chars:
        return text
    cli = (root / "engineering" / "lifecycle.py").as_posix()
    required = " --goal" if bound_goal else ""
    recovery = ("Before continuing, recover this turn's complete authorized scope from the current project. "
                "If recovery fails, stop. Run:\n"
                f'python -B "{cli}" turn-context {token}{required}')
    if len(recovery.encode("utf-16-le")) // 2 > max_chars:
        raise _models.GoalResumeError("Cannot deliver the complete scope or its retrieval command; stop before continuing.")
    return recovery


def restored_turn(root, repo, active, state, token):
    goal_context = ""
    if state.get("goal_binding") is not None:
        import goal
        try:
            key, nonce = token.split(".")
            binding = state["goal_binding"]
            locator = goal.receipt_locator(root, repo, binding)
            if (_storage.load(locator) != {"turn": "turn-" + key + ".json", "nonce": nonce}
                    or locator.with_suffix(".ambiguous").exists() or locator.with_suffix(".interrupted").exists()):
                raise ValueError("The goal no longer has an unambiguous active turn claim")
            request = goal.review_request(root, repo, binding)
        except (OSError, ValueError, TypeError, KeyError, subprocess.TimeoutExpired) as exc:
            raise _models.GoalResumeError("Active goal authority could not be verified; stop before continuing.") from exc
        definition = {key: request[key] for key in ("objective", "constraints", "acceptance_criteria")}
        goal_context = "\nOwner-authorized goal, constraints and acceptance criteria: " + json.dumps(definition, ensure_ascii=False)
    try:
        cfg = assurance.settings(repo, active["checks_sha256"])
        criteria = _models.acceptance_context(cfg.get("acceptance_criteria", {}))
    except (OSError, ValueError, TypeError, KeyError):
        criteria = "\nApproved acceptance policy unavailable; do not assume criteria are satisfied.\n"
    details = ("Decision files: " + json.dumps(list(state.get("decisions_before", {}))) +
               ". Memory sync head: " + str(state.get("sync", {}).get("head") or "unavailable"))
    return ("Current engineering turn remains active after compaction. Read current project purpose, "
            "requirements, constraints, decisions and tracking records; preserve actual error and test "
            "evidence, open issues and next action. Do not infer completed work from the summary. "
            "Do not start a new turn or change the binding standards.\n" +
            _models.submission_instructions(root, token, scope=_models.task_scope_context(state) + goal_context + criteria, details=details))


def check_unresolved_stop_scope(root, harness, payload):
    """Distinguish a known disabled/unregistered directory from lost identity."""
    paths = payload.get("workspacePaths") if harness=="antigravity" else [payload.get("cwd")]
    if not isinstance(paths,list) or not paths or any(not isinstance(x,str) or not x for x in paths):
        raise ValueError("Stop scope is unavailable")
    candidates = [Path(x).resolve() for x in paths]
    for p in _storage.state_dir(root).glob("project-*.json"):
        active = _storage.load(p)
        directory = Path(active["project"]).resolve()
        if any(x==directory or x.is_relative_to(directory) for x in candidates):
            raise ValueError("Registered project Stop scope could not be resolved")


def invalidate_failed_stop(root,harness,payload):
    """Best effort; never overwrite a newer known Codex turn."""
    selected = scope(harness,payload)
    if selected is None:
        return
    repo,sid = selected
    active = _storage.policy(root,repo)
    if active is None:
        return
    p = _storage.session_path(root,repo,sid)
    with assurance.file_lock(p.with_suffix(".lock"), wait=True):
        value = _storage.load(p)
        if value.get("status") == "interrupted" or (value.get("host_turn") and value["host_turn"] != payload.get("turn_id")):
            return
        value.update(status="unverified",verified_version=None,local_verified_version=None,
                     failures=["Engineering hook execution failed"])
        value.pop("independent_evidence",None)
        _storage.save(p,value)
        _evaluation.evaluation_finish(root,repo,value,active=active,payload=payload)


def start_turn(root, repo, p, active, harness, event, payload, vault):
    if harness == "antigravity" and (payload.get("invocationNum") != 0 or payload.get("continuationActive")):
        return {}
    prompt = payload.get("lastUserInput" if harness == "antigravity" else "prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        return {}
    with assurance.file_lock(p.with_suffix(".lock"), wait=True):
        host_turn = payload.get("turn_id") if harness == "codex" else None
        if isinstance(host_turn, str) and host_turn and p.exists() and _storage.load(p).get("host_turn") == host_turn:
            return {}  # Redelivery of the same native turn cannot reset its receipt.
        return initialize_turn(root, repo, p, active, harness, event, payload, vault, prompt, host_turn)


def initialize_turn(root, repo, p, active, harness, event, payload, vault, prompt, host_turn):
    nonce = secrets.token_hex(32)
    started_at = time.time()
    value = {"project": str(repo), "nonce": nonce, "status": "pending", "reflection": None,
             "host_turn": host_turn}
    try:
        recall_input = prompt
        if os.environ.get(_models.GOAL_ATTEMPT_ENV):
            import goal
            matched = goal.bound_turn(root, repo, harness, prompt)
            if matched is not None:
                bound, recall_input = matched
                value["goal_binding"] = bound
                if not goal.register_receipt(root, repo, bound, p, nonce):
                    return _models.output(harness, event, "Yönetilen hedef denemesi başka bir tura bağlı.")
        _storage.submission_path(repo, nonce)
        try:
            value["before"], value["review_base_commit"] = _storage._review_evidence.start_snapshot(repo)
        except (OSError, ValueError, RuntimeError) as exc:
            value["review_scope"] = {"status": "insufficient", "reason": str(exc)}
            raise ValueError(str(exc)) from exc
        # Checkpoint is best-effort; never force methods or invent a backup.
        try:
            value["checkpoint"] = observations.checkpoint(root, repo, nonce)
        except (OSError, ValueError, TypeError, subprocess.TimeoutExpired) as exc:
            value["checkpoint"] = {"status": "unavailable", "reason": type(exc).__name__}
        from hook_runtime import configured_checks
        cfg = assurance.settings(repo, active["checks_sha256"])
        value["task_scope"] = _models.approved_check_only(
            prompt, configured_checks(repo, active["checks_sha256"]), active["checks_sha256"])
        value["decisions_before"] = assurance.decisions(repo, cfg)
        value["sync"] = assurance.synchronize(vault)
        value["notes_before"] = _storage.notes(vault)
        hits = _storage.recall(vault, recall_input, root)
        value["recall_sources"] = [{k: hit[k] for k in ("source", "note_sha256", "excerpt_span")} for hit in hits]
        value["recall_ok"] = True
    except (OSError, ValueError, TypeError, subprocess.TimeoutExpired) as exc:
        value["recall_ok"] = False
        _storage.save(p, value)
        _evaluation.evaluation_start(root, repo, harness, active, value, started_at, payload)
        return _models.output(harness, event, "Mühendislik başlangıç denetimi doğrulanamadı: " + str(exc))
    _storage.save(p, value)
    _evaluation.evaluation_start(root, repo, harness, active, value, started_at, payload)
    token = p.stem.removeprefix("turn-") + "." + nonce
    # Native prompt hooks can run at developer authority. Expose trusted search
    # metadata here; note filenames, titles and excerpts stay in tool results.
    references = [{k: hit[k] for k in ("source_id", "status", "verification")} for hit in hits]
    details = (
        _campaigns.improvement_context(root, repo, active, harness)
        + _campaigns.campaign_context(root, repo)
        + _campaigns.standing_context(root, repo)
        + "\nHafıza senkronizasyonu: " + json.dumps(value["sync"], ensure_ascii=True)
        + "\nProje karar kayıtları (mevcut dosyalar): " + json.dumps(list(value["decisions_before"]), ensure_ascii=True)
        + "\nYerel Git checkpoint (yalnız izlenen dosyalar): " + json.dumps(value["checkpoint"], ensure_ascii=True)
        + "\nHafıza adayları (metadata): " + json.dumps(references, ensure_ascii=True)
    )
    if references:
        cli = (root / "engineering" / "lifecycle.py").as_posix()
        details += f'\nSeçilen notların araç çıktısı: python -B "{cli}" memory-recall --turn {token}'
    text = _models.submission_instructions(root, token,
        scope=_models.task_scope_context(value) + _models.acceptance_context(cfg.get("acceptance_criteria", {})),
        details=details)
    if harness == "antigravity" and value.get("goal_binding"):
        from goal_roles import antigravity_context
        text = render_context(antigravity_context(root) + "\n\n" + _models.LIFECYCLE_GUIDANCE, text)
    return _models.output(harness, event, text)
