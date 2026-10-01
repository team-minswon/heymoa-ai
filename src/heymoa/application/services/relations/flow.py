"""실시간 관계 흐름을 언제 띄우나입니다. 분류 cycle 과 따로 돕니다.

시작하는 자리는 둘입니다. 배치가 적용된 직후 cycle 이 신호를 주면 그 스냅숏과 원장 변경으로 띄우고,
폴링 tick 은 색인에 판정 안 받은 명제가 남은 회의를 집어 새 스냅숏으로 띄웁니다. 신호를 놓치거나
프로세스가 죽어도 tick 이 잇습니다. 같은 회의가 이 프로세스에서 이미 돌고 있으면 건너뜁니다 —
대기열은 두지 않습니다. 건너뛴 신호의 도착은 tick 이 잇지만 **그 신호의 끝점 변화는 잃습니다.**
"""

import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from enum import StrEnum
from functools import partial

import anyio
from anyio.abc import TaskGroup

from heymoa.application.dto.live.change import Change
from heymoa.application.dto.live.snapshot import LiveSnapshot
from heymoa.application.dto.relations import RelationCounts
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.interfaces.relations import RelationArrivals, RelationFlow, UnjudgedNote

__all__ = ["LiveRelationService", "RelationRunReport", "RelationTickReport", "RelationTrigger"]

logger = logging.getLogger(__name__)


# 보고 모양은 이 서비스만 내고 관측 어댑터만 읽어 서비스와 같이 둡니다.
class RelationTrigger(StrEnum):
    APPLIED = "applied"
    """배치 적용 직후 cycle 이 준 신호입니다."""
    POLL = "poll"
    """폴링 tick 이 판정 안 받은 명제를 보고 집었습니다."""


@dataclass(frozen=True, slots=True)
class RelationRunReport:
    note_id: Tsid
    trigger: RelationTrigger
    elapsed_ms: int
    counts: RelationCounts | None = None
    """도착도 끝점 변화도 없었으면 비어 있습니다."""
    error_type: str | None = None
    """흐름 전체가 실패한 예외 유형입니다. 판정받은 것으로 안 적혀 다음 tick 이 다시 묻습니다."""


@dataclass(frozen=True, slots=True)
class RelationTickReport:
    runs: tuple[RelationRunReport, ...] = ()
    """지난 tick 뒤에 끝난 흐름입니다. 신호로 띄운 것도 들어 있습니다."""
    skipped: int = 0
    """같은 회의가 돌고 있어 건너뛴 시작 수입니다."""
    find_error_type: str | None = None


class LiveRelationService:
    def __init__(
        self,
        flow: RelationFlow,
        runs: LiveRuns,
        arrivals: RelationArrivals,
        *,
        notes_per_tick: int,
        monotonic: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._flow = flow
        self._runs = runs
        self._arrivals = arrivals
        self._notes_per_tick = notes_per_tick
        self._monotonic = monotonic
        self._running: set[Tsid] = set()
        self._finished: list[RelationRunReport] = []
        self._skipped = 0
        self._group: TaskGroup | None = None

    @asynccontextmanager
    async def serving(self) -> AsyncIterator[None]:
        """워커가 사는 동안 흐름을 띄울 자리를 엽니다. 이 안에서는 신호와 tick 이 흐름을 기다리지 않습니다.

        자리 밖(재생·테스트)에서는 흐름을 끝까지 돌리고 돌아옵니다.
        """
        async with anyio.create_task_group() as group:
            self._group = group
            try:
                yield
            finally:
                self._group = None

    async def start_relations(self, snapshot: LiveSnapshot, changes: Sequence[Change]) -> None:
        """적용된 배치의 스냅숏(적용 전)과 원장 변경으로 흐름을 띄웁니다. 실패는 여기서 멈춥니다."""

        async def given() -> tuple[LiveSnapshot, Sequence[Change]]:
            return snapshot, changes

        await self._start(snapshot.note_id, RelationTrigger.APPLIED, given)

    async def tick(self) -> RelationTickReport:
        try:
            notes = await self._arrivals.find_unjudged_notes(self._notes_per_tick)
        except Exception as error:  # noqa: BLE001 — 다음 tick 이 다시 찾습니다
            return self._drain(type(error).__name__)
        for note in notes:
            await self._start(note.note_id, RelationTrigger.POLL, partial(self._load, note))
        return self._drain(None)

    def _drain(self, find_error_type: str | None) -> RelationTickReport:
        finished, self._finished = self._finished, []
        skipped, self._skipped = self._skipped, 0
        return RelationTickReport(tuple(finished), skipped, find_error_type)

    async def _start(
        self,
        note_id: Tsid,
        trigger: RelationTrigger,
        source: Callable[[], Awaitable[tuple[LiveSnapshot, Sequence[Change]]]],
    ) -> None:
        if note_id in self._running:
            self._skipped += 1
            return
        self._running.add(note_id)
        if self._group is not None:
            self._group.start_soon(self._run_isolated, note_id, trigger, source)
        else:
            await self._run_isolated(note_id, trigger, source)

    async def _run_isolated(
        self,
        note_id: Tsid,
        trigger: RelationTrigger,
        source: Callable[[], Awaitable[tuple[LiveSnapshot, Sequence[Change]]]],
    ) -> None:
        """흐름 하나를 끝까지 돌립니다. **실패는 여기서 멈춥니다** — 다른 회의와 분류 cycle 은 계속 돕니다."""
        started = self._monotonic()
        counts: RelationCounts | None = None
        error_type: str | None = None
        try:
            snapshot, changes = await source()
            counts = await self._flow.run_relations(snapshot, changes)
        except Exception as error:  # noqa: BLE001
            error_type = type(error).__name__
        finally:
            self._running.discard(note_id)
        elapsed = max(0, round((self._monotonic() - started) * 1000))
        self._finished.append(RelationRunReport(note_id, trigger, elapsed, counts, error_type))

    async def _load(self, note: UnjudgedNote) -> tuple[LiveSnapshot, Sequence[Change]]:
        """마지막으로 적용한 전사 자리의 스냅숏을 읽습니다.

        색인은 열렸다는데 스냅숏에 없는 명제는 그사이 닫힌 것이라 판정받은 것으로 적습니다. 안 적으면
        tick 이 그 회의를 매번 집어 스냅숏만 읽고 돌아섭니다.
        """
        snapshot = await self._runs.load_snapshot(
            note.note_id,
            from_sequence=note.watermark_sequence,
            to_sequence=note.watermark_sequence,
        )
        open_ids = {item.id.to_string() for item in snapshot.proposals if not item.closed}
        if closed := sorted(note.propositions - open_ids):
            await self._arrivals.record_judged_propositions(note.note_id, closed)
        return snapshot, ()
