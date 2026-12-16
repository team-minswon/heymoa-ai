"""프로젝트 대비 모으기 관측입니다. 결과는 지표로 세고 쌍의 수는 로그에만 남깁니다."""

import logging

import pytest
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import Histogram, InMemoryMetricReader, NumberDataPoint, Sum

from heymoa.application.dto.meeting_analysis.report import TargetCollectionReportDto
from heymoa.infrastructure.observability.analysis.project_candidates import (
    ProjectCandidatesObserver,
)


def _drawn(report: TargetCollectionReportDto) -> dict[str, tuple[dict[str, object], float]]:
    reader = InMemoryMetricReader()
    provider = MeterProvider(metric_readers=[reader])
    try:
        ProjectCandidatesObserver(provider.get_meter("test")).report_collection(report)
        data = reader.get_metrics_data()
        return {
            metric.name: (
                dict(point.attributes or {}),
                point.value if isinstance(point, NumberDataPoint) else point.sum,
            )
            for resource in (data.resource_metrics if data else ())
            for scope in resource.scope_metrics
            for metric in scope.metrics
            if isinstance(metric.data, (Sum, Histogram))
            for point in metric.data.data_points
        }
    finally:
        provider.shutdown()


def test_성공한_모으기는_결과만_지표로_셉니다() -> None:
    report = TargetCollectionReportDto(
        3, elapsed_ms=250.0, measured=12, eligible=5, sources=2, candidates=4, targets=6
    )
    attributes = {"outcome": "success", "error_type": "none"}
    assert _drawn(report) == {"heymoa.project_candidates.collect": (attributes, 1)}


def test_실패한_모으기는_오류_유형을_라벨로_셉니다() -> None:
    report = TargetCollectionReportDto(3, 40.0, outcome="failure", error_type="UNAVAILABLE")
    attributes = {"outcome": "failure", "error_type": "UNAVAILABLE"}
    assert _drawn(report) == {"heymoa.project_candidates.collect": (attributes, 1)}


def test_쌍의_수는_로그_한_줄에_남깁니다(caplog: pytest.LogCaptureFixture) -> None:
    report = TargetCollectionReportDto(
        3, elapsed_ms=250.0, measured=12, eligible=5, sources=2, candidates=4, targets=6
    )
    with caplog.at_level(logging.INFO):
        _drawn(report)
    assert "proposals=3 measured=12 eligible=5 sources=2 candidates=4 targets=6" in caplog.text
