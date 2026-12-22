"""Composition root: builds every service from settings. Mock LLM unless explicitly configured."""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from loanflow.agents.affordability import IncomeAffordabilityAgent
from loanflow.agents.credit import CreditAssessmentAgent
from loanflow.agents.document_intelligence import DocumentIntelligenceAgent
from loanflow.agents.governance import GovernanceAgent
from loanflow.agents.kyc import KYCComplianceAgent
from loanflow.agents.onboarding import OnboardingAgent
from loanflow.agents.runner import AgentRunner
from loanflow.agents.underwriting import UnderwritingAgent
from loanflow.config import Settings
from loanflow.domain.models import LoanProduct
from loanflow.integrations.gateway import IntegrationGateway
from loanflow.integrations.suite import IntegrationSuite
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
from loanflow.workflow.documents import DocumentService
from loanflow.workflow.identity import IdentityService
from loanflow.workflow.lifecycle_service import LifecycleService
from loanflow.workflow.submission import SubmissionService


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
    submissions: SubmissionService
    documents: DocumentService
    document_agent: DocumentIntelligenceAgent = field(default_factory=DocumentIntelligenceAgent)
    kyc: KYCComplianceAgent = field(default_factory=KYCComplianceAgent)
    # None => legacy mode (preloaded credit/income evidence, no verification stages)
    integrations: IntegrationSuite | None = None
    gateway: IntegrationGateway | None = None
    required_documents: tuple[str, ...] = ("salary_certificate", "identity_document")


def build_services(
    policy: PolicyConfig,
    products: dict[str, LoanProduct],
    *,
    settings: Settings | None = None,
    repos: Repositories | None = None,
    provider: LLMProvider | None = None,
    identity: IdentityService | None = None,
    clock: Callable[[], datetime] = now_dubai,
    integrations: IntegrationSuite | None = None,
    required_documents: tuple[str, ...] = ("salary_certificate", "identity_document"),
) -> Services:
    settings = settings or Settings()
    repos = repos or Repositories.sqlite()
    provider = provider or build_provider(settings)
    identity = identity or IdentityService()
    audit = AuditLogger(repos.audit, clock)
    lifecycle = LifecycleService(repos, identity, audit)
    llm = StructuredLLMClient(provider, max_retries=settings.llm_max_retries)
    cases = CaseService(repos, lifecycle, audit)
    return Services(
        repos=repos,
        settings=settings,
        policy=policy,
        products=products,
        identity=identity,
        audit=audit,
        lifecycle=lifecycle,
        approval=ApprovalService(repos, identity, lifecycle, audit, clock),
        cases=cases,
        checkpoints=CheckpointStore(repos),
        runner=AgentRunner(repos, audit, clock),
        llm=llm,
        onboarding=OnboardingAgent(),
        credit=CreditAssessmentAgent(llm),
        affordability=IncomeAffordabilityAgent(),
        underwriting=UnderwritingAgent(llm),
        governance=GovernanceAgent(),
        clock=clock,
        submissions=SubmissionService(repos, cases, audit),
        documents=DocumentService(repos, lifecycle, audit, clock=clock),
        integrations=integrations,
        gateway=IntegrationGateway(repos, audit, clock) if integrations else None,
        required_documents=required_documents,
    )
