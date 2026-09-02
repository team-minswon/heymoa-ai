from heymoa.application.dto.live_dispatch import LiveProgress, PreparedAttempt
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus
from heymoa.infrastructure.persistence.live_context.rows import (
    LiveContextAttemptRecord,
    LiveContextProgressRecord,
)

UNRESOLVED_STATUSES = (
    AttemptStatus.PREPARED,
    AttemptStatus.RETRYABLE_FAILURE,
    AttemptStatus.UNKNOWN_APPLY_RESULT,
)
WATERMARK_STATUSES = (AttemptStatus.PROCESSED, AttemptStatus.ABANDONED)
TERMINAL_STATUSES = (*WATERMARK_STATUSES, AttemptStatus.STALE)
COMMIT_STATUSES = (AttemptStatus.UNKNOWN_APPLY_RESULT, *TERMINAL_STATUSES)


def validate_attempt_shape(attempt: PreparedAttempt) -> None:
    if (
        attempt.from_sequence < 0
        or attempt.to_sequence < attempt.from_sequence
        or attempt.retry_count < 0
    ):
        raise ValueError("attempt의 sequence와 retry count가 올바르지 않습니다")


def validate_payload(attempt: PreparedAttempt) -> None:
    """payload 를 가진 **미해결** attempt 입니다. `UNKNOWN_APPLY_RESULT` 도 여기 듭니다.

    **상태까지 봅니다.** trio 만 보면 payload 가 남은 terminal 원장도 재전송 대상이 되어
    끝난 run 의 횟수를 올립니다.
    """
    validate_attempt_shape(attempt)
    if attempt.status not in UNRESOLVED_STATUSES or None in (
        attempt.snapshot_key,
        attempt.payload,
        attempt.payload_hash,
    ):
        raise ValueError("payload를 가진 미해결 attempt가 필요합니다")


def validate_prepared(attempt: PreparedAttempt) -> None:
    validate_attempt_shape(attempt)
    if attempt.status is not AttemptStatus.PREPARED or None in (
        attempt.snapshot_key,
        attempt.payload,
        attempt.payload_hash,
    ):
        raise ValueError("완성된 PREPARED attempt가 필요합니다")


def validate_direct_prepared(attempt: PreparedAttempt) -> None:
    validate_prepared(attempt)
    if attempt.retry_count != 0:
        raise ValueError("direct PREPARED attempt의 retry count는 0이어야 합니다")


def validate_retry(attempt: PreparedAttempt) -> None:
    validate_attempt_shape(attempt)
    trio = (attempt.snapshot_key, attempt.payload, attempt.payload_hash)
    if (
        attempt.status is not AttemptStatus.RETRYABLE_FAILURE
        or any(value is not None for value in trio)
        or attempt.retry_count <= 0
        or attempt.failure is None
    ):
        raise ValueError("payload 전 RETRYABLE_FAILURE attempt가 필요합니다")


def same_identity(row: LiveContextAttemptRecord, attempt: PreparedAttempt) -> bool:
    return (
        row.run_key == str(attempt.run_key)
        and row.note_id == str(attempt.note_id)
        and row.from_sequence == attempt.from_sequence
        and row.to_sequence == attempt.to_sequence
    )


def committed_retry_count(
    row: LiveContextAttemptRecord,
    attempt: PreparedAttempt,
    status: AttemptStatus,
) -> int:
    current = AttemptStatus(row.status)
    if current is not AttemptStatus.RETRYABLE_FAILURE:
        return row.retry_count
    if status is AttemptStatus.STALE:
        return row.retry_count
    if status is AttemptStatus.ABANDONED and row.retry_count == 2 and attempt.retry_count == 3:
        return attempt.retry_count
    raise ValueError("retry attempt의 terminal count 전이가 올바르지 않습니다")


def is_terminal_replay(
    row: LiveContextAttemptRecord,
    status: AttemptStatus,
    failure: str | None,
    watermark_sequence: int | None,
) -> bool:
    current = AttemptStatus(row.status)
    if current not in TERMINAL_STATUSES:
        return False
    same_result = (
        current is status
        and row.failure == failure
        and (status not in WATERMARK_STATUSES or watermark_sequence == row.to_sequence)
    )
    if not same_result:
        raise ValueError("terminal attempt의 결과는 바꿀 수 없습니다")
    return True


def advance_watermark(
    row: LiveContextProgressRecord,
    attempt_to_sequence: int,
    watermark_sequence: int | None,
) -> None:
    if watermark_sequence is None:
        raise ValueError("terminal 상태에는 watermark가 필요합니다")
    if watermark_sequence != attempt_to_sequence:
        raise ValueError("watermark는 attempt 종료 sequence와 같아야 합니다")
    if watermark_sequence < row.watermark_sequence:
        raise ValueError("watermark는 후퇴할 수 없습니다")
    if row.boundary_sequence is not None and watermark_sequence > row.boundary_sequence:
        raise ValueError("watermark는 종료 경계를 넘을 수 없습니다")
    row.watermark_sequence = watermark_sequence


def to_progress(row: LiveContextProgressRecord) -> LiveProgress:
    return LiveProgress(
        note_id=parse_tsid(row.note_id),
        watermark_sequence=row.watermark_sequence,
        boundary_sequence=row.boundary_sequence,
        lane_status=LaneStatus(row.lane_status),
        lane_failure=row.lane_failure,
    )


def to_attempt(row: LiveContextAttemptRecord) -> PreparedAttempt:
    return PreparedAttempt(
        run_key=parse_tsid(row.run_key),
        note_id=parse_tsid(row.note_id),
        from_sequence=row.from_sequence,
        to_sequence=row.to_sequence,
        snapshot_key=row.snapshot_key,
        payload=row.payload,
        payload_hash=row.payload_hash,
        status=AttemptStatus(row.status),
        retry_count=row.retry_count,
        republish_count=row.republish_count,
        failure=row.failure,
    )
