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
_UNFINISHED = frozenset({AttemptStatus.PREPARED, AttemptStatus.UNKNOWN_APPLY_RESULT})
"""재-PUT 이 끝을 못 본 상태입니다. 이때만 횟수를 올립니다."""
IN_PROGRESS_STUCK = "IN_PROGRESS_STUCK"


class OutcomeWriter:
    def __init__(self, runs: LiveRuns, repository: LiveProgressRepository) -> None:
        self._runs = runs
        self._repository = repository
        self._in_progress_pushes: dict[str, int] = {}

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
                return await self._resume_in_progress(attempt, intent, payload)
            return await self.apply_result(attempt, result, intent)
        except LiveRecoveryTransientError as error:
            intent.failure = type(error).__name__
            return attempt.status
        except LiveAuthError as error:
            await self.block(attempt.note_id, LaneStatus.BLOCKED_AUTH, error, intent)
        except LiveContractError as error:
            await self.block(attempt.note_id, LaneStatus.BLOCKED_CONTRACT, error, intent)
        return None

    async def _resume_in_progress(
        self, attempt: PreparedAttempt, intent: CycleIntent, payload: bytes
    ) -> AttemptStatus | None:
        """server 가 apply 중에 죽은 자리를 우리가 밀어 줍니다.

        run row 만 남고 아무도 그것을 끝내지 않습니다 — server 에 워치독이 없어서, 다시
        PUT 해야 그쪽이 이어서 적용합니다(`ApplyContextClassificationRunService`).

        **다만 무한히 밀지 않습니다.** PUT 이 매번 실패하면 tick 마다 GET·PUT 두 번이
        나가서 server 장애를 증폭합니다. `MAX_FAILURES` 번 밀고도 안 끝나면 포기합니다.

        **횟수는 메모리에만 둡니다.** 원장의 `retry_count` 는 payload 를 만들기 전 재시도의
        것이고, 그 상태(`RETRYABLE_FAILURE`)는 payload 가 없어야 한다는 불변식을 갖습니다 —
        여기서 세면 지켜야 할 payload 를 버리게 됩니다. 프로세스가 다시 뜨면 한 번 더
        밀어 보는데, 그 사이 server 가 고쳐졌을 수 있으므로 그것이 맞습니다.
        """
        run_key = attempt.run_key.to_string()
        if self._in_progress_pushes.get(run_key, 0) >= MAX_FAILURES:
            self._in_progress_pushes.pop(run_key, None)
            return await self.terminal(
                attempt,
                AttemptStatus.ABANDONED,
                IN_PROGRESS_STUCK,
                attempt.to_sequence,
                intent,
            )
        status = await self.apply(attempt, intent, payload)
        if status in _UNFINISHED:
            self._in_progress_pushes[run_key] = self._in_progress_pushes.get(run_key, 0) + 1
        else:
            self._in_progress_pushes.pop(run_key, None)
        return status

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
