"""호출 하나를 재는 공통 규칙입니다. 성공·실패·취소를 같은 방식으로 가릅니다."""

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
    """`call` 을 기다리고 결과를 `record` 에 넘깁니다. 기록이 실패해도 호출 결과는 그대로 돌려줍니다.

    성공했을 때만 `success` 로 올립니다. 실패를 잡아서 내리는 쪽으로 쓰면 `Exception` 이 아닌
    `CancelledError` 가 빠져나가 취소된 호출이 성공으로 집계됩니다.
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
