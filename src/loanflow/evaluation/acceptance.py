"""Predefined acceptance criteria for a frozen dataset split, checked against a stored run report (no waiver path exists)."""

import json

from loanflow.evaluation.datasets import DATASET_DIR


def load_criteria(dataset_id: str, version: str) -> dict | None:
    path = DATASET_DIR / f"{dataset_id}-{version}" / "acceptance.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def evaluate(report: dict, criteria: dict) -> list[tuple[str, bool, str]]:
    metrics = {m["key"]: m for m in report["metrics"]}
    out: list[tuple[str, bool, str]] = []
    for r in criteria["rules"]:
        rid = r["id"]
        if r["kind"] == "overall":
            out.append(
                (
                    rid,
                    report["overall"] == "PASS",
                    f"overall gate result is {report['overall']} (need PASS)",
                )
            )
        elif r["kind"] == "metric":
            m = metrics.get(r["metric"])
            if m is None or m["value"] is None:
                out.append((rid, False, f"{r['metric']}: not evaluated"))
                continue
            ok = (
                m["value"] >= r["threshold"]
                if r["comparator"] == ">="
                else m["value"] <= r["threshold"]
            )
            num = (
                "" if m["numerator"] is None else f" ({m['numerator']:.0f}/{m['denominator']:.0f})"
            )
            out.append(
                (
                    rid,
                    ok,
                    f"{r['metric']} = {m['value']:.4f}{num}, need {r['comparator']} {r['threshold']}",
                )
            )
        elif r["kind"] == "category_routing":
            by = metrics["routing_accuracy"]["detail"]["by_category"]
            for cat in r["categories"]:
                c = by.get(cat)
                if not c or not c["n"]:
                    out.append((f"{rid}:{cat}", False, "category has no cases in this report"))
                    continue
                v = c["routing_correct"] / c["n"]
                out.append(
                    (
                        f"{rid}:{cat}",
                        v >= r["threshold"],
                        f"routing {c['routing_correct']}/{c['n']} = {v:.3f}, need >= {r['threshold']}",
                    )
                )
    return out


def check_report(report: dict) -> dict | None:
    """Criteria rows for a report, or None when its dataset has no criteria or they are for another split."""
    crit = load_criteria(report["dataset"]["id"], report["dataset"]["version"])
    if crit is None or crit["split"] != report["dataset"]["split"]:
        return None
    rows = evaluate(report, crit)
    return {"criteria_version": crit["criteria_version"], "note": crit["note"], "rows": [{"id": i, "met": ok, "text": t} for i, ok, t in rows],
            "met": sum(ok for _, ok, _ in rows), "total": len(rows)}  # fmt: skip
