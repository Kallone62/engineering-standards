"""Opt-in engineering lifecycle. No new model, raw chat log or personal-memory bridge.

Local state is not a security boundary against an agent with the same OS permissions.
"""
import argparse
import json
from pathlib import Path
import secrets
import stat
import subprocess
import sys
import assurance
import observations
from . import models as _models
from . import storage as _storage
from . import state_machine as _state_machine
from . import evaluation as _evaluation
from . import campaigns as _campaigns
from . import release as _release


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    on = sub.add_parser("enable")
    on.add_argument("project", type=Path, nargs="?", default=Path.cwd())
    on.add_argument("--approve-checks", action="store_true")
    status = sub.add_parser("status")
    status.add_argument("project", type=Path, nargs="?", default=Path.cwd())
    sub.add_parser("guidance")
    turn_context = sub.add_parser("turn-context")
    turn_context.add_argument("token")
    turn_context.add_argument("--goal", action="store_true", help="Require this turn to still carry its goal")
    memory_search = sub.add_parser("memory-recall")
    search_by = memory_search.add_mutually_exclusive_group(required=True)
    search_by.add_argument("query", nargs="?")
    search_by.add_argument("--turn", metavar="TOKEN", help="Read this turn's selected note revisions")
    evaluation = sub.add_parser("evaluation")
    evaluation.add_argument("project", type=Path, nargs="?")
    evaluation.add_argument("--all", action="store_true")
    signals = sub.add_parser("improvement-signals")
    signals.add_argument("project", type=Path, nargs="?")
    signals.add_argument("--all", action="store_true")
    cross = sub.add_parser("cross-project-evidence")
    cross.add_argument("signal")
    diagnostic = sub.add_parser("diagnostics")
    diagnostic.add_argument("--turn")
    sub.add_parser("deployment-evaluation")
    history = sub.add_parser("improvement-history")
    history.add_argument("--objective")
    history.add_argument("--limit", type=int, default=8)
    approval = sub.add_parser("improvement-approve")
    approval.add_argument("plan", type=Path)
    approval.add_argument("--signal")
    execute = sub.add_parser("improvement-run")
    execute.add_argument("id")
    adoption = sub.add_parser("improvement-adopt")
    adoption.add_argument("id")
    standing = sub.add_parser("improvement-authorize")
    standing.add_argument("policy_file", type=Path)
    setup = sub.add_parser("improvement-setup")
    setup.add_argument("--days", type=int, required=True)
    setup.add_argument("--max-campaigns", type=int, required=True)
    setup.add_argument("--campaign-seconds", type=int, required=True)
    setup.add_argument("--ci-seconds", type=int, required=True)
    setup.add_argument("--codex")
    setup.add_argument("--gh")
    setup.add_argument("--harbor-suites", type=Path)
    setup.add_argument("--cross-project", action="store_true")
    setup.add_argument("--cross-project-detail", action="append", default=[], metavar="PROJECT_ID")
    setup.add_argument("--publish", action="store_true")
    setup.add_argument("--install", action="store_true")
    auto = sub.add_parser("improvement-auto")
    auto.add_argument("request_file", type=Path)
    release = sub.add_parser("improvement-release")
    release.add_argument("id")
    sub.add_parser("improvement-revoke")
    sub.add_parser("sync-memory")
    recovery = sub.add_parser("recover-checkpoint")
    recovery.add_argument("id")
    recovery.add_argument("--to", type=Path, required=True)
    checkpoint = sub.add_parser("checkpoint")
    off = sub.add_parser("disable")
    off.add_argument("project", type=Path, nargs="?", default=Path.cwd())
    proposal = sub.add_parser("submit")
    proposal.add_argument("token")
    proposal.add_argument("--file", required=True, help="UTF-8 JSON file or - for stdin")
    report = sub.add_parser("reflect")
    report.add_argument("token")
    report.add_argument("--decision-review", required=True)
    report.add_argument("--experience", help="Sanitized attempts, results, user corrections and evidence")
    report.add_argument("--existing-note", nargs=2, metavar=("SOURCE", "COMMIT"),
                        help="With --none, cite an unchanged concept note in the memory repository")
    group = report.add_mutually_exclusive_group(required=True)
    group.add_argument("--none")
    group.add_argument("--note", action="append")
    args = parser.parse_args()
    try:
        if args.action == "enable":
            print("Enabled:", _storage.enable(_models.ROOT, args.project, args.approve_checks))
        elif args.action == "guidance":
            sys.stdout.reconfigure(encoding="utf-8")
            print(_models.LIFECYCLE_GUIDANCE)
        elif args.action == "turn-context":
            repo, active, state = _state_machine.active_turn(_models.ROOT, args.token)
            if args.goal and state.get("goal_binding") is None:
                raise _models.GoalResumeError("The requested turn has lost its goal binding.")
            sys.stdout.reconfigure(encoding="utf-8")
            print(_state_machine.restored_turn(_models.ROOT, repo, active, state, args.token))
        elif args.action == "memory-recall":
            if args.turn is not None:
                hits = _state_machine.turn_notes(_models.ROOT, args.turn)
            else:
                repo = _storage.project(Path.cwd())
                if _storage.policy(_models.ROOT, repo) is None:
                    raise ValueError("Lifecycle must be enabled")
                try:
                    hits = _storage.recall(_storage.vault_path(), args.query, _models.ROOT)
                except (OSError, ValueError) as exc:  # Codex may write only in the project, so there the engine cannot renew its index.
                    try:
                        hits = _storage.recall(_storage.vault_path(), args.query, _models.ROOT, read_only=True)
                        print("Index not renewed, searched as it is: " + str(exc), file=sys.stderr)
                    except (OSError, ValueError):  # There it may not even read the index; the engine outside the sandbox searches for it.
                        import recall_relay
                        try:
                            hits = recall_relay.ask(_models.ROOT, repo, args.query)
                        except (OSError, ValueError) as refused:
                            raise ValueError(f"Memory was not searched, so this is not an empty result: {refused}. Here: {exc}") from None
            print(json.dumps(hits, ensure_ascii=True))
        elif args.action == "status":
            repo = _storage.project(args.project)
            active = _storage.policy(_models.ROOT, repo)
            turns, unreadable = [], 0
            if active is not None:
                for path in _storage.state_dir(_models.ROOT).glob("turn-*.json"):
                    try:
                        item = _storage.load(path)
                        if not isinstance(item.get("project"), str):
                            raise ValueError("Missing project identity")
                        if item["project"] == str(repo):
                            turns.append({"updated": path.stat().st_mtime, "status": item.get("status"),
                                          "recall_ok": item.get("recall_ok"), "failures": item.get("failures", []),
                                          "verified_version": item.get("verified_version"), "local_verified_version": item.get("local_verified_version"),
                                          "sync": item.get("sync"), "independent_evidence": item.get("independent_evidence"),
                                          "rejected_review": item.get("rejected_review"),
                                          "checkpoint": item.get("checkpoint"), "observations": item.get("observations"),
                                          "check_diagnostics": item.get("check_diagnostics", [])[-8:],
                                          "submission_applied": bool(item.get("submission_sha256"))})
                    except (OSError, ValueError, TypeError, KeyError):
                        unreadable += 1
            print(json.dumps({"enabled": active is not None, "checks_approved": bool(active and active["checks_sha256"]),
                              "unreadable_turn_records": unreadable,
                              "recent": sorted(turns, key=lambda x: x["updated"], reverse=True)[:5]}, ensure_ascii=True))
        elif args.action in ("checkpoint", "recover-checkpoint"):
            repo = _storage.project(Path.cwd())
            if _storage.policy(_models.ROOT, repo) is None:
                raise ValueError("Lifecycle must be enabled for checkpoint operations")
            result = (observations.checkpoint(_models.ROOT, repo, secrets.token_hex(32)) if args.action == "checkpoint"
                      else observations.recover(_models.ROOT, repo, args.id, args.to))
            print(json.dumps(result, ensure_ascii=True))
        elif args.action == "evaluation":
            if args.all and args.project is not None:
                raise ValueError("Select a project or --all")
            result = _evaluation.evaluation_all(_models.ROOT) if args.all else _evaluation.evaluation_report(_models.ROOT, _storage.project(args.project or Path.cwd()))
            print(json.dumps(result, ensure_ascii=True))
        elif args.action == "cross-project-evidence":
            print(json.dumps(_evaluation.cross_project_evidence(_models.ROOT,_storage.project(Path.cwd()),args.signal),ensure_ascii=True))
        elif args.action == "improvement-history":
            import autonomy
            repo = _storage.project(Path.cwd())
            if _storage.policy(_models.ROOT, repo) is None:
                raise ValueError("Lifecycle must be enabled")
            print(json.dumps(autonomy.campaign_history(_models.ROOT, repo, args.objective, args.limit),
                             ensure_ascii=True))
        elif args.action == "deployment-evaluation":
            repo = _storage.project(Path.cwd())
            if _storage.policy(_models.ROOT,repo) is None:
                raise ValueError("Lifecycle must be enabled")
            print(json.dumps(_campaigns.deployment_observations(_models.ROOT,repo),ensure_ascii=True))
        elif args.action == "diagnostics":
            repo = _storage.project(Path.cwd())
            if _storage.policy(_models.ROOT, repo) is None:
                raise ValueError("Lifecycle must be enabled")
            print(json.dumps(_evaluation.diagnostic_report(_models.ROOT, repo, args.turn), ensure_ascii=True))
        elif args.action == "improvement-signals":
            if args.all:
                if args.project is not None:
                    raise ValueError("Select a project or --all")
                print(json.dumps(_evaluation.cross_project_signals(_models.ROOT), ensure_ascii=True))
            else:
                repo = _storage.project(args.project or Path.cwd())
                active = _storage.policy(_models.ROOT, repo)
                if active is None:
                    raise ValueError("Lifecycle must be enabled")
                print(json.dumps(_campaigns.improvement_signals(_models.ROOT, repo, active), ensure_ascii=True))
        elif args.action == "improvement-approve":
            repo = _storage.project(Path.cwd())
            plan = json.loads(_storage.read_cli_input(args.plan, repo, external=True).decode("utf-8-sig"))
            print(json.dumps(_campaigns.approve_campaign(_models.ROOT, repo, plan, args.signal), ensure_ascii=True))
        elif args.action == "improvement-run":
            result = _campaigns.run_approved_campaign(_models.ROOT, _storage.project(Path.cwd()), args.id)
            print(json.dumps({"campaign_id": result["campaign_id"], "status": result["status"],
                              "promotion_authorized": False}, ensure_ascii=True))
            if result["status"] != "ready_for_independent_review":
                raise SystemExit(1)
        elif args.action == "improvement-adopt":
            result = _release.adopt_campaign(_models.ROOT, _storage.project(Path.cwd()), args.id)
            print(json.dumps(result, ensure_ascii=True))
        elif args.action == "improvement-setup":
            import autonomy
            repo = _storage.project(Path.cwd())
            suites = None
            if args.harbor_suites is not None:
                suites = json.loads(_storage.read_cli_input(args.harbor_suites, repo, external=True).decode("utf-8-sig"))
            result = autonomy.bootstrap(_models.ROOT, repo, args.days, args.max_campaigns,
                                        args.campaign_seconds, args.ci_seconds, args.publish,
                                        args.install, args.codex, args.gh, suites, args.cross_project,
                                        args.cross_project_detail)
            print(json.dumps(result, ensure_ascii=True))
        elif args.action in ("improvement-authorize", "improvement-auto", "improvement-release", "improvement-revoke"):
            import autonomy
            repo = _storage.project(Path.cwd())
            if args.action in ("improvement-authorize", "improvement-auto"):
                path = args.policy_file if args.action == "improvement-authorize" else args.request_file
                data = json.loads(_storage.read_cli_input(
                    path, repo, external=args.action == "improvement-authorize").decode("utf-8-sig"))
                result = (autonomy.authorize(_models.ROOT, repo, data) if args.action == "improvement-authorize"
                          else autonomy.run(_models.ROOT, repo, data))
            elif args.action == "improvement-release":
                result = autonomy.release(_models.ROOT, repo, args.id)
            else:
                result = autonomy.revoke(_models.ROOT, repo)
            print(json.dumps(result, ensure_ascii=True))
        elif args.action == "sync-memory":
            result = assurance.synchronize(_storage.vault_path())
            print(json.dumps(result, ensure_ascii=True))
            if result["status"] != "synced":
                raise SystemExit(1)
        elif args.action == "submit":
            if args.file == "-":
                raw = sys.stdin.buffer.read(_models.MAX_SUBMISSION_BYTES + 1)
            else:
                repo, _, _ = _state_machine.active_turn(_models.ROOT, args.token)
                raw = _storage.read_cli_input(args.file, repo, external=False)
            if len(raw) > _models.MAX_SUBMISSION_BYTES:
                raise ValueError("Learning submission too large")
            result = _state_machine.submit(_models.ROOT, args.token, json.loads(raw.decode("utf-8-sig")))
            print(json.dumps(result, ensure_ascii=True))
        elif args.action == "disable":
            _storage.policy_path(_models.ROOT, _storage.project(args.project)).unlink(missing_ok=True)
            print("Disabled")
        else:
            reference = dict(zip(("source", "commit"), args.existing_note)) if args.existing_note else None
            _state_machine.reflect(_models.ROOT, args.token, args.none, args.note or [], decision_review=args.decision_review,
                    experience=args.experience, existing_note=reference)
            print("Reflection recorded for current project version.")
    except (OSError, ValueError, TypeError, KeyError, subprocess.TimeoutExpired) as exc:
        parser.exit(1, "ERROR: " + str(exc) + "\n")
