"""프로젝트 지식 색인 I/O 의 관측입니다. 메서드마다 결과·오류 유형·소요 시간을 남깁니다."""

import asyncio
import logging
import time
from collections.abc import Callable, Coroutine
from typing import Any, Literal, Protocol

from opentelemetry import metrics
from opentelemetry.metrics import Meter

from heymoa.application.dto.meeting_analysis.input import MeetingProposalDto
from heymoa.application.dto.project_analysis.input import ApprovedItemDto, ApprovedReferenceDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.project_knowledge_index import (
    EligibleScoresDto,
    KnowledgeScoreDto,
    ProjectKnowledgeRepository,
    ScoreFloorDto,
)
from heymoa.application.services.failure_sites import failure_where

__all__ = ["KnowledgeIndexObserver", "KnowledgeIndexRecorder", "MeasuredProjectKnowledgeIndex"]

logger = logging.getLogger(__name__)
type Operation = Literal[
    "load_version",
    "apply_changes",
    "advance_version",
    "load_items",
    "measure_axes",
    "measure_eligible",
]
type Outcome = Literal["success", "failure", "cancelled"]


class KnowledgeIndexRecorder(Protocol):
    def record(
        self, operation: Operation, outcome: Outcome, error_type: str | None, elapsed_ms: float
    ) -> None: ...


class KnowledgeIndexObserver:
    def __init__(self, meter: Meter | None = None) -> None:
        selected = meter or metrics.get_meter(__name__)
        self._calls = selected.create_counter("heymoa.project_knowledge_index.call")
        self._duration = selected.create_histogram(
            "heymoa.project_knowledge_index.duration", unit="ms"
        )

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


class MeasuredProjectKnowledgeIndex:
    def __init__(
        self,
        inner: ProjectKnowledgeRepository,
        recorder: KnowledgeIndexRecorder,
        *,
        monotonic: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._inner = inner
        self._recorder = recorder
        self._monotonic = monotonic

    async def find_version(self, project_id: Tsid) -> int | None:
        return await self._measured("load_version", self._inner.find_version(project_id))

    async def apply_changes(
        self,
        project_id: Tsid,
        approval_version: int,
        items: tuple[ApprovedItemDto, ...],
        ended: tuple[Tsid, ...],
    ) -> bool:
        return await self._measured(
            "apply_changes",
            self._inner.apply_changes(project_id, approval_version, items, ended),
        )

    async def advance_version(self, project_id: Tsid, approval_version: int) -> None:
        await self._measured(
            "advance_version", self._inner.advance_version(project_id, approval_version)
        )

    async def find_all_by_references(
        self, project_id: Tsid, references: tuple[ApprovedReferenceDto, ...]
    ) -> tuple[ApprovedItemDto, ...]:
        return await self._measured(
            "load_items", self._inner.find_all_by_references(project_id, references)
        )

    async def find_scores(
        self, project_id: Tsid, queries: tuple[str, ...]
    ) -> tuple[tuple[KnowledgeScoreDto, ...], ...]:
        return await self._measured("measure_axes", self._inner.find_scores(project_id, queries))

    async def find_eligible_scores(
        self, project_id: Tsid, proposals: tuple[MeetingProposalDto, ...], floor: ScoreFloorDto
    ) -> EligibleScoresDto:
        return await self._measured(
            "measure_eligible", self._inner.find_eligible_scores(project_id, proposals, floor)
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
            error_type = type(error).__name__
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
                    "프로젝트 지식 색인 관측 실패: error_type=%s %s",
                    type(error).__name__,
                    failure_where(error),
                )
