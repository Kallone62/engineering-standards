#!/usr/bin/env python3
"""Hand one self-contained coding task to the first free model lane that answers.

A closed or silent lane rests for a while and the next one is tried. Every
attempt works in its own Git worktree, so a half-finished attempt never
reaches the project. The caller reviews the result before integrating it.
"""
import argparse
import json
import os
from pathlib import Path
import queue
import secrets
import shutil
import subprocess
import sys
import threading
import time
from urllib.request import ProxyHandler, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assurance
import goal
from lifecycle import storage as life
from lifecycle.review_evidence import linked
from session_watch import stop_tree

ROOT = Path(__file__).resolve().parent.parent
LANES = Path(__file__).resolve().with_name("worker_lanes.json")
LIMITS = ("first_step_seconds", "silent_seconds", "idle_seconds", "rest_seconds", "longest_rest_seconds")
IDLE_SECONDS = 1800  # For a lane file from before this limit.
UNFINISHED = ("new", "running", "waiting")
# Windows passes the task on a command line of at most 32767 characters.
TASK_LIMIT = 24000
FCC_ENV = Path.home() / ".fcc" / ".env"
FCC_START_SECONDS = 45
ZEN_KEY = "OPENCODE_API_KEY"
OPENCODE_CONFIG = Path.home() / ".config" / "opencode" / "opencode.jsonc"
OPENCODE_DENIED = {("external_directory", "*"), ("shell", "*"), ("execute", "*"), ("read", "*.env")}
ANTIGRAVITY_SETTINGS = {"permissions": {"deny": [
    "read_file(.env)", "read_file(ayarlar.yerel.json)", "command(*)", "unsandboxed(*)",
    "mcp(*)", "read_url(*)", "execute_url(*)"]}}
RULES = f"""Sen tek bir görevi yapan görev ajanısın. Yalnız bulunduğun klasördeki dosyaları oku ve değiştir; komut çalıştırma, klasör dışına çıkma. Testleri görevi veren çalıştıracak. Test dosyalarını görev açıkça istemedikçe değiştirme. Görevin niyetini anla ve verilen kararlar içinde ona en iyi hizmet eden yolu seç; daha iyi bir yol bir kararı değiştirecekse kararı uygula, önerini yaz. Olgu veya ürün kararı uydurma; eksik olanı yaz. {goal.goal_roles.FACTS}Sonradan kolayca değişecek küçük bir ayrıntıda veya dosyalar görevden sapmayı zorunlu kılınca temkinli seçeneği al, sürdür ve bunu nedeniyle yaz. Bitince yaptığını ve emin olmadığın yeri kısaca yaz.

GÖREV
"""


def read_lanes(path):
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    limits, lanes = config.get("limits"), config.get("lanes")
    if isinstance(limits, dict):  # A limit that an older version knew does not stop the lanes.
        limits = {name: value for name, value in {"idle_seconds": IDLE_SECONDS, **limits}.items() if name in LIMITS}
    if (not isinstance(limits, dict) or set(limits) != set(LIMITS)
            or any(type(value) is not int or value <= 0 for value in limits.values())):
        raise ValueError("Invalid lane limits")
    if not isinstance(lanes, list) or not lanes:
        raise ValueError("At least one lane is required")
    for lane in lanes:
        if (not isinstance(lane, dict) or set(lane) - {"not"} != {"id", "adapter", "model"}
                or any(not isinstance(value, str) or not value for value in lane.values())
                or lane["adapter"] not in ("fcc", "zen", "antigravity")):
            raise ValueError("Invalid lane")
        # The same catalogues list paid models. A typo must not spend money.
        model = lane["model"]
        if ((lane["adapter"] == "zen" and not (model.startswith("opencode/") and model.endswith("-free")))
                or (lane["adapter"] == "fcc" and not model.startswith("nvidia_nim/")
                    and not (model.startswith("open_router/") and model.endswith(":free")))):
            raise ValueError("Lane is not a known free model: " + lane["id"])
    if len({lane["id"] for lane in lanes}) != len(lanes):
        raise ValueError("Duplicate lane")
    return limits, lanes


def zen_key():
    if os.environ.get(ZEN_KEY):
        return os.environ[ZEN_KEY]
    if FCC_ENV.is_file():
        for line in FCC_ENV.read_text(encoding="utf-8").splitlines():
            if line.startswith(ZEN_KEY + "="):
                value = line.split("=", 1)[1].strip()
                try:  # FCC stores a quoted JSON list of keys.
                    value = json.loads(value)
                    value = json.loads(value) if isinstance(value, str) and value.startswith("[") else value
                except ValueError:
                    pass
                value = value[0] if isinstance(value, list) and value else value
                if isinstance(value, str) and value:
                    return value
    raise ValueError("OpenCode Zen key not found")


def check_opencode_limits():
    """Free workers must not start unless the owner's OpenCode limits are in place."""
    text = OPENCODE_CONFIG.read_text(encoding="utf-8") if OPENCODE_CONFIG.is_file() else "{}"
    config = json.loads("\n".join(line for line in text.splitlines() if not line.lstrip().startswith("//")))
    denied = {(rule.get("action"), rule.get("resource")) for rule in config.get("permissions", [])
              if rule.get("effect") == "deny"}
    allowed = any(rule.get("effect") != "deny" for rule in config.get("permissions", []))
    if allowed or not OPENCODE_DENIED <= denied:
        raise ValueError("OpenCode limits missing in " + str(OPENCODE_CONFIG))


def executable(name, *folders):
    found = shutil.which(name) or shutil.which(name, path=os.pathsep.join(map(str, folders)))
    if not found:
        raise ValueError("Worker CLI not found: " + name)
    return found


def fcc_ready():
    address = "http://127.0.0.1:%d/health" % int(os.environ.get("PORT", 8082))
    try:
        with build_opener(ProxyHandler({})).open(address, timeout=3) as response:
            return json.load(response).get("status") == "healthy"
    except (OSError, ValueError, AttributeError):
        return False


def ensure_fcc(folder, env):
    """Start the local FCC gateway when a lane needs it and nobody has it open."""
    with assurance.file_lock(folder / "fcc.lock", wait=True):
        if fcc_ready():
            return
        # Only this computer may reach a gateway that holds the owner's keys.
        env = {**env, "HOST": "127.0.0.1", "FCC_OPEN_BROWSER": "false"}
        options = ({"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
                   if os.name == "nt" else {"start_new_session": True})
        with (folder / "fcc.log").open("ab") as log:
            server = subprocess.Popen([executable("fcc-server", Path.home() / ".local" / "bin")], cwd=Path.home(),
                                      env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log, **options)
        deadline = time.monotonic() + FCC_START_SECONDS
        while time.monotonic() < deadline and server.poll() is None:
            if fcc_ready():
                return
            time.sleep(.5)
        stop_tree(server)
        raise ValueError("FCC could not be started; see " + str(folder / "fcc.log"))


def launch(lane, prompt, scratch):
    """Return the fixed command and environment of one lane."""
    env = {key: value for key, value in os.environ.items() if key != goal.ENV}
    opencode = Path.home() / ".opencode" / "bin"
    if lane["adapter"] == "antigravity":
        settings = scratch / "antigravity.json"
        settings.write_text(json.dumps(ANTIGRAVITY_SETTINGS), encoding="utf-8")
        local = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "agy" / "bin"
        return [executable("agy", local), "-p", prompt, "--model", lane["model"], "--mode", "accept-edits",
                "--sandbox", "--new-project", "--no-server", "--settings", str(settings),
                "--output-format", "stream-json"], env
    check_opencode_limits()
    env["PATH"] = env.get("PATH", "") + os.pathsep + str(opencode)
    if lane["adapter"] == "zen":
        env[ZEN_KEY] = zen_key()
        # Without a private server a stopped client would leave the session writing.
        return [executable("opencode", opencode), "run", "--standalone", "--format", "json",
                "-m", lane["model"], prompt], env
    ensure_fcc(scratch.parent, env)
    return [executable("fcc-opencode", Path.home() / ".local" / "bin"), "run", "--format", "json",
            "-m", "free-claude-code/" + lane["model"], prompt], env


def read_event(line):
    """Classify one output line as progress, done, denied, error or nothing."""
    try:
        event = json.loads(line)
    except ValueError:
        return None, ""
    if not isinstance(event, dict):
        return None, ""
    kind = event.get("type")
    if kind == "error":
        error = event.get("error")
        return "error", str(error.get("message", error) if isinstance(error, dict) else error)
    if kind == "text":
        return "progress", str(event.get("part", {}).get("text", ""))
    if kind == "step_finish":
        return ("done" if event.get("part", {}).get("reason") == "stop" else "progress"), ""
    if kind == "tool_use":
        return "progress", ""
    if event.get("event") == "step_update":
        step = event.get("step_update", {})
        return ("progress" if step.get("step_type") in ("agent_response", "tool") else None), ""
    if event.get("event") == "result":
        result = event.get("result", {})
        if result.get("denied_actions"):
            return "denied", "İzin verilmeyen işlem istendi"
        if result.get("status") != "SUCCESS":
            return "error", str(result.get("error") or result.get("status"))
        return "done", str(result.get("response", ""))
    return None, ""


def long_path(path):
    """The full path in the form in which Windows also opens names beyond its usual length."""
    path = os.path.abspath(path)
    if os.name != "nt" or path.startswith("\\\\?\\"):
        return path
    return "\\\\?\\UNC" + path[1:] if path.startswith("\\\\") else "\\\\?\\" + path


def last_change(tree):
    """When a file or folder in the working copy last changed, or None when the copy cannot be read.

    Only the names and times are read, and nothing behind a link."""
    def moment(seen):
        # A date in the future would look like a fresh change for ever; a few seconds are only an uneven clock.
        return seen.st_mtime if seen.st_mtime <= time.time() + 5 else 0

    root = long_path(tree)
    try:
        os.scandir(root).close()
        newest = moment(os.lstat(root))
    except OSError:
        return None
    for place, folders, files in os.walk(root):
        inside = set()
        for name in (*folders, *files):
            try:
                seen = os.lstat(os.path.join(place, name))
            except OSError:
                continue  # The lane removed it meanwhile; its folder carries the time.
            if not linked(seen):
                inside.add(name)
            newest = max(newest, moment(seen))
        folders[:] = [name for name in folders if name in inside]
    return newest


def attempt(argv, env, cwd, log, limits, left=float("inf")):
    """Run one lane. Return (outcome, message); only 'done' means it finished.

    A lane that keeps working is never cut, except when the caller's own time, `left` seconds, is over.
    Work is a changed file: a lane that only talks is closed after `idle_seconds`. A lane that said it is
    done only has to exit; until then nothing but silence throws its work away."""
    options = {} if os.name == "nt" else {"start_new_session": True}
    process = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, **options)
    lines = queue.Queue()

    def pump():
        for raw in process.stdout:
            lines.put(raw)
        lines.put(None)

    threading.Thread(target=pump, daemon=True).start()
    started = latest = time.monotonic()
    began, look = time.time(), started + limits["idle_seconds"]
    working, outcome, message = False, None, ""
    try:
        with log.open("ab") as record:
            while True:
                now = time.monotonic()
                ended = outcome == "done"
                if not ended and now - started >= left:  # Looked at on every line: a lane that never pauses is cut too.
                    return "too_long", "Görevi verenin süresi doldu"
                if not ended and now >= look:  # The copy is read again only when its last known change is old enough.
                    changed = last_change(cwd)
                    # A copy that cannot be read says nothing about the lane; it is looked at again later.
                    idle = 0 if changed is None else time.time() - max(began, changed)
                    if idle >= limits["idle_seconds"]:
                        return "idle", "Hat konuştu ama %d saniyedir hiçbir dosyayı değiştirmedi" % limits["idle_seconds"]
                    look = now + limits["idle_seconds"] - idle
                silent = latest + limits["silent_seconds" if working else "first_step_seconds"]
                if ended and now >= silent:  # Lines that mean nothing must not keep it open; a changed file does.
                    changed = last_change(cwd) if now - started < left else None
                    age = limits["silent_seconds"] if changed is None else max(0, time.time() - changed)
                    if age < limits["silent_seconds"]:
                        latest = now - age
                        continue
                    return "closed", "Hat ilerlemedi"
                due = silent if ended else min(silent, look, started + left)
                try:
                    raw = lines.get(timeout=max(0.01, due - now))
                except queue.Empty:
                    if ended or time.monotonic() < silent:
                        continue
                    return "closed", "Hat ilerlemedi" if working else "Hat ilk adımı atmadı"
                if raw is None:
                    break
                record.write(raw)
                kind, text = read_event(raw.decode("utf-8", "replace"))
                if kind is None:
                    continue
                if not (ended and kind == "done"):  # Saying again that it is done is no progress.
                    latest = time.monotonic()
                message = text or message
                if kind in ("error", "denied"):
                    return ("closed" if kind == "error" else "denied"), message
                working = True
                outcome = "done" if kind == "done" else None
        code = process.wait(timeout=30)
        if outcome == "done" and code == 0:
            return "done", message
        return "closed", message or "CLI çıkış kodu %d" % code
    finally:
        stop_tree(process)
        process.stdout.close()


def git(repo, *args):
    # A project's own checkout hooks must not run for a temporary worktree.
    result = subprocess.run(["git", "-c", "core.hooksPath=" + os.devnull, "-c", "core.longpaths=true", "-C", str(repo), *args],
                            capture_output=True, check=False)
    if result.returncode:
        raise ValueError("git %s failed: %s" % (args[0], result.stderr.decode("utf-8", "replace").strip()))
    return result.stdout.decode("utf-8", "replace")


def state_dir(root):
    folder = life.state_dir(root) / "workers"
    folder.mkdir(exist_ok=True)
    return folder


def lane_state(folder, change=None):
    path = folder / "lanes.json"
    with assurance.file_lock(folder / "lanes.lock", wait=True):
        state = life.load(path) if path.exists() else {}
        if change:
            change(state)
            life.save(path, state)
    return state


def rest(folder, lane, limits, reason):
    def change(state):
        failures = state.get(lane, {}).get("failures", 0) + 1
        pause = min(limits["rest_seconds"] * 2 ** min(failures - 1, 10), limits["longest_rest_seconds"])
        state[lane] = {"failures": failures, "until": time.time() + pause, "reason": reason[:300]}
    lane_state(folder, change)


def discard(repo, tree, branch):
    """Remove only the worktree and branch this controller created."""
    if tree.exists():
        git(repo, "worktree", "remove", "--force", str(tree))
    git(repo, "worktree", "prune")
    if git(repo, "branch", "--list", branch).strip():
        git(repo, "branch", "-D", branch)


def work(folder, record, limits, lanes):
    """Try the resting-aware lane order until one attempt finishes."""
    repo, run = Path(record["repo"]), folder / record["id"]
    path = run / "run.json"
    for old in record["attempts"]:
        if old["outcome"] == "running":  # The computer or controller stopped here.
            discard(repo, run / old["tree"], old["branch"])
            old["outcome"] = "interrupted"
    record["status"] = "running"
    life.save(path, record)
    # A model that got stuck on this task is not tried again; the orchestrator decides. Running out of
    # the caller's time says nothing about the model.
    stuck = {old["lane"] for old in record["attempts"] if old["outcome"] in ("denied", "idle")}
    for lane in lanes:
        if lane["id"] in stuck | set(record["skip"]) or lane_state(folder).get(lane["id"], {}).get("until", 0) > time.time():
            continue
        # A caller with its own deadline gives the time after which no lane may work.
        left = limits.get("stop_at", float("inf")) - time.time()
        if left <= 0:
            break
        number = len(record["attempts"]) + 1
        branch = "worker/%s-%d" % (record["id"], number)
        tree = run / str(number)
        row = {"lane": lane["id"], "model": lane["model"], "branch": branch, "tree": str(number),
               "outcome": "running", "started": time.time()}
        record["attempts"].append(row)
        life.save(path, record)
        print("Deneniyor:", lane["id"], file=sys.stderr, flush=True)
        try:
            # Only now is it known which model works, so its own note is added here.
            note = "\n\n" + lane["not"] if lane.get("not") else ""
            argv, env = launch(lane, RULES + record["task"] + note, run)
            git(repo, "-c", "core.autocrlf=false", "worktree", "add", "--quiet", "-b", branch, str(tree), record["base"])
            outcome, message = attempt(argv, env, tree, run / (str(number) + ".log"), limits, left)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            outcome, message = "closed", str(exc)
        changed = [item[3:] for item in git(tree, "status", "--porcelain", "-z", "-uall", "--no-renames").split("\0")
                   if item] if tree.exists() else []
        row.update(outcome=outcome, message=message[-4000:], seconds=round(time.time() - row["started"]))
        if outcome == "done":
            lane_state(folder, lambda state: state.pop(lane["id"], None))
            record.update(status="review" if changed else "no_changes", lane=lane["id"], model=lane["model"],
                          worktree=str(tree), branch=branch, changed=changed, report=message[-4000:])
            life.save(path, record)
            return record
        if outcome == "closed":
            rest(folder, lane["id"], limits, message)
        else:
            stuck.add(lane["id"])
        discard(repo, tree, branch)
        life.save(path, record)
        print("Geçildi:", lane["id"], "-", message[:160].replace("\n", " "), file=sys.stderr, flush=True)
    waiting = [row["until"] for name, row in lane_state(folder).items()
               if name in {lane["id"] for lane in lanes} - set(record["skip"]) - stuck]
    record.update(status="waiting" if waiting else "stuck", retry_at=min(waiting) if waiting else None)
    life.save(path, record)
    return record


def pause_until(moment):
    time.sleep(max(1, moment - time.time()))


def read_task(path, repo):
    """The text goes to outside providers, so never accept an arbitrary local file."""
    if path.suffix.lower() != ".md":
        raise ValueError("The task must be a Markdown file inside the project")
    return life.read_cli_input(path, repo, external=False).decode("utf-8-sig")


def work_until_open(folder, record, limits, lanes):
    """Sleep through closed lanes instead of asking someone to come back."""
    while True:
        record = work(folder, record, limits, lanes)
        if record["status"] != "waiting":
            return record
        print("Hatlar kapalı, bekleniyor:", time.strftime("%H:%M", time.localtime(record["retry_at"])),
              file=sys.stderr, flush=True)
        pause_until(record["retry_at"])


def start(root, repo, task, skip, limits, lanes, *, step=work_until_open, base=None, run=None):
    """Begin a task, or continue the caller's own `run` when it was cut off."""
    if not task.strip() or len(RULES + task) > TASK_LIMIT:
        raise ValueError("Task must contain 1-%d characters; put long context in project files" % (TASK_LIMIT - len(RULES)))
    unknown = set(skip) - {lane["id"] for lane in lanes}
    if unknown:
        raise ValueError("Unknown lane: " + ", ".join(sorted(unknown)))
    repo = Path(git(repo, "rev-parse", "--show-toplevel").strip()).resolve()
    if base is None and git(repo, "status", "--porcelain", "-uno").strip():
        raise ValueError("Commit the current changes first; a worker only sees committed files")
    folder = state_dir(root)
    record = {"id": run or time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(3), "repo": str(repo), "task": task,
              "base": base or git(repo, "rev-parse", "HEAD").strip(), "skip": sorted(skip), "attempts": [],
              "status": "new"}
    path = folder / record["id"] / "run.json"
    path.parent.mkdir(exist_ok=run is not None)
    with assurance.file_lock(path.with_name("run.lock")):
        if path.exists():
            record = life.load(path)
        return step(folder, record, limits, lanes) if record["status"] in UNFINISHED else record


def resume(root, limits, lanes, *, step=work_until_open):
    """Continue every task cut off by a shutdown or left without an open lane."""
    folder, results = state_dir(root), []
    for path in sorted(folder.glob("*/run.json")):
        if life.load(path)["status"] not in UNFINISHED:
            continue
        try:
            with assurance.file_lock(path.with_name("run.lock")):
                record = life.load(path)
                if record["status"] in UNFINISHED:
                    results.append(step(folder, record, limits, lanes))
        except (PermissionError, BlockingIOError):
            continue  # Another controller is still working on it.
    return results


def close(root, run):
    """Drop a reviewed task's worktree and branch after the caller integrated or rejected it."""
    folder = state_dir(root)
    if run not in {path.parent.name for path in folder.glob("*/run.json")}:
        raise ValueError("Unknown worker task")
    with assurance.file_lock(folder / run / "run.lock"):
        record = life.load(folder / run / "run.json")
        for row in record["attempts"]:
            discard(Path(record["repo"]), folder / run / row["tree"], row["branch"])
        record["status"] = "closed"
        life.save(folder / run / "run.json", record)
    return record


def main():
    goal.configure_cli_output()
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    run = sub.add_parser("run", help="Görevi sıradaki açık hatta yaptır")
    run.add_argument("--task-file", type=Path, required=True)
    run.add_argument("--skip", action="append", default=[], help="Bu görevde kullanılmayacak hat")
    again = sub.add_parser("resume", help="Yarım kalan ve hat bekleyen görevleri sürdür")
    for command in (run, again):
        command.add_argument("--no-wait", action="store_true", help="Bütün hatlar kapalıysa bekleme, geri dön")
    sub.add_parser("status", help="Hatların ve görevlerin durumu")
    sub.add_parser("close", help="İncelenen görevin geçici çalışma kopyasını kaldır").add_argument("run")
    args = parser.parse_args()
    try:
        limits, lanes = read_lanes(LANES)
        step = work if getattr(args, "no_wait", False) else work_until_open
        if args.action == "run":
            repo = Path(git(Path.cwd(), "rev-parse", "--show-toplevel").strip()).resolve()
            result = start(ROOT, repo, read_task(args.task_file, repo), args.skip, limits, lanes, step=step)
        elif args.action == "resume":
            result = resume(ROOT, limits, lanes, step=step)
        elif args.action == "close":
            result = close(ROOT, args.run)["status"]
        else:
            folder = state_dir(ROOT)
            resting = {name: row for name, row in lane_state(folder).items() if row["until"] > time.time()}
            tasks = [life.load(path) for path in sorted(folder.glob("*/run.json"))]
            result = {"lanes": [lane["id"] for lane in lanes], "resting": resting,
                      "tasks": [{key: task.get(key) for key in ("id", "repo", "status", "lane", "worktree")}
                                for task in tasks if task["status"] != "closed"]}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 3 if isinstance(result, dict) and result.get("status") in ("waiting", "stuck") else 0
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        print("Hata:", exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
