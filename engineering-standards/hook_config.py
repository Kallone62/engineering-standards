"""Install only owned hooks; preserve unrelated user settings."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys

from hook_runtime import harness_config_dir

MANAGED = "--engineering-standards"
RUNTIME = "engineering/hook_runtime.py"
CONFIGS = {"antigravity": ".agents/hooks.json",
           "codex": ".codex/hooks.json",
           "claude": ".claude/settings.json"}


def global_dirs(home):
    profile_home = None if Path(home) == Path.home().resolve() else home
    return {harness: harness_config_dir(harness, profile_home) for harness in CONFIGS}


def owned(handler):
    return isinstance(handler, dict) and isinstance(handler.get("command"), str) and MANAGED in handler["command"].split() and "hook_runtime.py" in handler["command"]


def command(root, harness, event, approved_sha256=None, global_lifecycle=False):
    args = [sys.executable, str(root / RUNTIME), MANAGED, harness, event]
    if global_lifecycle:
        args.append("--global-lifecycle")
    if event == "Stop" and approved_sha256:
        args.extend(["--checks-sha256", approved_sha256])
    # Windows hook hosts use their command shell; reject expansion metacharacters.
    if os.name == "nt":
        if any(any(c in arg for c in '%!&|<>^"\r\n') for arg in args):
            raise ValueError("Unsupported shell metacharacter in hook path")
        if harness == "claude":
            # Claude Code defaults to Git Bash on Windows. Explicit PowerShell
            # avoids Bash stripping backslashes and also works without Git Bash.
            # Single-quoted PowerShell literals preserve paths and apostrophes.
            # Keep the fixed ownership marker unquoted for legacy hook migration.
            return "& " + " ".join(arg if arg == MANAGED else "'" + arg.replace("'", "''") + "'"
                                  for arg in args)
        return subprocess.list2cmdline(args)
    return shlex.join(args)


def checked_path(path, root):
    # Paths outside home live in an explicitly selected external profile.
    # Check the profile directory and its file, preserving normal OS aliases above it.
    boundary = root if path.is_relative_to(root) else path.parent.parent
    for p in (path, *path.parents):
        if p == boundary:
            break
        if p.is_symlink():
            raise ValueError(f"Linked hook path: {p}")
    return path


def render(root, harness, existing, approved_sha256=None, global_lifecycle=False, hook_timeout=None):
    current = json.loads(existing) if existing is not None else {}
    if not isinstance(current, dict):
        raise ValueError("Hook config must be an object")
    events = ["SessionStart", "Stop"]
    if harness != "antigravity":
        events.append("SubagentStart")
    if global_lifecycle:
        events.append("PreInvocation" if harness == "antigravity" else "UserPromptSubmit")
        events.extend(("PreToolUse", "PostToolUse"))
        if harness == "claude":
            events.append("PostToolUseFailure")
    handlers = {}
    for event in events:
        handler = {"type": "command", "command": command(root, harness, event, approved_sha256, global_lifecycle),
                   # Native hooks have a host deadline even without an explicit setting.
                   # These are transport defaults, not per-check or reviewer budgets.
                   "timeout": hook_timeout if hook_timeout is not None else (
                       2400 if event == "Stop" else 120 if global_lifecycle and event in ("UserPromptSubmit", "PreInvocation") else 45)}
        if harness == "claude" and os.name == "nt":
            handler["shell"] = "powershell"
        if harness == "codex" and event in ("SessionStart", "SubagentStart", "UserPromptSubmit", "PostToolUse"):
            handler["additionalContextLimit"] = 0  # Native Codex: no artificial spill threshold.
        handlers[event] = handler
    if harness == "antigravity":
        key = "engineering-standards"
        old = current.get(key, {})
        if not isinstance(old, dict):
            raise ValueError("Invalid managed Antigravity group")
        for event, entries in old.items():
            if not isinstance(entries, list) or any(not (owned(x) or (isinstance(x, dict) and isinstance(x.get("hooks"), list) and x["hooks"] and all(owned(y) for y in x["hooks"]))) for x in entries):
                raise ValueError("Unmanaged entries in engineering-standards group")
        current[key] = {event: ([{"matcher": "*", "hooks": [handler]}] if event in ("PreToolUse", "PostToolUse") else [handler]) for event, handler in handlers.items()}
    else:
        hooks = current.setdefault("hooks", {})
        if not isinstance(hooks, dict):
            raise ValueError("Invalid hooks object")
        for event, entries in list(hooks.items()):
            if not isinstance(entries, list):
                raise ValueError(f"Invalid hook event: {event}")
            kept = []
            for entry in entries:
                if not isinstance(entry, dict) or not isinstance(entry.get("hooks"), list):
                    kept.append(entry)
                    continue
                remaining = [item for item in entry["hooks"] if not owned(item)]
                if remaining:
                    kept.append(dict(entry, hooks=remaining))
            if kept:
                hooks[event] = kept
            else:
                hooks.pop(event, None)
        for event, handler in handlers.items():
            entry = {"hooks": [handler]}
            if event in ("PreToolUse", "PostToolUse", "PostToolUseFailure"):
                entry["matcher"] = ""
            hooks.setdefault(event, []).append(entry)
    return json.dumps(current, indent=2, ensure_ascii=False) + "\n"


def plan(root, approved_sha256=None, global_home=None, hook_timeout=None):
    changes = {}
    dirs = global_dirs(global_home) if global_home is not None else None
    for harness, relative in CONFIGS.items():
        path = root / relative if dirs is None else dirs[harness] / Path(relative).name
        path = checked_path(path, global_home if dirs is not None else root)
        if path in changes:
            raise ValueError(f"Conflicting harness hook configurations: {path}")
        existing = path.read_bytes().decode("utf-8-sig") if path.exists() else None
        changes[path] = render(root, harness, existing, approved_sha256, global_home is not None, hook_timeout)
    return changes


def verify(root, approved_sha256=None, global_home=None, hook_timeout=None):
    for path, expected in plan(root, approved_sha256, global_home, hook_timeout).items():
        if not path.is_file() or json.loads(path.read_text(encoding="utf-8-sig")) != json.loads(expected):
            raise ValueError(f"Missing or outdated hook configuration: {path.name}; run update")
