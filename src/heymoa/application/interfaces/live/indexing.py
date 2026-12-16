from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime

from heymoa.application.identifiers.tsid import Tsid

__all__ = ["LiveIndexRepository", "UnindexedNoteDto"]


@dataclass(frozen=True, slots=True)
class UnindexedNoteDto:
    """처리는 끝났는데 색인이 따라잡지 못한 회의입니다."""

    note_id: Tsid
    boundary_sequence: int
    processed_at: datetime
    """이 시각까지 처리한 명제를 색인하면 따라잡은 것입니다."""


class LiveIndexRepository(ABC):
    """처리가 끝난 회의의 마지막 명제를 색인할 자리를 찾고 표시합니다.

    저장 실패는 `StorageError` 로 올립니다.
    """

    @abstractmethod
    async def find_unindexed_notes(self, limit: int) -> tuple[UnindexedNoteDto, ...]:
        """끝까지 처리했는데 마지막 명제가 색인에 들어가지 않은 회의를 돌려줍니다. 진행 중인 회의는 빠집니다."""

    @abstractmethod
    async def update_indexed_at(self, note_id: Tsid, processed_at: datetime) -> None:
        """그 처리 시각까지 색인했다고 표시합니다.

        색인을 다 한 뒤에 부릅니다. 이미 그 시각 이후로 표시돼 있으면 그대로 두고, 그사이 새로 처리된
        회의는 다음 조회에 다시 나옵니다.
        """
