from dataclasses import dataclass

from heymoa.application.dto.live.dispatch import ApplyResult, PreparedAttempt
from heymoa.application.dto.live.transitions import (
    DurableTransition,
    LaneBlockTransition,
    RetryFailureTransition,
    TerminalTransition,
    UnknownTransition,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.errors import (
    LiveAuthError,
    LiveContractError,
    LiveRecoveryTransientError,
    LiveRetryableError,
    LiveSnapshotStoppedError,
    LiveUnknownApplyResultError,
)
from heymoa.application.interfaces.live.progress import LiveProgressRepository
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.services.live_dispatch.attempt import PendingAttempt
from heymoa.application.services.live_dispatch.deadlines import InFlightTransition
from heymoa.domain.value_objects.live_dispatch import ApplyStatus, AttemptStatus, LaneStatus

CYCLE_TIMEOUT = "CYCLE_TIMEOUT"
_UNFINISHED = frozenset({AttemptStatus.PREPARED, AttemptStatus.UNKNOWN_APPLY_RESULT})
"""재-PUT 이 끝을 못 본 상태입니다. 이때만 횟수를 올립니다."""
REPUBLISH_EXHAUSTED = "REPUBLISH_EXHAUSTED"

_LANE_STATUS_BY_ERROR: dict[type[Exception], LaneStatus] = {
    LiveSnapshotStoppedError: LaneStatus.STOPPED_NOT_FOUND,
    LiveAuthError: LaneStatus.BLOCKED_AUTH,
}


def lane_status_for(error: Exception) -> LaneStatus:
    """lane 을 세우는 실패가 어느 상태로 서나입니다. 표에 없으면 계약 위반으로 섭니다.

    어느 실패가 lane 을 세우는지는 부르는 자리가 정합니다 — 같은 예외가 자리에 따라 재시도가
    되기도 합니다.
    """
    return next(
        (status for kind, status in _LANE_STATUS_BY_ERROR.items() if isinstance(error, kind)),
        LaneStatus.BLOCKED_CONTRACT,
    )


@dataclass(frozen=True, slots=True)
class AttemptOutcome:
    """apply 나 회수가 시도 하나에 남긴 결과입니다.

    Attributes:
        status: 시도의 상태. lane 이 섰으면 `None`.
        failure: durable 상태를 안 바꾸고 지나간 실패의 유형. **없으면 지표가 그것을 정상으로
            셉니다** — 재시도로 넘긴 apply·회수 실패는 원장에 흔적이 없어서, 여기 안 실으면
            server 장애가 모든 회의에 번져도 실패율이 안 오릅니다.
    """

    status: AttemptStatus | None
    failure: str | None = None


class OutcomeWriter:
    """시도의 결과를 원장에 쓰고, 진행 중인 durable 전이를 `InFlightTransition` 에 적어 둡니다."""

    def __init__(
        self, runs: LiveRuns, repository: LiveProgressRepository, max_failures: int
    ) -> None:
        self._runs = runs
        self._repository = repository
        self._max_failures = max_failures

    async def recover_attempt(
        self, attempt: PreparedAttempt, in_flight: InFlightTransition
    ) -> AttemptOutcome:
        """durable payload 를 가진 attempt 를 끝냅니다.

        **먼저 세고 나갑니다.** 나갔다 온 뒤에 세면 호출 중 종료·결과 불명·GET 실패가
        전부 상한을 우회합니다 — 셋 다 실제로 우회했습니다.

        상한을 넘으면 `ABANDONED` 로 전진시킵니다. 그 구간을 버리는 것이 아니라 **뒤를
        막지 않는 것**입니다 — 미해결 attempt 가 남으면 그 note 의 다음 batch 가 영원히
        시작되지 않습니다(`service._tick_note` 는 attempt 가 있으면 항상 재개합니다).
        포기 구간은 종료 뒤 재분류가 받습니다(APP-452 spec).
        """
        try:
            payload = self._durable_payload(attempt)
            attempt = await self._repository.count_republish(attempt)
            in_flight.current = None
            result = await self._runs.recover_run(
                attempt.note_id,
                run_key=attempt.run_key.to_string(),
            )
            # **server 가 이미 끝냈으면 그것이 정답입니다.** 상한 판정을 GET 앞에 두면
            # 우리 원장 commit 만 실패한 판에서 적용된 run 을 ABANDONED 로 덮습니다.
            if result is not None and result.status is not ApplyStatus.IN_PROGRESS:
                return AttemptOutcome(await self.record_apply_result(attempt, result, in_flight))
            if attempt.republish_count > self._max_failures:
                return AttemptOutcome(await self._abandon_exhausted(attempt, in_flight))
            return await self.apply_prepared(attempt, in_flight, payload)
        except LiveRecoveryTransientError as error:
            failure = type(error).__name__
            if attempt.republish_count > self._max_failures:
                return AttemptOutcome(await self._abandon_exhausted(attempt, in_flight), failure)
            return AttemptOutcome(attempt.status, failure)
        except (LiveAuthError, LiveContractError) as error:
            await self.block_lane_for(attempt.note_id, error, in_flight)
        return AttemptOutcome(None)

    async def _abandon_exhausted(
        self, attempt: PreparedAttempt, in_flight: InFlightTransition
    ) -> AttemptStatus:
        """재전송 예산을 다 썼습니다. **사유는 그것이지 이전 실패가 아닙니다.**

        이전 failure 를 그대로 두면 지표와 후속 재분류가 "상한을 소진해서 버렸다" 를
        식별하지 못합니다.
        """
        return await self.record_terminal(
            attempt,
            AttemptStatus.ABANDONED,
            REPUBLISH_EXHAUSTED,
            attempt.to_sequence,
            in_flight,
        )

    async def apply_prepared(
        self,
        attempt: PreparedAttempt,
        in_flight: InFlightTransition,
        payload: bytes | None = None,
    ) -> AttemptOutcome:
        """durable payload 를 서버에 적용하고 결과를 원장에 씁니다.

        Args:
            attempt: payload 가 원장에 남은 시도.
            in_flight: PUT 이 마감에 걸리면 `UNKNOWN_APPLY_RESULT` 로 재생할 전이를 적는 자리.
            payload: 회수 경로가 이미 읽어 둔 바이트. 없으면 attempt 에서 꺼냅니다.

        Returns:
            시도의 상태와, 재시도로 넘긴 실패가 있으면 그 유형.
        """
        try:
            body = payload if payload is not None else self._durable_payload(attempt)
            in_flight.current = UnknownTransition(attempt, CYCLE_TIMEOUT)
            result = await self._runs.apply_run(
                attempt.note_id,
                run_key=attempt.run_key.to_string(),
                payload=body,
            )
            return AttemptOutcome(await self.record_apply_result(attempt, result, in_flight))
        except LiveRetryableError as error:
            return AttemptOutcome(AttemptStatus.PREPARED, type(error).__name__)
        except LiveUnknownApplyResultError as error:
            await self.record_unknown_result(attempt, error, in_flight)
        except (LiveAuthError, LiveContractError) as error:
            await self.block_lane_for(attempt.note_id, error, in_flight)
        return AttemptOutcome(None)

    async def record_apply_result(
        self, attempt: PreparedAttempt, result: ApplyResult, in_flight: InFlightTransition
    ) -> AttemptStatus | None:
        outcomes = {
            ApplyStatus.APPLIED: (AttemptStatus.PROCESSED, attempt.to_sequence),
            ApplyStatus.PARTIAL_RECORDED: (AttemptStatus.PROCESSED, attempt.to_sequence),
            ApplyStatus.REJECTED_OUTPUT: (AttemptStatus.ABANDONED, attempt.to_sequence),
            # **거절은 시도 하나를 끝냅니다.** 표 밖으로 두면 lane 이 서고, 불변식 위반은
            # 결정적이라 그 회의의 실시간 분석이 영구히 멈춥니다.
            ApplyStatus.REJECTED_INVALID: (AttemptStatus.ABANDONED, attempt.to_sequence),
            ApplyStatus.REJECTED_STALE: (AttemptStatus.STALE, None),
        }
        outcome = outcomes.get(result.status)
        if outcome is None:
            await self.block_lane(
                attempt.note_id, LaneStatus.BLOCKED_CONTRACT, result.failure, in_flight
            )
            return None
        failure = (
            ApplyStatus.REJECTED_OUTPUT.value
            if result.status is ApplyStatus.REJECTED_OUTPUT
            else result.failure
        )
        return await self.record_terminal(attempt, outcome[0], failure, outcome[1], in_flight)

    async def record_retry(
        self, pending: PendingAttempt, failure: BaseException | str, in_flight: InFlightTransition
    ) -> AttemptStatus:
        failed = pending.as_failed(self.failure_of(failure) or "retry")
        if failed.retry_count == self._max_failures:
            await self.record_terminal(
                failed,
                AttemptStatus.ABANDONED,
                failed.failure,
                failed.to_sequence,
                in_flight,
            )
            return AttemptStatus.ABANDONED
        in_flight.current = RetryFailureTransition(failed)
        await self._repository.save_retryable_failure(failed)
        return AttemptStatus.RETRYABLE_FAILURE

    async def record_unknown_result(
        self, attempt: PreparedAttempt, failure: BaseException | str, in_flight: InFlightTransition
    ) -> AttemptStatus:
        reason = self.failure_of(failure) or "unknown"
        in_flight.current = UnknownTransition(attempt, reason)
        await self._repository.commit_terminal(
            attempt,
            status=AttemptStatus.UNKNOWN_APPLY_RESULT,
            failure=reason,
            watermark_sequence=None,
        )
        return AttemptStatus.UNKNOWN_APPLY_RESULT

    async def record_terminal(
        self,
        attempt: PreparedAttempt,
        status: AttemptStatus,
        failure: BaseException | str | None,
        watermark: int | None,
        in_flight: InFlightTransition,
    ) -> AttemptStatus:
        reason = self.failure_of(failure)
        in_flight.current = TerminalTransition(attempt, status, reason, watermark)
        await self._repository.commit_terminal(
            attempt,
            status=status,
            failure=reason,
            watermark_sequence=watermark,
        )
        return status

    async def block_lane(
        self,
        note_id: Tsid,
        status: LaneStatus,
        failure: BaseException | str | None,
        in_flight: InFlightTransition,
    ) -> None:
        reason = self.failure_of(failure) or status.value
        in_flight.current = LaneBlockTransition(note_id, status, reason)
        await self._repository.block_lane(note_id, status=status, failure=reason)

    async def block_lane_for(
        self, note_id: Tsid, error: Exception, in_flight: InFlightTransition
    ) -> None:
        await self.block_lane(note_id, lane_status_for(error), error, in_flight)

    def timeout_retry_transition(self, pending: PendingAttempt) -> DurableTransition:
        failed = pending.as_failed(CYCLE_TIMEOUT)
        if failed.retry_count == self._max_failures:
            return TerminalTransition(
                failed,
                AttemptStatus.ABANDONED,
                CYCLE_TIMEOUT,
                failed.to_sequence,
            )
        return RetryFailureTransition(failed)

    @staticmethod
    def _durable_payload(attempt: PreparedAttempt) -> bytes:
        if attempt.payload is None:
            raise LiveContractError("recovery attempt에 payload가 없습니다")
        return attempt.payload

    @staticmethod
    def failure_of(failure: BaseException | str | None) -> str | None:
        return type(failure).__name__ if isinstance(failure, BaseException) else failure
