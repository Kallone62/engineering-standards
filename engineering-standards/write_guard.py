"""Keep a job's file tools inside the files its plan gave it.

It protects finished and parallel work from a well-meant edit. It is not a sandbox: a shell
command can still write, and the independent reviewer still sees the whole change.
"""
import json
import os
from pathlib import Path
import re
import subprocess

FILES_ENV = "ENGINEERING_GOAL_FILES"
FILE_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit", "apply_patch")


def targets(payload):
    args = payload.get("tool_input")
    if not isinstance(args, dict):
        return []
    if payload.get("tool_name") == "apply_patch":
        patch = args.get("command") or args.get("input") or args.get("patch") or ""
        return re.findall(r"^\*\*\* (?:Add File|Update File|Delete File|Move to): (.+?)\s*$",
                          patch if isinstance(patch, str) else "\n".join(map(str, patch)), re.M)
    path = args.get("file_path") or args.get("notebook_path")
    return [path] if isinstance(path, str) else []


def private(name):
    """Files with secrets; a finishing loop never touches one, whatever Git thinks of it."""
    last = Path(name).name.casefold()
    if last in (".env.example", ".env.sample", ".env.template"):  # They show which secrets are needed, and hold none.
        return False
    return last.startswith(".env") or last == "ayarlar.yerel.json"


def known_to_git(repo, name):
    """Whether Git holds this very file, or would hold it. Ignored files, Git's own and other spellings of a name are not."""
    done = subprocess.run(["git", "-C", str(repo), "-c", "core.fsmonitor=false", "--literal-pathspecs", "ls-files", "--cached", "--others",
                           "--exclude-standard", "-z", "--", name], stdin=subprocess.DEVNULL, capture_output=True, check=False)
    return done.returncode == 0 and name in done.stdout.decode("utf-8", "replace").split("\0")


def denied(reason):
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}}


def decide(event, payload, repo):
    """Deny an edit of another job's file or of an existing file this job was not given."""
    plan = json.loads(os.environ.get(FILES_ENV) or "{}")
    if event != "PreToolUse" or not plan or payload.get("tool_name") not in FILE_TOOLS:
        return {}
    def key(name):
        return os.path.normcase(os.path.normpath(name))
    mine, others = {key(name) for name in plan["benim"]}, {key(name): job for name, job in plan["baskasinin"].items()}
    for name in targets(payload):
        path = (Path(payload.get("cwd") or repo) / name).resolve()
        if not path.is_relative_to(Path(repo).resolve()):
            continue  # The tool's own permissions decide about files outside the project.
        relative = path.relative_to(Path(repo).resolve())
        own = key(str(relative))
        if plan.get("butun_urun"):  # A finishing loop works on the whole product, but never on the project's records.
            if own in others:
                return denied(f"{relative.as_posix()} projenin kaydıdır, ürünün parçası değil. Değiştirme; gerekiyorsa nedenini "
                              "kendi kaydına yaz.")
            inside = any(part.casefold() == ".git" for part in relative.parts)
            mine_now = own in mine or relative.parts[0].startswith(".engineering") or not path.exists()
            if inside or private(own) or not (mine_now or known_to_git(repo, relative.as_posix())):
                return denied(f"{relative.as_posix()} gizli ya da git'in geri getiremeyeceği bir dosya. Değiştirme. Bulgu bunu "
                              "gerektiriyorsa neyin neden değişmesi gerektiğini kendi kaydına yaz; kullanıcıya motor sorar.")
            continue
        if own in mine or relative.parts[0].startswith(".engineering") or not (own in others or path.exists()):
            continue
        reason = (f"{relative.as_posix()} bu işin dosyası değil"
                  + (f"; {others[own]} işine ait" if own in others else "") + ". Değiştirme. İşin geçmesi bunu "
                  f"gerektiriyorsa {plan['bulgular']} listesine kanıtıyla yaz; motor önce o düzeltmeyi yaptırır.")
        return denied(reason)
    return {}
