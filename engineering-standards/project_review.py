"""Which jobs go to the independent reviewer, and what counts as finished for those that do not.

The user chooses the mode with project.py; it is kept outside the project, where a job or
planning agent has no command to change it.
"""
from project_escalation import SETUP
from project_plan import DIGEST, matches

MODES = ("kapali", "orta", "max")
UNREVIEWED = "denetlenmedi"


def mode(state):
    return state.get("review_mode") or "orta"


def needed(state, key, row):
    """A label nobody wrote counts as sensitive, so an older plan or a forgotten label is still reviewed."""
    # The plan approves the commands the engine itself will run; that is no job and keeps its reviewer.
    if key == SETUP or mode(state) == "max":
        return True
    if mode(state) == "kapali":
        return False
    free = any(entry["is"] == key and entry["durum"] == "alindi" for entry in state.get("worker_drafts", {}).values())
    return bool(free or row.get("tur") == "son-denetim" or row.get("ekran") or row.get("hassas", True))


def verify_completion(native, job):
    if native["status"] != "completed":
        return False
    last = native["history"][-1] if native["history"] else {}
    identity = last.get("receipt_identity", {})
    results = last.get("results", {})
    unreviewed = native.get("review") is False and last.get("unreviewed") is True
    if (last.get("status") != "completed" or native["goal_id"] != job["goal_id"]
            or native["spec_sha256"] != job["spec_sha256"]
            or identity.get("goal_id") != job["goal_id"]
            or identity.get("spec_sha256") != job["spec_sha256"]
            or identity.get("attempt") != native.get("attempt")
            or not matches(DIGEST, identity.get("nonce")) or not (unreviewed or matches(DIGEST, last.get("review_sha256")))
            or results != dict.fromkeys(native["spec"]["acceptance_criteria"], UNREVIEWED if unreviewed else "pass")):
        raise ValueError("Goal Engine tamamlanma makbuzu hedef veya kabul ölçütleriyle eşleşmiyor")
    return True


def mark(history):
    """How a finished job is recorded when no reviewer saw it."""
    return {"denetim": UNREVIEWED} if history and history[-1].get("unreviewed") else {}


def unreviewed_jobs(state):
    return [name for name, proof in state["done"].items() if proof.get("denetim") == UNREVIEWED]
