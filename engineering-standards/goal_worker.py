"""Close a free model's finished job through the ordinary gate, without opening a paid session.

The free model already wrote the files and its own record. This process only stands where
the native CLI would: it opens the managed turn, hands in the model's own words and closes
the turn. The same approved checks and the same independent review decide.
"""
import json
import os
from pathlib import Path
import sys

import lifecycle as life
from lifecycle.models import GOAL_ATTEMPT_ENV, GOAL_SESSION_SCOPE

EXPERIENCE_LIMIT = 6000


def first_turn(state):
    """A free model's work goes to the reviewer once; after a rejection the main agent repairs it."""
    return bool(state.get("worker_job")) and not state["history"]


def command(root, state):
    return [sys.executable, "-B", str(Path(__file__).resolve()), str(root), state["harness"], json.dumps(state["worker_job"])]


def close(root, harness, job, prompt, repo):
    attempt = os.environ[GOAL_ATTEMPT_ENV].removeprefix(GOAL_SESSION_SCOPE)
    payload = {"cwd": str(repo), "session_id": "worker-" + attempt, "turn_id": attempt, "prompt": prompt}
    if harness == "antigravity":
        payload.update(workspacePaths=[str(repo)], conversationId=payload["session_id"], invocationNum=0,
                       lastUserInput=prompt, fullyIdle=True)
    life.dispatch(root, harness, "PreInvocation" if harness == "antigravity" else "UserPromptSubmit", payload)
    path = life.session_path(root, repo, life.scope(harness, payload)[1])
    turn = life.load(path)
    try:
        words = (repo / job["kayit"]).read_text(encoding="utf-8-sig").strip()[:EXPERIENCE_LIMIT]
        life.submit(root, path.stem.removeprefix("turn-") + "." + turn["nonce"], {
            "decision_review": f"Free model {job['model']} did this job. Its own record is {job['kayit']}; "
                               "it cannot change the owner's decisions.",
            "experience": f"Files written by {job['model']}: " + ", ".join(job["dosyalar"]) + ".\n" + words,
            "none": "A single product job by a free model. Its observations are in its own record, "
                    "and it proposes no cross-project note."}, repo)
    except (OSError, ValueError, KeyError) as exc:
        # Without a submission the gate stays closed and the main agent takes over.
        print("Free job could not be handed in:", exc, file=sys.stderr, flush=True)
    life.dispatch(root, harness, "Stop", payload)


if __name__ == "__main__":
    close(Path(sys.argv[1]), sys.argv[2], json.loads(sys.argv[3]), sys.stdin.buffer.read().decode("utf-8"),
          life.project(Path.cwd()))
