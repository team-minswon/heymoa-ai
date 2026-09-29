"""스트림에서 읽은 실시간 사건입니다. 서버가 발행한 것과 우리가 다시 넣은 것이 같은 모양입니다."""

from dataclasses import dataclass
from enum import StrEnum

from heymoa.application.dto.live.segments import CommittedSegment
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["LiveEvent", "LiveEventKind"]


class LiveEventKind(StrEnum):
    TRANSCRIPT = "transcript"
    """확정 전사 한 줄입니다. `reprocess` 가 참이면 대기 칸에서 다시 넣은 줄입니다."""
    ENDED = "ended"
    """회의 종료입니다. `boundary_sequence` 가 마지막 sequence 입니다."""
    REPROCESS = "reprocess"
    """서버나 운영이 요청한 구간 재처리입니다. relay 가 그 구간의 전사를 다시 넣습니다."""


@dataclass(frozen=True, slots=True)
class LiveEvent:
    id: str
    """스트림 안 위치입니다. ack 는 이것으로 합니다."""
    note_id: Tsid
    kind: LiveEventKind
    segment: CommittedSegment | None = None
    reprocess: bool = False
    boundary_sequence: int | None = None
    from_sequence: int | None = None
    to_sequence: int | None = None

    @property
    def reprocess_range(self) -> tuple[int, int]:
        """재처리 사건의 구간입니다. 다른 사건에서 부르면 `ValueError` 입니다."""
        if self.from_sequence is None or self.to_sequence is None:
            raise ValueError("재처리 사건이 아닙니다")
        return self.from_sequence, self.to_sequence

    def __post_init__(self) -> None:
        if (self.kind is LiveEventKind.TRANSCRIPT) != (self.segment is not None):
            raise ValueError("전사 사건에만 segment 가 있어야 합니다")
        if (self.kind is LiveEventKind.ENDED) != (self.boundary_sequence is not None):
            raise ValueError("종료 사건에만 경계가 있어야 합니다")
        if (self.kind is LiveEventKind.REPROCESS) != (self.from_sequence is not None):
            raise ValueError("재처리 사건에만 구간이 있어야 합니다")
        if self.from_sequence is not None and (
            self.to_sequence is None or self.to_sequence < self.from_sequence
        ):
            raise ValueError("재처리 구간이 올바르지 않습니다")
