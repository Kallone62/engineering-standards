"""Local, bounded tool observations and optional Git checkpoints.

Inspired by FreeHand hooks/calltrace/snapshots (MIT); independently implemented
for the existing engineering lifecycle. No raw prompts, command text, tool
output or secrets are deliberately written to observation files. The output of
a failed check stays whole in the project's own ignored folder. Checkpoints
contain tracked source bytes locally, never uploaded by this module.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

from hook_runtime import harness_config_dir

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



# Allowlisted structural diagnostics, not arbitrary log-text redaction.
DIAGNOSTIC_BYTES = 64 * 1024
ERROR_TYPES = frozenset(("AssertionError", "ValueError", "TypeError", "KeyError",
    "IndexError", "AttributeError", "NameError", "ImportError", "ModuleNotFoundError",
    "FileNotFoundError", "PermissionError", "TimeoutError", "ConnectionError",
    "RuntimeError", "SyntaxError", "IndentationError", "OSError", "ZeroDivisionError",
    "MemoryError", "RecursionError", "CalledProcessError", "JSONDecodeError",
    "IntegrityError", "OperationalError", "HTTPError"))
ERROR_PATTERNS = (
    ("permission_denied", r"\bpermission denied\b|\baccess is denied\b"),
    ("command_not_found", r"\bcommand not found\b|is not recognized as an internal or external command"),
    ("timeout", r"\btimed out\b|\btimeout expired\b"),
    ("connection_refused", r"\bconnection refused\b"),
    ("out_of_memory", r"\bout of memory\b"),
    ("syntax_error", r"\bsyntax error\b"),
)


def local_frame(repo, filename, line):
    if repo is None or not 1 <= line <= 10**7 or len(filename) > 512:
        return None
    try:
        root = Path(repo).resolve(strict=True)
        p = Path(filename)
        p = p if p.is_absolute() else root / p
        resolved = p.resolve(strict=True)
        if not resolved.is_relative_to(root) or not resolved.is_file():
            return None
        relative = resolved.relative_to(root).as_posix()
        if (not re.fullmatch(r"[A-Za-z0-9_. /-]{1,240}", relative)
                or any(part.startswith(".") for part in Path(relative).parts)
                or any(x.is_symlink() for x in (p, *p.parents) if x != root and root in x.parents)):
            return None
        return {"file": relative, "line": line}
    except (OSError, ValueError, RuntimeError):
        return None


def diagnostic_projection(raw, repo=None):
    """Bounded structural evidence; never persist exception messages/source lines."""
    if isinstance(raw, str):
        raw = raw.encode("utf-8", errors="replace")
    if not isinstance(raw, bytes):
        raw = b""
    if len(raw) > DIAGNOSTIC_BYTES:
        raw = raw[:DIAGNOSTIC_BYTES // 2] + b"\n" + raw[-DIAGNOSTIC_BYTES // 2:]
    text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", raw.decode("utf-8", errors="replace"))
    errors, tests, frames = set(), set(), []
    for line in text.splitlines():
        m = re.match(r"^\s*(?:E\s+)?([A-Za-z][A-Za-z0-9_]{0,63})(?::|$)", line)
        if m and m[1] in ERROR_TYPES:
            errors.add(m[1])
        m = re.match(r"^(?:FAIL|ERROR): (test_[A-Za-z0-9_]{1,100})(?:\s|$)", line)
        if m:
            tests.add(m[1])
        m = re.match(r"^(?:FAILED|ERROR)\s+([A-Za-z0-9_./-]+\.py)::(?:[A-Za-z0-9_]+::)*(test_[A-Za-z0-9_]{1,100})(?:\s|$|\[)", line)
        if m:
            tests.add(m[2])
        m = re.match(r'^\s*File "([^"\r\n]+)", line (\d+)', line)
        if m and len(frames) < 12 and len(m[2]) <= 7:
            frame = local_frame(repo, m[1], int(m[2]))
            if frame is not None and frame not in frames:
                frames.append(frame)
    return {"error_types": sorted(errors), "patterns": [key for key, pattern in ERROR_PATTERNS
             if re.search(pattern, text, re.IGNORECASE)], "tests": sorted(tests)[:12],
            "frames": frames}


def failure_signature(identity, diagnostic):
    fields = {k: diagnostic.get(k, []) for k in ("error_types", "patterns", "tests", "frames")}
    if not any(fields.values()):
        return None
    return digest(canonical([identity, fields]))


# The closing lines of unittest and pytest; nothing else in an output may differ between two equal failures.
TEST_DURATION = re.compile(rb"^(Ran \d+ tests? in |[= ]*\d+ (?:failed|error)[^\r\n]* in )\d+\.\d+s(?: \([\d:]+\))?", re.M)


def repeat_digest(diagnostic, raw, truncated):
    """Equal for two failures that differ only in how long the tests took; None when the output cannot prove that."""
    if truncated or not (diagnostic["tests"] or diagnostic["frames"]):
        return None
    return hashlib.sha256(TEST_DURATION.sub(rb"\1", raw)).hexdigest()


def tool_failure_projection(response, payload, repo=None):
    parts = []
    for value in (response, payload.get("error")):
        if isinstance(value, str):
            parts.append(value[:DIAGNOSTIC_BYTES])
        elif isinstance(value, dict):
            for key in ("stderr", "stdout", "output", "error", "message"):
                if isinstance(value.get(key), str):
                    parts.append(value[key][:DIAGNOSTIC_BYTES])
    return diagnostic_projection("\n".join(parts), repo)


# Agents read inside the project, but not always the engine's own folder; Git passes over this one.
OUTPUT = re.compile(r"\.engineering-submissions/kontrol-[0-9a-f]{16}\.txt")
OUTPUT_NOTE = re.compile(r" \[tam çıktı: " + OUTPUT.pattern + r"\]")


def output_path(check, folder):
    return Path(folder) / f".engineering-submissions/kontrol-{digest(canonical([check['name'], check['argv']]))[:16]}.txt"


STARTING = set()  # The folders whose next check is the first of a new round.


def start_checks(folder):
    """Say that all checks are about to run. What the last round left goes when the first one really does."""
    STARTING.add(str(folder))


def drop_output(check, folder):
    """A check that looks through the project must not meet what it, or another check, said in an earlier round."""
    path, first = output_path(check, folder), str(folder) in STARTING
    STARTING.discard(str(folder))
    if path.parent.is_symlink():
        return
    for old in path.parent.glob("kontrol-*.txt") if first else (path,):
        try:
            old.unlink(missing_ok=True)
        except OSError:
            pass  # Another program holds it; the check runs all the same.


def keep_output(check, folder, output):
    """Keep the whole output of a failure where the agent can read it. Returns its name in the folder."""
    path = output_path(check, folder)
    rule = path.parent / ".gitignore"
    try:
        if path.parent.is_symlink() or path.is_symlink():
            return None
        path.parent.mkdir(exist_ok=True)
        if not rule.exists():
            rule.write_text("*\n", encoding="utf-8")  # Not every project has the rule of `enable`.
        output.seek(0)
        with path.open("wb") as target:
            shutil.copyfileobj(output, target)
    except OSError:
        return None  # The verdict of the check stands without it.
    return path.relative_to(folder).as_posix()


def run_check(check, repo, approved, timeout=None):
    """Execute once; only an explicit timeout limits the check.

    Temporary output avoids pipe deadlocks and unbounded RAM.
    """
    drop_output(check, repo)
    started = time.monotonic()
    identity = digest(canonical([approved, check["name"], check["argv"]]))
    status, result, size, raw, kept = "returned", None, 0, b"", None
    with tempfile.TemporaryFile(mode="w+b") as output:
        try:
            result = subprocess.run(check["argv"], cwd=repo, shell=False, stdin=subprocess.DEVNULL,
                                    stdout=output, stderr=subprocess.STDOUT, timeout=check.get("timeout_seconds") if timeout is None else timeout, check=False)
            status = "passed" if result.returncode == 0 else "failed"
        except subprocess.TimeoutExpired:
            status = "timeout"
        except OSError:
            status = "launch_error"
        size = output.seek(0, os.SEEK_END)
        output.seek(0)
        if status != "passed":
            checksum = hashlib.sha256()
            for chunk in iter(lambda: output.read(65536), b""):
                checksum.update(chunk)
            kept = keep_output(check, repo, output) if size else None
            output.seek(0)
        if size > DIAGNOSTIC_BYTES:
            raw = output.read(DIAGNOSTIC_BYTES // 2) + b"\n"
            output.seek(max(0, size - DIAGNOSTIC_BYTES // 2))
            raw += output.read(DIAGNOSTIC_BYTES // 2)
        else:
            raw = output.read(DIAGNOSTIC_BYTES)
    diagnostic = diagnostic_projection(raw, repo) if status != "passed" else diagnostic_projection(b"")
    evidence = {"schema": 1, "check_id": identity, "status": status,
                "returncode": result.returncode if result is not None else None,
                "duration_ms": round((time.monotonic() - started) * 1000),
                "output_bytes": size, "output_truncated": size > DIAGNOSTIC_BYTES,
                "diagnostic": diagnostic}
    if status != "passed":
        evidence["output_sha256"] = checksum.hexdigest()
        evidence["output_file"] = kept
        evidence["repeat_sha256"] = repeat_digest(diagnostic, raw, evidence["output_truncated"])
        evidence["signature"] = (failure_signature(identity, diagnostic) or
                                 (digest(canonical([identity, status])) if status in ("timeout", "launch_error") else None))
    return result, evidence


def check_failure(check, result, evidence):
    where = f" [tam çıktı: {evidence['output_file']}]" if evidence.get("output_file") else ""
    if evidence["status"] == "timeout":
        return check["name"] + ": TimeoutExpired" + where
    if evidence["status"] == "launch_error":
        return check["name"] + ": OSError"
    if result is None or result.returncode:
        return check["name"] + ": exit " + str(evidence["returncode"]) + where
    return None


def diagnostic_hint(evidence):
    return {key: evidence.get(key) for key in ("check_id", "status", "returncode",
                                               "diagnostic", "output_truncated", "output_file")}


# A source-range observation is not proof of final model delivery or comprehension.
READ_EVIDENCE_BYTES = 512 * 1024


def read_range(state, args, response):
    """Verify a native Claude text Read range against the exact local bytes.

    Unsupported schemas, truncated responses and modified sources are unknown.
    Persist no content or absolute path, and do not infer ranges from shell text.
    """
    if (not isinstance(args, dict) or not isinstance(response, dict)
            or response.get("type") != "text" or not isinstance(response.get("file"), dict)):
        return None
    f = response["file"]
    if f.get("truncatedByTokenCap") or f.get("truncated") or response.get("truncated"):
        return None
    requested, returned = args.get("file_path"), f.get("filePath")
    repo = state.get("project")
    if not all(isinstance(x, str) and x for x in (requested, returned, repo)):
        return None
    if not Path(requested).is_absolute() or not Path(returned).is_absolute():
        return None
    start, count, total = (f.get(k) for k in ("startLine", "numLines", "totalLines"))
    content = f.get("content")
    if (any(type(x) is not int for x in (start, count, total))
            or not 1 <= start <= total <= 1000000 or not 1 <= count <= total-start+1
            or not isinstance(content, str) or len(content) > READ_EVIDENCE_BYTES):
        return None
    try:
        if Path(requested).resolve(strict=True) != Path(returned).resolve(strict=True):
            return None
        frame = local_frame(repo, returned, start)
        if frame is None:
            return None
        path = Path(repo) / frame["file"]
        # Refuse symlink/escaping paths and bound even a concurrently growing file.
        with path.open("rb") as stream:
            raw = stream.read(READ_EVIDENCE_BYTES + 1)
        if len(raw) > READ_EVIDENCE_BYTES or b"\x00" in raw:
            return None
        text = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
        lines = text.split("\n")
        if len(lines) != total and lines[-1] == "":
            lines.pop()
        if len(lines) != total:
            return None
        if content.replace("\r\n", "\n").replace("\r", "\n") != "\n".join(lines[start-1:start-1+count]):
            return None
        return {"file": frame["file"], "source_id": digest(state["nonce"].encode()+b"\0"+raw),
                "start": start, "end": start+count-1, "total": total}
    except (OSError, ValueError, RuntimeError):
        return None


def read_coverage(ranges):
    """Union observed intervals only within the same file and source version."""
    buckets = {}
    for item in ranges:
        if not isinstance(item, dict):
            continue
        name, source = item.get("file"), item.get("source_id")
        a, b, total = (item.get(k) for k in ("start", "end", "total"))
        if (not isinstance(name, str) or not name or not isinstance(source, str)
                or not re.fullmatch(r"[0-9a-f]{64}", source)
                or any(type(x) is not int for x in (a,b,total))
                or not 1 <= a <= b <= total <= 1000000):
            continue
        buckets.setdefault((name,source,total), []).append((a,b))
    rows = []
    for (name, source, total), spans in sorted(buckets.items()):
        merged = []
        for a,b in sorted(spans):
            if merged and a <= merged[-1][1]+1:
                merged[-1][1] = max(b,merged[-1][1])
            else:
                merged.append([a,b])
        covered = sum(b-a+1 for a,b in merged)
        rows.append({"file":name,"source_id":source,"covered_lines":covered,
                     "total_lines":total,"status":"full_observed" if covered==total else "partial_observed"})
    return {"records":rows[:40],"omitted":max(0,len(rows)-40),
            "limits":["Native tool response coverage only; final model delivery and comprehension not proven.",
                      "Unobserved sources are unknown; separate file versions never combined.",
                      "Currently supports structured Claude Read text results only."]}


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
    tool_identity = digest(canonical([harness, group(name), name if isinstance(name, str) else None]))
    record["tool_identity"] = tool_identity
    if status == "failed":
        diagnostic = tool_failure_projection(response, payload, state.get("project"))
        record["diagnostic"] = diagnostic
        # Distinguish different native tools without keeping their raw names.
        record["failure_signature"] = failure_signature(tool_identity, diagnostic)
    if harness == "claude" and event == "PostToolUse" and name == "Read" and status != "failed":
        measured = read_range(state, args, response)
        if measured is not None:
            record["read_range"] = measured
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
        native = harness_config_dir(harness, home) / ("projects" if harness == "claude" else "sessions")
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


def native_failure_evidence(root, state, harness, payload, home=None):
    """Corroborate known failed/incomplete Claude calls from the native log.

    Only exact session, project, tool identity and input matches qualify.
    No native raw content, message text, log path or raw IDs leave this reader.
    """
    if harness != "claude":
        return None
    session, log = payload.get("session_id"), payload.get("transcript_path")
    if (not isinstance(session,str) or not session or not isinstance(log,str)
            or not isinstance(state.get("project"),str)):
        return None
    try:
        from lifecycle import load
        repo = Path(state["project"]).resolve(strict=True)
        native = harness_config_dir("claude", home) / "projects"
        p = Path(log)
        if (not p.is_absolute() or p.name != session+".jsonl" or p.is_symlink()
                or native.is_symlink() or p.parent.is_symlink()
                or p.resolve(strict=True).parent.parent != native.resolve(strict=True)
                or not p.is_file() or p.stat().st_size > USAGE_MAX_BYTES):
            return None
        folder = area(root,state["nonce"],"observations")
        calls = {}
        for path in folder.glob("*.json"):
            if path.name == "coverage-error.json":
                continue
            item = load(path)
            if item.get("schema") != 1 or item.get("event") not in TOOL_EVENTS:
                return None
            calls.setdefault(item["call"],[]).append(item)
        targets = {}
        for key, rows in calls.items():
            pre = [x for x in rows if x["event"] == "PreToolUse"]
            post = [x for x in rows if x["event"] != "PreToolUse"]
            if len(pre) != 1 or len(post) > 1:
                continue
            a = pre[0]
            if post and post[0]["status"] != "failed":
                continue
            if (not a.get("tool_identity") or not a.get("input_sha256")
                    or (post and (a["input_sha256"] != post[0].get("input_sha256")
                                  or a["tool_identity"] != post[0].get("tool_identity")))):
                continue
            targets[key] = a
        if not targets:
            return None
        with p.open("rb") as stream:
            raw = stream.read(USAGE_MAX_BYTES+1)
        if len(raw) > USAGE_MAX_BYTES or not raw.endswith(b"\n"):
            return None
        starts, ends = {}, {}
        for line in raw.splitlines():
            if len(line) > USAGE_MAX_LINE:
                return None
            if not line.strip():
                continue
            event = json.loads(line)
            if not isinstance(event,dict):
                return None
            if event.get("type") not in ("assistant","user"):
                continue
            if event.get("sessionId") != session:
                # Main log must not mix other sessions.
                return None
            if event.get("isSidechain") is True or not isinstance(event.get("cwd"),str):
                continue
            cwd = Path(event["cwd"])
            if not cwd.is_absolute() or not cwd.resolve().is_relative_to(repo):
                continue
            msg = event.get("message")
            blocks = msg.get("content") if isinstance(msg,dict) else None
            if not isinstance(blocks,list):
                continue
            for block in blocks:
                if not isinstance(block,dict):
                    continue
                kind = block.get("type")
                if event["type"] == "assistant" and kind == "tool_use":
                    identity = block.get("id")
                    dest = starts
                elif event["type"] == "user" and kind == "tool_result":
                    identity = block.get("tool_use_id")
                    dest = ends
                else:
                    continue
                if not isinstance(identity,str) or len(identity)>1024:
                    continue
                key = digest((state["nonce"]+"\0"+identity).encode())
                if key not in targets:
                    continue
                if key in dest:
                    dest[key] = None  # Ambiguous repeated native evidence.
                    continue
                if dest is starts:
                    name = block.get("name")
                    tool_identity = digest(canonical([harness,group(name),name if isinstance(name,str) else None]))
                    args_hash = digest(state["nonce"].encode()+canonical(block.get("input")))
                    dest[key] = (tool_identity,args_hash)
                else:
                    flag = block.get("is_error")
                    if flag is not None and type(flag) is not bool:
                        dest[key] = None
                        continue
                    text = block.get("content")
                    if isinstance(text,list):
                        text = "\n".join(x["text"][:DIAGNOSTIC_BYTES] for x in text[:8]
                                         if isinstance(x,dict) and x.get("type")=="text"
                                         and isinstance(x.get("text"),str))
                    dest[key] = {"status":"native_error" if flag is True else "native_returned",
                                 "diagnostic":diagnostic_projection(text,repo) if flag is True else None}
        rows = []
        for key, original in sorted(targets.items()):
            expected = (original["tool_identity"],original["input_sha256"])
            result = ends.get(key)
            if starts.get(key) != expected or result is None:
                continue
            rows.append({"call":key,"group":original["group"],**result})
        return {"schema":1,"source":"claude_native_tool_result","matched":len(rows),
                "eligible":len(targets),"records":rows[:20],"omitted":max(0,len(rows)-20),
                "limits":["Only hook-known failed or incomplete calls; not all session activity.",
                          "Native returned does not prove success; missing evidence is unknown.",
                          "No raw transcript or externalized output read into persistent evidence."]}
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError):
        return None


def usage_delta(before, after):
    if not before or not after or before["source"] != after["source"]:
        return None
    delta = {k: after["counts"][k] - before["counts"][k] for k in USAGE_KEYS}
    if any(v < 0 for v in delta.values()) or delta["cached_input"] > delta["input_total"]:
        return None
    return delta


def failure_windows(calls):
    """Bounded chronological context for failed calls, not causal attribution.

    Reuse the projected hook events; never read or retain raw transcripts.
    Distinguish overlapping operations and missing/ambiguous pairs explicitly.
    """
    rows = []
    for key, events in calls.items():
        pre = [e for e in events if e["event"] == "PreToolUse"]
        post = [e for e in events if e["event"] != "PreToolUse"]
        start = pre[0] if len(pre) == 1 else None
        end = post[0] if len(post) == 1 else None
        paired = (start is not None and end is not None
                  and end["time_ns"] >= start["time_ns"]
                  and start.get("input_sha256") == end.get("input_sha256")
                  and start.get("group") == end.get("group")
                  and start.get("tool_identity") == end.get("tool_identity"))
        failed = any(e["status"] == "failed" for e in post)
        row = {"call": key, "group": events[0]["group"],
               "status": end["status"] if paired else "unknown",
               "observed_failure": failed,
               "start_ns": start["time_ns"] if paired else None,
               "end_ns": end["time_ns"] if paired else None,
               "observed_at": min(e["time_ns"] for e in events),
               "exit_code": end.get("exit_code") if paired else None,
               "signature": end.get("failure_signature") if paired else None,
               "tool_identity": start.get("tool_identity") if paired else None,
               "input_sha256": start.get("input_sha256") if paired else None}
        rows.append(row)
    rows.sort(key=lambda r: (r["observed_at"], r["call"]))
    failures = [i for i, row in enumerate(rows) if row["observed_failure"]]
    windows = []
    for index in failures[-6:]:
        anchor = rows[index]
        lo, hi = max(0,index-4), min(len(rows),index+5)
        neighbors = []
        for pos in range(lo,hi):
            row = rows[pos]
            if pos == index:
                relation = "failure_anchor"
            elif None in (anchor["start_ns"], anchor["end_ns"], row["start_ns"], row["end_ns"]):
                relation = "timing_unknown"
            elif row["end_ns"] < anchor["start_ns"]:
                relation = "completed_before"
            elif row["start_ns"] > anchor["end_ns"]:
                relation = "started_after"
            else:
                relation = "overlapping_or_same_timestamp"
            same = None
            if (anchor["tool_identity"] and row["tool_identity"]
                    and anchor["input_sha256"] and row["input_sha256"]):
                same = (anchor["tool_identity"] == row["tool_identity"]
                        and anchor["input_sha256"] == row["input_sha256"])
            neighbors.append({k:row[k] for k in ("call","group","status","observed_failure",
                                                  "exit_code","signature")}
                             | {"relation":relation,"same_observed_input":same})
        windows.append({"failure_call":anchor["call"],"neighbors":neighbors,
                        "earlier_calls_omitted":lo,"later_calls_omitted":len(rows)-hi})
    return {"windows":windows,"failure_calls_omitted":max(0,len(failures)-6),
            "limits":["Observed hook chronology only; missing calls and model decisions are unknown.",
                      "Same input and later exit zero do not prove task recovery or causal responsibility.",
                      "Concurrent or equal timestamps do not establish sequential dependence."]}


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
    groups, failed_ids, failure_details, durations, ranges = {}, [], [], [], []
    for key, events in calls.items():
        pre = [e for e in events if e["event"] == "PreToolUse"]
        post = [e for e in events if e["event"] != "PreToolUse"]
        groups[events[0]["group"]] = groups.get(events[0]["group"], 0) + 1
        if len(pre) == 1 and len(post) == 1 and post[0]["time_ns"] >= pre[0]["time_ns"]:
            paired += 1
            durations.append((post[0]["time_ns"] - pre[0]["time_ns"]) // 1000000)
            if (post[0].get("read_range") is not None and post[0]["status"] != "failed"
                    and pre[0]["input_sha256"] == post[0]["input_sha256"]):
                ranges.append(post[0]["read_range"])
        elif pre and not post:
            pending += 1
        else:
            unmatched += 1
        if any(e["status"] == "failed" for e in post):
            failures += 1
            failed_ids.append(key)
            for e in post:
                if e["status"] == "failed" and len(failure_details) < 20:
                    failure_details.append({"call": key, "group": e["group"],
                                            "exit_code": e.get("exit_code"),
                                            "diagnostic": e.get("diagnostic"),
                                            "signature": e.get("failure_signature")})
    return {"coverage": "incomplete" if incomplete or pending or unmatched else "observed_only", "events": len(items), "calls": len(calls),
            "paired": paired, "pending": pending, "unmatched": unmatched,
            "observed_failures": failures, "failed_call_ids": failed_ids[:20],
            "groups": groups, "sha256": digest(canonical(items)),
            "failure_details": failure_details,
            "source_read_coverage": read_coverage(ranges),
            "failure_sequence": failure_windows(calls) if failures else None,
            "duration_samples": len(durations), "observed_call_duration_ms": sum(durations)}
    

def git(cwd, *args, input=None, gitdir=None, index=None, timeout=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_CONFIG_NOSYSTEM="1",
               GIT_CONFIG_GLOBAL=os.devnull)
    if gitdir is not None:
        env["GIT_DIR"] = str(gitdir)
    if index is not None:
        env["GIT_INDEX_FILE"] = str(index)
    proc = subprocess.run(["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=" + os.devnull,
                           "-C", str(cwd), *args], input=input, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env=env, timeout=timeout)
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
