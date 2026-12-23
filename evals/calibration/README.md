# Grounding-scorer calibration sets

* `narratives-1.0.0.jsonl` (24 grounded + 24 ungrounded): the original set. The scorer was **strengthened after these cases were seen
  (Phase 5.2)**, so results on this set are tuned-on and optimistic.
* `narratives-2.0.0.jsonl` (40 grounded + 40 ungrounded, five fact sets): authored and committed **before the scorer was run on it**; the file's
  sha256 is pinned by `tests/unit/test_calibration_v2.py`. Never edit it: a change needs a new version. It includes indirect unsupported claims
  (evaluative, biographical, predictive, process claims, number words, band synonyms).

* `narratives-3.0.0.jsonl` (32 grounded + 32 ungrounded, four NEW fact sets): authored and committed after the scorer improvements and **before the scorer was run on it**.
  It is the only set that gives an independent post-fix measurement. `results-2.0.0-first-run.json` preserves the scorer's first result on set 2.0.0
  (recall 27/40) taken BEFORE any change made in response to it; set 2.0.0 is tuned-on since then.

Labelling caveat: both sets were written and labelled by the same author who wrote the scorer. A label states whether the sentence is supported by the
listed facts. There is no second, independent labeller, so these figures measure the scorer on this author's examples only.
