"""Give each job its model, and return a stuck job to the orchestrator before the owner."""
import secrets
import time

import friction
import goal
import lifecycle as life
import usage_limits
from project_inputs import setup_definition
from project_orchestrator import consult, record_path
from project_plan import LIGHT_AGENTS, path_in, registry
from project_workers import ORDINARY

SETUP = "@kurulum"
ORCHESTRATORS = ("opus", "fable", "astra")
AGENTS = {"fable": ("claude", "fable"), "opus": ("claude", "opus"), "astra": ("codex", "gpt-6.3-astra"),
          "sol": ("codex", "gpt-6.2-sol"), "sonnet": ("claude", "sonnet")}
# When one subscription is full, the job goes to its equal in the other tool.
EQUALS = {"opus": "astra", "fable": "astra", "astra": "opus", "sol": "sonnet", "sonnet": "sol"}
# A check this long red says nothing for certain, so it only brings a stronger model to the job, or lets the
# repair of another job go first, and never stops it. In the 75 goals on
# record on 2026-12-27 a check stayed red for more than one turn only in the two jobs that were really stuck.
RED_TURNS = 2 * goal.STALL_LIMIT
LONGEST_WAIT = 12 * 3600  # Longer than a night: a weekly window is the user's to plan around.
# With --harness the whole project stays on one tool: its strong and its light model.
SINGLE = {"codex": ("astra", "sol"), "claude": ("opus", "sonnet")}


def choose_agent(state, key, row, harness):
    """One orchestrator plans; it names who does each job, from any tool."""
    orchestrator = state.get("orchestrator")
    if not orchestrator and harness not in SINGLE:
        return harness, None
    strong, light = ("astra", "sol") if orchestrator else SINGLE[harness]
    if key == SETUP:
        return AGENTS[available(state, orchestrator or strong)]
    # A repair has a known defect and evidence; if it proves hard, escalation still raises it.
    easy = (row.get("zorluk") in ORDINARY and row.get("tur", "urun") == "urun") or row.get("tur") == "duzeltme"
    name = (row.get("yapan") if orchestrator else None) or (light if easy else strong)
    raised = state["jobs"].get(key, {}).get("goal_id") in state.get("raised", [])
    return AGENTS[available(state, strong if raised and name in LIGHT_AGENTS else name)]


def available(state, name):
    """The user's own choice of a single tool is kept; then the engine waits instead."""
    full, now = state.get("limitler", {}), time.time()
    if (state.get("orchestrator") and full.get(AGENTS[name][0], 0) > now
            and full.get(AGENTS[EQUALS[name]][0], 0) <= now):
        return EQUALS[name]
    return name


def note_limit(state, harness, repo, since):
    reset = usage_limits.full_until(harness, repo, since)
    if reset and state.setdefault("limitler", {}).get(harness) != reset + 60:
        state["limitler"][harness] = reset + 60
        print(f"{harness} limiti dolu, {time.strftime('%d.%m %H:%M', time.localtime(reset))} açılıyor.", flush=True)
    return bool(reset)


def pick_agent(repo, state, key, row, harness):
    if state.get("orchestrator") or harness == "codex":
        note_limit(state, "codex", repo, 0)
    return choose_agent(state, key, row, harness)


def wait_for_limit(root, repo, state, tool, store):
    """Sleep until the tool opens. Return the seconds slept and why the run must stop, if it must.

    A free model has already written what it could; only the review and the paid agent need the
    subscription. Waiting spends no tokens, so it is not taken from the user's budget."""
    reset, started = state.get("limitler", {}).get(tool, 0), time.time()
    if reset <= started:
        return 0, ""
    store(root, repo, state)
    when = time.strftime("%d.%m %H:%M", time.localtime(reset))
    if reset - started > LONGEST_WAIT:
        return 0, f"{tool} limiti {when} açılıyor. O saatten sonra run ile sürdür."
    print(f"{tool} limitinin açılması bekleniyor: {when}", flush=True)
    while time.time() < reset:
        if goal.pause_path(root, repo).exists():
            return time.time() - started, f"{tool} limiti beklenirken duraklatıldı."
        time.sleep(min(30, max(1, reset - time.time())))
    return time.time() - started, ""


def out_of_limit(root, repo, state, native, started, store):
    """A session refused for its limit did nothing wrong: free the job instead of asking the owner."""
    since = time.time() - (time.monotonic() - started)
    if native["status"] not in ("interrupted", "blocked") or not note_limit(state, native["harness"], repo, since):
        return False
    native.update(status="paused", reason="", attempt=None, started_at=None)
    goal.store(root, repo, native)
    store(root, repo, state)
    return True


def native_paths(state, harness):
    """Find every tool before the first turn, not in the middle of the project."""
    names = ("claude", "codex") if state.get("orchestrator") else (harness,)
    return {name: goal.native_path(name, state.get("executables", {}).get(name)) for name in names}


def parked_path(root, repo, identity):
    return goal.state_path(root, repo).with_name("project-parked-" + identity + ".json")


def retire_parked_jobs(root, repo, state):
    from project_versions import leave_work  # It builds on this module.
    active = goal.state_path(root, repo)
    native = goal.load(root, repo) if active.exists() else None
    for key, job in state["jobs"].items():
        if key == SETUP:
            continue
        if native and native["goal_id"] == job["goal_id"] and native["status"] == "abandoned":
            leave_work(repo, state, key, native)
            continue
        path = parked_path(root, repo, job["goal_id"])
        if not path.is_file() or path.is_symlink():
            raise ValueError("Başlamış ürün hedefi var. Önce etkin işi güvenli biçimde kapat.")
        parked = life.load(path)
        if (parked.get("status") != "paused" or parked.get("started_at") is not None
                or parked.get("goal_id") != job["goal_id"] or parked.get("spec_sha256") != job["spec_sha256"]):
            raise ValueError("Başlamış ürün hedefi var. Önce etkin işi güvenli biçimde kapat.")
        leave_work(repo, state, key, parked)
    state["jobs"] = {key: job for key, job in state["jobs"].items() if key == SETUP}


def own_record(repo, state, key):
    path = path_in(repo, record_path(state["paths"], key))
    return path.read_text(encoding="utf-8-sig") if path.is_file() else ""


def red_checks(history, turns=RED_TURNS):
    """What the checks said last that failed in every one of the last turns, whatever else they printed."""
    failed = [{check["check_id"]: check["message"] for check in row.get("failed_checks", [])} for row in history[-turns:]]
    return [said for name, said in failed[-1].items() if all(name in row for row in failed)] if len(failed) == turns else []


def is_light(native):
    return (native["harness"], native.get("model")) in [AGENTS[name] for name in LIGHT_AGENTS]


def can_rise(state, native, others):
    return bool(others) or is_light(native) and native["goal_id"] not in state.get("raised", [])


def long_red(state, native, others=()):
    """Why a job that is not known to be stuck goes up all the same; empty while it gets on or nobody is left to ask."""
    said = red_checks(native["history"][native.get("yukseltildi", 0):])
    if not said or not can_rise(state, native, others):
        return ""
    return f"Aynı kontrol {RED_TURNS} turdur kırmızı, çıktısı her turda değişse de: {', '.join(said)}."


def escalate(root, repo, state, key, native, harness, store, others=()):
    """Stronger model first, then one new plan. Return False when only the owner is left.

    others: open repairs of other jobs that a stuck repair may be waiting for; for one that is only long red, none that waits
    for the owner."""
    reason = native.get("reason", "") if native["status"] == "stalled" else long_red(state, native, others) if native["status"] == "paused" else ""
    stuck = native["status"] == "stalled"
    if key == SETUP or not stuck and not reason:
        return False
    light = is_light(native)
    # A long red check alone never takes a job away: fewer failures each turn can look just like the same ones.
    replannable = stuck and state.get("replanned_at", -1) < len(state["done"])
    # A stronger model cannot settle whether the job itself was described wrongly.
    disputed = replannable and "İtiraz:" in own_record(repo, state, key)
    # A stronger model meets the same wall when this repair itself reported the defect in another job's files.
    reported = others and any(item in others for item in state["findings"][state["jobs"][key].get("bulgu_sayisi", len(state["findings"])):])
    if light and not disputed and not reported and native["goal_id"] not in state.get("raised", []):
        state.setdefault("raised", []).append(native["goal_id"])
        native.update(status="paused", reason="", yukseltildi=len(native["history"]))
        goal.store(root, repo, native)
        store(root, repo, state)
        print("Güçlü modele geçiliyor:", key, flush=True)
        friction.note(root, repo, key, "guclu-model", reason)
        return True
    if others:
        held = state.setdefault("bekletilen", {})
        held.pop(native["goal_id"], None)  # The order tells which repair was postponed last.
        held[native["goal_id"]] = len(state["done"]) if stuck else -1  # One that may be getting on never rests until the owner answers.
        native.update(status="paused", reason="", yukseltildi=len(native["history"]))
        goal.store(root, repo, native)
        store(root, repo, state)
        print("Önce başka işin düzeltmesi yapılıyor:", ", ".join(item["id"] for item in others), flush=True)
        return True
    # Another plan is worth its cost only if some job was finished since the last one.
    if not replannable:
        return False
    native["status"] = "abandoned"
    goal.store(root, repo, native)
    state["replanned_at"] = len(state["done"])
    print("Orkestratör yeniden planlıyor:", key, flush=True)
    friction.note(root, repo, key, "yeniden-plan", reason)
    replan(root, repo, state, harness, "stuck_job", (
        f"Takılan işi yeniden planla: {key}. "
        + (f"İşi yapan denetçinin bulgusuna itiraz etti, yeni denetçi bulguyu açık tuttu: {record_path(state['paths'], key)} "
           "kaydını oku. Denetimi yeniden yapma; işi veya ölçütü yanlış tarif edip etmediğine bak. "
           if disputed else "Güçlü model de ilerleyemedi. ") + f"Engel: {reason[:700]} "
        "İşin sözleşmesini düzelt veya onu sınanabilir işlere yeniden böl. Kullanıcının kararlarını değiştirme, "
        "kapsamı ve kabul ölçütlerini yalnız geçmek için daraltma. Engel gerçekten kullanıcının vereceği bir ürün "
        "tercihiyse sorular kaydına seçenekleriyle ekle."), store)
    return True


def replan(root, repo, state, harness, action, mode, store):
    """Open one full planning turn for the orchestrator."""
    retire_parked_jobs(root, repo, state)
    # Hand-written records of an older project have no place for research.
    plain = registry(repo).get("plan_ozeti") is not None
    research = state.get("research") and plain
    compare = plain and (state.get("guncelleme") or {}).get("eski")
    state["setup"] = {"action": "revise", "definition": setup_definition("revise", None, mode=mode, research=research, compare=compare),
                      "owner_call": {"id": secrets.token_hex(16), "action": action, "harness": harness, "minutes": None,
                                     "inputs_sha256": state["inputs"]}}
    store(root, repo, state)


def follow_wake(root, repo, state, rows, harness, paths, deadline, store):
    """Let the orchestrator read the finished job's record. True when it opened a new plan."""
    agent = choose_agent(state, SETUP, {}, harness)
    wake = state.get("uyanis")
    if not wake or agent[1] is None:
        state["uyanis"] = None
        return False
    friction.from_record(root, repo, wake["is"], own_record(repo, state, wake["is"]))
    if wake.get("deneme", 0) >= friction.SEEN:
        friction.note(root, repo, wake["is"], "cok-deneme", f"{wake['deneme']} turda kabul edildi")
    answer = consult(repo, rows, state, agent, paths[agent[0]], deadline)
    if answer["plan"] == "surdur":
        store(root, repo, state)
        return False
    questions = " ".join(wake["sorular"])
    replan(root, repo, state, harness, "orchestrator", (
        f"Planı güncelle. Biten iş: {wake['is']}. Gerekçen: {answer['neden']} "
        + (f"Denetçinin sorusu: {questions} " if questions else "")
        + f"İşi yapanın kaydı: {record_path(state['paths'], wake['is'])}. Yalnız etkilenen işleri değiştir veya "
        "düzeltme işi ekle; biten ve etkilenmeyen işlerin sözleşmesine dokunma. Cevap kullanıcının kararlarında yoksa "
        "ve gerçekten onun ürün tercihiyse sorular kaydına seçenekleriyle ekle."), store)
    return True
