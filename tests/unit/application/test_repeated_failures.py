"""접힌 격리 로그도 오류가 난 우리 코드 위치를 남기는지 봅니다."""

import logging
import re

import pytest

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.services.repeated_failures import (
    FailureStreaks,
    RepeatedFailureLog,
    Settled,
    level_by_transience,
)


def test_isolated_failure_names_where_it_was_raised(caplog: pytest.LogCaptureFixture) -> None:
    log = RepeatedFailureLog(
        logging.getLogger("test_repeated_failures"),
        "격리했습니다",
        level_of=level_by_transience,
        monotonic=lambda: 0.0,
    )
    try:
        parse_tsid("x")
    except ValueError as error:
        log.record("note", error)

    assert re.search(r"where=tsid\.parse_tsid:\d+>tsid\.validate_tsid_wire:\d+", caplog.text)


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def _streaks(clock: _Clock) -> FailureStreaks:
    return FailureStreaks(level_of=level_by_transience, monotonic=clock)


def test_조용한_시간이_안_지났으면_풀지_않습니다() -> None:
    """실패와 성공이 번갈아 오는 동안은 한 장애입니다."""
    clock = _Clock()
    streaks = _streaks(clock)
    streaks.count_failure("k", TimeoutError())
    clock.now = 10.0

    assert streaks.settle("k", quiet_seconds=60.0) is None


def test_조용해지면_이어진_실패_수와_시간을_돌려주고_풉니다() -> None:
    clock = _Clock()
    streaks = _streaks(clock)
    streaks.count_failure("k", TimeoutError())
    clock.now = 4.0
    streaks.count_failure("k", TimeoutError())
    clock.now = 100.0

    assert streaks.settle("k", quiet_seconds=60.0) == Settled("TimeoutError", 2, 4.0)
