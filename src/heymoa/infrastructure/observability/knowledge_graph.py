"""승인 지식 탐색의 관측입니다. 어느 상한에 잘려 멈췄는지가 지표 라벨입니다.

`GraphRetriever` 는 결과 값만 돌려주고 관측은 이 어댑터가 그립니다. 종료 사유(`outcome`)와
부분 결과 여부가 라벨이고, 조회 횟수·도달 깊이·frontier 크기·조각 수·소요 시간은 로그 한 줄에 남습니다.
실패는 지식 조회 관측과 같은 오류 코드로 셉니다.
"""

import logging
import time
from collections.abc import Callable
from typing import Protocol

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.application.dto.knowledge_graph import GraphTraversalDto, TraversalResultDto
from heymoa.application.dto.project_knowledge import KnowledgeReaderDto
from heymoa.application.interfaces.knowledge_graph import GraphTraverser
from heymoa.infrastructure.observability.measuring import Measurement, Outcome, measure
from heymoa.infrastructure.observability.project_knowledge import knowledge_error_type

__all__ = ["MeasuredGraphTraverser", "TraversalObserver", "TraversalRecorder"]

logger = logging.getLogger(__name__)


class TraversalRecorder(Protocol):
    def record(
        self,
        outcome: Outcome,
        result: TraversalResultDto | None,
        error_type: str | None,
        elapsed_ms: float,
    ) -> None: ...


class TraversalObserver:
    def __init__(self, meter: Meter | None = None) -> None:
        selected = meter or metrics.get_meter(__name__)
        self._calls = selected.create_counter("heymoa.knowledge_graph.traverse")

    def record(
        self,
        outcome: Outcome,
        result: TraversalResultDto | None,
        error_type: str | None,
        elapsed_ms: float,
    ) -> None:
        attributes = {
            "outcome": outcome,
            "stop_reason": result.outcome.value if result is not None else "none",
            "partial": str(result.outcome.is_partial).lower() if result is not None else "none",
            "error_type": error_type or "none",
        }
        self._calls.add(1, attributes)
        logger.info(
            "승인 지식 탐색: outcome=%s stop_reason=%s error_type=%s elapsed_ms=%.1f %s",
            outcome,
            attributes["stop_reason"],
            attributes["error_type"],
            elapsed_ms,
            _counts(result),
        )


def _counts(result: TraversalResultDto | None) -> str:
    if result is None:
        return "items=0 relations=0 unread=0 reads=0 depth=0 frontier=0 chunks=0"
    return (
        f"items={len(result.items)} relations={len(result.relations)} "
        f"unread={len(result.unread)} reads={result.reads} depth={result.depth} "
        f"frontier={result.widest_frontier} chunks={result.chunks}"
    )


class MeasuredGraphTraverser:
    def __init__(
        self,
        inner: GraphTraverser,
        recorder: TraversalRecorder,
        *,
        monotonic: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._inner = inner
        self._recorder = recorder
        self._monotonic = monotonic

    async def traverse(
        self, reader: KnowledgeReaderDto, request: GraphTraversalDto
    ) -> TraversalResultDto:
        def record(seen: Measurement[TraversalResultDto]) -> None:
            self._recorder.record(
                seen.outcome, seen.result, knowledge_error_type(seen.error), seen.elapsed_ms
            )

        return await measure(
            self._inner.traverse(reader, request), record, monotonic=self._monotonic
        )
