"""색인 I/O 관측입니다. 성공·실패·취소를 가르고, 관측이 깨져도 결과와 예외는 그대로입니다."""

import asyncio
from itertools import count

import pytest
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import Histogram, InMemoryMetricReader, NumberDataPoint, Sum

from heymoa.application.dto.meeting_analysis.input import MeetingProposalDto
from heymoa.application.dto.project_analysis.input import ApprovedItemDto, ApprovedReferenceDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.knowledge.project_knowledge_index import (
    EligibleScoresDto,
    KnowledgeScoreDto,
    ScoreFloorDto,
)
from heymoa.infrastructure.observability.knowledge.project_knowledge_index import (
    KnowledgeIndexObserver,
    MeasuredProjectKnowledgeIndex,
)

PROJECT = Tsid(7)


class _Index:
    def __init__(self, error: BaseException | None = None) -> None:
        self.error = error

    async def _answer[T](self, value: T) -> T:
        if self.error is not None:
            raise self.error
        return value

    async def find_version(self, project_id: Tsid) -> int | None:
        return await self._answer(3)

    async def apply_changes(
        self,
        project_id: Tsid,
        approval_version: int,
        items: tuple[ApprovedItemDto, ...],
        ended: tuple[Tsid, ...],
    ) -> bool:
        return await self._answer(True)

    async def advance_version(self, project_id: Tsid, approval_version: int) -> None:
        await self._answer(None)

    async def find_all_by_references(
        self, project_id: Tsid, references: tuple[ApprovedReferenceDto, ...]
    ) -> tuple[ApprovedItemDto, ...]:
        return await self._answer(())

    async def find_scores(
        self, project_id: Tsid, queries: tuple[str, ...]
    ) -> tuple[tuple[KnowledgeScoreDto, ...], ...]:
        return await self._answer(((),))

    async def find_eligible_scores(
        self, project_id: Tsid, proposals: tuple[MeetingProposalDto, ...], floor: ScoreFloorDto
    ) -> EligibleScoresDto:
        return await self._answer(EligibleScoresDto(((),), 0))


class Recorder:
    def __init__(self, broken: bool = False) -> None:
        self.calls: list[tuple[str, str, str | None, float]] = []
        self.broken = broken

    def record(
        self, operation: str, outcome: str, error_type: str | None, elapsed_ms: float
    ) -> None:
        self.calls.append((operation, outcome, error_type, elapsed_ms))
        if self.broken:
            raise OSError("metrics unavailable")


def _measured(index: _Index, recorder: Recorder) -> MeasuredProjectKnowledgeIndex:
    return MeasuredProjectKnowledgeIndex(index, recorder, monotonic=count(0, 0.125).__next__)


@pytest.mark.parametrize("broken", [False, True])
async def test_여섯_메서드의_반환과_시간은_관측_장애에도_보존됩니다(broken: bool) -> None:
    recorder = Recorder(broken)
    measured = _measured(_Index(), recorder)

    version = await measured.find_version(PROJECT)
    await measured.apply_changes(PROJECT, 3, (), ())
    await measured.advance_version(PROJECT, 3)
    returned = (
        version,
        await measured.find_all_by_references(PROJECT, ()),
        await measured.find_scores(PROJECT, ("질의",)),
        await measured.find_eligible_scores(PROJECT, (), ScoreFloorDto(0.1, 0.5)),
    )

    assert (returned, recorder.calls) == (
        (3, (), ((),), EligibleScoresDto(((),), 0)),
        [
            ("load_version", "success", None, 125.0),
            ("apply_changes", "success", None, 125.0),
            ("advance_version", "success", None, 125.0),
            ("load_items", "success", None, 125.0),
            ("measure_axes", "success", None, 125.0),
            ("measure_eligible", "success", None, 125.0),
        ],
    )


async def test_실패는_오류_유형으로_취소는_따로_보고하고_그대로_올립니다() -> None:
    recorder = Recorder()
    with pytest.raises(ValueError):
        await _measured(_Index(ValueError("벡터 수가 다릅니다")), recorder).find_scores(
            PROJECT, ("질의",)
        )
    with pytest.raises(asyncio.CancelledError):
        await _measured(_Index(asyncio.CancelledError()), recorder).apply_changes(
            PROJECT, 3, (), ()
        )

    assert recorder.calls == [
        ("measure_axes", "failure", "ValueError", 125.0),
        ("apply_changes", "cancelled", "CancelledError", 125.0),
    ]


async def test_지표에_연산_결과_오류_유형과_소요_시간을_남깁니다() -> None:
    reader = InMemoryMetricReader()
    provider = MeterProvider(metric_readers=[reader])
    try:
        measured = MeasuredProjectKnowledgeIndex(
            _Index(ValueError("벡터 수가 다릅니다")),
            KnowledgeIndexObserver(provider.get_meter("test")),
            monotonic=count(0, 0.125).__next__,
        )
        with pytest.raises(ValueError):
            await measured.find_scores(PROJECT, ("질의",))
        data = reader.get_metrics_data()
        values = {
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
    attributes = {"operation": "measure_axes", "outcome": "failure", "error_type": "ValueError"}
    assert values == {
        "heymoa.project_knowledge_index.call": (attributes, 1),
        "heymoa.project_knowledge_index.duration": (attributes, 125.0),
    }
