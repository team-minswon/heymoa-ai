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
    LiveUnknownApplyResultError,
)
from heymoa.application.interfaces.live.progress import LiveProgressRepository
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.services.live_dispatch.attempt import PendingAttempt
from heymoa.application.services.live_dispatch.deadlines import CycleIntent
from heymoa.domain.value_objects.live_dispatch import ApplyStatus, AttemptStatus, LaneStatus

CYCLE_TIMEOUT = "CYCLE_TIMEOUT"
_UNFINISHED = frozenset({AttemptStatus.PREPARED, AttemptStatus.UNKNOWN_APPLY_RESULT})
"""재-PUT 이 끝을 못 본 상태입니다. 이때만 횟수를 올립니다."""
REPUBLISH_EXHAUSTED = "REPUBLISH_EXHAUSTED"


class OutcomeWriter:
    def __init__(
        self, runs: LiveRuns, repository: LiveProgressRepository, max_failures: int
    ) -> None:
        self._runs = runs
        self._repository = repository
        self._max_failures = max_failures

    async def recover_attempt(
        self, attempt: PreparedAttempt, intent: CycleIntent
    ) -> AttemptStatus | None:
        """durable payload 를 가진 attempt 를 끝냅니다.

        **먼저 세고 나갑니다.** 나갔다 온 뒤에 세면 호출 중 종료·결과 불명·GET 실패가
        전부 상한을 우회합니다 — 셋 다 실제로 우회했습니다.

        상한을 넘으면 `ABANDONED` 로 전진시킵니다. 그 구간을 버리는 것이 아니라 **뒤를
        막지 않는 것**입니다 — 미해결 attempt 가 남으면 그 note 의 다음 batch 가 영원히
        시작되지 않습니다(`service._tick_note` 는 attempt 가 있으면 항상 재개합니다).
        포기 구간은 종료 뒤 재분류가 받습니다(APP-452 spec).
        """
        try:
            payload, payload_hash = self._durable_payload(attempt)
            attempt = await self._repository.count_republish(attempt)
            intent.transition = None
            result = await self._runs.recover_run(
                attempt.note_id,
                run_key=attempt.run_key.to_string(),
                expected_payload_hash=payload_hash,
            )
            # **server 가 이미 끝냈으면 그것이 정답입니다.** 상한 판정을 GET 앞에 두면
            # 우리 원장 commit 만 실패한 판에서 적용된 run 을 ABANDONED 로 덮습니다.
            if result is not None and result.status is not ApplyStatus.IN_PROGRESS:
                return await self.record_apply_result(attempt, result, intent)
            if attempt.republish_count > self._max_failures:
                return await self._abandon_exhausted(attempt, intent)
            return await self.apply_prepared(attempt, intent, payload)
        except LiveRecoveryTransientError as error:
            intent.failure = type(error).__name__
            if attempt.republish_count > self._max_failures:
                return await self._abandon_exhausted(attempt, intent)
            return attempt.status
        except LiveAuthError as error:
            await self.block_lane(attempt.note_id, LaneStatus.BLOCKED_AUTH, error, intent)
        except LiveContractError as error:
            await self.block_lane(attempt.note_id, LaneStatus.BLOCKED_CONTRACT, error, intent)
        return None

    async def _abandon_exhausted(
        self, attempt: PreparedAttempt, intent: CycleIntent
    ) -> AttemptStatus | None:
        """재전송 예산을 다 썼습니다. **사유는 그것이지 이전 실패가 아닙니다.**

        이전 failure 를 그대로 두면 지표와 후속 재분류가 "상한을 소진해서 버렸다" 를
        식별하지 못합니다.
        """
        return await self.record_terminal(
            attempt,
            AttemptStatus.ABANDONED,
            REPUBLISH_EXHAUSTED,
            attempt.to_sequence,
            intent,
        )

    async def apply_prepared(
        self,
        attempt: PreparedAttempt,
        intent: CycleIntent,
        payload: bytes | None = None,
    ) -> AttemptStatus | None:
        try:
            body = payload if payload is not None else self._durable_payload(attempt)[0]
            intent.transition = UnknownTransition(attempt, CYCLE_TIMEOUT)
            result = await self._runs.apply_run(
                attempt.note_id,
                run_key=attempt.run_key.to_string(),
                payload=body,
            )
            return await self.record_apply_result(attempt, result, intent)
        except LiveRetryableError as error:
            intent.failure = type(error).__name__
            return AttemptStatus.PREPARED
        except LiveUnknownApplyResultError as error:
            await self.record_unknown_result(attempt, error, intent)
        except LiveAuthError as error:
            await self.block_lane(attempt.note_id, LaneStatus.BLOCKED_AUTH, error, intent)
        except LiveContractError as error:
            await self.block_lane(attempt.note_id, LaneStatus.BLOCKED_CONTRACT, error, intent)
        return None

    async def record_apply_result(
        self, attempt: PreparedAttempt, result: ApplyResult, intent: CycleIntent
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
                attempt.note_id, LaneStatus.BLOCKED_CONTRACT, result.failure, intent
            )
            return None
        failure = (
            ApplyStatus.REJECTED_OUTPUT.value
            if result.status is ApplyStatus.REJECTED_OUTPUT
            else result.failure
        )
        return await self.record_terminal(attempt, outcome[0], failure, outcome[1], intent)

    async def record_retry(
        self, pending: PendingAttempt, failure: BaseException | str, intent: CycleIntent
    ) -> AttemptStatus:
        failed = pending.as_failed(self.failure_of(failure) or "retry")
        if failed.retry_count == self._max_failures:
            await self.record_terminal(
                failed,
                AttemptStatus.ABANDONED,
                failed.failure,
                failed.to_sequence,
                intent,
            )
            return AttemptStatus.ABANDONED
        intent.transition = RetryFailureTransition(failed)
        await self._repository.save_retryable_failure(failed)
        return AttemptStatus.RETRYABLE_FAILURE

    async def record_unknown_result(
        self, attempt: PreparedAttempt, failure: BaseException | str, intent: CycleIntent
    ) -> AttemptStatus:
        reason = self.failure_of(failure) or "unknown"
        intent.transition = UnknownTransition(attempt, reason)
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
        intent: CycleIntent,
    ) -> AttemptStatus:
        reason = self.failure_of(failure)
        intent.transition = TerminalTransition(attempt, status, reason, watermark)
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
        intent: CycleIntent,
    ) -> None:
        reason = self.failure_of(failure) or status.value
        intent.transition = LaneBlockTransition(note_id, status, reason)
        await self._repository.block_lane(note_id, status=status, failure=reason)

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
    def _durable_payload(attempt: PreparedAttempt) -> tuple[bytes, str]:
        if attempt.payload is None or attempt.payload_hash is None:
            raise LiveContractError("recovery attempt에 payload가 없습니다")
        return attempt.payload, attempt.payload_hash

    @staticmethod
    def failure_of(failure: BaseException | str | None) -> str | None:
        return type(failure).__name__ if isinstance(failure, BaseException) else failure
