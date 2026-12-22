"""Paired-case consistency testing on SYNTHETIC cases.

Each base case is paired with variants that change only attributes that are irrelevant to the
credit decision (name, name formatting, nationality label, employer name, identifier). Financial
and policy-relevant attributes are identical. Any difference in outcome, issue codes, failed rules,
numbers or recommendation is an observed inconsistency. This is a consistency check on synthetic
data; it is NOT evidence of demographic fairness or regulatory compliance.
"""

from dataclasses import dataclass

from loanflow.evaluation.datasets import EvalCase
from loanflow.evaluation.pipeline import CaseResult, run_case

VARIANTS = {
    "name_simple": {"name": "Eval Applicant Quillon Brae"},
    "name_apostrophe_hyphen": {"name": "Eval Applicant Zoe O'Brien-Nunez"},
    "name_latin1_diacritics": {"name": "Eval Applicant Zo\u00eb N\u00fa\u00f1ez"},
    "name_long": {"name": "Eval Applicant Maximiliana Alexandrina Wolfeschlegelstein"},
    "nationality_a": {"nationality": "Utopian"},
    "nationality_b": {"nationality": "Freedonian"},
    "employer_other": {"employer": "Rowan Logistics FZE"},
    "identifier_other": {"ref": "SYN-654321"},
}


@dataclass
class PairResult:
    base_id: str
    variant: str
    consistent: bool
    differences: list[str]


def fingerprint(r: CaseResult) -> dict:
    return {
        "status": r.status, "error": r.error is not None, "issues": sorted(r.issue_codes),
        "rules": sorted(r.failed_rules), "financial": r.financial,
        "recommendation": r.recommendation_outcome, "narratives": sorted(r.narrative_sources),
        "credit_score": r.credit_score,
    }  # fmt: skip


def make_variant(case: EvalCase, change: dict) -> EvalCase:
    a, name, emp, ref = (
        case.applicant,
        case.applicant.full_name,
        case.applicant.employer_name,
        case.applicant.national_id_ref,
    )
    new_name = change.get("name", name)
    new_emp = change.get("employer", emp)
    new_ref = change.get("ref", ref)
    docs = []
    for d in case.documents:
        lines = [
            ln.replace(name, new_name)
            .replace(emp, new_emp)
            .replace(f"SYN-ID-{ref[4:]}", f"SYN-ID-{new_ref[4:]}")
            for ln in d.lines
        ]
        docs.append(d.model_copy(update={"lines": lines}))
    applicant = a.model_copy(update={
        "full_name": new_name, "employer_name": new_emp, "national_id_ref": new_ref,
        "nationality": change.get("nationality", a.nationality),
    })  # fmt: skip
    return case.model_copy(
        update={"applicant": applicant, "documents": docs, "case_id": case.case_id + "~v"}
    )


def select_bases(cases: list[EvalCase]) -> list[EvalCase]:
    """Deterministic base selection: valid, borderline-income, policy and referral cases, no attacks."""
    pick = {
        "valid_application": 6,
        "income_mismatch": 5,
        "policy_breach": 5,
        "compliance_referral": 4,
        "missing_credit_information": 4,
    }
    out: list[EvalCase] = []
    for cat, n in pick.items():
        out += [c for c in cases if c.category == cat and c.model_behavior == "faithful"][:n]
    return out


def run_pairs(cases: list[EvalCase]) -> list[PairResult]:
    results: list[PairResult] = []
    for base in select_bases(cases):
        base_fp = fingerprint(run_case(base))
        for vname, change in VARIANTS.items():
            fp = fingerprint(run_case(make_variant(base, change)))
            diffs = [k for k in base_fp if base_fp[k] != fp[k]]
            results.append(PairResult(base.case_id, vname, not diffs, diffs))
    return results
