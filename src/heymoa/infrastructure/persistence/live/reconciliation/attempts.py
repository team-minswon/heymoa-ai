from typing import cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from heymoa.application.dto.live.dispatch import PreparedAttempt
from heymoa.application.dto.live.transitions import (
    PreparedTransition,
    TerminalTransition,
    UnknownTransition,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.live_dispatch import AttemptStatus
from heymoa.infrastructure.persistence.live.reconciliation.progress import lock_progress
from heymoa.infrastructure.persistence.live.rows import LiveContextAttemptRecord
from heymoa.infrastructure.persistence.live.statements import (
    attempt_row_query,
    ensure_progress_statement,
)
from heymoa.infrastructure.persistence.live.transitions import (
    TERMINAL_STATUSES,
    UNRESOLVED_STATUSES,
    WATERMARK_STATUSES,
    advance_watermark,
    committed_retry_count,
    has_same_identity,
    validate_attempt_shape,
    validate_direct_prepared,
    validate_prepared,
    validate_retry,
)


async def reconcile_retry(session: AsyncSession, attempt: PreparedAttempt) -> None:
    validate_retry(attempt)
    row = await _lock_attempt(session, attempt.run_key)
    if row is None:
        if attempt.retry_count != 1:
            raise ValueError("첫 retry intent의 count는 1이어야 합니다")
        await _reject_other_unresolved(session, attempt)
        await session.execute(ensure_progress_statement(attempt.note_id))
        session.add(attempt_row_query(attempt))
        return
    _require_identity(row, attempt)
    if AttemptStatus(row.status) is not AttemptStatus.RETRYABLE_FAILURE:
        return
    if row.retry_count == attempt.retry_count and row.failure == attempt.failure:
        return
    if row.retry_count + 1 != attempt.retry_count:
        raise ValueError("retry count는 한 단계씩만 늘릴 수 있습니다")
    row.retry_count = attempt.retry_count
    row.failure = attempt.failure


async def reconcile_prepared(session: AsyncSession, transition: PreparedTransition) -> None:
    attempt = transition.attempt
    if transition.promotion:
        validate_prepared(attempt)
    else:
        validate_direct_prepared(attempt)
    row = await _lock_attempt(session, attempt.run_key)
    if row is None:
        if transition.promotion:
            raise ValueError("승격할 retry attempt를 찾을 수 없습니다")
        await _reject_other_unresolved(session, attempt)
        await session.execute(ensure_progress_statement(attempt.note_id))
        session.add(attempt_row_query(attempt))
        return
    _require_identity(row, attempt)
    current = AttemptStatus(row.status)
    if current is AttemptStatus.RETRYABLE_FAILURE:
        _promote(row, attempt, transition.promotion)
        return
    _require_payload_and_count(row, attempt)


async def reconcile_unknown(session: AsyncSession, transition: UnknownTransition) -> None:
    validate_attempt_shape(transition.attempt)
    if not transition.failure:
        raise ValueError("미확정 apply 실패 원인이 필요합니다")
    row = await _required_attempt(session, transition.attempt.run_key)
    _require_identity(row, transition.attempt)
    _require_payload_and_count(row, transition.attempt)
    current = AttemptStatus(row.status)
    if current in TERMINAL_STATUSES:
        return
    if current is AttemptStatus.PREPARED:
        row.status = AttemptStatus.UNKNOWN_APPLY_RESULT.value
        row.failure = transition.failure
        return
    if current is not AttemptStatus.UNKNOWN_APPLY_RESULT or row.failure != transition.failure:
        raise ValueError("UNKNOWN_APPLY_RESULT를 정확히 재생할 수 없습니다")


async def reconcile_terminal(session: AsyncSession, transition: TerminalTransition) -> None:
    validate_attempt_shape(transition.attempt)
    if transition.status not in TERMINAL_STATUSES:
        raise ValueError("terminal 상태를 지정해야 합니다")
    row = await _required_attempt(session, transition.attempt.run_key)
    _require_identity(row, transition.attempt)
    if AttemptStatus(row.status) in TERMINAL_STATUSES:
        _require_terminal_replay(row, transition)
        return
    _require_terminal_source(row, transition)
    progress = await lock_progress(session, transition.attempt.note_id)
    if progress is None:
        raise ValueError("저장된 진행 상태를 찾을 수 없습니다")
    row.retry_count = committed_retry_count(row, transition.attempt, transition.status)
    row.status = transition.status.value
    row.failure = transition.failure
    await session.flush()
    if transition.status in WATERMARK_STATUSES:
        advance_watermark(progress, row.to_sequence, transition.watermark_sequence)
    elif transition.watermark_sequence is not None:
        raise ValueError("STALE terminal은 watermark를 바꾸지 않습니다")


def _promote(row: LiveContextAttemptRecord, attempt: PreparedAttempt, promotion: bool) -> None:
    if not promotion or row.retry_count != attempt.retry_count:
        raise ValueError("같은 retry attempt만 PREPARED로 승격할 수 있습니다")
    row.snapshot_key = attempt.snapshot_key
    row.payload = attempt.payload
    row.payload_hash = attempt.payload_hash
    row.status = AttemptStatus.PREPARED.value
    row.failure = attempt.failure


def _require_terminal_source(row: LiveContextAttemptRecord, transition: TerminalTransition) -> None:
    attempt = transition.attempt
    _require_payload(row, attempt)
    if AttemptStatus(row.status) is AttemptStatus.RETRYABLE_FAILURE:
        expected = row.retry_count + (transition.status is AttemptStatus.ABANDONED)
        if attempt.retry_count != expected:
            raise ValueError("terminal retry count가 일치하지 않습니다")
    elif attempt.retry_count != row.retry_count:
        raise ValueError("attempt retry count가 일치하지 않습니다")


def _require_terminal_replay(row: LiveContextAttemptRecord, transition: TerminalTransition) -> None:
    _require_payload(row, transition.attempt)
    if (
        AttemptStatus(row.status) is not transition.status
        or row.retry_count != transition.attempt.retry_count
        or row.failure != transition.failure
    ):
        raise ValueError("terminal attempt의 결과는 바꿀 수 없습니다")
    expected = row.to_sequence if transition.status in WATERMARK_STATUSES else None
    if transition.watermark_sequence != expected:
        raise ValueError("terminal watermark intent가 일치하지 않습니다")


async def _required_attempt(session: AsyncSession, run_key: Tsid) -> LiveContextAttemptRecord:
    row = await _lock_attempt(session, run_key)
    if row is None:
        raise ValueError("저장된 attempt를 찾을 수 없습니다")
    return row


async def _lock_attempt(session: AsyncSession, run_key: Tsid) -> LiveContextAttemptRecord | None:
    return cast(
        LiveContextAttemptRecord | None,
        await session.scalar(
            select(LiveContextAttemptRecord)
            .where(LiveContextAttemptRecord.run_key == str(run_key))
            .with_for_update()
        ),
    )


async def _reject_other_unresolved(session: AsyncSession, attempt: PreparedAttempt) -> None:
    other = await session.scalar(
        select(LiveContextAttemptRecord)
        .where(
            LiveContextAttemptRecord.note_id == str(attempt.note_id),
            LiveContextAttemptRecord.status.in_(status.value for status in UNRESOLVED_STATUSES),
        )
        .with_for_update()
    )
    if other is not None:
        raise ValueError("같은 note에 다른 unresolved attempt가 있습니다")


def _require_identity(row: LiveContextAttemptRecord, attempt: PreparedAttempt) -> None:
    if not has_same_identity(row, attempt):
        raise ValueError("attempt의 identity는 바꿀 수 없습니다")


def _require_payload(row: LiveContextAttemptRecord, attempt: PreparedAttempt) -> None:
    if (row.snapshot_key, row.payload, row.payload_hash) != (
        attempt.snapshot_key,
        attempt.payload,
        attempt.payload_hash,
    ):
        raise ValueError("attempt payload는 바꿀 수 없습니다")


def _require_payload_and_count(row: LiveContextAttemptRecord, attempt: PreparedAttempt) -> None:
    _require_payload(row, attempt)
    if row.retry_count != attempt.retry_count:
        raise ValueError("attempt retry count가 일치하지 않습니다")
