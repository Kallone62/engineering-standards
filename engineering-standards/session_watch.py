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
