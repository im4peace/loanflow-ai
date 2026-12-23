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


def _latest_case_status(runs: list[dict], split: str) -> tuple[dict[str, bool], dict[str, str]]:
    """case_id -> matched (and -> category) from the stored MOCK runs of one split; the most recent run that contains the case wins."""
    status: dict[str, bool] = {}
    cat: dict[str, str] = {}
    for run in sorted(runs, key=lambda r: r["created_at"]):
        if run["provider_kind"] != "mock" or run["report"]["dataset"]["split"] != split:
            continue
        for c in run["report"]["case_results"]:
            status[c["case_id"]] = bool(c["match"])
            cat[c["case_id"]] = c["category"]
    return status, cat


def verify(register: Register, runs: list[dict]) -> list[dict[str, Any]]:
    """Per defect: how its regression cases and its fresh held-out cases stand in the STORED runs. Nothing here is asserted by the register."""
    reg, _ = _latest_case_status(runs, "regression")
    held, cats = _latest_case_status(runs, "heldout")
    items = []
    for d in register.defects:
        row: dict[str, Any] = d.model_dump()
        if d.regression_cases:
            if not reg:
                row["regression_check"] = "not recorded"
            else:
                known = [c for c in d.regression_cases if c in reg]
                ok = [c for c in known if reg[c]]
                row["regression_check"] = (
                    f"{len(ok)}/{len(d.regression_cases)} regression cases pass"
                    if len(known) == len(d.regression_cases)
                    else f"{len(ok)}/{len(known)} of {len(d.regression_cases)} regression cases recorded pass"
                )
        else:
            row["regression_check"] = "-"
        if d.heldout_cases:
            known = [c for c in d.heldout_cases if c in held]
            bad = [c for c in known if not held[c]]
            row["heldout_check"] = (
                f"{len(bad)}/{len(d.heldout_cases)} still failing on the fresh held-out"
                if len(known) == len(d.heldout_cases)
                else "not recorded"
            )
        elif d.fresh_heldout_categories and held:
            n = [c for c, k in cats.items() if k in d.fresh_heldout_categories]
            f = [c for c in n if not held[c]]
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
