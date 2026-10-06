from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader, Sum

from heymoa.application.dto.meeting_analysis.agenda import (
    AgendaSummaryDto,
    DroppedItemsDto,
    UnitFailure,
)
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    RegionFailureDto,
)
from heymoa.application.dto.meeting_analysis.run import (
    ArchivedRegionDto,
    MeetingAnalysisRunDto,
    MeetingRunStatus,
)
from heymoa.application.dto.meeting_analysis.summary import SummaryResultDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.infrastructure.observability.meeting_analysis import MeetingAnalysisObserver
from heymoa.infrastructure.observability.metrics import TurnMetrics


def _terminal(*results: ArchivedRegionDto) -> MeetingAnalysisRunDto:
    return MeetingAnalysisRunDto(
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


def _succeeded(region: AnalysisRegion) -> ArchivedRegionDto:
    return ArchivedRegionDto(region, Tsid(20), b"{}", None)


type _Key = tuple[tuple[str, object], ...]


def _key(region: str, outcome: str, code: str) -> _Key:
    return (("code", code), ("outcome", outcome), ("region", region))


def _counts(*runs: MeetingAnalysisRunDto) -> dict[_Key, int]:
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
        ArchivedRegionDto(
            AnalysisRegion.SUMMARY,
            None,
            None,
            RegionFailureDto("INVALID_OUTPUT", "모델 출력이 검증 규칙에 걸렸습니다."),
        ),
    )
    assert _counts(run) == {
        _key("RELATIONS", "succeeded", "none"): 1,
        _key("EVALUATION", "succeeded", "none"): 1,
        _key("SUMMARY", "failed", "INVALID_OUTPUT"): 1,
    }


def _agenda_counts(
    summary: AgendaSummaryDto, name: str = "heymoa.meeting_analysis.agenda_fallback"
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
    summary = AgendaSummaryDto(
        SummaryResultDto(None, (), ()),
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
    summary = AgendaSummaryDto(
        SummaryResultDto(None, (), ()),
        None,
        (None,),
        None,
        0,
        DroppedItemsDto(segmentation=1, reading=3),
    )
    assert _agenda_counts(summary, "heymoa.meeting_analysis.agenda_dropped") == {
        (("stage", "segmentation"),): 1,
        (("stage", "reading"),): 3,
    }


def _reconciled(*failures: UnitFailure | None, changed: int = 0) -> AgendaSummaryDto:
    return AgendaSummaryDto(
        SummaryResultDto(None, (), ()),
        None,
        (None, None, None),
        None,
        len(failures),
        reconciliations=failures,
        changed_conclusions=changed,
    )


def test_조각_결론을_대조한_안건_수를_대조_단계의_단위로_셉니다() -> None:
    summary = _reconciled(None, UnitFailure.TIMEOUT)
    counts = _agenda_counts(summary, "heymoa.meeting_analysis.agenda_unit")
    assert counts[(("stage", "reconciliation"),)] == 2


def test_대조가_실패한_안건은_대조_단계의_대체로_셉니다() -> None:
    assert _agenda_counts(_reconciled(None, UnitFailure.TIMEOUT)) == {
        (("code", "GENERATION_TIMEOUT"), ("stage", "reconciliation")): 1,
    }


def test_대조가_바꾼_결론_수를_셉니다() -> None:
    counts = _agenda_counts(
        _reconciled(None, changed=2), "heymoa.meeting_analysis.agenda_changed_conclusion"
    )
    assert counts == {(): 2}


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


def _conflicts(*reports: tuple[str, str | None]) -> dict[tuple[str, str], int]:
    reader = InMemoryMetricReader()
    provider = MeterProvider(metric_readers=[reader])
    try:
        observer = MeetingAnalysisObserver(provider.get_meter("test"))
        for status, code in reports:
            observer.report_callback_conflict(status, code)
        result = reader.get_metrics_data()
        return {
            (
                str(dict(point.attributes or {})["status"]),
                str(dict(point.attributes or {})["code"]),
            ): int(point.value)
            for resource in (result.resource_metrics if result else ())
            for scope in resource.scope_metrics
            for metric in scope.metrics
            if metric.name == "heymoa.meeting_analysis.callback_conflict"
            and isinstance(metric.data, Sum)
            for point in metric.data.data_points
            if point.value
        }
    finally:
        provider.shutdown()


def test_받지_않은_콜백을_상태와_오류_코드로_셉니다() -> None:
    assert _conflicts(("RUNNING", "MEETING_ANALYSIS_CONFLICT")) == {
        ("RUNNING", "MEETING_ANALYSIS_CONFLICT"): 1
    }


def test_모르는_오류_코드는_OTHER_로_셉니다() -> None:
    assert _conflicts(("TERMINAL", "SOMETHING_NEW"), ("TERMINAL", None)) == {
        ("TERMINAL", "OTHER"): 2
    }
