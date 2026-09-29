from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime

from heymoa.application.identifiers.tsid import Tsid

__all__ = ["LiveIndexProgress", "UnindexedNote"]


@dataclass(frozen=True, slots=True)
class UnindexedNote:
    """처리가 끝난 뒤 색인이 따라잡지 못한 회의입니다."""

    note_id: Tsid
    boundary_sequence: int
    processed_at: datetime
    """이 시각까지 처리한 명제를 넣으면 따라잡은 것입니다."""


class LiveIndexProgress(ABC):
    """색인 작업이 끝난 회의의 마지막 명제를 넣을 자리를 찾고 표시합니다."""

    @abstractmethod
    async def find_unindexed_notes(self, limit: int) -> tuple[UnindexedNote, ...]:
        """끝까지 처리했는데 그 뒤 명제가 색인에 안 들어간 회의입니다.

        진행 중인 회의는 다음 cycle 머리가 스냅숏 명제를 넣으므로 여기 안 듭니다.
        """

    @abstractmethod
    async def mark_indexed(self, note_id: Tsid, processed_at: datetime) -> bool:
        """그 처리 시각까지 넣었다고 표시합니다. 그 사이 새로 처리됐으면 다음에 다시 듭니다.

        **표시가 곧 겹침 막이입니다.** 색인 작업은 먼저 표시하고 일합니다. 다른 태스크가 먼저
        표시했으면 아무것도 안 바꾸고 거짓입니다.
        """

    @abstractmethod
    async def unmark_indexed(self, note_id: Tsid, processed_at: datetime) -> None:
        """먼저 해 둔 표시를 되돌립니다. 다 못 했으면 다음 주기가 다시 듭니다."""
