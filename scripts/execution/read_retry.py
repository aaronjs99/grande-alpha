"""Bounded retries for idempotent broker reads; never use for order submissions."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import TypeVar

from grande_alpha.broker.base import BrokerReadUnavailable

T = TypeVar("T")


def is_transient_read_error(exc: BaseException) -> bool:
    """Whether a failed read may succeed later. The type decides, never text that an order could share."""
    return isinstance(exc, (OSError, BrokerReadUnavailable))  # Includes connection errors and timeouts.


async def read_with_backoff(operation: Callable[[], Awaitable[T]], *, attempts: int = 3) -> T:
    if type(attempts) is not int or not 1 <= attempts <= 5:
        raise ValueError("Read attempts must be between one and five")
    for index in range(attempts):
        try:
            return await operation()
        except Exception as exc:
            if not is_transient_read_error(exc) or index == attempts - 1:
                raise
            await asyncio.sleep(.25 * 2 ** index)
    raise AssertionError("Read retry loop exhausted without a result")
