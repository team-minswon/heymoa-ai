"""호출 하나를 재고 성공·실패·취소를 가립니다."""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal

from heymoa.application.services.failure_sites import failure_where

__all__ = ["Measurement", "Outcome", "measure"]

logger = logging.getLogger(__name__)

type Outcome = Literal["success", "failure", "cancelled"]


@dataclass(frozen=True, slots=True)
class Measurement[T]:
    outcome: Outcome
    result: T | None
    error: BaseException | None
    elapsed_ms: float


async def measure[T](
    call: Awaitable[T],
    record: Callable[[Measurement[T]], None],
    *,
    monotonic: Callable[[], float] = time.perf_counter,
) -> T:
    """`call` 을 기다리고 잰 결과를 `record` 에 넘깁니다.

    Args:
        call: 잴 호출입니다.
        record: 잰 결과를 받습니다. 여기서 난 오류는 삼킵니다.
        monotonic: 시계입니다.

    Returns:
        `call` 의 결과입니다. `call` 이 던진 예외는 그대로 다시 던집니다.
    """
    started = monotonic()
    outcome: Outcome = "failure"
    result: T | None = None
    error: BaseException | None = None
    try:
        result = await call
    except asyncio.CancelledError as cancelled:
        outcome, error = "cancelled", cancelled
        raise
    except Exception as failed:
        error = failed
        raise
    else:
        outcome = "success"
        return result
    finally:
        elapsed_ms = max(0.0, (monotonic() - started) * 1000)
        try:
            record(Measurement(outcome, result, error, elapsed_ms))
        except Exception as broken:  # noqa: BLE001
            logger.debug(
                "관측을 남기지 못했습니다: error_type=%s %s",
                type(broken).__name__,
                failure_where(broken),
            )
