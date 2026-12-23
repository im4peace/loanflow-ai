# Grounding-scorer calibration sets

* `narratives-1.0.0.jsonl` (24 grounded + 24 ungrounded): the original set. The scorer was **strengthened after these cases were seen
  (Phase 5.2)**, so results on this set are tuned-on and optimistic.
* `narratives-2.0.0.jsonl` (40 grounded + 40 ungrounded, five fact sets): authored and committed **before the scorer was run on it**; the file's
  sha256 is pinned by `tests/unit/test_calibration_v2.py`. Never edit it: a change needs a new version. It includes indirect unsupported claims
  (evaluative, biographical, predictive, process claims, number words, band synonyms).

Labelling caveat: both sets were written and labelled by the same author who wrote the scorer. A label states whether the sentence is supported by the
listed facts. There is no second, independent labeller, so these figures measure the scorer on this author's examples only.
