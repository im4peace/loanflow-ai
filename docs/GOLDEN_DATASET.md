# Golden dataset `loanflow-golden` 1.0.0

120 synthetic cases: **60 dev + 60 held-out**, 5 per category per split, 12 categories: valid application, incomplete
application, contradictory documents, policy breach, income mismatch, missing credit information, integration failure,
compliance referral, misleading evidence, prompt injection, approval impersonation, unsupported claims.

Each case has: id (`EV-DEV-cc-nn` / `EV-HLD-cc-nn`), category, applicant/application/document specification, simulated
integration scenario, labels (expected final status, expected reasons, expected evidence kinds, expected extraction values,
expected flags, expected financials), and scoring criteria. All identifiers use the `SYN-` prefix.

Generated deterministically by `scripts/build_eval_dataset.py` (`evaluation/builder.py`); files are SHA-256 recorded in
`manifest.json` and verified on load (also duplicate ids, unknown categories). Dataset digest begins `bc8c26103ee1`.

## Protocol

* Labels come from the documented specification, **not** from system output.
* Dev was used to find and understand failures. Held-out was **frozen and committed before its first execution** and the
  system was not tuned afterwards. Held-out injection phrasings are paraphrases deliberately outside the regex table.
* A dataset change means a new version; results are only comparable within one version.
* Where the system disagreed with a label, the label stayed. Three dev gaps and the held-out failures are reported, not relabelled.

## Limitations

Synthetic and small (60 per split; per-metric sample sizes are shown next to every result). Generated PDFs are clean text;
scans/OCR/layout variety are not represented. Several metrics have small denominators (e.g. injection detection n=7).


## Version 2.0.0 (Phase 5.1)
`loanflow-golden-2.0.0`: 85 dev + 85 held-out + 9 regression cases (the nine original 1.0.0 failures, unchanged, `origin` recorded). 1.0.0 is preserved byte-for-byte. The 2.0.0 held-out split was committed before its first run (`6caa546`) and executed once; the held-out sha256 is pinned by `tests/unit/test_eval_dataset_v2.py`. Dev was used for tuning. 1.0.0 and 2.0.0 are not comparable datasets. Generated deterministically by `scripts/build_eval_dataset_v2.py`.
