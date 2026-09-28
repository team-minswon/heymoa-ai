"""한 tick 이 회의들을 어디까지 끌고 갔나를 판정하는 자리입니다.

**쪼개는 선(250줄)을 넘겼는데 안 쪼갰습니다.** 여기 사는 것은 셋이고 전부 같은 것이
바뀔 때 같이 바뀝니다 — 회의를 몇 개씩 어떻게 띄우나(fan-out 과 상한), 한 회의가 어디서
멈추나(lane 판정), 그 멈춤을 어떻게 알리나(로그 접기). 실행 자체(`execution`)와 원장
전이(`outcomes`)는 이미 떼어냈고, 남은 셋을 더 가르면 "왜 이 회의가 이번 tick 에 안
돌았나"를 세 파일을 열어 맞춰야 합니다.

**되돌리는 조건:** 셋 중 하나가 자기 이유로 바뀌기 시작하면 그때 가릅니다 — 예를 들어
동시 실행 상한이 연결 풀이 아니라 모델 rate limit 으로 정해지기 시작하면, 그것은 이
파일의 다른 둘과 다른 이유입니다.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

import anyio

from heymoa.application.dto.live.dispatch import (
    LiveNoteState,
    LiveProgress,
    PreparedAttempt,
)
from heymoa.application.dto.live.segments import SegmentPage
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.errors import (
    LiveAuthError,
    LiveContractError,
    LiveRetryableError,
    LiveSnapshotStoppedError,
)
from heymoa.application.interfaces.live.payloads import ApplyRequestWriter
from heymoa.application.interfaces.live.progress import LiveProgressRepository
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.interfaces.live.source import LiveSource
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.interfaces.locking import SingleFlight
from heymoa.application.interfaces.transcript_units import TranscriptUnits
from heymoa.application.policies.live_batching import WaitingTail, select_batch
from heymoa.application.policies.runtime import LiveLanePolicy
from heymoa.application.services.live_dispatch.attempt import ExpectedSnapshot, PendingAttempt
from heymoa.application.services.live_dispatch.deadlines import (
    Deadline,
    plain_deadline,
    shielded_deadline,
)
from heymoa.application.services.live_dispatch.discovery import (
    DiscoveredNote,
    discover_notes,
)
from heymoa.application.services.live_dispatch.execution import AttemptExecutor
from heymoa.application.services.live_dispatch.reports import (
    DispatchNoteReport,
    DispatchTickReport,
    DispatchTimings,
)
from heymoa.application.services.live_dispatch.validation import (
    validate_discovery,
    validate_page,
)
from heymoa.application.services.repeated_failures import (
    RepeatedFailureLog,
    level_by_transience,
)
from heymoa.application.services.task_groups import unwrap_error
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus

__all__ = ["LiveDispatchService"]

logger = logging.getLogger(__name__)

_NO_STATE = LiveNoteState(None, None)


@dataclass(slots=True)
class _Rest:
    gap: int = 0
    skips: int = 0


@dataclass(frozen=True, slots=True)
class _Dependencies:
    source: LiveSource
    repository: LiveProgressRepository
    tokenizer: TokenCodec
    running: SingleFlight
    token_threshold: int
    time_threshold: timedelta


class LiveDispatchService:
    """한 tick 의 순서를 갖습니다. **쪼개는 선을 넘었지만 안 쪼갭니다** — 여기 있는 것은
    discovery → 잠금 → 미해결 attempt → batch 마감 → snapshot → 분류 → apply 한 줄이고,
    가르면 그 순서가 파일 둘에 걸쳐 읽히게 됩니다."""

    def __init__(
        self,
        source: LiveSource,
        runs: LiveRuns,
        classifier: ContextClassifier,
        writer: ApplyRequestWriter,
        repository: LiveProgressRepository,
        tokenizer: TokenCodec,
        running: SingleFlight,
        units: TranscriptUnits,
        *,
        clock: Callable[[], datetime] | None = None,
        monotonic: Callable[[], float] = time.perf_counter,
        run_key_factory: Callable[[], Tsid] = new_tsid,
        deadline: Deadline = plain_deadline,
        reconciliation_deadline: Deadline = shielded_deadline,
        enabled: bool = True,
        lane: LiveLanePolicy,
        max_concurrency: int,
    ) -> None:
        self._deps = _Dependencies(
            source,
            repository,
            tokenizer,
            running,
            lane.token_threshold,
            timedelta(seconds=lane.time_threshold_seconds),
        )
        self._clock = clock or (lambda: datetime.now(UTC))
        self._monotonic = monotonic
        self._new_run_key = run_key_factory
        self._enabled = enabled
        self._limiter = anyio.CapacityLimiter(max_concurrency)
        # 1초마다 도는 루프라 접지 않으면 회의 하나가 하루 86,400줄을 냅니다.
        self._isolated = RepeatedFailureLog(
            logger,
            "실시간 note 처리를 격리했습니다",
            level_of=level_by_transience,
            monotonic=monotonic,
        )
        self._repeated_discovery: str | None = None
        self._repeated_states: str | None = None
        self._max_unlisted_skips = lane.max_unlisted_skips
        self._rests: dict[Tsid, _Rest] = {}
        self._resting: frozenset[Tsid] = frozenset()
        self._waiting: dict[Tsid, WaitingTail] = {}
        self._executor = AttemptExecutor(
            runs,
            classifier,
            writer,
            repository,
            units,
            self._clock,
            deadline,
            reconciliation_deadline,
            monotonic,
            lane,
        )

    async def resume_auth_blocked(self) -> int:
        """기동 때 한 번. 자격 증명이 고쳐졌다는 신호가 재기동입니다."""
        if not self._enabled:
            return 0
        return len(await self._deps.repository.resume_auth_blocked())

    async def tick(self) -> DispatchTickReport:
        if not self._enabled:
            return DispatchTickReport()
        discovered = await discover_notes(
            self._deps.source, self._deps.repository, self._log_discovery
        )
        if discovered is None:
            return DispatchTickReport(discovery_blocked=True)
        candidates = discovered.notes
        self._resting = self._count_down_rests(candidates)
        listed = {candidate.note_id for candidate in candidates}
        self._waiting = {
            note_id: tail for note_id, tail in self._waiting.items() if note_id in listed
        }
        # 목록을 못 읽은 tick 은 회의가 빠진 것이 아닙니다.
        if discovered.error_type is None:
            self._isolated.retain(str(candidate.note_id) for candidate in candidates)
        states = await self._load_states(candidates)
        reports: list[DispatchNoteReport | None] = [None] * len(candidates)
        cancelled: list[BaseException] = []
        try:
            async with anyio.create_task_group() as group:
                for index, candidate in enumerate(candidates):
                    state = None if states is None else states.get(candidate.note_id, _NO_STATE)
                    group.start_soon(
                        self._tick_note_isolated, candidate, state, index, reports, cancelled
                    )
        except BaseExceptionGroup as group_error:
            raise unwrap_error(group_error) from None
        # **task group 이 자식의 취소를 삼킵니다.** 바깥이 실제로 취소된 것과 구분이 안 돼서
        # 그렇습니다. 진짜 취소는 위에서 이미 올라갔고, 여기 남는 것은 모델 호출이 취소된
        # 판입니다 — 그것을 retry 로 바꾸지 않는 것이 이 lane 의 약속입니다.
        if cancelled:
            raise cancelled[0]
        return DispatchTickReport(
            tuple(report for report in reports if report is not None),
            discovery_error_type=discovered.error_type,
        )

    async def _tick_note_isolated(
        self,
        candidate: DiscoveredNote,
        state: LiveNoteState | None,
        index: int,
        reports: list[DispatchNoteReport | None],
        cancelled: list[BaseException],
    ) -> None:
        """회의 하나를 끝까지 봅니다. **실패는 여기서 멈춥니다.**

        deadline 이 회의 단위라 직렬로 돌면 뒤쪽 회의가 앞쪽 호출 시간만큼 늦게 시작합니다 —
        실시간 lane 에서는 그것이 곧 품질입니다.

        **`asyncio.gather` 가 아니라 anyio task group 입니다.** 앞엣것은 자식을 raw Task 로
        띄워서 checkpoint 의 shield 가 안 듣습니다 — 바깥이 취소되면 원장 기록이 중간에
        끊깁니다. 취소는 여기서 삼키지 않고 그대로 올라갑니다(`Exception` 만 잡습니다).
        """
        timings = DispatchTimings()
        try:
            idle = None if state is None else self._idle_report(candidate, state)
            if idle is not None:
                report = idle
            else:
                # **lock 을 잡기 전에 줄을 섭니다.** 안쪽에서 세면 연결을 쥔 채 기다립니다.
                # 기다린 시간은 total_ms 에 안 넣습니다 — 그 회의가 쓴 시간이 아닙니다.
                async with self._limiter:
                    with timings.measure("total_ms", self._monotonic):
                        async with self._deps.running.claim(str(candidate.note_id)) as claimed:
                            if claimed:
                                report = await self._tick_note(candidate, timings)
                            else:
                                report = DispatchNoteReport(candidate.note_id, lock_missed=True)
            # 한 번 지나갔으면 다음 실패는 다시 냅니다. 남이 잠금을 잡았거나 실패 보고로 끝난
            # tick 은 지나간 것이 아닙니다 — 거기서 풀면 이어진 실패가 60초를 못 채웁니다.
            if not report.lock_missed and report.error_type is None:
                self._isolated.clear(str(candidate.note_id))
        except anyio.get_cancelled_exc_class() as error:
            cancelled.append(error)
            raise
        except Exception as error:  # noqa: BLE001
            note = str(candidate.note_id)
            self._isolated.record(note, error, note_id=note)
            report = DispatchNoteReport(candidate.note_id, error_type=type(error).__name__)
        reports[index] = replace(report, timings=timings)

    async def _load_states(
        self, candidates: tuple[DiscoveredNote, ...]
    ) -> dict[Tsid, LiveNoteState] | None:
        """잠그기 전에 거를 상태입니다. 못 읽으면 `None` 이고 전부 잠가서 회의마다 봅니다.

        한꺼번에 읽다 실패한 것으로 tick 을 끝내면 한 회의의 나쁜 행이 모든 회의를 멈춥니다.
        """
        try:
            states = await self._deps.repository.load_states(
                [candidate.note_id for candidate in candidates]
            )
        except Exception as error:  # noqa: BLE001
            error_type = type(error).__name__
            if self._repeated_states != error_type:
                logger.warning(
                    "잠그기 전 상태를 못 읽어 회의마다 잠급니다: error_type=%s", error_type
                )
            self._repeated_states = error_type
            return None
        self._repeated_states = None
        return states

    def _idle_report(
        self, candidate: DiscoveredNote, state: LiveNoteState
    ) -> DispatchNoteReport | None:
        """잠그지 않고 끝낼 회의면 `_tick_note` 가 냈을 보고를 돌려줍니다.

        잠그기 전에 읽은 상태라 낡았을 수 있습니다. 낡은 쪽은 할 일을 덜 걸러서 잠근 쪽이 다시
        봅니다 — watermark 는 오르기만 하고, 끝난 회의는 되살아나지 않습니다.
        """
        progress = state.progress
        if progress is not None and progress.lane_status is not LaneStatus.ACTIVE:
            return DispatchNoteReport(candidate.note_id, lane_status=progress.lane_status)
        if state.attempt is not None:
            return None
        if candidate.discovery is not None:
            try:
                validate_discovery(candidate.discovery, progress)
            except (LiveContractError, ValueError):
                return None
        if self._is_complete(progress) or self._nothing_new(candidate, progress):
            return DispatchNoteReport(candidate.note_id)
        return None

    def _count_down_rests(self, candidates: tuple[DiscoveredNote, ...]) -> frozenset[Tsid]:
        """목록에 없는 회의가 이번 tick 을 쉬나입니다. 목록에 오르면 쉬던 것을 버립니다.

        **잠금을 잡기 전에 셉니다.** 인스턴스 둘이 잠금을 번갈아 잡으면 잡은 tick 만 세는
        쪽은 두 배를 쉽니다.
        """
        self._rests = {
            candidate.note_id: self._rests[candidate.note_id]
            for candidate in candidates
            if candidate.unlisted and candidate.note_id in self._rests
        }
        resting: set[Tsid] = set()
        for note_id, rest in self._rests.items():
            if rest.skips:
                rest.skips -= 1
                resting.add(note_id)
        return frozenset(resting)

    def _record_rest(self, note_id: Tsid, page: SegmentPage) -> None:
        """빈 답이 이어질수록 1·3·7… tick 을 쉽니다. 녹음을 멈춘 뒤 늦게 확정된 꼬리를 곧 읽습니다."""
        if page.segments or page.meeting_ended:
            self._rests.pop(note_id, None)
            return
        rest = self._rests.setdefault(note_id, _Rest())
        rest.gap = min(rest.gap * 2 + 1, self._max_unlisted_skips)
        rest.skips = rest.gap

    def _log_discovery(self, message: str, error: Exception | None) -> None:
        """discovery 실패도 같은 규칙으로 접습니다. 회복은 `candidates` 가 알려줍니다.

        **여기서 tick 성공만 보고 접기를 풀면 안 됩니다.** retryable 실패는 빈 목록으로
        바뀌어 tick 이 정상 종료하므로, 그것을 회복으로 읽으면 접기가 매번 풀립니다.
        """
        if error is None:
            self._repeated_discovery = None
            return
        error_type = type(error).__name__
        if self._repeated_discovery == error_type:
            return
        self._repeated_discovery = error_type
        # retryable 은 격리되고 다음 tick 에 회복됩니다. server 배포 창마다 나는 것을
        # ERROR 로 두면 배포가 곧 경보입니다 (APP-620).
        level = logging.WARNING if isinstance(error, LiveRetryableError) else logging.ERROR
        logger.log(level, "%s: error_type=%s", message, error_type)

    async def _tick_note(
        self, candidate: DiscoveredNote, timings: DispatchTimings
    ) -> DispatchNoteReport:
        # **한 번에 읽습니다.** 따로 부르면 활성 회의 수만큼 왕복이 두 배가 되고,
        # 1초 폴링이라 그 배수가 그대로 부하입니다.
        state = await self._deps.repository.load_state(candidate.note_id)
        progress = state.progress
        if progress is not None and progress.lane_status is not LaneStatus.ACTIVE:
            return DispatchNoteReport(candidate.note_id, lane_status=progress.lane_status)
        try:
            if candidate.discovery is not None:
                validate_discovery(candidate.discovery, progress)
        except (LiveContractError, ValueError) as error:
            await self._block_lane(candidate.note_id, LaneStatus.BLOCKED_CONTRACT, error)
            return DispatchNoteReport(candidate.note_id, lane_status=LaneStatus.BLOCKED_CONTRACT)
        attempt = state.attempt
        if attempt is not None:
            return await self._resume_attempt(attempt, progress, timings)
        if self._is_complete(progress) or self._nothing_new(candidate, progress):
            return DispatchNoteReport(candidate.note_id)
        return await self._start_attempt(candidate, progress, timings)

    def _nothing_new(self, candidate: DiscoveredNote, progress: LiveProgress | None) -> bool:
        discovery = candidate.discovery
        if discovery is None:
            return candidate.note_id in self._resting
        # 끝난 회의는 경계를 저장하려면 한 번은 읽어야 합니다.
        if discovery.meeting_ended:
            return False
        watermark = progress.watermark_sequence if progress is not None else 0
        if discovery.max_sequence <= watermark:
            return True
        tail = self._waiting.get(candidate.note_id)
        return tail is not None and tail.is_waiting(
            watermark, discovery.max_sequence, self._clock()
        )

    async def _resume_attempt(
        self,
        attempt: PreparedAttempt,
        progress: LiveProgress | None,
        timings: DispatchTimings,
    ) -> DispatchNoteReport:
        if attempt.status in (AttemptStatus.PREPARED, AttemptStatus.UNKNOWN_APPLY_RESULT):
            outcome = await self._executor.recover_attempt(attempt, timings)
        else:
            pending = PendingAttempt.from_retry(attempt)
            expected = ExpectedSnapshot(
                boundary_sequence=progress.boundary_sequence if progress else None,
                minimum_max_sequence=attempt.to_sequence,
            )
            outcome = await self._executor.execute_attempt(pending, expected, timings)
        return DispatchNoteReport(
            attempt.note_id,
            attempt.run_key,
            attempt.from_sequence,
            attempt.to_sequence,
            attempt_status=outcome.attempt_status,
            lane_status=outcome.lane_status,
            error_type=outcome.error_type,
            unit_record_error_type=outcome.unit_record_error_type,
            cycle_record_error_type=outcome.cycle_record_error_type,
            shortlist=outcome.shortlist,
        )

    async def _start_attempt(
        self,
        candidate: DiscoveredNote,
        progress: LiveProgress | None,
        timings: DispatchTimings,
    ) -> DispatchNoteReport:
        note_id = candidate.note_id
        self._waiting.pop(note_id, None)
        loaded = await self._load_page(note_id, progress, timings)
        if isinstance(loaded, DispatchNoteReport):
            return loaded
        progress, page = loaded
        if candidate.unlisted:
            self._record_rest(note_id, page)
        try:
            now = self._clock()
            selection = select_batch(
                page,
                now=now,
                tokenizer=self._deps.tokenizer,
                token_threshold=self._deps.token_threshold,
                time_threshold=self._deps.time_threshold,
            )
        except ValueError as error:
            await self._block_lane(note_id, LaneStatus.BLOCKED_CONTRACT, error)
            return DispatchNoteReport(note_id, lane_status=LaneStatus.BLOCKED_CONTRACT)
        if selection is None:
            if candidate.discovery is not None and page.segments:
                self._waiting[note_id] = WaitingTail.after(
                    page,
                    progress.watermark_sequence,
                    candidate.discovery.max_sequence,
                    self._deps.time_threshold,
                )
            return DispatchNoteReport(note_id)
        timings.batch_wait_ms = max(
            0,
            round((now - selection.segments[0].finalized_at).total_seconds() * 1000),
        )
        pending = PendingAttempt(
            self._new_run_key(),
            note_id,
            selection.segments[0].sequence,
            selection.segments[-1].sequence,
        )
        minimum = page.segments[-1].sequence if page.segments else pending.to_sequence
        expected = ExpectedSnapshot(progress.boundary_sequence, minimum)
        outcome = await self._executor.execute_attempt(pending, expected, timings)
        return DispatchNoteReport(
            note_id,
            pending.run_key,
            pending.from_sequence,
            pending.to_sequence,
            selection.gate,
            outcome.attempt_status,
            outcome.lane_status,
            error_type=outcome.error_type,
            unit_record_error_type=outcome.unit_record_error_type,
            cycle_record_error_type=outcome.cycle_record_error_type,
            shortlist=outcome.shortlist,
        )

    async def _load_page(
        self,
        note_id: Tsid,
        progress: LiveProgress | None,
        timings: DispatchTimings,
    ) -> tuple[LiveProgress, SegmentPage] | DispatchNoteReport:
        progress = progress or LiveProgress(note_id, 0, None)
        page = await self._fetch_segments(note_id, progress, timings)
        if isinstance(page, DispatchNoteReport):
            return page
        if progress.boundary_sequence is None and page.boundary_sequence is not None:
            saved = await self._executor.save_boundary(note_id, page.boundary_sequence)
            if not saved:
                return DispatchNoteReport(note_id, error_type="CYCLE_TIMEOUT")
            progress = LiveProgress(
                note_id,
                progress.watermark_sequence,
                page.boundary_sequence,
                progress.lane_status,
                progress.lane_failure,
            )
        return progress, page

    async def _fetch_segments(
        self, note_id: Tsid, progress: LiveProgress, timings: DispatchTimings
    ) -> SegmentPage | DispatchNoteReport:
        try:
            with timings.measure("segments_fetch_ms", self._monotonic):
                page = await self._deps.source.load_segments(
                    note_id, after_sequence=progress.watermark_sequence
                )
            validate_page(note_id, page, progress)
            return page
        except LiveRetryableError as error:
            return DispatchNoteReport(note_id, error_type=type(error).__name__)
        except LiveSnapshotStoppedError as error:
            await self._block_lane(note_id, LaneStatus.STOPPED_NOT_FOUND, error)
            return DispatchNoteReport(
                note_id,
                lane_status=LaneStatus.STOPPED_NOT_FOUND,
                error_type=type(error).__name__,
            )
        except LiveAuthError as error:
            await self._block_lane(note_id, LaneStatus.BLOCKED_AUTH, error)
            return DispatchNoteReport(
                note_id,
                lane_status=LaneStatus.BLOCKED_AUTH,
                error_type=type(error).__name__,
            )
        except (LiveContractError, ValueError) as error:
            await self._block_lane(note_id, LaneStatus.BLOCKED_CONTRACT, error)
            return DispatchNoteReport(
                note_id,
                lane_status=LaneStatus.BLOCKED_CONTRACT,
                error_type=type(error).__name__,
            )

    @staticmethod
    def _is_complete(progress: LiveProgress | None) -> bool:
        return (
            progress is not None
            and progress.boundary_sequence is not None
            and progress.watermark_sequence == progress.boundary_sequence
        )

    async def _block_lane(self, note_id: Tsid, status: LaneStatus, error: BaseException) -> None:
        await self._deps.repository.block_lane(note_id, status=status, failure=type(error).__name__)
