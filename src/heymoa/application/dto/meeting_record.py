"""회의록 항목 색인이 server 에서 읽고 저장소에 쓰는 값입니다 (APP-1462)."""

from dataclasses import dataclass

from heymoa.application.dto.project_knowledge import require_approval_version
from heymoa.application.identifiers.tsid import Tsid

__all__ = [
    "MeetingRecordChangesDto",
    "MeetingRecordChangesReadDto",
    "MeetingRecordItemDto",
    "MeetingRecordScoreDto",
]


@dataclass(frozen=True, slots=True)
class MeetingRecordItemDto:
    """승인한 회의의 회의록에만 남은 결정·할 일 하나입니다. 검색에 쓰는 것만 담습니다."""

    note_id: Tsid
    item_id: Tsid
    revision: int
    content: str

    def __post_init__(self) -> None:
        if self.revision < 1:
            raise ValueError("회의록 항목 revision 은 양수여야 합니다")


@dataclass(frozen=True, slots=True)
class MeetingRecordChangesReadDto:
    """`since` 승인 버전 뒤로 승인된 회의록 항목을 읽어 달라는 요청입니다. `cursor` 는 앞 응답의 이어 읽을 자리입니다."""

    project_id: Tsid
    since: int
    cursor: str | None = None

    def __post_init__(self) -> None:
        require_approval_version(self.since)


@dataclass(frozen=True, slots=True)
class MeetingRecordChangesDto:
    """`since` 뒤로 승인된 회의록 항목과 응답 시점의 승인 버전입니다. `cursor` 가 있으면 더 남았습니다.

    회의록 항목은 노트 삭제로만 사라지므로 끝난 항목이 없습니다.
    """

    approval_version: int
    items: tuple[MeetingRecordItemDto, ...]
    cursor: str | None

    def __post_init__(self) -> None:
        require_approval_version(self.approval_version)
        ids = [item.item_id for item in self.items]
        if len(set(ids)) != len(ids):
            raise ValueError("한 항목이 변경분에 두 번 왔습니다")


@dataclass(frozen=True, slots=True)
class MeetingRecordScoreDto:
    """질의 하나에 대해 항목 하나를 잰 값입니다. 임베딩이 아직 없으면 의미 축이 없습니다."""

    note_id: Tsid
    item_id: Tsid
    revision: int
    surface: float
    semantic: float | None
