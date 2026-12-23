"""Measure the lexical grounding scorer on a labelled calibration set: a full confusion matrix, not one rate.

Positive class = "ungrounded" (the scorer should flag it). recall = tp/(tp+fn); precision = tp/(tp+fp);
false-positive rate = fp/(fp+tn) (grounded text wrongly flagged); false-negative rate = fn/(tp+fn).
A Wilson 95% interval is attached to recall and false-positive rate because the sets are small.
Provenance matters: a set the scorer was tuned on is optimistic; only a set committed BEFORE the scorer was run on it is a fresh test.
"""

import json
import math
from pathlib import Path

from loanflow.evaluation.datasets import ROOT
from loanflow.llm.grounding import check

CALIBRATION_DIR = ROOT / "evals" / "calibration"
# provenance of each set relative to the current scorer (see evals/calibration/README.md)
SETS: dict[str, str] = {
    "narratives-1.0.0": "tuned-on (the scorer was strengthened after these cases were seen)",
    "narratives-2.0.0": "tuned-on since its first measurement (recall 27/40 is preserved in results-2.0.0-first-run.json)",
    "narratives-3.0.0": "FRESH: committed before the scorer was run on it",
}


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    if n == 0:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return round(max(0.0, c - h), 4), round(min(1.0, c + h), 4)


def measure(path: Path) -> dict:
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    tp = fn = fp = tn = 0
    for r in rows:
        flagged = not check(r["text"], r["facts"]).grounded
        if r["label"] == "ungrounded":
            tp, fn = tp + flagged, fn + (not flagged)
        else:
            fp, tn = fp + flagged, tn + (not flagged)
    pos, neg = tp + fn, fp + tn
    return {
        "set": path.stem,
        "n": len(rows),
        "tp": tp,
        "fn": fn,
        "fp": fp,
        "tn": tn,
        "recall": round(tp / pos, 4) if pos else None,
        "precision": round(tp / (tp + fp), 4) if tp + fp else None,
        "false_positive_rate": round(fp / neg, 4) if neg else None,
        "false_negative_rate": round(fn / pos, 4) if pos else None,
        "recall_ci95": wilson(tp, pos),
        "false_positive_rate_ci95": wilson(fp, neg),
        "provenance": SETS.get(path.stem, "unknown"),
    }
