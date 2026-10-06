import asyncio
import logging
import time
from collections.abc import Callable, Coroutine
from typing import Any, Literal, Protocol

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.application.dto.knowledge_summary import KnowledgeSummaryDto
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
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.project_knowledge import ProjectKnowledge
from heymoa.application.interfaces.project_knowledge_index import KnowledgeChanges
from heymoa.application.services.failure_sites import failure_where

__all__ = [
    "KnowledgeReadObserver",
    "KnowledgeReadRecorder",
    "MeasuredProjectKnowledge",
    "record_clipped",
]

logger = logging.getLogger(__name__)
type Operation = Literal["items", "item", "summary", "changes"]
type Outcome = Literal["success", "failure", "cancelled"]
type Rendering = Literal["items", "relations", "evidence"]

_clipped = metrics.get_meter(__name__).create_counter("heymoa.project_knowledge.clipped")
"""도구 결과 예산에 밀려 모델에게 안 보인 항목 수입니다. 서버는 줬는데 모델은 못 본 것입니다."""


def record_clipped(rendering: Rendering, dropped: int) -> None:
    """렌더가 예산에 맞추려고 뺀 건수입니다. 0 이면 아무것도 안 남깁니다.

    잘림이 상시로 뜨면 예산(`tool_result_chars`)이나 페이지 크기를 봐야 합니다 — 모델이
    이어 읽기를 반복하며 왕복을 쓰고 있다는 뜻입니다.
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
    """채팅이 읽는 승인 지식과 색인 따라잡기가 읽는 변경분입니다. 서버 어댑터 하나가 둘 다 냅니다."""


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

    async def read_summary(
        self, reader: KnowledgeReaderDto, project_id: Tsid, approval_version: int | None = None
    ) -> KnowledgeSummaryDto:
        return await self._measured(
            "summary", self._inner.read_summary(reader, project_id, approval_version)
        )

    async def _measured[T](self, operation: Operation, call: Coroutine[Any, Any, T]) -> T:
        started = self._monotonic()
        outcome: Outcome = "failure"
        error_type: str | None = None
        try:
            result = await call
        except asyncio.CancelledError:
            outcome, error_type = "cancelled", "CancelledError"
            raise
        except Exception as error:
            error_type = (
                error.code if isinstance(error, KnowledgeReadError) else type(error).__name__
            )
            raise
        else:
            outcome = "success"
            return result
        finally:
            elapsed_ms = max(0, (self._monotonic() - started) * 1000)
            try:
                self._recorder.record(operation, outcome, error_type, elapsed_ms)
            except Exception as error:
                logger.debug(
                    "프로젝트 지식 관측 실패: error_type=%s %s",
                    type(error).__name__,
                    failure_where(error),
                )
