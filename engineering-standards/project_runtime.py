"""Sequence Project Engine work around the existing single Goal Engine slot."""
from functools import partial
import os
from pathlib import Path
import secrets
import time

import friction
import goal
import lifecycle as life
import owner_words
import project_day
import session_watch
from clean_session import require_trusts, with_choices
from hook_runtime import configured_checks
from goal_roles import JOB
from project_inputs import (GIVEN, IN_SESSION, OUTSIDE, UNKNOWN, archived, deciding, existing_files, previous_decisions, researching, same_decisions, verify_existing, witness,
                            write_json)
from plan_files import contributions
from project_plan import (QUEUE, check, decision_rows, document, path_in, question_hash, questions, showings,
                          queue_rows, read_json, record_paths, registry, sha_file, system_decisions)
from project_policy import REVIEWER_HINT, approve_product, prepare_bootstrap, proposals, refresh_reviewer
from project_orchestrator import preferred, reviewer_questions, with_notes
from project_repairs import JOB_KINDS, definition, independent, job_desk, reconcile
from project_review import mark, mode, needed, unreviewed_jobs, verify_completion
from project_research import NO_RESEARCH, due, gather, researcher, with_antigravity
from project_workers import draft
from project_versions import PAGE, begin_work, common_base, leave_work, left_work, own_start, present, rest, seen, sweep, waiting
from project_words_review import words_reached
from project_escalation import (SETUP, escalate, follow_wake, long_red, native_paths, out_of_limit, parked_path,
                                pick_agent, retire_parked_jobs, wait_for_limit)  # noqa: F401

POLICY_STATE = {"managed_policy": None, "approval_pending": None, "reviewed_checks": None}


def journal_path(root, repo):
    base = goal.state_path(root, repo)
    return base.with_name("project-engine-" + base.name)


def load(root, repo):
    folder = root / "engineering-state"
    path = journal_path(root, repo) if folder.exists() or folder.is_symlink() else None
    if path is None or (not path.exists() and not path.is_symlink()):
        return {**POLICY_STATE, "approvals": [], "schema": 1, "project": str(repo), "setup": None, "jobs": {}, "done": {},
                "plan": {}, "paths": {}, "findings": [], "inputs": None, "original_files": None,
                "release_version": None,
                "remaining_seconds": 0, "harness": None,
                "last": {"status": "pending", "reason": ""}, "publish": None}
    state = life.load(path)
    if state.get("schema") != 1 or state.get("project") != str(repo):
        raise ValueError("Geçersiz Project Engine çalışma kaydı")
    state.setdefault("approvals", [])
    for key, value in POLICY_STATE.items():
        state.setdefault(key, value)
    return state


def setup_review_evidence(root, repo, binding):
    state = load(root, repo)
    job = state["jobs"].get(SETUP)
    if not job or job["goal_id"] != binding["goal_id"]:
        return None
    if job["spec_sha256"] != binding["spec_sha256"]:
        raise ValueError("Kurulum hedefi ile inceleme sözleşmesi uyuşmuyor")
    action = state["setup"]["action"]
    record = registry(repo)
    decisions = decision_rows(repo, record=record)
    if not same_decisions(decisions, state):
        raise ValueError("Kurulumda kaydedilen karar kaydı değiştirildi. revise gerekir.")
    evidence = {"action": action, "decision_records_verified": decisions}
    if deciding(state):
        earlier = previous_decisions(decisions, state)
        for text in (text for texts in earlier.values() for text in texts):
            if not archived(repo, text):
                raise ValueError(f"Karar belgesinin önceki hâli arşivde yok veya değişmiş: {text['arsiv']}")
        evidence["feedback"] = state["setup"]["tepkiler"]
        # A raw file the owner did not give in this form says nothing of theirs; it is only kept.
        raw = {row["path"] for row in deciding(state) if row["ham"]}
        shown = {name: [{"arsiv": text["arsiv"], "zaman": text["zaman"]} for text in texts if name not in raw or text["zaman"] == GIVEN]
                 for name, texts in earlier.items()}
        evidence["previous_decisions"] = {name: texts for name, texts in shown.items() if texts}
    if state.get("tur_disi"):
        evidence["changed_outside_turn"] = [*state["tur_disi"]]
    paths = record_paths(repo, record)
    rows, _ = queue_rows(repo, record)
    evidence["system_decisions_verified"] = {
        "entries": system_decisions(repo, paths, rows, decisions, state),
        "path": paths["sistem_kararlari"]}
    if "research" in state:
        evidence["research_required"] = researching(state)
    if action == "init":
        baseline = state["original_files"]
        if not isinstance(baseline, dict):
            raise ValueError("İlk kurulum dosya tabanı bulunamadı")
        verify_existing(repo, baseline)
        for name, entry in baseline.items():
            if name.casefold() == "agents.md" and entry[0] == "file":
                evidence["current_agents_md_sha256"] = sha_file(repo / name)
        evidence["original_files"] = {"baseline": baseline, "verified": True,
                                     "agents_md_rule": "original bytes retained as prefix"}
    elif action == "revise":
        if read_json(repo, paths["bulgular"]) != state["findings"]:
            raise ValueError("Bulgu sicili Project Engine dışında değiştirilmiş")
        evidence["verified_findings"] = state["findings"]
        evidence["previous_contracts"] = state["plan"]
        evidence["current_contracts"] = contracts(repo, rows)
    else:
        raise ValueError("Geçersiz kurulum işlemi")
    return evidence


def store(root, repo, state):
    life.save(journal_path(root, repo), state)


def restore_publish(root, repo, state):
    pending = state["publish"]
    if pending is None:
        return
    changes = ((QUEUE, pending["old_record"], pending["record"]),
               (pending["findings_path"], pending["old_findings"], pending["findings"]))
    actual = {name: read_json(repo, name) for name, _, _ in changes}
    for name, before, after in changes:
        if actual[name] not in (before, after):
            raise ValueError(f"Bekleyen sıra güncellemesiyle eşzamanlı değişiklik: {name}")
    for name, _, after in changes:
        if actual[name] != after:
            write_json(repo, name, after)
    state["publish"] = None
    store(root, repo, state)


def contract_hash(repo, row):
    """Only what the project owns. The engine's own wording may change in an update."""
    return goal.json_hash([{k: v for k, v in row.items() if k != "durum"},
                           document(repo, row["spec"], row.get("bolum")),
                           goal.spec(read_json(repo, row["hedef"]))])


def contracts(repo, rows):
    return {name: contract_hash(repo, row) for name, row in rows.items()}


def blocked_targets(rows, opened):
    blocked = {name for value in opened.values() if value["engelleyici"] for name in value["hedefler"]}
    while True:
        extra = {name for name, row in rows.items() if blocked.intersection(row.get("depends_on", []))}
        if extra <= blocked:
            return blocked
        blocked.update(extra)


def eligible(rows, final, blocked, done):
    for name, row in rows.items():
        if name in done or name in blocked or not set(row.get("depends_on", [])) <= done.keys():
            continue
        if name != final or set(rows) - {final} <= done.keys():
            return name
    return None


def queue_status(row, state, *, finishing=None):
    key = row["id"]
    if key in state["done"]:
        return "tamamlandi"
    return "suruyor" if key in state["jobs"] and key != finishing else "bekliyor"


def sync_plan(root, repo, state, *, finished=None, history=(), setup=False):
    restore_publish(root, repo, state)
    if state["original_files"] is not None:
        verify_existing(repo, state["original_files"])
    record = registry(repo)
    if not setup and state["reviewed_checks"] is not None:
        if goal.json_hash(proposals(record)) != state["reviewed_checks"]:
            raise ValueError("Ürün kontrol listesi değişti. revise ile yeniden doğrula.")
    locations = record_paths(repo, record)
    rows, final, opened, found, intake, entries = check(repo, record, state=state, setup=setup)
    if project_day.begun(state):  # A repair would change the product under the day that found the defect.
        intake = {key: row for key, row in intake.items() if key in found}
    decisions = decision_rows(repo, record=record)
    if not same_decisions(decisions, state):
        raise ValueError("Kurulumda kaydedilen karar kaydı değiştirildi. revise gerekir.")
    current = contracts(repo, rows)
    if list(found.values()) != state["findings"]:
        raise ValueError("Bulgu sicili Project Engine dışında değiştirilmiş")
    if setup:
        # Only adding the sensitivity label to a finished job changes nothing that was built.
        bare = contracts(repo, {key: {k: v for k, v in row.items() if k != "hassas"} for key, row in rows.items()})
        state["done"] = {key: {**proof, "contract": current[key]} for key, proof in state["done"].items()
                         if key != final and proof["contract"] in (current.get(key), bare.get(key))}
        while True:
            invalid = {key for key in state["done"] if set(rows[key].get("depends_on", [])) - state["done"].keys()}
            if not invalid:
                break
            for key in invalid:
                del state["done"][key]
    elif locations != state["paths"] or list(current.items()) != list(state["plan"].items()):
        raise ValueError("Doğrulanmış sıra veya spec değişti. revise gerekir.")
    already_done = set(state["done"])
    if finished and finished != SETUP:
        state["done"][finished] = {"contract": current[finished],
                                    "goal_id": state["jobs"][finished]["goal_id"], **mark(history)}
    for name, proof in state["done"].items() if state.get("yarim_onay") else ():
        asked = opened.get(rows[name].get("gosterim"))
        if asked and proof.get("soru") != question_hash(asked):  # The owner's look at this question comes after this point.
            proof.update(soru=question_hash(asked),
                         sozler={words: owner_words.size(Path(words)) for words in state["soz_dosyalari"]})
    reviewed = independent(history, already_done)
    queued, findings, fresh = reconcile(repo, rows, final, found, intake, reviewed, already_done, locations)
    # A verified correction may close its finding; a newly discovered defect reopens the audit.
    for finding in findings:
        finding["durum"] = "kapali" if finding["duzeltme"] in state["done"] else "acik"
    if fresh:
        state["done"].pop(final, None)
    if final not in state["done"] or finished == final:
        state["release_version"] = None
    for row in queued:
        status = queue_status(row, state, finishing=finished)
        if "durum" in row or status != "bekliyor":
            row["durum"] = status
    state["plan"] = contracts(repo, {row["id"]: row for row in queued})
    state["paths"] = locations
    state["sistem_kararlari"] = [goal.json_hash(entry) for entry in entries]
    state["findings"] = findings
    if finished:
        job = state["jobs"].pop(finished)
        if not mark(history):
            seen(state, job)
    if setup:
        state["bakislar"] = project_day.looks(rows, showings(repo, rows, locations), state)
        state["inputs"] = goal.json_hash(decisions)
        state["setup"] = None
        state.pop("tur_disi", None)
        state["original_files"] = None
    state["publish"] = {"old_record": record, "old_findings": list(found.values()),
                        "record": {**record, "sira": queued}, "findings": findings,
                        "findings_path": locations["bulgular"]}
    store(root, repo, state)
    restore_publish(root, repo, state)
    if finished == final and final in state["done"]:
        state.update(release_version=life.fingerprint(repo), teslim_edildi=True)
        store(root, repo, state)
    rows = {row["id"]: row for row in queued}
    return rows, final, project_day.unlived(rows, opened, state)


def snapshot(repo, state):
    setup = state["setup"]["action"] if state["setup"] is not None else None
    rows, opened = {}, {}
    if path_in(repo, QUEUE).exists():
        record = registry(repo)
        if record.get("sira"):
            rows, _ = queue_rows(repo, record)
            opened = project_day.unlived(rows, questions(repo, rows), state)
        if "sistem_kararlari" in record.get("kayitlar", {}) or state.get("sistem_kararlari"):
            system_decisions(repo, record_paths(repo, record), rows,
                             decision_rows(repo, verify=False, record=record), state)
    return {"kurulum": setup, "sira": [{**row, "durum": queue_status(row, state)}
                                      for row in rows.values()],
            "acik_sorular": opened,
            "gun_devri": bool(state.get("gun_devri")), "yasanan_gunler": state.get("yasanan", {}),
            "acik_bulgular": [row for row in state["findings"] if row["durum"] == "acik"],
            "hedef_durumlari": state["jobs"], "son_durum": state["last"],
            "arastirma": "acik" if state.get("research") else "kapali",
            "denetim_modu": mode(state), "denetlenmeyen_isler": unreviewed_jobs(state),
            "ayirt_edilemeyen_sozler": (state.get("soz_denetimi") or {}).get("ayirt_edilemeyen", []),
            "surum_karsilastirmasi": PAGE if waiting(state) else None,
            "onaylar": state["approvals"], "isci_taslaklari": state.get("worker_drafts", {}),
            "orkestrator_kararlari": state.get("orkestrator_kararlari", []),
            "uyum": state.get("uyum", []), "planin_katkilari": contributions(repo),
            "hazirlama_dongusu": state.get("dongu"),
            "biten_donguler": state.get("donguler", []),
            "kalan_saniye": state["remaining_seconds"]}


def native_state(root, repo, state, key, spec, harness, deadline, confirm_idle, executable):
    active = goal.state_path(root, repo)
    current = goal.load(root, repo) if active.exists() or active.is_symlink() else None
    job = state["jobs"].get(key)
    expected = goal.json_hash(spec)
    if job and job["spec_sha256"] != expected:
        if key == SETUP:
            raise ValueError(f"Başlamış hedefin sözleşmesi değiştirildi: {key}")
        # sync_plan has just verified the project's contract, so only the engine's wording
        # moved. A started job finishes with the text it was approved with.
        parked = parked_path(root, repo, job["goal_id"])
        if (job["status"] == "pending" and (current is None or current["goal_id"] != job["goal_id"])
                and not parked.exists() and not parked.is_symlink()):
            job["spec_sha256"] = expected  # The engine stopped before it created the goal; nothing was approved yet.
            store(root, repo, state)
        else:
            expected = job["spec_sha256"]
    if job and current and current["goal_id"] == job["goal_id"] and current["status"] == "abandoned":
        leave_work(repo, state, key, current)
        state["jobs"].pop(key)
        job = None
    if current and current["status"] not in goal.TERMINAL and (
            job is None or current["goal_id"] != job["goal_id"]):
        raise ValueError("Başka bir Goal Engine hedefi çalışıyor. Önce onu güvenli biçimde kapat.")
    if job is None:
        job = {"goal_id": secrets.token_hex(32), "spec_sha256": expected,
               "status": "pending", "reason": "", "bulgu_sayisi": len(state["findings"])}
        state["jobs"][key] = job
        store(root, repo, state)
    if current is None or current["goal_id"] != job["goal_id"]:
        parked = parked_path(root, repo, job["goal_id"])
        if parked.exists() or parked.is_symlink():
            if parked.is_symlink():
                raise ValueError("Bağlantılı bekleyen Goal Engine kaydı")
            if current is not None:
                life.save(active.with_name("goal-history-" + current["goal_id"] + ".json"), current)
            os.replace(parked, active)
            current = goal.load(root, repo)
        elif job["status"] == "pending":
            job["devraldi"] = left_work(state, key)
            left = [state["onaysiz"][name] for name in job["devraldi"]]
            current = goal.create(root, repo, spec, goal.time_left(deadline) / 60, harness,
                                  executable, goal_id=job["goal_id"], snapshot=own_start(repo, left) if left else None,
                                  base=common_base(repo, [row[3] for row in left]) if left else None)
            store(root, repo, state)
        else:
            raise ValueError("Sıradaki işe bağlı Goal Engine durumu bulunamadı")
    if current["goal_id"] != job["goal_id"] or current["spec_sha256"] != expected:
        raise ValueError("Sıradaki iş ve Goal Engine kimliği uyuşmuyor")
    if left := current.pop("rest_snapshot", None):
        current["review_snapshot"] = begin_work(repo, current["goal_id"], own_start(repo, [(current["review_snapshot"], left)]))
        goal.store(root, repo, current)
    completed = verify_completion(current, job)
    # Parked jobs may span several updates. Never cross a product approval.
    previous = state["managed_policy"]
    renewed = False
    for event in reversed(state["approvals"]):
        if event["kind"] != "reviewer_repin" or event["policy_sha256"] != previous:
            break
        previous = event["previous_policy"]
        if previous == current["approved_sha256"]:
            current["approved_sha256"] = state["managed_policy"]
            renewed = True
            break
    if completed and (key != SETUP or not renewed):
        return current
    # A setup receipt issued before checks.json changed cannot authorize product checks.
    # Reverify that same goal against the new working tree.
    if completed:
        current["status"] = "paused"
    goal.recover(current, confirm_idle)
    if goal.approval(root, repo) != current["approved_sha256"]:
        raise ValueError("Onaylı lifecycle politikası değişti. Hedefi kapatıp yeniden başlat.")
    current.update(harness=harness, executable=str(executable))
    goal.pause_path(root, repo).unlink(missing_ok=True)
    return current


def stop_status(root, repo, state, deadline, status, reason=""):
    state["remaining_seconds"] = max(0, deadline - time.monotonic())
    state["last"] = {"status": status, "reason": reason}
    store(root, repo, state)
    return state["last"]


def park_goal(root, repo, job, native=None, *, confirm_idle=False):
    """Release the shared slot only after a safe, closed Goal Engine pause."""
    active = goal.state_path(root, repo)
    if not active.exists() or not job:
        return
    native = goal.load(root, repo) if native is None else native
    if native["goal_id"] != job["goal_id"]:
        return
    if native["status"] not in goal.TERMINAL:
        goal.recover(native, confirm_idle)
        if native.get("started_at") is not None:
            raise ValueError("Bekleyen Goal Engine turu güvenli biçimde kapanmadı")
        parked = parked_path(root, repo, job["goal_id"])
        if parked.exists() or parked.is_symlink():
            raise ValueError("Bekleyen hedefin yinelenen durum kaydı")
        native["status"] = "paused"
        if native.get("review_snapshot"):  # A goal of an older engine has none.
            native["rest_snapshot"] = rest(repo, native)
        goal.store(root, repo, native)
        os.replace(active, parked)


def other_repairs(state, key, rows, blocked=()):
    """Open repairs of other jobs that are neither postponed themselves nor bound to this one, so no two wait for each other.

    blocked: jobs that wait for the owner and are left out."""
    if key not in rows or rows[key].get("tur") != "duzeltme":
        return []
    waits = blocked_targets(rows, {key: {"engelleyici": True, "hedefler": [key]}})
    return [item for item in state["findings"]
            if item["durum"] == "acik" and item["spec"] in state["done"] and item["spec"] not in rows[key]["depends_on"]
            and item["duzeltme"] not in waits and item["duzeltme"] not in blocked
            and state["jobs"].get(item["duzeltme"], {}).get("goal_id") not in state.get("bekletilen", {})]


def repairs_first(state, rows):
    """What the postponed repairs wait for, then those repairs themselves; the one postponed last comes first."""
    keys = {job["goal_id"]: key for key, job in state["jobs"].items() if key in rows}
    held = [keys[name] for name in reversed(state.get("bekletilen", {})) if name in keys]
    awaited = [item["duzeltme"] for key in held for item in other_repairs(state, key, rows)]
    return {name: rows[name] for name in (*awaited, *held)}


def waiting_for_repairs(state, key, rows, blocked):
    if rows[key].get("tur") == "duzeltme":
        finished, others = state.get("bekletilen", {}).get(state["jobs"][key]["goal_id"]), other_repairs(state, key, rows)
        # When only the owner can free the others, one more try is worth it only if some job was finished since.
        return finished is not None and bool(others) and (
            finished == len(state["done"]) or any(item["duzeltme"] not in blocked for item in others))
    return any(
        item["durum"] == "acik" and item["spec"] in state["done"] and item["duzeltme"] not in blocked
        for item in state["findings"])


def report_open_servers(root, repo, key, began):
    """Name what may still listen after a job's sessions. Nothing is closed: it could be the user's own."""
    left = [row for row in session_watch.leftovers(began) or [] if row["ports"]]
    if left:
        print(f"{key}: bu iş sürerken başlamış ve hâlâ dinleyen süreç var: {session_watch.named(left)}. İşin açık bıraktığı sunucu "
              "olabilir; motor kapatmaz.", flush=True)
        friction.note(root, repo, key, "acik-sunucu", session_watch.named(left))


def approved_product_checks(root, repo):
    approved = goal.approval(root, repo)
    checks = configured_checks(repo, approved)
    if not any(not (check["argv"][-2:] == ["check", "--lifecycle"]
                    and any(os.path.basename(arg).casefold() == "project.py" for arg in check["argv"][:-2]))
               for check in checks):
        raise ValueError("Ürün hedefleri için lifecycle'da onaylı bir ürün testi gerekli. "
                         "Proje kaydındaki urun_kontrolleri alanını ve mevcut politikayı incele.")


def drive(root, repo, state, harness, deadline, *, confirm_idle=False, owner_action=None):
    state["last"] = {"status": "running", "reason": ""}  # What stopped an earlier run no longer holds.
    store(root, repo, state)
    try:
        if owner_action in ("run", "init"):
            refresh_reviewer(root, repo, state, {"action": owner_action, "harness": harness,
                                                "id": secrets.token_hex(16)}, store, confirm_idle)
        return drive_queue(root, repo, state, harness, deadline, confirm_idle)
    except goal.BudgetExhausted as exc:
        return stop_status(root, repo, state, deadline, "budget_exhausted", str(exc))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        # Reload the durable record if a partially prepared change raised an error.
        return stop_status(root, repo, load(root, repo), deadline, "blocked", str(exc))
    finally:
        sweep(root, repo, load(root, repo))


def stop_for_project_wait(root, repo, state, key, current):
    if state["original_files"] is not None:
        verify_existing(repo, state["original_files"])
    if key == SETUP:
        witness(repo, state, IN_SESSION)  # The session before this one, if any, has just ended.
        store(root, repo, state)
        return False
    rows, _, opened = sync_plan(root, repo, state, history=current["history"])
    blocked = blocked_targets(rows, opened)
    return (key in blocked or waiting_for_repairs(state, key, rows, blocked)
            or bool(long_red(state, current, other_repairs(state, key, rows, blocked))))


def drive_queue(root, repo, state, harness, deadline, confirm_idle):
    state["harness"] = harness
    store(root, repo, state)
    if state["original_files"] is not None:
        verify_existing(repo, state["original_files"])
    try:
        paths = native_paths(state, harness)
    except ValueError as exc:
        setup = state["setup"] or {}
        if harness == "codex" and setup.get("action") == "init" and not setup.get("reviewer"):
            raise ValueError(f"{exc} Bağımsız inceleyici için native Codex de gerekli. {REVIEWER_HINT}") from exc
        raise
    require_trusts(repo, paths)
    failed = []  # Tools that brought no research in this run.
    while True:
        restore_publish(root, repo, state)
        if state["setup"] is not None:
            setup = state["setup"]
            key, spec = SETUP, setup["definition"]
            if "owner_call" not in setup:
                raise ValueError("Bekleyen kurulumun kayıtlı kullanıcı çağrısı yok")
            goal.time_left(deadline)
            if setup["action"] == "init":
                prepare_bootstrap(root, repo, state, setup.get("reviewer"), setup["owner_call"]["harness"], store)
            if due(repo, state):
                tools = with_antigravity(root, repo, state, paths)
                tool = researcher(repo, state, tools, failed)[0]
                if state.get("limitler", {}).get(tool, 0) > time.time():
                    print(f"Araştırma {tool.capitalize()} limitini bekliyor.", NO_RESEARCH, flush=True)
                waited, reason = wait_for_limit(root, repo, state, tool, store)
                deadline += waited
                if reason:
                    return stop_status(root, repo, state, deadline, "paused", f"{reason} {NO_RESEARCH}")
                gather(root, repo, state, tools, deadline, store, failed)
                continue  # Without a map the subscription was full: its equal goes on, or wait again.
        else:
            rows, final, opened = sync_plan(root, repo, state)
            if follow_wake(root, repo, state, rows, harness, paths, deadline, store):
                continue
            day, open_day = project_day.due(state, rows, opened), project_day.begun(state)
            if open_day and open_day != day:
                project_day.drop(root, repo, state, open_day, confirm_idle, store)
                continue
            if open_day:  # sync_plan holds back what it has already written until its day is over.
                deadline, stop = project_day.live(root, repo, state, rows, day, opened[day], harness, paths, deadline, confirm_idle, store)
                if stop:
                    return stop_status(root, repo, state, deadline, *stop)
                continue
            blocked = blocked_targets(rows, opened)
            # Work dropped after the final audit had begun is not in what its reviewer saw.
            unseen = mode(state) != "kapali" and left_work(state, final)
            if final in state["done"] and (unseen or state["release_version"] != life.fingerprint(repo)):
                state["done"].pop(final)
                rows, final, opened = sync_plan(root, repo, state)
            resting = {name for name in state["jobs"].keys() & rows.keys() if waiting_for_repairs(state, name, rows, blocked)}
            key = eligible({**repairs_first(state, rows), **preferred(rows, state)}, final, blocked | resting, state["done"])
            for job_key in state["jobs"].keys() & rows.keys():
                if job_key in blocked or job_key in resting:
                    park_goal(root, repo, state["jobs"][job_key], confirm_idle=confirm_idle)
            active = goal.state_path(root, repo)
            if active.exists():
                loaded = goal.load(root, repo)
                running = next((name for name, job in state["jobs"].items()
                                if job["goal_id"] == loaded["goal_id"]), None)
                if (running in rows and running not in blocked and running not in state["done"]
                        and loaded["status"] != "abandoned"):
                    key = running
            if key is None:
                if day:
                    goal.time_left(deadline)
                    deadline, stop = project_day.live(root, repo, state, rows, day, opened[day], harness, paths, deadline, confirm_idle, store)
                    if stop:
                        return stop_status(root, repo, state, deadline, *stop)
                    continue
                if blocked:
                    return stop_status(root, repo, state, deadline, "owner_question", state["paths"]["sorular"])
                if set(rows) != state["done"].keys() or any(
                        item["durum"] == "acik" for item in state["findings"]):
                    raise ValueError("Sıra veya açık bulgular doğrulanmış tamamlanma bekliyor")
                goal.time_left(deadline)
                if state.get("guncelleme"):
                    return stop_status(root, repo, state, deadline, "owner_question", present(root, repo, state))
                return stop_status(root, repo, state, deadline, "ready")
            goal.time_left(deadline)
            approved_product_checks(root, repo)
            spec = with_choices(repo, with_notes(definition(repo, rows[key], state["paths"], compare=bool(state.get("guncelleme"))), state, key), rows[key], rows)
        tool, model = pick_agent(repo, state, key, {} if key == SETUP else rows[key], harness)
        native = native_state(root, repo, state, key, spec, tool, deadline, confirm_idle, paths[tool])
        job = state["jobs"][key]
        if not verify_completion(native, job):
            if key != SETUP:
                rows, _, _ = sync_plan(root, repo, state)
                draft(root, repo, state, rows[key], native, deadline, store)
            waited, reason = wait_for_limit(root, repo, state, tool, store)
            deadline += waited
            if reason:
                return stop_status(root, repo, state, deadline, "paused", reason)
            started = time.monotonic()
            reviewed = needed(state, key, {} if key == SETUP else rows[key])
            if not reviewed:
                print(f"Bağımsız denetim yok ({mode(state)}):", key, flush=True)
            native.update(status="paused", reason="", remaining_seconds=goal.time_left(deadline), model=model, review=reviewed,
                          review_closed=mode(state) == "kapali",
                          desk=job_desk(repo, state, key, {} if key == SETUP else rows),
                          role=JOB if key != SETUP and rows[key].get("tur", "urun") in JOB_KINDS else None,
                          arastirma_notu=state.get("harita_notu", "") if key == SETUP and researching(state) else "")
            if key != SETUP and not native["history"]:  # Later turns are compared with the job's own beginning.
                native.setdefault("onceki", existing_files(repo))
            goal.store(root, repo, native)
            if key == SETUP:
                witness(repo, state, UNKNOWN if state["setup"].get("oturum") else OUTSIDE)
                state["setup"]["oturum"] = True
                store(root, repo, state)
            opened = session_watch.moment()
            native = goal.run(root, repo, native, started=started, stop=partial(stop_for_project_wait, root, repo, state, key))
            report_open_servers(root, repo, key, opened)
            if key == SETUP:
                closed = (native["status"] in ("completed", "stalled", "paused")
                          or native["status"] == "blocked" and goal.tool_errors(native["history"]) >= goal.STALL_LIMIT)
                witness(repo, state, IN_SESSION if closed else UNKNOWN)
                state["setup"]["oturum"] = native["status"] == "interrupted"  # Its processes may still be writing.
                store(root, repo, state)
            if out_of_limit(root, repo, state, native, started, store):
                continue
            if native["status"] != "completed" and state["original_files"] is not None:
                verify_existing(repo, state["original_files"])
        job.update(status=native["status"], reason=native.get("reason", ""))
        store(root, repo, state)
        requested_pause = goal.pause_requested(root, repo, native)
        if verify_completion(native, job):
            if key != SETUP and key in blocked_targets(rows, project_day.unlived(rows, questions(repo, rows), state)):
                state["jobs"].pop(key)
                sync_plan(root, repo, state, history=native["history"])
                if requested_pause:
                    return stop_status(root, repo, state, deadline, "paused")
                continue
            if key == SETUP:
                if state["original_files"] is not None:
                    verify_existing(repo, state["original_files"])
                check(repo, state=state)
                reached, waited = words_reached(root, repo, state, native, store)
                deadline += waited
                if not reached:
                    if requested_pause:
                        return stop_status(root, repo, state, deadline, "paused")
                    continue
                goal.time_left(deadline)
                approve_product(root, repo, state, native, store, deadline)
            # Stored together with the finished job, so a crash cannot lose the wake-up.
            state["uyanis"] = (None if key == SETUP or key == final else
                               {"is": key, "sorular": reviewer_questions(native["history"]), "deneme": len(native["history"])})
            first = key == SETUP and state["setup"]["action"] == "init"
            sync_plan(root, repo, state, finished=key, history=native["history"], setup=key == SETUP)
            if first and (own := contributions(repo)):  # The owner sees them before the jobs; nothing waits for an answer.
                print(f"Planı yazanın kendi katkıları; istemediğini söyle:\n{own}", flush=True)
            if requested_pause:
                return stop_status(root, repo, state, deadline, "paused")
            continue
        if key != SETUP:
            rows, _, opened = sync_plan(root, repo, state, history=native["history"])
            blocked = blocked_targets(rows, opened)
            repair_first = waiting_for_repairs(state, key, rows, blocked)
            # A stronger model meets the same wall when the defect is in another job's files.
            if (native["status"] == "paused" and key in blocked) or (
                    native["status"] in ("paused", "stalled") and repair_first):
                if not requested_pause:
                    park_goal(root, repo, job, native)
                    continue
        others = other_repairs(state, key, rows, () if native["status"] == "stalled" else blocked) if key != SETUP else ()
        paused = requested_pause and native["status"] == "paused"
        if not paused and escalate(root, repo, state, key, native, harness, store, others):
            continue
        return stop_status(root, repo, state, deadline, native["status"], job["reason"])


def ready_summary(repo, state):
    rows, _, opened, found, intake, _ = check(repo, state=state)
    opened = project_day.unlived(rows, opened, state)
    if (state["last"]["status"] != "ready" or set(rows) != state["done"].keys()
            or blocked_targets(rows, opened) or intake.keys() - found.keys()
            or any(item["durum"] == "acik" for item in found.values())):
        raise ValueError("Ürün özeti için sıra, bulgular ve son denetim kapanmış olmalı")
    locations = record_paths(repo)
    result = ["Ürün hazır, geri bildirim bekleniyor.", "", "Tamamlanan işler"]
    unreviewed = unreviewed_jobs(state)
    result.extend(f"- {name} | {definition(repo, rows[name], locations)['objective']}"
                  + (" | bağımsız denetimden geçmedi" if name in unreviewed else "") for name in state["done"])
    if state.get("onaysiz"):
        result.append(f"- Onaylanmadan bırakılan {len(state['onaysiz'])} oturumun değişikliklerini hiçbir denetçi görmedi")
    result.extend(("", document(repo, locations["devir"], locations.get("devir_bolumu")).strip()))
    result.extend(project_day.told(state, rows))
    if opened:
        result.extend(("", f"Açık ürün soruları {locations['sorular']} dosyasında."))
    result.extend(("", "Kullanıcıya anlatırken project-understanding.md içindeki 'Büyük iş bitince' bölümünü izle."))
    return "\n".join(result)
