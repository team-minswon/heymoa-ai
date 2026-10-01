from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader, Sum

from heymoa.application.dto.meeting_analysis.agenda import AgendaSummary, DroppedItems, UnitFailure
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion, RegionFailure
from heymoa.application.dto.meeting_analysis.run import (
    ArchivedRegion,
    MeetingRun,
    MeetingRunStatus,
)
from heymoa.application.dto.meeting_analysis.summary import ClusterSet, SummaryResult
from heymoa.application.identifiers.tsid import Tsid
from heymoa.infrastructure.observability.meeting_analysis import MeetingAnalysisObserver
from heymoa.infrastructure.observability.metrics import TurnMetrics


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


def _agenda_counts(
    summary: AgendaSummary, name: str = "heymoa.meeting_analysis.agenda_fallback"
) -> dict[_Key, int]:
    reader = InMemoryMetricReader()
    provider = MeterProvider(metric_readers=[reader])
    try:
        MeetingAnalysisObserver(provider.get_meter("test")).report_agenda_summary(Tsid(1), summary)
        result = reader.get_metrics_data()
        return {
            tuple(sorted((point.attributes or {}).items())): int(point.value)
            for resource in (result.resource_metrics if result else ())
            for scope in resource.scope_metrics
            for metric in scope.metrics
            if metric.name == name and isinstance(metric.data, Sum)
            for point in metric.data.data_points
        }
    finally:
        provider.shutdown()


def test_안건_요약은_대체된_단위만_단계와_사유로_셉니다() -> None:
    summary = AgendaSummary(
        SummaryResult(ClusterSet(()), None, (), ()),
        UnitFailure.TIMEOUT,
        (None, UnitFailure.INVALID_OUTPUT, None),
        None,
        0,
    )
    assert _agenda_counts(summary) == {
        (("code", "GENERATION_TIMEOUT"), ("stage", "segmentation")): 1,
        (("code", "INVALID_OUTPUT"), ("stage", "reading")): 1,
    }


def test_안건_요약에서_버린_항목을_단계별로_셉니다() -> None:
    summary = AgendaSummary(
        SummaryResult(ClusterSet(()), None, (), ()),
        None,
        (None,),
        None,
        0,
        DroppedItems(segmentation=1, reading=3),
    )
    assert _agenda_counts(summary, "heymoa.meeting_analysis.agenda_dropped") == {
        (("stage", "segmentation"),): 1,
        (("stage", "reading"),): 3,
    }


def test_호출의_캐시_읽기와_쓰기를_영역과_호출로_가릅니다() -> None:
    reader = InMemoryMetricReader()
    provider = MeterProvider(metric_readers=[reader])
    metrics = TurnMetrics("meeting_relations", "1", prefill_tokens=100, cache_read_tokens=80)
    metrics.cache_write_tokens = 20
    try:
        MeetingAnalysisObserver(provider.get_meter("test")).report_call(
            AnalysisRegion.RELATIONS, "relations", metrics
        )
        result = reader.get_metrics_data()
        points = {
            dict(point.attributes or {})["kind"]: int(point.value)
            for resource in (result.resource_metrics if result else ())
            for scope in resource.scope_metrics
            for metric in scope.metrics
            if metric.name == "heymoa.meeting_analysis.call.tokens" and isinstance(metric.data, Sum)
            for point in metric.data.data_points
        }
    finally:
        provider.shutdown()
    assert points == {"prefill": 100, "cache_read": 80, "cache_write": 20, "output": 0}
