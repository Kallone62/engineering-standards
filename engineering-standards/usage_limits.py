"""Read from this computer's own session records when a full subscription window opens again.

No credential is read. Claude writes the reset time beside the error that ended a session;
Codex writes its windows into every session. Antigravity keeps no such record, so its own
`usage` command is asked; that opens no model session.
"""
from datetime import datetime
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

import hook_config
from review_session import agy_env

FULL_PERCENT = 97  # A job cut in half costs more than one that starts after the reset.
RECENT_FILES = 20


def records(path, text):
    with path.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            if text in line:
                try:
                    yield json.loads(line)
                except ValueError:
                    continue  # The session was cut off in the middle of a line.


def claude_reset(home, cwd, since):
    """The latest refusal in this project's sessions or in an independent review, which runs in its own folder.

    A refusal from before `since` is not evidence for now."""
    resets = [0]
    own = (home / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(cwd))).rglob("*.jsonl")
    for path in (*own, *(home / "projects").glob("*-engineering-review-*/*.jsonl")):
        if path.stat().st_mtime >= since:
            for row in records(path, '"error":"rate_limit"'):
                limit = row.get("quotaLimits") or {}
                if limit.get("status") == "rejected" and isinstance(limit.get("resetsAt"), (int, float)):
                    resets.append(limit["resetsAt"])
    return max(resets)


def codex_reset(home):
    """The newest measurement of the account's windows, from whichever project wrote it."""
    files = sorted((home / "sessions").glob("*/*/*/*.jsonl"), key=lambda path: path.stat().st_mtime)[-RECENT_FILES:]
    newest = ("", {})
    for path in files:
        for row in records(path, '"rate_limits"'):
            limits = (row.get("payload") or {}).get("rate_limits")
            if isinstance(limits, dict) and row.get("timestamp", "") > newest[0]:
                newest = (row["timestamp"], limits)
    windows = [value for value in (newest[1].get("primary"), newest[1].get("secondary")) if isinstance(value, dict)]
    return max((window["resets_at"] for window in windows
                if (window.get("used_percent") or 0) >= FULL_PERCENT and window.get("resets_at")), default=0)


def agy_reset():
    """When the last of the full Gemini windows opens again; an answer that cannot be read says nothing."""
    executable = shutil.which("agy")
    if not executable:
        return 0
    with tempfile.TemporaryDirectory(prefix="engineering-agy-", ignore_cleanup_errors=True) as home:
        try:
            proc = subprocess.run([executable, "usage", "--json"], cwd=home, env=agy_env(home), capture_output=True, timeout=60,
                                  check=False)
            groups = json.loads(proc.stdout.decode("utf-8"))["command"]["data"]["groups"]
            return max((datetime.fromisoformat(bucket["reset_time"]).timestamp() for group in groups for bucket in group["buckets"]
                        if bucket["id"].startswith("gemini") and bucket.get("reset_time")
                        and bucket.get("remaining_fraction", 0) <= 1 - FULL_PERCENT / 100), default=0)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
            return 0


def full_until(harness, cwd, since):
    """Epoch seconds until which this tool cannot work, or 0 when nothing says so."""
    homes = hook_config.global_dirs(Path.home().resolve())
    reset = (claude_reset(homes["claude"], cwd, since) if harness == "claude"
             else codex_reset(homes["codex"]) if harness == "codex" else agy_reset() if harness == "antigravity" else 0)
    return reset if reset > time.time() else 0
