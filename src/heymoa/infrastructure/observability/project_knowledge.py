import asyncio
import logging
import time
from collections.abc import Callable, Coroutine
from typing import Any, Literal, Protocol

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.application.dto.knowledge_summary import KnowledgeSummary
from heymoa.application.dto.project_knowledge import (
    KnowledgeItem,
    KnowledgeItemRead,
    KnowledgeItems,
    KnowledgeItemsRead,
    KnowledgeReader,
    KnowledgeReadError,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.project_knowledge import ProjectKnowledge

__all__ = ["KnowledgeReadObserver", "KnowledgeReadRecorder", "MeasuredProjectKnowledge"]

logger = logging.getLogger(__name__)
type Operation = Literal["items", "item", "summary"]
type Outcome = Literal["success", "failure", "cancelled"]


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


class MeasuredProjectKnowledge:
    def __init__(
        self,
        inner: ProjectKnowledge,
        recorder: KnowledgeReadRecorder,
        *,
        monotonic: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._inner = inner
        self._recorder = recorder
        self._monotonic = monotonic

    async def read_items(
        self, reader: KnowledgeReader, query: KnowledgeItemsRead
    ) -> KnowledgeItems:
        return await self._measured("items", self._inner.read_items(reader, query))

    async def read_item(self, reader: KnowledgeReader, query: KnowledgeItemRead) -> KnowledgeItem:
        return await self._measured("item", self._inner.read_item(reader, query))

    async def read_summary(
        self, reader: KnowledgeReader, project_id: Tsid, approval_version: int | None = None
    ) -> KnowledgeSummary:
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
                logger.debug("프로젝트 지식 관측 실패: error_type=%s", type(error).__name__)
