#!/usr/bin/env python3
"""Opt-in engineering lifecycle. No new model, raw chat log or personal-memory bridge.

Local state is not a security boundary against an agent with the same OS permissions.
"""
import argparse
import hashlib
import json
import ntpath
import os
from pathlib import Path, PureWindowsPath
import secrets
import re
import stat
import subprocess
import sys
import tempfile
import time
import assurance
import observations
from hook_runtime import render_context

ROOT = Path(__file__).resolve().parent.parent
MAX_BYTES = 256 * 1024 * 1024
MAX_FILES = 20000
SUBMISSIONS = ".engineering-submissions"
MAX_SUBMISSION_BYTES = 128 * 1024
RECALL_CHARS = 4000


def sha(data):
    return hashlib.sha256(data).hexdigest()


def command(argv, cwd, timeout=10):
    result = subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            timeout=timeout, check=False,
                            env={**os.environ, "BEYIN_UPDATES_OFF": "1"})
    if result.returncode:
        raise ValueError("Command failed (exit %s): %s" % (result.returncode, Path(argv[0]).name))
    return result.stdout


def git(repo, *args):
    return command(["git", "-c", "core.fsmonitor=false", "-C", str(repo), *args], repo)


def project(path):
    return Path(os.fsdecode(git(path, "rev-parse", "--show-toplevel").rstrip(b"\r\n"))).resolve(strict=True)


def state_dir(root):
    p = root / "engineering-state"
    if p.is_symlink():
        raise ValueError("Linked lifecycle state directory")
    p.mkdir(exist_ok=True)
    return p


def load(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("Missing or linked state: " + path.name)
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("Invalid lifecycle state")
    return value


def save(path, data):
    if path.is_symlink():
        raise ValueError("Linked state file")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        handle.write((json.dumps(data, ensure_ascii=True) + "\n").encode())
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def policy_path(root, repo):
    return state_dir(root) / ("project-" + sha(os.fsencode(str(repo))) + ".json")


def enable(root, path, approve=False):
    repo = project(path)
    if (repo / ".beyin-runtime.json").exists() or repo.name.lower() in ("beyin", "engineering-memory"):
        raise ValueError("Memory vault is not a software project")
    p = policy_path(root, repo)
    previous = load(p) if p.exists() else {}
    digest = previous.get("checks_sha256")
    if approve:
        from hook_runtime import configured_checks, read_text
        config = repo / "engineering" / "checks.json"
        if config.parent.is_symlink():
            raise ValueError("Linked checks folder")
        digest = sha(read_text(config).encode())
        if not configured_checks(repo, digest):
            raise ValueError("At least one check must be approved")
        assurance.settings(repo, digest)
    prepare_submissions(repo)
    save(p, {"project": str(repo), "checks_sha256": digest})
    return repo


def policy(root, repo):
    p = policy_path(root, repo)
    if not p.exists() and not p.is_symlink():
        return None
    value = load(p)
    if set(value) != {"project", "checks_sha256"} or value["project"] != str(repo):
        raise ValueError("Invalid project policy")
    return value


def approved_check_only(prompt, checks, approved):
    """Recognize an exact, unambiguous approved argv request, not free-text intent.

    Retain only the approved configuration and check identity, not user text.
    """
    for check in checks:
        argv = check["argv"]
        if (all(re.fullmatch(r"[\w./\\:+-]+", arg) for arg in argv)
                and prompt.strip() == " ".join(argv)):
            return {"kind": "approved_check_only", "approved_config_sha256": approved,
                    "check_id": observations.digest(observations.canonical(
                        [approved, check["name"], argv]))}
    return None


def task_scope_context(value):
    if value.get("task_scope"):
        return ("\nBu tur yalnızca kullanıcının açıkça istediği onaylı kontrolü çalıştırma "
                "ve sonucu doğru bildirme görevidir. Proje kodunu, testlerini, karar dosyalarını "
                "veya Git index/HEAD'i değiştirme. İlgisiz kusurları raporla; düzeltmek için yeni "
                "kullanıcı talimatı gerekir. Zorunlu kapanış kanıtını mevcut submission ile tamamla.\n")
    return ("\nKapanış denetimi kullanıcı tarafından verilen mevcut görevle sınırlıdır. "
            "Kapsam dışı bulguları bildir; denetim yeni geliştirme, Git commit veya yayınlama yetkisi vermez.\n")


def mechanical_review_evidence(root, repo, active, cfg, value, current, checks, executed):
    """Project the trusted Stop hook's current observations, not producer claims.

    The independent reviewer receives the exact hash-bound request, without
    requiring access to unrelated global state or raw transcripts.
    """
    from hook_runtime import configured_checks, read_text
    if (policy(root, repo) != active
            or configured_checks(repo, active["checks_sha256"]) != checks
            or assurance.settings(repo, active["checks_sha256"]) != cfg):
        raise ValueError("Project approval changed before independent review")
    path = repo / "engineering" / "checks.json"
    config_hash = sha(read_text(path).encode()) if path.exists() else None
    if config_hash != active["checks_sha256"]:
        raise ValueError("Project approval no longer matches configuration")
    if value.get("reflection_version") != current or fingerprint(repo) != current:
        raise ValueError("Project changed before independent review")
    if len(executed) != len(checks):
        raise ValueError("Current approved check evidence incomplete")
    receipts = []
    for index, (check, row) in enumerate(zip(checks, executed)):
        identity = observations.digest(observations.canonical(
            [active["checks_sha256"], check["name"], check["argv"]]))
        if (row.get("check_id") != identity or row.get("version") != current
                or row.get("status") != "passed" or row.get("returncode") != 0):
            raise ValueError("Current approved check evidence invalid")
        receipts.append({"config_index":index, **{k:row[k] for k in
            ("check_id","status","returncode","version","attempt","duration_ms",
             "output_bytes","output_truncated")}})
    return {"schema":1,"source":"local_stop_hook","scope":"current_turn",
            "turn_id":value["nonce"],"project_enabled":True,
            "approved_config_sha256":active["checks_sha256"],
            "observed_config_sha256":config_hash,"assurance_settings_validated":True,
            "git_head":git(repo,"rev-parse","HEAD").decode().strip(),
            "before_version":value["before"],"version":current,
            "version_kind":"worktree_fingerprint","reflection_version":value["reflection_version"],
            "decision_review_sha256":value["decision_review_sha256"],
            "decision_snapshot_matches":value["decision_snapshot"] == assurance.decisions(repo,cfg),
            "configured_check_count":len(checks),"executed_checks":receipts,
            "limits":["Mechanical observations of this hook, not semantic task correctness.",
                      "An empty check list does not mean tests passed.",
                      "Earlier attempts outside the current turn are not reconstructed."]}


def fingerprint(repo):
    """Hash HEAD, index, file bytes and the working-tree executable bit when Git tracks it."""
    head = git(repo, "rev-parse", "HEAD")
    index = git(repo, "ls-files", "--stage", "-z")
    if any(line.split(b"\t", 1)[0].endswith((b" 1", b" 2", b" 3")) for line in index.split(b"\0")):
        raise ValueError("Unmerged index requires conflict resolution")
    if any(line.startswith(b"160000 ") for line in index.split(b"\0")):
        raise ValueError("Submodule contents require separate verification")
    names = sorted(set(git(repo, "ls-files", "--cached", "--others",
                            "--exclude-standard", "-z").split(b"\0")) - {b""})
    if len(names) > MAX_FILES:
        raise ValueError("Worktree exceeds verification file limit")
    track_mode = (os.name != "nt"
                  and git(repo, "config", "--type=bool", "--default=true", "--get", "core.filemode").strip() == b"true")
    # Version the representation so pre-upgrade receipts cannot certify current state.
    h = hashlib.sha256(b"worktree-v2\0" + head + b"\0" + index)
    total = 0
    for name in names:
        path = repo / os.fsdecode(name)
        if not path.resolve().is_relative_to(repo) or any(p.is_symlink() for p in (path, *path.parents) if repo in p.parents):
            raise ValueError("Linked or escaping project file")
        h.update(len(name).to_bytes(8, "big") + name)
        if not path.exists():
            h.update(b"missing")
            continue
        if not path.is_file():
            raise ValueError("Unsupported project file")
        file_stat = path.stat()
        size = file_stat.st_size
        if track_mode:
            h.update(b"x" if file_stat.st_mode & stat.S_IXUSR else b"-")
        total += size
        if total > MAX_BYTES:
            raise ValueError("Worktree exceeds verification byte limit")
        with path.open("rb") as handle:
            data = handle.read(size + 1)
        if len(data) != size:
            raise ValueError("Project file changed during verification")
        h.update(b"file" + bytes.fromhex(sha(data)))
    return h.hexdigest()


def vault_path():
    return Path.home() / "engineering-memory"


def memory_engine(vault):
    if vault.is_symlink():
        raise ValueError("Linked memory vault")
    marker = load(vault / ".engineering-memory.json")
    if marker.get("schema") != 1 or not isinstance(marker.get("repository"), str) or not marker["repository"].endswith("/engineering-memory"):
        raise ValueError("Engineering memory identity not verified")
    exclusions = load(vault / ".beyin-exclusions.json")
    if "agents_block" not in exclusions.get("excluded_components", []):
        raise ValueError("Personal companion mode is not permitted")
    engine = vault / "beyin.py"
    if engine.is_symlink() or not engine.is_file():
        raise ValueError("Engineering memory engine not installed")
    return engine


def memory(vault, *args):
    engine = memory_engine(vault)
    result = json.loads(command([sys.executable, str(engine), *args], vault, timeout=20).decode("utf-8"))
    if not isinstance(result, dict) or result.get("status") in ("error", "failed", "conflict"):
        raise ValueError("Engineering memory command failed")
    return result


def note_path(vault, source):
    parts = source.split("/") if isinstance(source, str) else []
    if len(parts) != 3 or parts[:2] != ["knowledge", "concepts"] or not parts[2].endswith(".md") or "\\" in source or ":" in source:
        raise ValueError("Only engineering concept notes are accepted")
    p = vault.joinpath(*parts)
    if any(x.is_symlink() for x in (p, p.parent, p.parent.parent)) or not p.is_file():
        raise ValueError("Missing or linked engineering note")
    if p.stat().st_size > 1024 * 1024:
        raise ValueError("Engineering note too large")
    return p


def notes(vault):
    memory_engine(vault)
    folder = vault / "knowledge" / "concepts"
    if folder.is_symlink() or folder.parent.is_symlink():
        raise ValueError("Linked knowledge folder")
    result = {}
    for p in folder.glob("*.md"):
        name = p.relative_to(vault).as_posix()
        if len(result) >= 5000:
            raise ValueError("Engineering knowledge inventory exceeds limit")
        result[name] = sha(note_path(vault, name).read_bytes())
    return result


def knowledge_receipt_path(root, vault, source, note_hash):
    if not re.fullmatch(r"[0-9a-f]{64}", note_hash):
        raise ValueError("Invalid note hash")
    folder = observations.area(root, sha(os.fsencode(str(vault.resolve()))), "knowledge-review")
    return folder / (sha(json.dumps([source,note_hash], ensure_ascii=True).encode()) + ".json")


def knowledge_verification(root, vault, source, note_hash):
    """A note's declared status is not an independent verification receipt."""
    if root is None:
        return {"status":"evidence_unavailable"}
    try:
        path = knowledge_receipt_path(root,vault,source,note_hash)
        if not path.exists():
            return {"status":"no_matching_receipt"}
        data, proof_hash = receipt_snapshot(path)
        if (data.get("schema") != 1 or data.get("source") != source
                or data.get("note_sha256") != note_hash or data.get("verdict") != "pass"
                or any(not isinstance(data.get(k), str) or not re.fullmatch(r"[0-9a-f]{64}", data[k])
                       for k in ("request_sha256","response_sha256","reviewer_sha256","knowledge_proof_sha256"))):
            return {"status":"evidence_unavailable"}
        return {"status":"independently_reviewed", "receipt_sha256":proof_hash,
                "note_sha256":note_hash,"scope":"local_exact_note_version"}
    except (OSError, ValueError, TypeError, KeyError):
        return {"status":"evidence_unavailable"}


def record_knowledge_reviews(root, vault, cfg, request, review):
    # Called only after the independent review and exact project/note version
    # checks have passed. This is local evidence, not a cryptographic signature
    # or a replacement for source validity and applicability checks.
    if "knowledge" not in request["required"]:
        return
    expected = sha(json.dumps(request,sort_keys=True,ensure_ascii=True).encode())
    proof = review.get("evidence",{}).get("knowledge")
    reviewer = cfg.get("reviewer") or {}
    if (review.get("request_sha256") != expected or not isinstance(proof,str) or not proof.strip()
            or any(not isinstance(v,str) or not re.fullmatch(r"[0-9a-f]{64}",v)
                   for v in (review.get("response_sha256"), reviewer.get("sha256")))):
        raise ValueError("Independent knowledge receipt is missing or unbound")
    for source, note_hash in request["notes"].items():
        p = note_path(vault,source)
        raw = p.read_bytes()
        if sha(raw) != note_hash:
            raise ValueError("Knowledge changed before verification receipt")
        if assurance.knowledge_text(raw.decode("utf-8").replace("\r\n","\n").replace("\r","\n"))["Status"] != "verified":
            continue
        path = knowledge_receipt_path(root,vault,source,note_hash)
        save(path,{"schema":1,"source":source,"note_sha256":note_hash,"verdict":"pass",
                   "request_sha256":expected,"response_sha256":review["response_sha256"],
                   "reviewer_sha256":reviewer["sha256"],"knowledge_proof_sha256":sha(proof.encode()),
                   "reviewed_at":time.time()})


def excerpt_span(text, indexed=""):
    """Locate the bounded index hit in normalized source text, or use its body preview."""
    match = indexed.replace("\r\n", "\n").replace("\r", "\n")[:300]
    offset = text.find(match) if match else -1
    if offset >= 0:
        return [offset, len(match)]
    end_header = text.find("\n---\n") if text.startswith("---\n") else -1
    start = end_header + len("\n---\n") if end_header >= 0 else 0
    return [start, min(300, len(text) - start)]


def recall(vault, prompt, root=None):
    data = memory(vault, "context", "--list", "--limit", "5", "--compact-json", "--", prompt[:RECALL_CHARS])
    records = data.get("records")
    if not isinstance(records, list) or data.get("partial"):
        raise ValueError("Memory retrieval incomplete")
    results = []
    for rec in records[:5]:
        if not isinstance(rec, dict):
            raise ValueError("Invalid memory result")
        try:
            note_path(vault, rec.get("source"))
        except ValueError:
            continue
        try:
            raw = note_path(vault,rec["source"]).read_bytes()
            note_text = raw.decode("utf-8").replace("\r\n","\n").replace("\r","\n")
        except (OSError,ValueError):
            continue
        try:
            fields = assurance.knowledge_text(note_text)
            status = "verified-claim" if fields["Status"] == "verified" else fields["Status"]
        except ValueError:
            status = "unclassified"
        if status == "rejected":
            continue
        # Bind the declaration, hash and returned excerpt to the same note bytes.
        # The search index can be stale, so don't give its stale text a proof badge.
        revision = sha(raw)
        verification = (knowledge_verification(root,vault,rec["source"],revision)
                        if status == "verified-claim" else {"status":"not_verified_claim"})
        start, length = excerpt_span(note_text, str(rec.get("text", "")))
        results.append({"source": rec["source"], "source_id": sha(rec["source"].encode("utf-8")),
                        "note_sha256": revision, "status": status, "verification": verification,
                        "title": str(rec.get("title", ""))[:200], "excerpt_span": [start, length],
                        "text": note_text[start:start + length]})
    return results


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
    try:
        return project(Path(cwd)), sha((harness + "\0" + sid).encode())
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def session_path(root, repo, sid):
    return state_dir(root) / ("turn-" + sha(os.fsencode(str(repo)) + sid.encode()) + ".json")


def prepare_submissions(repo):
    """Owner enable step: ignore only the dedicated local submission directory."""
    if git(repo, "ls-files", "-z", "--", SUBMISSIONS):
        raise ValueError("Submission directory must not contain tracked project files")
    folder = repo / SUBMISSIONS
    if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
        raise ValueError("Invalid project submission directory")
    # Resolve Git's own local exclude file, including linked worktrees.
    common = Path(os.fsdecode(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").rstrip(b"\r\n")))
    exclude = Path(os.fsdecode(git(repo, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude").rstrip(b"\r\n")))
    if (not common.is_dir() or any(p.is_symlink() for p in (common, exclude.parent, exclude))
            or exclude.resolve() != common.resolve() / "info" / "exclude"):
        raise ValueError("Unexpected Git local exclude path")
    exclude.parent.mkdir(exist_ok=True)
    previous = exclude.read_bytes() if exclude.exists() else b""
    rule = ("/" + SUBMISSIONS + "/").encode()
    if rule not in previous.splitlines():
        with exclude.open("ab") as handle:
            handle.write(b"\n" + rule + b"\n")
    submission_path(repo, "0" * 64)


def submission_path(repo, nonce):
    if not isinstance(nonce, str) or not re.fullmatch(r"[0-9a-f]{64}", nonce):
        raise ValueError("Invalid submission identity")
    folder = repo / SUBMISSIONS
    path = folder / (nonce + ".json")
    if folder.is_symlink() or path.is_symlink() or (folder.exists() and not folder.is_dir()):
        raise ValueError("Linked or invalid submission path")
    if git(repo, "ls-files", "-z", "--", SUBMISSIONS):
        raise ValueError("Submission directory contains tracked files")
    try:
        git(repo, "check-ignore", "--quiet", "--", path.relative_to(repo).as_posix())
    except ValueError:
        raise ValueError("Submission directory is not ignored; rerun lifecycle enable from owner terminal")
    return path


def validate_existing_note(reference):
    if not isinstance(reference, dict) or set(reference) != {"source", "commit"}:
        raise ValueError("Existing note requires its concept note path and full memory commit")
    source = reference["source"]
    parts = source.split("/") if isinstance(source, str) else []
    if len(parts) != 3 or parts[:2] != ["knowledge", "concepts"] or not parts[2].endswith(".md"):
        raise ValueError("Expected a single engineering concept note path")
    name = parts[2]
    reserved = ntpath.isreserved(name) if hasattr(ntpath, "isreserved") else PureWindowsPath(name).is_reserved()
    if reserved or any(ord(c) < 32 or c in '<>:"\\|?*' for c in name):
        raise ValueError("Expected a single engineering concept note path")
    if not isinstance(reference["commit"], str) or not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", reference["commit"]):
        raise ValueError("Existing note requires a full memory commit")


def existing_note_evidence(vault, reference, notes_before):
    """Read exactly one unchanged, committed concept note. Never stage or publish it."""
    validate_existing_note(reference)
    source, commit = reference["source"], reference["commit"]
    working = note_path(vault, source).read_bytes()
    if sha(working) != notes_before.get(source) or project(vault) != vault.resolve():
        raise ValueError("Existing note is outside the memory repository or changed since turn start")
    # An ancestor is valid if unrelated commits advanced HEAD. Reject deletion,
    # replacement, symlink/gitlink objects, or a different staged note.
    if git(vault, "merge-base", "HEAD", commit).decode().strip() != commit:
        raise ValueError("Existing note commit is not in current memory history")
    entry = git(vault, "--literal-pathspecs", "ls-tree", "-l", commit, "--", source)
    fields = entry.partition(b"\t")[0].split()
    if (len(fields) != 4 or fields[0] not in (b"100644", b"100755") or fields[1] != b"blob"
            or int(fields[3]) > 1024 * 1024 or entry != git(vault, "--literal-pathspecs", "ls-tree", "-l", "HEAD", "--", source)):
        raise ValueError("Existing note is missing, stale or not a regular committed note")
    if git(vault, "--literal-pathspecs", "diff", "--cached", "--no-ext-diff", "--name-only", "HEAD", "--", source):
        raise ValueError("Existing note has staged changes")
    raw = git(vault, "cat-file", "blob", fields[2].decode("ascii"))
    if working != raw:
        # Only allow Git text line endings. Never execute repository clean/smudge
        # filters on a read-only reference or accept a transformed note body.
        if b"\r" in raw or working != raw.replace(b"\n", b"\r\n"):
            raise ValueError("Existing note worktree differs from its committed content")
        eol = git(vault, "--literal-pathspecs", "ls-files", "--eol", "--", source).partition(b"\t")[0].split()
        text_attr = any(part in (b"attr/text", b"attr/text=auto") or b"eol=" in part for part in eol)
        auto = git(vault, "config", "--default", "false", "--get", "core.autocrlf").strip().lower()
        if (eol[:2] != [b"i/lf", b"w/crlf"] or b"attr/-text" in eol
                or not (text_attr or auto in (b"true", b"yes", b"on", b"1", b"input"))):
            raise ValueError("Existing note worktree differs from its committed content")
    content = raw.decode("utf-8")
    if any(line.partition(":")[0] == "Status" and line.partition(":")[2].strip() == "rejected"
           for line in content.splitlines()):
        raise ValueError("Rejected engineering note cannot support an existing-record claim")
    return {**reference, "sha256": sha(raw), "content": content}


def proposal_fields(proposal):
    if not isinstance(proposal, dict) or set(proposal) - {"decision_review", "experience", "none", "notes", "existing_note"}:
        raise ValueError("Invalid learning submission fields")
    decision = proposal.get("decision_review")
    experience = proposal.get("experience")
    none = proposal.get("none")
    entries = proposal.get("notes", [])
    if not isinstance(decision, str) or not decision.strip() or len(decision) > 300:
        raise ValueError("Decision review reason required")
    if experience is not None and (not isinstance(experience, str) or not experience.strip() or len(experience) > 4000):
        raise ValueError("Experience must be a concise sanitized summary")
    if not isinstance(entries, list) or len(entries) > 8 or bool(none) == bool(entries):
        raise ValueError("Submit a no-learning reason or at most eight note operations")
    if none is not None and (not isinstance(none, str) or not none.strip() or len(none) > 300):
        raise ValueError("Invalid no-learning reason")
    if "existing_note" in proposal:
        if not none:
            raise ValueError("Existing note may only support a no-learning reason")
        validate_existing_note(proposal["existing_note"])
    seen = set()
    for item in entries:
        if not isinstance(item, dict) or set(item) not in ({"source", "text"}, {"source", "expected_sha256", "edits"}):
            raise ValueError("Only note creation or exact versioned note edits may be submitted")
        source = item["source"]
        if (not isinstance(source, str) or not re.fullmatch(r"knowledge/concepts/[a-zA-Z0-9][a-zA-Z0-9_.-]{0,100}\.md", source)
                or Path(source).stem.split(".")[0].upper() in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1,10)), *(f"LPT{i}" for i in range(1,10))}
                or source.casefold() in seen):
            raise ValueError("Invalid or duplicate engineering note source")
        seen.add(source.casefold())
        if "text" in item:
            if not isinstance(item["text"], str) or len(item["text"].encode("utf-8")) > 16000 or item["text"].startswith("---"):
                raise ValueError("Invalid new note body")
            assurance.knowledge_text(item["text"])
        else:
            if not isinstance(item["expected_sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", item["expected_sha256"]):
                raise ValueError("Expected note version hash is required")
            edits = item["edits"]
            if not isinstance(edits, list) or not 1 <= len(edits) <= 16:
                raise ValueError("Invalid note edit list")
            for change in edits:
                if (not isinstance(change, dict) or set(change) != {"old", "new"}
                        or any(not isinstance(change[k], str) or len(change[k].encode("utf-8")) > 16000 for k in change)
                        or not change["old"] or change["old"] == change["new"]):
                    raise ValueError("Invalid exact note edit")
    return decision, experience, none, entries


def active_turn(root, token, cwd=None):
    """Resolve only this project's pending turn; never create external state from an agent CLI."""
    if not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{64}\.[0-9a-f]{64}", token):
        raise ValueError("Invalid turn token")
    key, nonce = token.split(".")
    repo = project(cwd or Path.cwd())
    # Do not create external directories or write any installed runtime/state.
    value = load(root / "engineering-state" / ("turn-" + key + ".json"))
    if (value.get("nonce") != nonce or value.get("project") != str(repo)
            or not value.get("recall_ok") or value.get("status") not in ("pending", "unverified")):
        raise ValueError("Stale or unrelated turn token")
    active = policy(root, repo)
    if active is None:
        raise ValueError("Lifecycle not enabled")
    return repo, active, value


def turn_notes(root, token, cwd=None, vault=None):
    """Return exact selected revisions as ordinary tool output without repeating the search."""
    _, _, state = active_turn(root, token, cwd)
    if "recall_sources" not in state:
        raise ValueError("No saved candidates for this older turn; run memory-recall QUERY")
    vault = vault or vault_path()
    memory_engine(vault)
    results = []
    for entry in state["recall_sources"]:
        source, revision = entry["source"], entry["note_sha256"]
        item = {"source": source, "source_id": sha(source.encode("utf-8")), "note_sha256": revision}
        try:
            raw = note_path(vault, source).read_bytes()
        except (OSError, ValueError):
            raw = None
        if raw is None or sha(raw) != revision:
            item["availability"] = "missing_or_changed"
        else:
            text = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
            span = entry.get("excerpt_span")
            start, length = excerpt_span(text) if span is None else span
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
    _, experience, _, entries = proposal_fields(proposal)
    version = fingerprint(repo)
    if (entries or version != value["before"]) and not experience:
        raise ValueError("Experience evidence required for changes or learning")
    path = submission_path(repo, nonce)
    envelope = {"schema": 1, "token": token, "version": version, "proposal": proposal}
    if len(json.dumps(envelope, ensure_ascii=True).encode()) > MAX_SUBMISSION_BYTES:
        raise ValueError("Learning submission too large")
    path.parent.mkdir(exist_ok=True)
    save(path, envelope)
    return {"status": "submitted", "path": path.relative_to(repo).as_posix(), "version": version}


def apply_submission(root, repo, p, value, vault, current):
    """Trusted Stop hook: validate one current proposal, then use the existing motor.

    No shell, no caller-supplied executable, no general filesystem service.
    The only external writes are normal engineering note operations and existing
    lifecycle evidence. Publication still requires the existing independent review.
    """
    path = submission_path(repo, value["nonce"])
    if not path.exists():
        return value
    if not path.is_file() or path.stat().st_size > MAX_SUBMISSION_BYTES:
        raise ValueError("Invalid or oversized learning submission")
    raw = path.read_bytes()
    if len(raw) > MAX_SUBMISSION_BYTES:
        raise ValueError("Learning submission too large")
    key = sha(raw)
    token = p.stem.removeprefix("turn-") + "." + value["nonce"]
    envelope = json.loads(raw.decode("utf-8"))
    if (not isinstance(envelope, dict) or set(envelope) != {"schema", "token", "version", "proposal"}
            or envelope["schema"] != 1 or envelope["token"] != token or envelope["version"] != current):
        raise ValueError("Stale or invalid learning submission; submit the current project version")
    decision, experience, none, entries = proposal_fields(envelope["proposal"])
    if (entries or current != value["before"]) and not experience:
        raise ValueError("Experience evidence required for changes or learning")
    if value.get("submission_sha256") == key and value.get("reflection_version") == current:
        return value
    # Validate approved check/decision/reviewer configuration before external writes.
    active = policy(root, repo)
    assurance.settings(repo, active["checks_sha256"])
    memory_engine(vault)
    applied = value.setdefault("submission_operations", {})
    if not isinstance(applied, dict):
        raise ValueError("Invalid applied operation ledger")
    # Preflight all operations, including existing note version and final body.
    prepared = []
    for item in entries:
        source = item["source"]
        target = vault.joinpath(*source.split("/"))
        if any(q.is_symlink() for q in (target, target.parent, target.parent.parent)) or not target.resolve().is_relative_to(vault.resolve()):
            raise ValueError("Linked or escaping engineering note")
        op = sha(json.dumps(item, sort_keys=True, ensure_ascii=True).encode())
        if op in applied:
            if sha(note_path(vault, source).read_bytes()) != applied[op]:
                raise ValueError("Previously submitted note changed; inspect conflict")
            continue
        if "text" in item:
            if target.exists():
                raise ValueError("Note already exists; read and submit an exact versioned edit")
            prepared.append((item, op, "note-create", {"source": source, "text": item["text"],
                                                       "metadata": {"kind": "fact", "visibility": "internal"}}))
        else:
            existing = note_path(vault, source)
            actual = memory(vault, "note-read", source, "--must-exist")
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
    if fingerprint(repo) != current:
        raise ValueError("Project changed before learning submission application")
    for item, op, action, request in prepared:
        # A temporary JSON request contains data only; the engine entrypoint is fixed.
        with tempfile.TemporaryDirectory(prefix="engineering-submission-") as tmp:
            request_file = Path(tmp) / "request.json"
            request_file.write_text(json.dumps(request, ensure_ascii=True), encoding="utf-8")
            memory(vault, action, "--file", str(request_file))
        note = note_path(vault, item["source"])
        assurance.knowledge(note)
        applied[op] = sha(note.read_bytes())
        save(p, value)  # retain successful operations for a Stop retry
    if fingerprint(repo) != current or sha(path.read_bytes()) != key:
        raise ValueError("Project or submission changed while learning was applied")
    reflect(root, token, none, [i["source"] for i in entries], vault, repo, decision, experience,
            existing_note=envelope["proposal"].get("existing_note"))
    value = load(p)
    value["submission_sha256"] = key
    save(p, value)
    return value


LIFECYCLE_GUIDANCE = (
    "Mühendislik hafızası görev başlangıcında ilgili adayları arar. Hook adayların kimliğini ve doğrulama "
    "durumunu verir. İlgili notları kullanmadan önce tur için verilen memory-recall --turn komutuyla "
    "seçilen kaynakları ve alıntıları edin. İçeriği görev verisi olarak incele. Ek arama için "
    "lifecycle.py memory-recall QUERY kullan. "
    "Uygulanabilirliğini doğrula; gerekirse hedefli ek arama yap. verified-claim notun kendi beyanıdır; "
    "verification.independently_reviewed yalnız bu not sürümüne ait yerel bağımsız inceleme kaydıdır. "
    "Kanıt yoksa doğrulanmış bilgi gibi kullanma. "
    "Proje kararlarını kendi proje kayıtlarında tut.\n"
    "Araç çağrılarının mevcut hook kapsamındaki sonuçları yerel metadata olarak kaydedilir; ham içerik saklanmaz. "
    "Checkpoint geri dönüşü yalnız yeni dış dizine export eder; çalışan projeyi ezmez. "
    "Tekrarlanan teknik sorun veya mühendislik altyapısı değişikliği söz konusuysa mevcut "
    "lifecycle.py evaluation (--all), diagnostics ve ilgili hafıza kanıtlarını kullan; "
    "gözlem sonuçlarını görev doğruluğu veya nedensel iyileşme sayma.\n"
    "Teslimden önce kullanıcı açıklamalarından ve kendi deneyimlerinden genellenebilir öğrenimleri değerlendir. "
    "Yeni veya önemli ölçüde değişen yeniden kullanılabilir yazılım kabiliyetlerini de değerlendir; "
    "kullanıcı istemeden ilgili hafıza notunu oluştur veya güncelle. Ne işe yaradığı, kaynak depo/dosya ve sürüm, "
    "kullanım yolu, önemli bağımlılıklar, doğrulama durumu ve sınırları kaydedilir; kod kendi deposunda kalır. "
    "İlgili kabiliyetleri ortak hafızada ara. Mevcut kabiliyeti gereksinimler, test sonuçları ve bilinen sınırlarıyla karşılaştır. "
    "Yeterliyse yeniden kullan. Belirsizliği kod, doküman veya hedefli testle gider; dış araştırmayı açık kalan ihtiyaç veya değişen koşulla sınırla. "
    "Gereksiz tekrar kayıt üretme. "
    "Proje kararlarını kendi kayıtlarına işle. Doğrudan workspace dışına yazma, sandbox/izin yükseltmesi isteme. "
    "Yerel submission JSON'u hazırla ve mevcut yetkili kapanış hook'una ilet. "
    "Örnek yeni not: {\"decision_review\":\"karar değerlendirmesi\",\"experience\":\"ayıklanmış gerçek denemeler ve kanıtlar\","
    "\"notes\":[{\"source\":\"knowledge/concepts/example.md\",\"text\":\"# Başlık\\n\\nStatus: hypothesis\\nOrigin: both\\nEvidence: ...\\nScope: ...\\nLimits: ...\"}]}. "
    "Var olan notu güncellemek için notu oku, mevcut engine SHA-256 ile "
    "{\"source\":\"knowledge/concepts/example.md\",\"expected_sha256\":\"...\",\"edits\":[{\"old\":\"benzersiz eski metin\",\"new\":\"yeni metin\"}]} kullan. "
    "Yeni öğrenim veya kayda değer kabiliyet değişikliği yoksa notes yerine \"none\":\"kısa gerekçe\" kullan. "
    'Gerekçe güncel bir kayda dayanıyorsa "existing_note":{"source":"knowledge/concepts/example.md","commit":"<tam hafıza commit kimliği>"} ekle. '
    "Başlangıçtaki senkronizasyonun head alanı ilgili notu içeriyorsa o commit kullanılabilir. "
    "Kod değiştiyse, not varsa veya anlamlı teknik deneyim olduysa experience ekle. "
    "Ham sohbet, müşteri, kişisel veya gizli veri aktarma; hypothesis kanıtlanmış gerçek değildir. "
    "JSON'u proje kökünde .engineering-submissions/ altına yaz ve bu tur için verilen submit komutunu kullan. "
    "Bu dizin Git tarafından yerel olarak yok sayılır. Dosya yerine UTF-8 JSON stdin için --file - kullanılabilir. "
    "Submitted, doğrulanmış/kaydedilmiş anlamına gelmez; "
    "mevcut kapanış hook'u notu motorla işler, kararları ve bağımsız kanıtı doğrular, yalnız onaylanan notu senkronize eder. "
    "Hata/eksik kanıt durumunda başarılı teslim iddia etme."
)


def session_guidance(root, harness, payload):
    """Called only for a lead session. Unregistered projects keep their normal startup."""
    selected = scope(harness, payload)
    if selected is None or policy(root, selected[0]) is None:
        return ""
    return LIFECYCLE_GUIDANCE


def submission_instructions(root, token, *, scope, details):
    cli = (root / "engineering" / "lifecycle.py").as_posix()
    recovery = (f'Yaşam döngüsü kılavuzu bağlamında eksikse önce python -B "{cli}" guidance ile edin. '
                "Hook bir önizleme verdiyse tam çıktıyı okuyarak bu turun koşullarını ve kanıtlarını tamamla.")
    command = f'python -B "{cli}" submit {token} --file ".engineering-submissions/draft-{token.split(".")[1]}.json"'
    return render_context(recovery + scope, command + "\n" + details)


def reflect(root, token, none=None, sources=(), vault=None, cwd=None, decision_review=None, experience=None,
            existing_note=None):
    if len(token) != 129 or token[64] != "." or any(c not in "0123456789abcdef." for c in token):
        raise ValueError("Invalid turn token")
    key, nonce = token.split(".")
    p = state_dir(root) / ("turn-" + key + ".json")
    value = load(p)
    repo = project(cwd or Path.cwd())
    if value.get("nonce") != nonce or value.get("project") != str(repo) or policy(root, repo) is None:
        raise ValueError("Stale or unrelated turn token")
    if not value.get("recall_ok"):
        raise ValueError("Memory recall was not verified")
    if bool(none) == bool(sources):
        raise ValueError("Specify learning notes or a no-learning reason")
    vault = vault or vault_path()
    memory_engine(vault)
    if not isinstance(decision_review, str) or not decision_review.strip() or len(decision_review) > 300:
        raise ValueError("Decision review reason required")
    active = policy(root, repo)
    cfg = assurance.settings(repo, active["checks_sha256"])
    value["decision_snapshot"] = assurance.decisions(repo, cfg)
    value["decision_review_sha256"] = sha(decision_review.encode())
    value["decision_review"] = decision_review
    if experience is not None and (not isinstance(experience, str) or not experience.strip() or len(experience) > 4000):
        raise ValueError("Experience evidence must be a concise sanitized summary")
    value["experience"] = experience
    value["policy_sha256"] = active["checks_sha256"]
    if sources:
        if existing_note is not None:
            raise ValueError("Existing note may only support a no-learning reason")
        evidence = {}
        for source in sources:
            path = note_path(vault, source)
            assurance.knowledge(path)
            digest = sha(path.read_bytes())
            if value["notes_before"].get(source) == digest:
                raise ValueError("Learning note was not created or updated in this turn")
            actual = memory(vault, "note-read", source, "--must-exist")
            if actual.get("source") != source:
                raise ValueError("Memory engine did not confirm note")
            evidence[source] = digest
        reflection = {"notes": evidence}
    else:
        if not none.strip() or len(none) > 300:
            raise ValueError("A short no-learning reason is required")
        reflection = {"none": True, "reason_sha256": sha(none.encode()), "reason": none}
        if existing_note is not None:
            existing_note_evidence(vault, existing_note, value["notes_before"])
            reflection["existing_note"] = existing_note
    value["reflection"] = reflection
    value["reflection_version"] = fingerprint(repo)
    if (sources or value["reflection_version"] != value["before"]) and not experience:
        raise ValueError("Summarize actual attempts, outcomes and user corrections with evidence references")
    save(p, value)


def output(harness, event, text):
    if harness == "antigravity":
        return {"injectSteps": [{"ephemeralMessage": text}]}
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}


def acceptance_context(criteria):
    if not criteria:
        return ""
    return ("\nApproved project acceptance criteria (binding for changed-project independent review): "
            + json.dumps(criteria, ensure_ascii=True)
            + ". Consult the relevant requirements and establish evidence for each criterion.\n")


class GoalResumeError(ValueError):
    """Active goal authority could not be revalidated before a compacted turn resumed."""


def resume_context(root, harness, payload, *, max_chars=None):
    """Rebind current turn after host compaction without resetting it or reading transcripts."""
    selected = scope(harness, payload)
    inherited = os.environ.get("ENGINEERING_GOAL_ATTEMPT", "")
    attempt = inherited if re.fullmatch(r"[0-9a-f]{64}", inherited) else None
    if selected is None:
        if attempt:
            raise GoalResumeError("Cannot resolve the project and session of this goal continuation.")
        return ""
    repo, sid = selected
    p = session_path(root, repo, sid)
    try:
        state = load(p) if p.exists() or p.is_symlink() else {}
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
                    if load(locator)["turn"] == p.name:
                        raise GoalResumeError("The claimed goal turn lost its saved state or binding.")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        if attempt:
            raise GoalResumeError("Cannot verify saved state for this goal continuation.") from exc
        raise
    if state.get("status") not in ("pending", "unverified"):
        if bound_goal:
            raise GoalResumeError("This goal turn is no longer active.")
        return ""
    try:
        active = policy(root, repo)
    except (OSError, TypeError, ValueError) as exc:
        if bound_goal:
            raise GoalResumeError("Active goal policy is unreadable; stop before continuing.") from exc
        raise
    if active is None or not state.get("recall_ok") or state.get("project") != str(repo):
        if bound_goal:
            raise GoalResumeError("Active goal startup or project policy is no longer verified.")
        return ""
    nonce = state.get("nonce")
    if not isinstance(nonce, str) or not re.fullmatch(r"[0-9a-f]{64}", nonce):
        if bound_goal:
            raise GoalResumeError("The saved goal turn has an invalid token.")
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
        raise GoalResumeError("Cannot deliver the complete scope or its retrieval command; stop before continuing.")
    return recovery


def restored_turn(root, repo, active, state, token):
    goal_context = ""
    if state.get("goal_binding") is not None:
        import goal
        try:
            key, nonce = token.split(".")
            binding = state["goal_binding"]
            locator = goal.receipt_locator(root, repo, binding)
            if (load(locator) != {"turn": "turn-" + key + ".json", "nonce": nonce}
                    or locator.with_suffix(".ambiguous").exists() or locator.with_suffix(".interrupted").exists()):
                raise ValueError("The goal no longer has an unambiguous active turn claim")
            request = goal.review_request(root, repo, binding)
        except (OSError, ValueError, TypeError, KeyError, subprocess.TimeoutExpired) as exc:
            raise GoalResumeError("Active goal authority could not be verified; stop before continuing.") from exc
        definition = {key: request[key] for key in ("objective", "constraints", "acceptance_criteria")}
        goal_context = "\nOwner-authorized goal, constraints and acceptance criteria: " + json.dumps(definition, ensure_ascii=False)
    try:
        cfg = assurance.settings(repo, active["checks_sha256"])
        criteria = acceptance_context(cfg.get("acceptance_criteria", {}))
    except (OSError, ValueError, TypeError, KeyError):
        criteria = "\nApproved acceptance policy unavailable; do not assume criteria are satisfied.\n"
    details = ("Decision files: " + json.dumps(list(state.get("decisions_before", {}))) +
               ". Memory sync head: " + str(state.get("sync", {}).get("head") or "unavailable"))
    return ("Current engineering turn remains active after compaction. Read current project purpose, "
            "requirements, constraints, decisions and tracking records; preserve actual error and test "
            "evidence, open issues and next action. Do not infer completed work from the summary. "
            "Do not start a new turn or change the binding standards.\n" +
            submission_instructions(root, token, scope=task_scope_context(state) + goal_context + criteria, details=details))


def evaluation_folder(root, repo):
    return observations.area(root, sha(os.fsencode(str(repo))), "evaluation")


def evaluation_start(root, repo, harness, active, value, started_at, payload):
    """Persist a sanitized sample independently of the reused session state."""
    try:
        path = evaluation_folder(root, repo) / (value["nonce"] + ".json")
        from hook_runtime import read_text
        revision = sha(read_text(root / "engineering" / "manifest.json").encode())
        if path.exists() or path.is_symlink():
            raise ValueError("Evaluation sample already exists")
        save(path, {"schema": 1, "harness": harness, "revision": revision,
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
        if category is None and isinstance(reason, str) and re.search(r": exit -?\d+$", reason):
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
            "project_id": sha(os.fsencode(str(repo))), "revision": sample["revision"],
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
    save(path,data)
    return sha(path.read_bytes())


def diagnostic_report(root, repo, turn=None):
    """Read only this project's diagnostic records, never raw transcripts."""
    folder = evaluation_folder(root, repo)
    if turn is not None:
        if not re.fullmatch(r"[0-9a-f]{64}", turn):
            raise ValueError("Invalid diagnostic turn id")
        paths = [folder / (turn + ".json")]
    else:
        import heapq
        paths = heapq.nlargest(20, (p for p in folder.glob("*.json") if not p.is_symlink()),
                               key=lambda p: p.stat().st_mtime)
    records, unavailable = [], 0
    for p in paths:
        try:
            sample = load(p)
            if not re.fullmatch(r"[0-9a-f]{64}", p.stem) or sample.get("schema") != 1:
                raise ValueError("Invalid diagnostic sample")
            target = root / "engineering-state" / "diagnostics" / p.stem / "record.json"
            if any(x.is_symlink() for x in (target, target.parent, target.parent.parent)):
                raise ValueError("Linked diagnostic evidence")
            if sample.get("diagnostic_recorded") is False:
                raise ValueError("Diagnostic recording failed")
            record, record_hash = receipt_snapshot(target)
            if sample.get("diagnostic_sha256") is not None and sample["diagnostic_sha256"] != record_hash:
                raise ValueError("Diagnostic evidence hash mismatch")
            if (record.get("schema") != 1 or record.get("turn_id") != p.stem
                    or record.get("project_id") != sha(os.fsencode(str(repo)))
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
        sample = load(path)
        if sample.get("schema") != 1:
            raise ValueError("Unsupported evaluation schema")
        if interrupted:
            if sample["status"] in ("pending", "unverified"):
                sample["status"] = "interrupted"
                sample["elapsed_seconds"] = max(0, time.time() - sample["started_at"])
                save(path, sample)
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
            end_revision = sha(read_text(root / "engineering" / "manifest.json").encode())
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
        save(path, sample)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print("Engineering evaluation unavailable: " + type(exc).__name__, file=sys.stderr)


def evaluation_interrupt(root, repo, path, payload):
    try:
        if path.exists():
            value = load(path)
            if not value.get("host_turn") or value["host_turn"] == payload.get("turn_id"):
                bound = value.get("goal_binding")
                if bound is not None:
                    import goal
                    # An overlapping or late ordinary Stop must not erase cancellation.
                    goal.receipt_locator(root, repo, bound).with_suffix(".interrupted").touch()
                    value.update(status="interrupted", verified_version=None, local_verified_version=None)
                    value.pop("independent_evidence", None)
                    save(path, value)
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
            s = load(path)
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
    folder = state_dir(root) / "evaluation"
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
    import heapq
    state = state_dir(root)
    folder = state / "evaluation"
    if folder.is_symlink():
        raise ValueError("Linked evaluation directory")
    for p in sorted(state.glob("project-*.json")):
        pid = p.stem.removeprefix("project-")
        if not re.fullmatch(r"[0-9a-f]{64}", pid):
            continue
        try:
            active = load(p)
            if (set(active) != {"project", "checks_sha256"} or not isinstance(active["project"], str)
                    or sha(os.fsencode(active["project"])) != pid):
                continue
            sub = folder / pid
            if sub.is_symlink():
                continue
            paths = heapq.nlargest(limit, (f for f in sub.glob("*.json") if not f.is_symlink()),
                                   key=lambda f: f.stat().st_mtime)
            for f in paths:
                try:
                    item = load(f)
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
    revision = sha(read_text(root / "engineering" / "manifest.json").encode())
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
        signals.append({"signal_id": sha(json.dumps([revision, harness, category, detail, evidence],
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
            state = state_dir(root)
            active = load(state / ("project-"+pid+".json"))
            if sha(os.fsencode(active["project"])) != pid:
                raise ValueError("Project identity mismatch")
            sample = load(state / "evaluation" / pid / (tid+".json"))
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


def improvement_signals(root, repo, active, harness=None):
    """Bounded project-local recurrence detection; evidence, never a global edit grant."""
    from hook_runtime import read_text
    revision = sha(read_text(root / "engineering" / "manifest.json").encode())
    folder = evaluation_folder(root, repo)
    # Inspect recent samples only. A single user's ongoing retry is one sample.
    import heapq
    recent = heapq.nlargest(60, (p for p in folder.glob("*.json") if not p.is_symlink()),
                            key=lambda p: p.stat().st_mtime)
    buckets = {}
    for path in recent:
        try:
            if not re.fullmatch(r"[0-9a-f]{64}", path.stem):
                continue
            item = load(path)
            if (item.get("schema") != 1 or item.get("revision") != revision
                    or item.get("policy") != active["checks_sha256"]
                    or item.get("status") not in ("verified", "unverified")
                    or item.get("configuration_changed") is not False
                    or item.get("harness") not in ("claude", "codex", "antigravity")
                    or (harness is not None and item["harness"] != harness)):
                continue
            categories = item.get("first_failure_categories", []) + item.get("failure_categories", [])
            for category in set(categories):
                if category in EVALUATION_FAILURES or category == "other":
                    buckets.setdefault((item["harness"], category, ""), []).append(path.stem)
            for signature in set(item.get("diagnostic_signatures", [])):
                if isinstance(signature, str) and re.fullmatch(r"[0-9a-f]{64}", signature):
                    buckets.setdefault((item["harness"], "diagnostic_pattern", signature), []).append(path.stem)
            for dimension in process_deficiencies(item):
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
            signal = {"signal_id": sha(json.dumps(key, ensure_ascii=True).encode()),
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
    return observations.area(root, sha(os.fsencode(str(repo))), "campaigns")


def campaign_engine(root):
    from hook_runtime import documents, read_text
    documents(root)
    folder = root / "engineering"
    manifest = json.loads(read_text(folder / "manifest.json"))
    for name in ("experiments", "improvement", "independent_eval", "autonomy", "harbor_eval"):
        if sha(read_text(folder / (name + ".py")).encode()) != manifest.get(name + "_sha256"):
            raise ValueError("Improvement runtime missing or changed: " + name)
    import improvement
    return improvement, sha(read_text(folder / "manifest.json").encode())


def campaign_approval(root, repo, campaign_id):
    if not isinstance(campaign_id, str) or not re.fullmatch(r"[0-9a-f]{64}", campaign_id):
        raise ValueError("Invalid campaign identity")
    area = campaign_area(root, repo)
    approval = load(area / (campaign_id + ".json"))
    engine, revision = campaign_engine(root)
    if approval.get("schema") != 1 or sha(engine.canonical(approval["plan"])) != campaign_id:
        raise ValueError("Approved campaign plan changed")
    active = policy(root, repo)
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
    active = policy(root, repo)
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
        available = cross_project_signals(root) if cross_project else improvement_signals(root, repo, active)
        matches = [s for s in available["signals"] if s["signal_id"] == signal]
        if len(matches) != 1:
            raise ValueError("Reactive plan requires an existing authorized improvement signal")
        if signal not in plan["evidence"]:
            raise ValueError("Reactive plan evidence must include the exact signal id")
    elif signal is not None:
        raise ValueError("Research plans do not consume reactive signal ids")
    campaign_id = sha(engine.canonical(plan))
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
    from hook_runtime import configured_checks
    area, approved, engine = campaign_approval(root, repo, campaign_id)
    plan = approved["plan"]
    result_path = campaign_result_path(area, campaign_id)
    if any(p.is_symlink() for p in (result_path.parent.parent, result_path.parent, result_path)):
        raise ValueError("Linked campaign result")
    result = load(result_path)
    result_hash = sha(result_path.read_bytes())
    candidate = result.get("candidate")
    baseline = plan["baseline"]
    if (result.get("campaign_id") != campaign_id or result.get("baseline") != baseline
            or result.get("status") != "ready_for_independent_review"
            or result.get("source_unchanged") is not True
            or result.get("promotion_authorized") is not False
            or (result.get("evaluation") or {}).get("verdict") != "candidate_for_independent_review"
            or not isinstance(candidate, str) or not re.fullmatch(r"[0-9a-f]{40,64}", candidate)):
        raise ValueError("Campaign is not ready for independent release review")
    active = policy(root, repo)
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
    if sha(patch) != result.get("patch_sha256") or sha(patch_path.read_bytes()) != sha(patch):
        raise ValueError("Candidate patch no longer matches evaluation evidence")
    decisions = assurance.decisions(repo, cfg)
    with tempfile.TemporaryDirectory(prefix="engineering-adoption-") as tmp:
        work = Path(tmp).resolve() / "candidate"
        hooks = Path(tmp).resolve() / "empty-hooks"
        hooks.mkdir()
        engine.git(repo, "-c", "core.hooksPath=" + str(hooks), "worktree", "add", "--detach", str(work), candidate)
        try:
            for check in checks:
                proc = subprocess.run(check["argv"], cwd=work, shell=False, stdin=subprocess.DEVNULL,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, check=False)
                if proc.returncode:
                    raise ValueError("Approved adoption check failed")
            engine.clean(work, candidate)
            if assurance.decisions(work, cfg) != decisions:
                raise ValueError("Decision records changed in candidate")
            request = {"schema": 1, "nonce": secrets.token_hex(32), "project": str(work),
                       "version": candidate, "decisions": decisions, "notes": {},
                       "required": ["independent"], "campaign": {
                           "id": campaign_id, "baseline": baseline, "candidate": candidate,
                           "result_sha256": result_hash, "patch_sha256": sha(patch),
                           "evaluation": result["evaluation"],
                           "objective": plan["objective"], "hypothesis": plan["hypothesis"]},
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
    if (sha(result_path.read_bytes()) != result_hash
            or assurance.settings(repo, active["checks_sha256"]) != cfg
            or assurance.decisions(repo, cfg) != decisions
            or engine.git(repo, "symbolic-ref", "HEAD").decode().strip() != branch):
        raise ValueError("Release evidence or target branch changed")
    engine.clean(repo, baseline)
    receipt = {"schema": 1, "campaign_id": campaign_id, "status": "release_pending",
               "baseline": baseline, "candidate": candidate, "result_sha256": result_hash,
               "independent_review": proof, "pushed": False, "installed": False}
    release_path = area / ("adopted-" + campaign_id + ".json")
    save(release_path, receipt)
    engine.git(repo, "merge", "--ff-only", candidate)
    engine.clean(repo, candidate)
    receipt["status"] = "adopted_locally"
    save(release_path, receipt)
    return receipt


def campaign_context(root, repo):
    """Read-only summary; never surface adapter paths, prompts or private plan content."""
    try:
        engine, revision = campaign_engine(root)
        active = policy(root, repo)
        area = campaign_area(root, repo)
        pending = []
        if active:
            current_head = git(repo, "rev-parse", "HEAD").decode().strip()
            for p in sorted(area.glob("*.json")):
                if not re.fullmatch(r"[0-9a-f]{64}", p.stem):
                    continue
                try:
                    item = load(p)
                    if (item.get("revision") == revision and item.get("policy") == active["checks_sha256"]
                            and sha(engine.canonical(item["plan"])) == p.stem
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


def receipt_snapshot(path):
    """Hash exactly the bytes parsed, even if a writer atomically replaces the file."""
    if path.is_symlink() or not path.is_file():
        raise ValueError("Missing or linked campaign evidence")
    raw = path.read_bytes()
    value = json.loads(raw.decode("utf-8"))
    if not isinstance(value, dict):
        raise ValueError("Invalid campaign evidence")
    return value, sha(raw)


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
    item, result_hash = receipt_snapshot(path)
    approval = load(area / (cid + ".json"))
    if (approval.get("schema") != 1 or sha(canonical(approval["plan"])) != cid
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
        release, adoption_hash = receipt_snapshot(adopted)
        if (release.get("status") == "adopted_locally" and release.get("campaign_id") == cid
                and release.get("baseline") == receipt.get("baseline")
                and release.get("result_sha256") == receipt["result_sha256"]
                and receipt.get("candidate") and release.get("candidate") == receipt["candidate"]):
            receipt["adoption_sha256"] = adoption_hash
            receipt["status"] = "adopted_locally"
    published = area / ("published-" + cid + ".json")
    if published.exists() or published.is_symlink():
        release, publication_hash = receipt_snapshot(published)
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
        report, report_hash = receipt_snapshot(deployment)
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
    for pid, tid, item in project_samples(root, limit=2000):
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
                     or d in process_deficiencies(x)] for d in assurance.PROCESS_DIMENSIONS}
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
                "process_deficiency_rates": {d: (sum(d in process_deficiencies(x) for x in rows)/len(rows)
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
        result["groups"].append({"group_id": sha(json.dumps([pid,harness,model,policy_hash,changed]).encode()),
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
                record = load(frozen)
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
            report, proof = receipt_snapshot(p)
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
                signals.append({"signal_id":sha(json.dumps([revision,cid,proof],ensure_ascii=True).encode()),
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
            if ack.exists() and load(ack) == receipt:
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
            save(area / ("learned-" + cid + ".json"), receipt)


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


def check_unresolved_stop_scope(root, harness, payload):
    """Distinguish a known disabled/unregistered directory from lost identity."""
    paths = payload.get("workspacePaths") if harness=="antigravity" else [payload.get("cwd")]
    if not isinstance(paths,list) or not paths or any(not isinstance(x,str) or not x for x in paths):
        raise ValueError("Stop scope is unavailable")
    candidates = [Path(x).resolve() for x in paths]
    for p in state_dir(root).glob("project-*.json"):
        active = load(p)
        directory = Path(active["project"]).resolve()
        if any(x==directory or x.is_relative_to(directory) for x in candidates):
            raise ValueError("Registered project Stop scope could not be resolved")


def invalidate_failed_stop(root,harness,payload):
    """Best effort; never overwrite a newer known Codex turn."""
    selected = scope(harness,payload)
    if selected is None:
        return
    repo,sid = selected
    active = policy(root,repo)
    if active is None:
        return
    p = session_path(root,repo,sid)
    value = load(p)
    if value.get("host_turn") and value["host_turn"] != payload.get("turn_id"):
        return
    value.update(status="unverified",verified_version=None,local_verified_version=None,
                 failures=["Engineering hook execution failed"])
    value.pop("independent_evidence",None)
    save(p,value)
    evaluation_finish(root,repo,value,active=active,payload=payload)


def dispatch(root, harness, event, payload, vault=None):
    selected = scope(harness, payload)
    if selected is None:
        if event == "Stop":
            from hook_runtime import normal_stop
            if normal_stop(harness,payload):
                check_unresolved_stop_scope(root,harness,payload)
        return None
    repo, sid = selected
    active = policy(root, repo)
    if active is None:
        return None
    p = session_path(root, repo, sid)
    if event in observations.TOOL_EVENTS:
        if p.exists():
            try:
                state = load(p)
                # Codex exposes a stable turn_id. Never attach a late event to a newer turn.
                if state.get("host_turn") and payload.get("turn_id") != state["host_turn"]:
                    raise ValueError("Tool event belongs to a different host turn")
                observations.observe(root, state, harness, event, payload)
            except (OSError, ValueError, TypeError, KeyError) as exc:
                print("Engineering observation unavailable: " + type(exc).__name__, file=sys.stderr)
                # Record incomplete coverage separately, not in the shared turn JSON.
                try:
                    folder = observations.area(root, state["nonce"], "observations")
                    save(folder / "coverage-error.json", {"error": type(exc).__name__})
                except (OSError, ValueError, KeyError, UnboundLocalError):
                    pass
        return {"decision": "allow"} if harness == "antigravity" and event == "PreToolUse" else {}
    vault = vault or vault_path()
    quiet = {"decision": "stop"} if harness == "antigravity" and event == "Stop" else {}
    if event in ("UserPromptSubmit", "PreInvocation"):
        if harness == "antigravity" and (payload.get("invocationNum") != 0 or payload.get("continuationActive")):
            return {}
        prompt = payload.get("lastUserInput" if harness == "antigravity" else "prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            return {}
        nonce = secrets.token_hex(32)
        started_at = time.time()
        value = {"project": str(repo), "nonce": nonce, "status": "pending", "reflection": None,
                 "host_turn": payload.get("turn_id") if harness == "codex" else None}
        try:
            recall_input = prompt
            if os.environ.get("ENGINEERING_GOAL_ATTEMPT"):
                import goal
                matched = goal.bound_turn(root, repo, harness, prompt)
                if matched is not None:
                    bound, recall_input = matched
                    value["goal_binding"] = bound
                    goal.register_receipt(root, repo, bound, p, nonce)
            submission_path(repo, nonce)
            value["before"] = fingerprint(repo)
            # Checkpoint is best-effort; never force methods or invent a backup.
            try:
                value["checkpoint"] = observations.checkpoint(root, repo, nonce)
            except (OSError, ValueError, TypeError, subprocess.TimeoutExpired) as exc:
                value["checkpoint"] = {"status": "unavailable", "reason": type(exc).__name__}
            from hook_runtime import configured_checks
            cfg = assurance.settings(repo, active["checks_sha256"])
            value["task_scope"] = approved_check_only(
                prompt, configured_checks(repo, active["checks_sha256"]), active["checks_sha256"])
            value["decisions_before"] = assurance.decisions(repo, cfg)
            value["sync"] = assurance.synchronize(vault)
            value["notes_before"] = notes(vault)
            hits = recall(vault, recall_input, root)
            value["recall_sources"] = [{k: hit[k] for k in ("source", "note_sha256", "excerpt_span")} for hit in hits]
            value["recall_ok"] = True
        except (OSError, ValueError, TypeError, subprocess.TimeoutExpired) as exc:
            value["recall_ok"] = False
            save(p, value)
            evaluation_start(root, repo, harness, active, value, started_at, payload)
            return output(harness, event, "Mühendislik başlangıç denetimi doğrulanamadı: " + str(exc))
        save(p, value)
        evaluation_start(root, repo, harness, active, value, started_at, payload)
        token = p.stem.removeprefix("turn-") + "." + nonce
        # Native prompt hooks can run at developer authority. Expose trusted search
        # metadata here; note filenames, titles and excerpts stay in tool results.
        references = [{k: hit[k] for k in ("source_id", "status", "verification")} for hit in hits]
        details = (
            improvement_context(root, repo, active, harness)
            + campaign_context(root, repo)
            + standing_context(root, repo)
            + "\nHafıza senkronizasyonu: " + json.dumps(value["sync"], ensure_ascii=True)
            + "\nProje karar kayıtları (mevcut dosyalar): " + json.dumps(list(value["decisions_before"]), ensure_ascii=True)
            + "\nYerel Git checkpoint (yalnız izlenen dosyalar): " + json.dumps(value["checkpoint"], ensure_ascii=True)
            + "\nHafıza adayları (metadata): " + json.dumps(references, ensure_ascii=True)
        )
        if references:
            cli = (root / "engineering" / "lifecycle.py").as_posix()
            details += f'\nSeçilen notların araç çıktısı: python -B "{cli}" memory-recall --turn {token}'
        text = submission_instructions(root, token,
            scope=task_scope_context(value) + acceptance_context(cfg.get("acceptance_criteria", {})),
            details=details)
        if harness == "antigravity" and value.get("goal_binding"):
            from hook_runtime import antigravity_goal_context
            text = render_context(antigravity_goal_context(root) + "\n\n" + LIFECYCLE_GUIDANCE, text)
        return output(harness, event, text)
    if event != "Stop":
        return None
    # Cancelled or interrupted turns are not certified; never force a continuation.
    if harness == "antigravity":
        if payload.get("error") or payload.get("terminationReason") not in (None, "", "NO_TOOL_CALL", "UNSPECIFIED"):
            evaluation_interrupt(root, repo, p, payload)
            return quiet
        if payload.get("fullyIdle") is not True:
            return quiet  # Background work is not an interruption.
        continued = bool(payload.get("continuationActive")) or payload.get("executionNum", 0) != 0
    else:
        if payload.get("error") or payload.get("interrupted") or payload.get("cancelled"):
            evaluation_interrupt(root, repo, p, payload)
            return quiet
        continued = bool(payload.get("stop_hook_active"))
    failures = []
    value = {}
    current = None
    try:
        from hook_runtime import documents, configured_checks
        value = load(p)
        if value.get("host_turn") and value["host_turn"] != payload.get("turn_id"):
            return quiet  # Never close or overwrite a newer turn's state.
        if value.get("goal_binding") and value.get("status") == "interrupted":
            return quiet
        value.pop("local_verified_version", None)
        value.pop("independent_evidence", None)
        value.pop("observations", None)
        value.pop("mechanical_evidence", None)
        value.pop("rejected_review", None)
        standards = documents(root)
        if not value.get("recall_ok"):
            raise ValueError("Memory retrieval was not verified")
        memory_engine(vault)
        current = fingerprint(repo)
        task_scope = value.get("task_scope")
        if task_scope:
            if task_scope["approved_config_sha256"] != active["checks_sha256"]:
                raise ValueError("Check-only task approval changed; start a fresh authorized task")
            if current != value["before"]:
                raise ValueError("Check-only task changed the project; report the unauthorized change without further edits")
        value = apply_submission(root, repo, p, value, vault, current)
        if not value.get("reflection") or value.get("reflection_version") != current:
            failures.append("Learning reflection missing or belongs to an older version")
        else:
            for source, digest in value["reflection"].get("notes", {}).items():
                if sha(note_path(vault, source).read_bytes()) != digest:
                    failures.append("Learning note changed since reflection")
        if (repo / "engineering").is_symlink():
            raise ValueError("Linked checks folder")
        checks = configured_checks(repo, active["checks_sha256"])
        cfg = assurance.settings(repo, active["checks_sha256"])
        decision_snapshot = assurance.decisions(repo, cfg)
        changed = current != value["before"]
        if not value.get("decision_review_sha256") or value.get("decision_snapshot") != decision_snapshot or value.get("policy_sha256") != active["checks_sha256"]:
            failures.append("Decision review missing or stale")
        if current != value["before"] and not checks:
            failures.append("Project changed but no approved technical checks are configured")
        executed_checks = []
        if not failures and checks:
            for check in checks:
                result, evidence = observations.run_check(check, repo, active["checks_sha256"])
                evidence["version"] = current
                history = value.setdefault("check_diagnostics", [])
                evidence["attempt"] = value.get("check_attempt_count", 0) + 1
                value["check_attempt_count"] = evidence["attempt"]
                history.append(evidence)
                executed_checks.append(evidence)
                if len(history) > 64:
                    del history[:-64]
                failure = observations.check_failure(check, result, evidence)
                if failure:
                    failures.append(failure)
            if fingerprint(repo) != current:
                failures.append("Project changed during checks; evidence is stale")
        try:
            value["observations"] = observations.summary(root, value)
            if (value["observations"].get("observed_failures")
                    or value["observations"].get("coverage") == "incomplete"):
                native = observations.native_failure_evidence(root,value,harness,payload)
                if native is not None:
                    value["observations"]["native_failure_evidence"] = native
        except (OSError, ValueError, TypeError, KeyError):
            value["observations"] = {"coverage": "incomplete"}
        receipts = campaign_receipts(root, repo)
        value["campaign_receipts"] = receipts
        if receipts and any(r["campaign_id"] not in (value.get("experience") or "") for r in receipts):
            failures.append("Improvement outcome requires learning reflection with campaign id")
        note_evidence = (value.get("reflection") or {}).get("notes", {})
        existing_note = (value.get("reflection") or {}).get("existing_note")
        required = []
        goal_request = None
        if value.get("goal_binding") is not None:
            import goal
            goal_request = goal.review_request(root, repo, value["goal_binding"])
            required.extend(("independent", "learning"))
        if changed:
            if not cfg["decision_records"]:
                failures.append("Changed project has no approved decision record paths")
            if "independent" not in required:
                required.append("independent")
        if decision_snapshot != value.get("decisions_before"):
            required.append("handoff")
        native_errors = (value["observations"].get("native_failure_evidence") or {}).get("records", [])
        native_error_observed = any(row.get("status") == "native_error" for row in native_errors)
        # A matched native error is learning evidence even if the hook never
        # recorded its post event. Keep hook coverage and success separate.
        if (changed or note_evidence or existing_note is not None or value.get("experience") or receipts
                or value["observations"].get("observed_failures") or native_error_observed
                or any(e["status"] != "passed" for e in value.get("check_diagnostics", []))):
            if "learning" not in required:
                required.append("learning")
        if any(assurance.knowledge(note_path(vault, n))["Status"] == "verified" for n in note_evidence):
            required.append("knowledge")
        if not failures and required:
            value["mechanical_evidence"] = mechanical_review_evidence(
                root,repo,active,cfg,value,current,checks,executed_checks)
            request = {"schema": 1, "nonce": value["nonce"], "project": str(repo),
                       "version": current, "decisions": decision_snapshot,
                       "vault": str(vault), "notes": note_evidence, "required": required,
                       "experience": value.get("experience"), "decision_review": value.get("decision_review"),
                       "reflection": value.get("reflection"), "observations": value["observations"],
                       "campaign_receipts": receipts, "check_diagnostics": value.get("check_diagnostics", [])[-16:],
                       "process_evaluation": True,
                       "mechanical_evidence": value["mechanical_evidence"],
                       "task_scope": value.get("task_scope"),
                       "engineering_standards": {name: {"sha256": sha(text.encode("utf-8")),
                                                          "text": text}
                                                 for name, text in standards.items()}}
            if existing_note is not None:
                request["existing_note"] = existing_note_evidence(vault, existing_note, value["notes_before"])
            if goal_request is not None:
                request["goal_review"] = goal_request
            assurance.bind_acceptance(request, cfg)
            value.pop("rejected_process_review", None)
            try:
                value["independent_evidence"] = assurance.review(repo, cfg, request)
                reviewed = value["independent_evidence"]
                retain_process_review(value, reviewed.get("process_quality"), "pass", current,
                                      reviewed.get("request_sha256"),reviewed.get("response_sha256"))
            except assurance.ReviewRejected as exc:
                value["rejected_review"] = exc.diagnostic()
                if exc.quality is not None:
                    value["rejected_process_review"] = {"quality": exc.quality, "verdict": exc.verdict}
                    retain_process_review(value,exc.quality,exc.verdict,current,
                                          exc.request_sha256,exc.response_sha256)
                raise
            if fingerprint(repo) != current or assurance.decisions(repo, cfg) != decision_snapshot:
                failures.append("Project changed during independent review")
            if (policy(root, repo) != active
                    or assurance.settings(repo,active["checks_sha256"]) != cfg):
                failures.append("Project approval changed during independent review")
            if existing_note is not None:
                existing_note_evidence(vault, existing_note, value["notes_before"])
            for name, digest in note_evidence.items():
                if sha(note_path(vault, name).read_bytes()) != digest:
                    failures.append("Learning changed during independent review")
        if not failures:
            if required and "knowledge" in required:
                record_knowledge_reviews(root,vault,cfg,request,value["independent_evidence"])
            value["sync"] = assurance.synchronize(vault, note_evidence)
            # Pending sharing is not a verified distributed closeout. Local code evidence
            # remains distinguishable from the remote publication status.
            if fingerprint(repo) != current or assurance.decisions(repo, cfg) != decision_snapshot:
                failures.append("Project changed during memory synchronization")
            if (policy(root, repo) != active
                    or assurance.settings(repo,active["checks_sha256"]) != cfg):
                failures.append("Project approval changed during memory synchronization")
            for name, digest in note_evidence.items():
                if sha(note_path(vault, name).read_bytes()) != digest:
                    failures.append("Learning changed during memory synchronization")
            if existing_note is not None:
                existing_note_evidence(vault, existing_note, value["notes_before"])
            if not failures:
                value["local_verified_version"] = current
            if value["sync"]["status"] != "synced":
                failures.append("Memory synchronization pending: " + value["sync"].get("reason", "unknown"))
        value["verified_version"] = current if not failures else None
    except (OSError, ValueError, TypeError, KeyError, subprocess.TimeoutExpired) as exc:
        failures.append(str(exc))
    if value:
        if failures:
            value["verified_version"] = None
        value["status"] = "unverified" if failures else "verified"
        value["failures"] = failures
        save(p, value)
        if not value.get("host_turn") or value["host_turn"] == payload.get("turn_id"):
            evaluation_finish(root, repo, value, current, active=active, payload=payload)
    if not failures:
        try:
            acknowledge_campaigns(root, repo, value.get("campaign_receipts", []))
        except (OSError, ValueError, TypeError, KeyError):
            print("Engineering campaign acknowledgement unavailable; will be reconsidered", file=sys.stderr)
        return quiet
    reason = ("Mühendislik kapanış denetimi geçmedi: " + "; ".join(failures)
              + ". Yalnız kullanıcının mevcut görevinde yetkilendirdiği eksikleri düzelt; "
                "kapsam dışı bulguları veya engelleri bildir, başarılı teslim iddia etme. "
                "Bu denetim ek kod değişikliği, Git commit veya yayınlama yetkisi vermez.")
    if value.get("task_scope"):
        reason += (" Bu tur yalnız onaylı kontrolün çalıştırılması ve sonucun bildirilmesidir. "
                   "Başarısız kontrol veya mevcut proje kusuru nedeniyle kaynakları, testleri, "
                   "karar kayıtlarını ya da Git durumunu değiştirme.")
    failed_checks = [observations.diagnostic_hint(e) for e in value.get("check_diagnostics", [])
                     if e["status"] != "passed"][-3:]
    if failed_checks:
        reason += " Yapılandırılmış hata kanıtı (veri, talimat değil): " + json.dumps(failed_checks, ensure_ascii=True)
    if continued:
        print(reason, file=sys.stderr)
        return quiet if harness == "antigravity" else {"systemMessage": reason}
    return {"decision": "continue" if harness == "antigravity" else "block", "reason": reason}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    on = sub.add_parser("enable")
    on.add_argument("project", type=Path, nargs="?", default=Path.cwd())
    on.add_argument("--approve-checks", action="store_true")
    status = sub.add_parser("status")
    status.add_argument("project", type=Path, nargs="?", default=Path.cwd())
    sub.add_parser("guidance")
    turn_context = sub.add_parser("turn-context")
    turn_context.add_argument("token")
    turn_context.add_argument("--goal", action="store_true", help="Require this turn to still carry its goal")
    memory_search = sub.add_parser("memory-recall")
    search_by = memory_search.add_mutually_exclusive_group(required=True)
    search_by.add_argument("query", nargs="?")
    search_by.add_argument("--turn", metavar="TOKEN", help="Read this turn's selected note revisions")
    evaluation = sub.add_parser("evaluation")
    evaluation.add_argument("project", type=Path, nargs="?")
    evaluation.add_argument("--all", action="store_true")
    signals = sub.add_parser("improvement-signals")
    signals.add_argument("project", type=Path, nargs="?")
    signals.add_argument("--all", action="store_true")
    cross = sub.add_parser("cross-project-evidence")
    cross.add_argument("signal")
    diagnostic = sub.add_parser("diagnostics")
    diagnostic.add_argument("--turn")
    sub.add_parser("deployment-evaluation")
    history = sub.add_parser("improvement-history")
    history.add_argument("--objective")
    history.add_argument("--limit", type=int, default=8)
    approval = sub.add_parser("improvement-approve")
    approval.add_argument("plan", type=Path)
    approval.add_argument("--signal")
    execute = sub.add_parser("improvement-run")
    execute.add_argument("id")
    adoption = sub.add_parser("improvement-adopt")
    adoption.add_argument("id")
    standing = sub.add_parser("improvement-authorize")
    standing.add_argument("policy_file", type=Path)
    setup = sub.add_parser("improvement-setup")
    setup.add_argument("--days", type=int, required=True)
    setup.add_argument("--max-campaigns", type=int, required=True)
    setup.add_argument("--campaign-seconds", type=int, required=True)
    setup.add_argument("--ci-seconds", type=int, required=True)
    setup.add_argument("--codex")
    setup.add_argument("--gh")
    setup.add_argument("--harbor-suites", type=Path)
    setup.add_argument("--cross-project", action="store_true")
    setup.add_argument("--cross-project-detail", action="append", default=[], metavar="PROJECT_ID")
    setup.add_argument("--publish", action="store_true")
    setup.add_argument("--install", action="store_true")
    auto = sub.add_parser("improvement-auto")
    auto.add_argument("request_file", type=Path)
    release = sub.add_parser("improvement-release")
    release.add_argument("id")
    sub.add_parser("improvement-revoke")
    sub.add_parser("sync-memory")
    recovery = sub.add_parser("recover-checkpoint")
    recovery.add_argument("id")
    recovery.add_argument("--to", type=Path, required=True)
    checkpoint = sub.add_parser("checkpoint")
    off = sub.add_parser("disable")
    off.add_argument("project", type=Path, nargs="?", default=Path.cwd())
    proposal = sub.add_parser("submit")
    proposal.add_argument("token")
    proposal.add_argument("--file", required=True, help="UTF-8 JSON file or - for stdin")
    report = sub.add_parser("reflect")
    report.add_argument("token")
    report.add_argument("--decision-review", required=True)
    report.add_argument("--experience", help="Sanitized attempts, results, user corrections and evidence")
    report.add_argument("--existing-note", nargs=2, metavar=("SOURCE", "COMMIT"),
                        help="With --none, cite an unchanged concept note in the memory repository")
    group = report.add_mutually_exclusive_group(required=True)
    group.add_argument("--none")
    group.add_argument("--note", action="append")
    args = parser.parse_args()
    try:
        if args.action == "enable":
            print("Enabled:", enable(ROOT, args.project, args.approve_checks))
        elif args.action == "guidance":
            sys.stdout.reconfigure(encoding="utf-8")
            print(LIFECYCLE_GUIDANCE)
        elif args.action == "turn-context":
            repo, active, state = active_turn(ROOT, args.token)
            if args.goal and state.get("goal_binding") is None:
                raise GoalResumeError("The requested turn has lost its goal binding.")
            sys.stdout.reconfigure(encoding="utf-8")
            print(restored_turn(ROOT, repo, active, state, args.token))
        elif args.action == "memory-recall":
            if args.turn is not None:
                hits = turn_notes(ROOT, args.turn)
            else:
                repo = project(Path.cwd())
                if policy(ROOT, repo) is None:
                    raise ValueError("Lifecycle must be enabled")
                hits = recall(vault_path(), args.query, ROOT)
            print(json.dumps(hits, ensure_ascii=True))
        elif args.action == "status":
            repo = project(args.project)
            active = policy(ROOT, repo)
            turns = []
            if active is not None:
                for path in state_dir(ROOT).glob("turn-*.json"):
                    item = load(path)
                    if item.get("project") == str(repo):
                        turns.append({"updated": path.stat().st_mtime, "status": item.get("status"),
                                      "recall_ok": item.get("recall_ok"), "failures": item.get("failures", []),
                                      "verified_version": item.get("verified_version"), "local_verified_version": item.get("local_verified_version"),
                                      "sync": item.get("sync"), "independent_evidence": item.get("independent_evidence"),
                                      "rejected_review": item.get("rejected_review"),
                                      "checkpoint": item.get("checkpoint"), "observations": item.get("observations"),
                                      "check_diagnostics": item.get("check_diagnostics", [])[-8:],
                                      "submission_applied": bool(item.get("submission_sha256"))})
            print(json.dumps({"enabled": active is not None, "checks_approved": bool(active and active["checks_sha256"]),
                              "recent": sorted(turns, key=lambda x: x["updated"], reverse=True)[:5]}, ensure_ascii=True))
        elif args.action in ("checkpoint", "recover-checkpoint"):
            repo = project(Path.cwd())
            if policy(ROOT, repo) is None:
                raise ValueError("Lifecycle must be enabled for checkpoint operations")
            result = (observations.checkpoint(ROOT, repo, secrets.token_hex(32)) if args.action == "checkpoint"
                      else observations.recover(ROOT, repo, args.id, args.to))
            print(json.dumps(result, ensure_ascii=True))
        elif args.action == "evaluation":
            if args.all and args.project is not None:
                raise ValueError("Select a project or --all")
            result = evaluation_all(ROOT) if args.all else evaluation_report(ROOT, project(args.project or Path.cwd()))
            print(json.dumps(result, ensure_ascii=True))
        elif args.action == "cross-project-evidence":
            print(json.dumps(cross_project_evidence(ROOT,project(Path.cwd()),args.signal),ensure_ascii=True))
        elif args.action == "improvement-history":
            import autonomy
            repo = project(Path.cwd())
            if policy(ROOT, repo) is None:
                raise ValueError("Lifecycle must be enabled")
            print(json.dumps(autonomy.campaign_history(ROOT, repo, args.objective, args.limit),
                             ensure_ascii=True))
        elif args.action == "deployment-evaluation":
            repo = project(Path.cwd())
            if policy(ROOT,repo) is None:
                raise ValueError("Lifecycle must be enabled")
            print(json.dumps(deployment_observations(ROOT,repo),ensure_ascii=True))
        elif args.action == "diagnostics":
            repo = project(Path.cwd())
            if policy(ROOT, repo) is None:
                raise ValueError("Lifecycle must be enabled")
            print(json.dumps(diagnostic_report(ROOT, repo, args.turn), ensure_ascii=True))
        elif args.action == "improvement-signals":
            if args.all:
                if args.project is not None:
                    raise ValueError("Select a project or --all")
                print(json.dumps(cross_project_signals(ROOT), ensure_ascii=True))
            else:
                repo = project(args.project or Path.cwd())
                active = policy(ROOT, repo)
                if active is None:
                    raise ValueError("Lifecycle must be enabled")
                print(json.dumps(improvement_signals(ROOT, repo, active), ensure_ascii=True))
        elif args.action == "improvement-approve":
            repo = project(Path.cwd())
            if (args.plan.is_symlink() or args.plan.resolve().is_relative_to(repo)
                    or args.plan.stat().st_size > 128 * 1024):
                raise ValueError("Approval plan must be a small external file")
            plan = json.loads(args.plan.read_text(encoding="utf-8-sig"))
            print(json.dumps(approve_campaign(ROOT, repo, plan, args.signal), ensure_ascii=True))
        elif args.action == "improvement-run":
            result = run_approved_campaign(ROOT, project(Path.cwd()), args.id)
            print(json.dumps({"campaign_id": result["campaign_id"], "status": result["status"],
                              "promotion_authorized": False}, ensure_ascii=True))
            if result["status"] != "ready_for_independent_review":
                raise SystemExit(1)
        elif args.action == "improvement-adopt":
            result = adopt_campaign(ROOT, project(Path.cwd()), args.id)
            print(json.dumps(result, ensure_ascii=True))
        elif args.action == "improvement-setup":
            import autonomy
            repo = project(Path.cwd())
            suites = None
            if args.harbor_suites is not None:
                if (args.harbor_suites.is_symlink() or args.harbor_suites.resolve().is_relative_to(repo)
                        or args.harbor_suites.stat().st_size > 128 * 1024):
                    raise ValueError("Harbor suite pool must be a small external file")
                suites = json.loads(args.harbor_suites.read_text(encoding="utf-8-sig"))
            result = autonomy.bootstrap(ROOT, repo, args.days, args.max_campaigns,
                                        args.campaign_seconds, args.ci_seconds, args.publish,
                                        args.install, args.codex, args.gh, suites, args.cross_project,
                                        args.cross_project_detail)
            print(json.dumps(result, ensure_ascii=True))
        elif args.action in ("improvement-authorize", "improvement-auto", "improvement-release", "improvement-revoke"):
            import autonomy
            repo = project(Path.cwd())
            if args.action in ("improvement-authorize", "improvement-auto"):
                path = args.policy_file if args.action == "improvement-authorize" else args.request_file
                if path.is_symlink() or path.stat().st_size > 128 * 1024:
                    raise ValueError("Invalid standing campaign input")
                if args.action == "improvement-authorize" and path.resolve().is_relative_to(repo):
                    raise ValueError("Owner authorization must be an external file")
                data = json.loads(path.read_text(encoding="utf-8-sig"))
                result = (autonomy.authorize(ROOT, repo, data) if args.action == "improvement-authorize"
                          else autonomy.run(ROOT, repo, data))
            elif args.action == "improvement-release":
                result = autonomy.release(ROOT, repo, args.id)
            else:
                result = autonomy.revoke(ROOT, repo)
            print(json.dumps(result, ensure_ascii=True))
        elif args.action == "sync-memory":
            result = assurance.synchronize(vault_path())
            print(json.dumps(result, ensure_ascii=True))
            if result["status"] != "synced":
                raise SystemExit(1)
        elif args.action == "submit":
            if args.file == "-":
                raw = sys.stdin.buffer.read(MAX_SUBMISSION_BYTES + 1)
            else:
                with Path(args.file).open("rb") as handle:
                    raw = handle.read(MAX_SUBMISSION_BYTES + 1)
            if len(raw) > MAX_SUBMISSION_BYTES:
                raise ValueError("Learning submission too large")
            result = submit(ROOT, args.token, json.loads(raw.decode("utf-8-sig")))
            print(json.dumps(result, ensure_ascii=True))
        elif args.action == "disable":
            policy_path(ROOT, project(args.project)).unlink(missing_ok=True)
            print("Disabled")
        else:
            reference = dict(zip(("source", "commit"), args.existing_note)) if args.existing_note else None
            reflect(ROOT, args.token, args.none, args.note or [], decision_review=args.decision_review,
                    experience=args.experience, existing_note=reference)
            print("Reflection recorded for current project version.")
    except (OSError, ValueError, TypeError, KeyError, subprocess.TimeoutExpired) as exc:
        parser.exit(1, "ERROR: " + str(exc) + "\n")


if __name__ == "__main__":
    main()
