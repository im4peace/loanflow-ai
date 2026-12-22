"""Composition root: builds every service from settings. Mock LLM unless explicitly configured."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from loanflow.agents.affordability import IncomeAffordabilityAgent
from loanflow.agents.credit import CreditAssessmentAgent
from loanflow.agents.governance import GovernanceAgent
from loanflow.agents.onboarding import OnboardingAgent
from loanflow.agents.runner import AgentRunner
from loanflow.agents.underwriting import UnderwritingAgent
from loanflow.config import Settings
from loanflow.domain.models import LoanProduct
from loanflow.llm.base import LLMProvider
from loanflow.llm.factory import build_provider
from loanflow.llm.structured import StructuredLLMClient
from loanflow.persistence.container import Repositories
from loanflow.policy.config import PolicyConfig
from loanflow.timeutil import now_dubai
from loanflow.workflow.approval import ApprovalService
from loanflow.workflow.audit import AuditLogger
from loanflow.workflow.case_service import CaseService
from loanflow.workflow.checkpoint import CheckpointStore
from loanflow.workflow.identity import IdentityService
from loanflow.workflow.lifecycle_service import LifecycleService


@dataclass
class Services:
    repos: Repositories
    settings: Settings
    policy: PolicyConfig
    products: dict[str, LoanProduct]
    identity: IdentityService
    audit: AuditLogger
    lifecycle: LifecycleService
    approval: ApprovalService
    cases: CaseService
    checkpoints: CheckpointStore
    runner: AgentRunner
    llm: StructuredLLMClient
    onboarding: OnboardingAgent
    credit: CreditAssessmentAgent
    affordability: IncomeAffordabilityAgent
    underwriting: UnderwritingAgent
    governance: GovernanceAgent
    clock: Callable[[], datetime]


def build_services(
    policy: PolicyConfig,
    products: dict[str, LoanProduct],
    *,
    settings: Settings | None = None,
    repos: Repositories | None = None,
    provider: LLMProvider | None = None,
    identity: IdentityService | None = None,
    clock: Callable[[], datetime] = now_dubai,
) -> Services:
    settings = settings or Settings()
    repos = repos or Repositories.sqlite()
    provider = provider or build_provider(settings)
    identity = identity or IdentityService()
    audit = AuditLogger(repos.audit, clock)
    lifecycle = LifecycleService(repos, identity, audit)
    llm = StructuredLLMClient(provider, max_retries=settings.llm_max_retries)
    return Services(
        repos=repos,
        settings=settings,
        policy=policy,
        products=products,
        identity=identity,
        audit=audit,
        lifecycle=lifecycle,
        approval=ApprovalService(repos, identity, lifecycle, audit, clock),
        cases=CaseService(repos, lifecycle, audit),
        checkpoints=CheckpointStore(repos),
        runner=AgentRunner(repos, audit, clock),
        llm=llm,
        onboarding=OnboardingAgent(),
        credit=CreditAssessmentAgent(llm),
        affordability=IncomeAffordabilityAgent(),
        underwriting=UnderwritingAgent(llm),
        governance=GovernanceAgent(),
        clock=clock,
    )
