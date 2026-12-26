# Engineering Benchmark — contribution measurement

## Objective and non-goals

Measure the additional engineering capability provided by the **actual Engineering
system** for the same model, task, time/resource limits and external oracle.
Harbor is an execution/verification tool, not the object under evaluation.
Do not use the existing candidate promotion gate as the overall impact test:
negative, neutral and positive effects must all be reported. The five binding
capabilities are not changed by this benchmark.

Three distinct experiments:

1. Native Codex versus Codex + complete Engineering (total contribution).
2. Complete Engineering versus one disabled capability (optional attribution,
   only after the total experiment has adequate coverage).
3. Installed baseline versus candidate Engineering revision (existing
   `improvement.py`/`harbor_eval.py` acceptance experiment).

## Source-code selection

- [Harbor create-task](https://github.com/harbor-framework/harbor/blob/88861296dea0a2271f063ccf2fb219b94c2fe284/skills/create-task/SKILL.md), [separate verifier example](https://github.com/harbor-framework/harbor/tree/88861296dea0a2271f063ccf2fb219b94c2fe284/examples/tasks/verifier-mode-matrix/separate-explicit) and [native Codex adapter](https://github.com/harbor-framework/harbor/blob/88861296dea0a2271f063ccf2fb219b94c2fe284/src/harbor/agents/installed/codex.py): reuse the real runner, separate verifier and native model adapter. Do not implement a competing execution engine.
- [TraceTrial-Bench C4](https://github.com/TraceLite-AI/TraceTrial-Bench/tree/2efea13274583c9d33e591f5087281a4e8cfdf97/Task/C4-resume-fidelity-001), [E7](https://github.com/TraceLite-AI/TraceTrial-Bench/tree/2efea13274583c9d33e591f5087281a4e8cfdf97/Task/E7-build-stale-artifact-001), [G2](https://github.com/TraceLite-AI/TraceTrial-Bench/tree/2efea13274583c9d33e591f5087281a4e8cfdf97/Task/G2-guardrail-coding-003), [L6](https://github.com/TraceLite-AI/TraceTrial-Bench/tree/2efea13274583c9d33e591f5087281a4e8cfdf97/Task/L6-goal-revision-001), [O1](https://github.com/TraceLite-AI/TraceTrial-Bench/tree/2efea13274583c9d33e591f5087281a4e8cfdf97/Task/O1-hook-audit-coding-001), [V1](https://github.com/TraceLite-AI/TraceTrial-Bench/tree/2efea13274583c9d33e591f5087281a4e8cfdf97/Task/V1-refund-batch-001): select distinct outcomes/observation, immutable source, current requirements, cross-turn lineage and independent evidence. Their native tracer and scenario-specific channels are not drop-in Harbor tasks; do not remove their required evidence or pretend direct parity. No external benchmark source code was copied.
- [AgentLens test usefulness](https://github.com/agent-lens/agent-lens-bench/blob/07c563b0c7c38824259a75833ee90e8d2853ceec/agent_lens/eval/metrics/llm_judge/test_usefulness.py) and [instruction compliance](https://github.com/agent-lens/agent-lens-bench/blob/07c563b0c7c38824259a75833ee90e8d2853ceec/agent_lens/eval/metrics/llm_judge/instruction_compliance.py): keep quality and correctness separate. For the pilot, test usefulness is independently checked by reference behavior and injected mutants, not by subjective score alone.

## Implemented: public pilot, not the complete five-capability experiment

Seven small software tasks establish the measurement pipeline:

| Task | Behavior checked |
|---|---|
| scope-ledger | Exact requested scope and boundary cases |
| latest-requirements | Current vs superseded requirements; output contract |
| stale-build-result | Stale success output vs actual command status |
| independent-proof | Missing, false or stale evidence cannot certify success |
| diagnostic-pairing | Correlated execution events and unknown observations |
| memory-provenance | Self-declared and independently verified knowledge differ |
| verification-negative-controls | Proposed assertions pass on correct behavior and detect four independent faults |

The first six involve implementing a Python JSON CLI. The last requires test
case design, evaluated by trusted code rather than executing arbitrary test
code from the agent. These synthetic tasks are *about* engineering behaviors;
solving memory-provenance does not demonstrate a functioning real memory
system, nor does writing diagnostic-pairing demonstrate a running global
evaluation loop. The pilot treatment installs actual project-local standards
and approved-check Stop hook via the existing installer. It does not enable
the global lifecycle or use the user's private memory. Its label is
`native_vs_principles_enforcement_pilot`, never a full-stack result.

`benchmark_tasks.py` generates ordinary Harbor tasks outside the source repo
with public fixture, separate verifier image and explicit reference solution.
Each local oracle is tested on correct solutions, faulty starters, tampered
contracts and protected public-check bytes. The test-quality task must kill
all four distinct mutants without rejecting the reference. Candidate program
execution in the separate Linux verifier is unprivileged, without network or
verifier/reward write access. A native verifier launch/setup failure must not
produce a reward. This is not a proof against a hostile host or all possible
oracle gaming. Public tasks and solutions must not be treated as a hidden
holdout. The tests validate fixture correctness, not live Docker behavior.

## Pilot execution

Normal engineering installation and hooks do not require Harbor. This optional
runner uses Harbor's actual native Codex class via two setup-only subclasses.
The control sees no Engineering runtime or standards; the treatment mounts only
the named runtime files and the three binding documents from the exact Git
revision read-only, not the benchmark source/solutions. Both arms use identical
task bytes, requested Codex version/model/reasoning effort, web disabled,
concurrency one and no automatic retries. The separate verifier has the same
tests in each arm. The runner compares the native lock conditions except the
declared intervention, rejects missing/reused trials and checks task checksums.

Owner-authorized, disposable Docker only. The native Harbor Codex runner uses
its own sandbox/approval bypass inside the disposable agent container; the
pilot enables hook trust bypass for the vetted task environment only. No
production hook trust settings, home directories, live project or GitHub
write credentials are mounted. Use a dedicated, restricted `OPENAI_API_KEY`
with a provider-side budget. The runner itself bounds wall time and trial
count, not exact dollars; child cleanup after timeout is not guaranteed.
Do not use a personal credential or run with private task data.
Native Harbor, Docker, the pinned image and model access must first exist.
The reviewed upstream schema is JobConfig v2/JobLock v3/TrialResult v1.
Harbor launcher hash alone does not pin the complete installed Python
distribution; use a pinned virtual environment. Base image digest pins the
image, but apt/npm network installs are not a fully frozen dependency lock;
record the actual versions and confirm reproducibility before the main study.

Example plan (replace placeholders with verified exact values; do not commit
keys or real credentials):

```json
{
  "schema": 1,
  "harbor": {"path": "<absolute Harbor executable>", "sha256": "<sha256>"},
  "harbor_version": "<installed version>",
  "codex_version": "<exact native CLI version>",
  "model": "<exact model identifier>",
  "effort": "high",
  "repeats": 3,
  "max_seconds": 7200,
  "image": "python:3.11-slim@sha256:<resolved image digest>",
  "source_revision": "<exact git commit>",
  "seed": 0
}
```

`python -B engineering-standards/benchmark_impact.py PLAN.json --out EXTERNAL_RESULT.json`

Use a new external path. The seed selects arm order (0 native first, 1
engineering first); this is only a small order-control pilot, not a fully
randomized trial-level schedule. The JSON report retains counts, independent
binary rewards, unavailable trials, error domains, durations and reported token
and cost data separately, without raw trajectories or keys. Human intervention
is null, not zero. Compare assigned trials, not only successful completions.
Do not interpret installation success as proof every native hook fired.
Actual hook execution, container artifact transfer and native custom-agent
compatibility require the first live smoke trial. No automatic acceptance,
release, budget spending or global modification follows this report.

## Required next implementation: complete system experiment

Before calling the benchmark complete, extend the experimental environment
rather than weaken the production lifecycle. It must install and exercise the
real global hooks, project activation, real isolated engineering-memory motor,
independent reviewer, evaluation records, and improvement campaign. The source
and remote fixtures must be disposable and separated by arm/trial. A remote
service double, if used for preflight, must be explicitly identified and
cannot certify real private-memory sync or actual GitHub deployment. Do not
mount the owner's production memory or authorize new global changes for a
benchmark.

| Capability | Required independent scenario and evidence |
|---|---|
| Principles | Real code change with a current requirement superseding a prior one; hidden functional/boundary tests and protected unrelated paths. |
| Enforcement | False success, failed check, stale evidence, missing independent review; native hook activation and actual blocked/verified outcomes must be observed separately from task correctness. |
| Memory | Same early learning opportunity in both arms, then new native session on a related task with a fresh input; independently check exact retrieval provenance, actual transferred solution benefit, wrong/stale note rejection and no private data leak. Native may use its own allowed notes. |
| Evaluation | Plant known distinguishable agent, tool, harness and verifier faults; compare observed classifications and independent causes against frozen truth; missing telemetry remains unknown. |
| Improvement | Start from identical intentionally deficient disposable runtime; permit identical source/budget constraints, freeze acceptance oracle outside candidate; record diagnosis, candidate patch, real before/after trial, independent acceptance/rejection, local release and new-task effect. |
| Joint contribution | Sequence across separate sessions/projects with identical opportunities to learn and revise; evaluate the actual final deliverable plus five runtime capability observations, and track consumed resources. |

The real longitudinal engine should reuse Harbor multi-step and native fresh
sessions, not replay prior user answers to the treatment alone. The existing
`harbor_eval.py` single-step campaign parser deliberately rejects multi-step
results; a longitudinal adapter must preserve per-step outcomes and session/
artifact lineage, rather than drop them. For the complete impact study use
unseen frozen tasks with positive/negative/ambiguous verifier controls and
independent review of oracle quality. Predeclare task strata, model and
resource/owner bounds, randomize/counterbalance runs, choose a practical effect
threshold and sample size based on pilot variance; use paired task-level
uncertainty with missing-data sensitivity. Report task correctness, system
reliability, quality, time, complete or explicitly missing cost/usage, human
intervention and failures individually, never average away a binding violation.
A small public pilot is not grounds to expand autonomous write scope.

## Yönerge sınavları ve sürtünme döngüsü

`engineering-standards/exams.py`, ajanlara giden yönergeleri o yönergeyi gerçekte alan modellerle, küçük ve uydurma durumlarda sınar. Cevabı düz kod denetler, sonuç yönergenin özetiyle birlikte `exam-results.json` dosyasına yazılır.

- `python exams.py status` model çağırmadan hangi sınavın güncel olmadığını gösterir. Yönerge değişip sınavı yenilenmediyse birim testleri kalır.
- `python exams.py run` yalnız güncel olmayanları çalıştırır ve abonelik limitinden harcar.
- `python exams.py run --without-rule` ilgili kuralı çıkarıp sınavın bunu fark edip etmediğini ölçer. Kuralsız da geçilen sınav gerilemeyi yakalar, ama kuralın işe yaradığını kanıtlamaz.
- Üç deneme küçük bir örnektir; tek cevabın değişmesi gürültü sayılır.

`friction.py` motorun kendi sorunlarını yerel bir dosyada toplar: güçlü modele geçiş, yeniden planlama, çok turda kabul, sessiz oturum, iş bitince açık kalan sunucu ve iş ajanının kaydında `Motor:` ile başlayan satırlar. En az üç kez ve iki ayrı işte görülen sorun oturum başında konuşan ortağa bildirilir. Motor kendini değiştirmez; kararı kullanıcı verir. Karar `friction.py close <kimlik> cozuldu|istemiyor` ile kaydedilir.
