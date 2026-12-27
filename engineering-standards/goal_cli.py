"""Command-line interface for the Goal Engine's owner-operated commands."""
import argparse
import json
from pathlib import Path
import subprocess
import time


def main(engine):
    engine.configure_cli_output()
    parser = argparse.ArgumentParser(description=engine.__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    start = sub.add_parser("start")
    start.add_argument("--goal-file", type=Path, required=True)
    start.add_argument("--minutes", type=int, required=True)
    start.add_argument("--harness", choices=engine.HARNESSES, required=True)
    start.add_argument("--executable")
    resume = sub.add_parser("resume")
    resume.add_argument("--minutes", type=int, default=0, help="Additional owner-approved runtime budget")
    resume.add_argument("--harness", choices=engine.HARNESSES)
    resume.add_argument("--executable")
    resume.add_argument("--confirm-idle", action="store_true")
    for action in ("status", "pause"):
        sub.add_parser(action)
    abandon = sub.add_parser("abandon")
    abandon.add_argument("--confirm-idle", action="store_true")
    args = parser.parse_args()
    life = engine.life
    root = life.ROOT
    started = time.monotonic()
    try:
        repo = life.project(Path.cwd())
        if args.action == "status":
            print(json.dumps(engine.load(root, repo), ensure_ascii=True))
            return
        if args.action == "pause":
            state = engine.load(root, repo)
            if state["status"] in engine.TERMINAL:
                raise ValueError("Goal already closed")
            life.save(engine.pause_path(root, repo), {"goal_id": state["goal_id"]})
            print("Pause requested; the current turn may finish.")
            return
        engine.check_controller_entry()
        with engine.lock(root, repo):
            if args.action == "abandon":
                state = engine.load(root, repo)
                if state["status"] in engine.TERMINAL:
                    raise ValueError("Goal already closed")
                engine.recover(state, args.confirm_idle)
                state["status"] = "abandoned"
                engine.store(root, repo, state)
                print("Goal abandoned without reverting project files")
                return
            if args.action == "start":
                engine.require_trusts(repo, [args.harness])  # Before anything is stored, so the same command starts it later.
                definition = engine.read_definition(args.goal_file, repo)
                state = engine.create(root, repo, definition, args.minutes, args.harness,
                                      engine.native_path(args.harness, args.executable))
            else:
                state = engine.resume_goal(root, repo, args)
            state = engine.run(root, repo, state, started=started)
            print(json.dumps({"goal_id": state["goal_id"], "status": state["status"],
                              "reason": state.get("reason", ""), "remaining_seconds": state["remaining_seconds"]},
                             ensure_ascii=True))
            if state["status"] not in ("completed", "paused"):
                raise SystemExit(1)
    except (OSError, ValueError, TypeError, KeyError, subprocess.TimeoutExpired) as exc:
        parser.exit(1, "ERROR: " + str(exc) + "\n")
