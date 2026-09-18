"""한 회의의 이번 시도를 끝까지 돌립니다 — 스냅샷 → 분류 → 요청 쓰기 → 적용 → 기록."""

import logging
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from heymoa.application.dto.json_value import JsonValue
from heymoa.application.dto.live.dispatch import PreparedAttempt
from heymoa.application.dto.live.result import ClassificationResult
from heymoa.application.dto.live.snapshot import LiveSnapshot
from heymoa.application.dto.live.transitions import (
    BoundaryTransition,
    PreparedTransition,
)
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
from heymoa.application.services.live.cycle_record import record_cycle, record_failure
from heymoa.application.services.live_dispatch.attempt import ExpectedSnapshot, PendingAttempt
from heymoa.application.services.live_dispatch.deadlines import (
    CycleRunner,
    Deadline,
    InFlightTransition,
)
from heymoa.application.services.live_dispatch.outcomes import OutcomeWriter
from heymoa.application.services.live_dispatch.reports import (
    DispatchExecutionReport,
    DispatchTimings,
    ShortlistReport,
    build_execution_report,
)
from heymoa.application.services.live_dispatch.validation import validate_snapshot
from heymoa.application.services.relations.live import build_relation_cycle
from heymoa.application.services.relations.stage import RelationStage
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus

__all__ = ["AttemptExecutor"]

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _Classified:
    """모델이 답한 결과와 그 왕복의 시각·선별 요약입니다."""

    result: ClassificationResult
    started_at: datetime
    completed_at: datetime
    shortlist: ShortlistReport


@dataclass(frozen=True, slots=True)
class _CycleOutcome:
    """cycle 한 번이 남긴 것 전부입니다. 단계마다 반환값으로 모입니다."""

    status: AttemptStatus | None = None
    failure: str | None = None
    unit_record_failure: str | None = None
    """표준 단위 기록이 실패한 유형입니다. `failure` 에 실을 수 없습니다 — 그 칸은
    attempt 의 실패이고 기록은 부가물이라, 실패해도 apply 결과가 그대로 서야 합니다."""
    shortlist: ShortlistReport | None = None
    cycle_record_failure: str | None = None
    """주기 기록을 조립하지 못한 유형입니다. `unit_record_failure` 와 같은 이유로 `failure` 에 안 싣습니다."""


class AttemptExecutor:
    """시도 하나를 cycle 마감 안에서 끝까지 돌리고 보고서로 돌려줍니다.

    각 단계는 결과를 반환하고, 원장에 쓰려는 durable 전이만 `InFlightTransition` 에 적어
    둡니다. 마감에 걸리면 `CycleRunner` 가 그 전이를 재생합니다.
    """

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
        relations: RelationStage | None,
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
        self._relations = relations
        self._cycles = CycleRunner(repository, deadline, reconciliation_deadline, lane)
        self._outcomes = OutcomeWriter(runs, repository, lane.max_republish_failures)

    async def execute_attempt(
        self,
        pending: PendingAttempt,
        expected: ExpectedSnapshot,
        timings: DispatchTimings,
    ) -> DispatchExecutionReport:
        """새 배치를 스냅샷부터 적용까지 돌립니다.

        Args:
            pending: 이번에 처리할 구간과 재시도 횟수.
            expected: 스냅샷이 맞아야 하는 경계.
            timings: 단계별 소요를 받아 적는 자리.

        Returns:
            원장 전이·시도 상태·실패 유형·선별 요약을 묶은 보고서.
        """
        in_flight = InFlightTransition(self._outcomes.timeout_retry_transition(pending))
        outcome = _CycleOutcome()

        async def action(current: InFlightTransition) -> None:
            nonlocal outcome
            outcome = await self._run_cycle(pending, expected, current, timings)

        await self._cycles.run(action, in_flight)
        return build_execution_report(
            in_flight.current,
            outcome.status,
            outcome.failure,
            outcome.unit_record_failure,
            outcome.shortlist,
            outcome.cycle_record_failure,
        )

    async def recover_attempt(
        self, attempt: PreparedAttempt, timings: DispatchTimings
    ) -> DispatchExecutionReport:
        """원장에 payload 가 남은 시도를 서버 결과로 끝냅니다."""
        in_flight = InFlightTransition()
        outcome = _CycleOutcome()

        async def action(current: InFlightTransition) -> None:
            nonlocal outcome
            with timings.measure("recovery_ms", self._monotonic):
                recovered = await self._outcomes.recover_attempt(attempt, current)
            outcome = _CycleOutcome(recovered.status, recovered.failure)

        await self._cycles.run(action, in_flight)
        report = build_execution_report(in_flight.current, outcome.status, outcome.failure)
        if report.attempt_status is None and report.lane_status is None:
            return DispatchExecutionReport(attempt_status=attempt.status)
        return report

    async def save_boundary(self, note_id: Tsid, boundary_sequence: int) -> bool:
        transition = BoundaryTransition(note_id, boundary_sequence)

        async def action(current: InFlightTransition) -> None:
            current.current = transition
            await self._repository.save_boundary(note_id, boundary_sequence)

        return await self._cycles.run(action, InFlightTransition(transition))

    async def _run_cycle(
        self,
        pending: PendingAttempt,
        expected: ExpectedSnapshot,
        in_flight: InFlightTransition,
        timings: DispatchTimings,
    ) -> _CycleOutcome:
        snapshot = await self._load_snapshot(pending, expected, in_flight, timings)
        if snapshot is None:
            return _CycleOutcome()
        classified = await self._classify(pending, snapshot, in_flight, timings)
        if classified is None:
            return _CycleOutcome()
        record, record_failure_type = _build_cycle_record(classified.result)
        prepared = await self._write_request(
            pending, snapshot, classified, record, in_flight, timings
        )
        if prepared is None:
            return _CycleOutcome(
                shortlist=classified.shortlist, cycle_record_failure=record_failure_type
            )
        in_flight.current = PreparedTransition(prepared, promotion=bool(pending.retry_count))
        with timings.measure("prepared_persist_ms", self._monotonic):
            await self._save_prepared(pending, prepared)
        with timings.measure("apply_ms", self._monotonic):
            applied = await self._outcomes.apply_prepared(prepared, in_flight)
        unit_record_failure = None
        if applied.status is AttemptStatus.PROCESSED:
            with timings.measure("unit_record_ms", self._monotonic):
                unit_record_failure = await self._record_batch(snapshot, pending)
            await self._run_relations(snapshot, pending, classified.result)
        return _CycleOutcome(
            applied.status,
            applied.failure,
            unit_record_failure,
            classified.shortlist,
            record_failure_type,
        )

    async def _run_relations(
        self, snapshot: LiveSnapshot, pending: PendingAttempt, result: ClassificationResult
    ) -> None:
        """관계 단계를 돌립니다. **실패해도 cycle 은 계속 돕니다** — 원장 적용은 이미 끝났습니다.

        관계 지표는 아직 보고서에 없습니다. server 계약이 확정되면 다른 단계처럼 실습니다.
        """
        if self._relations is None:
            return
        cycle = build_relation_cycle(
            snapshot, pending.from_sequence, result.changes, self._relations.policy
        )
        if cycle is None:
            return
        try:
            with self._shielded(self._lane.unit_record_seconds):
                await self._relations.run(cycle)
        except Exception:
            logger.warning("관계 단계가 실패했습니다", exc_info=True)

    async def _record_batch(self, snapshot: LiveSnapshot, pending: PendingAttempt) -> str | None:
        """적용된 구간을 표준 단위로 남깁니다. 실패해도 cycle 은 계속 돕니다.

        회의가 끝난 뒤 이 행들이 chunk 커터를 대신합니다. 복구 경로로 끝난 구간에는
        snapshot 이 없어 행이 안 남고, 그만큼 그 회의의 검색에 구멍이 납니다 —
        지표(`unit_record_error_type`)와 함께 봐야 하는 자리입니다.

        Returns:
            기록이 실패했으면 그 예외 유형, 아니면 `None`.
        """
        try:
            # shield 된 자체 scope 입니다. cycle deadline 이 apply 직후에 떨어지면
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
                            (
                                utterance.started_at_ms
                                for utterance in snapshot.batch
                                if utterance.started_at_ms is not None
                            ),
                            default=0,
                        ),
                    )
                )
            if not recorded:
                # 분석 Job 이 그 회의를 이미 조각으로 갈아치웠습니다. 실패가 아니라 사유라
                # 기록 실패로 세지 않습니다 — 세면 정상 경합이 장애로 보입니다.
                logger.info(
                    "분석 색인이 정본이라 배치 기록을 건너뜁니다: note_id=%s", pending.note_id
                )
            return None
        # `TimeoutError` 도 같이 접습니다. 위 scope 의 상한과 port 자기 timeout 이
        # 그 모양으로 옵니다. 올려 보내면 적용에 성공한 cycle 이 실패로 찍혀서, 기록은
        # 부가물이라는 불변식이 거기서 깨집니다.
        except Exception as error:  # noqa: BLE001
            return type(error).__name__

    async def _load_snapshot(
        self,
        pending: PendingAttempt,
        expected: ExpectedSnapshot,
        in_flight: InFlightTransition,
        timings: DispatchTimings,
    ) -> LiveSnapshot | None:
        try:
            in_flight.current = self._outcomes.timeout_retry_transition(pending)
            with timings.measure("snapshot_ms", self._monotonic):
                snapshot = await self._runs.load_snapshot(
                    pending.note_id,
                    from_sequence=pending.from_sequence,
                    to_sequence=pending.to_sequence,
                )
            validate_snapshot(pending, snapshot, expected)
            await self._save_snapshot_boundary(pending, snapshot, expected, in_flight)
            return snapshot
        except LiveSnapshotRequeryError as error:
            if pending.retry_count:
                await self._outcomes.record_terminal(
                    pending.as_durable_retry(), AttemptStatus.STALE, error, None, in_flight
                )
            else:
                in_flight.current = None
        except (LiveSnapshotStoppedError, LiveAuthError, LiveContractError) as error:
            await self._outcomes.block_lane_for(pending.note_id, error, in_flight)
        except LiveRetryableError as error:
            await self._outcomes.record_retry(pending, error, in_flight)
        return None

    async def _save_snapshot_boundary(
        self,
        pending: PendingAttempt,
        snapshot: LiveSnapshot,
        expected: ExpectedSnapshot,
        in_flight: InFlightTransition,
    ) -> None:
        if expected.boundary_sequence is None and snapshot.boundary_sequence is not None:
            in_flight.current = BoundaryTransition(pending.note_id, snapshot.boundary_sequence)
            await self._repository.save_boundary(pending.note_id, snapshot.boundary_sequence)

    async def _classify(
        self,
        pending: PendingAttempt,
        snapshot: LiveSnapshot,
        in_flight: InFlightTransition,
        timings: DispatchTimings,
    ) -> _Classified | None:
        started_at = _milliseconds(self._clock())
        try:
            in_flight.current = self._outcomes.timeout_retry_transition(pending)
            with timings.measure("model_ms", self._monotonic):
                result = await self._classifier.classify(
                    snapshot,
                    run_key=pending.run_key.to_string(),
                )
        except TimeoutError:
            raise
        except (LiveAuthError, LiveContractError) as error:
            # 자격 증명은 다시 불러도 같은 답입니다. 여기서 안 세우면 활성 회의마다
            # poll 간격으로 유료 호출이 영원히 나갑니다.
            await self._outcomes.block_lane_for(pending.note_id, error, in_flight)
            return None
        except LiveRetryableError as error:
            await self._outcomes.record_retry(pending, error, in_flight)
            return None
        return _Classified(
            result, started_at, _milliseconds(self._clock()), _build_shortlist_report(result)
        )

    async def _write_request(
        self,
        pending: PendingAttempt,
        snapshot: LiveSnapshot,
        classified: _Classified,
        record: dict[str, JsonValue],
        in_flight: InFlightTransition,
        timings: DispatchTimings,
    ) -> PreparedAttempt | None:
        try:
            in_flight.current = self._outcomes.timeout_retry_transition(pending)
            with timings.measure("payload_prepare_ms", self._monotonic):
                prepared = await self._writer.write(snapshot, classified.result)
            return pending.as_prepared(prepared, record)
        except TimeoutError:
            raise
        except Exception as error:  # noqa: BLE001
            await self._outcomes.block_lane(
                pending.note_id, LaneStatus.BLOCKED_CONTRACT, error, in_flight
            )
            return None

    async def _save_prepared(self, pending: PendingAttempt, prepared: PreparedAttempt) -> None:
        if pending.retry_count:
            await self._repository.promote_prepared(prepared)
        else:
            await self._repository.save_prepared(prepared)


def _build_cycle_record(result: ClassificationResult) -> tuple[dict[str, JsonValue], str | None]:
    """주기 기록은 관측이라 조립이 실패해도 주기를 막지 않습니다.

    `_write_request` 의 try 밖에서 부릅니다. 그 except 는 lane 을 `BLOCKED_CONTRACT` 로
    막는 경로라 기록 실패가 거기로 흘러가면 회의가 멈춥니다.

    Returns:
        원장에 실을 문서와, 실패했으면 그 예외 종류.
    """
    try:
        return record_cycle(result).model_dump(mode="json"), None
    except Exception as error:  # noqa: BLE001
        return record_failure(error).model_dump(), type(error).__name__


def _build_shortlist_report(result: ClassificationResult) -> ShortlistReport:
    counts = Counter(item.channel.value for item in result.model_input.proposals)
    return ShortlistReport(
        size=len(result.model_input.proposals),
        unindexed=result.model_input.unindexed,
        channels=tuple(sorted(counts.items())),
    )


def _milliseconds(value: datetime) -> datetime:
    return value.replace(microsecond=value.microsecond // 1000 * 1000)
