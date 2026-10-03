"""탐색 관측입니다. 종료 사유가 라벨이고, 관측이 깨져도 결과와 예외는 그대로입니다."""

import asyncio
from itertools import count

import pytest
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import Histogram, InMemoryMetricReader, NumberDataPoint, Sum

from heymoa.application.dto.knowledge_graph import GraphTraversalDto, TraversalResultDto
from heymoa.application.dto.project_knowledge import KnowledgeReaderDto, KnowledgeReadError
from heymoa.application.services.chat.search.graph_retriever import GraphRetriever
from heymoa.domain.value_objects.knowledge_graph import TraversalDirection
from heymoa.infrastructure.observability.knowledge_graph import (
    MeasuredGraphTraverser,
    TraversalObserver,
)
from tests.unit.application.knowledge_graph.graph_double import (
    PROJECT,
    READER,
    VERSION,
    FakeKnowledgeGraph,
    item,
    policy,
    relation,
)

TASK, DECISION = item(1), item(2)
GRAPH = FakeKnowledgeGraph((TASK, DECISION), (relation(11, TASK, DECISION),))
REQUEST = GraphTraversalDto(PROJECT, VERSION, (TASK.reference,), TraversalDirection.OUTGOING, 3)
"""사슬 끝까지 읽고 남는 frontier 가 없어야 COMPLETE 입니다. 깊이 1 은 DEPTH_LIMIT 입니다."""


class Recorder:
    def __init__(self, broken: bool = False) -> None:
        self.calls: list[tuple[str, str | None, str | None, float]] = []
        self.broken = broken

    def record(
        self,
        outcome: str,
        result: TraversalResultDto | None,
        error_type: str | None,
        elapsed_ms: float,
    ) -> None:
        stop = result.outcome.value if result is not None else None
        self.calls.append((outcome, stop, error_type, elapsed_ms))
        if self.broken:
            raise OSError("metrics unavailable")


def _measured(
    graph: FakeKnowledgeGraph, recorder: Recorder, max_depth: int = 5
) -> MeasuredGraphTraverser:
    return MeasuredGraphTraverser(
        GraphRetriever(graph, policy(max_depth=max_depth)),
        recorder,
        monotonic=count(0, 0.125).__next__,
    )


@pytest.mark.parametrize("broken", [False, True])
async def test_결과와_시간은_관측_장애에도_보존됩니다(broken: bool) -> None:
    recorder = Recorder(broken)

    result = await _measured(GRAPH, recorder).traverse(READER, REQUEST)

    assert (len(result.items), recorder.calls) == (2, [("success", "COMPLETE", None, 125.0)])


async def test_상한에_잘린_종료_사유가_라벨로_남습니다() -> None:
    recorder = Recorder()
    deeper = GraphTraversalDto(PROJECT, VERSION, (TASK.reference,), TraversalDirection.OUTGOING, 3)

    await _measured(GRAPH, recorder, max_depth=1).traverse(READER, deeper)

    assert recorder.calls[0][1] == "DEPTH_LIMIT"


async def test_실패와_취소를_오류_코드로_보고하고_그대로_올립니다() -> None:
    class Cancelling:
        async def traverse(
            self, reader: KnowledgeReaderDto, request: GraphTraversalDto
        ) -> TraversalResultDto:
            raise asyncio.CancelledError("request cancelled")

    recorder = Recorder()
    failing = MeasuredGraphTraverser(
        GraphRetriever(FakeKnowledgeGraph((), ()), policy()),
        recorder,
        monotonic=count(0, 0.125).__next__,
    )
    with pytest.raises(KnowledgeReadError):
        await failing.traverse(READER, REQUEST)
    with pytest.raises(asyncio.CancelledError):
        await MeasuredGraphTraverser(
            Cancelling(), recorder, monotonic=count(0, 0.125).__next__
        ).traverse(READER, REQUEST)

    assert recorder.calls == [
        ("failure", None, "NOT_FOUND", 125.0),
        ("cancelled", None, "CancelledError", 125.0),
    ]


async def test_지표에_종료_사유와_조회_횟수_깊이가_남습니다() -> None:
    reader = InMemoryMetricReader()
    provider = MeterProvider(metric_readers=[reader])
    try:
        measured = MeasuredGraphTraverser(
            GraphRetriever(GRAPH, policy()),
            TraversalObserver(provider.get_meter("test")),
            monotonic=count(0, 0.125).__next__,
        )
        result = await measured.traverse(READER, REQUEST)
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
    attributes = {
        "outcome": "success",
        "stop_reason": "COMPLETE",
        "partial": "false",
        "error_type": "none",
    }
    assert values == {
        "heymoa.knowledge_graph.traverse": (attributes, 1),
        "heymoa.knowledge_graph.duration": (attributes, 125.0),
        "heymoa.knowledge_graph.reads": (attributes, result.reads),
        "heymoa.knowledge_graph.depth": (attributes, result.depth),
        "heymoa.knowledge_graph.frontier": (attributes, result.widest_frontier),
        "heymoa.knowledge_graph.chunks": (attributes, result.chunks),
    }
