"""Disposable comparative capability probe, not a model-performance benchmark."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0,str(Path(sys.argv[1]).resolve()/"engineering-standards"))
import observations as obs
import lifecycle as life
import autonomy
import assurance
import improvement
import experiments
from test_experiments import fixture
from test_harbor_eval import fixture as harbor_fixture
import inspect
import copy

with tempfile.TemporaryDirectory(prefix="engineering-comparison-") as tmp:
    home=Path(tmp)
    root=home/"installed"
    root.mkdir()
    repo=home/"repo"
    repo.mkdir()
    state={"nonce":"a"*64,"status":"pending","project":str(repo)}
    source=repo/"source.py"
    source.write_text("first\nsecond",encoding="utf-8")
    p={"tool_name":"Read","tool_use_id":"read","tool_input":{"file_path":str(source)}}
    obs.observe(root,state,"claude","PreToolUse",p)
    obs.observe(root,state,"claude","PostToolUse",dict(p,tool_response={
        "type":"text","file":{"filePath":str(source),"content":"first\nsecond",
                               "startLine":1,"numLines":2,"totalLines":2}}))
    def call(identity,command,code=None):
        q={"tool_name":"Bash","tool_use_id":identity,"tool_input":{"command":command}}
        obs.observe(root,state,"claude","PreToolUse",q)
        if code is not None:
            obs.observe(root,state,"claude","PostToolUse",dict(q,tool_response={"exit_code":code}))
    call("fail","fixture",1)
    call("retry","fixture",0)
    call("missing","other")
    s=obs.summary(root,state)
    assert s["observed_failures"]==1 and s["pending"]==1
    rows=s.get("source_read_coverage",{}).get("records",[])
    read_coverage=any(x["file"]=="source.py" and x["covered_lines"]==2 and x["status"]=="full_observed" for x in rows)
    windows=(s.get("failure_sequence") or {}).get("windows",[])
    failure_sequence=any(x["relation"]=="started_after" and x["same_observed_input"] is True and x["status"]=="exit_zero"
                         for w in windows for x in w["neighbors"])
    log=home/".claude"/"projects"/"repo"/"session.jsonl"
    log.parent.mkdir(parents=True)
    records=[{"type":"assistant","sessionId":"session","cwd":str(repo),"message":{"content":[
        {"type":"tool_use","id":"missing","name":"Bash","input":{"command":"other"}}]}},
        {"type":"user","sessionId":"session","cwd":str(repo),"message":{"content":[
        {"type":"tool_result","tool_use_id":"missing","is_error":True,"content":"PermissionError: PRIVATE_SENTINEL"}]}}]
    log.write_text("".join(json.dumps(x)+"\n" for x in records),encoding="utf-8")
    native=obs.native_failure_evidence(root,state,"claude",{"session_id":"session","transcript_path":str(log)},home) if hasattr(obs,"native_failure_evidence") else None
    native_diagnosis=bool(native and any(x["status"]=="native_error" and "PermissionError" in x["diagnostic"]["error_types"] for x in native["records"]))
    assert "PRIVATE_SENTINEL" not in json.dumps(native)
    area=life.campaign_area(root,repo)
    (area/"runs").mkdir()
    objective="Prior failed comparison fixture"
    plan={"objective":objective,"hypothesis":"fixture","baseline":"b"*40,"evaluation_kind":"deterministic"}
    cid=life.sha(improvement.canonical(plan))
    life.save(area/(cid+".json"),{"schema":1,"plan":plan})
    folder=area/"runs"/cid
    folder.mkdir()
    life.save(folder/"result.json",{"campaign_id":cid,"plan_sha256":cid,"baseline":plan["baseline"],"status":"blocked","failure_type":"ValueError"})
    receipt=life.campaign_receipt(area,cid)
    assert receipt and receipt["status"]=="blocked"
    life.save(area/("learned-"+cid+".json"),receipt)
    marker=home/"policy"
    marker.touch()
    budget=home/"budget"
    budget.mkdir()
    with patch.object(autonomy,"state_path",return_value=marker), patch.object(autonomy,"current",return_value={"policy":{"max_campaigns":2,"publish":False}}), patch.object(autonomy,"budget_folder",return_value=budget):
        history=objective in autonomy.context(root,repo)
    judge=home/"reviewer.py"
    judge.write_text("import sys,json,hashlib\nraw=sys.stdin.buffer.read()\nprint(json.dumps({'request_sha256':hashlib.sha256(raw).hexdigest(),'verdict':'pass','evidence':{'independent':'fixture'},'acceptance_results':{'boundary':{'status':'fail','evidence':'fixture rejected boundary'}}}))\n",encoding="utf-8")
    criteria={"boundary":"Boundary must pass"}
    cfg={"reviewer":{"path":str(judge),"sha256":assurance.digest(judge.read_bytes())},"acceptance_criteria":criteria}
    request={"required":["independent"],"version":"fixture","acceptance_criteria":criteria}
    rejected=False
    try:
        assurance.review(repo,cfg,request)
    except ValueError as exc:
        if "Acceptance criteria not verified: boundary" not in str(exc):
            raise
        rejected=True
    comparison=experiments.compare(fixture(),fixture(wins=3))
    assert comparison["verdict"]=="positive_signal"
    key=hashlib.sha256(b"t1").hexdigest()
    feedback=experiments.development_feedback({key:"unchanged"},{"development":comparison}) if hasattr(experiments,"development_feedback") else None
    prediction_feedback=bool(feedback and feedback["contradicted"]==1)
    # Both versions see the same independently verified binary reward fixtures.
    # Every task is successful in both arms, but the candidate is twice as fast.
    runs=[harbor_fixture("dev","1"*40,3),harbor_fixture("dev","2"*40,3),
          harbor_fixture("hold","1"*40,3),harbor_fixture("hold","2"*40,3)]
    for index in (0,2):
        for rows in runs[index]["tasks"].values():
            for row in rows:
                row["duration_seconds"]=2.0
    def assess(rows, **kwargs):
        return experiments.assess_harbor(rows,"1"*40,"2"*40,"d"*64,"e"*64,
                                         minimum_gain=0.1,**kwargs)
    assert assess(runs)["verdict"]=="not_ready"
    efficiency=False
    if "optimization_metric" in inspect.signature(experiments.assess_harbor).parameters:
        result=assess(runs,optimization_metric="wall_seconds")
        efficiency=(result["verdict"]=="candidate_for_independent_review"
                    and result["resource_efficiency"]["holdout"]["mean_relative_reduction"]==0.5
                    and result["promotion_authorized"] is False)
        negative=copy.deepcopy(runs)
        negative[3]["tasks"]["hold0"][0].update(outcome="task_fail",assert_passed=False,native_reward=0)
        assert assess(negative,optimization_metric="wall_seconds")["verdict"]=="not_ready"
        missing=copy.deepcopy(runs)
        missing[3]["tasks"]["hold0"][0]["duration_known"]=False
        assert assess(missing,optimization_metric="wall_seconds")["verdict"]=="not_ready"
    print(json.dumps({"quality_preserving_efficiency":efficiency,"campaign_history":history,"read_coverage":read_coverage,
                      "criterion_failure_blocks_general_pass":rejected,"failure_sequence":failure_sequence,
                      "prediction_feedback":prediction_feedback,"native_diagnosis":native_diagnosis},sort_keys=True))
