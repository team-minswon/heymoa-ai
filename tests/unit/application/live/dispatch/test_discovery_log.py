"""목록 실패 로그를 어떻게 접는가. 1초 루프라 접지 않으면 서버의 짧은 장애 두 시간이 수백 줄입니다."""

import logging

import pytest

from heymoa.application.interfaces.live.errors import LiveRetryableError
from heymoa.application.services.live_dispatch.live_dispatch_service import _FoldedLog

MESSAGE = "실시간 discovery 실패를 격리했습니다"


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def _flap(log: _FoldedLog, clock: _Clock, times: int) -> None:
    """실패와 회복이 초마다 번갈아 옵니다. 운영에서 두 시간 동안 본 모양입니다."""
    for _ in range(times):
        log(MESSAGE, LiveRetryableError("503"))
        clock.now += 1
        log("", None)
        clock.now += 1


def test_실패와_회복이_번갈아도_첫_줄과_60초_승격만_남깁니다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    clock = _Clock()

    with caplog.at_level(logging.INFO):
        _flap(_FoldedLog(clock), clock, 50)

    levels = [record.levelno for record in caplog.records if MESSAGE in record.getMessage()]
    assert levels == [logging.WARNING, logging.ERROR]


def test_조용해지면_회복_줄에_횟수와_지속_시간을_남깁니다(caplog: pytest.LogCaptureFixture) -> None:
    clock = _Clock()
    log = _FoldedLog(clock)
    _flap(log, clock, 3)
    clock.now += 120

    caplog.clear()
    with caplog.at_level(logging.INFO):
        log("", None)

    assert [record.getMessage() for record in caplog.records] == [
        "실시간 discovery 가 회복했습니다: error_type=LiveRetryableError failures=3 seconds=4"
    ]
