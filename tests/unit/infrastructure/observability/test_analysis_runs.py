"""드문 사건의 계열은 만들 때 0 으로 있어야 첫 사건을 `increase()` 가 놓치지 않습니다."""

from typing import Any

from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import Histogram, InMemoryMetricReader, Sum

from heymoa.infrastructure.observability.analysis_runs import AnalysisRunObserver
from heymoa.infrastructure.observability.meeting_analysis import MeetingAnalysisObserver
from heymoa.infrastructure.observability.project_analysis import ProjectAnalysisObserver

EVENTS = ("takeover_restart", "takeover_interrupt", "busy", "callback_resent", "progress_failed")


class Metrics:
    def __init__(self) -> None:
        self.reader = InMemoryMetricReader()
        self.meter = MeterProvider(metric_readers=[self.reader]).get_meter("test")

    def series(self, name: str) -> dict[tuple[tuple[str, Any], ...], int]:
        data = self.reader.get_metrics_data()
        return {
            tuple(sorted((point.attributes or {}).items())): int(point.value)
            for resource in (data.resource_metrics if data else ())
            for scope in resource.scope_metrics
            for metric in scope.metrics
            if metric.name == name and isinstance(metric.data, Sum)
            for point in metric.data.data_points
        }


def test_관측_클래스를_만들면_사건마다_분석_라벨로_0_입니다() -> None:
    metrics = Metrics()

    AnalysisRunObserver("project", metrics.meter)

    assert metrics.series("heymoa.analysis_run.event") == {
        (("analysis", "project"), ("event", event)): 0 for event in EVENTS
    }


def test_사건을_알리면_그_계열만_1_오릅니다() -> None:
    metrics = Metrics()
    observer = AnalysisRunObserver("meeting", metrics.meter)

    observer.report_event("busy")

    assert (
        metrics.series("heymoa.analysis_run.event")[(("analysis", "meeting"), ("event", "busy"))]
        == 1
    )


def test_회의_종료_정리_결과_네_값이_0_으로_먼저_있습니다() -> None:
    metrics = Metrics()

    MeetingAnalysisObserver(metrics.meter)

    assert metrics.series("heymoa.meeting_analysis.release") == {
        (("outcome", outcome),): 0 for outcome in ("released", "conflict", "failed", "timeout")
    }


def test_프로젝트_종료_정리_성공과_충돌_계열이_0_으로_먼저_있습니다() -> None:
    metrics = Metrics()

    ProjectAnalysisObserver(metrics.meter)

    assert metrics.series("heymoa.project_analysis.stage") == {
        (
            ("error_type", "none"),
            ("outcome", "success"),
            ("purpose", "CONCEPT_SUMMARY"),
            ("stage", "release"),
        ): 0,
        (
            ("error_type", "ProjectRunConflictError"),
            ("outcome", "failure"),
            ("purpose", "CONCEPT_SUMMARY"),
            ("stage", "release"),
        ): 0,
    }


def test_관측_클래스를_만들면_갱신_결과_네_값이_0_입니다() -> None:
    metrics = Metrics()

    AnalysisRunObserver("meeting", metrics.meter)

    assert metrics.series("heymoa.analysis_run.lease_renewal") == {
        (("analysis", "meeting"), ("outcome", outcome)): 0
        for outcome in ("renewed", "failed", "timed_out", "lost", "unconfirmed")
    }


def test_늘린_갱신만_간격을_기록합니다() -> None:
    metrics = Metrics()
    observer = AnalysisRunObserver("project", metrics.meter)

    observer.report_renewal("renewed", 15.2)
    observer.report_renewal("failed", None)

    data = metrics.reader.get_metrics_data()
    counts = [
        point.count
        for resource in (data.resource_metrics if data else ())
        for scope in resource.scope_metrics
        for metric in scope.metrics
        if metric.name == "heymoa.analysis_run.lease_renewal.interval"
        and isinstance(metric.data, Histogram)
        for point in metric.data.data_points
    ]
    assert counts == [1]
