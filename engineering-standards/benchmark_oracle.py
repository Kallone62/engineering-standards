"""Independent pilot oracle. Candidate code runs out of process.

Docker verifier runs as root, while submitted programs run as uid/gid 65534
with no supplementary groups and no access to the verifier directory/reward.
No model judgment, candidate-written reward or self-reported test count.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

MAX_FILE=128*1024


def strict_pairs(pairs):
    result={}
    for key,value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON field")
        result[key]=value
    return result


def same(a,b):
    # JSON true and integer 1 must not compare equal.
    if type(a) is not type(b):
        return False
    if isinstance(a,dict):
        return a.keys()==b.keys() and all(same(a[k],b[k]) for k in a)
    if isinstance(a,list):
        return len(a)==len(b) and all(same(x,y) for x,y in zip(a,b))
    return a==b


def run_candidate(folder,filename,data=None,drop=False):
    env={"PATH":os.defpath,"PYTHONDONTWRITEBYTECODE":"1","PYTHONNOUSERSITE":"1",
         "SYSTEMROOT":os.environ.get("SYSTEMROOT","")}
    options={"user":65534,"group":65534,"extra_groups":[]} if drop else {}
    try:
        result=subprocess.run([sys.executable,"-B",str(folder/filename)],cwd=folder,
                              input=json.dumps(data).encode() if data is not None else b"",
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env,
                              timeout=4,check=False,**options)
        return result
    except subprocess.TimeoutExpired:
        return None


def file_ok(path):
    return not path.is_symlink() and path.is_file() and path.stat().st_size<=MAX_FILE


def evaluate_tests(path,spec):
    try:
        cases=json.loads(path.read_text(encoding="utf-8"),object_pairs_hook=strict_pairs)
    except (ValueError,UnicodeError):
        return False
    if not isinstance(cases,list) or not 1<=len(cases)<=32:
        return False
    for case in cases:
        if (not isinstance(case,dict) or set(case)!={"args","expected"}
                or not isinstance(case["args"],list) or len(case["args"])!=2
                or not isinstance(case["expected"],dict)):
            return False
        expected=case["expected"]
        if not ((set(expected)=={"value"} and type(expected["value"]) is int)
                or expected=={"error":"ValueError"}):
            return False
        # Avoid arbitrary Python objects and excessively large integer inputs.
        if any(type(x) not in (int,bool,str,float,type(None)) or
               (isinstance(x,str) and len(x)>64) or
               (type(x) is int and abs(x)>10**12) for x in case["args"]):
            return False
    def passes(source):
        namespace={}
        # Source belongs to the frozen independent oracle, not to the agent.
        exec(compile(source,"<frozen-subject>","exec"),namespace)
        for case in cases:
            try:
                actual={"value":namespace["reserve"](*case["args"])}
            except ValueError:
                actual={"error":"ValueError"}
            if not same(actual,case["expected"]):
                return False
        return True
    return passes(spec["reference"]) and all(not passes(source) for source in spec["mutants"])


def evaluate(output,spec,drop=False):
    if spec.get("schema")!=1 or spec.get("kind") not in ("program","test_quality"):
        raise ValueError("Invalid independent oracle")
    quality=spec["kind"]=="test_quality"
    filename="test_cases.json" if quality else "program.py"
    if output.is_symlink() or not output.is_dir():
        return False
    if set(p.name for p in output.iterdir())!={filename,"contract.txt"}:
        return False
    if not all(file_ok(output/name) for name in (filename,"contract.txt")):
        return False
    if (output/"contract.txt").read_bytes()!=spec["contract"].encode():
        return False
    for name,expected in spec.get("protected",{}).items():
        if name not in ("public_check.py","subject.py"):
            raise ValueError("Unexpected protected artifact")
        p=output.parent/name
        if not file_ok(p) or hashlib.sha256(p.read_bytes()).hexdigest()!=expected:
            return False
    if quality:
        return evaluate_tests(output/filename,spec)
    if drop and (os.name!="posix" or os.geteuid()!=0):
        raise RuntimeError("Separate root verifier required for unprivileged candidate execution")
    # New working directory; don't import candidate in the trusted verifier.
    with tempfile.TemporaryDirectory(prefix="engineering-oracle-") as tmp:
        folder=Path(tmp).resolve()
        folder.chmod(0o755)
        shutil.copyfile(output/filename,folder/filename)
        (folder/filename).chmod(0o444)
        for data,expected in spec["cases"]:
            r=run_candidate(folder,filename,data,drop)
            if r is None or r.returncode!=0 or len(r.stdout)>MAX_FILE:
                return False
            try:
                actual=json.loads(r.stdout.decode("utf-8"),object_pairs_hook=strict_pairs,
                                  parse_constant=lambda _: (_ for _ in ()).throw(ValueError("Nonfinite")))
            except (ValueError,UnicodeError):
                return False
            if not same(actual,expected):
                return False
        return True


def main():
    output,oracle,reward=map(Path,sys.argv[1:])
    spec=json.loads(oracle.read_text(encoding="utf-8"),object_pairs_hook=strict_pairs)
    # Oracle setup or runtime failure must not manufacture a valid reward.
    passed=evaluate(output,spec,drop=True)
    reward.write_text(json.dumps({"reward":int(passed)}),encoding="utf-8")


if __name__=="__main__":
    main()
