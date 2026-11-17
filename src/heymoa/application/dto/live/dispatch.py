from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta

from heymoa.application.dto.json_value import JsonValue
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.live_dispatch import ApplyStatus, AttemptStatus, LaneStatus

__all__ = [
    "ApplyResultDto",
    "AttemptDto",
    "LiveNoteStateDto",
    "LiveProgressDto",
    "MeetingDiscoveryDto",
]


@dataclass(frozen=True, slots=True)
class MeetingDiscoveryDto:
    note_id: Tsid
    meeting_ended: bool
    max_sequence: int
    boundary_sequence: int | None

    def has_new_since(self, watermark: int) -> bool:
        """`watermark` 보다 뒤의 전사가 있는지 판정합니다."""
        return self.max_sequence > watermark


@dataclass(frozen=True, slots=True)
class LiveProgressDto:
    note_id: Tsid
    watermark_sequence: int
    boundary_sequence: int | None
    lane_status: LaneStatus = LaneStatus.ACTIVE
    lane_failure: str | None = None
    last_progress_at: datetime | None = field(default=None, compare=False)
    """마지막으로 시도를 처리로 닫은 시각입니다. 그런 시도가 없으면 진행 행을 세운 시각입니다."""

    def is_complete(self) -> bool:
        """끝난 회의를 경계까지 다 처리했는지 판정합니다."""
        return (
            self.boundary_sequence is not None and self.watermark_sequence == self.boundary_sequence
        )


@dataclass(frozen=True, slots=True)
class AttemptDto:
    """한 배치를 서버에 적용하려는 시도 하나입니다. 로그의 행 하나와 같습니다.

    Attributes:
        delivery_count: 이 구간을 몇 번째 드는지입니다. 첫 시도가 1 입니다.
        failure: `FAILED` 로 닫힌 사유입니다. 예외 종류나 서버 거절 코드입니다.
        record: 이 주기에 모델에게 보여 준 것과 거기서 나온 변경입니다(`CycleRecord`).
        next_attempt_at: 대기 칸으로 옮긴 구간을 다시 들 시각입니다. `FAILED` 에만 있습니다.
        started_at: 로그에 세운 시각입니다. 아직 안 세운 시도는 비어 있습니다.
    """

    run_key: Tsid
    note_id: Tsid
    from_sequence: int
    to_sequence: int
    status: AttemptStatus = AttemptStatus.STARTED
    delivery_count: int = 1
    failure: str | None = None
    record: dict[str, JsonValue] | None = None
    next_attempt_at: datetime | None = None
    started_at: datetime | None = field(default=None, compare=False)

    def is_stale(self, now: datetime, limit: timedelta) -> bool:
        """시도가 열린 채 `limit` 이상 지났는지 판정합니다."""
        return self.started_at is not None and now - self.started_at >= limit

    def __post_init__(self) -> None:
        if self.from_sequence < 0 or self.to_sequence < self.from_sequence:
            raise ValueError("attempt 구간이 올바르지 않습니다")
        if self.delivery_count < 1:
            raise ValueError("배달 횟수는 1 이상이어야 합니다")
        if (self.status is AttemptStatus.FAILED) != (self.failure is not None):
            raise ValueError("FAILED 에만 실패 사유가 있어야 합니다")
        if self.next_attempt_at is not None and self.status is not AttemptStatus.FAILED:
            raise ValueError("다시 들 시각은 FAILED 에만 있습니다")

    def as_processed(self, record: dict[str, JsonValue] | None = None) -> "AttemptDto":
        return replace(self, status=AttemptStatus.PROCESSED, failure=None, record=record)

    def as_failed(
        self,
        failure: str,
        *,
        record: dict[str, JsonValue] | None = None,
        next_attempt_at: datetime | None = None,
    ) -> "AttemptDto":
        return replace(
            self,
            status=AttemptStatus.FAILED,
            failure=failure,
            record=record,
            next_attempt_at=next_attempt_at,
        )


@dataclass(frozen=True, slots=True)
class ApplyResultDto:
    status: ApplyStatus
    failure: str | None = None

    @property
    def rejection(self) -> str | None:
        """지표에 남길 거절 이름입니다. 적용됐으면 None 이고, `REJECTED_OUTPUT` 은 처리로 닫혀도 이름을 남깁니다."""
        if self.status is ApplyStatus.REJECTED_OUTPUT:
            return self.status.value
        if self.status.is_applied:
            return None
        return self.failure or self.status.value


@dataclass(frozen=True, slots=True)
class LiveNoteStateDto:
    """회의 하나의 진행 상태와 열린 시도입니다."""

    progress: LiveProgressDto | None
    attempt: AttemptDto | None
    """`STARTED` 로 남은 시도입니다. 회의마다 최대 하나입니다."""
    waiting_due: bool = False
    """다시 들 시각이 지난 대기 칸이 있으면 참입니다."""
    next_waiting_at: datetime | None = None
    """대기 칸이 가장 먼저 다시 들 시각입니다."""
