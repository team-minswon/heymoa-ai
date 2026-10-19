from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from heymoa.application.identifiers.tsid import Tsid

__all__ = ["DeletedNoteRepository", "NoteDeletionDto"]


@dataclass(frozen=True, slots=True)
class NoteDeletionDto:
    note_id: Tsid
    deleted_at: datetime
    analysis_request_ids: tuple[str, ...] | None
    """`None` 이면 server 가 목록을 잘랐습니다. 보관된 입력 안의 note id 로 찾습니다(느린 길)."""

    project_id: Tsid | None = None
    project_approval_version: int | None = None


class DeletedNoteRepository(Protocol):
    """저장 실패는 `StorageError`(`application/interfaces/storage.py`)로 올립니다."""

    async def delete_by_note(self, deletion: NoteDeletionDto) -> int:
        """표식을 남기고 그 노트의 행을 한 트랜잭션에 지웁니다. 지운 행 수를 돌려줍니다.

        두 번 불러도 같습니다. 두 번째는 표식만 다시 서고 0 을 돌려줍니다.
        """
        ...

    async def delete_if_marked(self, note_id: Tsid) -> bool:
        """표식이 있으면 메시지 뒤에 되살아난 행을 다시 지우고 참을 돌려줍니다."""
        ...

    async def delete_recently_marked(self, since: datetime) -> Mapping[Tsid, int]:
        """`since` 뒤에 지워진 노트의 되살아난 행을 다시 지웁니다. 지운 것이 있는 노트만 돌려줍니다.

        분석 실행은 `since` 뒤에 접수된 것만 봅니다 — 되살아난 것은 삭제 뒤에 접수된 것입니다.
        """
        ...
