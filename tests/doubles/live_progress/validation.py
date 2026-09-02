from heymoa.application.dto.live.dispatch import LiveProgress, PreparedAttempt
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus

UNRESOLVED = {
    AttemptStatus.PREPARED,
    AttemptStatus.RETRYABLE_FAILURE,
    AttemptStatus.UNKNOWN_APPLY_RESULT,
}
TERMINAL = {AttemptStatus.PROCESSED, AttemptStatus.ABANDONED, AttemptStatus.STALE}
WATERMARK = {AttemptStatus.PROCESSED, AttemptStatus.ABANDONED}


def validate_progress(progress: LiveProgress) -> None:
    if progress.watermark_sequence < 0 or (
        progress.boundary_sequence is not None
        and (
            progress.boundary_sequence < 0
            or progress.watermark_sequence > progress.boundary_sequence
        )
    ):
        raise ValueError("progress fixture의 sequence가 잘못됐습니다")
    valid_lane = (progress.lane_status is LaneStatus.ACTIVE) == (progress.lane_failure is None)
    if not valid_lane:
        raise ValueError("progress fixture의 lane 상태가 잘못됐습니다")


def validate_attempt(attempt: PreparedAttempt) -> None:
    validate_attempt_shape(attempt)
    if attempt.status not in UNRESOLVED:
        raise ValueError("attempt fixture는 unresolved 상태여야 합니다")
    if attempt.status is AttemptStatus.RETRYABLE_FAILURE:
        validate_retry(attempt)
    else:
        validate_payload(attempt)


def validate_attempt_shape(attempt: PreparedAttempt) -> None:
    if (
        attempt.from_sequence < 0
        or attempt.to_sequence < attempt.from_sequence
        or attempt.retry_count < 0
    ):
        raise ValueError("attempt의 sequence와 retry count가 올바르지 않습니다")


def validate_prepared(attempt: PreparedAttempt) -> None:
    validate_attempt_shape(attempt)
    if attempt.status is not AttemptStatus.PREPARED:
        raise ValueError("완성된 PREPARED attempt가 필요합니다")
    validate_payload(attempt)


def validate_direct_prepared(attempt: PreparedAttempt) -> None:
    validate_prepared(attempt)
    if attempt.retry_count != 0:
        raise ValueError("direct PREPARED attempt의 retry count는 0이어야 합니다")


def validate_retry(attempt: PreparedAttempt) -> None:
    validate_attempt_shape(attempt)
    if (
        attempt.status is not AttemptStatus.RETRYABLE_FAILURE
        or any(value is not None for value in payload(attempt))
        or attempt.retry_count <= 0
        or attempt.failure is None
    ):
        raise ValueError("payload 전 RETRYABLE_FAILURE attempt가 필요합니다")


def validate_payload(attempt: PreparedAttempt) -> None:
    if any(value is None for value in payload(attempt)):
        raise ValueError("완성된 payload trio가 필요합니다")


def validate_republishable(attempt: PreparedAttempt) -> None:
    """재전송할 수 있는 attempt 입니다. **상태까지 봅니다.**

    trio 만 보면 payload 가 남은 terminal 원장도 대상이 되어 끝난 run 의 횟수를 올립니다.
    """
    validate_payload(attempt)
    if attempt.status not in UNRESOLVED:
        raise ValueError("payload를 가진 미해결 attempt가 필요합니다")


def advance_retry(current: PreparedAttempt, attempt: PreparedAttempt) -> None:
    require_identity(current, attempt)
    exact = attempt.retry_count == current.retry_count and attempt.failure == current.failure
    if current.status is not AttemptStatus.RETRYABLE_FAILURE or not (
        exact or attempt.retry_count == current.retry_count + 1
    ):
        raise ValueError("retry attempt의 identity와 count는 바꿀 수 없습니다")


def require_identity(current: PreparedAttempt, attempt: PreparedAttempt) -> None:
    if identity(current) != identity(attempt):
        raise ValueError("attempt의 identity는 바꿀 수 없습니다")


def require_payload(current: PreparedAttempt, attempt: PreparedAttempt) -> None:
    if payload(current) != payload(attempt):
        raise ValueError("attempt payload는 바꿀 수 없습니다")


def require_payload_count(current: PreparedAttempt, attempt: PreparedAttempt) -> None:
    require_payload(current, attempt)
    if current.retry_count != attempt.retry_count:
        raise ValueError("attempt retry count가 일치하지 않습니다")


def identity(attempt: PreparedAttempt) -> tuple[Tsid, Tsid, int, int]:
    return attempt.run_key, attempt.note_id, attempt.from_sequence, attempt.to_sequence


def payload(attempt: PreparedAttempt) -> tuple[str | None, bytes | None, str | None]:
    return attempt.snapshot_key, attempt.payload, attempt.payload_hash


def committed_retry_count(
    current: PreparedAttempt, attempt: PreparedAttempt, status: AttemptStatus
) -> int:
    if current.status is not AttemptStatus.RETRYABLE_FAILURE:
        return current.retry_count
    if status is AttemptStatus.STALE:
        return current.retry_count
    if status is AttemptStatus.ABANDONED and current.retry_count == 2 and attempt.retry_count == 3:
        return attempt.retry_count
    raise ValueError("retry attempt의 terminal count 전이가 올바르지 않습니다")
