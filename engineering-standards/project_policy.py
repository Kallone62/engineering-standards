"""Project Engine authorization through the existing lifecycle approval path."""
import json
import os
from pathlib import Path
import sys

import assurance
import goal
import lifecycle as life
from hook_runtime import configured_checks, read_text, validate_checks
from project_inputs import RUNTIME, write_once
from project_plan import QUEUE, path_in, registry, sha_file
from review_session import KINDS

CHECKS = "engineering/checks.json"
CONTROL_LIST_CHANGED = "Kontrol listesi doğrulanmış kurulum makbuzundan sonra değişti. revise gerekir."
REVIEWER_HINT = "init çağrısında --reviewer ile proje dışındaki uygun inceleyiciyi belirtebilirsin."


def policy_hash(root, repo):
    return (life.policy(root, repo) or {}).get("checks_sha256")


def config_hash(repo):
    path = path_in(repo, CHECKS)
    return life.sha(read_text(path).encode()) if path.exists() else None


def proposals(record):
    return validate_checks(record.get("urun_kontrolleri", []))


def replay(root, repo, state, persist):
    pending = state["approval_pending"]
    if not pending:
        return
    current = config_hash(repo)
    approved = policy_hash(root, repo)
    before, after = pending["previous_policy"], pending["policy_sha256"]
    if current not in (before, after) or approved not in (before, after):
        raise ValueError("Lifecycle politikası onay işlemi sırasında değişti")
    if pending["receipt"] is not None and sha_file(path_in(repo, QUEUE)) != pending["registry_sha256"]:
        raise ValueError(CONTROL_LIST_CHANGED)
    if current != after:
        if current is None:
            write_once(repo, CHECKS, pending["config"])
        else:
            life.save(path_in(repo, CHECKS), json.loads(pending["config"]))
    if approved != after:
        life.enable(root, repo, approve=True)
    if policy_hash(root, repo) != after or config_hash(repo) != after:
        raise ValueError("Lifecycle politika onayı doğrulanamadı")
    state["managed_policy"] = after
    state["approvals"].append({key: value for key, value in pending.items() if key != "config"})
    state["approval_pending"] = None
    persist(root, repo, state)


def authorize(root, repo, state, config, owner_call, persist, *, previous_policy=None,
              receipt=None, registry_sha256=None, reviewer_change=None, automatic=False):
    text = json.dumps(config, ensure_ascii=True) + "\n"
    after = life.sha(text.encode())
    before = policy_hash(root, repo)
    if before != previous_policy or config_hash(repo) != before:
        raise ValueError("Lifecycle politika dosyası değişti. Mevcut dosya korundu.")
    state["approval_pending"] = {"kind": "product" if receipt else "bootstrap",
                                 "owner_call": owner_call, "receipt": receipt,
                                 "registry_sha256": registry_sha256, "previous_policy": before,
                                 "policy_sha256": after, "config": text}
    if reviewer_change:
        state["approval_pending"].update(kind="reviewer_repin", **reviewer_change)
    elif receipt is None:
        state["approval_pending"]["automatic_codex"] = automatic
    persist(root, repo, state)
    replay(root, repo, state, persist)


def refresh_reviewer(root, repo, state, owner_call, persist, confirm_idle):
    """Only the locked owner entry point may originate a reviewer change."""
    replay(root, repo, state, persist)
    approved = policy_hash(root, repo)
    if not approved:
        return
    path = path_in(repo, CHECKS)
    text = read_text(path) if path.exists() else None
    if text is None or life.sha(text.encode()) != approved:
        if not state["setup"]:
            configured_checks(repo, approved)
        raise ValueError("Mevcut checks.json onaylı değil veya değişmiş. Lifecycle politikasını incele.")
    config = json.loads(text)
    old = config.get("assurance", {}).get("reviewer")
    if not old:
        return
    try:
        assurance.reviewer_path(repo, old)
        return
    except (FileNotFoundError, assurance.ReviewerChanged):
        pass
    bootstrap = next((event for event in reversed(state["approvals"]) if event["kind"] == "bootstrap"), {})
    if (state["managed_policy"] != approved or old.get("kind") not in KINDS
            or bootstrap.get("automatic_codex") is not True):
        raise ValueError(f"Onaylı bağımsız inceleyici silinmiş veya değişmiş ({old['path']}). "
                         "Otomatik olarak değiştirilemez. Onayladığınız sürümü aynı konuma geri yükleyin.")
    if goal.state_path(root, repo).exists():
        goal.recover(goal.load(root, repo), confirm_idle)
    try:
        path = goal.native_path(old["kind"], state.get("executables", {}).get(old["kind"]))
        new = {**old, "path": str(path), "sha256": sha_file(path)}
        assurance.reviewer_path(repo, new)
    except (OSError, ValueError) as exc:
        name = old["kind"].capitalize()
        raise ValueError(f"Bağımsız inceleme için güncel {name} bulunamadı veya doğrulanamadı. "
                         f"{name} kurulumunu kontrol edip projeyi yeniden sürdürün.") from exc
    config["assurance"]["reviewer"] = new
    authorize(root, repo, state, config, owner_call, persist, previous_policy=approved,
              reviewer_change={"old_reviewer": old, "new_reviewer": new})


def prepare_bootstrap(root, repo, state, reviewer, harness, persist):
    replay(root, repo, state, persist)
    current = config_hash(repo)
    if current is not None or policy_hash(root, repo) is not None:
        if current is None or current != policy_hash(root, repo):
            raise ValueError("Mevcut checks.json onaylı değil veya değişmiş. Lifecycle politikasını incele.")
        return
    automatic = reviewer is None
    if automatic:
        # A project on one tool also reviews with it, in a separate session; mixed projects use Codex.
        kind = "codex" if state.get("orchestrator") else harness
        if kind not in KINDS:
            raise ValueError(f"Bağımsız inceleyici gerekli. {REVIEWER_HINT}")
        try:
            reviewer = goal.native_path(kind, state.get("executables", {}).get(kind))
        except (OSError, ValueError) as exc:
            raise ValueError(f"Bağımsız inceleyici için native {kind.capitalize()} çalıştırılabilir dosyası gerekli. "
                             f"{REVIEWER_HINT} Ayrıntı: {exc}") from exc
    reviewer = Path(reviewer).absolute()
    try:
        pinned = {"kind": "python" if reviewer.suffix.lower() == ".py" else
                  "claude" if reviewer.stem.lower() == "claude" else "codex",
                  "path": str(reviewer), "sha256": sha_file(reviewer)}
        assurance.reviewer_path(repo, pinned)
    except (OSError, ValueError) as exc:
        raise ValueError(f"Bağımsız inceleyici doğrulanamadı: {reviewer}. "
                         f"{REVIEWER_HINT} Ayrıntı: {exc}") from exc
    config = {"checks": [{"name": "Project Engine sözleşmesi",
                          "argv": [sys.executable, "-B", str(RUNTIME / "project.py"), "check", "--lifecycle"]}],
              "assurance": {"decision_records": [QUEUE], "reviewer": pinned}}
    authorize(root, repo, state, config, state["setup"]["owner_call"], persist, automatic=automatic)


def approve_product(root, repo, state, native, persist, deadline):
    """Called after the controller has verified the exact Goal Engine completion."""
    replay(root, repo, state, persist)
    path = path_in(repo, QUEUE)
    observed = sha_file(path)
    checks = proposals(registry(repo))
    digest = goal.json_hash(checks)
    if sha_file(path) != observed:
        raise ValueError("Kurulum kaydı kontrol listesi okunurken değişti")
    last = native["history"][-1]
    receipt = {**last["receipt_identity"], "review_sha256": last["review_sha256"], "version": last["version"]}
    call = state["setup"]["owner_call"]
    for event in state["approvals"]:
        if event["receipt"] == receipt and event["owner_call"] == call:
            if observed != event["registry_sha256"]:
                raise ValueError(CONTROL_LIST_CHANGED)
            state["reviewed_checks"] = digest
            return
    names = life.git(repo, "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", QUEUE)
    if os.fsencode(QUEUE) not in names.split(b"\0"):
        raise ValueError("Kurulum kaydı lifecycle makbuzunun Git kapsamına girmiyor")
    if life.fingerprint(repo) != receipt["version"]:
        raise ValueError(CONTROL_LIST_CHANGED)
    if sha_file(path) != observed:
        raise ValueError("Kurulum kaydı kontrol listesi doğrulanırken değişti")
    approved = policy_hash(root, repo)
    if approved != native["approved_sha256"] or approved != config_hash(repo):
        raise ValueError("Kurulum makbuzunun lifecycle politikası değişti")
    goal.time_left(deadline)
    if state["managed_policy"] == approved:
        config = json.loads(read_text(path_in(repo, CHECKS)))
        config["checks"] = [config["checks"][0], *checks]
        authorize(root, repo, state, config, call, persist, previous_policy=approved,
                  receipt=receipt, registry_sha256=observed)
    else:
        state["managed_policy"] = None
    state["reviewed_checks"] = digest
