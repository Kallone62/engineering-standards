#!/usr/bin/env python3
"""Owner-started, cross-harness goal runner using the existing lifecycle gate.

Fresh CLI turns, one project at a time. The host's actual hook receipt, not
CLI exit zero or an agent claim, determines progress and completion.
"""
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import sys
import time

import assurance
import lifecycle as life
from lifecycle.models import GOAL_ATTEMPT_ENV, GOAL_SESSION_SCOPE
from lifecycle.review_evidence import goal_base
from hook_runtime import render_context, verify_runtime_module

for module in ("review_findings", "goal_roles", "goal_worker", "clean_session", "session_watch", "recall_relay", "write_guard", "friction", "project_versions", "project_map"):
    verify_runtime_module(Path(__file__).resolve().parent, module)
import friction, goal_roles, goal_worker, recall_relay, session_watch
from clean_session import require_trusts, session_options
from goal_roles import GOAL_INSTRUCTIONS, JOB_INSTRUCTIONS
from review_findings import evaluate_receipt, obstacle_key, open_findings, persistent, turn_history

ENV = GOAL_ATTEMPT_ENV
HARNESSES = {"codex": "codex", "claude": "claude", "antigravity": "agy"}
STALL_LIMIT, HISTORY_LIMIT = 3, 12
TERMINAL = {"completed", "abandoned"}

def json_hash(value):
    return life.sha(json.dumps(value, sort_keys=True, ensure_ascii=True).encode())


def state_path(root, repo):
    return life.state_dir(root) / ("goal-" + life.sha(os.fsencode(str(repo))) + ".json")


def spec(value):
    if not isinstance(value, dict) or set(value) != {"objective", "constraints", "acceptance_criteria"}:
        raise ValueError("Goal requires objective, constraints and acceptance_criteria")
    objective, constraints = value["objective"], value["constraints"]
    if not isinstance(objective, str) or not objective.strip():
        raise ValueError("Invalid goal objective")
    if not isinstance(constraints, list) or any(not isinstance(x, str) or not x.strip() for x in constraints):
        raise ValueError("Invalid goal constraints")
    if not assurance.acceptance_criteria(value["acceptance_criteria"]):
        raise ValueError("At least one explicit goal acceptance criterion is required")
    return value


def read_definition(path, repo):
    """Read the exact owner-selected external regular file at its observed size."""
    canonical = path.resolve(strict=True)
    if path.is_symlink() or canonical.is_relative_to(repo):
        raise ValueError("Goal definition must be an external regular file")
    expected = canonical.lstat()
    if not stat.S_ISREG(expected.st_mode):
        raise ValueError("Goal definition must be a regular file")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(canonical, flags), "rb") as handle:
        if not os.path.samestat(expected, os.fstat(handle.fileno())):
            raise ValueError("Goal definition changed while opening")
        data = handle.read(expected.st_size + 1)
    if len(data) != expected.st_size:
        raise ValueError("Goal definition changed while reading")
    return spec(json.loads(data.decode("utf-8-sig")))


def load(root, repo):
    state = life.load(state_path(root, repo))
    if (state.get("schema") != 1 or state.get("project") != str(repo)
            or not re.fullmatch(r"[0-9a-f]{64}", state.get("goal_id", ""))
            or json_hash(spec(state["spec"])) != state.get("spec_sha256")):
        raise ValueError("Invalid goal state")
    return state


def store(root, repo, state):
    life.save(state_path(root, repo), state)


def approval(root, repo):
    policy = life.policy(root, repo)
    if not policy or not policy["checks_sha256"]:
        raise ValueError("Enable lifecycle and approve project checks before starting a goal")
    cfg = assurance.settings(repo, policy["checks_sha256"])
    if not cfg["reviewer"] or not cfg["decision_records"]:
        raise ValueError("Goal requires approved independent reviewer and decision records")
    from hook_runtime import documents, configured_checks, read_text, lifecycle_package_hashes
    documents(root)
    runtime = root / "engineering"
    manifest = json.loads(read_text(runtime / "manifest.json"))
    for filename, key in (("goal.py", "goal_sha256"), ("lifecycle.py", "lifecycle_sha256"),
                          ("assurance.py", "assurance_sha256"), ("observations.py", "observation_sha256"),
                          ("hook_runtime.py", "hook_sha256")):
        if life.sha(read_text(runtime / filename).encode("utf-8")) != manifest.get(key):
            raise ValueError("Installed goal/lifecycle runtime integrity failure: " + filename)
    if lifecycle_package_hashes(runtime) != manifest.get("lifecycle_package_sha256"):
        raise ValueError("Installed lifecycle package integrity failure")
    if not configured_checks(repo, policy["checks_sha256"]):
        raise ValueError("Goal requires approved technical checks")
    return policy["checks_sha256"]


def lock(root, repo):
    return assurance.file_lock(state_path(root, repo).with_suffix(".lock"))


def check_controller_entry():
    if os.environ.get(ENV):
        raise ValueError("An active managed goal cannot start another Goal Engine controller")


def configure_cli_output():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")


def marker(attempt):
    return "ENGINEERING GOAL ATTEMPT " + attempt + "\n"


def bound_turn(root, repo, harness, prompt):
    """Derive the receipt identity and search terms from the same authorized snapshot."""
    attempt = os.environ.get(ENV, "").removeprefix(GOAL_SESSION_SCOPE)
    if not attempt or not isinstance(prompt, str):
        return None
    # Accept transport newline normalization, not changes to the authorized content.
    prompt = prompt.replace("\r\n", "\n").rstrip("\n")
    legacy = prompt.startswith(marker(attempt))
    if not legacy and not prompt.startswith((GOAL_INSTRUCTIONS, JOB_INSTRUCTIONS)):
        return None
    state = load(root, repo)
    if (state.get("status") != "running" or state.get("attempt") != attempt
            or state.get("harness") != harness
            or state["approved_sha256"] != approval(root, repo)):
        raise ValueError("Goal start does not match its owner-authorized execution")
    # Old controllers wrote no format field. Only their exact in-flight prompt
    # can use the former layout. New launches use format 3; format 2 remains readable.
    if (legacy and "prompt_format" in state) or prompt != prompt_for(state, legacy=legacy).replace("\r\n", "\n").rstrip("\n"):
        return None
    identity = {"goal_id": state["goal_id"], "attempt": attempt, "spec_sha256": state["spec_sha256"]}
    return identity, recall_query(state)


def binding(root, repo, harness, prompt):
    """Return just the receipt identity for callers that do not need memory search."""
    matched = bound_turn(root, repo, harness, prompt)
    return matched[0] if matched else None


def review_request(root, repo, binding_value, *, turn=None):
    """The goal as its reviewer sees it at the end of a turn; without one, as whoever works on it does."""
    state = load(root, repo)
    if (state.get("status") != "running"
            or binding_value != {"goal_id": state["goal_id"], "attempt": state.get("attempt"),
                                 "spec_sha256": state["spec_sha256"]}
            or state["approved_sha256"] != approval(root, repo)):
        raise ValueError("Goal authority or attempt changed during execution")
    return {**binding_value, **state["spec"], "finding_protocol": 1,
            "constraints": goal_roles.constraints_for(state, reviewer=turn is not None),
            "open_findings": open_findings([*state["history"], *turn_history(turn or {})]),
            "review_base_commit": state.get("review_base_commit"), "review_snapshot": state.get("review_snapshot")}


def native_argv(harness, executable, model=None, extra=()):
    """Provider commands contain only the executable and fixed options."""
    chosen = ["--model", model] if model else []
    options = {"codex": ["exec", *chosen, *extra, "-"], "claude": ["-p", *chosen, *extra],
               "antigravity": [*chosen, "--input-format", "stream-json", "--output-format", "stream-json"]}
    return [str(executable), *options[harness]]


def native_input(harness, prompt):
    if harness == "antigravity":
        return (json.dumps({"event": "user", "message": {"content": prompt}}) + "\n").encode("utf-8")
    return prompt.encode("utf-8")


def native_path(harness, executable=None):
    found = shutil.which(executable or HARNESSES[harness])
    if (not executable and harness == "codex" and os.name == "nt" and os.environ.get("LOCALAPPDATA")
            and (not found or Path(found).suffix.lower() != ".exe")):
        base = Path(os.environ["LOCALAPPDATA"]) / "OpenAI" / "Codex" / "bin"
        installed = [p for p in base.glob("*/codex.exe") if p.is_file()]
        if installed:
            found = max(installed, key=lambda p: tuple(
                (1, int(part)) if part.isdigit() else (0, part)
                for part in re.split(r"(\d+)", p.parent.name)))
    if found is None:
        raise ValueError(f"Native CLI not found: {executable or HARNESSES[harness]}. Use --executable.")
    path = Path(found).resolve(strict=True)
    if not path.is_file() or (os.name == "nt" and path.suffix.lower() != ".exe"):
        raise ValueError("Use a native executable, not a Windows shell shim")
    return path


def prompt_for(state, *, legacy=False):
    return goal_roles.prompt_for(state, marker(state["attempt"]), legacy=legacy)


def recall_query(state):
    """Reserve room for the latest repair evidence even at the maximum goal size."""
    def excerpt(text, size):
        if len(text) <= size:
            return text
        if size <= 3:
            return text[:max(0, size)]
        left = (size - 3) // 2
        return text[:left] + " … " + text[-(size - left - 3):]

    definition = state["spec"]
    scope = "\n".join([*definition["constraints"],
                       *(f"{k}: {v}" for k, v in definition["acceptance_criteria"].items())])
    last = state["history"][-1] if state["history"] else {}
    feedback = last.get("review_feedback", {})
    # Check receipts and the independent review can identify different gaps.
    failures = "\n".join(excerpt(item, 250) for item in last.get("failures", [])[-4:])
    unmet = "\n".join(f"{key}: {last.get('goal_evidence', {}).get(key, '')}"
                      for key, status in last.get("results", {}).items() if status != "pass")
    review = feedback.get("blocking_reason") or feedback.get("findings", "")
    parts = [s for s in (excerpt(scope, 800), failures, excerpt(review, 400), excerpt(unmet, 400)) if s]
    limit = life.RECALL_CHARS - sum(len(s) + 1 for s in parts)
    query = "\n".join(s for s in [excerpt(definition["objective"], limit), *parts] if s)
    return excerpt(query, life.RECALL_CHARS).replace("\0", " ")


def receipt_locator(root, repo, binding_value):
    identity = [str(repo), binding_value["goal_id"], binding_value["attempt"]]
    return life.state_dir(root) / ("goal-attempt-" + json_hash(identity) + ".json")


def register_receipt(root, repo, binding_value, path, nonce):
    """Claim the attempt exactly once, even if duplicate start hooks run concurrently."""
    locator = receipt_locator(root, repo, binding_value)
    try:
        fd = os.open(locator, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        # Keep the first claim and permanent evidence of ambiguous delivery.
        locator.with_suffix(".ambiguous").touch()
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump({"turn": path.name, "nonce": nonce}, handle)
    return True


def matching_receipt(root, repo, state):
    expected = {"goal_id": state["goal_id"], "attempt": state["attempt"],
                "spec_sha256": state["spec_sha256"]}
    locator = receipt_locator(root, repo, expected)
    if not locator.exists():
        hint = " Codex'te /hooks ile hook güvenini yenileyin." if state.get("harness") == "codex" else ""
        raise ValueError("Missing managed lifecycle receipt; inspect native hooks and trust settings." + hint)
    claim = life.load(locator)
    if (not re.fullmatch(r"turn-[0-9a-f]{64}\.json", claim.get("turn", ""))
            or not re.fullmatch(r"[0-9a-f]{64}", claim.get("nonce", ""))):
        raise ValueError("Invalid managed lifecycle receipt locator")
    row = life.load(locator.with_name(claim["turn"]))
    if locator.with_suffix(".ambiguous").exists():
        raise ValueError("Missing or ambiguous managed lifecycle receipt; inspect duplicate native hooks")
    if locator.with_suffix(".interrupted").exists() or row.get("status") == "interrupted":
        raise ValueError("Managed lifecycle was interrupted")
    if (row.get("nonce") != claim["nonce"] or row.get("project") != str(repo)
            or row.get("goal_binding") != expected):
        raise ValueError("Managed lifecycle receipt no longer matches this turn")
    if row.get("status") not in ("verified", "unverified"):
        raise ValueError("Managed lifecycle did not close; inspect interruption or hook failure")
    return row


def signature(row):
    # A new verified version or criterion result is progress, not a fixed
    # iteration quota. Exact recurrence (including cycles) is a stall clue.
    return json_hash([row["status"], row["version"], row.get("results", {}),
                      row.get("failures", []), row.get("failed_checks", []),
                      row.get("review_context_sha256")])


def review_obstacle(row, history):
    feedback = row["review_feedback"]
    review = feedback.get("finding_review") or {}
    known = {item["id"]: item for item in open_findings([*history, *row.get("stop_rejections", [])])}
    findings = [item for item in review.get("new", []) if item.get("kind") != "question"]
    for prior in review.get("prior", []):
        if prior["status"] != "addressed" and prior["id"] in known:
            findings.append(known[prior["id"]])
    if findings:
        return sorted({obstacle_key(item["criterion"], item["lens"], item["description"])
                       for item in findings})
    if review.get("prior"):
        return None
    texts = [text for text in (feedback.get("blocking_reason"), feedback.get("findings")) if text]
    description = " ".join(" ".join(dict.fromkeys(texts)).split())
    return [("scope", "spec", description)] if description else None


def same_failure(history):
    """The last turns failed with the same output; only the duration of the tests may differ."""
    last = [[(check["check_id"], check.get("repeat_sha256")) for check in row.get("failed_checks", [])]
            for row in history[-STALL_LIMIT:]]
    return (len(last) == STALL_LIMIT and bool(last[0]) and all(digest for _, digest in last[0])
            and all(checks == last[0] for checks in last))


def tool_errors(history):
    """How often in a row the reviewer's tool gave the error of the last turn, whatever happened to the files meanwhile.

    A turn that never asked the reviewer, for a red check, says nothing about the tool and is passed over."""
    same, count = (history[-1].get("tool_error") or {}).get("same") if history else None, 0
    for row in reversed(history) if same else ():
        error = row.get("tool_error")
        if error and error["same"] != same:
            break
        count += bool(error)
        if row.get("reviewer_answered") or row["status"] != "unverified":  # In the same turn, before its error.
            break
    return count


def record(state, row):
    row["signature"] = signature(row)
    history = state["history"]
    history.append(row)
    if row["status"] == "completed":
        return "completed"
    if tool_errors(history) >= STALL_LIMIT:
        return "blocked"  # Not stalled: neither a stronger model nor another plan mends a tool.
    if row["status"] == "unverified" and row.get("failed_checks"):
        previous = history[-2] if len(history) > 1 else {}
        if (previous.get("status") == "unverified"
                and previous.get("failed_checks") == row["failed_checks"]):
            return "stalled"
        if same_failure(history):
            return "stalled"
    if row["status"] == "unverified" and row.get("review_feedback"):
        previous = history[-2] if len(history) > 1 else {}
        if (previous.get("status") == "unverified" and previous.get("review_feedback")
                and previous.get("review_context_sha256") == row.get("review_context_sha256")):
            obstacle = review_obstacle(row, history[:-1])
            addressed = (row["review_feedback"].get("finding_review") or {}).get("prior", [])
            previous_obstacle = review_obstacle(previous, history[:-2])
            known = {item["id"]: item for item in open_findings(history[:-1])}
            unresolved = [known[prior["id"]] for prior in addressed
                          if prior["status"] == "not_addressed" and prior["id"] in known]
            repeated = any(obstacle_key(item["criterion"], item["lens"], item["description"])
                           in (previous_obstacle or []) for item in unresolved)
            if (obstacle and (repeated or obstacle == previous_obstacle)
                    and not any(item["status"] == "addressed" for item in addressed)):
                return "stalled"
    if persistent(history, STALL_LIMIT) or sum(h["signature"] == row["signature"] for h in history[-HISTORY_LIMIT:]) >= STALL_LIMIT:
        return "stalled"
    return "running"


def pause_path(root, repo):
    return state_path(root, repo).with_suffix(".pause")


def pause_requested(root, repo, state):
    p = pause_path(root, repo)
    return p.exists() and life.load(p).get("goal_id") == state["goal_id"]


def create(root, repo, definition, minutes, harness, executable, *, goal_id=None, snapshot=None, base=None):
    """snapshot: the beginning of earlier work that nobody approved and this goal takes over; base: a commit older than that work."""
    from project_versions import begin_work, common_base, release  # It builds on this module.
    if minutes <= 0:
        raise ValueError("Positive owner-approved time budget required")
    p, old = state_path(root, repo), None
    if p.exists():
        old = load(root, repo)
        if old["status"] not in TERMINAL:
            raise ValueError("An unfinished goal already exists; resume or abandon it")
        life.save(p.with_name("goal-history-" + old["goal_id"] + ".json"), old)
        if goal_id is not None:
            old = None  # The Project Engine says itself whose work goes on, and what is not needed any more.
        elif old["status"] == "abandoned" and old.get("review_snapshot"):
            snapshot, base = old["review_snapshot"], common_base(repo, [old["review_base_commit"]])
    goal_id = goal_id or secrets.token_hex(32)
    state = {"schema": 1, "project": str(repo), "goal_id": goal_id,
             "spec": spec(definition), "spec_sha256": json_hash(definition),
             "approved_sha256": approval(root, repo), "harness": harness,
             "executable": str(executable), "remaining_seconds": minutes * 60,
             "status": "paused", "attempt": None, "started_at": None, "history": [],
             "review_base_commit": base or goal_base(repo), "review_snapshot": begin_work(repo, goal_id, snapshot)}
    store(root, repo, state)
    if old:
        release(repo, old["goal_id"])
    return state


def recover(state, confirm_idle):
    # An interrupted parent may have left a child or hook alive. Never start a
    # competing writer based merely on an expired lock.
    # Older controllers stored unclosed attempts as blocked.
    legacy_blocked_attempt = state["status"] == "blocked" and state.get("attempt") is not None
    if state["status"] in ("running", "interrupted") or legacy_blocked_attempt:
        if not confirm_idle:
            began = state.get("attempt_clock")
            left = session_watch.leftovers(began) if began else None
            if left is None:
                raise ValueError("Önceki oturumun süreçlerinin kapandığı anlaşılamadı. Kapandıklarından emin ol, sonra aynı komutu "
                                 "--confirm-idle ekleyerek yinele.")
            if left:
                raise ValueError(f"Önceki oturumdan kalmış olabilecek süreçler hâlâ çalışıyor: {session_watch.named(left)}. Onları kapatıp "
                                 "aynı komutu yinele; o oturuma ait değillerse --confirm-idle ekle.")
        if state.get("started_at") is not None:
            state["remaining_seconds"] = max(0, state["remaining_seconds"]
                                             - max(0, time.time() - state["started_at"]))
        state["started_at"] = None
        state["status"] = "paused"


class TurnInterrupted(ValueError):
    """The host was interrupted or an actual closed turn could not be established."""


class BudgetExhausted(ValueError):
    """The owner-approved deadline expired before launch or acceptance."""


def time_left(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise BudgetExhausted("Owner-approved runtime budget exhausted")
    return remaining


def closed_receipt(root, repo, state):
    try:
        return matching_receipt(root, repo, state)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        # The host may exit before its hook or background worker.
        raise TurnInterrupted(str(exc)) from exc


def verified_at(root, repo, state):
    """When this attempt passed its end check; a rejected turn is still being repaired, so it is not finished."""
    try:
        if matching_receipt(root, repo, state)["status"] != "verified":
            return None
        locator = receipt_locator(root, repo, {key: state[key] for key in ("goal_id", "attempt", "spec_sha256")})
        return locator.with_name(life.load(locator)["turn"]).stat().st_mtime
    except (OSError, ValueError, TypeError, KeyError):
        return None


def run_attempt(root, repo, state, deadline):
    if approval(root, repo) != state["approved_sha256"]:
        raise ValueError("Approved project policy changed")
    executable = native_path(state["harness"], state["executable"])
    from project_map import refresh  # It builds on this module.
    refresh(repo, state["spec"]["constraints"])
    state.update(attempt=secrets.token_hex(32), prompt_format=4)
    extra, keys = session_options(root, state)
    argv = native_argv(state["harness"], executable, state.get("model"), extra)
    data = native_input(state["harness"], prompt_for(state))
    worker = state["worker_job"]["model"] if goal_worker.first_turn(state) else None
    if worker:
        argv, data = goal_worker.command(root, state), prompt_for(state).encode("utf-8")
    env = {**os.environ, **keys, ENV: GOAL_SESSION_SCOPE + state["attempt"], **goal_roles.environment(state)}
    state.update(status="running", started_at=time.time(), remaining_seconds=time_left(deadline))
    state["attempt_clock"] = session_watch.moment()  # Kept after the attempt, to look for what it left behind.
    store(root, repo, state)
    print("Goal attempt", state["attempt"][:12], "using", worker or state.get("model") or state["harness"], flush=True)
    try:
        with recall_relay.serving(root, repo) as relay:
            process = session_watch.run(argv, cwd=repo, input=data, env={**env, **relay}, timeout=time_left(deadline), harness=state["harness"],
                                        watch=not worker, finished=lambda: verified_at(root, repo, state))
    except (FileNotFoundError, PermissionError):
        raise  # The native process could not start.
    except OSError as exc:
        raise TurnInterrupted("CLI process state unknown; confirm child processes stopped") from exc
    # POSIX signals, shell 128+signal, and Windows STATUS_CONTROL_C_EXIT.
    code = process.returncode
    if code < 0 or 129 <= code <= 192 or code == 0xC000013A:
        raise TurnInterrupted("Native CLI interrupted (exit %d); confirm child processes stopped" % code)
    closed_receipt(root, repo, state)
    try:
        time_left(deadline)
        if approval(root, repo) != state["approved_sha256"]:
            raise ValueError("Project policy changed after managed turn")
        version = life.fingerprint(repo)
    finally:
        # A late cancellation or duplicate from the host supersedes even a
        # failing expensive check. Use the latest closed evidence to decide.
        receipt = closed_receipt(root, repo, state)
    row = evaluate_receipt(state, receipt, version)
    row["receipt_identity"] = {**receipt["goal_binding"], "nonce": receipt["nonce"]}
    if worker:
        row["worker"] = worker
    if code and row["status"] != "unverified":
        raise ValueError("Native CLI failed despite a verified receipt; inspect before resuming")
    if code:
        row["failures"] = [*row["failures"], "Native CLI exit %d" % code]
    return row


def silence(state, step):
    """Which session fell silent and when it last wrote, for the record of the engine's own troubles."""
    who = " ".join(filter(None, (state["harness"], state.get("model"))))
    return who + (f": son adım {time.strftime('%H:%M:%S', time.localtime(step))}, {round((time.time() - step) / 60)} dk önce" if step else "")


def run(root, repo, state, *, started=None, stop=None):
    deadline = (time.monotonic() if started is None else started) + state["remaining_seconds"]
    try:
        while True:
            time_left(deadline)
            if pause_requested(root, repo, state) or (stop and stop(state)):
                state.update(status="paused", reason="")
                break
            row = session_watch.persist(lambda: run_attempt(root, repo, state, deadline), lambda closed: friction.note(
                root, repo, state["goal_id"][:12], "sessiz-oturum", silence(state, closed.step)))
            time_left(deadline)
            state["status"] = record(state, row)
            print("Goal evidence:", row["status"], json.dumps(row["results"], ensure_ascii=True), flush=True)
            if row.get("tool_error"):
                print("Denetçi oturumu hata verdi:", row["tool_error"]["message"], flush=True)
            state["reason"] = ("Repeated unchanged evidence; inspect the blocker"
                               if state["status"] == "stalled" else "")
            if state["status"] == "blocked":
                state.update(attempt=None, reason=f"Denetçi oturumu üst üste {tool_errors(state['history'])} denemede aynı hatayı verdi: "
                             f"{row['tool_error']['message'].rstrip('.')}. Motor yeniden denemeyi bıraktı; hata giderilince işi yeniden başlat.")
            if state["status"] == "stalled" and row.get("failed_checks"):
                messages = ", ".join(check["message"] for check in row["failed_checks"])
                state["reason"] = f"Aynı kontrol aynı çıktıyla tekrar başarısız oldu ({messages}). Kullanıcı engeli gidermeli."
            elif state["status"] == "stalled" and row.get("review_feedback"):
                feedback = row["review_feedback"]
                reason = feedback.get("blocking_reason") or feedback.get("findings")
                if not reason:
                    reason = ", ".join(item[2] for item in review_obstacle(row, state["history"][:-1]))
                state["reason"] = (f"Bağımsız incelemede aynı engel yeni mekanik kanıt olmadan tekrarlandı: {reason}. "
                                   "Kullanıcı engeli incelemeli.")
            if state["status"] != "running":
                break
            state.update(started_at=None, remaining_seconds=max(0, deadline - time.monotonic()))
            store(root, repo, state)
            if row["status"] == "unverified":
                time.sleep(min(5, time_left(deadline)))
    except BudgetExhausted as exc:
        state.update(status="budget_exhausted", reason=str(exc))
    except TurnInterrupted as exc:
        state.update(status="interrupted", reason=str(exc)[:1000])
    except (KeyboardInterrupt, subprocess.TimeoutExpired):
        state.update(status="interrupted", reason="CLI interrupted or timed out; confirm child processes stopped")
    except (OSError, ValueError, TypeError, KeyError) as exc:
        # No child was started, or a closed receipt has already been found.
        state.update(status="blocked", reason=str(exc)[:1000], attempt=None)
    state.update(started_at=None, remaining_seconds=max(0, deadline - time.monotonic()))
    store(root, repo, state)
    return state


def resume_goal(root, repo, args):
    state = load(root, repo)
    if state["status"] in TERMINAL:
        raise ValueError("Goal already closed")
    require_trusts(repo, [args.harness or state["harness"]])
    recover(state, args.confirm_idle)
    if args.minutes < 0:
        raise ValueError("Additional budget cannot be negative")
    if args.harness or args.executable:
        harness = args.harness or state["harness"]
        state["executable"] = str(native_path(harness, args.executable))
        state["harness"] = harness
    if approval(root, repo) != state["approved_sha256"]:
        raise ValueError("Approved policy changed; abandon and authorize a new goal")
    state["remaining_seconds"] += args.minutes * 60
    if state["remaining_seconds"] <= 0:
        raise ValueError("Additional owner-approved runtime budget required")
    pause_path(root, repo).unlink(missing_ok=True)
    state.update(status="paused", reason="")
    store(root, repo, state)
    return state


def main():
    verify_runtime_module(Path(__file__).resolve().parent, "goal_cli")
    from goal_cli import main as run_cli
    run_cli(sys.modules[__name__])


if __name__ == "__main__":
    main()
