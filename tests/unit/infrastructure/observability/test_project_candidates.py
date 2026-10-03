"""프로젝트 대비 모으기 관측입니다. 보고 값을 지표로 그리고, 실패면 쌍의 수를 분포에 섞지 않습니다."""

from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import Histogram, InMemoryMetricReader, NumberDataPoint, Sum

from heymoa.application.dto.meeting_analysis.report import TargetCollectionReportDto
from heymoa.infrastructure.observability.project_candidates import ProjectCandidatesObserver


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


def test_성공한_모으기의_쌍_수와_다시_모은_횟수를_지표로_그립니다() -> None:
    report = TargetCollectionReportDto(
        3, recollections=1, elapsed_ms=250.0, measured=12, eligible=5, candidates=4, targets=6
    )
    attributes = {"outcome": "success", "error_type": "none"}
    assert _drawn(report) == {
        "heymoa.project_candidates.collect": (attributes, 1),
        "heymoa.project_candidates.recollections": (attributes, 1),
        "heymoa.project_candidates.duration": (attributes, 250.0),
        "heymoa.project_candidates.proposals": (attributes, 3),
        "heymoa.project_candidates.measured": (attributes, 12),
        "heymoa.project_candidates.eligible": (attributes, 5),
        "heymoa.project_candidates.candidates": (attributes, 4),
        "heymoa.project_candidates.targets": (attributes, 6),
    }


def test_실패한_모으기는_오류_유형과_다시_모은_횟수만_그립니다() -> None:
    report = TargetCollectionReportDto(3, 2, 40.0, outcome="failure", error_type="CONFLICT")
    attributes = {"outcome": "failure", "error_type": "CONFLICT"}
    assert _drawn(report) == {
        "heymoa.project_candidates.collect": (attributes, 1),
        "heymoa.project_candidates.recollections": (attributes, 2),
        "heymoa.project_candidates.duration": (attributes, 40.0),
    }
