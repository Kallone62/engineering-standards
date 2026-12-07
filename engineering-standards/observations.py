"""Local, bounded tool observations and optional Git checkpoints.

Inspired by FreeHand hooks/calltrace/snapshots (MIT); independently implemented
for the existing engineering lifecycle. No raw prompts, command text, tool
output or secrets are deliberately written to observation files. Checkpoints
contain tracked source bytes locally, never uploaded by this module.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

TOOL_EVENTS = ("PreToolUse", "PostToolUse", "PostToolUseFailure")
MAX_EVENTS = 2000
MAX_FILES = 2000
MAX_BYTES = 128 * 1024 * 1024
TOOL_GROUPS = {
    "Bash": "shell", "run_command": "shell", "exec_command": "shell",
    "apply_patch": "edit", "Edit": "edit", "Write": "edit",
    "MultiEdit": "edit", "edit_file": "edit", "write_file": "edit",
    "Read": "read", "read_file": "read", "Glob": "read", "Grep": "read",
    "Agent": "agent", "Task": "agent", "spawn_agent": "agent",
    "manage_task": "task",
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()


def area(root, nonce, kind):
    if not isinstance(nonce, str) or not re.fullmatch(r"[0-9a-f]{64}", nonce):
        raise ValueError("Invalid observation turn identity")
    folder = root / "engineering-state" / kind / nonce
    for p in (folder.parent.parent, folder.parent, folder):
        if p.is_symlink():
            raise ValueError("Linked observation directory")
        p.mkdir(exist_ok=True)
    return folder


def group(name):
    if not isinstance(name, str):
        return "unknown"
    if name.startswith("mcp__") or name == "call_mcp_tool":
        return "mcp"
    return TOOL_GROUPS.get(name, "other")


def observe(root, state, harness, event, payload):
    """Write exactly one small event file; atomic replace avoids JSONL interleaving."""
    from lifecycle import save
    nonce = state["nonce"]
    if state.get("status") not in ("pending", "unverified"):
        return
    folder = area(root, nonce, "observations")
    if sum(1 for _ in folder.glob("*.json")) >= MAX_EVENTS:
        raise ValueError("Observation capacity exceeded; coverage incomplete")
    if harness == "antigravity":
        call = payload.get("toolCall")
        if not isinstance(call, dict):
            raise ValueError("Missing tool call")
        identity, name, args = call.get("id"), call.get("name"), call.get("args")
        response = payload.get("error")
    else:
        identity, name, args = payload.get("tool_use_id"), payload.get("tool_name"), payload.get("tool_input")
        response = payload.get("tool_response")
    if not isinstance(identity, str) or not identity or len(identity) > 1024:
        raise ValueError("Missing tool-call identity")
    call_id = digest((nonce + "\0" + identity).encode())
    status = "started" if event == "PreToolUse" else "returned"
    exit_code = None
    if event != "PreToolUse":
        # A completed hook is not proof of a successful command or task.
        if event == "PostToolUseFailure" or (harness == "antigravity" and response) or payload.get("error"):
            status = "failed"
        elif isinstance(response, dict) and response.get("isError") is True:
            status = "failed"
        elif isinstance(response, dict) and type(response.get("exit_code")) is int:
            exit_code = response["exit_code"]
            status = "failed" if exit_code else "exit_zero"
    # Salted hashes bind observations without retaining sensitive input/output.
    record = {"schema": 1, "call": call_id, "group": group(name), "event": event,
              "status": status, "exit_code": exit_code, "time_ns": time.time_ns(),
              "input_sha256": digest(nonce.encode() + canonical(args)),
              "output_sha256": None if event == "PreToolUse" else digest(nonce.encode() + canonical(response))}
    dest = folder / (call_id + "-" + event + ".json")
    if dest.exists() or dest.is_symlink():
        raise ValueError("Duplicate observation event; coverage incomplete")
    save(dest, record)



# Session counters are observations, not exact turn billing. Do not store paths or
# raw transcript data. The hook-supplied file must belong to the native log root.
USAGE_MAX_BYTES = 32 * 1024 * 1024
USAGE_MAX_LINE = 2 * 1024 * 1024
USAGE_KEYS = ("input_total", "cached_input", "cache_write", "output")


def model_name(payload, harness):
    value = payload.get("modelName" if harness == "antigravity" else "model")
    return value if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,127}", value) else None


def token_counts(harness, events, session):
    """Extract only native numeric counters; reject unknown/ambiguous records."""
    def count(data, key, optional=False):
        value = data.get(key, 0 if optional else None)
        if type(value) is not int or value < 0:
            raise ValueError("Invalid token counter")
        return value

    total = None
    seen = {}
    identity = False
    for ev in events:
        if not isinstance(ev, dict):
            raise ValueError("Invalid log event")
        if harness == "codex":
            data = ev.get("payload")
            if not isinstance(data, dict):
                continue
            if ev.get("type") == "session_meta":
                if data.get("id") != session:
                    raise ValueError("Wrong log session")
                identity = True
            if ev.get("type") != "event_msg" or data.get("type") != "token_count":
                continue
            info = data.get("info")
            if info is None:
                continue
            counters = info.get("total_token_usage")
            if not isinstance(counters, dict):
                raise ValueError("Unknown Codex usage format")
            row = {"input_total": count(counters, "input_tokens"),
                   "cached_input": count(counters, "cached_input_tokens", True),
                   "cache_write": count(counters, "cache_write_input_tokens", True),
                   "output": count(counters, "output_tokens")}
            if row["cached_input"] > row["input_total"]:
                raise ValueError("Invalid cached input")
            if total is not None and any(row[k] < total[k] for k in USAGE_KEYS):
                raise ValueError("Nonmonotonic cumulative usage")
            total = row
        elif harness == "claude":
            sid = ev.get("sessionId")
            if sid is not None:
                if sid != session:
                    raise ValueError("Wrong log session")
                identity = True
            msg = ev.get("message")
            if ev.get("type") != "assistant" or not isinstance(msg, dict):
                continue
            counters = msg.get("usage")
            if counters is None:
                continue
            if not isinstance(counters, dict) or not isinstance(msg.get("id"), str):
                raise ValueError("Unknown Claude usage format")
            # Native logs may repeat an assistant response. One message id is
            # counted once; revised counters must never decrease.
            key = msg["id"]
            read = count(counters, "cache_read_input_tokens", True)
            write = count(counters, "cache_creation_input_tokens", True)
            row = {"input_total": count(counters, "input_tokens") + read + write,
                   "cached_input": read, "cache_write": write,
                   "output": count(counters, "output_tokens")}
            old = seen.get(key)
            if old is not None and any(row[k] < old[k] for k in USAGE_KEYS):
                raise ValueError("Ambiguous duplicate usage")
            seen[key] = row
        else:
            return None
    if not identity:
        return None
    if harness == "claude":
        return {k: sum(row[k] for row in seen.values()) for k in USAGE_KEYS}
    return total


def usage_snapshot(harness, payload, nonce, home=None):
    if harness not in ("claude", "codex"):
        return None
    path, session = payload.get("transcript_path"), payload.get("session_id")
    if not isinstance(path, str) or not isinstance(session, str) or not session:
        return None
    try:
        home = Path.home() if home is None else home
        native = home / (".claude" if harness == "claude" else ".codex") / ("projects" if harness == "claude" else "sessions")
        p = Path(path)
        if not p.is_absolute() or p.suffix.lower() != ".jsonl" or p.is_symlink():
            return None
        if native.is_symlink() or not p.resolve(strict=True).is_relative_to(native.resolve(strict=True)):
            return None
        p = p.resolve(strict=True)
        if not p.is_file() or p.stat().st_size > USAGE_MAX_BYTES:
            return None
        with p.open("rb") as stream:
            raw = stream.read(USAGE_MAX_BYTES + 1)
        if len(raw) > USAGE_MAX_BYTES or (raw and not raw.endswith(b"\n")):
            return None
        def events():
            for line in raw.splitlines():
                if len(line) > USAGE_MAX_LINE:
                    raise ValueError("Oversized log event")
                if line.strip():
                    yield json.loads(line)
        counts = token_counts(harness, events(), session)
        if counts is None:
            return None
        return {"source": digest((nonce + "\0" + str(p) + "\0" + session).encode()),
                "counts": counts}
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None


def usage_delta(before, after):
    if not before or not after or before["source"] != after["source"]:
        return None
    delta = {k: after["counts"][k] - before["counts"][k] for k in USAGE_KEYS}
    if any(v < 0 for v in delta.values()) or delta["cached_input"] > delta["input_total"]:
        return None
    return delta


def summary(root, state):
    from lifecycle import load
    folder = area(root, state["nonce"], "observations")
    items, calls = [], {}
    incomplete = (folder / "coverage-error.json").exists()
    for p in sorted(folder.glob("*.json")):
        if p.name == "coverage-error.json":
            continue
        item = load(p)
        if item.get("schema") != 1 or item.get("event") not in TOOL_EVENTS:
            raise ValueError("Invalid observation")
        items.append(item)
        calls.setdefault(item["call"], []).append(item)
    paired, failures, pending, unmatched = 0, 0, 0, 0
    groups, failed_ids = {}, []
    for key, events in calls.items():
        pre = [e for e in events if e["event"] == "PreToolUse"]
        post = [e for e in events if e["event"] != "PreToolUse"]
        groups[events[0]["group"]] = groups.get(events[0]["group"], 0) + 1
        if len(pre) == 1 and len(post) == 1 and post[0]["time_ns"] >= pre[0]["time_ns"]:
            paired += 1
        elif pre and not post:
            pending += 1
        else:
            unmatched += 1
        if any(e["status"] == "failed" for e in post):
            failures += 1
            failed_ids.append(key)
    return {"coverage": "incomplete" if incomplete or pending or unmatched else "observed_only", "events": len(items), "calls": len(calls),
            "paired": paired, "pending": pending, "unmatched": unmatched,
            "observed_failures": failures, "failed_call_ids": failed_ids[:20],
            "groups": groups, "sha256": digest(canonical(items))}
    

def git(cwd, *args, input=None, gitdir=None, index=None, timeout=20):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_CONFIG_NOSYSTEM="1",
               GIT_CONFIG_GLOBAL=os.devnull)
    if gitdir is not None:
        env["GIT_DIR"] = str(gitdir)
    if index is not None:
        env["GIT_INDEX_FILE"] = str(index)
    proc = subprocess.run(["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=" + os.devnull,
                           "-C", str(cwd), *args], input=input, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env=env, timeout=timeout, check=False)
    if proc.returncode:
        raise ValueError("Checkpoint Git operation failed: " + args[0])
    return proc.stdout


def safe_file(repo, name):
    if not isinstance(name, str) or "\\" in name or ":" in name or any(
            part in ("", ".", "..") or part.lower() == ".git" for part in name.split("/")):
        raise ValueError("Unsupported checkpoint path")
    p = repo.joinpath(*name.split("/"))
    if not p.resolve().is_relative_to(repo) or any(q.is_symlink() for q in (p, *p.parents) if repo in q.parents):
        raise ValueError("Linked or escaping checkpoint file")
    return p


def checkpoint_store(root, repo):
    # One private object store per project; identical blobs/trees are naturally deduplicated.
    parent = root / "engineering-state" / "checkpoint-objects"
    for p in (parent.parent, parent):
        if p.is_symlink():
            raise ValueError("Linked checkpoint storage")
        p.mkdir(exist_ok=True)
    store = parent / (digest(os.fsencode(str(repo))) + ".git")
    if not store.exists() and not store.is_symlink():
        with tempfile.TemporaryDirectory(dir=parent, prefix=".init-") as tmp:
            staged = Path(tmp) / "store.git"
            git(parent, "init", "--bare", "--object-format=sha1", "--template=", str(staged))
            try:
                staged.rename(store)
            except OSError:
                if not store.is_dir():
                    raise
    if store.is_symlink() or not store.is_dir():
        raise ValueError("Invalid private checkpoint store")
    if git(parent, "rev-parse", "--is-bare-repository", gitdir=store).strip() != b"true":
        raise ValueError("Checkpoint store must be bare")
    return store


def checkpoint(root, repo, nonce):
    """Tracked worktree bytes in a private bare Git store; never modify original index."""
    from lifecycle import save, fingerprint
    folder = area(root, nonce, "checkpoints")
    if any(folder.iterdir()):
        raise ValueError("Checkpoint already exists or was interrupted")
    store = checkpoint_store(root, repo)
    before = fingerprint(repo)
    entries = git(repo, "ls-files", "--stage", "-z").split(b"\0")
    files, missing, total = {}, [], 0
    for entry in filter(None, entries):
        meta, rawname = entry.split(b"\t", 1)
        mode, _, stage = meta.decode("ascii").split()
        if stage != "0" or mode not in ("100644", "100755"):
            raise ValueError("Checkpoint excludes conflicts, symlinks and submodules")
        name = os.fsdecode(rawname)
        p = safe_file(repo, name)
        if not p.exists():
            missing.append(name)
            continue
        if not p.is_file():
            raise ValueError("Unsupported checkpoint file")
        size = p.stat().st_size
        total += size
        if total > MAX_BYTES or len(files) >= MAX_FILES:
            raise ValueError("Checkpoint size limit exceeded")
        data = p.read_bytes()
        if len(data) != size:
            raise ValueError("File changed during checkpoint")
        files[name] = {"sha256": digest(data), "size": size, "mode": mode,
                       "expected_oid": hashlib.sha1(("blob " + str(size) + "\0").encode() + data, usedforsecurity=False).hexdigest()}
    index = folder / "index"
    # Batched raw blobs avoid per-file subprocesses and Git clean/smudge filters.
    names = list(files)
    for offset in range(0, len(names), 16):
        batch = names[offset:offset + 16]
        hashes = git(repo, "hash-object", "-w", "--no-filters", "--", *batch, gitdir=store).decode("ascii").splitlines()
        if len(hashes) != len(batch):
            raise ValueError("Checkpoint blob count mismatch")
        for name, oid in zip(batch, hashes):
            if oid != files[name].pop("expected_oid"):
                raise ValueError("Checkpoint blob differs from observed bytes")
            files[name]["oid"] = oid
    git(folder, "read-tree", "--empty", gitdir=store, index=index)
    data = b"".join((info["mode"] + " " + info["oid"] + "\t").encode() + os.fsencode(name) + b"\0"
                    for name, info in files.items())
    git(folder, "update-index", "-z", "--index-info", input=data, gitdir=store, index=index)
    tree = git(folder, "write-tree", gitdir=store, index=index).decode().strip()
    git(folder, "update-ref", "refs/checkpoints/" + nonce, tree, "0" * 40, gitdir=store)
    if fingerprint(repo) != before:
        raise ValueError("Project changed during checkpoint; no verified checkpoint")
    index.unlink(missing_ok=True)
    save(folder / "manifest.json", {"schema": 1, "project": str(repo), "version": before,
                                    "tree": tree, "files": files, "missing": missing})
    return {"status": "available", "id": nonce, "files": len(files), "bytes": total, "version": before}


def recover(root, repo, nonce, destination):
    """Export exact tracked bytes to a NEW directory. Never overwrite any project."""
    from lifecycle import load
    folder = area(root, nonce, "checkpoints")
    data = load(folder / "manifest.json")
    if data.get("schema") != 1 or data.get("project") != str(repo):
        raise ValueError("Checkpoint is not for this project")
    target = destination.absolute()
    if any(p.is_symlink() for p in (target, *target.parents)) or target.resolve().is_relative_to(repo):
        raise ValueError("Recovery target must be outside the project, with no linked ancestors")
    if target.exists():
        raise ValueError("Recovery destination must not exist")
    # Earlier local snapshots used one bare store per checkpoint. Retain their recovery path.
    legacy = folder / "objects.git"
    if legacy.exists() or legacy.is_symlink():
        store, ref = legacy, "refs/checkpoints/worktree"
    else:
        store = root / "engineering-state" / "checkpoint-objects" / (digest(os.fsencode(str(repo))) + ".git")
        ref = "refs/checkpoints/" + nonce
    if any(p.is_symlink() for p in (store, store.parent)) or not store.is_dir():
        raise ValueError("Missing or linked checkpoint object store")
    if git(folder, "rev-parse", ref, gitdir=store).decode().strip() != data["tree"]:
        raise ValueError("Checkpoint tree mismatch")
    tree_files = {}
    for entry in filter(None, git(folder, "ls-tree", "-r", "-z", data["tree"], gitdir=store).split(b"\0")):
        meta, name = entry.split(b"\t", 1)
        mode, kind, oid = meta.decode("ascii").split()
        if kind != "blob":
            raise ValueError("Unexpected checkpoint tree entry")
        tree_files[os.fsdecode(name)] = (mode, oid)
    if tree_files != {name: (info["mode"], info["oid"]) for name, info in data["files"].items()}:
        raise ValueError("Checkpoint manifest differs from stored tree")
    # Build in a temporary sibling, verify before publishing the directory.
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".engineering-recovery-") as tmp:
        stage = Path(tmp) / "files"
        stage.mkdir()
        for name, info in data["files"].items():
            p = safe_file(stage, name)
            if not re.fullmatch(r"[0-9a-f]{40,64}", info["oid"]):
                raise ValueError("Invalid recovery blob identity")
            raw = git(folder, "cat-file", "blob", info["oid"], gitdir=store)
            if len(raw) != info["size"] or digest(raw) != info["sha256"]:
                raise ValueError("Checkpoint content integrity failure")
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open("xb") as handle:
                handle.write(raw)
            if os.name != "nt" and info["mode"] == "100755":
                p.chmod(0o755)
        # Reserve the final name exclusively; no overwrite. Copy verified files into it.
        target.mkdir()
        try:
            for p in stage.iterdir():
                p.rename(target / p.name)
        except OSError:
            raise ValueError("Recovery publication interrupted; preserve partial destination")
    return {"status": "exported", "path": str(target), "files": len(data["files"]),
            "missing_at_checkpoint": data["missing"]}
