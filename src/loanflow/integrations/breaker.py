"""Small thread-safe circuit breaker (closed -> open -> half-open -> closed).

State is per process and in memory: it is NOT shared across workers. Documented limitation.
"""

import threading
import time
from collections.abc import Callable

from loanflow.integrations.errors import CircuitOpenError


class CircuitBreaker:
    def __init__(
        self,
        failure_threshold: int = 3,
        reset_after_s: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if failure_threshold < 1 or reset_after_s <= 0:
            raise ValueError("failure_threshold >= 1 and reset_after_s > 0 required")
        self.failure_threshold, self.reset_after_s, self._clock = (
            failure_threshold,
            reset_after_s,
            clock,
        )
        self._failures = 0
        self._opened_at: float | None = None
        self._trial_in_flight = False
        self._lock = threading.Lock()

    @property
    def state(self) -> str:
        with self._lock:
            if self._opened_at is None:
                return "closed"
            if self._clock() - self._opened_at >= self.reset_after_s:
                return "half_open"
            return "open"

    def before_call(self) -> None:
        with self._lock:
            if self._opened_at is None:
                return
            if self._clock() - self._opened_at < self.reset_after_s:
                raise CircuitOpenError("circuit open: calls suspended after repeated failures")
            if self._trial_in_flight:
                raise CircuitOpenError("circuit half-open: a trial call is already in flight")
            self._trial_in_flight = True

    def record_success(self) -> None:
        with self._lock:
            self._failures, self._opened_at, self._trial_in_flight = 0, None, False

    def record_failure(self) -> None:
        with self._lock:
            self._trial_in_flight = False
            self._failures += 1
            if self._opened_at is not None or self._failures >= self.failure_threshold:
                self._opened_at = self._clock()
