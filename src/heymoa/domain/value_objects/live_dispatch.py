"""실시간 lane 의 시도(attempt)·lane 상태와, 시도를 다시 드는 규칙입니다.

시도는 상태 기계가 아니라 **로그**입니다. 한 배치를 들 때마다 행 하나가 `STARTED` 로 서고,
`PROCESSED` 나 `FAILED` 로 닫힙니다. 실패한 구간은 버리지 않고 backoff 뒤 다시 듭니다.
규칙은 저장소가 아니라 여기 삽니다 — Postgres 구현과 테스트 대역이 같은 규칙을 두 벌로
들고 있다가 갈라진 적이 있어서, 둘 다 이 모듈을 부릅니다.
"""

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
        """서버가 이 run 을 받아 닫았습니다. 워터마크가 전진합니다.

        `REJECTED_OUTPUT` 도 여기 듭니다. 서버는 변경이 0개이고 버림이 있는 run 을 그렇게
        부르는데, 그것은 「적용 0」이지 실패가 아닙니다 — 다시 들면 같은 발화로 모델을 또
        부를 뿐입니다(가짜 실패). 서버가 「적용 0」을 따로 부르면 이 줄을 지웁니다.
        """
        return self in (
            ApplyStatus.APPLIED,
            ApplyStatus.PARTIAL_RECORDED,
            ApplyStatus.REJECTED_OUTPUT,
        )


class AttemptStatus(StrEnum):
    """한 배치를 서버에 적용하려는 시도 하나가 어디까지 왔나입니다.

    STARTED ──apply 결과──▶ PROCESSED
        ├────실패 사유─────▶ FAILED      배달 상한을 넘으면 backoff 뒤 다시 듭니다
        └──닫는 선의 실패──▶ PROCESSED   변경 없는 run 으로 서버에 처리 불가를 알리고 닫습니다
    """

    STARTED = "STARTED"
    PROCESSED = "PROCESSED"
    FAILED = "FAILED"

    @property
    def is_open(self) -> bool:
        """아직 끝을 못 봤습니다. 이 행이 남아 있으면 다음 tick 이 서버에 결과를 되묻습니다."""
        return self is AttemptStatus.STARTED


class LaneStatus(StrEnum):
    ACTIVE = "ACTIVE"
    BLOCKED_AUTH = "BLOCKED_AUTH"
    BLOCKED_CONTRACT = "BLOCKED_CONTRACT"
    STOPPED_NOT_FOUND = "STOPPED_NOT_FOUND"
    STOPPED_IDLE = "STOPPED_IDLE"
    """서버가 끝을 알리지 않은 채 전사가 오래 멈췄습니다. 목록이 새 전사나 끝을 실으면 되살립니다."""


class DeliveryPhase(StrEnum):
    """이 구간을 몇 번째 드는지의 단계입니다. 지표가 재처리 고리를 이것으로 가립니다."""

    FIRST = "first"
    RETRY = "retry"
    """배달 상한 안에서 바로 다시 든 것입니다."""
    REPROCESS = "reprocess"
    """대기 칸에서 다시 든 것입니다. 이 단계의 실패가 쌓이면 결정적 실패라 사람이 봐야 합니다."""


def delivery_phase(delivery_count: int, limit: int) -> DeliveryPhase:
    if delivery_count <= 1:
        return DeliveryPhase.FIRST
    if delivery_count <= limit:
        return DeliveryPhase.RETRY
    return DeliveryPhase.REPROCESS


def is_covered(sequence: int, processed: Sequence[tuple[int, int]]) -> bool:
    """이 전사 줄이 이미 처리된 구간에 들었나입니다.

    **한 sequence 는 PROCESSED 시도 하나에만 듭니다.** 대기 칸의 구간이 두 번 다시 들어가도
    이미 덮인 줄은 처리하지 않아서 명제가 중복되지 않고, 덮이지 않은 줄은 다시 들어서 잃지 않습니다.
    """
    return any(start <= sequence <= end for start, end in processed)


def is_range_covered(
    from_sequence: int, to_sequence: int, processed: Sequence[tuple[int, int]]
) -> bool:
    """구간의 줄이 전부 처리된 구간에 들었나입니다. 대기 칸의 구간이 다 덮였으면 다시 들 것이 없습니다."""
    return all(
        is_covered(sequence, processed) for sequence in range(from_sequence, to_sequence + 1)
    )


def is_waiting(status: AttemptStatus, next_attempt_at: datetime | None) -> bool:
    """대기 칸에 있는 시도인가입니다. 다시 들 시각이 있는 `FAILED` 이고, 뒤의 처리로 닫히면 시각이 지워집니다.

    대기 칸에 있어도 뒤의 처리가 구간을 다 덮었으면 다시 들 것이 없습니다(`is_range_covered`) —
    닫는 것은 다음 확인 때라, 그 사이에는 열린 채 덮여 있습니다.
    """
    return status is AttemptStatus.FAILED and next_attempt_at is not None


UNDELIVERED_FAILURES = frozenset({"LiveRetryableError"})
"""서버가 받지 못해 끝난 시도의 실패 사유입니다. 배달 횟수에 들지 않습니다 — 서버 배포 창마다
멀쩡한 배치가 대기 칸으로 밀리지 않게 합니다. 전사 읽기 실패는 시도를 세우기 전이라 원래 안 셉니다."""


def counts_as_delivery(failure: str | None) -> bool:
    """이 시도가 그 구간을 한 번 든 것으로 세이나입니다."""
    return failure not in UNDELIVERED_FAILURES


def is_exhausted(delivery_count: int, limit: int) -> bool:
    """이 구간을 바로 다시 들지 않고 대기 칸으로 옮길 때인가입니다.

    넘으면 워터마크를 전진시켜 그 노트의 다음 배치를 막지 않습니다. 버리는 것이 아닙니다 —
    대기 칸의 구간은 `reprocess_delay_seconds` 뒤 같은 경로로 다시 듭니다.
    """
    if delivery_count < 1 or limit < 1:
        raise ValueError("배달 횟수와 상한은 1 이상이어야 합니다")
    return delivery_count >= limit


def is_closing_delivery(delivery_count: int, close_after: int) -> bool:
    """이 배달이 실패하면 구간을 더 들지 않고 처리 불가로 닫을 때인가입니다.

    대기 칸이 포기 없이 돌면 회의 뒤 분석이 그 구간을 영영 기다립니다(APP-1482). 닫으면 그 구간의
    명제는 비지만 나머지 회의는 분석에 들어갑니다.
    """
    if delivery_count < 1 or close_after < 1:
        raise ValueError("배달 횟수와 상한은 1 이상이어야 합니다")
    return delivery_count >= close_after


def reprocess_delay_seconds(delivery_count: int, base: float, cap: float) -> float:
    """대기 칸의 구간을 다시 들기까지 기다리는 시간입니다. 회차마다 두 배, 상한에서 멈춥니다.

    잃지는 않되 독 배치 하나가 폴링마다 모델 호출을 만들지 않게 하는 값입니다.
    """
    if delivery_count < 1 or base <= 0 or cap < base:
        raise ValueError("backoff 인자가 올바르지 않습니다")
    doublings = min(delivery_count - 1, math.ceil(math.log2(cap / base)))
    return min(base * 2.0**doublings, cap)


def next_watermark(current: int, boundary: int | None, to_sequence: int) -> int:
    """구간이 처리됐을 때 워터마크가 갈 자리입니다. 뒤로는 안 가고 종료 경계를 못 넘습니다.

    워터마크 앞의 구간은 대기 칸에서 다시 든 것이라 워터마크가 그대로입니다.
    """
    if boundary is not None and to_sequence > boundary:
        raise ValueError("watermark는 종료 경계를 넘을 수 없습니다")
    return max(current, to_sequence)
