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
    """노트의 분석 요청 id 입니다. `None` 이면 server 가 목록을 잘랐으므로 보관된 입력의 note id 로 찾습니다."""

    project_id: Tsid | None = None
    project_approval_version: int | None = None


class DeletedNoteRepository(Protocol):
    """삭제된 노트의 행을 지웁니다. 저장 실패는 `StorageError` 로 올립니다."""

    async def delete_by_note(self, deletion: NoteDeletionDto) -> int:
        """삭제 표식을 남기고 그 노트의 행을 한 트랜잭션에 지웁니다.

        Returns:
            지운 행 수입니다. 두 번째로 부르면 표식만 다시 세우고 0 입니다.
        """
        ...

    async def delete_if_marked(self, note_id: Tsid) -> bool:
        """삭제 표식이 있으면 그 뒤 되살아난 행을 다시 지우고 True 를 돌려줍니다."""
        ...

    async def delete_recently_marked(self, since: datetime) -> Mapping[Tsid, int]:
        """`since` 뒤 삭제의 남은 행과 참조 보관본을 지웁니다.

        분석 실행은 `since` 뒤에 접수된 것만 봅니다.

        Returns:
            행을 가진 회의별 지운 건수입니다.
        """
        ...
