"""Give each job its model, and return a stuck job to the orchestrator before the owner."""
import secrets

import goal
import lifecycle as life
from project_inputs import setup_definition
from project_workers import ORDINARY

SETUP = "@kurulum"
# Owner decision, 21 December 2026: hard work and orchestration, then ordinary work.
MODELS = {"codex": ("gpt-6.3-astra", "gpt-6.2-sol"), "claude": ("opus", "sonnet")}


def choose_model(state, key, row, native, harness):
    """The orchestrator chose the difficulty; setup, audits and repairs always use the strong model."""
    strong, ordinary = MODELS.get(harness, (None, None))
    easy = key != SETUP and row.get("zorluk") in ORDINARY and row.get("tur", "urun") == "urun"
    return ordinary if easy and native["goal_id"] not in state.get("raised", []) else strong


def parked_path(root, repo, identity):
    return goal.state_path(root, repo).with_name("project-parked-" + identity + ".json")


def retire_parked_jobs(root, repo, state):
    active = goal.state_path(root, repo)
    native = goal.load(root, repo) if active.exists() else None
    for key, job in state["jobs"].items():
        if key == SETUP:
            continue
        if native and native["goal_id"] == job["goal_id"] and native["status"] == "abandoned":
            continue
        path = parked_path(root, repo, job["goal_id"])
        if not path.is_file() or path.is_symlink():
            raise ValueError("Başlamış ürün hedefi var. Önce etkin işi güvenli biçimde kapat.")
        parked = life.load(path)
        if (parked.get("status") != "paused" or parked.get("started_at") is not None
                or parked.get("goal_id") != job["goal_id"] or parked.get("spec_sha256") != job["spec_sha256"]):
            raise ValueError("Başlamış ürün hedefi var. Önce etkin işi güvenli biçimde kapat.")
    state["jobs"] = {key: job for key, job in state["jobs"].items() if key == SETUP}


def escalate(root, repo, state, key, native, harness, store):
    """Stronger model first, then one new plan. Return False when only the owner is left."""
    if native["status"] != "stalled" or key == SETUP:
        return False
    strong, ordinary = MODELS.get(harness, (None, None))
    if ordinary and native.get("model") == ordinary:
        state.setdefault("raised", []).append(native["goal_id"])
        native.update(status="paused", reason="")
        goal.store(root, repo, native)
        store(root, repo, state)
        print("Güçlü modele geçiliyor:", key, "-", strong, flush=True)
        return True
    # Another plan is worth its cost only if some job was finished since the last one.
    if state.get("replanned_at", -1) >= len(state["done"]):
        return False
    reason = native.get("reason", "")
    native["status"] = "abandoned"
    goal.store(root, repo, native)
    retire_parked_jobs(root, repo, state)
    state["replanned_at"] = len(state["done"])
    state["setup"] = {
        "action": "revise",
        "definition": setup_definition("revise", None, mode=(
            f"Takılan işi yeniden planla: {key}. Güçlü model de ilerleyemedi. Engel: {reason[:700]} "
            "İşin sözleşmesini düzelt veya onu sınanabilir işlere yeniden böl. Sahibin kararlarını değiştirme, "
            "kapsamı ve kabul ölçütlerini yalnız geçmek için daraltma. Engel gerçekten sahibin vereceği bir ürün "
            "tercihiyse sorular kaydına seçenekleriyle ekle.")),
        "owner_call": {"id": secrets.token_hex(16), "action": "stuck_job", "harness": harness, "minutes": None,
                       "inputs_sha256": state["inputs"]}}
    store(root, repo, state)
    print("Orkestratör yeniden planlıyor:", key, flush=True)
    return True
