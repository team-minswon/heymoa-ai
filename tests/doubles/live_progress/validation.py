"""테스트 대역이 fixture 와 전이를 검사하는 데 쓰는 것입니다. 상태 규칙 자체는 domain 에 있습니다."""

from heymoa.application.dto.live.dispatch import LiveProgress, PreparedAttempt
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus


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
    attempt.require_shape()
    if not attempt.status.is_unresolved:
        raise ValueError("attempt fixture는 unresolved 상태여야 합니다")
    if attempt.status is AttemptStatus.RETRYABLE_FAILURE:
        attempt.require_retry()
    else:
        attempt.require_unresolved_payload()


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
