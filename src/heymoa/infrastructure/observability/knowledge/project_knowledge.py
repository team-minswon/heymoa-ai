import logging
import time
from collections.abc import Callable, Coroutine
from typing import Any, Literal, Protocol

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.application.dto.project_knowledge import (
    KnowledgeChangesDto,
    KnowledgeChangesReadDto,
    KnowledgeItemDto,
    KnowledgeItemReadDto,
    KnowledgeItemsDto,
    KnowledgeItemsReadDto,
    KnowledgeReaderDto,
    KnowledgeReadError,
)
from heymoa.application.interfaces.knowledge.project_knowledge import (
    KnowledgeChanges,
    ProjectKnowledge,
)
from heymoa.infrastructure.observability.measuring import Measurement, Outcome, measure

__all__ = [
    "KnowledgeReadObserver",
    "KnowledgeReadRecorder",
    "MeasuredProjectKnowledge",
    "knowledge_error_type",
    "record_clipped",
]

logger = logging.getLogger(__name__)
type Operation = Literal["items", "item", "changes"]
type Rendering = Literal["items", "relations", "evidence"]

_clipped = metrics.get_meter(__name__).create_counter("heymoa.project_knowledge.clipped")
"""도구 결과 예산에 밀려 모델에게 보이지 않은 항목 수입니다."""


def record_clipped(rendering: Rendering, dropped: int) -> None:
    """렌더가 예산에 맞추려고 뺀 항목 수를 셉니다.

    Args:
        rendering: 렌더 종류입니다.
        dropped: 뺀 항목 수입니다. 0 이하면 남기지 않습니다.
    """
    if dropped <= 0:
        return
    _clipped.add(dropped, {"rendering": rendering})
    logger.info("승인 지식 렌더 잘림: rendering=%s dropped=%d", rendering, dropped)


class KnowledgeReadRecorder(Protocol):
    def record(
        self, operation: Operation, outcome: Outcome, error_type: str | None, elapsed_ms: float
    ) -> None: ...


class KnowledgeReadObserver:
    def __init__(self, meter: Meter | None = None) -> None:
        selected = meter or metrics.get_meter(__name__)
        self._calls = selected.create_counter("heymoa.project_knowledge.read")
        self._duration = selected.create_histogram("heymoa.project_knowledge.duration", unit="ms")

    def record(
        self, operation: Operation, outcome: Outcome, error_type: str | None, elapsed_ms: float
    ) -> None:
        attributes = {
            "operation": operation,
            "outcome": outcome,
            "error_type": error_type or "none",
        }
        self._calls.add(1, attributes)
        self._duration.record(elapsed_ms, attributes)


class _KnowledgeReads(ProjectKnowledge, KnowledgeChanges, Protocol):
    """채팅이 읽는 승인 지식과 색인 따라잡기가 읽는 변경분을 함께 내는 읽기 port 입니다."""


class MeasuredProjectKnowledge:
    def __init__(
        self,
        inner: _KnowledgeReads,
        recorder: KnowledgeReadRecorder,
        *,
        monotonic: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._inner = inner
        self._recorder = recorder
        self._monotonic = monotonic

    async def read_items(
        self, reader: KnowledgeReaderDto, query: KnowledgeItemsReadDto
    ) -> KnowledgeItemsDto:
        return await self._measured("items", self._inner.read_items(reader, query))

    async def read_item(
        self, reader: KnowledgeReaderDto, query: KnowledgeItemReadDto
    ) -> KnowledgeItemDto:
        return await self._measured("item", self._inner.read_item(reader, query))

    async def read_changes(
        self, reader: KnowledgeReaderDto, query: KnowledgeChangesReadDto
    ) -> KnowledgeChangesDto:
        return await self._measured("changes", self._inner.read_changes(reader, query))

    async def _measured[T](self, operation: Operation, call: Coroutine[Any, Any, T]) -> T:
        def record(seen: Measurement[T]) -> None:
            self._recorder.record(
                operation, seen.outcome, knowledge_error_type(seen.error), seen.elapsed_ms
            )

        return await measure(call, record, monotonic=self._monotonic)


def knowledge_error_type(error: BaseException | None) -> str | None:
    """지식 조회 실패의 오류 라벨을 고릅니다.

    Returns:
        server 가 준 오류 코드가 있으면 그 코드, 없으면 예외 이름입니다.
    """
    if error is None:
        return None
    return error.code if isinstance(error, KnowledgeReadError) else type(error).__name__
