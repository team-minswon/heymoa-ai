"""한 tick 이 회의들을 어디까지 끌고 갔는지 판정합니다."""

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Callable, Iterable
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import timedelta

import anyio
from anyio.abc import TaskGroup

from heymoa.application.dto.live.dispatch import LiveNoteStateDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.errors import LiveAttemptGoneError
from heymoa.application.services.failure_sites import failure_where
from heymoa.application.services.live_dispatch.intake.discovery import (
    DiscoveredNote,
    Discovery,
    discover_notes,
)
from heymoa.application.services.live_dispatch.intake.idle_notes import IdleNotes
from heymoa.application.services.live_dispatch.intake.screening import NoteScreen
from heymoa.application.services.live_dispatch.reports import (
    DispatchNoteReport,
    DispatchTickReport,
    DispatchTimings,
)
from heymoa.application.services.live_dispatch.tick.dependencies import (
    DispatchClocks,
    DispatchPolicy,
    DispatchPorts,
)
from heymoa.application.services.live_dispatch.tick.note_tick import NoteTick
from heymoa.application.services.live_dispatch.tick.open_attempts import OpenAttempts
from heymoa.application.services.repeated_failures import (
    FailureStreaks,
    RepeatedFailureLog,
    level_by_transience,
)
from heymoa.application.services.task_groups import unwrap_error
from heymoa.domain.value_objects.live_dispatch import LaneStatus

__all__ = ["LiveDispatchService"]

logger = logging.getLogger(__name__)

_NO_STATE = LiveNoteStateDto(None, None)


_QUIET_SECONDS = 60.0
"""목록 실패가 이만큼 없으면 한 번의 장애가 끝난 것으로 보고 회복 줄을 냅니다. 로그 모양만 정합니다."""


class _FoldedLog:
    """목록 실패를 장애 하나에 첫 줄과 회복 줄 두 줄로 남깁니다.

    `_QUIET_SECONDS` 동안 실패가 없어야 회복 줄(횟수·지속 시간)을 냅니다.
    """

    def __init__(self, monotonic: Callable[[], float] = time.monotonic) -> None:
        self._streaks = FailureStreaks(level_of=level_by_transience, monotonic=monotonic)

    def __call__(self, message: str, error: Exception | None) -> None:
        if error is None:
            settled = self._streaks.settle(_DISCOVERY, quiet_seconds=_QUIET_SECONDS)
            if settled is not None:
                logger.info(
                    "실시간 discovery 가 회복했습니다: error_type=%s failures=%d seconds=%d",
                    settled.error_type,
                    settled.failures,
                    round(settled.seconds),
                )
            return
        line = self._streaks.count_failure(_DISCOVERY, error)
        if line is not None:
            logger.log(
                line.level,
                "%s: error_type=%s %s",
                message,
                type(error).__name__,
                failure_where(error),
            )


_DISCOVERY = "discovery"
_STATES = "states"


class LiveDispatchService:
    """tick 하나를 discovery → 거르기 → 열린 시도 회수 → 전사 읽기 → batch 게이트 → 시도 열기 →
    스냅샷 → 분류 → apply 순서로 돌립니다.

    모델을 부르기 전에 시도를 열고, 이미 열린 시도가 있으면 그 회의는 다른 태스크가 처리 중이라 멈춥니다.
    """

    def __init__(
        self, ports: DispatchPorts, policy: DispatchPolicy, clocks: DispatchClocks | None = None
    ) -> None:
        clocks = clocks or DispatchClocks()
        lane = policy.lane
        self._ports = ports
        self._clock = clocks.clock
        self._monotonic = clocks.monotonic
        self._limiter = anyio.CapacityLimiter(lane.max_concurrency)
        self._isolated = RepeatedFailureLog(
            logger,
            "실시간 note 처리를 격리했습니다",
            level_of=level_by_transience,
            monotonic=clocks.monotonic,
        )
        self._discovery_log = _FoldedLog()
        self._states_log = RepeatedFailureLog(
            logger,
            "잠그기 전 상태를 못 읽어 회의마다 잠급니다",
            level_of=lambda _: logging.WARNING,
            monotonic=clocks.monotonic,
        )
        self._idle = IdleNotes(timedelta(seconds=lane.idle_lane_stop_seconds))
        self._inflight: set[Tsid] = set()
        self._finished: list[DispatchNoteReport] = []
        self._group: TaskGroup | None = None
        self._open = OpenAttempts(clocks.clock, timedelta(seconds=lane.attempt_stale_seconds))
        self._screen = NoteScreen(clocks.clock)
        self._note = NoteTick(ports, policy, clocks, self._open, self._screen)

    async def resume_auth_blocked(self) -> int:
        """자격 증명 문제로 멈춘 lane 을 기동 때 한 번 풉니다."""
        return len(await self._ports.repository.update_auth_blocked_lanes_active())

    @asynccontextmanager
    async def open_slots(self) -> AsyncIterator[None]:
        """워커가 사는 동안 cycle 을 받아 둘 자리를 엽니다. 이 안에서는 tick 이 회의를 기다리지 않습니다.

        자리 밖에서는 tick 마다 자리를 열고 닫아 그 tick 의 회의가 끝날 때까지 기다립니다.
        종료 때 처리 중인 cycle 은 취소됩니다.
        """
        async with anyio.create_task_group() as group:
            self._group = group
            try:
                yield
            finally:
                self._group = None

    async def tick(self) -> DispatchTickReport:
        discovered = await discover_notes(
            self._ports.source,
            self._ports.repository,
            self._discovery_log,
        )
        if discovered is None:
            return DispatchTickReport(discovery_blocked=True)
        self._retain_listed(discovered)
        candidates = self._pick_candidates(discovered.notes)
        states = await self._load_states(candidates) if candidates else {}
        await self._run_notes(candidates, states)
        finished, self._finished = self._finished, []
        return DispatchTickReport(tuple(finished), discovery_error_type=discovered.error_type)

    def _retain_listed(self, discovered: Discovery) -> None:
        """목록에서 빠진 회의의 기억을 버립니다. 목록이 실패를 삼켰으면 열린 시도와 격리 기억은 둡니다."""
        listed = {candidate.note_id for candidate in discovered.notes}
        self._screen.retain(listed)
        self._idle.retain(listed)
        if discovered.error_type is None:
            self._isolated.retain(str(candidate.note_id) for candidate in discovered.notes)
            self._open.retain(listed)

    def _pick_candidates(self, notes: Iterable[DiscoveredNote]) -> tuple[DiscoveredNote, ...]:
        """처리 중이 아니고 쉬지 않는 회의를 고릅니다. 쉬는 회의는 바로 보고에 넣습니다."""
        now = self._clock()
        fresh = [candidate for candidate in notes if candidate.note_id not in self._inflight]
        idle = {c.note_id for c in fresh if self._idle.is_idle(c, now)}
        self._finished += (DispatchNoteReport(note_id) for note_id in idle)
        return tuple(candidate for candidate in fresh if candidate.note_id not in idle)

    async def _run_notes(
        self,
        candidates: tuple[DiscoveredNote, ...],
        states: dict[Tsid, LiveNoteStateDto] | None,
    ) -> None:
        """열린 자리가 있으면 거기에 회의를 맡기고, 없으면 이 tick 의 회의가 끝날 때까지 기다립니다."""
        if self._group is not None:
            self._start_notes(self._group, candidates, states)
            return
        try:
            async with anyio.create_task_group() as group:
                self._start_notes(group, candidates, states)
        except BaseExceptionGroup as group_error:
            raise unwrap_error(group_error) from None

    def _start_notes(
        self,
        group: TaskGroup,
        candidates: tuple[DiscoveredNote, ...],
        states: dict[Tsid, LiveNoteStateDto] | None,
    ) -> None:
        for candidate in candidates:
            state = None if states is None else states.get(candidate.note_id, _NO_STATE)
            if state is not None and self._open.is_held_elsewhere(state.attempt):
                continue
            self._inflight.add(candidate.note_id)
            group.start_soon(self._tick_note_isolated, candidate, state)

    async def _tick_note_isolated(
        self, candidate: DiscoveredNote, state: LiveNoteStateDto | None
    ) -> None:
        """회의 하나를 끝까지 봅니다. 실패는 이 회의에서 멈춥니다.

        바깥의 취소(종료)는 그대로 올리고, 안에서 올라온 취소는 이 회의의 오류로 보고합니다.
        apply 를 보낸 뒤 취소되면 시도를 열어 두어 다음 tick 이 서버에 결과를 되묻습니다.
        """
        timings = DispatchTimings()
        try:
            report = await self._tick_note_reported(candidate, state, timings)
        finally:
            self._inflight.discard(candidate.note_id)
        self._finished.append(replace(report, timings=timings))

    async def _tick_note_reported(
        self, candidate: DiscoveredNote, state: LiveNoteStateDto | None, timings: DispatchTimings
    ) -> DispatchNoteReport:
        try:
            idle = None if state is None else self._screen.idle_report(candidate, state)
            if idle is not None and state is not None:
                report = await self._rest_note(candidate, state, idle)
            else:
                self._idle.forget(candidate.note_id)
                async with self._limiter:
                    with timings.measure("total_ms", self._monotonic):
                        report = await self._note.tick_note(candidate, timings)
            if report.lane_status is LaneStatus.STOPPED_NOT_FOUND:
                deleted = await self._ports.deleted_notes.delete_if_marked(candidate.note_id)
                report = replace(report, note_deleted=deleted)
            if not report.lock_missed and report.error_type is None:
                self._isolated.clear(str(candidate.note_id))
        except anyio.get_cancelled_exc_class() as error:
            if _cancelled_from_outside():
                raise
            report = DispatchNoteReport(candidate.note_id, error_type=type(error).__name__)
        except LiveAttemptGoneError as error:
            report = await self._report_gone(candidate.note_id, error)
        except Exception as error:  # noqa: BLE001
            report = self._isolate(candidate.note_id, error)
        return report

    async def _report_gone(self, note_id: Tsid, error: LiveAttemptGoneError) -> DispatchNoteReport:
        """닫으려던 시도를 노트 삭제 정리가 먼저 지웠으면 실패가 아니라 지운 노트입니다."""
        try:
            deleted = await self._ports.deleted_notes.delete_if_marked(note_id)
        except Exception as failure:  # noqa: BLE001
            return self._isolate(note_id, failure)
        if not deleted:
            return self._isolate(note_id, error)
        self._isolated.clear(str(note_id))
        return DispatchNoteReport(
            note_id, lane_status=LaneStatus.STOPPED_NOT_FOUND, note_deleted=True
        )

    def _isolate(self, note_id: Tsid, error: Exception) -> DispatchNoteReport:
        note = str(note_id)
        self._isolated.record(note, error, note_id=note)
        return DispatchNoteReport(note_id, error_type=type(error).__name__)

    async def _rest_note(
        self, candidate: DiscoveredNote, state: LiveNoteStateDto, idle: DispatchNoteReport
    ) -> DispatchNoteReport:
        """쉬는 회의를 기억하고, 서버가 끝을 알리지 않은 채 오래 멈췄으면 멈춘 lane 으로 내립니다."""
        if not self._idle.is_stalled(candidate, state, self._clock()):
            self._idle.remember(candidate, state)
            return idle
        self._idle.forget(candidate.note_id)
        progress = state.progress
        stopped = progress is not None and await self._ports.repository.update_lane_idle(
            candidate.note_id,
            progress.watermark_sequence,
            "전사가 멈춘 채 회의 끝이 오지 않았습니다",
        )
        return (
            DispatchNoteReport(candidate.note_id, lane_status=LaneStatus.STOPPED_IDLE)
            if stopped
            else idle
        )

    async def _load_states(
        self, candidates: tuple[DiscoveredNote, ...]
    ) -> dict[Tsid, LiveNoteStateDto] | None:
        """잠그기 전에 거를 상태를 읽습니다.

        Returns:
            회의별 상태입니다. 읽지 못하면 `None` 이고, 그때는 전부 잠가서 회의마다 봅니다.
        """
        try:
            states = await self._ports.repository.find_states_by_note_ids(
                [candidate.note_id for candidate in candidates]
            )
        except Exception as error:  # noqa: BLE001
            self._states_log.record(_STATES, error)
            return None
        self._states_log.clear(_STATES)
        return states


def _cancelled_from_outside() -> bool:
    """이 태스크를 바깥(종료·자리 닫기)에서 취소했는지 봅니다."""
    task = asyncio.current_task()
    return task is not None and task.cancelling() > 0
