"""Reusable adapter framework: typed contracts, timeout, bounded retries, circuit breaker,
response validation. Adapters are PURE (no database); persistence and audit live in the gateway."""

import hashlib
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import datetime
from typing import Any, ClassVar, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from loanflow.domain.fingerprint import canonical_json
from loanflow.integrations.breaker import CircuitBreaker
from loanflow.integrations.errors import (
    CircuitOpenError,
    IntegrationConfigError,
    IntegrationError,
    IntegrationInvalidResponseError,
    IntegrationTimeoutError,
)
from loanflow.timeutil import now_dubai

SIMULATION_LABEL = "SIMULATED - not a live service"


class IntegrationRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    correlation_id: str = Field(min_length=1, max_length=64)
    applicant_ref: str = Field(pattern=r"^SYN-\d{6}$")  # synthetic subject reference only

    def idempotency_material(self) -> dict[str, Any]:
        """Everything that defines 'the same request' (correlation id is deliberately excluded)."""
        return self.model_dump(mode="json", exclude={"correlation_id"})


class IntegrationResponse(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


Req = TypeVar("Req", bound=IntegrationRequest)
Resp = TypeVar("Resp", bound=IntegrationResponse)


class SimulationConfig(BaseModel):
    """Which synthetic scenario an adapter plays. ``overrides`` is keyed by applicant_ref."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    default: str | None = None
    overrides: dict[str, str] = Field(default_factory=dict)


class Invocation(BaseModel):
    """Outcome of one adapter invocation, including all retries."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    adapter: str
    correlation_id: str
    response: IntegrationResponse | None
    error_class: str | None = None
    retryable: bool = False
    attempts: int = 0
    latency_ms: int = 0
    started_at: datetime
    finished_at: datetime
    scenario: str = ""

    @property
    def ok(self) -> bool:
        return self.response is not None


def request_hash(request: IntegrationRequest) -> str:
    return hashlib.sha256(canonical_json(request.idempotency_material()).encode()).hexdigest()


class Adapter(ABC, Generic[Req, Resp]):
    name: ClassVar[str]
    request_model: ClassVar[type[IntegrationRequest]]
    response_model: ClassVar[type[IntegrationResponse]]
    scenarios: ClassVar[frozenset[str]]
    default_scenario: ClassVar[str]
    audit_fields: ClassVar[tuple[str, ...]] = ()  # allow-list of NON-sensitive response fields
    simulated: ClassVar[bool] = True

    def __init__(
        self,
        config: SimulationConfig | None = None,
        *,
        timeout_s: float = 1.0,
        max_retries: int = 2,
        backoff_s: float = 0.0,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], datetime] = now_dubai,
        breaker: CircuitBreaker | None = None,
    ) -> None:
        self.config = config or SimulationConfig()
        for s in [self.default_scenario, *self.config.overrides.values(), self.config.default]:
            if s is not None and s not in self.scenarios:
                raise IntegrationConfigError(f"{self.name}: unknown scenario {s!r}")
        if timeout_s <= 0 or max_retries < 0:
            raise IntegrationConfigError("timeout_s must be > 0 and max_retries >= 0")
        self.timeout_s, self.max_retries, self.backoff_s = timeout_s, max_retries, backoff_s
        self._sleep, self.clock = sleep, clock
        self.breaker = breaker or CircuitBreaker()

    def scenario_for(self, applicant_ref: str) -> str:
        return (
            self.config.overrides.get(applicant_ref) or self.config.default or self.default_scenario
        )

    @abstractmethod
    def _simulate(self, request: Req, scenario: str) -> dict[str, Any]:
        """Return the raw wire payload for the scenario, or raise an IntegrationError/sleep."""

    def invoke(self, request: Req) -> Invocation:
        started, t0 = self.clock(), time.perf_counter()
        scenario = self.scenario_for(request.applicant_ref)
        response: IntegrationResponse | None = None
        error: IntegrationError | None = None
        attempts = 0
        try:
            self.breaker.before_call()
        except CircuitOpenError as exc:
            error = exc
        else:
            for attempt in range(1, self.max_retries + 2):
                attempts = attempt
                try:
                    response, error = self._attempt(request, scenario), None
                    break
                except IntegrationError as exc:
                    error = exc
                    if not exc.retryable:
                        break
                    if attempt <= self.max_retries and self.backoff_s:
                        self._sleep(self.backoff_s * attempt)
            self.breaker.record_success() if response else self.breaker.record_failure()
        return Invocation(
            adapter=self.name,
            correlation_id=request.correlation_id,
            response=response,
            error_class=type(error).__name__ if error else None,
            retryable=bool(error and error.retryable),
            attempts=attempts,
            latency_ms=int((time.perf_counter() - t0) * 1000),
            started_at=started,
            finished_at=self.clock(),
            scenario=scenario,
        )

    def _attempt(self, request: Req, scenario: str) -> IntegrationResponse:
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"sim-{self.name}")
        try:
            raw = pool.submit(self._simulate, request, scenario).result(timeout=self.timeout_s)
        except FutureTimeout as exc:
            raise IntegrationTimeoutError(f"{self.name} timed out after {self.timeout_s}s") from exc
        finally:
            pool.shutdown(wait=False, cancel_futures=True)  # an abandoned worker is harmless: pure
        try:
            return self.response_model.model_validate(raw)
        except ValidationError as exc:
            # never echo the payload: it may contain personal data
            raise IntegrationInvalidResponseError(
                f"{self.name}: response failed validation"
            ) from exc

    def sleep_past_timeout(self) -> None:
        """Helper for TIMEOUT scenarios: outlast the configured timeout."""
        time.sleep(self.timeout_s + 0.05)
