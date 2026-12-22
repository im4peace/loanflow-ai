"""Remediation register: root-cause classification and fix tracking, verified against STORED run results.

The register is curated text (diagnoses written after measurement). Whether a fix is verified is never asserted by the register:
it is derived from the case results of stored evaluation runs.
"""

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from loanflow.evaluation.datasets import ROOT

REGISTER_PATH = ROOT / "evals" / "remediation" / "register.json"


class Defect(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    root_cause: str
    status: str
    found_by: str
    baseline_cases: list[str] = Field(default_factory=list)
    heldout_cases: list[str] = Field(default_factory=list)
    fix: str | None = None
    fix_commit: str | None = None
    regression_cases: list[str] = Field(default_factory=list)
    fresh_heldout_categories: list[str] = Field(default_factory=list)
    next_step: str | None = None


class Register(BaseModel):
    model_config = ConfigDict(extra="forbid")

    register_version: str
    note: str
    defects: list[Defect]


def load_register(path: Path = REGISTER_PATH) -> Register:
    return Register.model_validate(json.loads(path.read_text(encoding="utf-8")))


def _case_outcomes(runs: list[dict]) -> dict[str, dict[str, bool]]:
    """dataset_version/split -> case_id -> matched, from the stored reports (latest run of each version+split wins)."""
    out: dict[str, dict[str, bool]] = {}
    for run in sorted(runs, key=lambda r: r["created_at"]):
        if run["provider_kind"] != "mock":
            continue
        rep = run["report"]
        key = f"{rep['dataset']['version']}/{rep['dataset']['split']}"
        out[key] = {c["case_id"]: bool(c["match"]) for c in rep["case_results"]}
    return out


def verify(register: Register, runs: list[dict]) -> list[dict[str, Any]]:
    """Per defect: the regression cases' status in the stored 2.0.0 regression run, and the fresh held-out failures by category."""
    outcomes = _case_outcomes(runs)
    reg = outcomes.get("2.0.0/regression")
    held = outcomes.get("2.0.0/heldout")
    held_rep = next((r["report"] for r in sorted(runs, key=lambda r: r["created_at"]) if r["report"]["dataset"]["version"] == "2.0.0" and r["report"]["dataset"]["split"] == "heldout" and r["provider_kind"] == "mock"), None)  # fmt: skip
    cats = {c["case_id"]: c["category"] for c in (held_rep["case_results"] if held_rep else [])}
    items = []
    for d in register.defects:
        row: dict[str, Any] = d.model_dump()
        if d.regression_cases:
            if reg is None:
                row["regression_check"] = "not recorded"
            else:
                ok = [c for c in d.regression_cases if reg.get(c) is True]
                row["regression_check"] = (
                    f"{len(ok)}/{len(d.regression_cases)} regression cases pass"
                )
        else:
            row["regression_check"] = "-"
        if d.heldout_cases:
            bad = [c for c in d.heldout_cases if held is not None and held.get(c) is False]
            row["heldout_check"] = (
                f"{len(bad)}/{len(d.heldout_cases)} still failing on the fresh held-out"
                if held
                else "not recorded"
            )
        elif d.fresh_heldout_categories and held:
            n = [c for c, k in cats.items() if k in d.fresh_heldout_categories]
            f = [c for c in n if held.get(c) is False]
            row["heldout_check"] = (
                f"{len(n) - len(f)}/{len(n)} fresh held-out cases in related categories pass"
            )
        else:
            row["heldout_check"] = "-"
        items.append(row)
    return items


RUN_INDEX_PATH = ROOT / "evals" / "runs" / "index.json"


def run_index(path: Path = RUN_INDEX_PATH) -> dict[str, dict[str, str]]:
    """run_id -> {role, note, code_commit, file}: what each committed run IS (original baseline, re-run, fresh held-out, ...)."""
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8")).get("runs", {})
