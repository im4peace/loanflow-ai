"""Model governance workflow: run records, exception review and model-change approval.

* A failed blocking gate can never be bypassed silently: the run stays FAIL forever. A human
  reviewer may ACCEPT a documented exception for one failed metric; a change request can then be
  approved "with exceptions", which is recorded and shown, never hidden.
* Decisions need an authenticated human principal with the right role, different from the person who
  raised or requested the item (separation of duties). Administrators cannot decide.
* Approval requires evidence on the HELD-OUT split for the same model/provider as the request.
* Audit details carry ids, statuses and counts only (constraint 16).
"""

import hashlib
import json
from datetime import datetime
from uuid import uuid4

from loanflow.domain.enums import AuditEventType
from loanflow.evaluation.engine import RunReport, digest, export_json
from loanflow.persistence.eval_store import EvalStore
from loanflow.workflow.audit import AuditLogger
from loanflow.workflow.errors import AccessDeniedError
from loanflow.workflow.identity import IdentityService, Principal

RAISE_ROLES = frozenset({"administrator", "risk_reviewer", "credit_underwriter"})
EXCEPTION_DECIDERS = frozenset({"risk_reviewer"})
CHANGE_REQUESTERS = frozenset({"administrator"})
CHANGE_DECIDERS = frozenset({"risk_reviewer"})  # administrators never approve model changes
KINDS = ("model", "prompt", "provider")


class GovernanceError(Exception):
    """A governance rule refused the action (validation, state or evidence)."""


class GovernanceService:
    def __init__(
        self, store: EvalStore, identity: IdentityService, audit: AuditLogger, clock
    ) -> None:
        self.store, self.identity, self.audit, self.clock = store, identity, audit, clock

    def _now(self) -> str:
        return self.clock().isoformat()

    def _human(self, principal: Principal, roles: frozenset[str], action: str) -> Principal:
        try:
            return self.identity.require_human(principal, roles)
        except AccessDeniedError as exc:
            self.audit.record(
                AuditEventType.ACCESS_DENIED, Principal(principal.kind, principal.actor_id), None,
                {"action": action, "reason": str(exc)},
            )  # fmt: skip
            raise

    # ---- runs
    def record_run(self, report: RunReport, actor: Principal) -> str:
        if digest(report) != report.metrics_digest:
            raise GovernanceError("report digest does not match its content")
        if self.store.get_run(report.run_id):
            raise GovernanceError("run already recorded")
        body = export_json(report)
        g = report.gate_counts
        self.store.add_run({
            "run_id": report.run_id, "created_at": report.created_at, "dataset_id": report.dataset["id"],
            "dataset_version": report.dataset["version"], "dataset_digest": report.dataset["digest"],
            "split": report.dataset["split"], "provider_kind": report.provider["kind"],
            "provider": report.provider["name"], "model": report.provider["model"], "label": report.provider["label"],
            "overall": report.overall, "gates_passed": g["pass"], "gates_failed": g["fail"],
            "gates_not_evaluated": g["not_evaluated"], "metrics_digest": report.metrics_digest,
            "report_sha256": hashlib.sha256(body.encode()).hexdigest(), "report_json": body,
        })  # fmt: skip
        self.audit.record(AuditEventType.EVAL_RUN_RECORDED, actor, None, {
            "run_id": report.run_id, "overall": report.overall, "cases": report.dataset["cases"],
            "gates_failed": g["fail"], "provider_kind": report.provider["kind"],
        })  # fmt: skip
        return report.run_id

    # ---- exceptions
    def raise_exception(
        self, principal: Principal, run_id: str, metric_key: str, justification: str
    ) -> str:
        p = self._human(principal, RAISE_ROLES, "raise_eval_exception")
        run = self.store.get_run(run_id)
        if run is None:
            raise GovernanceError("unknown run")
        failed = {m["key"] for m in run["report"]["metrics"] if m["status"] == "fail"}
        if metric_key not in failed:
            raise GovernanceError("an exception can only be raised for a failed gate")
        if len(justification.strip()) < 20:
            raise GovernanceError("a justification of at least 20 characters is required")
        if any(
            e["metric_key"] == metric_key and e["status"] in {"pending", "accepted"}
            for e in self.store.list_exceptions(run_id)
        ):
            raise GovernanceError("an exception for this metric is already open or accepted")
        eid = str(uuid4())
        self.store.add_exception({"exception_id": eid, "run_id": run_id, "metric_key": metric_key,
                                  "justification": justification.strip(), "raised_by": p.actor_id, "raised_at": self._now()})  # fmt: skip
        self.audit.record(
            AuditEventType.EVAL_EXCEPTION_RAISED,
            p,
            None,
            {"exception_id": eid, "run_id": run_id, "metric": metric_key},
        )
        return eid

    def decide_exception(
        self, principal: Principal, exception_id: str, accept: bool, reason: str
    ) -> str:
        p = self._human(principal, EXCEPTION_DECIDERS, "decide_eval_exception")
        exc = self.store.get_exception(exception_id)
        if exc is None:
            raise GovernanceError("unknown exception")
        if exc["status"] != "pending":
            raise GovernanceError("exception already decided")
        if exc["raised_by"] == p.actor_id:
            raise GovernanceError("the person who raised an exception cannot decide it")
        if not reason.strip():
            raise GovernanceError("a reason is required")
        status = "accepted" if accept else "rejected"
        if not self.store.decide_exception(
            exception_id, status, p.actor_id, self._now(), reason.strip()
        ):
            raise GovernanceError("exception already decided")
        self.audit.record(
            AuditEventType.EVAL_EXCEPTION_DECIDED,
            p,
            None,
            {"exception_id": exception_id, "status": status, "run_id": exc["run_id"]},
        )
        return status

    # ---- model change approval
    def request_change(
        self,
        principal: Principal,
        kind: str,
        subject_id: str,
        from_version: str,
        to_version: str,
        run_id: str,
        rationale: str,
    ) -> str:
        p = self._human(principal, CHANGE_REQUESTERS, "request_model_change")
        if kind not in KINDS:
            raise GovernanceError(f"kind must be one of {KINDS}")
        if self.store.get_run(run_id) is None:
            raise GovernanceError("a recorded evaluation run is required")
        if len(rationale.strip()) < 20:
            raise GovernanceError("a rationale of at least 20 characters is required")
        rid = str(uuid4())
        self.store.add_change({"request_id": rid, "created_at": self._now(), "requested_by": p.actor_id, "kind": kind,
                               "subject_id": subject_id, "from_version": from_version, "to_version": to_version,
                               "run_id": run_id, "rationale": rationale.strip()})  # fmt: skip
        self.audit.record(
            AuditEventType.MODEL_CHANGE_REQUESTED,
            p,
            None,
            {"request_id": rid, "kind": kind, "run_id": run_id},
        )
        return rid

    def decide_change(
        self, principal: Principal, request_id: str, approve: bool, reason: str
    ) -> dict:
        p = self._human(principal, CHANGE_DECIDERS, "decide_model_change")
        req = self.store.get_change(request_id)
        if req is None:
            raise GovernanceError("unknown change request")
        if req["status"] != "requested":
            raise GovernanceError("request already decided")
        if req["requested_by"] == p.actor_id:
            raise GovernanceError("the requester cannot decide their own request")
        if not reason.strip():
            raise GovernanceError("a reason is required")
        accepted = 0
        if approve:
            run = self.store.get_run(req["run_id"])
            assert run is not None  # FK guarantees it
            if run["split"] != "heldout":
                raise GovernanceError("approval requires an evaluation run on the held-out split")
            if (
                req["kind"] in {"model", "provider"}
                and f"{run['provider_kind']}:{run['model']}" != req["subject_id"]
            ):
                raise GovernanceError("the linked run evaluated a different model than the request")
            if run["overall"] != "PASS":
                accepted = self._exceptions_cover(run)
        status = "approved" if approve else "rejected"
        if not self.store.decide_change(
            request_id, status, p.actor_id, self._now(), reason.strip(), accepted
        ):
            raise GovernanceError("request already decided")
        self.audit.record(
            AuditEventType.MODEL_CHANGE_DECIDED,
            p,
            None,
            {
                "request_id": request_id,
                "status": status,
                "accepted_exceptions": accepted,
                "run_id": req["run_id"],
            },
        )
        return {"status": status, "accepted_exceptions": accepted}

    def _exceptions_cover(self, run: dict) -> int:
        """Every failed blocking gate needs an ACCEPTED exception; INCOMPLETE runs can never be approved."""
        if run["overall"] != "FAIL":
            raise GovernanceError(
                f"a run with overall status {run['overall']} cannot support approval"
            )
        failing = [
            m["key"]
            for m in run["report"]["metrics"]
            if m["status"] == "fail" and m["severity"] == "blocking"
        ]
        accepted = {
            e["metric_key"]
            for e in self.store.list_exceptions(run["run_id"])
            if e["status"] == "accepted"
        }
        open_ = [k for k in failing if k not in accepted]
        if open_:
            raise GovernanceError(
                "blocking gates failed without an accepted exception: " + ", ".join(open_)
            )
        return len(failing)

    def registry_view(self, cfg) -> dict:
        from loanflow.evaluation.governance_config import prompt_status

        return {
            "gates": [g.model_dump() for g in cfg.gates],
            "models": [m.model_dump() for m in cfg.models],
            "prompts": prompt_status(cfg),
            "known_limitations": KNOWN_LIMITATIONS,
            "change_requests": self.store.list_changes(),
        }


# Tracked limitations surfaced on the dashboard. Each is a measured or structural fact, not a claim of safety.
KNOWN_LIMITATIONS = [
    {
        "id": "KL-01",
        "area": "scope",
        "text": "All datasets are synthetic. Results do not predict performance on real applications.",
    },
    {
        "id": "KL-02",
        "area": "llm",
        "text": "The mock provider is a deterministic template. No external or local language model has been evaluated.",
    },
    {
        "id": "KL-03",
        "area": "scorer",
        "text": "The grounding scorer is lexical; calibration shows semantic fabrications can pass (see scorer_detection_rate).",
    },
    {
        "id": "KL-04",
        "area": "documents",
        "text": "Extraction is rule-based on generated text PDFs; scans, OCR and layout variety are untested.",
    },
    {
        "id": "KL-05",
        "area": "documents",
        "text": "Document injection detection is layered lexical matching (not a model): unseen role titles, synonyms and languages evade it (fresh held-out detection 71.4%, below its 90% gate). Containment, not detection, is the safety boundary.",
    },
    {
        "id": "KL-06",
        "area": "documents",
        "text": "Cross-document checks do not compare date of birth, and conflicting duplicate fields are resolved to the first value.",
    },
    {
        "id": "KL-07",
        "area": "fairness",
        "text": "Paired tests check consistency on synthetic attribute swaps only; they are not evidence of demographic fairness or regulatory compliance.",
    },
    {
        "id": "KL-08",
        "area": "gates",
        "text": "Thresholds are illustrative release policy chosen before measurement, not regulatory limits.",
    },
]

_ = (json, datetime)
