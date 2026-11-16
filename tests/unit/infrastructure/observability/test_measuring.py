"""호출 하나를 재는 공통 규칙입니다."""

import asyncio

import pytest

from heymoa.infrastructure.observability.measuring import Measurement, measure


class _Seen:
    def __init__(self) -> None:
        self.measured: list[Measurement[str]] = []

    def record(self, seen: Measurement[str]) -> None:
        self.measured.append(seen)


async def _value() -> str:
    return "ok"


async def _raises() -> str:
    raise ValueError("실패")


async def test_성공은_결과와_함께_success_로_남습니다() -> None:
    seen = _Seen()

    assert await measure(_value(), seen.record) == "ok"
    assert (seen.measured[0].outcome, seen.measured[0].result) == ("success", "ok")


async def test_실패는_예외를_그대로_올리고_failure_로_남습니다() -> None:
    seen = _Seen()

    with pytest.raises(ValueError):
        await measure(_raises(), seen.record)

    assert (seen.measured[0].outcome, type(seen.measured[0].error)) == ("failure", ValueError)


async def test_취소된_호출은_cancelled_로_남습니다() -> None:
    """실패를 잡아서 내리는 쪽으로 쓰면 `CancelledError` 가 빠져나가 성공으로 집계됩니다."""
    seen = _Seen()
    task = asyncio.create_task(measure(asyncio.sleep(10, "never"), seen.record))
    await asyncio.sleep(0)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert seen.measured[0].outcome == "cancelled"


async def test_기록이_실패해도_호출_결과는_그대로입니다() -> None:
    def broken(_: Measurement[str]) -> None:
        raise RuntimeError("지표 실패")

    assert await measure(_value(), broken) == "ok"
