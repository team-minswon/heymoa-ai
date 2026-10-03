from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime

from heymoa.application.identifiers.tsid import Tsid

__all__ = ["LiveIndexRepository", "UnindexedNoteDto"]


@dataclass(frozen=True, slots=True)
class UnindexedNoteDto:
    """처리가 끝난 뒤 색인이 따라잡지 못한 회의입니다."""

    note_id: Tsid
    boundary_sequence: int
    processed_at: datetime
    """이 시각까지 처리한 명제를 넣으면 따라잡은 것입니다."""


class LiveIndexRepository(ABC):
    """색인 작업이 끝난 회의의 마지막 명제를 넣을 자리를 찾고 표시합니다.

    저장 실패는 `StorageError`(`application/interfaces/storage.py`)로 올립니다.
    """

    @abstractmethod
    async def find_unindexed_notes(self, limit: int) -> tuple[UnindexedNoteDto, ...]:
        """끝까지 처리했는데 그 뒤 명제가 색인에 안 들어간 회의입니다.

        진행 중인 회의는 다음 cycle 머리가 스냅숏 명제를 넣으므로 여기 안 듭니다.
        """

    @abstractmethod
    async def update_indexed_at(self, note_id: Tsid, processed_at: datetime) -> None:
        """그 처리 시각까지 넣었다고 표시합니다. 그 사이 새로 처리됐으면 다음에 다시 듭니다.

        색인 작업은 다 한 뒤에 표시합니다. 이미 그 시각 이후로 표시돼 있으면 그대로 둡니다.
        """
