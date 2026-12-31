"""Dispatch harness events to turn transitions and closeout gates."""
import json
import sys
import observations
from . import storage as _storage
from . import state_machine as _state_machine
from . import gates as _gates
import owner_words as _owner_words
import write_guard as _write_guard


def remind(words, harness, payload):
    """Optional: a missing or broken reminder module costs neither the owner's words nor the turn."""
    try:
        import reminders
        reminders.start(words, harness, payload)
    except Exception as exc:
        print("Reminder selection not started: " + type(exc).__name__, file=sys.stderr)


def dispatch(root, harness, event, payload, vault=None):
    if event in ("UserPromptSubmit", "PreInvocation"):
        words = _owner_words.record(root, harness, payload)  # Every project, registered or not.
        remind(words, harness, payload)
    selected = _state_machine.scope(harness, payload)
    if selected is None:
        if event == "Stop":
            from hook_runtime import normal_stop
            if normal_stop(harness,payload):
                _state_machine.check_unresolved_stop_scope(root,harness,payload)
        return None
    repo, sid = selected
    active = _storage.policy(root, repo)
    if active is None:
        return None
    p = _storage.session_path(root, repo, sid)
    if event in observations.TOOL_EVENTS:
        if p.exists():
            try:
                state = _storage.load(p)
                # Codex exposes a stable turn_id. Never attach a late event to a newer turn.
                if state.get("host_turn") and payload.get("turn_id") != state["host_turn"]:
                    if isinstance(payload.get("turn_id"), str) and payload["turn_id"]:
                        return {}  # Known different Codex turn; leave current coverage untouched.
                    raise ValueError("Missing or invalid host turn identity")
                observations.observe(root, state, harness, event, payload)
            except (OSError, ValueError, TypeError, KeyError) as exc:
                print("Engineering observation unavailable: " + type(exc).__name__, file=sys.stderr)
                # Record incomplete coverage separately, not in the shared turn JSON.
                try:
                    folder = observations.area(root, state["nonce"], "observations")
                    _storage.save(folder / "coverage-error.json", {"error": type(exc).__name__})
                except (OSError, ValueError, KeyError, UnboundLocalError):
                    pass
        return {"decision": "allow"} if harness == "antigravity" and event == "PreToolUse" else _write_guard.decide(event, payload, repo)
    vault = vault or _storage.vault_path()
    quiet = {"decision": "stop"} if harness == "antigravity" and event == "Stop" else {}
    if event in ("UserPromptSubmit", "PreInvocation"):
        if _owner_words.is_automated(harness, payload) and p.exists() and _storage.load(p).get("goal_binding"):
            return {}  # A finished background command continues the managed turn; it never starts another.
        return _state_machine.start_turn(root, repo, p, active, harness, event, payload, vault)
    if event != "Stop":
        return None
    observations.start_checks(repo)
    return _gates.close_turn(root, repo, p, active, harness, payload, vault, quiet)
