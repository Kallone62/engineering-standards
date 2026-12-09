#!/usr/bin/env python3
"""Project-local, dependency-free engineering hooks."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
NAMES = ("ai-muhendislik-ilkeleri.md", "kod-muhendisligi-ilkeleri.md",
         "gorev-ajani-ilkeleri.md")
MAX_CONTEXT_BYTES = 65536
CONTEXT_END = "<!-- engineering-standards:context-complete -->"


def harness_config_dir(harness, home=None):
    """An explicit alternate home is isolated from the current user's profiles."""
    base = Path.home() if home is None else Path(home)
    if harness == "antigravity":
        return base / ".gemini" / "config"
    variable = {"codex": "CODEX_HOME", "claude": "CLAUDE_CONFIG_DIR"}[harness]
    configured = os.environ.get(variable) if home is None else None
    return Path(configured).absolute() if configured else base / ("." + harness)


def read_text(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Missing or linked file: {path.name}")
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n")


def documents(root):
    folder = root / "engineering"
    if folder.is_symlink():
        raise ValueError("Linked engineering folder")
    manifest = json.loads(read_text(folder / "manifest.json"))
    if manifest.get("schema") != 1 or set(manifest.get("documents", {})) != set(NAMES):
        raise ValueError("Invalid standards manifest")
    result = {}
    for name in NAMES:
        text = read_text(folder / name)
        if hashlib.sha256(text.encode("utf-8")).hexdigest() != manifest["documents"][name]:
            raise ValueError(f"Standard integrity failure: {name}")
        result[name] = text
    if sum(len(value.encode("utf-8")) for value in result.values()) > MAX_CONTEXT_BYTES:
        raise ValueError("Standards exceed hook context size limit")
    return result


def render_context(stable: str, current: str) -> str:
    """Keep the reusable instructions intact when attaching current task data."""
    return stable + "\n\n" + current if current else stable


def context(harness, event, payload, root, current=""):
    user_input = payload.get("lastUserInput")
    if event == "SubagentStart":
        names = NAMES[-1:]
        intro = "Alt ajan: Yalnız atanan görevi ve orkestratörün aktardığı ilgili hükümleri uygula."
    elif harness == "antigravity" and not (isinstance(user_input, str) and user_input.strip()):
        # Empty input can indicate a nested conversation. Preserve role isolation.
        names = NAMES[-1:]
        intro = "Rol kesin değil: Alt ajansan yalnız atanan bağlamı kullan. Ana ajansan kalan iki belgeyi başlangıç dosyasından edin."
    else:
        names = NAMES
        intro = "Ana ajan: Ortak mühendislik ilkeleri. Proje amaçlarını ve güncel takip kayıtlarını ayrıca edin."
    docs = documents(root)
    intro += (" Rolüne ait belgelerin tam metni bağlamındaysa tekrar yükleme. "
              "Hook çıktısı bir önizlemeyse veya kesilmişse sunulan tam çıktı dosyasını oku. "
              "Bu dosya yoksa eksik hükümleri başlangıç dosyasında rolün için belirtilen kaynaklardan edin.")
    stable = "\n\n".join([intro, *(docs[name] for name in names), CONTEXT_END])
    content = render_context(stable, current)
    if harness == "antigravity":
        return {"injectSteps": [{"ephemeralMessage": content}]}
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": content}}


def normal_stop(harness, payload):
    if harness == "antigravity":
        return (payload.get("fullyIdle") is True
                and not payload.get("continuationActive")
                and not payload.get("error")
                and payload.get("terminationReason") in (None, "", "NO_TOOL_CALL", "UNSPECIFIED")
                and payload.get("executionNum", 0) == 0
                and bool(payload.get("lastUserInput")))
    return not (payload.get("stop_hook_active") or payload.get("error") or payload.get("interrupted") or payload.get("cancelled"))


def configured_checks(root, approved_sha256=None):
    """Only explicitly configured, trusted project commands; never run shell strings."""
    path = root / "engineering" / "checks.json"
    if not path.exists() and not path.is_symlink():
        if approved_sha256:
            raise ValueError("Approved checks.json missing")
        return []
    text = read_text(path)
    if not approved_sha256 or hashlib.sha256(text.encode("utf-8")).hexdigest() != approved_sha256:
        raise ValueError("Project checks are not approved or have changed; owner approval required")
    config = json.loads(text)
    if not isinstance(config, dict) or "checks" not in config or set(config) - {"checks", "assurance"}:
        raise ValueError("checks.json must contain checks and optionally assurance")
    checks = config["checks"]
    if not isinstance(checks, list) or len(checks) > 8:
        raise ValueError("Expected at most 8 checks")
    for check in checks:
        if not isinstance(check, dict) or set(check) != {"name", "argv"}:
            raise ValueError("Each check must contain name and argv")
        argv = check["argv"]
        if (not isinstance(check["name"], str) or not check["name"].strip()
                or not isinstance(argv, list) or not argv
                or any(not isinstance(arg, str) or not arg or "\0" in arg for arg in argv)):
            raise ValueError("Invalid check name or argv")
    return checks


def gate(root, approved_sha256=None):
    documents(root)
    failures = []
    from observations import run_check, diagnostic_hint
    for check in configured_checks(root, approved_sha256):
        try:
            result, evidence = run_check(check, root, approved_sha256)
            if result is None:
                failures.append(f"{check['name']}: " + ("TimeoutExpired" if evidence["status"] == "timeout" else "OSError"))
            else:
                if result.returncode:
                    failures.append(f"{check['name']}: exit {result.returncode}")
                    failures.append("Diagnostic evidence: " + json.dumps(diagnostic_hint(evidence), ensure_ascii=True))
        except (OSError, subprocess.TimeoutExpired) as exc:
            failures.append(f"{check['name']}: {type(exc).__name__}")
    return failures


def failed_stop(harness, payload, exc):
    """A normal Stop exception cannot be treated as successful closure."""
    warning = "Engineering hook failed; closure is unverified (" + type(exc).__name__ + "). Do not claim successful delivery."
    print(warning,file=sys.stderr)
    if isinstance(payload,dict):
        if harness == "antigravity":
            if payload.get("error") or payload.get("terminationReason") not in (None,"","NO_TOOL_CALL","UNSPECIFIED") or payload.get("fullyIdle") is False:
                return {"decision":"stop"}
            if payload.get("continuationActive") or payload.get("executionNum",0)!=0:
                return {"decision":"stop","reason":warning}
        else:
            if payload.get("error") or payload.get("interrupted") or payload.get("cancelled") or payload.get("stop_hook_active"):
                return {"systemMessage":warning}
    return {"decision":"continue" if harness=="antigravity" else "block","reason":warning}


def dispatch(harness, event, payload, root=ROOT, approved_sha256=None, global_lifecycle=False):
    try:
        return dispatch_inner(harness,event,payload,root,approved_sha256,global_lifecycle)
    except Exception as exc:
        if event != "Stop":
            raise
        if global_lifecycle:
            try:
                import lifecycle
                lifecycle.invalidate_failed_stop(root,harness,payload)
            except Exception:
                print("Engineering failure state could not be persisted",file=sys.stderr)
        return failed_stop(harness,payload,exc)


def dispatch_inner(harness, event, payload, root=ROOT, approved_sha256=None, global_lifecycle=False):
    quiet = {"decision": "stop"} if harness == "antigravity" and event == "Stop" else {}
    if event in ("SessionStart", "SubagentStart"):
        resume = ""
        if (global_lifecycle and harness in ("claude", "codex") and event == "SessionStart"
                and payload.get("source") == "compact"):
            import lifecycle
            resume = lifecycle.resume_context(root, harness, payload)
        return context(harness, event, payload, root, resume)
    if global_lifecycle and event in ("UserPromptSubmit", "PreInvocation", "Stop", "PreToolUse", "PostToolUse", "PostToolUseFailure"):
        import lifecycle
        result = lifecycle.dispatch(root, harness, event, payload)
        if result is not None:
            return result
    if event == "PreToolUse" and harness == "antigravity":
        return {"decision": "allow"}
    if event != "Stop" or not normal_stop(harness, payload):
        return quiet
    try:
        failures = gate(root, approved_sha256)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        failures = [str(exc)]
    if not failures:
        return quiet
    reason = ("Mühendislik denetimi başarısız: " + "; ".join(failures)
              + ". Başarılı teslim olarak gösterme. Yetki ve kaynak sınırları içinde düzelt "
                "ve doğrula; mümkün değilse engeli açıkça bildir. Kullanıcı koşullarını veya "
                "denetimleri geçmek için değiştirme.")
    return {"decision": "continue" if harness == "antigravity" else "block", "reason": reason}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--engineering-standards", action="store_true", required=True)
    parser.add_argument("harness", choices=("antigravity", "codex", "claude"))
    parser.add_argument("event", choices=("SessionStart", "SubagentStart", "Stop", "UserPromptSubmit", "PreInvocation", "PreToolUse", "PostToolUse", "PostToolUseFailure"))
    parser.add_argument("--global-lifecycle", action="store_true")
    parser.add_argument("--checks-sha256")
    args = parser.parse_args()
    try:
        raw = sys.stdin.buffer.read(1048577)
        if len(raw) > 1048576:
            raise ValueError("Hook payload too large")
        payload = json.loads(raw.decode("utf-8-sig") or "{}")
        if not isinstance(payload, dict):
            raise ValueError("Invalid hook input")
        output = dispatch(args.harness, args.event, payload, approved_sha256=args.checks_sha256, global_lifecycle=args.global_lifecycle)
    except Exception as exc:
        if args.event == "Stop":
            print(json.dumps(failed_stop(args.harness,locals().get("payload"),exc),ensure_ascii=True))
            return
        if args.event == "PreToolUse" and args.harness == "antigravity":
            print(json.dumps({"decision": "allow", "reason": "Engineering observation unavailable"}))
            print("Engineering observation unavailable", file=sys.stderr)
            return
        # Do not pretend context was delivered; leave static entrypoint available.
        warning = "Engineering hook: " + str(exc)
        if args.harness == "antigravity":
            output = ({"decision": "stop"} if args.event == "Stop"
                      else {"injectSteps": [{"ephemeralMessage": warning}]})
        else:
            output = {"systemMessage": warning}
        print(warning, file=sys.stderr)
    print(json.dumps(output, ensure_ascii=True))


if __name__ == "__main__":
    main()
