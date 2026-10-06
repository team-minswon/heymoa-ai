"""실시간 관계 흐름을 언제 띄우나입니다. 분류 cycle 과 따로 돕니다.

시작하는 자리는 둘입니다. 배치가 적용된 직후 cycle 이 신호를 주면 그 스냅숏과 원장 변경으로 띄우고,
폴링 tick 은 색인에 판정 안 받은 명제가 남은 회의를 집어 새 스냅숏으로 띄웁니다. 신호를 놓치거나
프로세스가 죽어도 tick 이 잇습니다.

끝난 회의도 판정 안 받은 열린 명제가 남아 있으면 끝까지 판정합니다(APP-922). 폴링은 판정 대기로 표시된
회의만 집고, 다 판정했으면 표시를 지워 다시 집지 않습니다.

흐름이 실패하면 회의마다 물러나고(`reprocess_delay_seconds`) 판정 대기 순서를 뒤로 미룹니다. 일시 장애(원장 ·
서버 읽기 · DB 연결 · 시간 초과)는 버리는 까닭이 아니라 원장이 돌아올 때까지 물러나며 다시 돕니다. 버리는 것은
원장이 거절했을 때(`RelationLedgerRejectedError`), 일시 장애가 아닌 오류가 `failure_limit` 번 났을 때, 첫 실패부터
재시도 창이 지났을 때뿐입니다 — 그때 남은 도착은 판정받은 것으로 적고 끝점 변화는 버립니다.

쪼개는 선(250줄)을 넘깁니다. 신호 · 폴링 · 물러나기가 같은 회의 상태(`_running` · `_held` · `_backoffs`)를
함께 고쳐서 한 파일에서 읽히게 둡니다.

같은 회의는 이 프로세스에서 하나만 돕니다. 태스크 사이는 판정 전에 잡는 회의 담당(`RelationClaimRepository`)가
막습니다. 도는 동안 온 신호는 대기열에 쌓지 않고 회의별로 합쳐 두었다가 (같은 명제의 변경은 마지막 것)
실행이 끝나면 한 번 더 돌립니다. 다른 태스크의 담당에 막힌 신호의 끝점 변화도 같은 식으로 합쳐 두었다가
다음 tick 에 다시 담당을 잡습니다 — 폴링은 판정 안 받은 명제만 집어 끝점 변화를 다시 찾지 못합니다.
도는 동안 온 폴링은 건너뜁니다 — 도는 흐름이 같은 도착을 봅니다. 프로세스가 죽어 합쳐 둔 것을 잃으면 폴링이 도착만 잇고 끝점 변화는 잃습니다.
"""

import logging
import time
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from enum import StrEnum
from functools import partial

import anyio
from anyio.abc import TaskGroup

from heymoa.application.dto.live.change import ChangeDto
from heymoa.application.dto.live.snapshot import LiveSnapshotDto
from heymoa.application.dto.relations import RelationCountsDto
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.live.errors import LiveRetryableError
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.interfaces.relations import (
    RelationClaimRepository,
    RelationFlow,
    RelationLedgerError,
    RelationLedgerRejectedError,
    RelationQueueRepository,
    UnjudgedNoteDto,
)
from heymoa.application.interfaces.storage import StorageTimeoutError, StorageUnavailableError
from heymoa.domain.value_objects.live_dispatch import reprocess_delay_seconds

__all__ = [
    "LiveRelationService",
    "RelationRunReport",
    "RelationSkip",
    "RelationTickReport",
    "RelationTrigger",
]

logger = logging.getLogger(__name__)


# 보고 모양은 이 서비스만 내고 관측 어댑터만 읽어 서비스와 같이 둡니다.
class RelationTrigger(StrEnum):
    APPLIED = "applied"
    """배치 적용 직후 cycle 이 준 신호입니다."""
    POLL = "poll"
    """폴링 tick 이 판정 안 받은 명제를 보고 집었습니다."""


class RelationSkip(StrEnum):
    RUNNING = "running"
    """이 프로세스에서 같은 회의가 돌고 있습니다."""
    LEASED = "leased"
    """다른 태스크가 같은 회의의 담당을 쥐고 있습니다."""
    BACKOFF = "backoff"
    """앞 흐름이 실패해 물러나는 중입니다. 신호의 끝점 변화는 합쳐 둡니다."""
    EXHAUSTED = "exhausted"
    """원장이 거절했거나 재시도 창이 지났습니다. 끝점 변화나 회의의 남은 도착을 버립니다."""


@dataclass(frozen=True, slots=True)
class RelationRunReport:
    note_id: Tsid
    trigger: RelationTrigger
    elapsed_ms: int
    counts: RelationCountsDto | None = None
    """도착도 끝점 변화도 없었으면 비어 있습니다."""
    error_type: str | None = None
    """흐름 전체가 실패한 예외 유형입니다. 판정받은 것으로 안 적혀 다음 tick 이 다시 묻습니다."""


@dataclass(frozen=True, slots=True)
class RelationTickReport:
    runs: tuple[RelationRunReport, ...] = ()
    """지난 tick 뒤에 끝난 흐름입니다. 신호로 띄운 것도 들어 있습니다."""
    skipped: Mapping[RelationSkip, int] = field(default_factory=dict)
    """사유별로 띄우지 않은 흐름 수입니다."""
    coalesced: int = 0
    """같은 회의가 돌고 있어 합쳐 둔 신호 수입니다. 실행이 끝나면 한 번 더 돌립니다."""
    find_error_type: str | None = None
    ended_unjudged: tuple[int, ...] = ()
    """이번 폴링이 집은 끝난 회의마다 판정 안 받은 열린 명제 수입니다."""


@dataclass(slots=True)
class _Backoff:
    """회의 하나가 잇달아 실패한 기록입니다. 흐름이 성공하면 지웁니다."""

    failures: int
    first_failed_at: float
    retry_at: float
    faults: int = 0
    """그중 일시 장애가 아닌 실패 수입니다."""


@dataclass(slots=True)
class _Pending:
    """도는 동안 온 신호를 합친 것입니다."""

    snapshot: LiveSnapshotDto
    changes: dict[str, ChangeDto] = field(default_factory=dict)
    """명제 → 그 명제의 마지막 변경입니다. 명제를 새로 세우는 변경은 끝점 변화가 아니라 담지 않습니다."""

    def add(self, snapshot: LiveSnapshotDto, changes: Sequence[ChangeDto]) -> None:
        """새 스냅숏을 기준으로 삼고, 앞 신호에만 있던 명제는 닫힌 것으로 남깁니다.

        앞 신호가 닫은 명제는 뒤 스냅숏에 없습니다. 빼면 그 명제의 판을 몰라 끝점 반응을 못 냅니다.
        """
        present = {item.id for item in snapshot.proposals}
        earlier = tuple(
            replace(item, closed=True) for item in self.snapshot.proposals if item.id not in present
        )
        self.snapshot = replace(snapshot, proposals=(*snapshot.proposals, *earlier))
        for change in changes:
            if change.target is not None:
                key = change.target.id.to_string()
                self.changes.pop(key, None)
                self.changes[key] = change

    async def take(self) -> tuple[LiveSnapshotDto, Sequence[ChangeDto]]:
        return self.snapshot, tuple(self.changes.values())


class LiveRelationService:
    def __init__(
        self,
        flow: RelationFlow,
        runs: LiveRuns,
        arrivals: RelationQueueRepository,
        leases: RelationClaimRepository,
        *,
        notes_per_tick: int,
        lease_seconds: float,
        backoff_seconds: float,
        backoff_max_seconds: float,
        retry_window_seconds: float,
        failure_limit: int,
        identifier: Callable[[], Tsid] = new_tsid,
        monotonic: Callable[[], float] = time.perf_counter,
    ) -> None:
        """Args:
        lease_seconds: 회의 담당의 길이입니다. 흐름 한 번보다 길어야 남이 도는 중에 넘겨받지 않습니다.
        backoff_seconds: 실패한 회의의 첫 물러남입니다. 실패마다 두 배로 `backoff_max_seconds` 까지 늘어
            장애 동안 판정 호출과 원장 요청을 tick 마다 되풀이하지 않습니다.
        retry_window_seconds: 첫 실패부터 이만큼 지나도 실패하면 버립니다. 끝나지 않는 일시 장애의 안전판입니다.
        failure_limit: 일시 장애가 아닌 오류(결함 따위)를 다시 돌리는 횟수입니다. 넘으면 버립니다 — 창 내내
            되풀이하면 판정 호출을 수십 번 다시 삽니다.
        """
        self._flow = flow
        self._runs = runs
        self._arrivals = arrivals
        self._leases = leases
        self._notes_per_tick = notes_per_tick
        self._lease_seconds = lease_seconds
        self._backoff_seconds = backoff_seconds
        self._backoff_max_seconds = backoff_max_seconds
        self._retry_window_seconds = retry_window_seconds
        self._failure_limit = failure_limit
        self._backoffs: dict[Tsid, _Backoff] = {}
        """회의 → 잇달아 실패한 기록입니다. 흐름이 성공하거나 회의를 버리면 지웁니다."""
        self._abandoned: set[Tsid] = set()
        """버리기로 한 회의입니다. 다음 폴링이 남은 도착을 판정받은 것으로 적습니다."""
        self._ended_unjudged: list[int] = []
        self._identifier = identifier
        self._monotonic = monotonic
        self._running: set[Tsid] = set()
        self._finished: list[RelationRunReport] = []
        self._pending: dict[Tsid, _Pending] = {}
        self._held: dict[Tsid, _Pending] = {}
        """다른 태스크의 담당에 막혀 아직 반응하지 못한 끝점 변화입니다. 다음 tick 이 다시 띄웁니다."""
        self._skipped: Counter[RelationSkip] = Counter()
        self._coalesced = 0
        self._group: TaskGroup | None = None

    @asynccontextmanager
    async def open_slots(self) -> AsyncIterator[None]:
        """워커가 사는 동안 흐름을 띄울 자리를 엽니다. 이 안에서는 신호와 tick 이 흐름을 기다리지 않습니다.

        자리 밖(재생·테스트)에서는 흐름을 끝까지 돌리고 돌아옵니다.
        """
        async with anyio.create_task_group() as group:
            self._group = group
            try:
                yield
            finally:
                self._group = None

    async def start_relations(
        self, snapshot: LiveSnapshotDto, changes: Sequence[ChangeDto]
    ) -> None:
        """적용된 배치의 스냅숏(적용 전)과 원장 변경으로 흐름을 띄웁니다. 실패는 여기서 멈춥니다."""

        note_id = snapshot.note_id
        if note_id in self._running:
            self._coalesced += 1
            _merge(self._pending, snapshot, changes)
            return
        if self._is_backing_off(note_id):
            self._skipped[RelationSkip.BACKOFF] += 1
            _merge(self._held, snapshot, changes)
            return
        if note_id in self._held:
            _merge(self._held, snapshot, changes)
            await self._start(note_id, RelationTrigger.APPLIED, self._held.pop(note_id).take)
            return

        async def given() -> tuple[LiveSnapshotDto, Sequence[ChangeDto]]:
            return snapshot, changes

        await self._start(note_id, RelationTrigger.APPLIED, given)

    async def tick(self) -> RelationTickReport:
        for note_id in [
            note_id
            for note_id in self._held
            if note_id not in self._running and not self._is_backing_off(note_id)
        ]:
            await self._start(note_id, RelationTrigger.APPLIED, self._held.pop(note_id).take)
        try:
            notes = await self._arrivals.find_unjudged_notes(self._notes_per_tick)
        except Exception as error:  # noqa: BLE001 — 다음 tick 이 다시 찾습니다
            return self._drain(type(error).__name__)
        for note in notes:
            if note.ended:
                self._ended_unjudged.append(len(note.propositions))
            if note.note_id in self._abandoned or self._is_past_window(note.note_id):
                await self._settle_note_isolated(note, self._abandon_arrivals)
            elif not note.propositions:
                await self._settle_note_isolated(note, self._drain_judged)
            elif self._is_backing_off(note.note_id):
                self._skipped[RelationSkip.BACKOFF] += 1
            else:
                await self._start(
                    note.note_id,
                    RelationTrigger.POLL,
                    partial(self._load_snapshot_marking_closed, note),
                )
        return self._drain(None)

    async def _settle_note_isolated(
        self, note: UnjudgedNoteDto, settle: Callable[[UnjudgedNoteDto], Awaitable[None]]
    ) -> None:
        """흐름 없이 정리합니다. 실패는 여기서 멈추고 다음 tick 이 같은 회의를 다시 집습니다."""
        try:
            await settle(note)
        except Exception as error:  # noqa: BLE001
            self._finished.append(
                RelationRunReport(
                    note.note_id, RelationTrigger.POLL, 0, error_type=type(error).__name__
                )
            )

    async def _abandon_arrivals(self, note: UnjudgedNoteDto) -> None:
        """버리기로 한 회의의 남은 도착을 판정받은 것으로 적고 판정 대기 표시를 지웁니다."""
        if note.propositions:
            await self._arrivals.save_judged(note.note_id, sorted(note.propositions))
            self._skipped[RelationSkip.EXHAUSTED] += 1
        await self._arrivals.mark_drained(note.note_id, note.mark)
        self._backoffs.pop(note.note_id, None)
        self._abandoned.discard(note.note_id)

    async def _drain_judged(self, note: UnjudgedNoteDto) -> None:
        """다 판정한 회의의 표시만 지웁니다. 붙잡힌 끝점 변화의 물러남은 그대로 둡니다."""
        await self._arrivals.mark_drained(note.note_id, note.mark)
        if note.note_id not in self._held:
            self._backoffs.pop(note.note_id, None)

    def _is_backing_off(self, note_id: Tsid) -> bool:
        backoff = self._backoffs.get(note_id)
        return backoff is not None and self._monotonic() < backoff.retry_at

    def _is_past_window(self, note_id: Tsid) -> bool:
        backoff = self._backoffs.get(note_id)
        elapsed = None if backoff is None else self._monotonic() - backoff.first_failed_at
        return elapsed is not None and elapsed >= self._retry_window_seconds

    def _drain(self, find_error_type: str | None) -> RelationTickReport:
        finished, self._finished = self._finished, []
        skipped, self._skipped = dict(self._skipped), Counter()
        coalesced, self._coalesced = self._coalesced, 0
        ended, self._ended_unjudged = tuple(self._ended_unjudged), []
        return RelationTickReport(tuple(finished), skipped, coalesced, find_error_type, ended)

    async def _start(
        self,
        note_id: Tsid,
        trigger: RelationTrigger,
        source: Callable[[], Awaitable[tuple[LiveSnapshotDto, Sequence[ChangeDto]]]],
    ) -> None:
        if note_id in self._running:
            self._skipped[RelationSkip.RUNNING] += 1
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
        source: Callable[[], Awaitable[tuple[LiveSnapshotDto, Sequence[ChangeDto]]]],
    ) -> None:
        """흐름을 끝까지 돌리고, 도는 동안 합쳐 둔 신호가 있으면 한 번 더 돌립니다. 회의는 그동안 내내 잡혀 있습니다.

        앞 흐름이 실패해 물러나는 중이면 합쳐 둔 신호를 바로 돌리지 않고 붙잡아 둡니다. 물러남이 끝난 tick 이 띄웁니다.
        """
        try:
            await self._run_once(note_id, trigger, source)
            while (pending := self._pending.pop(note_id, None)) is not None:
                if self._is_backing_off(note_id):
                    _merge(self._held, *await pending.take())
                    break
                await self._run_once(note_id, RelationTrigger.APPLIED, pending.take)
        finally:
            self._pending.pop(note_id, None)
            self._running.discard(note_id)

    async def _run_once(
        self,
        note_id: Tsid,
        trigger: RelationTrigger,
        source: Callable[[], Awaitable[tuple[LiveSnapshotDto, Sequence[ChangeDto]]]],
    ) -> None:
        """흐름 하나를 돌립니다. **실패는 여기서 멈춥니다** — 다른 회의와 분류 cycle 은 계속 돕니다.

        남이 담당을 쥔 회의는 판정하지 않고 건너뜁니다. 담당에 막히거나 실패한 흐름의
        끝점 변화는 합쳐 두었다가 다음 tick 이 다시 띄웁니다.
        """
        started = self._monotonic()
        counts: RelationCountsDto | None = None
        error_type: str | None = None
        given: tuple[LiveSnapshotDto, Sequence[ChangeDto]] | None = None
        try:
            given = snapshot, changes = await source()
            owner = self._identifier()
            if not await self._leases.claim(note_id, owner, self._lease_seconds):
                self._skipped[RelationSkip.LEASED] += 1
                if changes:
                    _merge(self._held, snapshot, changes)
                return
            try:
                counts = await self._flow.run_relations(snapshot, changes)
            finally:
                await self._leases.unclaim(note_id, owner)
            self._backoffs.pop(note_id, None)
            self._abandoned.discard(note_id)
        except Exception as error:  # noqa: BLE001
            error_type = type(error).__name__
            await self._record_failure(note_id, error, given)
        elapsed = max(0, round((self._monotonic() - started) * 1000))
        self._finished.append(RelationRunReport(note_id, trigger, elapsed, counts, error_type))

    async def _record_failure(
        self,
        note_id: Tsid,
        error: Exception,
        given: tuple[LiveSnapshotDto, Sequence[ChangeDto]] | None,
    ) -> None:
        """실패를 회의의 물러남에 적고 끝점 변화를 붙잡아 둡니다. 더 돌릴 까닭이 없으면 회의를 버립니다."""
        changes = None if given is None or not given[1] else given
        backoff = self._back_off(note_id, error)
        if (
            isinstance(error, RelationLedgerRejectedError)
            or backoff.faults >= self._failure_limit
            or self._is_past_window(note_id)
        ):
            if self._abandon(note_id) or changes is not None:
                self._skipped[RelationSkip.EXHAUSTED] += 1
            return
        await self._defer_mark_isolated(note_id)
        if changes is not None:
            _merge(self._held, *changes)

    def _back_off(self, note_id: Tsid, error: Exception) -> _Backoff:
        now = self._monotonic()
        backoff = self._backoffs.setdefault(note_id, _Backoff(0, now, now))
        backoff.failures += 1
        backoff.faults += not isinstance(error, _TRANSIENT)
        backoff.retry_at = now + reprocess_delay_seconds(
            backoff.failures, self._backoff_seconds, self._backoff_max_seconds
        )
        return backoff

    def _abandon(self, note_id: Tsid) -> bool:
        """붙잡힌 끝점 변화를 버리고, 다음 폴링이 남은 도착을 판정받은 것으로 적게 합니다.

        Returns:
            버린 끝점 변화가 있었나입니다.
        """
        self._backoffs.pop(note_id, None)
        self._abandoned.add(note_id)
        return self._held.pop(note_id, None) is not None

    async def _defer_mark_isolated(self, note_id: Tsid) -> None:
        """판정 대기 순서를 미룹니다. 못 미뤄도 순서만 늦을 뿐이라 흐름의 실패 보고로 충분합니다."""
        try:
            await self._arrivals.defer_mark(note_id)
        except Exception:  # noqa: BLE001 — 다음 실패가 다시 미룹니다
            logger.warning(
                "실시간 관계 판정 대기 순서 미루기 실패: note_id=%s", note_id, exc_info=True
            )

    async def _load_snapshot_marking_closed(
        self, note: UnjudgedNoteDto
    ) -> tuple[LiveSnapshotDto, Sequence[ChangeDto]]:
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
            await self._arrivals.save_judged(note.note_id, closed)
        return snapshot, ()


_TRANSIENT = (
    RelationLedgerError,
    LiveRetryableError,
    StorageUnavailableError,
    StorageTimeoutError,
    TimeoutError,
    ConnectionError,
)
"""물러나며 기다리면 지나가는 실패입니다. 원장 거절은 `RelationLedgerError` 이지만 먼저 가려 버립니다."""


def _merge(
    store: dict[Tsid, _Pending], snapshot: LiveSnapshotDto, changes: Sequence[ChangeDto]
) -> None:
    """회의별로 합쳐 둔 신호에 이 신호를 더합니다."""
    if (pending := store.get(snapshot.note_id)) is None:
        store[snapshot.note_id] = pending = _Pending(snapshot)
    pending.add(snapshot, changes)
