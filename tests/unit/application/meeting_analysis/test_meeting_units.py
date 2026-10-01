"""단위 병렬 실행기의 규칙입니다. 단위 하나의 실패는 그 단위의 대체 값으로 멈추고, 취소는 그대로 올라갑니다."""

from collections.abc import Awaitable, Callable

import anyio
import pytest

from heymoa.application.policies.meeting_analysis import MeetingInputTooLargeError
from heymoa.application.services.meeting_units import (
    ReferenceRangeError,
    Unit,
    UnitFailure,
    run_units,
)


def returning(value: str, seconds: float = 0) -> Callable[[], Awaitable[str]]:
    async def run() -> str:
        await anyio.sleep(seconds)
        return value

    return run


def raising(error: Exception) -> Callable[[], Awaitable[str]]:
    async def run() -> str:
        raise error

    return run


def unit(run: Callable[[], Awaitable[str]]) -> Unit[str]:
    return Unit(run, lambda: "대체")


async def test_동시_실행_상한을_넘지_않는다() -> None:
    running = 0
    peak = 0

    async def run() -> str:
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await anyio.sleep(0.01)
        running -= 1
        return "해석"

    await run_units([unit(run) for _ in range(5)], max_concurrency=2, timeout_seconds=1)

    assert peak == 2


async def test_자리를_기다린_시간은_단위_시간에_들지_않는다() -> None:
    units = [unit(returning("해석", 0.05)) for _ in range(2)]

    outcomes = await run_units(units, max_concurrency=1, timeout_seconds=0.08)

    assert [o.failure for o in outcomes] == [None, None]


async def test_시간을_넘긴_단위는_대체_값과_시간_초과_사유를_남긴다() -> None:
    (outcome,) = await run_units(
        [unit(returning("해석", 1))], max_concurrency=1, timeout_seconds=0.01
    )

    assert (outcome.value, outcome.failure) == ("대체", UnitFailure.TIMEOUT)


@pytest.mark.parametrize(
    ("error", "failure"),
    [
        (ValueError("스키마 위반"), UnitFailure.INVALID_OUTPUT),
        (ReferenceRangeError("범위 밖 번호"), UnitFailure.REFERENCE_OUT_OF_RANGE),
        (MeetingInputTooLargeError(), UnitFailure.INPUT_TOO_LARGE),
        (RuntimeError("연결 실패"), UnitFailure.FAILED),
    ],
)
async def test_실패한_단위는_대체_값과_사유를_남긴다(
    error: Exception, failure: UnitFailure
) -> None:
    (outcome,) = await run_units([unit(raising(error))], max_concurrency=1, timeout_seconds=1)

    assert (outcome.value, outcome.failure, outcome.error) == ("대체", failure, error)


async def test_한_단위의_실패가_다른_단위를_막지_않는다() -> None:
    units = [unit(raising(RuntimeError())), unit(returning("해석"))]

    outcomes = await run_units(units, max_concurrency=2, timeout_seconds=1)

    assert [(o.value, o.failure) for o in outcomes] == [
        ("대체", UnitFailure.FAILED),
        ("해석", None),
    ]


async def test_결과는_끝난_순서가_아니라_단위_순서다() -> None:
    units = [unit(returning("느림", 0.03)), unit(returning("빠름"))]

    outcomes = await run_units(units, max_concurrency=2, timeout_seconds=1)

    assert [o.value for o in outcomes] == ["느림", "빠름"]


async def test_바깥_취소는_대체_값으로_삼키지_않는다() -> None:
    fallbacks: list[str] = []

    def fallback() -> str:
        fallbacks.append("대체")
        return "대체"

    with anyio.move_on_after(0.01):
        await run_units(
            [Unit(returning("해석", 1), fallback)], max_concurrency=1, timeout_seconds=10
        )

    assert fallbacks == []


async def test_단위가_없으면_결과도_없다() -> None:
    assert await run_units([], max_concurrency=1, timeout_seconds=1) == ()
