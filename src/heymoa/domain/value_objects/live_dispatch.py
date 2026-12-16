"""실시간 lane 의 시도·lane 상태와 시도를 다시 드는 규칙입니다."""

import math
from collections.abc import Sequence
from datetime import datetime
from enum import StrEnum

__all__ = [
    "ApplyStatus",
    "AttemptStatus",
    "UNDELIVERED_FAILURES",
    "DeliveryPhase",
    "LaneStatus",
    "counts_as_delivery",
    "delivery_phase",
    "is_closing_delivery",
    "is_covered",
    "is_exhausted",
    "is_range_covered",
    "is_waiting",
    "next_watermark",
    "reprocess_delay_seconds",
]


class ApplyStatus(StrEnum):
    IN_PROGRESS = "IN_PROGRESS"
    APPLIED = "APPLIED"
    PARTIAL_RECORDED = "PARTIAL_RECORDED"
    REJECTED_OUTPUT = "REJECTED_OUTPUT"
    REJECTED_STALE = "REJECTED_STALE"
    REJECTED_INVALID = "REJECTED_INVALID"

    @property
    def is_applied(self) -> bool:
        """서버가 이 run 을 받아 닫았는지 판정합니다. 닫았으면 워터마크가 전진합니다.

        변경 없이 버림만 있는 `REJECTED_OUTPUT` 도 닫힌 것으로 봅니다.
        """
        return self in (
            ApplyStatus.APPLIED,
            ApplyStatus.PARTIAL_RECORDED,
            ApplyStatus.REJECTED_OUTPUT,
        )


class AttemptStatus(StrEnum):
    """한 배치를 서버에 적용하려는 시도 하나의 상태입니다.

    STARTED ──apply 결과──▶ PROCESSED
        ├────실패 사유─────▶ FAILED      배달 상한을 넘으면 backoff 뒤 다시 듭니다
        └──닫는 선의 실패──▶ PROCESSED   변경 없는 run 으로 서버에 처리 불가를 알리고 닫습니다
    """

    STARTED = "STARTED"
    PROCESSED = "PROCESSED"
    FAILED = "FAILED"

    @property
    def is_open(self) -> bool:
        """아직 끝나지 않은 시도인지 판정합니다. 남아 있으면 다음 tick 이 서버에 결과를 되묻습니다."""
        return self is AttemptStatus.STARTED


class LaneStatus(StrEnum):
    ACTIVE = "ACTIVE"
    BLOCKED_AUTH = "BLOCKED_AUTH"
    BLOCKED_CONTRACT = "BLOCKED_CONTRACT"
    STOPPED_NOT_FOUND = "STOPPED_NOT_FOUND"
    STOPPED_IDLE = "STOPPED_IDLE"
    """서버가 끝을 알리지 않은 채 전사가 오래 멈춘 상태입니다. 목록에 새 전사나 끝이 실리면 되살립니다."""


class DeliveryPhase(StrEnum):
    """이 구간을 몇 번째 드는지 나타냅니다."""

    FIRST = "first"
    RETRY = "retry"
    """배달 상한 안에서 바로 다시 든 것입니다."""
    REPROCESS = "reprocess"
    """대기 칸에서 다시 든 것입니다."""


def delivery_phase(delivery_count: int, limit: int) -> DeliveryPhase:
    if delivery_count <= 1:
        return DeliveryPhase.FIRST
    if delivery_count <= limit:
        return DeliveryPhase.RETRY
    return DeliveryPhase.REPROCESS


def is_covered(sequence: int, processed: Sequence[tuple[int, int]]) -> bool:
    """이 전사 줄이 이미 처리된 구간에 들었는지 판정합니다."""
    return any(start <= sequence <= end for start, end in processed)


def is_range_covered(
    from_sequence: int, to_sequence: int, processed: Sequence[tuple[int, int]]
) -> bool:
    """구간의 줄이 모두 처리된 구간에 들었는지 판정합니다."""
    return all(
        is_covered(sequence, processed) for sequence in range(from_sequence, to_sequence + 1)
    )


def is_waiting(status: AttemptStatus, next_attempt_at: datetime | None) -> bool:
    """대기 칸에 있는 시도인지 판정합니다. 다시 들 시각이 있는 `FAILED` 시도가 대기 칸에 있습니다."""
    return status is AttemptStatus.FAILED and next_attempt_at is not None


UNDELIVERED_FAILURES = frozenset({"LiveRetryableError"})
"""서버가 받지 못해 끝난 시도의 실패 사유입니다. 배달 횟수에 세지 않습니다."""


def counts_as_delivery(failure: str | None) -> bool:
    """이 시도를 그 구간의 배달 한 번으로 세는지 판정합니다."""
    return failure not in UNDELIVERED_FAILURES


def is_exhausted(delivery_count: int, limit: int) -> bool:
    """이 구간을 바로 다시 들지 않고 대기 칸으로 옮길 때인지 판정합니다.

    Raises:
        ValueError: 배달 횟수나 상한이 1 미만일 때입니다.
    """
    if delivery_count < 1 or limit < 1:
        raise ValueError("배달 횟수와 상한은 1 이상이어야 합니다")
    return delivery_count >= limit


def is_closing_delivery(delivery_count: int, close_after: int) -> bool:
    """이번 배달이 실패하면 구간을 더 들지 않고 처리 불가로 닫을지 판정합니다.

    Raises:
        ValueError: 배달 횟수나 상한이 1 미만일 때입니다.
    """
    if delivery_count < 1 or close_after < 1:
        raise ValueError("배달 횟수와 상한은 1 이상이어야 합니다")
    return delivery_count >= close_after


def reprocess_delay_seconds(delivery_count: int, base: float, cap: float) -> float:
    """대기 칸의 구간을 다시 들기까지 기다릴 초를 계산합니다. 회차마다 두 배로 늘고 `cap` 에서 멈춥니다.

    Raises:
        ValueError: 배달 횟수가 1 미만이거나 `base` 가 0 이하이거나 `cap` 이 `base` 보다 작을 때입니다.
    """
    if delivery_count < 1 or base <= 0 or cap < base:
        raise ValueError("backoff 인자가 올바르지 않습니다")
    doublings = min(delivery_count - 1, math.ceil(math.log2(cap / base)))
    return min(base * 2.0**doublings, cap)


def next_watermark(current: int, boundary: int | None, to_sequence: int) -> int:
    """구간을 처리한 뒤 워터마크가 갈 자리를 계산합니다. 워터마크는 뒤로 가지 않습니다.

    Raises:
        ValueError: `to_sequence` 가 종료 경계 `boundary` 를 넘을 때입니다.
    """
    if boundary is not None and to_sequence > boundary:
        raise ValueError("watermark는 종료 경계를 넘을 수 없습니다")
    return max(current, to_sequence)
