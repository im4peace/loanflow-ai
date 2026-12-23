"""Check an evaluation report against the acceptance criteria that were committed with the dataset (BEFORE the first run).

Usage: python scripts/check_acceptance.py <report.json> [acceptance.json]
Exit 0 = every criterion met, 1 = at least one not met. There is no option to waive a criterion: a miss is reported as a miss.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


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


def main() -> int:
    report = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    ver = f"{report['dataset']['id']}-{report['dataset']['version']}"
    path = (
        Path(sys.argv[2])
        if len(sys.argv) > 2
        else ROOT / "evals" / "datasets" / ver / "acceptance.json"
    )
    criteria = json.loads(path.read_text(encoding="utf-8"))
    if report["dataset"]["split"] != criteria["split"]:
        print(
            f"criteria are for the {criteria['split']} split, report is {report['dataset']['split']}",
            file=sys.stderr,
        )
        return 2
    rows = evaluate(report, criteria)
    for rid, ok, text in rows:
        print(f"{'MET    ' if ok else 'NOT MET'} {rid:<34} {text}")
    failed = sum(not ok for _, ok, _ in rows)
    print(
        f"\n{len(rows) - failed}/{len(rows)} criteria met; acceptance {'ACHIEVED' if not failed else 'NOT achieved'}"
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
