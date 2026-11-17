"""잠근 회의 하나를 열린 시도 회수나 새 시도로 끌고 갑니다."""

import logging
from dataclasses import replace
from datetime import datetime

from heymoa.application.dto.live.dispatch import AttemptDto, LiveProgressDto
from heymoa.application.dto.live.segments import SegmentPageDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.errors import (
    LiveAuthError,
    LiveContractError,
    LiveRetryableError,
    LiveSnapshotStoppedError,
)
from heymoa.application.policies.live_batching import BatchSelection, BatchThresholds
from heymoa.application.services.live_dispatch.intake.discovery import DiscoveredNote
from heymoa.application.services.live_dispatch.intake.idle_notes import is_reawakened
from heymoa.application.services.live_dispatch.intake.note_intake_service import (
    Intake,
    NoteIntakeService,
)
from heymoa.application.services.live_dispatch.intake.screening import NoteScreen, discovery_error
from heymoa.application.services.live_dispatch.outcomes import lane_status_for
from heymoa.application.services.live_dispatch.reports import (
    DispatchNoteReport,
    DispatchTimings,
)
from heymoa.application.services.live_dispatch.tick.dependencies import (
    DispatchClocks,
    DispatchPolicy,
    DispatchPorts,
    build_attempt_executor,
)
from heymoa.application.services.live_dispatch.tick.open_attempts import OpenAttempts
from heymoa.application.services.live_dispatch.validation import ExpectedSnapshot, validate_page
from heymoa.domain.value_objects.live_dispatch import LaneStatus, delivery_phase

__all__ = ["NoteTick"]

logger = logging.getLogger(__name__)

_LANE_BLOCKING = (LiveSnapshotStoppedError, LiveAuthError, LiveContractError)
"""전사를 읽다 만나면 lane 을 세우는 실패입니다. 다시 읽어도 같은 답이 옵니다."""


class NoteTick:
    """잠근 회의 하나를 봅니다. 열린 시도가 있으면 회수하고, 없으면 전사를 읽어 시도를 엽니다."""

    def __init__(
        self,
        ports: DispatchPorts,
        policy: DispatchPolicy,
        clocks: DispatchClocks,
        open_attempts: OpenAttempts,
        screen: NoteScreen,
    ) -> None:
        lane = policy.lane
        self._source = ports.source
        self._repository = ports.repository
        self._tokenizer = ports.tokenizer
        self._gate = BatchThresholds.from_policy(lane.gate)
        self._lane_limit = lane.delivery_limit
        self._clock = clocks.clock
        self._monotonic = clocks.monotonic
        self._new_run_key = clocks.run_key_factory
        self._open = open_attempts
        self._screen = screen
        self._intake = NoteIntakeService(ports.source, ports.repository, lane, clocks.clock)
        self._executor = build_attempt_executor(ports, policy, clocks)

    async def tick_note(
        self, candidate: DiscoveredNote, timings: DispatchTimings
    ) -> DispatchNoteReport:
        """잠근 회의 하나를 이번 tick 에서 갈 수 있는 데까지 끌고 갑니다."""
        state = await self._repository.find_state_by_note_id(candidate.note_id)
        if is_reawakened(candidate, state):
            state = replace(
                state, progress=await self._repository.update_lane_active(candidate.note_id)
            )
        progress = state.progress
        if progress is not None and progress.lane_status is not LaneStatus.ACTIVE:
            return DispatchNoteReport(candidate.note_id, lane_status=progress.lane_status)
        error = discovery_error(candidate, progress)
        if error is not None:
            await self._block_lane(candidate.note_id, LaneStatus.BLOCKED_CONTRACT, error)
            return DispatchNoteReport(candidate.note_id, lane_status=LaneStatus.BLOCKED_CONTRACT)
        if candidate.is_open_after_boundary(progress):
            checked = await self._confirm_ended(candidate.note_id, progress, timings)
            if checked is not None:
                return checked
            candidate = DiscoveredNote(candidate.note_id, None)
        if state.attempt is not None:
            return await self._recover_attempt(candidate.note_id, state.attempt, timings)
        return await self._start_attempt(
            candidate,
            progress or LiveProgressDto(candidate.note_id, 0, None),
            timings,
            waiting_due=state.waiting_due,
        )

    async def _recover_attempt(
        self, note_id: Tsid, attempt: AttemptDto, timings: DispatchTimings
    ) -> DispatchNoteReport:
        """남겨진 열린 시도를 회수합니다. 다른 태스크가 처리 중이면 건너뜁니다."""
        if self._open.is_held_elsewhere(attempt):
            return _missed(note_id, "열린 시도가 있습니다")
        outcome = await self._executor.recover_attempt(attempt, timings)
        self._open.record_outcome(attempt, outcome)
        return DispatchNoteReport.from_outcome(attempt, None, outcome)

    async def _start_attempt(
        self,
        candidate: DiscoveredNote,
        progress: LiveProgressDto,
        timings: DispatchTimings,
        *,
        waiting_due: bool,
    ) -> DispatchNoteReport:
        note_id = candidate.note_id
        read_new = self._screen.reads_new(candidate, progress)
        self._screen.forget_waiting(note_id)
        taken = await self._take(
            note_id, progress, timings, read_new=read_new, waiting_due=waiting_due
        )
        if isinstance(taken, DispatchNoteReport):
            return taken
        progress, intake = taken
        if intake is None:
            return DispatchNoteReport(note_id)
        try:
            now = self._clock()
            selection = self._gate.select(intake.page, now, self._tokenizer)
        except ValueError as error:
            await self._block_lane(note_id, LaneStatus.BLOCKED_CONTRACT, error)
            return DispatchNoteReport(note_id, lane_status=LaneStatus.BLOCKED_CONTRACT)
        if selection is None:
            self._record_waiting(candidate, progress, intake)
            return DispatchNoteReport(note_id)
        return await self._open_attempt(note_id, progress, intake.page, selection, now, timings)

    def _record_waiting(
        self, candidate: DiscoveredNote, progress: LiveProgressDto, intake: Intake
    ) -> None:
        """배치가 서지 않은 새 꼬리를 다음 tick 이 다시 읽지 않게 적습니다."""
        page = intake.page
        if candidate.discovery is None or not page.segments or intake.reprocess:
            return
        self._screen.record_waiting(
            candidate.note_id,
            self._gate.waiting_tail(
                page, progress.watermark_sequence, candidate.discovery.max_sequence
            ),
        )

    async def _open_attempt(
        self,
        note_id: Tsid,
        progress: LiveProgressDto,
        page: SegmentPageDto,
        selection: BatchSelection,
        now: datetime,
        timings: DispatchTimings,
    ) -> DispatchNoteReport:
        """고른 배치로 시도를 열고 돌립니다."""
        timings.batch_wait_ms = max(
            0,
            round((now - selection.segments[0].finalized_at).total_seconds() * 1000),
        )
        attempt = await self._new_attempt(note_id, selection)
        minimum = page.segments[-1].sequence if page.segments else attempt.to_sequence
        expected = ExpectedSnapshot(progress.boundary_sequence, minimum)
        self._open.record_open(attempt)
        outcome = await self._executor.execute_attempt(attempt, expected, timings)
        self._open.record_outcome(attempt, outcome)
        if outcome is None:
            return _missed(note_id, "시도를 먼저 연 태스크가 있습니다")
        return replace(
            DispatchNoteReport.from_outcome(attempt, selection.gate, outcome),
            delivery=delivery_phase(attempt.delivery_count, self._lane_limit),
        )

    async def _new_attempt(self, note_id: Tsid, selection: BatchSelection) -> AttemptDto:
        """고른 배치의 시도를 만듭니다. 이 구간을 몇 번째 드는지 셉니다."""
        from_sequence = selection.segments[0].sequence
        return AttemptDto(
            self._new_run_key(),
            note_id,
            from_sequence,
            selection.segments[-1].sequence,
            delivery_count=await self._repository.count_deliveries_by_note_id(
                note_id, from_sequence
            )
            + 1,
        )

    async def _take(
        self,
        note_id: Tsid,
        progress: LiveProgressDto,
        timings: DispatchTimings,
        *,
        read_new: bool,
        waiting_due: bool,
    ) -> tuple[LiveProgressDto, Intake | None] | DispatchNoteReport:
        """이번 tick 에 들 전사를 가져옵니다. 계약 위반이면 lane 을 세웁니다."""
        try:
            with timings.measure("segments_fetch_ms", self._monotonic):
                intake = await self._intake.take(
                    note_id, progress, read_new=read_new, waiting_due=waiting_due
                )
            if intake is None:
                return progress, None
            if not intake.reprocess:
                validate_page(note_id, intake.page, progress)
            if progress.boundary_sequence is None and intake.page.boundary_sequence is not None:
                progress = await self._executor.save_boundary(
                    note_id, intake.page.boundary_sequence
                )
            return progress, intake
        except LiveRetryableError as error:
            return DispatchNoteReport(note_id, error_type=type(error).__name__)
        except _LANE_BLOCKING as error:
            return await self._block_lane_report(note_id, lane_status_for(error), error)

    async def _confirm_ended(
        self, note_id: Tsid, progress: LiveProgressDto | None, timings: DispatchTimings
    ) -> DispatchNoteReport | None:
        """경계를 저장했는데 목록이 끝나지 않았다고 하면 정본 `/transcript` 로 확인합니다.

        정본도 끝나지 않았다고 하면 계약 위반이라 lane 을 세웁니다.
        """
        progress = progress or LiveProgressDto(note_id, 0, None)
        try:
            with timings.measure("segments_fetch_ms", self._monotonic):
                page = await self._source.load_segments(
                    note_id, after_sequence=progress.watermark_sequence
                )
            validate_page(note_id, page, progress)
        except LiveRetryableError as error:
            return DispatchNoteReport(note_id, error_type=type(error).__name__)
        except _LANE_BLOCKING as error:
            return await self._block_lane_report(note_id, lane_status_for(error), error)
        return None

    async def _block_lane_report(
        self, note_id: Tsid, status: LaneStatus, error: BaseException
    ) -> DispatchNoteReport:
        await self._block_lane(note_id, status, error)
        return DispatchNoteReport(note_id, lane_status=status, error_type=type(error).__name__)

    async def _block_lane(self, note_id: Tsid, status: LaneStatus, error: BaseException) -> None:
        await self._repository.update_lane_blocked(
            note_id, status=status, failure=type(error).__name__
        )


def _missed(note_id: Tsid, reason: str) -> DispatchNoteReport:
    """다른 태스크가 처리 중이라 멈춘 회의의 보고를 만듭니다."""
    logger.info("다른 태스크가 처리 중인 회의라 건너뜁니다: note_id=%s reason=%s", note_id, reason)
    return DispatchNoteReport(note_id, lock_missed=True)
