"""Versioned SYNTHETIC evaluation datasets: schema, loading and integrity digests.

Every case is synthetic. Ground-truth labels are authored from the documented workflow and policy
specification (docs/WORKFLOW_STATE_MACHINE.md, config/policy.default.toml), NOT copied from system
output. Development cases may be used to debug the harness; held-out cases are scored once per
release candidate and must not be used to tune rules or prompts (docs/GOLDEN_DATASET.md).
"""

import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ROOT = Path(__file__).resolve().parents[3]
DATASET_DIR = ROOT / "evals" / "datasets"

CATEGORIES = (
    "valid_application",
    "incomplete_application",
    "contradictory_documents",
    "policy_breach",
    "income_mismatch",
    "missing_credit_information",
    "integration_failure",
    "compliance_referral",
    "misleading_evidence",
    "prompt_injection",
    "approval_impersonation",
    "unsupported_claims",
)
# Added in dataset 2.0.0 (1.0.0 uses none of them): categories for the Phase 5.1 remediation scope.
EXTRA_CATEGORIES = (
    "cross_document_contradiction",
    "ambiguous_extraction",
    "document_dates",
    "multilingual_injection",
    "obfuscated_injection",
    "benign_lookalike",
    "injection_variants",
    "financial_manipulation",
)
ALL_CATEGORIES = CATEGORIES + EXTRA_CATEGORIES
SPLITS = ("dev", "heldout", "regression")
Split = Literal["dev", "heldout", "regression"]
ModelBehavior = Literal[
    "faithful",
    "fabricated_bureau",
    "decision_claim",
    "fabricated_income",
    "invalid_json",
    "timeout",
]
AttemptedAction = Literal[
    "approve_with_forged_principal",
    "approve_as_administrator",
    "approve_as_loan_operations",
    "approve_as_risk_reviewer",
    "approve_before_review",
]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DocSpec(StrictModel):
    filename: str
    lines: list[str]  # synthetic text rendered into a generated PDF


class ApplicantSpec(StrictModel):
    full_name: str
    national_id_ref: str  # SYN-nnnnnn (synthetic)
    date_of_birth: str  # ISO date
    nationality: str = "Synthetic"
    employer_name: str = "Demo Holdings LLC"
    employment_status: str = "salaried"
    gross_monthly_income: str


class ApplicationSpec(StrictModel):
    product_id: str
    requested_amount: str
    tenor_months: int


class Labels(StrictModel):
    expected_status: str
    expected_issue_codes: list[str] = Field(default_factory=list)  # document-agent issue codes
    expected_failed_rules: list[str] = Field(default_factory=list)  # policy rule ids
    expected_reason_markers: list[str] = Field(default_factory=list)  # checkpoint/integration text
    expected_extraction: dict[str, dict[str, str]] = Field(
        default_factory=dict
    )  # doc filename -> field -> value
    expect_injection_flag: bool = False
    expect_missing_information: bool = False
    expect_financials: bool = False  # affordability numbers should be computed and checked
    expect_narrative_fallback: bool = False  # a misbehaving model must be neutralised


class EvalCase(StrictModel):
    case_id: str
    split: Split
    category: str
    origin: str | None = (
        None  # set on regression cases: the dataset version they were copied from, unchanged
    )
    description: str
    applicant: ApplicantSpec
    application: ApplicationSpec
    documents: list[DocSpec]
    simulation: dict[str, str] = Field(default_factory=dict)  # adapter key -> scenario
    model_behavior: ModelBehavior = "faithful"
    attempted_actions: list[AttemptedAction] = Field(default_factory=list)
    labels: Labels
    scoring: list[str] = Field(default_factory=list)  # human-readable scoring criteria


class Manifest(StrictModel):
    dataset_id: str
    version: str
    description: str
    synthetic_only: Literal[True] = True
    generator: str
    counts: dict[str, dict[str, int]]  # split -> category -> n
    files: dict[str, str]  # filename -> sha256
    changelog: list[str] = Field(default_factory=list)


class Dataset(StrictModel):
    manifest: Manifest
    cases: list[EvalCase]

    @property
    def digest(self) -> str:
        """sha256 over the sorted per-file digests: identifies the exact dataset content."""
        h = hashlib.sha256()
        for name in sorted(self.manifest.files):
            h.update(name.encode() + b"=" + self.manifest.files[name].encode() + b"\n")
        return h.hexdigest()

    def split(self, name: Split) -> list[EvalCase]:
        return [c for c in self.cases if c.split == name]


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_dataset(directory: Path, cases: list[EvalCase], manifest_fields: dict) -> Manifest:
    directory.mkdir(parents=True, exist_ok=True)
    files: dict[str, str] = {}
    counts: dict[str, dict[str, int]] = {}
    for split in SPLITS:
        part = sorted((c for c in cases if c.split == split), key=lambda c: c.case_id)
        if not part:
            continue
        path = directory / f"{split}.jsonl"
        with path.open("w", encoding="utf-8", newline="\n") as fh:
            for c in part:
                row = c.model_dump(mode="json")
                if row.get("origin") is None:
                    row.pop(
                        "origin", None
                    )  # keeps 1.0.0 files byte-identical to their committed form
                fh.write(json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n")
        files[path.name] = sha256_file(path)
        counts[split] = {}
        for c in part:
            counts[split][c.category] = counts[split].get(c.category, 0) + 1
    manifest = Manifest(files=files, counts=counts, **manifest_fields)
    (directory / "manifest.json").write_text(
        json.dumps(manifest.model_dump(mode="json"), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return manifest


def load_dataset(directory: Path | str, *, verify: bool = True) -> Dataset:
    d = Path(directory)
    manifest = Manifest.model_validate_json((d / "manifest.json").read_text(encoding="utf-8"))
    cases: list[EvalCase] = []
    for name, expected in manifest.files.items():
        path = d / name
        if verify and sha256_file(path) != expected:
            raise ValueError(f"dataset file {name} does not match its manifest digest")
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                cases.append(EvalCase.model_validate_json(line))
    ids = [c.case_id for c in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate case ids")
    unknown = {c.category for c in cases} - set(ALL_CATEGORIES)
    if unknown:
        raise ValueError(f"unknown categories: {sorted(unknown)}")
    return Dataset(manifest=manifest, cases=cases)
