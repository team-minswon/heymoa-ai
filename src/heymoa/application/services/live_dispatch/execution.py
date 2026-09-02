import logging
from collections import Counter
from collections.abc import Callable
from datetime import datetime

from heymoa.application.dto.live.dispatch import PreparedAttempt
from heymoa.application.dto.live.transitions import (
    BoundaryTransition,
    PreparedTransition,
)
from heymoa.application.dto.live_context import ClassificationResult, ClassificationSnapshot
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.errors import (
    LiveAuthError,
    LiveContractError,
    LiveRetryableError,
    LiveSnapshotRequeryError,
    LiveSnapshotStoppedError,
)
from heymoa.application.interfaces.live.payloads import ApplyRequestWriter
from heymoa.application.interfaces.live.progress import LiveProgressRepository
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.interfaces.transcript_units import BatchUnit, TranscriptUnits
from heymoa.application.policies.runtime import LiveLanePolicy
from heymoa.application.services.live_dispatch.attempt import ExpectedSnapshot, PendingAttempt
from heymoa.application.services.live_dispatch.deadlines import (
    CycleIntent,
    CycleRunner,
    Deadline,
)
from heymoa.application.services.live_dispatch.outcomes import OutcomeWriter
from heymoa.application.services.live_dispatch.reports import (
    DispatchExecutionReport,
    DispatchTimings,
    ShortlistReport,
    build_execution_report,
)
from heymoa.application.services.live_dispatch.validation import validate_snapshot
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus

logger = logging.getLogger(__name__)


class AttemptExecutor:
    def __init__(
        self,
        runs: LiveRuns,
        classifier: ContextClassifier,
        writer: ApplyRequestWriter,
        repository: LiveProgressRepository,
        units: TranscriptUnits,
        clock: Callable[[], datetime],
        deadline: Deadline,
        reconciliation_deadline: Deadline,
        monotonic: Callable[[], float],
        lane: LiveLanePolicy,
    ) -> None:
        self._runs = runs
        self._classifier = classifier
        self._writer = writer
        self._repository = repository
        self._units = units
        self._clock = clock
        self._monotonic = monotonic
        # 기록도 shield 가 필요합니다. 원장 재생과 같은 이유로 같은 factory 를 씁니다.
        self._shielded = reconciliation_deadline
        self._lane = lane
        self._cycles = CycleRunner(repository, deadline, reconciliation_deadline, lane)
        self._outcomes = OutcomeWriter(runs, repository, lane.max_republish_failures)

    async def execute_attempt(
        self,
        pending: PendingAttempt,
        expected: ExpectedSnapshot,
        timings: DispatchTimings,
    ) -> DispatchExecutionReport:
        intent = CycleIntent(self._outcomes.timeout_retry_transition(pending))
        result: AttemptStatus | None = None

        async def action(current: CycleIntent) -> None:
            nonlocal result
            result = await self._execute(pending, expected, current, timings)

        await self._cycles.run(action, intent)
        return build_execution_report(
            intent.transition,
            result,
            intent.failure,
            intent.unit_record_failure,
            intent.shortlist,
        )

    async def recover_attempt(
        self, attempt: PreparedAttempt, timings: DispatchTimings
    ) -> DispatchExecutionReport:
        result: AttemptStatus | None = None

        async def action(intent: CycleIntent) -> None:
            nonlocal result
            with timings.measure("recovery_ms", self._monotonic):
                result = await self._outcomes.recover_attempt(attempt, intent)

        intent = CycleIntent()
        await self._cycles.run(action, intent)
        report = build_execution_report(intent.transition, result, intent.failure)
        if report.attempt_status is None and report.lane_status is None:
            return DispatchExecutionReport(attempt_status=attempt.status)
        return report

    async def save_boundary(self, note_id: Tsid, boundary_sequence: int) -> bool:
        transition = BoundaryTransition(note_id, boundary_sequence)

        async def action(intent: CycleIntent) -> None:
            intent.transition = transition
            await self._repository.save_boundary(note_id, boundary_sequence)

        return await self._cycles.run(action, CycleIntent(transition))

    async def _execute(
        self,
        pending: PendingAttempt,
        expected: ExpectedSnapshot,
        intent: CycleIntent,
        timings: DispatchTimings,
    ) -> AttemptStatus | None:
        snapshot = await self._load_snapshot(pending, expected, intent, timings)
        if snapshot is None:
            return None
        classified = await self._classify(pending, snapshot, intent, timings)
        if classified is None:
            return None
        result, started_at, completed_at = classified
        prepared = await self._write_request(
            pending, snapshot, result, started_at, completed_at, intent, timings
        )
        if prepared is None:
            return None
        intent.transition = PreparedTransition(prepared, promotion=bool(pending.retry_count))
        with timings.measure("prepared_persist_ms", self._monotonic):
            await self._save_prepared(pending, prepared)
        with timings.measure("apply_ms", self._monotonic):
            status = await self._outcomes.apply_prepared(prepared, intent)
        if status is AttemptStatus.PROCESSED:
            with timings.measure("unit_record_ms", self._monotonic):
                await self._record_batch(snapshot, pending, intent)
        return status

    async def _record_batch(
        self, snapshot: ClassificationSnapshot, pending: PendingAttempt, intent: CycleIntent
    ) -> None:
        """적용된 구간을 표준 단위로 남깁니다. **실패해도 cycle 은 계속 돕니다.**

        회의가 끝난 뒤 이 행들이 chunk 커터를 대신합니다. 복구 경로(`recover`)로 끝난
        구간에는 snapshot 이 없어 행이 안 남고, 그만큼 그 회의의 검색에 구멍이 납니다 —
        지표(`unit_record_error_type`)와 함께 봐야 하는 자리입니다.
        """
        try:
            # **shield 된 자체 scope 입니다.** cycle deadline 이 apply 직후에 떨어지면
            # 기록만 취소되는데, 보고는 `PROCESSED` 에 기록 실패도 없어서 행이 사라진 것을
            # 아무도 못 봅니다. insert 는 ~ms 라 끝까지 가게 두고, port 가 멈추면
            # 정책의 기록 상한이 끊어 기록 실패로 접습니다.
            with self._shielded(self._lane.unit_record_seconds):
                recorded = await self._units.record_batch(
                    BatchUnit(
                        note_id=pending.note_id,
                        run_key=pending.run_key.to_string(),
                        from_sequence=pending.from_sequence,
                        to_sequence=pending.to_sequence,
                        segments=snapshot.batch,
                        # 이 구간의 첫 발화 시각입니다. 검색이 이 행을 물었을 때 붙일
                        # 시각이 여기서만 옵니다.
                        start_ms=min(
                            (segment.started_at_ms for segment in snapshot.batch), default=0
                        ),
                    )
                )
            if not recorded:
                # 분석 Job 이 그 회의를 이미 조각으로 갈아치웠습니다. 실패가 아니라 사유라
                # 기록 실패로 세지 않습니다 — 세면 정상 경합이 장애로 보입니다.
                logger.info(
                    "분석 색인이 정본이라 배치 기록을 건너뜁니다: note_id=%s", pending.note_id
                )
        # **`TimeoutError` 도 같이 접습니다.** 위 scope 의 상한과 port 자기 timeout 이
        # 그 모양으로 옵니다. 올려 보내면 적용에 성공한 cycle 이 실패로 찍혀서, 기록은
        # 부가물이라는 불변식이 거기서 깨집니다.
        except Exception as error:  # noqa: BLE001
            intent.unit_record_failure = type(error).__name__

    async def _load_snapshot(
        self,
        pending: PendingAttempt,
        expected: ExpectedSnapshot,
        intent: CycleIntent,
        timings: DispatchTimings,
    ) -> ClassificationSnapshot | None:
        try:
            intent.transition = self._outcomes.timeout_retry_transition(pending)
            with timings.measure("snapshot_ms", self._monotonic):
                snapshot = await self._runs.load_snapshot(
                    pending.note_id,
                    from_sequence=pending.from_sequence,
                    to_sequence=pending.to_sequence,
                )
            validate_snapshot(pending, snapshot, expected)
            await self._save_snapshot_boundary(pending, snapshot, expected, intent)
            return snapshot
        except LiveSnapshotRequeryError as error:
            if pending.retry_count:
                await self._outcomes.record_terminal(
                    pending.as_durable_retry(), AttemptStatus.STALE, error, None, intent
                )
            else:
                intent.transition = None
        except LiveSnapshotStoppedError as error:
            await self._outcomes.block_lane(
                pending.note_id, LaneStatus.STOPPED_NOT_FOUND, error, intent
            )
        except LiveAuthError as error:
            await self._outcomes.block_lane(pending.note_id, LaneStatus.BLOCKED_AUTH, error, intent)
        except LiveContractError as error:
            await self._outcomes.block_lane(
                pending.note_id, LaneStatus.BLOCKED_CONTRACT, error, intent
            )
        except LiveRetryableError as error:
            await self._outcomes.record_retry(pending, error, intent)
        return None

    async def _save_snapshot_boundary(
        self,
        pending: PendingAttempt,
        snapshot: ClassificationSnapshot,
        expected: ExpectedSnapshot,
        intent: CycleIntent,
    ) -> None:
        if expected.boundary_sequence is None and snapshot.boundary_sequence is not None:
            intent.transition = BoundaryTransition(pending.note_id, snapshot.boundary_sequence)
            await self._repository.save_boundary(pending.note_id, snapshot.boundary_sequence)

    async def _classify(
        self,
        pending: PendingAttempt,
        snapshot: ClassificationSnapshot,
        intent: CycleIntent,
        timings: DispatchTimings,
    ) -> tuple[ClassificationResult, datetime, datetime] | None:
        started_at = _milliseconds(self._clock())
        try:
            intent.transition = self._outcomes.timeout_retry_transition(pending)
            with timings.measure("model_ms", self._monotonic):
                result = await self._classifier.classify(
                    snapshot,
                    run_key=pending.run_key.to_string(),
                )
        except TimeoutError:
            raise
        except LiveAuthError as error:
            # 자격 증명은 다시 불러도 같은 답입니다. 여기서 안 세우면 활성 회의마다
            # poll 간격으로 유료 호출이 영원히 나갑니다.
            await self._outcomes.block_lane(pending.note_id, LaneStatus.BLOCKED_AUTH, error, intent)
            return None
        except LiveContractError as error:
            await self._outcomes.block_lane(
                pending.note_id,
                LaneStatus.BLOCKED_CONTRACT,
                error,
                intent,
            )
            return None
        except LiveRetryableError as error:
            await self._outcomes.record_retry(pending, error, intent)
            return None
        intent.shortlist = _build_shortlist_report(result)
        return result, started_at, _milliseconds(self._clock())

    async def _write_request(
        self,
        pending: PendingAttempt,
        snapshot: ClassificationSnapshot,
        result: ClassificationResult,
        started_at: datetime,
        completed_at: datetime,
        intent: CycleIntent,
        timings: DispatchTimings,
    ) -> PreparedAttempt | None:
        try:
            intent.transition = self._outcomes.timeout_retry_transition(pending)
            with timings.measure("payload_prepare_ms", self._monotonic):
                prepared = await self._writer.write(
                    snapshot,
                    result,
                    run_key=pending.run_key.to_string(),
                    run_started_at=started_at,
                    run_completed_at=completed_at,
                )
            return pending.as_prepared(snapshot, prepared)
        except TimeoutError:
            raise
        except Exception as error:  # noqa: BLE001
            await self._outcomes.block_lane(
                pending.note_id, LaneStatus.BLOCKED_CONTRACT, error, intent
            )
            return None

    async def _save_prepared(self, pending: PendingAttempt, prepared: PreparedAttempt) -> None:
        if pending.retry_count:
            await self._repository.promote_prepared(prepared)
        else:
            await self._repository.save_prepared(prepared)


def _build_shortlist_report(result: ClassificationResult) -> ShortlistReport:
    counts = Counter(item.channel.value for item in result.model_input.proposals)
    return ShortlistReport(
        size=len(result.model_input.proposals),
        unindexed=result.model_input.unindexed,
        channels=tuple(sorted(counts.items())),
    )


def _milliseconds(value: datetime) -> datetime:
    return value.replace(microsecond=value.microsecond // 1000 * 1000)
