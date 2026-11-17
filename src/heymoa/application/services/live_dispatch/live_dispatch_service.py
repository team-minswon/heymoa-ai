"""한 tick 이 회의들을 어디까지 끌고 갔는지 판정합니다."""

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

import anyio
from anyio.abc import TaskGroup

from heymoa.application.dto.live.dispatch import AttemptDto, LiveNoteStateDto, LiveProgressDto
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.deleted_notes import DeletedNoteRepository
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.errors import (
    LiveAuthError,
    LiveContractError,
    LiveRetryableError,
    LiveSnapshotStoppedError,
)
from heymoa.application.interfaces.live.judge import PropositionJudge
from heymoa.application.interfaces.live.payloads import ApplyRequestWriter
from heymoa.application.interfaces.live.progress import LiveProgressRepository
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.interfaces.live.source import LiveSource
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.interfaces.proposal_index import ProposalIndexWriter
from heymoa.application.interfaces.relations import RelationProgress
from heymoa.application.interfaces.transcript_units import TranscriptUnitRepository
from heymoa.application.policies.judgement import JudgementPolicy
from heymoa.application.policies.live_batching import WaitingTail, select_batch
from heymoa.application.policies.runtime import BatchGatePolicy, LiveLanePolicy
from heymoa.application.services.failure_sites import failure_where
from heymoa.application.services.live_dispatch.cycle import AttemptExecutor
from heymoa.application.services.live_dispatch.intake.discovery import (
    DiscoveredNote,
    discover_notes,
)
from heymoa.application.services.live_dispatch.intake.idle_notes import IdleNotes, is_reawakened
from heymoa.application.services.live_dispatch.intake.note_intake_service import (
    Intake,
    NoteIntakeService,
)
from heymoa.application.services.live_dispatch.outcomes import lane_status_for
from heymoa.application.services.live_dispatch.reports import (
    DispatchExecutionReport,
    DispatchNoteReport,
    DispatchTickReport,
    DispatchTimings,
)
from heymoa.application.services.live_dispatch.validation import (
    ExpectedSnapshot,
    validate_page,
    validate_stored_boundary,
)
from heymoa.application.services.repeated_failures import (
    FailureStreaks,
    RepeatedFailureLog,
    level_by_transience,
)
from heymoa.application.services.task_groups import unwrap_error
from heymoa.domain.value_objects.live_batching import BatchGate
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus, delivery_phase

__all__ = ["LiveDispatchService"]

logger = logging.getLogger(__name__)

_NO_STATE = LiveNoteStateDto(None, None)

_LANE_BLOCKING = (LiveSnapshotStoppedError, LiveAuthError, LiveContractError)
"""전사를 읽다 만나면 lane 을 세우는 실패입니다. 다시 읽어도 같은 답이 옵니다."""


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


@dataclass(frozen=True, slots=True)
class _Dependencies:
    source: LiveSource
    repository: LiveProgressRepository
    tokenizer: TokenCodec
    token_threshold: int
    time_threshold: timedelta
    quiet: timedelta | None


class LiveDispatchService:
    """tick 하나를 discovery → 거르기 → 열린 시도 회수 → 전사 읽기 → batch 게이트 → 시도 열기 →
    스냅샷 → 분류 → apply 순서로 돌립니다.

    모델을 부르기 전에 시도를 열고, 이미 열린 시도가 있으면 그 회의는 다른 태스크가 처리 중이라 멈춥니다.
    """

    def __init__(
        self,
        source: LiveSource,
        runs: LiveRuns,
        classifier: ContextClassifier,
        writer: ApplyRequestWriter,
        repository: LiveProgressRepository,
        tokenizer: TokenCodec,
        units: TranscriptUnitRepository,
        index: ProposalIndexWriter,
        *,
        judge: PropositionJudge | None = None,
        judgement: JudgementPolicy,
        deleted_notes: DeletedNoteRepository,
        clock: Callable[[], datetime] | None = None,
        monotonic: Callable[[], float] = time.perf_counter,
        run_key_factory: Callable[[], Tsid] = new_tsid,
        enabled: bool = True,
        lane: LiveLanePolicy,
        gate: BatchGatePolicy,
        max_concurrency: int,
        context_lines: int,
        endpoints: RelationProgress | None = None,
    ) -> None:
        self._deps = _Dependencies(
            source,
            repository,
            tokenizer,
            gate.token_threshold,
            timedelta(seconds=gate.time_threshold_seconds),
            None if gate.quiet_seconds is None else timedelta(seconds=gate.quiet_seconds),
        )
        self._deleted = deleted_notes
        self._clock = clock or (lambda: datetime.now(UTC))
        self._monotonic = monotonic
        self._new_run_key = run_key_factory
        self._enabled = enabled
        self._lane_limit = lane.delivery_limit
        self._stale_after = timedelta(seconds=lane.attempt_stale_seconds)
        self._left_open: dict[Tsid, Tsid] = {}
        self._limiter = anyio.CapacityLimiter(max_concurrency)
        self._isolated = RepeatedFailureLog(
            logger,
            "실시간 note 처리를 격리했습니다",
            level_of=level_by_transience,
            monotonic=monotonic,
        )
        self._discovery_log = _FoldedLog()
        self._states_log = RepeatedFailureLog(
            logger,
            "잠그기 전 상태를 못 읽어 회의마다 잠급니다",
            level_of=lambda _: logging.WARNING,
            monotonic=monotonic,
        )
        self._waiting: dict[Tsid, WaitingTail] = {}
        self._idle = IdleNotes(timedelta(seconds=lane.idle_lane_stop_seconds))
        self._inflight: set[Tsid] = set()
        self._finished: list[DispatchNoteReport] = []
        self._group: TaskGroup | None = None
        self._intake = NoteIntakeService(source, repository, lane, self._clock)
        self._executor = AttemptExecutor(
            runs,
            classifier,
            writer,
            repository,
            units,
            index,
            judge,
            judgement,
            self._clock,
            monotonic,
            lane,
            endpoints,
            context_lines,
            run_key_factory=run_key_factory,
        )

    async def resume_auth_blocked(self) -> int:
        """자격 증명 문제로 멈춘 lane 을 기동 때 한 번 풉니다."""
        if not self._enabled:
            return 0
        return len(await self._deps.repository.update_auth_blocked_lanes_active())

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
        if not self._enabled:
            return DispatchTickReport()
        discovered = await discover_notes(
            self._deps.source,
            self._deps.repository,
            self._discovery_log,
        )
        if discovered is None:
            return DispatchTickReport(discovery_blocked=True)
        listed = {candidate.note_id for candidate in discovered.notes}
        self._waiting = {
            note_id: tail for note_id, tail in self._waiting.items() if note_id in listed
        }
        self._idle.retain(listed)
        if discovered.error_type is None:
            self._isolated.retain(str(candidate.note_id) for candidate in discovered.notes)
            self._left_open = {
                note_id: run_key
                for note_id, run_key in self._left_open.items()
                if note_id in listed
            }
        now = self._clock()
        fresh = [
            candidate for candidate in discovered.notes if candidate.note_id not in self._inflight
        ]
        idle = {c.note_id for c in fresh if self._idle.is_idle(c, now)}
        self._finished += (DispatchNoteReport(note_id) for note_id in idle)
        candidates = tuple(candidate for candidate in fresh if candidate.note_id not in idle)
        states = await self._load_states(candidates) if candidates else {}
        if self._group is not None:
            self._start_notes(self._group, candidates, states)
        else:
            try:
                async with anyio.create_task_group() as group:
                    self._start_notes(group, candidates, states)
            except BaseExceptionGroup as group_error:
                raise unwrap_error(group_error) from None
        finished, self._finished = self._finished, []
        return DispatchTickReport(tuple(finished), discovery_error_type=discovered.error_type)

    def _start_notes(
        self,
        group: TaskGroup,
        candidates: tuple[DiscoveredNote, ...],
        states: dict[Tsid, LiveNoteStateDto] | None,
    ) -> None:
        for candidate in candidates:
            state = None if states is None else states.get(candidate.note_id, _NO_STATE)
            if state is not None and self._held_elsewhere(state.attempt):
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
            idle = None if state is None else self._idle_report(candidate, state)
            if idle is not None and state is not None:
                report = await self._rest_note(candidate, state, idle)
            else:
                self._idle.forget(candidate.note_id)
                async with self._limiter:
                    with timings.measure("total_ms", self._monotonic):
                        report = await self._tick_note(candidate, timings)
            if report.lane_status is LaneStatus.STOPPED_NOT_FOUND:
                deleted = await self._deleted.delete_if_marked(candidate.note_id)
                report = replace(report, note_deleted=deleted)
            if not report.lock_missed and report.error_type is None:
                self._isolated.clear(str(candidate.note_id))
        except anyio.get_cancelled_exc_class() as error:
            if _cancelled_from_outside():
                raise
            report = DispatchNoteReport(candidate.note_id, error_type=type(error).__name__)
        except Exception as error:  # noqa: BLE001
            note = str(candidate.note_id)
            self._isolated.record(note, error, note_id=note)
            report = DispatchNoteReport(candidate.note_id, error_type=type(error).__name__)
        return report

    async def _rest_note(
        self, candidate: DiscoveredNote, state: LiveNoteStateDto, idle: DispatchNoteReport
    ) -> DispatchNoteReport:
        """쉬는 회의를 기억하고, 서버가 끝을 알리지 않은 채 오래 멈췄으면 멈춘 lane 으로 내립니다."""
        if not self._idle.is_stalled(candidate, state, self._clock()):
            self._idle.remember(candidate, state)
            return idle
        self._idle.forget(candidate.note_id)
        progress = state.progress
        stopped = progress is not None and await self._deps.repository.update_lane_idle(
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
            states = await self._deps.repository.find_states_by_note_ids(
                [candidate.note_id for candidate in candidates]
            )
        except Exception as error:  # noqa: BLE001
            self._states_log.record(_STATES, error)
            return None
        self._states_log.clear(_STATES)
        return states

    def _idle_report(
        self, candidate: DiscoveredNote, state: LiveNoteStateDto
    ) -> DispatchNoteReport | None:
        """할 일이 없는 회의면 그 보고를, 잠그고 볼 일이 있으면 `None` 을 돌려줍니다.

        열린 시도나 다시 들 때가 된 대기 칸이 있는 회의는 거르지 않고 잠급니다.
        """
        progress = state.progress
        if is_reawakened(candidate, state):
            return None
        if progress is not None and progress.lane_status is not LaneStatus.ACTIVE:
            return DispatchNoteReport(candidate.note_id, lane_status=progress.lane_status)
        if (
            state.attempt is not None
            or state.waiting_due
            or _discovery_error(candidate, progress) is not None
            or candidate.is_open_after_boundary(progress)
            or self._reads_new(candidate, progress)
        ):
            return None
        return DispatchNoteReport(candidate.note_id)

    def _reads_new(self, candidate: DiscoveredNote, progress: LiveProgressDto | None) -> bool:
        """이번 tick 에 새 전사를 읽을 까닭이 있는지 봅니다."""
        complete = progress is not None and progress.is_complete()
        return not (complete or self._nothing_new(candidate, progress))

    def _nothing_new(self, candidate: DiscoveredNote, progress: LiveProgressDto | None) -> bool:
        """새 전사가 없는지 봅니다. 끝난 회의는 경계를 저장하려면 한 번은 읽어야 해서 새 것이 있다고 봅니다."""
        discovery = candidate.discovery
        if discovery is None:
            return False
        if discovery.meeting_ended:
            return False
        watermark = progress.watermark_sequence if progress is not None else 0
        if not discovery.has_new_since(watermark):
            return True
        tail = self._waiting.get(candidate.note_id)
        return tail is not None and tail.is_waiting(
            watermark, discovery.max_sequence, self._clock()
        )

    async def _tick_note(
        self, candidate: DiscoveredNote, timings: DispatchTimings
    ) -> DispatchNoteReport:
        state = await self._deps.repository.find_state_by_note_id(candidate.note_id)
        if is_reawakened(candidate, state):
            state = replace(
                state, progress=await self._deps.repository.update_lane_active(candidate.note_id)
            )
        progress = state.progress
        if progress is not None and progress.lane_status is not LaneStatus.ACTIVE:
            return DispatchNoteReport(candidate.note_id, lane_status=progress.lane_status)
        error = _discovery_error(candidate, progress)
        if error is not None:
            await self._block_lane(candidate.note_id, LaneStatus.BLOCKED_CONTRACT, error)
            return DispatchNoteReport(candidate.note_id, lane_status=LaneStatus.BLOCKED_CONTRACT)
        if candidate.is_open_after_boundary(progress):
            checked = await self._confirm_ended(candidate.note_id, progress, timings)
            if checked is not None:
                return checked
            candidate = DiscoveredNote(candidate.note_id, None)
        if state.attempt is not None:
            if self._held_elsewhere(state.attempt):
                return self._missed(candidate.note_id, "열린 시도가 있습니다")
            outcome = await self._executor.recover_attempt(state.attempt, timings)
            self._track_open(state.attempt, outcome)
            return _note_report(state.attempt, None, outcome)
        return await self._start_attempt(
            candidate,
            progress or LiveProgressDto(candidate.note_id, 0, None),
            timings,
            waiting_due=state.waiting_due,
        )

    async def _start_attempt(
        self,
        candidate: DiscoveredNote,
        progress: LiveProgressDto,
        timings: DispatchTimings,
        *,
        waiting_due: bool,
    ) -> DispatchNoteReport:
        note_id = candidate.note_id
        read_new = self._reads_new(candidate, progress)
        self._waiting.pop(note_id, None)
        taken = await self._take(
            note_id, progress, timings, read_new=read_new, waiting_due=waiting_due
        )
        if isinstance(taken, DispatchNoteReport):
            return taken
        progress, intake = taken
        if intake is None:
            return DispatchNoteReport(note_id)
        page = intake.page
        try:
            now = self._clock()
            selection = select_batch(
                page,
                now=now,
                tokenizer=self._deps.tokenizer,
                token_threshold=self._deps.token_threshold,
                time_threshold=self._deps.time_threshold,
                quiet=self._deps.quiet,
            )
        except ValueError as error:
            await self._block_lane(note_id, LaneStatus.BLOCKED_CONTRACT, error)
            return DispatchNoteReport(note_id, lane_status=LaneStatus.BLOCKED_CONTRACT)
        if selection is None:
            if candidate.discovery is not None and page.segments and not intake.reprocess:
                self._waiting[note_id] = WaitingTail.after(
                    page,
                    progress.watermark_sequence,
                    candidate.discovery.max_sequence,
                    self._deps.time_threshold,
                    self._deps.quiet,
                )
            return DispatchNoteReport(note_id)
        timings.batch_wait_ms = max(
            0,
            round((now - selection.segments[0].finalized_at).total_seconds() * 1000),
        )
        from_sequence = selection.segments[0].sequence
        attempt = AttemptDto(
            self._new_run_key(),
            note_id,
            from_sequence,
            selection.segments[-1].sequence,
            delivery_count=await self._deps.repository.count_deliveries_by_note_id(
                note_id, from_sequence
            )
            + 1,
        )
        minimum = page.segments[-1].sequence if page.segments else attempt.to_sequence
        expected = ExpectedSnapshot(progress.boundary_sequence, minimum)
        self._left_open[note_id] = attempt.run_key
        outcome = await self._executor.execute_attempt(attempt, expected, timings)
        self._track_open(attempt, outcome)
        if outcome is None:
            return self._missed(note_id, "시도를 먼저 연 태스크가 있습니다")
        return replace(
            _note_report(attempt, selection.gate, outcome),
            delivery=delivery_phase(attempt.delivery_count, self._lane_limit),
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
                page = await self._deps.source.load_segments(
                    note_id, after_sequence=progress.watermark_sequence
                )
            validate_page(note_id, page, progress)
        except LiveRetryableError as error:
            return DispatchNoteReport(note_id, error_type=type(error).__name__)
        except _LANE_BLOCKING as error:
            return await self._block_lane_report(note_id, lane_status_for(error), error)
        return None

    def _track_open(self, attempt: AttemptDto, outcome: DispatchExecutionReport | None) -> None:
        """이 인스턴스가 열어 둔 시도를 기억합니다."""
        if outcome is None or outcome.attempt_status is not AttemptStatus.STARTED:
            self._left_open.pop(attempt.note_id, None)
            return
        self._left_open[attempt.note_id] = outcome.open_run_key or attempt.run_key

    def _held_elsewhere(self, attempt: AttemptDto | None) -> bool:
        """다른 태스크가 이 회의의 시도를 열고 처리 중인지 봅니다.

        오래된 열린 시도와 이 인스턴스가 열어 둔 시도는 남의 것으로 보지 않습니다.
        """
        return (
            attempt is not None
            and self._left_open.get(attempt.note_id) != attempt.run_key
            and not attempt.is_stale(self._clock(), self._stale_after)
        )

    @staticmethod
    def _missed(note_id: Tsid, reason: str) -> DispatchNoteReport:
        """다른 태스크가 처리 중이라 멈춘 회의의 보고를 만듭니다."""
        logger.info(
            "다른 태스크가 처리 중인 회의라 건너뜁니다: note_id=%s reason=%s", note_id, reason
        )
        return DispatchNoteReport(note_id, lock_missed=True)

    async def _block_lane_report(
        self, note_id: Tsid, status: LaneStatus, error: BaseException
    ) -> DispatchNoteReport:
        await self._block_lane(note_id, status, error)
        return DispatchNoteReport(note_id, lane_status=status, error_type=type(error).__name__)

    async def _block_lane(self, note_id: Tsid, status: LaneStatus, error: BaseException) -> None:
        await self._deps.repository.update_lane_blocked(
            note_id, status=status, failure=type(error).__name__
        )


def _cancelled_from_outside() -> bool:
    """이 태스크를 바깥(종료·자리 닫기)에서 취소했는지 봅니다."""
    task = asyncio.current_task()
    return task is not None and task.cancelling() > 0


def _discovery_error(
    candidate: DiscoveredNote, progress: LiveProgressDto | None
) -> LiveContractError | None:
    if candidate.discovery is None:
        return None
    try:
        validate_stored_boundary(candidate.discovery, progress)
    except LiveContractError as error:
        return error
    return None


def _note_report(
    attempt: AttemptDto, gate: BatchGate | None, outcome: DispatchExecutionReport
) -> DispatchNoteReport:
    return DispatchNoteReport(
        attempt.note_id,
        attempt.run_key,
        attempt.from_sequence,
        attempt.to_sequence,
        gate,
        outcome.attempt_status,
        outcome.lane_status,
        error_type=outcome.error_type,
        unit_record_error_type=outcome.unit_record_error_type,
        cycle_record_error_type=outcome.cycle_record_error_type,
        endpoint_record_error_type=outcome.endpoint_record_error_type,
        index_error_type=outcome.index_error_type,
        screened_answers=outcome.screened_answers,
        screened_judge=outcome.screened_judge,
        judge_truncated=outcome.judge_truncated,
        judge_error_type=outcome.judge_error_type,
        shortlist=outcome.shortlist,
        delivery_count=attempt.delivery_count,
        closed_unprocessable=outcome.closed_unprocessable,
    )
