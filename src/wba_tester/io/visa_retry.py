"""Retry helpers for transient VISA I/O failures."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import TypeVar

T = TypeVar("T")


def retry_operation(
    operation: Callable[[], T],
    *,
    operation_name: str,
    exceptions: tuple[type[BaseException], ...],
    attempts: int = 3,
    initial_delay_s: float = 0.05,
    backoff: float = 2.0,
    logger: logging.Logger | None = None,
) -> T:
    """Run an operation with bounded retry/backoff for known transient exceptions."""
    if attempts < 1:
        raise ValueError("attempts must be >= 1")
    if initial_delay_s < 0:
        raise ValueError("initial_delay_s must be >= 0")
    if backoff < 1:
        raise ValueError("backoff must be >= 1")

    delay_s = initial_delay_s
    for attempt in range(1, attempts + 1):
        try:
            return operation()
        except exceptions as exc:
            if attempt == attempts:
                raise
            if logger is not None:
                logger.warning(
                    "%s failed (%s). Retrying in %.3f s [%d/%d]",
                    operation_name,
                    exc,
                    delay_s,
                    attempt,
                    attempts,
                )
            time.sleep(delay_s)
            delay_s *= backoff

    raise RuntimeError("unreachable retry state")
