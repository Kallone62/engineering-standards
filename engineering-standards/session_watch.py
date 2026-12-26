"""Run one native session, and stop it when its own transcript stops growing.

A dropped connection leaves a Claude or Codex process alive and silent, and would
otherwise use up the whole night's budget. In 14,594 steps of real engine sessions the
longest silence was 3.4 minutes. Without a transcript nothing is judged or stopped.
A finished session can also stay open, because a server it started still runs behind it.
"""
from datetime import datetime
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import threading
import time

import hook_config
import usage_limits

SILENT_SECONDS, FINISHED_SECONDS, LOOK_SECONDS, TRIES = 1800, 300, 60, 3


class ReviewRefused(subprocess.TimeoutExpired):
    """The subscription was full when a free model's work came to its review; the work itself was not judged."""


class SessionSilent(subprocess.TimeoutExpired):
    """The session stopped making progress and was closed together with its children."""


def stop_tree(process):
    if process.poll() is None:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        else:
            os.killpg(process.pid, signal.SIGKILL)
    process.wait(timeout=30)


def last_step(cwd, started):
    """When any session in this project last wrote to its transcript; None when there is none to read."""
    homes = hook_config.global_dirs(Path.home().resolve())
    files = list((homes["claude"] / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(cwd))).rglob("*.jsonl"))
    place = json.dumps(str(cwd), ensure_ascii=False)
    for moment in {datetime.fromtimestamp(started).date(), datetime.now().date()}:
        for path in (homes["codex"] / "sessions" / moment.strftime("%Y/%m/%d")).glob("*.jsonl"):
            with path.open(encoding="utf-8", errors="replace") as handle:
                if place in handle.readline():
                    files.append(path)
    return max((path.stat().st_mtime for path in files), default=None)


def booted_at():
    """When this computer started, or None where that cannot be told. After a fast start Windows still gives the older moment."""
    if os.name == "nt":
        import ctypes
        ticks = ctypes.windll.kernel32.GetTickCount64
        ticks.restype = ctypes.c_ulonglong
        return time.time() - ticks() / 1000
    return time.time() - time.clock_gettime(time.CLOCK_BOOTTIME) if hasattr(time, "CLOCK_BOOTTIME") else None


def processes():
    """Every process by its number, with who started it, when, and the ports it listens on; None when they cannot be listed."""
    if os.name != "nt":
        return None  # Elsewhere a process whose starter ended is handed to another one, so its origin is lost.
    script = ("$ports = @{}; Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | "
              "ForEach-Object { $ports[[int]$_.OwningProcess] += @([int]$_.LocalPort) }; "
              "ConvertTo-Json -Compress -Depth 3 @(Get-CimInstance Win32_Process -ErrorAction Stop | ForEach-Object { @{ "
              "pid = [int]$_.ProcessId; ppid = [int]$_.ParentProcessId; name = $_.Name; ports = @($ports[[int]$_.ProcessId] | "
              "Where-Object { $_ } | Sort-Object -Unique); "
              "created = $(if ($_.CreationDate) { ([DateTimeOffset]$_.CreationDate).ToUnixTimeMilliseconds() / 1000 }) } })")
    try:
        answer = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=60, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
        # The system's own two have no starter; any other without a time counts as new.
        return {row["pid"]: {**row, "created": row["created"] or (0 if row["pid"] in (0, 4) else time.time())}
                for row in json.loads(answer.stdout.decode("utf-8", "replace"))}
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        return None


def leftovers(since):
    """What a session that began then may have left alive now that it has ended; None when that cannot be told.

    A restart of the computer ends everything. Otherwise Windows remembers the number of the process that started another:
    whatever leads back to a program older than the session, or to this run, is not the session's. What remains leads to a
    starter that is gone, as everything of a session whose engine or CLI ended does."""
    boot = booted_at()
    if boot is not None and boot > since:
        return []
    rows = processes()
    if not rows or os.getpid() not in rows:
        return None

    def first(row):
        while True:
            starter = rows.get(row["ppid"])
            # A number is used again: a starter younger than what it started is another program.
            if starter is None or starter is row or starter["created"] > row["created"]:
                return row
            row = starter
    me, since = rows[os.getpid()], since - 60  # The clock may have been set back a little meanwhile.
    # Git Bash cuts the line between a shell and what it starts, so the rest of the command line that began this run looks alone.
    return [row for row in rows.values() if (start := first(row))["created"] >= since and start is not first(me)
            and abs(row["created"] - me["created"]) > 2]


def named(rows):
    return ", ".join(f"{row['name']} (süreç {row['pid']}" + (f", port {', '.join(map(str, row['ports']))}" if row["ports"] else "") + ")"
                     for row in rows)


def feed(stream, data):
    try:
        with stream:
            stream.write(data)
    except OSError:
        pass  # The session closed its input; its exit code tells the rest.


def run(argv, *, cwd, input, env, timeout, harness="", watch=True, finished=lambda: None):
    """Like subprocess.run, but a silent session raises SessionSilent, unless its work was already finished.

    finished() gives the moment the work passed its end check, or None."""
    options = {} if os.name == "nt" else {"start_new_session": True}
    process = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE, **options)
    started, deadline = time.time(), time.monotonic() + timeout
    threading.Thread(target=feed, args=(process.stdin, input), daemon=True).start()
    try:
        while True:
            left = deadline - time.monotonic()
            try:
                code = process.wait(timeout=max(0, min(LOOK_SECONDS, left)))
                if not watch and usage_limits.full_until(harness, cwd, started):
                    raise ReviewRefused(argv, 0)
                return subprocess.CompletedProcess(argv, code)
            except ReviewRefused:
                raise
            except subprocess.TimeoutExpired:
                if left <= LOOK_SECONDS:
                    raise
            step = last_step(cwd, started) if watch else None
            silence = 0 if step is None else time.time() - max(step, started)
            # Only a session seen writing can be called silent this early; Antigravity keeps no transcript here.
            if silence >= FINISHED_SECONDS and step > started and (passed := finished()) and time.time() - passed >= FINISHED_SECONDS:
                return subprocess.CompletedProcess(argv, 0)
            if silence >= SILENT_SECONDS:
                raise SessionSilent(argv, SILENT_SECONDS)
    finally:
        stop_tree(process)


def persist(attempt, silent=lambda: None):
    """Start a silent session again; a third silence in a row is not a passing fault."""
    for left in reversed(range(TRIES)):
        try:
            return attempt()
        except SessionSilent:
            silent()
            print(f"Oturum {SILENT_SECONDS // 60} dakika ilerlemedi ve kapatıldı.", "Yeniden başlıyor." if left else "", flush=True)
            if not left:
                raise
