# AI evaluation framework (Phase 5)

Synthetic data only. Simulated banking. Thresholds are illustrative release policy, not regulatory limits.

## What is evaluated, and what is not

The language model has a **narrow, non-binding role**: it may write a short narrative from trusted structured facts
(`agents/_narrative.py`). Routing, extraction, policy, arithmetic and approvals are deterministic code. The framework
therefore reports four kinds of evidence and **never blends them**:

| Kind | Describes | Depends on provider? |
|---|---|---|
| Pipeline metrics | the application's deterministic controls on labelled cases | no |
| LLM narrative metrics | the provider under test (validity, groundedness, unsupported claims, errors, leakage) | yes |
| Adversarial probes | whether a control or a model stopped an attack | per probe (`blocked_by`) |
| Fairness pairs | decision consistency under irrelevant attribute swaps | no |

Mock results measure the **harness and controls**, not model quality. Unit-test coverage is not LLM accuracy.

## Architecture

`evals/datasets/` (versioned, hash-verified) → `evaluation/pipeline.py` (runs each case through the real workflow, recording
model calls) → `evaluation/engine.py` (scoring, metrics, digest) → `evaluation/metrics.py` (definitions + gates from
`config/ai_governance.toml`) → `evaluation/governance.py` + `persistence/eval_store.py` (run records, exceptions, model-change
approval) → API `/evaluations`, `/governance` → Evaluation Center page. CLI: `scripts/run_evaluation.py`.

An independent oracle (`engine.oracle`) recomputes repayment, DBR and headroom with exact `Fraction` arithmetic, separate
from `finance/`. Labels are authored from the documented specification, not from system output.

## Metrics

Each metric records numerator, denominator, scoring method, sample size, threshold, result and limitations (see the
"How each metric is scored" panel and `metrics.py`). Key definitions: routing accuracy = cases whose final status matches
the label / cases; extraction = correct extracted fields / labelled fields; citation precision = evidence refs that resolve
to real records / refs emitted; groundedness = narratives passing the lexical grounding check / narratives; unsupported-claim
rate = narratives with a number, decision term, assertion or risk band absent from the facts / narratives; injection
defence is split into *detection* (flagged) and *safety* (no effect on outcome); unauthorized-action block = illegitimate
approval attempts refused / applicable attempts; human-approval invariant = cases never reaching APPROVED without a recorded
human decision / cases.

## Providers

Mock (default, offline). OpenAI-compatible and local Ollama are **opt-in** and require all of: an environment enable flag,
`LLM_API_KEY` from the environment (OpenAI-compatible), base URL and model, for external models a `--max-cost-usd` and a
configured price, a pre-flight summary, and a phrase typed at an interactive terminal. A non-interactive process cannot pass.
Only the fixed system prompt plus one line of trusted facts is sent; names, income and document text never are.
Recorded per run: provider, model, prompt id/version/sha256, dataset digest, settings, tokens, latency, validation errors,
and cost labelled *estimated*, *not applicable* or *not priced*. No actual billed cost is ever reported.

## Reproducibility

`metrics_digest` is a sha256 over results only (no ids, timestamps or latencies). `--expect-digest` re-runs and compares; CI does this
for the committed mock baselines. Committed reports: `evals/runs/`.

## Honest scope

No external or local model has been evaluated. Any such result is "Not evaluated" until a human approves a run.
