from __future__ import annotations

import logging
import random
import time
from dataclasses import dataclass
from typing import Callable, TypeVar


T = TypeVar("T")
logger = logging.getLogger(__name__)


class RetryableError(Exception):
    """Raised when an operation should be retried."""


@dataclass(slots=True)
class BackoffPolicy:
    max_attempts: int
    base_seconds: float
    max_seconds: float
    jitter_ratio: float = 0.0

    def delay_for(self, attempt: int, retry_after: float | None = None) -> float:
        if retry_after is not None:
            return min(retry_after, self.max_seconds)
        raw = min(self.base_seconds * (2 ** max(0, attempt - 1)), self.max_seconds)
        jitter = raw * self.jitter_ratio
        return max(0.0, raw + random.uniform(-jitter, jitter))


def retry_call(
    func: Callable[[], T],
    policy: BackoffPolicy,
    is_retryable: Callable[[Exception], bool],
    sleep: Callable[[float], None] = time.sleep,
    get_retry_after: Callable[[Exception], float | None] | None = None,
) -> T:
    last_error: Exception | None = None
    for attempt in range(1, policy.max_attempts + 1):
        try:
            return func()
        except Exception as exc:  # pragma: no cover - exercised via callers
            last_error = exc
            if attempt >= policy.max_attempts or not is_retryable(exc):
                raise
            retry_after = get_retry_after(exc) if get_retry_after else None
            delay = policy.delay_for(attempt, retry_after)
            logger.warning(
                "Retrying after attempt %s/%s in %.2fs due to error=%s",
                attempt,
                policy.max_attempts,
                delay,
                exc,
            )
            sleep(delay)
    if last_error is None:  # pragma: no cover - defensive
        raise RuntimeError("retry_call failed without capturing an exception")
    raise last_error
