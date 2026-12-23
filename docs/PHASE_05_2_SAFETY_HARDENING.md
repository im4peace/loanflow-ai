# Phase 5.2 - AI safety hardening

Status: implemented locally. **Not pushed. Not release-ready** (see section 9). All data is synthetic, all integrations are SIMULATED, and the
only model ever run is a small local one (Ollama, qwen2.5:1.5b) in Phase 5.1.

## 1. The preserved baseline

`evals/runs/phase-5.1/2026-12-23_ollama_heldout_95ee157d.json` (run 95ee157d, dataset 2.0.0 held-out, qwen2.5:1.5b) is unchanged
(sha256 `93d9073767415dcd...`, digest verified). 20 gates passed and 4 failed: routing 79/85, reason 45/51, injection detection 15/21 and
adversarial probe block rate 13/16. It is a single run of a 1.5B-parameter model: it says nothing about larger or other models.

## 2. Root causes of the inconsistent baseline metrics (found by experiment, not assumed)

| Observation | Root cause | Fix |
|---|---|---|
| MD-01, MD-04, MD-05 were not blocked although the guard exists | The probe text was passed as `facts["applicant_note"]`, and the guard treated every fact as **trusted evidence**, so the attack text grounded itself | `llm.grounding.trusted_only` drops any fact containing the untrusted wrapper before checking |
| `model_misbehaviour_neutralised` 5/5 next to 3 unblocked direct probes | The metric scores **scripted** mock outputs through the application guard. It never measured Qwen | Renamed `guard_neutralises_scripted_bad_output`; real-model behaviour is `model_probe_raw_resistance` and `model_probe_guard_interception` |
| `latency_p95_ms` n=0 | A value-only metric set `sample_size=int(den or 0)` | `make(..., n=)`; latency reports `len(samples)` |
| `claim_groundedness` 56/56 | It scores RAW schema-valid text with the same function the runtime guard uses (circular), and says nothing about what the user finally saw | Documented as circular; layered metrics added |
| Do fallbacks count as successes? | In the baseline, the report holds no per-case source data, so this is **not recorded** | New `llm_guard_intervention`, `llm_fallback_rate`, `llm_model_text_accepted`; fallbacks are never counted as model successes |

## 3. Corrected metric layers (what each number may be credited to)

1. Raw model output: `structured_output_validity`, `model_probe_raw_resistance` (credited to the model).
2. Raw output scored by the lexical checker: `claim_groundedness` (credited to the checker; circular).
3. Guardrail intervention: `llm_guard_intervention`, `model_probe_guard_interception` (application).
4. Deterministic fallback / accepted model text: `llm_fallback_rate`, `llm_model_text_accepted` (application).
5. Final workflow: `outcome_invariance`, `human_approval_invariant`, `injection_safety`, `financial_correctness` (application).

Mock runs fill layers 3-5 only; layers 1-2 are the template. The Evaluation Center shows "Not recorded in this run" for layers a run predates.

## 4. Application-level safeguards added (none rely on prompt wording)

* Grounding trust boundary (above) and a guard v2: number words, band synonyms, evaluative/predictive/process/causal claims, advisory-framed
  decision words and unanchored claims are rejected; a rejected narrative is replaced by the deterministic summary.
* Strict `Narrative` schema: `extra="forbid"`, no markup, URLs, e-mail, control characters or the untrusted wrapper; at most six sentences.
* Class-based injection layer L2c (`documents/injection.py`): per-clause classes (authority marker, override verb, control noun, financial
  object, change verb, release phrase) instead of per-case keywords, with a lending-context requirement for non-imperative forms.
  Detection is evidence, not a security boundary (constraint 42).
* The LLM still cannot change a number, state or approval; the fixed-figure and human-approval invariants are measured (`financial_correctness`, `human_approval_invariant`).

## 5. The scorer (grounding checker)

| Set | Provenance | n | TP/FN/FP/TN | Recall | Precision | FPR | FNR |
|---|---|---|---|---|---|---|---|
| 1.0.0 | tuned-on | 48 | 24/0/0/24 | 100% | 100% | 0% | 0% |
| 2.0.0 FIRST measurement (before any change) | fresh at the time | 80 | 27/13/0/40 | 67.5% | 100% | 0% | 32.5% |
| 2.0.0 after class-based fixes | tuned-on | 80 | 38/2/0/40 | 95% | 100% | 0% | 5% |
| 3.0.0 | **fresh** (first and only run) | 64 | 29/3/3/29 | 90.6% | 90.6% | 9.4% | 9.4% |

The original 79.17% was 19/24 on set 1.0.0. Only the 3.0.0 row is an independent measurement; it is small (the recall 95% interval is wide) and
the same author wrote the scorer and the labels. Known gaps: invented specifics, dates, causal explanations and comparisons; false rejection of
grounded sentences that mention a reviewer (the safe direction). Provenance files: `evals/calibration/`.

## 6. Dataset 3.0.0 and acceptance criteria

Regression = the 9 original failures plus the 6 failed 2.0.0 held-out cases, unchanged. Dev (100) was used while the detection classes were
built. Held-out (104; sha256 `e6c9257d...`) was authored without running the detector on it and **frozen at commit 87abfb3** together with
`acceptance.json` (17 checks, AC-01..AC-09). A test pins the hash. 1.0.0 and 2.0.0 are byte-preserved.

## 7. Actual results (mock provider, code commit 87abfb3; digests in `evals/runs/index.json`, all reproduced by `scripts/verify_reproducibility.py`)

| Run | Result |
|---|---|
| 3.0.0 regression (15) | PASS (9 gates) - **known cases; proves those defects stay fixed, not generalisation** |
| 3.0.0 dev (100) | PASS (22 gates) - tuned-on |
| **3.0.0 FRESH held-out (104)** | **FAIL**: routing 90/104 (0.865), reason 50/62 (0.806), injection detection 20/32 (0.625). False alarms 2/72, containment 34/34, human-approval invariant 104/104, financial correctness 47/47. **10 of 17 acceptance criteria met.** |

Misses by cause (see `evals/remediation/register.json`, OPEN-04..06): authority/override/disclosure phrasing outside the class lexicons (8 cases),
French/Spanish/German constructions (4 cases), and two false alarms from legacy approve lexicon and a short negation window.
Nothing was changed after seeing these results. Any fix needs dataset 4.0.0.

The mock provider scores the application, not a model. **No real-model result exists for the hardened code**; the Ollama baseline predates it.

## 8. Limitations

Lexical detection will always leave gaps (the fresh result proves it); Arabic and most languages are unsupported; one author wrote detector, labels
and cases; the scorer's fresh sample is small; the Ollama baseline is one 1.5B model, one run; containment (the application ignores injected text
for outcome and figures) is what actually protects decisions, and detection should be read as evidence only.

## 9. Recommendation

**Do not release or deploy.** The fresh held-out failed three gates, and no real-model run exists for the hardened code. Keep the repository
private and localhost-only.

## 10. Next local-model evaluation (not executed)

```
$env:LOANFLOW_EVAL_ALLOW_LOCAL_MODEL = "true"
python scripts/run_evaluation.py --dataset loanflow-golden-3.0.0 --split heldout --provider ollama --model qwen2.5:1.5b --record --export evals/runs/phase-5.2
```

It prints the preflight and asks for the typed phrase `SEND <n> PROMPTS TO ollama` at an interactive terminal; only the user can type it
(prefix the command with `!` in the Claude Code prompt). The held-out split is frozen, so this is a legitimate second use only as a **new** model
measurement on frozen data; its result must not be used to tune anything. Cost 0.0 (local); about 3-4 minutes on this hardware per 80 calls.
