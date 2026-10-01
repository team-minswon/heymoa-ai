"""안건 요약의 모델 호출 단위를 동시 실행 상한 안에서 병렬로 돌립니다.

단위 하나가 시간을 넘기거나 실패해도 나머지는 계속 돕니다. 실패한 단위는 호출자가 준 대체 값으로
채우고 원인을 결과에 남겨, 대체 값이 성공처럼 세지지 않게 합니다. 관측은 결과를 받은 호출자가 합니다.
"""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum

import anyio

from heymoa.application.policies.meeting_analysis import MeetingInputTooLargeError
from heymoa.application.services.task_groups import unwrap_error

__all__ = ["ReferenceRangeError", "Unit", "UnitFailure", "UnitOutcome", "run_units"]


class ReferenceRangeError(ValueError):
    """모델 출력이 그 호출 입력에 없는 명제 번호를 가리킵니다."""


# 아래 세 타입은 `run_units` 의 입출력 모양이라 함께 둡니다.
class UnitFailure(StrEnum):
    """단위가 대체 값으로 채워진 사유입니다. 회의 영역 실패에 있는 어휘는 그대로 씁니다."""

    TIMEOUT = "GENERATION_TIMEOUT"
    INPUT_TOO_LARGE = "INPUT_TOO_LARGE"
    INVALID_OUTPUT = "INVALID_OUTPUT"
    """구조화 출력이 스키마를 어겼거나 읽히지 않았습니다."""
    REFERENCE_OUT_OF_RANGE = "REFERENCE_OUT_OF_RANGE"
    FAILED = "GENERATION_FAILED"


@dataclass(frozen=True, slots=True)
class Unit[T]:
    run: Callable[[], Awaitable[T]]
    fallback: Callable[[], T]
    """모델 없이 결과를 채우는 결정적 대체입니다. 여기서 난 예외는 버그라 격리하지 않습니다."""


@dataclass(frozen=True, slots=True)
class UnitOutcome[T]:
    value: T
    error: Exception | None
    """첫 시도가 성공했으면 None 입니다. 있으면 `value` 는 대체 값입니다."""

    @property
    def failure(self) -> UnitFailure | None:
        if self.error is None:
            return None
        if isinstance(self.error, TimeoutError):
            return UnitFailure.TIMEOUT
        if isinstance(self.error, MeetingInputTooLargeError):
            return UnitFailure.INPUT_TOO_LARGE
        if isinstance(self.error, ReferenceRangeError):
            return UnitFailure.REFERENCE_OUT_OF_RANGE
        if isinstance(self.error, ValueError):
            return UnitFailure.INVALID_OUTPUT
        return UnitFailure.FAILED


async def run_units[T](
    units: Sequence[Unit[T]], *, max_concurrency: int, timeout_seconds: float
) -> tuple[UnitOutcome[T], ...]:
    """단위를 병렬로 돌려 단위 순서대로 결과를 돌려줍니다.

    단위 시간은 자리를 얻은 뒤부터 잽니다. 바깥 취소는 대체 값으로 삼키지 않고 그대로 올립니다.
    """
    limiter = anyio.CapacityLimiter(max_concurrency)
    outcomes: dict[int, UnitOutcome[T]] = {}

    async def run_one(index: int, unit: Unit[T]) -> None:
        async with limiter:
            outcomes[index] = await _attempt(unit, timeout_seconds)

    try:
        async with anyio.create_task_group() as group:
            for index, unit in enumerate(units):
                group.start_soon(run_one, index, unit)
    except BaseExceptionGroup as group_error:
        raise unwrap_error(group_error) from None
    return tuple(outcomes[index] for index in range(len(units)))


async def _attempt[T](unit: Unit[T], timeout_seconds: float) -> UnitOutcome[T]:
    try:
        with anyio.fail_after(timeout_seconds):
            return UnitOutcome(await unit.run(), None)
    except Exception as error:  # noqa: BLE001 — 단위 하나의 실패는 대체 값으로 멈추고 나머지는 계속 돕니다.
        return UnitOutcome(unit.fallback(), error)
