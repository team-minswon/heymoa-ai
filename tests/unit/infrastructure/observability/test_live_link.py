import logging

import pytest

from heymoa.application.services.live_link.link_service import LinkTickReport, ThreadRunReport
from heymoa.infrastructure.observability.live_link import LiveLinkObserver

FAILED = ThreadRunReport("relation", 8, error_type="RelationLedgerError")
OK = ThreadRunReport("relation", 8, applied=True)


def _tick(*runs: ThreadRunReport) -> LinkTickReport:
    return LinkTickReport(due=len(runs), runs=runs, closed=0, failures=(), elapsed_ms=1.0)


def _warnings(caplog: pytest.LogCaptureFixture) -> int:
    return sum(1 for r in caplog.records if "회의 중 연결 실패" in r.getMessage())


def test_같은_thread_실패는_담당_만료를_기다리는_빈_tick_을_지나도_한_번만_남긴다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    observer = LiveLinkObserver()
    with caplog.at_level(logging.WARNING):
        observer.report_tick(_tick(FAILED))
        observer.report_tick(_tick())
        observer.report_tick(_tick(FAILED))
    assert _warnings(caplog) == 1


def test_실패_없이_돈_tick_뒤의_같은_실패는_다시_남긴다(caplog: pytest.LogCaptureFixture) -> None:
    observer = LiveLinkObserver()
    with caplog.at_level(logging.WARNING):
        observer.report_tick(_tick(FAILED))
        observer.report_tick(_tick(OK))
        observer.report_tick(_tick(FAILED))
    assert _warnings(caplog) == 2
