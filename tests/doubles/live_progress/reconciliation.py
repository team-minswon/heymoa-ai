from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from heymoa.application.dto.live.dispatch import PreparedAttempt
from heymoa.application.dto.live.transitions import (
    BoundaryTransition,
    DurableTransition,
    LaneBlockTransition,
    PreparedTransition,
    RetryFailureTransition,
    TerminalTransition,
    UnknownTransition,
)
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus
from tests.doubles.live_progress.validation import (
    TERMINAL,
    WATERMARK,
    require_identity,
    require_payload,
    require_payload_count,
    validate_attempt_shape,
    validate_direct_prepared,
    validate_prepared,
    validate_retry,
)

if TYPE_CHECKING:
    from tests.doubles.live_progress.repository import FakeLiveProgressRepository


async def reconcile(repository: FakeLiveProgressRepository, transition: DurableTransition) -> None:
    if isinstance(transition, BoundaryTransition):
        await repository.save_boundary(transition.note_id, transition.boundary_sequence)
    elif isinstance(transition, RetryFailureTransition):
        await _retry(repository, transition.attempt)
    elif isinstance(transition, PreparedTransition):
        await _prepared(repository, transition)
    elif isinstance(transition, LaneBlockTransition):
        await _lane(repository, transition)
    elif isinstance(transition, UnknownTransition):
        await _unknown(repository, transition)
    elif isinstance(transition, TerminalTransition):
        await _terminal(repository, transition)


async def _retry(repository: FakeLiveProgressRepository, attempt: PreparedAttempt) -> None:
    validate_retry(attempt)
    current = repository.find(attempt.run_key)
    if current is not None and current.status is not AttemptStatus.RETRYABLE_FAILURE:
        require_identity(current, attempt)
        return
    await repository.save_retryable_failure(attempt)


async def _prepared(repository: FakeLiveProgressRepository, transition: PreparedTransition) -> None:
    attempt = transition.attempt
    if transition.promotion:
        validate_prepared(attempt)
    else:
        validate_direct_prepared(attempt)
    current = repository.find(attempt.run_key)
    if current is None:
        if transition.promotion:
            raise ValueError("승격할 retry attempt를 찾을 수 없습니다")
        await repository.save_prepared(attempt)
        return
    require_identity(current, attempt)
    if current.status is AttemptStatus.RETRYABLE_FAILURE:
        if not transition.promotion:
            raise ValueError("retry row에 direct PREPARED를 재생할 수 없습니다")
        await repository.promote_prepared(attempt)
        return
    require_payload_count(current, attempt)


async def _lane(repository: FakeLiveProgressRepository, transition: LaneBlockTransition) -> None:
    current = repository.progress.get(transition.note_id)
    if current is not None and current.lane_status is not LaneStatus.ACTIVE:
        if (
            current.lane_status is not transition.status
            or current.lane_failure != transition.failure
        ):
            raise ValueError("이미 차단된 lane의 결과는 바꿀 수 없습니다")
        return
    await repository.block_lane(
        transition.note_id, status=transition.status, failure=transition.failure
    )


async def _unknown(repository: FakeLiveProgressRepository, transition: UnknownTransition) -> None:
    validate_attempt_shape(transition.attempt)
    if not transition.failure:
        raise ValueError("미확정 apply 실패 원인이 필요합니다")
    current = repository.find(transition.attempt.run_key)
    if current is None:
        raise ValueError("저장된 attempt를 찾을 수 없습니다")
    require_identity(current, transition.attempt)
    require_payload_count(current, transition.attempt)
    if current.status in TERMINAL:
        return
    if current.status is AttemptStatus.UNKNOWN_APPLY_RESULT:
        if current.failure != transition.failure:
            raise ValueError("UNKNOWN failure가 일치하지 않습니다")
        return
    if current.status is not AttemptStatus.PREPARED:
        raise ValueError("PREPARED attempt만 UNKNOWN으로 바꿀 수 있습니다")
    await repository.commit_terminal(
        transition.attempt,
        status=AttemptStatus.UNKNOWN_APPLY_RESULT,
        failure=transition.failure,
        watermark_sequence=None,
    )


async def _terminal(repository: FakeLiveProgressRepository, transition: TerminalTransition) -> None:
    validate_attempt_shape(transition.attempt)
    if transition.status not in TERMINAL:
        raise ValueError("terminal 상태를 지정해야 합니다")
    current = repository.find(transition.attempt.run_key)
    if current is None:
        raise ValueError("저장된 attempt를 찾을 수 없습니다")
    require_identity(current, transition.attempt)
    if current.status in TERMINAL:
        expected = replace(
            transition.attempt,
            status=transition.status,
            failure=transition.failure,
        )
        if current != expected:
            raise ValueError("terminal attempt의 결과는 바꿀 수 없습니다")
        expected_watermark = current.to_sequence if current.status in WATERMARK else None
        if transition.watermark_sequence != expected_watermark:
            raise ValueError("terminal watermark intent가 일치하지 않습니다")
        return
    require_payload(current, transition.attempt)
    await repository.commit_terminal(
        transition.attempt,
        status=transition.status,
        failure=transition.failure,
        watermark_sequence=transition.watermark_sequence,
    )
