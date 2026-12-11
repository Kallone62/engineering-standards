"""Git, project policy, memory and persistent state access."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time
import assurance
import observations
from . import models as _models
from . import review_evidence as _review_evidence


def sha(data):
    return hashlib.sha256(data).hexdigest()


# All current lifecycle Git operations are read-only. Keep exact option
# combinations, not a generic executable or user-supplied Git subcommand.
_GIT_FIXED_ARGS = frozenset({
    ("rev-parse", "--show-toplevel"),
    ("rev-parse", "HEAD"),
    ("ls-files", "--stage", "-z"),
    ("ls-files", "--cached", "--others", "--exclude-standard", "-z"),
    ("config", "--type=bool", "--default=true", "--get", "core.filemode"),
    ("rev-parse", "--path-format=absolute", "--git-common-dir"),
    ("rev-parse", "--path-format=absolute", "--git-path", "info/exclude"),
    ("config", "--default", "false", "--get", "core.autocrlf"),
})


def _git_object_id(value):
    return re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", value) is not None


def _relative_git_path(value):
    from pathlib import PureWindowsPath
    path = PureWindowsPath(value)
    return (bool(value) and not path.drive and not path.root
            and ".." not in path.parts and "\x00" not in value)


def _git_read_arguments(args):
    if args in _GIT_FIXED_ARGS or _review_evidence.read_arguments(args, _git_object_id):
        return True
    if len(args) == 3 and args[:2] in (("merge-base", "HEAD"), ("cat-file", "blob")):
        return _git_object_id(args[2])
    if len(args) == 6 and args[:3] == ("--literal-pathspecs", "ls-tree", "-l"):
        return (args[3] == "HEAD" or _git_object_id(args[3])) and args[4] == "--" and _relative_git_path(args[5])
    path_prefixes = (
        ("ls-files", "-z", "--"),
        ("ls-files", "--"),
        ("check-ignore", "--quiet", "--"),
        ("check-ignore", "--"),
        ("--literal-pathspecs", "diff", "--cached", "--no-ext-diff", "--name-only", "HEAD", "--"),
        ("--literal-pathspecs", "ls-files", "--eol", "--"),
    )
    return bool(args) and args[:-1] in path_prefixes and _relative_git_path(args[-1])


def _checked_command(argv, cwd):
    if not isinstance(argv, (list, tuple)) or not argv or any(
            not isinstance(arg, str) or "\x00" in arg for arg in argv):
        raise ValueError("Invalid lifecycle command arguments")
    args = tuple(argv)
    git_prefix = ("git", "-c", "core.fsmonitor=false", "-C", str(cwd))
    if args[:5] == git_prefix and _git_read_arguments(args[5:]):
        return ["git", "-c", "core.fsmonitor=false", "-C", str(cwd), *args[5:]]
    if len(args) >= 3 and args[0] == sys.executable:
        engine = memory_engine(Path(cwd))
        if args[1] != str(engine):
            raise ValueError("Unapproved memory engine entry point")
        operation = args[2:]
        if (len(operation) == 7 and operation[:6] ==
                ("context", "--list", "--limit", "5", "--compact-json", "--")):
            return [sys.executable, str(engine), "context", "--list", "--limit", "5",
                    "--compact-json", "--", operation[6]]
        if len(operation) == 3 and operation[0] == "note-read" and operation[2] == "--must-exist":
            note_path(Path(cwd), operation[1])
            return [sys.executable, str(engine), "note-read", operation[1], "--must-exist"]
        if len(operation) == 3 and operation[0] in ("note-create", "note-edit") and operation[1] == "--file":
            request = Path(cwd) / operation[2]
            if request.is_symlink() or not request.is_file():
                raise ValueError("Missing or linked memory request")
            return [sys.executable, str(engine), operation[0], "--file", str(request.resolve(strict=True))]
    raise ValueError("Unsupported lifecycle command")


def command(argv, cwd, timeout=None):
    """Run only the fixed Git and verified memory-engine operations of lifecycle."""
    approved = _checked_command(argv, cwd)
    options = dict(cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                   stderr=subprocess.PIPE, timeout=timeout, check=False, shell=False,
                   env={**os.environ, "BEYIN_UPDATES_OFF": "1"})
    # Reconstruct the executable and fixed prefix at the execution boundary.
    # The remaining operands have already matched one of the exact schemas.
    if approved[0] == "git":
        options["env"].update(GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0")
        result = subprocess.run(["git", "-c", "core.fsmonitor=false",
                                 "-C", str(cwd), *approved[5:]], **options)
    else:
        engine = memory_engine(Path(cwd))
        result = subprocess.run([sys.executable, str(engine), *approved[2:]], **options)
    if result.returncode:
        raise ValueError("Command failed (exit %s): %s" % (result.returncode, Path(approved[0]).name))
    return result.stdout


def read_cli_input(path, repo, *, external):
    """Read one bounded, explicit regular file from the required project side.

    External owner-selected plans are not a sandbox. Agent-generated inputs
    must resolve inside the current project. Do not follow a changed file
    identity, a final symlink, a FIFO, or a device.
    """
    path = Path(path)
    canonical = path.resolve(strict=True)
    if path.is_symlink() or canonical.is_relative_to(repo) == external:
        raise ValueError("Input file is outside its permitted scope or linked")
    expected = canonical.lstat()
    if not stat.S_ISREG(expected.st_mode) or expected.st_size > _models.MAX_SUBMISSION_BYTES:
        raise ValueError("Input must be a small regular file")
    flags = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) |
             getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    with os.fdopen(os.open(canonical, flags), "rb") as handle:
        actual = os.fstat(handle.fileno())
        if not stat.S_ISREG(actual.st_mode) or not os.path.samestat(expected, actual):
            raise ValueError("Input file changed while opening")
        raw = handle.read(_models.MAX_SUBMISSION_BYTES + 1)
    if len(raw) > _models.MAX_SUBMISSION_BYTES:
        raise ValueError("Input file too large")
    return raw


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
    track_mode = (os.name != "nt"
                  and git(repo, "config", "--type=bool", "--default=true", "--get", "core.filemode").strip() == b"true")
    # Version the representation so pre-upgrade receipts cannot certify current state.
    h = hashlib.sha256(b"worktree-v2\0" + head + b"\0" + index)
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
        content = hashlib.sha256()
        remaining = size
        with path.open("rb") as handle:
            opened = os.fstat(handle.fileno())
            if not os.path.samestat(opened, file_stat) or opened.st_size != size:
                raise ValueError("Project file changed before verification")
            while remaining:
                chunk = handle.read(min(remaining, 1024 * 1024))
                if not chunk:
                    raise ValueError("Project file changed during verification")
                content.update(chunk)
                remaining -= len(chunk)
            if handle.read(1) or os.fstat(handle.fileno()).st_mtime_ns != file_stat.st_mtime_ns:
                raise ValueError("Project file changed during verification")
        h.update(b"file" + content.digest())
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
    result = json.loads(command([sys.executable, str(engine), *args], vault).decode("utf-8"))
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
    data = memory(vault, "context", "--list", "--limit", "5", "--compact-json", "--", prompt[:_models.RECALL_CHARS])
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


def session_path(root, repo, sid):
    return state_dir(root) / ("turn-" + sha(os.fsencode(str(repo)) + sid.encode()) + ".json")


def prepare_submissions(repo):
    """Owner enable step: ignore only the dedicated local submission directory."""
    if git(repo, "ls-files", "-z", "--", _models.SUBMISSIONS):
        raise ValueError("Submission directory must not contain tracked project files")
    folder = repo / _models.SUBMISSIONS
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
    rule = ("/" + _models.SUBMISSIONS + "/").encode()
    if rule not in previous.splitlines():
        with exclude.open("ab") as handle:
            handle.write(b"\n" + rule + b"\n")
    submission_path(repo, "0" * 64)


def submission_path(repo, nonce):
    if not isinstance(nonce, str) or not re.fullmatch(r"[0-9a-f]{64}", nonce):
        raise ValueError("Invalid submission identity")
    folder = repo / _models.SUBMISSIONS
    path = folder / (nonce + ".json")
    if folder.is_symlink() or path.is_symlink() or (folder.exists() and not folder.is_dir()):
        raise ValueError("Linked or invalid submission path")
    if git(repo, "ls-files", "-z", "--", _models.SUBMISSIONS):
        raise ValueError("Submission directory contains tracked files")
    try:
        git(repo, "check-ignore", "--quiet", "--", path.relative_to(repo).as_posix())
    except ValueError:
        raise ValueError("Submission directory is not ignored; rerun lifecycle enable from owner terminal")
    return path


def existing_note_evidence(vault, reference, notes_before):
    """Read exactly one unchanged, committed concept note. Never stage or publish it."""
    _models.validate_existing_note(reference)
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


def receipt_snapshot(path):
    """Hash exactly the bytes parsed, even if a writer atomically replaces the file."""
    if path.is_symlink() or not path.is_file():
        raise ValueError("Missing or linked campaign evidence")
    raw = path.read_bytes()
    value = json.loads(raw.decode("utf-8"))
    if not isinstance(value, dict):
        raise ValueError("Invalid campaign evidence")
    return value, sha(raw)
