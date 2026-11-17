from dataclasses import dataclass
from datetime import datetime

from heymoa.application.dto.live.dispatch import LiveProgressDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, is_waiting

__all__ = ["AnalysisAttemptDto", "AnalysisProgressDto"]


@dataclass(frozen=True, slots=True)
class AnalysisAttemptDto:
    run_id: Tsid
    note_id: Tsid
    from_sequence: int
    to_sequence: int
    status: AttemptStatus
    next_attempt_at: datetime | None = None
    """대기 중인 구간을 다시 들 시각입니다. 값이 있으면 폴링이 이 시각에 구간을 다시 듭니다."""

    @property
    def is_waiting(self) -> bool:
        return is_waiting(self.status, self.next_attempt_at)

    def __post_init__(self) -> None:
        if not 1 <= self.from_sequence <= self.to_sequence:
            raise ValueError("분석 시도 구간이 올바르지 않습니다")


@dataclass(frozen=True, slots=True)
class AnalysisProgressDto:
    progress: LiveProgressDto | None
    attempts: tuple[AnalysisAttemptDto, ...]

    def __post_init__(self) -> None:
        if self.progress is None and self.attempts:
            raise ValueError("진행 상태 없이 시도 이력만 존재합니다")
        if self.progress is not None and any(
            item.note_id != self.progress.note_id for item in self.attempts
        ):
            raise ValueError("다른 회의의 시도가 포함되어 있습니다")
        if len({item.run_id for item in self.attempts}) != len(self.attempts):
            raise ValueError("시도 식별자가 중복되었습니다")
