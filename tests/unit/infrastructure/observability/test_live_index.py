"""색인 작업 관측 — 관측이 실패해도 작업을 멈추지 않습니다."""

from typing import Any, cast

from opentelemetry.metrics import Meter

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
