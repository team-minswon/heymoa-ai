from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader, Sum

from heymoa.application.dto.meeting_analysis.result import AnalysisRegion, RegionFailure
from heymoa.application.dto.meeting_analysis.run import (
    ArchivedRegion,
    MeetingRun,
    MeetingRunStatus,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.infrastructure.observability.meeting_analysis import MeetingAnalysisObserver


def _terminal(*results: ArchivedRegion) -> MeetingRun:
    return MeetingRun(
        Tsid(1),
        Tsid(2),
        "input-1",
        frozenset(item.region for item in results),
        "https://server.test/callback",
        b"input",
        MeetingRunStatus.TERMINAL,
        Tsid(10),
        results,
        Tsid(200),
        Tsid(201),
    )


def _succeeded(region: AnalysisRegion) -> ArchivedRegion:
    return ArchivedRegion(region, Tsid(20), b"{}", None)


type _Key = tuple[tuple[str, object], ...]


def _key(region: str, outcome: str, code: str) -> _Key:
    return (("code", code), ("outcome", outcome), ("region", region))


def _counts(*runs: MeetingRun) -> dict[_Key, int]:
    reader = InMemoryMetricReader()
    provider = MeterProvider(metric_readers=[reader])
    observer = MeetingAnalysisObserver(provider.get_meter("test"))
    try:
        for run in runs:
            observer.report_regions(run)
        result = reader.get_metrics_data()
        return {
            tuple(sorted((point.attributes or {}).items())): int(point.value)
            for resource in (result.resource_metrics if result else ())
            for scope in resource.scope_metrics
            for metric in scope.metrics
            if metric.name == "heymoa.meeting_analysis.region" and isinstance(metric.data, Sum)
            for point in metric.data.data_points
        }
    finally:
        provider.shutdown()


def test_성공한_판은_판마다_영역별로_성공과_코드_none_을_하나씩_더합니다() -> None:
    run = _terminal(*(_succeeded(region) for region in AnalysisRegion))
    assert _counts(run, run) == {
        _key(region.value, "succeeded", "none"): 2 for region in AnalysisRegion
    }


def test_요약만_실패한_판은_요약을_실패_코드로_세고_규칙은_싣지_않습니다() -> None:
    run = _terminal(
        _succeeded(AnalysisRegion.RELATIONS),
        _succeeded(AnalysisRegion.EVALUATION),
        ArchivedRegion(
            AnalysisRegion.SUMMARY,
            None,
            None,
            RegionFailure("INVALID_OUTPUT", "모델 출력이 검증 규칙에 걸렸습니다."),
        ),
    )
    assert _counts(run) == {
        _key("RELATIONS", "succeeded", "none"): 1,
        _key("EVALUATION", "succeeded", "none"): 1,
        _key("SUMMARY", "failed", "INVALID_OUTPUT"): 1,
    }
