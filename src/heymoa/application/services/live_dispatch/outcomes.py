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
REPUBLISH_REST_TICKS = 3
"""재전송이 실패하면 쉬는 tick 수입니다. 1초 폴링에서 요청이 4tick 에 두 번으로 줄어듭니다."""


class OutcomeWriter:
    def __init__(self, runs: LiveRuns, repository: LiveProgressRepository) -> None:
        self._runs = runs
        self._repository = repository
        self._republish_rest: dict[str, int] = {}

    async def recover(self, attempt: PreparedAttempt, intent: CycleIntent) -> AttemptStatus | None:
        try:
            payload, payload_hash = self._payload(attempt)
            intent.transition = None
            result = await self._runs.recover(
                attempt.note_id,
                run_key=attempt.run_key.to_string(),
                expected_payload_hash=payload_hash,
            )
            if result is None or result.status is ApplyStatus.IN_PROGRESS:
                return await self._republish(attempt, intent, payload)
            self._republish_rest.pop(str(attempt.note_id), None)
            return await self.apply_result(attempt, result, intent)
        except LiveRecoveryTransientError as error:
            intent.failure = type(error).__name__
            return attempt.status
        except LiveAuthError as error:
            await self.block(attempt.note_id, LaneStatus.BLOCKED_AUTH, error, intent)
        except LiveContractError as error:
            await self.block(attempt.note_id, LaneStatus.BLOCKED_CONTRACT, error, intent)
        return None

    async def _republish(
        self, attempt: PreparedAttempt, intent: CycleIntent, payload: bytes
    ) -> AttemptStatus | None:
        """durable payload 를 다시 PUT 합니다. **두 자리에서 옵니다.**

        `404` 는 server 가 아직 그 run 을 못 본 것이고, `IN_PROGRESS` 는 server 가 apply
        중에 죽어 run row 만 남은 것입니다. 뒤엣것은 우리가 다시 PUT 해야 그쪽이 이어서
        적용합니다(`ApplyContextClassificationRunService`) — server 에 워치독이 없어서
        기다리면 그 회의의 watermark 가 안 움직입니다.

        **막는 것은 증폭이지 재전송이 아닙니다.** 실패하면 몇 tick 쉽니다. 상한을 세어
        포기하는 판을 한 번 만들었다가 되돌렸습니다 — `ABANDONED` 는 watermark 를 전진시켜서
        **server 가 고장 난 것 때문에 우리가 분석 구간 하나를 버리는** 셈이 됩니다.
        쉬면 server 가 돌아오는 순간 저절로 이어집니다.

        쉬는 횟수는 메모리에 둡니다. 프로세스가 다시 뜨면 한 번 더 밀어 보는데, 상한이
        아니라 간격이라 그때 잃는 것이 한 번뿐입니다.
        """
        note = str(attempt.note_id)
        if resting := self._republish_rest.get(note, 0):
            self._republish_rest[note] = resting - 1
            return attempt.status
        status = await self.apply(attempt, intent, payload)
        if status in _UNFINISHED or status is None:
            self._republish_rest[note] = REPUBLISH_REST_TICKS
        else:
            self._republish_rest.pop(note, None)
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
