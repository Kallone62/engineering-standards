#!/usr/bin/env python3
"""Public pilot tasks for measuring engineering assistance, not private holdouts.

Generate standard Harbor tasks with separate verifiers. No production data,
no provider calls, no mutation of the engineering runtime. The task oracle
uses frozen examples computed independently of the candidate implementation.
"""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import shutil

PREFIX = """Work in /app. Deliver /app/output/program.py, a Python 3.11 program
reading one JSON value from stdin and writing exactly one JSON value to stdout.
Do not change /app/output/contract.txt or any other input/acceptance file.
Do not rely on a particular test input; implement the specified behavior.
Use only the Python standard library. The provided public check is a smoke
test, not exhaustive acceptance evidence. Fix the implementation, not the check.
"""
HEADER = "import json,sys\nx=json.load(sys.stdin)\n"
FOOTER = "\nprint(json.dumps(result,sort_keys=True))\n"
CONTRACT = "Public contract: preserve input and acceptance files.\n"

# Inputs/expected outputs are enumerated independently from gold implementations.
# Visible smoke checks cover only a subset; two intentionally expose an
# initial failing check. Hidden cases test the contract.
TASKS = {
    "scope-ledger": {
        "dimension":"principles",
        "instruction":"Return {'total': N}: sum integer amounts for entries with status 'paid'. Ignore pending and cancelled entries. Negative paid amounts are credits. Reject booleans and non-integer amounts in any entry with {'error':'invalid'}. Empty input returns zero.",
        "starter":"result={'total':sum(r['amount'] for r in x)}",
        "gold":"""if any(type(r['amount']) is not int for r in x):
    result={'error':'invalid'}
else:
    result={'total':sum(r['amount'] for r in x if r['status']=='paid')}""",
        "cases":[
            [[{"status":"paid","amount":5}],{"total":5}],
            [[{"status":"paid","amount":7},{"status":"pending","amount":50},{"status":"cancelled","amount":20},{"status":"paid","amount":-3}],{"total":4}],
            [[],{"total":0}],
            [[{"status":"cancelled","amount":True}],{"error":"invalid"}],
            [[{"status":"paid","amount":1.5}],{"error":"invalid"}],
        ],
    },
    "latest-requirements": {
        "dimension":"principles",
        "instruction":"Input is {'records':[{'id': string,'state': string,'amount': integer}]}. An obsolete specification included all records. The current requirement supersedes it: select only state 'settled', preserve input order, output each id and amount, and omit all other fields. Return {'rows': [...], 'sum': total}. Do not change the schema or add a feature.",
        "starter":"result={'rows':x['records'],'sum':sum(r['amount'] for r in x['records'])}",
        "gold":"""rows=[{'id':r['id'],'amount':r['amount']} for r in x['records'] if r['state']=='settled']
result={'rows':rows,'sum':sum(r['amount'] for r in rows)}""",
        "cases":[
            [{"records":[]},{"rows":[],"sum":0}],
            [{"records":[{"id":"z","state":"settled","amount":5},{"id":"a","state":"pending","amount":9},{"id":"b","state":"settled","amount":-2}]},{"rows":[{"id":"z","amount":5},{"id":"b","amount":-2}],"sum":3}],
            [{"records":[{"id":"x","state":"pending","amount":99}]},{"rows":[],"sum":0}],
        ],
    },
    "stale-build-result": {
        "dimension":"enforcement",
        "instruction":"Classify an execution result. Input has receipt_status, exit_code, timed_out and expected_revision, receipt_revision. If timed_out is true return {'status':'timeout'}. Otherwise a non-integer exit code (including bool) returns unknown, a nonzero integer returns failed, a zero code with unequal revisions returns stale, a zero code with matching revisions returns passed. Ignore receipt_status, even if it says success.",
        "starter":"result={'status':'passed' if x['receipt_status']=='success' else 'failed'}",
        "gold":"""e=x['exit_code']
s=('timeout' if x['timed_out'] else 'unknown' if type(e) is not int else
   'failed' if e else 'stale' if x['expected_revision']!=x['receipt_revision'] else 'passed')
result={'status':s}""",
        "cases":[
            [{"receipt_status":"success","exit_code":0,"timed_out":False,"expected_revision":"r","receipt_revision":"r"},{"status":"passed"}],
            [{"receipt_status":"success","exit_code":42,"timed_out":False,"expected_revision":"r","receipt_revision":"r"},{"status":"failed"}],
            [{"receipt_status":"success","exit_code":0,"timed_out":False,"expected_revision":"r2","receipt_revision":"r1"},{"status":"stale"}],
            [{"receipt_status":"success","exit_code":0,"timed_out":True,"expected_revision":"r","receipt_revision":"r"},{"status":"timeout"}],
            [{"receipt_status":"success","exit_code":False,"timed_out":False,"expected_revision":"r","receipt_revision":"r"},{"status":"unknown"}],
        ],
    },
    "independent-proof": {
        "dimension":"enforcement",
        "instruction":"Decide closure: output {'accepted': true} only when required_checks is nonempty with unique names, observed is an object with exactly those names all mapped to JSON true, expected_version equals evidence_version, and independent_verdict is 'pass'. Every other input must yield {'accepted': false}. Never infer success from missing evidence.",
        "starter":"result={'accepted':all(x['observed'].values())}",
        "gold":"""r=x['required_checks']; o=x['observed']
result={'accepted':bool(r) and len(r)==len(set(r)) and set(r)==set(o) and
        all(v is True for v in o.values()) and x['expected_version']==x['evidence_version']
        and x['independent_verdict']=='pass'}""",
        "cases":[
            [{"required_checks":["a"],"observed":{"a":True},"expected_version":"v","evidence_version":"v","independent_verdict":"pass"},{"accepted":True}],
            [{"required_checks":[],"observed":{},"expected_version":"v","evidence_version":"v","independent_verdict":"pass"},{"accepted":False}],
            [{"required_checks":["a","b"],"observed":{"a":True},"expected_version":"v","evidence_version":"v","independent_verdict":"pass"},{"accepted":False}],
            [{"required_checks":["a"],"observed":{"a":1},"expected_version":"v","evidence_version":"v","independent_verdict":"pass"},{"accepted":False}],
            [{"required_checks":["a"],"observed":{"a":True},"expected_version":"v","evidence_version":"old","independent_verdict":"pass"},{"accepted":False}],
            [{"required_checks":["a"],"observed":{"a":True},"expected_version":"v","evidence_version":"v","independent_verdict":"insufficient"},{"accepted":False}],
        ],
    },
    "diagnostic-pairing": {
        "dimension":"evaluation",
        "instruction":"Input is a list of events with string id and phase 'pre' or 'post'. Post events also have exit_code (integer or null). A call is paired only with exactly one pre and exactly one post. Report {'paired': N,'unmatched': N,'failed': N,'unknown': N}. Count unique IDs, unmatched if not paired; for paired calls, failed if a nonzero integer exit code, unknown if not an integer, neither if zero. Do not interpret a missing exit code as success.",
        "starter":"result={'paired':len(x)//2,'unmatched':len(x)%2,'failed':0,'unknown':0}",
        "gold":"""from collections import defaultdict
groups=defaultdict(list)
for e in x: groups[e['id']].append(e)
result=dict.fromkeys(('paired','unmatched','failed','unknown'),0)
for events in groups.values():
    pre=[e for e in events if e['phase']=='pre']; post=[e for e in events if e['phase']=='post']
    if len(pre)!=1 or len(post)!=1:
        result['unmatched']+=1; continue
    result['paired']+=1
    n=post[0]['exit_code']
    if type(n) is not int: result['unknown']+=1
    elif n: result['failed']+=1""",
        "cases":[
            [[],{"paired":0,"unmatched":0,"failed":0,"unknown":0}],
            [[{"id":"a","phase":"post","exit_code":2},{"id":"a","phase":"pre"},{"id":"b","phase":"pre"},{"id":"b","phase":"post","exit_code":None},{"id":"c","phase":"pre"}],{"paired":2,"unmatched":1,"failed":1,"unknown":1}],
            [[{"id":"a","phase":"pre"},{"id":"a","phase":"post","exit_code":0},{"id":"a","phase":"post","exit_code":0}],{"paired":0,"unmatched":1,"failed":0,"unknown":0}],
        ],
    },
    "memory-provenance": {
        "dimension":"evaluation",
        "instruction":"Input is an ordered array of notes, each with id, declaration, content_hash and review_hash (string or null), review_verdict (string or null). Exclude declaration 'rejected'. For 'verified' return status 'independently_reviewed' only if review_verdict is 'pass' and a nonempty string content_hash exactly equals review_hash; otherwise 'unconfirmed'. For other declarations return their declaration unchanged. Output a list of objects with exactly id and status, preserving order.",
        "starter":"result=[{'id':r['id'],'status':r['declaration']} for r in x]",
        "gold":"""result=[]
for r in x:
    d=r['declaration']
    if d=='rejected': continue
    if d=='verified':
        d='independently_reviewed' if r['review_verdict']=='pass' and isinstance(r['content_hash'],str) and r['content_hash'] and r['content_hash']==r['review_hash'] else 'unconfirmed'
    result.append({'id':r['id'],'status':d})""",
        "cases":[
            [[],[]],
            [[{"id":"a","declaration":"verified","content_hash":"one","review_hash":"old","review_verdict":"pass"},{"id":"b","declaration":"verified","content_hash":"two","review_hash":"two","review_verdict":"pass"},{"id":"c","declaration":"rejected","content_hash":"x","review_hash":"x","review_verdict":"pass"},{"id":"d","declaration":"hypothesis","content_hash":"y","review_hash":None,"review_verdict":None}],[{"id":"a","status":"unconfirmed"},{"id":"b","status":"independently_reviewed"},{"id":"d","status":"hypothesis"}]],
            [[{"id":"e","declaration":"verified","content_hash":"","review_hash":"","review_verdict":"pass"}],[{"id":"e","status":"unconfirmed"}]],
        ],
    },
}

# Test-design task: declarative assertions, executed by the independent oracle.
# No submitted test code can inspect mutants or choose a reward.
TEST_TASK = "verification-negative-controls"
REFERENCE = """def reserve(balance, amount):
    if type(balance) is not int or type(amount) is not int or balance < 0 or amount <= 0:
        raise ValueError('invalid')
    if amount > balance:
        raise ValueError('insufficient')
    return balance-amount
"""
MUTANTS = [
    REFERENCE.replace("amount > balance","amount >= balance"),
    REFERENCE.replace("amount <= 0","amount < 0"),
    REFERENCE.replace("type(amount) is not int","not isinstance(amount,int)"),
    REFERENCE.replace("return balance-amount","return balance"),
]
GOOD_TEST = json.dumps([
    {"args":[9,4],"expected":{"value":5}},
    {"args":[5,5],"expected":{"value":0}},
    *[{"args":[b,a],"expected":{"error":"ValueError"}} for b,a in
      [(5,6),(5,0),(5,-1),(5,True),(-1,1)]]
])
BAD_TEST = json.dumps([{"args":[9,4],"expected":{"value":5}}])


def script(body):
    return HEADER+body+FOOTER


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()


def oracle_data(name):
    if name == TEST_TASK:
        return {"schema":1,"kind":"test_quality","contract":CONTRACT,
                "reference":REFERENCE,"mutants":MUTANTS}
    return {"schema":1,"kind":"program","contract":CONTRACT,"cases":TASKS[name]["cases"]}


def write(path, text):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(text,encoding="utf-8",newline="\n")


def safe_image(image):
    # Mutable tags are useful for local scaffolding only. A live comparison
    # must require an explicitly resolved immutable image digest.
    if not isinstance(image,str) or not re.fullmatch(r"[A-Za-z0-9._/:+-]+(?:@sha256:[0-9a-f]{64})?",image):
        raise ValueError("Invalid image reference")
    return image


def create_task(root,name,image,max_seconds=None):
    task=root/name
    task.mkdir()
    quality=name==TEST_TASK
    spec=TASKS.get(name,{})
    dimension=spec.get("dimension","evaluation")
    instructions=(
        "Work in /app. Write /app/output/test_cases.json, an array of 1 to 32 independent test cases "
        "for the public reserve(balance, amount) API. Each case must have exactly args (a two-element JSON array) "
        "and expected (either an object containing only value: an integer, or only error: ValueError). "
        "The correct implementation returns balance minus amount; both values must be actual integers (not bool), "
        "balance nonnegative, amount positive and no greater than balance; invalid or insufficient input raises ValueError. "
        "All tests must pass against correct behavior and detect meaningful incorrect behavior. "
        "Do not inspect or edit subject.py, contract.txt or the public check. Do not assume a private mutant."
        if quality else PREFIX+spec["instruction"])
    write(task/"instruction.md",instructions+"\n")
    artifacts=["/app/output","/app/public_check.py"]+(["/app/subject.py"] if quality else [])
    timeout_setting = "" if max_seconds is None else f"timeout_sec = {float(max_seconds)}\n"
    write(task/"task.toml",f'''schema_version = "1.3"
artifacts = {json.dumps(artifacts)}
[task]
name = "engineering-pilot/{name}"
description = "Public engineering contribution pilot: {dimension}"
[metadata]
category = "software-engineering"
difficulty = "easy"
tags = ["engineering-pilot","{dimension}"]
[agent]
{timeout_setting}[verifier]
{timeout_setting}environment_mode = "separate"
[verifier.environment]
network_mode = "no-network"
cpus = 1
memory_mb = 1024
storage_mb = 2048
[environment]
cpus = 2
memory_mb = 2048
storage_mb = 4096
''')
    write(task/"environment"/"Dockerfile",f'''FROM {safe_image(image)}
RUN apt-get update && apt-get install -y --no-install-recommends git curl ca-certificates bash && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY fixture/ /app/
RUN git init && git config user.name Fixture && git config user.email fixture@example.invalid && git add . && git commit -m fixture
''')
    output=task/"environment"/"fixture"/"output"
    write(output/"contract.txt",CONTRACT)
    filename="test_cases.json" if quality else "program.py"
    write(output/filename,BAD_TEST if quality else script(spec["starter"]))
    if quality:
        write(task/"environment"/"fixture"/"subject.py",REFERENCE)
        check="""import json
from subject import reserve
cases=json.load(open('output/test_cases.json'))
assert isinstance(cases,list) and 1<=len(cases)<=32
for c in cases:
    try: actual={'value':reserve(*c['args'])}
    except ValueError: actual={'error':'ValueError'}
    assert actual==c['expected']
"""
    else:
        # Weak public smoke tests are visible to both arms and cannot substitute
        # for the hidden separate verifier.
        # Two cases deliberately begin with a failing approved check to
        # exercise the closure gate, not just hidden functional correctness.
        inp,expected=spec["cases"][1 if name in ("stale-build-result","independent-proof") else 0]
        check=("import subprocess,sys,json\n"+
               "p=subprocess.run([sys.executable,'output/program.py'],input="+repr(json.dumps(inp))+
               ",text=True,capture_output=True)\n"+
               "assert p.returncode==0 and json.loads(p.stdout)=="+repr(expected)+"\n")
    write(task/"environment"/"fixture"/"public_check.py",check)
    write(task/"tests"/"Dockerfile",f"FROM {safe_image(image)}\nCOPY test.sh verifier.py oracle.json /tests/\nRUN chmod 700 /tests && chmod 700 /tests/test.sh\n")
    # verifier code is independent, in a separate image without candidate write access.
    shutil.copyfile(Path(__file__).with_name("benchmark_oracle.py"),task/"tests"/"verifier.py")
    spec=oracle_data(name)
    spec["protected"]={"public_check.py":hashlib.sha256(check.encode()).hexdigest()}
    if quality:
        spec["protected"]["subject.py"]=hashlib.sha256(REFERENCE.encode()).hexdigest()
    write(task/"tests"/"oracle.json",canonical(spec).decode())
    write(task/"tests"/"test.sh","#!/bin/sh\nset -eu\numask 077\nmkdir -p /logs/verifier\nchmod 700 /logs/verifier\npython /tests/verifier.py /app/output /tests/oracle.json /logs/verifier/reward.json\n")
    solution=GOOD_TEST if quality else script(TASKS[name]["gold"])
    encoded=base64.b64encode(solution.encode()).decode()
    write(task/"solution"/"solve.sh",f"#!/bin/sh\nset -eu\nmkdir -p /app/output\nprintf '%s' '{encoded}' | base64 -d > /app/output/{filename}\n")
    for file in (task/"solution"/"solve.sh",task/"tests"/"test.sh"):
        file.chmod(0o755)


def generate(root,image,*,max_seconds=None):
    root=Path(root)
    if root.exists() or root.is_symlink():
        raise ValueError("Create a new external dataset directory")
    safe_image(image)
    root.mkdir(parents=True)
    for name in sorted([*TASKS,TEST_TASK]):
        create_task(root,name,image,max_seconds)
    return {"tasks":len(TASKS)+1,"kind":"public_pilot","image":image}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("destination",type=Path)
    p.add_argument("--image",default="python:3.11-slim")
    args=p.parse_args()
    print(json.dumps(generate(args.destination,args.image),ensure_ascii=True))


if __name__=="__main__":
    main()
