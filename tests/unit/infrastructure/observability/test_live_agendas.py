"""회의 중 안건 확정 주기 실패 로그는 종류가 바뀔 때만 냅니다."""

import logging

import pytest

from heymoa.application.services.agendas.live_settle_service import AgendaTickReport
from heymoa.infrastructure.observability.live_agendas import LiveAgendasObserver


def _warnings(caplog: pytest.LogCaptureFixture) -> int:
    return sum(r.levelno == logging.WARNING for r in caplog.records)


def test_같은_주기_실패는_한_번만_남깁니다(caplog: pytest.LogCaptureFixture) -> None:
    observer = LiveAgendasObserver()
    for _ in range(3):
        observer.report_failure(ConnectionError("db"), 10)
    assert _warnings(caplog) == 1


def test_주기가_회복된_뒤_같은_실패는_다시_남깁니다(caplog: pytest.LogCaptureFixture) -> None:
    observer = LiveAgendasObserver()
    observer.report_failure(ConnectionError("db"), 10)
    observer.report_tick(AgendaTickReport(0, 0, (), 1))
    observer.report_failure(ConnectionError("db"), 10)
    assert _warnings(caplog) == 2
