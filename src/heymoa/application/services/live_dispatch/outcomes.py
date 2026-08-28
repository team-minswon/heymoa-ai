from heymoa.application.dto.live_dispatch import ApplyResult, PreparedAttempt
from heymoa.application.dto.live_transitions import (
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
from heymoa.application.services.live_dispatch.deadlines import CycleIntent
from heymoa.application.services.live_dispatch.models import PendingAttempt
from heymoa.domain.value_objects.live_dispatch import ApplyStatus, AttemptStatus, LaneStatus

MAX_FAILURES = 3
CYCLE_TIMEOUT = "CYCLE_TIMEOUT"


class OutcomeWriter:
    def __init__(self, runs: LiveRuns, repository: LiveProgressRepository) -> None:
        self._runs = runs
        self._repository = repository

    async def recover(self, attempt: PreparedAttempt, intent: CycleIntent) -> AttemptStatus | None:
        try:
            payload, payload_hash = self._payload(attempt)
            intent.transition = None
            result = await self._runs.recover(
                attempt.note_id,
                run_key=attempt.run_key.to_string(),
                expected_payload_hash=payload_hash,
            )
            if result is None:
                return await self.apply(attempt, intent, payload)
            if result.status is ApplyStatus.IN_PROGRESS:
                # **server 가 apply 중에 죽은 자리입니다.** run row 만 남고 아무도 그것을
                # 끝내지 않습니다 — server 에 워치독이 없어서, 우리가 다시 PUT 해야
                # 그쪽이 이어서 적용합니다(`ApplyContextClassificationRunService`).
                # 기다리면 그 회의의 watermark 가 영원히 안 움직입니다.
                return await self.apply(attempt, intent, payload)
            return await self.apply_result(attempt, result, intent)
        except LiveRecoveryTransientError as error:
            intent.failure = type(error).__name__
            return attempt.status
        except LiveAuthError as error:
            await self.block(attempt.note_id, LaneStatus.BLOCKED_AUTH, error, intent)
        except LiveContractError as error:
            await self.block(attempt.note_id, LaneStatus.BLOCKED_CONTRACT, error, intent)
        return None

    async def apply(
        self,
        attempt: PreparedAttempt,
        intent: CycleIntent,
        payload: bytes | None = None,
    ) -> AttemptStatus | None:
        try:
            body = payload if payload is not None else self._payload(attempt)[0]
            intent.transition = UnknownTransition(attempt, CYCLE_TIMEOUT)
            result = await self._runs.apply(
                attempt.note_id,
                run_key=attempt.run_key.to_string(),
                payload=body,
            )
            return await self.apply_result(attempt, result, intent)
        except LiveRetryableError as error:
            intent.failure = type(error).__name__
            return AttemptStatus.PREPARED
        except LiveUnknownApplyResultError as error:
            await self.unknown(attempt, error, intent)
        except LiveAuthError as error:
            await self.block(attempt.note_id, LaneStatus.BLOCKED_AUTH, error, intent)
        except LiveContractError as error:
            await self.block(attempt.note_id, LaneStatus.BLOCKED_CONTRACT, error, intent)
        return None

    async def apply_result(
        self, attempt: PreparedAttempt, result: ApplyResult, intent: CycleIntent
    ) -> AttemptStatus | None:
        outcomes = {
            ApplyStatus.APPLIED: (AttemptStatus.PROCESSED, attempt.to_sequence),
            ApplyStatus.PARTIAL_RECORDED: (AttemptStatus.PROCESSED, attempt.to_sequence),
            ApplyStatus.REJECTED_OUTPUT: (AttemptStatus.ABANDONED, attempt.to_sequence),
            ApplyStatus.REJECTED_STALE: (AttemptStatus.STALE, None),
        }
        outcome = outcomes.get(result.status)
        if outcome is None:
            await self.block(attempt.note_id, LaneStatus.BLOCKED_CONTRACT, result.failure, intent)
            return None
        failure = (
            ApplyStatus.REJECTED_OUTPUT.value
            if result.status is ApplyStatus.REJECTED_OUTPUT
            else result.failure
        )
        return await self.terminal(attempt, outcome[0], failure, outcome[1], intent)

    async def retry(
        self, pending: PendingAttempt, failure: BaseException | str, intent: CycleIntent
    ) -> AttemptStatus:
        failed = pending.failed(self.failure(failure) or "retry")
        if failed.retry_count == MAX_FAILURES:
            await self.terminal(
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

    async def unknown(
        self, attempt: PreparedAttempt, failure: BaseException | str, intent: CycleIntent
    ) -> AttemptStatus:
        reason = self.failure(failure) or "unknown"
        intent.transition = UnknownTransition(attempt, reason)
        await self._repository.commit_terminal(
            attempt,
            status=AttemptStatus.UNKNOWN_APPLY_RESULT,
            failure=reason,
            watermark_sequence=None,
        )
        return AttemptStatus.UNKNOWN_APPLY_RESULT

    async def terminal(
        self,
        attempt: PreparedAttempt,
        status: AttemptStatus,
        failure: BaseException | str | None,
        watermark: int | None,
        intent: CycleIntent,
    ) -> AttemptStatus:
        reason = self.failure(failure)
        intent.transition = TerminalTransition(attempt, status, reason, watermark)
        await self._repository.commit_terminal(
            attempt,
            status=status,
            failure=reason,
            watermark_sequence=watermark,
        )
        return status

    async def block(
        self,
        note_id: Tsid,
        status: LaneStatus,
        failure: BaseException | str | None,
        intent: CycleIntent,
    ) -> None:
        reason = self.failure(failure) or status.value
        intent.transition = LaneBlockTransition(note_id, status, reason)
        await self._repository.block_lane(note_id, status=status, failure=reason)

    @staticmethod
    def timeout_retry(pending: PendingAttempt) -> DurableTransition:
        failed = pending.failed(CYCLE_TIMEOUT)
        if failed.retry_count == MAX_FAILURES:
            return TerminalTransition(
                failed,
                AttemptStatus.ABANDONED,
                CYCLE_TIMEOUT,
                failed.to_sequence,
            )
        return RetryFailureTransition(failed)

    @staticmethod
    def _payload(attempt: PreparedAttempt) -> tuple[bytes, str]:
        if attempt.payload is None or attempt.payload_hash is None:
            raise LiveContractError("recovery attempt에 payload가 없습니다")
        return attempt.payload, attempt.payload_hash

    @staticmethod
    def failure(failure: BaseException | str | None) -> str | None:
        return type(failure).__name__ if isinstance(failure, BaseException) else failure
