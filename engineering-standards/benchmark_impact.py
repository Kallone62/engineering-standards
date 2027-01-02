#!/usr/bin/env python3
"""Controlled public pilot: native Codex vs principles + local enforcement.

Harbor owns agent execution, isolated environments and independent grading.
This deliberately is NOT the version-improvement gate or a full-stack claim.
No production homes, private repositories or credentials are mounted.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

import harbor_eval as harbor
import benchmark_tasks as task_pack
from hook_runtime import LIFECYCLE_PACKAGE_FILES, rule_catalog

HERE=Path(__file__).resolve().parent
ARMS=("native","engineering")
IMPORTS={"native":"benchmark_agent:NativePilotCodex",
         "engineering":"benchmark_agent:EngineeringPilotCodex"}
RUNTIME=("install.py","hook_runtime.py","hook_config.py","lifecycle.py","assurance.py",
         "observations.py","experiments.py","improvement.py","independent_eval.py",
         "autonomy.py","harbor_eval.py")
DOCUMENTS=("ai-muhendislik-ilkeleri.md","kod-muhendisligi-ilkeleri.md","gorev-ajani-ilkeleri.md")
PROJECT_RUNTIME = ("project.py", "project_plan.py", "project_inputs.py", "project_runtime.py",
                   "project_repairs.py", "project_policy.py", "project_workers.py", "project_escalation.py",
                   "project_orchestrator.py", "project_research.py", "project_review.py", "project_modules.py", "project_angles.py", "project_shape.py",
                   "project_angle_review.py", "project_words_review.py", "project_versions.py", "project_map.py", "project_day.py", "project_loop_git.py", "project_loop_copy.py", "project_loop_audit.py",
                   "project_loop_work.py", "project_loops.py", "loop-profiles.json", "plan_files.py",
                   "project-bootstrap.md", "project-context.md",
                   "project-spec.md", "project-handoff.md", "project-questions.md", "project-repair.md",
                   "project-icm-license.txt")
LATER_GUIDES = ("project-understanding.md", "project-research.md",
                *("model-" + name + ".md" for name in ("astra", "opus", "sol", "sonnet", "ucretsiz")))


def export_runtime(repo,revision,folder,deadline=None):
    """Export only exact runtime and binding documents; never tasks/oracles."""
    def git(*args):
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=True,
                              timeout=harbor.remaining(deadline) if deadline is not None else None).stdout

    files=["engineering-standards/"+name for name in RUNTIME]
    goal_module = "engineering-standards/goal.py"
    goal_cli = "engineering-standards/goal_cli.py"
    project_guide = "docs/project-engine.md"
    project_files = {"engineering-standards/" + name for name in PROJECT_RUNTIME}
    method_modules = {"engineering-standards/methods.py", "engineering-standards/method_admission.py"}
    worker_files = {"engineering-standards/workers.py", "engineering-standards/worker_lanes.json", "docs/workers.md"}
    findings_module = "engineering-standards/review_findings.py"
    session_module = "engineering-standards/review_session.py"
    words_module = "engineering-standards/owner_words.py"
    desk_modules = ("engineering-standards/clean_session.py", "engineering-standards/hook_config.py",
                    "engineering-standards/session_watch.py", "engineering-standards/recall_relay.py",
                    "engineering-standards/usage_limits.py",
                    "engineering-standards/write_guard.py", "engineering-standards/friction.py",
                    "engineering-standards/decisions.py", "engineering-standards/reminders.py")
    roles_module = "engineering-standards/goal_roles.py"
    worker_module = "engineering-standards/goal_worker.py"
    suite_module = "engineering-standards/suite_paths.py"
    optional = set(git("ls-tree", "--name-only", revision, "--", goal_module, goal_cli, project_guide,
                       *("engineering-standards/" + name for name in LATER_GUIDES), findings_module, session_module, words_module, *desk_modules, roles_module, worker_module, suite_module, *sorted(method_modules | project_files | worker_files))
                   .decode("utf-8").splitlines())
    original_project = project_files - {"engineering-standards/project_policy.py",
                                        "engineering-standards/project_workers.py",
                                        "engineering-standards/project_escalation.py",
                                        "engineering-standards/project_orchestrator.py",
                                        "engineering-standards/project_research.py",
                                        "engineering-standards/project_review.py",
                                        "engineering-standards/project_angles.py",
                                        "engineering-standards/project_shape.py",
                                        "engineering-standards/project_angle_review.py",
                                        "engineering-standards/project_words_review.py",
                                        "engineering-standards/project_versions.py",
                                        "engineering-standards/project_map.py",
                                        "engineering-standards/project_day.py",
                                        *("engineering-standards/" + name for name in (
                                            "project_loop_git.py", "project_loop_copy.py", "project_loop_audit.py", "project_loop_work.py", "project_loops.py",
                                            "loop-profiles.json")),
                                        "engineering-standards/project_modules.py"}
    if optional & project_files and not (original_project | {goal_module, goal_cli}) <= optional:
        raise ValueError("Frozen project runtime missing files")
    if optional & method_modules and not method_modules <= optional:
        raise ValueError("Frozen method runtime missing files")
    if optional & worker_files and not worker_files <= optional:
        raise ValueError("Frozen worker runtime missing files")
    files.extend(sorted(optional))
    # Read the requested revision, not the currently installed package. Legacy
    # monolithic revisions contain no package; packaged revisions export all parts.
    package = "engineering-standards/lifecycle/"
    package_files = set(git("ls-tree", "-r", "--name-only", revision, "--", package)
                        .decode("utf-8").splitlines())
    review_modules = {package + name for name in ("review_evidence.py", "diagnostics.py")}
    review_runtime = review_modules | {findings_module}
    present = (package_files | optional) & review_runtime
    if present and present != review_runtime:
        raise ValueError("Frozen review runtime missing files")
    if package_files:
        expected = {package + name for name in LIFECYCLE_PACKAGE_FILES}
        if not method_modules <= optional:
            expected.remove(package + "release.py")
        if not present:
            expected.difference_update(review_modules)
        if package_files != expected:
            raise ValueError("Frozen lifecycle package missing or unexpected files")
        files.extend(sorted(package_files))
    files.extend("docs/"+name for name in DOCUMENTS)
    rule_files = set(git("ls-tree", "-r", "--name-only", revision, "--", "docs/rules/")
                     .decode("utf-8").splitlines())
    if rule_files:
        catalog = json.loads(git("show", revision + ":docs/rules/sources.json"))
        if catalog.get("schema") == 1:  # Preserve export of the earlier draft pack.
            names = {"architecture.md", "testing.md", "error-handling.md", "source-research.md",
                     "prompt-and-eval.md", "agent-safety.md", "memory.md", "memory-learning.md",
                     "memory-capabilities.md"}
        else:
            names, _ = rule_catalog(catalog)
        if rule_files != {"docs/rules/" + name for name in ("index.md", "sources.json", *names)}:
            raise ValueError("Frozen scoped rules missing or unexpected files")
        files.extend(sorted(rule_files))
    for name in files:
        p=folder/name
        p.parent.mkdir(parents=True,exist_ok=True)
        content = git("show", revision + ":" + name)
        if not content or len(content)>harbor.MAX_BYTES:
            raise ValueError("Missing or oversized frozen runtime")
        p.write_bytes(content)
    return harbor.digest(harbor.canonical([[n,harbor.digest((folder/n).read_bytes())] for n in files]))


def configuration(arm,dataset,export,jobs,model,codex_version,effort,k):
    if arm not in ARMS:
        raise ValueError("Invalid arm")
    env={"type":"docker","delete":True}
    if arm=="engineering":
        env["mounts"]=[{"type":"bind","source":str(export),"target":harbor.SOURCE_TARGET,"read_only":True}]
    return {"schema_version":2,"job_name":arm,"jobs_dir":str(jobs),
            "n_samples":k,"n_concurrent_trials":1,"retry":{"max_retries":0},
            "environment":env,"verifier":{"disable":False},
            "agents":[{"import_path":IMPORTS[arm],"model_name":model,
                       "kwargs":{"version":codex_version,"reasoning_effort":effort,
                                 "web_search":"disabled","config":{"features":{"hooks":True}},
                                 "dangerously_bypass_hook_trust":True}}],
            "datasets":[{"path":str(dataset)}]}


def normalized_lock(lock,arm,export,tasks,plan):
    """Normalize only the declared intervention (agent setup class/mount)."""
    k=plan["repeats"]
    if (lock.get("schema_version")!=3 or lock.get("harbor",{}).get("version")!=plan["harbor_version"]
            or lock.get("n_concurrent_trials")!=1 or lock.get("retry",{}).get("max_retries")!=0):
        raise ValueError("Unknown or changed Harbor lock")
    rows=lock.get("trials")
    if not isinstance(rows,list) or len(rows)!=len(tasks)*k:
        raise ValueError("Incomplete trial lock")
    counts=dict.fromkeys(tasks,0)
    hashes=[]
    for row in rows:
        r=json.loads(harbor.canonical(row))
        name=r["task"]["name"]
        if name not in counts or not r["task"].get("digest"):
            raise ValueError("Unknown locked task")
        counts[name]+=1
        a,e,v=r["agent"],r["environment"],r["verifier"]
        if (a.get("import_path")!=IMPORTS[arm] or a.get("model_name")!=plan["model"]
                or a.get("kwargs",{}).get("version")!=plan["codex_version"]
                or a.get("kwargs",{}).get("reasoning_effort")!=plan["effort"]
                or v.get("environment_mode")!="separate" or v.get("disable") is not False
                or e.get("type")!="docker" or r.get("install_only") or r.get("override_error_policy")):
            raise ValueError("Incorrect experimental conditions")
        mounts=e.get("mounts") or []
        if arm=="engineering":
            if (len(mounts)!=1 or mounts[0].get("type")!="bind"
                    or mounts[0].get("read_only") is not True or mounts[0].get("target")!=harbor.SOURCE_TARGET
                    or Path(mounts[0]["source"]).resolve()!=export.resolve()):
                raise ValueError("Engineering intervention not bound to frozen source")
        elif mounts:
            raise ValueError("Control received experimental mounts")
        e["mounts"]=[]
        a["import_path"]="<assigned-codex-setup>"
        hashes.append(harbor.digest(harbor.canonical(r)))
    if any(n!=k for n in counts.values()):
        raise ValueError("Unbalanced lock")
    return harbor.digest(harbor.canonical([lock["harbor"],lock["retry"],sorted(hashes)]))


def collect(job,arm,export,tasks,plan):
    k=plan["repeats"]
    result=harbor.read_json(job/"result.json")
    stats=result.get("stats") or {}
    if (not result.get("finished_at") or result.get("n_total_trials")!=len(tasks)*k
            or stats.get("n_completed_trials")!=len(tasks)*k or stats.get("n_retries",0)!=0):
        raise ValueError("Incomplete native job")
    lock_hash=normalized_lock(harbor.read_json(job/"lock.json"),arm,export,tasks,plan)
    rows={t:[] for t in tasks}
    ids=set()
    model_identity=None
    for path in sorted(job.glob("*/result.json")):
        if path.parent.is_symlink():
            raise ValueError("Linked native trial")
        r=harbor.read_json(path)
        name,tid=r.get("task_name"),r.get("id")
        if name not in rows or not isinstance(tid,str) or not tid or tid in ids:
            raise ValueError("Unexpected native trial")
        ids.add(tid)
        info=r.get("agent_info") or {}
        m=info.get("model_info") or {}
        identity=[info.get("name"),info.get("version"),m.get("name"),m.get("provider")]
        if (not all(isinstance(x,str) and x and x!="unknown" for x in identity[:3])
                or identity[1]!=plan["codex_version"]):
            raise ValueError("Unknown actual Codex or model version")
        if model_identity is None:
            model_identity=identity
        if model_identity!=identity:
            raise ValueError("Agent/model changed during arm")
        checksum=r.get("task_checksum")
        if not isinstance(checksum,str) or not checksum:
            raise ValueError("Missing task checksum")
        row=harbor.trial(r)
        row.update(task_checksum=checksum,trial_id_sha256=harbor.digest(tid.encode()))
        rows[name].append(row)
    if any(len(v)!=k for v in rows.values()):
        raise ValueError("Incomplete native trials")
    return {"arm":arm,"lock_sha256":lock_hash,"agent":model_identity,"tasks":rows}


def report(native,engineering,plan):
    if (native.get("arm")!="native" or engineering.get("arm")!="engineering"
            or native["lock_sha256"]!=engineering["lock_sha256"]
            or native["agent"]!=engineering["agent"] or set(native["tasks"])!=set(engineering["tasks"])):
        raise ValueError("Incomparable experimental conditions")
    all_ids=set()
    results=[]
    for name in sorted(native["tasks"]):
        arms=[native["tasks"][name],engineering["tasks"][name]]
        if any(len(rows)!=plan["repeats"] for rows in arms):
            raise ValueError("Missing repeats")
        if len({r["task_checksum"] for rows in arms for r in rows})!=1:
            raise ValueError("Task contents differ")
        for rows in arms:
            for r in rows:
                tid=r["trial_id_sha256"]
                if tid in all_ids:
                    raise ValueError("Reused trial evidence")
                all_ids.add(tid)
        def metrics(rows):
            complete=[r for r in rows if r["outcome"] in ("pass","task_fail")]
            valid=[r for r in rows if r["reward_valid"] is True]
            usage={}
            for key in harbor.USAGE:
                vals=[r["usage"][key] for r in rows if r["usage"][key] is not None]
                usage[key]={"samples":len(vals),"total":sum(vals) if vals else None}
            times=[r["duration_seconds"] for r in rows if r["duration_known"]]
            faults={}
            for row in rows:
                for kind in row["fault_domains"]:
                    faults[kind]=faults.get(kind,0)+1
            return {"assigned_trials":len(rows),"completed_clean":len(complete),
                    "passed_clean":sum(r["outcome"]=="pass" for r in complete),
                    "native_valid_rewards":len(valid),
                    "native_positive_rewards":sum(r["native_reward"]==1 for r in valid),
                    "unusable":len(rows)-len(complete),"fault_domains":faults,
                    "duration_samples":len(times),"mean_wall_seconds":sum(times)/len(times) if times else None,
                    "observed_usage":usage,"human_intervention":None}
        n,e=map(metrics,arms)
        # Completion-conditioned success is not the primary denominator.
        # Missing/invalid outcomes never silently disappear from reporting.
        delta=e["passed_clean"]/e["assigned_trials"]-n["passed_clean"]/n["assigned_trials"]
        results.append({"task":name,"native":n,"engineering":e,"clean_success_delta":delta})
    return {"schema":1,"experiment":"native_vs_principles_enforcement_pilot",
            "status":"descriptive_only","coverage":"public_single_step_pilot",
            "agent":native["agent"],"tasks":results,
            "mean_task_clean_success_delta":sum(r["clean_success_delta"] for r in results)/len(results),
            "limits":["Assigned treatment, not proof of actual hook execution on every trial.",
                      "Public tasks are not a sealed holdout; no automatic promotion or causal claim.",
                      "Global lifecycle, real memory, improvement and longitudinal effects not exercised.",
                      "Model-reported costs may be partial; human intervention not measured.",
                      "Native Harbor adapter controls both arms, Docker only; no user machine touched."]}


def run(plan,repo,out):
    required={"schema","harbor","harbor_version","codex_version","model","effort","repeats","max_seconds","image","source_revision","seed"}
    if not isinstance(plan,dict) or set(plan)!=required or plan["schema"]!=1:
        raise ValueError("Explicit pilot plan required")
    if (type(plan["repeats"]) is not int or not 2<=plan["repeats"]<=20
            or type(plan["max_seconds"]) is not int or plan["max_seconds"]<=0
            or type(plan["seed"]) is not int or plan["seed"] not in (0,1)
            or plan["effort"] not in ("low","medium","high","xhigh")
            or not re.fullmatch(r"[0-9a-f]{40,64}",plan["source_revision"])
            or not re.search(r"@sha256:[0-9a-f]{64}$",plan["image"])):
        raise ValueError("Freeze the image, source, repeat budget and arm order")
    for key in ("harbor_version","codex_version","model"):
        if not isinstance(plan[key],str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,127}",plan[key]):
            raise ValueError("Explicit model and CLI versions required")
    exe=harbor.pin(plan["harbor"]["path"],plan["harbor"]["sha256"])
    repo=repo.resolve(strict=True)
    out=out.resolve()
    if out.is_relative_to(repo) or out.exists():
        raise ValueError("Use a new external result path")
    deadline=time.monotonic()+plan["max_seconds"]
    with tempfile.TemporaryDirectory(prefix="engineering-impact-") as tmp:
        work=Path(tmp).resolve()
        dataset,export,jobs=work/"dataset",work/"source",work/"jobs"
        task_pack.generate(dataset,plan["image"],max_seconds=plan["max_seconds"])
        digest,tasks=harbor.dataset_identity(dataset)
        runtime=export_runtime(repo,plan["source_revision"],export,deadline)
        order=ARMS if plan["seed"]==0 else tuple(reversed(ARMS))
        records={}
        # Use a dedicated provider API credential, not the user's native
        # Codex session, personal home state or GitHub write credentials.
        if not os.environ.get("OPENAI_API_KEY"):
            raise ValueError("An explicitly supplied benchmark OPENAI_API_KEY is required")
        env={k:v for k,v in os.environ.items() if k in (
            "PATH","HOME","USERPROFILE","SYSTEMROOT","WINDIR","TEMP","TMP","TMPDIR",
            "DOCKER_HOST","DOCKER_CONTEXT","DOCKER_CONFIG","SSL_CERT_FILE","SSL_CERT_DIR",
            "HTTPS_PROXY","HTTP_PROXY","NO_PROXY","OPENAI_API_KEY")}
        env["PYTHONPATH"]=str(HERE)
        for arm in order:
            conf=work/(arm+".json")
            conf.write_bytes(harbor.canonical(configuration(arm,dataset,export,jobs,plan["model"],
                        plan["codex_version"],plan["effort"],plan["repeats"])))
            with tempfile.TemporaryFile() as stdout:
                p=subprocess.run([str(exe),"run","-c",str(conf)],cwd=work,env=env,
                                 stdin=subprocess.DEVNULL,stdout=stdout,stderr=subprocess.STDOUT,
                                 timeout=harbor.remaining(deadline),check=False)
            if p.returncode:
                raise ValueError("Native Harbor job did not complete")
            if harbor.dataset_identity(dataset)[0]!=digest:
                raise ValueError("Task dataset changed during run")
            records[arm]=collect(jobs/arm,arm,export,tasks,plan)
        result=report(records["native"],records["engineering"],plan)
        result.update(dataset_sha256=digest,runtime_sha256=runtime,source_revision=plan["source_revision"],
                      plan_sha256=harbor.digest(harbor.canonical(plan)),arm_order=list(order),
                      adapter_sha256=harbor.digest((HERE/"benchmark_agent.py").read_bytes()))
        # Exclusive creation; only numerical/structural evidence is retained.
        with out.open("x",encoding="utf-8") as stream:
            json.dump(result,stream,ensure_ascii=True)
        return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("plan",type=Path)
    p.add_argument("--repo",type=Path,default=HERE.parent)
    p.add_argument("--out",type=Path,required=True)
    args=p.parse_args()
    result=run(harbor.read_json(args.plan),args.repo,args.out)
    print(json.dumps(result,ensure_ascii=True))


if __name__=="__main__":
    main()
