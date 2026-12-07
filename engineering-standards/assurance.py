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

FIELDS = ("Status", "Origin", "Evidence", "Scope", "Limits")
STATES = ("verified", "hypothesis", "rejected")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def knowledge(path):
    """Classify a note body, without interpreting its prose as instructions."""
    text = path.read_text(encoding="utf-8")
    # Ignore engine-owned YAML/JSON front matter.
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
    if not p.is_file() or p.stat().st_size > 8 * 1024 * 1024:
        raise ValueError("Missing or oversized decision record: " + name)
    return p


def settings(repo, approved):
    """Reuse the existing approved checks.json hash. No second approval registry."""
    from hook_runtime import configured_checks, read_text
    configured_checks(repo, approved)
    p = repo / "engineering" / "checks.json"
    if not p.exists():
        return {"decision_records": [], "reviewer": None}
    cfg = json.loads(read_text(p)).get("assurance", {})
    if not isinstance(cfg, dict) or set(cfg) - {"decision_records", "reviewer"}:
        raise ValueError("Invalid assurance configuration")
    records = cfg.get("decision_records", [])
    if not isinstance(records, list) or len(records) > 32 or any(not isinstance(n, str) for n in records) or len(set(records)) != len(records):
        raise ValueError("Invalid decision record list")
    for name in records:
        relative_file(repo, name)
    reviewer = cfg.get("reviewer")
    if reviewer is not None:
        reviewer_path(repo, reviewer)
    return {"decision_records": records, "reviewer": reviewer}


def reviewer_path(repo, config):
    if not isinstance(config, dict) or set(config) != {"path", "sha256"} or not isinstance(config["path"], str):
        raise ValueError("Reviewer must pin an external Python entrypoint")
    p = Path(config["path"])
    if not p.is_absolute() or p.suffix.lower() != ".py" or any(q.is_symlink() for q in (p, *p.parents)):
        raise ValueError("Reviewer must be an absolute, unlinked Python file")
    p = p.resolve(strict=True)
    if p.is_relative_to(repo) or not p.is_file() or p.stat().st_size > 1024 * 1024:
        raise ValueError("Reviewer must live outside the project")
    if digest(p.read_bytes()) != config["sha256"]:
        raise ValueError("Approved reviewer changed")
    return p


def decisions(repo, config):
    return {name: digest(relative_file(repo, name).read_bytes()) for name in config["decision_records"]}


def review(repo, config, request):
    """Run the approved independent adapter; bind response to the exact request.

    The adapter must obtain real independent evidence; its approval and implementation
    establish that trust. A producer-authored JSON verdict is not accepted directly.
    """
    if not config["reviewer"]:
        raise ValueError("Independent reviewer is not configured")
    p = reviewer_path(repo, config["reviewer"])
    raw = json.dumps(request, sort_keys=True, ensure_ascii=True).encode()
    key = digest(raw)
    # Isolated Python import path; no shell, no producer-supplied verdict file.
    with tempfile.TemporaryDirectory(prefix="engineering-review-") as cwd:
        result = subprocess.run([sys.executable, "-I", str(p)], cwd=cwd,
                                input=raw, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                timeout=30, check=False)
    if result.returncode or len(result.stdout) > 1024 * 1024:
        raise ValueError("Independent reviewer failed or returned oversized evidence")
    data = json.loads(result.stdout.decode("utf-8"))
    if not isinstance(data, dict) or data.get("request_sha256") != key or data.get("verdict") != "pass":
        raise ValueError("Independent reviewer did not pass this exact request")
    proofs = data.get("evidence")
    if not isinstance(proofs, dict):
        raise ValueError("Independent evidence missing")
    for name in request["required"]:
        proof = proofs.get(name)
        if not isinstance(proof, str) or not proof.strip() or len(proof) > 4000:
            raise ValueError("Independent evidence missing: " + name)
    reviewer_path(repo, config["reviewer"])
    return {"request_sha256": key, "response_sha256": digest(result.stdout),
            "evidence": {name: proofs[name] for name in request["required"]}}


def git(vault, *args, timeout=10):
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
                          stderr=subprocess.PIPE, timeout=10, check=False)
    if proc.returncode:
        raise ValueError("Private memory repository could not be verified")
    data = json.loads(proc.stdout.decode("utf-8"))
    if data.get("visibility") != "PRIVATE" or data.get("nameWithOwner", "").lower() != repo.lower():
        raise ValueError("Memory remote is not the expected private repository")


@contextlib.contextmanager
def lock(vault):
    """OS-owned lock is released on process exit, including crashes."""
    p = vault / ".git" / "engineering-memory-sync.lock"
    if p.is_symlink():
        raise ValueError("Linked memory lock")
    with p.open("a+b") as f:
        if f.tell() == 0:
            f.write(b"\0")
            f.flush()
        f.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            try:
                yield
            finally:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            try:
                yield
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)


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
    previous = head(vault)
    git(vault, "commit", "--only", "-m", "Record reviewed engineering learning", "--", *paths)
    current = head(vault)
    if lines(git(vault, "rev-list", "--parents", "-n", "1", current)) != [current + " " + previous]:
        raise ValueError("Unexpected memory commit parent; not authorized for push")
    changed = zpaths(git(vault, "diff-tree", "--no-commit-id", "--name-only", "-r", "-z", current))
    if not changed or not changed <= set(paths):
        raise ValueError("Unexpected committed memory paths; not authorized for push")
    for name in changed:
        if git(vault, "rev-parse", current + ":" + name).strip() != blobs[name]:
            raise ValueError("Committed memory content differs from reviewed content")
    pending.append(current)
    save(pending_path, {"commits": pending})


def synchronize(vault, approved=None):
    """Local commit is durable even offline. Only outbox-owned commits may be pushed.

    No force, no automatic conflict resolution, no push of arbitrary local commits.
    A crash between Git commit and outbox registration leaves a preserved but
    unapproved-for-push commit; explicit reconciliation is required.
    """
    from lifecycle import save
    try:
        repo = identity(vault)
        with lock(vault):
            p, pending = outbox(vault)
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
                git(vault, "push", "origin", local + ":refs/heads/main", timeout=15)
            actual = lines(git(vault, "ls-remote", "--heads", "origin", "refs/heads/main"))
            if actual != [local + "\trefs/heads/main"]:
                raise ValueError("Remote memory head not confirmed")
            save(p, {"commits": []})
            dirty = git(vault, "status", "--porcelain", "-z", "--untracked-files=all")
            if dirty:
                return {"status": "pending", "reason": "Unreviewed local memory changes preserved", "head": local}
            return {"status": "synced", "head": local}
    except (OSError, ValueError, TypeError, KeyError, subprocess.TimeoutExpired) as exc:
        return {"status": "pending", "reason": str(exc)}
