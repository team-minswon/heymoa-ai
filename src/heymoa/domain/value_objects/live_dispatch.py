"""실시간 lane 의 시도(attempt)·lane 상태와, 그 상태가 바뀌는 규칙입니다.

규칙은 저장소가 아니라 여기 삽니다. Postgres 구현과 테스트 대역이 같은 규칙을 두 벌로
들고 있다가 갈라진 적이 있어서, 둘 다 이 모듈을 부릅니다.
"""

from enum import StrEnum

__all__ = [
    "COMMIT_STATUSES",
    "TERMINAL_STATUSES",
    "UNRESOLVED_STATUSES",
    "WATERMARK_STATUSES",
    "ApplyStatus",
    "AttemptStatus",
    "LaneStatus",
    "next_retry_count",
    "next_watermark",
    "same_terminal_result",
]


class ApplyStatus(StrEnum):
    IN_PROGRESS = "IN_PROGRESS"
    APPLIED = "APPLIED"
    PARTIAL_RECORDED = "PARTIAL_RECORDED"
    REJECTED_OUTPUT = "REJECTED_OUTPUT"
    REJECTED_STALE = "REJECTED_STALE"
    REJECTED_INVALID = "REJECTED_INVALID"


class AttemptStatus(StrEnum):
    """한 배치를 서버에 적용하려는 시도가 어디까지 왔나입니다.

    PREPARED ──apply──▶ PROCESSED · ABANDONED · STALE      (terminal)
        │  └─결과 불명─▶ UNKNOWN_APPLY_RESULT ─회수─▶ terminal
    RETRYABLE_FAILURE ─payload 전 실패, 횟수만 오름─▶ PREPARED 로 승격
    """

    PREPARED = "PREPARED"
    RETRYABLE_FAILURE = "RETRYABLE_FAILURE"
    UNKNOWN_APPLY_RESULT = "UNKNOWN_APPLY_RESULT"
    PROCESSED = "PROCESSED"
    ABANDONED = "ABANDONED"
    STALE = "STALE"

    @property
    def is_unresolved(self) -> bool:
        """아직 끝을 못 봤습니다. 이 상태가 남아 있으면 그 회의의 다음 배치가 시작되지 않습니다."""
        return self in UNRESOLVED_STATUSES

    @property
    def is_terminal(self) -> bool:
        return self in TERMINAL_STATUSES

    @property
    def advances_watermark(self) -> bool:
        """이 상태로 끝나면 구간이 처리된 것으로 쳐서 워터마크가 전진합니다. `STALE` 은 아닙니다."""
        return self in WATERMARK_STATUSES

    @property
    def is_committable(self) -> bool:
        return self in COMMIT_STATUSES


class LaneStatus(StrEnum):
    ACTIVE = "ACTIVE"
    BLOCKED_AUTH = "BLOCKED_AUTH"
    BLOCKED_CONTRACT = "BLOCKED_CONTRACT"
    STOPPED_NOT_FOUND = "STOPPED_NOT_FOUND"


UNRESOLVED_STATUSES = frozenset(
    {AttemptStatus.PREPARED, AttemptStatus.RETRYABLE_FAILURE, AttemptStatus.UNKNOWN_APPLY_RESULT}
)
WATERMARK_STATUSES = frozenset({AttemptStatus.PROCESSED, AttemptStatus.ABANDONED})
TERMINAL_STATUSES = WATERMARK_STATUSES | {AttemptStatus.STALE}
COMMIT_STATUSES = TERMINAL_STATUSES | {AttemptStatus.UNKNOWN_APPLY_RESULT}

_RETRIES_BEFORE_ABANDON = 3
"""payload 를 만들기 전 실패가 이 횟수에 닿으면 `ABANDONED` 로 닫습니다. lane 정책의
`max_republish_failures` 와 같은 값이어야 하고, 지금은 여기와 거기에 따로 적혀 있습니다."""


def next_retry_count(
    current: AttemptStatus, current_count: int, requested_count: int, terminal: AttemptStatus
) -> int:
    """terminal 로 닫을 때 원장에 남길 재시도 횟수입니다.

    Args:
        current: 원장에 있는 지금 상태.
        current_count: 원장에 있는 재시도 횟수.
        requested_count: 닫으려는 쪽이 아는 재시도 횟수.
        terminal: 닫으려는 상태.

    Returns:
        원장에 쓸 횟수. `RETRYABLE_FAILURE` 에서 `ABANDONED` 로 닫는 마지막 재시도만 횟수를
        한 번 더 올리고, 나머지는 원장 값을 그대로 둡니다.

    Raises:
        ValueError: `RETRYABLE_FAILURE` 를 그 두 경우 밖의 모양으로 닫으려 할 때.
    """
    if current is not AttemptStatus.RETRYABLE_FAILURE or terminal is AttemptStatus.STALE:
        return current_count
    if (
        terminal is AttemptStatus.ABANDONED
        and current_count == _RETRIES_BEFORE_ABANDON - 1
        and requested_count == _RETRIES_BEFORE_ABANDON
    ):
        return requested_count
    raise ValueError("retry attempt의 terminal count 전이가 올바르지 않습니다")


def same_terminal_result(
    current: AttemptStatus,
    current_failure: str | None,
    current_to_sequence: int,
    status: AttemptStatus,
    failure: str | None,
    watermark: int | None,
) -> bool:
    """이미 terminal 인 시도에 같은 결과를 다시 쓰려는 것인가입니다. **terminal 결과는 못 바꿉니다.**

    Returns:
        원장이 terminal 이 아니면 `False`(닫아도 됨), terminal 이고 같은 결과면 `True`(재생, 무시).

    Raises:
        ValueError: terminal 인데 다른 결과를 쓰려 할 때.
    """
    if not current.is_terminal:
        return False
    same = (
        current is status
        and current_failure == failure
        and (not status.advances_watermark or watermark == current_to_sequence)
    )
    if not same:
        raise ValueError("terminal attempt의 결과는 바꿀 수 없습니다")
    return True


def next_watermark(
    current: int, boundary: int | None, attempt_to_sequence: int, watermark: int | None
) -> int:
    """구간이 처리됐을 때 워터마크가 갈 자리입니다. 뒤로 못 가고 종료 경계를 못 넘습니다."""
    if watermark is None:
        raise ValueError("terminal 상태에는 watermark가 필요합니다")
    if watermark != attempt_to_sequence:
        raise ValueError("watermark는 attempt 종료 sequence와 같아야 합니다")
    if watermark < current:
        raise ValueError("watermark는 후퇴할 수 없습니다")
    if boundary is not None and watermark > boundary:
        raise ValueError("watermark는 종료 경계를 넘을 수 없습니다")
    return watermark
