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

    def __init__(self, cmd, timeout, step=None):
        super().__init__(cmd, timeout)
        self.step = step  # When it last wrote.


def stop_tree(process):
    if process.poll() is None:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        else:
            os.killpg(process.pid, signal.SIGKILL)
    process.wait(timeout=30)


def began_since(path, started):
    """Whether a Codex transcript may be newer than this moment; its file keeps the time the session began."""
    try:
        return path.stat().st_mtime >= started - 5
    except OSError:
        return True


# Codex opens every line with its moment; inside a line's own texts the quotation marks are escaped, so nothing else looks like it.
MOMENT, BLOCK = re.compile(rb'(?:^|\n)\{"timestamp":"([^"]{20,40})"'), 1 << 20


def last_moment(path):
    """The moment of the last line in a Codex transcript. The file's own time is no sign: Codex leaves it at the session's start."""
    with path.open("rb") as handle:
        end, after = handle.seek(0, os.SEEK_END), b""
        while end > 0:
            start = max(0, end - BLOCK)
            handle.seek(start)
            block = handle.read(end - start)
            if found := MOMENT.findall(block + after):
                return datetime.fromisoformat(found[-1].decode().replace("Z", "+00:00")).timestamp()
            end, after = start, block[:80]
    raise ValueError("No moment in the transcript")


def last_step(cwd, started, harness=""):
    """When any session in this project last wrote to its transcript; None when there is none to read.

    A Codex transcript that cannot be read is passed over, unless it may belong to the session that runs: begun since then, and
    not under Claude. Then nothing is judged."""
    homes = hook_config.global_dirs(Path.home().resolve())
    steps = []
    for path in (homes["claude"] / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(cwd))).rglob("*.jsonl"):
        try:
            steps.append(path.stat().st_mtime)
        except OSError:
            pass  # It has gone since it was listed.
    place = json.dumps(str(cwd), ensure_ascii=False)
    for moment in {datetime.fromtimestamp(started).date(), datetime.now().date()}:
        for path in (homes["codex"] / "sessions" / moment.strftime("%Y/%m/%d")).glob("*.jsonl"):
            try:
                with path.open(encoding="utf-8", errors="replace") as handle:
                    own = place in handle.readline()
                if own:
                    steps.append(last_moment(path))
            except (OSError, ValueError):
                if harness != "claude" and began_since(path, started):
                    return None
    return max(steps, default=None)


def started_marks(kernel):
    """Two signs of this start of Windows that setting the clock does not change: how many starts there were, and when
    the System process was born. After a fast start the second one stays, because Windows itself was only asleep."""
    import ctypes
    from ctypes import wintypes
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management\PrefetchParameters") as key:
            count = winreg.QueryValueEx(key, "BootId")[0]
    except OSError:
        return None
    kernel.OpenProcess.restype = wintypes.HANDLE
    if not (system := wintypes.HANDLE(kernel.OpenProcess(0x1000, False, 4))):  # Limited query; its number is always 4.
        return None
    times = [wintypes.FILETIME() for _ in range(4)]
    read = kernel.GetProcessTimes(system, *map(ctypes.byref, times))
    kernel.CloseHandle(system)
    return [count, (times[0].dwHighDateTime << 32) + times[0].dwLowDateTime] if read else None


def moment():
    """Now by the clock, by the running time of the computer and by this start of it, with the processes alive."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32")
        kernel.GetTickCount64.restype = ctypes.c_ulonglong
        numbers, size = (wintypes.DWORD * 65536)(), wintypes.DWORD()
        listed = kernel.K32EnumProcesses(numbers, ctypes.sizeof(numbers), ctypes.byref(size))
        return {"an": time.time(), "calisma": kernel.GetTickCount64() / 1000, "acilis": started_marks(kernel),
                "surecler": numbers[:size.value // ctypes.sizeof(wintypes.DWORD)] if listed else []}
    start = Path("/proc/sys/kernel/random/boot_id")
    return {"an": time.time(), "calisma": time.clock_gettime(time.CLOCK_BOOTTIME) if hasattr(time, "CLOCK_BOOTTIME") else None,
            "acilis": [start.read_text().strip()] * 2 if start.is_file() else None, "surecler": []}


def restarted(then, now):
    """Only what cannot come from a clock that was set: a shorter running time, or both signs of another start."""
    return now["calisma"] < then["calisma"] or bool(then["acilis"] and now["acilis"]
                                                   and all(old != new for old, new in zip(then["acilis"], now["acilis"])))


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


def leftovers(then):
    """What a session that began at that moment() may have left alive now that it has ended; None when that cannot be told.

    A restart of the computer ends everything. Otherwise Windows remembers the number of the process that started another:
    whatever leads back to a program older than the session, or to this run, is not the session's. What remains leads to a
    starter that is gone, as everything of a session whose engine or CLI ended does."""
    now = moment()
    if None in (then.get("calisma"), now["calisma"]):
        return None
    if restarted(then, now):
        return []
    # A clock that was set meanwhile makes young processes look old and old ones young.
    if abs((now["an"] - now["calisma"]) - (then["an"] - then["calisma"])) > 60:
        return None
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
    me, alive = rows[os.getpid()], set(then["surecler"])

    def older(row):
        return row["pid"] in alive and row["created"] <= then["an"]
    # Git Bash cuts the line between a shell and what it starts, so the rest of the command line that began this run looks alone.
    return [row for row in rows.values() if not older(start := first(row)) and start is not first(me)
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
            step = last_step(cwd, started, harness) if watch else None
            silence = 0 if step is None else time.time() - max(step, started)
            # Only a session seen writing can be called silent this early; Antigravity keeps no transcript here.
            if silence >= FINISHED_SECONDS and step > started and (passed := finished()) and time.time() - passed >= FINISHED_SECONDS:
                return subprocess.CompletedProcess(argv, 0)
            if silence >= SILENT_SECONDS:
                raise SessionSilent(argv, SILENT_SECONDS, max(step, started))
    finally:
        stop_tree(process)


def persist(attempt, silent=lambda closed: None):
    """Start a silent session again; a third silence in a row is not a passing fault."""
    for left in reversed(range(TRIES)):
        try:
            return attempt()
        except SessionSilent as closed:
            silent(closed)
            print(f"Oturum {SILENT_SECONDS // 60} dakika ilerlemedi ve kapatıldı.", "Yeniden başlıyor." if left else "", flush=True)
            if not left:
                raise
