"""색인 작업 관측 — 관측이 실패해도 작업을 멈추지 않습니다."""

import logging
from typing import Any, cast

from opentelemetry.metrics import Meter, NoOpMeter

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.services.live_dispatch.live_index_service import IndexTickReport
from heymoa.infrastructure.observability.live_index import LiveIndexObserver


class _BrokenCounter:
    def add(self, *args: Any, **kwargs: Any) -> None:
        raise RuntimeError("exporter")

    def record(self, *args: Any, **kwargs: Any) -> None:
        raise RuntimeError("exporter")


class _BrokenMeter:
    def create_counter(self, *args: Any, **kwargs: Any) -> _BrokenCounter:
        return _BrokenCounter()

    def create_histogram(self, *args: Any, **kwargs: Any) -> _BrokenCounter:
        return _BrokenCounter()


def test_주기_실패를_알리다_관측이_실패해도_예외를_올리지_않습니다() -> None:
    """올리면 워커 task 가 끝나 그 뒤 모든 회의의 색인이 멈춥니다."""
    observer = LiveIndexObserver(cast(Meter, _BrokenMeter()))

    observer.report_failure(RuntimeError("tick"))


def test_지운_노트는_INFO로_남고_WARNING이_아닙니다(caplog: Any) -> None:
    """server 가 지운 노트라 경보가 아닙니다 (APP-711)."""
    observer = LiveIndexObserver(NoOpMeter("test"))

    with caplog.at_level(logging.DEBUG, logger="heymoa.infrastructure.observability.live_index"):
        observer.report_tick(IndexTickReport(deleted_notes=(parse_tsid("0K9GVJT2C4Q2A"),)))

    assert [record.levelno for record in caplog.records] == [logging.INFO]
